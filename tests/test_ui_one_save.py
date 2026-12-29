"""One Bewaren for Huisinstellingen and Mijn voorkeuren (E5.18, audit P2-46), in a real browser:
they kept every tick at once, while Standen and Temperaturen wait for Bewaren.

Runs only on request, like tests/test_ui.py:
``uv run pytest -m ui tests/test_ui_one_save.py`` (needs a built frontend and
``uv run playwright install chromium`` once). Each test fails without the change."""

from __future__ import annotations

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
from tests.test_ui_reconnect import DIST, OFFLINE, PERSON, ROOT, SEEN, Served, playwright

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]
HOUSE, MINE = "Huisinstellingen", "Mijn voorkeuren"


@pytest.fixture
async def served(tmp_path: Path) -> AsyncIterator[tuple[Served, HouseMind]]:
    clock = SimulatedClock(datetime(2026, 11, 3, 15, 0, tzinfo=UTC))
    demo = load_demo_house("energy_home", clock, "nl")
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
    yield Served(app, runner, site), hm
    await runner.cleanup()
    await hm.stop()


async def _page(browser: Any, served: Served, width: int = 1280, height: int = 900) -> Any:
    ctx = await browser.new_context(
        viewport={"width": width, "height": height},
        locale="nl-NL",
        extra_http_headers={"X-Remote-User-Id": PERSON},
    )
    page = await ctx.new_page()
    await page.goto(served.url)
    await page.wait_for_selector(".orb", timeout=10000)
    return page


async def _open(page: Any, window: str, group: str = "") -> Any:
    sheet = page.get_by_role("region", name=window, exact=True)
    if not await sheet.count():
        await page.get_by_role("button", name=window, exact=True).first.click()
    if group:
        await _group(sheet, group)
    return sheet


async def _group(sheet: Any, group: str) -> None:
    if await (back := sheet.locator("button.back")).count():
        await back.click()  # on a phone: back to the groups first
    await sheet.locator("button.group", has_text=group).click()


def _save(sheet: Any) -> Any:
    return sheet.get_by_role("button", name="Bewaren", exact=True)


async def test_nothing_is_kept_until_bewaren_and_then_all_of_it(
    served: tuple[Served, HouseMind],
) -> None:
    """Huisinstellingen: a tick, a name, a room and a number in four groups. HouseMind keeps
    none of it; closed and opened again it is as it was. Set again, with one Bewaren it is all
    kept – and a number that cannot be so high says what it became, and shows that."""
    server, hm = served
    assert hm.energy is not None
    room = sorted(hm.model.areas.values(), key=lambda a: a.name)[0]

    async def change(sheet: Any) -> None:
        history = sheet.get_by_role("checkbox", name="Leer ook van de historie")
        await playwright.expect(history).to_be_checked()
        await history.click()
        await _group(sheet, "Vesta")
        await sheet.get_by_label("Naam", exact=True).fill("Juno")
        await _group(sheet, "Huis")
        await sheet.locator('[data-section="pets"]').get_by_text(room.name, exact=True).click()
        await _group(sheet, "Energie")
        await sheet.get_by_label("Piekgrens").fill("55")

    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, server)
        sheet = await _open(page, HOUSE, "Leren en stappen")
        await change(sheet)
        await _group(sheet, "Leren en stappen")  # another group and back: still as you set it
        history = sheet.get_by_role("checkbox", name="Leer ook van de historie")
        await playwright.expect(history).not_to_be_checked()
        await playwright.expect(sheet.locator("[data-save]")).to_contain_text("Nog niet bewaard")
        await page.wait_for_timeout(500)
        assert await hm.setting("history_learning") is not False
        assert hm.vesta_name("nl") == "Vesta" and room.id not in hm.pet_areas
        assert hm.energy.settings.peak_limit_kw != 50
        await page.keyboard.press("Escape")
        await playwright.expect(sheet).to_have_count(0)

        sheet = await _open(page, HOUSE, "Leren en stappen")
        await change(sheet)
        await _save(sheet).click()
        alert = page.get_by_role("alert")
        await playwright.expect(alert).to_contain_text("Piekgrens (kW): dat werd 50.")
        assert await hm.setting("history_learning") is False
        assert hm.vesta_name("nl") == "Juno" and room.id in hm.pet_areas
        assert hm.energy.settings.peak_limit_kw == 50
        await playwright.expect(sheet.get_by_label("Piekgrens")).to_have_value("50")
        await playwright.expect(sheet.locator("[data-save]")).not_to_contain_text("Nog niet")

        await alert.get_by_role("button", name="Oké").click()
        await _group(sheet, "Leren en stappen")
        await sheet.get_by_role("checkbox", name="Leer ook van de historie").click()
        await _save(sheet).click()
        await playwright.expect(sheet.locator(".head")).to_contain_text("Bewaard.")
        assert await hm.setting("history_learning") is True
        await browser.close()


