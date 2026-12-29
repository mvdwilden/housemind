"""The pages beside the menu (E11.2, design 182.5) in a real browser: Help, House settings and My
preferences take the place of the page, and the menu, Vraag Vesta and Pauze stay in reach. What an
independent look found on 29-12-2026: each test fails without that repair.

Runs with the screens: ``pytest -m ui tests/test_ui_pages.py``."""

from __future__ import annotations

import json
from typing import Any

import pytest

from housemind import __version__
from housemind.runtime import HouseMind
from tests.test_ui_one_save import HOUSE, MINE, served
from tests.test_ui_reconnect import DIST, PERSON, Served, playwright

__all__ = ["served"]
pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]
OVERLAP = """([a, b]) => {
  const boxes = (s) => [...document.querySelectorAll(s)].map((e) => e.getBoundingClientRect());
  const lies = (r, o) => o.width && r.width && r.left < o.right && o.left < r.right
    && r.top < o.bottom && o.top < r.bottom;
  return boxes(a).flatMap((r) => boxes(b).filter((o) => lies(r, o)).map((o) => [r.right, o.left]));
}"""
# In Brein, Apparaten: the window Standen of a lamp; then My preferences through a click.
STANDS = """async (prefs) => {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const named = (b) => b.getAttribute('aria-label') ?? b.textContent.trim();
  const press = async (which) => {
    [...document.querySelectorAll('main button')].find((b) => which(named(b)))?.click();
    await wait(900);
  };
  document.querySelector('nav [data-tour="tab-brain"]').click();
  await wait(600);
  await press((name) => name.startsWith('Apparaten'));
  await press((name) => name.includes('Standen'));
  const opened = Boolean(document.querySelector('main [role=dialog]'));
  document.querySelector(`button[aria-label="${prefs}"]`).click();
  await wait(500);
  return opened;
}"""
SIZES = ((600, 960), (667, 375), (768, 1024), (820, 1180), (1000, 700), (1280, 800))
WORDS = """() => [...document.querySelectorAll('nav.side button')].map((b) => {
  const label = b.querySelector('.label');
  const word = label.textContent.trim();
  const inside = label.getBoundingClientRect().right <= b.getBoundingClientRect().right + 1;
  return [word, b.getAttribute('aria-label') ?? word,
    inside && label.scrollWidth <= label.clientWidth + 1];
})"""


async def _who(hm: HouseMind, level: int, language: str = "nl", text: str = "normal") -> None:
    prefs = {"onboarded": True, "tour": [1, 2, 3, 4], "seen_version": __version__}
    await hm.db.execute(
        "UPDATE people SET level = ?, preferences = ? WHERE user_id = ?",
        (level, json.dumps({**prefs, "language": language, "text_size": text}), PERSON),
    )
    await hm._refresh_people()


async def _page(browser: Any, server: Served, width: int = 1280, height: int = 900) -> Any:
    context = await browser.new_context(
        viewport={"width": width, "height": height},
        locale="nl-NL",
        extra_http_headers={"X-Remote-User-Id": PERSON},
    )
    page = await context.new_page()
    await page.goto(server.url)
    await page.wait_for_selector(".orb", timeout=10000)
    return page


def _region(page: Any, name: str) -> Any:
    return page.get_by_role("region", name=name, exact=True)


@pytest.mark.parametrize("size", [(1280, 900), (820, 1180), (390, 844)])
async def test_a_tab_goes_there_also_from_over_housemind(
    served: tuple[Served, HouseMind],
    size: tuple[int, int],
) -> None:
    server, hm = served
    t = hm.languages.text
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, server, *size)
        await page.get_by_role("button", name=MINE, exact=True).first.click()
        about = t("nl", "ui.sheet.about")
        await _region(page, MINE).get_by_role("button", name=about).click()
        await _region(page, about).wait_for(timeout=5000)
        await page.locator('nav [data-tour="tab-logbook"]').click()
        await page.locator("[data-page]").wait_for(state="detached", timeout=5000)
        current = page.locator('nav [aria-current="page"]')
        assert await current.get_attribute("data-tour") == "tab-logbook"
        await browser.close()


