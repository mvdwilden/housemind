"""A flowing conversation in a real browser (E10.52, chapter 170): a pretend microphone that says
something after a while, a stand-in for Google's line, and her voice in pieces.

Runs only on request, like tests/test_ui.py:
``uv run pytest -m ui tests/test_ui_flowing_conversation.py`` (needs a built frontend and
``uv run playwright install chromium`` once)."""

from __future__ import annotations

import asyncio
import math
import struct
import wave
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from housemind.ai.live import HEAR_RATE, Said, Sound, TurnOver
from housemind.ai.voice import RATE, VoiceConfig
from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server.web import create_app
from tests.test_flowing_conversation import FakeLine
from tests.test_gemini_voice import KEY, FakeTalker
from tests.test_ui_vesta_question import ADMIN, DIST, ROOT, SEEN

playwright = pytest.importorskip("playwright.async_api")

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]
QUIET_S, SPEAKS_S = 3.0, 1.2
QUESTION = "Hoe warm is het in de woonkamer?"
# What the page does with sound: pieces of her voice, and whether the microphone is on.
WATCH = """() => {
  window.__pieces = 0; window.__stopped = 0; window.__tracks = [];
  const pieces = AudioBufferSourceNode.prototype, { start, stop } = pieces;
  pieces.start = function (...a) { window.__pieces++; return start.apply(this, a); };
  pieces.stop = function (...a) { window.__stopped++; return stop.apply(this, a); };
  const media = navigator.mediaDevices, ask = media.getUserMedia.bind(media);
  media.getUserMedia = async (c) => {
    const stream = await ask(c);
    window.__tracks.push(...stream.getTracks());
    return stream;
  };
}"""


def tone(seconds: float, rate: int, loud: int = 9000) -> bytes:
    """Something like speech: a tone that goes up and down."""
    return b"".join(
        struct.pack("<h", int(loud * math.sin(i * 0.09) * (0.6 + 0.4 * math.sin(i / 900))))
        for i in range(int(rate * seconds))
    )


class Listens(FakeLine):
    """It passes on the question once somebody spoke and was quiet again; her answers last a
    while, so a person can talk through them."""

    lasts = 1.0
    takes = 0.0  # seconds to open

    async def open(self, voice: str, locale: str, orders: str) -> None:
        await asyncio.sleep(self.takes)
        await super().open(voice, locale, orders)

    async def pause(self) -> None:
        await super().pause()
        self.person(QUESTION)

    def _speak(self, text: str) -> None:
        if text:
            piece = tone(0.1, RATE, 5000)
            self.back(Said(text), *(Sound(piece) for _ in range(int(self.lasts * 10))))
        self.back(TurnOver())


