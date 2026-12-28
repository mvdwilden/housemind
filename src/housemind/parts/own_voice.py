"""Where Vesta's Gemini voice meets the house (E10.50, E10.51, E10.53, chapter 164).

``ai/voice.py`` talks to Google. Here is the rest: HouseMind's own speech entity in Home
Assistant, through which every speaker, voice satellite and screen gets that voice; the
ordinary voice beside it, for whenever Google's is not there; and the warnings that are
recorded beforehand, so an emergency never waits for the internet.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Iterable
from itertools import combinations
from typing import TYPE_CHECKING, Any

from housemind.ai.voice import Speaker, VoiceUnavailable, sentences
from housemind.brain import alarm_reaction, security, setting_up
from housemind.brain.notify import Kind
from housemind.ha.adapter import Voice
from housemind.safety.emergency import ALARMS, Emergency, EmergencyEvent
from housemind.safety.gate import ActionRequest

if TYPE_CHECKING:
    from housemind.runtime import HouseMind
    from housemind.world.world import WorldState

_LOGGER = logging.getLogger(__name__)

ENGINE_SETTING, BEFORE_SETTING = "voice_engine", "voice_before"
SPOKEN = {"en": "en-US", "nl": "nl-NL", "de": "de-DE", "fr": "fr-FR"}
TO_HA = 40  # voices of a language Home Assistant shows
LOCKS_TOGETHER = 3  # up to this many locks, every combination of locked doors is recorded
TROUBLES = ("key", "free")
# The one question about talking freely, to a house that had the voice before it could (E15.12).
TALK_TOPIC, TALK_SETTING = "voice_talk", "gemini_talk_asked"
# And the one about first names, after that one: never two at a time.
NAMES_TOPIC, NAMES_SETTING = "voice_names", "gemini_names_asked"


# -- which voice -----------------------------------------------------------------------------


def engine(hm: HouseMind) -> str | None:
    """HouseMind's own speech entity in Home Assistant. It is there once HA runs the newest
    integration and the voice is on."""
    return next(
        (
            e.entity_id
            for e in hm.model.entities.values()
            if e.domain == "tts" and e.platform == "housemind" and not e.disabled
        ),
        None,
    )


def ready(hm: HouseMind) -> bool:
    """Is that speech entity really there now: not while Home Assistant is still starting, or
    when it runs without the integration."""
    mine = engine(hm)
    state = hm.world.states.get(mine) if mine is not None and hm.world is not None else None
    return state is not None and state.state != "unavailable"


def is_own(hm: HouseMind, name: str | None) -> bool:
    """Is this HouseMind's own speech entity – also just after it went away?"""
    if not name:
        return False
    entity = hm.model.entities.get(name)
    if entity is not None:
        return entity.domain == "tts" and entity.platform == "housemind"
    return name == hm.own_engine


def locales(hm: HouseMind, language: str | None) -> list[str]:
    """How Google may write this language, the house's own country first."""
    lang = hm.languages.resolve(language or hm._language()).split("-")[0].lower()
    country = hm.config.country if hm.config else None
    wanted = [
        f"{lang}-{country}" if country else "",
        SPOKEN.get(lang, ""),
        f"{lang}-{lang.upper()}",
    ]
    return list(dict.fromkeys(w for w in wanted if w))


def voice(hm: HouseMind, language: str | None) -> Voice | None:
    """Vesta's Gemini voice in this language, when she has one."""
    if not hm.gemini.on or (mine := engine(hm)) is None:
        return None
    speaker = hm.gemini.speaker(locales(hm, language))
    return Voice(mine, speaker.locale, speaker.id, own=True) if speaker is not None else None


def spoken_languages(hm: HouseMind) -> list[str]:
    """The language of the house, and of everyone who lives in it."""
    all_ = [hm._language(), *(hm.languages.resolve(p.language) for p in hm._people)]
    return list(dict.fromkeys(code.split("-")[0].lower() for code in all_))


