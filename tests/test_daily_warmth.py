"""Warmth, fresh air and energy, as the final audit of 0.5.0 (round 3) played them: a door between
two rooms, a thermostat in whole degrees, a fan and a heat pump HouseMind set itself, a meter that
says 0 for a moment, and a saving nobody can measure yet."""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.energy.meter import Counted, Rates
from housemind.energy.model import EnergySettings, Slot
from housemind.energy.plan import Plan, Start, make_plan
from housemind.energy.prices import QUARTER
from housemind.energy.savings import expected_for, fit, uncertainty
from housemind.ha import fake
from housemind.ha.units import Units
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind, Paths
from housemind.world.calendar import DayType
from housemind.world.climate import settable
from tests.own_house import ROOT, ZONE, State, Thing, all_autonomous, at, begin, make, run_until

HEATS = {
    "temperature": 20.0,
    "current_temperature": 20.0,
    "hvac_modes": ["heat", "off"],
    "min_temp": 5,
    "max_temp": 30,
}


def thermostat(room: str = "living", **extra: Any) -> Thing:
    return (f"climate.{room}", room, "Thermostaat", "heat", None, {**HEATS, **extra})


def door(name: str, room: str = "living") -> Thing:
    return ("binary_sensor.door", room, name, "off", "door", None)


def degrees(ha: Any, entity_id: str = "climate.living") -> float:
    return float(ha.states[entity_id].attributes["temperature"])


@pytest.mark.parametrize(
    ("name", "outside"),
    [
        ("Voordeur", True),
        ("Schuifpui", True),
        ("Tuindeur woonkamer", True),
        ("Deur garage", True),
        ("Back door", True),
        ("Deur woonkamer naar hal", False),
        ("Binnendeur", False),
        ("Deur", None),
        ("Keukendeur", None),
    ],
)
async def test_a_door_to_the_next_room_leaves_the_heating_alone(
    tmp_path: Path, name: str, outside: bool | None
) -> None:
    """R3-P2-36: with the door to the hall open the living room went to 12 degrees. A door of which
    nobody can tell lowers nothing until somebody says that it leads outside."""
    clock = SimulatedClock(at(10, 12))
    rooms = {"living": "Woonkamer", "hall": "Hal", "garage": "Garage"}
    ha = make(clock, rooms, [thermostat(), door(name)])
    hm = await begin(ha, clock, tmp_path)
    try:
        asked = [f.subject for f in hm._to_confirm() if f.field == "leads_out"]
        assert asked == (["binary_sensor.door"] if outside is None else [])
        await run_until(hm, clock, at(10, 13), 60)
        warm = degrees(ha)
        await ha.simulate("binary_sensor.door", "on")
        await run_until(hm, clock, at(10, 13, 10), 30)
        assert warm > 19 and degrees(ha) == (12.0 if outside else warm)
        assert ("binary_sensor.door" in hm.world.doors) is (outside is not False)  # type: ignore[union-attr]
        if outside is None:
            assert await hm.answer_knowledge("entity:binary_sensor.door:leads_out", True)
            await run_until(hm, clock, at(10, 13, 20), 30)
            assert degrees(ha) == 12.0
    finally:
        await hm.stop()


def test_a_wish_in_the_steps_of_the_device() -> None:
    """R3-P2-37."""

    def on(**attributes: Any) -> State:
        return State("climate.x", "heat", attributes, datetime(2026, 11, 10, tzinfo=UTC))

    assert settable(on(target_temp_step=1), 20.5) == 20.0
    assert settable(on(target_temp_step=1), 21.5) == 22.0
    assert settable(on(target_temp_step=0.1), 20.3) == 20.5  # finer than half nobody feels
    assert settable(on(), 20.3) == 20.5
    assert settable(on(target_temp_step=1, min_temp=16), 12.0) == 16.0
    assert settable(on(target_temp_step=0), 20.3) == 20.5
    # Fahrenheit: one degree there is a step of 5/9 here, and every whole one can be asked for.
    _, there = Units("°F").values("climate.x", "heat", {"target_temp_step": 1, "temperature": 68})
    assert there["target_temp_step"] == pytest.approx(0.5556)
    assert settable(on(**there), 20.5) * 9 / 5 + 32 == pytest.approx(69, abs=0.05)


