"""Names and order in Home Assistant (E14.3): which names, rooms, labels and categories could be
clearer, and what HouseMind would make of them. Only looking: what an administrator ticks is
changed by ``parts/naming.py``.

The rule for a name: say what it is, Home Assistant adds the room. A house that puts the room in
front of its names ("Keuken - Lamp") keeps its own way; then only the exceptions are named.

Everything comes from what any Home Assistant says: the kind of a device, its room, the names its
rooms have, and what most things in this house do. Nothing here knows one house.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Container, Iterable, Mapping
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Any

from housemind.brain.names import Lexicon
from housemind.core.model import Entity, HouseModel
from housemind.knowledge.labels import LabelHints, hint
from housemind.knowledge.naming import NamingWords
from housemind.knowledge.words import fold, plain

KINDS = ("room", "name", "label", "category")
SCOPES = ("automation", "script", "scene")
NEW = "new:"  # a label or category that is not there yet: "new:<group>"
KEEP, SHORT = "keep", "short"  # the room stays in the names, or goes out of them

# What people use, main parts first: what a device is called by.
MAIN = (
    "assist_satellite",
    "light",
    "cover",
    "climate",
    "lock",
    "camera",
    "vacuum",
    "lawn_mower",
    "media_player",
    "fan",
    "valve",
    "water_heater",
    "humidifier",
    "siren",
    "alarm_control_panel",
    "switch",
    "binary_sensor",
    "sensor",
    "remote",
    "event",
)
# What joins a room's rules: said with a proposal for a room, and a move is never ticked
# beforehand.
OPERABLE = frozenset(
    {"light", "switch", "cover", "climate", "fan", "media_player", "humidifier", "water_heater"}
)
# What belongs in a room: the rest (a meter, the inverter, the network) may well have none.
_IN_A_ROOM = OPERABLE | {"lock", "vacuum", "camera", "siren", "valve"}
_ROOM_CLASSES = frozenset(
    {
        "motion",
        "occupancy",
        "presence",
        "door",
        "window",
        "opening",
        "garage_door",
        "smoke",
        "moisture",
        "temperature",
        "humidity",
        "illuminance",
        "carbon_dioxide",
    }
)
# Between two rooms, or looking from one into the other: its name may say another room.
_BETWEEN_CLASSES = frozenset({"door", "window", "opening", "garage_door", "garage", "gate"})
_BETWEEN = frozenset({"lock", "camera"})
# Kinds whose ordinary word says what it is; a switch or a sensor can be anything.
_VAGUE = frozenset({"switch", "sensor", "binary_sensor", "media_player", "cover", "remote"})
_ROOM_AIR = frozenset({"temperature", "humidity", "pressure", "atmospheric_pressure", "battery"})
# No device of the house: a phone, or HouseMind and Home Assistant themselves.
_NOT_A_THING = frozenset({"mobile_app", "hassio", "housemind", "backup", "hacs"})
# An entity without a device that is a thing of its own (a lamp group, a template lamp).
_LOOSE = frozenset({"light", "cover", "climate", "fan", "lock", "media_player", "switch"})

LONGEST = 60  # a name a person would still read
SAME_KIND = 5  # this many of a kind say how the house does it
MOST = 0.85  # … when this share of them does
IN_FRONT = 1 / 3  # this share of the names with the room in front: the house's own way
CATEGORY_FROM = 5  # without categories of its own: only with this many automations
FEEDS = 3  # this many switches in one room called after another: a meter cupboard

_EDGES = " \t-–—:|/_,.·#"
_TOKEN = re.compile(r"[^\s,;()\[\]|+&]+")
_POSTCODE = re.compile(r"\b\d{4}\s?([A-Z]{2})(?:\s?\d{1,4}[a-zA-Z]?)?\b")
_POSTCODE_UK = re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s\d[A-Z]{2}\b")
_HEX = re.compile(r"^(?:0x)?[0-9a-f]{6,}$", re.IGNORECASE)
_ADDRESS = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$|^(?:[0-9a-f]{2}[:-]){3,}[0-9a-f]{2}$", re.I)
_NUMBERED = re.compile(r"^([^\W\d_]{3,})[-.]?\d{1,2}$")  # "Lamp12", "Zone-3"
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_VOWEL = re.compile(r"[aeiouyàâäáãåéèêëíìîïóòôöõúùûüœæ]", re.I)


@dataclass(frozen=True, slots=True)
class Thing:
    """Something in the house that has a name: a device, or an entity without one."""

    target: str  # the device id or the entity id
    on: str  # device, entity
    name: str
    area_id: str | None
    main: Entity
    parts: tuple[Entity, ...]
    by_person: bool = False
    brand: str = ""
    model: str = ""


@dataclass(frozen=True, slots=True)
class Configured:
    """An automation, script or scene: what it is about and what it aims at."""

    entity_id: str
    scope: str
    name: str
    parts: tuple[str, ...] = ()  # parts of the house, from what it does
    aims: tuple[str, ...] = ()  # "area:…", "floor:…", "label:…": everything in it at once
    ai_part: str | None = None  # what an AI said it is about, when HouseMind cannot tell


@dataclass(frozen=True, slots=True)
class Proposal:
    key: str  # naming_<kind>:<target>
    kind: str  # room, name, label, category
    target: str
    on: str  # device, entity
    name: str  # what it is called now
    area_id: str | None
    entity_id: str  # what it is, for its icon
    to: str = ""  # the new name, or the id of the room, label or category; "": a person chooses
    why: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    ticked: bool = False
    ai: bool = False
    helps: bool = False  # HouseMind itself gets wiser from it
    joins: bool = False  # it will join the rules of its new room
    warns: tuple[str, ...] = ()  # automations that steer the whole room or label


@dataclass(slots=True)
class House:
    """What the rules need to know of one house."""

    model: HouseModel
    lexicon: Lexicon | None
    ordinary: Callable[[str], bool]  # a word some language knows as a thing or a place
    hints: LabelHints
    words: NamingWords
    language: str = "en"
    person: Callable[[str], bool] = lambda _word: False  # the name of someone who lives here
    style: str | None = None  # what an administrator chose; None: as the house does it
    roles: Mapping[str, str] = field(default_factory=dict)  # what hangs on a switch
    sure: frozenset[str] = frozenset()  # the roles HouseMind is sure of
    configured: tuple[Configured, ...] = ()
    names: Mapping[str, str] = field(default_factory=dict)  # what an AI would call a thing
    all_lamps: str = ""  # the words for a group of lamps, in the language of the house
    lamps: str = ""


@dataclass(frozen=True, slots=True)
class Style:
    """How this house names its things: with the room in front, and what stands in between."""

    keep: bool
    separator: str = " - "
    capital: bool = True  # "Keuken - Lamp", or "Keuken lamp"

    def behind(self, room: str, what: str) -> str:
        if self.capital:
            what = _capital(what)
        elif not what[1:2].isupper():  # not "TV"
            what = what[:1].lower() + what[1:]
        return f"{room}{self.separator}{what}"


# -- what there is ---------------------------------------------------------------------------


def things(model: HouseModel) -> list[Thing]:
    """What may get a clearer name: not what an administrator left alone."""
    return [t for t in everything(model) if not _left_alone(model, t)]


def _left_alone(model: HouseModel, thing: Thing) -> bool:
    return thing.main.entity_id in model.left_alone or thing.main.entity_id in model.held


def everything(model: HouseModel) -> list[Thing]:
    """The real devices of the house, and the entities without a device that stand alone, also
    what is left alone: it says how this house names its things. Not a program or add-on, or a
    phone."""
    out: list[Thing] = []
    for device in model.devices.values():
        if device.service or device.disabled:
            continue
        parts = tuple(e for e in model.on_device(device.id) if _primary(e))
        main = _main(parts)
        if main is None or any(e.platform in _NOT_A_THING for e in parts):
            continue
        area = model.area_of(main.entity_id)
        out.append(
            Thing(
                device.id,
                "device",
                device.name,
                device.area_id or (area.id if area else None),
                main,
                parts,
                device.named_by_person,
                device.manufacturer or "",
                device.model or "",
            )
        )
    for entity in model.entities.values():
        if entity.device_id or entity.domain not in _LOOSE or not _primary(entity):
            continue
        if not entity.unique_id:
            continue
        area = model.area_of(entity.entity_id)
        out.append(
            Thing(
                entity.entity_id,
                "entity",
                entity.name,
                area.id if area else None,
                entity,
                (entity,),
                entity.named_by_person,
            )
        )
    return sorted(out, key=lambda t: (t.name.casefold(), t.target))


def _primary(entity: Entity) -> bool:
    return not (entity.disabled or entity.hidden or entity.entity_category)


def _main(parts: Iterable[Entity]) -> Entity | None:
    by_domain: dict[str, Entity] = {}
    for entity in parts:
        by_domain.setdefault(entity.domain, entity)
    return next((by_domain[d] for d in MAIN if d in by_domain), None)


# -- rooms in names ---------------------------------------------------------------------------


def rooms_said(model: HouseModel, name: str) -> dict[str, tuple[int, int]]:
    """The rooms whose whole name is in this name, with where: {room: (from, to)}. A room
    inside a longer one ("Hal" in "Hal boven") does not count."""
    found: dict[str, tuple[int, int]] = {}
    for area in model.areas.values():
        for said in (area.name, *area.aliases):
            words = plain(said).split()
            if sum(len(w) for w in words) < 3:
                continue
            span = _span(name, said)
            if span is not None:
                held = found.get(area.id)
                if held is None or span[1] - span[0] > held[1] - held[0]:
                    found[area.id] = span
    return {
        area_id: span
        for area_id, span in found.items()
        if not any(
            other != span and other[0] <= span[0] and span[1] <= other[1]
            for other in found.values()
        )
    }


def _span(name: str, room: str) -> tuple[int, int] | None:
    match = _room_pattern(room).search(name)
    return match.span() if match and match.group() else None


@lru_cache(maxsize=1024)  # every name of the house is held against every room
def _room_pattern(room: str) -> re.Pattern[str]:
    words = [re.escape(w) for w in re.split(r"[\s_\-]+", room.strip()) if w]
    return re.compile(
        r"(?<![^\W_])" + r"[\s_\-]+".join(words) + r"(?![^\W_])" if words else "(?!)",
        re.IGNORECASE,
    )


def short_for(model: HouseModel, token: str, words: NamingWords) -> str | None:
    """The one room a word in capitals is short for: "WKR" → Woonkamer. Its letters are in the
    room's name in the same order, with the same first and last one."""
    if len(token) < 3 or not (token.isalpha() and token.isupper()):
        return None
    low = fold(token)
    if low in words.not_short:
        return None
    found = []
    for area in model.areas.values():
        room = plain(area.name).replace(" ", "")
        if len(room) <= len(low) or room[0] != low[0] or room[-1] != low[-1]:
            continue
        letters = iter(room)
        if all(letter in letters for letter in low):
            found.append(area.id)
    return found[0] if len(found) == 1 else None


