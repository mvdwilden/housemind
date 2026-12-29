"""Emergencies (E9.7, E9.8): smoke, CO, gas, water and frost, and the alarm.

They have a way of their own. Home Assistant's connection tells an emergency sensor's change the
moment it comes in (``_first``), before the queue in which every other change waits its turn: a
lamp that does not answer, a full disk or an error in learning never holds up a fire. In that way
everything goes side by side: the devices all at once (safety/reaction.py), the message within a
second whatever they do, the voice, the wall tablet. When the devices have answered, the message
quietly gets what was really done.

Also here: which emergency is the worst now, what HouseMind did in words, a sensor already on at
the start or after a lost connection – and one that went off meanwhile –, a sensor lost during its
alarm, and a socket or dimmer that gets too hot (E9.26)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine, Iterable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from housemind.ai.voice import GeminiVoice
from housemind.brain import alarm_reaction, security
from housemind.brain.notify import Kind, NotificationRouter, Person
from housemind.brain.speech import Speech
from housemind.core.clock import Clock
from housemind.core.model import HouseModel, Source, State, StateChange
from housemind.core.waiting import together, within
from housemind.i18n.catalog import Languages
from housemind.parts import Part
from housemind.safety.emergency import (
    ALARMS,
    EMERGENCY_LOST_AFTER,
    FROST_MIN_C,
    SEVERITY,
    Emergency,
    EmergencyEvent,
    EmergencyReactions,
)
from housemind.safety.gate import ActionRequest, Decision, Outcome, SafetyGate
from housemind.safety.reaction import EVERYTHING_WAIT_S, FIRST_WORD_S, Reaction
from housemind.world.world import World, WorldState

if TYPE_CHECKING:
    from housemind.brain.sending import Sending
    from housemind.runtime import Status

_LOGGER = logging.getLogger(__name__)

# A socket, relay or dimmer that gets this hot can be a fire risk (E9.26): a message, and
# above the second one also at night. Below COOL it is over.
DEVICE_COOL_C = 60.0
DEVICE_HOT_C = 70.0
DEVICE_VERY_HOT_C = 85.0
WORDS_WAIT_S = 1.0  # Vesta's own words around the warning: not there yet, then the fixed ones


class EmergenciesPart(Part):
    """Emergencies (E9.7, E9.8): which one is the worst now, what HouseMind really did in words,"""

    if TYPE_CHECKING:  # what this part uses of HouseMind (it is mixed into HouseMind)
        _active: dict[str, Emergency]
        _lost_since: dict[str, datetime]
        _urgent: dict[str, asyncio.Task[Any]]
        _urgent_seen: dict[str, State]
        _told_done: dict[str, tuple[Emergency, dict[str, Any], list[Decision]]]
        _people: list[Person]
        gemini: GeminiVoice
        languages: Languages
        router: NotificationRouter | None
        security: security.Watch
        speech: Speech

        def _beside(self, work: Coroutine[Any, Any, Any], name: str) -> asyncio.Task[Any]: ...
        def _language(self) -> str: ...
        def _refresh_orb(self) -> None: ...
        async def _on_change(self, change: StateChange) -> None: ...

        sending: Sending

        async def _notify(self, knows: bool = True) -> None: ...
        async def say(self, snapshot: WorldState, area_id: str, text: str, kind: str) -> bool: ...
        async def _vesta_room(
            self, snapshot: WorldState, topic: str, facts: dict[str, str], key: str, weight: int
        ) -> str: ...
        async def _vesta_phones(
            self, topic: str, facts: dict[str, str], key: str, weight: int, heard: set[str]
        ) -> None: ...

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

        async def _resolve(self, topic: str, sure: bool = False) -> None: ...
        def _test_halt(self) -> None: ...

        clock: Clock
        emergencies: EmergencyReactions | None
        gate: SafetyGate | None
        model: HouseModel
        status: Status
        world: World | None

    # -- the way of their own --------------------------------------------------------------

    def _first(self, change: StateChange) -> None:
        """An emergency sensor or the alarm changed: told by the connection at once, and once
        more when the change has its turn (or only then, at a start or after a lost connection).
        What it means for the house – the gate stops everything else – holds from here on; the
        rest goes beside the queue, one after the other for the same sensor."""
        if self.emergencies is None or self.world is None or self.gate is None:
            return
        new = change.new
        seen = self._urgent_seen.get(change.entity_id)
        if (
            seen is not None
            and new is not None
            and (
                new.last_changed < seen.last_changed
                or (new.last_changed == seen.last_changed and new.state == seen.state)
            )
        ):
            return  # its turn in the queue, after it was told already – or something newer was
        if new is not None:
            self._urgent_seen[change.entity_id] = new
        if change.entity_id.startswith("alarm_control_panel."):
            work = security.goes_off(self._hm, change)
        else:
            work = self._emergency_change(change)
        if work is not None:
            self._urgently(change.entity_id, work)

    def _urgently(self, entity_id: str, work: Coroutine[Any, Any, None]) -> None:
        before = self._urgent.get(entity_id)

        async def after() -> None:
            if before is not None and not before.done():
                await asyncio.wait({before})
            await work

        self._urgent[entity_id] = self._beside(after(), "emergency")

    async def _first_word(self, entity_id: str) -> None:
        """The queue goes on when the emergency has had its first second: long enough to be done
        when everything answers, never held up by what does not."""
        task = self._urgent.get(entity_id)
        if task is not None and not task.done():
            await asyncio.wait({task}, timeout=FIRST_WORD_S)

    def _emergency_change(self, change: StateChange) -> Coroutine[Any, Any, None] | None:
        assert self.emergencies is not None and self.world is not None
        sensor, new = change.entity_id, change.new
        event = self.emergencies.react(change, self.world.states)
        if event is not None and event.outside:
            self.status.outside_alarms.add(sensor)
            return self._outside_alarm(event)
        if event is not None and event.emergency is Emergency.FROST:
            return self._frost(event)
        if event is not None:
            self._active[sensor] = event.emergency
            self._lost_since.pop(sensor, None)
            self._set_emergency()
            return self._emergency(event)
        if sensor in self._active:
            if new is not None and new.state == "off":
                self._active.pop(sensor, None)
                self._lost_since.pop(sensor, None)
                self._set_emergency()
                return self._emergency_over(sensor, sure=True)
            if new is None or not new.available:
                self._lost_since.setdefault(sensor, self.clock.now())
            return None
        if new is not None and new.state == "off" and f"emergency:{sensor}" in self._raised:
            self.status.outside_alarms.discard(sensor)  # the alarm outside stopped
            return self._emergency_over(sensor, sure=True)
        return None

    async def _emergency_over(self, sensor: str, sure: bool = False) -> None:
        """``sure``: the detector itself says so. One that fell silent, left the house or was
        only heard by a camera, says nothing about the danger."""
        topic = f"emergency:{sensor}"
        await alarm_reaction.over(self._hm, topic)
        self._refresh_orb()
        await self._notify()
        await self._resolve(topic, sure=sure)

    async def _outside_alarm(self, event: EmergencyEvent) -> None:
        """Only a message – but one that also reaches people at night – and "Let op" on the Orb
        while it lasts, so the message is not next to a calm Orb."""
        assert self.world is not None
        await self._raise(
            Kind.EMERGENCY,
            f"emergency:{event.sensor_entity_id}",
            f"notify.outside_{event.emergency.value}",
            {"area": self._place_name(event)},
            self.world.snapshot(self.clock.now()),
        )

    async def _frost(self, event: EmergencyEvent) -> None:
        """Frost is no alarm, which would freeze every skill, the heating too: a message, and
        the heating in that room to at least 8 °C."""
        assert self.world is not None
        reaction = self.react_now(event.requests)
        await reaction.within(None)
        await self._raise(
            Kind.IMPORTANT,
            f"emergency:{event.sensor_entity_id}",
            "notify.emergency_frost",
            {
                "area": self._place_name(event),
                "done": self._done_text(event.emergency, reaction.decisions),
            },
            self.world.snapshot(self.clock.now()),
        )

    async def heard_emergency(self, emergency: Emergency, sensor: str, area_id: str | None) -> None:
        """A camera heard a smoke or CO alarm inside (E9.22): an emergency like any other. It
        has no "off": it lasts until the camera heard nothing any more for a while."""
        assert self.emergencies is not None and self.world is not None
        self._active[sensor] = emergency
        self._set_emergency()
        requests = self.emergencies.requests_for(emergency, sensor, area_id, self.world.states)
        event = EmergencyEvent(emergency, sensor, area_id, tuple(requests))
        self._urgently(sensor, self._emergency(event, "heard"))
        await self._first_word(sensor)

    async def heard_over(self, sensor: str) -> None:
        self._active.pop(sensor, None)
        self._set_emergency()
        await self._emergency_over(sensor)

    def _place_name(self, event: EmergencyEvent) -> str | dict[str, Any]:
        """The room – or the house with the sensor's own name, when Home Assistant has it in no
        room: "Rook gemeten in de ." helps nobody. In the reader's language."""
        area = self.model.areas.get(event.area_id) if event.area_id else None
        if area is not None:
            return area.name
        sensor = event.sensor_entity_id
        entity = self.model.entities.get(sensor)
        return {"t": "notify.no_room", "p": {"name": entity.name if entity else sensor}}

    def react_now(
        self, requests: Iterable[ActionRequest], going: Callable[[], bool] | None = None
    ) -> Reaction:
        """Every device at once (safety/reaction.py), as long as ``going`` says so."""
        assert self.gate is not None
        return Reaction(
            self.gate.submit,
            self.sending.record,
            list(requests),
            going=going or (lambda: True),
            # A signal lamp turns red after the group it is in turned white (E9.14).
            together=lambda r: self.model.steered_by.get(r.entity_id, r.entity_id),
        ).begin()

    async def _emergency(self, event: EmergencyEvent, text: str = "emergency") -> None:
        """Smoke, CO, gas or water inside: the lamps, the valves, what an administrator chose, and
        the message – beside each other. ``text``: "heard" when a camera heard the alarm."""
        assert self.world is not None
        now = self.clock.now()
        kind, sensor = event.emergency, event.sensor_entity_id
        topic, reason = f"emergency:{sensor}", f"emergency:{kind.value}:{sensor}"
        alarming = kind in ALARMS
        extra: list[ActionRequest] = []
        if kind in (Emergency.SMOKE, Emergency.CARBON_MONOXIDE):
            # Also the chosen coverings up and the air off (E9.9).
            try:
                extra = alarm_reaction.fire_requests(self._hm, kind is Emergency.SMOKE, reason, now)
            except Exception:  # what comes besides never costs the light and the message
                _LOGGER.exception("The coverings and the air left out of an emergency")
        # The house first; what has to be thought about comes after it is on its way.
        reaction = self.react_now((*event.requests, *extra), lambda: sensor in self._active)
        snapshot = self.world.snapshot(now)
        await reaction.within(FIRST_WORD_S)
        # Say what really happened, never what should have: no "the main water valve is closed"
        # when there is no valve, or it refused.
        area = self._place_name(event)
        key = f"notify.{text}_{kind.value}"
        params: dict[str, Any] = {"area": area, "done": self._done_text(kind, reaction.decisions)}
        # The emergency number on the phone (E9.18).
        push = alarm_reaction.links(self._hm, kind.value) if alarming else None
        works: list[Coroutine[Any, Any, Any]] = [
            self._raise(Kind.EMERGENCY, topic, key, params, snapshot, push=push),
            self.warn_aloud(
                snapshot,
                self.languages.text(self._language(), key, **params),
                topic,
                self.languages.text(self._language(), key, **{**params, "done": ""}),
            ),
        ]
        if alarming:
            # The wall tablet and the warning again (E9.16, E9.17); media quiet, not at gas.
            place = self.languages.render(self._language(), area)
            alarm_reaction.going(self._hm, kind.value, topic, snapshot, place)
            if kind is not Emergency.GAS:
                works.append(alarm_reaction.quiet(self._hm, reason, now))
        self._refresh_orb()
        works.append(self._notify())
        self._told_done[topic] = (kind, params, reaction.decisions)
        await together(works, EVERYTHING_WAIT_S, "part of an emergency reaction")
        await reaction.within(None)
        done = self._done_text(kind, reaction.decisions)
        if done != params["done"] and sensor in self._active:
            params["done"] = done
            await self.tell_done(topic, params)

    def _reachable(self, entity_id: str) -> bool:
        state = self.world.states.get(entity_id) if self.world is not None else None
        return state is None or state.state != "unavailable"

    async def _not_done_in_emergency(self, old: Decision, failed: Decision) -> None:
        """What was asked in an emergency turns out not to have happened: the same message, now
        saying so – with its sound again when someone has to close the tap themselves."""
        for topic, (kind, params, decisions) in list(self._told_done.items()):
            if topic.removeprefix("emergency:") not in self._active:
                del self._told_done[topic]
                continue
            if not any(d is old for d in decisions):
                continue
            decisions[:] = [failed if d is old else d for d in decisions]
            done = self._done_text(kind, decisions)
            if done != params["done"]:
                params["done"] = done
                tap = kind in (Emergency.GAS, Emergency.LEAK)  # nothing else is asked there
                await self.tell_done(topic, params, quiet=not tap)

    async def tell_done(self, topic: str, params: dict[str, Any], quiet: bool = True) -> None:
        """A device answered after the message went out: the same message, now with what was
        really done, without a sound."""
        assert self.world is not None
        now = self.clock.now()
        assert self.router is not None
        await self.router.refresh(
            topic, params, self._people, now, self.world.snapshot(now).local, quiet=quiet
        )

    async def warn_aloud(
        self, snapshot: WorldState, text: str, topic: str, core: str | None = None
    ) -> None:
        """A spoken warning on every speaker, also at night (E9.14, E10.9): in her words around
        the fixed safety sentence (B-79) when they are there at once, else that sentence.
        ``core``: what must be heard whatever is left out of it (E10.53)."""
        self.gemini.urgent(core or text)
        words = await within(
            self._vesta_room(snapshot, "emergency", {"text": text}, topic, 100),
            WORDS_WAIT_S,
            "Vesta's words in an emergency",
        )
        spoken = words or text
        await together(
            [
                *(
                    self.say(snapshot, area_id, spoken, "emergency")
                    for area_id in self.speech.warning()
                ),
                self._vesta_phones("emergency", {"text": text}, topic, 100, set()),
            ],
            EVERYTHING_WAIT_S,
            "a spoken warning",
        )

    async def _device_heat(self, entity_id: str) -> None:
        """A socket, relay or dimmer that gets too hot (E9.26): a message, never an action."""
        assert self.world is not None
        state = self.world.states.get(entity_id)
        try:
            value = float(state.state) if state is not None else None
        except ValueError:
            value = None
        topic = f"device_hot:{entity_id}"
        if value is None or value < DEVICE_COOL_C:
            await self._resolve(topic, sure=value is not None)  # a sensor may have melted
            return
        if value < DEVICE_HOT_C and topic not in self._raised:
            return
        entity = self.model.entities.get(entity_id)
        device = self.model.devices.get(entity.device_id or "") if entity else None
        name = device.name if device else (entity.name if entity else entity_id)
        very = value >= DEVICE_VERY_HOT_C
        kind, key = (
            (Kind.EMERGENCY, "notify.device_very_hot")
            if very
            else (Kind.IMPORTANT, "notify.device_hot")
        )
        if topic in self._raised and self._raised[topic][0] is not kind:
            await self._resolve(topic)  # hotter (or cooling down): the right kind of message
        await self._raise(
            kind,
            topic,
            key,
            {"name": name, "temperature": {"degrees": value, "digits": 0}},
            self.world.snapshot(self.clock.now()),
            concerns="admins",
        )

    def _set_emergency(self) -> None:
        """The most severe emergency that is on now; the gate stops everything else during
        smoke, CO and gas – also a boiler boost or charging."""
        assert self.gate is not None
        worst = next((e for e in SEVERITY if e in self._active.values()), None)
        self.status.emergency = worst
        self.status.emergency_sensor = next(
            (sensor for sensor, e in self._active.items() if e is worst), None
        )
        self.gate.state.alarm = worst in ALARMS
        if worst is not None:
            self._test_halt()  # an emergency stops every test at once (E17.12)

    def _done_text(self, emergency: Emergency, executed: list[Decision]) -> dict[str, Any]:
        """What was done, kept for later and written in the reader's language. A tap that is
        out of reach was asked, and does nothing."""
        did = [d for d in executed if d.outcome is Outcome.EXECUTED]
        did = [d for d in did if self._reachable(d.request.entity_id)]
        done = {d.request.action.split(".", 1)[0] for d in did}
        parts: list[dict[str, Any]] = []
        lamps = self.lamps_done(executed)
        if emergency in (Emergency.SMOKE, Emergency.CARBON_MONOXIDE) and lamps:
            # What really happened, counted (QA 2, M-15): one lamp is not "the light is on".
            parts.append({"t": "notify.done.lights", "p": {"count": lamps}})
            if missing := self.lamps_missing(executed):
                parts.append({"t": "notify.done.lights_missing", "p": {"count": missing}})
        actions = {d.request.action for d in did}
        if emergency in (Emergency.SMOKE, Emergency.CARBON_MONOXIDE):
            if "cover.open_cover" in actions:
                parts.append({"t": "notify.done.fire_covers"})  # to get out (E9.9)
            if "climate.set_hvac_mode" in actions:
                parts.append({"t": "notify.done.air_off"})  # no smoke blown around (E9.9)
            locked = alarm_reaction.locked_doors(self._hm)
            if locked:
                # Never opened: said, so nobody runs into a locked door (E9.9).
                parts.append({"t": "notify.done.locked", "p": {"names": ", ".join(locked)}})
        if emergency is Emergency.GAS:
            key = "notify.done.gas_valve" if "valve" in done else "notify.todo.gas_valve"
            parts.append({"t": key})
        if emergency is Emergency.LEAK:
            shut = done & {"valve", "switch"}  # the main tap, or the switch that works it
            key = "notify.done.water_valve" if shut else "notify.todo.water_valve"
            parts.append({"t": key})
        if emergency is Emergency.FROST and "climate" in done:
            asked = [
                float(d.request.data["temperature"])
                for d in did
                if d.request.action == "climate.set_temperature"
            ]
            least = {"degrees": min(asked, default=FROST_MIN_C), "digits": 0}
            parts.append({"t": "notify.done.frost_heat", "p": {"temperature": least}})
        return {"join": parts, "sep": ""}

    def lamps_done(self, executed: Iterable[Decision]) -> int:
        """How many lamps went on (E3.29: a group counts its lamps, and each lamp counts once) –
        not the ones out of reach: Home Assistant takes the order for those too, and nothing
        happens."""
        return len(self._lamps_asked(executed)[0])

    def lamps_missing(self, executed: Iterable[Decision]) -> int:
        """How many were asked to go on and could not be reached, or refused."""
        return len(self._lamps_asked(executed)[1])

    def _lamps_asked(self, executed: Iterable[Decision]) -> tuple[set[str], set[str]]:
        assert self.world is not None
        done: set[str] = set()
        missing: set[str] = set()
        for d in executed:
            if d.request.action not in ("light.turn_on", "switch.turn_on"):
                continue
            for lamp in self.model.groups.get(d.request.entity_id) or (d.request.entity_id,):
                state = self.world.states.get(lamp)
                away = state is not None and state.state == "unavailable"
                if d.outcome is Outcome.EXECUTED and not away:
                    done.add(lamp)
                elif d.outcome is Outcome.FAILED or away:
                    missing.add(lamp)
        return done, missing - done

    async def _emergencies_now(self) -> None:
        """The emergency sensors and the alarm as they are now, at a start and when Home
        Assistant comes back (E9.7, E9.14). One that is on gets its reaction, such as a leak
        that began during a restart. One that went off meanwhile is over: its "off" was never
        heard, and the house would stay in an emergency. One that is gone or does not answer
        keeps the house careful for the usual two hours."""
        assert self.world is not None and self.emergencies is not None
        now = self.clock.now()
        states = self.world.states
        for entity_id, state in list(states.items()):
            if entity_id.startswith("alarm_control_panel."):
                self._first(StateChange(entity_id, None, state, Source.PHYSICAL))
                await security.caught_up(self._hm, entity_id, state)
                continue
            if state.state != "on" or entity_id in self._active:
                continue
            if self.emergencies.emergency_for(entity_id) is None:
                continue
            await self._on_change(StateChange(entity_id, None, state, Source.PHYSICAL))
        for topic in [t for t in self._raised if t.startswith("emergency:")]:
            sensor = topic.removeprefix("emergency:")
            found = states.get(sensor)
            if found is not None and found.state == "off":
                self._first(StateChange(sensor, None, found, Source.PHYSICAL))
            elif sensor in self._active and (found is None or not found.available):
                self._lost_since.setdefault(sensor, now)
            elif sensor not in self._active and found is None:
                self._urgently(sensor, self._emergency_over(sensor))  # not in the house any more
        for sensor in [e for e in self._active if e not in states]:
            self._lost_since.setdefault(sensor, now)
        for sensor in list(self._urgent):
            await self._first_word(sensor)

    async def _emergencies_lost(self, snapshot: WorldState) -> None:
        """A sensor that stopped responding during its alarm: careful for two hours, then
        a word and back to normal."""
        now = self.clock.now()
        assert self.world is not None
        for sensor in list(self._active):
            found = self.world.states.get(sensor)
            if found is None or not found.available:
                self._lost_since.setdefault(sensor, now)  # also when it left Home Assistant
        for sensor, since in list(self._lost_since.items()):
            if now - since < EMERGENCY_LOST_AFTER or sensor not in self._active:
                continue
            del self._active[sensor]
            del self._lost_since[sensor]
            await self._resolve(f"emergency:{sensor}")
            await alarm_reaction.over(self._hm, f"emergency:{sensor}")
            self._set_emergency()
            entity = self.model.entities.get(sensor)
            await self._raise(
                Kind.IMPORTANT,
                f"emergency_lost:{sensor}",
                "notify.emergency_sensor_lost",
                {"name": entity.name if entity else sensor},
                snapshot,
                concerns="admins",
            )
