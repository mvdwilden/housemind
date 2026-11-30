"""More people than phones (B-508). The administrator (30-11-2026): "Het systeem zegt ook hele
tijd: één persoon thuis, terwijl er meerdere personen in een huis rondlopen. Waarom pikken de
sensoren niet op dat er meerdere mensen zijn?" Home Assistant knew one person. Now, when
presence sensors in two rooms each see someone at the same time for a few minutes – or a
camera sees a person in another room – the line says "minstens 2 mensen thuis". Someone walking
from one room into the next is no second person. Each test fails without the change; what it
checks is its docstring."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, State
from housemind.runtime import HouseMind
from housemind.server import views
from tests.test_groups import _house


def _bedrooms(ha: Any, clock: SimulatedClock) -> None:
    """A presence sensor in each bedroom; Home Assistant has only one resident at home."""
    for area in ("bedroom", "bedroom_child"):
        sensor = f"binary_sensor.{area}_presence"
        ha.model.entities[sensor] = Entity(
            sensor, f"r-{sensor}", sensor, area_id=area, device_class="occupancy"
        )
        ha.states[sensor] = State(sensor, "off", {}, clock.now())
    for person in ("person.resident_2", "person.resident_3"):
        ha.states[person] = State(person, "not_home", {}, clock.now())


async def _minutes(hm: HouseMind, clock: SimulatedClock, minutes: int) -> None:
    for _ in range(minutes):
        await clock.advance(60)
        await hm.tick()


async def test_two_rooms_seen_at_once_are_two_people(tmp_path: Path) -> None:
    """Someone in each bedroom, for a few minutes at the same time: "minstens 2 mensen thuis",
    while Home Assistant says one. When one of them leaves, it is one again."""
    hm, ha, clock = await _house(tmp_path, _bedrooms)
    assert "1 persoon thuis" in await views.status_line(hm, "nl", 3)
    await ha.simulate("binary_sensor.bedroom_presence", "on")
    await ha.simulate("binary_sensor.bedroom_child_presence", "on")
    await _minutes(hm, clock, 4)
    line = await views.status_line(hm, "nl", 3)
    assert "minstens 2 mensen thuis" in line, line
    assert "at least 2 people home" in await views.status_line(hm, "en", 3)
    await ha.simulate("binary_sensor.bedroom_child_presence", "off")
    await _minutes(hm, clock, 1)
    assert "1 persoon thuis" in await views.status_line(hm, "nl", 3)
    await hm.stop()


async def test_walking_from_one_room_to_the_next_is_one_person(tmp_path: Path) -> None:
    """One person walks from the bedroom into the child's room: the bedroom's sensor still sees
    them for a minute. That is no second person."""
    hm, ha, clock = await _house(tmp_path, _bedrooms)
    await ha.simulate("binary_sensor.bedroom_presence", "on")
    await _minutes(hm, clock, 5)
    await ha.simulate("binary_sensor.bedroom_child_presence", "on")
    await _minutes(hm, clock, 1)
    await ha.simulate("binary_sensor.bedroom_presence", "off")
    await _minutes(hm, clock, 4)
    assert "1 persoon thuis" in await views.status_line(hm, "nl", 3)
    await hm.stop()
