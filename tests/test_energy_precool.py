"""A heat pump that cools takes part as well (E8.10, audit P2-12): before an expensive peak it
makes the house a little cooler within the comfort band, by the same rule as preheating. One
that neither heats nor cools stores nothing, and is not drawn as if it did."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.energy.model import EnergySettings, Slot
from housemind.energy.plan import Start, make_plan
from housemind.energy.prices import QUARTER
from housemind.knowledge.catalog import Catalog
from housemind.runtime import HouseMind, Paths
from housemind.safety.gate import ActionRequest, Layer
from housemind.server import views
from tests.test_skills import EVENING, Rig, _by

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 7, 14, 10, 0, tzinfo=UTC)
PUMP = "climate.heat_pump"


def rows(now: datetime) -> list[Slot]:
    """Four cheap hours, two dear ones, and an ordinary price after that."""
    return [
        Slot(now + i * QUARTER, 0.60 if 16 <= i < 24 else 0.20, 0.0, 0.0, 400.0) for i in range(144)
    ]


def test_the_plan_cools_ahead_as_it_heats_ahead() -> None:
    start = Start(has_heat_pump=True, heat_base=24.0, young=False, house_loss=0.02)
    [warm] = make_plan(rows(T0), start, EnergySettings(), T0).steps
    cooling = Start(has_heat_pump=True, heat_base=24.0, young=False, house_loss=0.02, cooling=True)
    [cold] = make_plan(rows(T0), cooling, EnergySettings(), T0).steps
    assert (warm.action, cold.action) == ("preheat", "precool")
    assert (cold.start, cold.end, cold.value) == (warm.start, warm.end, 1.0)


async def _house(tmp_path: Path, state: str) -> tuple[HouseMind, SimulatedClock]:
    clock = SimulatedClock(T0)
    ha = load_demo_house("energy_home", clock, "nl").ha
    await ha.simulate(PUMP, state, {"temperature": 24.0, "current_temperature": 24.0})
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    assert hm.energy is not None and hm.world is not None
    hm.energy.since = clock.now() - timedelta(days=15)
    start = hm.energy.start_state(hm.world.states, T0)
    hm.energy.plan = make_plan(rows(T0), start, hm.energy.settings, T0)
    return hm, clock


@pytest.mark.parametrize(("state", "shift"), [("heat", 1.0), ("cool", -1.0), ("off", 0.0)])
async def test_only_a_heat_pump_that_works_stores_something(
    tmp_path: Path, state: str, shift: float
) -> None:
    hm, clock = await _house(tmp_path, state)
    assert hm.energy is not None and hm.energy.plan is not None
    await clock.advance(3 * 3600)  # the two hours before the peak
    assert hm.energy.heat_offset(PUMP) == shift
    assert any(s.device == "heat_pump" for s in hm.energy.plan.steps) == bool(shift)
    await hm.stop()


async def test_the_screen_says_precooling(tmp_path: Path) -> None:
    hm, _ = await _house(tmp_path, "cool")
    for lang, word in (
        ("nl", "voorkoelen"),
        ("en", "precool"),
        ("de", "vorkühlen"),
        ("fr", "prérefroidir"),
    ):
        shown = await views.energy(hm, lang, 3)
        assert shown is not None
        [block] = [b for b in shown["blocks"] if b["row"] == "heat_pump"]
        assert block["action"] == "precool" and block["label"] == word
        what = {x["what"].lower() for x in shown["steps"] if x["device"] == "heat_pump"}
        assert len(what) == 1 and next(iter(what)).startswith(word[:7])
    await hm.stop()


async def test_the_room_gets_a_little_cooler_and_only_while_it_cools(catalog: Catalog) -> None:
    rig = Rig(catalog, "family_home", EVENING - timedelta(hours=3))
    await rig.set("climate.living", "cool", temperature=24.0, current_temperature=24.0)
    assert not _by(rig.run(), "climate.living")

    def asked(entity_id: str, wanted: float, now: datetime) -> ActionRequest:
        data = {"temperature": wanted}
        return ActionRequest(
            Layer.PLANNER, entity_id, "climate.set_temperature", data, skill="energy_heat_pump"
        )

    rig.engine.store_request = asked
    rig.engine.heat_offset = lambda entity_id: -1.0
    [ahead] = _by(rig.run(), "climate.living")
    assert ahead.data == {"temperature": 23.0} and ahead.skill == "energy_heat_pump"
    rig.engine.heat_offset = lambda entity_id: 1.0  # the plan of a house that heats
    assert not _by(rig.run(), "climate.living")
