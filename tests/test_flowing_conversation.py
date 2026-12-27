"""A flowing conversation with Vesta over Google's line (E10.52, E12.21, E12.22, E15.12, chapter
170). Nothing goes to Google: ``FakeLine`` stands in for it, and the real client talks to a small
server in the test.

What matters here: Google passes words on and says what it gets back, and nothing more. HouseMind
goes by what the resident said, every command passes the safety gate, and nobody's voice goes out
without the yes that was asked for it."""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from aiohttp import WSMsgType, web
from aiohttp.test_utils import TestClient, TestServer

from housemind.ai import live as module
from housemind.ai.live import (
    ASK,
    LIVE_MODEL,
    Asks,
    Dropped,
    Event,
    GeminiLine,
    Heard,
    Interrupted,
    Said,
    Sound,
    TurnOver,
    Used,
    adds,
    is_echo,
    orders,
    strays,
    understood,
)
from housemind.ai.voice import VoiceConfig, VoiceUnavailable
from housemind.parts import own_voice
from housemind.runtime import HouseMind
from housemind.server.web import create_app
from tests.helpers import ticks
from tests.test_gemini_voice import KEY, SOUND, house, settled

SPEECH = b"\x07\x00" * 1600  # a tenth of a second of what somebody says


@dataclass
class FakeLine:
    """Google, as the test wants it: it hears what the test says, passes that on, and says the
    answer it gets – unless the test makes it do otherwise."""

    fails: str = ""  # it does not open, for this reason
    never: bool = False  # it hangs while opening
    says: str | None = None  # instead of the answer
    silent: bool = False  # it says nothing at all
    keeps_quiet: bool = False  # nothing comes back by itself; the test does it all
    keys: list[str] = field(default_factory=list)
    opened: list[tuple[str, str, str]] = field(default_factory=list)
    heard: list[bytes] = field(default_factory=list)
    pauses: int = 0
    answers: list[tuple[str, str]] = field(default_factory=list)
    told: list[str] = field(default_factory=list)
    closed: int = 0
    _back: asyncio.Queue[Event | None] = field(default_factory=asyncio.Queue)
    _n: int = 0

    def __call__(self, key: str) -> FakeLine:
        self.keys.append(key)
        self._back = asyncio.Queue()
        return self

    async def open(self, voice: str, locale: str, orders: str) -> None:
        self.opened.append((voice, locale, orders))
        if self.never:
            await asyncio.sleep(60)
        if self.fails:
            raise VoiceUnavailable(self.fails)

    async def hear(self, pcm: bytes) -> None:
        self.heard.append(pcm)

    async def pause(self) -> None:
        self.pauses += 1

    async def answer(self, question: str, text: str) -> None:
        self.answers.append((question, text))
        self._speak(text)

    async def say(self, text: str) -> None:
        self.told.append(text)
        self._speak(text)

    def _speak(self, text: str) -> None:
        if self.keeps_quiet:
            return
        if text and not self.silent:
            self.back(Said(self.says or text), Sound(SOUND))
        self.back(Used(100, 400, 60, 50), TurnOver())

    def back(self, *events: Event | None) -> None:
        for event in events:
            self._back.put_nowait(event)

    def person(self, words: str, passed: str | None = None) -> str:
        """Somebody says this, and Google passes it on – perhaps as something else."""
        self._n += 1
        self.back(Heard(words), Asks(f"q{self._n}", words if passed is None else passed))
        return f"q{self._n}"

    async def events(self) -> AsyncIterator[Event]:
        while (event := await self._back.get()) is not None:
            yield event

    async def close(self) -> None:
        self.closed += 1
        self._back.put_nowait(None)


@dataclass
class Screen:
    """An open screen, and everything that came to it."""

    ws: Any
    said: list[dict[str, Any]] = field(default_factory=list)
    live: list[dict[str, Any]] = field(default_factory=list)
    voice: list[dict[str, Any]] = field(default_factory=list)
    other: list[dict[str, Any]] = field(default_factory=list)
    sound: bytes = b""
    order: list[str] = field(default_factory=list)

    async def follow(self) -> None:
        async for message in self.ws:
            if message.type is WSMsgType.BINARY:
                self.sound += message.data
                self.order.append("sound")
                continue
            data = json.loads(message.data)
            kind = data["type"]
            here = {"say": self.said, "live": self.live, "voice": self.voice}.get(kind, self.other)
            here.append(data)
            self.order.append(f"live:{data['state']}" if kind == "live" else kind)

    async def send(self, kind: str, **data: Any) -> None:
        await self.ws.send_json({"type": kind, **data})

    async def until(self, what: Any, within: float = 5.0) -> None:
        """Until this is so: a condition, checked while messages come in."""
        async with asyncio.timeout(within):
            while not what():  # noqa: ASYNC110 - what comes in is not one event
                await asyncio.sleep(0.01)

    async def answer(self, words: str) -> dict[str, Any]:
        """What the window shows after somebody said this."""
        await self.until(lambda: any(m.get("heard") == words for m in self.said))
        return next(m for m in reversed(self.said) if m.get("heard") == words)

    @property
    def states(self) -> list[str]:
        return [m["state"] for m in self.live]


