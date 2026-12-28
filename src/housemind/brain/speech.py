"""Speaking by itself (E2.7, E10.9, B-32).

HouseMind only speaks in a room where someone is, never while the house sleeps (except in an
emergency), at most a few times a day and at least 15 minutes apart. A shared speaker follows
the calmest level of everyone at home: with someone on Carefree at home, HouseMind says
nothing by itself. A resident without a phone of their own counts as Carefree, except for
what someone at home switched on for themselves: the morning briefing and the bedtime check
(``ASKED``). Those are also kept with their words, for a line in the Logboek. It speaks
through a voice satellite (announce) or a speaker with text to speech – a TV is never used.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from housemind.core.model import HouseModel, State
from housemind.ha.adapter import HomeAssistant, Voice
from housemind.memory.database import Database

PER_DAY = {1: 0, 2: 3, 3: 6, 4: 6}  # B-32; level 4 may choose
GAP = timedelta(minutes=15)
ASKED = ("briefing", "bedtime")  # switched on by someone at home: said, and in the Logboek


def speakers(model: HouseModel, warning: bool = False) -> dict[str, str]:
    """Per room the device to speak through: a voice satellite – a speaker with a microphone,
    so you can answer her (E10.49, B-535). A speaker without one only for the warning in an
    emergency (``warning``)."""
    found: dict[str, tuple[int, str]] = {}
    for entity in sorted(model.entities.values(), key=lambda e: e.entity_id):
        area = model.area_of(entity.entity_id)
        if area is None:
            continue
        if entity.domain == "assist_satellite":
            rank = 0
        elif warning and entity.domain == "media_player" and entity.device_class == "speaker":
            rank = 1
        else:
            continue
        if area.id not in found or rank < found[area.id][0]:
            found[area.id] = (rank, entity.entity_id)
    return {area: entity for area, (_, entity) in found.items()}


def tts_engine(model: HouseModel, states: dict[str, State]) -> str | None:
    """The first speech engine in Home Assistant – not HouseMind's own (E10.50): that one is
    chosen by its settings, and this is what speaks without it."""

    def ordinary(name: str) -> bool:
        entity = model.entities.get(name)
        return name.startswith("tts.") and (entity is None or entity.platform != "housemind")

    engines = sorted(filter(ordinary, model.entities)) or sorted(filter(ordinary, states))
    return engines[0] if engines else None


@dataclass(slots=True)
class Speech:
    db: Database
    ha: HomeAssistant
    devices: dict[str, str] = field(default_factory=dict)  # area → voice satellite
    warn: dict[str, str] = field(default_factory=dict)  # area → also a plain speaker, emergencies
    tts: str | None = None
    voice: Voice | None = None  # Vesta's voice (E10.12); a satellite keeps its own
    # Her voice without Gemini (E10.50), for when HouseMind's own speech entity is not there.
    ordinary: Voice | None = None
    own_ready: Callable[[], bool] = field(default=lambda: False)
    # What the engine of this device gets of a sentence: a voice from a cloud no names (E10.12).
    # None: it cannot be said there now.
    aloud: Callable[[str, str, Voice | None], str | None] = field(default=lambda text, _d, _v: text)

    def warning(self) -> dict[str, str]:
        """Where an emergency's warning is spoken: every voice satellite, and a plain speaker
        in a room without one (E10.49)."""
        return {**self.warn, **self.devices}

    def can(self, area_id: str | None, kind: str = "") -> bool:
        devices = self.warning() if kind == "emergency" else self.devices
        if area_id is None or area_id not in devices:
            return False
        device = devices[area_id]
        return (
            device.startswith("assist_satellite.") or self.tts is not None or self.voice is not None
        )

    async def allowed(
        self,
        area_id: str | None,
        levels_home: list[int],
        sleeping: bool,
        now: datetime,
        local: datetime,
        per_day_level4: int | None = None,
    ) -> bool:
        """May HouseMind say something by itself here, now (E2.7, E10.9, B-32)?"""
        if not self.can(area_id) or sleeping or not levels_home:
            return False
        calmest = min(levels_home)
        limit = PER_DAY.get(calmest, 0)
        if calmest == 4 and per_day_level4 is not None:
            limit = per_day_level4
        if limit <= 0:
            return False
        start = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(now.tzinfo)
        row = await self.db.fetchone(
            "SELECT count(*) AS n, max(at) AS last FROM spoken "
            "WHERE at >= ? AND kind NOT IN ('emergency', 'greeting')",
            (start.isoformat(),),
        )
        if row is not None and int(row["n"]) >= limit:
            return False
        if row is not None and row["last"]:
            if now - datetime.fromisoformat(str(row["last"])) < GAP:
                return False
        return True

    async def say(
        self, area_id: str, message: str, kind: str, now: datetime, voice: Voice | None = None
    ) -> bool:
        """``voice``: hers in the language of this message, when it is not the house's (B-124).
        An emergency's warning also through a speaker without a microphone (E10.49)."""
        device = (self.warning() if kind == "emergency" else self.devices).get(area_id)
        if device is None:
            return False
        said_with = voice or self.voice
        if said_with is not None and said_with.own and not self.own_ready():
            said_with = self.ordinary
        result = await self._speak(device, message, kind, said_with)
        if not result and said_with is not None and said_with.own:
            result = await self._speak(device, message, kind, self.ordinary)
        if result:
            await self.db.execute(
                "INSERT INTO spoken(at, area_id, kind, text) VALUES(?,?,?,?)",
                (now.isoformat(), area_id, kind, message if kind in ASKED else None),
            )
        return result

    async def _speak(self, device: str, message: str, kind: str, voice: Voice | None) -> bool:
        """In an emergency the whole sentence, whatever the voice: which room it is comes first."""
        said = message if kind == "emergency" else self.aloud(message, device, voice)
        return bool(said) and (await self.ha.speak(device, said or "", self.tts, voice)).ok
