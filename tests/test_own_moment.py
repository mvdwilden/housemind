"""An automation with a time, a start or a condition of its own (E4.25, E4.26, E1.12; final audit of
0.5.0, R3-P1-14). On 0.5.0 Autonomous switched every automation for the same device off, also the
lamp of Monday at seven and 'not during a film', and nobody heard it: the Logboek said "because you
asked". Now only what does the same for the same reason goes off by itself, and that is said; the
others stay on, with one question that names what stops. Each test fails on 0.5.0."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from housemind.brain.automations import Own, Status, load_hand_words, read_automation
from housemind.brain.readiness import automation_state, readiness
from housemind.core.model import Entity, Source, State
from housemind.server import views
from tests.test_automation_in_row import _expert, _row
from tests.test_automations import HALL, HALL_CONFIG, start
from tests.test_automations_follow import (
    CURTAIN,
    CURTAIN_CONFIG,
    ON,
    TIMER,
    TIMER_CONFIG,
    _act,
    _autonomous,
    _texts,
)
from tests.test_proof_one_yes import _review

ADMIN = "demo-user-1"
LAMP = _act("light.turn_on", "light.hall")
OUT = _act("light.turn_off", "light.hall")
MOTION = HALL_CONFIG["triggers"][0]
GONE = {**MOTION, "to": "off", "for": {"minutes": 5}}
FILM = {"condition": "state", "entity_id": "input_boolean.film", "state": "off"}
DARK = {"condition": "sun", "after": "sunset"}
MONDAY = {"condition": "time", "weekday": ["mon"]}


async def _asked(hm: Any, name: str) -> list[dict[str, Any]]:
    """The questions about this automation an administrator has waiting."""
    notices = await views.notifications(hm, "nl", True, ADMIN)
    return [n for n in notices if f"‘{name}’" in str(n["text"]) and "yes" in n["actions"]]


async def _film(hm: Any, ha: Any) -> None:
    for model in (ha.model, hm.model):
        model.entities["input_boolean.film"] = Entity("input_boolean.film", "r-film", "Film")
    ha.states["input_boolean.film"] = State("input_boolean.film", "off", {}, hm.clock.now())


OWN: dict[str, tuple[list[Any], list[Any], list[Any], set[str]]] = {
    "motion": ([MOTION], [], [LAMP], set()),
    "in the dark": ([MOTION], [DARK], [LAMP], set()),
    "only when the lamp is off": (
        [MOTION],
        [{"condition": "state", "entity_id": "light.hall", "state": "off"}],
        [LAMP],
        set(),
    ),
    "on and out again": ([MOTION], [], [LAMP, {"wait_for_trigger": [GONE]}, OUT], set()),
    "nobody there": ([GONE], [], [OUT], set()),
    "not during a film": ([MOTION], [DARK, FILM], [LAMP], {"only_if"}),
    "a film, on the way": (
        [MOTION],
        [],
        [{"choose": [{"conditions": [FILM], "sequence": [LAMP]}]}],
        {"only_if"},
    ),
    "a film, as if": ([MOTION], [], [{"if": [FILM], "then": [LAMP]}], {"only_if"}),
    "a film, between two steps": ([MOTION], [], [FILM, LAMP], {"only_if"}),
    "a template": ([MOTION], ["{{ is_state('x', 'on') }}"], [LAMP], {"only"}),
    "Monday at seven": (
        [{"trigger": "time", "at": "07:00:00"}],
        [MONDAY],
        [LAMP],
        {"time", "only_time"},
    ),
    "a time someone sets": ([{"trigger": "time", "at": "input_datetime.up"}], [], [LAMP], {"by"}),
    "two hours on": (
        [{"trigger": "state", "entity_id": "light.hall", "to": "on", "for": "02:00:00"}],
        [],
        [OUT],
        {"after"},
    ),
    "motion or a time": ([MOTION, {"trigger": "time", "at": "07:00"}], [], [LAMP], {"time"}),
    "out after ten minutes": ([MOTION], [], [LAMP, {"delay": {"minutes": 10}}, OUT], {"then"}),
    "sunset": ([{"trigger": "sun", "event": "sunset"}], [], [LAMP], {"sun_down"}),
}


@pytest.mark.parametrize("name", OWN)
async def test_what_is_its_own(tmp_path: Path, name: str) -> None:
    """A start or a condition HouseMind's rules do not have – wherever it stands in the
    automation. The dark, the lamp itself and who is there are HouseMind's too."""
    triggers, conditions, actions, own = OWN[name]
    hm, _clock, ha = await start(tmp_path, {})
    await _film(hm, ha)
    config = {**HALL_CONFIG, "triggers": triggers, "conditions": conditions, "actions": actions}
    await ha.add_automation(HALL, "Hall light", config)
    automation = next(a for a in await ha.automations() if a.entity_id == HALL)
    assert hm.gate is not None
    reading = read_automation(
        automation,
        hm.model,
        hm.catalog,
        hm.gate.state.roles,
        hm.skill_params,
        hm.area_roles,
        load_hand_words(hm.paths.knowledge),
    )
    assert {o.what for o in reading.own} == own
    if "film" in name:
        assert reading.own == (Own("only_if", entity="input_boolean.film"),)
    await hm.stop()


