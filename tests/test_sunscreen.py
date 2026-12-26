"""The sunscreen outside (E6.5, E6.7, design 166): out against the heat, always in at wind and
rain. A summer day from the side of the people in the house, and everything that can go wrong with
a cloth in a storm."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.proposals import Answer
from housemind.core.model import Source
from housemind.ha.adapter import ActionResult
from housemind.runtime import HouseMind, Paths
from housemind.safety import gate
from housemind.safety.gate import ActionRequest, Layer
from housemind.server.views import house_knowledge
from housemind.world.house_mode import HouseMode
from tests.shade_house import ADMIN, CALM, NOON, ROOT, SCREEN, House, sensor, summer

OPEN, SHUT = "open_cover", "close_cover"


async def out(tmp_path: Path, **kwargs: Any) -> House:
    """A summer day on which HouseMind just let the screen out."""
    house = await summer(tmp_path, **kwargs)
    await house.run(10)
    assert house.state() == ("closed" if kwargs.get("closed_is_in") is False else "open")
    return house


def reasons(house: House) -> list[str]:
    thoughts = [t for t in house.hm.status.thoughts if t.request.entity_id == SCREEN]
    return [str(t.request.facts.get("variant")) for t in thoughts if t.executed]


def asks(
    house: House, layer: Layer, action: str, data: Any = None, skill: str | None = None
) -> ActionRequest:
    return ActionRequest(
        layer,
        SCREEN,
        action,
        dict(data or {}),
        area_id="garden",
        skill=skill,
        created_at=house.clock.now(),
    )


async def test_a_summer_day(tmp_path: Path) -> None:
    """Too warm and sunny: out, once. Half an hour after the sun is gone: in."""
    house = await out(tmp_path)
    assert house.calls() == [OPEN]
    await house.run(60)
    assert house.calls() == [OPEN]
    await house.weather("cloudy")
    await house.run(25)
    assert house.state() == "open"
    await house.run(10)
    assert house.calls() == [OPEN, SHUT] and reasons(house)[-1] == "sun"
    await house.hm.stop()


async def test_a_gust_at_four(tmp_path: Path) -> None:
    """Hard wind: in at once, not at the next round; out again only after half an hour of calm."""
    house = await out(tmp_path)
    await house.weather(wind_speed=20.0, wind_gust_speed=46.0)
    await house.run(1)
    assert house.state() == "closed" and reasons(house)[-1] == "wind"
    await house.weather()
    await house.run(20)
    assert house.state() == "closed"
    await house.run(60)
    assert house.state() == "open"
    await house.hm.stop()


@pytest.mark.parametrize(
    ("weather", "attributes", "why"),
    [
        ("sunny", {"wind_speed": 30.0}, "wind"),
        ("sunny", {"wind_gust_speed": 41.0}, "wind"),
        ("sunny", {"wind_speed": 55.0}, "storm"),
        ("rainy", {}, "wet"),
        ("snowy", {}, "wet"),
        ("hail", {}, "wet"),
        ("lightning", {}, "wet"),
        ("lightning-rainy", {}, "wet"),
        ("pouring", {}, "wet"),
    ],
)
async def test_every_bad_weather(
    tmp_path: Path, weather: str, attributes: dict[str, float], why: str
) -> None:
    house = await out(tmp_path)
    await house.weather(weather, **attributes)
    await house.run(2)
    assert house.state() == "closed" and reasons(house)[-1] == why
    await house.hm.stop()


@pytest.mark.parametrize(
    ("unit", "hard"),
    [("m/s", 8.2), ("mph", 18.2), ("kn", 15.8), ("ft/s", 26.6), ("Beaufort", 5.0), ("km/h", 29.1)],
)
async def test_a_wind_sensor_in_any_unit(tmp_path: Path, unit: str, hard: float) -> None:
    """The house's own sensor, whatever it measures in: force 5 is force 5."""
    wind = "sensor.weather_station"
    house = await out(tmp_path, prepare=sensor(wind, "Windsnelheid", "1", "wind_speed", unit))
    await house.ha.simulate(wind, str(round(hard * 0.6, 1)))
    await house.run(5)
    assert house.state() == "open"
    await house.ha.simulate(wind, str(hard))
    await house.run(1)
    assert house.state() == "closed"
    await house.hm.stop()


