"""One picture of a camera from Home Assistant (E11.61), over its own image proxy."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

from housemind.core.clock import SimulatedClock
from housemind.ha.websocket import PICTURE_MAX, WebSocketHomeAssistant


@pytest.mark.parametrize(
    ("status", "size", "there"),
    [
        (200, 5, True),
        (200, 0, False),
        (404, 5, False),
        (500, 5, False),
        (200, PICTURE_MAX + 1, False),
    ],
)
async def test_a_picture_or_none(status: int, size: int, there: bool) -> None:
    asked: list[tuple[str, str | None]] = []

    async def picture(request: web.Request) -> web.Response:
        asked.append((request.match_info["camera"], request.headers.get("Authorization")))
        assert request.query["width"] == "1280" and request.query["height"] == "720"
        return web.Response(status=status, body=bytes(size))

    app = web.Application()
    app.router.add_get("/api/camera_proxy/{camera}", picture)
    async with TestServer(app) as server, ClientSession() as session:
        clock = SimulatedClock(datetime(2026, 12, 28, tzinfo=UTC))
        url = f"ws://{server.host}:{server.port}/api/websocket"
        ha = WebSocketHomeAssistant(clock, "the-token", url=url, session=session)
        found = await ha.camera_picture("camera.drive")
        assert (found == bytes(size)) if there else found is None
        assert asked == [("camera.drive", "Bearer the-token")]


async def test_home_assistant_that_does_not_answer_is_no_error() -> None:
    async with ClientSession() as session:
        clock = SimulatedClock(datetime(2026, 12, 28, tzinfo=UTC))
        ha = WebSocketHomeAssistant(
            clock, "t", url="ws://127.0.0.1:9/api/websocket", session=session
        )
        async with asyncio.timeout(5):
            assert await ha.camera_picture("camera.drive") is None
