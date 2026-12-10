"""Wat ik per ruimte leerde, in a real browser (E12.14). The administrator (10-12-2026): "waarom
zie ik er maar één?" – the block showed only rooms with a story of the AI, and a story counts only
while the facts under it are unchanged; those shift almost daily, so of sixteen rooms that learned
something one was left. Now every room where HouseMind learned something is there, by name: with
the AI's story when it was written for exactly these facts, else with HouseMind's own sentences.
Without AI the block is there too.

Runs only on request, like tests/test_ui.py: ``uv run pytest -m ui tests/test_ui_habits.py``
(needs a built frontend and ``uv run playwright install chromium`` once)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from housemind import __version__
from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind, Paths
from housemind.server import views
from housemind.server.web import create_app

playwright = pytest.importorskip("playwright.async_api")

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"
SEEN = f'{{"onboarded": true, "tour": [1, 2, 3, 4], "seen_version": "{__version__}"}}'
ADMIN = "demo-user-1"

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]

TAB = """async (name) => {
  [...document.querySelectorAll("nav button")]
    .find((b) => b.offsetParent && b.textContent.includes(name)).click();
  await new Promise((r) => setTimeout(r, 1200));
}"""
SUBTAB = """async (name) => {
  [...document.querySelectorAll("main button")]
    .find((b) => b.textContent.trim().startsWith(name)).click();
  await new Promise((r) => setTimeout(r, 1500));
}"""
# The block: its title, and per room its name, its story, its sentences and the AI's note.
BLOCK = """() => {
  const card = document.querySelector("section.rhythm");
  return {
    titles: [...card.querySelectorAll("h3")].map((h) => h.textContent.trim()),
    rooms: [...card.querySelectorAll("dl.habits > dt")].map((dt) => {
      const dd = dt.nextElementSibling;
      return {
        room: dt.textContent.trim(),
        story: dd.querySelector("p:not(.muted)")?.textContent ?? null,
        lines: [...dd.querySelectorAll("li")].map((li) => li.textContent),
        note: dd.querySelector("p.muted")?.textContent ?? null,
      };
    }),
  };
}"""


@pytest.fixture
async def house(tmp_path: Path) -> AsyncIterator[tuple[str, HouseMind]]:
    clock = SimulatedClock(datetime(2026, 11, 3, 10, 0, tzinfo=UTC))
    demo = load_demo_house("family_home", clock, "nl")
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], tmp_path), set(demo.pet_areas))
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, preferences, created) VALUES(?,?,?,?,?)",
        (ADMIN, ADMIN, 3, SEEN, "2026-10-01"),
    )
    await hm._refresh_people()
    await hm.db.set_setting("vesta_window", False)  # her window would lie over the page
    hm.activated, hm.gate.state.inactive = True, False
    assert hm.learning is not None
    # Three rooms where HouseMind learned something: it asks in one, does it in two.
    hm.learning.steps[("light_on_entry", "kitchen")] = Step.PROPOSE
    hm.learning.steps[("light_on_entry", "hall")] = Step.AUTONOMOUS
    hm.learning.steps[("light_on_entry", "bathroom")] = Step.AUTONOMOUS
    runner = web.AppRunner(create_app(hm, DIST, ingress_only=False, demo=True))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    yield f"http://127.0.0.1:{runner.addresses[0][1]}/", hm
    await runner.cleanup()
    await hm.stop()


async def _block(page: Any, hm: HouseMind, url: str) -> dict[str, Any]:
    def t(key: str) -> str:
        return hm.languages.text("nl", key)

    await page.goto(url)
    await page.wait_for_selector(".orb", timeout=10000)
    await page.evaluate(TAB, t("tabs.brain"))
    await page.evaluate(SUBTAB, t("ui.brain.tab.rhythm"))
    await page.wait_for_selector("section.rhythm")
    result: dict[str, Any] = await page.evaluate(BLOCK)
    return result


async def test_every_room_that_learned_something_is_there(house: tuple[str, HouseMind]) -> None:
    url, hm = house
    title = hm.languages.text("nl", "rhythm.habits_title")
    note = hm.languages.text("nl", "rhythm.habits_ai")
    viewer = await views.load_viewer(hm, ADMIN, None, trusted_local=False)
    facts = {h["room"]: h["lines"] for h in (await views.snapshot(hm, viewer))["rhythm"]["habits"]}
    assert set(facts) == {"Badkamer", "Gang", "Keuken"}, facts
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1280, "height": 900},
            locale="nl-NL",
            extra_http_headers={"X-Remote-User-Id": ADMIN},
        )
        page: Any = await context.new_page()

        # Without any story (no AI, or none written yet): every room, in its own sentences.
        block = await _block(page, hm, url)
        assert title in block["titles"], block
        assert [r["room"] for r in block["rooms"]] == ["Badkamer", "Gang", "Keuken"], block
        for room in block["rooms"]:
            assert room["lines"] == facts[room["room"]], block
            assert room["story"] is None and room["note"] is None, block

        # A story for the kitchen, written for exactly its facts; the hall's story was written
        # for facts that have since changed. The kitchen tells its story, the others their
        # sentences – no room drops out.
        story = "In de keuken vraag ik of het licht aan mag als je binnenkomt in het donker."
        hm._habit_words = {
            "nl": {
                "at": hm.clock.now().isoformat(),
                "rooms": {
                    "kitchen": {"facts": facts["Keuken"], "text": story, "labels": "x"},
                    "hall": {"facts": ["Iets van gisteren."], "text": "Oud.", "labels": "y"},
                },
            }
        }
        block = await _block(page, hm, url)
        rooms = {r["room"]: r for r in block["rooms"]}
        assert list(rooms) == ["Badkamer", "Gang", "Keuken"], block
        assert rooms["Keuken"]["story"] == story and rooms["Keuken"]["note"] == note, block
        assert rooms["Keuken"]["lines"] == [], block
        assert rooms["Gang"]["story"] is None and rooms["Gang"]["lines"] == facts["Gang"], block
        assert rooms["Badkamer"]["lines"] == facts["Badkamer"], block
        await context.close()
        await browser.close()