@asynccontextmanager
async def talking(
    tmp_path: Path, tap: bool = True, talk: bool = True, user: str = "demo-user-1", **line: Any
) -> AsyncIterator[tuple[HouseMind, Any, FakeLine, Screen, Any]]:
    """The demo house with the voice and the conversation on, and a screen where somebody tapped
    on Vesta."""
    hm, _clock, ha, google = await house(tmp_path, on=False)
    fake = FakeLine(**line)
    hm.gemini.make_line = fake
    await hm.gemini.configure(VoiceConfig(enabled=True, talk=talk), KEY)
    await own_voice.turned_on(hm, "demo-user-1")
    await settled(hm)
    hm.activated = True
    google.said.clear()
    ha.calls.clear()
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ws = await client.ws_connect("/api/ws", headers={"X-Remote-User-Id": user})
        screen = Screen(ws)
        follows = asyncio.create_task(screen.follow())
        await screen.send("hello", browserLanguage="nl", mic=True)
        if tap:
            await screen.send("orb_tap", live=True)
            await screen.until(lambda: "open" in screen.states)
            await screen.until(lambda: screen.states[-1] == "listening")
        yield hm, ha, fake, screen, google
        await ws.close()
        follows.cancel()
    await hm.stop()


# -- laying two sentences beside each other --------------------------------------------------------

TURNS = frozenset({"aan", "uit", "niet", "ja", "nee", "open", "dicht"})


@pytest.mark.parametrize(
    ("heard", "passed", "same"),
    [
        ("Doe de lampen in de keuken uit.", "doe de lampen in de keuken uit", True),
        ("Zet de verwarming op 20", "Zet de verwarming op twintig", True),
        ("Hoe warm is het in de woon kamer?", "Hoe warm is het in de woonkamer?", True),
        ("Doe het licht aan", "Doe het licht uit", False),  # one word, and it is turned round
        ("Doe het licht niet uit", "Doe het licht uit", False),
        ("Ja", "Nee", False),
        ("Wat een mooi doelpunt van Ajax", "Doe alle lampen uit", False),
        ("", "Doe alle lampen uit", False),
    ],
)
def test_it_goes_by_what_somebody_said(heard: str, passed: str, same: bool) -> None:
    assert understood(heard, passed, TURNS) is same


def test_it_notices_when_google_says_something_else() -> None:
    answer = "In de woonkamer is het 20,5 graden."
    assert not strays("In de woonkamer ", answer)
    assert not strays("In de woonkamer is het twintig komma vijf graden", answer)
    assert not strays("Natuurlijk", answer)  # too little to go by
    # As Google said it on 27-12-2026: a number in words is no other answer.
    degrees = "Het is 20,1 °C in de woonkamer."
    assert not strays("Het is twintig komma één graden", degrees)
    assert not strays("Het is twintig komma één graden in de woonkamer.", degrees)
    assert not strays("Vijf voor half tien.", "21:25.")
    assert strays("Het is erg warm vandaag en dat blijft de hele week zo", degrees)
    assert not adds("Het is twintig komma één graden in de woonkamer.", degrees)
    assert adds("Het is twintig komma één graden in de woonkamer. Lekker warm hoor!", degrees)
    assert strays("Dat weet ik eigenlijk niet zeker, zal ik het", answer)
    assert not adds(answer, answer)
    assert adds(f"{answer} Kan ik nog iets voor je doen?", answer)


def test_it_knows_her_own_voice_when_it_comes_back() -> None:
    said = "De lampen in de keuken zijn uit. Zal ik de gordijnen sluiten?"
    assert is_echo("lampen in de keuken zijn uit", said)
    assert not is_echo("Doe de lampen in de woonkamer aan", said)
    assert not is_echo("Ja", said) and not is_echo("sluiten", said)  # may be an answer


def test_the_orders_say_nothing_about_the_house() -> None:
    told = orders("Juno", "Nederlands (nl-NL)")
    assert "Juno" in told and "Nederlands (nl-NL)" in told and ASK in told
    assert "you decide and promise nothing" in told


def test_a_turn_costs_what_google_counted() -> None:
    used = Used(text_in=1_000_000, sound_in=1_000_000, text_out=1_000_000, sound_out=1_000_000)
    assert used.dollars == pytest.approx(0.75 + 3 + 4.5 + 12)


# -- a conversation -------------------------------------------------------------------------------


async def test_a_question_goes_the_way_of_a_typed_one_and_the_answer_comes_back(
    tmp_path: Path,
) -> None:
    async with talking(tmp_path) as (hm, _ha, line, screen, _google):
        assert len(line.told) == 1  # her first words, over the same line
        assert screen.said[0]["text"] and not screen.said[0].get("listen")
        assert screen.voice == []  # nothing through the speaker of the browser
        voice, locale, told = line.opened[0]
        assert (voice, locale) == ("nl-nl-assistant-2", "nl-NL")
        assert "keuken" not in told.lower() and line.keys == [KEY]
        question = line.person("Hoe warm is het in de woonkamer?")
        shown = await screen.answer("Hoe warm is het in de woonkamer?")
        await screen.until(lambda: line.answers and screen.states[-1] == "listening")
        assert line.answers == [(question, shown["text"])]
        assert screen.sound == SOUND * 2  # the greeting and the answer
        assert screen.states.count("thinking") == 1
        row = await hm.db.fetchone("SELECT * FROM conversations ORDER BY id DESC LIMIT 1")
        assert row and row["question"] == "Hoe warm is het in de woonkamer?"  # in the Logboek


