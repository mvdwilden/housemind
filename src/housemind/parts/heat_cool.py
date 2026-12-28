"""A heat pump that heats and cools with one setpoint (E7.3, B-185): the wish a person set,
kept over a restart, what HouseMind itself changed, and the preset it had before 'away'."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from housemind.brain import room_temps
from housemind.brain.learning import Learning
from housemind.brain.room_temps import RoomTemps, after_from, limits, temps_from
from housemind.brain.skills import SkillEngine, one_setpoint
from housemind.core.degrees import is_fahrenheit, to_celsius
from housemind.core.model import Entity, HouseModel, Source, State, StateChange
from housemind.i18n.catalog import Languages
from housemind.memory.database import Database
from housemind.parts import Part
from housemind.safety.gate import Decision, SafetyGate

if TYPE_CHECKING:
    from housemind.ha.adapter import HAConfig
    from housemind.world.world import World

_LOGGER = logging.getLogger(__name__)

ROOM_MAX_C = 40.0
HEAT_COOL_ECHO = timedelta(minutes=15)
# A thermostat that still tells its old temperature right after HouseMind's change. Later it is
# someone turning it back.
STILL_OLD = timedelta(seconds=90)
SETPOINTS = ("temperature", "target_temp_low", "target_temp_high")
# The thermostat's own week program: the same temperature at the same time of the day, on this
# many days before.
PROGRAM_MINUTES = 3
PROGRAM_DAYS = 2
PROGRAM_KEEP = 30  # what is kept per thermostat to see that


class HeatCoolPart(Part):
    """A heat pump that heats and cools with one setpoint (E7.3, B-185): the wish a person set,"""

    if TYPE_CHECKING:  # what this part uses of HouseMind (it is mixed into HouseMind)
        _hc_sent: dict[str, tuple[str, Any, datetime]]
        _hc_before: dict[str, tuple[float, datetime]]
        config: HAConfig | None
        _heat_cool: dict[str, dict[str, Any]]
        _heat_cool_dirty: Any
        db: Database
        skills: SkillEngine | None
        model: HouseModel
        world: World | None
        gate: SafetyGate | None
        languages: Languages
        learning: Learning | None

    # -- Temperaturen per ruimte (E7.2) ----------------------------------------------------

    async def _load_room_temps(self) -> None:
        assert self.skills is not None
        self.skills.room_temps = room_temps.parse(await self.db.get_setting(room_temps.SETTING))

    def room_thermostats(self, area_id: str) -> list[Entity]:
        """The thermostats that heat or cool this room, not left alone (E7.2)."""
        if self.skills is None:
            return []
        rooms = self.skills.room_climates
        excluded = self.gate.state.excluded if self.gate is not None else set()
        out: list[Entity] = []
        for entity in self.model.in_area(area_id):
            if (
                entity.domain != "climate"
                or entity.disabled
                or entity.entity_id in excluded
                or entity.entity_id in self.model.held
                or (rooms is not None and entity.entity_id not in rooms)
            ):
                continue
            out.append(entity)
        return sorted(out, key=lambda e: e.entity_id)

    def room_temps_can(self, area_id: str) -> dict[str, Any]:
        """What the room's thermostats can: heat, cool, one setpoint for both, and how far the
        sliders go for each (E7.2)."""
        states = self.world.states if self.world is not None else {}
        modes: set[str] = set()
        lows: list[float] = []
        highs: list[float] = []
        one = True
        found = False
        for entity in self.room_thermostats(area_id):
            state = states.get(entity.entity_id)
            if state is None:
                continue
            found = True
            modes.add(state.state)  # what it does now, also where the list is missing
            modes.update(str(m) for m in state.attributes.get("hvac_modes") or [])
            low, high = state.attributes.get("min_temp"), state.attributes.get("max_temp")
            if isinstance(low, int | float):
                lows.append(float(low))
            if isinstance(high, int | float):
                highs.append(float(high))
            one = one and state.state == "heat_cool" and one_setpoint(state)
        heat = bool(modes & {"heat", "heat_cool", "auto"})
        cool = bool(modes & {"cool", "heat_cool"}) and not one
        return {
            "found": found,
            "heat": heat or one,
            "cool": cool,
            "one": found and one,
            "limits": {mode: limits(lows, highs, mode) for mode in room_temps.MODES},
        }

    async def room_temps_save(self, area_id: str, raw: Any) -> bool:
        """Bewaren in the Temperaturen window (E7.2): the room's Thuis, Slapen and Weg for
        what its thermostats can, and "Pas na". None: back to what HouseMind learns."""
        assert self.skills is not None
        if area_id not in self.model.areas:
            return False
        rooms = dict(self.skills.room_temps)
        if raw is None:
            if rooms.pop(area_id, None) is None:
                return True
        else:
            can = self.room_temps_can(area_id)
            if not isinstance(raw, dict) or not can["found"]:
                return False
            got: dict[str, Any] = {}
            for mode in room_temps.MODES:
                if not can[mode]:
                    continue
                low, high = can["limits"][mode]
                temps = temps_from(raw.get(mode), mode, low, high, self.languages.unit)
                if temps is None:
                    return False
                got[mode] = temps
            after = after_from(raw.get("after_h"))
            if after is None or not got:
                return False
            rooms[area_id] = RoomTemps(got.get("heat"), got.get("cool"), after)
        self.skills.room_temps = rooms
        await self.db.set_setting(room_temps.SETTING, room_temps.dump(rooms))
        return True

    async def room_temps_read_in(self, rooms: dict[str, RoomTemps]) -> bool:
        """From a settings file (E13.21): the temperatures as they were saved, for the rooms whose
        thermostats can; the other rooms keep theirs."""
        assert self.skills is not None
        every, now = True, dict(self.skills.room_temps)
        for area_id, own in rooms.items():
            can = self.room_temps_can(area_id)
            fits = can["found"] and all(
                (temps := getattr(own, mode)) is None
                or (
                    can[mode]
                    and can["limits"][mode][0] <= min(temps.home, temps.sleep, temps.away)
                    and max(temps.home, temps.sleep, temps.away) <= can["limits"][mode][1]
                )
                for mode in room_temps.MODES
            )
            every = every and bool(fits)
            if fits:
                now[area_id] = own
        self.skills.room_temps = now
        await self.db.set_setting(room_temps.SETTING, room_temps.dump(now))
        return every

    async def _load_heat_cool(self) -> None:
        raw = await self.db.get_setting("heat_cool")
        kept = raw if isinstance(raw, dict) else {}
        self._heat_cool = {
            "wish": {str(k): float(v) for k, v in (kept.get("wish") or {}).items()},
            "away": {str(k): str(v) for k, v in (kept.get("away") or {}).items()},
            "turned": {
                str(k): [t for t in v if isinstance(t, list) and len(t) == 3]
                for k, v in (kept.get("turned") or {}).items()
                if isinstance(v, list)
            },
        }
        self._known_fahrenheit()
        assert self.skills is not None
        self.skills.hc_wish = self._hc_wish
        self.skills.hc_before = lambda entity_id: self._heat_cool["away"].get(entity_id)

    def _known_fahrenheit(self) -> None:
        """A house in Fahrenheit that had HouseMind before it knew that unit: what it learned
        then is in Fahrenheit. No one wants a room above 40 °C, so it is clear which (E1.11)."""
        if not is_fahrenheit(self.languages.unit):
            return
        wishes = self._heat_cool["wish"]
        wishes.update({e: to_celsius(v) for e, v in wishes.items() if v > ROOM_MAX_C})
        values = self.learning.values if self.learning is not None else {}
        for key, (mean, weight, at) in list(values.items()):
            if key[3] == "temperature" and mean > ROOM_MAX_C:
                values[key] = (to_celsius(mean), weight, at)

    async def _save_heat_cool(self) -> None:
        self._heat_cool_dirty = False
        await self.db.set_setting("heat_cool", self._heat_cool)

    def _hc_wish(self, entity_id: str, state: State) -> float | None:
        """The temperature a person set on it; the first time, what it is set to now."""
        wish = self._heat_cool["wish"].get(entity_id)
        if wish is None:
            target = state.attributes.get("temperature")
            if not isinstance(target, int | float):
                return None
            wish = self._heat_cool["wish"][entity_id] = float(target)
            self._heat_cool_dirty = True
        return float(wish)

    def _hc_echo(self, entity_id: str, what: str, value: Any, now: datetime) -> bool:
        """HouseMind's own change coming back (a cloud integration reports it later, without
        HouseMind's mark): it is no person's wish."""
        sent = self._hc_sent.get(entity_id)
        if sent is None or sent[0] != what or now - sent[2] > HEAT_COOL_ECHO:
            return False
        if isinstance(value, int | float) and isinstance(sent[1], int | float):
            # A thermostat in Fahrenheit takes the nearest whole degree: at most 0.28 °C off.
            return abs(float(value) - float(sent[1])) < 0.3
        return bool(value == sent[1])

    async def _heat_cool_change(self, change: StateChange, now: datetime) -> None:
        """What a person sets on a heat pump that heats and cools is the wish (E7.3); a person
        choosing its preset takes over from HouseMind's "away"."""
        new, old = change.new, change.old
        if new is None or change.source not in (Source.PERSON, Source.PHYSICAL):
            return
        if new.state != "heat_cool" or not one_setpoint(new):
            return
        eid, changed = change.entity_id, False
        target = new.attributes.get("temperature")
        before = old.attributes.get("temperature") if old is not None else None
        if (
            isinstance(target, int | float)
            and target != before
            and not self._hc_echo(eid, "temperature", target, now)
        ):
            self._heat_cool["wish"][eid] = float(target)
            changed = True
        preset = new.attributes.get("preset_mode")
        was = old.attributes.get("preset_mode") if old is not None else None
        if (
            preset != was
            and eid in self._heat_cool["away"]
            and not self._hc_echo(eid, "preset_mode", preset, now)
        ):
            del self._heat_cool["away"][eid]  # a person chose: HouseMind does not put it back
            changed = True
        if changed:
            await self._save_heat_cool()

    async def _thermostat_turned(self, change: StateChange, now: datetime) -> bool:
        """Someone chose another temperature on the thermostat itself or in its maker's app
        (E4.17, E7.2): as much their hand as in Home Assistant. Not HouseMind's own change
        coming back, and not the thermostat's own week program: the same temperature at the
        same time of the day as on two days before."""
        new, old = change.new, change.old
        if change.source is not Source.PHYSICAL or change.online_only or not new or not old:
            return False
        eid, target = change.entity_id, None
        for what in SETPOINTS:
            value = new.attributes.get(what)
            if isinstance(value, int | float) and value != old.attributes.get(what):
                if what == "temperature" and self._hc_echo(eid, what, value, now):
                    continue
                target = float(value)
        if target is None:
            return False
        before = self._hc_before.get(eid)
        if before is not None and now - before[1] < STILL_OLD and abs(before[0] - target) < 0.3:
            return False
        local = now.astimezone(ZoneInfo(self.config.time_zone if self.config else "UTC"))
        day, minute = local.date().isoformat(), local.hour * 60 + local.minute
        seen = self._heat_cool["turned"].setdefault(eid, [])
        same = {
            d
            for d, at, was in seen
            if d != day
            and min(abs(at - minute), 1440 - abs(at - minute)) <= PROGRAM_MINUTES
            and abs(was - target) < 0.3
        }
        seen.append([day, minute, target])
        del seen[:-PROGRAM_KEEP]
        await self._save_heat_cool()
        return len(same) < PROGRAM_DAYS

    async def _heat_cool_done(self, decision: Decision, previous: State | None = None) -> None:
        """HouseMind changed a thermostat: remember it, so its echo is no person's wish; and
        the preset before its "away", to put back when someone is home (E7.3)."""
        r = decision.request
        was = previous.attributes.get("temperature") if previous is not None else None
        if isinstance(was, int | float):
            self._hc_before[r.entity_id] = (float(was), decision.at)
        for what in ("temperature", "preset_mode"):
            if what in r.data:
                self._hc_sent[r.entity_id] = (what, r.data[what], decision.at)
        if r.action != "climate.set_preset_mode":
            return
        if r.data.get("preset_mode") == "away" and r.skill == "setback_away":
            self._heat_cool["away"][r.entity_id] = str(r.facts.get("before") or "none")
        elif r.skill == "keep_temperature":
            self._heat_cool["away"].pop(r.entity_id, None)
        else:
            return
        await self._save_heat_cool()
