"""A quiet morning: no light by a guess, the dog stays the dog, a closet lamp is no light, and
the weather that agrees with itself (18-12-2026).

Found in a real house, one morning:

- at 05:22 the bedroom lamps came up to full, twenty minutes before "you usually get up around
  05:42". Nobody had set an alarm and everyone was asleep: the usual time is a guess, and a
  guess never puts the light on. Light for waking up now only comes for a phone's alarm;
- the presence sensor in the hall saw the dog all night, the camera there saw nobody. When the
  house woke up, the dog counted as a person and the hall light burned for twenty minutes. Now
  what was the pet while the house slept stays the pet until the sensor sees nobody, or a person
  shows in that room itself;
- a lamp inside the wardrobe on Altijd aan counted as "people chose their light": coming into
  the dark bedroom, the lamps never went on. A lamp on Altijd aan is nobody's light;
- the morning briefing said "heavy rain" every day: the first weather source by name forecast
  "pouring" for every day, with 0 mm. Now the briefing tells a source that agrees with itself.

Written from the residents' side; each test fails without the fix."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from housemind.brain.levels import Standen
from housemind.brain.when import when
from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, State
from housemind.demo.houses import load_demo_house
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind, Paths
from housemind.world.calendar import DayType
from housemind.world.house_mode import HouseMode
from housemind.world.occupancy import OccupancyModel
from tests.test_briefing import start as briefing_start
from tests.test_briefing import wake_up
from tests.test_pets_asleep import INDOORS, T0, _change, _model
from tests.test_rhythm import local, until
from tests.test_rhythm import start as rhythm_start

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("Europe/Amsterdam")

# -- no light by a guess ------------------------------------------------------------------


async def test_no_light_at_the_usual_time_without_an_alarm(tmp_path: Path) -> None:
    """The house learned that people get up around 05:42 on a workday. Nobody set an alarm:
    the bedroom stays dark while everyone sleeps, and no question about it comes the evening
    before. The rule says it is for a phone's alarm."""
    hm, clock, ha = await rhythm_start(local(19, 4, 30), tmp_path)  # Monday, a workday
    assert hm.learning is not None and hm.world is not None
    for day in (13, 14, 15, 16):  # four workdays: up around 05:42
        hm.rhythm.record(
            HouseMode.SLEEP, HouseMode.HOME, local(day, 5, 42), DayType.WORKDAY, DayType.WORKDAY
        )
    hm.learning.steps[("wake_light", "bedroom")] = Step.AUTONOMOUS
    hm.world.modes.mode = HouseMode.SLEEP
    hm.world.modes.manual = True
    await until(clock, hm, local(19, 5, 50))
    assert ha.states["light.bedroom"].state == "off"  # was 3 %, then 15 %, 35 % …
    row = when(hm, "nl", "wake_light", "bedroom", Step.AUTONOMOUS, 4)
    assert "wekker van je telefoon" in row["when"]
    assert "zonder wekker doe ik niets" in row.get("whenDetail", "")
    await hm.stop()


async def test_the_evening_question_only_for_a_real_alarm(tmp_path: Path) -> None:
    """On Voorstellen HouseMind asked the evening before "Shall I wake you slowly at 05:42?"
    from the usual time alone."""
    hm, clock, _ha = await rhythm_start(local(18, 18, 0), tmp_path)  # Sunday evening
    for day in (13, 14, 15, 16):
        hm.rhythm.record(
            HouseMode.SLEEP, HouseMode.HOME, local(day, 5, 42), DayType.WORKDAY, DayType.WORKDAY
        )
    await until(clock, hm, local(18, 21, 0))
    asked = [p for p in await hm.proposals.open(clock.now()) if p.skill == "wake_light"]
    assert not asked
    await hm.stop()


# -- the dog stays the dog --------------------------------------------------------------------


