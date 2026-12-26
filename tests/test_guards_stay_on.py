"""What keeps the house safe stays on, and every way of writing an automation is read (E3.52, E4.25,
E4.26, B-590, B-591; the reviewers of 0.5.1). A yes switched off the automation that lights the hall
at smoke or motion, or that locks the door as well. A condition in short form ("or:") and a trigger
inside a trigger were not seen at all, so what was the residents' own went off without a question.
Each test fails on 0.5.0 or on the first 0.5.1."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.automations import Status
from housemind.brain.readiness import automation_state
from housemind.core.model import Entity, State
from housemind.server import views
from tests.test_automation_in_row import _expert, _row
from tests.test_automations import EVENING, HALL, HALL_CONFIG, start
from tests.test_automations_follow import ON, _act, _autonomous, _texts
from tests.test_own_moment import ADMIN, DARK, FILM, GONE, LAMP, MOTION, OUT, _asked, _film
from tests.test_proof_one_yes import _review

SMOKE = {"trigger": "state", "entity_id": "binary_sensor.hall_smoke", "to": "on"}
CURTAIN_OPEN = _act("cover.open_cover", "cover.living_curtain")
LOCK = _act("lock.lock", "lock.front_door")
ARM = _act("alarm_control_panel.alarm_arm_night", "alarm_control_panel.home")
SEVEN = {"trigger": "time", "at": "07:00"}
X = "automation.x"
SWITCH, DOOR = "input_boolean.film", "binary_sensor.front_door"


def _config(triggers: list[Any], conditions: list[Any], actions: list[Any]) -> dict[str, Any]:
    return {
        "id": "x",
        "alias": "X",
        "triggers": triggers,
        "conditions": conditions,
        "actions": actions,
    }


def _state(entity_id: str, state: str) -> dict[str, Any]:
    return {"condition": "state", "entity_id": entity_id, "state": state}


def _per_room(ways: dict[str, str]) -> dict[str, Any]:
    """One automation for the whole house: motion in one room, and the lamp of a room."""
    return _config(
        [{**MOTION, "entity_id": f"binary_sensor.{room}_motion", "id": room} for room in ways],
        [],
        [
            {
                "choose": [
                    {
                        "conditions": [{"condition": "trigger", "id": [room]}],
                        "sequence": [_act("light.turn_on", f"light.{lamp}")],
                    }
                    for room, lamp in ways.items()
                ]
            }
        ],
    )


async def _house(tmp_path: Path, config: dict[str, Any]) -> tuple[Any, Any, Any]:
    hm, clock, ha = await start(tmp_path, {})
    await _film(hm, ha)
    await _expert(hm)
    for part in ("lighting", "covers", "climate"):
        await hm.set_admin_step(part, "autonomous", ADMIN)
    await ha.add_automation(X, "X", config)
    await _review(hm)
    return hm, clock, ha


# -- what keeps the house safe -----------------------------------------------------------------

GUARDS = {
    "smoke or motion": _config([SMOKE, MOTION], [], [LAMP]),
    "smoke, lamp and curtain": _config([SMOKE], [], [LAMP, CURTAIN_OPEN]),
    "motion, lamp and lock": _config([MOTION], [], [LAMP, LOCK]),
    "motion, lamp and alarm": _config([MOTION], [FILM], [LAMP, ARM]),
}


@pytest.mark.parametrize("name", GUARDS)
async def test_what_keeps_the_house_safe_is_never_offered(tmp_path: Path, name: str) -> None:
    """No question, not from proof and not in the row; a yes that comes all the same does
    nothing. It holds its lamp, as before."""
    hm, _clock, ha = await _house(tmp_path, GUARDS[name])
    reading = hm.automations.readings[X]
    assert reading.guard
    assert not await _asked(hm, "X")
    assert (await _row(hm, "light_on_entry", "hall") or {}).get("question") is None
    for answer in (
        await hm.answer_automation(X, True, ADMIN),
        await hm.turn_off_automation(X, ADMIN, along=True),
    ):
        assert not answer["ok"]
    assert ha.states[X].state == "on"
    assert hm.gate is not None and "light.hall" in hm.gate.state.other_system
    assert automation_state(hm, reading, False) == ("danger" if "smoke" in name else "stays")
    await hm.stop()


async def test_it_also_keeps_the_others_for_the_same_lamp(tmp_path: Path) -> None:
    """All of them or none (E3.51): the plain one for the same lamp stays on with it."""
    hm, _clock, ha = await _house(tmp_path, GUARDS["motion, lamp and lock"])
    await ha.add_automation(HALL, "Hall light at motion", HALL_CONFIG)
    await _review(hm)
    assert [ha.states[e].state for e in (X, HALL)] == ["on", "on"]
    assert not await _asked(hm, "Hall light at motion")
    said = (await _row(hm, "light_on_entry", "hall"))["steer"]["text"]
    assert "‘X’ stuurt dezelfde apparaten en kan ik niet overnemen" in said
    await hm.stop()


async def test_one_that_is_off_since_an_older_version_is_said_once(tmp_path: Path) -> None:
    """Someone said yes to it on 0.5.0: nobody's house changes by an update, but they hear it."""
    hm, clock, ha = await start(tmp_path, {})
    await _expert(hm)
    await _autonomous(hm, ON)
    await ha.add_automation(X, "X", GUARDS["smoke or motion"], enabled=False)
    await hm._sync_automations()
    await hm.automations.set_status(X, Status.TURNED_OFF, clock.now(), None)
    await hm._agree(X, True)
    for _ in range(3):
        await _review(hm)
    assert ha.states[X].state == "off"
    told = [x for x in await _texts(hm) if "‘X’" in x]
    assert len(told) == 1 and "gevaar" in told[0] and "weer aan te zetten" in told[0]
    for lang in ("en", "de", "fr"):
        texts = [str(n["text"]) for n in await views.notifications(hm, lang, admin=True)]
        (text,) = [x for x in texts if "‘X’" in x]
        assert "{" not in text and "notify." not in text
    await hm.stop()


