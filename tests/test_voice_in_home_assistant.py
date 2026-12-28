"""HouseMind's speech entity in Home Assistant (E10.50, E10.51, E10.53), without Home Assistant:
the integration's own files, with a stand-in for the few things they take from it. The same
against a real Home Assistant is in tests/test_real_ha.py. Each test fails without the change."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from collections.abc import AsyncGenerator, Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

FOLDER = Path(__file__).resolve().parents[1] / "integration" / "custom_components" / "housemind"
VOICE = {
    "name": "Vesta",
    "language": "nl-NL",
    "voice": "nl-nl-assistant-2",
    "voices": {"nl-NL": [{"id": "nl-nl-assistant-2", "name": "Stem 1"}], "en-US": []},
    "reserve": {
        "nl-NL": [
            {"engine": "tts.cloud", "language": "nl-NL", "voice": "Colette"},
            {"engine": "tts.piper", "language": "nl_NL", "voice": None},
        ]
    },
}


class HomeAssistantError(Exception):
    pass


@dataclass
class Ordinary:
    """The other speech engines in Home Assistant: what each was asked, and its sound."""

    sounds: dict[str, bytes | Exception] = field(default_factory=dict)
    asked: list[tuple[str, str, str | None, dict[str, Any]]] = field(default_factory=list)


@dataclass
class Coordinator:
    data: dict[str, Any]
    last_update_success: bool = True
    config_entry: Any = None
    listeners: list[Callable[[], None]] = field(default_factory=list)

    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self.listeners.append(listener)
        return lambda: self.listeners.remove(listener)

    def says(self, voice: dict[str, Any] | None) -> None:
        self.data = {**self.data, "voice": voice}
        for listener in list(self.listeners):
            listener()


class _Entity:
    def __class_getitem__(cls, _: Any) -> type:
        return cls

    def __init__(self, coordinator: Coordinator) -> None:
        self.coordinator = coordinator

    def _handle_coordinator_update(self) -> None:
        pass


@pytest.fixture
def parts(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Any, Any, Ordinary]]:
    """The integration's tts.py and api.py, and the other engines they can fall back on."""
    ordinary = Ordinary()

    async def audio(_hass: Any, asked: tuple[str, str, str | None, dict[str, Any]]) -> Any:
        ordinary.asked.append(asked)
        sound = ordinary.sounds[asked[1]]
        if isinstance(sound, Exception):
            raise sound
        return "mp3", sound

    def module(name: str, **names: Any) -> ModuleType:
        made = ModuleType(name)
        made.__dict__.update(names)
        made.__path__ = []
        monkeypatch.setitem(sys.modules, name, made)
        return made

    tts = module(
        "homeassistant.components.tts",
        TextToSpeechEntity=type("TextToSpeechEntity", (), {}),
        TTSAudioResponse=lambda extension, data: SimpleNamespace(extension=extension, data=data),
        Voice=lambda voice_id, name: SimpleNamespace(voice_id=voice_id, name=name),
        ATTR_VOICE="voice",
        async_get_media_source_audio=audio,
        generate_media_source_id=lambda _h, message, engine, language, options: (
            message,
            engine,
            language,
            options,
        ),
    )
    module("homeassistant")
    module("homeassistant.components", tts=tts)
    module("homeassistant.components.tts.entity", TTSAudioRequest=object)
    module("homeassistant.core", HomeAssistant=object, callback=lambda function: function)
    module("homeassistant.exceptions", HomeAssistantError=HomeAssistantError)
    registry = module("homeassistant.helpers.entity_registry", async_get=lambda hass: hass.registry)
    module("homeassistant.helpers", entity_registry=registry)
    module("homeassistant.helpers.device_registry", DeviceEntryType=SimpleNamespace(SERVICE=1))
    sys.modules["homeassistant.helpers.device_registry"].DeviceInfo = dict  # type: ignore[attr-defined]
    module(
        "homeassistant.helpers.entity_platform",
        AddConfigEntryEntitiesCallback=object,
    )
    module(
        "homeassistant.helpers.update_coordinator",
        CoordinatorEntity=_Entity,
        DataUpdateCoordinator=_Entity,
    )
    package = module("hm_in_ha", HouseMindConfigEntry=object)
    package.__path__ = [str(FOLDER)]
    loaded = {}
    for name in ("const", "api", "entity", "tts"):
        spec = importlib.util.spec_from_file_location(f"hm_in_ha.{name}", FOLDER / f"{name}.py")
        assert spec is not None and spec.loader is not None
        made = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, spec.name, made)
        spec.loader.exec_module(made)
        loaded[name] = made
    yield loaded["tts"], loaded["api"], ordinary


