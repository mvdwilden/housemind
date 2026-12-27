"""What protects people goes before everything else (E3.2, E9.7, E9.18, E9.31; final audit,
R3-P2-05, R3-P2-06, R3-P2-08): the question about a smoke detector without a kind, the empty
battery of one, and a call button that calls the right number. Each test fails without the
change."""

from __future__ import annotations

from dataclasses import replace
from datetime import time, timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain import alarm_reaction
from housemind.brain.notify import Kind
from housemind.core.clock import SimulatedClock
from housemind.parts.understanding import KLOPT
from housemind.runtime import HouseMind
from tests.own_house import DIM, at, begin, make

ROOMS = {"attic": "Zolder", "living": "Woonkamer"}
LAMP = ("light.attic", "attic", "Lamp", "off", None, DIM)
SMOKE = ("binary_sensor.smoke", "attic", "Rookmelder zolder", "off", None, None)
ASK = "knowledge:entity:binary_sensor.smoke:detector"


async def _house(
    tmp_path: Path, *things: tuple[Any, ...], level: int = 3, hour: int = 12
) -> tuple[HouseMind, Any, SimulatedClock]:
    clock = SimulatedClock(at(10, hour))
    ha = make(clock, ROOMS, things, phones=True)
    return await begin(ha, clock, tmp_path, level=level), ha, clock


