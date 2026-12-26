"""Keeping the sun out (E6.5–E6.7, design 166): a sunscreen outside, and curtains against the heat.

A screen that is out in a storm breaks. So bringing it in comes first: at hard wind or rain it goes
in, whoever let it out. It goes out only when everything is right – too warm inside, the sun on this
side, little wind, dry, nothing on its way – and only once somebody said which way is in: on many
motors 'open' is out, on others it is the other way round, and a wrong guess rolls it out in a
storm. Curtains go shut in a warm, empty room with the sun on it, and open again for whoever comes.

What HouseMind did itself is kept (``Shade.out``, ``Shade.shut``), also over a restart: that is what
it also undoes itself, without asking again. Somebody's hand on it makes it theirs.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from housemind.core.model import Entity, State
from housemind.safety.gate import ActionRequest, Layer
from housemind.world.house_mode import HouseMode
from housemind.world.sky import Sky, on_side
from housemind.world.world import WorldState

if TYPE_CHECKING:
    from housemind.brain.skills import SkillEngine

SCREEN = "sunscreen"
CURTAINS = "covers_shade"
EVENING = "covers_close_dark"
SCREEN_KIND = "cover.awning"
CURTAIN_KIND = "cover.window_covering"

IN, OUT, MOVING = "in", "out", "moving"
STORM, WIND, WET = "storm", "wind", "wet"
DANGERS = (STORM, WIND, WET)

SETTLED = timedelta(minutes=3)  # a motor is there by then: what it says now is how it stands
SUN_FIRST = timedelta(minutes=5)  # the sun on it this long before anything goes out or shut
APART = timedelta(hours=1)  # between two times out, or two times shut
A_DAY = timedelta(hours=12)  # what is left of a day after somebody came in
GOING = timedelta(minutes=30)  # going to sleep: the first half hour of it
FOR_WHO_COMES = timedelta(seconds=90)  # the curtains open and a sensor sees it; then the light
LULL = timedelta(minutes=5)  # quiet for less than this is the same wind still
HAIR = 3  # per cent from the end: a motor that stops there is in


@dataclass(slots=True)
class Own:
    """Something HouseMind let out or shut itself, since when, and how it stood before."""

    area_id: str
    since: datetime
    position: int | None = None  # half open before: half open again
    back: datetime | None = None  # when HouseMind asked it back


@dataclass(slots=True)
class Shade:
    """What it remembers. Only plain values: 'Wat ik nu zou doen' works on a copy."""

    out: dict[str, Own] = field(default_factory=dict)
    shut: dict[str, Own] = field(default_factory=dict)
    danger: str | None = None  # what is wrong with the weather now
    since: datetime | None = None  # … and since when this bad weather lasts
    last: datetime | None = None  # the last moment it was not calm again
    # Wind and wet apart: since when it is there but for a lull, the last moment, and which now.
    begun: dict[str, datetime] = field(default_factory=dict)
    wrong: dict[str, datetime] = field(default_factory=dict)
    now: frozenset[str] = frozenset()
    saw: dict[str, tuple[datetime, frozenset[str]]] = field(default_factory=dict)  # at the hand
    stood: dict[str, str] = field(default_factory=dict)  # how a screen stood, last known
    blind: datetime | None = None  # since when nobody says how hard it blows
    lit: dict[str, tuple[bool, datetime]] = field(default_factory=dict)  # the sun on it, since
    tried: dict[str, list[datetime]] = field(default_factory=dict)
    asked_in: dict[str, list[datetime]] = field(default_factory=dict)  # in, and not there yet
    opened: dict[str, datetime] = field(default_factory=dict)  # room → curtains opened again
    lived_in: dict[str, datetime] = field(default_factory=dict)  # room → opened for who came

    # -- the weather --------------------------------------------------------------------

    def see(self, sky: Sky | None, now: datetime, params: Mapping[str, Any]) -> None:
        """The weather of this round: once a round, before the rooms."""
        if sky is None:
            return
        self.blind = None if known(sky) else self.blind or now
        self.danger = danger(sky, params)
        rest = timedelta(minutes=float(params.get("rest_minutes", 30)))
        here = {WIND: self.danger in (STORM, WIND), WET: sky.wet}
        self.now = frozenset(kind for kind, there in here.items() if there)
        for kind in self.now:
            if kind not in self.wrong or now - self.wrong[kind] > LULL:
                self.begun[kind] = now
            self.wrong[kind] = now
        if self.danger is not None:
            self.since, self.last = self.since or now, now
        elif self.last is not None:
            if not calm(sky, params):
                self.last = now
            elif now - self.last >= rest:
                self.since = self.last = None

    def sun_on(self, entity_id: str, shines: bool, now: datetime) -> timedelta | None:
        """How long the sun is on this now; None while it is not."""
        before = self.lit.get(entity_id)
        if before is None or before[0] != shines:
            before = self.lit[entity_id] = (shines, now)
        return now - before[1] if shines else None

    def sun_gone(self, entity_id: str, now: datetime) -> timedelta:
        before = self.lit.get(entity_id)
        return timedelta(0) if before is None or before[0] else now - before[1]

    def may_try(self, key: str, now: datetime, most: int, note: bool = True) -> bool:
        """At most so often a day, an hour apart; ``note``: and this is one of them."""
        day = now - timedelta(hours=20)
        times = [at for at in self.tried.get(key, []) if at > day]
        if len(times) >= most or (times and now - times[-1] < APART):
            return False
        if note:
            self.tried[key] = [*times, now]
        return True

    def ask_in(self, entity_id: str, now: datetime) -> bool:
        """In once more, for one that does not come in: every five minutes, and after half an
        hour of that now and then – a broken motor is for people to look at."""
        asked = [at for at in self.asked_in.get(entity_id, []) if now - at < APART]
        if asked and now - asked[-1] < timedelta(minutes=5):
            return True  # the same request still: whoever asked it knows
        if len(asked) >= 6 and now - asked[-1] < timedelta(minutes=30):
            return False
        self.asked_in[entity_id] = [*asked, now]
        return True

    def where(self, entity_id: str, state: State | None, side: bool, now: datetime) -> str | None:
        """How this screen stands, and the last time it was known: on its way for minutes is a
        motor that hangs, so out."""
        found = stands(state, side) if state is not None else None
        if found == MOVING and state is not None and now - state.last_changed >= SETTLED:
            found = OUT
        if found in (IN, OUT):
            self.stood[entity_id] = found
        return found

    def theirs(self, entity_id: str, hand: datetime | None, now: datetime, rest: timedelta) -> bool:
        """Somebody let it out while they saw this wind or rain, less than ``rest`` ago. In a
        storm that does not count, nor for who let it out in a lull before it, or in the rain
        before it blew. Once seen it counts for all of ``rest``, however the gusts come and go."""
        if hand is None or self.danger in (None, STORM):
            return False
        if entity_id not in self.saw or self.saw[entity_id][0] != hand:
            saw = {
                kind
                for kind, since in self.begun.items()
                if since <= hand and hand - self.wrong[kind] <= LULL
            }
            self.saw[entity_id] = (hand, frozenset(saw))
        return now - hand < rest and self.now <= self.saw[entity_id][1]

    # -- what was done ------------------------------------------------------------------

    def done(self, request: ActionRequest, before: State | None, at: datetime) -> None:
        """The gate let this through: what HouseMind lets out or shuts is its own from now."""
        facts, entity_id = request.facts, request.entity_id
        way, area_id = facts.get("way"), request.area_id or ""
        if facts.get("undo"):
            self.hand(entity_id)  # somebody wants it as it was
        elif request.skill == SCREEN and way == OUT:
            self.out[entity_id] = Own(area_id, at)
        elif request.skill == CURTAINS and way == IN:
            position = before.attributes.get("current_position") if before is not None else None
            half = isinstance(position, int | float) and 0 < position < 100
            self.shut[entity_id] = Own(area_id, at, int(position) if half and position else None)
        elif request.skill in (SCREEN, CURTAINS):
            own = self.out.get(entity_id) or self.shut.get(entity_id)
            if own is not None:
                own.back = at
            if request.skill == CURTAINS:
                self.opened[area_id] = at
                if facts.get("variant") == "someone":
                    self.lived_in[area_id] = at

    def hand(self, entity_id: str) -> None:
        """Somebody, or an automation, moved it: theirs now."""
        self.out.pop(entity_id, None)
        self.shut.pop(entity_id, None)

    def own(self, entity_id: str) -> bool:
        return entity_id in self.out or entity_id in self.shut

    def makes_dark(self, area_id: str, came: datetime | None, now: datetime) -> bool:
        """It is dark here because HouseMind shut the curtains, and they open now for whoever
        came in – ``came``, None: just now – so no light yet (E6.6)."""
        if came is not None and now - came >= FOR_WHO_COMES:
            return False
        opened = self.opened.get(area_id)
        return any(own.area_id == area_id for own in self.shut.values()) or (
            opened is not None and now - opened < FOR_WHO_COMES
        )

    # -- over a restart -----------------------------------------------------------------

    def dump(self) -> dict[str, Any]:
        def rows(kept: dict[str, Own]) -> dict[str, Any]:
            return {
                e: {"area": o.area_id, "since": o.since.isoformat(), "position": o.position}
                for e, o in kept.items()
            }

        return {
            "out": rows(self.out),
            "shut": rows(self.shut),
            "weather": self.since.isoformat() if self.since is not None else None,
            "stood": sorted(e for e, how in self.stood.items() if how == OUT),
        }

    def load(self, raw: Any, now: datetime) -> None:
        if not isinstance(raw, dict):
            return
        stood = raw.get("stood")
        self.stood.update({str(e): OUT for e in (stood if isinstance(stood, list) else ())})
        for name, kept in (("out", self.out), ("shut", self.shut)):
            for entity_id, one in (raw.get(name) or {}).items():
                try:
                    since = datetime.fromisoformat(str(one["since"]))
                    position = one.get("position")
                    kept[str(entity_id)] = Own(
                        str(one["area"]), since, None if position is None else int(position)
                    )
                except (AttributeError, KeyError, TypeError, ValueError):
                    continue
        try:
            self.since = datetime.fromisoformat(str(raw.get("weather")))
        except ValueError:
            return
        self.last = now


# -- the weather ------------------------------------------------------------------------------


def known(sky: Sky) -> bool:
    """Somebody measures how hard it blows."""
    return sky.wind is not None or sky.gust is not None


def danger(sky: Sky, params: Mapping[str, Any]) -> str | None:
    """Weather a sunscreen does not stand: a storm, hard wind, or rain."""
    if sky.hardest is not None and sky.hardest >= float(params.get("storm_kmh", 50)):
        return STORM
    if _blows(sky.wind, sky.gust, params, "wind_kmh", "gust_kmh"):
        return WIND
    return WET if sky.wet else None


def calm(sky: Sky, params: Mapping[str, Any]) -> bool:
    """Little enough wind to let it out, and dry."""
    return (
        known(sky)
        and danger(sky, params) is None
        and not _blows(sky.wind, sky.gust, params, "calm_kmh", "calm_gust_kmh")
    )


def on_its_way(sky: Sky, params: Mapping[str, Any]) -> bool:
    """Rain or hard wind within the hour, by the forecast."""
    return sky.soon_wet or _blows(sky.soon_wind, sky.soon_gust, params, "wind_kmh", "gust_kmh")


def _blows(
    wind: float | None, gust: float | None, params: Mapping[str, Any], steady: str, gusts: str
) -> bool:
    start = {"wind_kmh": 29, "gust_kmh": 40, "calm_kmh": 22, "calm_gust_kmh": 32}
    return (wind is not None and wind >= float(params.get(steady, start[steady]))) or (
        gust is not None and gust >= float(params.get(gusts, start[gusts]))
    )


# -- which way is in --------------------------------------------------------------------------


def stands(state: State, closed_is_in: bool) -> str | None:
    """How the screen stands: in, out (also half), on its way, or None: not known. In only when
    everything it says is in: a wrong "in" leaves it out in a storm."""
    if state.state in ("opening", "closing"):
        return MOVING
    if state.state not in ("open", "closed"):
        return None
    position = state.attributes.get("current_position")
    if isinstance(position, int | float) and not isinstance(position, bool):
        left = position if closed_is_in else 100 - position
        if left > 0:
            return IN if left <= HAIR else OUT
    return IN if (state.state == "closed") is closed_is_in else OUT


def goes_out(request: ActionRequest, closed_is_in: bool) -> bool:
    """This order lets the screen out, all the way or a part."""
    service = request.action.partition(".")[2]
    if service == "set_cover_position":
        return bool(request.data.get("position") != (0 if closed_is_in else 100))
    return service == ("open_cover" if closed_is_in else "close_cover")


def refused(
    request: ActionRequest, closed_is_in: bool | None, sky: Sky | None, params: Mapping[str, Any]
) -> str | None:
    """Why the gate does not move this sunscreen now, for whatever HouseMind wants itself, a yes on
    an old question or an idea of AI. A person's own order goes, as at the switch on the wall."""
    if request.layer in (Layer.PERSON, Layer.RESTORE):
        return None
    if request.action.endswith(".stop_cover"):
        return None
    if request.facts.get("undo"):  # "Ongedaan maken" is theirs too, but not into a storm
        storm = sky is not None and danger(sky, params) == STORM
        return "screen_wind" if storm and goes_out(request, closed_is_in is not False) else None
    if closed_is_in is None:
        return "screen_side"
    if not goes_out(request, closed_is_in):
        return None
    if sky is None or not known(sky):
        return "screen_wind_unknown"
    wrong = danger(sky, params)
    if wrong is None:
        return None
    return "screen_wet" if wrong == WET else "screen_wind"


