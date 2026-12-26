"""On Informed the Energy tab gives a tip now and then (E8.18, audit P3-03): one at a time, only
when there is something to say, never about the home battery or the car, and never a
notification. Each test fails without it; what it checks is its docstring."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from housemind.server import views
from tests.test_energy_screens import _snap, start


async def _with(hm: Any, solar: float, prices: list[float | None]) -> None:
    """The coming hours look like this: so much sun, and these prices, hour after hour."""
    assert hm.energy is not None and hm.world is not None
    plan = hm.energy.plan or hm.energy.replan(hm.world.states, hm.clock.now())
    hours = len(prices)
    slots = [
        replace(slot, solar_w=solar, house_w=300.0, buy=prices[(i // 4) % hours])
        for i, slot in enumerate(plan.slots)
    ]
    hm.energy.plan = replace(plan, slots=slots)


@pytest.mark.parametrize(
    "solar,prices,tip",
    [
        (4000.0, [0.25], "zon over"),
        (0.0, [0.25, 0.25, -0.03, -0.03, 0.25, 0.25], "negatief"),
        (4000.0, [0.25, 0.25, -0.03, 0.25], "zon over"),  # two: Informed hears the first
        (4000.0, [None], "zon over"),  # a house without prices by the hour
    ],
)
async def test_informed_gets_one_tip(
    tmp_path: Path, solar: float, prices: list[float | None], tip: str
) -> None:
    """Sun to spare, or a negative price that comes: one tip on Informed. Involved sees them all,
    Carefree sees nothing of energy, and nobody gets a message about it."""
    hm, _, _ = await start(tmp_path)
    await _with(hm, solar, prices)
    before = len(await hm.db.fetchall("SELECT id FROM notifications"))
    one, two, three = [await _snap(hm, level) for level in (1, 2, 3)]
    assert "energy" not in one
    [said] = two["energy"]["tips"]
    assert tip in said and three["energy"]["tips"][0] == said
    assert len(three["energy"]["tips"]) == 1 + (len(prices) == 4)
    # The rest of Informed stays as it is: no plan, no costs (E8.18).
    assert "chart" not in two["energy"] and "costs" not in two["energy"]
    assert len(await hm.db.fetchall("SELECT id FROM notifications")) == before
    await hm.stop()


async def test_no_tip_when_there_is_nothing_to_say(tmp_path: Path) -> None:
    """No sun to spare and ordinary prices: no tip, and no empty heading. A full home battery or
    a car at the charge point is never a reason: HouseMind does not steer them (E8.4)."""
    hm, _, _ = await start(tmp_path)
    await _with(hm, 0.0, [0.25, 0.10, 0.40])
    assert (await _snap(hm, 2))["energy"]["tips"] == []
    await hm.stop()


async def test_a_tip_for_tomorrow_says_so_in_every_language(tmp_path: Path) -> None:
    """It is evening and the sun comes tomorrow: the tip names the day, in four languages."""
    hm, clock, _ = await start(tmp_path)
    assert hm.energy is not None and hm.world is not None
    await clock.advance(21 * 3600)  # eleven in the evening
    hm.energy.replan(hm.world.states, clock.now(), force=True)
    await _with(hm, 0.0, [0.25])
    assert hm.energy.plan is not None
    slots = [
        replace(s, solar_w=3000.0 if 36 <= i < 44 else 0.0)
        for i, s in enumerate(hm.energy.plan.slots)
    ]
    hm.energy.plan = replace(hm.energy.plan, slots=slots)
    for lang, day in (("nl", "morgen"), ("en", "tomorrow"), ("de", "morgen"), ("fr", "demain")):
        found = await views.energy(hm, lang, 2)
        assert found is not None and len(found["tips"]) == 1
        assert day in found["tips"][0].lower(), found["tips"]
    await hm.stop()
