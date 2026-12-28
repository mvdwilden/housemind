"""What a test did goes back (E17.5, E17.11, E17.12, audit P2-35), also when HouseMind restarts
in the middle of it: a thermostat its temperature, its preset or its two limits, a curtain its
half-open position, a lamp its colour – and what someone changed meanwhile stays. Each test
fails without it; what it checks is its docstring."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.undo import as_left, ask_too, dump_way, read_way, way_back
from housemind.core.model import Entity, Source, State
from housemind.runtime import HouseMind
from housemind.safety.gate import ActionRequest, Layer, Outcome
from tests.test_real_house_counts import _house

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
THERMOSTAT, CURTAIN = "climate.living", "cover.living_curtain"
SET, PRESET = "climate.set_temperature", "climate.set_preset_mode"


def _temperature(ha: Any, entity_id: str = THERMOSTAT) -> Any:
    return ha.states[entity_id].attributes.get("temperature")


def _wants(hm: HouseMind, monkeypatch: pytest.MonkeyPatch, *wants: tuple[str, str, Any]) -> None:
    """In this test HouseMind would do this in the living room."""
    asked = [
        ActionRequest(
            Layer.PLANNER, e, a, d, skill="keep_temperature", created_at=NOW, area_id="living"
        )
        for e, a, d in wants
    ]
    monkeypatch.setattr(hm, "_test_requests", lambda area, chosen: list(asked))


async def _again(hm: HouseMind, ha: Any) -> HouseMind:
    again = HouseMind(hm.clock, ha, hm.paths)
    await again.start(autorun=False)
    return again


async def _open(hm: HouseMind) -> list[Any]:
    return [dict(r) for r in await hm.db.fetchall("SELECT * FROM tests WHERE back != ''")]


async def test_the_thermostat_goes_back_after_a_restart(tmp_path: Path) -> None:
    """'Het huis slaapt' in the living room, for real: the thermostat goes to 17 degrees and the
    curtains close. HouseMind restarts within the minute: 20.5 degrees again, and open."""
    hm, _, ha = await _house(tmp_path)
    await hm.test_play("nl", "living", ["sleep"], "u")
    assert _temperature(ha) == 17.0 and ha.states[CURTAIN].state == "closed"
    await hm.stop()
    again = await _again(hm, ha)
    assert _temperature(ha) == 20.5 and ha.states[CURTAIN].state == "open"
    assert await _open(again) == []
    await again.stop()


@pytest.mark.parametrize("says", [17.0, 17.2, 17.5, 16.6])
async def test_a_thermostat_that_rounds_still_goes_back(tmp_path: Path, says: float) -> None:
    """It shows its own steps, whole degrees or Fahrenheit: that is the test's, nobody's hand –
    after a restart and after the minute."""
    hm, clock, ha = await _house(tmp_path)
    await hm.test_play("nl", "living", ["sleep"], "u")
    await ha.simulate(THERMOSTAT, "heat", {"temperature": says}, Source.PHYSICAL)
    await hm.stop()
    again = await _again(hm, ha)
    assert _temperature(ha) == 20.5
    assert again.world is not None  # and HouseMind knows that it is
    assert again.world.states[THERMOSTAT].attributes["temperature"] == 20.5
    await again.test_play("nl", "living", ["sleep"], "u")
    await ha.simulate(THERMOSTAT, "heat", {"temperature": says}, Source.PHYSICAL)
    await clock.advance(61)
    await again.settled()
    assert _temperature(ha) == 20.5
    await again.stop()


@pytest.mark.parametrize("state,degrees", [("heat", 23), ("heat", 15), ("off", 17)])
async def test_what_someone_did_during_the_restart_stays(
    tmp_path: Path, state: str, degrees: float
) -> None:
    """While HouseMind was away someone set the thermostat, or turned it off: so it stays."""
    hm, _, ha = await _house(tmp_path)
    await hm.test_play("nl", "living", ["sleep"], "u")
    await hm.stop()
    await ha.simulate(THERMOSTAT, state, {"temperature": degrees}, Source.PHYSICAL)
    again = await _again(hm, ha)
    assert (ha.states[THERMOSTAT].state, _temperature(ha)) == (state, degrees)
    assert ha.states[CURTAIN].state == "open"  # the rest goes back
    await again.stop()


async def test_a_knob_turned_in_the_minute_stays(tmp_path: Path) -> None:
    """Someone turns the knob of the thermostat to 23 during the test: only its temperature
    changes, so Home Assistant names nobody. It stays at 23, and the panel says so."""
    hm, clock, ha = await _house(tmp_path)
    await hm.test_play("nl", "living", ["sleep"], "u")
    await ha.simulate(THERMOSTAT, "heat", {"temperature": 23}, Source.PHYSICAL)
    await clock.advance(61)
    await hm.settled()
    assert _temperature(ha) == 23
    [play] = hm.test_view("nl", "living", [])["plays"]
    line = next(x for x in play["lines"] if x.get("icon") == "thermostat")
    assert line["state"] == "left"
    await hm.stop()


async def test_a_hand_in_the_minute_also_counts_after_a_restart(tmp_path: Path) -> None:
    """Someone dims the lamp of the test themselves, and then HouseMind restarts: the lamp is
    still on, as the test left it, but it is theirs now."""
    hm, _, ha = await _house(tmp_path)
    lamp = "light.living_reading"
    await hm.test_play("nl", "living", ["someone", "dark"], "u")
    await ha.simulate(lamp, "on", {"brightness": 250}, Source.PERSON)
    for _ in range(50):  # kept beside the next change from Home Assistant
        if not any(r["entity_id"] == lamp for r in await _open(hm)):
            break
    await hm.stop()
    again = await _again(hm, ha)
    assert ha.states[lamp].state == "on"
    assert ha.states["light.living_ceiling"].state == "off"
    await again.stop()


async def test_a_quarter_on_the_heating_goes_back_after_a_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Loop zelf rond on the heating: HouseMind sets it twice in the test. After a restart the
    thermostat is as before the first time."""
    hm, _, ha = await _house(tmp_path)
    assert hm.gate is not None
    monkeypatch.setattr(hm.gate, "_last_change", {})
    await hm.test_quarter("living", "climate", 60, "u")
    for degrees in (21.5, 22.5):
        hm.gate._last_change.clear()
        request = ActionRequest(
            Layer.PLANNER, THERMOSTAT, SET, {"temperature": degrees}, skill="keep_temperature",
            created_at=hm.clock.now(), area_id="living",
        )  # fmt: skip
        previous = ha.states[THERMOSTAT]
        await hm.sending.record(await hm.gate.submit(request), previous)
        assert _temperature(ha) == degrees
    await hm.stop()
    again = await _again(hm, ha)
    assert _temperature(ha) == 20.5 and again.test_running("nl") == []
    await again.stop()


