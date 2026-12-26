"""Curtains against the heat (E6.6, E6.7, design 166.5): shut in a warm, empty room with the sun on
it, open again for whoever comes in – before any lamp goes on –, and never against people."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from housemind.brain.when import When
from housemind.core.model import Source, State
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind, Paths
from housemind.world.house_mode import HouseMode
from tests.shade_house import ADMIN, CURTAIN, NOON, ROOT, SHUTTER, House, summer

PRESENCE = "binary_sensor.living_presence"
ROOMS = ("covers_shade@living", "covers_shade@bedroom")


async def shut(tmp_path: Path, **kwargs: Any) -> House:
    house = await summer(tmp_path, rooms=ROOMS, **kwargs)
    await house.run(20)
    assert house.state(CURTAIN) == "closed"
    return house


def lamps_on(house: House, area_id: str = "living") -> list[str]:
    found = house.ha.model.in_area(area_id)
    lamps = [e.entity_id for e in found if e.entity_id.startswith("light.")]
    return [e for e in lamps if house.state(e) == "on"]


async def test_an_empty_warm_room(tmp_path: Path) -> None:
    """Shut once; open again half an hour after the sun is gone."""
    house = await shut(tmp_path)
    assert house.calls(CURTAIN) == ["close_cover"]
    await house.run(60)
    assert house.calls(CURTAIN) == ["close_cover"]
    await house.weather("cloudy")
    await house.run(35)
    assert house.state(CURTAIN) == "open"
    await house.hm.stop()


async def test_not_while_somebody_is_there(tmp_path: Path) -> None:
    house = await summer(tmp_path, rooms=ROOMS)
    await house.ha.simulate(PRESENCE, "on")
    await house.run(60)
    assert house.calls(CURTAIN) == []
    await house.ha.simulate(PRESENCE, "off")
    await house.run(10)
    assert house.calls(CURTAIN) == []  # a quarter of an hour empty first
    await house.run(12)
    assert house.state(CURTAIN) == "closed"
    await house.hm.stop()


async def test_who_comes_in_gets_daylight_and_no_lamp(tmp_path: Path) -> None:
    """The curtains open for them; the lamps stay off, for outside it is broad daylight."""
    house = await shut(tmp_path)
    await house.ha.simulate("sensor.living_light_level", "3")  # dark behind the curtains
    await house.hm.set_admin_step("light_on_entry@living", "autonomous", ADMIN)
    await house.run(10)
    assert house.hm.world is not None
    assert house.hm.world.snapshot(house.clock.now()).dark["living"]
    await house.ha.simulate(PRESENCE, "on")
    await house.hm.settled()
    await house.run(1)
    assert house.state(CURTAIN) == "open"
    assert not lamps_on(house)
    await house.run(3)  # they are open and it is still dark in there: then the light after all
    assert lamps_on(house)
    await house.hm.stop()


async def test_a_bedroom_stays_shut_for_who_comes_in(tmp_path: Path) -> None:
    """Whoever lies down there on a hot day wants it dark; it opens when the sun is gone and
    nobody was seen there for three hours."""
    house = await summer(tmp_path, rooms=ROOMS)
    await house.warm(24.0, "climate.bedroom")
    await house.run(20)
    assert house.state(SHUTTER) == "closed"
    await house.ha.simulate("binary_sensor.bedroom_motion", "on")
    await house.run(20)
    assert house.state(SHUTTER) == "closed"
    await house.ha.simulate("binary_sensor.bedroom_motion", "off")
    await house.weather("cloudy")
    await house.run(35)
    assert house.state(SHUTTER) == "closed"
    await house.run(150, step=300)
    assert house.state(SHUTTER) == "open"
    await house.hm.stop()


async def test_opened_by_hand_stays_open(tmp_path: Path) -> None:
    house = await shut(tmp_path)
    await house.run(10)
    await house.hand("open", CURTAIN)
    await house.run(180, step=120)
    assert house.state(CURTAIN) == "open"
    assert house.calls(CURTAIN) == ["close_cover"]
    await house.hm.stop()


async def test_closed_by_hand_stays_closed(tmp_path: Path) -> None:
    """Only what HouseMind shut itself opens again."""
    house = await summer(tmp_path, rooms=ROOMS, warm=20.0)
    await house.hand("closed", CURTAIN)
    await house.run(5)
    await house.ha.simulate(PRESENCE, "on")
    await house.run(30)
    await house.weather("cloudy")
    await house.run(60, step=120)
    assert house.state(CURTAIN) == "closed" and house.calls(CURTAIN) == []
    await house.hm.stop()


@pytest.mark.parametrize(
    ("weather", "warm"), [({"temperature": 12}, 25.0), ({}, 21.5), ({"temperature": 27}, 22.9)]
)
async def test_the_sun_may_come_in(tmp_path: Path, weather: dict[str, int], warm: float) -> None:
    """Cold outside, or not too warm inside: open."""
    house = await summer(tmp_path, rooms=ROOMS, warm=warm)
    await house.weather(**weather)
    await house.run(40)
    assert house.calls(CURTAIN) == []
    await house.hm.stop()


@pytest.mark.parametrize(("out", "times"), [(True, 2), (False, 1)], ids=["out", "home"])
async def test_no_motor_again_and_again(tmp_path: Path, out: bool, times: int) -> None:
    """In and out all day: at most twice, and only the first time while people are home – once it
    opened for somebody, it stays open for them."""
    house = await summer(tmp_path, at=NOON.replace(hour=7), rooms=ROOMS)
    for _ in range(5):
        await house.ha.simulate(PRESENCE, "off")
        await house.leave(out)
        await house.run(84, step=120)
        await house.leave(False)
        await house.ha.simulate(PRESENCE, "on")
        await house.run(4)
        assert house.state(CURTAIN) == "open"
    assert house.calls(CURTAIN).count("close_cover") == times
    await house.hm.stop()


async def test_not_open_again_just_before_the_evening(tmp_path: Path) -> None:
    """The sun goes behind the houses an hour before dark: nobody there, so they stay shut. And
    who comes in when it is nearly dark gets the lamp, not five minutes of daylight."""
    house = await shut(tmp_path, at=NOON.replace(hour=17))
    await house.hm.set_admin_step("covers_close_dark@living", "autonomous", ADMIN)
    await house.leave()
    await house.run(165, step=300)  # 21:45 in Amsterdam: the sun is nearly down, not yet dark
    assert house.state(CURTAIN) == "closed" and not lamps_on(house)
    await house.leave(False)
    await house.ha.simulate(PRESENCE, "on")
    await house.run(4)
    assert house.state(CURTAIN) == "closed"
    assert house.calls(CURTAIN) == ["close_cover"]
    assert house.hm.skills is not None  # and the lamp waits for no curtain
    assert not house.hm.skills._shade.makes_dark("living", None, house.clock.now())
    await house.hm.stop()


async def test_half_open_becomes_half_open(tmp_path: Path) -> None:
    def half(ha: Any) -> None:
        was = ha.states[CURTAIN]
        attributes = {**was.attributes, "current_position": 40}
        ha.states[CURTAIN] = State(CURTAIN, "open", attributes, was.last_changed)

    house = await shut(tmp_path, prepare=half)
    await house.run(5)
    await house.weather("cloudy")
    await house.run(35)
    assert house.ha.states[CURTAIN].attributes["current_position"] == 40
    await house.hm.stop()


async def test_over_a_restart(tmp_path: Path) -> None:
    """HouseMind starts anew with the curtains shut: it still opens them for whoever comes."""
    house = await shut(tmp_path)
    await house.run(5)
    await house.hm.stop()
    hm = HouseMind(house.clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    again = House(hm, house.clock, house.ha)
    again.mode(HouseMode.HOME)
    await again.run(5)
    await again.ha.simulate(PRESENCE, "on")
    await again.run(1)
    assert again.state(CURTAIN) == "open"
    await hm.stop()


async def test_the_evening_takes_over(tmp_path: Path) -> None:
    """Dark while they are still shut: then they are the evening's, and stay shut."""
    house = await shut(tmp_path, at=NOON.replace(hour=16))
    await house.hm.set_admin_step("covers_close_dark@living", "autonomous", ADMIN)
    await house.leave()
    await house.run(330, step=300)  # the sun goes down after ten
    assert house.hm.skills is not None
    assert house.state(CURTAIN) == "closed" and house.calls(CURTAIN) == ["close_cover"]
    assert not house.hm.skills._shade.own(CURTAIN)
    await house.hm.stop()


