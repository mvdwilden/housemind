"""A switch people work another lamp with is no lamp itself (18-12-2026). The administrator of a
real house, about a wall switch HouseMind showed as a lamp that was on: it works the light, it
gives no light itself. An automation starts when it is flipped and works another lamp, so
HouseMind can tell by itself, in any house: no lamp on the card, in the room's line, in Wat ik
weet or in what it learns. A switch without such an automation, one that only works itself and
two switches that only follow each other stay the lamps they are. Each test fails without the
change, but the one that guards what stays a lamp; what it checks is its docstring."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from housemind.core.model import Entity, Label, Source, State
from housemind.ha.fake import FakeHomeAssistant
from housemind.runtime import HouseMind, Paths
from housemind.server import views
from tests.test_automations import ROOT
from tests.test_hand_automations import LAMP, WALL, WALL_CONFIG, WALL_SWITCH, _start

HALL_WALL = "switch.hall_wall"
KEY = f"entity:{WALL}:role"


def _works(does: list[dict[str, Any]], *switches: str, number: str = "3001") -> dict[str, Any]:
    """An automation that starts when one of these wall switches goes on or off."""
    return {
        "id": number,
        "alias": f"Schakelaar {number}",
        "triggers": [{"trigger": "state", "entity_id": list(switches or (WALL,))}],
        "actions": does,
    }


def _room(hm: HouseMind, area_id: str = "kitchen") -> dict[str, Any]:
    return next(r for r in views.rooms(hm, "nl", 3) if r["id"] == area_id)


async def _said_lamp(hm: HouseMind, entity_id: str = WALL) -> None:
    """Someone once said yes to 'Is het een lamp?' about this switch, for its label Lights."""
    assert await hm.answer_label(f"label_lamp:{entity_id}", True)
    await _again(hm)


async def _wall_on_lamp_off(hm: HouseMind, ha: FakeHomeAssistant, lamp: str = LAMP) -> None:
    """The switch was flipped on; the lamp went out since, by itself or with another switch."""
    await ha.simulate(WALL, "on", by=Source.PHYSICAL)
    await ha.simulate(lamp, "off")
    await hm.settled()
    assert hm.world is not None and hm.world.states[WALL].state == "on"


async def _another_switch(ha: FakeHomeAssistant, entity_id: str, area_id: str) -> None:
    entity = Entity(entity_id, f"reg-{entity_id}", "Schakelaar", area_id=area_id)
    await ha.add_entity(entity, State(entity_id, "off", {}, ha._clock.now()))


async def _again(hm: HouseMind) -> None:
    """The house is read again, as after something changed in Home Assistant."""
    await hm._refresh_model()
    await hm.settled()


async def test_the_switch_shows_no_lamp_in_its_room(tmp_path: Path) -> None:
    """The wall switch is on and the lamp it works is off: nothing burns in the kitchen. Its
    card shows no lamp and no switch, its line says nothing of light and its drawing is dark. In
    its window the switch stands there as the residents' own, with a switch as its icon."""
    hm, _clock, ha = await _start(tmp_path, {WALL_SWITCH: WALL_CONFIG})
    await _said_lamp(hm)
    await _wall_on_lamp_off(hm, ha)
    room = _room(hm)
    assert not [a for a in room["active"] if a["icon"] == "lamp"], room["active"]
    assert "Keuken schakelaar" not in [a["name"] for a in room["active"]]
    assert room["lightsOn"] == 0 and "licht" not in room["summary"], room["summary"]
    switch = next(d for d in room["devices"] if d["id"] == WALL)
    assert switch["icon"] == "switch" and switch["function"] == "jullie eigen schakelaar"
    await ha.simulate(LAMP, "on", {"brightness": 128})
    await hm.settled()
    assert _room(hm)["lightsOn"] == 1 and "licht 50%" in _room(hm)["summary"]
    await hm.stop()


async def test_two_switches_that_toggle_one_lamp(tmp_path: Path) -> None:
    """As on a staircase: a switch upstairs and one downstairs toggle the same lamp, whatever
    they say themselves, with a brightness and an effect along. Neither is a lamp."""
    toggle = {
        "action": "light.toggle",
        "target": {"entity_id": "light.hall"},
        "data": {"brightness_pct": 10, "effect": "Solid"},
    }
    hm, _clock, ha = await _start(tmp_path, {})
    await _another_switch(ha, HALL_WALL, "hall")
    stairs = _works([{"choose": [{"conditions": [], "sequence": [toggle]}]}], WALL, HALL_WALL)
    await ha.add_automation("automation.stairs", "Trap", stairs)
    await _again(hm)
    for switch in (WALL, HALL_WALL):
        await _said_lamp(hm, switch)
    await ha.simulate(HALL_WALL, "on", by=Source.PHYSICAL)
    await ha.simulate("light.hall", "off")
    await hm.settled()
    hall = _room(hm, "hall")
    assert hall["lightsOn"] == 0 and "licht" not in hall["summary"], hall["summary"]
    for area_id, switch in (("kitchen", WALL), ("hall", HALL_WALL)):
        row = next(d for d in _room(hm, area_id)["devices"] if d["id"] == switch)
        assert row["icon"] == "switch", switch
    await hm.stop()


