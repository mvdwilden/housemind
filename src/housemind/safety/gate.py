"""The safety gate (H4.1): the only way any action reaches Home Assistant (E9.1).

Every action request – from emergency reactions, reflexes, the planner, learning, AI, house
rules or a person's answer – passes the same six steps:

1. real and valid      known source, exactly one known entity, fresh context
2. allowed             catalogue allow-list, values, hard limits (in code), safe direction
3. may it now          pause, people win, house rules; another system: only watch
4. step                strictest of catalogue, administrator and the skill's own step
5. sensible            switching limits, battery devices
6. done                Home Assistant confirms

The outcome is always one of: executed, proposal, observed only, or denied *with a reason*
(that reason feeds "why not?", E11.39).

A device that another system or an existing Home Assistant automation controls is only
watched (E3.50, E3.53): HouseMind keeps off it, but still learns from what happens to it (E3.49).
An existing automation is only ever switched off after a person's yes – to that automation, or to
Autonomous for everything it does –, and back on when a person or the give-back asks for it, or
when HouseMind no longer does its work (E3.50, E13.19).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Coroutine, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum
from functools import partial
from typing import Any

from housemind.core.clock import Clock
from housemind.core.model import Entity, HouseModel
from housemind.ha.adapter import REGISTRY_FIELDS, ActionResult, HomeAssistant
from housemind.knowledge.catalog import Catalog, DeviceKind, SafetyClass, Step
from housemind.knowledge.matcher import recognise
from housemind.safety.hard_limits import AUTOMATION_SWITCH, Guarded, hard_limit_reason

# Welterusten (E3.48): what goes off and shut when the house goes to sleep.
GOODNIGHT = frozenset({"light_off_sleep", "covers_close_sleep"})


class Layer(StrEnum):
    """Where an action request comes from (H3.5)."""

    EMERGENCY = "emergency"
    REFLEX = "reflex"
    PLANNER = "planner"
    LEARNING = "learning"
    AI = "ai"
    HOUSE_RULE = "house_rule"
    PERSON_ANSWER = "person_answer"  # someone pressed "Do it" on a proposal
    # A person's own command to Vesta: their hand, as a switch on the wall (E10.44, B-535).
    # Only the fixed limits, what the device can do and an alarm stop it; HouseMind's own
    # rules – people win, a step, a house rule, Met rust laten – are for HouseMind itself.
    PERSON = "person"
    RESTORE = "restore"  # an automation HouseMind switched off goes back on (E3.50, E13.19)
    TRIAL = "trial"  # level Carefree: a careful try instead of asking (E4.12)
    TEST = "test"  # Test het huis: an administrator's Probeer nu (E17.5, B-390)
    API = "api"


class Outcome(StrEnum):
    EXECUTED = "executed"
    PROPOSED = "proposed"
    OBSERVED = "observed"
    DENIED = "denied"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ActionRequest:
    layer: Layer
    entity_id: str
    action: str
    data: dict[str, Any] = field(default_factory=dict)
    reason: str = ""
    confidence: float | None = None
    skill: str | None = None
    area_id: str | None = None
    created_at: datetime | None = None
    user_id: str | None = None
    facts: dict[str, Any] = field(default_factory=dict)  # for the explanation (H3.6)


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass(frozen=True, slots=True)
class Decision:
    request: ActionRequest
    outcome: Outcome
    reason: str | None
    step: Step | None
    checks: tuple[Check, ...]
    at: datetime
    context_id: str | None = None

    @property
    def executed(self) -> bool:
        return self.outcome is Outcome.EXECUTED


def watched(other_system: set[str], entity_id: str, members: Iterable[str] = ()) -> bool:
    """HouseMind only watches this: another system or an automation steers it (E3.50, E3.53). A
    group only when it steers the group itself or at least half of its lamps; one lamp in a
    bigger group is that lamp's business, as with a lamp left alone (E3.29, E4.9)."""
    if entity_id in other_system:
        return True
    lamps = tuple(members)
    return bool(lamps) and 2 * sum(1 for lamp in lamps if lamp in other_system) >= len(lamps)


