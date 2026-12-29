"""The phone app's line (E11.58 – E11.62, design 179): a phone talks with HouseMind over Home
Assistant, through the integration, and never straight to this App.

To HouseMind a phone is a screen like any other: the same conversation with Vesta, the same
safety gate, the same Logboek. What it may do is a short list – talk, answer, look back, look at
a camera – whatever a phone sends (B-723). What a screen shows in a window becomes a message in
the conversation (``brain/chat.py``), and that is all the app gets.

Somebody can also call her (E11.66, design 181): the same flowing conversation as on a screen
(``server/calling.py``), with its sound in pieces over this line.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
from collections.abc import Coroutine
from contextlib import suppress
from datetime import datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote

from aiohttp import WSCloseCode, WSMsgType, web

from housemind.brain import looking, security
from housemind.brain.chat import QUESTION, Button, Message
from housemind.brain.conversation import KEEP
from housemind.brain.proposals import Answer
from housemind.parts import testing_phone
from housemind.server import views
from housemind.server.bridge import PREFIX, authorised
from housemind.server.calling import Talk
from housemind.server.web import APP_KEY, MAX_PER_SECOND, QUESTIONS, SESSIONS_KEY, Session

if TYPE_CHECKING:
    from housemind.runtime import HouseMind

_LOGGER = logging.getLogger(__name__)

PROTOCOL = 1  # goes up only when an app of before cannot follow any more (B-718)
OLDEST = 1  # the oldest app this HouseMind still talks with
WHO, NAME = "X-HouseMind-User", "X-HouseMind-Name"
MAX_LINES = 30  # phones at once
WAITING = 200  # messages for one phone that does not read them: then it has to come back
SAY_MAX = 500  # as on a screen
SOUND_MAX = 16_000 * 2 * 60  # a minute of what someone says: 16 kHz, 16 bits, one channel
SOUNDS_PER_SECOND = 100  # a minute that was spoken comes at once, in pieces of a second
SOUND_MIN = 16_000 * 2 // 4  # less than a quarter second: nothing was said
UNDO = "undo:"
PLACES_MAX = 20  # per line
VOICE = "voice"
VOICE_SECOND = 24_000 * 2  # of her voice: 24 kHz, 16 bits, one channel
VOICE_PIECE = VOICE_SECOND // 2  # at once, so messages go in between
VOICE_AHEAD_S = 3.0  # what she says goes at most this long before it is heard (B-739)
VOICE_UNDERWAY = VOICE_SECOND * 3 // 2  # … and at most this much that the phone did not get yet
SPEECH_MAX = 16_000 * 2 * 2  # two seconds of what someone says, in one piece
LATE_S = 10.0  # so much longer than she still talks, the word that it is over waits
RESUME_S = 20.0  # a call whose line fell away can go on within this (B-744)
CALL = ("call", "voice", "quiet", "hush", "hangup", "heard")
WHY = (
    "busy",
    "lost",
    "long",
    "budget",
    "off",
    "elsewhere",
    "away",
)  # it ended and nobody asked it to
AT_ONCE = ("off", "elsewhere", "emergency")  # not even her last words come before these
READS_S = 60.0  # so long the phone may still be reading a warning aloud
PHONES_KEY = web.AppKey("phones", dict[str, "Phone"])


class Line:
    """One phone that is connected. What goes to it waits in a row of its own, so a phone that
    stopped reading never holds up the house."""

    def __init__(self, ws: web.WebSocketResponse, user_id: str) -> None:
        self.ws = ws
        self.user_id = user_id
        self.phone = ""  # which phone of this person
        self.looking = False  # its app is open; not so while a button of a notice is done
        self.got = 0  # up to which change it showed the conversation (B-731)
        self.places = 0  # how often it said where Apple finds it: once in a while, not a stream
        self.sounds: dict[str, bytearray] = {}  # being spoken in now; never kept, gone with it
        self.looks = False  # a picture is on its way
        self._row: asyncio.Queue[dict[str, Any]] = asyncio.Queue(WAITING)
        self._voice = bytearray()  # of her in a call, not sent yet
        self._then: list[dict[str, Any]] = []  # what comes after that: the call is over
        self._call = ""  # the number the phone gave that call
        self._sent = self._got = 0  # bytes of her voice in it: sent, and there
        self._turn = 0  # goes up when she is hushed: what still waits of before, is left out
        self._counts = 0  # … and when the phone counts anew
        self._limit: asyncio.TimerHandle | None = None  # her last words do not wait for ever
        self._sent_until = 0.0  # so long she talks with what was sent (event loop time)
        self._speaks: asyncio.TimerHandle | None = None  # the next piece of it
        self._ends = False
        self._writer = asyncio.create_task(self._write(), name="housemind-phone")

    def send(self, message: dict[str, Any]) -> None:
        if self._ends or self._writer.done():
            raise ConnectionError("this phone is gone")
        try:
            self._row.put_nowait(message)
        except asyncio.QueueFull:
            self._writer.cancel()
            raise ConnectionError("this phone does not read") from None

    def voice(self, pcm: bytes, call: str) -> None:
        """Her voice in a call. It comes faster than it is heard: what waits, waits here, and
        never holds up a message (B-739)."""
        self.on_call(call)
        self._voice += pcm
        if self._speaks is None:
            self._speak()

    def on_call(self, call: str) -> None:
        """Which call it is now. Nothing of another one is heard in it."""
        if call != self._call:
            self.hush()
            self._call = call
            self.again()

    def again(self) -> None:
        """A new call, or the same one over a new line: the phone counts anew."""
        self._counts += 1
        self._sent = self._got = 0

    def heard(self, call: str, there: int) -> None:
        """The phone says how much of her voice it got: the next may go (B-739)."""
        if call == self._call and self._got < there <= self._sent:
            self._got = there
            if self._speaks is None:
                self._speak()

    @property
    def still_talks(self) -> float:
        """For how many seconds she is still heard, with what waits and what was sent."""
        ahead = self._sent_until - asyncio.get_running_loop().time()
        underway = (self._sent - self._got) / VOICE_SECOND
        return max(0.0, ahead, underway) + len(self._voice) / VOICE_SECOND

    def after_voice(self, message: dict[str, Any]) -> None:
        """The last word of a call does not pass what she still says."""
        if self._voice:
            self._then.append(message)
            if self._limit is None:  # a phone that does not say what it got hears this too
                loop = asyncio.get_running_loop()
                self._limit = loop.call_later(self.still_talks + LATE_S, self.hush)
        else:
            self.send(message)

    def _speak(self) -> None:
        self._speaks = None
        loop = asyncio.get_running_loop()
        if not self._voice or self._ends or self._writer.done():
            return
        if self._sent - self._got >= VOICE_UNDERWAY:
            return  # a slow connection: on with it when the phone got what is under way
        ahead = self._sent_until - loop.time()
        if ahead <= VOICE_AHEAD_S:
            part = bytes(self._voice[:VOICE_PIECE])
            del self._voice[:VOICE_PIECE]
            self._sent += len(part)
            self._sent_until = max(self._sent_until, loop.time()) + len(part) / VOICE_SECOND
            pcm = base64.b64encode(part).decode()
            with suppress(ConnectionError):
                ours = (self._turn, self._counts, len(part))  # not for the phone
                self.send({"type": VOICE, "n": self._call, "pcm": pcm, "ours": ours})
                if not self._voice:
                    self._last_words()
            ahead = VOICE_AHEAD_S  # the next one after what is in the row by now
        self._speaks = loop.call_later(max(0.0, ahead - VOICE_AHEAD_S), self._speak)

    def _last_words(self) -> None:
        then, self._then = self._then, []
        if self._limit is not None:
            self._limit.cancel()
            self._limit = None
        for message in then:
            self.send(message)

    def hush(self) -> None:
        """What she was still going to say is not heard any more."""
        self._voice.clear()
        self._turn += 1
        self._sent_until = 0.0
        if self._speaks is not None:
            self._speaks.cancel()
            self._speaks = None
        with suppress(ConnectionError):
            self._last_words()

    def close(self) -> None:
        """After what is still on its way to it."""
        self._ends = True
        with suppress(asyncio.QueueFull):
            self._row.put_nowait({})

    async def _write(self) -> None:
        try:
            while not self.ws.closed and (message := await self._row.get()):
                turn, counts, size = message.pop("ours", (self._turn, 0, 0))
                if turn != self._turn:  # hushed while it waited
                    self._sent -= size if counts == self._counts else 0
                    continue
                await self.ws.send_json(message)
        except (ConnectionError, RuntimeError):
            pass  # it went away; what it missed, it asks when it is back
        finally:
            if not self.ws.closed:
                await self.ws.close(code=WSCloseCode.TRY_AGAIN_LATER)

    def gone(self) -> None:
        for timer in (self._speaks, self._limit):
            if timer is not None:
                timer.cancel()
        self._writer.cancel()


class Ring:
    """One call of one phone (E11.66): from the tap to her last word."""

    def __init__(self, line: Line, number: str) -> None:
        self.line = line
        self.number = number  # the phone gave it
        self.phone = line.phone
        self.began: datetime | None = None  # since when they talk
        self.away: datetime | None = None  # since when its line is gone: it may come back
        self.heard_until = 0.0  # over, but what was sent is still heard (event loop time)
        self.unheard: list[str] = []  # what she said while its line was away
        self.knows = ""  # her open question, when they heard it before that
        self.warnings: list[str] = []  # what is wrong at home, that this phone has to say


class _NoScreen:
    """There is no screen: what is said goes to the conversation, phone or no phone. Only the
    sound of a call goes to the phone that called."""

    closed = False
    phone: Phone

    async def send_json(self, message: dict[str, Any]) -> None: ...
    async def send_bytes(self, data: bytes) -> None:
        self.phone.sounds(data)

    async def close(self, **_: Any) -> None: ...


class Phone(Session):
    """Someone's conversation in the app: one per person, however many phones they have. It
    counts as a screen while one of those is connected, and stays as long as a conversation does
    after that: whoever locks the phone for a moment can still say yes."""

    by_herself = False  # what Vesta says of her own accord comes as a notice, once (E11.60)
    shows = None  # who calls has the phone at an ear, or in a pocket

    def __init__(self, app: web.Application, user_id: str, name: str | None) -> None:
        nowhere = _NoScreen()
        nowhere.phone = self
        super().__init__(app, nowhere, user_id, name)  # type: ignore[arg-type]
        self.trusted_local = False  # only who Home Assistant says is an administrator
        self.chat = self.hm.chat
        self._state: dict[str, Any] = {}
        self._doing: set[asyncio.Task[None]] = set()
        self._tapped: set[int] = set()  # messages whose button is being done now
        self._taps: dict[str, asyncio.Future[bool]] = {}  # … by the number the phone gave it
        self._busy = 0  # how many things someone said that she still works on
        self._asked_on: Line | None = None  # the phone of what she answers now
        self._ring: Ring | None = None  # who calls her now
        self._was: Ring | None = None  # … and the one before, for as long as that is heard
        self._picks_up = asyncio.Lock()  # one call after the other
        self._picking: Ring | None = None
        self._resumes: asyncio.TimerHandle | None = None  # until then it can still go on
        self._opening: Ring | None = None  # whom her first words are for
        self._ended_why: dict[str, str] = {}  # calls that are over, and why
        self._forgotten = False  # nothing is written about them any more (E15.6)

    def _channel(self) -> str:
        return "phone"

    def stop(self) -> None:
        for task in [*self._doing]:
            task.cancel()

    def _beside(self, doing: Coroutine[Any, Any, Any]) -> None:
        task = asyncio.create_task(doing, name="housemind-phone-do")
        self._doing.add(task)
        task.add_done_callback(self._ended)

    # -- from HouseMind, as messages ----------------------------------------------------------

    async def push(self) -> None:
        """Of the whole picture a phone gets one thing: how the house is, in a sentence."""
        await self.refresh()
        state = await self.state()
        if state != self._state:
            self._state = state
            self.chat.tell(self.user_id, {"type": "state", **state})
        if self.calling.active and not state["call"]:
            self.calling.hear(b"")  # not agreed any more: that ends it at once (E15.12)

    async def state(self) -> dict[str, Any]:
        viewer = self.viewer or await self.refresh()
        line = await views.status_line(self.hm, self.lang)
        orb = self.hm.orb_state(thinking=False, admin=viewer.is_admin, level=viewer.level)
        cameras = [{"id": key, "name": name} for key, (_, name) in self.cameras().items()]
        ring = security.rings_for(self.hm, self.user_id, self.lang, viewer.is_admin)
        return {
            "line": line,
            "orb": orb,
            "name": self.hm.vesta_name(self.lang),
            "cameras": cameras,
            "call": self.calling.allowed(),
            **({"ring": ring} if ring is not None else {}),  # somebody at the door (E11.67)
        }

    # -- the cameras (E11.61) -----------------------------------------------------------------

    def cameras(self) -> dict[str, tuple[str, str]]:
        """Which cameras this person may look at now, and what each is called."""
        if self.viewer is None:
            return {}
        may = looking.may_see(self.hm, self.viewer.is_admin)
        return {c.key: (c.entity_id, c.name) for c in may}

    async def _look(self, line: Line, key: Any) -> None:
        """One picture; the app asks for the next when it has this one, so a slow connection is
        never behind, and each time it is seen anew whether this person may."""
        if line.looks:
            return  # the one before it first
        line.looks = True
        try:
            await self.refresh()
            camera = self.cameras().get(key) if isinstance(key, str) else None
            picture = await self.hm.ha.camera_picture(camera[0]) if camera is not None else None
        finally:
            line.looks = False
        message = {"type": "picture", "camera": key}
        if picture is not None:
            message["jpeg"] = base64.b64encode(picture).decode()
        with suppress(ConnectionError):
            line.send(message)

    def _open_camera(self, key: str) -> None:
        """Asked for: the picture opens at once, on the phone where it was asked (B-754)."""
        line = self._asked_on or (self._ring.line if self._ring is not None else None)
        if line is not None and line in self.chat.lines and line.looking:
            with suppress(ConnectionError):
                line.send({"type": "show", "camera": key})

    async def toast(self, *_: Any) -> None:
        """What HouseMind did is in the Logboek; the conversation is about what is said."""

    async def send(self, message: dict[str, Any]) -> None:
        if self._forgotten:
            return
        kind = message.get("type")
        if kind == "say":
            self._said(message)
        elif kind == "partial":
            self.chat.tell(self.user_id, {"type": "writing", "text": message["text"]})
        elif kind == "saved" and message.get("problem"):
            self.chat.add(self.user_id, str(message["text"]), tone="note")
        elif kind == "live":
            self._call_is(str(message["state"]), str(message.get("reason") or ""))

    def _said(self, message: dict[str, Any]) -> None:
        """What she says, with her question's buttons under it. One question at a time: the
        buttons of the one before go."""
        asks = any(message.get(k) for k in QUESTIONS)
        asked = self.talking.asked
        self.chat.one_question(self.user_id, asked.key if asked is not None and not asks else None)
        buttons, tag = [], ""
        if asks and asked is not None:
            tag = QUESTION + asked.key
            buttons = [Button(f"{tag}:{a}", label) for a, label in self._labels(asked).items()]
        if undo := message.get("undo"):
            ids = ",".join(str(int(n)) for n in undo)
            buttons.append(Button(UNDO + ids, self.hm.languages.text(self.lang, "ui.undo")))
        camera = str(message.get("camera") or "")
        number = self.chat.add(
            self.user_id, str(message["text"]), buttons=buttons, tag=tag, camera=camera
        )
        if camera:
            self._open_camera(camera)
        push = self.chat.push
        if push is not None and push.reaches(self.user_id) and not self.calling.active:
            # Whoever put the phone away meanwhile, gets her answer as a notice (E11.65).
            push.soon(push.notice(number, self.hm.vesta_name(self.lang)))

    async def _offer_ask(self, viewer: views.Viewer) -> None:
        """Her questions come as messages of their own, by the rules for a phone."""

    async def voice_of_answer(self, text: str, asks: bool = False) -> None:
        """She is heard in a call only; in the conversation she is read."""

    def _tap_choices(self, viewer: views.Viewer) -> tuple[str, ...]:
        """Not what opens a window of HouseMind: the app has none."""
        return tuple(c for c in super()._tap_choices(viewer) if c in ("status", "todo"))

    # -- a call (E11.66, design 181) ----------------------------------------------------------

    @property
    def can_talk(self) -> bool:
        return True

    def there(self) -> bool:
        return self._ring is not None and self._ring is self._picking

    def spoke(self, words: str) -> None:
        if not self._forgotten:
            self.chat.said(self.user_id, words)

    def unheard(self, text: str, talk: Talk) -> None:
        if self._ring is not None and talk.owner is self._ring:
            self._ring.unheard.append(text)

    def behind(self) -> float:
        # Not less than what never arrived, however long ago it should have been heard: a line
        # may be dead without anybody knowing.
        talk, ring = self.calling.talk, self._ring
        if talk is None or ring is None or not (left := ring.line.still_talks):
            return 0.0
        return max(0.0, left - talk.call.ends_in)

    def still_there(self) -> bool:
        return self._opening is None or self._opening is self._ring

    def sounds(self, pcm: bytes) -> None:
        if self._ring is not None and self._ring.away is None:
            self._ring.line.voice(pcm, self._ring.number)

    def on_call(self, line: Line, data: dict[str, Any]) -> None:
        """What a phone says about a call; only the phone that called has a say in it."""
        kind, number, ring = data["type"], _which_call(data), self._ring
        if kind == "call":
            self._rings(line, number, data.get("again") is True)
        elif kind == "heard":
            if isinstance(there := data.get("bytes"), int):
                line.heard(number, there)
        elif ring is None or ring.number != number or ring.phone != line.phone:
            return  # of a call that is over
        elif kind == "hangup":
            ring.line.hush()
            self._over(ring)
        elif line is not ring.line:
            return
        elif kind == "voice":
            with suppress(binascii.Error, ValueError, TypeError):
                pcm = base64.b64decode(data.get("pcm") or "", validate=True)
                self.calling.hear(pcm[: min(len(pcm), SPEECH_MAX) & ~1])
        elif kind == "quiet":
            self.calling.quiet()
        elif kind == "hush":
            self._beside(self.calling.hush())

    def _rings(self, line: Line, number: str, again: bool) -> None:
        """Somebody calls her. What is known of it, is known at once: whatever comes after this,
        such as that they hang up, is about this call."""
        ring, was = self._ring, self._was
        mine = (number, line.phone)
        on = again and ring is not None and (ring.number, ring.phone) == mine
        if again and not on and (ring is not None or number in self._ended_why):
            # It was over before the phone knew; perhaps for something it never heard, because
            # its line was dead already.
            old = Ring(line, number)
            if was is not None and was.warnings and (was.number, was.phone) == mine:
                self._warn(old, was.warnings)
            else:
                self._word(old, "over", self._ended_why.get(number, "elsewhere"))
            return
        if not on:
            if ring is not None and ring.line is not line:
                self._ends(ring, "elsewhere")  # one conversation at a time
            elif ring is not None:
                self._over(ring)
            ring = self._ring = Ring(line, number)
        assert ring is not None
        if on:
            self._leaves(ring)
        ring.line, ring.away = line, None  # goes on where they were, when it was away (B-744)
        self._stays()
        line.on_call(number)
        line.again()
        if ring.warnings:
            self._warn(ring, ring.warnings)
        else:
            self._beside(self._pick_up(ring, on))

    async def _pick_up(self, ring: Ring, on: bool) -> None:
        """She picks up with what matters now, as after a tap on a screen."""
        async with self._picks_up:
            if self._ring is not ring or ring.away is not None:
                return
            viewer = await self.refresh()
            if not self.calling.allowed():
                self._ends(ring, "off")
                return
            self._picking = ring
            up = await self.calling.pick_up()
            if up and self.calling.talk is not None:
                self.calling.talk.owner = ring
                self.calling.talk.knows(ring.knows)
            if self._ring is not ring or ring.away is not None:
                self._let_go()
                return
            if not up:
                self._ends(ring, "busy")
                return
            ring.began = ring.began or self.hm.clock.now()
        if self.turn.locked():  # still busy with what was asked before
            self._word(ring, "thinking")
        async with self.turn:
            if self._ring is not ring or ring.away is not None:
                return
            if on:
                await self._goes_on(ring)
                return
            self._opening = ring
            try:
                await self._opens(viewer, None)
            finally:
                self._opening = None

    async def _goes_on(self, ring: Ring) -> None:
        """What nobody heard, because the line was away: her answer, and her question."""
        said, ring.unheard = ring.unheard, []
        asked = self.talking.current(self.hm.clock.now())
        talk = self.calling.talk
        if asked is not None and talk is not None and not talk.was_heard():
            if (question := self.calling.plain(asked.text)) not in " ".join(said):
                said.append(question)
        if said:
            await self.calling.tell(" ".join(said))
        else:
            await self.send({"type": "live", "state": "listening"})

    def _leaves(self, ring: Ring) -> None:
        """Its line went away, or was dead for a while: what they heard until now, they know."""
        if (talk := self.calling.talk) is not None and talk.owner is ring:
            ring.knows = talk.question
        self._let_go()

    def _let_go(self) -> None:
        """The line to Google closes; from now on nothing comes over it."""
        if self.calling.talk is not None:
            self._beside(self.calling.talk.let_go())

    def _word(self, ring: Ring, state: str, reason: str = "", **extra: Any) -> None:
        word: dict[str, Any] = {"type": "call", "n": ring.number, "state": state, **extra}
        if reason:
            word["reason"] = reason
            if reason in WHY:
                word["text"] = self.hm.languages.text(self.lang, f"phone.call_over.{reason}")
        with suppress(ConnectionError):
            if state == "over" and reason not in AT_ONCE:
                ring.line.after_voice(word)
            else:
                ring.line.send(word)

    def _call_is(self, state: str, reason: str) -> None:
        """How the conversation is, from ``Calling``."""
        ring = self._ring
        if ring is None or ring.away is not None:
            return
        if state == "over":
            self._ends(ring, reason)
            return
        if state == "hush":
            ring.line.hush()
        self._word(ring, state, reason)

    def _ends(self, ring: Ring, reason: str, **extra: Any) -> None:
        """Not asked for by the phone: it hears why."""
        if reason in AT_ONCE:
            ring.line.hush()
        self._word(ring, "over", reason, **extra)
        loop = asyncio.get_running_loop()
        heard = READS_S if reason == "emergency" else ring.line.still_talks + 1.0
        ring.heard_until = loop.time() + heard
        self._ended_why[ring.number] = reason
        self._over(ring)

    def _stays(self) -> None:
        if self._resumes is not None:
            self._resumes.cancel()
            self._resumes = None

    def _over(self, ring: Ring) -> None:
        """How long it was, as the last word of it in the conversation."""
        if self._ring is not ring:
            return
        self._stays()
        self._ring, self._was = None, ring
        self._ended_why.setdefault(ring.number, "done")
        while len(self._ended_why) > 20:
            del self._ended_why[next(iter(self._ended_why))]
        self._let_go()
        if ring.began is not None and not self._forgotten:
            until = ring.away or self.hm.clock.now()
            seconds = int((until - ring.began).total_seconds())
            long = f"{seconds // 60}:{seconds % 60:02}"
            text = self.hm.languages.text(self.lang, "phone.called", long=long)
            self.chat.add(self.user_id, text, tone="note")

    def line_gone(self, line: Line) -> None:
        """The phone that called went away: it may be back in a moment."""
        ring = self._ring
        if ring is None or line is not ring.line or ring.away is not None:
            return
        self._leaves(ring)
        ring.away = self.hm.clock.now()
        if ring.began is None:
            self._over(ring)  # they never talked
        else:
            loop = asyncio.get_running_loop()
            self._resumes = loop.call_later(RESUME_S, self._stayed_away, ring)

    def _stayed_away(self, ring: Ring) -> None:
        self._ended_why[ring.number] = "away"
        self._over(ring)

    def warn(self, text: str) -> None:
        """Smoke, water, gas or a burglar while somebody is on the phone with her: nothing waits
        for Google any more, and the phone itself says it aloud (B-746)."""
        ring, was = self._ring, self._was
        if ring is None and was is not None:
            # Her last words are still heard, or the warning before this one.
            now = asyncio.get_running_loop().time()
            ring = was if now < was.heard_until else None
        if ring is None:
            return
        ring.warnings.append(text)
        if ring.away is None:  # else it is the first thing they hear when the line is back
            self._warn(ring, [text])

    def _warn(self, ring: Ring, texts: list[str]) -> None:
        self._ends(ring, "emergency", text=" ".join(texts), language=self.lang)

    def stops(self) -> None:
        """HouseMind stops: how long it was is still written."""
        if self._ring is not None:
            self._over(self._ring)

    def forgotten(self) -> None:
        """'Vergeet mij': the call is over, and nothing is said about it any more."""
        self._forgotten = True
        self.stop()
        self.calling.forget()
        if self._ring is not None:
            self._ring.line.hush()
            self._ends(self._ring, "done")

    # -- from the phone -------------------------------------------------------------------

    def soon(self, line: Line, data: dict[str, Any]) -> None:
        """Say, tap or look: in its own time, so the line stays free meanwhile."""
        if data["type"] == "look":
            doing = self._look(line, data.get("camera"))
        else:
            doing = self._do(line, data)
        self._beside(doing)

    def _ended(self, task: asyncio.Task[None]) -> None:
        self._doing.discard(task)
        if not task.cancelled() and (error := task.exception()) is not None:
            _LOGGER.error("Something for a phone failed", exc_info=error)

    async def _do(self, line: Line, data: dict[str, Any]) -> None:
        ok = False
        try:
            ok = await (self._say(line, data) if data["type"] == "say" else self._tap(data))
        except Exception:
            _LOGGER.exception("A phone's %s failed", data.get("type"))
            await self._refuse("ui.went_wrong")
        with suppress(ConnectionError):  # gone: it asks again when it is back
            line.send({"type": "done", "n": data.get("n"), "ok": ok})

    async def _say(self, line: Line, data: dict[str, Any]) -> bool:
        text, client, sound = data.get("text"), data.get("n"), data.get("sound")
        if not isinstance(client, str) or not 8 <= len(client) <= 64:
            return False
        if sound is None and (not isinstance(text, str) or not text.strip() or len(text) > SAY_MAX):
            return False
        # It came twice: done once (B-717). What became of it goes to the phone once more.
        first = self.chat.claim(self.user_id, client)
        if (there := await self.chat.before(self.user_id, client)) is not None:
            self.chat.tell(self.user_id, {"type": "message", "message": there.shown()})
            return True
        if not first:
            return True  # the other one is still being heard
        if sound is not None:
            text = await self._spoken(sound)
            if text is None:
                return True  # it arrived, and she said that she did not catch it
        assert isinstance(text, str)
        number = await self.chat.heard(self.user_id, text.strip(), client)
        self._busy += 1
        try:
            async with self.turn:
                self.chat.tell(self.user_id, {"type": "writing", "text": ""})
                self._asked_on = line
                try:
                    await self._heard(text.strip(), False)
                finally:
                    self._asked_on = None  # what comes after this was said in a call
        except asyncio.CancelledError:
            raise  # HouseMind stops: not done, and the phone will see that (``Chat.load``)
        except Exception:
            self.chat.done(number)
            raise
        finally:
            self._busy -= 1
            if not self._busy:  # on every phone of theirs, also when she had nothing to say
                self.chat.tell(self.user_id, {"type": "writing"})
        self.chat.done(number)
        return True

    def sound(self, line: Line, data: dict[str, Any]) -> None:
        """A message someone speaks comes in pieces; with the last one it is a message."""
        client, part = data.get("n"), data.get("part")
        if not isinstance(client, str) or not 8 <= len(client) <= 64 or not isinstance(part, str):
            return
        if client not in line.sounds and len(line.sounds) >= 3:
            line.sounds.pop(next(iter(line.sounds)))  # one that never ended
        heard = line.sounds.setdefault(client, bytearray())
        try:
            heard.extend(base64.b64decode(part, validate=True))
        except (binascii.Error, ValueError):
            return
        del heard[SOUND_MAX:]
        if data.get("last") is True:
            pcm = bytes(line.sounds.pop(client))
            self.soon(line, {"type": "say", "n": client, "sound": pcm[: len(pcm) & ~1]})

    async def _spoken(self, pcm: bytes) -> str | None:
        """What was said, as text, by Home Assistant's speech recognition (B-83)."""
        heard = await self.hm.hear(pcm, self.lang) if len(pcm) >= SOUND_MIN else None
        if heard and heard.strip():
            return heard.strip()[:SAY_MAX]
        said = self.hm.vesta_says(self.lang, "not_heard", self.user_id)
        self.chat.add(self.user_id, said, tone="note")
        return None

    async def _tap(self, data: dict[str, Any]) -> bool:
        number, wanted = data.get("message"), data.get("button")
        client = str(data.get("n") or "")[:64]
        if client and not self.chat.claim(self.user_id, f"tap:{client}"):
            # It came twice, after a line that fell away: done once, and what came of the first
            # one is the answer (B-717).
            going = self._taps.get(client)
            return True if going is None else await asyncio.shield(going)
        if not isinstance(number, int) or not isinstance(wanted, str) or number in self._tapped:
            return False
        done: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._taps[client] = done
        ok = False
        try:
            ok = await self._tap_once(number, wanted)
            return ok
        finally:
            done.set_result(ok)
            self._taps.pop(client, None)

    async def _tap_once(self, number: int, wanted: str) -> bool:
        self._tapped.add(number)  # once is enough, however often it is tapped
        try:
            message = await self.chat.one(self.user_id, number)
            if message is None:
                return False
            # Only a button that is still under it, not one a phone made up.
            label = next((b.label for b in message.buttons if b.id == wanted and wanted), None)
            if label is None:
                await self._too_late(message, "phone.over")
                return False
            if not wanted.startswith((QUESTION, UNDO)):
                # An answer to a warning does not wait until an AI is done with something else.
                return await self._tap_notice(message, wanted, label)
            async with self.turn:
                if wanted.startswith(QUESTION):
                    return await self._tap_question(message, wanted, label)
                await self.chat.picked(message, label)
                ids = [int(n) for n in wanted.removeprefix(UNDO).split(",")]
                return await self.on_undo({"ids": ids})
        finally:
            self._tapped.discard(number)

    async def _too_late(self, message: Message, key: str) -> None:
        await self.chat.over(message)
        self.chat.add(self.user_id, self.hm.languages.text(self.lang, key), tone="note")

    async def _tap_question(self, message: Message, wanted: str, label: str) -> bool:
        asked = self.talking.current(self.hm.clock.now())
        if asked is None or not wanted.startswith(f"{QUESTION}{asked.key}:"):
            await self._too_late(message, "phone.over")  # it was about something of before
            return False
        await self.chat.picked(message, label)
        await self._chosen(
            asked, wanted.removeprefix(f"{QUESTION}{asked.key}:"), False, None, False
        )
        return True

    async def _tap_notice(self, message: Message, wanted: str, label: str) -> bool:
        """A button under what HouseMind told or asked by itself: the same answer as on the
        screen, from this person."""
        assert self.hm.router is not None
        payload = self.hm.router.signer.verify(wanted)
        if payload is None:
            return False
        notice, _, code = payload.partition("|")
        row = await self.hm.db.fetchone(
            "SELECT topic FROM notifications WHERE id = ? AND resolved_at IS NULL", (int(notice),)
        )
        if row is None:
            await self._too_late(message, "notify.already_answered")
            return False
        topic = str(row["topic"])
        if topic.startswith("proposal:") and code in {a.value for a in Answer}:
            proposal = int(topic.partition(":")[2])
            done = await self._answer_proposal(proposal, Answer(code), True, key=f"p{proposal}")
        else:
            done = await self.on_notification({"id": int(notice), "action": code})
        if done:
            await self.chat.picked(message, label)
            if topic.startswith(testing_phone.TOPIC):  # of Test het huis (E17.15)
                said = self.hm.languages.text(self.lang, "test.phone.tapped")
                self.chat.add(self.user_id, said, tone="note")
        return done


