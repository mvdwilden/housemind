# ruff: noqa: E501 – the checks in the page are small JavaScript functions
"""The house on the screen (E11.54), the drawing of every room (E11.55) and the example of the
wall tablet (E11.56), in a real browser, from the user's side.

Runs with the screens: ``pytest -m ui tests/test_ui_living_house.py`` (a built frontend and
Playwright's Chromium)."""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import http.server
import json
import threading
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from housemind.server.web import create_app
from tests.test_play import Demo, _demo
from tests.test_ui import AXE, DIST, SEEN, _axe

playwright = pytest.importorskip("playwright.async_api")

ROOT = Path(__file__).resolve().parents[1]
pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not AXE.exists() or not DIST.exists(), reason="frontend not built"),
]

LIGHT = '(name) => document.querySelector(`[data-scene] [data-window="${name}"]`)?.dataset.light'
PARTS = "() => [...new Set([...document.querySelectorAll('[data-scene] [data-part]')].map((e) => e.dataset.part))]"
WIDE = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"


@contextlib.asynccontextmanager
async def _served(tmp_path: Path, key: str = "extended") -> AsyncIterator[tuple[str, Demo]]:
    async with _demo(key, tmp_path) as demo:
        for level in (1, 2, 3, 4):
            await demo.hm.db.execute(
                "INSERT INTO people(user_id, display_name, level, preferences, created) VALUES(?,?,?,?,?)",
                (f"user-{level}", f"Bewoner {level}", level, SEEN, "2026-10-01"),
            )
        await demo.hm._refresh_people()
        runner = web.AppRunner(
            create_app(demo.hm, DIST, ingress_only=False, demo=True, play=demo.play)
        )
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        try:
            yield f"http://127.0.0.1:{runner.addresses[0][1]}/", demo
        finally:
            await runner.cleanup()


async def _page(
    browser: Any, url: str, level: int, size: tuple[int, int], scheme: str = "light", **store: str
) -> Any:
    context = await browser.new_context(
        viewport={"width": size[0], "height": size[1]},
        locale="nl-NL",
        color_scheme=scheme,
        bypass_csp=True,  # only to add axe; the page itself is unchanged
        extra_http_headers={"X-Remote-User-Id": f"user-{level}"},
    )
    page = await context.new_page()
    for key, value in store.items():
        await page.add_init_script(f"localStorage.setItem({json.dumps(key)}, {json.dumps(value)})")
    await page.goto(url)
    await page.wait_for_selector(".orb", timeout=10000)
    return page


async def _problems(page: Any) -> list[str]:
    return [
        f"{v['id']} ({v['nodes']}): {v['target']} {v['why']}"
        for v in await _axe(page)
        if v["impact"] in ("serious", "critical")
    ]


async def test_the_wall_tablet_shows_the_house_and_a_lamp_that_goes_on(tmp_path: Path) -> None:
    async with _served(tmp_path) as (url, demo), playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        for size in ((1280, 800), (800, 1280), (1024, 600)):
            page = await _page(browser, url, 2, size, **{"housemind.tablet": "living"})
            await page.wait_for_selector(".tablet [data-scene] [data-window='living']")
            # It fills the screen: nothing to scroll, the sky from edge to edge.
            assert await page.evaluate(WIDE) <= 0
            box = await page.locator(".tablet [data-scene]").bounding_box()
            assert (round(box["width"]), round(box["height"])) == size
            await page.mouse.click(size[0] / 2, size[1] / 2)  # a touch wakes it
            ask = await page.locator(".tablet .ask").bounding_box()
            assert ask["y"] + ask["height"] <= size[1]
            await demo.house.ha.simulate("light.kitchen", "on")
            await page.wait_for_function(f"() => ({LIGHT})('kitchen') !== '0'", timeout=4000)
            await demo.house.ha.simulate("light.kitchen", "off")
            await page.wait_for_function(f"() => ({LIGHT})('kitchen') === '0'", timeout=4000)
            await page.context.close()
        await browser.close()


