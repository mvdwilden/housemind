"""A wall switch or push button on an input of a relay, KNX or ESPHome (E4.20, final audit of 0.5.0,
R3-P1-15): Home Assistant shows an on/off sensor and does not say that people press it. On 0.5.0
Autonomous switched its automation off, and the switch on the wall did nothing any more. Now that
automation stays on and HouseMind asks once whether it is a button. Each test fails on 0.5.0."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from housemind.brain.automations import Status
from housemind.brain.readiness import automation_state
from housemind.core.model import Entity, Source, State
from housemind.server import views
from housemind.server.views import house_knowledge
from tests.test_automation_in_row import _expert
from tests.test_automations import HALL_CONFIG, start
from tests.test_automations_follow import OFF, ON, _act, _autonomous, _texts
from tests.test_proof_one_yes import _review

ADMIN = "demo-user-1"
INPUT = "binary_sensor.input_hall"
WALL = "automation.wall"
KEY = f"entity:{INPUT}:button"
LAMP = "light.hall"


def _each_way(entity: str = INPUT) -> dict[str, Any]:
    """On puts the lamp on, off puts it off: a rocker on the wall."""
    return {
        "id": "9",
        "alias": "Hall switch",
        "triggers": [
            {"trigger": "state", "entity_id": entity, "to": "on", "id": "up"},
            {"trigger": "state", "entity_id": entity, "to": "off", "id": "down"},
        ],
        "actions": [
            {
                "choose": [
                    {
                        "conditions": [{"condition": "trigger", "id": side}],
                        "sequence": [_act(f"light.turn_{way}", LAMP)],
                    }
                    for side, way in (("up", "on"), ("down", "off"))
                ]
            }
        ],
    }


def _over(entity: str = INPUT, **trigger: Any) -> dict[str, Any]:
    """Every press switches the lamp over: a push button."""
    return {
        "id": "9",
        "alias": "Hall switch",
        "triggers": [{"trigger": "state", "entity_id": entity, **trigger}],
        "actions": [_act("light.toggle", LAMP)],
    }


async def _house(
    tmp_path: Path,
    config: dict[str, Any],
    name: str = "Input hall",
    kind: str | None = None,
    platform: str = "esphome",
    autonomous: bool = True,
) -> tuple[Any, Any, Any]:
    hm, clock, ha = await start(tmp_path, {})
    entity = Entity(INPUT, "r-input", name, area_id="hall", platform=platform, device_class=kind)
    for model in (ha.model, hm.model):
        model.entities[INPUT] = entity
    ha.states[INPUT] = State(INPUT, "off", {}, clock.now())
    await _expert(hm)
    if autonomous:
        await _autonomous(hm, ON, OFF)
    await ha.add_automation(WALL, "Hall switch", config)
    await _review(hm)
    return hm, clock, ha


async def _asked(hm: Any, lang: str = "nl") -> list[dict[str, Any]]:
    """The questions about the input and its automation that wait for an administrator."""
    notices = await views.notifications(hm, lang, True, ADMIN)
    return [
        n
        for n in notices
        if n["actions"] and ("Input hall" in str(n["text"]) or "Hall switch" in str(n["text"]))
    ]


@pytest.mark.parametrize("config", [_each_way(), _over()], ids=["rocker", "push button"])
@pytest.mark.parametrize("kind", [None, "power"])
async def test_one_question_and_the_switch_goes_on_working(
    tmp_path: Path, config: dict[str, Any], kind: str | None
) -> None:
    """Until the answer it works and HouseMind keeps off its lamp. After yes it still works, is
    the hand of whoever presses it, and HouseMind works the lamp as well."""
    hm, _clock, ha = await _house(tmp_path, config, kind=kind)
    assert ha.states[WALL].state == "on" and hm.gate is not None
    assert LAMP in hm.gate.state.other_system
    assert automation_state(hm, hm.automations.readings[WALL], False) == "button"
    (question,) = await _asked(hm)
    assert question["text"].startswith("Is Input hall een knop of schakelaar die jullie indrukken?")
    assert "‘Hall switch’" in question["text"]
    await _review(hm)
    assert len(await _asked(hm)) == 1

    assert await hm.answer_knowledge(KEY, True)
    assert not await _asked(hm)
    assert hm.automations.readings[WALL].hand is Source.PHYSICAL
    assert INPUT in hm.gate.state.hand_switches and LAMP not in hm.gate.state.other_system
    assert ha.tracker.hands[WALL] is Source.PHYSICAL
    for _ in range(3):
        await _review(hm)
    assert ha.states[WALL].state == "on" and not await _asked(hm)
    assert not any("staat nu uit" in x for x in await _texts(hm))
    await hm.stop()


async def test_every_press_does_something(tmp_path: Path) -> None:
    """HouseMind put the lamp on for someone coming in, and the rocker still stands on off: the
    first press puts the lamp out (E5.34), as with a switch Home Assistant does know."""
    hm, clock, ha = await _house(tmp_path, _each_way())
    assert await hm.answer_knowledge(KEY, True)
    assert INPUT in hm.lamp_switches and INPUT in hm.switch_ways
    await ha.simulate("binary_sensor.hall_motion", "on")
    await ha.simulate(LAMP, "on", {"brightness": 128}, by=Source.HOUSEMIND)
    await clock.advance(60)
    await hm.settled()
    await ha.simulate(INPUT, "on", by=Source.PHYSICAL)
    await hm.settled()
    assert ha.states[LAMP].state == "off"
    await hm.stop()


async def test_no_button_goes_the_usual_way(tmp_path: Path) -> None:
    """After no it is a sensor like any other: its automation has a start of its own, so
    HouseMind asks whether it may go (E4.25). The answer can be taken back."""
    hm, _clock, ha = await _house(tmp_path, _each_way())
    assert await hm.answer_knowledge(KEY, False)
    await _review(hm)
    assert ha.states[WALL].state == "on"
    assert not hm.automations.readings[WALL].maybe_hand
    (question,) = await _asked(hm)
    assert question["text"].startswith("De automatisering ‘Hall switch’")
    assert await hm.reopen_knowledge(KEY)
    assert automation_state(hm, hm.automations.readings[WALL], False) == "button"
    await hm.stop()


NOT: dict[str, dict[str, Any]] = {
    "a motion sensor by its name": {"name": "Beweging hal"},
    "a door by its name": {"name": "Hall door"},
    "worked out by Home Assistant": {"platform": "template"},
    "of a kind": {"kind": "motion"},
    "on for ten minutes": {"config": _over(to="on", **{"for": "00:10:00"})},
    "only a message": {
        "config": {**_over(), "actions": [{"action": "notify.notify", "data": {"message": "x"}}]}
    },
}


@pytest.mark.parametrize("what", NOT)
async def test_what_it_does_not_ask_about(tmp_path: Path, what: str) -> None:
    given = {"config": _over(), **NOT[what]}
    hm, _clock, _ha = await _house(tmp_path, **given)
    assert not hm.button_doubts() and hm.knowledge.get("entity", INPUT, "button") is None
    assert not hm.automations.readings[WALL].buttons
    await hm.stop()


async def test_not_in_a_hurry_below_autonomous(tmp_path: Path) -> None:
    """HouseMind does not do the lamp there: no question on a phone, only a line in Brein."""
    hm, _clock, ha = await _house(tmp_path, _over(), autonomous=False)
    assert not await _asked(hm) and ha.states[WALL].state == "on"
    rows = [r for r in house_knowledge(hm, "nl")["rows"] if r["id"] == KEY]
    assert [(r["label"], r["state"]) for r in rows] == [("Knop of sensor", "open")]
    await hm.stop()


async def test_one_that_was_taken_over_before(tmp_path: Path) -> None:
    """An older version switched it off and the wall switch died. It stays off until someone says
    what it is – nobody's house changes by an update –, and goes back on at once after yes."""
    hm, clock, ha = await start(tmp_path, {})
    for model in (ha.model, hm.model):
        model.entities[INPUT] = Entity(INPUT, "r-input", "Input hall", area_id="hall")
    ha.states[INPUT] = State(INPUT, "off", {}, clock.now())
    await _expert(hm)
    await _autonomous(hm, ON, OFF)
    await ha.add_automation(WALL, "Hall switch", _each_way())
    await hm._sync_automations()
    await ha.simulate(WALL, "off", by=Source.HOUSEMIND)
    await hm.automations.set_status(WALL, Status.TURNED_OFF, clock.now(), None)
    hm.automations.switched(WALL, on=False)
    for _ in range(3):
        await _review(hm)
    assert ha.states[WALL].state == "off"
    (question,) = await _asked(hm)
    assert "knop of schakelaar" in question["text"]
    assert await hm.answer_knowledge(KEY, True)
    assert ha.states[WALL].state == "on"
    await _review(hm)
    assert ha.states[WALL].state == "on"
    await hm.stop()


