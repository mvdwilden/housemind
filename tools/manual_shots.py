"""The pictures in the manual, made again from a demo house in a real browser.

The manual (``knowledge/manual/<lang>.html``) carries its pictures inside it, one per language,
600 px wide: a phone 400 px wide at one and a half times the pixels, in the dark colour scheme,
or the light one where it shows the house. When a screen changes, its picture should follow. This
opens a demo house ("extended", or another for a picture that says so), set up and running, for
its administrator – on Involved, or Expert where the picture shows Expert –, takes each named
picture in each language, makes it WebP (``cwebp``) and puts it
in the ``<img data-foto="…">`` of that manual, with its new height. The alt text is the manual's
own and stays.

Usage (a built frontend, Playwright's Chromium and cwebp)::

    uv run python tools/manual_shots.py                 # every picture it knows
    uv run python tools/manual_shots.py logboek ruimte  # only these
    uv run python tools/manual_shots.py --lang nl logboek  # one language
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, NamedTuple
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from aiohttp import web  # noqa: E402
from playwright.async_api import Browser, Page, async_playwright  # noqa: E402

from housemind import __version__  # noqa: E402
from housemind.brain import start_over  # noqa: E402
from housemind.brain.proposals import Answer  # noqa: E402
from housemind.core.clock import SimulatedClock  # noqa: E402
from housemind.demo.energy_sim import EnergySim  # noqa: E402
from housemind.demo.houses import load_demo_house  # noqa: E402
from housemind.runtime import HouseMind, Paths  # noqa: E402
from housemind.safety.gate import ActionRequest, Decision, Layer, Outcome  # noqa: E402
from housemind.server.web import create_app  # noqa: E402

DIST = ROOT / "frontend" / "dist"
MANUAL = ROOT / "knowledge" / "manual"
LANGUAGES = (
    tuple(sys.argv[2].split(","))
    if len(sys.argv) > 2 and sys.argv[1] == "--lang"
    else ("nl", "en", "de", "fr")
)
WIDTH = 400  # CSS pixels; the picture is one and a half times that, 600 px
SCALE = 1.5
ADMIN = "demo-user-1"  # the demo house's administrator
AT = datetime(2026, 11, 25, 13, 45, tzinfo=ZoneInfo("Europe/Amsterdam"))
EVENING = datetime(2026, 11, 25, 15, 55, tzinfo=ZoneInfo("Europe/Amsterdam"))  # the sun sets
SETTLE = """() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"""


async def _tab(page: Page, tab: str) -> None:
    await page.locator(f'[data-tour="tab-{tab}"]:visible').first.click()
    await page.wait_for_timeout(700)


async def _clip(page: Page, selector: str, height: int, above: int = 12) -> bytes:
    """``height`` CSS pixels from just above the first ``selector``, the whole width."""
    target = page.locator(selector).first
    await target.wait_for(timeout=10000)
    await target.scroll_into_view_if_needed()
    await page.evaluate(SETTLE)
    box = await target.bounding_box()
    assert box is not None, selector
    top = max(0.0, box["y"] - above)
    return await page.screenshot(clip={"x": 0, "y": top, "width": WIDTH, "height": height})


async def _live(entity_id: str, state: str, attributes: dict[str, Any] | None = None) -> None:
    """Something happens in the demo house of this round."""
    hm, ha = _HOUSE["hm"], _HOUSE["ha"]
    await ha.simulate(entity_id, state, attributes)
    await hm.tick()
    await hm.settled()


async def logboek(page: Page) -> bytes:
    await _tab(page, "logbook")
    return await _clip(page, "main section, main article", 549)


async def brein_klaar(page: Page) -> bytes:
    await _tab(page, "brain")
    return await _clip(page, '[role="tablist"]', 544)


async def checkup_top(page: Page) -> bytes:
    await _tab(page, "tidy")
    return await _clip(page, "main h2:visible", 549)


async def checkup_stuk(page: Page) -> bytes:
    """The Check-up at its tab Wat stuk is (E14.15): the row of tabs, then the cards."""
    await _tab(page, "tidy")
    await page.locator('[data-section="tidy"] [role="tab"][data-tab="broken"]').click()
    await page.wait_for_timeout(500)
    return await _clip(page, '[data-section="tidy"] [role="tablist"]', 725)


async def ruimte(page: Page) -> bytes:
    await _tab(page, "home")
    name = re.compile(rf"^\s*{re.escape(_SAY['room'])}\b")
    await page.locator("button").filter(has_text=name).first.click()
    await page.wait_for_timeout(700)
    return await _clip(page, '[role="dialog"]', 535, above=0)


async def _window(page: Page) -> bytes:
    """Her window, with a little of the page around it."""
    window = page.locator(".window")
    await window.locator(".picture svg").first.wait_for(timeout=15000)
    await page.wait_for_timeout(900)
    box = await window.bounding_box()
    assert box is not None
    top = max(0.0, box["y"] - 10)
    clip = {"x": 0, "y": top, "width": WIDTH, "height": round(box["height"] + 20)}
    return await page.screenshot(clip=clip)


async def vesta_venster(page: Page) -> bytes:
    """After a tap on her, without an AI: her words and her choices (E10.18)."""
    await page.locator("button.orb:visible").first.click()
    await page.locator(".window .mode").first.wait_for(timeout=15000)
    return await _window(page)


async def vesta_vraag(page: Page) -> bytes:
    """She asks something herself: the kitchen as it is now, and her answers (E10.56)."""
    hm = _HOUSE["hm"]
    await _live("light.kitchen", "on", {"brightness": 204})
    asked = ActionRequest(
        Layer.REFLEX,
        "light.kitchen",
        "light.turn_off",
        {},
        skill="light_off_leave",
        area_id="kitchen",
        created_at=hm.clock.now(),
    )
    decision = Decision(asked, Outcome.PROPOSED, None, None, (), hm.clock.now())
    proposal = await hm.proposals.add(decision)
    assert proposal is not None
    await hm.db.set_setting("vesta_window", True)
    await hm._ask(proposal, decision)
    picture = await _window(page)
    await hm.answer(proposal, Answer.NOT_NOW, None)
    await hm.db.set_setting("vesta_window", False)
    return picture


async def voorkeuren(page: Page) -> bytes:
    await page.locator('[data-tour="prefs"]:visible').first.click()
    await page.wait_for_timeout(500)
    await page.locator('[role="dialog"] button', has_text=_SAY["about_me"]).first.click()
    await page.wait_for_timeout(500)
    return await _clip(page, '[role="dialog"]', 653, above=0)


async def huis_betrokken(page: Page) -> bytes:
    """Huis from the top at sunset, someone in the kitchen with the light on; without the bar at
    the bottom."""
    await _live("binary_sensor.kitchen_motion", "on")
    await _live("light.kitchen", "on", {"brightness": 200})
    await _tab(page, "home")
    return await page.screenshot(clip={"x": 0, "y": 0, "width": WIDTH, "height": 1114})


async def huis_expert(page: Page) -> bytes:
    """Huis from the top on a sunny day, with the bar and the tabs at the bottom."""
    await _live("weather.home", "sunny", {"temperature": 14})
    await _tab(page, "home")
    await page.set_viewport_size({"width": WIDTH, "height": 1152})
    await page.wait_for_timeout(500)
    return await page.screenshot()


async def ruimtes(page: Page) -> bytes:
    """The cards of Huis per floor (E11.29): someone at work by the desk lamp, a night light on
    in the children's room."""
    await _live("binary_sensor.office_presence", "on")
    await _live("light.office", "on", {"brightness": 150})
    await _live("light.bedroom_child", "on", {"brightness": 40})
    await _tab(page, "home")
    return await _clip(page, ".house .floors", 725)


