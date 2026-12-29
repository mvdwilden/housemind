"""The phone in Test het huis (E17.15, design 182.3): the message that would come in the situation
of Speel het na, on a drawn phone – the same words, buttons and people as for real – and, when
whoever tests asks for it, that message for real on their own phone, said to be a test.

What would be told comes from the same places as the real message: the emergency reactions, the
alarm, what is open while everyone is away, the question before a step on Voorstellen, and the
doorbell. Nothing here switches anything, and nobody but the tester ever gets something."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from housemind.brain import alarm_reaction, looking, security
from housemind.brain.notify import Kind, notice_text
from housemind.brain.pretend import ALARM, EMERGENCIES, RING, Room
from housemind.core.model import State
from housemind.safety.emergency import ALARMS, Emergency
from housemind.safety.gate import Decision, Outcome
from housemind.world.house_mode import HouseMode

if TYPE_CHECKING:
    from housemind.runtime import HouseMind
    from housemind.world.world import WorldState

SHOWN = 3  # under each other on the drawn phone, the most urgent first
TOPIC = "test_phone:"
TESTS = ("test_alarm:", TOPIC)  # every message that only says how it would be
ANSWER = "test_"  # a button under the real one: it only says that it was a test
SHOWN_S = 60  # like every test: over after a minute
ORDER = {Kind.EMERGENCY: 0, Kind.IMPORTANT: 1, Kind.LEARNING: 2, Kind.INFO: 3}
YES_NO = (("yes", "notify.answer.plan_yes"), ("no", "notify.answer.plan_no"))
DO_IT = (("do", "notify.answer.do"), ("not_now", "notify.answer.not_now"))


@dataclass(frozen=True, slots=True)
class Told:
    """One message as it would be."""

    kind: Kind
    text_key: str
    params: dict[str, Any]
    who: str  # everyone, home, room, quiet: a text of test.phone.who
    actions: tuple[tuple[str, str], ...] = ()
    links: dict[str, str] = field(default_factory=dict)  # as ``Router._links`` has them
    camera: str | None = None
    topic: str = ""  # under which somebody may have switched it off, or put it off (E10.40)


def told(
    hm: HouseMind,
    area_id: str,
    room: Room,
    chosen: Iterable[str],
    picture: WorldState,
    states: Mapping[str, State],
    decisions: Iterable[Decision],
) -> list[Told]:
    """What a phone would get in this situation, the most urgent first. ``decisions``: what the
    gate says to what HouseMind would do here."""
    chosen, decisions = set(chosen), list(decisions)
    if not hm.activated and not chosen & set(EMERGENCIES):
        return []  # "Nog niet actief": nothing of its own accord but emergencies (E13.4)
    emergency = next((k for k in EMERGENCIES if k in chosen), None)
    if emergency is not None:
        return [_emergency(hm, area_id, EMERGENCIES[emergency], decisions)]
    if ALARM in chosen:
        return _alarm(hm)
    found: list[Told] = []
    away = picture.mode in (HouseMode.AWAY, HouseMode.VACATION)
    if RING in chosen:
        found += _ring(hm, area_id, picture, away)
    if "away" in chosen:
        found += _left_open(hm, room, states)
        found += _arming(hm, "away", picture, states)
    if "sleep" in chosen:
        found += _arming(hm, "night", picture, states)
    if picture.mode is not HouseMode.SLEEP:  # a question never goes to a phone at night (E10.39)
        found += _questions(hm, decisions)
    return sorted(found, key=lambda t: ORDER[t.kind])[:SHOWN]


def _emergency(
    hm: HouseMind, area_id: str, emergency: Emergency, decisions: list[Decision]
) -> Told:
    if emergency in (Emergency.SMOKE, Emergency.CARBON_MONOXIDE) and hm.gate is not None:
        smoke, now = emergency is Emergency.SMOKE, hm.clock.now()
        extra = alarm_reaction.fire_requests(hm, smoke, "test", now)
        decisions = [*decisions, *map(hm.gate.evaluate, extra)]
    area = hm.model.areas[area_id].name
    params = {"area": area, "done": hm._done_text(emergency, decisions)}
    kind = Kind.IMPORTANT if emergency is Emergency.FROST else Kind.EMERGENCY
    links = alarm_reaction.links(hm, emergency.value) if emergency in ALARMS else {}
    who = "home" if emergency is Emergency.FROST else "everyone"
    return Told(kind, f"notify.emergency_{emergency.value}", params, who, (), links)


def _alarm(hm: HouseMind) -> list[Told]:
    found = security.test_alarm_told(hm)
    if found is None:
        return []
    params, links, camera = found
    key = "notify.alarm.triggered"
    return [Told(Kind.EMERGENCY, key, params, "everyone", (), links, camera)]


def _ring(hm: HouseMind, area_id: str, picture: WorldState, away: bool) -> list[Told]:
    bell = security.test_bell(hm, area_id)
    if bell is None:
        return []
    params = {"where": bell.where, "count": 1, "at": f"{picture.local:%H:%M}"}
    if away:
        key = "notify.camera.doorbell"
        one = Told(Kind.IMPORTANT, key, params, "everyone", camera=bell.camera, topic=bell.topic)
        return [one]
    return [Told(Kind.INFO, "phone.ring", params, "quiet", camera=bell.camera, topic=bell.topic)]


def _left_open(hm: HouseMind, room: Room, states: Mapping[str, State]) -> list[Told]:
    """A message for everything that is open to the outside: this room's first."""
    from housemind.runtime import LEFT_OPEN

    found = [
        entity_id
        for entity_id in sorted(hm.openings_out, key=lambda e: (e not in room.openings, e))
        if (state := states.get(entity_id)) is not None and state.state == "on"
    ]
    return [
        Told(
            Kind.IMPORTANT,
            "notify.open_when_away",
            {"device": hm.model.entities[entity_id].name},
            "everyone",
            topic=f"{LEFT_OPEN}{entity_id}",
        )
        for entity_id in found
        if entity_id in hm.model.entities
    ]