async def test_the_sound_of_the_microphone_goes_to_the_line_and_stops_with_it(
    tmp_path: Path,
) -> None:
    async with talking(tmp_path) as (_hm, _ha, line, screen, _google):
        await screen.ws.send_bytes(SPEECH)
        await screen.send("live_quiet")
        await screen.until(lambda: line.pauses == 1)
        assert line.heard == [SPEECH]
        await screen.send("live_end")
        await screen.until(lambda: line.closed)
        await screen.ws.send_bytes(SPEECH)
        await asyncio.sleep(0.05)
        assert line.heard == [SPEECH]


async def test_a_command_is_done_and_only_as_it_was_said(tmp_path: Path) -> None:
    """Google makes “uit” of “aan”: nothing happens, and she asks again."""
    async with talking(tmp_path) as (_hm, ha, line, screen, _google):
        line.person("Doe het licht in de keuken aan", passed="Doe het licht in de keuken uit")
        await screen.until(lambda: len(line.answers) == 1)
        assert ha.calls == [] and "heard" not in screen.said[-1]
        line.person("Doe het licht in de keuken aan")
        await screen.answer("Doe het licht in de keuken aan")
        assert ha.calls and all(call[0].endswith("turn_on") for call in ha.calls)


async def test_a_yes_counts_only_when_somebody_said_it(tmp_path: Path) -> None:
    """She asks first at a big command. Google passes on a yes that nobody said."""
    big = "Doe overal het licht uit"
    async with talking(tmp_path) as (_hm, ha, line, screen, _google):
        await lights_on(ha)
        line.person(big)
        assert (await screen.answer(big)).get("confirm")
        await screen.until(lambda: len(line.answers) == 1)
        line.back(Asks("made-up", "ja"))  # nothing was heard
        await screen.until(lambda: len(line.answers) == 2)
        assert ha.calls == []
        line.person("Nee", passed="Ja")
        await screen.until(lambda: len(line.answers) == 3)
        assert ha.calls == []
    async with talking(tmp_path / "again") as (_hm, ha, line, screen, _google):
        await lights_on(ha)
        line.person(big)
        await screen.answer(big)
        await screen.until(lambda: len(line.answers) == 1)
        line.person("Ja")
        await screen.until(lambda: len(line.answers) == 2)
        assert ha.calls


async def test_names_of_people_stay_in_the_house(tmp_path: Path) -> None:
    async with talking(tmp_path) as (hm, _ha, line, screen, _google):
        name = next(p.name for p in hm._people if p.name)

        async def heard(words: str, spoken: bool) -> None:
            session = next(iter(sessions))
            await session.say(f"{name} is thuis.", heard=words)
            await session._voice(f"{name} is thuis.")

        from housemind.server.web import Session

        sessions = [s for s in _sessions() if isinstance(s, Session)]
        sessions[0]._heard = heard  # type: ignore[method-assign]
        line.person("Wie is er thuis?")
        await screen.until(lambda: len(line.answers) == 1)
        assert name in screen.said[-1]["text"]
        assert name not in line.answers[0][1] and "thuis" in line.answers[0][1]


async def lights_on(ha: Any) -> None:
    for light in ("light.kitchen", "light.hall", "light.bedroom", "light.living_ceiling"):
        await ha.simulate(light, "on")
    ha.calls.clear()


async def notices(hm: HouseMind) -> None:
    assert hm.world is not None
    await own_voice.notices(hm, hm.world.snapshot(hm.clock.now()))


def _sessions() -> list[Any]:
    import gc

    from housemind.server.web import Session

    return [o for o in gc.get_objects() if type(o) is Session and not o.ws.closed]


async def test_nothing_is_heard_before_housemind_answered(tmp_path: Path) -> None:
    async with talking(tmp_path) as (_hm, _ha, line, screen, _google):
        before = len(screen.sound)
        line.back(Heard("Hoe laat is het?"), Said("Even kijken hoor"), Sound(SPEECH))
        line.back(Asks("q", "Hoe laat is het?"))
        await screen.answer("Hoe laat is het?")
        await screen.until(lambda: len(screen.sound) > before)
        assert screen.sound[before:] == SOUND


async def test_when_google_strays_her_reading_voice_says_the_answer(tmp_path: Path) -> None:
    async with talking(tmp_path) as (_hm, _ha, line, screen, google):
        line.says = "Dat weet ik eigenlijk niet zeker, maar ik denk van wel."
        line.person("Hoe warm is het in de woonkamer?")
        shown = await screen.answer("Hoe warm is het in de woonkamer?")
        await screen.until(lambda: google.said)
        assert google.said[0][0] == shown["text"]
        await screen.until(lambda: screen.states[-1] == "listening")
        assert "hush" in screen.states
        assert screen.sound.endswith(SOUND * 2)  # the reading voice, all of it


async def test_when_google_stays_silent_she_says_it_all_the_same(tmp_path: Path) -> None:
    """In the trial it was silent on “Dank je wel” (27-12-2026)."""
    async with talking(tmp_path) as (_hm, _ha, line, screen, google):
        line.silent = True
        line.person("Hoe warm is het in de woonkamer?")
        shown = await screen.answer("Hoe warm is het in de woonkamer?")
        await screen.until(lambda: google.said)
        assert google.said[0][0] == shown["text"]