async def energie_meten(page: Page) -> bytes:
    """Energie in the first days: the sentence, the days measured and Nu en vandaag, with the
    demo house's sun, battery, car and use of a minute – down to the sum under the flow."""
    hm, ha = _HOUSE["hm"], _HOUSE["ha"]
    sim = EnergySim(ha, ZoneInfo("Europe/Amsterdam"))  # the zone of AT
    await sim.step(hm.clock.now() - timedelta(minutes=1))  # the prices
    await sim.step(hm.clock.now())  # the sun and the use
    await hm.tick()
    await hm.settled()
    await page.reload()
    await page.wait_for_selector(".orb", timeout=15000)
    await _tab(page, "energy")
    card, flow = page.locator("main section.card").first, page.locator("main .flow").first
    await flow.wait_for(timeout=10000)
    if await page.locator("main .flow + .sum").count():  # the sum, under the flow (E8.21)
        flow = page.locator("main .flow + .sum").first
    await card.scroll_into_view_if_needed()
    await page.evaluate(SETTLE)
    top, end = await card.bounding_box(), await flow.bounding_box()
    assert top is not None and end is not None
    y = max(0.0, top["y"] - 12)
    height = end["y"] + end["height"] + 12 - y
    return await page.screenshot(clip={"x": 0, "y": y, "width": WIDTH, "height": height})


