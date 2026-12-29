"""The App's web server: the UI through Home Assistant Ingress and one live websocket (E15.9).

Only Home Assistant's Ingress proxy may connect when running as an App; the logged-in HA
user arrives in the ``X-Remote-User-*`` headers set by Ingress.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import secrets
from dataclasses import replace
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

from aiohttp import WSCloseCode, WSMsgType, web

from housemind import __version__
from housemind.ai.live import about_from
from housemind.ai.service import TASKS as AI_TASKS
from housemind.ai.service import AIConfig
from housemind.ai.voice import VoiceUnavailable, key_like
from housemind.brain import house_settings, setting_up, settings_file, start_over, stepwish
from housemind.brain import parts as part_list
from housemind.brain.briefing import PARTS
from housemind.brain.conversation import Asked, Conversation, plain
from housemind.brain.conversation import choice as choice_of
from housemind.brain.days import KINDS
from housemind.brain.later import later
from housemind.brain.library import NAME_LENGTH, good_name
from housemind.brain.notify import ALL_CAMERAS, kind_key, later_until
from housemind.brain.proposals import Answer
from housemind.brain.readiness import readiness
from housemind.brain.rules import RULE_HEAT, HouseRule, read_back
from housemind.brain.security import answer as answer_alarm
from housemind.brain.talk import normalise
from housemind.brain.voice import Moment
from housemind.core.degrees import typed
from housemind.demo.play import Busy, Locked, Play
from housemind.kept import REPLACED_TOPIC
from housemind.parts import appliances, own_voice, phone_app, testing_phone
from housemind.runtime import DOMAINS, HouseMind
from housemind.safety.gate import Decision, Layer
from housemind.server import bridge, manual, views
from housemind.server.calling import Calling, Talk, which
from housemind.server.logbook import logbook, period_of
from housemind.server.naming_view import naming_view
from housemind.server.others import by_others
from housemind.server.tidy_view import tidy_view

_LOGGER = logging.getLogger(__name__)


class _QuietBridge(logging.Filter):
    """The integration asks for the state every 20 seconds: a success is not worth a log
    line, as it would bury everything else; a failure still is."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not ("/integration/state" in message and '" 200 ' in message)


logging.getLogger("aiohttp.access").addFilter(_QuietBridge())

INGRESS_PROXY_IP = "172.30.32.2"
LOCAL_USER = "local-user"
# What answers her or asks her something: one at a time, also with what is said over a line.
TALKING = frozenset(
    {
        "orb_tap",
        "talk",
        "choice",
        "ask_why",
        "ask_shown",
        "answer",
        "notification",
        "confirm_rule",
        "undo",
        "why",
        "listen_end",
        "house_mode",
    }
)
ANSWER_ALOUD = ("proposal", "task", "unusual")  # her own questions she listens after by herself
QUESTIONS = ("confirm", "ask", "choices", "offer")  # what makes her words a question
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "font-src 'self'; img-src 'self' data:; media-src 'self' data: blob:; connect-src 'self'; "
    "frame-ancestors 'self'; base-uri 'self'; form-action 'none'"
)

APP_KEY = web.AppKey("housemind", HouseMind)
INGRESS_ONLY_KEY = web.AppKey("ingress_only", bool)
DEMO_KEY = web.AppKey("demo", bool)
PLAY_KEY = web.AppKey("play", Play)  # 'Speel het huis': only a demo house has it (E17.3)
FONTS_KEY = web.AppKey("manual_fonts", str)  # the app's fonts, for the manual page (E18.8)
SESSIONS_KEY = web.AppKey("sessions", set["Session"])
TICKS_KEY = web.AppKey("ticks", asyncio.Lock)  # one tick at a time, from whichever screen
MAX_AUDIO = 16000 * 2 * 8  # 8 seconds of 16 kHz 16-bit sound
MIN_AUDIO = 16000 * 2 // 4  # less than a quarter second: nothing was said
HEALTH_STALE = timedelta(minutes=10)  # no round of thinking for this long: stuck
MAX_SESSIONS = 50  # screens open at once: a house has a handful (QA 3, gat 10)
MAX_PER_SECOND = 20  # messages a second from one screen
PUSH_GAP_S = 0.2  # at most five pictures a second to one screen (code QA 3, punt 11)
_TEXTS_JSON: dict[int, tuple[object, str]] = {}  # a language's texts, as JSON once


def _as_json(key: str, value: Any) -> str:
    """A part of the picture as JSON; a language's texts only once (code QA 3, punt 11): the
    same dictionary until a language file changes."""
    if key != "texts":
        return json.dumps(value)
    kept = _TEXTS_JSON.get(id(value))
    if kept is None or kept[0] is not value:
        kept = (value, json.dumps(value))
        if len(_TEXTS_JSON) > 8:
            _TEXTS_JSON.clear()  # languages changed: the old ones go
        _TEXTS_JSON[id(value)] = kept
    return kept[1]


@web.middleware
async def security(request: web.Request, handler: Any) -> web.StreamResponse:
    response: web.StreamResponse
    from_ha = request.path.startswith(bridge.PREFIX) and bridge.from_home_assistant(request)
    if request.app[INGRESS_ONLY_KEY] and request.remote != INGRESS_PROXY_IP and not from_ha:
        response = web.Response(
            status=403, text="HouseMind is only reachable through Home Assistant."
        )
    elif _foreign_origin(request) or _not_local(request):
        response = web.Response(status=403, text="origin")
    else:
        response = await handler(request)
    # The live connection only to this App's own host (QA 3, gat 10): 'self', and for older
    # browsers, which do not count ws and wss as 'self', the host by name. The manual adds its
    # own scripts.
    response.headers.setdefault("Content-Security-Policy", _with_own_socket(CSP, request))
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = "camera=(), geolocation=(), microphone=(self)"
    return response


def _with_own_socket(policy: str, request: web.Request) -> str:
    host = request.headers.get("X-Forwarded-Host") or request.host
    if not re.fullmatch(r"[A-Za-z0-9.\-\[\]:]+", host or ""):
        return policy
    return policy.replace("connect-src 'self'", f"connect-src 'self' wss://{host} ws://{host}", 1)


_LOOPBACK = frozenset({"127.0.0.1", "localhost", "[::1]", "::1"})


def _not_local(request: web.Request) -> bool:
    """Outside Home Assistant the App listens on this computer only, and the person at the
    keyboard is its administrator; a page elsewhere that points its own name at this computer
    (DNS rebinding) must not be let in (QA 3, gat 10)."""
    if request.app[INGRESS_ONLY_KEY]:
        return False
    name = (
        request.host.rsplit(":", 1)[0]
        if not request.host.startswith("[")
        else (request.host.split("]", 1)[0] + "]")
    )
    return name.lower() not in _LOOPBACK


def _foreign_origin(request: web.Request) -> bool:
    """A change or the live connection from another website (QA 2, L1): a page elsewhere
    must not talk to HouseMind with the person's Home Assistant login. A browser always says
    where it comes from; that must be this App's own host – as the browser saw it, or as Home
    Assistant passes it on through Ingress. No Origin: not a browser on another site."""
    if request.method in ("GET", "HEAD", "OPTIONS") and request.path != "/api/ws":
        return False
    origin = request.headers.get("Origin")
    if not origin:
        return False
    host = origin.split("://", 1)[-1].rstrip("/")
    return host not in {request.host, request.headers.get("X-Forwarded-Host", "")}


def user_of(request: web.Request) -> tuple[str, str | None]:
    user_id = request.headers.get("X-Remote-User-Id")
    name = request.headers.get("X-Remote-User-Display-Name") or request.headers.get(
        "X-Remote-User-Name"
    )
    return (user_id or LOCAL_USER), name


async def say(hm: HouseMind, language: str, admin: bool = True, level: int = 4) -> str:
    """What an Orb tap says: the same as its colour. It names the message or question that
    colours it."""
    lang = hm.languages.resolve(language)
    t = hm.languages.text
    state = hm.orb_state(thinking=False, admin=admin, level=level)
    if state == "emergency" and hm.status.emergency is not None:
        what = t(lang, f"emergency.{hm.status.emergency.value}")
        return t(lang, "say.emergency", what=what)
    if state == "paused":
        return t(lang, "say.paused")
    if state in ("attention", "learning"):
        wanted = ("emergency", "important") if state == "attention" else ("learning",)
        for note in await hm.notifications():
            concerns = str(note.get("concerns", "home"))
            if note["kind"] not in wanted or concerns.startswith("user:"):
                continue
            if concerns == "admins" and not admin:
                continue
            text = t(lang, str(note["text_key"]), **json.loads(str(note["params"])))
            return t(lang, f"say.{state}", what=text)
    if state == "sleeping":
        return t(lang, "say.sleeping")
    if state == "secured":
        return t(lang, "say.secured")  # the alarm is on (E10.3)
    return t(lang, "say.calm")


