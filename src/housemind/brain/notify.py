"""Notifications (E10.34, E10.36, E10.37, E10.38, E10.39, E10.40, B-30, B-31, H8.1, H20).

Four kinds:
- emergency  always, to every phone with the HA app, also at night; only an explicit "no"
             to messages in danger stops it (E10.38)
- important  directly, to whom it concerns (B-31), within each person's daily budget;
             safety never waits for a budget, a counter or quiet hours (E10.37)
- info       bundled into one moment a day per person (19:00 unless chosen, B-30)
- learning   proposals and questions (B-16)

Everything that is not an emergency or about safety waits for the end of a person's quiet
hours (E10.39). One topic is one notification: it is updated, not repeated, and disappears
when solved (E10.40). Phone buttons are signed so nobody can fake a "Do it" (E15.9, lesson M3).

Each person can put a kind of message off ("Later": 1, 4 or 8 hours, or until tomorrow 08:00)
or switch it off ("Niet meer tonen"), never an emergency; it then neither shows in their app
nor goes to their phone, and Logboek can switch it on again (E10.40). The cameras while nobody
is home are one message, a line per place and kind (E9.21).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from collections.abc import Callable, Collection, Coroutine, Mapping
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from housemind.brain.air import AIR_TOPIC
from housemind.brain.chat import Button, Chat
from housemind.core.model import State
from housemind.core.waiting import together, within
from housemind.ha.adapter import HAUser, HomeAssistant
from housemind.i18n.catalog import Languages
from housemind.memory.database import Database

if TYPE_CHECKING:
    from housemind.brain.push import PhonePush


_LOGGER = logging.getLogger(__name__)


class Kind(StrEnum):
    EMERGENCY = "emergency"
    IMPORTANT = "important"
    INFO = "info"
    LEARNING = "learning"


# An emergency message waits this long for the disk, and the house this long for a phone.
STORE_WAIT_S = 1.0
PHONE_WAIT_S = 5.0
ONCE_MORE_S = (30.0, 120.0, 600.0, 1800.0)  # a notice Apple did not take, without another way
BUDGET = {1: 0, 2: 3, 3: 6, 4: 20}  # messages per day (E10.34); questions have their own
# One budget for all questions together, per person per day (E10.31): proposals, questions to
# get to know the house, about automations, "Was this good?". Level 4 sets it, default five.
QUESTIONS = {1: 0, 2: 1, 3: 3}
QUESTIONS_EXPERT = 5
SLIDER = {"less": -1, "normal": 0, "more": 2}  # level 2 slider (E10.34)
BUNDLE_AT = time(19, 0)  # B-30
ESCALATE_AFTER = timedelta(minutes=15)  # B-31
# Information gets old: after a week it leaves the list, so weekly tips do not pile up. If it
# still holds, HouseMind says it again.
INFO_KEEP = timedelta(days=7)
IGNORED_BEFORE_BUNDLING = 5
# Ignoring is a few hours without any reaction (E10.34): a message only counts as ignored
# three hours after it went out, if nobody answered it and it did not solve itself.
IGNORED_AFTER = timedelta(hours=3)
QUIET_DEFAULT = (time(23, 0), time(7, 0))  # quiet hours until HouseMind knows better (E10.39)
# About safety: never skipped because it was ignored before or the day's budget is full.
SAFETY_TOPICS = frozenset(
    {
        "open_when_away",
        "guests_unconfirmed",
        "water_running",
        "house",
        "device_hot",
        "emergency",
        "emergency_lost",
        "selfcheck",
    }
)
# Only for who is home: an administrator who is away cannot do anything about it (E7.6).
AT_HOME_TOPICS = (AIR_TOPIC, "appliance:")  # … nor empty a dishwasher (E10.57)
# Questions about safety: closing the main water valve while water keeps running. They come
# like safety (at night, outside the question budget) and never become a silent try (E10.37).
SAFETY_SKILLS = frozenset({"water_leak_flow"})
# About security (16.4, 16.6): someone on the driveway while everyone is away, "Alarm op
# afwezig zetten?". They do not wait for a budget or quiet hours either, but Carefree only
# gets an alarm situation (E9.25).
SECURITY_TOPICS = frozenset({"camera", "alarm_arm"})
# The cameras together in one message while nobody is home (E9.21): a line per place and kind.
CAMERA_BUNDLE = "camera:away"
CAMERA_BUNDLE_KEY = "notify.camera.bundle"
ALL_CAMERAS = "camera"  # "Later" or "Niet meer tonen" for every camera line while away
OPENS = frozenset({"choose", "view"})  # answers that open a page of HouseMind
LATER = {"1h": timedelta(hours=1), "4h": timedelta(hours=4), "8h": timedelta(hours=8)}
MORNING = time(8, 0)  # "Morgen om 08:00"


def by_day(local: datetime, sleeping: bool) -> bool:
    """A good moment for what is about safety and can still wait for the morning, such as the
    empty battery of a smoke detector (E9.31): from eight to nine in the evening, and not while
    the house sleeps in – at eleven it comes all the same."""
    return 8 <= local.hour < 21 and (not sleeping or local.hour >= 11)


def part_key(part: dict[str, Any]) -> str:
    """One line of the camera message, as a person can switch it off: a kind at a place."""
    return f"camera:{part.get('area') or ''}:{part.get('kind')}"


# Messages HouseMind no longer sends: there is nothing left to switch off (E10.42).
NO_LONGER_SENT = ("maintenance:lux_blind:",)


def kind_key(topic: str) -> str:
    """What "Later" and "Niet meer tonen" are about (E10.40): every camera line together, or
    the message's own subject – this door, this camera's sound."""
    if is_ring(topic):
        return ":".join(topic.split(":")[:3])  # the doorbell there
    return ALL_CAMERAS if topic == CAMERA_BUNDLE else topic


def ring_topic(area_id: str | None, bell: str) -> str:
    """Somebody at the door while nobody is home: a message of its own per doorbell (B-752). It
    begins with the name its line in the camera message had, so what somebody switched off or put
    off stays so (``kind_key``)."""
    return f"{part_key({'area': area_id, 'kind': 'doorbell'})}:{bell}"


def is_ring(topic: str) -> bool:
    return topic.startswith("camera:") and topic.split(":")[2:3] == ["doorbell"]


def camera_key(signer: Signer, push: Mapping[str, str]) -> str:
    """The camera a message is about, as the phone app knows it: a number that says nothing
    (E11.59). Empty without one."""
    camera = push.get("url", "").removeprefix("entityId:")
    return signer.sign(camera).rpartition("|")[2] if camera.startswith("camera.") else ""


def later_until(choice: Any, now: datetime, local: datetime) -> datetime:
    """Until when "Later" puts a message off: 1, 4 or 8 hours, or tomorrow at 08:00."""
    if choice == "morning":
        tomorrow = (local + timedelta(days=1)).replace(
            hour=MORNING.hour, minute=MORNING.minute, second=0, microsecond=0
        )
        return tomorrow.astimezone(now.tzinfo)
    return now + LATER.get(str(choice), LATER["1h"])


def notice_text(
    languages: Languages,
    lang: str,
    text_key: str,
    params: dict[str, Any],
    skip: frozenset[str] = frozenset(),
) -> str:
    """A message's words in a language; the camera message line by line, without the lines
    this person put off or switched off (E9.21, E10.40)."""
    if text_key != CAMERA_BUNDLE_KEY:
        text = languages.text(lang, text_key, **params)
        seen = params.get("seen")
        if isinstance(seen, str) and seen:  # what an AI in the house saw (E12.11)
            text = f"{text} {languages.text(lang, 'notify.camera.seen', text=seen)}"
        return text
    lines = bundle_lines(languages, lang, params.get("parts") or [], skip)
    return languages.text(lang, CAMERA_BUNDLE_KEY, lines=lines)


def bundle_lines(
    languages: Languages,
    lang: str,
    parts: list[dict[str, Any]],
    skip: frozenset[str] = frozenset(),
) -> str:
    """The lines of the camera message: "9 keer een voertuig bij Tuin, het laatst om 08:48" –
    and what an AI in the house saw on that camera's image (E12.11)."""

    def line(part: dict[str, Any]) -> str:
        text = languages.text(
            lang,
            f"notify.camera.line.{part.get('kind')}",
            count=int(part.get("count") or 1),
            where=str(part.get("where") or ""),
            at=str(part.get("at") or ""),
        )
        seen = part.get("seen")
        if isinstance(seen, str) and seen:
            text = f"{text} ({languages.text(lang, 'notify.camera.seen_line', text=seen)})"
        return text

    return ". ".join(line(part) for part in parts if part_key(part) not in skip)


