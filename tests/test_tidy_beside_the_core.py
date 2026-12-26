"""The hourly round of the Check-up never makes a lamp wait (E14.1, E16.1, audit P2-40): in a big
house with a lot broken its rules took up to seconds, on the same loop as the quick reactions.
Now they run beside it, on a copy that stands on its own, and do not go through the whole house
for each broken thing. Each test fails without it; what it checks is its docstring."""

from __future__ import annotations

import asyncio
import random
import threading
import time as timer
from dataclasses import fields, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain import naming, tidy
from housemind.core.clock import SimulatedClock
from housemind.core.model import Device, Entity, HouseModel, State
from housemind.demo.houses import load_demo_house
from housemind.ha.adapter import HAConfigEntry
from housemind.ha.fake import FakeHomeAssistant
from housemind.runtime import HouseMind, Paths
from tests.test_speed_big_house import grow

ROOT = Path(__file__).resolve().parents[1]
NOON = datetime(2026, 12, 25, 11, 0, tzinfo=UTC)


async def _start(
    tmp_path: Path, copies: int = 1, away: float = 0.0
) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    clock = SimulatedClock(NOON)
    house = load_demo_house("extended", clock, "nl")
    grow(house.ha, copies, clock.now())
    picked, gone = random.Random(1), clock.now() - timedelta(days=3)
    for entity_id, state in list(house.ha.states.items()):
        if entity_id.startswith(("sensor.", "switch.", "light.")) and picked.random() < away:
            house.ha.states[entity_id] = replace(state, state="unavailable", last_changed=gone)
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path), set())
    await hm.start(autorun=False)
    await clock.advance(16 * 60)
    return hm, clock, house.ha


def _broken_references(hm: HouseMind, monkeypatch: pytest.MonkeyPatch, count: int) -> None:
    """So many automations that point to something that is gone."""
    real = hm._tidy_configured
    extra = [
        tidy.Configured(
            f"automation.a{n}", f"A{n}", "automation", (f"entity:sensor.kitchen_old_{n}_power",)
        )
        for n in range(count)
    ]
    monkeypatch.setattr(hm, "_tidy_configured", lambda states: [*real(states), *extra])


async def _longest_wait(work: Any) -> float:
    """How long the loop did nothing else while this ran, at most (in ms)."""
    waits, running = [0.0], True

    async def beat() -> None:
        last = timer.perf_counter()
        while running:
            await asyncio.sleep(0)
            now = timer.perf_counter()
            waits.append((now - last) * 1000)
            last = now

    beating = asyncio.create_task(beat())
    await asyncio.sleep(0)
    await work()
    running = False
    await beating
    return max(waits)


@pytest.mark.parametrize("rules", ["the check-up", "names"])
async def test_the_core_goes_on_while_the_rules_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rules: str
) -> None:
    """The rules – what is broken, or which names could be clearer – take as long as it takes the
    core to do a hundred other things: they end only when it did. On the loop of the core that
    never happens. No clock in it, so a busy computer changes nothing."""
    hm, _, _ = await _start(tmp_path)
    ticked = threading.Event()
    waited: list[bool] = []
    module = tidy if rules == "the check-up" else naming
    real = module.find

    def slow(*args: Any, **kw: Any) -> Any:
        waited.append(ticked.wait(20))
        return real(*args, **kw)

    monkeypatch.setattr(module, "find", slow)
    work = asyncio.create_task(hm.tidy_round() if module is tidy else hm.naming_look())
    for _ in range(100):
        await asyncio.sleep(0.001)
    assert not work.done()
    ticked.set()
    await work
    assert waited and all(waited)
    await hm.stop()


