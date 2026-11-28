"""Energie shows the sun, the grid and the house – never the home battery or the car (E8.4,
E8.17, E8.20, E11.52), also in a house whose Home Assistant has both. What Home Assistant
measures of them still counts in the house's own use; it is only not on the screen."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server.views import energy

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 11, 25, 11, 0, tzinfo=UTC)
# The words for them on the screen, per language: none may stand anywhere on Energie.
WORDS = {
    "nl": [r"batterij", r"\bauto\b", r"laadpaal"],
    "en": [r"batter(y|ies)", r"\bcars?\b", r"charge point"],
    "de": [r"batterie", r"\bautos?\b", r"ladestation"],
    "fr": [r"batterie", r"\bvoitures?\b", r"borne"],
}
# The devices of the home batteries, the charge point and the car in the demo house "extended".
DEVICES = ("device.home_battery", "device.attic_battery", "device.charger", "device.car")


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


def _texts(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [t for v in value.values() for t in _texts(v)]
    if isinstance(value, list):
        return [t for v in value for t in _texts(v)]
    return [value] if isinstance(value, str) else []


async def _measured(tmp_path: Path, lang: str) -> tuple[HouseMind, SimulatedClock]:
    """The demo house "extended" in this language, after three quarters of an hour with sun,
    a home battery that gives to the house and a car that charges."""
    clock = SimulatedClock(T0)
    house = load_demo_house("extended", clock, lang)
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    assert hm.energy is not None
    setup = hm.energy.setup
    # Home Assistant has two home batteries, a charge point and a car.
    assert len(setup.batteries) == 2 and setup.charger_power and setup.car_soc
    ha = house.ha
    await ha.simulate("sensor.solar_power", "2000")
    await ha.simulate("sensor.grid_power", "300")
    await ha.simulate("sensor.home_battery_power", "-800")  # the battery gives to the house
    await ha.simulate("sensor.charge_point_power", "3700")  # the car charges
    for _ in range(9):  # three quarters of an hour
        await clock.advance(300)
        await hm.tick()
    await hm.settled()
    return hm, clock


async def test_the_battery_and_the_car_still_count_in_the_house(tmp_path: Path) -> None:
    """Read, never shown (E8.4): the 800 W the battery gives are in the house's use, and today
    still knows what went out of the battery and into the car."""
    hm, clock = await _measured(tmp_path, "nl")
    assert hm.energy is not None
    today = await hm.energy.today(clock.now())
    assert today["battery_out_kwh"] > 0 and today["car_kwh"] > 0
    view = await energy(hm, "nl", 3)
    assert view is not None and view["live"] == {"solar": 2000, "grid": 300, "house": 3100}
    await hm.stop()


@pytest.mark.parametrize("lang", ["nl", "en", "de", "fr"])
async def test_energy_never_shows_the_battery_or_the_car(tmp_path: Path, lang: str) -> None:
    """On every level and in every language: no battery or car in Nu en vandaag, Vandaag, the
    day clock, the chart, the tips or the biggest users – not by key, word or device name."""
    hm, _ = await _measured(tmp_path, lang)
    words = [re.compile(w, re.IGNORECASE) for w in WORDS[lang]]
    names = [hm.model.devices[d].name.lower() for d in DEVICES]
    for level in (2, 3, 4):
        view = await energy(hm, lang, level)
        assert view is not None
        assert set(view["live"]) == {"solar", "grid", "house"}
        assert set(view["today"]) <= {"import_kwh", "export_kwh", "solar_kwh"}
        assert view["clock"] is not None and "soc" not in view["clock"]
        if level >= 3:
            assert any(p["past"] for p in view["chart"])  # what was measured today
        # What Home Assistant has ("has") is not on the screen; everything else is.
        shown = {k: v for k, v in view.items() if k != "has"}
        keys = {k.lower() for k in _keys(shown)}
        assert not {k for k in keys if "batter" in k or "car" in k or k in ("soc", "managed")}
        for text in _texts(shown):
            assert not any(w.search(text) for w in words), (level, text)
            assert not any(name in text.lower() for name in names), (level, text)
    # Not as a tip either (E11.52): the tips Energie can give name neither.
    for tip in ("sun_spare", "negative"):
        text = hm.languages.text(lang, f"energy.tip.{tip}", start="12:00", end="14:00", price="€")
        assert not any(w.search(text) for w in words), text
    await hm.stop()