async def refresh(hm: HouseMind) -> None:
    """Something changed – the voice, the language, the engines in Home Assistant: which voice
    she has now, which one steps in, and her own Assist pipeline with it."""
    before = hm.speech.voice
    hm.speech.ordinary = await hm.ordinary_voice(None)
    hm.speech.voice = await hm.voice_for(None)
    if hm.speech.voice != before:
        hm._speech_checked = None  # where her voice goes is looked up again (20.19)
    own = engine(hm)
    if own is not None and own != hm.own_engine:
        hm.own_engine = own
        await hm.db.set_setting(ENGINE_SETTING, own)
    if hm.gemini.on:
        hm.voice_reserve = {
            speaker.locale: await _reserve(hm, lang)
            for lang in spoken_languages(hm)
            if (speaker := hm.gemini.speaker(locales(hm, lang))) is not None
        }
    else:
        hm.voice_reserve = {}
    await _pipeline_follows(hm)


async def _pipeline_follows(hm: HouseMind) -> None:
    """Her own Assist pipeline speaks with this voice too, and no longer once it is off."""
    mine = (await hm._integration_record()).get("pipeline")
    if not mine or (hm.own_engine is None and not hm.gemini.on):
        return
    pipeline = next((p for p in await hm.ha.assist_pipelines() if p.get("id") == mine), None)
    if pipeline is None:
        return
    now, wanted = str(pipeline.get("tts_engine") or ""), hm.speech.voice
    if wanted is not None and wanted.own:
        same = (now, pipeline.get("tts_voice")) == (wanted.engine, wanted.voice)
    else:
        same = not is_own(hm, now)
    if not same:
        await setting_up.refresh_pipeline(hm)


async def _reserve(hm: HouseMind, language: str) -> list[dict[str, Any]]:
    """What speaks when Google's voice does not: her ordinary voice, then an engine that works
    in the house itself, then any other (E10.53)."""
    ordinary = await hm.ordinary_voice(language)
    found = [ordinary] if ordinary is not None else []
    others = [
        e
        for e in await hm.ha.tts_engines(language)
        if not is_own(hm, e) and (ordinary is None or e != ordinary.engine)
    ]
    places = hm.speech_engines

    def far(name: str) -> bool:
        entity = hm.model.entities.get(name)
        said = f"{name} {entity.platform if entity is not None else ''}"
        return setting_up.engine_place(said, places) != "local"

    for name in sorted(others, key=lambda e: (far(e), e))[:2]:
        if (other := await hm.voice_of(name, language)) is not None:
            found.append(other)
    return [
        {"engine": v.engine, "language": v.language, "voice": v.voice} for v in found if v.engine
    ]


# -- on and off -------------------------------------------------------------------------------


async def turned_on(hm: HouseMind, user_id: str | None) -> None:
    """The administrator said yes: her ordinary voice is remembered, to come back to."""
    before = await hm.vesta_voice()
    await hm.gemini.consent(user_id, True)
    if before is not None and not is_own(hm, before.engine):
        await hm.db.set_setting(
            BEFORE_SETTING,
            {"engine": before.engine, "language": before.language, "voice": before.voice},
        )
    await look(hm)


async def answer_talk(hm: HouseMind, user_id: str | None, yes: bool) -> None:
    """The administrator's yes or no: may someone's voice go to Google in a conversation."""
    await talk_asked(hm)
    if hm.gemini.on:
        await hm.gemini.allow_talk(user_id, yes)


async def talk_asked(hm: HouseMind) -> None:
    """Answered, or chosen in Huisinstellingen: it is not asked again."""
    await hm.db.set_setting(TALK_SETTING, True)
    await hm._resolve(TALK_TOPIC)


async def _ask_talk(hm: HouseMind, snapshot: WorldState) -> None:
    """The yes to reading aloud says nothing about someone's own voice: that is asked once."""
    if hm.gemini.config.talk or TALK_TOPIC in hm._raised or await hm.db.get_setting(TALK_SETTING):
        return
    await hm._raise(
        Kind.IMPORTANT,
        TALK_TOPIC,
        "notify.voice_talk",
        {},
        snapshot,
        concerns="admins",
        actions=(("yes", "notify.answer.yes"), ("no", "notify.answer.no")),
    )


async def answer_names(hm: HouseMind, user_id: str | None, yes: bool) -> None:
    """The administrator's yes or no: may a first name go to Google in what she says aloud."""
    await names_asked(hm)
    if hm.gemini.on:
        await hm.gemini.allow_names(user_id, yes)
        await look(hm)  # a warning with a name in it can be recorded now


async def names_asked(hm: HouseMind) -> None:
    await hm.db.set_setting(NAMES_SETTING, True)
    await hm._resolve(NAMES_TOPIC)


