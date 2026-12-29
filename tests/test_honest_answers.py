"""'Bewaard.' and 'Gedaan.' only for what was kept or done (audit P2-42). A peak limit of 55
became 10, 60 messages a day were lost and an AI without its task was not kept – and each time
the screen said 'Bewaard.'. Each test fails without the change; what it checks is its docstring.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server import views, web
from housemind.server.web import DONE, SAVES, create_app
from tests.helpers import next_message
from tests.test_automations import EVENING, ROOT, hall_light_on, start

ADMIN = "demo-user-1"
RESIDENT = "demo-user-2"
SAVED, DID = "Bewaard.", "Gedaan."


@asynccontextmanager
async def _screen(hm: HouseMind, tmp_path: Path, user: str = ADMIN) -> AsyncIterator[Any]:
    """The screen of one person, as Home Assistant's Ingress would pass them on."""
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ws = await client.ws_connect("/api/ws", headers={"X-Remote-User-Id": user})
        await ws.send_json({"type": "hello", "haLanguage": "nl", "browserLanguage": "nl"})
        await next_message(ws, "snapshot")
        yield ws
        await ws.close()


async def _said(ws: Any, message: dict[str, Any]) -> dict[str, Any]:
    await ws.send_json(message)
    found: dict[str, Any] = await next_message(ws, "saved")
    return found


async def _answer(ws: Any, message: dict[str, Any]) -> str:
    """What the screen gets back: a short message or Vesta's words."""
    await ws.send_json(message)
    while True:
        found = await ws.receive_json(timeout=5)
        if found["type"] in ("saved", "say"):
            return str(found["text"])


async def _level(hm: HouseMind, level: int, user: str = ADMIN) -> None:
    await views.load_viewer(hm, user, None, trusted_local=True)  # known from now on
    await hm.db.execute("UPDATE people SET level = ? WHERE user_id = ?", (level, user))
    await hm._refresh_people()


@pytest.mark.parametrize(("typed", "kept"), [(55, 50.0), (0.4, 1.0), (7.5, 7.5)])
async def test_a_peak_limit_is_kept_as_it_can_be_and_said(
    tmp_path: Path, typed: float, kept: float
) -> None:
    """55 kW is more than HouseMind takes: it becomes 50 – never another number – and the
    screen says so, with what is possible. 7,5 is kept as it is, with a short 'Bewaard.'."""
    hm, _clock, _ha = await start(tmp_path)
    assert hm.energy is not None
    async with _screen(hm, tmp_path) as ws:
        said = await _said(ws, {"type": "energy_setting", "peakLimitKw": typed})
    assert hm.energy.settings.peak_limit_kw == kept
    if typed == kept:
        assert said["text"] == SAVED and said["brief"] is True
    else:
        assert said["text"] == f"Piekgrens (kW): dat werd {kept:g}. Het kan van 1 tot 50."
        assert said["problem"] is True and said["brief"] is False
    await hm.stop()


async def test_a_peak_limit_that_is_no_number_changes_nothing(tmp_path: Path) -> None:
    """Words where a number belongs: the limit stays as it was, and the screen says that it
    was not kept. Empty takes the limit away."""
    hm, _clock, _ha = await start(tmp_path)
    assert hm.energy is not None
    async with _screen(hm, tmp_path) as ws:
        await _said(ws, {"type": "energy_setting", "peakLimitKw": 20})
        said = await _said(ws, {"type": "energy_setting", "peakLimitKw": "veel"})
        assert said["text"] == "Piekgrens (kW): dat is niet bewaard."
        assert hm.energy.settings.peak_limit_kw == 20
        assert (await _said(ws, {"type": "energy_setting", "peakLimitKw": None}))["text"] == SAVED
        assert hm.energy.settings.peak_limit_kw is None
    await hm.stop()


async def test_sixty_messages_a_day_becomes_fifty_and_says_so(tmp_path: Path) -> None:
    """60 messages a day was lost without a word. Now it is 50, the most there can be, and so
    for the questions and how often she speaks (20)."""
    hm, _clock, _ha = await start(tmp_path)
    await _level(hm, 4)
    async with _screen(hm, tmp_path) as ws:
        for key, typed, kept in (
            ("max_per_day", 60, 50),
            ("questions_per_day", 99, 20),
            ("spoken_per_day", -3, 0),
        ):
            said = await _said(ws, {"type": "set_pref", "key": key, "value": typed})
            assert f"dat werd {kept}." in said["text"] and said["problem"] is True, said
            snap = (await _again(ws))["prefs"]
            camel = {"max_per_day": "maxPerDay", "questions_per_day": "questionsPerDay"}
            assert snap[camel.get(key, "spokenPerDay")] == kept
        assert (await _said(ws, {"type": "set_pref", "key": "max_per_day", "value": 8}))[
            "text"
        ] == SAVED
    await hm.stop()


async def _again(ws: Any) -> dict[str, Any]:
    """The picture as this screen has it now."""
    await ws.send_json({"type": "hello", "haLanguage": "nl", "browserLanguage": "nl"})
    found: dict[str, Any] = (await next_message(ws, "snapshot"))["snapshot"]
    return found


