"""Undo (E4.22): put a device back the way it was before HouseMind changed it – and the way back
of a test (E17.5, E17.11, E17.12), which is kept in the database, so it also works after a
restart."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any, TypeGuard

from housemind.brain.levels import colour_now
from housemind.core.model import State
from housemind.safety.gate import ActionRequest, Decision, Layer

_ON_OFF = ("light", "switch", "fan", "humidifier")
_COLOURS = ("color_temp_kelvin", "hs_color")  # how a colour can be told a lamp again
_COLOURED = (*_COLOURS, "color_name")
_KELVIN = (2000, 6500)  # as far as the catalogue lets HouseMind set it: a lamp may say 6535
_SET_POSITION = 4  # Home Assistant's CoverEntityFeature.SET_POSITION
_NO_PRESET = "none"
# What a thermostat makes of an order: rounded to its own steps, in Fahrenheit or whole degrees.
_ROUNDED = 0.55
_SETPOINTS = ("temperature", "target_temp_low", "target_temp_high")
# What is kept of a device, in a test and with a decision: only what it needs to go back.
_KEPT = (
    *_SETPOINTS,
    "preset_mode",
    "preset_modes",
    "brightness",
    "color_mode",
    *_COLOURS,
    "percentage",
    "current_position",
    "supported_features",
)
_MODE, _PRESET = "climate.set_hvac_mode", "climate.set_preset_mode"
_TEMPERATURE = "climate.set_temperature"
# A thermostat goes back in this order: a preset brings its own temperature.
_CLIMATE_ORDER = (_MODE, "climate.turn_on", "climate.turn_off", _PRESET, _TEMPERATURE)
_MOVING = {"opening": "open", "closing": "closed"}


# How long a change can be put back (E4.22), also after a restart; and what of the device
# before it that needs (``_KEPT``): kept with the decision.
UNDO_FOR = timedelta(days=1)


def kept_before(previous: State | None) -> dict[str, Any] | None:
    """What is kept of how the device was, with the decision in the database."""
    if previous is None:
        return None
    return {"state": previous.state, "attributes": _what_it_was(previous)}


def _what_it_was(state: State) -> dict[str, Any]:
    return {k: state.attributes[k] for k in _KEPT if state.attributes.get(k) is not None}


def before_from(kept: Any, entity_id: str, at: datetime) -> State | None:
    if not isinstance(kept, dict) or "state" not in kept:
        return None
    return State(entity_id, str(kept["state"]), dict(kept.get("attributes") or {}), at)


def may_undo(decision: Decision, previous: State | None, undone: bool, now: datetime) -> bool:
    """The button for it, in the Logboek: done by HouseMind today, and not an emergency or what
    someone said yes to."""
    return (
        decision.executed
        and not undone
        and previous is not None
        and now - decision.at <= UNDO_FOR
        and decision.request.layer not in (Layer.EMERGENCY, Layer.PERSON_ANSWER)
        and inverse(decision.request, previous, now, None) is not None
    )


def inverse(
    request: ActionRequest, previous: State, now: datetime, user_id: str | None
) -> ActionRequest | None:
    """The request that restores ``previous``; ``None`` when that is not possible."""
    entity_id = request.entity_id
    domain, _, service = request.action.partition(".")
    attrs = previous.attributes
    action: str | None = None
    data: dict[str, Any] = {}
    if domain in _ON_OFF:
        if previous.state == "off":
            action = f"{domain}.turn_off"
        elif previous.state == "on":
            action = f"{domain}.turn_on"
            brightness = attrs.get("brightness")
            if domain == "light" and isinstance(brightness, int | float):
                data["brightness_pct"] = max(1, round(float(brightness) * 100 / 255))
            if domain == "light" and any(key in request.data for key in _COLOURED):
                data.update(colour_now(attrs, _COLOURS))  # another colour: its own again
                if "color_temp_kelvin" in data:
                    low, high = _KELVIN
                    data["color_temp_kelvin"] = min(high, max(low, data["color_temp_kelvin"]))
            if domain == "fan" and _number(attrs.get("percentage")):
                action, data = "fan.set_percentage", {"percentage": attrs["percentage"]}
    elif domain == "cover":
        position = attrs.get("current_position")
        # Half open goes back to half open (E17.11), when it can.
        can = int(attrs.get("supported_features") or 0) & _SET_POSITION
        if _number(position) and (service == "set_cover_position" or (can and 0 < position < 100)):
            action, data = "cover.set_cover_position", {"position": int(position)}
        elif previous.state in ("open", "opening"):
            action = "cover.open_cover"
        elif previous.state in ("closed", "closing"):
            action = "cover.close_cover"
    elif domain == "climate" and service == "set_preset_mode":
        before = _preset_before(attrs)
        if before is not None:
            action, data = _PRESET, {"preset_mode": before}
    elif domain == "climate" and service in ("set_hvac_mode", "turn_on", "turn_off"):
        if previous.available:
            action, data = _MODE, {"hvac_mode": previous.state}
    elif domain in ("climate", "water_heater"):
        data = _setpoints(attrs, domain)
        action = f"{domain}.set_temperature" if data else None
    if action is None:
        return None
    return ActionRequest(
        Layer.PERSON_ANSWER,
        entity_id,
        action,
        data,
        reason="undo",
        skill=request.skill,
        area_id=request.area_id,
        created_at=now,
        user_id=user_id,
        facts={"undo": True},
    )


# -- the way back of a test (E17.5, E17.12) ------------------------------------------------------

# What a test asked of a device: action → data, the last one at the end.
Asked = dict[str, dict[str, Any]]


def ask_too(asked: Asked, action: str, data: Mapping[str, Any]) -> None:
    """One more thing asked in the same test. What it said earlier counts too: a colour that is
    not named again was still changed."""
    asked[action] = {**asked.pop(action, {}), **data}


def way_back(was: State, asked: Asked, now: datetime) -> list[ActionRequest]:
    """What puts a device back as it was before a test, in this order; empty: it cannot. A
    thermostat gets back everything the test asked of it: its mode, its preset, its temperature
    – or, with two limits, both (E17.11)."""
    if not asked:
        return []
    if not was.entity_id.startswith("climate."):
        together = {key: value for data in asked.values() for key, value in data.items()}
        back = inverse(_asked(was, list(asked)[-1], together), was, now, None)
        return [back] if back is not None else []
    steps = []
    for action in _CLIMATE_ORDER:
        if action not in asked:
            continue
        back = inverse(_asked(was, action, asked[action]), was, now, None)
        if back is None:
            return []
        steps.append(back)
    if any(s.action == _PRESET and s.data["preset_mode"] != _NO_PRESET for s in steps):
        # Its own preset has its own temperature; setting one would end the preset again.
        steps = [s for s in steps if s.action != _TEMPERATURE]
    return steps


def as_left(was: State, asked: Asked, state: State) -> bool:
    """Whether a device still stands as the test left it. When not, someone changed it since, and
    it stays as that person left it (E17.5). A thermostat rounds, and a knob on batteries only
    listens now and then: a temperature near what was asked, near what it was before, or between
    the two is the test's own."""
    if not was.entity_id.startswith("climate."):
        left = _left_in(asked)
        return bool(left) and _MOVING.get(state.state, state.state) == left
    preset = asked.get(_PRESET, {}).get("preset_mode")
    if preset is not None:
        now, before = state.attributes.get("preset_mode"), _preset_before(was.attributes)
        if now != preset:
            return (now or _NO_PRESET) == before  # not done yet, or put back already
        return True  # the preset brings its own mode and temperature
    if not any(action in asked for action in _CLIMATE_ORDER[:3]) and state.state != was.state:
        return False  # someone turned it off, or to cooling: a test never does
    for key in _SETPOINTS:
        now, before = state.attributes.get(key), was.attributes.get(key)
        if not _number(now) or not _number(before):
            continue
        wanted = asked.get(_TEMPERATURE, {}).get(key, before)
        low, high = sorted((float(before), float(wanted)))
        if not low - _ROUNDED <= float(now) <= high + _ROUNDED:
            return False
    return True