async def test_a_heat_pump_gets_its_preset_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Everyone away for long: a heat pump goes to its own 'away'. After the test it is on the
    preset it had – not set to a temperature while 'away' stays on. Also after a restart."""

    def prepare(ha: Any) -> None:
        state = ha.states[THERMOSTAT]
        own = {"preset_mode": "none", "preset_modes": ["none", "away"], "temperature": 21}
        ha.states[THERMOSTAT] = replace(
            state, state="heat_cool", attributes={**state.attributes, **own}
        )

    hm, clock, ha = await _house(tmp_path, prepare=prepare)
    _wants(hm, monkeypatch, (THERMOSTAT, PRESET, {"preset_mode": "away"}))
    await hm.test_play("nl", "living", ["away"], "u")
    assert ha.states[THERMOSTAT].attributes["preset_mode"] == "away"
    await clock.advance(61)
    await hm.settled()
    assert ha.states[THERMOSTAT].attributes["preset_mode"] == "none"
    await hm.test_play("nl", "living", ["away"], "u")
    assert ha.states[THERMOSTAT].attributes["preset_mode"] == "away"
    await hm.stop()
    again = await _again(hm, ha)
    assert ha.states[THERMOSTAT].attributes["preset_mode"] == "none"
    await again.stop()


async def test_what_can_not_go_back_is_never_tested(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A thermostat on a programme HouseMind may never choose, and one set to a temperature it
    may never set: neither could go back, so the test leaves them and says why."""

    def prepare(ha: Any) -> None:
        state = ha.states[THERMOSTAT]
        own = {"preset_mode": "Party", "preset_modes": ["Party", "away"], "temperature": 3}
        ha.states[THERMOSTAT] = replace(state, attributes={**state.attributes, **own})

    hm, _, ha = await _house(tmp_path, prepare=prepare)
    for action, data in ((PRESET, {"preset_mode": "away"}), (SET, {"temperature": 19})):
        _wants(hm, monkeypatch, (THERMOSTAT, action, data))
        await hm.test_play("nl", "living", ["away"], "u")
        assert ha.states[THERMOSTAT].attributes["preset_mode"] == "Party"
        assert _temperature(ha) == 3
        play = max(hm._plays.values(), key=lambda p: p.id)
        assert not play.tries and "niet terugzetten" in play.skipped[0]["why"]
    await hm.stop()


