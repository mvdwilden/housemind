"""A lamp behind a switch has a Standen window too, in a real browser (E5.33; the administrator,
23-12-2026: the bathroom was to go off at once, and the lamp behind the wall switch could not be
set). In Brein › Apparaten its row says that it goes off with the other lamps of the room, and
its window sets minutes of its own. On a computer and on a phone. Fails without the change: a
switch had no line and no button.

Runs with the screens: ``pytest -m ui tests/test_ui_switch_stands.py`` (a built frontend and
Playwright's Chromium)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, State
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server.web import create_app
from tests.test_ui_icons import ADMIN, CLICK, DIST, SEEN
from tests.test_ui_lamp_wait import OPEN, ROOT, ROW, SAVE, SHOTS, SLIDE, SWITCH, WAIT

playwright = pytest.importorskip("playwright.async_api")

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]

CEILING = "light.bathroom"
MIRROR = "switch.bathroom_mirror"
BUTTON = """(id) => document.querySelector(`main li[data-id="${id}"] button.levels`)?.textContent"""


@pytest.fixture
async def house(tmp_path: Path) -> AsyncIterator[tuple[str, HouseMind]]:
    clock = SimulatedClock(datetime(2026, 11, 2, 19, 30, tzinfo=UTC))
    demo = load_demo_house("family_home", clock, "nl")
    name = "Badkamer spiegel"
    await demo.ha.add_entity(
        Entity(MIRROR, "reg-mirror", name, area_id="bathroom"),
        State(MIRROR, "off", {"friendly_name": name}, clock.now()),
    )
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], tmp_path), set(demo.pet_areas))
    await hm.start(autorun=False)
    assert hm.gate is not None and hm.skills is not None
    hm.gate.state.roles[MIRROR] = "light"  # it powers a lamp: a label, a Klopt …
    hm.skills.forget()
    assert await hm.off_wait_save(CEILING, 0)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, preferences, created) VALUES(?,?,?,?,?)",
        (ADMIN, ADMIN, 4, SEEN, "2026-10-01"),
    )
    await hm._refresh_people()
    await hm.db.set_setting("vesta_window", False)  # her window would lie over the page
    runner = web.AppRunner(create_app(hm, DIST, ingress_only=False, demo=True))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    yield f"http://127.0.0.1:{runner.addresses[0][1]}/", hm
    await runner.cleanup()
    await hm.stop()


@pytest.mark.parametrize(("width", "height"), [(1280, 900), (390, 844)])
async def test_a_lamp_behind_a_switch_is_set_as_any_lamp(
    house: tuple[str, HouseMind], width: int, height: int
) -> None:
    url, hm = house

    def t(key: str) -> str:
        return hm.languages.text("nl", key)

    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(
            viewport={"width": width, "height": height},
            locale="nl-NL",
            extra_http_headers={"X-Remote-User-Id": ADMIN},
        )
        page: Any = await context.new_page()
        await page.goto(url)
        await page.wait_for_selector(".orb", timeout=10000)
        await page.evaluate(CLICK, ["nav button", t("tabs.brain")])
        await page.evaluate(CLICK, ["main button", t("ui.brain.tab.devices")])
        await page.wait_for_selector(f'main li[data-id="{MIRROR}"] .off-wait')
        said = await page.evaluate(ROW, MIRROR)
        assert said == "Meteen uit als er niemand meer is · zoals de andere lampen hier"
        assert await page.evaluate(BUTTON, MIRROR) == t("ui.stands.adjust")

        await page.evaluate(OPEN, MIRROR)
        await page.evaluate(SWITCH)  # its standen on
        await page.wait_for_selector("div.levels .wait input[type=range]")
        text = await page.evaluate(WAIT)
        assert "Nu gaat hij uit met de andere lampen hier: Meteen" in text, text
        assert await page.locator("div.levels .stand").count() == 0  # it cannot dim
        await page.evaluate(SLIDE, 5)
        await page.evaluate(SAVE)
        assert hm.light_levels.off_wait(MIRROR) == 5
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/schakelaar-standen-{width}.png")
        fits = "() => document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        assert await page.evaluate(fits)
        await page.keyboard.press("Escape")
        await page.wait_for_function(
            '(id) => document.querySelector(`main li[data-id="${id}"] .off-wait`)'
            "?.textContent === 'Uit na 5 min zonder beweging · jouw keuze'",
            arg=MIRROR,
            timeout=10000,
        )
        await browser.close()
