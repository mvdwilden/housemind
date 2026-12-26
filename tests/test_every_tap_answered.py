"""No tap gets lost without a word (audit P2-43). Two quick ticks in Apparaten: the first was
gone, because each sent the whole list as it was before the other. A mistake in HouseMind was
only in the log. Now the screen sends the tick itself, every command with a number gets that
number back with what became of it, and a mistake is said. Each test fails without the change;
what it checks is its docstring."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server import web
from tests.helpers import next_message
from tests.test_automations import EVENING, ROOT
from tests.test_honest_answers import _screen

NOT_SAVED = "Dat lukte niet. Er is niets bewaard."


async def _house(tmp_path: Path, name: str) -> HouseMind:
    clock = SimulatedClock(EVENING)
    demo = load_demo_house(name, clock, "nl")
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], tmp_path), set(demo.pet_areas))
    await hm.start(autorun=False)
    return hm


async def _done(ws: Any, message: dict[str, Any], n: int = 7) -> tuple[bool, list[str]]:
    """What became of one command, and what the screen was told on the way."""
    await ws.send_json({**message, "n": n})
    told: list[str] = []
    while True:
        found = await ws.receive_json(timeout=5)
        if found["type"] == "saved":
            told.append(found["text"])
        if found["type"] == "done":
            assert found["n"] == n
            return found["ok"], told


def _tick(key: str, **changes: bool) -> dict[str, Any]:
    return {"type": "house_setting", "key": key, "value": changes}


@pytest.mark.parametrize("house", ["simple", "family_home"])
async def test_two_quick_ticks_are_both_kept(tmp_path: Path, house: str) -> None:
    """Two lamps left alone, one right after the other, from a list that did not follow yet;
    and one of them back. Each tick says only what changed, so nothing else moves."""
    hm = await _house(tmp_path, house)
    first, second = sorted(e for e in hm.model.entities if e.startswith("light."))[:2]
    async with _screen(hm, tmp_path) as ws:
        for lamp in (first, second):  # sent before either was answered
            await ws.send_json(_tick("excluded", **{lamp: True}))
        assert await _done(ws, {"type": "get", "what": "settings"})
        assert await hm.setting("excluded") == [first, second]
        assert hm.gate.state.excluded == {first, second}
        ok, told = await _done(ws, _tick("excluded", **{first: False}))
        assert ok and told == ["Bewaard."]
        assert await hm.setting("excluded") == [second]
    await hm.stop()


async def test_two_people_tick_at_the_same_moment(tmp_path: Path) -> None:
    """Two administrators, each on their own screen, tick another lamp at once: both stay."""
    hm = await _house(tmp_path, "family_home")
    lamps = sorted(e for e in hm.model.entities if e.startswith("light."))[:6]
    app = web.create_app(hm, tmp_path, ingress_only=False)
    async with TestClient(TestServer(app)) as client:
        screens = [await client.ws_connect("/api/ws") for _ in range(2)]
        for screen in screens:
            await screen.send_json({"type": "hello", "haLanguage": "nl"})
            await next_message(screen, "snapshot")
        await asyncio.gather(
            *(
                screen.send_json(_tick("excluded", **{lamp: True}))
                for screen, lamp in zip(screens * 3, lamps, strict=True)
            )
        )
        for screen in screens:
            await _done(screen, {"type": "get", "what": "settings"})
    assert await hm.setting("excluded") == lamps
    await hm.stop()


async def test_a_tick_for_a_room_of_the_pet_keeps_the_other_rooms(tmp_path: Path) -> None:
    """The rooms of pets start with a choice of HouseMind itself until someone chooses. One room
    more does not lose those, and one room off leaves the others."""
    hm = await _house(tmp_path, "family_home")
    before = set(hm.pet_areas)
    more = next(a for a in hm.model.areas if a not in before)
    async with _screen(hm, tmp_path) as ws:
        ok, _ = await _done(ws, _tick("pet_areas", **{more: True}))
        assert ok and hm.pet_areas == before | {more}
        ok, _ = await _done(ws, _tick("pet_areas", **{more: False}))
        assert ok and hm.pet_areas == before
        sounds = sorted(hm.security.words.optional_sounds)[:2]
        for sound in sounds:
            assert (await _done(ws, _tick("camera_sounds", **{sound: True})))[0]
        assert hm.security.sounds == set(sounds)
    await hm.stop()


async def test_a_whole_list_is_still_taken(tmp_path: Path) -> None:
    """An older screen that is still open sends the whole list, as before."""
    hm = await _house(tmp_path, "simple")
    async with _screen(hm, tmp_path) as ws:
        ok, _ = await _done(
            ws, {"type": "house_setting", "key": "excluded", "value": ["light.hall"]}
        )
        assert ok and await hm.setting("excluded") == ["light.hall"]
    await hm.stop()


async def test_a_tick_that_cannot_be_kept_says_so(tmp_path: Path) -> None:
    """A device that is gone, and a value that is no tick: nothing changes, and it is said."""
    hm = await _house(tmp_path, "simple")
    async with _screen(hm, tmp_path) as ws:
        ok, told = await _done(ws, _tick("excluded", **{"light.nowhere": True}))
        assert not ok and told == ["Niet alles is bewaard. Dit niet: light.nowhere."]
        for wrong in ({}, {"light.hall": "yes"}, {"light.hall": None}):
            ok, told = await _done(ws, {"type": "house_setting", "key": "excluded", "value": wrong})
            assert not ok and told == [NOT_SAVED], wrong
        assert not await hm.setting("excluded")
    await hm.stop()


async def test_a_mistake_in_housemind_is_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Something breaks while a command runs: the screen hears it and the connection stays. A
    list that keeps itself up to date asks again and again: said the first time, and again only
    after it worked in between."""
    hm = await _house(tmp_path, "simple")
    wrong = "Dat ging niet goed. Probeer het nog eens."

    async def broken(*_: Any, **__: Any) -> bool:
        raise ValueError("disk full")

    async with _screen(hm, tmp_path) as ws:
        monkeypatch.setattr(hm, "set_house_setting", broken)
        assert await _done(ws, _tick("excluded", **{"light.hall": True})) == (False, [wrong])
        monkeypatch.undo()
        monkeypatch.setattr(web.views, "house_settings", broken)
        again = {"type": "get", "what": "settings"}
        assert await _done(ws, again) == (False, [wrong])
        assert await _done(ws, again) == (False, [])
        monkeypatch.undo()
        assert await _done(ws, again) == (True, [])
        monkeypatch.setattr(web.views, "house_settings", broken)
        assert await _done(ws, again) == (False, [wrong])
    await hm.stop()


