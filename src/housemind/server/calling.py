"""One screen in a flowing conversation with Vesta (E10.52, E12.21, chapter 170).

``ai/live.py`` keeps the conversation with Google; here it meets the house and the screen. What
someone says goes the same way as a typed question (``Session._heard``), so her open question,
the safety gate, the Logboek and the AI work as they always do. What she then says aloud goes
back over the line instead of to the speaker of the browser. Sound goes as loose pieces over the
connection the screen already has, both ways.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

from housemind.ai.live import Call, Used, pick_up, words_of
from housemind.ai.voice import SECOND, VoiceUnavailable

if TYPE_CHECKING:
    from housemind.server.web import Session

_LOGGER = logging.getLogger(__name__)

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


class Calling:
    """The conversation of one screen: none, or one."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.call: Call | None = None
        self._said: list[str] | None = None  # what she says to the question she answers now
        self._missed = 0
        self._last = False  # after this answer the conversation is over
        self._epoch = 0  # which key and choices it began with
        self._over: asyncio.Task[None] | None = None
        self._answered_at = 0.0  # when her last answer was there …
        self._put = ""  # … and the question she put with it
        self._odd = b""  # half a sample, until the other half comes

    @property
    def active(self) -> bool:
        return self.call is not None and self.call.active

    def allowed(self) -> bool:
        """May this screen talk this way: chosen and agreed for the house, a microphone here,
        and not switched off by this person (E10.52)."""
        s = self.session
        chosen = s.viewer.preferences.get("fluent") if s.viewer is not None else None
        return s.mic and s.hm.gemini.talks and chosen is not False

    def _agreed(self) -> bool:
        """Still what was agreed when it began: the yes, the key, and this person's own choice."""
        return self._epoch == self.session.hm.gemini.epoch and self.allowed()

    @property
    def answers(self) -> bool:
        """Is she answering what was said over the line now, also when it was just hung up."""
        return self._said is not None

    async def pick_up(self) -> bool:
        """Open the line and tell the screen; False: it goes on in steps, as without it."""
        s, lang = self.session, self.session.lang
        await self.hang_up()
        self._epoch = s.hm.gemini.epoch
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
        if s.ws.closed or not self._agreed():
            await line.close()
            return False
        self._missed, self._last, self._odd, self._put = 0, False, b"", ""
        self.call = Call(line, self, self._weighty(lang))
        self.call.start()
        await s.send({"type": "live", "state": "open"})
        return True

    def _weighty(self, lang: str) -> frozenset[str]:
        text = self.session.hm.languages.text
        small = set(words_of(text(lang, "orb.words.small")))
        return frozenset(w for key in WEIGHTY for w in words_of(text(lang, key))) - small

    async def hang_up(self) -> None:
        call, self.call = self.call, None
        if call is not None:
            await call.hang_up()

    # -- from the screen ------------------------------------------------------------------

    def hear(self, pcm: bytes) -> None:
        if self.call is None:
            return
        if self._agreed():
            self.call.hear(pcm)
        elif self._over is None or self._over.done():
            # The yes was taken back, the key changed, or this person switched it off: not one
            # more piece of sound goes out (E15.12).
            self._over = asyncio.create_task(self._stop(), name="housemind-call-over")

    async def _stop(self) -> None:
        await self.hang_up()
        await self.over("off", "")

    def quiet(self) -> None:
        if self.call is not None:
            self.call.quiet()

    async def hush(self) -> None:
        """A tap on her while she talks: she stops, and listens."""
        if self.call is not None:
            await self.call.hush()

    async def tell(self, text: str) -> None:
        """What she says now: the answer to what was just asked, or something of her own."""
        if self._said is not None:
            self._said.append(text)
        elif self.call is not None:
            await self.call.say(self._plain(text))

    def _plain(self, text: str) -> str:
        """As it goes to Google: without the names of people (E10.51)."""
        try:
            return self.session.hm.gemini.plain(text, self.session.lang)
        except VoiceUnavailable:
            return ""

    # -- from the line (``ai.live.Ends``) ------------------------------------------------------

    async def asked(self, words: str | None, at: float) -> str:
        s = self.session
        async with s.turn:  # never beside a tap or something typed
            self._said = []
            before = self._open_question()
            try:
                if words is None or not words.strip():
                    self._missed += 1
                    self._last = self._missed >= NOT_HEARD
                    said = s.hm.vesta_says(s.lang, "not_heard", s.user_id)
                    await s.say(said, voice=s.hm.vesta_name(s.lang))
                    self._said.append(said)
                elif at < self._answered_at and await self._too_soon(words):
                    pass  # said before she had asked it: that is no yes
                elif self._goodbye(words):
                    self._last = True
                    said = s.hm.vesta_says(s.lang, "goodbye", s.user_id)
                    await s.say(said, voice=s.hm.vesta_name(s.lang), heard=words)
                    self._said.append(said)
                else:
                    self._missed = 0
                    await s.answered(words[:500])
                    # Without an AI: twice nothing she knows, a television perhaps (B-634).
                    self._last = s.missed >= NOT_HEARD
                return self._plain(" ".join(self._said))
            finally:
                self._said = None
                now = self._open_question()
                self._answered_at, self._put = time.monotonic(), now if now != before else ""

    def _open_question(self) -> str:
        asked = self.session.talking.current(self.session.hm.clock.now())
        return asked.key if asked is not None else ""

    async def _too_soon(self, words: str) -> bool:
        """“Ja” while HouseMind was still working on what came before: it cannot answer the
        question that came out of that. She asks it again (B-632)."""
        s = self.session
        asked = s.talking.current(s.hm.clock.now())
        if asked is None or asked.key != self._put or not s.answers_it(words, asked):
            return False
        await s.ask_again(asked, words)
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
        whole = self._odd + pcm
        cut = len(whole) - len(whole) % 2
        self._odd = whole[cut:]
        if cut and not self.session.ws.closed:
            await self.session.ws.send_bytes(whole[:cut])

    async def hushed(self) -> None:
        self._odd = b""
        await self.session.send({"type": "live", "state": "hush"})

    async def doing(self, what: str) -> None:
        if what == "listening" and self._last:
            await self.hang_up()
            await self.over("done", "")
            return
        await self.session.send({"type": "live", "state": what})

    async def read(self, text: str) -> AsyncIterator[bytes]:
        take = await self.session.hm.gemini.say(text, self.session.lang)
        async for piece in take.sound():
            yield piece

    async def used(self, used: Used, sound: int) -> bool:
        return await self.session.hm.gemini.talked(sound / SECOND, used.dollars)

    async def over(self, reason: str, unsaid: str) -> None:
        """It ended by itself: the screen closes the microphone, once what it still has to play
        is over. What she had not said yet, her ordinary voice says (E10.53)."""
        if self.call is not None and not self.call.active:
            self.call = None
        message: dict[str, Any] = {"type": "live", "state": "over", "reason": reason}
        await self.session.send(message)
        if unsaid:
            await self.session.voice_of_answer(unsaid)