# -- how this house names its things ------------------------------------------------------------


def style_of(house: House) -> Style:
    """The room in front of the names when an administrator wants it so, or when the house does
    it already: most of the names with a room in them have it in front, and it is no exception.
    Every name counts, also of what is left alone: lamps in a group often are."""
    front, elsewhere, total = 0, 0, 0
    between: Counter[str] = Counter()
    capitals = 0
    for thing in everything(house.model):
        area = house.model.areas.get(thing.area_id or "")
        if area is None:
            continue
        total += 1
        span = _span(thing.name, area.name)
        if span is None or plain(thing.name) == plain(area.name):
            continue
        if span[0] == 0:
            front += 1
            gap = re.match(r"[\W_]*", thing.name[span[1] :])
            between[gap.group() if gap and gap.group() else " "] += 1
            capitals += thing.name[gap.end() + span[1] if gap else span[1] :][:1].isupper()
        else:
            elsewhere += 1
    separator = between.most_common(1)[0][0] if between else " - "
    capital = capitals * 2 >= front
    if house.style in (KEEP, SHORT):
        return Style(house.style == KEEP, separator, capital)
    keep = front >= SAME_KIND and front > elsewhere and front >= total * IN_FRONT
    return Style(keep, separator, capital)


# -- finding ------------------------------------------------------------------------------------


