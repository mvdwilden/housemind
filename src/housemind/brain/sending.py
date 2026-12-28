"""From a wish to a device, and back (H2): a request passes the safety gate, becomes an action, a
question or only a thought, is written down – and is looked at again, for asked is not yet done
(E1.8, E9.8; ``carried_out``)."""

from __future__ import annotations

import json
import logging
import time as timer
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from housemind.brain.carried_out import STILL_MOVING, carried_out, on_its_way, patience
from housemind.brain.notify import (
    SAFETY_SKILLS,
)
from housemind.brain.undo import kept_before
from housemind.core.model import State, StateChange
from housemind.ha.adapter import ActionResult
from housemind.safety.gate import (
    KEPT_AS_SET,
    ActionRequest,
    Check,
    Decision,
    Layer,
    Outcome,
    not_done,
)
from housemind.world.house_mode import HouseMode

if TYPE_CHECKING:
    from housemind.runtime import HouseMind

_LOGGER = logging.getLogger(__name__)


WATCH_AGAIN = timedelta(minutes=15)  # the same thing only watched: one thought this often
# The change being handled now (L8): when HA saw it and when HouseMind started on it, so an
# action it causes is timed from trigger to done. Per task, so a tick never borrows it.
TRIGGER: ContextVar[tuple[float, float] | None] = ContextVar("trigger", default=None)


@dataclass(slots=True)
class Recent:
    """A recorded decision, with what the device looked like before (for undo, E4.22)."""

    id: int
    decision: Decision
    previous: State | None
    undone: bool = False
    ms: float | None = None  # from what HouseMind saw to the request (E17.9)


@dataclass(slots=True)
class Asked:
    """Something asked of a device that did not show yet that it is done (E1.8)."""

    decision: Decision
    until: datetime  # not so by then: it did not happen
    decision_id: int | None = None


