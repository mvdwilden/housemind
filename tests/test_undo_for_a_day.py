"""Undo works for a day, also after a restart and after more than fifty decisions (E4.22; audit
of 0.4.58, P2-17); and Vesta does not ask about a lamp an administrator wants on (E12.15, E5.31,
P2-31)."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from housemind.brain.undo import UNDO_FOR
from housemind.core.clock import SimulatedClock
from housemind.runtime import HouseMind, Paths
from housemind.server.logbook import logbook
from housemind.server.views import Viewer
from tests.test_vesta_never_guesses import LAMP, ROOT, USER, _house


async def _dim(hm: HouseMind, ha: Any) -> int:
    """HouseMind dims the lamp in the kitchen from 80 to 20%; which decision that is."""
    await ha.simulate(LAMP, "on", {"brightness": 204})
    await hm.talk("Dim het licht in de keuken naar 20%", "nl", 3, USER)
    row = await hm.db.fetchone("SELECT max(id) AS id FROM decisions WHERE outcome = 'executed'")
    assert row is not None
    return int(row["id"])


async def _again(hm: HouseMind, ha: Any, clock: SimulatedClock, folder: Path) -> HouseMind:
    await hm.stop()
    fresh = HouseMind(clock, ha, Paths([ROOT / "knowledge"], folder), set())
    await fresh.start(autorun=False)
    return fresh


async def _buttons(hm: HouseMind) -> list[bool]:
    """Of every line of what was done in the Logboek: does it have the button to undo it?"""
    lines = await logbook(hm, Viewer(USER, "Resident 1", 3, True), USER, "nl")
    return [item["undo"] for item in lines["items"] if item["type"] == "done"]


async def test_after_a_restart(tmp_path: Path) -> None:
    hm, ha, clock = await _house(tmp_path, "nl")
    decision = await _dim(hm, ha)
    hm = await _again(hm, ha, clock, tmp_path)
    await clock.advance(3600)
    assert await _buttons(hm) == [True]
    assert (await hm.undo(decision, USER))["ok"]
    lamp = ha.states[LAMP]
    assert lamp.state == "on" and round(lamp.attributes["brightness"] / 255 * 100) == 80
    # Once is once – and that is remembered after another restart too.
    hm = await _again(hm, ha, clock, tmp_path)
    assert not any(await _buttons(hm))
    assert not (await hm.undo(decision, USER))["ok"]
    await hm.stop()


async def test_after_fifty_others_and_not_after_a_day(tmp_path: Path) -> None:
    hm, ha, clock = await _house(tmp_path, "nl")
    decision = await _dim(hm, ha)
    hm.recent.clear()  # the brain keeps only its last fifty
    await clock.advance(int((UNDO_FOR - timedelta(hours=1)).total_seconds()))
    assert (await hm.undo(decision, USER))["ok"]
    decision = await _dim(hm, ha)
    hm.recent.clear()
    await clock.advance(int((UNDO_FOR + timedelta(hours=1)).total_seconds()))
    before = ha.states[LAMP]
    assert not (await hm.undo(decision, USER))["ok"] and ha.states[LAMP] == before
    await hm.stop()


async def test_a_decision_of_an_older_version(tmp_path: Path) -> None:
    """Rows from before this version say nothing of how the device was: no button, no error."""
    hm, ha, clock = await _house(tmp_path, "nl")
    decision = await _dim(hm, ha)
    row = await hm.db.fetchone("SELECT trace FROM decisions WHERE id = ?", (decision,))
    assert row is not None
    trace = {k: v for k, v in json.loads(row["trace"]).items() if k != "was"}
    await hm.db.execute(
        "UPDATE decisions SET trace = ? WHERE id = ?", (json.dumps(trace), decision)
    )
    hm = await _again(hm, ha, clock, tmp_path)
    assert not any(await _buttons(hm))
    assert not (await hm.undo(decision, USER))["ok"]
    await hm.stop()
