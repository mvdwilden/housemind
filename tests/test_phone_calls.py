"""Calling Vesta from the phone app (E11.66, design 181): the flowing conversation of a screen,
with its sound in pieces over the line of the app. ``FakeLine`` stands in for Google.

What matters here: the same gate and the same rules as on a screen; what is said is in the
conversation too; a line that falls away does not end it at once; and an emergency waits for
nothing."""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from aiohttp import WSMsgType
from aiohttp.test_utils import TestClient, TestServer

from housemind.ai import live
from housemind.ai.live import Asks, Heard, Interrupted, Said, Sound, TurnOver, Used
from housemind.ai.voice import VoiceConfig
from housemind.brain.notify import Kind
from housemind.parts import own_voice
from housemind.runtime import HouseMind
from housemind.server import calling
from housemind.server import phone as module
from housemind.server.web import create_app
from tests.test_flowing_conversation import SPEECH, FakeLine, lights_on
from tests.test_gemini_voice import KEY, SOUND, house, settled

WHO = "demo-user-1"
Ring = Callable[..., Any]


@dataclass
class Handset:
    """A phone with the app open, and everything that came to it."""

    ws: Any
    n: str = "call-0001"
    messages: dict[int, dict[str, Any]] = field(default_factory=dict)
    states: list[str] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)
    house: dict[str, Any] = field(default_factory=dict)  # the newest state of the house
    sound: bytes = b""
    pieces: list[int] = field(default_factory=list)
    order: list[str] = field(default_factory=list)
    confirms: bool = True  # it says how much of her voice it got
    there: int = 0

    async def follow(self) -> None:
        async for part in self.ws:
            if part.type is not WSMsgType.TEXT:
                continue
            said = json.loads(part.data)
            kind = said["type"]
            self.order.append(kind)
            if kind == "call":
                self.calls.append(said)
                self.states.append(said["state"])
            elif kind == "voice":
                pcm = base64.b64decode(said["pcm"])
                assert set(said) == {"type", "n", "pcm"}
                self.sound += pcm
                self.pieces.append(len(pcm))
                if self.confirms:
                    self.there += len(pcm)
                    await self.ws.send_json({"type": "heard", "n": said["n"], "bytes": self.there})
            for one in (
                *said.get("messages", ()),
                *([said["message"]] if "message" in said else ()),
            ):
                self.messages[one["id"]] = one
            if kind in ("welcome", "state"):
                self.house = said

    async def send(self, kind: str, **data: Any) -> None:
        await self.ws.send_json({"type": kind, "n": self.n, **data})

    async def speak(self, pcm: bytes = SPEECH) -> None:
        await self.send("voice", pcm=base64.b64encode(pcm).decode())

    async def until(self, what: Callable[[], Any], within: float = 5.0) -> None:
        async with asyncio.timeout(within):
            while not what():  # noqa: ASYNC110 - what comes in is not one event
                await asyncio.sleep(0.01)

    async def call(self, n: str = "", again: bool = False) -> None:
        self.n, self.there = n or self.n, 0
        await self.send("call", again=again)

    async def answered(self) -> None:
        """She picked up, said her first words, and listens."""
        await self.until(lambda: self.states[-1:] == ["listening"])

    def texts(self, mine: bool = False) -> list[str]:
        return [
            m["text"]
            for _, m in sorted(self.messages.items())
            if m["mine"] is mine and m["tone"] != "note"
        ]

    @property
    def notes(self) -> list[str]:
        return [m["text"] for _, m in sorted(self.messages.items()) if m["tone"] == "note"]


class Words:
    """She asks the same thing in five ways, and chooses one each time. A test says which one, so
    that it never depends on chance."""

    def __init__(self, which: int) -> None:
        self.which = which

    def choice(self, options: list[int]) -> int:
        return options[self.which % len(options)]


ALL_WORDS = pytest.mark.parametrize("words", range(5))


@asynccontextmanager
async def ringing(
    tmp_path: Path, talk: bool = True, words: int = 2, **line: Any
) -> AsyncIterator[tuple[HouseMind, Any, FakeLine, Handset, Ring]]:
    """The demo house with the voice and the conversation on, and a phone that is signed in.
    ``Ring`` gives another line: of this phone, or of another one of the same person."""
    hm, _clock, ha, google = await house(tmp_path, on=False)
    fake = FakeLine(**line)
    hm.gemini.make_line = fake
    await hm.gemini.configure(VoiceConfig(enabled=True, talk=talk), KEY)
    await own_voice.turned_on(hm, WHO)
    await settled(hm)
    hm.activated = True
    hm._vesta_rng = Words(words)  # type: ignore[assignment]
    google.said.clear()
    ha.calls.clear()
    follows: list[asyncio.Task[None]] = []
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        headers = {
            "Authorization": f"Bearer {await hm.integration_secret()}",
            "X-HouseMind-User": WHO,
        }

        async def another(which: str = "phone-1") -> Handset:
            handset = Handset(await client.ws_connect("/integration/phone", headers=headers))
            follows.append(asyncio.create_task(handset.follow()))
            await handset.ws.send_json(
                {"type": "hello", "protocol": 1, "language": "nl", "phone": which}
            )
            await handset.until(lambda: handset.house)
            return handset

        yield hm, ha, fake, await another(), another
        for task in follows:
            task.cancel()
    await hm.stop()


