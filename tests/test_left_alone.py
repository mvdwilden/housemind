"""Met rust laten does what it says (B-518). In a real house an administrator ticked three
groups in Apparaten. One gathered lamps all over the house, so whole rooms stood still –
nobody saw why, and at smoke they would have stayed dark too. Brein kept saying 'Autonoom' for
rooms where HouseMind did nothing any more, and the automations it had taken over stayed off:
nobody worked those lamps. A window contact left alone took the rule for the heating along,
and 30 days later what it had learned.

A group over several rooms is left alone itself, and nothing in it. A rule whose devices are
left alone says so. What HouseMind took over goes back on, and off again when the tick goes. A
contact left alone is still there. Each test fails without the change; what it checks is its
docstring."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from housemind.brain.automations import Status
from housemind.brain.readiness import readiness
from housemind.core.clock import SimulatedClock
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind
from housemind.server import views
from tests.test_automation_in_row import BOTH, BOTH_CONFIG, _expert, _row, _seen
from tests.test_automations import HALL, HALL_CONFIG, start
from tests.test_groups import _group, _house, _lamp, _z2m

TABLE = ["light.table_1", "light.table_2"]
SPOTS = ["light.spot_1", "light.spot_2"]
EVERYWHERE = "light.all_over"


def _all_over(ha: Any, clock: SimulatedClock) -> None:
    """The real house: a group per room in the radio network, and one over both rooms."""
    for lamp in TABLE:
        _lamp(ha, clock, lamp, "kitchen")
    _z2m(ha, clock, "light.table", 9, TABLE)
    for lamp in SPOTS:
        _lamp(ha, clock, lamp, "hall")
    _z2m(ha, clock, "light.spots", 7, SPOTS)
    _group(ha, clock, EVERYWHERE, [*TABLE, *SPOTS])


def _lamps(hm: HouseMind, area: str) -> set[str]:
    assert hm.skills is not None
    return {e.entity_id for e in hm.skills._entities(area, "light")}


async def _part(hm: HouseMind, domain: str) -> dict[str, Any]:
    return next(p for p in await readiness(hm, "nl", 4, True) if p["domain"] == domain)


# -- a group over several rooms -----------------------------------------------------------


async def test_a_group_over_several_rooms_left_alone_holds_no_room(tmp_path: Path) -> None:
    """Ticked, it is left alone itself: both rooms keep working through their own group, their
    lamps do not stand at Met rust gelaten, and Apparaten says what the tick does."""
    hm, ha, _clock = await _house(tmp_path, _all_over)
    assert hm.learning is not None
    await hm.set_house_setting("excluded", [EVERYWHERE])
    assert "light.table" in _lamps(hm, "kitchen") and "light.spots" in _lamps(hm, "hall")
    hm.learning.steps[("light_on_entry", "kitchen")] = Step.AUTONOMOUS
    await ha.simulate("binary_sensor.kitchen_motion", "on")
    touched = {d.request.entity_id for d in hm.status.thoughts}
    assert "light.table" in touched and EVERYWHERE not in touched
    rows = {row["id"]: row for row in views.devices(hm, "nl")}
    assert rows["light.table"]["step"] != "left_alone"
    assert rows["light.table_1"]["step"] != "left_alone"
    assert rows[EVERYWHERE]["step"] == "left_alone"  # the group itself, to untick
    why = rows[EVERYWHERE]["group"]["why"]
    assert "alleen deze groep zelf" in why, why
    await hm.stop()


async def test_at_smoke_those_rooms_are_lit_too(tmp_path: Path) -> None:
    """The way out is lit in both rooms, whatever the group over both says."""
    hm, ha, _clock = await _house(tmp_path, _all_over)
    await hm.set_house_setting("excluded", [EVERYWHERE])
    smoke = next(e.entity_id for e in hm.model.entities.values() if e.device_class == "smoke")
    await ha.simulate(smoke, "on")
    lit = {entity for action, entity, _data in ha.calls if action == "light.turn_on"}
    assert {"light.table", "light.spots"} <= lit
    await hm.stop()


async def test_a_group_in_one_room_left_alone_still_holds_all_in_it(tmp_path: Path) -> None:
    """The administrator's choice of 04-11-2026 stays: here the tick is about its lamps."""
    hm, _ha, _clock = await _house(tmp_path, _all_over)
    await hm.set_house_setting("excluded", ["light.table", EVERYWHERE])
    assert not _lamps(hm, "kitchen") & {"light.table", *TABLE}
    assert "light.spots" in _lamps(hm, "hall")  # the other room works on
    rows = {row["id"]: row for row in views.devices(hm, "nl")}
    assert rows["light.table_1"]["step"] == "left_alone"
    assert rows["light.table"]["group"]["why"] == "met rust gelaten"
    await hm.stop()


