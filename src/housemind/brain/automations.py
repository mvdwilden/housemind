"""Existing Home Assistant automations: learn, keep off, take over, give back (E1.12, E3.49,
E3.50, E4.10, E13.19).

HouseMind never makes, changes or deletes an automation (E1.12). It reads them:

- **Learn** (E3.49): what an automation does is start knowledge for the matching skill and
  room (E4.10). "The hall light goes on at motion" teaches *light when entering* in the hall,
  with the brightness the automation uses. Which trigger and action fit which skill is
  knowledge (``from_automations`` in ``knowledge/skills``), not code.
- **Keep off** (E3.50): while an automation is on, HouseMind only watches the devices it
  controls – the gate's "another system" (E3.53) – and learns from what happens to them.
- **Take over** (E3.50): on Autonomous HouseMind does it, so an automation goes off by itself
  once HouseMind does everything it does: it teaches the rules, or its devices have them
  (``Reading.devices_only``). Autonomous is the yes; the administrators hear which went off. One
  that does more stays on and HouseMind keeps off its devices, until an administrator says yes.
  No longer Autonomous: back on at once. Never delete; switching it back on is always possible,
  and what a person switches stays so.
- **Give back** (E13.19): before HouseMind is removed, every automation it switched off goes
  back on.
- **The hand of the resident** (E4.20): an automation that only starts when a person presses a
  button or flips a switch is no other system, whatever it operates – lamps, curtains, music,
  heating, a scene, the alarm. What it operates is not only watched, HouseMind never takes it
  over, and what it does counts as the person who pressed (``Reading.hand``; which triggers are
  a person's act and what a press may operate is knowledge, ``knowledge/hand.yaml``). A device
  the automation itself operates is never its button: a lamp that starts it stays a lamp.
- **A signal** (E3.52): an automation that nothing of daily life starts and that only uses lamps
  to show something – the colour of the alarm, the blink of the doorbell or of bad air, also with
  the switch of a lamp – does not light a room. It holds nothing, teaches nothing and stays on.
  HouseMind keeps off the lamp while the signal lasts; one that leaves the lamp on, until that
  lamp changes (``Reading.signal``).
- **Everything off** (B-594): an automation that only puts lamps out, at a time or when everyone
  leaves, is no other system for those lamps (``Reading.sweeps``).
- **Along with its devices** (E3.52): an automation that only operates devices HouseMind has rules
  for goes off with those rules, also when it teaches none of them (``Reading.devices_only``).
- **Through a switch** (E5.34): a switch people work a lamp with says how in its own automation:
  on is on and off is off, or every flip switches the lamp over, whatever the switch itself says
  (``Automations.ways``). An automation that flips such a switch – a door, a clock – works the
  lamps behind it, and is read so (``through_switches``).
- **Danger** (E3.52): smoke, gas, water, frost, storm, an alarm. What such a thing starts never
  goes off by itself (``Reading.danger``); when it only switches lamps it is a signal.

Every switch is an action request through the safety gate (E9.1). This module only reads,
decides what to ask, and remembers what HouseMind switched off.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

from housemind.core.model import Entity, HouseModel, Source, daypart
from housemind.ha.adapter import HAAutomation, HAFlip, HAScript, HAStep, HATrigger
from housemind.knowledge.catalog import Catalog
from housemind.knowledge.matcher import recognise
from housemind.knowledge.reading import forgiving, read_yaml
from housemind.knowledge.words import listed_in
from housemind.memory.database import Database
from housemind.safety.hard_limits import OPENER_ROLES, PROTECTED_COVER_CLASSES
from housemind.world.coverings import AWNING_CLASS

TURN_OFF = "automation.turn_off"
TURN_ON = "automation.turn_on"
PRESENCE = frozenset({"motion", "occupancy", "presence"})
OPENINGS = frozenset({"door", "window", "opening", "garage_door"})
# A danger that starts an automation (E3.52), in Home Assistant's own words: a sensor's kind, or a
# trigger word. And bad weather, which HouseMind's everyday rules do not watch for.
HAZARDS = frozenset(
    [
        "smoke",
        "gas",
        "carbon_monoxide",
        "co",
        "heat",
        "cold",
        "moisture",
        "safety",
        "tamper",
        "problem",
    ]
)
HAZARD_DOMAINS = frozenset({"alarm_control_panel", "siren"})
# What keeps the house safe: an automation that works one of these stays on, also with a yes.
GUARDS = frozenset({"alarm_control_panel", "siren", "lock", "valve"})
STORMS = frozenset({"wind_speed", "precipitation", "precipitation_intensity"})
FROST_C = 10.0  # a thermometer that starts something below this is a guard against frost
# Device triggers name what happened instead of the new state.
_ON_TYPES = frozenset({"motion", "occupied", "present", "opened", "turned_on"})
_OFF_TYPES = frozenset({"no_motion", "not_occupied", "not_present", "not_opened", "turned_off"})
_STARTS = frozenset({"vacuum.start"})  # a device that is started instead of switched on
_HEAT = frozenset({"set_temperature", "set_preset_mode", "set_hvac_mode", "turn_on", "turn_off"})
_VALUE_KEYS = {
    "brightness_pct": "brightness_pct",
    "color_temp_kelvin": "color_temp_kelvin",
    "kelvin": "color_temp_kelvin",
    "temperature": "temperature",
}
# Home Assistant's own trigger words (E3.52): "occupancy.detected", "door.closed".
_SENSED = {
    "motion": "presence",
    "occupancy": "presence",
    "presence": "presence",
    "door": "opening",
    "window": "opening",
    "garage_door": "opening",
    "opening": "opening",
}
_SENSED_STATE = {"detected": "on", "opened": "on", "cleared": "off", "closed": "off"}
# A sign on a lamp (E3.52): a colour or effect, not a brightness or warmth a room is lit with; or
# a lamp that within this time is as it was: on and off again, or switched over and back.
_SIGN_DATA = frozenset(
    {
        "rgb_color",
        "rgbw_color",
        "rgbww_color",
        "hs_color",
        "xy_color",
        "color_name",
        "effect",
        "flash",
    }
)
_BLINK_SECONDS = 60.0
SIGNAL_MARGIN = timedelta(seconds=10)  # on top of its longest wait: the signal is really over
SIGNAL_LEFT_ON = timedelta(hours=24)  # a signal that stays: at the latest then it is the lamp's
# What a button does with lamps and switches and still is a person's hand (E4.20): on, off,
# toggled or dimmed. Other devices: what ``does`` in ``knowledge/hand.yaml`` names.
_HAND_DOES = frozenset(
    {"turn_on", "turn_off", "toggle", "brightness_increase", "brightness_decrease"}
)
# Home Assistant's own buttons and helpers: one that the automation puts back stays its button.
_BUTTONS = frozenset({"input_boolean", "input_button", "button", "event"})
# Turning anything on or off, by its own name: a hand when all it names may be operated.
_ANY_ON_OFF = frozenset({"homeassistant.turn_on", "homeassistant.turn_off", "homeassistant.toggle"})


HOME = "zone.home"
# What tells of the hour, the sun or who is home, not of what happens in a room (B-595).
_OUTSIDE = frozenset({"time", "time_pattern", "sun", "zone", "calendar", "homeassistant"})
_OUTSIDE_DOMAINS = frozenset(
    {"zone", "person", "device_tracker", "sun", "schedule", "input_datetime", "calendar"}
)
SAME_DUSK_S = 45 * 60.0  # around sunset, as window_minutes of the evening light outside (E5.6)
SHORT = 4  # letters: "pir", "was" and "nat" only as a whole word
PRESS_SETTLES = 10.0  # seconds: longer than this a switch stays as it is by itself (E5.34)
_MESSAGES = frozenset({"notify", "persistent_notification", "tts"})  # along with a press
# The switches of Home Assistant another automation can flip as well (E5.34).
_FLIPPED = frozenset({"switch", "input_boolean"})


class SwitchWay(StrEnum):
    """How a switch works the lamps of its automation (E5.34)."""

    FOLLOWS = "follows"  # on is on, off is off
    OVER = "over"  # every flip switches them over, on or off itself says nothing


class Status(StrEnum):
    SEEN = "seen"  # known; on, or switched off by someone else
    OFFERED = "offered"  # HouseMind asked whether it may switch it off
    DECLINED = "declined"  # someone said no or switched it on themselves: it stays on
    TURNED_OFF = "turned_off"  # HouseMind does it; goes back on when HouseMind no longer does


@dataclass(frozen=True, slots=True)
class Own:
    """Something an automation has and HouseMind's rules do not (E4.26): ``what`` as in the
    texts (``ui.ready.steer.own``), with a time or the entity it is about."""

    # time, start, sun_up, sun_down, by, after, then, who, only_time, only_if, only, look
    what: str
    at: str | None = None
    entity: str | None = None


@dataclass(frozen=True, slots=True)
class Reading:
    """What HouseMind understood from one automation."""

    automation: HAAutomation
    controls: frozenset[str] = frozenset()  # the devices it acts on
    domains: frozenset[str] = frozenset()  # lighting, covers, climate …
    learned: tuple[tuple[str, str], ...] = ()  # skill × area it teaches (E3.49)
    values: dict[tuple[str, str], dict[str, float]] = field(default_factory=dict)
    whole: bool = False  # HouseMind does everything it does, so it could take it over
    # What would stop with it, because HouseMind does not take it over (E4.25): device and
    # scene or script names, and how many other actions (a message …) it has without one.
    stops: tuple[str, ...] = ()
    stops_other: int = 0
    # The hand of the resident (E4.20): whose act starts it – a person in the app or a switch,
    # button or remote – and the switches and buttons that start it; None for any other.
    hand: Source | None = None
    switches: frozenset[str] = frozenset()
    # What a hand lets HouseMind operate because it does more than lamps and switches, or
    # because a device that starts it is no button of its own (E4.20) – for Wat is nieuw.
    freed: frozenset[str] = frozenset()
    # A signal (E3.52), and one that does nothing but operate devices HouseMind has a part for;
    # ``acts``: what it does with which device, in the words of ``from_automations``.
    signal: bool = False
    devices_only: bool = False
    acts: frozenset[tuple[str, str]] = frozenset()
    danger: bool = False  # smoke, water, a storm, an alarm can start it: never off by itself
    # It keeps the house safe (E3.52, B-590): a danger can start it, or it works a lock, a door,
    # the alarm or a valve HouseMind has no rule for. HouseMind never offers to switch it off.
    guard: bool = False
    # The lamps it switches on for people coming in, per room (E5.30): (area, lamp) – also a
    # switch or plug that powers a lamp.
    lit: frozenset[tuple[str, str]] = frozenset()
    # A person may start it, but not only: a button besides a motion sensor, or a start
    # HouseMind cannot place. Off by itself, someone would stand at a dead button (E4.20).
    maybe_hand: bool = False
    # What is its own (E4.25, E4.26): a time, a start or a condition HouseMind's rules do not
    # have. Switched off, that stops – so only after a yes of its own, which names it.
    own: tuple[Own, ...] = ()
    # What starts it and may be a wired button of theirs, until a person says so (E4.20).
    buttons: frozenset[str] = frozenset()
    # The lamps it only ever puts out, at a time or when they leave (B-594): "everything off at
    # half past eleven" keeps HouseMind off no lamp.
    sweeps: frozenset[str] = frozenset()

    @property
    def entity_id(self) -> str:
        return self.automation.entity_id

    @property
    def holds(self) -> frozenset[str]:
        """The devices HouseMind keeps off while it is on (E3.50)."""
        return self.controls - self.sweeps


@dataclass(slots=True)
class HandWords:
    """Which triggers are a person's own act (E4.20, ``knowledge/hand.yaml``)."""

    app: set[str] = field(default_factory=set)  # events of an action in the phone app
    buttons: set[str] = field(default_factory=set)  # events of a button or remote
    words: set[str] = field(default_factory=set)  # a press, in a device trigger's type
    not_words: set[str] = field(default_factory=set)  # … unless it is a sensor's
    domains: set[str] = field(default_factory=set)  # a switch or button in Home Assistant
    does: set[str] = field(default_factory=set)  # what a press may operate
    along: set[str] = field(default_factory=set)  # what may come along: a message
    tapped: set[str] = field(default_factory=set)  # other triggers that are a press: a tag
    spoken: set[str] = field(default_factory=set)  # … or a person's word
    ends: set[str] = field(default_factory=set)  # the last word of what tells of a press
    known: set[str] = field(default_factory=set)  # triggers that are surely no person's act
    known_kinds: set[str] = field(default_factory=set)  # the same: "motion" of "motion.detected"
    # An on/off sensor that may be a wired button: what Home Assistant calls it, the integrations
    # that never have one, the words that say it is none, and what a person answered.
    input_kinds: set[str] = field(default_factory=set)
    calculated: set[str] = field(default_factory=set)
    not_a_button: set[str] = field(default_factory=set)
    a_button: set[str] = field(default_factory=set)  # "Schakelaar bij de voordeur": it says so
    pressed: dict[str, bool] = field(default_factory=dict)
    # A danger or bad weather in a sensor's name (E3.52), in every language: no trigger of these
    # is everyday life.
    hazard: set[str] = field(default_factory=set)
    storm: set[str] = field(default_factory=set)


