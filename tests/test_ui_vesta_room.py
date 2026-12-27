"""Her window as the administrator chose it ("Kamer boven", 26-12-2026, E10.56), in a real browser:
Vesta on the left, the room the question is about on the right as it is now, her answers with a sign
each – and what your answer did, in the drawing. On a phone the same, below each other.

Runs only on request, like tests/test_ui.py: ``uv run pytest -m ui tests/test_ui_vesta_room.py``
(needs a built frontend and ``uv run playwright install chromium`` once)."""

from __future__ import annotations

from typing import Any

import pytest

from housemind.core.model import Source
from housemind.runtime import HouseMind
from tests.test_ui_vesta_question import DIST, _page, house, playwright  # noqa: F401
from tests.test_vesta_asks import _proposal

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]
ANSWERS = ["Doe het", "Dimmen", "Nu niet", "Over een uur", "Voortaan zelf", "Nooit zo"]
BOXES = """() => {
  const w = document.querySelector('.window');
  const box = (s) => {
    const { left, right, top, bottom } = w.querySelector(s).getBoundingClientRect();
    return { left, right, top, bottom };
  };
  const { left, right, top, bottom } = w.getBoundingClientRect();
  return {
    orb: box('.orb button'), picture: box('.picture'), words: box('.subtitle'),
    buttons: box('.buttons'), window: { left, right, top, bottom },
    wide: document.documentElement.scrollWidth,
    blur: getComputedStyle(w.parentElement).backdropFilter,
  };
}"""


async def _asked(hm: HouseMind, ha: Any) -> None:
    await ha.simulate("light.kitchen", "on", {"brightness": 204}, by=Source.PERSON)  # 80%
    await hm.settled()
    await _proposal(hm, "light_off_leave", "light.kitchen", "kitchen", "light.turn_off")


@pytest.mark.parametrize("size", [(1280, 800), (390, 844), (844, 390)], ids=str)
async def test_vesta_the_room_and_her_answers(
    house: tuple[str, HouseMind, Any],  # noqa: F811
    size: tuple[int, int],
) -> None:
    url, hm, ha = house
    await _asked(hm, ha)
    async with playwright.async_playwright() as p:
        browser, page = await _page(p, url)
        await page.set_viewport_size({"width": size[0], "height": size[1]})
        window = page.locator(".window")
        await window.locator(".buttons button").first.wait_for(timeout=15000)
        assert await window.locator(".buttons button").all_inner_texts() == ANSWERS
        assert await window.locator(".buttons button svg").count() == len(ANSWERS)
        assert await window.locator(".picture").get_attribute("data-room") == "kitchen"
        assert "Keuken" in await window.locator(".where").inner_text()
        at = await page.evaluate(BOXES)
        assert at["blur"] == "none"  # it made a wall tablet stutter (B-616)
        assert at["wide"] <= size[0] and at["window"]["right"] <= size[0]
        assert at["picture"]["bottom"] <= at["words"]["top"] + 1 < at["buttons"]["top"]
        if size[0] >= 840 and size[1] >= 480:  # beside each other, all of it in sight
            assert at["orb"]["right"] < at["picture"]["left"]
            assert at["buttons"]["bottom"] <= at["window"]["bottom"]
        else:
            assert at["orb"]["bottom"] <= at["picture"]["top"] + 20
        await browser.close()


async def test_your_answer_shows_in_the_room_and_goes_back(
    house: tuple[str, HouseMind, Any],  # noqa: F811
) -> None:
    """Dimmen: the drawing goes darker and its words say how bright. Ongedaan maken: as it was."""
    url, hm, ha = house
    await _asked(hm, ha)
    async with playwright.async_playwright() as p:
        browser, page = await _page(p, url)
        window = page.locator(".window")
        await window.get_by_role("button", name="Dimmen").click(timeout=15000)
        back = window.get_by_role("button", name="Ongedaan maken")
        await back.wait_for(timeout=8000)
        await page.wait_for_function(
            "() => Number(document.querySelector('.window .dim').style.opacity) > 0.3"
        )
        pct = hm.light_levels.standen("light.kitchen").pct[0]
        await playwright.expect(window.locator(".where")).to_contain_text(f"{pct}%")
        await back.click()
        await playwright.expect(window.locator(".where")).to_contain_text("80%")
        await playwright.expect(back).to_have_count(0)
        await browser.close()


async def test_without_a_room_it_shows_the_house(
    house: tuple[str, HouseMind, Any],  # noqa: F811
) -> None:
    url, _hm, _ha = house
    async with playwright.async_playwright() as p:
        browser, page = await _page(p, url)
        await page.get_by_role("button", name="Vraag Vesta").first.click()
        picture = page.locator(".window .picture.house")
        await picture.locator("svg").first.wait_for(timeout=10000)
        assert await page.locator(".window .where").count() == 0
        await browser.close()
