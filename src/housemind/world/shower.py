"""Someone in the shower (E3.37, design 92).

Behind a shower curtain or glass, in the steam, a motion or presence sensor often loses the person:
the bathroom looks empty and its light goes out in the middle of a shower. The air says it: in a
bathroom where someone just was, humidity that climbs fast is a shower. From then on someone is
there – until the humidity has stopped climbing for five minutes and fell back a little (the water
is off), did not climb any more for ten, no new reading comes for a while, or after an hour at
most. Then the room's own sensors say it again. A shower raises a bathroom's humidity by 4 to 11
points in a few minutes, jumping up and down by a point on the way; washing hands or a quick wash,
by 2 to 3.

Many presence sensors do see someone under the shower. Then the air is no reason to think someone
is still there: a bathroom dries slowly, and its light burned on for a quarter of an hour after
people had left (23-12-2026). So HouseMind learns it per bathroom, from the showers themselves. A
sensor that saw someone for as long as the humidity climbed sees them: from then on its "nobody"
counts at once, also after a shower. One that lost someone while the water ran on, and saw them
again after, does not: there the air decides, until three showers in a row show otherwise. Not
known yet: "nobody" counts once the humidity went down and did not climb for two minutes.

Generic, no brand or model: every room whose role is a bathroom, with a humidity sensor that
measures the room's air – not one inside a humidifier, an airco or a boiler, and not one an
administrator excluded. The numbers are start values.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from housemind.core.model import HouseModel

RISE = 4.0  # percentage points of humidity …
WITHIN = timedelta(minutes=10)  # … within this long: a shower
FALL = 2.0  # this far below the highest since …
PEAK_QUIET = timedelta(minutes=5)  # … and no new highest for this long: the water is off
NO_HIGHER = timedelta(minutes=10)  # below its highest, and no new highest this long: over too
AGAIN = 2.0  # the water on once more soon after it was off: climbs less, from a damp room
LONGEST = timedelta(minutes=60)  # a shower that never seems to end is not one
QUIET = timedelta(minutes=20)  # no new reading this long: over
SOMEONE_WITHIN = timedelta(minutes=15)  # someone was in the bathroom shortly before
LOST = timedelta(minutes=1)  # a presence sensor that sees nobody this long lost someone
SURE = timedelta(minutes=2)  # not known whether it sees a shower: no climbing this long
SEES = 1  # it saw someone through a whole shower: its "nobody" counts at once
BLIND = -2  # it lost someone who was still there: the air decides


SETTING = "shower_sight"  # bathroom → SEES, BLIND or between, in the database


def sight_from(raw: Any) -> dict[str, int]:
    """What the database says of which presence sensors see a shower; nonsense is nothing."""
    if not isinstance(raw, dict):
        return {}
    return {
        str(area_id): max(BLIND, min(SEES, value))
        for area_id, value in raw.items()
        if isinstance(value, int) and not isinstance(value, bool)
    }


def _value(raw: str) -> float | None:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if 1.0 <= value <= 99.0 else None  # a broken or stuck sensor (E16.6)


def shower_sensors(
    model: HouseModel, bathrooms: Iterable[str], excluded: Iterable[str] = ()
) -> dict[str, str]:
    """The humidity sensors that measure the air of a bathroom: sensor → its room."""
    rooms = set(bathrooms)
    sensors = model.air_sensors(("humidity",), excluded)
    return {entity_id: area_id for entity_id, area_id in sensors.items() if area_id in rooms}


@dataclass(slots=True)
class ShowerWatch:
    sensors: dict[str, str] = field(default_factory=dict)  # humidity sensor → its bathroom
    readings: dict[str, deque[tuple[datetime, float]]] = field(default_factory=dict)
    since: dict[str, datetime] = field(default_factory=dict)  # bathroom → a shower since
    peak: dict[str, float] = field(default_factory=dict)
    peak_at: dict[str, datetime] = field(default_factory=dict)
    top_at: dict[str, datetime] = field(default_factory=dict)  # last as high as its highest
    value: dict[str, float] = field(default_factory=dict)  # its last reading in the shower …
    last: dict[str, datetime] = field(default_factory=dict)  # … and when
    ended: dict[str, datetime] = field(default_factory=dict)  # bathroom → its last shower's end
    # Whether the presence sensor of a bathroom sees someone under the shower, learned from the
    # showers: SEES, BLIND or between. Kept over a restart (setting "shower_sight").
    sight: dict[str, int] = field(default_factory=dict)
    lost: dict[str, datetime] = field(default_factory=dict)  # in this shower: sees nobody since
    through: dict[str, bool] = field(default_factory=dict)  # saw someone since it began
    hidden: set[str] = field(default_factory=set)  # the humidity climbed on after it lost them
    out: set[str] = field(default_factory=set)  # the shower's room, but nobody there any more

    def index(self, sensors: dict[str, str]) -> None:
        self.sensors = dict(sensors)
        for gone in set(self.readings) - set(sensors):
            del self.readings[gone]
        rooms = set(sensors.values())
        for area_id in set(self.since) - rooms:
            self._forget(area_id)
        for area_id in set(self.ended) - rooms:
            del self.ended[area_id]

    def see(self, entity_id: str, raw: str, now: datetime, someone: bool) -> bool:
        """A new reading. ``someone``: someone is, or just was, in that bathroom. True when a
        shower began or ended."""
        area_id = self.sensors.get(entity_id)
        value = _value(raw)
        if area_id is None or value is None:
            return False
        kept = self.readings.setdefault(entity_id, deque())
        kept.append((now, value))
        # The readings of the last ten minutes, and the one in force when they began: a sensor
        # reports a change, so the humidity stayed at that one until the next.
        while len(kept) > 1 and now - kept[1][0] >= WITHIN:
            kept.popleft()
        if area_id in self.since:
            self.last[area_id], self.value[area_id] = now, value
            peak = self.peak.get(area_id, 0.0)
            if value >= peak:
                self.top_at[area_id] = now
            if value > peak:
                lost = self.lost.get(area_id)
                if lost is not None and now - lost >= LOST:
                    self.hidden.add(area_id)  # the water still runs, while it sees nobody
                self.peak[area_id], self.peak_at[area_id] = value, now
            return not self.showering(area_id, now)
        low = min(v for _, v in kept)
        ended = self.ended.get(area_id)
        rise = AGAIN if ended is not None and now - ended < WITHIN else RISE
        if someone and value - low >= rise:
            self.since[area_id] = self.top_at[area_id] = now
            self.peak[area_id], self.peak_at[area_id] = value, now
            self.value[area_id], self.last[area_id] = value, now
            return True
        return False

    def _forget(self, area_id: str) -> None:
        self.peak.pop(area_id, None)
        self.value.pop(area_id, None)
        self.through.pop(area_id, None)
        for when in (self.since, self.peak_at, self.top_at, self.last, self.lost):
            when.pop(area_id, None)
        self.hidden.discard(area_id)
        self.out.discard(area_id)

    def _end(self, area_id: str, now: datetime) -> None:
        lost, peak_at = self.lost.get(area_id), self.peak_at.get(area_id)
        if self.through.get(area_id) and (
            lost is None or peak_at is None or peak_at - lost <= SURE
        ):  # it saw someone for as long as the water ran
            self.sight[area_id] = min(SEES, self.sight.get(area_id, 0) + 1)
        self._forget(area_id)
        self.ended[area_id] = now
        for entity_id, room in self.sensors.items():
            kept = self.readings.get(entity_id)
            if room == area_id and kept:  # a next shower climbs from here, not from before this
                self.readings[entity_id] = deque([kept[-1]])

    def look(self, area_id: str, sees: bool | None, now: datetime) -> None:
        """What the presence sensor of this bathroom says during a shower. ``sees``: someone, or
        nobody; None without a presence sensor that works – then only the air says it."""
        if not self.showering(area_id, now):
            return
        self.through.setdefault(area_id, bool(sees))
        if sees or sees is None:
            lost = self.lost.pop(area_id, None)
            if sees is None or (lost is not None and now - lost >= LOST):
                self.through[area_id] = False  # not all the way: this one says nothing sure
            if sees and area_id in self.hidden:
                self.sight[area_id] = BLIND  # lost while the water ran on, and here after all
            self.hidden.discard(area_id)
            self.out.discard(area_id)
            return
        lost = self.lost.setdefault(area_id, now)
        known = self.sight.get(area_id, 0)
        falling = self.value.get(area_id, 0.0) < self.peak.get(area_id, 0.0)
        still = now - max(lost, self.top_at.get(area_id, lost))
        unsure = known >= 0 and area_id not in self.hidden  # the water did not run on without them
        if known >= SEES or (unsure and falling and still >= SURE):
            self.out.add(area_id)
        else:
            self.out.discard(area_id)

    def sees(self, area_id: str) -> bool:
        """Its presence sensor proved to see someone under the shower."""
        return area_id in self.sensors.values() and self.sight.get(area_id, 0) >= SEES

    def someone(self, area_id: str, now: datetime) -> bool:
        """A shower says someone is in this bathroom, also when no sensor sees them."""
        return self.showering(area_id, now) and area_id not in self.out

    def showering(self, area_id: str, now: datetime) -> bool:
        start = self.since.get(area_id)
        if start is None:
            return False
        peak = self.peak.get(area_id, 0.0)
        value = self.value.get(area_id, peak)
        water_off = (
            now - self.peak_at.get(area_id, start) >= PEAK_QUIET and value <= peak - FALL
        ) or (now - self.top_at.get(area_id, start) >= NO_HIGHER and value < peak)
        if now - start >= LONGEST or now - self.last.get(area_id, start) >= QUIET or water_off:
            self._end(area_id, now)
            return False
        return True

    def rooms(self, now: datetime) -> frozenset[str]:
        return frozenset(a for a in list(self.since) if self.showering(a, now))
