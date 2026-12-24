"""What a press on a switch of your own does, in a real browser (E5.34; the administrator,
24-12-2026: a switch can also switch over, on is not always on). In Brein › Apparaten the row of
such a switch says which lamp it works and that every press switches it over; its state is not
'on'. On a computer and on a phone. Fails without the change: the row said nothing.

Runs with the screens: ``pytest -m ui tests/test_ui_switch_over.py`` (a built frontend and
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
from tests.test_switch_that_switches_over import OVER, STAIRS, STAIRS_LAMP, _stairs
from tests.test_ui_icons import ADMIN, CLICK, DIST, SEEN
from tests.test_ui_lamp_wait import ROOT, SHOTS

playwright = pytest.importorskip("playwright.async_api")

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]

WORKS = """(id) => document.querySelector(`main li[data-id="${id}"] .works`)?.textContent"""


@pytest.fixture
async def house(tmp_path: Path) -> AsyncIterator[tuple[str, HouseMind]]:
    clock = SimulatedClock(datetime(2026, 11, 2, 19, 30, tzinfo=UTC))
    demo = load_demo_house("family_home", clock, "nl")
    name = "Schakelaar trap"
    await demo.ha.add_entity(
        Entity(STAIRS, f"reg-{STAIRS}", name, area_id="hall"),
        State(STAIRS, "on", {"friendly_name": name}, clock.now()),
    )
    config = _stairs(OVER["a branch for each way, each switches over"])
    await demo.ha.add_automation(str(config["entity"]), str(config["alias"]), config)
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], tmp_path), set(demo.pet_areas))
    await hm.start(autorun=False)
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
async def test_the_row_says_what_a_press_does(
    house: tuple[str, HouseMind], width: int, height: int
) -> None:
    url, hm = house

    def t(key: str, **params: Any) -> str:
        return hm.languages.text("nl", key, **params)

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
        await page.wait_for_selector(f'main li[data-id="{STAIRS}"] .works')
        lamp = hm.model.entities[STAIRS_LAMP].name
        assert await page.evaluate(WORKS, STAIRS) == t("ui.devices.switch.over", what=lamp)
        row = page.locator(f'main li[data-id="{STAIRS}"]')
        await row.scroll_into_view_if_needed()
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/schakelaar-om-{width}.png")
        fits = "() => document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        assert await page.evaluate(fits)
        await browser.close()