# -- too warm ---------------------------------------------------------------------------------


def too_warm_from(engine: SkillEngine, area_id: str, params: Mapping[str, Any]) -> float:
    """From here it is too warm in this room (E6.7): or a degree under the cooling wish somebody
    set for it, so the shade comes before the airco."""
    own = engine.room_temps.get(area_id)
    if own is not None and own.cool is not None:
        return own.cool.home - 1.0
    table = params.get("warm_from", {})
    role = engine.area_roles.get(area_id, "other")
    return float(table.get(role, table.get("other", 23.0)))


def heat(
    engine: SkillEngine,
    world: WorldState,
    states: dict[str, State],
    area_id: str,
    role: str,
    params: Mapping[str, Any],
) -> float | None:
    """How far this room is over its limit, in degrees; under zero: not too warm. A screen outside
    looks at the warmest room people live in; where nothing measures inside, at the air outside."""
    rooms = [area_id]
    if role in ("outside", "garage") or engine.room_warmth(area_id, states) is None:
        living = params.get("look_in", ())
        rooms = [a for a in engine.model.areas if engine.area_roles.get(a, "other") in living]
    over = [
        warmth - too_warm_from(engine, a, params)
        for a in rooms
        if (warmth := engine.room_warmth(a, states)) is not None
    ]
    if over:
        return max(over)
    if world.sky is None or world.sky.warmth is None or "outside_warm" not in params:
        return None
    return world.sky.warmth - float(params["outside_warm"])


