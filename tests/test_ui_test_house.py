"""Test het huis (E17.4, E17.5, design 70, 85) in a real browser, from the user's side: with a menu
on the left it is an item at its foot, with Help and the settings (E11.2, the administrator's wish,
29-12-2026; from 14-11 it was a round button at the top right); on a wide screen in a browser it
opens the panel on the right, in the place of Speel het huis; on a phone it stays the tab 'Testen'.
Speel het na says what HouseMind would do and how that goes for real, switching nothing, and Doe
het echt does it in the house.

Runs with the screens: ``pytest -m ui tests/test_ui_test_house.py`` (a built frontend and
Playwright's Chromium). Fails without the panel: there was no 'Test het huis' in the menu."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.test_ui import AXE, DIST
from tests.test_ui_live_devices import _page, _served

playwright = pytest.importorskip("playwright.async_api")

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not AXE.exists() or not DIST.exists(), reason="frontend not built"),
]


# The Home Assistant app on a computer says so in its user agent.
HA_APP = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 15_0) AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Home Assistant/2026.10"
)


def _button(page: Any) -> Any:
    """The item 'Test het huis' at the foot of the menu, between the tour and the settings."""
    return page.locator("nav.side .foot").get_by_role("button", name="Test het huis")


async def test_an_item_at_the_foot_of_the_menu_and_on_a_phone_the_tab(
    tmp_path: Path,
) -> None:
    """With a menu on the left Test het huis is an item at its foot, after Help and the tour and
    before House settings (E11.2). On a wide screen in a browser it opens the column on the right,
    is lit while it is open, and closes it again – as does Sluiten in the panel. On a phone
    nothing changed: the tab 'Testen' at the bottom opens it as a page. Where the column cannot
    stand – a narrower window, the Home Assistant app – the item opens it as a page."""
    async with _served(tmp_path, running=False) as (url, demo):
        t = demo.hm.languages.text
        async with playwright.async_playwright() as p:
            browser = await p.chromium.launch()
            page = await _page(browser, url)
            assert t("nl", "tabs.test") == "Test het huis"
            assert (
                await page.locator("nav.side")
                .get_by_role("button", name=t("nl", "tabs.tidy"))
                .count()
                == 1
            )
            button = _button(page)
            assert (await button.inner_text()).strip() == "Test het huis"  # an icon and its word
            assert await button.get_attribute("aria-pressed") == "false"
            names = await page.locator("nav.side .foot button").evaluate_all(
                "bs => bs.map(b => b.getAttribute('aria-label'))"
            )
            keys = (
                "ui.help",
                "ui.tour.start",
                "tabs.test",
                "ui.house_settings",
                "ui.my_preferences",
            )
            assert names == [t("nl", key) for key in keys]
            assert not await page.locator("header .corner button.round").count()
            panel = page.locator("aside.play-column")
            await panel.get_by_role("heading", name="Speel het huis").wait_for(timeout=5000)
            await button.click()
            await panel.get_by_role("heading", name="Test het huis").wait_for(timeout=5000)
            assert await button.get_attribute("aria-pressed") == "true"
            lit = await button.evaluate("b => getComputedStyle(b).color")
            # The same button closes it: the column is Speel het huis's again.
            await button.click()
            await panel.get_by_role("heading", name="Speel het huis").wait_for(timeout=5000)
            assert await button.get_attribute("aria-pressed") == "false"
            assert await button.evaluate("b => getComputedStyle(b).color") != lit
            # Sluiten in the panel closes it too, and the button goes out.
            await button.click()
            await panel.get_by_role("button", name="Sluiten").click()
            await panel.get_by_role("heading", name="Speel het huis").wait_for(timeout=5000)
            assert await button.get_attribute("aria-pressed") == "false"
            await page.context.close()

            async def at(width: int, height: int, agent: str | None = None) -> Any:
                context = await browser.new_context(
                    viewport={"width": width, "height": height},
                    locale="nl-NL",
                    color_scheme="dark",
                    extra_http_headers={"X-Remote-User-Id": "user-4"},
                    **({"user_agent": agent} if agent else {}),
                )
                shown = await context.new_page()
                await shown.goto(url)
                await shown.wait_for_selector(".orb", timeout=10000)
                return shown

            # On a phone: the tab 'Testen' at the bottom, as before; no button at the top.
            phone = await at(390, 844)
            assert await _button(phone).count() == 0
            tab = phone.locator("nav.tabs").get_by_role("button", name=t("nl", "tabs_short.test"))
            await tab.click()
            await (
                phone.locator("main")
                .get_by_role("heading", name="Test het huis")
                .wait_for(timeout=5000)
            )
            assert await tab.get_attribute("aria-current") == "page"
            await phone.context.close()

            # A narrower window, and the Home Assistant app on a computer: the item opens a page.
            narrow = await at(1000, 800)
            item = _button(narrow)
            await item.click()
            await (
                narrow.locator("main")
                .get_by_role("heading", name="Test het huis")
                .wait_for(timeout=5000)
            )
            assert await item.get_attribute("aria-current") == "page"
            # The window grows wide while the page is open: the column takes it over.
            await narrow.set_viewport_size({"width": 1440, "height": 900})
            column = narrow.locator("aside.play-column")
            await column.get_by_role("heading", name="Test het huis").wait_for(timeout=5000)
            assert await item.get_attribute("aria-pressed") == "true"
            assert (
                await narrow.locator("main").get_by_role("heading", name="Test het huis").count()
                == 0
            )
            await narrow.context.close()
            app = await at(1440, 900, HA_APP)
            assert await _button(app).count() == 1
            assert await _button(app).get_attribute("aria-pressed") is None
            await app.context.close()
            await browser.close()


async def test_the_button_opens_the_panel_and_pretend_switches_nothing(tmp_path: Path) -> None:
    """'Test het huis' in the menu opens the panel right of the house; 'Iemand komt binnen'
    and 'Donker' in a room with a lamp give a line with what HouseMind would do and how that
    goes for real, and the lamp stays as it was until Doe het echt."""
    async with _served(tmp_path, running=False) as (url, demo):
        hm = demo.hm
        room = next(
            a
            for a in sorted(hm.model.areas.values(), key=lambda a: a.name.lower())
            if "someone" in [s["key"] for s in hm.test_view("nl", a.id, [])["situations"]]
            and any(
                (x := hm.model.area_of(e)) is not None and x.id == a.id
                for e in hm.model.entities
                if e.startswith("light.")
            )
        )
        before = {e: s.state for e, s in demo.house.ha.states.items()}
        async with playwright.async_playwright() as p:
            browser = await p.chromium.launch()
            page = await _page(browser, url)
            await _button(page).click()
            panel = page.locator("aside.play-column")
            await panel.get_by_role("heading", name="Test het huis").wait_for(timeout=5000)
            await panel.locator("select").select_option(room.id)
            await panel.get_by_role("button", name="Iemand komt binnen").click()
            await panel.get_by_role("button", name="Donker", exact=True).click()
            line = panel.locator(".result li").filter(has_text="aandoen").first
            await line.wait_for(timeout=5000)
            assert "Staat op " in await line.locator(".real").inner_text()
            await panel.get_by_role("button", name="Doe het echt").wait_for(timeout=5000)
            assert {e: s.state for e, s in demo.house.ha.states.items()} == before
            # Closing gives the column back to Speel het huis.
            await panel.get_by_role("button", name="Sluiten").click()
            await panel.get_by_role("heading", name="Speel het huis").wait_for(timeout=5000)
            await browser.close()


async def test_do_it_for_real_switches_and_put_back_returns_it(tmp_path: Path) -> None:
    """The administrator's wish: 'als ik simuleer dat iemand binnenkomt, dan moet ook
    daadwerkelijk de lamp aan.' Iemand komt binnen and Donker, then Doe het echt: the lamp goes
    on in the house, the panel says 'Test loopt' with when it goes back and 'Gedaan' per line,
    and Zet terug puts it back at once (E17.5)."""
    async with _served(tmp_path, running=False) as (url, demo):
        hm = demo.hm
        found = None
        for area in sorted(hm.model.areas.values(), key=lambda a: a.name.lower()):
            view = hm.test_view("nl", area.id, ["someone", "dark"])
            line = next((x for x in view["lines"] if x["will"] and "aandoen" in x["text"]), None)
            if line is not None and "someone" in [s["key"] for s in view["situations"]]:
                lamp = next(
                    e
                    for e, entity in hm.model.entities.items()
                    if e.startswith("light.") and entity.name and entity.name in line["text"]
                )
                found = (area.id, lamp)
                break
        assert found is not None
        area_id, lamp = found
        assert demo.house.ha.states[lamp].state == "off"
        async with playwright.async_playwright() as p:
            browser = await p.chromium.launch()
            page = await _page(browser, url)
            await _button(page).click()
            panel = page.locator("aside.play-column")
            await panel.locator("select").select_option(area_id)
            await panel.get_by_role("button", name="Iemand komt binnen").click()
            await panel.get_by_role("button", name="Donker", exact=True).click()
            await panel.get_by_role("button", name="Doe het echt").click()
            running = panel.locator(".played.running")
            await running.get_by_text("Test loopt").wait_for(timeout=5000)
            assert "Gedaan." in await running.inner_text()
            assert demo.house.ha.states[lamp].state == "on"
            await running.get_by_role("button", name="Zet terug").click()
            await panel.get_by_text("Test voorbij", exact=True).wait_for(timeout=5000)
            assert demo.house.ha.states[lamp].state == "off"
            assert "weer zoals het was" in await panel.locator(".played").inner_text()
            await browser.close()


async def test_a_quarter_shows_at_the_top_and_stop_ends_it(tmp_path: Path) -> None:
    """Loop zelf rond, the testkwartier, for the lighting: the top of the screen says 'Test
    loopt tot …' with Stop; Stop ends it, and the bar is gone (E17.8, E17.9)."""
    async with _served(tmp_path, running=False) as (url, demo):
        hm = demo.hm
        area_id = next(
            a.id
            for a in sorted(hm.model.areas.values(), key=lambda a: a.name.lower())
            if "lighting" in [p["key"] for p in hm.test_view("nl", a.id, [])["quarter"]["parts"]]
        )
        async with playwright.async_playwright() as p:
            browser = await p.chromium.launch()
            page = await _page(browser, url)
            await _button(page).click()
            panel = page.locator("aside.play-column")
            await panel.locator("select").select_option(area_id)
            await panel.get_by_role("heading", name="Loop zelf rond").wait_for(timeout=5000)
            row = panel.locator(".parts li").filter(has_text="Verlichting")
            await row.get_by_role("button", name="Start").click()
            bar = page.locator("header .testing")
            await bar.get_by_text("Test loopt tot").wait_for(timeout=5000)
            assert hm.test_running("nl")
            await bar.get_by_role("button", name="Stop").click()
            await bar.wait_for(state="detached", timeout=5000)
            assert hm.test_running("nl") == []
            await browser.close()


