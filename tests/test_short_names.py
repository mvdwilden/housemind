"""A device's name without its room, for the window that chooses per room in Huisinstellingen
(the administrator, 30-11-2026: "Badkamer - Douche Lamp 1 · Badkamer" said the room twice). Only
the room's own name from Home Assistant comes off, at the start or the end – in any house, in any
language. Each test fails without the change; what it checks is its docstring."""

from __future__ import annotations

from pathlib import Path

from housemind.brain import security
from housemind.brain.security import short_name
from housemind.core.model import Entity, State
from tests.test_cameras import EVENING, start


def test_the_room_comes_off_the_start_or_the_end_of_a_name() -> None:
    """The room at the start or the end, with a dash, colon or space between, comes off; a word
    that only begins like the room, or a name that is only the room, stays."""
    assert short_name("Badkamer - Douche Lamp 1", "Badkamer") == "Douche Lamp 1"
    assert short_name("Gordijnen - Muziekkamer", "Muziekkamer") == "Gordijnen"
    assert short_name("Hal Boven - Lamp 2", "Hal boven") == "Lamp 2"
    assert short_name("Living room: ceiling", "Living room") == "Ceiling"
    assert short_name("Lampe Wohnzimmer", "Wohnzimmer") == "Lampe"
    assert short_name("Keukenlamp", "Keuken") == "Keukenlamp"
    assert short_name("Keuken", "Keuken") == "Keuken"
    assert short_name("Kapstok links", "Hal beneden") == "Kapstok links"
    assert short_name("Lamp", "") == "Lamp"


async def test_huisinstellingen_gets_each_lamp_without_its_room(tmp_path: Path) -> None:
    """The lamps to choose for the alarm come with their room and their name without it."""
    hm, clock, ha = await start(tmp_path, {1: 4}, at=EVENING)
    lamp = "light.garage_one"
    colour = {"supported_color_modes": ["hs"]}
    hm.model.entities[lamp] = Entity(
        lamp, "r-g1", "Garage - Lamp 1", area_id="garage", capabilities=colour
    )
    ha.states[lamp] = State(lamp, "off", colour, clock.now())
    found = next(x for x in security.settings_view(hm, "nl")["signalLamps"] if x["id"] == lamp)
    assert (found["name"], found["short"], found["area"]) == ("Garage - Lamp 1", "Lamp 1", "Garage")
    await hm.stop()