# -- Brein says so ------------------------------------------------------------------------


async def test_brein_says_left_alone_instead_of_autonomous(tmp_path: Path) -> None:
    """Every lamp of the kitchen left alone: the row says so, with no bar towards a next step
    and no sentence about what HouseMind does there. Unticked: the step it had."""
    hm, _ha, _clock = await _house(tmp_path, lambda *_: None)
    await hm.db.execute("UPDATE people SET level = 4")
    await hm._refresh_people()
    await hm.set_admin_step("light_on_entry@kitchen", "autonomous", "demo-user-1")
    before = await _row(hm, "light_on_entry", "kitchen")
    assert before["step"] == "autonomous" and before["when"]
    lamps = sorted(_lamps(hm, "kitchen"))
    await hm.set_house_setting("excluded", lamps)
    row = await _row(hm, "light_on_entry", "kitchen")
    assert (row["step"], row["stepName"]) == ("left_alone", "Met rust gelaten")
    assert "met rust" in row["text"] and "Autonoom" in row["text"]  # the step is kept
    assert not row["counters"] and not row["ready"] and "when" not in row
    part = await _part(hm, "lighting")
    assert sum(part["counts"].values()) < len(part["skills"])  # counted with no step
    await hm.set_house_setting("excluded", lamps[1:])  # one lamp back: HouseMind works with it
    assert (await _row(hm, "light_on_entry", "kitchen"))["step"] == "autonomous"
    await hm.set_house_setting("excluded", [])
    after = await _row(hm, "light_on_entry", "kitchen")
    assert (after["step"], after["text"]) == (before["step"], before["text"])
    await hm.stop()


async def test_a_part_that_is_left_alone_altogether_says_so(tmp_path: Path) -> None:
    """Every curtain left alone: the part does not say HouseMind does it everywhere, nor what
    comes next."""
    hm, _ha, _clock = await _house(tmp_path, lambda *_: None)
    covers = [e for e in hm.model.entities if e.startswith("cover.")]
    assert hm.learning is not None and (await _part(hm, "covers"))["skills"]
    await hm.set_house_setting("excluded", covers)
    part = await _part(hm, "covers")
    assert {r["step"] for r in part["skills"]} == {"left_alone"}
    assert part["text"].startswith("Wat hier bij hoort, laat ik op jouw verzoek met rust")
    await hm.stop()


# -- the automations ----------------------------------------------------------------------


async def test_a_taken_over_automation_goes_back_on_when_its_lamp_is_left_alone(
    tmp_path: Path,
) -> None:
    """HouseMind does the hall, so the automation is off. The lamp left alone: the automation
    is on again at once, so somebody works it, and the row does not say HouseMind does. The
    tick gone: HouseMind does it again, as the administrator said before."""
    hm, clock, ha = await start(tmp_path, {HALL: HALL_CONFIG})
    await _expert(hm)
    await _seen(hm)
    await hm.set_admin_step("light_on_entry@hall", "autonomous", "demo-user-1")
    assert ha.states[HALL].state == "off"
    await hm.set_house_setting("excluded", ["light.hall"])
    assert ha.states[HALL].state == "on" and hm.automations.status[HALL] is Status.SEEN
    row = await _row(hm, "light_on_entry", "hall")
    assert row["step"] == "left_alone" and "steer" not in row and "question" not in row
    listed = next(a for a in (await _part(hm, "lighting"))["automations"] if a["id"] == HALL)
    assert listed["state"] == "left_alone" and not listed["canTurnOff"]
    await clock.advance(16 * 60)  # and it stays on
    hm._last_review = None
    await hm.tick()
    assert ha.states[HALL].state == "on" and f"automation:{HALL}" not in hm._raised
    await hm.set_house_setting("excluded", [])
    assert ha.states[HALL].state == "off" and hm.automations.status[HALL] is Status.TURNED_OFF
    assert (await _row(hm, "light_on_entry", "hall"))["step"] == "autonomous"
    await hm.stop()


