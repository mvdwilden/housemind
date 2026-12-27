"""A house in Fahrenheit (E1.11). HouseMind is for every Home Assistant, also one that is set to
Fahrenheit and inches: what comes in is read in the right unit, what goes out is in Home
Assistant's own, and people read and type the degrees they know. What each test checks is its
docstring."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from aiohttp.test_utils import TestClient, TestServer

from housemind.brain.rules import parse_rule, read_back
from housemind.brain.when import when
from housemind.core.clock import SimulatedClock
from housemind.core.model import Device, Entity, Source, State, StateChange
from housemind.demo.houses import load_demo_house
from housemind.energy.own import Owned
from housemind.ha.adapter import HAAutomation, HATrigger
from housemind.ha.fake import FakeHomeAssistant
from housemind.ha.units import Units
from housemind.ha.websocket import WebSocketHomeAssistant
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind, Paths
from housemind.safety.gate import ActionRequest, Layer
from housemind.server import views
from housemind.server.web import build_rule, create_app
from tests.ha_ws_server import TOKEN, FakeWsServer
from tests.helpers import until

ROOT = Path(__file__).resolve().parents[1]
EVENING = datetime(2026, 10, 19, 20, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))
LIVING = "climate.living"
KEYS = ("temperature", "current_temperature", "min_temp", "max_temp", "templow")


def in_fahrenheit(ha: FakeHomeAssistant) -> None:
    """The same house in a Home Assistant set to Fahrenheit: everything it says is in °F."""
    ha.config = replace(ha.config, temperature_unit="°F", country="US", currency="USD")
    ha.units = Units("°F")
    for entity_id, state in ha.states.items():
        attrs = {
            k: round(v * 9 / 5 + 32) if k in KEYS and isinstance(v, int | float) else v
            for k, v in state.attributes.items()
        }
        ha.states[entity_id] = replace(state, attributes=attrs)


async def _house(
    tmp_path: Path, kind: str = "family_home", language: str = "en"
) -> tuple[HouseMind, FakeHomeAssistant, SimulatedClock]:
    clock = SimulatedClock(EVENING.astimezone(UTC))
    house = load_demo_house(kind, clock, language)
    ha = house.ha
    in_fahrenheit(ha)
    ha.model.devices["socket"] = Device("socket", "Amplifier socket", "living")
    ha.model.devices["air"] = Device("air", "Air sensor", "living")
    for entity, value in (
        (Entity("switch.socket", "r-s", "Amplifier socket", device_id="socket"), "on"),
        (
            Entity(
                "sensor.socket_temperature",
                "r-st",
                "Temperature",
                device_id="socket",
                device_class="temperature",
                entity_category="diagnostic",
                unit="°F",
            ),
            "86",
        ),
        (
            Entity(
                "sensor.air_temperature",
                "r-at",
                "Temperature",
                device_id="air",
                device_class="temperature",
                unit="°F",
            ),
            "68",
        ),
        (
            Entity(
                "binary_sensor.bedroom_frost",
                "r-bf",
                "Frost",
                area_id="bedroom",
                device_class="cold",
            ),
            "off",
        ),
    ):
        attrs: dict[str, Any] = {"unit_of_measurement": "°F", "device_class": "temperature"}
        ha.model.entities[entity.entity_id] = entity
        ha.states[entity.entity_id] = State(
            entity.entity_id, value, attrs if entity.domain == "sensor" else {}, clock.now()
        )
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set())
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,?,?,?)",
        ("demo-user-1", "Resident 1", 4, json.dumps({}), clock.now().isoformat()),
    )
    await hm._refresh_people()
    return hm, ha, clock


async def _texts(hm: HouseMind, topic: str) -> list[str]:
    rows = await hm.db.fetchall(
        "SELECT text_key, params FROM notifications WHERE topic LIKE ?", (f"{topic}%",)
    )
    return [hm.languages.text("en", r["text_key"], **json.loads(r["params"])) for r in rows]


# -- what people read and set -------------------------------------------------------------------


async def test_a_room_reads_in_fahrenheit(tmp_path: Path) -> None:
    """The room, the line on Huis and what Vesta is asked say 68.0 °F: the air sensor was read
    in its own unit and shown in the house's."""
    hm, _ha, _clock = await _house(tmp_path)
    living = next(r for r in views.rooms(hm, "en", 3) if r["id"] == "living")
    assert "68.0 °F" in living["summary"] and living["temperature"] == 68
    assert hm.world is not None
    of_room = hm.temperatures.of_room("living", hm.world.states)
    assert of_room is not None and abs(of_room - 20) < 0.01  # HouseMind itself thinks in °C
    label = hm.ai.labels.area("living")
    assert label is not None
    assert hm.house_facts()["rooms"][label]["climate"]["temperature"] == 68
    await hm.stop()


