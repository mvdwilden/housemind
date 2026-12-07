"""The light goes on for who comes in (E5.1), from the user's side. In a real house the garage
stayed dark although its card said "Ik doe de lampen in de garage aan zodra iemand binnenkomt":
the light there only counted where an automation did it, and a resident had put that one out. And
the living room stayed dark all evening after an automation put on the lamps behind the
television: one lamp on was "people chose their light". Each test fails without the change; what
it checks is its docstring."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind, Paths
from housemind.world.house_mode import HouseMode
from tests.helpers import wait_seconds as _wait
from tests.test_automations import EVENING, ROOT
from tests.test_light_on_entry import CEILING, _home
from tests.test_presence_at_start import LIVING, READING

ENTRY = "light_on_entry"


async def _living(tmp_path: Path, before: dict[str, Any]) -> tuple[HouseMind, SimulatedClock, Any]:
    """The living room, where HouseMind does the light itself and an automation the reading
    lamp (a lamp behind the television, on with the film)."""
    hm, clock, ha = await _home(tmp_path, before)
    assert hm.learning is not None and hm.gate is not None
    hm.learning.steps[(ENTRY, "living")] = Step.AUTONOMOUS
    hm.gate.state.other_system.add(READING)
    return hm, clock, ha


async def test_the_light_goes_on_in_a_garage(tmp_path: Path) -> None:
    """A garage is a room like any other: on Autonomous its lamp goes on when someone walks in,
    without an automation that does it too."""
    clock = SimulatedClock(EVENING)
    house = load_demo_house("extended", clock, "nl")
    ha = house.ha
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set(house.pet_areas))
    await hm.start(autorun=False)
    await hm.set_house_setting("consent_learning", True)
    assert hm.world is not None and hm.learning is not None
    hm.world.modes.mode = HouseMode.HOME
    assert hm.area_roles["garage"] == "garage"
    hm.learning.steps[(ENTRY, "garage")] = Step.AUTONOMOUS
    assert ha.states["light.garage"].state == "off"
    await ha.simulate("binary_sensor.garage_motion", "on")
    await _wait(hm, clock, 10)
    assert ha.states["light.garage"].state == "on"
    await hm.stop()


async def test_a_lamp_of_an_automation_does_not_keep_the_room_dark(tmp_path: Path) -> None:
    """The lamp behind the television is on for a film, an hour later someone comes in: the
    room's own light goes on, and the lamp of the automation stays as it is."""
    hm, clock, ha = await _living(tmp_path, {READING: ("on", {})})
    await _wait(hm, clock, 5 * 60)
    assert ha.states[CEILING].state == "off"
    await ha.simulate(LIVING, "on")
    await _wait(hm, clock, 10)
    assert ha.states[CEILING].state == "on"
    assert ha.states[READING].state == "on"
    await hm.stop()


async def test_light_for_this_moment_is_still_the_light(tmp_path: Path) -> None:
    """A lamp that only just went on is the light of this moment, also when an automation put
    it on: HouseMind adds nothing."""
    hm, clock, ha = await _living(tmp_path, {})
    await _wait(hm, clock, 5 * 60)
    await ha.simulate(READING, "on")
    await ha.simulate(LIVING, "on")
    await _wait(hm, clock, 30)
    assert ha.states[CEILING].state == "off"
    await hm.stop()


async def test_a_lamp_people_put_on_still_counts(tmp_path: Path) -> None:
    """The same lamp without an automation: people chose their light, HouseMind adds none."""
    hm, clock, ha = await _living(tmp_path, {READING: ("on", {})})
    assert hm.gate is not None
    hm.gate.state.other_system.discard(READING)
    await _wait(hm, clock, 5 * 60)
    await ha.simulate(LIVING, "on")
    await _wait(hm, clock, 30)
    assert ha.states[CEILING].state == "off"
    await hm.stop()
