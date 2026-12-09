"""A demo house is there to be shown (E17.1), asked for by the administrator of a real house:
with the demo mode on, HouseMind opens on the demo house at once – set up and on, never the
start screen of a new installation (E13.4) – also with a demo memory from before, and after
the factory settings of the demo house. The real house still waits to be set up. From the
user's side: the App's own start, and the screen over the websocket. Each test fails without
it; what it checks is its docstring."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from housemind import __main__ as app_main
from housemind.brain import setting_up, start_over
from housemind.memory.database import Database
from housemind.runtime import HouseMind
from housemind.server.web import create_app
from tests.test_automations import start
from tests.test_start_over import _hello, _snapshot

pytestmark = pytest.mark.fresh_install  # as in a real installation: a new one waits (E13.4)


def _open_demo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Start the App with a demo house, as the demo mode does, and open its screen as the
    administrator: what that screen shows first, and HouseMind itself."""
    seen: dict[str, Any] = {}

    async def serve(hm: HouseMind, *_: Any, **__: Any) -> None:
        await hm.start(autorun=False)
        app = create_app(hm, tmp_path, ingress_only=False, demo=True)
        async with TestClient(TestServer(app)) as client:
            ws = await _hello(client)
            seen["snapshot"] = await _snapshot(ws)
        seen["hm"] = hm

    monkeypatch.setattr(app_main, "_serve", serve)
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    app_main.main(["--demo", "average", "--data", str(tmp_path)])
    return seen


def test_the_demo_house_opens_set_up_and_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Demo mode on, the first time: no start screen and no steps of setting up – the house
    is there, HouseMind is on, and its factory settings bring it back set up as well."""
    seen = _open_demo(tmp_path, monkeypatch)
    snap, hm = seen["snapshot"], seen["hm"]
    assert snap["setup"]["state"] == "done"
    assert snap["orb"] != "inactive" and "Nog niet actief" not in snap["line"]
    assert snap["areas"], "the demo house shows its rooms"
    assert hm.activated

    async def factory() -> HouseMind:
        fresh = await start_over.start_over(hm, hm.ha, autorun=False)
        assert await setting_up.state(fresh) == "done" and fresh.activated
        await fresh.stop()
        return fresh

    asyncio.run(factory())


def test_a_demo_memory_from_before_no_longer_waits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A demo house started before this version stood on the start screen: now it opens set
    up and on, with what it already had."""

    async def before() -> None:
        folder = tmp_path / "demo" / "average"
        folder.mkdir(parents=True)
        db = Database(folder / "housemind.db")
        await db.open()
        await db.set_setting("installed_at", "2026-12-01T10:00:00+00:00")
        await db.set_setting("activated", False)
        await db.set_setting("setup", "pending")
        await db.set_setting("vesta_name", "Demo")
        await db.close()

    asyncio.run(before())
    seen = _open_demo(tmp_path, monkeypatch)
    assert seen["snapshot"]["setup"]["state"] == "done"
    assert seen["snapshot"]["orb"] != "inactive" and seen["hm"].activated
    assert seen["hm"].vesta_name("nl") == "Demo"  # what it had stays


async def test_the_real_house_still_waits_to_be_set_up(tmp_path: Path) -> None:
    """Without the demo mode a new installation still shows only the start screen."""
    hm, _, _ = await start(tmp_path, consent=False)
    app = create_app(hm, tmp_path, ingress_only=False)
    async with TestClient(TestServer(app)) as client:
        snap = await _snapshot(await _hello(client))
        assert snap["setup"]["state"] == "pending" and snap["orb"] == "inactive"
    await hm.stop()