async def _ask_names(hm: HouseMind, snapshot: WorldState) -> None:
    """She says "someone" where a name belongs, for in sound it cannot be put back (E15.12):
    may first names go along? Asked once."""
    if hm.gemini.config.names or TALK_TOPIC in hm._raised or NAMES_TOPIC in hm._raised:
        return
    if await hm.db.get_setting(NAMES_SETTING) or not hm.ai.labels.people:
        return
    await hm._raise(
        Kind.IMPORTANT,
        NAMES_TOPIC,
        "notify.voice_names",
        {},
        snapshot,
        concerns="admins",
        actions=(("yes", "notify.answer.yes"), ("no", "notify.answer.no")),
    )


async def look(hm: HouseMind) -> None:
    """Every quarter of an hour, and when something was chosen: the voices Google has (once a
    week), and the warnings for an emergency recorded as the house is now."""
    if not hm.gemini.on:
        await refresh(hm)
        return
    for language in spoken_languages(hm):
        with contextlib.suppress(VoiceUnavailable):
            await hm.gemini.look(locales(hm, language))
    await refresh(hm)
    hm.gemini.record(warnings(hm), hm._language())


async def notices(hm: HouseMind, snapshot: WorldState) -> None:
    """To the administrators: the month's amount is nearly or quite used up (E12.22), or
    Google refuses the key. Told once; gone when it is solved."""
    trouble = hm.gemini.trouble if hm.gemini.on else None
    for reason in TROUBLES:
        topic = f"voice_{reason}"
        if trouble == reason and topic not in hm._raised:
            await hm._raise(
                Kind.IMPORTANT,
                topic,
                f"notify.voice_{reason}",
                {},
                snapshot,
                concerns="admins",
            )
        elif trouble != reason and topic in hm._raised:
            await hm._resolve(topic)
    if not hm.gemini.on:
        for topic in (TALK_TOPIC, NAMES_TOPIC):
            if topic in hm._raised:
                await hm._resolve(topic)
        return
    await _ask_talk(hm, snapshot)
    await _ask_names(hm, snapshot)
    state, _, _ = await hm.gemini.budget_state()
    topic = f"voice_budget_{state}:{snapshot.local:%Y-%m}"
    if state in ("warn", "empty") and topic not in hm._raised:
        await hm._raise(
            Kind.IMPORTANT,
            topic,
            f"notify.voice_budget_{state}",
            {},
            snapshot,
            concerns="admins",
        )


async def status(hm: HouseMind) -> str:
    """Why she speaks as she does now, for Huisinstellingen: "on", or what is still needed."""
    state = await hm.gemini.status()
    if state == "on" and engine(hm) is None:
        if hm.bridge_state_word() != "ok":
            return "link"
        return "soon" if hm.bridge_speaks else "restart"  # it asks every twenty seconds
    return state


# -- to Home Assistant ------------------------------------------------------------------------


def names(hm: HouseMind, speakers: Iterable[Speaker], lang: str) -> list[dict[str, str]]:
    """The voices as a person reads them: a number, and what kind of voice it is."""
    t = hm.languages.text
    out = []
    for number, speaker in enumerate(speakers, start=1):
        kind = [
            t(lang, f"ui.settings.gemini.{word}")
            for word in (speaker.gender, speaker.pitch)
            if word in ("female", "male", "high", "medium", "low")
        ]
        name = t(lang, "ui.settings.gemini.voice_name", number=number, kind=", ".join(kind))
        out.append({"id": speaker.id, "name": name if kind else name.split(" (")[0]})
    return out


def for_ha(hm: HouseMind) -> dict[str, Any] | None:
    """What HouseMind's speech entity in Home Assistant needs to know; None: no entity."""
    if not hm.gemini.on:
        return None
    lang = hm._language()
    mine = hm.gemini.speaker(locales(hm, lang))
    if mine is None:
        return None
    voices = {}
    for language in spoken_languages(hm):
        speaker = hm.gemini.speaker(locales(hm, language))
        if speaker is not None:
            every = hm.gemini.speakers.get(speaker.locale, [])
            voices[speaker.locale] = names(hm, every, lang)[:TO_HA]
    return {
        "name": hm.vesta_name(lang),
        "language": mine.locale,
        "voice": mine.id,
        "voices": voices,
        "reserve": hm.voice_reserve,
    }


# -- the warnings, recorded beforehand (E10.53) -------------------------------------------------