async def test_a_switch_that_starts_a_scene_or_a_script_with_a_lamp(tmp_path: Path) -> None:
    """The switch sets a scene, or starts a script, and that works the lamp: the same."""
    for number, does in (
        ("3002", {"action": "scene.turn_on", "target": {"entity_id": "scene.cooking"}}),
        ("3003", {"action": "script.turn_on", "target": {"entity_id": "script.cooking"}}),
    ):
        hm, clock, ha = await _start(tmp_path / number, {})
        scene = Entity("scene.cooking", "reg-scene", "Koken")
        members = {"entity_id": [LAMP]}
        await ha.add_entity(scene, State(scene.entity_id, "unknown", members, clock.now()))
        lamp_on = {"action": "light.turn_on", "target": {"entity_id": LAMP}}
        await ha.add_script("script.cooking", "Koken", {"sequence": [lamp_on]})
        await ha.add_automation("automation.cook", "Koken", _works([does], number=number))
        await _again(hm)
        await _said_lamp(hm)
        await _wall_on_lamp_off(hm, ha)
        assert _room(hm)["lightsOn"] == 0, number
        await hm.stop()


async def test_it_is_a_lamp_again_when_its_automation_goes_off(tmp_path: Path) -> None:
    """With the automation off the switch works no other lamp any more: what was said of it
    holds again at once. On again, it is the residents' switch again."""
    hm, _clock, ha = await _start(tmp_path, {WALL_SWITCH: WALL_CONFIG})
    await _said_lamp(hm)
    await _wall_on_lamp_off(hm, ha)
    assert _room(hm)["lightsOn"] == 0
    await ha.simulate(WALL_SWITCH, "off", by=Source.PERSON)
    await hm.settled()
    assert _room(hm)["lightsOn"] == 1 and "licht aan" in _room(hm)["summary"]
    await ha.simulate(WALL_SWITCH, "on", by=Source.PERSON)
    await hm.settled()
    assert _room(hm)["lightsOn"] == 0
    await hm.stop()


async def test_a_real_lamp_on_a_switch_stays_a_lamp(tmp_path: Path) -> None:
    """A switch that is a lamp stays one: without an automation, with one that only switches
    that same switch, with one that plays music along, and where two switches only follow each
    other – there is no other lamp at the end of it."""
    music = {"action": "media_player.media_play", "target": {"entity_id": "media_player.living"}}
    itself = {"action": "switch.turn_on", "target": {"entity_id": WALL}}
    to_hall = {"action": "switch.toggle", "target": {"entity_id": HALL_WALL}}
    to_wall = {"action": "switch.toggle", "target": {"entity_id": WALL}}
    cases: dict[str, list[dict[str, Any]]] = {
        "none": [],
        "itself": [_works([itself], number="3004")],
        "music": [_works([music], number="3005")],
        "pair": [
            _works([to_hall], number="3006"),
            _works([to_wall], HALL_WALL, number="3007"),
        ],
    }
    for name, configs in cases.items():
        hm, _clock, ha = await _start(tmp_path / name, {})
        await _another_switch(ha, HALL_WALL, "hall")
        await _again(hm)
        for switch in (WALL, HALL_WALL):
            await _said_lamp(hm, switch)
        for config in configs:
            await ha.add_automation(f"automation.a{config['id']}", str(config["alias"]), config)
        await _again(hm)
        row = next(d for d in _room(hm)["devices"] if d["id"] == WALL)
        assert row["icon"] == "lamp", name
        await hm.stop()


