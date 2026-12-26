"""The sky over the house, for what keeps the sun out (E6.5–E6.7, design 166.2): the wind, whether
it is wet, whether the sun shines and where it stands, and what comes within the hour.

A wind sensor of the house goes before the weather in Home Assistant; what the two say at the
hardest is kept apart (``hardest``), for a sensor may stand still in a storm. Everything about wind
is in km/h here, whatever unit Home Assistant uses. What nobody measures is None: not known, which
is never the same as calm.
"""

from __future__ import annotations

import math
import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from housemind.core.model import Entity, HouseModel, State
from housemind.knowledge.words import has_word
from housemind.world.weather import WET, weather_now

# One of each unit in km/h (Home Assistant's units of speed).
KMH = {
    "km/h": 1.0,
    "m/s": 3.6,
    "mph": 1.609344,
    "kn": 1.852,
    "ft/s": 1.09728,
    "m/min": 0.06,
    "mm/s": 0.0036,
    "in/s": 0.09144,
}
BTU = 3.154591  # one BTU/(h⋅ft²) in W/m²
WET_WEATHER = WET | {"lightning"}
WINDY = frozenset({"windy", "windy-variant"})
WINDY_KMH = 40.0  # "windy" from a source that gives no number
SUNNY = frozenset({"sunny", "partlycloudy"})
MOSTLY_CLOUD = 70.0  # % of the sky: "partly cloudy" from here is no sun
WITHIN = timedelta(hours=1)
MM = 0.3  # an hour with more than a drizzle
CHANCE = 70.0
_DAYS_AHEAD = re.compile(r"\d\s?(d|h|day|hour)\b")  # "Wind 1d": a day in the forecast


@dataclass(frozen=True, slots=True)
class Sky:
    """What it is like outside now. Wind in km/h; the sun in degrees."""

    wind: float | None = None
    gust: float | None = None
    hardest: float | None = None  # the most any source says, a gust included
    wet: bool | None = None
    shining: bool = False
    warmth: float | None = None  # °C, outside
    height: float | None = None  # of the sun, above the horizon
    compass: float | None = None  # where it stands: 0 north, 90 east, 180 south
    soon_wind: float | None = None  # the most within the hour, by the forecast
    soon_gust: float | None = None
    soon_wet: bool = False


@dataclass(slots=True)
class SkyWords:
    """Words from every language file (``daily_words``)."""

    gust: tuple[str, ...] = ()
    not_now: tuple[str, ...] = ()  # a day's highest, an average, a forecast
    rain: tuple[str, ...] = ()


@dataclass(slots=True)
class SkySensors:
    """The house's own sensors for the sky, found once until the house changes."""

    wind: list[str] = field(default_factory=list)
    gust: list[str] = field(default_factory=list)
    rain: list[str] = field(default_factory=list)  # mm an hour, or on while it rains
    sun: list[str] = field(default_factory=list)  # irradiance

    @classmethod
    def find(
        cls, model: HouseModel, words: SkyWords, outside: Collection[str], skip: Collection[str]
    ) -> SkySensors:
        """``outside``: the rooms that are outside – only there "rain" on a moisture sensor is
        rain; in the house it is a leak."""
        found = cls()
        for entity in model.entities.values():
            if entity.domain not in ("sensor", "binary_sensor") or entity.entity_id in skip:
                continue
            if entity.disabled or entity.hidden or entity.entity_category:
                continue
            kind = entity.device_class
            if entity.domain == "binary_sensor":
                area = model.area_of(entity.entity_id)
                if (
                    kind == "moisture"
                    and area is not None
                    and area.id in outside
                    and has_word(_name(entity), words.rain, whole_up_to=4)
                ):
                    found.rain.append(entity.entity_id)
                continue
            if kind not in ("wind_speed", "precipitation_intensity", "irradiance"):
                continue
            name = _name(entity)
            if has_word(name, words.not_now, whole_up_to=4) or _DAYS_AHEAD.search(name):
                continue
            if kind == "wind_speed":
                gusts = has_word(name, words.gust, whole_up_to=4)
                (found.gust if gusts else found.wind).append(entity.entity_id)
            elif kind == "irradiance":
                found.sun.append(entity.entity_id)
            else:
                found.rain.append(entity.entity_id)
        for those in (found.wind, found.gust, found.rain, found.sun):
            those.sort()
        return found


def _name(entity: Entity) -> str:
    return f"{entity.name} {entity.entity_id.split('.', 1)[1]} {entity.translation_key or ''}"


def kmh(value: Any, unit: str | None) -> float | None:
    """A wind speed in km/h; None when it is no number, or in a unit HouseMind does not know."""
    try:
        speed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(speed) or speed < 0:
        return None
    if unit == "Beaufort":
        return 3.01 * speed * math.sqrt(speed)  # the middle of that force
    factor = KMH.get(str(unit))
    return None if factor is None else speed * factor


def clear_sky(height: float) -> float:
    """W/m² on flat ground under a clear sky with the sun at this height (Haurwitz, 1945)."""
    sine = math.sin(math.radians(height))
    return 0.0 if sine <= 0.0 else 1098.0 * sine * math.exp(-0.057 / sine)


