"""What the plan begins it finishes, the round against legionella has a last day, and nothing
HouseMind plans goes over the peak limit (E8.8, E8.12, E8.14, E8.16; audit P1-19, P2-09, P2-10,
P2-12)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.core.clock import SimulatedClock
from housemind.core.model import Area, Entity, HouseModel, State
from housemind.energy.model import EnergySettings, Slot
from housemind.energy.plan import Boiler, Plan, Start, Step, make_plan
from housemind.energy.prices import QUARTER
from housemind.energy.profile import Profiles
from housemind.ha.adapter import HAConfig
from housemind.ha.fake import FakeHomeAssistant
from housemind.knowledge.catalog import Step as Stage
from housemind.runtime import HouseMind, Paths
from housemind.safety.gate import ActionRequest, Layer
from housemind.server import views

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 1, 12, 0, 0, tzinfo=UTC)
TANK = "water_heater.tank"
HOUR = timedelta(hours=1)


def slots(
    price: Callable[[int], float],
    house: Callable[[int], float] = lambda q: 400.0,
    begin: datetime = T0,
) -> list[Slot]:
    """36 hours; price and use by the quarter since T0."""
    first = int((begin - T0) / QUARTER)
    return [
        Slot(begin + i * QUARTER, price(first + i), 0.0, 0.0, house(first + i)) for i in range(144)
    ]


def tank(**more: Any) -> Boiler:
    return Boiler(TANK, **{"base": 50.0, "now_c": 50.0, **more})


def of(plan: Plan, device: str) -> list[Step]:
    return [s for s in plan.steps if s.device == device]


# -- the limit takes part in choosing (E8.14, audit P1-19) -------------------------------------


def test_nothing_extra_where_there_is_no_room_and_legionella_always() -> None:
    """A house that already uses almost everything the limit allows: no extra warm water. The
    round against legionella happens all the same, where it goes over the limit least."""
    rows = slots(lambda q: 0.10 if q < 8 else 0.30, lambda q: 1500.0 if 40 <= q < 60 else 2300.0)
    start = Start(boilers=(tank(),), capacity_minimum_kw=2.5)
    assert not make_plan(rows, start, EnergySettings(), T0).steps
    due = replace(start, boilers=(tank(legionella_due=True),))
    [step] = make_plan(rows, due, EnergySettings(), T0).steps
    assert step.why == "legionella" and step.value == 60.0
    assert T0 + 40 * QUARTER <= step.start < T0 + 60 * QUARTER


def test_two_uses_never_share_a_quarter_without_room() -> None:
    """Legionella first, then an appliance, then the heat pump, then extra warm water: each
    finds its own place under the limit."""
    rows = slots(lambda q: 0.05 if q < 16 else (0.60 if 72 <= q < 84 else 0.20))
    start = Start(
        boilers=(tank(legionella_due=True), replace(tank(), entity="water_heater.other")),
        appliances_ready=("button.washer",),
        has_heat_pump=True,
        heat_base=20.0,
        young=False,
        house_loss=0.02,
    )
    free = make_plan(rows, start, EnergySettings(), T0)
    assert max(free.grid_w) >= 2 * 2000 + 600  # all at once in the cheapest hours
    held = make_plan(rows, replace(start, capacity_minimum_kw=2.5), EnergySettings(), T0)
    assert {s.device for s in held.steps} == {"boiler", "heat_pump", "appliance"}
    assert len(of(held, "boiler")) == 2 and max(held.grid_w) <= 2500.0
    assert held.limit_kw == 2.5 and held.limit_from == "country"


def test_preheating_begins_later_when_there_is_no_room() -> None:
    rows = slots(lambda q: 0.60 if 40 <= q < 52 else 0.20, lambda q: 2200.0 if q < 35 else 400.0)
    start = Start(has_heat_pump=True, heat_base=20.0, young=False, house_loss=0.02)
    settings = EnergySettings()
    [free] = of(make_plan(rows, start, settings, T0), "heat_pump")
    [held] = of(make_plan(rows, replace(start, capacity_minimum_kw=2.5), settings, T0), "heat_pump")
    assert (free.start, held.start) == (T0 + 32 * QUARTER, T0 + 35 * QUARTER)
    assert free.end == held.end == T0 + 40 * QUARTER


def test_whose_limit_counts() -> None:
    rows = slots(lambda q: 0.20)
    country = Start(capacity_minimum_kw=2.5)
    own = EnergySettings(peak_limit_kw=4.0)
    for start, settings, kw, whose in (
        (Start(), EnergySettings(), None, ""),
        (country, EnergySettings(), 2.5, "country"),
        (replace(country, month_peak_kw=1.9), EnergySettings(), 2.5, "country"),
        (replace(country, month_peak_kw=5.2), EnergySettings(), 5.2, "month"),
        (replace(country, month_peak_kw=5.2), own, 4.0, "own"),
        (Start(), own, 4.0, "own"),
    ):
        plan = make_plan(rows, start, settings, T0)
        assert (plan.limit_kw, plan.limit_from) == (kw, whose)


def test_a_car_that_charges_now_moves_the_extra_warmth() -> None:
    """The car is in no forecast: what the house takes now counts for this quarter."""
    rows = slots(lambda q: 0.05 if q < 12 else 0.30)
    start = Start(boilers=(tank(),), capacity_minimum_kw=2.5)
    assert make_plan(rows, start, EnergySettings(), T0).steps[0].start == T0
    charging = replace(start, grid_now_w=7400.0)
    plan = make_plan(rows, charging, EnergySettings(), T0)
    assert plan.steps[0].start == T0 + QUARTER
    # Also when it was running: it goes on when there is room again.
    running = make_plan(rows, start, EnergySettings(), T0).steps
    plan = make_plan(rows, replace(charging, running=tuple(running)), EnergySettings(), T0)
    assert plan.steps[0].start == T0 + QUARTER


# -- a block that began is finished (E8.8, audit P2-09) ----------------------------------------


def follow(
    price: Callable[[int], float],
    start: Start,
    quarters: int,
    water: Callable[[float, bool], float] = lambda c, on: c,
    by: datetime | None = None,
) -> list[Step]:
    """The plan made again every quarter, as in a house: what runs in each of them."""
    plan: Plan | None = None
    out = []
    now_c = start.boilers[0].now_c if start.boilers else None
    hottest = now_c or 0.0
    for q in range(quarters):
        now = T0 + q * QUARTER
        running = [s for s in plan.steps if s.start <= now < s.end] if plan else []
        boilers = tuple(
            replace(
                b,
                now_c=now_c,
                legionella_by=by,
                legionella_due=b.legionella_due and hottest < 59.5,
            )
            for b in start.boilers
        )
        state = replace(start, boilers=boilers, running=tuple(running))
        plan = make_plan(slots(price, begin=now), state, EnergySettings(), now)
        doing = next((s for s in plan.steps if s.start <= now < s.end), None)
        if doing is not None:
            out.append(doing)
        if now_c is not None:
            now_c = water(now_c, doing is not None)
            hottest = max(hottest, now_c)
    return out


def test_preheating_goes_on_to_the_peak() -> None:
    start = Start(has_heat_pump=True, heat_base=20.0, young=False, house_loss=0.02)
    done = follow(lambda q: 0.60 if 12 <= q < 24 else 0.20, start, 16)
    assert len(done) == 8 and {s.start for s in done} == {T0 + 4 * QUARTER}
    assert {s.end for s in done} == {T0 + 12 * QUARTER}


def test_an_extra_warm_boiler_is_not_broken_off() -> None:
    """While it runs, the cheapest two hours from now are later ones: it goes on."""
    start = Start(boilers=(tank(),))
    done = follow(lambda q: 0.10 + q / 1000 if q < 40 else 0.40, start, 8)
    assert len(done) == 8 and {s.start for s in done} == {T0}


def test_the_round_happens_before_its_last_day() -> None:
    """Every hour cheaper than the one before: without a last day it is always "later"."""
    start = Start(boilers=(tank(now_c=20.0, legionella_due=True),))

    def heats(now_c: float, on: bool) -> float:
        return min(60.0, now_c + 2.17) if on else now_c

    falling = follow(lambda q: 5.0 - q / 100, start, 120, heats, by=T0 + timedelta(hours=24))
    assert falling and falling[0].why == "legionella"
    assert falling[0].start == falling[-1].start and falling[-1].end <= T0 + timedelta(hours=24)
    assert len(falling) >= 19  # from cold water that takes almost five hours


def test_a_round_goes_on_until_the_water_was_60() -> None:
    """A small heat pump boiler: 1.5 °C an hour. Two hours is not enough; it goes on, at most
    eight hours."""
    start = Start(boilers=(tank(now_c=50.0, legionella_due=True),))
    slow = follow(lambda q: 0.20, start, 40, lambda c, on: c + 0.375 if on else c)
    assert {s.start for s in slow} == {T0} and 59.5 <= 50.0 + 0.375 * len(slow) <= 60.5
    never = follow(lambda q: 0.20, start, 32, lambda c, on: c)
    assert {s.start for s in never} == {T0} and len(never) == 32


def test_the_boilers_own_limits() -> None:
    """Never above what the device can, never lower than what people set (audit P2-10)."""
    rows = slots(lambda q: 0.05 if q < 8 else 0.40)

    def asked(**more: Any) -> list[tuple[str, float | None]]:
        plan = make_plan(rows, Start(boilers=(tank(**more),)), EnergySettings(), T0)
        return [(s.why, s.value) for s in plan.steps]

    assert asked(max_c=55.0) == [("boiler_cheap", 55.0)]
    assert asked(max_c=55.0, legionella_due=True) == [("boiler_cheap", 55.0)]
    assert asked(max_c=59.7, legionella_due=True) == [("legionella", 59.5)]
    assert asked(max_c=54.8) == [("boiler_cheap", 54.5)]
    assert asked(base=75.0, now_c=75.0) == []


# -- in a house --------------------------------------------------------------------------------


async def house(
    tmp_path: Path,
    water: float | None = 42.0,
    wish: float = 42.0,
    country: str = "NL",
    power: bool = True,
    top: float = 65.0,
    **attributes: Any,
) -> tuple[HouseMind, FakeHomeAssistant, SimulatedClock]:
    """A flat with a grid meter and a boiler people keep at 42 °C, past its first two weeks."""
    clock = SimulatedClock(T0)
    model = HouseModel(areas={"bath": Area("bath", "Badkamer")})
    model.entities["sensor.meter"] = Entity(
        "sensor.meter", "r-1", "Meter", device_class="energy", unit="kWh"
    )
    model.entities[TANK] = Entity(TANK, "r-2", "Boiler", area_id="bath")
    about = {"temperature": wish, "min_temp": 30.0, "max_temp": top, **attributes}
    if water is not None:
        about["current_temperature"] = water
    states = {
        "sensor.meter": State("sensor.meter", "100", {"unit_of_measurement": "kWh"}, T0),
        TANK: State(TANK, "eco", about, T0),
    }
    if power:
        model.entities["sensor.grid"] = Entity(
            "sensor.grid", "r-3", "Grid power", device_class="power", unit="W"
        )
        states["sensor.grid"] = State("sensor.grid", "400", {"unit_of_measurement": "W"}, T0)
    grid = {"type": "grid", "stat_energy_from": "sensor.meter", "number_energy_price": 0.30}
    config = HAConfig(version="2026.11.0", language="nl", country=country)
    ha = FakeHomeAssistant(clock, model, states, config, energy={"energy_sources": [grid]})
    hm = await started(tmp_path, ha, clock)
    return hm, ha, clock


async def started(tmp_path: Path, ha: FakeHomeAssistant, clock: SimulatedClock) -> HouseMind:
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    assert hm.energy is not None and hm.learning is not None
    hm.energy.since = clock.now() - timedelta(days=15)
    for area in ("bath", "house", "*"):
        hm.learning.steps[("energy_boiler", area)] = Stage.AUTONOMOUS
    return hm


async def run(
    hm: HouseMind,
    ha: FakeHomeAssistant,
    clock: SimulatedClock,
    hours: float,
    heat: float = 9.0,
) -> list[float]:
    """The tank warms up (°C an hour) to what it is set to and cools down to it; the wish it
    showed at each step."""
    wishes = []
    for _ in range(int(hours * 12)):
        await hm.tick()
        state = ha.states[TANK]
        wish = float(state.attributes["temperature"])
        wishes.append(wish)
        water = state.attributes.get("current_temperature")
        if water is not None and state.state != "off":
            to = min(wish, water + heat / 12) if water < wish else max(wish, water - 0.1)
            await ha.simulate(TANK, state.state, {"current_temperature": to})
        await clock.advance(300)
    await hm.settled()
    return wishes


async def test_from_42_to_60_and_back(tmp_path: Path) -> None:
    """The round reaches 60 °C and the boiler goes back to 42 °C, which HouseMind itself would
    never choose (E8.16). Then a week of rest."""
    hm, ha, clock = await house(tmp_path)
    wishes = await run(hm, ha, clock, 24)
    assert max(wishes) == 60.0 and wishes[-1] == 42.0
    assert hm.energy is not None and TANK in hm.energy._legionella_at
    assert not hm.energy.owned()
    calm = await run(hm, ha, clock, 24 * 3)
    assert set(calm) == {42.0}
    # The next one within the week.
    first = datetime.fromisoformat(hm.energy._legionella_at[TANK])
    await run(hm, ha, clock, 24 * 3.5)
    again = datetime.fromisoformat(hm.energy._legionella_at[TANK])
    assert timedelta(days=5) < again - first <= timedelta(days=7)
    assert ha.states[TANK].attributes["temperature"] == 42.0
    await hm.stop()


async def test_only_what_housemind_set_goes_back_outside_its_own_range(tmp_path: Path) -> None:
    """42 °C is no choice of HouseMind: only for a boiler it set itself, and only to put back."""
    hm, _, clock = await house(tmp_path)
    assert hm.gate is not None

    def ask(layer: Layer) -> ActionRequest:
        action, data = "water_heater.set_temperature", {"temperature": 42.0}
        return ActionRequest(layer, TANK, action, data, area_id="bath", created_at=clock.now())

    for layer, reason in (
        (Layer.RESTORE, "restore_only_automations"),
        (Layer.PLANNER, "value_out_of_range:temperature"),
    ):
        refused = await hm.gate.submit(ask(layer))
        assert not refused.executed and refused.reason == reason
    await hm.tick()  # the round: now it is HouseMind's
    assert hm.energy is not None and hm.energy.owned() == {TANK}
    back = await hm.gate.submit(ask(Layer.RESTORE))
    assert back.executed
    refused = await hm.gate.submit(ask(Layer.PLANNER))
    assert refused.reason == "value_out_of_range:temperature"
    await hm.stop()


async def test_without_a_thermometer_the_round_is_remembered(tmp_path: Path) -> None:
    hm, ha, clock = await house(tmp_path, water=None)
    wishes = await run(hm, ha, clock, 24)
    hot = sum(w >= 60 for w in wishes)
    assert 24 <= hot <= 80 and wishes[-1] == 42.0  # one round of a few hours
    assert set(await run(hm, ha, clock, 24)) == {42.0}  # not again the next day
    # Nor after a restart.
    await hm.stop()
    hm = await started(tmp_path, ha, clock)
    assert set(await run(hm, ha, clock, 24)) == {42.0}
    await hm.stop()


async def test_a_boiler_that_is_off_is_no_round(tmp_path: Path) -> None:
    hm, ha, clock = await house(tmp_path, water=None, wish=60.0)
    await ha.simulate(TANK, "off")
    await run(hm, ha, clock, 6)
    assert hm.energy is not None and hm.world is not None
    assert TANK not in hm.energy._legionella_at
    assert hm.energy.start_state(hm.world.states, clock.now()).boilers == ()
    await hm.stop()


async def test_a_boiler_that_cannot_reach_60_is_said(tmp_path: Path) -> None:
    hm, ha, clock = await house(tmp_path, water=40.0, wish=50.0, top=55.0)
    assert max(await run(hm, ha, clock, 24)) <= 55.0
    for lang in ("nl", "en", "de", "fr"):
        shown = await views.energy(hm, lang, 3)
        said = hm.languages.text(lang, "energy.ui.not_hot", device="Boiler")
        assert shown is not None and said in shown["sentence"] and "Boiler" in said
        calm = await views.energy(hm, lang, 2)
        assert calm is not None and said not in calm["sentence"]
    await hm.stop()


async def test_a_round_that_never_gets_there_is_not_done_every_day(tmp_path: Path) -> None:
    """A worn boiler: three days it is tried, then once a week, and Energie says so."""
    hm, ha, clock = await house(tmp_path, water=42.0, wish=42.0)
    tried = []
    for _ in range(9):
        wishes = await run(hm, ha, clock, 24, heat=0.0)
        tried.append(max(wishes) >= 60.0)
    assert tried[:3] == [True] * 3 and sum(tried) <= 5
    assert hm.energy is not None and hm.world is not None
    assert hm.energy.not_hot(hm.world.states) == [TANK]
    # Repaired: the first round that reaches it, and all is well again.
    await run(hm, ha, clock, 24 * 7)
    assert hm.energy.not_hot(hm.world.states) == [] and TANK in hm.energy._legionella_at
    await hm.stop()


async def test_a_boiler_with_its_own_weekly_round_gets_its_whole_week(tmp_path: Path) -> None:
    """It comes to 60 °C by itself every week: HouseMind leaves it at that (E8.12)."""
    hm, ha, clock = await house(tmp_path, water=60.0)
    assert hm.energy is not None and hm.world is not None
    await hm.tick()
    await ha.simulate(TANK, "eco", {"current_temperature": 42.0})
    await clock.advance((6.9 * 24) * 3600)
    [boiler] = hm.energy.start_state(hm.world.states, clock.now()).boilers
    assert not boiler.legionella_due
    await clock.advance(0.2 * 24 * 3600)
    [boiler] = hm.energy.start_state(hm.world.states, clock.now()).boilers
    assert boiler.legionella_due and boiler.legionella_by == clock.now() + timedelta(days=1)
    await hm.stop()


async def test_a_slow_boiler_stays_housemind_s_own(tmp_path: Path) -> None:
    """Behind a cloud a boiler shows a new setting minutes later. The old one it still shows is
    not somebody else's choice: it is still put back afterwards (E8.16)."""
    hm, ha, clock = await house(tmp_path)
    assert hm.energy is not None and hm.world is not None
    await hm.tick()
    assert hm.energy.owned() == {TANK}
    shown = ha.states[TANK]
    hm.world.states[TANK] = replace(shown, attributes={**shown.attributes, "temperature": 42.0})
    await clock.advance(300)
    assert hm.energy.watch_own(hm.world.states, clock.now()) == []
    await clock.advance(900)  # still so after a quarter of an hour: somebody turned it back
    assert hm.energy.watch_own(hm.world.states, clock.now()) == [TANK]
    await hm.stop()


