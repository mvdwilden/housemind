"""The burglar alarm and the people at home (final audit, R3-P1-02 and R3-P1-03). The lamps the
alarm put on went out again within minutes, while it still went off; and the alarm armed itself
while a resident Home Assistant cannot follow was asleep upstairs. Each test looks further than
the first second, and fails without the change."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.security import burglary, coverings
from housemind.core.clock import SimulatedClock
from housemind.core.model import Source, StateChange
from housemind.runtime import HouseMind
from housemind.world.house_mode import HouseMode
from tests.own_house import DIM, at, begin, make, run_until

ALARM = "alarm_control_panel.huis"
ROOMS = {"living": "Woonkamer", "hal": "Hal", "kitchen": "Keuken", "bath": "Badkamer"}
ONOFF = {"supported_color_modes": ["onoff"]}
LAMPS = [f"light.{room}" for room in ROOMS]
CAN_ARM = {"supported_features": 3, "code_arm_required": False}


def _panel() -> tuple[Any, ...]:
    return (ALARM, "hal", "Alarm", "disarmed", None, CAN_ARM)


async def _alarm_house(
    tmp_path: Path, lamp: dict[str, Any]
) -> tuple[HouseMind, SimulatedClock, Any]:
    """An empty house in the evening, a motion sensor in every room, everything on Autonoom."""
    things: list[Any] = [
        (f"light.{r}", r, f"Lamp {n}", "off", None, lamp) for r, n in ROOMS.items()
    ]
    things += [
        (f"binary_sensor.{r}", r, f"Beweging {n}", "off", "motion", None) for r, n in ROOMS.items()
    ]
    curtain = {"supported_features": 15, "current_position": 0}
    things += [
        ("cover.gordijn", "living", "Gordijn", "closed", "curtain", curtain),
        ("switch.lamp", "living", "Staande lamp", "off", None, None),
        _panel(),
    ]
    clock = SimulatedClock(at(10, 17))
    ha = make(clock, ROOMS, things)
    hm = await begin(ha, clock, tmp_path)
    assert hm.gate is not None
    hm.gate.state.roles["switch.lamp"] = "light"
    for room in ROOMS:
        await ha.simulate(f"binary_sensor.{room}", "on")
        await run_until(hm, clock, clock.now() + timedelta(seconds=20), 5)
        await ha.simulate(f"binary_sensor.{room}", "off")
    await ha.simulate("person.resident_1", "not_home")
    await ha.simulate(ALARM, "armed_away")
    await run_until(hm, clock, at(10, 22))
    assert hm.world is not None and hm.world.modes.mode is HouseMode.AWAY
    assert coverings(hm) == ["cover.gordijn"]
    hm.security.open_covers = {"cover.gordijn"}
    return hm, clock, ha


@pytest.mark.parametrize("lamp", [DIM, ONOFF])
async def test_the_lamps_stay_on_as_long_as_the_alarm_goes_off(
    tmp_path: Path, lamp: dict[str, Any]
) -> None:
    """Twenty minutes, with the burglar walking about: every lamp stays on and the curtain open.
    0.5.0 had 2 of 9 lamps on after five minutes. Switched off, the house goes back as it was."""
    hm, clock, ha = await _alarm_house(tmp_path, lamp)
    await ha.simulate(ALARM, "triggered")
    await hm.settled()
    began = clock.now()
    for minute in range(1, 21):
        room = list(ROOMS)[minute % len(ROOMS)]
        await ha.simulate(f"binary_sensor.{room}", "on")
        await run_until(hm, clock, began + timedelta(minutes=minute, seconds=-30), 5)
        await ha.simulate(f"binary_sensor.{room}", "off")
        await run_until(hm, clock, began + timedelta(minutes=minute), 5)
        await hm.settled()
        on = [e for e in (*LAMPS, "switch.lamp") if ha.states[e].state == "on"]
        assert on == [*LAMPS, "switch.lamp"], minute
        assert ha.states["cover.gordijn"].state != "closed", minute
    held = await hm.db.fetchall("SELECT id FROM decisions WHERE reason = 'burglary'")
    assert not held  # one alarm in the Logboek, not a line for every lamp that stayed on
    await ha.simulate(ALARM, "disarmed", by=Source.PERSON)
    await run_until(hm, clock, clock.now() + timedelta(minutes=45), 15)
    await hm.settled()
    assert [e for e in (*LAMPS, "switch.lamp") if ha.states[e].state == "on"] == []
    assert ha.states["cover.gordijn"].state == "closed"
    await hm.stop()


async def test_a_hand_and_a_command_still_go_during_the_alarm(tmp_path: Path) -> None:
    """Only HouseMind's own rules wait: someone at home may put a lamp out, and it stays out."""
    hm, clock, ha = await _alarm_house(tmp_path, DIM)
    await ha.simulate(ALARM, "triggered")
    await hm.settled()
    await hm.talk("doe het licht in de keuken uit", "nl", 3, "demo-user-1")
    await hm.settled()
    assert ha.states["light.kitchen"].state == "off"
    await ha.simulate("light.bath", "off", by=Source.PERSON)
    await run_until(hm, clock, clock.now() + timedelta(minutes=5), 5)
    assert ha.states["light.kitchen"].state == ha.states["light.bath"].state == "off"
    await hm.stop()


