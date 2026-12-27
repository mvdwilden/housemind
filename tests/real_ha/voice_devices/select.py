"""Three speech devices with Home Assistant's own list of assistants – the class every brand
uses, so the test sees what Home Assistant itself does when an assistant gets another name."""

from __future__ import annotations

from typing import Any

from homeassistant.components.assist_pipeline.select import AssistPipelineSelect


class SpeechDevice(AssistPipelineSelect):
    def __init__(self, hass: Any, room: str) -> None:
        super().__init__(hass, "voice_devices", room)
        self._attr_name = f"Speech {room}"


async def async_setup_platform(
    hass: Any, config: Any, async_add_entities: Any, discovery_info: Any = None
) -> None:
    async_add_entities([SpeechDevice(hass, room) for room in ("kitchen", "hall", "bedroom")])
