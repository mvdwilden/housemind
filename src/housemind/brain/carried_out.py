"""Did the device really do it? (E1.8, E9.8; design 4.1, step 6)

Home Assistant's "yes" only says that the order was valid. A lamp without power, a curtain motor
that is stuck or a tap that jams gets the same "yes". So HouseMind looks at what the device says
afterwards. Only a clear answer counts: what cannot be seen – a scene, a colour, a device that
never reports back (``assumed_state``) – is neither done nor failed here: ``None``."""

from __future__ import annotations

from datetime import timedelta

from housemind.core.model import State
from housemind.safety.gate import ActionRequest, Layer

QUICK = timedelta(seconds=15)  # a lamp, a plug, a speaker
BY_CLOUD = timedelta(minutes=1)  # through a maker's server
MOVES = timedelta(seconds=90)  # a motor: a curtain, a lock, the main tap
STILL_MOVING = timedelta(minutes=5)  # a motor that says it still turns: at most this long
SLEEPS = timedelta(minutes=10)  # a radiator knob on batteries only listens now and then

_QUICK = frozenset(
    {"light", "switch", "fan", "media_player", "humidifier", "siren", "automation", "input_boolean"}
)
_MOVES = frozenset({"cover", "lock", "valve", "alarm_control_panel"})
_OFF = frozenset({"off", "standby"})


def patience(request: ActionRequest, cloud: bool = False) -> timedelta:
    """How long a device of this kind may take before no answer means that it did nothing."""
    domain = request.entity_id.split(".", 1)[0]
    if domain in _QUICK:
        return BY_CLOUD if cloud else QUICK
    return MOVES if domain in _MOVES else SLEEPS


def carried_out(request: ActionRequest, state: State | None) -> bool | None:
    """Whether ``state`` is what was asked for; None when that cannot be seen."""
    if state is None or state.attributes.get("assumed_state"):
        return None
    if not state.available:
        # Out of reach, so nothing happened. "Unknown" is a device that never told: no answer.
        return False if state.state == "unavailable" else None
    domain, _, service = request.action.partition(".")
    now, data = state.state, request.data
    if domain in _QUICK:
        if service == "turn_off":
            return now in _OFF
        if service == "turn_on":
            return None if data.get("brightness") == 0 else now not in _OFF
        if domain == "media_player" and service in ("media_pause", "media_stop"):
            return now != "playing"
        return None
    if domain in ("cover", "valve"):
        # On its way is enough – what someone does with it then is their own. Not in an
        # emergency: a main tap that jams halfway did not stop the water (E9.8).
        arrived = request.layer is Layer.EMERGENCY
        if service in ("open_cover", "open_valve"):
            return now == "open" or (now == "opening" and not arrived)
        if service in ("close_cover", "close_valve"):
            return now == "closed" or (now == "closing" and not arrived)
        if service == "set_cover_position" and now not in ("opening", "closing"):
            return _near(state.attributes.get("current_position"), data.get("position"), 5)
        return True if service == "set_cover_position" else None
    if domain == "lock":
        return now in ("locked", "locking") if service == "lock" else None
    if domain == "alarm_control_panel":
        return now.startswith(("arm", "pending")) if service.startswith("alarm_arm") else None
    if service == "turn_off":
        return now in _OFF
    if service == "set_hvac_mode":
        return now == data.get("hvac_mode")
    if service == "set_operation_mode":
        return now == data.get("operation_mode")
    if service == "set_temperature":
        return _near(state.attributes.get("temperature"), data.get("temperature"), 0.6)
    if domain == "number" and service == "set_value":
        return _near(now, data.get("value"), 0.5)
    if domain == "select" and service == "select_option":
        return now == data.get("option")
    return None


def on_its_way(state: State | None) -> bool:
    """A motor that says it still turns: neither done nor failed."""
    return state is not None and state.state in ("opening", "closing")


def _near(now: object, asked: object, within: float) -> bool | None:
    try:
        there, wanted = float(str(now)), float(str(asked))
    except ValueError:
        return None
    return abs(there - wanted) <= max(within, abs(wanted) * 0.02)
