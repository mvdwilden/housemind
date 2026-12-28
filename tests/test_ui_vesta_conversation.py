"""A long talk in her window (E10.56, B-710), in a real browser: she, the house, her words and her
buttons stay where they are; only what was said before scrolls, with the newest in sight.
The administrator, 28-12-2026: "dat het rode gedeelte gaat scrollen, met het laatste bericht
zichtbaar, en dat alles wat groen is mag blijven staan".

Runs only on request, like tests/test_ui.py:
``uv run pytest -m ui tests/test_ui_vesta_conversation.py`` (needs a built frontend
and ``uv run playwright install chromium`` once)."""

from __future__ import annotations

import os
from typing import Any

import pytest

from housemind.runtime import HouseMind
from tests.test_ui_vesta_question import DIST, _page, house, playwright  # noqa: F401

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]
QUESTIONS = [
    "Is er iemand in de keuken?",
    "Hoe warm is het in de woonkamer?",
    "Welke lampen zijn aan?",
    "Staat er een raam open?",
    "Is er iemand in de woonkamer?",
    "Hoe warm is het in de keuken?",
]
PLACES = """() => {
  const w = document.querySelector('.window');
  const at = (s) => {
    const el = w.querySelector(s);
    if (!el) return null;
    const { left, right, top, bottom } = el.getBoundingClientRect();
    return [left, right, top, bottom].map(Math.round);
  };
  const log = w.querySelector('.log');
  const lines = [...w.querySelectorAll('.log li')];
  const last = lines.at(-1)?.getBoundingClientRect();
  const box = log?.getBoundingClientRect();
  return {
    orb: at('.orb button'), picture: at('.picture'), words: at('.subtitle'), field: at('.type'),
    count: lines.length, said: lines.at(-1)?.textContent ?? '',
    scrolls: log ? log.scrollHeight > log.clientHeight + 4 : false,
    seen: last ? last.top >= box.top - 1 && last.bottom <= box.bottom + 1 : false,
    height: box ? Math.round(box.height) : 0,
    buttons: (({ bottom }) => [...w.querySelectorAll('.talk button')].every(
      (b) => { const mine = b.parentElement.getBoundingClientRect();
        return b.getBoundingClientRect().bottom <= Math.min(bottom, mine.bottom) + 1; }))(
      w.querySelector('.talk').getBoundingClientRect()),
    whole: w.scrollHeight <= w.clientHeight + 1,
    wide: document.documentElement.scrollWidth,
  };
}"""


async def _ask(page: Any, question: str) -> None:
    field = page.locator("#vesta-type")
    before = await page.locator(".window .log li").count()
    await field.fill(question)
    await field.press("Enter")
    await page.wait_for_function(
        "(n) => document.querySelectorAll('.window .log li').length > n", arg=before
    )


@pytest.mark.parametrize(
    "size", [(1280, 800), (1000, 620), (390, 844), (390, 740), (375, 667)], ids=str
)
async def test_only_the_conversation_scrolls_with_the_newest_in_sight(
    house: tuple[str, HouseMind, Any],  # noqa: F811
    size: tuple[int, int],
) -> None:
    url, _hm, _ha = house
    async with playwright.async_playwright() as p:
        browser, page = await _page(p, url)
        await page.set_viewport_size({"width": size[0], "height": size[1]})
        await page.get_by_role("button", name="Vraag Vesta").first.click()
        await page.locator(".window #vesta-type").wait_for(timeout=10000)
        first = None
        for question in QUESTIONS:
            await _ask(page, question)
            await page.wait_for_timeout(700)  # her answer comes, and the drawing settles
            at = await page.evaluate(PLACES)
            first = first or at
            assert at["whole"] and at["wide"] <= size[0], at  # the window itself never scrolls
            # She, the house and the field do not move, whatever was said.
            assert (at["orb"], at["picture"], at["field"]) == (
                first["orb"],
                first["picture"],
                first["field"],
            )
            assert at["picture"][3] <= at["words"][2] + 1
            assert at["seen"] and question in at["said"], at  # the newest, whole
            assert at["buttons"], at  # and none of her buttons is cut off
        assert at["scrolls"] and at["height"] >= 72, at
        await playwright.expect(page.locator(".window .doing")).not_to_contain_text(
            "denken", timeout=8000
        )
        if folder := os.environ.get("HOUSEMIND_SHOTS"):
            await page.screenshot(path=f"{folder}/gesprek-{size[0]}x{size[1]}.png")

        # Reading back: it stays where you are, and what is above it stays too.
        await page.evaluate("() => document.querySelector('.log').scrollTo({top: -9999})")
        up = await page.evaluate(PLACES)
        assert not up["seen"] and up["picture"] == first["picture"]
        await _ask(page, "Staat het licht in de hal aan?")
        await page.wait_for_timeout(300)
        assert (await page.evaluate(PLACES))["seen"]  # something new: back to the newest
        await browser.close()


async def test_on_a_phone_on_its_side_the_whole_window_scrolls(
    house: tuple[str, HouseMind, Any],  # noqa: F811
) -> None:
    """Too low to keep anything in place: everything can still be reached."""
    url, _hm, _ha = house
    async with playwright.async_playwright() as p:
        browser, page = await _page(p, url)
        await page.set_viewport_size({"width": 844, "height": 390})
        await page.get_by_role("button", name="Vraag Vesta").first.click()
        for question in QUESTIONS[:3]:
            await _ask(page, question)
        await page.locator(".window .log li").last.scroll_into_view_if_needed()
        at = await page.evaluate(PLACES)
        assert not at["whole"] and at["seen"], at
        await browser.close()