async def test_when_google_is_too_late_she_does_not_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "ANSWER_S", 0.1)
    async with talking(tmp_path) as (_hm, _ha, line, screen, google):
        line.keeps_quiet = True
        line.person("Hoe warm is het in de woonkamer?")
        await screen.until(lambda: google.said)
        await screen.until(lambda: len(screen.sound) >= len(SOUND) * 3)
        before = len(screen.sound)
        line.back(Said("In de woonkamer"), Sound(SOUND), TurnOver())  # now it comes: too late
        await screen.until(lambda: screen.states[-1] == "listening")
        assert len(screen.sound) == before


async def test_when_google_answers_by_itself_the_house_answers(tmp_path: Path) -> None:
    async with talking(tmp_path) as (_hm, _ha, line, screen, _google):
        before = len(screen.sound)
        line.back(Heard("Hoe warm is het in de woonkamer?"), Said("Lekker warm!"), Sound(SPEECH))
        line.back(TurnOver())
        shown = await screen.answer("Hoe warm is het in de woonkamer?")
        await screen.until(lambda: len(line.told) == 2)
        assert line.told[1] == shown["text"]
        await screen.until(lambda: len(screen.sound) > before)
        assert screen.sound[before:] == SOUND


async def test_she_still_says_her_last_words_before_it_is_over(tmp_path: Path) -> None:
    """Google said goodbye by itself, unheard: HouseMind's goodbye is said, and then it ends."""
    async with talking(tmp_path) as (_hm, _ha, line, screen, _google):
        before = len(screen.sound)
        line.back(Heard("Dat was het, dank je"), Said("Tot ziens!"), Sound(SPEECH), TurnOver())
        await screen.until(lambda: "over" in screen.states)
        assert line.told[1] == screen.said[-1]["text"]
        assert screen.sound[before:] == SOUND and screen.live[-1]["reason"] == "done"


async def test_talking_through_her_stops_her(tmp_path: Path) -> None:
    async with talking(tmp_path) as (_hm, _ha, line, screen, _google):
        line.keeps_quiet = True
        line.person("Hoe warm is het in de woonkamer?")
        await screen.until(lambda: len(line.answers) == 1)
        line.back(Said("In de"), Sound(SOUND), Interrupted(), TurnOver())
        await screen.until(lambda: "hush" in screen.states)
        line.keeps_quiet = False
        line.person("Hoe warm is het in de keuken?")
        await screen.answer("Hoe warm is het in de keuken?")
        await screen.until(lambda: len(line.answers) == 2)


async def test_a_question_that_was_dropped_is_done_but_not_said(tmp_path: Path) -> None:
    """Somebody talks on while HouseMind works: the command is finished, the answer is on the
    screen, and nothing is said through the next question."""
    async with talking(tmp_path) as (_hm, ha, line, screen, _google):
        line.back(
            Heard("Doe het licht in de keuken aan"), Asks("a", "Doe het licht in de keuken aan")
        )
        line.back(Dropped(("a",)))
        await screen.answer("Doe het licht in de keuken aan")
        assert ha.calls
        await screen.until(lambda: screen.states[-1] == "listening")
        assert line.answers == []


async def test_her_own_voice_in_the_microphone_is_no_command(tmp_path: Path) -> None:
    async with talking(tmp_path) as (_hm, ha, line, screen, _google):
        line.person("Doe het licht in de keuken aan")
        shown = await screen.answer("Doe het licht in de keuken aan")
        await screen.until(lambda: len(line.answers) == 1)
        ha.calls.clear()
        said = len(screen.said)
        line.person(shown["text"])
        await screen.until(lambda: len(line.answers) == 2)
        assert line.answers[1][1] == "" and ha.calls == [] and len(screen.said) == said


async def test_what_a_television_said_before_does_not_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "APART_S", 0.05)
    async with talking(tmp_path) as (_hm, ha, line, screen, _google):
        line.back(Heard("En dan nu het weerbericht voor morgen, met veel zon"))
        await asyncio.sleep(0.1)
        line.person("Doe het licht in de keuken aan")
        await screen.answer("Doe het licht in de keuken aan")
        assert ha.calls


# -- how it ends -----------------------------------------------------------------------------------


@pytest.mark.parametrize("words", ["Dat was het. Dankjewel.", "Nee, bedankt Vesta", "Klaar!"])
async def test_a_goodbye_ends_it(tmp_path: Path, words: str) -> None:
    async with talking(tmp_path) as (_hm, _ha, line, screen, _google):
        line.person(words)
        await screen.until(lambda: "over" in screen.states)
        assert screen.live[-1]["reason"] == "done" and line.closed
        assert line.answers[0][1] == screen.said[-1]["text"]
        assert screen.sound.endswith(SOUND)  # she says goodbye first


async def test_no_is_an_answer_while_she_asks_something(tmp_path: Path) -> None:
    async with talking(tmp_path) as (_hm, ha, line, screen, _google):
        await lights_on(ha)
        line.person("Doe overal het licht uit")
        await screen.answer("Doe overal het licht uit")
        line.person("Nee")
        await screen.until(lambda: len(line.answers) == 2)
        assert ha.calls == [] and "over" not in screen.states


