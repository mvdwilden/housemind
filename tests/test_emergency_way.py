"""The emergency's own way (E9.7, E9.8, E9.14, E9.22; audit of 0.4.58): whatever hangs, breaks or
drops away, the lamps go on, everybody hears it, and it is over when it is over. Each test fails
on 0.4.58."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from housemind.brain import alarm_reaction
from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, State
from housemind.demo.houses import load_demo_house
from housemind.ha.adapter import ActionResult
from housemind.ha.fake import FakeHomeAssistant
from housemind.runtime import HouseMind, Paths
from housemind.safety.emergency import Emergency
from housemind.safety.gate import ActionRequest, Layer
from tests.helpers import until

ROOT = Path(__file__).resolve().parents[1]
EVENING = datetime(2026, 12, 21, 19, 0, tzinfo=UTC)
SMOKE = "binary_sensor.hall_smoke"
ALARM = "alarm_control_panel.home"


async def start(
    tmp_path: Path, clock: SimulatedClock | None = None, before: Callable[[Any], None] | None = None
) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    clock = clock or SimulatedClock(EVENING)
    house = load_demo_house("extended", clock, "nl")
    if before is not None:
        before(house.ha)
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    for i in (1, 2):
        await hm.db.execute(
            "INSERT OR REPLACE INTO people(user_id, display_name, level, consents, created) "
            "VALUES(?,?,?,?,?)",
            (f"demo-user-{i}", f"Resident {i}", 3, json.dumps({}), clock.now().isoformat()),
        )
    await hm._refresh_people()
    return hm, clock, house.ha


def lamps(ha: FakeHomeAssistant) -> list[str]:
    """Every lamp itself: a group that only gathers lamps is none."""
    return [e for e in ha.states if e.startswith("light.") and e != "light.garden_lights"]


async def first_message(ha: FakeHomeAssistant, topic: str, since: float) -> float:
    """How long until the first message about it left."""
    while not told(ha, topic) and time.monotonic() - since < 6:  # noqa: ASYNC110 - what is measured
        await asyncio.sleep(0.02)
    assert told(ha, topic)
    return time.monotonic() - since


def told(ha: FakeHomeAssistant, topic: str) -> list[tuple[Any, ...]]:
    return [n for n in ha.notifications if n[3].get("tag") == topic]


def never_answers(ha: FakeHomeAssistant, *silent: str) -> None:
    real = ha.call_action

    async def call(action: str, entity_id: str, data: dict[str, Any] | None = None) -> ActionResult:
        if entity_id in silent:
            await asyncio.sleep(3600)
        return await real(action, entity_id, data)

    ha.call_action = call  # type: ignore[method-assign]


async def test_devices_that_never_answer_hold_up_nothing(tmp_path: Path) -> None:
    """Three lamps that never answer: every other lamp goes on and the message leaves within two
    seconds, says how many went on, and tells later which did not respond."""
    hm, _clock, ha = await start(tmp_path)
    for lamp in lamps(ha):
        await ha.call_action("light.turn_off", lamp)
    silent = ("light.hall", "light.kitchen", "light.toilet")
    never_answers(ha, *silent)
    began = time.monotonic()
    await ha.simulate(SMOKE, "on")
    assert await first_message(ha, f"emergency:{SMOKE}", began) < 2.0
    assert "lampen aangedaan" in told(ha, f"emergency:{SMOKE}")[0][2]
    assert all(ha.states[e].state == "on" for e in lamps(ha) if e not in silent)
    await hm.stop()


async def test_what_did_not_respond_is_told_without_a_sound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("housemind.safety.gate._EMERGENCY_ANSWER_S", 1.5)
    hm, _clock, ha = await start(tmp_path)
    never_answers(ha, "light.kitchen")
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    messages = told(ha, f"emergency:{SMOKE}")
    assert "1 lamp reageert niet" not in messages[0][2]
    assert "1 lamp reageert niet" in messages[-1][2]
    assert messages[-1][3]["push"]["sound"] == "none"
    assert messages[0][3]["push"].get("sound") != "none"
    await hm.stop()


async def test_a_phone_that_hangs_holds_up_no_other_phone(tmp_path: Path) -> None:
    hm, _clock, ha = await start(tmp_path)
    real = ha.notify
    services = sorted({s for p in hm._people for s in p.notify_services})
    assert len(services) >= 2

    async def notify(service: str, *rest: Any) -> Any:
        if service == services[0]:
            await asyncio.sleep(3600)
        return await real(service, *rest)

    ha.notify = notify  # type: ignore[method-assign]
    began = time.monotonic()
    await ha.simulate(SMOKE, "on")
    assert await first_message(ha, f"emergency:{SMOKE}", began) < 2.0
    assert told(ha, f"emergency:{SMOKE}")[0][0] == services[1]
    await hm.stop()


@pytest.mark.parametrize("disk", ["full", "stuck"])
async def test_a_full_or_stuck_disk_stops_no_emergency(tmp_path: Path, disk: str) -> None:
    hm, _clock, ha = await start(tmp_path)
    kept = {
        name: getattr(hm.db, name)
        for name in ("execute", "execute_insert", "set_setting", "transaction", "fetchone")
    }

    async def broken(*_a: Any, **_k: Any) -> Any:
        if disk == "stuck":
            await asyncio.sleep(3600)
        raise sqlite3.OperationalError("database or disk is full")

    for name in kept:
        setattr(hm.db, name, broken)
    began = time.monotonic()
    change = asyncio.create_task(ha.simulate(SMOKE, "on"))
    assert await first_message(ha, f"emergency:{SMOKE}", began) < 3.5
    await until(lambda: len(told(ha, f"emergency:{SMOKE}")) >= 4)
    phones = [n[0] for n in told(ha, f"emergency:{SMOKE}")]
    assert len(phones) == 4 and len(set(phones)) == 4  # every phone, once
    assert all(ha.states[e].state == "on" for e in lamps(ha))
    assert hm.status.emergency is Emergency.SMOKE
    for name, real in kept.items():
        setattr(hm.db, name, real)
    change.cancel()
    await asyncio.gather(change, return_exceptions=True)
    await hm.stop()


async def test_a_fault_in_another_part_stops_no_emergency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hm, _clock, ha = await start(tmp_path)

    real = type(hm.world).on_change  # type: ignore[union-attr]

    def broken(self: Any, change: Any, *rest: Any) -> Any:
        if change.entity_id == SMOKE:
            raise ValueError("a fault in the world view")
        return real(self, change, *rest)

    monkeypatch.setattr(type(hm.world), "on_change", broken)
    with pytest.raises(ValueError):  # the queue logs it; the emergency went ahead of it
        await ha.simulate(SMOKE, "on")
    await hm.settled()
    assert told(ha, f"emergency:{SMOKE}")
    assert all(ha.states[e].state == "on" for e in lamps(ha))
    await hm.stop()


async def test_an_emergency_does_not_wait_for_its_turn(tmp_path: Path) -> None:
    """An ordinary change hangs on a lamp that does not answer; meanwhile smoke."""
    hm, _clock, ha = await start(tmp_path)
    stuck = asyncio.Event()

    async def ordinary(change: Any) -> None:
        if change.entity_id == SMOKE:
            await stuck.wait()

    ha._state_listeners.insert(0, ordinary)
    change = asyncio.create_task(ha.simulate(SMOKE, "on"))
    await until(lambda: told(ha, f"emergency:{SMOKE}"), 5)
    assert told(ha, f"emergency:{SMOKE}") and hm.status.emergency is Emergency.SMOKE
    before = len(ha.notifications)
    ha._state_listeners.remove(ordinary)
    stuck.set()
    await change  # its turn: nothing for a second time
    await hm.settled()
    assert len(ha.notifications) == before
    await hm.stop()


async def test_over_while_home_assistant_was_away_is_over(tmp_path: Path) -> None:
    """The smoke was gone before Home Assistant came back: nobody told so, and 0.4.58 stayed in
    an emergency for good – no lamp could be switched any more."""
    hm, clock, ha = await start(tmp_path)
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    await ha.drop()
    await clock.advance(60)
    ha.states[SMOKE] = replace(ha.states[SMOKE], state="off", last_changed=clock.now())
    await ha.come_back()
    await hm.settled()
    assert hm.status.emergency is None and hm.status.orb != "emergency"
    assert f"emergency:{SMOKE}" not in hm._raised
    decision = await hm.gate.submit(  # type: ignore[union-attr]
        ActionRequest(Layer.PERSON, "light.hall", "light.turn_off", {}, "x", created_at=clock.now())
    )
    assert decision.executed
    await hm.stop()


async def test_a_detector_taken_away_during_its_alarm_is_over_after_two_hours(
    tmp_path: Path,
) -> None:
    hm, clock, ha = await start(tmp_path)
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    await ha.remove_entity(SMOKE)
    await clock.advance(60)
    await hm.tick()
    await clock.advance(60)
    await hm.tick()
    assert hm.status.emergency is Emergency.SMOKE  # careful for a while
    for _ in range(5):
        await clock.advance(30 * 60)
        await hm.tick()
    await hm.settled()
    assert hm.status.emergency is None
    await hm.stop()


async def test_smoke_goes_on_over_a_restart_of_housemind(tmp_path: Path) -> None:
    """Its message is still open from before the restart: the house is in an emergency all the
    same, not back to normal."""
    clock = SimulatedClock(EVENING)
    hm, clock, ha = await start(tmp_path, clock)
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    await hm.stop()
    await clock.advance(30)

    def still_on(house: Any) -> None:
        house.states[SMOKE] = replace(house.states[SMOKE], state="on")

    hm, clock, ha = await start(tmp_path, clock, still_on)
    await hm.settled()
    assert hm.status.emergency is Emergency.SMOKE
    assert all(ha.states[e].state == "on" for e in lamps(ha))
    await ha.simulate(SMOKE, "off")
    await hm.settled()
    assert hm.status.emergency is None and f"emergency:{SMOKE}" not in hm._raised
    await hm.stop()


async def test_an_alarm_going_off_at_the_start_is_not_missed(tmp_path: Path) -> None:
    def goes_off(house: Any) -> None:
        house.states[ALARM] = replace(house.states[ALARM], state="triggered")

    hm, _clock, ha = await start(tmp_path, None, goes_off)
    await hm.settled()
    assert f"alarm:{ALARM}" in hm._raised
    assert all(ha.states[e].state == "on" for e in lamps(ha))
    await ha.simulate(ALARM, "disarmed")
    assert f"alarm:{ALARM}" not in hm._raised and not hm.security.going
    await hm.stop()


async def test_the_burglar_alarm_waits_for_no_device_either(tmp_path: Path) -> None:
    hm, _clock, ha = await start(tmp_path)
    never_answers(ha, "light.dining_table", "light.driveway")
    began = time.monotonic()
    await ha.simulate(ALARM, "triggered")
    assert await first_message(ha, f"alarm:{ALARM}", began) < 2.0
    assert ha.states["light.toilet"].state == "on"
    assert alarm_reaction.screen(hm, "nl") is not None
    await hm.stop()


async def test_a_smoke_alarm_a_camera_hears_is_a_whole_emergency(tmp_path: Path) -> None:
    """The red tablet, the emergency number, the red Vesta and nothing else switched – as with a
    detector – until the camera heard nothing for a while."""
    from housemind.brain import security

    hm, clock, ha = await start(tmp_path)
    sound = "event.hall_sound"
    hm.model.entities[sound] = Entity(
        sound,
        "r-sound",
        "Gang geluid",
        "device.hall_camera",
        "hall",
        capabilities={"event_types": ["smoke"]},
    )
    assert hm.world is not None and hm.gate is not None
    hm.world.states[sound] = ha.states[sound] = State(sound, "unknown", {}, clock.now())
    security.rebuild(hm)
    await ha.simulate(sound, clock.now().isoformat(), {"event_type": "smoke"})
    await hm.settled()
    assert hm.status.emergency is Emergency.SMOKE and hm.status.orb == "emergency"
    screen = alarm_reaction.screen(hm, "nl")
    assert screen is not None and screen["kind"] == "smoke"
    actions = told(ha, f"emergency:{sound}")[0][3]["actions"]
    assert any(a.get("uri") == "tel:112" for a in actions)
    await clock.advance(11 * 60)
    await hm.tick()
    assert hm.status.emergency is None and not hm.security.going
    await hm.stop()


async def test_a_lamp_out_of_reach_is_not_counted_as_on(tmp_path: Path) -> None:
    hm, _clock, ha = await start(tmp_path)
    for lamp in ("light.garden", "light.garage"):
        await ha.simulate(lamp, "unavailable")
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    text = told(ha, f"emergency:{SMOKE}")[-1][2]
    assert "Ik heb 17 lampen aangedaan" in text  # of the 19 of this house, a group its lamps
    assert "2 lampen reageren niet" in text
    await hm.stop()


async def test_a_device_that_overheats_is_told_within_the_two_minutes(tmp_path: Path) -> None:
    """E9.29 says two minutes: 0.4.58 only looked once a quarter of an hour."""
    hm, clock, ha = await start(tmp_path)
    fault = "binary_sensor.washer_overheat"
    ha.model.entities[fault] = Entity(
        fault, "r-heat", "Wasmachine oververhit", area_id="kitchen", device_class="problem"
    )
    await ha.add_entity(ha.model.entities[fault], State(fault, "off", {}, clock.now()))
    await hm._refresh_model()
    await hm.tick()
    await ha.simulate(fault, "on")
    for _ in range(5):
        await clock.advance(30)
        await hm.tick()
    assert any(t.endswith(fault) for t in hm._raised)
    await hm.stop()


async def test_smoke_is_heard_on_the_line_while_another_change_still_waits(
    tmp_path: Path,
) -> None:
    """The way in through Home Assistant's own connection: changes are handled one by one, and
    one that waits for a lamp that does not answer kept the smoke behind it waiting. Now smoke is
    told the moment it comes in."""
    from aiohttp.test_utils import TestServer

    from housemind.ha.websocket import WebSocketHomeAssistant
    from tests.ha_ws_server import FakeWsServer
    from tests.test_ha import TOKEN

    fake = FakeWsServer()
    server = TestServer(fake.app())
    await server.start_server()
    url = str(server.make_url("/api/websocket"))
    ha = WebSocketHomeAssistant(SimulatedClock(EVENING), TOKEN, url=url, timeout_s=5)
    await ha.connect()
    await ha.load_model()
    stuck, heard = asyncio.Event(), asyncio.Event()
    in_turn: list[str] = []

    async def slow(change: Any) -> None:
        in_turn.append(change.entity_id)
        await stuck.wait()

    ha.on_state_change(slow)
    ha.on_urgent_change(lambda change: heard.set() if change.new.state == "on" else None)
    try:
        for entity_id in ("light.lamp", SMOKE):
            now = datetime.now(UTC).isoformat()
            old, new = (
                {"entity_id": entity_id, "state": s, "attributes": {}, "last_changed": now}
                for s in ("off", "on")
            )
            await fake.push_state_changed(entity_id, old, new)
        await asyncio.wait_for(heard.wait(), 5)
        assert in_turn == ["light.lamp"]  # still busy with the lamp
    finally:
        stuck.set()
        await ha.close()
        await server.close()


async def test_a_sensor_without_a_room_still_says_where(tmp_path: Path) -> None:
    """A smoke detector Home Assistant has in no room said "Rook gemeten in de .": now the
    house, with the sensor's own name – in the reader's language."""

    def nowhere(ha: FakeHomeAssistant) -> None:
        entity = ha.model.entities[SMOKE]
        ha.model.entities[SMOKE] = replace(entity, area_id=None, device_id=None)

    hm, _clock, ha = await start(tmp_path, before=nowhere)
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    said = {n[2] for n in told(ha, f"emergency:{SMOKE}")}
    assert said and all("in de ." not in text and "{" not in text for text in said)
    assert any("in de woning (" in text for text in said), said
    await hm.stop()


# -- what a second pair of eyes found (round 2) ----------------------------------------------


async def dark_and_empty(hm: HouseMind, clock: SimulatedClock, ha: FakeHomeAssistant) -> None:
    """At night: no lamp on, nobody seen anywhere for half an hour."""
    for lamp in lamps(ha):
        await ha.simulate(lamp, "off")
    for entity_id, state in list(ha.states.items()):
        if entity_id.startswith("binary_sensor.") and state.state == "on":
            await ha.simulate(entity_id, "off")
    await clock.advance(1800)
    await minutes(hm, clock, 1)


async def minutes(hm: HouseMind, clock: SimulatedClock, count: float) -> None:
    for _ in range(round(count * 2)):
        await clock.advance(30)
        await hm.tick()
        await hm.settled()


def lit(ha: FakeHomeAssistant) -> int:
    return sum(ha.states[lamp].state == "on" for lamp in lamps(ha))


@pytest.mark.parametrize("first", [SMOKE, ALARM])
async def test_an_alarm_switched_off_during_a_fire_leaves_the_light_on(
    tmp_path: Path, first: str
) -> None:
    """Smoke and the burglar alarm together, in either order, and someone switches the alarm
    off: 0.4.58 made the house dark a minute later, with the smoke still there. Now it goes back
    a minute after the fire is over too (E9.7, E9.15)."""
    hm, clock, ha = await start(tmp_path)
    await dark_and_empty(hm, clock, ha)
    assert lit(ha) == 0
    for signal in (first, ALARM if first == SMOKE else SMOKE):
        await ha.simulate(signal, "triggered" if signal == ALARM else "on")
        await hm.settled()
        await clock.advance(5)
    every = len(lamps(ha))
    assert lit(ha) == every
    await ha.simulate(ALARM, "disarmed")
    await hm.settled()
    await minutes(hm, clock, 5)
    assert hm.status.emergency is Emergency.SMOKE and lit(ha) == every
    await ha.simulate(SMOKE, "off")
    await hm.settled()
    await minutes(hm, clock, 0.5)
    assert lit(ha) == every  # a detector that sounds again in a moment finds the light on
    await minutes(hm, clock, 2)
    if first == ALARM:  # before the alarm everything was off, and nobody is there
        assert lit(ha) == 0
    assert hm.security.back_at is None and not hm.security.before
    await hm.stop()


async def test_smoke_while_housemind_starts_reaches_every_phone(tmp_path: Path) -> None:
    """It listens before it is done starting, so it knows whose phones there are by then."""
    hm, clock, _ha = await start(tmp_path)
    await hm.settled()
    await hm.stop()
    await clock.advance(3600)
    house = load_demo_house("extended", clock, "nl")
    real, reads = house.ha.get_states, []

    async def get_states() -> dict[str, State]:
        reads.append(1)
        states = await real()
        if len(reads) == 1:  # read – and a moment later the detector goes
            house.ha.states[SMOKE] = replace(states[SMOKE], state="on", last_changed=clock.now())
        return states

    house.ha.get_states = get_states  # type: ignore[method-assign]
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    await hm.settled()
    assert hm.status.emergency is Emergency.SMOKE and lit(house.ha) == len(lamps(house.ha))
    phones = {n[0] for n in told(house.ha, f"emergency:{SMOKE}")}
    assert {"notify.mobile_app_phone_1", "notify.mobile_app_phone_2"} <= phones
    await hm.stop()


LEAK, TAP = "binary_sensor.leak_x", "valve.main_x"


@pytest.mark.parametrize("how", ["stuck", "jams"])
async def test_a_tap_that_does_not_close_is_told_to_everyone(tmp_path: Path, how: str) -> None:
    """Home Assistant says yes and the motor is stuck, or turns and jams: whoever got "I am
    closing the main tap" hears that it did not work – also someone HouseMind knows only by
    their phone. And when it is over, the message leaves every phone it reached."""

    def before(ha: Any) -> None:
        for tap in [e for e in ha.states if e.startswith("valve.")]:
            del ha.states[tap], ha.model.entities[tap]
        for entity_id, name, kind, state in (
            (LEAK, "Lek bijkeuken", "moisture", "off"),
            (TAP, "Hoofdkraan", "water", "open"),
        ):
            ha.model.entities[entity_id] = Entity(
                entity_id, f"r-{entity_id}", name, area_id="kitchen", device_class=kind
            )
            ha.states[entity_id] = State(entity_id, state, {}, EVENING)

    hm, clock, ha = await start(tmp_path, before=before)
    await hm.db.execute("DELETE FROM people WHERE user_id = 'demo-user-2'")
    await hm._refresh_people()
    real = ha.call_action

    async def call(action: str, entity_id: str, data: dict[str, Any] | None = None) -> ActionResult:
        return ActionResult(ok=True) if entity_id == TAP else await real(action, entity_id, data)

    ha.call_action = call  # type: ignore[method-assign]
    await ha.simulate(LEAK, "on")
    await hm.settled()
    if how == "jams":
        await ha.simulate(TAP, "closing")
        await minutes(hm, clock, 0.5)
        await ha.simulate(TAP, "open")
    await minutes(hm, clock, 3)
    topic = f"emergency:{LEAK}"
    last = {phone: text for phone, _title, text, _data in told(ha, topic)}
    assert len(last) == 4 and all("Draai de hoofdkraan dicht" in text for text in last.values())
    await ha.simulate(LEAK, "off")
    await hm.settled()
    assert {phone for phone, tag in ha.cleared if tag == topic} == set(last)
    await hm.stop()


async def test_a_tap_that_takes_its_time_is_no_failure(tmp_path: Path) -> None:
    """It says it still turns: neither done nor failed until it says more, five minutes at
    most."""
    hm, clock, ha = await start(tmp_path)
    assert hm.gate is not None
    tap = next(e for e in ha.states if e.startswith("valve."))
    real = ha.call_action

    async def call(action: str, entity_id: str, data: dict[str, Any] | None = None) -> ActionResult:
        if entity_id != tap:
            return await real(action, entity_id, data)
        await ha.simulate(tap, "closing")
        return ActionResult(ok=True)

    ha.call_action = call  # type: ignore[method-assign]
    request = ActionRequest(Layer.EMERGENCY, tap, "valve.close_valve", {}, "x", clock.now())
    for ends in ("closed", "closing"):
        hm.sending.last_not_done.clear()
        await ha.simulate(tap, "open")
        await hm.sending.record(await hm.gate.submit(replace(request, created_at=clock.now())))
        await minutes(hm, clock, 3)
        assert tap in hm.sending.waiting_for and tap not in hm.sending.last_not_done
        await ha.simulate(tap, ends)
        await minutes(hm, clock, 3)
        assert tap not in hm.sending.waiting_for
        assert (tap in hm.sending.last_not_done) is (ends == "closing")
    await hm.stop()


async def test_one_odd_device_costs_only_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A thermostat that says something impossible, a lamp nothing can be made of, a fault in
    what comes besides: every other lamp goes on and everybody hears it. On 0.4.58 one such
    thermostat kept the whole house dark and silent."""

    def before(ha: Any) -> None:
        heat = next(e for e in ha.states if e.startswith("climate."))
        odd = {**ha.states[heat].attributes, "hvac_modes": True}
        ha.states[heat] = replace(ha.states[heat], state="heat", attributes=odd)

    hm, _clock, ha = await start(tmp_path, before=before)
    for lamp in lamps(ha):
        await ha.simulate(lamp, "off")
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    assert lit(ha) == len(lamps(ha)) and told(ha, f"emergency:{SMOKE}")
    await ha.simulate(SMOKE, "off")
    await hm.settled()

    assert hm.emergencies is not None
    real, broken = hm.emergencies._device, lamps(ha)[0]

    def device(emergency: Emergency, entity: Entity, asked: set[str]) -> Any:
        if entity.entity_id == broken:
            raise ValueError("nothing can be made of this one")
        return real(emergency, entity, asked)

    def fail(*_: Any) -> Any:
        raise ValueError("odd")

    monkeypatch.setattr(hm.emergencies, "_device", device)
    monkeypatch.setattr(alarm_reaction, "fire_requests", fail)
    for lamp in lamps(ha):
        await ha.simulate(lamp, "off")
    ha.notifications.clear()
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    assert lit(ha) >= len(lamps(ha)) - 1 and told(ha, f"emergency:{SMOKE}")
    await hm.stop()


