"""Vesta works what was said, and tells what the devices show (E10.43, E10.46, 27-12-2026).

"Zet de bedlampjes aan" also asked the heated bed: "bedlampjes" and "bedverwarming" were both
just "bed" to her. The heated bed did not react, and she still said that it was on."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC
from pathlib import Path
from typing import Any

import pytest

from housemind.core.clock import SimulatedClock
from housemind.core.model import Area, Entity, State
from housemind.demo.houses import load_demo_house
from housemind.ha.adapter import ActionResult
from housemind.ha.fake import FakeHomeAssistant
from housemind.runtime import HouseMind, Paths
from tests.test_orb_housemate import EVENING, ROOT
from tests.test_vesta import PHRASES

ROOM = "bedroom_robin"
HEATING, LEFT, RIGHT = "switch.bed_heating", "switch.bed_lamp_left", "switch.bed_lamp_right"
LAMPS = [LEFT, RIGHT]
NAMES = {
    "nl": (
        "Slaapkamer Robin",
        "Bedverwarming",
        "Slaapkamer bedlamp links",
        "Slaapkamer bedlamp rechts",
    ),
    "en": ("Bedroom Robin", "Bed heating", "Bed lamp left", "Bed lamp right"),
    "de": ("Schlafzimmer Robin", "Bettheizung", "Bettlampe links", "Bettlampe rechts"),
    "fr": ("Chambre Robin", "Chauffage lit", "Lampe lit gauche", "Lampe lit droite"),
}


async def _house(
    tmp_path: Path, lang: str = "nl", more: dict[str, str] | None = None
) -> tuple[HouseMind, FakeHomeAssistant]:
    clock = SimulatedClock(EVENING.astimezone(UTC))
    ha = load_demo_house("family_home", clock, lang).ha
    room, *names = NAMES[lang]
    some: Area = next(iter(ha.model.areas.values()))
    ha.model.areas[ROOM] = replace(some, id=ROOM, name=room)
    for entity_id, name in {
        **dict(zip([HEATING, *LAMPS], names, strict=True)),
        **(more or {}),
    }.items():
        ha.model.entities[entity_id] = Entity(entity_id, f"r-{entity_id}", name, area_id=ROOM)
        ha.states[entity_id] = State(entity_id, "off", {}, clock.now())
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set())
    await hm.start(autorun=False)
    assert hm.gate is not None
    for lamp in LAMPS:  # an administrator said Klopt: this switch powers a lamp (E5.30)
        hm.gate.state.roles[lamp] = "light"
    hm._index_functions()
    return hm, ha


def _about(hm: HouseMind, text: str, lang: str) -> list[str]:
    intent = hm.orb.read(text, lang)
    assert intent.unknown is None, (text, intent.unknown)
    return sorted(hm.orb.hands.devices(intent))


@pytest.mark.parametrize(
    ("lang", "lamps", "heating"),
    [
        (
            "nl",
            [
                "Zet de bedlampjes aan.",
                "doe de bedverlichting aan",
                "doe de lampen bij het bed uit",
            ],
            ["zet de bedverwarming aan"],
        ),
        ("en", ["turn on the bed lamps", "bed lights off"], ["turn on the bed heating"]),
        ("de", ["schalte die Bettlampen ein"], ["schalte die Bettheizung ein"]),
        ("fr", ["allume les lampes du lit"], ["allume le chauffage du lit"]),
    ],
)
async def test_the_bed_lamps_are_not_the_heated_bed(
    tmp_path: Path, lang: str, lamps: list[str], heating: list[str]
) -> None:
    hm, _ = await _house(tmp_path, lang)
    for text in lamps:
        assert _about(hm, text, lang) == LAMPS, text
    for text in heating:
        assert _about(hm, text, lang) == [HEATING], text
    await hm.stop()


async def test_both_when_both_are_said(tmp_path: Path) -> None:
    hm, _ = await _house(tmp_path)
    said = "doe de bedverwarming en de bedlampjes aan"
    assert _about(hm, said, "nl") == sorted([HEATING, *LAMPS])
    await hm.stop()


async def test_a_plug_that_is_just_called_so_is_still_its_lights(tmp_path: Path) -> None:
    """The plug behind the Christmas tree is called "Kerstboom": that is its lights. The plug
    called "Zithoek tv" is a television, whatever hangs around it."""
    more = {"switch.tree": "Kerstboom", "switch.screen": "Zithoek tv"}
    hm, _ = await _house(tmp_path, more=more)
    assert _about(hm, "doe de kerstboomverlichting aan", "nl") == ["switch.tree"]
    intent = hm.orb.read("doe de zithoekverlichting aan", "nl")
    assert "switch.screen" not in hm.orb.hands.devices(intent)
    await hm.stop()


def _slow(
    ha: FakeHomeAssistant, monkeypatch: pytest.MonkeyPatch, entity_id: str, after: float | None
) -> None:
    """A device that says yes and does it later, or never."""
    real = ha.call_action
    late: list[asyncio.Task[Any]] = []

    async def call_action(action: str, one: str, data: dict[str, Any]) -> ActionResult:
        if one != entity_id:
            return await real(action, one, data)
        if after is not None:

            async def then() -> None:
                await asyncio.sleep(after)
                await real(action, one, data)

            late.append(asyncio.create_task(then()))
        return ActionResult(True)

    monkeypatch.setattr(ha, "call_action", call_action)


@pytest.mark.parametrize("lang", ["nl", "en", "de", "fr"])
async def test_what_does_not_react_is_not_told_as_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lang: str
) -> None:
    hm, ha = await _house(tmp_path, lang)
    _slow(ha, monkeypatch, HEATING, None)
    text = {
        "nl": "zet de bedverwarming aan",
        "en": "turn on the bed heating",
        "de": "schalte die Bettheizung ein",
        "fr": "allume le chauffage du lit",
    }[lang]
    reply = await hm.orb.answer(text, lang, 2, None)
    assert reply is not None
    named = hm.names.device(HEATING, lang)
    waits = {
        line.format(thing=named).lower() for line in PHRASES.variants(lang, "orb_waiting", False)
    }
    assert reply["text"].lower() in waits, reply["text"]
    await hm.stop()


async def test_one_that_does_and_one_that_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hm, ha = await _house(tmp_path)
    _slow(ha, monkeypatch, RIGHT, None)
    reply = await hm.orb.answer("zet de bedlampjes aan", "nl", 2, None)
    assert reply is not None
    done, waiting = reply["text"].split(". ", 1)
    assert "links" in done and done.endswith("aan") and "rechts" not in done, reply["text"]
    assert "rechts" in waiting and " nog " in waiting, reply["text"]
    await hm.stop()


async def test_a_lamp_that_needs_a_moment_is_told_as_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hm, ha = await _house(tmp_path)
    _slow(ha, monkeypatch, RIGHT, 0.3)
    reply = await hm.orb.answer("zet de bedlampjes aan", "nl", 2, None)
    assert reply is not None and " nog " not in reply["text"], reply
    assert reply["text"].rstrip(".").endswith("aan")
    await hm.stop()
