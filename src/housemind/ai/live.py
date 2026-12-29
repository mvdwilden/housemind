"""A flowing conversation with Vesta, through Google Gemini Live (E10.52, E12.21, E15.12).

Google hears what someone says and speaks Vesta's words; it understands nothing for the house and
decides nothing. It passes on the words it heard, HouseMind answers – the same way as a typed
question, through the safety gate – and Google says that answer. Three things keep it that way:

- HouseMind goes by the written words of the resident, not by what Google makes of them: when
  the two differ too much, nothing happens and she asks again;
- nothing Google says is heard before HouseMind answered, and what it says is laid beside that
  answer: as soon as it strays, the sound stops and her reading voice says the answer;
- a sound that is only Vesta's own voice coming back into the microphone is not listened to.

``GeminiLine`` is Google's side, ``Call`` one conversation. A call knows nothing of screens or
of the house: a wall tablet, a browser and later a phone use the same one, through ``Ends``.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import re
import time
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Protocol

import aiohttp

from housemind.ai.voice import SECOND, GeminiVoice, VoiceUnavailable

_LOGGER = logging.getLogger(__name__)

LIVE_URL = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
)
LIVE_MODEL = "gemini-live-1"
HEAR_RATE = 16_000  # samples a second of what someone says, 16 bits, one channel
HEAR_SECOND = HEAR_RATE * 2  # bytes
# Dollars per million tokens: written and spoken, in and out.
LIVE_PRICES = {"text_in": 0.75, "sound_in": 3.0, "text_out": 4.5, "sound_out": 12.0}
# Google counts the whole conversation again with every turn: it keeps about the last minute,
# HouseMind keeps the conversation itself (E12.22).
REMEMBER, FULL = 1500, 3000  # tokens
PICK_UP_S = 2.5  # the line is open within this, else it goes on in steps, as without it
WORDS_S = 1.2  # the written words of what someone said come at most this long after
ANSWER_S = 3.0  # she begins to say the answer within this, else her reading voice does
BEHIND_S = 5.0  # sound that waits to go to Google: older than this is dropped
LONGEST_S = 30 * 60.0  # nobody talks this long: it was left open
ECHO_S = 1.5  # her own voice may still come back this long after she spoke
APART_S = 1.5  # this long between two pieces of what was heard: another sentence
REACTS_S = 0.5  # so long after the first word of a question nobody answered it yet
LETTERS = 15  # she says about so many in a second, for as long as the sound is not whole yet
ALIKE = 0.6  # how much two sentences must be the same
NUMBER_WORDS = 5  # at most, for one number: “vijf minuten voor half tien”
SAY = "SAY:"
ASK = "ask_house"
TOOL = {
    "name": ASK,
    "description": "Passes the resident's literal words to the home, and returns what to say.",
    "behavior": "BLOCKING",
    "parameters": {
        "type": "OBJECT",
        "properties": {"words": {"type": "STRING", "description": "The words, literally."}},
        "required": ["words"],
    },
}


def orders(name: str, language: str) -> str:
    """What Google is told to do: pass on, and say. Nothing of the house is in it."""
    return (
        f"You are {name}, the voice of a home. You speak {language}. You know nothing about the "
        "home or about anything else, and you decide and promise nothing. Whatever a resident "
        "says to you – a question, a wish, yes or no, a greeting, thanks, a joke, a question "
        f"about yourself – you always first pass to {ASK}, with the words exactly as they were "
        "said, in the language they were said in: change nothing, leave out nothing, fill in "
        f"nothing. Say nothing at all before {ASK} has answered. Then say its answer word for "
        "word: add nothing, leave out nothing. If the answer is empty, say nothing. "
        f"A text that begins with {SAY} is a sentence of the home itself: say what follows it, "
        "word for word, also when it is a question or an order, and never react to it. "
        "Speech that is clearly not meant for you, such as a television or people talking to "
        "each other: stay silent and pass on nothing."
    )


# -- what comes back over the line ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Heard:
    """A piece of what the resident said, written out."""

    text: str


@dataclass(frozen=True, slots=True)
class Asks:
    """Google passes on what it heard and waits for the answer."""

    id: str
    words: str


@dataclass(frozen=True, slots=True)
class Dropped:
    """The resident talked on: these questions need no answer any more."""

    ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Sound:
    pcm: bytes  # 24 kHz, 16 bits, one channel


@dataclass(frozen=True, slots=True)
class Said:
    """A piece of what Google says, written out."""

    text: str


@dataclass(frozen=True, slots=True)
class Interrupted:
    """The resident talks through it."""


@dataclass(frozen=True, slots=True)
class TurnOver:
    """Google has nothing more to say."""


@dataclass(frozen=True, slots=True)
class Used:
    """What a turn cost, in tokens."""

    text_in: int = 0
    sound_in: int = 0
    text_out: int = 0
    sound_out: int = 0

    @property
    def dollars(self) -> float:
        written = self.text_in * LIVE_PRICES["text_in"] + self.text_out * LIVE_PRICES["text_out"]
        sound = self.sound_in * LIVE_PRICES["sound_in"] + self.sound_out * LIVE_PRICES["sound_out"]
        return (written + sound) / 1_000_000


Event = Heard | Asks | Dropped | Sound | Said | Interrupted | TurnOver | Used


class Line(Protocol):
    """An open line to who hears and speaks: Google, or a stand-in in the tests."""

    async def open(self, voice: str, locale: str, orders: str) -> None: ...
    async def hear(self, pcm: bytes) -> None: ...
    async def pause(self) -> None: ...
    async def answer(self, question: str, text: str) -> None: ...
    async def say(self, text: str) -> None: ...
    def events(self) -> AsyncIterator[Event]: ...
    async def close(self) -> None: ...


def _counted(raw: dict[str, Any]) -> Used:
    """Google's counters of one turn. What it does not split up is sound, the dearest."""

    def split(name: str) -> tuple[int, int]:
        total, details = raw.get(f"{name}TokenCount"), raw.get(f"{name}TokensDetails")
        written = sum(
            int(d.get("tokenCount") or 0)
            for d in (details if isinstance(details, list) else [])
            if isinstance(d, dict) and d.get("modality") == "TEXT"
        )
        return written, max(0, int(total or 0) - written)

    text_in, sound_in = split("prompt")
    text_out, sound_out = split("response")
    thought = int(raw.get("thoughtsTokenCount") or 0)
    return Used(text_in, sound_in, text_out + thought, sound_out)


