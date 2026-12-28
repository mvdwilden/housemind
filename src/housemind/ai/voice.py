"""Vesta's voice from Google Gemini (E10.50, E10.51, E10.53, E12.22, E15.12).

With a Google key of the administrator and one yes, what Vesta says is read aloud by a Gemini
voice. Only that sentence goes to Google, without the names of people, and Google is asked not to
keep it. HouseMind decides what is said; the voice adds nothing.

She never falls silent: every reason not to use Google – no internet, the month's amount used
up, too slow, a wrong key – is an answer at once (``VoiceUnavailable``), and Home Assistant's
speech entity then takes her ordinary voice. A warning in an emergency never waits for the
internet: its sentences are recorded beforehand and kept in the house.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import logging
import re
import struct
import time
from collections import OrderedDict
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Awaitable,
    Callable,
    Iterable,
    Mapping,
    Sequence,
)
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

import aiohttp

from housemind.ai.keystore import KeyStore
from housemind.ai.privacy import Labels
from housemind.core.clock import Clock
from housemind.memory.database import Database

_LOGGER = logging.getLogger(__name__)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"
KEY = "ai:gemini"  # the same key as for Gemini as the ordinary AI (B-568)
# The same voices in both; the second when the first may not be asked again this minute.
MODELS = ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts")
RATE = 24_000  # samples a second, 16 bits, one channel
SECOND = RATE * 2  # bytes
TOKENS_A_SECOND = 25
# Dollars per million tokens of sound, from which day.
PRICES: dict[str, tuple[tuple[date, float], ...]] = {
    MODELS[0]: ((date(2027, 1, 1), 18.0), (date.min, 9.0)),
    MODELS[1]: ((date(2027, 1, 1), 12.0), (date.min, 6.0)),
}
BUDGET = 10.0  # a month, about ten dollars (E12.22)
WARN_AT = 0.8
START_S = 2.5  # the first sound within this, else her ordinary voice says it
FILL_S = 0.5  # … and then at most this long until a second of it is ready (B-615)
STALL_S = 5.0  # it had started, and nothing came any more
WHOLE_S = 60.0  # a sentence that takes longer than this is given up
LONGEST = 1500  # characters
KEEP_TAKES, KEEP_BYTES = 40, 12_000_000  # what was just said, to say it again
REST = timedelta(seconds=60)  # after "too many requests"
RECORD_EVERY_S = 8.0  # recording beforehand leaves room for what she says now
URGENT_FOR = timedelta(minutes=10)
TROUBLE_FOR = timedelta(hours=1)  # a wrong or free key is tried again after this
VOICES_FOR = timedelta(days=7)
SETTING, VOICES_SETTING, TROUBLE_SETTING = "gemini_voice", "gemini_voices", "gemini_trouble"
_KEY_SHAPE = re.compile(r"[A-Za-z0-9._-]{30,300}")
_THE = "de|het|the|der|die|das|dem|den|im|la|le|les|in|en|dans"  # before the name of a room
_ENDS = re.compile(r"(?<=[.!?…])\s+")


class VoiceUnavailable(Exception):
    """Google's voice cannot say this now; ``reason`` is why."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Speaker:
    """One of Google's voices."""

    id: str
    locale: str
    gender: str = ""  # female, male or ""
    pitch: str = ""  # high, medium, low or ""
    assistant: bool = False  # made as the voice of an assistant


@dataclass(slots=True)
class VoiceConfig:
    enabled: bool = False
    voice: str | None = None  # None: the recommended one
    monthly_budget: float = BUDGET
    consent_at: str | None = None
    consent_by: str | None = None
    # A flowing conversation too (E10.52): then what someone says goes to Google, which asks a yes
    # of its own (E15.12).
    talk: bool = False
    talk_at: str | None = None
    talk_by: str | None = None
    # First names aloud (E10.51): in sound a name cannot be put back, so Google has to get it.
    # Again a yes of its own (E15.12).
    names: bool = False
    names_at: str | None = None
    names_by: str | None = None

    @classmethod
    def from_dict(cls, raw: Any) -> VoiceConfig:
        known = raw if isinstance(raw, dict) else {}
        return cls(**{k: v for k, v in known.items() if k in cls.__dataclass_fields__})


def key_like(text: str) -> bool:
    """Does it look like a Google key? What does not – a password pasted by mistake – is never
    sent anywhere."""
    return bool(_KEY_SHAPE.fullmatch(text))


def in_order(voices: Iterable[Speaker]) -> list[Speaker]:
    """The recommended voice first: a woman's voice made for an assistant, then the other
    women's voices, then the men's; "2" before "10"."""

    def rank(v: Speaker) -> tuple[Any, ...]:
        number = re.sub(r"\d+", lambda m: m.group().zfill(4), v.id)
        return (v.gender != "female", not v.assistant, number)

    return sorted(voices, key=rank)


