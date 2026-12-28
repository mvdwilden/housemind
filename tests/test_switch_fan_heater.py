"""A switch for a fan or a heater (E3.55, design 147; the administrator, 11-12-2026: "Ja op
Schakelaarversie", after the proposal to give switches for a fan or heating a function too).

A smart switch or plug does not only power lamps: in many houses it powers an electric heater in
a guest room or the extractor in a bathroom. HouseMind only watched such a switch, as a device
of unknown purpose. Now it learns from what the room does that it is a heater (the room gets
warmer while it is on, more than in the hour before) or a fan (it goes on when the air is damp
or stuffy, which the room otherwise rarely is), and after a Klopt it works it as that heater or
fan: on when the room is colder than wished, off when warm enough; on when the air is damp, off
when dry again. A switch nobody confirmed is only watched, as before. Every test but the
third fails without the change; the third keeps a switch nobody knows as it was. What each
checks is its docstring."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from housemind.brain import behaviour
from housemind.brain.filters import part_of
from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, State
from housemind.demo.houses import load_demo_house
from housemind.ha.fake import FakeHomeAssistant
from housemind.knowledge.catalog import Step
from housemind.knowledge.matcher import recognise
from housemind.runtime import HouseMind, Paths
from housemind.safety.gate import Outcome
from housemind.server import views
from housemind.world.house_mode import HouseMode
from tests.helpers import wait_seconds as _wait
from tests.knowledge_page import derived

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("Europe/Amsterdam")
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=TZ)
HEATER = "switch.guest_room_plug"  # a plug in the guest room, nothing says what it powers
ROOM_TEMP = "sensor.guest_room_temperature"
EXTRACTOR = "switch.bathroom_relay"  # a relay in the bathroom, nothing says what it powers
HUMIDITY = "sensor.bathroom_humidity"


async def _start(tmp_path: Path) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    """The family home with a plug and a temperature sensor in the guest room and a relay in the
    bathroom, everything off; learning allowed, past the introduction."""
    clock = SimulatedClock(NOW.astimezone(UTC))
    house = load_demo_house("family_home", clock, "nl")
    ha = house.ha
    for entity, state in (
        (Entity(HEATER, f"reg-{HEATER}", "Stekker logeerkamer", area_id="guest_room"), "off"),
        (Entity(EXTRACTOR, f"reg-{EXTRACTOR}", "Relais badkamer", area_id="bathroom"), "off"),
        (
            Entity(
                ROOM_TEMP,
                f"reg-{ROOM_TEMP}",
                "Temperatuur logeerkamer",
                area_id="guest_room",
                device_class="temperature",
                unit="°C",
            ),
            "15.0",
        ),
    ):
        await ha.add_entity(entity, State(entity.entity_id, state, {}, clock.now()))
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set(house.pet_areas))
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,?,?,?)",
        ("demo-user-1", "Resident 1", 3, json.dumps({}), clock.now().isoformat()),
    )
    await hm._refresh_people()
    await hm.set_house_setting("consent_learning", True)
    if hm._history_task is not None:
        await hm._history_task
    assert hm.gate is not None and hm.world is not None
    hm.activated, hm.gate.state.inactive = True, False
    hm.world.modes.mode = HouseMode.HOME
    return hm, clock, ha


def _heated_the_guest_room(ha: FakeHomeAssistant, now: datetime) -> None:
    """Five evenings last week the plug was on for an hour and a half, and each time the guest
    room went from 15 to about 17 degrees, while it had stayed at 15 in the hour before."""
    ha.record(HEATER, "off", now - timedelta(days=6))
    ha.record(ROOM_TEMP, "15.0", now - timedelta(days=6))
    for day in range(5, 0, -1):
        on = now - timedelta(days=day) + timedelta(hours=6)  # 18:00
        ha.record(ROOM_TEMP, "15.0", on - timedelta(hours=2))
        ha.record(HEATER, "on", on)
        ha.record(ROOM_TEMP, "15.6", on + timedelta(minutes=20))
        ha.record(ROOM_TEMP, "16.8", on + timedelta(minutes=55))
        ha.record(HEATER, "off", on + timedelta(minutes=90))
        ha.record(ROOM_TEMP, "15.1", on + timedelta(hours=4))


def _aired_the_bathroom(ha: FakeHomeAssistant, now: datetime) -> None:
    """Six mornings last week the humidity in the bathroom jumped to about 80% at a shower and
    the relay went on, and off again once it was dry; at other hours it was about 55%."""
    ha.record(EXTRACTOR, "off", now - timedelta(days=6))
    ha.record(HUMIDITY, "55", now - timedelta(days=6))
    for day in range(6, 0, -1):
        shower = now - timedelta(days=day) - timedelta(hours=5) + timedelta(minutes=30)  # 07:30
        ha.record(HUMIDITY, "68", shower)
        ha.record(HUMIDITY, "81", shower + timedelta(minutes=8))
        ha.record(EXTRACTOR, "on", shower + timedelta(minutes=10))
        ha.record(HUMIDITY, "62", shower + timedelta(minutes=40))
        ha.record(EXTRACTOR, "off", shower + timedelta(minutes=50))
        ha.record(HUMIDITY, "55", shower + timedelta(minutes=70))


async def test_a_plug_that_warms_the_room_is_a_heater_and_works_after_klopt(
    tmp_path: Path,
) -> None:
    """Five evenings the guest room got warmer while the plug was on. HouseMind derives that it
    powers a heater – under Afgeleid, with why – and only watches it until a Klopt. After the
    Klopt it is the heating of the guest room: on when the room is colder than wished, off once
    it is warm enough."""
    hm, clock, ha = await _start(tmp_path)
    assert hm.gate is not None and hm.learning is not None and hm.gate.state is not None
    _heated_the_guest_room(ha, clock.now())
    await hm.derive_from_behaviour()
    finding = hm.knowledge.get("entity", HEATER, "role")
    assert finding is not None and (finding.source, finding.status) == ("behaviour", "suggested")
    assert finding.value["role"] == "heater" and finding.value["facts"]["times"] == 5
    row = next(
        r for r in derived(views.house_knowledge(hm, "nl")) if r["name"] == "Stekker logeerkamer"
    )
    assert row["what"] == "een kachel of verwarming"
    assert row["why"] == (
        "De ruimte werd 100% van de 5 keer warmer terwijl hij aanstond, meer dan in het uur ervoor."
    )
    assert hm.gate.state.roles.get(HEATER) == "heater"
    kind = recognise(hm.catalog, hm.model.entities[HEATER], "heater").kind
    assert kind is not None and kind.key == "switch.heater"
    assert part_of(HEATER, hm.gate.state.roles) == "climate"
    hm.learning.steps[("heat_on_presence", "guest_room")] = Step.AUTONOMOUS
    await ha.simulate(ROOM_TEMP, "14.0")
    await _wait(hm, clock, 60)
    assert ha.states[HEATER].state == "off"  # nobody said Klopt: only watched
    thought = hm.sending.last_not_done.get(HEATER)
    assert thought is not None and thought.outcome is Outcome.OBSERVED
    assert await hm.answer_knowledge(f"entity:{HEATER}:role", True)
    await _wait(hm, clock, 5 * 60)  # the heating looks again within a few minutes
    assert ha.states[HEATER].state == "on"
    await ha.simulate(ROOM_TEMP, "17.5")  # warm enough for a guest room
    await _wait(hm, clock, 11 * 60)
    assert ha.states[HEATER].state == "off"
    await hm.stop()


async def test_a_relay_that_goes_on_when_the_bathroom_is_damp_is_a_fan(tmp_path: Path) -> None:
    """Six mornings the bathroom's relay went on when the humidity jumped at a shower. HouseMind
    derives that it powers a fan; after a Klopt it ventilates with it: on when the air is damp,
    off again when it is dry."""
    hm, clock, ha = await _start(tmp_path)
    assert hm.gate is not None and hm.learning is not None
    _aired_the_bathroom(ha, clock.now())
    await hm.derive_from_behaviour()
    finding = hm.knowledge.get("entity", EXTRACTOR, "role")
    assert finding is not None and finding.value["role"] == "fan"
    assert finding.value["rule"] == "damp" and finding.value["facts"]["times"] == 6
    assert part_of(EXTRACTOR, hm.gate.state.roles) == "air"
    assert await hm.answer_knowledge(f"entity:{EXTRACTOR}:role", True)
    hm.learning.steps[("ventilate_humidity", "bathroom")] = Step.AUTONOMOUS
    await ha.simulate(HUMIDITY, "78")
    await _wait(hm, clock, 60)
    assert ha.states[EXTRACTOR].state == "on"
    await ha.simulate(HUMIDITY, "55")
    await _wait(hm, clock, 6 * 60)  # as soon as the bathroom's own fan
    assert ha.states[EXTRACTOR].state == "off"
    assert ha.states["fan.bathroom"].state == "off"
    await hm.stop()


async def test_a_switch_nobody_knows_stays_only_watched(tmp_path: Path) -> None:
    """A relay that did nothing the room's air shows is no fan or heater: no finding, and a
    damp bathroom leaves it off."""
    hm, clock, ha = await _start(tmp_path)
    assert hm.learning is not None
    ha.record(EXTRACTOR, "off", clock.now() - timedelta(days=6))
    await hm.derive_from_behaviour()
    assert hm.knowledge.get("entity", EXTRACTOR, "role") is None
    hm.learning.steps[("ventilate_humidity", "bathroom")] = Step.AUTONOMOUS
    await ha.simulate(HUMIDITY, "80")
    await _wait(hm, clock, 60)
    assert ha.states[EXTRACTOR].state == "off"
    await hm.stop()


def _series(start: datetime, points: list[tuple[int, float]]) -> list[tuple[datetime, float]]:
    return [(start + timedelta(minutes=m), v) for m, v in points]


def test_the_morning_central_heating_is_no_heater_on_the_switch() -> None:
    """A switch that goes on at seven while the central heating warms the room from six on:
    the room got warmer while it was on, but no more than in the hour before – no heater."""
    start = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    switch: list[tuple[datetime, str]] = []
    temps: list[tuple[datetime, float]] = []
    for day in range(5):
        base = start + timedelta(days=day)
        switch += [(base + timedelta(hours=7), "on"), (base + timedelta(hours=8), "off")]
        temps += _series(base, [(0, 16.0), (360, 16.0), (420, 17.0), (480, 18.0), (600, 18.0)])
    assert behaviour.warms_room(switch, temps, start + timedelta(days=6)) is None
    heater = [(at - timedelta(hours=3), state) for at, state in switch]  # at four: a heater
    assert behaviour.warms_room(heater, temps, start + timedelta(days=6)) is None
    temps = []
    for day in range(5):
        base = start + timedelta(days=day)
        temps += _series(base, [(0, 16.0), (240, 16.0), (270, 16.8), (300, 17.4), (600, 16.0)])
    found = behaviour.warms_room(heater, temps, start + timedelta(days=6))
    assert found is not None and found[1] == {"pct": 100, "times": 5}


def test_a_room_that_is_always_damp_says_nothing_about_a_switch() -> None:
    """In a room where the air is damp most hours anyway, a switch that goes on when it is
    damp is no fan; in a room that is dry at other hours, it is."""
    start = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    end = start + timedelta(days=6)
    switch: list[tuple[datetime, str]] = []
    for day in range(5):
        on = start + timedelta(days=day, hours=7)
        switch += [(on, "on"), (on + timedelta(minutes=30), "off")]
    damp = [(start, 80.0)]
    assert behaviour.on_when_air_bad(switch, damp, behaviour.DAMP, start, end) is None
    dry = [(start, 55.0)]
    for day in range(5):
        shower = start + timedelta(days=day, hours=7)
        dry += [(shower - timedelta(minutes=5), 78.0), (shower + timedelta(minutes=40), 55.0)]
    found = behaviour.on_when_air_bad(switch, dry, behaviour.DAMP, start, end)
    assert found is not None and found[1] == {"pct": 100, "times": 5}