async def test_a_big_messy_house_does_not_hold_up_the_core(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nearly 5000 entities, hundreds away and forty automations that point to what is gone: the
    longest the core waits for a round is far below what a person notices. It was 800 ms on a
    fast computer. The best of a few rounds counts: a busy computer slows some, never all."""
    hm, _, _ = await _start(tmp_path, copies=34, away=0.1)
    assert len(hm.model.entities) > 4500
    _broken_references(hm, monkeypatch, 40)
    waits = []
    for _ in range(5):
        waits.append(await _longest_wait(hm.tidy_round))
        if waits[-1] < 100:
            break
    assert min(waits) < 100, [round(w) for w in waits]
    assert sum(f.kind == "missing_ref" for f in hm.tidy_findings) >= 40
    await hm.stop()


def test_a_broken_thing_costs_no_walk_through_the_house() -> None:
    """The rules look at the house once: in a house four times as big, with four times as much
    broken, they do not take sixteen times as long. Counted in what they read, not in time."""

    class Counting(dict[str, Entity]):
        walks = 0

        def __iter__(self) -> Any:
            Counting.walks += 1
            return super().__iter__()

        def values(self) -> Any:
            Counting.walks += 1
            return super().values()

        def items(self) -> Any:
            Counting.walks += 1
            return super().items()

    def walks(size: int) -> int:
        model, states = HouseModel(), {}
        rows = Counting()
        for n in range(size):
            entity_id = f"sensor.power_of_{'abcdefghij'[n % 10]}{n}x"
            rows[entity_id] = Entity(entity_id, f"r{n}", f"Power {n}", platform="p")
            value = "unavailable" if n % 5 == 0 else "1"
            states[entity_id] = State(entity_id, value, {}, NOON - timedelta(days=3))
        model.entities = rows
        entries = [HAConfigEntry(f"e{n}", "p", f"P{n}", "loaded") for n in range(size // 20)]
        configured = [
            tidy.Configured(f"automation.a{n}", "A", "automation", (f"entity:sensor.gone_{n}",))
            for n in range(size // 20)
        ]
        Counting.walks = 0
        tidy.find(model, states, entries, configured, set(), NOON, {}, set(states))
        return Counting.walks

    assert walks(400) == walks(100)


async def test_the_copy_stands_on_its_own(tmp_path: Path) -> None:
    """What changes in the house while the rules work – a device that comes or goes, another room,
    a lamp left alone – does not change the copy; and what is worked out in the copy stays there."""
    hm, _, _ = await _start(tmp_path)
    model = hm.model
    model.in_area("living")  # the rooms are worked out once, and kept
    copy = model.apart()
    before = {f.name: repr(getattr(copy, f.name)) for f in fields(copy) if f.name[0] != "_"}
    assert copy == model
    for field in fields(model):
        if field.name[0] != "_":
            assert getattr(copy, field.name) is not getattr(model, field.name), field.name
    model.entities["light.new"] = Entity("light.new", "r-new", "Nieuw")
    model.devices["d-new"] = Device("d-new", "Nieuw")
    model.areas.clear()
    model.left_alone.add("light.new")
    model.labels.clear()
    assert {f.name: repr(getattr(copy, f.name)) for f in fields(copy) if f.name[0] != "_"} == before
    assert copy._room_of is not model._room_of and copy._rooms is None
    await hm.stop()


async def test_what_was_switched_off_while_the_rules_work_does_not_come_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The administrator says yes to 'Uitzetten' while a round is working on the house as it was:
    the card does not come back with a button for what is already off. An automation that was
    switched off here does not come back either, at any later round."""
    hm, _, _ = await _start(tmp_path)
    await hm.tidy_round()
    double, light = "sensor.garage_door_openings_2", "automation.attic_light_night"
    go, busy = threading.Event(), threading.Event()
    real = tidy.find

    def slow(*args: Any, **kw: Any) -> Any:
        found = real(*args, **kw)
        busy.set()
        go.wait(20)
        return found

    monkeypatch.setattr(tidy, "find", slow)
    work = asyncio.create_task(hm.tidy_round())
    await asyncio.to_thread(busy.wait, 20)
    assert (await hm.tidy_off(f"duplicate:{double}", "demo-user-1"))["ok"]
    assert (await hm.tidy_off(f"missing_ref:{light}", "demo-user-1"))["ok"]
    go.set()
    await work
    assert not {double, light} & {f.target for f in hm.tidy_findings}
    await hm.tidy_round()
    assert not {double, light} & {f.target for f in hm.tidy_findings}
    await hm.stop()
