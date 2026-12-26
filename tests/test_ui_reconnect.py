"""The screen connects again at once (E16.7, B-371), in a real browser. "Geen verbinding – opnieuw
proberen…" stayed on the screen: each try waited twice as long as the one before, up to half a
minute, and in a tab in the background longer still. Now the screen tries at once when you come
back to it or the network is back, and while you look at it never waits more than ten seconds.

Runs only on request, like tests/test_ui.py:
``uv run pytest -m ui tests/test_ui_reconnect.py`` (needs a built frontend and
``uv run playwright install chromium`` once). Each test fails without the change."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp import WSCloseCode, web

from housemind import __version__
from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server.web import APP_KEY, SESSIONS_KEY, create_app

playwright = pytest.importorskip("playwright.async_api")

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"
SEEN = f'{{"onboarded": true, "tour": [1, 2, 3, 4], "seen_version": "{__version__}"}}'
PERSON = "demo-user-1"
OFFLINE = "p.offline"  # 'Geen verbinding – opnieuw proberen…'

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]


class Served:
    """HouseMind behind a port that can go away and come back, as during an update or when
    the network drops."""

    def __init__(self, app: web.Application, runner: web.AppRunner, site: web.TCPSite) -> None:
        self.app, self.runner, self.site = app, runner, site
        self.port = runner.addresses[0][1]
        self.url = f"http://127.0.0.1:{self.port}/"

    async def down(self) -> None:
        await self.site.stop()
        for session in [*self.app[SESSIONS_KEY]]:
            await session.ws.close(code=WSCloseCode.GOING_AWAY)

    async def up(self) -> None:
        self.site = web.TCPSite(self.runner, "127.0.0.1", self.port)
        await self.site.start()


@pytest.fixture
async def served(tmp_path: Path) -> AsyncIterator[Served]:
    clock = SimulatedClock(datetime(2026, 11, 3, 15, 0, tzinfo=UTC))
    demo = load_demo_house("family_home", clock, "nl")
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], tmp_path), set())
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, preferences, created) VALUES(?,?,?,?,?)",
        (PERSON, PERSON, 4, SEEN, "2026-10-01"),
    )
    await hm._refresh_people()
    await hm.db.set_setting("vesta_window", False)  # her window would lie over the page
    app = create_app(hm, DIST, ingress_only=False, demo=True)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    yield Served(app, runner, site)
    await runner.cleanup()
    await hm.stop()


async def _lost(browser: Any, served: Served, gone: float) -> tuple[Any, Any]:
    """The screen open and connected; then HouseMind is away for ``gone`` seconds, and back.
    The screen says it has no connection; its tries grew longer in the meantime."""
    ctx = await browser.new_context(
        viewport={"width": 1280, "height": 900},
        locale="nl-NL",
        extra_http_headers={"X-Remote-User-Id": PERSON},
    )
    page = await ctx.new_page()
    await page.goto(served.url)
    await page.wait_for_selector("nav button", timeout=10000)
    await page.wait_for_selector(OFFLINE, state="detached", timeout=10000)
    await served.down()
    await page.wait_for_selector(OFFLINE, timeout=5000)
    assert "opnieuw proberen" in await page.locator(OFFLINE).inner_text()
    await page.wait_for_timeout(gone * 1000)
    await served.up()
    return ctx, page


async def test_back_on_the_screen_it_connects_at_once(served: Served) -> None:
    """Coming back to the screen: it tries at once. Before, the next try came only after the
    wait, which had grown to eight seconds here – and to half a minute after a while."""
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        _ctx, page = await _lost(browser, served, 9)  # tries at 1, 3 and 7 s; the next at 15
        start = time.monotonic()
        await page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        await page.wait_for_selector(OFFLINE, state="detached", timeout=2500)
        assert time.monotonic() - start < 2.5
        await browser.close()


async def test_the_network_back_it_connects_at_once(served: Served) -> None:
    """The network was away and is back: the screen tries at once."""
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        ctx, page = await _lost(browser, served, 9)
        await ctx.set_offline(True)
        start = time.monotonic()
        await ctx.set_offline(False)  # the browser says the network is back
        await page.wait_for_selector(OFFLINE, state="detached", timeout=2500)
        assert time.monotonic() - start < 2.5
        await browser.close()


async def test_on_the_screen_it_never_waits_more_than_ten_seconds(served: Served) -> None:
    """While you look at it, at most ten seconds between two tries, also after a long time
    away (an update takes about a minute); before, half a minute."""
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        _ctx, page = await _lost(browser, served, 16)  # tries at 1, 3, 7 and 15 s
        start = time.monotonic()
        await page.wait_for_selector(OFFLINE, state="detached", timeout=12000)
        assert time.monotonic() - start < 10.5  # the next at 25 s; before at 31 s
        await browser.close()


async def _open(browser: Any, served: Served, **context: Any) -> Any:
    ctx = await browser.new_context(
        **{
            "viewport": {"width": 1280, "height": 900},
            "locale": "nl-NL",
            "extra_http_headers": {"X-Remote-User-Id": PERSON},
            **context,
        }
    )
    page = await ctx.new_page()
    await page.goto(served.url)
    return page


async def _devices(page: Any) -> Any:
    """Brein › Apparaten with every room open."""
    await page.get_by_role("button", name="Brein", exact=True).first.click()
    await page.get_by_role("tab", name="Apparaten", exact=True).click()
    await page.wait_for_selector(".devices li[data-id]", state="attached", timeout=5000)
    await page.evaluate(
        "() => document.querySelectorAll('.devices details.group:not([open]) > summary')"
        ".forEach((s) => s.click())"
    )
    return page.locator("section.devices")


def _alone(devices: Any, entity: str) -> Any:
    return devices.locator(f'li[data-id="{entity}"]').get_by_role("checkbox", name="Met rust laten")


# The button of the message: is it what you would tap there, and not something above it?
ON_TOP = """(b) => {
  const box = b.getBoundingClientRect();
  const hit = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
  return hit === b || b.contains(hit);
}"""


async def test_two_quick_ticks_both_stay(served: Served) -> None:
    """Two lamps left alone with two quick taps, faster than the list comes back: both stay
    ticked and are kept (audit P2-43); before, the first one was gone."""
    hm = served.app[APP_KEY]
    lamps = sorted(e for e in hm.model.entities if e.startswith("light."))[:2]
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _open(browser, served)
        devices = await _devices(page)
        await page.evaluate(
            "(ids) => ids.forEach((id) => document.querySelector("
            '`.devices li[data-id="${id}"] label.toggle input`).click())',
            lamps,
        )
        for lamp in lamps:
            await playwright.expect(_alone(devices, lamp)).to_be_checked()
        await page.wait_for_timeout(700)  # the list came back from HouseMind
        for lamp in lamps:
            await playwright.expect(_alone(devices, lamp)).to_be_checked()
        assert await hm.setting("excluded") == lamps
        await browser.close()


async def test_a_tap_without_a_connection_says_so_above_the_window(served: Served) -> None:
    """No connection: a tick goes back and the screen says that it did not arrive – also with a
    window open, above it and with a button you can tap or reach with Tab (audit P2-43)."""
    said = "Geen verbinding. Dit is niet aangekomen. Doe het straks opnieuw."
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _open(browser, served)
        devices = await _devices(page)
        lamp = sorted(e for e in served.app[APP_KEY].model.entities if e.startswith("light."))[0]
        await served.down()
        await page.wait_for_selector(OFFLINE, timeout=5000)
        await _alone(devices, lamp).click()
        message = page.get_by_role("alert")
        await playwright.expect(message).to_contain_text(said)
        await playwright.expect(_alone(devices, lamp)).not_to_be_checked()
        await message.get_by_role("button", name="Oké").click()
        await playwright.expect(message).not_to_contain_text(said)
        # Over an open window: the pause window, and its button.
        await page.locator("button.dock-pause").click()
        dialog = page.get_by_role("dialog")
        await dialog.get_by_role("button", name="Tot ik hem weer aanzet").click()
        await playwright.expect(message).to_contain_text(said)
        ok = message.get_by_role("button", name="Oké")
        assert await ok.evaluate(ON_TOP)
        await browser.close()


async def test_a_message_above_a_window_is_reached_with_the_keyboard(served: Served) -> None:
    """The window keeps Tab inside; the message about it lies above it, and Tab comes there too
    and goes on in the window."""
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _open(browser, served)
        await page.wait_for_selector("nav button", timeout=10000)
        await page.get_by_role("button", name="Mijn voorkeuren").click()
        dialog = page.get_by_role("dialog")
        await dialog.wait_for()
        session = next(iter(served.app[SESSIONS_KEY]))
        await session._refuse("ui.went_wrong")
        ok = page.get_by_role("alert").get_by_role("button", name="Oké")
        await ok.wait_for()
        assert await ok.evaluate(ON_TOP)
        await dialog.get_by_role("button", name="Sluiten").focus()
        await page.keyboard.press("Shift+Tab")  # before the first one: the message
        await playwright.expect(ok).to_be_focused()
        await page.keyboard.press("Tab")
        assert await dialog.evaluate("(d) => d.contains(document.activeElement)")
        await browser.close()


async def test_the_list_is_new_after_the_connection_came_back(served: Served) -> None:
    """Brein › Apparaten stays open while HouseMind is away. What changed meanwhile is there
    once it is back, and it follows again – not only after another tab (audit P3-16)."""
    hm = served.app[APP_KEY]
    lamp = sorted(e for e in hm.model.entities if e.startswith("light."))[0]
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _open(browser, served)
        devices = await _devices(page)
        await playwright.expect(_alone(devices, lamp)).not_to_be_checked()
        await served.down()
        await page.wait_for_selector(OFFLINE, timeout=5000)
        await hm.set_house_setting("excluded", [lamp])
        await served.up()
        await page.wait_for_selector(OFFLINE, state="detached", timeout=12000)
        await playwright.expect(_alone(devices, lamp)).to_be_checked(timeout=3000)
        await browser.close()


@pytest.mark.parametrize("size", [(1280, 800), (800, 1280)])
async def test_the_wall_tablet_says_that_the_connection_is_gone(
    served: Served, size: tuple[int, int]
) -> None:
    """The tablet on the wall goes on showing the house as it was: it says that the connection is
    gone, and a tap on a scene or on Pauze says that it did not arrive (audit P2-43)."""
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _open(browser, served, viewport={"width": size[0], "height": size[1]})
        await page.evaluate("() => localStorage.setItem('housemind.tablet', 'living')")
        await page.reload()
        await page.wait_for_selector(".tablet [data-scene]", timeout=10000)
        await playwright.expect(page.locator(OFFLINE)).to_have_count(0)
        await served.down()
        line = page.locator(f".tablet {OFFLINE}")
        await line.wait_for(timeout=5000)
        assert await line.is_visible() and "opnieuw proberen" in await line.inner_text()
        await page.locator(".tablet .page").click(position={"x": 5, "y": 5})  # it wakes up
        await page.locator(".tablet button.ask").click()
        await playwright.expect(page.get_by_role("alert")).to_contain_text("Geen verbinding.")
        await served.up()
        await line.wait_for(state="detached", timeout=12000)
        await browser.close()
