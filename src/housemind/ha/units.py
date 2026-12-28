"""The units of the house's own Home Assistant (E1.11). HouseMind thinks in degrees Celsius and
millimetres; a Home Assistant set to Fahrenheit or inches says the same in its own units. This
is the only place where the one becomes the other: what comes in is in HouseMind's units, what
goes out is in Home Assistant's. A house in Celsius passes through untouched.

Showing and typing degrees is another matter: see ``housemind.core.degrees``.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from housemind.core.degrees import CELSIUS, FAHRENHEIT, is_fahrenheit, to_celsius, to_fahrenheit
from housemind.core.model import Entity, HouseModel, State
from housemind.ha.adapter import HAAutomation, HAScript, HAStep, HATrigger, HistoryChange

_THERMOSTATS = ("climate", "water_heater")
# What a thermostat says in Home Assistant's own unit, whatever unit the device itself has.
_THERMOSTAT_KEYS = (
    "current_temperature",
    "temperature",
    "target_temp_high",
    "target_temp_low",
    "min_temp",
    "max_temp",
)
_THERMOSTAT_STEP = "target_temp_step"  # a difference, not a temperature
_SETPOINTS = ("temperature", "target_temp_high", "target_temp_low")
_WEATHER_KEYS = ("temperature", "apparent_temperature", "dew_point")
_FORECAST_KEYS = (*_WEATHER_KEYS, "templow")
_LIMITS = ("min", "max")  # of a number that is a temperature
_DIFFERENCE = "temperature_delta"  # a difference between two temperatures
_INCH_MM = 25.4


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _celsius(value: float) -> float:
    return round(to_celsius(value), 2)


def _converted(values: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {k: _celsius(v) if k in keys and _is_number(v) else v for k, v in values.items()}


@dataclass(slots=True)
class Units:
    """Between Home Assistant's units and HouseMind's, for one house."""

    temperature: str = CELSIUS  # the unit Home Assistant is set to
    _numbers: set[str] = field(default_factory=set)  # entities set by number, in Fahrenheit
    _inches: dict[str, bool] = field(default_factory=dict)  # weather entity → rain in inches
    _warm: dict[str, bool] = field(default_factory=dict)  # weather entity → in Fahrenheit
    _sensors: set[str] = field(default_factory=set)  # what measures in Fahrenheit, by either id

    @property
    def fahrenheit(self) -> bool:
        return is_fahrenheit(self.temperature)

    # -- from Home Assistant ------------------------------------------------------------

    def state(self, state: State | None) -> State | None:
        """A state as HouseMind understands it."""
        if state is None:
            return None
        value, attributes = self.values(state.entity_id, state.state, state.attributes)
        if attributes is state.attributes:
            return state
        return replace(state, state=value, attributes=attributes)

    def values(
        self, entity_id: str, value: str, attributes: dict[str, Any]
    ) -> tuple[str, dict[str, Any]]:
        """A state and its attributes; the same ones when there is nothing to convert."""
        domain = entity_id.split(".", 1)[0]
        if domain in _THERMOSTATS:
            if not self.fahrenheit:
                return value, attributes
            out = _converted(attributes, _THERMOSTAT_KEYS)
            step = out.get(_THERMOSTAT_STEP)
            if isinstance(step, int | float) and _is_number(step):
                out[_THERMOSTAT_STEP] = round(step * 5 / 9, 4)
            return value, out
        if domain == "weather":
            return value, self._weather(entity_id, attributes)
        if attributes.get("unit_of_measurement") != FAHRENHEIT:
            return value, attributes
        if domain in ("number", "input_number"):
            self._numbers.add(entity_id)
        difference = attributes.get("device_class") == _DIFFERENCE
        try:
            degrees = float(value)
            value = f"{round(degrees * 5 / 9, 2) if difference else _celsius(degrees):g}"
        except ValueError:
            pass  # unknown or unavailable
        out = _converted(attributes, _LIMITS)
        out["unit_of_measurement"] = CELSIUS
        return value, out

    def _weather(self, entity_id: str, attributes: dict[str, Any]) -> dict[str, Any]:
        unit = attributes.get("temperature_unit")
        self._warm[entity_id] = is_fahrenheit(unit) if isinstance(unit, str) else self.fahrenheit
        rain = attributes.get("precipitation_unit")
        self._inches[entity_id] = isinstance(rain, str) and rain.startswith("in")
        if not self._warm[entity_id]:
            return attributes
        return {**_converted(attributes, _WEATHER_KEYS), "temperature_unit": CELSIUS}

    def forecast(self, entity_id: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The forecast of a weather entity, which is in that entity's units."""
        warm = self._warm.get(entity_id, self.fahrenheit)
        inches = self._inches.get(entity_id, False)
        out = []
        for row in rows:
            new = _converted(row, _FORECAST_KEYS) if warm else dict(row)
            if inches and _is_number(new.get("precipitation")):
                new["precipitation"] = round(new["precipitation"] * _INCH_MM, 2)
            out.append(new)
        return out

    def history(self, changes: list[HistoryChange]) -> list[HistoryChange]:
        """What the recorder kept."""
        out = []
        for change in changes:
            value, attributes = self.values(change.entity_id, change.state, change.attributes)
            if attributes is not change.attributes:
                change = replace(change, state=value, attributes=attributes)
            out.append(change)
        return out

    def entity(self, entity: Entity) -> Entity:
        """The unit and the limits the registry keeps of an entity."""
        unit = CELSIUS if entity.unit == FAHRENHEIT else entity.unit
        if unit != entity.unit:
            self._sensors |= {entity.entity_id, entity.registry_id}
        limits = entity.capabilities
        if self.fahrenheit and entity.domain in _THERMOSTATS:
            limits = _converted(limits, _THERMOSTAT_KEYS)
        if unit == entity.unit and limits is entity.capabilities:
            return entity
        return replace(entity, unit=unit, capabilities=limits)

    def model(self, model: HouseModel) -> HouseModel:
        for entity_id, entity in model.entities.items():
            model.entities[entity_id] = self.entity(entity)
        return model

    def automation(self, automation: HAAutomation) -> HAAutomation:
        """What an automation sets a thermostat to, and the temperature that starts it."""
        triggers = tuple(self._trigger(t) for t in automation.triggers)
        if triggers != automation.triggers:
            automation = replace(automation, triggers=triggers)
        if not self.fahrenheit:
            return automation
        return replace(automation, steps=self._steps(automation.steps))

    def _trigger(self, trigger: HATrigger) -> HATrigger:
        if trigger.attribute is None:
            warm = bool(self._sensors & set(trigger.entity_ids))
        else:
            warm = self.fahrenheit and trigger.attribute == "current_temperature"
        if not warm:
            return trigger
        below = None if trigger.below is None else _celsius(trigger.below)
        above = None if trigger.above is None else _celsius(trigger.above)
        return replace(trigger, below=below, above=above)

    def script(self, script: HAScript) -> HAScript:
        return replace(script, steps=self._steps(script.steps)) if self.fahrenheit else script

    def _steps(self, steps: tuple[HAStep, ...]) -> tuple[HAStep, ...]:
        return tuple(
            replace(step, data=_converted(dict(step.data), _SETPOINTS))
            if step.action.split(".", 1)[0] in _THERMOSTATS
            else step
            for step in steps
        )

    # -- to Home Assistant --------------------------------------------------------------

    def action(self, action: str, entity_id: str, data: dict[str, Any]) -> dict[str, Any]:
        """The data of an action as Home Assistant takes it: whole degrees Fahrenheit, as
        Home Assistant itself shows a thermostat in that unit."""
        domain, _, service = action.partition(".")
        if service == "set_temperature" and domain in _THERMOSTATS and self.fahrenheit:
            return {
                k: float(round(to_fahrenheit(v))) if k in _SETPOINTS and _is_number(v) else v
                for k, v in data.items()
            }
        if service == "set_value" and entity_id in self._numbers and _is_number(data.get("value")):
            return {**data, "value": round(to_fahrenheit(data["value"]), 1)}
        return data