def find(house: House) -> list[Proposal]:
    """Everything that could be clearer, what helps HouseMind itself first."""
    found = things(house.model)
    style = style_of(house)
    feeds = _feeds(house)
    out = [
        *_rooms(house, found, feeds),
        *_names(house, found, style),
        *_labels(house, found, feeds),
        *_categories(house),
    ]
    return sorted(out, key=lambda p: (not p.helps, KINDS.index(p.kind), not p.ticked))


# What guards the house never goes to an AI.
_PRIVATE = frozenset({"camera", "lock", "alarm_control_panel", "siren"})
_PLAIN_NAME = re.compile(r"[^\W\d_]{2,}(?:[ '’-][^\W\d_]+)*")


def for_an_ai(house: House, left: Container[str] = ()) -> list[Thing]:
    """The things with a technical name HouseMind has no word for: an AI may say what they are.
    Not what an administrator left as it is."""
    found = things(house.model)
    style = style_of(house)
    return [
        thing
        for thing in found
        if f"naming_name:{thing.target}" not in left
        and thing.target not in house.names
        and not any(e.domain in _PRIVATE for e in thing.parts)
        and (better := _better(house, thing, style)) is not None
        and better[0] is None
    ]


def said_by_ai(house: House, thing: Thing, said: str) -> str | None:
    """What an AI calls it, when that is a plain name: a few ordinary words, not a make, a type
    or a room."""
    name = " ".join(said.split())
    if not 2 < len(name) <= 30 or not _PLAIN_NAME.fullmatch(name) or name.casefold() == "unknown":
        return None
    maker = set(plain(f"{thing.brand or ''} {thing.model or ''}").split())
    if maker & set(plain(name).split()) or rooms_said(house.model, name):
        return None
    if plain(name) == plain(thing.name):
        return None  # it is called that already
    return _capital(name)


def _proposal(kind: str, thing: Thing, **more: Any) -> Proposal:
    return Proposal(
        key=f"naming_{kind}:{thing.target}",
        kind=kind,
        target=thing.target,
        on=thing.on,
        name=thing.name,
        area_id=thing.area_id,
        entity_id=thing.main.entity_id,
        **more,
    )


# -- the room --


def _rooms(house: House, found: list[Thing], feeds: Container[str]) -> list[Proposal]:
    out: list[Proposal] = []
    for thing in found:
        proposal = _room(house, thing, thing.target in feeds)
        if proposal is not None:
            out.append(proposal)
    return out


def _feeds(house: House) -> frozenset[str]:
    """The switches of a meter cupboard: each gives a part of the house its power. They are called
    after what they feed, hang together in one room, and stay there. Such a room has several
    switches that are called after another one. A switch HouseMind knows to be a lamp is none."""
    elsewhere: dict[str, list[bool]] = {}  # per room: whether its switches name another one
    away: list[Thing] = []
    for thing in everything(house.model):
        if thing.main.domain != "switch" or not thing.area_id:
            continue
        said = _said_rooms(house, thing.name)
        if thing.area_id in said:
            continue
        elsewhere.setdefault(thing.area_id, []).append(bool(said))
        away.append(thing)
    return frozenset(
        thing.target
        for thing in away
        if sum(elsewhere[thing.area_id or ""]) >= FEEDS and not _is_lamp(house, thing)
    )