def _sun(
    engine: SkillEngine, world: WorldState, entity: Entity, params: Mapping[str, Any]
) -> timedelta | None:
    """How long the sun is on this window now; None: it is not."""
    shade, sky = engine._shade, world.sky
    assert sky is not None
    shone = shade.lit.get(entity.entity_id, (False, world.now))[0]
    lowest = float(params.get("sun_height", 10)) - (2.0 if shone else 0.0)
    shines = (
        sky.shining
        and sky.height is not None
        and sky.height >= lowest
        and on_side(sky.compass, engine.side(entity), float(params.get("sun_reach", 80)))
    )
    return shade.sun_on(entity.entity_id, shines, world.now)


# -- the sunscreen (E6.5) ---------------------------------------------------------------------


def sunscreens(
    engine: SkillEngine, world: WorldState, states: dict[str, State], area_id: str, role: str
) -> list[ActionRequest]:
    """In at wind, rain, dusk or when it is cool again; out when it is too warm and all is calm."""
    params = engine.params.get(SCREEN)
    if not params or world.sky is None:
        return []
    out: list[ActionRequest] = []
    for entity in engine._entities(area_id, "cover", SCREEN_KIND):
        state, closed_is_in = states.get(entity.entity_id), engine.rolled_up.get(entity.entity_id)
        if state is None or closed_is_in is None or state.state == "unavailable":
            continue
        sun = _sun(engine, world, entity, params)
        where = engine._shade.where(entity.entity_id, state, closed_is_in, world.now)
        own = engine._shade.out.get(entity.entity_id)
        if own is not None and (
            (where == IN and world.now - own.since >= SETTLED)
            or (where is None and own.back is not None)  # it never says how it stands
        ):
            engine._shade.out.pop(entity.entity_id)
            own = None
        if where == MOVING:
            continue
        if where == IN:
            engine._shade.asked_in.pop(entity.entity_id, None)
        over = heat(engine, world, states, area_id, role, params)
        if where != IN and (
            why := _why_in(engine, world, entity, area_id, where, own, over, params)
        ):
            if not engine._shade.ask_in(entity.entity_id, world.now):
                continue
            out.append(
                engine._req(
                    world,
                    Layer.REFLEX,
                    SCREEN,
                    area_id,
                    entity,
                    "cover.close_cover" if closed_is_in else "cover.open_cover",
                    {},
                    way=IN,
                    variant=why,
                    own_end=own is not None,
                )
            )
            continue
        if not _may_go_out(engine, world, sun, over, params):
            continue
        action = "cover.open_cover" if closed_is_in else "cover.close_cover"
        if where == IN and engine._shade.may_try(
            entity.entity_id, world.now, int(params.get("most_a_day", 4))
        ):
            out.append(
                engine._req(world, Layer.PLANNER, SCREEN, area_id, entity, action, {}, way=OUT)
            )
        elif (
            where == OUT and own is None and engine._once_today(f"screen:{entity.entity_id}", world)
        ):
            # Out already, by people: that is what HouseMind would have done (E4.7).
            state_then = "open" if closed_is_in else "closed"
            engine.prefs.done_before(
                SCREEN, area_id, [entity.entity_id], state_then, world.now, world.context_key()
            )
    return out


