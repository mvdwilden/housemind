"""What each light sensor sees of the day, and the light outside (B-508).

A presence sensor behind a curtain says 0 lux at noon, day after day, and another never more than
20: below the 40 lux that means "dark", so the lamps went on in broad daylight.

Now HouseMind keeps, per light sensor, the most it saw on each of the last days while the sun
was up and no lamp in its room was on:

- a sensor that sees the daylight as most do keeps the usual line (40 lux);
- one that sees it only faintly – behind a curtain, in a corner – gets a line of its own, a
  quarter of what it usually sees by day;
- one that sees nothing of the day is not believed about daylight: the light outside decides
  there – the sun, darker sooner under heavy clouds or rain (the weather in Home Assistant), and
  a camera outside that says it is dark. A small room that may have no window (a toilet, a
  bathroom, a utility room, a garage) keeps believing its sensor: dark there is dark.

Generic: no sensor, brand or room of one house; what a sensor sees is learned in each house.
"""

from __future__ import annotations

import statistics
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo

from housemind.core.model import State
from housemind.ha.adapter import HistoryChange

DAY_SUN = 8.0  # the sun at least this high: day, for what a sensor sees of it
KEEP_DAYS = 14
JUDGE_DAYS = 3  # days seen before a sensor is judged
STANDARD_LUX = 40.0  # "dark" below this, as before, for a sensor that sees the day well
SEES_NOTHING = 10.0  # a sensor whose usual day is below this sees nothing of the day
FAINT_SHARE = 0.25  # a faint sensor: dark below a quarter of its usual day
FAINT_MIN = 2.5
# Rooms that may have no window: there a sensor that sees no day is still right about dark.
MAY_BE_WINDOWLESS = frozenset({"toilet", "bathroom", "utility", "garage"})
# The weather in Home Assistant that makes the inside dark sooner: until the sun is this high.
GLOOMY = frozenset(
    {"cloudy", "fog", "rainy", "pouring", "snowy", "snowy-rainy", "hail", "lightning-rainy"}
)
GLOOMY_SUN = 8.0
DARK_SUN = 3.0


@dataclass
class DaylightSense:
    """Per light sensor the most it saw each day while the sun was up and its room's lamps
    were off – kept for two weeks, over a restart."""

    days: dict[str, dict[str, float]] = field(default_factory=dict)
    changed: bool = False

    def see(self, entity_id: str, lux: float, sun: float | None, lamps_on: bool, day: date) -> None:
        """One look at a light sensor: it counts by day, with no lamp on in its room."""
        if sun is None or sun < DAY_SUN or lamps_on or lux < 0:
            return
        found = self.days.setdefault(entity_id, {})
        key = day.isoformat()
        if lux > found.get(key, -1.0):
            found[key] = round(lux, 1)
            self.changed = True
            if len(found) > KEEP_DAYS:
                for old in sorted(found)[: len(found) - KEEP_DAYS]:
                    del found[old]

    def usual_day(self, entity_id: str) -> float | None:
        """What this sensor usually sees by day (the middle of its days), or None: not seen
        enough days yet."""
        found = self.days.get(entity_id) or {}
        if len(found) < JUDGE_DAYS:
            return None
        return float(statistics.median(found.values()))

    def line(self, entity_id: str, role: str | None) -> float | None:
        """Below which this sensor means "dark": the usual 40 lux, a faint sensor's own line,
        or None – it sees nothing of the day, and the light outside decides."""
        usual = self.usual_day(entity_id)
        if usual is None or usual >= STANDARD_LUX / FAINT_SHARE:
            return STANDARD_LUX
        if usual < SEES_NOTHING:
            return STANDARD_LUX if role in MAY_BE_WINDOWLESS else None
        return max(FAINT_MIN, round(usual * FAINT_SHARE, 1))

    def to_json(self) -> dict[str, dict[str, float]]:
        return {e: dict(sorted(d.items())) for e, d in sorted(self.days.items()) if d}

    @classmethod
    def from_json(cls, raw: object) -> DaylightSense:
        days: dict[str, dict[str, float]] = {}
        if isinstance(raw, dict):
            for entity_id, found in raw.items():
                if isinstance(found, dict):
                    days[str(entity_id)] = {
                        str(k): float(v)
                        for k, v in found.items()
                        if isinstance(v, int | float) and not isinstance(v, bool)
                    }
        return cls(days)


def outside_dark(
    sun: float | None,
    weather: Iterable[str],
    cameras_dark: Iterable[bool],
) -> bool | None:
    """Dark enough for light indoors by the light outside, for a room without a light sensor
    that sees the day: the sun under 3°, or under 8° with heavy clouds or rain; and when the
    cameras outside say it, most of them. None: nothing to go by."""
    seen = list(cameras_dark)
    if seen and sun is not None and DARK_SUN <= sun < GLOOMY_SUN:
        return sum(seen) * 2 > len(seen)  # twilight: the cameras see it
    if sun is None:
        return (sum(seen) * 2 > len(seen)) if seen else None
    if sun < DARK_SUN:
        return True
    return sun < GLOOMY_SUN and any(w in GLOOMY for w in weather)


def seed(
    sense: DaylightSense,
    sensors: Mapping[str, list[str]],
    changes: list[HistoryChange],
    sun_at: Callable[[datetime], float | None],
    tz: tzinfo,
) -> None:
    """What the light sensors saw on the last days, from Home Assistant's history: per sensor
    its readings while the sun was up and no lamp of its room (``sensors``: sensor → lamps)
    was on. ``sun_at``: the sun's height at a moment; ``tz``: the house's time zone."""
    by_entity: dict[str, list[HistoryChange]] = {}
    for change in changes:
        by_entity.setdefault(change.entity_id, []).append(change)

    def on_at(lamp: str, when: datetime) -> bool:
        state = None
        for change in by_entity.get(lamp, ()):
            if change.at > when:
                break
            state = change.state
        return state == "on"

    for sensor, lamps in sensors.items():
        readings = by_entity.get(sensor, [])
        for i, change in enumerate(readings):
            try:
                lux = float(change.state)
            except ValueError:
                continue
            # A reading holds until the next: look at it at its start and each half hour.
            end = readings[i + 1].at if i + 1 < len(readings) else change.at
            moment = change.at
            while True:
                sun = sun_at(moment)
                # Not while a lamp is on, nor a reading from when one was.
                lit = any(on_at(lamp, change.at) or on_at(lamp, moment) for lamp in lamps)
                sense.see(sensor, lux, sun, lit, moment.astimezone(tz).date())
                moment += timedelta(minutes=30)
                if moment >= end:
                    break


def lamplight(states: Mapping[str, State], sensor: str, lamps: Iterable[str]) -> bool:
    """Whether what this sensor says may be a lamp's light: one is on, or went off after the
    sensor last said something – then it still tells of the lamp."""
    told = states.get(sensor)
    return any(
        (lamp := states.get(e)) is not None
        and (lamp.state == "on" or (told is not None and lamp.last_changed > told.last_changed))
        for e in lamps
    )