async def test_also_when_only_one_of_its_lamps_is_left_alone(tmp_path: Path) -> None:
    """It works the hall and the kitchen; only the kitchen's lamp is left alone. Off, that lamp
    would be nobody's: the automation goes back on. A lamp it does not work changes nothing."""
    hm, _clock, ha = await start(tmp_path, {BOTH: BOTH_CONFIG})
    await _expert(hm)
    await _seen(hm)
    await hm.set_admin_step("light_on_entry@hall", "autonomous", "demo-user-1")
    assert (await hm.turn_off_automation(BOTH, "demo-user-1", along=True))["ok"]
    await hm.set_house_setting("excluded", ["light.living_reading"])
    assert ha.states[BOTH].state == "off"
    await hm.set_house_setting("excluded", ["light.kitchen"])
    assert ha.states[BOTH].state == "on"
    await hm.set_house_setting("excluded", [])
    assert ha.states[BOTH].state == "off"  # the yes of before, along with its other room
    await hm.stop()


async def test_left_alone_first_then_autonomous_switches_no_automation_off(tmp_path: Path) -> None:
    """The lamp is left alone already, and then the room goes to Autonomous: the automation
    stays on and nobody is asked to switch it off."""
    hm, _clock, ha = await start(tmp_path, {HALL: HALL_CONFIG})
    await _expert(hm)
    await _seen(hm)
    await hm.set_house_setting("excluded", ["light.hall"])
    await hm.set_admin_step("light_on_entry@hall", "autonomous", "demo-user-1")
    assert ha.states[HALL].state == "on"
    assert "question" not in await _row(hm, "light_on_entry", "hall")
    assert not (await hm.turn_off_automation(HALL, "demo-user-1", along=True))["ok"]
    assert ha.states[HALL].state == "on"
    await hm.set_house_setting("excluded", [])  # it was never HouseMind's: the row asks
    assert ha.states[HALL].state == "on"
    assert (await _row(hm, "light_on_entry", "hall"))["question"]["kind"] == "off"
    await hm.stop()


async def test_what_someone_decided_meanwhile_stays(tmp_path: Path) -> None:
    """While the lamp was left alone, someone chose to keep the automation on: the tick gone,
    it stays on. And one an administrator keeps off does not come on by a tick."""
    hm, _clock, ha = await start(tmp_path, {HALL: HALL_CONFIG})
    await _expert(hm)
    await _seen(hm)
    await hm.set_admin_step("light_on_entry@hall", "autonomous", "demo-user-1")
    await hm.set_house_setting("excluded", ["light.hall"])
    assert (await hm.leave_automation(HALL, "demo-user-1"))["ok"]
    await hm.set_house_setting("excluded", [])
    assert ha.states[HALL].state == "on"
    await hm.set_house_setting("excluded", ["light.hall"])
    await hm.set_house_setting("excluded", [])
    assert ha.states[HALL].state == "on"  # still, also the next time
    assert (await hm.turn_off_automation(HALL, "demo-user-1"))["ok"]
    assert (await hm.keep_automation_off(HALL, "demo-user-1"))["ok"]
    await hm.set_house_setting("excluded", ["light.hall"])
    assert ha.states[HALL].state == "off"
    row = await _row(hm, "light_on_entry", "hall")
    assert "steer" not in row  # not "ik doe dit nu zelf"
    assert row["question"]["kind"] == "on" and row["question"]["declined"]
    await hm.stop()


async def test_after_a_restart_it_is_still_taken_again(tmp_path: Path) -> None:
    """HouseMind started again while the lamp was left alone: it still knows what was its."""
    hm, _clock, ha = await start(tmp_path, {HALL: HALL_CONFIG})
    await _expert(hm)
    await _seen(hm)
    await hm.set_admin_step("light_on_entry@hall", "autonomous", "demo-user-1")
    await hm.set_house_setting("excluded", ["light.hall"])
    assert ha.states[HALL].state == "on"
    hm._left_back = set()
    await hm._load_house_settings()  # as at a start
    await hm.set_house_setting("excluded", [])
    assert ha.states[HALL].state == "off"
    await hm.stop()