class Sending:
    def __init__(self, hm: HouseMind) -> None:
        self.hm = hm
        self.last_not_done: dict[str, Decision] = {}
        self.waiting_for: dict[str, Asked] = {}  # asked, and not seen to be so yet (E1.8)
        # Said no to while it was still being written down: by the decision's own identity.
        self.refused: dict[int, tuple[Decision, ActionResult]] = {}
        self._watched: dict[tuple[str, str, str], datetime] = {}  # only watched, when (B-181)

    async def consider(self, request: ActionRequest) -> Decision | None:
        """Pass one skill request through the gate, learning and proposals."""
        hm = self.hm
        assert hm.gate is not None and hm.learning is not None
        now = hm.clock.now()
        if hm.part_off(request) is not None and not hm.gate.brings_back(request):
            return None  # its part is off: asleep, no thought, nothing learned (E4.3)
        if hm._skips(request):
            return None  # lived-in owns this lamp tonight (E9.13), or asked a moment ago
        key = (request.action, json.dumps(request.data, sort_keys=True), now, request.skill)
        hm._last_request[request.entity_id] = key
        previous = hm.world.states.get(request.entity_id) if hm.world else None
        decision = await hm.gate.submit(request)
        if decision.outcome is Outcome.DENIED and decision.reason in KEPT_AS_SET:
            return decision  # Altijd aan or Altijd uit (E5.31): as it is set, so no news
        if decision.outcome is Outcome.DENIED and decision.reason == "burglary":
            # The Logboek says that the alarm went off, not what every lamp did not do meanwhile
            # (E9.12); "Waarom niet?" knows it.
            self.last_not_done[request.entity_id] = decision
            return decision
        trial = False
        planned = bool(request.facts.get("planned"))
        # "Dim first, as a warning" (E5.3) is only a courtesy before HouseMind itself turns a
        # light off. It is never a question of its own, and not what people would do.
        # Putting the light back after that warning is the same courtesy: no question, and
        # nothing to learn from – it is no "not like that".
        warning = bool(request.facts.get("warning") or request.facts.get("restored"))
        if (
            decision.outcome is Outcome.PROPOSED
            and hm._asks_nobody(request, planned)
            and (not planned or request.facts.get("source") == "alarm")
            and hm._may_try(request, now)
        ):
            # Only Carefree concerned, or nobody who could see a question now: a careful,
            # reversible try instead (E2.6, E4.12). Waking someone up only happens as a try
            # when their phone's alarm is set.
            trial_decision = await hm.gate.submit(replace(request, layer=Layer.TRIAL))
            if trial_decision.outcome is Outcome.EXECUTED:
                decision, trial = trial_decision, True
        # Only watching: no dim warning (it only exists before HouseMind's own "off"), and the
        # same thought not every minute again (QA 2, B-181).
        if not (warning and decision.outcome is Outcome.OBSERVED) and not self._watched_lately(
            decision, now
        ):
            hm.status.thoughts.append(decision)
            del hm.status.thoughts[:-100]
        first_of_block = hm._first_of_block(request)
        # A testkwartier counts for nothing (E17.10): no prediction to be right or corrected.
        tested = bool(decision.request.facts.get("test"))
        if hm._learns_now() and not warning and first_of_block and not tested:
            hm.learning.predicted(request, decision, now, trial=trial)
        if decision.outcome is not Outcome.EXECUTED:
            self.last_not_done[request.entity_id] = decision
        else:
            self.last_not_done.pop(request.entity_id, None)
            hm._daylight_lit(request, now)  # on the day's rhythm from here (E5.21)
        if decision.outcome is Outcome.PROPOSED and warning:
            return decision  # the question comes with the light off itself, a minute later
        asked = False
        sleeping = hm.world is not None and hm.world.modes.mode is HouseMode.SLEEP
        if request.skill in SAFETY_SKILLS:
            sleeping = False  # a question about safety also comes at night (E10.37)
        if decision.outcome is Outcome.PROPOSED and not hm._ask_in_block(request):
            return decision  # E8.8: one question per charge or step of the energy plan
        if decision.outcome is Outcome.PROPOSED and not planned:
            # A planned action (waking up) is asked the evening before, never at the moment.
            # A question that comes back never comes back while the house sleeps (E10.31);
            # a new one waits for the end of the quiet hours (the router, E10.39).
            proposal_id = await hm.proposals.add(decision, sleeping=sleeping)
            proposal = await hm.proposals.get(proposal_id) if proposal_id else None
            asked = proposal is not None
            # One question per skill and room: the other lamps join the open question.
            if proposal is not None and not await hm.proposals.same_question(proposal):
                await hm._ask(proposal.id, decision)
        if decision.outcome is Outcome.PROPOSED and not asked and not planned:
            # Only a real new question goes in the log, not one that is already open.
            return decision
        if decision.outcome is not Outcome.OBSERVED:
            await self.record(decision, previous)
        return decision

    async def record(self, decision: Decision, previous: State | None = None) -> int:
        hm = self.hm
        if (
            decision.executed
            and hm.energy is not None
            and (decision.request.skill or "").startswith("energy_")
        ):
            # Whatever way an energy step was carried out – by itself, after a "Do it" on a
            # proposal or as a try – it goes into the register of what HouseMind set (B-203).
            hm.energy.done(decision.request, previous, decision.at)
        elif (
            decision.executed
            and hm.energy is not None
            and hm.energy.own is not None
            and decision.request.layer is not Layer.PERSON
        ):
            hm.energy.own.let_go(decision.request.entity_id)
        if (
            decision.executed
            and hm.skills is not None
            and decision.request.action == "climate.set_temperature"
        ):
            wanted = decision.request.data.get("temperature")
            if isinstance(wanted, int | float):
                hm.skills.temperature_set(decision.request.entity_id, float(wanted))
        if (
            decision.executed
            and hm.energy is not None
            and (decision.request.skill or "").startswith("energy_")
        ):
            skill = str(decision.request.skill)
            if decision.request.layer in (Layer.PERSON_ANSWER, Layer.TRIAL) and hm.gate:
                # E8.8: the yes holds for this step – no question per adjustment.
                until = hm.energy.block_end(skill, decision.at)
                if until is not None:
                    hm.gate.state.leases[skill] = until
        trigger = TRIGGER.get()
        ms = None
        if trigger is not None:
            started, lag = trigger
            ms = round(lag + (timer.perf_counter() - started) * 1000, 1)
        if decision.executed and ms is not None:
            hm.status.reactions.append(ms)
            del hm.status.reactions[:-50]
            hm._reactions_unsaved = True  # kept at the next round, not in the hot path
        entity_id = decision.request.entity_id
        if decision.executed:
            self.expect_followups(entity_id)
            if (
                decision.request.action == "light.turn_on"
                and decision.request.layer is not Layer.PERSON  # asked of Vesta: their own hand
            ):
                hm._daylight_left(entity_id, decision.request.data)  # nobody's choice (E5.36)
        hm.status.decisions.append(decision)
        del hm.status.decisions[:-100]
        asked = self._asked_of(decision)
        hm.knows += 1  # a decision counts in "Klaar voor autonomie?"
        decision_id = await hm.db.execute_insert(
            "INSERT INTO decisions(at, source_layer, entity_id, action, data, outcome, reason,"
            " trace) VALUES(?,?,?,?,?,?,?,?)",
            (
                decision.at.isoformat(),
                decision.request.layer.value,
                decision.request.entity_id,
                decision.request.action,
                json.dumps(decision.request.data),
                decision.outcome.value,
                decision.reason,
                json.dumps(
                    {
                        "checks": [[c.name, c.ok, c.detail] for c in decision.checks],
                        "skill": decision.request.skill,
                        "area": decision.request.area_id,
                        # Why it was asked – an emergency, the alarm (E9.12): kept, so the
                        # Logboek says it after a restart too.
                        "why": decision.request.reason,
                        "facts": decision.request.facts,
                        "step": decision.step.name.lower() if decision.step is not None else None,
                        # How the device was, to put it back also after a restart (E4.22).
                        **({"was": kept_before(previous)} if decision.executed else {}),
                    }
                ),
            ),
        )
        hm.recent[decision_id] = Recent(decision_id, decision, previous, ms=ms)
        if asked is not None:
            asked.decision_id = decision_id
        self._stayed_dark(decision)
        if (late := self.refused.pop(id(decision), None)) is not None:
            self.waiting_for.pop(entity_id, None)
            await self._did_not_happen(decision, decision_id, late[1].error or "")
        if decision.executed and decision.request.facts.get("test"):
            await hm._test_recorded(decision, previous)  # what a testkwartier puts back
        for old in list(hm.recent)[:-50]:
            del hm.recent[old]
        if decision.executed and entity_id.startswith("climate."):
            await hm._heat_cool_done(decision, previous)
        if decision.executed and hm.skills is not None and entity_id.startswith("cover."):
            hm.skills._shade.done(decision.request, previous, decision.at)
        if (
            decision.executed
            and hm.skills is not None
            and decision.request.skill == "light_off_leave"
            and decision.request.action.endswith(".turn_off")
        ):
            # Coming back right after this is coming into the dark (QA 2, H-10).
            for lamp in [entity_id, *hm.model.groups.get(entity_id, ())]:
                hm.skills.turned_off(lamp, decision.at)
        if (
            decision.executed
            and hm.skills is not None
            and decision.request.skill == "light_outside_arrival"
            and decision.request.action.endswith(".turn_on")
            and decision.request.area_id is not None
        ):
            # Lit for someone coming home: HouseMind's to put out again (E5.7).
            hm.skills.lit_for_arrival(entity_id, decision.request.area_id, decision.at)
            hm._plan_recheck(decision.at)
            if decision.request.layer is Layer.PERSON_ANSWER and hm.gate is not None:
                # The yes was for the light of this coming home: putting it out again a few
                # minutes later asks nothing more.
                skill = decision.request.skill
                most = float(hm.skills.params.get(skill, {}).get("max_minutes", 30))
                hm.gate.state.leases[skill] = decision.at + timedelta(minutes=most)
        if decision.executed and decision.request.layer not in (
            Layer.EMERGENCY,
            Layer.PERSON_ANSWER,
        ):
            hm._show_thinking()
            for listener in list(hm._action_listeners):
                try:
                    await listener(decision_id, decision)
                except Exception:
                    _LOGGER.exception("Action listener failed")
        return decision_id

    def _asked_of(self, decision: Decision) -> Asked | None:
        """Something was asked of a device: unless it shows at once that it was done, look back
        a little later. What was asked last counts."""
        hm = self.hm
        request = decision.request
        self.waiting_for.pop(request.entity_id, None)
        if not decision.executed or hm.world is None or hm.gate is None:
            return None
        if carried_out(request, hm.world.states.get(request.entity_id)) is not False:
            return None
        entity = hm.model.entities.get(request.entity_id)
        cloud = entity is not None and entity.platform in hm.gate.state.cloud
        asked = Asked(decision, decision.at + patience(request, cloud))
        self.waiting_for[request.entity_id] = asked
        return asked

    def answered(self, change: StateChange) -> None:
        """It did what was asked – and what someone does with it afterwards is their own."""
        asked = self.waiting_for.get(change.entity_id)
        if asked is not None and carried_out(asked.decision.request, change.new) is True:
            del self.waiting_for[change.entity_id]

    async def look_back(self, now: datetime) -> None:
        """What was asked a while ago and still is not so did not happen: Logboek, "Waarom
        niet?" and an emergency's message say so. Not tried again by itself (design 4.1)."""
        hm = self.hm
        assert hm.world is not None
        for entity_id, asked in list(self.waiting_for.items()):
            if now < asked.until:
                continue
            old, state = asked.decision, hm.world.states.get(entity_id)
            if on_its_way(state) and now < old.at + STILL_MOVING:
                continue
            del self.waiting_for[entity_id]
            if carried_out(old.request, state) is not False:
                continue
            await self._did_not_happen(old, asked.decision_id, "no_change")

    async def refused_late(self, decision: Decision, result: ActionResult) -> None:
        """The answer came after the house had gone on, and it is a no – or it never came. Unless
        the device shows that it did it all the same."""
        hm = self.hm
        assert hm.world is not None
        entity_id = decision.request.entity_id
        state = hm.world.states.get(entity_id)
        changed = state is not None and state.last_changed >= decision.at
        if changed and carried_out(decision.request, state) is True:
            return
        asked = self.waiting_for.get(entity_id)
        if asked is not None and asked.decision is decision:
            del self.waiting_for[entity_id]
        known = [r.id for r in hm.recent.values() if r.decision is decision]
        if known:
            await self._did_not_happen(decision, known[0], result.error or "")
        else:  # being written down at this moment: ``_record`` finds it here
            self.refused[id(decision)] = (decision, result)
            for old in list(self.refused)[:-20]:
                del self.refused[old]

    async def _did_not_happen(self, old: Decision, decision_id: int | None, error: str) -> None:
        """What was asked did not happen, it turns out: Logboek and "Waarom niet?" say so."""
        hm = self.hm
        checks = (
            *(c for c in old.checks if c.name != "6_done"),
            Check("6_done", False, error),
        )
        outcome, reason = not_done(error)
        failed = replace(old, outcome=outcome, reason=reason, checks=checks)
        for kept in (hm.status.decisions, hm.status.thoughts):
            kept[:] = [failed if d is old else d for d in kept]
        entity_id = old.request.entity_id
        newer = any(
            r.decision.request.entity_id == entity_id and r.id > (decision_id or 0)
            for r in hm.recent.values()
        )
        if not newer:
            self.last_not_done[entity_id] = failed
        if hm.learning is not None:
            hm.learning.not_done(old.request, old.at)  # nobody could put it back or keep it
        if hm.energy is not None:
            hm.energy.not_done(entity_id, old.at)
        self._stayed_dark(failed)
        if decision_id is not None:
            if decision_id in hm.recent:
                hm.recent[decision_id] = replace(hm.recent[decision_id], decision=failed)
            await hm.db.execute(
                "UPDATE decisions SET outcome = ?, reason = ?,"
                " trace = json_set(trace, '$.checks', json(?)) WHERE id = ?",
                (
                    failed.outcome.value,
                    failed.reason,
                    json.dumps([[c.name, c.ok, c.detail] for c in checks]),
                    decision_id,
                ),
            )
        if old.request.layer is Layer.EMERGENCY:
            await hm._not_done_in_emergency(old, failed)
        await hm._notify()

    def _stayed_dark(self, decision: Decision) -> None:
        """Nobody in the dark at night because the lamp that dims says nothing: another lamp of the
        room goes on instead (E5.12)."""
        hm = self.hm
        request = decision.request
        if request.skill != "night_light" or decision.outcome is not Outcome.FAILED:
            return
        if hm.skills is not None:
            now = hm.clock.now()
            hm.skills.did_not_light(request.entity_id, request.area_id, now)
            hm._plan_recheck(now)

    def _watched_lately(self, decision: Decision, now: datetime) -> bool:
        """The same thing only watched, again within WATCH_AGAIN (B-181)."""
        if decision.outcome is not Outcome.OBSERVED:
            return False
        r = decision.request
        key = (r.entity_id, r.skill or "", r.action)
        last = self._watched.get(key)
        if last is not None and now - last < WATCH_AGAIN:
            return True
        self._watched[key] = now
        return False

    def expect_followups(self, entity_id: str) -> None:
        """What HouseMind just asked of it reports back a little later: still HouseMind's."""
        hm = self.hm
        tracker = getattr(hm.ha, "tracker", None)
        if tracker is None:
            return
        if entity_id in hm.model.groups:
            tracker.expect_followups(list(hm.model.groups[entity_id]), 30)
        elif entity_id.startswith("cover."):
            tracker.expect_followups([entity_id], 120)  # the motor arrives later
