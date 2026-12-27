"""The main tap of the house, when Home Assistant does not say that it is one (E9.7, E9.30, E3.2;
final audit, R3-P2-04).

- A valve without a kind that is called the main water tap or the gas tap, and nothing more,
  gets that kind in HouseMind: closing it is the only thing HouseMind ever does with it (E9.2),
  and "close" is closed at every valve. Nothing changes in Home Assistant.
- One called more than that ("Watertoevoer wasmachine", "Hoofdklep beregening") may be another
  tap, and one by a wider word ("Waterkraan") too: they get one question. So does a switch that is
  called the main tap, also shown as a valve: at most motors "off" is shut, at some it is open; a
  leak is no moment to find out.
- A gas tap behind a switch is left alone: a relay may give a spark, and the message says to shut
  it by hand.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import replace

from housemind.core.model import Entity, HouseModel
from housemind.knowledge.words import has_word, plain

WATER, GAS = "water", "gas"
WATER_TAP = "water_tap"  # the role of a switch that a person called the main water tap
GAS_WORDS = ("gas", "gaz", "gás", "gaas")  # by themselves: about gas in whatever language
_SHORT = 4  # "gas" and "hof" only as a whole word
_SHOWN_AS = "switch_as_x"  # a switch that Home Assistant shows as a valve
# What says nothing about which tap it is, in the languages HouseMind speaks.
_NEUTRAL = frozenset(
    plain(
        """water kraan klep hoofd afsluiter huis van het de main valve tap house the of mains
        wasser ventil hahn haupt haus das der die eau vanne robinet principal principale general
        generale maison le la l d du"""
    ).split()
)


def tap_kinds(
    model: HouseModel, words: Mapping[str, list[str]], given: Collection[str]
) -> dict[str, str]:
    """The valves without a kind whose name says which main tap they are, and nothing else.
    ``given``: which got one from HouseMind before."""
    found = {}
    for entity in model.entities.values():
        bare = entity.device_class is None or entity.entity_id in given
        if entity.domain == "valve" and bare and _usable(entity) and entity.platform != _SHOWN_AS:
            what = _which(model, entity, words)
            if what is not None and not _more(model, entity, words):
                found[entity.entity_id] = what
    return found


def tap_doubts(
    model: HouseModel,
    words: Mapping[str, list[str]],
    taps: Collection[str],
    leave: Collection[str],
    outside: Collection[str],
) -> dict[str, str]:
    """What may be a main tap, and which, to ask about: a switch in ``taps`` (its name says it is
    a tap), and a valve without a kind that is called one. Not a gas tap behind a switch, nor what
    hangs in the garden (``outside``: those rooms) or belongs to an appliance. ``words``: "any"
    word for a tap, "main", "gas" and "elsewhere"."""
    found = {}
    for entity in model.entities.values():
        switch = entity.domain == "switch" and entity.entity_id in taps
        valve = entity.domain == "valve" and entity.device_class is None
        if not (switch or valve) or not _usable(entity):
            continue
        if entity.entity_id in leave or entity.entity_id in model.groups:
            continue
        name = " ".join(_names(model, entity))
        what = _which(model, entity, words) or (GAS if _has(name, words["gas"]) else WATER)
        area = model.area_of(entity.entity_id)
        if (
            (valve and not _has(name, words["any"]) and not _has(name, words["main"]))
            or (what == GAS and (switch or entity.platform == _SHOWN_AS))
            or _has(name, words["elsewhere"])
            or (area is not None and area.id in outside)
        ):
            continue
        found[entity.entity_id] = what
    return dict(sorted(found.items()))


def _names(model: HouseModel, entity: Entity) -> list[str]:
    """Its own name and its device's, in plain words: "Main shut-off" is "main shut off"."""
    return [plain(n) for n in model.names_of(entity)[1:] if n]


def _has(text: str, words: Iterable[str]) -> bool:
    return has_word(text, [plain(w) for w in words], whole_up_to=_SHORT)


def _which(model: HouseModel, entity: Entity, words: Mapping[str, list[str]]) -> str | None:
    """Its own name goes before its device's: "Hoofdkraan water" on a "Gas- en watermeter"."""
    for name in _names(model, entity):
        if _has(name, words["gas"]):
            return GAS
        if _has(name, words["main"]):
            return WATER
    return None


def _more(model: HouseModel, entity: Entity, words: Mapping[str, list[str]]) -> bool:
    """Its names say more than that it is the main tap, and where it is: then it may be another
    one, such as the tap of the washing machine."""
    text = " ".join(_names(model, entity))
    known = sorted({plain(w) for key in ("main", "gas") for w in words[key]}, key=len, reverse=True)
    for word in known:
        text = re.sub(rf"\b{re.escape(word)}\b", " ", text)
    area = model.area_of(entity.entity_id)
    where = set(plain(area.name).split()) if area is not None else set()
    left = {w for w in text.split() if not w.isdigit()}
    return bool(left - _NEUTRAL - where)


def _usable(entity: Entity) -> bool:
    return not (entity.hidden or entity.disabled or entity.entity_category)


def apply_taps(
    model: HouseModel, kinds: Mapping[str, str], given: Mapping[str, str]
) -> dict[str, str]:
    """Give these valves their kind, and take it away again from what no longer has one. ``given``:
    which got one before. Returns the new ``given``."""
    for entity_id, what in given.items():
        entity = model.entities.get(entity_id)
        if entity is not None and kinds.get(entity_id) != what and entity.device_class == what:
            model.entities[entity_id] = replace(entity, device_class=None)
    applied = {}
    for entity_id, what in kinds.items():
        entity = model.entities.get(entity_id)
        if entity is None or entity.domain != "valve":
            continue
        if entity.device_class is None:
            model.entities[entity_id] = replace(entity, device_class=what)
            applied[entity_id] = what
        elif given.get(entity_id) == what:
            applied[entity_id] = what
    return applied
