"""The light and the night, as the final audit of 0.5.0 (round 3) played them: somebody cooks out of
the sofa sensor's sight, sits still under a motion sensor, or goes to the toilet at five in the
morning; a dimming lamp is dead; a sensor or a room is called something HouseMind misread."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from housemind.brain.rhythm import daily_words
from housemind.core.clock import SimulatedClock
from housemind.core.model import Area, Source
from housemind.i18n.catalog import load_languages
from housemind.knowledge.area_roles import area_role, role_words
from housemind.world.detectors import NOT_A_SENSE, SENSES, kind_in_words
from housemind.world.house_mode import HouseMode
from tests.own_house import DIM, ZONE, Thing, at, begin, make, run_until

ONOFF = {"supported_color_modes": ["onoff"]}
ROOT = Path(__file__).resolve().parent.parent


def motion(room: str) -> Thing:
    return (f"binary_sensor.{room}", room, "Beweging", "off", "motion", None)


def lamp(room: str, extra: dict[str, object] = DIM) -> Thing:
    return (f"light.{room}", room, f"Lamp {room}", "off", None, extra)


async def test_a_motion_sensor_that_still_sees_the_cook_keeps_the_light(tmp_path: Path) -> None:
    """R3-P2-27: the presence sensor at the sofa says nobody, the one at the sink stays on."""
    clock = SimulatedClock(at(10, 18))
    sofa: Thing = ("binary_sensor.sofa", "living", "Aanwezigheid bank", "off", "occupancy", None)
    ha = make(clock, {"living": "Woonkeuken"}, [lamp("living"), sofa, motion("living")])
    hm = await begin(ha, clock, tmp_path)
    try:
        await ha.simulate("binary_sensor.sofa", "on")
        await run_until(hm, clock, at(10, 18, 20))
        assert ha.states["light.living"].state == "on"
        await ha.simulate("binary_sensor.living", "on")
        await run_until(hm, clock, clock.now() + timedelta(seconds=15), 5)
        await ha.simulate("binary_sensor.sofa", "off")
        await run_until(hm, clock, at(10, 18, 55), 30)
        assert ha.states["light.living"].state == "on"
        # Gone from the kitchen too: then the lamp waits its minutes and goes out.
        await ha.simulate("binary_sensor.living", "off")
        await run_until(hm, clock, at(10, 19, 30), 30)
        assert ha.states["light.living"].state == "off"
    finally:
        await hm.stop()


async def test_a_motion_sensor_that_hangs_keeps_no_light_on_forever(tmp_path: Path) -> None:
    clock = SimulatedClock(at(10, 18))
    sofa: Thing = ("binary_sensor.sofa", "living", "Aanwezigheid bank", "off", "occupancy", None)
    ha = make(clock, {"living": "Woonkeuken"}, [lamp("living"), sofa, motion("living")])
    hm = await begin(ha, clock, tmp_path)
    try:
        await ha.simulate("binary_sensor.sofa", "on")
        await ha.simulate("binary_sensor.living", "on")
        await run_until(hm, clock, at(10, 18, 5), 30)
        await ha.simulate("binary_sensor.sofa", "off")
        await run_until(hm, clock, at(10, 20, 50))
        assert ha.states["light.living"].state == "off"
    finally:
        await hm.stop()


@pytest.mark.parametrize(("sensor", "learns"), [("motion", True), ("occupancy", False)])
async def test_who_waves_for_light_teaches_the_wait(
    tmp_path: Path, sensor: str, learns: bool
) -> None:
    """R3-P2-28: movement within two minutes after HouseMind put the lamp out: they sat still
    there. Where a presence sensor watches, they really were away (E5.35)."""
    clock = SimulatedClock(at(10, 19))
    eye: Thing = ("binary_sensor.living", "living", "Sensor", "off", sensor, None)
    ha = make(clock, {"living": "Woonkamer"}, [lamp("living"), eye])
    hm = await begin(ha, clock, tmp_path)
    try:
        await ha.simulate("binary_sensor.living", "on")
        await run_until(hm, clock, at(10, 19, 1), 5)
        await ha.simulate("binary_sensor.living", "off")
        while ha.states["light.living"].state == "on":
            await run_until(hm, clock, clock.now() + timedelta(seconds=10), 10)
        await run_until(hm, clock, clock.now() + timedelta(seconds=30), 10)
        await ha.simulate("binary_sensor.living", "on")
        await run_until(hm, clock, clock.now() + timedelta(seconds=10), 5)
        assert ha.states["light.living"].state == "on"
        assert hm.learning is not None
        found = hm.learning.values.get(("light_off_leave", "living", "*", "hold_minutes"))
        assert (found is not None and found[0] > 20) is learns
    finally:
        await hm.stop()


@pytest.mark.parametrize("dead", ["unavailable", "says nothing"])
async def test_no_dark_bathroom_because_the_dimming_lamp_is_dead(tmp_path: Path, dead: str) -> None:
    """R3-P2-29: a lamp that only goes on and off stays off at night when one that dims goes on
    – not when that one cannot."""
    clock = SimulatedClock(at(10, 20))
    mirror: Thing = ("light.mirror", "bath", "Spiegellamp", "off", None, ONOFF)
    rooms = {"bath": "Badkamer", "living": "Woonkamer"}
    ha = make(clock, rooms, [lamp("bath"), mirror, motion("bath"), motion("living")])
    hm = await begin(ha, clock, tmp_path)
    try:
        if dead == "unavailable":
            await ha.simulate("light.bath", "unavailable")
        else:
            ha.failing_entities.add("light.bath")
        await run_until(hm, clock, at(11, 2))
        assert hm.world is not None and hm.world.modes.mode is HouseMode.SLEEP
        await ha.simulate("binary_sensor.bath", "on")
        await run_until(hm, clock, clock.now() + timedelta(seconds=30), 5)
        assert ha.states["light.mirror"].state == "on"
    finally:
        await hm.stop()


async def test_a_visit_to_the_toilet_wakes_nobody_else(tmp_path: Path) -> None:
    """R3-P2-31: the house usually gets up at seven; at ten past five somebody is up for two
    minutes. Who stays up does start the day."""
    clock = SimulatedClock(at(10, 21))
    rooms = {"hall": "Hal", "living": "Woonkamer", "bed": "Slaapkamer", "wc": "Toilet"}
    ha = make(clock, rooms, [t for r in rooms for t in (lamp(r), motion(r))], ("home", "home"))
    hm = await begin(ha, clock, tmp_path)

    async def through(room: str, seconds: int) -> None:
        await ha.simulate(f"binary_sensor.{room}", "on")
        await run_until(hm, clock, clock.now() + timedelta(seconds=seconds), 5)
        await ha.simulate(f"binary_sensor.{room}", "off")

    try:
        for kind in ("workday", "free"):
            hm.rhythm.wake[kind] = [420, 425, 415, 420, 422]
            hm.rhythm.bed[kind] = [660, 665, 655, 660, 662]
        await run_until(hm, clock, at(11, 5, 10))
        assert hm.world is not None and hm.world.modes.mode is HouseMode.SLEEP
        for room, seconds in (("bed", 20), ("hall", 15), ("wc", 60), ("hall", 15), ("bed", 30)):
            await through(room, seconds)
        assert hm.world.modes.mode is HouseMode.SLEEP
        assert ha.states["light.bed"].state == "off"
        assert not any("light.bed" in call for call in ha.calls)
        # Up for good, half an hour later.
        await run_until(hm, clock, at(11, 5, 40))
        for _ in range(12):
            await through("living", 60)
        assert hm.world.modes.mode is HouseMode.HOME
    finally:
        await hm.stop()


async def test_who_reads_under_a_motion_sensor_is_not_asleep(tmp_path: Path) -> None:
    """R3-P2-23: HouseMind itself put the lamp out; that is nobody going to bed."""
    clock = SimulatedClock(at(10, 19))
    ha = make(clock, {"living": "Woonkamer", "hall": "Hal"}, [lamp("living"), motion("living")])
    hm = await begin(ha, clock, tmp_path)
    try:
        assert hm.world is not None
        while clock.now() < at(10, 23):
            await ha.simulate("binary_sensor.living", "on")
            await run_until(hm, clock, clock.now() + timedelta(minutes=1))
            await ha.simulate("binary_sensor.living", "off")
            await run_until(hm, clock, clock.now() + timedelta(minutes=44))
            assert hm.world.modes.mode is HouseMode.HOME, clock.now().astimezone(ZONE)
    finally:
        await hm.stop()


@pytest.mark.parametrize("by", [Source.PHYSICAL, Source.AUTOMATION])
async def test_lamps_put_out_say_who_went_to_bed(tmp_path: Path, by: Source) -> None:
    """Somebody's own hand says so after twenty quiet minutes; HouseMind's or an automation's after
    an hour, for who still sits there would have waved. A restart of Home Assistant says
    nothing."""
    clock = SimulatedClock(at(10, 20, 30))
    ha = make(clock, {"living": "Woonkamer", "hall": "Hal"}, [lamp("living"), motion("living")])
    hm = await begin(ha, clock, tmp_path, autonomous=False)
    try:
        assert hm.world is not None
        await ha.simulate("light.living", "on", {"brightness": 200}, by=Source.PHYSICAL)
        await run_until(hm, clock, at(10, 21, 30))
        await ha.simulate("light.living", "off", by=by)
        await ha.simulate("light.living", "unavailable")
        await ha.simulate("light.living", "off")
        await run_until(hm, clock, at(10, 21, 55))
        hand = by is Source.PHYSICAL
        assert (hm.world.modes.mode is HouseMode.SLEEP) is hand
        await run_until(hm, clock, at(10, 22, 35))
        assert hm.world.modes.mode is HouseMode.SLEEP
    finally:
        await hm.stop()


async def test_a_long_television_day_ends_after_the_film(tmp_path: Path) -> None:
    """R3-P2-23: on since half past two, and still watched at nine."""
    clock = SimulatedClock(at(15, 14))
    tv: Thing = ("media_player.tv", "living", "TV", "off", "tv", None)
    ha = make(clock, {"living": "Woonkamer", "hall": "Hal"}, [lamp("living"), tv, motion("living")])
    hm = await begin(ha, clock, tmp_path)
    try:
        assert hm.world is not None
        await run_until(hm, clock, at(15, 14, 30))
        await ha.simulate("media_player.tv", "on", by=Source.PHYSICAL)
        await run_until(hm, clock, at(15, 20, 30), 120)
        await ha.simulate("light.living", "on", {"brightness": 90}, by=Source.PHYSICAL)
        await ha.simulate("light.living", "off", by=Source.PHYSICAL)
        await run_until(hm, clock, at(15, 23))
        assert hm.world.modes.mode is HouseMode.HOME
        # One that is never put off keeps nobody up all night.
        await run_until(hm, clock, at(16, 2), 120)
        assert hm.world.modes.mode is HouseMode.SLEEP
    finally:
        await hm.stop()


async def test_a_house_with_night_shifts_learns_to_sleep_by_day(tmp_path: Path) -> None:
    """R3-P2-24: away all night, home at a quarter past seven, to bed an hour later. After three
    such days the house sleeps then, no curtain opens at bedtime, and it opens in the afternoon."""
    clock = SimulatedClock(at(9, 20, month=6))
    seen: Thing = ("binary_sensor.living", "living", "Aanwezig", "on", "occupancy", None)
    curtain: Thing = ("cover.living", "living", "Gordijn", "open", "curtain", None)
    ha = make(clock, {"living": "Woonkamer", "bed": "Slaapkamer"}, [lamp("living"), seen, curtain])
    hm = await begin(ha, clock, tmp_path)

    def when(day: int, hour: int, minute: int = 0) -> datetime:
        return at(day, hour, minute, month=6)

    try:
        assert hm.world is not None
        for day in range(9, 13):  # Tuesday to Friday
            await run_until(hm, clock, when(day, 21, 30), 300)
            await ha.simulate("binary_sensor.living", "off")
            await ha.simulate("person.resident_1", "not_home")
            await run_until(hm, clock, when(day + 1, 7, 15), 600)
            await ha.simulate("person.resident_1", "home")
            await ha.simulate("binary_sensor.living", "on")
            await ha.simulate("cover.living", "closed", by=Source.PERSON)
            if day == 12:
                break
            await run_until(hm, clock, when(day + 1, 8, 15), 120)
            await ha.simulate("binary_sensor.living", "off")
            await run_until(hm, clock, when(day + 1, 16), 300)
            await ha.simulate("binary_sensor.living", "on")
        # The fourth morning is a Saturday: another kind of day, so it goes by itself on Monday.
        assert len(hm.rhythm.bed["workday"]) == 3
        assert hm.rhythm.summary()["workday"]["bed"] == "08:15"
        assert "16:00" <= hm.rhythm.summary()["workday"]["wake"] <= "16:05"
        await run_until(hm, clock, when(14, 21, 30), 900)
        await ha.simulate("binary_sensor.living", "off")
        await ha.simulate("person.resident_1", "not_home")
        await run_until(hm, clock, when(15, 7, 15), 600)
        await ha.simulate("person.resident_1", "home")
        await ha.simulate("binary_sensor.living", "on")
        await ha.simulate("cover.living", "closed", by=Source.AUTOMATION)
        await run_until(hm, clock, when(15, 8, 15), 120)
        assert ha.states["cover.living"].state == "closed"
        await ha.simulate("binary_sensor.living", "off")
        await run_until(hm, clock, when(15, 8, 45), 60)
        assert hm.world.modes.mode is HouseMode.SLEEP
        await run_until(hm, clock, when(15, 16), 300)
        await ha.simulate("binary_sensor.living", "on")
        await run_until(hm, clock, when(15, 16, 10), 30)
        assert hm.world.modes.mode is HouseMode.HOME
        assert ha.states["cover.living"].state == "open"
    finally:
        await hm.stop()


def test_one_night_out_is_no_night_shift() -> None:
    from housemind.brain.rhythm import Rhythm
    from housemind.world.calendar import DayType

    day = DayType.WORKDAY
    rhythm = Rhythm()
    out, home = datetime(2026, 11, 9, 21, 30, tzinfo=ZONE), datetime(2026, 11, 10, 7, tzinfo=ZONE)
    rhythm.record(HouseMode.HOME, HouseMode.AWAY, out, day, day)
    rhythm.record(HouseMode.AWAY, HouseMode.HOME, home, day, day)
    assert rhythm.night_out and Rhythm.from_json(rhythm.to_json()).night_out == rhythm.night_out
    # They pottered about until ten: whatever the silence after it was, it tells nothing.
    assert not rhythm.silent_by_day(home + timedelta(hours=1), home + timedelta(hours=3), day)
    assert rhythm.night_out
    assert not rhythm.silent_by_day(home + timedelta(hours=5), home + timedelta(hours=10), day)
    assert not rhythm.night_out and not rhythm.bed
    # And who left in the afternoon for a day and came back in the evening was not away at night.
    rhythm.record(HouseMode.HOME, HouseMode.AWAY, home.replace(hour=13), day, day)
    rhythm.record(HouseMode.AWAY, HouseMode.HOME, home.replace(hour=20), day, day)
    assert not rhythm.night_out


ROOMS = {
    "Guest Bathroom": "bathroom",
    "Guest Toilet": "toilet",
    "Kids Bathroom": "bathroom",
    "Master Bath": "bathroom",
    "Hall Bathroom": "bathroom",
    "Baño invitados": "bathroom",
    "Kinderbad": "bathroom",
    "Gästebad": "bathroom",
    "Badkamer kinderen": "bathroom",
    "Hall Closet": "utility",
    "Gangkast": "utility",
    "Trapkast": "utility",
    "Kantoortuin": "office",
    "Tuinkamer": "other",
    "Balkonkamer": "other",
    "Garden Room": "other",
    "Wintergarten": "other",
    "Chambre des enfants": "child_bedroom",
    # … and what was right stays right.
    "Guest Bedroom": "guest_room",
    "Master Bedroom": "bedroom",
    "Kids Room": "child_bedroom",
    "Slaapkamer Tuin": "bedroom",
    "Achtertuin": "outside",
    "Tuin": "outside",
    "Veranda": "outside",
    "Kitchen Garden": "outside",
    "Hallway": "hall",
}


def test_a_name_of_two_words_says_what_the_room_is() -> None:
    """R3-P2-25: whose bathroom it is says less than that it is one, and a garden room is no
    garden."""
    words = role_words(load_languages([ROOT / "knowledge" / "languages"]))
    got = {name: area_role(Area("x", name), words) for name in ROOMS}
    assert got == ROOMS


async def test_a_room_read_wrong_before_is_asked_about(tmp_path: Path) -> None:
    """A house that runs already keeps the kind its room had, until somebody says what it is."""
    clock = SimulatedClock(at(10, 12))
    rooms = {"guest": "Gastenbadkamer boven", "sun": "Tuinkamer", "living": "Woonkamer"}
    ha = make(clock, rooms, [lamp("guest"), lamp("sun"), lamp("living")])
    hm = await begin(ha, clock, tmp_path)
    await hm.db.execute("UPDATE areas SET role = 'guest_room' WHERE area_id = 'guest'")
    await hm.db.execute("UPDATE areas SET role = 'outside' WHERE area_id = 'sun'")
    await hm.stop()
    hm = await begin(make(clock, rooms, [lamp("guest"), lamp("sun")]), clock, tmp_path)
    try:
        assert hm.area_roles["guest"] == "guest_room" and hm.area_roles["sun"] == "outside"
        await hm._note_doubts()
        asked = {f.subject: f.value["role"] for f in hm._to_confirm() if f.kind == "area"}
        assert asked == {"guest": "bathroom", "sun": "living"}
        assert await hm.answer_knowledge("area:guest:role", True)
        assert await hm.answer_knowledge("area:sun:role", False)
        assert hm.area_roles["guest"] == "bathroom" and hm.area_roles["sun"] == "outside"
        await hm._note_doubts()
        assert not [f for f in hm._to_confirm() if f.kind == "area"]
    finally:
        await hm.stop()


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("Keuken beweging", "motion"),
        ("Kitchen presence", "occupancy"),
        ("Liiketunnistin", "motion"),
    ],
)
async def test_a_sensor_without_a_kind_shows_what_it_is(
    tmp_path: Path, name: str, kind: str
) -> None:
    """R3-P2-19: Home Assistant does not say it is a motion sensor. In such a house no light ever
    went on and nobody said why. After three times on and off again HouseMind knows."""
    clock = SimulatedClock(at(10, 18))
    eye: Thing = ("binary_sensor.eye", "kitchen", name, "off", None, None)
    ha = make(clock, {"kitchen": "Keuken"}, [lamp("kitchen"), eye])
    hm = await begin(ha, clock, tmp_path)
    try:
        open_ = [f for f in hm._to_confirm() if f.field == "senses"]
        assert [f.value["what"] for f in open_] == [kind]
        for _ in range(3):
            assert ha.states["light.kitchen"].state == "off"
            await ha.simulate("binary_sensor.eye", "on")
            await run_until(hm, clock, clock.now() + timedelta(minutes=2), 30)
            await ha.simulate("binary_sensor.eye", "off")
            await run_until(hm, clock, clock.now() + timedelta(minutes=5))
        await hm.settled()
        assert hm.model.entities["binary_sensor.eye"].device_class == kind
        assert not [f for f in hm._to_confirm() if f.field == "senses"]
        found = hm.knowledge.get("entity", "binary_sensor.eye", "senses")
        assert found is not None and (found.source, found.status) == ("behaviour", "confirmed")
        await ha.simulate("binary_sensor.eye", "on")
        await run_until(hm, clock, clock.now() + timedelta(seconds=5), 5)
        assert ha.states["light.kitchen"].state == "on"
        # And it can be taken back.
        assert await hm.answer_knowledge("entity:binary_sensor.eye:senses", False)
        assert hm.model.entities["binary_sensor.eye"].device_class is None
    finally:
        await hm.stop()


@pytest.mark.parametrize(
    "name", ["Bewegingsmelder batterij laag", "Motion detection enabled", "Iemand thuis", "Deur"]
)
async def test_what_only_sounds_like_it_is_no_motion_sensor(tmp_path: Path, name: str) -> None:
    clock = SimulatedClock(at(10, 18))
    eye: Thing = ("binary_sensor.eye", "kitchen", name, "off", None, None)
    ha = make(clock, {"kitchen": "Keuken"}, [lamp("kitchen"), eye])
    hm = await begin(ha, clock, tmp_path)
    try:
        assert hm.sense_doubts() == {}
    finally:
        await hm.stop()


# -- what a second look at these repairs found ---------------------------------------------------


@pytest.mark.parametrize(
    ("name", "role"),
    [
        ("Slaapkamer met badkamer", "bedroom"),
        ("Schlafzimmer mit Bad", "bedroom"),
        ("Master bedroom ensuite", "bedroom"),
        ("Chambre avec salle de bain", "bedroom"),
        ("Dormitorio con baño", "bedroom"),
        ("Ensuite bathroom", "bathroom"),
        ("Guest Bathroom", "bathroom"),
        ("Badkamer kinderen", "bathroom"),
        ("Woonkamer met open keuken", "living"),
        ("Slaapkamer en badkamer", "bedroom"),
        ("Schlafzimmer/Bad", "bedroom"),
        ("Bedroom & bathroom", "bedroom"),
        ("Chambre et salle de bain", "bedroom"),
        ("Children's bathroom", "bathroom"),
        ("Guest's toilet", "toilet"),
        ("Guest and kids bathroom", "bathroom"),
        ("Badkamer en toilet", "bathroom"),
    ],
)
def test_what_belongs_to_a_room_is_not_the_room(name: str, role: str) -> None:
    """Nobody wants a light over the bed at two in the morning, because there is a bathroom to
    the bedroom."""
    words = role_words(load_languages([ROOT / "knowledge" / "languages"]))
    assert area_role(Area("x", name), words) == role


async def test_the_next_one_who_comes_in_is_nobody_in_the_dark(tmp_path: Path) -> None:
    """Somebody walks in from the hall two minutes after the lamp went out: that teaches no
    longer wait. A wave in a silent house does, up to twice what fits such a room."""
    clock = SimulatedClock(at(10, 18))
    rooms = {"bath": "Badkamer", "hall": "Hal"}
    ha = make(clock, rooms, [lamp("bath"), motion("bath"), motion("hall")], ("home", "home"))
    hm = await begin(ha, clock, tmp_path)
    learning = hm.learning
    assert learning is not None

    def wait() -> float:
        return learning.value("light_off_leave", "bath", "*", "hold_minutes") or 3.0

    async def visit(from_hall: bool) -> None:
        if from_hall:
            await ha.simulate("binary_sensor.hall", "on")
            await run_until(hm, clock, clock.now() + timedelta(seconds=5), 5)
            await ha.simulate("binary_sensor.hall", "off")
        await ha.simulate("binary_sensor.bath", "on")
        await run_until(hm, clock, clock.now() + timedelta(seconds=30), 10)
        await ha.simulate("binary_sensor.bath", "off")
        while ha.states["light.bath"].state == "on":
            await run_until(hm, clock, clock.now() + timedelta(seconds=30), 30)
        await run_until(hm, clock, clock.now() + timedelta(seconds=30), 30)

    try:
        for _ in range(6):
            await visit(True)
        assert wait() == 3.0
        for _ in range(12):
            await visit(False)
        assert 3.0 < wait() <= 6.0
    finally:
        await hm.stop()


async def test_who_comes_home_right_after_we_are_leaving(tmp_path: Path) -> None:
    """ "We gaan weg", and a second later the other one comes home: the house is not empty."""
    clock = SimulatedClock(at(10, 14))
    ha = make(clock, {"living": "Woonkamer"}, [lamp("living")], ("home", "not_home"))
    hm = await begin(ha, clock, tmp_path)
    try:
        await hm.set_house_mode("away")
        await ha.simulate("person.resident_2", "home")
        await run_until(hm, clock, clock.now() + timedelta(minutes=5))
        assert hm.world is not None and hm.world.modes.mode is HouseMode.HOME
    finally:
        await hm.stop()


@pytest.mark.parametrize("autonomous", [False, True])
async def test_reading_by_a_lamp_after_the_usual_bedtime(tmp_path: Path, autonomous: bool) -> None:
    """R3-P2-23 with a learned bedtime: a motion sensor, and someone who turns a page now and then.
    On Autonoom HouseMind puts the lamp out while they sit still: that is no one gone to bed. Once
    somebody moves in the bedroom, or puts the lamp out, it is."""
    clock = SimulatedClock(at(10, 21))
    rooms = {"living": "Woonkamer", "bedroom": "Slaapkamer"}
    things = [lamp("living"), motion("living"), motion("bedroom")]
    ha = make(clock, rooms, things)
    hm = await begin(ha, clock, tmp_path, autonomous=autonomous)
    world = hm.world
    assert world is not None
    world.bed_at = lambda local, today, tomorrow: at(10, 23).astimezone(ZONE)
    try:
        if not autonomous:
            await ha.simulate("light.living", "on", by=Source.PERSON)
        for _ in range(4):
            await ha.simulate("binary_sensor.living", "on")
            await run_until(hm, clock, clock.now() + timedelta(minutes=1), 30)
            await ha.simulate("binary_sensor.living", "off")
            await run_until(hm, clock, clock.now() + timedelta(minutes=39))
            assert world.modes.mode is HouseMode.HOME, clock.now()
        await ha.simulate("binary_sensor.bedroom", "on")
        await run_until(hm, clock, clock.now() + timedelta(minutes=2), 30)
        await ha.simulate("binary_sensor.bedroom", "off")
        await run_until(hm, clock, clock.now() + timedelta(minutes=25))
        assert world.modes.mode is HouseMode.SLEEP
    finally:
        await hm.stop()


def test_the_names_of_what_sees_people() -> None:
    texts = load_languages([ROOT / "knowledge" / "languages"])
    senses = {
        what: [*daily_words(texts, word), *texts.senses.get(what, ())]
        for what, word in SENSES.items()
    }

    def says(name: str) -> str | None:
        house = make(
            SimulatedClock(at(10, 12)),
            {"a": "A"},
            [("binary_sensor.x", "a", name, "off", None, {})],
        ).model
        words = {SENSES[k]: v for k, v in senses.items()}
        words[NOT_A_SENSE] = daily_words(texts, NOT_A_SENSE)
        entity = house.entities["binary_sensor.x"]
        return kind_in_words(house, entity, words, SENSES, NOT_A_SENSE)

    for no in ("Aanwezigheidssimulatie", "Anwesenheitssimulation", "Bewegungsmelderbatterie"):
        assert says(no) is None, no
    assert says("客厅人体传感器") == "motion"
    assert says("Beweging hal") == "motion"