@forgiving
def load_hand_words(directories: Iterable[Path]) -> HandWords:
    """The words of every knowledge folder together (a house may add its own)."""
    words = HandWords()
    for directory in directories:
        path = directory / "hand.yaml"
        if not path.is_file():
            continue
        raw = read_yaml(path)
        events = raw.get("events") or {}
        words.app.update(str(e) for e in events.get("app") or ())
        words.buttons.update(str(e) for e in events.get("button") or ())
        words.words.update(str(w).lower() for w in raw.get("device_words") or ())
        words.not_words.update(str(w).lower() for w in raw.get("not_words") or ())
        words.domains.update(str(d) for d in raw.get("domains") or ())
        words.does.update(str(d) for d in raw.get("does") or ())
        words.along.update(str(d) for d in raw.get("along") or ())
        platforms = raw.get("platforms") or {}
        words.tapped.update(str(p) for p in platforms.get("button") or ())
        words.spoken.update(str(p) for p in platforms.get("app") or ())
        words.ends.update(str(w).lower() for w in raw.get("ends") or ())
        words.known.update(str(p) for p in raw.get("known") or ())
        words.known_kinds.update(str(k) for k in raw.get("known_kinds") or ())
        words.input_kinds.update(str(k) for k in raw.get("input_kinds") or ())
        words.calculated.update(str(p) for p in raw.get("calculated") or ())
    return words


# -- reading ------------------------------------------------------------------------------


def _hour(at: str) -> int | None:
    head = at.split(":", 1)[0]
    return int(head) if head.isdigit() and int(head) < 24 else None


def _after_noon(at: str) -> float | None:
    """An evening or night time as minutes after noon ("23:59" → 719, "00:30" → 750); a
    morning or afternoon time is no time to put the evening light out (E5.6)."""
    hour = _hour(at)
    parts = at.split(":")
    if hour is None or len(parts) < 2 or not parts[1][:2].isdigit():
        return None
    minute = int(parts[1][:2])
    if hour >= 17:
        return (hour - 12) * 60 + minute
    if hour < 4:
        return (hour + 12) * 60 + minute
    return None


def _entity(model: HouseModel, registry: dict[str, Entity], ref: str) -> Entity | None:
    """An entity by its id, or by its registry id (device triggers and actions use that)."""
    return model.entities.get(ref) or registry.get(ref)


def trigger_kinds(
    trigger: HATrigger, model: HouseModel, registry: dict[str, Entity] | None = None
) -> set[str]:
    """What starts an automation, in the words of ``from_automations``."""
    if registry is None:
        registry = {e.registry_id: e for e in model.entities.values()}
    to = trigger.to or ""
    kinds: set[str] = set()
    if trigger.platform == "sun":
        kinds |= {"sunset": {"sun_down"}, "sunrise": {"sun_up"}}.get(to, set())
    elif trigger.platform == "zone" and trigger.zone in (None, HOME):  # not work (B-595)
        kinds |= {"enter": {"people_arrive"}, "leave": {"people_leave"}}.get(to, set())
    elif trigger.platform == "time" and trigger.at:
        hour = _hour(trigger.at)
        if hour is not None:
            kinds.add(f"time_{daypart(datetime(2000, 1, 1, hour))}")
    elif trigger.platform == "numeric_state":
        if "sun.sun" in trigger.entity_ids and trigger.attribute == "elevation":
            kinds.add("sun_down" if trigger.below is not None else "sun_up")
        elif "zone.home" in trigger.entity_ids:  # the number of people at home
            kinds.add("people_leave" if trigger.below is not None else "people_arrive")
    elif trigger.platform in ("state", "device"):
        for ref in trigger.entity_ids:
            entity = _entity(model, registry, ref)
            entity_id = entity.entity_id if entity else ref
            domain = entity_id.split(".", 1)[0]
            on = to in _ON_TYPES if trigger.platform == "device" else to == "on"
            off = to in _OFF_TYPES if trigger.platform == "device" else to == "off"
            if entity_id == HOME and to == "0":  # the number of people at home
                kinds.add("people_leave")
            elif domain in ("person", "device_tracker"):
                if to == "home":
                    kinds.add("people_arrive")
                elif to in ("not_home", "away"):
                    kinds.add("people_leave")
            elif entity_id == "sun.sun":
                kinds |= {"below_horizon": {"sun_down"}, "above_horizon": {"sun_up"}}.get(to, set())
            elif domain == "binary_sensor" and entity is not None and (on or off):
                state = "on" if on else "off"
                if entity.device_class in PRESENCE:
                    kinds.add(f"presence_{state}")
                elif entity.device_class in OPENINGS:
                    kinds.add(f"opening_{state}")
    else:
        family, _, what = trigger.platform.partition(".")
        if family in _SENSED and what in _SENSED_STATE:
            kinds.add(f"{_SENSED[family]}_{_SENSED_STATE[what]}")
    return kinds