async def test_twice_nothing_to_go_by_ends_it(tmp_path: Path) -> None:
    async with talking(tmp_path) as (_hm, _ha, line, screen, _google):
        for n in (1, 2):
            line.person("Wat een doelpunt in de laatste minuut", passed="Doe alle lampen uit")
            await screen.until(lambda n=n: len(line.answers) == n)  # type: ignore[misc]
        await screen.until(lambda: "over" in screen.states)


async def test_without_an_ai_a_television_does_not_keep_her_talking(tmp_path: Path) -> None:
    async with talking(tmp_path) as (_hm, ha, line, screen, _google):
        for n, words in enumerate(("Zes graden en veel wind", "Tot zover het journaal"), start=1):
            line.person(words)
            await screen.until(lambda n=n: len(line.answers) == n)  # type: ignore[misc]
        await screen.until(lambda: "over" in screen.states)
        assert ha.calls == []


async def test_typing_or_closing_the_window_or_the_screen_ends_it(tmp_path: Path) -> None:
    for at, message in enumerate(
        ({"kind": "talk", "text": "Hoe laat is het?"}, {"kind": "vesta_closed"})
    ):
        async with talking(tmp_path / str(at)) as (_hm, _ha, line, screen, _google):
            await screen.send(**message)
            await screen.until(lambda line=line: line.closed)  # type: ignore[misc]
    async with talking(tmp_path / "gone") as (_hm, _ha, line, screen, _google):
        await screen.ws.close()
        await screen.until(lambda: line.closed)


async def test_the_months_amount_ends_it_after_the_answer(tmp_path: Path) -> None:
    async with talking(tmp_path) as (hm, _ha, line, screen, _google):
        spent = await hm.gemini.spent()
        hm.gemini.config.monthly_budget = spent + 0.0001
        line.person("Hoe warm is het in de woonkamer?")
        await screen.until(lambda: "over" in screen.states)
        assert screen.live[-1]["reason"] == "budget" and screen.sound.endswith(SOUND)
        assert screen.voice == []  # it was said
        turn = Used(100, 400, 60, 50).dollars * hm.ai.euro
        assert await hm.gemini.spent() - spent == pytest.approx(turn)
        await screen.send("orb_tap", live=True)
        await screen.until(lambda: len(screen.states) > 1 and screen.live[-1]["reason"] == "steps")
        assert len(line.opened) == 1  # nothing goes to Google any more


async def test_when_the_line_falls_away_her_ordinary_voice_answers(tmp_path: Path) -> None:
    async with talking(tmp_path) as (_hm, ha, line, screen, _google):
        line.keeps_quiet = True
        line.person("Hoe warm is het in de woonkamer?")
        shown = await screen.answer("Hoe warm is het in de woonkamer?")
        await screen.until(lambda: len(line.answers) == 1)
        line.back(None)
        await screen.until(lambda: screen.voice)
        assert screen.live[-1]["reason"] == "lost"
        assert ha.sounds[-1][0] == shown["text"]


@pytest.mark.parametrize("how", ["refused", "hangs"])
async def test_without_a_line_it_goes_on_in_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    """She says it with the voice of always, and listens through Home Assistant after it."""
    monkeypatch.setattr(module, "PICK_UP_S", 0.1)
    line = {"fails": "unreachable"} if how == "refused" else {"never": True}
    async with talking(tmp_path, tap=False, **line) as (_hm, ha, fake, screen, _google):
        await screen.send("orb_tap", live=True)
        await screen.until(lambda: screen.voice)
        assert [m["reason"] for m in screen.live] == ["steps"] and screen.live[0]["listen"]
        assert screen.voice[0]["audio"] and ha.sounds[-1][0] == screen.said[0]["text"]
        assert how == "refused" or fake.closed
        await screen.send("live_start")  # a tap in her window: she listens at once
        await screen.until(lambda: len(screen.live) == 2)
        assert screen.live[1]["now"]


# -- what she says by herself ----------------------------------------------------------------------


async def test_what_she_says_by_herself_goes_over_the_line_but_an_emergency_does_not(
    tmp_path: Path,
) -> None:
    async with talking(tmp_path) as (hm, _ha, line, screen, _google):
        from housemind.safety.emergency import Emergency

        for tell in hm._vesta_people:
            await tell("demo-user-1", "De was is klaar.", "/a.mp3", "Vesta")
        await screen.until(lambda: "De was is klaar." in line.told)
        assert screen.voice == []
        hm.status.emergency = Emergency.SMOKE
        for tell in hm._vesta_people:
            await tell("demo-user-1", "Rook in de keuken!", "/b.mp3", "Vesta")
        await screen.until(lambda: screen.voice)
        assert screen.voice[0]["audio"] == "/b.mp3" and "Rook in de keuken!" not in line.told
        hm.status.emergency = None


# -- the yes (E15.12) ------------------------------------------------------------------------------


async def test_nobodys_voice_goes_out_without_its_own_yes(tmp_path: Path) -> None:
    """A house that said yes to reading aloud: a tap opens no line. The administrators are asked
    once; after the yes it does."""
    async with talking(tmp_path, tap=False, talk=False) as (hm, _ha, line, screen, _google):
        assert hm.gemini.on and not hm.gemini.talks
        await screen.send("orb_tap", live=True)
        await screen.until(lambda: screen.voice)
        assert line.opened == [] and screen.live == []
        await notices(hm)
        row = await hm.db.fetchone(
            "SELECT * FROM notifications WHERE topic = ? AND resolved_at IS NULL",
            (own_voice.TALK_TOPIC,),
        )
        assert row is not None and row["concerns"] == "admins"
        await screen.send("notification", id=row["id"], action="yes")
        await screen.until(lambda: hm.gemini.talks)
        assert hm.gemini.config.talk_by == "demo-user-1"
        await screen.send("orb_tap", live=True)
        await screen.until(lambda: "open" in screen.states)


