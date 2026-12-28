"""Done is only done when it is so (E1.8, E9.8; design 4.1, step 6; audit of 0.4.58): Home
Assistant's "yes" says that an order was valid, not that a lamp without power went on."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.carried_out import carried_out
from housemind.core.clock import SimulatedClock
from housemind.core.model import State
from housemind.demo.houses import load_demo_house
from housemind.ha.adapter import ActionResult
from housemind.ha.fake import FakeHomeAssistant
from housemind.runtime import HouseMind, Paths
from housemind.safety.gate import ActionRequest, Decision, Layer, Outcome
from tests.test_emergency_way import start as with_phones

ROOT = Path(__file__).resolve().parents[1]
EVENING = datetime(2026, 12, 21, 19, 0, tzinfo=UTC)


async def start(tmp_path: Path) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    clock = SimulatedClock(EVENING)
    demo = load_demo_house("extended", clock, "nl")
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    return hm, clock, demo.ha


def deaf(ha: FakeHomeAssistant, monkeypatch: pytest.MonkeyPatch, *deaf_ones: str) -> None:
    """Devices that say yes and do nothing, as Home Assistant does for a jammed motor."""
    real = ha.call_action

    async def call_action(action: str, entity_id: str, data: dict[str, Any]) -> ActionResult:
        if entity_id in deaf_ones:
            return ActionResult(True)
        return await real(action, entity_id, data)

    monkeypatch.setattr(ha, "call_action", call_action)


async def ask(hm: HouseMind, entity_id: str, action: str) -> Decision:
    assert hm.gate is not None and hm.world is not None
    request = ActionRequest(
        Layer.PERSON, entity_id, action, {}, "person:vesta", created_at=hm.clock.now()
    )
    decision = await hm.gate.submit(request)
    await hm.sending.record(decision, hm.world.states.get(entity_id))
    return decision


async def kept(hm: HouseMind) -> tuple[str, str | None]:
    row = await hm.db.fetchone("SELECT outcome, reason FROM decisions ORDER BY id DESC LIMIT 1")
    assert row is not None
    return str(row["outcome"]), row["reason"]


async def test_a_lamp_that_does_nothing_was_not_put_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lamp said yes and stayed off: a quarter of a minute later Logboek and "Waarom niet?"
    say that it did not respond. HouseMind does not keep trying."""
    hm, clock, ha = await start(tmp_path)
    deaf(ha, monkeypatch, "light.hall")
    assert (await ask(hm, "light.hall", "light.turn_on")).outcome is Outcome.EXECUTED
    assert await kept(hm) == ("executed", None)
    before = len(ha.calls)
    await clock.advance(30)
    await hm.tick()
    assert await kept(hm) == ("failed", "device_did_not_respond")
    assert hm.status.decisions[-1].outcome is Outcome.FAILED
    assert hm.sending.last_not_done["light.hall"].reason == "device_did_not_respond"
    assert "light.hall" not in {e for _, e, _ in ha.calls[before:]} and not hm.sending.waiting_for
    await hm.stop()


async def test_a_lamp_that_answers_late_or_is_switched_again_did_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It went on after a few seconds and someone put it off again: it did what was asked."""
    hm, clock, ha = await start(tmp_path)
    deaf(ha, monkeypatch, "light.hall")
    await ask(hm, "light.hall", "light.turn_on")
    await clock.advance(5)
    await ha.simulate("light.hall", "on")
    await ha.simulate("light.hall", "off")
    await clock.advance(30)
    await hm.tick()
    assert await kept(hm) == ("executed", None)
    await hm.stop()


async def test_a_lamp_out_of_reach_is_not_done_at_once(tmp_path: Path) -> None:
    """Home Assistant takes an order for a lamp without power too. HouseMind does not send it,
    and says so."""
    hm, _clock, ha = await start(tmp_path)
    await ha.simulate("light.hall", "unavailable")
    before = len(ha.calls)
    decision = await ask(hm, "light.hall", "light.turn_on")
    assert (decision.outcome, decision.reason) == (Outcome.FAILED, "device_unreachable")
    assert len(ha.calls) == before
    for lang in ("nl", "en", "de", "fr"):
        assert "gate.reason" not in hm.languages.text(lang, "gate.reason.device_unreachable")
    await hm.stop()


async def test_the_main_tap_that_stays_open_at_a_leak_is_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Water in the utility room and the tap jams: the message asks someone to close it, instead of
    leaving "Ik draai de hoofdkraan dicht" standing there."""
    hm, clock, ha = await with_phones(tmp_path)
    deaf(ha, monkeypatch, "valve.water_main")
    await ha.simulate("binary_sensor.utility_leak", "on")
    await hm.settled()
    shown = [n for n in ha.notifications if "Lekkage" in str(n)]
    assert "Ik draai de hoofdkraan dicht" in str(shown[-1])
    for _ in range(4):
        await clock.advance(30)
        await hm.tick()
        await hm.settled()
    shown = [n for n in ha.notifications if "Lekkage" in str(n)]
    assert "Draai de hoofdkraan dicht als dat kan" in str(shown[-1])
    assert "Ik draai" not in str(shown[-1])
    await hm.stop()


