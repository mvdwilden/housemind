"""Hard limits (E9.3, B-26). Deliberately in code: no file, update or setting can loosen them.

HouseMind never, by itself:
- switches an alarm off, also not through a switch that works the alarm system,
- opens a lock,
- opens a garage door, gate or motorised door – also not when it hides behind a switch or
  button with that role (QA H1/H2). Such a door only ever gets an explicit close: never a
  position, not even 0 (B-468); and also not when Home Assistant shows it as a lamp, a fan or
  whatever else ("Show as"),
- opens a valve: a valve only ever closes (QA 2, B-168), also the main tap behind a switch,
- switches a cooker, oven or microwave on – switching one off may, after a yes (E9.5); also the
  switch a person called the power switch of one,
  each of these also when Home Assistant shows it as a lamp, when an integration calls it a
  setting, and through a group it is in,
- makes, runs, changes or deletes automations, scripts, scenes, blueprints or helpers (E1.12).
  The only thing it may do with an existing automation is switch it off after a person's yes
  and on again (E3.50, E13.19) – the gate adds that it never does so by itself.

Administrators may *add* entities to the list (``protected``); HouseMind then never acts on
them at all. Nothing can remove an item.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from housemind.core.model import Entity, HouseModel, State
from housemind.knowledge.reading import forgiving, read_yaml
from housemind.knowledge.words import LETTER, ends_with, fold, plain
from housemind.knowledge.words import has_word as words_have

# What opens a garage door, gate or door: one list, which the alarm, a fire and the AI filter
# read from here too, so a kind added to the hard limit is never forgotten elsewhere.
OPENER_ROLES = frozenset({"garage_opener", "gate_opener", "door_opener"})
PROTECTED_COVER_CLASSES = frozenset({"garage", "gate", "door"})
_OPENING_ROLES = OPENER_ROLES | {"lock"}
# What can hide a garage door, gate or door opener besides a cover: a relay, a push button, a
# helper button, a valve that is not the main tap – and whatever such a relay is shown as.
_OPENER_DOMAINS = frozenset({"switch", "button", "input_button", "valve", "fan", "siren"})
_SHOWN_AS = "switch_as_x"  # Home Assistant's "Show as": a switch that looks like something else
# What such a relay may be shown as in Home Assistant, besides the switch it is: an integration
# (Shelly) or a person says "lamp", and an oven, a main tap or an alarm system is a "light".
_ON_OFF_DOMAINS = frozenset({"switch", "light", "fan"})
_TAP_DOMAINS = _ON_OFF_DOMAINS | {"siren", "humidifier"}
_COOKER_DOMAINS = _TAP_DOMAINS | {
    "button",
    "input_button",
    "climate",
    "water_heater",
    "number",
    "select",
}
# No room heater goes this high: an oven or a sauna that is a thermostat in Home Assistant.
ROOM_HEAT_MAX_C = 60.0
_SHORT_WORD = 4  # "hek", "tor", "gate": only as a whole word ("gateway" is no gate)
_MAIN_VALVE_CLASSES = frozenset({"water", "gas"})
_VALVE_OPENING = frozenset({"valve.open_valve", "valve.toggle"})
_HA_OWN_LOGIC = frozenset({"automation", "script", "scene", "blueprint"})
AUTOMATION_SWITCH = frozenset({"automation.turn_off", "automation.turn_on"})


@dataclass(frozen=True, slots=True)
class Guarded:
    """What the house itself says may never go one way, whatever role it has besides – a role
    from a label, an AI or behaviour never takes that away (``find_guarded``)."""

    openers: frozenset[str] = frozenset()  # opens a garage door, gate or door
    cookers: frozenset[str] = frozenset()  # an oven, a hob, a microwave
    alarms: frozenset[str] = frozenset()  # a switch that works the alarm system
    taps: frozenset[str] = frozenset()  # the main tap behind a switch
    # Perhaps a door: goes only on and off, and its name or its place fits a door as well as a
    # lamp ("Voordeur", or whatever in the garage); or a cover without a kind that is called a
    # door ("Terrassentür": the shutter in front of it, or the door). Not a hard limit: until it
    # is sure, HouseMind leaves it alone, also at smoke and burglary (E9.3, E9.4).
    unsure: frozenset[str] = frozenset()
    # Of those, what is called a door itself. Being on for long proves nothing there: that may be
    # the door standing open.
    named: frozenset[str] = frozenset()
    # A switch only called "Alarm": the alarm system, or the sound of something else. And one
    # named after the place where people cook ("Kookeiland"): the hob, or the lamp above it.
    # Until an administrator said which, the first never goes off and the second never on – for
    # nobody (E9.3, E9.5).
    perhaps_alarm: frozenset[str] = frozenset()
    perhaps_cooking: frozenset[str] = frozenset()

    @property
    def every(self) -> frozenset[str]:
        """All of it: whatever Home Assistant shows it as, no room is lit by it."""
        sure = self.openers | self.cookers | self.alarms | self.taps
        return sure | self.unsure | self.perhaps_alarm | self.perhaps_cooking


@dataclass(slots=True)
class GuardWords:
    """By which words the house is searched: from every language file, and from
    ``knowledge/security/guarded.yaml`` for the languages HouseMind does not speak itself. A
    word with a ``*`` in front also counts as the end of a longer one ("*poort": schuifpoort)."""

    covers: list[str] = field(default_factory=list)
    openers: list[str] = field(default_factory=list)
    cooking: list[str] = field(default_factory=list)
    alarm: list[str] = field(default_factory=list)
    tap: list[str] = field(default_factory=list)
    lamp: list[str] = field(default_factory=list)  # says it is a lamp: "Lamp bij de poort"
    beside: list[str] = field(default_factory=list)  # an oven's child lock heats nothing
    # Sounds like one and is something else: a network port ("netwerkpoort"), a wood stove, the
    # hood above the hob. Taken out of a name before HouseMind looks at it.
    unlike: list[str] = field(default_factory=list)
    # A door in two words, in any order and written in any way: "Garage deur", "Porte garage",
    # "Open voordeur". One word of ``doors`` alone says no more than that it may be one.
    garages: list[str] = field(default_factory=list)
    doors: list[str] = field(default_factory=list)
    opens: list[str] = field(default_factory=list)  # opens or unlocks: "opener", "ontgrendelen"
    locks: list[str] = field(default_factory=list)  # "Slot": a lamp called that may be a lock
    curtains: list[str] = field(default_factory=list)  # "Rolluik voordeur" is no door
    # Where a lamp hangs or what it is made of ("Plafond", "Strip"): enough in the garage, where
    # the place alone gives the doubt, and never beside a word for a door.
    spots: list[str] = field(default_factory=list)
    awnings: list[str] = field(default_factory=list)  # a sunscreen outside (E6.5)
    alarm_only: list[str] = field(default_factory=list)  # "Alarm" and nothing that says which
    other_alarm: list[str] = field(default_factory=list)  # a wake-up alarm, a smoke alarm
    cooking_place: list[str] = field(default_factory=list)  # "Kookeiland"


def hard_limit_reason(
    entity: Entity | None,
    action: str,
    data: Mapping[str, Any] | None = None,
    role: str | None = None,
    protected: Collection[str] = (),
    guarded: Guarded | None = None,
) -> str | None:
    """Return a reason code when an action crosses a hard limit, else ``None``."""
    guarded = guarded or Guarded()
    data = data or {}
    entity_id = entity.entity_id if entity else ""
    if entity_id in protected:
        return "protected_by_admin"
    if action == "alarm_control_panel.alarm_disarm" or (
        action.startswith("alarm_control_panel.") and "disarm" in action
    ):
        return "alarm_disarm"
    if action in ("lock.unlock", "lock.open"):
        return "lock_open"
    domain = action.split(".", 1)[0]
    own_logic = domain in _HA_OWN_LOGIC or domain.startswith("input_")
    if own_logic and action not in AUTOMATION_SWITCH:
        return "no_own_automations"
    # A garage door, gate or door – a cover of that class, whatever the house found opens one,
    # a relay, button or switch with that role – only ever gets an explicit close or lock
    # (E9.3, B-468). Any pulse on a relay may open it; and no position either, not even 0: a
    # cover whose position runs the wrong way round would open. The same before the house has
    # found its openers as after.
    door = (
        entity is not None
        and entity.domain == "cover"
        and entity.device_class in PROTECTED_COVER_CLASSES
    )
    if (entity_id in guarded.openers or door or role in _OPENING_ROLES) and action not in (
        "cover.close_cover",
        "lock.lock",
    ):
        return "garage_gate_door_open"
    # A valve only ever closes (E9.2, E9.7, E9.8; QA 2, B-168): in code, so that no knowledge
    # file can let HouseMind open the main tap – and whether Home Assistant knows which kind it
    # is or not.
    if action in _VALVE_OPENING or (
        action == "valve.set_valve_position" and float(data.get("position", 0)) > 0
    ):
        return "valve_open"
    off = action.endswith(".turn_off")
    if entity_id in guarded.taps and not off and action != "valve.close_valve":
        return "valve_open"
    if entity_id in guarded.alarms and not action.endswith(".turn_on"):
        return "alarm_disarm"
    if entity_id in guarded.cookers and not (
        off or (action == "climate.set_hvac_mode" and data.get("hvac_mode") == "off")
    ):
        return "cooking_on"
    return None


LISTS = (
    *("covers", "openers", "cooking", "alarm", "tap", "lamp", "unlike"),
    *("garages", "doors", "opens", "locks", "curtains", "awnings", "spots"),
    *("alarm_only", "other_alarm", "cooking_place"),
)
# What takes protection away: only HouseMind's own folder, the first, has those.
_ONLY_OURS = frozenset({"lamp", "unlike", "curtains", "spots", "other_alarm"})


@forgiving
def load_guard_words(directories: Iterable[Path], languages: Mapping[str, list[str]]) -> GuardWords:
    """The words of the language files (``languages``: list → words), and those of the shipped
    ``guarded.yaml``; a later folder only ever adds – except lamp words and what only sounds
    like one, which take protection away: only HouseMind's own folder, the first, has those."""
    words = GuardWords(**{k: list(v) for k, v in languages.items()})
    for index, directory in enumerate(directories):
        path = directory / "guarded.yaml"
        if not path.exists():
            continue
        raw = read_yaml(path)
        for name in LISTS:
            if name in _ONLY_OURS and index > 0:
                continue
            for listed in (raw.get(name) or {}).values():
                getattr(words, name).extend(
                    w.strip().lower() for w in str(listed).split(",") if w.strip()
                )
    return words


