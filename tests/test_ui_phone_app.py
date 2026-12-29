"""The key for notices of the phone app in Huisinstellingen (E11.65, design 180.5), in a real
browser and with an Apple of our own: only in a house with the app, one Bewaren, and a notice to
try.

Runs only on request, like tests/test_ui.py:
``uv run pytest -m ui tests/test_ui_phone_app.py`` (needs a built frontend and
``uv run playwright install chromium`` once)."""

from __future__ import annotations

import base64
import os
from pathlib import Path

import pytest

from housemind.runtime import HouseMind
from tests.fake_apple import KEY_ID, TEAM_ID, fake_apple, key_file
from tests.test_ui_one_save import HOUSE, _open, _page, _save, served  # noqa: F401
from tests.test_ui_reconnect import DIST, PERSON, Served, playwright

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not DIST.exists(), reason="frontend not built"),
]
SHOTS = os.environ.get("HOUSEMIND_SHOTS")  # a folder for pictures of each step


async def test_a_house_without_the_app_shows_nothing_of_it(
    served: tuple[Served, HouseMind],  # noqa: F811
) -> None:
    server, _ = served
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await _page(browser, server, 1280)
        sheet = await _open(page, HOUSE, "Vesta")
        await playwright.expect(sheet.get_by_text("Telefoonapp")).to_have_count(0)
        await browser.close()


@pytest.mark.parametrize("width", [1280, 390], ids=["computer", "phone"])
async def test_a_file_a_number_and_a_notice_to_try(
    served: tuple[Served, HouseMind],  # noqa: F811
    tmp_path: Path,
    width: int,
) -> None:
    server, hm = served
    pem, keeps = key_file()
    key = base64.b64encode(bytes(32)).decode()

    async def shot(name: str) -> None:
        if SHOTS:
            await page.wait_for_timeout(600)
            await part.screenshot(path=str(Path(SHOTS) / f"phone-app-{width}-{name}.png"))

    async with fake_apple(keeps) as (apple, line), playwright.async_playwright() as p:
        hm.push.apple = line
        browser = await p.chromium.launch()
        page = await _page(browser, server, width)
        await hm.chat.came_by(PERSON, "one")
        hm.push.tells(PERSON, "one", {"token": "ab" * 32, "key": key})
        sheet = await _open(page, HOUSE, "Telefoonapp")
        part = sheet.locator('[data-section="phone_app"]')
        status = part.locator("[data-status]")
        await playwright.expect(status).to_have_attribute("data-status", "no_key")
        await playwright.expect(part.get_by_text("Stuur een proefmelding")).to_have_count(0)
        await shot("uit")
        # Another file than Apple's: said in plain words, and nothing is kept.
        wrong = tmp_path / "notes.p8"
        wrong.write_text("hello")
        await part.locator("input[type=file]").set_input_files(wrong)
        await part.get_by_label("Nummer van de sleutel").fill(KEY_ID)
        await part.get_by_label("Nummer van je team").fill(TEAM_ID)
        await _save(sheet).click()
        alert = page.get_by_role("alert").filter(has_text="geen sleutel van Apple")
        await playwright.expect(alert).to_be_visible()
        await alert.get_by_role("button", name="Oké").click()
        assert hm.push.key is None
        # The right one: its name has the number of the key.
        good = tmp_path / f"AuthKey_{KEY_ID}.p8"
        good.write_text(pem)
        await part.get_by_label("Nummer van de sleutel").fill("")
        await part.locator("input[type=file]").set_input_files(good)
        await playwright.expect(part.get_by_label("Nummer van de sleutel")).to_have_value(KEY_ID)
        await _save(sheet).click()
        await playwright.expect(status).to_have_attribute("data-status", "on")
        await part.get_by_role("button", name="Stuur een proefmelding").click()
        await playwright.expect(page.get_by_text("Kijk op je telefoon").first).to_be_visible()
        assert "proefmelding" in apple.sent[0].opened(key)["text"]
        await shot("aan")
        assert "PRIVATE KEY" not in await page.content()
        # A phone that is lost goes, after a yes.
        await playwright.expect(part).to_contain_text("laatst open op 3 november")
        await part.get_by_role("button", name="Weghalen", exact=True).click()
        await part.get_by_role("button", name="Ja", exact=True).click()
        await playwright.expect(status).to_have_attribute("data-status", "no_phone")
        assert hm.push.phones() == 0
        await part.get_by_role("button", name="Sleutel weghalen").click()
        await _save(sheet).click()
        await playwright.expect(part).to_have_count(0)  # nobody has the app any more
        assert hm.push.key is None
        await browser.close()
