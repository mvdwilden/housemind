"""What an update must not change in ordinary life (review of 0.5.0 beside 0.4.58): a room keeps
its kind, and the dog that walks about at night gets no light in the living room."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from housemind.core.clock import SimulatedClock
from housemind.core.model import Area, Source
from housemind.i18n.catalog import load_languages
from housemind.knowledge.area_roles import area_role, role_words
from housemind.world.house_mode import HouseMode
from tests.own_house import DIM, ROOT, at, begin, make, run_until

ROOMS = {"living": "Woonkamer", "hall": "Hal", "scullery": "Bijkeuken"}
THINGS = [
    ("light.living", "living", "Lamp woonkamer", "off", None, DIM),
    ("light.hall", "hall", "Lamp hal", "off", None, DIM),
    ("light.scullery", "scullery", "Lamp bijkeuken", "off", None, DIM),
    ("binary_sensor.living", "living", "Beweging woonkamer", "off", "motion", None),
    ("binary_sensor.hall", "hall", "Beweging hal", "off", "motion", None),
    ("binary_sensor.scullery", "scullery", "Beweging bijkeuken", "off", "motion", None),
]


async def test_a_room_keeps_its_kind_until_its_name_changes(tmp_path: Path) -> None:
    """0.4.58 took a "Bijkeuken" for a kitchen. That it now knows better is no reason for another
    temperature and another wait before the light goes off, from one day to the next."""
    clock = SimulatedClock(at(10, 9))
    ha = make(clock, ROOMS, THINGS)
    hm = await begin(ha, clock, tmp_path)
    assert hm.area_roles["scullery"] == "utility"  # a new house: what the name says
    await hm.db.execute("UPDATE areas SET role = 'kitchen' WHERE area_id = 'scullery'")
    await hm.db.execute("UPDATE areas SET role = 'other' WHERE area_id = 'hall'")
    await hm._load_area_roles()
    assert hm.area_roles["scullery"] == "kitchen"  # as it was in this house
    assert hm.area_roles["hall"] == "hall"  # it was not known before: now it is
    ha.model.areas["scullery"] = hm.model.areas["scullery"] = Area("scullery", "Wasruimte")
    await hm._load_area_roles()
    assert hm.area_roles["scullery"] == "utility"  # another name: looked at again
    await hm.stop()


def test_a_barn_is_no_child_s_bedroom() -> None:
    """ "Barn" is a child in Sweden and a shed in England."""
    words = role_words(load_languages([ROOT / "knowledge" / "languages"]))
    assert area_role(Area("barn", "Barn"), words) != "child_bedroom"
    assert area_role(Area("a", "Barnrum"), words) == "child_bedroom"
    assert area_role(Area("b", "Barnesoverom"), words) == "child_bedroom"


@pytest.mark.parametrize(("pets", "lit"), [(("living",), False), ((), True)])
async def test_the_dog_gets_no_light_in_the_living_room_at_night(
    tmp_path: Path, pets: tuple[str, ...], lit: bool
) -> None:
    """Someone walks through the hall at night, and a minute later the dog stirs in the living
    room: dark. In a house without pets it is a person there: Gedimd."""
    clock = SimulatedClock(at(10, 21))
    ha = make(clock, ROOMS, THINGS)
    ha.states["sun.sun"] = ha.states["light.hall"].__class__(
        "sun.sun", "below_horizon", {"elevation": -30.0}, clock.now()
    )
    hm = await begin(ha, clock, tmp_path, pets=pets)
    await run_until(hm, clock, at(11, 3), step=120)
    assert hm.world is not None and hm.world.modes.mode is HouseMode.SLEEP
    await ha.simulate("binary_sensor.hall", "on")
    await hm.settled()
    assert ha.states["light.hall"].state == "on"  # the night light there, pets or not
    await run_until(hm, clock, clock.now() + timedelta(seconds=50), step=10)
    await ha.simulate("binary_sensor.living", "on")
    await run_until(hm, clock, clock.now() + timedelta(seconds=20), step=5)
    assert (ha.states["light.living"].state == "on") is lit
    if not lit:  # a hand there is a person: whatever they do next, HouseMind helps
        await ha.simulate("light.living", "on", by=Source.PERSON)
        assert ha.states["light.living"].state == "on"
    await hm.stop()
