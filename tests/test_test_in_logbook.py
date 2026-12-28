"""What was done in a test can be told apart in the Logboek (E17.9, audit P3-28): with 'test' and
the administrator who started it, also what HouseMind did by its everyday rules while someone
walked around at Loop zelf rond. And a test counts for nothing, also when it is undone (E17.10).
Each test fails without it; what it checks is its docstring."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.memory.database import LOGBOOK_DAYS
from housemind.runtime import HouseMind
from housemind.server import views
from housemind.server.logbook import logbook
from tests.test_real_house_counts import _house

ANNA, BEN = "u-anna", "u-ben"
PRESENCE = "binary_sensor.living_presence"


async def _people(hm: HouseMind) -> None:
    for user, name in ((ANNA, "Anna"), (BEN, "Ben")):
        await hm.db.execute(
            "INSERT OR REPLACE INTO people(user_id, display_name, level, preferences, created)"
            " VALUES(?,?,4,'{\"onboarded\": true}','2026-10-01')",
            (user, name),
        )
    await hm._refresh_people()


async def _lines(hm: HouseMind, lang: str = "nl", user: str = ANNA) -> list[dict[str, Any]]:
    viewer = await views.load_viewer(hm, user, None, True)
    found = await logbook(hm, viewer, user, lang)
    return [i for i in found["items"] if i["type"] == "done" and i["outcome"] != "observed"]


async def _walk(hm: HouseMind, clock: Any, ha: Any, user: str) -> None:
    """Loop zelf rond in the living room: someone comes in, and HouseMind puts the lamps on."""
    await hm.test_quarter("living", "lighting", 5, user)
    await ha.simulate(PRESENCE, "on")
    await hm.tick()
    assert ha.states["light.living_ceiling"].state == "on"


@pytest.mark.parametrize(
    "lang,said",
    [
        ("nl", "Test, gestart door Anna."),
        ("en", "Test, started by Anna."),
        ("de", "Test, gestartet von Anna."),
        ("fr", "Test, lancé par Anna."),
    ],
)
async def test_walking_around_reads_as_a_test(tmp_path: Path, lang: str, said: str) -> None:
    """The line keeps its own reason ("omdat het donker is …") and says that it was a test, and
    whose. Ben reads the same: the name, not 'jij'. The lines of the way back say it too, and it
    stays so once the test is over and after a restart."""
    hm, clock, ha = await _house(tmp_path)
    await _people(hm)
    await _walk(hm, clock, ha, ANNA)
    lines = await _lines(hm, lang)
    assert lines and all(line["test"] == said for line in lines)
    await clock.advance(5 * 60 + 1)
    await hm.settled()
    await hm.stop()
    again = HouseMind(clock, ha, hm.paths)
    await again.start(autorun=False)
    lines = await _lines(again, lang, BEN)
    assert {line["test"] for line in lines} == {said}
    assert len(lines) >= 2  # on, and off again
    await again.stop()


async def test_a_test_and_every_day_are_not_one_line(tmp_path: Path) -> None:
    """The same lamp for the same reason: first in a test of Ben, then in one of Anna, then
    really, on Autonoom. Three lines, not one – each says what it was. Their numbers do not run
    into each other: the second test is not the first."""
    hm, clock, ha = await _house(tmp_path)
    await _people(hm)
    for user in (BEN, ANNA):
        await _walk(hm, clock, ha, user)
        await hm.test_stop_all()
        await ha.simulate(PRESENCE, "off")
        await clock.advance(30 * 60)
    assert hm.gate is not None
    record = hm.recent[max(k for k, r in hm.recent.items() if r.decision.request.skill)]
    facts = {k: v for k, v in record.decision.request.facts.items() if k not in ("test", "back")}
    await hm.sending.record(
        _again_for_real(record.decision, facts, clock.now()), ha.states["light.living_ceiling"]
    )
    on = [i for i in await _lines(hm) if "aangedaan" in i["text"]]
    assert [i.get("test") for i in on] == [
        None,
        "Test, gestart door Anna.",
        "Test, gestart door Ben.",
    ]
    await hm.stop()


def _again_for_real(decision: Any, facts: dict[str, Any], at: Any) -> Any:
    from dataclasses import replace

    from housemind.safety.gate import Layer

    request = replace(
        decision.request,
        layer=Layer.REFLEX,
        action="light.turn_on",
        entity_id="light.living_ceiling",
        facts=facts,
        reason="",
        skill="light_on_entry",
    )
    return replace(decision, request=request, at=at)


async def test_doe_het_echt_names_the_administrator_and_a_proef_does_not(tmp_path: Path) -> None:
    """Doe het echt: there and back, with who. A Proef of a stand says already what it is."""
    hm, clock, _ = await _house(tmp_path)
    await _people(hm)
    await hm.test_play("nl", "living", ["someone", "dark"], ANNA)
    await clock.advance(61)
    await hm.settled()
    lines = await _lines(hm)
    assert len(lines) >= 2 and {i.get("test") for i in lines} == {"Test, gestart door Anna."}
    await clock.advance(60)
    await hm.levels_try("nl", ["light.living_ceiling"], 2, BEN)
    newest = (await _lines(hm))[0]
    assert "standen" in newest["text"] and "test" not in newest
    await hm.stop()


async def test_someone_who_left_is_an_administrator(tmp_path: Path) -> None:
    """'Vergeet mij': the line of the test stays, without the name, and nothing of that person is
    left at the test. Also a line from before this version, whose test is no longer known."""
    hm, clock, ha = await _house(tmp_path)
    await _people(hm)
    await _walk(hm, clock, ha, BEN)
    await hm.test_stop_all()
    assert await hm.forget_me(BEN)
    assert {i["test"] for i in await _lines(hm)} == {"Test, gestart door een beheerder."}
    left = await hm.db.fetchall("SELECT user_id FROM tests")
    assert left and all(r["user_id"] is None for r in left)
    # An older line with the number that a test of Anna has now.
    await hm.db.execute("UPDATE tests SET user_id = ?", (ANNA,))
    assert {i["test"] for i in await _lines(hm)} == {"Test, gestart door Anna."}
    later = (clock.now() + timedelta(hours=1)).isoformat()
    await hm.db.execute("UPDATE tests SET started = ?", (later,))
    assert {i["test"] for i in await _lines(hm)} == {"Test, gestart door een beheerder."}
    await hm.stop()


async def test_who_tested_goes_with_the_logbook(tmp_path: Path) -> None:
    """The Logboek keeps a week, and who started a test goes with it – except the newest, so that
    its number is never given again. A test that still has something to put back stays."""
    hm, clock, _ = await _house(tmp_path)
    old = (clock.now() - timedelta(days=LOGBOOK_DAYS + 1)).isoformat()
    for back in ("", "{}", "", ""):
        await hm.db.execute(
            "INSERT INTO tests(kind, area_id, entity_id, user_id, started, until, back)"
            " VALUES('quarter', 'living', 'lighting', ?, ?, ?, ?)",
            (ANNA, old, old, back),
        )
    await hm.db.cleanup(clock.now())
    rows = await hm.db.fetchall("SELECT id, back FROM tests ORDER BY id")
    assert [(r["id"], r["back"]) for r in rows] == [(2, "{}"), (4, "")]
    await hm.stop()


async def test_undoing_a_line_of_a_test_teaches_nothing(tmp_path: Path) -> None:
    """'Ongedaan maken' on a line of Loop zelf rond: the lamp goes off again, and HouseMind does
    not learn that this house does not want the light (E17.10)."""
    hm, clock, ha = await _house(tmp_path)
    assert hm.learning is not None
    await _people(hm)
    await _walk(hm, clock, ha, ANNA)
    before = dict(hm.learning.counts)
    line = next(i for i in await _lines(hm) if i["undo"])
    assert (await hm.undo(line["id"], ANNA))["ok"]
    assert dict(hm.learning.counts) == before
    assert not await hm.db.fetchall("SELECT * FROM corrections")
    await hm.stop()