async def test_paused_it_stays(tmp_path: Path) -> None:
    """A pause is a pause: unlike a sunscreen in a storm, curtains can wait."""
    house = await shut(tmp_path)
    await house.hm.pause(0, ADMIN)
    await house.weather("cloudy")
    await house.run(45)
    assert house.state(CURTAIN) == "closed"
    await house.hm.stop()


async def test_an_automation_moves_them(tmp_path: Path) -> None:
    """Then they are no longer HouseMind's to open."""
    house = await shut(tmp_path)
    await house.run(5)
    await house.hand("open", CURTAIN, by=Source.AUTOMATION)
    await house.run(3)
    await house.hand("closed", CURTAIN, by=Source.AUTOMATION)
    await house.ha.simulate(PRESENCE, "on")
    await house.run(5)
    assert house.calls(CURTAIN) == ["close_cover"]
    await house.hm.stop()


async def test_the_cards_say_it(tmp_path: Path) -> None:
    """In every language and on every step, with nothing left to fill in."""
    house = await summer(tmp_path, closed_is_in=None, rooms=ROOMS)
    for lang in ("nl", "en", "de", "fr"):
        when = When(house.hm, lang)
        for skill, area in (
            ("covers_shade", "living"),
            ("covers_shade", "bedroom"),
            ("sunscreen", "garden"),
        ):
            for step in (Step.OBSERVE, Step.PROPOSE, Step.AUTONOMOUS):
                row = when.row(skill, area, step, 4)
                assert "{" not in row["when"] + row["whenDetail"], (lang, skill, row)
                assert "when." not in row["when"] + row["whenDetail"], (lang, skill, row)
    await house.hm.stop()
