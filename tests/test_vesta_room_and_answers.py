"""Her window, as the administrator chose it (26-12-2026: "Kamer boven", E10.56): the room her
question is about, two answers between yes and no – the milder way and "in an hour" – and one tap
that puts it back. From the screen's side: what it is sent, and what happens in the house."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from housemind.brain.notify import Kind
from housemind.brain.proposals import Answer
from housemind.core.model import Source
from housemind.server.web import create_app
from tests.test_vesta import _house, _next, _raise
from tests.test_vesta_asks import _proposal, _until
from tests.test_vesta_listens import _answer
from tests.test_vesta_one_question import _screen

LEAVE = "light_off_leave"


async def _asks(ws: Any) -> dict[str, Any]:
    return (await _until(ws, "vesta_ask"))["vesta_ask"]


@pytest.mark.parametrize(
    ("skill", "entity", "area", "action", "softer", "word"),
    [
        (LEAVE, "light.kitchen", "kitchen", "light.turn_off", "softer_light", "Dimmen"),
        (
            "covers_close_dark",
            "cover.living_curtain",
            "living",
            "cover.close_cover",
            "softer_close",
            "Half dicht",
        ),
        ("lights_on_when_dark", "light.kitchen", "kitchen", "light.turn_on", "", None),
    ],
    ids=["lamp", "curtain", "nothing milder"],
)
async def test_a_question_says_its_room_and_what_the_device_can(
    tmp_path: Path, skill: str, entity: str, area: str, action: str, softer: str, word: str | None
) -> None:
    hm, _ha, _clock = await _house(tmp_path, level=3)
    curtain = hm.model.entities["cover.living_curtain"]
    hm.model.entities[curtain.entity_id] = replace(curtain, supported_features=15)  # a position
    await _proposal(hm, skill, entity, area, action)
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ask = await _asks(await _screen(client))
        assert ask["area"] == area
        assert ("softer" in ask["actions"]) is bool(softer) and ask["softer"] == softer
        assert ask["words"].get("softer") == word
        rest = [a for a in ask["actions"] if a != "softer"]
        assert rest == ["do", "not_now", "hour", "from_now", "never", "why"]
    await hm.stop()


async def test_dimmed_instead_of_off_and_back_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dimmen: the lamp goes to its own Gedimd, nothing is learnt against the question, and
    Ongedaan maken under her words puts it back."""
    hm, ha, _clock = await _house(tmp_path, level=3)
    await ha.simulate("light.kitchen", "on", by=Source.PERSON)
    await hm.settled()
    taught: list[bool] = []
    monkeypatch.setattr(type(hm.learning), "answered", lambda *a, **k: taught.append(a[4]))
    proposal = await _proposal(hm, LEAVE, "light.kitchen", "kitchen", "light.turn_off")
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ws = await _screen(client)
        ask = await _asks(ws)
        await ws.send_json({"type": "ask_shown", "key": ask["key"]})
        ha.calls.clear()
        await ws.send_json(
            {"type": "answer", "proposal": proposal, "answer": "softer", "via": "vesta"}
        )
        said = await _next(ws, "say")
        pct = hm.light_levels.standen("light.kitchen").pct[0]
        assert ha.calls == [("light.turn_on", "light.kitchen", {"brightness_pct": pct})]
        assert taught == [] and len(said["undo"]) == 1
        await ws.send_json({"type": "undo", "ids": said["undo"]})
        back = await _next(ws, "say")
        assert back["text"] == hm.languages.text("nl", "talk.undone")
        assert len(ha.calls) == 2  # as it was
    await hm.stop()