def verb(step: HAStep) -> str | None:
    """What a device action does, in the words of ``from_automations``."""
    domain, _, service = step.action.partition(".")
    if domain == "climate":
        return "heat" if service in _HEAT else None
    if domain == "cover":
        if service in ("open_cover", "close_cover"):
            return service.removesuffix("_cover")
        position = step.data.get("position")
        if service == "set_cover_position" and isinstance(position, int | float):
            return "open" if position > 0 else "close"
        return None
    if step.action in _STARTS:
        return "start"
    speed = step.data.get("percentage")
    if step.action == "fan.set_percentage" and isinstance(speed, int | float):
        return "turn_on" if speed > 0 else "turn_off"
    return service if service in ("turn_on", "turn_off") else None


def danger(
    trigger: HATrigger,
    model: HouseModel,
    registry: dict[str, Entity],
    words: HandWords | None = None,
    refs: tuple[str, ...] = (),
) -> str | None:
    """Whether this trigger is a danger (E3.52): a "hazard" – smoke, gas, water, an alarm –, bad
    weather ("storm", also frost) or none. ``refs``: what the automation points to, for a
    template, which names nothing itself."""
    family, _, what = trigger.platform.partition(".")
    if what and family in HAZARDS | HAZARD_DOMAINS:
        return "hazard"
    ids = trigger.entity_ids
    if trigger.platform == "template":
        ids = (*ids, *(r.removeprefix("entity:") for r in refs if r.startswith("entity:")))
    found: str | None = None
    for ref in ids:
        entity = _entity(model, registry, ref)
        domain = entity.domain if entity is not None else ref.split(".", 1)[0]
        kind = entity.device_class if entity is not None else None
        said: set[str] = set()
        if words is not None and domain in ("sensor", "binary_sensor"):
            said = set(re.split(r"[\W\d_]+", f"{ref} {entity.name if entity else ''}".lower()))
        if domain in HAZARD_DOMAINS or kind in HAZARDS or (words and said & words.hazard):
            return "hazard"
        frost = (
            (kind == "temperature" or trigger.attribute == "current_temperature")
            and trigger.platform == "numeric_state"
            and trigger.below is not None
            and trigger.below <= FROST_C
        )
        if domain == "weather" or kind in STORMS or frost or (words and said & words.storm):
            found = "storm"
    return found


def _targets(step: HAStep, model: HouseModel, registry: dict[str, Entity]) -> tuple[set[str], bool]:
    """The entities a step acts on, and whether HouseMind knows them exactly."""
    domain = step.action.split(".", 1)[0]
    found: set[str] = set()
    exact = bool(step.entity_ids or step.area_ids or step.device_ids)
    for ref in step.entity_ids:
        if ref == "all":
            found |= {e for e in model.entities if e.split(".", 1)[0] == domain}
            continue
        entity = _entity(model, registry, ref)
        if entity is None:
            exact = False
        else:
            found.add(entity.entity_id)
    for entity in model.entities.values():
        if entity.domain != domain:
            continue
        area = model.area_of(entity.entity_id)
        if (area is not None and area.id in step.area_ids) or (
            entity.device_id is not None and entity.device_id in step.device_ids
        ):
            found.add(entity.entity_id)
    for group in [e for e in found if e in model.groups]:
        found |= {m for m in model.groups[group] if m in model.entities}  # and its lamps
    return found, exact


def trigger_areas(
    triggers: tuple[HATrigger, ...], model: HouseModel, registry: dict[str, Entity]
) -> set[str]:
    """The rooms whose presence or doors start an automation."""
    areas: set[str] = set()
    for trigger in triggers:
        sensed = trigger.platform.partition(".")[0] in _SENSED and "." in trigger.platform
        if trigger.platform not in ("state", "device") and not sensed:
            continue
        for ref in trigger.entity_ids:
            entity = _entity(model, registry, ref)
            if entity is None or entity.domain != "binary_sensor":
                continue
            if sensed or entity.device_class in PRESENCE or entity.device_class in OPENINGS:
                area = model.area_of(entity.entity_id)
                if area is not None:
                    areas.add(area.id)
    return areas


def _tells_a_press(name: str, words: HandWords) -> bool:
    """What a button's own name ends with ("…_action"), of an event, a topic or a sensor – and
    nothing of a sensor that has actions of its own."""
    said = [w for w in re.split(r"[^a-z0-9]+", name.lower()) if w]
    return bool(said) and said[-1] in words.ends and not set(said) & words.not_words


def _placed(trigger: HATrigger, words: HandWords) -> bool:
    """HouseMind knows what starts this: a time, the sun, a sensor, a device. A remote whose
    press it does not recognise is none of these."""
    family, _, what = trigger.platform.partition(".")
    if what:  # "motion.detected", "light.turned_on": of a kind of entity, also of a whole room
        return family in words.known_kinds or bool(trigger.entity_ids)
    return family in words.known and (family != "device" or bool(trigger.entity_ids))


@dataclass(frozen=True, slots=True)
class _Asked:
    """What the automation is about, for its conditions: its rooms, its lamps, and whether it
    puts lamps on."""

    areas: frozenset[str]
    lamps: frozenset[str]
    lights: bool


def _natural(
    condition: HATrigger,
    asked: _Asked,
    model: HouseModel,
    registry: dict[str, Entity],
    roles: dict[str, str],
) -> bool:
    """What must be true for it says something HouseMind looks at too: whether it is dark, how
    its own lamps are, whether someone is in the room itself. A film mode, a time, another room
    or another lamp does not, nor a light that is only for by day (B-595). Who is home:
    ``_who_is_home``."""
    if condition.worked_out or abs(condition.offset_s) > SAME_DUSK_S:
        return False
    turned = condition.group == "not"
    if condition.platform == "sun":
        return not asked.lights or condition.by_day is turned
    if condition.platform not in ("state", "numeric_state") or not condition.entity_ids:
        return False
    for ref in condition.entity_ids:
        entity = _entity(model, registry, ref)
        if entity is None and ref != "sun.sun":
            return False
        if ref == "sun.sun":
            high = condition.to == "above_horizon" or condition.by_day
            elevation = condition.platform == "numeric_state" and condition.attribute == "elevation"
            if not elevation and condition.to not in ("above_horizon", "below_horizon"):
                return False
            if asked.lights and high is not turned:
                return False
            continue
        assert entity is not None
        area, kind = model.area_of(entity.entity_id), entity.device_class
        if is_lamp(entity.entity_id, roles):  # also a switch that is a lamp
            mine = {entity.entity_id, *model.groups.get(entity.entity_id, ())}
            if not mine & asked.lamps:
                return False
        elif kind == "illuminance":
            if asked.lights and condition.by_day is not turned:
                return False
        elif kind in PRESENCE or kind in OPENINGS:
            if turned or area is None or area.id not in asked.areas:
                return False
        else:
            return False
    return True


def _perhaps_pressed(
    automation: HAAutomation, model: HouseModel, registry: dict[str, Entity], words: HandWords
) -> frozenset[str]:
    """The on/off sensors without a kind that start this automation as a wall switch or a push
    button would, while nobody said yet whether they are one (E4.20)."""
    found: set[str] = set()
    for trigger in automation.triggers:
        if trigger.platform not in ("state", "device") or (trigger.for_s or 0.0) > PRESS_SETTLES:
            continue
        for ref in trigger.entity_ids:
            entity = _entity(model, registry, ref)
            if entity is None or entity.domain != "binary_sensor" or entity.entity_category:
                continue
            name = f"{entity.entity_id.partition('.')[2]} {entity.name}"
            if (
                entity.entity_id not in words.pressed
                and (entity.device_class or "none") in words.input_kinds
                and entity.platform not in words.calculated
                and (
                    listed_in(name, words.a_button, SHORT)
                    or not listed_in(name, words.not_a_button, SHORT)
                )
            ):
                found.add(entity.entity_id)
    if not found:
        return frozenset()
    if_so = replace(words, pressed={**words.pressed, **dict.fromkeys(found, True)})
    return frozenset(found) if _hand(automation, model, registry, if_so)[0] else frozenset()