# -- the month's highest peak (E8.14, audit P1-19) ---------------------------------------------


async def take(
    hm: HouseMind, ha: FakeHomeAssistant, clock: SimulatedClock, watts: list[float]
) -> None:
    """Per quarter this power from the grid, on the meter and – where there is one – the sensor."""
    for w in watts:
        for _ in range(5):
            if "sensor.grid" in ha.states:
                await ha.simulate("sensor.grid", str(w))
            kwh = float(ha.states["sensor.meter"].state) + w / 20000
            await ha.simulate("sensor.meter", f"{kwh:.4f}")
            await clock.advance(180)
            await hm.tick()


async def test_the_month_peak_is_measured_and_kept(tmp_path: Path) -> None:
    hm, ha, clock = await house(tmp_path, water=60.0, wish=60.0, country="BE")
    energy = hm.energy
    assert energy is not None and hm.world is not None
    await hm.tick()
    await take(hm, ha, clock, [400, 4200, 600, 900])
    peak = energy.month_peak(clock.now())
    assert peak == pytest.approx(4.2, abs=0.05)
    assert energy.start_state(hm.world.states, clock.now()).month_peak_kw == pytest.approx(
        4.2, 0.02
    )
    energy.replan(hm.world.states, clock.now(), True)
    shown = await views.energy(hm, "nl", 3)
    assert shown is not None and "4,2 kW" in shown["peak"]
    assert shown["peak"] == hm.languages.text("nl", "ui.energy.limit.month", limit="4,2")
    # Over a restart; and a new month begins at the least of the country again.
    await hm.stop()
    hm = await started(tmp_path, ha, clock)
    assert hm.energy is not None and hm.world is not None
    assert hm.energy.month_peak(clock.now()) == pytest.approx(4.2, abs=0.05)
    later = clock.now() + timedelta(days=31)
    assert hm.energy.month_peak(later) is None
    await hm.stop()


