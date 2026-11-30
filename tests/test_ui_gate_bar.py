"""The gate's checks as a bar in the Logboek, in a real browser, from the administrator's side
(30-11-2026: the list under "De controles" could be "mooier, bijvoorbeeld een balkje met een soort
voortgang"). On Expert a decision shows six short segments – green passed, orange where it
stopped, grey not reached – with one line under it; a tap on a check says what it means.

Runs with the screens: ``pytest -m ui tests/test_ui_gate_bar.py`` (a built frontend and
Playwright's Chromium). Each test fails without the change."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC
from pathlib import Path

import pytest
from aiohttp import web

from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind, Paths
from housemind.server.web import create_app
from housemind.world.house_mode import HouseMode
from tests.test_mind import EVENING
from tests.test_ui_proof import ADMIN, DIST, SEEN, TAB

playwright = pytest.importorskip("playwright.async_api")

pytestmark = [pytest.mark.ui, pytest.mark.skipif(not DIST.exists(), reason="frontend not built")]
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
async def house(tmp_path: Path) -> AsyncIterator[str]:
    """The family house on an evening: the living room's light went on by itself, and later,
    paused, someone came in again – stopped at Nu."""
    clock = SimulatedClock(EVENING.astimezone(UTC))
    demo = load_demo_house("family_home", clock, "nl")
    ha = demo.ha
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set())
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, preferences, created) VALUES(?,?,?,?,?)",
        (ADMIN, ADMIN, 4, SEEN, "2026-10-01"),
    )
    await hm._refresh_people()
    assert hm.learning is not None and hm.world is not None
    hm.learning.steps[("light_on_entry", "living")] = Step.AUTONOMOUS
    hm.world.modes.mode = HouseMode.HOME
    await ha.simulate("binary_sensor.living_presence", "on")
    await hm.tick()
    await hm.pause(30)
    await ha.simulate("binary_sensor.living_presence", "off")
    await clock.advance(20 * 60)
    await hm.tick()
    await ha.simulate("binary_sensor.living_presence", "on")
    await hm.tick()
    runner = web.AppRunner(create_app(hm, DIST, ingress_only=False, demo=True))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    yield f"http://127.0.0.1:{runner.addresses[0][1]}/"
    await runner.cleanup()
    await hm.stop()


async def test_each_decision_shows_its_checks_as_a_bar(house: str) -> None:
    """A decision that went through: six green segments, '6 van 6 goed'. One that stopped:
    two green, Nu orange with ✕, the rest grey, and 'Gestopt bij Nu.' – why is in the line
    above, once. A tap on Nu says what that check means."""
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            locale="nl-NL",
            extra_http_headers={"X-Remote-User-Id": ADMIN},
        )
        page = await ctx.new_page()
        await page.goto(house)
        await page.wait_for_selector("nav button")
        await page.evaluate(TAB, "Logboek")
        await page.wait_for_selector(".gate")
        bars = await page.locator(".gate").evaluate_all(
            """g => g.map(e => ({
              states: [...e.querySelectorAll('li')].map(li => li.className.split(' ')[0]),
              summary: e.querySelector('.summary').textContent.trim(),
            }))"""
        )
        done = next(b for b in bars if b["states"] == ["ok"] * 6)
        assert done["summary"] == "6 van 6 goed"
        stopped = next(b for b in bars if "stop" in b["states"])
        assert stopped["states"] == ["ok", "ok", "stop", "none", "none", "none"]
        assert stopped["summary"] == "Gestopt bij Nu."  # why: in the line above, once
        assert not await page.get_by_text("Gestopt bij de controle").count()
        assert not await page.get_by_text("Alle 6 controles goed").count()
        gate = page.locator(".gate", has=page.locator("li.stop")).first
        await gate.get_by_role("button", name="Nu – hier gestopt").click()
        assert "goed moment" in await gate.locator(".means").inner_text()
        await browser.close()
