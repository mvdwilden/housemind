"""One device that says nothing holds up nobody else (final audit, R3-P1-04; E16.1, E12.2, E1.3).
Home Assistant tells what happens one thing after the other, and HouseMind waited up to half a
minute for one lamp before it looked at who came into the next room. The tests of the time itself
measure real seconds; everything else waits with ``settled``."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.core.clock import SimulatedClock, SystemClock
from housemind.core.model import Source
from housemind.ha.adapter import ActionResult
from housemind.ha.websocket import WebSocketHomeAssistant
from housemind.runtime import HouseMind
from housemind.safety import gate as gate_module
from housemind.server.views import gate_checks
from tests.helpers import until
from tests.own_house import DIM, at, begin, make, run_until

ROOMS = {"bath": "Badkamer", "kitchen": "Keuken", "toilet": "Toilet", "hal": "Hal"}
NORM_S = 0.5  # E16.1: from what is seen to the order
REAL_WAIT = getattr(gate_module, "ANSWER_S", 0.25)
Call = Callable[[str, str, dict[str, Any] | None], Awaitable[ActionResult]]


@pytest.fixture(autouse=True)
def as_in_the_house(monkeypatch: pytest.MonkeyPatch) -> None:
    """The other tests wait longer for an answer, so a busy computer changes nothing there."""
    monkeypatch.setattr(gate_module, "ANSWER_S", REAL_WAIT, raising=False)


async def _house(
    tmp_path: Path, lamps: int = 1, platform: str = "demo"
) -> tuple[HouseMind, SimulatedClock, Any]:
    things: list[Any] = [
        (f"light.{room}_{i}", room, f"Lamp {name} {i}", "off", None, DIM)
        for room, name in ROOMS.items()
        for i in range(lamps)
    ]
    things += [
        (f"binary_sensor.{r}", r, f"Beweging {n}", "off", "motion", None) for r, n in ROOMS.items()
    ]
    clock = SimulatedClock(at(10, 20))
    ha = make(clock, ROOMS, things, platform=platform)
    hm = await begin(ha, clock, tmp_path)
    await run_until(hm, clock, at(10, 20, 5))
    await hm.settled()
    return hm, clock, ha


def _slow(ha: Any, seconds: float, *silent: str, ok: bool = False) -> list[tuple[float, str]]:
    """These devices answer after this long, with a no; what was asked of whom, and when."""
    sent: list[tuple[float, str]] = []
    real: Call = ha.call_action

    async def call(action: str, entity_id: str, data: dict[str, Any] | None = None) -> ActionResult:
        sent.append((time.monotonic(), entity_id))
        if entity_id in silent:
            await asyncio.sleep(seconds)
            if not ok:
                return ActionResult(ok=False, error="timeout")
        return await real(action, entity_id, data)

    ha.call_action = call
    return sent


async def _one_by_one(ha: Any, *seen: tuple[str, str]) -> asyncio.Task[None]:
    """As ``ha/websocket.py`` does it: the next thing only when the one before is dealt with."""

    async def work() -> None:
        for entity_id, state in seen:
            await ha.simulate(entity_id, state)

    return asyncio.create_task(work())


async def _light_next_door(tmp_path: Path, lamps: int, *silent: str) -> dict[str, float]:
    """Someone into the bathroom, the kitchen and the toilet: after how many seconds the last two
    get their first order."""
    hm, _clock, ha = await _house(tmp_path, lamps)
    sent = _slow(ha, 3, *silent)
    began = time.monotonic()
    seen = [(f"binary_sensor.{r}", "on") for r in ("bath", "kitchen", "toilet")]
    await asyncio.wait_for(await _one_by_one(ha, *seen), 30)
    first = {room: min(t for t, e in sent if room in e) - began for room in ("kitchen", "toilet")}
    assert all(ha.states[f"light.{r}_{i}"].state == "on" for r in first for i in range(lamps))
    await hm.stop()
    return first


@pytest.mark.parametrize("lamps", [1, 8])
async def test_the_next_room_gets_its_light_at_once(tmp_path: Path, lamps: int) -> None:
    """Into the bathroom, whose lamps say nothing, and someone else into the kitchen and the
    toilet: light there within half a second. 0.5.0 waited as long as the lamp did.

    With eight silent lamps HouseMind waits 0.39 s of that on purpose. What is left is computing,
    and on a busy computer that takes longer (0.54 s on GitHub, 27-12-2026, for a version as fast
    as the one before). So the same is measured with lamps that answer: only a computer that is
    slow there gets more time here, never as much as one more wait."""
    waits = REAL_WAIT + (lamps - 1) * gate_module.NEXT_ANSWER_S
    assert waits < NORM_S
    plain = max((await _light_next_door(tmp_path / "plain", lamps)).values())
    silent = [f"light.bath_{i}" for i in range(lamps)]
    first = await _light_next_door(tmp_path / "silent", lamps, *silent)
    most = max(NORM_S, waits + min(10 * plain, REAL_WAIT))
    assert max(first.values()) < most, (first, plain)


async def _out_by_radio(
    tmp_path: Path, seconds: float
) -> tuple[HouseMind, Any, asyncio.Task[None]]:
    """An empty bathroom: its three lamps go off in one radio message (E3.28), and that message
    gets a no after so many seconds. Back while it is on its way."""
    hm, clock, ha = await _house(tmp_path, 3, platform="zwave_js")
    await ha.simulate("binary_sensor.bath", "on")
    await ha.simulate("binary_sensor.bath", "off")
    await hm.settled()
    assert [ha.states[f"light.bath_{i}"].state for i in range(3)] == ["on"] * 3
    under_way = asyncio.Event()

    async def multicast(on: bool, command_class: int, ids: list[str]) -> ActionResult:
        assert not on and len(ids) == 3
        under_way.set()
        await asyncio.sleep(seconds)
        return ActionResult(ok=False, error="timeout")

    ha.multicast = multicast

    async def rounds() -> None:
        while not under_way.is_set():
            await clock.advance(15)
            await hm.tick()

    task = asyncio.create_task(rounds())
    await asyncio.wait_for(under_way.wait(), 30)
    return hm, ha, task


async def test_a_zwave_message_nobody_answers(tmp_path: Path) -> None:
    """The same for lamps that go together in one radio message: the round goes on, someone in
    the kitchen has light at once, and without an answer they go out one by one after all."""
    hm, ha, rounds = await _out_by_radio(tmp_path, 2)
    began = time.monotonic()
    await ha.simulate("binary_sensor.kitchen", "on")
    await rounds
    assert time.monotonic() - began < NORM_S + 0.5
    assert all(ha.states[f"light.kitchen_{i}"].state == "on" for i in range(3))
    assert [ha.states[f"light.bath_{i}"].state for i in range(3)] == ["on"] * 3
    await hm.settled()
    assert [ha.states[f"light.bath_{i}"].state for i in range(3)] == ["off"] * 3
    await hm.stop()


async def test_the_logbook_says_it_did_not_happen(tmp_path: Path) -> None:
    """The house went on, and still says honestly what did not work: as soon as it is known, not
    counted as done, and "Gedaan" is not said while nobody answered."""
    hm, clock, ha = await _house(tmp_path)
    _slow(ha, 0.6, "light.bath_0")
    await ha.simulate("binary_sensor.bath", "on")
    asked = next(r for r in hm.recent.values() if r.decision.request.entity_id == "light.bath_0")
    assert asked.decision.executed
    assert gate_checks(hm, "nl", asked.decision)[-1]["state"] == "none"
    await hm.settled()
    kept = hm.recent[asked.id].decision
    assert (kept.outcome.value, kept.reason) == ("failed", "device_did_not_respond")
    assert gate_checks(hm, "nl", kept)[-1]["state"] == "stop"
    row = await hm.db.fetchone("SELECT outcome, reason FROM decisions WHERE id = ?", (asked.id,))
    assert row is not None and tuple(row) == ("failed", "device_did_not_respond")
    assert hm.sending.last_not_done["light.bath_0"] is kept
    assert hm.gate is not None
    assert "light.bath_0" not in hm.gate._last_change
    assert not any(n for (e, _), n in hm.gate._changes_today.items() if e == "light.bath_0")
    await clock.advance(60)
    await hm.tick()
    assert hm.recent[asked.id].decision is kept  # told once
    await hm.stop()


async def test_a_late_yes_is_a_yes(tmp_path: Path) -> None:
    """A lamp that answers after a second is simply on, and that was HouseMind, not a hand."""
    hm, clock, ha = await _house(tmp_path)
    _slow(ha, 0.6, "light.bath_0", ok=True)
    await ha.simulate("binary_sensor.bath", "on")
    await hm.settled()
    assert ha.states["light.bath_0"].state == "on"
    done = [r for r in hm.recent.values() if r.decision.request.entity_id == "light.bath_0"]
    assert [r.decision.outcome.value for r in done] == ["executed"]
    assert hm.gate is not None
    assert "light.bath_0" not in hm.gate.state.people_win_until
    await clock.advance(31)
    assert gate_checks(hm, "nl", done[0].decision)[-1]["state"] == "ok"
    await hm.stop()


async def test_one_device_gets_its_orders_in_order(tmp_path: Path) -> None:
    """On and then off, while the first was not answered: the off never comes before the on."""
    hm, clock, ha = await _house(tmp_path)
    sent = _slow(ha, 0.6, "light.bath_0", ok=True)
    assert hm.gate is not None
    for action in ("light.turn_on", "light.turn_off"):
        await hm.gate.submit(
            gate_module.ActionRequest(
                gate_module.Layer.HOUSE_RULE, "light.bath_0", action, created_at=clock.now()
            )
        )
        await clock.advance(5)
    await hm.settled()
    assert [a for a, e, _ in ha.calls if e == "light.bath_0"][-2:] == [
        "light.turn_on",
        "light.turn_off",
    ]
    assert sent[1][0] - sent[0][0] > 0.5
    assert ha.states["light.bath_0"].state == "off"
    await hm.stop()


async def test_who_asks_still_hears_what_came_of_it(tmp_path: Path) -> None:
    """A person who asked waits for the answer: "gedaan" is only said when it is so."""
    hm, _clock, ha = await _house(tmp_path)
    _slow(ha, 0.6, "light.bath_0")
    answer = await hm.talk("doe het licht in de badkamer aan", "nl", 3, "demo-user-1")
    assert not answer.get("done")
    said = answer["text"].lower()  # in one of her ways to say so
    assert any(word in said for word in ("reage", "lukt", "niet mee", "niet gelukt")), answer
    await hm.stop()


async def test_a_yes_on_a_phone_holds_up_nothing() -> None:
    """The real connection: someone taps "Doe het" and the lamp says nothing. What happens in the
    house goes on, and the next answer on a phone waits its turn."""
    ha = WebSocketHomeAssistant(SystemClock(), "x")
    ha._event_handlers = {1: "mobile_app_notification_action", 2: "state_changed"}
    order: list[str] = []
    go_on = asyncio.Event()

    async def pressed(data: dict[str, Any]) -> None:
        order.append(f"{data['action']} begint")
        await go_on.wait()
        order.append(f"{data['action']} klaar")

    async def changed(change: Any) -> None:
        order.append(change.entity_id)

    ha.on_notification_action(pressed)
    ha.on_state_change(changed)
    for name in ("eerste", "tweede"):
        await ha._handle_event({"id": 1, "event": {"data": {"action": name}}})
    state = {"entity_id": "binary_sensor.hal", "state": "on", "attributes": {}}
    data = {"entity_id": "binary_sensor.hal", "new_state": state, "old_state": None}
    await asyncio.wait_for(ha._handle_event({"id": 2, "event": {"data": data}}), 1)
    await until(lambda: "eerste begint" in order and "binary_sensor.hal" in order)
    assert order.count("binary_sensor.hal") == 1 and "eerste klaar" not in order
    go_on.set()
    await until(lambda: "tweede klaar" in order)
    assert [o for o in order if "." not in o] == [
        "eerste begint",
        "eerste klaar",
        "tweede begint",
        "tweede klaar",
    ]
    await ha.close()


async def test_a_round_of_the_brain_is_not_held_up_either(tmp_path: Path) -> None:
    """Lamps of an empty room that say nothing when they go off: the round goes on."""
    hm, clock, ha = await _house(tmp_path, 4)
    await ha.simulate("binary_sensor.bath", "on")
    await ha.simulate("binary_sensor.bath", "off")
    await hm.settled()
    _slow(ha, 2, *(f"light.bath_{i}" for i in range(4)))
    longest = 0.0
    until = clock.now() + timedelta(minutes=30)
    while clock.now() < until:
        await clock.advance(30)
        began = time.monotonic()
        await hm.tick()
        longest = max(longest, time.monotonic() - began)
    assert longest < 1.5
    await hm.stop()


# -- what waited never goes over what came later --------------------------------------------------


async def _off_waits_behind_on(tmp_path: Path) -> tuple[HouseMind, SimulatedClock, Any]:
    """HouseMind's own "on", not answered yet, and its own "off" that waits for that."""
    hm, clock, ha = await _house(tmp_path)
    real: Call = ha.call_action
    first = True

    async def call(action: str, entity_id: str, data: dict[str, Any] | None = None) -> ActionResult:
        nonlocal first
        if entity_id == "light.bath_0" and first:
            first = False
            await asyncio.sleep(0.8)
        return await real(action, entity_id, data)

    ha.call_action = call
    assert hm.gate is not None
    for action in ("light.turn_on", "light.turn_off"):
        done = await hm.gate.submit(
            gate_module.ActionRequest(
                gate_module.Layer.HOUSE_RULE, "light.bath_0", action, created_at=clock.now()
            )
        )
        assert done.executed
        await hm.sending.record(done, hm.world.states.get("light.bath_0") if hm.world else None)
        await clock.advance(5)
    return hm, clock, ha


