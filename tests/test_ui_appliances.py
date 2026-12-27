"""Huishouden is to be seen, in a real browser (E11.63, E11.64, design 173.7). The administrator's
own two screens (27-12-2026): the part was in the list with four steps that changed nothing, and
not at Klaar voor autonomie?. Now it is on or off, with what it does; its tile shows every
appliance with what it does and tells; and in the room an oven is one line.

Runs only on request, like tests/test_ui.py: ``uv run pytest -m ui tests/test_ui_appliances.py``
(needs a built frontend and ``uv run playwright install chromium`` once)."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from housemind.runtime import HouseMind
from housemind.server.web import create_app
from tests.test_appliances import start
from tests.test_ui_icons import ADMIN, CLICK, DIST, SEEN

playwright = pytest.importorskip("playwright.async_api")
SHOTS = os.environ.get("HOUSEMIND_SHOTS")
pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]
TEXT = "(s) => document.querySelector(s)?.innerText ?? ''"


@pytest.fixture
async def house(tmp_path: Path) -> AsyncIterator[tuple[str, HouseMind, Any, Any]]:
    hm, clock, ha = await start(tmp_path)
    await hm.db.execute("UPDATE people SET preferences = ? WHERE user_id = ?", (SEEN, ADMIN))
    await hm._refresh_people()
    await hm.db.set_setting("vesta_window", False)  # her window would lie over the page
    runner = web.AppRunner(create_app(hm, DIST, ingress_only=False, demo=True))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    yield f"http://127.0.0.1:{runner.addresses[0][1]}/", hm, clock, ha
    await runner.cleanup()
    await hm.stop()


@pytest.mark.parametrize("width", [1280, 390])
async def test_the_part_its_tile_and_the_line_in_the_room(
    house: tuple[str, HouseMind, Any, Any], width: int
) -> None:
    url, hm, _clock, ha = house

    def t(key: str, **kw: Any) -> str:
        return hm.languages.text("nl", key, **kw)

    await ha.simulate("sensor.vaatwasser_status", "run")
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(
            viewport={"width": width, "height": 900},
            locale="nl-NL",
            extra_http_headers={"X-Remote-User-Id": ADMIN},
        )
        page: Any = await context.new_page()
        await page.goto(url)
        await page.wait_for_selector(".orb", timeout=10000)
        await page.evaluate(CLICK, ["nav button", t("tabs.brain")])
        await page.evaluate(CLICK, ["main button", t("ui.brain.tab.readiness")])
        tile = '[data-section="ready-household"]'
        await page.wait_for_selector(tile)
        said = await page.evaluate(TEXT, tile)
        assert "Huishouden" in said and "alleen berichten" in said and "apparaten" in said, said
        await page.click(tile)
        await page.wait_for_selector(".appliances li")
        items = await page.evaluate(
            "() => [...document.querySelectorAll('.appliances li')].map((e) => e.innerText)"
        )
        dish = next(i for i in items if i.startswith("Vaatwasser"))
        oven = next(i for i in items if i.startswith("Oven"))
        assert "bezig" in dish and "Berichten: klaar, zout bijna op, glansspoelmiddel" in dish, dish
        assert "Kan ook melden: voorverwarmd, kookwekker af" in oven, oven
        if SHOTS:
            await page.locator(".appliances").scroll_into_view_if_needed()
            await page.screenshot(path=f"{SHOTS}/huishouden-{width}.png")
        # Zet aan: what the integration left off comes on in Home Assistant.
        await page.click(".appliances li:has-text('Oven') button")
        await page.wait_for_timeout(500)
        assert not ha.model.entities["sensor.oven_voorverwarmd"].disabled

        await page.evaluate(CLICK, ["nav button", t("tabs.home")])
        await page.get_by_role("button", name="Keuken").first.click()
        await page.wait_for_selector("section.appliance")
        room = await page.evaluate(
            "() => [...document.querySelectorAll('section.appliance')].map((e) => e.innerText)"
        )
        assert any(r.startswith("Vaatwasser\nbezig") for r in room), room
        assert any(r.startswith("Oven\nuit") for r in room), room
        if SHOTS:
            await page.locator("section.appliance").first.scroll_into_view_if_needed()
            await page.screenshot(path=f"{SHOTS}/keuken-{width}.png")
        # No page wider than the screen.
        wide = await page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
        assert wide <= 0, wide
        await browser.close()


async def test_the_settings_say_on_or_off(house: tuple[str, HouseMind, Any, Any]) -> None:
    url, hm, _clock, _ha = house
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1280, "height": 900},
            locale="nl-NL",
            extra_http_headers={"X-Remote-User-Id": ADMIN},
        )
        page: Any = await context.new_page()
        await page.goto(url)
        await page.wait_for_selector(".orb", timeout=10000)
        await page.get_by_role("button", name="Huisinstellingen", exact=True).first.click()
        learning = hm.languages.text("nl", "ui.settings.group.learning")
        await page.locator(".sheet button.group", has_text=learning).click()
        await page.wait_for_selector("#part-household")
        options = await page.evaluate(
            "() => [...document.querySelectorAll('#part-household option')].map((o) => o.text)"
        )
        assert options == ["Aan", "Uit"]
        assert "bijna op" in await page.evaluate(TEXT, "#goes-household")
        assert len(await page.query_selector_all("#part-lighting option")) == 4
        if SHOTS:
            await page.locator("#part-household").scroll_into_view_if_needed()
            await page.screenshot(path=f"{SHOTS}/onderdelen.png")
        await page.select_option("#part-household", "off")
        await page.locator(".sheet").get_by_role("button", name="Bewaren", exact=True).click()
        await page.wait_for_timeout(800)
        assert "household" not in hm.experimental
        await browser.close()