@dataclass(slots=True)
class Person:
    user_id: str
    name: str
    level: int
    is_admin: bool
    home: bool
    language: str
    preferences: dict[str, Any] = field(default_factory=dict)
    consents: dict[str, Any] = field(default_factory=dict)
    notify_services: list[str] = field(default_factory=list)
    quiet: tuple[time, time] = QUIET_DEFAULT  # this person's quiet hours (E10.39)


def in_quiet(person: Person, local: datetime) -> bool:
    """Is it this person's quiet hours now? The window may run past midnight."""
    return _within(person.quiet, local.time())


def _within(window: tuple[time, time], moment: time) -> bool:
    start, end = window
    if start == end:
        return False
    if start < end:
        return start <= moment < end
    return moment >= start or moment < end


def bundle_time(person: Person) -> time:
    """When this person gets the day's bundle (B-30): their own time, else 19:00. A time
    inside their quiet hours moves to the end of them (E10.36)."""
    raw = str(person.preferences.get("bundle_at") or "")
    try:
        hours, minutes = (int(x) for x in raw.split(":"))
        at = time(hours, minutes)
    except ValueError:
        at = BUNDLE_AT
    return person.quiet[1] if _within(person.quiet, at) else at


@dataclass(frozen=True, slots=True)
class Delivery:
    user_id: str
    channel: str  # "push" or "app"
    title: str
    message: str
    actions: tuple[tuple[str, str], ...] = ()


class Signer:
    def __init__(self, secret: str) -> None:
        self._key = secret.encode()

    def sign(self, payload: str) -> str:
        tag = hmac.new(self._key, payload.encode(), hashlib.sha256).hexdigest()[:16]
        return f"HM|{payload}|{tag}"

    def verify(self, action: str) -> str | None:
        parts = action.split("|")
        if len(parts) < 3 or parts[0] != "HM":
            return None
        payload = "|".join(parts[1:-1])
        expected = hmac.new(self._key, payload.encode(), hashlib.sha256).hexdigest()[:16]
        return payload if hmac.compare_digest(expected, parts[-1]) else None


def people_by_user(states: Mapping[str, State]) -> dict[str, State]:
    """Each Home Assistant user's person, by user id, in one look at the states (code QA 3,
    punt 7: five places each went through every state for one user)."""
    return {
        str(state.attributes["user_id"]): state
        for entity_id, state in states.items()
        if entity_id.startswith("person.") and state.attributes.get("user_id")
    }


def notify_services_for(
    user_id: str,
    states: Mapping[str, State],
    services: set[str],
    people: Mapping[str, State] | None = None,
) -> list[str]:
    """Companion phones of a person: person → device_trackers → notify.mobile_app_*."""
    person = (people if people is not None else people_by_user(states)).get(user_id)
    if person is None:
        return []
    found = []
    for tracker in person.attributes.get("device_trackers") or []:
        name = f"mobile_app_{str(tracker).split('.', 1)[-1]}"
        if name in services:
            found.append(f"notify.{name}")
    return found


@dataclass(slots=True)
class _Open:
    """An open message, as it went out. Of an emergency it stays in memory: the message once more
    after two minutes (E9.18) and "it is over" do not depend on the disk."""

    number: int  # as it is kept; below zero while it is not
    kind: Kind
    text_key: str
    params: dict[str, Any]
    delivered: dict[str, str] = field(default_factory=dict)  # person → how it reached them
    keeping: bool = False  # on its way to the disk


def _opened(row: Any) -> _Open:
    return _Open(
        int(row["id"]),
        Kind(str(row["kind"])),
        str(row["text_key"]),
        json.loads(row["params"] or "{}"),
        json.loads(row["delivered"] or "{}"),
    )