async def test_it_goes_back_when_the_day_is_full(tmp_path: Path) -> None:
    """A thermostat changes at most ten times a day. The test was the tenth: it still goes back."""
    hm, clock, ha = await _house(tmp_path)
    assert hm.gate is not None
    hm.gate._changes_today[(THERMOSTAT, hm.clock.now().date().isoformat())] = 9
    await hm.test_play("nl", "living", ["sleep"], "u")
    assert _temperature(ha) == 17.0
    await clock.advance(61)
    await hm.settled()
    assert _temperature(ha) == 20.5
    await hm.stop()


async def test_a_device_that_starts_later_still_goes_back(tmp_path: Path) -> None:
    """The whole computer restarted: the thermostat is there a few minutes after HouseMind. Then
    it goes back. After smoke in the meantime nothing goes back (E17.12)."""
    hm, clock, ha = await _house(tmp_path)
    for emergency in (False, True):
        await hm.test_play("nl", "living", ["sleep"], "u")
        assert _temperature(ha) == 17.0
        await hm.stop()
        shown = ha.states[THERMOSTAT]
        ha.states[THERMOSTAT] = replace(shown, state="unavailable", attributes={})
        hm = await _again(hm, ha)
        await clock.advance(60)
        assert len(await _open(hm)) == 1
        if emergency:
            await ha.simulate("binary_sensor.kitchen_smoke", "on")
            await hm.tick()
            await ha.simulate("binary_sensor.kitchen_smoke", "off")
            for _ in range(4):  # the smoke is gone, and the house its own again
                await clock.advance(60)
                await hm.tick()
            assert hm.gate is not None and not hm.gate.state.alarm
        await ha.simulate(THERMOSTAT, "heat", dict(shown.attributes))
        await clock.advance(60)
        await hm.settled()
        assert _temperature(ha) == (17.0 if emergency else 20.5)
        assert await _open(hm) == []
    await hm.stop()


async def test_a_device_that_never_comes_back_is_let_go(tmp_path: Path) -> None:
    """After a quarter of an hour HouseMind stops waiting: hours later nothing changes by
    itself any more."""
    hm, clock, ha = await _house(tmp_path)
    await hm.test_play("nl", "living", ["sleep"], "u")
    await hm.stop()
    shown = ha.states[THERMOSTAT]
    ha.states[THERMOSTAT] = replace(shown, state="unavailable", attributes={})
    again = await _again(hm, ha)
    await clock.advance(16 * 60)
    await again.settled()
    assert await _open(again) == []
    await ha.simulate(THERMOSTAT, "heat", dict(shown.attributes))
    await clock.advance(60)
    assert _temperature(ha) == 17.0
    await again.stop()


async def test_a_test_that_ran_during_the_update_goes_back(tmp_path: Path) -> None:
    """HouseMind 0.4.58 kept only what to do: that row, and one that is broken, are read too."""
    hm, _, ha = await _house(tmp_path)
    lamp = "light.living_reading"
    await ha.simulate(lamp, "on")
    old = {"action": "light.turn_off", "data": {}, "done": "on"}
    broken = {**old, "data": [1]}  # one that cannot be read never stops HouseMind or the rest
    rows = (
        json.dumps(broken),
        json.dumps(old),
        "no json",
        "[]",
        json.dumps({"devices": {lamp: 1}}),
    )
    for back in rows:
        await hm.db.execute(
            "INSERT INTO tests(kind, area_id, entity_id, user_id, started, until, back)"
            " VALUES('try', 'living', ?, 'u', ?, ?, ?)",
            (lamp, hm.clock.now().isoformat(), hm.clock.now().isoformat(), back),
        )
    await hm.stop()
    again = await _again(hm, ha)
    assert ha.states[lamp].state == "off" and await _open(again) == []
    await again.stop()


