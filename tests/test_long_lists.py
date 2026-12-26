"""Nothing falls away in silence (audit P3-27): a 'Doe maar' for more than 500 things does them
all (E14.3), and before an update HouseMind reads the notes of every monthly version it passes,
not only the last six – and names what is too far back to read (E14.16). Each test fails without
it; what it checks is its docstring."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from housemind.brain import release_notes as rn
from housemind.brain.release_notes import Change
from housemind.core.model import Device, Entity
from housemind.runtime import HouseMind
from housemind.server.logbook import logbook
from housemind.server.naming_view import naming_view
from housemind.server.tidy_view import tidy_view
from housemind.server.views import load_viewer
from housemind.server.web import create_app
from tests.test_after_update_more import _start as update_start
from tests.test_after_update_more import _until
from tests.test_naming import ADMIN, _device, _next, _start

MANY = 620
CORE = "update.home_assistant_core_update"


async def _big(tmp_path: Path) -> tuple[HouseMind, Any, list[dict[str, Any]]]:
    """A house with 620 lamps that have no room, and an administrator who chose one for each."""
    hm, _, ha = await _start(tmp_path)
    for i in range(MANY):
        _device(
            ha,
            Device(f"d-many{i}", f"Spot {i}", None, "zha"),
            Entity(f"light.many{i}", f"r-many{i}", f"Spot {i}"),
        )
    await hm._refresh_model()
    found = [i for i in (await naming_view(hm))["items"] if i["key"].startswith("naming_room:d-m")]
    assert len(found) == MANY
    return hm, ha, [{"key": i["key"], "value": "kitchen"} for i in found]


async def test_doe_maar_does_the_whole_list(tmp_path: Path) -> None:
    """620 ticked: 620 changed, not 500 with the rest forgotten. The same thing twice in the
    list is one change, and all of it goes back."""
    hm, ha, wanted = await _big(tmp_path)
    assert await hm.naming_do([*wanted, wanted[0]], ADMIN) == {"done": MANY, "failed": 0}
    assert all(ha.model.devices[f"d-many{i}"].area_id == "kitchen" for i in range(MANY))
    assert (await hm.naming_back(ADMIN))["back"] == MANY
    assert ha.model.devices["d-many619"].area_id is None
    await hm.stop()


async def test_a_long_list_from_the_page_comes_in_parts(tmp_path: Path) -> None:
    """One message holds only so much, so the page sends 300 at a time. HouseMind starts at the
    last part, answers once with the whole number, and the Logboek has one line."""
    hm, _, wanted = await _big(tmp_path)
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ws = await client.ws_connect("/api/ws", headers={"X-Remote-User-Id": ADMIN})
        await ws.send_json({"type": "hello", "browserLanguage": "nl"})
        for start in (0, 300, 600):
            part = {"items": wanted[start : start + 300], "more": start < 600}
            await ws.send_json({"type": "naming", "do": "apply", **part})
        said: list[str] = []
        while True:
            message = await ws.receive_json(timeout=60)
            if message["type"] == "saved":
                said.append(message["text"])
            if message["type"] == "data" and message.get("what") == "naming":
                break
        assert said == [f"Gedaan. {MANY} dingen aangepast in Home Assistant."]
        assert len(message["data"]["done"]) == MANY
        # The next 'Doe maar' starts with an empty list again.
        await ws.send_json({"type": "naming", "do": "apply", "items": []})
        assert len((await _next(ws))["done"]) == MANY
    viewer = await load_viewer(hm, ADMIN, None, True)
    lines = [i for i in (await logbook(hm, viewer, ADMIN, "nl"))["items"] if i["type"] == "naming"]
    assert len(lines) == 1 and str(MANY) in lines[0]["text"]
    await hm.stop()


# -- before an update ----------------------------------------------------------------------------


def test_every_monthly_version_counts() -> None:
    """Eight months behind is eight versions; and a strange version is no version at all."""
    passed = rn.months_between("2026.4.2", "2026.12.1")
    assert passed[0] == "2026.5.0" and passed[-1] == "2026.12.0" and len(passed) == 8
    assert rn.months_between("2026.12.0", "2026.4.0") == []
    assert rn.months_between("unknown", "2026.12.0") == rn.months_between("2026.12.0", "") == []


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """The public release notes, without the internet: every version has a change that touches
    this house."""
    found: list[list[str]] = []

    async def read(self: HouseMind, versions: list[str]) -> tuple[list[Change], list[str]]:
        found.append(versions)
        domain = next(d for _, d in self.tidy_entry_names.values() if d)
        return [Change(v[:-2], f"In {v[:-2]}", (domain,), "It changed.", "x") for v in versions], []

    monkeypatch.setattr(HouseMind, "_tidy_read_notes", read)
    return found


async def _waits(hm: HouseMind, clock: Any, ha: Any, installed: str, latest: str) -> Any:
    await hm.db.set_setting("knowledge_updates", True)  # it may fetch public knowledge
    versions = {"installed_version": installed, "latest_version": latest}
    await ha.simulate(CORE, "on", {**versions, "title": "Home Assistant Core"})
    await _until(hm, clock, 15)
    return tidy_view(hm)["coming"]


async def test_a_house_eight_months_behind_reads_them_all(
    tmp_path: Path, asked: list[list[str]]
) -> None:
    """All eight versions, the oldest first, and nothing is 'too far back'. The administrator
    updates halfway: at once only what still comes, not what is installed already."""
    hm, clock, ha = await update_start(tmp_path)
    coming = await _waits(hm, clock, ha, "2026.4.2", "2026.12.1")
    assert len(asked[0]) == 8 and coming["older"] == []
    assert [c["version"] for c in coming["changes"]][:2] == ["2026.5", "2026.6"]
    coming = await _waits(hm, clock, ha, "2026.10.1", "2026.12.1")
    assert coming["from"] == "2026.10.1"
    assert [c["version"] for c in coming["changes"]] == ["2026.11", "2026.12"]
    await _until(hm, clock, 8 * 60)
    assert len(asked) == 2  # read once for each, not every quarter
    await hm.stop()


async def test_what_is_too_far_back_is_named(tmp_path: Path, asked: list[list[str]]) -> None:
    """Three years behind: the newest 24 versions are read, and the card names the older ones,
    in four languages. Not a word when it is only one."""
    hm, clock, ha = await update_start(tmp_path)
    coming = await _waits(hm, clock, ha, "2023.12.0", "2026.12.1")
    assert len(asked[0]) == rn.MAX_VERSIONS and asked[0][-1] == "2026.12.0"
    assert coming["older"] == ["2024.1", "2024.12"]
    coming = await _waits(hm, clock, ha, "2024.11.0", "2026.12.1")
    assert coming["older"] == ["2024.12"]
    said = {lang: hm.languages.text(lang, "ui.tidy.coming.older", list="2024.1") for lang in
            ("nl", "en", "de", "fr")}  # fmt: skip
    assert len(set(said.values())) == 4 and all("2024.1" in text for text in said.values())
    await hm.stop()


async def test_what_an_earlier_housemind_read_is_read_again(
    tmp_path: Path, asked: list[list[str]]
) -> None:
    """HouseMind 0.4.58 kept only the last six versions: after the update of HouseMind the rest
    is read too, once."""
    hm, clock, ha = await update_start(tmp_path)
    hm.tidy_coming = {
        "from": "2026.4.2",
        "to": "2026.12.1",
        "versions": ["2026.7", "2026.8", "2026.9", "2026.10", "2026.11", "2026.12"],
        "unread": [],
        "all": 0,
        "changes": [],
        "at": datetime(2026, 12, 1).isoformat(),
    }
    assert (tidy_view(hm)["coming"] or {})["older"] == []  # and it shows until then
    coming = await _waits(hm, clock, ha, "2026.4.2", "2026.12.1")
    assert len(coming["versions"]) == 8 and len(asked) == 1
    await hm.stop()


async def test_the_ai_words_a_long_list_in_parts(
    tmp_path: Path, asked: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Twenty changes: two questions, so the answer is not cut off halfway. Does the AI not
    answer, then it is not asked again and again: the public text shows."""
    from housemind.ai.service import AIService, Found

    hm, clock, ha = await update_start(tmp_path)
    questions: list[int] = []
    works = True

    async def words(_: Any, changes: list[dict[str, str]], language: str = "en") -> Found:
        questions.append(len(changes))
        return Found({c["key"]: {"text": f"In het Nederlands: {c['title']}"} for c in changes}
                     if works else {})  # fmt: skip

    monkeypatch.setattr(AIService, "release_words", words)
    coming = await _waits(hm, clock, ha, "2025.4.0", "2026.12.1")
    assert questions == [15, 5] and all(c["ai"] for c in coming["changes"])
    works = False
    coming = await _waits(hm, clock, ha, "2025.4.1", "2026.12.1")
    assert questions == [15, 5, 15] and not any(c["ai"] for c in coming["changes"])
    assert coming["changes"][0]["text"] == "It changed."
    await hm.stop()
