"""A smoke, carbon monoxide, gas or leak detector Home Assistant does not know the kind of
(E9.7, E3.2; audit of 0.4.58, P2-27).

Through MQTT, a template or a simple integration a detector often comes in as a plain on/off
sensor, without a kind. HouseMind did nothing with it at a fire, and did not say so either. Now
its name is enough to ask: is this a smoke detector? After a yes it is one everywhere in
HouseMind; nothing changes in Home Assistant. Until then it does not count, and the question
says so.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace

from housemind.core.model import Entity, HouseModel
from housemind.knowledge.words import has_word

# Home Assistant's own kinds, each with its words in ``daily_words``. In this order: a gas leak
# is gas, not water.
WORDS = {
    "smoke": "detector_smoke",
    "carbon_monoxide": "detector_co",
    "gas": "detector_gas",
    "moisture": "detector_leak",
}
NOT_THE_ALARM = "detector_not"  # its battery, its test button, its connection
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


def kind_in_words(
    model: HouseModel, entity: Entity, words: Mapping[str, Iterable[str]]
) -> str | None:
    name = model.words_of(entity)
    if has_word(name, words.get(NOT_THE_ALARM, ()), SHORT):
        return None
    return next(
        (kind for kind, w in WORDS.items() if has_word(name, words.get(w, ()), SHORT)), None
    )


def apply_detectors(
    model: HouseModel, decided: Mapping[str, str], said: dict[str, str]
) -> dict[str, str]:
    """Give what a person called a detector its kind, and take it away again from what no longer
    is one. ``said``: which have one because of that. Returns the new ``said``."""
    for entity_id, what in said.items():
        entity = model.entities.get(entity_id)
        if entity is not None and decided.get(entity_id) != what and entity.device_class == what:
            model.entities[entity_id] = replace(entity, device_class=None)
    applied: dict[str, str] = {}
    for entity_id, what in decided.items():
        entity = model.entities.get(entity_id)
        if entity is None or what not in WORDS:
            continue
        if entity.device_class in NO_KIND:
            model.entities[entity_id] = replace(entity, device_class=what)
            applied[entity_id] = what
        elif said.get(entity_id) == what:
            applied[entity_id] = what
    return applied
