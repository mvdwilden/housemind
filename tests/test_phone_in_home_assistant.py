"""The phone app's line through Home Assistant (E11.62, design 179.2): the integration's own
files with a stand-in for the few things they take from Home Assistant, and a real HouseMind at
the other end. The same in a real Home Assistant is in tests/test_real_ha.py."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from aiohttp import ClientSession
from aiohttp.test_utils import TestServer

from housemind.server.web import create_app
from tests.test_notify import start

FOLDER = Path(__file__).resolve().parents[1] / "integration" / "custom_components" / "housemind"


class Connection:
    """Home Assistant's connection with one signed-in app."""

    def __init__(self, user_id: str, name: str = "Zoë ✿") -> None:
        self.user = SimpleNamespace(id=user_id, name=name)
        self.subscriptions: dict[int, Any] = {}
        self.events: asyncio.Queue[tuple[int, dict[str, Any]]] = asyncio.Queue()
        self.results: list[int] = []
        self.errors: dict[int, str] = {}

    def send_event(self, number: int, event: dict[str, Any]) -> None:
        self.events.put_nowait((number, event))

    def send_result(self, number: int) -> None:
        self.results.append(number)

    def send_error(self, number: int, code: str, _text: str) -> None:
        self.errors[number] = code

    async def until(self, kind: str) -> dict[str, Any]:
        async with asyncio.timeout(5):
            while True:
                _, event = await self.events.get()
                if event["type"] == kind:
                    return event


@pytest.fixture
def phone(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, Any]:
    """The integration's phone.py and api.py."""

    def module(name: str, **names: Any) -> ModuleType:
        made = ModuleType(name)
        made.__dict__.update(names)
        made.__path__ = []
        monkeypatch.setitem(sys.modules, name, made)
        return made

    async def answer(function: Any, *args: Any) -> None:
        await function(*args)

    websocket_api = module(
        "homeassistant.components.websocket_api",
        websocket_command=lambda schema: lambda function: function,
        async_response=lambda function: function,
        ActiveConnection=object,
        async_register_command=lambda hass, function: hass.commands.append(function),
    )
    module("homeassistant")
    module("homeassistant.components", websocket_api=websocket_api)
    module("homeassistant.core", HomeAssistant=object, callback=lambda function: function)
    module("voluptuous", Required=lambda key: key)
    module("hm_in_ha").__path__ = [str(FOLDER)]
    loaded = {}
    for name in ("const", "api", "phone"):
        spec = importlib.util.spec_from_file_location(f"hm_in_ha.{name}", FOLDER / f"{name}.py")
        assert spec is not None and spec.loader is not None
        made = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, spec.name, made)
        spec.loader.exec_module(made)
        loaded[name] = made
    return loaded["phone"], loaded["api"]


@pytest.fixture
async def there(tmp_path: Path, phone: tuple[Any, Any]) -> AsyncIterator[tuple[Any, Any, Any]]:
    """Home Assistant with the integration, and HouseMind behind it."""
    part, api = phone
    hm, _clock, _ha = await start(tmp_path, {1: 3, 2: 3})
    server = TestServer(create_app(hm, tmp_path, ingress_only=False))
    await server.start_server()
    async with ClientSession() as session:
        client = api.HouseMindClient(
            session, server.host, server.port, await hm.integration_secret()
        )
        entry = SimpleNamespace(runtime_data=SimpleNamespace(client=client))
        hass = SimpleNamespace(
            data={"housemind": {}},
            commands=[],
            config_entries=SimpleNamespace(async_entries=lambda domain: [entry]),
            async_create_background_task=lambda task, name: asyncio.create_task(task, name=name),
        )
        part.register(hass)
        yield part, hass, hm
        for connection in {c for c, _ in hass.data["housemind"].get("phones", {})}:
            for close in connection.subscriptions.values():
                close()
        await asyncio.sleep(0)
        await server.close()
    await hm.stop()


async def _until(true: Callable[[], bool]) -> None:
    for _ in range(500):
        if true():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it did not happen")


async def test_a_phone_talks_through_home_assistant(there: tuple[Any, Any, Any]) -> None:
    part, hass, hm = there
    assert hass.commands == [part.open_line, part.send]
    mine = Connection("demo-user-1")
    await part.open_line(hass, mine, {"id": 7})
    assert mine.results == [7]
    hello = {"type": "hello", "protocol": 1, "language": "nl"}
    await part.send(hass, mine, {"id": 8, "line": 7, "message": hello})
    assert (await mine.until("welcome"))["name"] == "Vesta"
    said = {"type": "say", "n": "phone-1-0001", "text": "Hoe is het in huis?"}
    await part.send(hass, mine, {"id": 9, "line": 7, "message": said})
    assert (await mine.until("done"))["ok"]
    # Who it was, is what Home Assistant says – not what the phone puts in its message.
    await hm.chat.saved()
    row = await hm.db.fetchone("SELECT DISTINCT user_id FROM chat")
    assert row is not None and row["user_id"] == "demo-user-1"


async def test_nobody_uses_the_line_of_someone_else(there: tuple[Any, Any, Any]) -> None:
    part, hass, _hm = there
    mine, other = Connection("demo-user-1"), Connection("demo-user-2")
    await part.open_line(hass, mine, {"id": 7})
    await part.send(hass, other, {"id": 8, "line": 7, "message": {"type": "hello"}})
    assert other.errors == {8: "no_line"}
    stranger = Connection("somebody-else")
    await part.open_line(hass, stranger, {"id": 1})
    assert stranger.errors == {1: "not_there"}  # HouseMind does not know this person


async def test_the_line_ends_with_the_phone_and_with_housemind(
    there: tuple[Any, Any, Any],
) -> None:
    part, hass, hm = there
    hello = {"type": "hello", "protocol": 1, "language": "nl"}
    mine = Connection("demo-user-1")
    await part.open_line(hass, mine, {"id": 7})
    await part.send(hass, mine, {"id": 8, "line": 7, "message": hello})
    await mine.until("welcome")
    assert len(hm.chat.lines) == 1
    mine.subscriptions[7]()  # the phone went away
    await _until(lambda: not hm.chat.lines)
    await part.send(hass, mine, {"id": 9, "line": 7, "message": hello})
    assert mine.errors == {9: "no_line"}

    await part.open_line(hass, mine, {"id": 10})
    await part.send(hass, mine, {"id": 11, "line": 10, "message": hello})
    await mine.until("welcome")
    for line in [*hm.chat.lines]:
        await line.ws.close()  # HouseMind restarts
    await mine.until("gone")


async def test_without_housemind_the_phone_hears_so(there: tuple[Any, Any, Any]) -> None:
    part, hass, _hm = there
    hass.config_entries.async_entries = lambda domain: []
    mine = Connection("demo-user-1")
    await part.open_line(hass, mine, {"id": 7})
    assert mine.errors == {7: "not_set_up"}
