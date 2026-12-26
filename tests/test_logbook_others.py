"""Who changed something, when it was not HouseMind (E11.38; audit of 0.4.58, P2-30). "Who put
that lamp out?" had no answer in the Logboek. Home Assistant knows, and HouseMind asks it only
when someone wants to see it. Each test fails without it; what it checks is its docstring."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

from aiohttp.test_utils import TestClient, TestServer

from housemind.core.model import Source
from housemind.ha.websocket import HAConnectionError
from housemind.runtime import HouseMind
from housemind.server.others import by_others
from housemind.server.web import create_app
from tests.own_house import DIM, SimulatedClock, at, begin, make
from tests.test_screens import _next

ROOMS = {"living": "Woonkamer", "hall": "Hal"}
THINGS = [
    ("light.living", "living", "Leeslamp", "off", None, DIM),
    ("light.hall", "hall", "Lamp hal", "off", None, DIM),
    ("cover.living", "living", "Gordijn", "closed", "curtain", None),
    ("lock.front", "hall", "Slot voordeur", "locked", None, None),
    ("binary_sensor.hall", "hall", "Beweging", "off", "motion", None),
]


async def _house(tmp_path: Path) -> tuple[HouseMind, SimulatedClock, Any]:
    clock = SimulatedClock(at(10, 9))
    ha = make(clock, ROOMS, THINGS)
    return await begin(ha, clock, tmp_path), clock, ha


async def test_who_did_what_without_a_name(tmp_path: Path) -> None:
    """A switch, the app, an automation: each line says the device, the room and the way – never
    whose hand. What HouseMind did, a sensor and a lamp that lost its connection are not here."""
    hm, clock, ha = await _house(tmp_path)
    since = clock.now()

    def seen(
        entity_id: str, state: str, minutes: int, by: Source, cause: str | None = None
    ) -> None:
        ha.record(entity_id, state, since + timedelta(minutes=minutes), by=by, cause=cause)

    seen("light.living", "on", 1, Source.PHYSICAL)
    seen("light.living", "off", 2, Source.PERSON)
    seen("cover.living", "opening", 3, Source.AUTOMATION, "automation.unknown_here")
    seen("cover.living", "open", 4, Source.PHYSICAL)
    seen("lock.front", "unlocked", 5, Source.PERSON)
    seen("light.hall", "on", 6, Source.HOUSEMIND)
    seen("light.hall", "unavailable", 7, Source.PHYSICAL)
    seen("light.hall", "on", 8, Source.PHYSICAL)
    seen("binary_sensor.hall", "on", 9, Source.PHYSICAL)
    found = await by_others(hm, "nl", since, since + timedelta(hours=1))
    assert found["asked"]
    assert [(i["text"], i["who"], i["area"]) for i in found["items"]] == [
        ("Slot voordeur ging van het slot", "Door iemand, via een app of met de stem.", "Hal"),
        ("Gordijn ging open", "Door een automatisering in Home Assistant.", "Woonkamer"),
        ("Leeslamp ging uit", "Door iemand, via een app of met de stem.", "Woonkamer"),
        ("Leeslamp ging aan", "Met een schakelaar, of door het apparaat zelf.", "Woonkamer"),
    ]
    assert found["items"][0]["day"] == "2026-11-10"
    for lang in ("en", "de", "fr"):
        lines = (await by_others(hm, lang, since, since + timedelta(hours=1)))["items"]
        assert len(lines) == 4 and all("ui." not in i["text"] + i["who"] for i in lines)
    await hm.stop()


async def test_no_answer_is_said(tmp_path: Path) -> None:
    """Home Assistant does not answer: the screen can say so, instead of "nobody did anything"."""
    hm, clock, ha = await _house(tmp_path)

    async def silent(*_: Any) -> Any:
        raise HAConnectionError("gone")

    ha.history = silent
    found = await by_others(hm, "nl", clock.now() - timedelta(days=1), clock.now())
    assert found == {"items": [], "asked": False}
    await hm.stop()


async def test_the_screen_gets_it_when_it_asks(tmp_path: Path) -> None:
    """The Logboek itself does not ask Home Assistant; the tick in the screen does, for the period
    chosen – and what Home Assistant says is not kept."""
    hm, clock, ha = await _house(tmp_path)
    ha.record("light.living", "on", clock.now() - timedelta(minutes=5), by=Source.PHYSICAL)
    asked: list[Any] = []
    history = ha.history

    async def counted(*args: Any) -> Any:
        asked.append(args)
        return await history(*args)

    ha.history = counted
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ws = await client.ws_connect("/api/ws", headers={"X-Remote-User-Id": "demo-user-1"})
        await ws.send_json({"type": "hello", "browserLanguage": "nl"})
        await _next(ws, "snapshot")
        await ws.send_json({"type": "get", "what": "logbook"})
        await _next(ws, "data")
        assert not asked
        await ws.send_json({"type": "get", "what": "logbook_others", "period": "recent"})
        data = await _next(ws, "data")
        assert data["what"] == "logbook_others" and data["data"]["asked"]
        assert [i["text"] for i in data["data"]["items"]] == ["Leeslamp ging aan"]
    await hm.stop()