async def _welcome(phone: Phone, line: Line, data: dict[str, Any]) -> bool:
    """The first thing a phone says: which app, in what language, and what it has already."""
    chat = phone.chat
    language, protocol = data.get("language"), data.get("protocol")
    if isinstance(language, str) and len(language) <= 16:
        phone.browser_language = language
    await phone.refresh()
    if not isinstance(protocol, int) or protocol < OLDEST:
        text = phone.hm.languages.text(phone.lang, "phone.app_too_old")
        line.send({"type": "old", "text": text})
        return False
    line.phone = _which(data)
    await chat.came_by(phone.user_id, line.phone)
    _about_the_phone(phone, line, data)
    await phone.push()  # the others of this person hear it too, when the house changed meanwhile
    rev = data.get("rev")
    known = rev if isinstance(rev, int) and rev > 0 else 0
    state = await phone.state()
    first, last = await chat.kept(phone.user_id)
    fresh = known == 0 or known > last  # nothing yet, or another HouseMind than before
    messages, more = await chat.missed(phone.user_id, 0 if fresh else known)
    chat.lines.add(line)  # nothing waits since, so what comes from now on is not missed
    line.looking = data.get("looking") is not False
    line.send(
        {
            "type": "welcome",
            "protocol": PROTOCOL,
            "person": phone.viewer.name if phone.viewer and phone.viewer.name else "",
            "fresh": fresh,  # what the phone still had goes
            "first": first,  # … and what is older than this too: it is not kept any longer
            "messages": [m.shown() for m in messages],
            "more": more,
            **state,
        }
    )
    while more and not fresh:  # it was away for long: the rest, in pages
        messages, more = await chat.missed(phone.user_id, messages[-1].rev)
        line.send({"type": "missed", "messages": [m.shown() for m in messages], "more": more})
    return True