@pytest.fixture
async def talking(tmp_path: Path) -> AsyncIterator[tuple[str, HouseMind, Listens, Path]]:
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
    line, google = Listens(), FakeTalker()
    hm.gemini.make, hm.gemini.make_line = google, line
    await hm.gemini.configure(VoiceConfig(enabled=True, talk=True), KEY)
    await hm.gemini.consent(ADMIN, True)
    await hm.gemini.look(["nl-NL"])
    sound = tmp_path / "microphone.wav"
    with wave.open(str(sound), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(HEAR_RATE)
        out.writeframes(bytes(int(QUIET_S * HEAR_RATE) * 2) + tone(SPEAKS_S, HEAR_RATE))
        out.writeframes(bytes(60 * HEAR_RATE * 2))
    app = create_app(hm, DIST, ingress_only=False, demo=True)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    yield f"http://127.0.0.1:{runner.addresses[0][1]}/", hm, line, sound
    await runner.cleanup()
    await hm.stop()


async def _page(p: Any, url: str, sound: Path, wide: bool = True) -> tuple[Any, Any]:
    browser = await p.chromium.launch(
        args=[
            "--use-fake-ui-for-media-stream",
            "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={sound}%noloop",
        ]
    )
    context = await browser.new_context(
        viewport={"width": 1280, "height": 800} if wide else {"width": 390, "height": 844},
        locale="nl-NL",
        extra_http_headers={"X-Remote-User-Id": ADMIN},
    )
    page = await context.new_page()
    await page.add_init_script(f"({WATCH})()")
    await page.add_init_script("localStorage.setItem('housemind.voice', 'on')")
    await page.goto(url)
    return browser, page


async def _on(page: Any) -> bool:
    """Is a microphone open on this page?"""
    return bool(await page.evaluate("() => window.__tracks.some((t) => t.readyState === 'live')"))


async def _until(what: Any, within: float = 12.0) -> None:
    async with asyncio.timeout(within):
        while not what():  # noqa: ASYNC110 - what the page sends is not one event
            await asyncio.sleep(0.05)


async def test_one_tap_and_you_talk_with_her(
    talking: tuple[str, HouseMind, Listens, Path],
) -> None:
    """A tap: she speaks over the line and the microphone is open. What is said goes there, and
    the silence before it does not. Her answer is on the screen and sounds, and she listens
    again without another tap."""
    url, _hm, line, sound = talking
    async with playwright.async_playwright() as p:
        browser, page = await _page(p, url, sound)
        await page.get_by_role("button", name="Vraag Vesta").first.click()
        window = page.locator(".window")
        await playwright.expect(window.get_by_text("Stop het gesprek")).to_be_visible()
        await playwright.expect(window.get_by_text("gaat je stem naar Google")).to_be_visible()
        await _until(lambda: line.pauses == 1)
        spoke = sum(map(len, line.heard)) / (HEAR_RATE * 2)
        assert SPEAKS_S < spoke < SPEAKS_S + 2.6, "with a little before and after, no silence"
        await playwright.expect(window.locator(".turns")).to_contain_text(QUESTION)
        await _until(lambda: len(line.answers) == 1)
        shown = await window.locator(".subtitle").inner_text()
        assert line.answers[0][1] == shown.strip()
        await playwright.expect(window.locator(".doing")).to_contain_text("aan het praten")
        assert await page.evaluate("() => window.__pieces") >= 11
        await playwright.expect(window.locator(".status")).to_have_text("Ik luister…")
        assert await _on(page) and line.closed == 0
        await browser.close()
    await _until(lambda: line.closed == 1)


async def test_stop_and_silence_and_typing_shut_the_microphone(
    talking: tuple[str, HouseMind, Listens, Path],
) -> None:
    url, _hm, line, sound = talking
    async with playwright.async_playwright() as p:
        browser, page = await _page(p, url, sound)
        window = page.locator(".window")
        hang_up = window.get_by_text("Stop het gesprek")
        await page.get_by_role("button", name="Vraag Vesta").first.click()
        await hang_up.click()
        await _until(lambda: line.closed == 1)
        assert not await _on(page)
        await playwright.expect(hang_up).to_have_count(0)
        await playwright.expect(window).to_be_visible()  # there is something to read
        # A tap on her: on again, without a greeting. Typing ends it.
        greetings = len(line.told)
        await window.locator(".orb button").click()
        await playwright.expect(hang_up).to_be_visible()
        assert len(line.told) == greetings
        await window.locator("#vesta-type").fill("Hoe laat is het?")
        await _until(lambda: line.closed == 2)
        assert not await _on(page)
        await window.locator("#vesta-type").press("Enter")
        await playwright.expect(window.locator(".turns")).to_contain_text("Hoe laat is het?")
        await browser.close()


async def test_nobody_says_anything_and_it_is_over(
    talking: tuple[str, HouseMind, Listens, Path], tmp_path: Path
) -> None:
    url, _hm, line, _sound = talking
    silence = tmp_path / "silence.wav"
    with wave.open(str(silence), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(HEAR_RATE)
        out.writeframes(bytes(60 * HEAR_RATE * 2))
    async with playwright.async_playwright() as p:
        browser, page = await _page(p, url, silence, wide=False)
        await page.get_by_role("button", name="Vraag Vesta").first.click()
        await playwright.expect(page.get_by_text("Stop het gesprek")).to_be_visible()
        await _until(lambda: line.closed == 1, 14)
        assert not await _on(page) and line.heard == []
        await browser.close()


async def test_a_tap_while_she_talks_makes_her_stop(
    talking: tuple[str, HouseMind, Listens, Path],
) -> None:
    url, _hm, line, sound = talking
    line.lasts = 8.0
    async with playwright.async_playwright() as p:
        browser, page = await _page(p, url, sound)
        await page.get_by_role("button", name="Vraag Vesta").first.click()
        window = page.locator(".window")
        await playwright.expect(window.locator(".doing")).to_contain_text("aan het praten")
        await window.locator(".orb button").click()
        await playwright.expect(window.locator(".doing")).to_contain_text("aan het luisteren")
        assert await page.evaluate("() => window.__stopped") > 0
        await page.wait_for_function("() => window.__tracks.some((t) => t.readyState === 'live')")
        assert line.closed == 0
        await browser.close()


async def test_without_the_line_she_listens_in_steps(
    talking: tuple[str, HouseMind, Listens, Path],
) -> None:
    """No internet: the way it always was, with the seconds that run down (E10.53)."""
    url, _hm, line, sound = talking
    line.fails = "unreachable"
    async with playwright.async_playwright() as p:
        browser, page = await _page(p, url, sound)
        await page.get_by_role("button", name="Vraag Vesta").first.click()
        window = page.locator(".window")
        await playwright.expect(window.locator(".status")).to_have_text("Ik luister…")
        await playwright.expect(window.locator(".time")).to_be_visible()
        await playwright.expect(window.get_by_text("Stop het gesprek")).to_have_count(0)
        assert line.heard == []
        await browser.close()


async def test_no_microphone_when_you_chose_something_else_meanwhile(
    talking: tuple[str, HouseMind, Listens, Path],
) -> None:
    """The line takes a moment to open. Somebody goes to the typing field, and the microphone
    stays shut; later another page comes in front, and the conversation is over."""
    url, _hm, line, sound = talking
    line.takes = 1.0
    async with playwright.async_playwright() as p:
        browser, page = await _page(p, url, sound)
        window = page.locator(".window")
        await page.get_by_role("button", name="Vraag Vesta").first.click()
        await window.locator("#vesta-type").click()
        await _until(lambda: line.closed == 1)
        assert await page.evaluate("() => window.__tracks.length") == 0
        line.takes = 0.0
        await window.locator(".orb button").click()
        await page.wait_for_function("() => window.__tracks.some((t) => t.readyState === 'live')")
        await page.evaluate(
            """() => {
              Object.defineProperty(document, "hidden", { value: true, configurable: true });
              document.dispatchEvent(new Event("visibilitychange"));
            }"""
        )
        await _until(lambda: line.closed == 2)
        assert not await _on(page)
        await browser.close()