async def test_every_command_gets_its_number_back(tmp_path: Path) -> None:
    """Kept, refused, unknown, or a list that was asked: the screen gets the number of its
    command back, so it knows which one did not arrive when the connection goes away. Without a
    number – an older screen – nothing extra comes."""
    hm = await _house(tmp_path, "simple")
    async with _screen(hm, tmp_path) as ws:
        for n, (message, fine) in enumerate(
            (
                ({"type": "get", "what": "settings"}, True),
                ({"type": "set_pref", "key": "tour", "value": [1]}, True),
                ({"type": "set_pref", "key": "nothing", "value": 1}, False),
                ({"type": "of_a_next_version"}, False),
                ({"type": 3}, False),
                (_tick("excluded", **{"light.hall": True}), True),
            )
        ):
            assert (await _done(ws, message, n))[0] is fine, message
        await ws.send_json({"type": "get", "what": "settings"})
        assert (await ws.receive_json(timeout=5))["type"] != "done"
    await hm.stop()


async def test_too_many_at_once_is_said(tmp_path: Path) -> None:
    """More in one second than a person taps is not read. The screen hears that once, and that
    its last ones are lost."""
    hm = await _house(tmp_path, "simple")
    async with _screen(hm, tmp_path) as ws:
        for _ in range(web.MAX_PER_SECOND * 3):
            await ws.send_json({"type": "set_pref", "key": "tour", "value": [1]})
        said = await next_message(ws, "saved")
        assert said["text"] == "Dat ging te snel achter elkaar. Niet alles is aangekomen."
        assert said["problem"] and said["lost"]
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.3):
                await next_message(ws, "saved")
    await hm.stop()
