"""One choice of the weather source (E10.11, E11.54, audit P3-15): with more than one, the drawn
house and the wall tablet show the one the morning briefing tells – the first whose forecast
agrees with itself – all day long, not the first by name. Each test fails without it; what it
checks is its docstring."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from housemind.runtime import HouseMind
from housemind.server import living_house as lh
from tests.test_briefing import TZ, start, wake_up

RADAR = "weather.a_radar"  # the first by name: "pouring" every day, with 0 mm


def _day(condition: str, amount: float, day: str = "2026-10-19") -> list[dict[str, Any]]:
    return [
        {
            "datetime": f"{day}T12:00:00+00:00",
            "condition": condition,
            "temperature": 12,
            "templow": 7,
            "precipitation": amount,
        }
    ]


async def _two(tmp_path: Path, hour: int) -> tuple[HouseMind, Any, Any]:
    hm, clock, ha = await start(datetime(2026, 10, 19, hour, 0, tzinfo=TZ), tmp_path)
    ha.forecasts[RADAR] = _day("pouring", 0)
    ha.forecasts["weather.home"] = _day("cloudy", 0)
    await ha.simulate(RADAR, "pouring", {"temperature": 6})
    hm._last_review = None  # the round of every quarter of an hour, now
    return hm, clock, ha


def _shown(hm: HouseMind) -> tuple[str | None, str | None]:
    view = lh.living_house(hm, "nl")
    assert view is not None
    return view["weather"], view["weatherText"]


async def test_the_drawing_shows_the_weather_the_briefing_tells(tmp_path: Path) -> None:
    """In the afternoon, long after the briefing, or right after a restart: the house on the
    screen is cloudy and 9 degrees, not in the pouring rain – and the screens hear it."""
    hm, _, _ = await _two(tmp_path, 15)
    told: list[str | None] = []

    async def heard() -> None:
        told.append(_shown(hm)[0])

    hm.on_update(heard)
    await hm.tick()
    await hm.settled()
    assert _shown(hm) == ("cloudy", "9 °C, bewolkt")
    assert told[-1] == "cloudy"
    await hm.stop()


async def test_the_briefing_and_the_drawing_say_the_same(tmp_path: Path) -> None:
    """In the morning Vesta says cloudy, and that is what the drawing shows."""
    hm, clock, ha = await _two(tmp_path, 6)
    await wake_up(hm, clock, ha)
    await hm.settled()
    assert "bewolkt" in ha.spoken[0][1]
    assert _shown(hm)[0] == "cloudy"
    await hm.stop()


async def test_a_choice_changes_with_the_day_and_not_with_the_connection(tmp_path: Path) -> None:
    """The next day the first source agrees with itself: real rain, with millimetres. Then that
    one. No source answers for a while: the choice stays. The chosen one says nothing now: the
    other one, rather than no weather at all."""
    hm, clock, ha = await _two(tmp_path, 15)

    async def later(hours: float) -> None:
        await clock.advance(hours * 3600)
        await hm.tick()
        await hm.settled()

    await later(0.5)
    assert _shown(hm)[0] == "cloudy"
    ha.forecasts = {}
    await later(1)
    assert _shown(hm)[0] == "cloudy"
    ha.forecasts = {
        RADAR: _day("pouring", 14.5, "2026-10-20"),
        "weather.home": _day("cloudy", 0, "2026-10-20"),
    }
    await later(12)
    assert _shown(hm)[0] == "pouring"
    await ha.simulate(RADAR, "unavailable")
    assert _shown(hm)[0] == "cloudy"
    await hm.stop()


async def test_one_source_asks_for_nothing_extra(tmp_path: Path) -> None:
    """Almost every house has one weather source, and some have none: nothing to choose, so
    HouseMind asks for no forecast because of the drawing."""
    hm, clock, ha = await start(datetime(2026, 10, 19, 15, 0, tzinfo=TZ), tmp_path)
    asked: list[str] = []
    really = ha.daily_forecast

    async def counted(entity_id: str) -> Any:
        asked.append(entity_id)
        return await really(entity_id)

    ha.daily_forecast = counted  # type: ignore[method-assign]
    for _ in range(3):
        await clock.advance(1800)
        await hm.tick()
        await hm.settled()
    assert asked == [] and _shown(hm)[0] == "cloudy"
    assert hm.world is not None
    del hm.world.states["weather.home"]
    assert _shown(hm) == (None, None)
    await hm.stop()


async def test_everything_goes_by_the_same_weather(tmp_path: Path) -> None:
    """The first source by name says "pouring" every day, with no rain at all. The robot mower
    never went out, the energy plan counted with its 6 degrees, and an open window in the dry
    gave a word about the rain (audit of 0.4.58, round 2)."""
    from housemind.brain import rain
    from housemind.world.weather import WET, weather_now

    hm, _, _ = await _two(tmp_path, 15)
    await hm.tick()
    await hm.settled()
    assert hm.world is not None and hm.energy is not None and hm.household is not None
    states = hm.world.states
    assert hm.household.weather_source == hm.energy.weather_source == "weather.home"
    seen = weather_now(states, hm.household.weather_source)
    assert seen is not None and seen.state not in WET
    assert hm.energy.outdoor(states) == 9.4
    assert not rain.raining_now(states, hm._briefing_weather) and rain.raining_now(states)
    await hm.stop()