def _why_in(
    engine: SkillEngine,
    world: WorldState,
    entity: Entity,
    area_id: str,
    where: str | None,
    own: Own | None,
    over: float | None,
    params: Mapping[str, Any],
) -> str | None:
    """Why this screen goes in now, if it does. What nobody can see how it stands (``where`` None)
    is asked in once per spell of bad weather."""
    shade, now, sky = engine._shade, world.now, world.sky
    assert sky is not None
    asked = max(shade.asked_in.get(entity.entity_id, ()), default=None)
    if shade.danger is not None and shade.since is not None:
        if where is None:
            return None if asked is not None and asked >= shade.since else shade.danger
        rest = timedelta(minutes=float(params.get("hand_minutes", 30)))
        hand = engine.hands.get(entity.entity_id)
        if own is None and shade.theirs(entity.entity_id, hand, now, rest):
            return None  # somebody let it out in this weather: half an hour theirs
        return shade.danger
    if where is None and own is None:
        return None
    if world.mode is HouseMode.SLEEP and world.mode_since is not None:
        # The house goes to sleep: every screen in, once – who lets it out after that wants it.
        key, evening = f"screen:{entity.entity_id}", world.mode_since.isoformat()
        first = engine._goodnight_done.get(key) != evening and now - world.mode_since < GOING
        if own is not None or first:
            engine._goodnight_done[key] = evening
            return "night"
    if own is None:
        return None
    gone = timedelta(minutes=float(params.get("sun_gone_minutes", 30)))
    if world.mode is HouseMode.VACATION:
        return "vacation"
    if on_its_way(sky, params):
        return "soon"
    if shade.blind is not None and now - shade.blind >= timedelta(hours=1):
        return "unknown"
    if shade.sun_gone(entity.entity_id, now) >= gone:
        return "sun"
    return "cool" if over is not None and over <= -float(params.get("cooler", 1.0)) else None