class Session:
    """One open screen of one person."""

    by_herself = True  # what Vesta says of her own accord shows here (E10.10)
    # What she asks stands here to be read as well: so many seconds later somebody did. None: they
    # have to hear it.
    shows: float | None = 1.0

    def __init__(
        self, app: web.Application, ws: web.WebSocketResponse, user_id: str, name: str | None
    ) -> None:
        self.hm: HouseMind = app[APP_KEY]
        self.ws = ws
        self._ticks = app[TICKS_KEY]
        self._told_failed: set[str] = set()  # lists that could not be fetched, said once
        # While one Bewaren keeps a whole window: what there is to say, and whether something is
        # wrong with it – one answer in the end (E5.18). And which changes were not kept.
        self._told: list[tuple[str, bool]] | None = None
        self._left: list[int] = []
        self._answered = False  # did the current message already get an answer on screen?
        self.user_id, self.name = user_id, name
        # Outside HA, or in a demo house (nothing real), the person watching is the administrator.
        self.trusted_local = not app[INGRESS_ONLY_KEY] or app[DEMO_KEY]
        self.play: Play | None = app.get(PLAY_KEY)  # None in a real house (B-187)
        self.viewer: views.Viewer | None = None
        self.ha_language: str | None = None
        self.browser_language: str | None = None
        self.tablet: str | None = None  # this screen is a wall tablet in that area (E11.6)
        self.mic = False  # this screen may listen (a microphone, a safe connection: B-83)
        self.listening = False
        self.only_answer = False  # she listens after her own question (B-614)
        self.audio = bytearray()  # what was said, only until HA heard it – never kept
        self.talking = Conversation()  # her open question and the last sentences (E10.18)
        self.heard_now: str | None = None  # what was just said aloud, for her reply
        self.missed = 0  # times in a row she did not catch what was said
        self.calling = Calling(self)  # a flowing conversation over Google's line (E10.52)
        self.turn = asyncio.Lock()  # what is said there, never beside a tap or something typed
        self.pending_rules: dict[str, dict[str, Any]] = {}
        self.pending_do: dict[str, bool] = {}  # a big command that waits for a yes (E10.44)
        # A step to set, or the automation that steers it, waiting for yes or no (E4.25).
        self.pending_steps: dict[str, dict[str, Any]] = {}
        # Vesta asks what waits for an answer, one at a time (E10.28, B-96).
        self.ask: dict[str, Any] | None = None  # the question offered to this screen
        self.answered_at: datetime | None = None  # just answered one: "Ik heb nog een vraag"
        self.asks_quiet_until: datetime | None = None  # closed her window: not now
        self.pending_open: dict[str, str] | None = None  # "Zal ik het openen?" (E10.25)
        self.tap_notice: str | None = None  # a notice she mentioned on a tap, as her question
        # The newest picture, in this screen's own time (see push_soon).
        self._pushing: asyncio.Task[None] | None = None
        # What this screen has, part by part (S4): a screen that asks gets only what changed.
        self.partial = False
        self._sent: dict[str, str] = {}
        self._stale = False
        self._pushed_at = 0.0  # when this screen last got a picture (event loop time)
        # Brein › Apparaten as this screen has it: each device's state as last sent. None until
        # the list was asked; from then on only what changed follows by itself (E11.49).
        self._device_states: dict[str, str] | None = None
        # Test het huis (E17.4): the room this screen tests and the situation of Doe alsof –
        # only on this screen, gone when it closes (design 70.2).
        self.test_area: str | None = None
        self.test_chosen: list[str] = []
        # The lamps whose Standen window is open on this screen (E5.17): let go when it closes.
        self._naming_items: list[dict[str, Any]] = []  # a long 'Doe maar' comes in parts
        self.holding: set[str] = set()

    @property
    def can_talk(self) -> bool:
        """Somebody can speak to her here."""
        return self.mic

    def there(self) -> bool:
        """Is there still somebody at the other end of a conversation."""
        return not self.ws.closed

    def spoke(self, words: str) -> None:
        """What somebody said in a conversation; a screen shows it with her answer."""

    def unheard(self, text: str, talk: Talk) -> None:
        """Her answer to something said in a conversation that was over by then: it is read."""

    def behind(self) -> float:
        """How many seconds later than HouseMind thinks, she is heard here."""
        return 0.0

    def still_there(self) -> bool:
        """Is who tapped on her, or called her, still waiting for her first words?"""
        return True

    async def refresh(self) -> views.Viewer:
        viewer = await views.load_viewer(self.hm, self.user_id, self.name, self.trusted_local)
        viewer.ha_language = self.ha_language
        viewer.browser_language = self.browser_language
        if self.tablet is not None:
            # A shared screen: the calmest level of who is home (E2.7), the language of the
            # house – chosen in Vesta's settings, else HA's (E11.18, E10.13) – nobody's
            # personal settings and no house settings.
            levels = self.hm._levels_home()
            viewer.level = min(levels) if levels else 1
            viewer.is_admin = False
            viewer.preferences, viewer.consents = {}, {}
            viewer.ha_language = self.hm._language()
            viewer.browser_language = None
            viewer.tablet = self.tablet
        self.viewer = viewer
        return viewer

    @property
    def lang(self) -> str:
        return self.viewer.language(self.hm) if self.viewer else "en"

    async def push(self) -> None:
        if self.ws.closed:
            return
        viewer = await self.refresh()
        snapshot = await views.snapshot(self.hm, viewer)
        if self.play is not None and self.tablet is None:
            snapshot["demo"] = self.play.live()  # the demo bar: the house's own time (E17.3)
        message: dict[str, Any] = {"type": "snapshot", "snapshot": snapshot}
        if self.partial:
            # Only the parts that changed for this screen (S4): the whole picture is up to
            # 721 KB, of which 340 KB texts that never change.
            parts = {key: _as_json(key, value) for key, value in snapshot.items()}
            if self._sent:
                message["partial"] = True
                message["snapshot"] = {
                    key: snapshot[key] for key, sent in parts.items() if self._sent.get(key) != sent
                }
                message["gone"] = [key for key in self._sent if key not in parts]
            self._sent = parts
        await self.ws.send_json(message)
        await self._device_changes()
        await self._offer_ask(viewer)

    async def _device_changes(self) -> None:
        """Brein › Apparaten follows the house (E11.49): a screen that has the list gets each
        device's new state by itself – only what changed, a few dictionary lookups, so it costs
        a large house nothing."""
        if self._device_states is None or self.hm.world is None:
            return
        states = self.hm.world.states
        changed: dict[str, str] = {}
        for entity_id, sent in self._device_states.items():
            state = states.get(entity_id)
            now = state.state if state else ""
            if now != sent:
                changed[entity_id] = now
        if changed:
            self._device_states.update(changed)
            await self.send({"type": "data", "what": "device_states", "data": changed})

    def push_soon(self) -> None:
        """The newest picture, in this screen's own time: a screen that stopped reading never
        holds up the house, not even an emergency."""
        self._stale = True
        if self._pushing is None or self._pushing.done():
            self._pushing = asyncio.create_task(self._push_newest())

    async def _push_newest(self) -> None:
        loop = asyncio.get_running_loop()
        while self._stale and not self.ws.closed:
            # A busy house – a sensor every few milliseconds – gives a screen at most five
            # pictures a second; the newest is always the last (code QA 3, punt 11).
            wait = self._pushed_at + PUSH_GAP_S - loop.time()
            if wait > 0:
                await asyncio.sleep(wait)
            self._stale = False
            try:
                await self.push()
            except (ConnectionError, RuntimeError):
                return
            self._pushed_at = loop.time()

    async def _offer_ask(self, viewer: views.Viewer) -> None:
        """The most important question that waits for this person, in Vesta's words (E10.28).
        The app shows it when the person is done with what they are doing."""
        now = self.hm.clock.now()
        if await self.hm.setting("vesta_window") is False:
            # An administrator chose it for the whole house: her questions wait in Logboek, a
            # tap on her still asks them; no window by itself (E10.29).
            if self.ask is not None:
                await self.send({"type": "vesta_ask_gone", "key": self.ask["key"]})
                self.ask = None
            return
        if self.ask is not None:
            if await self.hm.vesta_ask_open(self.user_id, self.ask):
                return  # one at a time: it stays until it is answered or closed (E10.30)
            await self.send(
                {"type": "vesta_ask_gone", "key": self.ask["key"]}
            )  # answered elsewhere
            self.talking.answered(str(self.ask["key"]))  # a "ja" now answers nothing (E10.32)
            self.ask = None
        asks = await self.hm.vesta_asks(
            self.user_id, viewer.level, viewer.is_admin, self.tablet is not None
        )
        if not asks or (self.asks_quiet_until is not None and now < self.asks_quiet_until):
            return
        ask = asks[0]
        text = await self.hm.vesta_ask_text(self.user_id, self.lang, ask)
        follow = self.answered_at is not None and now - self.answered_at < ASK_FOLLOW
        if follow:
            text = f"{self.hm.vesta_says(self.lang, 'next_question', self.user_id)} {text}"
        actions = [*ask["actions"], *(["why"] if ask["kind"] == "proposal" else [])]
        about = await self.hm.ask_about(ask.get("proposal"), ask.get("notification"))
        self.ask = {
            **ask,
            **about,
            "text": text,
            "actions": actions,
        }  # Waarom? as a button (E10.18)
        await self.send(
            {
                "type": "vesta_ask",
                **self._ask_message(self._asked_from(self.ask)),
                "voice": self.hm.vesta_name(self.lang),
                "follow": follow,
            }
        )

    # -- the conversation (E10.18, chapter 32) ----------------------------------------------

    def _ai_on(self) -> bool:
        return self.hm.ai.status() == "on"

    @staticmethod
    def _asked_from(ask: dict[str, Any]) -> Asked:
        """A question of her window as her open question in the conversation."""
        return Asked(
            str(ask["kind"]),
            str(ask["key"]),
            tuple(ask["actions"]),
            str(ask["text"]),
            proposal=ask.get("proposal"),
            notification=ask.get("notification"),
            area=ask.get("area"),
            softer=str(ask.get("softer") or ""),
        )

    def _ask_message(self, asked: Asked) -> dict[str, Any]:
        """Her question with its buttons, as the window shows it (E10.28)."""
        return {
            "key": asked.key,
            "kind": asked.kind,
            "text": asked.text,
            "actions": list(asked.actions),
            "words": {"softer": self._labels(asked)["softer"]} if asked.softer else {},
            "softer": asked.softer,
            "area": asked.area,
            "proposal": asked.proposal,
            "notification": asked.notification or 0,
        }

    def _notice_word(self, text: str, offered: tuple[str, ...]) -> tuple[str, bool] | None:
        """Words for a notice's answers without an AI: 'negeer maar' is Niet meer tonen,
        'later' Later, 'ik kijk ernaar' Ik kijk ernaar – in every language. Without Niet meer
        tonen on offer (not an administrator, E10.42), 'negeer maar' is Ik kijk ernaar."""
        said = plain(text)
        for action in NOTICE_ANSWERS:
            words = self.hm.languages.text(self.lang, f"talk.words.{action}")
            for phrase in str(words).split(","):
                phrase = plain(phrase)
                if phrase and (said == phrase or said.startswith(phrase + " ")):
                    if action == "mute" and action not in offered:
                        return ("seen", False) if "seen" in offered else None
                    return action, False
        return None

    def _labels(self, asked: Asked) -> dict[str, str]:
        """The words on her buttons, as the window shows them."""
        t = self.hm.languages.text
        out: dict[str, str] = {}
        for action in asked.actions:
            if action == "why":
                key = "ui.vesta.why_ask"
            elif action.startswith("later_"):
                key = f"ui.notice.later.{action[6:]}"  # how long, as on the card (E10.40)
            elif action == "softer":
                key = f"notify.answer.{asked.softer}"  # Dimmen, Half dicht, Half open (E10.56)
            elif asked.kind == "proposal":
                key = f"notify.answer.{action}"
            elif asked.kind == "task":
                key = f"ui.notifications.{action}"
            elif asked.kind == "choices":
                key = f"ui.vesta.choice.{action}"
            elif asked.kind == "knowledge":
                key = f"ui.knowledge.{action}"  # Klopt, Klopt niet (B-360)
            elif asked.kind == "ai_choice":
                out[action] = action  # the AI's own words
                continue
            else:
                key = f"ui.{action}"  # yes and no
            out[action] = t(self.lang, key)
        return out

    def _choices(self, asked: Asked) -> list[dict[str, str]]:
        kind = "ai" if asked.kind == "ai_choice" else "tap"
        return [
            {"id": action, "text": label, "kind": kind}
            for action, label in self._labels(asked).items()
        ]

    def _keep(self, asked: Asked) -> dict[str, Any]:
        """Her buttons stay while her question is open (B-228): what goes along with a say.
        ``kept``: these words are an answer, not that question again (B-614)."""
        if asked.kind == "confirm":
            return {"confirm": asked.token, "kept": True}
        if asked.kind == "offer" and self.pending_open is not None:
            return {"offer": self.pending_open, "kept": True}
        if asked.kind in ("choices", "ai_choice"):
            return {"choices": self._choices(asked), "kept": True}
        return {"ask": self._ask_message(asked), "kept": True}

    def _answer_in(self, text: str, asked: Asked) -> tuple[str, bool] | None:
        """Which of her answers these words are, and whether it was a plain "no"; else None."""
        yes, no = self._yes_no()
        found = choice_of(text, asked, self._labels(asked), yes, no)
        if found is not None:
            return found
        if asked.kind == "proposal":
            # "later", "straks": in an hour (E10.56) – a later moment, so no "no".
            later = self._notice_word(text, ())
            soon = later is not None and later[0] == "snooze" and "hour" in asked.actions
            return ("hour", False) if soon else None
        if asked.notification:
            return self._notice_word(text, tuple(asked.actions))  # "negeer maar" (E10.41, B-280)
        return None

    def _yes_no(self) -> tuple[list[str], list[str]]:
        t = self.hm.languages.text
        return tuple(  # type: ignore[return-value]
            [w.strip() for w in t(self.lang, f"talk.words.{code}").split(",") if w.strip()]
            for code in ("yes", "no")
        )

    async def _heard(self, text: str, spoken: bool) -> None:
        """Everything said or typed to her: first her open question (E10.18). Without an AI
        only her choices answer it – the words on a button, or yes or no – and she never
        guesses; what she knows for sure she answers, and her question stays open."""
        now = self.hm.clock.now()
        asked = self.talking.current(now)
        if asked is None and self.ask is not None and self.ask.get("shown"):
            # It stays on the screen until it is answered, also after a long wait (E10.30).
            asked = self._asked_from(self.ask)
            self.talking.ask(asked, now)
        self.talking.said("you", text, now)
        heard = text if spoken else None
        if asked is not None:
            found = self._answer_in(text, asked)
            if found is not None:
                self.missed = 0
                await self._chosen(asked, found[0], found[1], heard, spoken)
                return
            viewer = self.viewer or await self.refresh()
            before = self.talking.topic
            sure = await self.hm.talk_sure(
                text,
                self.lang,
                viewer.level,
                self.user_id,
                self._channel(),
                here=self.tablet,
                conversation=self.talking,
            )
            if sure is not None:
                self.missed = 0
                await self._replied(text, sure, spoken, before)
                return
            if not self._ai_on():
                await self._not_a_choice(asked, heard, spoken)
                return
        self.missed = 0
        await self._talk(text, spoken)

    async def _not_a_choice(
        self, asked: Asked, heard: str | None, spoken: bool, lead: str = ""
    ) -> None:
        """Not one of her choices: she names them again and, when it was said aloud, listens
        once more (B-228). ``lead``: why not with the AI, first (B-231)."""
        words = [plain(label) for label in self._labels(asked).values()]
        joined = (
            f"{', '.join(words[:-1])} {self.hm.languages.text(self.lang, 'ask.or')} {words[-1]}"
            if len(words) > 1
            else "".join(words)
        )
        said = self.hm.vesta_fact(self.lang, "ask_choices", self.user_id, choices=joined)
        said = f"{lead} {said}".strip()
        self.talking.said("vesta", said, self.hm.clock.now())
        self.missed += 1
        extra = {"voice": self.hm.vesta_name(self.lang), "heard": heard} if spoken else {}
        await self.say(
            said, listen=spoken and self.mic and self.missed < 2, **extra, **self._keep(asked)
        )
        await self._voice(said)

    async def _chosen(
        self,
        asked: Asked,
        action: str,
        plain_no: bool,
        heard: str | None,
        spoken: bool,
        ai_text: str | None = None,
    ) -> None:
        """One of her choices, said, typed or tapped: the same way as its button."""
        name = self.hm.vesta_name(self.lang)
        if action == "why" and asked.proposal is not None:
            said = await self.hm.vesta_why_asked(self.user_id, self.lang, asked.proposal)
            self.talking.said("vesta", said, self.hm.clock.now())
            extra = {"voice": name, "heard": heard} if spoken else {}
            await self.say(said, **extra, **self._keep(asked))
            await self._voice(said)
            return
        self.talking.answered()
        self.heard_now = heard
        if asked.kind == "ai_choice":
            await self._talk(action, spoken)  # the AI's own choice, as your next words
        elif asked.kind == "choices":
            await self._choice(action)
        elif asked.kind == "offer":
            offer, self.pending_open = self.pending_open, None
            if action == "yes" and offer is not None:
                await self.send({"type": "open", **offer})
            else:
                reply = self.hm.vesta_says(self.lang, "answer_no", self.user_id)
                await self.say(reply, **({"voice": name, "heard": heard} if spoken else {}))
                if spoken:
                    await self._voice(reply)
        elif asked.kind == "confirm" and asked.token is not None:
            step = self.pending_steps.pop(asked.token, None)
            if step is not None:
                await self._answer_step(step, action == "yes", spoken)
            else:
                await self.on_confirm_rule({"token": asked.token, "yes": action == "yes"})
        elif asked.kind == "proposal" and asked.proposal is not None:
            await self._answer_proposal(
                asked.proposal,
                Answer(action),
                ai_text is None,
                said_no=plain_no,
                key=asked.key,
            )
        elif asked.notification:
            via = "vesta" if ai_text is None else "ai"
            await self.on_notification({"id": asked.notification, "action": action, "via": via})
        self.heard_now = None
        if ai_text:
            await self.say(ai_text, ai=True, **({"voice": name, "heard": heard} if spoken else {}))
            if spoken:
                await self._voice(ai_text)

    async def _choice(self, action: str) -> None:
        """A choice after a tap without an AI (B-229): she tells, or the app opens it."""
        if action in ("pause", "help"):
            await self.send({"type": "choice", "choice": action})
            return
        viewer = self.viewer or await self.refresh()
        if action == "todo":
            said = await self.hm.knowing.todo(
                self.lang, viewer.level, self.user_id, viewer.is_admin
            )
        else:
            line = await self.hm.vesta_line(
                self.user_id, viewer.level, viewer.is_admin, self.lang, Moment.TAP
            )
            said = line.text
        asked = Asked("choices", "choices", self._tap_choices(viewer), said)
        self.talking.ask(asked, self.hm.clock.now())  # the choices stay for the next one
        extra = {"heard": self.heard_now} if self.heard_now else {}
        await self.say(
            said,
            voice=self.hm.vesta_name(self.lang),
            choices=self._choices(asked),
            **extra,
        )
        await self._voice(said)

    def _tap_choices(self, viewer: views.Viewer) -> tuple[str, ...]:
        """What she offers after a tap without an AI (B-229): no "Moet ik nog iets doen?" on
        level 1 or a wall tablet, where nothing waits for one person."""
        mine = viewer.level >= 2 and self.tablet is None
        return ("status", *(["todo"] if mine else []), "pause", "help")

    async def on_choice(self, data: dict[str, Any]) -> None:
        """A tap on one of her choices after a tap without an AI."""
        action = data.get("choice")
        if action in ("status", "todo"):
            self.talking.answered("choices")
            await self._choice(str(action))

    async def on_ask_why(self, data: dict[str, Any]) -> None:
        """Waarom? under her question (E10.18, B-228)."""
        asked = self.talking.current(self.hm.clock.now())
        if asked is not None and asked.key == data.get("key") and asked.proposal is not None:
            await self._chosen(asked, "why", False, None, False)

    async def on_vesta_closed(self, data: dict[str, Any]) -> None:
        """Her window closed: the conversation is over (E10.18)."""
        await self.calling.hang_up()
        self.talking.end()

    def _intro_answer(self, step: str, heard: str) -> int | bool | None:
        """What a spoken answer in the introduction means: a level for the first step ("niveau
        twee", "betrokken", "3"), else yes or no. None: not understood."""
        said = normalise(heard).split()
        if not said:
            return None
        t = self.hm.languages.text
        if step == "level":
            numbers = [w.strip() for w in t(self.lang, "talk.words.numbers").lower().split(",")]
            names = [t(self.lang, f"levels.{key}").lower() for _, key in LEVELS]
            for word in said:
                if word.isdigit() and 1 <= int(word) <= 4:
                    return int(word)
                for level, group in enumerate(numbers[:4], start=1):
                    if word in group.split("|"):  # "een|één": both are 1
                        return level
            for level, name in enumerate(names, start=1):
                if name and name in normalise(heard):
                    return level
            return None
        yes = set(t(self.lang, "talk.words.yes").lower().replace(",", " ").split())
        no = set(t(self.lang, "talk.words.no").lower().replace(",", " ").split())
        if said[0] in yes:
            return True
        if said[0] in no:
            return False
        return None

    async def on_vesta_read(self, data: dict[str, Any]) -> None:
        """Her voice for a text of the tour or the introduction (E10.20, E11.5): only those
        texts, never anything sent along."""
        key = data.get("key")
        if not isinstance(key, str) or not key.startswith(("ui.tour.", "ui.intro.vesta.")):
            return
        text = self.hm.languages.text(self.lang, key, name=self.hm.vesta_name(self.lang))
        if text != key:
            await self._voice(text)

    async def on_offer_closed(self, data: dict[str, Any]) -> None:
        self.pending_open = None  # "Nee" or the window closed
        self.talking.answered("offer")

    async def on_ask_shown(self, data: dict[str, Any]) -> None:
        """Her window shows the question: her voice (17.5, E10.18). Not asked again within the
        hour once it is answered or closed; until then it stays (E10.30)."""
        if self.ask is None or data.get("key") != self.ask["key"]:
            return
        self.ask["shown"] = True
        self.hm.asked(self.user_id, self.ask["key"])
        self.talking.ask(self._asked_from(self.ask), self.hm.clock.now())
        # What stays that way – the alarm, vacation, an automation, a house rule – waits for a tap
        # on her: a television must not say yes to it (B-614).
        await self._voice(str(self.ask["text"]), asks=self.ask["kind"] in ANSWER_ALOUD)

    async def on_ask_closed(self, data: dict[str, Any]) -> None:
        """Her window was closed without an answer: it stays under Notifications, and she
        does not ask the next one right away."""
        if self.ask is not None and data.get("key") == self.ask["key"]:
            self.ask = None
            self.talking.answered(str(data.get("key")))
            self.asks_quiet_until = self.hm.clock.now() + ASK_QUIET

    async def _answered_ask(
        self, key: str, topic: str, text: str | None = None, done: list[int] | None = None
    ) -> None:
        """An answer in her window: she says so in her own words – or ``text``, when it went
        otherwise –, then the next question. ``done``: what happened after your yes, for
        Ongedaan maken under her words (E10.56)."""
        self.ask = None
        self.talking.answered(key)
        self.answered_at = self.hm.clock.now()
        text = text or self.hm.vesta_says(self.lang, topic, self.user_id)
        if text:
            heard: dict[str, Any] = {"heard": self.heard_now} if self.heard_now else {}
            if done:
                heard["undo"] = done
            await self.say(text, voice=self.hm.vesta_name(self.lang), **heard)
            await self._voice(text)

    async def _ask_over(self) -> None:
        """The question offered here is answered, before the next one comes: gone from this
        screen, also when it still waited for its moment there."""
        assert self.ask is not None
        await self.send({"type": "vesta_ask_gone", "key": self.ask["key"]})
        self.ask, self.answered_at = None, self.hm.clock.now()

    async def send(self, message: dict[str, Any]) -> None:
        if not self.ws.closed:
            await self.ws.send_json(message)

    async def say(self, text: str, **extra: Any) -> None:
        self._answered = True
        kept = extra.pop("kept", False)  # an answer, with her open question still under it
        if self.calling.active:
            extra["listen"] = False  # the microphone is open already
        elif "voice" in extra and self.mic and not kept and any(extra.get(k) for k in QUESTIONS):
            # She asks something out loud: then she listens for the answer, without another tap
            # on her (E10.30, B-614). Not a third time when she did not understand you twice.
            extra.setdefault("listen", self.missed < 2)
        await self.send({"type": "say", "text": text, **extra})

    async def toast(self, decision_id: int, decision: Decision) -> None:
        """A short message after a try on Voorstellen, with Why? and Undo (E4.5, E11.40). Not on
        level 1."""
        viewer = self.viewer or await self.refresh()
        if viewer.level < 2 or self.hm.explainer is None:
            return
        line = self.hm.explain(decision, 2, self.lang)[0]
        self._answered = True
        await self.send({"type": "toast", "id": decision_id, "text": line, "undo": True})

    # -- messages -------------------------------------------------------------------------

    async def receive(self, data: dict[str, Any]) -> None:
        """One message from the screen, and what became of it (audit P2-43): a mistake in
        HouseMind is said too, not only written in the log. A screen that gives its command a
        number ``n`` gets that number back, so it knows which one did not arrive."""
        ok = False
        try:
            ok = await self.handle(data)
            if ok and data.get("type") == "get":
                self._told_failed.discard(str(data.get("what")))
        except Exception:
            _LOGGER.exception("Message %s failed", data.get("type"))
            what = str(data.get("what"))
            # A list that keeps itself up to date asks again and again: said the first time.
            if data.get("type") != "get" or what not in self._told_failed:
                await self._refuse("ui.went_wrong")
            if data.get("type") == "get":
                self._told_failed.add(what)
        n = data.get("n")
        if isinstance(n, int) and not isinstance(n, bool):
            left = {"left": self._left} if data.get("type") == "save" else {}
            await self.send({"type": "done", "n": n, "ok": ok, **left})

    async def handle(self, data: dict[str, Any]) -> bool:
        """The command of one message; whether it was done or kept, as far as it says so."""
        kind = data.get("type")
        if not isinstance(kind, str) or not kind.isidentifier():
            return False
        self._answered = False
        handler = getattr(self, f"on_{kind}", None)
        if handler is None or kind == "audio":  # sound comes as bytes, never as a command
            return await self._refuse("ui.not_done")  # a screen of another version: said
        if kind in TALKING:
            async with self.turn:
                done = await handler(data)
        else:
            done = await handler(data)
        if kind in OWN_CHANGES:
            await self.push()  # other changes reach every screen through the brain's update
        # Everything that saves or does something in the background confirms it – unless it
        # already said so. Only for what really was kept or done (audit P2-42): a handler that
        # did not say so itself with True gets no "Bewaard." or "Gedaan.".
        confirm = "ui.saved" if kind in SAVES else "ui.done" if kind in DONE else None
        if kind == "set_pref" and data.get("key") in (
            "tour",
            "seen_version",
            "brain_tab",
            "tidy_tab",
        ):
            # The end of the tour, "what is new" read, a tab in Brein or the Check-up: nothing
            # to confirm.
            return done is not False
        if self._answered:
            return done is not False
        if done is False or (confirm and done is not True):
            return await self._refuse("ui.not_saved" if kind in SAVES else "ui.not_done")
        if confirm:
            text = self.hm.languages.text(self.lang, confirm)
            await self.send({"type": "saved", "text": text, "brief": True})
        return True

    async def _refuse(self, key: str, **params: Any) -> bool:
        """What was not kept or not done, or became something else, said as it is (audit
        P2-42): a message that stays, above every window. ``False``, for a handler to return."""
        await self._problem(self.hm.languages.text(self.lang, key, **params))
        return False

    async def _problem(self, text: str, **extra: Any) -> None:
        self._answered = True
        if self._told is not None:
            self._told.append((text, True))
            return
        await self.send({"type": "saved", "text": text, "brief": False, "problem": True, **extra})

    async def too_fast(self) -> None:
        """More messages in a second than a person taps: the rest is not read, and the screen
        knows its last ones were ``lost``."""
        await self._problem(self.hm.languages.text(self.lang, "ui.too_fast"), lost=True)

    async def _within(self, what: str, value: Any, low: int, high: int) -> float | None:
        """A number a person typed, held between its bounds; it says so when it became another
        one (audit P2-42: a peak limit of 55 became 10, and the screen said 'Bewaard.').
        ``what``: the text that names the setting. ``None`` for what is no number."""
        if not isinstance(value, int | float) or isinstance(value, bool) or value != value:
            await self._refuse("ui.not_kept", what=self.hm.languages.text(self.lang, what))
            return None
        held = float(min(high, max(low, value)))
        if held != value:
            number = self.hm.languages.number
            await self._refuse(
                "ui.kept_as",
                what=self.hm.languages.text(self.lang, what),
                value=number(self.lang, held),
                low=number(self.lang, low),
                high=number(self.lang, high),
            )
        return held

    async def on_hello(self, data: dict[str, Any]) -> None:
        for key, attr in (("haLanguage", "ha_language"), ("browserLanguage", "browser_language")):
            value = data.get(key)
            if isinstance(value, str) and 0 < len(value) <= 16:
                setattr(self, attr, value)
        tablet = data.get("tablet")
        self.tablet = tablet if isinstance(tablet, str) and tablet in self.hm.model.areas else None
        self.mic = data.get("mic") is True
        self.partial, self._sent = data.get("partial") is True, {}  # the next picture whole
        if self.ha_language and not self.tablet:
            await self._keep_ha_language(self.ha_language)

    async def _keep_ha_language(self, language: str) -> None:
        """The language Home Assistant shows this person, kept with them: their push messages
        go in it, also while the app is closed (20.21). A wall tablet speaks for the house."""
        row = await self.hm.db.fetchone(
            "SELECT preferences FROM people WHERE user_id = ?", (self.user_id,)
        )
        if row is None:
            return
        prefs = json.loads(row["preferences"] or "{}")
        if prefs.get("ha_language") == language:
            return
        prefs["ha_language"] = language
        await self.hm.db.execute(
            "UPDATE people SET preferences = ? WHERE user_id = ?",
            (json.dumps(prefs), self.user_id),
        )
        await self.hm._refresh_people()

    async def on_set_level(self, data: dict[str, Any]) -> bool:
        """Your own level; above the highest an administrator allows for residents only for
        an administrator (QA 3, gat 3)."""
        viewer = self.viewer or await self.refresh()
        top = 4 if viewer.is_admin else await views.resident_top_level(self.hm)
        level = data.get("level")
        if isinstance(level, bool) or level not in (1, 2, 3, 4):
            return False
        if int(level) > top:
            return await self._refuse("ui.level_too_high")
        await self.hm.db.execute(
            "UPDATE people SET level = ? WHERE user_id = ?", (int(level), self.user_id)
        )
        await self.hm._refresh_people()
        return True

    async def on_pause(self, data: dict[str, Any]) -> bool:
        """Pause the house or a part. Longer than an hour only for an administrator; a wall
        tablet never is one (QA 3, gat 3). Who paused goes into the Logboek."""
        minutes = data.get("minutes")
        if not (minutes is None or (isinstance(minutes, int) and -1 <= minutes <= 7 * 24 * 60)):
            return False
        viewer = self.viewer or await self.refresh()
        who = None if self.tablet is not None else self.user_id
        held: int | None = minutes
        domain = data.get("domain")
        if domain in views.pausable(self.hm):
            held = await self.hm.pause_part(str(domain), minutes, who, viewer.is_admin)
        elif domain is None:
            held = await self.hm.pause(minutes, who, viewer.is_admin)
        else:
            return False
        if held != minutes:
            await self._tell("pause.admin_longer")
        return True

    async def on_orb_tap(self, data: dict[str, Any]) -> None:
        """Vesta says in a sentence or two what matters now (E10.16), in her own words. Without
        an AI she ends with her choices, as buttons, never an open question (E10.18, B-229); a
        question of hers has its buttons here too (B-228, E10.30). This is the moment she listens:
        after a tap (E10.30). ``live``: this screen can talk over Google's line; that opens
        meanwhile, and what she says goes over it (E10.52)."""
        viewer = self.viewer or await self.refresh()
        await self.calling.hang_up()  # a tap: a new conversation
        live = data.get("live") is True and self.calling.allowed()
        line_open = asyncio.create_task(self.calling.pick_up()) if live else None
        await self._opens(viewer, line_open)

    async def _opens(self, viewer: views.Viewer, line_open: asyncio.Task[bool] | None) -> None:
        """Her first words after a tap, or when she picks up the phone."""
        choices = not self._ai_on()
        line = await self.hm.vesta_line(
            self.user_id,
            viewer.level,
            viewer.is_admin,
            self.lang,
            Moment.TAP,
            listen=self.can_talk,
            offer=self.can_talk,  # she can listen here: first "what can I do for you?"
            choices=choices,
        )
        now = self.hm.clock.now()
        asked: Asked | None = None
        actions = await self.hm.proposal_actions(line.question) if line.question else None
        extra: dict[str, Any] = {}
        notice = await self._notice_said(line.said)
        if line.question is not None and actions:
            asked = Asked(
                "proposal",
                f"p{line.question}",
                tuple(actions),
                line.text,
                proposal=line.question,
                **await self.hm.ask_about(line.question, None),
            )
            extra["ask"] = self._ask_message(asked)
        elif notice is not None:
            # A notice she mentions is her question, with its own answers (E10.41, B-280).
            notice_id, kind, answers = notice
            asked = Asked(
                kind,
                f"tap-n{notice_id}",
                answers,
                line.text,
                notification=notice_id,
                **await self.hm.ask_about(None, notice_id),
            )
            extra["ask"] = self._ask_message(asked)
        elif line.choices:
            asked = Asked("choices", "choices", self._tap_choices(viewer), line.text)
            extra["choices"] = self._choices(asked)
        if not self.still_there():
            return  # hung up meanwhile: nothing is asked of nobody
        self.talking.end()  # a tap: a new conversation (E10.16)
        self.tap_notice = asked.key if asked is not None and asked.notification else None
        if asked is not None:
            self.talking.ask(asked, now)
        else:
            self.talking.said("vesta", line.text, now)
        # Then she listens for a few seconds (E10.16), also for her choices (E10.18).
        listens = self.mic and (line.listens or bool(extra))
        await self.say(
            line.text,
            voice=self.hm.vesta_name(self.lang),
            listen=line_open is None and listens,
            **extra,
        )
        self.missed = 0
        if line_open is not None and not await line_open:
            await self._in_steps(listens)
        await self._voice(line.text)

    async def _in_steps(self, listens: bool = True, now: bool = False) -> None:
        """No line to Google now: she listens through Home Assistant, as without it (E10.53) –
        at once, or when she has said what she had to say."""
        over = {"type": "live", "state": "over", "reason": "steps"}
        await self.send({**over, "listen": listens, "now": now})

    # -- a flowing conversation (E10.52, chapter 170) ----------------------------------------

    async def on_live_start(self, data: dict[str, Any]) -> None:
        """A tap on her in her open window: you talk on, and her open question stays."""
        if self.calling.active:
            return
        if not self.calling.allowed() or not await self.calling.pick_up():
            await self._in_steps(now=True)
        elif (talk := self.calling.talk) is not None:
            asked = self.talking.current(self.hm.clock.now())
            talk.knows(which(asked) if asked is not None else "")  # it stands in her window

    async def on_live_end(self, data: dict[str, Any]) -> None:
        """Stop, silence, or typing instead of talking."""
        await self.calling.hang_up()

    async def on_live_quiet(self, data: dict[str, Any]) -> None:
        self.calling.quiet()  # nobody speaks: nothing goes to Google until someone does

    async def on_live_hush(self, data: dict[str, Any]) -> None:
        await self.calling.hush()

    def answer_in(self, words: str, asked: Asked) -> tuple[str, bool] | None:
        return self._answer_in(words, asked)

    async def ask_again(self, asked: Asked, words: str) -> None:
        """Her open question once more, with its buttons, and what it is about; not everything
        she said before that."""
        self.talking.said("you", words, self.hm.clock.now())
        name, text = self.hm.vesta_name(self.lang), asked.text[about_from(asked.text) :]
        await self.say(text, voice=name, heard=words, **self._keep(asked))
        await self._voice(text)

    async def answered(self, words: str) -> None:
        """What was said over the line: the same way as everything said or typed to her. A
        mistake in HouseMind is said, as for any other message (audit P2-43)."""
        try:
            await self._heard(words, True)
        except Exception:
            _LOGGER.exception("A question in a conversation failed")
            await self._refuse("ui.went_wrong")

    async def _ask_how_long(self, notification_id: int) -> None:
        """Later on a notice she mentioned: until when, as on the card (E10.40, B-280)."""
        text = self.hm.languages.text(self.lang, "ui.notice.later_title")
        asked = Asked(
            "task", f"tap-n{notification_id}", LATER_ANSWERS, text, notification=notification_id
        )
        self.talking.ask(asked, self.hm.clock.now())
        name = self.hm.vesta_name(self.lang)
        await self.say(text, voice=name, ask=self._ask_message(asked))
        await self._voice(text)

    async def _notice_said(self, said: Any) -> tuple[int, str, tuple[str, ...]] | None:
        """The notice she just mentioned on a tap, with its kind and answers: Ik kijk ernaar,
        Later and Niet meer tonen; an emergency only Ik kijk ernaar (E10.41). A question with its
        own answers, such as yes and no, has those buttons (E10.30)."""
        for _topic, _variant, key, _asks in said:
            if not str(key).startswith("n:"):
                continue
            notice = int(str(key).split(":")[1])
            row = await self.hm.db.fetchone(
                "SELECT * FROM notifications WHERE id = ? AND resolved_at IS NULL", (notice,)
            )
            if row is None:
                continue
            if row["kind"] == "emergency":
                return notice, "task", ("seen",)
            admin = await self._admin()
            item = views.notice_item(self.hm, self.lang, dict(row), admin, self.user_id)
            if item is not None and item["actions"] in (["snooze", "dismiss"], ["dismiss"]):
                # Niet meer tonen is for the whole house: an administrator's (E10.42). A notice
                # for information has no Later, as on its card (QA 3, schermen 27).
                answers: tuple[str, ...] = NOTICE_ANSWERS if admin else ("seen", "snooze")
                if item["actions"] == ["dismiss"]:
                    answers = tuple(a for a in answers if a != "snooze")
                return notice, "task", answers
            viewer = self.viewer or await self.refresh()
            asks = await self.hm.vesta_asks(
                self.user_id, viewer.level, admin, self.tablet is not None, every=True
            )
            for ask in asks:
                if ask["key"] == f"n{notice}":
                    return notice, str(ask["kind"]), tuple(ask["actions"])
        return None

    async def _voice(self, text: str, asks: bool = False) -> None:
        """Her voice follows her words, on this device only (B-82). Without a sound the screen
        hears that too: it waits for her to finish before it listens (B-613). ``asks``: she came
        with a question herself, so where she says it aloud she listens after it (B-614). In a
        conversation her words go over that line (E10.52)."""
        if self.calling.active or self.calling.answers:
            await self.calling.tell(text)  # hung up meanwhile: then it is only read
            return
        await self.voice_of_answer(text, asks)

    async def voice_of_answer(self, text: str, asks: bool = False) -> None:
        audio = await self.hm.vesta_audio(text, self.lang)
        await self.send({"type": "voice", "audio": audio, "listen": asks and self.mic})

    async def on_listen_start(self, data: dict[str, Any]) -> None:
        """``asked``: nobody tapped on her, she listens after a question she came with herself:
        then only an answer to that question counts (B-614)."""
        self.audio.clear()
        self.only_answer = data.get("asked") is True
        self.listening = self.mic

    async def on_listen_cancel(self, data: dict[str, Any]) -> None:
        """Stop in the Vesta window: what was said is thrown away, nothing is heard."""
        self.listening = False
        self.audio = bytearray()

    async def on_mic(self, data: dict[str, Any]) -> None:
        """The microphone did not work on this screen: Vesta no longer invites here (B-85)."""
        if data.get("ok") is False:
            self.mic = False
        elif data.get("ok") is True:
            self.mic = True  # switched on after her tips: try again

    def on_audio(self, chunk: bytes) -> None:
        """Sound from the microphone while Vesta listens: at most 8 seconds; in a conversation
        it goes on to the line."""
        if self.calling.active:
            self.calling.hear(chunk)
        elif self.listening and len(self.audio) + len(chunk) <= MAX_AUDIO:
            self.audio.extend(chunk)

    async def on_listen_end(self, data: dict[str, Any]) -> None:
        """What was said goes to HA's speech recognition, then on as a question (B-83)."""
        if not self.listening:
            return
        self.listening = False
        sound, self.audio = bytes(self.audio), bytearray()  # nothing is kept
        heard = await self.hm.hear(sound, self.lang) if len(sound) >= MIN_AUDIO else None
        if self.only_answer:
            self.only_answer = False
            asked = self.talking.current(self.hm.clock.now())
            if not heard or asked is None or self._answer_in(heard, asked) is None:
                # The television, or people talking: no reply, and nothing goes to an AI.
                await self.send({"type": "listen_over"})
                return
        step = data.get("intro")
        if step in INTRO_STEPS:
            # An answer said aloud in the introduction (E10.20): a level, or yes or no.
            value = self._intro_answer(str(step), heard or "")
            await self.send({"type": "intro_heard", "step": step, "value": value, "heard": heard})
            if value is None:
                text = self.hm.vesta_says(self.lang, "not_heard", self.user_id)
                await self._voice(text)
            return
        if not heard:
            if len(sound) >= MIN_AUDIO:
                self.missed += 1
                text = self.hm.vesta_says(self.lang, "not_heard", self.user_id)
                # She asks once more; after that the conversation ends (E10.17, E10.30).
                await self.say(
                    text, voice=self.hm.vesta_name(self.lang), listen=self.mic and self.missed < 2
                )
                await self._voice(text)
            return
        await self.on_talk({"text": heard, "heard": True})

    async def on_talk(self, data: dict[str, Any]) -> None:
        text = data.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > 500:
            return
        if data.get("heard") is not True:
            await self.calling.hang_up()  # typing instead of talking (E10.15)
        await self._heard(text, data.get("heard") is True)

    async def _talk(self, text: str, spoken: bool) -> None:
        """A question or command to her, with the conversation for an AI (E10.18). ``spoken``:
        asked by voice, so she answers by voice (E10.10)."""
        viewer = self.viewer or await self.refresh()
        line = await views.status_line(self.hm, self.lang)
        before = self.talking.topic
        reply = await self.hm.talk(
            text,
            self.lang,
            viewer.level,
            self.user_id,
            line,
            channel=self._channel(),
            conversation=self.talking,
            on_partial=self._partial,
            here=self.tablet,  # a wall tablet: "doe het licht uit" is its own room (E10.44)
        )
        await self._replied(text, reply, spoken, before)

    async def _replied(self, text: str, reply: dict[str, Any], spoken: bool, before: Any) -> None:
        """Her answer to what was said or typed, on the screen and aloud. When the answer asks
        something itself – a big command, a house rule, a step, which room – that is her open
        question from now on, with its own buttons; else the one that was open stays."""
        viewer = self.viewer or await self.refresh()
        now = self.hm.clock.now()
        asked = self.talking.current(now)
        if asked is not None and reply.get("away"):
            # The AI is not there now: she says so, and keeps to her choices (E10.18).
            await self._not_a_choice(asked, text if spoken else None, spoken, str(reply["away"]))
            return
        if asked is not None and reply.get("reply") in asked.actions:
            # With an AI: your own words to her question, understood – the same way as its
            # button, and what happens goes through the safety gate (B-233).
            await self._chosen(
                asked,
                str(reply["reply"]),
                False,
                text if spoken else None,
                spoken,
                ai_text=str(reply["text"]),
            )
            return
        step = reply.get("confirm_step")
        if isinstance(step, dict):
            # Setting a step is for an administrator, on the level where the screen offers it
            # (20.10): a whole part from Betrokken, a room or a skill in a room on Expert.
            no = (
                "talk.step.admin_only"
                if not viewer.is_admin
                else "talk.step.level"
                if viewer.level < (4 if step["detailed"] else 3)
                else None
            )
            if no is not None:
                said = self.hm.languages.text(self.lang, no)
                reply, step = {**reply, "text": said, "confirm_step": None}, None
        rule = reply.get("confirm_rule")
        if rule is not None and not await self._may_make_rules():
            # A wall tablet does not know who speaks: no house rule there (B-171, E4.31).
            said = self.hm.languages.text(self.lang, "talk.rule_where")
            reply, rule = {**reply, "text": said, "confirm_rule": None}, None
        self.talking.said("vesta", reply["text"], now)
        extra: dict[str, Any] = (
            {"voice": self.hm.vesta_name(self.lang), "heard": text} if spoken else {}
        )
        topic = self.talking.topic
        # Her window shows the room it is about now, or the house (E10.56).
        extra["area"] = topic.area_id if topic is not None and topic is not before else None
        if isinstance(reply.get("more"), dict):
            extra["more"] = reply["more"]  # Lees meer: the part of the manual or Help (E10.26)
        if reply.get("camera"):
            extra["camera"] = reply["camera"]  # to look at, in the phone app (B-754)
        if reply.get("via_ai"):
            extra["ai"] = True  # a small "via AI" under her words (E10.27)
        offer = reply.get("open")
        choices = [str(c) for c in reply.get("choices") or []]
        todo = reply.get("confirm_do")
        # Something that waits for an answer itself: that is her question now.
        waits = bool(isinstance(offer, dict) or choices or reply.get("proposals"))
        waits = waits or isinstance(todo, str) or step is not None or rule is not None
        if waits or asked is None or asked.kind != "offer":
            self.pending_open = offer if isinstance(offer, dict) else None
        if isinstance(offer, dict):
            extra["offer"] = offer  # the yes and no buttons in her window
            self.talking.ask(Asked("offer", "offer", ("yes", "no"), reply["text"]), now)
        if choices:
            # The AI asks back (B-232): its choices as buttons; a choice goes back to it.
            asked_ai = Asked("ai_choice", "ai", tuple(choices), reply["text"])
            self.talking.ask(asked_ai, now)
            extra["choices"] = self._choices(asked_ai)
            if asked is not None and asked.notification:
                # The notice's own answers stay too (E12.17); this is the AI's question.
                extra.update(self._keep(asked), kept=False)
        elif asked is not None and not waits:
            extra.update(self._keep(asked))  # her question stays open, with its buttons
        if step is not None:
            token = secrets.token_urlsafe(8)
            self.pending_steps = {token: step}
            await self._say_confirm(reply["text"], token, **extra)
            if spoken:
                await self._voice(reply["text"])
            return
        if isinstance(todo, str):
            # A big command waits for a yes (E10.44): her yes and no buttons.
            self.pending_do[todo] = True
            await self._say_confirm(reply["text"], todo, **extra)
            if spoken:
                await self._voice(reply["text"])
            return
        if rule is not None:
            token = secrets.token_urlsafe(8)
            self.pending_rules[token] = rule
            await self._say_confirm(reply["text"], token, **extra)
        else:
            await self.say(reply["text"], **extra)
        if spoken:
            await self._voice(reply["text"])
        await self._ask_ai_proposal(reply, spoken)

    async def _partial(self, text: str) -> None:
        """An AI's answer as it is written (E10.19): her window shows it growing, and her
        answer replaces it."""
        await self.send({"type": "partial", "text": text})

    async def _ask_ai_proposal(self, reply: dict[str, Any], spoken: bool) -> None:
        """Something to do, from the AI (B-233): only a proposal (B-17), which she asks right
        away with its buttons; it happens after your yes, through the safety gate."""
        for proposal_id in reply.get("proposals") or []:
            actions = await self.hm.proposal_actions(int(proposal_id))
            if not actions:
                continue
            await self.hm.talked_about(self.talking, int(proposal_id))  # E12.19
            ask = {"kind": "proposal", "proposal": int(proposal_id), "key": f"p{proposal_id}"}
            said = await self.hm.vesta_ask_text(self.user_id, self.lang, ask)
            asked = Asked(
                "proposal",
                f"p{proposal_id}",
                tuple(actions),
                said,
                proposal=int(proposal_id),
                **await self.hm.ask_about(int(proposal_id), None),
            )
            self.talking.ask(asked, self.hm.clock.now())
            await self.say(
                said,
                voice=self.hm.vesta_name(self.lang),
                ask=self._ask_message(asked),
            )
            await self._voice(said)
            return

    async def _say_confirm(self, text: str, token: str, **extra: Any) -> None:
        """A yes or no question in her window (a house rule, a step): her open question."""
        self.talking.ask(
            Asked("confirm", f"c:{token}", ("yes", "no"), text, token=token), self.hm.clock.now()
        )
        await self.say(text, confirm=token, **extra)

    def _channel(self) -> str:
        """Where she was spoken to, for the Logboek (E11.57)."""
        return "tablet" if self.tablet is not None else "app"

    async def _may_make_rules(self, rule: Any = None) -> bool:
        """A house rule – also 'Altijd zo' or 'Nooit zo' as a rule – from level 3 (E4.31,
        E4.13), and never on a shared wall tablet (QA 2, B-171). One for a whole room, a kind
        of device or the whole house only an administrator makes or removes (QA 3, gat 3)."""
        viewer = self.viewer or await self.refresh()
        if viewer.level < 3 or self.tablet is not None:
            return False
        if isinstance(rule, dict):  # a rule read back, with what it replaces
            rules = self.hm.rules_touched(rule)
        else:
            rules = [rule] if rule is not None else []
        return viewer.is_admin or all(one.scope_type == "entity" for one in rules)

    async def on_rule_text(self, data: dict[str, Any]) -> bool:
        if not await self._may_make_rules():
            return await self._refuse("talk.rule_where" if self.tablet else "talk.rule_level")
        text = data.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > 300:
            return False
        result = await self.hm.understand_rule_text(text, self.lang)
        if result["ok"]:
            await self._confirm_rule(result)
        else:
            await self.say(result["message"])
        return True

    async def on_rule_build(self, data: dict[str, Any]) -> bool:
        """The rule builder (choices instead of text, E4.30)."""
        if not await self._may_make_rules():
            return await self._refuse("talk.rule_where" if self.tablet else "talk.rule_level")
        rule = build_rule(self.hm, data)
        if rule is None:
            return False
        result = {
            "ok": True,
            "rule": rule,
            "read_back": read_back(rule, self.lang, self.hm.languages, self.hm.model),
            "conflicts": [c.id for c in self.hm.rules.conflicts(rule)],
        }
        await self._confirm_rule(result)
        return True

    async def _confirm_rule(self, result: dict[str, Any]) -> None:
        if not await self._may_make_rules(result):
            await self._tell("rules.admin_scope")  # a room or the whole house (QA 3, gat 3)
            return
        token = secrets.token_urlsafe(8)
        self.pending_rules[token] = result
        text = self.hm.languages.text(
            self.lang, "talk.rule_confirm", rule=result["read_back"].rstrip(".")
        )
        text += self.hm.rules.clash(
            result["conflicts"], self.lang, self.hm.languages, self.hm.model
        )
        await self._say_confirm(text, token)

    async def _answer_step(self, payload: dict[str, Any], yes: bool, spoken: bool = False) -> None:
        """Yes or no to setting a step or to the automation that steers it (E4.25); her reply,
        and the next question with its own yes and no."""
        if not await self._admin():
            return
        said, follow = await stepwish.answer(self.hm, payload, yes, self.user_id, self.lang)
        extra: dict[str, Any] = {"voice": self.hm.vesta_name(self.lang)} if spoken else {}
        if follow is not None:
            token = secrets.token_urlsafe(8)
            self.pending_steps = {token: follow}
            await self._say_confirm(said, token, **extra)
        else:
            await self.say(said, **extra)
        if spoken:
            await self._voice(said)

    async def on_confirm_rule(self, data: dict[str, Any]) -> bool:
        self.talking.answered(f"c:{data.get('token')}")
        token = str(data.get("token"))
        if self.pending_do.pop(token, None):
            # Her yes or no to a big command (E10.44).
            said = await self.hm.orb.confirmed(token, data.get("yes") is True, self.lang)
            if said:
                self.talking.said("vesta", said, self.hm.clock.now())
                await self.say(said, voice=self.hm.vesta_name(self.lang))
                await self._voice(said)
            return True
        step = self.pending_steps.pop(str(data.get("token")), None)
        if step is not None:  # her yes/no buttons also answer a step (E4.25)
            await self._answer_step(step, data.get("yes") is True)
            return True
        pending = self.pending_rules.pop(str(data.get("token")), None)
        if pending is None:  # asked before the connection broke, or answered already
            return data.get("yes") is not True
        if data.get("yes") is True and await self._may_make_rules(pending):
            done = await self.hm.keep_rule(pending, self.user_id)  # a change replaces (E12.20)
            await self.say(self.hm.languages.text(self.lang, done))
        elif data.get("yes") is True and await self._may_make_rules():
            await self._tell("rules.admin_scope")  # a room or the whole house: an administrator
        else:
            await self.say(self.hm.languages.text(self.lang, "talk.rule_cancelled"))
        return True

    async def on_rule_remove(self, data: dict[str, Any]) -> bool:
        rule_id = data.get("id")
        rule = next((r for r in self.hm.rules.rules if r.id == rule_id), None)
        if rule is None or rule.id is None:
            return False
        if not await self._may_make_rules(rule):
            return await self._refuse("rules.admin_scope")
        await self.hm.rules.remove(self.hm.db, rule.id)
        return True

    async def on_answer(self, data: dict[str, Any]) -> bool:
        proposal_id, code = data.get("proposal"), data.get("answer")
        if not isinstance(proposal_id, int) or code not in {a.value for a in Answer}:
            return False
        return await self._answer_proposal(
            proposal_id, Answer(str(code)), data.get("via") == "vesta"
        )

    async def _answer_proposal(
        self,
        proposal_id: int,
        answer: Answer,
        via_vesta: bool,
        said_no: bool = False,
        key: str | None = None,
    ) -> bool:
        """Doe het, Nu niet, Altijd zo, Nooit zo – or a plain "nee" (said_no, 20.9) – from the
        list, from her window, or said to her (E10.18, E10.28). Whether it was done: a yes
        the safety gate held back says why (audit P2-42)."""
        if answer is Answer.FROM_NOW and self.tablet is not None:
            answer = Answer.DO  # for good is not for a wall tablet: nobody knows who stands there
        proposal = await self.hm.proposals.get(proposal_id)
        if self.ask and self.ask.get("proposal") == proposal_id:
            key = str(self.ask["key"])
            await self._ask_over()
        mine = self.talking.asked
        if mine is not None and mine.proposal == proposal_id:
            key = key or mine.key
            self.talking.answered()
        result = await self.hm.answer(proposal_id, answer, self.user_id, said_no=said_no)
        if not result["ok"]:
            await self.say(self.hm.languages.text(self.lang, "ui.proposal.already_answered"))
            return False
        if result.get("executed"):
            # Done after your yes: the conversation is about it now (E12.19).
            await self.hm.talked_about(self.talking, proposal_id, result.get("decision"))
        held_back = result.get("executed") is False  # a yes, and still it did not happen
        if held_back or result.get("partly"):
            await self._held_back(result, key if via_vesta else None)
        elif key is not None and via_vesta and not result.get("suggest_rule"):
            yes = answer in (Answer.DO, Answer.ALWAYS, Answer.FROM_NOW, Answer.SOFTER)
            says = "ask_later" if result.get("later") else "answer_yes" if yes else "answer_no"
            await self._answered_ask(key, says, done=result.get("done"))
        # 'Altijd zo' / 'Nooit zo' becomes a house rule only from level 3 and not on a wall
        # tablet; below that it was a strong lesson, and that is all (E4.13, B-171).
        if result.get("suggest_rule") and proposal is not None and await self._may_make_rules():
            rule = self.hm.rule_from_answer(proposal, answer)
            if rule is not None and await self._may_make_rules(rule):
                skill = self.hm.languages.text(self.lang, f"skills.{rule.skill}")
                area = self.hm.model.areas.get(rule.scope_id)
                text = self.hm.languages.text(
                    self.lang,
                    f"rules.skill_{rule.effect}",
                    skill=skill,
                    area=area.name if area else "",
                )
                await self._confirm_rule(
                    {
                        "ok": True,
                        "rule": rule,
                        "read_back": text,
                        "conflicts": [c.id for c in self.hm.rules.conflicts(rule)],
                    }
                )
        return not held_back and not result.get("partly")

    async def _held_back(self, result: dict[str, Any], key: str | None) -> None:
        """A yes that did not happen, or not all of it (audit P2-42): what stopped it. In her
        window (``key``: her question there) she says it herself, instead of "Ik doe het"."""
        t = self.hm.languages.text
        text = t(self.lang, "ui.done_partly")
        if result.get("executed") is False:
            level = self.viewer.level if self.viewer else 1
            lines = await self.hm.why_stored(int(result["decision"]), level, self.lang, plain=True)
            text = t(self.lang, "ui.not_done")
            if len(lines) > 1:  # what it wanted, then why not
                text = t(self.lang, "ui.not_done_why", why=lines[1])
        if key is not None:
            await self._answered_ask(key, "answer_yes", text)
        else:
            await self._problem(text)

    async def on_undo(self, data: dict[str, Any]) -> bool:
        """Ongedaan maken: one thing it did, or – in her window – all of one answer (E10.56)."""
        given = data.get("ids") if isinstance(data.get("ids"), list) else [data.get("id")]
        ids = [n for n in given or [] if isinstance(n, int)][:50]
        if not ids:
            return False
        results = [await self.hm.undo(n, self.user_id) for n in ids]
        key = "talk.undone" if all(r["ok"] for r in results) else "talk.cannot_undo"
        await self.say(self.hm.languages.text(self.lang, key))
        return True

    async def on_why(self, data: dict[str, Any]) -> None:
        if isinstance(data.get("id"), int):
            viewer = self.viewer or await self.refresh()
            lines = await self.hm.why_stored(int(data["id"]), viewer.level, self.lang, plain=True)
            # Vesta explains it in her window (E10.28), in plain names (E10.7).
            text = " ".join(lines) if lines else self.hm.why_not("", self.lang, plain=True)
            await self.say(text, window=True)

    async def on_why_not(self, data: dict[str, Any]) -> None:
        entity_id = data.get("entity")
        if isinstance(entity_id, str) and entity_id in self.hm.model.entities:
            # Shown right under the device that was tapped: a bubble at the bottom of a long
            # list goes unseen.
            text = await self.hm.why_device(entity_id, self.lang)
            why = {"entity": entity_id, "text": text}
            await self.send({"type": "data", "what": "why", "data": why})

    async def on_notification(self, data: dict[str, Any]) -> bool:
        """An answer to a notice. Whether it was done (audit P2-42): what is not for this
        person, or no answer to this notice, never says "Gedaan."."""
        assert self.hm.router is not None
        notification_id, action = data.get("id"), data.get("action")
        if not isinstance(notification_id, int):
            return False
        row = await self.hm.db.fetchone(
            "SELECT topic, kind, concerns, resolved_at FROM notifications WHERE id = ?",
            (notification_id,),
        )
        if row is None:
            return False
        if row["resolved_at"] is not None:
            # Answered already, here or by someone else (E10.32): once is enough. Whatever still
            # shows it here goes, and nothing is done a second time.
            if self.ask and self.ask.get("notification") == notification_id:
                await self._ask_over()
            self.talking.answered()
            await self._tell("notify.already_answered")
            await self.hm._notify()
            return False
        # Only who it is for may answer, put off or close it (QA 2, L3): a message for the
        # administrators is theirs, one for a person is that person's (20.5).
        concerns = str(row["concerns"] or "home")
        if row["kind"] != "emergency" and (
            (concerns == "admins" and not await self._admin())
            or (concerns.startswith("user:") and concerns[5:] != self.user_id)
        ):
            return await self._refuse("ui.notice.not_yours")
        await self.hm.router.acknowledged(notification_id, self.user_id)
        topic = str(row["topic"])
        if str(action).startswith("later_"):
            data, action = {**data, "for": str(action)[6:]}, "snooze"  # how long, in her window
        told = False  # she says one thing back
        if data.get("via") == "vesta" and self.tap_notice == f"tap-n{notification_id}":
            # Her answer to a notice she mentioned on a tap (E10.41): Later first asks how long,
            # as on the card; then she says it in her own words.
            if action == "snooze" and not data.get("for"):
                await self._ask_how_long(notification_id)
                return True
            self.tap_notice = None
            told = True
            pending = self.ask if self.ask and self.ask["notification"] == notification_id else None
            if pending is not None:
                await self._ask_over()
            await self._answered_ask(
                f"tap-n{notification_id}", ANSWER_SAYS.get(str(action), "ask_later")
            )
        asked = self.ask if self.ask and self.ask.get("notification") == notification_id else None
        if asked is not None:
            await self._ask_over()
            if data.get("via") == "vesta" and not told:
                await self._answered_ask(
                    str(asked["key"]), ANSWER_SAYS.get(str(action), "ask_later")
                )
        if topic.startswith(testing_phone.TOPIC) and str(action).startswith(testing_phone.ANSWER):
            await testing_phone.answered(self.hm, topic)  # it was a test (E17.15)
            await self._tell("test.phone.tapped")
            return True
        if topic.startswith("automation:") and action in ("yes", "no", "later"):
            if not await self._admin():
                return await self._refuse("ui.admin_only")
            result = await self.hm.answer_automation(
                topic.split(":", 1)[1], action == "yes", self.user_id, later=action == "later"
            )
            if not result["ok"] and result.get("reason") != "already_answered":
                return await self._refuse("ui.automations.not_done")
            return bool(result["ok"])
        if topic.startswith("ready:") and action in ("yes", "no", "later"):
            # One yes (E4.9): whoever sees the question, but not a wall tablet: nobody knows who
            # stands there, and this is for good.
            if self.tablet is not None:
                return await self._refuse("ui.not_on_tablet")
            return bool((await self.hm.answer_ready(topic, str(action), self.user_id))["ok"])
        if topic.startswith("house:cooking:") and action in ("yes", "no"):
            # "Zal ik hem uitzetten?" (E9.5, B-327): anyone home may answer it.
            done = await self.hm.answer_cooking(topic, action == "yes", self.user_id)
            if action == "yes" and not done["ok"]:
                await self._tell("ui.cooking_not_off")
            return bool(done["ok"])
        if topic.startswith("room_kind:") and action in ("choose", "no"):
            # What kind of room is this? (E3.23): Kiezen opens the list, Nu niet closes it.
            if not await self._admin():
                return await self._refuse("ui.admin_only")
            if action == "choose":
                # Wat ik weet in Brein, at this room (E11.48).
                section = f"knowledge:area:{topic.split(':', 1)[1]}:role"
                await self.send({"type": "open", "sheet": "readiness", "section": section})
            else:
                await self.hm.answer_room_kind(topic)
            return True
        if topic.startswith("tidy:") and action == "view":
            # 'Bekijken' (B-245): Home Assistant netjes, also on Carefree and Informed.
            if not await self._admin():
                return await self._refuse("ui.admin_only")
            tab = self.hm.tidy_tab(topic)  # at the tab the message is about (E14.3, E14.15)
            section = "naming" if tab == "naming" else f"tidy:{tab}" if tab else "tidy"
            await self.send({"type": "open", "sheet": "settings", "section": section})
            return True
        if topic.startswith(("label_lamp:", "label_system:")) and action in ("yes", "no"):
            if not await self._admin():
                return await self._refuse("ui.admin_only")
            return await self.hm.answer_label(topic, action == "yes")  # E3.14
        if topic.startswith("rule_suggest:") and action in ("yes", "no"):
            if not await self._admin():  # a house rule is an administrator's (E12.16)
                return await self._refuse("ui.admin_only")
            made = await self.hm.answer_rule_suggestion(topic, action == "yes", self.user_id)
            return bool(made["ok"])
        if topic.startswith("unusual:") and action in ("yes", "no"):
            off = await self.hm.answer_unusual(topic, action == "yes", self.user_id)  # E12.15
            return bool(off["ok"])
        if topic.startswith("knowledge:") and action in ("yes", "no"):
            if not await self._admin():  # Klopt or Klopt niet, on Geïnformeerd (B-360)
                return await self._refuse("ui.admin_only")
            return await self.hm.answer_knowledge(topic.split(":", 1)[1], action == "yes")
        if topic == "calendar_consent" and action in ("yes", "no"):
            if not await self._admin():
                return await self._refuse("ui.admin_only")
            await self.hm.answer_calendar(action == "yes")  # one yes for the house (20.19)
            return True
        if topic == own_voice.TALK_TOPIC and action in ("yes", "no"):
            if not await self._admin():
                return await self._refuse("ui.admin_only")
            await own_voice.answer_talk(self.hm, self.user_id, action == "yes")  # E15.12
            return True
        if topic == own_voice.NAMES_TOPIC and action in ("yes", "no"):
            if not await self._admin():
                return await self._refuse("ui.admin_only")
            await own_voice.answer_names(self.hm, self.user_id, action == "yes")  # E15.12
            return True
        if topic == REPLACED_TOPIC and action in ("yes", "no"):
            if not await self._admin():
                return await self._refuse("ui.admin_only")
            await self.hm.kept.answer_replaced(action == "yes")  # E3.7
            return True
        if topic == own_voice.CLOUD_TOPIC and action in ("yes", "no"):
            if not await self._admin():
                return await self._refuse("ui.admin_only")
            await own_voice.answer_cloud(self.hm, action == "yes")  # E10.12
            return True
        if topic == "care_consent" and action in ("yes", "no"):
            return await self.hm.answer_care(self.user_id, action == "yes")  # their own (M-8)
        if topic == "vacation_suggestion" and action in ("yes", "no"):
            await self.hm.answer_vacation(action == "yes", self.user_id)  # E3.40
            return True
        if topic.startswith("alarm_self_offer:") and action in ("yes", "no"):
            if not await self._admin():  # only an administrator gives the standing yes (E9.11)
                return await self._refuse("ui.admin_only")
            return await answer_alarm(self.hm, topic, str(action), self.user_id)
        if topic.startswith("alarm_arm:") and action in ("yes", "no", "plan_yes", "plan_no"):
            code = "yes" if action in ("yes", "plan_yes") else "no"
            return await answer_alarm(self.hm, topic, code, self.user_id)  # E9.10
        if topic == "alarm_choice":
            if not await self._admin():
                return await self._refuse("ui.admin_only")
            return await answer_alarm(self.hm, topic, str(action), self.user_id)  # E9.10
        if topic.startswith("restore:") and action in ("yes", "no"):
            # Back on after a part was set back from Autonomous (E4.25).
            if not await self._admin():
                return await self._refuse("ui.admin_only")
            back = await self.hm.answer_restore(
                topic.split(":", 1)[1], action == "yes", self.user_id
            )
            if back.get("failed"):
                return await self._refuse("ui.restart.failed", names=self._names(back["failed"]))
            return bool(back["ok"])
        if action == "snooze" and row["kind"] == "emergency":
            # An emergency stays while it lasts, for everyone (QA 3, gat 4): no screen offers
            # Later for it, and the server does not take it either.
            await self._tell("ui.notice.emergency_stays")
            return False
        if action == "snooze":
            # "Later" (E10.40): 1, 4 or 8 hours or tomorrow 08:00 – for this person: this card,
            # and no new message of the same kind until then (not in the app, not on the
            # phone). Only a card for this person alone goes away for the house (QA 3, gat 4).
            now = self.hm.clock.now()
            until = later_until(data.get("for"), now, views._local(self.hm, now))
            await self.hm.router.later(self.user_id, kind_key(topic), until, now)
            if concerns == f"user:{self.user_id}":
                await self.hm.router.snooze(notification_id, until)
            await self.push()
            return True
        if action == "mute" and row["kind"] != "emergency":
            if not await self._admin():
                return await self._refuse("ui.admin_only")
            # "Niet meer tonen" (E10.40, E10.42): for the whole house, by an administrator, and
            # only what the card itself offers.
            full = await self.hm.db.fetchone(
                "SELECT * FROM notifications WHERE id = ?", (notification_id,)
            )
            item = views.notice_item(
                self.hm, self.lang, dict(full or {}), await self._admin(), self.user_id
            )
            offered = (item or {}).get("mute", [])
            # "Negeer maar" to her names no line: all of what she said – the notice itself, or
            # each camera line in it, never every camera (E10.42, B-281).
            key = data.get("key")
            chosen = [c for c in offered if (c["key"] == key if key else c["key"] != ALL_CAMERAS)]
            now = self.hm.clock.now()
            for choice in chosen:
                await self.hm.router.mute(str(choice["key"]), choice["label"], now)
            if chosen:
                if not data.get("via"):
                    await self._tell("ui.notice.muted_done")  # in her window she says it herself
                await self.push()
            return bool(chosen)
        if action == "unmute":
            return await self.on_unmute(data)
        if action in ("dismiss", "seen"):
            if row["kind"] != "emergency":
                # Klaar, or Ik kijk ernaar in her window: closed, and not again while its cause
                # stays (E10.32, B-282). An emergency stays; that someone saw it is kept above.
                await self.hm.close_notice(str(row["topic"]))
            return True
        return False

    async def on_unmute(self, data: dict[str, Any]) -> bool:
        """ "Weer tonen" (E10.40, E10.42): from Logboek or Huisinstellingen, by an
        administrator, for the whole house."""
        if self.hm.router is None or not isinstance(data.get("key"), str):
            return False
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        shown = await self.hm.router.unmute(str(data["key"]), self.hm.clock.now())
        if shown:
            await self._tell("ui.notice.unmuted_done")
            await self.push()
            await self.send(
                {
                    "type": "data",
                    "what": "muted",
                    "data": views.muted_list(self.hm, self.lang),
                }
            )
        return shown

    async def on_integration(self, data: dict[str, Any]) -> bool:
        """The integration in HA (B-06, B-27, E10.1, E10.23, E12.8): administrators only."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        do = data.get("do")
        kept = False  # only the choice where other questions go is a setting that is kept
        if do == "place":
            result = await self.hm.place_integration(replace_foreign=data.get("replace") is True)
            key = (
                "integration.placed"
                if result["ok"]
                else "integration.foreign"
                if result.get("reason") == "foreign"
                else "integration.not_available"
            )
            await self.say(self.hm.languages.text(self.lang, key))
        elif do == "link" and data.get("yes") is True:
            # "Koppelen": one yes for placing, a restart of HA if needed, and finishing it in HA
            # (20.23) – nobody has to click in Home Assistant.
            result = await self.hm.link_ha(replace_foreign=data.get("replace") is True)
            key = {
                "done": "integration.linked",
                "restarting": "integration.linking_restart",
                "foreign": "integration.foreign",
                "not_available": "integration.not_available",
                "restart_failed": "integration.restart_failed",
            }.get(str(result["step"]), "integration.link_failed")
            await self.say(self.hm.languages.text(self.lang, key))
        elif do == "restart" and data.get("yes") is True:
            ok = await self.hm.restart_ha()
            await self.say(
                self.hm.languages.text(
                    self.lang, "integration.restarting" if ok else "integration.restart_failed"
                )
            )
        elif do == "forward" and (
            data.get("value") in ("off", "ai")
            or (
                isinstance(data.get("value"), str)
                and str(data["value"]).startswith("agent:")
                and str(data["value"])[6:] in self.hm.forward_agents()  # QA 2, B-169
            )
        ):
            await self.hm.db.set_setting("assist_forward", data["value"])
            kept = True
        elif do == "pipeline":  # Vesta's own Assist pipeline, after a yes (E13.10)
            ok = await setting_up.make_pipeline(self.hm, adopt=data.get("adopt") is True)
            await self._tell("ui.setup.pipeline_made" if ok else "ui.setup.pipeline_failed")
        # No separate name for Assist: she has one name, set with Vesta (E11.50).
        if self._told is None:  # one Bewaren for a window asks for its lists itself
            await self.on_get({"what": "integration"})
        return kept

    async def on_scene(self, data: dict[str, Any]) -> bool:
        """Start a moment in a room (E5.10) – a person's request through the gate."""
        area, scene = data.get("area"), data.get("id")
        if not isinstance(area, str) or not isinstance(scene, str):
            return False
        result = await self.hm.activate_scene(area, scene, self.user_id)
        if result.get("failed"):
            return await self._refuse("ui.done_partly" if result["done"] else "ui.not_done")
        return bool(result["ok"])

    async def on_scene_save(self, data: dict[str, Any]) -> bool:
        viewer = self.viewer or await self.refresh()
        area, name = data.get("area"), data.get("name")
        if viewer.level < 3 or not isinstance(area, str) or not isinstance(name, str):
            return False
        if name.strip() and await self.hm.save_scene(area, name[:40]) is None:
            return await self._refuse("scenes.nothing_to_keep")
        return bool(name.strip())

    async def on_scene_remove(self, data: dict[str, Any]) -> bool:
        viewer = self.viewer or await self.refresh()
        scene = data.get("id")
        if viewer.level < 3 or not isinstance(scene, str):
            return False
        return await self.hm.remove_scene(scene)

    async def on_day_note(self, data: dict[str, Any]) -> bool:
        """Today or tomorrow is a day that differs – or a normal day again (E3.43)."""
        viewer = self.viewer or await self.refresh()
        kind, offset = data.get("kind"), data.get("offset", 0)
        if viewer.level < 2 or offset not in (0, 1):
            return False
        if kind is not None and kind not in KINDS:
            return False
        await self.hm.note_day(int(offset), kind, "said")
        return True

    async def on_set_pref(self, data: dict[str, Any]) -> bool:
        """One of a person's own choices. A number outside its bounds becomes the nearest one,
        and that is said (audit P2-42: 60 messages a day was lost, with 'Bewaard.')."""
        key, value = data.get("key"), data.get("value")
        viewer = await self.refresh()  # as it is now: another screen may have changed it
        prefs, consents = dict(viewer.preferences), dict(viewer.consents)
        expert = viewer.level >= 4
        if key in views.PREF_CHOICES and value in views.PREF_CHOICES[str(key)]:
            prefs[str(key)] = value
        elif key == "language" and (value == "auto" or value in self.hm.languages.languages):
            prefs["language"] = value
        elif key == "kinds" and isinstance(value, dict):
            prefs["kinds"] = {
                k: bool(value.get(k, True)) for k in ("important", "info", "learning")
            }
        elif key == "max_per_day" or (key in ("questions_per_day", "spoken_per_day") and expert):
            # The question budget and how often she speaks, level 4 (E10.31).
            most = 50 if key == "max_per_day" else 20
            held = await self._within(f"ui.prefs.{key}", value, 0, most)
            if held is None:
                return False
            prefs[str(key)] = round(held)
        elif key == "onboarded" and isinstance(value, bool):
            prefs["onboarded"] = value
            prefs.setdefault("seen_version", __version__)  # new with this version (E18.6)
        elif key == "seen_version" and value == __version__:
            prefs["seen_version"] = value  # what is new: read (E18.6)
        elif key == "tour" and isinstance(value, list):
            # The levels this person saw the tour for (E11.5), on every device the same.
            prefs["tour"] = sorted({int(v) for v in value if isinstance(v, int) and 1 <= v <= 4})
        elif key == "briefing" and isinstance(value, dict) and viewer.level >= 2:
            prefs["briefing"] = {k: bool(value.get(k, True)) for k in PARTS}
        elif key == "fluent" and isinstance(value, bool):
            prefs["fluent"] = value  # talking freely, over Google's line, or in steps (E10.52)
        elif key == "bedtime_check" and isinstance(value, bool) and viewer.level >= 2:
            prefs["bedtime_check"] = value
        elif (
            key == "report_day" and isinstance(value, int) and 0 <= value <= 6 and viewer.level >= 2
        ):
            prefs["report_day"] = int(value)
        elif key == "emergency_push" and isinstance(value, bool):
            consents["emergency_push"] = value
        elif key == "bundle_at" and _clock_text(value) and viewer.level >= 2:
            prefs["bundle_at"] = value  # when the day's bundle comes (B-30, E10.36)
        elif key in ("quiet_from", "quiet_until") and expert:
            if value == "":
                prefs.pop(str(key), None)  # learned again (E10.39)
            elif _clock_text(value):
                prefs[str(key)] = value
            else:
                return False
        else:
            return False
        await self.hm.db.execute(
            "UPDATE people SET preferences = ?, consents = ? WHERE user_id = ?",
            (json.dumps(prefs), json.dumps(consents), self.user_id),
        )
        await self.hm._refresh_people()
        if key == "onboarded" and value is True and viewer.is_admin:
            await start_over.introduced(self.hm)  # "Nog niet actief" ends here (E13.4)
        return True

    # -- administrators only (E2.5) --------------------------------------------------------

    async def _admin(self) -> bool:
        viewer = self.viewer or await self.refresh()
        return viewer.is_admin

    async def on_house_setting(self, data: dict[str, Any]) -> bool:
        """One choice of an administrator for the house. What was not kept, or not all of it,
        is said with the reason (audit P2-42)."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        key, value = data.get("key"), data.get("value")
        if key == "max_step" and isinstance(value, dict):
            caps = {}
            for domain, step in value.items():
                for ha_domain in DOMAINS.get(str(domain), ()):
                    if step != "autonomous":
                        caps[ha_domain] = step
            return await self.hm.set_house_setting("admin_max_step", caps)
        elif key == "parts" and isinstance(value, dict):
            # Off for a core part only on Expert (E4.3); an experimental part from Betrokken.
            viewer = self.viewer or await self.refresh()
            expert = viewer.level >= 4
            steps = (*part_list.STATES, "on")  # on: "Aanzetten" in Brein, back to what it was
            if not value or any(p not in part_list.ALL or x not in steps for p, x in value.items()):
                return False
            await self.hm.set_parts(dict(value), self.user_id, expert=expert)
            stays = [p for p, step in value.items() if step == "off" and p in part_list.CORE]
            if stays and not expert:
                t = self.hm.languages.text
                names = ", ".join(t(self.lang, f"ui.domain.{p}") for p in stays)
                return await self._refuse("ui.parts.stays_on", what=names)
            return True
        if key == "house_language" and isinstance(value, str):
            # The language of the house (E10.13): what changed, and her voice if it did.
            before = await self.hm.setting("vesta_voice")
            if not await self.hm.set_house_setting(key, value):
                return await self._refuse("ui.not_saved")
            t = self.hm.languages.text
            name = t(value, "format.language_name")
            await self._tell("ui.settings.vesta.house_language_done", chosen=name)
            if before and not await self.hm.setting("vesta_voice"):
                voice = self.hm.speech.voice
                said = (voice.voice or voice.engine) if voice is not None else "–"
                await self._tell("ui.settings.vesta.house_language_voice", voice=said)
            return True
        if not isinstance(key, str) or key not in HOUSE_KEYS:
            return False
        if key in TICKS and isinstance(value, dict):
            return await self._tick(key, value)
        if key == "vesta_name" and good_name(value) is None:
            return await self._refuse("ui.settings.vesta.name_wrong", most=NAME_LENGTH)
        if not await self.hm.set_house_setting(key, value):
            return False  # never 'Bewaard.' for what was not kept
        if isinstance(value, list):
            # What this house does not have – a device gone since the list was opened – or more
            # than fits is left out: said, not lost without a word.
            kept = {str(x) for x in await self.hm.setting(key) or []}
            if left := [x for x in value if str(x).strip() not in kept]:
                names = self._names([str(x) for x in left[:5]]) + (" …" if len(left) > 5 else "")
                return await self._refuse("ui.kept_not_all", names=names)
        return True

    async def _tick(self, key: str, changes: dict[str, Any]) -> bool:
        """The ticks that changed in a list, ``{"light.hall": true}``. The screen used to send
        the whole list: two quick ticks, or two people at once, and the first was gone (audit
        P2-43). Older screens still do; a list is kept as it is."""
        if not changes or not all(isinstance(on, bool) for on in changes.values()):
            return False
        async with self._ticks:
            # The rooms of pets have a start of their own until someone chooses (E13.9).
            chosen = self.hm.pet_areas if key == "pet_areas" else await self.hm.setting(key)
            now = set(chosen or ())
            for item, on in changes.items():
                now = now | {item} if on else now - {item}
            await self.hm.set_house_setting(key, sorted(now))
            kept = set(await self.hm.setting(key) or [])
        if left := [item for item, on in changes.items() if on is not (item in kept)]:
            return await self._refuse("ui.kept_not_all", names=self._names(left[:5]))
        return True

    async def on_save(self, data: dict[str, Any]) -> bool:
        """One Bewaren for a whole window (E5.18, audit P2-46): every change in it goes through
        its own command, with the checks of that command. One answer: 'Bewaard.', or what was
        not kept, by name. ``then``: the lists the window shows, new before the answer, so
        nothing on the screen jumps back for a moment."""
        self._left = []
        changes, then = data.get("changes"), data.get("then")
        if not isinstance(changes, list) or not 0 < len(changes) <= MAX_CHANGES:
            return False
        told: list[tuple[str, bool]] = []
        for at, change in enumerate(changes):
            if not await self._save_one(change if isinstance(change, dict) else {}, told):
                self._left.append(at)
        for what in then if isinstance(then, list) else []:
            await self.on_get({"what": what})
        self._answered = False
        if told:
            text = "\n".join(dict.fromkeys(text for text, _ in told))
            if any(wrong for _, wrong in told):
                await self._problem(text)
            else:
                self._answered = True
                await self.send({"type": "saved", "text": text, "brief": False})
        return not self._left

    async def _save_one(self, change: dict[str, Any], told: list[tuple[str, bool]]) -> bool:
        """One change of the window; a mistake in one does not take the others along."""
        kind = change.get("type")
        kept = False
        self._told, self._answered = told, False
        try:
            if kind in TOGETHER and (kind != "integration" or change.get("do") == "forward"):
                kept = bool(await getattr(self, f"on_{kind}")(change))
        except Exception:
            _LOGGER.exception("Keeping %s %s failed", kind, change.get("key"))
        finally:
            self._told = None
        if not kept and not self._answered:
            told.append((self._not_kept(change.get("what")), True))
        return kept

    def _not_kept(self, what: Any) -> str:
        """That it was not kept, by the name it has on the screen: ``what`` is that text."""
        t = self.hm.languages.text
        if not isinstance(what, str) or what not in self.hm.languages.complete(self.lang):
            return t(self.lang, "ui.not_saved")
        name = t(self.lang, what, name=self.hm.vesta_name(self.lang))
        return t(self.lang, "ui.not_kept", what=name)

    async def on_ai_config(self, data: dict[str, Any]) -> bool:
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        raw = data.get("config")
        if not isinstance(raw, dict):
            return False
        config = AIConfig.from_dict(
            {
                "enabled": bool(raw.get("enabled")),
                "provider": str(raw.get("provider", "anthropic"))[:32],
                "base_url": (str(raw.get("baseUrl") or "")[:200] or None),
                "model_routine": (str(raw.get("modelRoutine") or "")[:80] or None),
                "model_strong": (str(raw.get("modelStrong") or "")[:80] or None),
                "monthly_budget": 0.0,  # its own check below
                # Expert: a model per task (E12.5); only the known tasks, short names.
                "task_models": {
                    str(k): str(v)[:80]
                    for k, v in (raw.get("taskModels") or {}).items()
                    if str(k) in AI_TASKS and isinstance(v, str) and v.strip()
                }
                if isinstance(raw.get("taskModels"), dict)
                else self.hm.ai.config.task_models,
                "consent_at": self.hm.ai.config.consent_at,
                "consent_by": self.hm.ai.config.consent_by,
                "consent_for": self.hm.ai.config.consent_for,
                "images": self.hm.ai.config.images,
                "images_by": self.hm.ai.config.images_by,
            }
        )
        before = self.hm.ai.config
        if config.provider != before.provider and config.base_url == before.base_url:
            config.base_url = None  # the address of the service it was, not of this one
        # Camera images only for an AI task of Home Assistant in the house, and only with this
        # administrator's own yes; anything else turns it off (E12.11).
        wants = bool(raw.get("images"))
        local = config.provider == "home_assistant" and (
            self.hm.ai_task_place(config.base_url or "") == "local"
        )
        if not (wants and local):
            config.images, config.images_by = False, None
        elif not config.images:
            config.images, config.images_by = True, self.user_id
        if config.provider not in AI_PROVIDERS:
            return False
        if config.provider == "home_assistant" and config.base_url not in {
            t["id"] for t in self.hm.ai_tasks()
        }:
            return await self._refuse("ui.settings.ai_no_task")  # only one that is there
        budget = await self._within(
            "ui.settings.ai_budget",
            raw.get("monthlyBudget") or 0,
            0,
            round(1000 * self.hm.ai.euro),
        )
        if budget is None:
            return False
        config.monthly_budget = budget
        key = data.get("key")
        again = not key and config.moved(before) and self.hm.ai.keys.has(f"ai:{config.provider}")
        await self.hm.ai.configure(
            config, api_key=str(key)[:300] if isinstance(key, str) and key else None
        )
        if config.provider == "gemini" and isinstance(key, str) and key:
            await self.hm.gemini.new_key()  # one key for both (E10.50)
        if again:
            await self._tell("ui.settings.ai_key_again")
        return True

    async def on_voice_config(self, data: dict[str, Any]) -> bool:
        """Vesta's Gemini voice (E10.50): on or off, the key, which voice, the month's amount."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        raw, key, gemini = data.get("config"), data.get("key"), self.hm.gemini
        if not isinstance(raw, dict):
            return False
        key = key.strip()[:300] if isinstance(key, str) else ""
        if key and not key_like(key):
            return await self._refuse("ui.settings.gemini.error.key")
        budget = await self._within(
            "ui.settings.gemini.budget",
            raw.get("monthlyBudget") or 0,
            0,
            round(1000 * self.hm.ai.euro),
        )
        if budget is None:
            return False
        config = replace(
            gemini.config,
            enabled=bool(raw.get("enabled")),
            voice=(str(raw.get("voice") or "")[:80] or None),
            monthly_budget=budget,
            talk=raw.get("talk") is True if "talk" in raw else gemini.config.talk,
            names=raw.get("names") is True if "names" in raw else gemini.config.names,
        )
        await gemini.configure(config, key or None, forget=data.get("forget") is True)
        if "talk" in raw:
            await own_voice.talk_asked(self.hm)  # chosen here: no question about it any more
        if "names" in raw:
            await own_voice.names_asked(self.hm)
        await own_voice.look(self.hm)
        return True

    async def on_voice_consent(self, data: dict[str, Any]) -> bool:
        """The administrator's yes that what Vesta says may go to Google (E15.12)."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        yes = data.get("yes", True) is not False
        if yes:
            await own_voice.turned_on(self.hm, self.user_id)
        else:
            await self.hm.gemini.consent(self.user_id, False)
            await own_voice.refresh(self.hm)
        return True

    async def on_phone_push(self, data: dict[str, Any]) -> bool:
        """The key of the Apple account the phone app belongs to (E11.65): its file, its number
        and the team's number, or away with it. Administrators only."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        push = self.hm.push
        if data.get("forget") is True:
            push.forget_key()
            return True
        pem, key_id, team_id = (
            str(data.get(k) or "").strip()[:4000] for k in ("key", "keyId", "teamId")
        )
        if wrong := push.configure(pem, key_id.upper(), team_id.upper()):
            return await self._refuse(f"ui.settings.phone_app.error.{wrong}")
        return True

    async def on_phone_push_remove(self, data: dict[str, Any]) -> bool:
        """A phone that is lost or sold: its notices stop (E11.62). Administrators only."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        who, phone = str(data.get("person") or ""), str(data.get("phone") or "")
        if not await phone_app.remove(self.hm, who, phone):
            return False
        await self._tell("ui.settings.phone_app.phone_removed")
        return True

    async def on_phone_push_try(self, data: dict[str, Any]) -> bool:
        """One notice to the phones of whoever asks for it."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        said = await phone_app.try_out(self.hm, self.user_id, self.lang)
        await self._tell(f"ui.settings.phone_app.tried.{said}")
        return said == "sent"

    async def on_energy_setting(self, data: dict[str, Any]) -> bool:
        """The energy goal, how prices are read and the peak limit (E8.2, E8.14): administrators
        only."""
        energy = self.hm.energy
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        if energy is None:
            return False
        s = energy.settings
        goal = data.get("goal", s.goal)
        price_mode = data.get("priceMode", s.price_mode)
        if goal not in ("cost", "own_power", "co2", "mix") or price_mode not in (
            "auto",
            "market",
            "all_in",
        ):
            return False
        peak = data.get("peakLimitKw", s.peak_limit_kw)
        if peak in (None, "", 0):
            peak = None
        elif (peak := await self._within("ui.energy.peak_label", peak, 1, 50)) is None:
            return False
        settings = replace(
            s,
            goal=str(goal),
            price_mode=str(price_mode),
            peak_limit_kw=peak,
        )
        await energy.save_settings(settings)
        energy.replan(self.hm.world.states if self.hm.world else {}, self.hm.clock.now(), True)
        return True

    async def on_give_back(self, data: dict[str, Any]) -> bool:
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        if not isinstance(data.get("yes"), bool):
            return False
        result = await self.hm.give_back(bool(data["yes"]), self.user_id)
        if not result["ok"]:
            return await self._refuse("ui.restart.failed", names=self._names(result["failed"]))
        if not result.get("link", True):
            return await self._refuse("ui.settings.remove_link_stays")
        return True

    # -- setting up (E13.4, E13.5, E13.7, E13.9, E13.10) -------------------------------------------

    async def on_setup_start(self, data: dict[str, Any]) -> bool:
        """ "Inrichten": in the language HA shows this administrator (E13.9)."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        shown = self.ha_language or (self.hm.config.language if self.hm.config else None)
        await setting_up.begin(self.hm, self.user_id, shown)
        await self.push()
        return True

    async def on_setup_step(self, data: dict[str, Any]) -> bool:
        step = data.get("step")
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        return isinstance(step, str) and await setting_up.goto(self.hm, step)

    async def on_setup_done(self, data: dict[str, Any]) -> bool:
        """Done – not while the history is still read (E13.7)."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        if await setting_up.finish(self.hm) == "reading":
            await self._tell("ui.setup.wait")
        return True

    # -- starting again (E13.4, E13.17, E13.18, E13.20) --------------------------------------------

    async def _tell(self, key: str, **params: Any) -> None:
        self._answered = True
        text = self.hm.languages.text(self.lang, key, **params)
        if self._told is not None:
            self._told.append((text, False))
            return
        await self.send({"type": "saved", "text": text, "brief": key in BRIEF})

    def _names(self, entity_ids: list[str]) -> str:
        model = self.hm.model.entities
        return ", ".join(model[e].name if e in model else e for e in entity_ids)

    async def on_intro_again(self, data: dict[str, Any]) -> bool:
        """The introduction once more, with the answers of now (E13.17)."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        await start_over.intro_again(self.hm, self.user_id)
        await self.push()
        return True

    async def on_relearn(self, data: dict[str, Any]) -> bool:
        """Forget what was learned, after a yes (E13.18)."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        if data.get("yes") is not True:
            return False
        result = await start_over.relearn(self.hm, self.user_id)
        if result["ok"]:
            await self._tell("ui.restart.learn.done")
        else:
            await self._refuse("ui.restart.failed", names=self._names(result["failed"]))
        return True

    async def on_factory_reset(self, data: dict[str, Any]) -> bool:
        """Back to the factory settings, after the typed word (E13.20)."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        word = data.get("word")
        result = await start_over.factory_reset(
            self.hm, word if isinstance(word, str) else "", self.lang, self.user_id
        )
        if result["ok"]:
            await self._tell("ui.restart.factory.busy")
        elif result["reason"] == "word":
            word = start_over.the_word(self.hm, self.lang)
            await self._tell("ui.restart.factory.wrong", word=word)
        elif result["reason"] == "safe":
            await self._tell("ui.restart.factory.safe")
        else:
            await self._refuse("ui.restart.failed", names=self._names(result["failed"]))
        return True

    async def on_forget_me(self, data: dict[str, Any]) -> bool:
        """'Vergeet mij', after a yes (E15.6): only one's own data, never someone else's."""
        if data.get("yes") is not True or not await self.hm.forget_me(self.user_id):
            return False
        await self._tell("ui.my_data.forgotten")
        self.viewer = None  # next time: new, with the short introduction
        await self.push()
        return True

    async def on_house_mode(self, data: dict[str, Any]) -> bool:
        """Vacation, guests or home again, with one tap in Vesta's window (E3.40)."""
        mode = data.get("mode")
        if mode not in ("home", "vacation", "guests"):
            return False
        if not await self.hm.set_house_mode(str(mode)):
            return False
        lang = self.hm.languages.resolve(self.lang)
        await self.say(self.hm.languages.text(lang, f"talk.mode_{mode}"))
        return True

    async def on_admin_step(self, data: dict[str, Any]) -> bool:
        """An administrator sets a step themselves, after a yes (20.10): a part from level 3;
        a skill in a room, a room or a device only on Expert."""
        viewer = self.viewer or await self.refresh()
        key, step = data.get("key"), data.get("step")
        if not viewer.is_admin:
            return await self._refuse("ui.admin_only")
        if viewer.level < 3 or not isinstance(key, str):
            return False
        detailed = "@" in key or key.startswith("area:") or key in self.hm.model.entities
        if detailed and viewer.level < 4:
            return False
        if step is not None and not isinstance(step, str):
            return False
        ok = await self.hm.set_admin_step(key, step, self.user_id)
        await self._tell("ui.ready.own.done" if ok else "ui.ready.own.not_done")
        return True

    async def on_care_withdraw(self, data: dict[str, Any]) -> bool:
        """The person care is about takes back their yes, in Mijn gegevens (QA 2, M-8)."""
        if not await self.hm.answer_care(self.user_id, False):
            return False
        await self._tell("ui.my_data.care_withdrawn")
        return True

    async def on_forget_person(self, data: dict[str, Any]) -> bool:
        """An administrator lets HouseMind forget someone who left Home Assistant (QA 2, M-9),
        after a yes – only someone who is no longer a user there."""
        user_id = data.get("id")
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        if user_id not in {p["id"] for p in await views.departed(self.hm)}:
            return False
        if not await self.hm.forget_me(str(user_id)):
            return False
        await self._tell("ui.settings.departed_forgotten")
        return True

    async def on_forget_pair(self, data: dict[str, Any]) -> bool:
        """'Vergeet dit' for one skill in one room, after a yes (E4.16, 20.13)."""
        viewer = self.viewer or await self.refresh()
        skill, area = data.get("skill"), data.get("area")
        if not viewer.is_admin or viewer.level < 3:
            return False
        if not isinstance(skill, str) or not isinstance(area, str):
            return False
        if not await self.hm.forget_pair(skill, area):
            return False
        await self._tell("ui.ready.forget.done")
        return True

    async def on_appliance_on(self, data: dict[str, Any]) -> bool:
        """ "Zet aan" at an appliance (E11.64): what its integration left off in Home Assistant
        comes on there. Only an administrator."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        done = await appliances.turn_on_what_it_could(self.hm, str(data.get("id")))
        await self._tell("ui.appliances.asked" if done else "ui.appliances.failed")
        return done

    async def on_snapshot_restore(self, data: dict[str, Any]) -> bool:
        """Put back what was learned on an earlier day, on Expert, after a yes (20.13)."""
        viewer = self.viewer or await self.refresh()
        day = data.get("day")
        if not viewer.is_admin or viewer.level < 4 or data.get("yes") is not True:
            return False
        if not isinstance(day, str):
            return False
        ok = await self.hm.restore_snapshot(day)
        await self._tell("ui.settings.snapshots.done" if ok else "ui.settings.snapshots.failed")
        return True

    async def on_tidy(self, data: dict[str, Any]) -> bool:
        """Home Assistant netjes (E14.1, E14.4, E14.5, E14.6, E14.7, E14.9, E14.10, E14.11,
        E14.12, B-243 – B-245): 'Nu nakijken', switching off
        after a yes and back on, 'Bewust uit', and the choices – also 'Laat aan', 'Laat staan'
        and 'Ik maak back-ups buiten Home Assistant' (B-240, B-241). Only administrators; every
        switch goes through the safety gate."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        do = data.get("do")
        key, target = str(data.get("key") or ""), str(data.get("target") or "")
        uid = self.user_id
        if do == "check":
            if not await self.hm.tidy_check():
                await self._tell("ui.tidy.wait")
        elif do in ("off", "off_all"):
            result = await self.hm.tidy_off(key, uid)
            await self._tell("ui.tidy.done.off" if result["ok"] else "ui.tidy.done.not")
        elif do == "on":
            result = await self.hm.tidy_on(target, uid)
            await self._tell("ui.tidy.done.on" if result["ok"] else "ui.tidy.done.not")
        elif do == "all_on":
            failed = await self.hm.tidy_all_on(uid)
            await self._tell("ui.tidy.done.on" if not failed else "ui.tidy.done.not")
        elif do in ("leave", "not_duplicate", "keep_on", "keep", "own_backups", "keep_backups"):
            ok = await self.hm.tidy_choose(key, str(do), uid)
            await self._tell("ui.tidy.done.saved" if ok else "ui.tidy.done.not")
        elif do == "undo_choice":
            ok = await self.hm.tidy_undo_choice(key)
            await self._tell("ui.tidy.done.undone" if ok else "ui.tidy.done.not")
        elif do == "mark":
            ok = await self.hm.tidy_mark(
                target,
                str(data.get("how") or ""),
                uid,
                data.get("start"),
                data.get("end"),
                data.get("until"),
            )
            await self._tell("ui.tidy.done.saved" if ok else "ui.tidy.done.not")
        elif do == "unmark":
            ok = await self.hm.tidy_unmark(target)
            await self._tell("ui.tidy.done.undone" if ok else "ui.tidy.done.not")
        elif do == "review_ok":
            ok = await self.hm.tidy_review_ok(target)
            await self._tell("ui.tidy.done.saved" if ok else "ui.tidy.done.not")
        else:
            return False
        await self.send({"type": "data", "what": "tidy", "data": tidy_view(self.hm)})
        if do == "undo_choice" and key.startswith("naming_"):  # it may be proposed again (E14.3)
            await self.send({"type": "data", "what": "naming", "data": await naming_view(self.hm)})
        return True

    async def on_naming(self, data: dict[str, Any]) -> bool:
        """Namen en indeling (E14.3): 'Doe maar' for what is ticked, 'Laat zo', 'Zet terug' and
        how the house names its things. Only administrators, only from this page."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        if data.get("do") == "apply":
            # One message holds only so much: a long list comes in parts, and starts at the last.
            self._naming_items += [x for x in data.get("items") or [] if isinstance(x, dict)]
            if data.get("more"):
                return True
            data, self._naming_items = {**data, "items": self._naming_items}, []
        if data.get("do") in ("apply", "back_all"):
            # Beside this page: a long list takes longer than a connection stays open without a
            # sign of life, and then nobody would hear how it went (audit P3-27).
            self.hm._beside(self._naming_answer(data), "naming")
            return True
        return await self._naming_answer(data)

    async def _naming_answer(self, data: dict[str, Any]) -> bool:
        do, uid = data.get("do"), self.user_id
        if do == "apply":
            result = await self.hm.naming_do(data["items"], uid)
            key = "ui.naming.told.partly" if result["failed"] else "ui.naming.told.done"
            if not result["done"]:
                key = "ui.naming.told.nothing"
            await self._tell(key, count=result["done"], failed=result["failed"])
        elif do == "leave":
            ok = await self.hm.tidy_choose(str(data.get("key") or ""), "leave", uid)
            await self._tell("ui.tidy.done.saved" if ok else "ui.tidy.done.not")
        elif do in ("back", "back_all"):
            change = data.get("id")
            if do == "back" and not isinstance(change, int):
                return False
            result = await self.hm.naming_back(uid, change if do == "back" else None)
            key = "ui.naming.told.kept" if result["kept"] else "ui.naming.told.back"
            if result["failed"]:
                key = "ui.naming.told.not_back"
            await self._tell(key, count=result["back"], kept=result["kept"])
        elif do == "style":
            if not await self.hm.naming_style(str(data.get("style") or "")):
                return False
        else:
            return False
        await self.send({"type": "data", "what": "naming", "data": await naming_view(self.hm)})
        if do == "leave":
            await self.send({"type": "data", "what": "tidy", "data": tidy_view(self.hm)})
        return True

    async def on_automation(self, data: dict[str, Any]) -> bool:
        """Switch an existing automation off (after a yes) or back on (E3.50). Never delete.
        From the row in Klaar voor autonomie? (E4.25, ``row``): off with its other rows along,
        on after a step back, or the no to either ("leave" it on, "keep" it off)."""
        entity_id, turn = data.get("entity"), data.get("turn")
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        if not isinstance(entity_id, str):
            return False
        if data.get("row") is True and turn in ("off", "on", "leave", "keep"):
            await self._automation_row(entity_id, str(turn))
            return True  # it said itself what happened
        if turn not in ("off", "on"):
            return False
        if turn == "off":
            result = await self.hm.turn_off_automation(entity_id, self.user_id)
        else:
            result = await self.hm.restore_automation(entity_id, self.user_id)
        key = "ui.automations.done_off" if turn == "off" else "ui.automations.done_on"
        if not result["ok"]:
            return await self._refuse("ui.automations.not_done")
        await self.say(self.hm.languages.text(self.lang, key))
        return True

    async def _automation_row(self, entity_id: str, turn: str) -> None:
        """The answer in the row (E4.25); what happened, in her words."""
        reading = self.hm.automations.readings.get(entity_id)
        name = reading.automation.name if reading is not None else entity_id
        if turn == "off":
            result = await self.hm.turn_off_automation(entity_id, self.user_id, along=True)
            key = "done_off"
        elif turn == "on":
            result = await self.hm.restore_automation(entity_id, self.user_id, reason="step_down")
            key = "done_on"
        elif turn == "leave":
            result = await self.hm.leave_automation(entity_id, self.user_id)
            key = "left_on"
        else:
            result = await self.hm.keep_automation_off(entity_id, self.user_id)
            key = "kept_off"
        await self._tell(f"ui.ready.steer.{key if result['ok'] else 'not_done'}", name=name)

    async def on_knowledge(self, data: dict[str, Any]) -> bool:
        """Wat ik weet (E3.21, E11.48): Klopt, Klopt niet or another role for a room, Terug naar
        te bevestigen (E3.22), and "Nu bekijken" – administrators on Betrokken and Expert."""
        viewer = self.viewer or await self.refresh()
        if not viewer.is_admin or viewer.level < 3:
            return False
        do, key, role = data.get("do"), data.get("id"), data.get("role")
        if do == "look" and self.hm.ai.status() != "on":
            await self._tell("ui.knowledge.ai_off")  # AI is turned on at its own place only
        elif do == "look":
            looks = self.hm.read_house_soon(now=True)  # queued; the house goes on (E12.2)
            await self._tell("ui.knowledge.looking" if looks else "ui.knowledge.not_now")
        elif do == "device_yes" and isinstance(data.get("ids"), list) and data["ids"]:
            # Klopt for everything of one device in one go (E3.21, design 51.7).
            keys = [k for k in data["ids"] if isinstance(k, str)][:200]
            done = [await self.hm.answer_knowledge(k, True) for k in keys]
            if not all(done):
                await self._tell("ui.knowledge.not_done")
        elif do in ("yes", "no", "role") and isinstance(key, str):
            if do == "role" and not isinstance(role, str):
                return False
            chosen = str(role) if do == "role" else None
            if not await self.hm.answer_knowledge(key, do == "yes", chosen):
                await self._tell("ui.knowledge.not_done")
        elif do == "back" and isinstance(key, str):
            # Terug naar te bevestigen (E3.22): an answer taken back.
            if not await self.hm.reopen_knowledge(key):
                await self._tell("ui.knowledge.not_done")
        else:
            return False
        await self.send(
            {
                "type": "data",
                "what": "house_knowledge",
                "data": views.house_knowledge(self.hm, self.lang),
            }
        )
        return True

    async def on_history_again(self, data: dict[str, Any]) -> bool:
        """Read the history again (E4.14): administrators; what it taught before is replaced."""
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        if not self.hm.learning_allowed:
            return False
        self.hm.start_history()
        await self.push()
        return True

    async def on_ai_consent(self, data: dict[str, Any]) -> bool:
        if not await self._admin():
            return await self._refuse("ui.admin_only")
        await self.hm.ai.give_consent(self.user_id, yes=data.get("yes", True) is not False)
        return True

    async def on_play(self, data: dict[str, Any]) -> bool:
        """'Speel het huis' (E17.3): only in a demo house, never on a wall tablet. In a real
        house there is no Play, so nothing here can touch it (B-187)."""
        if self.play is None or self.tablet is not None:
            return False
        try:
            await self.play.control(data)
        except Busy:
            await self._tell("play.busy")
            return True
        except Locked:
            await self._tell("play.locked")  # the house plays: Stop first (B-188)
            return True
        viewer = self.viewer or await self.refresh()
        view = await self.play.view(viewer, self.user_id, self.lang)
        await self.send({"type": "data", "what": "play", "data": view})
        await self._device_changes()  # also a measurement, which waits for the next round
        return True

    async def _tester(self) -> bool:
        """Test het huis is for an administrator on Expert, never on a wall tablet (B-388)."""
        viewer = self.viewer or await self.refresh()
        return viewer.is_admin and viewer.level >= 4 and self.tablet is None

    async def on_test(self, data: dict[str, Any]) -> bool:
        """A tap in Test het huis (E17.4, E17.5): another room, a situation of Speel het
        na, Doe het echt, or a test kept, put back or stopped."""
        if not await self._tester():
            return False
        do = data.get("do")
        area = data.get("area")
        if do == "area" and isinstance(area, str) and area in self.hm.model.areas:
            self.test_area, self.test_chosen = area, []
        elif do == "pretend" and self.test_area is not None and isinstance(data.get("key"), str):
            self.test_chosen = self.hm.test_choose(
                self.test_area, self.test_chosen, str(data["key"]), data.get("on") is True
            )
        elif do == "clear":
            self.test_chosen = []
        elif do == "play" and self.test_area is not None:
            # Doe het echt (E17.5): all of it for real, back after a minute.
            said = await self.hm.test_play(
                self.lang, self.test_area, self.test_chosen, self.user_id
            )
            if said is not None:
                self._answered = True
                await self.send({"type": "saved", "text": said, "brief": False})
        elif do == "phone" and self.test_area is not None:
            # Stuur naar mijn telefoon (E17.15): only to whoever tests.
            why = await self.hm.test_phone(
                self.lang, self.test_area, self.test_chosen, self.user_id
            )
            if why is not None:
                await self._problem(why)
        elif do in ("keep", "back") and isinstance(data.get("id"), int):
            if do == "keep":
                await self.hm.test_play_keep(int(data["id"]))  # Laat zo
            else:
                await self.hm.test_play_back(int(data["id"]))  # Zet terug
        elif do == "quarter" and self.test_area is not None and isinstance(data.get("part"), str):
            minutes = data.get("minutes")
            await self.hm.test_quarter(  # a testkwartier (E17.8)
                self.test_area,
                str(data["part"]),
                minutes if isinstance(minutes, int) else 15,
                self.user_id,
            )
        elif do == "stop" and isinstance(data.get("id"), int):
            await self.hm.test_quarter_end(int(data["id"]))
        elif do == "stop_all":
            await self.hm.test_stop_all()  # Stop test en zet alles terug (E17.9)
        await self._send_test()
        return True

    async def on_levels(self, data: dict[str, Any]) -> bool:
        """Standen voor lampen (E5.11, E5.12, E5.13, E5.17,
        B-413): an administrator on Expert saves, puts
        back or tries the standen of a lamp, with Altijd aan or Altijd uit (E5.31). While the
        window of a lamp is open, HouseMind keeps off it (E5.17). Never on a wall tablet, as
        Test het huis."""
        if not await self._tester():
            return data.get("do") in ("hold", "release", "back")  # nothing a person asked for
        do = data.get("do")
        lamp = data.get("id")
        stand = data.get("stand")
        hm = self.hm
        if do == "hold" and isinstance(lamp, str) and lamp in hm.model.entities:
            hm.levels_hold(lamp)
            self.holding.add(lamp)
            return True
        if do == "release" and isinstance(lamp, str):
            self.holding.discard(lamp)
            await hm.levels_release(lamp)
            return True
        if do == "save" and isinstance(lamp, str):
            # One Bewaren for the whole window (E5.18): standen on or off (16-12-2026) – off
            # keeps what was set for later –, the standen and the wait before off. Only
            # "Bewaard.", briefly at the top, as everywhere (E11.25); what could not be kept is
            # said, never 'Bewaard.' for it.
            on = data.get("on")
            if on is False:
                stands = await hm.levels_use(lamp, False)
                wait = None
            else:
                if data.get("reset") is True and lamp in hm.model.entities:
                    await hm.levels_reset(lamp)  # a screen from before the switch
                    stands = True
                else:
                    stands = await hm.levels_save(lamp, data.get("levels"))
                wait = await hm.off_wait_save(lamp, data.get("wait")) if "wait" in data else None
                if on is True and (stands or wait):
                    await hm.levels_use(lamp, True)
            self._answered = True
            if stands and wait is not False:
                text = hm.languages.text(self.lang, "ui.saved")
                await self.send({"type": "saved", "text": text, "brief": True})
            else:
                if stands:
                    key = "ui.stands.saved_not_wait"
                else:
                    key = "ui.stands.not_saved_wait_kept" if wait else "ui.stands.not_saved"
                await self.send({"type": "saved", "text": hm.languages.text(self.lang, key)})
        elif do == "reset" and isinstance(lamp, str):
            await hm.levels_reset(lamp)
        elif do == "wait" and isinstance(lamp, str):
            # Uit na … zonder beweging (E5.4): minutes 0 – 30, or None to learn it again.
            ok = await hm.off_wait_save(lamp, data.get("minutes"))
            key = "ui.stands.wait.saved" if ok else "ui.stands.wait.not_saved"
            self._answered = True
            await self.send({"type": "saved", "text": hm.languages.text(self.lang, key)})
        elif do == "try" and isinstance(stand, int) and not isinstance(stand, bool):
            if not isinstance(lamp, str) or lamp not in hm.model.entities:
                return False
            lamps = [lamp]
            said = await hm.levels_try(self.lang, lamps, stand, self.user_id, data.get("levels"))
            if said is not None:
                self._answered = True
                await self.send({"type": "saved", "text": said, "brief": False})
            return True  # the lamp itself shows it; the list follows by itself (E11.49)
        elif do == "back":
            ids = data.get("ids")
            if isinstance(ids, list):
                await hm.levels_back([str(x) for x in ids])
            return True
        else:
            return False
        await self.on_get({"what": "devices"})
        return True

    async def on_temperatures(self, data: dict[str, Any]) -> bool:
        """Temperaturen per ruimte (E7.2): an administrator on Expert saves a room's Thuis,
        Slapen and Weg and "Pas na" with one Bewaren, or gives the room back to what HouseMind
        learns. Never on a wall tablet, as Standen."""
        if not await self._tester():
            return False
        hm = self.hm
        area = data.get("area")
        if not isinstance(area, str) or area not in hm.model.areas:
            return False
        if data.get("do") == "save":
            ok = await hm.room_temps_save(area, data.get("temps"))
            key = "ui.temps.saved" if ok else "ui.temps.not_saved"
        elif data.get("do") == "learn":
            ok = await hm.room_temps_save(area, None)
            key = "ui.temps.learn_done" if ok else "ui.temps.not_saved"
        else:
            return False
        self._answered = True
        await self.send({"type": "saved", "text": hm.languages.text(self.lang, key)})
        await self.on_get({"what": "devices"})
        return True

    async def _send_test(self) -> None:
        view = self.hm.test_view(self.lang, self.test_area, self.test_chosen, self.user_id)
        self.test_area = view["area"]
        await self.send({"type": "data", "what": "test", "data": view})

    async def _others(self, period: str | None, day: str | None) -> None:
        now = self.hm.clock.now()
        _, since, until, _ = period_of(self.hm, now, period, day)
        found = await by_others(self.hm, self.lang, since, until or now)
        await self.send({"type": "data", "what": "logbook_others", "data": found})

    async def on_get(self, data: dict[str, Any]) -> None:
        what = data.get("what")
        viewer = self.viewer or await self.refresh()
        result: Any = None
        if what == "devices" and viewer.level >= 3:
            result = views.devices(self.hm, self.lang)
            self._device_states = {row["id"]: row["state"] for row in result}  # E11.49
        elif what == "settings" and viewer.is_admin:
            result = await views.house_settings(self.hm, self.lang, self.user_id)
        elif what == "energy_settings" and viewer.is_admin:
            result = views.energy_settings(self.hm)
        elif what == "integration" and viewer.is_admin:
            result = await self.hm.integration_status()
        elif what == "tidy" and viewer.is_admin:
            result = tidy_view(self.hm)  # Home Assistant netjes (E14.1, B-245)
        elif what == "naming" and viewer.is_admin:
            result = await naming_view(self.hm)  # Namen en indeling (E14.3)
        elif what == "ai_preview" and viewer.is_admin:
            result = await views.ai_preview(self.hm, self.lang, self.user_id)
        elif what == "muted" and viewer.is_admin:
            # What the house switched off with "Niet meer tonen" (E10.42), in Huisinstellingen.
            result = views.muted_list(self.hm, self.lang)
        elif what == "house_knowledge" and viewer.is_admin and viewer.level >= 3:
            # Wat HouseMind van je huis weet (E3.21), in Huisinstellingen.
            result = views.house_knowledge(self.hm, self.lang)
        elif what == "test" and await self._tester():
            await self._send_test()  # Test het huis (E17.4)
            return
        elif what == "later" and viewer.level >= 3:
            result = later(self.hm, self.lang)  # Straks, in Brein › Ritme
        elif what == "my_data":
            result = await self.hm.my_data(self.user_id, self.lang)  # only one's own (E15.6)
        elif what == "play" and self.play is not None and self.tablet is None:
            result = await self.play.view(viewer, self.user_id, self.lang)  # demo only (E17.3)
        elif what == "readiness":
            # "Klaar voor autonomie?" as a sheet, also on levels without Brein (E4.27).
            result = await readiness(self.hm, self.lang, viewer.level, viewer.is_admin)
        elif what == "logbook" and viewer.level >= 2:
            # One timeline (E11.34): done, notifications, conversations, briefing, report.
            result = await logbook(
                self.hm, viewer, self.user_id, self.lang, data.get("period"), data.get("day")
            )  # the period chosen in Logboek (E11.36)
        elif what == "logbook_others" and viewer.level >= 2 and self.tablet is None:
            # What someone else did (E11.38), only when asked for – beside this page: Home
            # Assistant may take a while over a week of a big house.
            self.hm._beside(self._others(data.get("period"), data.get("day")), "logbook-others")
            return
        if result is not None:
            await self.send({"type": "data", "what": what, "data": result})


# What Huisinstellingen may change through house_setting, besides the keys above that need more
# (E2.5: administrators only). A key the screen sends that is not here was lost on the way, while
# the screen said 'Bewaard.' – Beveiliging and leren uit de geschiedenis were (version 0.3.23).
# What a screen may change in Huisinstellingen: from the one table (code QA 3, punt 1).
HOUSE_KEYS = house_settings.SCREEN_KEYS
# Lists with a tick per line: the screen sends only the ticks that changed (audit P2-43).
TICKS = frozenset({"excluded", "pet_areas", "camera_sounds"})
# What one Bewaren may keep together: only commands that set something, none that does something.
TOGETHER = frozenset(
    {
        "set_level",
        "set_pref",
        "house_setting",
        "energy_setting",
        "ai_config",
        "voice_config",
        "phone_push",
        "integration",
    }
)
MAX_CHANGES = 80  # a window has far fewer

OWN_CHANGES = frozenset(
    {
        "energy_setting",
        "hello",
        "save",
        "set_level",
        "set_pref",
        "notification",
        "confirm_rule",
        "rule_remove",
        "ai_config",
        "ai_consent",
        "voice_config",
        "voice_consent",
        "phone_push",
    }
)
INTRO_STEPS = ("level", "emergency", "learning", "pets")  # spoken answers in the introduction
LEVELS = ((1, "carefree"), (2, "informed"), (3, "involved"), (4, "expert"))
ASK_FOLLOW = timedelta(minutes=2)  # a question this soon after an answer: "Ik heb nog een vraag"
ASK_QUIET = timedelta(minutes=15)  # her window closed on a question: no next one for a while
# A notice she mentions on a tap (E10.41): its answers, how long Later is, and what she says then.
NOTICE_ANSWERS = ("seen", "snooze", "mute")
LATER_ANSWERS = ("later_1h", "later_4h", "later_8h", "later_morning")
# What she says back to an answer in her window; Ik kijk ernaar, Niet meer tonen (E10.41).
ANSWER_SAYS = {
    "yes": "answer_yes",
    "no": "answer_no",
    "dismiss": "ask_done",
    "seen": "ask_seen",
    "mute": "ask_muted",
}

# Short confirmations: plain text in the header, gone after 2 seconds (E11.25). Everything else
# told – an error, an explanation – stays a notice with Oké.
BRIEF = frozenset(
    {
        "ui.ready.own.done",
        "ui.ready.forget.done",
        "ui.settings.snapshots.done",
        "ui.setup.pipeline_made",
    }
)

# Messages that save a setting, and ones that do something: both get a short confirmation.
SAVES = frozenset(
    {
        "save",
        "set_level",
        "set_pref",
        "house_setting",
        "ai_config",
        "ai_consent",
        "voice_config",
        "voice_consent",
        "phone_push",
        "energy_setting",
        "integration",
        "scene_save",
        "knowledge",
    }
)
DONE = frozenset(
    {
        "pause",
        "scene",
        "scene_remove",
        "rule_remove",
        "day_note",
        "give_back",
        "automation",
        "notification",
        "answer",
    }
)
AI_PROVIDERS = (
    "anthropic",
    "gemini",
    "openai",
    "openrouter",
    "ollama",
    "openai_compatible",
    "home_assistant",  # the AI task already set up in Home Assistant (E12.4)
)


def _clock_text(value: Any) -> bool:
    """A time of day as "HH:MM"."""
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        return False
    hours, minutes = value[:2], value[3:]
    return hours.isdigit() and minutes.isdigit() and int(hours) < 24 and int(minutes) < 60


def build_rule(hm: HouseMind, data: dict[str, Any]) -> HouseRule | None:
    scope_type = data.get("scopeType")
    scope_id = str(data.get("scope") or "*")
    category = data.get("category")
    if scope_type == "area" and scope_id not in hm.model.areas:
        return None
    if scope_type == "entity" and scope_id not in hm.model.entities:
        return None
    if scope_type not in ("area", "entity", "house"):
        return None
    if category == "heat":
        value = data.get("value")
        if not isinstance(value, int | float):
            return None
        value = round(typed(float(value), hm.languages.unit), 2)  # typed as people read it
        if not RULE_HEAT[0] <= value <= RULE_HEAT[1]:
            return None
        return HouseRule(scope_type, scope_id, "limit", "heat", value)
    if category not in ("on", "off", "open", "close"):
        return None

    def parse(value: Any) -> time | None:
        if not isinstance(value, str) or not value:
            return None
        try:
            return time.fromisoformat(value)
        except ValueError:
            return None

    return HouseRule(
        scope_type,
        scope_id,
        "never",
        category,
        None,
        parse(data.get("timeFrom")),
        parse(data.get("timeTo")),
    )


async def websocket(request: web.Request) -> web.WebSocketResponse:
    if len(request.app[SESSIONS_KEY]) >= MAX_SESSIONS:
        raise web.HTTPServiceUnavailable(text="too many screens")  # QA 3, gat 10
    ws = web.WebSocketResponse(heartbeat=30, max_msg_size=64 * 1024)
    await ws.prepare(request)
    session = Session(request.app, ws, *user_of(request))
    request.app[SESSIONS_KEY].add(session)
    window, count = 0.0, 0
    try:
        async for msg in ws:
            if msg.type is WSMsgType.BINARY:
                session.on_audio(msg.data)  # the microphone while Vesta listens
                continue
            if msg.type is not WSMsgType.TEXT:
                continue
            # At most so many messages a second from one screen (QA 3, gat 10): a person taps
            # a few; more is a script, and the rest of that second is left unread.
            now = asyncio.get_running_loop().time()
            if now - window >= 1:
                window, count = now, 0
            count += 1
            if count > MAX_PER_SECOND:
                if count == MAX_PER_SECOND + 1:  # said once, not a tap lost without a word
                    await session.too_fast()
                continue
            try:
                data = json.loads(msg.data)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                try:
                    if isinstance(data.get("n"), int):
                        # Read, before it is done: a screen that never hears this knows that
                        # its line is dead (E11.25).
                        await session.send({"type": "got", "n": data["n"]})
                    await session.receive(data)
                except ConnectionError:
                    break  # the screen went away before its answer
    finally:
        request.app[SESSIONS_KEY].discard(session)
        await session.calling.hang_up()  # a screen that went away talks no more
        if session._pushing is not None:
            session._pushing.cancel()
        for lamp in list(session.holding):  # a screen that went away lets go (E5.17)
            try:
                await session.hm.levels_release(lamp)
            except Exception:
                _LOGGER.exception("Letting go of %s failed", lamp)
    return ws


async def manual_page(request: web.Request) -> web.Response:
    """The formatted manual as its own page, for the iframe in Help (E18.8, B-192):
    ?thema=licht|donker follows the app's theme, ?tekst=groot its large text."""
    hm = request.app[APP_KEY]
    lang = request.match_info["lang"]
    source = hm.library.manuals.get(lang)
    if source is None:
        raise web.HTTPNotFound()
    theme = {"licht": "light", "light": "light", "donker": "dark", "dark": "dark"}.get(
        request.query.get("thema", "").lower()
    )
    document = manual.page(
        source,
        hm.vesta_name(lang),
        theme,
        request.query.get("tekst") == "groot",
        request.app[FONTS_KEY],
        hm.languages.text(lang, "ui.manual.title"),
    )
    etag = f'"{hashlib.sha256(document.encode()).hexdigest()[:20]}"'
    headers = {"Cache-Control": "no-cache", "ETag": etag}
    if request.headers.get("If-None-Match") == etag:
        return web.Response(status=304, headers=headers)
    headers["Content-Security-Policy"] = manual.csp(source, CSP)
    response = web.Response(text=document, content_type="text/html", headers=headers)
    response.enable_compression()  # about 460 kB, 90 kB on the way
    return response