async def test_the_temperatures_window_is_in_whole_degrees_fahrenheit(tmp_path: Path) -> None:
    """Brein › Apparaten › Temperaturen: whole degrees Fahrenheit on the sliders, as far as the
    thermostat goes; 70° kept is 70° shown, also after a restart, and the sentence says °F."""
    hm, ha, _clock = await _house(tmp_path)
    await ha.simulate(LIVING, "heat", {"min_temp": 45, "max_temp": 90})
    temps = views._temps_view(hm, "en", "living", LIVING)
    assert temps is not None and temps["step"] == 1.0 and temps["setback"] == 5
    low, high = temps["limits"]["heat"]
    assert 45 <= low <= 47 and high == 86
    assert 60 <= temps["values"]["heat"]["home"]["value"] <= 75
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ws = await client.ws_connect("/api/ws", headers={"X-Remote-User-Id": "demo-user-1"})
        await ws.send_json({"type": "hello", "browserLanguage": "en"})
        await ws.send_json({"type": "set_level", "level": 4})
        own = {"heat": {"home": 70, "sleep": 63, "away": 61}, "after_h": 4}
        await ws.send_json({"type": "temperatures", "do": "save", "area": "living", "temps": own})
        for _ in range(200):
            await asyncio.sleep(0.01)
            if hm.skills is not None and "living" in hm.skills.room_temps:
                break
        await ws.close()
    await hm.stop()
    again = HouseMind(hm.clock, ha, Paths([ROOT / "knowledge"], tmp_path), set())
    await again.start(autorun=False)
    temps = views._temps_view(again, "en", "living", LIVING)
    assert temps is not None and temps["own"]
    assert [temps["values"]["heat"][m]["value"] for m in ("home", "sleep", "away")] == [70, 63, 61]
    said = when(again, "en", "heat_on_presence", "living", Step.PROPOSE, 4)
    assert "70 °F" in said["when"], said
    await again.stop()


async def test_half_a_degree_fahrenheit_is_no_choice(tmp_path: Path) -> None:
    """A value that is not on the slider, or that only makes sense in Celsius, is not kept."""
    hm, _ha, _clock = await _house(tmp_path)
    for home in (70.5, 21):
        heat = {"home": home, "sleep": 20, "away": 20}
        assert not await hm.room_temps_save("living", {"heat": heat, "after_h": 4})
    await hm.stop()


async def test_a_house_rule_in_fahrenheit(tmp_path: Path) -> None:
    """ "Never warmer than 70 degrees", typed or built: read back as 70 °F, and it stops 72 °F
    while 69 °F passes."""
    hm, ha, _clock = await _house(tmp_path)
    rule = parse_rule("Never warmer than 70 degrees", "en", hm.languages, hm.model)
    assert rule is not None
    assert "70 °F" in read_back(rule, "en", hm.languages, hm.model)
    built = build_rule(hm, {"scopeType": "house", "scope": "*", "category": "heat", "value": 70})
    assert built is not None and "70 °F" in read_back(built, "en", hm.languages, hm.model)
    assert views.rule_degrees(hm) == {
        "unit": "°F", "low": 41.0, "high": 95.0, "step": 1.0, "start": 70.0,
    }  # fmt: skip
    assert hm.gate is not None and hm.world is not None
    hm.rules.rules.append(rule)
    ha.calls.clear()
    for wish in (22.2, 20.6):  # 72 °F and 69 °F, as HouseMind thinks of them
        request = ActionRequest(
            Layer.PLANNER, LIVING, "climate.set_temperature", {"temperature": wish}, "test",
            created_at=hm.clock.now(), area_id="living",
        )  # fmt: skip
        stopped = hm.rules.veto(request, EVENING, "home")
        assert (stopped is not None) == (wish == 22.2)
    await hm.stop()


async def test_the_weather_in_the_briefing(tmp_path: Path) -> None:
    """The forecast between 46 and 58 degrees is said as that."""
    hm, ha, clock = await _house(tmp_path)
    assert hm.world is not None
    await ha.add_entity(
        Entity("weather.home", "r-w", "Home"),
        State("weather.home", "cloudy", {"temperature": 49, "temperature_unit": "°F"}, clock.now()),
    )
    await hm._refresh_model()
    ha.forecasts["weather.home"] = [
        {
            "datetime": clock.now().isoformat(),
            "condition": "rainy",
            "temperature": 58,
            "templow": 46,
        }
    ]
    snapshot = hm.world.snapshot(clock.now())
    said = await hm.briefing("en", {"weather"}, snapshot)
    assert said is not None and "between 46 and 58 degrees" in said
    await hm.stop()


