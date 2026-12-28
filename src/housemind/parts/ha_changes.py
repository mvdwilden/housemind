"""Home Assistant restarting, updating and changing (H7.4, H7.5): reading the house again –
rooms, devices, groups and roles –, the self-check after an update, coming back after the
connection was lost, and catching up at the start (QA 2, M-28, M-29)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from housemind.brain import groups, history, security
from housemind.brain.appliances import Appliances
from housemind.brain.automations import (
    Automations,
)
from housemind.brain.automations import Status as AutomationStatus
from housemind.brain.house_knowledge import HouseKnowledge
from housemind.brain.household import Household
from housemind.brain.notify import (
    Kind,
    NotificationRouter,
    Person,
)
from housemind.brain.rhythm import alarm_sensors, daily_words
from housemind.brain.rules import RuleBook
from housemind.brain.scenes import (
    Scene,
)
from housemind.brain.skills import SkillEngine
from housemind.brain.speech import Speech, speakers, tts_engine
from housemind.brain.water import WaterWatch, flow_sensors, meters
from housemind.core.clock import Clock
from housemind.core.model import Entity, HouseModel, Source, StateChange
from housemind.energy.manager import EnergyManager
from housemind.energy.setup import energy_words
from housemind.ha.adapter import HAConfig, HomeAssistant, Installation
from housemind.i18n.catalog import Languages
from housemind.knowledge.area_roles import (
    PASSING_ROLES,
    SLEEPING_ROLES,
    WHOLE,
    area_role,
    role_words,
)
from housemind.knowledge.catalog import Catalog
from housemind.knowledge.compat import Compatibility
from housemind.knowledge.matcher import recognise
from housemind.memory import moving
from housemind.memory.database import Database
from housemind.parts import Part, own_voice
from housemind.safety.gate import SafetyGate
from housemind.safety.hard_limits import find_guarded, load_guard_words
from housemind.world.boxes import BOX_ROLES
from housemind.world.climate import Temperatures, sort_temperatures
from housemind.world.coverings import AWNING_CLASS, apply_awnings
from housemind.world.detectors import WORDS as DETECTOR_WORDS
from housemind.world.heads import PeopleWords
from housemind.world.openings import door_ways, house_openings
from housemind.world.taps import GAS_WORDS, apply_taps, tap_kinds
from housemind.world.world import World, WorldState
from housemind.world.zones import open_spaces, sort_zones

if TYPE_CHECKING:
    from housemind.brain.daylight import DaylightBook
    from housemind.runtime import Paths, Status

_LOGGER = logging.getLogger(__name__)

# Domains where HA can make a group whose members HouseMind then handles one by one.
GROUPABLE = frozenset({"light", "switch", "cover", "fan", "lock", "valve", "media_player"})
RECOVER_S = 60  # coming back after HA was away may take this long; then the next tick tries again
UNTESTED_TRIAL = timedelta(hours=24)
NO_PHONE_WORD = timedelta(hours=24)  # nobody could be followed for this long: one word (E3.31)
INSTALL_AGAIN = timedelta(hours=24)  # how Home Assistant is installed: read once a day (E13.3)


def _readable(entity_id: str) -> str:
    """A name from a code, when nothing better is known: "light.reading_lamp" → "Reading lamp"."""
    words = entity_id.split(".", 1)[-1].replace("_", " ").strip()
    return words[:1].upper() + words[1:]


class HAChangesPart(Part):
    """Home Assistant restarting, updating and changing (H7.4, H7.5): reading the house again –"""

    if TYPE_CHECKING:  # what this part uses of HouseMind (it is mixed into HouseMind)
        daylight: DaylightBook
        paths: Paths
        _alarm_sensors: list[str]

        async def _emergencies_now(self) -> None: ...

        _history_seen: set[str]
        _measurements_changed: Any
        _model_dirty: datetime | None

        async def _notify(self) -> None: ...
        async def _on_change(self, change: StateChange) -> None: ...

        _own_scenes: list[Scene]

        async def _raise(
            self,
            kind: Kind,
            topic: str,
            text_key: str,
            params: dict[str, Any],
            snapshot: WorldState,
            concerns: str = "home",
            actions: tuple[tuple[str, str], ...] = (),
            safety: bool = False,
            push: dict[str, str] | None = None,
        ) -> int | None: ...

        _raised: dict[str, tuple[Kind, str, datetime]]

        async def _refresh_labels(self) -> None: ...
        async def _apply_label_roles(self) -> None: ...
        def curtain_words(self) -> list[str]: ...

        _opener_covers: set[str]
        _people_words: PeopleWords
        _taps_given: dict[str, str]
        _any_tap: tuple[str, ...]
        _knowledge_roles: dict[str, str]

        def sure_lamps(self) -> tuple[set[str], set[str]]: ...
        def _cooking_roles(self) -> None: ...

        _refresh_orb: Any

        async def _resolve(self, topic: str) -> None: ...
        def tidy_connected(self) -> None: ...

        _sync_automations: Any
        _z2m_members: dict[str, list[str]]
        area_roles: dict[str, str]
        assist_exposed: set[str] | None
        automations: Automations
        catalog: Catalog
        clock: Clock
        compatibility: Compatibility
        config: HAConfig | None
        db: Database
        energy: EnergyManager | None
        gate: SafetyGate | None
        ha: HomeAssistant
        history_status: history.HistoryStatus
        appliances: Appliances | None
        household: Household | None
        installation: Installation | None
        _install_read: datetime | None
        _no_phone_since: datetime | None
        _no_push_since: datetime | None
        _people: list[Person]
        router: NotificationRouter | None
        activated: bool
        knowledge: HouseKnowledge
        languages: Languages
        model: HouseModel
        openings: set[str]
        doors_inside: frozenset[str]
        doors_unsure: frozenset[str]
        restart_requested: asyncio.Event
        safe_mode: str | None

        def _use_config(self, config: HAConfig) -> None: ...
        def place(self) -> tuple[float, float] | None: ...

        rules: RuleBook
        self_check: dict[str, Any]
        skills: SkillEngine | None
        speech: Speech

        def start_history(self) -> bool: ...

        status: Status
        temperatures: Temperatures
        water: WaterWatch
        world: World | None

    async def _load_area_roles(self) -> None:
        """What each room is: what a person said, else what its name says. A room whose name
        did not change keeps the kind it had: HouseMind knowing more words after an update is no
        reason for another light and temperature there. One it did not know can get a kind."""
        words = role_words(self.languages)
        stored = {r["area_id"]: r for r in await self.db.fetchall("SELECT * FROM areas")}
        for area in self.model.areas.values():
            row = stored.get(area.id)
            if row is not None and row["role_source"] == "person" and row["role"]:
                self.area_roles[area.id] = str(row["role"])
                continue
            had = str(row["role"] or "") if row is not None and row["name"] == area.name else ""
            self.area_roles[area.id] = had if had in words else area_role(area, words)
            await self.db.execute(
                "INSERT INTO areas(area_id, name, floor_id, role, role_source) "
                "VALUES(?,?,?,?, 'auto') ON CONFLICT(area_id) DO UPDATE SET "
                "name = excluded.name, floor_id = excluded.floor_id, role = CASE "
                "WHEN areas.role_source = 'person' THEN areas.role ELSE excluded.role END",
                (area.id, area.name, area.floor_id, self.area_roles[area.id]),
            )
        if self.world is not None:  # rooms people walk through: a sign near pets (E3.36)
            ways = {a for a, r in self.area_roles.items() if r in PASSING_ROLES}
            self.world.occupancy.ways = ways

    async def _on_connection(self, connected: bool) -> None:
        """Lost: do nothing new and show "let op". Back: look at the house again, then the
        self-check, because HA may have been updated (E13.15, E13.16)."""
        if not connected:
            self.status.ha_lost = self.clock.now()
            _LOGGER.warning("No connection to Home Assistant; doing nothing new until it is back")
            self._refresh_orb()
            await self._notify()
            return
        self.tidy_connected()  # what is broken counts from 10 minutes later (B-238)
        await self._recover()

    async def _recover(self) -> None:
        """Back: read the house again. Fails that, or takes it longer than RECOVER_S, then
        HouseMind stays careful and the next tick tries again (M-29)."""
        try:
            async with asyncio.timeout(RECOVER_S):
                self._use_config(await self.ha.ha_config())
                if self.world is not None:
                    self.world.location = self.place()
                await self._refresh_model()
        except Exception:
            _LOGGER.exception("Could not read the house again after the connection came back")
            return
        self.status.ha_lost = None
        await self._self_check()
        await self._emergencies_now()
        self._refresh_orb()
        await self._notify()

    async def _on_registry(self, _event: str) -> None:
        """A device was added, renamed or moved in HA: look again once it is quiet."""
        self._model_dirty = self.clock.now()

    async def _refresh_model(self) -> None:
        """Read the registries and states again, in place: what HouseMind knows about the
        house right now (modes, who is where, people winning) stays as it is."""
        assert self.world is not None and self.gate is not None
        fresh = await self.ha.load_model()
        if await self._other_ids(fresh):
            # What changed while it was away still counts: a detector that went quiet meanwhile
            # ends the emergency, and only then HouseMind starts anew.
            self.world.load_states(await self.ha.get_states())
            return
        for part in ("floors", "areas", "devices", "entities", "labels", "categories"):
            target = getattr(self.model, part)
            target.clear()
            target.update(getattr(fresh, part))
        await self._load_area_roles()
        self.world.load_states(await self.ha.get_states())
        if self.world.lux_cache is not None:
            self.world.lux_cache.clear()  # the house changed: find its light sensors again
        await self._read_z2m_groups()
        self._index_groups()
        self._opener_roles()  # right after: a group with a door or an oven in it steers nothing
        self.daylight.index()  # which lamps its groups name, as the house is now (E5.20)
        self.world.occupancy.index()
        self._alarm_sensors = alarm_sensors(self.model, daily_words(self.languages, "alarm"))
        self._sort_temperatures()
        self._sort_openings()
        self.world.prime(self.clock.now())
        security.rebuild(self._hm)
        new = set(history.entities_to_read(self._hm)) - self._history_seen
        if self.history_status.read_at and new:
            self.start_history()  # a new device: read again, all of it, so nothing counts twice
        self.speech.devices = speakers(self.model)
        self.speech.warn = speakers(self.model, warning=True)  # emergencies only (E10.49)
        self.speech.tts = tts_engine(self.model, self.world.states)
        await own_voice.refresh(self._hm)
        if self.energy is not None:
            await self.energy.refresh(self.model, self.world.states, energy_words(self.languages))
            self._energy_roles()
        await self._apply_label_roles()  # the lamps confirmed from a label (E3.14)
        configured = self.energy.setup.water if self.energy is not None else []
        self.water.meters = meters(self.model, self.world.states, configured)
        self.water.flows = flow_sensors(self.model, self.water.meters)
        if self.household is not None:
            self.household.index()
            if self.appliances is not None:
                self.appliances.index()
            self._cooking_roles()
        await self._sync_automations()
        await self._refresh_labels()
        self._measurements_changed = True
        if self.skills is not None:
            self.skills.forget()  # new devices, rooms or roles: find each room's devices again

    async def _other_ids(self, fresh: HouseModel) -> bool:
        """Someone gave a device another id in Home Assistant (E3.7). Everything HouseMind has in
        memory is by the old one, so it starts anew: with all of it on the new id (see
        ``memory/moving.py``). Until then it does not know the new id and leaves it alone. Not
        in the middle of an emergency or a test: then a moment later."""
        if self.safe_mode is not None:
            return False
        before = await self.db.get_setting(moving.IDS) or {}
        now = moving.ids_of(fresh.entities.values())
        ids = moving.moved(before, now)
        await self._hm.kept.note_places(fresh)  # perhaps a new device in the place of an old one
        if not ids or not await self.db.keeps(ids):
            if (known := {**before, **now}) != before:
                await self.db.set_setting(moving.IDS, known)
            return False
        if self.status.emergency is not None or self._hm.testing():
            self._model_dirty = self.clock.now()
        elif not self.restart_requested.is_set():
            _LOGGER.info("%s devices have another id in Home Assistant: starting anew", len(ids))
            self.restart_requested.set()
        return True

    async def _read_z2m_groups(self) -> None:
        """Zigbee2MQTT groups whose members HA does not list (older HA or Zigbee2MQTT): their
        members from Zigbee2MQTT's own retained list of groups, through HA's MQTT (E3.28)."""
        assert self.world is not None
        states = self.world.states

        def unlisted(e: Entity) -> bool:
            device = self.model.devices.get(e.device_id or "")
            attributes = states[e.entity_id].attributes if e.entity_id in states else {}
            return (
                groups.source_of(e, device, attributes) == "zigbee2mqtt"
                and groups.members_of(attributes) is None
            )

        missing = [e for e in self.model.entities.values() if e.domain in GROUPABLE and unlisted(e)]
        if not missing:
            self._z2m_members = {}
            return
        found = [groups.z2m_group(e, self.model.devices.get(e.device_id or "")) for e in missing]
        members: dict[str, list[str]] = {}
        # Every Zigbee2MQTT in the house, by the base topic it has (E3.28).
        for base in sorted({x[0] for x in found if x is not None} or {groups.Z2M}):
            raw = await self.ha.mqtt_retained(f"{base}/bridge/groups")
            members |= groups.z2m_members(raw, self.model, base)
        self._z2m_members = members

    def _index_groups(self) -> None:
        """Groups made in HA or in the radio network itself (E3.28). A group has priority over
        its lamps: a group in the radio network (Zigbee2MQTT, ZHA, Hue, deCONZ) first – the
        biggest one in one room, so a whole room goes in one radio message, much faster than
        lamp by lamp; then HA's own groups – the smallest one, as they bring no speed and only
        one call (lamps that mostly work together, like a dining table's). Its room is the
        lamps' room. A group over several rooms only gathers.

        Met rust laten (E3.29, the administrator's choice): a group ticked holds itself and
        everything in it – no group with any of that in it steers. Only a group over several
        rooms holds nothing but itself: it gathers lamps of other rooms, and one tick there
        made whole rooms stand still without anyone seeing it (B-518). A lamp ticked by itself
        is never addressed on its own, but a group that steers takes it along."""
        assert self.world is not None and self.gate is not None
        m = self.model
        m.groups.clear()
        m.group_area.clear()
        m.group_source.clear()
        raw: dict[str, list[str]] = {}
        for entity_id, state in self.world.states.items():
            if entity_id.split(".", 1)[0] not in GROUPABLE or not groups.is_group(state.attributes):
                continue
            entity = m.entities.get(entity_id)
            device = m.devices.get(entity.device_id or "") if entity else None
            m.group_source[entity_id] = groups.source_of(entity, device, state.attributes)
            members = groups.members_of(state.attributes) or self._z2m_members.get(entity_id, [])
            raw[entity_id] = [x for x in members if x != entity_id]
        for entity_id in self._z2m_members:
            if entity_id not in raw and entity_id in m.entities:
                m.group_source[entity_id] = "zigbee2mqtt"
                raw[entity_id] = list(self._z2m_members[entity_id])

        def leaves(group: str, seen: frozenset[str] = frozenset()) -> set[str]:
            out: set[str] = set()
            for member in raw.get(group, []):
                if member in raw and member not in seen:
                    out |= leaves(member, seen | {group})
                elif member in m.entities:
                    out.add(member)
            return out

        for group in raw:
            m.groups[group] = tuple(sorted(leaves(group)))
        several: set[str] = set()  # over several rooms: it only gathers
        for group, lamps in m.groups.items():
            rooms = {a.id for lamp in lamps if (a := m.area_of(lamp)) is not None}
            if len(rooms) == 1:
                m.group_area[group] = rooms.pop()
            elif rooms:
                several.add(group)
        ticked = self.gate.state.excluded
        m.held = {g for g in raw if g in ticked and g not in several}
        m.held |= {lamp for g in m.held for lamp in m.groups[g]}
        m.held |= {g for g in raw if m.groups[g] and set(m.groups[g]) <= m.held}
        m.left_alone = set(ticked) | m.held
        self._steer()

    def _steer(self) -> None:
        """Which group steers which lamps, from the groups and what is left alone. A group with
        something in it that may never go on or open (E9.3, E9.5) – a gate relay between the
        lamps of the hall – steers nothing: the gate refuses the whole of it, and its other
        lamps would never go on, not even at smoke. Those are addressed one by one. So are
        sunscreens (E6.5): each has a side of its own that is in, and a curtain goes open when
        a sunscreen has to stay in."""
        assert self.gate is not None
        m, guarded = self.model, self.gate.state.guarded.every
        screens = {
            e
            for e, one in m.entities.items()
            if one.domain == "cover" and one.device_class == AWNING_CLASS
        }
        for group, covers in m.groups.items():
            shown = m.entities.get(group)
            if shown is None or shown.hidden or not screens & set(covers):
                continue
            for e in covers:  # hidden behind their group in Home Assistant: here they count
                if (one := m.entities.get(e)) is not None and one.hidden:
                    m.entities[e] = replace(one, hidden=False)
                    m.forget_rooms()
        m.steered_by.clear()
        m.steering.clear()
        steering = [
            g
            for g in m.group_area
            if m.groups[g]
            and g not in m.held | guarded | screens
            and not set(m.groups[g]) & (m.held | screens)
        ]
        radio = sorted(
            (g for g in steering if m.group_source.get(g) in groups.RADIO),
            key=lambda g: (-len(m.groups[g]), g),
        )
        others = sorted(
            (g for g in steering if m.group_source.get(g) not in groups.RADIO),
            key=lambda g: (len(m.groups[g]), g),
        )
        for group in radio + others:
            lamps = m.groups[group]
            if not any(lamp in m.steered_by for lamp in lamps):
                for lamp in lamps:  # never overlapping: a lamp has one group that steers it
                    m.steered_by[lamp] = group
                m.steering.add(group)
        if self.skills is not None:
            self.skills.forget()  # which lamp a group steers decides what each room has (S1)

    def _sort_openings(self) -> None:
        """Doors and windows of the house, not of appliances or vehicles, and what presence may
        count, after an administrator excluded something – also the zones of presence sensors
        (E3.24). Where the rules doubted, what an administrator said holds (B-359)."""
        assert self.gate is not None
        excluded = self.gate.state.excluded
        decided = self.knowledge.decided("opening")
        words = self._opening_words()
        self.openings = house_openings(self.model, words, excluded, decided)
        zones = sort_zones(
            self.model,
            daily_words(self.languages, "zone"),
            daily_words(self.languages, "presence_words"),
            daily_words(self.languages, "bed"),
            self.gate.state.excluded,
        )
        ways = door_ways(
            self.model,
            self.openings,
            self.area_roles,
            daily_words(self.languages, "door_out"),
            daily_words(self.languages, "door_in"),
            [w.removeprefix(WHOLE) for w in role_words(self.languages)["outside"]],
            self.knowledge.decided("leads_out"),
            [*daily_words(self.languages, "a_window"), *self.languages.senses.get("window", ())],
            [*daily_words(self.languages, "a_door"), *self.languages.senses.get("door", ())],
        )
        self.doors_unsure = frozenset(e for e, out in ways.items() if out is None)
        self.doors_inside = frozenset(e for e, out in ways.items() if out is False)
        if self.skills is not None:
            self.skills.inner_doors = self.doors_inside | self.doors_unsure
            self.skills.openings = self.openings
            # A contact left alone is still there: its rule stays, and what it learned (E3.9).
            there = house_openings(self.model, words, None, decided)
            self.skills.openings_left = there & excluded
            self.skills.open_space = open_spaces(zones, self.model)
        if self.world is not None:
            self.world.doors = self._way_out()
            self.world.occupancy.excluded = set(self.gate.state.excluded)
            self.world.occupancy.zones = zones
            self.world.occupancy.index()
            # Sensors that say how many people they see (E3.54).
            self.world.occupancy.counters.index(
                self.model, self._people_words, self.world.occupancy.area_for
            )
            # Who still sleeps in a bedroom (E6.2): bed words from every language file.
            self.world.sleep_watch.bed_words = tuple(daily_words(self.languages, "bed"))
            self.world.index_sleep()

    @property
    def openings_out(self) -> set[str]:
        """The windows and doors that leave the house open (E9.32): a door from one room to the
        next does not. A door of which nobody can tell counts: rather once too often."""
        return self.openings - self.doors_inside

    def _way_out(self) -> frozenset[str]:
        """The doors people may leave the house by (E3.31): of its openings the doors, not a
        window, nor the door of a bedroom, a bathroom or a toilet."""
        inner = SLEEPING_ROLES | BOX_ROLES
        found = set()
        for entity_id in self.openings:
            entity = self.model.entities.get(entity_id)
            if entity is None or entity.device_class not in ("door", "opening", "garage_door"):
                continue
            if entity_id in self.doors_inside:
                continue  # from one room to the next
            area = self.model.area_of(entity_id)
            if area is None or self.area_roles.get(area.id) not in inner:
                found.add(entity_id)
        return frozenset(found)

    def _opener_roles(self) -> None:
        """A garage door, gate or door opener is protected whatever HA calls it and whatever
        else it is: a cover, a relay or a button (E9.3; QA 3, gat 1). The gate keeps them in a
        set of their own that no label, AI finding or learned role can overwrite; a cover also
        gets the role, as before, so the rest of the house knows it."""
        assert self.gate is not None
        garage_rooms = {a for a, role in self.area_roles.items() if role == "garage"}
        words = load_guard_words(
            [p / "security" for p in self.paths.knowledge],
            {
                "covers": daily_words(self.languages, "garage_door"),
                "openers": daily_words(self.languages, "opener"),
                "cooking": self._words_here("cooking"),
                "alarm": daily_words(self.languages, "alarm_system"),
                "tap": daily_words(self.languages, "main_tap"),
                "lamp": daily_words(self.languages, "lamp"),
                "beside": daily_words(self.languages, "child_lock"),
                "garages": daily_words(self.languages, "garage"),
                "doors": daily_words(self.languages, "door"),
                "opens": daily_words(self.languages, "door_opens"),
                "locks": daily_words(self.languages, "lock"),
                "spots": daily_words(self.languages, "lamp_spot"),
                "curtains": [
                    *self.curtain_words(),
                    *(w.removeprefix("*") for w in daily_words(self.languages, "awning")),
                    *daily_words(self.languages, "sunscreen"),
                ],
                "awnings": daily_words(self.languages, "awning"),
                "alarm_only": daily_words(self.languages, "alarm_only"),
                "other_alarm": [
                    word
                    for key in ("other_alarm", *DETECTOR_WORDS.values())
                    for word in daily_words(self.languages, key)
                ],
                "cooking_place": daily_words(self.languages, "cooking_place"),
            },
        )
        states = self.world.states if self.world is not None else {}
        state = self.gate.state
        guessed = state.from_ai | state.derived  # nobody said so yet
        # What a person said comes from their answer itself (``works``), so that another answer
        # counts at once.
        said = {e for e, r in self._knowledge_roles.items() if r == "cooking_off"}
        roles = {e: r for e, r in state.roles.items() if e not in guessed | said}
        sure, doors = self.sure_lamps()
        curtains = {e for e, yes in self.knowledge.decided("covering").items() if yes}
        works = self.knowledge.works()
        self._any_tap = tuple(words.tap)
        self._taps_known(works)
        state.guarded = find_guarded(
            self.model, garage_rooms, words, roles, states, sure, doors, curtains, works
        )
        # A sunscreen outside without a kind is one, and no curtain: its own rule (E6.5).
        broad = [*words.awnings, *daily_words(self.languages, "sunscreen")]
        shutters = daily_words(self.languages, "shutter")
        others = daily_words(self.languages, "not_a_sunscreen")
        apply_awnings(self.model, words.awnings, broad, state.openers, shutters, others)
        covers = {e for e in self.gate.state.openers if e.startswith("cover.")}
        for entity_id in self._opener_covers - covers:  # a person said it is a shutter
            if state.roles.get(entity_id) == "garage_opener":
                del state.roles[entity_id]
        self._opener_covers = {
            e for e in covers if state.roles.setdefault(e, "garage_opener") == "garage_opener"
        }
        if self.skills is not None:
            # No room is lit by a door, an oven or a tap.
            self.skills.not_lamps = self.skills.not_lamps | self.gate.state.guarded.every
        self._steer()  # a group with any of these in it steers nothing

    def _taps_known(self, works: dict[str, str | None]) -> None:
        """A valve without a kind that is the main water or gas tap – by its name, or because a
        person said so – is one everywhere in HouseMind (E9.7, E9.30)."""
        kinds = tap_kinds(self.model, self.tap_words(), self._taps_given)
        for entity_id, what in works.items():
            if entity_id.startswith("valve."):
                kinds.pop(entity_id, None)
                if what is not None:
                    kinds[entity_id] = what
        self._taps_given = apply_taps(self.model, kinds, self._taps_given)

    def tap_words(self) -> dict[str, list[str]]:
        """What the main tap is called, in every language: for sure, and what is about gas."""
        return {
            "main": daily_words(self.languages, "main_water_tap"),
            "gas": [*daily_words(self.languages, "gas_tap"), *GAS_WORDS],
        }

    def _words_here(self, key: str) -> list[str]:
        """The words of this house's language and English in full; of the other languages only
        the longer ones: "four" is an oven in French and a number in an English house."""
        own = {self.languages.resolve(self.config.language if self.config else None), "en"}
        found = []
        for language, texts in self.languages.languages.items():
            words = [w.strip().lower() for w in texts.get(f"daily_words.{key}", "").split(",")]
            found += [w for w in words if w and (language in own or len(w) > 4)]
        return found

    def _opening_words(self) -> list[str]:
        keys = ("fridge", "appliance", "cooking")
        return [w for key in keys for w in daily_words(self.languages, key)]

    def _sort_temperatures(self) -> None:
        """Which sensor measures each room; where the rules doubted, what an administrator
        chose holds (B-359)."""
        words = daily_words(self.languages, "temperature_not_room")
        chosen = self.knowledge.chosen_temperatures()
        self.temperatures = sort_temperatures(self.model, self.area_roles, words, chosen)
        if self.skills is not None:
            self.skills.room_climates = set(self.temperatures.rooms_climate)
            self.skills.room_air = self.temperatures.of_air
            self.skills.room_warmth = self.temperatures.of_room
            self.skills.warmth_known = lambda area_id: bool(self.temperatures.sources(area_id))

    def _followed(self) -> set[str]:
        """Devices HouseMind was told about by name: in house rules, own moments, automations
        it took over, and what steers energy."""
        followed = {r.scope_id for r in self.rules.rules if r.scope_type == "entity"}
        for scene in self._own_scenes:
            followed |= set(scene.steps)
        followed |= {
            e
            for e, status in self.automations.status.items()
            if status is AutomationStatus.TURNED_OFF
        }
        assert self.gate is not None
        followed |= set(self.gate.state.roles)
        return followed

    async def _self_check(self) -> None:
        """E13.15: does everything HouseMind uses still exist? An action HA no longer offers
        is only watched from now on; a missing device gets a word. Both go away by
        themselves once it works again."""
        assert self.gate is not None and self.world is not None
        try:
            available = await self.ha.available_actions()
        except (ConnectionError, TimeoutError):
            return
        # What Home Assistant can do: what a person may ask Vesta for (E10.44).
        self.gate.state.ha_actions = {d: set(services) for d, services in available.items()}
        self.assist_exposed = await self.ha.assist_exposed()  # what Assist may control
        broken: dict[str, set[str]] = {}
        for entity in self.model.entities.values():
            if entity.entity_id not in self.world.states:
                continue  # switched off in HA: not used
            kind = recognise(self.catalog, entity, self.gate.state.roles.get(entity.entity_id)).kind
            for allowed in kind.actions if kind is not None else ():
                domain, _, service = allowed.action.partition(".")
                if domain == entity.domain and service not in available.get(domain, set()):
                    broken.setdefault(allowed.action, set()).add(entity.entity_id)
        self.gate.state.broken_actions = set(broken)
        followed = self._followed()
        # Remember the names of what HouseMind follows, so a device that disappeared can still
        # be named by its name and not by a code.
        names = dict(await self.db.get_setting("followed_names", {}) or {})
        names.update({e: self.model.entities[e].name for e in followed if e in self.model.entities})
        await self.db.set_setting("followed_names", {e: names[e] for e in followed if e in names})
        missing = sorted(e for e in followed if e not in self.model.entities)
        snapshot = self.world.look(self.clock.now())
        if broken:
            hit = sorted({self.model.entities[e].name for found in broken.values() for e in found})
            await self._raise(
                Kind.IMPORTANT,
                "selfcheck:actions",
                "notify.selfcheck_actions",
                {"devices": ", ".join(hit[:5]), "number": len(hit)},
                snapshot,
                concerns="admins",
            )
        elif "selfcheck:actions" in self._raised:
            await self._resolve("selfcheck:actions")
        if missing:
            await self._raise(
                Kind.INFO,
                "selfcheck:missing",
                "notify.selfcheck_missing",
                {
                    "devices": ", ".join(names.get(e) or _readable(e) for e in missing[:5]),
                    "count": len(missing),
                },
                snapshot,
                concerns="admins",
            )
        elif "selfcheck:missing" in self._raised:
            await self._resolve("selfcheck:missing")
        self.self_check = {
            "at": self.clock.now().isoformat(),
            "ha_version": self.config.version if self.config else None,
            "broken_actions": sorted(broken),
            "missing": missing,
        }
        await self._check_version(snapshot)

    async def _check_version(self, snapshot: WorldState) -> None:
        """E13.16: a Home Assistant newer than tested – careful devices only after a
        yes, until a day went by without failures (or a knowledge update lists the version);
        older than supported – a clear word for the administrators."""
        assert self.gate is not None
        version = self.config.version if self.config else "unknown"
        status = self.compatibility.status(version)
        untested = False
        if status == "newer":
            seen = await self.db.get_setting("ha_untested") or {}
            if seen.get("version") != version:
                seen = {"version": version, "since": self.clock.now().isoformat()}
                await self.db.set_setting("ha_untested", seen)
            since = datetime.fromisoformat(str(seen["since"]))
            # A day without failures, whichever day it is: one lamp without power on the first
            # does not hold the whole house for as long as this version is new. Nor does a device
            # that does not answer: Home Assistant took the command, so its version is no cause.
            lately = max(since, self.clock.now() - UNTESTED_TRIAL)
            failed = await self.db.fetchone(
                "SELECT count(*) AS n FROM decisions WHERE outcome = 'failed' AND at >= ?"
                " AND coalesce(reason, '') NOT IN ('device_did_not_respond', 'device_unreachable')",
                (lately.isoformat(),),
            )
            clean = not self.gate.state.broken_actions and not (failed and failed["n"])
            untested = not (clean and self.clock.now() - since >= UNTESTED_TRIAL)
        self.gate.state.untested_ha = untested
        if untested:
            await self._raise(
                Kind.INFO,
                "ha:untested",
                "notify.ha_untested",
                {"version": version},
                snapshot,
                concerns="admins",
            )
        elif "ha:untested" in self._raised:
            await self._resolve("ha:untested")
        if status == "older":
            await self._raise(
                Kind.IMPORTANT,
                "ha:too_old",
                "notify.ha_too_old",
                {"version": version, "oldest": self.compatibility.oldest_text()},
                snapshot,
                concerns="admins",
            )
        elif "ha:too_old" in self._raised:
            await self._resolve("ha:too_old")
        await self._check_install(snapshot)
        await self._check_messages(snapshot)
        await self._check_phones(snapshot)
        await self._check_rooms(snapshot)

    async def _check_messages(self, snapshot: WorldState) -> None:
        """Nobody has a phone with the app of Home Assistant: at a fire no message gets there. The
        administrators hear that once, before anything happens (E10.9, R3-P2-22)."""
        if not self.activated:
            return
        now, topic = self.clock.now(), "no_push"
        people = [*self._people, *(self.router.unregistered if self.router is not None else ())]
        if not people:
            return
        if any(p.notify_services for p in people):
            self._no_push_since = None
            if topic in self._raised:
                await self._resolve(topic)
            return
        self._no_push_since = self._no_push_since or now
        if now - self._no_push_since >= NO_PHONE_WORD and not await self.db.get_setting(topic):
            await self._raise(Kind.INFO, topic, "notify.no_push", {}, snapshot, concerns="admins")
            await self.db.set_setting(topic, True)

    def without_rooms(self) -> int:
        """How many lamps, curtains and thermostats there are, in a house where none of them has a
        room: HouseMind works per room, so it can do nothing here (R3-P2-21)."""
        works = [
            e
            for e in self.model.entities.values()
            if e.domain in ("light", "cover", "climate")
            and not (e.hidden or e.disabled or e.entity_category)
        ]
        if any(self.model.area_of(e.entity_id) is not None for e in works):
            return 0
        return len({e.device_id or e.entity_id for e in works})

    async def _check_rooms(self, snapshot: WorldState) -> None:
        """A house without rooms heard for a week nothing but "nothing seen yet". Said once, with
        what to do about it; it goes as soon as one lamp has a room."""
        if not self.activated:
            return
        topic, count = "no_rooms", self.without_rooms()
        if not count:
            if topic in self._raised:
                await self._resolve(topic)
            return
        if topic not in self._raised and not await self.db.get_setting(topic):
            await self._raise(
                Kind.INFO, topic, "notify.no_rooms", {"count": count}, snapshot, concerns="admins"
            )
            await self.db.set_setting(topic, True)

    async def _check_phones(self, snapshot: WorldState) -> None:
        """E3.31: no person in Home Assistant can be followed, for a day already. The house then
        counts as lived in and goes by its sensors and doors; the administrators hear that once,
        with what they can do about it. Told is told: it comes back only after a phone was
        followed in between."""
        if self.world is None or not self.activated:
            return
        now = self.clock.now()
        if "no_push" in self._raised:
            return  # nobody has the app at all: said already, with what to do about it
        if self.world.modes.followed:
            self._no_phone_since = None
            if await self.db.get_setting("no_phone_told"):
                await self.db.set_setting("no_phone_told", False)
                await self._resolve("no_phone")
            return
        self._no_phone_since = self._no_phone_since or now
        if now - self._no_phone_since < NO_PHONE_WORD or await self.db.get_setting("no_phone_told"):
            return
        await self._raise(Kind.INFO, "no_phone", "notify.no_phone", {}, snapshot, concerns="admins")
        await self.db.set_setting("no_phone_told", True)

    async def _check_install(self, snapshot: WorldState) -> None:
        """E13.3, B-294: Supervised, or a Home Assistant the Supervisor calls not healthy or not
        supported – one calm word for the administrators that HouseMind simply goes on.
        Supervised goes first, then not healthy. Read at the start and once a day after."""
        now = self.clock.now()
        if self._install_read is None or now - self._install_read >= INSTALL_AGAIN:
            self._install_read = now
            self.installation = await self.ha.installation()
        found = self.installation
        key = None
        if found is not None:
            if found.kind == "supervised":
                key = "notify.install_supervised"
            elif not found.healthy:
                key = "notify.install_unhealthy"
            elif not found.supported:
                key = "notify.install_unsupported"
        if key is not None:
            await self._raise(Kind.INFO, "ha:install", key, {}, snapshot, concerns="admins")
        elif "ha:install" in self._raised and found is not None:
            await self._resolve("ha:install")  # only on a clear answer: never on a guess

    def _energy_roles(self) -> None:
        """Tell the gate which device does what in the energy setup (catalogue roles)."""
        assert self.energy is not None and self.gate is not None
        s = self.energy.setup
        roles = self.gate.state.roles
        if s.export_limit:
            roles[s.export_limit] = "export_limit"
        for appliance in s.appliances:
            roles[appliance.start] = "appliance_start"
        # Writing sparingly per integration (E-340, K3).
        integrations = self.energy.integrations
        self.gate.state.cloud = set(integrations.cloud)
        self.gate.state.flash = set(integrations.flash)
        self.gate.state.netcode = tuple(integrations.netcode)
        # Another system steers these: HouseMind keeps off (E3.53).
        self.gate.state.other_system |= s.manager_entities

    async def _caught_up(self) -> None:
        """Listening now, read the house once more (M-28): what changed while HouseMind was
        starting – a leak that began, a door that opened – counts as a change now, not only
        at its next one. A change the listener already brought in is newer and stays."""
        assert self.world is not None
        for entity_id, state in (await self.ha.get_states()).items():
            old = self.world.states.get(entity_id)
            if old is not None and (
                old.state == state.state or old.last_changed > state.last_changed
            ):
                continue
            await self._on_change(StateChange(entity_id, old, state, Source.UNKNOWN))