@pytest.mark.parametrize("says", [True, False])
async def test_a_thermostat_in_whole_degrees_is_asked_once(
    tmp_path: Path, says: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It was asked the same ten times in a day, and after that not even an open window lowered
    it – whether it says that it goes in whole degrees or not."""
    as_ever = fake.EFFECTS["climate.set_temperature"]

    def whole(state: State, data: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        value, shown = as_ever(state, data)
        return value, {**shown, "temperature": float(int(shown["temperature"]))}

    monkeypatch.setitem(fake.EFFECTS, "climate.set_temperature", whole)
    clock = SimulatedClock(at(10, 6))
    step = {"target_temp_step": 1} if says else {}
    window: Thing = ("binary_sensor.window", "living", "Raam", "off", "window", None)
    ha = make(clock, {"living": "Woonkamer"}, [thermostat(temperature=18.0, **step), window])
    hm = await begin(ha, clock, tmp_path)
    assert hm.learning is not None
    hm.learning.values[("heat_on_presence", "living", "*", "temperature")] = (20.5, 9.0, at(10, 6))
    try:
        await run_until(hm, clock, at(10, 19), 300)
        assert degrees(ha) == 20.0
        assert sum(1 for call in ha.calls if call[0] == "climate.set_temperature") <= 2
        await ha.simulate("binary_sensor.window", "on")
        await run_until(hm, clock, at(10, 19, 10), 60)
        assert degrees(ha) == 12.0
    finally:
        await hm.stop()


async def test_the_fan_goes_off_also_after_an_update_during_the_shower(tmp_path: Path) -> None:
    """R3-P2-38: what HouseMind put on itself was only in its memory; the fan ran for days."""
    clock = SimulatedClock(at(10, 12))
    fan: Thing = ("fan.bath", "bath", "Ventilator", "off", None, {})
    damp: Thing = (
        "sensor.bath", "bath", "Vocht", "85", "humidity", {"unit_of_measurement": "%"},
    )  # fmt: skip
    ha = make(clock, {"bath": "Badkamer"}, [fan, damp])
    hm = await begin(ha, clock, tmp_path)
    await run_until(hm, clock, at(10, 12, 5), 30)
    assert ha.states["fan.bath"].state == "on"
    await hm.stop()
    hm = await begin(ha, clock, tmp_path)
    try:
        await ha.simulate("sensor.bath", "50")
        await run_until(hm, clock, at(10, 12, 10), 30)
        assert ha.states["fan.bath"].state == "off"
        await run_until(hm, clock, at(10, 12, 12), 30)
        assert not await hm.db.get_setting("fans_on")
        # One that somebody put on themselves is theirs.
        await ha.simulate("fan.bath", "on")
        await run_until(hm, clock, at(10, 12, 20), 60)
        assert ha.states["fan.bath"].state == "on"
    finally:
        await hm.stop()


# -- the heat pump before the peak (R3-P2-39) ----------------------------------------------------

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)  # 13:00 there
PUMP = "climate.heat_pump"


def rows(now: datetime) -> list[Slot]:
    """Four cheap hours, two dear ones, and an ordinary price after that."""
    return [
        Slot(now + i * QUARTER, 0.60 if 16 <= i < 24 else 0.20, 0.0, 0.0, 400.0) for i in range(144)
    ]


async def _pump(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[HouseMind, Any, Any]:
    clock = SimulatedClock(T0)
    ha = load_demo_house("energy_home", clock, "nl").ha
    await ha.simulate(PUMP, "heat", {"temperature": 20.0, "current_temperature": 20.0})
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    await hm.set_house_setting("consent_learning", True)
    all_autonomous(hm)
    energy = hm.energy
    assert energy is not None and hm.world is not None and hm.learning is not None
    energy.since = clock.now() - timedelta(days=15)
    area = hm.model.area_of(PUMP)
    room = area.id if area is not None else "_house"
    hm.learning.steps[("energy_heat_pump", room)] = Step.AUTONOMOUS
    hm.learning.values[("heat_on_presence", room, "*", "temperature")] = (20.0, 9.0, T0)
    start = energy.start_state(hm.world.states, T0)
    plan = make_plan(rows(T0), start, energy.settings, T0)
    monkeypatch.setattr(type(energy), "replan", lambda self, *a, **k: self.plan)
    energy.plan = plan
    [step] = [s for s in plan.steps if s.device == "heat_pump"]
    assert step.start < T0 + timedelta(hours=3) < step.end
    return hm, ha, clock


async def test_the_heat_pump_goes_back_when_housemind_pauses_or_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hm, ha, clock = await _pump(tmp_path, monkeypatch)
    assert hm.energy is not None
    await run_until(hm, clock, T0 + timedelta(hours=2, minutes=10), 300)
    assert degrees(ha, PUMP) == 21.0 and hm.energy.has_set(PUMP)
    # Home Assistant itself puts it back when HouseMind goes silent (E8.16).
    back = {"entity_id": PUMP, "action": "climate.set_temperature", "data": {"temperature": 20.0}}
    assert back in hm.energy.fallback()
    await hm.pause(60)
    await run_until(hm, clock, clock.now() + timedelta(minutes=2), 30)
    assert degrees(ha, PUMP) == 20.0 and not hm.energy.has_set(PUMP)
    await hm.pause(None)
    await run_until(hm, clock, clock.now() + timedelta(minutes=50), 60)
    assert degrees(ha, PUMP) == 21.0
    await hm.stop()
    assert degrees(ha, PUMP) == 20.0


async def test_the_heat_pump_goes_back_when_the_peak_begins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hm, ha, clock = await _pump(tmp_path, monkeypatch)
    try:
        await run_until(hm, clock, T0 + timedelta(hours=4, minutes=5), 300)
        assert degrees(ha, PUMP) == 20.0
        sent = [c[2]["temperature"] for c in ha.calls if c[1] == PUMP]
        assert sent == [21.0, 20.0]  # there and back, nothing in between
    finally:
        await hm.stop()


async def test_the_step_of_the_heat_pump_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Observeren it only looks, whatever step the heating of the room has – and it counts
    there, so the row does not stay empty."""
    hm, ha, clock = await _pump(tmp_path, monkeypatch)
    try:
        assert hm.learning is not None
        for one in [p for p in hm.learning.steps if p[0] == "energy_heat_pump"]:
            hm.learning.steps[one] = Step.OBSERVE
        await run_until(hm, clock, T0 + timedelta(hours=3), 300)
        assert degrees(ha, PUMP) == 20.0
        seen = await hm.db.fetchall(
            "SELECT outcome FROM decisions WHERE entity_id = ? AND trace LIKE '%energy_heat_pump%'",
            (PUMP,),
        )
        assert seen and {r["outcome"] for r in seen} <= {"observed", "proposed"}
    finally:
        await hm.stop()


def _planned(lived: tuple[bool, ...]) -> Plan:
    start = Start(has_heat_pump=True, heat_base=20.0, young=False, house_loss=0.02, lived=lived)
    return make_plan(rows(T0), start, EnergySettings(), T0)


def test_no_warmth_is_promised_while_the_house_sleeps() -> None:
    [step] = _planned(()).steps
    assert step.end - step.start == timedelta(hours=2)
    [later] = _planned(tuple(i >= 11 for i in range(144))).steps  # up at a quarter to three
    assert later.start == T0 + 11 * QUARTER and later.end == step.end
    assert not _planned(tuple(i >= 14 for i in range(144))).steps  # half an hour stores nothing


def test_the_rhythm_says_when_people_are_up() -> None:
    from housemind.brain.rhythm import Rhythm

    rhythm, day = Rhythm(), DayType.WORKDAY

    def up(hour: int, minute: int = 0) -> bool:
        return rhythm.lived_in(datetime(2026, 11, 10, hour, minute, tzinfo=ZONE), day)

    assert [up(5), up(7), up(22), up(23)] == [False, True, True, False]  # the clock's
    rhythm.wake["workday"], rhythm.bed["workday"] = [390, 390, 390], [660, 660, 660]
    rhythm.leave["workday"], rhythm.back["workday"] = [480, 480, 480], [1050, 1050, 1050]
    assert [up(6), up(7), up(12), up(18), up(23, 30)] == [False, True, False, True, False]


# -- a meter that slips (R3-P2-35) ---------------------------------------------------------------


def test_a_counter_that_says_nought_for_a_moment() -> None:
    meter = Counted({"in": 1000.0})
    assert meter.read({"in": 1000.1}, 0.25) == {"in": pytest.approx(0.1)}
    assert meter.read({"in": 0.0}, 0.25) == {}
    assert meter.read({"in": 1000.3}, 0.25) == {"in": pytest.approx(0.2)} and meter.late == {"in"}
    assert meter.read({"in": 1000.4}, 0.25) == {"in": pytest.approx(0.1)} and not meter.late
    # One that really began again – every night, or a new meter – counts on from there.
    assert meter.read({"in": 0.0}, 0.25) == {}
    assert meter.read({"in": 0.2}, 0.25) == {"in": pytest.approx(0.2)} and not meter.late
    assert meter.read({"in": 0.5}, 0.25) == {"in": pytest.approx(0.3)}
    # One that jumps further than any house can use was wrong, and so is the way back.
    assert meter.read({"in": 5000.0}, 0.25) == {}
    assert meter.read({"in": 0.6}, 0.25) == {}
    assert meter.read({"in": 0.7}, 0.25) == {"in": pytest.approx(0.1)}


def test_the_power_from_a_counter_that_slips() -> None:
    now, rates = datetime(2026, 11, 10, 12, tzinfo=UTC), Rates()

    def note(minute: int, value: float) -> None:
        moment = now + timedelta(minutes=minute)
        rates.note(moment, {"in": State("in", str(value), {}, moment)}, ["in"])

    for minute, value in ((0, 1000.0), (3, 1000.05), (4, 0.0), (5, 1000.08)):
        note(minute, value)
    assert rates.watts(["in"]) == pytest.approx(960, abs=10)
    for minute, value in ((6, 0.0), (7, 0.02), (10, 0.07)):
        note(minute, value)
    assert rates.watts(["in"]) == pytest.approx(1050, abs=10)


# -- what it saved (R3-P2-02) --------------------------------------------------------------------


def _days(saves: float, seed: int, spring: bool = False) -> list[dict[str, Any]]:
    """Two weeks without HouseMind and four with it, saving this share; each day differs a little
    by itself. ``spring``: afterwards it gets warm, as no day of the first weeks was."""
    luck, first, out = random.Random(seed), date(2026, 11, 2), []
    for i in range(42):
        planning = i >= 14
        cold = max(0.0, (12 - i * 0.4 if spring else 9) + luck.uniform(-3, 3))
        sun = max(0.0, (2 + i * 0.4 if spring else 4) + luck.uniform(-2, 2))
        kwh = (6 + 0.9 * cold - 0.4 * sun) * luck.gauss(1.0, 0.06) + (
            3.0 if spring and planning else 0
        )
        price = luck.uniform(0.22, 0.3)
        out.append(
            {
                "day": (first + timedelta(days=i)).isoformat(),
                "import_kwh": max(0.5, kwh),
                "car_kwh": 0.0,
                "export_kwh": 0.0,
                "degree_days": cold,
                "solar_kwh": sun,
                "avg_price": price,
                "cost": max(0.5, kwh) * price * (1 - saves if planning else 1),
                "planning": planning,
            }
        )
    return out


def _said(days: list[dict[str, Any]]) -> tuple[float, float | None]:
    model = fit(days)
    assert model is not None
    after, saved = [d for d in days if d["planning"]], 0.0
    for d in after:
        found = expected_for(model, d)
        assert found is not None
        d["baseline_kwh"], d["baseline_cost"] = found
        saved += found[1] - d["cost"]
    return saved, uncertainty(model, after)


def test_a_house_where_nothing_was_done_saved_nothing() -> None:
    """It said that May cost € 28 too much. In hardly any house HouseMind says so now."""
    wrong = 0
    for seed in range(60):
        saved, miss = _said(_days(0.0, seed))
        assert miss is not None
        wrong += abs(saved) > miss
    assert wrong <= 6
    for seed in range(10):
        saved, miss = _said(_days(0.0, seed, spring=True))
        assert miss is None  # other weather than it ever saw: it does not know


def test_a_real_saving_is_said() -> None:
    sure = 0
    for seed in range(20):
        saved, miss = _said(_days(0.25, seed))
        assert miss is not None and saved > 0
        sure += saved > miss
    assert sure >= 18


# -- what a second look at these repairs found ---------------------------------------------------


@pytest.mark.parametrize("device_class", ["door", "opening", "window"])
@pytest.mark.parametrize(
    ("room", "name"),
    [
        ("Slaapkamer", "Raam slaapkamer"),
        ("Bedroom", "Bedroom window"),
        ("Schlafzimmer", "Schlafzimmerfenster"),
        ("Badkamer", "Badkamerraam contact"),
        ("Chambre", "Fenêtre chambre"),
        ("Woonkamer", "Raamcontact"),
        ("Dormitorio", "Ventana"),
    ],
)
async def test_a_window_is_a_window_whatever_its_contact_says(
    tmp_path: Path, device_class: str, room: str, name: str
) -> None:
    """Many contacts call themselves a door or an opening, whatever they hang on: an open window
    lowers the heating all the same (R3-P2-36 took that away)."""
    clock = SimulatedClock(at(10, 12))
    contact: Thing = ("binary_sensor.c", "a", name, "off", device_class, None)
    ha = make(clock, {"a": room}, [contact])
    hm = await begin(ha, clock, tmp_path)
    try:
        assert "binary_sensor.c" in hm.openings
        assert "binary_sensor.c" not in hm.doors_inside | hm.doors_unsure
    finally:
        await hm.stop()


async def test_a_contact_that_says_nothing_is_asked_about(tmp_path: Path) -> None:
    clock = SimulatedClock(at(10, 12))
    things: list[Thing] = [
        ("binary_sensor.a", "a", "Contact", "off", "door", None),
        ("binary_sensor.b", "a", "Contact 2", "off", "opening", None),
        ("binary_sensor.c", "a", "Slaapkamerdeur", "off", "door", None),
        # What its maker calls it says nothing: its own name does, or else the question.
        ("binary_sensor.door_window_sensor_2", "b", "Deur woonkamer naar hal", "off", "door", None),
        ("binary_sensor.d", "b", "Door/Window Sensor", "off", "door", None),
    ]
    rooms = {"a": "Slaapkamer", "b": "Woonkamer", "h": "Hal"}
    hm = await begin(make(clock, rooms, things), clock, tmp_path)
    try:
        assert hm.doors_unsure == {"binary_sensor.a", "binary_sensor.d"}
        assert hm.doors_inside == {"binary_sensor.c", "binary_sensor.door_window_sensor_2"}
    finally:
        await hm.stop()


def test_a_small_counter_that_says_nothing_twice(  # 40 kWh, from a new plug
) -> None:
    """0 twice, and then where it was: no 40 kWh in a quarter. One that really began again counts
    from there."""
    counted = Counted()
    counted.read({"a": 40.1, "b": 40.1}, 0.25)
    for _ in range(2):
        counted.read({"a": 0.0, "b": 0.0}, 0.25)
    assert counted.read({"a": 40.3, "b": 0.4}, 0.25) == {"a": pytest.approx(0.2), "b": 0.4}
    assert counted.read({"a": 40.5, "b": 0.9}, 0.25) == {"a": pytest.approx(0.2), "b": 0.5}
