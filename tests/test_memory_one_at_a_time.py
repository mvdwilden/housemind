"""One thing at a time in HouseMind's memory (H6). All its work goes over one connection to the
file, each piece in a thread of its own. Two ways one piece could still be busy when the next
began: what the checkpoint gave back stayed open for as long as something held it (this stopped
"Vergeet mij" on a busy computer), and whoever gave up waiting let go of the memory while the
thread was still writing."""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from housemind.memory.database import Database


async def _open(tmp_path: Path) -> Database:
    db = Database(tmp_path / "housemind.db")
    await db.open()
    await db.set_setting("goal", 1)
    return db


async def _rows(db: Database) -> dict[str, str]:
    return {r["key"]: r["value"] for r in await db.fetchall("SELECT key, value FROM settings")}


async def test_after_a_checkpoint_nothing_is_still_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = await _open(tmp_path)
    held: list[Any] = []
    run = db._run

    async def holding(fn: Callable[[sqlite3.Connection], Any]) -> Any:
        held.append(await run(fn))  # a busy thread holds on to what it gave back
        return held[-1]

    monkeypatch.setattr(db, "_run", holding)
    await db.checkpoint()
    await db.transaction(lambda c: c.execute("UPDATE settings SET value = '2'").rowcount)
    await db.set_setting("other", 3)
    assert not [h for h in held if isinstance(h, sqlite3.Cursor)]
    assert await _rows(db) == {"goal": "2", "other": "3"}
    await db.close()


@pytest.mark.parametrize("times", [1, 3])
async def test_who_gives_up_waiting_does_not_let_the_next_one_in(
    tmp_path: Path, times: int
) -> None:
    db = await _open(tmp_path)
    begun, go_on = threading.Event(), threading.Event()

    def slow(conn: sqlite3.Connection) -> None:
        conn.execute("INSERT INTO settings(key, value) VALUES('first', '1')")
        begun.set()
        assert go_on.wait(10)
        conn.execute("INSERT INTO settings(key, value) VALUES('second', '1')")

    first = asyncio.create_task(db.transaction(slow))
    assert await asyncio.to_thread(begun.wait, 10)
    for _ in range(times):  # stopping HouseMind may ask more than once
        first.cancel()
        await asyncio.sleep(0)
    then = asyncio.create_task(
        db.transaction(lambda c: c.execute("UPDATE settings SET value = '9'").rowcount)
    )
    await asyncio.wait({then}, timeout=0.05)
    assert not then.done()  # the file is still being written: wait for it
    go_on.set()
    with pytest.raises(asyncio.CancelledError):
        await first
    assert await then == 3  # and what was begun is there as a whole
    assert await _rows(db) == {"goal": "9", "first": "9", "second": "9"}
    await db.close()


async def test_a_mistake_in_what_nobody_waits_for_stops_nothing(tmp_path: Path) -> None:
    db = await _open(tmp_path)
    begun, go_on = threading.Event(), threading.Event()

    def wrong(conn: sqlite3.Connection) -> None:
        conn.execute("UPDATE settings SET value = '5'")
        begun.set()
        assert go_on.wait(10)
        conn.execute("UPDATE no_such_table SET value = '5'")

    first = asyncio.create_task(db.transaction(wrong))
    assert await asyncio.to_thread(begun.wait, 10)
    first.cancel()
    go_on.set()
    with pytest.raises(asyncio.CancelledError):
        await first
    assert await _rows(db) == {"goal": "1"}  # nothing of it, and the memory goes on
    with pytest.raises(sqlite3.OperationalError):
        await db.execute("UPDATE no_such_table SET value = '5'")
    await db.close()
