"""What HouseMind said aloud in the morning, as a line in the Logboek, in a real browser, from
the administrator's side (01-12-2026: "En wordt dit ook getoond in het logboek?"). The
briefing said in the kitchen is one card: in which room, and word for word – not also the
morning card beside it.

Runs with the screens: ``pytest -m ui tests/test_ui_said_aloud.py`` (a built frontend and
Playwright's Chromium). It fails without the change."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from aiohttp import web

from housemind.server.web import create_app
from tests.test_briefing import local, start, wake_up
from tests.test_ui_proof import ADMIN, DIST, SEEN, TAB

playwright = pytest.importorskip("playwright.async_api")

pytestmark = [pytest.mark.ui, pytest.mark.skipif(not DIST.exists(), reason="frontend not built")]


@pytest.fixture
async def house(tmp_path: Path) -> AsyncIterator[tuple[str, str]]:
    """The family house wakes up, with a resident without a phone of their own; someone walks
    into the kitchen, where a voice satellite says the briefing."""
    hm, clock, ha = await start(local(19, 6, 55), tmp_path)
    await hm.db.execute(  # the administrator, on Expert, past the introduction
        "UPDATE people SET level = 4, preferences = ? WHERE user_id = ?", (SEEN, ADMIN)
    )
    await hm._refresh_people()
    await hm.set_house_setting("phoneless_residents", True)
    await wake_up(hm, clock, ha)
    assert len(ha.spoken) == 1
    runner = web.AppRunner(create_app(hm, DIST, ingress_only=False, demo=True))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    yield f"http://127.0.0.1:{runner.addresses[0][1]}/", ha.spoken[0][1]
    await runner.cleanup()
    await hm.stop()


async def test_the_briefing_said_aloud_is_a_card_in_the_logboek(house: tuple[str, str]) -> None:
    """In the Logboek: 'Vandaag in het kort, hardop gezegd in Keuken' with her words, once."""
    url, said = house
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            locale="nl-NL",
            extra_http_headers={"X-Remote-User-Id": ADMIN},
        )
        page = await ctx.new_page()
        await page.goto(url)
        await page.wait_for_selector("nav button")
        await page.evaluate(TAB, "Logboek")
        card = page.locator(".card.said")
        await card.first.wait_for()
        assert await card.count() == 1
        title = await card.locator("h3").inner_text()
        assert title == "Vandaag in het kort, hardop gezegd in Keuken"
        assert await card.locator("p").last.inner_text() == said
        assert not await page.get_by_role("heading", name="Vandaag in het kort", exact=True).count()
        await browser.close()
