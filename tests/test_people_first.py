"""People go first, however they do it (E4.17, E7.2; audit of 0.4.58, P1-06 and P2-16): on the
thermostat itself or in its maker's app as much as in Home Assistant, until the next moment."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from housemind.core.clock import SimulatedClock
from housemind.core.model import Source
from housemind.ha.fake import FakeHomeAssistant
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind
from tests.own_house import DIM, at, begin, make, run_until

ROOMS = {"living": "Woonkamer", "bed": "Slaapkamer"}
HEAT = {"current_temperature": 19.0, "hvac_modes": ["heat", "off"], "min_temp": 5, "max_temp": 30}
THINGS = [
    ("light.living", "living", "Lamp woonkamer", "off", None, DIM),
    ("binary_sensor.living", "living", "Aanwezigheid woonkamer", "on", "occupancy", None),
    ("binary_sensor.bed", "bed", "Aanwezigheid slaapkamer", "off", "occupancy", None),
    ("climate.living", "living", "Thermostaat", "heat", None, {"temperature": 19.0, **HEAT}),
    ("climate.bed", "bed", "Radiator", "heat", None, {"temperature": 17.0, **HEAT}),
]


async def _house(
    start: datetime, data: Path
) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    clock = SimulatedClock(start)
    ha = make(clock, ROOMS, THINGS)
    hm = await begin(ha, clock, data)
    await run_until(hm, clock, start + timedelta(minutes=50))
    return hm, clock, ha


def _is(ha: FakeHomeAssistant, entity_id: str) -> float:
    return float(ha.states[entity_id].attributes["temperature"])


async def _turn(
    ha: FakeHomeAssistant, entity_id: str, to: float, by: Source = Source.PHYSICAL
) -> None:
    state = ha.states[entity_id]
    await ha.simulate(entity_id, state.state, {**state.attributes, "temperature": to}, by=by)


@pytest.mark.parametrize("by", [Source.PHYSICAL, Source.PERSON])
async def test_a_thermostat_turned_on_the_wall_stays_until_the_next_moment(
    tmp_path: Path, by: Source
) -> None:
    """All day, and not only four hours – then the house sleeps, and it is over."""
    hm, clock, ha = await _house(at(10, 9), tmp_path)
    await _turn(ha, "climate.living", 23.0, by)
    await run_until(hm, clock, at(10, 18), step=300)
    assert _is(ha, "climate.living") == 23.0
    await ha.simulate("binary_sensor.living", "off")
    await ha.simulate("binary_sensor.bed", "on")
    await _turn(ha, "climate.bed", 18.5, by)
    await run_until(hm, clock, at(11, 3), step=120)
    assert hm.world is not None and hm.world.modes.mode == "sleep"
    assert _is(ha, "climate.living") < 20  # the house sleeps: the evening's choice is over
    assert _is(ha, "climate.bed") == 18.5  # in the bedroom it is the choice for the night
    await hm.stop()


async def test_away_ends_it_too(tmp_path: Path) -> None:
    hm, clock, ha = await _house(at(10, 9), tmp_path)
    assert hm.gate is not None
    await _turn(ha, "climate.living", 23.0)
    await run_until(hm, clock, clock.now() + timedelta(minutes=2))
    assert "climate.living" in hm.gate.state.people_win_until
    await ha.simulate("binary_sensor.living", "off")
    await ha.simulate("person.resident_1", "not_home")
    await run_until(hm, clock, clock.now() + timedelta(minutes=40))
    assert "climate.living" not in hm.gate.state.people_win_until
    await hm.stop()


async def test_a_thermostats_own_echo_and_program_are_nobodys_hand(tmp_path: Path) -> None:
    """HouseMind's own change told a little later, the old value once more, and the week
    program in the thermostat: from the third day on it is known."""
    hm, clock, ha = await _house(at(10, 8), tmp_path)
    assert hm.gate is not None
    hands = hm.gate.state.people_win_until
    state = ha.states["climate.living"]
    hm._hc_sent["climate.living"] = ("temperature", 21.0, clock.now())
    hm._hc_before["climate.living"] = (19.0, clock.now())
    await clock.advance(20)
    await ha.simulate("climate.living", "heat", {**state.attributes, "temperature": 18.9})
    await clock.advance(200)
    await ha.simulate("climate.living", "heat", {**state.attributes, "temperature": 21.0})
    assert "climate.living" not in hands
    held = []
    for day in (11, 12, 13, 14):
        hands.pop("climate.living", None)
        await run_until(hm, clock, at(day, 6, 28), step=900)
        await _turn(ha, "climate.living", 17.0, Source.HOUSEMIND)
        await run_until(hm, clock, at(day, 6, 30))
        await _turn(ha, "climate.living", 22.5)
        held.append("climate.living" in hands)
        await run_until(hm, clock, at(day, 12), step=900)
    assert held == [True, True, False, False]
    await hm.stop()


# -- a part's limit and pause hold for every kind of device (E4.3, E4.33; P1-10) ---------------

SWITCHES = {"living": "Woonkamer", "bath": "Badkamer", "store": "Berging"}
MIXED = [
    ("light.living", "living", "Lamp woonkamer", "off", None, DIM),
    ("binary_sensor.living", "living", "Beweging woonkamer", "off", "motion", None),
    ("switch.store", "store", "Lamp berging", "off", None, None),
    ("binary_sensor.store", "store", "Beweging berging", "off", "motion", None),
    ("fan.bath", "bath", "Ventilator badkamer", "off", None, None),
    ("sensor.bath", "bath", "Vocht badkamer", "50", "humidity", {"unit_of_measurement": "%"}),
    ("binary_sensor.bath", "bath", "Beweging badkamer", "off", "motion", None),
]


async def _evening(hm: HouseMind, clock: SimulatedClock, ha: FakeHomeAssistant) -> dict[str, str]:
    """Someone in every room, and steam in the bathroom: what does HouseMind do?"""
    for room in SWITCHES:
        await ha.simulate(f"binary_sensor.{room}", "on")
    await ha.simulate("sensor.bath", "80")
    await run_until(hm, clock, clock.now() + timedelta(seconds=90), step=30)
    return {e: ha.states[e].state for e in ("light.living", "switch.store", "fan.bath")}


async def _mixed(data: Path) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    clock = SimulatedClock(at(10, 20))
    ha = make(clock, SWITCHES, MIXED)
    hm = await begin(ha, clock, data)
    assert await hm.answer_knowledge("entity:switch.store:role", True, "light")
    for pair in (("light_on_entry", "store"), ("ventilate_humidity", "bath")):
        assert hm.learning is not None
        hm.learning.steps[pair] = Step.AUTONOMOUS
    await hm.tick()
    return hm, clock, ha


@pytest.mark.parametrize("how", ["observe", "propose", "pause", "voice", "nothing"])
async def test_a_part_kept_back_is_kept_back_whatever_its_devices(tmp_path: Path, how: str) -> None:
    """A lamp on a switch belongs to Verlichting and a fan to Lucht: Observeren, Voorstellen and
    Pauze hold for them as for a lamp. On 0.4.58 both went on."""
    hm, clock, ha = await _mixed(tmp_path)
    if how in ("observe", "propose"):
        await hm.set_parts({"lighting": how, "air": how}, "demo-user-1", True)
    elif how == "pause":
        await hm.pause_part("lighting", 60, "demo-user-1")
        await hm.pause_part("air", 60, "demo-user-1")
        rows = await hm.db.fetchall("SELECT part FROM part_changes")
        assert [r["part"] for r in rows] == ["pause.light", "pause.air"]  # once each
    elif how == "voice":
        await hm.talk("pauzeer de verlichting", "nl", 3, "demo-user-1")
        await hm.talk("pauzeer de ventilatie", "nl", 3, "demo-user-1")
        assert hm.paused_until() is None  # not the whole house
    did = await _evening(hm, clock, ha)
    assert set(did.values()) == ({"on"} if how == "nothing" else {"off"})
    if how == "propose":
        rows = await hm.db.fetchall("SELECT entity_id FROM proposals")
        assert {"switch.store", "fan.bath"} <= {r["entity_id"] for r in rows}  # it asks
    await hm.stop()


async def test_smoke_goes_past_a_part_kept_back(tmp_path: Path) -> None:
    """An emergency is no part (E9.7): with everything on Observeren the lamps still go on."""
    clock = SimulatedClock(at(10, 23))
    smoke = ("binary_sensor.smoke", "living", "Rookmelder", "off", "smoke", None)
    ha = make(clock, SWITCHES, [*MIXED, smoke])
    hm = await begin(ha, clock, tmp_path)
    await hm.set_parts(dict.fromkeys(("lighting", "air", "climate"), "observe"), "u", True)
    await ha.simulate("binary_sensor.smoke", "on")
    await hm.settled()
    assert ha.states["light.living"].state == "on"
    await hm.stop()


async def test_a_valve_that_feels_an_open_window_teaches_nothing(tmp_path: Path) -> None:
    """A radiator valve turns itself down while the window is open, and back. HouseMind leaves it
    alone meanwhile, and does not take 12 degrees for a wish: one airing on Tuesday made the
    room 18 instead of 20.5 on Wednesday (review of 0.5.0). What people set in Home Assistant it
    learns."""
    hm, clock, ha = await _house(at(10, 9), tmp_path)
    assert hm.learning is not None
    before = _is(ha, "climate.living")

    def learned() -> bool:
        stats = hm.learning.values  # type: ignore[union-attr]
        return any(key[0] == "heat_on_presence" and key[1] == "living" for key in stats)

    await _turn(ha, "climate.living", 12.0)
    await run_until(hm, clock, clock.now() + timedelta(minutes=15))
    assert _is(ha, "climate.living") == 12.0  # it stays the valve's own
    await _turn(ha, "climate.living", before)
    await run_until(hm, clock, clock.now() + timedelta(minutes=15))
    assert not learned()
    await _turn(ha, "climate.living", 21.0, Source.PERSON)
    await run_until(hm, clock, clock.now() + timedelta(minutes=5))
    assert learned()
    await hm.stop()