def _arming(
    hm: HouseMind, moment: str, picture: WorldState, states: Mapping[str, State]
) -> list[Told]:
    found = security.test_arm_told(hm, moment, picture, dict(states))
    if found is None:
        return []
    key, params, asks = found
    who = "everyone" if moment == "away" else "home"
    return [Told(Kind.IMPORTANT, key, params, who, YES_NO if asks else ())]


def _questions(hm: HouseMind, decisions: list[Decision]) -> list[Told]:
    """On Voorstellen HouseMind asks first (B-16)."""
    if hm.explainer is None:
        return []
    out = []
    for decision in decisions:
        if decision.outcome is not Outcome.PROPOSED:
            continue
        words = {c: hm.explainer.question(c, decision) for c in hm.languages.languages}
        question = {"question": {"lang": words}}
        out.append(Told(Kind.LEARNING, "notify.proposal", question, "room", DO_IT))
    return out


# -- on the screen -----------------------------------------------------------------------------


def view(hm: HouseMind, lang: str, found: list[Told], user_id: str | None) -> dict[str, Any]:
    """The drawn phone: every message as this person would read it – not what they switched off,
    or put off with Later (E10.40)."""
    t = hm.languages.text
    found, off = wanted(hm, found, user_id), bool(found)
    name = hm.vesta_name(lang)
    messages = [
        {
            "tone": one.kind.value,
            "title": t(lang, f"test.phone.tone.{one.kind.value}"),
            "text": notice_text(hm.languages, lang, one.text_key, one.params),
            "buttons": [label for _, label in _labels(hm, lang, one)],
            "camera": one.camera is not None,
            "who": t(lang, f"test.phone.who.{one.who}"),
        }
        for one in found
    ]
    open_ = f"{TOPIC}{user_id}" in hm._raised
    return {
        "name": name,
        "messages": messages,
        "none": None
        if messages
        else t(lang, "test.phone.switched_off" if off else "test.phone.none"),
        "send": bool(messages) and _reaches(hm, user_id),
        "why": t(lang, "test.phone.no_phone") if messages and not _reaches(hm, user_id) else None,
        "sent": t(lang, "test.phone.sent") if open_ else None,
    }