async def test_an_ai_of_home_assistant_without_its_task_is_not_kept(tmp_path: Path) -> None:
    """The AI of Home Assistant chosen, but no AI task: nothing is kept, and it says what to do
    first. A budget nobody has is held at the most, and said."""
    hm, _clock, _ha = await start(tmp_path)
    before = hm.ai.config.provider
    async with _screen(hm, tmp_path) as ws:
        config = {"enabled": True, "provider": "home_assistant", "baseUrl": "", "monthlyBudget": 5}
        said = await _said(ws, {"type": "ai_config", "config": config})
        assert said["text"] == "Kies eerst een AI-taak van Home Assistant. Er is niets bewaard."
        assert hm.ai.config.provider == before and not hm.ai.config.enabled
        config = {"enabled": True, "provider": "anthropic", "monthlyBudget": 5000}
        said = await _said(ws, {"type": "ai_config", "config": config})
        assert said["text"].startswith("Budget per maand: dat werd 1000.")
        assert hm.ai.config.monthly_budget == 1000
        config["monthlyBudget"] = 4
        assert (await _said(ws, {"type": "ai_config", "config": config}))["text"] == SAVED
    await hm.stop()


# For each command that is confirmed: what no house can keep or do.
WRONG: dict[str, list[dict[str, Any]]] = {
    # One Bewaren for a whole window (E5.18): nothing in it can be kept.
    "save": [
        {},
        {"changes": []},
        {"changes": [{"type": "set_level", "level": 9}, {"type": "pause", "minutes": 5}]},
    ],
    "set_level": [{}, {"level": 9}, {"level": True}, {"level": "4"}],
    "set_pref": [
        {},
        {"key": "language", "value": "xx"},
        {"key": "bundle_at", "value": "half acht"},
        {"key": "quiet_from", "value": "25:00"},
        {"key": "max_per_day", "value": "veel"},
    ],
    "house_setting": [
        {},
        {"key": "parts", "value": {}},
        {"key": "parts", "value": {"lighting": "soms"}},
        {"key": "care", "value": {"person": "", "contact": ""}},
        {"key": "vesta_name", "value": "<b>"},
        {"key": "excluded", "value": ["light.nowhere"]},
        {"key": "excluded", "value": {"light.nowhere": True}},
        {"key": "house_language", "value": "xx"},
        {"key": "alarm_self", "value": "ja"},
    ],
    "ai_config": [{}, {"config": {"provider": "nobody"}}, {"config": {"monthlyBudget": "veel"}}],
    "ai_consent": [],  # yes or no: there is no wrong one
    "voice_config": [
        {},
        {"config": {"monthlyBudget": "veel"}},
        {"config": {"enabled": True, "monthlyBudget": 5}, "key": "my password"},
    ],
    "voice_consent": [],
    "phone_push": [
        {},
        {"key": "hello", "keyId": "ABC123DEF4", "teamId": "TEAM123456"},
        {"keyId": "ABC123DEF4", "teamId": "TEAM123456"},
    ],
    "energy_setting": [{"goal": "nothing"}, {"priceMode": 3}, {"peakLimitKw": "x"}],
    "integration": [{}, {"do": "forward", "value": "agent:nobody"}, {"do": "link"}],
    "scene_save": [{}, {"area": "nowhere", "name": "Feest"}, {"area": "hall", "name": " "}],
    "knowledge": [{}, {"do": "yes", "id": "nothing"}, {"do": "device_yes", "ids": []}],
    "pause": [{"minutes": "lang"}, {"domain": "nothing", "minutes": 5}],
    "scene": [{}, {"area": "hall", "id": "nothing"}],
    "scene_remove": [{}, {"id": "start:cosy"}],
    "rule_remove": [{}, {"id": 99}],
    "day_note": [{"kind": "party"}, {"offset": 4}],
    "give_back": [{}, {"yes": "ja"}],
    "automation": [{}, {"entity": "automation.nothing", "turn": "off"}],
    "notification": [{}, {"id": 99, "action": "dismiss"}],
    "answer": [{}, {"proposal": 99, "answer": "do"}, {"proposal": 1, "answer": "perhaps"}],
}


