"""HouseMind is for every Home Assistant (E1.11), not for one house: the money, the free days, the
words for a dangerous fault, and more than one boiler or heat pump. What each test checks is its
docstring."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from housemind.brain.rules import HouseRule, read_back
from housemind.core.clock import SimulatedClock
from housemind.core.model import Device, Entity, State
from housemind.demo.energy_sim import EnergySim
from housemind.demo.houses import load_demo_house
from housemind.energy.model import EnergySettings, Slot
from housemind.energy.plan import Boiler, Start, make_plan
from housemind.energy.savings import expected_for, fit
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind, Paths
from housemind.server import views
from housemind.server.logbook import logbook
from housemind.world.calendar import DayType, day_type

ROOT = Path(__file__).resolve().parents[1]
MIDNIGHT = datetime(2026, 10, 19, 22, 0, tzinfo=UTC)  # in Amsterdam
Q = timedelta(minutes=15)
FIRST, SECOND = "water_heater.boiler", "water_heater.guest_house"
PUMP, PUMP_UP = "climate.heat_pump", "climate.upstairs"


async def _house(
    tmp_path: Path, kind: str = "energy_home", language: str = "en", **config: Any
) -> tuple[HouseMind, Any, SimulatedClock]:
    clock = SimulatedClock(MIDNIGHT - timedelta(hours=1))
    house = load_demo_house(kind, clock, language)
    house.ha.config = replace(house.ha.config, **config)
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    return hm, house.ha, clock


async def _admin(hm: HouseMind) -> views.Viewer:
    viewer = await views.load_viewer(hm, "demo-user-1", None, trusted_local=False)
    viewer.level, viewer.is_admin = 4, True
    return viewer


# -- money -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("country", "currency", "sign"), [("US", "USD", "$"), ("SE", "SEK", "kr"), ("CH", "CHF", "CHF")]
)
async def test_the_money_is_home_assistants(
    tmp_path: Path, country: str, currency: str, sign: str
) -> None:
    """The energy screen and what the AI cost are in the currency Home Assistant is set to –
    also in a country HouseMind has no energy rules for – and nowhere in euros."""
    hm, ha, clock = await _house(tmp_path, country=country, currency=currency)
    sim = EnergySim(ha, ZoneInfo("Europe/Amsterdam"))
    for _ in range(36):
        await sim.step(clock.now())
        await hm.tick()
        await clock.advance(300)
    await hm.db.execute(
        "INSERT INTO ai_log(at, purpose, provider, model, sent, received, input_tokens, "
        "output_tokens, cost, ok) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (clock.now().isoformat(), "vesta", "a", "m", "", "", 1, 1, 0.01, 1),
    )
    screen = await views.energy(hm, "en", 4)
    assert screen is not None and sign in str(screen["priceRange"]) and "€" not in str(screen)
    log = await logbook(hm, await _admin(hm), "demo-user-1", "en")
    assert [i["currency"] for i in log["items"] if i["type"] == "ai"] == [sign]
    await hm.stop()


def test_the_plan_is_the_same_in_every_currency() -> None:
    """What pays in euros pays in kronor: the same day with eleven times the numbers gives the
    same plan, and a day that differs a few öre gives none."""
    prices = [0.10] * 5 + [0.28] * 12 + [0.45] * 3 + [0.28] * 16

    def plan(per_euro: float, hours: list[float]) -> list[tuple[str, datetime]]:
        slots = [
            Slot(MIDNIGHT + i * Q, hours[i // 4] * per_euro, 0.0, 0.0, 400.0) for i in range(144)
        ]
        start = Start(
            boilers=(Boiler(FIRST, 50.0, 50.0),), has_heat_pump=True, heat_base=20.0, euro=per_euro
        )
        made = make_plan(slots, start, EnergySettings(), MIDNIGHT)
        return [(x.device, x.start) for x in made.steps]

    assert {device for device, _ in plan(1.0, prices)} == {"boiler", "heat_pump"}
    assert plan(11.0, prices) == plan(1.0, prices)
    assert plan(11.0, [0.29] * 5 + [0.30] * 31) == []


async def test_an_amount_is_the_size_of_the_currency(tmp_path: Path) -> None:
    """Five euros of AI a month would be a few answers in kronor: the amounts HouseMind starts
    with are about eleven times as many there, for the AI and for the energy plan."""
    hm, ha, clock = await _house(tmp_path, country="SE", currency="SEK")
    ai = (await views.house_settings(hm, "en"))["ai"]
    assert (ai["monthlyBudget"], ai["maxBudget"]) == (55.0, 11000.0)
    assert hm.energy.start_state(await ha.get_states(), clock.now()).euro == 11.0
    await hm.stop()


# -- the free days -----------------------------------------------------------------------------


def test_the_weekend_is_the_countrys() -> None:
    """Friday is free in Saudi Arabia and Sunday a working day; the Netherlands the other way
    round. A country HouseMind does not know has Saturday and Sunday."""
    friday, saturday, sunday = date(2026, 10, 16), date(2026, 10, 17), date(2026, 10, 18)
    assert day_type(friday, "SA") is DayType.FREE and day_type(sunday, "SA") is DayType.WORKDAY
    assert day_type(friday, "NL") is DayType.WORKDAY and day_type(sunday, "NL") is DayType.FREE
    for country in ("SA", "NL", "XX", None):
        assert day_type(saturday, country) is DayType.FREE


async def test_a_rule_for_the_weekend_says_so(tmp_path: Path) -> None:
    """A rule on Friday and Saturday is "at the weekend" in an Israeli house, and the AI that
    reads a rule knows which days that are; in a Dutch house they are two days by name."""
    israel, _, _ = await _house(tmp_path / "il", country="IL", currency="ILS")
    dutch, _, _ = await _house(tmp_path / "nl", country="NL")
    rule = HouseRule("house", "*", "never", "on", days=(4, 5))
    said = read_back(rule, "en", israel.languages, israel.model)
    assert "weekend" in said and "Friday" not in said
    other = read_back(rule, "en", dutch.languages, dutch.model)
    assert "weekend" not in other and "riday" in other
    assert "weekend here is fri and sat" in israel.ai._rule_words()
    assert "weekend here is sat and sun" in dutch.ai._rule_words()
    await israel.stop()
    await dutch.stop()


def test_the_saving_knows_the_weekend() -> None:
    """What a day would have used without HouseMind counts the free days of the country."""

    def day(i: int, kwh: float) -> dict[str, Any]:
        return {
            "day": (date(2026, 10, 19) + timedelta(days=i)).isoformat(),
            "import_kwh": kwh, "car_kwh": 0.0, "degree_days": 5.0 + i % 3,
            "solar_kwh": float(i % 4), "avg_price": 0.25, "cost": kwh * 0.25,
            "export_kwh": 0.0, "planning": False,
        }  # fmt: skip

    free = {4, 5}  # Friday and Saturday
    days = [day(i, 14.0 if (date(2026, 10, 19) + timedelta(days=i)).weekday() in free else 10.0)
            for i in range(21)]  # fmt: skip
    model = fit(days, "SA")
    assert model is not None and model.weekend == pytest.approx(4.0)
    friday, sunday = (
        expected_for(model, day(25, 0.0), "SA"),
        expected_for(model, day(27, 0.0), "SA"),
    )
    assert friday is not None and sunday is not None
    assert friday[0] == pytest.approx(14.0) and sunday[0] == pytest.approx(10.0)


# -- a dangerous fault ----------------------------------------------------------------------------


DANGER = ("Überhitzung", "Überlast", "Surchauffe", "Surintensité", "Oververhitting", "Overheating")


async def test_a_dangerous_fault_in_every_language(tmp_path: Path) -> None:
    """A device that says it overheats is important, in whatever language its maker named it; an
    ordinary fault stays information."""
    hm, ha, clock = await _house(tmp_path, kind="family_home")
    assert hm.world is not None
    hm.model.devices["plug"] = Device("plug", "Plug", "kitchen")
    sensors = {f"binary_sensor.plug_{i}": name for i, name in enumerate((*DANGER, "Störung"))}
    for sensor, name in sensors.items():
        hm.model.entities[sensor] = Entity(
            sensor, f"r-{sensor}", name, device_id="plug", device_class="problem"
        )
        ha.states[sensor] = hm.world.states[sensor] = State(sensor, "on", {}, clock.now())
    await clock.advance(15 * 60)
    hm._last_review = None
    await hm.tick()
    rows = await hm.db.fetchall("SELECT topic, kind FROM notifications")
    said = {
        str(r["topic"]).rsplit(":", 1)[1]: str(r["kind"]) for r in rows if "problem" in r["topic"]
    }
    assert {sensors[x]: kind for x, kind in said.items()} == {
        **dict.fromkeys(DANGER, "important"),
        "Störung": "info",
    }
    await hm.stop()


# -- more than one boiler and heat pump ------------------------------------------------------------


def test_every_boiler_gets_its_own_warmth() -> None:
    """Two boilers heat in the same cheap window, each as warm as it needs; what the first takes
    of the sun is not there for the second."""

    def boiler(entity: str, per_day: float, **more: Any) -> Boiler:
        use = tuple(per_day / 96 for _ in range(144))
        heat = tuple(3.0 if (i // 4) % 24 in (18, 19) else 0.0 for i in range(144))
        return Boiler(entity, 50.0, 50.0, use=use, heat=heat, **more)

    def steps(prices: list[float], *boilers: Boiler, solar: list[float] | None = None) -> list[Any]:
        sun = solar or [0.0] * 36
        slots = [
            Slot(MIDNIGHT + i * Q, prices[i // 4], 0.05, sun[i // 4], 400.0) for i in range(144)
        ]
        made = make_plan(slots, Start(boilers=boilers, young=False), EnergySettings(), MIDNIGHT)
        both = sum(1 for x in made.steps if x.device == "boiler") * 2000.0
        assert max(made.boiler_w) == both  # the expected use counts every boiler
        return [x for x in made.steps if x.device == "boiler"]

    cheap = [0.10] * 5 + [0.30] * 31
    little, much = steps(cheap, boiler(FIRST, 4), boiler(SECOND, 18))
    assert (little.target, much.target) == (FIRST, SECOND)
    assert (little.start, little.end) == (much.start, much.end)
    assert 50 < little.value < much.value <= 60
    due = steps([0.30] * 36, boiler(FIRST, 4), boiler(SECOND, 4, legionella_due=True))
    assert [(x.target, x.why) for x in due] == [(SECOND, "legionella")]
    sun = [0.0] * 11 + [3000.0] * 4 + [0.0] * 21  # enough for one
    sunny = steps([0.30] * 36, boiler(FIRST, 18), boiler(SECOND, 18), solar=sun)
    assert [x.target for x in sunny] == [FIRST] and sunny[0].why == "boiler_sun"


async def _two_of_each(tmp_path: Path) -> tuple[HouseMind, Any, SimulatedClock]:
    clock = SimulatedClock(MIDNIGHT - timedelta(hours=1))
    house = load_demo_house("energy_home", clock, "nl")
    ha = house.ha
    for new, old, name in (
        (SECOND, FIRST, "Gastenboiler"),
        (PUMP_UP, PUMP, "Warmtepomp boven"),
    ):
        ha.model.entities[new] = replace(
            ha.model.entities[old], entity_id=new, registry_id=new, name=name, device_id=None
        )
        ha.states[new] = replace(
            ha.states[old], entity_id=new, attributes=dict(ha.states[old].attributes)
        )
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
    return hm, ha, clock


async def test_both_boilers_are_heated_and_both_go_back(tmp_path: Path) -> None:
    """In a house with two boilers and two heat pumps the plan uses all four: both boilers get
    extra warm in the cheap hours and both go back to what people set. The screen says which
    boiler, and draws the window once."""
    hm, ha, clock = await _two_of_each(tmp_path)
    await hm.start(autorun=False)
    e = hm.energy
    assert e is not None and hm.learning is not None and hm.world is not None
    assert e.setup.boilers == [FIRST, SECOND] and e.setup.heat_pumps == [PUMP, PUMP_UP]
    assert {FIRST, SECOND, PUMP, PUMP_UP} <= set(e.setup.controllable())
    e.since = clock.now() - timedelta(days=15)
    for area in ("utility", "house", "*"):
        hm.learning.steps[("energy_boiler", area)] = Step.AUTONOMOUS
    sim = EnergySim(ha, ZoneInfo("Europe/Amsterdam"))
    hot: dict[str, float] = {}
    seen = False
    for _ in range(24 * 12):
        await sim.step(clock.now())
        await hm.tick()
        for boiler in (FIRST, SECOND):
            wish = float(ha.states[boiler].attributes["temperature"])
            hot[boiler] = max(hot.get(boiler, 0.0), wish)
        if len(e.owned() & {FIRST, SECOND}) == 2:
            screen = await views.energy(hm, "nl", 4)
            assert screen is not None
            what = {x["what"] for x in screen["steps"] if x["device"] == "boiler"}
            names = (hm.model.device_name(FIRST), "Gastenboiler")
            assert what == {f"extra warm water maken met {name}" for name in names}
            seen = True
            drawn = [b for b in screen["blocks"] if b["row"] == "boiler"]
            assert len({(b["from"], b["to"]) for b in drawn}) == len(drawn)
        await clock.advance(300)
    assert seen and hot[FIRST] > 50 and hot[SECOND] > 50
    assert not e.owned() & {FIRST, SECOND}
    assert [float(ha.states[b].attributes["temperature"]) for b in (FIRST, SECOND)] == [50, 50]
    await hm.stop()


async def test_preheating_is_for_every_heat_pump(tmp_path: Path) -> None:
    """Before an expensive peak the comfort band counts for both heat pumps, and for no other
    thermostat."""
    hm, _, clock = await _two_of_each(tmp_path)
    await hm.start(autorun=False)
    e = hm.energy
    assert e is not None and hm.world is not None
    e.since = clock.now() - timedelta(days=15)
    e.lived_in = None  # a peak at four in the morning: while everyone sleeps nothing is stored
    prices = [0.20] * 5 + [0.60] * 3 + [0.20] * 28
    now = clock.now()
    slots = [Slot(now + i * Q, prices[i // 4], 0.0, 0.0, 400.0) for i in range(144)]
    e.plan = make_plan(slots, e.start_state(hm.world.states, now, slots), e.settings, now)
    step = next(x for x in e.plan.steps if x.device == "heat_pump")
    await clock.advance((step.start - clock.now()).total_seconds() + 60)
    assert e.heat_offset(PUMP) == e.heat_offset(PUMP_UP) == step.value
    assert e.heat_offset("climate.living") == e.heat_offset("") == 0.0
    await hm.stop()


async def test_what_the_one_boiler_learned_stays(tmp_path: Path) -> None:
    """An update from when HouseMind knew one boiler: its last legionella moment and what it
    learned stay with that boiler; the second starts anew."""
    hm, _, clock = await _two_of_each(tmp_path)
    await hm.start(autorun=False)
    assert hm.energy is not None and hm.energy.profiles is not None and hm.energy.heat is not None
    yesterday = clock.now() - timedelta(days=1)
    await hm.db.set_setting("legionella_at", yesterday.isoformat())
    for _ in range(3):
        await hm.energy.profiles.learn("boiler_use", "workday", 0, 2.0)
    hm.energy.heat.boiler_loss = 0.02
    await hm.energy.heat.save()
    await hm.stop()

    again = HouseMind(clock, hm.ha, Paths([ROOT / "knowledge"], tmp_path))
    await again.start(autorun=False)
    e = again.energy
    assert e is not None and again.world is not None
    slots = [Slot(MIDNIGHT + i * Q, 0.2, 0.0, 0.0, 400.0) for i in range(4)]
    first, second = e.start_state(again.world.states, clock.now(), slots).boilers
    assert not first.legionella_due and second.legionella_due
    assert first.use[0] > 0 and second.use[0] == 0
    assert first.loss == 0.02 and second.loss != 0.02
    await again.stop()
