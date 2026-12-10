"""The Check-up in tabjes (E14.15, B-536): one part at a time, like Brein. The tab someone had
open last is theirs, also on another device; 'Bekijken' on a message lands on the tab the
message is about. Which tabs there are and their counts is in the frontend
(lib/tidytabs.test.ts); the page itself in tests/test_ui_tidy_page.py."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from housemind.brain.tidy import Finding
from housemind.server.web import create_app
from tests.helpers import next_message as _next
from tests.test_safety_gaps import _house
from tests.test_start_over import ADMIN, _hello, _snapshot
from tests.test_tidy_d import NOW, _start, _tidy


async def test_the_open_check_up_tab_is_kept_per_person(tmp_path: Path) -> None:
    hm, _ha = await _house(tmp_path)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,?,?,?)",
        ("demo-user-1", "Resident 1", 4, json.dumps({}), hm.clock.now().isoformat()),
    )
    await hm._refresh_people()
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ws = await _hello(client, ADMIN)
        assert (await _snapshot(ws))["prefs"]["tidyTab"] == "system"  # the first tab
        await ws.send_json({"type": "set_pref", "key": "tidy_tab", "value": "update"})
        await ws.send_json({"type": "set_pref", "key": "tidy_tab", "value": "rules"})  # Brein's
        for _ in range(100):  # until the server has it
            row = await hm.db.fetchone(
                "SELECT preferences FROM people WHERE user_id = 'demo-user-1'"
            )
            if row and json.loads(row["preferences"]).get("tidy_tab") == "update":
                break
            await asyncio.sleep(0.02)
        said = []  # choosing a tab is no setting: no "Bewaard"
        try:
            while True:
                said.append((await ws.receive_json(timeout=0.3))["type"])
        except TimeoutError:
            pass
        assert "saved" not in said
        await ws.close()
        # Another device of the same person: the same tab opens.
        other = await _hello(client, ADMIN)
        assert (await _snapshot(other))["prefs"]["tidyTab"] == "update"
        await other.close()
    await hm.stop()


async def test_bekijken_lands_on_the_tab_the_message_is_about(tmp_path: Path) -> None:
    hm, _clock, _ha = await _start(tmp_path)
    # An old backup: the system.
    notice = next(r for r in await _tidy(hm) if r["topic"] == "tidy:backup")
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ws = await _hello(client, ADMIN)
        await ws.send_json({"type": "notification", "id": notice["id"], "action": "view"})
        opened = await _next(ws, "open")
        assert opened["section"] == "tidy:system", opened
        await ws.close()

    # The other messages of the Check-up, by what they are about.
    unused = Finding("unused_on:automation.old", "unused_on", "automation.old", "Old", NOW)
    broken = Finding("unavailable:sensor.x", "unavailable", "sensor.x", "X", NOW)
    hm.tidy_findings = [unused, broken]
    assert hm.tidy_tab("tidy:disk") == "system"
    assert hm.tidy_tab("tidy:down:entry123") == "broken"
    assert hm.tidy_tab("tidy:naming") == "naming"
    assert hm.tidy_tab("tidy:new:system:loose:abc") == "system"
    assert hm.tidy_tab("tidy:new:update:2026-12-01T10:00:00+00:00") == "update"
    assert hm.tidy_tab(f"tidy:new:{unused.key}") == "unused"
    assert hm.tidy_tab(f"tidy:new:{broken.key}") == "broken"
    # The overview of the day is about everything: the person's own tab stays.
    assert hm.tidy_tab("tidy:overview") == ""
    await hm.stop()
