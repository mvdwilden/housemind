"""The Standen window made simpler, in a real browser (E5.11, E5.18, E5.31, design 149).

One kind of Proef: no row 'Proef een stand' for the whole room under the window. The sliders
may all go to 100%; a slider takes the others along. At the top: Met standen, Altijd aan (on
which stand) or Altijd uit, kept with the one Bewaren.

Runs only on request, like tests/test_ui.py: ``uv run pytest -m ui tests/test_ui_stands_simpler.py``
(needs a built frontend and ``uv run playwright install chromium`` once)."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server.web import create_app
from tests.test_ui_icons import ADMIN, CLICK, DIST, SEEN

playwright = pytest.importorskip("playwright.async_api")

ROOT = Path(__file__).resolve().parents[1]
SHOTS = os.environ.get("HOUSEMIND_SHOTS")
LAMP = "light.living_ceiling"

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]

OPEN = """async (id) => {
  document.querySelector(`main li[data-id="${id}"] button.levels`).click();
  await new Promise((r) => setTimeout(r, 800));
}"""
TEXT = """() => document.querySelector("div.levels")?.textContent ?? \"\""""
# Standen gebruiken: the switch at the top of the window (16-12-2026).
SWITCH = """async () => {
  document.querySelector("div.levels .use input[role=switch]").click();
  await new Promise((r) => setTimeout(r, 300));
}"""
# Move the brightness slider of one stand, as a finger does.
SLIDE = """async ([stand, value]) => {
  const row = document.querySelectorAll("div.levels .stand")[stand];
  const el = row.querySelector("input[type=range]:not(.warm)");
  el.value = String(value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
  await new Promise((r) => setTimeout(r, 100));
}"""
VALUES = """() => [...document.querySelectorAll("div.levels .stand")].map(
  (s) => s.querySelector("label.line .value").textContent.trim())"""
PICK = """async (text) => {
  const labels = [...document.querySelectorAll("div.levels fieldset.keep label")];
  const label = labels.find((l) => l.textContent.includes(text));
  label.querySelector("input").click();
  await new Promise((r) => setTimeout(r, 200));
}"""


@pytest.fixture
async def house(tmp_path: Path) -> AsyncIterator[tuple[str, HouseMind]]:
    clock = SimulatedClock(datetime(2026, 11, 2, 19, 30, tzinfo=UTC))
    demo = load_demo_house("family_home", clock, "nl")
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], tmp_path), set(demo.pet_areas))
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, preferences, created) VALUES(?,?,?,?,?)",
        (ADMIN, ADMIN, 4, SEEN, "2026-10-01"),
    )
    await hm._refresh_people()
    await hm.db.set_setting("vesta_window", False)  # her window would lie over the page
    runner = web.AppRunner(create_app(hm, DIST, ingress_only=False, demo=True))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    yield f"http://127.0.0.1:{runner.addresses[0][1]}/", hm
    await runner.cleanup()
    await hm.stop()


async def test_one_proef_sliders_to_100_and_always_on(house: tuple[str, HouseMind]) -> None:
    url, hm = house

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
        await page.evaluate(CLICK, ["nav button", t("tabs.brain")])
        await page.evaluate(CLICK, ["main button", t("ui.brain.tab.devices")])
        await page.evaluate(OPEN, LAMP)
        await page.evaluate(SWITCH)  # a lamp nobody set: its standen on first
        await page.wait_for_selector(".levels .stand")

        # One kind of Proef: none for the whole room under the window.
        sheet = await page.evaluate(
            "() => document.querySelector('.levels').parentElement.textContent"
        )
        assert "Proef een stand" not in sheet
        assert "Wordt meteen bewaard" not in sheet

        # Maximaal lower takes the others down; Gedimd higher takes them up, all to 100%.
        assert await page.evaluate(VALUES) == ["15%", "35%", "60%", "100%"]
        await page.evaluate(SLIDE, [3, 30])
        assert await page.evaluate(VALUES) == ["15%", "30%", "30%", "30%"]
        await page.evaluate(SLIDE, [0, 100])
        assert await page.evaluate(VALUES) == ["100%", "100%", "100%", "100%"]

        # Altijd aan, on Normaal: the stand row shows, the wait before off goes away.
        text = await page.evaluate(TEXT)
        assert t("ui.stands.keep.legend") in text and t("ui.stands.keep.off") in text
        await page.evaluate(PICK, t("ui.stands.keep.on"))
        text = await page.evaluate(TEXT)
        assert t("ui.stands.keep.stand_label") in text and t("ui.stands.keep.safety") in text
        assert t("ui.stands.wait.title") not in text
        await page.evaluate(CLICK, ["div.levels .keep-stand button", t("stands.stand.normal")])
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/standen-altijd-aan.png")
        assert LAMP not in hm.light_levels.own  # nothing kept before Bewaren (E5.18)
        await page.evaluate(CLICK, ["div.levels .buttons button", t("ui.stands.save")])
        await page.wait_for_timeout(500)
        kept = hm.light_levels.own[LAMP]
        assert kept.pct == (100, 100, 100, 100)
        assert (kept.keep, kept.keep_stand) == ("on", 1)

        # Beside the lamp in the list: what was chosen.
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(500)
        row = await page.evaluate(
            f"() => document.querySelector('main li[data-id=\"{LAMP}\"]').textContent"
        )
        assert "Altijd aan · Normaal" in row
        await context.close()
        await browser.close()
