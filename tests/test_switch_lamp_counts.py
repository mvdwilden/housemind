"""A switch that is a lamp counts as a lamp (E5.30, design 142; the administrator, 10-12-2026:
"Waarom heeft HouseMind dat niet opgepakt, dat die dat geleerd heeft? [...] Maak het zo dat het
voor elke Home Assistant-installatie geldt").

In a real house a switch behind the wall switch of a bathroom powers a lamp. HouseMind knew it was
a lamp and put it out when the room was empty, but never put it on when someone came in: the lamps
people use in a room were only real lamps, never a switch, and an automation HouseMind took over
no longer said which lamps it put on. Now a switch or plug that powers a lamp joins the lamps of
the room once people switch it on, and the lamps a taken-over automation put on for people coming
in count too. A switch for something else stays as it was. The first two tests fail without the
change, the last keeps it to lamps; what each checks is its docstring."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from housemind.brain.automations import Status
from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, Source, State
from housemind.demo.houses import load_demo_house
from housemind.ha.fake import FakeHomeAssistant
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind, Paths
from tests.helpers import wait_seconds as _wait
from tests.test_automations import EVENING, ROOT

MOTION = "binary_sensor.bathroom_motion"
CEILING = "light.bathroom"
MIRROR = "switch.bathroom_mirror"  # a switch behind the wall switch: it powers a lamp
HEATER = "switch.bathroom_heater"  # a switch for something else
BATH = "automation.bathroom_light"
BATH_CONFIG: dict[str, Any] = {  # as in the real house: both on when someone comes, both off
    "id": "5001",
    "alias": "Badkamer - licht bij beweging",
    "triggers": [
        {"trigger": "state", "entity_id": MOTION, "to": "on", "id": "on"},
        {"trigger": "state", "entity_id": MOTION, "to": "off", "id": "off"},
    ],
    "actions": [
        {
            "choose": [
                {
                    "conditions": [{"condition": "trigger", "id": ["on"]}],
                    "sequence": [
                        {"action": "switch.turn_on", "target": {"entity_id": MIRROR}},
                        {"action": "light.turn_on", "target": {"entity_id": CEILING}},
                    ],
                },
                {
                    "conditions": [{"condition": "trigger", "id": ["off"]}],
                    "sequence": [
                        {"action": "light.turn_off", "target": {"entity_id": CEILING}},
                        {"action": "switch.turn_off", "target": {"entity_id": MIRROR}},
                    ],
                },
            ]
        }
    ],
}


async def _bathroom(
    tmp_path: Path, automations: dict[str, dict[str, Any]] | None = None
) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    """The family house in the dark, with a switch that powers a lamp in the bathroom, and one
    for something else, both off; HouseMind on Autonomous for the light in the bathroom."""
    clock = SimulatedClock(EVENING)
    house = load_demo_house("family_home", clock, "nl")
    ha = house.ha
    for entity_id, name in ((MIRROR, "Badkamer spiegel"), (HEATER, "Badkamer kachel")):
        await ha.add_entity(
            Entity(entity_id, f"reg-{entity_id}", name, area_id="bathroom"),
            State(entity_id, "off", {"friendly_name": name}, clock.now()),
        )
    for entity_id, config in (automations or {}).items():
        await ha.add_automation(entity_id, str(config["alias"]), config)
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set(house.pet_areas))
    await hm.start(autorun=False)
    await hm.set_house_setting("consent_learning", True)
    if hm._history_task is not None:
        await hm._history_task
    assert hm.gate is not None and hm.skills is not None and hm.learning is not None
    hm.activated, hm.gate.state.inactive = True, False  # past the introduction (E13.4)
    hm.gate.state.roles[MIRROR] = "light"  # it powers a lamp: a label, a Klopt …
    hm.skills.forget()
    await hm._sync_automations()  # read again, with the switch a lamp
    for skill in ("light_on_entry", "night_light", "light_off_leave"):
        hm.learning.steps[(skill, "bathroom")] = Step.AUTONOMOUS
    return hm, clock, ha


async def _visit(hm: HouseMind, clock: SimulatedClock, ha: FakeHomeAssistant) -> None:
    """Someone comes into the dark bathroom, after it was empty for ten minutes."""
    await ha.simulate(MOTION, "off")
    await _wait(hm, clock, 10 * 60)
    await ha.simulate(MOTION, "on")
    await _wait(hm, clock, 20)


async def _all_off(hm: HouseMind, clock: SimulatedClock, ha: FakeHomeAssistant) -> None:
    """Everything out by hand, and the room empty."""
    for entity_id in (CEILING, MIRROR):
        if ha.states[entity_id].state == "on":
            await ha.simulate(entity_id, "off", by=Source.PHYSICAL)
    await ha.simulate(MOTION, "off")
    await _wait(hm, clock, 60)


async def test_a_switch_that_is_a_lamp_goes_on_once_people_used_it(tmp_path: Path) -> None:
    """People use the ceiling lamp of the bathroom: coming in, HouseMind puts that one on and
    leaves the switch that powers the mirror lamp off. Then someone presses the wall switch of
    the mirror lamp themselves: from then on it is one of the lamps people use there, and the
    next time someone comes in in the dark, HouseMind puts both on."""
    hm, clock, ha = await _bathroom(tmp_path)
    assert hm.learning is not None
    await ha.simulate(CEILING, "on", by=Source.PERSON)  # the lamp people use here, at the door
    await ha.simulate(MOTION, "on")
    await _all_off(hm, clock, ha)
    await _visit(hm, clock, ha)
    assert ha.states[CEILING].state == "on"
    assert ha.states[MIRROR].state == "off"  # not yet one of the lamps people use
    await ha.simulate(MIRROR, "on", by=Source.PHYSICAL)  # the wall switch, by hand
    assert hm.learning.usual_lights("bathroom") == {CEILING, MIRROR}
    await _all_off(hm, clock, ha)
    await _visit(hm, clock, ha)
    assert ha.states[CEILING].state == "on"
    assert ha.states[MIRROR].state == "on"
    await hm.stop()


async def test_the_lamps_a_taken_over_automation_put_on_count_too(tmp_path: Path) -> None:
    """An automation put the ceiling lamp and the mirror switch on when someone came into the
    bathroom, and both off when they left. HouseMind takes it over; it no longer runs, so
    nobody switches the mirror lamp any more. Still HouseMind knows it put both on: with
    people using the ceiling lamp, someone coming in in the dark gets both again, as before."""
    hm, clock, ha = await _bathroom(tmp_path, {BATH: BATH_CONFIG})
    assert hm.learning is not None
    reading = hm.automations.readings[BATH]
    assert ("light_on_entry", "bathroom") in reading.learned
    assert (await hm.turn_off_automation(BATH, "demo-user-1"))["ok"]
    assert hm.automations.status[BATH] is Status.TURNED_OFF
    await ha.simulate(CEILING, "on", by=Source.PERSON)  # people use the ceiling lamp here
    await ha.simulate(MOTION, "on")
    await _all_off(hm, clock, ha)
    assert ha.states[BATH].state == "off"  # the automation does nothing any more
    await _visit(hm, clock, ha)
    assert ha.states[CEILING].state == "on"
    assert ha.states[MIRROR].state == "on"
    await hm.stop()


async def test_a_switch_for_something_else_stays_as_it_was(tmp_path: Path) -> None:
    """A switch HouseMind does not know as a lamp – here for a heater – is no lamp of the
    room, also not when someone switches it on by hand: coming in, it stays off."""
    hm, clock, ha = await _bathroom(tmp_path)
    assert hm.learning is not None
    await ha.simulate(CEILING, "on", by=Source.PERSON)
    await ha.simulate(MOTION, "on")
    await ha.simulate(HEATER, "on", by=Source.PHYSICAL)
    assert hm.learning.usual_lights("bathroom") == {CEILING}
    await ha.simulate(HEATER, "off", by=Source.PHYSICAL)
    await _all_off(hm, clock, ha)
    await _visit(hm, clock, ha)
    assert ha.states[CEILING].state == "on"
    assert ha.states[HEATER].state == "off"
    await hm.stop()
