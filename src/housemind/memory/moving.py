"""A device whose id someone changes in Home Assistant is still that device (E3.7).

Home Assistant gives every entity a number that never changes, and an id people may change:
"light.lamp_3" becomes "light.hall". Everything HouseMind keeps is by that id – what an
administrator chose, what it learned, what it did. HouseMind remembers which number had which id,
and when it finds another one, everything it keeps moves to it: in one go, or not at all. Not a
list of places a new one is forgotten in, but every text in the memory as it is.

A new device that was given the id of the old one takes its place, and with it all of this. So
does one that gets the name of a device that went, in the same room (R3-P2-26): somebody who puts
a new lamp where the old one hung calls it the same, and "Met rust laten" was gone without a word.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from housemind.core.model import Entity, HouseModel

_LOGGER = logging.getLogger(__name__)

IDS = "entity_ids"  # the setting: Home Assistant's number → the id it had
PLACES = "entity_places"  # the setting: number → where and what it is, since when, until when
REPLACED = "entity_replaced"  # the setting: old id → new id, after a yes, for the next start
NOT_REPLACED = "entity_not_replaced"  # the setting: old id → new id that is something else
# What a person sets something for, or HouseMind learns something of.
KEPT = frozenset(
    {
        *("light", "switch", "cover", "climate", "fan", "humidifier", "water_heater", "vacuum"),
        *("media_player", "lock", "valve", "siren", "camera", "binary_sensor"),
    }
)
WAITS = timedelta(days=30)  # as long as what was learned for a room waits for a device (E3.9)
BESIDE = timedelta(days=14)  # the new one may have hung next to the old one for a while
AT_ONCE = 50  # ids in one question to the database
MARK = re.compile("\x02\\d+\x03")  # halfway: what no id and no text has


def ids_of(entities: Iterable[Entity]) -> dict[str, str]:
    """Number → id, for what Home Assistant keeps in its registry."""
    return {e.registry_id: e.entity_id for e in entities if e.registry_id != e.entity_id}


def moved(before: dict[str, str], now: dict[str, str]) -> dict[str, str]:
    """Old id → new id. An id that another device has now, one HouseMind did not know, is that
    device's: it replaced the old one."""
    replaced = {entity_id for number, entity_id in now.items() if number not in before}
    return {
        old: now[number]
        for number, old in before.items()
        if number in now and now[number] != old and old not in replaced
    }


@dataclass(frozen=True, slots=True)
class Place:
    """One device as a person knows it: what kind, in which room, and its name."""

    kind: str
    area: str
    name: str
    entity_id: str
    seen: str  # the day HouseMind first saw it
    gone: str = ""  # the day it was not there any more

    @property
    def spot(self) -> tuple[str, str, str]:
        return self.kind, self.area, self.name


def places(raw: Any) -> dict[str, Place]:
    found = {}
    for number, row in (raw if isinstance(raw, dict) else {}).items():
        if isinstance(row, list) and len(row) == 6 and all(isinstance(x, str) for x in row):
            found[str(number)] = Place(*row)
    return found


def dump_places(now: dict[str, Place]) -> dict[str, list[str]]:
    return {
        n: [p.kind, p.area, p.name, p.entity_id, p.seen, p.gone] for n, p in sorted(now.items())
    }


def look(before: dict[str, Place], model: HouseModel, today: date) -> dict[str, Place]:
    """Every device now, and those that went less than a month ago."""
    day, found = today.isoformat(), {}
    for entity in model.entities.values():
        area = model.area_of(entity.entity_id)
        if entity.domain not in KEPT or area is None or entity.registry_id == entity.entity_id:
            continue
        if entity.hidden or entity.disabled or entity.entity_category:
            continue
        old = before.get(entity.registry_id)
        name = " ".join((entity.name or "").casefold().split())
        seen = old.seen if old is not None else day
        kind = entity.domain
        if entity.domain in ("binary_sensor", "cover"):  # a smoke detector is no leak sensor
            kind = f"{entity.domain}.{entity.device_class or ''}"
        found[entity.registry_id] = Place(kind, area.id, name, entity.entity_id, seen)
    numbers = {e.registry_id for e in model.entities.values()}
    for number, old in before.items():
        if number in found or number in numbers:
            continue  # there, or there and hidden: not gone
        left = old if old.gone else replace(old, gone=day)
        if today - date.fromisoformat(left.gone) <= WAITS:
            found[number] = left
    return found