async def test_what_is_not_kept_yet_is_never_gone_without_a_word(
    served: tuple[Served, HouseMind],
) -> None:
    """Vesta's window and Pauze come and go over the page; another page asks first."""
    server, hm = served
    t = hm.languages.text
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, server)
        expect = playwright.expect
        await page.get_by_role("button", name=HOUSE, exact=True).first.click()
        house = _region(page, HOUSE)
        await house.locator("button.group", has_text="Leren en stappen").click()
        history = house.get_by_role("checkbox", name="Leer ook van de historie")
        await expect(history).to_be_checked()
        await history.click()

        async def still() -> None:
            await expect(page.locator("[role=dialog]")).to_have_count(0)
            await expect(history).not_to_be_checked()
            await expect(house.get_by_text(t("nl", "ui.unsaved"))).to_be_visible()

        # One Escape closes one thing – and closed at once, she does not come back with her answer.
        for wait in (0, 1500):
            await page.get_by_role("button", name="Vraag Vesta").click()
            await page.locator("[role=dialog]").wait_for(timeout=5000)
            await page.wait_for_timeout(wait)
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(1500)
            await still()
        await page.locator(".dock-pause").click()
        await page.get_by_role("dialog", name=t("nl", "ui.sheet.pause")).wait_for(timeout=5000)
        await page.keyboard.press("Escape")
        await still()
        # Every other way to another page.
        asks = page.get_by_role("dialog", name=t("nl", "ui.unsaved"))
        for way in ("tab-logbook", "tab-home"):
            await page.locator(f'nav [data-tour="{way}"]').click()
            await asks.get_by_role("button", name=t("nl", "ui.leave_back")).click()
            await still()
        for name in (t("nl", "ui.help"), t("nl", "ui.tour.start"), MINE):
            await page.locator("nav .foot").get_by_role("button", name=name, exact=True).click()
            await asks.get_by_role("button", name=t("nl", "ui.leave_back")).click()
            await still()
        await page.locator('nav [data-tour="tab-logbook"]').click()
        await asks.get_by_role("button", name=t("nl", "ui.leave_go")).click()
        await expect(page.locator("[data-page], [role=dialog]")).to_have_count(0)
        # Pauze goes with the page it lay over: it is not there on the next one.
        await page.get_by_role("button", name=HOUSE, exact=True).first.click()
        await page.locator(".dock-pause").click()
        await page.get_by_role("dialog", name=t("nl", "ui.sheet.pause")).wait_for(timeout=5000)
        await page.evaluate("() => document.querySelector('nav [data-tour=\"tab-home\"]').click()")
        await expect(page.locator("[data-page], [role=dialog]")).to_have_count(0)
        # Nothing was kept, and with nothing changed nobody asks.
        await page.get_by_role("button", name=HOUSE, exact=True).first.click()
        await house.locator("button.group", has_text="Leren en stappen").click()
        await expect(history).to_be_checked()
        await page.locator('nav [data-tour="tab-home"]').click()
        await expect(page.locator("[data-page], [role=dialog]")).to_have_count(0)
        await browser.close()


@pytest.mark.parametrize("language", ["nl", "en", "de", "fr"])
async def test_on_ontzorgd_the_menu_lies_over_nothing(
    served: tuple[Served, HouseMind],
    language: str,
) -> None:
    server, hm = served
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        for text in ("normal", "large"):
            await _who(hm, 1, language, text)
            for size in SIZES:
                page = await _page(browser, server, *size)
                await page.locator(".actions .ask-vesta").wait_for(timeout=5000)
                over = await page.evaluate(OVERLAP, [".low.side", ".actions .pill, .calm h1"])
                assert not over, (size, text, over)
                assert await page.locator(".low.side").count() == int(size[1] >= 640), size
                await page.context.close()
        await browser.close()


async def test_the_keyboard_comes_back_and_stays_out_of_what_is_hidden(
    served: tuple[Served, HouseMind],
) -> None:
    """On Ontzorgd the focus goes back to the item that opened the page; and while the manual has
    the whole screen, Tab stays in it."""
    server, hm = served
    t = hm.languages.text
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        await _who(hm, 1)
        page = await _page(browser, server)
        item = page.locator(".low.side").get_by_role("button", name=MINE, exact=True)
        await item.click()
        await _region(page, MINE).wait_for(timeout=5000)
        await page.keyboard.press("Escape")
        await playwright.expect(item).to_be_focused()
        await page.context.close()
        await _who(hm, 4)
        page = await _page(browser, server)
        await page.get_by_role("button", name=t("nl", "ui.help"), exact=True).first.click()
        manual = page.locator("[data-page]")
        await manual.get_by_role("button", name=t("nl", "ui.manual.larger")).click()
        await page.locator("[data-page].whole").wait_for(timeout=5000)
        await manual.locator(".x").focus()
        for _ in range(4):
            await page.keyboard.press("Shift+Tab")
            assert await page.evaluate(
                "() => Boolean(document.activeElement.closest('[data-page]'))"
            )
        await browser.close()


async def test_a_page_leaves_a_window_of_the_page_under_it_as_it_was(
    served: tuple[Served, HouseMind],
) -> None:
    """Vesta's 'Ja, open het' can open a page while Standen is open in Brein: that window waits
    with its page and holds no keyboard meanwhile."""
    server, _hm = served
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, server)
        opened = await page.evaluate(STANDS, MINE)
        assert opened
        await page.keyboard.press("Tab")
        assert await page.evaluate("() => !document.activeElement.closest('[inert]')")
        await page.keyboard.press("Escape")
        await page.locator("[data-page]").wait_for(state="detached", timeout=5000)
        await playwright.expect(page.locator("main [role=dialog]")).to_be_visible()
        await browser.close()


async def test_saved_is_said_once(served: tuple[Served, HouseMind]) -> None:
    server, hm = served
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, server, 1280, 640)
        await page.evaluate("() => document.querySelector('.scroller').scrollTo(0, 900)")
        await page.wait_for_timeout(300)
        await page.get_by_role("button", name=HOUSE, exact=True).first.click()
        await _region(page, HOUSE).get_by_role("button", name="Bewaren", exact=True).click()
        saved = page.get_by_text(hm.languages.text("nl", "ui.saved"), exact=True)
        shown = saved.locator("visible=true").and_(page.locator(":not(.sr)"))
        await shown.first.wait_for(timeout=5000)
        assert await shown.count() == 1
        await browser.close()


@pytest.mark.parametrize("size", [(820, 1180), (1280, 900)])
@pytest.mark.parametrize("language", ["nl", "en", "de", "fr"])
async def test_every_word_of_the_menu_is_whole(
    served: tuple[Served, HouseMind],
    language: str,
    size: tuple[int, int],
) -> None:
    """Also with large text; and the name for who works by voice holds the word you see."""
    server, hm = served
    await _who(hm, 4, language, "large")
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, server, *size)
        found = await page.evaluate(WORDS)
        assert len(found) >= 8
        for word, name, whole in found:
            assert whole, (word, language)
            assert word.lower() in name.lower(), (word, name)
        await browser.close()
