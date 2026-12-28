"""The world view (H3.1): the single source of "what is going on now" for every decision."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from housemind.core.model import Entity, HouseModel, Source, State, StateChange
from housemind.knowledge.area_roles import PASSING_ROLES, SLEEPING_ROLES
from housemind.knowledge.roles import EntityRole, entity_role
from housemind.world.calendar import DayType, day_type, is_dark, time_bucket
from housemind.world.daylight_sense import (
    DAY_SUN,
    STANDARD_LUX,
    DaylightSense,
    lamplight,
    outside_dark,
)
from housemind.world.heads import SLEEP_IN, HeadCount
from housemind.world.house_mode import (
    ARMED_EMPTY,
    HOURS_OF_NOBODY,
    STAYED_AT_MOST,
    HouseMode,
    HouseModeMachine,
    ModeInputs,
    night_by_clock,
)
from housemind.world.occupancy import OFFLINE, AreaOccupancy, OccupancyModel
from housemind.world.shower import shower_sensors
from housemind.world.sky import Sky, SkySensors, look
from housemind.world.sleep import SleepView, SleepWatch
from housemind.world.sun import direction, elevation

if TYPE_CHECKING:
    from housemind.brain.rhythm import Part

# A light sensor on these devices measures the device's own surroundings: a tablet's screen, a
# camera's night vision, a lamp's daylight sensor.
LUX_NOT_ROOM = frozenset({"camera", "light", "media_player", "switch", "climate"})
# A lamp in a bedroom that has been on this long without a break stands on day and night – a
# cupboard's lighting – and is no sign that someone there is awake; nor is a lamp on Altijd aan,
# from the first minute (16-12-2026: after a restart such lamps kept a house up for 12 hours).
ALWAYS_ON = timedelta(hours=12)
# Nobody in the living rooms this long in the evening: everyone has gone to bed – in a hall where
# pets may be, what only a sensor sees is perhaps the pet from then on (E3.36).
GONE_TO_BED = timedelta(minutes=2)
# Movement in a room where pets may be does not wake the house between its usual bedtime and
# half an hour before it usually wakes up – the clock's 23:00 and 06:00 while those are not
# learned (E3.36): then it is perhaps the dog. Before bedtime people are still up.
PET_WAKE_EARLY = timedelta(minutes=30)
PET_WAKE_CLOCK = time(6)
PET_BED_CLOCK = time(23)
# Rooms where people sit still for hours (E3.46): there a motion sensor that sees nothing is no
# proof that nobody is there. The living room always counts; the others while they are in use.
SITTING_ROLES = frozenset({"living", "dining", "office"})
# A television or music that plays is someone (E3.46) – not one that is on day and night.
TV_ON = frozenset({"on", "playing", "paused", "buffering"})
TV_AT_MOST, MUSIC_AT_MOST = timedelta(hours=6), timedelta(hours=3)
WATCHES_LATE = timedelta(hours=2)  # the end of a film, after the usual bedtime
# What a hand does that is no sign of getting up: putting out, closing.
GOING_OFF = frozenset({"off", "closed", "closing", "idle", "standby", "paused"})
# Nobody has a phone at home where people without one live (E3.31): what only a sensor sees in a
# room where pets may be is someone this long after the last sure sign of a person.
PERHAPS_A_CHILD = timedelta(minutes=30)
# A sure sign of a person this long after the last outside door or phone that left: they stayed.
AFTER_LEAVING = timedelta(minutes=5)
# Nothing says anyone left, and yet no sure sign of a person either: for a day perhaps someone.
A_DAY = timedelta(hours=24)
# A phone that says nothing yet, just after Home Assistant started: not at once "no phone".
PHONE_SILENT = timedelta(hours=1)
# A light on a device that senses people or listens is that device's own LED, not a lamp.
SENSING = frozenset({"motion", "presence", "occupancy"})


@dataclass(frozen=True, slots=True)
class WorldState:
    now: datetime
    local: datetime
    mode: HouseMode
    day_type: DayType
    bucket: str
    residents_home: int
    occupancy: dict[str, AreaOccupancy]
    dark: dict[str, bool]
    guests_unconfirmed: bool = False
    # Dark outside – for the covers: a closed shutter keeps a room dark, lamps keep it light,
    # so a room's own light level cannot decide when covers move.
    outside_dark: bool = False
    suggest_vacation: bool = False
    # The height of the sun (degrees) and each room's light level (lux) – what learning when
    # it is dark enough in a room looks at (E4.7). None: not known.
    sun: float | None = None
    lux: dict[str, float | None] = field(default_factory=dict)
    # Since when the house is in this mode (E7.1: lower only after 24 hours away).
    mode_since: datetime | None = None
    # The part of the day from the house's own rhythm (E3.44): night, morning, day or evening,
    # since when and how HouseMind knows it; ``bedtime``: after the usual bedtime, before the
    # morning. Empty: not known (the history, a test) – then the clock decides, as before.
    part: str = ""
    part_since: datetime | None = None
    part_how: str = ""
    bedtime: bool = False
    # Who still sleeps in each bedroom (E6.1, E6.2, design 71.3), and when the house woke up
    # last – the start of its morning. Empty: not known (the history, a test).
    sleep: dict[str, SleepView] = field(default_factory=dict)
    woke: datetime | None = None
    # The bathrooms where someone showers now (E3.37): the fan goes on at once.
    showers: frozenset[str] = frozenset()
    # Perhaps someone Home Assistant cannot follow is still in (E3.36): the rooms with what was
    # taken for the pet, as they are when it is a person. None: nobody it can be. Only for the
    # light: the house mode, the alarm and the warnings go by ``occupancy``.
    perhaps: Mapping[str, AreaOccupancy] | None = None
    # The sky over the house – wind, rain, where the sun stands (E6.5–E6.7). None: a house
    # without sunscreen or curtains, or a day played back, of which nobody knows it.
    sky: Sky | None = None

    def occupied(self, area_id: str | None) -> bool:
        info = self.occupancy.get(area_id) if area_id else None
        return info is not None and info.occupied

    def for_light(self) -> WorldState:
        """This picture for the lamps: is it not sure that everybody left, then who may be there
        gets light like anyone at home (E3.36, E5.1) – better light for the cat than somebody
        in the dark."""
        if self.perhaps is None:
            return self
        away = self.mode is HouseMode.AWAY
        return replace(
            self,
            occupancy={**self.occupancy, **self.perhaps},
            mode=HouseMode.HOME if away else self.mode,
            residents_home=max(1, self.residents_home),
        )

    def context_key(self) -> str:
        """Learning context (B-08): day type × 30-minute slot."""
        return f"{self.day_type.value}|{self.bucket}"


def _really_changed(change: StateChange) -> bool:
    """From one state to another – not a device that came back online or a detail."""
    old = change.old.state if change.old is not None else None
    new = change.new.state if change.new is not None else None
    return old != new and not {old, new} & (OFFLINE | {None})


@dataclass(slots=True)
class World:
    model: HouseModel
    time_zone: str
    country: str | None
    area_roles: dict[str, str]
    pet_areas: set[str] = field(default_factory=set)
    states: dict[str, State] = field(default_factory=dict)
    occupancy: OccupancyModel = field(init=False)
    modes: HouseModeMachine = field(default_factory=HouseModeMachine)
    _living_activity: datetime | None = None
    # When a resident last came home, and how many were home at the last round: in a room where
    # pets may be, someone who just came home is a person, not the dog (E3.36).
    _arrived: datetime | None = None
    _residents_seen: int | None = None
    # The light sensors of each room, found once (S1, also replaying the history, E4.14);
    # cleared when the house changes. None: looked up each time.
    lux_cache: dict[str, list[str]] | None = field(default_factory=dict)
    _deviant_days: set[str] = field(default_factory=set)
    # Where the house is (latitude, longitude): to work out the sun when Home Assistant does
    # not say it – as in its history, which keeps no height of the sun (E4.7).
    location: tuple[float, float] | None = None
    # "The alarm" (brain/security.py): its state counts in the house mode (E9.10).
    alarm_entity: str | None = None
    # When each lamp in a bedroom went on, kept over a restart; a moment 'unavailable' (a radio
    # network that reconnects) is no switching off (E3.46).
    lamps_on_since: dict[str, datetime] = field(default_factory=dict)
    # What a person said where the rules doubted or HouseMind derived it (B-359, E3.13): a
    # light that is (True) or is not (False) a device's status light, and the sensors they
    # confirmed measure light. Read from the house knowledge in memory, never waited for.
    status_leds: dict[str, bool] = field(default_factory=dict)
    light_sensors: set[str] = field(default_factory=set)
    # Light sensors that do not measure their room, as a person or AI said (E3.17): never the
    # room's light. What each light sensor sees of the day, and words for a camera's own
    # "it is dark" (B-508, world/daylight_sense.py).
    lux_skip: set[str] = field(default_factory=set)
    daylight: DaylightSense = field(default_factory=DaylightSense)
    camera_dark_words: tuple[str, ...] = ()
    # What says how hard it blows, whether it rains and whether the sun shines (world/sky.py),
    # set by the runtime for a house with something that keeps the sun out; the weather source
    # the house goes by, and what that expects for the hours to come.
    sky_sensors: SkySensors | None = None
    weather: Callable[[], str | None] = field(default=lambda: None)
    hours_ahead: list[dict[str, Any]] = field(default_factory=list)
    # Words for a device's own light in its name ("LED", "ring", "status"), from every language
    # file (daily_words.status_light).
    status_words: tuple[str, ...] = ()
    # The lights that are a device's status light now – the rules' guess, or what a person
    # said (``index_status_leds``). No lamp: the lighting, the room's light, the bedtime check
    # and the question about a lamp on for long leave them alone (E3.18).
    status_led_ids: set[str] = field(default_factory=set)
    # Every entity's function (E3.11, design 51) and where it came from: "rules", "ai",
    # "behaviour" or "person" (a person said it, or confirmed it). Set by the understanding
    # part after every new picture of the house and every answer; the core only reads it.
    functions: dict[str, str] = field(default_factory=dict)
    function_sources: dict[str, str] = field(default_factory=dict)
    functions_open: set[str] = field(default_factory=set)  # the rules cannot tell (51.4)
    # The part of the day from the learned rhythm (E3.44, ``Rhythm.part``), set by the runtime;
    # None: the clock. ``woke``: when the house woke up last – the start of its morning.
    part_of: Callable[..., Part] | None = None
    # The house's usual wake-up time for a day and its type (the rhythm), set by the runtime;
    # None: not learned, or no rhythm – then the clock's (E3.36).
    wake_at: Callable[[date, DayType], time | None] | None = None
    # This evening's usual bedtime (the rhythm's ``bed_tonight``), set by the runtime (E3.36).
    bed_at: Callable[[datetime, DayType, DayType], datetime | None] | None = None
    # Altijd aan or Altijd uit for a lamp (the standen, E5.31), set by the runtime; None: none.
    kept: Callable[[str], str | None] | None = None
    woke: datetime | None = None
    # A lamp, also a switch or plug that is one (E5.30), set by the runtime; None: lights only.
    is_lamp: Callable[[str], bool] | None = None
    # The doors of the house people leave and come home by (E3.31), set with the openings.
    doors: frozenset[str] = frozenset()
    _door_at: datetime | None = None
    heads: HeadCount = field(default_factory=HeadCount)  # how many people are home (E3.54)
    _phones_left: datetime | None = None  # since when no phone is at home
    # When anyone was last seen, and when surely a person, before HouseMind started again.
    _seen_before: tuple[datetime | None, datetime | None] = (None, None)
    _silent_since: datetime | None = None  # since when no phone says where it is
    # When the last lamp where people sit went out, and whether a hand did it (E3.46).
    _lamps_out_at: datetime | None = None
    _lamps_out_hand: bool = False
    _seen_mode: HouseMode | None = None
    # Who still sleeps in each bedroom (E6.2): its bed words come from every language file.
    sleep_watch: SleepWatch = field(default_factory=SleepWatch)

    def __post_init__(self) -> None:
        self.occupancy = OccupancyModel(self.model, self.pet_areas)

    def index_sleep(self) -> None:
        """Which sign each bedroom has of someone sleeping – after the zones are sorted; and
        which humidity sensors tell a shower in a bathroom (E3.37)."""
        self.sleep_watch.index(
            self.model,
            self.occupancy.zones,
            [a for a in self.model.areas if self.area_roles.get(a) in SLEEPING_ROLES],
            {a: s.presence_ids for a, s in self.occupancy.areas.items()},
            self.occupancy.ignored,
        )
        bathrooms = [a for a in self.model.areas if self.area_roles.get(a) == "bathroom"]
        self.occupancy.showers.index(
            shower_sensors(self.model, bathrooms, self.occupancy.excluded | self.occupancy.ignored)
        )

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.time_zone)

    def load_states(self, states: dict[str, State]) -> None:
        self.states = dict(states)

    @property
    def stirred_at(self) -> datetime | None:
        """When someone was last up and about outside the bedrooms."""
        return self._living_activity

    def prime(self, now: datetime) -> None:
        """Who is where from what the sensors see now – after the states and the zones are
        read, at the start and after the house was read again."""
        self.occupancy.prime(self.states, now)

    def on_change(self, change: StateChange, now: datetime) -> None:
        if change.new is not None:
            self.states[change.entity_id] = change.new
        else:
            self.states.pop(change.entity_id, None)
        self.occupancy.update(change, now)
        if change.entity_id in self.doors and _really_changed(change):
            self._door_at = now
        self._evening_lamp(change, now)
        area = self.occupancy.area_for(change.entity_id)  # a zone: its own room
        if (
            area is not None
            and self.indoors(area.id)
            and (self.area_roles.get(area.id) not in SLEEPING_ROLES)
        ):
            entity = self.model.entities.get(change.entity_id)
            # The dog in the hall at five in the morning wakes no one, nor does it keep the
            # house up in the evening (E3.36).
            perhaps_pet = self._perhaps_pet(area.id, now)
            switched_on = (
                change.new is not None
                and change.new.state == "on"
                and change.old is not None
                and change.old.state == "off"
            )
            if entity and self._hand(entity, change):
                self._living_activity = now  # a button, the television, a cover (E3.46)
            elif (
                entity
                and entity.entity_id not in self.occupancy.ignored
                and switched_on
                and (
                    # A lamp someone switched on – not HouseMind's own night light or an
                    # automation, which must not wake the house at 05:00.
                    (entity.domain == "light" and change.source in (Source.PERSON, Source.PHYSICAL))
                    or (
                        entity.domain == "binary_sensor"
                        and entity.device_class in ("motion", "presence", "occupancy")
                        and not self.occupancy.robot_driving(now)  # the robot wakes no one
                        and not perhaps_pet
                    )
                )
            ):
                self._living_activity = now

    def _hand(self, entity: Entity, change: StateChange) -> bool:
        """Someone up and about in a living room, by what they do there (E3.46): a button
        pressed, a television put on, a lamp behind a switch, or in the app a cover, a player
        or a fan. A lamp and what a sensor sees have their own rules."""
        if change.old is None or change.new is None or entity.domain == "light":
            return False
        if entity.domain == "event":
            pressed = entity.device_class == "button" and change.new.state != change.old.state
            return pressed and change.new.state not in OFFLINE and change.old.state not in OFFLINE
        if not _really_changed(change) or change.new.state in GOING_OFF:
            return False
        if entity.domain == "media_player" and entity.device_class == "tv":
            return change.old.state not in TV_ON and change.source is not Source.HOUSEMIND
        if entity.domain == "switch":
            lamp = self.is_lamp is not None and self.is_lamp(entity.entity_id)
            return lamp and change.source in (Source.PERSON, Source.PHYSICAL)
        return change.source is Source.PERSON and entity.domain in (
            "cover",
            "media_player",
            "fan",
            "climate",
        )

    def _perhaps_pet(self, area_id: str, now: datetime) -> bool:
        """Whether what a sensor sees here now is perhaps only the pet (E3.36): while the house
        sleeps, between the usual bedtime and the morning; awake, in a hall from the evening
        on – then the dog no longer keeps the house up."""
        if self.modes.mode is HouseMode.SLEEP:
            quiet = not self._pets_may_wake(now)
        else:
            evening, gone = self._evening(now)
            quiet = self.occupancy.pets_quiet(area_id, evening=evening, gone_to_bed=gone)
        return quiet and self.occupancy.pets_only(area_id, now, True, self._arrived, self._indoor())

    def _evening(self, now: datetime) -> tuple[bool, bool]:
        """Before the house sleeps (E3.36): whether it may go to sleep now – at home and awake,
        at the time of night it may fall asleep – and whether everyone has left the living rooms
        for a little while: gone to bed."""
        local = now.astimezone(self.tz)
        if self.modes.mode is not HouseMode.HOME or not night_by_clock(local):
            return False, False
        living = self._living_activity
        return True, living is None or now - living >= GONE_TO_BED

    def _pets_may_wake(self, now: datetime) -> bool:
        """Whether movement in a room where pets may be wakes the house now (E3.36): not between
        the usual bedtime and half an hour before the house usually wakes up – then it is
        perhaps the dog. Before bedtime people are still up; in the morning they get up – also
        where every room downstairs has pets."""
        local = now.astimezone(self.tz)
        day = local.date()
        today, tomorrow = self._day_type(day), self._day_type(day + timedelta(days=1))
        usual = self.wake_at(day, today) if self.wake_at else None
        morning = datetime.combine(day, usual or PET_WAKE_CLOCK, tzinfo=local.tzinfo)
        bed = self.bed_at(local, today, tomorrow) if self.bed_at else None
        if bed is None:  # the clock's: this evening, or last evening after midnight
            on = day if local.hour >= 12 else day - timedelta(days=1)
            bed = datetime.combine(on, PET_BED_CLOCK, tzinfo=local.tzinfo)
        if local.hour >= 12:
            return local < bed
        return not (bed <= local < morning - PET_WAKE_EARLY)

    def _indoor(self) -> frozenset[str]:
        """The rooms where people live (``indoors``)."""
        return frozenset(a for a in self.model.areas if self.indoors(a))

    def indoors(self, area_id: str | None) -> bool:
        """A room where people live: not the garden, the driveway or the garage. Someone
        there (a cat on camera, the postman) is no one in the house."""
        return area_id is not None and self.area_roles.get(area_id) not in ("outside", "garage")

    def _under_roof(self) -> frozenset[str]:
        """The rooms where who is seen is home (E3.54): also the garage, never outside."""
        return frozenset(a for a in self.model.areas if self.area_roles.get(a) != "outside")

    def _role_of(self, entity_id: str) -> str | None:
        area = self.model.area_of(entity_id)
        return self.area_roles.get(area.id) if area is not None else None

    def residents_home(self) -> int:
        return sum(
            1 for e, s in self.states.items() if e.startswith("person.") and s.state == "home"
        )

    def _followed(self, now: datetime) -> bool:
        """Can Home Assistant tell of anyone whether they are home (E3.31)? A person without a
        phone or another tracker is always "unknown"; one whose phone is silent just now is
        not, for a while."""
        people = [s for e, s in self.states.items() if e.startswith("person.")]
        if any(s.state not in OFFLINE for s in people):
            self._silent_since = None
            return True
        phones = (p for s in people for p in s.attributes.get("device_trackers") or ())
        if not any(phone in self.states for phone in phones):
            return False
        self._silent_since = self._silent_since or now
        return now - self._silent_since < PHONE_SILENT

    def _someone_unfollowed(self) -> bool:
        """Is there a resident of whom Home Assistant cannot tell whether they are home – no
        phone, or one that says nothing (E3.31)? One phone that can be followed says nothing of
        the others: a child asleep is not away because a parent's phone left."""
        return any(
            s.state in OFFLINE
            for e, s in self.states.items()
            if e.startswith("person.")
            and (p := self.model.entities.get(e)) is not None
            and not (p.hidden or p.disabled)
        )

    def _at_home(self, residents: int) -> int:
        """How many residents are home: by their phones, or at least one where people without a
        phone live and the house is not empty (E3.31)."""
        modes = self.modes
        if residents or modes.mode in (HouseMode.AWAY, HouseMode.VACATION):
            return residents
        return int(not modes.followed or (modes.phoneless and modes.without_phone_in))

    def _nobody_home(self, residents: int, now: datetime) -> bool:
        """Nobody is home, so what only a sensor sees where pets may be is the pet (E3.36).
        Where people without a phone live, no phone at home says nothing: a child in the living
        room is someone, until a while after the last sure sign of a person (E3.31)."""
        if residents:
            return False
        modes = self.modes
        if modes.mode in (HouseMode.AWAY, HouseMode.VACATION) or not modes.without_phone:
            return True
        _, person = self._last_seen()
        last = max((at for at in (person, self._phones_left) if at is not None), default=None)
        most = PERHAPS_A_CHILD if modes.followed else HOURS_OF_NOBODY
        if self._shut_in(person):
            most = STAYED_AT_MOST
        return last is not None and not self._playing(now) and now - last >= most

    def _left_at(self) -> datetime | None:
        """When someone may have left last: an outside door moved, or the last phone went."""
        left = self._phones_left if self.modes.followed else None
        return max((at for at in (left, self._door_at) if at is not None), default=None)

    def _shut_in(self, person: datetime | None) -> bool:
        """No outside door moved and no phone left since the last sure sign of a person: then
        whoever gave it is still in, however long only the pet or they themselves are seen."""
        left = self._left_at()
        states = [self.states.get(door) for door in self.doors]
        if any(s is None or s.state in OFFLINE for s in states):
            return False  # a door whose sensor is silent may have opened (B-594)
        if not self.doors or left is None:
            return bool(self.doors) and not self.modes.followed
        return person is not None and person >= left + AFTER_LEAVING

    def _perhaps_someone(self, nobody: bool, now: datetime) -> bool:
        """Nobody is home as far as HouseMind knows, but someone Home Assistant cannot follow may
        still be in (E3.36): a few hours after the last who may have left or the last sure sign;
        half a day when no outside door moved since that sign, for then they are still in; a day
        where nothing can say that they left. Not when people said it themselves – on
        vacation, away by hand, the alarm on for an empty house."""
        modes = self.modes
        if not nobody or not modes.maybe_someone:
            return False
        if modes.mode in (HouseMode.SLEEP, HouseMode.VACATION) or modes.said_empty:
            return False
        alarm = self.states.get(self.alarm_entity) if self.alarm_entity else None
        if alarm is not None and alarm.state in ARMED_EMPTY:
            return False
        _, person = self._last_seen()
        left = self._left_at()
        known = [at for at in (person, left or self._phones_left) if at is not None]
        most = STAYED_AT_MOST if self._shut_in(person) else HOURS_OF_NOBODY
        return bool(known) and now - max(known) < (most if left else A_DAY)

    def _last_seen(self) -> tuple[datetime | None, datetime | None]:
        """When anyone was last seen in the rooms where people live, and when surely a person."""
        found = [self.occupancy.seen_in(a) for a in self.model.areas if self.indoors(a)]
        found.append(self._seen_before)
        return (
            max((seen for seen, _ in found if seen is not None), default=None),
            max((sure for _, sure in found if sure is not None), default=None),
        )

    def who_left(self) -> dict[str, datetime]:
        """What says who may still be in, where Home Assistant cannot follow everyone (E3.36): the
        last outside door, the last phone that left, and the last sure sign of a person. Kept
        over a restart, or an update would switch the lamps on for the cat (B-592). With it, when
        someone put the last lamp of the evening out: they went to bed (E3.46)."""
        out = self._lamps_out_at if self._lamps_out_hand else None
        found = {"lamps_out": out} if out is not None else {}
        if self.modes.maybe_someone:
            seen, person = self._last_seen()
            signs = (self._door_at, self._phones_left, seen, person)
            found |= {
                key: at
                for key, at in zip(("door", "phones", "seen", "sure"), signs, strict=True)
                if at is not None
            }
        return found

    def restore_who_left(self, kept: dict[str, datetime]) -> None:
        self._door_at, self._phones_left = kept.get("door"), kept.get("phones")
        self._seen_before = (kept.get("seen"), kept.get("sure"))
        self._lamps_out_at = kept.get("lamps_out")
        self._lamps_out_hand = self._lamps_out_at is not None

    def _sitting_rooms(self) -> list[str]:
        """The rooms where people sit in the evening; in a house without a room called so,
        every room where people live but do not sleep or walk through."""
        rooms = [a for a in self.model.areas if self.area_roles.get(a) in SITTING_ROLES]
        if any(self.area_roles.get(a) == "living" for a in rooms):
            return rooms
        brief = SLEEPING_ROLES | PASSING_ROLES | {"toilet", "bathroom", "utility"}
        return [
            a for a in self.model.areas if self.indoors(a) and self.area_roles.get(a) not in brief
        ]

    def _evening_things(self, kind: str) -> list[str]:
        """The lamps of the rooms where people sit, and the players of the living rooms – found
        once, until the house changes."""
        key = f"\0evening:{kind}"
        if self.lux_cache is not None and key in self.lux_cache:
            return self.lux_cache[key]
        found: list[str] = []
        if kind == "lamps":
            for area_id in self._sitting_rooms():
                found += [
                    e.entity_id
                    for e in self.model.in_area(area_id)
                    if (e.domain == "light" or (self.is_lamp is not None and e.domain == "switch"))
                    and entity_role(e) is EntityRole.MAIN
                    and e.entity_id not in self.model.groups
                    and not e.hidden
                ]
        else:
            for e in self.model.entities.values():
                if e.domain != "media_player" or e.entity_id in self.model.groups or e.hidden:
                    continue
                area = self.model.area_of(e.entity_id)
                role = self.area_roles.get(area.id) if area is not None else None
                here = area is not None and self.indoors(area.id) and role not in SLEEPING_ROLES
                if here or (area is None and e.device_class == "tv"):
                    found.append(e.entity_id)
        if self.lux_cache is not None:
            self.lux_cache[key] = found
        return found

    def _lamp_burns(self, entity_id: str) -> bool | None:
        """Is this lamp on? None: no lamp that says something about the evening."""
        if entity_id in self.status_led_ids or (state := self.states.get(entity_id)) is None:
            return None
        if state.state not in ("on", "off"):
            return None
        if self.kept is not None and self.kept(entity_id) is not None:
            return None  # Altijd aan or Altijd uit: nobody's evening
        if entity_id.startswith("switch.") and not (self.is_lamp and self.is_lamp(entity_id)):
            return None
        return state.state == "on"

    def _still_evening(self, now: datetime) -> bool:
        """From 21:00 until two hours after the usual bedtime – or 23:00 while that is not
        learned: a television that has been on since the afternoon is still someone who watches
        it (E3.46)."""
        local = now.astimezone(self.tz)
        if not night_by_clock(local):
            return False
        day = local.date()
        today, tomorrow = self._day_type(day), self._day_type(day + timedelta(days=1))
        bed = self.bed_at(local, today, tomorrow) if self.bed_at else None
        if bed is None:
            on = day if local.hour >= 12 else day - timedelta(days=1)
            bed = datetime.combine(on, PET_BED_CLOCK, tzinfo=local.tzinfo)
        return local < bed + WATCHES_LATE

    def _playing(self, now: datetime) -> bool:
        """A television or music on in a living room without a sensor that sees who sits there:
        someone is up (E3.46) – unless it has been on for so long that it always is."""
        for entity_id in self._evening_things("players"):
            state = self.states.get(entity_id)
            entity = self.model.entities.get(entity_id)
            if state is None or entity is None:
                continue
            tv = entity.device_class == "tv"
            if state.state not in (TV_ON if tv else ("playing",)):
                continue
            on_for = now - state.last_changed
            if on_for >= (TV_AT_MOST if tv else MUSIC_AT_MOST):
                if not tv or on_for >= ALWAYS_ON or not self._still_evening(now):
                    continue
            area = self.model.area_of(entity_id)
            if area is None or not self.occupancy.watched(area.id):
                return True
        return False

    def _sees_still(self) -> bool:
        """Whether nobody seen in the living rooms means nobody there (E3.46): a sensor that
        sees who sits still in every living room, and in a study or dining room whose light is
        on. A motion sensor does not: on the sofa nobody moves."""
        rooms = self._sitting_rooms()
        if not rooms:
            return False
        always = [a for a in rooms if self.area_roles.get(a) == "living"] or rooms
        if not all(self.occupancy.watched(a) for a in always):
            return False
        lamps = self._evening_things("lamps")
        lit = {self.model.area_of(e) for e in lamps if self._lamp_burns(e)}
        return all(self.occupancy.watched(a.id) for a in lit if a is not None)

    def _evening_lamp(self, change: StateChange, now: datetime) -> None:
        """A lamp where people sit really goes on or out – not one that comes back online after
        Home Assistant started again – and whose hand it was (E3.46)."""
        if change.entity_id.partition(".")[0] not in ("light", "switch"):
            return
        if not _really_changed(change) or change.entity_id not in self._evening_things("lamps"):
            return
        burns = self._lamp_burns(change.entity_id)
        if burns is None:
            return
        self._lamps_out_at = None if burns else now
        self._lamps_out_hand = not burns and change.source in (Source.PERSON, Source.PHYSICAL)

    def _lamps_out(self) -> datetime | None:
        """Since when every lamp where people sit is out; None while one is on, or without."""
        if self._lamps_out_at is None:
            return None
        if any(self._lamp_burns(e) for e in self._evening_things("lamps")):
            return None
        return self._lamps_out_at

    def people_shown(self, now: datetime) -> tuple[int, bool]:
        """How many people are home, as the screen, Vesta and an AI say it (E3.54): the residents
        Home Assistant has at home, or more when the sensors saw more people at once and nobody
        can have left since – then "at least" (True). Only shown, never used to decide."""
        home = self.residents_home()
        assumed = self._at_home(home)
        if assumed == 0:
            return 0, False
        seen = self.heads.most(now)
        if home == 0:
            return max(assumed, seen), True  # no phone says how many
        return (seen, True) if seen > home else (home, False)

    def _count_heads(self, now: datetime) -> None:
        """Every round: who is seen now, and whether somebody may have left (world/heads.py)."""
        home = self.residents_home()
        self.occupancy.counters.look(self.states, now)
        if self._at_home(home) == 0:
            self.heads.clear()
            return
        rooms = self._under_roof()
        surely = self.occupancy.people_apart(now, rooms, pets=False)
        perhaps = self.occupancy.people_apart(now, rooms)
        asleep = self.modes.mode is HouseMode.SLEEP
        self.heads.look(
            now,
            max(surely, home),
            perhaps,
            home,
            self._door_at,
            watched=bool(self.doors),
            moving=self.occupancy.people_apart(now, rooms, least=0.0),
            abed=asleep or (self.woke is not None and now - self.woke < SLEEP_IN),
        )

    def _area_lux(self, area_id: str) -> float | None:
        """The light in a room from what measures the room: also sensors that take their
        room from their device (most do), the first that has a value; never a tablet's, a
        camera's or a lamp's own light sensor."""
        if self.lux_cache is not None:
            if area_id not in self.lux_cache:
                self.lux_cache[area_id] = self._lux_sensors(area_id)
            for entity_id in self.lux_cache[area_id]:
                state = self.states.get(entity_id)
                if state is None:
                    continue  # not seen yet: the next one may say it
                try:
                    return float(state.state)
                except ValueError:
                    continue
            return None
        for entity in self.model.in_area(area_id):
            if not self._measures_light(entity) or self._on_a_device_that_acts(entity):
                continue
            state = self.states.get(entity.entity_id)
            if state is None:
                continue
            try:
                return float(state.state)
            except ValueError:
                continue
        return None

    def _lux_sensor(self, area_id: str) -> str | None:
        """The light sensor whose value is the room's light now."""
        if self.lux_cache is None:
            found = self._lux_sensors(area_id)
        else:
            if area_id not in self.lux_cache:
                self.lux_cache[area_id] = self._lux_sensors(area_id)
            found = self.lux_cache[area_id]
        for entity_id in found:
            state = self.states.get(entity_id)
            try:
                if state is not None:
                    float(state.state)
                    return entity_id
            except ValueError:
                continue
        return None

    def day_blind(self) -> set[str]:
        """The light sensors that see nothing of the day (B-508): in their rooms the light
        outside decides."""
        found = set()
        for area_id in self.model.areas:
            sensor = self._lux_sensor(area_id)
            if sensor and self.daylight.line(sensor, self.area_roles.get(area_id)) is None:
                found.add(sensor)
        return found

    def _outside_now(self, sun: float | None) -> bool | None:
        """Dark enough for light indoors by the light outside (B-508): the sun, the weather in
        Home Assistant and the cameras outside that say it is dark."""
        found = self._outside_sources()
        weather = [s.state for e in found["weather"] if (s := self.states.get(e)) is not None]
        cameras = [
            s.state == "on"
            for e in found["dark"]
            if (s := self.states.get(e)) is not None and s.state in ("on", "off")
        ]
        return outside_dark(sun, weather, cameras)

    def _outside_sources(self) -> dict[str, list[str]]:
        """The weather entities and the cameras' own "it is dark" outside, found once until the
        house changes – not every room, every round, through every entity (B-508)."""
        key = "\0outside"
        if self.lux_cache is not None and f"{key}:weather" in self.lux_cache:
            return {k: self.lux_cache[f"{key}:{k}"] for k in ("weather", "dark")}
        words = [f" {' '.join(w.split())} " for w in self.camera_dark_words]
        weather, dark = [], []
        for entity in self.model.entities.values():
            if entity.domain == "weather":
                weather.append(entity.entity_id)
            elif entity.domain == "binary_sensor" and words:
                low = f"{entity.name} {entity.entity_id}".lower()
                text = " " + " ".join(re.findall(r"[a-z0-9]+", low)) + " "
                if any(w in text for w in words) and self._role_of(entity.entity_id) == "outside":
                    dark.append(entity.entity_id)
        if self.lux_cache is not None:
            self.lux_cache[f"{key}:weather"], self.lux_cache[f"{key}:dark"] = weather, dark
        return {"weather": weather, "dark": dark}

    def _lux_sensors(self, area_id: str) -> list[str]:
        return [
            entity.entity_id
            for entity in self.model.in_area(area_id)
            if self._measures_light(entity) and not self._on_a_device_that_acts(entity)
        ]

    def _bedroom_awake(self, now: datetime) -> bool:
        """A lamp on in a bedroom that says someone there is awake (E3.46). Not a sensor's or a
        speaker's own LED, not a setting, and not a lamp that has been on for more than twelve
        hours: these kept a house from ever going to sleep."""
        awake = False
        for entity_id, state in self.states.items():
            if not entity_id.startswith("light.") or entity_id in self.model.groups:
                continue
            entity = self.model.entities.get(entity_id)
            if entity is None or self._role_of(entity_id) not in SLEEPING_ROLES:
                continue
            if entity_role(entity) is not EntityRole.MAIN or entity_id in self.status_led_ids:
                continue
            if self.kept is not None and self.kept(entity_id) == "on":
                continue  # on Altijd aan: on day and night, nobody's sign of being awake
            if state.state == "off":
                self.lamps_on_since.pop(entity_id, None)
            elif state.state == "on":
                since = self.lamps_on_since.setdefault(entity_id, state.last_changed)
                awake = awake or now - since < ALWAYS_ON
        return awake

    def _measures_light(self, entity: Entity) -> bool:
        """A light sensor: of that class, or one a person confirmed follows the daylight – not
        one a person or AI said measures something else (E3.17)."""
        if entity.domain != "sensor" or entity.hidden or entity.entity_category:
            return False
        if entity.entity_id in self.lux_skip:
            return False
        return entity.device_class == "illuminance" or entity.entity_id in self.light_sensors

    def _status_led(self, entity: Entity) -> bool:
        """A presence sensor's LED or a voice assistant's ring: HA shows it as a light. Where
        a person said what it is (B-359), that holds; until then the rules' guess."""
        decided = self.status_leds.get(entity.entity_id)
        if decided is not None:
            return decided
        return self._on_a_sensing_device(entity) and self._named_status_light(entity)

    def _named_status_light(self, entity: Entity) -> bool:
        """Its name says it is a device's own light: "LED", "LED Ring", "Status LED" – not a
        lamp that also senses, which carries the device's name."""
        text = " ".join(re.findall(r"[a-z0-9]+", entity.name.lower()))
        return any(f" {word} " in f" {text} " for word in self.status_words)

    def lamps_in(self, area_id: str) -> list[str]:
        """The lamps of a room, also those behind a switch or plug (E5.33)."""
        return [
            e.entity_id
            for e in self.model.in_area(area_id)
            if e.domain == "light" or (self.is_lamp is not None and self.is_lamp(e.entity_id))
        ]

    def index_status_leds(self) -> None:
        """Which lights are a device's status light, again after the house or what a person
        said changed (E3.18)."""
        self.status_led_ids = {
            entity.entity_id
            for entity in self.model.entities.values()
            if entity.domain == "light"
            and entity.entity_id not in self.model.groups
            and self._status_led(entity)
        }

    def status_led_doubts(self) -> dict[str, bool]:
        """Lights on a device that senses (a presence or motion sensor, a voice assistant)
        while Home Assistant shows them as a lamp of their own, not as a setting: the rules are
        unsure (design 50.2, B-359). Their guess: a status light when its name says so."""
        return {
            entity.entity_id: self._named_status_light(entity)
            for entity in self.model.entities.values()
            if entity.domain == "light"
            and entity.entity_id not in self.model.groups
            and not (entity.hidden or entity.disabled)
            and entity_role(entity) is EntityRole.MAIN
            and self._on_a_sensing_device(entity)
        }

    def _on_a_sensing_device(self, entity: Entity) -> bool:
        if entity.device_id is None:
            return False
        return any(
            other.domain == "assist_satellite"
            or (other.domain == "binary_sensor" and other.device_class in SENSING)
            for other in self.model.on_device(entity.device_id)
        )

    def _on_a_device_that_acts(self, entity: Entity) -> bool:
        if entity.device_id is None:
            return False
        return any(other.domain in LUX_NOT_ROOM for other in self.model.on_device(entity.device_id))

    def _sun_elevation(self, now: datetime) -> float | None:
        sun = self.states.get("sun.sun")
        value = sun.attributes.get("elevation") if sun is not None else None
        if isinstance(value, int | float):
            return float(value)
        if self.location is not None:
            return elevation(*self.location, now)
        return None

    def sun_at(self, when: datetime) -> float | None:
        """The sun's height at another moment, from the place of the house (B-508)."""
        return elevation(*self.location, when) if self.location is not None else None

    def outside_dark_at(self, when: datetime) -> tuple[bool, float | None]:
        """Whether it is dark outside at another moment, and the sun's height then (E17.6):
        from the place of the house, else the season's guess. Not Home Assistant's sun, which
        only knows now."""
        if self.location is not None:
            sun = elevation(*self.location, when)
            return is_dark(sun, None, lux_threshold=20.0), sun
        return self._fallback_dark(when.astimezone(self.tz)), None

    def _fallback_dark(self, local: datetime) -> bool:
        # Without sun or light sensors: a conservative season-aware guess.
        month = local.month
        dusk = (
            17
            if month in (11, 12, 1)
            else 18
            if month in (2, 10)
            else 20
            if month in (3, 9)
            else 21
        )
        dawn = 8 if month in (11, 12, 1) else 7 if month in (2, 10) else 6
        return local.hour >= dusk or local.hour < dawn

    def snapshot(self, now: datetime) -> WorldState:
        """The picture of now for the brain's round: it also moves the house mode on (who is
        active, the house going to sleep or waking up). Only the brain's round calls it."""
        return self._picture(now, update=True)

    def look(self, now: datetime) -> WorldState:
        """The same picture, only looking (design 70.1): the house mode, the activity in the
        living areas and the morning stay as they are, so a screen – 'Wat ik nu zou doen', Test
        het huis – may look as often as it likes. Who is in a room still fades with the time."""
        return self._picture(now, update=False)

    def _picture(self, now: datetime, update: bool) -> WorldState:
        local = now.astimezone(self.tz)
        residents = self.residents_home()
        if update:
            if self._residents_seen is not None and residents > self._residents_seen:
                self._arrived = now  # someone came home
            self._residents_seen = residents
            self._phones_left = None if residents else self._phones_left or now
            self.modes.followed = self._followed(now)
            self.modes.unfollowed = self._someone_unfollowed()
        nobody = self._nobody_home(residents, now)
        # A room where pets may be counts its sensors much less while the house sleeps – not
        # at a time of the clock: someone up late in the living room is someone (E3.36).
        asleep = self.modes.mode is HouseMode.SLEEP
        indoors = self._indoor()
        # In a hall from the evening on as well: the dog no longer keeps the house up (E3.36).
        evening, gone = self._evening(now)
        perhaps: dict[str, AreaOccupancy] | None = (
            {} if self._perhaps_someone(nobody, now) else None
        )
        occupancy = self.occupancy.evaluate(
            now,
            asleep=asleep,
            nobody_home=nobody,
            arrived=self._arrived,
            indoors=indoors,
            evening=evening,
            gone_to_bed=gone,
            perhaps=perhaps,
        )
        if update:
            self._move_mode(now, local, residents, occupancy)
            if asleep and self.modes.mode is not HouseMode.SLEEP:  # woke up just now
                evening, gone = self._evening(now)
                occupancy = self.occupancy.evaluate(
                    now,
                    nobody_home=nobody,
                    arrived=self._arrived,
                    indoors=indoors,
                    evening=evening,
                    gone_to_bed=gone,
                )
        sun = self._sun_elevation(now)
        dark = {}
        light: dict[str, float | None] = {}
        outside_now: bool | None = None
        outside_seen = False  # worked out once a picture, also when it says nothing
        for area_id in self.model.areas:
            lux = self._area_lux(area_id)
            sensor = self._lux_sensor(area_id) if lux is not None else None
            role = self.area_roles.get(area_id)
            if sensor is not None and lux is not None and update and (sun or -90.0) >= DAY_SUN:
                # Only by day does a look count, so only then are the room's lamps looked up.
                lit = lamplight(self.states, sensor, self.lamps_in(area_id))
                self.daylight.see(sensor, lux, sun, lit, local.date())
            # What a light sensor sees of the day decides how far it is believed (B-508).
            line = self.daylight.line(sensor, role) if sensor is not None else STANDARD_LUX
            if lux is not None and line is None:
                lux = None  # it sees nothing of the day: the light outside decides
            light[area_id] = lux
            if lux is not None:
                dark[area_id] = lux < (line or STANDARD_LUX)
                continue
            if not outside_seen:
                outside_now, outside_seen = self._outside_now(sun), True
            if outside_now is not None:
                dark[area_id] = outside_now
            else:
                dark[area_id] = self._fallback_dark(local)
        outdoor = [
            lux
            for area_id in self.model.areas
            if self.area_roles.get(area_id) == "outside" and (lux := light[area_id]) is not None
        ]
        outside_dark = (
            is_dark(sun, max(outdoor) if outdoor else None, lux_threshold=20.0)
            if (sun is not None or outdoor)
            else self._fallback_dark(local)
        )
        dtype = self._day_type(local.date())
        part = self.part_now(now)
        if update:
            sleeping = self.modes.mode is HouseMode.SLEEP or (
                part.kind == "night" or part.bedtime if part else local.hour < 5
            )
            self.sleep_watch.update(self.states, now, local, sleeping)
            self._count_heads(now)
        sleep = {
            area_id: view
            for area_id in self.sleep_watch.signals
            if (view := self.sleep_watch.view(area_id, local)) is not None
        }
        return WorldState(
            now=now,
            local=local,
            mode=self.modes.mode,
            day_type=dtype,
            bucket=time_bucket(local),
            residents_home=self._at_home(residents),
            occupancy=occupancy,
            dark=dark,
            outside_dark=outside_dark,
            guests_unconfirmed=self.modes.guests_unconfirmed,
            suggest_vacation=self.modes.suggest_vacation,
            sun=sun,
            lux=light,
            mode_since=self.modes.since,
            part=part.kind if part else "",
            part_since=part.since if part else None,
            part_how=part.how if part else "",
            bedtime=part.bedtime if part else False,
            sleep=sleep,
            woke=self.woke,
            showers=self.occupancy.showers.rooms(now),
            perhaps=perhaps,
            sky=self.sky(now, sun),
        )

    def sky(self, now: datetime, height: float | None = None) -> Sky | None:
        """What it is like outside now (E6.7), for a house that has something to do with it."""
        if self.sky_sensors is None:
            return None
        if height is None:
            height = self._sun_elevation(now)
        sun = self.states.get("sun.sun")
        compass = sun.attributes.get("azimuth") if sun is not None else None
        if not isinstance(compass, int | float):
            compass = direction(*self.location, now) if self.location is not None else None
        return look(
            self.states, self.sky_sensors, self.weather(), height, compass, self.hours_ahead, now
        )

    def _move_mode(
        self, now: datetime, local: datetime, residents: int, occupancy: dict[str, AreaOccupancy]
    ) -> None:
        # Someone sitting on the sofa (a presence sensor that stays on) is activity too: the
        # house does not go to sleep while a living area is occupied. Not in a hall (E3.47):
        # there coming in counts (on_change), staying does not – a hall's sensor
        # may say "someone" for hours on many nights, and the house would never sleep.
        if any(
            info.occupied
            and self.indoors(area_id)
            and self.area_roles.get(area_id) not in SLEEPING_ROLES | PASSING_ROLES
            for area_id, info in occupancy.items()
        ):
            self._living_activity = now
        bedroom_lights_on = self._bedroom_awake(now)
        alarm = self.states.get(self.alarm_entity) if self.alarm_entity else None
        seen, person = self._last_seen()
        out, door = self._lamps_out(), self._door_at
        day = local.date()
        today, tomorrow = self._day_type(day), self._day_type(day + timedelta(days=1))
        up = self.wake_at(day, today) if self.wake_at else None
        self.modes.update(
            ModeInputs(
                now_local=local,
                residents_home=residents,
                occupied_areas=frozenset(
                    a for a, o in occupancy.items() if o.occupied and self.indoors(a)
                ),
                living_activity=self._living_activity.astimezone(self.tz)
                if self._living_activity
                else None,
                bedroom_lights_on=bedroom_lights_on,
                alarm=alarm.state if alarm is not None else None,
                followed=self.modes.followed,
                seen_at=seen.astimezone(self.tz) if seen else None,
                person_at=person.astimezone(self.tz) if person else None,
                door_at=door.astimezone(self.tz) if door else None,
                shut_in=self._shut_in(person),
                senses=any(self.occupancy.senses(a) for a in self.model.areas if self.indoors(a)),
                sees_still=self._sees_still(),
                playing=self._playing(now),
                lamps_out_at=out.astimezone(self.tz) if out else None,
                lamps_out_by_hand=self._lamps_out_hand,
                bedroom_activity=max(
                    (
                        o.last_activity.astimezone(self.tz)
                        for a, o in occupancy.items()
                        if o.last_activity is not None and self.area_roles.get(a) in SLEEPING_ROLES
                    ),
                    default=None,
                ),
                lamps_on=any(self._lamp_burns(e) for e in self._evening_things("lamps")),
                bed_at=self.bed_at(local, today, tomorrow) if self.bed_at else None,
                up_at=datetime.combine(day, up, tzinfo=local.tzinfo) if up else None,
            )
        )
        # Waking up – seen by the house, or said by a person – starts the morning (E3.44).
        if self._seen_mode is HouseMode.SLEEP and self.modes.mode is not HouseMode.SLEEP:
            self.woke = self.modes.since or local
        self._seen_mode = self.modes.mode

    def _day_type(self, day: date) -> DayType:
        return (
            DayType.DEVIANT
            if day.isoformat() in self._deviant_days
            else day_type(day, self.country)
        )

    def part_now(self, now: datetime) -> Part | None:
        """The part of the day from the house's rhythm (E3.44) – only looking: the house mode
        stays as it is, so Vesta and the screens can ask it at any time. None: no rhythm."""
        if self.part_of is None:
            return None
        local = now.astimezone(self.tz)
        today, tomorrow = (
            self._day_type(local.date()),
            self._day_type(local.date() + timedelta(days=1)),
        )
        return self.part_of(local, self.modes.mode, self.modes.since, today, tomorrow, self.woke)

    def mark_deviant_day(self, day_iso: str) -> None:
        """A day that differs from normal (E3.43): behaviour that day is not learned as normal."""
        self._deviant_days.add(day_iso)

    def unmark_deviant_day(self, day_iso: str) -> None:
        self._deviant_days.discard(day_iso)