def test_the_dog_in_the_hall_stays_the_dog_when_the_house_wakes() -> None:
    """The presence sensor in the hall saw the dog all night. The house wakes up: the dog is
    still no one, also an hour later, until a person shows in the hall itself. Someone walking
    upstairs is someone in the hall for two minutes, as at night."""
    occ = OccupancyModel(_model(), pet_areas={"hall"})
    occ.ways = {"landing"}
    occ.update(_change("binary_sensor.hall_presence", "on"), T0)
    assert not occ.evaluate(T0, asleep=True, indoors=INDOORS)["hall"].occupied
    woke = T0 + timedelta(hours=2)
    assert not occ.evaluate(woke, asleep=False, indoors=INDOORS)["hall"].occupied
    later = woke + timedelta(hours=1)
    assert not occ.evaluate(later, asleep=False, indoors=INDOORS)["hall"].occupied
    # Someone starts to walk on the landing: perhaps coming down – two minutes a person's.
    occ.update(_change("binary_sensor.landing_motion", "on"), later)
    assert occ.evaluate(later, asleep=False, indoors=INDOORS)["hall"].occupied
    gone = later + timedelta(minutes=3)
    assert not occ.evaluate(gone, asleep=False, indoors=INDOORS)["hall"].occupied


def test_a_person_in_the_hall_or_a_new_presence_is_someone_again() -> None:
    """A hand on the hall light is a person here: from then on the hall is someone's, also
    after the hand's moment. Once the sensor saw nobody, the next presence by day is someone at
    once – as before. And who comes in just as the house wakes is someone, not the pet."""
    occ = OccupancyModel(_model(), pet_areas={"hall"})
    occ.update(_change("binary_sensor.hall_presence", "on"), T0)
    assert not occ.evaluate(T0, asleep=True, indoors=INDOORS)["hall"].occupied
    woke = T0 + timedelta(hours=2)
    assert not occ.evaluate(woke, asleep=False, indoors=INDOORS)["hall"].occupied
    occ.update(_change("light.hall", "on"), woke)
    assert occ.evaluate(woke, asleep=False, indoors=INDOORS)["hall"].occupied
    hour = woke + timedelta(hours=1)
    assert occ.evaluate(hour, asleep=False, indoors=INDOORS)["hall"].occupied
    # The sensor sees nobody, and later someone again: someone, as always by day.
    occ = OccupancyModel(_model(), pet_areas={"hall"})
    occ.update(_change("binary_sensor.hall_presence", "on"), T0)
    assert not occ.evaluate(T0, asleep=True, indoors=INDOORS)["hall"].occupied
    off = T0 + timedelta(hours=2)
    occ.update(_change("binary_sensor.hall_presence", "off", "on"), off)
    assert not occ.evaluate(off, asleep=False, indoors=INDOORS)["hall"].occupied
    back = off + timedelta(minutes=10)
    occ.update(_change("binary_sensor.hall_presence", "on"), back)
    assert occ.evaluate(back, asleep=False, indoors=INDOORS)["hall"].occupied
    # Someone comes into the hall in the morning, and the house wakes up with them: that
    # presence began just now, so it is perhaps the one who woke the house – someone.
    occ = OccupancyModel(_model(), pet_areas={"hall"})
    morning = T0 + timedelta(hours=3)
    occ.update(_change("binary_sensor.hall_presence", "on"), morning)
    assert not occ.evaluate(morning, asleep=True, indoors=INDOORS)["hall"].occupied
    assert occ.evaluate(morning, asleep=False, indoors=INDOORS)["hall"].occupied
    soon = morning + timedelta(minutes=5)
    assert occ.evaluate(soon, asleep=False, indoors=INDOORS)["hall"].occupied


# -- a closet lamp on Altijd aan is nobody's light -------------------------------------------


