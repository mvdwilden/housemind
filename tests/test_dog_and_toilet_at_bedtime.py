"""The house goes to sleep again, and the dog gets no light at bedtime (16-12-2026).

Found in a real house: for a week the house never went to sleep at night, so the pet rule –
"while the house sleeps, what only a sensor in the hall sees is perhaps the dog" – never began,
and the hall light went on for the dog in the evening. Three causes, each fixed here:

- the toilet's door was shut behind someone who had just left, and its light went out by a
  timer: HouseMind thought someone sat in there all night. Closed and dark is nobody now;
- two cupboard lamps on Altijd aan in the bedrooms counted, after a restart, as "someone is
  awake there" for twelve hours. A lamp on Altijd aan never does now;
- the dog walking through the hall kept the house up, because the pet rule waited for the house
  to sleep. The administrator: "Ik wil gedurende de nacht (naar bed gaan, slapen) dat er geen
  licht aan gaat als er beweging is, als het is ingesteld." Now in a hall where pets may be,
  from the evening on: where a camera there tells a person from an animal it decides at once;
  else once everyone has left the living rooms. A living room stays as it was: someone up late
  there is someone.

Written from the residents' side; each test fails without the fix."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from housemind.brain.levels import Standen
from housemind.core.model import Entity, Source, State
from housemind.knowledge.area_roles import PASSING_ROLES
from housemind.knowledge.catalog import Catalog
from housemind.safety.gate import ActionRequest
from housemind.world.house_mode import HouseMode
from housemind.world.occupancy import OccupancyModel
from tests.test_house_modes import _ticks
from tests.test_house_sleeps import _add, _quiet_night
from tests.test_one_door_room import DOOR, KEY, LAMP, _door, _house, _move
from tests.test_pets_asleep import INDOORS, Rig, _change, _lit, _model

T0 = datetime(2026, 11, 20, 21, 40, tzinfo=UTC)  # 22:40 in Amsterdam: the evening


# -- the toilet: closed and dark is nobody --------------------------------------------------


async def test_a_light_out_behind_the_shut_door_is_nobody(tmp_path: Path) -> None:
    """As in the real house: the door opens, an automation puts the light on, the door shuts –
    someone in. Ten minutes later the automation puts the light out; the door stays shut. Nobody
    sits in the dark: the toilet is empty. Whoever is still in puts the light on: someone."""
    hm, clock, ha = await _house(tmp_path)
    assert hm.world is not None
    await _move(ha, clock, hm, "on")
    await ha.simulate(LAMP, "on", by=Source.AUTOMATION)
    await _move(ha, clock, hm, "off")
    assert hm.world.occupancy.areas["toilet"].box == "in"
    await clock.advance(10 * 60)
    await ha.simulate(LAMP, "off", by=Source.AUTOMATION)
    await clock.advance(3)
    await hm.tick()
    assert hm.world.occupancy.areas["toilet"].box == "empty"
    assert not hm.world.snapshot(clock.now()).occupancy["toilet"].occupied
    await ha.simulate(LAMP, "on", by=Source.PHYSICAL)  # still in after all
    await clock.advance(3)
    await hm.tick()
    assert hm.world.occupancy.areas["toilet"].box == "in"
    await hm.stop()


async def test_the_light_put_out_at_the_open_door_is_someone_leaving(tmp_path: Path) -> None:
    """The door opened and shut once without anyone going in, so the count is the wrong way
    round. Then someone leaves: the door opens, a hand puts the light out, the door shuts behind
    them. Nobody is in – also with the count the wrong way round."""
    hm, clock, ha = await _house(tmp_path)
    assert hm.world is not None
    await _move(ha, clock, hm, "on")  # someone goes in …
    await ha.simulate(LAMP, "on", by=Source.PHYSICAL)
    await _move(ha, clock, hm, "off")  # … and shuts the door
    await _move(ha, clock, hm, "on")  # opened and shut without going out:
    await _move(ha, clock, hm, "off")  # "empty", the wrong way round
    await _move(ha, clock, hm, "on")  # now they leave: the door opens,
    await ha.simulate(LAMP, "off", by=Source.PHYSICAL)  # the light goes out by hand,
    await _move(ha, clock, hm, "off")  # and the door shuts behind them
    assert hm.world.occupancy.areas["toilet"].box == "empty"
    await hm.stop()


async def test_the_toilet_no_longer_keeps_the_house_up(tmp_path: Path) -> None:
    """At 22:30 someone uses the toilet with the door open and shuts it on the way out; a timer
    puts its light out. Twenty quiet minutes later the house sleeps."""
    hm, ha = await _quiet_night(tmp_path)
    await _door(hm, ha, device_class="door")  # type: ignore[arg-type]
    assert await hm.answer_knowledge(KEY, True)  # type: ignore[attr-defined]
    assert hm.world.occupancy.boxes == {"toilet": DOOR}  # type: ignore[attr-defined]
    await ha.simulate(DOOR, "on")  # type: ignore[attr-defined]
    await ha.simulate(LAMP, "on", by=Source.AUTOMATION)  # type: ignore[attr-defined]
    await hm.clock.advance(120)  # type: ignore[attr-defined]
    await ha.simulate(DOOR, "off")  # type: ignore[attr-defined]  # shut behind them
    await hm.tick()  # type: ignore[attr-defined]
    await hm.clock.advance(8 * 60)  # type: ignore[attr-defined]
    await ha.simulate(LAMP, "off", by=Source.AUTOMATION)  # type: ignore[attr-defined]
    await _ticks(hm, 45)  # type: ignore[arg-type]
    assert hm.world.modes.mode is HouseMode.SLEEP  # type: ignore[attr-defined]
    await hm.stop()  # type: ignore[attr-defined]


# -- Altijd aan is nobody awake -------------------------------------------------------------


async def test_a_lamp_on_always_on_in_a_bedroom_lets_the_house_sleep(tmp_path: Path) -> None:
    """A cupboard lamp in the bedroom is on Altijd aan; Home Assistant restarted an hour ago, so
    it has been on for only an hour. It is no one awake: after 20 quiet minutes the house sleeps.
    The same lamp switched on by a hand is someone reading in bed: the house stays awake."""
    hm, ha = await _quiet_night(tmp_path)
    cupboard = Entity("light.bedroom_cupboard", "r-cup", "Kast", None, "bedroom")
    await _add(hm, ha, cupboard, "on", 1)
    assert await hm.levels_save(cupboard.entity_id, {**Standen().to_json(), "keep": "on"})  # type: ignore[attr-defined]
    await _ticks(hm, 45)  # type: ignore[arg-type]
    assert hm.world.modes.mode is HouseMode.SLEEP  # type: ignore[attr-defined]
    await hm.stop()  # type: ignore[attr-defined]
    awake, ha2 = await _quiet_night(tmp_path / "b")
    await _add(awake, ha2, cupboard, "on", 1)
    await _ticks(awake, 45)  # type: ignore[arg-type]
    assert awake.world.modes.mode is HouseMode.HOME  # type: ignore[attr-defined]
    await awake.stop()  # type: ignore[attr-defined]


# -- the dog in the hall from the evening on ------------------------------------------------


def _hall_with_dog() -> OccupancyModel:
    occ = OccupancyModel(_model(), pet_areas={"hall"})
    occ.ways = {"hall", "landing"}  # the hall is a room people walk through
    occ.update(_change("binary_sensor.hall_presence", "on"), T0)
    return occ


def test_in_the_evening_the_dog_in_the_hall_is_no_one_once_everyone_went_to_bed() -> None:
    """At 22:40 everyone has left the living rooms: what the hall's sensor sees is perhaps the
    dog – no one there. While someone is still up downstairs it is someone, as before; so it is
    outside the evening."""
    occ = _hall_with_dog()
    assert not occ.evaluate(T0, evening=True, gone_to_bed=True, indoors=INDOORS)["hall"].occupied
    occ = _hall_with_dog()
    assert occ.evaluate(T0, evening=True, gone_to_bed=False, indoors=INDOORS)["hall"].occupied
    occ = _hall_with_dog()
    assert occ.evaluate(T0, evening=False, gone_to_bed=True, indoors=INDOORS)["hall"].occupied


def test_a_camera_in_the_hall_decides_from_the_evening_on() -> None:
    """The hall has a camera that tells a person from an animal: from the evening on it decides,
    also while someone is still up downstairs. A person it sees is someone."""
    model = _model()
    model.entities["binary_sensor.hall_person"] = Entity(
        "binary_sensor.hall_person", "r7", "Hall person detected", area_id="hall"
    )
    states = {"binary_sensor.hall_person": State("binary_sensor.hall_person", "off", {}, T0)}
    occ = OccupancyModel(model, pet_areas={"hall"})
    occ.ways = {"hall"}
    occ.set_eyes({"hall": {"binary_sensor.hall_person"}}, states)
    occ.update(_change("binary_sensor.hall_presence", "on"), T0)
    assert not occ.evaluate(T0, evening=True, indoors=INDOORS)["hall"].occupied
    occ.seen("hall", T0)
    assert occ.evaluate(T0, evening=True, indoors=INDOORS)["hall"].occupied


def test_a_living_room_with_a_pet_stays_someones_until_the_house_sleeps() -> None:
    """A pet in a room that is no hall: someone up late there is someone, as before – there the
    pet rule waits until the house sleeps."""
    occ = OccupancyModel(_model(), pet_areas={"hall"})
    occ.ways = {"landing"}  # here the "hall" area is no room people walk through
    occ.update(_change("binary_sensor.hall_presence", "on"), T0)
    assert occ.evaluate(T0, evening=True, gone_to_bed=True, indoors=INDOORS)["hall"].occupied


def _rig(catalog: Catalog, start: datetime) -> Rig:
    """The family demo house, its halls known as rooms people walk through – as the runtime
    sorts them."""
    rig = Rig(catalog, start)
    roles = rig.world.area_roles
    rig.world.occupancy.ways = {a for a, r in roles.items() if r in PASSING_ROLES}
    assert "hall" in rig.world.occupancy.ways and "hall" in rig.world.pet_areas
    return rig


async def _walk(rig: Rig, sensor: str) -> list[ActionRequest]:
    await rig.set(sensor, "on")
    requests = rig.run()
    await rig.clock.advance(60)
    rig.run()
    await rig.set(sensor, "off")
    await rig.clock.advance(60)
    rig.run()
    return requests


async def test_the_dog_gets_no_light_at_bedtime_and_lets_the_house_sleep(catalog: Catalog) -> None:
    """22:40, everyone went to bed: the dog walks through the hall now and then. No hall light,
    and twenty quiet minutes later the house sleeps – the dog no longer keeps it up."""
    rig = _rig(catalog, T0)
    await rig.set("binary_sensor.living_presence", "on")  # the last one still up …
    rig.run()
    await rig.clock.advance(60)
    await rig.set("binary_sensor.living_presence", "off")  # … goes to bed
    rig.run()
    await rig.clock.advance(3 * 60)
    rig.run()
    assert rig.world.modes.mode is HouseMode.HOME
    for _ in range(4):
        requests = await _walk(rig, "binary_sensor.hall_motion")
        assert not _lit(requests, "light.hall")
        await rig.clock.advance(5 * 60)
        rig.run()
    await rig.clock.advance(10 * 60)
    rig.run()
    assert rig.world.modes.mode is HouseMode.SLEEP


async def test_someone_going_to_bed_from_the_living_room_gets_the_hall_light(
    catalog: Catalog,
) -> None:
    """22:40, someone leaves the living room and walks through the hall to bed: a person, so the
    hall light goes on. Before the evening – 20:00 – the hall is as it was."""
    rig = _rig(catalog, T0)
    await rig.set("binary_sensor.living_presence", "on")
    rig.run()
    await rig.clock.advance(60)
    await rig.set("binary_sensor.living_presence", "off")
    rig.run()
    await rig.clock.advance(20)
    await rig.set("binary_sensor.hall_motion", "on")
    assert _lit(rig.run(), "light.hall")
    early = _rig(catalog, T0 - timedelta(hours=2, minutes=40))
    await early.set("binary_sensor.living_presence", "off")
    early.run()
    await early.clock.advance(5 * 60)
    early.run()
    await early.set("binary_sensor.hall_motion", "on")
    assert _lit(early.run(), "light.hall")
