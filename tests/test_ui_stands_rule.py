"""Klaar voor autonomie? says the minutes set at Standen, in a real browser (E5.4, E5.36, design
171.2). The administrator's own two screens (27-12-2026): "Uit als er niemand meer is: 2 min" in
the window of the lamp, and in Brein "als er 6 minuten niemand meer is". Set in the window with a
finger, the sentence on the other screen follows; the standen off, it is the learned time again.

Runs only on request, like tests/test_ui.py: ``uv run pytest -m ui tests/test_ui_stands_rule.py``
(needs a built frontend and ``uv run playwright install chromium`` once)."""

from __future__ import annotations

from typing import Any

import pytest

from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind
from tests.test_ui_icons import ADMIN, CLICK, DIST
from tests.test_ui_lamp_wait import OPEN, SAVE, SHOTS, SLIDE, SWITCH, house

playwright = pytest.importorskip("playwright.async_api")

__all__ = ["house"]

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]

LAMPS = ("light.living_reading", "light.living_ceiling")
SENTENCE = """(start) => [...document.querySelectorAll('[data-section="readiness"] *')]
  .filter((e) => !e.children.length).map((e) => e.textContent.trim())
  .filter((text) => text.startsWith(start))"""


async def test_the_minutes_set_with_a_finger_are_in_the_sentence(
    house: tuple[str, HouseMind],
) -> None:
    url, hm = house
    assert hm.learning is not None
    hm.learning.seed_hold("living", 6.0, hm.clock.now())
    hm.learning.steps[("light_off_leave", "living")] = Step.AUTONOMOUS
    hm.learning.first_seen[("light_off_leave", "living")] = hm.clock.now()

    def t(key: str) -> str:
        return hm.languages.text("nl", key)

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

        async def said(shot: str) -> str:
            await page.evaluate(CLICK, ["nav button", t("tabs.brain")])
            await page.evaluate(CLICK, ["main button", t("ui.brain.tab.readiness")])
            await page.wait_for_selector('[data-section="readiness"] > .tiles > .tile')
            await page.wait_for_function(
                f"({SENTENCE})('Ik doe de lampen in de woonkamer uit').length > 0", timeout=10000
            )
            found = await page.evaluate(SENTENCE, "Ik doe de lampen in de woonkamer uit")
            if SHOTS:
                line = page.get_by_text("Ik doe de lampen in de woonkamer uit").first
                await line.scroll_into_view_if_needed()
                await page.screenshot(path=f"{SHOTS}/{shot}.png")
            return str(found[0])

        assert "als er 6 minuten niemand meer is" in await said("geleerd")

        await page.evaluate(CLICK, ["main button", t("ui.brain.tab.devices")])
        for lamp in LAMPS:
            await page.wait_for_selector(f'main li[data-id="{lamp}"] button.levels')
            await page.evaluate(OPEN, lamp)
            await page.evaluate(SWITCH)
            await page.wait_for_selector("div.levels .wait input[type=range]")
            await page.evaluate(SLIDE, 2)
            await page.evaluate(SAVE)
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(400)
            assert hm.light_levels.off_wait(lamp) == 2
        now = await said("ingesteld")
        assert "als er 2 minuten niemand meer is, eerst 1 minuut gedimd" in now, now
        assert now.endswith("; zo staat het bij Standen."), now
        await browser.close()