async def test_my_choices_and_this_device_wait_for_bewaren_too(
    served: tuple[Served, HouseMind],
) -> None:
    """Mijn voorkeuren: the level and the time to talk, and for this device a colour scheme. You
    see the scheme at once; closed without Bewaren it is back as it was, and so is the rest."""
    server, hm = served

    async def mine() -> tuple[int, str]:
        row = await hm.db.fetchone(
            "SELECT level, preferences FROM people WHERE user_id = ?", (PERSON,)
        )
        assert row is not None
        return int(row["level"]), str(row["preferences"])

    ink = "() => getComputedStyle(document.documentElement).getPropertyValue('--ink').trim()"
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, server)
        before = await page.evaluate(ink)

        async def change() -> Any:
            sheet = await _open(page, MINE, "Over mij")
            await sheet.get_by_role("button", name="Betrokken").click()
            await sheet.get_by_role("button", name="Langer", exact=True).click()
            await _group(sheet, "Dit apparaat")
            for scheme in ("Nacht", "Licht"):  # one of them is not the one of now
                await sheet.locator("button.scheme", has_text=scheme).first.click()
                await page.wait_for_timeout(200)
                if await page.evaluate(ink) != before:
                    break
            assert await page.evaluate(ink) != before  # to be seen at once
            return sheet

        sheet = await change()
        await page.keyboard.press("Escape")
        await playwright.expect(sheet).to_have_count(0)
        await page.wait_for_timeout(200)
        assert await page.evaluate(ink) == before
        level, prefs = await mine()
        assert level == 4 and "longer" not in prefs

        sheet = await change()
        chosen = await page.evaluate(ink)
        await _save(sheet).click()
        await playwright.expect(sheet.locator(".head")).to_contain_text("Bewaard.")
        level, prefs = await mine()
        assert level == 3 and '"timing": "longer"' in prefs
        await page.reload()
        await page.wait_for_selector(".orb")
        await page.wait_for_timeout(300)
        assert await page.evaluate(ink) == chosen

        # Only something of this device: kept without the server, with the same short word.
        sheet = await _open(page, MINE, "Dit apparaat")
        await sheet.get_by_label("Tekstgrootte").select_option("large")
        await _save(sheet).click()
        await playwright.expect(sheet.locator(".head")).to_contain_text("Bewaard.")
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(200)
        assert "large" in await page.evaluate("() => localStorage.getItem('housemind.device')")
        await browser.close()


async def test_another_language_for_the_house_asks_first(served: tuple[Served, HouseMind]) -> None:
    """E10.13: Bewaren asks a yes for another language of the house. Nee keeps nothing and the
    choice stays to change; Ja keeps it with the rest."""
    server, hm = served
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, server)
        sheet = await _open(page, HOUSE, "Vesta")
        await sheet.get_by_label("Taal van het huis").select_option("en")
        await _save(sheet).click()
        bar = sheet.locator("[data-save]")
        await playwright.expect(bar).to_contain_text("De taal van het huis op English zetten?")
        await bar.get_by_role("button", name="Nee").click()
        assert await hm.db.get_setting("house_language") is None
        await _save(sheet).click()
        await bar.get_by_role("button", name="Ja").click()
        await playwright.expect(bar).not_to_contain_text("English")
        await page.wait_for_timeout(300)
        assert await hm.db.get_setting("house_language") == "en"
        await browser.close()