async def health(request: web.Request) -> web.Response:
    """For Home Assistant's watchdog (M-34): a round of thinking that stopped is no health, so
    Home Assistant starts the App again. It says nothing of the house: anyone near it may ask."""
    hm = request.app[APP_KEY]
    last = hm.status.last_tick
    if last is not None and hm.clock.now() - last > HEALTH_STALE:
        return web.json_response({"status": "stuck"}, status=503)
    if hm.safe_mode is not None:
        # Not well, but no reason to start it again and again: it does that by itself (E13.13).
        return web.json_response({"status": "safe"})
    return web.json_response({"status": "ok"})


async def diagnostics_package(request: web.Request) -> web.Response:
    """The diagnostics package (E18.15) – for administrators, as a file to share."""
    hm = request.app[APP_KEY]
    user_id, name = user_of(request)
    trusted = not request.app[INGRESS_ONLY_KEY] or request.app[DEMO_KEY]
    viewer = await views.load_viewer(hm, user_id, name, trusted)
    if not viewer.is_admin:
        raise web.HTTPForbidden(text="administrators only")
    return web.json_response(
        await hm.diagnostics(),
        headers={"Content-Disposition": 'attachment; filename="housemind-diagnostics.json"'},
        dumps=lambda data: json.dumps(data, indent=2, ensure_ascii=False),
    )


