"""Standen aan of uit, per lamp (E5.11, E5.4, E5.31; the administrator, 16-12-2026).

On: what the window holds goes before what HouseMind learned – the four standen, their colours,
Altijd aan or Altijd uit and the minutes before off, also after someone switched the lamp by
hand. Off: HouseMind goes by what it learned, and what was set waits until the switch goes on
again. Bewaren says only "Bewaard.", briefly, at the top. From the user's side: the websocket the
window uses and the time machine of the demo house. What each test checks is its docstring."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from housemind.core.clock import SimulatedClock
from housemind.core.model import Source
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server import views
from housemind.server.web import create_app
from tests.helpers import next_message
from tests.test_lamp_off_wait import (
    CEILING,
    READING,
    evening_in_the_living_room,
    nobody_there,
    pct,
    until,
)
from tests.test_ui_icons import ADMIN, SEEN

ROOT = Path(__file__).resolve().parents[1]
LEVELS = {
    "pct": [10, 30, 55, 90],
    "colour": [{"rhythm": True}, {"rhythm": True}, {"rhythm": True}, {"rhythm": True}],
    "dim": "keep",
    "rhythm": True,
}


@pytest.fixture
async def screen(tmp_path: Path) -> AsyncIterator[tuple[HouseMind, Any]]:
    """The family home, an administrator on Expert, and the websocket of their screen with the
    Standen window of the reading lamp open."""
    clock = SimulatedClock(datetime(2026, 11, 2, 19, 30, tzinfo=UTC))
    demo = load_demo_house("family_home", clock, "nl")
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], tmp_path), set(demo.pet_areas))
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, preferences, created) VALUES(?,?,?,?,?)",
        (ADMIN, ADMIN, 4, SEEN, "2026-10-01"),
    )
    await hm._refresh_people()
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ws = await client.ws_connect("/api/ws", headers={"X-Remote-User-Id": ADMIN})
        await ws.send_json({"type": "hello", "browserLanguage": "nl"})
        await next_message(ws, "snapshot")
        await ws.send_json({"type": "levels", "do": "hold", "id": READING})
        yield hm, ws
        await ws.close()
    await hm.stop()


async def _save(ws: Any, on: bool, **extra: Any) -> dict[str, Any]:
    message = {"type": "levels", "do": "save", "id": READING, "on": on, "levels": LEVELS}
    await ws.send_json({**message, **extra})
    return await next_message(ws, "saved")


async def test_bewaren_says_only_bewaard_briefly(screen: tuple[HouseMind, Any]) -> None:
    """Bewaren with the standen on: everything in the window is kept, and the screen says only
    "Bewaard." – the short word at the top that goes by itself, no message to tap away."""
    hm, ws = screen
    said = await _save(ws, True, wait=2)
    assert said["text"] == "Bewaard." and said.get("brief") is True
    assert hm.light_levels.own[READING].pct == (10, 30, 55, 90)
    assert hm.light_levels.off_wait(READING) == 2
    assert views._levels_view(hm, "nl", READING)["on"] is True


async def test_off_lets_housemind_go_by_what_it_learned_and_keeps_what_was_set(
    screen: tuple[HouseMind, Any],
) -> None:
    """Standen off, then Bewaren: no standen, no wait of its own and no Altijd aan count any
    more – HouseMind goes by what it learned. What was set is still in the window, and the
    switch on again brings it all back."""
    hm, ws = screen
    levels = hm.light_levels
    await _save(ws, True, levels={**LEVELS, "keep": "on", "keep_stand": 1}, wait=0)
    assert levels.has_stands(READING) and levels.kept(READING) == "on"
    assert levels.off_wait(READING) == 0

    said = await _save(ws, False)
    assert said["text"] == "Bewaard." and said.get("brief") is True
    assert not levels.has_stands(READING)
    assert levels.kept(READING) is None and levels.kept_on() == {}
    assert levels.off_wait(READING) is None
    view = views._levels_view(hm, "nl", READING)
    assert view["on"] is False
    assert view["pct"] == [10, 30, 55, 90] and view["keep"] == "on"  # kept for later
    assert view["offWait"]["minutes"] == 0
    assert view["offWait"]["line"].endswith("startwaarde")  # what counts now: the room's

    await _save(ws, True, levels={**LEVELS, "keep": "on", "keep_stand": 1}, wait=0)
    assert levels.kept(READING) == "on" and levels.off_wait(READING) == 0


async def test_a_lamp_without_settings_is_off_and_on_takes_the_start_values(
    screen: tuple[HouseMind, Any],
) -> None:
    """A lamp nobody set: its window says the standen are off. Switched on and kept as the
    window shows them – the start values and the room's minutes – they count from then on."""
    hm, ws = screen
    view = views._levels_view(hm, "nl", READING)
    assert view["on"] is False
    start = {
        "pct": [15, 35, 60, 100],
        "colour": [{"kelvin": 2200}, {"rhythm": True}, {"rhythm": True}, {"rhythm": True}],
        "dim": "keep",
        "rhythm": True,
    }
    await _save(ws, True, levels=start, wait=20)
    assert hm.light_levels.has_stands(READING)
    assert hm.light_levels.off_wait(READING) == 20
    assert views._levels_view(hm, "nl", READING)["on"] is True