def _hand_trigger(
    trigger: HATrigger, model: HouseModel, registry: dict[str, Entity], words: HandWords
) -> Source | None:
    """Whose act this trigger is (E4.20): a person in the app, a switch, button or remote, or
    None – a time, the sun, motion, a door, a number, another event."""
    if trigger.platform in words.spoken:
        return Source.PERSON
    if trigger.platform in words.tapped:
        return Source.PHYSICAL
    if trigger.platform in ("event", "mqtt"):
        if trigger.to in words.app:
            return Source.PERSON
        known = trigger.to in words.buttons or _tells_a_press(trigger.to or "", words)
        return Source.PHYSICAL if known else None
    refs = [_entity(model, registry, ref) for ref in trigger.entity_ids]
    if (trigger.for_s or 0.0) > PRESS_SETTLES:
        return None  # a switch that has been on for ten minutes is a clock, no press (E5.34)
    if trigger.platform in ("state", "device") and refs:
        # A button that tells its presses with a sensor counts as a button, and so does an on/off
        # sensor of which a person said that they press it.
        domains = {
            "button"
            if (e.domain == "sensor" and _tells_a_press(e.entity_id.split(".", 1)[1], words))
            or words.pressed.get(e.entity_id)
            else e.domain
            for e in refs
            if e is not None
        }
        known = all(e is not None for e in refs)
        return Source.PHYSICAL if known and domains <= words.domains else None
    if trigger.platform == "device":  # a remote or button: no entity, what was pressed
        said = set(re.split(r"[^a-z0-9]+", f"{trigger.to or ''} {trigger.subtype or ''}".lower()))
        return Source.PHYSICAL if said & words.words and not said & words.not_words else None
    domain = trigger.platform.split(".", 1)[0]  # a trigger like "switch.turned_on"
    if "." in trigger.platform and domain in words.domains and refs:
        return Source.PHYSICAL
    return None


def _hand(
    automation: HAAutomation, model: HouseModel, registry: dict[str, Entity], words: HandWords
) -> tuple[Source | None, frozenset[str], frozenset[str]]:
    """The hand of the resident (E4.20): every trigger is a person's act, and it only operates
    what a person could operate themselves – lamps, curtains, music, heating, a scene, the
    alarm –, perhaps with a message along. Whose hand, its own switches and buttons, and what
    it frees (``Reading.freed``). A device it operates itself is no button of its own: a lamp
    whose change starts it, as in an automation that switches a switch to where it already
    is, stays a lamp; only a helper or button it puts back stays its button."""
    none: tuple[Source | None, frozenset[str], frozenset[str]] = (None, frozenset(), frozenset())
    if not automation.readable or not automation.steps:
        return none
    if len(automation.besides) != automation.other or not all(
        b in ("target", "scene") or (b.startswith("device:") and b[len("device:") :] in words.does)
        for b in automation.besides
    ):
        return none  # something HouseMind does not know, or another automation started
    sources = [_hand_trigger(t, model, registry, words) for t in automation.triggers]
    if not sources or None in sources:
        return none
    starting = {
        entity.entity_id
        for trigger in automation.triggers
        for ref in trigger.entity_ids
        if (entity := _entity(model, registry, ref)) is not None
    }
    operated: set[str] = set()
    lamps_only = not automation.other and not automation.starts  # all it did before (0.4.20)
    for step in automation.steps:
        domain, _, service = step.action.partition(".")
        targets, exact = _targets(step, model, registry)
        if domain in words.along:
            lamps_only = False  # before 0.4.20 a message made it another system
            continue  # a message or a spoken word along with it
        if domain in ("light", "switch"):
            if service not in _HAND_DOES:
                return none
        elif step.action in _ANY_ON_OFF:
            kinds = {e.split(".", 1)[0] for e in targets}
            if not exact or not targets or not kinds <= words.does:
                return none
            lamps_only = False
        elif domain in words.does:
            put_back = domain == "input_boolean" and service == "turn_off" and targets <= starting
            lamps_only = lamps_only and put_back and exact
        else:
            return none
        operated |= targets
    own = {e for e in starting if e.split(".", 1)[0] in _BUTTONS or e not in operated}
    freed = (starting - own) | (set() if lamps_only else operated)
    person = all(s is Source.PERSON for s in sources)
    return (Source.PERSON if person else Source.PHYSICAL), frozenset(own), frozenset(freed)


def house_domain(
    entity: Entity, catalog: Catalog, roles: dict[str, str], params: dict[str, dict[str, Any]]
) -> str | None:
    """The HouseMind domain (lighting, covers, climate …) a device belongs to, if any."""
    kind = recognise(catalog, entity, roles.get(entity.entity_id)).kind
    if kind is None or not kind.actions:
        return None
    for skill in kind.skills:
        domain = params.get(skill, {}).get("domain")
        if isinstance(domain, str):
            return domain
    return None


def _fits(params: dict[str, Any], does: str, kinds: set[str], role: str) -> bool:
    hint = params.get("from_automations")
    if not isinstance(hint, dict) or does not in hint.get("does", ()):
        return False
    if not kinds & set(hint.get("when", ())):
        return False
    within = params.get("in") or params.get("only_in")
    return (not within or role in within) and role not in params.get("never_in", ())


def _values(step: HAStep, keys: Iterable[str]) -> dict[str, float]:
    wanted = set(keys)
    out: dict[str, float] = {}
    for raw_key, value in step.data.items():
        if isinstance(value, bool) or not isinstance(value, int | float):
            continue
        key, number = _VALUE_KEYS.get(raw_key), float(value)
        if raw_key == "brightness":
            key, number = "brightness_pct", number * 100 / 255
        if key in wanted:
            out[key] = round(number, 1)
    return out


def is_lamp(entity_id: str, roles: dict[str, str]) -> bool:
    return entity_id.split(".", 1)[0] == "light" or roles.get(entity_id) == "light"


def _gives_a_sign(automation: HAAutomation, blinks: bool) -> bool:
    """It shows something with a lamp (E3.52): a colour or effect, or a blink: on and soon off
    again. ``blinks``: switched over and back, or the switch of a lamp on and off again."""
    lit = [step for step in automation.steps if step.action == "light.turn_on"]
    if any(_SIGN_DATA & set(step.data) for step in lit):
        return True
    return (bool(lit) or blinks) and automation.ends and automation.wait_s <= _BLINK_SECONDS