def replaced(now: dict[str, Place]) -> dict[str, str]:
    """Old id → new id, for a device that went and one that came: the same kind, in the same room,
    with the same name. Only when there is one of each, and the new one is newer."""
    out: dict[str, str] = {}
    gone: dict[tuple[str, str, str], list[str]] = {}
    here: dict[tuple[str, str, str], list[str]] = {}
    for number, place in now.items():
        (gone if place.gone else here).setdefault(place.spot, []).append(number)
    for spot, numbers in gone.items():
        new = here.get(spot, [])
        if len(numbers) != 1 or len(new) != 1 or not spot[2]:
            continue
        old, came = now[numbers[0]], now[new[0]]
        in_time = date.fromisoformat(came.seen) >= date.fromisoformat(old.gone) - BESIDE
        if came.seen > old.seen and in_time and came.entity_id != old.entity_id:
            out[old.entity_id] = came.entity_id
    return out


def _changer(ids: dict[str, str]) -> Callable[[str], str]:
    """Every whole id in a text: not "light.hall" in "light.hall_2"."""
    longest = sorted(ids, key=len, reverse=True)
    found = re.compile(rf"(?<![\w.])(?:{'|'.join(map(re.escape, longest))})(?!\w)")
    return lambda text: found.sub(lambda m: ids[m.group()], text)


def _texts(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    """Every column that holds text, of every table."""
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite%'"
    ).fetchall()
    return [
        (table, column[1])
        for (table,) in tables
        for column in conn.execute(f"PRAGMA table_info({table})").fetchall()
        if str(column[2]).upper() == "TEXT"
    ]


def _where(column: str, ids: list[str]) -> str:
    if column == "entity_id":
        return f"{column} IN ({','.join('?' * len(ids))})"  # with its index: a month of events
    return " OR ".join([f"instr({column}, ?)"] * len(ids))


def used(conn: sqlite3.Connection, ids: Iterable[str]) -> bool:
    """HouseMind keeps something of one of these."""
    every = sorted(ids)
    for table, column in _texts(conn):
        for start in range(0, len(every), AT_ONCE):
            some = every[start : start + AT_ONCE]
            sql = f"SELECT 1 FROM {table} WHERE ({_where(column, some)})"  # noqa: S608
            if table == "settings":
                sql += f" AND key NOT IN ('{IDS}', '{PLACES}', '{REPLACED}', '{NOT_REPLACED}')"
            if conn.execute(sql, some).fetchone() is not None:
                return True
    return False


def move(conn: sqlite3.Connection, ids: dict[str, str]) -> None:
    """Everything of the old ids to the new ones. In two steps, by way of a mark no id can have:
    two devices may have changed ids with each other."""
    marks = {old: f"\x02{n}\x03" for n, old in enumerate(sorted(ids))}
    there = {marks[old]: new for old, new in ids.items()}
    conn.create_function("to_mark", 1, _changer(marks), deterministic=True)
    conn.create_function(
        "to_id", 1, lambda text: MARK.sub(lambda m: there[m.group()], text), deterministic=True
    )
    columns = _texts(conn)
    for table, column in columns:
        for start in range(0, len(marks), AT_ONCE):
            some = sorted(marks)[start : start + AT_ONCE]
            conn.execute(
                f"UPDATE OR REPLACE {table} SET {column} = to_mark({column}) "  # noqa: S608
                f"WHERE {_where(column, some)}",
                some,
            )
    for table, column in columns:
        conn.execute(
            f"UPDATE OR REPLACE {table} SET {column} = to_id({column}) "  # noqa: S608
            f"WHERE instr({column}, char(2))"
        )


def move_in_files(folder: Path, ids: dict[str, str]) -> None:
    """The snapshots of what was learned: put back later, they fit the house as it is then."""
    marks = {old: f"\x02{n}\x03" for n, old in enumerate(sorted(ids))}
    there = {marks[old]: new for old, new in ids.items()}
    change = _changer(marks)
    for path in folder.glob("*.json"):
        try:
            text = path.read_text(encoding="utf-8")
            new = MARK.sub(lambda m: there[m.group()], change(text))
            if new != text:
                path.write_text(new, encoding="utf-8")
        except (OSError, ValueError):
            _LOGGER.warning("A snapshot of what was learned could not be brought up to date")