@pytest.fixture
async def app() -> Any:
    """HouseMind as the integration sees it: a sentence in, sound out – or why not."""
    told: dict[str, Any] = {"status": 200, "asked": [], "breaks": False, "hold": 0.0}

    async def speak(request: web.Request) -> web.StreamResponse:
        told["asked"].append((await request.json(), dict(request.headers)))
        await asyncio.sleep(told["hold"])
        if "engine" in told["asked"][-1][0]:
            return web.json_response({"text": told["plain"]})
        if told["status"] != 200:
            return web.Response(status=told["status"])
        response = web.StreamResponse()
        await response.prepare(request)
        await response.write(b"RIFF")
        if told["breaks"]:
            assert request.transport is not None
            request.transport.close()
            return response
        await response.write(b"sound")
        return response

    made = web.Application()
    made.router.add_post("/integration/speak", speak)
    server = TestServer(made)
    await server.start_server()
    async with ClientSession() as session:
        yield told, server, session
    await server.close()


def _voice(parts: Any, app: Any) -> tuple[Any, Coordinator]:
    tts, api, _ = parts
    _, server, session = app
    entry = SimpleNamespace(entry_id="1", domain="housemind")
    coordinator = Coordinator({"voice": VOICE}, config_entry=entry)
    client = api.HouseMindClient(session, server.host, server.port, "secret")
    entry.runtime_data = SimpleNamespace(coordinator=coordinator, client=client)
    voice = tts.HouseMindVoice(entry)
    voice.hass = SimpleNamespace()
    return voice, coordinator


def _asks(message: str, language: str = "nl-NL") -> Any:
    async def words() -> AsyncGenerator[str]:
        yield message[:3]
        yield message[3:]

    return SimpleNamespace(
        message_gen=words(), language=language, options={"voice": "nl-nl-assistant-2"}
    )


async def test_the_sentence_sounds_in_her_gemini_voice(parts: Any, app: Any) -> None:
    voice, _ = _voice(parts, app)
    answer = await voice.async_stream_tts_audio(_asks("De was is klaar."))
    assert answer.extension == "wav"
    assert b"".join([part async for part in answer.data]) == b"RIFFsound"
    asked, headers = app[0]["asked"][0]
    assert asked == {
        "text": "De was is klaar.",
        "language": "nl-NL",
        "voice": "nl-nl-assistant-2",
    }
    # So HouseMind knows Home Assistant needs no restart for it.
    assert headers["Authorization"] == "Bearer secret" and headers["X-HouseMind-Speaks"] == "1"
    assert parts[2].asked == []


async def test_without_google_her_ordinary_voice_says_it_and_then_the_next(
    parts: Any, app: Any
) -> None:
    """The ordinary voice speaks when HouseMind has none now, the engine in the house when that
    one has no sound either. Home Assistant keeps the sound of a sentence: after this the same
    sentence counts as a new one, so it is asked again once Google answers."""
    voice, _ = _voice(parts, app)
    before = voice._attr_default_options
    app[0]["status"], parts[2].sounds = 503, {"tts.cloud": b"colette", "tts.piper": b"piper"}
    answer = await voice.async_stream_tts_audio(_asks("De was is klaar."))
    assert (answer.extension, b"".join([p async for p in answer.data])) == ("mp3", b"colette")
    assert parts[2].asked == [
        ("De was is klaar.", "tts.cloud", "nl-NL", {"voice": "Colette"}),
    ]
    assert voice._attr_default_options != before
    parts[2].sounds["tts.cloud"] = RuntimeError("no internet")
    answer = await voice.async_stream_tts_audio(_asks("De was is klaar."))
    assert b"".join([p async for p in answer.data]) == b"piper"
    parts[2].sounds["tts.piper"] = b""
    with pytest.raises(HomeAssistantError):
        await voice.async_stream_tts_audio(_asks("De was is klaar."))


