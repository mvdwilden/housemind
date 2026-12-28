"""Doing what a person asks Vesta (E10.44, E10.45, B-535): their hand.

The devices come from what the sentence names – rooms, a floor, the whole house, kinds of
device or named devices – as the house knows them: a lamp is what has the function lamp (design
51), a group that steers its lamps is the group (E3.28), a status light or a setting is never a
lamp, and a garage door or gate only when named. Only what Home Assistant gives Assist to control
(its own list, or what it gives by default). Each device gets the Home Assistant action for what
was asked, when the device can do it. Big things wait for a yes: the whole house, more than six
devices, more than one floor, heating off or more than two degrees different, and what runs long
or costs (an appliance, a vacuum, a script, the boiler). Then every action goes through the gate
as the person's own (``Layer.PERSON``); what follows counts as their hand, so HouseMind learns
from it and keeps off it for a while.
"""

from __future__ import annotations

import asyncio
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from housemind.brain.rhythm import daily_words
from housemind.knowledge.words import has_word
from housemind.safety.gate import ActionRequest, Decision, Layer, Outcome

if TYPE_CHECKING:
    from housemind.brain.orb.understand import Intent, Understanding
    from housemind.core.model import Entity

# What Home Assistant gives Assist by default, when its own list cannot be read.
DEFAULT_EXPOSED = frozenset(
    {
        "climate",
        "cover",
        "fan",
        "humidifier",
        "light",
        "media_player",
        "scene",
        "switch",
        "vacuum",
        "water_heater",
    }
)
# A kind without a function in the house yet: its domain.
KIND_DOMAINS = {
    "lamp": ("light",),
    "cover": ("cover",),
    "room_climate": ("climate",),
    "fan": ("fan",),
    "player": ("media_player",),
    "vacuum": ("vacuum",),
    "lock": ("lock",),
    "appliance_start": (),
}
LONG_RUNNING = frozenset({"appliance_start", "vacuum"})
LONG_DOMAINS = frozenset({"script", "water_heater", "vacuum", "alarm_control_panel"})
MANY = 6  # more devices than this: first a yes
DEGREES = 2.0  # more than this different: first a yes
STEP_C = 1.0  # warmer, colder
STEP_PCT = 25  # lighter, darker
NEAR_WISH_C = 2.0  # this near the wish the room itself does not say: heat or cool
ROOM_WISH_C = 21.0  # when a device that is off does not say what it was set to
UNAVAILABLE = ("unavailable", "unknown")
# What shows at once that it did it. A motor, a television or a radiator takes its time.
AT_ONCE = frozenset({"light", "switch", "fan", "humidifier", "input_boolean"})
SEEN_S = 2.0  # she waits at most this long for it before she answers
LOOK_S = 0.05
SET_POSITION = 4  # cover feature: a position
COLOR_MODES_DIM = frozenset(
    {"brightness", "color_temp", "hs", "xy", "rgb", "rgbw", "rgbww", "white"}
)


@dataclass(slots=True)
class Step:
    """One device, one Home Assistant action."""

    entity_id: str
    action: str
    data: dict[str, Any]
    area_id: str | None
    state: str  # what it is afterwards, in words: on, off, open, closed, or "set"
    already: bool = False


@dataclass(slots=True)
class Result:
    done: list[Step] = field(default_factory=list)
    already: list[Step] = field(default_factory=list)
    failed: list[Step] = field(default_factory=list)
    refused: list[tuple[Step, str]] = field(default_factory=list)  # with the gate's reason
    decisions: list[int] = field(default_factory=list)
    waiting: list[Step] = field(default_factory=list)  # asked, and nothing changed yet


