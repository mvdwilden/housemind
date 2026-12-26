"""Na de update in the Check-up, in a real browser (E14.10, E14.16, design 150).

The administrator sees before the next update what in it touches this house, with a link to the
public text that opens on its own; after the last look one line on how it went; the automations
and scripts that failed since, with ‘Openen in Home Assistant’; and the updates before.

Runs only on request, like tests/test_ui.py: ``uv run pytest -m ui tests/test_ui_after_update.py``
(needs a built frontend and ``uv run playwright install chromium`` once)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import pytest
from aiohttp import web

from housemind import __version__
from housemind.brain.release_notes import Change
from housemind.ha.adapter import HAFailedRun
from housemind.runtime import HouseMind
from housemind.server.web import create_app
from tests.test_after_update_more import FIRMWARE, _start, _until

playwright = pytest.importorskip("playwright.async_api")

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"
SEEN = f'{{"onboarded": true, "tour": [1, 2, 3, 4], "seen_version": "{__version__}"}}'
ADMIN = "demo-user-1"
POST = "https://www.home-assistant.io/blog/2026/11/04/release-202611/"

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]

# Open the Check-up from the menu, then the tab 'Na de update'; what its panel shows.
SHOW = """async ([menu, tab]) => {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  [...document.querySelectorAll("nav button")]
    .find((b) => b.offsetParent && b.textContent.trim() === menu).click();
  await wait(800);
  const part = document.querySelector('[data-section="tidy"]');
  const tabs = [...part.querySelectorAll('[role="tab"]')];
  const mine = tabs.find((b) => b.childNodes[0].textContent.trim() === tab);
  const count = mine.querySelector(".count")?.textContent.trim() ?? "";
  mine.click();
  await wait(600);
  const panel = part.querySelector('[role="tabpanel"]');
  const links = [...panel.querySelectorAll("a.button")];
  return {
    count,
    headings: [...panel.querySelectorAll("h3")].map((h) => h.textContent.trim()),
    titles: [...panel.querySelectorAll(".card .title")].map((p) => p.textContent.trim()),
    lines: [...panel.querySelectorAll(".card .line")].map((p) => p.textContent.trim()),
    ai: [...panel.querySelectorAll(".card .line.ai")].length,
    done: panel.querySelector(".status.done")?.textContent.trim() ?? null,
    bad: Boolean(panel.querySelector(".status.done.bad")),
    subs: [...panel.querySelectorAll(".sub")].map((p) => p.textContent.trim()),
    history: [...panel.querySelectorAll(".rows.history li")].map((li) => li.textContent.trim()),
    links: links.map((a) => ({text: a.textContent.trim(), href: a.getAttribute("href"),
                              target: a.target, rel: a.rel})),
    open: [...panel.querySelectorAll(".card.heavy button")].map((b) => b.textContent.trim()),
    page: document.documentElement.scrollWidth, screen: innerWidth,
  };
}"""


@pytest.fixture
async def house(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[str, HouseMind]]:
    async def read(self: HouseMind, versions: list[str]) -> tuple[list[Change], list[str]]:
        domain = next(d for _, d in self.tidy_entry_names.values() if d)
        return [
            Change("2026.12", "Something of this house", (domain,), "It changed.", POST),
            Change("2026.12", "Something else", ("not_in_this_house",), "Not here.", POST),
        ], []

    monkeypatch.setattr(HouseMind, "_tidy_read_notes", read)
    hm, clock, ha = await _start(tmp_path)
    await ha.add_automation("automation.evening_lights", "Avondlicht", {"id": "1700000000001"})
    await _until(hm, clock, 15)
    # An update of Home Assistant; afterwards an automation fails, a day long.
    await ha.drop()
    await ha.come_back(version="2026.11.0")
    at = clock.now()
    ha.failed = [
        HAFailedRun("automation", "1700000000001", at + timedelta(hours=1), "Unknown action"),
    ]
    await _until(hm, clock, 24 * 60 + 60)
    # Then the firmware of a device, and the next version of Home Assistant is ready.
    await ha.simulate(FIRMWARE, "off", {"installed_version": "1.1"})
    await _until(hm, clock, 60)
    waiting = {"installed_version": "2026.11.0", "latest_version": "2026.12.0"}
    core = "update.home_assistant_core_update"
    await ha.simulate(core, "on", {**waiting, "title": "Home Assistant Core"})
    await _until(hm, clock, 15)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, preferences, created) VALUES(?,?,?,?,?)",
        (ADMIN, ADMIN, 4, SEEN, "2026-10-01"),
    )
    await hm._refresh_people()
    runner = web.AppRunner(create_app(hm, DIST, ingress_only=False, demo=True))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    yield f"http://127.0.0.1:{runner.addresses[0][1]}/", hm
    await runner.cleanup()
    await hm.stop()


async def test_the_administrator_sees_before_and_after_an_update(
    house: tuple[str, HouseMind],
) -> None:
    url, hm = house

    def t(key: str, count: int | None = None) -> str:
        return hm.languages.text("nl", key, count)

    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        for width, height, menu in ((1280, 900, t("tabs.tidy")), (390, 844, t("tabs_short.tidy"))):
            context = await browser.new_context(
                viewport={"width": width, "height": height},
                locale="nl-NL",
                extra_http_headers={"X-Remote-User-Id": ADMIN},
            )
            page = await context.new_page()
            await page.goto(url)
            await page.wait_for_selector(".orb", timeout=10000)
            seen = await page.evaluate(SHOW, [menu, t("ui.tidy.tab.update")])
            # Before the next update: only the change that touches this house, with its link.
            assert seen["headings"] == [t("ui.tidy.coming.title"), t("ui.tidy.update.title")]
            assert "Something of this house" not in seen["titles"][0]
            assert any("2026.12.0" in title for title in seen["titles"]), seen
            assert "It changed." in seen["lines"] and "Not here." not in seen["lines"], seen
            assert seen["ai"] == 0  # without AI the public text, not in the AI's colour
            assert seen["links"] == [
                {
                    "text": t("ui.tidy.coming.read"),
                    "href": POST,
                    "target": "_blank",
                    "rel": "noopener noreferrer",
                }
            ], seen
            # The last update is the firmware, still being looked at; the one before it, with
            # its failing automation, is in the history.
            assert any("Hall sensor firmware" in title for title in seen["titles"]), seen
            assert seen["done"] is None
            assert len(seen["history"]) == 1 and "Home Assistant" in seen["history"][0], seen
            assert t("ui.tidy.update.was.errors", 1) in seen["history"][0], seen  # then
            # The tab counts the change that touches the house.
            assert seen["count"] == "1", seen
            assert seen["page"] <= seen["screen"], seen  # no sideways scrolling, also a phone
            await context.close()
        await browser.close()


async def test_after_the_last_look_one_line_and_the_failing_automation(
    tmp_path: Path,
) -> None:
    """The day after an update: one line on top, the automation with its trace in Home
    Assistant, and no history yet."""
    hm, clock, ha = await _start(tmp_path)
    await ha.add_automation("automation.evening_lights", "Avondlicht", {"id": "1700000000001"})
    await _until(hm, clock, 15)
    await ha.drop()
    await ha.come_back(version="2026.11.0")
    at = clock.now()
    ha.failed = [
        HAFailedRun("automation", "1700000000001", at + timedelta(hours=1), "Unknown action"),
    ]
    await _until(hm, clock, 24 * 60 + 60)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, preferences, created) VALUES(?,?,?,?,?)",
        (ADMIN, ADMIN, 4, SEEN, "2026-10-01"),
    )
    await hm._refresh_people()
    runner = web.AppRunner(create_app(hm, DIST, ingress_only=False, demo=True))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    url = f"http://127.0.0.1:{runner.addresses[0][1]}/"

    def t(key: str, count: int | None = None) -> str:
        return hm.languages.text("nl", key, count)

    try:
        async with playwright.async_playwright() as p:
            browser = await p.chromium.launch()
            context = await browser.new_context(
                viewport={"width": 1280, "height": 900},
                locale="nl-NL",
                extra_http_headers={"X-Remote-User-Id": ADMIN},
            )
            page = await context.new_page()
            await page.goto(url)
            await page.wait_for_selector(".orb", timeout=10000)
            seen = await page.evaluate(SHOW, [t("tabs.tidy"), t("ui.tidy.tab.update")])
            assert seen["headings"] == [t("ui.tidy.update.title")], seen  # nothing waits
            assert seen["done"] == t("ui.tidy.update.done.errors", 1) and seen["bad"], seen
            assert "Avondlicht" in seen["titles"], seen
            assert "Unknown action" in seen["lines"], seen
            assert seen["open"] == [t("ui.tidy.open")], seen
            assert seen["history"] == [], seen
            assert seen["count"] == "1", seen
            await browser.close()
    finally:
        await runner.cleanup()
        await hm.stop()


async def test_the_switch_for_public_knowledge_is_always_there(
    house: tuple[str, HouseMind],
) -> None:
    """Reading the release notes is fetching public knowledge (E15.2): its switch is in House
    settings even before knowledge bundles are published, and names the release notes."""
    url, hm = house

    def t(key: str) -> str:
        return hm.languages.text("nl", key)

    label = t("ui.settings.upkeep.knowledge")
    assert "release-notes" in label
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1280, "height": 900},
            locale="nl-NL",
            extra_http_headers={"X-Remote-User-Id": ADMIN},
        )
        page = await context.new_page()
        await page.goto(url)
        await page.wait_for_selector(".orb", timeout=10000)
        await page.evaluate(
            '(label) => document.querySelector(`button[aria-label="${label}"]`).click()',
            t("ui.house_settings"),
        )
        await page.wait_for_selector(".sheet button.group")
        # Vesta asks about the old backup of the demo house: close her question first.
        vesta = page.locator('.backdrop > .window[role="dialog"]')
        await vesta.wait_for(timeout=10000)
        await vesta.get_by_role("button", name=t("ui.close"), exact=True).click()
        await vesta.wait_for(state="hidden")
        await page.locator(".sheet button.group", has_text=t("ui.settings.group.upkeep")).click()
        switch = page.locator(".sheet label.check", has_text=label)
        await switch.wait_for(timeout=5000)
        assert await switch.locator("input").is_checked()
        await switch.locator("input").uncheck()
        await page.locator(".sheet [data-save] .primary").click()  # one Bewaren (E5.18)
        await page.wait_for_timeout(800)
        assert await hm.db.get_setting("knowledge_updates") is False
        await browser.close()
