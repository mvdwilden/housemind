"""The gate's checks as a bar in the Logboek, in a real browser, from the administrator's side
(30-11-2026: the list under "De controles" could be "mooier, bijvoorbeeld een balkje met een soort
voortgang"). On Expert a decision shows six short segments – green passed, orange where it
stopped, grey not reached – and no line under it (10-12-2026: "6 van 6 goed" and "Gestopt bij
Nu" said what the bar shows); a tap on a check says what it means. Each line of the Logboek says
its date beside its time, and of a decision the outcome once, not "Gedaan · … · gedaan".

Runs with the screens: ``pytest -m ui tests/test_ui_gate_bar.py`` (a built frontend and
Playwright's Chromium). Each test fails without the change."""

from __future__ import annotations

import json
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
    """A decision that went through: six green segments. One that stopped: two green, Nu orange
    with ✕, the rest grey – why is in the line above, once. Under the bar no line: not '6 van 6
    goed', not 'Gestopt bij Nu.' (a screen reader still hears it in the bar's name). A tap on Nu
    says what that check means."""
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
              under: [...e.children].filter(c => c.tagName === 'P').map(c => c.textContent.trim()),
              name: e.getAttribute('aria-label'),
            }))"""
        )
        done = next(b for b in bars if b["states"] == ["ok"] * 6)
        assert done["under"] == [] and done["name"] == "De controles: 6 van 6 goed"
        stopped = next(b for b in bars if "stop" in b["states"])
        assert stopped["states"] == ["ok", "ok", "stop", "none", "none", "none"]
        assert stopped["under"] == [] and stopped["name"] == "De controles: Gestopt bij Nu."
        assert not await page.get_by_text("6 van 6 goed").count()
        assert not await page.get_by_text("Gestopt bij Nu").count()
        assert not await page.get_by_text("Gestopt bij de controle").count()
        assert not await page.get_by_text("Alle 6 controles goed").count()
        gate = page.locator(".gate", has=page.locator("li.stop")).first
        await gate.get_by_role("button", name="Nu – hier gestopt").click()
        assert "goed moment" in await gate.locator(".means").inner_text()
        await browser.close()


async def test_a_line_says_its_date_and_its_outcome_once(house: str) -> None:
    """The administrator's Logboek (10-12-2026), with Soort, Onderdeel and Uitkomst chosen
    under Kolommen as on their screen: the header of a decision says the date beside the time
    ('19 okt 19:30'), and its outcome once – 'gedaan' or 'niet gedaan', no 'Gedaan' before it.
    Periode offers no Laatste 30 dagen: the Logboek keeps a week."""
    shown = ["day", "time", "kind", "room", "part", "outcome"]
    columns = {"lists": {"logbook": {"columns": shown}}}
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            locale="nl-NL",
            extra_http_headers={"X-Remote-User-Id": ADMIN},
        )
        page = await ctx.new_page()
        await page.add_init_script(
            f"localStorage.setItem('housemind.device', {json.dumps(json.dumps(columns))})"
        )
        await page.goto(house)
        await page.wait_for_selector("nav button")
        await page.evaluate(TAB, "Logboek")
        await page.wait_for_selector(".gate")
        heads = await page.locator("li.done .line").evaluate_all(
            """ls => ls.map(l => [...l.querySelectorAll('.cells dd')]
                 .map(d => d.textContent.replace('·', '').trim()))"""
        )
        assert heads, "no decisions in the Logboek"
        for cells in heads:
            assert cells[0].startswith("19 okt\u00a0"), cells  # the date beside the time
            assert len(cells[0]) == len("19 okt 19:30"), cells
            assert "Gedaan" not in cells and "Alleen bekeken" not in cells, cells  # not twice
            assert cells[-1] in ("gedaan", "niet gedaan", "voorgesteld", "alleen bekeken"), cells
        assert any(c[-1] == "niet gedaan" for c in heads) and any(c[-1] == "gedaan" for c in heads)
        period = page.locator("select", has=page.locator("option", has_text="Laatste 2 dagen"))
        options = await period.locator("option").all_inner_texts()
        assert "Laatste 7 dagen" in options and "Laatste 30 dagen" not in options
        await browser.close()