async def test_a_drawn_phone_shows_what_would_come(tmp_path: Path) -> None:
    """E17.15: under Speel het na stands a phone with the message of the chosen situation, its
    buttons and who gets it; without one it says so. In a demo house nothing is sent, and the
    phone's own buttons cannot be tapped. Wide and on a phone it fits."""
    async with _served(tmp_path, running=False) as (url, _), playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, url)
        await _button(page).click()
        panel = page.locator("aside.play-column")
        phone = panel.locator("[data-test-phone]")
        await phone.wait_for(timeout=5000)
        assert "Er komt geen bericht." in await phone.inner_text()
        await panel.get_by_role("button", name="Iedereen weg").click()
        rooms = panel.get_by_label("Ruimte")
        smoke = panel.get_by_role("button", name="Rook")
        for room in await rooms.locator("option").evaluate_all("os => os.map(o => o.value)"):
            await rooms.select_option(room)
            await page.wait_for_timeout(150)
            if await smoke.count():
                break
        await smoke.click()
        await phone.get_by_text("Nood", exact=True).wait_for(timeout=5000)
        said = await phone.inner_text()
        assert "Rook" in said and "Dit krijgt iedereen." in said
        assert await phone.get_by_role("button").count() == 0
        assert await panel.get_by_role("button", name="Stuur naar mijn telefoon").count() == 0
        assert "In een demohuis stuur ik niets" in await panel.inner_text()
        box, column = await phone.bounding_box(), await panel.bounding_box()
        assert box and column and box["x"] >= column["x"]
        assert box["x"] + box["width"] <= column["x"] + column["width"]
        await browser.close()