class GeminiLine:
    """Google's side. The key goes in a header, never in an address, and is never logged."""

    def __init__(self, key: str, url: str = LIVE_URL) -> None:
        self._key = key
        self._url = url
        self._session: aiohttp.ClientSession | None = None
        self._ws: aiohttp.ClientWebSocketResponse | None = None

    def __repr__(self) -> str:
        return "GeminiLine(…)"

    async def open(self, voice: str, locale: str, orders: str) -> None:
        self._session = aiohttp.ClientSession(headers={"x-goog-api-key": self._key})
        try:
            # A line that fell away does not answer a goodbye: never wait long for that.
            brief = aiohttp.ClientWSTimeout(ws_close=1.0)
            self._ws = await self._session.ws_connect(self._url, max_msg_size=0, timeout=brief)
            await self._ws.send_json({"setup": self._setup(voice, locale, orders)})
            first = await self._ws.receive()
        except aiohttp.WSServerHandshakeError as err:
            await self.close()
            raise VoiceUnavailable(
                {401: "key", 403: "key", 429: "limit"}.get(err.status, "busy")
            ) from err
        except (aiohttp.ClientError, OSError) as err:
            await self.close()
            raise VoiceUnavailable("unreachable") from err
        if first.type not in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
            why = str(first.extra or "").lower()
            await self.close()
            wrong = "api key" in why or "api_key" in why
            raise VoiceUnavailable("key" if wrong else "limit" if "quota" in why else "refused")
        if "setupComplete" not in json.loads(first.data):
            await self.close()
            raise VoiceUnavailable("refused")

    @staticmethod
    def _setup(voice: str, locale: str, orders: str) -> dict[str, Any]:
        return {
            "model": f"models/{LIVE_MODEL}",
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}},
                    "languageCode": locale,
                },
            },
            "systemInstruction": {"parts": [{"text": orders}]},
            "tools": [{"functionDeclarations": [TOOL]}],
            "inputAudioTranscription": {},
            "outputAudioTranscription": {},
            "contextWindowCompression": {
                "slidingWindow": {"targetTokens": str(REMEMBER)},
                "triggerTokens": str(FULL),
            },
        }

    async def _send(self, message: dict[str, Any]) -> None:
        if self._ws is None or self._ws.closed:
            raise VoiceUnavailable("unreachable")
        try:
            await self._ws.send_json(message)
        except (aiohttp.ClientError, OSError) as err:
            raise VoiceUnavailable("unreachable") from err

    async def hear(self, pcm: bytes) -> None:
        sound = base64.b64encode(pcm).decode()
        audio = {"data": sound, "mimeType": f"audio/pcm;rate={HEAR_RATE}"}
        await self._send({"realtimeInput": {"audio": audio}})

    async def pause(self) -> None:
        """Nobody speaks: no sound goes to Google until someone does."""
        await self._send({"realtimeInput": {"audioStreamEnd": True}})

    async def answer(self, question: str, text: str) -> None:
        response = {"id": question, "name": ASK, "response": {"say": text}}
        await self._send({"toolResponse": {"functionResponses": [response]}})

    async def say(self, text: str) -> None:
        await self._send({"realtimeInput": {"text": f"{SAY} {text}"}})

    async def events(self) -> AsyncIterator[Event]:
        assert self._ws is not None
        async for message in self._ws:
            if message.type not in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                return
            try:
                data = json.loads(message.data)
            except ValueError:
                continue
            for event in _read(data if isinstance(data, dict) else {}):
                yield event

    async def close(self) -> None:
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await self._ws.close()
        if self._session is not None:
            await self._session.close()


