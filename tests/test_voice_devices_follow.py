"""Another name for Vesta, and the speech devices stay with her (E13.10, B-630, design 168).

Found in the real house on 27-12-2026: Home Assistant keeps the *name* of the assistant with a
speech device. After a new name both devices went to Home Assistant's own first choice, and
HouseMind could no longer be spoken to there. The stand-ins do what Home Assistant does then;
``test_real_ha.py`` holds the same against a real one. Each test fails without it, but for two
that guard that nothing else changes; what a test checks is its docstring."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestServer

from housemind.brain import setting_up
from housemind.core.clock import SimulatedClock
from housemind.core.model import State
from housemind.ha.websocket import WebSocketHomeAssistant
from tests.ha_ws_server import TOKEN, FakeWsServer
from tests.test_automations import EVENING, start
from tests.test_setting_up import AGENT, _link

CHATGPT = {"id": "chat", "name": "ChatGPT", "conversation_engine": "conversation.chatgpt"}


def _device(hm: Any, ha: Any, clock: Any, name: str, chosen: str) -> str:
    """A list in Home Assistant where a speech device chooses its assistant."""
    entity_id = f"select.{name}"
    options = ["preferred", *sorted(str(p["name"]) for p in ha.pipelines)]
    assert chosen in options
    ha.states[entity_id] = State(entity_id, chosen, {"options": options}, clock.now())
    return entity_id


async def _house(tmp_path: Path) -> tuple[Any, Any, Any]:
    hm, clock, ha = await start(tmp_path)
    await _link(hm, ha, clock)
    ha.pipelines.append(dict(CHATGPT))
    assert await setting_up.make_pipeline(hm)
    return hm, clock, ha


async def test_devices_that_use_her_stay_with_her_at_a_new_name(tmp_path: Path) -> None:
    """The first and the second list of a device can both be on her. All that are, go to her new
    name; the one on another assistant and the one on "preferred" stay as they are."""
    hm, clock, ha = await _house(tmp_path)
    first = _device(hm, ha, clock, "living_assistant", "Vesta")
    second = _device(hm, ha, clock, "bedroom_assistant_2", "Vesta")
    other = _device(hm, ha, clock, "bedroom_assistant", "ChatGPT")
    preferred = _device(hm, ha, clock, "kitchen_assistant", "preferred")
    ha.states["select.washer"] = State(
        "select.washer", "Vesta", {"options": ["Vesta", "Eco"]}, clock.now()
    )  # not a list of assistants, whatever it says
    assert await hm.set_house_setting("vesta_name", "Juno")
    assert ha.states[first].state == "Juno" and ha.states[second].state == "Juno"
    assert ha.states[other].state == "ChatGPT" and ha.states[preferred].state == "preferred"
    assert ha.states["select.washer"].state == "Vesta"
    assert await hm.set_house_setting("vesta_name", "Vesta")  # and back again
    assert ha.states[first].state == "Vesta" and ha.states[other].state == "ChatGPT"
    await hm.stop()


async def test_another_voice_or_language_touches_no_device(tmp_path: Path) -> None:
    """Only a new name takes her away from a device: nothing is chosen again otherwise."""
    hm, clock, ha = await _house(tmp_path)
    device = _device(hm, ha, clock, "living_assistant", "Vesta")
    ha.calls.clear()
    await hm.set_house_language("en")
    assert ha.states[device].state == "Vesta"
    assert not [c for c in ha.calls if c[0] == "select.select_option"]
    await hm.stop()


async def test_a_pipeline_she_takes_over_keeps_its_devices(tmp_path: Path) -> None:
    """The resident's own pipeline with HouseMind's agent becomes hers and gets her name: the
    device that talked to it still does."""
    hm, clock, ha = await start(tmp_path)
    await _link(hm, ha, clock)
    ha.pipelines += [dict(CHATGPT), {"id": "x", "name": "Huis", "conversation_engine": AGENT}]
    device = _device(hm, ha, clock, "living_assistant", "Huis")
    assert await setting_up.make_pipeline(hm, adopt=True)
    assert ha.states[device].state == "Vesta"
    await hm.stop()


async def test_a_name_another_assistant_has_already(tmp_path: Path) -> None:
    """Home Assistant takes the first of two assistants with one name. So hers is never a second
    one with that name: the device stays with her, and the other's device with the other."""
    hm, clock, ha = await _house(tmp_path)
    hers = _device(hm, ha, clock, "living_assistant", "Vesta")
    theirs = _device(hm, ha, clock, "bedroom_assistant", "ChatGPT")
    assert await hm.set_house_setting("vesta_name", "ChatGPT")
    assert ha.states[hers].state == "ChatGPT (HouseMind)"
    assert ha.states[theirs].state == "ChatGPT"
    assert await hm.set_house_setting("vesta_name", "Juno")
    assert ha.states[hers].state == "Juno" and ha.states[theirs].state == "ChatGPT"
    await hm.stop()