def sentences(text: str) -> list[str]:
    return [s for s in (part.strip() for part in _ENDS.split(text)) if s]


def wav_header(length: int | None = None) -> bytes:
    """The start of a WAV file; without a length for sound that is still coming."""
    size = 0xFFFFFFFF if length is None else length
    whole = 0xFFFFFFFF if length is None else length + 36
    return (
        b"RIFF"
        + struct.pack("<I", whole)
        + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, RATE, SECOND, 2, 16)
        + b"data"
        + struct.pack("<I", size)
    )


def _in_place(pattern: str, word: str, text: str) -> str:
    """``word`` for what the pattern finds, after what its first group keeps."""
    return re.sub(pattern, lambda m: (m.group(1) if m.re.groups else "") + word, text)


def without_names(
    text: str,
    labels: Labels,
    someone: str,
    someones: str,
    rooms: Mapping[str, str],
    also: Iterable[str] = (),
    first: bool = False,
) -> str:
    """The sentence as Google gets it (E10.51): no names of people. In the name of a room or a
    device the person's part is left out ("Slaapkamer Sophie" – "Slaapkamer"), called to someone
    it goes ("Goedemorgen, Sophie"), and elsewhere it is ``someone``, or ``someones``.
    ``rooms``: what to say for a room that has only a person's name ("de Sophie"). ``also``:
    the names of who HouseMind talks to, as they are written here. ``first``: an administrator
    said yes to first names, so those go along; a surname never does (E15.12)."""
    parts = [p for n in also for p in labels.called(n)]
    people = list(dict.fromkeys([*(n for n, _ in labels.people if n.strip()), *parts]))
    if first:
        text, said_aloud = _first_only(text, people)
        people = [n for n in people if n.casefold() not in said_aloud]
    people.sort(key=len, reverse=True)  # "Sophie de Vries" before "Sophie"
    if not people:
        return text

    def matcher(name: str) -> re.Pattern[str]:
        flags = 0 if name.casefold() in labels.vocabulary else re.IGNORECASE
        return re.compile(rf"(?<!\w){re.escape(name)}(['’]?s|['’])?(?!\w)", flags)

    before = text
    patterns = [matcher(name) for name in people]
    # The names of rooms and devices with a person in them, the longest first.
    for name, _label in labels.personal:
        if len(name.split()) < 2 or name.casefold() in {p.casefold() for p in people}:
            continue
        bare = name
        for pattern in patterns:
            bare = pattern.sub(" ", bare)
        if bare == name:
            continue
        bare = re.sub(r"(?i)^\W+|\W+$", "", re.sub(r"\s+", " ", bare))
        # "Kamer van Tom", "Chambre de Tom": the small word goes too.
        bare = re.sub(r"(?i)\s+(?:van|von|vom|de|du|d|of|des|der)$", "", bare).strip()
        text = _in_place(
            rf"(?i)(?<!\w){re.escape(name)}(?!\w)", bare or rooms.get(name) or someone, text
        )
    for name, word in rooms.items():
        if any(p.fullmatch(name) for p in patterns):
            the = rf"(?i)(?<!\w)((?:{_THE})\s+){re.escape(name)}(?!\w)"
            text = _in_place(the, word, text)
    # "de slaapkamer van Sophie", as Vesta says it with more than one: the room itself is enough.
    said_as = {w.casefold() for name, role in rooms.items() for w in f"{name} {role}".split()}
    said_as -= {n.casefold() for n in people}
    whose = "|".join(re.escape(w) for w in sorted(said_as, key=len, reverse=True) if len(w) > 2)
    of = r"(?:van\s+|von\s+|of\s+|de\s+|d['’])"
    for name, pattern in zip(people, patterns, strict=True):
        said = re.escape(name)
        flags = pattern.flags & re.IGNORECASE
        if whose:
            text = _in_place(rf"(?i)(?<!\w)({whose})\s+{of}{said}(?!\w)", "", text)
        text = re.sub(rf",\s*{said}(?=\s*(?:[.,!?…]|$))", "", text, flags=flags)
        text = re.sub(rf"(?:(?<=^)|(?<=[.!?…]\s)){said},\s*", "", text, flags=flags)
        text = pattern.sub(lambda m: someones if m.group(1) else someone, text)
    if text == before:
        return text
    # Two parts of one name next to each other: said once.
    text = re.sub(rf"(?<!\w){re.escape(someone)}(?:\s+{re.escape(someone)})+", someone, text)
    return " ".join(s[:1].upper() + s[1:] for s in sentences(text))