async def test_no_question_whether_it_is_a_lamp(tmp_path: Path) -> None:
    """A wall switch with the label Lights is asked about ('Is het een lamp?') only as long as
    nothing shows it works another lamp. Nor does an AI or its behaviour get to say so."""
    for name, config, asked in (("plain", {}, True), ("wall", {WALL_SWITCH: WALL_CONFIG}, False)):
        hm, _clock, ha = await _start(tmp_path / name, {})
        ha.model.labels["lights"] = Label("lights", "Lights", "mdi:lightbulb")
        ha.model.entities[WALL] = replace(ha.model.entities[WALL], labels=("lights",))
        for entity_id, one in config.items():
            await ha.add_automation(entity_id, str(one["alias"]), one)
        await hm._refresh_model()
        await hm.settled()
        assert (WALL in [e for e, _ in hm._lamp_candidates({})]) is asked, name
        ha.model.entities[WALL] = replace(ha.model.entities[WALL], labels=())
        await hm._refresh_model()
        await hm.settled()
        assert (WALL in [e.entity_id for e in await hm._purposeless()]) is asked, name
        await hm.stop()


async def test_wat_ik_weet_says_so_and_an_administrator_can_say_otherwise(tmp_path: Path) -> None:
    """Wat ik weet no longer calls it a lamp but the residents' own switch, and says why. Is
    there a lamp on the switch as well, an administrator chooses 'een lamp' at Iets anders…:
    then it shows as a lamp again, also after a restart; HouseMind still never flips it."""
    hm, clock, ha = await _start(tmp_path, {WALL_SWITCH: WALL_CONFIG})
    await _said_lamp(hm)
    await _wall_on_lamp_off(hm, ha)

    def row(of: HouseMind) -> dict[str, Any]:
        return next(r for r in views.house_knowledge(of, "nl")["rows"] if r["id"] == KEY)

    assert row(hm)["what"] == "jullie eigen schakelaar"
    assert "een andere lamp" in row(hm)["note"]
    assert row(hm)["role"] != "light"  # so that the list offers 'een lamp'
    assert await hm.answer_knowledge(KEY, True, "light")
    assert row(hm)["what"] == "een lamp"
    assert _room(hm)["lightsOn"] == 1
    assert hm.gate is not None and WALL in hm.gate.state.hand_switches
    await hm.stop()
    later = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set())
    await later.start(autorun=False)
    assert row(later)["what"] == "een lamp" and _room(later)["lightsOn"] == 1
    await later.stop()


async def test_a_press_teaches_nothing_about_the_lamps_of_the_room(tmp_path: Path) -> None:
    """A press counts as someone who switched the lamp it works; the switch itself is not one
    of the lamps people use there – also not when HouseMind noted it as one before."""
    hm, _clock, ha = await _start(tmp_path, {WALL_SWITCH: WALL_CONFIG})
    assert hm.learning is not None
    await _said_lamp(hm)
    hm.learning.lights_used["kitchen"] = {WALL}  # as noted before
    assert hm.learning.usual_lights("kitchen") is None
    await ha.simulate(WALL, "off", by=Source.PHYSICAL)
    await ha.simulate(WALL, "on", by=Source.PHYSICAL)
    await hm.settled()
    assert hm.learning.usual_lights("kitchen") == {LAMP}
    await hm.stop()


async def test_devices_says_whose_switch_it_is(tmp_path: Path) -> None:
    """In Apparaten the switch has a switch as its icon, is left to the residents, and
    'Waarom niet?' says why – before, 'Ik heb hier nog niets mee gedaan'."""
    hm, _clock, ha = await _start(tmp_path, {WALL_SWITCH: WALL_CONFIG})
    await _said_lamp(hm)
    await _wall_on_lamp_off(hm, ha)
    row = next(d for d in views.devices(hm, "nl") if d["id"] == WALL)
    assert (row["icon"], row["step"], row["part"]) == ("switch", "left_alone", "lighting")
    assert "pct" not in row
    said = await hm.why_device(WALL, "nl")
    assert said == (
        "Met deze schakelaar bedienen jullie zelf de lamp. Die laat ik voor jullie."
        " Bedient Keuken lamp: aan is aan, uit is uit."  # what a press does (E5.34)
    )
    await hm.stop()


async def test_the_lamps_off_is_not_the_switch(tmp_path: Path) -> None:
    """'Doe de lampen in de keuken uit' to Vesta puts out the lamp. She leaves the switch as it
    is: flipped along with it, it would work the lamp again."""
    hm, _clock, ha = await _start(tmp_path, {WALL_SWITCH: WALL_CONFIG})
    await _said_lamp(hm)
    await ha.simulate(WALL, "on", by=Source.PHYSICAL)
    await hm.settled()
    assert ha.states[LAMP].state == "on"
    await hm.talk("Doe de lampen in de keuken uit.", "nl", 3, "demo-user-1")
    await hm.settled()
    assert ha.states[LAMP].state == "off"
    assert ("switch.turn_off", WALL, {}) not in ha.calls
    assert ha.states[WALL].state == "on"
    await hm.stop()