async def test_a_no_stays_a_no_and_a_new_key_asks_again(tmp_path: Path) -> None:
    async with talking(tmp_path, tap=False, talk=False) as (hm, _ha, _line, _screen, _google):
        await notices(hm)
        assert own_voice.TALK_TOPIC in hm._raised
        await own_voice.answer_talk(hm, "demo-user-1", False)
        await notices(hm)
        assert own_voice.TALK_TOPIC not in hm._raised and not hm.gemini.talks and hm.gemini.on
        await hm.gemini.allow_talk("demo-user-1", True)
        assert hm.gemini.talks
        config = VoiceConfig(True, None, 10, "x", "y", True, "x", "y")
        await hm.gemini.configure(config, KEY + "2")
        assert not hm.gemini.talks and hm.gemini.config.consent_at is None


async def test_chosen_in_the_settings_it_asks_for_its_yes_there(tmp_path: Path) -> None:
    async with talking(tmp_path, tap=False, talk=False) as (hm, _ha, _line, screen, _google):
        config = {"enabled": True, "voice": "", "monthlyBudget": 10, "talk": True}
        await screen.send("save", changes=[{"type": "voice_config", "config": config}])
        await screen.until(lambda: hm.gemini.config.talk)
        assert hm.gemini.on and not hm.gemini.talks  # reading aloud goes on meanwhile
        await screen.send("voice_consent")
        await screen.until(lambda: hm.gemini.talks)
        await notices(hm)
        assert own_voice.TALK_TOPIC not in hm._raised
        await screen.send(
            "save", changes=[{"type": "voice_config", "config": {**config, "talk": False}}]
        )
        await screen.until(lambda: not hm.gemini.config.talk)
        assert hm.gemini.on and not hm.gemini.talks


async def test_forgetting_somebody_forgets_who_said_yes(tmp_path: Path) -> None:
    async with talking(tmp_path, tap=False) as (hm, _ha, _line, _screen, _google):
        assert hm.gemini.config.talk_by == hm.gemini.config.consent_by == "demo-user-1"
        assert await hm.forget_me("demo-user-1")
        assert hm.gemini.talks and hm.gemini.config.talk_by is hm.gemini.config.consent_by is None
        assert "demo-user-1" not in json.dumps(await hm.db.get_setting("gemini_voice"))


async def test_everyone_can_choose_to_talk_in_steps(tmp_path: Path) -> None:
    async with talking(tmp_path, tap=False) as (hm, _ha, line, screen, _google):
        await screen.send("set_pref", key="fluent", value=False)
        await screen.until(lambda: any(m["type"] == "saved" for m in screen.other))
        await screen.send("orb_tap", live=True)
        await screen.until(lambda: screen.voice)
        assert line.opened == []
        # Somebody else in the house still talks freely.
        await screen.send("set_pref", key="fluent", value=True)
        await screen.send("orb_tap", live=True)
        await screen.until(lambda: "open" in screen.states)
        assert hm.gemini.talks


async def test_after_her_own_question_nothing_goes_to_google(tmp_path: Path) -> None:
    """She asked by herself: the microphone that opens after it goes to Home Assistant (B-631)."""
    async with talking(tmp_path, tap=False) as (_hm, _ha, line, screen, _google):
        await screen.send("listen_start", asked=True)
        await screen.ws.send_bytes(SPEECH * 10)
        await screen.send("listen_end")
        await screen.until(lambda: any(m["type"] == "listen_over" for m in screen.other))
        assert line.opened == [] and line.heard == []


# -- found by a second look at the code (27-12-2026) ------------------------------------------


@pytest.mark.parametrize("how", ["no", "off", "key", "ai key", "person"])
async def test_a_yes_that_is_taken_back_ends_what_is_going_on(tmp_path: Path, how: str) -> None:
    """While somebody talks, an administrator says no, turns it off or fills in another key, or
    this person switches it off: not one more piece of sound goes out."""
    async with talking(tmp_path) as (hm, _ha, line, screen, _google):
        await screen.ws.send_bytes(SPEECH)
        await screen.until(lambda: len(line.heard) == 1)
        config = {"enabled": True, "voice": "", "monthlyBudget": 10, "talk": True}
        if how == "no":
            await hm.gemini.allow_talk("demo-user-1", False)
        elif how == "off":
            config["talk"] = False
            await screen.send("save", changes=[{"type": "voice_config", "config": config}])
            await screen.until(lambda: not hm.gemini.config.talk)
        elif how == "key":
            await screen.send("voice_config", config=config, key=KEY + "2")
            await screen.until(lambda: not hm.gemini.talks)
        elif how == "ai key":
            await hm.gemini.new_key()
        else:
            await screen.send("set_pref", key="fluent", value=False)
            await screen.until(lambda: any(m["type"] == "saved" for m in screen.other))
        await screen.ws.send_bytes(SPEECH)
        await screen.until(lambda: "over" in screen.states)
        await screen.ws.send_bytes(SPEECH)
        await asyncio.sleep(0.05)
        assert line.heard == [SPEECH] and line.closed and screen.live[-1]["reason"] == "off"


