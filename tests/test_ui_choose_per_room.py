"""Choosing per room in Huisinstellingen, in a real browser, from the administrator's side. The
administrator's screenshot (30-11-2026) of 'Signaallampen bij een inbraakalarm': sixty lamps in
three narrow columns, each name with its room twice ("Badkamer - Douche Lamp 1 · Badkamer") –
"het is onoverzichtelijk".

Now Huisinstellingen shows one short line per choice: what is chosen, and Kiezen. Kiezen opens a
window over the sheet that splits per room, names each lamp without its room, makes Lamp 1 to
Lamp 4 one row, and keeps nothing until Bewaren. Escape closes only that window.

Runs with the screens: ``pytest -m ui tests/test_ui_choose_per_room.py`` (a built frontend and
Playwright's Chromium). Each test fails without the change."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, State
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server.web import create_app
from tests.test_mind import EVENING
from tests.test_ui_proof import ADMIN, DIST, SEEN

playwright = pytest.importorskip("playwright.async_api")

pytestmark = [pytest.mark.ui, pytest.mark.skipif(not DIST.exists(), reason="frontend not built")]
ROOT = Path(__file__).resolve().parents[1]
GARAGE = [f"light.garage_{n}" for n in (1, 2, 3, 4)]
HALL = ["light.hall_coat", "light.hall_one"]
LINE = '[data-pick="alarm_signal_lamps"]'
CHOOSE = "Kiezen: Signaallampen bij een inbraakalarm"
WINDOW = ".sheet.over[role=dialog]"


@pytest.fixture
async def house(tmp_path: Path) -> AsyncIterator[tuple[str, HouseMind]]:
    clock = SimulatedClock(EVENING.astimezone(UTC))
    demo = load_demo_house("extended", clock, "nl")
    ha = demo.ha
    # Lamps that can show red, named as many houses name them: the room first.
    lamps = [(e, f"Garage - Lamp {i + 1}", "garage") for i, e in enumerate(GARAGE)]
    lamps += [(HALL[0], "Gang - Kapstok", "hall"), (HALL[1], "Gang - Lamp 1", "hall")]
    for entity_id, name, area in lamps:
        ha.model.entities[entity_id] = Entity(
            entity_id, f"r-{entity_id}", name, area_id=area,
            capabilities={"supported_color_modes": ["hs"]},
        )  # fmt: skip
        colour = {"supported_color_modes": ["hs"]}
        ha.states[entity_id] = State(entity_id, "off", colour, clock.now())
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set())
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, preferences, created) VALUES(?,?,?,?,?)",
        (ADMIN, ADMIN, 4, SEEN, "2026-10-01"),
    )
    await hm._refresh_people()
    runner = web.AppRunner(create_app(hm, DIST, ingress_only=False, demo=True))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    yield f"http://127.0.0.1:{runner.addresses[0][1]}/", hm
    await runner.cleanup()
    await hm.stop()


async def _settings(browser: Any, url: str) -> Any:
    ctx = await browser.new_context(
        viewport={"width": 1440, "height": 900},
        locale="nl-NL",
        extra_http_headers={"X-Remote-User-Id": ADMIN},
    )
    page = await ctx.new_page()
    await page.goto(url)
    await page.get_by_role("button", name="Huisinstellingen", exact=True).first.click()
    sheet = page.get_by_role("region", name="Huisinstellingen", exact=True)
    await sheet.locator("button", has_text="Huis").first.click()
    await page.wait_for_selector(LINE, timeout=10000)
    return page


async def test_the_settings_show_one_short_line_and_the_window_splits_per_room(
    house: tuple[str, HouseMind],
) -> None:
    """Huisinstellingen no longer lists every lamp: one line says nothing is chosen yet, with
    Kiezen. The window splits per room; the hall (Gang) – HouseMind's suggestion – is open,
    the garage closed with its four lamps as one row; no lamp says its room again."""
    url, _hm = house
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _settings(browser, url)
        line = page.locator(LINE)
        assert "Nog niets gekozen" in await line.inner_text()
        sheet = page.get_by_role("region", name="Huisinstellingen", exact=True)
        assert not await sheet.get_by_text("Garage - Lamp 1").count()
        await line.get_by_role("button", name=CHOOSE).click()
        window = page.locator(WINDOW)
        await window.wait_for()
        rooms = await window.locator("section.room").evaluate_all("s => s.map(e => e.dataset.room)")
        assert {"Garage", "Gang", "Woonkamer"} <= set(rooms)
        hall = window.locator('section.room[data-room="Gang"]')
        assert await hall.locator("ul.list label").all_inner_texts() == ["Kapstok", "Lamp 1"]
        garage = window.locator('section.room[data-room="Garage"]')
        assert await garage.locator("ul.list").count() == 0  # closed: nothing chosen there
        await garage.locator("button.open").click()
        assert "Lamp 1–4" in await garage.locator("li.series").inner_text()
        assert " · " not in await window.locator("ul.list").first.inner_text()
        await browser.close()


async def test_nothing_is_kept_without_bewaren_and_escape_closes_only_the_window(
    house: tuple[str, HouseMind],
) -> None:
    """A tick and then Escape: the window closes, Huisinstellingen stays open, and nothing is
    kept. A tick on the whole garage and Bewaren: the four lamps flash at an alarm, and the line
    says 'Garage'."""
    url, hm = house
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _settings(browser, url)
        line = page.locator(LINE)
        choose = line.get_by_role("button", name=CHOOSE)
        await choose.click()
        window = page.locator(WINDOW)
        await window.locator('section.room[data-room="Gang"] ul.list input').first.check()
        await page.keyboard.press("Escape")
        await window.wait_for(state="detached")
        assert await page.get_by_role("region", name="Huisinstellingen", exact=True).is_visible()
        assert hm.security.signal == set()
        assert "Nog niets gekozen" in await line.inner_text()
        await choose.click()
        await window.get_by_role("checkbox", name="Alles in Garage").check()
        await window.get_by_role("button", name="Bewaren").click()
        await window.wait_for(state="detached")
        await page.wait_for_function(
            "() => document.querySelector('[data-pick=alarm_signal_lamps] .chips')"
            "?.textContent.includes('Garage')"
        )
        assert hm.security.signal == set(GARAGE)
        await browser.close()
