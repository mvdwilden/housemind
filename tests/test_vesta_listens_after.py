"""After a question she came with herself, Vesta listens without a tap (26-12-2026, B-614). Then
only an answer to that question counts, whoever else is talking in the room, and what stays that
way – the alarm, vacation, an automation, a house rule – still waits for a tap on her."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from housemind.brain.notify import Kind
from housemind.server.web import create_app
from tests.test_ai import FakeAI, enable
from tests.test_vesta import _house, _raise
from tests.test_vesta_asks import _proposal, _until
from tests.test_vesta_one_question import _nothing_more, _screen

SOUND = b"\x01\x00" * 16000


async def _says(ws: Any, ha: Any, words: str) -> None:
    ha.heard = [words]
    await ws.send_json({"type": "listen_start", "asked": True})
    await ws.send_bytes(SOUND)
    await ws.send_json({"type": "listen_end"})


async def test_the_television_is_no_answer(tmp_path: Path) -> None:
    """Something else is heard: she says nothing back, no AI hears it, nothing happens in the house
    and her question stays. After that a real "ja" answers it."""
    hm, ha, _clock = await _house(tmp_path, level=3)
    ai = FakeAI([{"answer": "Wat een spannende film."}])
    await enable(hm, ai)
    number = await _proposal(hm, "light_off_leave", "light.kitchen", "kitchen", "light.turn_off")
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ws = await _screen(client, mic=True)
        ask = (await _until(ws, "vesta_ask"))["vesta_ask"]
        await ws.send_json({"type": "ask_shown", "key": ask["key"]})
        assert (await _until(ws, "voice"))["voice"]["listen"] is True
        ha.calls.clear()
        before = len(ai.sent)
        await _says(ws, ha, "En toen liep de inspecteur langzaam de trap op")
        await _until(ws, "listen_over")
        await _nothing_more(ws, "say", "voice")
        assert ha.calls == [] and (await hm.proposals.get(number)).status == "open"
        assert len(ai.sent) == before
        await _says(ws, ha, "Ja")
        await _until(ws, "say")
        assert (await hm.proposals.get(number)).status == "answered"
    await hm.stop()


@pytest.mark.parametrize(
    ("topic", "text", "params"),
    [
        ("vacation_suggestion", "notify.vacation_suggestion", {}),
        ("alarm_arm:alarm_control_panel.home", "notify.alarm.arm_night", {"device": "Alarm"}),
    ],
)
async def test_what_stays_that_way_waits_for_a_tap(
    tmp_path: Path, topic: str, text: str, params: dict[str, str]
) -> None:
    hm, _ha, _clock = await _house(tmp_path, level=3)
    await _raise(hm, Kind.LEARNING, topic, text, params)
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ws = await _screen(client, mic=True)
        ask = (await _until(ws, "vesta_ask"))["vesta_ask"]
        await ws.send_json({"type": "ask_shown", "key": ask["key"]})
        assert (await _until(ws, "voice"))["voice"]["listen"] is False
    await hm.stop()
