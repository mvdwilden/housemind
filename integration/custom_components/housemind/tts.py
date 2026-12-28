"""Vesta's own voice for every speaker in Home Assistant (E10.50, E10.51, E10.53).

It is there while the HouseMind App has a Gemini voice for her, and gone when that is turned
off. The App makes the sound; this only passes it on as it comes. When the App has none now –
no internet, the month's amount used up, too slow – another speech engine in Home Assistant
says the sentence, the one the App named for that: her ordinary voice first. So she never
falls silent.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncGenerator
from typing import Any

from homeassistant.components import tts
from homeassistant.components.tts import TextToSpeechEntity, TTSAudioResponse, Voice
from homeassistant.components.tts.entity import TTSAudioRequest
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HouseMindConfigEntry
from .api import HouseMindError, HouseMindSlow
from .entity import HouseMindEntity

_LOGGER = logging.getLogger(__name__)
START_S = 4.0  # the App itself answers within three seconds: with sound, or with why not
RESERVE_S = 4.0  # an engine that takes longer: the next one; the last one gets its time


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HouseMindConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data.coordinator
    there = False

    @callback
    def follow() -> None:
        """The voice was turned on or off in HouseMind."""
        nonlocal there
        if not coordinator.last_update_success or "voice" not in coordinator.data:
            return  # HouseMind is silent, or older: as it is
        if coordinator.data["voice"] and not there:
            there = True
            async_add_entities([HouseMindVoice(entry)])
        elif not coordinator.data["voice"]:
            there = False
            registry = er.async_get(hass)
            known = registry.async_get_entity_id("tts", entry.domain, f"{entry.entry_id}_voice")
            if known is not None:
                registry.async_remove(known)

    follow()
    entry.async_on_unload(coordinator.async_add_listener(follow))


class HouseMindVoice(HouseMindEntity, TextToSpeechEntity):
    def __init__(self, entry: HouseMindConfigEntry) -> None:
        super().__init__(entry.runtime_data.coordinator, "voice")
        self._attr_supported_options = [tts.ATTR_VOICE]
        self._client = entry.runtime_data.client
        # Home Assistant keeps the sound of a sentence. What another engine said must not stay
        # her voice for that sentence, so after that the sentences count as new ones.
        self._take = int(time.time())
        self._follow()

    @property
    def available(self) -> bool:
        return True  # also when HouseMind is silent: then the other engine speaks

    @callback
    def _follow(self) -> None:
        voice = self.coordinator.data.get("voice")
        if not voice:
            return
        self._attr_name = str(voice["name"])
        self._attr_default_language = str(voice["language"])
        self._attr_supported_languages = sorted(voice["voices"])
        self._attr_default_options = {tts.ATTR_VOICE: str(voice["voice"]), "take": self._take}
        self._voices: dict[str, list[dict[str, str]]] = voice["voices"]
        self._reserve: dict[str, list[dict[str, Any]]] = voice["reserve"]

    @callback
    def _handle_coordinator_update(self) -> None:
        self._follow()
        super()._handle_coordinator_update()

    @callback
    def async_get_supported_voices(self, language: str) -> list[Voice] | None:
        return [Voice(v["id"], v["name"]) for v in self._voices.get(language, [])] or None

    async def async_stream_tts_audio(self, request: TTSAudioRequest) -> TTSAudioResponse:
        message = "".join([part async for part in request.message_gen])
        sound = self._client.speak(message, request.language, request.options.get(tts.ATTR_VOICE))
        try:
            async with asyncio.timeout(START_S):
                first = await anext(sound)
        except (HouseMindError, StopAsyncIteration, TimeoutError) as why:
            _LOGGER.debug("Another speech engine speaks for HouseMind: %s", why)
            extension, data = await self._otherwise(message, request.language)
            self._take += 1
            self._follow()

            async def whole() -> AsyncGenerator[bytes]:
                yield data

            return TTSAudioResponse(extension, whole())

        async def as_it_comes() -> AsyncGenerator[bytes]:
            yield first
            try:
                async for part in sound:
                    yield part
            except HouseMindError as err:  # Home Assistant then does not keep half a sentence
                raise HomeAssistantError(f"HouseMind stopped halfway: {err}") from err

        return TTSAudioResponse("wav", as_it_comes())

    async def _otherwise(self, message: str, language: str) -> tuple[str, bytes]:
        """The same sentence from an ordinary engine: the first that gives sound in time."""
        engines = self._reserve.get(language) or next(iter(self._reserve.values()), [])
        last: dict[str, Any] | None = None
        for engine in engines:
            options = {tts.ATTR_VOICE: engine["voice"]} if engine.get("voice") else {}
            said = message
            if engine.get("far"):
                # With HouseMind away this is a sentence of someone's own automation, and it is
                # said as it is. When HouseMind is only slow, another engine goes first.
                try:
                    said = await self._client.for_engine(message, language, engine["engine"])
                except HouseMindSlow:
                    said = ""
                except HouseMindError:
                    pass
                if not said:
                    last = last or engine
                    continue
            try:
                async with asyncio.timeout(None if engine is engines[-1] else RESERVE_S):
                    extension, data = await tts.async_get_media_source_audio(
                        self.hass,
                        tts.generate_media_source_id(
                            self.hass, said, engine["engine"], engine.get("language"), options
                        ),
                    )
            except Exception as err:  # whatever is wrong with it: the next one
                _LOGGER.debug("%s has no sound either: %s", engine["engine"], err)
                continue
            if data:
                return extension, data
        if last is not None:  # rather a name too many than a warning nobody hears
            return await tts.async_get_media_source_audio(
                self.hass,
                tts.generate_media_source_id(
                    self.hass, message, last["engine"], last.get("language"), {}
                ),
            )
        raise HomeAssistantError("No speech engine in Home Assistant could say this")
