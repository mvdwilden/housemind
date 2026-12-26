"""One Bewaren for a whole window (E5.18, audit P2-46): Huisinstellingen, Vesta's stem and Mijn
voorkeuren kept every tick at once, while Standen and Temperaturen wait for Bewaren. The screen
now sends what changed in one go. Each test fails without the change; what it checks is its
docstring."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from housemind.ha.adapter import HAUser
from housemind.server.web import DONE, TOGETHER
from tests.test_every_tap_answered import _house
from tests.test_honest_answers import RESIDENT, _level, _screen


async def _save(ws: Any, changes: list[Any], then: list[str] | None = None) -> dict[str, Any]:
    """Bewaren: what came back, in the order it came."""
    await ws.send_json({"type": "save", "changes": changes, "then": then or [], "n": 1})
    got: dict[str, Any] = {"said": [], "order": []}
    while True:
        found = await ws.receive_json(timeout=5)
        if found["type"] in ("saved", "say", "data", "done"):
            got["order"].append(found.get("what") or found["type"])
        if found["type"] in ("saved", "say"):
            got["said"].append((found["text"], found.get("brief") is True, "problem" in found))
        if found["type"] == "data":
            got[found["what"]] = found["data"]
        if found["type"] == "done":
            return {**got, "ok": found["ok"], "left": found["left"]}


def _setting(key: str, value: Any, what: str = "") -> dict[str, Any]:
    return {"type": "house_setting", "key": key, "value": value, "what": what}


@pytest.mark.parametrize("house", ["simple", "energy_home"])
async def test_everything_in_the_window_is_kept_with_one_answer(tmp_path: Path, house: str) -> None:
    """Huisinstellingen with several changes: all of them kept, one short 'Bewaard.', and the
    list the window shows comes before the answer."""
    hm = await _house(tmp_path, house)
    lamp = next(e for e in sorted(hm.model.entities) if e.startswith("light."))
    async with _screen(hm, tmp_path) as ws:
        got = await _save(
            ws,
            [
                _setting("calendar", True),
                _setting("new_person_level", 2),
                _setting("excluded", {lamp: True}),
                _setting("parts", {"lighting": "propose"}),
                _setting("vesta_name", "Juno"),
                {"type": "integration", "do": "forward", "value": "ai"},
            ],
            ["settings", "integration"],
        )
    assert got["left"] == [], got["said"]
    assert got["ok"] and got["said"] == [("Bewaard.", True, False)]
    assert got["order"] == ["settings", "integration", "saved", "done"]
    assert got["settings"]["calendar"] is True and got["settings"]["newPersonLevel"] == 2
    assert got["integration"]["forward"] == "ai"
    assert await hm.setting("excluded") == [lamp] and hm.parts["lighting"] == "propose"
    assert hm.vesta_name("nl") == "Juno"
    await hm.stop()


async def test_what_was_not_kept_is_named_and_the_rest_is_kept(tmp_path: Path) -> None:
    """Three of the changes cannot be kept: each is named, one of them with what it became. The
    others are kept, and the screen knows which ones to leave as you set them."""
    hm = await _house(tmp_path, "energy_home")
    async with _screen(hm, tmp_path) as ws:
        got = await _save(
            ws,
            [
                _setting("calendar", True, "ui.settings.calendar.label"),
                _setting("alarm_entity", "alarm_control_panel.gone", "ui.settings.security.alarm"),
                {"type": "energy_setting", "peakLimitKw": 55, "what": "ui.energy.peak"},
                _setting("vesta_name", "!!"),
                _setting("new_person_level", 9, "no.such.text"),
            ],
        )
        assert not got["ok"] and got["left"] == [1, 3, 4]
        ((text, brief, problem),) = got["said"]
        assert problem and not brief
        t = hm.languages.text
        assert text.split("\n") == [
            t("nl", "ui.not_kept", what=t("nl", "ui.settings.security.alarm")),
            "Piekgrens (kW): dat werd 50. Het kan van 1 tot 50.",
            t("nl", "ui.settings.vesta.name_wrong", most=24),
            "Dat lukte niet. Er is niets bewaard.",
        ]
        assert await hm.setting("calendar") is True
        assert hm.energy is not None and hm.energy.settings.peak_limit_kw == 50
        assert hm.vesta_name("nl") == "Vesta"
        # The next command answers as always: nothing is still being collected.
        await ws.send_json(_setting("calendar", False))
        found = await ws.receive_json(timeout=5)
        while found["type"] != "saved":
            found = await ws.receive_json(timeout=5)
        assert found["text"] == "Bewaard." and found["brief"] is True
    await hm.stop()


async def test_a_mistake_in_one_does_not_take_the_others_along(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keeping one of them breaks inside HouseMind: that one is named, the next is still kept."""
    hm = await _house(tmp_path, "simple")
    real = hm.set_house_setting

    async def broken(key: str, value: Any) -> bool:
        if key == "calendar":
            raise ValueError("disk full")
        return await real(key, value)

    monkeypatch.setattr(hm, "set_house_setting", broken)
    async with _screen(hm, tmp_path) as ws:
        got = await _save(
            ws,
            [
                _setting("calendar", True, "ui.settings.calendar.label"),
                _setting("lived_in", False, "ui.settings.lived_in.label"),
            ],
        )
    assert got["left"] == [0] and len(got["said"]) == 1
    assert "agenda" in got["said"][0][0] and got["said"][0][2]
    assert await hm.setting("lived_in") is False
    await hm.stop()


