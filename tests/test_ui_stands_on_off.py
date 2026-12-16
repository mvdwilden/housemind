"""The Standen window with one switch, in a real browser (E5.11, E5.18, E11.25; the
administrator, 16-12-2026).

At the top one switch: Standen gebruiken. Off, HouseMind goes by what it learned and the window
shows nothing to set; on, the standen, Altijd aan or uit and the minutes before off appear. No
"Vandaag met deze lamp", no "Laat alle vier zien", no "Laat HouseMind het leren": every button
but Proef sits at the bottom – Terug naar startwaarden and Bewaren. Bewaren says only
"Bewaard." in the head of the window, gone again within two seconds.

Runs only on request, like tests/test_ui.py: ``uv run pytest -m ui tests/test_ui_stands_on_off.py``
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
LAMP = "light.living_reading"

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]

OPEN = """async (id) => {
  document.querySelector(`main li[data-id="${id}"] button.levels`).click();
  await new Promise((r) => setTimeout(r, 800));
}"""
SHEET = """() => document.querySelector("div.levels").closest(".sheet").textContent"""
SWITCH = """async () => {
  document.querySelector("div.levels .use input[role=switch]").click();
  await new Promise((r) => setTimeout(r, 300));
}"""
# Where the buttons are: Proef in a stand, a choice in "Wat doet HouseMind", the rest at the
# bottom – the last thing in the window.
BUTTONS = """() => {
  const levels = document.querySelector("div.levels");
  const loose = [...levels.querySelectorAll("button")].filter(
    (b) => !b.closest(".stand") && !b.closest("fieldset.keep") && !b.closest(".buttons"));
  const bottom = levels.lastElementChild;
  return [loose.map((b) => b.textContent.trim()), bottom.classList.contains("buttons"),
          [...bottom.querySelectorAll("button")].map((b) => b.textContent.trim())];
}"""
WAIT = """async (minutes) => {
  const input = document.querySelector("div.levels .wait input[type=range]");
  input.value = String(minutes);
  input.dispatchEvent(new Event("input", { bubbles: true }));
  await new Promise((r) => setTimeout(r, 200));
}"""
SAVE = """() => document.querySelector("div.levels .buttons button.primary").click()"""
HEAD = """() => document.querySelector("div.levels").closest(".sheet").querySelector(".head")
  .textContent.trim()"""
NOTICES = """() => [...document.querySelectorAll(".notices, .sheet .foot")]
  .map((n) => n.textContent.trim()).join(" ")"""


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


STANDS = "() => document.querySelectorAll('div.levels .stand').length"


async def test_one_switch_buttons_at_the_bottom_and_bewaard_at_the_top(
    house: tuple[str, HouseMind],
) -> None:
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
        row = f'main li[data-id="{LAMP}"]'
        await page.wait_for_selector(f"{row} button.levels")
        assert t("ui.stands.off_line") in await page.evaluate(
            f"() => document.querySelector('{row}').textContent"
        )

        # A lamp nobody set: the switch is off and there is nothing to set.
        await page.evaluate(OPEN, LAMP)
        await page.wait_for_selector("div.levels .use")
        sheet = await page.evaluate(SHEET)
        assert t("ui.stands.use.label") in sheet and t("ui.stands.use.off_hint") in sheet
        assert not await page.evaluate(STANDS)
        for gone in ("Vandaag met deze lamp", "Laat alle vier zien", "Laat HouseMind het leren"):
            assert gone not in sheet, gone
        assert await page.evaluate(BUTTONS) == [[], True, [t("ui.stands.save")]]

        # On: the standen and the minutes appear; every button but Proef at the bottom.
        await page.evaluate(SWITCH)
        await page.wait_for_selector("div.levels .stand")
        sheet = await page.evaluate(SHEET)
        assert t("ui.stands.use.on_hint") in sheet and t("ui.stands.wait.title") in sheet
        for gone in ("Vandaag met deze lamp", "Laat alle vier zien", "Laat HouseMind het leren"):
            assert gone not in sheet, gone
        loose, last, bottom = await page.evaluate(BUTTONS)
        assert loose == [] and last is True, loose
        assert bottom == [t("ui.stands.reset"), t("ui.stands.save")]
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/standen-aan.png")

        # Bewaren: "Bewaard." in the head of the window, no message – gone within two seconds.
        await page.evaluate(WAIT, 0)
        assert LAMP not in hm.light_levels.own  # nothing kept before Bewaren (E5.18)
        await page.evaluate(SAVE)
        await page.wait_for_function(
            "() => document.querySelector('.sheet .head .side')?.textContent.includes('Bewaard')",
            timeout=1500,
        )
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/standen-bewaard.png")
        assert "bewaard" not in (await page.evaluate(NOTICES)).lower()
        assert hm.light_levels.active(LAMP) and hm.light_levels.off_wait(LAMP) == 0
        await page.wait_for_timeout(2300)
        assert "Bewaard" not in await page.evaluate(HEAD)

        # Off again: HouseMind goes by what it learned, and what was set waits for the switch.
        await page.evaluate(SWITCH)
        assert not await page.evaluate(STANDS)
        await page.evaluate(SAVE)
        await page.wait_for_timeout(600)
        assert not hm.light_levels.active(LAMP)
        assert hm.light_levels.off_wait(LAMP) is None
        assert hm.light_levels.stored_wait(LAMP) == 0
        await context.close()
        await browser.close()