def _is_lamp(house: House, thing: Thing) -> bool:
    entity_id = thing.main.entity_id
    return house.roles.get(entity_id) == "light" and entity_id in house.sure


def _room(house: House, thing: Thing, feeds: bool) -> Proposal | None:
    model = house.model
    if not any(_room_matters(e) for e in thing.parts):
        return None
    is_group = thing.main.entity_id in model.groups
    here = _registry_room(model, thing)
    if here is None:
        if is_group:  # where its lamps are; over several rooms it has no room at all
            own = model.group_area.get(thing.main.entity_id)
            if own is None:
                return None
            return _to_room(house, thing, None, own, "group")
        said = _said_rooms(house, thing.name)
        if len(said) == 1:
            return _to_room(house, thing, None, next(iter(said)), "no_room")
        return _proposal("room", thing, why="no_room_choose", helps=True, joins=_joins(thing))
    if feeds or is_group or thing.main.area_id is not None:
        return None  # a fuse group hangs where it hangs; a person gave this part its own room
    if thing.main.domain in _BETWEEN or thing.main.device_class in _BETWEEN_CLASSES:
        return None  # a door, a window, a lock or a camera: it stands between two rooms
    said = _said_rooms(house, thing.name)
    if here in said or len(said) != 1:
        return None
    return _to_room(house, thing, here, next(iter(said)), "other_room")


def _registry_room(model: HouseModel, thing: Thing) -> str | None:
    """Where Home Assistant says it is: itself, or through its device."""
    device = model.devices.get(thing.target) if thing.on == "device" else None
    area_id = thing.main.area_id or (device.area_id if device else None)
    return area_id if area_id in model.areas else None


def _said_rooms(house: House, name: str) -> set[str]:
    said = set(rooms_said(house.model, name))
    for token in _TOKEN.findall(name):
        short = short_for(house.model, token, house.words)
        if short is not None:
            said.add(short)
    return said


def _room_matters(entity: Entity) -> bool:
    return entity.domain in _IN_A_ROOM or (
        entity.domain in ("binary_sensor", "sensor") and entity.device_class in _ROOM_CLASSES
    )


def _joins(thing: Thing) -> bool:
    """HouseMind can operate it, so in its new room it joins the rules of that room."""
    return any(e.domain in OPERABLE for e in thing.parts)


def _to_room(house: House, thing: Thing, here: str | None, there: str, why: str) -> Proposal:
    joins = _joins(thing)
    warns = room_warnings(house, here, there)
    return _proposal(
        "room",
        thing,
        to=there,
        why=why,
        params={"room": house.model.areas[there].name},
        ticked=not warns and not (joins and here is not None),
        helps=True,
        joins=joins,
        warns=warns,
    )


def room_warnings(house: House, here: str | None, there: str) -> tuple[str, ...]:
    """The automations that steer the whole room or floor it goes to or comes from."""
    aims: set[str] = set()
    for area_id in (here, there):
        area = house.model.areas.get(area_id or "")
        if area is None:
            continue
        aims |= {f"area:{area.id}", f"area:{plain(area.name)}"}
        if area.floor_id:
            floor = house.model.floors.get(area.floor_id)
            aims |= {f"floor:{area.floor_id}"}
            if floor is not None:
                aims.add(f"floor:{plain(floor.name)}")
    return tuple(c.name for c in house.configured if aims & set(c.aims))


# -- the name --


def _names(house: House, found: list[Thing], style: Style) -> list[Proposal]:
    """The names that could be clearer. No two things in one room end up with the same name."""
    taken: dict[str, set[str]] = {}
    for thing in everything(house.model):
        if _left_alone(house.model, thing):  # it keeps its name
            taken.setdefault(thing.area_id or "", set()).add(thing.name.casefold())
    given: dict[tuple[str, str], Thing] = {}
    renamed: list[tuple[Thing, str | None, str, dict[str, Any], bool]] = []
    for thing in found:
        better = _better(house, thing, style)
        if better is None:
            taken.setdefault(thing.area_id or "", set()).add(thing.name.casefold())
        else:
            renamed.append((thing, *better))
    out: list[Proposal] = []
    for thing, name, why, params, sure in renamed:
        ai = False
        if name is None and thing.target in house.names:  # only an AI has a word for it
            name, ai = _in_style(house, thing, style, house.names[thing.target]), True
        if name is None and why == "made_up":
            taken.setdefault(thing.area_id or "", set()).add(thing.name.casefold())
            continue
        why = "technical" if why == "made_up" else why
        if name is not None:
            names = taken.setdefault(thing.area_id or "", set())
            twin = given.get((thing.area_id or "", name.casefold()))
            if twin is None or not _one_and_the_same(twin, thing):
                name = _unique(name, names)
            names.add(name.casefold())
            given.setdefault((thing.area_id or "", name.casefold()), thing)
            if name.casefold() == thing.name.casefold():
                continue
        out.append(
            _proposal(
                "name",
                thing,
                to=name or "",
                why=why,
                params=params,
                ticked=name is not None and not ai and sure,
                ai=ai,
                helps=why in ("technical", "short"),
            )
        )
    return out + _twice(house, found, {p.target for p in out}, taken)


