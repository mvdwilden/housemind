"""The cards of Huis per floor, with what the floor plan showed; the floor plan is gone (E11.29,
design 139). The administrator (09-12-2026): "kan jij Kaarten (laten staan) en Plattegrond
samenvoegen tot 1 nieuwe 'Kaarten'? Plattegrond laat iets meer informatie zien, maar ook de
verschillende verdiepingen... kan je deze ook toepassen in Kaarten?" and "en verwijder
Plattegrond".

In a real browser, on Informed and Expert, on a phone and a computer: a heading per floor of
Home Assistant, the top floor first, an empty floor left out and a room on no floor last under
"Other rooms"; within a floor the rooms by name; one floor needs no heading. The living room
with four lamps on shows three with their percentage – the ceiling lamp at 35% – and "+1"; the
kitchen with someone in it has a bright edge, an empty room not; the switch has Cards and
Network only; WCAG in light and dark. Fails
without the change: the cards had no floors, no lamps and no edge, and Floor plan was there.

Runs with the screens: ``pytest -m ui tests/test_ui_cards_floors.py`` (a built frontend and
Playwright's Chromium)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from housemind import __version__
from housemind.core.clock import SimulatedClock
from housemind.core.model import Area
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server.web import create_app
from tests.test_ui import AXE, DIST, _axe

playwright = pytest.importorskip("playwright.async_api")

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not AXE.exists() or not DIST.exists(), reason="frontend not built"),
]
ROOT = Path(__file__).resolve().parents[1]
SEEN = f'{{"onboarded": true, "tour": [1, 2, 3, 4], "seen_version": "{__version__}"}}'
COMPUTER, PHONE = (1440, 900), (390, 844)
LAMPS = {  # the living room: four lamps on, the ceiling lamp at 35%
    "light.living_ceiling": 89,
    "light.living_reading": 200,
    "light.living_mood": 30,
    "light.living_room": 120,
}
# Per floor on the page: its heading (or none) and the names on its cards, in order.
FLOORS = """() => [...document.querySelectorAll('.house .floor')].map((f) => ({
  heading: f.querySelector('h3')?.textContent.trim() ?? null,
  rooms: [...f.querySelectorAll('.cards > li strong')].map((s) => s.textContent.trim()),
}))"""
CARD = """(name) => {
  const card = [...document.querySelectorAll('.house .cards button.room')]
    .find((b) => b.querySelector('strong').textContent.trim() === name);
  const style = getComputedStyle(card);
  const accent = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim();
  const probe = document.createElement('i');
  probe.style.color = accent;
  document.body.append(probe);
  const bright = getComputedStyle(probe).color;
  probe.remove();
  return {
    lamps: [...card.querySelectorAll('.lamps .lamp')].map((l) => l.textContent.trim()),
    more: card.querySelector('.lamps .more')?.textContent.trim() ?? null,
    moreTitle: card.querySelector('.lamps .more')?.title ?? null,
    occupied: card.classList.contains('occupied'),
    edge: style.borderTopColor === bright,
  };
}"""
SWITCH = """() => [...document.querySelectorAll('.house .switch button')]
  .map((b) => b.textContent.trim())"""


async def _serve(tmp_path: Path, one_floor: bool = False) -> tuple[web.AppRunner, HouseMind, str]:
    clock = SimulatedClock(datetime(2026, 11, 3, 19, 0, tzinfo=UTC))
    demo = load_demo_house("extended", clock, "nl")
    areas = demo.ha.model.areas
    for area in list(areas.values()):
        # The attic on no floor; or, for a house of one floor, every room on the ground floor.
        if one_floor:
            areas[area.id] = Area(area.id, area.name, "ground")
        elif area.id == "attic":
            areas[area.id] = Area(area.id, area.name, None)
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], tmp_path), set(demo.pet_areas))
    await hm.start(autorun=False)
    for level in (2, 4):
        await hm.db.execute(
            "INSERT INTO people(user_id, display_name, level, preferences, created) "
            "VALUES(?,?,?,?,?)",
            (f"user-{level}", f"Bewoner {level}", level, SEEN, "2026-10-01"),
        )
    await hm._refresh_people()
    await hm.db.set_setting("vesta_window", False)  # her window would lie over the page
    for entity, brightness in LAMPS.items():
        await demo.ha.simulate(entity, "on", {"brightness": brightness})
    await demo.ha.simulate("binary_sensor.kitchen_presence", "on")
    await hm.tick()
    runner = web.AppRunner(create_app(hm, DIST, ingress_only=False, demo=True))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    return runner, hm, f"http://127.0.0.1:{runner.addresses[0][1]}/"


@pytest.fixture
async def house(tmp_path: Path) -> AsyncIterator[tuple[str, HouseMind]]:
    runner, hm, url = await _serve(tmp_path)
    yield url, hm
    await runner.cleanup()
    await hm.stop()


async def _page(
    browser: Any, url: str, level: int, size: tuple[int, int], scheme: str = "light"
) -> Any:
    context = await browser.new_context(
        viewport={"width": size[0], "height": size[1]},
        color_scheme=scheme,
        locale="nl-NL",
        bypass_csp=True,  # only to add axe; the page itself is unchanged
        extra_http_headers={"X-Remote-User-Id": f"user-{level}"},
    )
    page = await context.new_page()
    await page.goto(url)
    await page.wait_for_selector(".house .cards", timeout=10000)
    return page


def _name(hm: HouseMind, area: str) -> str:
    return hm.model.areas[area].name


@pytest.mark.parametrize("level", [2, 4])
async def test_the_cards_stand_per_floor(house: tuple[str, HouseMind], level: int) -> None:
    """A heading per floor, top first, its rooms by name; an empty floor not; the attic last,
    under Other rooms."""
    url, hm = house
    floors = {f.id: f.name for f in hm.model.floors.values()}
    rooms = {
        floor: sorted(_name(hm, a.id) for a in hm.model.areas.values() if a.floor_id == floor)
        for floor in ("first", "ground")
    }
    want = [
        {"heading": floors["first"], "rooms": rooms["first"]},
        {"heading": floors["ground"], "rooms": rooms["ground"]},
        {"heading": hm.languages.text("nl", "ui.rooms_other"), "rooms": [_name(hm, "attic")]},
    ]
    views = [hm.languages.text("nl", f"ui.view.{v}") for v in ("cards", "network")]
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        for size in (COMPUTER, PHONE):
            page = await _page(browser, url, level, size)
            got = await page.evaluate(FLOORS)
            assert got == want, (size, got)  # within a floor by name
            assert await page.evaluate(SWITCH) == views
            assert await page.locator(".house .plan").count() == 0
            await page.context.close()
        await browser.close()


async def test_a_card_shows_its_lamps_and_who_is_there(house: tuple[str, HouseMind]) -> None:
    """The lamps that are on with how bright, at most three and then +1; a bright edge for
    someone there, as the floor plan had."""
    url, hm = house
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        for size in (COMPUTER, PHONE):
            page = await _page(browser, url, 4, size)
            living = await page.evaluate(CARD, _name(hm, "living"))
            assert len(living["lamps"]) == 3 and "35%" in living["lamps"], living
            assert living["more"] == "+1", living
            assert living["moreTitle"] == hm.languages.text("nl", "ui.room.more_lamps", n=1)
            assert not living["occupied"] and not living["edge"], living
            kitchen = await page.evaluate(CARD, _name(hm, "kitchen"))
            assert kitchen["occupied"] and kitchen["edge"], kitchen
            assert kitchen["lamps"] == [] and kitchen["more"] is None, kitchen
            await page.context.close()
        await browser.close()


async def test_one_floor_needs_no_heading(tmp_path: Path) -> None:
    runner, hm, url = await _serve(tmp_path, one_floor=True)
    try:
        async with playwright.async_playwright() as p:
            browser = await p.chromium.launch()
            page = await _page(browser, url, 4, PHONE)
            got = await page.evaluate(FLOORS)
            assert len(got) == 1 and got[0]["heading"] is None, got
            assert len(got[0]["rooms"]) == len(hm.model.areas), got
            await browser.close()
    finally:
        await runner.cleanup()
        await hm.stop()


@pytest.mark.parametrize("level", [2, 4])
async def test_the_cards_meet_wcag(house: tuple[str, HouseMind], level: int) -> None:
    """Headings, lamps and the edge, on a phone and a computer, light and dark (E11.21)."""
    url, _ = house
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        for size in (COMPUTER, PHONE):
            for scheme in ("light", "dark"):
                page = await _page(browser, url, level, size, scheme)
                bad = [v for v in await _axe(page) if v["impact"] in ("serious", "critical")]
                assert not bad, (size, scheme, bad)
                await page.context.close()
        await browser.close()
