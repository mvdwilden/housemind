"""A sunscreen outside is no curtain (E6.5, E3.2, E1.13; final audit, R3-P1-06). 0.5.0 asked "is
this a curtain, a shutter or a sunscreen?" and after a yes let the sunscreen out in the morning,
also in a storm. It has a rule of its own since (tests/test_sunscreen.py): it never goes with the
curtains, and nothing moves it before somebody said which way is in."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.alarm_reaction import fire_coverings
from housemind.brain.security import coverings
from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, State
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server.views import house_knowledge

ROOT = Path(__file__).resolve().parents[1]
CAN = {"supported_features": 15, "current_position": 0}


async def house(tmp_path: Path, *covers: tuple[str, str, str | None]) -> HouseMind:
    clock = SimulatedClock(datetime(2026, 10, 14, 10, 0, tzinfo=UTC))
    ha = load_demo_house("extended", clock, "nl").ha
    for entity_id, name, kind in covers:
        ha.model.entities[entity_id] = Entity(
            entity_id, f"r-{entity_id}", name, area_id="living", device_class=kind
        )
        ha.states[entity_id] = State(entity_id, "closed", dict(CAN), clock.now())
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    return hm


def moves(hm: HouseMind) -> set[str]:
    """What HouseMind may move by itself: with the rooms, at an alarm, at a fire."""
    assert hm.skills is not None
    rooms = {e.entity_id for e in hm.skills._entities("living", "cover", "cover.window_covering")}
    return rooms | set(coverings(hm)) | set(fire_coverings(hm))


@pytest.mark.parametrize(
    "name",
    [
        *("Zonnescherm", "Zonwering", "Markies terras", "Knikarmscherm", "Screens zuid"),
        *("Awning", "Sun shade patio", "Markise", "Gelenkarmmarkise", "Sonnenschutz"),
        *("Store banne", "Tenda da sole", "Toldo", "Markiza"),
    ],
)
async def test_a_sunscreen_never_goes_with_the_curtains(tmp_path: Path, name: str) -> None:
    """Without a kind in Home Assistant: no question whether it is a curtain, and an earlier yes
    no longer counts; which way is in is asked instead."""
    hm = await house(tmp_path, ("cover.unit", name, None), ("cover.curtain", "Gordijn 2", None))
    assert hm.knowledge.get("entity", "cover.unit", "rolled_up") is not None
    assert hm.knowledge.get("entity", "cover.curtain", "rolled_up") is None
    assert hm.knowledge.get("entity", "cover.unit", "covering") is None
    assert hm.knowledge.get("entity", "cover.curtain", "covering") is not None
    now = hm.clock.now()
    for entity_id in ("cover.unit", "cover.curtain"):  # as 0.5.0 asked it
        key = ("entity", entity_id, "covering")
        await hm.knowledge.suggest(*key, {"yes": True}, None, now, None, "rules")
        await hm.answer_knowledge(":".join(key), True)
    assert "cover.curtain" in moves(hm) and "cover.unit" not in moves(hm)
    await hm.stop()


async def test_an_integration_that_calls_everything_a_curtain(tmp_path: Path) -> None:
    """Many call every cover a curtain. "Zonnescherm" says what it is; a "screen" of that kind
    may be a roller blind inside, so there Home Assistant's word counts."""
    hm = await house(
        tmp_path,
        ("cover.a", "Zonnescherm", "curtain"),
        ("cover.b", "Screen keuken", "blind"),
        ("cover.c", "Rolluik", "shutter"),
    )
    assert "cover.a" not in moves(hm)
    assert {"cover.b", "cover.c"} <= moves(hm)
    await hm.stop()


async def test_someone_may_still_ask_for_it(tmp_path: Path) -> None:
    """Vesta lets it out when a person says so."""
    hm = await house(tmp_path, ("cover.unit", "Zonnescherm", None))
    await hm.talk("doe het zonnescherm open", "nl", 3, "demo-user-1")
    await hm.settled()
    ha: Any = hm.ha
    assert ("cover.open_cover", "cover.unit") in {(c[0], c[1]) for c in ha.calls}
    await hm.stop()


async def test_the_question_names_no_sunscreen(tmp_path: Path) -> None:
    """What cannot be told by its name: the question says a sunscreen is a no."""
    hm = await house(tmp_path, ("cover.unit", "Unit 7", None))
    finding = hm.knowledge.get("entity", "cover.unit", "covering")
    assert finding is not None
    key, params = hm._question(finding)
    words = {"nl": "zonnescherm", "en": "awning", "de": "Markise", "fr": "store banne"}
    for lang, word in words.items():
        said = hm.languages.text(lang, key, **params)
        no = {"nl": "Klopt niet", "en": "say no", "de": "Stimmt nicht", "fr": "réponds non"}[lang]
        assert word in said and said.index(word) < said.index(no), lang
        row = next(
            r for r in house_knowledge(hm, lang)["rows"] if r["id"] == "entity:cover.unit:covering"
        )
        assert word not in row["what"], lang
    await hm.stop()


async def test_a_shutter_at_the_canopy(tmp_path: Path) -> None:
    """ "Rolluik luifel" is a roller shutter, by its name and in Home Assistant: it goes along with
    the others. Home Assistant alone is not enough for a sunscreen."""
    hm = await house(
        tmp_path,
        ("cover.a", "Rolluik luifel", "shutter"),
        ("cover.b", "Rollladen Vordach", "shutter"),
        ("cover.c", "Luifel", "shutter"),
        ("cover.d", "Zonnescherm", "shutter"),
    )
    assert {"cover.a", "cover.b"} <= moves(hm)
    assert not {"cover.c", "cover.d"} & moves(hm)
    await hm.stop()
