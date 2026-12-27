"""Household appliances are one appliance each, and say what they have to say (E3.56, E10.57,
E10.58, design 173). The administrator, 27-12-2026: "ik wil ook graag meldingen krijgen als
bijvoorbeeld de oven of de vaatwasser klaar is, of dat het zout op is".

From the user's side: the demo house with an oven and a dishwasher as an integration gives them –
dozens of entities, fixed names, an oven that says "finished" for twelve seconds – and other
houses: a machine of another make, one on a plug that measures power, one over MQTT without fixed
names. Each test fails without the change; what it checks is its docstring."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from housemind.brain.appliances import load_book
from housemind.core.clock import SimulatedClock
from housemind.core.model import Device, Entity, State
from housemind.demo.houses import load_demo_house
from housemind.ha.fake import FakeHomeAssistant
from housemind.parts import appliances
from housemind.runtime import HouseMind, Paths
from tests.helpers import ticks

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("Europe/Amsterdam")
NOON = datetime(2026, 10, 19, 12, 0, tzinfo=TZ)
STATES = [
    "inactive",
    "ready",
    "delayedstart",
    "run",
    "pause",
    "actionrequired",
    "finished",
    "error",
]
EVENT = ["confirmed", "off", "present"]
# entity, its name, state, fixed name, device class, unit, options, off by its integration
OVEN: list[tuple[Any, ...]] = [
    ("sensor.oven_status", "Status", "inactive", "operation_state", "enum", None, STATES, False),
    ("sensor.oven_deur", "Deur", "closed", "door", "enum", None, ["closed", "open"], False),
    ("sensor.oven_eindtijd", "Eindtijd", "unavailable", "program_finish_time", "timestamp", None,
     None, False),
    ("switch.oven_power", "Aan/uit", "off", "power", None, None, None, False),
    ("switch.oven_kinderslot", "Kinderslot", "off", "child_lock", None, None, None, False),
    ("select.oven_programma", "Actief programma", "unknown", "active_program", None, None, None,
     False),
    ("sensor.oven_voorverwarmd", "Voorverwarming voltooid", "off", "preheat_finished", "enum", None,
     EVENT, True),
    ("sensor.oven_wekker", "Wekker afgelopen", "off", "alarm_clock_elapsed", "enum", None, EVENT,
     True),
]  # fmt: skip
DISHWASHER: list[tuple[Any, ...]] = [
    ("sensor.vaatwasser_status", "Status", "ready", "operation_state", "enum", None, STATES, False),
    ("sensor.vaatwasser_zout", "Zout bijna op", "off", "salt_nearly_empty", "enum", None, EVENT,
     False),
    ("sensor.vaatwasser_glans", "Glansspoelmiddel bijna op", "off", "rinse_aid_nearly_empty",
     "enum", None, EVENT, False),
    ("sensor.vaatwasser_klaar", "Programma voltooid", "off", "program_finished", "enum", None,
     EVENT, False),
    ("switch.vaatwasser_power", "Aan/uit", "on", "power", None, None, None, False),
]  # fmt: skip


def add(ha: FakeHomeAssistant, device: str, name: str, area: str, rows: list[tuple[Any, ...]],
        now: datetime) -> None:  # fmt: skip
    ha.model.devices[device] = Device(device, name, area, "demo")
    for entity_id, own, state, key, kind, unit, options, off in rows:
        ha.model.entities[entity_id] = Entity(
            entity_id,
            f"r-{entity_id}",
            own,
            device_id=device,
            device_class=kind,
            unit=unit,
            translation_key=key,
            original_name=own,
            platform="demo",
            disabled=off,
            off_by_integration=off,
            capabilities={"options": options} if options else {},
        )
        if not off:
            attrs = {"unit_of_measurement": unit} if unit else {}
            ha.states[entity_id] = State(entity_id, state, attrs, now)


async def start(
    tmp_path: Path,
    at: datetime = NOON,
    extra: dict[str, tuple[str, list[tuple[Any, ...]]]] | None = None,
    on: bool = True,
    language: str = "nl",
) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    """The family home, Household on, one resident at home with a phone."""
    clock = SimulatedClock(at.astimezone(UTC))
    ha = load_demo_house("family_home", clock, language).ha
    add(ha, "dev.oven", "Oven", "kitchen", OVEN, clock.now())
    add(ha, "dev.dish", "Vaatwasser", "kitchen", DISHWASHER, clock.now())
    for device, (name, rows) in (extra or {}).items():
        add(ha, device, name, "kitchen", rows, clock.now())
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,?,?,?)",
        ("demo-user-1", "Resident 1", 4, json.dumps({}), clock.now().isoformat()),
    )
    await hm._refresh_people()
    if on:
        await hm.set_house_setting("experimental", ["household"])
    return hm, clock, ha


async def say(
    hm: HouseMind, clock: Any, ha: Any, entity: str, state: str, after: float = 0
) -> None:
    await clock.advance(after)
    await ha.simulate(entity, state)
    await hm.settled()


def told(ha: FakeHomeAssistant, text: str = "") -> list[str]:
    """What came on a phone, as people read it."""
    return [n[2] for n in ha.notifications if n[2] and text in n[2]]


async def waiting(hm: HouseMind) -> list[str]:
    return [str(n["topic"]) for n in await hm.notifications() if "appliance" in str(n["topic"])]


# -- ready ----------------------------------------------------------------------------------------


async def test_the_oven_that_is_ready_for_twelve_seconds_is_heard_at_once(tmp_path: Path) -> None:
    """The oven of the real house (22-12-2026): run, a pause, run, "finished", and twelve seconds
    later "inactive". The message is on the phone before the next round of the house. A pause and
    a moment without connection are no end."""
    hm, clock, ha = await start(tmp_path)
    status = "sensor.oven_status"
    await say(hm, clock, ha, status, "ready")
    await say(hm, clock, ha, status, "run", 22)
    await say(hm, clock, ha, status, "pause", 60)
    await say(hm, clock, ha, status, "run", 5)
    await say(hm, clock, ha, status, "unavailable", 60)
    await say(hm, clock, ha, status, "run", 200)
    assert not told(ha, "Oven")
    await say(hm, clock, ha, status, "finished", 60)
    assert told(ha) == ["Oven is klaar."]
    await say(hm, clock, ha, status, "inactive", 12)
    await ticks(hm, clock, 3)
    assert told(ha) == ["Oven is klaar."]  # once
    assert await waiting(hm) == ["appliance:done:dev.oven"]
    await say(hm, clock, ha, status, "run", 600)
    assert await waiting(hm) == []  # it works again: no news any more
    await say(hm, clock, ha, status, "finished", 600)
    assert told(ha) == ["Oven is klaar."] * 2
    await hm.stop()


async def test_an_oven_somebody_switches_off_is_not_ready(tmp_path: Path) -> None:
    """Run, and then off without "finished": a person did that, and knows it."""
    hm, clock, ha = await start(tmp_path)
    await say(hm, clock, ha, "sensor.oven_status", "run")
    await ticks(hm, clock, 30)
    await say(hm, clock, ha, "sensor.oven_status", "inactive")
    await ticks(hm, clock, 5)
    assert not told(ha)
    await hm.stop()


async def test_ready_is_said_once_when_two_entities_say_it(tmp_path: Path) -> None:
    """The dishwasher says "finished" and its "program finished" says so too. After two hours the
    message is gone by itself."""
    hm, clock, ha = await start(tmp_path)
    await say(hm, clock, ha, "sensor.vaatwasser_status", "run")
    await ticks(hm, clock, 60)
    await say(hm, clock, ha, "sensor.vaatwasser_status", "finished")
    await say(hm, clock, ha, "sensor.vaatwasser_klaar", "present", 1)
    assert told(ha) == ["Vaatwasser is klaar."]
    await ticks(hm, clock, 125)
    assert await waiting(hm) == []
    await hm.stop()


async def test_nobody_home_no_phone_buzzes_for_ready(tmp_path: Path) -> None:
    """Everyone is out: that the dishwasher is ready waits in the overview, not on a phone."""
    hm, clock, ha = await start(tmp_path)
    await say(hm, clock, ha, "sensor.vaatwasser_status", "run")
    for i in (1, 2, 3):
        await ha.simulate(f"person.resident_{i}", "not_home")
    await ticks(hm, clock, 40)
    await say(hm, clock, ha, "sensor.vaatwasser_status", "finished")
    await ticks(hm, clock, 20)
    assert not told(ha, "Vaatwasser")
    assert await waiting(hm) == ["appliance:done:dev.dish"]
    await hm.stop()


async def test_at_night_it_waits_for_the_morning(tmp_path: Path) -> None:
    """Ready at half past two: no phone at night (E10.39), and in the morning it is still told –
    also after the two hours it is news by day."""
    hm, clock, ha = await start(tmp_path, datetime(2026, 10, 19, 1, 0, tzinfo=TZ))
    await say(hm, clock, ha, "sensor.vaatwasser_status", "run")
    await ticks(hm, clock, 90)
    await say(hm, clock, ha, "sensor.vaatwasser_status", "finished")
    await ticks(hm, clock, 260)
    assert not told(ha, "Vaatwasser")
    await ticks(hm, clock, 20)
    for _ in range(3):  # somebody is up
        await ha.simulate("binary_sensor.kitchen_motion", "on")
        await ticks(hm, clock, 5)
        await ha.simulate("binary_sensor.kitchen_motion", "off")
        await ticks(hm, clock, 5)
    assert told(ha, "Vaatwasser") == ["Vaatwasser is klaar."]
    await hm.stop()


async def test_household_off_says_nothing(tmp_path: Path) -> None:
    hm, clock, ha = await start(tmp_path, on=False)
    await say(hm, clock, ha, "sensor.vaatwasser_status", "run")
    await ticks(hm, clock, 30)
    await say(hm, clock, ha, "sensor.vaatwasser_status", "finished")
    await say(hm, clock, ha, "sensor.vaatwasser_zout", "present")
    await ticks(hm, clock, 5)
    assert not told(ha, "Vaatwasser") and await waiting(hm) == []
    await hm.stop()


# -- nearly empty, and what is wrong --------------------------------------------------------------


async def test_the_salt_is_nearly_empty_until_it_is_filled(tmp_path: Path) -> None:
    """Said after a minute, once, and gone as soon as it is filled. The next time it is new."""
    hm, clock, ha = await start(tmp_path)
    await say(hm, clock, ha, "sensor.vaatwasser_zout", "present")
    assert not told(ha)
    await ticks(hm, clock, 3)
    assert told(ha) == ["Vaatwasser: het zout is bijna op."]
    await ticks(hm, clock, 60)
    assert len(told(ha)) == 1
    await say(hm, clock, ha, "sensor.vaatwasser_zout", "off")
    await ticks(hm, clock, 2)
    assert await waiting(hm) == []
    await say(hm, clock, ha, "sensor.vaatwasser_zout", "present")
    await ticks(hm, clock, 3)
    assert len(told(ha, "zout")) == 2
    await hm.stop()


async def test_empty_is_not_nearly_empty(tmp_path: Path) -> None:
    """The dishwasher of the real house has two for rinse aid: nearly empty said no, empty said
    yes. HouseMind says which it is."""
    rows = [
        *DISHWASHER,
        ("sensor.vaatwasser_glans_op", "Glansmiddeltekort", "off", "rinse_aid_lack", "enum", None,
         EVENT, False),
        ("sensor.vaatwasser_zout_op", "Zouttekort", "off", "salt_lack", "enum", None, EVENT, False),
    ]  # fmt: skip
    hm, clock, ha = await start(tmp_path, extra={"dev.dish": ("Vaatwasser", rows)})
    assert hm.appliances is not None
    machine = hm.appliances.all["dev.dish"]
    await say(hm, clock, ha, "sensor.vaatwasser_glans_op", "present")
    await say(hm, clock, ha, "sensor.vaatwasser_zout", "present")
    await ticks(hm, clock, 3)
    assert sorted(told(ha)) == [
        "Vaatwasser: het glansspoelmiddel is op.",
        "Vaatwasser: het zout is bijna op.",
    ]
    said = appliances.status(hm, "nl", machine)
    assert "glansspoelmiddel op" in said and "zout bijna op" in said
    await hm.stop()


async def test_help_only_when_it_stays_so(tmp_path: Path) -> None:
    """The oven passes "action required" for a tenth of a second on its way to run: nothing. When
    it stays, it asks for help."""
    hm, clock, ha = await start(tmp_path)
    await say(hm, clock, ha, "sensor.oven_status", "actionrequired")
    await say(hm, clock, ha, "sensor.oven_status", "run", 0.1)
    await ticks(hm, clock, 5)
    assert not told(ha)
    await say(hm, clock, ha, "sensor.oven_status", "actionrequired")
    await ticks(hm, clock, 3)
    assert told(ha) == ["Oven is gestopt en vraagt om hulp."]
    await say(hm, clock, ha, "sensor.oven_status", "run")
    await ticks(hm, clock, 1)
    assert await waiting(hm) == []
    await hm.stop()


async def test_no_more_of_this_kind_from_this_appliance(tmp_path: Path) -> None:
    """Niet meer tonen (E10.42) is about the salt of this dishwasher, not about everything."""
    hm, clock, ha = await start(tmp_path)
    await say(hm, clock, ha, "sensor.vaatwasser_zout", "present")
    await ticks(hm, clock, 3)
    found = next(n for n in await hm.notifications() if "salt" in str(n["topic"]))
    assert hm.router is not None
    await hm.router.mute(str(found["topic"]), {}, clock.now())
    await say(hm, clock, ha, "sensor.vaatwasser_zout", "off")
    await ticks(hm, clock, 2)
    await say(hm, clock, ha, "sensor.vaatwasser_zout", "present")
    await say(hm, clock, ha, "sensor.vaatwasser_glans", "present")
    await ticks(hm, clock, 3)
    assert len(told(ha, "zout")) == 1 and len(told(ha, "glansspoelmiddel")) == 1
    await hm.stop()


# -- other houses ---------------------------------------------------------------------------------


async def test_a_machine_of_another_make(tmp_path: Path) -> None:
    """Other words for the same: "in_use" and "program_ended", salt as a percentage, minutes
    that are left instead of a time."""
    rows: list[tuple[Any, ...]] = [
        ("sensor.gsp_status", "Status", "off", "status", "enum", None,
         ["off", "in_use", "pause", "program_ended", "failure"], False),
        ("sensor.gsp_salt", "Salt level", "60", "salt_level", None, "%", None, False),
        ("sensor.gsp_left", "Time left", "0", "remaining_time", "duration", "min", None, False),
    ]  # fmt: skip
    hm, clock, ha = await start(tmp_path, extra={"dev.gsp": ("Geschirrspüler", rows)})
    assert hm.appliances is not None and hm.world is not None
    gsp = hm.appliances.all["dev.gsp"]
    assert gsp.kind == "dishwasher"
    await say(hm, clock, ha, "sensor.gsp_status", "in_use")
    await say(hm, clock, ha, "sensor.gsp_left", "75")
    assert appliances.status(hm, "nl", gsp) == "bezig, klaar om 13:15"
    await say(hm, clock, ha, "sensor.gsp_salt", "8")
    await ticks(hm, clock, 30)
    assert told(ha) == ["Geschirrspüler: het zout is bijna op."]
    await say(hm, clock, ha, "sensor.gsp_status", "program_ended")
    assert told(ha, "klaar") == ["Geschirrspüler is klaar."]
    await hm.stop()


async def test_a_machine_that_only_tells_by_events(tmp_path: Path) -> None:
    """An integration that sends one event entity: washing is complete, no salt. A machine that
    comes back on the network has no news."""
    can = ["washing_is_complete", "salt_refill_is_needed", "error_has_occurred"]
    rows: list[tuple[Any, ...]] = [
        ("event.wm_note", "Notification", "unknown", "notification", None, None, None, False),
    ]
    hm, clock, ha = await start(tmp_path, extra={"dev.wm": ("Wasmachine boven", rows)})
    assert hm.appliances is not None
    ha.model.entities["event.wm_note"].capabilities["event_types"] = can
    assert hm.appliances.tells(hm.appliances.all["dev.wm"]) == ["done", "fault", "salt"]
    first, second = "2026-10-19T10:00:00+00:00", "2026-10-19T11:00:00+00:00"
    await ha.simulate("event.wm_note", "unavailable")
    await ha.simulate("event.wm_note", first, {"event_type": "washing_is_complete"})
    await hm.settled()
    assert not told(ha)
    await clock.advance(60)
    await ha.simulate("event.wm_note", second, {"event_type": "washing_is_complete"})
    await hm.settled()
    assert told(ha) == ["Wasmachine boven is klaar."]
    await hm.stop()


async def test_a_machine_on_a_plug_that_measures_power(tmp_path: Path) -> None:
    """Only watts: ready after ten minutes of work and five of quiet – a short pause between two
    parts of a program is no end – and a short boil is no program."""
    rows: list[tuple[Any, ...]] = [
        ("sensor.plug_power", "Power", "1", None, "power", "W", None, False),
        ("switch.plug", "Plug", "on", None, None, None, None, False),
    ]
    hm, clock, ha = await start(tmp_path, extra={"dev.plug": ("Washing machine", rows)})
    await say(hm, clock, ha, "sensor.plug_power", "2100")
    await ticks(hm, clock, 20)
    await say(hm, clock, ha, "sensor.plug_power", "3")
    await ticks(hm, clock, 3)
    await say(hm, clock, ha, "sensor.plug_power", "400")
    await ticks(hm, clock, 20)
    assert not told(ha)
    await say(hm, clock, ha, "sensor.plug_power", "2")
    await ticks(hm, clock, 4)
    assert not told(ha)
    await ticks(hm, clock, 3)
    assert told(ha) == ["Washing machine is klaar."]
    await say(hm, clock, ha, "sensor.plug_power", "900")
    await ticks(hm, clock, 4)
    await say(hm, clock, ha, "sensor.plug_power", "1")
    await ticks(hm, clock, 10)
    assert len(told(ha)) == 1
    await hm.stop()


async def test_a_power_meter_that_stands_still_says_nothing(tmp_path: Path) -> None:
    """The real house, 28-12-2026: a plug gave 14.83 watts for a week while its counter did not
    move. That is no washing machine at work, and the first other number is no "ready"."""
    meter = "sensor.plug_power"
    rows: list[tuple[Any, ...]] = [
        (meter, "Power", "14.83", None, "power", "W", None, False),
        ("switch.plug", "Plug", "on", None, None, None, None, False),
    ]
    hm, clock, ha = await start(tmp_path, extra={"dev.plug": ("Washing machine", rows)})
    assert hm.appliances is not None
    machine = hm.appliances.all["dev.plug"]
    assert appliances.status(hm, "nl", machine) == "onbekend"
    await clock.advance(3 * 3600)
    await ticks(hm, clock, 1)
    assert appliances.status(hm, "nl", machine) == "stroommeter staat stil"
    for state in ("unavailable", "unknown", "14.83"):  # Home Assistant starts again
        await say(hm, clock, ha, meter, state, 30)
    await ticks(hm, clock, 20)
    assert "bezig" not in appliances.status(hm, "nl", machine)
    await say(hm, clock, ha, meter, "0")
    await ticks(hm, clock, 10)
    assert appliances.status(hm, "nl", machine) == "uit"
    assert not told(ha, "Washing")
    # The plug works again: a real program is heard as always.
    for watts in ("1900", "140", "300"):
        await say(hm, clock, ha, meter, watts)
        await ticks(hm, clock, 10)
        assert appliances.status(hm, "nl", machine) == "bezig"
    await say(hm, clock, ha, meter, "1")
    await ticks(hm, clock, 6)
    assert told(ha, "Washing") == ["Washing machine is klaar."]
    await hm.stop()


async def test_a_power_meter_that_drops_out_during_a_program(tmp_path: Path) -> None:
    """It measured, and then gave the same number for hours: not busy for ever, and no "ready"
    when it comes back the next day."""
    meter = "sensor.plug_power"
    rows: list[tuple[Any, ...]] = [(meter, "Power", "1", None, "power", "W", None, False)]
    hm, clock, ha = await start(tmp_path, extra={"dev.plug": ("Washing machine", rows)})
    assert hm.appliances is not None
    machine = hm.appliances.all["dev.plug"]
    await say(hm, clock, ha, meter, "2100")
    await ticks(hm, clock, 60)
    assert appliances.status(hm, "nl", machine) == "bezig"
    await clock.advance(3600)
    await ticks(hm, clock, 2)
    assert appliances.status(hm, "nl", machine) == "stroommeter staat stil"
    await say(hm, clock, ha, meter, "1", 3600)
    await ticks(hm, clock, 10)
    assert not told(ha, "Washing")
    await hm.stop()


async def test_a_fridge_that_stops_cooling_is_not_ready(tmp_path: Path) -> None:
    """On a plug that measures power a fridge works and rests all day: no message, and it is on
    all the time. The same goes for a coffee machine that keeps itself warm."""
    rows: list[tuple[Any, ...]] = [
        ("sensor.{}_power", "Power", "1", None, "power", "W", None, False),
        ("switch.{}", "Plug", "on", None, None, None, None, False),
    ]
    extra = {
        f"dev.{key}": (name, [(row[0].format(key), *row[1:]) for row in rows])
        for key, name in (("fr", "Koelkast"), ("co", "Koffiemachine"))
    }
    hm, clock, ha = await start(tmp_path, extra=extra)
    assert hm.appliances is not None
    fridge = hm.appliances.all["dev.fr"]
    for _ in range(3):
        for key in ("fr", "co"):
            await say(hm, clock, ha, f"sensor.{key}_power", "95")
        await ticks(hm, clock, 20)
        for key in ("fr", "co"):
            await say(hm, clock, ha, f"sensor.{key}_power", "2")
        await ticks(hm, clock, 20)
        assert appliances.status(hm, "nl", fridge) == "aan"
    assert not told(ha)
    assert hm.appliances.tells(fridge) == []
    await hm.stop()


async def test_a_sensor_named_after_an_appliance_is_none(tmp_path: Path) -> None:
    """A thermometer in the fridge, and a hub with one oven sensor among others: neither says what
    an appliance does, so neither is one."""
    clock = SimulatedClock(NOON.astimezone(UTC))
    ha = load_demo_house("family_home", clock, "nl").ha
    for device, name, entities in (
        ("t1", "Koelkast thermometer", ["temperature", "humidity"]),
        ("t2", "Kitchen hub", ["oven_temperature", "status", "light_level", "uptime"]),
    ):
        ha.model.devices[device] = Device(device, name, "kitchen", "demo")
        for own in entities:
            entity = f"sensor.{device}_{own}"
            kind = own if own in ("temperature", "humidity") else None
            ha.model.entities[entity] = Entity(
                entity, f"r-{entity}", own, device_id=device, device_class=kind
            )
            ha.states[entity] = State(entity, "run", {}, clock.now())
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    assert hm.appliances is not None and not {"t1", "t2"} & set(hm.appliances.all)
    await hm.stop()


@pytest.mark.parametrize(
    ("device", "name", "signal"),
    [
        ("Vaatwasser", "Zout bijna op", "salt"),
        ("Dishwasher", "Rinse aid low", "rinse_aid"),
        ("Kaffeevollautomat", "Wassertank leer", "water"),
        ("Lave-linge", "Lessive vide", "detergent"),
    ],
)
async def test_without_fixed_names_plain_words_count(
    tmp_path: Path, device: str, name: str, signal: str
) -> None:
    """Over MQTT an entity has no fixed name: then its own words say what it is, in each of the
    languages HouseMind speaks."""
    rows: list[tuple[Any, ...]] = [
        ("binary_sensor.x_1", name, "off", None, None, None, None, False),
        ("switch.x_child_lock", "Child lock", "off", None, None, None, None, False),
    ]
    hm, clock, ha = await start(tmp_path, extra={"dev.x": (device, rows)})
    assert hm.appliances is not None
    assert list(hm.appliances.all["dev.x"].signals) == [signal]
    await say(hm, clock, ha, "binary_sensor.x_1", "on")
    await ticks(hm, clock, 3)
    assert len(told(ha, device)) == 1
    await hm.stop()


async def test_what_is_no_household_appliance(tmp_path: Path) -> None:
    """The spots above ("boven") are no oven, a lamp named after the dishwasher is a lamp, and a
    robot vacuum has its own part."""
    clock = SimulatedClock(NOON.astimezone(UTC))
    ha = load_demo_house("extended", clock, "nl").ha
    for device, name, entity in (
        ("d1", "Hal boven", "sensor.hal_boven_status"),
        ("d2", "Vaatwasser lamp", "light.vaatwasser"),
        ("d3", "Button four", "sensor.button_four_status"),
    ):
        ha.model.devices[device] = Device(device, name, "hall", "demo")
        ha.model.entities[entity] = Entity(entity, f"r-{entity}", "Status", device_id=device)
        ha.states[entity] = State(entity, "run", {}, clock.now())
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    assert hm.appliances is not None
    assert not {"d1", "d2", "d3"} & set(hm.appliances.all)
    assert not [a for a in hm.appliances.all.values() if "robot" in a.name.lower()]
    await hm.stop()


async def test_a_restart_in_the_middle_of_a_program(tmp_path: Path) -> None:
    """HouseMind starts while the dishwasher runs: ready is still heard. One that already said
    "finished" before the start is no news."""
    clock = SimulatedClock(NOON.astimezone(UTC))
    ha = load_demo_house("family_home", clock, "nl").ha
    add(ha, "dev.dish", "Vaatwasser", "kitchen", DISHWASHER, clock.now())
    add(ha, "dev.oven", "Oven", "kitchen", OVEN, clock.now())
    for entity, state in (("sensor.vaatwasser_status", "run"), ("sensor.oven_status", "finished")):
        ha.states[entity] = State(entity, state, {}, clock.now() - timedelta(minutes=30))
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    await hm.set_house_setting("experimental", ["household"])
    await ticks(hm, clock, 2)
    assert await waiting(hm) == []
    await say(hm, clock, ha, "sensor.vaatwasser_status", "finished")
    assert await waiting(hm) == ["appliance:done:dev.dish"]
    await hm.stop()


# -- the knowledge --------------------------------------------------------------------------------


def test_every_message_has_its_words_in_every_language() -> None:
    """A signal in the knowledge without a text would show its key on a phone."""
    from housemind.i18n.catalog import load_languages

    languages = load_languages([ROOT / "knowledge" / "languages"])
    for signal in load_book([ROOT / "knowledge"]).signals.values():
        assert signal.group in ("now", "help", "supply"), signal
        for lang in ("nl", "en", "de", "fr"):
            for word in (signal.key, *([f"{signal.key}_out"] if signal.out else [])):
                for key in (f"notify.house.appliance_{word}", f"appliance.signal.{word}"):
                    assert languages.text(lang, key, device="X") != key, (lang, key)
        assert signal.out <= signal.keys, signal
