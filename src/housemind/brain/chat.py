"""The conversation with HouseMind as a list of messages, per person (E11.58, design 179).

What someone says to Vesta in the phone app, what she answers, and what HouseMind tells or asks
by itself: ready-made messages in the reader's language, with their buttons. The app only shows
them; it knows no device, room or rule (E11.59). A message keeps its number: when something about
it changes – answered, solved, new facts – the same number comes again with the new state, so the
conversation stays right, also when someone else answered (E10.32).

A message goes from memory to the phones at once, and to the disk after that: an emergency waits
for nothing (E9.7), and somebody without the app never waits for it either.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Protocol

from housemind.core.clock import Clock
from housemind.core.waiting import within
from housemind.memory.database import LOGBOOK_DAYS, Database

if TYPE_CHECKING:
    from housemind.brain.push import PhonePush

_LOGGER = logging.getLogger(__name__)

PAGE = 50  # messages at once, for a phone that asks what it missed or for older ones
TEXT_MAX = 4000
IN_MEMORY = 400  # the newest messages of everyone; what is still open stays however old it is
STORE_WAIT_S = 3.0
AGAIN_S = 30.0  # the disk did not take it: once more after this
# A phone that did not come by for this long is not used any more: then everything goes to the
# Home Assistant app again (design 179.5).
IN_USE = timedelta(days=7)
QUESTION = "q:"  # a question of Vesta herself in this conversation
RING = "ring:"  # somebody at the door, while someone is home (E11.67)

_COLUMNS = "id, rev, at, user_id, mine, tone, text, buttons, picked, state, tag, client, camera"


@dataclass(frozen=True, slots=True)
class Button:
    """``id`` means nothing to the app: it gives it back when someone taps. ``open``: an address
    the phone opens itself, only a telephone number (E9.18)."""

    id: str
    label: str
    open: str = ""


@dataclass(frozen=True, slots=True)
class Message:
    id: int
    rev: int  # goes up with every change, over everything: a phone asks what is newer
    at: str
    user_id: str
    text: str
    mine: bool = False
    tone: str = "normal"  # normal, important, emergency, note
    buttons: tuple[Button, ...] = field(default=())
    picked: str = ""  # the button someone chose, in its own words
    state: str = ""  # of theirs: arrived, done, lost; of HouseMind: "" (open), answered, over
    tag: str = ""  # what it is about, to change it later: a notice's topic or her question
    client: str = ""  # the number the phone gave it
    camera: str = ""  # the camera it is about, as the app knows it: to look at from here (B-753)

    @property
    def open(self) -> bool:
        return bool(self.tag) and not self.state

    def shown(self) -> dict[str, Any]:
        """As the app gets it."""
        out: dict[str, Any] = {
            "id": self.id,
            "rev": self.rev,
            "at": self.at,
            "mine": self.mine,
            "text": self.text,
            "tone": self.tone,
        }
        if self.buttons:
            out["buttons"] = [_button(b) for b in self.buttons]
        for key in ("picked", "state", "client", "camera"):
            if value := getattr(self, key):
                out[key] = value
        return out

    def row(self) -> tuple[Any, ...]:
        return (
            *(self.id, self.rev, self.at, self.user_id, int(self.mine), self.tone, self.text),
            json.dumps([_button(b) for b in self.buttons]),
            *(self.picked, self.state, self.tag, self.client, self.camera),
        )


def _button(button: Button) -> dict[str, str]:
    found = {"id": button.id, "label": button.label}
    return {**found, "open": button.open} if button.open else found


def _message(row: Any) -> Message:
    return Message(
        id=int(row["id"]),
        rev=int(row["rev"]),
        at=str(row["at"]),
        user_id=str(row["user_id"]),
        text=str(row["text"]),
        mine=bool(row["mine"]),
        tone=str(row["tone"]),
        buttons=tuple(Button(**b) for b in json.loads(row["buttons"] or "[]")),
        picked=str(row["picked"]),
        state=str(row["state"]),
        tag=str(row["tag"]),
        client=str(row["client"]),
        camera=str(row["camera"]),
    )


class Line(Protocol):
    """One phone that is connected now."""

    user_id: str
    phone: str  # which phone of this person
    looking: bool  # its app is open and somebody sees it
    got: int  # up to which change it showed the conversation

    def send(self, message: dict[str, Any]) -> None:
        """Into its own row: it never waits. ``ConnectionError`` when it is gone."""

    def close(self) -> None: ...


class Chat:
    def __init__(self, db: Database, clock: Clock) -> None:
        self.db = db
        self.clock = clock
        self.lines: set[Line] = set()
        self.push: PhonePush | None = None  # a notice while the app is closed (E11.65)
        # Told when someone is forgotten: what else is kept of their conversation goes too.
        self.on_forget: list[Callable[[str], None]] = []
        # Told of every new emergency, and of new facts that are told aloud: who is on the phone
        # with Vesta hears it at once (E11.66).
        self.on_emergency: list[Callable[[str, str], None]] = []
        self._messages: dict[int, Message] = {}
        self._last = self._rev = 0
        self._claimed: dict[tuple[str, str], None] = {}  # numbers of phones, seen lately
        self._unsaved: set[int] = set()
        self._saver: asyncio.Task[None] | None = None
        # Person → phone → when it last came by.
        self._seen: dict[str, dict[str, str]] = {}

    async def load(self) -> None:
        seen = await self.db.get_setting("phones", {})
        self._seen = {
            str(who): {str(phone): str(at) for phone, at in phones.items()}
            for who, phones in (seen.items() if isinstance(seen, dict) else ())
            if isinstance(phones, dict)
        }
        row = await self.db.fetchone("SELECT max(id) AS id, max(rev) AS rev FROM chat")
        self._last, self._rev = (int(row["id"] or 0), int(row["rev"] or 0)) if row else (0, 0)
        rows = await self.db.fetchall(
            f"SELECT {_COLUMNS} FROM chat WHERE id > ? OR (tag != '' AND state = '')"  # noqa: S608
            " OR state = 'arrived'",
            (self._last - IN_MEMORY,),
        )
        self._messages = {m.id: m for m in map(_message, rows)}
        # HouseMind stopped while it was busy with these. Whether it was done nobody knows, so it
        # is not simply done again: they see it, and say it once more if they want.
        for message in [*self._messages.values()]:
            if message.state == "arrived":
                self._change(message.id, state="lost")
            elif message.open and message.tag.startswith(RING):
                self._change(message.id, state="over", camera="")  # nobody stands there any more

    # -- who uses it ----------------------------------------------------------------------

    def uses(self, user_id: str) -> bool:
        """This person has the app: a phone is connected, or came by in the last week."""
        if any(line.user_id == user_id for line in self.lines):
            return True
        now = self.clock.now()
        return any(
            now - datetime.fromisoformat(at) < IN_USE for at in self._seen.get(user_id, {}).values()
        )

    def anybody(self) -> bool:
        """Does anyone in this house use the app?"""
        return bool(self.lines) or any(self._seen.values())

    def looking(self, user_id: str) -> list[Line]:
        """Phones on which somebody has this conversation open now."""
        return [line for line in self.lines if line.user_id == user_id and line.looking]

    def seen(self, user_id: str, phone: str) -> datetime | None:
        """When this phone last came by."""
        at = self._seen.get(user_id, {}).get(phone)
        return datetime.fromisoformat(at) if at is not None else None

    def last_phone(self, user_id: str) -> str | None:
        """The phone this person used last."""
        return (
            max((at, phone) for phone, at in phones.items())[1]
            if (phones := self._seen.get(user_id))
            else None
        )

    async def came_by(self, user_id: str, phone: str = "") -> None:
        now, phones = self.clock.now(), self._seen.setdefault(user_id, {})
        before = phones.get(phone)
        phones[phone] = now.isoformat()
        if before is None or now - datetime.fromisoformat(before) >= timedelta(hours=1):
            await self.db.set_setting("phones", self._seen)

    async def signed_out(self, user_id: str, phone: str = "") -> None:
        """This phone only: another of the same person goes on."""
        if self.push is not None:
            self.push.drop(user_id, phone)
        phones = self._seen.get(user_id, {})
        if phones.pop(phone, None) is not None:
            if not phones:
                del self._seen[user_id]
            await self.db.set_setting("phones", self._seen)

    async def forget(self, user_id: str) -> None:
        """'Vergeet mij' (E15.6): nothing of it stays, here or on the phones. Before the rows go
        from the disk, so nothing on its way there comes after."""
        for told in self.on_forget:
            told(user_id)
        self.tell(user_id, {"type": "cleared"})
        if self.push is not None:
            self.push.forget(user_id)
        for line in [*self.lines]:
            if line.user_id == user_id:
                self.lines.discard(line)
                line.close()
        self._seen.pop(user_id, None)
        self._claimed = {k: None for k in self._claimed if k[0] != user_id}
        gone = {i for i, m in self._messages.items() if m.user_id == user_id}
        for number in gone:
            del self._messages[number]
        self._unsaved -= gone
        await self.saved()
        if self.push is not None:
            await self.push.save()
        await self.db.set_setting("phones", self._seen)

    # -- messages -------------------------------------------------------------------------

    def add(
        self,
        user_id: str,
        text: str,
        *,
        tone: str = "normal",
        buttons: Iterable[Button] = (),
        tag: str = "",
        camera: str = "",
    ) -> int:
        """One more message of HouseMind. It is with the phones before anything is written."""
        number = self._new(
            user_id, text, tone=tone, buttons=tuple(buttons), tag=tag, camera=camera
        ).id
        if tone == "emergency":
            self._urgent(user_id, text)
        return number

    def _urgent(self, user_id: str, text: str) -> None:
        for told in self.on_emergency:
            try:
                told(user_id, text)
            except Exception:  # never in the way of the emergency itself, or of who comes next
                _LOGGER.exception("An emergency could not be told in a call")

    def said(self, user_id: str, text: str) -> int:
        """What someone said in a call: she is answering it already."""
        return self._new(user_id, text, mine=True, state="done").id

    def _new(self, user_id: str, text: str, **rest: Any) -> Message:
        self._last += 1
        self._rev += 1
        at = self.clock.now().isoformat()
        message = Message(self._last, self._rev, at, user_id, text[:TEXT_MAX], **rest)
        self._put(message)
        return message

    def _put(self, message: Message) -> None:
        self._messages[message.id] = message
        self._unsaved.add(message.id)
        self.tell(message.user_id, {"type": "message", "message": message.shown()})
        self._save_soon()
        if len(self._messages) > 2 * IN_MEMORY:
            busy = self._unsaved | {
                i for i, m in self._messages.items() if m.open or m.state == "arrived"
            }
            for number in sorted(self._messages)[:-IN_MEMORY]:
                if number not in busy:
                    del self._messages[number]

    def claim(self, user_id: str, client: str) -> bool:
        """Is this number of a phone new here? Said at once, so that two that come together are
        never both new (B-717)."""
        if (user_id, client) in self._claimed:
            return False
        self._claimed[user_id, client] = None
        while len(self._claimed) > 1000:
            del self._claimed[next(iter(self._claimed))]
        return True

    def unclaim(self, user_id: str, client: str) -> None:
        """Nothing became of it: the phone may send it again."""
        self._claimed.pop((user_id, client), None)

    async def before(self, user_id: str, client: str) -> Message | None:
        """What someone said under this number before."""
        for message in self._messages.values():
            if message.client == client and message.user_id == user_id:
                return message
        row = await self.db.fetchone(
            f"SELECT {_COLUMNS} FROM chat WHERE user_id = ? AND client = ?",  # noqa: S608
            (user_id, client),
        )
        return _message(row) if row is not None else None

    async def heard(self, user_id: str, text: str, client: str) -> int:
        """What someone said. "Arrived" means that it stays, also when HouseMind stops now: so
        this one is on the disk first – as long as that takes no longer than a moment."""
        self._last += 1
        self._rev += 1
        at = self.clock.now().isoformat()
        message = Message(
            self._last, self._rev, at, user_id, text, mine=True, state="arrived", client=client
        )
        self._messages[message.id] = message
        self._unsaved.add(message.id)
        await self.saved()
        if message.id in self._messages:  # not forgotten meanwhile
            self.tell(user_id, {"type": "message", "message": message.shown()})
        return message.id

    def _change(self, number: int, quiet: bool = False, **new: Any) -> None:
        message = self._messages.get(number)
        if message is None or all(getattr(message, k) == v for k, v in new.items()):
            return
        self._rev += 1
        new_one = replace(message, rev=self._rev, **new)
        self._put(new_one)
        if self.push is not None and not quiet:
            self.push.changed(new_one)

    def done(self, number: int) -> None:
        self._change(number, state="done")

    async def picked(self, message: Message, label: str) -> None:
        """Someone chose: that takes the place of the buttons."""
        self._messages.setdefault(message.id, message)
        self._change(message.id, buttons=(), picked=label, state="answered")

    async def over(self, message: Message) -> None:
        self._messages.setdefault(message.id, message)
        self._change(message.id, buttons=(), state="over")

    def close(self, tag: str, sure: bool = False) -> None:
        """What this was about is answered or solved: no more buttons, for everyone."""
        for message in [m for m in self._messages.values() if m.open and m.tag == tag]:
            if sure and self.push is not None:
                self.push.sure.add(message.id)
            self._change(message.id, buttons=(), state="over", camera="")

    def close_all(self, kind: str) -> None:
        """Everything of this kind (the beginning of a tag) is over."""
        for tag in {m.tag for m in self._messages.values() if m.open and m.tag.startswith(kind)}:
            self.close(tag)

    def renew(
        self, tag: str, user_id: str, text: str, told: bool = False, camera: str = ""
    ) -> None:
        """The same message with new facts ("3 keer iemand op de oprit"). ``told``: whoever
        calls this sends its notice again too, with its sound. ``camera``: the one that saw
        something last."""
        for message in [m for m in self._messages.values() if m.open and m.tag == tag]:
            if message.user_id == user_id:
                new = message.text != text[:TEXT_MAX]
                own = {"camera": camera} if camera else {}
                self._change(message.id, quiet=told, text=text[:TEXT_MAX], **own)
                if new and told and message.tone == "emergency":
                    self._urgent(user_id, text)

    def about(self, tag: str, user_id: str) -> int | None:
        """The newest open message of this person about this."""
        mine = [m for m in self._messages.values() if m.open and m.user_id == user_id]
        return max((m.id for m in mine if m.tag == tag), default=None)

    def open_since(self, at: datetime) -> list[Message]:
        """What HouseMind told since then and is not answered or solved."""
        return [m for m in self._messages.values() if m.open and m.at >= at.isoformat()]

    def message(self, number: int) -> Message | None:
        """As it is now; None when it is gone or long ago."""
        return self._messages.get(number)

    def one_question(self, user_id: str, key: str | None) -> None:
        """Vesta has one question at a time: the buttons of every other one go."""
        for message in [m for m in self._messages.values() if m.open and m.user_id == user_id]:
            if message.tag.startswith(QUESTION) and message.tag != f"{QUESTION}{key}":
                self._change(message.id, buttons=(), state="over")

    # -- looking back ---------------------------------------------------------------------

    def _mine(self, user_id: str) -> dict[int, Message]:
        """What memory has of this person, still within the week it is kept (E15.7)."""
        since = (self.clock.now() - timedelta(days=LOGBOOK_DAYS)).isoformat()
        return {
            i: m
            for i, m in self._messages.items()
            if m.user_id == user_id and (m.at >= since or m.open)
        }

    async def one(self, user_id: str, number: int) -> Message | None:
        there = self._messages.get(number)
        if there is None:
            row = await self.db.fetchone(
                f"SELECT {_COLUMNS} FROM chat WHERE id = ?",  # noqa: S608
                (number,),
            )
            there = _message(row) if row is not None else None
        return there if there is not None and there.user_id == user_id else None

    async def kept(self, user_id: str) -> tuple[int, int]:
        """The oldest message of this person that is still kept, and the newest change there is."""
        row = await self.db.fetchone(
            "SELECT min(id) AS first, max(rev) AS last FROM chat WHERE user_id = ?", (user_id,)
        )
        mine = self._mine(user_id).values()
        first = [m.id for m in mine] + ([int(row["first"])] if row and row["first"] else [])
        last = [m.rev for m in mine] + ([int(row["last"])] if row and row["last"] else [])
        return min(first, default=0), max(last, default=0)

    async def missed(self, user_id: str, rev: int) -> tuple[list[Message], bool]:
        """What came or changed since a phone was here, the oldest first; whether there is more.
        A phone that has nothing gets the newest page only."""
        if rev <= 0:
            return await self.older(user_id, 0)
        rows = await self.db.fetchall(
            f"SELECT {_COLUMNS} FROM chat WHERE user_id = ? AND rev > ?"  # noqa: S608
            " ORDER BY rev LIMIT ?",
            (user_id, rev, PAGE + 1),
        )
        found = {m.id: m for m in map(_message, rows)}
        found |= {i: m for i, m in self._mine(user_id).items() if m.rev > rev}  # the newest state
        page = sorted(found.values(), key=lambda m: m.rev)
        return page[:PAGE], len(page) > PAGE

    async def older(self, user_id: str, before: int) -> tuple[list[Message], bool]:
        """A page from before that message (0: the newest), in the order of the conversation."""
        rows = await self.db.fetchall(
            f"SELECT {_COLUMNS} FROM chat WHERE user_id = ? AND (? = 0 OR id < ?)"  # noqa: S608
            " ORDER BY id DESC LIMIT ?",
            (user_id, before, before, PAGE + 1),
        )
        found = {m.id: m for m in map(_message, rows)}
        found |= {i: m for i, m in self._mine(user_id).items() if not before or i < before}
        page = sorted(found.values(), key=lambda m: -m.id)
        return page[:PAGE][::-1], len(page) > PAGE

    # -- to the phones --------------------------------------------------------------------

    def tell(self, user_id: str, message: dict[str, Any]) -> None:
        """To every phone of this person that is connected now. One that went away hears it when
        it comes back."""
        for line in [*self.lines]:
            if line.user_id != user_id:
                continue
            try:
                line.send(message)
            except ConnectionError:
                self.lines.discard(line)

    # -- to the disk ----------------------------------------------------------------------

    def _save_soon(self) -> None:
        if self._saver is None or self._saver.done():
            self._saver = asyncio.create_task(self._save(), name="housemind-chat")

    async def saved(self) -> None:
        """Everything up to now is on the disk, or the disk is too slow for that."""
        if self._unsaved:
            self._save_soon()
        if self._saver is not None and not self._saver.done():
            await asyncio.wait({self._saver}, timeout=STORE_WAIT_S)

    async def _save(self) -> None:
        while self._unsaved:
            now = [self._messages[i] for i in sorted(self._unsaved) if i in self._messages]
            marks = ",".join("?" * 13)
            sql = f"INSERT OR REPLACE INTO chat({_COLUMNS}) VALUES({marks})"

            def write(conn: sqlite3.Connection, now: list[Message] = now, sql: str = sql) -> None:
                conn.executemany(sql, [m.row() for m in now])

            try:
                await self.db.transaction(write)
            except Exception as why:
                _LOGGER.warning("The conversation could not be kept now: %s", why)
                await asyncio.sleep(AGAIN_S)
                continue
            kept = {m.id for m in now if self._messages.get(m.id) is m}
            self._unsaved = {i for i in self._unsaved - kept if i in self._messages}

    async def close_down(self) -> None:
        """HouseMind stops: what is new goes to the disk first."""
        await within(self.saved(), STORE_WAIT_S, "keeping the conversation")
        if self._saver is not None and not self._saver.done():
            self._saver.cancel()