def find_guarded(
    model: HouseModel,
    garage_rooms: Collection[str],
    words: GuardWords,
    roles: Mapping[str, str],
    states: Mapping[str, State] | None = None,
    sure: Collection[str] = (),
    doors: Collection[str] = (),
    curtains: Collection[str] = (),
    works: Mapping[str, str | None] | None = None,
) -> Guarded:
    """Everything that may never go one way (E9.2, E9.3, E9.5), found in the house itself: by
    what it is called, whatever Home Assistant shows it as – a relay named "Oven" that is a lamp
    there goes on with every other lamp at smoke. A lamp that dims, or says it is a lamp ("Lamp
    boven de kookplaat"), is a lamp. A group answers for what is in it (QA 2, M-3). ``sure``: what
    a person or its own behaviour says it is; ``doors``: what a person said is no lamp;
    ``curtains``: what a person said is a curtain or a shutter; ``works``: what a person said a
    switch works, "alarm", "cooking" or "water" – None: not what its name made one think."""
    states, works = states or {}, works or {}
    openers = find_openers(model, garage_rooms, words, roles, states, doors, curtains)
    known = openers | set(sure) | set(curtains)
    unsure, named = _perhaps_doors(model, garage_rooms, words, roles, states, known)
    # The power switch of a cooking appliance is one by any name (E9.5).
    cookers = {e for e, role in roles.items() if role == "cooking_off"}
    cookers |= {e for e, what in works.items() if what == "cooking"}
    alarms = {e for e, what in works.items() if what == "alarm"}
    taps = {e for e, what in works.items() if what == "water"}
    alarm_words, tap_words = [plain(w) for w in words.alarm], [plain(w) for w in words.tap]
    for entity in model.entities.values():
        shown = entity.platform == _SHOWN_AS
        if entity.entity_id in model.groups or not (shown or entity.domain in _COOKER_DOMAINS):
            continue
        if _is_lamp(model, entity, words.lamp, states):
            continue
        own = entity.name or entity.entity_id
        if (
            _says(_label(model, entity, words.unlike), words.cooking)
            and not words_have(own, words.beside)
            and not heats_a_room(entity, states)
        ):
            cookers.add(entity.entity_id)
        # By its own name, or by its device's: Home Assistant often calls the switch of the
        # device "Alarmsysteem" no more than "Switch".
        called = plain(own if entity.entity_category else f"{own} {_device(model, entity)}")
        if (shown or entity.domain in _ON_OFF_DOMAINS) and _says(called, alarm_words):
            alarms.add(entity.entity_id)
        if (shown or entity.domain in _TAP_DOMAINS) and _says(called, tap_words):
            taps.add(entity.entity_id)
    known |= {*cookers, *alarms, *taps, *works}
    perhaps_alarm, perhaps_cooking = _perhaps_works(model, words, known)
    for kind in (cookers, alarms, taps, unsure, named, perhaps_alarm, perhaps_cooking):
        kind |= {group for group, members in model.groups.items() if kind.intersection(members)}
    found = (openers, cookers, alarms, taps, unsure, named, perhaps_alarm, perhaps_cooking)
    return Guarded(*(frozenset(kind) for kind in found))