def _first_only(text: str, people: Iterable[str]) -> tuple[str, set[str]]:
    """The sentence with first names only – "Anna van der Berg" is "Anna" –, and those names."""
    firsts: set[str] = set()
    whole = [n for n in people if len(n.split()) > 1]
    for name in sorted(whole, key=len, reverse=True):
        first = name.split()[0]
        firsts.add(first.casefold())
        text = re.sub(rf"(?i)(?<!\w){re.escape(name)}(?!\w)", lambda m, f=first: f, text)  # type: ignore[misc]
    parts = {p.casefold() for n in whole for p in n.split()[1:]}
    # A name on its own is a first name, unless it is the surname of somebody.
    return text, firsts | ({n.casefold() for n in people if len(n.split()) == 1} - parts)


class Talker(Protocol):
    """What speaks: Google, or a stand-in in the tests."""

    def speak(self, text: str, voice: str, model: str) -> AsyncGenerator[bytes | int]: ...
    async def voices(self, locale: str) -> list[Speaker]: ...
    async def close(self) -> None: ...


class GeminiTalker:
    """Google's side. The key goes in a header, never in an address, and is never logged."""

    def __init__(self, key: str, base_url: str = GEMINI_URL) -> None:
        self._key = key
        self._base = base_url.rstrip("/")
        self._session: aiohttp.ClientSession | None = None

    def __repr__(self) -> str:
        return "GeminiTalker(…)"

    def _client(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                headers={"x-goog-api-key": self._key},
                # Kept open for a while: the next sentence starts sooner.
                connector=aiohttp.TCPConnector(keepalive_timeout=300),
                timeout=aiohttp.ClientTimeout(total=WHOLE_S, connect=5),
            )
        return self._session

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()

    async def _refused(self, response: aiohttp.ClientResponse) -> VoiceUnavailable:
        said = (await response.text())[:4000]
        if response.status == 429:
            # The only place Google says that a key is a free one.
            return VoiceUnavailable("free" if re.search(r"(?i)free[ _-]?tier", said) else "limit")
        if "API_KEY_INVALID" in said or response.status in (401, 403):
            return VoiceUnavailable("key")
        if response.status == 400:
            return VoiceUnavailable("refused")  # this sentence or voice, not the key
        return VoiceUnavailable("busy")

    async def speak(self, text: str, voice: str, model: str) -> AsyncGenerator[bytes | int]:
        """The sound as it comes, and at the end how many tokens it was."""
        body = {
            "model": model,
            "store": False,  # Google keeps no copy of the conversation (E15.12)
            "input": [{"type": "user_input", "content": [{"type": "text", "text": text}]}],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": voice}]},
            "stream": True,
        }
        try:
            async with self._client().post(f"{self._base}/interactions", json=body) as response:
                if response.status != 200:
                    raise await self._refused(response)
                async for line in _lines(response.content):
                    if not line.startswith(b"data:"):
                        continue
                    try:
                        event = json.loads(line[5:])
                    except ValueError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    if event.get("event_type") == "error":
                        raise VoiceUnavailable("busy")
                    delta = event.get("delta")
                    if isinstance(delta, dict) and delta.get("type") == "audio":
                        yield base64.b64decode(str(delta.get("data") or ""))
                    if event.get("event_type") == "interaction.completed":
                        done = event.get("interaction")
                        used = done.get("usage") if isinstance(done, dict) else None
                        tokens = used.get("total_output_tokens") if isinstance(used, dict) else None
                        if isinstance(tokens, int):
                            yield tokens
        except TimeoutError as err:
            raise VoiceUnavailable("slow") from err
        except (aiohttp.ClientError, OSError, ValueError) as err:
            _LOGGER.debug("Google's voice cannot be reached: %s", type(err).__name__)
            raise VoiceUnavailable("unreachable") from err

    async def voices(self, locale: str) -> list[Speaker]:
        """The voices Google has for a language and country; a free look, nothing is sent."""
        try:
            async with self._client().get(
                f"{self._base}/voices",
                params={"language_code": locale, "page_size": "1000"},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as response:
                if response.status != 200:
                    raise await self._refused(response)
                found = await response.json(content_type=None)
        except TimeoutError as err:
            raise VoiceUnavailable("slow") from err
        except (aiohttp.ClientError, OSError, ValueError) as err:
            raise VoiceUnavailable("unreachable") from err
        raw = found.get("voices") if isinstance(found, dict) else None
        return [
            Speaker(
                str(v["id"])[:80],
                locale,
                str(v.get("gender") or "")[:12],
                str(v.get("pitch") or "")[:12],
                "digital assistant" in str(v.get("persona") or "").lower(),
            )
            for v in raw or []
            if isinstance(v, dict) and v.get("id")
        ]


async def _lines(stream: aiohttp.StreamReader) -> AsyncIterator[bytes]:
    """Whole lines, however long: a piece of sound in one line is longer than aiohttp's own
    reading of a line allows."""
    rest = b""
    async for piece in stream.iter_any():
        *whole, rest = (rest + piece).split(b"\n")
        for line in whole:
            yield line.strip()
    if rest:
        yield rest.strip()


class Take:
    """One sentence being said: whoever listens gets it from the beginning, and it is made once
    also when two rooms ask for it."""

    def __init__(self) -> None:
        self.pieces: list[bytes] = []
        self.done = False
        self.reason: str | None = None  # why it stopped, or never began
        self._more = asyncio.Event()

    @property
    def size(self) -> int:
        return sum(len(p) for p in self.pieces)

    def add(self, piece: bytes) -> None:
        if piece:
            self.pieces.append(piece)
            self._more.set()

    def finish(self, reason: str | None = None) -> None:
        self.done, self.reason = True, reason
        self._more.set()

    async def _next(self, at: int, within: float) -> bool:
        """Is there a piece ``at``? Waits for it; False when it is over."""
        until = time.monotonic() + within
        while at >= len(self.pieces):
            if self.done:
                if self.reason is not None:
                    raise VoiceUnavailable(self.reason)
                return False
            self._more.clear()
            left = until - time.monotonic()
            if left <= 0:
                raise VoiceUnavailable("slow")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._more.wait(), left)
        return True

    async def started(self, within: float) -> None:
        if not await self._next(0, within):
            raise VoiceUnavailable("refused")  # it said nothing at all

    async def filled(self, enough: int, within: float) -> None:
        """A little ahead before it begins, so a slow stretch is not heard as a stutter (B-615).
        A sentence that is whole already, or not ready in time, begins with what there is. One
        that broke off before anybody heard it is no sentence: the ordinary voice says it."""
        until = time.monotonic() + within
        while not self.done and self.size < enough and (left := until - time.monotonic()) > 0:
            self._more.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._more.wait(), left)
        if self.done and self.reason is not None:
            raise VoiceUnavailable(self.reason)

    @property
    def length(self) -> int | None:
        """How many bytes, once all of it is there."""
        return self.size if self.done and self.reason is None else None

    async def sound(self) -> AsyncIterator[bytes]:
        at = 0
        while await self._next(at, STALL_S):
            yield self.pieces[at]
            at += 1