def read_automation(
    automation: HAAutomation,
    model: HouseModel,
    catalog: Catalog,
    roles: dict[str, str],
    params: dict[str, dict[str, Any]],
    area_roles: dict[str, str],
    words: HandWords | None = None,
) -> Reading:
    """Understand one automation: which devices, which skills × rooms, whether HouseMind
    does everything it does – and whether it is the hand of the resident (E4.20)."""
    registry = {e.registry_id: e for e in model.entities.values()}
    hand, switches, freed = (
        _hand(automation, model, registry, words) if words else (None, frozenset(), frozenset())
    )
    kinds: set[str] = set()
    waits: list[float] = []  # how long "nobody" holds before it puts the lamps out (E5.2)
    late: list[float] = []  # when it puts the evening light out, after noon (E5.6)
    for trigger in automation.triggers:
        found_kinds = trigger_kinds(trigger, model, registry)
        kinds |= found_kinds
        if "presence_off" in found_kinds:
            waits.append((trigger.for_s or 0.0) + automation.first_wait_s)
        if trigger.platform == "time" and trigger.at and (after := _after_noon(trigger.at)):
            late.append(after)
    rooms = trigger_areas(automation.triggers, model, registry)
    controls: set[str] = set()
    domains: set[str] = set()
    learned: list[tuple[str, str]] = []
    values: dict[tuple[str, str], dict[str, float]] = {}
    whole = automation.readable and automation.other == 0 and bool(automation.steps)
    stops: list[str] = []
    unnamed = 0
    plain = automation.readable and not automation.other and not automation.starts
    acts: set[tuple[str, str]] = set()
    theirs: set[str] = set()  # the parts of HouseMind its devices belong to
    worked = {str(p.get("works_on")) for p in params.values()}  # a kind a rule names itself
    switched: dict[str, set[str]] = {}  # what it does with lamps and switches, and which (E3.52)
    lit: set[tuple[str, str]] = set()  # the lamps it puts on for people coming in (E5.30)
    works: list[tuple[HAStep, Work]] = []
    aside = {b[len("device:") :] for b in automation.besides if b.startswith("device:")}
    kept_safe = bool(aside & GUARDS)
    for step in automation.steps:
        targets, exact = _targets(step, model, registry)
        kept_safe = kept_safe or (not targets and step.action.partition(".")[0] in GUARDS)
        controls |= targets
        if step.action.startswith(("light.", "switch.")):
            switched.setdefault(step.action.partition(".")[2], set()).update(targets)
        does = verb(step)
        if does is not None:
            acts |= {(entity_id, does) for entity_id in targets}
        # On and off by turns, as a door that opens (E5.34): it does both with these lamps.
        turns = (
            step.action in ("light.toggle", "switch.toggle", "homeassistant.toggle")
            and bool(kinds)
            and all(trigger_kinds(t, model, registry) for t in automation.triggers)
            and not automation.over_and_back
            and all(is_lamp(e, roles) for e in targets)
        )
        if turns:
            acts |= {(entity_id, word) for entity_id in targets for word in ("turn_on", "turn_off")}
            whole = False
        if not exact or not targets or (does is None and not turns):
            whole = False
            plain = False
            if not targets:
                unnamed += 1
        for entity_id in sorted(targets):
            domain = house_domain(model.entities[entity_id], catalog, roles, params)
            area = model.area_of(entity_id)
            if domain is not None:
                theirs.add(domain)
            elif not is_lamp(entity_id, roles) and entity_id.split(".", 1)[0] not in worked:
                plain = False  # a device HouseMind has no part for
            skills = []
            if domain is not None and area is not None:
                role = area_roles.get(area.id, "other")
                verbs = ("turn_on", "turn_off") if turns else (does or step.action,)
                works += [(step, (domain, area.id, role, word)) for word in verbs]
            # A sunscreen teaches nothing about the curtains, and its own automation is never one
            # HouseMind takes over: it may be all that brings it in (E6.5).
            curtain = model.entities[entity_id].device_class != AWNING_CLASS
            if domain is not None and area is not None and does is not None and curtain:
                skills = [
                    s
                    for s, p in params.items()
                    if p.get("domain") == domain and _fits(p, does, kinds, role)
                ]
            if rooms and area is not None and area.id not in rooms:
                # Presence in one room switching a lamp in another: HouseMind's skills work
                # per room, so this teaches nothing about either room.
                skills = []
            if domain is None or area is None or not skills:
                whole = False  # HouseMind would not do this part
                kept_safe = kept_safe or _keeps_safe(model.entities[entity_id], roles)
                name = model.entities[entity_id].name
                if name not in stops:
                    stops.append(name)
                continue
            domains.add(domain)
            for skill in skills:
                pair = (skill, area.id)
                if pair not in learned:
                    learned.append(pair)
                entry = (
                    skill == "light_on_entry" or params[skill].get("goes_with") == "light_on_entry"
                )
                if entry and does == "turn_on" and is_lamp(entity_id, roles):
                    lit.add((area.id, entity_id))
                found = _values(step, params[skill]["from_automations"].get("values", ()))
                if skill == "light_off_leave" and waits and does == "turn_off":
                    found["hold_minutes"] = round(max(waits) / 60, 2)
                if skill == "light_outside_evening" and late and does == "turn_off":
                    found["off_minutes"] = max(late)
                if found:
                    values.setdefault(pair, {}).update(found)
    for started in automation.starts:  # the scenes and scripts it starts (E11.45)
        entity = model.entities.get(started)
        name = entity.name if entity is not None else started
        if name not in stops:
            stops.append(name)
    unnamed += max(0, automation.other - len(automation.starts))
    lamps = {e for e in controls if is_lamp(e, roles)}
    own = whole and bool(learned) and hand is None
    # The same lamp over and back, or on and off again: another lamp off ends no blink.
    over, on = switched.get("toggle", set()), switched.get("turn_on", set())
    blinks = (automation.over_and_back and bool(over) and over <= lamps) or (
        bool(on) and on <= lamps & switched.get("turn_off", set())
    )
    dangers = [danger(t, model, registry, words, automation.refs) for t in automation.triggers]
    # Nothing of daily life starts it, and of what HouseMind steers it only touches lamps: a
    # colour or a blink, or whatever it does with them at smoke, water or an alarm.
    signal = (
        hand is None
        and not learned
        and not kinds
        and automation.readable
        and bool(automation.triggers)
        and bool(lamps)
        and theirs <= {"lighting"}
        and (_gives_a_sign(automation, blinks) or all(d == "hazard" for d in dangers))
    )
    devices_only = plain and hand is None and not signal and bool(controls)
    buttons: frozenset[str] = frozenset()
    if words is not None and hand is None and controls:
        buttons = _perhaps_pressed(automation, model, registry, words)
    maybe_hand = (
        words is not None
        and hand is None
        and any(
            _hand_trigger(t, model, registry, words) is not None or not _placed(t, words)
            for t in automation.triggers
        )
    ) or bool(buttons)
    # A lamp has nothing to fear from the weather.
    dangerous = "hazard" in dangers or ("storm" in dangers and controls != lamps)
    return Reading(
        automation,
        frozenset(controls),
        frozenset(domains | theirs if devices_only and not learned else domains),
        tuple(learned),
        values,
        own,
        tuple(stops),
        unnamed,
        hand,
        switches,
        freed,
        signal,
        devices_only,
        frozenset(acts),
        dangerous,
        (dangerous or kept_safe) and hand is None and not signal,
        frozenset(lit),
        maybe_hand,
        () if hand or signal else _own(automation, works, lamps, params, model, registry, roles),
        buttons,
        _sweeps(automation, lamps, switched, model, registry) if hand is None else frozenset(),
    )


def _sweeps(
    automation: HAAutomation,
    lamps: set[str],
    switched: dict[str, set[str]],
    model: HouseModel,
    registry: dict[str, Entity],
) -> frozenset[str]:
    """The lamps it only puts out, at a time or when they leave. Not at a film, or as something
    else in the house happens: then that is how these lamps should be."""

    def outside(trigger: HATrigger) -> bool:
        if trigger.platform in _OUTSIDE:
            return True
        found = [_entity(model, registry, ref) for ref in trigger.entity_ids]
        domains = {
            ref.partition(".")[0] if e is None else e.domain
            for e, ref in zip(found, trigger.entity_ids, strict=True)
        }
        known = trigger.platform in ("state", "numeric_state") and bool(domains)
        return known and domains <= _OUTSIDE_DOMAINS

    if not automation.triggers or not all(outside(t) for t in automation.triggers):
        return frozenset()
    other = set().union(*(v for does, v in switched.items() if does != "turn_off"))
    return frozenset((switched.get("turn_off", set()) & lamps) - other)


def _keeps_safe(entity: Entity, roles: dict[str, str]) -> bool:
    """A lock, a siren, the alarm, a valve, or a door or gate that opens by itself."""
    return (
        entity.domain in GUARDS
        or (entity.domain == "cover" and entity.device_class in PROTECTED_COVER_CLASSES)
        or roles.get(entity.entity_id) in OPENER_ROLES
    )


def guards_inside(
    readings: Iterable[Reading],
    scripts: Iterable[HAScript],
    members: Callable[[str], Iterable[str]],
    model: HouseModel,
    roles: dict[str, str],
) -> list[Reading]:
    """An automation that locks up with a script or a scene keeps the house safe as well
    (B-595): switched off, nobody would lock the door. ``members``: what a scene sets."""
    registry = {e.registry_id: e for e in model.entities.values()}
    known = {s.entity_id: s for s in scripts}

    def safe(started: str, seen: set[str]) -> bool:
        if started in seen:
            return False
        seen.add(started)
        found = {e for e in members(started) if e in model.entities}
        script = known.get(started)
        for step in script.steps if script is not None else ():
            if step.action.partition(".")[0] in GUARDS:
                return True
            found |= _targets(step, model, registry)[0]
        if any(_keeps_safe(model.entities[e], roles) for e in found):
            return True
        return script is not None and any(safe(s, seen) for s in script.starts)

    out = []
    for reading in readings:
        if not reading.guard and reading.hand is None and not reading.signal:
            seen: set[str] = set()
            if any(safe(started, seen) for started in reading.automation.starts):
                reading = replace(reading, guard=True)
        out.append(reading)
    return out