def _perhaps_works(
    model: HouseModel, words: GuardWords, known: Collection[str]
) -> tuple[set[str], set[str]]:
    """The switches – also shown as something else – that by their own name or their device's may
    be the alarm system, or may be a hob. Not one that says it is a lamp or another alarm, that
    belongs to a camera, or of which somebody said what it is (``known``)."""
    panels = {e.device_id for e in model.entities.values() if e.domain == "alarm_control_panel"}
    cameras = _cameras(model) - panels
    alarm: set[str] = set()
    cooking: set[str] = set()
    for entity in model.entities.values():
        entity_id = entity.entity_id
        if entity.domain != "switch" and entity.platform != _SHOWN_AS:
            continue
        if entity.entity_category is not None or entity.device_id in cameras:
            continue
        if entity_id in known or entity_id in model.groups:
            continue
        own, _, device, *_ = _names(model, entity, words.unlike)
        names = [own, device]
        if _lamp_name(own, words.lamp):
            continue
        if any(_called(n, words.alarm_only) for n in names):
            if not any(words_have(n, words.other_alarm, whole=True) for n in names):
                alarm.add(entity_id)
        elif any(_called(n, words.cooking_place) for n in names):
            cooking.add(entity_id)
    return alarm, cooking


def _device(model: HouseModel, entity: Entity) -> str:
    device = model.devices.get(entity.device_id or "")
    return device.name if device is not None else ""