@pytest.mark.parametrize("restart", [False, True])
async def test_a_half_open_curtain_goes_back_to_half_open(tmp_path: Path, restart: bool) -> None:
    """The curtain stood at 40%. The test closes it – for two reasons at once – and it goes back
    to 40%, not fully open and not closed."""

    def prepare(ha: Any) -> None:
        state = ha.states[CURTAIN]
        own = {"current_position": 40, "supported_features": 15}
        ha.states[CURTAIN] = replace(state, attributes={**state.attributes, **own})

    hm, clock, ha = await _house(tmp_path, prepare=prepare)
    await hm.test_play("nl", "living", ["sleep"], "u")
    assert ha.states[CURTAIN].state == "closed"
    lines = hm.test_view("nl", "living", [])["plays"][0]["lines"]
    assert sum(x.get("icon") == "curtains" for x in lines) == 1
    if restart:
        await hm.stop()
        hm = await _again(hm, ha)
    else:
        await clock.advance(61)
        await hm.settled()
    assert ha.states[CURTAIN].attributes["current_position"] == 40
    await hm.stop()


async def test_a_lamp_tried_on_a_stand_gets_its_colour_back(tmp_path: Path) -> None:
    """The lamp was warm white at half its light. A Proef of Maximaal makes it cold and bright,
    Gedimd warm: after that it is as it was, its colour too (E5.17) – and after a restart."""
    hm, clock, ha = await _house(tmp_path)
    lamp = "light.living_ceiling"
    own = {"brightness": 128, "color_mode": "color_temp", "color_temp_kelvin": 3100}
    await ha.simulate(lamp, "on", own)
    for restart in (False, True):
        await hm.levels_try("nl", [lamp], 3, "u")
        await hm.levels_try("nl", [lamp], 0, "u")
        assert ha.states[lamp].attributes["color_temp_kelvin"] != 3100
        if restart:
            await hm.stop()
            hm = await _again(hm, ha)
        else:
            await clock.advance(61)
            await hm.settled()
        shown = ha.states[lamp].attributes
        assert shown["color_temp_kelvin"] == 3100 and abs(shown["brightness"] - 128) <= 2
    await hm.stop()


# -- the rules alone ----------------------------------------------------------------------------


def _was(entity_id: str, state: str, **attributes: Any) -> State:
    return State(entity_id, state, attributes, NOW)


