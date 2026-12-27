"""A switch only called "Alarm", or named after the place where people cook, may be the alarm
system or a hob (E9.3, E9.5; final audit, R3-P2-09). Until an administrator says what it is,
nobody and nothing switches the first off or the second on. Each test fails without the change."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from housemind.core.clock import SimulatedClock
from housemind.runtime import HouseMind
from housemind.safety.gate import ActionRequest, Layer
from tests.own_house import at, begin, make

ROOMS = {"kitchen": "Keuken", "hall": "Hal"}
EVERY = (Layer.PERSON, Layer.PLANNER, Layer.REFLEX, Layer.LEARNING, Layer.HOUSE_RULE)


async def _house(tmp_path: Path, *things: tuple[Any, ...]) -> tuple[HouseMind, Any]:
    clock = SimulatedClock(at(10, 12))
    ha = make(clock, ROOMS, things)
    return await begin(ha, clock, tmp_path), ha


def _switch(name: str, state: str = "off", room: str = "kitchen") -> tuple[Any, ...]:
    return ("switch.x", room, name, state, None, None)


def _why(hm: HouseMind, action: str, layer: Layer = Layer.PERSON, entity: str = "switch.x") -> str:
    assert hm.gate is not None
    request = ActionRequest(layer, entity, action, {}, "x", created_at=hm.clock.now())
    return hm.gate.evaluate(request).reason or ""


async def _asks(hm: HouseMind, text: str) -> str:
    answer = await hm.talk(text, "nl", 3, "demo-user-1", "")
    await hm.settled()
    return str(answer.get("text"))


@pytest.mark.parametrize("name", ["Alarm", "Alarme", "Alarm huis", "Larm", "Allarme"])
async def test_a_switch_called_alarm_never_goes_off(tmp_path: Path, name: str) -> None:
    """By nobody, until it is sure; on may."""
    hm, _ = await _house(tmp_path, _switch(name, "on", "hall"))
    for layer in EVERY:
        assert _why(hm, "switch.turn_off", layer) in ("maybe_the_alarm", "action_not_allowed")
        assert _why(hm, "switch.toggle", layer) in ("maybe_the_alarm", "action_not_allowed")
    assert _why(hm, "switch.turn_off") == "maybe_the_alarm"
    assert _why(hm, "switch.turn_on") == ""
    await hm.stop()


@pytest.mark.parametrize("name", ["Kookeiland", "Kookhoek", "Cooking island", "Kochinsel"])
async def test_a_switch_where_people_cook_never_goes_on(tmp_path: Path, name: str) -> None:
    """By nobody, until it is sure; off may."""
    hm, _ = await _house(tmp_path, _switch(name))
    assert _why(hm, "switch.turn_on") == "maybe_a_cooker"
    assert _why(hm, "switch.toggle") == "maybe_a_cooker"
    assert _why(hm, "switch.turn_off") == ""
    await hm.stop()


@pytest.mark.parametrize(
    "name",
    ["Kookgroep", "Keramische plaat", "Inductieplaat", "Hotplate", "Herdplatte", "Gazinière"],
)
async def test_other_words_for_a_hob_are_a_hob(tmp_path: Path, name: str) -> None:
    """These are never anything else: a fixed limit at once, without a question."""
    hm, _ = await _house(tmp_path, _switch(name))
    assert _why(hm, "switch.turn_on") == "hard_limit:cooking_on"
    assert not hm.guard_doubts()
    await hm.stop()


@pytest.mark.parametrize(
    "name",
    [
        "Lamp kookeiland",
        "Kookeiland verlichting",
        "Alarmlicht",
        "Wekker alarm",
        "Rook alarm",
        "Alarmgeluid",
        "Stekker",
    ],
)
async def test_what_says_what_it_is_is_left_alone(tmp_path: Path, name: str) -> None:
    """A lamp above the hob, a wake-up alarm, the sound of a smoke alarm: as before."""
    hm, _ = await _house(tmp_path, _switch(name))
    assert not hm.guard_doubts()
    assert _why(hm, "switch.turn_on") == "" and _why(hm, "switch.turn_off") == ""
    await hm.stop()


async def test_a_lamp_in_home_assistant_stays_a_lamp(tmp_path: Path) -> None:
    """ "Kookeiland" that Home Assistant calls a lamp is the lamp there."""
    hm, _ = await _house(
        tmp_path,
        ("light.x", "kitchen", "Kookeiland", "off", None, {"supported_color_modes": ["onoff"]}),
    )
    assert _why(hm, "light.turn_on", entity="light.x") == ""
    await hm.stop()


def _on_device(ha: Any, entity: str, device: str) -> None:
    old = ha.model.entities[entity].device_id
    ha.model.devices[old] = replace(ha.model.devices[old], name=device)


@pytest.mark.parametrize(
    "device,action,reason",
    [
        ("Alarm", "switch.turn_off", "maybe_the_alarm"),
        ("Alarmsysteem", "switch.turn_off", "hard_limit:alarm_disarm"),
        ("Kookeiland", "switch.turn_on", "maybe_a_cooker"),
        ("Hoofdkraan", "switch.turn_on", "hard_limit:valve_open"),
    ],
)
async def test_the_name_of_the_device_counts_too(
    tmp_path: Path, device: str, action: str, reason: str
) -> None:
    """Home Assistant calls the switch of the device "Alarm" no more than "Switch"."""
    clock = SimulatedClock(at(10, 12))
    ha = make(clock, ROOMS, [_switch("Switch", "on")])
    _on_device(ha, "switch.x", device)
    hm = await begin(ha, clock, tmp_path)
    assert _why(hm, action) == reason
    await hm.stop()


@pytest.mark.parametrize("name", ["Sonoff alarm", "Alarm control", "Toni's alarm", "Alarmschalter"])
async def test_part_of_another_word_takes_nothing_away(tmp_path: Path, name: str) -> None:
    """ "Son" is a sound in French, and no part of "Sonoff"."""
    hm, _ = await _house(tmp_path, _switch(name, "on"))
    assert _why(hm, "switch.turn_off") == "maybe_the_alarm" and hm.guard_doubts()
    await hm.stop()


async def test_shown_as_a_lamp_it_is_still_the_alarm(tmp_path: Path) -> None:
    """ "Show as" in Home Assistant is no way around it: not off, not lit with the lamps, and the
    question is about the one people see."""
    clock = SimulatedClock(at(10, 12))
    onoff = {"supported_color_modes": ["onoff"]}
    things = [("light.x", "hall", "Alarm", "on", None, onoff), _switch("Alarm", "on", "hall")]
    ha = make(clock, ROOMS, things)
    ha.model.entities["light.x"] = replace(ha.model.entities["light.x"], platform="switch_as_x")
    ha.model.entities["switch.x"] = replace(ha.model.entities["switch.x"], hidden=True)
    hm = await begin(ha, clock, tmp_path)
    assert _why(hm, "light.turn_off", entity="light.x") == "maybe_the_alarm"
    assert _why(hm, "switch.turn_off") == "maybe_the_alarm"
    assert list(hm.guard_doubts()) == ["light.x"]
    assert hm.gate is not None and "light.x" in hm.gate.state.guarded.every
    await hm.stop()


async def test_an_alarm_panel_with_a_smoke_zone(tmp_path: Path) -> None:
    """A smoke sensor on the same device does not make it a smoke detector's own sound."""
    clock = SimulatedClock(at(10, 12))
    zone = ("binary_sensor.zone", "hall", "Zone 3", "off", "smoke", None)
    ha = make(clock, ROOMS, [_switch("Alarm", "on", "hall"), zone])
    ha.model.entities["binary_sensor.zone"] = replace(
        ha.model.entities["binary_sensor.zone"],
        device_id=ha.model.entities["switch.x"].device_id,
    )
    hm = await begin(ha, clock, tmp_path)
    assert _why(hm, "switch.turn_off") == "maybe_the_alarm"
    await hm.stop()


