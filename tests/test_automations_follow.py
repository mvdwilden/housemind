"""Automations follow Autonomous, for every kind of device (E3.50, wish from a real house,
07-12-2026): "als er een apparaat dat door HM wordt gebruikt als autonoom, dan ook de
automatiseringen uitzetten wat door HA ook wordt gebruikt. En weer aanzetten mocht HM het niet
meer gebruiken". What HouseMind does all of goes off by itself, also a new one and without a
question; what it no longer does goes back on at once. One that does more, or has a time or a
condition of its own (26-12-2026, tests/test_own_moment.py), stays on until a yes and HouseMind
keeps off its devices; buttons, signals and what guards against danger always stay on; and what a
person switches on or off themselves stays so. Each test fails without it, but for what was so
already (what you switch off yourself)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from housemind.brain.automations import Status
from housemind.brain.readiness import automation_state
from housemind.brain.start_over import relearn
from housemind.core.model import Entity, Source, State
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind
from housemind.server import views
from tests.test_automation_in_row import _expert, _row
from tests.test_automations import HALL, HALL_CONFIG, start
from tests.test_proof_one_yes import _review

ADMIN = "demo-user-1"
ON = ("light_on_entry", "hall")
OFF = ("light_off_leave", "hall")
TIMER, CURTAIN, HEATING, FAN = (
    "automation.hall_at_nine",
    "automation.curtain_at_four",
    "automation.heating_at_two",
    "automation.fan_at_damp",
)


def _config(alias: str, trigger: dict[str, Any], *actions: dict[str, Any]) -> dict[str, Any]:
    return {"id": alias, "alias": alias, "triggers": [trigger], "actions": list(actions)}


def _at(time: str) -> dict[str, Any]:
    return {"trigger": "time", "at": time}


def _act(action: str, entity_id: str, **data: Any) -> dict[str, Any]:
    return {"action": action, "target": {"entity_id": entity_id}, "data": data}


# None of these teaches a rule: nothing of their hour is a moment HouseMind's rules know. Only the
# damp is what its rule measures itself.
TIMER_CONFIG = _config("Hall at nine", _at("09:00"), _act("light.turn_on", "light.hall"))
CURTAIN_CONFIG = _config(
    "Curtain at four",
    _at("16:00"),
    _act("cover.set_cover_position", "cover.living_curtain", position=0),
)
HEATING_CONFIG = _config(
    "Heating at two",
    _at("14:00"),
    _act("climate.set_temperature", "climate.living", temperature=19),
)
FAN_CONFIG = _config(
    "Fan at damp air",
    {"trigger": "numeric_state", "entity_id": "sensor.bathroom_humidity", "above": 70},
    _act("fan.set_percentage", "fan.bathroom", percentage=60),
)
SMOKE_CONFIG = _config(
    "All lights at smoke",
    {"trigger": "state", "entity_id": "binary_sensor.hall_smoke", "to": "on"},
    _act("light.turn_on", "light.hall"),
)
STORM_CONFIG = _config(
    "Curtain shut in a storm",
    {"trigger": "numeric_state", "entity_id": "sensor.garden_wind", "above": 50},
    _act("cover.close_cover", "cover.living_curtain"),
)


async def _texts(hm: HouseMind, admin: bool = True) -> list[str]:
    return [str(n["text"]) for n in await views.notifications(hm, "nl", admin=admin)]


def _on(ha: Any, *ids: str) -> list[bool]:
    return [ha.states[e].state == "on" for e in ids]


async def _autonomous(hm: HouseMind, *pairs: tuple[str, str]) -> None:
    """HouseMind earned it: the rule is on Autonomous, nobody set anything."""
    assert hm.learning is not None
    for pair in pairs:
        hm.learning.steps[pair] = Step.AUTONOMOUS
        hm.learning.first_seen[pair] = hm.clock.now()


# -- off by itself ----------------------------------------------------------------------------


async def test_a_new_automation_goes_off_by_itself_and_the_administrators_hear_it(
    tmp_path: Path,
) -> None:
    """HouseMind does the hall itself; someone makes an automation for that lamp in Home
    Assistant. Within a quarter it is off: no question, one message to the administrators, and
    the Logboek says it. Never deleted."""
    hm, _clock, ha = await start(tmp_path, {})
    await _expert(hm)
    await _autonomous(hm, ON)
    await ha.add_automation(HALL, "Hall light at motion", HALL_CONFIG)
    await _review(hm)
    assert ha.states[HALL].state == "off" and HALL in ha.automation_configs
    assert hm.automations.status[HALL] is Status.TURNED_OFF
    assert hm.gate is not None and "light.hall" not in hm.gate.state.other_system
    told = [x for x in await _texts(hm) if "Hall light at motion" in x]
    assert told == [
        "De automatisering ‘Hall light at motion’ staat nu uit: dit doe ik voortaan zelf. Zet je "
        "hem weer aan, dan blijft hij aan."
    ]
    assert not [x for x in await _texts(hm, admin=False) if "Hall light at motion" in x]
    for notice in await views.notifications(hm, "nl", admin=True):
        assert "yes" not in notice["actions"]  # nothing to answer
    done = next(r.decision for r in hm.recent.values() if r.decision.request.entity_id == HALL)
    assert "de automatisering" in hm.explain(done, 2, "nl")[0]
    await _review(hm)
    assert len([x for x in await _texts(hm) if "Hall light at motion" in x]) == 1  # told once
    await hm.stop()


async def test_every_kind_of_device_off_on_autonomous_and_on_again_after_it(
    tmp_path: Path,
) -> None:
    """Lamps, curtains, heating and ventilation: Autonomous for the part switches off the
    automations that do the same there, at once, and the administrators hear which – also the one
    who chose it. Back to Voorstellen: on again at once."""
    home = {"trigger": "state", "entity_id": "person.resident_1", "to": "home"}
    all_of_them = {
        TIMER: _config("Hall", HALL_CONFIG["triggers"][0], *TIMER_CONFIG["actions"]),
        CURTAIN: _config(
            "Curtain", {"trigger": "sun", "event": "sunset"}, *CURTAIN_CONFIG["actions"]
        ),
        HEATING: _config("Heating", home, *HEATING_CONFIG["actions"]),
        FAN: FAN_CONFIG,
    }
    hm, _clock, ha = await start(tmp_path, all_of_them)
    await _expert(hm)
    await _review(hm)
    parts = {TIMER: "lighting", CURTAIN: "covers", HEATING: "climate", FAN: "air"}
    for entity_id, part in parts.items():
        assert ha.states[entity_id].state == "on", part
        await hm.set_admin_step(part, "autonomous", ADMIN)
        assert ha.states[entity_id].state == "off", part
        assert any(
            f"‘{ha.automation_configs[entity_id]['alias']}’ staat nu uit" in x
            for x in await _texts(hm)
        )
    for entity_id, part in parts.items():
        await hm.set_admin_step(part, "propose", ADMIN)
        assert ha.states[entity_id].state == "on", part
        assert hm.automations.status[entity_id] is Status.SEEN
    await hm.stop()


async def test_not_until_every_rule_of_its_devices_is_on_autonomous(tmp_path: Path) -> None:
    """Putting the lamp on is HouseMind's, putting it out is not: an automation that does both
    stays on, and goes off once both are. It waits for nobody there, as HouseMind does."""
    motion = HALL_CONFIG["triggers"][0]
    both = _config(
        "Hall on and out again",
        motion,
        _act("light.turn_on", "light.hall"),
        {"wait_for_trigger": [{**motion, "to": "off", "for": {"minutes": 5}}]},
        _act("light.turn_off", "light.hall"),
    )
    hm, _clock, ha = await start(tmp_path, {TIMER: both})
    await _autonomous(hm, ON, OFF)
    assert hm.learning is not None
    hm.learning.steps[OFF] = Step.PROPOSE
    await _review(hm)
    assert ha.states[TIMER].state == "on"
    assert automation_state(hm, hm.automations.readings[TIMER], False) == "along"
    hm.learning.steps[OFF] = Step.AUTONOMOUS
    await _review(hm)
    assert ha.states[TIMER].state == "off"
    await hm.stop()


async def test_a_device_set_back_by_itself_is_the_automations_again(tmp_path: Path) -> None:
    """The room is on Autonomous, but an administrator puts this one lamp on Voorstellen:
    HouseMind no longer does that lamp, so its automation goes back on at once."""
    hm, _clock, ha = await start(tmp_path, {HALL: HALL_CONFIG})
    await _expert(hm)
    await hm.set_admin_step("light_on_entry@hall", "autonomous", ADMIN)
    assert ha.states[HALL].state == "off"
    await hm.set_admin_step("light.hall", "propose", ADMIN)
    assert ha.states[HALL].state == "on"
    await _review(hm)
    assert ha.states[HALL].state == "on"
    await hm.set_admin_step("light.hall", None, ADMIN)
    assert ha.states[HALL].state == "off"
    await hm.stop()


async def test_nothing_goes_off_while_housemind_is_paused_or_not_active(tmp_path: Path) -> None:
    """Paused, or not yet active: HouseMind does nothing, so it takes nothing over – and writes
    no line in the Logboek every quarter. Afterwards it does."""
    hm, _clock, ha = await start(tmp_path)
    await _autonomous(hm, ON)
    await hm.pause(0)
    await _review(hm)
    await _review(hm)
    assert ha.states[HALL].state == "on"
    assert not [r for r in hm.recent.values() if r.decision.request.entity_id == HALL]
    await hm.pause(None)
    assert hm.gate is not None
    hm.activated, hm.gate.state.inactive = False, True
    await _review(hm)
    assert ha.states[HALL].state == "on"
    hm.activated, hm.gate.state.inactive = True, False
    await _review(hm)
    assert ha.states[HALL].state == "off"
    await hm.stop()


# -- one that does more ---------------------------------------------------------------------


async def test_one_that_does_more_stays_on_and_a_yes_is_remembered(tmp_path: Path) -> None:
    """It also starts a scene, so it stays on and HouseMind keeps off its lamp. The
    administrator says yes to all of it: off. After a step back it goes on, and Autonomous again
    switches it off without asking a second time."""
    more = {**HALL_CONFIG, "actions": [*HALL_CONFIG["actions"], {"scene": "scene.evening"}]}
    hm, _clock, ha = await start(tmp_path, {HALL: more})
    await _expert(hm)
    await hm.set_admin_step("light_on_entry@hall", "autonomous", ADMIN)
    await _review(hm)
    assert ha.states[HALL].state == "on"
    assert hm.gate is not None and "light.hall" in hm.gate.state.other_system
    assert automation_state(hm, hm.automations.readings[HALL], False) == "stays"
    assert (await _row(hm, *ON))["question"]["kind"] == "off"
    assert (await hm.turn_off_automation(HALL, ADMIN, along=True))["ok"]
    for _ in range(2):
        await hm.set_admin_step("light_on_entry@hall", "propose", ADMIN)
        assert ha.states[HALL].state == "on"
        await hm.load_agreed()  # also after a restart
        await hm.set_admin_step("light_on_entry@hall", "autonomous", ADMIN)
        assert ha.states[HALL].state == "off"
    await ha.simulate(HALL, "on", by=Source.PERSON)  # that yes is over
    await _review(hm)
    assert ha.states[HALL].state == "on"
    await hm.stop()


async def test_learning_again_forgets_that_yes(tmp_path: Path) -> None:
    """After "Learn again" one that does more is asked about anew, also on Autonomous."""
    more = {**HALL_CONFIG, "actions": [*HALL_CONFIG["actions"], {"scene": "scene.evening"}]}
    hm, _clock, ha = await start(tmp_path, {HALL: more})
    await _expert(hm)
    await hm.set_admin_step("light_on_entry@hall", "autonomous", ADMIN)
    assert (await hm.turn_off_automation(HALL, ADMIN, along=True))["ok"]
    await hm.set_admin_step("light_on_entry@hall", "propose", ADMIN)
    assert ha.states[HALL].state == "on"
    assert (await relearn(hm, ADMIN))["ok"]
    await hm.load_agreed()  # also after a restart
    await hm.set_admin_step("light_on_entry@hall", "autonomous", ADMIN)
    await _review(hm)
    assert ha.states[HALL].state == "on"
    await hm.stop()


async def test_one_that_stays_keeps_the_others_for_the_same_lamp(tmp_path: Path) -> None:
    """Two for one lamp, and one does more: with that one on HouseMind keeps off the lamp, so
    the other stays on too, or nobody would do its work."""
    more = _config(
        "Hall and a message",
        _at("09:00"),
        _act("light.turn_on", "light.hall"),
        {"action": "notify.phone", "data": {"message": "Good morning"}},
    )
    hm, _clock, ha = await start(tmp_path, {HALL: HALL_CONFIG, "automation.more": more})
    await _autonomous(hm, ON)
    await _review(hm)
    assert _on(ha, HALL, "automation.more") == [True, True]
    await ha.simulate("automation.more", "off", by=Source.PERSON)
    await _review(hm)
    assert _on(ha, HALL, "automation.more") == [False, False]
    await hm.stop()


# -- always on --------------------------------------------------------------------------------


async def test_a_button_and_the_colour_of_the_alarm_stay_on(tmp_path: Path) -> None:
    """Buttons and signals never go off, and hold nothing."""
    button = _config(
        "Wall button",
        {"trigger": "event", "event_type": "hue_event"},
        _act("light.turn_on", "light.hall"),
    )
    colour = _config(
        "Alarm red",
        {"trigger": "state", "entity_id": "alarm_control_panel.home", "to": "triggered"},
        _act("light.turn_on", "light.hall", rgb_color=[255, 0, 0]),
    )
    hm, _clock, ha = await start(
        tmp_path, {HALL: HALL_CONFIG, "automation.button": button, "automation.red": colour}
    )
    await _autonomous(hm, ON)
    await _review(hm)
    assert _on(ha, HALL, "automation.button", "automation.red") == [False, True, True]
    assert hm.automations.readings["automation.red"].signal
    await hm.stop()


async def test_what_guards_against_danger_never_goes_off_by_itself(tmp_path: Path) -> None:
    """The lights at smoke stay on and hold nothing: the hall is HouseMind's as before. The
    curtain in a storm stays on too, though HouseMind does that curtain on Autonomous; the list
    says why, in every language. Only an administrator switches it off themselves."""
    guards = {"automation.smoke": SMOKE_CONFIG, "automation.storm": STORM_CONFIG}
    hm, _clock, ha = await start(tmp_path, {HALL: HALL_CONFIG, **guards})
    await _expert(hm)
    for part in ("lighting", "covers"):
        await hm.set_admin_step(part, "autonomous", ADMIN)
    await _review(hm)
    assert _on(ha, HALL, "automation.smoke", "automation.storm") == [False, True, True]
    assert hm.automations.readings["automation.smoke"].signal
    assert hm.gate is not None and "light.hall" not in hm.gate.state.other_system
    for lang in ("nl", "en", "de", "fr"):
        row = next(r for r in views.automations(hm, lang) if r["id"] == "automation.storm")
        assert row["state"] == "danger" and "ui." not in row["text"]
    assert row["canTurnOff"]
    assert (await hm.turn_off_automation("automation.storm", ADMIN))["ok"]
    assert ha.states["automation.storm"].state == "off"
    await hm.stop()


async def test_the_phones_alarm_clock_and_the_weather_for_a_lamp_are_no_danger(
    tmp_path: Path,
) -> None:
    """An alarm clock is everyday life, and a lamp has nothing to fear from the rain: HouseMind
    asks whether they may go, as they start by something of their own (E4.25)."""
    clock_one = _config(
        "Light at the alarm clock",
        {"trigger": "state", "entity_id": "sensor.phone_1_next_alarm"},
        _act("light.turn_on", "light.hall"),
    )
    rain = _config(
        "Light when it rains",
        {"trigger": "state", "entity_id": "weather.home", "to": "rainy"},
        _act("light.turn_on", "light.hall"),
    )
    hm, _clock, _ha = await start(
        tmp_path, {"automation.clock": clock_one, "automation.rain": rain}
    )
    await _autonomous(hm, ON)
    await _review(hm)
    both = [hm.automations.readings[e] for e in ("automation.clock", "automation.rain")]
    assert not any(reading.danger for reading in both)
    asked = " ".join(await _texts(hm))
    assert all(f"‘{reading.automation.name}’" in asked for reading in both)
    await hm.stop()


async def test_a_guard_against_frost_stays_on(tmp_path: Path) -> None:
    """Heating on below 6 degrees is no everyday heating."""
    frost = _config(
        "Frost",
        {"trigger": "numeric_state", "entity_id": "sensor.living_temperature", "below": 6},
        _act("climate.set_temperature", "climate.living", temperature=10),
    )
    hm, clock, ha = await start(tmp_path, {"automation.frost": frost, HEATING: HEATING_CONFIG})
    thermometer = Entity(
        "sensor.living_temperature", "reg-t", "Living", device_class="temperature", unit="°C"
    )
    await ha.add_entity(thermometer, State(thermometer.entity_id, "20", {}, clock.now()))
    await hm._refresh_model()
    await _expert(hm)
    await hm.set_admin_step("climate", "autonomous", ADMIN)
    await _review(hm)
    assert hm.automations.readings["automation.frost"].danger
    # With the guard on, HouseMind keeps off that thermostat: the other one stays on with it.
    assert _on(ha, "automation.frost", HEATING) == [True, True]
    await hm.stop()


# -- what a person switches stays so ------------------------------------------------------------


async def test_what_you_switch_on_yourself_stays_on(tmp_path: Path) -> None:
    """HouseMind switched it off; you switch it on in Home Assistant: it stays on, HouseMind
    keeps off the lamp, and the list says you chose that. The same for one that was off all
    along and you switch on."""
    hm, _clock, ha = await start(tmp_path, {HALL: HALL_CONFIG})
    await ha.add_automation("automation.old", "Hall at nine", TIMER_CONFIG, enabled=False)
    await _autonomous(hm, ON)
    await _review(hm)
    assert _on(ha, HALL, "automation.old") == [False, False]
    for entity_id in (HALL, "automation.old"):
        await ha.simulate(entity_id, "on", by=Source.PERSON)
        for _ in range(2):
            await _review(hm)
        assert ha.states[entity_id].state == "on"
        assert hm.automations.status[entity_id] is Status.DECLINED
        assert automation_state(hm, hm.automations.readings[entity_id], False) == "kept"
    assert hm.gate is not None and "light.hall" in hm.gate.state.other_system
    await hm.stop()


async def test_what_you_switch_off_yourself_stays_off(tmp_path: Path) -> None:
    """Switched off by you, it is not HouseMind's to switch on: not after Autonomous and back."""
    hm, _clock, ha = await start(tmp_path, {HALL: HALL_CONFIG})
    await _expert(hm)
    await ha.simulate(HALL, "off", by=Source.PERSON)
    await hm.set_admin_step("light_on_entry@hall", "autonomous", ADMIN)
    await hm.set_admin_step("light_on_entry@hall", "observe", ADMIN)
    await _review(hm)
    assert ha.states[HALL].state == "off"
    assert hm.automations.status[HALL] is Status.SEEN
    await hm.stop()