def _about_the_phone(phone: Phone, line: Line, data: dict[str, Any]) -> None:
    """Where Apple finds this phone, or that it may not show notices (E11.65). An app that does
    not know that yet, says nothing about it."""
    push = phone.chat.push
    if push is not None and "push" in data and line.places < PLACES_MAX:
        line.places += 1
        push.tells(phone.user_id, line.phone, data["push"])


def _which_call(data: dict[str, Any]) -> str:
    """The number a phone gave a call: what is still under way of the one before, is not heard."""
    return str(data.get("n") or "")[:64]


def _which(data: dict[str, Any]) -> str:
    """Which phone of this person: a number the app made for itself."""
    phone = data.get("phone")
    return phone if isinstance(phone, str) and len(phone) <= 64 else ""


async def _read(phone: Phone, line: Line, ws: web.WebSocketResponse) -> None:
    window, counts, welcome = 0.0, [0, 0], False
    async for part in ws:
        if part.type is not WSMsgType.TEXT:
            continue
        try:
            data = json.loads(part.data)
        except json.JSONDecodeError:
            continue
        kind = data.get("type") if isinstance(data, dict) else None
        now = asyncio.get_running_loop().time()
        if now - window >= 1:
            window, counts = now, [0, 0]
        spoken = kind in ("sound", VOICE)
        counts[spoken] += 1
        if counts[spoken] > (SOUNDS_PER_SECOND if spoken else MAX_PER_SECOND):
            # A person taps a few times a second; more is a script. It hears that this one did
            # not arrive.
            if kind in ("say", "tap"):
                line.send({"type": "done", "n": data.get("n"), "ok": False})
            continue
        if kind == "hello":
            welcome = await _welcome(phone, line, data)
        elif not welcome:
            continue  # nothing before it said who it is
        elif kind in ("say", "tap"):
            phone.soon(line, {**data, "sound": None})
        elif kind == "look":
            phone.soon(line, data)
        elif kind == "sound":
            phone.sound(line, data)
        elif kind in CALL:
            phone.on_call(line, data)
        elif kind == "older":
            before = data.get("before")
            if isinstance(before, int) and before > 0:
                messages, more = await phone.chat.older(phone.user_id, before)
                shown = [m.shown() for m in messages]
                line.send({"type": "older", "messages": shown, "more": more})
        elif kind == "got":  # it showed the conversation up to here
            rev = data.get("rev")
            if isinstance(rev, int) and rev > line.got:
                line.got = rev
                if phone.chat.push is not None:
                    phone.chat.push.got(phone.user_id, line.phone, rev)
        elif kind == "looking":
            line.looking = data.get("on") is True
        elif kind == "push":
            _about_the_phone(phone, line, data)
        elif kind == "bye":  # signed out on this phone
            await phone.chat.signed_out(phone.user_id, _which(data))
            return