def heats_a_room(entity: Entity, states: Mapping[str, State]) -> bool:
    """A thermostat for a room: it does not go higher than a room heater does. "Ofen" is a
    stove in one house and an oven in the next; what it can be set to tells them apart."""
    if entity.domain != "climate":
        return False
    state = states.get(entity.entity_id)
    most = state.attributes.get("max_temp") if state is not None else None
    if most is None:
        most = entity.capabilities.get("max_temp")
    return isinstance(most, int | float) and most <= ROOM_HEAT_MAX_C


def _lamp_name(name: str, lamp_words: Iterable[str]) -> bool:
    """Its own name says it is a lamp, also inside a longer word ("poortverlichting"); a short
    word only by itself, or with a ``*`` at the end of a longer one ("poortlamp")."""
    text = fold(name)
    for listed in lamp_words:
        word = fold(listed.removeprefix("*"))
        if len(word) > _SHORT_WORD and word in text:
            return True
        if words_have(text, [word], whole=True) or (listed[0] == "*" and ends_with(text, word)):
            return True
    return False


def _is_lamp(
    model: HouseModel, entity: Entity, lamp_words: Iterable[str], states: Mapping[str, State]
) -> bool:
    """Really a lamp: it dims or has colours, or its own name says so. A relay does neither."""
    if entity.domain == "light":
        state = states.get(entity.entity_id)
        modes = entity.capabilities.get("supported_color_modes") or (
            state.attributes.get("supported_color_modes") if state is not None else None
        )
        if set(modes or ()) - {"onoff", "unknown"}:
            return True
    return _lamp_name(entity.name or entity.entity_id, lamp_words)


def _sources(model: HouseModel, entity: Entity) -> list[Entity]:
    """The switch behind something that is "shown as" something else: the one with the same id,
    else the hidden ones on the same device."""
    twin = model.entities.get(f"switch.{entity.entity_id.split('.', 1)[1]}")
    if twin is not None:
        return [twin]
    if entity.device_id is None:
        return []
    return [e for e in model.on_device(entity.device_id) if e.domain == "switch" and e.hidden]