# -- every way of writing it -------------------------------------------------------------------

NOT_FILM = {**FILM, "state": "on"}
WRITTEN: dict[str, tuple[dict[str, Any], str]] = {
    "or, in short": (_config([MOTION], [{"or": [FILM]}], [LAMP]), "only_if"),
    "and, in short": (_config([MOTION], [{"and": [FILM]}], [LAMP]), "only_if"),
    "not, in short": (_config([MOTION], [{"not": [NOT_FILM]}], [LAMP]), "only_if"),
    "or, between two steps": (_config([MOTION], [], [{"or": [FILM]}, LAMP]), "only_if"),
    "or, in an if": (_config([MOTION], [], [{"if": [{"or": [FILM]}], "then": [LAMP]}]), "only_if"),
    "a trigger in a trigger": (_config([{"triggers": [MOTION, SEVEN]}], [], [LAMP]), "time"),
    "one beside it": (_config([MOTION, {"triggers": [SEVEN]}], [], [LAMP]), "time"),
    "only once there a while": (
        _config([{**MOTION, "for": {"minutes": 5}}], [], [LAMP]),
        "after",
    ),
    "a wait before the lamp": (_config([MOTION], [], [{"delay": "00:05:00"}, LAMP]), "after"),
    "on fridays, in the trigger": (
        _config(
            [{"trigger": "time", "at": "23:00", "weekday": ["fri"]}],
            [],
            [_act("light.turn_off", "light.garden")],
        ),
        "only_time",
    ),
    "the garden until half past five": (
        _config([{"trigger": "time", "at": "05:30"}], [], [_act("light.turn_off", "light.garden")]),
        "time",
    ),
    "two hours after sunset": (
        _config(
            [{"trigger": "sun", "event": "sunset", "offset": "02:00:00"}],
            [],
            [_act("light.turn_on", "light.garden")],
        ),
        "sun_down",
    ),
    # The second reviewers of 0.5.1 (B-595): each start and each condition on its own.
    "a wall switch in the same list": (
        _config([{**MOTION, "entity_id": ["binary_sensor.hall_motion", SWITCH]}], [], [LAMP]),
        "by",
    ),
    "a door in the same list": (
        _config([{**MOTION, "entity_id": ["binary_sensor.hall_motion", DOOR]}], [], [LAMP]),
        "by",
    ),
    "the kitchen also lights the hall": (
        _config(
            [MOTION, {**MOTION, "entity_id": "binary_sensor.kitchen_motion"}],
            [],
            [_act("light.turn_on", ["light.hall", "light.kitchen"])],
        ),
        "by",
    ),
    "a way for each room, one crossed": (
        _per_room({"hall": "hall", "kitchen": "bathroom"}),
        "by",
    ),
    "colder as soon as one of them leaves": (
        _config(
            [{"trigger": "state", "entity_id": "person.resident_1", "to": "not_home"}],
            [],
            [_act("climate.set_temperature", "climate.living", temperature=16)],
        ),
        "who",
    ),
    "a wait with a helper": (
        _config([{**MOTION, "for": "{{ states('input_number.x') }}"}], [], [LAMP]),
        "after",
    ),
    "not with someone in the bathroom": (
        _config([MOTION], [_state("binary_sensor.bathroom_motion", "off")], [LAMP]),
        "only_if",
    ),
    "only with the bedroom lamp off": (
        _config([MOTION], [_state("light.bedroom", "off")], [LAMP]),
        "only_if",
    ),
    "only with one of them home": (
        _config([MOTION], [_state("person.resident_1", "home")], [LAMP]),
        "only_if",
    ),
    "only with nobody home": (
        _config([MOTION], [_state("zone.home", "0")], [LAMP]),
        "only_if",
    ),
    "only by day": (_config([MOTION], [{"condition": "sun", "after": "sunrise"}], [LAMP]), "only"),
    "only two hours after sunset": (
        _config([MOTION], [{**DARK, "after_offset": "02:00:00"}], [LAMP]),
        "only",
    ),
    "red": (_config([MOTION], [], [{**LAMP, "data": {"rgb_color": [255, 0, 0]}}]), "look"),
    "as bright as a helper says": (
        _config([MOTION], [], [{**LAMP, "data": {"brightness_pct": "{{ 40 }}"}}]),
        "look",
    ),
}


