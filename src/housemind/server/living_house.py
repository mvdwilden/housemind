"""The living house (E11.54): the house itself on the screen, as it is now.

The drawing on the wall tablet and on Huis shows the real weather and where the sun is, the
lamps that are on behind the windows, the curtains that are closed, and the solar panels, the
home battery, the charge point, the garage, the terrace and the garden – each only if this house
has them. Everything comes from
what Home Assistant already knows; what is not known is simply left out of the drawing. It
only looks: nothing here switches anything.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from housemind.brain.functions import UNKNOWN
from housemind.brain.room_drawings import OUTDOOR_PARTS
from housemind.core.model import Area, State
from housemind.runtime import HouseMind
from housemind.safety.gate import Outcome
from housemind.world.sun import elevation, horizon_and_noon
from housemind.world.weather import NOTHING, weather_now

# Which window of the drawing a room looks out of, by the role of the room. Every room indoors
# has one, so any lamp that is on lights a window; "other" goes with the living room.
WINDOWS = {
    "bedroom": "bedroom",
    "living": "living",
    "dining": "living",
    "other": "living",
    "bathroom": "bathroom",
    "toilet": "bathroom",
    "utility": "bathroom",
    "child_bedroom": "upstairs",
    "guest_room": "upstairs",
    "office": "upstairs",
    "kitchen": "kitchen",
    "hall": "door",
    "garage": "outside",  # the lamp at the front door, for what is not drawn as a place of its own
    "outside": "outside",
}
NOT_CURTAINS = frozenset({"garage", "gate", "door", "awning", "damper", "window"})
GARAGE_DOOR = {"cover": ("garage",), "binary_sensor": ("garage_door",)}
DIMMED = 45.0  # % – at most this: a window with a soft glow
HIGH = 45.0  # degrees – from here the sun stands high
MIDDLE = 50.0  # degrees – how far north a house is taken to be whose place is not known
JUST = timedelta(seconds=20)  # what HouseMind just did still shows as a small light
CHARGES = 50.0  # watts – less is only standby
SYNODIC = 29.530588853  # days from one new moon to the next
NEW_MOON = date(2000, 1, 6)

_DAY: dict[tuple[float, float, date, str], tuple[datetime, datetime, datetime]] = {}


def weather_state(hm: HouseMind) -> State | None:
    """The weather of the house, from the source the morning briefing goes by too (E10.11): one
    that agrees with itself. Says that one nothing now, then the first that says something."""
    assert hm.world is not None
    return weather_now(hm.world.states, hm._briefing_weather)


def weather_text(hm: HouseMind, lang: str) -> str | None:
    """ "12 °C, sunny", in the language and the unit of the house."""
    state = weather_state(hm)
    if state is None:
        return None
    temp = state.attributes.get("temperature")
    if not isinstance(temp, int | float):
        return None
    return hm.languages.text(
        lang,
        "tablet.weather",
        temp=hm.languages.degrees(lang, float(temp), 0),
        condition=hm.languages.text(lang, f"weather.{state.state}"),
    )


def _sun_day(
    place: tuple[float, float], day: date, zone: Any
) -> tuple[datetime, datetime, datetime]:
    """Sunrise, the middle of the day and sunset: worked out once a day, not for every screen."""
    key = (*place, day, str(zone))
    if key not in _DAY:
        rise, noon, sets, _ = horizon_and_noon(*place, day, zone)
        if len(_DAY) > 8:
            _DAY.clear()
        _DAY[key] = (rise, noon, sets)
    return _DAY[key]


def moon_phase(day: date) -> float:
    """0 and 1: new moon, 0.5: full moon."""
    return round(((day - NEW_MOON).days % SYNODIC) / SYNODIC, 2)


def _place(hm: HouseMind) -> tuple[float, float]:
    """Where the house is; without that, as in a demo house, somewhere in its time zone – so the
    drawing follows the clock of the house, also when that one is moved."""
    assert hm.world is not None
    if hm.world.location is not None:
        return hm.world.location
    zone = hm.world.tz
    offset = datetime(hm.clock.now().year, 1, 15, 12, tzinfo=zone).utcoffset() or timedelta()
    return MIDDLE, offset / timedelta(hours=1) * 15


def sun_view(hm: HouseMind, lang: str) -> dict[str, Any]:
    """Where the sun is: its height, how far it is on its way from sunrise (0) to sunset (1) –
    or, at night, how far the night is – and one sentence."""
    assert hm.world is not None
    place = _place(hm)
    now = hm.clock.now()
    height = elevation(*place, now)
    zone = hm.world.tz
    local = now.astimezone(zone)
    rise, noon, sets = _sun_day(place, local.date(), zone)
    top = elevation(*place, noon)
    # Far north the sun stays up or down for weeks: no sunrise or sunset to speak of. Nor is
    # there for a house whose place is not known.
    real = (
        hm.world.location is not None
        and abs(elevation(*place, rise)) < 2
        and abs(elevation(*place, sets)) < 2
    )
    day = rise <= now <= sets
    if day:
        way = (now - rise) / (sets - rise)
        word, at = "sets", sets
        if sets - now <= timedelta(minutes=45):
            word = "setting"
        elif now - rise <= timedelta(minutes=30):
            word = "rising"
        elif height >= HIGH and height >= top - 8:
            word = "high"
    elif now > sets:
        after = _sun_day(place, local.date() + timedelta(days=1), zone)[0]
        way = (now - sets) / (after - sets)
        word, at = ("gone" if now - sets <= timedelta(minutes=30) else "rises"), after
    else:
        before = _sun_day(place, local.date() - timedelta(days=1), zone)[2]
        way = (now - before) / (rise - before)
        word, at = ("rising" if rise - now <= timedelta(minutes=30) else "rises"), rise
    text = hm.languages.text(
        lang, f"living_house.sun.{word}", time=at.astimezone(zone).strftime("%H:%M")
    )
    return {
        "height": round(height, 1),
        "top": round(top, 1),
        "day": day,
        "way": round(max(0.0, min(1.0, way)), 3),
        # The colours of the dawn, or of the evening.
        "morning": now < noon if day else way >= 0.5,
        "moon": moon_phase(local.date()),
        "text": text if real else None,
    }


def places(hm: HouseMind, area: Area) -> tuple[str, ...]:
    """Where a room is in the drawing: the garage, the terrace, the garden, or a window."""
    role = hm.area_roles.get(area.id, "other")
    return hm.room_drawings.outdoors(area, role) or (WINDOWS.get(role, "living"),)


def windows(hm: HouseMind) -> dict[str, dict[str, Any]]:
    """Per window of the drawing: ``light`` 0 (off), 1 (soft) or 2 (on), ``closed`` True or
    False (None: no curtains there), and whether someone is there. The garage, the terrace and
    the garden are among them only in a house that has them; of a garage ``closed`` is its door."""
    assert hm.world is not None
    snap = hm.world.look(hm.clock.now())  # a screen only looks
    leds = hm.world.status_led_ids
    functions = hm.world.functions
    states = hm.world.states
    out: dict[str, dict[str, Any]] = {
        name: {"light": 0, "closed": None, "someone": False}
        for name in dict.fromkeys(
            (*WINDOWS.values(), *(n for area in hm.model.areas.values() for n in places(hm, area)))
        )
    }
    curtains: dict[str, list[bool]] = {}
    for entity in hm.model.entities.values():
        state = states.get(entity.entity_id)
        if state is None:
            continue
        if entity.device_class in GARAGE_DOOR.get(entity.domain, ()):
            if state.state not in NOTHING:  # wherever Home Assistant has it: at the garage or not
                shut = state.state in ("closed", "closing", "off")
                curtains.setdefault("garage", []).append(shut)
            continue
        lamp = hm.is_lamp(entity.entity_id)  # also one behind a switch or plug (E5.33)
        if not lamp and entity.domain != "cover":
            continue
        area = hm.model.area_of(entity.entity_id)
        if area is None:
            continue
        names = places(hm, area)
        if lamp:
            if state.state != "on" or entity.entity_id in leds:
                continue
            if functions.get(entity.entity_id, UNKNOWN) in ("status_light", "setting"):
                continue
            level = state.attributes.get("brightness")
            pct = float(level) * 100 / 255 if isinstance(level, int | float) else 100.0
            for name in names:
                out[name]["light"] = max(out[name]["light"], 1 if pct <= DIMMED else 2)
        elif entity.device_class not in NOT_CURTAINS and state.state not in NOTHING:
            for name in names:
                if name not in OUTDOOR_PARTS:
                    curtains.setdefault(name, []).append(state.state in ("closed", "closing"))
    for name, closed in curtains.items():
        if name in out:  # a garage door, in a house without a garage in the drawing
            out[name]["closed"] = all(closed)
    for area in hm.model.areas.values():
        if snap.occupied(area.id):
            for name in places(hm, area):
                out[name]["someone"] = True
    return out


def just_did(hm: HouseMind) -> dict[str, Any] | None:
    """The lamp or the curtain HouseMind just switched: its window, and when. The screen lets a
    small light go there, once."""
    now = hm.clock.now()
    for decision in reversed(hm.status.thoughts):
        if now - decision.at > JUST:
            return None
        entity_id = decision.request.entity_id
        if decision.outcome is not Outcome.EXECUTED:
            continue
        if entity_id.partition(".")[0] not in ("light", "cover"):
            continue
        area = hm.model.area_of(entity_id)
        if area is not None:
            return {"window": places(hm, area)[0], "at": decision.at.isoformat()}
    return None


def energy_view(hm: HouseMind, live: dict[str, Any] | None) -> dict[str, Any]:
    """What this house has: solar panels, a home battery, a charge point – with what they do
    now. A part the house does not have is not in it, so the drawing leaves it out."""
    if hm.energy is None or live is None:
        return {}
    setup = hm.energy.setup
    has = setup.summary()
    charger = bool(setup.chargers or setup.charger_power or setup.car_plugged)
    out: dict[str, Any] = {}
    if has["solar"]:
        watts = live["solar"]
        out["solar"] = {"watts": None if watts is None else _round(max(0, watts))}
    if has["battery"]:
        full = [b["pct"] for b in live["batteries"] if b["pct"] is not None]
        flow = [b["watts"] for b in live["batteries"] if b["watts"] is not None]
        out["battery"] = {
            "pct": round(sum(full) / len(full)) if full else None,
            "watts": _round(sum(flow)) if flow else None,  # + charging, − giving back
        }
    if charger:
        cars = live["cars"]
        # A car that charges is there, also without a sensor for the plug.
        here = [
            c
            for c in cars
            if c["plugged"] or (c["plugged"] is None and (c["watts"] or 0) >= CHARGES)
        ]
        full = [c["pct"] for c in here if c["pct"] is not None]
        out["charger"] = {
            "car": bool(here),
            "pct": full[0] if full else None,
            "watts": _round(sum(c["watts"] or 0 for c in cars)),
        }
    return out


def _round(watts: float) -> int:
    """To 100 watts: the drawing shows 1.2 kW, so a smaller change is no new picture."""
    return round(watts / 100) * 100


def living_house(
    hm: HouseMind, lang: str, live: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """The house as it is now, for the drawing; ``live``: the energy now, as on Energie."""
    if hm.world is None:
        return None
    state = weather_state(hm)
    return {
        "weather": state.state if state is not None else None,
        "weatherText": weather_text(hm, lang),
        "sun": sun_view(hm, lang),
        "windows": windows(hm),
        "energy": energy_view(hm, live),
        "did": just_did(hm),
    }