_SAY: dict[str, str] = {}  # the words on the screen in the language of this round
_HOUSE: dict[str, Any] = {}  # the house of this round, for a picture that moves it


class Shot(NamedTuple):
    """A picture: how it is taken, and on which level – Involved, as most people use it, or
    Expert –, in which colours, in which demo house and when."""

    take: Callable[[Page], Awaitable[bytes]]
    level: int = 3
    scheme: Literal["dark", "light"] = "dark"
    house: str = "extended"
    at: datetime = AT


SHOTS: dict[str, Shot] = {
    "logboek": Shot(logboek),
    "brein-klaar": Shot(brein_klaar),
    "checkup-top": Shot(checkup_top, 4),
    "checkup-stuk": Shot(checkup_stuk, 4),
    "ruimte": Shot(ruimte),
    "voorkeuren": Shot(voorkeuren),
    "vesta-venster": Shot(vesta_venster),
    "vesta-let-op": Shot(vesta_vraag),
    "huis-expert": Shot(huis_expert, 4, "light"),
    "huis-betrokken": Shot(huis_betrokken, 3, "light", "family_home", EVENING),
    "ruimtes": Shot(ruimtes, 3, "light"),  # after huis-expert: it turns lamps on
    "energie-meten": Shot(energie_meten),  # last: it moves the demo house's energy
}


def _webp(png: bytes) -> tuple[bytes, int, int]:
    with tempfile.TemporaryDirectory() as tmp:
        source, target = Path(tmp) / "shot.png", Path(tmp) / "shot.webp"
        source.write_bytes(png)
        cwebp = shutil.which("cwebp")
        if cwebp is None:
            raise SystemExit("cwebp is needed (brew install webp, apt install webp)")
        subprocess.run(  # noqa: S603 – our own files, a fixed tool
            [cwebp, "-quiet", "-q", "70", "-m", "6", str(source), "-o", str(target)], check=True
        )
        data = target.read_bytes()
    width = int.from_bytes(png[16:20], "big")
    height = int.from_bytes(png[20:24], "big")
    return data, width, height


def _put(lang: str, name: str, webp: bytes, width: int, height: int) -> None:
    path = MANUAL / f"{lang}.html"
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(
        r'<img width="\d+" height="\d+" data-foto="'
        + re.escape(name)
        + r'" src="data:image/\w+;base64,[^"]+"'
    )
    new = (
        f'<img width="{width}" height="{height}" data-foto="{name}" '
        f'src="data:image/webp;base64,{base64.b64encode(webp).decode()}"'
    )
    text, count = pattern.subn(lambda _m: new, text)
    if count != 1:
        raise SystemExit(f"{lang}: data-foto={name} found {count} times")
    path.write_text(text, encoding="utf-8")


