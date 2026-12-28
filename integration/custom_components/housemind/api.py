"""Talks to the HouseMind App over the Supervisor's internal network, with the App's secret."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from typing import Any
from urllib.parse import quote

import aiohttp


class HouseMindError(Exception):
    """The App could not be reached or refused."""


class HouseMindSlow(HouseMindError):
    """The App is there, and did not answer in time."""


class HouseMindClient:
    def __init__(self, session: aiohttp.ClientSession, host: str, port: int, secret: str) -> None:
        self._session = session
        self._base = f"http://{host}:{port}/integration/"
        # The second says that this version has a speech entity, so the App knows whether Home
        # Assistant still has to restart for it.
        self._headers = {"Authorization": f"Bearer {secret}", "X-HouseMind-Speaks": "1"}

    async def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        try:
            async with self._session.request(
                method,
                self._base + path,
                json=payload,
                headers=self._headers,
                timeout=aiohttp.ClientTimeout(total=25),
            ) as response:
                if response.status != 200:
                    raise HouseMindError(f"HouseMind answered {response.status}")
                return await response.json()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HouseMindError(str(err)) from err

    async def state(self, fallback_done: str | None = None) -> dict[str, Any]:
        """The state, telling HouseMind when the watchdog gave everything back (B-204)."""
        path = f"state?fallback_done={quote(fallback_done)}" if fallback_done else "state"
        result = await self._request("GET", path)
        return result if isinstance(result, dict) else {}

    async def action(self, payload: dict[str, Any]) -> dict[str, Any]:
        result = await self._request("POST", "action", payload)
        return result if isinstance(result, dict) else {}

    async def phone(self, user_id: str, name: str) -> aiohttp.ClientWebSocketResponse:
        """A line for one phone (E11.62). Whose it is goes along: Home Assistant knows."""
        try:
            return await self._session.ws_connect(
                self._base + "phone",
                headers={
                    **self._headers,
                    "X-HouseMind-User": user_id,
                    "X-HouseMind-Name": quote(name),
                },
                heartbeat=30,
                timeout=aiohttp.ClientWSTimeout(ws_close=5),
                max_msg_size=4 * 1024 * 1024,
            )
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HouseMindError(str(err)) from err

    async def speak(self, text: str, language: str, voice: str | None) -> AsyncGenerator[bytes]:
        """The sentence in Vesta's Gemini voice, as it comes. ``HouseMindError`` before the
        first sound when there is none now, or halfway when it stopped."""
        try:
            async with self._session.post(
                self._base + "speak",
                json={"text": text, "language": language, "voice": voice},
                headers=self._headers,
                timeout=aiohttp.ClientTimeout(total=120, sock_connect=3, sock_read=8),
            ) as response:
                if response.status != 200:
                    raise HouseMindError(f"HouseMind answered {response.status}")
                async for part in response.content.iter_any():
                    yield part
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HouseMindError(str(err)) from err

    async def for_engine(self, text: str, language: str, engine: str) -> str:
        """What a voice from a cloud may have of this sentence: names stay in the house."""
        try:
            async with asyncio.timeout(3):
                result = await self._request(
                    "POST", "speak", {"text": text, "language": language, "engine": engine}
                )
        except TimeoutError as err:
            raise HouseMindSlow("HouseMind did not answer in time") from err
        return str(result.get("text") or "") if isinstance(result, dict) else ""

    async def converse(
        self,
        text: str,
        language: str,
        conversation_id: str | None,
        user_id: str | None,
        device_id: str | None = None,
    ) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "converse",
            {
                "text": text,
                "language": language,
                "conversation_id": conversation_id,
                "user_id": user_id,
                "device_id": device_id,  # the voice satellite it was said to
            },
        )
        return result if isinstance(result, dict) else {}
