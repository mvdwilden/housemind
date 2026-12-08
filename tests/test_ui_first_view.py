"""Huis opens with the cards of the rooms, for everyone (E11.29), in a real browser.

Runs with the screens: ``pytest -m ui tests/test_ui_first_view.py`` (a built frontend and
Playwright's Chromium). Fails without the change: Involved opened with the floor plan and Expert
with the network. Another view is one tap away and stays until the app is opened again; as no
level opens with the floor plan or the network any more, both get their WCAG check here."""

from __future__ import annotations

from typing import Any

import pytest

from housemind.runtime import HouseMind
from tests.test_ui import AXE, DIST, _axe, house  # noqa: F401 – the fixture

playwright = pytest.importorskip("playwright.async_api")

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not AXE.exists() or not DIST.exists(), reason="frontend not built"),
]
COMPUTER, PHONE = (1440, 900), (390, 844)
PICKED = """() => [...document.querySelectorAll('.house .switch button[aria-pressed="true"]')]
  .map((b) => b.textContent.trim())"""
SHOWN = """() => ['.cards', '.plan', '.net'].filter((s) => document.querySelector(`.house ${s}`))"""


async def _page(browser: Any, url: str, level: int, size: tuple[int, int], scheme: str) -> Any:
    context = await browser.new_context(
        viewport={"width": size[0], "height": size[1]},
        color_scheme=scheme,
        locale="nl-NL",
        bypass_csp=True,  # only to add axe; the page itself is unchanged
        extra_http_headers={"X-Remote-User-Id": f"user-{level}"},
    )
    page = await context.new_page()
    await page.goto(url)
    await page.wait_for_selector(".house .switch", timeout=10000)
    return page


async def _tab(page: Any, tab: str) -> None:
    await page.locator(f'[data-tour="tab-{tab}"]:visible').first.click()


@pytest.mark.parametrize("level", [2, 3, 4])
async def test_home_opens_with_the_cards(
    house: tuple[str, HouseMind],  # noqa: F811
    level: int,
) -> None:
    """Whoever opens Huis sees a card per room, whatever their level and on every screen."""
    url, hm = house
    cards = hm.languages.text("nl", "ui.view.cards")
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        for size in (COMPUTER, PHONE):
            page = await _page(browser, url, level, size, "light")
            assert await page.evaluate(PICKED) == [cards]
            assert await page.evaluate(SHOWN) == [".cards"]
            assert await page.locator(".house .cards > li").count() > 3
            await _tab(page, "logbook")
            await page.wait_for_selector(".house", state="detached")
            await _tab(page, "home")
            await page.wait_for_selector(".house .switch")
            assert await page.evaluate(SHOWN) == [".cards"]
        await browser.close()


async def test_another_view_stays_until_the_app_opens_again(
    house: tuple[str, HouseMind],  # noqa: F811
) -> None:
    """Who picks the network keeps it on the way back from another tab; opened anew, Huis
    begins with the cards."""
    url, hm = house
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, url, 4, COMPUTER, "light")
        name = hm.languages.text("nl", "ui.view.network")
        await page.get_by_role("button", name=name, exact=True).click()
        await page.wait_for_selector(".house .net")
        await _tab(page, "logbook")
        await page.wait_for_selector(".house", state="detached")
        await _tab(page, "home")
        await page.wait_for_selector(".house .net")
        assert await page.evaluate(SHOWN) == [".net"]
        await page.reload()
        await page.wait_for_selector(".house .switch", timeout=10000)
        assert await page.evaluate(SHOWN) == [".cards"]
        await browser.close()


async def test_the_other_views_meet_wcag(house: tuple[str, HouseMind]) -> None:  # noqa: F811
    """The floor plan and the network, on a phone and a computer, light and dark (E11.21)."""
    url, hm = house
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        for size in (COMPUTER, PHONE):
            for scheme in ("light", "dark"):
                page = await _page(browser, url, 4, size, scheme)
                for view in ("plan", "network"):
                    name = hm.languages.text("nl", f"ui.view.{view}")
                    await page.get_by_role("button", name=name, exact=True).click()
                    await page.wait_for_selector(".house .plan" if view == "plan" else ".net .room")
                    bad = [v for v in await _axe(page) if v["impact"] in ("serious", "critical")]
                    assert not bad, (size, scheme, view, bad)
                await page.context.close()
        await browser.close()