async def my_data_file(request: web.Request) -> web.Response:
    """'Bewaar als bestand' (E15.6): only the data of who asks, as a readable file."""
    hm = request.app[APP_KEY]
    user_id, _ = user_of(request)
    data = await hm.export_me(user_id)
    day = hm.clock.now().date().isoformat()
    return web.json_response(
        data,
        headers={"Content-Disposition": f'attachment; filename="housemind-my-data-{day}.json"'},
        dumps=lambda value: json.dumps(value, indent=2, ensure_ascii=False),
    )


async def export_copy(request: web.Request) -> web.Response:
    """The settings file (E13.20, E13.21): for administrators, readable, no keys or secrets –
    also 'Eerst een kopie bewaren' before the factory settings."""
    hm = request.app[APP_KEY]
    user_id, name = user_of(request)
    trusted = not request.app[INGRESS_ONLY_KEY] or request.app[DEMO_KEY]
    viewer = await views.load_viewer(hm, user_id, name, trusted)
    if not viewer.is_admin:
        raise web.HTTPForbidden(text="administrators only")
    return web.json_response(
        await settings_file.make(hm),
        headers={"Content-Disposition": f'attachment; filename="{settings_file.name(hm)}"'},
        dumps=lambda data: json.dumps(data, indent=2, ensure_ascii=False),
    )