async def test_a_lamp_on_always_on_does_not_keep_the_bedroom_dark(tmp_path: Path) -> None:
    """The lamp inside the wardrobe is on Altijd aan. Someone comes into the dark bedroom in the
    evening: the bedroom lamp goes on, as in a bedroom without it."""
    at = datetime(2026, 12, 17, 21, 0, tzinfo=TZ)
    clock = SimulatedClock(at.astimezone(UTC))
    house = load_demo_house("family_home", clock, "nl")
    ha = house.ha
    sensor, closet = "binary_sensor.bedroom_presence", "light.bedroom_closet"
    ha.model.entities[sensor] = Entity(
        sensor, f"r-{sensor}", "Aanwezigheid", area_id="bedroom", device_class="occupancy"
    )
    ha.states[sensor] = State(sensor, "off", {}, clock.now())
    ha.model.entities[closet] = Entity(closet, f"r-{closet}", "Kast", area_id="bedroom")
    ha.states[closet] = State(
        closet,
        "on",
        {"brightness": 100, "supported_color_modes": ["brightness"], "color_mode": "brightness"},
        clock.now(),
    )
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set())
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,?,?,?)",
        ("demo-user-1", "Resident 1", 3, json.dumps({}), clock.now().isoformat()),
    )
    await hm._refresh_people()
    assert hm.learning is not None and hm.world is not None
    for skill in ("light_on_entry", "light_off_leave"):
        hm.learning.steps[(skill, "bedroom")] = Step.AUTONOMOUS
    hm.world.modes.mode = HouseMode.HOME
    hm.world.modes.manual = True
    assert await hm.levels_save(closet, {**Standen().to_json(), "keep": "on"})
    for _ in range(20):  # ten quiet minutes
        await clock.advance(30)
        await hm.tick()
    await ha.simulate(sensor, "on")
    for _ in range(4):
        await clock.advance(5)
        await hm.tick()
    assert ha.states["light.bedroom"].state == "on"
    assert ha.states[closet].state == "on"  # and the closet lamp stays as it is
    await hm.stop()


# -- the weather that agrees with itself ------------------------------------------------------


async def test_the_briefing_tells_the_weather_that_agrees_with_itself(tmp_path: Path) -> None:
    """Two weather sources. The first by name forecasts "pouring" for today with 0 mm – every
    day; the other "cloudy". Vesta said "heavy rain" every morning; now she says cloudy."""
    hm, clock, ha = await briefing_start(datetime(2026, 10, 19, 6, 55, tzinfo=TZ), tmp_path)
    day = "2026-10-19T12:00:00+00:00"
    radar = "weather.a_radar"
    ha.model.entities[radar] = Entity(radar, f"r-{radar}", "Radar")
    await ha.simulate(radar, "pouring", {"temperature": 8})
    ha.forecasts[radar] = [
        {
            "datetime": day,
            "condition": "pouring",
            "temperature": 10,
            "templow": 6,
            "precipitation": 0,
            "precipitation_probability": 100,
        },
    ]
    ha.forecasts["weather.home"] = [
        {
            "datetime": day,
            "condition": "cloudy",
            "temperature": 11.1,
            "templow": 8.6,
            "precipitation": 0,
        },
    ]
    await wake_up(hm, clock, ha)
    assert len(ha.spoken) == 1
    text = ha.spoken[0][1]
    assert "bewolkt" in text and "zware regen" not in text
    await hm.stop()


async def test_one_source_that_says_rain_with_rain_is_told(tmp_path: Path) -> None:
    """Real rain still is rain: a forecast of rain with millimetres says so."""
    hm, clock, ha = await briefing_start(datetime(2026, 10, 19, 6, 55, tzinfo=TZ), tmp_path)
    ha.forecasts["weather.home"] = [
        {
            "datetime": "2026-10-19T12:00:00+00:00",
            "condition": "pouring",
            "temperature": 11,
            "templow": 8,
            "precipitation": 12.5,
        },
    ]
    await wake_up(hm, clock, ha)
    assert "zware regen" in ha.spoken[0][1]
    await hm.stop()
