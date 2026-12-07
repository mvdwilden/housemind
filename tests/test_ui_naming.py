"""Namen en indeling in Check-up (E14.3, B-519), in a real browser: the message brings an
administrator there, the tiles choose, 'Pas aan' takes another name, 'Doe maar' changes Home
Assistant, 'Zet terug' puts it back.

Runs only on request, like tests/test_ui.py: ``uv run pytest -m ui tests/test_ui_naming.py``
(needs a built frontend and ``uv run playwright install chromium`` once)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from housemind import __version__
from housemind.brain import start_over
from housemind.core.model import Device, Entity
from housemind.ha.fake import FakeHomeAssistant
from housemind.runtime import HouseMind
from housemind.server.web import create_app
from tests.test_naming import ADMIN, _device, _start

playwright = pytest.importorskip("playwright.async_api")

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"
SEEN = f'{{"onboarded": true, "tour": [1, 2, 3, 4], "seen_version": "{__version__}"}}'

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]

# What stands on the screen of Namen en indeling.
SHOWN = """() => {
  const part = document.querySelector(".naming");
  const text = (e) => e.textContent.replace(/\\s+/g, " ").trim();
  const bar = part.querySelector(".bar");
  return {
    rows: [...part.querySelectorAll(".rows:not(.done) li")].map((li) => ({
      text: text(li.querySelector(".body")),
      ticked: li.querySelector("input[type=checkbox]").checked,
      can: !li.querySelector("input[type=checkbox]").disabled,
    })),
    tiles: [...part.querySelectorAll(".tile")].map(text),
    chosen: bar ? text(bar.querySelector("b")) : null,
    go: bar ? !bar.querySelector(".primary").disabled : null,
    done: [...part.querySelectorAll(".rows.done li")].map(text),
    page: document.documentElement.scrollWidth, screen: innerWidth,
  };
}"""

# Tap a menu item, on a computer or a phone.
MENU = """(name) => [...document.querySelectorAll("nav button")]
  .find((b) => b.offsetParent && b.textContent.includes(name)).click()"""


@pytest.fixture
async def house(tmp_path: Path) -> AsyncIterator[tuple[str, HouseMind, FakeHomeAssistant]]:
    hm, clock, ha = await _start(tmp_path)
    _device(ha, Device("d-q", "Schemerlamp", None, "zha"), Entity("light.q", "r-q", "Schemerlamp"))
    await hm._refresh_model()
    await hm.db.execute("UPDATE people SET preferences = ?", (SEEN,))
    await hm._refresh_people()
    await start_over.introduced(hm)
    await clock.advance(16 * 60)  # its first look at Home Assistant
    hm._last_review = None
    await hm.tick()
    await hm.settled()
    runner = web.AppRunner(create_app(hm, DIST, ingress_only=False, demo=True))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    yield f"http://127.0.0.1:{runner.addresses[0][1]}/", hm, ha
    await runner.cleanup()
    await hm.stop()


def _row(shown: dict[str, Any], part: str) -> dict[str, Any]:
    (row,) = [r for r in shown["rows"] if part in r["text"]]
    return dict(row)


@pytest.mark.parametrize("width", [1280, 390])
async def test_from_the_message_to_do_it_and_back(
    house: tuple[str, HouseMind, FakeHomeAssistant], width: int
) -> None:
    url, hm, ha = house

    def t(key: str, **params: Any) -> str:
        return hm.languages.text("nl", key, **params)

    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(
            viewport={"width": width, "height": 844},
            locale="nl-NL",
            extra_http_headers={"X-Remote-User-Id": ADMIN},
        )
        page = await context.new_page()
        broken: list[str] = []
        page.on("pageerror", lambda e: broken.append(str(e)))
        await page.goto(url)
        await page.wait_for_selector(".orb", timeout=10000)

        # The one line after installing waits in the Logbook: 'Bekijken' lands at Namen en
        # indeling, not above it.
        await page.evaluate(MENU, t("tabs.logbook"))
        line = page.locator("main li").filter(has_text=t("notify.tidy.naming", count=3))
        await line.get_by_role("button", name=t("notify.answer.view")).click()
        heading = page.locator('[data-section="naming"]')
        await heading.wait_for()
        await page.wait_for_timeout(900)
        box = await heading.bounding_box()
        assert box is not None and 0 <= box["y"] < 844, box

        # Now → proposal. What HouseMind is sure of is ticked; what a person must choose is not.
        shown = await page.evaluate(SHOWN)
        assert shown["page"] <= shown["screen"], shown  # no sideways scrolling
        code = _row(shown, "SW_0x00158d0001")
        assert "Woonkamer lamp" in code["text"] and code["ticked"]
        loose = _row(shown, "Lamp Keuken")
        assert loose["ticked"] and t("ui.naming.joins", room="Keuken") in loose["text"], loose
        nowhere = _row(shown, "Schemerlamp")
        assert not nowhere["ticked"] and not nowhere["can"]
        assert shown["chosen"] == "2 gekozen" and shown["go"]
        assert ha.order_writes == []  # nothing yet

        # A tile shows only its kind; again, and all is back.
        tile = page.locator(".naming .tile").filter(has_text=t("ui.naming.kind.room"))
        await tile.click()
        assert len((await page.evaluate(SHOWN))["rows"]) == 2
        await tile.click()
        assert len((await page.evaluate(SHOWN))["rows"]) == 3

        # 'Pas aan': another name. A room chosen for what has none. And one unticked.
        row = page.locator(".naming .rows li").filter(has_text="SW_0x00158d0001")
        await row.get_by_role("button", name=t("ui.naming.edit")).click()
        await row.locator("input[type=text]").fill("Woonkamer bureaulamp")
        row = page.locator(".naming .rows li").filter(has_text="Schemerlamp")
        await row.locator("select").select_option(label="Woonkamer")
        row = page.locator(".naming .rows li").filter(has_text="Lamp Keuken")
        await row.locator("input[type=checkbox]").uncheck()
        shown = await page.evaluate(SHOWN)
        assert shown["chosen"] == "2 gekozen", shown

        # The bar stays in sight, above the menu and the question to Vesta.
        go = page.locator(".naming .bar .primary")
        await page.evaluate("() => document.querySelector('.naming .rows').scrollIntoView()")
        hit = """(b) => { const r = b.getBoundingClientRect();
          const at = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
          return r.bottom <= innerHeight && b.contains(at); }"""
        assert await go.evaluate(hit)

        # 'Doe maar': Home Assistant has it; what was not ticked stays as it was.
        await go.click()
        await page.wait_for_selector(".naming details")
        told = page.locator(".notices").filter(has_text=t("ui.naming.told.done", count=2))
        await told.get_by_role("button").click()  # on a phone it lies over the list
        assert ha.model.devices["d-desk"].name == "Woonkamer bureaulamp"
        assert ha.model.devices["d-q"].area_id == "living"
        assert ha.model.devices["d-loose"].area_id is None
        await page.locator(".naming details > summary").click()
        shown = await page.evaluate(SHOWN)
        assert len(shown["rows"]) == 1 and len(shown["done"]) == 2, shown

        # 'Zet terug' for one: as it was, and on the list again.
        done = page.locator(".naming .rows.done li").filter(has_text="Woonkamer bureaulamp")
        await done.get_by_role("button").click()
        await page.wait_for_function(
            "() => document.querySelectorAll('.naming .rows.done li').length === 1"
        )
        assert ha.model.devices["d-desk"].name == "SW_0x00158d0001"
        assert ha.model.devices["d-q"].area_id == "living"
        assert _row(await page.evaluate(SHOWN), "SW_0x00158d0001")

        # 'Laat zo': gone from the list.
        row = page.locator(".naming .rows li").filter(has_text="Lamp Keuken")
        await row.get_by_role("button", name=t("ui.naming.leave_label", name="Lamp Keuken")).click()
        await page.wait_for_function(
            "() => document.querySelectorAll('.naming .rows:not(.done) li').length === 1"
        )
        assert broken == []
        await browser.close()
