"""With a pet and someone Home Assistant cannot follow, the light keeps working and the house is
not Away while a person walks around in it (E1.3, E3.31, E3.36, E5.1; final check of 0.5.0:
R3-P1-13). What only a sensor sees where pets may be was the pet after half an hour: then nobody
got light any more, and the house stood on Away. Each test fails on 0.5.0, except those that say
what has to stay as it was."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from housemind.core.clock import SimulatedClock
from housemind.core.model import Source
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind
from housemind.world.house_mode import HouseMode
from tests.own_house import at, begin, make
from tests.test_home_and_asleep_anywhere import LAMPS, ROOMS, until

SEES = [
    (f"binary_sensor.{room}_presence", room, "Aanwezigheid", "off", "occupancy", None)
    for room in ROOMS
]
GLOOMY = [  # a dark winter day
    (f"sensor.{room}_lux", room, "Licht", "5", "illuminance", {"unit_of_measurement": "lx"})
    for room in ROOMS
]
DOOR = ("binary_sensor.front_door", "hall", "Voordeur", "off", "door", None)


async def _house(
    tmp_path: Path, start: datetime, people: tuple[str, ...], more: tuple[Any, ...] = (DOOR,)
) -> tuple[HouseMind, Any, SimulatedClock]:
    """A pet that may be in every room, a presence sensor in each, and HouseMind does the light."""
    clock = SimulatedClock(start)
    ha = make(clock, ROOMS, [*LAMPS, *SEES, *GLOOMY, *more], people)
    hm = await begin(ha, clock, tmp_path, autonomous=False)
    assert hm.learning is not None
    await hm.set_house_setting("pet_areas", list(ROOMS))
    for room in ROOMS:
        for skill in ("light_on_entry", "light_off_leave"):
            hm.learning.steps[(skill, room)] = Step.AUTONOMOUS
    return hm, ha, clock


async def _comes_into(hm: HouseMind, ha: Any, clock: SimulatedClock, room: str) -> bool:
    """Someone comes into a room, after a while without anyone there. Does the light go on?"""
    for other in ROOMS:
        if other != room and ha.states[f"binary_sensor.{other}_presence"].state == "on":
            await ha.simulate(f"binary_sensor.{other}_presence", "off")
    await until(hm, clock, clock.now().replace(second=0), step=30)
    await ha.simulate(f"binary_sensor.{room}_presence", "on")
    await hm.settled()
    for _ in range(4):
        await clock.advance(5)
        await hm.tick()
    return bool(ha.states[f"light.{room}"].state == "on")


async def _walks(
    hm: HouseMind, ha: Any, clock: SimulatedClock, end: datetime
) -> tuple[list[str], set[HouseMode]]:
    """Someone walks to another room every half hour: when it stayed dark, and the house modes."""
    dark, modes = [], set()
    order = ["kitchen", "living", "hall", "bedroom", "living"]
    assert hm.world is not None
    while clock.now() < end:
        room = order[0]
        order.append(order.pop(0))
        if not await _comes_into(hm, ha, clock, room):
            dark.append(f"{clock.now():%H:%M} {room}")
        modes.add(hm.world.modes.mode)
        await until(hm, clock, clock.now() + (at(10, 1) - at(10, 0)) / 2, step=60)
    return dark, modes


@pytest.mark.parametrize("people", [(), ("unknown",)])
async def test_a_house_nobody_can_be_followed_in(tmp_path: Path, people: tuple[str, ...]) -> None:
    """No phone in Home Assistant, a cat, and no outside door that moved: someone is still in.
    After four hours without a switch the light stopped and the house was Away, home, Away …"""
    hm, ha, clock = await _house(tmp_path, at(10, 11), people)
    dark, modes = await _walks(hm, ha, clock, at(10, 17))
    assert dark == [] and modes == {HouseMode.HOME}
    await hm.stop()


async def test_without_a_sensor_on_the_doors_the_light_still_works(tmp_path: Path) -> None:
    """Nothing can say whether they left: the house may be Away after four hours without a sure
    sign, but it does not go back and forth, and who walks there gets light."""
    hm, ha, clock = await _house(tmp_path, at(10, 11), (), more=())
    dark, modes = await _walks(hm, ha, clock, at(10, 17))
    assert dark == [] and modes <= {HouseMode.HOME, HouseMode.AWAY}
    assert hm.world is not None and hm.world.modes.mode is HouseMode.AWAY
    await hm.stop()


@pytest.mark.parametrize("ticked", [True, False])
async def test_a_partner_without_a_phone_stays_behind(tmp_path: Path, ticked: bool) -> None:
    """One phone leaves, and someone without one stays, said by an administrator or because Home
    Assistant knows nothing of them. It was dark after half an hour. Also as long as the house
    does not know they are in."""
    hm, ha, clock = await _house(tmp_path, at(10, 10), ("home", "unknown"))
    await hm.set_house_setting("phoneless_residents", ticked)
    await until(hm, clock, at(10, 11))
    await ha.simulate("binary_sensor.front_door", "on")
    await ha.simulate("binary_sensor.front_door", "off")
    await ha.simulate("person.resident_1", "not_home")
    dark, _ = await _walks(hm, ha, clock, at(10, 14, 45))
    assert dark == []
    await hm.stop()


async def test_one_switch_says_someone_stayed(tmp_path: Path) -> None:
    """After the last outside door someone pressed a switch: they are still in, so the house is
    home, until an outside door moves again."""
    hm, ha, clock = await _house(tmp_path, at(10, 11), ("home",))
    await hm.set_house_setting("phoneless_residents", True)
    await ha.simulate("binary_sensor.front_door", "on")
    await ha.simulate("binary_sensor.front_door", "off")
    await ha.simulate("person.resident_1", "not_home")
    await until(hm, clock, at(10, 11, 20))
    await ha.simulate("light.kitchen", "on", {"brightness": 200}, by=Source.PHYSICAL)
    dark, modes = await _walks(hm, ha, clock, at(10, 17))
    assert dark == [] and modes == {HouseMode.HOME}
    # They leave as well: only the cat, so Away, and after a few hours no light for it.
    await ha.simulate("binary_sensor.front_door", "on")
    await ha.simulate("binary_sensor.front_door", "off")
    for room in ROOMS:
        await ha.simulate(f"binary_sensor.{room}_presence", "off")
    await until(hm, clock, at(10, 18, 30))
    assert hm.world is not None and hm.world.modes.mode is HouseMode.AWAY
    await hm.stop()


async def test_the_cat_alone_gets_no_light_all_evening(tmp_path: Path) -> None:
    """Everybody left by the door, and no sure sign of a person since: after four hours it is
    the cat. The house itself is Away as soon as before."""
    hm, ha, clock = await _house(tmp_path, at(10, 11), ("home",))
    await hm.set_house_setting("phoneless_residents", True)
    await ha.simulate("binary_sensor.front_door", "on")
    await ha.simulate("binary_sensor.front_door", "off")
    await ha.simulate("person.resident_1", "not_home")
    await until(hm, clock, at(10, 12))
    assert hm.world is not None and hm.world.modes.mode is HouseMode.AWAY
    await until(hm, clock, at(10, 15, 10), step=60)
    assert not await _comes_into(hm, ha, clock, "living")
    assert hm.world.modes.mode is HouseMode.AWAY
    await hm.stop()


@pytest.mark.parametrize("why", ["everyone has a phone", "vacation", "away by hand"])
async def test_a_house_that_is_surely_empty_stays_dark(tmp_path: Path, why: str) -> None:
    """As it was: with every phone away, on vacation, or after "we gaan weg", what a sensor sees
    is the pet (E3.36)."""
    hm, ha, clock = await _house(tmp_path, at(10, 11), ("home",))
    await hm.set_house_setting("phoneless_residents", why != "everyone has a phone")
    await ha.simulate("person.resident_1", "not_home")
    assert hm.world is not None
    if why != "everyone has a phone":
        mode = HouseMode.VACATION if why == "vacation" else HouseMode.AWAY
        hm.world.modes.set_manual(mode, clock.now())
    await until(hm, clock, at(10, 12))
    assert not await _comes_into(hm, ha, clock, "living")
    await hm.stop()


async def test_the_cat_ends_no_away_and_no_vacation(tmp_path: Path) -> None:
    """In a house without phones "we gaan weg" ended ten minutes later, because the cat walked;
    a vacation after two hours. Coming in by the door still does."""
    hm, ha, clock = await _house(tmp_path, at(10, 12), ())
    assert hm.world is not None
    hm.world.modes.set_manual(HouseMode.AWAY, clock.now())
    await _walks(hm, ha, clock, at(10, 15))
    assert hm.world.modes.mode is HouseMode.AWAY
    await ha.simulate("binary_sensor.front_door", "on")
    await _comes_into(hm, ha, clock, "hall")
    assert hm.world.modes.mode is HouseMode.HOME
    hm.world.modes.set_manual(HouseMode.VACATION, clock.now())
    await _walks(hm, ha, clock, at(10, 19))
    assert hm.world.modes.mode is HouseMode.VACATION
    await hm.stop()


# -- what the reviewers of 0.5.1 found (B-592, B-593) ----------------------------------------------


async def _restart(
    hm: HouseMind, ha: Any, clock: SimulatedClock, tmp_path: Path, home: str | None = None
) -> HouseMind:
    """An update: HouseMind starts again on the same memory. ``home``: who came in meanwhile."""
    await hm.stop()
    if home is not None:
        await ha.simulate(home, "home")
    again = await begin(ha, clock, tmp_path, autonomous=False)
    assert again.learning is not None
    for room in ROOMS:
        for skill in ("light_on_entry", "light_off_leave"):
            again.learning.steps[(skill, room)] = Step.AUTONOMOUS
    return again


async def _out_of_the_door(ha: Any, clock: SimulatedClock) -> None:
    await ha.simulate("binary_sensor.front_door", "on")
    await clock.advance(5)
    await ha.simulate("binary_sensor.front_door", "off")


@pytest.mark.parametrize("restarts", [False, True])
async def test_who_stayed_in_and_rested_gets_light(tmp_path: Path, restarts: bool) -> None:
    """The phone left at eleven; ten minutes later the partner pressed a switch, and then rested.
    No outside door moved since: they are in. The house is on Away, and after four hours it was
    dark for them. Also when HouseMind was updated meanwhile."""
    hm, ha, clock = await _house(tmp_path, at(10, 11), ("home", "unknown"))
    await _out_of_the_door(ha, clock)
    await ha.simulate("person.resident_1", "not_home")
    await until(hm, clock, at(10, 11, 10))
    await ha.simulate("light.kitchen", "on", {"brightness": 200}, by=Source.PHYSICAL)
    await until(hm, clock, at(10, 11, 12))
    await ha.simulate("light.kitchen", "off", by=Source.PHYSICAL)
    await until(hm, clock, at(10, 13), step=60)
    if restarts:
        hm = await _restart(hm, ha, clock, tmp_path)
    await until(hm, clock, at(10, 16, 30), step=60)
    assert hm.world is not None and hm.world.modes.mode is HouseMode.AWAY
    assert await _comes_into(hm, ha, clock, "living")
    # They leave as well: half a day later nobody stayed in.
    await _out_of_the_door(ha, clock)
    await ha.simulate("binary_sensor.living_presence", "off")
    await until(hm, clock, at(10, 21), step=60)
    assert not await _comes_into(hm, ha, clock, "living")
    await hm.stop()


@pytest.mark.parametrize("people", [(), ("home",)])
async def test_a_chosen_away_stays_theirs_over_a_restart(
    tmp_path: Path, people: tuple[str, ...]
) -> None:
    """ "We gaan weg", and in the night an update: the cat got light again."""
    hm, ha, clock = await _house(tmp_path, at(10, 11), people)
    await hm.set_house_setting("phoneless_residents", bool(people))
    await _out_of_the_door(ha, clock)
    if people:
        await ha.simulate("person.resident_1", "not_home")
    assert await hm.set_house_mode("away")
    assert not await _comes_into(hm, ha, clock, "living")
    hm = await _restart(hm, ha, clock, tmp_path)
    for room in ("kitchen", "living"):
        assert not await _comes_into(hm, ha, clock, room)
    assert hm.world is not None and hm.world.modes.mode is HouseMode.AWAY
    if people:  # and who comes home is home, also when that was during the restart
        hm = await _restart(hm, ha, clock, tmp_path, home="person.resident_1")
        await until(hm, clock, clock.now() + (at(10, 2) - at(10, 1)) / 60)
        assert hm.world is not None and hm.world.modes.mode is HouseMode.HOME
    await hm.stop()


async def test_the_cat_gets_no_light_after_an_update(tmp_path: Path) -> None:
    """Everybody left at eleven; at half past three it was surely the cat. HouseMind started
    again and did not know any more when they left: four more hours of light."""
    hm, ha, clock = await _house(tmp_path, at(10, 11), ("home",))
    await hm.set_house_setting("phoneless_residents", True)
    await _out_of_the_door(ha, clock)
    await ha.simulate("person.resident_1", "not_home")
    await until(hm, clock, at(10, 15, 30), step=60)
    assert not await _comes_into(hm, ha, clock, "living")
    hm = await _restart(hm, ha, clock, tmp_path)
    assert not await _comes_into(hm, ha, clock, "kitchen")
    await hm.stop()


async def test_a_chosen_away_of_more_than_half_a_day(tmp_path: Path) -> None:
    """Without a sensor on the doors: after twelve hours the choice was forgotten, though nobody
    came home, and the cat got light from nine in the evening."""
    hm, ha, clock = await _house(tmp_path, at(10, 9), (), more=())
    await ha.simulate("light.kitchen", "on", {"brightness": 200}, by=Source.PHYSICAL)
    await ha.simulate("light.kitchen", "off", by=Source.PHYSICAL)
    assert await hm.set_house_mode("away")
    await until(hm, clock, at(10, 21, 30), step=120)
    assert not await _comes_into(hm, ha, clock, "living")
    # A switch is a person: they are back, and get light.
    await ha.simulate("light.kitchen", "on", {"brightness": 200}, by=Source.PHYSICAL)
    await until(hm, clock, at(10, 21, 40))
    assert hm.world is not None and hm.world.modes.mode is HouseMode.HOME
    assert await _comes_into(hm, ha, clock, "hall")
    await hm.stop()


@pytest.mark.parametrize("armed", ["armed_away", "armed_vacation"])
async def test_the_alarm_on_for_an_empty_house(tmp_path: Path, armed: str) -> None:
    """Armed for a vacation says the same as armed away: nobody is in."""
    alarm = ("alarm_control_panel.home", "hall", "Alarm", "disarmed", None, None)
    hm, ha, clock = await _house(tmp_path, at(10, 11), ("home",), more=(DOOR, alarm))
    await hm.set_house_setting("phoneless_residents", True)
    await _out_of_the_door(ha, clock)
    await ha.simulate("person.resident_1", "not_home")
    await ha.simulate("alarm_control_panel.home", armed)
    await until(hm, clock, at(10, 11, 30))
    assert not await _comes_into(hm, ha, clock, "living")
    assert hm.world is not None and hm.world.modes.mode is HouseMode.AWAY
    await hm.stop()


async def test_the_neighbour_who_feeds_the_cat_ends_no_vacation(tmp_path: Path) -> None:
    """Ten minutes, with the light on, and out of the door again. After that only the cat walks;
    two hours later the vacation was over: heating on, and the lamps as if they were home. The
    residents themselves do end it."""
    hm, ha, clock = await _house(tmp_path, at(10, 9), ())
    await _out_of_the_door(ha, clock)
    assert await hm.set_house_mode("vacation")
    await until(hm, clock, at(11, 10), step=300)
    assert hm.world is not None
    await _out_of_the_door(ha, clock)
    await _comes_into(hm, ha, clock, "kitchen")
    await ha.simulate("light.kitchen", "on", {"brightness": 200}, by=Source.PHYSICAL)
    await until(hm, clock, at(11, 10, 8))
    await ha.simulate("light.kitchen", "off", by=Source.PHYSICAL)
    await _out_of_the_door(ha, clock)
    await _walks(hm, ha, clock, at(11, 14))
    assert hm.world.modes.mode is HouseMode.VACATION
    # The residents: in by the door, a lamp by hand, and still there two hours later.
    await _out_of_the_door(ha, clock)
    await until(hm, clock, clock.now() + (at(10, 2) - at(10, 1)) / 6)
    await ha.simulate("light.kitchen", "on", {"brightness": 200}, by=Source.PHYSICAL)
    await _walks(hm, ha, clock, at(11, 17))
    assert hm.world.modes.mode is HouseMode.HOME
    await hm.stop()


# -- what the second reviewers of 0.5.1 found (B-594) ----------------------------------------------


@pytest.mark.parametrize("people", [(), ("home", "unknown")])
async def test_a_family_back_from_vacation_that_goes_in_and_out(
    tmp_path: Path, people: tuple[str, ...]
) -> None:
    """Home at five, lamps by hand, the dog out at half past six, the pizza at eight: every time a
    door moved the two hours began again, so the vacation lasted all evening. Also where the one
    without a phone is back first."""
    hm, ha, clock = await _house(tmp_path, at(10, 9), people)
    await hm.set_house_setting("phoneless_residents", bool(people))
    await _out_of_the_door(ha, clock)
    if people:
        await ha.simulate("person.resident_1", "not_home")
    assert await hm.set_house_mode("vacation")
    await until(hm, clock, at(13, 17), step=600)
    assert hm.world is not None
    lamp = False
    for hour, minute, door in (
        (17, 0, True),
        (17, 10, False),
        (17, 50, False),
        (18, 30, True),
        (18, 50, True),
        (18, 58, False),
        (19, 20, False),
    ):
        await until(hm, clock, at(13, hour, minute), step=60)
        if door:
            await _out_of_the_door(ha, clock)
            continue
        lamp = not lamp
        lit = ("on", {"brightness": 200}) if lamp else ("off", None)
        await ha.simulate("light.kitchen", *lit, by=Source.PHYSICAL)
    await ha.simulate("binary_sensor.kitchen_presence", "on")
    await until(hm, clock, at(13, 19, 30))
    assert hm.world.modes.mode is HouseMode.HOME
    await hm.stop()


async def test_we_are_leaving_holds_when_they_leave_one_by_one(tmp_path: Path) -> None:
    """The first phone out of the door ended the choice: for the cat it was a house with someone
    without a phone in it, lit until the afternoon."""
    hm, ha, clock = await _house(tmp_path, at(10, 11), ("home", "home", "unknown"))
    await hm.set_house_setting("phoneless_residents", True)
    await ha.simulate("light.kitchen", "on", {"brightness": 200}, by=Source.PHYSICAL)
    await ha.simulate("light.kitchen", "off", by=Source.PHYSICAL)
    assert await hm.set_house_mode("away")
    await until(hm, clock, at(10, 11, 1))
    await _out_of_the_door(ha, clock)
    await ha.simulate("person.resident_1", "not_home")
    await until(hm, clock, at(10, 11, 3))
    await ha.simulate("person.resident_2", "not_home")
    for minute in (20, 40):
        await until(hm, clock, at(10, 11, minute))
        assert not await _comes_into(hm, ha, clock, "living")
        assert hm.world is not None and hm.world.modes.mode is HouseMode.AWAY
        await ha.simulate("binary_sensor.living_presence", "off")
    await hm.stop()


async def test_one_of_them_stays_at_home_all_the_same(tmp_path: Path) -> None:
    hm, ha, clock = await _house(tmp_path, at(10, 11), ("home", "home"))
    assert await hm.set_house_mode("away")
    await until(hm, clock, at(10, 11, 1))
    await _out_of_the_door(ha, clock)
    await ha.simulate("person.resident_1", "not_home")
    await until(hm, clock, at(10, 11, 15))
    assert hm.world is not None and hm.world.modes.mode is HouseMode.HOME
    assert await _comes_into(hm, ha, clock, "living")
    await hm.stop()


@pytest.mark.parametrize("armed", [False, True])
async def test_a_child_comes_home_after_we_are_leaving(tmp_path: Path, armed: bool) -> None:
    """The parents said "we gaan weg" in the morning; the child, without a phone, comes home from
    school and sat in the dark, also after a switch. With the alarm on nobody is expected."""
    alarm = ("alarm_control_panel.home", "hall", "Alarm", "disarmed", None, None)
    hm, ha, clock = await _house(tmp_path, at(10, 8), ("home", "unknown"), more=(DOOR, alarm))
    await hm.set_house_setting("phoneless_residents", True)
    await _out_of_the_door(ha, clock)
    await ha.simulate("person.resident_1", "not_home")
    assert await hm.set_house_mode("away")
    if armed:
        await ha.simulate("alarm_control_panel.home", "armed_away")
    await until(hm, clock, at(10, 15), step=60)
    assert not await _comes_into(hm, ha, clock, "living")
    await until(hm, clock, at(10, 15, 30), step=60)
    await _out_of_the_door(ha, clock)
    await ha.simulate("binary_sensor.living_presence", "off")
    assert await _comes_into(hm, ha, clock, "hall") is not armed
    if not armed:
        assert hm.world is not None and hm.world.modes.mode is HouseMode.HOME
        assert await _comes_into(hm, ha, clock, "kitchen")
    await hm.stop()


async def test_a_door_sensor_with_an_empty_battery_says_nothing(tmp_path: Path) -> None:
    """ "No door moved, so they are still in": all week, with the heating on for the cat."""
    hm, ha, clock = await _house(tmp_path, at(10, 8), ())
    await ha.simulate("light.kitchen", "on", {"brightness": 200}, by=Source.PHYSICAL)
    await ha.simulate("light.kitchen", "off", by=Source.PHYSICAL)
    await ha.simulate("binary_sensor.front_door", "unavailable")
    await _walks(hm, ha, clock, at(10, 16))
    assert hm.world is not None and hm.world.modes.mode is HouseMode.AWAY
    await _walks(hm, ha, clock, at(11, 9))
    await ha.simulate("binary_sensor.living_presence", "off")
    assert not await _comes_into(hm, ha, clock, "living")
    await hm.stop()
