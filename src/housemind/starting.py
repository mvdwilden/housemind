"""Starting and stopping HouseMind (E13.13, E16.6): one step after the other, in an order that
matters. A part that cannot start costs that part, and an administrator hears which; without what
HouseMind cannot do without it is the safe mode, where the guard on smoke and water works."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import sqlite3
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from housemind.ai.privacy import (
    also_names,
    everyday_words,
    label_words,
    load_own_names,
    nobody_words,
)
from housemind.brain import (
    history,
    news,
    security,
    setting_up,
    start_over,
)
from housemind.brain import parts as part_list
from housemind.brain.days import day_words
from housemind.brain.explain import Explainer
from housemind.brain.household import Household
from housemind.brain.icons import Icons
from housemind.brain.knowing import load_settings
from housemind.brain.learning import Learning
from housemind.brain.levels import OFF_SETTING, WAIT_SETTING
from housemind.brain.levels import SETTING as LEVELS_SETTING
from housemind.brain.library import Library, good_name
from housemind.brain.names import Names, load_lexicons
from housemind.brain.notify import (
    Kind,
    NotificationRouter,
    Signer,
)
from housemind.brain.rhythm import Rhythm, alarm_sensors, daily_words
from housemind.brain.room_drawings import RoomDrawings
from housemind.brain.rules import (
    RuleBook,
)
from housemind.brain.scenes import (
    load_start_scenes,
    scene_words,
)
from housemind.brain.skills import SkillEngine, load_skill_params
from housemind.brain.speech import speakers, tts_engine
from housemind.brain.voice import (
    Phrases,
)
from housemind.brain.water import WaterWatch, flow_sensors, meters
from housemind.energy.country import load_country
from housemind.energy.integrations import load_integrations
from housemind.energy.manager import EnergyManager
from housemind.energy.price_actions import load_price_actions
from housemind.energy.prices import load_price_words
from housemind.energy.setup import energy_words, load_managers
from housemind.ha.websocket import line_lost
from housemind.i18n.catalog import incomplete, load_languages
from housemind.knowledge.area_roles import PASSING_ROLES, ROLE_ORDER
from housemind.knowledge.catalog import Step
from housemind.knowledge.compat import load_compatibility
from housemind.knowledge.loader import load_catalog
from housemind.knowledge.reading import left_out
from housemind.memory.database import MigrationError, why_not
from housemind.parts import appliances, own_voice, testing_phone
from housemind.safety.emergency import EmergencyReactions
from housemind.safety.gate import (
    GateState,
    SafetyGate,
    watched,
)
from housemind.safety.numbers import load_numbers
from housemind.support import diagnostics
from housemind.world.daylight_sense import DaylightSense
from housemind.world.heads import load_people_words
from housemind.world.world import World

if TYPE_CHECKING:
    from housemind.runtime import HouseMind

_LOGGER = logging.getLogger(__name__)


class Start:
    def __init__(self, hm: HouseMind) -> None:
        self.hm = hm
        self.left_out: list[str] = []  # could not start: the rest goes on without it

    async def run(self, autorun: bool = True) -> None:
        if diagnostics.RECENT not in logging.getLogger().handlers:
            logging.getLogger().addHandler(diagnostics.RECENT)
        self._knowledge()
        await self._memory()
        await self._house()
        await self._mind(await self._set_up())
        await self._rhythm()
        await self._around()
        await self._limits()
        await self._words()
        await self._messages()
        await self._habits()
        await self._listen(autorun)

    def _knowledge(self) -> None:
        """What HouseMind ships with: kinds of devices, words, drawings."""
        hm = self.hm
        hm.catalog, report = load_catalog([p / "catalog" for p in hm.paths.knowledge])
        for warning in report.warnings:
            _LOGGER.warning("Knowledge: %s", warning)
        hm.languages = load_languages([p / "languages" for p in hm.paths.knowledge])
        hm.icons = Icons(hm.languages)
        hm.room_drawings = RoomDrawings(hm.languages)
        hm.vesta_phrases = Phrases.load(hm.paths.knowledge)
        hm.load_schemes()

    async def _memory(self) -> None:
        """Its own memory, or the safe mode when that cannot be opened (E13.13)."""
        hm = self.hm
        if hm.start_safe is not None:
            await self._safe_mode(hm.start_safe)
        else:
            try:
                await hm.db.open()
            except (MigrationError, sqlite3.Error, OSError) as err:
                # A damaged file, a disk that takes nothing: not only a failed update (E13.13).
                _LOGGER.error("The memory cannot be opened: %s", err)
                await self._safe_mode(why_not(err))
        hm._vesta_name = good_name(await hm.setting("vesta_name"))
        # One name, also in Assist (E11.50): a name the administrator once gave the brain for
        # Assist (E10.1) becomes her name, once, if she has none of her own yet.
        old = await hm.db.get_setting("brain_name")
        if isinstance(old, str) and old.strip() and old.strip() != "HouseMind":
            if not hm._vesta_name and (name := good_name(old.strip()[:24])) is not None:
                hm._vesta_name = name
                await hm.db.set_setting("vesta_name", name)
            await hm.db.set_setting("brain_name", None)

    async def _house(self) -> None:
        """The house as Home Assistant has it, with the safety gate and the guard on smoke."""
        hm = self.hm
        hm.library = Library.build(hm.languages, hm.paths.knowledge, hm.vesta_name("nl"))
        hm.news = news.load(hm.paths.knowledge)
        hm.numbers = load_numbers([p / "security" for p in hm.paths.knowledge])
        hm.config = await hm.ha.connect()
        hm._use_config(hm.config)
        hm.model = await hm.ha.load_model()
        await hm.kept.follow_ids()
        hm.names = Names(hm.model, load_lexicons(hm.paths.knowledge))
        hm.settings_catalog = load_settings(list(hm.paths.knowledge))
        hm._people_words = load_people_words(hm.paths.knowledge)
        await self.part("area_roles", hm._load_area_roles, needed=True)
        hm.gate = SafetyGate(hm.clock, hm.ha, hm.catalog, hm.model, GateState())
        hm.gate.beside = hm._beside
        hm.gate.refused_late = lambda decision, result: hm._beside(
            hm.sending.refused_late(decision, result), "late-answer"
        )
        hm.emergencies = EmergencyReactions(hm.clock, hm.catalog, hm.model, hm.area_roles)
        hm.emergencies.known = hm.gate.state
        hm.emergencies.not_leak = daily_words(hm.languages, "not_leak")
        hm.emergencies.fridge = daily_words(hm.languages, "fridge")
        hm.world = World(
            hm.model, hm.config.time_zone, hm.config.country, hm.area_roles, hm.pet_areas
        )
        hm.world.location = hm.place()
        hm.world.occupancy.ways = {a for a, r in hm.area_roles.items() if r in PASSING_ROLES}
        hm.world.camera_dark_words = tuple(daily_words(hm.languages, "camera_dark"))
        hm.world.status_words = tuple(daily_words(hm.languages, "status_light"))
        hm.world.load_states(await hm.ha.get_states())
        await self.part("z2m_groups", hm._read_z2m_groups, needed=True)
        await self.part("groups", hm._index_groups, needed=True)
        await self.part("energy", self._energy)

    async def _set_up(self) -> str:
        """Since when it is here, and whether it is set up and on (E13.4)."""
        hm = self.hm
        installed = await hm.db.get_setting("installed_at")
        if installed is None:
            installed = hm.clock.now().isoformat()
            await hm.db.set_setting("installed_at", installed)
        if hm.paths.demo and await hm.db.get_setting("setup") != "done":
            # A demo house is set up already (E17.1) – also its memory from before this was so.
            await hm.db.set_setting("setup", "done")
            await hm.db.set_setting("activated", True)
        activated = await hm.db.get_setting("activated")
        if activated is None:  # a new installation, or after the factory settings (E13.4)
            activated = not hm.FRESH_INACTIVE
            await hm.db.set_setting("activated", activated)
        hm.activated = bool(activated) and hm.safe_mode is None  # E13.13: only emergencies
        if await hm.db.get_setting("setup") is None:  # a new installation waits (E13.4)
            await hm.db.set_setting("setup", "pending" if hm.FRESH_INACTIVE else "done")
        language = await hm.db.get_setting("house_language")
        hm._house_language = language if isinstance(language, str) else None
        return str(installed)

    async def _mind(self, installed: str) -> None:
        """Learning, the skills, the standen and the house rules."""
        hm = self.hm
        assert hm.gate is not None and hm.emergencies is not None
        # Learning again starts the start knowledge over, as after an install (E13.18).
        installed = max(installed, await hm.db.get_setting("relearned_at") or installed)
        params = load_skill_params([p / "skills" for p in hm.paths.knowledge])
        hm.skill_params = params
        hm.learning = Learning(
            hm.db,
            datetime.fromisoformat(installed),
            set(params),
            answers_only={s for s, p in params.items() if p.get("learn_from") == "answers"},
            parts={s: str(p["domain"]) for s, p in params.items() if p.get("domain")},
        )
        await hm.learning.load()
        hm.learning.someone_there = hm._someone_there
        # A switch or plug that powers a lamp is a lamp too (E5.30): its role, as it is now.
        roles = hm.gate.state.roles
        # Not the switch people work another lamp with (E5.32).
        hm.learning.is_lamp = lambda e: (
            e.startswith("light.") or (roles.get(e) == "light" and not hm.own_switch(e))
        )
        # Nobody switching teaches nothing where HouseMind does it itself (01-12-2026).
        hm.learning.acting = lambda skill, area: hm._skill_step(skill, area) is Step.AUTONOMOUS
        await hm._load_learning_settings()
        hm.skills = SkillEngine(
            hm.catalog, hm.model, hm.area_roles, params, hm.gate.state.roles, hm.learning
        )
        # Standen voor lampen (E5.8, E5.11, E5.12, E5.13, E5.14, E5.17,
        # E5.25): one book for the skills, the day's rhythm,
        # learning and the emergency reactions.
        hm.light_levels.model = hm.model
        hm.light_levels.load(await hm.db.get_setting(LEVELS_SETTING))
        hm.light_levels.load_waits(await hm.db.get_setting(WAIT_SETTING))
        hm.light_levels.load_off(await hm.db.get_setting(OFF_SETTING))
        hm.skills.stands = hm.light_levels
        hm.daylight.stands = hm.light_levels
        hm.learning.felt = hm.light_levels.felt
        hm.emergencies.stands = hm.light_levels
        hm.rules = RuleBook(hm.model)
        await hm.rules.load(hm.db)
        if hm.energy is not None:
            hm._store_warmth_by(hm.energy, hm.skills)

    async def _rhythm(self) -> None:
        """The rhythm of the house, and what the sensors and doors in it are."""
        hm = self.hm
        assert (
            hm.world is not None
            and hm.skills is not None
            and hm.gate is not None
            and hm.learning is not None
        )
        hm.rhythm = Rhythm.from_json(await hm.db.get_setting("rhythm"))
        # The part of the day from the house's own rhythm (E3.44); read at each look, so a
        # rhythm learned again counts at once.
        hm.world.part_of = lambda *now: hm.rhythm.part(*now)
        # When the house usually wakes up: before it, the dog does not wake it (E3.36).
        hm.world.wake_at = lambda day, kind: hm.rhythm.up_on(day, kind)
        hm.world.bed_at = lambda local, today, tomorrow: hm.rhythm.bed_tonight(
            local, today, tomorrow
        )
        # A lamp on Altijd aan in a bedroom is nobody awake there (E5.31).
        hm.world.kept = hm.light_levels.kept
        hm.world.is_lamp = hm.is_lamp  # a lamp behind a switch is one too (E5.30)
        hm.world.occupancy.is_lamp = hm.is_lamp
        hm._alarm_sensors = alarm_sensors(hm.model, daily_words(hm.languages, "alarm"))
        await self.part("temperatures", hm._sort_temperatures, needed=True)
        await self.part("openings", hm._sort_openings, needed=True)
        hm.world.prime(hm.clock.now())
        await self.part("opener_roles", hm._opener_roles, needed=True)
        await self.part("security", lambda: security.start(hm), needed=True)
        hm.skills.wake_at = hm._wake_at
        hm.skills.bed_at = hm._bed_at
        hm.skills.camera_lit = lambda entity_id: entity_id in hm.security.lit
        hm.skills.in_signal = hm.gate.state.signalling
        gate = hm.gate
        hm.skills.watches = lambda entity_id: watched(
            gate.state.other_system, entity_id, hm.model.groups.get(entity_id, ())
        )
        # The words that make an outside place the entrance, in every language (E5.7).
        hm.skills.entrance_words = tuple(daily_words(hm.languages, "entrance"))
        await self.part("heat_cool", hm._load_heat_cool, needed=True)
        # Temperaturen per ruimte (E7.2)
        await self.part("room_temps", hm._load_room_temps, needed=True)
        hm._day_words = day_words(hm.languages)
        await self.part("days", hm._load_days, needed=True)

    async def _around(self) -> None:
        """Speaking, the link with Home Assistant, water, appliances, moments and words."""
        hm = self.hm
        hm.speech_engines = setting_up.engine_words(hm.paths.knowledge)  # local or cloud (20.19)
        await self.part("speech", self._speech)
        await self.part("link", self._link)
        await self.part("water", self._water)
        words = ("cooking", "fridge", "tv", "power_switch", "not_power_switch")
        hm.household = Household(
            hm.model, {k: daily_words(hm.languages, k) for k in words}, hm.skill_params
        )
        hm.appliances = appliances.load(hm)
        await self.part("cooking", hm._cooking_roles, needed=True)
        hm.scene_specs = load_start_scenes([p / "scenes" for p in hm.paths.knowledge])
        hm._own_names = load_own_names(hm.paths.knowledge)
        hm._everyday = everyday_words(hm.languages)
        hm._nobody = nobody_words(hm.languages)
        hm._also_names = also_names(hm.languages)
        hm._label_words = label_words(hm.languages, ROLE_ORDER)
        hm._ai_task_words = setting_up.engine_words(hm.paths.knowledge, "ai_tasks.yaml")  # E12.4
        hm._scene_words = scene_words(hm.languages, hm.scene_specs)
        await self.part("scenes", hm._load_scenes)
        await self.part("habit_words", hm._load_habit_words, needed=True)

    async def _limits(self) -> None:
        """What the gate asks of the rest, and everything that was kept over the restart."""
        hm = self.hm
        assert hm.gate is not None and hm.skills is not None
        hm.gate.state.reachable = hm._reachable
        hm.gate.state.skill_step = hm._skill_step
        hm.gate.state.device_step = hm._skill_step  # with a device's own step (20.10)
        hm.gate.state.inactive = not hm.activated
        hm.gate.state.house_rule_veto = hm._rule_veto
        hm.gate.state.kept = hm.light_levels.kept  # Altijd aan or Altijd uit (E5.31)
        hm.gate.state.burglary = lambda: security.burglary(hm)
        hm.skills.hands = hm.gate.state.hand_at  # a lamp's own wait counts from a hand
        hm.gate.state.part_off = hm.part_off  # a part that is off (E4.3)
        hm.gate.state.part_of = hm._part_of  # a testkwartier is per part (E17.8)
        hm.gate.state.pause_keys = lambda request: part_list.pause_keys(hm._part_of(request))
        hm.gate.state.conditions = hm._start_conditions
        for name, part in (
            ("settings", hm._load_house_settings),
            ("labels", hm._apply_label_roles),  # after them: a label never undoes 'met rust'
            ("knowledge", hm._load_knowledge),  # after every role: what AI or a person said
            ("house_mode", hm.kept.restore_house_mode),  # vacation or guests (E3.40)
            ("who_left", hm.kept.restore_who_left),  # who may still be in (E3.36)
            ("heads", hm.kept.restore_heads),  # how many are home (E3.54)
            ("hands", hm.kept.restore_hands),  # what people chose themselves (E4.17)
            ("curtains", hm.kept.restore_curtains),  # closed again today is closed (E6.1)
            ("shade", hm._restore_shade),  # the sunscreen it let out itself (E6.5)
            ("lamps", hm.kept.restore_lamps),  # when bedroom lamps went on (E3.46)
            ("modes", hm.kept.restore_modes),  # E10.44
            ("fans", hm.kept.restore_fans),  # what it put on itself against damp air (E7.4)
            ("showers", hm.kept.restore_shower_sight),  # which sensors see a shower (E3.37)
        ):
            await self.part(name, part, needed=True)

    async def _words(self) -> None:
        """Why, in words; the automations and the day's light."""
        hm = self.hm
        assert hm.learning is not None
        known = hm._knowledge_said  # what HouseMind knows of the house, confirmed (E12.2)
        hm.explainer = Explainer(hm.languages, hm.model, hm.learning, known=known)
        hm.explainer.rooms = hm.names  # "de eetkamer" in a question about a stand (E5.16)
        hm.vesta_explainer = Explainer(hm.languages, hm.model, hm.learning, hm.names, known=known)
        hm.explainer.screen_goes = hm.vesta_explainer.screen_goes = hm.screen_goes
        await self.part("history", lambda: history.load(hm))
        await hm.automations.load()
        await hm.load_agreed()
        await self.part("automations", hm._sync_automations, needed=True)
        await self.part("daylight", lambda: hm._daylight_start(hm.clock.now()))

    async def _messages(self) -> None:
        """Messages, and which ones are still open."""
        hm = self.hm
        secret = await hm.db.get_setting("signing_secret")
        if not secret:
            secret = secrets.token_hex(32)
            await hm.db.set_setting("signing_secret", secret)
        hm.router = NotificationRouter(hm.db, hm.ha, hm.languages, Signer(str(secret)))
        await hm.router.load()  # what was sent and ignored survives a restart (H20)
        await hm.chat.load()
        await hm.push.load()
        hm.router.chat = hm.chat  # what goes to a phone, also in the phone app (E11.60)
        hm.router.app_users = hm.push.users
        hm.router.where = hm._people_in  # a question about a room: who is there (E2.6)
        hm.router.name_of = hm.vesta_name  # she sends the messages: her name (20.21)
        hm.router.phones_of = lambda user_id: next(
            (list(p.notify_services) for p in hm._people if p.user_id == user_id), []
        )
        hm._raised = {
            str(r["topic"]): (
                Kind(str(r["kind"])),
                str(r["concerns"]),
                datetime.fromisoformat(str(r["at"])),
            )
            for r in await hm.db.fetchall(
                "SELECT topic, kind, concerns, at FROM notifications WHERE resolved_at IS NULL"
            )
        }
        closed = await hm.db.get_setting("notice_closed")
        hm._closed = {str(k): str(v) for k, v in closed.items()} if isinstance(closed, dict) else {}
        hm._subscriptions.append(hm.ha.on_notification_action(hm._on_phone_action))

    async def _habits(self) -> None:
        """The AI beside the core, a pause that still holds, and what was measured."""
        hm = self.hm
        assert hm.gate is not None
        await hm.ai.load()
        hm.ai_jobs.start()
        await self.part("label_words", hm._refresh_labels, needed=True)
        hm.derive_soon()  # first what behaviour says, without AI (E3.12, E3.13)
        hm.read_house_soon()  # shortly after the start, beside the core (E3.12, E12.2)
        paused = await hm.db.get_setting("paused_until")
        if paused:
            hm.gate.state.paused_until = datetime.fromisoformat(paused)
        for domain, until in (await hm.db.get_setting("paused_domains", {}) or {}).items():
            hm.gate.state.paused_domains[domain] = datetime.fromisoformat(until)
        # The meter on Expert keeps its last 50 over a restart (E16.1, L8): it counts only what
        # HouseMind does itself, which can take a day.
        measured = await hm.db.get_setting("reactions", []) or []
        # Before 0.4.15 a wait (a lamp going off after minutes) was measured too: no reaction
        # takes a minute, so such a number is left out.
        hm.status.reactions = [float(ms) for ms in measured if float(ms) < 60_000]
        # What each light sensor saw of the day (B-508), kept over a restart.
        if hm.world is not None:
            hm.world.daylight = DaylightSense.from_json(await hm.db.get_setting("daylight_seen"))

    async def _listen(self, autorun: bool) -> None:
        """From here HouseMind hears the house. What waited for that comes last."""
        hm = self.hm
        # Whose phones there are, before HouseMind listens: smoke that begins while it is still
        # starting reaches them too (E9.7).
        await hm._refresh_people()
        hm._subscriptions += [
            hm.ha.on_urgent_change(hm._first),
            hm.ha.on_state_change(hm._on_change),
            hm.ha.on_state_change(hm._tidy_count),  # what changes most often (B-241)
            hm.ha.on_connection(hm._on_connection),
            hm.ha.on_registry_change(hm._on_registry),
        ]
        # A test still open before a restart goes back (B-394) – now that HouseMind listens, so
        # it also sees the thermostat at its old temperature again.
        await self.part("test", hm._test_start, needed=True)
        await hm._caught_up()
        await hm._refresh_people()
        hm.push.begin()
        # 'Was dat goed?' left the app with the thumbs (B-505): one still open from before the
        # update closes, also on the phones it reached (so after the people are known);
        # nothing else of the house changes.
        # A message of Test het huis is over after a minute, also when HouseMind stopped meanwhile.
        for topic in [t for t in hm._raised if t.startswith(testing_phone.TESTS)]:
            await hm._resolve(topic)
        for topic in [t for t in hm._raised if t.startswith("thumbs:")]:
            await hm._resolve(topic)
        hm.compatibility = load_compatibility(hm.paths.knowledge)
        await self.part("self_check", hm._self_check, needed=True)
        await hm._emergencies_now()
        hm._refresh_orb()
        if hm.learning_allowed and hm.history_status.read_at is None:
            hm.start_history()  # learning was allowed before the history could be read
        await start_over.maybe_activate(hm)
        hm.started = True
        if hm.safe_mode is None and hm.safe_before is not None:
            await self._tell_safe("safe.over")
            hm.safe_before, hm.safe_tries = None, 0
        elif hm.safe_mode is not None and hm.safe_mode != hm.safe_before:
            await self._tell_safe(f"safe.{hm.safe_mode}")  # once, not after every try
        await self.part("left_out", self._tell_left_out, needed=True)
        if autorun:
            hm._ticker = asyncio.create_task(hm._tick_loop(), name="housemind-tick")
            if hm.world is not None and not hm.world.daylight.days:
                hm._beside(hm.seed_daylight(), "daylight")

    async def part(
        self, name: str, work: Callable[[], Awaitable[None] | None], needed: bool = False
    ) -> None:
        """One part of the start by itself (E16.6). A fault in it costs that part, and an
        administrator hears which. ``needed``: without it HouseMind would do the wrong thing, so
        then it is the safe mode – where nothing at all may keep the guard on smoke and water
        from starting. A line that dropped is no fault: the whole start is tried again first."""
        hm = self.hm
        try:
            done = work()
            if done is not None:
                await done
        except Exception as err:
            again = line_lost(err) and not hm.last_try
            if hm.safe_mode is None and (needed or again):
                raise
            _LOGGER.exception("HouseMind starts without %s", name)
            self.left_out.append(name)

    async def _energy(self) -> None:
        hm = self.hm
        assert hm.config is not None and hm.world is not None
        folders = [p / "energy" for p in hm.paths.knowledge]
        country = load_country(
            [p / "countries" for p in hm.paths.knowledge],
            hm.config.country,
            hm.config.currency,
        )
        energy = EnergyManager(
            hm.db, hm.ha, hm.clock, country, hm.config.time_zone, hm.config.country
        )
        await energy.start(
            hm.model,
            hm.world.states,
            energy_words(hm.languages),
            load_managers(folders),
            load_price_words(folders),
            load_integrations(folders),
            load_price_actions(folders),
        )
        hm.energy = energy
        hm._energy_roles()

    async def _speech(self) -> None:
        hm = self.hm
        assert hm.world is not None
        hm.speech.devices = speakers(hm.model)
        hm.speech.warn = speakers(hm.model, warning=True)  # emergencies only (E10.49)
        hm.speech.tts = tts_engine(hm.model, hm.world.states)
        hm.speech.own_ready = lambda: own_voice.ready(hm)
        hm.speech.aloud = lambda text, device, voice: own_voice.for_device(hm, text, device, voice)
        await own_voice.load(hm)
        await own_voice.refresh(hm)

    async def _link(self) -> None:
        hm = self.hm
        await hm._update_integration()
        await hm._announce_again()

    async def _water(self) -> None:
        hm = self.hm
        assert hm.world is not None
        configured = hm.energy.setup.water if hm.energy is not None else []
        found = meters(hm.model, hm.world.states, configured)
        water = WaterWatch(found, flow_sensors(hm.model, found))
        water.load(await hm.db.get_setting("water"))
        tz = ZoneInfo(hm.config.time_zone if hm.config else "UTC")
        now = hm.clock.now()
        day = now.astimezone(tz).date().isoformat()
        water.update(hm.world.states, now, day, hm.world.modes.mode.value)
        hm.water = water

    async def stop(self) -> None:
        # A start that failed halfway has nothing to keep: what it knows is not read yet, and
        # writing that down wiped what was learned.
        hm = self.hm
        if hm._reactions_unsaved and hm.started:
            try:
                await hm.db.set_setting("reactions", hm.status.reactions)
            except Exception:  # a database already closed keeps what it had
                _LOGGER.debug("Reaction times not kept at stop", exc_info=True)
        if hm.gate is not None and hm.safe_mode is None and hm.started:
            try:
                await hm.kept.remember_hands()
                await hm.kept.remember_fans()
                await hm.kept.remember_modes()
            except Exception:
                _LOGGER.debug("Choices by hand not kept at stop", exc_info=True)
        # Everything HouseMind set itself on the energy devices goes back first (E8.16).
        try:
            await hm.give_back_energy("stopping")
        except Exception:
            _LOGGER.exception("Could not give back the energy devices")
        await hm.chat.close_down()
        await hm.push.close()
        for task in list(hm._side):
            task.cancel()  # a greeting halfway when HouseMind stops is not said
        await asyncio.gather(*hm._side, return_exceptions=True)
        for subscription in hm._subscriptions:
            subscription.cancel()  # a fresh HouseMind may listen to the same house (E13.20)
        hm._subscriptions.clear()
        if hm._orb_timer is not None:
            hm._orb_timer.cancel()
        if hm._history_task is not None and not hm._history_task.done():
            hm._history_task.cancel()  # it starts over after the next start
            with contextlib.suppress(asyncio.CancelledError):
                await hm._history_task
        if hm._ticker is not None:
            hm._ticker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await hm._ticker
        if hm._recheck_task is not None:
            hm._recheck_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await hm._recheck_task
        await hm._daylight_stop()
        if hm.learning is not None and hm.started:
            await hm.learning.save()
        if hm.started:
            await hm.db.set_setting("rhythm", hm.rhythm.to_json())
        await hm.ai_jobs.stop()  # never waits for an AI that does not answer (E12.2)
        await hm.gemini.close()
        await hm.ai.close()
        await hm.ha.close()
        await hm.db.close()

    async def _safe_mode(self, reason: str) -> None:
        """After a failed update (E13.13), or when HouseMind cannot start as usual (E16.6): the
        old data stays untouched; HouseMind runs on an empty scratch memory where only the
        emergency reactions work."""
        hm = self.hm
        _LOGGER.error("Safe mode: %s", reason)
        hm.safe_mode = reason
        await hm.db.open_scratch(hm.paths.data / "safe-mode.db")

    async def _tell_safe(self, key: str) -> None:
        """The safe mode began, or is over: the administrators hear it in Home Assistant, in
        its notification panel and on their phones (E13.13)."""
        hm = self.hm
        lang = hm._language()
        t = hm.languages.text
        title = t(lang, "safe.title_over" if key == "safe.over" else "safe.title")
        message = t(lang, key)
        await hm.ha.notify("notify.persistent_notification", title, message, None)
        for person in hm._people:
            if person.is_admin:
                for service in person.notify_services:
                    await hm.ha.notify(service, title, message, None)

    async def _tell_left_out(self) -> None:
        """The files of their own that HouseMind could not read, and the house rules that no
        longer protect: the administrators hear it, and it goes by itself once it is right."""
        hm = self.hm
        assert hm.world is not None
        snapshot = hm.world.look(hm.clock.now())
        found: dict[str, tuple[str, dict[str, Any]]] = {}
        for path, why in left_out(hm.paths.knowledge[1:]).items():
            root = next(f for f in hm.paths.knowledge[1:] if path.is_relative_to(f))
            name = str(path.relative_to(root))
            found[f"left_out:file:{name}"] = ("notify.left_out.file", {"name": name, "why": why})
        for said in hm.rules.unreadable if hm.rules is not None else ():
            found[f"left_out:rule:{said}"] = ("notify.left_out.rule", {"rule": said})
        for code, parts in incomplete(hm.paths.knowledge).items():
            text, lang = hm.languages.text, hm._language()
            her = hm.vesta_name(lang)
            missing = ", ".join(
                text(lang, f"notify.left_out.of_language.{p}", name=her) for p in parts
            )
            name = text(code, "format.language_name")
            params = {"name": name, "parts": missing}
            found[f"left_out:language:{code}"] = ("notify.left_out.language", params)
        for part in self.left_out:
            found[f"left_out:part:{part}"] = (f"notify.left_out.part_{part}", {})
        for topic in [t for t in hm._raised if t.startswith("left_out:") and t not in found]:
            await hm._resolve(topic)
        for topic, (key, params) in found.items():
            if topic not in hm._raised:
                await hm._raise(Kind.IMPORTANT, topic, key, params, snapshot, concerns="admins")