def _asked(ha: Any) -> list[str]:
    return [a for a, e, _ in ha.calls if e == "light.bath_0"]


async def test_what_someone_asks_goes_before_what_waited(tmp_path: Path) -> None:
    """A person asks for light while HouseMind's own "off" still waits behind its "on": that old
    "off" is not sent any more. It put them in the dark a second later."""
    hm, _clock, ha = await _off_waits_behind_on(tmp_path)
    answer = await hm.talk("doe het licht in de badkamer aan", "nl", 3, "demo-user-1")
    assert answer.get("done"), answer
    await hm.settled()
    assert ha.states["light.bath_0"].state == "on"
    assert "light.turn_off" not in _asked(ha)
    old = next(
        r.decision
        for r in hm.recent.values()
        if r.decision.request.action == "light.turn_off"
        and r.decision.request.entity_id == "light.bath_0"
    )
    assert (old.outcome.value, old.reason) == ("denied", "overtaken")
    await hm.stop()


async def test_a_hand_goes_before_what_waited(tmp_path: Path) -> None:
    """The same with the switch on the wall."""
    hm, _clock, ha = await _off_waits_behind_on(tmp_path)
    for state in ("off", "on"):
        await ha.simulate("light.bath_0", state, by=Source.PHYSICAL)
    await hm.settled()
    assert "light.turn_off" not in _asked(ha)
    assert ha.states["light.bath_0"].state == "on"
    await hm.stop()


