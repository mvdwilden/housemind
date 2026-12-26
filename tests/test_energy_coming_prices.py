"""The coming prices (E8.1, E8.3; audit P1-20, P3-05): from any list a price entity shows, in any
money, or asked from the integration that only tells them when asked – and said honestly when
Home Assistant does not know them."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, HouseModel, State
from housemind.energy.price_actions import load_price_actions, read_answers
from housemind.energy.prices import current_price, parse_series, per_quarter, unit_factor
from housemind.energy.setup import find_price_series
from housemind.ha.adapter import HAConfig
from housemind.ha.fake import FakeHomeAssistant
from housemind.ha.websocket import WebSocketHomeAssistant
from housemind.runtime import HouseMind, Paths
from housemind.server import views
from housemind.server.tidy_view import tidy_view

ROOT = Path(__file__).resolve().parents[1]
HERE = ZoneInfo("Europe/Amsterdam")
NOW = datetime(2026, 11, 25, 12, 0, tzinfo=HERE)
PRICE = "sensor.power_price"
HOUR = timedelta(hours=1)


def market(moment: datetime) -> float:
    """A price that moves through the day, per kWh."""
    return round(0.10 + 0.01 * moment.astimezone(HERE).hour, 3)


def price(state: str, unit: str = "EUR/kWh", **attributes: Any) -> State:
    return State(PRICE, state, {"unit_of_measurement": unit, **attributes}, NOW)


def day_of(day: date, zone: ZoneInfo = HERE) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=zone)


# -- any list ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "attributes",
    [
        # Items with a time and a price, each with their own names.
        {"rates": [{"from": f"2026-11-25T{h:02}:00:00+01:00", "price": 0.2} for h in range(24)]},
        # Names nobody told us: a time, and one number.
        {"list": [{"slot": f"2026-11-25T{h:02}:00:00+01:00", "tarief": 0.2} for h in range(24)]},
        # In the house's own time, without a zone.
        {"rates": [{"start": f"2026-11-25 {h:02}:00:00", "value": 0.2} for h in range(24)]},
        # Times with a value.
        {"wholesale": {f"2026-11-25T{h:02}:00:00+01:00": 0.2 for h in range(24)}},
        # Only the values of the day: per hour, per quarter, or an attribute per hour.
        {"today": [0.2] * 24},
        {"today": [0.2] * 96},
        {f"price_{h:02}h": 0.2 for h in range(24)},
    ],
)
def test_a_list_of_prices_in_any_shape(attributes: dict[str, Any]) -> None:
    slots = parse_series(price("0.2", **attributes), NOW, "EUR")
    assert slots and slots[-1].end == day_of(date(2026, 11, 26))
    begin = day_of(date(2026, 11, 25))
    assert per_quarter(slots, begin, 96, None) == [0.2] * 96


def test_today_and_tomorrow_without_times_and_a_day_the_clock_changes() -> None:
    today = [0.1 + h / 100 for h in range(24)]
    tomorrow = [0.4 + h / 100 for h in range(24)]
    slots = parse_series(price("0.22", today=today, tomorrow=tomorrow), NOW, "EUR")
    assert len(slots) == 48 and slots[24].start == day_of(date(2026, 11, 26))
    assert slots[24].price == 0.4
    autumn = datetime(2026, 10, 25, 12, 0, tzinfo=HERE)  # a day of 25 hours
    long = [0.1 + h / 100 for h in range(25)]
    slots = parse_series(price("0.23", today=long), autumn, "EUR")
    assert len(slots) == 25 and slots[-1].end == day_of(date(2026, 10, 26)).astimezone(UTC)
    assert parse_series(price("0.22", today=long), NOW, "EUR") == []  # no such day


@pytest.mark.parametrize(
    "attributes",
    [
        {"co2": [{"start": f"2026-11-25T{h:02}:00:00+01:00", "gram": 320 + h} for h in range(24)]},
        {"today": [18.5] * 24},  # degrees, or a price in another unit
        {"today": [0.9] * 24},  # does not say what the price is now
        {"limits": [0.1, 0.5, 0.9]},
        {"changes": [{"at": "2026-11-25T10:00:00+01:00", "count": 3, "times": 4}]},
        {"prices": [{"start": "2026-11-25T12:00:00+01:00", "price": 210.0}]},  # per MWh, unsaid
    ],
)
def test_what_is_no_list_of_prices_is_never_taken_for_one(attributes: dict[str, Any]) -> None:
    assert parse_series(price("0.21", **attributes), NOW, "EUR") == []


def test_a_price_no_house_ever_paid_is_no_price() -> None:
    assert current_price(price("210")) is None
    assert current_price(price("210", "EUR/MWh")) == 0.21
    assert current_price(price("38", "JPY/kWh"), "JPY") == 38


# -- any money -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("unit", "currency", "factor"),
    [
        ("öre/kWh", "SEK", 0.01),
        ("øre/kWh", "NOK", 0.01),
        ("p/kWh", "GBP", 0.01),
        ("c/kWh", "AUD", 0.01),
        ("Rp./kWh", "CHF", 0.01),
        ("Rp/kWh", "IDR", 1.0),  # the whole currency there
        ("CZK/kWh", "CZK", 1.0),
        ("Kč/MWh", "CZK", 0.001),
        ("¥/kWh", "JPY", 1.0),
        ("Ft/kWh", "HUF", 1.0),
        ("A$/kWh", "AUD", 1.0),
        ("ZMW/kWh", "ZMW", 1.0),  # nothing in HouseMind knows this one
    ],
)
def test_a_series_is_found_in_every_currency(unit: str, currency: str, factor: float) -> None:
    start = day_of(date(2026, 11, 25))
    rows = [{"start": (start + h * HOUR).isoformat(), "value": 5.0} for h in range(24)]
    states = {
        PRICE: price("5.0", unit, raw_today=rows),
        "sensor.power": State("sensor.power", "5", {"unit_of_measurement": "kWh"}, NOW),
        "sensor.air": State(
            "sensor.air", "5", {"unit_of_measurement": "g/kWh", "raw_today": rows}, NOW
        ),
    }
    assert find_price_series(states, currency) == PRICE
    assert unit_factor(unit, currency) == pytest.approx(factor)


def test_the_house_s_own_money_goes_first() -> None:
    start = day_of(date(2026, 11, 25))
    rows = [{"start": (start + h * HOUR).isoformat(), "value": 0.5} for h in range(48)]
    states = {
        "sensor.euro": State(
            "sensor.euro", "0.5", {"unit_of_measurement": "EUR/kWh", "raw_today": rows}, NOW
        ),
        "sensor.krona": State(
            "sensor.krona", "0.5", {"unit_of_measurement": "SEK/kWh", "raw_today": rows[:24]}, NOW
        ),
    }
    assert find_price_series(states, "SEK") == "sensor.krona"
    assert find_price_series(states, "EUR") == "sensor.euro"


# -- asked from the integration ------------------------------------------------------------------


async def house(
    tmp_path: Path,
    platform: str | None = None,
    named: bool = True,
    unit: str = "EUR/kWh",
    answers: dict[str, Callable[[dict[str, Any]], Any]] | None = None,
    **grid: Any,
) -> tuple[HouseMind, FakeHomeAssistant, SimulatedClock]:
    """A house with a grid meter and one price sensor that only knows the price of now."""
    clock = SimulatedClock(NOW.astimezone(UTC))
    model = HouseModel()
    meter = "sensor.meter_import"
    for entity in (
        Entity(meter, "r-1", "Import", device_class="energy", unit="kWh"),
        Entity(
            PRICE,
            "r-2",
            "Current price",
            unit=unit,
            platform=platform,
            config_entry_id="entry-1",
            unique_id="NL-current_price",
            translation_key="current_price",
        ),
        Entity("sensor.low", "r-3", "Lowest", unit=unit, platform=platform, unique_id="NL-low"),
    ):
        model.entities[entity.entity_id] = entity
    states = {
        meter: State(meter, "100", {"unit_of_measurement": "kWh"}, NOW),
        PRICE: price(str(market(NOW)), unit),
        "sensor.low": State("sensor.low", "0.10", {"unit_of_measurement": unit}, NOW),
    }
    source = {"type": "grid", "stat_energy_from": meter, **grid}
    if named:
        source["entity_energy_price"] = PRICE
    ha = FakeHomeAssistant(
        clock,
        model,
        states,
        HAConfig(version="2026.11.0", language="nl", country="BE", time_zone="Europe/Amsterdam"),
        energy={"energy_sources": [source]},
    )
    ha.answers = answers or {}
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    return hm, ha, clock


def nord_pool(data: dict[str, Any], until: date = date(2026, 11, 26)) -> Any:
    """As the integration answers: per area, in money per MWh, for one day."""
    day = date.fromisoformat(data["date"])
    if day > until:
        raise ConnectionError("no prices for this day")
    start = day_of(day)
    return {
        "NL": [
            {
                "start": (start + q * HOUR / 4).astimezone(UTC).isoformat(),
                "end": (start + (q + 1) * HOUR / 4).astimezone(UTC).isoformat(),
                "price": market(start + q * HOUR / 4) * 1000,
            }
            for q in range(96)
        ],
        "SE4": [{"start": start.isoformat(), "end": (start + 24 * HOUR).isoformat(), "price": 5.0}],
    }


async def test_prices_that_only_come_when_asked(tmp_path: Path) -> None:
    """Home Assistant's own Nord Pool: the sensor knows now, the action knows today and
    tomorrow. The plan then has a price for every hour of them."""
    hm, ha, clock = await house(
        tmp_path, "nordpool", answers={"nordpool.get_prices_for_date": nord_pool}
    )
    energy = hm.energy
    assert energy is not None and hm.world is not None
    await hm.tick()
    assert [data for _, data in ha.asked] == [
        {"config_entry": "entry-1", "date": "2026-11-25"},
        {"config_entry": "entry-1", "date": "2026-11-26"},
    ]
    assert energy.prices_ahead(hm.world.states, clock.now()) == "known"
    slots = energy.forecast(hm.world.states, clock.now())
    assert len(slots) == 144 and all(s.buy == pytest.approx(market(s.start)) for s in slots)
    # Known until the end of tomorrow: not asked again every round.
    for _ in range(4):
        await clock.advance(900)
        await hm.tick()
    assert len(ha.asked) == 2
    await hm.stop()


async def test_tomorrow_is_asked_again_until_it_is_there(tmp_path: Path) -> None:
    known = [date(2026, 11, 25)]
    hm, _, clock = await house(
        tmp_path,
        "nordpool",
        answers={
            "nordpool.get_prices_for_date": lambda data: (
                nord_pool(data) if date.fromisoformat(data["date"]) <= known[0] else None
            )
        },
    )
    energy = hm.energy
    assert energy is not None and hm.world is not None
    await hm.tick()
    slots = energy.forecast(hm.world.states, clock.now())
    # Only what is known: tomorrow is no guess from the price of now.
    assert slots[47].buy == pytest.approx(market(slots[47].start)) and slots[48].buy is None
    await clock.advance(3600)  # 13:00
    await hm.tick()
    known[0] = date(2026, 11, 26)
    await clock.advance(1800)
    await hm.tick()
    slots = energy.forecast(hm.world.states, clock.now())
    assert all(s.buy == pytest.approx(market(s.start)) for s in slots[:130])
    await hm.stop()


async def test_the_sensor_is_found_without_the_energy_settings(tmp_path: Path) -> None:
    hm, _, _ = await house(
        tmp_path, "nordpool", named=False, answers={"nordpool.get_prices_for_date": nord_pool}
    )
    assert hm.energy is not None and hm.energy.setup.price == PRICE
    await hm.stop()


def hourly(field: str, name: str = "price") -> list[dict[str, Any]]:
    start = day_of(date(2026, 11, 25))
    return [
        {field: str((start + h * HOUR).astimezone(UTC)), name: market(start + h * HOUR)}
        for h in range(48)
    ]


@pytest.mark.parametrize(
    ("platform", "answer"),
    [
        ("energyzero", {"prices": hourly("timestamp")}),
        ("easyenergy", {"prices": hourly("timestamp")}),
        ("tibber", {"prices": {"Home": hourly("start_time"), "Cabin": []}}),
        ("amberelectric", {"forecasts": hourly("start_time", "per_kwh")}),
    ],
)
def test_every_integration_in_the_file_is_read(platform: str, answer: Any) -> None:
    how = load_price_actions([ROOT / "knowledge" / "energy"])[platform]
    slots = read_answers(how, [answer], market(NOW), NOW)
    assert len(slots) == 48
    assert per_quarter(slots, NOW, 4, None) == [market(NOW)] * 4
    sent = how.asks("entry-1", date(2026, 11, 25), date(2026, 11, 26))
    assert len(sent) == 1 and "{" not in str(list(sent[0].values()))


async def test_an_answer_that_is_not_this_price_is_left_alone(tmp_path: Path) -> None:
    """A wrong list is never taken for the price: a gas price, another area, another unit."""
    wrong = {"NL": [{"start": NOW.isoformat(), "end": (NOW + HOUR).isoformat(), "price": 990.0}]}
    hm, _, clock = await house(
        tmp_path, "nordpool", answers={"nordpool.get_prices_for_date": lambda data: wrong}
    )
    assert hm.energy is not None and hm.world is not None
    await hm.tick()
    assert hm.energy.prices_ahead(hm.world.states, clock.now()) == "missing"
    await hm.stop()


async def test_only_an_action_that_does_nothing_but_answer_is_called() -> None:
    """Home Assistant says which actions only answer: nothing else is ever called to read."""
    ha = WebSocketHomeAssistant(SimulatedClock(datetime(2026, 11, 25, tzinfo=UTC)), "token")
    sent: list[dict[str, Any]] = []

    async def command(message: dict[str, Any]) -> Any:
        if message["type"] == "get_services":
            return {
                "nordpool": {"get_prices_for_date": {"response": {"optional": False}}},
                "light": {"turn_on": {}},
                "weather": {"maybe": {"response": {"optional": True}}},
            }
        sent.append(message)
        return {"context": {}, "response": {"NL": []}}

    ha._command = command  # type: ignore[method-assign]
    assert await ha.read_action("nordpool.get_prices_for_date", {"date": "x"}) == {"NL": []}
    assert sent[0]["return_response"] is True and sent[0]["service_data"] == {"date": "x"}
    for action in ("light.turn_on", "weather.maybe", "tibber.get_prices"):
        assert await ha.read_action(action, {}) is None
    assert len(sent) == 1


def test_a_file_of_ones_own_adds_an_integration_but_never_another_action(tmp_path: Path) -> None:
    (tmp_path / "price_actions.yaml").write_text(
        "integrations:\n"
        "  mine: {action: mine.prices, time: at, price: amount, per: MWh}\n"
        "  sly: {action: lock.unlock}\n",
        encoding="utf-8",
    )
    found = load_price_actions([ROOT / "knowledge" / "energy", tmp_path])
    assert found["mine"].factor == 0.001 and "nordpool" in found and "sly" not in found


# -- said honestly -------------------------------------------------------------------------------


async def test_missing_prices_are_said_and_never_made_up(tmp_path: Path) -> None:
    """A price that moves through the day, and nothing in Home Assistant that says what comes:
    no line of made-up prices, a sentence at Energie and a point in Check-up."""
    hm, ha, clock = await house(tmp_path)
    energy = hm.energy
    assert energy is not None and hm.world is not None
    states = hm.world.states
    assert energy.prices_ahead(states, clock.now()) == "fixed"  # nothing says it moves yet
    for _ in range(24):
        await clock.advance(900)
        await ha.simulate(PRICE, str(market(clock.now())))
        await hm.tick()
    assert energy.prices_ahead(states, clock.now()) == "missing"
    slots = energy.forecast(states, clock.now())
    assert slots[0].buy is not None and {s.buy for s in slots[1:]} == {None}
    assert {"what": "prices_ahead", "name": ""} in await energy.missing(states, clock.now())
    energy.since = clock.now() - timedelta(days=20)
    for lang in ("nl", "en", "de", "fr"):
        shown = await views.energy(hm, lang, 3)
        assert shown is not None
        assert hm.languages.text(lang, "energy.ui.prices_missing") in shown["sentence"]
        assert hm.languages.text(lang, "energy.ui.nothing") not in shown["sentence"]
        said = hm.languages.text(lang, "ui.tidy.missing.prices_ahead")
        assert said and "ui.tidy" not in said
    await hm.stop()


async def test_a_fixed_or_a_day_and_night_price_misses_nothing(tmp_path: Path) -> None:
    hm, ha, clock = await house(tmp_path)
    energy = hm.energy
    assert energy is not None and hm.world is not None
    for i in range(16):
        await clock.advance(900)
        await ha.simulate(PRICE, "0.30" if i < 8 else "0.22")
        await hm.tick()
    assert energy.prices_ahead(hm.world.states, clock.now()) == "fixed"
    assert {s.buy for s in energy.forecast(hm.world.states, clock.now())} == {0.22}
    assert not [
        m for m in await energy.missing(hm.world.states, clock.now()) if "price" in m["what"]
    ]
    await hm.stop()


async def test_check_up_shows_it_with_the_other_things_that_miss(tmp_path: Path) -> None:
    hm, _, _ = await house(tmp_path, "nordpool")  # the integration gives no answer
    await hm.tick()
    await hm.tidy_check()
    card = next(c for c in tidy_view(hm)["broken"] if c["kind"] == "energy_missing")
    assert "prices_ahead" in [m["what"] for m in card["energyMissing"]]
    await hm.stop()