def _steps(was: State, asked: dict[str, dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    return [(r.action, r.data) for r in way_back(was, asked, NOW)]


async def test_a_thermostat_with_two_limits_gets_both_back(tmp_path: Path) -> None:
    """One that keeps between 19 and 24 has no single temperature. Both go back, through the
    gate; a limit beyond what a room may be is still refused."""
    was = _was("climate.x", "heat_cool", target_temp_low=19, target_temp_high=24)
    limits = {"target_temp_low": 19, "target_temp_high": 24}
    assert _steps(was, {SET: {"target_temp_low": 16, "target_temp_high": 28}}) == [(SET, limits)]
    asked = {SET: {"target_temp_low": 16.0, "target_temp_high": 28.0}}
    left = _was("climate.x", "heat_cool", target_temp_low=16, target_temp_high=28)
    hand = _was("climate.x", "heat_cool", target_temp_low=16, target_temp_high=22)
    assert as_left(was, asked, left) and not as_left(was, asked, hand)
    hm, _, ha = await _house(tmp_path)
    assert hm.gate is not None
    for data, outcome in (
        (limits, Outcome.EXECUTED),
        ({**limits, "target_temp_high": 45}, Outcome.DENIED),
    ):
        request = ActionRequest(Layer.TEST, THERMOSTAT, SET, dict(data), created_at=hm.clock.now())
        decision = await hm.gate.submit(request)
        assert decision.outcome is outcome
    assert ha.states[THERMOSTAT].attributes["target_temp_high"] == 24
    assert hm.explainer is not None
    done = await hm.gate.submit(
        ActionRequest(Layer.TEST, THERMOSTAT, SET, limits, created_at=hm.clock.now())
    )
    assert "19 °C – 24 °C" in hm.explainer.action_phrase("nl", done)
    await hm.stop()


def test_a_preset_goes_back_before_a_temperature() -> None:
    """In one test both changed. Without a preset before: the preset off, then its temperature.
    With one of its own: only that, as setting a temperature would end it again."""
    asked = {SET: {"temperature": 22}, PRESET: {"preset_mode": "away"}}
    plain = _was("climate.x", "heat", temperature=20, preset_modes=["none", "away"])
    assert _steps(plain, asked) == [(PRESET, {"preset_mode": "none"}), (SET, {"temperature": 20})]
    eco = _was("climate.x", "heat", temperature=18, preset_mode="eco", preset_modes=["eco", "away"])
    assert _steps(eco, asked) == [(PRESET, {"preset_mode": "eco"})]
    nowhere = _was("climate.x", "heat", temperature=20, preset_modes=["eco", "away"])
    assert _steps(nowhere, asked) == []  # no preset to go back to
    mode = _was("climate.x", "cool", temperature=24)
    assert _steps(mode, {"climate.set_hvac_mode": {"hvac_mode": "off"}}) == [
        ("climate.set_hvac_mode", {"hvac_mode": "cool"})
    ]


@pytest.mark.parametrize(
    "now,own",
    [
        ({"temperature": 19}, True),  # a knob on batteries that did not listen yet
        ({"temperature": 22}, True),
        ({"temperature": 21}, True),  # as far as it goes
        ({"temperature": 22.5}, True),
        ({"temperature": 24}, False),
        ({"temperature": 17}, False),
        ({}, True),  # it does not say: nothing says that someone changed it
        ({"temperature": None}, True),
    ],
)
def test_near_what_was_asked_or_was_is_the_tests_own(now: dict[str, Any], own: bool) -> None:
    """19 before, 22 asked: which temperatures are the test's own, and which are someone's."""
    was = _was("climate.x", "heat", temperature=19)
    assert as_left(was, {SET: {"temperature": 22}}, _was("climate.x", "heat", **now)) is own


def test_a_fan_a_curtain_and_a_lamp() -> None:
    """A fan gets its speed back; a curtain that is still moving is the test's; a lamp that was
    never asked anything stays; the way there and back survives the database."""
    fan = _was("fan.x", "on", percentage=33)
    asked = {"fan.set_percentage": {"percentage": 80}}
    assert _steps(fan, asked) == [("fan.set_percentage", {"percentage": 33})]
    assert as_left(fan, asked, _was("fan.x", "on", percentage=80))
    assert not as_left(fan, asked, _was("fan.x", "off"))
    curtain = _was("cover.x", "open", current_position=60)  # cannot be told a position
    shut: dict[str, dict[str, Any]] = {"cover.close_cover": {}}
    assert _steps(curtain, shut) == [("cover.open_cover", {})]
    assert as_left(curtain, shut, _was("cover.x", "closing"))
    lamp = _was("light.x", "on", brightness=255, color_mode="hs", hs_color=(30.0, 80.0))
    assert _steps(lamp, {}) == [] and not as_left(lamp, {}, lamp)
    seen: dict[str, dict[str, Any]] = {}
    ask_too(seen, "light.turn_on", {"brightness_pct": 40, "color_temp_kelvin": 4000})
    ask_too(seen, "light.turn_off", {})
    ask_too(seen, "light.turn_on", {"brightness_pct": 60})
    back = read_way("light.x", json.loads(json.dumps(dump_way(lamp, seen))), NOW)
    assert back is not None
    was, kept = back
    assert list(kept) == ["light.turn_off", "light.turn_on"]
    data = {"brightness_pct": 100, "hs_color": [30.0, 80.0]}
    assert _steps(was, kept) == [("light.turn_on", data)]
    cold = _was("light.x", "on", color_mode="color_temp", color_temp_kelvin=6535)
    assert _steps(cold, seen) == [("light.turn_on", {"color_temp_kelvin": 6500})]


async def test_a_room_with_its_fan_and_lamp_behind_a_switch_can_be_tested(tmp_path: Path) -> None:
    """P2-03: a testkwartier offered 'Lampen' and 'Lucht' only for a lamp and a fan of its own
    kind. A switch that powers one works the same, and goes back at the end; a hand on it stays."""
    hm, _, ha = await _house(tmp_path)
    assert hm.gate is not None and hm.world is not None
    area = "living"
    for entity_id in ("switch.living_fan", "switch.living_plug_lamp"):
        await ha.add_entity(
            Entity(entity_id, f"r-{entity_id}", entity_id, area_id=area),
            State(entity_id, "off", {}, hm.clock.now()),
        )
    await hm._refresh_model()
    before = set(hm._test_parts(area))
    hm.gate.state.roles |= {"switch.living_fan": "fan", "switch.living_plug_lamp": "light"}
    assert "air" not in before and set(hm._test_parts(area)) == before | {"lighting", "air"}
    assert hm._test_kind("switch.living_fan") == "fan"
    assert hm._test_kind("switch.living_plug_lamp") == "light"
    await hm.test_quarter(area, "air", 15, "u")
    quarter = next(q for q in hm._quarters.values() if q.part == "air")
    assert hm._in_quarter("switch.living_fan", quarter)
    assert not hm._in_quarter("switch.living_plug_lamp", quarter)
    await hm.stop()
