"""The expected sun in every time zone (E8.1, audit P3-01): Home Assistant's forecast begins its
hours at a whole hour of the house's clock, and that is half past in UTC in India."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from housemind.energy.solar import watts_at
from housemind.energy.solar_margin import SolarMargin
from tests.energy_houses import Sensor, build

Q = timedelta(minutes=15)
PREFS = {
    "energy_sources": [
        {"type": "grid", "stat_energy_from": "sensor.meter_import"},
        {"type": "solar", "stat_energy_from": "sensor.sun", "config_entry_solar_forecast": ["x"]},
    ]
}
SENSORS = [
    Sensor("sensor.meter_import", "meter", "import", "energy", "kWh"),
    Sensor("sensor.sun", "roof", "sun", "energy", "kWh"),
]


@pytest.mark.parametrize(
    "zone", ["Europe/Amsterdam", "Asia/Kolkata", "Australia/Adelaide", "Asia/Kathmandu"]
)
async def test_the_sun_is_expected_in_every_time_zone(tmp_path: Path, zone: str) -> None:
    house = await build(tmp_path, {"meter": "Meter", "roof": "Roof"}, SENSORS, PREFS)
    energy = house.hm.energy
    assert energy is not None and house.hm.world is not None
    energy.time_zone = zone
    here = ZoneInfo(zone)
    day = house.clock.now().astimezone(here).date() + timedelta(days=1)
    energy.solar = {
        datetime(day.year, day.month, day.day, h, tzinfo=here): 3000.0 if h == 12 else 0.0
        for h in range(24)
    }
    slots = energy.forecast(house.hm.world.states, house.clock.now())
    noon = [s for s in slots if s.start.astimezone(here).strftime("%d %H") == f"{day.day:02} 12"]
    assert len(noon) == 4 and all(s.solar_w == 3000.0 for s in noon)
    around = [s.solar_w for s in slots if s not in noon and s.start.astimezone(here).date() == day]
    assert around and not any(around)
    await house.hm.stop()


def test_a_forecast_per_half_hour_and_what_it_does_not_say() -> None:
    start = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
    half = {start: 400.0, start + 2 * Q: 600.0}
    assert watts_at(half, [start, start + Q, start + 2 * Q, start + 5 * Q]) == [
        800.0, 800.0, 600.0, 600.0,
    ]  # fmt: skip
    assert watts_at(half, [start - Q, start + 6 * Q]) == [None, None]
    assert watts_at({}, [start]) == [None]


async def test_the_margin_of_the_sun_is_learned_there_too(tmp_path: Path) -> None:
    house = await build(tmp_path, {"meter": "Meter", "roof": "Roof"}, SENSORS, PREFS)
    assert house.hm.db is not None
    margin = SolarMargin(house.hm.db)
    here = ZoneInfo("Asia/Kolkata")
    forecast = {datetime(2026, 6, 1, h, tzinfo=here): 2000.0 for h in range(8, 16)}
    start = datetime(2026, 6, 1, 4, 0, tzinfo=UTC)
    for q in range(4):
        await margin.quarter(start + q * Q, 0.4, forecast)
    assert margin.hours == {start.isoformat(): (2000.0, 1600.0)}
    await house.hm.stop()
