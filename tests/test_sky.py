"""The sky over the house (E6.7, design 166.2): how hard it blows in any unit, whether it is wet,
whether the sun shines and on which side of the house – anywhere on earth, with what a house has."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.rhythm import daily_words
from housemind.core.model import Area, Entity, HouseModel, State
from housemind.i18n.catalog import Languages, load_languages
from housemind.world.sky import SIDES, SkySensors, SkyWords, clear_sky, kmh, look, on_side, side_of
from housemind.world.sun import direction, elevation

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 7, 14, 11, 30, tzinfo=UTC)


@pytest.fixture(scope="module")
def languages() -> Languages:
    return load_languages([ROOT / "knowledge" / "languages"])


def words(languages: Languages, key: str) -> tuple[str, ...]:
    return tuple(daily_words(languages, key))


def state(entity_id: str, value: str, unit: str | None = None, **more: Any) -> State:
    return State(entity_id, value, {"unit_of_measurement": unit, **more} if unit else more, NOW)


# -- the sun ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("place", "when", "compass"),
    [
        ((52.37, 4.90), datetime(2026, 7, 14, 11, 46, tzinfo=UTC), 180),  # noon in Amsterdam
        ((52.37, 4.90), datetime(2026, 7, 14, 6, 0, tzinfo=UTC), 79),
        ((52.37, 4.90), datetime(2026, 7, 14, 17, 0, tzinfo=UTC), 273),
        ((-33.87, 151.21), datetime(2026, 1, 14, 2, 4, tzinfo=UTC), 0),  # noon in Sydney: north
        ((-33.87, 151.21), datetime(2026, 1, 14, 20, 0, tzinfo=UTC), 109),
        ((40.71, -74.01), datetime(2026, 7, 14, 17, 2, tzinfo=UTC), 180),  # noon in New York
    ],
)
def test_where_the_sun_stands(place: tuple[float, float], when: datetime, compass: float) -> None:
    apart = abs(direction(*place, when) - compass) % 360
    assert min(apart, 360 - apart) < 4, direction(*place, when)


def test_the_height_is_as_it_was() -> None:
    assert elevation(52.37, 4.90, datetime(2026, 7, 14, 11, 46, tzinfo=UTC)) == pytest.approx(
        59.1, abs=0.5
    )


# -- the side of the house --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "side"),
    [
        *(("Screen zuid", 180), ("Screens zuidwest", 225), ("Rolluik noordoost", 45)),
        *(("Awning south side", 180), ("South-west blind", 225), ("North West screen", 315)),
        *(("Markise Südseite", 180), ("Rollladen Nordwest", 315)),
        *(("Store côté sud", 180), ("Store sud-ouest", 225)),
        *(("Woonkamer gordijn", None), ("Zuidas kantoor", None), ("Screen noord-zuid", None)),
        *(("Ostersund", None), ("Weston blind", None), ("Westminster shade", None)),
    ],
)
def test_the_side_in_a_name(languages: Languages, name: str, side: float | None) -> None:
    found = side_of(name, {s: words(languages, f"side_{s}") for s in SIDES})
    if side is None:
        assert found is None
    else:
        assert found is not None and abs(found - side) < 25, found


def test_on_side() -> None:
    assert on_side(180, 180, 80) and on_side(110, 180, 80) and not on_side(90, 180, 80)
    assert on_side(350, 20, 80) and not on_side(200, 20, 80)  # past the north
    assert on_side(None, 180, 80) and on_side(90, None, 80)  # nobody knows: then it can


# -- wind -------------------------------------------------------------------------------------


def test_every_unit_of_wind() -> None:
    for value, unit in ((36, "km/h"), (10, "m/s"), (22.37, "mph"), (19.44, "kn"), (32.8, "ft/s")):
        assert kmh(value, unit) == pytest.approx(36, abs=0.1), unit
    five, six = kmh(5, "Beaufort"), kmh(6, "Beaufort")
    assert five is not None and six is not None and 29 <= five <= 38 and 39 <= six <= 49
    for wrong in ("unavailable", None, "nan", -3):
        assert kmh(wrong, "km/h") is None
    assert kmh(10, "furlong") is None and kmh(10, None) is None


def test_the_sensors_of_a_house(languages: Languages) -> None:
    """Gusts apart, and nothing that tells of a day, an average or tomorrow; a leak detector
    indoors is no rain."""
    model = HouseModel()
    model.areas = {"garden": Area("garden", "Tuin"), "bath": Area("bath", "Badkamer")}
    for entity_id, name, kind, area in (
        ("sensor.wind", "Windsnelheid", "wind_speed", "garden"),
        ("sensor.gust", "Windstoten", "wind_speed", "garden"),
        ("sensor.gust_en", "Wind gust", "wind_speed", "garden"),
        ("sensor.wind_max", "Windsnelheid max vandaag", "wind_speed", "garden"),
        ("sensor.wind_1d", "Windsnelheid 1d", "wind_speed", "garden"),
        ("sensor.wind_avg", "Average wind", "wind_speed", "garden"),
        ("sensor.rain", "Neerslag", "precipitation_intensity", "garden"),
        ("sensor.sun", "Straling", "irradiance", "garden"),
        ("binary_sensor.rain", "Regensensor", "moisture", "garden"),
        ("binary_sensor.rain_shower", "Regendouche lek", "moisture", "bath"),
        ("binary_sensor.pot", "Bloempot", "moisture", "garden"),
        ("sensor.left_alone", "Windsnelheid 2", "wind_speed", "garden"),
    ):
        model.entities[entity_id] = Entity(
            entity_id, f"r-{entity_id}", name, area_id=area, device_class=kind
        )
    listed = SkyWords(*(words(languages, k) for k in ("wind_gust", "not_now", "rain_sensor")))
    found = SkySensors.find(model, listed, {"garden"}, {"sensor.left_alone"})
    assert found.wind == ["sensor.wind"]
    assert found.gust == ["sensor.gust", "sensor.gust_en"]
    assert found.rain == ["binary_sensor.rain", "sensor.rain"]
    assert found.sun == ["sensor.sun"]


def test_a_sensor_that_stands_still(languages: Languages) -> None:
    """Its own sensor says nought while the weather says a storm: the hardest of the two counts
    for a storm."""
    states = {
        "sensor.wind": state("sensor.wind", "0", "km/h"),
        "weather.home": state("weather.home", "cloudy", wind_speed=70, wind_speed_unit="km/h"),
    }
    sky = look(states, SkySensors(wind=["sensor.wind"]), None, 40, 180)
    assert sky.wind == 0 and sky.gust is None and sky.hardest == 70


def test_only_a_gust_sensor() -> None:
    states = {
        "sensor.gust": state("sensor.gust", "12", "m/s"),
        "weather.home": state("weather.home", "cloudy", wind_speed=20, wind_speed_unit="km/h"),
    }
    sky = look(states, SkySensors(gust=["sensor.gust"]), None, 40, 180)
    assert sky.gust == pytest.approx(43.2) and sky.wind == 20


def test_nothing_known_is_not_calm() -> None:
    sky = look({}, SkySensors(), None, 40, 180)
    assert sky.wind is None and sky.gust is None and sky.hardest is None and sky.wet is None
    windy = look({"weather.home": state("weather.home", "windy")}, SkySensors(), None, 40, 180)
    assert windy.wind is not None and windy.wind >= 29  # a word and no number


# -- the sun shines ---------------------------------------------------------------------------


def test_the_sun_shines() -> None:
    def shines(weather: str, height: float = 40, watts: str | None = None, **more: Any) -> bool:
        states = {"weather.home": state("weather.home", weather, **more)}
        if watts is not None:
            states["sensor.sun"] = state("sensor.sun", watts, "W/m²")
        sensors = SkySensors(sun=["sensor.sun"] if watts is not None else [])
        return look(states, sensors, None, height, 180).shining

    assert shines("sunny") and shines("partlycloudy")
    assert not shines("cloudy") and not shines("rainy") and not shines("clear-night")
    assert not shines("sunny", height=-2)
    assert not shines("partlycloudy", cloud_coverage=85)
    # Its own sensor goes first, held against what a clear sky gives at this height.
    assert shines("cloudy", watts="600") and not shines("sunny", watts="150")
    assert shines("cloudy", height=12, watts="110") and not shines("cloudy", height=60, watts="110")
    assert shines("sunny", watts="unavailable")
    assert 600 < clear_sky(40) < 700 and clear_sky(-1) == 0


# -- what comes -------------------------------------------------------------------------------


def test_what_comes_within_the_hour() -> None:
    def ahead(*hours: dict[str, Any]) -> Any:
        rows = [{"datetime": (NOW + timedelta(hours=h.pop("at"))).isoformat(), **h} for h in hours]
        weather = state("weather.home", "sunny", wind_speed_unit="m/s")
        return look({"weather.home": weather}, SkySensors(), None, 40, 180, rows, NOW)

    assert ahead({"at": 1, "condition": "rainy"}).soon_wet
    assert not ahead({"at": 2, "condition": "rainy"}).soon_wet
    assert not ahead({"at": -3, "condition": "rainy"}).soon_wet
    assert ahead({"at": 0.5, "wind_speed": 10}).soon_wind == pytest.approx(36)
    assert ahead({"at": 0.5, "precipitation_probability": 80}).soon_wet
    assert not ahead({"at": 0.5, "precipitation": 2.0, "precipitation_probability": 20}).soon_wet
    assert ahead({"at": 0.5, "precipitation": 2.0}).soon_wet
    assert not ahead({"at": 0.5, "precipitation": 0.1}).soon_wet