@pytest.mark.parametrize(
    ("action", "data", "state", "attributes", "did"),
    [
        ("light.turn_on", {}, "on", {}, True),
        ("light.turn_on", {}, "off", {}, False),
        ("light.turn_on", {}, "off", {"assumed_state": True}, None),
        ("light.turn_on", {}, "unavailable", {}, False),
        ("light.turn_on", {}, "unknown", {}, None),
        ("media_player.turn_off", {}, "standby", {}, True),
        ("media_player.volume_set", {"volume_level": 0.2}, "playing", {}, None),
        ("cover.close_cover", {}, "closing", {}, True),
        ("cover.close_cover", {}, "open", {}, False),
        ("cover.set_cover_position", {"position": 40}, "open", {"current_position": 42}, True),
        ("cover.set_cover_position", {"position": 40}, "open", {"current_position": 90}, False),
        ("cover.set_cover_position", {"position": 40}, "open", {}, None),
        ("lock.lock", {}, "unlocked", {}, False),
        ("lock.lock", {}, "jammed", {}, False),
        ("valve.close_valve", {}, "open", {}, False),
        ("climate.set_temperature", {"temperature": 19}, "heat", {"temperature": 19.5}, True),
        ("climate.set_temperature", {"temperature": 19}, "heat", {"temperature": 16}, False),
        ("climate.set_temperature", {"temperature": 19}, "heat", {}, None),
        ("climate.set_hvac_mode", {"hvac_mode": "heat"}, "heat", {}, True),
        ("alarm_control_panel.alarm_arm_away", {}, "arming", {}, True),
        ("alarm_control_panel.alarm_arm_away", {}, "disarmed", {}, False),
        ("number.set_value", {"value": 4000}, "3950", {}, True),
        ("select.select_option", {"option": "eco"}, "boost", {}, False),
        ("scene.turn_on", {}, "2026-12-21T19:00:00", {}, None),
        ("button.press", {}, "2026-12-21T19:00:00", {}, None),
    ],
)
def test_only_a_clear_answer_counts(
    action: str, data: dict[str, Any], state: str, attributes: dict[str, Any], did: bool | None
) -> None:
    """What cannot be seen is neither done nor failed."""
    entity_id = f"{action.split('.')[0]}.x"
    request = ActionRequest(Layer.PERSON, entity_id, action, data, "x")
    now = EVENING + timedelta(minutes=1)
    assert carried_out(request, State(entity_id, state, attributes, now)) is did


def test_in_an_emergency_on_its_way_is_not_there_yet() -> None:
    """A curtain that closes is as good as closed; a main tap that turns during a leak is not:
    it may jam halfway (E9.8)."""
    now = EVENING + timedelta(minutes=1)
    for layer, done in ((Layer.PLANNER, True), (Layer.EMERGENCY, False)):
        close = ActionRequest(layer, "valve.x", "valve.close_valve", {}, "x")
        assert carried_out(close, State("valve.x", "closing", {}, now)) is done
        assert carried_out(close, State("valve.x", "closed", {}, now)) is True
        up = ActionRequest(layer, "cover.x", "cover.open_cover", {}, "x")
        assert carried_out(up, State("cover.x", "opening", {}, now)) is done