async def test_switched_on_while_housemind_was_away_stays_on(tmp_path: Path) -> None:
    """HouseMind was updating when you switched it back on: it did not see that, but it is on."""
    hm, clock, ha = await start(tmp_path, {HALL: HALL_CONFIG})
    await _autonomous(hm, ON)
    await _review(hm)
    assert ha.states[HALL].state == "off"
    assert hm.world is not None
    ha.states[HALL] = hm.world.states[HALL] = State(HALL, "on", {}, clock.now())
    await _review(hm)
    assert ha.states[HALL].state == "on"
    assert hm.automations.status[HALL] is Status.DECLINED
    await hm.stop()


async def test_a_restart_of_home_assistant_is_nobodys_choice(tmp_path: Path) -> None:
    """Home Assistant restarts, or reloads its automations: it goes away and comes back on. That
    is no person, so it still goes off once HouseMind does it."""
    hm, _clock, ha = await start(tmp_path, {HALL: HALL_CONFIG})
    await ha.simulate(HALL, "unavailable", by=Source.OTHER_SYSTEM)
    await ha.simulate(HALL, "on", by=Source.OTHER_SYSTEM)
    assert hm.automations.status[HALL] is Status.SEEN
    await _autonomous(hm, ON)
    await _review(hm)
    assert ha.states[HALL].state == "off"
    await hm.stop()


