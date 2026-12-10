"""A wall tablet speaks the language of the house (E11.18, E10.13), in a real browser, from the
user's side: Home Assistant itself is in Dutch here, the house chosen in another language – the
tablet follows the house, in each of the four languages, and changes along when it changes.

Runs with the screens: ``pytest -m ui tests/test_ui_tablet_language.py``."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.test_ui import AXE, DIST
from tests.test_ui_living_house import _page, _served

playwright = pytest.importorskip("playwright.async_api")

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not AXE.exists() or not DIST.exists(), reason="frontend not built"),
]

WALL = {"housemind.tablet": "living"}


async def _speaks(page: Any, t: Callable[..., str], lang: str) -> None:
    await page.wait_for_function(f"() => document.documentElement.lang === '{lang}'", timeout=6000)
    await page.mouse.click(400, 300)  # a touch wakes it
    pause = page.locator(".tablet").get_by_role("button", name=t(lang, "ui.pause"), exact=True)
    await pause.wait_for()


@pytest.mark.parametrize("lang", ["nl", "en", "de", "fr"])
async def test_the_wall_tablet_speaks_the_language_of_the_house(tmp_path: Path, lang: str) -> None:
    async with _served(tmp_path) as (url, demo), playwright.async_playwright() as p:
        assert demo.hm.config is not None and demo.hm.config.language == "nl"  # HA in Dutch
        await demo.hm.set_house_setting("house_language", lang)
        browser = await p.chromium.launch()
        page = await _page(browser, url, 2, (1280, 800), **WALL)
        await page.wait_for_selector(".tablet [data-scene]")
        await _speaks(page, demo.hm.languages.text, lang)
        await browser.close()


async def test_the_wall_tablet_changes_along_with_the_house(tmp_path: Path) -> None:
    """The administrator picks another language for the house: the tablet on the wall follows
    without anyone touching it."""
    async with _served(tmp_path) as (url, demo), playwright.async_playwright() as p:
        await demo.hm.set_house_setting("house_language", "en")
        browser = await p.chromium.launch()
        page = await _page(browser, url, 2, (1280, 800), **WALL)
        await page.wait_for_selector(".tablet [data-scene]")
        await _speaks(page, demo.hm.languages.text, "en")
        await demo.hm.set_house_setting("house_language", "fr")
        await _speaks(page, demo.hm.languages.text, "fr")
        await browser.close()