@dataclass(slots=True)
class GateState:
    """Everything outside the request that the gate needs to know."""

    paused_until: datetime | None = None
    paused_domains: dict[str, datetime] = field(default_factory=dict)
    people_win_until: dict[str, datetime] = field(default_factory=dict)
    # When a person's hand last changed each device: a lamp with standen on and minutes of its
    # own goes off that many minutes after the hand, once its room is empty (16-12-2026).
    hand_at: dict[str, datetime] = field(default_factory=dict)
    # Lamps a signal uses (E3.52): the alarm's colour, the doorbell's blink. HouseMind keeps off
    # them while it lasts; nobody's doing, so it teaches nothing and holds no room.
    signal_until: dict[str, datetime] = field(default_factory=dict)
    # Lamps whose standen an administrator is setting now (E5.17): while that window is open,
    # HouseMind's own rules and proposals keep off them; the window renews it while it is open.
    setting_until: dict[str, datetime] = field(default_factory=dict)
    # Devices an administrator plays a situation out on in Test het huis (E17.5, B-445): while
    # the minute runs, HouseMind's everyday rules keep off them, so the real moment does not
    # undo the test at once.
    testing_until: dict[str, datetime] = field(default_factory=dict)
    # Lights a person switched on and then left the room with (E4.17): only turning them off
    # because nobody is there is HouseMind's again.
    released: set[str] = field(default_factory=set)
    # Lamps whose hand choice no longer holds for someone coming in (E4.18): the one who chose
    # left, or nobody was there. Coming in is a new moment; putting them out is ``released``.
    come_in: set[str] = field(default_factory=set)
    other_system: set[str] = field(default_factory=set)
    # The switches of the day's rhythm HouseMind switched off itself (E5.23): those it may put
    # back on, as with an automation it took over.
    day_rhythm_taken: set[str] = field(default_factory=set)
    untested_ha: bool = False
    # Actions Home Assistant no longer offers (the self-check after a start, E13.15).
    broken_actions: set[str] = field(default_factory=set)
    # Home Assistant's own actions per domain (from the self-check): what a person may ask
    # Vesta for on a device HouseMind has no kind for (E10.44).
    ha_actions: dict[str, set[str]] = field(default_factory=dict)
    # Whether Home Assistant can reach a device at this moment.
    reachable: Callable[[str], bool] = field(default=lambda entity_id: True)
    protected_entities: set[str] = field(default_factory=set)
    roles: dict[str, str] = field(default_factory=dict)  # entity_id -> role (house knowledge)
    # What opens a garage door, gate or door, what cooks, and what works the alarm or the main
    # tap (E9.3, E9.5), found from the house itself. Kept apart from ``roles``, so no label, AI
    # finding or learned role can ever overwrite it (QA 3, gat 1).
    guarded: Guarded = field(default_factory=Guarded)
    # Roles only AI gave, not yet confirmed (E3.12, design 50.8): HouseMind watches and learns
    # these devices as that kind, but proposes and does nothing with them until a Klopt.
    from_ai: set[str] = field(default_factory=set)
    # Roles HouseMind derived itself from behaviour (E3.13), not yet confirmed: the same.
    derived: set[str] = field(default_factory=set)
    excluded: set[str] = field(default_factory=set)  # excluded by a user (level 3/4)
    # A setting or a status of a device, by its function (E3.17, design 51.6): HouseMind never
    # switches it itself, nor on an AI's request; a person's "Do it" may.
    leave_alone: set[str] = field(default_factory=set)
    # The switches and buttons of the hand of the resident (E4.20): the residents' own way to
    # work a lamp. HouseMind never switches one itself; a person's "Do it" may.
    hand_switches: set[str] = field(default_factory=set)
    admin_max_step: dict[str, Step] = field(default_factory=dict)  # "domain", "area:x", entity
    skill_step: Callable[[str, str | None], Step] = field(default=lambda skill, area: Step.OBSERVE)
    # The same for one device, when an administrator may set a step for it (20.10).
    device_step: Callable[[str, str | None, str], Step] | None = None
    house_rule_veto: Callable[[ActionRequest], str | None] = field(default=lambda request: None)
    # Altijd aan ("on") or Altijd uit ("off") of a lamp (E5.31): HouseMind's own doing never
    # puts a lamp on Altijd uit on, nor a lamp on Altijd aan off or elsewhere.
    kept: Callable[[str], str | None] = field(default=lambda entity_id: None)
    # The part of a request when that part is off (E4.3): then nothing of it, but emergencies.
    part_off: Callable[[ActionRequest], str | None] = field(default=lambda request: None)
    # Test het huis, the testkwartier (E17.8, B-391): per (part, room) until when it stands on
    # Autonomous, and the test's id; ``part_of`` says the part of a request.
    tests: dict[tuple[str, str], tuple[datetime, int]] = field(default_factory=dict)
    part_of: Callable[[ActionRequest], str | None] = field(default=lambda request: None)
    # Under which names a pause of the request's part is kept (E4.33).
    pause_keys: Callable[[ActionRequest], tuple[str, ...]] = field(default=lambda request: ())
    # What HouseMind let out or shut itself against the sun (E6.5, E6.6): bringing that back
    # needs no new yes, and a sunscreen comes in also while HouseMind pauses.
    put_out: Callable[[str], bool] = field(default=lambda entity_id: False)
    # What a device needs at the moment it starts, whoever asks (QA 2, B-172): a mower only
    # with nobody outside, no rain and in its hours; a robot vacuum in its hours; a sunscreen
    # before it goes out: little wind, no rain (E6.5).
    conditions: Callable[[ActionRequest, Entity], str | None] = field(
        default=lambda request, entity: None
    )
    battery_powered: set[str] = field(default_factory=set)
    # Smoke, CO or gas is on: nothing but the emergency reactions switches (E9.7).
    alarm: bool = False
    # The burglar alarm is going off: the lamps it put on stay on and what it opened stays open
    # (E5.8, E9.14). Only HouseMind's own rules wait; a person's hand and a command still go.
    burglary: Callable[[], bool] = field(default=lambda: False)
    # "Nog niet actief" (E13.4): after the factory settings and a new installation, until an
    # administrator finished the introduction – only emergencies and giving back pass.
    inactive: bool = False
    # Energy devices HouseMind set itself (B-203): putting them back is giving back (E8.16).
    owned: set[str] = field(default_factory=set)
    # Entities HouseMind switched off in Home Assistant after a yes (Home Assistant netjes,
    # B-243): only these may be switched back on by it.
    tidy_off: set[str] = field(default_factory=set)
    # A "Do it" on a part of energy that proposes (E8.8, B-217): until then the plan may
    # follow up within that step without asking again.
    leases: dict[str, datetime] = field(default_factory=dict)
    # Writing sparingly (E-340, K3): integrations that go through the cloud (one write a
    # minute for all of them together), integrations whose device wears its memory with every
    # write, and grid-code words that are never touched.
    cloud: set[str] = field(default_factory=set)
    flash: set[str] = field(default_factory=set)
    netcode: tuple[str, ...] = ()

    def lamp_switch(self, entity_id: str) -> bool:
        """A switch or plug that surely powers a lamp (E5.30): somebody said so, not only AI or
        what HouseMind saw it do, and not the switch people work another lamp with (E5.32)."""
        return (
            entity_id.startswith("switch.")
            and self.roles.get(entity_id) == "light"
            and entity_id not in self.from_ai
            and entity_id not in self.derived
            and entity_id not in self.hand_switches
        )

    @property
    def openers(self) -> frozenset[str]:
        """What opens a garage door, gate or door."""
        return self.guarded.openers

    def signalling(self, entity_id: str, now: datetime) -> bool:
        """A signal is using this lamp now (E3.52)."""
        until = self.signal_until.get(entity_id)
        return until is not None and now < until

    def setting(self, entity_id: str, now: datetime) -> bool:
        """Someone is setting this lamp's standen now (E5.17)."""
        until = self.setting_until.get(entity_id)
        return until is not None and now < until

    def testing(self, entity_id: str, now: datetime) -> bool:
        """A test of Test het huis has this device now (E17.5)."""
        until = self.testing_until.get(entity_id)
        return until is not None and now < until


