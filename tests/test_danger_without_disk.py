"""An emergency message does not depend on the disk (final audit, R3-P2-07; E9.18, E10.33). With a
disk that faltered for a few seconds at the moment of smoke, everyone got the first message, and
whoever missed it got no second one: HouseMind did not know who had it. Real seconds, because the
disk is slow in real time. Each test fails without the change."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

from tests.test_emergency_way import SMOKE, first_message, start, told

TOPIC = f"emergency:{SMOKE}"
PHONES = {"notify.mobile_app_phone_1", "notify.mobile_app_phone_2"}


def _insert(hm: Any, how: str, seconds: float = 1.6) -> Any:
    """Only the writing of a new message: it takes long, or the disk is full."""
    real = hm.db.execute_insert

    async def insert(sql: str, *rest: Any) -> Any:
        if "INTO notifications" in sql:
            if how == "full":
                raise sqlite3.OperationalError("database or disk is full")
            await asyncio.sleep(seconds)
        return await real(sql, *rest)

    hm.db.execute_insert = insert
    return real


async def _ticks(hm: Any, clock: Any, minutes: float) -> None:
    for _ in range(int(minutes * 4)):
        await clock.advance(15)
        await hm.tick()
    await hm.settled()


async def _kept(hm: Any) -> list[Any]:
    rows = await hm.db.fetchall(
        "SELECT id, delivered, resolved_at FROM notifications WHERE topic = ? ORDER BY id", (TOPIC,)
    )
    return list(rows)


def _loud(ha: Any, since: int) -> set[str]:
    """Which phones got the message with its sound, from this one on."""
    return {
        n[0]
        for n in ha.notifications[since:]
        if n[3].get("tag") == TOPIC and n[3].get("push", {}).get("sound") != "none"
    }


@pytest.mark.parametrize("disk", ["slow", "full"])
async def test_the_message_comes_again_after_two_minutes(tmp_path: Path, disk: str) -> None:
    hm, clock, ha = await start(tmp_path)
    real = _insert(hm, disk)
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    assert {n[0] for n in told(ha, TOPIC)} >= PHONES
    await asyncio.sleep(1.2 if disk == "slow" else 0)
    hm.db.execute_insert = real
    first = len(ha.notifications)
    await _ticks(hm, clock, 1.5)
    assert not _loud(ha, first)
    await _ticks(hm, clock, 2)
    assert _loud(ha, first) >= PHONES
    second = len(ha.notifications)
    await _ticks(hm, clock, 3)
    assert not _loud(ha, second)  # once more, not again and again
    await hm.stop()


async def test_who_reacted_is_left_alone(tmp_path: Path) -> None:
    """Reacted before it was on the disk: known all the same when it is."""
    hm, clock, ha = await start(tmp_path)
    assert hm.router is not None
    _insert(hm, "slow")
    await ha.simulate(SMOKE, "on")
    await first_message(ha, TOPIC, time.monotonic())
    await hm.router.acknowledged_topic(TOPIC, "demo-user-1")
    await asyncio.sleep(1.8)
    first = len(ha.notifications)
    await _ticks(hm, clock, 3)
    assert "notify.mobile_app_phone_1" not in _loud(ha, first)
    assert "notify.mobile_app_phone_2" in _loud(ha, first)
    await hm.stop()


async def test_it_is_kept_as_soon_as_it_can_be_with_who_got_it(tmp_path: Path) -> None:
    """For the Logboek and for after a restart; one message, not two."""
    hm, _clock, ha = await start(tmp_path)
    _insert(hm, "slow")
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    await asyncio.sleep(1.8)
    rows = await _kept(hm)
    assert len(rows) == 1 and rows[0]["resolved_at"] is None
    reached = json.loads(rows[0]["delivered"] or "{}")
    assert reached["demo-user-1"] == reached["demo-user-2"] == "push"
    await hm.stop()


@pytest.mark.parametrize("disk", ["slow", "full"])
async def test_when_it_is_over_it_leaves_the_phones_and_stays_closed(
    tmp_path: Path, disk: str
) -> None:
    """Over before it was even kept: taken off every phone, and no open emergency stays behind."""
    hm, clock, ha = await start(tmp_path)
    assert hm.router is not None
    _insert(hm, disk, 2.0)
    await ha.simulate(SMOKE, "on")
    await first_message(ha, TOPIC, time.monotonic())
    await hm.router.resolve(TOPIC, clock.now())
    assert {service for service, tag in ha.cleared if tag == TOPIC} >= PHONES
    await asyncio.sleep(1.5)
    assert all(row["resolved_at"] is not None for row in await _kept(hm))
    await hm.stop()


def _full(hm: Any) -> list[bool]:
    """A disk that takes nothing while this says so."""
    full = [True]
    for name in ("execute", "execute_insert"):
        real = getattr(hm.db, name)

        async def write(sql: str, *rest: Any, real: Any = real) -> Any:
            if full[0]:
                raise sqlite3.OperationalError("database or disk is full")
            return await real(sql, *rest)

        setattr(hm.db, name, write)
    return full


@pytest.mark.parametrize("restart", [False, True])
async def test_a_second_fire_is_told_too(tmp_path: Path, restart: bool) -> None:
    """The end of the first could not be written: it stayed open on the disk, and the next smoke
    was "said already" – no phone got a word. Also after a start in between."""
    hm, clock, ha = await start(tmp_path)
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    assert {n[0] for n in told(ha, TOPIC)} >= PHONES
    full = _full(hm)
    await ha.simulate(SMOKE, "off")
    await hm.settled()
    full[0] = False
    if restart:
        await hm.stop()
        hm = type(hm)(clock, ha, hm.paths)
        await hm.start(autorun=False)
        await hm.settled()
    else:
        await _ticks(hm, clock, 5)
    assert all(row["resolved_at"] is not None for row in await _kept(hm))
    since = len(ha.notifications)
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    assert _loud(ha, since) >= PHONES
    rows = await _kept(hm)
    assert [row["resolved_at"] is None for row in rows] == [False, True]
    await hm.stop()


async def test_a_second_fire_at_once(tmp_path: Path) -> None:
    """Smoke again before anything could be closed."""
    hm, _clock, ha = await start(tmp_path)
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    full = _full(hm)
    await ha.simulate(SMOKE, "off")
    await hm.settled()
    full[0] = False
    since = len(ha.notifications)
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    assert _loud(ha, since) >= PHONES
    assert [row["resolved_at"] is None for row in await _kept(hm)] == [False, True]
    await hm.stop()


async def test_a_restart_in_the_middle_says_nothing_twice(tmp_path: Path) -> None:
    """Still smoke when HouseMind starts again: the same message, not a new one – and whoever
    missed it still gets it once more."""
    hm, clock, ha = await start(tmp_path)
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    await hm.stop()
    since = len(ha.notifications)
    hm = type(hm)(clock, ha, hm.paths)
    await hm.start(autorun=False)
    await hm.settled()
    assert not _loud(ha, since)
    assert len(await _kept(hm)) == 1
    await _ticks(hm, clock, 3)
    assert _loud(ha, since) >= PHONES
    await hm.stop()