def _may_go_out(
    engine: SkillEngine,
    world: WorldState,
    sun: timedelta | None,
    over: float | None,
    params: Mapping[str, Any],
) -> bool:
    sky, shade = world.sky, engine._shade
    if sky is None or sun is None or sun < SUN_FIRST or over is None or over < 0:
        return False
    if world.mode in (HouseMode.SLEEP, HouseMode.VACATION) or shade.since is not None:
        return False
    if sky.warmth is not None and sky.warmth < float(params.get("outside_from", 5)):
        return False  # frost on the cloth, and the sun is welcome
    if sky.hardest is not None and sky.hardest >= float(params.get("gust_kmh", 40)):
        return False  # one source says it blows: its own meter may hang on nought
    return calm(sky, params) and not on_its_way(sky, params)


# -- curtains against the heat (E6.6) ---------------------------------------------------------


def curtains(
    engine: SkillEngine, world: WorldState, states: dict[str, State], area_id: str, role: str
) -> list[ActionRequest]:
    """Shut in a warm, empty room with the sun on it; open again for whoever comes, or when the
    sun or the heat is gone. Only what HouseMind shut itself opens again."""
    params = engine.params.get(CURTAINS)
    if not params or world.sky is None or not engine.fits_room(CURTAINS, role):
        return []
    shade, now = engine._shade, world.now
    covers = engine._entities(area_id, "cover", CURTAIN_KIND)
    suns = {c.entity_id: _sun(engine, world, c, params) for c in covers}
    # Nearly dark: opening them now is for a few minutes, and then the evening shuts them. A
    # dark thunderstorm at noon is no evening.
    low = world.sun is None or world.sun < float(params.get("sun_height", 10))
    learned = engine.prefs.value(EVENING, area_id, "*", "sun_elevation")
    evening_sun = max(float(params.get("evening_sun", 5)), (learned or 0.0) + 1.0)
    evening = (world.outside_dark and low) or _goes_down(world, evening_sun)
    asleep = world.mode is HouseMode.SLEEP
    for cover in covers:
        own, state = shade.shut.get(cover.entity_id), states.get(cover.entity_id)
        if own is None or state is None:
            continue
        opened = state.state == "open" and now - own.since >= SETTLED
        if opened or ((evening or asleep) and _shuts_tonight(engine, world, area_id, role, cover)):
            shade.shut.pop(cover.entity_id)  # theirs, or the evening's: that rule has it now
    over = heat(engine, world, states, area_id, role, params)
    mine = [c for c in covers if c.entity_id in shade.shut]
    if mine:
        return _open_again(engine, world, states, area_id, role, mine, over, params)
    if evening or asleep or world.mode is HouseMode.VACATION or over is None or over < 0:
        return []
    came = shade.lived_in.get(area_id)
    if came is not None and world.mode is not HouseMode.AWAY and now - came < A_DAY:
        return []  # opened for who came in: no motor again and again while people are home
    warmth = world.sky.warmth
    if warmth is not None and warmth < float(params.get("outside_from", 15)):
        return []  # cold outside: the sun may come in
    if not _empty(world, area_id, timedelta(minutes=float(params.get("empty_minutes", 15)))):
        return []
    if world.outside_dark:
        return []  # a dark thunderstorm: there is no sun to keep out
    shut = [
        c
        for c in covers
        if (state := states.get(c.entity_id)) is not None
        and state.state == "open"
        and now - state.last_changed >= APART
        and (sun := suns[c.entity_id]) is not None
        and sun >= SUN_FIRST
        and not (engine.may_hang_outside(c) and (shade.since is not None or not known(world.sky)))
        and not (c.device_class != "curtain" and engine.door_open(area_id, states))
    ]
    if not shut or not shade.may_try(f"room:{area_id}", now, int(params.get("most_a_day", 2))):
        return []
    return [
        engine._req(world, Layer.PLANNER, CURTAINS, area_id, cover, "cover.close_cover", {}, way=IN)
        for cover in shut
    ]