async def try_voice(request: web.Request) -> web.Response:
    """One of Vesta's Gemini voices to listen to while it is chosen (E10.50), for
    administrators and only after the yes: a fixed sentence, nothing of the house."""
    hm = request.app[APP_KEY]
    user_id, name = user_of(request)
    trusted = not request.app[INGRESS_ONLY_KEY] or request.app[DEMO_KEY]
    viewer = await views.load_viewer(hm, user_id, name, trusted)
    if not viewer.is_admin:
        raise web.HTTPForbidden(text="administrators only")
    try:
        body = await request.json()
    except ValueError as err:
        raise web.HTTPBadRequest(text="not JSON") from err
    wanted = body.get("voice") if isinstance(body, dict) else None
    if wanted not in {v.id for voices in hm.gemini.speakers.values() for v in voices}:
        raise web.HTTPBadRequest(text="no such voice")
    try:
        text = hm.languages.text(hm._language(), "ui.settings.gemini.sample")
        sound = await hm.gemini.sample(text, str(wanted))
    except VoiceUnavailable as why:
        known = why.reason in ("key", "free", "limit", "budget")
        return web.json_response({"error": why.reason if known else "other"}, status=409)
    return web.Response(body=sound, content_type="audio/wav")


async def read_settings(request: web.Request) -> web.Response:
    """Reading a settings file back in (E13.21): administrators on Expert. First what will
    change; only with ``apply`` true (after the yes in the app) is anything replaced."""
    hm = request.app[APP_KEY]
    user_id, name = user_of(request)
    trusted = not request.app[INGRESS_ONLY_KEY] or request.app[DEMO_KEY]
    viewer = await views.load_viewer(hm, user_id, name, trusted)
    if not viewer.is_admin or viewer.level < 4:
        raise web.HTTPForbidden(text="administrators on Expert only")
    try:
        body = await request.json()
    except ValueError as err:
        raise web.HTTPBadRequest(text="not JSON") from err
    if not isinstance(body, dict):
        raise web.HTTPBadRequest()
    data = body.get("file")
    if body.get("apply") is True:
        return web.json_response(await settings_file.apply(hm, data))
    return web.json_response(await settings_file.preview(hm, data))