# -- what happens in the house ------------------------------------------------------------------


async def test_the_thermostat_gets_fahrenheit(tmp_path: Path) -> None:
    """Thuis is 70 °F and someone is home: Home Assistant gets 70, not 21, and HouseMind sees
    that it is done and does not set it again."""
    hm, ha, clock = await _house(tmp_path)
    own = {"heat": {"home": 70, "sleep": 63, "away": 61}, "after_h": 4}
    assert await hm.room_temps_save("living", own)
    assert hm.learning is not None
    hm.learning.steps[("heat_on_presence", "living")] = Step.AUTONOMOUS
    # By an automation: turned by a person it would stay so (E4.17). Still cold, so the wish
    # itself is asked and not half a degree more (E7.1).
    lower = {"temperature": 66, "current_temperature": 60}
    await ha.simulate(LIVING, "heat", lower, by=Source.AUTOMATION)
    await ha.simulate("sensor.air_temperature", "70")
    await ha.simulate("binary_sensor.living_presence", "on")
    for _ in range(20):
        await clock.advance(60)
        await hm.tick()
    calls = [d for a, e, d in ha.calls if e == LIVING and a == "climate.set_temperature"]
    assert calls == [{"temperature": 70.0}]
    assert ha.states[LIVING].attributes["temperature"] == 70
    await hm.stop()


async def test_frost_in_fahrenheit(tmp_path: Path) -> None:
    """Frost: the heating goes to 46 °F once, and the message says so."""
    hm, ha, clock = await _house(tmp_path)
    await ha.simulate("climate.bedroom", "heat", {"temperature": 43})
    await ha.simulate("binary_sensor.bedroom_frost", "on")
    assert ha.states["climate.bedroom"].attributes["temperature"] == 46
    [text] = await _texts(hm, "emergency:binary_sensor.bedroom_frost")
    assert text.endswith("The heating there is set to at least 46 °F.")
    ha.calls.clear()
    await hm._emergencies_now()
    await clock.advance(60)
    assert not [c for c in ha.calls if c[0] == "climate.set_temperature"]
    await hm.stop()


async def test_a_warm_socket_is_not_a_hot_one(tmp_path: Path) -> None:
    """A socket at 120 °F is warm, not hot: no message. At 165 °F there is one, in °F."""
    hm, ha, clock = await _house(tmp_path)
    socket = "sensor.socket_temperature"
    for value in ("120", "165"):
        for _ in range(4):
            await ha.simulate(socket, value)
            await clock.advance(120)
            await hm.tick()
        texts = await _texts(hm, "device_hot")
        assert bool(texts) == (value == "165"), (value, texts)
    assert "165 °F" in texts[0]
    await hm.stop()


async def test_what_the_watchdog_gives_back_is_in_fahrenheit(tmp_path: Path) -> None:
    """The watchdog in Home Assistant calls the boiler itself: it gets 122, not 50."""
    hm, _ha, clock = await _house(tmp_path, "extended")
    assert hm.energy is not None and hm.energy.own is not None
    boiler = "water_heater.boiler"
    hm.energy.own.items[boiler] = Owned(
        boiler, "50", "60", "water_heater.set_temperature", {"temperature": 50.0},
        "energy_boiler", clock.now().isoformat(),
    )  # fmt: skip
    [item] = [i for i in hm._fallback() if i["entity_id"] == boiler]
    assert item["data"] == {"temperature": 122.0}
    await hm.stop()


async def test_what_was_learned_before_in_fahrenheit_stays_right(tmp_path: Path) -> None:
    """A house that had HouseMind before it knew Fahrenheit learned 70 as the wish. It stays
    70 °F: never 70 °C."""
    hm, _ha, clock = await _house(tmp_path)
    assert hm.learning is not None
    hm.learning.values[("heat_on_presence", "living", "*", "temperature")] = (
        70.0,
        5.0,
        clock.now(),
    )
    hm._known_fahrenheit()
    value = hm.learning.value("heat_on_presence", "living", "x", "temperature")
    assert value == 21.1
    await hm.stop()


# -- Home Assistant itself ------------------------------------------------------------------------


def _raw(entity_id: str, state: str, attributes: dict[str, Any]) -> dict[str, Any]:
    return {
        "entity_id": entity_id,
        "state": state,
        "attributes": attributes,
        "last_changed": "2026-10-17T18:00:00+00:00",
        "context": {"id": "c", "user_id": None, "parent_id": None},
    }