_STALE_AFTER = timedelta(seconds=5)
# In an emergency a device that does not answer counts as "did not respond" after this; the
# others never wait for it (safety/reaction.py).
_EMERGENCY_ANSWER_S = 10.0
# What HouseMind does by itself waits this long for a device's answer; then the house goes on, and
# the answer comes when it comes (E16.1: half a second from someone coming in to the light, also
# when a lamp in another room says nothing). One device silent already: the next ones wait less.
ANSWER_S = 0.25
NEXT_ANSWER_S = 0.02
ASKED = "asked"  # step 6 of a decision: no answer yet
OVERTAKEN = "overtaken"  # it waited, and something newer went before it
ANSWERED_BY = timedelta(seconds=30)  # nothing heard by then: the adapter gave up, and said so
# Home Assistant netjes (B-243): never switched off in the registry, whatever is wrong with it.
_TIDY_NEVER_DOMAINS = frozenset({"alarm_control_panel", "lock", "siren", "valve"})
_TIDY_NEVER_CLASSES = frozenset({"smoke", "carbon_monoxide", "gas", "moisture", "safety"})
# Never stopped by a pause, people win, house rules or switching limits: emergencies, and
# giving back what HouseMind took over ("switching it back on is always possible", E3.50).
_PEOPLE_EXEMPT = frozenset({Layer.EMERGENCY, Layer.RESTORE})
_A_PERSON = frozenset({Layer.PERSON_ANSWER, Layer.RESTORE, Layer.PERSON})  # a person's own
# Asked for now by a person: no "people win" and no minimum interval (a test, B-390).
_ASKED = frozenset({Layer.PERSON_ANSWER, Layer.TEST, Layer.PERSON})
# What Home Assistant can always do with a device of this domain, when its list of actions is
# not known yet: what a person may ask Vesta for on a device HouseMind has no kind for.
_HA_BASIC = {
    "light": {"turn_on", "turn_off", "toggle"},
    "switch": {"turn_on", "turn_off", "toggle"},
    "fan": {"turn_on", "turn_off", "toggle", "set_percentage"},
    "cover": {"open_cover", "close_cover", "stop_cover", "set_cover_position"},
    "climate": {"set_temperature", "turn_on", "turn_off", "set_hvac_mode", "set_preset_mode"},
    "media_player": {"turn_on", "turn_off", "media_play", "media_pause", "media_stop"},
    "scene": {"turn_on"},
    "script": {"turn_on"},
    "select": {"select_option"},
    "input_select": {"select_option"},
    "number": {"set_value"},
    "input_number": {"set_value"},
    "input_boolean": {"turn_on", "turn_off", "toggle"},
    "button": {"press"},
    "input_button": {"press"},
    "vacuum": {"start", "return_to_base", "stop", "pause"},
    "humidifier": {"turn_on", "turn_off", "set_humidity"},
    "water_heater": {"set_temperature", "turn_on", "turn_off"},
}
# What HouseMind does by itself, from its skills: what a testkwartier lifts (B-391).
# Someone asked for this device itself, here and now.
_SOMEONE_ASKED = frozenset({Layer.PERSON, Layer.PERSON_ANSWER, Layer.TEST, Layer.API})
_EVERYDAY = frozenset({Layer.REFLEX, Layer.LEARNING, Layer.PLANNER, Layer.TRIAL})
# HouseMind's own doing: what waits while an administrator sets a lamp's standen (E5.17).
_OWN_DOING = _EVERYDAY | {Layer.AI, Layer.HOUSE_RULE}
_RESTORE_ACTION = "automation.turn_on"
# What a lamp on Altijd aan or Altijd uit is kept from (E5.31): a lamp, or a switch that is one.
_LAMP_ON = frozenset({"light.turn_on", "switch.turn_on", "light.toggle", "switch.toggle"})
_LAMP_ACTIONS = _LAMP_ON | {"light.turn_off", "switch.turn_off"}
_ALWAYS_ON = "always_on"  # levels.ALWAYS_ON: back on, on its stand (E5.31)
# Refused because of what an administrator set for that lamp: no news, so never in the Logboek
# (the administrator, 24-12-2026).
KEPT_AS_SET = frozenset({"always_on", "always_off"})
CLOUD_GAP = timedelta(minutes=1)  # E-340: via the cloud at most once a minute, all together
FLASH_GAP_S = 300.0  # a device that wears its memory: at least five minutes between writes


def not_done(error: str | None) -> tuple[Outcome, str]:
    """What an order that was not carried out is called: something newer went before it, or the
    device said nothing."""
    if error == OVERTAKEN:
        return Outcome.DENIED, OVERTAKEN
    return Outcome.FAILED, "device_did_not_respond"