async def test_one_yes_of_its_own_that_names_what_stops(tmp_path: Path) -> None:
    """A lamp at nine: HouseMind is on Autonomous there, the automation stays on and holds its
    lamp. One question, in Wacht op jou, says what stops. After a yes it goes off; after a step
    back it is on again, and on Autonomous once more off without a second question."""
    hm, _clock, ha = await start(tmp_path, {})
    await _expert(hm)
    await _autonomous(hm, ON)
    await ha.add_automation(TIMER, "Hall at nine", TIMER_CONFIG)
    await _review(hm)
    assert ha.states[TIMER].state == "on"
    assert hm.gate is not None and "light.hall" in hm.gate.state.other_system
    (question,) = await _asked(hm, "Hall at nine")
    assert "Dan stopt ook: haar vaste tijd, 09:00." in question["text"]
    assert "0 dagen" not in question["text"]  # nothing was watched for this
    assert automation_state(hm, hm.automations.readings[TIMER], False) == "own"
    await _review(hm)
    assert len(await _asked(hm, "Hall at nine")) == 1

    assert (await hm.answer_automation(TIMER, True, ADMIN))["ok"]
    assert ha.states[TIMER].state == "off" and not await _asked(hm, "Hall at nine")
    await hm.set_admin_step("light_on_entry@hall", "propose", ADMIN)
    assert ha.states[TIMER].state == "on"
    await hm.set_admin_step("light_on_entry@hall", "autonomous", ADMIN)
    await _review(hm)
    assert ha.states[TIMER].state == "off" and not await _asked(hm, "Hall at nine")
    await hm.stop()


async def test_never_leaves_it_on(tmp_path: Path) -> None:
    hm, _clock, ha = await start(tmp_path, {})
    await _expert(hm)
    await _autonomous(hm, ON)
    await ha.add_automation(TIMER, "Hall at nine", TIMER_CONFIG)
    await _review(hm)
    assert (await hm.answer_automation(TIMER, False, ADMIN))["ok"]
    for _ in range(2):
        await _review(hm)
    assert ha.states[TIMER].state == "on" and not await _asked(hm, "Hall at nine")
    assert hm.automations.status[TIMER] is Status.DECLINED
    await hm.stop()


async def test_the_administrators_own_choice_names_them_before_and_after(tmp_path: Path) -> None:
    """Before Autonomous: which go off by themselves, and which HouseMind asks about. After it: the
    same again, and the Logboek does not say that someone asked for it."""
    not_the_film = {**HALL_CONFIG, "id": "2", "conditions": [FILM]}
    kitchen = {"entity_id": "light.kitchen"}
    not_the_film["triggers"] = [{**MOTION, "entity_id": "binary_sensor.kitchen_motion"}]
    not_the_film["actions"] = [{"action": "light.turn_on", "target": kitchen}]
    hm, _clock, ha = await start(
        tmp_path, {HALL: HALL_CONFIG, "automation.kitchen": {**not_the_film, "alias": "No film"}}
    )
    await _film(hm, ha)
    await _expert(hm)
    await _review(hm)
    card = next(p for p in await readiness(hm, "nl", 4, True) if p["domain"] == "lighting")
    assert card["own"]["goes"] == (
        "Op Autonoom gaat vanzelf uit, want dat doe ik dan zelf: ‘Hall light at motion’. "
        "Over ‘No film’ vraag ik je dan eerst."
    )
    row = await _row(hm, "light_on_entry", "hall")
    assert "‘Hall light at motion’" in row["own"]["goes"] and "film" not in row["own"]["goes"]

    await hm.set_admin_step("lighting", "autonomous", ADMIN)
    await _review(hm)
    assert [ha.states[e].state for e in (HALL, "automation.kitchen")] == ["off", "on"]
    assert any("‘Hall light at motion’ staat nu uit" in x for x in await _texts(hm))
    assert len(await _asked(hm, "No film")) == 1
    done = next(r.decision for r in hm.recent.values() if r.decision.request.entity_id == HALL)
    assert "vroeg" not in hm.explain(done, 2, "nl")[0]
    question = (await _row(hm, "light_on_entry", "kitchen"))["question"]
    assert "haar voorwaarde met" in question["text"]
    await hm.stop()