async def test_of_what_waited_only_the_newest_goes(tmp_path: Path) -> None:
    """A lamp that says nothing for a while does not get everything of that while afterwards."""
    hm, clock, ha = await _off_waits_behind_on(tmp_path)
    assert hm.gate is not None
    for action in ("light.turn_on", "light.turn_off") * 4:
        await hm.gate.submit(
            gate_module.ActionRequest(
                gate_module.Layer.HOUSE_RULE, "light.bath_0", action, created_at=clock.now()
            )
        )
        await clock.advance(5)
    await hm.settled()
    assert _asked(ha) == ["light.turn_on", "light.turn_off"]
    await hm.stop()


@pytest.mark.parametrize("what", ["alarm", "burglary"])
async def test_danger_goes_before_what_waited(tmp_path: Path, what: str) -> None:
    """Smoke or a burglar while an "off" waits: the light stays as the alarm put it."""
    hm, _clock, ha = await _off_waits_behind_on(tmp_path)
    assert hm.gate is not None
    if what == "alarm":
        hm.gate.state.alarm = "smoke"
    else:
        hm.gate.state.burglary = lambda: True
    await hm.settled()
    assert "light.turn_off" not in _asked(ha)
    await hm.stop()


async def test_a_radio_message_that_failed_does_not_come_back_over_a_hand(tmp_path: Path) -> None:
    """Someone still sits there and wants the light: off and on at the switch while the message
    is on its way. When it turns out to have failed, the lamps are not put out one by one."""
    hm, ha, rounds = await _out_by_radio(tmp_path, 1.5)
    await rounds
    for state in ("off", "on"):
        for i in range(3):
            await ha.simulate(f"light.bath_{i}", state, by=Source.PHYSICAL)
    await hm.settled()
    assert [ha.states[f"light.bath_{i}"].state for i in range(3)] == ["on"] * 3
    await hm.stop()