def _twice(
    house: House, found: list[Thing], done: set[str], taken: dict[str, set[str]]
) -> list[Proposal]:
    """The same name twice in one room, for the same kind of thing: the later ones get a number.
    One television that three integrations see is one television."""
    same: dict[tuple[str, str, str, str], list[Thing]] = {}
    for thing in found:
        if thing.target in done:
            continue
        key = (thing.area_id or "", plain(thing.name), thing.main.domain, thing.main.platform or "")
        same.setdefault(key, []).append(thing)
    out: list[Proposal] = []
    for (area_id, _name, _domain, _platform), twins in same.items():
        for thing in sorted(twins, key=lambda t: t.main.entity_id)[1:]:
            names = taken.setdefault(area_id, set())
            name = _unique(thing.name, names)
            names.add(name.casefold())
            out.append(_proposal("name", thing, to=name, why="twice", ticked=True))
    return out


def _one_and_the_same(one: Thing, other: Thing) -> bool:
    """Two integrations that see one television: the same name, and not the same kind."""
    return plain(one.name) == plain(other.name) and (one.main.domain, one.main.platform) != (
        other.main.domain,
        other.main.platform,
    )


def _unique(name: str, taken: set[str]) -> str:
    """ "Lamp" → "Lamp 2", and "Lamp 2" → "Lamp 3"."""
    if name.casefold() not in taken:
        return name
    numbered = re.fullmatch(r"(.*\D) (\d{1,2})", name)
    base, number = (numbered[1], int(numbered[2])) if numbered else (name, 1)
    while (found := f"{base} {number + 1}").casefold() in taken:
        number += 1
    return found


def _better(
    house: House, thing: Thing, style: Style
) -> tuple[str | None, str, dict[str, Any], bool] | None:
    """(new name, why, words for the why, sure) for a name that could be clearer, else None. The
    new name is None when HouseMind has no word for it: an AI or a person says it."""
    model, name = house.model, thing.name
    area = model.areas.get(thing.area_id or "")
    if area is not None and plain(name) == plain(area.name):
        word = _kind_word(house, thing)
        new = _in_style(house, thing, style, word) if word else None
        return new, "as_room", {"room": area.name}, True
    text, why = name, ""
    params: dict[str, Any] = {}
    stripped = _without_postcode(text, house.words)
    if stripped != text:
        text, why = stripped, "postcode"
    technical = _technical(house, thing, text)
    sure = True
    if technical:
        left = _left_over(house, thing, text, technical)
        if not left:
            word = _kind_word(house, thing)
            new = _in_style(house, thing, style, word) if word else None
            return new, "technical", {}, not thing.by_person
        text, why = left, why or "technical"
    elif not why and _made_up(house, thing, text):
        return None, "made_up", {}, False
    text, short = _spelled_out(house, text)
    if short:
        why, params = why or "short", params or short
    return _finish(house, thing, style, text, why, params, sure)


def _finish(
    house: House,
    thing: Thing,
    style: Style,
    text: str,
    why: str,
    params: dict[str, Any],
    sure: bool,
) -> tuple[str | None, str, dict[str, Any], bool] | None:
    """The room in the name as this house does it, for a name with something to change – or
    with only that to change."""
    area = house.model.areas.get(thing.area_id or "")
    span = _span(text, area.name) if area is not None else None
    if span is not None and area is not None:
        front = span[0] == 0
        if (style.keep and not front) or not style.keep:
            why, params = why or "style", params or {"room": area.name}
        if why:
            rest = _without(text, span, house)
            if not re.search(r"[^\W\d_]{2,}", rest):  # only the room and perhaps a number left
                word = _kind_word(house, thing)
                if word is None:
                    return None if why == "style" else (None, why, params, sure)
                rest = f"{word} {rest}".strip()
            elif not style.keep and _only_which(house, rest):
                # "links boven" → "Lamp links boven"; without a word for it, the room says more
                word = _kind_word(house, thing)
                rest = f"{word} {_small(house, rest)}" if word else text
            text = style.behind(area.name, rest) if style.keep else rest
    elif why and style.keep and area is not None:
        text = _behind_a_room(house, text.strip(_EDGES), area.name, style)
    if not why:
        return None
    new = _capital(" ".join(text.split()).strip(_EDGES))[:LONGEST].strip()
    if not new or new.casefold() == thing.name.casefold():
        return None
    return new, why, params, sure


def _only_which(house: House, text: str) -> bool:
    """Only which one it is ("links boven"), whose ("Anna") or where ("Keuken"), not what."""
    for start, end in sorted(rooms_said(house.model, text).values(), reverse=True):
        text = f"{text[:start]} {text[end:]}"
    where = _where(house)
    return all(
        not plain(word) or word.isdigit() or plain(word) in where or house.person(word)
        for word in (token.strip(_EDGES) for token in _TOKEN.findall(text))
    )


def _where(house: House) -> Container[str]:
    return house.lexicon.sides | house.lexicon.alone if house.lexicon is not None else ()