async def test_another_ai_service_does_not_keep_the_old_address(
    served: tuple[Served, HouseMind],
) -> None:
    """The address of an AI in the house stayed in use after choosing Anthropic, which has no
    field for one. Now it goes; the AI's settings are kept with the same one Bewaren."""
    server, hm = served
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, server)
        sheet = await _open(page, HOUSE, "Vesta")
        ai = sheet.locator('[data-section="ai"]')
        assert await sheet.get_by_role("button", name="Bewaren", exact=True).count() == 1
        await ai.get_by_role("checkbox").first.check()
        await ai.locator("select").first.select_option("ollama")
        await ai.get_by_placeholder("http://…/v1").fill("http://192.168.1.5:11434/v1")
        await _save(sheet).click()
        await playwright.expect(sheet.locator(".head")).to_contain_text("Bewaard.")
        assert hm.ai.config.base_url == "http://192.168.1.5:11434/v1"
        await ai.locator("select").first.select_option("anthropic")
        await _save(sheet).click()
        for _ in range(50):
            if hm.ai.config.provider == "anthropic":
                break
            await page.wait_for_timeout(50)
        assert hm.ai.config.provider == "anthropic" and not hm.ai.config.base_url
        await browser.close()


@pytest.mark.parametrize(("width", "height"), [(390, 844), (320, 568)])
async def test_bewaren_is_in_sight_on_a_phone(
    served: tuple[Served, HouseMind], width: int, height: int
) -> None:
    """On a phone, also a small one with large text: Bewaren is in sight at the top and at the
    end of a long list, nothing lies over it, and nothing goes past the edge."""
    server, _hm = served
    seen = """(b) => { const r = b.getBoundingClientRect();
      const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
      return r.top >= 0 && r.bottom <= innerHeight && r.right <= innerWidth && b.contains(top); }"""
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, server, width, height)
        await page.evaluate(
            "() => localStorage.setItem('housemind.device', '{\"textSize\": \"large\"}')"
        )
        await page.reload()
        await page.wait_for_selector(".orb")
        for window, group in ((HOUSE, "Leren en stappen"), (MINE, "Over mij")):
            sheet = await _open(page, window, group)
            body = sheet.locator(".body")
            for where in ("0", "e.scrollHeight"):
                await body.evaluate(f"(e) => {{ e.scrollTop = {where}; }}")
                await page.wait_for_timeout(100)
                assert await _save(sheet).evaluate(seen), (window, where)
            assert await body.evaluate("(e) => e.scrollWidth <= e.clientWidth"), window
            await page.keyboard.press("Escape")
        await browser.close()


async def test_without_a_connection_what_you_set_stays(served: tuple[Served, HouseMind]) -> None:
    """Bewaren while HouseMind is away: it says so, the window keeps what you set, and once it
    is back one tap on Bewaren keeps it."""
    server, hm = served
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, server)
        sheet = await _open(page, HOUSE, "Leren en stappen")
        history = sheet.get_by_role("checkbox", name="Leer ook van de historie")
        await history.click()
        await server.down()
        await page.wait_for_selector(OFFLINE, timeout=5000)
        await _save(sheet).click()
        said = hm.languages.text("nl", "ui.not_sent")
        await playwright.expect(page.get_by_role("alert")).to_contain_text(said)
        await playwright.expect(history).not_to_be_checked()
        await playwright.expect(sheet.locator("[data-save]")).to_contain_text("Nog niet bewaard")
        await server.up()
        await page.wait_for_selector(OFFLINE, state="detached", timeout=15000)
        await playwright.expect(history).not_to_be_checked()
        await _save(sheet).click()
        await playwright.expect(sheet.locator("[data-save]")).not_to_contain_text("Nog niet")
        assert await hm.setting("history_learning") is False
        await browser.close()