def _shuts_tonight(
    engine: SkillEngine, world: WorldState, area_id: str, role: str, cover: Entity
) -> bool:
    """The evening shuts this one by itself here. Where that rule does nothing, nobody else opens
    or shuts what HouseMind shut against the heat: then it opens it again itself (E6.6)."""
    return engine.fits_room(EVENING, role) and engine.does_itself(
        engine._req(
            world, Layer.PLANNER, EVENING, area_id, cover, "cover.close_cover", {}, dark=True
        )
    )


def _goes_down(world: WorldState, height: float) -> bool:
    """After noon, and the sun lower than this."""
    return world.sun is not None and world.local.hour >= 12 and world.sun < height


def _open_again(
    engine: SkillEngine,
    world: WorldState,
    states: dict[str, State],
    area_id: str,
    role: str,
    mine: list[Entity],
    over: float | None,
    params: Mapping[str, Any],
) -> list[ActionRequest]:
    shade, now = engine._shade, world.now
    gone = timedelta(minutes=float(params.get("sun_gone_minutes", 30)))
    someone = world.occupied(area_id)
    # A bedroom: who lies down there wants it so, also when no sensor sees them any more.
    first = min(shade.shut[c.entity_id].since for c in mine)
    nap = timedelta(hours=float(params.get("nap_hours", 3)))
    stay = role in params.get("stay_shut_in", ()) and (
        someone or _came_since(world, area_id, first, nap)
    )
    # The last hour of daylight, and nobody there: the evening shuts them soon.
    learned = engine.prefs.value(EVENING, area_id, "*", "sun_elevation")
    last_hour = max(float(params.get("sun_height", 10)), (learned or 0.0) + 5.0)
    if not stay and not someone and _goes_down(world, last_hour):
        stay = any(_shuts_tonight(engine, world, area_id, role, c) for c in mine)
    stay = stay or world.mode is HouseMode.SLEEP
    out = []
    for cover in mine:
        if shade.danger in (STORM, WIND) and engine.may_hang_outside(cover):
            why = "wind"
        elif stay or world.outside_dark:
            continue
        elif someone:
            why = "someone"
        elif shade.sun_gone(cover.entity_id, now) >= gone:
            why = "sun"
        elif over is not None and over <= -float(params.get("cooler", 1.0)):
            why = "cool"
        else:
            continue
        state, own = states.get(cover.entity_id), shade.shut[cover.entity_id]
        if state is None or state.state != "closed":
            continue
        half = own.position is not None
        out.append(
            engine._req(
                world,
                Layer.REFLEX,
                CURTAINS,
                area_id,
                cover,
                "cover.set_cover_position" if half else "cover.open_cover",
                {"position": own.position} if half else {},
                way=OUT,
                variant=why,
                own_end=True,
            )
        )
    return out


def _empty(world: WorldState, area_id: str, wait: timedelta) -> bool:
    """Nobody in this room for a while, as a sensor says that can tell – or nobody home."""
    if (view := world.sleep.get(area_id)) is not None and view.asleep:
        return False
    seen = world.occupancy.get(area_id)
    if seen is not None and seen.occupied:
        return False  # whatever the phones say
    if world.mode is HouseMode.AWAY and world.mode_since is not None:
        return world.now - world.mode_since >= wait
    if seen is None or not seen.sensed or seen.occupied:
        return False
    return seen.last_activity is None or world.now - seen.last_activity >= wait


def _came_since(world: WorldState, area_id: str, since: datetime, within: timedelta) -> bool:
    """Somebody came in after ``since`` and was seen not so long ago: they may lie there still."""
    seen = world.occupancy.get(area_id)
    if seen is None or seen.last_activity is None:
        return False
    return seen.last_activity > since and world.now - seen.last_activity < within