async def test_an_alarm_switched_off_while_home_assistant_was_away(tmp_path: Path) -> None:
    """Nobody heard it go off: the house goes back all the same, and the Logboek has it."""
    hm, clock, ha = await start(tmp_path)
    await dark_and_empty(hm, clock, ha)
    await ha.simulate(ALARM, "triggered")
    await hm.settled()
    assert lit(ha) == len(lamps(ha))
    await ha.drop()
    await clock.advance(60)
    ha.states[ALARM] = replace(ha.states[ALARM], state="disarmed", last_changed=clock.now())
    await ha.come_back()
    await hm.settled()
    await minutes(hm, clock, 2)
    assert lit(ha) == 0 and not hm.security.before and not hm.security.going
    rows = await hm.db.fetchall("SELECT state FROM alarm_log ORDER BY id")
    assert [r["state"] for r in rows].count("disarmed") == 1
    await hm.stop()


async def test_over_and_something_renamed_while_home_assistant_was_away(tmp_path: Path) -> None:
    """A device got another id, so HouseMind has to start anew – and does so only after an
    emergency. The detector that went quiet meanwhile ends it; 0.4.58 stayed in it for good and
    switched nothing any more."""
    hm, clock, ha = await start(tmp_path)
    await hm.db.set_setting("alarm_signal_lamps", ["light.kitchen"])  # kept by its old id
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    await ha.drop()
    await clock.advance(60)
    entity, state = ha.model.entities.pop("light.kitchen"), ha.states.pop("light.kitchen")
    ha.model.entities["light.keuken"] = replace(entity, entity_id="light.keuken")
    ha.states["light.keuken"] = replace(state, entity_id="light.keuken")
    ha.states[SMOKE] = replace(ha.states[SMOKE], state="off", last_changed=clock.now())
    await ha.come_back()
    await hm.settled()
    assert hm.gate is not None and hm.status.emergency is None and not hm.gate.state.alarm
    await minutes(hm, clock, 30)
    assert hm.restart_requested.is_set()
    await hm.stop()
