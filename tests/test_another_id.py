"""A device whose id someone changes in Home Assistant is still that device (E3.7, E3.19; audit
of 0.4.58, P1-09). On 0.4.58 a lamp on "Met rust laten" was switched the moment it got another
id, and the choice stayed with the old one."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.start_over import start_again
from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, State
from housemind.ha.fake import FakeHomeAssistant
from housemind.memory import moving
from housemind.memory.database import Database
from housemind.runtime import HouseMind
from tests.own_house import DIM, all_autonomous, at, begin, make, run_until
from tests.test_proof_one_yes import _review

ROOMS = {"living": "Woonkamer", "hall": "Hal"}
THINGS = [
    ("light.a", "living", "Lamp", "off", None, DIM),
    ("light.a_2", "living", "Lamp raam", "off", None, DIM),
    ("binary_sensor.living", "living", "Aanwezig", "off", "occupancy", None),
    ("switch.hall", "hall", "Schakelaar hal", "off", None, None),
    ("binary_sensor.hall", "hall", "Aanwezig", "off", "occupancy", None),
]


async def _house(tmp_path: Path) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    clock = SimulatedClock(at(10, 18, 30))
    ha = make(clock, ROOMS, THINGS)
    hm = await begin(ha, clock, tmp_path / "data")
    await hm.answer_knowledge("entity:switch.hall:role", True, "light")
    await hm.set_house_setting("excluded", ["light.a"])
    await hm._refresh_model()
    return hm, clock, ha


async def _look(hm: HouseMind, clock: SimulatedClock) -> HouseMind:
    """The registry is quiet for half a minute: HouseMind looks again, as the App does."""
    await clock.advance(40)
    await hm.tick()
    if not hm.restart_requested.is_set():
        return hm
    ha = hm.ha
    fresh = await start_again(hm, lambda: ha)
    assert fresh.safe_mode is None
    return fresh


async def _come_in(hm: HouseMind, clock: SimulatedClock, ha: Any, room: str) -> set[str]:
    ha.calls.clear()
    await ha.simulate(f"binary_sensor.{room}", "on")
    await clock.advance(20)
    await hm.tick()
    return {e for a, e, _ in ha.calls if a.endswith("turn_on")}


async def test_everything_goes_along(tmp_path: Path) -> None:
    hm, clock, ha = await _house(tmp_path)
    await ha.rename_entity("light.a", "light.standing_lamp")
    await ha.rename_entity("switch.hall", "switch.hall_ceiling")
    # The moment itself: not looked at yet. HouseMind does not know that id and leaves it alone.
    assert "light.standing_lamp" not in await _come_in(hm, clock, ha, "living")
    fresh = await _look(hm, clock)
    assert fresh is not hm
    assert fresh.gate is not None and fresh.gate.state.excluded == {"light.standing_lamp"}
    assert fresh.gate.state.roles["switch.hall_ceiling"] == "light"
    all_autonomous(fresh)
    assert await _come_in(fresh, clock, ha, "hall") == {"switch.hall_ceiling"}
    await ha.simulate("binary_sensor.living", "off")
    await run_until(fresh, clock, clock.now() + timedelta(minutes=30))
    assert ha.states["light.a_2"].state == "off"
    assert await _come_in(fresh, clock, ha, "living") == {"light.a_2"}
    # Looked at again: nothing is different any more, so it goes on.
    await fresh._refresh_model()
    assert not fresh.restart_requested.is_set()
    await _review(fresh)
    assert fresh.self_check.get("missing", []) == []
    await fresh.stop()


async def test_changed_while_housemind_was_away(tmp_path: Path) -> None:
    hm, clock, ha = await _house(tmp_path)
    await hm.stop()
    await ha.rename_entity("light.a", "light.standing_lamp")
    fresh = await begin(ha, clock, tmp_path / "data")
    assert fresh.gate is not None and fresh.gate.state.excluded == {"light.standing_lamp"}
    await fresh.stop()


async def test_a_new_lamp_with_the_old_id_takes_its_place(tmp_path: Path) -> None:
    """The old one becomes "…_old" and the new one gets its id: what was chosen for that id is
    for the lamp that hangs there now."""
    hm, clock, ha = await _house(tmp_path)
    await ha.rename_entity("light.a", "light.a_old")
    ha.model.entities["light.a"] = Entity("light.a", "r-new", "Lamp", area_id="living")
    ha.states["light.a"] = State("light.a", "off", dict(DIM), clock.now())
    same = await _look(hm, clock)
    assert same is hm and hm.gate is not None and hm.gate.state.excluded == {"light.a"}
    await hm.stop()


async def test_not_in_the_middle_of_an_emergency(tmp_path: Path) -> None:
    hm, clock, ha = await _house(tmp_path)
    hm.status.emergency = "smoke"
    await ha.rename_entity("light.a", "light.b")
    await _look(hm, clock)
    assert not hm.restart_requested.is_set() and hm._model_dirty is not None
    hm.status.emergency = None
    await clock.advance(40)
    await hm.tick()
    assert hm.restart_requested.is_set()
    await hm.stop()


@pytest.mark.parametrize("many", [1, 120])
async def test_in_every_table_and_text_whole_ids_only(tmp_path: Path, many: int) -> None:
    db = Database(tmp_path / "housemind.db")
    await db.open()
    house = {"excluded": ["light.a", "light.a_2"], "x": {"light.a|on": 1, "climate.a": "light.a"}}
    await db.set_setting("some", house)
    await db.set_setting("topic", "device:light.a: Lamp light.a.")
    insert = "INSERT INTO events(at, entity_id, new_state, source) VALUES('t', ?, 'on', 'person')"
    for entity_id in ("light.a", "light.a_2", "light.b"):
        await db.execute(insert, (entity_id,))
    ids = {"light.a": "light.b", "light.b": "light.a"}  # changed with each other
    ids |= {f"sensor.old_{i}": f"sensor.new_{i}" for i in range(many)}
    assert await db.keeps(["light.b"]) and not await db.keeps(["light.nowhere"])
    await db.move_entities(ids)
    rows = await db.fetchall("SELECT entity_id FROM events ORDER BY id")
    assert [r["entity_id"] for r in rows] == ["light.b", "light.a_2", "light.a"]
    assert await db.get_setting("some") == {
        "excluded": ["light.b", "light.a_2"],
        "x": {"light.b|on": 1, "climate.a": "light.b"},
    }
    assert await db.get_setting("topic") == "device:light.b: Lamp light.b."
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()
    (snapshots / "2026-12-01.json").write_text(json.dumps(house))
    moving.move_in_files(snapshots, ids)
    assert json.loads((snapshots / "2026-12-01.json").read_text())["x"]["climate.a"] == "light.b"
    await db.close()


async def test_nothing_half(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """It goes wrong halfway: everything is as it was."""
    db = Database(tmp_path / "housemind.db")
    await db.open()
    await db.set_setting("excluded", ["light.a"])
    columns = moving._texts

    def broken(conn: Any) -> list[tuple[str, str]]:
        return [*columns(conn), ("no_such_table", "entity_id")]

    monkeypatch.setattr(moving, "_texts", broken)
    with pytest.raises(Exception, match="no_such_table"):
        await db.move_entities({"light.a": "light.b"})
    monkeypatch.undo()
    assert await db.get_setting("excluded") == ["light.a"]
    await db.close()