@pytest.mark.parametrize("house", ["simple", "family_home"])
async def test_what_cannot_be_kept_or_done_never_says_it_was(
    tmp_path: Path, house: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every command the screen confirms, with something no house can keep or do – also in a
    small house without energy or an alarm: an answer comes, and it is never 'Bewaard.' or
    'Gedaan.'. A new command that is confirmed needs a line here."""
    assert set(WRONG) == SAVES | DONE
    monkeypatch.setattr(web, "MAX_PER_SECOND", 1000)  # a person does not tap this fast
    clock = SimulatedClock(EVENING)
    demo = load_demo_house(house, clock, "nl")
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], tmp_path), set(demo.pet_areas))
    await hm.start(autorun=False)
    for level in (1, 4):
        await _level(hm, level)
        async with _screen(hm, tmp_path) as ws:
            for kind, wrongs in WRONG.items():
                for wrong in wrongs:
                    said = await _answer(ws, {"type": kind, **wrong})
                    assert said not in (SAVED, DID), (level, kind, wrong)
    await hm.stop()


async def test_a_resident_hears_that_an_administrator_must_do_it(tmp_path: Path) -> None:
    """Someone who is no administrator changes the house, or takes a level above theirs: it
    does not happen, and they hear why – not 'Bewaard.'."""
    hm, _clock, _ha = await start(tmp_path)
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ws = await client.ws_connect("/api/ws", headers={"X-Remote-User-Id": RESIDENT})
        await ws.send_json({"type": "hello", "haLanguage": "nl", "browserLanguage": "nl"})
        await next_message(ws, "snapshot")
        session = next(iter(client.app[_sessions()]))  # type: ignore[index]
        session.trusted_local = False
        await session.refresh()
        only = "Dat kan alleen een beheerder. Er is niets veranderd."
        for message in (
            {"type": "house_setting", "key": "lived_in", "value": False},
            {"type": "energy_setting", "goal": "co2"},
            {"type": "give_back", "yes": True},
            {"type": "ai_consent"},
            {"type": "automation", "entity": "automation.hall_light", "turn": "off"},
        ):
            assert (await _said(ws, message))["text"] == only, message
        await hm.set_house_setting("resident_top_level", 2)
        said = await _said(ws, {"type": "set_level", "level": 4})
        assert said["text"].startswith("Dat niveau kan alleen een beheerder kiezen.")
        assert (await _said(ws, {"type": "set_level", "level": 2}))["text"] == SAVED
        await ws.close()
    assert await hm.setting("lived_in") is True
    await hm.stop()


def _sessions() -> Any:
    from housemind.server.web import SESSIONS_KEY

    return SESSIONS_KEY


async def test_a_core_part_stays_on_below_expert_and_it_says_so(tmp_path: Path) -> None:
    """On Betrokken the light cannot go off as a part (E4.3): it stays on and the screen says
    why. On Expert it goes off."""
    hm, _clock, _ha = await start(tmp_path)
    await _level(hm, 3)
    off = {"type": "house_setting", "key": "parts", "value": {"lighting": "off"}}
    async with _screen(hm, tmp_path) as ws:
        said = await _said(ws, off)
        assert said["text"].startswith("Verlichting: uitzetten kan alleen op Expert.")
        assert hm.parts["lighting"] == "autonomous"
        await _level(hm, 4)
        await _again(ws)
        assert (await _said(ws, off))["text"] == SAVED
    assert hm.parts["lighting"] == "off"
    await hm.stop()


async def test_a_yes_the_safety_gate_holds_back_is_not_called_done(tmp_path: Path) -> None:
    """A question about the hall light; before the answer the lamp is set to be left alone. Ja
    does nothing then: the screen says why, never 'Gedaan.', and the lamp stays off."""
    hm, clock, ha = await start(tmp_path, {})
    assert hm.gate is not None
    ask = await hm.proposals.add(hm.gate.evaluate(hall_light_on(clock)))
    assert ask is not None
    await hm.set_house_setting("excluded", ["light.hall"])
    async with _screen(hm, tmp_path) as ws:
        said = await _answer(ws, {"type": "answer", "proposal": ask, "answer": "do"})
        assert said == "Dat lukte niet. Je hebt gevraagd dit apparaat met rust te laten."
        assert ha.states["light.hall"].state == "off"
    await hm.stop()


async def test_giving_back_that_did_not_work_names_what_stayed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before removing HouseMind it gives everything back; an automation that does not go on is
    named, instead of 'Gedaan.'. So is a link that could not be taken away."""
    hm, _clock, _ha = await start(tmp_path)

    async def failed(yes: bool, user_id: str | None = None, unlink: bool = True) -> dict[str, Any]:
        return {"ok": False, "failed": ["automation.hall_light"], "link": True}

    async def stays(yes: bool, user_id: str | None = None, unlink: bool = True) -> dict[str, Any]:
        return {"ok": True, "failed": [], "link": False}

    async with _screen(hm, tmp_path) as ws:
        monkeypatch.setattr(hm, "give_back", failed)
        said = await _said(ws, {"type": "give_back", "yes": True})
        name = hm.model.entities["automation.hall_light"].name
        assert name in said["text"] and said["problem"] is True
        monkeypatch.setattr(hm, "give_back", stays)
        said = await _said(ws, {"type": "give_back", "yes": True})
        assert "de koppeling kon niet weg" in said["text"]
    await hm.stop()


async def test_a_command_this_version_does_not_know_gets_an_answer(tmp_path: Path) -> None:
    """A screen of another version asks something this HouseMind does not know: it says that
    nothing was done, instead of nothing at all."""
    hm, _clock, _ha = await start(tmp_path)
    async with _screen(hm, tmp_path) as ws:
        said = await _said(ws, {"type": "make_coffee"})
        assert said["text"] == "Dat lukte niet. Er is niets gedaan."
    await hm.stop()