async def test_a_limit_lifted_says_it_too(tmp_path: Path) -> None:
    """The list of parts (E4.3): with the limit gone, the rules that earned it go on, and with
    them the automations."""
    hm, _clock, ha = await start(tmp_path, {HALL: HALL_CONFIG, CURTAIN: CURTAIN_CONFIG})
    await _expert(hm)
    await _autonomous(hm, ON)
    await hm.set_parts({"lighting": "propose", "covers": "propose"}, ADMIN, True)
    await _review(hm)
    parts = {p["part"]: p["goes"] for p in views.parts_view(hm, "nl")}
    assert "‘Hall light at motion’" in str(parts["lighting"])
    assert parts["covers"] is None  # not earned yet: nothing goes off
    assert ha.states[HALL].state == "on"
    await hm.set_parts({"lighting": "autonomous"}, ADMIN, True)
    assert ha.states[HALL].state == "off"
    assert {p["part"]: p["goes"] for p in views.parts_view(hm, "nl")}["lighting"] is None
    await hm.stop()


async def test_the_one_with_its_own_time_keeps_the_others_for_the_same_lamp(tmp_path: Path) -> None:
    """All of them or none (E3.51): one question for both."""
    hm, _clock, ha = await start(tmp_path, {HALL: HALL_CONFIG, TIMER: TIMER_CONFIG})
    await _expert(hm)
    await hm.set_admin_step("lighting", "autonomous", ADMIN)
    await _review(hm)
    assert [ha.states[e].state for e in (HALL, TIMER)] == ["on", "on"]
    (question,) = await _asked(hm, "Hall at nine")
    assert "‘Hall light at motion’" in question["text"]
    await hm.stop()


async def test_what_an_older_version_took_over_stays_off_and_is_said_once(tmp_path: Path) -> None:
    """Nobody's house changes by an update (E4.26): it stays off, the administrators hear once
    that it had something of its own, and it follows Autonomous as before."""
    hm, clock, ha = await start(tmp_path, {CURTAIN: CURTAIN_CONFIG})
    await _expert(hm)
    await _autonomous(hm, ("covers_close_dark", "living"), ("covers_open_morning", "living"))
    await ha.simulate(CURTAIN, "off", by=Source.HOUSEMIND)
    await hm.automations.set_status(CURTAIN, Status.TURNED_OFF, clock.now(), None)
    hm.automations.switched(CURTAIN, on=False)
    for _ in range(3):
        await _review(hm)
    assert ha.states[CURTAIN].state == "off"
    told = [x for x in await _texts(hm) if "Curtain at four" in x]
    assert len(told) == 1 and "iets eigens" in told[0] and "Zet haar weer aan" in told[0]
    await hm.set_admin_step("covers", "propose", ADMIN)
    assert ha.states[CURTAIN].state == "on"
    await hm.set_admin_step("covers", "autonomous", ADMIN)
    await _review(hm)
    assert ha.states[CURTAIN].state == "off"
    await hm.stop()


async def test_the_question_is_there_in_each_language(tmp_path: Path) -> None:
    hm, _clock, ha = await start(tmp_path, {})
    await _expert(hm)
    await _autonomous(hm, ON)
    await ha.add_automation(TIMER, "Hall at nine", {**TIMER_CONFIG, "conditions": [MONDAY]})
    await _review(hm)
    for lang, time in (
        ("nl", "vaste tijd"),
        ("en", "fixed time"),
        ("de", "feste Zeit"),
        ("fr", "heure fixe"),
    ):
        notices = await views.notifications(hm, lang, True, ADMIN)
        (text,) = [str(n["text"]) for n in notices if "‘Hall at nine’" in str(n["text"])]
        assert time in text and "09:00" in text and "{" not in text and "ui." not in text
        (listed,) = [a for a in views.automations(hm, lang) if a["id"] == TIMER]
        assert listed["state"] == "own" and time in listed["text"] and "{" not in listed["text"]
    await hm.stop()
