"""Being home and going to sleep in houses unlike the demo house: without phones, without
sensors, with only a motion sensor, with people who sleep by day, with a pet and a child
(audit of 0.4.58, round 2: P1-04, P1-05, P2-13, P2-19)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.rhythm import Rhythm
from housemind.core.clock import SimulatedClock
from housemind.core.model import Source
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind
from housemind.world.calendar import DayType
from housemind.world.house_mode import HouseMode, HouseModeMachine, ModeInputs
from tests.own_house import DIM, ZONE, at, begin, make

ROOMS = {"living": "Woonkamer", "hall": "Hal", "bedroom": "Slaapkamer", "kitchen": "Keuken"}
LAMPS = [
    (f"light.{room}", room, f"Lamp {name.lower()}", "off", None, DIM)
    for room, name in ROOMS.items()
]
SENSORS = [
    ("binary_sensor.living_presence", "living", "Aanwezigheid", "off", "occupancy", None),
    ("binary_sensor.hall_motion", "hall", "Beweging hal", "off", "motion", None),
    ("binary_sensor.kitchen_motion", "kitchen", "Beweging keuken", "off", "motion", None),
    ("binary_sensor.front_door", "hall", "Voordeur", "off", "door", None),
]
TV = ("media_player.tv", "living", "TV", "off", "tv", None)
CURTAIN = ("cover.living", "living", "Gordijn", "open", "curtain", None)


async def until(
    hm: HouseMind,
    clock: SimulatedClock,
    when: datetime,
    step: float = 30,
    watch: Callable[[], None] | None = None,
) -> None:
    while clock.now() < when:
        await clock.advance(min(step, (when - clock.now()).total_seconds()))
        await hm.tick()
        if watch is not None:
            watch()


async def _modes(
    hm: HouseMind, clock: SimulatedClock, moment: datetime, step: float = 60
) -> list[HouseMode]:
    seen: list[HouseMode] = []

    def watch() -> None:
        assert hm.world is not None
        mode = hm.world.modes.mode
        if not seen or seen[-1] is not mode:
            seen.append(mode)

    await until(hm, clock, moment, step=step, watch=watch)
    return seen


@pytest.mark.parametrize("people", [(), ("unknown",), ("unavailable",)])
async def test_a_house_without_phones_is_lived_in(tmp_path: Path, people: tuple[str, ...]) -> None:
    """E3.31, E3.39: no person in Home Assistant, or none with a phone that says where they are.
    Such a house was Away from the first minute: no light, no warmth, never asleep."""
    clock = SimulatedClock(at(10, 17))
    ha = make(clock, ROOMS, [*LAMPS, *SENSORS], people)
    hm = await begin(ha, clock, tmp_path, autonomous=False)
    assert hm.learning is not None and hm.world is not None
    hm.learning.steps[("light_on_entry", "living")] = Step.AUTONOMOUS
    await ha.simulate("binary_sensor.living_presence", "on")
    assert await _modes(hm, clock, at(10, 23)) == [HouseMode.HOME]
    assert ha.states["light.living"].state == "on" and hm._learns_now()
    await ha.simulate("binary_sensor.living_presence", "off")
    assert (await _modes(hm, clock, at(11, 6)))[-1] is HouseMode.SLEEP
    await ha.simulate("binary_sensor.kitchen_motion", "on")
    assert (await _modes(hm, clock, at(11, 9, 30)))[-1] is HouseMode.HOME
    # Out through the front door, after the hour people are up, and then nobody: away. Someone
    # back: home.
    await ha.simulate("binary_sensor.kitchen_motion", "off")
    await ha.simulate("binary_sensor.front_door", "on")
    await ha.simulate("binary_sensor.front_door", "off")
    assert (await _modes(hm, clock, at(11, 11)))[-1] is HouseMode.AWAY
    await ha.simulate("binary_sensor.front_door", "on")
    await ha.simulate("binary_sensor.hall_motion", "on")
    assert (await _modes(hm, clock, at(11, 11, 2)))[-1] is HouseMode.HOME
    await hm.stop()


async def test_the_administrators_hear_once_that_nobody_can_be_followed(tmp_path: Path) -> None:
    """E3.31: after a day the administrators hear why the house goes by its sensors and what they
    can do about it – once, not every day. Vesta does not claim one person is home."""
    clock = SimulatedClock(at(10, 9))
    ha = make(clock, ROOMS, [*LAMPS, *SENSORS], ("unknown",))
    hm = await begin(ha, clock, tmp_path)

    async def told() -> int:
        found = await hm.db.fetchone(
            "SELECT COUNT(*) AS n FROM notifications WHERE topic='no_phone'"
        )
        return int(found["n"]) if found else 0

    await until(hm, clock, at(10, 21), step=900)
    assert await told() == 0  # perhaps the phones still have to report
    await until(hm, clock, at(11, 12), step=900)
    assert await told() == 1
    for lang in ("nl", "en", "de", "fr"):
        assert "Home Assistant" in hm.languages.text(lang, "notify.no_phone")
        said = hm.knowing._home(lang, None)
        assert said and not said.startswith("know_") and "{" not in said
    await ha.simulate("binary_sensor.kitchen_motion", "on")
    await until(hm, clock, at(11, 12, 5))
    assert hm.world is not None and hm.world.people_shown(clock.now()) == (1, True)
    await until(hm, clock, at(14, 12), step=1800)
    assert await told() == 1
    await hm.stop()


async def test_sitting_still_before_the_television_is_no_sleeping(tmp_path: Path) -> None:
    """E3.46, E3.47: with only a motion sensor someone who sits still is not seen. The house went
    to sleep at half past nine with the television on, put the lamp out and shut the curtains."""
    clock = SimulatedClock(at(10, 19))
    motion = ("binary_sensor.living_motion", "living", "Beweging", "off", "motion", None)
    ha = make(clock, ROOMS, [*LAMPS, motion, TV, CURTAIN])
    hm = await begin(ha, clock, tmp_path, autonomous=False)
    assert hm.learning is not None and hm.world is not None
    for skill in ("light_off_sleep", "covers_close_sleep"):
        hm.learning.steps[(skill, "living")] = Step.AUTONOMOUS
    await ha.simulate("light.living", "on", {"brightness": 200}, by=Source.PHYSICAL)
    await ha.simulate("media_player.tv", "playing")
    await ha.simulate("binary_sensor.living_motion", "on")
    await clock.advance(30)
    await ha.simulate("binary_sensor.living_motion", "off")
    assert await _modes(hm, clock, at(10, 22, 45)) == [HouseMode.HOME]
    assert ha.states["light.living"].state == "on"
    assert ha.states["cover.living"].state == "open"
    # The television off and the lamp out by hand, late in the evening: now the house sleeps.
    await ha.simulate("media_player.tv", "off")
    await ha.simulate("light.living", "off", by=Source.PHYSICAL)
    assert (await _modes(hm, clock, at(10, 23, 59)))[-1] is HouseMode.SLEEP
    await hm.stop()


async def test_a_house_without_any_sensor_sleeps_at_night_and_wakes_up(tmp_path: Path) -> None:
    """Without a sensor nothing says someone is still up: not asleep while the television plays
    or a lamp someone put on burns, asleep late in the evening, and up in the morning."""
    clock = SimulatedClock(at(10, 18))
    ha = make(clock, ROOMS, [*LAMPS, TV])
    hm = await begin(ha, clock, tmp_path, autonomous=False)
    await ha.simulate("light.living", "on", {"brightness": 200}, by=Source.PHYSICAL)
    await ha.simulate("media_player.tv", "playing")
    assert await _modes(hm, clock, at(10, 23, 45)) == [HouseMode.HOME]
    await ha.simulate("media_player.tv", "off")
    await ha.simulate("light.living", "off", by=Source.PHYSICAL)
    assert (await _modes(hm, clock, at(11, 3), step=120))[-1] is HouseMode.SLEEP
    assert (await _modes(hm, clock, at(11, 9, 5), step=120))[-1] is HouseMode.HOME
    await hm.stop()


async def test_a_child_without_a_phone_gets_light_in_a_room_with_a_pet(tmp_path: Path) -> None:
    """E3.36: a motion sensor in a room with a pet is nobody when nobody is home. A child without
    a phone who stayed behind sat in the dark; now they count for half an hour after the last
    sure sign of a person, and for their light for four hours (0.5.1)."""
    clock = SimulatedClock(at(10, 18))
    motion = ("binary_sensor.living_motion", "living", "Beweging", "off", "motion", None)
    ha = make(clock, ROOMS, [*LAMPS, motion])
    hm = await begin(ha, clock, tmp_path, autonomous=False)
    assert hm.learning is not None and hm.world is not None
    await hm.set_house_setting("phoneless_residents", True)
    await hm.set_house_setting("pet_areas", ["living"])
    hm.learning.steps[("light_on_entry", "living")] = Step.AUTONOMOUS
    await until(hm, clock, at(10, 18, 5))
    await ha.simulate("light.kitchen", "on", by=Source.PHYSICAL)  # surely a person
    await ha.simulate("person.resident_1", "not_home")
    await until(hm, clock, at(10, 18, 8))
    await ha.simulate("binary_sensor.living_motion", "on")
    await until(hm, clock, at(10, 18, 9), step=10)
    assert ha.states["light.living"].state == "on"
    # Hours later nobody gave a sign any more: the pet lights nothing.
    await ha.simulate("binary_sensor.living_motion", "off")
    await ha.simulate("light.living", "off", by=Source.PHYSICAL)
    await until(hm, clock, at(10, 22, 20), step=60)
    await ha.simulate("binary_sensor.living_motion", "on")
    await until(hm, clock, at(10, 22, 22), step=10)
    assert ha.states["light.living"].state == "off"
    await hm.stop()


def _awake(moment: datetime, **more: Any) -> ModeInputs:
    return ModeInputs(moment, 1, frozenset({"living"}), bedroom_lights_on=False, **more)


def test_who_works_at_night_sleeps_by_day() -> None:
    """E3.41, E3.46: a house that goes to bed at eight in the morning. HouseMind only knew
    going to sleep between nine in the evening and five."""
    start = datetime(2026, 11, 10, 7, 0, tzinfo=ZONE)
    bed, up = start + timedelta(hours=1), start + timedelta(hours=9)
    for usual, wanted in ((bed, HouseMode.SLEEP), (None, HouseMode.HOME)):
        machine = HouseModeMachine()
        for minutes in range(0, 300, 5):
            now = start + timedelta(minutes=minutes)
            active = min(now, start + timedelta(minutes=50))
            machine.update(_awake(now, living_activity=active, bed_at=usual, up_at=up))
        assert machine.mode is wanted


def test_the_rhythm_learns_a_sleep_by_day() -> None:
    """E3.41: three days of going to bed at eight and getting up at four make a rhythm; a nap,
    or a choice that ran out after twelve hours, teaches nothing."""
    rhythm, work = Rhythm(), DayType.WORKDAY

    def sleep(day: int, start: int, hours: float) -> bool:
        down = datetime(2026, 11, day, start, 5, tzinfo=ZONE)
        rhythm.record(HouseMode.HOME, HouseMode.SLEEP, down, work, work)
        kept = Rhythm.from_json(rhythm.to_json())  # a restart in between
        rhythm.asleep_from = kept.asleep_from
        up = down + timedelta(hours=hours)
        return rhythm.record(HouseMode.SLEEP, HouseMode.HOME, up, work, work)

    assert not sleep(9, 14, 1.5) and not sleep(9, 7, 12)
    assert not rhythm.bed and not rhythm.wake
    assert all(sleep(day, 8, 8) for day in (10, 11, 12))
    assert rhythm.usual("bed", work) == time(8, 5) and rhythm.usual("wake", work) == time(16, 5)
    bed = datetime(2026, 11, 13, 8, 5, tzinfo=ZONE)
    for hour, day in ((3, 13), (9, 13), (18, 13)):
        now = datetime(2026, 11, day, hour, 0, tzinfo=ZONE)
        assert rhythm.bed_tonight(now, work, work) == bed
    evening = datetime(2026, 11, 13, 22, 0, tzinfo=ZONE)
    assert rhythm.bed_tonight(evening, work, work) == bed + timedelta(days=1)
