"""The phone app's line (E11.58 – E11.62, design 179): a phone talks with HouseMind over Home
Assistant, through the integration, and never straight to this App.

To HouseMind a phone is a screen like any other: the same conversation with Vesta, the same
safety gate, the same Logboek. What it may do is a short list – talk, answer, look back, look at
a camera – whatever a phone sends (B-723). What a screen shows in a window becomes a message in
the conversation (``brain/chat.py``), and that is all the app gets.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
from contextlib import suppress
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote

from aiohttp import WSCloseCode, WSMsgType, web

from housemind.brain.chat import QUESTION, Button, Message
from housemind.brain.conversation import KEEP
from housemind.brain.proposals import Answer
from housemind.server import views
from housemind.server.bridge import PREFIX, authorised
from housemind.server.web import APP_KEY, MAX_PER_SECOND, QUESTIONS, SESSIONS_KEY, Session
from housemind.world.house_mode import HouseMode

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

    def close(self) -> None:
        """After what is still on its way to it."""
        self._ends = True
        with suppress(asyncio.QueueFull):
            self._row.put_nowait({})

    async def _write(self) -> None:
        try:
            while not self.ws.closed and (message := await self._row.get()):
                await self.ws.send_json(message)
        except (ConnectionError, RuntimeError):
            pass  # it went away; what it missed, it asks when it is back
        finally:
            if not self.ws.closed:
                await self.ws.close(code=WSCloseCode.TRY_AGAIN_LATER)

    def gone(self) -> None:
        self._writer.cancel()


class _NoScreen:
    """There is no screen: what is said goes to the conversation, phone or no phone."""

    closed = False

    async def send_json(self, message: dict[str, Any]) -> None: ...
    async def send_bytes(self, data: bytes) -> None: ...
    async def close(self, **_: Any) -> None: ...


class Phone(Session):
    """Someone's conversation in the app: one per person, however many phones they have. It
    counts as a screen while one of those is connected, and stays as long as a conversation does
    after that: whoever locks the phone for a moment can still say yes."""

    by_herself = False  # what Vesta says of her own accord comes as a notice, once (E11.60)

    def __init__(self, app: web.Application, user_id: str, name: str | None) -> None:
        super().__init__(app, _NoScreen(), user_id, name)  # type: ignore[arg-type]
        self.trusted_local = False  # only who Home Assistant says is an administrator
        self.chat = self.hm.chat
        self._state: dict[str, Any] = {}
        self._doing: set[asyncio.Task[None]] = set()
        self._tapped: set[int] = set()  # messages whose button is being done now
        self._taps: dict[str, asyncio.Future[bool]] = {}  # … by the number the phone gave it
        self._busy = 0  # how many things someone said that she still works on

    def _channel(self) -> str:
        return "phone"

    def stop(self) -> None:
        for task in [*self._doing]:
            task.cancel()

    # -- from HouseMind, as messages ----------------------------------------------------------

    async def push(self) -> None:
        """Of the whole picture a phone gets one thing: how the house is, in a sentence."""
        await self.refresh()
        state = await self.state()
        if state != self._state:
            self._state = state
            self.chat.tell(self.user_id, {"type": "state", **state})

    async def state(self) -> dict[str, Any]:
        viewer = self.viewer or await self.refresh()
        line = await views.status_line(self.hm, self.lang)
        orb = self.hm.orb_state(thinking=False, admin=viewer.is_admin, level=viewer.level)
        cameras = [{"id": key, "name": name} for key, (_, name) in self.cameras().items()]
        return {
            "line": line,
            "orb": orb,
            "name": self.hm.vesta_name(self.lang),
            "cameras": cameras,
        }

    # -- the cameras (E11.61) -----------------------------------------------------------------

    def cameras(self) -> dict[str, tuple[str, str]]:
        """Which cameras this person may look at now, and what each is called: outside always;
        inside only an administrator, while everyone is away or the alarm goes off. A camera of
        which HouseMind does not know that it hangs outside, counts as inside."""
        hm, viewer = self.hm, self.viewer
        if hm.world is None or hm.router is None or viewer is None or hm.cameras is None:
            return {}
        nobody = hm.world.modes.mode in (HouseMode.AWAY, HouseMode.VACATION)
        inside = viewer.is_admin and (nobody or bool(hm.security.going))
        found = {}
        for entity in hm.cameras.places():
            area = hm.model.area_of(entity.entity_id)
            outside = area is not None and hm.area_roles.get(area.id) == "outside"
            state = hm.world.states.get(entity.entity_id)
            if (outside or inside) and state is not None and state.available:
                # A number that says nothing: the app gets no ids of Home Assistant (E11.59).
                key = hm.router.signer.sign(entity.entity_id).rpartition("|")[2]
                found[key] = (entity.entity_id, entity.name or (area.name if area else ""))
        return found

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

    async def toast(self, *_: Any) -> None:
        """What HouseMind did is in the Logboek; the conversation is about what is said."""

    async def send(self, message: dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "say":
            self._said(message)
        elif kind == "partial":
            self.chat.tell(self.user_id, {"type": "writing", "text": message["text"]})
        elif kind == "saved" and message.get("problem"):
            self.chat.add(self.user_id, str(message["text"]), tone="note")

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
        number = self.chat.add(self.user_id, str(message["text"]), buttons=buttons, tag=tag)
        push = self.chat.push
        if push is not None and push.reaches(self.user_id):
            # Whoever put the phone away meanwhile, gets her answer as a notice (E11.65).
            push.soon(push.notice(number, self.hm.vesta_name(self.lang)))

    async def _offer_ask(self, viewer: views.Viewer) -> None:
        """Her questions come as messages of their own, by the rules for a phone."""

    async def _voice(self, text: str, asks: bool = False) -> None:
        """In the conversation she is read, not heard."""

    # -- from the phone -------------------------------------------------------------------

    def soon(self, line: Line, data: dict[str, Any]) -> None:
        """Say, tap or look: in its own time, so the line stays free meanwhile."""
        if data["type"] == "look":
            doing = self._look(line, data.get("camera"))
        else:
            doing = self._do(line, data)
        task = asyncio.create_task(doing, name="housemind-phone-do")
        self._doing.add(task)
        task.add_done_callback(self._ended)

    def _ended(self, task: asyncio.Task[None]) -> None:
        self._doing.discard(task)
        if not task.cancelled() and (error := task.exception()) is not None:
            _LOGGER.error("Something for a phone failed", exc_info=error)

    async def _do(self, line: Line, data: dict[str, Any]) -> None:
        ok = False
        try:
            ok = await (self._say(data) if data["type"] == "say" else self._tap(data))
        except Exception:
            _LOGGER.exception("A phone's %s failed", data.get("type"))
            await self._refuse("ui.went_wrong")
        with suppress(ConnectionError):  # gone: it asks again when it is back
            line.send({"type": "done", "n": data.get("n"), "ok": ok})

    async def _say(self, data: dict[str, Any]) -> bool:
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
                await self._heard(text.strip(), False)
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
        spoken = kind == "sound"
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
            phone.stop()

    async def stop(_: web.Application) -> None:
        """HouseMind stops: the phones hear it at once and come back by themselves, as a screen
        does; stopping waits for none of them."""
        for phone in phones.values():
            phone.stop()
        for one in [*hm.chat.lines]:
            one.close()

    hm.chat.on_forget.append(forgotten)
    app.on_shutdown.append(stop)
    app.router.add_get(f"{PREFIX}phone", line)


__all__ = ["OLDEST", "PROTOCOL", "Line", "Phone", "routes"]
