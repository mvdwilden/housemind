"""A line that is open and dead, and the tick at a voice from a cloud, in a real browser (final
audit of 0.5.0, R3-P2-43 and R3-P2-13; E11.25, E10.12).

Runs only on request, like tests/test_ui.py:
``uv run pytest -m ui tests/test_ui_dead_line.py`` (needs a built frontend and
``uv run playwright install chromium`` once). Each test fails without the change."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator

import pytest

from housemind.core.model import State
from housemind.ha.adapter import Voice
from housemind.ha.fake import FakeHomeAssistant
from housemind.runtime import HouseMind
from tests.test_ui_one_save import HOUSE, MINE, _group, _open, _save, served  # noqa: F401
from tests.test_ui_reconnect import DIST, PERSON, Served, playwright

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]


class Line:
    """Between the browser and HouseMind. ``dead``: it stays open, and nothing comes through any
    more – a phone that goes from the wifi to its own network."""

    def __init__(self, port: int) -> None:
        self.port, self.dead = port, False
        self.tasks: set[asyncio.Task[None]] = set()

    async def start(self) -> str:
        self.server = await asyncio.start_server(self._through, "127.0.0.1", 0)
        return f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}/"

    async def _through(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        there, back = await asyncio.open_connection("127.0.0.1", self.port)
        old = not self.dead  # a connection made after the line died works again

        async def pipe(one: asyncio.StreamReader, two: asyncio.StreamWriter) -> None:
            with contextlib.suppress(Exception):
                while data := await one.read(65536):
                    if self.dead and old:
                        continue
                    two.write(data)
                    await two.drain()

        for work in (pipe(reader, back), pipe(there, writer)):
            self.tasks.add(asyncio.create_task(work))

    async def stop(self) -> None:
        self.server.close()
        for task in self.tasks:
            task.cancel()


@pytest.fixture
async def line(served: tuple[Served, HouseMind]) -> AsyncIterator[tuple[Line, str]]:  # noqa: F811
    through = Line(served[0].port)
    yield through, await through.start()
    await through.stop()


async def test_a_tap_on_a_dead_line_is_told_and_the_screen_comes_back(
    served: tuple[Served, HouseMind],  # noqa: F811
    line: tuple[Line, str],
) -> None:
    """Mijn voorkeuren, another level, Bewaren – and nothing came through. The screen was silent
    for as long as the line stayed open. Now it says so, connects again, and Bewaren works."""
    _server, hm = served
    through, url = line

    async def level() -> int:
        row = await hm.db.fetchone("SELECT level FROM people WHERE user_id = ?", (PERSON,))
        return int(row["level"]) if row is not None else 0

    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(
            viewport={"width": 1280, "height": 900},
            locale="nl-NL",
            extra_http_headers={"X-Remote-User-Id": PERSON},
        )
        page = await ctx.new_page()
        await page.goto(url)
        await page.wait_for_selector(".orb", timeout=10000)
        sheet = await _open(page, MINE, "Over mij")
        through.dead = True
        await sheet.get_by_role("button", name="Betrokken", exact=False).first.click()
        await _save(sheet).click()
        told = page.get_by_text("De verbinding viel weg", exact=False).first
        await playwright.expect(told).to_be_visible(timeout=30000)
        assert await level() == 4
        await page.wait_for_selector("p.offline", state="detached", timeout=15000)
        await playwright.expect(_save(sheet)).to_be_enabled()  # what was chosen is still there
        await _save(sheet).click()
        for _ in range(50):
            if await level() == 3:
                break
            await page.wait_for_timeout(100)
        assert await level() == 3
        await browser.close()


async def test_a_voice_from_a_cloud_has_a_tick_for_names(
    served: tuple[Served, HouseMind],  # noqa: F811
) -> None:
    """Huisinstellingen › Vesta: off until an administrator says yes, and only for a voice that
    does not work in the house."""
    server, hm = served
    assert isinstance(hm.ha, FakeHomeAssistant)
    for engine in ("tts.cloud_say", "tts.piper"):
        hm.ha.states[engine] = State(engine, "unknown", {"friendly_name": engine}, hm.clock.now())
    hm.ha.voice = Voice("tts.cloud_say", "nl-NL", None)
    tick = "Ook voornamen en afspraken uitspreken"
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(
            viewport={"width": 390, "height": 844},
            locale="nl-NL",
            extra_http_headers={"X-Remote-User-Id": PERSON},
        )
        page = await ctx.new_page()
        await page.goto(server.url)
        await page.wait_for_selector(".orb", timeout=10000)
        sheet = await _open(page, HOUSE, "Vesta")
        box = sheet.get_by_label(tick)
        await playwright.expect(box).not_to_be_checked()
        await box.click()
        assert not hm.cloud_voices  # nothing until Bewaren
        await _save(sheet).click()
        await playwright.expect(sheet.locator(".head")).to_contain_text("Bewaard.")
        assert hm.cloud_voices["tts.cloud_say"] is True
        await sheet.get_by_label("Stem", exact=False).first.select_option("tts.piper")
        await playwright.expect(sheet.get_by_label(tick)).to_have_count(0)
        await browser.close()
