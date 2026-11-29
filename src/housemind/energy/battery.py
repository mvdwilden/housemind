"""Home batteries of every kind, only watched (E8.4, E8.17, E8.22, B-251).

A house can have several home batteries – fixed or with a plug (a balcony battery) – and each is
shown on its own: how full it is and whether it charges or discharges. HouseMind never steers
them; it only reads what Home Assistant tells. What the energy settings name comes first (each
battery with its kWh in and out, its power and how full it is), then the sensors of the same
device, and only then a name.

The power the energy settings name counts the way Home Assistant says – one sensor, one that
counts the other way, two sensors or one per direction (``power_reading``) – and needs no
learning. For any other power sensor, which way it counts differs per make: HouseMind finds it
out itself (``Signs``), laying the power next to the counters of what was charged and
discharged. Until it knows, + is charging, the rule HouseMind always had.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from housemind.core.model import Entity, HouseModel, State
from housemind.energy.meter import live, power
from housemind.energy.setup import (
    _NOT,
    EnergySetup,
    Reading,
    _has_word,
    _label,
    _readings,
    battery_powers,
    entity_of,
)


@dataclass(slots=True)
class Battery:
    """One home battery and the sensors it is read with."""

    name: str
    device_id: str | None = None
    soc: str | None = None
    power: str | None = None
    named: bool = False  # in Home Assistant's energy settings
    platform: str | None = None  # the integration
    # Every power sensor it can be read with, best first; ``power`` is the first.
    powers: list[str] = field(default_factory=list)
    # What the energy settings name (E8.22): kWh charged and discharged, and its power, + for
    # charging, as Home Assistant says it counts.
    energy_in: list[str] = field(default_factory=list)
    energy_out: list[str] = field(default_factory=list)
    rate: Reading | None = None

    @property
    def key(self) -> str:
        return self.device_id or self.soc or next(iter(self.energy_in + self.energy_out), self.name)

    def readings(self) -> list[Reading]:
        return [(p,) for p in self.powers] or ([(self.power,)] if self.power else [])

    def default_sign(self, entity_id: str) -> int:
        """A power sensor the energy settings do not name: + is charging until HouseMind learned
        otherwise."""
        return 1


SURE = 2  # quarters more one way than the other, before a learned sign counts
MOST = 6  # what is kept, so a change of make or firmware is learned again in a day


@dataclass(slots=True)
class Signs:
    """Which way each battery power sensor counts, learned (E8.22): per quarter its average
    next to what the counters say was charged and discharged. Works for every make, without a
    setting; kept over a restart."""

    votes: dict[str, int] = field(default_factory=dict)

    def of(self, battery: Battery, entity_id: str) -> int:
        vote = self.votes.get(entity_id, 0)
        if abs(vote) >= SURE:
            return 1 if vote > 0 else -1
        return battery.default_sign(entity_id)

    def learn(self, entity_id: str, raw_w: float, charged_kwh: float, given_kwh: float) -> bool:
        """One quarter: its average power as it reads (``raw_w``) and the kWh the counters
        counted. Only a quarter that clearly charged or gave says something."""
        net = charged_kwh - given_kwh
        if abs(net) < 0.02 or abs(raw_w) < 50:
            return False
        vote = 1 if (raw_w > 0) == (net > 0) else -1
        before = self.votes.get(entity_id, 0)
        self.votes[entity_id] = max(-MOST, min(MOST, before + vote))
        return self.votes[entity_id] != before


def watts(
    battery: Battery, states: dict[str, State], signs: Signs | None = None
) -> tuple[float | None, str | None]:
    """Its power now, + charging and − giving, and the sensor whose sign it learns from: the
    power of the energy settings first (no sensor: Home Assistant says how it counts), else
    the first sensor that has a value."""
    if battery.rate:
        value = live(states, [battery.rate])
        if value is not None:
            return value, None
    for reading in battery.readings():
        entity_id = reading[0]
        value = power(states, entity_id)
        if value is not None:
            sign = signs.of(battery, entity_id) if signs else battery.default_sign(entity_id)
            return value * sign, entity_id
    return None, None


def find_batteries(
    model: HouseModel,
    states: dict[str, State],
    setup: EnergySetup,
    words: dict[str, list[str]],
) -> list[Battery]:
    """Every home battery in the house, each on its own (E8.17, E8.22)."""
    managed = setup.manager_entities
    usable = {
        e.entity_id: e
        for e in model.entities.values()
        if e.entity_id not in managed and not e.disabled and e.entity_category != "diagnostic"
    }
    batteries: list[Battery] = []
    by_device: dict[str, Battery] = {}
    # What the energy settings name: the administrator's choice, always kept – also without a
    # level (%).
    for source in setup.battery_sources:
        rates = [entity_of(e) for e in source.rate or ()]
        ids = [*source.energy_in, *source.energy_out, *rates, source.soc]
        device_id = next(
            (usable[e].device_id for e in ids if e in usable and usable[e].device_id), None
        )
        battery = by_device.get(device_id or "")
        if battery is None:
            device = model.devices.get(device_id or "")
            first = next((e for e in ids if e), "")
            battery = Battery(device.name if device else model.device_name(first), device_id)
            battery.named = True
            batteries.append(battery)
            if device_id:
                by_device[device_id] = battery
        battery.energy_in += source.energy_in
        battery.energy_out += source.energy_out
        battery.rate = battery.rate or source.rate
        battery.soc = battery.soc or source.soc
    # Else a device with a level (%) whose name says it is a home battery.
    for entity in usable.values():
        if entity.domain != "sensor" or entity.device_class != "battery":
            continue
        if entity.device_id in by_device:
            found = by_device[entity.device_id or ""]
            found.soc = found.soc or entity.entity_id
            continue
        label = _label(model, entity)
        if (
            entity.device_id
            and _has_word(label, words["home_battery"])
            and not _has_word(label, words["car"])
        ):
            device = model.devices.get(entity.device_id)
            battery = Battery(device.name if device else entity.name, entity.device_id)
            battery.soc = entity.entity_id
            batteries.append(battery)
            by_device[entity.device_id] = battery
    for battery in batteries:
        own = [e for e in usable.values() if battery.device_id and e.device_id == battery.device_id]
        named = {entity_of(e) for e in battery.rate or ()}
        battery.powers = [p for p in battery_powers(model, own, words) if p not in named]
        battery.platform = next((e.platform for e in own if e.platform), None)
    # A battery whose own power sensor gives nothing (offline) is read by the power sensor its
    # integration has for "the battery" on another device, such as the system it is part of –
    # only when that integration has just this one battery, so it is never two together.
    for battery in batteries:
        entry = _entry(usable, battery)
        if entry is None or sum(_entry(usable, b) == entry for b in batteries) != 1:
            continue
        elsewhere = [
            e
            for e in usable.values()
            if e.config_entry_id == entry and e.device_id != battery.device_id
        ]
        battery.powers += [
            r[0]
            for r in _readings(model, elsewhere, words, "battery", _NOT["battery"], said_only=True)
            if len(r) == 1 and r[0] not in battery.powers
        ]
    for battery in batteries:
        rate = entity_of(battery.rate[0]) if battery.rate else None
        battery.power = rate or (battery.powers[0] if battery.powers else None)
    return batteries


def _entry(usable: dict[str, Entity], battery: Battery) -> str | None:
    rates = [entity_of(e) for e in battery.rate or ()]
    for entity_id in (battery.soc, *battery.energy_in, *battery.energy_out, *rates):
        entity = usable.get(entity_id or "")
        if entity is not None and entity.config_entry_id:
            return entity.config_entry_id
    return None


def empty(battery: Battery, states: dict[str, State]) -> bool:
    """No battery, only an integration's storage sensors: not in the energy settings, and its
    level and power never had a value ("unknown" – one that is offline says "unavailable"). In
    the real house the solar panels' integration made "Opslagniveau" for a site without a
    battery. Asked now, not when the house is read: a real battery that is still "unknown" just
    after Home Assistant restarts shows as soon as it has a value."""
    if battery.named:
        return False
    readings = [e for e in (battery.soc, battery.power) if e]
    return bool(readings) and all(
        (state := states.get(e)) is not None and state.state == "unknown" for e in readings
    )