async def test_in_an_hour_she_asks_it_again(tmp_path: Path) -> None:
    """Over een uur is no answer: nothing happens, nothing is learnt, and the question is there
    again an hour later – not before, on no screen."""
    hm, ha, clock = await _house(tmp_path, level=3)
    await ha.simulate("light.kitchen", "on", by=Source.PERSON)
    await hm.settled()
    proposal = await _proposal(hm, LEAVE, "light.kitchen", "kitchen", "light.turn_off")
    ha.calls.clear()
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ws = await _screen(client)
        ask = await _asks(ws)
        await ws.send_json({"type": "ask_shown", "key": ask["key"]})
        await ws.send_json(
            {"type": "answer", "proposal": proposal, "answer": "hour", "via": "vesta"}
        )
        said = await _next(ws, "say")
        assert "undo" not in said and ha.calls == []

    async def asked() -> list[int]:
        hm._asked.clear()  # the hour of not asking twice is another rule
        found = await hm.vesta_asks("demo-user-2", 3, False, every=True)
        return [a["proposal"] for a in found if a["proposal"]]

    assert await asked() == []
    await clock.advance(50 * 60)
    assert await asked() == []
    await clock.advance(11 * 60)
    assert await asked() == [proposal]
    assert (await hm.proposals.get(proposal)).status == "open"
    await hm.stop()


async def test_every_lamp_of_the_question_goes_back(tmp_path: Path) -> None:
    """Two lamps, one question: a yes does both, and one tap puts both back."""
    hm, ha, _clock = await _house(tmp_path, level=3)
    lamps = ("light.living_reading", "light.living_ceiling")
    for lamp in lamps:
        await ha.simulate(lamp, "on", by=Source.PERSON)
    await hm.settled()
    first = await _proposal(hm, LEAVE, lamps[0], "living", "light.turn_off")
    await _proposal(hm, LEAVE, lamps[1], "living", "light.turn_off")
    result = await hm.answer(first, Answer.DO, "demo-user-1")
    assert len(result["done"]) == 2
    ha.calls.clear()
    for decision in result["done"]:
        assert (await hm.undo(decision, "demo-user-1"))["ok"]
    assert {c[1] for c in ha.calls} == set(lamps)
    await hm.stop()


async def test_a_message_says_the_room_of_its_device(tmp_path: Path) -> None:
    hm, _ha, _clock = await _house(tmp_path, level=3)
    await _raise(
        hm, Kind.IMPORTANT, "battery:light.kitchen", "notify.maintenance.battery", {"device": "X"}
    )
    row = await hm.db.fetchone("SELECT id FROM notifications WHERE topic LIKE 'battery:%'")
    assert await hm.ask_about(None, int(row["id"])) == {"area": "kitchen", "softer": ""}
    assert (await hm.ask_about(None, 99999))["area"] is None  # not known: the house
    await hm.stop()


@pytest.mark.parametrize(
    ("words", "answer"),
    [
        ("Dimmen", "softer"),
        ("dimmen maar", "softer"),
        ("Over een uur", "hour"),
        ("Liever over een uur", "hour"),
        ("straks", "hour"),
        ("ja", "do"),
        ("Nee", "not_now"),
    ],
)
async def test_her_new_answers_can_be_said(tmp_path: Path, words: str, answer: str) -> None:
    """After her question she listens (B-614): the words on the buttons, said aloud."""
    hm, ha, _clock = await _house(tmp_path, level=3)
    await ha.simulate("light.kitchen", "on", by=Source.PERSON)
    await hm.settled()
    proposal = await _proposal(hm, LEAVE, "light.kitchen", "kitchen", "light.turn_off")
    given: list[str] = []
    real = hm.answer

    async def answered(number: int, what: Answer, *a: Any, **k: Any) -> dict[str, Any]:
        given.append(what.value)
        return await real(number, what, *a, **k)

    hm.answer = answered
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ws = await _screen(client, mic=True)
        ask = await _asks(ws)
        await ws.send_json({"type": "ask_shown", "key": ask["key"]})
        said = await _answer(ws, ha, words, spoken=True)
        assert given == [answer] and proposal and said["text"]
    await hm.stop()