def _small(house: House, text: str) -> str:
    """ "Links Boven" → "links boven": behind what it is. A name of someone keeps its capital."""
    where = _where(house)
    return " ".join(w.lower() if plain(w) in where else w for w in text.split())


def _behind_a_room(house: House, text: str, room: str, style: Style) -> str:
    """The room in front as this house writes it: its own, or the one the name begins with."""
    said = rooms_said(house.model, text)
    if not said:
        return style.behind(room, text)
    area_id, span = min(said.items(), key=lambda found: found[1])
    rest = text[span[1] :].strip(_EDGES)
    fillers = house.lexicon.fillers if house.lexicon is not None else frozenset()
    if span[0] or not rest or rest.split()[0].lower() in fillers:
        return text
    return style.behind(house.model.areas[area_id].name, rest)


def _in_style(house: House, thing: Thing, style: Style, word: str) -> str:
    area = house.model.areas.get(thing.area_id or "")
    if style.keep and area is not None:
        return style.behind(area.name, word)
    return _capital(word)


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _without(text: str, span: tuple[int, int], house: House) -> str:
    """A name without the room in it, and without the small words that came with the room."""
    small = house.words.joining.get(house.language.split("-")[0], set())
    words = text[: span[0]].rstrip(_EDGES).split()
    while words and words[-1].lower() in small:
        words.pop()
    before = " ".join(words)
    tail = re.sub(r"^['’]s\b", "", text[span[1] :])
    after = tail.lstrip(_EDGES)
    apart = before and after and tail[: len(tail) - len(after)].strip()
    return (f"{before} - {after}" if apart else f"{before} {after}").strip(_EDGES)


def _without_postcode(text: str, words: NamingWords) -> str:
    def gone(match: re.Match[str]) -> str:
        return match.group() if match.group(1).lower() in words.units else " "

    out = _POSTCODE_UK.sub(" ", _POSTCODE.sub(gone, text))
    if out == text:
        return text
    return re.sub(r"\s{2,}", " ", out).strip(_EDGES) or text


def _technical(house: House, thing: Thing, text: str) -> set[str]:
    """The words of a name that are a type number, a code or an address; the whole name when an
    integration made it up."""
    if "_" in text and " " not in text.strip():
        return {text}
    return {t for t in _TOKEN.findall(text) if _is_code(house, t)}


def _made_up(house: House, thing: Thing, text: str) -> bool:
    """One small word no language knows ("vebus", "settings"): perhaps an integration made it
    up. It may as well be a word HouseMind does not know, so only an AI tells which."""
    return not thing.by_person and text.isalpha() and text.islower() and not house.ordinary(text)


def _is_code(house: House, token: str) -> bool:
    word = token.strip(_EDGES + "'’\"")
    if len(word) < 5:
        return False
    letters, digits = sum(c.isalpha() for c in word), sum(c.isdigit() for c in word)
    if _ADDRESS.match(word) or (digits >= 6 and not letters):
        return True
    if not letters or not digits:
        return False
    if _HEX.match(word) and digits >= 2:
        return True
    if digits < 2 or _YEAR.fullmatch(re.sub(r"\D+", " ", word).strip()):
        return False
    numbered = _NUMBERED.match(word)
    if numbered is None:
        return True
    stem = numbered.group(1)  # "Lamp12" is a lamp; "ESP32" and "SLZB-06" are types
    return not (house.ordinary(stem) or (not stem.isupper() and bool(_VOWEL.search(stem))))


def _says_something(house: House, tokens: Iterable[str]) -> bool:
    return any(house.ordinary(t) for t in tokens)


def _left_over(house: House, thing: Thing, text: str, technical: set[str]) -> str:
    """What a technical name still says without its codes and its brand; "" when that is
    nothing anyone would understand."""
    brands = set(plain(thing.brand).split())
    kept = [t for t in text.split() if t not in technical and plain(t) not in brands and plain(t)]
    kept = [t for t in kept if not any(code in t for code in technical)]
    while kept and not plain(kept[-1]):
        kept.pop()
    if not _says_something(house, [t.strip(_EDGES) for t in kept]):
        return ""
    return " ".join(kept).strip(_EDGES)


def _spelled_out(house: House, text: str) -> tuple[str, dict[str, Any]]:
    """Abbreviations of a room written out, when the name is about that one room."""
    said = set(rooms_said(house.model, text))
    short = {
        token: area_id
        for token in _TOKEN.findall(text)
        if (area_id := short_for(house.model, token, house.words)) is not None
    }
    if not short or len(said | set(short.values())) != 1:
        return text, {}
    token, area_id = next(iter(short.items()))
    room = house.model.areas[area_id].name
    if area_id in said:  # the room is there already: the abbreviation goes
        return re.sub(rf"\s*\b{re.escape(token)}\b\s*", " ", text).strip(_EDGES), {
            "short": token,
            "room": room,
        }
    return re.sub(rf"\b{re.escape(token)}\b", lambda _m: room, text, count=1), {
        "short": token,
        "room": room,
    }