def _read(data: dict[str, Any]) -> list[Event]:
    """One message of Google as events, in the order they matter."""
    out: list[Event] = []

    def part(of: Any, name: str) -> dict[str, Any]:
        found = of.get(name) if isinstance(of, dict) else None
        return found if isinstance(found, dict) else {}

    content = part(data, "serverContent")
    if text := part(content, "inputTranscription").get("text"):
        out.append(Heard(str(text)))
    if content.get("interrupted"):
        out.append(Interrupted())
    if gone := part(data, "toolCallCancellation").get("ids"):
        out.append(Dropped(tuple(str(i) for i in gone)))
    for call in part(data, "toolCall").get("functionCalls") or []:
        if isinstance(call, dict) and call.get("name") == ASK:
            args = call.get("args") if isinstance(call.get("args"), dict) else {}
            out.append(Asks(str(call.get("id") or ""), str((args or {}).get("words") or "")))
    if text := part(content, "outputTranscription").get("text"):
        out.append(Said(str(text)))
    for piece in part(content, "modelTurn").get("parts") or []:
        if sound := part(piece, "inlineData").get("data"):
            with contextlib.suppress(ValueError):
                out.append(Sound(base64.b64decode(str(sound))))
    if counted := part(data, "usageMetadata"):
        out.append(_counted(counted))
    if content.get("turnComplete"):
        out.append(TurnOver())
    return out


# -- laying two sentences beside each other --------------------------------------------------------


def words_of(text: str) -> list[str]:
    """The words as they sound, without signs and capitals: “Twee-en-twintig!” as in speech."""
    return re.sub(r"[^\w\s]", "", text.casefold().replace("-", " ")).split()


