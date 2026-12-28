"""HouseMind against a real Home Assistant (E13.16, H12.1): run by ``tools/real_ha.py``.

Without a real Home Assistant (the environment variables below) these tests are skipped. They
check what the simulated house cannot: the real websocket API, the real registries, what HA
really calls things, contexts of real changes, and a real restart of Home Assistant.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from aiohttp import web

from housemind.ai.voice import MODELS, VoiceConfig
from housemind.brain import setting_up, start_over
from housemind.core.clock import SystemClock
from housemind.core.model import Source, StateChange
from housemind.ha.websocket import WebSocketHomeAssistant
from housemind.knowledge.matcher import recognise
from housemind.parts import own_voice
from housemind.runtime import HouseMind, Paths
from housemind.server.web import create_app
from tests.test_gemini_voice import KEY, FakeTalker

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get("HOUSEMIND_REAL_HA", "")
TOKEN = os.environ.get("HOUSEMIND_REAL_HA_TOKEN", "")  # HouseMind's own user
PERSON_TOKEN = os.environ.get("HOUSEMIND_REAL_HA_PERSON_TOKEN", "")  # someone in the house
VERSION = os.environ.get("HOUSEMIND_REAL_HA_VERSION", "")
CONTAINER = os.environ.get("HOUSEMIND_REAL_HA_CONTAINER", "")
CONFIG = os.environ.get("HOUSEMIND_REAL_HA_CONFIG", "")  # the test HA's /config, on this computer
BRIDGE_PORT = 18099  # where the test's HouseMind answers the integration
# How Home Assistant's container reaches this computer (tools/real_ha.py): on Linux it shares
# the network and calls 127.0.0.1; Docker Desktop on a Mac calls in as host.docker.internal.
BRIDGE_HOST = os.environ.get("HOUSEMIND_REAL_HA_BRIDGE_HOST", "host.docker.internal")
CORE_DOMAINS = ("light", "cover", "climate", "valve", "lock", "alarm_control_panel")

pytestmark = [
    pytest.mark.realha,
    pytest.mark.skipif(not BASE, reason="needs a real Home Assistant (tools/real_ha.py)"),
]


def _rest(path: str, data: dict[str, object]) -> None:
    """A person doing something in Home Assistant (not HouseMind)."""
    request = urllib.request.Request(
        f"{BASE}{path}",
        data=json.dumps(data).encode(),
        headers={"Authorization": f"Bearer {PERSON_TOKEN}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30):
        pass


def _spoken(engine: str, message: str, language: str) -> bytes:
    """The sound a speaker in Home Assistant gets for this sentence."""
    request = urllib.request.Request(
        f"{BASE}/api/tts_get_url",
        data=json.dumps({"engine_id": engine, "message": message, "language": language}).encode(),
        headers={"Authorization": f"Bearer {PERSON_TOKEN}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as answer:
        path = json.load(answer)["path"]
    with urllib.request.urlopen(f"{BASE}{path}", timeout=30) as sound:
        return bytes(sound.read())


async def _a_phone(hm: HouseMind) -> None:
    """The phone app's line (E11.62): signed in to Home Assistant as a person, over the
    connection every app has, and HouseMind answers with who that is."""
    async with (
        aiohttp.ClientSession() as session,
        session.ws_connect(f"{BASE.replace('http', 'ws')}/api/websocket") as ws,
    ):

        async def until(true: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
            async with asyncio.timeout(20):
                while not true(message := await ws.receive_json()):
                    pass
            return dict(message)

        await ws.send_json({"type": "auth", "access_token": PERSON_TOKEN})
        await until(lambda m: m["type"] == "auth_ok")
        await ws.send_json({"id": 1, "type": "housemind/phone"})
        assert (await until(lambda m: m.get("id") == 1))["success"]
        said = [
            {"type": "hello", "protocol": 1, "language": "en"},
            {"type": "say", "n": "phone-1-0001", "text": "How is the house?"},
        ]
        for number, message in enumerate(said, start=2):
            await ws.send_json(
                {"id": number, "type": "housemind/phone/send", "line": 1, "message": message}
            )
        done = await until(lambda m: m.get("event", {}).get("type") == "done")
        assert done["event"]["ok"]
    talks = await hm.db.fetchone("SELECT count(*) AS n FROM conversations WHERE channel = 'phone'")
    assert talks is not None and talks["n"] == 1


async def _her_own_voice(hm: HouseMind) -> None:
    """Vesta's voice from Google (E10.50, E10.53), with a stand-in for Google: Home Assistant
    gets a speech entity for it without another restart, plays what HouseMind gives, says the
    sentence with another engine when there is none now, and loses the entity when it is off."""
    google = FakeTalker()
    hm.gemini.make = google
    await hm.gemini.configure(VoiceConfig(enabled=True), KEY)
    await own_voice.turned_on(hm, None)
    assert await own_voice.status(hm) in ("soon", "on")

    async def there(wanted: bool) -> str | None:
        for _ in range(60):  # Home Assistant asks HouseMind every twenty seconds
            await hm._refresh_model()
            # Off is only off when the entity itself is gone: its state goes a moment before.
            if own_voice.ready(hm) if wanted else own_voice.engine(hm) is None:
                return own_voice.engine(hm)
            await asyncio.sleep(1)
        raise AssertionError(f"the speech entity is {'not ' if wanted else 'still '}there")

    engine, told = await there(True), own_voice.for_ha(hm)
    assert engine is not None and told is not None
    assert await own_voice.status(hm) == "on"
    language = str(told["language"])
    assert hm.speech.voice is not None and hm.speech.voice.engine == engine
    assert told["voice"] in [voice for voice, _ in await hm.ha.tts_voices(engine, language)]
    # Beside this: HouseMind answers Home Assistant from this same loop.
    sound = await asyncio.to_thread(_spoken, engine, "The laundry is done.", language)
    assert len(sound) > 500
    assert google.said[-1][:2] == ("The laundry is done.", told["voice"])
    print(f"\n{engine} spoke {len(sound)} bytes; beside it: {hm.voice_reserve}")
    if hm.voice_reserve.get(language):  # Home Assistant's demo has an engine of its own
        google.refuse = dict.fromkeys(MODELS, "busy")
        other = await asyncio.to_thread(_spoken, engine, "The door is open.", language)
        assert other and other != sound
    await hm.gemini.configure(VoiceConfig(enabled=False), None)
    await own_voice.look(hm)
    assert await there(False) is None


async def _speech_devices_stay(hm: HouseMind) -> None:
    """Vesta gets another name (E13.10, B-630): the speech device that was on her stays with
    her. Home Assistant itself would put it on "preferred"; the two others do not change."""
    assert await setting_up.make_pipeline(hm)
    hers = hm.vesta_name(hm._language())
    agent = setting_up.agent(hm)
    pipelines = await hm.ha.assist_pipelines()
    other = next(str(p["name"]) for p in pipelines if p.get("conversation_engine") != agent)
    choices = {
        "select.speech_kitchen": hers,
        "select.speech_hall": other,
        "select.speech_bedroom": "preferred",
    }
    for entity_id, option in choices.items():
        chosen = {"entity_id": entity_id, "option": option}
        await asyncio.to_thread(_rest, "/api/services/select/select_option", chosen)
    states = await hm.ha.get_states()
    assert {e: states[e].state for e in choices} == choices
    assert await hm.set_house_setting("vesta_name", "Juno")
    states = await hm.ha.get_states()
    print(f"\nJuno: { {e: states[e].state for e in choices} }")
    assert {e: states[e].state for e in choices} == {**choices, "select.speech_kitchen": "Juno"}


async def _until(check: object, limit_s: float, what: str) -> None:
    deadline = time.monotonic() + limit_s
    while time.monotonic() < deadline:
        if check():  # type: ignore[operator]
            return
        await asyncio.sleep(0.2)
    raise AssertionError(f"waited {limit_s} s for {what}")


async def test_house_mind_on_a_real_home_assistant(tmp_path: Path) -> None:
    clock = SystemClock()
    ha = WebSocketHomeAssistant(clock, TOKEN, url=f"{BASE.replace('http', 'ws')}/api/websocket")
    ha.retry_delays = (1.0, 2.0, 5.0)
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
    started = time.monotonic()
    await hm.start(autorun=False)
    print(f"\nstart on Home Assistant {VERSION}: {time.monotonic() - started:.2f} s")
    assert hm.config is not None and hm.config.version == VERSION
    assert hm.config.time_zone == "Europe/Amsterdam" and hm.config.country == "NL"

    # What Home Assistant's own demo devices are, HouseMind recognises without help.
    core = [
        e
        for e in hm.model.entities.values()
        if e.domain in CORE_DOMAINS and not e.hidden and e.entity_id in hm.world.states  # type: ignore[union-attr]
    ]
    assert len(core) >= 10, [e.entity_id for e in core]
    unknown = [e.entity_id for e in core if recognise(hm.catalog, e, None).kind is None]
    assert not unknown, unknown
    others = sorted(
        {
            e.domain
            for e in hm.model.entities.values()
            if e.entity_id in hm.world.states  # type: ignore[union-attr]
            and recognise(hm.catalog, e, None).kind is None
        }
    )
    print(f"domains without any catalogue entry (only seen): {others}")

    # The self-check finds everything it uses.
    assert hm.self_check["broken_actions"] == [], hm.self_check

    # Existing automations are read (E3.49), never changed.
    assert hm.automations.status, "the test automation was not seen"

    # HouseMind's own command comes back as HouseMind; a person's as a person.
    changes: list[StateChange] = []

    async def record(change: StateChange) -> None:
        changes.append(change)

    ha.on_state_change(record)

    def seen(entity_id: str, state: str, source: Source) -> bool:
        return any(
            c.entity_id == entity_id
            and c.new is not None
            and c.new.state == state
            and c.source is source
            for c in changes
        )

    result = await ha.call_action("light.turn_on", "light.bed_light", {"brightness_pct": 40})
    assert result.ok, result.error
    await _until(lambda: seen("light.bed_light", "on", Source.HOUSEMIND), 10, "own change")
    _rest("/api/services/light/turn_off", {"entity_id": "light.bed_light"})
    await _until(lambda: seen("light.bed_light", "off", Source.PERSON), 10, "a person's change")

    # A leak: the emergency reaction runs on real events.
    _rest(
        "/api/states/binary_sensor.basement_floor_wet",
        {"state": "on", "attributes": {"device_class": "moisture"}},
    )
    await _until(lambda: hm.status.orb == "emergency", 10, "the emergency")
    _rest(
        "/api/states/binary_sensor.basement_floor_wet",
        {"state": "off", "attributes": {"device_class": "moisture"}},
    )
    await _until(lambda: hm.status.orb != "emergency", 10, "the emergency to end")
    await hm.tick()

    # A real restart of Home Assistant: HouseMind waits, comes back by itself and checks.
    checked_before = hm.self_check["at"]
    restart = await asyncio.create_subprocess_exec("docker", "restart", CONTAINER)
    assert await restart.wait() == 0
    await _until(lambda: hm.status.ha_lost is not None, 60, "the connection to be lost")
    assert hm.status.orb == "attention"
    lost = time.monotonic()
    await _until(lambda: hm.status.ha_lost is None, 300, "the connection to come back")
    print(f"back after a restart of Home Assistant: {time.monotonic() - lost:.1f} s")
    # Back first, then the check: on a quick machine the test looks in between.
    await _until(lambda: hm.self_check["at"] != checked_before, 60, "the check after coming back")
    assert hm.self_check["broken_actions"] == [], hm.self_check
    # No more "no connection"; she may still say "let op" for a message that waits (20.7).
    assert hm.vesta_state()[1] != "ha_lost", hm.vesta_state()
    changes.clear()
    assert (await ha.call_action("light.turn_on", "light.bed_light")).ok
    await _until(lambda: seen("light.bed_light", "on", Source.HOUSEMIND), 10, "listening again")
    await hm.tick()

    # Last, so all of the above was checked on this version too: is it on the tested list
    # (E13.16)? Until it is listed, HouseMind is careful there. Not being on the list yet is no
    # fault: every month Home Assistant brings a new one, and a test that passed must not end
    # red. GitHub shows it as a warning; a release is stopped before it starts (release check).
    status = hm.compatibility.status(VERSION)
    assert status in ("tested", "newer"), (VERSION, status)
    if status == "newer" and not re.search(r"(b|dev)\d*$", VERSION):
        month = ".".join(VERSION.split(".")[:2])
        print(f"\n::warning::{VERSION} passed: put {month} on knowledge/tested_ha.yaml")
    await hm.stop()


async def test_house_mind_finishes_its_own_link_in_a_real_home_assistant(tmp_path: Path) -> None:
    """ "Koppelen" on a real HA (20.23): HouseMind places the integration, restarts HA because
    a fresh HA does not know it yet, then finishes the setup through HA's own flow – the
    clicks an administrator made in Settings → Devices and services – and HA calls back with
    the right key. Afterwards the link is taken away again."""
    if not CONFIG:
        pytest.skip("needs the test HA's config folder")
    if BRIDGE_HOST not in ("127.0.0.1", "localhost"):
        # Outside Home Assistant, HouseMind only answers what is addressed to this computer
        # itself (QA 3, gat 10); in the App, HA is known by its own network instead.
        pytest.skip("HA must call this computer as 127.0.0.1: runs on Linux (GitHub)")
    clock = SystemClock()
    ha = WebSocketHomeAssistant(clock, TOKEN, url=f"{BASE.replace('http', 'ws')}/api/websocket")
    ha.retry_delays = (1.0, 2.0, 5.0)
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path / "data", Path(CONFIG)))
    await hm.start(autorun=False)
    runner = web.AppRunner(create_app(hm, tmp_path, ingress_only=False))
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", BRIDGE_PORT).start()
    secret = await hm.integration_secret()

    async def connection() -> dict[str, object]:
        # In the App this is the App's own name in HA's network; here the computer itself.
        return {"host": BRIDGE_HOST, "port": BRIDGE_PORT, "secret": secret}

    hm._connection = connection  # type: ignore[method-assign]
    try:
        result = await hm.link_ha()
        print(f"\nKoppelen: {result}")
        assert result["step"] == "restarting", result  # a fresh HA does not know it yet
        await _until(lambda: hm.status.ha_lost is not None, 60, "HA to restart")
        await _until(lambda: hm.status.ha_lost is None, 300, "HA to come back")
        hm._finish_tried = None  # the tick does this a minute later; here at once
        await hm._finish_link(clock.now())
        assert hm._finish_result == "done", hm._finish_result
        assert await ha.integration_setup("housemind") == "configured"
        await _until(lambda: hm.bridge_state_word() == "ok", 90, "HA to call HouseMind")
        status = await hm.integration_status()
        assert status["contact"] == "ok" and not status["linking"]
        await _a_phone(hm)
        await _her_own_voice(hm)
        await _speech_devices_stay(hm)
        assert await start_over.remove_link(hm)  # and away again (E13.19, E13.20)
        assert await ha.integration_setup("housemind") != "configured"
    finally:
        await runner.cleanup()
        await hm.stop()
