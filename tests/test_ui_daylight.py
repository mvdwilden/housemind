# ruff: noqa: E501 – the checks in the page are small JavaScript functions
"""A light sensor that sees no daylight (E5.29), in a real browser, from the user's side: there is
nothing to do about it, so it asks nothing. It stands at the sensor itself in Brein › Apparaten.

Runs with the screens: ``pytest -m ui tests/test_ui_daylight.py`` (a built frontend and
Playwright's Chromium). The test fails without the change: the row said nothing."""

from __future__ import annotations

from pathlib import Path

import pytest
from aiohttp import web

from housemind.server.web import create_app
from tests.test_live_devices import _expert
from tests.test_play import _demo
from tests.test_ui import AXE, DIST
from tests.test_ui_live_devices import OPEN, _page

playwright = pytest.importorskip("playwright.async_api")

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not AXE.exists() or not DIST.exists(), reason="frontend not built"),
]

SENSOR = "sensor.living_light_level"
SAYS = """(id) => {
  const line = document.querySelector(`.devices li[data-id="${id}"] .daylight`);
  return line && { text: line.textContent.trim(), tall: line.getBoundingClientRect().height, wide: line.scrollWidth <= line.parentElement.clientWidth };
}"""


async def test_the_sensor_itself_says_that_it_sees_no_daylight(tmp_path: Path) -> None:
    """The light sensor in the living room saw 0 lux on every one of the last days: its row says
    so, and what HouseMind goes by there instead. Another sensor's row does not."""
    async with _demo("extended", tmp_path) as demo:
        await _expert(demo.hm)
        assert demo.hm.world is not None
        demo.hm.world.daylight.days[SENSOR] = {f"2026-01-{day:02}": 0.0 for day in range(1, 10)}
        runner = web.AppRunner(
            create_app(demo.hm, DIST, ingress_only=False, demo=True, play=demo.play)
        )
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        t = demo.hm.languages.text
        try:
            async with playwright.async_playwright() as p:
                browser = await p.chromium.launch()
                page = await _page(browser, f"http://127.0.0.1:{runner.addresses[0][1]}/")
                await page.evaluate(OPEN, [t("nl", "tabs.brain"), t("nl", "ui.brain.tab.devices")])
                await page.wait_for_selector(f'.devices li[data-id="{SENSOR}"]')
                said = await page.evaluate(SAYS, SENSOR)
                assert said is not None
                assert said["text"].startswith(
                    "Ziet geen daglicht. Daarom kijk ik hier naar de zon"
                )
                assert said["text"].endswith(".") and "{" not in said["text"]
                assert said["tall"] > 0 and said["wide"]
                assert await page.locator(".devices .daylight").count() == 1
                await browser.close()
        finally:
            await runner.cleanup()