class SafetyGate:
    def __init__(
        self,
        clock: Clock,
        ha: HomeAssistant,
        catalog: Catalog,
        model: HouseModel,
        state: GateState | None = None,
    ) -> None:
        self._clock = clock
        self._ha = ha
        self.catalog = catalog
        self.model = model
        self.state = state or GateState()
        # Results of a Z-Wave multicast the runtime already sent: (device, action) → what came of
        # it (E3.28). Only for that same action.
        self.done_together: dict[tuple[str, str], asyncio.Task[ActionResult]] = {}
        # Work that goes on beside this, and what to do when a late answer is a no (E1.8).
        self.beside: Callable[[Coroutine[Any, Any, Any], str], asyncio.Task[Any]] = (
            lambda work, name: asyncio.create_task(work, name=f"housemind-{name}")
        )
        self.refused_late: Callable[[Decision, ActionResult], object] = lambda decision, result: (
            None
        )
        self._no_answer_yet: dict[asyncio.Task[ActionResult], str] = {}
        self._asked_last: dict[str, int] = {}  # per device: the number of the newest order
        self._orders = 0
        self._last_change: dict[str, datetime] = {}
        self._cloud_last: datetime | None = None
        self._changes_today: dict[tuple[str, str], int] = {}

    # -- public -------------------------------------------------------------------------

    async def submit(self, request: ActionRequest) -> Decision:
        decision = self.evaluate(request)
        if decision.outcome is not Outcome.EXECUTED:
            return decision
        request = decision.request  # a testkwartier marks it as a test (B-391)
        if request.layer is not Layer.EMERGENCY and not self.state.reachable(request.entity_id):
            # Home Assistant takes the order all the same, and nothing would happen. In an
            # emergency it is asked anyway: it may just be back.
            unreachable = Check("6_done", False, "unavailable")
            return Decision(
                request,
                Outcome.FAILED,
                "device_unreachable",
                decision.step,
                (*decision.checks, unreachable),
                decision.at,
            )
        # Already done together with others in one radio message (Z-Wave multicast, E3.28). An
        # emergency always asks itself: what was sent just before it was for something else.
        together = None
        if request.layer is not Layer.EMERGENCY:
            together = self.done_together.pop((request.entity_id, request.action), None)
        late = None
        still = self._newest(request)
        if request.layer in _OWN_DOING and request.action not in AUTOMATION_SWITCH:
            result, late = await self._ask(request, together, still)
        else:
            result = await self._order(request, together, still)
        checks = (*decision.checks, Check("6_done", result.ok, result.error or ""))
        if not result.ok:
            outcome, reason = not_done(result.error)
            return Decision(request, outcome, reason, decision.step, checks, decision.at)
        now = self._clock.now()
        before = self._last_change.get(request.entity_id)
        self._last_change[request.entity_id] = now
        entity = self.model.entities.get(request.entity_id)
        if entity is not None and entity.platform in self.state.cloud:
            self._cloud_last = now
        key = (request.entity_id, now.date().isoformat())
        if self._changes_today and next(iter(self._changes_today))[1] != key[1]:
            # A new day: what was counted before counts no more.
            self._changes_today = {k: n for k, n in self._changes_today.items() if k[1] == key[1]}
        self._changes_today[key] = self._changes_today.get(key, 0) + 1
        done = Decision(
            request, Outcome.EXECUTED, None, decision.step, checks, decision.at, result.context_id
        )
        if late is not None:
            late.add_done_callback(partial(self._answered_late, done, now, before))
        return done

    def _newest(self, request: ActionRequest) -> Callable[[], bool]:
        """This is the newest order for this device now. What comes back says later whether it
        still may go: an order that waited – for the one before it, or for a radio message to
        more lamps – never goes over a newer order, over a hand, or over an emergency or the
        burglar alarm (E4.17, E9.7, E9.14)."""
        self._orders = number = self._orders + 1
        whole = (request.entity_id, *self.model.groups.get(request.entity_id, ()))
        within = (g for g, members in self.model.groups.items() if request.entity_id in members)
        for one in (*whole, *within):
            self._asked_last[one] = number
        hands = [self.state.hand_at.get(one) for one in whole]

        def still() -> bool:
            if any(self._asked_last.get(one) != number for one in whole):
                return False
            if [self.state.hand_at.get(one) for one in whole] != hands:
                return False
            return not (
                request.layer in _OWN_DOING
                and (self.state.alarm or self._quiet_for_burglary(request.entity_id, whole))
            )

        return still

    def _quiet_for_burglary(self, entity_id: str, whole: tuple[str, ...]) -> bool:
        """The burglar alarm goes off, and this is a lamp or a cover: HouseMind's own rules
        leave it as the reaction put it (E9.14)."""
        return (
            entity_id.split(".", 1)[0] in ("light", "cover")
            or any(self.state.lamp_switch(one) for one in whole)
        ) and self.state.burglary()

    async def _order(
        self,
        request: ActionRequest,
        together: asyncio.Task[ActionResult] | None,
        still: Callable[[], bool],
    ) -> ActionResult:
        """One order to one device – or the one it shares with others (E3.28); when that does not
        work, its own after all."""
        if together is not None:
            shared = await asyncio.shield(together)
            if shared.ok:
                return shared
            if not still():
                return ActionResult(ok=False, error=OVERTAKEN)
        return await self._call(request)

    async def _ask(
        self,
        request: ActionRequest,
        together: asyncio.Task[ActionResult] | None,
        still: Callable[[], bool],
    ) -> tuple[ActionResult, asyncio.Task[ActionResult] | None]:
        """HouseMind's own order: what came of it, or – no answer in time – that it is asked,
        and the task that still waits. What one device is asked goes in order, and of what
        waits only the newest."""
        earlier = [t for t, of in self._no_answer_yet.items() if of == request.entity_id]

        async def in_turn() -> ActionResult:
            if earlier:
                await asyncio.wait(earlier)
                if not still():
                    return ActionResult(ok=False, error=OVERTAKEN)
            return await self._order(request, together, still)

        task = self.beside(in_turn(), "order")
        await asyncio.wait({task}, timeout=NEXT_ANSWER_S if self._no_answer_yet else ANSWER_S)
        if task.done():
            return task.result(), None
        self._no_answer_yet[task] = request.entity_id
        task.add_done_callback(lambda done: self._no_answer_yet.pop(done, None))
        return ActionResult(ok=True, error=ASKED), task

    def _answered_late(
        self,
        decision: Decision,
        at: datetime,
        before: datetime | None,
        task: asyncio.Task[ActionResult],
    ) -> None:
        """The answer came after the house went on. A yes changes nothing; after a no it did not
        happen, so it does not count as switching either."""
        if task.cancelled():
            return
        error = task.exception()
        result = task.result() if error is None else ActionResult(ok=False, error=str(error))
        if result.ok:
            return
        entity_id = decision.request.entity_id
        if self._last_change.get(entity_id) == at:
            if before is None:
                del self._last_change[entity_id]
            else:
                self._last_change[entity_id] = before
        key = (entity_id, at.date().isoformat())
        if self._changes_today.get(key, 0) > 0:
            self._changes_today[key] -= 1
        self.refused_late(decision, result)

    async def _call(self, request: ActionRequest) -> ActionResult:
        """Home Assistant does it. An emergency does not wait half a minute for one device."""
        limit = _EMERGENCY_ANSWER_S if request.layer is Layer.EMERGENCY else None
        try:
            async with asyncio.timeout(limit):
                return await self._ha.call_action(request.action, request.entity_id, request.data)
        except TimeoutError:
            return ActionResult(ok=False, error="no answer in time")

    def evaluate(self, request: ActionRequest, lifted: bool = False) -> Decision:
        """Steps 1–5 without executing anything (also used for "what would you do?").
        ``lifted``: as if the skill stood on Autonomous in that room – 'Op Autonoom …' in Test
        het huis (design 70.2); the catalogue and every other limit still hold."""
        now = self._clock.now()
        checks: list[Check] = []
        quarter = self._quarter(request, now)
        if quarter is not None:
            # A testkwartier (B-391): as on Autonomous, and the decision says it was a test.
            lifted = True
            request = replace(request, facts={**request.facts, "test": quarter})

        def deny(name: str, reason: str) -> Decision:
            checks.append(Check(name, False, reason))
            return Decision(request, Outcome.DENIED, reason, None, tuple(checks), now)

        # 1. Real and valid
        entity = self.model.entities.get(request.entity_id)
        if entity is None:
            return deny("1_valid", "unknown_entity")
        if request.action.split(".", 1)[0] != entity.domain:
            return deny("1_valid", "action_domain_mismatch")
        if entity.disabled:
            return deny("1_valid", "entity_disabled")
        if (
            request.created_at is not None
            and now - request.created_at > _STALE_AFTER
            # What was wise five seconds ago may not be now – but a fire is still a fire: the
            # reaction itself stops when the emergency is over (safety/reaction.py).
            and request.layer is not Layer.EMERGENCY
        ):
            return deny("1_valid", "stale_context")
        if (
            request.layer is Layer.RESTORE
            and request.action != _RESTORE_ACTION
            and request.entity_id not in self.state.owned
            and request.entity_id not in self.state.day_rhythm_taken
        ):
            return deny("1_valid", "restore_only_automations")
        checks.append(Check("1_valid", True))

        # 2. Allowed
        role = self.state.roles.get(entity.entity_id)
        limit = hard_limit_reason(
            entity,
            request.action,
            request.data,
            role,
            self.state.protected_entities,
            self.state.guarded,
        )
        if limit is not None:
            return deny("2_allowed", f"hard_limit:{limit}")
        # Perhaps a door (E9.3, E9.4): HouseMind leaves it alone, also at smoke and burglary,
        # until it is sure. A person may ask for what Home Assistant calls a lamp; a switch
        # called a door could unlock it for a voice at the window.
        if (
            entity.entity_id in self.state.guarded.unsure
            and not request.action.endswith((".turn_off", ".close_cover", ".stop_cover"))
            and (entity.domain != "light" or request.layer not in _SOMEONE_ASKED)
        ):
            return deny("2_allowed", "maybe_a_door")
        # A switch called "Alarm" may be the alarm system, and one called "Kookeiland" the hob
        # (E9.3, E9.5): only the safe way, for a person too, until an administrator says which.
        if entity.entity_id in self.state.guarded.perhaps_alarm:
            if not request.action.endswith(".turn_on"):
                return deny("2_allowed", "maybe_the_alarm")
        if entity.entity_id in self.state.guarded.perhaps_cooking:
            if not request.action.endswith(".turn_off"):
                return deny("2_allowed", "maybe_a_cooker")
        # A group answers for its lamps (E3.28): one switched by hand, watched by another system
        # or under a house rule holds the whole group back. Met rust laten (E3.29): what is
        # ticked is never addressed itself, and a group ticked holds all that is in it; a lamp
        # ticked by itself goes along with a group that steers it (the administrator's choice).
        members = self.model.groups.get(entity.entity_id, ())
        whole = (entity.entity_id, *members)
        held = self.model.held
        hand = request.layer is Layer.PERSON
        if (
            request.layer is not Layer.RESTORE
            and not hand  # Met rust laten is for HouseMind; a person's own command goes
            and (
                entity.entity_id in self.state.excluded
                or entity.entity_id in held
                or any(e in held for e in members)
            )
        ):
            return deny("2_allowed", "excluded_by_user")
        if entity.entity_id in self.state.leave_alone and request.layer not in _A_PERSON:
            return deny("2_allowed", "device_setting")  # a setting or status (E3.17)
        tap = role == "water_tap" and request.layer is Layer.EMERGENCY  # a leak goes first (E9.7)
        by_hand = entity.entity_id in self.state.hand_switches and not tap
        if by_hand and request.layer not in _A_PERSON:
            return deny("2_allowed", "hand_switch")  # the residents' own switch (E4.20)
        kind = recognise(self.catalog, entity, role).kind
        rule = kind.allowed(request.action) if kind is not None else None
        if (
            request.layer is Layer.RESTORE
            and entity.entity_id in self.state.owned
            and (rule is None or rule.accepts(request.data) is not None)
        ):
            # What HouseMind set itself on a device it no longer steers – the home battery or
            # the charger (E8.4, B-248) – goes back to exactly what it was before HouseMind.
            # So does a value a person chose that HouseMind would never choose itself: a
            # boiler at 42 °C (E8.16, audit P2-10).
            # Only that: the action and value come from HouseMind's own register.
            if self.state.alarm:
                return deny("3_now", "alarm")
            for name, detail in (("2_allowed", "own_restore"), ("3_now", ""), ("4_step", "")):
                checks.append(Check(name, True, detail))
            checks.append(Check("5_sensible", True))
            return Decision(request, Outcome.EXECUTED, None, Step.AUTONOMOUS, tuple(checks), now)
        if hand and (kind is None or kind.allowed(request.action) is None):
            # A device HouseMind has no rules for, or an action it never does itself: what Home
            # Assistant can do with it, when a person asks (E10.44). The fixed limits held above.
            domain, _, service = request.action.partition(".")
            offered = self.state.ha_actions.get(domain) or _HA_BASIC.get(domain, set())
            if service not in offered:
                return deny("2_allowed", "action_not_allowed")
            if self.state.alarm:
                return deny("3_now", "alarm")
            if self.state.inactive:
                return deny("3_now", "inactive")
            for name, detail in (("2_allowed", "home_assistant"), ("3_now", ""), ("4_step", "")):
                checks.append(Check(name, True, detail))
            checks.append(Check("5_sensible", True))
            return Decision(request, Outcome.EXECUTED, None, Step.AUTONOMOUS, tuple(checks), now)
        if kind is None:
            return deny("2_allowed", "unknown_device_kind")
        if self.state.netcode and entity.domain in ("number", "select", "switch"):
            text = re.sub(r"[^a-z0-9]", "", f"{entity.entity_id}{entity.name}".lower())
            if any(word in text for word in self.state.netcode):
                return deny("2_allowed", "not_allowed")  # grid code settings: never (E-340)
        allowed = kind.allowed(request.action)
        if allowed is None:
            return deny("2_allowed", "action_not_allowed")
        if request.layer is Layer.TEST and kind.safety_class not in (
            SafetyClass.FREE,
            SafetyClass.CAREFUL,
        ):
            return deny("2_allowed", "test_not_allowed")  # only what may go back (E17.12)
        value_problem = allowed.accepts(request.data)
        if value_problem is not None:
            return deny("2_allowed", value_problem)
        checks.append(Check("2_allowed", True, kind.key))

        # 3. May it now
        if self.state.alarm and request.layer is not Layer.EMERGENCY:
            return deny("3_now", "alarm")
        if request.layer is not Layer.EMERGENCY:
            unmet = self.state.conditions(request, entity)
            if unmet is not None:
                return deny("3_now", unmet)
            if request.layer in _OWN_DOING and self._quiet_for_burglary(entity.entity_id, whole):
                return deny("3_now", "burglary")
        if (
            entity.entity_category in ("config", "diagnostic")
            and entity.entity_id not in self.state.roles
            and not hand  # a person may set a device's own stand by asking (E10.44)
        ):
            # A device's own setting or diagnostic is never touched (E3.11: an installation's
            # maximum current is no "charging current"), unless house knowledge gave it a
            # role – a home battery's work mode is often a setting.
            return deny("2_allowed", "not_allowed")
        exempt = request.layer in _PEOPLE_EXEMPT or self.brings_back(request)
        rolls_in = request.skill == "sunscreen" and request.facts.get("way") == "in"
        if hand and self.state.inactive:
            return deny("3_now", "inactive")
        if not exempt and not hand:  # a pause, a part off, people win, a house rule: HouseMind's
            if self.state.inactive:
                return deny("3_now", "inactive")
            asleep = self.state.part_off(request)
            if asleep is not None:
                return deny("3_now", f"part_off:{asleep}")
            if self.state.paused_until is not None and now < self.state.paused_until:
                return deny("3_now", "paused")
            if any(
                now < until
                for key in (entity.domain, *self.state.pause_keys(request))
                if (until := self.state.paused_domains.get(key)) is not None
            ):
                return deny("3_now", "paused")  # its kind or its part (E4.33)
            leaving = request.skill in ("light_off_leave", "media_off_empty")
            coming_in = request.skill in ("light_on_entry", "night_light")
            # Welterusten (E3.48): the house went to sleep, so the evening's choices outside the
            # bedrooms are over – a lamp put on by hand at nine goes off at bedtime too.
            goodnight = request.skill in GOODNIGHT
            for one in whole:
                win_until = self.state.people_win_until.get(one)
                # A lamp on the day's rhythm that nobody chose a colour for (E5.9): switched
                # on with a plain "on" it is someone's lamp, and still only gets the day's colour.
                # A lamp with standen on and minutes of its own (E5.4): its wait goes before the
                # hand – the rule counts those minutes from the hand too (16-12-2026).
                released = (
                    (leaving and (one in self.state.released or "own_wait" in request.facts))
                    or (coming_in and one in self.state.come_in)
                    or bool(request.facts.get("day_rhythm"))
                    or goodnight
                    or rolls_in  # wind and rain go before the hand; the rule counts it (E6.5)
                )
                if (
                    win_until is not None
                    and now < win_until
                    and request.layer not in _ASKED
                    and not released
                ):
                    return deny("3_now", "people_win")
            if request.layer != Layer.PERSON_ANSWER and any(
                self.state.signalling(one, now) for one in whole
            ):
                return deny("3_now", "signal")
            if request.layer in _OWN_DOING and any(self.state.setting(one, now) for one in whole):
                # The administrator is setting its standen (E5.17): HouseMind's own doing waits.
                return deny("3_now", "setting_stands")
            if request.layer in _OWN_DOING and request.action in _LAMP_ACTIONS:
                # Altijd aan or Altijd uit (E5.31): only putting a lamp on Altijd aan back on
                # is HouseMind's own; emergencies and a person's hand go as always.
                for one in whole:
                    keep = self.state.kept(one)
                    if keep == "off" and request.action in _LAMP_ON:
                        return deny("3_now", "always_off")
                    if keep == "on" and request.skill != _ALWAYS_ON:
                        return deny("3_now", "always_on")
            if request.layer in _EVERYDAY and any(self.state.testing(one, now) for one in whole):
                # Doe het echt runs on it (E17.5): the everyday rules wait for the minute.
                return deny("3_now", "in_test")
            if request.layer != Layer.PERSON_ANSWER:
                for one in whole:
                    asked = request if one == entity.entity_id else replace(request, entity_id=one)
                    veto = self.state.house_rule_veto(asked)
                    if veto is not None:
                        return deny("3_now", f"house_rule:{veto}")
        # Another system or an automation controls it: only watch (E3.50, E3.53). A group when it
        # steers the group itself or at least half of its lamps (E4.9).
        watch_only = (
            not exempt and not hand and watched(self.state.other_system, entity.entity_id, members)
        )
        # What it is, only AI said so far or HouseMind derived it from behaviour (E3.12, E3.13,
        # 50.8): watched and learned as that kind – so not denied, which would teach nothing –,
        # but never proposed or done until a Klopt. A person's own request, an emergency and
        # giving back go as for any device.
        own = not exempt and request.layer not in (Layer.PERSON_ANSWER, Layer.PERSON)
        from_ai = own and any(e in self.state.from_ai for e in whole)
        derived = own and any(e in self.state.derived for e in whole)
        unconfirmed = from_ai or derived
        why = "ai_unconfirmed" if from_ai else "behaviour_unconfirmed" if derived else ""
        why = "other_system" if watch_only else why
        checks.append(Check("3_now", True, why))

        # 4. Step
        step = self._effective_step(
            request, entity, kind, allowed.max_step, lifted, allowed.emergency
        )
        if watch_only or unconfirmed:
            step = Step.OBSERVE
        checks.append(Check("4_step", True, step.name.lower()))
        if step is Step.OBSERVE:
            return Decision(request, Outcome.OBSERVED, why or None, step, tuple(checks), now)
        if step is Step.PROPOSE and request.layer not in (Layer.PERSON_ANSWER, Layer.PERSON):
            return Decision(request, Outcome.PROPOSED, None, step, tuple(checks), now)

        # 5. Sensible
        if not (exempt or hand or rolls_in):  # a person may switch as often as a wall switch
            last = self._last_change.get(entity.entity_id)
            gap = kind.min_interval_s
            if entity.platform in self.state.flash:
                gap = max(gap, FLASH_GAP_S)
            # A person's explicit "do it" or "undo" is not flapping: no minimum interval.
            if (
                last is not None
                and request.layer not in _ASKED
                and (now - last).total_seconds() < gap
            ):
                return deny("5_sensible", "rate_limit")
            if (
                entity.platform in self.state.cloud
                and request.layer not in _ASKED
                and self._cloud_last is not None
                and now - self._cloud_last < CLOUD_GAP
            ):
                return deny("5_sensible", "rate_limit")
            # What a test did always goes back, also when the day is full (E17.12).
            back = request.layer is Layer.TEST and bool(request.facts.get("back"))
            if kind.max_changes_per_day is not None and not back:
                count = self._changes_today.get((entity.entity_id, now.date().isoformat()), 0)
                if count >= kind.max_changes_per_day:
                    return deny("5_sensible", "daily_limit")
            if (
                entity.entity_id in self.state.battery_powered
                and last is not None
                and (now - last) < timedelta(minutes=5)
            ):
                return deny("5_sensible", "battery_saving")
        checks.append(Check("5_sensible", True))
        return Decision(request, Outcome.EXECUTED, None, step, tuple(checks), now)

    # -- helpers ------------------------------------------------------------------------

    async def submit_tidy(
        self,
        entity_id: str,
        enable: bool,
        layer: Layer,
        created_at: datetime | None,
        user_id: str | None,
        reason: str,
    ) -> Decision:
        """Switch an entity off in Home Assistant's registry after an administrator's yes, or
        back on (Home Assistant netjes, B-243): the same six steps as every action. Never a
        safety sensor, an alarm, a lock, a siren, a valve or HouseMind's own; never what
        HouseMind steers now; not during a pause. Back on: only what HouseMind switched off,
        and always – also during a pause. Nothing is ever deleted."""
        now = self._clock.now()
        action = "registry.enable" if enable else "registry.disable"
        request = ActionRequest(
            layer, entity_id, action, reason=reason, created_at=created_at, user_id=user_id
        )
        checks: list[Check] = []

        def deny(name: str, why: str) -> Decision:
            checks.append(Check(name, False, why))
            return Decision(request, Outcome.DENIED, why, None, tuple(checks), now)

        # 1. Real and valid
        entity = self.model.entities.get(entity_id)
        if entity is None:
            return deny("1_valid", "unknown_entity")
        if created_at is not None and now - created_at > _STALE_AFTER:
            return deny("1_valid", "stale_context")
        if enable and entity_id not in self.state.tidy_off:
            return deny("1_valid", "restore_only_own")
        if not enable and entity.disabled:
            return deny("1_valid", "entity_disabled")
        checks.append(Check("1_valid", True))
        # 2. Allowed
        if not enable:
            if entity.domain in _TIDY_NEVER_DOMAINS or entity.platform == "housemind":
                return deny("2_allowed", "not_allowed")
            if entity.device_class in _TIDY_NEVER_CLASSES:
                return deny("2_allowed", "not_allowed")
            if entity_id in self.state.owned or entity_id in self.state.protected_entities:
                return deny("2_allowed", "in_use")
        checks.append(Check("2_allowed", True, "registry"))
        # 3. May it now: switching off waits for a pause to end; back on never waits.
        if not enable and (
            self.state.inactive
            or self.state.alarm
            or (self.state.paused_until is not None and now < self.state.paused_until)
        ):
            return deny("3_now", "paused")
        checks.append(Check("3_now", True))
        # 4. Step: only a person's yes switches off; back on is the give-back layer.
        if layer is not (Layer.RESTORE if enable else Layer.PERSON_ANSWER):
            return deny("4_step", "person_only")
        checks.append(Check("4_step", True, "person"))
        checks.append(Check("5_sensible", True))  # one entity per request
        # 6. Done: Home Assistant confirms.
        result = await self._ha.set_entity_enabled(entity_id, enable)
        checks.append(Check("6_done", result.ok, result.error or ""))
        if not result.ok:
            return Decision(
                request, Outcome.FAILED, "device_did_not_respond", None, tuple(checks), now
            )
        self._last_change[entity_id] = now
        return Decision(request, Outcome.EXECUTED, None, Step.AUTONOMOUS, tuple(checks), now)

    async def submit_naming(
        self,
        kind: str,
        target: str,
        changes: dict[str, Any],
        layer: Layer,
        created_at: datetime,
        user_id: str | None,
    ) -> Decision:
        """Another name, room, label or category in Home Assistant, after an administrator's
        'Doe maar', or as it was (E14.3): the same six steps as every action. Only what
        REGISTRY_FIELDS names, so never an id, and nothing is switched off, hidden or deleted.
        Not while an alarm goes or HouseMind is off; as it was: always."""
        now = self._clock.now()
        back = layer is Layer.RESTORE
        request = ActionRequest(
            layer,
            target,
            "registry.order",
            reason="undo" if back else "naming",
            created_at=created_at,
            user_id=user_id,
        )
        checks: list[Check] = []

        def deny(name: str, why: str) -> Decision:
            checks.append(Check(name, False, why))
            return Decision(request, Outcome.DENIED, why, None, tuple(checks), now)

        # 1. Real and valid
        held = self.model.devices if kind == "device" else self.model.entities
        if target not in held:
            return deny("1_valid", "unknown_entity")
        if now - created_at > _STALE_AFTER:
            return deny("1_valid", "stale_context")
        checks.append(Check("1_valid", True))
        # 2. Allowed: only these, and never HouseMind's own
        if not changes or not set(changes) <= REGISTRY_FIELDS.get(kind, frozenset()):
            return deny("2_allowed", "not_allowed")
        entity = self.model.entities.get(target)
        if entity is not None and entity.platform == "housemind":
            return deny("2_allowed", "not_allowed")
        checks.append(Check("2_allowed", True, "registry"))
        # 3. May it now
        if not back and (self.state.inactive or self.state.alarm):
            return deny("3_now", "paused")
        checks.append(Check("3_now", True))
        # 4. Step: only a person's yes
        if layer not in (Layer.PERSON_ANSWER, Layer.RESTORE) or (not back and user_id is None):
            return deny("4_step", "person_only")
        checks.append(Check("4_step", True, "person"))
        checks.append(Check("5_sensible", True))  # one device or entity per request
        # 6. Done: Home Assistant confirms.
        result = await self._ha.set_in_registry(kind, target, changes)
        checks.append(Check("6_done", result.ok, result.error or ""))
        outcome = Outcome.EXECUTED if result.ok else Outcome.FAILED
        why = None if result.ok else "device_did_not_respond"
        step = Step.AUTONOMOUS if result.ok else None
        return Decision(request, outcome, why, step, tuple(checks), now)

    def brings_back(self, request: ActionRequest) -> bool:
        """The sunscreen HouseMind let out itself goes in again (E6.5): like giving back, no
        pause, part that is off, house rule or lower step leaves it out in the wind."""
        return request.skill == "sunscreen" and self._own_end(request)

    def _own_end(self, request: ActionRequest) -> bool:
        return bool(request.facts.get("own_end")) and self.state.put_out(request.entity_id)

    def _quarter(self, request: ActionRequest, now: datetime) -> int | None:
        """The testkwartier this everyday request falls in, if any (E17.8)."""
        if not self.state.tests or request.area_id is None or request.layer not in _EVERYDAY:
            return None
        part = self.state.part_of(request)
        found = self.state.tests.get((part, request.area_id)) if part else None
        return found[1] if found is not None and now < found[0] else None

    def _effective_step(
        self,
        request: ActionRequest,
        entity: Entity,
        kind: DeviceKind,
        action_max: Step,
        lifted: bool = False,
        in_emergency: bool = False,
    ) -> Step:
        caps = [kind.max_step, action_max]
        area = self.model.area_of(entity.entity_id)
        lease = self.state.leases.get(request.skill or "")
        leased = request.layer is Layer.PLANNER and lease is not None and self._clock.now() < lease
        # The part's own limit (E4.3): whatever kind of device it is – a fan, a valve, a lamp on
        # a switch (audit P1-10). On Voorstellen a yes holds for its whole block (E8.8).
        part = f"part:{self.state.part_of(request)}"
        if leased and self.state.admin_max_step.get(part) is Step.PROPOSE:
            part = ""
        # An administrator limits everyday autonomy, never the emergency reactions, and never
        # giving back what HouseMind took over.
        for key in (entity.domain, part, f"area:{area.id}" if area else "", entity.entity_id):
            # A test lifts the administrator's own limit – that is what it is for (B-391).
            if (
                key in self.state.admin_max_step
                and request.layer not in _PEOPLE_EXEMPT
                and request.layer is not Layer.TEST
                and not lifted
            ):
                caps.append(self.state.admin_max_step[key])
        if request.action in AUTOMATION_SWITCH:
            caps.append(Step.PROPOSE)  # E3.50: an automation only goes off or on after a yes
        catalogue_max = min(caps)
        if request.layer is Layer.PERSON:
            return Step.AUTONOMOUS  # the hand (E10.44): the fixed limits held before
        if self._own_end(request):
            return Step.AUTONOMOUS  # the yes was for this end too (E6.5, E6.6)
        if request.layer in (Layer.PERSON_ANSWER, Layer.RESTORE, Layer.TEST):
            # A person's "Do it" may execute what HouseMind may at least propose; so may an
            # administrator's test (B-390).
            return Step.AUTONOMOUS if catalogue_max >= Step.PROPOSE else Step.OBSERVE
        if request.layer is Layer.EMERGENCY:
            # A fixed rule: the device's own limit and E3.50 hold, not the cap one action has for
            # everyday autonomy (frost switches a thermostat that is off to heating, QA 2 L4).
            # The hard limits were checked before (step 2). An action the catalogue marks for
            # emergencies goes, whatever the kind's own step (E9.16: music quiet).
            base = Step.AUTONOMOUS if in_emergency else kind.max_step
            return min([base, *caps[2:]])  # caps[1] is that one action's cap
        step = catalogue_max
        if request.layer is Layer.AI:
            step = min(step, Step.PROPOSE)  # B-17: AI never acts directly
        if self.state.untested_ha and kind.safety_class is not SafetyClass.FREE:
            step = min(step, Step.PROPOSE)  # E13.16
        if request.action in self.state.broken_actions:
            step = Step.OBSERVE  # E13.15: what no longer works is only watched
        if request.skill is not None and request.layer in (
            Layer.REFLEX,
            Layer.LEARNING,
            Layer.PLANNER,
            Layer.TRIAL,
        ):
            found = (
                self.state.device_step(request.skill, request.area_id, request.entity_id)
                if self.state.device_step is not None
                else self.state.skill_step(request.skill, request.area_id)
            )
            if leased and found is Step.PROPOSE:
                found = Step.AUTONOMOUS  # the yes holds for this block; other caps still do
            if lifted:
                found = Step.AUTONOMOUS  # a test: as on Autonomous (design 70.2, 70.4)
            step = min(step, found)
        careful_now = (
            self.state.untested_ha and kind.safety_class is not SafetyClass.FREE
        ) or request.action in self.state.broken_actions
        if (
            request.layer is Layer.TRIAL
            and step is Step.PROPOSE
            and kind.safety_class in (SafetyClass.FREE, SafetyClass.CAREFUL)
            and catalogue_max is Step.AUTONOMOUS
            and not careful_now  # a trial never goes around the untested version
        ):
            # Only reversible, low-risk actions are tried; everything else stays a proposal.
            step = Step.AUTONOMOUS
        return step