async def line(request: web.Request) -> web.WebSocketResponse:
    """One phone, brought by the integration: Home Assistant knows who it is."""
    hm = request.app[APP_KEY]
    if not await authorised(request, hm):
        raise web.HTTPUnauthorized(text="wrong or missing secret")
    user_id = request.headers.get(WHO, "")
    users = {u.id: u for u in await hm.ha.users() if u.is_active and not u.system_generated}
    if user_id not in users:
        raise web.HTTPForbidden(text="not a person here")
    if len(hm.chat.lines) >= MAX_LINES:
        raise web.HTTPServiceUnavailable(text="too many phones")
    ws = web.WebSocketResponse(heartbeat=30, max_msg_size=64 * 1024)
    await ws.prepare(request)
    phones, sessions = request.app[PHONES_KEY], request.app[SESSIONS_KEY]
    phone = phones.get(user_id)
    if phone is None:
        name = unquote(request.headers.get(NAME, "")) or users[user_id].name
        phone = phones[user_id] = Phone(request.app, user_id, name)
    sessions.add(phone)
    this = Line(ws, user_id)
    try:
        await _read(phone, this, ws)
    except ConnectionError:
        pass  # it went away in the middle of something
    finally:
        hm.chat.lines.discard(this)
        this.gone()
        phone.line_gone(this)
        if not ws.closed:
            await ws.close()
        if not _connected(hm, user_id):
            sessions.discard(phone)  # no screen any more: nothing is worked out for it
            asyncio.get_running_loop().call_later(
                KEEP.total_seconds(), _retire, hm, phones, user_id, phone
            )
    return ws