def create_app(
    hm: HouseMind,
    frontend: Path,
    ingress_only: bool,
    demo: bool = False,
    play: Play | None = None,
) -> web.Application:
    app = web.Application(middlewares=[security])
    app[APP_KEY] = hm
    app[INGRESS_ONLY_KEY] = ingress_only
    app[DEMO_KEY] = demo
    app[SESSIONS_KEY] = set()
    app[TICKS_KEY] = asyncio.Lock()
    if play is not None and demo:  # only a demo house can be played (E17.3, B-187)
        app[PLAY_KEY] = play
    app[FONTS_KEY] = manual.fonts(frontend / "assets")

    async def close_screens(_: web.Application) -> None:
        """At a stop the screens are told to go: they come back by themselves – also to a fresh
        HouseMind after the factory settings (E13.20), without waiting a minute."""
        for session in [*app[SESSIONS_KEY]]:
            if not session.ws.closed:
                await session.ws.close(code=WSCloseCode.GOING_AWAY, message=b"restart")

    app.on_shutdown.append(close_screens)

    async def broadcast() -> None:
        # Never wait for a screen: each gets the newest picture in its own time.
        for session in [*app[SESSIONS_KEY]]:
            if session.ws.closed:
                app[SESSIONS_KEY].discard(session)
            else:
                session.push_soon()

    def forwarding() -> bool:
        """A demo house jumps ahead (E17.3): no message per action, no spoken words."""
        return PLAY_KEY in app and app[PLAY_KEY].forwarding

    async def toast(decision_id: int, decision: Decision) -> None:
        if decision.request.layer is not Layer.TRIAL:
            # Only after a try while the rule is still on Voorstellen (E4.5): what is on
            # Autonoom, a house rule or a yes HouseMind just does, without a message on the
            # screen. The Logboek has it, with Why? and Undo.
            return
        if forwarding() or decision.request.facts.get("tried"):
            return  # a Proef of a stand: the lamp and its window show it (E5.17)
        for session in [*app[SESSIONS_KEY]]:
            try:
                await session.toast(decision_id, decision)
            except (ConnectionError, RuntimeError):
                app[SESSIONS_KEY].discard(session)

    def warning(text: str) -> bool:
        """Smoke, a leak or a burglar: heard at once, never after an answer in a conversation
        and never over the internet (E10.53)."""
        urgent = hm.status.emergency is not None or bool(hm.security.going)
        return urgent or hm.gemini.is_urgent(text)

    async def vesta(area_id: str, text: str, audio: str | None, name: str) -> None:
        """Vesta speaks in a room by herself: a wall tablet there is its speaker (E10.10)."""
        if forwarding():
            return
        for session in [*app[SESSIONS_KEY]]:
            if session.tablet != area_id:
                continue
            try:
                await session.send({"type": "say", "text": text, "voice": name})
                if session.calling.active and not warning(text):
                    await session.calling.tell(text)  # in the conversation, after her answer
                elif audio:
                    await session.send({"type": "voice", "audio": audio})
            except (ConnectionError, RuntimeError):
                app[SESSIONS_KEY].discard(session)

    async def vesta_person(user_id: str, text: str, audio: str | None, name: str) -> None:
        """Vesta says something by herself to one person: on their open app (not a wall
        tablet); the app plays her voice only while it is open and visible (E10.10)."""
        if forwarding():
            return
        for session in [*app[SESSIONS_KEY]]:
            if session.user_id != user_id or session.tablet or not session.by_herself:
                continue
            try:
                await session.send({"type": "say", "text": text, "voice": name})
                if session.calling.active and not warning(text):
                    await session.calling.tell(text)
                elif audio:
                    await session.send({"type": "voice", "audio": audio, "byItself": True})
            except (ConnectionError, RuntimeError):
                app[SESSIONS_KEY].discard(session)

    async def update() -> None:
        # During a long jump in a demo house the screens follow its progress, not every change:
        # rebuilding every screen for each change makes a jump slow.
        if not forwarding():
            await broadcast()

    hm.on_update(update)
    if PLAY_KEY in app:
        app[PLAY_KEY].on_change = broadcast  # a jump's progress reaches every screen
    hm.on_action(toast)
    hm.on_vesta(vesta)
    hm.on_vesta_person(vesta_person)
    hm.tablet_areas = lambda: {s.tablet for s in app[SESSIONS_KEY] if s.tablet}
    app.router.add_get("/api/ws", websocket)
    app.router.add_get("/api/health", health)
    app.router.add_get("/api/diagnostics", diagnostics_package)
    app.router.add_get("/api/export", export_copy)
    app.router.add_post("/api/settings-file", read_settings)
    app.router.add_post("/api/voice", try_voice)
    app.router.add_get("/api/my-data", my_data_file)
    app.router.add_get(r"/manual/{lang:[a-z]{2}(?:-[A-Za-z]+)?}", manual_page)
    bridge.routes(app, APP_KEY)  # only for the integration in Home Assistant
    from housemind.server import phone  # a phone is a kind of screen, so it needs this module

    phone.routes(app)
    if (frontend / "index.html").exists():

        async def index(request: web.Request) -> web.FileResponse:
            # Always the newest page after an update, never a cached one with the old app; the
            # assets themselves have their version in their name.
            return web.FileResponse(frontend / "index.html", headers={"Cache-Control": "no-cache"})

        app.router.add_get("/", index)
        app.router.add_static("/assets", frontend / "assets")
    return app
