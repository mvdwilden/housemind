"""How many people are home (E3.54, design 176).

A phone says of its owner whether they are home; not everyone has one in Home Assistant. A
presence sensor says that there is someone, seldom how many, and people who sit together are
seen once. So HouseMind adds up the rooms where it sees someone at the same moment, and
remembers it: while no outside door opens and no phone leaves, nobody can be gone, however
quiet it gets (28-12-2026: "one person home" all night, with three asleep).

Only shown and said, never used to decide.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from housemind.core.model import Entity, HouseModel, State
from housemind.knowledge.reading import forgiving, read_yaml
from housemind.knowledge.words import plain

# Seen at the same time for this long: longer than a sensor stays on behind someone who walks
# from one room into the next, and longer than a radar sees somebody twice.
APART_S = 180.0
# After an outside door, or in a house without a sensor on one: who was seen is believed this
# long, then only what is seen since.
AFTER_DOOR = timedelta(hours=1)
LONGEST = timedelta(hours=12)  # with every door shut: not longer after they were last seen
SAME_TRIP = timedelta(minutes=2)  # a door that opens and shuts again is one time
SLEEP_IN = timedelta(hours=4)  # after the house woke up somebody may still be asleep
MOST = 10  # a sensor that says more is no counter of people in a room


@dataclass(frozen=True, slots=True)
class PeopleWords:
    """What a sensor that counts people is called (``knowledge/people.yaml``)."""

    counts: tuple[str, ...] = ()
    follows: tuple[str, ...] = ()
    place: tuple[str, ...] = ()
    never: frozenset[str] = frozenset()

    def counts_people(self, name: str) -> bool:
        said = f" {plain(name)} "
        return any(f" {c} " in said for c in self.counts) and not self.never & set(said.split())

    def followed(self, name: str) -> int | None:
        """ "Target 2 Distance": the second person a radar follows; None for another entity."""
        found = re.search(r"(?<!\w)(\w+) (\d{1,2}) (\w+)$", plain(name))
        if found is None or found.group(1) not in self.follows or found.group(3) not in self.place:
            return None
        return int(found.group(2))


@forgiving
def load_people_words(directories: list[Path]) -> PeopleWords:
    lists: dict[str, list[str]] = {}
    for directory in directories:
        path = directory / "people.yaml"
        if path.is_file():
            for key, words in read_yaml(path).items():
                if isinstance(words, list):
                    lists.setdefault(key, []).extend(plain(str(w)) for w in words)
    return PeopleWords(
        tuple(lists.get("counts", ())),
        tuple(lists.get("follows", ())),
        tuple(lists.get("place", ())),
        frozenset(lists.get("never", ())),
    )


def _number(state: State | None) -> float:
    try:
        return float(state.state) if state is not None else 0.0
    except ValueError:
        return 0.0  # unavailable, unknown


@dataclass(slots=True)
class Counters:
    """Per room the sensors that say how many people they see, and what each says now."""

    counts: dict[str, dict[str, list[str]]] = field(default_factory=dict)  # room, device, ids
    follows: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    # Since when a room has at least so many: a radar often sees one person twice for a moment.
    since: dict[tuple[str, int], datetime] = field(default_factory=dict)

    def index(self, model: HouseModel, words: PeopleWords, area_of: Any) -> None:
        self.counts, self.follows = {}, {}
        for entity in model.entities.values():
            if entity.domain != "sensor" or entity.disabled:
                continue
            if str(entity.capabilities.get("state_class") or "").startswith("total"):
                continue  # it adds up
            where = self._kind(entity, words)
            area = area_of(entity.entity_id) if where is not None else None
            if where is None or area is None:
                continue
            device = entity.device_id or entity.entity_id
            where.setdefault(area.id, {}).setdefault(device, []).append(entity.entity_id)

    def _kind(self, entity: Entity, words: PeopleWords) -> dict[str, dict[str, list[str]]] | None:
        names = (entity.original_name or entity.name or "", entity.translation_key or "")
        if any(words.counts_people(n) for n in names):
            return self.counts
        return self.follows if any(words.followed(n) for n in names) else None

    def look(self, states: Mapping[str, State], now: datetime) -> None:
        """What the sensors say now; called at every round."""
        for area_id in {*self.counts, *self.follows}:
            seen = 0
            for ids in self.counts.get(area_id, {}).values():
                seen = max(seen, *(int(_number(states.get(e))) for e in ids))
            for ids in self.follows.get(area_id, {}).values():
                seen = max(seen, sum(_number(states.get(e)) != 0 for e in ids))
            if seen > MOST:
                seen = 0
            for n in range(1, MOST + 1):
                if n <= seen:
                    self.since.setdefault((area_id, n), now)
                else:
                    self.since.pop((area_id, n), None)

    def of(self, area_id: str, now: datetime) -> int:
        """How many people this room surely has: for three minutes without a break."""
        return max(
            (
                n
                for n in range(1, MOST + 1)
                if (at := self.since.get((area_id, n))) is not None
                and (now - at).total_seconds() >= APART_S
            ),
            default=0,
        )


@dataclass(slots=True)
class HeadCount:
    """How many people were seen at the same time, and until when that holds."""

    # At least so many: until when that holds, and whether an outside door opened since – then
    # one of them may have left.
    seen: dict[int, tuple[datetime, bool]] = field(default_factory=dict)
    door: datetime | None = None  # when an outside door moved last
    phones: int | None = None  # at home, at the last look
    now: int = 0  # what is seen this moment, also what is not remembered

    def look(
        self,
        now: datetime,
        surely: int,
        perhaps: int,
        phones: int,
        door: datetime | None = None,
        *,
        watched: bool = True,
        moving: int = 1,
        abed: bool = False,
    ) -> None:
        """Every round. ``surely`` is remembered; ``perhaps`` – also what may be a pet – only
        counts while it is seen. ``watched``: a sensor says when an outside door opens.
        ``moving``: in how many places someone is this moment; ``abed``: people may be asleep."""
        if self.phones is not None and phones < self.phones:
            gone = self.phones - phones  # so many less, whoever they were among
            self.seen = {n - gone: held for n, held in self.seen.items() if n > gone}
        self.phones = phones
        if door is not None and (self.door is None or door > self.door):
            if self.door is None or door - self.door > SAME_TRIP:
                self._opened(now, door, moving, abed)
            self.door = door
        self.now = max(surely, perhaps)
        until = now + (LONGEST if watched else AFTER_DOOR)
        for n in range(1, surely + 1):
            self.seen[n] = (until, False)

    def _opened(self, now: datetime, door: datetime, moving: int, abed: bool) -> None:
        """An outside door opened: anyone may have left, but who sleeps does not walk out unseen
        (28-12-2026: one went out with the dog at seven, and three asleep became nobody)."""
        sure = max((n for n, (at, left) in self.seen.items() if not left and at >= now), default=0)
        stay = max(0, sure - max(1, moving)) if abed else 0
        for n, (at, left) in self.seen.items():
            if n > stay and not left:
                self.seen[n] = (min(at, door + AFTER_DOOR), True)

    def most(self, now: datetime) -> int:
        """At least so many people are home."""
        return max(self.now, max((n for n, (at, _) in self.seen.items() if at >= now), default=0))

    def clear(self) -> None:
        """Nobody is home."""
        self.seen, self.now = {}, 0

    # -- over a restart -------------------------------------------------------------------

    def kept(self) -> dict[str, Any] | None:
        if not self.seen:
            return None
        return {
            "seen": {str(n): [at.isoformat(), left] for n, (at, left) in sorted(self.seen.items())},
            "door": self.door.isoformat() if self.door else None,
            "phones": self.phones,
        }

    def restore(self, raw: Any) -> None:
        if not isinstance(raw, dict) or not isinstance(raw.get("seen"), dict):
            return
        try:
            self.seen = {
                int(n): (datetime.fromisoformat(str(at)), bool(left))
                for n, (at, left) in raw["seen"].items()
            }
            door = raw.get("door")
            self.door = datetime.fromisoformat(str(door)) if door else None
        except (TypeError, ValueError):
            self.seen, self.door = {}, None
        self.phones = raw["phones"] if isinstance(raw.get("phones"), int) else None


def together(places: Iterable[tuple[set[str], int]]) -> int:
    """People over rooms: rooms that share a sensor are one place, with the most any says."""
    groups: list[tuple[set[str], int]] = []
    for sensors, count in places:
        joined = [g for g in groups if g[0] & sensors]
        merged = (
            set(sensors).union(*(g[0] for g in joined)),
            max([count, *(g[1] for g in joined)]),
        )
        groups = [g for g in groups if not g[0] & sensors] + [merged]
    return sum(count for _, count in groups)
