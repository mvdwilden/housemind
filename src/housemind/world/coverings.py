"""Curtains and shutters Home Assistant does not know the kind of (E3.2, E1.11).

Many integrations add a cover without saying what it is. HouseMind only watches such a cover,
for it could as well be a gate. So it asks once whether it is a curtain or a shutter. After a
yes it is one everywhere in HouseMind; nothing changes in Home Assistant.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import replace

from housemind.core.model import HouseModel
from housemind.knowledge.words import ends_with, has_word

WINDOW_CLASSES = frozenset({"curtain", "blind", "shade", "shutter"})
SAID_CLASS = "shade"  # goes up and down, or open and shut: like a blind or a curtain
AWNING_CLASS = "awning"  # a sunscreen outside: no curtain, it has a rule of its own (E6.5)
NOT_BY_ITSELF = frozenset({"garage", "outside"})  # there a cover is more often a door or a gate


def covering_doubts(
    model: HouseModel,
    words: Iterable[str],
    leave: Iterable[str],
    area_roles: Mapping[str, str],
    doors: Collection[str] = (),
) -> dict[str, bool]:
    """Covers without a kind, with the rules' own guess: a word for a curtain in the name, or
    a room where people live, makes it a covering – not when it is called a door (``doors``).
    ``leave``: what opens a door or a gate, and what an administrator excluded – never asked."""
    known, skip = list(words), set(leave)
    out: dict[str, bool] = {}
    for entity in model.entities.values():
        if entity.domain != "cover" or entity.device_class is not None:
            continue
        if entity.hidden or entity.disabled or entity.entity_category:
            continue
        if entity.entity_id in skip or entity.entity_id in model.groups:
            continue
        area = model.area_of(entity.entity_id)
        role = area_roles.get(area.id) if area is not None else None
        named = has_word(model.words_of(entity), known)
        if not named and area is None:
            continue  # nothing says what it is, nor where
        out[entity.entity_id] = named or (
            role not in NOT_BY_ITSELF and entity.entity_id not in doors
        )
    return out


def apply_awnings(
    model: HouseModel,
    words: Iterable[str],
    broad: Iterable[str],
    openers: Collection[str],
    shutters: Collection[str] = (),
    others: Collection[str] = (),
) -> None:
    """A sunscreen by its name is an awning, also when the integration calls every cover a
    curtain: a storm breaks it, so it goes by its own rule (E6.5, brain/shade.py).
    ``words`` say so whatever kind it has; ``broad`` ("screen", "zonwering") only when Home
    Assistant gives none. No question, and an earlier yes to "a curtain, shutter or sunscreen?"
    does not make it a curtain. What Home Assistant and its name both call a shutter
    (``shutters``) is one: "Rolluik luifel" hangs at the canopy. A "screen" for the projector
    (``others``) keeps out no sun."""
    strict, wide = list(words), list(broad)
    for entity_id, entity in list(model.entities.items()):
        if entity.domain != "cover" or entity_id in openers:
            continue
        kind = entity.device_class
        if kind is not None and kind not in WINDOW_CLASSES:
            continue
        name, listed = model.words_of(entity), wide if kind is None else strict
        if kind == "shutter" and has_word(name, shutters):
            continue
        if has_word(name, others) and not _called(name, strict):
            continue
        if _called(name, listed):
            model.entities[entity_id] = replace(entity, device_class=AWNING_CLASS)


def _called(name: str, words: Iterable[str]) -> bool:
    """Called so: a word anywhere at its start, or – with a ``*`` – also at the end of one."""
    listed = list(words)
    return has_word(name, [w.removeprefix("*") for w in listed]) or any(
        ends_with(name, w[1:]) for w in listed if w.startswith("*")
    )


def apply_coverings(model: HouseModel, decided: Mapping[str, bool], said: set[str]) -> set[str]:
    """Make what a person called a covering one, and what no longer is one a cover without a
    kind again. Returns which are one now because a person said so."""
    now = {
        e
        for e, yes in decided.items()
        if yes and e in model.entities and model.entities[e].device_class != AWNING_CLASS
    }
    for entity_id in said - now:
        entity = model.entities.get(entity_id)
        if entity is not None and entity.device_class == SAID_CLASS:
            model.entities[entity_id] = replace(entity, device_class=None)
    applied = set()
    for entity_id in now:
        entity = model.entities[entity_id]
        if entity.device_class is None:
            model.entities[entity_id] = entity = replace(entity, device_class=SAID_CLASS)
            applied.add(entity_id)
        elif entity_id in said:
            applied.add(entity_id)
    return applied