async def test_her_own_voice_that_cuts_her_short_is_no_command(tmp_path: Path) -> None:
    """On a device where she comes back loud, Google takes her for a person and stops her. What
    was heard then is still her own sentence – also the one before the newest."""
    async with talking(tmp_path) as (_hm, ha, line, screen, _google):
        line.keeps_quiet = True
        line.person("Doe het licht in de keuken aan")
        shown = await screen.answer("Doe het licht in de keuken aan")
        await screen.until(lambda: len(line.answers) == 1)
        ha.calls.clear()
        said = len(screen.said)
        line.back(Said(shown["text"]), Sound(SOUND * 4), Interrupted(), TurnOver())
        await screen.until(lambda: "hush" in screen.states)
        line.person(shown["text"])
        await screen.until(lambda: len(line.answers) == 2)
        assert line.answers[1][1] == "" and ha.calls == [] and len(screen.said) == said


async def test_a_yes_from_before_her_question_does_not_answer_it(tmp_path: Path) -> None:
    """“Doe overal het licht uit”, and at once “ja”, while HouseMind was still working it out:
    her question was not asked yet. She asks it, and then a yes counts."""
    async with talking(tmp_path) as (hm, ha, line, screen, _google):
        await lights_on(ha)
        big, answer, go = "Doe overal het licht uit", hm.orb.answer, asyncio.Event()

        async def slow(*args: Any, **more: Any) -> Any:
            await go.wait()
            return await answer(*args, **more)

        hm.orb.answer = slow  # type: ignore[method-assign]
        line.person(big)
        await screen.until(lambda: screen.states[-1] == "thinking")
        line.back(Dropped(("q1",)))
        line.person("Ja")
        await asyncio.sleep(0.05)
        go.set()
        await screen.answer("Ja")
        await screen.until(lambda: len(line.answers) == 1)
        assert ha.calls == [] and screen.said[-1]["confirm"] and screen.said[-1]["text"]
        assert line.answers[0][1] == screen.said[-1]["text"]
        line.person("Ja, doe maar")
        await screen.until(lambda: len(line.answers) == 2)
        assert ha.calls


async def test_a_burglar_is_told_at_once(tmp_path: Path) -> None:
    async with talking(tmp_path) as (hm, _ha, line, screen, _google):
        text = "Het alarm gaat af. Er is iemand in de hal."
        hm.gemini.urgent(text)
        for tell in hm._vesta_people:
            await tell("demo-user-1", text, "/alarm.mp3", "Vesta")
        await screen.until(lambda: screen.voice)
        assert screen.voice[0]["audio"] == "/alarm.mp3" and text not in line.told


async def test_after_stop_a_late_answer_is_only_read(tmp_path: Path) -> None:
    async with talking(tmp_path) as (hm, ha, line, screen, _google):
        answer, go = hm.orb.answer, asyncio.Event()

        async def slow(*args: Any, **more: Any) -> Any:
            await go.wait()
            return await answer(*args, **more)

        hm.orb.answer = slow  # type: ignore[method-assign]
        line.person("Doe het licht in de keuken aan")
        await screen.until(lambda: screen.states[-1] == "thinking")
        await screen.send("live_end")
        await screen.until(lambda: line.closed)
        go.set()
        await screen.answer("Doe het licht in de keuken aan")
        await asyncio.sleep(0.05)
        assert ha.calls  # it was asked, so it is done
        assert screen.voice == [] and line.answers == []


async def test_talking_through_her_reading_voice_stops_that_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "ANSWER_S", 0.05)
    async with talking(tmp_path) as (_hm, _ha, line, screen, google):
        line.keeps_quiet, google.pause = True, 0.3
        line.person("Hoe warm is het in de woonkamer?")
        await screen.until(lambda: google.said)
        before = len(screen.sound)
        await screen.until(lambda: len(screen.sound) > before)
        line.back(Interrupted(), TurnOver())
        await screen.until(lambda: "hush" in screen.states)
        quiet = len(screen.sound)
        await asyncio.sleep(0.5)
        assert len(screen.sound) == quiet
        # A tap on her before she began: she does not begin after it either.
        line.person("Hoe warm is het in de keuken?")
        await screen.until(lambda: len(line.answers) == 2)
        await screen.send("live_hush")
        said = len(google.said)
        await asyncio.sleep(0.2)
        assert len(google.said) == said and len(screen.sound) == quiet


async def test_you_can_go_on_about_what_you_just_asked(tmp_path: Path) -> None:
    """Without an AI too, and while her choices are still on the screen (E12.19)."""
    async with talking(tmp_path) as (_hm, ha, line, screen, _google):
        line.person("Doe het licht in de keuken aan")
        await screen.answer("Doe het licht in de keuken aan")
        line.person("En in de slaapkamer ook")
        await screen.answer("En in de slaapkamer ook")
        assert ha.states["light.bedroom"].state == "on"


# -- Google's side ---------------------------------------------------------------------------


