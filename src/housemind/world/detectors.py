"""A smoke, carbon monoxide, gas or leak detector Home Assistant does not know the kind of
(E9.7, E3.2; audit of 0.4.58, P2-27).

Through MQTT, a template or a simple integration a detector often comes in as a plain on/off
sensor, without a kind. HouseMind did nothing with it at a fire, and did not say so either. Now
its name is enough to ask: is this a smoke detector? After a yes it is one everywhere in
HouseMind; nothing changes in Home Assistant. Until then it does not count, and the question
says so.

The same for a sensor that sees people (R3-P2-19): without a kind, in such a house no light ever
went on. That one need not wait for an answer. A sensor called a motion sensor that goes on and
off again a few times is one: HouseMind sees that by itself.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace

from housemind.core.model import Entity, HouseModel
from housemind.knowledge.words import has_word, listed_in

# Home Assistant's own kinds, each with its words in ``daily_words``. In this order: a gas leak
# is gas, not water.
WORDS = {
    "smoke": "detector_smoke",
    "carbon_monoxide": "detector_co",
    "gas": "detector_gas",
    "moisture": "detector_leak",
}
NOT_THE_ALARM = "detector_not"  # its battery, its test button, its connection
# A sensor that sees people: presence first, for "presence" says more than "motion".
SENSES = {"occupancy": "senses_presence", "motion": "senses_motion"}
NOT_A_SENSE = "senses_not"  # "motion detection on", its battery, somebody's phone
NO_KIND = (None, "safety")  # "safety" says only that it is about something unsafe
SHORT = 3  # "co" and "lek" only as a whole word


def detector_doubts(
    model: HouseModel, words: Mapping[str, Iterable[str]], leave: Iterable[str]
) -> dict[str, str]:
    """On/off sensors without a kind whose name says what they are, one per device: which kind.
    ``words``: per name in ``WORDS`` and ``NOT_THE_ALARM``. ``leave``: what is never asked."""
    skip = set(leave)
    found: dict[str, tuple[Entity, str]] = {}
    for entity in model.entities.values():
        if entity.domain != "binary_sensor" or entity.device_class not in NO_KIND:
            continue
        if entity.hidden or entity.disabled or entity.entity_category or entity.entity_id in skip:
            continue
        what = kind_in_words(model, entity, words)
        if what is None:
            continue
        if entity.device_id is not None and any(
            other.device_class in WORDS and other.domain == "binary_sensor"
            for other in model.on_device(entity.device_id)
        ):
            continue  # the device has the alarm itself, with its kind: that one counts
        device = entity.device_id or entity.entity_id
        before = found.get(device)
        if before is None or len(entity.name) < len(before[0].name):
            found[device] = (entity, what)
    return {entity.entity_id: what for entity, what in found.values()}


def sense_doubts(
    model: HouseModel, words: Mapping[str, Iterable[str]], leave: Iterable[str]
) -> dict[str, str]:
    """On/off sensors in a room, without a kind, whose name says that they see people: which
    kind. Not of a camera, for what that sees counts in its own way (E9.20), and not on a device
    that has such a sensor with a kind."""
    skip = set(leave)
    found: dict[str, str] = {}
    for entity in model.entities.values():
        if entity.domain != "binary_sensor" or entity.device_class is not None:
            continue
        if entity.hidden or entity.disabled or entity.entity_category or entity.entity_id in skip:
            continue
        if model.area_of(entity.entity_id) is None:
            continue
        what = kind_in_words(model, entity, words, SENSES, NOT_A_SENSE)
        if what is None:
            continue
        beside = model.on_device(entity.device_id) if entity.device_id is not None else []
        if any(o.domain == "camera" or o.device_class in SENSES for o in beside):
            continue
        found[entity.entity_id] = what
    return found


def kind_in_words(
    model: HouseModel,
    entity: Entity,
    words: Mapping[str, Iterable[str]],
    kinds: Mapping[str, str] = WORDS,
    unless: str = NOT_THE_ALARM,
) -> str | None:
    name = model.words_of(entity)
    if listed_in(name, words.get(unless, ()), SHORT):
        return None
    return next(
        (kind for kind, w in kinds.items() if has_word(name, words.get(w, ()), SHORT)), None
    )


def apply_detectors(
    model: HouseModel,
    decided: Mapping[str, str],
    said: dict[str, str],
    kinds: Mapping[str, str] = WORDS,
) -> dict[str, str]:
    """Give what a person called a detector its kind, and take it away again from what no longer
    is one. ``said``: which have one because of that. Returns the new ``said``. ``kinds``: the
    same for the sensors that see people (``SENSES``)."""
    for entity_id, what in said.items():
        entity = model.entities.get(entity_id)
        if entity is not None and decided.get(entity_id) != what and entity.device_class == what:
            model.entities[entity_id] = replace(entity, device_class=None)
    applied: dict[str, str] = {}
    for entity_id, what in decided.items():
        entity = model.entities.get(entity_id)
        if entity is None or what not in kinds:
            continue
        if entity.device_class in NO_KIND:
            model.entities[entity_id] = replace(entity, device_class=what)
            applied[entity_id] = what
        elif said.get(entity_id) == what:
            applied[entity_id] = what
    return applied