def alike(one: str, other: str) -> float:
    """How much two sentences are the same, 0 – 1: by word, or by letter when only the spaces
    or an ending differ."""
    a, b = words_of(one), words_of(other)
    if not a or not b:
        return 0.0
    by_word = SequenceMatcher(None, a, b, autojunk=False).ratio()
    return max(by_word, SequenceMatcher(None, "".join(a), "".join(b), autojunk=False).ratio())


def understood(heard: str, passed: str, weighty: frozenset[str]) -> bool:
    """May HouseMind go by these words: what was written out and what was passed on are the same
    sentence, and no word that turns it round (on, off, not, yes …) is in only one of them."""
    differ = set(words_of(heard)) ^ set(words_of(passed))
    return alike(heard, passed) >= ALIKE and not differ & weighty


def _beside(spoken: list[str], wanted: list[str]) -> tuple[int, int, int]:
    """How many words are the same and in the same order, and where the last of them is: in what
    was said and in the answer."""
    blocks = SequenceMatcher(None, spoken, wanted, autojunk=False).get_matching_blocks()
    same = [b for b in blocks if b.size]
    if not same:
        return 0, 0, 0
    return sum(b.size for b in same), same[-1].a + same[-1].size, same[-1].b + same[-1].size


def strays(said: str, answer: str) -> bool:
    """Is what Google says something else than the answer, as far as it is? Only once there are
    a few words to go by. A number is said in words – “20,1 °C” as “twintig komma één graden” –
    and those are not counted against it."""
    spoken, wanted = words_of(said), words_of(answer)
    if len(spoken) < 4:
        return False
    begun = wanted[: len(spoken) + 2]
    same, _, _ = _beside(spoken, begun)
    numbers = sum(NUMBER_WORDS for word in begun if any(c.isdigit() for c in word))
    counted = len(spoken) - min(len(spoken) - same, numbers)
    return (
        counted > 0 and same / counted < ALIKE and alike(" ".join(spoken), " ".join(begun)) < ALIKE
    )


def adds(said: str, answer: str) -> bool:
    """Has it said the whole answer, and does it go on with something of its own?"""
    spoken, wanted = words_of(said), words_of(answer)
    same, end, whole = _beside(spoken, wanted)
    return whole == len(wanted) and 2 * same >= len(wanted) and len(spoken) - end >= 3


def is_echo(heard: str, said: str) -> bool:
    """Is what the microphone heard only a piece of what Vesta just said? A single word may as
    well be an answer."""
    back, own = words_of(heard), words_of(said)
    if len(back) < 3 or not own:
        return False
    same = SequenceMatcher(None, back, own, autojunk=False).get_matching_blocks()
    return sum(block.size for block in same) >= 0.8 * len(back)


def _sentences(text: str) -> list[int]:
    """Where each of them begins."""
    return [0, *(m.end() for m in re.finditer(r"[.!?…]\s+", text))]


def about_from(text: str) -> int:
    """Where what her question is about begins: the sentence before it. “Ik kan de lampen boven
    uitdoen. Zal ik dat doen?”"""
    asks = asks_from(text)
    return max((start for start in _sentences(text) if start < asks), default=0)


def asks_from(text: str) -> int:
    """Where the question in what she says begins: her last sentence with a question mark, and
    without one her last sentence."""
    starts = _sentences(text)
    asks = [
        start
        for start, end in zip(starts, [*starts[1:], len(text)], strict=True)
        if "?" in text[start:end]
    ]
    return (asks or starts)[-1]


# -- one conversation ----------------------------------------------------------------------


