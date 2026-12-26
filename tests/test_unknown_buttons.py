"""A button HouseMind does not know is still somebody's button (E1.11, E4.20, E4.26; audit of
0.4.58, P1-07 and P1-08). Buttons of many makes are recognised; and an automation that a person
may start – by a trigger HouseMind cannot place, or by a button besides a sensor – never goes off
by itself. On 0.4.58 the ones without a tick below stood dead after Autonomous."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from housemind.brain.automations import Status, load_hand_words, read_automation
from housemind.core.model import Entity, Source, State
from tests.test_automation_in_row import _expert
from tests.test_automations import HALL, HALL_CONFIG, start
from tests.test_automations_follow import ON, TIMER, TIMER_CONFIG, _act, _autonomous, _texts
from tests.test_proof_one_yes import _review

BUTTON = "automation.button_on_the_couch"
LAMP = _act("light.turn_on", "light.hall")

PRESSED: dict[str, dict[str, Any]] = {
    "zha": {"trigger": "event", "event_type": "zha_event"},
    "zigbee2mqtt topic": {"trigger": "mqtt", "topic": "zigbee2mqtt/couch/action"},
    "zigbee2mqtt sensor": {"trigger": "state", "entity_id": "sensor.couch_action", "to": "single"},
    "xiaomi": {"trigger": "event", "event_type": "xiaomi_aqara.click"},
    "esphome": {"trigger": "event", "event_type": "esphome.couch_button"},
    "z-wave": {"trigger": "event", "event_type": "zwave_js_value_notification"},
    "tag": {"trigger": "tag", "tag_id": "abc"},
    "spoken": {"trigger": "conversation", "command": ["film kijken"]},
}
UNPLACED: dict[str, dict[str, Any]] = {
    "knx event": {"trigger": "event", "event_type": "knx_event"},
    "knx telegram": {"trigger": "knx.telegram", "destination": "1/1/1"},
    "radio": {"trigger": "event", "event_type": "rfxtrx_event"},
    "tasmota": {"trigger": "mqtt", "topic": "stat/couch/RESULT"},
    "webhook": {"trigger": "webhook", "webhook_id": "x"},
    "template": {"trigger": "template", "value_template": "{{ 1 }}"},
    "remote": {"trigger": "device", "domain": "x", "device_id": "d", "type": "scene_1"},
}


def _config(*triggers: dict[str, Any]) -> dict[str, Any]:
    return {"id": "b", "alias": "Button", "triggers": list(triggers), "actions": [LAMP]}


async def _house(tmp_path: Path, config: dict[str, Any]) -> Any:
    hm, clock, ha = await start(tmp_path, {})
    for name in ("couch_action", "vibration_action"):
        entity = f"sensor.{name}"
        ha.model.entities[entity] = Entity(entity, f"r-{entity}", name, area_id="hall")
        ha.states[entity] = State(entity, "", {}, clock.now())
        hm.model.entities[entity] = ha.model.entities[entity]
    await _expert(hm)
    await _autonomous(hm, ON)
    await ha.add_automation(BUTTON, "Button", config)
    await _review(hm)
    return hm, clock, ha


@pytest.mark.parametrize("kind", PRESSED)
async def test_a_button_of_any_make_is_the_hand(tmp_path: Path, kind: str) -> None:
    hm, _clock, ha = await _house(tmp_path, _config(PRESSED[kind]))
    reading = hm.automations.readings[BUTTON]
    assert reading.hand is (Source.PERSON if kind == "spoken" else Source.PHYSICAL)
    assert ha.states[BUTTON].state == "on" and not reading.maybe_hand
    assert "light.hall" not in hm.gate.state.other_system  # HouseMind goes on beside it
    await hm.stop()


@pytest.mark.parametrize("kind", UNPLACED)
async def test_what_housemind_cannot_place_never_goes_off_by_itself(
    tmp_path: Path, kind: str
) -> None:
    """It stays on, also with a rule for that lamp on Autonomous. An administrator can still say
    yes, and hears that what starts it stops too."""
    hm, _clock, ha = await _house(tmp_path, _config(UNPLACED[kind]))
    reading = hm.automations.readings[BUTTON]
    assert reading.maybe_hand and reading.hand is None
    assert ha.states[BUTTON].state == "on"
    asked = [x for x in await _texts(hm) if "Button" in x]
    assert len(asked) == 1 and "wat haar nu start, misschien een knop" in asked[0], asked
    await hm.stop()


async def test_a_button_besides_a_sensor_keeps_working(tmp_path: Path) -> None:
    """Motion or a press: HouseMind does what the motion did, but not the press."""
    motion = HALL_CONFIG["triggers"][0]
    hm, _clock, ha = await _house(tmp_path, _config(motion, PRESSED["zha"]))
    assert ha.states[BUTTON].state == "on"
    question = hm.automation_question(*ON)
    assert question is not None and question["kind"] == "off" and question["start"]
    done = await hm.turn_off_automation(BUTTON, "demo-user-1", along=True)
    assert done["ok"] and ha.states[BUTTON].state == "off"  # after a yes of its own
    await _review(hm)
    assert ha.states[BUTTON].state == "off"  # and that yes holds
    await hm.stop()


async def test_a_vibration_sensor_presses_nothing(tmp_path: Path) -> None:
    shaken = {"trigger": "state", "entity_id": "sensor.vibration_action", "to": "vibration"}
    hm, _clock, _ha = await _house(tmp_path, _config(shaken))
    assert hm.automations.readings[BUTTON].hand is None
    await hm.stop()


async def _taken_before(tmp_path: Path) -> tuple[Any, Any]:
    """Motion or a press on a KNX button: a version before 0.5.0 switched it off without a yes."""
    motion = HALL_CONFIG["triggers"][0]
    hm, clock, ha = await _house(tmp_path, _config(motion, UNPLACED["knx event"]))
    await ha.simulate(BUTTON, "off", by=Source.HOUSEMIND)
    await hm.automations.set_status(BUTTON, Status.TURNED_OFF, clock.now(), None)
    hm.automations.switched(BUTTON, on=False)
    await _review(hm)
    return hm, ha


async def test_taken_over_silently_before_stays_off_and_housemind_asks(tmp_path: Path) -> None:
    """An update changes nobody's house: what HouseMind did yesterday it does today. Switched on
    again by itself, an automation that only puts a lamp on left it burning (review of 0.5.0).
    The administrators hear once that a button may have started it; the question is in its row."""
    hm, ha = await _taken_before(tmp_path)
    assert ha.states[BUTTON].state == "off"
    assert "light.hall" not in hm.gate.state.other_system  # HouseMind still does the lamp
    question = hm.automation_question(*ON)
    assert question is not None and question["kind"] == "on" and question["start"]
    told = [x for x in await _texts(hm) if "Button" in x and "misschien" in x.lower()]
    assert len([x for x in told if "eerder uitgezet" in x]) == 1, told
    await _review(hm)
    assert [x for x in await _texts(hm) if "eerder uitgezet" in x] == [
        x for x in told if "eerder uitgezet" in x
    ]
    await hm.stop()


@pytest.mark.parametrize("again", [True, False])
async def test_the_answer_about_the_button_holds(tmp_path: Path, again: bool) -> None:
    hm, ha = await _taken_before(tmp_path)
    if again:
        assert (await hm.restore_automation(BUTTON, "demo-user-1"))["ok"]
    else:
        assert (await hm.keep_automation_off(BUTTON, "demo-user-1"))["ok"]
    await _review(hm)
    assert ha.states[BUTTON].state == ("on" if again else "off")
    question = hm.automation_question(*ON)
    assert question is None or question["declined"]
    if not again:  # a yes to HouseMind: it goes back on when HouseMind no longer does the lamp
        await hm.set_admin_step("light_on_entry@hall", "observe", "demo-user-1")
        assert ha.states[BUTTON].state == "on"
    await hm.stop()


OF_A_ROOM: dict[str, dict[str, Any]] = {
    "motion": {"trigger": "motion.detected", "target": {"area_id": "hall"}},
    "occupancy": {"trigger": "occupancy.detected", "target": {"floor_id": "ground"}},
    "door": {"trigger": "door.opened", "target": {"label_id": "entry"}},
    "sunset": {"trigger": "sun.sunset"},
}


@pytest.mark.parametrize("kind", OF_A_ROOM)
async def test_motion_in_a_room_is_no_button(tmp_path: Path, kind: str) -> None:
    """Home Assistant's own triggers can be aimed at a room, a floor or a label: motion is motion
    then too, and HouseMind takes it over as before (review of 0.5.0)."""
    hm, _clock, ha = await _house(tmp_path, _config(OF_A_ROOM[kind]))
    assert not hm.automations.readings[BUTTON].maybe_hand
    assert ha.states[BUTTON].state == "off"
    await hm.stop()


async def test_a_button_of_a_room_is_a_button(tmp_path: Path) -> None:
    pressed = {"trigger": "button.pressed", "target": {"area_id": "hall"}}
    hm, _clock, ha = await _house(tmp_path, _config(pressed))
    assert hm.automations.readings[BUTTON].maybe_hand
    assert ha.states[BUTTON].state == "on"
    await hm.stop()


async def test_another_moment_is_said(tmp_path: Path) -> None:
    """A lamp at nine: HouseMind runs that lamp from now on, but at another moment. The
    administrators hear that, and how to keep it (E4.26); motion is the same moment."""
    hm, _clock, ha = await start(tmp_path, {})
    await _expert(hm)
    await _autonomous(hm, ON)
    await ha.add_automation(TIMER, "Hall at nine", TIMER_CONFIG)
    await _review(hm)
    assert ha.states[TIMER].state == "off"  # the administrator's choice of 07-12-2026 (B-520)
    told = [x for x in await _texts(hm) if "Hall at nine" in x]
    assert len(told) == 1 and "ander moment" in told[0] and "Zet haar weer aan" in told[0]
    await hm.stop()


async def test_a_condition_of_the_house_itself_is_said_too(tmp_path: Path) -> None:
    """Only outside the film: HouseMind does not know that. The sun and the light it does."""
    hm, _clock, ha = await start(tmp_path, {})
    film = {"condition": "state", "entity_id": "input_boolean.film", "state": "off"}
    dark = {"condition": "sun", "after": "sunset"}
    read = []
    for conditions in ([], [dark], [dark, film]):
        await ha.add_automation(HALL, "Hall light", {**HALL_CONFIG, "conditions": conditions})
        automation = next(a for a in await ha.automations() if a.entity_id == HALL)
        assert hm.gate is not None
        read.append(
            read_automation(
                automation,
                hm.model,
                hm.catalog,
                hm.gate.state.roles,
                hm.skill_params,
                hm.area_roles,
                load_hand_words(hm.paths.knowledge),
            ).same_moment
        )
    assert read == [True, True, False]
    await hm.stop()