def _kind_word(house: House, thing: Thing) -> str | None:
    """The ordinary word for what it is: "Lamp", "Thermostaat". None when its kind does not say
    it: a switch can be anything."""
    main, model = thing.main, house.model
    members = model.groups.get(main.entity_id)
    if members and main.domain == "light":
        lamps = {
            e.entity_id
            for e in model.in_area(thing.area_id or "")
            if e.domain == "light" and _primary(e) and e.entity_id not in model.groups
        }
        return (house.all_lamps if lamps and lamps <= set(members) else house.lamps) or None
    if house.lexicon is None:
        return None
    defaults = house.lexicon.defaults
    if main.device_class and (word := defaults.get(f"{main.domain}.{main.device_class}")):
        if main.domain == "sensor":
            classes = {e.device_class for e in thing.parts if e.domain == "sensor"}
            if not classes <= _ROOM_AIR:
                return None  # a thermometer only when it measures nothing but the air
        return word
    if main.domain == "switch" and house.roles.get(main.entity_id) == "light":
        return defaults.get("light")
    return None if main.domain in _VAGUE else defaults.get(main.domain)


# -- the label --


def _labels(house: House, found: list[Thing], feeds: Container[str]) -> list[Proposal]:
    out = [*_like_the_rest(house, found), *_like_its_family(house)]
    done = {p.target for p in out}
    out += [
        p
        for t in found
        if t.target not in done and t.target not in feeds and (p := _for_a_switch(house, t))
    ]
    return out


def _labels_of(model: HouseModel, thing: Thing) -> set[str]:
    device = model.devices.get(thing.target) if thing.on == "device" else None
    return set(thing.main.labels) | set(device.labels if device else ())


def _like_the_rest(house: House, found: list[Thing]) -> list[Proposal]:
    """Almost every thing of this kind has this label; these do not."""
    model = house.model
    kinds: dict[tuple[str, str], list[Thing]] = {}
    for thing in found:
        if thing.main.domain in ("sensor", "event", "remote") or _only_a_led(thing):
            continue
        kinds.setdefault((thing.main.domain, thing.main.device_class or ""), []).append(thing)
    out: list[Proposal] = []
    for alike in kinds.values():
        if len(alike) < SAME_KIND:
            continue
        counts = Counter(label for t in alike for label in _labels_of(model, t))
        for label, count in counts.items():
            if label not in model.labels or count == len(alike) or count < len(alike) * MOST:
                continue
            on_device = sum(
                1 for t in alike if t.on == "device" and label in model.devices[t.target].labels
            )
            for thing in alike:
                if label in _labels_of(model, thing):
                    continue
                entity = thing.on == "entity" or on_device * 2 < count
                proposal = _with_label(
                    house, thing, label, "like_rest", {"count": count, "of": len(alike)}
                )
                if entity:
                    proposal = replace(proposal, on="entity", target=thing.main.entity_id)
                    proposal = replace(proposal, key=f"naming_label:{proposal.target}")
                out.append(proposal)
    return _one_each(out)


def _only_a_led(thing: Thing) -> bool:
    """A presence sensor with a light on it: that light is no lamp."""
    return thing.main.domain == "light" and any(
        e.domain == "binary_sensor" and e.device_class in ("occupancy", "presence", "motion")
        for e in thing.parts
    )


def _like_its_family(house: House) -> list[Proposal]:
    """Automations with the same beginning of their name ("Gordijnen - …") all have a label."""
    model = house.model
    out: list[Proposal] = []
    for family in _families(house).values():
        counts = Counter(label for c in family for label in model.entities[c.entity_id].labels)
        for label, count in counts.items():
            if label not in model.labels or count < 3 or count < (len(family) - 1) * MOST:
                continue
            for config in family:
                if label in model.entities[config.entity_id].labels:
                    continue
                proposal = _for_configured("label", config, label, "family", house)
                out.append(
                    replace(
                        proposal,
                        params={**proposal.params, "name": model.labels[label].name},
                        warns=_label_warnings(house, label),
                        ticked=not _label_warnings(house, label),
                    )
                )
    return _one_each(out)


def _for_a_switch(house: House, thing: Thing) -> Proposal | None:
    """A socket or switch Home Assistant only knows as a switch: what hangs on it as a label,
    when HouseMind knows that – from its role, or from its own name."""
    main = thing.main
    if main.domain != "switch" or len([e for e in thing.parts if e.domain == "switch"]) > 1:
        return None
    model = house.model
    if any(_ordered(house, label) for label in _labels_of(model, thing)):
        return None  # a person said already what it is for
    role = house.roles.get(main.entity_id)
    if role == "light":
        part, why, sure = "lighting", "switch_role", main.entity_id in house.sure
    elif role is None and (said := hint(house.hints, thing.name)) and said != "system":
        part, why, sure = said, "switch_name", True
    else:
        return None
    group = house.words.group_of(part)
    if group is None or part == "messages":
        return None
    label = _label_for(house, part, group)
    proposal = _with_label(house, thing, label, why, {})
    return replace(
        proposal,
        helps=True,
        ai=not sure,
        ticked=proposal.ticked and sure and not label.startswith(NEW),
    )


def _ordered(house: House, label_id: str) -> bool:
    """A label that says what a thing is for: a part of the house, or a group such as energy."""
    label = house.model.labels.get(label_id)
    return label is not None and bool(
        _hint_of(house, label_id) or house.words.group_named(label.name)
    )