async def test_home_assistant_in_fahrenheit_and_inches() -> None:
    """The real connection: states, changes, history and the forecast of a Home Assistant in
    Fahrenheit come in as Celsius and millimetres, and what goes out is in Fahrenheit."""
    server = FakeWsServer()
    server.temperature_unit = "°F"
    thermostat = {"temperature": 68, "current_temperature": 66.2, "min_temp": 45, "max_temp": 95}
    outside = {"unit_of_measurement": "°F", "device_class": "temperature"}
    server.states |= {
        LIVING: _raw(LIVING, "heat", thermostat),
        "sensor.outside": _raw("sensor.outside", "14", outside),
        "sensor.celsius": _raw("sensor.celsius", "14", {"unit_of_measurement": "°C"}),
        "number.hot_water": _raw(
            "number.hot_water", "122", {"unit_of_measurement": "°F", "min": 86, "max": 140}
        ),
        "weather.home": _raw(
            "weather.home",
            "rainy",
            {"temperature": 50, "temperature_unit": "°F", "precipitation_unit": "in"},
        ),
    }
    server.forecast = [{"temperature": 59, "templow": 41, "precipitation": 0.1}]
    server.history = {LIVING: [{"s": "heat", "a": thermostat, "lu": 1760000000.0}]}
    server.automation_configs["automation.kitchen_light"]["actions"] = [
        {
            "action": "climate.set_temperature",
            "target": {"entity_id": LIVING},
            "data": {"temperature": 70},
        }
    ]
    async with TestServer(server.app()) as test_server:
        url = str(test_server.make_url("/api/websocket"))
        client = WebSocketHomeAssistant(SimulatedClock(EVENING), TOKEN, url=url, timeout_s=5)
        config = await client.connect()
        assert config.temperature_unit == "°F"
        states = await client.get_states()
        assert states[LIVING].attributes["temperature"] == 20
        assert states[LIVING].attributes["current_temperature"] == 19
        assert states[LIVING].attributes["max_temp"] == 35
        assert states["sensor.outside"].state == "-10"
        assert states["sensor.outside"].attributes["unit_of_measurement"] == "°C"
        assert states["sensor.celsius"].state == "14"
        assert states["number.hot_water"].state == "50"
        assert states["number.hot_water"].attributes["max"] == 60
        assert states["weather.home"].attributes["temperature"] == 10
        [day] = await client.daily_forecast("weather.home")
        assert (day["temperature"], day["templow"], day["precipitation"]) == (15, 5, 2.54)
        [kept] = await client.history([LIVING], EVENING - timedelta(days=1), EVENING)
        assert kept.attributes["temperature"] == 20
        [automation] = await client.automations()
        assert automation.steps[0].data["temperature"] == 21.11

        changes: list[StateChange] = []

        async def listener(change: StateChange) -> None:
            changes.append(change)

        client.on_state_change(listener)
        await client.call_action("climate.set_temperature", LIVING, {"temperature": 20.5})
        await client.call_action("number.set_value", "number.hot_water", {"value": 55})
        assert server.calls[0]["service_data"] == {"temperature": 69.0}
        assert server.calls[1]["service_data"] == {"value": 131.0}
        await until(lambda: changes)
        assert changes[0].new is not None and changes[0].new.attributes["temperature"] == 20
        await client.close()


async def test_a_house_in_celsius_passes_untouched() -> None:
    """In Celsius nothing changes: the same states, the same action."""
    units = Units("°C")
    state = State("climate.living", "heat", {"temperature": 20.5}, EVENING)
    assert units.state(state) is state
    data = {"temperature": 20.5}
    assert units.action("climate.set_temperature", "climate.living", data) is data


def test_what_starts_an_automation_is_read_in_degrees_celsius_too() -> None:
    """ "Below 41" is frost in a house in Fahrenheit and a warm day in one in Celsius: an automation
    that guards against frost is known by it (E3.52)."""
    units = Units("°F")
    sensor = Entity("sensor.out", "reg-out", "Out", device_class="temperature", unit="°F")
    humid = Entity("sensor.damp", "reg-damp", "Damp", device_class="humidity", unit="%")
    units.entity(sensor)
    units.entity(humid)
    frost = HAAutomation(
        "automation.frost",
        "Frost",
        True,
        triggers=(
            HATrigger("numeric_state", ("sensor.out",), below=41),
            HATrigger("numeric_state", ("reg-out",), above=86),
            HATrigger(
                "numeric_state", ("climate.hall",), attribute="current_temperature", below=50
            ),
            HATrigger("numeric_state", ("sensor.damp",), above=70),
        ),
    )
    read = [(t.below, t.above) for t in units.automation(frost).triggers]
    assert read == [(5, None), (None, 30), (10, None), (None, 70)]
    assert Units("°C").automation(frost) is frost