def _lamps(hm: HouseMind, requests: Iterable[ActionRequest]) -> tuple[int, int]:
    """How many lamps would go on, and how many are out of reach, as the warning counts them."""
    assert hm.world is not None
    lamps = {
        lamp
        for r in requests
        if r.action in ("light.turn_on", "switch.turn_on")
        for lamp in hm.model.groups.get(r.entity_id) or (r.entity_id,)
    }
    away = {
        lamp
        for lamp in lamps
        if (state := hm.world.states.get(lamp)) is not None and state.state == "unavailable"
    }
    return len(lamps) - len(away), len(away)


def warnings(hm: HouseMind) -> set[str]:
    """Every sentence an emergency in this house can need: per detector and room what is
    measured, what HouseMind then does, and the warning that is said again."""
    if hm.emergencies is None or hm.world is None:
        return set()
    lang, t = hm._language(), hm.languages.text
    out: set[str] = set()
    formal = [bool(p.preferences.get("address") == "u") for p in hm._people]
    for polite in {all(formal) and bool(formal), False}:
        for line in hm.vesta_phrases.variants(lang, "emergency", polite):
            out.update(sentences(line.replace("{text}", "").strip()))
    lamps: set[tuple[int, int]] = set()

    def done(key: str, **facts: Any) -> None:
        out.update(sentences(t(lang, f"notify.{key}", **facts)))

    for sensor in sorted(hm.model.entities):
        kind = hm.emergencies.emergency_for(sensor)
        if kind is None or kind is Emergency.FROST:
            continue
        area = hm.model.area_of(sensor)
        if area is not None and hm.emergencies.area_roles.get(area.id) == "outside":
            continue
        event = EmergencyEvent(kind, sensor, area.id if area else None)
        place = hm._place_name(event)
        done(f"emergency_{kind.value}", area=place, done="")
        requests = hm.emergencies.requests_for(kind, sensor, event.area_id, hm.world.states)
        if kind in (Emergency.SMOKE, Emergency.CARBON_MONOXIDE):
            lamps.add(_lamps(hm, requests))
            where = hm.languages.render(lang, place)
            out.add(t(lang, f"say.{kind.value}_again", where=where, area=where))
        elif kind is Emergency.GAS:
            done("done.gas_valve")
            done("todo.gas_valve")
        else:
            done("done.water_valve")
            done("todo.water_valve")
    fire = any(hm.emergencies.emergency_for(e) in ALARMS for e in hm.model.entities)
    for word, room in security.hears_alarms(hm):
        fire = True
        done(f"heard_{word}", area=room, done="")
        out.add(t(lang, f"say.{word}_again", area=room))
    if fire:
        if hm.security.fire_covers:
            done("done.fire_covers")
        if any(e.startswith("climate.") for e in hm.model.entities):
            done("done.air_off")
        for names_ in _locks(hm):
            done("done.locked", names=", ".join(names_))
    now = hm.clock.now()
    for alarm in sorted(e for e in hm.model.entities if e.startswith("alarm_control_panel.")):
        entity = hm.model.entities[alarm]
        if entity.disabled or entity.hidden:
            continue
        done("alarm.triggered", name=security._name(hm, alarm), done="")
        done("done.alarm_covers")
        lamps.add(_lamps(hm, security._alarm_requests(hm, f"alarm:{alarm}", now, alarm)))
        out.add(t(lang, "say.alarm_again_house"))
        for room in alarm_reaction.rooms_to_name(hm):
            out.add(t(lang, "say.alarm_again", where=room, area=room))
    for on, away in lamps:
        for count in {on, on + away} - {0}:
            done("done.lights", count=count)
        if away:
            done("done.lights_missing", count=away)
    return {s for line in out for s in sentences(line)}


def _locks(hm: HouseMind) -> list[tuple[str, ...]]:
    """The names of the locks as the warning puts them together: every combination in a house
    with a few, else each on its own and all of them."""
    every = tuple(
        entity.name or entity_id
        for entity_id, entity in sorted(hm.model.entities.items())
        if entity.domain == "lock"
        and not (entity.hidden or entity.disabled or entity.entity_category)
    )
    if len(every) <= LOCKS_TOGETHER:
        return [c for n in range(1, len(every) + 1) for c in combinations(every, n)]
    return [*((name,) for name in every), every]


async def load(hm: HouseMind) -> None:
    await hm.gemini.load()
    own = await hm.db.get_setting(ENGINE_SETTING)
    hm.own_engine = own if isinstance(own, str) else None
