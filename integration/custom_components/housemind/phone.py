"""The phone app of HouseMind (E11.58, E11.62): it signs in to Home Assistant like any app and
gets one line to HouseMind over the connection it already has. No port of its own opens, and who
is on the line is what Home Assistant says, never what the phone says. What goes over it passes
through unread; what someone may do, HouseMind decides."""

from __future__ import annotations

import json
import logging
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .api import HouseMindClient, HouseMindError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
LINES = "phones"  # in hass.data[DOMAIN]: (connection, its number) → the line to HouseMind


def _client(hass: HomeAssistant) -> HouseMindClient | None:
    for entry in hass.config_entries.async_entries(DOMAIN):
        if (found := getattr(entry, "runtime_data", None)) is not None:
            client: HouseMindClient = found.client
            return client
    return None


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/phone"})
@websocket_api.async_response
async def open_line(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """A line to HouseMind for as long as the phone is there; what comes over it are events."""
    number = msg["id"]
    client = _client(hass)
    if client is None:
        connection.send_error(number, "not_set_up", "HouseMind is not set up")
        return
    try:
        line = await client.phone(connection.user.id, connection.user.name or "")
    except HouseMindError as err:
        connection.send_error(number, "not_there", str(err))
        return
    lines = hass.data[DOMAIN].setdefault(LINES, {})
    lines[connection, number] = line

    async def read() -> None:
        try:
            async for part in line:
                if part.type is aiohttp.WSMsgType.TEXT:
                    connection.send_event(number, json.loads(part.data))
        finally:
            lines.pop((connection, number), None)
            await line.close()
        connection.send_event(number, {"type": "gone"})  # HouseMind stopped: the phone tries again

    reading = hass.async_create_background_task(read(), f"{DOMAIN}-phone")

    @callback
    def close() -> None:
        reading.cancel()

    connection.subscriptions[number] = close
    connection.send_result(number)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/phone/send",
        vol.Required("line"): int,
        vol.Required("message"): dict,
    }
)
@websocket_api.async_response
async def send(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    line = hass.data[DOMAIN].get(LINES, {}).get((connection, msg["line"]))
    if line is None or line.closed:
        connection.send_error(msg["id"], "no_line", "Open a line first")
        return
    try:
        await line.send_json(msg["message"])
    except (ConnectionError, aiohttp.ClientError) as err:
        connection.send_error(msg["id"], "no_line", str(err))
        return
    connection.send_result(msg["id"])


@callback
def register(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, open_line)
    websocket_api.async_register_command(hass, send)