async def test_a_motion_sensor_besides_it_still_goes_off(tmp_path: Path) -> None:
    """Of the same lamp: the wall switch keeps working, what HouseMind does itself goes off –
    but only once it is clear that the other is a button."""
    hm, _clock, ha = await _house(tmp_path, _over())
    await ha.add_automation("automation.motion", "Hall light at motion", HALL_CONFIG)
    await _review(hm)
    assert [ha.states[e].state for e in (WALL, "automation.motion")] == ["on", "on"]
    assert await hm.answer_knowledge(KEY, True)
    await _review(hm)
    assert [ha.states[e].state for e in (WALL, "automation.motion")] == ["on", "off"]
    await hm.stop()


async def test_the_question_in_each_language(tmp_path: Path) -> None:
    hm, _clock, _ha = await _house(tmp_path, _over())
    finding = hm.knowledge.get("entity", INPUT, "button")
    assert finding is not None
    for lang in ("nl", "en", "de", "fr"):
        (question,) = await _asked(hm, lang)
        assert "Input hall" in question["text"] and "‘Hall switch’" in question["text"]
        (row,) = [r for r in house_knowledge(hm, lang)["rows"] if r["id"] == KEY]
        (line,) = [a for a in views.automations(hm, lang) if a["id"] == WALL]
        for text in (question["text"], row["label"], row["what"], row["why"], line["text"]):
            assert text and "{" not in text and "ui." not in text and "button_" not in text
    await hm.stop()