async def _house(
    data: Path, lang: str, house: str, at: datetime
) -> tuple[HouseMind, web.AppRunner, str]:
    """The demo house in this language: its rooms and devices have names in it."""
    clock = SimulatedClock(at.astimezone(UTC))
    demo = load_demo_house(house, clock, lang)
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], data), set(demo.pet_areas))
    await hm.start(autorun=False)
    await hm.db.set_setting("setup", "done")  # set up and running, as a house that lives with it
    await hm.settled()
    await start_over.maybe_activate(hm)  # "Ik kijk nu mee", as after setting up
    await hm.db.execute("DELETE FROM decisions")  # what it did before it was on
    hm.status.decisions.clear()
    for _ in range(3):
        await clock.advance(30)
        await hm.tick()
    await clock.advance(16 * 60)  # Check-up's first look, a quarter of an hour after the start
    hm._last_review = None
    await hm.tick()
    await hm.settled()
    # One message waits, the one after setting up; Check-up's own (an old backup) are its page's.
    for row in await hm.db.fetchall("SELECT topic FROM notifications WHERE resolved_at IS NULL"):
        if row["topic"] != "activated":
            await hm._resolve(str(row["topic"]))
    await hm.db.set_setting("vesta_window", False)  # her questions wait; the screens stay clear
    _HOUSE.update(hm=hm, ha=demo.ha)
    runner = web.AppRunner(create_app(hm, DIST, ingress_only=False, demo=True))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    return hm, runner, f"http://127.0.0.1:{runner.addresses[0][1]}/"


async def _shoot(
    browser: Browser, hm: HouseMind, url: str, lang: str, shot: Shot
) -> tuple[bytes, int, int]:
    _SAY["room"] = hm.model.areas["kitchen"].name
    _SAY["about_me"] = hm.languages.text(lang, "ui.prefs.group.about_me")
    prefs: dict[str, Any] = {
        "onboarded": True,
        "tour": [1, 2, 3, 4],
        "seen_version": __version__,
        "language": lang,
    }
    await hm.db.execute(
        "INSERT OR REPLACE INTO people(user_id, display_name, level, "
        "preferences, created) VALUES(?,?,?,?,?)",
        (ADMIN, "Admin", shot.level, json.dumps(prefs), "2026-10-01"),
    )
    await hm._refresh_people()
    context = await browser.new_context(
        viewport={"width": WIDTH, "height": 1400},
        device_scale_factor=SCALE,
        color_scheme=shot.scheme,
        locale=lang,
        extra_http_headers={"X-Remote-User-Id": ADMIN},
    )
    page = await context.new_page()
    await page.goto(url)
    await page.wait_for_selector(".orb", timeout=15000)
    await page.wait_for_timeout(800)
    picture = _webp(await shot.take(page))
    await context.close()
    return picture


async def main(names: list[str]) -> None:
    if not (DIST / "index.html").exists():
        raise SystemExit("Build the frontend first: cd frontend && npm run build")
    wanted = names or list(SHOTS)
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        for lang in LANGUAGES:
            for house, at in dict.fromkeys((SHOTS[n].house, SHOTS[n].at) for n in wanted):
                here = [n for n in wanted if (SHOTS[n].house, SHOTS[n].at) == (house, at)]
                with tempfile.TemporaryDirectory() as data:
                    hm, runner, url = await _house(Path(data), lang, house, at)
                    try:
                        for name in here:
                            webp, width, height = await _shoot(browser, hm, url, lang, SHOTS[name])
                            _put(lang, name, webp, width, height)
                            print(f"{lang} {name}: {width}×{height}, {len(webp) // 1024} KB")
                    finally:
                        await runner.cleanup()
                        await hm.stop()
        await browser.close()


if __name__ == "__main__":
    args = sys.argv[3:] if len(sys.argv) > 2 and sys.argv[1] == "--lang" else sys.argv[1:]
    asyncio.run(main(args))
