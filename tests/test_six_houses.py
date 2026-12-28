"""Six kinds of houses (Source of Truth 14; final audit of 0.5.0, R3-P2-45): an ordinary one, the
least there can be, one that is quite different, one where much is missing, a very big one, and one
where things go wrong. Whatever changes in what HouseMind recognises or decides must hold in all
of them: it starts, gives light where it can, does nothing strange, and guards against smoke."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path

import pytest

from housemind.core.clock import SimulatedClock
from housemind.ha.fake import FakeHomeAssistant
from tests.own_house import DIM, Thing, at, begin, make, run_until

SMOKE = "binary_sensor.rook"


@dataclass
class House:
    """A house, and what must be so in it. ``light``: rooms where somebody who comes in at night
    fall gets light; ``dark``: lamps that cannot, whatever HouseMind asks of them."""

    ha: FakeHomeAssistant
    light: list[str] = field(default_factory=list)
    dark: list[str] = field(default_factory=list)
    never: list[str] = field(default_factory=list)  # never switched on or opened by itself


def _room(room: str, lamps: int = 1) -> list[Thing]:
    out: list[Thing] = [(f"binary_sensor.{room}", room, "Aanwezig", "off", "occupancy", None)]
    return out + [(f"light.{room}_{i}", room, f"Lamp {i}", "off", None, DIM) for i in range(lamps)]


def _smoke(room: str | None) -> Thing:
    return (SMOKE, room, "Rookmelder", "off", "smoke", None)


def ordinary(clock: SimulatedClock) -> House:
    rooms = {"woonkamer": "Woonkamer", "keuken": "Keuken", "hal": "Hal", "slaap": "Slaapkamer"}
    things = [t for room in rooms for t in _room(room)]
    things += [
        _smoke("hal"),
        ("cover.gordijn", "woonkamer", "Gordijn", "open", "curtain", {"current_position": 100}),
        ("switch.garagedeur", "hal", "Garagedeur", "off", None, None),
        ("switch.oven", "keuken", "Oven", "off", None, None),
    ]
    ha = make(clock, rooms, things, ("home", "home"), phones=True)
    return House(ha, ["woonkamer", "keuken"], never=["switch.garagedeur", "switch.oven"])


def least(clock: SimulatedClock) -> House:
    """One lamp, without a room, a person or a phone."""
    return House(make(clock, {}, [("light.enige", None, "Lamp", "off", None, DIM), _smoke(None)]))


def different(clock: SimulatedClock) -> House:
    """Finnish, in Fahrenheit, with ids that say nothing and devices without a kind."""
    rooms = {"a1": "Olohuone", "a2": "Keittiö", "a3": "Makuuhuone"}
    things: list[Thing] = []
    for number, room in enumerate(rooms):
        things += [
            (f"binary_sensor.x{number}", room, "Läsnäolo", "off", "occupancy", None),
            (f"light.y{number}", room, "Valo", "off", None, DIM),
        ]
    things.append(_smoke("a2"))
    ha = make(clock, rooms, things, language="fi")
    ha.config = replace(ha.config, temperature_unit="°F", country="FI")
    return House(ha, ["a1", "a2"])


def incomplete(clock: SimulatedClock) -> House:
    """No sun, nobody in Home Assistant, no phones, and rooms without a sensor."""
    rooms = {"woonkamer": "Woonkamer", "kamer": "Kamer 7"}
    things = [*_room("woonkamer"), ("light.kamer_0", "kamer", "Lamp", "off", None, DIM)]
    ha = make(clock, rooms, [*things, _smoke("woonkamer")], ())
    del ha.model.entities["sun.sun"]
    ha.states.pop("sun.sun", None)
    return House(ha, ["woonkamer"], never=["light.kamer_0"])


def big(clock: SimulatedClock) -> House:
    """Sixty rooms with four lamps each on three floors."""
    kinds = ("Woonkamer", "Keuken", "Kantoor", "Slaapkamer", "Badkamer", "Hal")
    rooms = {f"r{i}": f"{kinds[i % 6]} {i // 6 + 1}" for i in range(60)}
    things = [t for room in rooms for t in _room(room, 4)]
    floors = {room: f"f{i // 20}" for i, room in enumerate(rooms)}
    ha = make(clock, rooms, [*things, _smoke("r0")], ("home",) * 4, floors=floors)
    return House(ha, ["r0", "r1", "r2", "r30", "r55"])


def faulty(clock: SimulatedClock) -> House:
    """A lamp that answers with an error, one out of reach, a sensor that says nonsense."""
    rooms = {"woonkamer": "Woonkamer", "keuken": "Keuken"}
    things = [*_room("woonkamer", 3), *_room("keuken")]
    nonsense = {"unit_of_measurement": "°C"}
    things += [
        _smoke("keuken"),
        ("sensor.temp", "woonkamer", "Temperatuur", "nan", "temperature", nonsense),
        ("sensor.lux", "woonkamer", "Licht", "unavailable", "illuminance", None),
    ]
    ha = make(clock, rooms, things)
    ha.failing_entities.add("light.woonkamer_0")
    ha.states["light.woonkamer_1"] = replace(ha.states["light.woonkamer_1"], state="unavailable")
    return House(ha, ["woonkamer", "keuken"], dark=["light.woonkamer_0", "light.woonkamer_1"])


HOUSES = (ordinary, least, different, incomplete, big, faulty)


@pytest.mark.parametrize("build", HOUSES, ids=lambda b: b.__name__)
async def test_whatever_house_it_is(
    tmp_path: Path, build: Callable[[SimulatedClock], House], caplog: pytest.LogCaptureFixture
) -> None:
    clock = SimulatedClock(at(10, 17, 30))
    house = build(clock)
    ha = house.ha
    hm = await begin(ha, clock, tmp_path)
    try:
        assert hm.safe_mode is None and not hm.starting.left_out
        await run_until(hm, clock, clock.now() + timedelta(minutes=5))
        assert not [s for e, s in ha.states.items() if e.startswith("light.") and s.state == "on"]
        for room in house.light:  # dark, and somebody comes in
            sensor = next(
                e.entity_id
                for e in ha.model.entities.values()
                if e.device_class == "occupancy" and e.area_id == room
            )
            await ha.simulate(sensor, "on")
            await run_until(hm, clock, clock.now() + timedelta(seconds=20), 5)
            lamps = {e.entity_id for e in ha.model.entities.values() if e.area_id == room}
            on = {e for e in lamps if e.startswith("light.") and ha.states[e].state == "on"}
            can = {e for e in lamps if e.startswith("light.")} - set(house.dark)
            assert on and on <= can, room
            await ha.simulate(sensor, "off")
            await run_until(hm, clock, clock.now() + timedelta(minutes=2), 30)
        await run_until(hm, clock, at(10, 23, 30))  # nobody anywhere: the lamps go out again
        lit = [e for e, s in ha.states.items() if e.startswith("light.") and s.state == "on"]
        assert lit == []
        asked = {entity for _, entity, _ in ha.calls}
        assert not asked & set(house.never)

        before = len(ha.calls)
        await ha.simulate(SMOKE, "on")
        await hm.settled()
        await run_until(hm, clock, clock.now() + timedelta(seconds=10), 5)
        put_on = {e for a, e, _ in ha.calls[before:] if a == "light.turn_on"}
        lamps = {e for e in ha.model.entities if e.startswith("light.")}
        assert put_on >= lamps - set(house.dark)
        assert any(t.startswith("emergency") for t in hm._raised)
        assert not {e for _, e, _ in ha.calls} & {n for n in house.never if "switch" in n}
    finally:
        await hm.stop()
    assert not [r for r in caplog.records if r.levelname == "ERROR"]
