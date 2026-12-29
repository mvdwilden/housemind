"""A notice on the iPhone while the phone app is closed (E11.65, design 180): through Apple with
its text locked, once, and through the Home Assistant app when that does not work."""

from __future__ import annotations

import asyncio
import base64
import json
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from housemind.brain import notify as notifying
from housemind.brain import push as pushing
from housemind.brain.notify import Kind
from housemind.brain.push import inside, phone_of
from housemind.parts import phone_app
from housemind.runtime import HouseMind
from housemind.server import views
from housemind.support import apple as line_to_apple
from housemind.support.apple import Apple, AppleKey
from tests.fake_apple import KEY_ID, TEAM_ID, FakeApple, fake_apple, key_file
from tests.test_phone_line import WHO, PhoneInHand, _raise, house

TOKEN = "ab" * 32
HOT = {"name": "Stopcontact", "temperature": {"degrees": 104, "digits": 0}}
YES = (("yes", "notify.answer.yes"), ("no", "notify.answer.no"))


async def until(true: Callable[[], bool]) -> None:
    for _ in range(500):
        if true():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it did not happen")


@dataclass
class There:
    hm: HouseMind
    clock: Any
    ha: Any
    phone: Any
    apple: FakeApple
    key: str  # of the first phone

    async def closed(self, token: str = TOKEN, name: str = "one", **extra: Any) -> None:
        """The app was opened, said where its phone is, and is closed again."""
        mine = await self.open(token, name, **extra)
        await mine.ws.close()
        await until(lambda: not self.hm.chat.lines)

    async def open(self, token: str = TOKEN, name: str = "one", **extra: Any) -> PhoneInHand:
        mine: PhoneInHand = await self.phone()
        told = {"token": token, "key": self.key, **extra}
        await mine.hello(phone=name, push=told, looking=True)
        if mine.rev:  # it shows the conversation, and takes its own notices away
            await mine.ws.send_json({"type": "got", "rev": mine.rev})
        return mine

    async def sent(self) -> None:
        """Everything that was on its way arrived, or went another way."""
        async with asyncio.timeout(15):
            await self.hm.push.settled()

    @property
    def by_ha(self) -> list[tuple[str, str]]:
        return [(title, message) for _, title, message, _ in self.ha.notifications]


