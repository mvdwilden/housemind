"""Vesta's voice from Google Gemini in Huisinstellingen (E10.50, E15.12), in a real browser and
with a stand-in for Google: the key, one Bewaren, one yes, and then a voice to choose and hear.

Runs only on request, like tests/test_ui.py:
``uv run pytest -m ui tests/test_ui_gemini_voice.py`` (needs a built frontend and
``uv run playwright install chromium`` once). Each test fails without the change."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from housemind.ai.voice import VoiceConfig
from housemind.parts import own_voice
from housemind.runtime import HouseMind
from tests.test_gemini_voice import KEY, FakeTalker
from tests.test_ui_one_save import HOUSE, _open, _page, _save, served  # noqa: F401
from tests.test_ui_reconnect import DIST, Served, playwright

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]
SHOTS = os.environ.get("HOUSEMIND_SHOTS")  # a folder for pictures of each step


@pytest.mark.parametrize("width", [1280, 390], ids=["computer", "phone"])
async def test_a_key_one_yes_and_a_voice_to_hear(
    served: tuple[Served, HouseMind],  # noqa: F811
    width: int,
) -> None:
    """Off, nothing but the tick shows. With a key and Bewaren comes one yes that says what
    goes to Google; before it nothing goes. After it the recommended voice is chosen, another
    can be heard and kept, and the key is nowhere on the page."""
    server, hm = served
    google = FakeTalker()
    hm.gemini.make = google

    async def shot(name: str) -> None:
        if SHOTS:
            await page.wait_for_timeout(600)  # after Bewaren the window draws itself again
            await part.screenshot(path=str(Path(SHOTS) / f"gemini-{width}-{name}.png"))

    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, server, width)
        sheet = await _open(page, HOUSE, "Vesta")
        part = sheet.locator('[data-section="gemini"]')
        await playwright.expect(part.locator("input[type=password]")).to_have_count(0)
        await shot("uit")
        await part.get_by_label("Vesta spreekt met een stem van Google Gemini").click()
        await part.get_by_label("Sleutel van Google").fill("mijn wachtwoord")
        await part.get_by_label("Bedrag per maand voor de stem").fill("12")
        await _save(sheet).click()
        alert = page.get_by_role("alert").filter(has_text="Google herkent deze sleutel niet")
        await playwright.expect(alert).to_be_visible()
        await alert.get_by_role("button", name="Oké").click()
        await part.get_by_label("Sleutel van Google").fill(KEY)
        await _save(sheet).click()
        agree = part.get_by_role("button", name="Ik ga akkoord")
        await playwright.expect(agree).to_be_visible()
        await playwright.expect(part).to_contain_text("Mag wat Vesta hardop zegt naar Google")
        # Talking freely comes along, with what goes to Google then (E10.52): one yes for both.
        await playwright.expect(part).to_contain_text("ook jullie stem naar Google?")
        await shot("ja")
        assert google.keys == [] and not hm.gemini.on
        await agree.click()
        choice = part.get_by_label("Stem", exact=True)
        await playwright.expect(choice).to_be_visible()
        await playwright.expect(choice.locator("option").first).to_have_text(
            "Stem 1 (vrouw, midden), aanbevolen"
        )
        await choice.select_option(label="Stem 2 (vrouw, hoog)")
        await part.get_by_role("button", name="Luister").click()
        await page.wait_for_function("() => document.querySelector('audio')?.src.length > 5")
        assert google.said[-1][1] == "nl-nl-assistant-10"
        # Really heard, not only there: the page once refused the sound without a word (B-612).
        await page.wait_for_function("() => document.querySelector('audio')?.currentTime > 0")
        await playwright.expect(part.get_by_role("alert")).to_have_count(0)
        await _save(sheet).click()
        await playwright.expect(sheet.locator(".head")).to_contain_text("Bewaard.")
        assert hm.gemini.config.voice == "nl-nl-assistant-10" and hm.gemini.on
        assert hm.gemini.talks
        assert hm.gemini.config.monthly_budget == 12
        await shot("aan")
        assert KEY not in await page.content()
        # The key goes at Bewaren, and her ordinary voice is back.
        await part.get_by_role("button", name="Sleutel weghalen").click()
        await _save(sheet).click()
        await playwright.expect(part.locator("[data-status]")).to_have_attribute(
            "data-status", "no_key"
        )
        assert not hm.gemini.on and not hm.gemini.keys.has("ai:gemini")
        await browser.close()


async def test_talking_freely_has_a_yes_of_its_own(
    served: tuple[Served, HouseMind],  # noqa: F811
) -> None:
    """A house that reads aloud with this voice already: the tick is off. Ticked and kept, only
    the question about your own voice shows; until the yes nothing but her words goes out."""
    server, hm = served
    hm.gemini.make = FakeTalker()
    await hm.gemini.configure(VoiceConfig(enabled=True), KEY)
    await own_voice.turned_on(hm, None)
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, server, 1280)
        sheet = await _open(page, HOUSE, "Vesta")
        part = sheet.locator('[data-section="gemini"]')
        tick = part.get_by_label("Ook een vloeiend gesprek: je praat vrij met Vesta")
        await playwright.expect(tick).not_to_be_checked()
        await tick.click()
        await _save(sheet).click()
        agree = part.get_by_role("button", name="Ik ga akkoord")
        await playwright.expect(agree).to_be_visible()
        await playwright.expect(part).to_contain_text("ook jullie stem naar Google?")
        await playwright.expect(part).not_to_contain_text("Mag wat Vesta hardop zegt naar Google")
        assert hm.gemini.on and not hm.gemini.talks
        await agree.click()
        await playwright.expect(agree).to_have_count(0)
        assert hm.gemini.talks
        await tick.click()
        await _save(sheet).click()
        await playwright.expect(sheet.locator(".head")).to_contain_text("Bewaard.")
        assert hm.gemini.on and not hm.gemini.talks
        await browser.close()


async def test_first_names_have_a_yes_of_their_own(
    served: tuple[Served, HouseMind],  # noqa: F811
) -> None:
    """The tick is off, also with the voice on. Ticked and kept, only the question about first
    names shows; until the yes no name goes out (E10.51, E15.12)."""
    server, hm = served
    hm.gemini.make = FakeTalker()
    await hm.gemini.configure(VoiceConfig(enabled=True), KEY)
    await own_voice.turned_on(hm, None)
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, server, 1280)
        sheet = await _open(page, HOUSE, "Vesta")
        part = sheet.locator('[data-section="gemini"]')
        tick = part.get_by_label("Ook voornamen uitspreken")
        await playwright.expect(tick).not_to_be_checked()
        await tick.click()
        await _save(sheet).click()
        agree = part.get_by_role("button", name="Ik ga akkoord")
        await playwright.expect(agree).to_be_visible()
        await playwright.expect(part).to_contain_text("Mogen voornamen mee naar Google")
        await playwright.expect(part).not_to_contain_text("ook jullie stem naar Google?")
        assert hm.gemini.on and not hm.gemini.says_names
        await agree.click()
        await playwright.expect(agree).to_have_count(0)
        assert hm.gemini.says_names and not hm.gemini.talks
        await browser.close()
