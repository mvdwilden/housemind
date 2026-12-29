"""One screen, or one phone, in a flowing conversation with Vesta (E10.52, E11.66, E12.21,
chapters 170 and 181).

``ai/live.py`` keeps the conversation with Google; here it meets the house and the screen. What
someone says goes the same way as a typed question (``Session._heard``), so her open question,
the safety gate, the Logboek and the AI work as they always do. What she then says aloud goes
back over the line instead of to the speaker of the browser. Sound goes as loose pieces over the
connection the screen already has, both ways.

``Talk`` is one conversation and everything that belongs to it, ``Calling`` which one a screen has
now. A question may still be answered when its conversation is over and the next one has begun:
nothing of the one may end up in the other.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Coroutine, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from housemind.ai.live import Call, Line, Used, about_from, asks_from, pick_up, words_of
from housemind.ai.voice import SECOND, VoiceUnavailable

if TYPE_CHECKING:
    from housemind.brain.conversation import Asked
    from housemind.server.web import Session

_LOGGER = logging.getLogger(__name__)

READS = 25  # letters a second somebody reads
NOT_HEARD = 2  # times in a row nothing usable was heard: the conversation ends
# The words that turn a sentence round, by the lists the language files already have.
WEIGHTY = (
    "orb.words.on",
    "orb.words.off",
    "orb.words.open",
    "orb.words.close",
    "orb.words.stop",
    "orb.words.everywhere",
    "talk.words.yes",
    "talk.words.no",
    "talk.words.not",
)


def which(asked: Asked) -> str:
    """Which question it is: some have the same key every time."""
    return f"{asked.key}: {asked.text}"


class Talk:
    """One conversation, as the other end of its line (``ai.live.Ends``)."""

    def __init__(self, calling: Calling, line: Line, weighty: frozenset[str], epoch: int) -> None:
        self.calling = calling
        self.session = calling.session
        self.call = Call(line, self, weighty)
        self.epoch = epoch  # which key and choices it began with
        self.said: list[str] = []  # what she says to the question she answers now
        self.answers = False  # … while she does
        self._missed = 0
        self._last = False  # after this answer the conversation is over
        self._over = False  # … and the screen knows, or ended it itself
        self._odd = b""  # half a sample, until the other half comes
        self.owner: Any = None  # whose conversation it is, when a screen can have several
        # Her open question in this conversation, and since when it is. A “ja” is an answer to it
        # only from who heard it: not one from before, or from while she still said what comes
        # before it (B-632).
        self._open = ""
        self._since = 0.0
        self._put = ""  # the words she put it in
        self._shown = 0.0  # since when it can be read, on a screen
        self._reads = 0  # … and how many letters stand before it there
        self._again: float | None = None  # who was too quick is asked again, since then
        self._heard = ""  # the question that was heard already

    @property
    def now(self) -> bool:
        """Is this the conversation the screen has now?"""
        return self.calling.talk is self

    def let_go(self) -> Coroutine[Any, Any, None]:
        """Over, asked for from this side: from here on nothing of it is heard, said or told.
        What is returned closes the line."""
        self._over = True
        self.call.active = False
        if self.now:
            self.calling.talk = None
        return self.call.hang_up()

    def _asks(self, said: str = "") -> Asked | None:
        """Her open question, when it is one somebody has to hear before answering it: not what
        she can be asked, which is on the buttons. ``said``: what she says now."""
        asked = self.session.talking.current(self.session.hm.clock.now())
        if asked is None or asked.kind == "choices":
            return None
        if which(asked) != self._open:
            self._open, self._since, self._put = which(asked), time.monotonic(), said
            self._shown, self._reads = self._since, asks_from(asked.text)
            self._again = None
        return asked

    def was_heard(self, at: float | None = None) -> bool:
        """Had who spoke at that moment heard her open question, or read it?"""
        asked = self._asks()
        if asked is None or which(asked) == self._heard:
            return True
        at = time.monotonic() if at is None else at
        text = self.calling.plain(asked.text).strip()
        question = text[asks_from(text) :]
        # Without words to say aloud it is only on the screen.
        reads = self.session.shows if question else 0.0
        heard = (reads is not None and at - self._shown > reads + self._reads / READS) or (
            bool(question) and self.call.heard(question, at - self.behind(), self._since, self._put)
        )
        if heard:
            self._heard = which(asked)
        return heard

    @property
    def question(self) -> str:
        """The open question that was heard until now."""
        asked = self._asks()
        return which(asked) if asked is not None and self.was_heard() else ""

    def knows(self, question: str) -> None:
        """This question was heard, or read, before this conversation began."""
        self._heard = question

    # -- from the line ----------------------------------------------------------------------

    async def asked(self, words: str | None, at: float) -> str:
        s = self.session
        with self.calling.answering():
            async with s.turn:  # never beside a tap or something typed
                self.said, self.answers, before = [], True, ANSWERS.set(self)
                try:
                    await self._answer(words, at)
                finally:
                    self.answers = False
                    ANSWERS.reset(before)
                text = self.calling.plain(" ".join(self.said))
                self._asks(text)
                if text and not (self.now and self.call.active):
                    s.unheard(text, self)
                return text

    async def _answer(self, words: str | None, at: float) -> None:
        s = self.session
        if words is None or not words.strip():
            self._missed += 1
            self._last = self._missed >= NOT_HEARD
            said = s.hm.vesta_says(s.lang, "not_heard", s.user_id)
            await s.say(said, voice=s.hm.vesta_name(s.lang))
            self.said.append(said)
            return
        s.spoke(words)
        if await self._too_soon(words, at):
            return  # said before she had asked it: that is no yes
        if self._goodbye(words):
            self._last = True
            said = s.hm.vesta_says(s.lang, "goodbye", s.user_id)
            await s.say(said, voice=s.hm.vesta_name(s.lang), heard=words)
            self.said.append(said)
            return
        self._missed = 0
        await s.answered(words[:500])
        # Without an AI: twice nothing she knows, a television perhaps (B-634).
        self._last = s.missed >= NOT_HEARD

    async def _too_soon(self, words: str, at: float) -> bool:
        """“Ja” before they heard her question – while HouseMind was still working on what came
        before, while she picked up, or halfway her answer: it cannot answer that. She asks it
        again; who heard her begin is not refused twice."""
        s = self.session
        asked = self._asks()
        found = s.answer_in(words, asked) if asked is not None else None
        # A “nee”, or a question why, does nothing that somebody did not want.
        if asked is None or found is None or found[1] or found[0] in ("no", "why"):
            return False
        text = self.calling.plain(asked.text).strip()
        question, then = text[asks_from(text) :], at - self.behind()
        if self.was_heard(at) or (
            # They heard her begin, said yes, heard her begin again, and say it once more.
            self._again is not None and self.call.heard(question, then, self._again, begun=True)
        ):
            return False
        began = bool(question) and self.call.heard(question, then, self._since, begun=True)
        self.call.unsay(text)
        await s.ask_again(asked, words)
        self._shown = time.monotonic()
        self._reads = asks_from(asked.text) - about_from(asked.text)
        self._again = self._shown if began else None
        return True

    def _goodbye(self, words: str) -> bool:
        """“Dat was het, dank je”: only as a whole sentence, and not while she waits for an
        answer – there “nee, laat maar” is one."""
        s = self.session
        asked = s.talking.current(s.hm.clock.now())
        if asked is not None and asked.kind != "choices":  # what you can ask is no question
            return False
        left = " ".join(words_of(words))
        phrases = s.hm.languages.text(s.lang, "talk.words.goodbye").split(",")
        known = {" ".join(words_of(p)) for p in (*phrases, s.hm.vesta_name(s.lang))}
        while left:  # one of them after the other: “dat was het”, “dankjewel”, her name
            first = max((k for k in known if f"{left} ".startswith(f"{k} ")), key=len, default="")
            if not first:
                return False
            left = left[len(first) :].strip()
        return True

    async def sound(self, pcm: bytes) -> None:
        if not self.now:
            return
        whole = self._odd + pcm
        cut = len(whole) - len(whole) % 2
        self._odd = whole[cut:]
        if cut and not self.session.ws.closed:
            await self.session.ws.send_bytes(whole[:cut])

    async def hushed(self) -> None:
        self._odd = b""
        if self.now:
            await self.session.send({"type": "live", "state": "hush"})

    async def doing(self, what: str) -> None:
        if not self.now:
            return
        if what == "listening" and self._last:
            await self.ends("done")
            return
        await self.session.send({"type": "live", "state": what})

    async def read(self, text: str) -> AsyncIterator[bytes]:
        take = await self.session.hm.gemini.say(text, self.session.lang)
        async for piece in take.sound():
            yield piece

    def behind(self) -> float:
        return self.session.behind()

    async def used(self, used: Used, sound: int) -> bool:
        return await self.session.hm.gemini.talked(sound / SECOND, used.dollars)

    async def ends(self, reason: str) -> None:
        """HouseMind ends it: the screen hears that first, then the line closes."""
        self.call.active = False
        await self.over(reason, "")
        await self.call.hang_up()

    async def over(self, reason: str, unsaid: str) -> None:
        """It ended by itself: the screen closes the microphone, once what it still has to play
        is over. What she had not said yet, her ordinary voice says (E10.53) – or she says it in
        the conversation that came after this one."""
        told, self._over = self._over, True
        if self.now:
            self.calling.talk = None
        if not told:
            await self.session.send({"type": "live", "state": "over", "reason": reason})
        if unsaid and self.calling.active:
            await self.calling.tell(unsaid)
        elif unsaid:
            await self.session.voice_of_answer(unsaid)


# Whose question is being answered, in the task that does so.
ANSWERS: ContextVar[Talk | None] = ContextVar("housemind-answers", default=None)


class Calling:
    """The conversation of one screen: none, or one."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.talk: Talk | None = None
        self._ends: asyncio.Task[None] | None = None
        # What was asked and is being answered, also of a conversation that is over.
        self._works: set[asyncio.Task[Any]] = set()

    @property
    def active(self) -> bool:
        return self.talk is not None and self.talk.call.active

    def allowed(self) -> bool:
        """May this screen talk this way: chosen and agreed for the house, a microphone here,
        and not switched off by this person (E10.52)."""
        s = self.session
        chosen = s.viewer.preferences.get("fluent") if s.viewer is not None else None
        return s.can_talk and s.hm.gemini.talks and chosen is not False

    def _agreed(self, talk: Talk) -> bool:
        """Still what was agreed when it began: the yes, the key, and this person's own choice."""
        return talk.epoch == self.session.hm.gemini.epoch and self.allowed()

    @property
    def answers(self) -> bool:
        """Is what she says now the answer to something said over a line, also one that was just
        hung up."""
        return self._answered() is not None

    def _answered(self) -> Talk | None:
        # A task begun while she answered may live on after that: then it is no answer any more.
        talk = ANSWERS.get()
        return talk if talk is not None and talk.calling is self and talk.answers else None

    @contextmanager
    def answering(self) -> Iterator[None]:
        """While this lasts, "Vergeet mij" can stop it."""
        task = asyncio.current_task()
        assert task is not None
        self._works.add(task)
        try:
            yield
        finally:
            self._works.discard(task)

    async def pick_up(self) -> bool:
        """Open the line and tell the screen; False: it goes on in steps, as without it."""
        s, lang = self.session, self.session.lang
        await self.hang_up()
        epoch = s.hm.gemini.epoch
        try:
            line = await pick_up(
                s.hm.gemini,
                lang,
                s.hm.vesta_name(lang),
                s.hm.languages.text(lang, "format.language_name"),
            )
        except VoiceUnavailable as why:
            _LOGGER.info("No conversation over the line now: %s", why.reason)
            return False
        if not s.there() or epoch != s.hm.gemini.epoch or not self.allowed():
            await line.close()
            return False
        before = self.talk.let_go() if self.talk is not None else None  # begun meanwhile
        self.talk = Talk(self, line, self._weighty(lang), epoch)
        self.talk.call.start()
        await s.send({"type": "live", "state": "open"})
        if before is not None:
            await before
        return True

    def _weighty(self, lang: str) -> frozenset[str]:
        text = self.session.hm.languages.text
        small = set(words_of(text(lang, "orb.words.small")))
        return frozenset(w for key in WEIGHTY for w in words_of(text(lang, key))) - small

    async def hang_up(self) -> None:
        if self.talk is not None:
            await self.talk.let_go()

    def forget(self) -> None:
        """'Vergeet mij' (E15.6): what is still being answered is not finished either."""
        for task in [*self._works]:
            task.cancel()

    # -- from the screen ------------------------------------------------------------------

    def hear(self, pcm: bytes) -> None:
        talk = self.talk
        if talk is None:
            return
        if self._agreed(talk):
            talk.call.hear(pcm)
        elif self._ends is None or self._ends.done():
            # The yes was taken back, the key changed, or this person switched it off: not one
            # more piece of sound goes out (E15.12).
            self._ends = asyncio.create_task(talk.ends("off"), name="housemind-call-over")

    def quiet(self) -> None:
        if self.talk is not None:
            self.talk.call.quiet()

    async def hush(self) -> None:
        """A tap on her while she talks: she stops, and listens."""
        if self.talk is not None:
            await self.talk.call.hush()

    async def tell(self, text: str) -> None:
        """What she says now: the answer to what was just asked, or something of her own."""
        if (answering := self._answered()) is not None:
            answering.said.append(text)
        elif (talk := self.talk) is not None:
            plain = self.plain(text)
            talk._asks(plain)
            await talk.call.say(plain)

    def plain(self, text: str) -> str:
        """As it goes to Google: without the names of people (E10.51)."""
        try:
            return self.session.hm.gemini.plain(text, self.session.lang)
        except VoiceUnavailable:
            return ""