async def _arms(tmp_path: Path, people: tuple[str, ...]) -> tuple[bool, list[str]]:
    """The first resident leaves at 20:31 with a standing yes: is the alarm on an hour later, and
    what was asked?"""
    things: list[Any] = [
        ("light.living", "living", "Lamp", "off", None, DIM),
        ("binary_sensor.living", "living", "Aanwezigheid", "on", "occupancy", None),
        ("binary_sensor.hal", "hal", "Beweging", "off", "motion", None),
        ("binary_sensor.front_door", "hal", "Voordeur", "off", "door", None),
        _panel(),
    ]
    clock = SimulatedClock(at(10, 19))
    ha = make(clock, {**ROOMS, "bed": "Slaapkamer"}, things, people)
    hm = await begin(ha, clock, tmp_path)
    hm.security.self_arm["away"] = clock.now().isoformat()
    await run_until(hm, clock, at(10, 20))
    await ha.simulate("binary_sensor.living", "off")  # to bed, in a room without a sensor
    await run_until(hm, clock, at(10, 20, 30))
    await ha.simulate("binary_sensor.front_door", "on")
    await ha.simulate("person.resident_1", "not_home")
    await ha.simulate("binary_sensor.front_door", "off")
    await run_until(hm, clock, at(10, 21, 30))
    await hm.settled()
    rows = await hm.db.fetchall("SELECT topic FROM notifications WHERE topic LIKE 'alarm%'")
    armed = ha.states[ALARM].state.startswith("armed")
    await hm.stop()
    return armed, [str(r["topic"]) for r in rows]


async def test_no_alarm_by_itself_with_someone_nobody_can_follow(tmp_path: Path) -> None:
    """E3.31, E9.11: a resident in Home Assistant without a phone. Nobody ticked "people without a
    phone", and the others' phones left: HouseMind asks, it does not arm."""
    armed, topics = await _arms(tmp_path, ("home", "unknown"))
    assert not armed
    assert [t for t in topics if t.startswith("alarm_arm:")]


async def test_a_phone_that_says_nothing_is_no_one_who_left(tmp_path: Path) -> None:
    """The same when Home Assistant lost sight of a phone."""
    armed, _ = await _arms(tmp_path, ("home", "unavailable"))
    assert not armed


async def test_the_alarm_still_goes_on_when_everyone_left(tmp_path: Path) -> None:
    """Everyone can be followed and is gone: on by itself, as before."""
    armed, _ = await _arms(tmp_path, ("home", "not_home"))
    assert armed


@pytest.mark.parametrize("gone", ["unavailable", "unknown", "removed"])
async def test_an_alarm_that_is_lost_does_not_hold_the_house_for_ever(
    tmp_path: Path, gone: str
) -> None:
    """The panel dropped off while it went off: from then on no lamp of the house went on or off by
    itself any more, with no end. As for a smoke detector: careful for two hours, a word, and on."""
    hm, clock, ha = await _alarm_house(tmp_path, DIM)
    await ha.simulate(ALARM, "triggered")
    await hm.settled()
    if gone == "removed":
        old = ha.states.pop(ALARM)
        assert hm.world is not None
        await hm._on_change(StateChange(ALARM, old, None, Source.UNKNOWN))
    else:
        await ha.simulate(ALARM, gone)
    await run_until(hm, clock, clock.now() + timedelta(minutes=100), 60)
    assert burglary(hm), "a line that drops is no all-clear"
    await run_until(hm, clock, clock.now() + timedelta(minutes=30), 60)
    await hm.settled()
    assert not burglary(hm)
    said = await hm.db.fetchall("SELECT topic FROM notifications WHERE topic LIKE 'emergency_%'")
    assert [row["topic"] for row in said] == [f"emergency_lost:{ALARM}"]
    await ha.simulate("person.resident_1", "home")
    await ha.simulate("light.bath", "off", by=Source.PERSON)
    await run_until(hm, clock, clock.now() + timedelta(hours=3), 60)
    await ha.simulate("binary_sensor.bath", "on")
    await hm.settled()
    assert ha.states["light.bath"].state == "on"
    await hm.stop()


async def test_the_panel_that_comes_back_in_time(tmp_path: Path) -> None:
    """Away for half an hour and still going off: it goes on as it was, and off is off."""
    hm, clock, ha = await _alarm_house(tmp_path, DIM)
    await ha.simulate(ALARM, "triggered")
    await hm.settled()
    for state in ("unavailable", "triggered"):
        await ha.simulate(ALARM, state)
        await run_until(hm, clock, clock.now() + timedelta(minutes=90), 60)
        assert burglary(hm)
    await ha.simulate(ALARM, "disarmed", by=Source.PERSON)
    await hm.settled()
    assert not burglary(hm)
    await hm.stop()


async def test_a_phone_that_says_nothing_changes_nothing_else(tmp_path: Path) -> None:
    """Someone Home Assistant cannot follow keeps the alarm from going on by itself, and that is
    all: what a sensor sees with everyone away is still the pet (E3.36)."""
    hm, clock, _ha = await _alarm_house(tmp_path, DIM)
    assert hm.world is not None
    modes = hm.world.modes
    modes.unfollowed = True
    assert modes.maybe_someone and not modes.without_phone
    assert hm.world._nobody_home(0, clock.now())
    await hm.stop()