@dataclass(slots=True)
class GeminiVoice:
    db: Database
    keys: KeyStore
    clock: Clock
    folder: Path  # the recorded sentences for an emergency
    make: Callable[[str], Talker] = GeminiTalker
    config: VoiceConfig = field(default_factory=VoiceConfig)
    labels: Callable[[], Labels | None] = Labels  # None: not known yet
    people: Callable[[], Iterable[str]] = tuple  # who HouseMind talks to, by name
    word: Callable[[str, str], str] = field(default=lambda lang, key: "")  # HouseMind's texts
    euro: Callable[[], float] = field(default=lambda: 1.0)  # the house's currency for a euro
    wait: Callable[[float], Awaitable[None]] = asyncio.sleep
    make_line: Callable[[str], Any] | None = None  # a conversation: ai/live.py, or a stand-in
    speakers: dict[str, list[Speaker]] = field(default_factory=dict)  # locale → its voices
    epoch: int = 0  # another key, or another choice: a conversation that is going on ends
    has_key: bool = False  # read once, not with every sentence: the file has to be opened
    trouble: str | None = None  # "key" or "free": Google refuses this key
    trouble_at: datetime | None = None
    _voices_at: dict[str, datetime] = field(default_factory=dict)
    _talker: Talker | None = None
    _takes: OrderedDict[str, Take] = field(default_factory=OrderedDict)
    _work: set[asyncio.Task[None]] = field(default_factory=set)
    _rest: dict[str, datetime] = field(default_factory=dict)  # model → not before
    _urgent: list[tuple[datetime, tuple[str, ...]]] = field(default_factory=list)
    _recording: asyncio.Task[None] | None = None

    # -- configuration and consent ---------------------------------------------------------

    async def load(self) -> None:
        self.has_key = self.keys.has(KEY)
        self.config = VoiceConfig.from_dict(await self.db.get_setting(SETTING))
        kept = await self.db.get_setting(VOICES_SETTING)
        for locale, item in (kept if isinstance(kept, dict) else {}).items():
            with contextlib.suppress(KeyError, TypeError, ValueError):
                self._voices_at[locale] = datetime.fromisoformat(item["at"])
                self.speakers[locale] = [Speaker(**v) for v in item["voices"]]
        trouble = await self.db.get_setting(TROUBLE_SETTING)
        if isinstance(trouble, dict):
            self.trouble = trouble.get("reason")
            self.trouble_at = datetime.fromisoformat(trouble["at"])

    async def configure(
        self, config: VoiceConfig, key: str | None = None, forget: bool = False
    ) -> None:
        """What the administrator chose. A new key, or turning it on, asks for a yes again."""
        await self._stop_recording()  # perhaps in another voice from here on
        if key or forget:
            self.keys.set(KEY, None if forget else key)
            await self.new_key()
        if key or forget or not config.enabled or not self.config.enabled:
            config.consent_at = config.consent_by = None
            config.talk_at = config.talk_by = None
        if not (config.talk and self.config.talk):
            config.talk_at = config.talk_by = None
        self.config = config
        self.epoch += 1
        await self.db.set_setting(SETTING, asdict(config))
        if not self.on:
            await self.quiet()

    async def new_key(self) -> None:
        """The key changed, here or with the ordinary AI: what was wrong with the old one is
        no longer so."""
        self.has_key = self.keys.has(KEY)
        self.epoch += 1
        if self._talker is not None:
            await self._talker.close()
        self._talker = None
        self._rest.clear()
        await self._in_trouble(None)

    async def consent(self, user_id: str | None, yes: bool) -> None:
        """The yes to what was asked: reading aloud, and the conversation and first names when
        those were chosen along with it. A no turns all of it off."""
        self.config.consent_at = self.clock.now().isoformat() if yes else None
        self.config.consent_by = user_id if yes else None
        if not yes:
            self.config.enabled = False
        self._talk(user_id, yes and self.config.talk)
        self._names(user_id, yes and self.config.names)
        await self.db.set_setting(SETTING, asdict(self.config))
        if not yes:
            await self.quiet()

    async def allow_talk(self, user_id: str | None, yes: bool) -> None:
        """The yes or no to a conversation, in a house that has the voice already (E15.12)."""
        self._talk(user_id, yes)
        await self.db.set_setting(SETTING, asdict(self.config))

    def _talk(self, user_id: str | None, yes: bool) -> None:
        self.config.talk = yes
        self.config.talk_at = self.clock.now().isoformat() if yes else None
        self.config.talk_by = user_id if yes else None

    async def allow_names(self, user_id: str | None, yes: bool) -> None:
        """The yes or no to first names in what she says aloud (E15.12)."""
        self._names(user_id, yes)
        await self.db.set_setting(SETTING, asdict(self.config))

    def _names(self, user_id: str | None, yes: bool) -> None:
        self.config.names = yes
        self.config.names_at = self.clock.now().isoformat() if yes else None
        self.config.names_by = user_id if yes else None

    async def forget(self, user_id: str) -> None:
        """“Vergeet mij”: who said yes is not kept, that somebody did is (E15.6)."""
        config = self.config
        if user_id in (config.consent_by, config.talk_by, config.names_by):
            config.consent_by = None if config.consent_by == user_id else config.consent_by
            config.talk_by = None if config.talk_by == user_id else config.talk_by
            config.names_by = None if config.names_by == user_id else config.names_by
            await self.db.set_setting(SETTING, asdict(config))

    @property
    def talks(self) -> bool:
        """May someone's voice go to Google in a conversation: chosen, and with its own yes."""
        return self.on and self.config.talk and self.config.talk_at is not None

    @property
    def says_names(self) -> bool:
        """May a first name go to Google in what she says: chosen, and with its own yes."""
        return self.config.names and self.config.names_at is not None

    @property
    def on(self) -> bool:
        """May Vesta use Google's voice at all: a key, and an administrator's yes."""
        return self.config.enabled and self.config.consent_at is not None and self.has_key

    async def status(self) -> str:
        if not self.config.enabled:
            return "off"
        if not self.has_key:
            return "no_key"
        if self.config.consent_at is None:
            return "needs_consent"
        if self.trouble is not None:
            return self.trouble
        return "budget" if (await self.budget_state())[0] == "empty" else "on"

    async def quiet(self) -> None:
        """Off: nothing goes to Google any more, and what was recorded is gone."""
        await self._stop_recording()
        self._takes.clear()
        await asyncio.to_thread(self._drop, set())

    async def close(self) -> None:
        await self._stop_recording()
        for task in list(self._work):
            task.cancel()
        if self._work:
            await asyncio.wait(self._work, timeout=1)
        if self._talker is not None:
            await self._talker.close()

    async def _in_trouble(self, reason: str | None) -> None:
        if reason is None and self.trouble is None:
            return
        self.trouble, self.trouble_at = reason, self.clock.now() if reason else None
        kept = {"reason": reason, "at": self.clock.now().isoformat()} if reason else None
        await self.db.set_setting(TROUBLE_SETTING, kept)

    def _key(self) -> str:
        key = self.keys.get(KEY)
        if not key or not key_like(key):
            raise VoiceUnavailable("no_key" if not key else "key")
        return key

    def _speaks(self) -> Talker:
        if self._talker is None:
            self._talker = self.make(self._key())
        return self._talker

    # -- which voices there are ------------------------------------------------------------

    async def look(self, locales: Sequence[str]) -> list[Speaker]:
        """Google's voices for the first of these that has any, the recommended one first;
        kept a week. Here a wrong key shows first."""
        now = self.clock.now()
        for locale in dict.fromkeys(locales):
            at = self._voices_at.get(locale)
            if at is not None and now - at < VOICES_FOR:
                if self.speakers.get(locale):
                    return self.speakers[locale]
                continue
            try:
                self._not_refused()
                found = in_order(await self._speaks().voices(locale))
            except VoiceUnavailable as why:
                if why.reason in ("key", "free") and self.trouble is None:
                    await self._in_trouble(why.reason)
                if self.speakers.get(locale):
                    return self.speakers[locale]  # what was there before
                raise
            if self.trouble == "key":
                await self._in_trouble(None)
            self.speakers[locale], self._voices_at[locale] = found, now
            await self.db.set_setting(
                VOICES_SETTING,
                {
                    name: {
                        "at": self._voices_at[name].isoformat(),
                        "voices": [asdict(v) for v in voices],
                    }
                    for name, voices in self.speakers.items()
                    if name in self._voices_at
                },
            )
            if found:
                return found
        return []

    def speaker(self, locales: Sequence[str], wanted: str | None = None) -> Speaker | None:
        """Vesta's voice in one of these languages: the chosen one when it speaks it, else the
        recommended one – of the same kind as the chosen one."""
        voices = next((v for name in locales if (v := self.speakers.get(name))), [])
        chosen = self.config.voice
        for choice in (wanted, chosen):
            mine = next((v for v in voices if v.id == choice), None)
            if mine is not None or not voices:
                return mine
        other = next((v for all_ in self.speakers.values() for v in all_ if v.id == chosen), None)
        if other is not None and other.gender:
            return next((v for v in voices if v.gender == other.gender), voices[0])
        return voices[0]

    # -- the month's amount (E12.22) -------------------------------------------------------

    def _cost(self, model: str, tokens: int) -> float:
        today = self.clock.now().date()
        price = next(p for since, p in PRICES[model] if today >= since)
        return tokens * price / 1_000_000 * self.euro()

    async def _used(self, model: str, size: int, tokens: int | None) -> None:
        seconds = size / SECOND
        await self._spent(seconds, self._cost(model, tokens or round(seconds * TOKENS_A_SECOND)))

    async def talked(self, seconds: float, dollars: float) -> bool:
        """One turn of a conversation, by Google's counters; whether there may be another."""
        await self._spent(seconds, dollars * self.euro())
        return (await self.budget_state())[0] != "empty"

    async def _spent(self, seconds: float, cost: float) -> None:
        await self.db.execute(
            "INSERT INTO voice_use(day, sentences, seconds, cost) VALUES(?,1,?,?) "
            "ON CONFLICT(day) DO UPDATE SET sentences = sentences + 1, "
            "seconds = seconds + excluded.seconds, cost = cost + excluded.cost",
            (self.clock.now().date().isoformat(), seconds, cost),
        )

    async def spent(self) -> float:
        first = self.clock.now().date().replace(day=1).isoformat()
        row = await self.db.fetchone(
            "SELECT coalesce(sum(cost), 0) AS spent FROM voice_use WHERE day >= ?", (first,)
        )
        return float(row["spent"]) if row else 0.0

    async def budget_state(self) -> tuple[str, float, float]:
        spent, budget = await self.spent(), max(0.0, self.config.monthly_budget)
        if spent >= budget:
            return "empty", spent, budget
        return ("warn" if spent >= WARN_AT * budget else "ok"), spent, budget

    # -- a conversation (E10.52): the line itself is ai/live.py ------------------------------

    async def line(self, language: str) -> tuple[Any, Speaker]:
        """A line to talk over, not open yet, and who speaks; else ``VoiceUnavailable``."""
        if not self.talks or self.make_line is None:
            raise VoiceUnavailable("off")
        await self._may()
        speaker = self._speaker_for(language, None)
        if speaker is None:
            raise VoiceUnavailable("no_voice")
        return self.make_line(self._key()), speaker

    # -- reading aloud (E10.51) ------------------------------------------------------------

    def plain(self, text: str, language: str, first: bool | None = None) -> str:
        """What Google gets of a sentence: without names of people, or with first names only
        after an administrator's yes to those (E15.12). ``first``: that yes for another voice
        from a cloud (E10.12)."""
        lang = language.split("-")[0].lower()
        labels = self.labels()
        if labels is None:
            raise VoiceUnavailable("starting")
        rooms = {
            name: self.word(lang, f"ui.knowledge.room.{label.rsplit('_', 1)[0]}").lower()
            for label, name in labels.area_names.items()
        }
        return without_names(
            " ".join(text.split()),
            labels,
            self.word(lang, "say.someone"),
            self.word(lang, "say.someones"),
            rooms,
            self.people(),
            self.says_names if first is None else first,
        )

    async def say(self, text: str, language: str, voice: str | None = None) -> Take:
        """This text in Google's voice, begun and all; else ``VoiceUnavailable`` at once."""
        if not self.on:
            raise VoiceUnavailable("off")
        core = self._urgent_core(text)  # recorded in Vesta's own voice, whichever was asked
        speaker = self._speaker_for(language, voice if core is None else None)
        if speaker is None:
            raise VoiceUnavailable("no_voice")
        if len(text) > LONGEST:
            raise VoiceUnavailable("too_long")
        if core is not None:
            return await self._recorded(text, core, speaker)
        said = self.plain(text, language)
        if not said:
            raise VoiceUnavailable("refused")
        name = _name(speaker, said)
        take = self._takes.get(name)
        if take is None or take.reason is not None:
            await self._may()
            take = self._takes.get(name)  # another room may have asked for it meanwhile
        if take is None or take.reason is not None:
            take = self._takes[name] = Take()
            self._start(self._make(take, said, speaker))
        self._takes.move_to_end(name)
        self._trim()
        await take.started(START_S)
        await take.filled(SECOND, FILL_S)
        return take

    async def sample(self, text: str, voice: str) -> bytes:
        """A voice to listen to in Huisinstellingen: a fixed sentence, nothing of the house."""
        if not self.on:
            raise VoiceUnavailable("off")
        await self._may()
        take = Take()
        await self._ask(self._speaks(), take, text, voice, MODELS[0])
        sound = b"".join(take.pieces)
        if not sound:
            raise VoiceUnavailable("refused")
        return wav_header(len(sound)) + sound

    def _speaker_for(self, language: str, voice: str | None) -> Speaker | None:
        lang = language.split("-")[0].lower()
        locales = [language, *(n for n in self.speakers if n.split("-")[0].lower() == lang)]
        return self.speaker(locales, voice)

    async def _may(self) -> None:
        """Nothing goes to Google when the amount is used up or it refuses the key."""
        self._not_refused()
        if (await self.budget_state())[0] == "empty":
            raise VoiceUnavailable("budget")

    def _not_refused(self) -> None:
        """A key Google refused is tried again after an hour, not with every sentence."""
        if self.trouble is not None and self.trouble_at is not None:
            if self.clock.now() - self.trouble_at < TROUBLE_FOR:
                raise VoiceUnavailable(self.trouble)

    def _start(self, work: Any) -> None:
        task: asyncio.Task[None] = asyncio.create_task(work, name="housemind-voice")
        self._work.add(task)
        task.add_done_callback(self._work.discard)

    def _trim(self) -> None:
        size = sum(t.size for t in self._takes.values())
        for name in list(self._takes)[:-1]:
            if len(self._takes) <= KEEP_TAKES and size <= KEEP_BYTES:
                return
            if self._takes[name].done:
                size -= self._takes.pop(name).size

    async def _ask(self, talker: Talker, take: Take, text: str, voice: str, model: str) -> None:
        """One sentence from one model; what came of it counts, also when it stopped halfway."""
        tokens: int | None = None
        try:
            async with contextlib.aclosing(talker.speak(text, voice, model)) as sound:
                async for piece in sound:
                    if isinstance(piece, int):
                        tokens = piece
                    else:
                        take.add(piece)
        finally:
            if take.size:
                await self._used(model, take.size, tokens)

    async def _make(self, take: Take, text: str, speaker: Speaker) -> None:
        """The sentence from Google. It goes on when nobody waits any more: the next time it is
        said, it is there."""
        reason = "limit"
        try:
            for model in MODELS:
                now = self.clock.now()
                if self._rest.get(model, now) > now:
                    continue
                try:
                    await self._ask(self._speaks(), take, text, speaker.id, model)
                except VoiceUnavailable as why:
                    reason = why.reason
                    if reason == "limit":
                        self._rest[model] = now + REST
                    if reason in ("key", "free"):
                        await self._in_trouble(reason)
                    if take.pieces or reason in ("key", "free", "no_key"):
                        break
                    continue
                if take.pieces:
                    await self._in_trouble(None)
                    take.finish()
                    return
                reason = "refused"
        except Exception:
            _LOGGER.exception("Google's voice failed")
            reason = "busy"
        finally:
            if not take.done:
                take.finish(reason)

    # -- an emergency (E10.53): recorded beforehand -----------------------------------------

    def urgent(self, core: str) -> None:
        """A warning that is said now and in the next minutes: from what was recorded, never
        over the internet. ``core``: what must be said whatever else is left out."""
        now = self.clock.now()
        parts = tuple(sentences(" ".join(core.split())))
        self._urgent = [(at, c) for at, c in self._urgent if now - at < URGENT_FOR and c != parts]
        self._urgent.append((now, parts))

    def keep_urgent(self, text: str) -> None:
        """This is said in an emergency: unless its core is known already, all of it is."""
        if self.on and self._urgent_core(text) is None:
            self.urgent(text)

    def is_urgent(self, text: str) -> bool:
        """Is this a warning that goes out now: heard at once, whatever else is being said."""
        return self._urgent_core(text) is not None

    def _urgent_core(self, text: str) -> tuple[str, ...] | None:
        now = self.clock.now()
        said = set(sentences(" ".join(text.split())))
        for at, core in reversed(self._urgent):
            if core and now - at < URGENT_FOR and said.issuperset(core):
                return core
        return None

    async def _recorded(self, text: str, core: tuple[str, ...], speaker: Speaker) -> Take:
        """The recorded sentences of a warning, one after the other. A sentence that is not
        there is left out; when one of the core is missing, her ordinary voice says it all."""
        found = []
        for sentence in sentences(" ".join(text.split())):
            sound = await asyncio.to_thread(self._read, speaker, sentence)
            if sound is None and sentence in core:
                raise VoiceUnavailable("not_recorded")
            if sound is not None:
                found.append(sound)
        take = Take()
        for sound in found:
            take.add(sound)
            take.add(bytes(SECOND // 5))  # a breath between two sentences
        take.finish()
        return take

    def _path(self, speaker: Speaker, sentence: str) -> Path:
        return self.folder / f"{_name(speaker, sentence)}.pcm"

    def _read(self, speaker: Speaker, sentence: str) -> bytes | None:
        try:
            return self._path(speaker, sentence).read_bytes() or None
        except OSError:
            return None

    def _drop(self, keep: set[str]) -> None:
        with contextlib.suppress(OSError):
            for path in self.folder.glob("*.pcm"):
                if path.name not in keep:
                    path.unlink(missing_ok=True)

    def record(self, lines: Iterable[str], language: str) -> None:
        """Have these sentences recorded, a few a minute, and remove what is no longer needed:
        a room, the language or the voice changed."""
        speaker = self._speaker_for(language, None)
        if not self.on or speaker is None:
            return
        if self._recording is not None and not self._recording.done():
            return  # the next look, a quarter of an hour later, sees what changed since
        wanted = sorted({s for line in lines for s in sentences(" ".join(line.split()))})
        self._recording = asyncio.create_task(
            self._record(wanted, language, speaker), name="housemind-voice-record"
        )

    async def _stop_recording(self) -> None:
        task, self._recording = self._recording, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.wait({task}, timeout=1)

    async def _record(self, wanted: list[str], language: str, speaker: Speaker) -> None:
        paths = {s: self._path(speaker, s) for s in wanted}
        try:
            await asyncio.to_thread(self.folder.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(self._drop, {p.name for p in paths.values()})
            for sentence, path in paths.items():
                # A warning says exactly which room: one with a person's name in it is not
                # recorded while that name stays in the house. Her ordinary voice says it.
                if path.is_file() or self.plain(sentence, language) != sentence:
                    continue
                await self._may()
                take = Take()
                await self._make(take, sentence, speaker)
                if take.reason == "limit":
                    await self.wait(REST.total_seconds())
                    continue  # this one at the next look
                if take.reason == "refused":
                    continue
                if take.reason is not None:
                    return  # no internet, or Google is busy: at the next look
                await asyncio.to_thread(_keep, path, b"".join(take.pieces))
                await self.wait(RECORD_EVERY_S)
        except VoiceUnavailable:
            return
        except OSError as err:
            _LOGGER.warning("The warnings cannot be kept: %s", type(err).__name__)


def _keep(path: Path, sound: bytes) -> None:
    """In one step: a power cut halfway leaves no half warning."""
    fresh = path.with_suffix(".new")
    fresh.write_bytes(sound)
    fresh.replace(path)


def _name(speaker: Speaker, text: str) -> str:
    return hashlib.sha256(f"{speaker.id}|{text}".encode()).hexdigest()[:40]
