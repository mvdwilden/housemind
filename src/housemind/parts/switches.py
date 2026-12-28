"""The residents' own switches (E5.34, design 158). A wall switch that works a lamp says how in
its own automation: on is on and off is off, or every press switches the lamp over. Once
HouseMind works the lamps itself, the switch stands where it was left while the lamp went on or
off without it. Then a press that asks for what already is – "on" while the lamp is on – would do
nothing: it means the other way, and HouseMind does that as the hand of whoever pressed."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING

from housemind.brain.automations import SwitchWay
from housemind.core.model import Source, StateChange
from housemind.parts import Part
from housemind.safety.gate import ActionRequest, Layer

if TYPE_CHECKING:
    from datetime import datetime

    from housemind.brain.automations import Automations
    from housemind.brain.skills import SkillEngine
    from housemind.core.clock import Clock
    from housemind.core.model import HouseModel
    from housemind.ha.adapter import HomeAssistant
    from housemind.i18n.catalog import Languages
    from housemind.safety.gate import SafetyGate
    from housemind.world.world import World, WorldState

# A lamp that came on this shortly ago is why someone reaches for the switch: coming in, the
# light and the press at the same moment. Then the press is left as it is.
JUST_ON = timedelta(seconds=10)
# The switch's own automation runs on the same press: when its word comes in after HouseMind's,
# within this time, HouseMind says it once more.
AFTER_US = timedelta(seconds=3)
_RULES = ("light_on_entry", "light_off_leave")


class SwitchesPart(Part):
    """What the switches of the residents do, and that every press does something."""

    if TYPE_CHECKING:  # what this part uses of HouseMind (it is mixed into HouseMind)
        automations: Automations
        clock: Clock
        gate: SafetyGate | None
        ha: HomeAssistant
        lamp_switches: set[str]
        languages: Languages
        model: HouseModel
        skills: SkillEngine | None
        switch_ways: dict[str, tuple[SwitchWay, tuple[str, ...]]]
        _switched_over: dict[str, tuple[ActionRequest, datetime]]
        world: World | None

        @property
        def activated(self) -> bool: ...
        def autonomous_here(self, skill: str, area_id: str) -> bool: ...
        def paused_until(self) -> datetime | None: ...
        def paused_domains(self) -> dict[str, datetime]: ...

    def _sort_switches(self) -> None:
        """How each own switch works its lamps, after the automations were read (E5.34)."""
        ways = self.automations.ways(self.model)
        self.switch_ways = {e: way for e, way in ways.items() if e in self.lamp_switches}
        if self.world is not None:
            self.world.occupancy.over = {e for e, (way, _) in ways.items() if way is SwitchWay.OVER}
            self.world.occupancy.burn_limits = self.automations.burn_limits(self.model)
            comes, goes = self.automations.by_door(self.model)
            self.world.occupancy.door_in, self.world.occupancy.door_out = comes, goes

    def _ours(self, entity_id: str) -> str | None:
        """The room of a lamp HouseMind works itself (on Autonomous), or None."""
        area = self.model.area_of(entity_id)
        if area is None or self.skills is None:
            return None
        for skill in _RULES:
            if self.autonomous_here(skill, area.id) and any(
                e.entity_id == entity_id for e in self.skills.units_of(skill, area.id)
            ):
                return area.id
        return None

    async def _pressed(self, change: StateChange, snapshot: WorldState) -> None:
        """A press on a switch whose automation finds the lamp as it asks for already (E5.34):
        switch the lamp over. Not where HouseMind leaves the lamps to the automations, and not
        a switch flipped by an automation, from the app or by coming back on the network."""
        way, named = self.switch_ways.get(change.entity_id, (None, ()))
        old, new = change.old, change.new
        if way is not SwitchWay.FOLLOWS or change.source is not Source.PHYSICAL:
            return
        if old is None or new is None or {old.state, new.state} != {"on", "off"}:
            return
        if self.gate is None or self.world is None or self.skills is None or not self.activated:
            return
        if self.paused_until() is not None or "light" in self.paused_domains():
            return
        lamps = self.model.units(named)
        states = [self.world.states.get(e) for e in lamps]
        if not lamps or any(s is None or s.state != new.state for s in states):
            return  # the press does what it says
        now = snapshot.now
        if new.state == "on" and any(s and now - s.last_changed < JUST_ON for s in states):
            return
        rooms = {e: room for e in lamps if (room := self._ours(e)) is not None}
        if len(rooms) != len(lamps):
            return  # not (all) HouseMind's: the switch says how it is
        for entity_id, room in rooms.items():
            entity = self.model.entities[entity_id]
            on = new.state == "off"
            request = ActionRequest(
                Layer.PERSON,
                entity_id,
                f"{entity.domain}.turn_{'on' if on else 'off'}",
                self.skills.light_data(snapshot, room, entity) if on else {},
                reason="person:switch",
                area_id=room,
                created_at=now,
                facts={"press": change.entity_id},
            )
            before = self.world.states.get(entity_id)
            self._as_the_hand(entity_id)
            decision = await self.gate.submit(request)
            if decision.executed:
                self._switched_over[entity_id] = (request, now + AFTER_US)
            await self._hm.sending.record(decision, before)

    def _as_the_hand(self, entity_id: str) -> None:
        """What follows is the hand of whoever pressed (E4.20)."""
        tracker = getattr(self.ha, "tracker", None)
        if tracker is not None:
            tracker.on_behalf([entity_id, *self.model.groups.get(entity_id, ())])

    async def _press_again(self, change: StateChange) -> None:
        """The switch's own automation came in after HouseMind and put the lamp back: once more
        as the press meant it."""
        request, until = self._switched_over[change.entity_id]
        now = self.clock.now()
        wants = request.action.rpartition("_")[2]  # on, off
        if now > until:
            del self._switched_over[change.entity_id]
        elif change.new is not None and change.new.state not in (wants, "unavailable", "unknown"):
            del self._switched_over[change.entity_id]
            assert self.gate is not None
            self._as_the_hand(change.entity_id)
            await self.gate.submit(replace(request, created_at=now))

    def switch_line(self, entity_id: str, lang: str) -> str | None:
        """What a press on this switch does, in a line (Brein › Apparaten, a room's window)."""
        way, named = self.switch_ways.get(entity_id, (None, ()))
        if way is None:
            return None
        lamps = self.model.units(named) or list(named)
        names = [e.name for i in lamps if (e := self.model.entities.get(i)) is not None]
        if not names:
            return None
        *first, last = names
        what = f"{', '.join(first)} {self.languages.text(lang, 'ui.and')} {last}" if first else last
        key = way.value
        if way is SwitchWay.FOLLOWS and all(self._ours(e) for e in lamps):
            key = "follows_ours"
        return self.languages.text(lang, f"ui.devices.switch.{key}", what=what)