@pytest.mark.parametrize(
    "name", ["Cooker fan", "Cooker hood", "Hotte gazinière", "Dunstabzug Kochstelle"]
)
async def test_the_hood_above_the_hob_goes_on(tmp_path: Path, name: str) -> None:
    """An extractor is no hob."""
    hm, _ = await _house(tmp_path, _switch(name))
    assert _why(hm, "switch.turn_on") == "" and not hm.guard_doubts()
    await hm.stop()


async def test_another_answer_counts_at_once(tmp_path: Path) -> None:
    """First called a cooking appliance, then a lamp: it goes on, without waiting for anything.
    And a no to what was suggested leaves the question about the name."""
    hm, _ = await _house(tmp_path, _switch("Kookeiland"))
    role = "entity:switch.x:role"
    assert await hm.answer_knowledge(role, True, "cooking_off")
    assert _why(hm, "switch.turn_on") == "hard_limit:cooking_on"
    assert await hm.answer_knowledge(role, True, "light")
    assert _why(hm, "switch.turn_on") == ""
    await hm.stop()


async def test_a_no_to_a_guess_leaves_the_question(tmp_path: Path) -> None:
    hm, _ = await _house(tmp_path, _switch("Kookeiland"))
    guess = {"role": "light", "why": None}
    await hm.knowledge.suggest("entity", "switch.x", "role", guess, 0.9, hm.clock.now(), None)
    hm._apply_knowledge()
    assert not hm.guard_doubts()  # one question at a time about it
    assert await hm.answer_knowledge("entity:switch.x:role", False)
    assert hm.guard_doubts() == {"switch.x": "cooking"}
    await hm.stop()