async def test_a_rain_sensor_goes_before_a_sunny_forecast(tmp_path: Path) -> None:
    drops = "binary_sensor.rain"
    house = await out(tmp_path, prepare=sensor(drops, "Regensensor", "off", "moisture", None))
    await house.ha.simulate(drops, "on")
    await house.run(1)
    assert house.state() == "closed" and reasons(house)[-1] == "wet"
    await house.hm.stop()


async def test_nobody_knows_how_hard_it_blows(tmp_path: Path) -> None:
    """Never out without it; and out already, then in after an hour of not knowing."""
    house = await out(tmp_path)
    await house.ha.simulate("weather.home", "unavailable")
    house.ha.states["weather.home"].attributes.clear()
    assert house.hm.world is not None
    await house.run(25)
    assert house.state() == "open"
    await house.run(60)
    assert house.state() == "closed"
    count = len(house.calls())
    await house.run(180, step=300)
    assert len(house.calls()) == count
    await house.hm.stop()


async def test_the_question_comes_first(tmp_path: Path) -> None:
    """Which way is in differs per motor: until somebody says so it does not move, and a yes on
    an old question does not either."""
    house = await summer(tmp_path, closed_is_in=None)
    await house.run(30)
    assert house.calls() == []
    finding = house.hm.knowledge.get("entity", SCREEN, "rolled_up")
    assert finding is not None and finding.status == "suggested"
    for lang in ("nl", "en", "de", "fr"):
        key, params = house.hm._question(finding)
        assert "Home Assistant" in house.hm.languages.text(lang, key, **params)
        row = next(r for r in house_knowledge(house.hm, lang)["rows"] if r["id"] == finding.key)
        assert row["what"] and row["why"] and not row["note"], lang
    request = asks(house, Layer.PLANNER, "cover.open_cover", skill="sunscreen")
    assert house.hm.gate is not None
    decision = await house.hm.gate.submit(request)
    assert decision.reason == "screen_side"
    assert house.calls() == []
    await house.hm.answer_knowledge(finding.key, True)
    await house.run(8)
    assert house.state() == "open"
    await house.hm.stop()


async def test_the_other_way_round(tmp_path: Path) -> None:
    """A motor that calls it closed when it is out: close is out, open is in."""
    house = await out(tmp_path, closed_is_in=False)
    assert house.calls() == [SHUT]
    await house.weather("rainy")
    await house.run(1)
    assert house.calls() == [SHUT, OPEN]
    await house.hm.stop()


async def test_a_hand_in_the_rain(tmp_path: Path) -> None:
    """Somebody lets it out in the rain: half an hour theirs, then in. In a storm: at once."""
    house = await summer(tmp_path, warm=20.0)
    await house.weather("rainy")
    await house.run(5)
    await house.hand("open")
    await house.run(25)
    assert house.state() == "open"
    await house.run(10)
    assert house.state() == "closed"
    await house.hand("open")
    await house.weather("rainy", wind_speed=60.0)
    await house.run(1)
    assert house.state() == "closed"
    await house.hm.stop()


async def test_a_person_let_it_out_on_a_fine_day(tmp_path: Path) -> None:
    """Theirs: HouseMind does not bring it in for a cloud or a cool evening. For wind it does."""
    house = await summer(tmp_path, warm=20.0)
    await house.hand("open")
    await house.weather("cloudy", temperature=16)
    await house.run(120, step=300)
    assert house.calls() == []
    await house.weather("cloudy", wind_speed=33.0)
    await house.run(1)
    assert house.state() == "closed"
    await house.hm.stop()


async def test_a_person_brings_it_in(tmp_path: Path) -> None:
    """In again by hand: people win, so it stays in for the rest of this part of the day."""
    house = await out(tmp_path)
    await house.run(15)
    await house.hand("closed")
    await house.run(90, step=120)
    assert house.state() == "closed"
    await house.hm.stop()


async def test_the_house_goes_to_sleep(tmp_path: Path) -> None:
    """Every screen in, also one that people let out; let out after that it stays."""
    house = await summer(tmp_path, warm=20.0)
    await house.hand("open")
    await house.run(5)
    house.mode(HouseMode.SLEEP)
    await house.run(2)
    assert house.state() == "closed" and reasons(house)[-1] == "night"
    await house.hand("open")
    await house.run(60, step=120)
    assert house.state() == "open"
    await house.hm.stop()