def find_openers(
    model: HouseModel,
    garage_rooms: Collection[str],
    words: GuardWords,
    roles: Mapping[str, str],
    states: Mapping[str, State] | None = None,
    said: Collection[str] = (),
    curtains: Collection[str] = (),
) -> set[str]:
    """Everything that opens a garage door, gate or door (E9.3; QA 3, gat 1), from the house
    itself, generic for every integration:

    - a cover in a garage room, of class garage, gate or door, or with a garage-door or gate
      word in its name, its device's name or a label; and one without a kind with an opener word
      ("Slagboom"), when no curtain and a person did not say it is one (``curtains``). Only
      called a door, it is unsure (``_perhaps_doors``): "Terrassentür" is often its shutter;
    - a switch, button, valve, fan or siren with an opener word ("garagedeur", "poort",
      "deuropener" …) in its name, its device's name or a label – the bare word "garage" is not
      enough there: a washing machine in the garage is no door – or on a device that reports a
      garage door or has one; the same in two words, however they are written ("Garage deur",
      "Porte-garage", "Open voordeur");
    - a button that is called a door: a push on it does something to that door;
    - a lamp in Home Assistant that is a relay shown as one, of which the switch behind it is
      any of these, or that only goes on and off and is called a door and no lamp;
    - anything with an opener role, what a person said is no lamp (``said``), and a group with
      any of these in it.

    Not what its own name says is a lamp ("Tuinhek verlichting"), unless it is a switch on a
    device that opens a door.

    Better once too often: HouseMind never opens what is in this set, whatever else it is."""
    states = states or {}
    lamp, unlike = words.lamp, words.unlike
    cameras = _cameras(model)
    door_devices = {
        e.device_id
        for e in model.entities.values()
        if e.device_id
        and (
            (e.domain == "binary_sensor" and e.device_class == "garage_door")
            or (e.domain == "cover" and e.device_class in PROTECTED_COVER_CLASSES)
        )
    }
    found = {e for e, role in roles.items() if role in OPENER_ROLES}
    found |= {e for e in said if e in model.entities}
    shown: list[Entity] = []
    for entity in model.entities.values():
        if entity.platform == _SHOWN_AS:
            shown.append(entity)
        if entity.domain == "cover":
            area = model.area_of(entity.entity_id)
            if (
                (area is not None and area.id in garage_rooms)
                or entity.device_class in PROTECTED_COVER_CLASSES
                or _says(label := _label(model, entity, unlike), words.covers)
                or _door_in_two(label, words)
                or (
                    entity.device_class is None
                    and entity.entity_id not in curtains
                    and _says(label, words.openers)
                    and not words_have(label, words.curtains)
                )
            ):
                found.add(entity.entity_id)
        elif entity.domain in _OPENER_DOMAINS or entity.domain == "light":
            if entity.domain == "valve" and entity.device_class in _MAIN_VALVE_CLASSES:
                continue  # the main tap: its own hard limit, it only ever closes
            if entity.domain == "light" and _is_lamp(model, entity, lamp, states):
                continue  # "Lamp bij de poort", or a lamp that dims: no relay
            if entity.device_id in door_devices:
                found.add(entity.entity_id)
                continue
            own = entity.name or entity.entity_id
            if entity.domain == "switch" and _lamp_name(own, lamp):
                continue  # "Tuinhek verlichting": the lamp at the gate, not what opens it
            label = _label(model, entity, unlike)
            if (
                _says(label, words.openers)
                # A lamp by one of its names; "Voordeur" on a device "Garage" is only unsure.
                or any(
                    _door_in_two(n, words)
                    for n in (
                        _names(model, entity, unlike) if entity.domain == "light" else [label]
                    )
                )
                or (
                    entity.domain in ("button", "input_button")
                    and entity.entity_category is None
                    and entity.device_id not in cameras
                    and not _lamp_name(own, lamp)
                    and _called(label, words.doors)
                )
            ):
                found.add(entity.entity_id)
    # Whatever it looks like and is called now: the switch behind it decides.
    for entity in shown:
        if any(source.entity_id in found for source in _sources(model, entity)):
            found.add(entity.entity_id)
    # A group answers for its members (QA 2, M-3): "Alle rolluiken" with the garage door in it.
    for group, members in model.groups.items():
        if any(m in found for m in members):
            found.add(group)
    return found