@pytest.mark.parametrize("name", WRITTEN)
async def test_what_is_their_own_is_seen_however_it_is_written(tmp_path: Path, name: str) -> None:
    config, own = WRITTEN[name]
    hm, _clock, ha = await _house(tmp_path, config)
    assert {o.what for o in hm.automations.readings[X].own} == {own}
    assert ha.states[X].state == "on" and len(await _asked(hm, "X")) == 1
    await hm.stop()


NOT_THEIRS = {
    "with someone home, whoever": _config(
        [MOTION],
        [{"or": [_state(f"person.resident_{n}", "home") for n in (1, 2, 3)]}],
        [LAMP],
    ),
    "a way for each room": _per_room({"hall": "hall", "kitchen": "kitchen"}),
    "when it is not light": _config(
        [MOTION], [{"not": [{"condition": "sun", "after": "sunrise", "before": "sunset"}]}], [LAMP]
    ),
    "two sensors in one room": _config(
        [{**MOTION, "entity_id": ["binary_sensor.hall_motion"] * 2}], [], [LAMP]
    ),
    "off after a while": _config([{**GONE, "for": None}], [], [{"delay": {"minutes": 7}}, OUT]),
    "just before sunset": _config(
        [{"trigger": "sun", "event": "sunset", "offset": "-00:20:00"}],
        [],
        [_act("light.turn_on", "light.garden")],
    ),
    "a second of quiet": _config([{**MOTION, "for": "00:00:02"}], [], [LAMP]),
    "a trigger in a trigger": _config([{"triggers": [MOTION]}], [], [LAMP]),
}


@pytest.mark.parametrize("name", NOT_THEIRS)
async def test_what_housemind_does_as_well_still_goes_off_by_itself(
    tmp_path: Path, name: str
) -> None:
    hm, _clock, ha = await _house(tmp_path, NOT_THEIRS[name])
    assert hm.automations.readings[X].own == () and ha.states[X].state == "off"
    if name == "off after a while":  # and how long it waits is learned, not "at once"
        assert hm.learning is not None
        assert hm.learning.value("light_off_leave", "hall", "*", "hold_minutes") == 7
    await hm.stop()


# -- "everything off" holds no lamp (B-594) ------------------------------------------------------

ALL = _act("light.turn_off", "all")
SWEEPS = {
    "at a time": _config([{"trigger": "time", "at": "23:30"}], [], [ALL]),
    "when everyone leaves": _config(
        [{"trigger": "state", "entity_id": "zone.home", "to": "0"}], [], [ALL]
    ),
    "and the door locked": _config([{"trigger": "time", "at": "23:30"}], [], [ALL, LOCK]),
}


async def _walks_in(hm: Any, ha: Any, clock: Any, room: str) -> str:
    await ha.simulate(f"binary_sensor.{room}_motion", "on")
    await hm.settled()
    for _ in range(3):
        await clock.advance(5)
        await hm.tick()
    return str(ha.states[f"light.{room}"].state)


