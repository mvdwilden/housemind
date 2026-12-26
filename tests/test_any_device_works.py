"""Devices as other houses have them (audit of 0.4.58, round 2): thermostats with any range, a
lamp behind a switch, a cover nobody gave a kind."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain import settings_file
from housemind.brain.briefing import findings
from housemind.brain.learning import Result
from housemind.brain.security import _alarm_requests
from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, HouseModel, Source, State
from housemind.knowledge.catalog import Step
from housemind.memory import snapshots
from housemind.runtime import HouseMind
from housemind.safety.emergency import Emergency
from housemind.server.living_house import windows
from housemind.server.views import house_knowledge
from housemind.world.climate import _room_climate, within
from tests.own_house import DIM, at, begin, make, run_until

_COLOUR = {"supported_color_modes": ["color_temp"]}
ROOMS = {"living": "Woonkamer", "toilet": "Toilet", "garage": "Garage", "tuin": "Tuin"}


@pytest.mark.parametrize(
    ("low", "high", "room"),
    [
        (0, 40, True),
        (1, 30, True),
        (3, 45, True),
        (5, 45, True),
        (7, 35, True),
        (16, 30, True),
        (2, 8, False),  # a fridge
        (5, 18, False),  # a wine cooler
        (-24, -14, False),  # a freezer
        (30, 65, False),  # a tank
        (40, 95, False),  # a sauna
        (None, None, True),
    ],
)
def test_a_thermostat_of_a_room_is_known_by_what_it_can_be_set_to(
    low: float | None, high: float | None, room: bool
) -> None:
    """P2-05: a range of 0–40, 1–30, 3–45 or 5–45 made it a fridge or a pool, without a word."""
    ends = {k: v for k, v in (("min_temp", low), ("max_temp", high)) if v is not None}
    entity = Entity("climate.x", "r", "Thermostaat", capabilities=ends)
    model = HouseModel()
    model.entities["climate.x"] = entity
    assert _room_climate(model, entity, []) is room


def test_a_wish_stays_inside_what_the_device_can(tmp_path: Path) -> None:
    """P2-06: 12 degrees for an open window on an air conditioner that starts at 16 was refused
    by Home Assistant, and nothing happened."""
    now = at(10, 12)
    device = State("climate.x", "heat", {"min_temp": 16, "max_temp": 30}, now)
    assert [within(device, w) for w in (12.0, 21.5, 35.0)] == [16.0, 21.5, 30.0]
    assert within(State("climate.x", "heat", {}, now), 12.0) == 12.0


async def test_frost_asks_what_the_thermostat_can_and_says_so(tmp_path: Path) -> None:
    clock = SimulatedClock(at(10, 12))
    heat = {"temperature": 16.0, "current_temperature": 3.0, "hvac_modes": ["heat", "off"]}
    ha = make(
        clock,
        ROOMS,
        [
            (
                "climate.living",
                "living",
                "Thermostaat",
                "off",
                None,
                heat | {"min_temp": 10, "max_temp": 30},
            )
        ],
    )
    hm = await begin(ha, clock, tmp_path)
    assert hm.emergencies is not None and hm.world is not None
    found = hm.emergencies.requests_for(
        Emergency.FROST, "climate.living", "living", hm.world.states
    )
    asked = [r.data["temperature"] for r in found if r.action == "climate.set_temperature"]
    assert asked and min(asked) >= 10
    await hm.stop()


LAMP_SWITCH = ("switch.living", "living", "Schakelaar lamp", "off", None, None)


async def _lamp_house(tmp_path: Path, *more: Any) -> tuple[HouseMind, Any, SimulatedClock]:
    clock = SimulatedClock(at(10, 20))
    ha = make(clock, ROOMS, [LAMP_SWITCH, *more])
    hm = await begin(ha, clock, tmp_path)
    return hm, ha, clock


async def test_a_lamp_behind_a_switch_goes_on_at_smoke_and_at_a_break_in(tmp_path: Path) -> None:
    """P2-03, E9.7, E9.14: every lamp on. A lamp behind a wall switch or a plug stayed dark. Only
    once someone said it is a lamp: an unknown relay may power anything."""
    hm, _ha, clock = await _lamp_house(tmp_path)
    assert hm.emergencies is not None and hm.gate is not None

    def on(emergency: Emergency) -> set[str]:
        assert hm.emergencies is not None
        found = hm.emergencies.requests_for(emergency, "binary_sensor.x", None)
        return {r.entity_id for r in found if r.action.endswith(".turn_on")}

    assert "switch.living" not in on(Emergency.SMOKE)
    assert "switch.living" not in {r.entity_id for r in _alarm_requests(hm, "alarm:x", clock.now())}
    assert await hm.answer_knowledge("entity:switch.living:role", True, "light")
    assert "switch.living" in on(Emergency.SMOKE) and "switch.living" in on(
        Emergency.CARBON_MONOXIDE
    )
    alarm = _alarm_requests(hm, "alarm:x", clock.now())
    assert ("switch.living", "switch.turn_on") in {(r.entity_id, r.action) for r in alarm}
    hm.gate.state.hand_switches = {"switch.living"}  # it works another lamp (E5.32)
    assert "switch.living" not in on(Emergency.SMOKE)
    await hm.stop()


async def test_a_toilet_with_its_lamp_behind_a_switch_is_a_small_room_too(tmp_path: Path) -> None:
    """P2-03, E3.26: only a room with a light entity was asked about."""
    hm, ha, clock = await _lamp_house(
        tmp_path,
        ("switch.toilet", "toilet", "Lamp toilet", "off", None, None),
        ("binary_sensor.toilet_door", "toilet", "Deur toilet", "off", "door", None),
    )
    assert hm.world is not None
    assert await hm.answer_knowledge("entity:switch.toilet:role", True, "light")
    await hm._note_doubts()
    assert hm.knowledge.get("area", "toilet", "one_door") is not None
    assert await hm.answer_knowledge("area:toilet:one_door", True)
    await ha.simulate("binary_sensor.toilet_door", "on", by=Source.PHYSICAL)
    await ha.simulate("binary_sensor.toilet_door", "off", by=Source.PHYSICAL)
    await ha.simulate("switch.toilet", "on", by=Source.PHYSICAL)
    await run_until(hm, clock, at(10, 20, 5), step=30)
    assert hm.world.snapshot(clock.now()).occupied("toilet")
    await ha.simulate("switch.toilet", "off", by=Source.PHYSICAL)  # out: shut and dark is nobody
    await run_until(hm, clock, at(10, 20, 8), step=30)
    assert not hm.world.snapshot(clock.now()).occupied("toilet")
    await hm.stop()


async def test_a_lamp_behind_a_switch_counts_wherever_housemind_looks_for_a_lamp(
    tmp_path: Path,
) -> None:
    """P2-03, E5.33: also in the drawing of the house, in what is still on at bedtime, for the
    light sensor (its own light is no daylight, E5.29) and for whether getting dark matters."""
    lux = ("sensor.living_lux", "living", "Lichtsensor", "30", "illuminance", None)
    hm, ha, clock = await _lamp_house(tmp_path, lux)
    assert hm.world is not None

    def seen() -> tuple[int, bool, bool]:
        assert hm.world is not None
        still_on = findings(hm.model, hm.world.states, hm.area_roles, set(), is_lamp=hm.is_lamp)
        return (
            windows(hm)["living"]["light"],
            ("light", "Schakelaar lamp") in still_on,
            "switch.living" in hm.world.lamps_in("living"),
        )

    await ha.simulate("switch.living", "on", by=Source.PHYSICAL)
    await hm.settled()
    assert seen() == (0, False, False)  # nobody said yet that it is a lamp
    assert await hm.answer_knowledge("entity:switch.living:role", True, "light")
    assert seen() == (2, True, True)
    await ha.simulate("switch.living", "off", by=Source.PHYSICAL)
    await hm.settled()
    assert seen() == (0, False, True)
    noon = at(11, 12)
    await clock.advance((noon - clock.now()).total_seconds())
    hm.world.states["sun.sun"] = State("sun.sun", "above_horizon", {"elevation": 20.0}, noon)
    await ha.simulate("switch.living", "on", by=Source.PHYSICAL)
    await ha.simulate("sensor.living_lux", "400", by=Source.PHYSICAL)
    await hm.tick()
    assert "sensor.living_lux" not in hm.world.daylight.days  # the lamp's own light
    await clock.advance(30)
    await ha.simulate("switch.living", "off", by=Source.PHYSICAL)
    await hm.tick()
    assert "sensor.living_lux" not in hm.world.daylight.days  # it still tells of the lamp
    await clock.advance(30)
    await ha.simulate("sensor.living_lux", "90", by=Source.PHYSICAL)
    await hm.tick()
    assert max(hm.world.daylight.days["sensor.living_lux"].values()) == 90.0
    await hm.stop()


CURTAIN = ("cover.living", "living", "Gordijn", "open", None, None)
UNKNOWN = ("cover.unit_7", "living", "Unit 7", "open", None, None)
GATE = ("cover.garage", "garage", "Poort", "closed", None, None)


async def test_every_doubt_says_why_in_words(tmp_path: Path) -> None:
    """E3.23, E11.16: under "Soort onbekend" stood "ui.knowledge.why.role_no", and under a lamp
    on a device that senses "…status_led_no": a code instead of a reason."""
    clock = SimulatedClock(at(10, 20))
    rooms = {**ROOMS, "zaal": "Zaal 3"}  # a kind of room nobody can tell from its name
    seen = ("binary_sensor.eye", "living", "Oog", "off", "motion", None)
    lamp = ("light.eye", "living", "Plafond", "off", None, DIM)
    hall = ("binary_sensor.hall", "zaal", "Beweging", "off", "motion", None)
    light = ("light.hall", "zaal", "Lamp", "off", None, DIM)
    ha = make(clock, rooms, [LAMP_SWITCH, seen, lamp, UNKNOWN, GATE, hall, light])
    ha.model.entities["light.eye"] = replace(
        ha.model.entities["light.eye"], device_id="dev.binary_sensor.eye"
    )
    hm = await begin(ha, clock, tmp_path)
    await hm._note_doubts()
    await run_until(hm, clock, at(10, 20, 15), step=60)
    fields = set()
    for lang in ("nl", "en", "de", "fr"):
        rows = house_knowledge(hm, lang)["rows"]
        fields = {(r["field"], r["name"]) for r in rows}
        said = [str(v) for r in rows for v in r.values()]
        assert not [v for v in said if v.startswith("ui.")], lang
    assert {("role", "Zaal 3"), ("status_led", "Plafond"), ("covering", "Unit 7")} <= fields
    await hm.stop()


async def test_a_cover_without_a_kind_gets_one_question(tmp_path: Path) -> None:
    """P2-08, E1.11: many integrations add a curtain without saying what it is. HouseMind only
    watched it, for ever and without a word."""
    hm, _ha, _clock = await _lamp_house(tmp_path, CURTAIN, UNKNOWN, GATE)
    assert hm.skills is not None and hm.gate is not None
    await hm._note_doubts()

    def said(entity_id: str) -> Any:
        found = hm.knowledge.get("entity", entity_id, "covering")
        return None if found is None else found.value["yes"]

    assert said("cover.living") is True and said("cover.unit_7") is True
    assert said("cover.garage") in (None, False)  # it opens a garage: never "yes"
    works = lambda: {e.entity_id for e in hm.skills._entities("living", "cover")}  # noqa: E731
    assert not works()
    assert await hm.answer_knowledge("entity:cover.living:covering", True)
    assert works() == {"cover.living"}
    assert hm.model.entities["cover.living"].device_class == "shade"
    await hm._refresh_model()  # the house read again: still a curtain
    assert hm.model.entities["cover.living"].device_class == "shade" and works() == {"cover.living"}
    assert await hm.reopen_knowledge("entity:cover.living:covering")
    assert hm.model.entities["cover.living"].device_class is None and not works()
    assert await hm.answer_knowledge("entity:cover.unit_7:covering", False)
    assert "cover.unit_7" not in works()
    await hm.stop()


async def test_what_people_answered_goes_along(tmp_path: Path) -> None:
    """P2-18, E3.20: what people confirmed about the house is in the settings file and in the
    snapshot of the night; a file never makes a door no longer count as one."""
    door = ("binary_sensor.side", "living", "Zijdeur", "off", "door", None)
    hm, _ha, clock = await _lamp_house(tmp_path / "one", CURTAIN, door)
    await hm._note_doubts()
    assert await hm.answer_knowledge("entity:switch.living:role", True, "light")
    assert await hm.answer_knowledge("entity:cover.living:covering", True)
    now = clock.now()
    await hm.knowledge.suggest(
        "entity", "binary_sensor.side", "opening", {"yes": True}, None, now, None, "rules"
    )
    assert await hm.answer_knowledge("entity:binary_sensor.side:opening", False)
    made = await settings_file.make(hm)
    assert {one["about"] for one in made["house_knowledge"]} == {
        "entity:switch.living:role",
        "entity:cover.living:covering",
        "entity:binary_sensor.side:opening",
    }
    folder = tmp_path / "one" / "snapshots"
    await snapshots.take(hm.db, folder, now.date())
    await hm.db.execute("DELETE FROM house_knowledge")
    await hm.knowledge.load()
    assert await hm.restore_snapshot(now.date().isoformat())
    assert hm.knowledge.decided("covering") == {"cover.living": True}
    await hm.stop()

    other, _ha, _clock = await _lamp_house(tmp_path / "two", CURTAIN, door)
    shown = await settings_file.preview(other, made)
    assert shown["changes"]["house_knowledge"] == 2
    assert "binary_sensor.side" in shown["skipped"]
    await settings_file.apply(other, made)
    assert other.knowledge.decided("covering") == {"cover.living": True}
    assert other.gate is not None and other.gate.state.roles["switch.living"] == "light"
    assert other.knowledge.decided("opening").get("binary_sensor.side") is not False
    await other.stop()


@pytest.mark.parametrize(("room", "lit"), [("living", True), ("garage", True), ("bed", False)])
async def test_in_a_sleeping_house_someone_up_gets_gedimd(
    tmp_path: Path, room: str, lit: bool
) -> None:
    """P2-04, E5.14: up at night, home late or back from a night shift: Gedimd in every room but
    where people sleep. Only the hall, the toilet and the bathroom lit up."""
    clock = SimulatedClock(at(11, 1))
    rooms = {**ROOMS, "bed": "Slaapkamer"}
    things = [
        (f"light.{r}", r, f"Lamp {n}", "off", None, DIM) for r, n in rooms.items() if r != "tuin"
    ] + [
        (f"binary_sensor.{r}", r, f"Beweging {n}", "off", "motion", None)
        for r, n in rooms.items()
        if r != "tuin"
    ]
    ha = make(clock, rooms, things)
    hm = await begin(ha, clock, tmp_path)
    assert hm.world is not None
    assert await hm.set_house_mode("sleep")
    await run_until(hm, clock, at(11, 1, 30))
    await ha.simulate(f"binary_sensor.{room}", "on")
    await run_until(hm, clock, at(11, 1, 32), step=10)
    lamp = ha.states[f"light.{room}"]
    assert (lamp.state == "on") is lit
    if lit:
        assert round(lamp.attributes["brightness"] * 100 / 255) <= 15
    await hm.stop()


async def test_with_guests_nothing_is_tried(tmp_path: Path) -> None:
    """P2-20, E2.8: with guests more careful. HouseMind tried out new things then."""
    from housemind.safety.gate import ActionRequest, Layer

    hm, _ha, clock = await _lamp_house(tmp_path)
    assert hm.learning is not None
    hm.learning.steps[("light_on_entry", "living")] = Step.PROPOSE
    for n in reversed(range(40)):  # people do it themselves, for ten days
        when = clock.now() - timedelta(hours=6 * n)
        hm.learning._add("light_on_entry", "living", "workday|20:00", Result.HIT, when)
    request = ActionRequest(
        Layer.REFLEX,
        "switch.living",
        "switch.turn_on",
        {},
        skill="light_on_entry",
        area_id="living",
        created_at=clock.now(),
    )
    assert hm._may_try(request, clock.now())
    assert await hm.set_house_mode("guests")
    assert not hm._may_try(request, clock.now())
    await hm.stop()


async def test_the_days_own_rhythm_goes_on_after_a_hand(tmp_path: Path) -> None:
    """P2-02, E5.9, E5.24: a house without Adaptive Lighting has a rhythm of its own. A lamp
    someone dimmed kept that for the rest of its burning; now the rhythm goes on half an hour
    later, as with the integration. Where HouseMind only proposes, the lamp stays theirs."""
    white = {"min_color_temp_kelvin": 2200, "max_color_temp_kelvin": 6500}
    for step, resumes in ((Step.AUTONOMOUS, True), (Step.PROPOSE, False)):
        clock = SimulatedClock(at(10, 18))
        lamp = ("light.living", "living", "Lamp", "off", None, _COLOUR | white)
        sensor = ("binary_sensor.living", "living", "Aanwezig", "off", "occupancy", None)
        ha = make(clock, ROOMS, [lamp, sensor])
        ha.config = replace(ha.config, latitude=52.4, longitude=4.9)
        hm = await begin(ha, clock, tmp_path / step.name)
        assert hm.learning is not None
        await ha.simulate("binary_sensor.living", "on")
        await run_until(hm, clock, at(10, 18, 2), step=30)
        lit = ha.states["light.living"]
        assert lit.state == "on"
        for skill in hm.skill_params:
            hm.learning.steps[(skill, "living")] = step
        dimmed = {**lit.attributes, "brightness": 20}
        await ha.simulate("light.living", "on", dimmed, by=Source.PHYSICAL)
        await run_until(hm, clock, at(10, 18, 30), step=30)
        assert ha.states["light.living"].attributes["brightness"] == 20  # theirs for now
        await run_until(hm, clock, at(10, 18, 45), step=30)
        level = ha.states["light.living"].attributes["brightness"]
        assert (level == lit.attributes["brightness"]) is resumes, (step, level)
        await hm.stop()