class NotificationRouter:
    def __init__(
        self, db: Database, ha: HomeAssistant, languages: Languages, signer: Signer
    ) -> None:
        self.db = db
        self.ha = ha
        self.languages = languages
        self.signer = signer
        self.deliveries: list[Delivery] = []  # last deliveries, for tests and the UI
        self._sent_today: dict[tuple[str, str], int] = {}
        self._ignored: dict[tuple[str, str], int] = {}
        self.unregistered: list[Person] = []  # users with a phone and no profile yet
        self._decayed_on: str | None = None
        # Sent, not yet answered: (person, notification) → (kind of topic, when).
        self._pending: dict[tuple[str, int], tuple[str, datetime]] = {}
        self._bundled: dict[str, str] = {}  # person → the day of their last bundle
        self._actions: dict[int, tuple[tuple[str, str], ...]] = {}  # buttons, to send again
        # A camera's image path and where a tap goes (16.4): only a path in Home Assistant;
        # "label:<code>" is a button's own words, such as an alarm's name (E9.10).
        self._push: dict[int, dict[str, str]] = {}
        # Emergencies going on, by topic. One that went out before it was kept – a full or slow
        # disk – has a number below zero, so it is never one of the kept ones.
        self._danger: dict[str, _Open] = {}
        self._unsaved = 0
        # Over, while the disk did not take that: closed there as soon as it does.
        self._unclosed: dict[str, datetime] = {}
        # Who reacted to a message (a button, the app): notification → people; "*" is someone
        # whose phone did not say who. Whoever did not, gets an alarm once more (E9.18).
        self._seen: dict[int, set[str]] = {}
        self.active: set[str] = set()  # who may sign in at Home Assistant now
        self.app_users: Callable[[], Collection[str]] = tuple  # who has the phone app (E11.65)
        self.snoozed: dict[str, datetime] = {}  # topic → until when it was put off (E10.40)
        self._safety: set[int] = set()  # questions about safety (SAFETY_SKILLS)
        self._asked: set[str] = set()  # "person|topic|day": a question counted once (E10.31)
        # Who is in a room, when HouseMind can tell (a room sensor per phone, E2.6); the
        # runtime sets it. None: it cannot tell, so everyone at home.
        self.where: Callable[[str], set[str] | None] | None = None
        # Her name in a language, for the title of a push message: "Vesta – nood" (20.21).
        self.name_of: Callable[[str], str] = lambda lang: "Vesta"
        # A person's phones (E10.32): to take an answered question off every phone it reached.
        self.phones_of: Callable[[str], list[str]] = lambda user_id: []
        # Per person what they put off (E10.40): "later" key → until when.
        self._quiet: dict[str, dict[str, dict[str, Any]]] = {}
        # What an administrator switched off for the whole house (E10.42): key → how it is
        # named (a text key and its params) and since when.
        self._muted: dict[str, dict[str, Any]] = {}
        # The phone app (E11.60): what goes to someone's phones goes into their conversation too.
        self.chat: Chat | None = None

    # -- the counters survive a restart ---------------------------------------------------

    async def load(self) -> None:
        # On its way when HouseMind stopped: nobody knows whether it arrived, so it goes once
        # more, as something that waited (E11.65).
        for kind, waits in (("info", "held"), ("%", "quiet")):
            await self.db.execute(
                "UPDATE notifications SET delivered = replace(delivered, '\"sending\"', ?) "
                "WHERE resolved_at IS NULL AND kind LIKE ? AND delivered LIKE '%\"sending\"%'",
                (f'"{waits}"', kind),
            )
        raw = await self.db.get_setting("notify_state", {})
        if not isinstance(raw, dict):
            return
        self._sent_today = _pairs(raw.get("sent"))
        self._ignored = _pairs(raw.get("ignored"))
        self._pending = {}
        for k, (topic_type, at) in (raw.get("pending") or {}).items():
            user_id, _, notification_id = k.rpartition("|")
            try:
                self._pending[(user_id, int(notification_id))] = (
                    str(topic_type),
                    datetime.fromisoformat(at),
                )
            except ValueError:
                continue
        self._bundled = {str(k): str(v) for k, v in (raw.get("bundled") or {}).items()}
        self._decayed_on = raw.get("decayed_on")
        self._asked = {str(k) for k in raw.get("asked") or []}
        for row in await self.db.fetchall(
            "SELECT * FROM notifications WHERE kind = ? AND resolved_at IS NULL",
            (Kind.EMERGENCY.value,),
        ):
            self._danger[str(row["topic"])] = _opened(row)  # going on when HouseMind stopped
        for row in await self.db.fetchall(
            "SELECT topic, snoozed_until FROM notifications "
            "WHERE resolved_at IS NULL AND snoozed_until IS NOT NULL"
        ):
            self.snoozed[str(row["topic"])] = datetime.fromisoformat(str(row["snoozed_until"]))
        quiet = await self.db.get_setting("notify_quiet", {})
        quiet = quiet if isinstance(quiet, dict) else {}
        self._quiet = {
            str(user): {"later": {str(k): str(v) for k, v in (q.get("later") or {}).items()}}
            for user, q in quiet.items()
            if isinstance(q, dict)
        }
        muted = await self.db.get_setting("notify_muted", None)
        if isinstance(muted, dict):
            self._muted = {str(k): dict(v) for k, v in muted.items() if isinstance(v, dict)}
        else:
            # Before E10.42 each person had their own list: they become the house's, once.
            self._muted = {}
            for q in quiet.values():
                for key, label in ((q or {}).get("muted") or {}).items():
                    known = self._muted.get(str(key))
                    if known is None or str(label.get("since", "")) < str(known.get("since", "")):
                        self._muted[str(key)] = dict(label)
            await self.db.set_setting("notify_muted", self._muted)
            await self.db.set_setting("notify_quiet", self._quiet)
        gone = [k for k in self._muted if k.startswith(NO_LONGER_SENT)]
        if gone:
            for key in gone:
                del self._muted[key]
            await self.db.set_setting("notify_muted", self._muted)

    async def forget(self, user_id: str, local: datetime) -> None:
        """'Vergeet mij' (E15.6): what the router counted for this person goes."""
        self._sent_today = {k: v for k, v in self._sent_today.items() if k[0] != user_id}
        self._ignored = {k: v for k, v in self._ignored.items() if k[0] != user_id}
        self._pending = {k: v for k, v in self._pending.items() if k[0] != user_id}
        self._bundled.pop(user_id, None)
        self._asked = {k for k in self._asked if not k.startswith(f"{user_id}|")}
        if self._quiet.pop(user_id, None) is not None:
            await self.db.set_setting("notify_quiet", self._quiet)
        await self._save(local)

    # -- what a person put off (E10.40), what the house switched off (E10.42) -----------------

    def _off(self, user_id: str | None, key: str, now: datetime) -> str | None:
        if key in self._muted:
            return "muted"
        until = ((self._quiet.get(user_id or "") or {}).get("later") or {}).get(key)
        if until and datetime.fromisoformat(until) > now:
            return "later"
        return None

    def hidden(
        self, user_id: str | None, topic: str, params: dict[str, Any], now: datetime
    ) -> str | None:
        """ "muted" when the house switched this message off, "later" when this person put it
        off; the camera message only when none of its lines is wanted."""
        state = self._off(user_id, kind_key(topic), now)
        if state is None and is_ring(topic):
            return self._off(user_id, ALL_CAMERAS, now)
        if state is not None or topic != CAMERA_BUNDLE:
            return state
        parts = params.get("parts") or []
        states = [self._off(user_id, part_key(p), now) for p in parts]
        if parts and all(states):
            return "muted" if "muted" in states else "later"
        return None

    def skipped(self, user_id: str | None, now: datetime) -> frozenset[str]:
        """The camera lines not wanted now: switched off for the house, or put off by this
        person."""
        keys = set(self._muted)
        later = (self._quiet.get(user_id or "") or {}).get("later") or {}
        keys |= {k for k, v in later.items() if datetime.fromisoformat(v) > now}
        return frozenset(keys)

    def muted(self) -> dict[str, dict[str, Any]]:
        """What an administrator switched off for the house: key → how it is named."""
        return dict(self._muted)

    def later_of(self, user_id: str | None, key: str, now: datetime) -> datetime | None:
        until = ((self._quiet.get(user_id or "") or {}).get("later") or {}).get(key)
        moment = datetime.fromisoformat(until) if until else None
        return moment if moment is not None and moment > now else None

    async def mute(self, key: str, label: dict[str, Any], now: datetime) -> None:
        """Niet meer tonen (E10.42): for everyone in the house; only an administrator asks it."""
        self._muted[key] = {**label, "since": now.isoformat()}
        await self.db.set_setting("notify_muted", self._muted)

    async def unmute(self, key: str, now: datetime) -> bool:
        found = self._muted.pop(key, None) is not None
        if key == ALL_CAMERAS:  # every camera line again, also one switched off on its own
            for line in [k for k in self._muted if k.startswith("camera:")]:
                found = self._muted.pop(line, None) is not None or found
        if found:
            await self.db.set_setting("notify_muted", self._muted)
        return found

    async def later(self, user_id: str, key: str, until: datetime, now: datetime) -> None:
        quiet = self._quiet.setdefault(user_id, {"later": {}})
        quiet.setdefault("later", {})[key] = until.isoformat()
        await self._save_quiet(now)

    async def _save_quiet(self, now: datetime) -> None:
        for quiet in self._quiet.values():  # what was put off and is over, goes
            later = quiet.get("later") or {}
            for key in [k for k, v in later.items() if datetime.fromisoformat(v) <= now]:
                del later[key]
        self._quiet = {u: q for u, q in self._quiet.items() if q.get("later")}
        await self.db.set_setting("notify_quiet", self._quiet)

    async def _save(self, local: datetime) -> None:
        today = local.date().isoformat()
        await self.db.set_setting(
            "notify_state",
            {
                "sent": {
                    f"{u}|{d}": n for (u, d), n in self._sent_today.items() if d.endswith(today)
                },
                "ignored": {f"{u}|{t}": n for (u, t), n in self._ignored.items()},
                "pending": {
                    f"{u}|{i}": [t, at.isoformat()] for (u, i), (t, at) in self._pending.items()
                },
                "bundled": self._bundled,
                "decayed_on": self._decayed_on,
                "asked": sorted(k for k in self._asked if k.endswith(today)),
            },
        )

    def _settle(self, now: datetime) -> None:
        """What nobody answered within three hours now counts as ignored (E10.34)."""
        for key, (topic_type, at) in list(self._pending.items()):
            if now - at >= IGNORED_AFTER:
                del self._pending[key]
                counter = (key[0], topic_type)
                self._ignored[counter] = self._ignored.get(counter, 0) + 1

    # -- people ---------------------------------------------------------------------------

    async def people(self, states: dict[str, State], default_language: str) -> list[Person]:
        users = {u.id: u for u in await self.ha.users() if u.is_active and not u.system_generated}
        self.active = set(users)
        services = (await self.ha.available_actions()).get("notify", set())
        rows = {r["user_id"]: r for r in await self.db.fetchall("SELECT * FROM people")}
        persons = people_by_user(states)
        people = []
        for user_id, row in rows.items():
            user: HAUser | None = users.get(user_id)
            person = persons.get(user_id)
            home = person is not None and person.state == "home"
            prefs = json.loads(row["preferences"] or "{}")
            people.append(
                Person(
                    user_id=user_id,
                    name=row["display_name"] or (user.name if user else ""),
                    level=int(row["level"]),
                    is_admin=bool(user and user.is_admin),
                    home=home,
                    # Own choice, else what Home Assistant shows this person (kept by the app,
                    # 20.21), else the house's language.
                    language=str(
                        (
                            prefs.get("language")
                            if prefs.get("language") not in (None, "auto")
                            else None
                        )
                        or prefs.get("ha_language")
                        or default_language
                    ),
                    preferences=prefs,
                    consents=json.loads(row["consents"] or "{}"),
                    notify_services=notify_services_for(user_id, states, services, persons),
                )
            )
        # Someone with a phone who has not done the introduction yet still gets a message in
        # an emergency, also right after a fresh install. They are kept apart: only
        # emergencies reach them, and they count for nothing else.
        self.unregistered = []
        for user_id, user in users.items():
            if user_id in rows:
                continue
            phones = notify_services_for(user_id, states, services, persons)
            if not phones and user_id not in self.app_users():
                continue
            self.unregistered.append(
                Person(
                    user_id=user_id,
                    name=user.name,
                    level=1,
                    is_admin=bool(user.is_admin),
                    home=(person := persons.get(user_id)) is not None and person.state == "home",
                    language=default_language,
                    preferences={},
                    consents={"emergency_push": True},
                    notify_services=phones,
                )
            )
        # Every phone with the HA app gets an emergency, also one that belongs to nobody
        # HouseMind knows (E10.38). A phone of someone who said "no" stays with that person.
        known = {s for p in people + self.unregistered for s in p.notify_services}
        for service in sorted(services):
            name = f"notify.{service}"
            if service.startswith("mobile_app_") and name not in known:
                self.unregistered.append(
                    Person(
                        user_id=f"phone:{service}",
                        name="",
                        level=1,
                        is_admin=False,
                        home=False,
                        language=default_language,
                        consents={"emergency_push": True},
                        notify_services=[name],
                    )
                )
        return people

    # -- raising and resolving ------------------------------------------------------------

    async def raise_(
        self,
        kind: Kind,
        topic: str,
        text_key: str,
        params: dict[str, Any],
        people: list[Person],
        now: datetime,
        local: datetime,
        sleeping: bool,
        concerns: str = "home",
        actions: tuple[tuple[str, str], ...] = (),
        safety: bool = False,
        push: dict[str, str] | None = None,
    ) -> int | None:
        keep = self._store(kind, topic, text_key, params, concerns, now)
        if kind is Kind.EMERGENCY:
            stored = await self._keep_danger(topic, text_key, params, keep, now)
        else:
            stored = await keep
        if not stored:
            return None
        notification_id = stored
        if actions:
            self._actions[notification_id] = actions
        if push:
            self._push[notification_id] = dict(push)
        if safety:
            self._safety.add(notification_id)
        if kind is Kind.EMERGENCY:
            people = self._everyone(people)  # also who has not done the introduction
        if kind is not Kind.INFO:
            await self._route(
                notification_id,
                kind,
                topic,
                text_key,
                params,
                people,
                now,
                local,
                sleeping,
                concerns,
                actions,
            )
        return notification_id

    async def _keep_danger(
        self,
        topic: str,
        text_key: str,
        params: dict[str, Any],
        keep: Coroutine[Any, Any, int],
        now: datetime,
    ) -> int:
        """A full or slow disk never holds up a message about danger (E9.7): then it goes to the
        phones first, and is kept as soon as that works. Its number; 0 when it is said already.
        What is going on is what is in memory: something still open on the disk alone is an
        earlier danger, of which the end could not be written – the message goes all the same."""
        going = self._danger.get(topic)
        if going is not None:
            going.params = params
        if going is not None and going.keeping:
            keep.close()  # it is on its way to the disk, with who got it
            return 0
        this = going or _Open(0, Kind.EMERGENCY, text_key, params)
        self._danger[topic] = this
        early = False

        async def kept() -> int:
            this.keeping = True
            try:
                number = await keep
                if early or (number and this.number < 0):
                    await self._kept_late(topic, this, number)
                return number
            finally:
                this.keeping = False

        stored = await within(kept(), STORE_WAIT_S, "keeping an emergency message")
        if stored is None:
            early = True
            if going is not None or self._danger.get(topic) is not this:
                return 0  # said already, or over by now
            self._unsaved -= 1
            stored = this.number = self._unsaved
        elif going is not None:
            return 0  # it went out before; now it is kept as well
        else:
            this.number = stored
            if self._danger.get(topic) is not this:  # over before it was kept
                self._unclosed[topic] = now
                await self._close_late()
                return 0
        return stored

    async def _kept_late(self, topic: str, this: _Open, number: int) -> None:
        """What went out before it was kept is on the disk now: who got it goes with it. Is it
        over meanwhile, then it closes at once."""
        if not number:  # open already, from before
            row = await self.db.fetchone(
                "SELECT id FROM notifications WHERE topic = ? AND resolved_at IS NULL", (topic,)
            )
            if row is None:
                return
            number = int(row["id"])
        before, this.number = this.number, number
        known: tuple[dict[int, Any], ...] = (self._actions, self._push, self._seen)
        for of in known:
            if before in of:
                of[number] = of.pop(before)
        if self._danger.get(topic) is this:
            await self.db.execute(
                "UPDATE notifications SET delivered = ? WHERE id = ?",
                (json.dumps(this.delivered), number),
            )
        else:
            await self.db.execute(
                "UPDATE notifications SET resolved_at = at WHERE id = ? AND resolved_at IS NULL",
                (number,),
            )

    async def _open(self, topic: str) -> _Open | None:
        """The open message about this, or None."""
        if (going := self._danger.get(topic)) is not None and going.number:
            return going
        row = await self.db.fetchone(
            "SELECT * FROM notifications WHERE topic = ? AND resolved_at IS NULL", (topic,)
        )
        return _opened(row) if row is not None else None

    async def _store(
        self,
        kind: Kind,
        topic: str,
        text_key: str,
        params: dict[str, Any],
        concerns: str,
        now: datetime,
    ) -> int:
        """Keep a message, and give its number; 0 when this one is open already (then it only
        gets its new facts)."""
        existing = await self.db.fetchone(
            "SELECT id FROM notifications WHERE topic = ? AND resolved_at IS NULL", (topic,)
        )
        this = self._danger.get(topic)
        if existing is not None and kind is Kind.EMERGENCY and this is not None and not this.number:
            await self.db.execute(  # an earlier danger, of which the end was never written
                "UPDATE notifications SET resolved_at = ? WHERE id = ?",
                ((self._unclosed.pop(topic, None) or now).isoformat(), existing["id"]),
            )
        elif existing is not None:
            await self.db.execute(
                "UPDATE notifications SET params = ? WHERE id = ?",
                (json.dumps(params), existing["id"]),
            )
            return 0
        return await self.db.execute_insert(
            "INSERT INTO notifications(at, kind, topic, text_key, params, severity, concerns) "
            "VALUES(?,?,?,?,?,?,?)",
            (
                now.isoformat(),
                kind.value,
                topic,
                text_key,
                json.dumps(params),
                _severity(kind),
                concerns,
            ),
        )

    async def _to_phones(self, sends: list[Coroutine[Any, Any, Any]]) -> None:
        """Every phone at the same time: one that does not answer never holds up another, nor
        the house (E9.7)."""
        await together(sends, PHONE_WAIT_S, "a message to a phone")

    async def resolve(self, topic: str, now: datetime, sure: bool = False) -> bool:
        """Answered or solved: closed for everyone, and taken off every phone it reached, so
        that nobody sees it or answers it a second time (E10.32)."""
        danger = self._danger.pop(topic, None)
        if self.chat is not None:
            self.chat.close(topic, sure)  # in the phone app too, at once (E11.60)
        look = self.db.fetchall(
            "SELECT id, delivered FROM notifications WHERE topic = ? AND resolved_at IS NULL",
            (topic,),
        )
        close = self.db.execute(
            "UPDATE notifications SET resolved_at = ? WHERE topic = ? AND resolved_at IS NULL",
            (now.isoformat(), topic),
        )
        if danger is None:
            rows, changed = await look, await close
        else:  # "it is over" does not wait for the disk either
            rows = await within(look, STORE_WAIT_S, "reading an emergency message") or []
            if await within(close, STORE_WAIT_S, "closing an emergency message") is None:
                self._unclosed[topic] = now
            changed = 1
        # Solved by itself (the door was closed): nobody ignored it.
        solved = {int(r["id"]) for r in rows}
        for key in [k for k in self._pending if k[1] in solved]:
            del self._pending[key]
        for notification_id in solved:
            self._actions.pop(notification_id, None)
            self._push.pop(notification_id, None)
        self.snoozed.pop(topic, None)
        reached = {
            user_id
            for r in rows
            for user_id, how in json.loads(r["delivered"] or "{}").items()
            if how == "push"
        }
        if danger is not None:
            reached |= {user_id for user_id, how in danger.delivered.items() if how == "push"}
        await self._to_phones(
            [
                self.ha.notify(service, "", "clear_notification", {"tag": topic})
                for user_id in sorted(reached)
                for service in self._phones(user_id)
            ]
        )
        return changed > 0

    async def _close_late(self) -> None:
        """What was over while the disk did not take it: closed now, so that the Logboek shows no
        danger that is long gone. Not when it goes on again meanwhile."""
        for topic, at in list(self._unclosed.items()):
            close = self.db.execute(
                "UPDATE notifications SET resolved_at = ? WHERE topic = ? AND resolved_at IS NULL",
                (at.isoformat(), topic),
            )
            if topic in self._danger:
                close.close()
            elif await within(close, STORE_WAIT_S, "closing an emergency message") is None:
                return  # the disk still does not take it
            self._unclosed.pop(topic, None)

    def _everyone(self, people: list[Person]) -> list[Person]:
        """Also whoever has a phone and did not do the introduction yet: an emergency reached
        them, so what was done since, and that it is over, does too."""
        known = {p.user_id for p in people}
        return people + [p for p in self.unregistered if p.user_id not in known]

    def _phones(self, user_id: str) -> list[str]:
        own = [p.notify_services for p in self.unregistered if p.user_id == user_id]
        return self.phones_of(user_id) or [s for services in own for s in services]

    async def refresh(
        self,
        topic: str,
        params: dict[str, Any],
        people: list[Person],
        now: datetime,
        local: datetime,
        push: dict[str, str] | None = None,
        quiet: bool = False,
    ) -> bool:
        """An open message gets new facts ("3 keer iemand op de oprit", 16.4): the same
        message on the phones it reached, replaced in place and quietly – not one more. Not
        for whoever put it off or switched it off (E10.40). ``push``: a newer camera image.
        ``quiet``: an emergency message too, when it only tells what was done since."""
        going = await self._open(topic)
        if going is None:
            return False
        going.params = params
        notification_id, kind, delivered = going.number, going.kind, going.delivered
        keep = self.db.execute(
            "UPDATE notifications SET params = ? WHERE id = ?",
            (json.dumps(params), notification_id),
        )
        if kind is Kind.EMERGENCY:
            await within(keep, STORE_WAIT_S, "keeping what an emergency message says")
        else:
            await keep
        if push:
            self._push[notification_id] = {**self._push.get(notification_id, {}), **push}
        sends: list[Coroutine[Any, Any, Any]] = []
        for person in self._everyone(people):
            if delivered.get(person.user_id) not in ("push", "app", "sending"):
                continue
            if kind is not Kind.EMERGENCY and self.hidden(person.user_id, topic, params, now):
                continue
            lang = self.languages.resolve(person.language)
            title = self.languages.text(lang, f"notify.title.{kind.value}", name=self.name_of(lang))
            skip = self.skipped(person.user_id, now)
            message = notice_text(self.languages, lang, going.text_key, params, skip)
            loud = kind is Kind.EMERGENCY and not quiet
            if self.chat is not None:
                camera = camera_key(self.signer, self._push.get(notification_id, {}))
                self.chat.renew(topic, person.user_id, message, told=loud, camera=camera)
            if loud:
                self._again(topic, person.user_id, title)
            if delivered[person.user_id] != "push":
                continue  # only the phone app, or a screen
            for service in person.notify_services:
                data = self._data(
                    notification_id, kind, topic, (), self._links(notification_id, lang)
                )
                if kind is not Kind.EMERGENCY:
                    # Updated in place: no new sound or buzz (Android, iPhone).
                    data["alert_once"] = True
                    data["push"] = {**data.get("push", {}), "interruption-level": "passive"}
                elif quiet:
                    data["alert_once"] = True  # it stays an emergency, without its sound again
                    data["push"] = {**data.get("push", {}), "sound": "none"}
                sends.append(self.ha.notify(service, title, message, data))
            self.deliveries.append(Delivery(person.user_id, "push", title, message))
        await self._to_phones(sends)
        del self.deliveries[:-200]
        return True

    def _links(self, notification_id: int, lang: str) -> tuple[tuple[str, str], ...]:
        """Buttons that open something (E9.18): ``link:<n>`` = "text key|where it goes" – the
        camera, the alarm in Home Assistant, the emergency number – in the reader's words."""
        own = self._push.get(notification_id, {})
        out = []
        for key in sorted(k for k in own if k.startswith("link:")):
            text_key, _, uri = own[key].partition("|")
            if uri:
                call = uri.removeprefix("tel:") if uri.startswith("tel:") else ""
                out.append((uri, self.languages.text(lang, text_key, number=call)))
        return tuple(out)

    async def remind(self, topic: str, people: list[Person], now: datetime, local: datetime) -> int:
        """An emergency still going after two minutes (E9.18): the same message once more, with
        its sound, on the phones of whoever has not reacted to it. Returns how many."""
        going = await self._open(topic)
        if going is None:
            return 0
        notification_id, kind, params = going.number, going.kind, going.params
        seen = self._seen.get(notification_id, set())
        if "*" in seen:
            return 0
        delivered = going.delivered
        sent = 0
        sends: list[Coroutine[Any, Any, Any]] = []
        for person in self._everyone(people):
            if delivered.get(person.user_id) not in ("push", "app") or person.user_id in seen:
                continue
            lang = self.languages.resolve(person.language)
            title = self.languages.text(lang, f"notify.title.{kind.value}", name=self.name_of(lang))
            again = self._again(topic, person.user_id, title)
            if delivered[person.user_id] != "push":
                sent += again
                continue  # only the phone app, or a screen
            skip = self.skipped(person.user_id, now)
            message = notice_text(self.languages, lang, going.text_key, params, skip)
            for service in person.notify_services:
                data = self._data(
                    notification_id, kind, topic, (), self._links(notification_id, lang)
                )
                sends.append(self.ha.notify(service, title, message, data))
            self.deliveries.append(Delivery(person.user_id, "push", title, message))
            sent += 1
        await self._to_phones(sends)
        del self.deliveries[:-200]
        return sent

    def _data(
        self,
        notification_id: int,
        kind: Kind,
        topic: str,
        signed: tuple[tuple[str, str], ...],
        links: tuple[tuple[str, str], ...] = (),
    ) -> dict[str, Any]:
        """What a push message carries besides its text: the tag that makes one topic one
        message, its buttons, a camera's image path and where a tap goes (16.4)."""
        data: dict[str, Any] = {"tag": topic, "group": "housemind"}
        if signed or links:
            data["actions"] = [{"action": a, "title": t} for a, t in signed] + [
                {"action": "URI", "title": t, "uri": u} for u, t in links
            ]
        if kind is Kind.EMERGENCY:
            data["push"] = {"interruption-level": "critical"}
            data["priority"] = "high"
        elif kind is Kind.IMPORTANT or topic.startswith("care:"):
            # Not readable on a locked phone (QA 2, L5): "nobody home, the door is open" or a
            # care message is for the person, not for whoever sees the screen. An emergency
            # stays readable for everyone.
            data["visibility"] = "private"
        push = self._push.get(notification_id, {})
        if push.get("image"):
            data["image"] = push["image"]  # the phone fetches it from HA itself (E9.23)
        if push.get("url"):
            data["url"] = push["url"]  # iPhone
            data["clickAction"] = push["url"]  # Android
        return data

    async def snooze(self, notification_id: int, until: datetime) -> None:
        await self.db.execute(
            "UPDATE notifications SET snoozed_until = ? WHERE id = ?",
            (until.isoformat(), notification_id),
        )
        row = await self.db.fetchone(
            "SELECT topic FROM notifications WHERE id = ?", (notification_id,)
        )
        if row is not None:
            self.snoozed[str(row["topic"])] = until  # put off: Vesta is not orange for it

    def _decay(self, local: datetime) -> None:
        """What someone ignored counts less every day, so a kind of message comes back."""
        today = local.date().isoformat()
        if self._decayed_on == today:
            return
        self._decayed_on = today
        self._ignored = {k: v // 2 for k, v in self._ignored.items() if v // 2 > 0}

    async def acknowledged_topic(self, topic: str, user_id: str | None) -> None:
        """Someone answered (a phone button, a proposal card, Vesta): not ignored."""
        topic_type = topic.split(":", 1)[0]
        for key in [k for k in self._ignored if k[1] == topic_type]:
            if user_id is None or key[0] == user_id:
                self._ignored.pop(key, None)
        for sent, (kind, _) in list(self._pending.items()):
            if kind == topic_type and (user_id is None or sent[0] == user_id):
                del self._pending[sent]
        going = await self._open(topic)
        if going is not None:
            self._seen.setdefault(going.number, set()).add(user_id or "*")

    async def acknowledged(self, notification_id: int, user_id: str) -> None:
        """A person reacted: reset the ignore counter for this kind of topic."""
        row = await self.db.fetchone(
            "SELECT topic FROM notifications WHERE id = ?", (notification_id,)
        )
        if row:
            self._ignored.pop((user_id, str(row["topic"]).split(":", 1)[0]), None)
        self._pending.pop((user_id, notification_id), None)
        self._seen.setdefault(notification_id, set()).add(user_id)

    async def open_list(self, now: datetime) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT * FROM notifications WHERE resolved_at IS NULL "
            "AND (snoozed_until IS NULL OR snoozed_until < ?) ORDER BY severity DESC, at DESC",
            (now.isoformat(),),
        )
        return [dict(r) for r in rows]

    async def expire_info(self, now: datetime) -> list[str]:
        """Close information older than a week; returns the topics that were closed."""
        before = (now - INFO_KEEP).isoformat()
        rows = await self.db.fetchall(
            "SELECT topic FROM notifications WHERE kind = 'info' AND resolved_at IS NULL "
            "AND at < ?",
            (before,),
        )
        if rows:
            await self.db.execute(
                "UPDATE notifications SET resolved_at = ? WHERE kind = 'info' "
                "AND resolved_at IS NULL AND at < ?",
                (now.isoformat(), before),
            )
        return [str(r["topic"]) for r in rows]

    # -- routing --------------------------------------------------------------------------

    def _budget(self, person: Person) -> int:
        if person.level == 2:
            return max(
                0, BUDGET[2] + SLIDER.get(str(person.preferences.get("amount", "normal")), 0)
            )
        if person.level == 4 and isinstance(person.preferences.get("max_per_day"), int):
            return int(person.preferences["max_per_day"])
        return BUDGET.get(person.level, 3)

    def question_budget(self, person: Person) -> int:
        """How many questions this person gets a day (E10.31): 0 / 1 / 3 / own (default 5)."""
        if person.level >= 4:
            chosen = person.preferences.get("questions_per_day")
            return int(chosen) if isinstance(chosen, int) else QUESTIONS_EXPERT
        return QUESTIONS.get(person.level, 0)

    def may_ask(self, person: Person, topic: str, local: datetime, count: bool = True) -> bool:
        """May this question go to this person now? It counts once a day per question,
        wherever it is shown first: Vesta's window, the phone, a card (E10.28, E10.31)."""
        today = local.date().isoformat()
        key = f"{person.user_id}|{topic}|{today}"
        if key in self._asked:
            return True
        used = self._sent_today.get((person.user_id, "q:" + today), 0)
        if used >= self.question_budget(person):
            return False
        if count:
            self._asked.add(key)
            self._sent_today[(person.user_id, "q:" + today)] = used + 1
        return True

    def _wants(self, person: Person, kind: Kind, safety: bool = False, asks: bool = False) -> bool:
        said = person.consents.get("emergency_push")
        if kind is Kind.EMERGENCY:
            # Only an explicit "no" to messages in danger stops it (E10.38).
            return person.level >= 2 or said is not False
        if safety:
            # Safety always comes (E10.37); on Carefree only after a "yes" to danger messages. A
            # question that decides whether a smoke detector counts at all (``asks``) comes there
            # too, unless they said no to messages about danger (E3.2).
            return person.level >= 2 or said is True or (asks and said is None)
        if person.level == 1:
            return False  # Carefree: not disturbed (E10.34)
        enabled = person.preferences.get("kinds")
        return not (
            person.level >= 3 and isinstance(enabled, dict) and enabled.get(kind.value) is False
        )

    async def _route(
        self,
        notification_id: int,
        kind: Kind,
        topic: str,
        text_key: str,
        params: dict[str, Any],
        people: list[Person],
        now: datetime,
        local: datetime,
        sleeping: bool,
        concerns: str,
        actions: tuple[tuple[str, str], ...],
        only: set[str] | None = None,
    ) -> None:
        if kind is Kind.EMERGENCY:
            recipients = people
        elif concerns == "admins":
            recipients = [p for p in people if p.is_admin]
        elif concerns == "away":
            recipients = [p for p in people if not p.home]
        elif concerns.startswith("user:"):
            # One chosen person (a care contact, E15.5): they asked for exactly this.
            recipients = [p for p in people if p.user_id == concerns[5:]]
        elif concerns.startswith("area:"):
            # A question about a room goes to who is there, if HouseMind can tell (E2.6).
            there = self.where(concerns[5:]) if self.where is not None else None
            recipients = (
                [p for p in people if p.user_id in there]
                if there
                else [p for p in people if p.home] or people
            )
        else:
            recipients = [p for p in people if p.home] or people
        if only is not None:
            recipients = [p for p in recipients if p.user_id in only]
        topic_type = topic.split(":", 1)[0]
        # An emergency message is new: nobody has it yet, and it does not wait for the disk.
        row = (
            await self.db.fetchone(
                "SELECT delivered FROM notifications WHERE id = ?", (notification_id,)
            )
            if kind is not Kind.EMERGENCY
            else None
        )
        delivered: dict[str, str] = json.loads(row["delivered"] or "{}") if row else {}
        delivered.pop("held", None)
        sends: list[Coroutine[Any, Any, Any]] = []
        by_app: list[Coroutine[Any, Any, Any]] = []
        designated = concerns.startswith("user:")
        safety = topic_type in SAFETY_TOPICS or notification_id in self._safety
        urgent = kind is Kind.EMERGENCY or safety or topic_type in SECURITY_TOPICS
        # About safety, and it can wait for this person's morning: the battery of a smoke
        # detector, or the question whether it is one (E3.2, E9.31).
        waits = safety and topic_type in ("knowledge", "maintenance")
        self._decay(local)
        self._settle(now)
        for person in recipients:
            if not designated and not self._wants(person, kind, safety, topic_type == "knowledge"):
                continue
            if kind is not Kind.EMERGENCY and self.hidden(person.user_id, topic, params, now):
                delivered[person.user_id] = "muted"  # put off or switched off (E10.40)
                continue
            quiet = in_quiet(person, local)
            if not designated and ((waits and quiet) or (not urgent and (sleeping or quiet))):
                # Quiet hours (E10.39): it comes when they end, if it still matters. A question
                # never goes to a phone at night.
                delivered[person.user_id] = "quiet"
                continue
            if kind is Kind.LEARNING and not designated and not safety:
                # A question has its own budget (E10.31); what does not fit waits in the
                # Logbook, where it can be answered.
                if not self.may_ask(person, topic, local):
                    delivered[person.user_id] = "wait"
                    continue
            elif not urgent and not designated:
                key = (person.user_id, local.date().isoformat())
                if self._sent_today.get(key, 0) >= self._budget(person):
                    delivered.setdefault(person.user_id, "held")  # in the bundle instead
                    continue
                if self._ignored.get((person.user_id, topic_type), 0) >= IGNORED_BEFORE_BUNDLING:
                    delivered.setdefault(person.user_id, "held")
                    continue  # learned: this person ignores these, they go to the daily bundle
                self._sent_today[key] = self._sent_today.get(key, 0) + 1
                self._pending[(person.user_id, notification_id)] = (topic_type, now)
            lang = self.languages.resolve(person.language)
            title = self.languages.text(lang, f"notify.title.{kind.value}", name=self.name_of(lang))
            skip = self.skipped(person.user_id, now)
            message = notice_text(self.languages, lang, text_key, params, skip)
            own = self._push.get(notification_id, {})
            signed = tuple(
                (
                    self.signer.sign(f"{notification_id}|{code}"),
                    own.get(f"label:{code}") or self.languages.text(lang, label),
                )
                for code, label in actions
            )
            links = self._links(notification_id, lang)
            data = self._data(notification_id, kind, topic, signed, links)
            urgent_one = kind is Kind.EMERGENCY
            number, push = None, self._phone_app(person, urgent_one)
            if self.chat is not None and (push or self.chat.uses(person.user_id)):
                camera = camera_key(self.signer, own)
                number = self._in_chat(person, kind, topic, message, actions, signed, links, camera)
            channel = "push" if person.notify_services else "app"
            if push is None or number is None:
                sends += self._by_ha(person, title, message, data)
            elif urgent_one:  # along both, at the same time (E11.60)
                sends += self._by_ha(person, title, message, data)
                push.alarm(number, title)
            elif person.notify_services and not self._app_can(notification_id, actions, links):
                sends += self._by_ha(person, title, message, data)
            else:
                channel = "sending"  # until Apple took it; HouseMind may stop before that
                by_app.append(
                    self._app_first(push, number, notification_id, person, title, message, data)
                )
            self.deliveries.append(Delivery(person.user_id, channel, title, message, signed))
            delivered[person.user_id] = channel
        people_done = {k: v for k, v in delivered.items() if k not in ("escalated", "bundle")}
        if people_done and all(v == "held" for v in people_done.values()):
            delivered["held"] = "yes"
        del self.deliveries[:-200]
        going = self._danger.get(topic)
        if going is not None:
            going.delivered = delivered
        await self._to_phones(sends)
        if going is not None:
            told = self._told(going.number, delivered, local)
            await within(told, STORE_WAIT_S, "keeping who got an emergency message")
        else:
            await self._told(notification_id, delivered, local)
        for work in by_app:  # after it is kept who got it: it may still have to go the other way
            assert self.chat is not None and self.chat.push is not None
            self.chat.push.soon(work)

    # -- the notices of the phone app (E11.65) ----------------------------------------------

    def _phone_app(self, person: Person, urgent: bool = False) -> PhonePush | None:
        """This person gets notices of the phone app itself, while it is closed too."""
        push = self.chat.push if self.chat is not None else None
        if push is None:
            return None
        if urgent:
            return push if push.alarms(person.user_id) else None
        return push if push.reaches(person.user_id, only=not person.notify_services) else None

    def _app_can(
        self,
        notification_id: int,
        actions: tuple[tuple[str, str], ...],
        links: tuple[tuple[str, str], ...],
    ) -> bool:
        """Everything this message offers works in the phone app too. A camera's image, or a
        button that opens a page of HouseMind or of Home Assistant, does not: that message comes
        through the Home Assistant app."""
        own = self._push.get(notification_id, {})
        return (
            not own.get("image")
            and not own.get("url")
            and not any(code in OPENS for code, _ in actions)
            and all(uri.startswith("tel:") for uri, _ in links)
        )

    def _by_ha(
        self, person: Person, title: str, message: str, data: dict[str, Any]
    ) -> list[Coroutine[Any, Any, Any]]:
        """To every phone of this person with the Home Assistant app."""
        return [self.ha.notify(s, title, message, data) for s in person.notify_services]

    async def _app_first(
        self,
        push: PhonePush,
        number: int,
        notification_id: int | None,
        person: Person,
        title: str,
        message: str,
        data: dict[str, Any],
    ) -> None:
        """Through the phone app, and through the Home Assistant app when that does not work –
        unless it is answered or solved by then (E10.32)."""
        other = bool(person.notify_services)
        # Something to read once has its own few words in a notice; anything else is told as it
        # is by then.
        text = message if notification_id is None else ""
        arrived = await push.notice(number, title, text, other=other)
        for wait in () if arrived or other else ONCE_MORE_S:  # there is no other way
            if not await push.pause(wait):
                break  # HouseMind stops
            if arrived := await push.notice(number, title, text):
                break
        if not arrived and not other:
            return  # it stays "on its way": the next start tells it
        if notification_id is not None:
            # First kept, then sent: from here on "it is over" takes it off that phone too.
            try:
                still_open = await self._reached(
                    notification_id, person.user_id, "app" if arrived else "push"
                )
            except Exception as why:  # a full disk is no reason to say nothing
                _LOGGER.warning("Which way a message went could not be kept: %s", why)
                still_open = 1
            if not still_open:
                return
        if not arrived:
            await self._to_phones(self._by_ha(person, title, message, data))

    async def _reached(self, notification_id: int, user_id: str, how: str) -> int:
        """How a message went to this person; what others got meanwhile stays."""
        return await self.db.execute(
            "UPDATE notifications SET delivered = json_set(delivered, ?, ?) "
            "WHERE id = ? AND resolved_at IS NULL",
            (f'$."{user_id}"', how, notification_id),
        )

    def _again(self, topic: str, user_id: str, title: str) -> bool:
        """The notice of an emergency once more, with its sound."""
        push = self.chat.push if self.chat is not None else None
        number = self.chat.about(topic, user_id) if self.chat is not None else None
        if push is None or number is None or not push.alarms(user_id):
            return False
        push.alarm(number, title)
        return True

    def _in_chat(
        self,
        person: Person,
        kind: Kind,
        topic: str,
        message: str,
        actions: tuple[tuple[str, str], ...],
        signed: tuple[tuple[str, str], ...],
        links: tuple[tuple[str, str], ...],
        camera: str = "",
    ) -> int:
        """The same message in the phone app, with the same buttons (E11.60) – not one that only
        opens a page of HouseMind: the app has none. Of an address only a telephone number."""
        assert self.chat is not None
        if (there := self.chat.about(topic, person.user_id)) is not None:
            self.chat.renew(topic, person.user_id, message, told=True, camera=camera)
            return there  # it was told before, and is still open: one message (B-720)
        here = [s for (code, _), s in zip(actions, signed, strict=True) if code not in OPENS]
        return self.chat.add(
            person.user_id,
            message,
            tone={Kind.EMERGENCY: "emergency", Kind.IMPORTANT: "important"}.get(kind, "normal"),
            buttons=[
                *(Button(action, label) for action, label in here),
                *(Button("", label, uri) for uri, label in links if uri.startswith("tel:")),
            ],
            tag=topic,
            camera=camera,
        )

    async def _told(self, notification_id: int, delivered: dict[str, str], local: datetime) -> None:
        """Who got it and how, kept."""
        if notification_id > 0:
            await self.db.execute(
                "UPDATE notifications SET delivered = ? WHERE id = ?",
                (json.dumps(delivered), notification_id),
            )
        await self._save(local)

    async def escalate(
        self, people: list[Person], now: datetime, local: datetime, sleeping: bool
    ) -> int:
        """Important notifications nobody reacted to in 15 minutes also go to admins (B-31).
        Not while the house sleeps: then they wait for the morning."""
        await self._close_late()
        if sleeping:
            return 0
        rows = await self.db.fetchall(
            "SELECT * FROM notifications WHERE kind = 'important' AND resolved_at IS NULL "
            "AND at < ? AND delivered NOT LIKE '%\"escalated\"%' AND concerns NOT LIKE 'user:%'",
            ((now - ESCALATE_AFTER).isoformat(),),
        )
        count = 0
        for row in rows:
            if str(row["topic"]).startswith(AT_HOME_TOPICS):
                continue  # whoever is away cannot open a window
            delivered_to = json.loads(row["delivered"] or "{}")
            admins = [
                p for p in people if p.is_admin and delivered_to.get(p.user_id, "held") == "held"
            ]
            if admins:
                await self._route(
                    int(row["id"]),
                    Kind.IMPORTANT,
                    str(row["topic"]),
                    str(row["text_key"]),
                    json.loads(row["params"]),
                    admins,
                    now,
                    local,
                    sleeping,
                    "admins",
                    (),
                )
                count += 1
            fresh = await self.db.fetchone(
                "SELECT delivered FROM notifications WHERE id = ?", (row["id"],)
            )
            delivered = json.loads(fresh["delivered"] or "{}") if fresh else {}
            delivered["escalated"] = "yes"
            await self.db.execute(
                "UPDATE notifications SET delivered = ? WHERE id = ?",
                (json.dumps(delivered), row["id"]),
            )
        return count

    async def deliver_held(
        self, people: list[Person], now: datetime, local: datetime, sleeping: bool = False
    ) -> int:
        """What waited for someone's quiet hours to end (E10.39): it goes out now – to whom
        it waited for, if it still matters. Not while the house sleeps."""
        if sleeping:
            return 0
        rows = await self.db.fetchall(
            "SELECT * FROM notifications WHERE kind IN ('important', 'learning') "
            "AND resolved_at IS NULL AND delivered LIKE '%\"quiet\"%'"
        )
        count = 0
        for row in rows:
            waited = {
                user_id
                for user_id, status in json.loads(row["delivered"] or "{}").items()
                if status == "quiet"
            }
            ready = {p.user_id for p in people if p.user_id in waited and not in_quiet(p, local)}
            if not ready:
                continue
            await self._route(
                int(row["id"]),
                Kind(str(row["kind"])),
                str(row["topic"]),
                str(row["text_key"]),
                json.loads(row["params"]),
                people,
                now,
                local,
                False,
                str(row["concerns"] or "home"),
                self._actions.get(int(row["id"]), ()),
                only=ready,
            )
            count += 1
        return count

    async def direct(
        self, person: Person, title_key: str, message: str, tag: str, sleeping: bool
    ) -> bool:
        """A message for one person only (the weekly report, E11.41) – info, so never at
        level Carefree, never while the house sleeps, and only if they want info."""
        if person.level < 2 or sleeping or not self._wants(person, Kind.INFO):
            return False
        lang = self.languages.resolve(person.language)
        title = self.languages.text(lang, title_key, name=self.name_of(lang))
        delivery = await self._told_once(person, title, message, message, tag)
        self.deliveries.append(delivery)
        return True

    async def _told_once(
        self, person: Person, title: str, message: str, whole: str, tag: str
    ) -> Delivery:
        """Something to read, without a question or an end: in the phone app too, where it stands
        among the rest (``whole``)."""
        number, push = None, self._phone_app(person)
        if self.chat is not None and (push or self.chat.uses(person.user_id)):
            number = self.chat.add(person.user_id, whole)
        data = {"tag": tag, "group": "housemind"}
        if push is not None and number is not None:
            push.soon(self._app_first(push, number, None, person, title, message, data))
            return Delivery(person.user_id, "app", title, message)
        await self._to_phones(self._by_ha(person, title, message, data))
        return Delivery(person.user_id, "push" if person.notify_services else "app", title, message)

    async def bundle(self, people: list[Person], local: datetime) -> list[Delivery]:
        """The day's bundle (B-30, E10.36): at most once a day per person, at their own time
        (19:00 unless chosen), never in their quiet hours, only if they want information,
        and only with what is for them: open information, and what was held back for them."""
        today = local.date().isoformat()
        due = [
            p
            for p in people
            if p.level >= 2
            and self._wants(p, Kind.INFO)  # level 1, or someone who switched information off
            and self._bundled.get(p.user_id) != today
            and local.time() >= bundle_time(p)
            and not in_quiet(p, local)
        ]
        if not due:
            return []
        rows = await self.db.fetchall(
            "SELECT * FROM notifications WHERE resolved_at IS NULL AND kind != 'emergency'"
        )
        out: list[Delivery] = []
        changed: dict[int, dict[str, str]] = {}
        bundled: list[tuple[int, str]] = []
        for person in due:
            mine = []
            for r in rows:
                concerns = str(r["concerns"] or "home")
                if concerns == "admins" and not person.is_admin:
                    continue
                if concerns.startswith("user:") and concerns[5:] != person.user_id:
                    continue
                if self.hidden(person.user_id, str(r["topic"]), json.loads(r["params"]), local):
                    continue  # put off or switched off (E10.40)
                status = changed.setdefault(int(r["id"]), json.loads(r["delivered"] or "{}"))
                waiting = status.get(person.user_id) == "held"
                info = (
                    str(r["kind"]) == "info"
                    and person.user_id not in status
                    and status.get("bundle") != "yes"  # bundled for everyone before (H20)
                )
                if waiting or info:
                    mine.append(r)
                    status[person.user_id] = "bundle"
                    bundled.append((int(r["id"]), person.user_id))
            self._bundled[person.user_id] = today
            if not mine:
                continue
            lang = self.languages.resolve(person.language)
            skip = self.skipped(person.user_id, local)
            lines = [
                notice_text(self.languages, lang, str(r["text_key"]), json.loads(r["params"]), skip)
                for r in mine
            ]
            title = self.languages.text(lang, "notify.title.info", name=self.name_of(lang))
            message = "\n".join(f"• {line}" for line in lines)
            delivery = await self._told_once(
                person, title, message, f"{title}\n{message}", "housemind-daily"
            )
            out.append(delivery)
            self.deliveries.append(delivery)
        for notification_id, user_id in bundled:
            await self._reached(notification_id, user_id, "bundle")
        await self._save(local)
        return out


def _pairs(raw: Any) -> dict[tuple[str, str], int]:
    """Counters saved as "person|what": number."""
    out: dict[tuple[str, str], int] = {}
    for key, value in (raw or {}).items():
        first, sep, second = str(key).partition("|")
        if sep and isinstance(value, int):
            out[(first, second)] = value
    return out


def _severity(kind: Kind) -> int:
    return {Kind.EMERGENCY: 3, Kind.IMPORTANT: 2, Kind.LEARNING: 1, Kind.INFO: 0}[kind]