# What one step does: the part and room of a device, the kind of room, and the verb.
Work = tuple[str, str, str, str]


def _own(
    automation: HAAutomation,
    each: list[tuple[HAStep, Work]],
    lamps: set[str],
    params: dict[str, dict[str, Any]],
    model: HouseModel,
    registry: dict[str, Entity],
    roles: dict[str, str],
) -> tuple[Own, ...]:
    """What is its own (E4.25, E4.26): each start HouseMind has no rule for, what it does
    without such a start, and each condition HouseMind does not look at. A trigger with more
    sensors is as many starts: a wall switch next to a motion sensor, the sensor upstairs that
    also lights the hall below. And only for what this start leads to (B-595)."""
    works = {work for _, work in each}

    def theirs(trigger: HATrigger) -> set[Work]:
        leads = trigger.leads
        return works if leads is None else {work for step, work in each if step in leads}

    found: list[Own] = []
    done: set[Work] = set()
    starts = [(t, automation.first_wait_s) for t in automation.triggers]
    starts += [(t, 0.0) for t in automation.waits]
    for trigger, waits in ((one, w) for t, w in starts for one in _one_by_one(t)):
        mine = theirs(trigger)
        shared = {w for w in mine if _same_start(trigger, w, params, model, registry)}
        done |= shared
        does = {(domain, verb) for domain, _, _, verb in shared}
        elsewhere = {(domain, verb) for domain, _, _, verb in mine - shared} & does
        if not shared or elsewhere:
            found.append(_own_start(trigger, model, registry))
            continue
        if trigger.worked_out:  # a wait with a helper: HouseMind does not know it
            found.append(_own_start(replace(trigger, for_s=PRESS_SETTLES + 1), model, registry))
        elif _only_after_a_while(trigger, shared, waits, model, registry):
            found.append(
                _own_start(replace(trigger, for_s=(trigger.for_s or 0.0) + waits), model, registry)
            )
        if trigger.days:
            found.append(Own("only_time"))
    if done and works - done and not found:
        found.append(Own("then"))  # "… and five minutes later out again"
    if any(_one_of_them(t, theirs(t), automation, model, registry) for t in automation.triggers):
        found.append(Own("who"))
    asked = _Asked(
        frozenset(area for _, area, _, _ in works),
        frozenset(lamps),
        any(domain == "lighting" and does == "turn_on" for domain, _, _, does in works),
    )
    conditions = (*automation.conditions, *automation.within)
    homes = _who_is_home(conditions, asked.lights, model, registry)
    for condition in conditions:
        if condition not in homes and not _natural(condition, asked, model, registry, roles):
            found.append(_own_condition(condition, model, registry))
    if _look_of_its_own(automation):
        found.append(Own("look"))
    return tuple(dict.fromkeys(found))


def _one_by_one(trigger: HATrigger) -> list[HATrigger]:
    if len(trigger.entity_ids) < 2:
        return [trigger]
    return [replace(trigger, entity_ids=(ref,)) for ref in trigger.entity_ids]


def _look_of_its_own(automation: HAAutomation) -> bool:
    """It chooses the colour, or a template says how bright or how warm (B-595)."""
    for step in automation.steps:
        for key, value in step.data.items():
            if key in _SIGN_DATA - {"flash", "effect"} and step.action.startswith("light."):
                return True
            if key in {*_VALUE_KEYS, "brightness"} and isinstance(value, str) and "{" in value:
                return True
    return False


# -- who is home, in a trigger or a condition


def _people(model: HouseModel) -> set[str]:
    return {
        e.entity_id
        for e in model.entities.values()
        if e.domain == "person" and not (e.hidden or e.disabled)
    }


def _one_of_them(
    trigger: HATrigger,
    works: set[Work],
    automation: HAAutomation,
    model: HouseModel,
    registry: dict[str, Entity],
) -> bool:
    """It stops something as soon as one of them leaves; HouseMind only when everyone is gone
    (B-595). Not where it then asks whether the others are gone too. Who comes home is no
    difference: HouseMind does it for each of them. And a lamp outside goes out by itself, soon
    after who came home."""
    people = _people(model)
    if len(people) < 2 or all(role == "outside" for _, _, role, _ in works):
        return False
    refs = {e.entity_id for r in trigger.entity_ids if (e := _entity(model, registry, r))}
    leaves = refs and "people_leave" in trigger_kinds(trigger, model, registry)
    return bool(leaves and refs <= people) and not any(
        _says_home(c, model, registry) is False
        for c in (*automation.conditions, *automation.within)
    )


def _says_home(condition: HATrigger, model: HouseModel, registry: dict[str, Entity]) -> bool | None:
    """What a condition says of the people: someone is home, nobody is, or neither."""
    refs = {e.entity_id if (e := _entity(model, registry, r)) else r for r in condition.entity_ids}
    if condition.group == "not" or condition.worked_out:
        return None
    if refs == {HOME}:
        if condition.platform == "numeric_state":
            return condition.below is None
        return condition.to != "0" if condition.to else None
    if not refs or refs - _people(model):
        return None
    if condition.platform == "zone" and condition.zone == HOME:
        return True
    if condition.platform != "state" or condition.attribute:
        return None
    return {"home": True, "not_home": False}.get(condition.to or "")


def _who_is_home(
    conditions: tuple[HATrigger, ...],
    lights: bool,
    model: HouseModel,
    registry: dict[str, Entity],
) -> set[HATrigger]:
    """The conditions on people that together say what HouseMind looks at as well: someone is
    home – "or", of everyone – or nobody is, all of them away. Not a lamp that is only for when
    nobody is home."""
    people, out = _people(model), set()
    for home in (True,) if lights else (True, False):
        found = [c for c in conditions if _says_home(c, model, registry) is home]
        of_all = [c for c in found if set(c.entity_ids) == {HOME}]
        out |= set(of_all)
        named = [c for c in found if c not in of_all]
        refs = {
            e.entity_id for c in named for r in c.entity_ids if (e := _entity(model, registry, r))
        }
        together = len(people) == 1 or not home or all(c.group == "or" for c in named)
        if refs == people and together:
            out |= set(named)
    return out


def _only_after_a_while(
    trigger: HATrigger,
    works: set[Work],
    waits: float,
    model: HouseModel,
    registry: dict[str, Entity],
) -> bool:
    """It only starts something once someone has been there a while (B-591): who just passes gets
    nothing. HouseMind does it at once. How long it waits before it stops something is learned
    (``hold_minutes``); at an open window it waits a while itself before the heating goes down."""
    kinds = trigger_kinds(trigger, model, registry)
    if (trigger.for_s or 0.0) + waits <= PRESS_SETTLES:
        return False
    starts = {does for *_, does in works} & {"turn_on", "open", "start", "heat"}
    if kinds & {"presence_on", "people_arrive"}:
        return bool(starts)
    return "opening_on" in kinds and bool(starts - {"heat"})


def _same_start(
    trigger: HATrigger,
    work: Work,
    params: dict[str, dict[str, Any]],
    model: HouseModel,
    registry: dict[str, Entity],
) -> bool:
    """A rule of HouseMind does this work when this happens: the trigger teaches it, or is what
    the rule itself measures (the damp of ``needs``). A time only where the rule takes that time
    over (``at_its_time``): else someone chose it (E4.25)."""
    domain, area_id, role, does = work
    kinds = trigger_kinds(trigger, model, registry)
    rooms = trigger_areas((trigger,), model, registry)
    if rooms and area_id not in rooms:
        return False
    timed = trigger.platform == "time"
    if abs(trigger.offset_s) > SAME_DUSK_S:
        return False  # two hours after sunset is a time of its own
    late = not timed or _after_noon(trigger.at or "") is not None  # else no time to put out (E5.6)
    entities = [_entity(model, registry, ref) for ref in trigger.entity_ids]
    measured = {e.device_class for e in entities if e is not None}
    places = {a.id for e in entities if e is not None and (a := model.area_of(e.entity_id))}
    for rule in params.values():
        if rule.get("domain") != domain:
            continue
        hint = rule.get("from_automations") or {}
        at_its_time = does in hint.get("at_its_time", ()) and late
        if _fits(rule, does, kinds, role) and (not timed or at_its_time):
            return True
        needs = set(rule.get("needs", ()))
        verbs = rule.get("does") or hint.get("does") or ()
        if needs and measured and measured <= needs and does in verbs and places <= {area_id}:
            return True
    return False