async def test_a_call_is_the_conversation_of_a_screen_and_stays_to_be_read(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (hm, _ha, line, phone, _another):
        assert phone.house["call"] is True
        await phone.call()
        await phone.answered()
        assert phone.states[0] == "open" and {c["n"] for c in phone.calls} == {"call-0001"}
        assert len(line.told) == 1 and phone.texts() == [phone.texts()[0]]  # her first words
        assert phone.sound == SOUND
        await phone.speak()
        await phone.send("quiet")
        await phone.until(lambda: line.pauses == 1)
        assert line.heard == [SPEECH]
        question = line.person("Hoe warm is het in de woonkamer?")
        await phone.until(lambda: line.answers and phone.states[-1] == "listening")
        assert phone.texts(mine=True) == ["Hoe warm is het in de woonkamer?"]
        assert line.answers == [(question, phone.texts()[-1])]
        assert phone.sound == SOUND * 2 and "thinking" in phone.states
        row = await hm.db.fetchone("SELECT * FROM conversations ORDER BY id DESC LIMIT 1")
        assert row and row["question"] == "Hoe warm is het in de woonkamer?"
        await hm.clock.advance(84)  # type: ignore[attr-defined]
        await phone.send("hangup")
        await phone.until(lambda: phone.notes == ["Gebeld: 1:24"])
        await phone.until(lambda: line.closed)
        await phone.speak()
        await asyncio.sleep(0.05)
        assert line.heard == [SPEECH]  # nothing more goes to Google
        assert phone.states[-1] == "listening"  # who hung up is not told that it is over


async def test_a_command_passes_the_gate_and_her_question_can_be_tapped(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (_hm, ha, line, phone, _another):
        await lights_on(ha)
        await phone.call()
        await phone.answered()
        line.person("Doe overal het licht uit")
        await phone.until(lambda: line.answers and phone.states[-1] == "listening")
        number, asked = max(phone.messages.items())
        assert ha.calls == [] and [b["label"] for b in asked["buttons"]][:1] == ["Ja"]
        told = len(line.told)
        button = asked["buttons"][0]["id"]
        await phone.ws.send_json(
            {"type": "tap", "n": "tap-00001", "message": number, "button": button}
        )
        await phone.until(lambda: ha.calls and len(line.told) > told)  # done, and said aloud
        assert phone.messages[number]["picked"] == "Ja"


async def test_a_yes_said_aloud_counts_too(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (_hm, ha, line, phone, _another):
        await lights_on(ha)
        await phone.call()
        await phone.answered()
        line.person("Doe overal het licht uit")
        await phone.until(lambda: len(line.answers) == 1 and phone.states[-1] == "listening")
        line.person("Ja")
        await phone.until(lambda: len(line.answers) == 2)
        assert ha.calls and phone.texts(mine=True) == ["Doe overal het licht uit", "Ja"]


async def test_talking_through_her_throws_away_what_she_still_had_to_say(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (_hm, _ha, line, phone, _another):
        await phone.call()
        await phone.answered()
        line.keeps_quiet = True
        line.person("Hoe warm is het in de woonkamer?")
        await phone.until(lambda: line.answers)
        before = len(phone.sound)
        long = b"\x05\x00" * module.VOICE_SECOND  # two seconds, ten times: Google is fast
        line.back(Said(line.answers[-1][1]), *(Sound(long) for _ in range(10)))
        await phone.until(lambda: len(phone.sound) > before)
        await asyncio.sleep(0.2)
        came = (len(phone.sound) - before) / module.VOICE_SECOND
        assert came <= module.VOICE_AHEAD_S + 1  # the rest waits in the house
        assert max(phone.pieces) <= module.VOICE_PIECE
        line.back(Interrupted())
        await phone.until(lambda: phone.states[-1] == "hush")
        there = len(phone.sound)
        await asyncio.sleep(0.8)
        assert len(phone.sound) == there


async def test_her_voice_never_holds_up_a_message(tmp_path: Path) -> None:
    """A long answer, and a message meanwhile: it does not wait until she has finished."""

    class Slow:
        closed = False
        sent: list[str]

        def __init__(self) -> None:
            self.sent = []

        async def send_json(self, message: dict[str, Any]) -> None:
            self.sent.append(message["type"])
            await asyncio.sleep(0.02)

        async def close(self, **_: Any) -> None: ...

    ws = Slow()
    line = module.Line(ws, WHO)  # type: ignore[arg-type]
    line.voice(b"\x01\x00" * module.VOICE_SECOND * 5, "c")  # ten seconds
    await asyncio.sleep(0.03)
    line.send({"type": "message"})
    await asyncio.sleep(0.3)
    # A connection that does not get it there: a second and a half is under way, and no more.
    assert "message" in ws.sent and ws.sent.count("voice") == 3
    line.heard("c", module.VOICE_PIECE)
    line.heard("c", 10**9)  # more than was sent: nonsense
    line.heard("another", module.VOICE_PIECE * 2)
    await asyncio.sleep(0.05)
    assert ws.sent.count("voice") == 4
    for got in range(2, 12):
        line.heard("c", module.VOICE_PIECE * got)
        await asyncio.sleep(0.03)
    assert ws.sent.count("voice") <= 2 * module.VOICE_AHEAD_S + 2  # nor long before it is heard
    line.hush()
    there = ws.sent.count("voice")
    line.voice(b"\x01\x00" * 100, "c")  # what she says after that is heard at once
    await asyncio.sleep(0.05)
    assert ws.sent.count("voice") == there + 1
    line.gone()


async def test_what_was_hushed_does_not_go_out_any_more() -> None:
    """The writer was still busy: what waited of her voice is left out, and an emergency comes."""

    class Stuck:
        closed = False

        def __init__(self) -> None:
            self.sent: list[dict[str, Any]] = []
            self.goes = asyncio.Event()

        async def send_json(self, message: dict[str, Any]) -> None:
            await self.goes.wait()
            self.sent.append(message)

        async def close(self, **_: Any) -> None: ...

    ws = Stuck()
    line = module.Line(ws, WHO)  # type: ignore[arg-type]
    line.voice(b"\x01\x00" * module.VOICE_SECOND, "c")
    line.after_voice({"type": "call", "state": "over"})
    await asyncio.sleep(0.05)
    line.hush()
    line.send({"type": "message"})
    ws.goes.set()
    await asyncio.sleep(0.05)
    assert [m["type"] for m in ws.sent] == ["voice", "call", "message"]
    line.voice(b"\x01\x00" * module.VOICE_SECOND, "c")  # what was left out does not count
    await asyncio.sleep(0.05)
    assert [m["type"] for m in ws.sent].count("voice") == 3
    line.gone()


async def test_the_last_word_does_not_pass_what_she_still_says(tmp_path: Path) -> None:
    """The month's amount is used up while she gives a long answer: she says all of it."""
    async with ringing(tmp_path) as (hm, _ha, line, phone, _another):
        await phone.call()
        await phone.answered()
        line.keeps_quiet = True
        line.person("Hoe warm is het in de woonkamer?")
        await phone.until(lambda: line.answers)
        before = len(phone.sound)
        hm.gemini.config.monthly_budget = 0.0
        second = b"\x05\x00" * (module.VOICE_SECOND // 2)
        line.back(Said(line.answers[-1][1]), *(Sound(second) for _ in range(4)))
        line.back(Used(100, 400, 60, 50), TurnOver())
        await phone.until(lambda: phone.states[-1] == "over")
        assert len(phone.sound) - before == 4 * module.VOICE_SECOND
        assert phone.calls[-1]["reason"] == "budget" and phone.order[-1] == "call"


async def test_an_emergency_ends_the_call_at_once_and_is_said_by_the_phone(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (hm, _ha, line, phone, _another):
        await phone.call()
        await phone.answered()
        line.keeps_quiet = True
        assert hm.world is not None
        await hm._raise(
            Kind.EMERGENCY,
            "emergency:smoke:x",
            "notify.open_when_away",
            {"device": "Rookmelder"},
            hm.world.look(hm.clock.now()),
        )
        await phone.until(lambda: phone.states[-1] == "over")
        over = phone.calls[-1]
        urgent = next(m for m in phone.messages.values() if m["tone"] == "emergency")
        assert over["reason"] == "emergency" and over["language"] == "nl"
        assert over["text"] == urgent["text"]
        await phone.until(lambda: line.closed)


async def test_a_line_that_falls_away_goes_on_where_it_was(tmp_path: Path) -> None:
    """From wifi to the street: no new greeting, and her open question is still there."""
    async with ringing(tmp_path) as (_hm, ha, line, phone, another):
        await lights_on(ha)
        await phone.call()
        await phone.answered()
        line.person("Doe overal het licht uit")
        await phone.until(lambda: line.answers and phone.states[-1] == "listening")
        await phone.ws.close()
        await phone.until(lambda: line.closed == 1)
        back = await another()
        said = len(back.texts())
        await back.call("call-0001", again=True)
        await back.until(lambda: back.states[:1] == ["open"])
        await asyncio.sleep(0.05)
        assert len(back.texts()) == said and back.notes == []  # it is one call
        line.person("Ja")
        await back.until(lambda: ha.calls)
        await back.send("hangup")
        await back.until(lambda: len(back.notes) == 1)


async def test_a_line_that_stays_away_is_a_call_that_is_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "RESUME_S", 0.1)
    async with ringing(tmp_path) as (_hm, _ha, _line, phone, another):
        await phone.call()
        await phone.answered()
        await phone.ws.close()
        await asyncio.sleep(0.2)
        back = await another()
        assert back.notes == ["Gebeld: 0:00"]
        greeted = len(back.texts())
        await back.call(again=True)  # too late
        await back.until(lambda: back.states == ["over"])
        assert len(back.texts()) == greeted
        await back.call("call-0002")  # a new one: she picks up as always
        await back.answered()
        assert len(back.texts()) == greeted + 1


async def test_one_call_at_a_time_and_the_newest_phone_has_it(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (_hm, _ha, line, phone, another):
        await phone.call()
        await phone.answered()
        second = await another("phone-2")
        await second.call("call-0002")
        await second.answered()
        assert (
            phone.calls[-1]["reason"] == "elsewhere"
            and "andere telefoon" in phone.calls[-1]["text"]
        )
        assert second.states[0] == "open"
        await phone.speak()  # of a call that is over
        await phone.send("hangup")
        await asyncio.sleep(0.05)
        assert line.heard == [] and second.states[-1] == "listening"


async def test_hanging_up_while_it_still_rings(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (hm, _ha, line, phone, _another):
        opens = asyncio.Event()
        really = line.open

        async def slowly(*said: Any) -> None:
            await opens.wait()
            await really(*said)

        line.open = slowly  # type: ignore[method-assign]
        await phone.call()
        await asyncio.sleep(0.05)
        await phone.send("hangup")
        await asyncio.sleep(0.05)
        opens.set()
        await phone.until(lambda: line.closed)
        await asyncio.sleep(0.05)
        assert phone.states == [] and phone.texts() == [] and phone.notes == []
        await phone.call("call-0002")
        await phone.answered()
        assert hm.chat.lines


async def test_when_google_does_not_pick_up_it_says_so(tmp_path: Path) -> None:
    async with ringing(tmp_path, fails="busy") as (_hm, _ha, _line, phone, _another):
        await phone.call()
        await phone.until(lambda: phone.states == ["over"])
        assert (
            phone.calls[0]["reason"] == "busy" and "Bellen lukt nu niet" in phone.calls[0]["text"]
        )
        assert phone.texts() == phone.notes == []  # no call, so nothing to look back at


async def test_when_google_falls_away_her_answer_is_there_to_read(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (_hm, _ha, line, phone, _another):
        await phone.call()
        await phone.answered()
        line.keeps_quiet = True
        line.person("Hoe warm is het in de woonkamer?")
        await phone.until(lambda: line.answers)
        line.back(None)
        await phone.until(lambda: phone.states[-1] == "over")
        assert phone.calls[-1]["reason"] == "lost" and len(phone.notes) == 1
        assert "°C" in phone.texts()[-1]


async def test_a_goodbye_ends_it_after_hers(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (_hm, _ha, line, phone, _another):
        await phone.call()
        await phone.answered()
        line.person("Dat was het, dankjewel")
        await phone.until(lambda: phone.states[-1] == "over")
        assert phone.calls[-1]["reason"] == "done" and "text" not in phone.calls[-1]
        assert phone.texts(mine=True) == ["Dat was het, dankjewel"]
        assert phone.sound.endswith(SOUND)


async def test_nobody_calls_without_the_yes_or_against_their_own_choice(tmp_path: Path) -> None:
    async with ringing(tmp_path, talk=False) as (_hm, _ha, line, phone, _another):
        assert phone.house["call"] is False
        await phone.call()  # an app that asks all the same
        await phone.until(lambda: phone.states == ["over"])
        assert phone.calls[0]["reason"] == "off" and line.opened == []
    async with ringing(tmp_path / "again") as (hm, _ha, line, phone, _another):
        await phone.call()
        await phone.answered()
        await hm.gemini.allow_talk(WHO, False)
        for tell in hm._listeners:  # as after any change in the house
            await tell()
        await phone.until(lambda: phone.house["call"] is False and phone.states[-1] == "over")
        assert phone.calls[-1]["reason"] == "off"
        await phone.until(lambda: line.closed)


async def test_what_was_just_heard_needs_no_notice(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (hm, _ha, line, phone, _another):
        noticed: list[int] = []
        assert hm.chat.push is not None
        hm.chat.push.reaches = lambda user: True  # type: ignore[method-assign]

        async def notice(number: int, title: str, *_: Any, **__: Any) -> bool:
            noticed.append(number)
            return True

        hm.chat.push.notice = notice  # type: ignore[method-assign]
        await phone.call()
        await phone.answered()
        line.person("Hoe warm is het in de woonkamer?")
        await phone.until(lambda: line.answers and phone.states[-1] == "listening")
        assert noticed == []
        await phone.send("hangup")
        await phone.until(lambda: phone.notes)
        await phone.ws.send_json(
            {"type": "say", "n": "typed-001", "text": "Hoe warm is het in de woonkamer?"}
        )
        await phone.until(lambda: noticed)


async def test_after_forgetting_somebody_nothing_of_the_call_is_written(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (hm, _ha, line, phone, _another):
        await phone.call()
        await phone.answered()
        await hm.chat.saved()
        greeting = len(await hm.db.fetchall("SELECT id FROM chat"))
        line.back(Heard("Hoe warm is het"))
        await hm.chat.forget(WHO)
        line.person("Hoe warm is het in de woonkamer?")
        await phone.until(lambda: line.closed)
        await asyncio.sleep(0.1)
        await hm.chat.saved()
        # What was there, goes with the rest of what is forgotten; nothing comes after it.
        assert len(await hm.db.fetchall("SELECT id FROM chat")) == greeting == 1


async def test_what_is_no_sound_does_no_harm(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (_hm, _ha, line, phone, _another):
        await phone.speak()  # before there is a call
        await phone.call()
        await phone.answered()
        for wrong in ("%%%", None, 7, "A" * 3):
            await phone.send("voice", pcm=wrong)
        await phone.send("voice", pcm=base64.b64encode(b"\x01\x02\x03").decode())
        await phone.until(lambda: line.heard)
        assert line.heard == [b"\x01\x02"]
        line.person("Hoe warm is het in de woonkamer?")
        await phone.until(lambda: line.answers)


# -- what crosses each other (a second look, 29-12-2026) ----------------------------------------


async def smoke(
    hm: HouseMind, device: str = "Rookmelder", topic: str = "emergency:smoke:x"
) -> None:
    assert hm.world is not None
    seen = hm.world.look(hm.clock.now())
    await hm._raise(Kind.EMERGENCY, topic, "notify.open_when_away", {"device": device}, seen)


def held(hm: HouseMind) -> asyncio.Event:
    """Answering takes as long as the test wants."""
    goes, really = asyncio.Event(), hm.orb.answer

    async def slowly(*args: Any, **kwargs: Any) -> Any:
        answer = await really(*args, **kwargs)
        await goes.wait()
        return answer

    hm.orb.answer = slowly  # type: ignore[method-assign]
    return goes


def spoken(line: FakeLine, words: str, seconds: int) -> None:
    """Google says a long answer, all at once."""
    second = b"\x05\x00" * (module.VOICE_SECOND // 2)
    line.back(Said(words), *(Sound(second) for _ in range(seconds)))


async def asks_at_length(line: FakeLine, phone: Handset, seconds: int = 10) -> None:
    line.keeps_quiet = True
    line.person("Hoe warm is het in de woonkamer?")
    await phone.until(lambda: line.answers)
    before = len(phone.sound)
    spoken(line, line.answers[-1][1], seconds)
    await phone.until(lambda: len(phone.sound) > before)


async def test_a_call_and_a_hang_up_that_come_together(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (_hm, _ha, line, phone, _another):
        opens, really = asyncio.Event(), line.open

        async def slowly(*said: Any) -> None:
            await opens.wait()
            await really(*said)

        line.open = slowly  # type: ignore[method-assign]
        # Also ones that hang up while the call before it still opens its line.
        for n in ("call-0001", "call-0002", "call-0003"):
            await phone.call(n)
            await phone.send("hangup")
        await asyncio.sleep(0.5)
        opens.set()
        await phone.until(lambda: line.closed == len(line.opened))  # as often as it opened
        await asyncio.sleep(0.1)
        assert phone.states == [] and phone.texts() == phone.notes == []
        await phone.call("call-0004")
        await phone.answered()


async def test_many_calls_open_one_line(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (_hm, _ha, line, phone, _another):
        for number in range(8):
            await phone.call(f"call-{number:04}")
        await phone.answered()
        assert len(line.opened) <= 2 and len(phone.texts()) == 1
        assert {c["n"] for c in phone.calls if c["state"] == "listening"} == {"call-0007"}


async def test_nothing_of_the_old_call_is_heard_in_the_new_one(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (_hm, _ha, line, phone, _another):
        await phone.call()
        await phone.answered()
        await asks_at_length(line, phone)
        await phone.send("hangup")
        await phone.until(lambda: phone.notes)
        line.keeps_quiet = False
        start = len(phone.sound)
        await phone.call("call-0002")
        await phone.until(
            lambda: "listening" in phone.states[-1:] and phone.calls[-1]["n"][-1] == "2"
        )
        await asyncio.sleep(0.5)
        assert b"\x05\x00" not in phone.sound[start:]


async def test_a_late_answer_of_the_first_call_leaves_the_second_alone(tmp_path: Path) -> None:
    """Google fell away while HouseMind was still looking it up; they called again at once."""
    async with ringing(tmp_path) as (hm, _ha, line, phone, _another):
        await phone.call()
        await phone.answered()
        goes = held(hm)
        line.person("Hoe warm is het in de woonkamer?")
        await phone.until(lambda: phone.states[-1] == "thinking")
        await asyncio.sleep(0.05)
        line.back(None)
        await phone.until(lambda: phone.states[-1] == "over")
        told = len(line.told)
        await phone.call("call-0002")
        # She is still busy, and says so.
        await phone.until(lambda: phone.states[-2:] == ["open", "thinking"])
        goes.set()
        await phone.until(lambda: phone.states[-1] == "listening" and len(line.told) == told + 2)
        # What they had asked, and then her first words of this call.
        assert "°C" in line.told[told]
        assert [c["state"] for c in phone.calls if c["n"] == "call-0002"].count("over") == 0
        line.person("Hoe warm is het in de woonkamer?")
        await phone.until(lambda: line.answers)


@pytest.mark.parametrize("yes", ["Ja", "Ja, ben je er nog?"])
@ALL_WORDS
async def test_what_came_while_the_line_was_away_is_said_first(
    tmp_path: Path, yes: str, words: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nobody heard her question yet: a “ja” from before she says it, or at its first word,
    answers nothing."""
    monkeypatch.setattr(live, "REACTS_S", 0.2)
    async with ringing(tmp_path, words=words) as (hm, ha, line, phone, another):
        await lights_on(ha)
        await phone.call()
        await phone.answered()
        goes = held(hm)
        line.person("Doe overal het licht uit")
        await phone.until(lambda: phone.states[-1] == "thinking")
        await asyncio.sleep(0.05)
        await phone.ws.close()
        await phone.until(lambda: line.closed)
        goes.set()
        await asyncio.sleep(0.2)
        back = await another()
        question, told = back.texts()[-1], len(line.told)
        line.keeps_quiet = True
        await back.call(phone.n, again=True)
        line_open = lambda: "open" in back.states  # noqa: E731
        await back.until(line_open)
        line.back(Heard(yes))  # said while the line came back
        await back.until(lambda: len(line.told) > told)
        assert line.told[told] == question
        line.back(Asks("early", yes))
        await back.until(lambda: line.answers)
        assert ha.calls == []
        if yes == "Ja":
            line.keeps_quiet = False
            line.back(Said(question), Sound(SOUND), TurnOver())
            await back.until(lambda: back.states[-1] == "listening")
            await asyncio.sleep(len(SOUND) / module.VOICE_SECOND + 0.5)  # until they heard it
            line.person("Ja")
            await back.until(lambda: ha.calls)


async def test_yes_while_she_picks_up_answers_nothing(tmp_path: Path) -> None:
    """“Ja, hallo”, as people say, and then she asks something."""
    async with ringing(tmp_path) as (hm, _ha, line, phone, _another):
        goes, really = asyncio.Event(), hm.vesta_line

        async def slowly(*args: Any, **kwargs: Any) -> Any:
            await goes.wait()
            return await really(*args, **kwargs)

        hm.vesta_line = slowly  # type: ignore[method-assign]
        await phone.call()
        await phone.until(lambda: phone.states[:1] == ["open"])
        session = next(s for s in _phones() if s.user_id == WHO)

        async def asks(said: Any) -> Any:
            return 1, "vacation", ("yes", "no")

        async def about(*_: Any) -> dict[str, Any]:
            return {}

        done: list[Any] = []

        async def notification(data: Any) -> bool:
            done.append(data)
            return True

        session._notice_said = asks
        session.on_notification = notification
        hm.ask_about = about  # type: ignore[method-assign, assignment]
        line.back(Heard("Ja, hallo"), Asks("q1", "Ja, hallo"))
        await asyncio.sleep(0.05)
        goes.set()
        await phone.until(lambda: line.answers)
        assert done == []
        asked = line.answers[0][1]
        assert asked and asked not in line.told  # once is enough
        await phone.until(lambda: phone.states[-1] == "listening")
        line.person("Ja")
        await phone.until(lambda: done)


def _phones() -> list[Any]:
    import gc

    return [one for one in gc.get_objects() if type(one) is module.Phone]


async def test_an_emergency_while_the_line_is_away_comes_first(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (hm, _ha, line, phone, another):
        await phone.call()
        await phone.answered()
        await phone.ws.close()
        await phone.until(lambda: line.closed)
        await smoke(hm)
        back = await another()
        opened = len(line.opened)
        await back.call(phone.n, again=True)
        await back.until(lambda: back.states == ["over"])
        assert back.calls[0]["reason"] == "emergency" and "Rookmelder" in back.calls[0]["text"]
        await asyncio.sleep(0.1)
        assert len(line.opened) == opened  # not to Google first
        await back.call("call-0002")  # and after that she can be called as always
        await back.answered()


@pytest.mark.parametrize("how", ["goodbye", "budget"])
async def test_an_emergency_during_her_last_words(tmp_path: Path, how: str) -> None:
    async with ringing(tmp_path) as (hm, _ha, line, phone, _another):
        await phone.call()
        await phone.answered()
        if how == "goodbye":
            line.person("Dat was het, dankjewel")
            await phone.until(lambda: phone.states[-1] == "over")
        else:
            hm.gemini.config.monthly_budget = 0.0
            await asks_at_length(line, phone)
            line.back(Used(100, 400, 60, 50), TurnOver())
            await asyncio.sleep(0.1)
            assert "over" not in phone.states  # she still talks, for who is on the phone
        await smoke(hm)
        await phone.until(lambda: phone.calls[-1].get("reason") == "emergency")
        there = len(phone.sound)
        await smoke(hm, topic="emergency:smoke:y")  # and another one, while the first is read
        await phone.until(lambda: [c.get("reason") for c in phone.calls].count("emergency") == 2)
        await asyncio.sleep(0.3)
        assert len(phone.sound) == there


async def test_new_facts_of_an_emergency_are_told_in_a_call_too(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (hm, _ha, _line, phone, _another):
        await smoke(hm)
        await phone.call()
        await phone.answered()
        now = hm.clock.now()
        assert hm.router is not None
        for device in ("Rookmelder", "Rookmelder in de keuken en de hal"):
            assert phone.states[-1] == "listening"  # the first time nothing was new
            facts = {"device": device}
            await hm.router.refresh("emergency:smoke:x", facts, hm._people, now, now)
            await asyncio.sleep(0.05)
        await phone.until(lambda: phone.states[-1] == "over")
        assert "en de hal" in phone.calls[-1]["text"]


async def test_an_emergency_goes_on_when_a_call_goes_wrong(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (hm, _ha, _line, phone, _another):

        def broken(user_id: str, text: str) -> None:
            raise RuntimeError("no")

        hm.chat.on_emergency.insert(0, broken)
        await phone.call()
        await phone.answered()
        await smoke(hm)
        await phone.until(lambda: phone.states[-1] == "over")


@pytest.mark.parametrize("how", ["off", "elsewhere"])
async def test_some_ends_do_not_wait_for_her_last_words(tmp_path: Path, how: str) -> None:
    async with ringing(tmp_path) as (hm, _ha, line, phone, another):
        await phone.call()
        await phone.answered()
        await asks_at_length(line, phone)
        if how == "off":
            await hm.gemini.allow_talk(WHO, False)
            for tell in hm._listeners:
                await tell()
        else:
            second = await another("phone-2")
            await second.call("call-0002")
        await phone.until(lambda: phone.states[-1] == "over", within=1.0)
        assert phone.calls[-1]["reason"] == how


async def test_forgetting_somebody_ends_the_call_and_keeps_nothing(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (hm, _ha, line, phone, _another):
        await phone.call()
        await phone.answered()
        goes = held(hm)
        line.person("Hoe warm is het in de woonkamer?")
        await phone.until(lambda: phone.states[-1] == "thinking")
        await asyncio.sleep(0.05)
        assert await hm.forget_me(WHO)
        await phone.until(lambda: phone.states[-1] == "over")
        goes.set()
        await asyncio.sleep(0.2)
        for table in ("conversations", "chat"):
            assert not await hm.db.fetchall(
                f"SELECT * FROM {table} WHERE user_id = ?",
                (WHO,),
            )


async def test_what_somebody_typed_is_not_kept_after_forgetting_either(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (hm, _ha, _line, _phone, _another):
        goes = held(hm)
        asks = asyncio.create_task(hm.talk("Hoe warm is het in de woonkamer?", "nl", 4, WHO))
        await asyncio.sleep(0.1)
        assert await hm.forget_me(WHO)
        goes.set()
        await asks
        assert not await hm.db.fetchall("SELECT * FROM conversations WHERE user_id = ?", (WHO,))


async def test_how_long_it_was_is_right_when_the_line_stays_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "RESUME_S", 0.2)
    async with ringing(tmp_path) as (hm, _ha, line, phone, another):
        await phone.call()
        await phone.answered()
        await hm.clock.advance(60)  # type: ignore[attr-defined]
        await phone.ws.close()
        await phone.until(lambda: line.closed)
        await hm.clock.advance(20)  # type: ignore[attr-defined]
        await asyncio.sleep(0.3)
        assert (await another()).notes == ["Gebeld: 1:00"]


async def test_hanging_up_over_a_new_line_and_when_housemind_stops(tmp_path: Path) -> None:
    """The old line died without anybody knowing; the phone is back and hangs up."""
    async with ringing(tmp_path) as (hm, _ha, line, phone, another):
        await phone.call()
        await phone.answered()
        back = await another()
        back.n = phone.n
        await back.send("hangup")
        await back.until(lambda: back.notes and line.closed)
        other = await another("phone-2")
        await other.call("call-0002")
        await other.answered()
        back.n = "call-0002"
        await back.send("hangup")  # not a call of this phone
        await asyncio.sleep(0.05)
        assert other.states[-1] == "listening"
    row = hm.chat._messages[max(hm.chat._messages)]
    assert row.text.startswith("Gebeld")  # it stopped: how long the call was is written


# -- what was heard, and what was not (a third look, 29-12-2026) ----------------------------------


def test_how_far_she_is_for_who_listens() -> None:
    """Google sends a sentence at once; it takes its time to be heard."""
    words = "Het is 20 graden in de keuken. Zal ik de lampen uitdoen?"  # 31 letters before it
    assert words[live.asks_from(words) :] == "Zal ik de lampen uitdoen?"
    assert live.asks_from("Zal ik dat doen? Het wordt koud.") == 0
    assert live.asks_from("Goed. Tot 20.30 uur.") == 6
    three = "Alles is rustig. Boven branden nog lampen. Zal ik die uitdoen?"
    assert three[live.about_from(three) :] == "Boven branden nog lampen. Zal ik die uitdoen?"
    assert live.about_from("Zal ik dat doen?") == 0
    one = live.Saying(words, 100.0)
    assert one.heard(200) == 0  # no sound yet: nobody heard a thing
    one.sound, one.until = 2.0, 102.0  # there are two of its four seconds
    assert one.heard(100) == 0 and 20 < one.heard(101.9) < 31
    one.sound, one.until, one.whole = 4.0, 104.0, True
    assert one.heard(101) == len(words) / 4 and one.heard(110) == len(words)
    one.cut = 102.0  # talked through
    assert one.heard(110) == len(words) / 2


async def a_long_answer(hm: HouseMind) -> None:
    really = hm.orb.answer

    async def at_length(*args: Any, **kwargs: Any) -> Any:
        answer = await really(*args, **kwargs)
        if answer and answer.get("confirm_do"):
            before = "Er staat nog van alles aan in huis en dat verbruikt best wat. " * 3
            answer = {**answer, "text": before + answer["text"]}
        return answer

    hm.orb.answer = at_length  # type: ignore[method-assign]


@ALL_WORDS
@pytest.mark.parametrize("sound", [0, 1])
async def test_a_yes_before_she_came_to_her_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, words: int, sound: int
) -> None:
    """“Ja, ja”, while she still says what comes before it – or before anything was heard."""
    monkeypatch.setattr(live, "REACTS_S", 0.1)
    async with ringing(tmp_path, words=words) as (hm, ha, line, phone, _another):
        await lights_on(ha)
        await a_long_answer(hm)
        await phone.call()
        await phone.answered()
        line.keeps_quiet = True
        line.person("Doe overal het licht uit")
        await phone.until(lambda: line.answers)
        second = b"\x05\x00" * (module.VOICE_SECOND // 2)
        line.back(*(Sound(second) for _ in range(sound)))
        await asyncio.sleep(1.1)
        line.person("Ja")
        await phone.until(lambda: len(line.answers) == 2)
        question = line.answers[1][1]
        assert ha.calls == [] and line.answers[0][1].endswith(question)
        # She says it once more, and now they do hear it.
        line.back(Said(question), Sound(SOUND), TurnOver())
        await asyncio.sleep(1.2)
        line.person("Ja")
        await phone.until(lambda: ha.calls)


@ALL_WORDS
async def test_a_yes_that_was_given_is_never_refused_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, words: int
) -> None:
    """A second question is still looked up when the line falls away and comes back."""
    monkeypatch.setattr(live, "REACTS_S", 0.05)
    async with ringing(tmp_path, words=words) as (hm, ha, line, phone, another):
        await lights_on(ha)
        await phone.call()
        await phone.answered()
        line.person("Doe overal het licht uit")
        await phone.until(lambda: line.answers and phone.states[-1] == "listening")
        goes = held(hm)
        line.person("Hoe warm is het in de woonkamer?")
        await phone.until(lambda: phone.states[-1] == "thinking")
        await asyncio.sleep(0.05)
        await phone.ws.close()
        await phone.until(lambda: line.closed)
        back = await another()
        await back.call(phone.n, again=True)
        await back.until(lambda: "open" in back.states)
        told = len(line.told)
        line.person("Ja")  # she is still busy
        await asyncio.sleep(0.05)
        goes.set()
        for _ in range(2):
            await asyncio.sleep(0.7)
            if ha.calls:
                break
            line.person("Ja")
        assert ha.calls
        await back.until(lambda: any("°C" in text for text in line.told[told:]))  # said as well


async def test_what_stands_on_a_button_can_be_said_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(live, "REACTS_S", 60.0)
    async with ringing(tmp_path) as (_hm, _ha, line, phone, _another):
        await phone.call()
        await phone.answered()
        offered = [b["label"] for b in max(phone.messages.items())[1]["buttons"]]
        line.person(offered[0])
        await phone.until(lambda: line.answers)
        assert line.answers[0][1] != line.told[0]


async def test_after_a_moment_without_a_line_nothing_is_said_twice(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (hm, _ha, line, phone, another):
        await smoke(hm)
        await phone.call()
        await phone.answered()
        line.person("Hoe warm is het in de woonkamer?")
        await phone.until(lambda: line.answers and phone.states[-1] == "listening")
        await phone.ws.close()
        await phone.until(lambda: line.closed)
        told, back = len(line.told), await another()
        await back.call(phone.n, again=True)
        await back.until(lambda: back.states[-1:] == ["listening"])
        assert line.told[told:] == []


async def test_a_warning_that_went_into_a_dead_line(tmp_path: Path) -> None:
    """From wifi to the street: nobody closed the line, and HouseMind did not know."""
    async with ringing(tmp_path) as (hm, _ha, line, phone, another):
        await phone.call()
        await phone.answered()
        await smoke(hm)
        await phone.until(lambda: phone.states[-1] == "over")
        opened, back = len(line.opened), await another()
        await back.call(phone.n, again=True)
        await back.until(lambda: back.states == ["over"])
        assert back.calls[0]["reason"] == "emergency" and "Rookmelder" in back.calls[0]["text"]
        assert len(line.opened) == opened


async def test_a_phone_that_comes_back_does_not_take_the_call(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (_hm, _ha, _line, phone, another):
        await phone.call()
        await phone.answered()
        await phone.ws.close()
        await asyncio.sleep(0.05)
        second = await another("phone-2")
        await second.call("call-0002")
        await second.answered()
        back = await another()
        await back.call(phone.n, again=True)
        await back.until(lambda: back.states == ["over"])
        assert back.calls[0]["reason"] == "elsewhere" and second.states[-1] == "listening"
        await second.send("hangup")
        await second.until(lambda: second.notes)
        await back.call(phone.n, again=True)  # nor when that one is over
        await back.until(lambda: back.states == ["over", "over"])


async def test_an_answer_of_the_call_before_is_not_said_in_this_one(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (hm, _ha, line, phone, another):
        await phone.call()
        await phone.answered()
        goes = held(hm)
        line.person("Hoe warm is het in de woonkamer?")
        await phone.until(lambda: phone.states[-1] == "thinking")
        await asyncio.sleep(0.05)
        await phone.send("hangup")
        await phone.call("call-0002")
        await phone.until(lambda: phone.states[-1] == "thinking")
        goes.set()
        await phone.answered()
        await phone.ws.close()
        await asyncio.sleep(0.05)
        back = await another()
        await back.call("call-0002", again=True)
        await back.until(lambda: back.states[-1:] == ["listening"])
        assert not any("°C" in text for text in line.told)


async def test_hanging_up_during_her_first_words(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (hm, _ha, _line, phone, _another):
        goes, really = asyncio.Event(), hm.vesta_line

        async def slowly(*args: Any, **kwargs: Any) -> Any:
            await goes.wait()
            return await really(*args, **kwargs)

        hm.vesta_line = slowly  # type: ignore[method-assign]
        await phone.call()
        await phone.until(lambda: phone.states == ["open"])
        await phone.send("hangup")
        await phone.until(lambda: phone.notes)
        goes.set()
        await asyncio.sleep(0.1)
        assert phone.texts() == []
        assert all(p.talking.current(hm.clock.now()) is None for p in _phones() if p.hm is hm)


async def test_a_phone_that_does_not_say_what_it_got(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "LATE_S", -9.0)
    async with ringing(tmp_path) as (_hm, _ha, line, phone, _another):
        phone.confirms = False
        await phone.call()
        await phone.until(lambda: "listening" in phone.states)
        await asks_at_length(line, phone)
        line.back(None)  # Google falls away
        await phone.until(lambda: phone.states[-1] == "over")


async def test_a_slow_moment_does_not_stall_the_next_call() -> None:
    """The pieces of the call before still waited to be written when the next one began."""

    class Slow:
        closed = False

        def __init__(self) -> None:
            self.sent: list[dict[str, Any]] = []
            self.goes = asyncio.Event()

        async def send_json(self, message: dict[str, Any]) -> None:
            await self.goes.wait()
            self.sent.append(message)

        async def close(self, **_: Any) -> None: ...

    ws = Slow()
    line = module.Line(ws, WHO)  # type: ignore[arg-type]
    line.voice(b"\x01\x00" * module.VOICE_SECOND, "one")
    await asyncio.sleep(0.03)
    line.on_call("two")
    line.voice(b"\x02\x00" * module.VOICE_SECOND, "two")
    ws.goes.set()
    there = 0
    for _ in range(12):
        await asyncio.sleep(0.02)
        got = sum(len(m["pcm"]) * 3 // 4 for m in ws.sent if m["n"] == "two")
        if got > there:
            there = got
            line.heard("two", there)
    assert there == module.VOICE_SECOND * 2
    line.gone()


async def test_google_hears_nothing_after_housemind_stops(tmp_path: Path) -> None:
    async with ringing(tmp_path) as (_hm, _ha, line, phone, _another):
        await phone.call()
        await phone.answered()
        assert line.closed == 0
    assert line.closed == 1


# -- a fourth look: heard is heard ---------------------------------------------------------------


@pytest.mark.parametrize("yes", ["Ja", "Ja, ben je er nog?"])
@ALL_WORDS
async def test_a_question_that_went_into_a_dead_line_was_not_heard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, yes: str, words: int
) -> None:
    """The line died without a word; her question went into it, and the clock ran on."""
    monkeypatch.setattr(live, "REACTS_S", 0.05)
    async with ringing(tmp_path, words=words) as (_hm, ha, line, phone, another):
        await lights_on(ha)
        await phone.call()
        await phone.answered()
        phone.confirms = False  # nothing arrives there any more
        line.person("Doe overal het licht uit")
        await phone.until(lambda: line.answers)
        question = line.answers[0][1]
        await asyncio.sleep(1.5)  # by the clock she said all of it
        back, told = await another(), len(line.told)
        await back.call(phone.n, again=True)
        line.person(yes)
        await back.until(lambda: len(line.told) > told or len(line.answers) > 1)
        await asyncio.sleep(0.1)
        assert ha.calls == [] and question in [*line.told[told:], *(a for _, a in line.answers[1:])]
        await asyncio.sleep(1.2)
        line.person("Ja")
        await back.until(lambda: ha.calls)


@ALL_WORDS
async def test_a_question_that_was_never_said_is_not_heard_with_something_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, words: int
) -> None:
    """They talked on, so it only came on the screen; then she said how warm it is."""
    monkeypatch.setattr(live, "REACTS_S", 0.0)
    async with ringing(tmp_path, words=words) as (hm, ha, line, phone, _another):
        await lights_on(ha)
        await phone.call()
        await phone.answered()
        goes = held(hm)
        dropped = line.person("Doe overal het licht uit")
        await phone.until(lambda: phone.states[-1] == "thinking")
        line.back(live.Dropped((dropped,)))
        await asyncio.sleep(0.05)
        goes.set()
        await phone.until(lambda: phone.states[-1] == "listening")
        assert line.answers == []
        line.person("Hoe warm is het in de woonkamer?")
        await phone.until(lambda: line.answers and phone.states[-1] == "listening")
        await asyncio.sleep(1.0)
        line.person("Ja, dank je")
        await phone.until(lambda: len(line.answers) == 2)
        assert ha.calls == [] and "?" in line.answers[1][1]


@ALL_WORDS
async def test_who_is_quick_is_not_refused_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, words: int
) -> None:
    monkeypatch.setattr(live, "REACTS_S", 0.1)
    async with ringing(tmp_path, words=words) as (hm, ha, line, phone, _another):
        await lights_on(ha)
        await a_long_answer(hm)
        await phone.call()
        await phone.answered()
        line.keeps_quiet = True
        line.person("Doe overal het licht uit")
        await phone.until(lambda: line.answers)
        said, second = line.answers[0][1], b"\x05\x00" * (module.VOICE_SECOND // 2)
        line.back(*(Sound(second) for _ in range(8)), TurnOver())
        await asyncio.sleep(1.2)  # her greeting first
        line.back(Interrupted())
        line.person("Ja")  # to the first words of a long answer
        await phone.until(lambda: len(line.answers) == 2)
        again = line.answers[1][1]
        # Not all of it again, and still what the question is about.
        assert said.endswith(again) and len(again) + 100 < len(said) and ha.calls == []
        assert live.asks_from(again) > 0 and live.about_from(again) == 0
        line.back(*(Sound(second) for _ in range(6)), TurnOver())
        await asyncio.sleep(0.6)
        line.back(Interrupted())
        line.person("Ja")  # and once more, as quick
        await phone.until(lambda: ha.calls)


async def test_a_no_counts_at_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """It does nothing that anybody did not want."""
    monkeypatch.setattr(live, "REACTS_S", 60.0)
    async with ringing(tmp_path) as (_hm, ha, line, phone, _another):
        await lights_on(ha)
        await phone.call()
        await phone.answered()
        line.person("Doe overal het licht uit")
        await phone.until(lambda: line.answers)
        line.person("Nee")
        await phone.until(lambda: len(line.answers) == 2)
        assert ha.calls == [] and "?" not in line.answers[1][1]


async def test_on_a_screen_a_question_can_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_flowing_conversation import talking

    monkeypatch.setattr(live, "REACTS_S", 60.0)
    async with talking(tmp_path) as (hm, ha, line, screen, _google):
        await lights_on(ha)
        await a_long_answer(hm)
        line.person("Doe overal het licht uit")
        await screen.until(lambda: len(line.answers) == 1)
        await asyncio.sleep(1.1)
        line.person("Ja")  # “ja, ja”, to what stands before it: nobody read it all yet
        await screen.until(lambda: len(line.answers) == 2)
        assert ha.calls == []
        monkeypatch.setattr(calling, "READS", 250)  # who reads fast
        await asyncio.sleep(1.5)
        line.person("Ja")
        await screen.until(lambda: ha.calls)


async def test_two_questions_with_the_same_key_are_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from housemind.brain.conversation import Asked

    monkeypatch.setattr(live, "REACTS_S", 0.0)
    async with ringing(tmp_path) as (hm, _ha, _line, phone, _another):
        await phone.call()
        await phone.answered()
        session = next(p for p in _phones() if p.hm is hm)
        talk, now = session.calling.talk, hm.clock.now()
        for text in ("Zal ik de lamp uitdoen?", "Zal ik de deur openen?"):
            session.talking.ask(Asked("ai_choice", "ai", ("Ja", "Nee"), text), now)
            assert not talk.was_heard()
            await session.calling.tell(text)
            await asyncio.sleep(0.6)
            assert talk.was_heard()


@ALL_WORDS
async def test_how_far_behind_a_slow_phone_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, words: int
) -> None:
    """Talking through her when only the first second and a half got there."""
    monkeypatch.setattr(live, "REACTS_S", 0.0)
    async with ringing(tmp_path, words=words) as (hm, ha, line, phone, _another):
        await lights_on(ha)
        await a_long_answer(hm)
        await phone.call()
        await phone.answered()
        line.keeps_quiet, phone.confirms = True, False
        line.person("Doe overal het licht uit")
        await phone.until(lambda: line.answers)
        second = b"\x05\x00" * (module.VOICE_SECOND // 2)
        line.back(*(Sound(second) for _ in range(2)), TurnOver())
        await asyncio.sleep(2.2)
        line.back(Interrupted())
        line.person("Ja")
        await phone.until(lambda: len(line.answers) == 2)
        assert ha.calls == []
