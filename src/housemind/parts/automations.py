"""The existing automations in Home Assistant (E1.12, E3.49, E3.50, E4.25, E13.19): what each one
teaches, which device it steers, taking one over when HouseMind does it all itself on Autonomous,
and giving it back when it no longer does."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from housemind.brain.automations import (
    TURN_OFF,
    TURN_ON,
    Automations,
    HandWords,
    Own,
    Reading,
    can_take_over,
    guards_inside,
    house_domain,
    is_lamp,
    read_automations,
)
from housemind.brain.automations import Status as AutomationStatus
from housemind.brain.filters import targets_of
from housemind.brain.learning import Learning
from housemind.brain.notify import (
    Kind,
)
from housemind.brain.rhythm import daily_words
from housemind.brain.skills import SkillEngine
from housemind.core.clock import Clock
from housemind.core.model import Entity, HouseModel, Source, State, StateChange
from housemind.ha.adapter import HAScript, HomeAssistant
from housemind.i18n.catalog import Languages
from housemind.knowledge.catalog import Catalog, Step
from housemind.memory.database import Database
from housemind.parts import Part
from housemind.safety.gate import ActionRequest, Decision, Layer, SafetyGate
from housemind.world.detectors import WORDS as DETECTOR_WORDS
from housemind.world.world import World, WorldState

_LOGGER = logging.getLogger(__name__)
AGREED = "automation_agreed"  # setting: off after a yes, although they do more than HouseMind
ASKED_BUTTON = "automation_perhaps_button"  # setting: told that a button may have started them
# Words (daily_words) that say an on/off sensor is no button (E4.20).
NOT_A_BUTTON = ("not_a_button", "presence_words", *DETECTOR_WORDS.values())
TOLD_GUARD = "automation_guard_told"  # setting: told that one that keeps the house safe is off
TRY_AGAIN = timedelta(hours=6)  # one that did not go off by itself: not every quarter


class AutomationsPart(Part):
    """The existing automations in Home Assistant (E1.12, E3.49, E3.50, E4.25,
    E13.19): what each one"""

    if TYPE_CHECKING:  # what this part uses of HouseMind (it is mixed into HouseMind)
        _agreed: set[str]
        _one_answer: asyncio.Lock
        _keep_off_chosen: set[str]
        _kept_off: set[str]
        _tried_off: dict[str, datetime]
        activated: Any
        admin_steps: dict[str, tuple[Step, str]]

        async def _notify(self) -> None: ...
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

        async def _record(self, decision: Decision, previous: State | None = None) -> int: ...
        async def _resolve(self, topic: str) -> None: ...
        def _skill_step(
            self, skill: str, area_id: str | None, entity_id: str | None = None
        ) -> Step: ...

        area_roles: dict[str, str]
        automations: Automations
        catalog: Catalog
        clock: Clock
        db: Database

        def _index_functions(self) -> None: ...
        def domain_cap(self, domain: str) -> Step | None: ...
        def domain_step(self, domain: str) -> Step: ...

        gate: SafetyGate | None
        ha: HomeAssistant
        hand_words: HandWords
        languages: Languages
        learning: Learning | None
        lamp_switches: set[str]
        learning_allowed: Any
        model: HouseModel
        scripts: list[HAScript]

        async def set_admin_step(
            self, key: str, step: str | None, user_id: str | None, match: bool = True
        ) -> bool: ...

        parts_off: dict[str, dict[str, str]]

        skill_params: dict[str, dict[str, Any]]
        skills: SkillEngine | None
        world: World | None

    def ready_to_take_over(self, reading: Reading, whole: bool = True) -> bool:
        """HouseMind can do everything this automation does, and no administrator holds one
        of its domains back (E3.50). ``whole=False``: an administrator heard what else stops
        with it and said yes (E4.25)."""
        if not self.learning_allowed:
            return False  # B-20: without a yes to learning, HouseMind takes nothing over
        if any(self.domain_cap(d) not in (None, Step.AUTONOMOUS) for d in reading.domains):
            return False
        if self.left_with(reading) or self._device_held(reading):
            return False  # what is left alone or held back is the automation's (B-518)
        if self._hm.device_rules(reading):
            # All it does is operate devices of these rules (E3.52).
            if all(self.autonomous_here(*rule) for rule in self._hm.rules_of(reading)):
                return True
        return can_take_over(
            reading,
            lambda domain: self.domain_step(domain) is Step.AUTONOMOUS,
            self.autonomous_here,
            lambda skill: self.skill_params.get(skill, {}).get("domain"),
            whole=whole,
        )

    def left_with(self, reading: Reading) -> bool:
        """Something this automation works on, and HouseMind would do instead, is left alone
        (B-518): a device, or the contact its rule needs. HouseMind keeps off it, so the
        automation does it – or nobody does."""
        if any(self._hm.rule_left_alone(*pair) for pair in reading.learned):
            return True
        left = [e for e in reading.controls if self.model.on_its_own_left(e)]
        if not left or self.gate is None:
            return False
        if reading.devices_only and not reading.learned:
            return True
        # Not what else it happens to switch: the administrator heard that when saying yes.
        taught = {(self.skill_params.get(s, {}).get("domain"), a) for s, a in reading.learned}
        for entity_id in left:
            entity, area = self.model.entities.get(entity_id), self.model.area_of(entity_id)
            if entity is None or area is None:
                continue
            part = house_domain(entity, self.catalog, self.gate.state.roles, self.skill_params)
            if (part, area.id) in taught:
                return True
        return False

    def own_of(self, reading: Reading) -> tuple[Own, ...]:
        """What it has and HouseMind does not (E4.26): a time, a start or a condition of its own.
        Not what HouseMind took over with it (E3.27, E5.34): the door of a small room with one
        door, that says who is in, and how long a lamp may burn there; nor how the residents' own
        switch stands."""
        if not reading.own or self.world is None:
            return reading.own
        occupancy, switches = self.world.occupancy, self.automations.hand_switches()
        areas = [self.model.area_of(e) for e in reading.controls]
        limited = all(
            a is not None and a.id in occupancy.boxes and a.id in occupancy.burn_limits
            for a in areas
        )
        doors = set(occupancy.boxes.values())
        return tuple(
            own
            for own in reading.own
            if not (
                own.entity in doors
                or (own.what == "after" and limited)
                or (own.what == "only_if" and own.entity in switches)
            )
        )

    def own_words(self, reading: Reading) -> list[dict[str, Any]]:
        """The same, as texts in every language: what stops when it goes off."""
        out = []
        for own in self.own_of(reading):
            entity, what = self.model.entities.get(own.entity or ""), own.what
            live = self.world.states.get(own.entity or "") if self.world is not None else None
            name = entity.name if entity else live and live.attributes.get("friendly_name")
            if not name:  # gone from Home Assistant: no name to say
                what = {"only_if": "only", "by": "start", "after": "start"}.get(what, what)
            params = {k: v for k, v in (("at", own.at), ("name", name)) if v}
            out.append({"t": f"ui.ready.steer.own.{what}", "p": params})
        return list({str(words): words for words in out}.values())

    def unasked(self, reading: Reading) -> bool:
        """It may go off without a question (E3.50, E4.25): HouseMind does everything it does, for
        the same reason – or an administrator said yes to the rest before."""
        if reading.entity_id in self._agreed:
            return True
        return not reading.guard and self._hm.does_all(reading) and not self.own_of(reading)

    def with_autonomous(self, key: str, limit: bool = False) -> tuple[list[str], list[str]]:
        """What Autonomous for a part or a row means for the automations, to say before the choice
        (E4.26): which go off by themselves, and which HouseMind asks about first. ``limit``: the
        part only may again, each rule on the step it has (E4.3)."""
        skill, _, area_id = key.partition("@")
        row = (skill, area_id) if area_id else None

        def then(rule: tuple[str, str]) -> bool:
            if rule == row:
                return True
            if row is not None or self.skill_params[rule[0]].get("domain") != key:
                return self.autonomous_here(*rule)
            own = self.admin_steps.get(f"{rule[0]}@{rule[1]}")
            if limit or own is not None:
                return self._skill_step(*rule) is Step.AUTONOMOUS
            return True

        off: list[str] = []
        ask: list[str] = []
        for reading in sorted(self.automations.readings.values(), key=lambda r: r.automation.name):
            if row not in reading.learned if row else key not in reading.domains:
                continue
            if not reading.automation.enabled or reading.hand is not None or reading.signal:
                continue
            if not self._hm.can_go(reading) or not all(map(then, self._hm.rules_of(reading))):
                continue
            together = (reading, *self.family(reading))
            if any(r.danger or not self._hm.can_go(r) for r in together):
                continue
            if all(map(self.unasked, together)):
                off.append(reading.automation.name)
            elif self.automations.status.get(reading.entity_id) is not AutomationStatus.DECLINED:
                ask.append(reading.automation.name)
        return off, ask

    def _device_held(self, reading: Reading) -> bool:
        """An administrator's own step for a device it operates is below Autonomous: HouseMind
        does not do that device itself, so the automation does (E4.25)."""
        low = {e for e, (step, _) in self.admin_steps.items() if step is not Step.AUTONOMOUS}
        units = {self.model.unit(e) or e for e in reading.controls} & low
        if not units or self.skills is None:
            return False
        return any(
            entity.entity_id in units
            for rule in self._hm.rules_of(reading)
            for entity in self.skills.units_of(*rule)
        )

    def steering(self, skill: str, area_id: str) -> list[Reading]:
        """The automations in Home Assistant that steer this skill in this room (E4.25): on,
        or switched off by HouseMind."""
        readings = sorted(self.automations.readings.values(), key=lambda r: r.automation.name)
        return [
            reading
            for reading in readings
            if (skill, area_id) in reading.learned
            and (
                reading.automation.enabled
                or self.automations.status.get(reading.entity_id) is AutomationStatus.TURNED_OFF
            )
        ]

    def automation_question(self, skill: str, area_id: str) -> dict[str, Any] | None:
        """The question in the row (E4.25). On Autonomous while an automation still steers
        it: may it go off, so HouseMind does it itself – with the other rows that go along and
        what else would stop. Below Autonomous while HouseMind switched one off: may it go on
        again, so nothing is left undone. After a "no" a button stays instead of the question."""
        here = self.autonomous_here(skill, area_id)
        for reading in self.steering(skill, area_id):
            entity_id = reading.entity_id
            status = self.automations.status.get(entity_id, AutomationStatus.SEEN)
            ours = here and not self.left_with(reading)
            if reading.guard and status is not AutomationStatus.TURNED_OFF:
                continue  # it keeps the house safe: it stays on, no question (B-590)
            if ours and reading.automation.enabled and status is not AutomationStatus.TURNED_OFF:
                family = self.family(reading)
                if all(self.goes_off(r) for r in (reading, *family)):
                    continue  # it goes off by itself: nothing to ask (E3.50)
                return {
                    # On the same devices (E3.51): they go with it, or hold it all on.
                    "with": [r.automation.name for r in family if self._hm.can_go(r)],
                    "held": [r.automation.name for r in family if not self._hm.can_go(r)],
                    "kind": "off",
                    "id": entity_id,
                    "name": reading.automation.name,
                    "along": [
                        p
                        for p in reading.learned
                        if p != (skill, area_id) and not self.autonomous_here(*p)
                    ],
                    "stops": list(reading.stops),
                    "own": [w for r in (reading, *family) for w in self.own_words(r)],
                    "other": reading.stops_other,
                    "start": reading.maybe_hand,
                    "readable": reading.automation.readable,
                    "declined": status is AutomationStatus.DECLINED,
                }
            if not ours and status is AutomationStatus.TURNED_OFF:
                return {
                    "kind": "on",
                    "id": entity_id,
                    "name": reading.automation.name,
                    "declined": entity_id in self._keep_off_chosen,
                }
            if ours and status is AutomationStatus.TURNED_OFF and self._perhaps_a_button(reading):
                return {
                    "kind": "on",
                    "id": entity_id,
                    "name": reading.automation.name,
                    "start": True,
                    "declined": False,
                }
        return None

    def _perhaps_a_button(self, reading: Reading) -> bool:
        """Taken over without a yes while a button HouseMind does not know may start it, as
        before 0.5.0: it stays off – nobody's house changes by an update – and HouseMind asks."""
        kept = self._keep_off_chosen | self._agreed
        return reading.maybe_hand and reading.entity_id not in kept

    def _holds(self, a: Reading, b: Reading) -> bool:
        """Two automations hold the same device, the way the gate sees it (E3.50, E4.9): the same
        lamp, or a group and at least half of its lamps. "Everything off at half past eleven"
        holds no lamp (B-594), so the ones on motion do not wait for its answer."""
        if a.holds & b.holds:
            return True
        for one, other in ((a, b), (b, a)):
            for group in one.holds:
                members = self.model.groups.get(group, ())
                if members and 2 * len(set(members) & other.holds) >= len(members):
                    return True
        return False

    def family(self, reading: Reading, on: bool = True) -> list[Reading]:
        """The other automations on the same devices, as far as that reaches (E3.51): on
        (``on``) or switched off by HouseMind. They go off together and on together: one left
        on keeps HouseMind off those devices, and the work of the ones that went off would be
        left undone. A button or switch of the residents (E4.20) or a signal (E3.52) holds no
        device and is never part of it."""

        def member(other: Reading) -> bool:
            if other.hand is not None or other.signal:
                return False
            if on:
                return other.automation.enabled
            return self.automations.status.get(other.entity_id) is AutomationStatus.TURNED_OFF

        found = {reading.entity_id: reading}
        grew = True
        while grew:
            grew = False
            for other in self.automations.readings.values():
                if other.entity_id in found or not member(other):
                    continue
                if any(self._holds(other, r) for r in found.values()):
                    found[other.entity_id] = other
                    grew = True
        return [r for entity_id, r in sorted(found.items()) if entity_id != reading.entity_id]

    def autonomous_here(self, skill: str, area_id: str) -> bool:
        """This skill in this room is on Autonomous, and the limit allows it (20.12)."""
        cap = self.domain_cap(str(self.skill_params.get(skill, {}).get("domain")))
        step = self._skill_step(skill, area_id)
        return (min(step, cap) if cap is not None else step) is Step.AUTONOMOUS

    def _still_ours(self, reading: Reading) -> bool:
        """HouseMind still does what it took over of this automation: every room it teaches
        on Autonomous within the limit, none of its parts off (E4.3, E4.25), and nothing of it
        left alone (B-518) or gone."""
        rules = self._hm.rules_of(reading)
        parts = {str(self.skill_params.get(s, {}).get("domain")) for s, _ in rules}
        if any(part in self.parts_off for part in parts | reading.domains):
            return False
        if not all(self._hm.rule_there(*rule) for rule in rules):
            return False
        # Without a yes to what else stops, HouseMind has to do all of it: also put out the lamp
        # it puts on.
        whole = reading.entity_id not in self._agreed and self.unasked(reading)
        return self.ready_to_take_over(reading, whole=whole)

    def goes_off(self, reading: Reading) -> bool:
        """This automation goes off by itself (E3.50): on Autonomous HouseMind does everything
        it does, for the same reason – or an administrator said yes to the rest before. Not a
        button, a signal or what guards against danger, not one with a time or a condition of its
        own (E4.25), and not one a person switched on or wants to keep."""
        assert self.gate is not None
        entity_id, state = reading.entity_id, self.gate.state
        status = self.automations.status.get(entity_id, AutomationStatus.SEEN)
        if not reading.automation.enabled or entity_id in state.excluded:
            return False
        if status not in (AutomationStatus.SEEN, AutomationStatus.OFFERED):
            return False
        if reading.hand is not None or reading.signal or reading.guard:
            return False
        if not self.unasked(reading):
            return False
        # What HouseMind may not operate itself: another system's, or not yet sure what it is.
        theirs = (state.other_system - self._kept_off) | set(state.from_ai) | set(state.derived)
        if reading.controls & theirs:
            return False
        rules = self._hm.rules_of(reading)
        if not rules or any(self._hm.blind_here(*rule) for rule in rules):
            return False
        return self._still_ours(reading)

    def _takes_now(self) -> bool:
        """HouseMind may take something over now: active, allowed to learn, not paused, no
        alarm, and no version of Home Assistant it does not know (E13.16)."""
        assert self.gate is not None
        state, now = self.gate.state, self.clock.now()
        paused = state.paused_until is not None and now < state.paused_until
        return bool(
            self.learning_allowed
            and self.activated
            and not (state.inactive or state.alarm or state.untested_ha or paused)
        )

    def pairs_for_key(self, key: str) -> set[tuple[str, str]]:
        """The rows (skill × room) an administrator's step for this key covers, as far as an
        automation teaches them: one row, a room, a part or a device."""
        pairs = {p for r in self.automations.readings.values() for p in r.learned}
        if "@" in key:
            skill, _, area_id = key.partition("@")
            return {(skill, area_id)} & pairs
        if key.startswith("area:"):
            return {p for p in pairs if p[1] == key[5:]}
        if key in self.model.entities:
            return {
                p
                for r in self.automations.readings.values()
                if key in r.controls
                for p in r.learned
            }
        return {p for p in pairs if self.skill_params.get(p[0], {}).get("domain") == key}

    async def match_automations(
        self, user_id: str | None, chosen: set[tuple[str, str]] | None = None
    ) -> None:
        """Autonomous means HouseMind does it, so the automation is off; anything less means
        the automation does it again (E3.50, E4.25; bijgesteld 07-12-2026). An automation
        HouseMind does all of goes off by itself, also a new one and for every kind of device;
        one that does more, or has a time or a condition of its own, asks first (bijgesteld
        26-12-2026). The administrators hear which went off, also after their own choice.
        ``chosen``: the rows an administrator just put on
        Autonomous – that also counts for one they once wanted to keep. Back from Autonomous –
        by an administrator, a part limited or off, or a step back – what HouseMind took over
        goes back on at once, so nothing is left undone; the same when what it works on is left
        alone. Autonomous again, or no longer left alone: off again."""
        self._hm.forget_device_rules()  # a step changed, or what is left alone
        off = set(self.automations.turned_off())
        perhaps: list[Reading] = []
        earlier: list[Reading] = []
        guards: list[Reading] = []
        for entity_id in self.automations.turned_off():
            reading = self.automations.readings.get(entity_id)
            if reading is None or entity_id in self._keep_off_chosen:
                continue  # not read yet, or an administrator chose to keep it off
            if self._still_ours(reading):
                if reading.buttons:
                    continue  # first the question whether it is a button (E4.20)
                if self._perhaps_a_button(reading):
                    perhaps.append(reading)
                elif not self.unasked(reading):
                    earlier.append(reading)
                elif reading.guard:
                    guards.append(reading)
                continue
            result = await self.restore_automation(entity_id, user_id, reason="step_down")
            if result["ok"]:
                await self._back_with_it(user_id)
        given_back = off - set(self.automations.turned_off())
        before = set(self.automations.turned_off())
        for reading in sorted(self.automations.readings.values(), key=lambda r: r.automation.name):
            if not chosen or not chosen & set(reading.learned):
                continue
            status = self.automations.status.get(reading.entity_id, AutomationStatus.SEEN)
            if not reading.automation.enabled or status is AutomationStatus.TURNED_OFF:
                continue
            family = self.family(reading)
            if any(r.danger or not self.unasked(r) for r in (reading, *family)):
                continue  # danger (E3.52), or something of its own (E4.25): a yes of its own
            if reading.whole and self._hm.does_all(reading) and self.ready_to_take_over(reading):
                await self.turn_off_automation(reading.entity_id, user_id, itself=True)
        await self._take_over_itself(user_id, again=bool(chosen))
        taken = set(self.automations.turned_off()) - before
        for what, of_a_button in (("given_back", False), ("button_back", True)):
            names = [
                r.automation.name
                for e in sorted(given_back)
                if (r := self.automations.readings.get(e)) is not None
                and (r.hand is not None) is of_a_button
            ]
            if names:
                await self._tell_admins(what, names)
        await self._tell_once(ASKED_BUTTON, "perhaps_button", perhaps)
        # Switched off by an older version, after a yes: it stays so, and they hear it once.
        await self._tell_once(TOLD_GUARD, "guard_off", guards)
        if earlier:
            # Taken over by an older version, that did not ask: it stays off – nobody's house
            # changes by an update – and the administrators hear it, once (E4.26).
            for reading in earlier:
                await self._agree(reading.entity_id, True)
            await self._tell_admins("taken_over_other", [r.automation.name for r in earlier])
        if taken:
            went = [self.automations.readings[e].automation.name for e in sorted(taken)]
            await self._tell_admins("taken_over", went)

    async def _tell_once(self, setting: str, what: str, readings: list[Reading]) -> None:
        """Once per automation HouseMind took over earlier: a button may have started it – that
        question stays in its row (E4.25) –, or it keeps the house safe (B-590)."""
        if not readings:
            return
        told = await self.db.get_setting(setting, []) or []
        new = [r for r in readings if r.entity_id not in told]
        if new:
            await self.db.set_setting(setting, sorted({*told, *(r.entity_id for r in new)}))
            await self._tell_admins(what, [r.automation.name for r in new])

    async def _take_over_itself(self, user_id: str | None, again: bool = False) -> None:
        """Switch off what HouseMind does all of on Autonomous (E3.50): with everything else on
        the same devices, or none of it (E3.51)."""
        if not self._takes_now() or await self.db.get_setting("given_back", False):
            return
        now = self.clock.now()
        for entity_id in sorted(self.automations.readings):
            reading = self.automations.readings[entity_id]
            if not self.goes_off(reading) or not all(map(self.goes_off, self.family(reading))):
                continue
            tried = self._tried_off.get(entity_id)
            if tried is not None and now - tried < TRY_AGAIN and not again:
                continue
            result = await self.turn_off_automation(entity_id, user_id, along=True, itself=True)
            if result["ok"]:
                self._tried_off.pop(entity_id, None)
            else:
                self._tried_off[entity_id] = now

    async def _tell_admins(self, what: str, names: list[str]) -> None:
        """One message to the administrators: which automations went off, or on again."""
        if self.world is None:
            return
        now = self.clock.now()
        await self._raise(
            Kind.INFO,
            f"{what}:{now.isoformat()}",
            f"notify.automation_{what}",
            {"names": ", ".join(f"‘{n}’" for n in names), "count": len(names)},
            self.world.snapshot(now),
            concerns="admins",
        )

    async def load_agreed(self) -> None:
        """The automations an administrator said yes to although they do more (E4.25): after a
        step back they go off again without asking. The first time: what is off now, and what
        went back on because its devices were left alone (B-518)."""
        agreed = await self.db.get_setting(AGREED)
        if agreed is None:
            left = await self.db.get_setting("automation_left_back", []) or []
            agreed = sorted({*map(str, left), *self.automations.turned_off()})
            await self.db.set_setting(AGREED, agreed)
        self._agreed = {str(e) for e in agreed}

    async def _agree(self, entity_id: str, yes: bool) -> None:
        if yes == (entity_id in self._agreed):
            return
        self._agreed ^= {entity_id}
        await self.db.set_setting(AGREED, sorted(self._agreed))

    async def forget_agreed(self) -> None:
        """Learning again (E13.18): a yes to one that does more is asked for anew."""
        self._agreed = set()
        await self.db.set_setting(AGREED, [])

    async def _decline(self, entity_id: str, user_id: str | None) -> None:
        """A person wants it on: it stays on, and HouseMind keeps off its devices."""
        await self.automations.set_status(
            entity_id, AutomationStatus.DECLINED, self.clock.now(), user_id
        )
        await self._agree(entity_id, False)

    async def _back_with_it(self, user_id: str | None) -> list[str]:
        """One came back on: what HouseMind took over with it on the same devices it can no
        longer do, so that goes back on too – or its work stays undone (E4.9)."""
        back: list[str] = []
        again = True
        while again:
            again = False
            for entity_id in self.automations.turned_off():
                reading = self.automations.readings.get(entity_id)
                if reading is None or entity_id in self._keep_off_chosen:
                    continue
                if not any(self._hm.rule_hold(s, a)[0] for s, a in self._hm.rules_of(reading)):
                    continue
                result = await self.restore_automation(
                    entity_id, user_id, reason="step_down", family=False
                )
                if result["ok"]:
                    back.append(reading.automation.name)
                    again = True
        return back

    def _keep_off(self) -> None:
        """While an automation is on, HouseMind only watches its devices (E3.50, E3.53). The
        switches of the hand of the resident are theirs (E4.20)."""
        assert self.gate is not None
        controlled = self.automations.controlled()
        self.gate.state.other_system = (self.gate.state.other_system - self._kept_off) | controlled
        self._kept_off = controlled
        switches = self.automations.hand_switches()
        self.gate.state.hand_switches = switches
        if self.skills is not None and self.skills.hand_switches != switches:
            self.skills.hand_switches = switches  # never one of its lamps
            self.skills.forget()
        if self.lamp_switches_now() != self.lamp_switches:
            self._index_functions()  # a lamp, or the residents' own switch (E5.32)
        self._hm._sort_switches()  # how each works its lamps (E5.34)

    def lamp_switches_now(self) -> set[str]:
        """The switches people work another lamp with (E5.32), from the automations that are
        on – except where an administrator said there is a lamp on the switch as well."""
        return {
            e
            for e in self.automations.lamp_switches(self._lamps_worked)
            if not self._hm.lamp_too(e)
        }

    def _in_scene(self, started: str) -> set[str]:
        """The devices a scene sets, as Home Assistant says."""
        state = self.world.states.get(started) if self.world is not None else None
        if state is None or not started.startswith("scene."):
            return set()
        return {m for m in state.attributes.get("entity_id") or () if isinstance(m, str)}

    def _lamps_worked(self, reading: Reading) -> set[str]:
        """The lamps an automation works: itself, or with a scene or script it starts."""
        assert self.gate is not None
        found = set(reading.controls)
        for started in reading.automation.starts:
            found |= self._in_scene(started)
            for script in self.scripts:
                if script.entity_id == started:
                    found |= {e for step in script.steps for e in targets_of(self.model, step)}
        leds = self.world.status_led_ids if self.world is not None else set()
        return {e for e in found if is_lamp(e, self.gate.state.roles) and e not in leds}

    async def _sync_automations(self) -> None:
        """Read the existing automations again: what they control and what they teach."""
        assert self.gate is not None and self.learning is not None
        try:
            found = await self.ha.automations()
        except (ConnectionError, TimeoutError):
            _LOGGER.warning("Could not read the automations from Home Assistant")
            return
        try:
            self.scripts = await self.ha.scripts()  # only to show where they act (E11.45)
        except (ConnectionError, TimeoutError):
            _LOGGER.warning("Could not read the scripts from Home Assistant")
        for automation in found:
            if automation.entity_id not in self.model.entities:  # made after HouseMind started
                self.model.entities[automation.entity_id] = Entity(
                    automation.entity_id,
                    automation.config_id or automation.entity_id,
                    automation.name,
                )
        self.hand_words.hazard = set(daily_words(self.languages, "hazard"))
        self.hand_words.storm = set(daily_words(self.languages, "storm"))
        # Which on/off sensor is a button of theirs (E4.20): what a person answered, or already
        # said it is something else; for the rest what its name says it is not.
        self.hand_words.not_a_button = self.hand_words.hazard | {
            w for key in NOT_A_BUTTON for w in daily_words(self.languages, key)
        }
        self.hand_words.a_button = set(daily_words(self.languages, "a_button"))
        self.hand_words.pressed = self._hm.pressed_or_not()
        readings = read_automations(
            found,
            self.model,
            self.catalog,
            self.gate.state.roles,
            self.skill_params,
            self.area_roles,
            self.hand_words,
        )
        roles = self.gate.state.roles
        readings = guards_inside(readings, self.scripts, self._in_scene, self.model, roles)
        now = self.clock.now()
        await self.automations.update(readings, now)
        for entity_id in self.automations.turned_off():  # switched on while HouseMind was away
            live = self.world.states.get(entity_id) if self.world is not None else None
            known = self.automations.readings.get(entity_id)
            if known is not None and known.automation.enabled and live and live.state == "on":
                await self._switched_on(entity_id)
        self._keep_off()
        tracker = getattr(self.ha, "tracker", None)
        if tracker is not None:  # what a button does is whoever pressed it (E4.20)
            tracker.hands = self.automations.hands()
            tracker.signals = self.automations.signals()  # what a signal does is nobody's (E3.52)
        self._hm.forget_device_rules()
        self.learning.taught_by = {}
        for reading in sorted(readings, key=lambda r: r.automation.name):
            for pair in reading.learned:
                self.learning.taught_by.setdefault(pair, reading.automation.name)
        # The lamps an automation that is on, or that HouseMind took over, switched on for people
        # coming in: lamps of that room, also a switch that powers one (E5.30).
        self.learning.taught_lamps = {}
        for reading in readings:
            status = self.automations.status.get(reading.entity_id)
            if reading.automation.enabled or status is AutomationStatus.TURNED_OFF:
                for area_id, lamp in reading.lit:
                    self.learning.taught_lamps.setdefault(area_id, set()).add(lamp)
        if not self.learning_allowed:
            return  # B-20: learning only after a yes
        for reading in readings:
            status = self.automations.status.get(reading.entity_id)
            current = reading.automation.enabled or status is AutomationStatus.TURNED_OFF
            if current and reading.entity_id in self.automations.seeded:
                # Read before HouseMind looked at its wait: only the wait, once (E5.2).
                for (skill, area_id), values in reading.values.items():
                    if skill == "light_off_leave" and "hold_minutes" in values:
                        self.learning.seed_hold(area_id, values["hold_minutes"], now)
            if reading.entity_id in self.automations.seeded or not current or not reading.learned:
                continue
            for skill, area_id in reading.learned:
                self.learning.from_automation(
                    skill, area_id, reading.values.get((skill, area_id), {}), now
                )
            await self.automations.mark_seeded(reading.entity_id)

    def button_doubts(self) -> dict[str, list[str]]:
        """What may be a wired button of theirs, until someone answers (E4.20), with the names
        of the automations it starts."""
        assert self.gate is not None
        out: dict[str, list[str]] = {}
        for entity_id, reading in sorted(self.automations.readings.items()):
            ours = self.automations.status.get(entity_id) is AutomationStatus.TURNED_OFF
            if reading.automation.enabled or ours:
                for button in sorted(reading.buttons - self.gate.state.excluded):
                    out.setdefault(button, []).append(reading.automation.name)
        return out

    def buttons_in_the_way(self) -> set[str]:
        """The same, where HouseMind is on Autonomous but keeps off the lamps until someone
        answers: that is worth a question of its own."""
        out: set[str] = set()
        for reading in self.automations.readings.values():
            if not reading.buttons:
                continue
            rules = self._hm.rules_of(reading)
            if any(self._hm._ours(e) for e in reading.controls) or (
                rules and all(self.autonomous_here(*rule) for rule in rules)
            ):
                out |= reading.buttons
        return out

    async def _buttons_known(self) -> None:
        """An answer about a button (E4.20): read the automations again. A button's own stays on,
        or goes back on, and HouseMind works its lamps too; any other goes its usual way."""
        await self._sync_automations()
        await self.match_automations(None)

    async def _review_automations(self, snapshot: WorldState) -> None:
        """Read the automations again and let them follow (E3.50): what HouseMind does itself on
        Autonomous goes off, what it no longer does goes on."""
        await self._sync_automations()
        await self._hm._note_doubts()  # also a button only its automation shows (E4.20)
        if await self.db.get_setting("given_back", False):
            return
        await self.match_automations(None)  # a step up or back by learning, a part off (E4.25)
        asked, now = self._hm.offered_automations(), self.clock.now()
        over = [
            entity_id
            for entity_id, status in self.automations.status.items()
            if status is AutomationStatus.OFFERED
            and (
                entity_id not in asked  # from when it was asked one by one (before 0.4.26)
                or (
                    (reading := self.automations.readings.get(entity_id)) is not None
                    and not reading.automation.enabled
                )
            )
        ]
        for entity_id in over:
            await self.automations.set_status(entity_id, AutomationStatus.SEEN, now, None)
            await self._resolve(f"automation:{entity_id}")
        if over:
            await self._notify()

    def _taken_over(self, domain: str) -> list[str]:
        """The automations HouseMind switched off that touch a part (lighting, covers …)."""
        return [
            entity_id
            for entity_id in self.automations.turned_off()
            if (reading := self.automations.readings.get(entity_id)) and domain in reading.domains
        ]

    async def _after_step_change(
        self,
        before: dict[str, Step | None],
        user_id: str | None = None,
        woke: set[str] | None = None,
    ) -> None:
        """A part's limit changed (E4.25, B-99; bijgesteld 01-11-2026). Set back from
        Autonomous, or off: what HouseMind took over for it goes back on at once, so nobody's
        work is left undone. Lifted to Autonomous, or ``woke`` (on again on Autonomous): the
        administrator's yes for what HouseMind can wholly take over there. A question from
        before goes."""
        chosen: set[tuple[str, str]] = set()
        for part in woke or ():
            chosen |= self.pairs_for_key(part)
        for domain, was in before.items():
            topic = f"restore:{domain}"
            if topic in self._raised:
                await self._resolve(topic)
            if self.domain_cap(domain) in (None, Step.AUTONOMOUS) and was not in (
                None,
                Step.AUTONOMOUS,
            ):
                chosen |= self.pairs_for_key(domain)
        await self.match_automations(user_id, chosen)

    async def answer_restore(self, domain: str, yes: bool, user_id: str | None) -> dict[str, Any]:
        """An administrator's answer (E4.25): yes switches the taken-over automations of that
        part back on (each through the gate); no leaves them off, with "Weer aanzetten"."""
        topic = f"restore:{domain}"
        if topic not in self._raised:
            return {"ok": False, "reason": "already_answered"}
        failed: list[str] = []
        if yes:
            for entity_id in self._taken_over(domain):
                result = await self.restore_automation(entity_id, user_id, reason="step_down")
                if not result["ok"]:
                    failed.append(entity_id)
        await self._resolve(topic)
        await self._notify()
        return {"ok": not failed, "failed": failed}

    async def answer_automation(
        self, entity_id: str, yes: bool, user_id: str | None, later: bool = False
    ) -> dict[str, Any]:
        """An administrator's yes or no to HouseMind's question (E3.50). The first answer
        counts (E4.21): a late phone button changes nothing. ``later``: "Not yet", in the
        question that came from proof (E4.9)."""
        async with self._one_answer:  # two at the same moment: the first one counts
            return await self._answer_automation(entity_id, yes, user_id, later)

    async def _answer_automation(
        self, entity_id: str, yes: bool, user_id: str | None, later: bool
    ) -> dict[str, Any]:
        if self.automations.status.get(entity_id) is not AutomationStatus.OFFERED:
            return {"ok": False, "reason": "already_answered"}
        offered = self._hm._proof_offers.get(entity_id)
        if offered is not None:
            action = "yes" if yes else "later" if later else "no"
            return await self._hm.answer_offer(entity_id, offered, action, user_id)
        if yes:
            return await self.turn_off_automation(entity_id, user_id)
        await self._decline(entity_id, user_id)
        await self._resolve(f"automation:{entity_id}")
        await self._notify()
        return {"ok": True}

    async def turn_off_automation(
        self, entity_id: str, user_id: str | None, along: bool = False, itself: bool = False
    ) -> dict[str, Any]:
        """Switch an automation off: after an administrator's yes – in the question or in the
        house settings – or by itself (``itself``), as Autonomous is the yes (E3.50). Only when
        HouseMind can do all of it; never deleted, and HouseMind remembers it to switch it back
        on (E13.19). ``along`` (E4.25, the question in the row or Vesta's): the yes covered its
        other rows – they go to Autonomous as the administrator's own step – and what else
        stops with it, which the question named."""
        reading = self.automations.readings.get(entity_id)
        if reading is None:
            return {"ok": False, "reason": "unknown_automation"}
        if self.automations.status.get(entity_id) is AutomationStatus.TURNED_OFF:
            return {"ok": False, "reason": "already_off"}
        if not reading.automation.enabled:
            return {"ok": False, "reason": "already_off"}
        if not along and not self._hm.does_all(reading):
            return {"ok": False, "reason": "not_whole"}  # HouseMind would not do all of it
        if along and (reading.guard or not self._hm.rules_of(reading)):
            # Nothing of it HouseMind does, or it keeps the house safe: only an administrator
            # switches that off, themselves, in the list (B-590).
            return {"ok": False, "reason": "not_whole"}
        # The others on the same devices go with it (E3.51) – or none goes: one left on keeps
        # HouseMind off those devices, and the work of this one would be left undone.
        family = self.family(reading)
        kept = [r.automation.name for r in family if not self._hm.can_go(r)]
        if kept:
            return {"ok": False, "reason": "held_by", "by": kept}
        if along:
            for one in (reading, *family):
                for skill, area_id in one.learned:
                    if not self.autonomous_here(skill, area_id):
                        await self.set_admin_step(
                            f"{skill}@{area_id}", "autonomous", user_id, match=False
                        )
        if not all(self.ready_to_take_over(r, whole=not along) for r in (reading, *family)):
            return {"ok": False, "reason": "not_ready"}
        self._keep_off_chosen.discard(entity_id)
        assert self.gate is not None
        now = self.clock.now()
        topic = f"automation:{entity_id}"
        name = reading.automation.name
        decision = await self.gate.submit(
            ActionRequest(
                Layer.PERSON_ANSWER,
                entity_id,
                TURN_OFF,
                reason="take_over",
                created_at=now,
                user_id=user_id,
                facts={"automation": reading.automation.name, "itself": itself},
            )
        )
        await self._record(decision)
        if decision.executed:
            await self.automations.set_status(entity_id, AutomationStatus.TURNED_OFF, now, user_id)
            self.automations.switched(entity_id, on=False)
            if not itself and not self.unasked(reading):
                await self._agree(entity_id, True)  # the yes also holds after a step back
            for other in family:  # on the same devices: off with it (E3.51)
                done = await self.gate.submit(
                    ActionRequest(
                        Layer.PERSON_ANSWER,
                        other.entity_id,
                        TURN_OFF,
                        reason="take_over",
                        created_at=now,
                        user_id=user_id,
                        facts={
                            "automation": other.automation.name,
                            "with": name,
                            "itself": itself,
                        },
                    )
                )
                await self._record(done)
                if done.executed:
                    await self.automations.set_status(
                        other.entity_id, AutomationStatus.TURNED_OFF, now, user_id
                    )
                    self.automations.switched(other.entity_id, on=False)
                    if not itself and not self.unasked(other):
                        await self._agree(other.entity_id, True)
                    await self._resolve(f"automation:{other.entity_id}")
            self._keep_off()
            await self._resolve(topic)
        await self._notify()
        return {"ok": decision.executed, "reason": decision.reason}

    async def leave_automation(self, entity_id: str, user_id: str | None) -> dict[str, Any]:
        """'No' to switching it off (E4.25, in the row or to Vesta): it stays on and HouseMind
        keeps watching its devices; the question goes, a button stays."""
        if entity_id not in self.automations.readings:
            return {"ok": False, "reason": "unknown_automation"}
        if self.automations.status.get(entity_id) is AutomationStatus.TURNED_OFF:
            return {"ok": False, "reason": "already_off"}
        await self._decline(entity_id, user_id)
        await self._resolve(f"automation:{entity_id}")
        await self._notify()
        return {"ok": True}

    async def keep_automation_off(self, entity_id: str, user_id: str | None) -> dict[str, Any]:
        """'No' to switching it on again after a step back (E4.25): it stays off; the question
        goes and 'Weer aanzetten' stays."""
        if self.automations.status.get(entity_id) is not AutomationStatus.TURNED_OFF:
            return {"ok": False, "reason": "not_turned_off"}
        reading = self.automations.readings.get(entity_id)
        if reading is not None and self._perhaps_a_button(reading) and self._still_ours(reading):
            await self._agree(entity_id, True)  # no button of theirs: HouseMind goes on (E4.20)
        else:
            self._keep_off_chosen.add(entity_id)
            await self.db.set_setting("automation_keep_off", sorted(self._keep_off_chosen))
        await self._notify()
        return {"ok": True}

    async def restore_automation(
        self, entity_id: str, user_id: str | None, reason: str = "undo", family: bool = True
    ) -> dict[str, Any]:
        """Switch an automation HouseMind switched off back on – always possible, also during
        a pause (E3.50, E13.19). After an undo HouseMind does not ask about it again. The ones it
        switched off on the same devices come back with it (E3.51): with this one on, HouseMind
        only watches those devices, so their work would be left undone."""
        if self.automations.status.get(entity_id) is not AutomationStatus.TURNED_OFF:
            return {"ok": False, "reason": "not_turned_off"}
        reading = self.automations.readings.get(entity_id)
        others = self.family(reading, on=False) if family and reading is not None else []
        assert self.gate is not None
        now = self.clock.now()
        decision = await self.gate.submit(
            ActionRequest(
                Layer.RESTORE,
                entity_id,
                TURN_ON,
                reason=reason,
                created_at=now,
                user_id=user_id,
            )
        )
        await self._record(decision)
        if decision.executed:
            # Given back, or a part set back from Autonomous (E4.25): not a "no" to this
            # automation, so it goes off again later. An undo is a "no".
            if reason in ("give_back", "step_down"):
                await self.automations.set_status(entity_id, AutomationStatus.SEEN, now, user_id)
                if reason == "give_back":
                    await self._agree(entity_id, False)
            else:
                await self._decline(entity_id, user_id)
            self.automations.switched(entity_id, on=True)
            if entity_id in self._keep_off_chosen:
                self._keep_off_chosen.discard(entity_id)
                await self.db.set_setting("automation_keep_off", sorted(self._keep_off_chosen))
            for other in others:  # on the same devices: back with it (E3.51)
                await self.restore_automation(other.entity_id, user_id, reason, family=False)
            self._keep_off()
            await self._notify()
        return {"ok": decision.executed, "reason": decision.reason}

    async def _automation_switched(self, change: StateChange) -> None:
        """An automation went on or off. What a person switches themselves stays so (E3.50):
        one switched on – also one that was off all along – HouseMind keeps off, it no longer
        goes off by itself; one switched off, HouseMind does not switch on."""
        if change.new is None or change.new.state not in ("on", "off"):
            return
        on = change.new.state == "on"
        entity_id = change.entity_id
        self.automations.switched(entity_id, on)
        self._keep_off()
        if change.source is Source.HOUSEMIND:
            return
        status = self.automations.status.get(entity_id)
        now = self.clock.now()
        if on and status is AutomationStatus.TURNED_OFF:
            await self._switched_on(entity_id)
        elif on and change.old is not None and change.old.state == "off":
            # Really from off to on: not a new one, a restart or a reload of Home Assistant.
            if status in (AutomationStatus.SEEN, AutomationStatus.OFFERED):
                await self._decline(entity_id, None)
                await self._resolve(f"automation:{entity_id}")
        elif not on and status is AutomationStatus.OFFERED:
            await self.automations.set_status(entity_id, AutomationStatus.SEEN, now, None)
            await self._resolve(f"automation:{entity_id}")

    async def _switched_on(self, entity_id: str) -> None:
        """Someone switched one back on that HouseMind switched off: "keep it". The others on its
        devices come back too (E3.51), and what went with it cannot do its work now (E4.9)."""
        await self._decline(entity_id, None)
        reading = self.automations.readings.get(entity_id)
        for other in self.family(reading, on=False) if reading is not None else []:
            await self.restore_automation(other.entity_id, None, "step_down", family=False)
        await self._back_with_it(None)