async def test_the_house_is_at_the_top_of_home_and_behind_vesta(tmp_path: Path) -> None:
    """On Geïnformeerd and higher at the top of Huis, on Ontzorgd behind Vesta; with what this
    house has, and on a phone without anything past the edge."""
    async with _served(tmp_path) as (url, _), playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        for level, where in ((1, ".backdrop"), (2, ".picture"), (4, ".picture")):
            for size in ((390, 844), (1440, 900)):
                page = await _page(browser, url, level, size)
                await page.wait_for_selector(f"{where} [data-window='living']", state="attached")
                assert {"solar", "battery", "charger"} <= set(await page.evaluate(PARTS))
                assert await page.evaluate(WIDE) <= 0
                await page.context.close()
        await browser.close()


async def test_huis_looks_like_its_design(tmp_path: Path) -> None:
    """On a computer: the picture from edge to edge, Vesta and the words in the sky left of the
    house – never over it – with the weather under them; the cards lie on the edge of the picture;
    "Wat ik bedacht" has at most two lines, each with a mark and why."""
    async with _served(tmp_path) as (url, _), playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        for size in (
            *((1750, 950), (1570, 860), (1024, 768), (820, 1180), (768, 1024)),
            (744, 1133),  # beside the narrow menu of a tablet held upright (E11.2)
        ):
            page = await _page(browser, url, 2, size)
            await page.wait_for_selector(".picture [data-window='living']", state="attached")
            picture = await page.locator(".top.hero").bounding_box()
            words = await page.locator(".hero .status h1").bounding_box()
            line = await page.locator(".hero .weather").bounding_box()
            house = await page.locator(".picture [data-window='living']").bounding_box()
            # The first card of all: what is new, a question, or what HouseMind thought.
            cards = page.locator("main > .news, main .stack > *, main .mind")
            tops = [await c.bounding_box() for c in await cards.all()]
            mind = min(tops, key=lambda b: float(b["y"]))
            assert line["y"] > words["y"] + words["height"] - 2
            assert max(words["x"] + words["width"], line["x"] + line["width"]) < house["x"], size
            assert line["y"] + line["height"] <= mind["y"], size
            assert mind["y"] < picture["y"] + picture["height"] < mind["y"] + mind["height"], size
            assert house["y"] + house["height"] <= mind["y"] + 4, size
            items = await page.locator("[data-tour='mind'] li").count()
            assert items <= 2 and await page.locator("[data-tour='mind'] li .mark").count() == items
            assert not await _problems(page)
            await page.context.close()
        await browser.close()


async def test_the_whole_house_is_in_sight_on_every_screen(tmp_path: Path) -> None:
    """A house with everything – a garage, a garden, a terrace, a battery and a car – is never cut
    off by the edge, and no card or button lies over the car: not on a computer either."""
    async with _served(tmp_path) as (url, demo), playwright.async_playwright() as p:
        areas = demo.hm.model.areas
        areas["driveway"] = dataclasses.replace(areas["driveway"], name="Terras")
        browser = await p.chromium.launch()
        cards, phone = "main > .news, main .stack > *, main .mind", ".hero .status"
        footer, buttons = ".tablet footer", ".ask-vesta"
        for level, size, over in (
            *((2, size, cards) for size in ((1920, 1080), (1570, 860), (1024, 768), (820, 1180))),
            *((2, size, phone) for size in ((390, 844), (360, 740))),
            *((2, size, footer) for size in ((1280, 800), (1024, 768), (1024, 600), (800, 1280))),
            *((1, size, buttons) for size in ((1440, 900), (820, 1180))),
        ):
            wall = {"housemind.tablet": "living"} if over == footer else {}
            page = await _page(browser, url, level, size, **wall)
            scene = page.locator("[data-scene]")
            await scene.locator("[data-part='garden']").wait_for(state="attached")
            if wall:
                await page.mouse.click(size[0] / 2, size[1] / 2)  # a touch wakes it
            await page.locator(over).first.wait_for()
            parts = set(await page.evaluate(PARTS))
            assert {"garage", "terrace", "garden", "car", "battery", "solar"} <= parts, size
            place = await scene.bounding_box()
            tops = [await o.bounding_box() for o in await page.locator(over).all()]
            edge = min(float(b["y"]) for b in tops if b)  # what lies over the picture first
            for part in ("car", "battery", "garage", "terrace", "solar"):
                box = await scene.locator(f"[data-part='{part}']").first.bounding_box()
                where = (level, size, part, box, edge)
                assert box["y"] >= place["y"] and box["x"] >= place["x"], where
                assert box["x"] + box["width"] <= place["x"] + place["width"], where
                assert box["y"] + box["height"] <= edge + 4, where
            await page.context.close()
        await browser.close()


