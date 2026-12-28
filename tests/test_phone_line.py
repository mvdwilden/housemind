"""The phone app's line and its conversation (E11.58 – E11.62, design 179): the same Vesta, the
same questions and the same gate as on a screen, as a list of messages that stays right."""

from __future__ import annotations

import asyncio
import base64
import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from aiohttp import ClientWebSocketResponse, WSMsgType, WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

from housemind.brain.chat import Chat
from housemind.brain.notify import Kind
from housemind.core.clock import SimulatedClock
from housemind.runtime import HouseMind
from housemind.server.web import create_app
from tests.test_notify import start

WHO = "demo-user-1"


class PhoneInHand:
    """A phone, as the app will be: it keeps the messages by their number."""

    def __init__(self, ws: ClientWebSocketResponse) -> None:
        self.ws = ws
        self.messages: dict[int, dict[str, Any]] = {}
        self.rev = 0
        self.got: list[dict[str, Any]] = []
        self.asked = 0

    async def hello(self, **extra: Any) -> dict[str, Any]:
        await self.ws.send_json({"type": "hello", "protocol": 1, "language": "nl", **extra})
        return await self.until("welcome")

    def _take(self, message: dict[str, Any]) -> None:
        for one in (
            *message.get("messages", ()),
            *([message["message"]] if "message" in message else ()),
        ):
            self.messages[one["id"]] = one
            self.rev = max(self.rev, one["rev"])

    async def until(self, kind: str, within: float = 5) -> dict[str, Any]:
        async with asyncio.timeout(within):
            while True:
                part = await self.ws.receive()
                assert part.type is WSMsgType.TEXT, part
                message = json.loads(part.data)
                self.got.append(message)
                self._take(message)
                if message["type"] == kind:
                    return dict(message)

    async def quiet(self) -> None:
        """Nothing more comes."""
        try:
            await self.until("nothing", 0.1)
        except TimeoutError:
            return

    async def say(self, text: str, n: str | None = None) -> bool:
        self.asked += 1
        await self.ws.send_json({"type": "say", "n": n or f"phone-1-{self.asked:04}", "text": text})
        return bool((await self.until("done"))["ok"])

    async def tap(self, message: int, button: str) -> bool:
        self.asked += 1
        n = f"phone-1-{self.asked:04}"
        await self.ws.send_json({"type": "tap", "n": n, "message": message, "button": button})
        return bool((await self.until("done"))["ok"])

    def last_tone(self) -> str:
        return str(self.last["tone"]) if self.messages else ""

    @property
    def last(self) -> dict[str, Any]:
        return self.messages[max(self.messages)]

    def button(self, label: str) -> tuple[int, str]:
        for number in sorted(self.messages, reverse=True):
            for button in self.messages[number].get("buttons", ()):
                if button["label"] == label:
                    return number, button["id"]
        raise AssertionError((label, self.messages))


@asynccontextmanager
async def house(
    tmp_path: Path, levels: dict[int, int]
) -> AsyncIterator[tuple[HouseMind, SimulatedClock, Any, Any]]:
    hm, clock, ha = await start(tmp_path, levels)
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:

        async def phone(who: str = WHO, secret: str | None = None) -> PhoneInHand:
            headers = {
                "Authorization": f"Bearer {secret or await hm.integration_secret()}",
                "X-HouseMind-User": who,
            }
            return PhoneInHand(await client.ws_connect("/integration/phone", headers=headers))

        yield hm, clock, ha, phone
    await hm.stop()


async def _kept(hm: HouseMind) -> list[Any]:
    await hm.chat.saved()
    return await hm.db.fetchall("SELECT * FROM chat ORDER BY id")


async def _raise(hm: HouseMind, topic: str = "house:left_on", **extra: Any) -> None:
    assert hm.world is not None
    await hm._raise(
        Kind.IMPORTANT,
        topic,
        "notify.open_when_away",
        {"device": "Achterdeur"},
        hm.world.look(hm.clock.now()),
        concerns=f"user:{WHO}",
        **extra,
    )