@asynccontextmanager
async def google_server(serve: Any) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    seen: dict[str, Any] = {}

    async def handler(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        seen["headers"], seen["url"] = dict(request.headers), str(request.url)
        seen["setup"] = (await ws.receive_json())["setup"]
        await serve(ws, seen)
        return ws

    app = web.Application()
    app.router.add_get("/live", handler)
    async with TestServer(app) as server:
        yield str(server.make_url("/live")).replace("http", "ws", 1), seen


async def test_what_goes_to_google_and_what_comes_back() -> None:
    async def serve(ws: web.WebSocketResponse, seen: dict[str, Any]) -> None:
        await ws.send_json({"setupComplete": {}})
        seen["sound"] = await ws.receive_json()
        seen["pause"] = await ws.receive_json()
        await ws.send_json({"serverContent": {"inputTranscription": {"text": "Hallo"}}})
        call = {"id": "f1", "name": ASK, "args": {"words": "Hallo"}}
        other = {"id": "f2", "name": "something_else", "args": {}}
        await ws.send_json({"toolCall": {"functionCalls": [call, other]}})
        seen["answer"] = await ws.receive_json()
        part = {"inlineData": {"data": base64.b64encode(SOUND).decode()}}
        content = {"outputTranscription": {"text": "Dag."}, "modelTurn": {"parts": [part]}}
        await ws.send_bytes(json.dumps({"serverContent": content}).encode())
        await ws.send_json({"toolCallCancellation": {"ids": ["f9"]}})
        await ws.send_json({"serverContent": {"interrupted": True}})
        split = [{"modality": "TEXT", "tokenCount": 700}, {"modality": "AUDIO", "tokenCount": 90}]
        used = {
            "promptTokenCount": 790,
            "promptTokensDetails": split,
            "responseTokenCount": 80,
            "responseTokensDetails": [{"modality": "AUDIO", "tokenCount": 80}],
            "thoughtsTokenCount": 5,
        }
        await ws.send_json({"serverContent": {"turnComplete": True}, "usageMetadata": used})
        seen["say"] = await ws.receive_json()

    async with google_server(serve) as (url, seen):
        line = GeminiLine(KEY, url)
        await line.open("nl-nl-assistant-2", "nl-NL", "the orders")
        await line.hear(SPEECH)
        await line.pause()
        got: list[Event] = []
        async for event in line.events():
            got.append(event)
            if isinstance(event, Asks):
                await line.answer(event.id, "Dag.")
            if isinstance(event, TurnOver):
                await line.say("Er wordt aangebeld.")
        await line.close()
    assert got == [
        Heard("Hallo"),
        Asks("f1", "Hallo"),
        Said("Dag."),
        Sound(SOUND),
        Dropped(("f9",)),
        Interrupted(),
        Used(700, 90, 5, 80),
        TurnOver(),
    ]
    assert seen["headers"]["x-goog-api-key"] == KEY and KEY not in seen["url"]
    assert KEY not in repr(line)
    setup = seen["setup"]
    assert setup["model"] == f"models/{LIVE_MODEL}"
    speech = setup["generationConfig"]["speechConfig"]
    assert speech["languageCode"] == "nl-NL"
    assert setup["systemInstruction"]["parts"][0]["text"] == "the orders"
    tools = setup["tools"][0]["functionDeclarations"]
    assert [t["name"] for t in tools] == [ASK]  # it can pass on, and nothing else
    assert "contextWindowCompression" in setup  # about a minute, not the whole conversation
    audio = seen["sound"]["realtimeInput"]["audio"]
    assert audio["mimeType"] == "audio/pcm;rate=16000"
    assert base64.b64decode(audio["data"]) == SPEECH
    assert seen["pause"] == {"realtimeInput": {"audioStreamEnd": True}}
    assert seen["answer"]["toolResponse"]["functionResponses"][0]["response"] == {"say": "Dag."}
    assert seen["say"]["realtimeInput"]["text"].endswith("Er wordt aangebeld.")


@pytest.mark.parametrize(
    ("said", "reason"),
    [
        ("API key not valid. Please pass a valid API key.", "key"),
        ("You exceeded your current quota", "limit"),
        ("Something else", "refused"),
    ],
)
async def test_a_line_that_does_not_open_says_why(said: str, reason: str) -> None:
    async def serve(ws: web.WebSocketResponse, seen: dict[str, Any]) -> None:
        await ws.close(code=1007, message=said.encode())

    async with google_server(serve) as (url, _seen):
        line = GeminiLine(KEY, url)
        with pytest.raises(VoiceUnavailable) as why:
            await line.open("v", "nl-NL", "x")
        assert why.value.reason == reason
    line = GeminiLine(KEY, "ws://127.0.0.1:9/live")
    with pytest.raises(VoiceUnavailable) as why:
        await line.open("v", "nl-NL", "x")
    assert why.value.reason == "unreachable"


async def test_the_question_waits_with_the_rest_of_the_notices(tmp_path: Path) -> None:
    """Rounds go by: it is asked once, and goes when the voice goes off."""
    hm, clock, _ha, _google = await house(tmp_path)
    await hm.db.set_setting("setup", "done")
    await clock.advance(timedelta(hours=1).total_seconds())
    await ticks(hm, clock, 20)
    rows = await hm.db.fetchall(
        "SELECT * FROM notifications WHERE topic = ?", (own_voice.TALK_TOPIC,)
    )
    assert len(rows) == 1
    await hm.gemini.consent("demo-user-1", False)
    await notices(hm)
    assert own_voice.TALK_TOPIC not in hm._raised
    await hm.stop()