async def _on(hm: HouseMind, clock: SimulatedClock, minutes: int) -> None:
    for _ in range(minutes // 5):
        await clock.advance(300)
        await hm.tick()
    await hm.settled()


def _phone(ha: Any) -> list[str]:
    return [str(n[2]) for n in ha.notifications]


def _asked(ha: Any) -> list[str]:
    return [t for t in _phone(ha) if "zegt niet wat voor soort het is" in t]


@pytest.mark.parametrize("level", [1, 2, 3, 4])
async def test_every_administrator_hears_about_a_smoke_detector(tmp_path: Path, level: int) -> None:
    """On whatever level: on the phone, on the first day, with the two answers."""
    hm, ha, clock = await _house(tmp_path, LAMP, SMOKE, level=level)
    await _on(hm, clock, 30)
    asked = [n for n in ha.notifications if "Rookmelder zolder" in str(n[2])]
    assert len(asked) == 1 and "rookmelder" in str(asked[0][2])
    assert len(asked[0][3]["actions"]) == 2
    await _on(hm, clock, 120)
    assert len([t for t in _phone(ha) if "Rookmelder zolder" in t]) == 1  # once is enough
    await hm.stop()


async def test_it_goes_before_another_question(tmp_path: Path) -> None:
    """Something else is still waiting for an answer: that does not hold this one up."""
    hm, _, clock = await _house(tmp_path, LAMP, SMOKE, level=2)
    hm._raised["knowledge:entity:switch.other:role"] = ("learning", "admins", clock.now())  # type: ignore[assignment]
    waiting = hm._to_confirm
    other = next(iter(waiting()))
    hm._to_confirm = lambda: [*waiting(), _as(other, "switch.other", "role")]  # type: ignore[method-assign]
    assert hm.world is not None
    await hm._ask_knowledge(hm.world.snapshot(clock.now()))
    await hm.settled()
    assert ASK in hm._raised
    await hm.stop()


def _as(finding: Any, subject: str, field: str) -> Any:
    return replace(finding, subject=subject, field=field, value={"role": "light"})


async def test_a_question_from_before_goes_again_to_everyone(tmp_path: Path) -> None:
    """Asked in 0.6.7 of who was on Geïnformeerd only, and still open: it becomes the question
    that goes before all others, once."""
    hm, ha, clock = await _house(tmp_path, LAMP, SMOKE)
    assert hm.world is not None
    found = next(f for f in hm._to_confirm() if f.field == "detector")
    text_key, params = hm._question(found)
    snapshot = hm.world.snapshot(clock.now())
    await hm._raise(Kind.LEARNING, ASK, text_key, params, snapshot, "admins", KLOPT, to=[])
    assert not _asked(ha)
    await _on(hm, clock, 60)
    assert len(_asked(ha)) == 1 and hm._raised[ASK][0] is Kind.IMPORTANT
    await hm.stop()


async def test_not_in_the_night_and_the_next_one_at_once(tmp_path: Path) -> None:
    """A question can wait for the morning. Is one answered, then the next comes at once."""
    second = ("binary_sensor.leak", "living", "Waterlek keuken", "off", None, None)
    hm, ha, clock = await _house(tmp_path, LAMP, SMOKE, second, hour=2)
    await _on(hm, clock, 60)
    assert not _phone(ha)
    await _on(hm, clock, 9 * 60 + 30)  # half past twelve: also in a house that sleeps in
    assert len(_asked(ha)) == 1
    first = next(t for t in hm._raised if t.startswith("knowledge:"))
    assert await hm.answer_knowledge(first.split(":", 1)[1], True)
    await hm.settled()
    assert len(_asked(ha)) == 2 and _asked(ha)[0] != _asked(ha)[1]
    await hm.stop()


def _battery(i: int, level: str = "5") -> tuple[Any, ...]:
    return (f"sensor.b{i}", "living", f"Sensor {i}", level, "battery", None)


async def test_the_battery_of_a_smoke_detector_does_not_wait(tmp_path: Path) -> None:
    """Twelve other empty batteries: until now this one came on the third day. Now on the first,
    as important, for everyone, and besides the five of that day."""
    smoke = ("binary_sensor.smoke", "attic", "Rookmelder zolder", "off", "smoke", None)
    hm, ha, clock = await _house(tmp_path, LAMP, smoke, *[_battery(i) for i in range(12)])
    _same_device(hm, ha, "sensor.zz", "binary_sensor.smoke", "4")
    await _on(hm, clock, 30)
    rows = await hm.db.fetchall("SELECT topic, kind FROM notifications")
    of = {str(r["topic"]): str(r["kind"]) for r in rows if "battery" in str(r["topic"])}
    assert of.pop("maintenance:battery_safety:sensor.zz") == "important"
    assert len(of) == 5 and set(of.values()) == {"info"}
    assert any("Rookmelder zolder" in t and "4%" in t for t in _phone(ha))
    await hm.stop()


async def test_a_battery_does_not_wake_anyone(tmp_path: Path) -> None:
    """Found in the night: it comes in the morning."""
    smoke = ("binary_sensor.smoke", "attic", "Rookmelder zolder", "off", "smoke", None)
    hm, ha, clock = await _house(tmp_path, LAMP, smoke, hour=2)
    _same_device(hm, ha, "sensor.zz", "binary_sensor.smoke", "4")
    await _on(hm, clock, 120)
    assert not _phone(ha)
    await _on(hm, clock, 8 * 60)
    assert [t for t in _phone(ha) if "Rookmelder zolder" in t]
    await hm.stop()


async def test_a_battery_said_as_an_ordinary_one_becomes_important(tmp_path: Path) -> None:
    """It was among the five of the day before the update: one important message takes its place,
    also when that is only possible in the morning."""
    smoke = ("binary_sensor.smoke", "attic", "Rookmelder zolder", "off", "smoke", None)
    hm, ha, clock = await _house(tmp_path, LAMP, smoke, hour=5)
    _same_device(hm, ha, "sensor.zz", "binary_sensor.smoke", "4")
    topic, about = "maintenance:battery:sensor.zz", {"device": "Rookmelder zolder", "value": "4"}
    assert hm.world is not None
    snapshot = hm.world.snapshot(clock.now())
    await hm._raise(Kind.INFO, topic, "notify.maintenance.battery_pct", about, snapshot)
    await _on(hm, clock, 60)
    assert hm._raised[topic][0] is Kind.INFO  # it does not vanish in the night
    await _on(hm, clock, 6 * 60)
    assert [t for t in hm._raised if "sensor.zz" in t] == ["maintenance:battery_safety:sensor.zz"]
    assert len([t for t in _phone(ha) if "Vervang de batterij" in t]) == 1
    await hm.stop()


@pytest.mark.parametrize("other", ["15", "17", "unavailable"])
async def test_a_battery_around_the_limit_is_said_once(tmp_path: Path, other: str) -> None:
    """14% and 15% in turn, or no value now and then: one message, not one every half hour. Is the
    battery replaced, then it goes; empty again the same day, it does not come back at once."""
    smoke = ("binary_sensor.smoke", "attic", "Rookmelder zolder", "off", "smoke", None)
    hm, ha, clock = await _house(tmp_path, LAMP, smoke, hour=9)
    _same_device(hm, ha, "sensor.zz", "binary_sensor.smoke", "14")
    for i in range(24):
        await ha.simulate("sensor.zz", other if i % 2 else "14")
        await _on(hm, clock, 15)
    said = [t for t in _phone(ha) if "Vervang de batterij" in t]
    assert len(said) == 1 and "maintenance:battery_safety:sensor.zz" in hm._raised
    await ha.simulate("sensor.zz", "100")
    await _on(hm, clock, 30)
    assert "maintenance:battery_safety:sensor.zz" not in hm._raised
    await ha.simulate("sensor.zz", "10")
    await _on(hm, clock, 60)
    assert len([t for t in _phone(ha) if "Vervang de batterij" in t]) == 1
    await hm.stop()


async def test_one_message_per_detector(tmp_path: Path) -> None:
    """A percentage and a "battery low" on the same device: one message, with the percentage."""
    smoke = ("binary_sensor.smoke", "attic", "Rookmelder zolder", "off", "smoke", None)
    hm, ha, clock = await _house(tmp_path, LAMP, smoke)
    _same_device(hm, ha, "binary_sensor.aa_low", "binary_sensor.smoke", "on")
    _same_device(hm, ha, "sensor.zz", "binary_sensor.smoke", "4")
    await _on(hm, clock, 60)
    said = [t for t in _phone(ha) if "Vervang de batterij" in t]
    assert len(said) == 1 and "4%" in said[0]
    await hm.stop()


async def test_no_detector_means_an_ordinary_battery(tmp_path: Path) -> None:
    """Someone said it is no smoke detector: then its battery is one of the five."""
    hm, ha, clock = await _house(tmp_path, LAMP, SMOKE)
    _same_device(hm, ha, "sensor.zz", "binary_sensor.smoke", "4")
    assert hm._safety_devices()
    assert await hm.answer_knowledge("entity:binary_sensor.smoke:detector", False)
    assert not hm._safety_devices()
    await _on(hm, clock, 60)
    assert not [t for t in _phone(ha) if "Vervang de batterij" in t]
    await hm.stop()


async def test_someones_own_quiet_hours_hold(tmp_path: Path) -> None:
    """Quiet until ten: the question comes at ten, not at eight."""
    hm, ha, clock = await _house(tmp_path, LAMP, SMOKE, hour=7)

    async def late() -> None:
        for person in hm._people:
            person.quiet = (time(23, 0), time(10, 0))

    hm._refresh_people = late  # type: ignore[method-assign]
    await late()
    await _on(hm, clock, 150)
    assert ASK in hm._raised and not _asked(ha)
    await _on(hm, clock, 60)
    assert len(_asked(ha)) == 1
    await hm.stop()


async def test_vesta_asks_it_on_ontzorgd_too(tmp_path: Path) -> None:
    """Whoever swiped the message away can still answer: she asks when they tap her. Nothing
    else, and not of a resident who is no administrator."""
    hm, _, clock = await _house(tmp_path, LAMP, SMOKE, level=1)
    await _on(hm, clock, 30)
    asks = await hm.vesta_asks("demo-user-1", 1, True)
    assert [a["kind"] for a in asks] == ["knowledge"]
    assert not await hm.vesta_asks("demo-user-1", 1, False)
    await hm.stop()


async def test_the_question_goes_when_its_reason_does(tmp_path: Path) -> None:
    """The kind was filled in in Home Assistant: nothing left to ask, and the ordinary questions
    get their turn again."""
    hm, ha, clock = await _house(tmp_path, LAMP, SMOKE)
    await _on(hm, clock, 30)
    assert ASK in hm._raised
    known = replace(ha.model.entities["binary_sensor.smoke"], device_class="smoke")
    ha.model.entities["binary_sensor.smoke"] = known
    await hm._refresh_model()
    await _on(hm, clock, 30)
    assert ASK not in hm._raised
    await hm.stop()


async def test_a_closed_message_does_not_use_up_the_day(tmp_path: Path) -> None:
    """Someone closed one battery, and it stays low: until now that counted again every quarter of
    an hour, and nothing else of that day came through."""
    hm, ha, clock = await _house(tmp_path, LAMP, _battery(0))
    await _on(hm, clock, 30)
    await hm.close_notice("maintenance:battery:sensor.b0")
    await _on(hm, clock, 180)
    _same_device(hm, ha, "sensor.new", "light.attic", "4")
    await _on(hm, clock, 30)
    assert "maintenance:battery:sensor.new" in hm._raised
    await hm.stop()


def _same_device(hm: HouseMind, ha: Any, entity: str, beside: str, state: str) -> None:
    from housemind.core.model import Entity, State

    device = hm.model.entities[beside].device_id
    made = Entity(entity, f"r-{entity}", "Batterij", device_id=device, device_class="battery")
    now = State(entity, state, {"device_class": "battery"}, hm.clock.now())
    ha.model.entities[entity] = hm.model.entities[entity] = made
    assert hm.world is not None
    ha.states[entity] = hm.world.states[entity] = now


@pytest.mark.parametrize(
    "country,zone,fire,police",
    [
        ("NL", "Europe/Amsterdam", "112", "112"),
        ("FR", "Europe/Paris", "112", "112"),
        ("US", "America/New_York", "911", "911"),
        ("GB", "Europe/London", "999", "999"),
        ("AU", "Australia/Sydney", "000", "000"),
        ("JP", "Asia/Tokyo", "119", "110"),
        ("NO", "Europe/Oslo", "110", "112"),
        ("BR", "America/Sao_Paulo", "193", "190"),
        ("CO", "America/Bogota", "119", None),
        ("AQ", "Antarctica/Troll", None, None),
        (None, "Europe/Amsterdam", "112", "112"),  # the country was never filled in
        (None, "America/New_York", None, None),
    ],
)
async def test_the_call_button_calls_the_right_number(
    tmp_path: Path, country: str | None, zone: str, fire: str | None, police: str | None
) -> None:
    """At a fire the fire brigade, at a break-in the police. A country HouseMind has no number
    for gets no button: a wrong number costs time."""
    hm, _, _ = await _house(tmp_path, LAMP)
    assert hm.config is not None
    hm.config = replace(hm.config, country=country, time_zone=zone)
    for kind, number in (("smoke", fire), ("gas", fire), ("burglary", police)):
        assert alarm_reaction.number(hm, kind) == number
        call = [v for v in alarm_reaction.links(hm, kind).values() if "tel:" in v]
        assert call == ([f"notify.link.call|tel:{number}"] if number else [])
    await hm.stop()


async def test_the_message_still_comes_without_a_number(tmp_path: Path) -> None:
    """No button, but the whole reaction."""
    smoke = ("binary_sensor.smoke", "attic", "Rookmelder zolder", "off", "smoke", None)
    hm, ha, _ = await _house(tmp_path, LAMP, smoke)
    assert hm.config is not None
    hm.config = replace(hm.config, country="AQ", time_zone="Antarctica/Troll")
    await ha.simulate("binary_sensor.smoke", "on")
    await hm.settled()
    assert ha.states["light.attic"].state == "on" and any("Rook" in t for t in _phone(ha))
    assert not any("tel:" in str(n[3]) for n in ha.notifications)
    await hm.stop()


async def test_a_day_later_the_question_is_still_there(tmp_path: Path) -> None:
    """Nobody answered: it stays in the list and is not sent again."""
    hm, ha, clock = await _house(tmp_path, LAMP, SMOKE)
    await _on(hm, clock, 30)
    clock_start = clock.now()
    await _on(hm, clock, 24 * 60)
    assert clock.now() - clock_start >= timedelta(hours=24)
    assert ASK in hm._raised
    assert len([t for t in _phone(ha) if "Rookmelder zolder" in t]) == 1
    await hm.stop()