async def test_the_garage_and_the_garden_have_light_when_a_lamp_there_is_on(tmp_path: Path) -> None:
    async with _served(tmp_path) as (url, demo), playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, url, 2, (1440, 900))
        await page.wait_for_selector(".picture [data-part='garage']", state="attached")
        for lamp, name in (("light.garage", "garage"), ("light.garden", "garden")):
            await demo.house.ha.simulate(lamp, "on")
            await page.wait_for_function(f"() => ({LIGHT})('{name}') !== '0'", timeout=4000)
            await demo.house.ha.simulate(lamp, "off")
            await page.wait_for_function(f"() => ({LIGHT})('{name}') === '0'", timeout=4000)
        # The door of the garage, as it is.
        assert await page.locator(".picture [data-open='garage']").count() == 0
        await demo.house.ha.simulate("cover.garage_door", "open")
        await page.wait_for_selector(".picture [data-open='garage']", state="attached")
        await browser.close()


async def test_a_house_without_panels_does_not_get_them(tmp_path: Path) -> None:
    async with _served(tmp_path, "simple") as (url, _), playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, url, 2, (390, 844))
        await page.wait_for_selector(".picture [data-window='living']", state="attached")
        none = {"solar", "battery", "charger", "car", "garage", "terrace", "garden"}
        assert not none & set(await page.evaluate(PARTS))
        await browser.close()


async def test_every_room_card_has_a_drawing(tmp_path: Path) -> None:
    async with _served(tmp_path) as (url, _), playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, url, 2, (390, 844))
        await page.wait_for_selector("ul.cards .room svg.drawing")
        rooms = await page.locator("ul.cards .room").count()
        assert rooms > 5
        assert await page.locator("ul.cards .room svg.drawing").count() == rooms
        await browser.close()


async def test_the_example_in_the_demo_house(tmp_path: Path) -> None:
    """A button at the top, on every level and device. You change the time, the weather and what
    the house has, and Vesta does something – and the demo house itself notices nothing."""
    async with _served(tmp_path) as (url, demo), playwright.async_playwright() as p:
        t = functools.partial(demo.hm.languages.text, "nl")
        before = {e: s.state for e, s in demo.hm.world.states.items()}
        browser = await p.chromium.launch()
        for level, size, scheme in (
            (1, (390, 844), "light"),
            (2, (820, 1180), "dark"),
            (4, (1440, 900), "light"),
        ):
            page = await _page(browser, url, level, size, scheme)
            await page.get_by_role("button", name=t("show.open"), exact=True).click()
            sheet = page.get_by_role("dialog", name=t("ui.sheet.show"))
            tablet = sheet.locator(".tablet")
            await tablet.wait_for()
            assert await page.evaluate(WIDE) <= 0
            found = await _problems(page)
            assert not found, (level, found)

            # The time: at noon no lamp is on, in the evening there is.
            time = sheet.get_by_role("slider")
            await time.fill("780")
            await page.wait_for_function(
                f"() => ({LIGHT.replace('[data-scene]', '.tablet [data-scene]')})('living') === '0'"
            )
            assert await tablet.locator(".clock").inner_text() == "13:00"
            await time.fill("1230")
            await page.wait_for_function(
                f"() => ({LIGHT.replace('[data-scene]', '.tablet [data-scene]')})('living') === '2'"
            )

            # The weather, and what the house has.
            async def press(key: str, sheet: Any = sheet) -> None:
                await sheet.get_by_role("button", name=t(key), exact=True).click()

            await press("show.sky.snowy")
            await tablet.locator("[data-part='snowman']").wait_for(state="attached")
            for part in ("solar", "garage", "terrace", "garden"):
                assert await tablet.locator(f"[data-part='{part}']").count() > 0, part
                await press(f"show.part.{part}")
                assert await tablet.locator(f"[data-part='{part}']").count() == 0, part

            # Vesta asks, and does it after a yes.
            await time.fill("900")
            await press("show.sky.sunny")
            await press("show.question")
            await tablet.get_by_text(t("show.close_curtains")).wait_for()
            await tablet.get_by_role("button", name=t("notify.answer.do"), exact=True).click()
            await tablet.get_by_text(t("show.closed")).wait_for(timeout=5000)
            assert await tablet.locator("[data-closed='living']").count() > 0

            # Closed: back where you were.
            await sheet.get_by_role("button", name=t("ui.close"), exact=True).first.click()
            await sheet.wait_for(state="detached")
            assert await page.evaluate(
                "() => document.activeElement.classList.contains('demo-try')"
            )
            await page.context.close()
        await browser.close()
        assert {e: s.state for e, s in demo.hm.world.states.items()} == before