def wanted(hm: HouseMind, found: list[Told], user_id: str | None) -> list[Told]:
    if hm.router is None:
        return found
    now = hm.clock.now()
    return [
        one
        for one in found
        if one.kind is Kind.EMERGENCY
        or not one.topic
        or not hm.router.hidden(user_id, one.topic, {}, now)
    ]


def _labels(hm: HouseMind, lang: str, one: Told) -> list[tuple[str, str]]:
    """The buttons under it, in this language: its own, and the ones that open something."""
    t = hm.languages.text
    out = [(code, t(lang, key)) for code, key in one.actions]
    for key in sorted(one.links):
        text_key, _, uri = one.links[key].partition("|")
        call = uri.removeprefix("tel:") if uri.startswith("tel:") else ""
        out.append((key, t(lang, text_key, number=call)))
    return out


def _reaches(hm: HouseMind, user_id: str | None) -> bool:
    person = hm._person(user_id)
    return person is not None and (bool(person.notify_services) or hm.chat.uses(person.user_id))


# -- for real, to whoever tests ------------------------------------------------------------------


async def send(hm: HouseMind, found: list[Told], user_id: str | None) -> str | None:
    """'Stuur naar mijn telefoon' (B-757): the first message, the way a real one goes, to this
    person only. It says that it is a test, its buttons do nothing – also not the one that would
    call the emergency number –, and it is over after a minute. Returns why not, as a text key."""
    person, found = hm._person(user_id), wanted(hm, found, user_id)
    if not found:
        return "test.phone.gone"
    if person is None or hm.world is None or hm.router is None or not _reaches(hm, user_id):
        return "test.phone.no_phone"
    if not hm.activated:
        return "test.phone.not_active"
    one, topic = found[0], f"{TOPIC}{person.user_id}"
    lang = hm.languages.resolve(person.language)
    now = hm.clock.now()
    labels = _labels(hm, lang, one)[:4]
    push = {f"label:{ANSWER}{n}": label for n, (_, label) in enumerate(labels)}
    camera = one.camera
    if camera is not None and not any(
        c.entity_id == camera for c in looking.may_see(hm, person.is_admin)
    ):
        camera = None  # inside while somebody is home: a test shows no more than for real
    if camera is not None:
        push |= {"image": f"/api/camera_proxy/{camera}", "url": f"entityId:{camera}"}
    text = notice_text(hm.languages, lang, one.text_key, one.params)
    if one.text_key in ("phone.ring", "notify.camera.doorbell"):
        security.test_ring(hm, person.user_id, str(one.params["where"]), camera)
    await hm._resolve(topic)  # once more: the one before goes
    await hm._raise(
        Kind.IMPORTANT,
        topic,
        "test.phone.message",
        {"text": text},
        hm.world.look(now),
        f"user:{person.user_id}",
        tuple((f"{ANSWER}{n}", "test.phone.button") for n in range(len(labels))),
        push=push,
        to=[person],
    )
    await hm._notify()
    until = hm.security.told_test[person.user_id] = now + timedelta(seconds=SHOWN_S)
    hm._beside(_gone(hm, topic, person.user_id, until), "test-phone-message")
    return None


async def _gone(hm: HouseMind, topic: str, user_id: str, until: datetime) -> None:
    """Over after a minute – unless it was sent once more: that one has a minute of its own."""
    while hm.clock.now() < until:
        await hm.clock.sleep(max(0.0, (until - hm.clock.now()).total_seconds()))
    if hm.security.told_test.get(user_id) == until:
        del hm.security.told_test[user_id]
        await hm._resolve(topic)
        await hm._notify()


async def stop(hm: HouseMind) -> None:
    """A real emergency: no test stays beside it (E17.12)."""
    hm.security.rung_test.clear()
    hm.security.told_test.clear()
    for topic in [t for t in hm._raised if t.startswith(TESTS)]:
        await hm._resolve(topic)


async def answered(hm: HouseMind, topic: str) -> None:
    """A button under it: nothing happens, and it is over."""
    await hm._resolve(topic)
    await hm._notify()