def _own_start(trigger: HATrigger, model: HouseModel, registry: dict[str, Entity]) -> Own:
    if trigger.platform == "time":
        at = trigger.at or ""
        if "." in at:
            return Own("by", entity=at)  # a time someone sets themselves
        return Own("time", at=at[:5]) if at else Own("start")
    if trigger.platform == "sun":
        return Own("sun_up" if trigger.to == "sunrise" else "sun_down")
    if HOME in trigger.entity_ids:
        return Own("who")
    for ref in trigger.entity_ids:
        entity = _entity(model, registry, ref)
        name = entity.entity_id if entity is not None else ref
        return Own("after" if (trigger.for_s or 0.0) > PRESS_SETTLES else "by", entity=name)
    return Own("start")


def _own_condition(condition: HATrigger, model: HouseModel, registry: dict[str, Entity]) -> Own:
    if condition.platform == "time":
        return Own("only_time")
    for ref in condition.entity_ids:
        entity = _entity(model, registry, ref)
        return Own("only_if", entity=entity.entity_id if entity is not None else ref)
    return Own("only")


# -- a switch that works a lamp (E5.34) ----------------------------------------------------

Refs = Callable[[HAStep], set[str]]


def way_of(flip: HAFlip, targets: Refs, along: Iterable[str] = ()) -> SwitchWay | None:
    """How this switch works its lamps, from what its automation does each way; None when that
    is neither: only one way does something, a scene, a brightness, or it cannot be told."""
    words: list[set[str]] = []
    lamps: list[set[str]] = []
    for steps in (flip.on, flip.off):
        own = [s for s in steps or () if s.action.partition(".")[0] not in set(along)]
        words.append({s.action.partition(".")[2] for s in own})
        lamps.append(set().union(*(targets(s) for s in own)))
    if not lamps[0] or lamps[0] != lamps[1]:
        return None
    if words == [{"turn_on"}, {"turn_off"}]:
        return SwitchWay.FOLLOWS
    return SwitchWay.OVER if words == [{"toggle"}, {"toggle"}] else None


def _sides_together(flips: list[HAFlip]) -> list[HAFlip]:
    """One automation for on and another for off is one switch that works a lamp: what only
    does something one way goes together."""
    whole = [f for f in flips if f.on != () and f.off != ()]
    on = [f.on for f in flips if f.off == () and f.on]
    off = [f.off for f in flips if f.on == () and f.off]
    if on and off:
        steps = [tuple(s for side in sides for s in side) for sides in (on, off)]
        return [*whole, HAFlip(flips[0].entity, steps[0], steps[1])]
    return flips


def through_switches(
    found: Iterable[HAAutomation],
    readings: Iterable[Reading],
    model: HouseModel,
    roles: dict[str, str],
    words: HandWords,
) -> list[HAAutomation]:
    """The automations as they work out (E5.34): a step that flips a switch people work lamps
    with, is a step on those lamps. Only where that is sure: the switch's automation is on, and
    does nothing but work lamps. What starts with a hand stays as it is."""
    registry = {e.registry_id: e for e in model.entities.values()}
    ways: dict[str, tuple[SwitchWay, tuple[HAStep, ...], tuple[HAStep, ...]]] = {}
    unsure: set[str] = set()
    hands: set[str] = set()

    def lamps(step: HAStep) -> set[str]:
        targets, exact = _targets(step, model, registry)
        return targets if exact and all(is_lamp(e, roles) for e in targets) else set()

    for reading in readings:
        if reading.hand is None:
            continue
        hands.add(reading.entity_id)
        if not reading.automation.enabled:
            continue
        for flip in reading.automation.flips:
            entity = _entity(model, registry, flip.entity)
            if entity is None or entity.domain not in _FLIPPED:
                continue
            way = way_of(flip, lamps, words.along)
            if way is None or entity.entity_id in ways:
                unsure.add(entity.entity_id)  # more than lamps, or two that work with it
                continue
            sides = [
                tuple(s for s in steps or () if s.action.partition(".")[0] not in words.along)
                for steps in (flip.on, flip.off)
            ]
            ways[entity.entity_id] = (way, sides[0], sides[1])
    ways = {e: way for e, way in ways.items() if e not in unsure}

    def step_through(step: HAStep) -> list[HAStep]:
        domain, _, service = step.action.partition(".")
        if domain not in _FLIPPED | {"homeassistant"}:
            return [step]
        if service not in ("turn_on", "turn_off", "toggle"):
            return [step]
        targets, exact = _targets(step, model, registry)
        flipped = targets & set(ways)
        if not exact or not flipped:
            return [step]
        out = [
            replace(step, entity_ids=tuple(sorted(targets - flipped)), device_ids=(), area_ids=())
        ]
        for switch in sorted(flipped):
            way, on, off = ways[switch]
            if way is SwitchWay.OVER or service == "toggle":
                out += [
                    replace(s, action=f"{s.action.partition('.')[0]}.toggle", data={}) for s in on
                ]
            else:
                out += on if service == "turn_on" else off
        return out if targets - flipped else out[1:]

    return [
        a
        if a.entity_id in hands or not a.readable
        else replace(a, steps=tuple(s for step in a.steps for s in step_through(step)))
        for a in found
    ]


def read_automations(
    found: Iterable[HAAutomation],
    model: HouseModel,
    catalog: Catalog,
    roles: dict[str, str],
    params: dict[str, dict[str, Any]],
    area_roles: dict[str, str],
    words: HandWords,
) -> list[Reading]:
    """Every automation of the house, each read with the others: one that flips a switch people
    work a lamp with, works that lamp (E5.34)."""
    found = list(found)

    def read(automation: HAAutomation) -> Reading:
        return read_automation(automation, model, catalog, roles, params, area_roles, words)

    first = {a.entity_id: read(a) for a in found}
    through = through_switches(found, first.values(), model, roles, words)
    return [
        first[a.entity_id] if a.steps == b.steps else replace(read(b), automation=a)
        for a, b in zip(found, through, strict=True)
    ]


def can_take_over(
    reading: Reading,
    autonomous: Callable[[str], bool],
    autonomous_here: Callable[[str, str], bool],
    skill_domain: Callable[[str], str | None],
    whole: bool = True,
) -> bool:
    """HouseMind can do everything this automation does (E3.50, 20.12): every skill in every
    room it teaches is on Autonomous, within the limit. A part on Autonomous somewhere else is
    not enough; only a part the automation teaches nothing in counts as a whole. With
    ``whole=False`` an administrator already heard what else stops with it (E4.25). The hand
    of the resident is never taken over (E4.20)."""
    if reading.hand is not None:
        return False
    if whole and not reading.whole:
        return False
    if not reading.learned:
        return False
    for domain in reading.domains:
        pairs = [p for p in reading.learned if skill_domain(p[0]) == domain]
        if not (all(autonomous_here(*p) for p in pairs) if pairs else autonomous(domain)):
            return False
    return True


# -- memory -------------------------------------------------------------------------------


