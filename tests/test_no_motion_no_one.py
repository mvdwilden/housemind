"""No motion is no one, at once (E5.3): the administrator saw in the demo house that a room kept
someone after 'Geen beweging', and after the lamp was put out – a motion sensor's pulse faded for
some eight minutes, a hand on a switch for almost a quarter of an hour. Now what a sensor says is
meant at once. Who sits still keeps the light by the wait of the lamp, not by being "present". A
hand that switches a lamp on is someone for a moment where a sensor can see people; one that
switches it off is no one.

What a resident sees in the demo house: in Play, and with the time machine. Each test fails
without the change."""

from __future__ import annotations

import contextlib
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from housemind.core.clock import DemoClock, SimulatedClock
from housemind.core.model import Source, State
from housemind.demo.houses import load_demo_house
from housemind.demo.play import Play
from housemind.ha.fake import FakeHomeAssistant
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind, Paths
from housemind.server import views

ROOT = Path(__file__).resolve().parents[1]
EVENING = datetime(2026, 10, 19, 17, 30, tzinfo=UTC)  # 19:30 in the house, dark
MOTION = "binary_sensor.toilet_motion"  # the toilet has only a motion sensor
LAMP = "light.toilet"


@contextlib.asynccontextmanager
async def _play(tmp_path: Path) -> AsyncIterator[tuple[HouseMind, Play]]:
    """The extended demo house as the app starts it, its clock standing still (Stop)."""
    clock = DemoClock(EVENING, running=False)
    house = load_demo_house("extended", clock, "nl")
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path), set(house.pet_areas))
    await hm.start()
    play = Play(house, clock, hm, "Europe/Amsterdam", tmp_path / "play.json")
    try:
        yield hm, play
    finally:
        await hm.stop()


async def _room(hm: HouseMind, area: str = "toilet") -> dict[str, Any]:
    await hm.settled()
    return next(r for r in views.rooms(hm, "nl", 2) if r["id"] == area)


async def test_no_motion_is_no_one_at_once(tmp_path: Path) -> None:
    async with _play(tmp_path) as (hm, play):
        await play.control({"do": "presence", "id": MOTION, "on": True})
        assert (await _room(hm))["occupied"]
        await play.control({"do": "presence", "id": MOTION, "on": False})
        toilet = await _room(hm)
        assert not toilet["occupied"]  # at once, also while the clock stands still
        assert toilet["summary"].startswith("Niemand")


async def test_a_lamp_put_out_is_no_one(tmp_path: Path) -> None:
    async with _play(tmp_path) as (hm, play):
        await play.control({"do": "switch", "id": LAMP, "on": True, "by": "wall"})
        assert (await _room(hm))["occupied"]  # someone put it on
        await play.control({"do": "switch", "id": LAMP, "on": False, "by": "wall"})
        assert not (await _room(hm))["occupied"]  # out, and the sensor sees no one


async def _house(tmp_path: Path) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    clock = SimulatedClock(EVENING)
    house = load_demo_house("extended", clock, "nl")
    house.ha.states["sun.sun"] = State("sun.sun", "below_horizon", {"elevation": -12.0}, EVENING)
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    for i in (1, 2):
        await hm.db.execute(
            "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,?,?,?)",
            (f"demo-user-{i}", f"Resident {i}", 4, json.dumps({}), clock.now().isoformat()),
        )
    await hm._refresh_people()
    assert hm.learning is not None
    for skill in ("light_on_entry", "light_off_leave"):
        hm.learning.steps[(skill, "toilet")] = Step.AUTONOMOUS
    return hm, clock, house.ha


async def _walk(hm: HouseMind, clock: SimulatedClock, minutes: float) -> None:
    """The time machine: the house lives on, half a minute at a time."""
    left = minutes * 60
    while left > 0:
        step = min(30.0, left)
        await clock.advance(step)
        await hm.tick()
        left -= step
    await hm.settled()


async def test_a_lamp_put_on_by_hand_is_someone_for_a_moment(tmp_path: Path) -> None:
    hm, clock, ha = await _house(tmp_path)
    await ha.simulate(LAMP, "on", by=Source.PHYSICAL)
    assert (await _room(hm))["occupied"]
    await _walk(hm, clock, 1)  # the motion sensor saw no one stay
    assert not (await _room(hm))["occupied"]
    assert ha.states[LAMP].state == "on"  # what the hand did stays
    await hm.stop()


async def test_who_sits_still_keeps_the_light_by_its_wait(tmp_path: Path) -> None:
    hm, clock, ha = await _house(tmp_path)
    await ha.simulate(MOTION, "on")
    await hm.settled()
    assert ha.states[LAMP].state == "on"
    await ha.simulate(MOTION, "off")
    assert not (await _room(hm))["occupied"]  # the sensor saw no one: no one, at once
    await _walk(hm, clock, 2.5)  # sitting still: the lamp waits its few minutes first
    assert ha.states[LAMP].state == "on"
    await _walk(hm, clock, 2.5)  # then it goes out, not some eight minutes later
    assert ha.states[LAMP].state == "off"
    await hm.stop()


async def test_walking_through_quickly_still_gets_light_at_once(tmp_path: Path) -> None:
    """In and out again before the sensor could see the lamp come on: with no motion no one at
    once, such a visit ended in the same look that first saw the light, and counted as walking
    through in the dark – after a few times the light waited ten seconds (E3.33)."""
    hm, clock, ha = await _house(tmp_path)
    for _ in range(12):
        await ha.simulate(MOTION, "on")
        await hm.settled()
        assert ha.states[LAMP].state == "on"  # at once, every time
        await ha.simulate(MOTION, "off")
        await _walk(hm, clock, 6)
        assert ha.states[LAMP].state == "off"
    await hm.stop()