async def test_the_language_of_the_house_still_says_what_changed(tmp_path: Path) -> None:
    """Another language for the house, together with something else: what followed is told, as
    a message to read, not as something that went wrong (E10.13)."""
    hm = await _house(tmp_path, "simple")
    async with _screen(hm, tmp_path) as ws:
        got = await _save(ws, [_setting("calendar", True), _setting("house_language", "en")])
    assert got["ok"] and await hm.db.get_setting("house_language") == "en"
    ((text, brief, problem),) = got["said"]
    assert "English" in text and not brief and not problem
    await hm.stop()


async def test_my_own_choices_go_in_one_go_too(tmp_path: Path) -> None:
    """Mijn voorkeuren: someone who is no administrator keeps several choices and their level at
    once; the level last, so what belongs to the level of before still counts. A setting of the
    house among them is refused."""
    hm = await _house(tmp_path, "simple")
    hm.ha.users_list.append(HAUser(RESIDENT, "Bewoner 2", is_admin=False))  # type: ignore[attr-defined]
    async with _screen(hm, tmp_path, RESIDENT) as ws:
        await _level(hm, 2, RESIDENT)
        got = await _save(
            ws,
            [
                {"type": "set_pref", "key": "timing", "value": "long"},
                {"type": "set_pref", "key": "bundle_at", "value": "18:30"},
                {"type": "set_level", "level": 1},
            ],
        )
        assert got["ok"] and got["said"] == [("Bewaard.", True, False)]
        row = await hm.db.fetchone(
            "SELECT level, preferences FROM people WHERE user_id = ?", (RESIDENT,)
        )
        assert row["level"] == 1
        assert '"timing": "long"' in row["preferences"] and "18:30" in row["preferences"]
        got = await _save(ws, [_setting("calendar", True)])
        assert not got["ok"] and "beheerder" in got["said"][0][0]
        assert await hm.setting("calendar") is not True
    await hm.stop()


async def test_only_what_sets_something_can_be_kept_this_way(tmp_path: Path) -> None:
    """Nothing that does something – a pause, erasing, the link with Home Assistant – and nothing
    unreadable gets in through Bewaren."""
    assert not TOGETHER & DONE
    hm = await _house(tmp_path, "simple")
    async with _screen(hm, tmp_path) as ws:
        for wrong in (
            {"type": "pause", "minutes": 60},
            {"type": "factory_reset", "word": "WISSEN"},
            {"type": "integration", "do": "link", "yes": True},
            {"type": "save", "changes": [_setting("calendar", True)]},
            {"type": "of_a_next_version"},
            {},
            "calendar",
            None,
        ):
            got = await _save(ws, [wrong])
            assert not got["ok"] and got["left"] == [0] and got["said"][0][2], wrong
        assert not (await hm.paused_info() if hasattr(hm, "paused_info") else False)
        for wrong in ([], "all", None, [_setting("calendar", True)] * 81):
            got = await _save(ws, wrong)  # type: ignore[arg-type]
            assert not got["ok"] and got["said"][0][2]
        assert await hm.setting("calendar") is not True
    await hm.stop()