async def test_another_voice_from_a_cloud_gets_the_sentence_without_names(
    parts: Any, app: Any
) -> None:
    """The voice that steps in works in a cloud too: HouseMind says what it may have (E10.12)."""
    voice, coordinator = _voice(parts, app)
    reserve = [{**e, "far": e["engine"] == "tts.cloud"} for e in VOICE["reserve"]["nl-NL"]]
    coordinator.says({**VOICE, "reserve": {"nl-NL": reserve}})
    voice._handle_coordinator_update()
    app[0]["status"], app[0]["plain"] = 409, "Iemand is thuis."
    parts[2].sounds = {"tts.cloud": b"colette", "tts.piper": b"piper"}
    answer = await voice.async_stream_tts_audio(_asks("Fenna is thuis."))
    assert b"".join([p async for p in answer.data]) == b"colette"
    assert parts[2].asked[-1][:2] == ("Iemand is thuis.", "tts.cloud")
    # HouseMind cannot say it: then the voice in the house, with the whole sentence.
    app[0]["plain"] = ""
    answer = await voice.async_stream_tts_audio(_asks("Fenna is thuis."))
    assert b"".join([p async for p in answer.data]) == b"piper"
    assert parts[2].asked[-1][:2] == ("Fenna is thuis.", "tts.piper")


async def test_with_housemind_away_somebodys_own_warning_still_sounds(parts: Any, app: Any) -> None:
    """An automation of the house speaks with her voice while HouseMind is being updated, and
    only voices from a cloud are left: the sentence is said."""
    voice, coordinator = _voice(parts, app)
    reserve = [{"engine": "tts.cloud", "language": "nl-NL", "voice": None, "far": True}]
    coordinator.says({**VOICE, "reserve": {"nl-NL": reserve}})
    voice._handle_coordinator_update()
    parts[2].sounds = {"tts.cloud": b"colette"}
    await app[1].close()
    answer = await voice.async_stream_tts_audio(_asks("Er is rook in de keuken."))
    assert b"".join([p async for p in answer.data]) == b"colette"
    assert parts[2].asked[-1][0] == "Er is rook in de keuken."


async def test_a_house_mind_that_says_nothing_does_not_keep_her_silent(
    parts: Any, app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    voice, _ = _voice(parts, app)
    monkeypatch.setattr(parts[0], "START_S", 0.05)
    app[0]["hold"], parts[2].sounds = 0.5, {"tts.cloud": b"colette"}
    answer = await voice.async_stream_tts_audio(_asks("De was is klaar."))
    assert b"".join([p async for p in answer.data]) == b"colette"


async def test_half_a_sentence_is_an_error_so_home_assistant_does_not_keep_it(
    parts: Any, app: Any
) -> None:
    voice, _ = _voice(parts, app)
    app[0]["breaks"] = True
    answer = await voice.async_stream_tts_audio(_asks("De was is klaar."))
    with pytest.raises(HomeAssistantError):
        async for _part in answer.data:
            pass


async def test_the_entity_comes_and_goes_with_the_voice(parts: Any, app: Any) -> None:
    """There while the voice is on; off in HouseMind takes it away from Home Assistant, and
    HouseMind being silent for a moment does not. Another voice or name follows at once."""
    tts, _, _ = parts
    voice, coordinator = _voice(parts, app)
    entry = coordinator.config_entry
    added: list[Any] = []
    gone: list[str] = []
    unload: list[Any] = []
    entry.async_on_unload = unload.append
    hass = SimpleNamespace(
        registry=SimpleNamespace(
            async_get_entity_id=lambda domain, platform, unique: (
                f"{domain}.vesta" if (platform, unique) == ("housemind", "1_voice") else None
            ),
            async_remove=gone.append,
        )
    )
    coordinator.data["voice"] = None
    await tts.async_setup_entry(hass, entry, added.extend)
    assert added == []
    coordinator.says(VOICE)
    coordinator.says(VOICE)
    assert len(added) == 1 and added[0]._attr_unique_id == "1_voice"
    gone.clear()
    coordinator.last_update_success = False
    coordinator.says(None)
    assert gone == []
    coordinator.last_update_success = True
    coordinator.says(None)
    assert gone == ["tts.vesta"]
    coordinator.says(VOICE)
    assert len(added) == 2

    coordinator.data["voice"] = {**VOICE, "name": "Juno", "voice": "nl-nl-assistant-10"}
    voice._handle_coordinator_update()
    assert voice._attr_name == "Juno"
    assert voice._attr_default_options["voice"] == "nl-nl-assistant-10"
    assert voice._attr_supported_languages == ["en-US", "nl-NL"]
    assert voice.async_get_supported_voices("nl-NL")[0].name == "Stem 1"
    assert voice.async_get_supported_voices("en-US") is None
    assert voice.available