async def test_vesta_says_why_and_the_answer_decides(tmp_path: Path) -> None:
    """She leaves it, and says so. After "yes" it is the alarm for good; after "no" she does it."""
    hm, ha = await _house(tmp_path, _switch("Alarm", "on", "hall"))
    said = await _asks(hm, "Zet het alarm uit")
    assert ha.states["switch.x"].state == "on"
    assert "alarm" in said.lower() and "{" not in said and "maybe" not in said
    key = "entity:switch.x:works"
    found = hm.knowledge.get("entity", "switch.x", "works")
    assert found is not None and found.value["what"] == "alarm"
    for lang in ("nl", "en", "de", "fr"):
        text_key, params = hm._question(found)
        words = hm.languages.text(lang, text_key, **params)
        assert "Alarm" in words and "{" not in words and "knowledge." not in words
    assert await hm.answer_knowledge(key, True)
    assert _why(hm, "switch.turn_off") == "hard_limit:alarm_disarm"
    assert await hm.answer_knowledge(key, False)
    assert _why(hm, "switch.turn_off") == ""
    await hm.stop()


async def test_a_hob_someone_pointed_out_never_goes_on(tmp_path: Path) -> None:
    """ "De stroomschakelaar van een kookapparaat", chosen in Wat ik weet, is the same limit: until
    now a person could still switch it on through Vesta (E9.5)."""
    hm, _ = await _house(tmp_path, _switch("Stekker 4"))
    assert _why(hm, "switch.turn_on") == ""
    assert await hm.answer_knowledge("entity:switch.x:role", True, "cooking_off")
    assert _why(hm, "switch.turn_on") == "hard_limit:cooking_on"
    assert _why(hm, "switch.turn_off") == ""
    await hm.stop()


async def test_a_lamp_someone_pointed_out_works_at_once(tmp_path: Path) -> None:
    """ "Een lamp", chosen in Wat ik weet, answers the question too."""
    hm, _ = await _house(tmp_path, _switch("Kookeiland"))
    assert list(hm.guard_doubts()) == ["switch.x"]
    assert await hm.answer_knowledge("entity:switch.x:role", True, "light")
    assert _why(hm, "switch.turn_on") == "" and not hm.guard_doubts()
    await hm.stop()