async def test_a_meter_that_counts_now_and_then_is_no_peak(tmp_path: Path) -> None:
    """One kWh at once after an hour of nothing is not four kilowatts. Then HouseMind says that
    it does not know, and goes by the least of the country."""
    hm, ha, clock = await house(tmp_path, water=60.0, wish=60.0, country="BE", power=False)
    energy = hm.energy
    assert energy is not None and hm.world is not None
    for i in range(40):
        if i % 20 == 19:
            await ha.simulate("sensor.meter", str(101 + i // 20))
        await clock.advance(180)
        await hm.tick()
    assert energy.month_peak(clock.now()) is None and not energy.peak_known(clock.now())
    for lang in ("nl", "en", "de", "fr"):
        shown = await views.energy(hm, lang, 3)
        limit = hm.languages.number(lang, 2.5, 1)
        assert shown is not None
        assert shown["peak"] == hm.languages.text(lang, "ui.energy.limit.unknown", limit=limit)
        assert limit in shown["peak"]
    # A meter that keeps counting does tell a quarter's power, also without a power sensor.
    await take(hm, ha, clock, [400, 3000, 400])
    assert energy.month_peak(clock.now()) == pytest.approx(3.0, abs=0.7)
    await hm.stop()


async def test_a_house_without_a_limit_shows_none(tmp_path: Path) -> None:
    hm, _, _ = await house(tmp_path)
    await hm.tick()
    shown = await views.energy(hm, "nl", 4)
    assert shown is not None and "peak" not in shown
    await hm.stop()


async def test_what_housemind_heats_itself_is_not_what_the_house_uses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Else the plan would count its own boiler twice, and find no room for it (E8.14)."""
    hm, ha, clock = await house(tmp_path)
    energy = hm.energy
    assert energy is not None
    learned: list[float] = []

    async def spy(self: Profiles, name: str, dtype: str, index: int, value: float) -> None:
        if name == "house":
            learned.append(value)

    monkeypatch.setattr(Profiles, "learn", spy)
    await hm.tick()
    assert energy.owned() == {TANK}
    await take(hm, ha, clock, [2400, 2400, 2400])
    assert learned == []
    await hm.stop()
