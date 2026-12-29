"""A notice on the iPhone while the phone app is closed (E11.65, design 180).

Whether something is told, to whom and when, the notification router decides, as always. This
file knows the phones: which can show a notice, whether somebody is looking at the conversation
now, and which notices are still on a phone. The text goes out locked, with a key that phone
made and gave over its own line: Apple sees that there is a message, not what it says (E15.2).

An emergency is different in everything: it goes at once, to every phone, again and again until
Apple took it, always with its sound, and nothing less urgent gets in its way (design 180.4).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import os
import re
import time
from collections.abc import Callable, Coroutine
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from itertools import chain, repeat
from typing import TYPE_CHECKING, Any, Protocol

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from housemind.support.apple import Apple, AppleKey, Reply

if TYPE_CHECKING:
    from housemind.brain.chat import Chat, Message
    from housemind.core.clock import Clock

_LOGGER = logging.getLogger(__name__)

APP = "io.github.mvdwilden.housemind"  # the app's name at Apple, when it does not say another
KEY, PHONES = "apple:push", "apple:phones"  # in the key store, never in the database
NOTICES = "phone_notices"  # which are still on a phone: numbers, and what stood above them
SEEN_S = 5.0  # an app that is open says within this time that it showed a message
KEEP = timedelta(hours=12)  # so long Apple tries, when a phone is off
AGAIN = timedelta(hours=1)  # a refused key is tried once more after this
# A phone whose app was not opened for this long, gets no ordinary notices any more; and after
# this nothing: its sign-in at Home Assistant ran out by then too.
IN_USE, SIGNED_IN = timedelta(days=30), timedelta(days=90)
LOCKED_MAX = 2700  # what is locked grows by a third, and Apple takes 4096 in all
SIZES = (400, 1000, LOCKED_MAX)  # so the length of a text tells nothing either
PHONES_MAX = 10  # per person; the oldest goes
COLLECT_S = 2.0  # what is over at about the same time goes off a phone in one word
# An emergency Apple did not take: again after so many seconds, then every minute for an hour,
# and after that every five minutes – the internet may be away longer than that.
RETRY_S: tuple[float, ...] = (2, 5, 10, 20, 30, *([60] * 58))
LATER_S = 300.0
TAKE_AWAY_S: tuple[float, ...] = (0, 60, 600)  # the word that something is over
LOUD_S = 60.0  # new facts of an emergency come at most this often, and then with its sound
# Apple keeps one notice for a phone it cannot reach. So long nothing else may take that place.
FIRST_S = 15 * 60.0
TOKEN = re.compile(r"[0-9a-f]{64,200}")
NUMBER = re.compile(r"[A-Z0-9]{10}")  # a key's or a team's number at Apple
APP_NAME = re.compile(r"[A-Za-z0-9.-]{3,155}")
GONE = {"BadDeviceToken", "Unregistered", "ExpiredToken"}
WRONG_KEY = {"InvalidProviderToken", "MissingProviderToken", "Forbidden"}
NOT_ITS_APP = {"DeviceTokenNotForTopic", "TopicDisallowed", "BadTopic"}

type Where = tuple[str, str]  # a person, and which phone of theirs


class Keys(Protocol):
    """Where keys are kept, locked (B-19)."""

    def get(self, name: str) -> str | None: ...
    def set(self, name: str, value: str | None) -> None: ...


@dataclass(frozen=True, slots=True)
class Phone:
    """One phone that may show notices."""

    token: str  # where Apple finds it
    key: str  # opens what is meant for it; nobody else has it
    test: bool = False  # an app that came straight from Xcode has another address at Apple
    app: str = APP


def phone_of(told: Any) -> Phone | None:
    """What an app says of the phone it is on. None: it cannot, or may not, show a notice."""
    if not isinstance(told, dict):
        return None
    token, key, app = told.get("token"), told.get("key"), told.get("app", APP)
    if not isinstance(token, str) or not TOKEN.fullmatch(token) or not isinstance(key, str):
        return None
    if not isinstance(app, str) or not APP_NAME.fullmatch(app):
        return None
    try:
        if len(base64.b64decode(key, validate=True)) != 32:
            return None
    except (binascii.Error, ValueError):
        return None
    return Phone(token, key, told.get("test") is True, app)


def _size(inside: dict[str, Any]) -> int:
    return len(json.dumps(inside, ensure_ascii=False, separators=(",", ":")).encode())


def locked(phone: Phone, inside: dict[str, Any]) -> str:
    """Only this phone can open it: AES-256-GCM, a new number each time. It is filled up to a few
    fixed sizes, so that its length says nothing about the text."""
    size = _size(inside) + len(',"pad":""')
    full = next((s for s in SIZES if s >= size), size)
    plain = json.dumps(
        {**inside, "pad": " " * (full - size)}, ensure_ascii=False, separators=(",", ":")
    ).encode()
    nonce = os.urandom(12)
    box = AESGCM(base64.b64decode(phone.key)).encrypt(nonce, plain, b"housemind")
    return base64.b64encode(nonce + box).decode()


def inside(message: Message, title: str, text: str = "") -> dict[str, Any]:
    """What a notice shows; a long text ends sooner, the whole of it is in the conversation."""
    shown = message.shown()
    text = text or message.text
    while True:
        found: dict[str, Any] = {"title": title, "text": text, "message": message.id}
        if buttons := shown.get("buttons"):
            found["buttons"] = buttons
        if _size(found) <= LOCKED_MAX - 10 or len(text) < 20:
            return found
        text = text[: int(len(text) * 0.8)].rstrip() + "…"


class PhonePush:
    def __init__(self, keys: Keys, chat: Chat, clock: Clock, apple: Apple | None = None) -> None:
        self.keys = keys
        self.chat = chat
        self.clock = clock
        self.apple = apple or Apple()
        self.key: AppleKey | None = None
        # "key": Apple does not take it; "environment": it is a key for apps from Xcode only.
        self.trouble = ""
        self.on_trouble: Callable[[], object] | None = None  # it began, or it is over
        # What stands on a phone once an emergency is closed, in the reader's words: that it is
        # over, or that nobody can tell (a detector that fell silent).
        self.over: Callable[[str, str, bool], str] = lambda user_id, text, sure: text
        self.sure: set[int] = set()  # emergencies of which the house said that they are over
        self._trouble_at: datetime | None = None
        self._phones: dict[str, dict[str, Phone]] = {}  # person → phone → where it is
        self._out: dict[int, set[Where]] = {}  # message → phones that may still show it
        self._title: dict[int, str] = {}  # … and what stood above it
        self._gone: dict[Where, list[int]] = {}  # what is over, and perhaps still on a phone
        self._sweeps: dict[Where, asyncio.Task[Any]] = {}
        self._quiets: dict[int, asyncio.Task[Any]] = {}  # new facts, on their way quietly
        self._closing: set[tuple[int, Where]] = set()  # an emergency's last word, on its way
        self._alarms: dict[int, asyncio.Task[Any]] = {}  # emergencies that are being told
        self._loud: dict[int, float] = {}  # … when they last sounded
        # … and per phone up to which change it has them, and since when.
        self._told: dict[int, dict[str, tuple[int, float]]] = {}
        self.said = Reply(0)  # Apple's last word, for whoever tries it out
        self._shown = asyncio.Event()  # a phone said that it showed something
        self._ended = asyncio.Event()  # an emergency is over
        self._stops = asyncio.Event()
        self._work: set[asyncio.Task[Any]] = set()
        self._loaded = False
        self._had: dict[int, set[str]] = {}  # emergencies Apple took, before this start
        self._keeper: asyncio.Task[None] | None = None
        chat.push = self

    async def load(self) -> None:
        self.key = self._kept_key()
        try:
            raw = json.loads(self.keys.get(PHONES) or "{}")
            self._phones = {
                str(who): {str(n): found for n, p in phones.items() if (found := phone_of(p))}
                for who, phones in raw.items()
            }
        except (TypeError, ValueError, AttributeError):
            self._phones = {}  # damaged: each phone tells it again when its app opens
        try:
            kept = await self.chat.db.get_setting(NOTICES, {}) or {}
            self._out = {int(n): {(w, p) for w, p in there} for n, there in kept["out"].items()}
            self._title = {int(n): str(title) for n, title in kept["title"].items()}
            self._gone = {(w, p): [int(n) for n in gone] for w, p, gone in kept["gone"]}
            self._had = {int(n): {str(p) for p in there} for n, there in kept["had"].items()}
            self.sure = {int(n) for n in kept["sure"]}
            self.trouble = str(kept["trouble"]) if self.key is not None else ""
            self._trouble_at = self.clock.now() if self.trouble else None
        except (KeyError, TypeError, ValueError, AttributeError):
            pass  # nothing kept yet
        self._loaded = True  # only now may it be kept again

    def begin(self) -> None:
        """HouseMind knows who is who: what was going on when it stopped, goes on."""
        for number in [*self._out]:  # over while HouseMind was away
            if (message := self.chat.message(number)) is None or message.state:
                self._over(number, message)
        for message in self.chat.open_since(self.clock.now() - KEEP):
            if message.tone == "emergency":  # still going on: whoever has it, has it
                now = asyncio.get_running_loop().time()
                there = self._had.get(message.id, set())
                self._told[message.id] = dict.fromkeys(there, (message.rev, now))
                self._loud[message.id] = now  # nothing may take its place at Apple yet
                title = self._title.get(message.id, "HouseMind")
                self.alarm(message.id, title, again=False)

    # -- the key of the Apple account ---------------------------------------------------------

    def _kept_key(self) -> AppleKey | None:
        try:
            raw = json.loads(self.keys.get(KEY) or "null")
            return AppleKey(raw["pem"], raw["key_id"], raw["team_id"]) if raw else None
        except (KeyError, TypeError, ValueError):
            _LOGGER.warning("The kept key of Apple cannot be read; it must be filled in again")
            return None

    def configure(self, pem: str, key_id: str, team_id: str) -> str:
        """The key an administrator filled in. Returns what is wrong with it, or nothing."""
        if not NUMBER.fullmatch(key_id):
            return "key_id"
        if not NUMBER.fullmatch(team_id):
            return "team_id"
        before = self.key
        pem = pem.strip() or (before.pem if before is not None else "")
        same = before is not None and (before.pem, before.key_id, before.team_id) == (
            pem,
            key_id,
            team_id,
        )
        if not same:  # the same one keeps its pass: Apple takes no new one every few minutes
            try:
                key = AppleKey(pem, key_id, team_id)
            except ValueError:
                return "key"
            self.keys.set(KEY, json.dumps({"pem": pem, "key_id": key_id, "team_id": team_id}))
            self.key = key
            self.apple.close()  # a line belongs to the key it was opened with
        self._in_trouble("", said=True)
        return ""

    def forget_key(self) -> None:
        self.keys.set(KEY, None)
        self.key = None
        self.apple.close()
        self._in_trouble("", said=True)

    def _in_trouble(self, reason: str, said: bool = False) -> None:
        self._trouble_at = self.clock.now() if reason else None
        if reason != self.trouble or said:
            self.trouble = reason
            self._keep_notices()
            if self.on_trouble is not None:
                self.on_trouble()

    # -- the phones ---------------------------------------------------------------------------

    def tells(self, user_id: str, phone: str, told: Any) -> None:
        """An app says where its phone is, or that it may not show notices (any more)."""
        phones = self._phones.setdefault(user_id, {})
        found = phone_of(told) if phone else None
        if phones.get(phone) == found:
            return  # as it was
        if found is None:
            del phones[phone]
        else:
            # A place belongs to one phone and one person: whoever had the app here before, or
            # the same person under another number, is gone from it.
            for others in self._phones.values():
                for name in [n for n, p in others.items() if p.token == found.token]:
                    del others[name]
            phones[phone] = found
            while len(phones) > PHONES_MAX:
                del phones[next(iter(phones))]
        self._keep()

    def _keep(self) -> None:
        """Never the reason that a message does not arrive."""
        self._phones = {who: phones for who, phones in self._phones.items() if phones}
        kept = {
            who: {name: asdict(phone) for name, phone in phones.items()}
            for who, phones in self._phones.items()
        }
        try:
            self.keys.set(PHONES, json.dumps(kept) if kept else None)
        except OSError as why:
            _LOGGER.warning("Where the phones are could not be kept: %s", why)

    def drop(self, user_id: str, phone: str) -> None:
        """Signed out there, or an administrator took it off the list."""
        if self._phones.get(user_id, {}).pop(phone, None) is not None:
            self._keep()
        self._nothing_on((user_id, phone))

    def forget(self, user_id: str) -> None:
        """'Vergeet mij' (E15.6): what still stands on a phone goes too."""
        for name, phone in self._phones.pop(user_id, {}).items():
            there = [n for n, phones in self._out.items() if (user_id, name) in phones]
            if there := there + self._gone.get((user_id, name), []):
                self.soon(self._send_gone(phone, there))
        self._keep()
        for where in {w for there in self._out.values() for w in there} | {*self._gone}:
            if where[0] == user_id:
                self._nothing_on(where)

    def only(self, users: set[str]) -> None:
        """Who may still sign in at Home Assistant: the phones of everyone else go (E11.62)."""
        for user_id in [who for who in self._phones if who not in users]:
            _LOGGER.info("Somebody is not in Home Assistant any more: their phones go")
            self.forget(user_id)

    def _nothing_on(self, where: Where) -> None:
        for number in [n for n, there in self._out.items() if where in there]:
            self._not_there(number, where)
        self._gone.pop(where, None)
        if (sweep := self._sweeps.pop(where, None)) is not None:
            sweep.cancel()
        self._keep_notices()

    def _not_there(self, number: int, where: Where) -> None:
        there = self._out.get(number, set())
        there.discard(where)
        if not there:
            self._out.pop(number, None)

    def got(self, user_id: str, phone: str, rev: int) -> None:
        """The app shows the conversation up to here, and took those notices away itself."""
        self._shown.set()
        where = (user_id, phone)
        shown = [
            n
            for n, there in self._out.items()
            if where in there and ((m := self.chat.message(n)) is None or m.rev <= rev)
        ]
        for number in shown:
            self._not_there(number, where)
        if self._gone.pop(where, None) or shown:
            self._keep_notices()

    def phones(self, user_id: str | None = None) -> int:
        """How many phones can show a notice: of this person, or of everyone."""
        found = [self._phones.get(user_id, {})] if user_id is not None else self._phones.values()
        return sum(len(phones) for phones in found)

    def listed(self) -> list[tuple[str, str]]:
        return [(who, name) for who, phones in self._phones.items() for name in phones]

    def _able(self, user_id: str, within: timedelta) -> dict[str, Phone]:
        """The phones of this person whose app was open in this time. When that is not known, as
        in the safe mode with its empty memory, an emergency goes there all the same."""
        now, found = self.clock.now(), {}
        for name, phone in self._phones.get(user_id, {}).items():
            seen = self.chat.seen(user_id, name)
            if within >= SIGNED_IN if seen is None else now - seen < within:
                found[name] = phone
        return found

    def users(self) -> set[str]:
        return set(self._phones)

    def reaches(self, user_id: str, only: bool = False) -> bool:
        """This person gets the ordinary notices of the app: then not also those of Home
        Assistant. The phone they used last decides that. ``only``: they have no other way."""
        able = self._able(user_id, IN_USE)
        if self.key is None or not able:
            return False
        since = self._trouble_at
        if since is not None and self.clock.now() - since < AGAIN:
            return False
        return only or self.chat.last_phone(user_id) in able

    def alarms(self, user_id: str) -> bool:
        """An emergency can go to a phone of this person, whatever was wrong before."""
        return self.key is not None and bool(self._able(user_id, SIGNED_IN))

    # -- beside the house ---------------------------------------------------------------------

    def soon(self, work: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
        """The house never waits for Apple."""

        def done(task: asyncio.Task[Any]) -> None:
            self._work.discard(task)
            if not task.cancelled() and (error := task.exception()) is not None:
                _LOGGER.error("A notice for the phone app failed", exc_info=error)

        task = asyncio.create_task(work, name="housemind-push")
        self._work.add(task)
        task.add_done_callback(done)
        return task

    async def settled(self) -> None:
        """Everything that was being sent is sent, for tests."""
        while self._work:
            await asyncio.wait([*self._work])

    # -- something to tell --------------------------------------------------------------------

    async def notice(self, number: int, title: str, text: str = "", *, other: bool = False) -> bool:
        """This message on the phones of the person it is for. True: the phone they use has it, or
        somebody saw it in the app, or it is over already. False: another way has to do it –
        ``other``: there is one. Never an error, and not later than HouseMind itself stops."""
        work = asyncio.ensure_future(self._notice(number, title, text, other))
        stops = asyncio.ensure_future(self._stops.wait())
        try:
            await asyncio.wait({work, stops}, return_when=asyncio.FIRST_COMPLETED)
            return work.result() if work.done() else False
        except Exception:
            _LOGGER.exception("A notice for the phone app failed")
            return False
        finally:
            stops.cancel()
            work.cancel()

    async def _notice(self, number: int, title: str, text: str, other: bool) -> bool:
        message = self.chat.message(number)
        if message is None or await self._seen(message):
            return True  # forgotten meanwhile, or on the screen
        while self._going(message.user_id, FIRST_S):
            if other:
                return False  # it must not take the place of an emergency at Apple
            await self._changes()
        message = self.chat.message(number)
        if message is None or message.state:
            return True  # answered or over meanwhile
        phones = self._able(message.user_id, IN_USE)
        if self.key is None or not phones:
            return False
        took = await self._to_all(message, title, text, phones, "active")
        # An emergency that still goes on, on a phone that did not open its app since: this one
        # may have taken its place at Apple. So the emergency once more, and as the last.
        for going in self._going(message.user_id):
            if any((message.user_id, name) in self._out.get(going, ()) for name in phones):
                self.alarm(going, self._title.get(going, "HouseMind"))
        # Without another way any phone that has it is one; else the phone they use decides.
        return self.chat.last_phone(message.user_id) in took if other else bool(took)

    async def pause(self, seconds: float) -> bool:
        """False: HouseMind stops, and waits no longer."""
        try:
            await asyncio.wait_for(self._stops.wait(), seconds)
        except TimeoutError:
            return True
        return False

    async def _seen(self, message: Message) -> bool:
        """Somebody is looking at the conversation, and it is there now. An app that says it is
        open and shows nothing within a few seconds, is not (B-731)."""
        end = asyncio.get_running_loop().time() + SEEN_S
        while lines := self.chat.looking(message.user_id):
            if any(line.got >= message.rev for line in lines):
                return True
            left = end - asyncio.get_running_loop().time()
            if left <= 0:
                return False
            self._shown.clear()
            try:
                await asyncio.wait_for(self._shown.wait(), min(left, 0.5))
            except TimeoutError:
                continue
        return False

    # -- an emergency -------------------------------------------------------------------------

    def alarm(self, number: int, title: str, again: bool = True) -> None:
        """An emergency, at once and with its sound, on every phone of the person it is for; again
        until Apple took it for each of them, or it is over. ``again``: also where it is already;
        otherwise only what is new, at most once a minute."""
        self._title[number] = title
        going = self._alarms.get(number)
        if not again and going is not None and not going.done():
            return  # it is being told, and always as it is by then
        if going is not None:
            going.cancel()
        if again:
            self._told.pop(number, None)
        self._alarms[number] = self.soon(self._alarm(number, title))

    async def _alarm(self, number: int, title: str) -> None:
        told, tries = self._told.setdefault(number, {}), chain(RETRY_S, repeat(LATER_S))
        while True:
            message = self.chat.message(number)
            if message is None or message.state or self.key is None:
                return
            now = asyncio.get_running_loop().time()
            due: dict[str, Phone] = {}
            later: list[float] = []
            for name, phone in self._able(message.user_id, SIGNED_IN).items():
                rev, at = told.get(name, (0, -LOUD_S))
                if rev < message.rev and now - at >= LOUD_S:
                    due[name] = phone
                elif rev < message.rev:
                    later.append(at + LOUD_S - now)
            if due:
                took = await self._to_all(message, title, "", due, "time-sensitive")
                told |= dict.fromkeys(took, (message.rev, now))
                if (due.keys() - took) & self._phones.get(message.user_id, {}).keys():
                    if self._old(message):
                        return
                    await asyncio.sleep(min([next(tries), *later]))
            elif later:
                await asyncio.sleep(min(later))
            else:
                return

    def _old(self, message: Message) -> bool:
        """Told so long ago that Apple does not keep it any more: a sensor that stays wet for
        days does not sound with every other message, nor hold it up."""
        return self.clock.now() - datetime.fromisoformat(message.at) >= KEEP

    def _going(self, user_id: str, within: float | None = None) -> list[int]:
        """The emergencies of this person that go on; ``within``: that sounded in this time."""
        now, found = asyncio.get_running_loop().time(), []
        for number, at in [*self._loud.items()]:
            message = self.chat.message(number)
            if message is None or message.state or self._old(message):
                self._loud.pop(number, None)
            elif message.user_id == user_id and (within is None or now - at < within):
                found.append(number)
        return found

    async def _changes(self) -> None:
        """Until an emergency is over, or for a while."""
        self._ended.clear()
        try:
            await asyncio.wait_for(self._ended.wait(), FIRST_S / 10)
        except TimeoutError:
            return

    async def _calm(self, user_id: str) -> None:
        """Until no emergency of this person goes on: what is quiet can wait for that, and must
        not take its place at Apple."""
        while self._going(user_id):
            await self._changes()

    # -- something about it changed --------------------------------------------------------------

    def changed(self, message: Message) -> None:
        """Something about a message is new. Where its notice still is, that changes too: quietly,
        or it goes (E10.32)."""
        if self.key is None:
            return
        if message.state:
            if (alarm := self._alarms.pop(message.id, None)) is not None:
                alarm.cancel()
            self._told.pop(message.id, None)
            if self._loud.pop(message.id, None) is not None:
                self._ended.set()
            self._over(message.id, message)
        elif message.id not in self._out and message.id not in self._alarms:
            return
        elif message.tone == "emergency":
            # Never a silent version: that could be the only one a phone gets. So not at once,
            # but a minute after the last one, and then with its sound.
            self.alarm(message.id, self._title.get(message.id, "HouseMind"), again=False)
        elif (going := self._quiets.get(message.id)) is None or going.done():
            self._quiets[message.id] = self.soon(self._quietly(message.id))

    async def _quietly(self, number: int) -> None:
        """As it is once it can go: however much changed meanwhile, that is one notice."""
        if (message := self.chat.message(number)) is not None:
            await self._calm(message.user_id)
        message = self.chat.message(number)
        if message is None or message.state:
            return
        there = self._out.get(number, set())
        phones = self._phones.get(message.user_id, {})
        phones = {n: p for n, p in phones.items() if (message.user_id, n) in there}
        self._quiets.pop(number, None)
        if phones:
            title = self._title.get(number, "HouseMind")
            await self._to_all(message, title, "", phones, "passive")

    def _over(self, number: int, message: Message | None) -> None:
        """It is answered or solved: off every phone that may still show it."""
        for where in [*self._out.get(number, ())]:
            if message is None or message.tone != "emergency":
                self._not_there(number, where)
                self._take_off(number, where)
            elif (number, where) not in self._closing:
                self._closing.add((number, where))
                self.soon(self._closed(message, where))
        self._keep_notices()

    def _take_off(self, number: int, where: Where) -> None:
        gone = self._gone.setdefault(where, [])
        if number not in gone:
            gone.append(number)
            del gone[:-50]
        if where not in self._sweeps:
            self._sweeps[where] = self.soon(self._sweep(where))

    async def _closed(self, message: Message, where: Where) -> None:
        """ "Rook in de keuken" does not simply disappear: in its place comes, without a sound,
        that it is over, or that nobody can tell. That works too when iOS does not start the app
        for it. Until Apple took that, the phone counts as still showing the emergency, also
        after a restart."""
        try:
            first = re.split(r"(?<=[.!?])\s", message.text, maxsplit=1)[0]
            words = self.over(message.user_id, first, message.id in self.sure)
            shown = inside(message, self._title.get(message.id, "HouseMind"), words)
            for wait in RETRY_S:
                await self._calm(where[0])
                phone = self._phones.get(where[0], {}).get(where[1])
                if phone is None or where not in self._out.get(message.id, ()):
                    return  # gone, or its app was opened meanwhile
                reply = await self._show(phone, where, message.id, shown, "passive", "10")
                if reply.ok:
                    self._not_there(message.id, where)
                    return
                await asyncio.sleep(wait)
            self._not_there(message.id, where)
            self._take_off(message.id, where)  # then at least away, with the next word
        finally:
            self._closing.discard((message.id, where))
            self._keep_notices()

    async def _sweep(self, where: Where) -> None:
        """One silent word for everything that is over: iOS keeps only the last one, and gives
        the app few of them (design 180.3)."""
        try:
            for wait in TAKE_AWAY_S:
                await asyncio.sleep(wait or COLLECT_S)
                await self._calm(where[0])
                phone = self._phones.get(where[0], {}).get(where[1])
                if phone is None or not (numbers := self._gone.get(where)):
                    return
                sent = [*numbers]
                if (await self._send_gone(phone, sent)).ok and self._gone.get(where) == sent:
                    return  # kept: they go along with the next word, until the app opens
        finally:
            if self._sweeps.get(where) is asyncio.current_task():
                del self._sweeps[where]

    async def _send_gone(self, phone: Phone, numbers: list[int]) -> Reply:
        body = {"aps": {"content-available": 1}, "gone": numbers}
        return await self._send(None, phone, _headers("background", "5"), body)

    # -- to Apple -----------------------------------------------------------------------------

    async def _to_all(
        self, message: Message, title: str, text: str, phones: dict[str, Phone], level: str
    ) -> set[str]:
        """Which of these phones got it."""
        self._title[message.id] = title
        while len(self._title) > 400:
            del self._title[next(iter(self._title))]
        if level == "time-sensitive":
            self._loud[message.id] = asyncio.get_running_loop().time()
        shown = inside(message, title, text)

        async def one(name: str, phone: Phone) -> bool:
            try:
                return await really(name, phone)
            except Exception:  # one phone is no reason that the others hear nothing
                _LOGGER.exception("A notice for one phone failed")
                return False

        async def really(name: str, phone: Phone) -> bool:
            where = (message.user_id, name)
            # Before the answer: what is over meanwhile has to be taken off this phone too.
            self._out.setdefault(message.id, set()).add(where)
            quiet = level == "passive"
            reply = await self._show(phone, where, message.id, shown, level, "5" if quiet else "10")
            # Without an answer nobody knows, so perhaps it is there; without a line it is not.
            perhaps = reply.ok or (reply.status == 0 and reply.reason != "unreachable")
            if not perhaps:
                self._not_there(message.id, where)
            now = self.chat.message(message.id)
            if (now is None or now.state) and perhaps:
                self._out.setdefault(message.id, set()).add(where)
                self._over(message.id, now)  # it was answered on its way there
            return reply.ok

        names = [*phones]
        took = await asyncio.gather(*(one(name, phones[name]) for name in names))
        while len(self._out) > 200:  # a phone that never opens its app
            del self._out[next(iter(self._out))]
        self._keep_notices()
        return {name for name, ok in zip(names, took, strict=True) if ok}

    async def _show(
        self,
        phone: Phone,
        where: Where,
        number: int,
        shown: dict[str, Any],
        level: str,
        priority: str,
    ) -> Reply:
        urgent = level == "time-sensitive"
        aps: dict[str, Any] = {
            # What a phone shows that cannot open the text, as after it started anew: in its own
            # language, from the app. That it is urgent, Apple sees anyway.
            "alert": {"title": "HouseMind", "loc-key": "push.urgent" if urgent else "push.new"},
            "mutable-content": 1,
            "interruption-level": level,
            "thread-id": "housemind",
        }
        if level != "passive":
            aps["sound"] = "default"
        body = {"aps": aps, "message": number, "box": locked(phone, shown)}
        headers = {**_headers("alert", priority), "apns-collapse-id": f"m{number}"}
        return await self._send(where, phone, headers, body)

    async def _send(
        self, where: Where | None, phone: Phone, headers: dict[str, str], body: dict[str, Any]
    ) -> Reply:
        key = self.key
        if key is None:
            return Reply(0, "no key")
        data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()

        async def once(test: bool) -> Reply:
            mine = {"authorization": f"bearer {key.signed()}", "apns-topic": phone.app, **headers}
            return await self.apple.send(phone.token, mine, data, test=test)

        reply = await once(phone.test)
        if reply.reason == "ExpiredProviderToken":
            key.renew()
            reply = await once(phone.test)
        elif reply.reason == "UnrelatedKeyIdInToken":
            self.apple.close()  # a line belongs to the key it was opened with
            reply = await once(phone.test)
        if reply.reason in ("BadDeviceToken", "BadEnvironmentKeyIdInToken") and where:
            # From Xcode or from Apple's shop: each has an address book of its own.
            other = await once(not phone.test)
            if other.ok:
                reply = other
                self._moved(where, phone, replace(phone, test=not phone.test))
        if reply.ok:
            if self.key is key:
                self._in_trouble("")
        elif reply.reason in GONE or reply.status == 410:
            if where:
                self._moved(where, phone, None)
                _LOGGER.info("A phone does not take notices any more")
        elif self.key is not key:
            pass  # another key was filled in meanwhile
        elif reply.reason in WRONG_KEY:
            _LOGGER.warning("Apple does not take the key of the phone app: %s", reply.reason)
            self._in_trouble("key")
        elif reply.reason == "BadEnvironmentKeyIdInToken" and not phone.test:
            self._in_trouble("environment")  # a key for apps from Xcode only
        else:
            _LOGGER.info("Apple did not take a notice: %s %s", reply.status, reply.reason)
        self.said = reply
        return reply

    def _moved(self, where: Where, was: Phone, now: Phone | None) -> None:
        """Only when it is still the same phone there: it may have signed out meanwhile."""
        phones = self._phones.get(where[0], {})
        if phones.get(where[1]) != was:
            return
        if now is None:
            del phones[where[1]]
        else:
            phones[where[1]] = now
        self._keep()

    async def try_out(self, number: int, title: str) -> str:
        """One notice to the phones of whoever asks, also while the app is open: what came of
        it, as a word."""
        message = self.chat.message(number)
        if self.key is None:
            return "no_key"
        if message is None or not (phones := self._able(message.user_id, SIGNED_IN)):
            return "no_phone"
        if await self._to_all(message, title, "", phones, "active"):
            return "sent"
        if self.said.reason in NOT_ITS_APP or self.trouble == "key":
            return "key"
        if self.trouble or self.said.reason == "BadEnvironmentKeyIdInToken":
            return "environment"
        return "failed" if self.phones(message.user_id) else "no_phone"

    # -- kept, and stopping -------------------------------------------------------------------

    def _keep_notices(self) -> None:
        if self._keeper is None or self._keeper.done():
            self._keeper = asyncio.create_task(self._keep_soon(), name="housemind-push-keep")

    async def _keep_soon(self) -> None:
        await asyncio.sleep(1)
        await self.save()

    async def save(self) -> None:
        """Which notices are out there, so that they go off the phones after a restart too. Not
        before what was kept is read: a start that fails must not wipe it."""
        if not self._loaded:
            return
        kept = {
            "out": {str(n): [[*w] for w in sorted(there)] for n, there in self._out.items()},
            "title": {str(n): self._title[n] for n in self._out if n in self._title},
            "gone": [[*where, numbers] for where, numbers in self._gone.items()],
            "had": {
                str(n): sorted({*self._had.get(n, ()), *self._told.get(n, ())})
                for n in {*self._had, *self._told}
                if n in self._out
            },
            "sure": sorted(n for n in self.sure if n in self._out),
            "trouble": self.trouble,
        }
        try:
            await self.chat.db.set_setting(NOTICES, kept)
        except Exception as why:
            _LOGGER.warning("Which notices are on a phone could not be kept: %s", why)

    async def close(self) -> None:
        """HouseMind stops: what still waits goes the other way now, and nothing waits longer."""
        self._stops.set()
        for task in [*self._alarms.values(), *self._sweeps.values()]:
            task.cancel()
        if self._work:
            await asyncio.wait([*self._work], timeout=3)
        for task in [*self._work]:
            task.cancel()
        if self._keeper is not None:
            self._keeper.cancel()
        await self.save()
        self.apple.close()


def _headers(kind: str, priority: str) -> dict[str, str]:
    return {
        "apns-push-type": kind,
        "apns-priority": priority,
        "apns-expiration": str(int(time.time() + KEEP.total_seconds())),
    }


__all__ = ["APP", "Phone", "PhonePush", "inside", "locked", "phone_of"]
