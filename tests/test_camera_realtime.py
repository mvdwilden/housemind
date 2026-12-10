"""A camera says it at once (E9.20, E5.4, E5.5): someone a camera sees is there for as long as
the camera sees them – also a quarter of an hour – and the moment the camera sees no one, no one
is there any more. The lamp then goes on its own wait: at once at 0, after as many minutes as
chosen, else after the few minutes of the knowledge outside or the room's learned wait inside.

What a resident sees in the demo house, with the time machine. Each test fails without the
change: before it a camera held someone about eight minutes from the moment it first saw them –
too short while they stayed, too long after they left."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from housemind.core.clock import SimulatedClock
from housemind.core.model import State
from housemind.demo.houses import load_demo_house
from housemind.ha.fake import FakeHomeAssistant
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind, Paths
from housemind.server import views

ROOT = Path(__file__).resolve().parents[1]
EVENING = datetime(2026, 10, 19, 17, 30, tzinfo=UTC)  # 19:30 in the house, dark
PERSON = "binary_sensor.driveway_person"  # the driveway camera's person detection
MOTION = "binary_sensor.hall_camera_motion"  # the hall camera's own motion, inside
OUTSIDE = "light.driveway"
HALL = "light.hall"


async def start(tmp_path: Path) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    clock = SimulatedClock(EVENING)
    house = load_demo_house("extended", clock, "nl")
    house.ha.states["sun.sun"] = State("sun.sun", "below_horizon", {"elevation": -12.0}, EVENING)
    # The hall's own automation in HA is off: HouseMind does the hall lamp itself (E3.50).
    auto = house.ha.states["automation.hall_light"]
    house.ha.states[auto.entity_id] = State(auto.entity_id, "off", auto.attributes, EVENING)
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    for i in (1, 2):
        await hm.db.execute(
            "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,?,?,?)",
            (f"demo-user-{i}", f"Resident {i}", 4, json.dumps({}), clock.now().isoformat()),
        )
    await hm._refresh_people()
    assert hm.learning is not None
    for skill, area in (
        ("light_on_person_outside", "driveway"),
        ("light_on_entry", "hall"),
        ("light_off_leave", "hall"),
    ):
        hm.learning.steps[(skill, area)] = Step.AUTONOMOUS
    return hm, clock, house.ha


async def walk(hm: HouseMind, clock: SimulatedClock, minutes: float) -> None:
    """The time machine: the house lives on, half a minute at a time."""
    left = minutes * 60
    while left > 0:
        step = min(30.0, left)
        await clock.advance(step)
        await hm.tick()
        left -= step
    await hm.settled()


async def room(hm: HouseMind, area: str) -> dict[str, Any]:
    await hm.settled()
    return next(r for r in views.rooms(hm, "nl", 2) if r["id"] == area)


def on(ha: FakeHomeAssistant, lamp: str) -> bool:
    return ha.states[lamp].state == "on"


async def test_someone_on_camera_is_there_while_seen_and_gone_at_once(tmp_path: Path) -> None:
    hm, clock, ha = await start(tmp_path)
    await ha.simulate(PERSON, "on")
    await ha.simulate(MOTION, "on")
    for _ in range(4):  # a quarter of an hour in sight: still there
        await walk(hm, clock, 4)
        assert (await room(hm, "driveway"))["occupied"]
        assert (await room(hm, "hall"))["occupied"]
    await ha.simulate(PERSON, "off")
    await ha.simulate(MOTION, "off")
    assert not (await room(hm, "driveway"))["occupied"]  # at once, not minutes later
    assert not (await room(hm, "hall"))["occupied"]
    await hm.stop()


async def test_the_light_outside_stays_while_seen_and_goes_on_its_own_wait(
    tmp_path: Path,
) -> None:
    """The driveway lamp goes on for a person in the dark and stays on while the camera sees
    them; then its own wait counts from the moment the camera sees no one: at once at 0."""
    hm, clock, ha = await start(tmp_path)
    assert await hm.off_wait_save(OUTSIDE, 0)
    await ha.simulate(PERSON, "on")
    await hm.settled()
    assert on(ha, OUTSIDE)
    await walk(hm, clock, 10)  # still in sight after ten minutes: the lamp stays on
    assert on(ha, OUTSIDE)
    await ha.simulate(PERSON, "off")
    await walk(hm, clock, 0.5)
    assert not on(ha, OUTSIDE)
    await hm.stop()


async def test_the_light_outside_waits_its_minutes_after_the_camera(tmp_path: Path) -> None:
    """With a wait of its own of two minutes the lamp goes off two minutes after the camera
    sees no one; without one after the few minutes of the knowledge."""
    for own, minutes in ((2, 2.0), (None, 5.0)):
        hm, clock, ha = await start(tmp_path / f"wait{own}")
        if own is not None:
            assert await hm.off_wait_save(OUTSIDE, own)
        await ha.simulate(PERSON, "on")
        await walk(hm, clock, 8)
        await ha.simulate(PERSON, "off")
        await walk(hm, clock, minutes - 1)
        assert on(ha, OUTSIDE), own
        await walk(hm, clock, 1.5)
        assert not on(ha, OUTSIDE), own
        await hm.stop()


async def test_inside_the_lamp_goes_off_at_once_when_the_camera_sees_no_one(
    tmp_path: Path,
) -> None:
    """In the hall the camera's own motion turns the lamp on in the dark; it stays on while
    the camera sees someone, and with a wait of 0 it goes off the moment it sees no one."""
    hm, clock, ha = await start(tmp_path)
    assert await hm.off_wait_save(HALL, 0)
    await ha.simulate(MOTION, "on")
    await walk(hm, clock, 0.5)
    assert on(ha, HALL)
    await walk(hm, clock, 15)
    assert on(ha, HALL)
    await ha.simulate(MOTION, "off")
    await walk(hm, clock, 0.5)
    assert not on(ha, HALL)
    await hm.stop()
