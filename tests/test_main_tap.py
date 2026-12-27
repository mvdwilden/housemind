"""The main tap closes at a leak, also when Home Assistant does not know its kind or it is behind
a switch (E9.7, E9.30, E3.2; final audit, R3-P2-04). A valve without a kind that is called the
main tap counts by its name: closing it is always safe. A switch only counts after a yes, because
at some motors "off" is open. Each test fails without the change; its docstring says what it
checks."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from housemind.core.clock import SimulatedClock
from housemind.runtime import HouseMind
from housemind.safety.gate import ActionRequest, Layer
from tests.own_house import at, begin, make

ROOMS = {"laundry": "Bijkeuken", "living": "Woonkamer", "garden": "Tuin"}
LEAK = ("binary_sensor.leak", "laundry", "Lekmelder", "off", "moisture", None)
GAS = ("binary_sensor.gas", "laundry", "Gasmelder", "off", "gas", None)
VALVE = {"supported_features": 3}


async def _house(
    tmp_path: Path, *things: tuple[Any, ...], day: int = 10, hour: int = 12
) -> tuple[HouseMind, Any, SimulatedClock]:
    clock = SimulatedClock(at(day, hour))
    ha = make(clock, ROOMS, things, phones=True)
    return await begin(ha, clock, tmp_path), ha, clock


def _said(ha: Any) -> str:
    return " ".join(str(n[2]) for n in ha.notifications)


@pytest.mark.parametrize(
    "name", ["Hoofdkraan", "Main water valve", "Hauptwasserhahn", "Vanne principale"]
)
async def test_a_valve_without_a_kind_closes_at_a_leak(tmp_path: Path, name: str) -> None:
    """Its name says it is the main tap: it closes, and the message says so."""
    hm, ha, _ = await _house(tmp_path, LEAK, ("valve.x", "laundry", name, "open", None, VALVE))
    await ha.simulate("binary_sensor.leak", "on")
    await hm.settled()
    assert ha.states["valve.x"].state == "closed"
    assert "Ik draai de hoofdkraan dicht" in _said(ha)
    await hm.stop()


async def test_another_valve_stays_as_it_is_and_the_message_says_what_to_do(tmp_path: Path) -> None:
    """A zone of the irrigation is no main tap: nothing is closed, and nobody reads that it is."""
    hm, ha, _ = await _house(
        tmp_path, LEAK, ("valve.zone", "laundry", "Beregening zone 1", "open", None, VALVE)
    )
    await ha.simulate("binary_sensor.leak", "on")
    await hm.settled()
    assert ha.states["valve.zone"].state == "open"
    assert "Draai de hoofdkraan dicht als dat kan" in _said(ha)
    await hm.stop()


async def test_a_gas_tap_closes_at_gas_and_not_at_a_leak(tmp_path: Path) -> None:
    """ "Gaskraan" without a kind is the gas: the water does not close it, gas does."""
    tap = ("valve.gas", "laundry", "Gaskraan", "open", None, VALVE)
    hm, ha, _ = await _house(tmp_path, LEAK, GAS, tap)
    await ha.simulate("binary_sensor.leak", "on")
    await hm.settled()
    assert ha.states["valve.gas"].state == "open"
    await ha.simulate("binary_sensor.leak", "off")
    await ha.simulate("binary_sensor.gas", "on")
    await hm.settled()
    assert ha.states["valve.gas"].state == "closed"
    assert "Ik draai de gaskraan dicht" in _said(ha)
    await hm.stop()


SWITCH = ("switch.tap", "laundry", "Hoofdkraan", "on", None, None)
KEY = "entity:switch.tap:works"


async def test_a_tap_behind_a_switch_gets_one_question(tmp_path: Path) -> None:
    """Which way is shut nobody knows for sure: every administrator is asked at once. Before the
    yes the switch stays and the message says what to do; after it the switch goes off at a leak,
    also after a rebuild of the house. It never goes on (E9.2)."""
    hm, ha, clock = await _house(tmp_path, LEAK, SWITCH)
    for _ in range(4):
        await clock.advance(300)
        await hm.tick()
    await hm.settled()
    assert "Hoofdkraan" in _said(ha) and "hoofdkraan van het water" in _said(ha)
    await ha.simulate("binary_sensor.leak", "on")
    await hm.settled()
    assert ha.states["switch.tap"].state == "on"
    assert "Draai de hoofdkraan dicht als dat kan" in _said(ha)
    await ha.simulate("binary_sensor.leak", "off")
    await hm.settled()

    assert await hm.answer_knowledge(KEY, True)
    await hm._refresh_model()
    ha.notifications.clear()
    await ha.simulate("binary_sensor.leak", "on")
    await hm.settled()
    assert ha.states["switch.tap"].state == "off"
    assert "Ik draai de hoofdkraan dicht" in _said(ha)
    assert hm.gate is not None
    on = ActionRequest(Layer.PERSON, "switch.tap", "switch.turn_on", {}, created_at=hm.clock.now())
    assert (hm.gate.evaluate(on).reason or "").startswith("hard_limit")
    await hm.stop()


async def test_no_means_it_stays_as_it_is(tmp_path: Path) -> None:
    """Klopt niet: at a leak it stays, and nobody is asked again."""
    hm, ha, _ = await _house(tmp_path, LEAK, SWITCH)
    assert await hm.answer_knowledge(KEY, False)
    await ha.simulate("binary_sensor.leak", "on")
    await hm.settled()
    assert ha.states["switch.tap"].state == "on"
    assert not hm.tap_doubts()
    await hm.stop()


@pytest.mark.parametrize(
    "things,asked",
    [
        ((LEAK, SWITCH), ["switch.tap"]),
        ((SWITCH,), []),  # nothing here would ever ask for it
        ((LEAK, ("switch.tap", "laundry", "Waterkraan tuin", "off", None, None)), []),
        ((LEAK, ("switch.tap", "garden", "Waterkraan", "off", None, None)), []),
        ((LEAK, ("switch.tap", "laundry", "Gaskraan", "on", None, None)), []),
        ((LEAK, ("valve.tap", "laundry", "Waterkraan", "open", None, VALVE)), ["valve.tap"]),
        ((LEAK, ("valve.tap", "laundry", "Hoofdkraan", "open", "water", VALVE)), []),
        ((LEAK, ("valve.tap", "laundry", "Hoofdkraan", "open", None, VALVE)), []),
    ],
)
async def test_what_is_asked(tmp_path: Path, things: tuple[Any, ...], asked: list[str]) -> None:
    """Only where the answer changes something: not without a leak detector, not about a tap in
    the garden, not about a gas tap behind a switch – a relay may give a spark – and not where the
    name or Home Assistant says it already."""
    hm, _, _ = await _house(tmp_path, *things)
    assert list(hm.tap_doubts()) == asked
    await hm.stop()


@pytest.mark.parametrize(
    "name",
    [
        "Watertoevoer wasmachine",
        "Washing machine shutoff valve",
        "Hoofdklep beregening",
        "Hauptventil Heizung",
        "Gasklep cv-ketel",
    ],
)
async def test_the_tap_of_something_else_is_not_the_main_tap(tmp_path: Path, name: str) -> None:
    """It has a word for a main tap, and says more: it stays open at a leak and at gas, and nobody
    reads that the main tap was closed."""
    hm, ha, _ = await _house(tmp_path, LEAK, GAS, ("valve.x", "laundry", name, "open", None, VALVE))
    for sensor, kind in (("binary_sensor.leak", "hoofdkraan"), ("binary_sensor.gas", "gaskraan")):
        await ha.simulate(sensor, "on")
        await hm.settled()
        assert ha.states["valve.x"].state == "open"
        assert f"Draai de {kind} dicht" in _said(ha) and f"Ik draai de {kind}" not in _said(ha)
        await ha.simulate(sensor, "off")
        await hm.settled()
    await hm.stop()


@pytest.mark.parametrize(
    "name,device,what",
    [
        ("Hoofdkraan", "Hoofdkraan", None),  # sure
        ("Main shut-off", "Main shut-off", None),
        ("Hoofdkraan bijkeuken", "Klep", None),  # where it is says nothing else
        ("Valve", "Main water tap", None),  # Home Assistant calls the valve of the device "Valve"
        ("Wasserhaupthahn", "Wasserhaupthahn", None),
        ("Main shut-off valve", "Main shut-off valve", None),
        ("Waterklep", "Waterklep", "water"),
        ("Robinet d'arrêt", "Robinet d'arrêt", "water"),
        ("Hoofdklep verwarming", "Hoofdklep verwarming", "water"),
        ("Gasklep cv-ketel", "Gasklep cv-ketel", "gas"),
        ("Hoofdkraan water", "Gas- en watermeter", "water"),
        ("Watertoevoer wasmachine", "Wasmachine", None),  # an appliance's: never the main tap
        ("Main valve sprinkler", "Garden sprinkler", None),
    ],
)
async def test_sure_or_a_question(tmp_path: Path, name: str, device: str, what: str | None) -> None:
    """Only a name that says no more than that it is the main tap is sure; the rest is asked, or
    clearly something else."""
    clock = SimulatedClock(at(10, 12))
    ha = make(clock, ROOMS, [LEAK, GAS, ("valve.x", "laundry", name, "open", None, VALVE)])
    ha.model.devices["dev.valve.x"] = replace(ha.model.devices["dev.valve.x"], name=device)
    hm = await begin(ha, clock, tmp_path)
    assert hm.tap_doubts() == ({"valve.x": what} if what else {})
    kind = hm.model.entities["valve.x"].device_class
    assert (kind == "water") == (what is None and "sprinkler" not in name and "wasm" not in name)
    await hm.stop()


async def test_a_yes_about_the_gas_tap(tmp_path: Path) -> None:
    """Asked as the gas tap, and after a yes it closes at gas."""
    hm, ha, _ = await _house(
        tmp_path, GAS, ("valve.x", "laundry", "Gasklep cv-ketel", "open", None, VALVE)
    )
    found = hm.knowledge.get("entity", "valve.x", "works")
    assert found is not None
    for lang in ("nl", "en", "de", "fr"):
        key, params = hm._question(found)
        said = hm.languages.text(lang, key, **params)
        assert "Gasklep cv-ketel" in said and "{" not in said and "knowledge." not in said
    assert await hm.answer_knowledge("entity:valve.x:works", True)
    await ha.simulate("binary_sensor.gas", "on")
    await hm.settled()
    assert ha.states["valve.x"].state == "closed"
    await hm.stop()


async def test_a_switch_shown_as_a_valve_is_asked_about(tmp_path: Path) -> None:
    """Behind it is a switch, so closed may be open: the same question, and nothing before it."""
    clock = SimulatedClock(at(10, 12))
    ha = make(clock, ROOMS, [LEAK, ("valve.x", "laundry", "Hoofdkraan", "open", None, VALVE)])
    ha.model.entities["valve.x"] = replace(ha.model.entities["valve.x"], platform="switch_as_x")
    hm = await begin(ha, clock, tmp_path)
    assert hm.tap_doubts() == {"valve.x": "water"}
    await ha.simulate("binary_sensor.leak", "on")
    await hm.settled()
    assert ha.states["valve.x"].state == "open"
    await hm.stop()


async def test_a_yes_goes_before_what_was_guessed(tmp_path: Path) -> None:
    """An AI had called the switch a lamp: after the yes it is the tap, and goes off at a leak."""
    hm, ha, clock = await _house(tmp_path, LEAK, SWITCH)
    guess = {"role": "light", "why": None}
    await hm.knowledge.suggest("entity", "switch.tap", "role", guess, 0.9, clock.now(), None)
    hm._apply_knowledge()
    assert await hm.answer_knowledge(KEY, True)
    await ha.simulate("binary_sensor.leak", "on")
    await hm.settled()
    assert ha.states["switch.tap"].state == "off"
    await hm.stop()


async def test_the_answer_travels_with_the_settings(tmp_path: Path) -> None:
    """Also when somebody gave the switch a role as well (E13.8)."""
    from housemind.brain import settings_file

    hm, _, _ = await _house(tmp_path / "one", LEAK, SWITCH)
    assert await hm.answer_knowledge(KEY, True)
    assert await hm.answer_knowledge("entity:switch.tap:role", True, "other")
    kept = await settings_file.make(hm)
    await hm.stop()
    new, ha, _ = await _house(tmp_path / "two", LEAK, SWITCH)
    await settings_file.apply(new, kept)
    assert new.knowledge.works()["switch.tap"] == "water"
    await ha.simulate("binary_sensor.leak", "on")
    await new.settled()
    assert ha.states["switch.tap"].state == "off"
    await new.stop()