@pytest.mark.parametrize("name", SWEEPS)
async def test_everything_off_keeps_no_room_dark(tmp_path: Path, name: str) -> None:
    """ "Alles uit" at half past eleven, or when they leave, is asked about and stays on until
    then. Meanwhile, and after a no, HouseMind lit no room in the whole house, and the automation
    on motion waited for the same answer."""
    hm, clock, ha = await _house(tmp_path, SWEEPS[name])
    await ha.add_automation(HALL, "Hal", HALL_CONFIG)
    await _review(hm)
    assert ha.states[X].state == "on" and ha.states[HALL].state == "off"
    asked = await _asked(hm, "X")
    assert len(asked) == (0 if "locked" in name else 1)
    assert all("Ik doe ondertussen gewoon mijn werk" in str(n["text"]) for n in asked)
    assert await _walks_in(hm, ha, clock, "bathroom") == "on"
    await hm.leave_automation(X, ADMIN)
    assert ha.states[X].state == "on" and await _walks_in(hm, ha, clock, "kitchen") == "on"
    await hm.stop()


async def test_lamps_out_for_something_else_stay_theirs(tmp_path: Path) -> None:
    """Out because something else in the house happens is how these lamps should be then."""
    washer = {"trigger": "state", "entity_id": "binary_sensor.washer_running", "to": "on"}
    hm, _clock, _ha = await _house(tmp_path, _config([washer], [], [OUT]))
    assert "light.hall" in hm.automations.controlled()
    await hm.stop()


# -- locks up with a script, and out of sight for a while (B-595) --------------------------------


async def test_a_script_that_locks_the_door_is_a_guard(tmp_path: Path) -> None:
    """ "Goede nacht": the garden out, and a script that locks up. The question named only the
    script; after a yes nobody locked the door."""
    hm, _clock, ha = await _house(tmp_path, _config([SEVEN], [], [LAMP]))
    night = _config(
        [{"trigger": "time", "at": "23:00"}],
        [],
        [_act("light.turn_off", "light.garden"), {"action": "script.night"}],
    )
    inner = {"alias": "Slot", "sequence": [LOCK]}
    outer = {"alias": "Nacht", "sequence": [{"action": "script.lock_up"}]}
    for entity_id, config in (("script.lock_up", inner), ("script.night", outer)):
        ha.states[entity_id] = State(entity_id, "off", {"friendly_name": config["alias"]}, EVENING)
        ha.script_configs[entity_id] = config
    await ha.add_automation("automation.night", "Nacht", night)
    await _review(hm)
    assert hm.automations.readings["automation.night"].guard
    assert not await _asked(hm, "Nacht")
    await hm.turn_off_automation("automation.night", ADMIN, along=True)
    assert ha.states["automation.night"].state == "on"
    await hm.stop()


async def test_one_that_was_out_of_sight_goes_back_on(tmp_path: Path) -> None:
    """A mistake in Home Assistant's files, and the automation HouseMind switched off is gone for
    a while. Back again it stayed off for good, also below Autonomous."""
    hm, _clock, ha = await _house(tmp_path, _config([MOTION], [], [LAMP]))
    assert ha.states[X].state == "off"
    reading = hm.automations.readings[X]
    await hm.automations.update([], hm.clock.now())
    await hm.automations.update([reading], hm.clock.now())
    assert hm.automations.status[X] is Status.TURNED_OFF
    await hm.set_admin_step("lighting", "propose", ADMIN)
    await _review(hm)
    assert ha.states[X].state == "on"
    await hm.stop()


# -- answers and words -------------------------------------------------------------------------


async def test_no_and_yes_at_the_same_moment(tmp_path: Path) -> None:
    """Two administrators, two phones: the first answer counts. It went off, and was kept as a
    no: it would never have come back on."""
    hm, _clock, ha = await _house(tmp_path, _config([MOTION], [FILM], [LAMP]))
    no, yes = await asyncio.gather(
        hm.answer_automation(X, False, ADMIN), hm.answer_automation(X, True, "demo-user-2")
    )
    assert no["ok"] and yes == {"ok": False, "reason": "already_answered"}
    assert ha.states[X].state == "on" and hm.automations.status[X] is Status.DECLINED
    await hm.stop()


