"""She never listens to herself: the microphone opens when she has finished speaking, however late
her voice begins, and after her own question you can answer aloud (E10.30, B-613, B-614), in a
real browser with a pretend microphone and a voice that comes in pieces.

Runs only on request, like tests/test_ui.py:
``uv run pytest -m ui tests/test_ui_vesta_listens_after.py`` (needs a built frontend and
``uv run playwright install chromium`` once). Each test fails without the change."""

from __future__ import annotations

import asyncio
import math
import struct
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from housemind.ai.voice import RATE, wav_header
from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server.web import create_app
from tests.test_ui_vesta_question import ADMIN, DIST, ROOT, SEEN
from tests.test_vesta_asks import _proposal

playwright = pytest.importorskip("playwright.async_api")

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]
SOUND = "/api/tts_proxy/test.wav"
SPOKEN_S = 1.6
# What the page does, in order: her voice, and the microphone.
WATCH = """() => {
  window.__seen = [];
  const Real = window.Audio;
  window.Audio = function (...a) {
    const el = new Real(...a);
    for (const what of ["playing", "ended"])
      el.addEventListener(what, () => el.src.includes("test.wav") && window.__seen.push(what));
    return el;
  };
  const media = navigator.mediaDevices, ask = media.getUserMedia.bind(media);
  media.getUserMedia = (c) => { window.__seen.push("microphone"); return ask(c); };
}"""


class Speaks:
    """Her voice from far away: ``late`` seconds before the first piece."""

    late = 0.0
    silent = False

    async def sound(self, request: web.Request) -> web.StreamResponse:
        if self.silent:
            raise web.HTTPNotFound()
        response = web.StreamResponse(headers={"Content-Type": "audio/wav"})
        await response.prepare(request)
        await asyncio.sleep(self.late)
        tone = (int(5000 * math.sin(i * 0.06)) for i in range(int(RATE * SPOKEN_S)))
        await response.write(wav_header(None) + b"".join(struct.pack("<h", v) for v in tone))
        return response


@pytest.fixture
async def house(tmp_path: Path) -> AsyncIterator[tuple[str, HouseMind, Speaks]]:
    clock = SimulatedClock(datetime(2026, 10, 27, 11, 0, tzinfo=UTC))
    demo = load_demo_house("extended", clock, "nl")
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], tmp_path), set(demo.pet_areas))
    await hm.start(autorun=False)
    hm.activated = True
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, preferences, created) VALUES(?,?,?,?,?)",
        (ADMIN, ADMIN, 3, SEEN, "2026-10-01"),
    )
    await hm._refresh_people()
    voice = Speaks()

    async def vesta_audio(text: str, language: str | None = None) -> str:
        return SOUND

    hm.vesta_audio = vesta_audio  # type: ignore[method-assign]
    app = create_app(hm, DIST, ingress_only=False, demo=True)
    app.router.add_get(SOUND, voice.sound)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    yield f"http://127.0.0.1:{runner.addresses[0][1]}/", hm, voice
    await runner.cleanup()
    await hm.stop()


async def _page(p: Any, url: str, aloud: bool = True) -> tuple[Any, Any]:
    browser = await p.chromium.launch(
        args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"]
    )
    context = await browser.new_context(
        viewport={"width": 1280, "height": 800},
        locale="nl-NL",
        extra_http_headers={"X-Remote-User-Id": ADMIN},
    )
    page = await context.new_page()
    await page.add_init_script(f"({WATCH})()")
    if aloud:
        await page.add_init_script("localStorage.setItem('housemind.voice', 'on')")
    await page.goto(url)
    return browser, page


async def _seen(page: Any, what: str, within: int = 15000) -> list[str]:
    await page.wait_for_function("(w) => window.__seen.includes(w)", arg=what, timeout=within)
    return list(await page.evaluate("() => window.__seen"))


@pytest.mark.parametrize("late", [0.0, 5.0], ids=["at once", "after five seconds"])
async def test_the_microphone_waits_until_she_has_finished(
    house: tuple[str, HouseMind, Speaks], late: float
) -> None:
    """After a tap she asks what she can do. Her voice begins late: until it is over the
    microphone stays shut, and then it opens."""
    url, _hm, voice = house
    voice.late = late
    async with playwright.async_playwright() as p:
        browser, page = await _page(p, url)
        await page.get_by_role("button", name="Vraag Vesta").first.click()
        assert await _seen(page, "microphone") == ["playing", "ended", "microphone"]
        await playwright.expect(page.locator(".window .status")).to_have_text("Ik luister…")
        await browser.close()


async def test_without_a_sound_she_listens_soon(house: tuple[str, HouseMind, Speaks]) -> None:
    """The sound cannot be fetched: she does not wait for it, and listens."""
    url, _hm, voice = house
    voice.silent = True
    async with playwright.async_playwright() as p:
        browser, page = await _page(p, url)
        await page.get_by_role("button", name="Vraag Vesta").first.click()
        assert await _seen(page, "microphone", 6000) == ["microphone"]
        await browser.close()


@pytest.mark.parametrize("aloud", [True, False], ids=["aloud", "only read"])
async def test_her_own_question_can_be_answered_aloud(
    house: tuple[str, HouseMind, Speaks], aloud: bool
) -> None:
    """She asks something herself. Where she says it aloud she listens after it, with her buttons
    still there; where you only read it, the microphone stays shut until a tap on her."""
    url, hm, _voice = house
    async with playwright.async_playwright() as p:
        browser, page = await _page(p, url, aloud)
        await page.mouse.click(640, 790)  # a tap anywhere: from now on the page may make sound
        await _proposal(hm, "lights_on_when_dark", "light.kitchen", "kitchen", "light.turn_on")
        await hm._notify()
        window = page.locator(".window")
        await playwright.expect(window).to_be_visible(timeout=15000)
        buttons = await window.locator(".buttons button").count()
        assert buttons >= 2
        if aloud:
            assert await _seen(page, "microphone") == ["playing", "ended", "microphone"]
            assert await window.locator(".buttons button").count() >= buttons
        else:
            await page.wait_for_timeout(3500)
            assert await page.evaluate("() => window.__seen") == []
        await browser.close()
