"""Which door and window contacts are openings of the house.

The class door, window, opening or garage door is not enough: the door of a dishwasher, fridge,
oven or car must not set a room's heating to 12 °C or be reported "open while nobody is home".
An opening of the house is a contact that

- is a window (always), or a door, opening or garage door on a device that only senses
  (a contact sensor), not on an appliance that also does something, and not on a vehicle;
- has no appliance word (fridge, oven, dishwasher … from every language file) in its name or
  its device's name;
- is not hidden, a setting or diagnostic, or excluded by an administrator.

Where the rules are unsure – a door on a device that also switches (a garage door's relay, or
an appliance), or the plain class "opening" in a kitchen or utility room, where appliances
have doors too – an administrator says whether it is an opening of the house (design 50.2,
B-359); from then on that holds.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from housemind.core.model import Entity, HouseModel
from housemind.knowledge.words import has_word as words_have
from housemind.knowledge.words import listed_in

OPENING_CLASSES = frozenset({"door", "window", "opening", "garage_door"})
# A device with one of these does something itself: an appliance or a vehicle, not a contact.
NOT_A_CONTACT = frozenset(
    {
        "switch",
        "light",
        "climate",
        "fan",
        "media_player",
        "vacuum",
        "water_heater",
        "select",
        "device_tracker",
        "lawn_mower",
    }
)
# A device that only switches besides its contact may be a garage door's or a gate's relay:
# the rules are not sure. Everything else that acts is an appliance or a vehicle.
SWITCHING = frozenset({"switch", "light", "select"})
OUTDOORS = frozenset({"outside", "garage"})
# Their own door leads into the house: a balcony door there says so in its name.
INNER_ROLES = frozenset({"bedroom", "child_bedroom", "guest_room", "bathroom", "toilet"})
APPLIANCE_ROOMS = frozenset({"kitchen", "utility"})  # where a dishwasher's door may be "opening"


def _has_word(text: str, words: Iterable[str]) -> bool:
    return words_have(text, words)  # one rule for every language (code QA 3, punt 4)


def house_openings(
    model: HouseModel,
    appliance_words: Iterable[str],
    excluded: set[str] | None = None,
    decided: dict[str, bool] | None = None,
) -> set[str]:
    """The contacts that are openings of the house; ``decided``: what a person said where the
    rules doubted (B-359), which goes first."""
    words = list(appliance_words)
    families = _families(model)
    found: set[str] = set()
    for entity in model.entities.values():
        if entity.domain != "binary_sensor" or entity.device_class not in OPENING_CLASSES:
            continue
        if entity.hidden or entity.disabled or entity.entity_category:
            continue
        if excluded and entity.entity_id in excluded:
            continue
        if _has_word(_label(model, entity), words):
            continue
        family = families.get(entity.device_id or "", set())
        if entity.device_class != "window" and family & NOT_A_CONTACT:
            continue
        found.add(entity.entity_id)
    for entity_id, yes in (decided or {}).items():
        if not entity_id.startswith("binary_sensor.") or entity_id not in model.entities:
            continue
        if yes and not (excluded and entity_id in excluded):
            found.add(entity_id)
        else:
            found.discard(entity_id)
    return found


def opening_doubts(
    model: HouseModel,
    appliance_words: Iterable[str],
    excluded: set[str] | None = None,
    area_roles: Mapping[str, str] | None = None,
) -> dict[str, bool]:
    """Contacts where the rules are unsure (design 50.2, B-359), with their own guess: a door
    on a device that also switches is left out (False); the plain class "opening" in a kitchen
    or utility room counts (True). A window, a word for an appliance, a vehicle or an
    appliance that does more is sure, and not asked."""
    roles = area_roles or {}
    words = list(appliance_words)
    families = _families(model)
    out: dict[str, bool] = {}
    for entity in model.entities.values():
        if entity.domain != "binary_sensor" or entity.device_class not in OPENING_CLASSES:
            continue
        if entity.device_class == "window" or entity.hidden or entity.disabled:
            continue
        if entity.entity_category or (excluded and entity.entity_id in excluded):
            continue
        if _has_word(_label(model, entity), words):
            continue
        acts = families.get(entity.device_id or "", set()) & NOT_A_CONTACT
        area = model.area_of(entity.entity_id)
        if acts and not acts - SWITCHING:
            out[entity.entity_id] = False
        elif not acts and entity.device_class == "opening" and area is not None:
            if roles.get(area.id) in APPLIANCE_ROOMS:
                out[entity.entity_id] = True
    return out


def door_ways(
    model: HouseModel,
    openings: Iterable[str],
    area_roles: Mapping[str, str],
    outward: Iterable[str],
    inward: Iterable[str],
    places: Iterable[str],
    decided: Mapping[str, bool] | None = None,
    windows: Iterable[str] = (),
    doors: Iterable[str] = (),
) -> dict[str, bool | None]:
    """Per door of the house whether it leads outside, or – the garage, as cold – as good as;
    None: neither its name nor its room says (E7.8). A door to another room lets no cold in.
    ``outward`` and ``inward``: words for a front door and for a door inside; ``places``: words
    for a garden or a balcony; ``decided``: what a person said. ``windows`` and ``doors``: what
    says that it is one. Many contacts say "door" or "opening" of whatever they hang on, so a
    window by its name is one, an "opening" that is not called a door counts as a window, and a
    contact in a bedroom whose name does not say what it hangs on is asked about. Its own name
    goes first: "Door/Window Sensor" of its make says nothing."""
    window_words, door_words = list(windows), list(doors)
    out_words, in_words, said = list(outward), list(inward), decided or {}
    out_there = list(places)
    rooms = {a.id: a.name for a in model.areas.values() if len(a.name) >= 3}

    def called(name: str) -> str:
        """ "window" or "door", when the name says one of them."""
        window, door = listed_in(name, window_words), listed_in(name, door_words)
        return "" if window is door else "window" if window else "door"

    found: dict[str, bool | None] = {}
    for entity_id in openings:
        entity = model.entities.get(entity_id)
        if entity is None or entity.device_class not in ("door", "opening"):
            continue
        area = model.area_of(entity_id)
        role = area_roles.get(area.id) if area is not None else None
        text = _label(model, entity)
        what = called(entity.name) or called(text)
        beside = {
            area_roles.get(a) in OUTDOORS
            for a, name in rooms.items()
            if (area is None or a != area.id) and _has_word(text, [name])
        }
        if entity_id in said:
            found[entity_id] = said[entity_id]
        elif what == "window":
            found[entity_id] = True
        elif listed_in(text, in_words):
            found[entity_id] = False
        elif listed_in(text, out_words) or True in beside:
            found[entity_id] = True
        elif beside:
            found[entity_id] = False  # "Deur woonkamer naar hal"
        elif listed_in(text, out_there):
            found[entity_id] = True
        elif role in OUTDOORS or role == "hall" or area is None:
            found[entity_id] = True  # the contact in the hall is on the front door
        elif entity.device_class == "opening" and what != "door":
            found[entity_id] = True
        elif role in INNER_ROLES and what == "door":
            found[entity_id] = False
        else:
            found[entity_id] = None
    return found


def _families(model: HouseModel) -> dict[str, set[str]]:
    families: dict[str, set[str]] = {}
    for entity in model.entities.values():
        if entity.device_id is not None:
            families.setdefault(entity.device_id, set()).add(entity.domain)
    return families


def _label(model: HouseModel, entity: Entity) -> str:
    return model.words_of(entity)