def _hint_of(house: House, label_id: str) -> str | None:
    label = house.model.labels.get(label_id)
    return hint(house.hints, label.name, label.icon) if label else None


def _label_for(house: House, part: str, group: str) -> str:
    """The label the house already has for this, the most used one; else a new one."""
    model = house.model
    used = Counter(
        label
        for labels in (
            *(device.labels for device in model.devices.values()),
            *(entity.labels for entity in model.entities.values()),
        )
        for label in labels
    )
    fits = [label for label in model.labels if _hint_of(house, label) == part]
    return max(fits, key=lambda label: (used[label], label)) if fits else f"{NEW}{group}"


def _with_label(
    house: House, thing: Thing, label: str, why: str, params: dict[str, Any]
) -> Proposal:
    warns = _label_warnings(house, label)
    return _proposal(
        "label", thing, to=label, why=why, params=params, ticked=not warns, warns=warns
    )


def _label_warnings(house: House, label: str) -> tuple[str, ...]:
    known = house.model.labels.get(label)
    aims = {f"label:{label}"} | ({f"label:{plain(known.name)}"} if known else set())
    return tuple(c.name for c in house.configured if aims & set(c.aims))


def _one_each(found: list[Proposal]) -> list[Proposal]:
    """One label at a time for each thing: the one most of its kind has."""
    best: dict[str, Proposal] = {}
    for proposal in found:
        held = best.get(proposal.target)
        if held is None or proposal.params.get("count", 0) > held.params.get("count", 0):
            best[proposal.target] = proposal
    return list(best.values())


# -- the category --


def _families(house: House) -> dict[tuple[str, str], list[Configured]]:
    """Automations that begin the same: "Gordijnen - open", "Gordijnen - dicht"."""
    out: dict[tuple[str, str], list[Configured]] = {}
    for config in house.configured:
        head, between, _rest = config.name.partition(" - ")
        if not between:
            head, between, _rest = config.name.partition(": ")
        if between and _in_registry(house, config):
            out.setdefault((config.scope, plain(head)), []).append(config)
    return {key: found for key, found in out.items() if len(found) > 3}


def _in_registry(house: House, config: Configured) -> bool:
    entity = house.model.entities.get(config.entity_id)
    return entity is not None and entity.unique_id is not None


def _categories(house: House) -> list[Proposal]:
    model = house.model
    families = {c.entity_id: f for f in _families(house).values() for c in f}
    out: list[Proposal] = []
    for scope in SCOPES:
        there = [c for c in house.configured if c.scope == scope and _in_registry(house, c)]
        has = {cid for cid, category in model.categories.items() if category.scope == scope}
        if not has and len(there) < CATEGORY_FROM:
            continue
        for config in there:
            own = model.entities[config.entity_id].categories.get(scope)
            if own in model.categories:
                continue
            theirs = [
                category
                for c in families.get(config.entity_id, [])
                if (category := model.entities[c.entity_id].categories.get(scope))
            ]
            if len(theirs) >= 3 and len(set(theirs)) == 1 and theirs[0] in has:
                out.append(_for_configured("category", config, theirs[0], "family", house))
                continue
            group, why, ai = _group_of(house, config)
            if group is None:
                continue
            to = _category_for(house, scope, group)
            proposal = _for_configured("category", config, to, why, house)
            fresh = to.startswith(NEW)
            out.append(replace(proposal, ai=ai, ticked=not ai and not fresh))
    return out


def _group_of(house: House, config: Configured) -> tuple[str | None, str, bool]:
    """What an automation is about: (group, why, whether an AI said so)."""
    said = f" {plain(config.name)} "
    if any(f" {word} " in said for word in house.words.energy):
        return "energy", "energy", False
    parts = [p for p in config.parts if p != "other"]
    groups = {g for p in parts if (g := house.words.group_of(p)) is not None}
    if len(groups) > 1 or "other" in config.parts:
        groups.discard("messages")  # it also says so: that is not what it is about
    if len(groups) == 1:
        return groups.pop(), "does", False
    if not groups and config.ai_part and (group := house.words.group_of(config.ai_part)):
        return group, "ai", True
    return None, "", False


def _category_for(house: House, scope: str, group: str) -> str:
    """The category the house already has for this, the most used one; else a new one."""
    model = house.model
    used = Counter(e.categories.get(scope) for e in model.entities.values())
    fits = [
        cid
        for cid, category in model.categories.items()
        if category.scope == scope
        and (
            house.words.group_named(category.name)
            or house.words.group_of(hint(house.hints, category.name, category.icon) or "")
        )
        == group
    ]
    return max(fits, key=lambda cid: (used[cid], cid)) if fits else f"{NEW}{group}"


def _for_configured(kind: str, config: Configured, to: str, why: str, house: House) -> Proposal:
    head = re.split(r" - |: ", config.name, maxsplit=1)[0]
    return Proposal(
        key=f"naming_{kind}:{config.entity_id}",
        kind=kind,
        target=config.entity_id,
        on="entity",
        name=config.name,
        area_id=None,
        entity_id=config.entity_id,
        to=to,
        why=why,
        params={"head": head} if why == "family" else {},
        ticked=True,
    )