async def test_a_real_house_has_no_example(tmp_path: Path) -> None:
    async with _demo("simple", tmp_path) as demo:
        await demo.hm.db.execute(
            "INSERT INTO people(user_id, display_name, level, preferences, created) VALUES(?,?,?,?,?)",
            ("user-2", "Bewoner", 2, SEEN, "2026-10-01"),
        )
        await demo.hm._refresh_people()
        runner = web.AppRunner(create_app(demo.hm, DIST, ingress_only=False, demo=True))
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        async with playwright.async_playwright() as p:
            browser = await p.chromium.launch()
            page = await _page(
                browser, f"http://127.0.0.1:{runner.addresses[0][1]}/", 2, (390, 844)
            )
            await page.wait_for_selector(".picture")
            assert await page.locator(".demo-try").count() == 0
            await browser.close()
        await runner.cleanup()


@contextlib.contextmanager
def _site() -> Iterator[str]:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT / "docs"))
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/"
    finally:
        server.shutdown()


async def test_the_example_on_the_web_page() -> None:
    """The same example on GitHub: four languages, no text missing, nothing from elsewhere."""
    texts = json.loads((ROOT / "frontend/src/try/texts.json").read_text(encoding="utf-8"))
    with _site() as url:
        async with playwright.async_playwright() as p:
            browser = await p.chromium.launch()
            for code, language in texts.items():
                context = await browser.new_context(
                    viewport={"width": 390, "height": 844}
                    if code == "fr"
                    else {"width": 1440, "height": 900},
                    color_scheme="dark" if code == "de" else "light",
                )
                page = await context.new_page()
                asked: list[str] = []
                wrong: list[str] = []
                page.on("request", lambda r, asked=asked: asked.append(r.url))
                page.on("pageerror", lambda e, wrong=wrong: wrong.append(str(e)))
                await page.goto(f"{url}try/?lang={code}")
                say = language["texts"]
                await page.get_by_role("heading", name=say["ui.sheet.show"]).wait_for()
                assert await page.evaluate("() => document.documentElement.lang") == code
                assert await page.evaluate(WIDE) <= 0
                found = await _problems(page)
                assert not found, (code, found)
                for key in ("show.sky.fog", "show.ask"):
                    await page.get_by_role("button", name=say[key], exact=True).click()
                await page.get_by_text(say["show.asked"]).wait_for()
                await page.get_by_role("button", name=say["show.question"], exact=True).click()
                await page.get_by_text(say["show.close_curtains"]).wait_for()
                words = await page.inner_text("body")
                # No key instead of a text, no name left open.
                missing = [
                    w
                    for w in words.split()
                    if "{" in w or w.startswith(("ui.", "show.", "orb.", "notify."))
                ]
                assert not missing, (code, missing)
                assert all(u.startswith(url) for u in asked), asked
                assert not wrong, wrong
                await context.close()
            await browser.close()