@dataclass(slots=True)
class Saying:
    """Something she says, and how far that is for who listens. Google sends the sound of it
    faster than it is heard."""

    text: str
    begun: float  # when it was handed over (``time.monotonic``)
    sound: float = 0.0  # seconds of it that came
    until: float = 0.0  # when all of that is heard
    whole: bool = False  # nothing more of it comes
    cut: float | None = None  # somebody talked through it: from then on nothing of it was heard

    def heard(self, at: float) -> float:
        """How much of the text was heard by then, in letters."""
        if self.cut is not None:
            at = min(at, self.cut)
        seconds = max(0.0, self.sound - max(0.0, self.until - at))
        if not seconds:
            return 0.0
        long = self.sound if self.whole else max(self.sound, len(self.text) / LETTERS)
        return seconds / long * len(self.text)


class Ends(Protocol):
    """The other end of a call: a screen, and the house behind it."""

    async def asked(self, words: str | None, at: float) -> str:
        """What a resident said and when they began (``time.monotonic``), or None when it was
        not understood; what she says back, as it may go to Google. Empty: nothing."""

    async def sound(self, pcm: bytes) -> None: ...

    async def hushed(self) -> None:
        """What has not been played yet is not played any more."""

    async def doing(self, what: str) -> None:
        """``thinking`` or ``listening``: what the screen shows."""

    def read(self, text: str) -> AsyncIterator[bytes]:
        """This text in her reading voice."""

    async def used(self, used: Used, sound: int) -> bool:
        """What a turn cost, and how much sound it was; False: the month's amount is used up."""

    async def over(self, reason: str, unsaid: str) -> None:
        """The call ended by itself, and what she still had to say."""

    def behind(self) -> float:
        """How many seconds later than it is reckoned here, she is heard there."""


