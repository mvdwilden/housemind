"""Keeping the sun out (E6.5–E6.7, design 166): the parts around the rules of brain/shade.py.

What in this house says how hard it blows, whether it rains and whether the sun shines; the one
question per sunscreen, which way is in; what the gate asks before a screen goes out; what
HouseMind let out itself, kept over a restart; and one word when a screen is still out in bad
weather – also when a person let it out, or when the motor did not listen.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from housemind.brain.notify import Kind
from housemind.brain.rhythm import daily_words
from housemind.brain.shade import IN, OUT, SCREEN, WET, refused
from housemind.core.model import Source, StateChange
from housemind.parts import Part
from housemind.world.coverings import AWNING_CLASS, WINDOW_CLASSES
from housemind.world.sky import SIDES, SkySensors, SkyWords
from housemind.world.weather import sources

if TYPE_CHECKING:
    from datetime import datetime

    from housemind.brain.house_knowledge import HouseKnowledge
    from housemind.brain.proposals import Proposals
    from housemind.brain.skills import SkillEngine
    from housemind.core.model import Entity, HouseModel, State
    from housemind.ha.adapter import HomeAssistant
    from housemind.i18n.catalog import Languages
    from housemind.memory.database import Database
    from housemind.safety.gate import ActionRequest, SafetyGate
    from housemind.world.world import World, WorldState

KEPT = "shade_out"  # the setting that keeps what HouseMind let out or shut
TOPIC = "sunscreen:"
STILL_OUT = timedelta(minutes=5)
FORECAST_EVERY = timedelta(minutes=30)


class ShadingPart(Part):
    """The sunscreen outside, and curtains against the heat."""

    if TYPE_CHECKING:  # what this part uses of HouseMind (it is mixed into HouseMind)
        area_roles: dict[str, str]
        db: Database
        gate: SafetyGate | None
        ha: HomeAssistant
        knowledge: HouseKnowledge
        languages: Languages
        model: HouseModel
        parts_off: dict[str, dict[str, str]]
        proposals: Proposals
        skill_params: dict[str, dict[str, Any]]
        skills: SkillEngine | None
        world: World | None
        _briefing_weather: str | None
        _hourly: tuple[datetime, list[dict[str, Any]]] | None
        _kept_shade: Any
        _last_request: dict[str, tuple[str, str, datetime, str | None]]

        async def _raise(
            self,
            kind: Kind,
            topic: str,
            text_key: str,
            params: dict[str, Any],
            snapshot: WorldState,
        ) -> int | None: ...
        async def _resolve(self, topic: str) -> None: ...
        def _tracked(self, *prefixes: str) -> list[str]: ...

    # -- what this house has ----------------------------------------------------------------

    def a_screen(self, entity_id: str) -> bool:
        """A sunscreen outside (E6.5)."""
        entity = self.model.entities.get(entity_id)
        return entity is not None and entity.device_class == AWNING_CLASS

    def _screens(self) -> list[Entity]:
        return [
            e
            for e in self.model.entities.values()
            if e.domain == "cover"
            and e.device_class == AWNING_CLASS
            and not (e.disabled or e.hidden)
            and e.entity_id not in self.model.groups
        ]

    def screen_doubts(self) -> list[str]:
        """The sunscreens HouseMind must know of which way is in, before it moves them."""
        left = self.gate.state.excluded if self.gate is not None else set()
        return sorted(e.entity_id for e in self._screens() if e.entity_id not in left)

    def _sort_shade(self) -> None:
        """Again after every rebuild of the house and every answer: which way is in, and what
        says how hard it blows. A house without a cover needs none of it."""
        if self.world is None or self.skills is None:
            return
        self.skills.rolled_up = {
            e: yes for e, yes in self.knowledge.decided("rolled_up").items() if self.a_screen(e)
        }
        kinds = (*WINDOW_CLASSES, AWNING_CLASS)
        if not any(
            e.domain == "cover" and e.device_class in kinds and not e.disabled
            for e in self.model.entities.values()
        ):
            self.world.sky_sensors = None
            return

        def words(key: str) -> tuple[str, ...]:
            return tuple(daily_words(self.languages, key))

        outside = {a for a in self.model.areas if self.area_roles.get(a) == "outside"}
        skip = self.gate.state.excluded if self.gate is not None else set()
        listed = SkyWords(words("wind_gust"), words("not_now"), words("rain_sensor"))
        found = self.world.sky_sensors = SkySensors.find(self.model, listed, outside, skip)
        self.world.weather = lambda: self._briefing_weather
        self.skills.side_words = {side: words(f"side_{side}") for side in SIDES}
        self.skills.screen_words = words("sunscreen")
        world = self.world
        self.skills.doors = lambda: world.doors
        self.skills.lets_through = self._lets_through
        self.skills.does_itself = self._does_itself
        weather = any(
            e.domain == "weather" and not e.disabled for e in self.model.entities.values()
        )
        measured = weather or bool(found.wind or found.gust)
        self.skills.wind_known = lambda: measured

    # -- the gate -----------------------------------------------------------------------------

    def _screen_waits(self, request: ActionRequest) -> str | None:
        """Why a sunscreen does not move now, whatever wants it: a storm breaks it (E6.5)."""
        if self.world is None or self.skills is None:
            return "screen_wind_unknown"
        sky = self.world.sky(request.created_at or self.world_now())
        for entity_id in (request.entity_id, *self.model.groups.get(request.entity_id, ())):
            if self.a_screen(entity_id) and entity_id not in self.model.groups:
                one = replace(request, entity_id=entity_id)
                side = self.skills.rolled_up.get(entity_id)
                why = refused(one, side, sky, self.skill_params.get(SCREEN, {}))
                if why is not None:
                    return why
        return None

    def _other_way(self, entity_id: str) -> bool:
        """Out is 'closed' on this sunscreen: people and AI say it the other way round."""
        return self.skills is not None and self.skills.rolled_up.get(entity_id) is False

    def screen_goes(self, entity_id: str, action: str) -> str | None:
        """Which way this action takes a sunscreen, once somebody said which way is in."""
        side = self.skills.rolled_up.get(entity_id) if self.skills is not None else None
        if side is None or action not in ("cover.open_cover", "cover.close_cover"):
            return None
        return "in" if (action == "cover.close_cover") is side else "out"

    def screen_seen(self, entity_id: str, state: State) -> State:
        """What AI hears of it: open is out and closed is in, on every sunscreen (E6.5)."""
        if not self._other_way(entity_id):
            return state
        turned = {"open": "closed", "closed": "open", "opening": "closing", "closing": "opening"}
        attributes = dict(state.attributes)
        position = attributes.get("current_position")
        if isinstance(position, int | float):
            attributes["current_position"] = 100 - position
        return replace(state, state=turned.get(state.state, state.state), attributes=attributes)

    def screen_asked(self, request: ActionRequest) -> ActionRequest:
        """What AI asks of it, as its motor has it (E6.5)."""
        if not self._other_way(request.entity_id):
            return request
        turned = {
            "cover.open_cover": "cover.close_cover",
            "cover.close_cover": "cover.open_cover",
        }
        data = dict(request.data)
        if isinstance(data.get("position"), int | float):
            data["position"] = 100 - data["position"]
        return replace(request, action=turned.get(request.action, request.action), data=data)

    def _lets_through(self, request: ActionRequest) -> bool:
        """The gate does this now by itself, without a question."""
        return self.gate is not None and self.gate.evaluate(request).executed

    def _does_itself(self, request: ActionRequest) -> bool:
        """This rule does this by itself here; that the device moved a moment ago, or enough for
        today, changes nothing about that."""
        if self.gate is None:
            return False
        decision = self.gate.evaluate(request)
        return decision.executed or decision.checks[-1].name == "5_sensible"

    def world_now(self) -> datetime:
        return self._hm.clock.now()

    def _shade_hand(self, change: StateChange) -> None:
        """Somebody or an automation moved it: from now on it is theirs, not HouseMind's."""
        if self.skills is None or not change.entity_id.startswith("cover."):
            return
        if change.source in (Source.PERSON, Source.PHYSICAL, Source.AUTOMATION):
            if not change.online_only:
                self.skills._shade.hand(change.entity_id)
                self._last_request.pop(change.entity_id, None)  # moved: asking again is new

    # -- over a restart -----------------------------------------------------------------------

    async def _restore_shade(self) -> None:
        assert self.skills is not None and self.gate is not None
        raw = await self.db.get_setting(KEPT)
        self.skills._shade.load(raw, self.world_now())
        self._kept_shade = self.skills._shade.dump()
        self.gate.state.put_out = self.skills._shade.own

    async def _remember_shade(self) -> None:
        assert self.skills is not None
        kept = self.skills._shade.dump()
        if kept != self._kept_shade:
            self._kept_shade = kept
            await self.db.set_setting(KEPT, kept)

    # -- every round -------------------------------------------------------------------------

    async def _hours_ahead(self, now: datetime) -> list[dict[str, Any]]:
        """The hourly forecast of the weather the house goes by, read every half hour."""
        assert self.world is not None
        if self._hourly is None or now - self._hourly[0] >= FORECAST_EVERY:
            hours: list[dict[str, Any]] = []
            for weather in sources(self.world.states, self._briefing_weather):
                hours = await self.ha.hourly_forecast(weather)
                if hours:
                    break
            self._hourly = (now, hours)
        return self._hourly[1]

    async def _shade_round(self, snapshot: WorldState) -> None:
        """What comes within the hour, for a house with a sunscreen; and one important word when
        one is still out five minutes into bad weather (E6.5)."""
        assert self.world is not None and self.skills is not None
        await self._remember_shade()
        screens = self._screens()
        if screens and self.skills.rolled_up:
            self.world.hours_ahead = await self._hours_ahead(snapshot.now)
        shade, now = self.skills._shade, snapshot.now
        still: set[str] = set()
        if shade.danger is not None and shade.since is not None and "covers" not in self.parts_off:
            for screen in screens if now - shade.since >= STILL_OUT else ():
                entity_id = screen.entity_id
                closed_is_in = self.skills.rolled_up.get(entity_id)
                state = self.world.states.get(entity_id)
                if closed_is_in is None or state is None:
                    continue
                # Not reachable, or a motor on its way: how it stood when it last said so.
                where = shade.where(entity_id, state, closed_is_in, now)
                if where != OUT and (where == IN or shade.stood.get(entity_id) != OUT):
                    continue
                still.add(f"{TOPIC}{entity_id}")
                if self._let_out_now(entity_id, now):
                    continue
                if f"{TOPIC}{entity_id}" not in self._tracked(TOPIC):
                    device = self.model.devices.get(screen.device_id or "")
                    await self._raise(
                        Kind.IMPORTANT,
                        f"{TOPIC}{entity_id}",
                        "notify.sunscreen_out." + (WET if shade.danger == WET else "wind"),
                        {"device": screen.name or (device.name if device else entity_id)},
                        snapshot,
                    )
        for topic in self._tracked(TOPIC):
            if topic not in still:
                await self._resolve(topic)

    def _let_out_now(self, entity_id: str, now: datetime) -> bool:
        """Somebody let it out in this weather, less than half an hour ago: they know."""
        assert self.skills is not None
        rest = timedelta(minutes=self.skill_params.get(SCREEN, {}).get("hand_minutes", 30))
        hand = self.skills.hands.get(entity_id)
        return self.skills._shade.theirs(entity_id, hand, now, rest)