def look(
    states: Mapping[str, State],
    sensors: SkySensors,
    chosen: str | None,
    height: float | None,
    compass: float | None,
    forecast: Iterable[Mapping[str, Any]] = (),
    now: datetime | None = None,
) -> Sky:
    """The sky as the house's sensors and its weather in Home Assistant say it."""
    weather = weather_now(states, chosen)
    given = weather.attributes if weather is not None else {}
    unit = given.get("wind_speed_unit") or "km/h"
    said_wind = kmh(given.get("wind_speed"), unit)
    said_gust = kmh(given.get("wind_gust_speed"), unit)
    if weather is not None and weather.state in WINDY and said_wind is None:
        said_wind = WINDY_KMH
    # The house's own sensors go first; how hard its gusts are the weather only says for a house
    # that measures no wind itself.
    own_wind, own_gust = _speeds(states, sensors.wind), _speeds(states, sensors.gust)
    everything = [v for v in (own_wind, own_gust, said_wind, said_gust) if v is not None]
    soon_wind, soon_gust, soon_wet = _soon(forecast, unit, now)
    return Sky(
        wind=said_wind if own_wind is None else own_wind,
        gust=said_gust if own_wind is None and own_gust is None else own_gust,
        hardest=max(everything, default=None),
        wet=_wet(states, sensors.rain, weather),
        shining=_shining(states, sensors.sun, weather, height),
        warmth=_number(given.get("temperature")),
        height=height,
        compass=compass,
        soon_wind=soon_wind,
        soon_gust=soon_gust,
        soon_wet=soon_wet,
    )


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)


def _speeds(states: Mapping[str, State], sensors: Iterable[str]) -> float | None:
    found = [
        speed
        for e in sensors
        if (s := states.get(e)) is not None
        and (speed := kmh(s.state, s.attributes.get("unit_of_measurement"))) is not None
    ]
    return max(found, default=None)


def _wet(states: Mapping[str, State], sensors: Iterable[str], weather: State | None) -> bool | None:
    seen: list[bool] = []
    for entity_id in sensors:
        state = states.get(entity_id)
        if state is None:
            continue
        if state.state in ("on", "off"):
            seen.append(state.state == "on")
            continue
        try:
            seen.append(float(state.state) > 0.0)
        except ValueError:
            continue
    if weather is not None:
        seen.append(weather.state in WET_WEATHER)
    return any(seen) if seen else None


def _shining(
    states: Mapping[str, State],
    sensors: Iterable[str],
    weather: State | None,
    height: float | None,
) -> bool:
    if height is None or height <= 0.0:
        return False
    measured = []
    for entity_id in sensors:
        state = states.get(entity_id)
        try:
            watts = float(state.state) if state is not None else math.nan
        except ValueError:
            continue
        if state is None or not math.isfinite(watts):
            continue
        if str(state.attributes.get("unit_of_measurement") or "").startswith("BTU"):
            watts *= BTU
        measured.append(watts)
    if measured:
        return max(measured) >= 0.5 * clear_sky(height)
    if weather is None or weather.state not in SUNNY:
        return False
    cloud = _number(weather.attributes.get("cloud_coverage"))
    return weather.state == "sunny" or cloud is None or cloud < MOSTLY_CLOUD


def _soon(
    forecast: Iterable[Mapping[str, Any]], unit: str, now: datetime | None
) -> tuple[float | None, float | None, bool]:
    """The hardest wind and gust, and whether it gets wet, in this hour and the next."""
    winds: list[float] = []
    gusts: list[float] = []
    wet = False
    for hour in forecast if now is not None else ():
        try:
            at = datetime.fromisoformat(str(hour.get("datetime")))
        except ValueError:
            continue
        if now is None or at.tzinfo is None or at + WITHIN <= now or at > now + WITHIN:
            continue
        if (wind := kmh(hour.get("wind_speed"), unit)) is not None:
            winds.append(wind)
        if (gust := kmh(hour.get("wind_gust_speed"), unit)) is not None:
            gusts.append(gust)
        chance = _number(hour.get("precipitation_probability"))
        rain = _number(hour.get("precipitation"))
        likely = chance is not None and chance >= CHANCE
        enough = rain is not None and rain >= MM and (chance is None or chance >= 50.0)
        wet = wet or hour.get("condition") in WET_WEATHER or likely or enough
    return max(winds, default=None), max(gusts, default=None), wet


def on_side(compass: float | None, side: float | None, reach: float) -> bool:
    """The sun can shine on what faces this side. A side nobody knows, or no place of the sun:
    then it can."""
    if compass is None or side is None:
        return True
    apart = abs(compass - side) % 360.0
    return min(apart, 360.0 - apart) <= reach


def side_of(text: str, words: Mapping[str, Iterable[str]]) -> float | None:
    """The compass side a name says ("Screen zuidwest", "South blind"); None when it says none
    or two that contradict. ``words``: per side, from every language file."""
    found = {side for side, names in words.items() if has_word(text, names, whole=True)}
    degrees = [SIDES[s] for s in found if s in SIDES]
    if not degrees:
        return None
    x = sum(math.cos(math.radians(d)) for d in degrees)
    y = sum(math.sin(math.radians(d)) for d in degrees)
    if math.hypot(x, y) < 0.5:
        return None  # "noord-zuid"
    return math.degrees(math.atan2(y, x)) % 360.0


SIDES = {
    "north": 0.0,
    "north_east": 45.0,
    "east": 90.0,
    "south_east": 135.0,
    "south": 180.0,
    "south_west": 225.0,
    "west": 270.0,
    "north_west": 315.0,
}
