"""A device whose id someone changes in Home Assistant is still that device (E3.7).

Home Assistant gives every entity a number that never changes, and an id people may change:
"light.lamp_3" becomes "light.hall". Everything HouseMind keeps is by that id – what an
administrator chose, what it learned, what it did. HouseMind remembers which number had which id,
and when it finds another one, everything it keeps moves to it: in one go, or not at all. Not a
list of places a new one is forgotten in, but every text in the memory as it is.

A new device that was given the id of the old one takes its place, and with it all of this."""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable, Iterable
from pathlib import Path

from housemind.core.model import Entity

_LOGGER = logging.getLogger(__name__)

IDS = "entity_ids"  # the setting: Home Assistant's number → the id it had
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
                sql += f" AND key != '{IDS}'"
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
