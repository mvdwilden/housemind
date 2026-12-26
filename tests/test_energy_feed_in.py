"""What a kWh given back earns (E8.3, audit P2-11): what the house's own energy settings in Home
Assistant say goes first, the country's rules are for a house that says nothing; and money
earned is shown as earned. And no cheapest moment where every hour costs the same (P3-02)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, HouseModel, State
from housemind.energy.model import Slot
from housemind.energy.prices import QUARTER
from housemind.energy.tips import cheapest_block
from housemind.ha.adapter import HAConfig
from housemind.ha.fake import FakeHomeAssistant
from housemind.runtime import HouseMind, Paths
from housemind.server import views

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)  # netting in the Netherlands until 31 December
LATER = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)
IN, OUT, BUY, SELL = "sensor.meter_in", "sensor.meter_out", "sensor.buy", "sensor.sell"


async def house(
    tmp_path: Path, sources: list[dict[str, Any]], now: datetime = T0, country: str = "NL"
) -> tuple[HouseMind, FakeHomeAssistant, SimulatedClock]:
    clock = SimulatedClock(now)
    model = HouseModel()
    units = {IN: "kWh", OUT: "kWh", BUY: "EUR/kWh", SELL: "EUR/kWh"}
    for i, (entity_id, unit) in enumerate(units.items()):
        kind = "energy" if unit == "kWh" else None
        model.entities[entity_id] = Entity(
            entity_id, f"r-{i}", entity_id, device_class=kind, unit=unit
        )
    values = {IN: "100", OUT: "50", BUY: "0.30", SELL: "0.08"}
    states = {
        e: State(e, values[e], {"unit_of_measurement": unit}, now) for e, unit in units.items()
    }
    config = HAConfig(version="2026.11.0", language="nl", country=country)
    ha = FakeHomeAssistant(clock, model, states, config, energy={"energy_sources": sources})
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    return hm, ha, clock


def grid(**more: Any) -> dict[str, Any]:
    return {"type": "grid", "stat_energy_from": IN, "stat_energy_to": OUT, **more}


OLD = {  # as Home Assistant kept it before: a list per direction
    "type": "grid",
    "flow_from": [{"stat_energy_from": IN, "number_energy_price": 0.30}],
    "flow_to": [{"stat_energy_to": OUT, "number_energy_price": 0.05}],
}


@pytest.mark.parametrize(
    ("source", "now", "earns"),
    [
        (grid(number_energy_price=0.30, number_energy_price_export=0.05), T0, 0.05),
        (OLD, T0, 0.05),
        (grid(entity_energy_price=BUY, entity_energy_price_export=SELL), T0, 0.08),
        (grid(entity_energy_price=BUY, number_energy_price_export=0.0), LATER, 0.0),
        # The same price for both: netted, and afterwards what the settings say.
        (grid(entity_energy_price=BUY, entity_energy_price_export=BUY), T0, 0.30),
        (grid(entity_energy_price=BUY, entity_energy_price_export=BUY), LATER, 0.30),
        # A house that says nothing: the country's rules, as before.
        (grid(entity_energy_price=BUY), T0, 0.30),
        (grid(entity_energy_price=BUY), LATER, 0.30 / 1.21 - 0.09161),
    ],
)
async def test_what_giving_back_earns(
    tmp_path: Path, source: dict[str, Any], now: datetime, earns: float
) -> None:
    hm, ha, clock = await house(tmp_path, [source], now)
    energy = hm.energy
    assert energy is not None and hm.world is not None
    slots = energy.forecast(hm.world.states, clock.now())
    assert {round(s.buy or 0, 3) for s in slots} == {0.3}
    assert all(s.sell == pytest.approx(earns) for s in slots)
    # And on the bill of the quarter: 1 kWh taken, 4 kWh given back.
    await hm.tick()
    await clock.advance(900)
    await ha.simulate(IN, "101")
    await ha.simulate(OUT, "54")
    await hm.tick()
    today = await energy.today(clock.now())
    assert today["cost"] == pytest.approx(0.30 - 4 * earns, abs=0.001)
    await hm.stop()


async def test_an_export_price_with_its_own_list(tmp_path: Path) -> None:
    source = grid(number_energy_price=0.30, entity_energy_price_export=SELL)
    hm, ha, clock = await house(tmp_path, [source])
    assert hm.energy is not None and hm.world is not None
    rows = [
        {"start": (T0 + h * timedelta(hours=1)).isoformat(), "price": 0.08 - h / 100}
        for h in range(12)
    ]
    await ha.simulate(SELL, "0.08", {"unit_of_measurement": "EUR/kWh", "list": rows})
    slots = hm.energy.forecast(hm.world.states, clock.now())
    assert slots[4].sell == pytest.approx(0.07) and (slots[40].sell or 0) < 0
    await hm.stop()


@pytest.mark.parametrize("lang", ["nl", "en", "de", "fr"])
async def test_money_earned_is_shown_as_earned(tmp_path: Path, lang: str) -> None:
    source = grid(number_energy_price=0.30, number_energy_price_export=0.10)
    hm, ha, clock = await house(tmp_path, [source])
    assert hm.energy is not None
    await hm.tick()
    await clock.advance(900)
    await ha.simulate(OUT, "80")  # 30 kWh given back
    await hm.tick()
    shown = await views.energy(hm, lang, 3)
    assert shown is not None
    amount = f"€ {hm.languages.number(lang, 3.0, 2)}"
    earned = hm.languages.text(lang, "energy.ui.earned_today", earned=amount)
    assert amount in earned and earned in shown["sentence"]
    assert hm.languages.text(lang, "energy.ui.cost_today", cost=amount) not in shown["sentence"]
    short = hm.languages.text(lang, "ui.energy.costs.earned", amount=amount)
    assert shown["costs"]["today"] == shown["costs"]["month"] == short != amount
    # What was paid stays what it cost.
    await clock.advance(900)
    await ha.simulate(IN, "120")  # 20 kWh
    await hm.tick()
    shown = await views.energy(hm, lang, 3)
    assert shown is not None and shown["costs"]["today"] == amount
    assert hm.languages.text(lang, "energy.ui.cost_today", cost=amount) in shown["sentence"]
    await hm.stop()


# -- no cheapest moment where every hour costs the same --------------------------------------------


def slots_of(prices: list[float | None]) -> list[Slot]:
    return [Slot(T0 + i * QUARTER, p, p, 0.0, 300.0) for i, p in enumerate(prices)]


def test_no_cheapest_moment_with_one_price() -> None:
    end = T0 + timedelta(hours=12)
    assert cheapest_block(slots_of([0.25] * 48), T0, end) is None
    assert cheapest_block(slots_of([0.25, *[None] * 47]), T0, end) is None  # only now is known
    assert cheapest_block(slots_of([0.25] * 24 + [0.20] * 24), T0, end) is not None


async def test_vesta_names_no_cheapest_hours_with_a_fixed_price(tmp_path: Path) -> None:
    hm, _, _ = await house(tmp_path, [grid(number_energy_price=0.30)])
    await hm.tick()
    said = hm._charge_wish("Laad de auto op", "nl")
    assert said == hm.languages.text("nl", "talk.charge_not")
    await hm.stop()