def dump_way(was: State, asked: Asked) -> dict[str, Any]:
    """A device of a test, for the database."""
    return {"was": kept_before(was), "asked": asked}


def read_way(entity_id: str, raw: Any, now: datetime) -> tuple[State, Asked] | None:
    """A device of a test, from the database; None for what this version cannot read."""
    was, asked = (raw.get("was"), raw.get("asked")) if isinstance(raw, dict) else (None, None)
    if not isinstance(was, dict) or not isinstance(asked, dict):
        return None
    attributes = was.get("attributes")
    state = State(
        entity_id, str(was.get("state")), attributes if isinstance(attributes, dict) else {}, now
    )
    return state, {str(k): dict(v) for k, v in asked.items() if isinstance(v, dict)}


def _asked(was: State, action: str, data: Mapping[str, Any]) -> ActionRequest:
    return ActionRequest(Layer.TEST, was.entity_id, action, dict(data))


def _left_in(asked: Asked) -> str:
    """The state a test left a device in that is on or off, open or closed."""
    if not asked:
        return ""
    action, data = list(asked.items())[-1]
    service = action.partition(".")[2]
    if service == "set_cover_position":
        return "closed" if data.get("position") == 0 else "open"
    if service == "set_percentage":
        return "off" if data.get("percentage") == 0 else "on"
    return {"turn_on": "on", "turn_off": "off", "open_cover": "open", "close_cover": "closed"}.get(
        service, ""
    )


def _preset_before(attrs: Mapping[str, Any]) -> str | None:
    """The preset a thermostat was on, "none" when it had none; None when it cannot go back."""
    preset = attrs.get("preset_mode")
    if preset:
        return str(preset)
    return _NO_PRESET if _NO_PRESET in (attrs.get("preset_modes") or ()) else None


def _setpoints(attrs: Mapping[str, Any], domain: str) -> dict[str, Any]:
    """What it was set to: one temperature, or – a thermostat that keeps between two – both."""
    if _number(attrs.get("temperature")):
        return {"temperature": attrs["temperature"]}
    limits = {k: attrs.get(k) for k in _SETPOINTS[1:]}
    if domain == "climate" and all(_number(v) for v in limits.values()):
        return limits
    return {}


def _number(value: Any) -> TypeGuard[int | float]:
    return isinstance(value, int | float) and not isinstance(value, bool)
