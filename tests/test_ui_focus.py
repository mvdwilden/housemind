"""Where the keyboard is, can always be seen (E11.21, audit P3-17), in a real browser: the answer
you had chosen in the introduction lost its edge, so with the keyboard you did not see where you
were.

Runs only on request, like tests/test_ui.py:
``uv run pytest -m ui tests/test_ui_focus.py`` (needs a built frontend and
``uv run playwright install chromium`` once)."""

from __future__ import annotations

from typing import Any

import pytest

from housemind.runtime import HouseMind
from tests.test_ui import DIST, house, playwright  # noqa: F401
from tests.test_ui_access import _browser, _page

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]

# What has the keyboard, and whether its edge can be seen: a line of its own of two pixels or
# more, or around the bar it is in.
# The manual is a page in a page: Tab goes on into it, and there it has edges of its own.
EDGE = """() => {
  let el = document.activeElement;
  if (el?.tagName === 'IFRAME') el = el.contentDocument?.activeElement;
  if (!el || el.tagName === 'BODY') return null;
  const line = (x) => { const s = getComputedStyle(x);
    return s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) >= 2; };
  const bar = (x) => x && getComputedStyle(x).boxShadow !== 'none' && x.matches(':focus-within');
  const what = `${el.tagName} ${el.className?.baseVal ?? el.className}`
    + ` ${(el.getAttribute('aria-label') ?? el.textContent).trim().slice(0, 40)}`;
  return [line(el) || (el.tagName === 'INPUT' && bar(el.parentElement)), what];
}"""


async def _walk(page: Any, times: int) -> list[str]:
    """Tab through what is open; what had the keyboard without an edge to see."""
    dark = []
    for _ in range(times):
        await page.keyboard.press("Tab")
        found = await page.evaluate(EDGE)
        if found and not found[0]:
            dark.append(found[1])
    return dark


async def test_the_chosen_answer_shows_where_the_keyboard_is(
    house: tuple[str, HouseMind],  # noqa: F811
) -> None:
    """Someone new answers Ja in the introduction and goes on with the keyboard: the chosen
    answer has an edge while it has the keyboard, as the other one has."""
    url, hm = house

    def t(key: str) -> str:
        return hm.languages.text("nl", key)

    async with playwright.async_playwright() as p:
        browser = await _browser(p)
        page = await _page(browser, url, "somebody-new", (1280, 900))
        intro = page.locator(".intro")
        await intro.get_by_role("button", name=t("ui.next"), exact=True).click()
        await playwright.expect(intro).to_contain_text(t("ui.intro.emergency"))
        yes = intro.get_by_role("button", name=t("ui.yes"), exact=True)
        await yes.click()
        await playwright.expect(yes).to_have_attribute("aria-pressed", "true")
        await page.keyboard.press("Tab")
        await page.keyboard.press("Shift+Tab")
        await playwright.expect(yes).to_be_focused()
        assert (await page.evaluate(EDGE))[0]
        assert await _walk(page, 12) == []
        await browser.close()


async def test_every_stop_of_the_keyboard_can_be_seen(house: tuple[str, HouseMind]) -> None:  # noqa: F811
    """With Tab through the pages, the windows of the settings and the manual, and Vesta's
    window: every stop has an edge."""
    url, hm = house

    def t(key: str) -> str:
        return hm.languages.text("nl", key)

    async with playwright.async_playwright() as p:
        browser = await _browser(p)
        page = await _page(browser, url, "user-4", (1280, 900))
        dark: dict[str, list[str]] = {}
        for tab in await page.locator("nav.side > button:visible").all():
            name = await tab.inner_text()
            await tab.click()
            await page.wait_for_timeout(300)
            dark[name] = await _walk(page, 45)
        for key in ("ui.my_preferences", "ui.house_settings", "ui.help"):
            opener = page.get_by_role("button", name=t(key), exact=True).first
            if not await opener.count():
                continue
            await opener.click()
            await page.wait_for_selector("[data-page]")
            dark[key] = await _walk(page, 45)
            await page.keyboard.press("Escape")
        await page.locator("button.orb").first.click()
        await page.wait_for_selector(".window[role=dialog]")
        dark["vesta"] = await _walk(page, 12)
        assert {where: found for where, found in dark.items() if found} == {}
        await browser.close()