async def test_a_late_no_teaches_nothing(tmp_path: Path) -> None:
    """A lamp that refuses, seconds later: nobody could keep that light on or put it out, so it
    counts for nothing (E4.7, 20.9). It taught "people keep it like this" six times over."""
    hm, clock, ha = await _house(tmp_path)
    _slow(ha, 0.35, "light.bath_0")
    for _ in range(3):
        await ha.simulate("binary_sensor.bath", "on")
        await hm.settled()
        await ha.simulate("binary_sensor.bath", "off")
        await run_until(hm, clock, clock.now() + timedelta(minutes=25))
        await hm.settled()
    rows = await hm.db.fetchall(
        "SELECT outcome FROM decisions WHERE entity_id = 'light.bath_0'"
        " AND action = 'light.turn_on'"
    )
    assert rows and {str(r["outcome"]) for r in rows} == {"failed"}
    assert hm.learning is not None
    kept = [k for k in hm.learning.counts if k[1] == "bath" and k[3] == "kept"]
    assert not kept
    assert not hm.learning.setbacks.get(("light_on_entry", "bath"))
    await hm.stop()


async def test_a_boiler_that_refused_is_not_ours(tmp_path: Path) -> None:
    """What HouseMind set goes back later. A boiler that said no was never set (E8.16)."""
    boiler = {
        "temperature": 50,
        "current_temperature": 48,
        "min_temp": 40,
        "max_temp": 65,
        "operation_list": ["eco"],
        "supported_features": 3,
    }
    clock = SimulatedClock(at(10, 12))
    things: list[Any] = [("water_heater.boiler", "bath", "Boiler", "eco", None, boiler)]
    ha = make(clock, {"bath": "Badkamer"}, things)
    hm = await begin(ha, clock, tmp_path)
    _slow(ha, 0.6, "water_heater.boiler")
    assert hm.gate is not None and hm.world is not None
    decision = await hm.gate.submit(
        gate_module.ActionRequest(
            gate_module.Layer.PLANNER,
            "water_heater.boiler",
            "water_heater.set_temperature",
            {"temperature": 60},
            "skill:energy_boiler",
            skill="energy_boiler",
            area_id="bath",
            created_at=clock.now(),
        )
    )
    assert decision.executed
    await hm.sending.record(decision, hm.world.states.get("water_heater.boiler"))
    assert hm.energy is not None and hm.energy.own is not None
    await hm.settled()
    assert not hm.energy.own.items
    await hm.stop()
