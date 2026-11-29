"""Energie shows the home batteries and the car, and never steers them (E8.4, E8.17, E8.20,
E8.21), asked for in the real house: "Ik snap dat de wens en eis niets hadden gezegd over de
thuisbatterij en de auto, maar dat is iets wat ik juist wel wil zien."

Nu en vandaag has a box for each battery, with how full it is, and one for the car; Vandaag
what went into and out of them; the day clock how full the battery is; the chart them as
measured before now – after now not, with "zonder batterij en auto" beside it. There is still
nothing to steer them with."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server.views import energy

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 11, 25, 11, 0, tzinfo=UTC)
WITHOUT = {
    "nl": "zonder batterij en auto",
    "en": "without battery and car",
    "de": "ohne Batterie und Auto",
    "fr": "sans batterie ni voiture",
}


async def _measured(tmp_path: Path, lang: str) -> tuple[HouseMind, SimulatedClock]:
    """The demo house "extended" in this language, after three quarters of an hour with sun,
    a home battery that gives to the house and a car that charges – the counters counting
    along, as Home Assistant's do."""
    clock = SimulatedClock(T0)
    house = load_demo_house("extended", clock, lang)
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    assert hm.energy is not None
    setup = hm.energy.setup
    # Home Assistant has two home batteries, a charge point and a car.
    assert len(setup.batteries) == 2 and setup.chargers and setup.car_soc
    ha = house.ha
    counted = {
        "sensor.grid_import": 0.0,
        "sensor.solar_energy": 0.0,
        "sensor.home_battery_out": 0.0,
    }
    for _ in range(9):  # three quarters of an hour
        await ha.simulate("sensor.solar_power", "2000")
        await ha.simulate("sensor.grid_power", "4000")
        await ha.simulate("sensor.home_battery_power", "-800")  # the battery gives to the house
        await ha.simulate("sensor.charge_point_power", "3700")  # the car charges
        for entity_id, watts in zip(counted, (4000, 2000, 800), strict=True):
            counted[entity_id] += watts * 5 / 60 / 1000
            await ha.simulate(entity_id, f"{counted[entity_id]:.4f}")
        await clock.advance(300)
        await hm.tick()
    await hm.settled()
    return hm, clock


async def test_the_battery_and_the_car_are_in_the_sum(tmp_path: Path) -> None:
    """The 800 W the battery gives come in, the 3.7 kW of the car go out, and the house is the
    rest – not the car inside the house as well (E8.21)."""
    hm, clock = await _measured(tmp_path, "nl")
    assert hm.energy is not None
    today = await hm.energy.today(clock.now())
    assert today["battery_out_kwh"] > 0 and today["car_kwh"] > 0
    view = await energy(hm, "nl", 3)
    assert view is not None
    live = view["live"]
    assert (live["solar"], live["grid"], live["house"]) == (2000, 4000, 3100)
    assert live["sum"] == {"in": 6800, "out": 6800, "gap": 0}
    await hm.stop()


@pytest.mark.parametrize("lang", ["nl", "en", "de", "fr"])
async def test_energy_shows_each_battery_and_the_car(tmp_path: Path, lang: str) -> None:
    """On every level and in every language: a box per battery with how full it is, the car
    with how full it is and that it charges, Vandaag with them, the day clock with the battery,
    the chart with them before now and without them after now – said beside it."""
    hm, _ = await _measured(tmp_path, lang)
    for level in (2, 3, 4):
        view = await energy(hm, lang, level)
        assert view is not None
        live = view["live"]
        assert [(b["pct"], b["watts"]) for b in live["batteries"]] == [(64, -800), (55, None)]
        assert all(b["name"] for b in live["batteries"])  # two: each by its own name
        assert live["cars"] == [{"name": None, "watts": 3700, "plugged": True, "pct": 55}]
        assert {"battery_in_kwh", "battery_out_kwh", "car_kwh", "house_kwh"} <= set(view["today"])
        assert view["clock"]["soc"] == 60  # how full the batteries are, together
        assert "managed" not in view  # nothing here steers them
        if level >= 3:
            past = [p for p in view["chart"] if p["past"]]
            ahead = [p for p in view["chart"] if not p["past"]]
            assert any(p["battery"] < 0 for p in past) and any(p["car"] > 0 for p in past)
            assert all("battery" not in p and "car" not in p for p in ahead)
            assert view["without"] == WITHOUT[lang]
            assert {b["row"] for b in view["blocks"]} <= {
                "boiler",
                "heat_pump",
                "export",
                "appliance",
            }
    # Showing is all: none of their controls is something the plan may steer (E8.4).
    assert hm.energy is not None
    steerable = set(hm.energy.setup.controllable())
    assert not {e for e in steerable if "battery" in e or "charge" in e}
    await hm.stop()