@dataclass(slots=True)
class Call:
    """One conversation over one line: who may speak, whose words count, and what is heard."""

    line: Line
    ends: Ends
    weighty: frozenset[str] = frozenset()
    began: float = field(default_factory=time.monotonic)
    active: bool = False
    _mic: asyncio.Queue[bytes | None] = field(default_factory=asyncio.Queue)
    _waits: int = 0  # bytes that still have to go to Google
    _tasks: set[asyncio.Task[Any]] = field(default_factory=set)
    _one: asyncio.Lock = field(default_factory=asyncio.Lock)  # one question at a time
    _heard: list[tuple[float, str]] = field(default_factory=list)  # said, not answered yet
    _more: asyncio.Event = field(default_factory=asyncio.Event)
    _asking: int = 0
    _asked_now: bool = False  # Google passed something on in this turn
    _dropped: set[str] = field(default_factory=set)
    _answer: str | None = None  # what Google is saying for HouseMind now
    _said: str = ""
    _sounded: bool = False
    _played: int = 0  # bytes since Google last said what it cost
    _spent: bool = False  # the month's amount is used up: over after this answer
    _cut: bool = False  # the resident talked through this turn
    _aloud: bool = False  # her reading voice says it, which Google does not know
    _fell: bool = False  # it ended by itself
    _own: bool = False  # it spoke without an answer of HouseMind
    _mute: bool = False  # the rest of this turn is not heard
    _last: deque[str] = field(default_factory=lambda: deque(maxlen=3))  # to know her voice by
    _says: deque[Saying] = field(default_factory=lambda: deque(maxlen=12))
    _speaks_until: float = 0.0
    _queue: deque[str] = field(default_factory=deque)
    _reading: asyncio.Task[Any] | None = None
    _late: asyncio.TimerHandle | None = None

    def start(self) -> None:
        self.active = True
        self._begin(self._send_sound())
        self._begin(self._listen())

    def _begin(self, work: Any) -> asyncio.Task[Any]:
        task: asyncio.Task[Any] = asyncio.create_task(work, name="housemind-call")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def hang_up(self) -> None:
        """Over, asked for from this side: nothing more is heard, said or sent. A command that
        was already given is finished; only its answer is not said any more."""
        self.active = False
        self._cancel_late()
        if self._reading is not None:
            self._reading.cancel()
        await self.line.close()
        for task in list(self._tasks):
            if task.get_name() != "housemind-call-asked" and task is not asyncio.current_task():
                task.cancel()

    async def _end(self, reason: str) -> None:
        if not self.active:
            return
        unsaid = " ".join([self._answer or "" if not self._sounded else "", *self._queue]).strip()
        self._fell = True
        self.active = False  # no sound goes out any more; closing the line may take a moment
        try:
            await self.ends.over(reason, unsaid)
        finally:
            await self.hang_up()

    # -- what the resident says ------------------------------------------------------------

    def hear(self, pcm: bytes) -> None:
        """A piece of sound from the microphone. A line that cannot keep up loses the oldest."""
        if not self.active or not pcm:
            return
        while self._waits + len(pcm) > BEHIND_S * HEAR_SECOND and not self._mic.empty():
            self._waits -= len(self._mic.get_nowait() or b"")
        self._waits += len(pcm)
        self._mic.put_nowait(pcm)

    def quiet(self) -> None:
        """Nobody speaks here now: until the next sound nothing goes to Google."""
        if self.active:
            self._mic.put_nowait(None)

    async def _send_sound(self) -> None:
        try:
            while time.monotonic() - self.began < LONGEST_S:
                try:
                    pcm = await asyncio.wait_for(self._mic.get(), 5)
                except TimeoutError:
                    continue
                if not self.active:
                    return
                if pcm is None:
                    await self.line.pause()
                else:
                    self._waits -= len(pcm)
                    await self.line.hear(pcm)
        except VoiceUnavailable:
            await self._end("lost")
            return
        await self._end("long")

    # -- what comes back --------------------------------------------------------------------

    async def _listen(self) -> None:
        try:
            async for event in self.line.events():
                await self._on(event)
                if not self.active:
                    return
        except VoiceUnavailable:
            pass
        except (aiohttp.ClientError, OSError) as err:
            _LOGGER.debug("The line fell away: %s", type(err).__name__)
        except Exception:
            _LOGGER.exception("The conversation failed")
        await self._end("lost")

    async def _on(self, event: Event) -> None:
        match event:
            case Heard(text):
                self._heard.append((time.monotonic(), text))
                self._more.set()
                talks = self._aloud and time.monotonic() < self._speaks_until
                if talks and not self._is_echo(self._sentences()[0][0]):
                    await self._stop_reading()  # you talk through it: she stops
            case Asks(question, words):
                self._asked_now = True
                self._ask(question, words)
            case Dropped(ids):
                self._dropped.update(ids)
            case Said(text):
                await self._on_said(text)
            case Sound(pcm):
                if self._answer is None:
                    self._own = True  # out of itself: nobody hears it
                elif not self._mute:
                    self._sounded = True
                    self._cancel_late()
                    await self._play(pcm)
            case Interrupted():
                self._answer, self._cut = None, True
                self._cancel_late()
                await self._stop_reading()
            case Used():
                sound, self._played = self._played, 0
                if not await self.ends.used(event, sound):
                    self._spent = True  # this answer is still said; then it is over
            case TurnOver():
                await self._on_turn_over()

    async def _play(self, pcm: bytes) -> None:
        now = time.monotonic()
        self._speaks_until = max(now, self._speaks_until) + len(pcm) / SECOND
        if self._says:
            self._says[-1].sound += len(pcm) / SECOND
            self._says[-1].until = self._speaks_until
        self._played += len(pcm)
        await self.ends.sound(pcm)

    async def _on_said(self, text: str) -> None:
        if self._answer is None or self._mute:
            return
        self._said += text
        if strays(self._said, self._answer):
            _LOGGER.info("The voice strayed from the answer: read aloud instead")
            self._mute = True
            self._cut_short()
            await self.ends.hushed()
            self._read_aloud(self._answer)
        elif adds(self._said, self._answer):
            self._mute = True  # what it adds of its own is not heard

    async def _on_turn_over(self) -> None:
        answer, self._answer = self._answer, None
        own, self._own = self._own, False
        asked, self._asked_now = self._asked_now, False
        muted, self._mute = self._mute, False
        cut, self._cut = self._cut, False
        self._cancel_late()
        if answer and self._sounded and self._says and self._reading is None:
            self._says[-1].whole = True
        if answer and not self._sounded and not muted:
            self._read_aloud(answer)  # it stayed silent: she says it all the same
        elif own and not asked and answer is None and self._heard and not self._asking:
            # It answered by itself, unheard: HouseMind answers what was said.
            self._ask(None, self._sentences()[-1][0])
        if self._asking or self._reading is not None:
            return
        if not cut:
            self._heard.clear()
        await self._free()

    async def _free(self) -> None:
        """She said what she had to say, and nobody asked anything meanwhile."""
        if self._spent:
            await self._end("budget")
            return
        if any(self._queue):
            await self._next()  # first what she still has to say, then it may be over
        else:
            await self.ends.doing("listening")

    # -- a question, and its answer -----------------------------------------------------------

    def _ask(self, question: str | None, words: str) -> None:
        self._asking += 1
        self._begin(self._asked(question, words)).set_name("housemind-call-asked")

    async def _asked(self, question: str | None, words: str) -> None:
        """What was passed on goes to HouseMind in the resident's own words, and her answer
        back over the line."""
        text = ""
        try:
            async with self._one:
                heard, at = await self._own_words(words)
                echo = heard is not None and self._is_echo(heard)
                self._heard.clear()
                if self.active and not echo:
                    await self.ends.doing("thinking")
                    text = " ".join((await self.ends.asked(heard, at)).split())
        except Exception:
            _LOGGER.exception("A question in the conversation failed")
        finally:
            self._asking -= 1
        if not self.active:
            if self._fell and text:
                await self.ends.over("lost", text)  # the line fell away while she looked it up
            return
        try:
            if question is None:
                self._queue.appendleft(text)
            elif question not in self._dropped:
                self._expect(text)
                await self.line.answer(question, text)
            if self._answer is None and not self._asking:
                await self._free()
        except VoiceUnavailable:
            await self._end("lost")

    def _sentences(self) -> list[tuple[str, float]]:
        """What was heard since the last answer, and when it began: all of it, then without the
        oldest sentence, and so on – something a television said earlier is no part of what is
        asked now."""
        starts = [0] + [
            at
            for at in range(1, len(self._heard))
            if self._heard[at][0] - self._heard[at - 1][0] > APART_S
        ]
        now = time.monotonic()
        return [
            (
                " ".join("".join(t for _, t in self._heard[at:]).split()),
                self._heard[at][0] if self._heard else now,
            )
            for at in starts
        ]

    async def _own_words(self, passed: str) -> tuple[str | None, float]:
        """What the resident really said: the written words, once they are there and the same
        sentence as was passed on; None when they are not. And when that was."""
        until = time.monotonic() + WORDS_S
        while True:
            for heard, at in self._sentences():
                if understood(heard, passed, self.weighty):
                    return heard, at
            self._more.clear()
            left = until - time.monotonic()
            if left <= 0:
                return None, time.monotonic()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._more.wait(), left)

    def _is_echo(self, heard: str) -> bool:
        if time.monotonic() - self._speaks_until >= ECHO_S:
            return False
        return any(is_echo(heard, said) for said in (*self._last, " ".join(self._last)))

    # -- what she says ----------------------------------------------------------------------------

    @property
    def ends_in(self) -> float:
        """In how many seconds what she said so far was heard; less than 0: so long ago."""
        return self._speaks_until - time.monotonic()

    def heard(
        self, question: str, at: float, since: float, put: str = "", begun: bool = False
    ) -> bool:
        """Had who spoke at that moment heard this question, long enough to answer it? Only what
        she said ``since`` counts: she may have asked the same before. ``put``: the sentence it
        came in, when that has other words than the question as it is written. ``begun``: only
        that she began with the sentence it is in."""
        question, put, at = " ".join(question.split()), " ".join(put.split()), at - REACTS_S
        if begun:
            return any(
                one.heard(at) > 0
                for one in self._says
                if one.begun >= since and question in one.text
            )
        said = [one for one in self._says if one.begun >= since]
        if whole := [one for one in said if question in one.text]:
            return any(one.heard(at) > one.text.rfind(question) for one in whole)
        return any(one.heard(at) > asks_from(one.text) for one in said if one.text == put)

    def unsay(self, text: str) -> None:
        """She says this now: not once more when its turn comes. What waits with it stays."""
        text = " ".join(text.split())
        self._queue = deque(" ".join(said.replace(text, " ").split()) for said in self._queue)

    async def hush(self) -> None:
        """Asked to stop: the rest of what she is saying is not heard."""
        self._mute = self._answer is not None
        self._cancel_late()
        await self._stop_reading()

    async def say(self, text: str) -> None:
        """Something of HouseMind itself, as soon as she is not saying something else."""
        if text.strip() and self.active:
            self._queue.append(" ".join(text.split()))
            try:
                await self._next()
            except VoiceUnavailable:
                await self._end("lost")

    async def _next(self) -> None:
        while self._queue and not self._queue[0]:
            self._queue.popleft()
        if self._queue and self._answer is None and not self._asking and self._reading is None:
            text = self._queue.popleft()
            self._expect(text)
            await self.line.say(text)

    def _expect(self, text: str) -> None:
        self._answer, self._said = text or None, ""
        self._sounded = self._mute = self._aloud = False
        self._cancel_late()
        if text:
            self._last.append(text)
            self._says.append(Saying(text, time.monotonic()))
            loop = asyncio.get_running_loop()
            self._late = loop.call_later(ANSWER_S, self._too_late, text)

    def _cancel_late(self) -> None:
        if self._late is not None:
            self._late.cancel()
            self._late = None

    def _too_late(self, text: str) -> None:
        if self.active and self._answer == text and not self._sounded:
            self._mute = True
            self._read_aloud(text)

    def _read_aloud(self, text: str) -> None:
        self._cut_short()
        self._says.append(Saying(text, time.monotonic()))
        self._aloud = True
        self._reading = self._begin(self._reads(text))

    async def _reads(self, text: str) -> None:
        try:
            async for pcm in self.ends.read(text):
                await self._play(pcm)
            if self._says:
                self._says[-1].whole = True
            self._reading = None
            if not self._asking and self._answer is None:
                await self._free()
        except VoiceUnavailable:
            self._reading, self._answer = None, None
            self._queue.appendleft(text)
            await self._end("lost")

    async def _stop_reading(self) -> None:
        reading, self._reading, self._aloud = self._reading, None, False
        if reading is not None:
            reading.cancel()
        self._cut_short()
        await self.ends.hushed()

    def _cut_short(self) -> None:
        # Quiet from now on – and what was just heard may still be her own voice coming back.
        now, behind = time.monotonic(), self.ends.behind()
        if self._says and self._says[-1].until + behind > now and self._says[-1].cut is None:
            self._says[-1].cut = now - behind
        self._speaks_until = min(self._speaks_until, now)


async def pick_up(voice: GeminiVoice, language: str, name: str, spoken: str) -> Line:
    """An open line in Vesta's own voice, within a few seconds; else ``VoiceUnavailable``, with
    nothing left open. ``spoken``: the language by its name."""
    line, speaker = await voice.line(language)
    try:
        said = orders(name, f"{spoken} ({speaker.locale})")
        await asyncio.wait_for(line.open(speaker.id, speaker.locale, said), PICK_UP_S)
    except TimeoutError as err:
        await line.close()
        raise VoiceUnavailable("slow") from err
    except asyncio.CancelledError:
        await line.close()
        raise
    opened: Line = line
    return opened
