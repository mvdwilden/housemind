"""The light at night (B-508). The administrator (30-11-2026): "vannacht zag ik weer dat de hal
beneden volle bak aanging, verlichting op 100%, terwijl ik juist wil dat 's nachts, als er
beweging is, dat hij op gedimd staat". While the house sleeps a lamp HouseMind puts on is never
brighter than its own Gedimd; in the night while people are up, its light is what was learned of
the night – never the average of the day; and coming into a hall it is never so dim that you
cannot see. Each test fails without the change; what it checks is its docstring."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, State
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind
from housemind.world.house_mode import HouseMode
from tests.test_groups import DIMMABLE, _house

HALL = "light.hall"


def _dimmable_hall(ha: Any, clock: SimulatedClock) -> None:
    """The family house's hall, with a lamp that dims."""
    ha.model.entities[HALL] = Entity(
        HALL,
        "r-hall",
        "Hall",
        area_id="hall",
        capabilities={"supported_color_modes": ["brightness"]},
    )
    ha.states[HALL] = State(HALL, "off", dict(DIMMABLE), clock.now())


def _pct(ha: Any) -> int | None:
    state = ha.states[HALL]
    if state.state != "on":
        return None
    brightness = state.attributes.get("brightness")
    return round(brightness * 100 / 255) if isinstance(brightness, int | float) else None


async def _at(hm: HouseMind, clock: SimulatedClock, when: datetime) -> None:
    await clock.advance((when - clock.now()).total_seconds())
    await hm.tick()


async def test_while_the_house_sleeps_the_night_light_is_gedimd(tmp_path: Path) -> None:
    """Someone turned the hall up to full at night before: HouseMind learned 100% for its night
    light. While the house sleeps it still puts the hall on at its Gedimd, 15%."""
    hm, ha, clock = await _house(tmp_path, _dimmable_hall)
    assert hm.learning is not None and hm.world is not None
    hm.learning.steps[("night_light", "hall")] = Step.AUTONOMOUS
    hm.learning.values[("night_light", "hall", "*", "brightness_pct")] = (100.0, 6.0, clock.now())
    await _at(hm, clock, datetime(2026, 10, 20, 2, 0, tzinfo=UTC))  # 04:00 in Amsterdam
    hm.world.modes.mode = HouseMode.SLEEP
    hm.world.modes.since = clock.now() - timedelta(hours=4)
    hm.world.modes.manual = True
    await ha.simulate("binary_sensor.hall_motion", "on")
    assert _pct(ha) == 15, ha.states[HALL]
    await hm.stop()


async def test_the_night_never_takes_the_days_average(tmp_path: Path) -> None:
    """Up at 02:00 – the house awake: HouseMind learned 100% for the hall over the whole day,
    but nothing of the night. Coming in, the hall gets the night's start value, Gedimd."""
    hm, ha, clock = await _house(tmp_path, _dimmable_hall)
    assert hm.learning is not None and hm.world is not None
    hm.learning.steps[("light_on_entry", "hall")] = Step.AUTONOMOUS
    hm.learning.values[("light_on_entry", "hall", "*", "brightness_pct")] = (
        100.0,
        6.0,
        clock.now(),
    )
    await _at(hm, clock, datetime(2026, 10, 20, 0, 0, tzinfo=UTC))  # 02:00 in Amsterdam
    hm.world.modes.mode = HouseMode.HOME
    hm.world.modes.manual = True
    await ha.simulate("binary_sensor.hall_motion", "on")
    assert _pct(ha) == 15, ha.states[HALL]
    await hm.stop()


async def test_a_hall_is_never_too_dim_to_see(tmp_path: Path) -> None:
    """In the evening people once dimmed the hall to 3%: coming in, HouseMind gives the hall at
    least its Gedimd (15%), so you can see where you walk."""
    hm, ha, clock = await _house(tmp_path, _dimmable_hall)
    assert hm.learning is not None and hm.world is not None
    hm.learning.steps[("light_on_entry", "hall")] = Step.AUTONOMOUS
    hm.learning.values[("light_on_entry", "hall", "*", "brightness_pct")] = (3.0, 6.0, clock.now())
    hm.world.modes.mode = HouseMode.HOME
    hm.world.modes.manual = True
    await ha.simulate("binary_sensor.hall_motion", "on")
    assert _pct(ha) == 15, ha.states[HALL]
    await hm.stop()
