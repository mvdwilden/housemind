"""An emergency lies above every window (E11.3; final audit, R3-P2-42), in a real browser. Someone
who had a sheet or Vesta's window open saw nothing of smoke in the house: the card was on the page
behind it. Now it lies on top until it is over or someone puts it away; and on a wall tablet the
red screen goes before Vesta's window.

Runs only on request, like tests/test_ui.py:
``uv run pytest -m ui tests/test_ui_emergency_on_top.py`` (needs a built frontend and
``uv run playwright install chromium`` once). Each test fails without the change."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from housemind import __version__
from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.ha.fake import FakeHomeAssistant
from housemind.runtime import HouseMind, Paths
from housemind.server.web import create_app

playwright = pytest.importorskip("playwright.async_api")

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"
SEEN = f'{{"onboarded": true, "tour": [1, 2, 3, 4], "seen_version": "{__version__}"}}'
SMOKE = "binary_sensor.hall_smoke"
DANGER = "[data-danger]"
SHOTS = os.environ.get("HOUSEMIND_SHOTS")

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]
House = tuple[str, HouseMind, FakeHomeAssistant]

# What is really on top at the middle of this element: the element itself, or something over it.
ON_TOP = """(el) => {
  const r = el.getBoundingClientRect();
  const hit = document.elementFromPoint(r.x + r.width / 2, r.y + Math.min(24, r.height / 2));
  return r.height > 0 && !!hit && (hit === el || el.contains(hit));
}"""


@pytest.fixture
async def house(tmp_path: Path) -> AsyncIterator[House]:
    clock = SimulatedClock(datetime(2026, 11, 3, 15, 0, tzinfo=UTC))
    demo = load_demo_house("extended", clock, "nl")
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], tmp_path), set(demo.pet_areas))
    await hm.start(autorun=False)
    for level in (1, 3):
        await hm.db.execute(
            "INSERT INTO people(user_id, display_name, level, preferences, created)"
            " VALUES(?,?,?,?,?)",
            (f"demo-user-{level}", f"demo-user-{level}", level, SEEN, "2026-10-01"),
        )
    await hm._refresh_people()
    runner = web.AppRunner(create_app(hm, DIST, ingress_only=False, demo=True))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    yield f"http://127.0.0.1:{runner.addresses[0][1]}/", hm, demo.ha
    await runner.cleanup()
    await hm.stop()


async def _page(browser: Any, url: str, level: int, width: int, tablet: str = "") -> Any:
    context = await browser.new_context(
        viewport={"width": width, "height": 800},
        locale="nl-NL",
        extra_http_headers={"X-Remote-User-Id": f"demo-user-{level}"},
    )
    page = await context.new_page()
    if tablet:
        await page.add_init_script(f"localStorage.setItem('housemind.tablet', '{tablet}')")
    await page.goto(url)
    await page.wait_for_selector(".orb", timeout=10000)
    return page


async def _smoke(hm: HouseMind, ha: FakeHomeAssistant, on: bool) -> None:
    await ha.simulate(SMOKE, "on" if on else "off")
    await hm.settled()
    await hm.tick()


async def _shot(page: Any, name: str) -> None:
    if SHOTS:
        await page.wait_for_timeout(500)
        await page.screenshot(path=str(Path(SHOTS) / f"{name}.png"))


@pytest.mark.parametrize("width", [1280, 390], ids=["computer", "phone"])
@pytest.mark.parametrize("level", [1, 3])
@pytest.mark.parametrize("what", ["Mijn voorkeuren", "Help", "Vraag Vesta"])
async def test_smoke_shows_above_whatever_is_open(
    house: House, what: str, level: int, width: int
) -> None:
    """A sheet, the manual on the whole screen, Vesta's window: the message is on top, with what
    was done. Oké puts it away on this screen; the window is still there."""
    url, hm, ha = house
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, url, level, width)
        await page.get_by_role("button", name=what).first.click()
        window = page.locator("[role=dialog], [data-page]").first
        await playwright.expect(window).to_be_visible()
        assert await page.locator(DANGER).count() == 0
        await _smoke(hm, ha, True)
        danger = page.locator(DANGER)
        await playwright.expect(danger).to_be_visible(timeout=5000)
        assert "Rook gemeten" in await danger.inner_text()
        assert await danger.evaluate(ON_TOP)
        await _shot(page, f"nood-{what.split()[-1]}-{level}-{width}")
        oke = danger.get_by_role("button", name="Oké")
        for _ in range(60):  # Tab reaches it too, past what is in the window
            if await oke.evaluate("(el) => el === document.activeElement"):
                break
            await page.keyboard.press("Shift+Tab")
        assert await oke.evaluate("(el) => el === document.activeElement")
        await page.keyboard.press("Enter")
        await playwright.expect(danger).to_have_count(0)
        await playwright.expect(window).to_be_visible()
        await browser.close()


async def test_it_goes_when_the_emergency_is_over_and_stays_off_the_page(house: House) -> None:
    """With nothing open the card on the page is enough: not twice. Over is over."""
    url, hm, ha = house
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, url, 3, 1280)
        await _smoke(hm, ha, True)
        await playwright.expect(page.get_by_text("Rook gemeten").first).to_be_visible()
        assert await page.locator(DANGER).count() == 0
        await page.get_by_role("button", name="Mijn voorkeuren").first.click()
        await playwright.expect(page.locator(DANGER)).to_be_visible()
        await _smoke(hm, ha, False)
        await playwright.expect(page.locator(DANGER)).to_have_count(0, timeout=5000)
        await browser.close()


async def test_on_a_wall_tablet_the_red_screen_goes_before_vestas_window(house: House) -> None:
    """Someone was talking to her: the red screen lies above her window."""
    url, hm, ha = house
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, url, 3, 1280, "living")
        await page.mouse.click(400, 300)  # a touch wakes it
        await page.locator(".tablet").get_by_role("button", name="Vraag Vesta").click()
        await playwright.expect(page.locator(".window[role=dialog]")).to_be_visible()
        await _smoke(hm, ha, True)
        red = page.locator("[data-alarm]")
        await playwright.expect(red).to_be_visible(timeout=5000)
        assert await red.evaluate(ON_TOP)
        await _shot(page, "nood-tablet")
        assert await page.locator(DANGER).count() == 0  # not twice
        await browser.close()


async def test_on_another_page_and_scrolled_down(house: House) -> None:
    """In Brein there is no card, and on Huis it scrolls out of sight: then the message is on top.
    Back at the top of Huis the card is enough."""
    url, hm, ha = house
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, url, 3, 390)
        await _smoke(hm, ha, True)
        await playwright.expect(page.get_by_text("Rook gemeten").first).to_be_visible()
        assert await page.locator(DANGER).count() == 0
        scroll = "(top) => { document.querySelector('.scroller').scrollTop = top; }"
        await page.evaluate(scroll, 900)
        await playwright.expect(page.locator(DANGER)).to_be_visible()
        await page.evaluate(scroll, 0)
        await playwright.expect(page.locator(DANGER)).to_have_count(0)
        await page.locator("nav.tabs button").filter(has_text="Brein").first.click()
        await playwright.expect(page.locator(DANGER)).to_be_visible()
        await browser.close()


async def test_above_a_window_inside_brein(house: House) -> None:
    """The details of a part open there as a window of their own, on a phone: that counts too."""
    url, hm, ha = house
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, url, 3, 390)
        await page.locator("nav.tabs button").filter(has_text="Brein").first.click()
        await page.get_by_role("tab").filter(has_text="utonom").first.click()
        await page.locator(".split .row").first.click()
        await playwright.expect(page.get_by_role("dialog").first).to_be_visible()
        await _smoke(hm, ha, True)
        danger = page.locator(DANGER)
        await playwright.expect(danger).to_be_visible(timeout=5000)
        assert await danger.evaluate(ON_TOP)
        await _shot(page, "nood-brein-venster")
        await browser.close()
