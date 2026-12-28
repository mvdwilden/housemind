"""Who is where – anonymously (E3.30, H3.1).

Occupancy per area is a probability built from several sensors; a single sensor never decides
alone. What a sensor says is meant at once: when it sees no one, no one is there (E5.3) – who
sits still keeps the light by the wait of its lamp, not by being "present":

- presence sensors (mmWave) are strong and hold while on; one that works and sees nobody is
  believed at once: motion, a switch, a door or a camera from before then each count only a
  little and never add up to someone; one that is offline counts as none;
- motion sensors (PIR) are someone while on, and no one the moment they are off;
- a person using a switch or the HA app in an area is strong evidence – where no working
  sensor can see people, for a long while; where one can, switching on is someone for a
  moment and switching off is no one: the sensor says the rest;
- a door opening is weak evidence – except in a small room with one door an administrator
  confirmed (E3.26, E3.27): there the door says who is in. Closed after someone went in is
  someone there, for as long as it stays closed; open and closed again is nobody; an open door
  or one that is offline is not sure. Closed and dark is nobody: its light going out behind the
  shut door – by a hand, a timer or an automation – is nobody there, and put out at the open
  door is someone on the way out (16-12-2026: a door shut behind someone who left kept a
  toilet "in use" all night, and the house never went to sleep);
- in areas where pets may be, while the house sleeps or nobody is home, what only a sensor
  sees – motion, and a presence sensor too, which sees a dog as well as a person – is perhaps
  the pet: it counts much less, so it is no one there and wakes no one (E3.36). In a hall where
  pets may be that holds from the evening on, before the house sleeps: where a camera there
  tells a person from an animal at once, else once everyone has left the living rooms – gone to
  bed (16-12-2026: the dog kept the house awake, and the pet rule waited for its sleep). A sign of
  a person makes it someone: a camera that sees a person there, a hand on a switch there, new
  movement or a door in a room without pets just before (someone coming down the stairs), or
  a resident who just came home;
- while a robot vacuum runs, and two minutes after, motion is ignored and presence that begins
  then is weak evidence – none at all when nobody is home – so a robot is never a person and
  never "someone in the house" while everyone is away; who was there already stays there;
- a person a camera sees (brain/cameras.py, E9.20) is someone for as long as the camera sees
  them: its sensor says at once when it sees nobody, an event holds them half a minute – and
  never less in a room where pets may be: a camera tells a person from a cat;
- zones of a presence sensor (world/zones.py, E3.24) count for their own room; the sensor's
  "someone in range" counts only while none of its zones sees someone, and not for 30 seconds
  after; someone only in bed or only in a part with its own lamps is there, but is no reason
  for the room's other lamps (``for_lamps``). Someone in range but in none of the zones is not
  in a room that has a zone of its own: there for that room, no reason for its light (E3.25);
- in a bathroom where someone just was, humidity that climbs fast is a shower: someone is
  there, also when the sensor loses them behind the curtain, until it falls again
  (world/shower.py, E3.37) – and a person, never a pet. A presence sensor that proved to see
  someone under the shower is believed at once there too, when it sees no one any more.

Only what senses people in a room counts, as for the room temperature: a camera's motion is a
camera detection, not someone in the room; a hidden, setting or diagnostic sensor and one an
administrator excluded count for nothing. A person action is a real switch: a person in the
app, or a lamp or switch on the wall – not a player that stops by itself, a cover arriving, a
device coming back online or a group following its lamps.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from housemind.core.model import Area, HouseModel, Source, State, StateChange
from housemind.world.heads import APART_S, Counters, together
from housemind.world.shower import SOMEONE_WITHIN, ShowerWatch
from housemind.world.zones import Zones

PRESENCE_CLASSES = frozenset({"presence", "occupancy"})
MOTION_CLASSES = frozenset({"motion"})
OPENING_CLASSES = frozenset({"door", "opening"})
# Motion a sensor went on seeing after a presence sensor said "nobody" (E5.3): longer than a
# motion sensor stays on behind someone who left, it is someone who is still there, in a corner
# the presence sensor does not see – up to a sensor that hangs.
MOTION_STAYS_S = 180.0
MOTION_HANGS_S = 7200.0
ZONE_QUIET_S = 30.0  # a device's "someone in range" waits this long after one of its zones
ZONE_SETTLE_S = 1.0  # … and this long after it came on, so its zones can report first (E5.1)
ROBOT_AFTER_S = 120.0  # a robot vacuum still drives around this long after it stopped
ROBOT_RUNNING = frozenset({"cleaning", "returning"})
# A room where pets may be, while the house sleeps or nobody is home (E3.36): how long a sign
# of a person counts – someone seen by a camera there, or new movement or a door in a room
# without pets (coming down the stairs) – and a hand on a switch there, or a resident home.
PET_PERSON_S = 120.0
PET_HAND_S = 900.0
PET_ARRIVAL_S = 300.0
# What a sensor saw only as the pet this long while it was quiet stays the pet when the house
# wakes (18-12-2026); a presence that began just before is perhaps who woke the house.
PET_HELD_S = 600.0
OFFLINE = frozenset({"unavailable", "unknown"})
# A camera's event has no end (E9.20): what it saw holds this long; a sensor holds until it is off.
CAMERA_EVENT_S = 30.0
# A hand that switches something on in a room where a working sensor can see people (E5.3):
# someone this long; from then on the sensor says whether they stayed.
HAND_MOMENT_S = 30.0
# A small room with one door (E3.27): where its door leaves it. "in" and "empty" are sure;
# "entering", "leaving" (the door is open) and "unsure" are not.
BOX_SURE = frozenset({"in", "empty"})
BOX_OPENED = {"empty": "entering", "in": "leaving", "entering": "entering", "leaving": "leaving"}
BOX_CLOSED = {"entering": "in", "leaving": "empty", "unsure": "in", "in": "in", "empty": "empty"}
# Its last lamp put out (E3.27): behind the shut door nobody; at the open door on the way out.
BOX_DARK = {"in": "empty", "entering": "leaving", "unsure": "leaving"}
# Its door opened for someone coming in (E5.34): someone this long, until the door shuts.
DOOR_IN_S = 120.0


@dataclass(slots=True)
class AreaSignals:
    presence_on: set[str] = field(default_factory=set)
    has_presence_sensor: bool = False
    presence_ids: set[str] = field(default_factory=set)  # its presence sensors and zones
    has_motion_sensor: bool = False
    motion_ids: set[str] = field(default_factory=set)  # its motion sensors
    last_motion: datetime | None = None
    motion_on: set[str] = field(default_factory=set)
    motion_since: dict[str, datetime] = field(default_factory=dict)  # when each came on
    # When a presence sensor last stopped seeing someone: motion that comes on after it is
    # someone coming in (E5.1); the wait before the lamps go off starts here (E5.2).
    presence_off: datetime | None = None
    last_person_action: datetime | None = None
    last_hand_on: datetime | None = None  # a hand switched something on, not off (E5.3)
    last_door: datetime | None = None
    general_on: set[str] = field(default_factory=set)  # "someone in range" of a zone device
    last_seen: datetime | None = None  # a camera saw a person here (E9.20)
    # What a camera sees here now (E9.20): per entity a person (True) or only its own motion
    # inside, and until when – None while its sensor is on, which says at once when it sees
    # nobody; an event, which has no end, CAMERA_EVENT_S.
    camera: dict[str, tuple[bool, datetime | None]] = field(default_factory=dict)
    camera_last: datetime | None = None  # when a camera here last stopped seeing someone
    robot_maybe: set[str] = field(default_factory=set)  # began while a robot vacuum drove
    # When a sensor that senses people here last came on – motion that starts, a presence
    # sensor or a zone that begins to see someone (E3.36: someone walking from here).
    last_start: datetime | None = None
    # A room where pets may be (E3.36): until when what its sensors see is a person's.
    person_until: datetime | None = None
    # Since when the presence here is only the pet's, while the house slept or nobody was home:
    # when the house wakes it stays the pet's until the sensor sees nobody (18-12-2026: the dog
    # kept the hall lit).
    pet_since: datetime | None = None
    # A small room with one door (E3.27): what its door says, and since when, and its lamps that
    # are on – when the last goes out, nobody stays in the dark behind its door.
    box: str | None = None
    box_since: datetime | None = None
    lit: set[str] = field(default_factory=set)


@dataclass(frozen=True, slots=True)
class AreaOccupancy:
    area_id: str
    probability: float
    occupied: bool
    still: bool  # present without recent motion (sitting still)
    last_activity: datetime | None
    # Someone the room's own lamps are for: not only in bed, not only in a part of the room
    # with its own lamps (E3.24). None: the same as occupied.
    for_lamps: bool | None = None
    zones: tuple[ZoneNow, ...] = ()
    # A presence sensor watches the room: it says at once when nobody is there – and may blink
    # for a few seconds (E4.7). Without one, being there fades out slowly by itself.
    presence: bool = False
    # A sensor can tell that nobody is here; a door or a switch only says someone was (E4.18)
    # – unless it is a small room with one door whose door says so now (E3.27).
    sensed: bool = True
    box: str | None = None  # in a small room with one door: what its door says (E3.27)
    # Quiet, pets may be here, and nothing in this room itself says it is a person (E3.36):
    # someone in the hall made it somebody's, but it may still be the dog that walks about.
    maybe_pet: bool = False


@dataclass(frozen=True, slots=True)
class ZoneNow:
    """One zone of a presence sensor, now: for the room view and the lamps of a part."""

    entity_id: str
    name: str
    on: bool
    since: datetime | None  # when it last changed
    part: bool
    bed: bool
    lamps: tuple[str, ...]
    sensor_area: str


def _camera(signals: AreaSignals, now: datetime) -> tuple[bool, bool]:
    """What a camera sees here now (E9.20): a person, and only motion."""
    live = [person for person, until in signals.camera.values() if until is None or now < until]
    return any(live), not all(live)


def _expire(signals: AreaSignals, now: datetime) -> None:
    """A camera's event whose time is up holds no one any more: from then on the room is
    empty (E9.20)."""
    for key, (_, until) in list(signals.camera.items()):
        if until is not None and now >= until:
            del signals.camera[key]
            if signals.camera_last is None or signals.camera_last < until:
                signals.camera_last = until


def _held(signals: AreaSignals) -> set[str]:
    return signals.presence_on | signals.general_on | signals.motion_on | signals.robot_maybe


def _fade(since: datetime | None, now: datetime, half_life_s: float) -> float:
    if since is None:
        return 0.0
    age = max(0.0, (now - since).total_seconds())
    return math.pow(0.5, age / half_life_s)


class OccupancyModel:
    def __init__(
        self,
        model: HouseModel,
        pet_areas: set[str] | None = None,
    ) -> None:
        self.model = model
        self.pet_areas = set(pet_areas or ())
        self.areas: dict[str, AreaSignals] = {}
        self.excluded: set[str] = set()  # excluded by an administrator (level 3/4)
        # Sensors that sense no people by their function, from AI or a person (E3.17).
        self.not_people: set[str] = set()
        self.ignored: set[str] = set()  # sensors that do not sense people in a room
        # A lamp, also a switch or plug that is one (E5.30); set by the runtime.
        self.is_lamp: Callable[[str], bool] = lambda entity_id: entity_id.startswith("light.")
        self.zones = Zones()  # set by the runtime (world/zones.py)
        self.showers = ShowerWatch()  # set by the world (world/shower.py, E3.37)
        self._robots: set[str] = set()  # robot vacuums driving now
        self._robot_stopped: datetime | None = None
        self._zone_changed: dict[str, datetime] = {}
        self._device_zone_at: dict[str, datetime] = {}  # device → last time a zone was on
        self._general_since: dict[str, datetime] = {}
        self._offline: set[str] = set()  # presence sensors and box doors that are offline now
        # Small rooms with one door an administrator confirmed (E3.26): room → its door.
        self.boxes: dict[str, str] = {}
        # Rooms people walk through (a hall, the stairs): coming from there is a person's sign
        # in a room where pets may be (E3.36). Set by the runtime from the room roles.
        self.ways: set[str] = set()
        # Switches that switch a lamp over with every press (E5.34): whether they stand on or
        # off says nothing; the lamp says it.
        self.over: set[str] = set()
        # How long, in seconds, the lamps of a room may burn by an automation of the residents
        # (E5.34): in a small room with one door nobody is in after that long without a sign.
        self.burn_limits: dict[str, float] = {}
        # Small rooms with one door where an automation of the residents works the lamp as that
        # door opens (E5.34): on for who comes in, off for who goes out.
        self.door_in: set[str] = set()
        self.door_out: set[str] = set()
        self._steady: dict[str, datetime] = {}  # since when a presence sensor sees someone
        self.counters = Counters()  # sensors that say how many they see (world/heads.py)
        # Per room the entities of a camera that tells a person from an animal (E3.36): there,
        # while the house sleeps, that camera decides. Set from the camera index.
        self.eyes: dict[str, set[str]] = {}
        self.index()

    def robot_driving(self, now: datetime) -> bool:
        """A robot vacuum drives, or stopped less than two minutes ago."""
        return bool(self._robots) or (
            self._robot_stopped is not None
            and (now - self._robot_stopped).total_seconds() < ROBOT_AFTER_S
        )

    def area_for(self, entity_id: str) -> Area | None:
        """The room a sensor senses: a zone's own room, else its room in HA."""
        zone = self.zones.zones.get(entity_id)
        if zone is not None:
            return self.model.areas.get(zone.area_id)
        return self.model.area_of(entity_id)

    def _zone_active(self, device_id: str, now: datetime) -> bool:
        """One of the device's zones sees someone, or did so less than 30 seconds ago."""
        if any(
            z.entity_id in self.areas.get(z.area_id, AreaSignals()).presence_on
            or z.entity_id in self.areas.get(z.area_id, AreaSignals()).robot_maybe
            for z in self.zones.of_device(device_id)
        ):
            return True
        at = self._device_zone_at.get(device_id)
        return at is not None and (now - at).total_seconds() < ZONE_QUIET_S

    def index(self) -> None:
        """Which areas have a presence or motion sensor – again after the house changed in
        HA; what each area saw so far stays."""
        for area_id in self.model.areas:
            self.areas.setdefault(area_id, AreaSignals())
        for signals in self.areas.values():
            signals.has_presence_sensor = signals.has_motion_sensor = False
            signals.presence_ids = set()
            signals.motion_ids = set()
        cameras = {e.device_id for e in self.model.entities.values() if e.domain == "camera"} - {
            None
        }
        self.ignored = {
            e.entity_id
            for e in self.model.entities.values()
            if e.hidden
            or e.disabled
            or e.entity_category
            or e.entity_id in self.excluded
            or e.entity_id in self.not_people
            or e.entity_id in self.model.groups
            or (e.domain == "binary_sensor" and e.device_id in cameras)
        }
        for entity in self.model.entities.values():
            if entity.entity_id in self.ignored:
                continue
            area = self.area_for(entity.entity_id)
            if area is not None and (
                entity.entity_id in self.zones.zones
                or (entity.domain == "binary_sensor" and entity.device_class in PRESENCE_CLASSES)
            ):
                signals = self.areas.setdefault(area.id, AreaSignals())
                signals.has_presence_sensor = True
                signals.presence_ids.add(entity.entity_id)
            elif (
                area is not None
                and entity.domain == "binary_sensor"
                and entity.device_class in MOTION_CLASSES
            ):
                signals = self.areas.setdefault(area.id, AreaSignals())
                signals.has_motion_sensor = True
                signals.motion_ids.add(entity.entity_id)

    def _watched(self, signals: AreaSignals) -> bool:
        """A presence sensor that works watches the room: when it sees nobody, nobody is
        there."""
        return any(e not in self._offline for e in signals.presence_ids)

    def watched(self, area_id: str) -> bool:
        """A sensor that works sees who sits still in this room (E3.46)."""
        signals = self.areas.get(area_id)
        return signals is not None and self._watched(signals)

    def senses(self, area_id: str) -> bool:
        """Something that works can see people in this room at all (E3.31)."""
        signals = self.areas.get(area_id)
        return signals is not None and self._sensing(area_id, signals)

    def seen_in(self, area_id: str) -> tuple[datetime | None, datetime | None]:
        """When someone was last seen to begin moving here or did something, and when that was
        surely a person: a hand, a camera that knows people, a room where no pets may be."""
        signals = self.areas.get(area_id)
        if signals is None:
            return None, None
        person = [signals.last_person_action, signals.last_seen]
        if area_id not in self.pet_areas:
            person.append(signals.last_start)
        sure = max((at for at in person if at is not None), default=None)
        seen = max((at for at in (sure, signals.last_start) if at is not None), default=None)
        return seen, sure

    def _sensing(self, area_id: str, signals: AreaSignals) -> bool:
        """A sensor that works can see people here – a presence sensor or a zone, a motion
        sensor, or a camera that tells a person from a pet: it says who stays (E5.3)."""
        return (
            self._watched(signals)
            or any(e not in self._offline for e in signals.motion_ids)
            or self.eyes_on(area_id)
        )

    def set_eyes(self, eyes: dict[str, set[str]], states: Mapping[str, State]) -> None:
        """The cameras that tell a person from an animal, per room, and whether they work."""
        self.eyes = {area: set(found) for area, found in eyes.items() if found}
        for found in self.eyes.values():
            for entity_id in found:
                state = states.get(entity_id)
                self._mark_offline(entity_id, state.state if state is not None else "unknown")

    def eyes_on(self, area_id: str) -> bool:
        """A camera in this room that knows a person from a pet, and works (E3.36)."""
        return any(e not in self._offline for e in self.eyes.get(area_id, ()))

    def _mark_offline(self, entity_id: str, state: str) -> None:
        if state in OFFLINE:
            self._offline.add(entity_id)
        else:
            self._offline.discard(entity_id)

    def lamp_parts(self, area_id: str) -> dict[str, tuple[str, ...]]:
        """The parts of this room with lamps of their own (E3.24): zone → its lamps."""
        return {
            z.entity_id: z.lamps
            for z in self.zones.in_area(area_id)
            if z.lamps and z.entity_id not in self.ignored
        }

    def sensed(self, area_id: str) -> bool:
        """Whether a sensor can tell that this area is empty (not only fading evidence): one
        that sees people, or the working door of a small room with one door (E3.27)."""
        return self.sees_people(area_id) or self._box_door_works(area_id)

    def sees_people(self, area_id: str) -> bool:
        """A presence or motion sensor watches this area – its own, or one in the next room."""
        signals = self.areas.get(area_id)
        return signals is not None and (
            signals.has_presence_sensor
            or signals.has_motion_sensor
            or bool(self.zones.in_area(area_id))  # a sensor in the next room that watches it
        )

    def _box_door_works(self, area_id: str) -> bool:
        door = self.boxes.get(area_id)
        return door is not None and door not in self._offline and door not in self.ignored

    def set_boxes(
        self, boxes: Mapping[str, str], states: Mapping[str, State], now: datetime
    ) -> None:
        """The small rooms with one door an administrator confirmed (E3.26). A new one starts
        from what its door and lamps say now; one that stays keeps what it knew."""
        before = self.boxes
        self.boxes = dict(boxes)
        for area_id, signals in self.areas.items():
            if area_id not in self.boxes:
                signals.box = signals.box_since = None
        for area_id, door in self.boxes.items():
            signals = self.areas.setdefault(area_id, AreaSignals())
            if before.get(area_id) != door or signals.box is None:
                self._start_box(area_id, door, states, now)

    def _start_box(
        self, area_id: str, door: str, states: Mapping[str, State], now: datetime
    ) -> None:
        """Where a small room with one door starts (E3.27): its door open is not sure; closed
        with one of its lamps on is someone in (whoever does not know, leaves the light on);
        closed and dark is nobody."""
        signals = self.areas.setdefault(area_id, AreaSignals())
        state = states.get(door)
        self._mark_offline(door, state.state if state is not None else "unknown")
        signals.lit = {
            e.entity_id
            for e in self.model.entities.values()
            if self.is_lamp(e.entity_id)
            and (area := self.model.area_of(e.entity_id)) is not None
            and area.id == area_id
            and getattr(states.get(e.entity_id), "state", None) == "on"
        }
        if state is None or state.state != "off":
            box = "unsure"
        else:
            box = "in" if signals.lit else "empty"
        signals.box, signals.box_since = box, now

    def _box_door(self, signals: AreaSignals, state: str, now: datetime) -> None:
        """The door of a small room with one door moved (E3.27)."""
        if state in OFFLINE:
            box = "unsure"
        elif state == "on":
            box = BOX_OPENED.get(signals.box or "unsure", "unsure")
        else:
            box = BOX_CLOSED.get(signals.box or "unsure", "in")
        if box != signals.box:
            signals.box, signals.box_since = box, now

    def _box_lamp(
        self, area_id: str, signals: AreaSignals, entity_id: str, state: str, now: datetime
    ) -> None:
        """A lamp in a small room with one door went on or off (E3.27). When the last one goes
        out, nobody sits in the dark behind the shut door – closed and dark is nobody, as at
        the start; put out while the door is open, someone is on the way out and the door shut
        behind them is nobody. Whoever is still in puts the lamp on again: someone (a hand)."""
        if state == "on":
            signals.lit.add(entity_id)
            return
        if state != "off" or entity_id not in signals.lit:
            return  # offline says nothing, nor a lamp that was off already
        signals.lit.discard(entity_id)
        if signals.lit or not self._box_door_works(area_id):
            return
        box = BOX_DARK.get(signals.box or "unsure")
        if box is not None and box != signals.box:
            signals.box, signals.box_since = box, now

    def _still_moves(self, signals: AreaSignals, now: datetime) -> bool:
        """A motion sensor here has gone on seeing movement since before the presence sensor said
        "nobody": in an open kitchen the one at the sofa sees nobody at the sink (E5.3)."""
        off = signals.presence_off
        if off is None or signals.presence_on or (now - off).total_seconds() < MOTION_STAYS_S:
            return False
        return any(
            since <= off and (now - since).total_seconds() < MOTION_HANGS_S
            for since in signals.motion_since.values()
        )

    def _burnt_long(self, area_id: str, signals: AreaSignals, now: datetime) -> None:
        """A small room with one door (E3.27) whose lamps an automation of the residents puts
        out after so long: HouseMind does the same when it works them (E5.34). A door left open,
        or shut by someone who only looked in, keeps no light on forever."""
        limit = self.burn_limits.get(area_id)
        if limit is None or area_id not in self.boxes or signals.box in (None, "empty"):
            return
        signs = (signals.box_since, signals.last_door, signals.last_person_action)
        last = max((t for t in signs if t is not None), default=None)
        if last is not None and (now - last).total_seconds() >= limit:
            signals.box, signals.box_since = "empty", last

    def prime(self, states: Mapping[str, State], now: datetime) -> None:
        """What the sensors see right now, at the start and after the house was read again:
        someone already in a room is there before a sensor changes, so a lamp switched off
        there does not count against learning. On now counts from now; what went off while
        HouseMind did not listen is gone; what it already knew stays as it was."""
        for entity_id, state in states.items():
            entity = self.model.entities.get(entity_id)
            if entity is not None and entity.domain == "vacuum":
                self.update(StateChange(entity_id, None, state), now)
        for entity_id, state in states.items():
            entity = self.model.entities.get(entity_id)
            if entity is None or not (
                entity_id in self.zones.zones
                or entity_id in self.zones.general
                or (
                    entity.domain == "binary_sensor"
                    and entity.device_class in PRESENCE_CLASSES | MOTION_CLASSES
                )
            ):
                continue
            self._mark_offline(entity_id, state.state)
            area = self.area_for(entity_id)
            here = self.areas.get(area.id) if area is not None else None
            on = state.state == "on" and entity_id not in self.ignored
            if on and here is not None and entity_id in _held(here):
                continue
            for signals in self.areas.values():
                for held in (
                    signals.presence_on,
                    signals.general_on,
                    signals.motion_on,
                    signals.robot_maybe,
                ):
                    held.discard(entity_id)
            if on:
                self.update(StateChange(entity_id, None, state), now)
                if entity_id in self.zones.general:  # its zones are known already
                    self._general_since[entity_id] = now - timedelta(seconds=ZONE_SETTLE_S)

    def seen(
        self,
        area_id: str,
        now: datetime,
        person: bool = True,
        entity: str | None = None,
        held: bool = False,
    ) -> None:
        """A camera sees someone in this room (E9.20) – or, ``person`` False, only its own
        motion inside, which counts as motion (16.2). ``held``: its sensor says when it stops
        (``unseen``), and until then they are there; an event holds them CAMERA_EVENT_S."""
        if not person and self.robot_driving(now):
            return
        signals = self.areas.setdefault(area_id, AreaSignals())
        if held and entity:
            signals.camera[entity] = (person, None)
        else:
            key = f"event:{entity or ''}:{'person' if person else 'motion'}"
            signals.camera[key] = (person, now + timedelta(seconds=CAMERA_EVENT_S))
        if person:
            signals.last_seen = now

    def camera_seen(self, area_id: str, now: datetime) -> datetime | None:
        """When a camera here last saw someone: now while one does (E9.20, E5.5)."""
        signals = self.areas.get(area_id)
        if signals is None:
            return None
        _expire(signals, now)
        return now if any(_camera(signals, now)) else signals.camera_last

    def unseen(self, area_id: str, entity: str, now: datetime) -> None:
        """A camera's sensor sees nobody any more (E9.20): at once it holds no one here – the
        wait before the lamps go off starts now (E5.2, E5.4)."""
        signals = self.areas.get(area_id)
        if signals is None or entity not in signals.camera:
            return
        person, _ = signals.camera.pop(entity)
        signals.camera_last = now
        if person:
            signals.last_seen = now

    def update(self, change: StateChange, now: datetime) -> None:
        entity = self.model.entities.get(change.entity_id)
        if entity is None or change.new is None:
            return
        if any(entity.entity_id in found for found in self.eyes.values()):
            self._mark_offline(entity.entity_id, change.new.state)  # a camera's eye (E3.36)
        if entity.entity_id in self.ignored:
            return
        bathroom = self.showers.sensors.get(entity.entity_id)
        if bathroom is not None:  # the humidity of a bathroom (E3.37)
            someone = self._someone_was(bathroom, now)
            self.showers.see(entity.entity_id, change.new.state, now, someone)
            return
        if entity.domain == "vacuum":
            if change.new.state in ROBOT_RUNNING:
                self._robots.add(entity.entity_id)
            elif entity.entity_id in self._robots:
                self._robots.discard(entity.entity_id)
                if not self._robots:
                    self._robot_stopped = now
            return
        area = self.area_for(change.entity_id)
        if area is None:
            return
        signals = self.areas.setdefault(area.id, AreaSignals())
        on = change.new.state == "on"
        eid = entity.entity_id
        zone = self.zones.zones.get(eid)
        general = self.zones.general.get(eid)
        if (
            zone is not None
            or general is not None
            or (entity.domain == "binary_sensor" and entity.device_class in PRESENCE_CLASSES)
        ):
            self._mark_offline(eid, change.new.state)
        if zone is not None or general is not None:
            if zone is not None:
                self._zone_changed[eid] = now
                self._device_zone_at[zone.device_id] = now
            target = signals.presence_on if zone is not None else signals.general_on
            if not on:
                if eid in target:
                    self._seen_until(signals, now)
                target.discard(eid)
                signals.robot_maybe.discard(eid)
            elif self._robot_seen(signals, now):
                signals.robot_maybe.add(eid)
            else:
                target.add(eid)
                if zone is None or not zone.bed:  # turning over in bed is no one walking
                    self._started(area.id, signals, now)
                if general is not None:
                    self._general_since[eid] = now
                else:
                    signals.last_motion = now
            return
        if entity.domain == "binary_sensor" and entity.device_class in PRESENCE_CLASSES:
            if not on:
                if eid in signals.presence_on:
                    self._seen_until(signals, now)
                signals.presence_on.discard(eid)
                signals.robot_maybe.discard(eid)
            elif self._robot_seen(signals, now):
                signals.robot_maybe.add(eid)  # perhaps only the robot
            else:
                if eid not in signals.presence_on:
                    self._started(area.id, signals, now)
                signals.presence_on.add(eid)
                signals.last_motion = now
        elif entity.domain == "binary_sensor" and entity.device_class in MOTION_CLASSES:
            self._mark_offline(eid, change.new.state)
            if self.robot_driving(now):
                return
            if on:
                if entity.entity_id not in signals.motion_on:
                    signals.motion_since[entity.entity_id] = now
                    self._started(area.id, signals, now)
                signals.motion_on.add(entity.entity_id)
                signals.last_motion = now
            else:
                signals.motion_on.discard(entity.entity_id)
                signals.motion_since.pop(entity.entity_id, None)
        elif entity.domain == "binary_sensor" and entity.device_class in OPENING_CLASSES:
            if on:
                signals.last_door = now
            if self.boxes.get(area.id) == eid:  # the door of a small room with one door
                self._mark_offline(eid, change.new.state)
                self._box_door(signals, change.new.state, now)
        elif self._person_switched(change, entity.domain):
            signals.last_person_action = now  # really switched, not only details reported
            # Switched on: someone for a moment; switched off: that moment is over (E5.3).
            if eid not in self.over:  # one that switches over: its lamp says which (E5.34)
                signals.last_hand_on = None if change.new.state in ("off", "closed") else now
            if signals.box == "empty" and change.new.state == "on" and eid not in self.over:
                # A lamp put on by hand while the door is shut: someone is in (E3.27).
                signals.box, signals.box_since = "in", now
        if area.id in self.boxes and self.is_lamp(eid):
            self._box_lamp(area.id, signals, eid, change.new.state, now)

    def _started(self, area_id: str, signals: AreaSignals, now: datetime) -> None:
        """A sensor here began to see someone. In a room where pets may be, while what its
        sensors see is a person's, someone still walking there keeps it so (E3.36)."""
        signals.last_start = now
        if (
            area_id in self.pet_areas
            and signals.person_until is not None
            and now <= signals.person_until
        ):
            signals.person_until = now + timedelta(seconds=PET_PERSON_S)

    def pets_quiet(
        self,
        area_id: str,
        asleep: bool = False,
        nobody_home: bool = False,
        evening: bool = False,
        gone_to_bed: bool = False,
    ) -> bool:
        """Whether what only a sensor sees in this room may be the pet now (E3.36): while the
        house sleeps or nobody is home – and in a hall from the evening on (``evening``), before
        the house sleeps: where a camera there tells a person from an animal at once, for it
        decides; else once everyone has left the living rooms (``gone_to_bed``). Not in a living
        room before the house sleeps: someone up late there is someone."""
        if area_id not in self.pet_areas:
            return False
        if asleep or nobody_home:
            return True
        return evening and area_id in self.ways and (gone_to_bed or self.eyes_on(area_id))

    def pets_only(
        self,
        area_id: str,
        now: datetime,
        quiet: bool,
        arrived: datetime | None = None,
        indoors: frozenset[str] | None = None,
    ) -> bool:
        """Whether what the sensors see in this room is perhaps only the pet (E3.36): a
        room where pets may be, while the house sleeps or nobody is home (``quiet``), with no
        sign of a person. A sign makes the room a person's for two minutes, and longer while
        someone keeps walking there. The pet that lay here a while when it was quiet is still the
        pet when the house wakes up: until its sensor sees nobody, only a sign of a person here
        makes it someone. A presence that began just before the house woke is perhaps the one
        who woke it: someone."""
        if area_id not in self.pet_areas:
            return False
        signals = self.areas.get(area_id)
        if signals is None:
            return False
        seen = bool(signals.presence_on or signals.general_on)
        if not seen:
            signals.pet_since = None  # nobody there any more: who comes next is new
        since = signals.pet_since
        held = since is not None and (now - since).total_seconds() >= PET_HELD_S
        if not quiet and held and self._person_sign(area_id, signals, now, arrived, indoors, True):
            held = False  # a person here now: what the sensor sees is theirs too
        if not quiet and not held:
            signals.pet_since = None  # awake: a presence that just began is perhaps who woke
            return False
        if self._person_sign(area_id, signals, now, arrived, indoors):
            until = now + timedelta(seconds=PET_PERSON_S)
            if signals.person_until is None or signals.person_until < until:
                signals.person_until = until
        only = signals.person_until is None or now > signals.person_until
        if quiet:
            if not (only and seen):
                signals.pet_since = None
            elif signals.pet_since is None:
                signals.pet_since = now
        return only

    def people_apart(
        self,
        now: datetime,
        indoors: frozenset[str] | None = None,
        pets: bool = True,
        least: float = APART_S,
    ) -> int:
        """At least how many people are in the house now, by its sensors (E3.54): rooms where a
        presence sensor of their own has seen someone for three minutes at the same time, also a
        hall and the garage, each with as many as its sensor counts – and rooms where a camera
        just saw a person. Rooms that share a sensor count once. ``pets`` False: without what
        only a sensor sees in a room where pets may be; while the house sleeps that is the pet
        anyhow (E3.36). ``least``: seen for at least so many seconds."""
        places: list[tuple[set[str], int]] = []
        for area_id, s in self.areas.items():
            if indoors is not None and area_id not in indoors:
                continue
            seen = _camera(s, now)[0] or (
                s.last_seen is not None and (now - s.last_seen).total_seconds() <= 120
            )
            if area_id in self.pet_areas and not pets and not seen:
                continue
            since = self._steady.get(area_id)
            steady = since is not None and (now - since).total_seconds() >= least
            count = self.counters.of(area_id, now) if steady or area_id not in self.pet_areas else 0
            if not (steady or seen or count):
                continue
            devices = {
                (e.device_id if (e := self.model.entities.get(eid)) and e.device_id else eid)
                for eid in (s.presence_on if steady else set())
            }
            places.append((devices or {f"area:{area_id}"}, max(1, count)))
        return together(places)

    def _someone_was(self, area_id: str, now: datetime) -> bool:
        """Someone is in this room, or was a little while ago (E3.37: a shower needs someone
        who went in)."""
        s = self.areas.get(area_id)
        if s is None:
            return False
        if s.presence_on or s.motion_on or s.box == "in" or any(_camera(s, now)):
            return True
        return any(
            at is not None and now - at <= SOMEONE_WITHIN
            for at in (
                s.last_motion,
                s.last_start,
                s.last_door,
                s.last_person_action,
                s.last_seen,
                s.camera_last,
            )
        )

    def _person_sign(
        self,
        area_id: str,
        signals: AreaSignals,
        now: datetime,
        arrived: datetime | None,
        indoors: frozenset[str] | None,
        here: bool = False,
    ) -> bool:
        """A sign that a person is here, not a pet (E3.36): a camera saw a person here, or a
        person switched something here. Where a camera here tells a person from an animal and
        works, that is all: the camera decides. Without one only a strong sign counts: a
        resident just came home, a door or window opened, or someone began to move in a room
        people walk through (coming down the stairs) – not someone stirring in another room.
        ``here``: only a sign in this room itself, not someone walking elsewhere."""

        def within(at: datetime | None, seconds: float) -> bool:
            return at is not None and (now - at).total_seconds() <= seconds

        if (
            _camera(signals, now)[0]
            or within(signals.last_seen, PET_PERSON_S)
            or within(signals.last_person_action, PET_HAND_S)
        ):
            return True
        if self.showers.someone(area_id, now):
            return True  # no dog takes a shower (E3.37)
        if self.eyes_on(area_id):
            return False  # the camera here saw no person: only the pet
        if within(arrived, PET_ARRIVAL_S) or within(signals.last_door, PET_PERSON_S):
            return True
        return not here and any(
            within(other.last_door, PET_PERSON_S)
            or (other_id in self.ways and within(other.last_start, PET_PERSON_S))
            for other_id, other in self.areas.items()
            if other_id != area_id
            and other_id not in self.pet_areas
            and (indoors is None or other_id in indoors)
        )

    @staticmethod
    def _seen_until(signals: AreaSignals, now: datetime) -> None:
        """A presence sensor saw someone until now: that is their last moment here, also after
        an hour without motion (E5.2) – the wait before the lamps go off starts now."""
        signals.last_motion = now
        signals.presence_off = now

    @staticmethod
    def _person_switched(change: StateChange, domain: str) -> bool:
        old = change.old.state if change.old is not None else None
        new = change.new.state if change.new is not None else None
        if old is None or new is None or old == new or old in ("unavailable", "unknown"):
            return False  # nothing switched, or a device came back online
        if change.source is Source.PERSON:
            return domain in ("light", "switch", "cover", "media_player", "fan")
        # Without a person in HA: only a lamp or a switch on the wall – a player stopping, a
        # cover arriving after its run or a timer switching is the device itself.
        return (
            change.source is Source.PHYSICAL
            and domain in ("light", "switch")
            and new
            in (
                "on",
                "off",
            )
        )

    def _robot_seen(self, signals: AreaSignals, now: datetime) -> bool:
        """Presence that begins while a robot vacuum drives, in a room where nobody was:
        perhaps only the robot."""
        if not self.robot_driving(now):
            return False
        person = (
            signals.last_person_action is not None
            and (now - signals.last_person_action).total_seconds() < 900
        )
        return not (signals.presence_on or signals.general_on or person)

    def _settle(self, now: datetime) -> None:
        """The robot is gone: who is still seen, is someone."""
        if self.robot_driving(now):
            return
        for signals in self.areas.values():
            for eid in signals.robot_maybe:
                target = signals.general_on if eid in self.zones.general else signals.presence_on
                target.add(eid)
                signals.last_motion = now
            signals.robot_maybe.clear()

    def evaluate(
        self,
        now: datetime,
        asleep: bool = False,
        nobody_home: bool = False,
        arrived: datetime | None = None,
        indoors: frozenset[str] | None = None,
        evening: bool = False,
        gone_to_bed: bool = False,
        perhaps: dict[str, AreaOccupancy] | None = None,
    ) -> dict[str, AreaOccupancy]:
        """Who is where now. ``asleep``: the house sleeps; ``arrived``: when a resident last
        came home; ``indoors``: the rooms where people live; ``evening``: the house may go to
        sleep, and ``gone_to_bed``: everyone left the living rooms – for a room where pets may
        be (E3.36). ``perhaps``: filled with the rooms where what was taken for the pet may be
        someone Home Assistant cannot follow, as they are then – for their light."""
        self._settle(now)
        result: dict[str, AreaOccupancy] = {}
        own_lamps = {z.entity_id for z in self.zones.zones.values() if z.bed or z.lamps}
        # A device with a zone for the room itself: someone in range but in none of its zones is
        # somewhere else – there for the room (its lamps stay on), not for its light (E3.25).
        room_zone = {(z.area_id, z.device_id) for z in self.zones.zones.values() if not z.part}
        for area_id, s in self.areas.items():
            general = {
                g
                for g in s.general_on
                if not self._zone_active(self.zones.general[g], now)
                and (now - self._general_since.get(g, now)).total_seconds() >= ZONE_SETTLE_S
            }
            if general:
                s.last_motion = now  # someone in range, in none of its zones
            watched = self._watched(s)
            # During a shower: does its presence sensor still see someone (E3.37)?
            sees = bool(s.presence_on or s.general_on) if watched else None
            self.showers.look(area_id, sees, now)
            # Perhaps only the pet (E3.36): what the sensors see here counts much less –
            # also a presence sensor, which sees a dog as well as a person.
            quiet = self.pets_quiet(area_id, asleep, nobody_home, evening, gone_to_bed)
            pets = self.pets_only(area_id, now, quiet, arrived, indoors)
            # A camera holds what it sees for as long as it sees it, not a minute longer (E9.20).
            _expire(s, now)
            camera_person, camera_motion = _camera(s, now)
            # A motion sensor is someone while it is on, and no one the moment it is off: who
            # sits still keeps the light by the wait of its lamp (E5.3, E5.2, E5.4).
            motion = 0.9 if s.motion_on or camera_motion else 0.0
            if self._sensing(area_id, s):
                # A sensor that can see people says who stays: a hand that switches on is
                # someone for a moment, one that switches off is no one (E5.3).
                hand = s.last_hand_on
                person = (
                    0.95
                    if hand is not None and (now - hand).total_seconds() < HAND_MOMENT_S
                    else 0.0
                )
            else:
                person = 0.95 * _fade(s.last_person_action, now, 900.0)
            door = 0.4 * _fade(s.last_door, now, 120.0)
            robot = 0.0 if nobody_home or not s.robot_maybe else 0.3  # perhaps the robot
            seen = 0.9 if camera_person else 0.0
            self._burnt_long(area_id, s, now)
            # A small room with one door whose door says it now (E3.27): "empty" is believed
            # like a presence sensor that sees nobody; "in" is someone, however long.
            box = s.box if area_id in self.boxes and self._box_door_works(area_id) else None
            # The residents have the lamp go on and off as the door opens (E5.34): then opening
            # it is coming in, or gone, without waiting for it to shut.
            if box == "leaving" and area_id in self.door_out:
                box = "empty"
            here = box == "in" or (
                box == "entering"
                and area_id in self.door_in
                and s.last_door is not None
                and (now - s.last_door).total_seconds() < DOOR_IN_S
            )
            # Someone in the shower, out of the sensor's sight (E3.37).
            showering = self.showers.someone(area_id, now)
            zones = tuple(
                ZoneNow(
                    z.entity_id,
                    z.name,
                    z.entity_id in s.presence_on,
                    self._zone_changed.get(z.entity_id),
                    z.part,
                    z.bed,
                    z.lamps,
                    z.sensor_area,
                )
                for z in self.zones.in_area(area_id)
                if z.entity_id not in self.ignored
            )

            views = [(pets, result)]
            if perhaps is not None and pets and not self.eyes_on(area_id):
                if not self.pets_quiet(area_id, asleep, False, evening, gone_to_bed):
                    views.append((False, perhaps))
            for only_pets, found in views:
                presence = set() if only_pets else s.presence_on | general
                in_range = {g for g in general if (area_id, self.zones.general[g]) not in room_zone}
                for_room = set() if only_pets else (s.presence_on - own_lamps) | in_range
                believed = watched or box == "empty"  # "nobody" is believed at once
                # … but not over a motion sensor here that still sees someone move (E5.3).
                stays = not only_pets and box != "empty" and self._still_moves(s, now)
                if believed:
                    # A working presence sensor that says "nobody" is believed at once: motion, a
                    # switch, a door or a camera from before each count only a little, and never
                    # add up to someone (a lamp switched off on the way out, a door behind you).
                    # Motion that came on after it said "nobody" is someone coming in, sooner than
                    # the presence sensor sees them (E5.1) – for as long as it is on.
                    fresh = not only_pets and any(  # perhaps the cat
                        s.presence_off is None or since > s.presence_off
                        for since in s.motion_since.values()
                    )
                    other = max(
                        0.9 if fresh else 0.35 * motion, 0.35 * person, door, robot, 0.35 * seen
                    )
                else:
                    other = 1 - (1 - motion) * (1 - person) * (1 - door) * (1 - robot)
                    if only_pets:
                        other *= 0.35
                    other = max(other, seen)  # a camera that saw a person: no cat (E3.36)
                p = 0.97 if presence or here or showering or stays else other
                p_room = 0.97 if for_room or here or showering else other
                gone = s.box_since if box == "empty" else None  # the door shut behind them
                last = max(
                    (
                        t
                        for t in (
                            s.last_motion,
                            s.last_person_action,
                            s.last_door,
                            s.last_seen,
                            s.camera_last,
                            gone,
                            now if showering or camera_person or camera_motion or stays else None,
                        )
                        if t is not None
                    ),
                    default=None,
                )
                still = bool(presence) and (
                    s.last_motion is None or (now - s.last_motion).total_seconds() > 120
                )
                found[area_id] = AreaOccupancy(
                    area_id,
                    round(p, 3),
                    p >= 0.5,
                    still,
                    last,
                    p_room >= 0.5,
                    zones,
                    watched or bool(general) or bool(self.zones.in_area(area_id)),
                    self.sees_people(area_id) or box in BOX_SURE,
                    s.box if area_id in self.boxes else None,
                    quiet and not self._person_sign(area_id, s, now, arrived, indoors, True),
                )
            if (s.presence_on or general) and not pets:
                self._steady.setdefault(area_id, now)
            else:
                self._steady.pop(area_id, None)
        return result