@dataclass(slots=True)
class Automations:
    """The automations HouseMind knows, and which of them it switched off (E3.50, E13.19)."""

    db: Database
    readings: dict[str, Reading] = field(default_factory=dict)
    status: dict[str, Status] = field(default_factory=dict)
    seeded: set[str] = field(default_factory=set)  # start knowledge given to learning

    async def load(self) -> None:
        self.status.clear()
        self.seeded.clear()
        for row in await self.db.fetchall("SELECT * FROM automations"):
            self.status[str(row["entity_id"])] = Status(row["status"])
            if row["seeded"]:
                self.seeded.add(str(row["entity_id"]))

    async def update(self, readings: Iterable[Reading], now: datetime) -> None:
        """A fresh reading of all automations. A renamed automation keeps what HouseMind
        knows about it (E3.7); one that no longer exists is forgotten."""
        fresh = {r.entity_id: r for r in readings}
        rows = await self.db.fetchall("SELECT * FROM automations")
        known = {str(r["entity_id"]) for r in rows}
        by_config = {str(r["config_id"]): str(r["entity_id"]) for r in rows if r["config_id"]}
        renamed: set[str] = set()
        for entity_id, reading in fresh.items():
            config_id = reading.automation.config_id
            old = by_config.get(config_id) if config_id else None
            if entity_id not in known and old is not None and old not in fresh:
                await self.db.execute(
                    "UPDATE automations SET entity_id = ? WHERE entity_id = ?", (entity_id, old)
                )
                renamed.add(old)
            elif entity_id not in known:
                await self.db.execute(
                    "INSERT INTO automations(entity_id, config_id, name, status, first_seen) "
                    "VALUES(?,?,?,?,?)",
                    (
                        entity_id,
                        config_id,
                        reading.automation.name,
                        Status.SEEN.value,
                        now.isoformat(),
                    ),
                )
            await self.db.execute(
                "UPDATE automations SET name = ?, config_id = ? WHERE entity_id = ?",
                (reading.automation.name, config_id, entity_id),
            )
        # One HouseMind switched off may only be out of sight, with a mistake in Home Assistant's
        # files: back again, it is still for HouseMind to switch on (B-595).
        ours = {str(r["entity_id"]) for r in rows if r["status"] == Status.TURNED_OFF.value}
        for entity_id in known - set(fresh) - renamed - ours:
            await self.db.execute("DELETE FROM automations WHERE entity_id = ?", (entity_id,))
        self.readings = fresh
        await self.load()

    async def set_status(
        self, entity_id: str, status: Status, now: datetime, user_id: str | None
    ) -> None:
        await self.db.execute(
            "UPDATE automations SET status = ?, changed_at = ?, changed_by = ? WHERE entity_id = ?",
            (status.value, now.isoformat(), user_id, entity_id),
        )
        self.status[entity_id] = status

    async def mark_seeded(self, entity_id: str) -> None:
        await self.db.execute("UPDATE automations SET seeded = 1 WHERE entity_id = ?", (entity_id,))
        self.seeded.add(entity_id)

    def switched(self, entity_id: str, on: bool) -> None:
        reading = self.readings.get(entity_id)
        if reading is not None:
            self.readings[entity_id] = replace(
                reading, automation=replace(reading.automation, enabled=on)
            )

    def controlled(self) -> set[str]:
        """Devices an automation that is on controls: HouseMind only watches them (E3.50). The
        hand of the resident – a button or switch – is no other system (E4.20), nor is a signal
        (E3.52)."""
        out: set[str] = set()
        for reading in self.readings.values():
            if reading.automation.enabled and reading.hand is None and not reading.signal:
                out |= reading.holds
        return out

    def signals(self) -> set[str]:
        """The automations that give a sign with a lamp (E3.52)."""
        return {e for e, r in self.readings.items() if r.signal}

    def rest_after(self, automation_id: str | None) -> timedelta:
        """How long HouseMind keeps off a lamp this signal just changed (E3.52): as long as the
        signal lasts; one that does not end by itself keeps the lamp until that lamp changes."""
        reading = self.readings.get(automation_id or "")
        if reading is None:
            return SIGNAL_MARGIN
        if not reading.automation.ends:
            return SIGNAL_LEFT_ON
        return timedelta(seconds=reading.automation.wait_s) + SIGNAL_MARGIN

    def controller_of(self, entity_id: str) -> str | None:
        for reading in sorted(self.readings.values(), key=lambda r: r.automation.name):
            if (
                reading.automation.enabled
                and reading.hand is None
                and not reading.signal
                and entity_id in reading.holds
            ):
                return reading.automation.name
        return None

    def hands(self) -> dict[str, Source]:
        """The automations that are the hand of the resident, and whose (E4.20)."""
        return {e: r.hand for e, r in self.readings.items() if r.hand is not None}

    def hand_switches(self) -> set[str]:
        """The switches and buttons of a hand that is on: the residents' own (E4.20)."""
        out: set[str] = set()
        for reading in self.readings.values():
            if reading.automation.enabled and reading.hand is not None:
                out |= reading.switches
        return out

    def lamp_switches(self, lamps_of: Callable[[Reading], set[str]]) -> set[str]:
        """The switches people work another lamp with (E5.32): flipped, a hand that is on
        works a lamp somewhere else. Not one the same automation also works, and not two
        switches that only follow each other – there is no other lamp at the end of it."""
        hands = self.hand_switches()
        out: set[str] = set()
        for reading in self.readings.values():
            if not reading.automation.enabled or reading.hand is None:
                continue
            # Also an on/off sensor of which a person said that it is a button (E4.20).
            switches = {e for e in reading.switches if e.startswith(("switch.", "binary_sensor."))}
            if switches and (worked := lamps_of(reading)) - hands:
                out |= switches - worked
        return out

    def ways(self, model: HouseModel) -> dict[str, tuple[SwitchWay, tuple[str, ...]]]:
        """How each switch people work a lamp with does that (E5.34), and what it works: the
        lamps and groups as its automation names them. Not for one two automations work with in
        a different way."""
        registry = {e.registry_id: e for e in model.entities.values()}
        out: dict[str, tuple[SwitchWay, tuple[str, ...]]] = {}
        mixed: set[str] = set()
        flips: dict[str, list[HAFlip]] = {}
        for reading in self.readings.values():
            if not reading.automation.enabled or reading.hand is None:
                continue
            for flip in reading.automation.flips:
                entity = _entity(model, registry, flip.entity)
                if entity is not None and entity.entity_id in reading.switches:
                    flips.setdefault(entity.entity_id, []).append(flip)
        for switch, found in flips.items():
            for flip in _sides_together(found):
                named: list[str] = []
                for step in flip.on or ():
                    named += self._named(step, model, registry)
                way = way_of(flip, lambda s: _targets(s, model, registry)[0], _MESSAGES)
                before = out.get(switch)
                if way is None or (before is not None and before[0] is not way):
                    mixed.add(switch)
                    continue
                lamps = (before[1] if before is not None else ()) + tuple(named)
                out[switch] = (way, tuple(dict.fromkeys(lamps)))
        return {e: way for e, way in out.items() if e not in mixed}

    def _theirs(self) -> list[Reading]:
        """What the residents have made: on, or off only because HouseMind does it now."""
        return [
            reading
            for entity_id, reading in self.readings.items()
            if reading.automation.enabled or self.status.get(entity_id) is Status.TURNED_OFF
        ]

    def by_door(self, model: HouseModel) -> tuple[set[str], set[str]]:
        """The rooms where an automation puts the lamp on, and those where one puts it off, as
        a door of that room opens (E5.34)."""
        registry = {e.registry_id: e for e in model.entities.values()}
        comes: set[str] = set()
        goes: set[str] = set()
        for reading in self._theirs():
            if not reading.devices_only or not reading.acts:
                continue
            opening = [
                t
                for t in reading.automation.triggers
                if "opening_on" in trigger_kinds(t, model, registry)
            ]
            doors = trigger_areas(tuple(opening), model, registry) if opening else set()
            for entity_id, does in reading.acts:
                area = model.area_of(entity_id)
                if area is not None and area.id in doors:
                    (comes if does == "turn_on" else goes).add(area.id)
        return comes, goes

    def burn_limits(self, model: HouseModel) -> dict[str, float]:
        """How long the lamps of a room may burn (E5.34), in seconds: an automation that does
        nothing but put them out once they have been on for so long – on, or switched off
        because HouseMind does it now."""
        registry = {e.registry_id: e for e in model.entities.values()}
        out: dict[str, float] = {}
        for reading in self._theirs():
            automation = reading.automation
            if not reading.devices_only or automation.conditions or not reading.acts:
                continue
            if any(does != "turn_off" for _, does in reading.acts):
                continue
            worked = {e for e, _ in reading.acts}
            burning = worked | self.hand_switches()
            long = [
                t.for_s or 0.0
                for t in automation.triggers
                if t.platform in ("state", "device")
                and t.to in ("on", "turned_on")
                and (t.for_s or 0.0) >= 60
                and t.entity_ids
                and all(
                    (e := _entity(model, registry, ref)) is not None and e.entity_id in burning
                    for ref in t.entity_ids
                )
            ]
            if not long or len(long) != len(automation.triggers):
                continue
            for area in {a.id for e in worked if (a := model.area_of(e)) is not None}:
                out[area] = min(out.get(area, max(long)), max(long))
        return out

    @staticmethod
    def _named(step: HAStep, model: HouseModel, registry: dict[str, Entity]) -> list[str]:
        """What a step works, each lamp once: a group instead of the lamps in it."""
        if step.action.partition(".")[0] in _MESSAGES:
            return []
        targets, _ = _targets(step, model, registry)
        inside = {m for g in targets for m in model.groups.get(g, ())}
        return sorted(targets - inside)

    def freed(self) -> set[str]:
        """What HouseMind may operate since a press counts as a person whatever it operates,
        and a device is no button of its own (E4.20): only what no other automation that is on
        still holds, and no one's own switch."""
        out: set[str] = set()
        for reading in self.readings.values():
            if reading.automation.enabled and reading.hand is not None:
                out |= reading.freed
        return out - self.controlled() - self.hand_switches()

    def turned_off(self) -> list[str]:
        return sorted(e for e, s in self.status.items() if s is Status.TURNED_OFF)