async def test_only_home_assistant_brings_a_phone_and_says_whose(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (_hm, _clock, _ha, phone):
        for who, secret, status in ((WHO, "wrong", 401), ("nobody", None, 403), ("", None, 403)):
            with pytest.raises(WSServerHandshakeError) as refused:
                await phone(who, secret)
            assert refused.value.status == status


async def test_a_question_and_its_answer(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (hm, _clock, _ha, phone):
        mine = await phone()
        welcome = await mine.hello()
        assert welcome["name"] == "Vesta" and welcome["line"] and welcome["messages"] == []
        assert await mine.say("Doe het licht in de woonkamer aan")
        await mine.quiet()
        asked, answer = (mine.messages[n] for n in sorted(mine.messages))
        assert asked["mine"] and asked["state"] == "done" and asked["client"] == "phone-1-0001"
        assert not answer["mine"] and answer["text"]
        # The Logboek has it, and says that it was on the phone (E11.57).
        row = await hm.db.fetchone("SELECT channel, user_id FROM conversations")
        assert row is not None and (row["channel"], row["user_id"]) == ("phone", WHO)
        # Nothing of the house goes along: no ids of devices or rooms (E11.59).
        assert "light." not in json.dumps(mine.got) and "area" not in json.dumps(mine.got)


async def test_what_came_twice_is_done_once(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (hm, _clock, _ha, phone):
        mine = await phone()
        await mine.hello()
        assert await mine.say("Hoe is het in huis?", "the-same-number")
        assert await mine.say("Hoe is het in huis?", "the-same-number")
        await mine.quiet()
        assert len([m for m in mine.messages.values() if m["mine"]]) == 1
        row = await hm.db.fetchone("SELECT count(*) AS n FROM conversations")
        assert row is not None and row["n"] == 1


async def test_a_phone_that_was_away_hears_what_it_missed(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (hm, _clock, _ha, phone):
        first = await phone()
        await first.hello()
        await _raise(hm, "house:one", actions=(("yes", "notify.answer.yes"),))
        await first.until("message")
        await first.ws.close()
        await _raise(hm, "house:two")
        await hm._resolve("house:one")
        again = await phone()
        again.messages, again.rev = first.messages, first.rev
        welcome = await again.hello(rev=first.rev)
        assert not welcome["fresh"] and len(welcome["messages"]) == 2
        old, new = (again.messages[n] for n in sorted(again.messages))
        assert old["state"] == "over" and "buttons" not in old  # solved meanwhile
        assert new["tone"] == "important" and "Achterdeur" in new["text"]
        # Another HouseMind than before: what the phone still had goes.
        assert (await (await phone()).hello(rev=10_000))["fresh"]


async def test_a_long_time_away_comes_in_pages(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (hm, _clock, _ha, phone):
        for n in range(130):
            hm.chat.add(WHO, f"bericht {n}")
        new = await phone()
        welcome = await new.hello()
        assert [m["text"] for m in welcome["messages"]][-1] == "bericht 129"
        assert len(welcome["messages"]) == 50 and welcome["more"]
        await new.ws.send_json({"type": "older", "before": welcome["messages"][0]["id"]})
        assert (await new.until("older"))["messages"][-1]["text"] == "bericht 79"
        back = await phone()
        await back.hello(rev=5)
        while len(back.messages) != 125:
            await back.until("missed")
        assert back.got[-1]["more"] is False


async def test_her_question_has_buttons_and_an_old_one_does_nothing(tmp_path: Path) -> None:
    """A big command waits for a yes (E10.44), also here; five minutes later that yes is over."""
    async with house(tmp_path, {1: 3}) as (_hm, clock, ha, phone):
        mine = await phone()
        await mine.hello()
        for entity_id in [e for e in ha.states if e.startswith("light.")]:
            await ha.simulate(entity_id, "on")
        await mine.say("Doe alle lampen in huis uit")
        await mine.quiet()
        number, yes = mine.button("Ja")
        assert not [c for c in ha.calls if c[0] == "light.turn_off"]
        assert await mine.tap(number, yes)
        await mine.quiet()
        assert mine.messages[number]["picked"] == "Ja" and "buttons" not in mine.messages[number]
        assert [c for c in ha.calls if c[0] == "light.turn_off"]
        assert not await mine.tap(number, yes)  # once is enough

        ha.calls.clear()
        await mine.say("Doe alle lampen in huis aan")
        await mine.quiet()
        number, yes = mine.button("Ja")
        await clock.advance(360)
        before = len(ha.calls)
        assert not await mine.tap(number, yes)
        await mine.quiet()
        assert not [c for c in ha.calls[before:] if c[0] == "light.turn_on"]
        assert mine.last["tone"] == "note" and "opnieuw" in mine.last["text"]


async def test_a_button_nobody_offered_does_nothing(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3, 2: 3}) as (hm, _clock, _ha, phone):
        await hm.chat.came_by(WHO)
        await _raise(hm, "house:cooking:x", actions=(("yes", "notify.answer.yes"),))
        mine, other = await phone(), await phone("demo-user-2")
        await mine.hello()
        await other.hello()
        number, yes = mine.button("Ja")
        assert not other.messages  # a message for one person is that person's
        assert not await other.tap(number, yes)
        assert not await mine.tap(number, "HM|1|yes|0000000000000000")
        assert not await mine.tap(number, "undo:1")
        for kind in ("house_setting", "factory_reset", "set_level", "snapshot"):
            await mine.ws.send_json({"type": kind, "n": "phone-1-9999", "key": "x", "value": 1})
        await mine.quiet()
        assert not [m for m in mine.got if m["type"] == "done" and m["n"] == "phone-1-9999"]


async def test_a_question_answered_elsewhere_is_over_here(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (hm, _clock, _ha, phone):
        mine, second = await phone(), await phone()
        await mine.hello()
        await second.hello()
        await _raise(hm, "house:cooking:x", actions=(("yes", "notify.answer.yes"),))
        await mine.until("message")
        number, _ = mine.button("Ja")
        await hm._resolve("house:cooking:x")
        await mine.until("message")
        await second.quiet()
        for one in (mine, second):  # on every phone of this person
            assert one.messages[number]["state"] == "over"


async def test_who_has_no_app_gets_no_messages_there(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (hm, clock, _ha, phone):
        await _raise(hm, "house:one")
        assert not await _kept(hm)
        mine = await phone()
        await mine.hello()
        await mine.ws.close()
        await _raise(hm, "house:two")  # "Achterdeur" for who came by
        assert len(await _kept(hm)) == 1
        await clock.advance(8 * 24 * 3600)  # the app was not opened for more than a week
        assert not hm.chat.uses(WHO)


async def test_signed_out_and_forget_me(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (hm, _clock, _ha, phone):
        mine = await phone()
        await mine.hello()
        await mine.say("Hoe is het in huis?")
        await hm.chat.saved()
        assert next(m["text"] for m in (await hm.export_me(WHO))["phone_app"]).startswith("Hoe is")
        assert await hm.forget_me(WHO)
        await mine.until("cleared")  # the phone hears it too
        assert (await mine.ws.receive()).type is WSMsgType.CLOSE
        assert not await _kept(hm) and not hm.chat.uses(WHO)
        # Nothing brings the person back: no update of the house, and nobody else's phone.
        await hm._notify()
        other = await phone("demo-user-2")
        await other.hello()
        await asyncio.sleep(0.05)
        assert not await hm.db.fetchall("SELECT * FROM people WHERE user_id = ?", (WHO,))
        assert WHO not in json.dumps(await hm.db.get_setting("phones"))


async def test_an_app_that_is_too_old_is_told_so(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (_hm, _clock, _ha, phone):
        mine = await phone()
        await mine.ws.send_json({"type": "hello", "protocol": 0, "language": "nl"})
        assert "Werk de app bij" in (await mine.until("old"))["text"]


async def test_a_message_that_is_spoken(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (_hm, _clock, ha, phone):
        heard: list[tuple[int, str]] = []

        async def listen(audio: bytes, language: str) -> str | None:
            heard.append((len(audio), language))
            return "Hoe is het in huis?" if len(heard) == 1 else ""

        ha.speech_to_text = listen
        mine = await phone()
        await mine.hello()
        second = base64.b64encode(bytes(32_000)).decode()

        async def speak(n: str, parts: list[str]) -> None:
            for number, part in enumerate(parts, start=1):
                last = number == len(parts)
                await mine.ws.send_json({"type": "sound", "n": n, "part": part, "last": last})
            await mine.until("done")
            await mine.quiet()

        await speak("spoken-0001", [second] * 3)
        said, answer = (mine.messages[n] for n in sorted(mine.messages))
        assert said["mine"] and said["text"] == "Hoe is het in huis?" and said["state"] == "done"
        assert not answer["mine"] and heard == [(96_000, "nl")]
        await speak("spoken-0001", [second])  # it came twice: heard and done once
        assert len(heard) == 1 and len(mine.messages) == 2
        await speak("spoken-0002", [second])  # nothing to be understood: she says so
        assert mine.last["tone"] == "note" and len(heard) == 2
        await speak("spoken-0003", ["", "no base64 !", "AAAA"])
        assert len(heard) == 2 and mine.last["tone"] == "note"  # too short to be anything
        await speak("spoken-0004", [second] * 70)
        assert heard[-1][0] == 60 * 32_000  # at most a minute


def test_home_assistant_finds_the_way_back_to_the_app() -> None:
    """Signing in with an app of its own (E11.62): Home Assistant reads the first 10 KB of the
    page the app names, and calls back only what is declared there."""
    page = (Path(__file__).resolve().parents[1] / "docs" / "phone" / "index.html").read_bytes()
    assert b'<link rel="redirect_uri" href="housemind://signed-in">' in page[:10_000]


# -- what a second look found (28-12-2026) -------------------------------------------------------


async def test_a_notice_comes_once(tmp_path: Path) -> None:
    """Vesta also says an important message of the house herself, on an open screen. In the
    conversation it is there already, with its buttons."""
    async with house(tmp_path, {1: 3}) as (hm, _clock, _ha, phone):
        mine = await phone()
        await mine.hello()
        assert hm.world is not None
        seen = hm.world.look(hm.clock.now())
        await hm._raise(
            Kind.IMPORTANT, "house:x", "notify.open_when_away", {"device": "Achterdeur"}, seen
        )
        await mine.until("message")
        await mine.quiet()
        assert len(mine.messages) == 1


async def test_an_emergency_waits_for_no_disk(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (hm, _clock, ha, phone):
        mine = await phone()
        await mine.hello()

        async def full(*_: Any) -> Any:
            raise sqlite3.OperationalError("database or disk is full")

        good, hm.db.transaction = hm.db.transaction, full  # type: ignore[method-assign, assignment]
        await ha.simulate("binary_sensor.kitchen_smoke", "on")
        async with asyncio.timeout(2):
            while mine.last_tone() != "emergency":
                await mine.until("message")
        # Solved: over on the phone too, still without a disk.
        await ha.simulate("binary_sensor.kitchen_smoke", "off")
        async with asyncio.timeout(2):
            while mine.messages[min(mine.messages)].get("state") != "over":
                await mine.until("message")
        hm.db.transaction = good  # type: ignore[method-assign]
        # A phone that comes back hears it all the same: memory knows what the disk does not.
        again = await phone()
        assert (await again.hello())["messages"][0]["tone"] == "emergency"
        assert hm.chat._saver is not None
        hm.chat._saver.cancel()


async def test_who_has_only_this_app_hears_new_facts(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (hm, _clock, ha, phone):
        ha.notify_services.clear()  # no phone with the app of Home Assistant
        await hm._refresh_people()
        mine = await phone()
        await mine.hello()
        await _raise(hm, "house:x")
        await mine.until("message")
        assert hm.router is not None
        now = hm.clock.now()
        await hm.router.refresh("house:x", {"device": "Voordeur"}, hm._people, now, now)
        await mine.until("message")
        assert len(mine.messages) == 1 and "Voordeur" in mine.last["text"]


async def test_a_line_that_falls_away_halfway_a_spoken_message(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (_hm, _clock, ha, phone):
        second = base64.b64encode(bytes(32_000)).decode()
        ha.heard = ["Hoe is het in huis?"]
        first = await phone()
        await first.hello()
        for _ in range(3):
            await first.ws.send_json({"type": "sound", "n": "spoken-0001", "part": second})
        await first.ws.close()
        again = await phone()
        await again.hello()
        for number in range(5):
            await again.ws.send_json(
                {"type": "sound", "n": "spoken-0001", "part": second, "last": number == 4}
            )
        await again.until("done")
        assert ha.listened == [5 * 32_000]


async def test_housemind_that_stops_halfway_an_answer(tmp_path: Path) -> None:
    """Whether it was done nobody knows: it is not done again by itself, and the phone sees that
    nothing came of it."""
    async with house(tmp_path, {1: 3}) as (hm, clock, _ha, phone):
        mine = await phone()
        await mine.hello()
        waits = asyncio.Event()

        async def long(*_: Any, **__: Any) -> dict[str, Any]:
            await waits.wait()
            return {"text": "nooit"}

        hm.talk = long  # type: ignore[method-assign]
        n = "phone-1-0001"
        await mine.ws.send_json({"type": "say", "n": n, "text": "Vertel eens iets"})
        await mine.until("message")
        assert mine.last["state"] == "arrived"
        assert (await _kept(hm))[0]["state"] == "arrived"  # on the disk before it said so
        next_time = Chat(hm.db, clock)
        await next_time.load()
        message = next_time._messages[mine.last["id"]]
        assert message.state == "lost" and message.rev > mine.rev
        await next_time.saved()


async def test_no_page_of_housemind_opens_on_a_phone(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 4}) as (hm, _clock, _ha, phone):
        mine = await phone()
        await mine.hello()
        for question in ("Ben je klaar voor autonomie?", "Waar stel ik de taal in?"):
            assert await mine.say(question)
            await mine.quiet()
            assert "buttons" not in mine.last and "openen" not in mine.last["text"], mine.last
        view = (("view", "notify.answer.view"), ("no", "notify.answer.no"))
        await _raise(hm, "tidy:x", actions=view)
        await mine.until("message")
        assert [b["label"] for b in mine.last["buttons"]] == ["Nee"]


async def test_stopping_waits_for_no_phone(tmp_path: Path) -> None:
    hm, _clock, _ha = await start(tmp_path, {1: 3})
    server = TestServer(create_app(hm, tmp_path, ingress_only=False))
    async with TestClient(server) as client:
        headers = {
            "Authorization": f"Bearer {await hm.integration_secret()}",
            "X-HouseMind-User": WHO,
        }
        mine = PhoneInHand(await client.ws_connect("/integration/phone", headers=headers))
        await mine.hello()
        async with asyncio.timeout(3):
            await server.close()
    await hm.stop()


async def test_a_warning_is_answered_while_she_thinks(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (hm, _clock, _ha, phone):
        mine = await phone()
        await mine.hello()
        waits = asyncio.Event()
        ordinary = hm.talk

        async def long(*args: Any, **more: Any) -> dict[str, Any]:
            await waits.wait()
            return await ordinary(*args, **more)

        hm.talk = long  # type: ignore[method-assign]
        await mine.ws.send_json({"type": "say", "n": "phone-1-long", "text": "Vertel eens iets"})
        await mine.until("writing")
        await _raise(hm, "vacation_suggestion", actions=(("no", "notify.answer.no"),))
        await mine.until("message")
        assert await mine.tap(*mine.button("Nee"))  # not after the answer that still comes
        waits.set()
        done = await mine.until("done")
        assert done["n"] == "phone-1-long" and done["ok"]


async def test_her_dots_stop_on_every_phone(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (_hm, _clock, _ha, phone):
        mine, second = await phone(), await phone()
        await mine.hello()
        await second.hello()
        await mine.say("Hoe is het in huis?")
        assert (await second.until("writing")) == {"type": "writing", "text": ""}
        assert (await second.until("writing")) == {"type": "writing"}


async def test_signing_out_on_one_phone_leaves_the_other(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (hm, _clock, _ha, phone):
        mine, second = await phone(), await phone()
        await mine.hello(phone="one")
        await second.hello(phone="two")
        await second.ws.close()  # in a pocket
        await mine.ws.send_json({"type": "bye", "phone": "one"})
        await mine.ws.receive()
        assert hm.chat.uses(WHO)
        await hm.chat.signed_out(WHO, "two")
        assert not hm.chat.uses(WHO)


async def test_more_than_a_person_taps_is_told_so(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (_hm, _clock, _ha, phone):
        mine = await phone()
        await mine.hello()
        for number in range(25):
            await mine.ws.send_json({"type": "tap", "n": f"tap-{number:05}", "message": 1})
        answers = [await mine.until("done") for _ in range(25)]
        assert {a["n"] for a in answers} == {f"tap-{number:05}" for number in range(25)}


async def test_who_locks_the_phone_for_a_moment_can_still_say_yes(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (hm, clock, ha, phone):
        mine = await phone()
        await mine.hello()
        for entity_id in [e for e in ha.states if e.startswith("light.")]:
            await ha.simulate(entity_id, "on")
        await mine.say("Doe alle lampen in huis uit")
        await mine.quiet()
        await mine.ws.close()
        await clock.advance(60)
        again = await phone()
        await again.hello()
        assert await again.tap(*again.button("Ja"))
        assert [c for c in ha.calls if c[0] == "light.turn_off"]
        # A phone that is away is no screen: nothing is worked out for it.
        await again.ws.close()
        await asyncio.sleep(0.05)
        assert not hm.chat.lines