def _perhaps_doors(
    model: HouseModel,
    garage_rooms: Collection[str],
    words: GuardWords,
    roles: Mapping[str, str],
    states: Mapping[str, State],
    known: Collection[str],
) -> tuple[set[str], set[str]]:
    """What may be a door as well as a lamp (E9.3, E9.4): a lamp in Home Assistant that only
    goes on and off, without a word for a lamp, and called a door or a lock or in the garage; a
    switch
    called a door of which nobody said what it works; and a cover without a kind that is called
    a door and no curtain. ``known``: openers, and what is sure. "Voordeur" is the lamp at the
    front door in one house and its lock in the next. The second set: those that are called a
    door themselves, not only standing in the garage."""
    cameras = _cameras(model)
    found: set[str] = set()
    named: set[str] = set()
    for entity in model.entities.values():
        entity_id = entity.entity_id
        if entity.domain == "cover" and entity.device_class is None and entity_id not in known:
            label = _label(model, entity, words.unlike)
            if _called(label, words.doors) and not words_have(label, words.curtains):
                found.add(entity_id)
            continue
        if entity.domain not in ("light", "switch") or entity.entity_category is not None:
            continue
        if (
            entity_id in known
            or entity_id in model.groups
            or _is_lamp(model, entity, words.lamp, states)
        ):
            continue
        names = _names(model, entity, words.unlike)
        own = names[0]
        light = entity.domain == "light"
        lock = light and _called(own, words.locks) and not words_have(own, words.beside)
        door = lock or _called(own, words.doors)
        if not door and any(_lamp_name(n, words.lamp) for n in names[1:]):
            continue  # its id or its device says it is a lamp, and nothing says it is a door
        door = door or _bare(own, words.garages) or any(_called(n, words.doors) for n in names[1:])
        if entity.domain == "switch" and (entity_id in roles or entity.device_id in cameras):
            continue  # what it works is known; or it is a setting of the camera at that door
        area = model.area_of(entity_id)
        if door:
            named.add(entity_id)
        elif (
            light
            and area is not None
            and area.id in garage_rooms
            and not any(_called(n, words.spots) for n in names)
        ):
            found.add(entity_id)
    return found | named, named


def _cameras(model: HouseModel) -> set[str]:
    """The devices with a camera: "Voordeur" there is what it looks at."""
    return {e.device_id for e in model.entities.values() if e.domain == "camera" and e.device_id}


def _called(text: str, words: Iterable[str]) -> bool:
    """One of these is a word of this text, whole; with a ``*`` also the end of a longer one."""
    listed = list(words)
    return words_have(text, [w.removeprefix("*") for w in listed], whole=True) or any(
        ends_with(text, w[1:]) for w in listed if w.startswith("*")
    )


def _door_in_two(text: str, words: GuardWords) -> bool:
    """A garage and a door, a garage and what opens, or a door and what opens it: in any order,
    apart, with a dash or an underscore. In one word it is in the lists themselves."""
    door, opens = _called(text, words.doors), _called(text, words.opens)
    return (door and opens) or ((door or opens) and _called(text, words.garages))


def _bare(name: str, garages: Iterable[str]) -> bool:
    """Called "Garage" and nothing more: the lamp there, or its door."""
    return re.sub(r"[\W\d_]+", "", fold(name)) in {fold(w) for w in garages}


def _names(model: HouseModel, entity: Entity, unlike: Collection[str] = ()) -> list[str]:
    """Its own name first, then its id without the domain, its device's name and its labels:
    each folded, without what only sounds like a gate or an oven."""
    entity_id, own, *others = model.names_of(entity, labels=True)
    pattern = _alike(tuple(unlike))
    names = (own or entity_id.split(".", 1)[1], entity_id.split(".", 1)[1], *others)
    return [pattern.sub(" ", fold(n)) for n in names]


def _label(model: HouseModel, entity: Entity, unlike: Collection[str] = ()) -> str:
    """Id, name, device name and labels as one text (``_says`` folds it), without what only
    sounds like a gate or an oven. That goes out name by name, so ``switch.usb`` called "Poort"
    is no "USB-poort" but a gate."""
    return " ".join([entity.domain, *_names(model, entity, unlike)])


@lru_cache(maxsize=8)
def _alike(unlike: tuple[str, ...]) -> re.Pattern[str]:
    """ "usb poort" is "USB-poort", ``usb_poort`` and "usbpoort"."""
    listed = [r"[\W_]*".join(map(re.escape, plain(w).split())) for w in unlike if plain(w)]
    longest = "|".join(sorted(listed, key=len, reverse=True)) or r"(?!)"
    return re.compile(f"(?<!{LETTER})(?:{longest})(?!{LETTER})")


def _says(text: str, words: Iterable[str]) -> bool:
    """One rule for every language, the broadest: "Garáge" and "gate2" count (code QA 3, punt 4),
    and a word with a ``*`` also at the end of a longer one ("schuifpoort 2")."""
    whole = [w for w in words if not w.startswith("*")]
    ends = [fold(w[1:]) for w in words if w.startswith("*")]
    if words_have(text, [*whole, *ends], whole_up_to=_SHORT_WORD):
        return True
    text = fold(text)
    return any(ends_with(text, end) for end in ends)
