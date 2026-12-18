"""A lamp that cannot dim says "aan", not "100%", in Kaarten and in Netwerk (18-12-2026). The
administrator: "in Kaarten en Netwerk, zie ik een lampje staan op 100% als het gaat om een
Switch; kan je 100% vervangen door Aan of Uit? enkel bij lampen die niet kunnen dimmen."

In a real browser on a computer: the hall light only goes on and off; on, its card says "aan"
next to the lamp and no percentage, and the window Netwerk opens for the hall says "licht aan".
The living room's lamps that dim still show how bright. Fails without the change: both said
100%.

Runs with the screens: ``pytest -m ui tests/test_ui_on_off_lamp.py`` (a built frontend and
Playwright's Chromium)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_ui import AXE, DIST
from tests.test_ui_cards_floors import CARD, COMPUTER, _name, _page, _serve

playwright = pytest.importorskip("playwright.async_api")

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not AXE.exists() or not DIST.exists(), reason="frontend not built"),
]


async def test_a_lamp_that_cannot_dim_says_on(tmp_path: Path) -> None:
    """The hall light on: "aan" on its card, "licht aan" in the window Netwerk opens; the living
    room's dimmed lamps keep their percentage."""
    runner, hm, url = await _serve(tmp_path)
    try:
        await hm.ha.simulate("light.hall", "on")  # a light with only on and off
        await hm.tick()
        on = hm.languages.text("nl", "ui.room.lamp_on")
        async with playwright.async_playwright() as p:
            browser = await p.chromium.launch()
            page = await _page(browser, url, 4, COMPUTER)
            await page.wait_for_function(
                "(n) => [...document.querySelectorAll('.house .cards button.room')].some("
                "(b) => b.querySelector('strong').textContent.trim() === n "
                "&& b.querySelector('.lamps .lamp'))",
                arg=_name(hm, "hall"),
                timeout=10000,
            )
            hall = await page.evaluate(CARD, _name(hm, "hall"))
            assert hall["lamps"] == [on], hall
            living = await page.evaluate(CARD, _name(hm, "living"))
            assert "35%" in living["lamps"], living
            network = hm.languages.text("nl", "ui.view.network")
            await page.locator(".house .switch button", has_text=network).click()
            for area, want, never in (
                ("hall", hm.languages.text("nl", "ui.room.light_on"), "%"),
                ("living", "%", hm.languages.text("nl", "ui.room.light_on")),
            ):
                await page.locator(".net button.room", has_text=_name(hm, area)).first.click()
                line = page.locator("p.summary")
                await line.wait_for(timeout=10000)
                said = await line.inner_text()
                assert want in said and never not in said.split("°")[0], (area, said)
                await page.keyboard.press("Escape")
                await line.wait_for(state="detached", timeout=10000)
            await browser.close()
    finally:
        await runner.cleanup()
        await hm.stop()
