"""A lamp that blinks as a warning by being switched over and back is a signal, also when it
is a switch that is a lamp (E3.52).

In the real house an automation that the air sensor starts blinks a bedroom lamp when the air
is bad: it switches the wall switch of that lamp over six times, two seconds apart, and sends a
message. HouseMind took that automation for another system that steers the lamp and only
watched it: the room was empty for a long time and the lamp stayed on all day. An even number
of switches over, within a minute, leaves the lamp as it was – it shows something, it does not
light a room. An odd number, or a long wait in between, stays another system. Each test that
checks the change fails without it; what it checks is its docstring."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, Source, State, StateChange
from housemind.demo.houses import load_demo_house
from housemind.ha.fake import FakeHomeAssistant
from housemind.ha.translate import parse_automation
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind, Paths
from housemind.safety.gate import ActionRequest, Layer
from housemind.server import views
from tests.test_lamp_off_wait import PRESENCE, ROOT, local, until

WALL = "switch.living_wall"  # the switch of a lamp, as many houses have
AIR = "sensor.living_co2"
CO2 = "automation.air_warning"


def _blink(times: int, seconds: float) -> list[dict[str, Any]]:
    """Switch the wall switch over ``times`` times, ``seconds`` apart."""
    steps: list[dict[str, Any]] = []
    for i in range(times):
        if i:
            steps.append({"delay": {"seconds": seconds}})
        steps.append({"action": "switch.toggle", "target": {"entity_id": WALL}, "data": {}})
    return steps


def _air_warning(times: int = 6, seconds: float = 2) -> dict[str, Any]:
    """As the air warning in the real house: a message at every level, and with bad air the
    lamp blinks too."""

    def level(name: str, **limits: float) -> dict[str, Any]:
        return {
            "trigger": "device",
            "domain": "sensor",
            "type": "carbon_dioxide",
            "device_id": "air-device",
            "entity_id": f"reg-{AIR}",
            "id": name,
            **limits,
        }

    def message(text: str) -> dict[str, Any]:
        return {"action": "notify.notify", "data": {"message": text, "title": "CO2"}}

    return {
        "id": "5001",
        "alias": "CO2-waarschuwing woonkamer",
        "triggers": [level("good", below=800), level("bad", above=1500)],
        "conditions": [{"condition": "zone", "entity_id": "person.resident", "zone": "zone.home"}],
        "actions": [
            {
                "choose": [
                    {
                        "conditions": [{"condition": "trigger", "id": ["bad"]}],
                        "sequence": [message("Zet een raam open"), *_blink(times, seconds)],
                    },
                    {
                        "conditions": [{"condition": "trigger", "id": ["good"]}],
                        "sequence": [message("De lucht is weer goed")],
                    },
                ]
            }
        ],
        "mode": "single",
    }


async def _start(
    tmp_path: Path, config: dict[str, Any]
) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    """The family house on an evening, with a lamp on a wall switch and an air sensor in the
    living room – the administrator said that switch is a lamp."""
    clock = SimulatedClock(local(19, 20, 0))
    house = load_demo_house("family_home", clock, "nl")
    ha = house.ha
    await ha.add_entity(
        Entity(WALL, f"reg-{WALL}", "Woonkamer wandlamp", area_id="living"),
        State(WALL, "off", {"friendly_name": "Woonkamer wandlamp"}, clock.now()),
    )
    await ha.add_entity(
        Entity(AIR, f"reg-{AIR}", "Woonkamer CO2", area_id="living", device_class="carbon_dioxide"),
        State(AIR, "650", {"unit_of_measurement": "ppm"}, clock.now()),
    )
    await ha.add_automation(CO2, str(config["alias"]), config)
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    await hm.answer_label(f"label_lamp:{WALL}", True)
    await hm._sync_automations()
    assert hm.learning is not None
    for skill in ("light_off_leave", "light_on_entry"):
        hm.learning.steps[(skill, "living")] = Step.AUTONOMOUS
    return hm, clock, ha


async def test_a_switch_that_blinks_as_a_warning_is_a_signal(tmp_path: Path) -> None:
    """The air warning switches the lamp over six times: it ends with the lamp as it was, it
    is a signal, and the lamp is not only watched – no other system steers it."""
    hm, _clock, _ha = await _start(tmp_path, _air_warning())
    assert hm.gate is not None
    reading = hm.automations.readings[CO2]
    assert reading.automation.ends
    assert reading.signal
    assert WALL not in hm.gate.state.other_system
    assert hm.automations.controller_of(WALL) is None
    for lang in ("nl", "en", "de", "fr"):  # and the list of automations says so
        rows = {row["id"]: row for row in views.automations(hm, lang)}
        assert rows[CO2]["state"] == "signal"
    await hm.stop()


async def test_on_autonomous_the_empty_room_puts_the_blinking_switch_out(tmp_path: Path) -> None:
    """As in the real house: someone switched the lamp on and left the room. On Autonomous
    HouseMind puts it out once the room has been empty for longer than its wait – the air
    warning does not keep HouseMind off it."""
    hm, clock, ha = await _start(tmp_path, _air_warning())
    await ha.simulate(PRESENCE, "on")
    await ha.simulate(WALL, "on")  # by hand: long past the hand's half hour below
    await until(clock, hm, clock.now() + timedelta(minutes=31))
    assert ha.states[WALL].state == "on"
    await ha.simulate(PRESENCE, "off")
    await until(clock, hm, clock.now() + timedelta(minutes=31))
    assert ha.states[WALL].state == "off"
    await hm.stop()


async def test_switched_over_once_or_with_a_long_wait_stays_another_system(
    tmp_path: Path,
) -> None:
    """Switched over once, the lamp is not back as it was; switched over and back with ten
    minutes in between is no blink. Both stay another system: HouseMind only watches."""
    for times, seconds in ((1, 2.0), (2, 600.0)):
        hm, _clock, _ha = await _start(
            tmp_path / f"{times}-{seconds}", _air_warning(times, seconds)
        )
        assert hm.gate is not None
        assert not hm.automations.readings[CO2].signal, (times, seconds)
        assert WALL in hm.gate.state.other_system, (times, seconds)
        await hm.stop()


async def test_housemind_keeps_off_the_lamp_only_while_it_blinks(tmp_path: Path) -> None:
    """The air turns bad: the lamp blinks and is on again as it was. A rule does not touch it
    during the blink; seconds later HouseMind may operate it again. It was nobody's hand: it
    does not keep HouseMind off for the half hour of a person."""
    hm, clock, ha = await _start(tmp_path, _air_warning())
    assert hm.gate is not None
    await ha.simulate(PRESENCE, "on")  # someone in the room: HouseMind leaves it on
    await ha.simulate(WALL, "on", by=Source.AUTOMATION)
    changed: list[str] = []

    async def listener(change: StateChange) -> None:
        if change.entity_id == WALL and change.new is not None:
            changed.append(change.new.state)

    ha.on_state_change(listener)
    await ha._start(lambda trigger: trigger.above == 1500, None)
    await hm.settled()
    assert changed == ["off", "on"] * 3
    off = ActionRequest(
        Layer.REFLEX,
        WALL,
        "switch.turn_off",
        {},
        skill="light_off_leave",
        area_id="living",
        created_at=clock.now(),
    )
    assert hm.gate.evaluate(off).reason == "signal"
    await clock.advance(13)
    assert hm.gate.evaluate(replace(off, created_at=clock.now())).reason not in (
        "signal",
        "people_win",
        "other_system",
    )
    await hm.stop()


async def test_a_switch_that_goes_on_and_off_again_is_a_blink_too(tmp_path: Path) -> None:
    """Not only a real lamp: the switch of a lamp that goes on and off within a minute shows
    something. A switch that is no lamp, such as a pump, is another system."""
    config = _air_warning(0)
    bad = config["actions"][0]["choose"][0]["sequence"]
    bad += [
        {"action": "switch.turn_on", "target": {"entity_id": WALL}},
        {"delay": {"seconds": 5}},
        {"action": "switch.turn_off", "target": {"entity_id": WALL}},
    ]
    hm, _clock, _ha = await _start(tmp_path, config)
    assert hm.gate is not None
    assert hm.automations.readings[CO2].signal
    assert WALL not in hm.gate.state.other_system
    del hm.gate.state.roles[WALL]  # the same switch, but not of a lamp
    await hm._sync_automations()
    assert not hm.automations.readings[CO2].signal
    await hm.stop()


def test_switched_over_and_back_in_every_form() -> None:
    """Repeated, with two lamps, as a device action or inside a choice: an even number of times
    over is back as it was. Odd, or a check or a wait for something in between, is not."""
    over = {"action": "light.toggle", "target": {"entity_id": "light.a"}}
    both = {"action": "light.toggle", "target": {"entity_id": ["light.a", "light.b"]}}
    device = {"type": "toggle", "domain": "switch", "device_id": "d", "entity_id": "reg-s"}
    wait = {"delay": {"seconds": 1}}
    check = {"condition": "state", "entity_id": "light.a", "state": "on"}
    until_still = {"wait_for_trigger": [{"trigger": "state", "entity_id": "binary_sensor.m"}]}

    def again(count: Any, *steps: dict[str, Any]) -> dict[str, Any]:
        return {"repeat": {"count": count, "sequence": list(steps)}}

    blinks: list[list[Any]] = [
        [over, wait, over],
        [check, over, wait, over],
        [over, wait, over, check, {"action": "notify.notify"}],
        [again(4, over, wait)],
        [again("{{ n }}", over, wait, over, wait)],
        [both, wait, both],
        [both, wait, over, {"action": "light.toggle", "target": {"entity_id": "light.b"}}],
        [device, wait, device],
        [{"if": [check], "then": [over, wait, over]}],
        [over, {**over, "enabled": False}, wait, over],
    ]
    no_blinks: list[list[Any]] = [
        [over],
        [over, wait, over, wait, over],
        [again(3, over, wait)],
        [again("{{ n }}", over, wait)],
        [both, wait, over],
        [over, check, over],
        [over, "{{ is_state('light.a', 'on') }}", over],
        [over, until_still, over],
        [{"if": [check], "then": [over]}, over],
        [over, {**over, "enabled": False}],
        [over, wait, over, {"action": "light.turn_on", "target": {"entity_id": "light.a"}}],
    ]
    state = State("automation.x", "on", {"friendly_name": "X"}, local(19, 20, 0))
    triggers = [{"trigger": "webhook", "webhook_id": "abc"}]
    for actions, ends in [(a, True) for a in blinks] + [(a, False) for a in no_blinks]:
        read = parse_automation(state, {"triggers": triggers, "actions": actions})
        assert read.ends is ends, actions


async def test_another_lamp_off_is_no_blink(tmp_path: Path) -> None:
    """One lamp on or over and another one off is choosing light, for the television for
    example: that automation stays another system for both lamps."""
    other = {"action": "light.turn_off", "target": {"entity_id": "light.living_ceiling"}}
    for i, first in enumerate(("switch.turn_on", "switch.toggle")):
        config = _air_warning(0)
        config["actions"] = [{"action": first, "target": {"entity_id": WALL}}, other]
        hm, _clock, _ha = await _start(tmp_path / str(i), config)
        assert hm.gate is not None
        assert not hm.automations.readings[CO2].signal, first
        assert {WALL, "light.living_ceiling"} <= hm.gate.state.other_system, first
        await hm.stop()
