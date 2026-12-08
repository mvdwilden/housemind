"""The living house (E11.54): the weather, the sun, the lamps, the curtains and the energy of
the real house in the drawing – and what this house does not have, left out."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from housemind.core.clock import SimulatedClock
from housemind.core.model import State
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.safety.gate import ActionRequest, Decision, Layer, Outcome
from housemind.server import living_house as lh
from housemind.server.views import energy_live

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("Europe/Amsterdam")
PLACE = (52.1, 5.1)


async def house(
    tmp_path: Path, at: datetime, name: str = "family_home"
) -> tuple[HouseMind, SimulatedClock]:
    clock = SimulatedClock(at.astimezone(UTC))
    demo = load_demo_house(name, clock, "nl")
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    assert hm.world is not None
    hm.world.location = PLACE
    return hm, clock


@pytest.mark.parametrize(
    ("at", "day", "morning", "text"),
    [
        (datetime(2026, 12, 7, 12, 0, tzinfo=TZ), True, True, "De zon gaat om 16:2"),
        (datetime(2026, 12, 7, 16, 0, tzinfo=TZ), True, False, "De zon gaat onder"),
        (datetime(2026, 12, 7, 16, 45, tzinfo=TZ), False, False, "De zon is net onder"),
        (datetime(2026, 12, 7, 22, 0, tzinfo=TZ), False, False, "De zon komt om 08:3"),
        (datetime(2026, 12, 7, 5, 0, tzinfo=TZ), False, True, "De zon komt om 08:3"),
        (datetime(2026, 12, 7, 8, 40, tzinfo=TZ), True, True, "De zon komt op"),
        (datetime(2026, 6, 21, 14, 0, tzinfo=TZ), True, False, "De zon staat hoog"),
    ],
)
async def test_where_the_sun_is(
    tmp_path: Path, at: datetime, day: bool, morning: bool, text: str
) -> None:
    hm, _ = await house(tmp_path, at)
    sun = lh.sun_view(hm, "nl")
    assert sun is not None and (sun["day"], sun["morning"]) == (day, morning)
    assert sun["text"].startswith(text)
    assert 0 <= sun["way"] <= 1
    await hm.stop()


async def test_the_sun_goes_from_left_to_right_and_low_in_winter(tmp_path: Path) -> None:
    hm, clock = await house(tmp_path, datetime(2026, 12, 7, 9, 0, tzinfo=TZ))
    ways, tops = [], []
    for hour in (9, 11, 13, 15):
        clock._now = datetime(2026, 12, 7, hour, 30, tzinfo=TZ).astimezone(UTC)
        sun = lh.sun_view(hm, "nl")
        assert sun is not None
        ways.append(sun["way"])
        tops.append(sun["top"])
    assert ways == sorted(ways) and max(tops) < 16  # a low arc in December
    await hm.stop()


async def test_without_a_place_and_in_the_polar_night_no_time_is_made_up(tmp_path: Path) -> None:
    """The drawing then follows the clock of the house – a demo house, whose time can be moved –
    but no sentence says when the sun sets."""
    hm, clock = await house(tmp_path, datetime(2026, 12, 7, 12, 0, tzinfo=TZ))
    assert hm.world is not None
    hm.world.location = (78.2, 15.6)
    sun = lh.sun_view(hm, "nl")
    assert sun["height"] < 0 and sun["text"] is None
    hm.world.location = None
    sun = lh.sun_view(hm, "nl")
    assert sun["day"] and 10 < sun["height"] < 25 and sun["text"] is None
    await clock.advance(9 * 3600)
    assert not lh.sun_view(hm, "nl")["day"]
    view = lh.living_house(hm, "nl")
    assert view is not None and view["windows"]["living"]["light"] == 0
    await hm.stop()


async def test_the_windows_follow_the_lamps_and_the_curtains(tmp_path: Path) -> None:
    hm, clock = await house(tmp_path, datetime(2026, 12, 7, 20, 0, tzinfo=TZ))
    assert hm.world is not None
    states = hm.world.states
    for entity_id in [e for e in states if e.startswith("light.")]:
        states[entity_id] = State(entity_id, "off", {}, clock.now())
    assert all(w["light"] == 0 for w in lh.windows(hm).values())
    lamps = {
        area: e.entity_id
        for e in hm.model.entities.values()
        if e.domain == "light" and (found := hm.model.area_of(e.entity_id)) and (area := found.id)
    }
    living, kitchen = lamps["living"], lamps["kitchen"]
    states[living] = State(living, "on", {"brightness": 60}, clock.now())
    states[kitchen] = State(kitchen, "on", {"brightness": 255}, clock.now())
    curtain = "cover.living_curtain"
    for state, closed in (("closed", True), ("open", False), ("unavailable", None)):
        states[curtain] = State(curtain, state, {}, clock.now())
        found = lh.windows(hm)
        assert found["living"]["light"] == 1 and found["kitchen"]["light"] == 2
        assert found["living"]["closed"] is closed
    assert found["bedroom"]["light"] == 0
    await hm.stop()


async def test_a_garage_a_terrace_and_a_garden_are_there_only_if_the_house_has_them(
    tmp_path: Path,
) -> None:
    """By the names of the rooms; a lamp there is on there, and not at the front door."""
    hm, clock = await house(tmp_path, datetime(2026, 12, 7, 20, 0, tzinfo=TZ), "extended")
    assert hm.world is not None
    states = hm.world.states

    def lamps(*on: str) -> None:
        for entity_id in [e for e in states if e.startswith("light.")]:
            state = "on" if entity_id in on else "off"
            states[entity_id] = State(entity_id, state, {}, clock.now())

    def lit() -> set[str]:
        return {name for name, window in lh.windows(hm).items() if window["light"]}

    lamps()
    found = lh.windows(hm)
    assert {"garage", "garden"} <= set(found) and "terrace" not in found
    lamps("light.garage")
    assert lit() == {"garage"}
    lamps("light.garden")
    assert lit() == {"garden"}
    lamps("light.driveway")
    assert lit() == {"outside"}
    # The room gets another name in Home Assistant: it is a terrace now.
    hm.model.areas["driveway"] = replace(hm.model.areas["driveway"], name="Terras")
    assert lit() == {"terrace"}
    hm.model.areas["garden"] = replace(hm.model.areas["garden"], name="Tuin en terras")
    lamps("light.garden")
    assert lit() == {"garden", "terrace"}
    await hm.stop()


async def test_the_garage_door_is_open_or_shut_as_home_assistant_says(tmp_path: Path) -> None:
    hm, clock = await house(tmp_path, datetime(2026, 12, 7, 20, 0, tzinfo=TZ), "extended")
    assert hm.world is not None
    door = "cover.garage_door"
    for state, closed in (("closed", True), ("open", False), ("opening", False)):
        hm.world.states[door] = State(door, state, {}, clock.now())
        assert lh.windows(hm)["garage"]["closed"] is closed
    hm.world.states[door] = State(door, "unavailable", {}, clock.now())
    assert lh.windows(hm)["garage"]["closed"] is None
    # A house whose garage is not a room of its own: no garage, and no error.
    hm.model.areas["garage"] = replace(hm.model.areas["garage"], name="Berging")
    hm.area_roles["garage"] = "utility"
    hm.world.states[door] = State(door, "open", {}, clock.now())
    found = lh.windows(hm)
    assert "garage" not in found and found["bathroom"]["closed"] is not False
    await hm.stop()


async def test_a_house_without_a_garage_or_a_garden_gets_none(tmp_path: Path) -> None:
    hm, _ = await house(tmp_path, datetime(2026, 12, 7, 20, 0, tzinfo=TZ), "simple")
    assert not {"garage", "terrace", "garden"} & set(lh.windows(hm))
    await hm.stop()


async def test_a_status_light_lights_no_window(tmp_path: Path) -> None:
    hm, clock = await house(tmp_path, datetime(2026, 12, 7, 20, 0, tzinfo=TZ))
    assert hm.world is not None
    lamp = next(e for e in hm.world.states if e.startswith("light.kitchen"))
    for entity_id in [e for e in hm.world.states if e.startswith("light.")]:
        hm.world.states[entity_id] = State(entity_id, "off", {}, clock.now())
    hm.world.states[lamp] = State(lamp, "on", {}, clock.now())
    assert lh.windows(hm)["kitchen"]["light"] == 2
    hm.world.status_led_ids = {*hm.world.status_led_ids, lamp}
    assert lh.windows(hm)["kitchen"]["light"] == 0
    await hm.stop()


async def test_solar_panels_battery_and_charge_point_only_if_the_house_has_them(
    tmp_path: Path,
) -> None:
    hm, clock = await house(tmp_path, datetime(2026, 6, 21, 13, 0, tzinfo=TZ), "energy_home")
    assert hm.world is not None and hm.energy is not None
    states = hm.world.states
    for entity_id, value in (
        ("sensor.solar_power", "2340"),
        ("sensor.home_battery", "63.4"),
        ("sensor.home_battery_power", "800"),
        ("binary_sensor.charge_point_plug", "on"),
        ("sensor.car_battery", "71"),
        ("sensor.charge_point_power", "0"),
    ):
        states[entity_id] = State(
            entity_id,
            value,
            states[entity_id].attributes if entity_id in states else {},
            clock.now(),
        )
    found = lh.energy_view(hm, energy_live(hm))
    assert found["solar"]["watts"] == 2300 and found["battery"]["pct"] == 63
    assert found["charger"] == {"car": True, "pct": 71, "watts": 0}
    states["binary_sensor.charge_point_plug"] = State(
        "binary_sensor.charge_point_plug", "off", {}, clock.now()
    )
    assert lh.energy_view(hm, energy_live(hm))["charger"]["car"] is False  # the car is away
    await hm.stop()


async def test_a_house_without_energy_shows_none_of_it(tmp_path: Path) -> None:
    hm, _ = await house(tmp_path, datetime(2026, 6, 21, 13, 0, tzinfo=TZ), "apartment")
    found = lh.energy_view(hm, energy_live(hm))
    assert "battery" not in found and "charger" not in found
    await hm.stop()


async def test_the_weather_is_home_assistants_own_word(tmp_path: Path) -> None:
    hm, clock = await house(tmp_path, datetime(2026, 12, 7, 12, 0, tzinfo=TZ))
    assert hm.world is not None
    for entity_id in [e for e in hm.world.states if e.startswith("weather.")]:
        del hm.world.states[entity_id]
    view = lh.living_house(hm, "nl")
    assert view is not None and view["weather"] is None and view["weatherText"] is None
    hm.world.states["weather.a"] = State("weather.a", "unavailable", {}, clock.now())
    hm.world.states["weather.b"] = State("weather.b", "snowy", {"temperature": -2.2}, clock.now())
    view = lh.living_house(hm, "nl")
    assert view is not None and view["weather"] == "snowy"
    assert view["weatherText"] == "-2 °C, sneeuw"
    await hm.stop()


async def test_what_housemind_just_did_is_a_small_light_to_its_window(tmp_path: Path) -> None:
    hm, clock = await house(tmp_path, datetime(2026, 12, 7, 20, 0, tzinfo=TZ))
    lamp = next(e for e in hm.model.entities if e.startswith("light.kitchen"))

    def decided(outcome: Outcome, ago: float, entity_id: str = lamp) -> None:
        at = clock.now() - timedelta(seconds=ago)
        request = ActionRequest(Layer.REFLEX, entity_id, "light.turn_on")
        hm.status.thoughts.append(Decision(request, outcome, None, None, (), at))

    assert lh.just_did(hm) is None
    decided(Outcome.EXECUTED, 30)  # too long ago
    assert lh.just_did(hm) is None
    decided(Outcome.EXECUTED, 5)
    decided(Outcome.DENIED, 1)  # not done: nothing to show
    found = lh.just_did(hm)
    assert found is not None and found["window"] == "kitchen"
    hm.model.areas["kitchen"] = replace(hm.model.areas["kitchen"], name="Garage")
    hm.area_roles["kitchen"] = "garage"
    found = lh.just_did(hm)
    assert found is not None and found["window"] == "garage"
    await hm.stop()


def test_the_moon() -> None:
    assert lh.moon_phase(date(2000, 1, 6)) == 0
    assert abs(lh.moon_phase(date(2000, 1, 21)) - 0.5) < 0.03  # a full moon
