"""What the house does with its household appliances (E10.57 – E10.59, E11.63, E11.64, design
173): it passes on what they say, shows them as one appliance each, and knows them when somebody
asks. What they do and say is worked out in ``brain/appliances.py``."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any

from housemind.ai.privacy import LABEL
from housemind.brain import icons
from housemind.brain.appliances import COOKING, TOPICS, Appliance, Appliances, load_book, words_of
from housemind.brain.notify import Kind, in_quiet
from housemind.world.house_mode import HouseMode

if TYPE_CHECKING:
    from housemind.runtime import HouseMind
    from housemind.world.world import WorldState

_LOGGER = logging.getLogger(__name__)
PART = "household"
# What stands for "it works" when somebody asks whether it is on (E10.59).
ON = frozenset({"running", "paused", "waiting", "on", "help"})
OFF = frozenset({"off", "finished"})


def load(hm: HouseMind) -> Appliances:
    """At the start: which there are, and what runs already."""
    assert hm.world is not None
    own = (hm.languages.resolve(hm.config.language if hm.config else None), "en")
    found = Appliances(hm.model, load_book(hm.paths.knowledge), words_of(hm.languages, own))
    found.start(hm.world.states, hm.clock.now())
    return found


async def look(hm: HouseMind, snapshot: WorldState) -> None:
    """Every round: what got old, and what there is to say."""
    if hm.appliances is not None:
        asleep = snapshot.mode is HouseMode.SLEEP or any(
            in_quiet(p, snapshot.local) for p in hm._people if p.home
        )
        hm.appliances.round(snapshot.now, asleep)
        await tell(hm, snapshot)


async def tell(hm: HouseMind, snapshot: WorldState) -> None:
    """What there is to say goes out; what is over goes away, on every phone too (E10.57)."""
    if hm.appliances is None or hm.world is None:
        return
    found = hm.appliances.open(hm.world.states, snapshot.now) if PART in hm.experimental else {}
    for topic in hm._tracked(*TOPICS):
        if topic not in found:
            await hm._resolve(topic)
    away = snapshot.mode in (HouseMode.AWAY, HouseMode.VACATION)
    for topic, (appliance, key) in found.items():
        if topic in hm._raised:
            continue
        signal = hm.appliances.book.signals[key]
        if away and signal.group != "now" and not signal.away:
            continue  # nobody can fill it up from there: once somebody is home
        await hm._raise(
            # That it is ready while nobody is home is no reason to buzz: in the overview.
            Kind.INFO if away and signal.group == "now" else Kind.IMPORTANT,
            topic,
            f"notify.house.appliance_{hm.appliances.word(appliance, key, hm.world.states)}",
            {"device": appliance.name},
            snapshot,
        )


def said_by_them(hm: HouseMind) -> set[str]:
    """The entities whose message comes from here, so that maintenance does not say it too."""
    if hm.appliances is None or PART not in hm.experimental:
        return set()
    every = hm.appliances.all.values()
    return {e for a in every for entities in a.signals.values() for e in entities}


# -- in words ----------------------------------------------------------------------------------


def _clock(hm: HouseMind, at: datetime) -> str:
    assert hm.world is not None
    return at.astimezone(hm.world.tz).strftime("%H:%M")


def status(hm: HouseMind, lang: str, appliance: Appliance) -> str:
    """ "bezig, klaar om 22:15 · zout bijna op" (E11.63)."""
    assert hm.appliances is not None and hm.world is not None
    now = hm.appliances.now(appliance, hm.world.states, hm.clock.now())
    t = hm.languages.text
    said = t(lang, f"appliance.state.{now.state}")
    if now.until is not None:
        said = t(lang, "appliance.state.until", state=said, time=_clock(hm, now.until))
    asks = [
        t(lang, f"appliance.signal.{hm.appliances.word(appliance, k, hm.world.states)}")
        for k in now.asks
        if k != now.state
    ]
    return " · ".join([said, *asks])


def in_room(hm: HouseMind, lang: str, area_id: str) -> list[dict[str, Any]]:
    """The appliances of a room for its window: each one line (E11.63)."""
    if hm.appliances is None:
        return []
    return [
        {"id": a.key, "name": a.name, "icon": _icon(hm, a), "status": status(hm, lang, a)}
        for a in sorted(hm.appliances.all.values(), key=lambda a: a.name.lower())
        if a.area_id == area_id
    ]


def _icon(hm: HouseMind, a: Appliance) -> str:
    return str(icons.APPLIANCES.get(a.kind, "device"))


def view(hm: HouseMind, lang: str, admin: bool) -> list[dict[str, Any]]:
    """Every appliance for the tile Huishouden: its room, what it does now, which messages it
    gives, and what Home Assistant could tell but keeps off (E11.64)."""
    if hm.appliances is None:
        return []
    t = hm.languages.text
    out = []
    for a in sorted(hm.appliances.all.values(), key=lambda a: a.name.lower()):
        tells = [t(lang, f"appliance.signal.{k}") for k in hm.appliances.tells(a)]
        could = [t(lang, f"appliance.signal.{k}") for k in a.could]
        area = hm.model.areas.get(a.area_id or "")
        out.append(
            {
                "id": a.key,
                "name": a.name,
                "icon": _icon(hm, a),
                "room": area.name if area is not None else "",
                "status": status(hm, lang, a),
                "tells": t(lang, "ui.appliances.tells", list=", ".join(tells))
                if tells
                else t(lang, "ui.appliances.nothing"),
                "away": t(lang, "ui.appliances.away_oven") if a.kind in COOKING else "",
                "could": t(lang, "ui.appliances.could", list=", ".join(could)) if could else "",
                "mayTurnOn": bool(could) and admin,
            }
        )
    return out


async def turn_on_what_it_could(hm: HouseMind, key: str) -> bool:
    """ "Zet aan" (B-652): what the integration itself left off comes on in Home Assistant – only
    entities that are a message of this appliance, never what a person switched off."""
    appliance = hm.appliances.all.get(key) if hm.appliances is not None else None
    if appliance is None or not appliance.could:
        return False
    done = []
    for entity_id in [e for entities in appliance.could.values() for e in entities]:
        entity = hm.model.entities.get(entity_id)
        if entity is None or not entity.off_by_integration:
            continue
        result = await hm.ha.set_entity_enabled(entity_id, True)
        if not result.ok:
            _LOGGER.warning("Could not switch %s on in Home Assistant: %s", entity_id, result.error)
        done.append(result.ok)
    return bool(done) and all(done)


# -- what an AI gets of what a question names (E10.59, B-649) -----------------------------------


def named_facts(hm: HouseMind, question: str) -> dict[str, dict[str, Any]]:
    """Of everything a question names by its label: that it is there, what it is, its room and
    how it is – also when it is off, or no device HouseMind works. Without this an AI took an
    oven it was told nothing about for an oven the house does not have (27-12-2026)."""
    assert hm.world is not None
    labels = hm.ai.labels
    out: dict[str, dict[str, Any]] = {}
    for label in LABEL.findall(labels.pseudonymise(question)):
        entity_id = labels.entity_id(label)
        entity = hm.model.entities.get(entity_id or "")
        if entity is None or label in out:
            continue
        facts: dict[str, Any] = {"exists": True}
        area = hm.model.area_of(entity.entity_id)
        if (room := labels.area(area.id if area else None)) is not None:
            facts["room"] = room
        appliance = hm.appliances.of(entity.entity_id) if hm.appliances is not None else None
        if appliance is not None and hm.appliances is not None:
            now = hm.appliances.now(appliance, hm.world.states, hm.clock.now())
            facts |= {"what": appliance.kind, "state": now.state}
            if now.until is not None:
                facts["ready_at"] = _clock(hm, now.until)
            if now.asks:
                facts["asks_for"] = list(now.asks)
        else:
            function = hm.world.functions.get(entity.entity_id)
            facts["what"] = (
                function if function and function != "unknown" else entity.device_class
            ) or entity.domain
            state = hm.world.states.get(entity.entity_id)
            if state is not None:
                facts["state"] = hm.screen_seen(entity.entity_id, state).state
        out[label] = facts
    return out
