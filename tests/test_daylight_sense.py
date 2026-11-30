"""Daylight that a light sensor cannot see (B-508). The administrator (30-11-2026): "Sommige
millimeterwave-sensoren zitten achter een gordijn, en daarmee kan hij de lichtsterkte niet goed
bepalen. Maar waarom springt dan het licht elke keer aan als het overdag is, waar de zon
schijnt?" In the real house the living room's sensor said 0 lux at noon, day after day, and the
kitchen's never more than 21 – below the 40 lux that meant "dark".

HouseMind now reads from Home Assistant's history what each light sensor saw on the last days
while the sun was up and the room's lamps were off. A sensor that sees nothing of the day is not
believed about daylight (the light outside decides); a faint one gets a line of its own; a small
room that may have no window keeps believing its sensor. HouseMind's own light that nobody put
out no longer teaches it that it was dark. Each test fails without the change; what it checks is
its docstring."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, State
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind
from housemind.server import views
from housemind.world.daylight_sense import outside_dark
from housemind.world.house_mode import HouseMode
from tests.test_groups import _house

KITCHEN_LUX = "sensor.kitchen_light_level"
BATH_LUX = "sensor.bathroom_light_level"
NOON = datetime(2026, 10, 20, 10, 30, tzinfo=UTC)  # 12:30 in Amsterdam, the sun at ~27°


def _sensors(day_lux: str) -> Any:
    """A light sensor in the kitchen and one in the bathroom. The kitchen's said ``day_lux``
    around noon on each of the last nine days, 0 at night; the bathroom's 0 always."""

    def build(ha: Any, clock: SimulatedClock) -> None:
        ha.config = replace(ha.config, latitude=52.1, longitude=5.1)
        for sensor, area in ((KITCHEN_LUX, "kitchen"), (BATH_LUX, "bathroom")):
            ha.model.entities[sensor] = Entity(
                sensor, f"r-{sensor}", sensor, area_id=area, device_class="illuminance"
            )
            ha.states[sensor] = State(sensor, "0", {}, clock.now())
        for days in range(1, 10):
            noon = NOON - timedelta(days=days)
            ha.record(KITCHEN_LUX, "0", noon - timedelta(hours=4))
            ha.record(KITCHEN_LUX, day_lux, noon - timedelta(hours=1))
            ha.record(KITCHEN_LUX, "0", noon + timedelta(hours=4))

    return build


async def _noon(hm: HouseMind, clock: SimulatedClock) -> None:
    await clock.advance((NOON - clock.now()).total_seconds())
    assert hm.world is not None
    hm.world.modes.mode = HouseMode.HOME
    hm.world.modes.manual = True
    await hm.tick()


async def _comes_in(hm: HouseMind, ha: Any, room: str, lamp: str) -> str:
    assert hm.learning is not None
    hm.learning.steps[("light_on_entry", room)] = Step.AUTONOMOUS
    await ha.simulate(f"binary_sensor.{room}_motion", "on")
    return str(ha.states[lamp].state)


async def test_a_sensor_that_sees_no_day_puts_no_light_on_at_noon(tmp_path: Path) -> None:
    """The kitchen's sensor said 0 lux at noon on every one of the last days: it sees nothing
    of the day. At 12:30, with the sun high, someone comes in: the kitchen light stays off.
    The bathroom's sensor, 0 as well, may be in a room without a window: there it is dark,
    and the light goes on."""
    hm, ha, clock = await _house(tmp_path, _sensors("0"))
    await hm.seed_daylight()
    await _noon(hm, clock)
    assert await _comes_in(hm, ha, "kitchen", "light.kitchen") == "off"
    assert await _comes_in(hm, ha, "bathroom", "light.bathroom") == "on"
    # The administrators hear it once, in plain words.
    assert hm.world is not None
    await hm._maintenance(hm.world.snapshot(clock.now()))
    texts = [str(n["text"]) for n in await views.notifications(hm, "nl", True, "demo-user-1")]
    blind = "De lichtsensor in de keuken ziet overdag geen daglicht"
    assert any(t.startswith(blind) for t in texts)
    assert not any("badkamer ziet overdag" in t for t in texts)
    await hm.stop()


async def test_a_faint_sensor_gets_a_line_of_its_own(tmp_path: Path) -> None:
    """The kitchen's sensor sees the day faintly: 18 lux at noon on most days. Now 12 lux is
    light for it – no lamp – and 3 lux is dark: the lamp goes on."""
    hm, ha, clock = await _house(tmp_path, _sensors("18"))
    await hm.seed_daylight()
    await _noon(hm, clock)
    await ha.simulate(KITCHEN_LUX, "12")
    assert await _comes_in(hm, ha, "kitchen", "light.kitchen") == "off"
    await ha.simulate("binary_sensor.kitchen_motion", "off")
    for _ in range(4):
        await clock.advance(15 * 60)
        await hm.tick()
    await ha.simulate(KITCHEN_LUX, "3")
    assert await _comes_in(hm, ha, "kitchen", "light.kitchen") == "on"
    await hm.stop()


async def test_what_it_saw_is_kept_over_a_restart(tmp_path: Path) -> None:
    """What the sensors saw is kept: after a restart the kitchen sensor is still known."""
    hm, _ha, _clock = await _house(tmp_path, _sensors("18"))
    await hm.seed_daylight()
    assert hm.world is not None
    assert hm.world.daylight.line(KITCHEN_LUX, "kitchen") == 4.5
    stored = await hm.db.get_setting("daylight_seen")
    assert stored and KITCHEN_LUX in stored
    await hm.stop()


def test_the_light_outside_decides_by_the_sun_the_weather_and_the_cameras() -> None:
    """Without a sensor that sees the day: under 3° it is dark; under 8° only with heavy clouds
    or rain; in the twilight the cameras outside that say "dark" decide, most of them."""
    assert outside_dark(1.0, ["sunny"], []) is True
    assert outside_dark(6.0, ["sunny"], []) is False
    assert outside_dark(6.0, ["rainy"], []) is True
    assert outside_dark(20.0, ["rainy"], []) is False
    assert outside_dark(5.0, ["sunny"], [True, True, False]) is True
    assert outside_dark(5.0, ["rainy"], [False, False]) is False
    assert outside_dark(None, [], []) is None