async def test_rain_on_its_way(tmp_path: Path) -> None:
    """The forecast says rain or hard wind within the hour: not out, and what is out goes in."""
    house = await out(tmp_path)
    at = house.clock.now()
    house.ha.hourly["weather.home"] = [
        {"datetime": (at + timedelta(hours=n)).isoformat(), "condition": c, **CALM}
        for n, c in enumerate(("sunny", "sunny", "rainy", "rainy", "sunny"))
    ]
    house.hm._hourly = None
    await house.run(30)
    assert house.state() == "open"
    await house.run(45)
    assert house.state() == "closed" and reasons(house)[-1] == "soon"
    await house.hm.stop()


async def test_cool_again(tmp_path: Path) -> None:
    house = await out(tmp_path)
    await house.warm(22.5)
    await house.run(5)
    assert house.state() == "open"  # half a degree under: not yet
    await house.warm(21.9)
    await house.run(2)
    assert house.state() == "closed" and reasons(house)[-1] == "cool"
    await house.hm.stop()


@pytest.mark.parametrize(
    ("name", "local_hour_utc", "goes"),
    [
        ("Screen zuid", 11, True),
        ("Screen noord", 11, False),
        ("Awning east side", 6, True),
        ("Awning east side", 15, False),
        ("Markise Westseite", 15, True),
        ("Store ouest", 7, False),
    ],
)
async def test_the_side_of_the_house(
    tmp_path: Path, name: str, local_hour_utc: int, goes: bool
) -> None:
    """A side in the name: only the sun on that side counts."""

    def called(ha: Any) -> None:
        ha.model.entities[SCREEN] = replace(ha.model.entities[SCREEN], name=name)

    at = NOON.replace(hour=local_hour_utc, minute=0)
    house = await summer(tmp_path, at=at, prepare=called)
    await house.run(15)
    assert (house.state() == "open") is goes
    await house.hm.stop()


async def test_no_more_than_four_times(tmp_path: Path) -> None:
    """A day of showers: not in and out all day."""
    house = await summer(tmp_path, at=NOON.replace(hour=7))
    for _ in range(7):
        await house.weather()
        await house.run(62, step=120)
        await house.weather("rainy")
        await house.run(4)
        assert house.state() == "closed"
    assert house.calls().count(OPEN) <= 4
    await house.hm.stop()


# -- what must never hold it back -------------------------------------------------------------


async def test_in_while_paused_and_with_its_part_off(tmp_path: Path) -> None:
    """What HouseMind let out it brings in, whatever is off."""
    house = await out(tmp_path)
    await house.hm.pause(0, ADMIN)
    await house.weather(wind_speed=35.0)
    await house.run(1)
    assert house.state() == "closed"
    await house.hm.stop()


async def test_in_after_going_a_step_back(tmp_path: Path) -> None:
    """Out on Autonomous, then set back to Observe: in the wind it still comes in."""
    house = await out(tmp_path)
    await house.hm.set_admin_step("sunscreen@garden", "observe", ADMIN)
    await house.weather(wind_speed=35.0)
    await house.run(1)
    assert house.state() == "closed"
    count = len(house.calls())
    await house.weather()
    await house.run(120, step=300)
    assert len(house.calls()) == count  # and on Observe it does not go out again
    await house.hm.stop()