@pytest.fixture(autouse=True)
def _no_second_try(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(notifying, "ONCE_MORE_S", ())  # minutes; the tests about it set it


@asynccontextmanager
async def there(tmp_path: Path, levels: dict[int, int] | None = None) -> AsyncIterator[There]:
    pem, keeps = key_file()
    async with fake_apple(keeps) as (apple, line), house(tmp_path, levels or {1: 3}) as found:
        hm, clock, ha, phone = found
        hm.push.apple = line
        assert hm.push.configure(pem, KEY_ID, TEAM_ID) == ""
        yield There(hm, clock, ha, phone, apple, base64.b64encode(os.urandom(32)).decode())


async def test_the_text_goes_locked_and_only_the_phone_opens_it(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()
        await _raise(house_.hm, actions=YES)
        await house_.sent()
        (sent,) = house_.apple.sent
        assert sent.token == TOKEN and not sent.test
        assert sent.headers["apns-push-type"] == "alert" and sent.headers["apns-priority"] == "10"
        assert sent.level == "active" and sent.body["aps"]["sound"] == "default"
        assert sent.body["aps"]["mutable-content"] == 1
        # What Apple can read says nothing about the house.
        assert b"Achterdeur" not in sent.raw and set(sent.body) == {"aps", "message", "box"}
        assert sent.body["aps"]["alert"] == {"title": "HouseMind", "loc-key": "push.new"}
        opened = sent.opened(house_.key)
        assert "Achterdeur" in opened["text"] and opened["title"].startswith("Vesta")
        assert [b["label"] for b in opened["buttons"]] == ["Ja", "Nee"]
        number = opened["message"]
        assert sent.headers["apns-collapse-id"] == f"m{number}" and sent.body["message"] == number
        # Once: not through the Home Assistant app too (E11.60).
        assert house_.by_ha == []
        # Each time with another number: two the same texts do not look the same.
        await _raise(house_.hm, "house:again", actions=YES)
        await house_.sent()
        assert house_.apple.sent[1].body["box"][:16] != sent.body["box"][:16]
        assert house_.apple.connections == 1  # over the same line


async def test_whoever_looks_at_the_conversation_gets_no_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with there(tmp_path) as house_:
        mine = await house_.open()
        await _raise(house_.hm, "house:one")
        await mine.until("message")
        await mine.ws.send_json({"type": "got", "rev": mine.rev})
        await house_.sent()
        assert house_.apple.sent == [] and house_.by_ha == []
        # It says that it is open and shows nothing: nobody is there after all (B-731).
        monkeypatch.setattr(pushing, "SEEN_S", 0.2)
        await _raise(house_.hm, "house:two")
        await house_.sent()
        assert len(house_.apple.sent) == 1
        # The app goes to the background: from then on at once.
        await mine.ws.send_json({"type": "looking", "on": False})
        await mine.quiet()
        assert not house_.hm.chat.looking(WHO)
        await _raise(house_.hm, "house:three")
        await house_.sent()
        assert len(house_.apple.sent) == 2


async def test_an_emergency_goes_along_both_and_waits_for_nobody(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        mine = await house_.open()  # also while the app is open
        async with asyncio.timeout(2):
            await house_.ha.simulate("binary_sensor.kitchen_smoke", "on")
            await until(lambda: bool(house_.apple.alerts))
        assert house_.apple.alerts[0].level == "time-sensitive"
        assert any("nood" in title for title, _ in house_.by_ha)
        assert "Rook" in house_.apple.alerts[0].opened(house_.key)["text"]
        # Still going on after two minutes, and nobody reacted: once more, with its sound.
        hm, before = house_.hm, len(house_.apple.alerts)
        assert hm.router is not None
        topic = next(t for t in hm._raised if t.startswith("smoke") or "smoke" in t)
        await hm.router.remind(topic, hm._people, hm.clock.now(), hm.clock.now())
        await until(lambda: len(house_.apple.alerts) == before + 1)
        assert house_.apple.alerts[-1].level == "time-sensitive"
        # Over: in its place comes, without a sound, that it is over.
        await house_.ha.simulate("binary_sensor.kitchen_smoke", "off")
        await house_.sent()
        first, last = house_.apple.alerts[0], house_.apple.alerts[-1]
        assert last.headers["apns-collapse-id"] == first.headers["apns-collapse-id"]
        assert last.level == "passive" and "sound" not in last.body["aps"]
        assert last.opened(house_.key)["text"].startswith("Voorbij: ")
        assert "buttons" not in last.opened(house_.key)
        await mine.ws.close()


async def test_new_facts_come_quietly_and_an_answer_takes_it_away(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()
        await _raise(house_.hm, "house:x", actions=YES)
        await house_.sent()
        hm = house_.hm
        assert hm.router is not None
        now = hm.clock.now()
        await hm.router.refresh("house:x", {"device": "Voordeur"}, hm._people, now, now)
        await house_.sent()
        first, second = house_.apple.sent
        assert second.level == "passive" and "sound" not in second.body["aps"]
        assert second.headers["apns-collapse-id"] == first.headers["apns-collapse-id"]
        opened = second.opened(house_.key)
        assert "Voordeur" in opened["text"] and opened["title"].startswith("Vesta")
        await hm._resolve("house:x")
        await house_.sent()
        gone = house_.apple.sent[-1]
        assert gone.background and gone.body == {
            "aps": {"content-available": 1},
            "gone": [first.body["message"]],
        }
        assert gone.headers["apns-priority"] == "5"
        assert house_.by_ha == []


async def test_what_was_seen_in_the_app_comes_no_second_time(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()
        await _raise(house_.hm, "house:x")
        await house_.sent()
        await house_.closed()  # opened, looked, closed: the app took its notices away
        hm = house_.hm
        assert hm.router is not None
        now = hm.clock.now()
        await hm.router.refresh("house:x", {"device": "Voordeur"}, hm._people, now, now)
        await hm._resolve("house:x")
        await house_.sent()
        assert len(house_.apple.sent) == 1


async def test_a_no_of_apple_goes_through_home_assistant(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()
        house_.apple.says = lambda _: (503, "ServiceUnavailable")
        await _raise(house_.hm, "house:x")
        await house_.sent()
        assert len(house_.by_ha) == 1 and "Achterdeur" in house_.by_ha[0][1]
        row = await house_.hm.db.fetchone("SELECT delivered FROM notifications")
        assert row is not None and json.loads(row["delivered"])[WHO] == "push"
        # From then on it is a message of that app: over there means off that phone.
        cleared: list[str] = []
        real = house_.ha.notify

        async def notify(service: str, title: str, message: str, data: Any) -> None:
            if message == "clear_notification":
                cleared.append(data["tag"])
            await real(service, title, message, data)

        house_.ha.notify = notify
        await house_.hm._resolve("house:x")
        assert cleared == ["house:x"]
        # It is up again: the next one goes through Apple.
        house_.apple.says = lambda _: (200, "")
        await _raise(house_.hm, "house:y")
        await house_.sent()
        assert len(house_.by_ha) <= 1 and house_.apple.sent[-1].opened(house_.key)


async def test_an_apple_that_says_nothing_holds_up_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()
        monkeypatch.setattr(line_to_apple, "ANSWER_S", 0.3)
        house_.apple.says = lambda _: None
        async with asyncio.timeout(0.25):
            await _raise(house_.hm, "house:x")  # the house goes on at once
        assert house_.by_ha == []
        await house_.sent()
        assert len(house_.by_ha) == 1
        # Answered while Apple thought about it: then not on the other phone either (E10.32).
        await _raise(house_.hm, "house:y")
        await house_.hm._resolve("house:y")
        await house_.sent()
        assert not any("house:y" in str(n) for n in house_.ha.notifications)


async def test_no_line_at_all(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()
        house_.hm.push.apple = Apple("localhost", "localhost", 1)  # nothing listens there
        await _raise(house_.hm, "house:x")
        await house_.sent()
        assert len(house_.by_ha) == 1


async def test_a_phone_that_is_gone(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()
        house_.apple.says = lambda _: (410, "Unregistered")
        await _raise(house_.hm, "house:x")
        await house_.sent()
        assert len(house_.by_ha) == 1 and not house_.hm.push.reaches(WHO)
        await _raise(house_.hm, "house:y")  # not asked again
        await house_.sent()
        assert len(house_.apple.sent) == 1 and len(house_.by_ha) == 2
        house_.apple.says = lambda _: (200, "")
        await house_.closed(token="cd" * 32)  # the app opens: it has a new place at Apple
        await _raise(house_.hm, "house:z")
        await house_.sent()
        assert house_.apple.sent[-1].token == "cd" * 32 and len(house_.by_ha) == 2


async def test_an_app_from_xcode_has_another_address(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()  # it says it comes from the shop, and it does not
        house_.apple.says = lambda s: (200, "") if s.test else (400, "BadDeviceToken")
        await _raise(house_.hm, "house:x")
        await house_.sent()
        assert [s.test for s in house_.apple.sent] == [False, True] and house_.by_ha == []
        await _raise(house_.hm, "house:y")
        await house_.sent()
        assert [s.test for s in house_.apple.sent] == [False, True, True]


async def test_two_phones_and_one_that_may_not_show_notices(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()
        await house_.closed(token="cd" * 32, name="two")
        await _raise(house_.hm, "house:x")
        await house_.sent()
        assert {s.token for s in house_.apple.sent} == {TOKEN, "cd" * 32}
        for name in ("one", "two"):  # switched off in the settings of the phone
            mine = await house_.phone()
            await mine.hello(phone=name, push=None)
            await mine.ws.close()
        assert not house_.hm.push.reaches(WHO)
        await _raise(house_.hm, "house:y")
        await house_.sent()
        assert len(house_.apple.sent) == 2 and len(house_.by_ha) == 1


async def test_a_key_apple_does_not_take(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        hm = house_.hm
        await hm.db.execute(
            "INSERT OR IGNORE INTO people(user_id, level, created) VALUES('x',1,'')"
        )
        await house_.closed()
        assert hm.push.configure(key_file()[0], KEY_ID, TEAM_ID) == ""  # of another account
        await _raise(hm, "house:x")
        await house_.sent()
        await hm.settled()
        assert hm.push.trouble == "key" and phone_app.TOPIC in hm._raised
        assert len([m for _, m in house_.by_ha if "Achterdeur" in m]) == 1
        assert len([m for _, m in house_.by_ha if "Apple" in m]) == 1
        # Not asked with every message, and said once.
        before = len(house_.apple.sent)
        await _raise(hm, "house:y")
        await house_.sent()
        assert len(house_.apple.sent) == before
        assert (view := phone_app.view(hm, WHO)) is not None and view["status"] == "key"
        # After an hour it tries once more; does it work, then the message goes by itself.
        await house_.clock.advance(3700)
        assert hm.push.reaches(WHO)
        pem, house_.apple.keeps = key_file()
        assert hm.push.configure(pem, KEY_ID, TEAM_ID) == ""
        await hm.settled()
        assert phone_app.TOPIC not in hm._raised


async def test_an_answer_that_comes_when_the_phone_is_away(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        mine = await house_.open()
        await mine.ws.send_json({"type": "looking", "on": False})
        assert await mine.say("Doe het licht in de woonkamer aan")
        await house_.sent()
        (sent,) = house_.apple.sent
        opened = sent.opened(house_.key)
        assert opened["title"] == "Vesta" and opened["text"] == mine.last["text"]


async def test_what_the_app_cannot_do_comes_through_home_assistant(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()
        await _raise(house_.hm, "house:page", actions=(("choose", "notify.answer.yes"),))
        await _raise(house_.hm, "house:camera", push={"image": "/api/camera_proxy/camera.x"})
        await house_.sent()
        assert house_.apple.sent == [] and len(house_.by_ha) == 2
        assert len(house_.hm.chat._messages) == 2  # in the conversation all the same


async def test_a_button_under_a_notice_is_a_tap_in_the_conversation(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()
        await _raise(house_.hm, "house:x", actions=(("seen", "notify.answer.yes"),))
        await house_.sent()
        opened = house_.apple.sent[0].opened(house_.key)
        mine = await house_.phone()
        await mine.hello(phone="one", looking=False)  # opened by the button, nobody looks
        assert await mine.tap(opened["message"], opened["buttons"][0]["id"])
        await house_.sent()
        assert house_.apple.sent[-1].body.get("gone") == [opened["message"]]


async def test_a_button_that_comes_twice_is_done_once(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        mine = await house_.open()
        await _raise(house_.hm, "house:x", actions=(("seen", "notify.answer.yes"),))
        await mine.until("message")
        number, button = mine.button("Ja")
        tap = {"type": "tap", "n": "the-same-number", "message": number, "button": button}
        for _ in range(2):  # the line fell away before the first answer
            await mine.ws.send_json(tap)
            assert (await mine.until("done"))["ok"]
        await mine.quiet()
        assert mine.messages[number]["picked"] == "Ja"
        assert len(mine.messages) == 1  # and nobody hears that it is over


async def test_signed_out_and_forgotten(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        hm = house_.hm
        mine = await house_.open()
        await mine.ws.send_json({"type": "bye", "phone": "one"})
        await until(lambda: not hm.chat.lines)
        assert not hm.push.phones(WHO)
        await house_.closed()
        await _raise(hm, "house:x")
        await house_.sent()
        assert hm.push.phones(WHO) == 1 and TOKEN in (hm.ai.keys.get(pushing.PHONES) or "")
        assert await hm.forget_me(WHO)
        await house_.sent()
        assert house_.apple.sent[-1].background  # what still stood there goes
        assert not hm.push.phones(WHO) and hm.ai.keys.get(pushing.PHONES) is None
        assert TOKEN not in json.dumps(await hm.export_me(WHO))


async def test_the_key_and_the_phones_survive_a_restart(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()
        push = house_.hm.push
        push.key, push._phones = None, {}
        await push.load()
        assert push.reaches(WHO) and push.key is not None and push.key.team_id == TEAM_ID  # type: ignore[unreachable]
        # Nothing of it is in the database, so not in a copy or the diagnostics either.
        rows = await house_.hm.db.fetchall("SELECT key, value FROM settings")
        assert TOKEN not in str([tuple(r) for r in rows])


async def test_the_settings_are_for_administrators_and_never_show_the_key(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        hm = house_.hm
        await house_.closed()
        shown = (await views.house_settings(hm, "nl", WHO))["phoneApp"]
        (listed,) = shown.pop("list")
        assert listed["person"] == WHO and listed["phone"] == "one" and listed["seen"]
        assert shown == {
            "status": "on",
            "hasKey": True,
            "keyId": KEY_ID,
            "teamId": TEAM_ID,
            "phones": 1,
            "mine": 1,
        }
        good = hm.push.key
        assert good is not None
        assert hm.push.configure("something else", KEY_ID, TEAM_ID) == "key"
        assert hm.push.configure("", "short", TEAM_ID) == "key_id"
        assert hm.push.configure("", KEY_ID, "TEAM-12345") == "team_id"
        assert hm.push.key is good  # a mistake leaves what was there
        assert hm.push.configure("", KEY_ID, "TEAM123457") == ""  # only the number of the team
        assert hm.push.key.pem == good.pem and good.pem not in repr(hm.push.key)
        hm.push.forget_key()
        assert not hm.push.reaches(WHO)
        assert (view := phone_app.view(hm, WHO)) is not None and view["status"] == "no_key"


async def test_a_house_without_the_app_sees_nothing_of_it(tmp_path: Path) -> None:
    async with house(tmp_path, {1: 3}) as (hm, _clock, _ha, _phone):
        assert (await views.house_settings(hm, "nl", WHO))["phoneApp"] is None


async def test_a_notice_to_try(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        hm = house_.hm
        assert await phone_app.try_out(hm, WHO, "nl") == "no_phone"
        await house_.closed()
        assert await phone_app.try_out(hm, WHO, "nl") == "sent"
        assert "proefmelding" in house_.apple.sent[-1].opened(house_.key)["text"]
        house_.apple.says = lambda _: (500, "InternalServerError")
        assert await phone_app.try_out(hm, WHO, "nl") == "failed"
        house_.apple.says = lambda _: (403, "InvalidProviderToken")
        assert await phone_app.try_out(hm, WHO, "nl") == "key"


async def test_a_line_that_apple_closed_and_many_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    pem, keeps = key_file()
    key = AppleKey(pem, KEY_ID, TEAM_ID)
    headers = {
        "authorization": f"bearer {key.signed()}",
        "apns-topic": pushing.APP,
        "apns-push-type": "alert",
        "apns-expiration": "9999999999",
    }
    body = b'{"aps":{"alert":{}}}'
    async with fake_apple(keeps) as (apple, line):
        apple.at_once = 1  # Apple allows one at a time until it knows the pass
        replies = await asyncio.gather(
            *(line.send(f"{n:064x}", headers, body, test=False) for n in range(8))
        )
        assert all(r.ok for r in replies) and apple.connections == 1
        apple.hang_up()
        assert (await line.send(TOKEN, headers, body, test=False)).ok
        assert apple.connections == 2
        # Dead without a word, as after another router: a new one, well within the ten seconds.
        monkeypatch.setattr(line_to_apple, "ALIVE_S", 0.2)
        monkeypatch.setattr(line_to_apple, "QUIET_S", 0.0)
        apple.die()
        assert (await line.send(TOKEN, headers, body, test=False)).ok
        assert apple.connections == 3
        # Apple says goodbye while it still works on one: nobody knows whether that arrived, so
        # it does not go twice. The next goes over a new line.
        apple.dead, apple.says = False, lambda _: None
        waiting = asyncio.create_task(line.send(TOKEN, headers, body, test=False))
        before = len(apple.sent)
        await until(lambda: len(apple.sent) == before + 1)
        apple.goodbye()
        assert (await waiting).reason == "unknown"
        assert len(apple.sent) == before + 1
        apple.says = lambda _: (200, "")
        assert (await line.send(TOKEN, headers, body, test=False)).ok
        assert apple.connections == 4
        assert (await line.send(TOKEN, headers, b"x" * 5000, test=False)).status == 413


def test_a_pass_is_used_for_a_while_and_not_longer() -> None:
    now = [1_000_000.0]
    key = AppleKey(key_file()[0], KEY_ID, TEAM_ID, now=lambda: now[0])
    first = key.signed()
    now[0] += 30 * 60
    assert key.signed() == first
    now[0] += 15 * 60
    second = key.signed()
    assert second != first
    now[0] -= 3600  # the clock of the computer was set back
    assert key.signed() != second


def test_what_an_app_says_of_its_phone() -> None:
    key = base64.b64encode(bytes(32)).decode()
    assert phone_of({"token": TOKEN, "key": key}) is not None
    wrong: tuple[Any, ...] = (
        None,
        "x",
        {},
        {"token": "../../x", "key": key},
        {"token": TOKEN.upper(), "key": key},
        {"token": TOKEN, "key": "short"},
        {"token": TOKEN, "key": base64.b64encode(bytes(16)).decode()},
        {"token": TOKEN, "key": 7},
    )
    assert [phone_of(told) for told in wrong] == [None] * len(wrong)


async def test_a_long_text_fits(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()
        hm = house_.hm
        number = hm.chat.add(WHO, "🌧️ Het regent en “alles” staat open. " * 120)
        assert await hm.push.notice(number, "Vesta")
        opened = house_.apple.sent[-1].opened(house_.key)
        assert opened["text"].endswith("…") and len(opened["text"]) > 200
        message = hm.chat.message(number)
        assert message is not None
        assert {**inside(message, "Vesta"), "pad": opened["pad"]} == opened
        # A yes and a whole story of a few words are as long to Apple.
        boxes = set()
        for text in ("Ja.", "De voordeur staat open terwijl er niemand thuis is."):
            assert await hm.push.notice(hm.chat.add(WHO, text), "Vesta")
            boxes.add(len(house_.apple.sent[-1].body["box"]))
        assert len(boxes) == 1


# -- what the second look found (29-12-2026) -------------------------------------------------------


async def smoke(house_: There) -> int:
    """Smoke, and the number of its message."""
    await house_.ha.simulate("binary_sensor.kitchen_smoke", "on")
    await until(lambda: any(m.tone == "emergency" for m in house_.hm.chat._messages.values()))
    return next(m.id for m in house_.hm.chat._messages.values() if m.tone == "emergency")


async def test_an_emergency_never_comes_silently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """New facts right after it took the place of the loud one at Apple: a phone that was out of
    reach for a moment got only the silent one."""
    async with there(tmp_path) as house_:
        await house_.closed()
        monkeypatch.setattr(pushing, "LOUD_S", 1.5)
        number = await smoke(house_)
        await until(lambda: bool(house_.apple.alerts))
        hm = house_.hm
        topic = hm.chat.message(number).tag  # type: ignore[union-attr]
        for text in ("Rook. De kraan is dicht.", "Rook. Het licht is aan."):
            hm.chat.renew(topic, WHO, text)
        await house_.sent()
        mine = [s for s in house_.apple.alerts if s.body["message"] == number]
        assert len(mine) == 2  # not at once, and both facts in one
        assert {s.level for s in mine} == {"time-sensitive"}
        assert all(s.body["aps"]["sound"] == "default" for s in mine)
        assert mine[-1].opened(house_.key)["text"] == "Rook. Het licht is aan."


async def test_an_emergency_comes_after_weeks_and_after_a_refused_key(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        house_.ha.notify_services.clear()  # no phone with the app of Home Assistant
        await house_.hm._refresh_people()
        await house_.closed()
        await house_.clock.advance(14 * 24 * 3600)  # a holiday; the app was not opened
        house_.apple.says = lambda _: (403, "InvalidProviderToken")
        await _raise(house_.hm, "house:x")  # two weeks away is no reason for silence either
        await house_.sent()
        assert len(house_.apple.sent) == 1 and house_.hm.push.trouble == "key"
        house_.apple.says = lambda _: (200, "")
        await smoke(house_)
        await until(lambda: any(s.level == "time-sensitive" for s in house_.apple.alerts))


async def test_an_emergency_goes_again_until_apple_takes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with there(tmp_path) as house_:
        monkeypatch.setattr(pushing, "RETRY_S", (0.02,) * 50)
        await house_.closed()
        await house_.closed(token="cd" * 32, name="two")
        no = [(503, "ServiceUnavailable")] * 3
        house_.apple.says = lambda s: no.pop() if s.token == TOKEN and no else (200, "")
        await smoke(house_)
        await house_.sent()
        assert [s.token for s in house_.apple.alerts].count(TOKEN) == 4
        assert [s.token for s in house_.apple.alerts].count("cd" * 32) == 1  # it has it already


async def test_the_house_does_not_wait_for_apple_in_an_emergency(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()
        house_.apple.says = lambda _: None
        async with asyncio.timeout(2):  # Apple is given ten seconds
            await house_.ha.simulate("binary_sensor.kitchen_smoke", "on")
            await until(lambda: bool(house_.by_ha))
            hm = house_.hm
            assert hm.router is not None
            topic = next(t for t in hm._raised if "smoke" in t)
            await hm.router.remind(topic, hm._people, hm.clock.now(), hm.clock.now())


async def test_nothing_takes_the_place_of_an_emergency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Apple keeps one notice for a phone it cannot reach: the last one."""
    async with there(tmp_path) as house_:
        await house_.closed()
        await _raise(house_.hm, "house:before", actions=YES)
        await house_.sent()
        await smoke(house_)
        await until(lambda: any(s.level == "time-sensitive" for s in house_.apple.alerts))
        before = len(house_.apple.sent)
        await _raise(house_.hm, "house:x")
        await until(lambda: any("Achterdeur" in m for _, m in house_.by_ha))
        monkeypatch.setattr(pushing, "COLLECT_S", 0.01)
        await house_.hm._resolve("house:before")
        await asyncio.sleep(0.1)
        assert len(house_.apple.sent) == before
        await house_.ha.simulate("binary_sensor.kitchen_smoke", "off")
        await until(lambda: any(s.background for s in house_.apple.sent))  # now it may


async def test_another_key_gets_another_line(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        hm = house_.hm
        await house_.closed()
        await _raise(hm, "house:x")
        await house_.sent()
        assert hm.push.key is not None
        first = hm.push.key.signed()
        assert hm.push.configure("", KEY_ID, TEAM_ID) == ""  # kept once more, unchanged
        assert hm.push.key.signed() == first  # Apple takes no new pass every few minutes
        pem, house_.apple.keeps = key_file()
        house_.apple.key_id = "ZZZ123DEF4"
        assert hm.push.configure(pem, "ZZZ123DEF4", TEAM_ID) == ""
        assert await phone_app.try_out(hm, WHO, "nl") == "sent" and not hm.push.trouble
        assert house_.apple.connections == 2


async def test_who_left_home_assistant_and_a_lost_phone_hear_nothing(tmp_path: Path) -> None:
    async with there(tmp_path, {1: 3, 2: 3}) as house_:
        hm = house_.hm
        await house_.closed()
        await house_.closed(token="cd" * 32, name="old")
        assert await phone_app.remove(hm, WHO, "old") and not await phone_app.remove(hm, WHO, "x")
        assert hm.push.listed() == [(WHO, "one")]
        # Weeks later a phone that nobody opened gets no ordinary notices any more.
        await house_.closed(token="ef" * 32, name="drawer")
        await house_.clock.advance(40 * 24 * 3600)
        await house_.closed()
        await _raise(hm, "house:x")
        await house_.sent()
        assert {s.token for s in house_.apple.sent} == {TOKEN}
        user = next(u for u in house_.ha.users_list if u.id == WHO)
        house_.ha.users_list.remove(user)
        await hm._refresh_people()
        assert not hm.push.phones(WHO)


async def test_a_phone_belongs_to_one_person(tmp_path: Path) -> None:
    async with there(tmp_path, {1: 3, 2: 3}) as house_:
        await house_.closed()
        other: PhoneInHand = await house_.phone("demo-user-2")
        await other.hello(phone="two", push={"token": TOKEN, "key": house_.key})
        assert house_.hm.push.listed() == [("demo-user-2", "two")]


async def test_the_phone_used_last_decides(tmp_path: Path) -> None:
    """The one in daily use has its notices off, or Apple cannot reach it: that an old phone in a
    drawer got it, helps nobody."""
    async with there(tmp_path) as house_:
        await house_.closed(token="cd" * 32, name="drawer")
        await house_.clock.advance(60)
        await house_.closed()
        house_.apple.says = lambda s: (500, "Internal") if s.token == TOKEN else (200, "")
        await _raise(house_.hm, "house:x")
        await house_.sent()
        assert len(house_.by_ha) == 1
        await house_.clock.advance(60)
        mine = await house_.phone()
        await mine.hello(phone="one", push=None)
        await mine.ws.close()
        await _raise(house_.hm, "house:y")
        await house_.sent()
        assert len(house_.by_ha) == 2


async def test_stopping_loses_nothing(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        hm = house_.hm
        await house_.closed()
        house_.apple.says = lambda _: None
        await _raise(hm, "house:x")
        await until(lambda: bool(house_.apple.sent))
        row = await hm.db.fetchone("SELECT delivered FROM notifications")
        assert row is not None and json.loads(row["delivered"])[WHO] == "sending"
        await hm.push.close()
        assert len(house_.by_ha) == 1
        # Without a chance to do that, as when the power falls away: once more at the start.
        await hm.db.execute(
            "UPDATE notifications SET delivered = ?", (json.dumps({WHO: "sending"}),)
        )
        assert hm.router is not None
        await hm.router.load()
        row = await hm.db.fetchone("SELECT delivered FROM notifications")
        assert row is not None and json.loads(row["delivered"])[WHO] == "quiet"


async def test_what_is_over_goes_off_the_phone_after_a_restart_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with there(tmp_path) as house_:
        monkeypatch.setattr(pushing, "COLLECT_S", 0.05)
        hm = house_.hm
        await house_.closed()
        for topic in ("house:a", "house:b", "house:c"):
            await _raise(hm, topic, actions=YES)
        await house_.sent()
        await hm.push.save()
        hm.push._out, hm.push._title = {}, {}  # as a HouseMind that starts
        await hm.push.load()
        hm.push.begin()
        for topic in ("house:a", "house:b"):
            await hm._resolve(topic)
        await house_.sent()
        words = [s.body["gone"] for s in house_.apple.sent if s.background]
        assert words == [[1, 2]]  # one word for both: iOS keeps only the last
        house_.apple.says = lambda s: (503, "ServiceUnavailable") if s.background else (200, "")
        monkeypatch.setattr(pushing, "TAKE_AWAY_S", (0,))
        await hm._resolve("house:c")
        await house_.sent()
        # Not taken: it goes along with the next one, until the app opens.
        house_.apple.says = lambda _: (200, "")
        await _raise(hm, "house:d")
        await house_.sent()
        await hm._resolve("house:d")
        await house_.sent()
        assert house_.apple.sent[-1].body["gone"] == [1, 2, 3, 4]
        await house_.closed()
        assert hm.push._gone == {} and hm.push._out == {}


async def test_an_answer_that_got_lost_is_remembered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Apple took it and its word was lost: it comes through the other app too, and goes off
    both when it is over."""
    async with there(tmp_path) as house_:
        monkeypatch.setattr(line_to_apple, "ANSWER_S", 0.3)
        monkeypatch.setattr(pushing, "COLLECT_S", 0.01)
        await house_.closed()
        house_.apple.says = lambda _: None
        await _raise(house_.hm, "house:x")
        await house_.sent()
        assert len(house_.by_ha) == 1
        house_.apple.says = lambda _: (200, "")
        await house_.hm._resolve("house:x")
        await house_.sent()
        assert house_.apple.sent[-1].body.get("gone") == [1]


async def test_a_full_disk_is_no_reason_for_silence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()
        house_.apple.says = lambda _: (410, "Unregistered")

        def full(*_: Any) -> None:
            raise OSError("No space left on device")

        monkeypatch.setattr(house_.hm.push.keys, "set", full)
        await _raise(house_.hm, "house:x")
        await house_.sent()
        assert len(house_.by_ha) == 1


async def test_the_wrong_kind_of_key(tmp_path: Path) -> None:
    """A key for apps from Xcode: the administrator hears that, and not that the key is wrong. A
    phone with such an app next to it says nothing about the house."""
    async with there(tmp_path) as house_:
        hm = house_.hm
        await house_.closed(test=True)
        house_.apple.says = lambda s: (403, "BadEnvironmentKeyIdInToken") if s.test else (200, "")
        assert await phone_app.try_out(hm, WHO, "nl") == "sent"  # at the other address
        assert not hm.push.trouble
        house_.apple.says = lambda _: (403, "BadEnvironmentKeyIdInToken")
        assert await phone_app.try_out(hm, WHO, "nl") == "environment"
        await hm.settled()
        assert hm.push.trouble == "environment" and phone_app.TOPIC in hm._raised


async def test_an_app_under_another_account(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        await house_.closed(app="org.example.mine")
        assert await phone_app.try_out(house_.hm, WHO, "nl") == "key"  # not of this account
        assert house_.apple.sent[-1].headers["apns-topic"] == "org.example.mine"
        assert phone_of({"token": TOKEN, "key": house_.key, "app": "a b"}) is None


async def test_a_tap_that_comes_again_waits_for_the_first(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        mine = await house_.open()
        await _raise(house_.hm, "house:x", actions=(("seen", "notify.answer.yes"),))
        await mine.until("message")
        number, button = mine.button("Ja")
        tap = {"type": "tap", "n": "the-same-number", "message": number, "button": button}
        await mine.ws.send_json(tap)
        await mine.ws.send_json(tap)  # while the first is still being done
        assert [(await mine.until("done"))["ok"] for _ in range(2)] == [True, True]


async def test_nothing_secret_in_the_log(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    async with there(tmp_path) as house_:
        await house_.closed()
        await _raise(house_.hm, "house:x")
        await house_.sent()
        assert house_.hm.push.key is not None
        assert house_.hm.push.key.signed() not in caplog.text and TOKEN not in caplog.text


# -- and the third (29-12-2026) --------------------------------------------------------------------


async def loud(house_: There, times: int = 1) -> None:
    await until(
        lambda: len([s for s in house_.apple.alerts if s.level == "time-sensitive"]) >= times
    )


async def test_over_is_only_said_by_whoever_knows(tmp_path: Path) -> None:
    """A detector that falls silent may be on fire itself."""
    async with there(tmp_path) as house_:
        await house_.closed()
        await smoke(house_)
        await loud(house_)
        await house_.ha.simulate("binary_sensor.kitchen_smoke", "unavailable")
        hm = house_.hm
        await house_.clock.advance(2.1 * 3600)
        await hm.tick()
        await until(lambda: any(s.level == "passive" for s in house_.apple.alerts))
        (last,) = [s for s in house_.apple.alerts if s.level == "passive"]
        said = last.opened(house_.key)["text"]
        assert "weet ik niet zeker" in said and "Voorbij" not in said and "Rook" in said
        # Only what it was about, and no old advice.
        assert "alarmnummer" not in said and "112" not in said


async def test_an_emergency_that_reached_nobody_goes_on_after_a_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with there(tmp_path) as house_:
        hm, line = house_.hm, house_.hm.push.apple
        await house_.closed()
        await house_.closed(token="cd" * 32, name="two")
        no_line = Apple("localhost", "localhost", 1)  # the fire took the internet along
        hm.push.apple = no_line
        await smoke(house_)
        await asyncio.sleep(0.1)
        await hm.push.save()
        kept = await hm.db.get_setting(pushing.NOTICES)
        assert kept["out"] == {} and kept["had"] == {}
        for task in hm.push._alarms.values():
            task.cancel()
        hm.push._alarms, hm.push._told, hm.push.apple = {}, {}, line
        await hm.push.load()
        hm.push.begin()
        await loud(house_, 2)
        await house_.sent()
        await hm.push.save()
        # Once more started: whoever has it, does not get it again.
        hm.push._alarms, hm.push._told = {}, {}
        await hm.push.load()
        hm.push.begin()
        await house_.sent()
        assert len(house_.apple.alerts) == 2


async def test_one_emergency_is_over_and_another_goes_on(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        hm = house_.hm
        assert hm.world is not None
        await house_.closed()
        seen = hm.world.look(hm.clock.now())
        for topic in ("emergency:a", "emergency:b"):
            await hm._raise(Kind.EMERGENCY, topic, "notify.device_very_hot", HOT, seen)
        await loud(house_, 2)
        await house_.sent()
        await hm._resolve("emergency:a", sure=True)
        await asyncio.sleep(0.1)
        assert {s.level for s in house_.apple.alerts} == {"time-sensitive"}  # b may still wait
        await hm._resolve("emergency:b", sure=True)
        await house_.sent()
        last = [s for s in house_.apple.alerts if s.level == "passive"]
        assert len(last) == 2 and all(
            s.opened(house_.key)["text"].startswith("Voorbij: ") for s in last
        )


async def test_the_emergency_is_the_last_word_at_apple(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a quarter of an hour ordinary messages go again; a phone in a plane keeps one."""
    async with there(tmp_path) as house_:
        monkeypatch.setattr(pushing, "FIRST_S", 0.0)
        await house_.closed()
        number = await smoke(house_)
        await loud(house_)
        await _raise(house_.hm, "house:x")
        await loud(house_, 2)
        assert house_.apple.alerts[-1].body["message"] == number
        assert any(s.level == "active" for s in house_.apple.alerts)


async def test_without_another_way_it_goes_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with there(tmp_path) as house_:
        hm = house_.hm
        house_.ha.notify_services.clear()
        await hm._refresh_people()
        await house_.closed()
        monkeypatch.setattr(notifying, "ONCE_MORE_S", (0.01, 0.01))
        no = [(503, "ServiceUnavailable")]
        house_.apple.says = lambda _: no.pop() if no else (200, "")
        await _raise(hm, "house:x")
        await house_.sent()
        assert len(house_.apple.sent) == 2
        row = await hm.db.fetchone("SELECT delivered FROM notifications")
        assert row is not None and json.loads(row["delivered"])[WHO] == "app"
        # HouseMind stops while it is on its way: the next start tells it.
        monkeypatch.setattr(notifying, "ONCE_MORE_S", (60.0,))
        house_.apple.says = lambda _: (503, "ServiceUnavailable")
        await _raise(hm, "house:y")
        await until(lambda: len(house_.apple.sent) == 3)
        async with asyncio.timeout(5):
            await hm.push.close()
        row = await hm.db.fetchone("SELECT delivered FROM notifications ORDER BY id DESC")
        assert row is not None and json.loads(row["delivered"])[WHO] == "sending"


async def test_a_start_that_fails_wipes_nothing(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        hm = house_.hm
        await house_.closed()
        await _raise(hm, "house:x")
        await house_.sent()
        await hm.push.save()
        fresh = pushing.PhonePush(hm.ai.keys, hm.chat, hm.clock, hm.push.apple)
        await fresh.close()  # Home Assistant was not there yet: it stops before it read anything
        assert (await hm.db.get_setting(pushing.NOTICES))["out"]


async def test_the_last_word_of_an_emergency_is_not_forgotten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with there(tmp_path) as house_:
        await house_.closed()
        number = await smoke(house_)
        await loud(house_)
        monkeypatch.setattr(pushing, "RETRY_S", (0.01, 0.01))
        monkeypatch.setattr(pushing, "COLLECT_S", 0.01)
        house_.apple.says = lambda s: (503, "x") if s.level == "passive" else (200, "")
        await house_.ha.simulate("binary_sensor.kitchen_smoke", "off")
        await until(lambda: any(s.background for s in house_.apple.sent))
        assert number in house_.apple.sent[-1].body["gone"]


async def test_an_emergency_reaches_who_is_not_known_yet(tmp_path: Path) -> None:
    """As in the safe mode, with its empty memory: nobody did an introduction, and nobody knows
    when an app was open."""
    async with there(tmp_path) as house_:
        hm = house_.hm
        house_.ha.notify_services.clear()
        await house_.closed()
        hm.chat._seen = {}
        await hm.db.execute("DELETE FROM people")
        await hm._refresh_people()
        await smoke(house_)
        await loud(house_)


async def test_new_facts_while_it_waited_are_in_it(tmp_path: Path) -> None:
    async with there(tmp_path) as house_:
        hm = house_.hm
        house_.ha.notify_services.clear()
        await hm._refresh_people()
        await house_.closed()
        await smoke(house_)
        await loud(house_)
        await _raise(hm, "house:x")  # waits for the emergency
        assert hm.router is not None
        now = hm.clock.now()
        for door in ("Zijdeur", "Tuindeur", "Voordeur"):
            await hm.router.refresh("house:x", {"device": door}, hm._people, now, now)
        await house_.ha.simulate("binary_sensor.kitchen_smoke", "off")
        await house_.sent()
        mine = [s.opened(house_.key)["text"] for s in house_.apple.alerts]
        (told,) = [t for t in mine if "staat open" in t]
        assert told.startswith("Voordeur")


async def test_a_message_that_is_broken_off_leaves_the_others_alone() -> None:
    pem, keeps = key_file()
    key = AppleKey(pem, KEY_ID, TEAM_ID)
    headers = {
        "authorization": f"bearer {key.signed()}",
        "apns-topic": pushing.APP,
        "apns-push-type": "alert",
        "apns-expiration": "9999999999",
    }
    body = b'{"aps":{"alert":{}}}'
    async with fake_apple(keeps) as (apple, line):
        apple.says = lambda s: None if s.token == TOKEN else (200, "")
        first = asyncio.create_task(line.send(TOKEN, headers, body, test=False))
        await until(lambda: len(apple.sent) == 1)
        first.cancel()
        assert (await line.send("cd" * 32, headers, body, test=False)).ok
        assert apple.connections == 1


# -- and the last look (29-12-2026) ----------------------------------------------------------------


async def test_an_emergency_goes_on_as_long_as_the_internet_is_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with there(tmp_path) as house_:
        monkeypatch.setattr(pushing, "RETRY_S", ())
        monkeypatch.setattr(pushing, "LATER_S", 0.02)
        hm, line = house_.hm, house_.hm.push.apple
        await house_.closed()
        hm.push.apple = Apple("localhost", "localhost", 1)
        await smoke(house_)
        await house_.clock.advance(2 * 3600)  # a storm
        hm.push.apple = line
        await loud(house_)


async def test_after_a_restart_an_emergency_still_goes_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with there(tmp_path) as house_:
        hm = house_.hm
        house_.ha.notify_services.clear()
        await hm._refresh_people()
        await house_.closed()
        number = await smoke(house_)
        await loud(house_)
        await house_.sent()
        await hm.push.save()
        hm.push._told, hm.push._loud, hm.push._alarms = {}, {}, {}
        await hm.push.load()
        hm.push.begin()
        monkeypatch.setattr(pushing, "FIRST_S", 0.0)  # a quarter of an hour later
        await _raise(hm, "house:x")
        await loud(house_, 2)
        assert house_.apple.alerts[-1].body["message"] == number


async def test_two_phones_and_no_other_way_is_one_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with there(tmp_path) as house_:
        hm = house_.hm
        house_.ha.notify_services.clear()
        await hm._refresh_people()
        monkeypatch.setattr(notifying, "ONCE_MORE_S", (0.01,) * 4)
        await house_.closed(token="cd" * 32, name="tablet")
        await house_.clock.advance(60)
        mine = await house_.phone()
        await mine.hello(phone="one", push=None)  # the one in use may not show notices
        await mine.ws.close()
        await until(lambda: not hm.chat.lines)
        await _raise(hm, "house:x")
        await house_.sent()
        assert [s.token for s in house_.apple.sent] == ["cd" * 32]
        row = await hm.db.fetchone("SELECT delivered FROM notifications")
        assert row is not None and json.loads(row["delivered"])[WHO] == "app"


async def test_a_sensor_that_stays_wet_for_days(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with there(tmp_path) as house_:
        hm = house_.hm
        await house_.closed()
        await smoke(house_)
        await loud(house_)
        await house_.sent()
        await _raise(hm, "house:before")
        await house_.clock.advance(3 * 24 * 3600)
        before = len([s for s in house_.apple.alerts if s.level == "time-sensitive"])
        monkeypatch.setattr(pushing, "COLLECT_S", 0.01)
        for n in range(3):
            await _raise(hm, f"house:{n}", actions=YES)
        await until(lambda: len([s for s in house_.apple.alerts if s.level == "active"]) == 3)
        await hm._resolve("house:1")
        await until(lambda: any(s.background for s in house_.apple.sent))  # it does not wait
        assert len([s for s in house_.apple.alerts if s.level == "time-sensitive"]) == before