async def test_a_choice_for_someone_elses_assistant_with_the_same_name(tmp_path: Path) -> None:
    """An older assistant of the resident is called Vesta too, and comes first: the device is on
    that one, and does not go along with her."""
    hm, clock, ha = await start(tmp_path)
    await _link(hm, ha, clock)
    assert await setting_up.make_pipeline(hm)
    ha.pipelines.insert(0, {**CHATGPT, "name": "Vesta"})
    device = _device(hm, ha, clock, "living_assistant", "Vesta")
    assert await hm.set_house_setting("vesta_name", "Juno")
    assert ha.states[device].state == "Vesta"
    await hm.stop()


async def test_one_device_that_fails_does_not_keep_the_others(tmp_path: Path) -> None:
    hm, clock, ha = await _house(tmp_path)
    broken = _device(hm, ha, clock, "attic_assistant", "Vesta")
    device = _device(hm, ha, clock, "living_assistant", "Vesta")
    ha.failing_entities.add(broken)
    assert await hm.set_house_setting("vesta_name", "Juno")
    assert ha.states[broken].state == "preferred" and ha.states[device].state == "Juno"
    await hm.stop()


async def test_through_home_assistants_own_line(caplog: pytest.LogCaptureFixture) -> None:
    """The same through the websocket: first who is on her, then the new name, then the device
    on it – and what does not work is in the App's log, with the device."""
    server = FakeWsServer()
    server.platforms = {AGENT: "housemind"}
    server.pipelines = [dict(CHATGPT), {"id": "v", "name": "Vesta", "conversation_engine": AGENT}]
    options = ["preferred", "ChatGPT", "Vesta"]
    for name, chosen in (("a", "Vesta"), ("b", "ChatGPT"), ("c", "preferred")):
        server.states[f"select.{name}"] = {
            "entity_id": f"select.{name}",
            "state": chosen,
            "attributes": {"options": list(options)},
            "last_changed": "2026-10-17T18:00:00+00:00",
        }
    settings = {"conversation_engine": AGENT, "language": "nl", "name": "Juno"}
    async with TestServer(server.app()) as test_server:
        url = str(test_server.make_url("/api/websocket"))
        client = WebSocketHomeAssistant(SimulatedClock(EVENING), TOKEN, url=url, timeout_s=5)
        await client.connect()
        assert await client.vesta_pipeline("v", settings) == "v"
        now = {e: s["state"] for e, s in server.states.items() if e.startswith("select.")}
        assert now == {"select.a": "Juno", "select.b": "ChatGPT", "select.c": "preferred"}
        assert [c["target"]["entity_id"] for c in server.calls] == ["select.a"]
        assert await client.vesta_pipeline("v", {**settings, "language": "en"}) == "v"
        assert len(server.calls) == 1  # the name is the same: no device is touched
        server.refuse["call_service"] = "home_assistant_error"
        assert await client.vesta_pipeline("v", {**settings, "name": "Vesta"}) == "v"
        assert "select.a did not stay with Vesta" in caplog.text
        await client.close()