# -- after the update -----------------------------------------------------------------------


async def test_the_question_of_before_goes_and_so_does_the_automation(tmp_path: Path) -> None:
    """Until 0.4.26 HouseMind asked one by one. A question still open after the update is gone,
    and what it was about is off; what was already HouseMind's stays HouseMind's, also when it
    does more."""
    more = {**HALL_CONFIG, "id": "2", "alias": "Kitchen", "actions": [{"scene": "scene.x"}]}
    hm, clock, ha = await start(tmp_path, {HALL: HALL_CONFIG, "automation.more": more})
    await hm.automations.set_status(HALL, Status.OFFERED, clock.now(), None)
    await hm.automations.set_status("automation.more", Status.TURNED_OFF, clock.now(), ADMIN)
    await hm.db.execute("DELETE FROM settings WHERE key = 'automation_agreed'")
    await hm.db.set_setting("automation_left_back", [HALL])
    await hm.load_agreed()
    assert hm._agreed == {HALL, "automation.more"}
    await hm._review_automations(hm.world.snapshot(clock.now()))  # type: ignore[union-attr]
    assert hm.automations.status[HALL] is Status.SEEN  # not on Autonomous: only no question
    await hm.automations.set_status(HALL, Status.OFFERED, clock.now(), None)
    await _autonomous(hm, ON)
    await _review(hm)
    assert ha.states[HALL].state == "off"
    await hm.stop()
