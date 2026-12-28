"""More people than phones (E3.54, B-508, design 176). With one phone in Home Assistant it said
"one person home" while several walked around, and all night while three slept. Now the rooms that
see someone at the same time for a few minutes add up, with as many as their sensor counts, and
the number stays while no outside door opens and no phone leaves. Someone walking from one room
into the next is no second person. Each test fails without the change; what it checks is its
docstring."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.core.clock import SimulatedClock
from housemind.core.model import Area, Device, Entity, HouseModel, State
from housemind.runtime import HouseMind
from housemind.server import views
from housemind.world.heads import Counters, HeadCount, load_people_words, together
from tests.test_groups import ROOT, _house

WORDS = load_people_words([ROOT / "knowledge"])
T0 = datetime(2026, 12, 28, 21, 0, tzinfo=UTC)


def _bedrooms(ha: Any, clock: SimulatedClock) -> None:
    """A presence sensor in each bedroom; Home Assistant has only one resident at home."""
    for area in ("bedroom", "bedroom_child"):
        sensor = f"binary_sensor.{area}_presence"
        ha.model.entities[sensor] = Entity(
            sensor, f"r-{sensor}", sensor, area_id=area, device_class="occupancy"
        )
        ha.states[sensor] = State(sensor, "off", {}, clock.now())
    for person in ("person.resident_2", "person.resident_3"):
        ha.states[person] = State(person, "not_home", {}, clock.now())


async def _minutes(hm: HouseMind, clock: SimulatedClock, minutes: int) -> None:
    for _ in range(minutes):
        await clock.advance(60)
        await hm.tick()


async def test_two_rooms_seen_at_once_are_two_people(tmp_path: Path) -> None:
    """Someone in each bedroom, for a few minutes at the same time: "minstens 2 mensen thuis",
    while Home Assistant says one. It stays two when a sensor sees nobody any more – nobody can
    have left – until an outside door opened and an hour went by."""
    hm, ha, clock = await _house(tmp_path, _bedrooms)
    assert "1 persoon thuis" in await views.status_line(hm, "nl", 3)
    await ha.simulate("binary_sensor.bedroom_presence", "on")
    await ha.simulate("binary_sensor.bedroom_child_presence", "on")
    await _minutes(hm, clock, 4)
    line = await views.status_line(hm, "nl", 3)
    assert "minstens 2 mensen thuis" in line, line
    assert "at least 2 people home" in await views.status_line(hm, "en", 3)
    await ha.simulate("binary_sensor.bedroom_child_presence", "off")
    await _minutes(hm, clock, 90)
    assert "minstens 2 mensen thuis" in await views.status_line(hm, "nl", 3)
    assert hm.world is not None and hm.world.doors
    door = sorted(hm.world.doors)[0]
    await ha.simulate(door, "on")
    await ha.simulate(door, "off")
    await _minutes(hm, clock, 5)
    assert "minstens 2 mensen thuis" in await views.status_line(hm, "nl", 3)  # not at once
    await _minutes(hm, clock, 60)
    assert "1 persoon thuis" in await views.status_line(hm, "nl", 3)
    await hm.stop()


async def test_the_screen_vesta_and_an_ai_say_the_same_and_it_decides_nothing(
    tmp_path: Path,
) -> None:
    """Vesta with an AI said "one resident is home" next to a screen with two."""
    hm, ha, clock = await _house(tmp_path, _bedrooms)
    await ha.simulate("binary_sensor.bedroom_presence", "on")
    await ha.simulate("binary_sensor.bedroom_child_presence", "on")
    await _minutes(hm, clock, 4)
    facts = hm.house_facts("Hoeveel mensen zijn er in huis?")
    assert facts["residents_home"] == 2 and facts["perhaps_more_home"] is True
    said = await hm.talk("Hoeveel mensen zijn er thuis?", "nl", 2, "demo-user-1")
    assert "2 mensen" in said["text"], said
    assert hm.world is not None
    assert hm.world.look(clock.now()).residents_home == 1  # what HouseMind decides by
    await hm.stop()


async def test_the_number_is_kept_over_a_restart(tmp_path: Path) -> None:
    hm, ha, clock = await _house(tmp_path, _bedrooms)
    await ha.simulate("binary_sensor.bedroom_presence", "on")
    await ha.simulate("binary_sensor.bedroom_child_presence", "on")
    await _minutes(hm, clock, 5)
    await ha.simulate("binary_sensor.bedroom_child_presence", "off")
    await _minutes(hm, clock, 1)
    await hm.stop()
    again = HouseMind(clock, ha, hm.paths)
    await again.start(autorun=False)
    await _minutes(again, clock, 60)
    assert "minstens 2 mensen thuis" in await views.status_line(again, "nl", 3)
    await again.stop()


@pytest.mark.parametrize(("role", "counts"), [("hall", True), ("garage", True), ("outside", False)])
async def test_a_hall_and_a_garage_count_and_outside_never(
    tmp_path: Path, role: str, counts: bool
) -> None:
    """The administrator, 28-12-2026: a sensor in the hall or the garage counts; whoever walks
    outside does not."""

    def more(ha: Any, clock: SimulatedClock) -> None:
        _bedrooms(ha, clock)
        ha.model.areas["extra"] = Area("extra", "Extra")
        ha.model.entities["binary_sensor.extra"] = Entity(
            "binary_sensor.extra", "r-extra", "Extra", area_id="extra", device_class="occupancy"
        )
        ha.states["binary_sensor.extra"] = State("binary_sensor.extra", "off", {}, clock.now())

    hm, ha, clock = await _house(tmp_path, more)
    hm.area_roles["extra"] = role
    if role == "hall":
        assert hm.world is not None
        hm.world.occupancy.ways.add("extra")
    await ha.simulate("binary_sensor.bedroom_presence", "on")
    await ha.simulate("binary_sensor.extra", "on")
    await _minutes(hm, clock, 4)
    line = await views.status_line(hm, "nl", 3)
    assert ("minstens 2 mensen thuis" in line) is counts, line
    await hm.stop()


async def test_an_animal_in_the_hall_at_night_is_no_person(tmp_path: Path) -> None:
    """Where a pet may be: by day whoever its sensor sees counts while they are seen, and is not
    remembered; while the house sleeps it is the pet (E3.36)."""

    def with_dog(ha: Any, clock: SimulatedClock) -> None:
        _bedrooms(ha, clock)

    hm, ha, clock = await _house(tmp_path, with_dog)
    assert hm.world is not None
    hm.world.occupancy.pet_areas.add("bedroom_child")
    await ha.simulate("binary_sensor.bedroom_presence", "on")
    await ha.simulate("binary_sensor.bedroom_child_presence", "on")
    await _minutes(hm, clock, 4)
    assert hm.world.people_shown(clock.now()) == (2, True)
    await ha.simulate("binary_sensor.bedroom_child_presence", "off")
    await _minutes(hm, clock, 1)
    assert hm.world.people_shown(clock.now()) == (1, False)  # it may have been the dog
    await hm.stop()


# -- how it adds up ----------------------------------------------------------------------------


def _at(hours: float) -> datetime:
    return T0 + timedelta(hours=hours)


def test_nobody_can_be_gone_while_the_doors_stay_shut() -> None:
    heads = HeadCount()
    heads.look(T0, 3, 3, 1)
    for hours in (1, 6, 11):
        heads.look(_at(hours), 1, 1, 1)
        assert heads.most(_at(hours)) == 3
    assert heads.most(_at(13)) == 1  # that is too long ago
    # Without a sensor on an outside door nothing says so: an hour.
    other = HeadCount()
    other.look(T0, 3, 3, 1, watched=False)
    other.look(_at(1.5), 1, 1, 1, watched=False)
    assert other.most(_at(1.5)) == 1


def test_after_a_door_an_hour_and_many_doors_never_begin_it_anew() -> None:
    """A party goes home one by one: at first every door that moved began the time again."""
    heads = HeadCount()
    heads.look(T0, 5, 5, 1)
    for tenth in range(1, 13):
        heads.look(_at(tenth / 6), 1, 1, 1, _at(tenth / 6))
        assert heads.most(_at(tenth / 6)) == (5 if tenth <= 7 else 1)


def test_who_sleeps_does_not_walk_out_unseen() -> None:
    """At seven one of three goes out with the dog: the two asleep are still home at nine. By
    day everyone may have gone along."""
    heads = HeadCount()
    heads.look(T0, 3, 3, 1)
    heads.look(_at(8), 1, 1, 1, _at(8), moving=1, abed=True)
    heads.look(_at(8.01), 1, 1, 1, _at(8.01), moving=1, abed=True)  # it shuts: the same time
    assert heads.most(_at(8.5)) == 3 and heads.most(_at(10)) == 2
    by_day = HeadCount()
    by_day.look(T0, 3, 3, 1)
    by_day.look(_at(8), 1, 1, 1, _at(8))
    assert by_day.most(_at(10)) == 1


def test_a_phone_that_leaves_is_one_less() -> None:
    heads = HeadCount()
    heads.look(T0, 3, 3, 2)
    heads.look(_at(0.2), 1, 1, 1, _at(0.1))
    assert heads.most(_at(0.2)) == 2
    kept = HeadCount()
    kept.restore(heads.kept())
    assert kept.most(_at(0.2)) == 2 and kept.phones == 1
    heads.clear()
    assert heads.most(_at(0.2)) == 0


def test_rooms_with_one_sensor_are_one_place() -> None:
    assert together([({"a"}, 1), ({"a", "b"}, 2), ({"c"}, 1)]) == 3


@pytest.mark.parametrize(
    ("name", "counts"),
    [
        ("Zone 1 Target Count", True),
        ("Aantal personen", True),
        ("Person count", True),
        ("People count today", False),
        ("Personen", False),
        ("Page Counter", False),
        ("People count in", False),
    ],
)
def test_which_sensor_counts_people(name: str, counts: bool) -> None:
    assert WORDS.counts_people(name) is counts


def test_a_sensor_that_counts_says_how_many() -> None:
    """Three minutes without a break: a radar often sees one person twice for a moment."""
    model = HouseModel()
    model.areas["a"] = Area("a", "Kamer")
    model.devices["d"] = Device("d", "Radar", "a")
    for at, name in enumerate(("Zone 1 Target Count", "Target 1 Distance", "Target 2 Distance")):
        model.entities[f"sensor.s{at}"] = Entity(
            f"sensor.s{at}", f"r{at}", "x", "d", "a", original_name=name
        )
    counters = Counters()
    counters.index(model, WORDS, model.area_of)
    states = {f"sensor.s{at}": State(f"sensor.s{at}", "0", {}, T0) for at in range(3)}
    states["sensor.s1"] = State("sensor.s1", "2100", {}, T0)
    states["sensor.s2"] = State("sensor.s2", "3400", {}, T0)
    counters.look(states, T0)
    assert counters.of("a", T0 + timedelta(minutes=1)) == 0
    assert counters.of("a", T0 + timedelta(minutes=3)) == 2
    states["sensor.s2"] = State("sensor.s2", "0", {}, T0)
    counters.look(states, T0 + timedelta(minutes=4))
    assert counters.of("a", T0 + timedelta(minutes=4)) == 1


async def test_walking_from_one_room_to_the_next_is_one_person(tmp_path: Path) -> None:
    """One person walks from the bedroom into the child's room: the bedroom's sensor still sees
    them for a minute. That is no second person."""
    hm, ha, clock = await _house(tmp_path, _bedrooms)
    await ha.simulate("binary_sensor.bedroom_presence", "on")
    await _minutes(hm, clock, 5)
    await ha.simulate("binary_sensor.bedroom_child_presence", "on")
    await _minutes(hm, clock, 1)
    await ha.simulate("binary_sensor.bedroom_presence", "off")
    await _minutes(hm, clock, 4)
    assert "1 persoon thuis" in await views.status_line(hm, "nl", 3)
    await hm.stop()