class Hands:
    def __init__(self, hm: Any) -> None:
        self.hm = hm
        self._was_on: dict[str, str] = {}  # the mode a thermostat had before Vesta put it off

    # -- which devices -----------------------------------------------------------------

    def exposed(self, entity: Entity) -> bool:
        known = self.hm.assist_exposed
        if known is not None:
            return entity.entity_id in known
        return entity.domain in DEFAULT_EXPOSED

    def _usable(self, entity: Entity) -> bool:
        states = self.hm.world.states if self.hm.world else {}
        state = states.get(entity.entity_id)
        return not (
            entity.hidden
            or entity.disabled
            or entity.entity_category
            or state is None
            or state.state in UNAVAILABLE
        )

    def _of_kind(self, entity: Entity, kind: str) -> bool:
        functions = self.hm.world.functions if self.hm.world else {}
        function = functions.get(entity.entity_id)
        if function is not None:
            return bool(function == kind)
        return entity.domain in KIND_DOMAINS.get(kind, ())

    def area_of(self, entity_id: str) -> str | None:
        area = self.hm.names.area_of(entity_id)
        return str(area) if area is not None else None

    def _in_place(self, entity_id: str, intent: Intent) -> bool:
        if intent.everywhere or not intent.place:
            return True  # a place that is named goes before "all": Orb.read (E10.43)
        area = self.area_of(entity_id)
        if area is None:
            return False
        if area in intent.areas:
            return True
        floor = self.hm.model.areas[area].floor_id if area in self.hm.model.areas else None
        return floor is not None and floor in intent.floors

    def devices(self, intent: Intent) -> list[str]:
        """The devices a command is about: named ones, or of its kinds in its place – a group
        that steers its lamps instead of those lamps."""
        model = self.hm.model
        named = [
            e
            for e in intent.entities
            if e in model.entities and (not intent.same or self._in_place(e, intent))
        ]
        if intent.entities and not intent.kinds:
            return named
        # "Alle lampen" is never a door, an oven, or what may be one (E9.3): only by its name.
        # Off is always allowed: it opens nothing.
        guarded = self.hm.gate.state.guarded if self.hm.gate else None
        never = guarded.every if guarded else frozenset()
        if guarded and intent.action == "off":
            never -= guarded.unsure
        found: list[str] = []
        screens: list[str] = []
        for kind in intent.kinds:
            for entity in model.entities.values():
                if entity.entity_id in never or not self._usable(entity):
                    continue
                if entity.entity_id in model.groups:
                    continue  # a group comes in through its lamps
                if not self._of_kind(entity, kind) or not self._in_place(entity.entity_id, intent):
                    continue
                steering = model.steered_by.get(entity.entity_id)
                chosen = steering if steering and steering in model.entities else entity.entity_id
                into = screens if self.hm.a_screen(chosen) else found
                if chosen not in into and chosen not in named:
                    into.append(chosen)
        if (found or named) and intent.kind != "ask":
            # "Alle gordijnen open", "alles dicht": a sunscreen only goes in with the rest, and
            # only when somebody said which way that is (E6.5).
            sides = self.hm.skills.rolled_up if self.hm.skills else {}
            screens = [e for e in screens if intent.action == "close" and e in sides]
        return named + sorted(found) + sorted(screens)

    def screens_meant(
        self, intent: Intent, text: str, lang: str, understanding: Understanding
    ) -> list[str]:
        """The sunscreens this sentence is about, when it is about nothing else (E6.5)."""
        hm = self.hm
        screens = [e for e in hm._screens() if self._usable(e)]
        if not screens or set(intent.kinds) - {"cover"}:
            return []
        if self._other_kinds(intent.said or text, lang, understanding):
            return []  # "doe de lamp bij het zonnescherm uit"
        words = [w.removeprefix("*") for w in daily_words(hm.languages, "awning")]
        # What says little – "screen", "canopy" – only in the language that is spoken: an English
        # "screen" is a tablet on the wall.
        broad = understanding.words(lang, "daily_words.sunscreen")
        if intent.kinds and intent.entities:
            if "cover" in understanding.kinds(self.but_screens(text), lang):
                return []  # "het zonnescherm en de gordijnen"
        if intent.entities:
            out: dict[str, None] = {}
            for entity_id in intent.entities:
                for one in hm.model.groups.get(entity_id) or (entity_id,):
                    if not hm.a_screen(one):
                        return []
                    out.setdefault(one)
            return list(out)
        if not has_word(text, words):
            # "De zonwering", "le store": when nothing else here is called that.
            named = [w for w in understanding.words(lang, "orb.kinds.cover") if has_word(text, [w])]
            said = [w for w in broad if has_word(text, [w])]
            said += [w for w in named if any(self._called(e, [w]) for e in screens)]
            others = (
                e
                for e in hm.model.entities.values()
                if e.domain == "cover" and not hm.a_screen(e.entity_id)
            )
            if not said or any(self._called(e, said) for e in others):
                return []
            rest = self.but_screens(understanding.screen_way(text, lang))
            if intent.kind == "ask" and understanding.left(rest, lang):
                return []  # "can I turn the text on the screen up?"
        return sorted(e.entity_id for e in screens if self._in_place(e.entity_id, intent))

    def _screen_words(self) -> list[str]:
        listed = ("awning", "sunscreen")
        words = {w.removeprefix("*") for k in listed for w in daily_words(self.hm.languages, k)}
        return sorted(words, key=len, reverse=True)

    def but_screens(self, text: str) -> str:
        """The sentence without the words for a sunscreen."""
        left = text.lower()
        for word in self._screen_words():
            left = re.sub(rf"{re.escape(word)}(?!\w)", " ", left)
        return left.strip()

    def _other_kinds(self, text: str, lang: str, understanding: Understanding) -> list[str]:
        kinds = understanding.kinds(self.but_screens(text), lang)
        return [kind for kind in kinds if kind != "cover"]

    def beside_a_screen(self, intent: Intent, lang: str, understanding: Understanding) -> None:
        """ "Doe de lamp bij het zonnescherm uit": the sunscreen says which lamp. With one there it
        is that one; else she does not know which one is meant, and the sunscreen stays (E6.5)."""
        if intent.kinds or not intent.entities or not all(map(self.hm.a_screen, intent.entities)):
            return
        kinds = self._other_kinds(intent.said, lang, understanding)
        if not kinds:
            return
        areas = [a for e in intent.entities if (a := self.area_of(e)) is not None]
        called = next((w for w in self._screen_words() if has_word(intent.said, [w])), None)
        called = called or str(self.hm.names.device(intent.entities[0], lang))
        intent.entities, intent.kinds = [], kinds
        intent.areas = intent.areas or list(dict.fromkeys(areas))
        if len(self.devices(intent)) != 1:
            intent.unknown = called

    def _called(self, entity: Entity, words: list[str]) -> bool:
        return has_word(self.hm.model.words_of(entity), words)

    def as_said(self, entity_id: str, state: str) -> str:
        """How people say it stands: out is open and in is shut, also on a motor that has it the
        other way round (E6.5)."""
        skills = self.hm.skills
        if skills is None or skills.rolled_up.get(entity_id) is not False:
            return state
        return {"open": "closed", "closed": "open"}.get(state, state)

    def screen_waits(self, steps: list[Step]) -> str | None:
        """Why the weather, or not knowing which way is in, keeps a sunscreen of these in."""
        for one in steps:
            if one.already or not one.entity_id.startswith("cover."):
                continue
            request = ActionRequest(
                Layer.PLANNER, one.entity_id, one.action, dict(one.data), area_id=one.area_id
            )
            why: str | None = self.hm._screen_waits(request)
            if why is not None:
                return why
        return None

    def perhaps_doors(self, intent: Intent) -> list[str]:
        """What a command for lamps leaves alone because it may as well be a door, until an
        administrator says what it is (E9.3): she says so, and not that there is no lamp."""
        if self.hm.gate is None or intent.entities or intent.everywhere:
            return []
        return sorted(
            e
            for e in self.hm.gate.state.guarded.unsure
            if (entity := self.hm.model.entities.get(e)) is not None
            and self._usable(entity)
            and any(self._of_kind(entity, kind) for kind in intent.kinds)
            and self._in_place(e, intent)
        )

    def rooms_with(self, intent: Intent) -> list[str]:
        """The rooms that have something of the command's kinds, to ask which one is meant:
        first where it would change something and someone is, then where it would change
        something ("aan": where the light is off), then the rest."""
        hm = self.hm
        snapshot = hm.world.look(hm.clock.now()) if hm.world else None
        ranked: dict[str, int] = {}
        for entity_id in self.devices(_anywhere(intent)):
            area = self.area_of(entity_id)
            if area is None:
                continue
            one = self.step(entity_id, intent) if intent.action else None
            rank = 2 if one is None or one.already else 1
            if rank == 1 and snapshot is not None and snapshot.occupied(area):
                rank = 0
            ranked[area] = min(rank, ranked.get(area, 3))
        lang = hm._language()
        return sorted(ranked, key=lambda a: (ranked[a], hm.names.room(a, lang)))

    def never(self, one: Step, user_id: str | None) -> bool:
        """What the fixed limits never allow (a door, a lock, a garage, the alarm off), asked
        before anything else so she can say so plainly."""
        return self.why_not(one, user_id).startswith("hard_limit")

    def cannot(self, one: Step, user_id: str | None) -> bool:
        """HouseMind does this with no device of its kind: she says so, and does not first ask
        whether she shall."""
        return self.why_not(one, user_id) in ("action_not_allowed", "not_allowed")

    def why_not(self, one: Step, user_id: str | None) -> str:
        """What the gate would say to it now; empty when it may."""
        if self.hm.gate is None:
            return ""
        request = ActionRequest(
            Layer.PERSON, one.entity_id, one.action, dict(one.data), user_id=user_id
        )
        return str(self.hm.gate.evaluate(request).reason or "")

    # -- what to do with each ------------------------------------------------------------

    def step(self, entity_id: str, intent: Intent) -> Step | None:
        """The Home Assistant action for this device, or None when it cannot do this."""
        model, states = self.hm.model, self.hm.world.states
        entity = model.entities[entity_id]
        state = states.get(entity_id)
        now = state.state if state is not None else ""
        attrs = state.attributes if state is not None else {}
        domain, action, value = entity.domain, intent.action, intent.value
        area = self.area_of(entity_id)
        if intent.way is not None:
            # "20% omhoog", "2 graden omlaag", "hoger": from how it is now, by what it is.
            up = intent.way == "up"
            if domain == "light":
                action = "brighter" if up else "dimmer"
            elif domain == "climate":
                action = "warmer" if up else "colder"

        def make(service: str, data: dict[str, Any], after: str, already: bool) -> Step:
            return Step(entity_id, f"{domain}.{service}", data, area, after, already)

        switching = ("light", "switch", "fan", "media_player", "input_boolean", "humidifier")
        if action in ("on", "off") and domain == "climate":
            return self._heating(entity_id, action, now, attrs, make)
        if domain == "media_player" and action in ("pause", "stop", "play"):
            if action == "play":
                return make("media_play", {}, "playing", now == "playing")
            quiet = now in ("paused", "idle", "off", "standby")
            return make("media_pause", {}, "paused", quiet)
        if action in ("on", "off") and domain in (*switching, "water_heater"):
            off = now in ("off", "standby") if domain == "media_player" else now == "off"
            return make(f"turn_{action}", {}, action, off == (action == "off"))
        if action == "on" and domain in ("scene", "script"):
            return make("turn_on", {}, "on", False)
        part = value is not None or action in ("warmer", "colder")  # "hoger": a part of it
        screen = domain == "cover" and self.hm.a_screen(entity_id)
        turned = screen and self.as_said(entity_id, "open") == "closed"  # 100 is in, on this one
        further = intent.way is not None and part
        if domain == "cover" and intent.unit != "°":
            if further or (screen and intent.shut_by is not None):
                position = attrs.get("current_position")
                if not entity.supported_features & SET_POSITION:
                    return None
                if not isinstance(position, int | float):
                    position = 0 if now == "closed" else 100
                part_pct = int(value) if value is not None else STEP_PCT
                opens = intent.way == "up"
                if screen:  # up is in, and in is never further out (E6.5)
                    part_pct = part_pct if intent.shut_by is None else int(intent.shut_by)
                    opens = (intent.way == "down" and intent.shut_by is None) is not turned
                to = max(0, min(100, int(position) + (part_pct if opens else -part_pct)))
                return make("set_cover_position", {"position": to}, "set", to == position)
        if domain == "fan" and intent.way is not None and intent.unit != "°":
            speed = attrs.get("percentage")
            if not isinstance(speed, int | float):
                return None  # it has no speed to go up or down from
            part_pct = int(value) if value is not None else STEP_PCT
            to = max(0, min(100, int(speed) + (part_pct if intent.way == "up" else -part_pct)))
            return make("set_percentage", {"percentage": to}, "set", to == speed)
        if domain == "cover" and action in ("open", "close", "stop"):
            if action == "stop":
                return make("stop_cover", {}, "stopped", False)
            after = "open" if action == "open" else "closed"
            if self.as_said(entity_id, after) != after:  # out is 'closed' on this sunscreen
                action = "close" if action == "open" else "open"
            there = self.as_said(entity_id, after)
            return make(f"{action}_cover", {}, after, now in (there, f"{action}ing"))
        if domain == "vacuum" and action in ("on", "off", "stop"):
            service = {"on": "start", "off": "return_to_base", "stop": "stop"}[action]
            return make(service, {}, action, False)
        if domain == "lock" and action in ("close", "open"):
            service = "lock" if action == "close" else "unlock"  # unlocking: the fixed limit
            return make(service, {}, "locked" if action == "close" else "unlocked", False)
        if domain == "valve" and action in ("open", "close"):
            return make(f"{action}_valve", {}, "open" if action == "open" else "closed", False)
        if domain == "climate":
            current = attrs.get("temperature")
            target: float | None = None
            if action == "set" and value is not None and intent.unit != "%":
                target = value
            elif action in ("warmer", "colder") and isinstance(current, int | float):
                more = value if value is not None and intent.unit != "%" else STEP_C
                target = float(current) + (more if action == "warmer" else -more)
            if target is None:
                return None
            same = isinstance(current, int | float) and abs(float(current) - target) < 0.1
            return make("set_temperature", {"temperature": target}, "set", same)
        if domain == "light" and action in ("set", "brighter", "dimmer"):
            modes = set(attrs.get("supported_color_modes") or [])
            if modes and not modes & COLOR_MODES_DIM:
                return None  # only on and off
            level = attrs.get("brightness")
            if isinstance(level, int | float):
                pct = round(float(level) * 100 / 255)
            else:
                pct = 100 if now == "on" else 0  # on without a level: full
            if action == "set" and value is not None and intent.unit != "°":
                target_pct = int(value)
                if target_pct <= 0:  # "op 0%"
                    return make("turn_off", {}, "off", now == "off")
            elif action == "dimmer" and now != "on":
                return make("turn_off", {}, "off", True)  # it is off: no darker than that
            elif action in ("brighter", "dimmer"):
                base = pct if now == "on" else 0
                more = int(value) if value is not None and intent.unit != "°" else STEP_PCT
                target_pct = base + (more if action == "brighter" else -more)
            else:
                return None
            target_pct = max(1, min(100, target_pct))
            return make(
                "turn_on", {"brightness_pct": target_pct}, "set", now == "on" and pct == target_pct
            )
        if domain == "cover" and action == "set" and value is not None and intent.unit != "°":
            if not entity.supported_features & SET_POSITION:
                return None
            position = max(0, min(100, int(value)))
            position = 100 - position if turned else position
            same = attrs.get("current_position") == position
            return make("set_cover_position", {"position": position}, "set", same)
        if domain == "fan" and action == "set" and value is not None:
            return make("set_percentage", {"percentage": int(value)}, "set", False)
        return None

    def _heating(
        self,
        entity_id: str,
        action: str,
        now: str,
        attrs: dict[str, Any],
        make: Callable[[str, dict[str, Any], str, bool], Step],
    ) -> Step | None:
        """The heating off, and on again (E10.44): the mode the device has for it – off, and then
        the mode it had before that. A radiator valve without a mode off cannot. One that heats
        and cools, and of which nobody knows how it was on, does what the room needs now."""
        modes = [str(m) for m in attrs.get("hvac_modes") or []]
        if "off" not in modes:
            return None
        if action == "off":
            if now != "off":
                self._was_on[entity_id] = now
            return make("set_hvac_mode", {"hvac_mode": "off"}, "off", now == "off")
        before = self._was_on.get(entity_id)
        if "cool" in modes and "heat" in modes:
            usual = self._heat_or_cool(entity_id, before, attrs)
        else:
            usual = [before, "heat", "heat_cool", "auto", "cool"]
        mode = next((m for m in usual if m in modes and m != "off"), None)
        if mode is None:
            return None
        return make("set_hvac_mode", {"hvac_mode": mode}, "on", now != "off")

    def _heat_or_cool(
        self, entity_id: str, before: str | None, attrs: dict[str, Any]
    ) -> list[str | None]:
        """The modes for one that does both, the best first. What it did before counts as long as
        the room does not ask for the other: off while cooling in August, it does not cool in
        December. Near the wish the weather says which it is."""
        wish, warm = attrs.get("temperature"), self._room_warmth(entity_id, attrs)
        wish = wish if isinstance(wish, int | float) else ROOM_WISH_C
        off = 0.0 if warm is None else warm - wish  # above the wish
        if before is not None and before not in ("heat", "cool"):
            return [before, "heat_cool", "auto", "cool" if off > 0 else "heat"]
        if abs(off) >= NEAR_WISH_C:
            return ["cool" if off > 0 else "heat"]
        world, energy = self.hm.world, self.hm.energy
        outside = energy.outdoor(world.states) if world is not None and energy else None
        season = None if outside is None else "cool" if outside > wish - 3 else "heat"
        sure = season if outside is not None and not 10 <= outside <= 25 else None
        return [sure, before, season, "heat_cool", "auto", "cool" if off > 0 else "heat"]

    def _room_warmth(self, entity_id: str, attrs: dict[str, Any]) -> float | None:
        """How warm it is there: by the room, else by the device itself."""
        area, world = self.area_of(entity_id), self.hm.world
        if area is not None and world is not None:
            if (known := self.hm.temperatures.of_room(area, world.states)) is not None:
                return float(known)
        own = attrs.get("current_temperature")
        return float(own) if isinstance(own, int | float) else None

    def was_on(self) -> dict[str, str]:
        """How each device was that Vesta put off, to keep over a restart."""
        return dict(self._was_on)

    def restore_was_on(self, kept: dict[str, str]) -> None:
        self._was_on = {**kept, **self._was_on}

    def as_it_works(self, entity_id: str, action: str, data: dict[str, Any]) -> Step | None:
        """What an AI asked for, as this device does it: "climate.turn_off" is its mode off."""
        from housemind.brain.orb.understand import Intent

        if action in ("climate.turn_off", "climate.turn_on"):
            return self.step(entity_id, Intent(kind="do", action=action.rpartition("_")[2]))
        after = {
            "media_player.media_pause": "paused",
            "media_player.media_stop": "stopped",
            "media_player.media_play": "playing",
        }.get(action)
        if action == "climate.set_hvac_mode":
            after = "off" if data.get("hvac_mode") == "off" else "on"
        if after is None:
            return None
        return Step(entity_id, action, dict(data), self.area_of(entity_id), after)

    def needs_yes(self, intent: Intent, steps: list[Step]) -> bool:
        """The whole house, many devices, more than one floor, heating off or far from now, or
        something that runs long or costs: first a yes (E10.44)."""
        todo = [s for s in steps if not s.already]
        if not todo:
            return False
        areas = self.hm.model.areas
        floors = {areas[s.area_id].floor_id for s in todo if s.area_id in areas}
        if len(todo) > MANY or ((intent.everywhere or len(floors) > 1) and len(todo) > 2):
            return True  # the whole house, more than one floor or many – not one or two lamps
        functions = self.hm.world.functions if self.hm.world else {}
        for one in todo:
            domain = one.action.split(".", 1)[0]
            if domain in LONG_DOMAINS or functions.get(one.entity_id) in LONG_RUNNING:
                return True
            if domain == "climate" and one.state == "off":
                return True
            if one.state == "off" and self._keeps_food(one.entity_id):
                return True  # what keeps the food good: never at one word
            if one.action == "climate.set_temperature":
                state = self.hm.world.states.get(one.entity_id)
                now = state.attributes.get("temperature") if state is not None else None
                target = one.data.get("temperature")
                if isinstance(now, int | float) and isinstance(target, int | float):
                    if abs(float(target) - float(now)) > DEGREES:
                        return True
        return False

    def _keeps_food(self, entity_id: str) -> bool:
        entity = self.hm.model.entities.get(entity_id)
        words = daily_words(self.hm.languages, "fridge")
        return entity is not None and has_word(self.hm.model.words_of(entity), words)

    # -- doing it ------------------------------------------------------------------------

    async def run(self, steps: list[Step], user_id: str | None, channel: str) -> Result:
        """Each step through the gate as the person's own; what follows is their hand."""
        hm = self.hm
        result = Result()
        batch = secrets.token_hex(4)
        tracker = getattr(hm.ha, "tracker", None)
        asked: list[tuple[Step, Decision]] = []
        for one in steps:
            if one.already:
                result.already.append(one)
                continue
            members = list(hm.model.groups.get(one.entity_id, ()))
            if tracker is not None:
                tracker.on_behalf(
                    [one.entity_id, *members], 120 if one.entity_id.startswith("cover.") else 30
                )
            request = ActionRequest(
                Layer.PERSON,
                one.entity_id,
                one.action,
                dict(one.data),
                reason="person:vesta",
                area_id=one.area_id,
                created_at=hm.clock.now(),
                user_id=user_id,
                facts={"orb": batch, "channel": channel},
            )
            previous = hm.world.states.get(one.entity_id) if hm.world else None
            decision: Decision = await hm.gate.submit(request)
            decision_id = await hm.sending.record(decision, previous)
            if decision.outcome is Outcome.EXECUTED:
                result.done.append(one)
                asked.append((one, decision))
                if decision_id:
                    result.decisions.append(decision_id)
            elif decision.outcome is Outcome.FAILED:
                result.failed.append(one)
            else:
                result.refused.append((one, decision.reason or ""))
        await self._seen(asked, result)
        await hm._notify()
        return result

    async def _seen(self, asked: list[tuple[Step, Decision]], result: Result) -> None:
        """What a lamp or plug really did: Home Assistant's yes only says that the order was
        valid (E1.8). What does not show within a moment is not told as done (E10.46)."""
        hm = self.hm

        def silent(decision: Decision) -> bool:
            still = hm.sending.waiting_for.get(decision.request.entity_id)
            return still is not None and still.decision is decision

        asked = [(s, d) for s, d in asked if s.entity_id.split(".", 1)[0] in AT_ONCE]
        for _ in range(round(SEEN_S / LOOK_S)):  # the real time: someone waits for her answer
            if not any(silent(d) for _, d in asked):
                break
            await asyncio.sleep(LOOK_S)
        for one, decision in asked:
            failed = hm.sending.last_not_done.get(one.entity_id)
            if failed is not None and failed.request is decision.request:
                result.failed.append(one)
            elif silent(decision):
                result.waiting.append(one)
            else:
                continue
            result.done.remove(one)


def _anywhere(intent: Intent) -> Intent:
    from dataclasses import replace

    return replace(intent, areas=[], floors=[], everywhere=True)