async def test_help_and_the_settings_are_pages_beside_the_menu(tmp_path: Path) -> None:
    """E11.2, the administrator's wish of 29-12-2026: no window over the screen any more. The
    menu stays beside the page and shows where you are; a tap on Huis goes back, with the page as
    it was. On a tablet held upright the menu is a narrow strip with the same items, on a phone
    they are small buttons at the top and the page fills the screen."""
    async with _served(tmp_path, running=False) as (url, demo), playwright.async_playwright() as p:
        t = demo.hm.languages.text
        browser = await p.chromium.launch()
        for width, height, menu in (
            (1440, 900, "nav.side .foot"),
            (820, 1180, "nav.side .foot"),
            (390, 844, "header .corner"),
        ):
            context = await browser.new_context(
                viewport={"width": width, "height": height},
                locale="nl-NL",
                extra_http_headers={"X-Remote-User-Id": "user-4"},
            )
            page = await context.new_page()
            await page.goto(url)
            await page.wait_for_selector(".orb", timeout=10000)
            for key in ("ui.house_settings", "ui.my_preferences", "ui.help"):
                name = t("nl", key)
                if menu.startswith("header") and await page.locator("[data-page]").count():
                    await page.locator("[data-page] .x").click()
                item = page.locator(menu).get_by_role("button", name=name, exact=True)
                await item.click()
                shown = page.locator("[data-page]")
                await shown.wait_for(timeout=5000)
                assert await page.locator("[role=dialog], .bg").count() == 0, (width, key)
                box = await shown.bounding_box()
                assert box and box["x"] + box["width"] <= width + 1, (width, key, box)
                if not menu.startswith("header"):
                    side = await page.locator("nav.side").bounding_box()
                    assert side and box["x"] >= side["x"] + side["width"] - 1, (width, key)
                    assert await item.get_attribute("aria-current") == "page"
                    low = await item.bounding_box()
                    assert low and low["y"] > height / 2, (width, key, low)
            home = t("nl", "tabs.home" if width >= 900 else "tabs_short.home")
            await page.locator("nav button:visible", has_text=home).first.click()
            await page.locator("[data-page]").wait_for(state="detached", timeout=5000)
            assert await page.locator("main").is_visible()
            await context.close()
        await browser.close()