async def test_all_that_came_back_are_named(tmp_path: Path) -> None:
    config = _config([MOTION], [FILM], [LAMP])
    hm, _clock, ha = await _house(tmp_path, config)
    await ha.add_automation(HALL, "Hall light at motion", HALL_CONFIG)
    await _review(hm)
    assert (await hm.answer_automation(next(iter(hm._proof_offers)), True, ADMIN))["ok"]
    assert [ha.states[e].state for e in (X, HALL)] == ["off", "off"]
    await hm.set_admin_step("light_on_entry@hall", "propose", ADMIN)
    assert [ha.states[e].state for e in (X, HALL)] == ["on", "on"]
    assert any("‘X’" in x and "‘Hall light at motion’" in x for x in await _texts(hm))
    await hm.stop()


async def test_a_helper_that_is_gone_is_not_named_by_its_id(tmp_path: Path) -> None:
    hm, _clock, ha = await _house(tmp_path, _config([MOTION], [FILM], [LAMP]))
    await ha.remove_entity("input_boolean.film")
    hm.model.entities.pop("input_boolean.film", None)
    await _review(hm)
    texts = [str(a["text"]) for a in views.automations(hm, "nl") if a["id"] == X]
    assert texts and "input_boolean" not in texts[0] and "een eigen voorwaarde" in texts[0]
    await hm.stop()


# -- a switch by a door, and one automation for each side ----------------------------------------

INPUT = "binary_sensor.input_hall"


async def _wired(tmp_path: Path, name: str) -> tuple[Any, Any, Any]:
    """A wired switch that comes in as an on/off sensor; one automation for on, one for off."""
    hm, clock, ha = await start(tmp_path, {})
    for model in (ha.model, hm.model):
        model.entities[INPUT] = Entity(INPUT, "r-input", name, area_id="hall", platform="esphome")
    ha.states[INPUT] = State(INPUT, "off", {}, clock.now())
    await _expert(hm)
    for skill in ("light_on_entry", "light_off_leave"):
        await hm.set_admin_step(f"{skill}@hall", "autonomous", ADMIN)
    for side, step in (("on", LAMP), ("off", OUT)):
        trigger = {"trigger": "state", "entity_id": INPUT, "to": side}
        config = {**_config([trigger], [], [step]), "id": side, "alias": f"Hall {side}"}
        await ha.add_automation(f"automation.{side}", f"Hall {side}", config)
    await _review(hm)
    return hm, clock, ha


@pytest.mark.parametrize("name", ["Schakelaar bij de voordeur", "Taster Tür", "Bouton porte"])
async def test_a_switch_by_the_door_is_asked_about(tmp_path: Path, name: str) -> None:
    """ "deur" in its name said that nobody presses it."""
    hm, _clock, ha = await _wired(tmp_path, name)
    assert set(hm.button_doubts()) == {INPUT}
    assert [ha.states[f"automation.{s}"].state for s in ("on", "off")] == ["on", "on"]
    await hm.stop()


async def test_one_automation_for_each_side_is_one_switch(tmp_path: Path) -> None:
    """HouseMind put the lamp on, the switch still stands on off: the first press put a lamp on
    that already burned. It works the lamp both ways, so it switches it over."""
    hm, clock, ha = await _wired(tmp_path, "Input hall")
    assert await hm.answer_knowledge(f"entity:{INPUT}:button", True)
    await _review(hm)
    assert INPUT in hm.switch_ways
    await ha.simulate("binary_sensor.hall_motion", "on")
    await hm.settled()
    await clock.advance(30)
    await hm.tick()
    assert ha.states["light.hall"].state == "on"
    for side, lamp in (("on", "off"), ("off", "on"), ("on", "off")):
        await ha.simulate(INPUT, side)
        await hm.settled()
        await clock.advance(20)
        await hm.tick()
        assert ha.states["light.hall"].state == lamp
    await hm.stop()


async def test_after_yes_a_button_it_does_not_say_that_it_stopped(tmp_path: Path) -> None:
    """Taken over before HouseMind asked about buttons: it goes on again, and HouseMind still
    works the lamps itself."""
    hm, clock, ha = await _wired(tmp_path, "Input hall")
    for side in ("on", "off"):
        entity_id = f"automation.{side}"
        await ha.simulate(entity_id, "off")
        await hm.automations.set_status(entity_id, Status.TURNED_OFF, clock.now(), None)
    assert await hm.answer_knowledge(f"entity:{INPUT}:button", True)
    await _review(hm)
    assert [ha.states[f"automation.{s}"].state for s in ("on", "off")] == ["on", "on"]
    told = [x for x in await _texts(hm) if "‘Hall on’" in x]
    assert told and all("niet meer zelf" not in x for x in told)
    assert any("een knop van jullie start ze" in x for x in told)
    await hm.stop()