async def test_a_restart_in_the_storm(tmp_path: Path) -> None:
    """HouseMind starts anew while it storms: it knows the screen is its own and brings it in."""
    house = await out(tmp_path)
    await house.run(5)
    await house.hm.stop()
    await house.weather(wind_speed=52.0)
    hm = HouseMind(house.clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    again = House(hm, house.clock, house.ha)
    assert hm.skills is not None and hm.skills._shade.own(SCREEN)
    await again.run(2)
    assert again.state() == "closed"
    await hm.stop()


async def test_the_gate_holds_it_in(tmp_path: Path) -> None:
    """Whatever wants it out – a proposal of the AI, an old yes –: not in hard wind."""
    house = await summer(tmp_path, warm=20.0)
    for weather, attributes, why in (
        ("sunny", {"wind_speed": 31.0}, "screen_wind"),
        ("rainy", {}, "screen_wet"),
    ):
        await house.weather(weather, **attributes)
        for action, data in (
            ("cover.open_cover", {}),
            ("cover.set_cover_position", {"position": 40}),
        ):
            request = asks(house, Layer.AI, action, data)
            decision = await house.hm.consider(request)
            assert decision is None or not decision.executed
            if decision is not None:
                assert decision.reason in (why, "ai_waits", "propose") or not decision.executed
            assert house.hm._screen_waits(request) == why
    assert house.calls() == []
    await house.hm.stop()


async def test_a_motor_that_does_not_listen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Still out five minutes into the storm: one important message; gone when it is in."""
    house = await out(tmp_path)
    calls = house.ha.call_action
    said: list[str] = []

    async def deaf(action: str, entity_id: str, data: Any = None) -> ActionResult:
        if entity_id == SCREEN:
            said.append(action)
            return ActionResult(ok=True)
        return await calls(action, entity_id, data)

    monkeypatch.setattr(house.ha, "call_action", deaf)
    monkeypatch.setattr(gate, "ANSWER_S", 0.05)
    await house.weather(wind_speed=45.0)
    await house.run(3)
    assert not [t for t in house.hm._raised if t.startswith("sunscreen:")]
    await house.run(5)
    assert f"sunscreen:{SCREEN}" in house.hm._raised
    assert len(said) >= 2  # it was asked again
    monkeypatch.setattr(house.ha, "call_action", calls)
    await house.hand("closed")
    await house.run(2)
    assert f"sunscreen:{SCREEN}" not in house.hm._raised
    await house.hm.stop()


async def test_a_person_asks_for_it_in_the_wind(tmp_path: Path) -> None:
    """Their own order goes, as at the switch on the wall."""
    house = await summer(tmp_path, warm=20.0)
    await house.weather(wind_speed=31.0)
    await house.hm.talk("doe het zonnescherm open", "nl", 3, ADMIN)
    await house.hm.settled()
    assert house.state() == "open"
    await house.hm.stop()


async def test_not_in_winter(tmp_path: Path) -> None:
    """Warm inside from the stove, bright sun and four degrees outside: the sun may come in."""
    house = await summer(tmp_path)
    await house.weather(temperature=4)
    await house.run(30)
    assert house.calls() == []
    await house.hm.stop()


async def test_on_propose_it_asks_and_then_brings_it_in_itself(tmp_path: Path) -> None:
    house = await summer(tmp_path, step="propose")
    await house.run(10)
    waiting = [p for p in await house.hm.proposals.open(house.clock.now()) if p.entity_id == SCREEN]
    assert len(waiting) == 1 and house.calls() == []
    await house.hm.answer(waiting[0].id, Answer.DO, ADMIN)
    await house.run(5)
    assert house.state() == "open"
    await house.weather("rainy")
    await house.run(1)
    assert house.state() == "closed"
    await house.hm.stop()


async def test_what_people_do_with_it_says_nothing_about_the_curtains(tmp_path: Path) -> None:
    """Rolled in at dusk and out in the morning: neither the moment the curtains close, nor the
    one they open, is learned from that. The curtain itself does teach it."""

    def dusk(house: House) -> dict[Any, Any]:
        values = house.hm.learning.values if house.hm.learning is not None else {}
        return {k: v for k, v in values.items() if k[3] == "sun_elevation"}

    evening = NOON.replace(hour=19, minute=50)  # just before the sun goes down
    house = await summer(tmp_path, at=evening, step=None)
    house.hm.learning_allowed = True
    before = dict(dusk(house))
    await house.hand("open")
    await house.run(5)
    await house.hand("closed")
    await house.run(5)
    assert dusk(house) == before
    await house.hand("closed", "cover.living_curtain")
    await house.run(5)
    assert set(dusk(house)) - set(before)


async def test_nor_what_they_did_with_it_last_week(tmp_path: Path) -> None:
    """The same for the days Home Assistant kept, read after the yes to learning (E4.14)."""

    def days(ha: Any) -> None:
        for back in range(1, 6):
            dusk = NOON.replace(hour=19, minute=50) - timedelta(days=back)
            for entity_id in (SCREEN, "cover.living_curtain"):
                ha.record(entity_id, "open", dusk.replace(hour=9), {"current_position": 100})
                ha.record(entity_id, "closed", dusk, {"current_position": 0}, Source.PERSON)

    house = await summer(tmp_path, step=None, prepare=days)
    await house.hm.set_house_setting("consent_learning", True)
    assert house.hm._history_task is not None and house.hm.learning is not None
    await house.hm._history_task
    learned = {k[1] for k in house.hm.learning.values if k[0] == "covers_close_dark"}
    assert learned == {"living"}  # the curtain's room, not the garden