# -- a window contact ---------------------------------------------------------------------


async def test_a_window_contact_left_alone_keeps_its_rule_and_what_it_learned(
    tmp_path: Path,
) -> None:
    """The contact is not looked at, so the rule does nothing and says so; but the window is
    still there. Forty days later nothing of the rule is forgotten, and without the tick it
    goes on where it was."""
    hm, _ha, clock = await _house(tmp_path, lambda *_: None)
    assert hm.learning is not None
    skill, area = next(p for p in sorted(hm.rules_possible()) if p[0] == "window_open_setback")
    pair = (skill, area)
    await hm.set_admin_step(f"{skill}@{area}", "autonomous", "demo-user-1")
    hm.learning.values[(*pair, "*", "after_minutes")] = (4.0, 3.0, clock.now())
    contacts = [e for e in hm.openings if (a := hm.model.area_of(e)) and a.id == area]
    await hm.set_house_setting("excluded", contacts)
    assert not set(contacts) & hm.openings and pair not in hm.rules_possible()
    row = await _row(hm, *pair)
    assert row["step"] == "left_alone"
    for _ in range(2):
        hm._last_review = None
        await hm._rules_follow(hm.world.snapshot(clock.now()))  # type: ignore[union-attr]
        await clock.advance(40 * 86400)
    assert not await hm.db.get_setting("rules_gone", {})
    assert f"{skill}@{area}" in hm.admin_steps
    assert (*pair, "*", "after_minutes") in hm.learning.values
    await hm.set_house_setting("excluded", [])
    assert pair in hm.rules_possible()
    assert (await _row(hm, *pair))["step"] == "autonomous"
    await hm.stop()


async def test_a_contact_taken_out_of_home_assistant_still_takes_its_rule_along(
    tmp_path: Path,
) -> None:
    """Left alone is not gone, but gone is gone: without any contact in the room the rule goes
    as before (E3.9)."""
    hm, ha, _clock = await _house(tmp_path, lambda *_: None)
    pair = next(p for p in sorted(hm.rules_possible()) if p[0] == "window_open_setback")
    contacts = [e for e in hm.openings if (a := hm.model.area_of(e)) and a.id == pair[1]]
    for contact in contacts:
        await ha.remove_entity(contact)
    await hm._refresh_model()
    assert pair not in hm.rules_possible() and not hm.rule_there(*pair)
    assert not hm.rule_left_alone(*pair)
    await hm.stop()


async def test_a_heating_automation_goes_back_on_when_its_window_is_left_alone(
    tmp_path: Path,
) -> None:
    """'Heating down at an open window' was taken over; its contact is left alone, so HouseMind
    cannot do it any more: the automation does it again."""
    hm, _ha, _clock = await start(tmp_path, {})
    skill, area = next(p for p in sorted(hm.rules_possible()) if p[0] == "window_open_setback")
    contacts = [e for e in sorted(hm.openings) if (a := hm.model.area_of(e)) and a.id == area]
    assert hm.skills is not None
    heater = hm.skills._rule_devices(skill, area)[0].entity_id
    config = {
        "id": "1009",
        "alias": "Heating down at an open window",
        "triggers": [{"trigger": "state", "entity_id": contacts[0], "to": "on"}],
        "actions": [
            {
                "action": "climate.set_temperature",
                "target": {"entity_id": heater},
                "data": {"temperature": 12},
            }
        ],
    }
    await hm.stop()
    other = tmp_path / "again"
    other.mkdir()
    hm, _clock, ha = await start(other, {"automation.window": config})
    await _expert(hm)
    await _seen(hm)
    reading = hm.automations.readings["automation.window"]
    assert (skill, area) in reading.learned
    for taught in reading.learned:
        await hm.set_admin_step(f"{taught[0]}@{taught[1]}", "autonomous", "demo-user-1")
    assert ha.states["automation.window"].state == "off"
    await hm.set_house_setting("excluded", contacts)
    assert ha.states["automation.window"].state == "on"
    await hm.stop()