async def test_an_update_keeps_every_lamp_that_had_its_own_settings_on(tmp_path: Path) -> None:
    """After the update a lamp with standen of its own, or only a wait of its own, has the
    standen on, as it worked before; a lamp nobody set has them off. A choice survives a
    restart."""
    hm, clock, _ha = await evening_in_the_living_room(tmp_path)
    assert await hm.levels_save(READING, LEVELS)
    assert await hm.off_wait_save(CEILING, 3)
    await hm.stop()
    house = load_demo_house("family_home", clock, "nl")
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    assert views._levels_view(hm, "nl", READING)["on"] is True
    assert views._levels_view(hm, "nl", CEILING)["on"] is True
    assert views._levels_view(hm, "nl", "light.living_mood")["on"] is False
    assert await hm.levels_use(READING, False)
    await hm.stop()
    house = load_demo_house("family_home", clock, "nl")
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    assert views._levels_view(hm, "nl", READING)["on"] is False
    assert not hm.light_levels.has_stands(READING)
    await hm.stop()


async def test_the_wait_goes_before_a_hand_in_an_empty_room(tmp_path: Path) -> None:
    """A lamp with two minutes of its own, put on by hand while its room is empty – from the app
    or a button in another room – and nobody comes: it goes off after its two minutes, not half
    an hour later. In the real house a dining table lamp stayed on so (15-12-2026)."""
    hm, clock, ha = await evening_in_the_living_room(tmp_path)
    assert await hm.off_wait_save(READING, 2)
    empty = await nobody_there(hm, clock, ha)
    await until(clock, hm, empty + timedelta(minutes=3))
    assert ha.states[READING].state == "off"
    await clock.advance(60)
    await ha.simulate(READING, "on", {"brightness": 255}, by=Source.PERSON)
    hand = clock.now()
    await clock.advance(1)
    await hm.tick()
    await until(clock, hm, hand + timedelta(minutes=1))
    assert pct(ha, READING) == 100  # it has its two minutes, as after someone left
    await until(clock, hm, hand + timedelta(minutes=3, seconds=10))
    assert ha.states[READING].state == "off"
    await hm.stop()


async def test_without_standen_the_hand_still_holds_the_lamp(tmp_path: Path) -> None:
    """The same lamp with its standen off: HouseMind goes by its own rules, and a lamp someone
    put on by hand in an empty room keeps burning for the half hour, as always."""
    hm, clock, ha = await evening_in_the_living_room(tmp_path)
    assert await hm.off_wait_save(READING, 2)
    assert await hm.levels_use(READING, False)
    empty = await nobody_there(hm, clock, ha)
    await until(clock, hm, empty + timedelta(minutes=30))
    assert ha.states[READING].state == "off"  # with the room's wait
    await ha.simulate(READING, "on", {"brightness": 255}, by=Source.PERSON)
    hand = clock.now()
    await until(clock, hm, hand + timedelta(minutes=10))
    assert pct(ha, READING) == 100
    await hm.stop()
