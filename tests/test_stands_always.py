"""The Standen window made simpler (E5.11, E5.31, design 149): all four standen may be the
same – 100% each –, and a lamp can be on Altijd aan or Altijd uit instead of its standen.

Written from the administrator's side: what they set in the window, and what the lamp then
does in the house."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from housemind.brain.levels import LightLevels, Standen, from_json
from housemind.core.clock import SimulatedClock
from housemind.core.model import HouseModel
from housemind.demo.houses import load_demo_house
from housemind.ha.fake import FakeHomeAssistant
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind, Paths
from housemind.server import views

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("Europe/Amsterdam")
LAMP = "light.living_reading"
OTHER = "light.living_ceiling"


def local(day: int, hh: int, mm: int = 0) -> datetime:
    return datetime(2026, 10, day, hh, mm, tzinfo=TZ)


def test_all_four_standen_may_be_one_hundred() -> None:
    """All four sliders on 100% can be kept; a lamp at 100% is then Maximaal, not Gedimd, so
    what HouseMind learns from it is right (E5.11)."""
    assert from_json({"pct": [100, 100, 100, 100]}) is not None
    assert from_json({"pct": [50, 50, 80, 100]}) is not None
    assert from_json({"pct": [10, 9, 16, 22]}) is None  # never darker than the one before
    levels = LightLevels(HouseModel(), {"light.a": Standen((100, 100, 100, 100))})
    assert levels.felt("light.a", 100) == 100.0  # Maximaal
    assert levels.real("light.a", 15) == 100  # Gedimd is 100% too
    levels.own["light.b"] = Standen((50, 50, 80, 100))
    assert levels.felt("light.b", 50) == 35.0  # Normaal, the brightest of the two at 50%


def test_always_on_and_off_are_checked_and_kept() -> None:
    kept = from_json({"pct": [15, 35, 60, 100], "keep": "on", "keep_stand": 1})
    assert kept is not None and kept.keep == "on" and kept.keep_stand == 1
    assert from_json(kept.to_json()) == kept  # kept as it was over a restart
    assert from_json({"pct": [15, 35, 60, 100], "keep": "sometimes"}) is None
    assert from_json({"pct": [15, 35, 60, 100], "keep": "on", "keep_stand": 4}) is None
    assert "keep" not in Standen().to_json()  # by its standen: nothing new is stored


async def start(
    at: datetime, tmp_path: Path
) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    clock = SimulatedClock(at.astimezone(UTC))
    house = load_demo_house("family_home", clock, "nl")
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    for i in (1, 2):
        await hm.db.execute(
            "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,?,?,?)",
            (f"demo-user-{i}", f"Resident {i}", 4, json.dumps({}), clock.now().isoformat()),
        )
    await hm._refresh_people()
    assert hm.learning is not None
    for skill in ("light_on_entry", "light_off_leave"):
        hm.learning.steps[(skill, "living")] = Step.AUTONOMOUS
    return hm, clock, house.ha


async def run(clock: SimulatedClock, hm: HouseMind, minutes: float) -> None:
    end = clock.now() + timedelta(minutes=minutes)
    while clock.now() < end:
        await clock.advance(min(30.0, (end - clock.now()).total_seconds()))
        await hm.tick()


def pct(ha: FakeHomeAssistant, entity_id: str) -> int | None:
    state = ha.states[entity_id]
    if state.state != "on":
        return None
    return round(state.attributes.get("brightness", 0) * 100 / 255)


async def test_always_off_never_goes_on_by_itself_but_does_for_smoke(tmp_path: Path) -> None:
    """Altijd uit: someone comes into the dark living room and its other lamp goes on, this one
    not. With smoke it still goes fully on (E5.8, E5.31)."""
    hm, clock, ha = await start(local(19, 21, 0), tmp_path)
    assert await hm.levels_save(LAMP, {**Standen().to_json(), "keep": "off"})
    await ha.simulate("binary_sensor.living_presence", "on")
    await run(clock, hm, 1)
    assert ha.states[OTHER].state == "on", "the room's other lamp goes on as always"
    assert ha.states[LAMP].state == "off"
    smoke = next(e for e in ha.states if e.startswith("binary_sensor.") and "smoke" in e)
    await ha.simulate(smoke, "on")
    await clock.advance(1)
    await hm.tick()
    assert pct(ha, LAMP) == 100  # safety goes first
    await hm.stop()


async def test_always_on_goes_back_on_on_its_stand_and_never_off(tmp_path: Path) -> None:
    """Altijd aan on Normaal: HouseMind puts the lamp on at its own Normaal, leaves it on when
    the room is empty, and puts it back on half an hour after someone turned it off."""
    hm, clock, ha = await start(local(19, 21, 0), tmp_path)
    saved = {"pct": [4, 9, 16, 22], "keep": "on", "keep_stand": 1}
    assert await hm.levels_save(LAMP, saved)
    await run(clock, hm, 1)
    assert pct(ha, LAMP) == 9, "on, on its own Normaal"
    # Someone in the room, then nobody for a long time: the other lamp goes off, this one not.
    await ha.simulate("binary_sensor.living_presence", "on")
    await run(clock, hm, 1)
    await ha.simulate("binary_sensor.living_presence", "off")
    await run(clock, hm, 40)
    assert ha.states[OTHER].state == "off"
    assert pct(ha, LAMP) == 9
    # By hand off: that holds for half an hour, then it is on again.
    await ha.simulate(LAMP, "off")
    await run(clock, hm, 20)
    assert ha.states[LAMP].state == "off", "the hand goes first"
    await run(clock, hm, 15)
    assert pct(ha, LAMP) == 9
    rows = await hm.db.fetchall(
        "SELECT source_layer FROM decisions WHERE entity_id = ? AND outcome = 'executed'", (LAMP,)
    )
    assert [r["source_layer"] for r in rows] == ["house_rule", "house_rule"]  # once each time
    await hm.stop()


async def test_the_window_shows_what_was_chosen(tmp_path: Path) -> None:
    """Brein › Apparaten shows the choice beside the lamp and opens the window with it."""
    hm, _clock, _ha = await start(local(19, 20, 0), tmp_path)
    assert await hm.levels_save(LAMP, {**Standen().to_json(), "keep": "on", "keep_stand": 3})
    assert await hm.levels_save(OTHER, {**Standen().to_json(), "keep": "off"})
    rows = {r["id"]: r for r in views.devices(hm, "nl")}
    assert rows[LAMP]["levels"]["keep"] == "on" and rows[LAMP]["levels"]["keepStand"] == 3
    assert rows[OTHER]["levels"]["keep"] == "off"
    await hm.levels_reset(LAMP)  # Terug naar startwaarden: by its standen again
    rows = {r["id"]: r for r in views.devices(hm, "nl")}
    assert rows[LAMP]["levels"]["keep"] == "stands"
    await hm.stop()