def _connected(hm: HouseMind, user_id: str) -> bool:
    return any(one.user_id == user_id for one in hm.chat.lines)


def _retire(hm: HouseMind, phones: dict[str, Phone], user_id: str, phone: Phone) -> None:
    """The conversation is over, and no phone is there: what she remembered of it goes."""
    if phones.get(user_id) is phone and not _connected(hm, user_id):
        del phones[user_id]


def routes(app: web.Application) -> None:
    phones: dict[str, Phone] = {}
    app[PHONES_KEY] = phones
    hm = app[APP_KEY]

    def forgotten(user_id: str) -> None:
        phone = phones.pop(user_id, None)
        if phone is not None:
            app[SESSIONS_KEY].discard(phone)
            phone.forgotten()

    def emergency(user_id: str, text: str) -> None:
        if (phone := phones.get(user_id)) is not None:
            phone.warn(text)

    async def stop(_: web.Application) -> None:
        """HouseMind stops: the phones hear it at once and come back by themselves, as a screen
        does; stopping waits for none of them."""
        for phone in phones.values():
            phone.stop()
            phone.stops()  # after that: what it still has to do, it does
        for one in [*hm.chat.lines]:
            one.close()

    hm.chat.on_forget.append(forgotten)
    hm.chat.on_emergency.append(emergency)
    app.on_shutdown.append(stop)
    app.router.add_get(f"{PREFIX}phone", line)


__all__ = ["OLDEST", "PROTOCOL", "Line", "Phone", "routes"]
