"""One sum for Energie (E8.21, E8.22), asked for in the real house: "Ik wil ook dat de som van
alle stromen klopt", and "wat je bouwt, moet altijd voor alle Home Assistant-installaties
kunnen werken".

What comes in – the sun, the grid, what the batteries give – is what goes out – the house, the
car, what the batteries take, the grid. The house is the rest: now, per quarter, per day and in
the chart. Where a measurement is missing HouseMind says so instead of rounding it away, and
Check-up says what is missing. Each test fails without what its docstring says."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from housemind.core.clock import SimulatedClock
from housemind.demo.energy_sim import EnergySim
from housemind.demo.houses import load_demo_house
from housemind.energy.flows import balance, solar_total
from housemind.runtime import HouseMind, Paths
from housemind.server.tidy_view import tidy_view
from housemind.server.views import energy
from tests.energy_houses import House, Sensor, adds_up, build

ROOT = Path(__file__).resolve().parents[1]
NOON = datetime(2026, 11, 25, 11, 0, tzinfo=UTC)


async def _quarters(hm: HouseMind) -> list[dict[str, Any]]:
    return [dict(r) for r in await hm.db.fetchall("SELECT * FROM energy_quarters ORDER BY start")]


async def _days(hm: HouseMind) -> list[dict[str, Any]]:
    return [dict(r) for r in await hm.db.fetchall("SELECT * FROM energy_days")]


def _in_out(row: dict[str, Any]) -> tuple[float, float]:
    into = row["import_kwh"] + row["solar_kwh"] + row["battery_out_kwh"]
    out = row["export_kwh"] + row["battery_in_kwh"] + row["car_kwh"] + row["house_kwh"]
    return into, out


def _up_down(point: dict[str, Any]) -> tuple[float, float]:
    battery = point.get("battery", 0)
    up = point["solar"] + max(-battery, 0) + point.get("gap", 0) + max(point["grid"], 0)
    down = point["house"] + point["boiler"] + point.get("extra", 0) + point.get("car", 0)
    return up, down + max(battery, 0) + max(-point["grid"], 0)


async def _check_everywhere(hm: HouseMind, lang: str) -> dict[str, Any]:
    """In is out now, in every closed quarter, every day, Vandaag and the chart."""
    view = await energy(hm, lang, 4)
    assert view is not None
    live = view["live"]
    found = live["sum"]
    assert found is not None and found["gap"] == 0 and found["in"] == found["out"], live
    known = max(-live["grid"], 0) + sum(max(b["watts"] or 0, 0) for b in live["batteries"])
    known += sum(c["watts"] or 0 for c in live["cars"])
    assert live["house"] == pytest.approx(found["in"] - known, abs=2)
    quarters = await _quarters(hm)
    assert quarters
    for row in quarters:
        assert row["gap_kwh"] == 0 and adds_up(*_in_out(row)), row
    for row in await _days(hm):
        assert row["gap_kwh"] == 0 and adds_up(*_in_out(row)), row
    total = view["todaySum"]
    assert total["gap"] == 0 and adds_up(total["in"], total["out"], slack=0.03), total
    for point in view["chart"]:
        up, down = _up_down(point)
        assert abs(up - down) <= 6, point  # every value is rounded to whole watts
    return view


@pytest.mark.parametrize(
    ("key", "lang"),
    [("energy_home", "nl"), ("energy_home", "en"), ("extended", "nl"), ("extended", "en")],
)
async def test_the_sum_adds_up_in_the_demo_houses(tmp_path: Path, key: str, lang: str) -> None:
    """A day in the demo houses, Dutch and English: the sun, a home battery that charges and
    gives, a car that charges. Now, every quarter, every day, Vandaag and the chart – measured
    before now, planned after – add up, with nothing missing."""
    clock = SimulatedClock(datetime(2026, 11, 25, 6, 0, tzinfo=UTC))
    house = load_demo_house(key, clock, lang)
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    sim = EnergySim(house.ha, ZoneInfo("Europe/Amsterdam"))
    await sim.step(clock.now())
    for _ in range(12 * 8):  # eight hours, from the morning into the afternoon
        await clock.advance(300)
        await sim.step(clock.now())
        await hm.tick()
    await hm.settled()
    view = await _check_everywhere(hm, lang)
    live = view["live"]
    # The sun, the battery and the car are all there, in English as well.
    assert live["solar"] is not None and live["batteries"][0]["watts"] is not None
    assert live["cars"] and live["cars"][0]["pct"] is not None
    today = view["today"]
    assert today["solar_kwh"] > 0 and today["battery_out_kwh"] + today["battery_in_kwh"] > 0
    assert today["car_kwh"] > 0 and today["house_kwh"] > 0
    await hm.stop()


async def test_the_english_demo_house_knows_its_sun_and_battery(tmp_path: Path) -> None:
    """Found when the sum was checked: in the English demo house "Utility room solar power"
    was taken for the grid ("utility" is a word for the grid), so there was no sun and no
    battery power. A room's name in a sensor's name says nothing about what it measures."""
    clock = SimulatedClock(NOON)
    house = load_demo_house("extended", clock, "en")
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    assert hm.energy is not None
    setup = hm.energy.setup
    assert hm.model.entities["sensor.solar_power"].name == "Utility room solar power"
    assert setup.solar_power == "sensor.solar_power"
    assert setup.batteries[0].power == "sensor.home_battery_power"
    assert setup.grid_power == "sensor.grid_power"
    await hm.stop()


# -- a house like the administrator's (29-11-2026), without its names ---------------------

REAL_DEVICES = {
    "p1": "Slimme meter",
    "meter": "Netmeter omvormer",
    "pv": "PV-omvormer",
    "system": "Energiesysteem",
    "battery": "Thuisbatterij",
    "charger": "Laadpaal",
}
REAL = [
    # The grid: kWh per tariff in the energy settings, the power per phase on another meter.
    Sensor("sensor.p1_import_low", "p1", "Afname laag", "energy", "kWh", "100", "p1"),
    Sensor("sensor.p1_import_high", "p1", "Afname hoog", "energy", "kWh", "200", "p1"),
    Sensor("sensor.p1_export_low", "p1", "Teruglevering laag", "energy", "kWh", "50", "p1"),
    Sensor("sensor.p1_export_high", "p1", "Teruglevering hoog", "energy", "kWh", "60", "p1"),
    Sensor("sensor.system_grid_l1_power", "meter", "Net L1 vermogen", "power", "W", "0", "sys"),
    Sensor("sensor.system_grid_l2_power", "meter", "Net L2 vermogen", "power", "W", "0", "sys"),
    Sensor("sensor.system_grid_l3_power", "meter", "Net L3 vermogen", "power", "W", "0", "sys"),
    # The sun: kWh and power of a PV inverter, and apart the panels on the DC side.
    Sensor("sensor.pv_inverter_energy", "pv", "Opgewekt", "energy", "kWh", "900", "pvi"),
    Sensor("sensor.pv_inverter_power", "pv", "Vermogen", "power", "W", "0", "pvi"),
    Sensor("sensor.system_dc_pv_power", "system", "DC PV-vermogen", "power", "W", "0", "sys"),
    # The energy system's own charger, which charges the home battery: never the car.
    Sensor("sensor.system_charger_power", "system", "Charger power", "power", "W", "0", "sys"),
    # The battery: charged and discharged kWh and how full it is in the energy settings; its
    # power apart, + is charging.
    Sensor("sensor.battery_charged", "battery", "Geladen", "energy", "kWh", "300", "sys"),
    Sensor("sensor.battery_discharged", "battery", "Ontladen", "energy", "kWh", "280", "sys"),
    Sensor("sensor.battery_soc", "battery", "Lading", "battery", "%", "62", "sys"),
    Sensor("sensor.battery_power", "battery", "Vermogen", "power", "W", "0", "sys"),
    # The charge point: a device in the energy settings, with kWh, a power and a status.
    Sensor("sensor.charger_energy", "charger", "Energie", "energy", "kWh", "1200", "ev"),
    Sensor(
        "sensor.charger_evcharger_total_power", "charger", "EV charger total power", "power", "W"
    ),
    Sensor("sensor.charger_status", "charger", "Status", "enum", None, "charging", "ev"),
]
REAL_PREFS: dict[str, Any] = {
    "energy_sources": [
        {
            "type": "grid",
            "flow_from": [
                {"stat_energy_from": "sensor.p1_import_low"},
                {"stat_energy_from": "sensor.p1_import_high"},
            ],
            "flow_to": [
                {"stat_energy_to": "sensor.p1_export_low"},
                {"stat_energy_to": "sensor.p1_export_high"},
            ],
        },
        {"type": "solar", "stat_energy_from": "sensor.pv_inverter_energy"},
        {
            "type": "battery",
            "stat_energy_to": "sensor.battery_charged",
            "stat_energy_from": "sensor.battery_discharged",
            "stat_soc": "sensor.battery_soc",
        },
    ],
    "device_consumption": [{"stat_consumption": "sensor.charger_energy"}],
}


def _wire_real(house: House) -> None:
    grid = lambda f: f["import"] - f["export"]  # noqa: E731
    house.powers = {
        "sensor.system_grid_l1_power": lambda f: grid(f) / 3,
        "sensor.system_grid_l2_power": lambda f: grid(f) / 3,
        "sensor.system_grid_l3_power": lambda f: grid(f) / 3,
        "sensor.pv_inverter_power": lambda f: f["pv"],
        "sensor.system_dc_pv_power": lambda f: f["dc"],
        "sensor.battery_power": lambda f: f["charge"] - f["give"],
        "sensor.charger_evcharger_total_power": lambda f: f["car"],
    }
    house.kwh = {"sensor.p1_import_high": 200, "sensor.p1_export_high": 60}
    house.kwh |= {"sensor.pv_inverter_energy": 900, "sensor.battery_charged": 300}
    house.kwh |= {"sensor.battery_discharged": 280, "sensor.charger_energy": 1200}
    house.counters = {  # the high tariff counts now; the DC panels have no counter
        "sensor.p1_import_high": lambda f: f["import"],
        "sensor.p1_export_high": lambda f: f["export"],
        "sensor.pv_inverter_energy": lambda f: f["pv"],
        "sensor.battery_charged": lambda f: f["charge"],
        "sensor.battery_discharged": lambda f: f["give"],
        "sensor.charger_energy": lambda f: f["car"],
    }


async def test_a_house_like_the_administrators(tmp_path: Path) -> None:
    """The grid's kWh per tariff and its power per phase on another meter; the sun from a PV
    inverter and from panels on the DC side; a battery whose power is not in the energy
    settings (+ is charging); a charge point among the devices, with kWh and power; no power
    in the energy settings at all. Everything is found, every sun counts, the sum adds up and
    Check-up misses nothing."""
    house = await build(tmp_path, REAL_DEVICES, REAL, REAL_PREFS)
    hm = house.hm
    assert hm.energy is not None
    s = hm.energy.setup
    assert s.grid_readings[0] == tuple(f"sensor.system_grid_l{n}_power" for n in (1, 2, 3))
    assert [p.readings[0] for p in s.solar_parts] == [
        ("sensor.pv_inverter_power",),
        ("sensor.system_dc_pv_power",),
    ]
    [battery] = s.batteries
    assert battery.named and battery.soc == "sensor.battery_soc"
    assert battery.power == "sensor.battery_power"
    [charger] = s.chargers
    assert charger.named and charger.energy == ["sensor.charger_energy"]
    assert charger.powers[0] == ("sensor.charger_evcharger_total_power",)
    _wire_real(house)
    flows = {"import": 2100.0, "export": 0.0, "pv": 1800.0, "dc": 1200.0}
    flows |= {"charge": 500.0, "give": 0.0, "car": 3700.0}
    await house.run(flows, minutes=60)
    view = await energy(hm, "nl", 4)
    assert view is not None
    live = view["live"]
    assert live["solar"] == 3000  # the inverter and the DC panels, both
    assert live["grid"] == 2100  # three phases added up
    assert live["batteries"] == [{"name": None, "pct": 62, "watts": 500}]
    assert live["cars"] == [{"name": None, "watts": 3700, "plugged": None, "pct": None}]
    assert live["house"] == 900 and live["sum"] == {"in": 5100, "out": 5100, "gap": 0}
    for row in await _quarters(hm):
        assert row["gap_kwh"] == 0 and adds_up(*_in_out(row)), row
    assert view["todaySum"]["gap"] == 0
    # From its own counter, for the 55 minutes since HouseMind first looked.
    assert view["today"]["car_kwh"] == pytest.approx(3.7 * 55 / 60, abs=0.05)
    assert view["clock"]["soc"] == 62
    assert await hm.energy.missing(hm.world.states, hm.clock.now()) == []  # type: ignore[union-attr]
    await hm.stop()


async def test_the_energy_systems_own_charger_is_never_the_car(tmp_path: Path) -> None:
    """Found in the administrator's house (0.4.11): the inverter's own "Charger power", which
    charges the home battery, stood as a second car. Without a charge point in the energy
    settings, the real charge point is still found by its name, and the system's charger is
    not; with one in the settings, nothing else is looked for by name."""
    prefs = {k: v for k, v in REAL_PREFS.items() if k != "device_consumption"}
    house = await build(tmp_path, REAL_DEVICES, REAL, prefs)
    assert house.hm.energy is not None
    [charger] = house.hm.energy.setup.chargers
    assert charger.powers[0] == ("sensor.charger_evcharger_total_power",)
    await house.hm.stop()


async def test_a_battery_whose_power_counts_the_other_way_is_learned(tmp_path: Path) -> None:
    """Which way a battery's power counts differs per make. Laid next to the counters of
    charged and discharged kWh HouseMind finds it itself, without a setting, and keeps it."""
    house = await build(tmp_path, REAL_DEVICES, REAL, REAL_PREFS)
    _wire_real(house)
    house.powers["sensor.battery_power"] = lambda f: f["give"] - f["charge"]  # + is giving
    flows = {"import": 0.0, "export": 300.0, "pv": 1800.0, "dc": 1200.0}
    flows |= {"charge": 1500.0, "give": 0.0, "car": 0.0}
    await house.run(flows, minutes=60)
    hm = house.hm
    view = await energy(hm, "nl", 3)
    assert view is not None
    assert view["live"]["batteries"][0]["watts"] == 1500  # charging, the right way round
    assert view["live"]["house"] == 1200 and view["live"]["sum"]["gap"] == 0
    votes = await hm.db.get_setting("energy_battery_signs")
    assert votes["sensor.battery_power"] <= -2  # learned: + is giving, kept over a restart
    await hm.stop()


async def test_the_power_in_the_energy_settings_follows_home_assistant(tmp_path: Path) -> None:
    """A battery power in Home Assistant's energy settings (``stat_rate``) counts the way Home
    Assistant counts it – + is what goes to the house – from the first moment."""
    prefs = {**REAL_PREFS, "energy_sources": [dict(s) for s in REAL_PREFS["energy_sources"]]}
    prefs["energy_sources"][2]["stat_rate"] = "sensor.battery_power"
    house = await build(tmp_path, REAL_DEVICES, REAL, prefs)
    await house.ha.simulate("sensor.battery_power", "700")  # giving 700 W to the house
    view = await energy(house.hm, "nl", 3)
    assert view is not None and view["live"]["batteries"][0]["watts"] == -700
    await house.hm.stop()


async def test_two_batteries_each_have_their_own_box(tmp_path: Path) -> None:
    """Two home batteries in the energy settings: each with its own power and how full it is –
    one charges, one gives – and both in the sum, now and per quarter."""
    devices = {"p1": "Slimme meter", "a": "Batterij garage", "b": "Batterij zolder"}
    sensors = [
        Sensor("sensor.p1_import", "p1", "Afname", "energy", "kWh", "100", "p1"),
        Sensor("sensor.p1_export", "p1", "Teruglevering", "energy", "kWh", "50", "p1"),
        Sensor("sensor.p1_power", "p1", "Vermogen", "power", "W", "0", "p1"),
    ]
    for key in ("a", "b"):
        sensors += [
            Sensor(f"sensor.{key}_in", key, "Geladen", "energy", "kWh", "10", key),
            Sensor(f"sensor.{key}_out", key, "Ontladen", "energy", "kWh", "10", key),
            Sensor(
                f"sensor.{key}_soc",
                key,
                "Lading",
                "battery",
                "%",
                "40" if key == "a" else "80",
                key,
            ),
            Sensor(f"sensor.{key}_power", key, "Vermogen", "power", "W", "0", key),
        ]
    prefs = {
        "energy_sources": [
            {
                "type": "grid",
                "flow_from": [{"stat_energy_from": "sensor.p1_import"}],
                "flow_to": [{"stat_energy_to": "sensor.p1_export"}],
            },
            *[
                {
                    "type": "battery",
                    "stat_energy_to": f"sensor.{k}_in",
                    "stat_energy_from": f"sensor.{k}_out",
                }
                for k in ("a", "b")
            ],
        ]
    }
    house = await build(tmp_path, devices, sensors, prefs)
    house.powers = {
        "sensor.p1_power": lambda f: f["import"],
        "sensor.a_power": lambda f: f["a"],
        "sensor.b_power": lambda f: f["b"],
    }
    house.counters = {
        "sensor.p1_import": lambda f: f["import"],
        "sensor.a_in": lambda f: max(f["a"], 0),
        "sensor.a_out": lambda f: max(-f["a"], 0),
        "sensor.b_in": lambda f: max(f["b"], 0),
        "sensor.b_out": lambda f: max(-f["b"], 0),
    }
    house.kwh = {k: 10.0 for k in ("sensor.a_in", "sensor.a_out", "sensor.b_in", "sensor.b_out")}
    house.kwh["sensor.p1_import"] = 100.0
    await house.run({"import": 1000.0, "a": 600.0, "b": -400.0}, minutes=45)
    view = await energy(house.hm, "nl", 3)
    assert view is not None
    live = view["live"]
    assert live["batteries"] == [
        {"name": "Batterij garage", "pct": 40, "watts": 600},
        {"name": "Batterij zolder", "pct": 80, "watts": -400},
    ]
    assert live["house"] == 800 and live["sum"] == {"in": 1400, "out": 1400, "gap": 0}
    quarters = await _quarters(house.hm)
    assert quarters[-1]["battery_in_kwh"] == pytest.approx(0.15, abs=0.01)
    assert quarters[-1]["battery_out_kwh"] == pytest.approx(0.1, abs=0.01)
    assert all(adds_up(*_in_out(r)) for r in quarters)
    await house.hm.stop()


async def test_only_kwh_counters_give_now_roughly(tmp_path: Path) -> None:
    """A house whose meters only count kWh: 'now' comes from the counters over the last
    minutes and says 'ongeveer'; per quarter the counters themselves; the sum adds up, and
    Check-up says calmly where a power is missing."""
    devices = {"p1": "Slimme meter", "pv": "Omvormer", "bat": "Thuisbatterij"}
    sensors = [
        Sensor("sensor.p1_import", "p1", "Afname", "energy", "kWh", "100", "p1"),
        Sensor("sensor.p1_export", "p1", "Teruglevering", "energy", "kWh", "50", "p1"),
        Sensor("sensor.pv_energy", "pv", "Opgewekt", "energy", "kWh", "900", "pv"),
        Sensor("sensor.bat_in", "bat", "Geladen", "energy", "kWh", "10", "bat"),
        Sensor("sensor.bat_out", "bat", "Ontladen", "energy", "kWh", "10", "bat"),
    ]
    prefs = {
        "energy_sources": [
            {
                "type": "grid",
                "flow_from": [{"stat_energy_from": "sensor.p1_import"}],
                "flow_to": [{"stat_energy_to": "sensor.p1_export"}],
            },
            {"type": "solar", "stat_energy_from": "sensor.pv_energy"},
            {
                "type": "battery",
                "stat_energy_to": "sensor.bat_in",
                "stat_energy_from": "sensor.bat_out",
            },
        ]
    }
    house = await build(tmp_path, devices, sensors, prefs)
    house.kwh = {"sensor.p1_import": 100, "sensor.p1_export": 50, "sensor.pv_energy": 900}
    house.kwh |= {"sensor.bat_in": 10, "sensor.bat_out": 10}
    house.counters = {
        "sensor.p1_export": lambda f: f["export"],
        "sensor.pv_energy": lambda f: f["pv"],
        "sensor.bat_in": lambda f: f["charge"],
    }
    await house.run({"export": 600.0, "pv": 2400.0, "charge": 1200.0}, minutes=45)
    view = await energy(house.hm, "nl", 3)
    assert view is not None
    live = view["live"]
    assert set(live["about"]) == {"solar", "grid"} and live["batteries"][0]["about"] is True
    assert live["solar"] == 2400 and live["grid"] == -600
    assert live["batteries"][0]["watts"] == 1200 and live["house"] == 600
    assert live["sum"]["gap"] == 0
    assert all(adds_up(*_in_out(r)) for r in await _quarters(house.hm))
    missing = await house.hm.energy.missing(house.hm.world.states, house.clock.now())  # type: ignore[union-attr]
    assert [m["what"] for m in missing] == ["grid_power", "solar_power", "battery_power"]
    await house.hm.stop()


async def test_a_charge_point_per_phase_is_added_up(tmp_path: Path) -> None:
    """A charge point that gives its power only per phase, without a total: the phases are
    added up, so the car counts whole."""
    devices = {"p1": "Slimme meter", "ev": "Wallbox"}
    sensors = [
        Sensor("sensor.p1_import", "p1", "Afname", "energy", "kWh", "100", "p1"),
        Sensor("sensor.p1_power", "p1", "Vermogen", "power", "W", "0", "p1"),
        Sensor("sensor.ev_energy", "ev", "Geladen", "energy", "kWh", "10", "ev"),
        *[
            Sensor(f"sensor.ev_l{n}_power", "ev", f"Vermogen L{n}", "power", "W", "0", "ev")
            for n in (1, 2, 3)
        ],
    ]
    prefs = {
        "energy_sources": [
            {"type": "grid", "flow_from": [{"stat_energy_from": "sensor.p1_import"}]}
        ],
        "device_consumption": [{"stat_consumption": "sensor.ev_energy"}],
    }
    house = await build(tmp_path, devices, sensors, prefs, language="en")
    [charger] = house.hm.energy.setup.chargers  # type: ignore[union-attr]
    assert charger.powers[0] == ("sensor.ev_l1_power", "sensor.ev_l2_power", "sensor.ev_l3_power")
    house.powers = {"sensor.p1_power": lambda f: f["import"]}
    house.powers |= {f"sensor.ev_l{n}_power": (lambda f: f["car"] / 3) for n in (1, 2, 3)}
    house.counters = {
        "sensor.p1_import": lambda f: f["import"],
        "sensor.ev_energy": lambda f: f["car"],
    }
    house.kwh = {"sensor.p1_import": 100, "sensor.ev_energy": 10}
    await house.run({"import": 11600.0, "car": 11100.0}, minutes=30)
    view = await energy(house.hm, "en", 3)
    assert view is not None
    assert view["live"]["cars"][0]["watts"] == 11100 and view["live"]["house"] == 500
    await house.hm.stop()


async def test_a_missing_measurement_is_said_not_rounded_away(tmp_path: Path) -> None:
    """The car charges 3.7 kW, but the grid's power only measures 1 kW of what comes in: more
    goes out than comes in. HouseMind does not round that away. The house is 0, the difference
    stands apart – now, per quarter, per day and in the chart – and Check-up says it calmly."""
    devices = {"p1": "Slimme meter", "ev": "Laadpaal"}
    sensors = [
        Sensor("sensor.p1_import", "p1", "Afname", "energy", "kWh", "100", "p1"),
        Sensor("sensor.p1_power", "p1", "Vermogen", "power", "W", "0", "p1"),
        Sensor("sensor.ev_energy", "ev", "Geladen", "energy", "kWh", "10", "ev"),
        Sensor("sensor.ev_power", "ev", "Vermogen", "power", "W", "0", "ev"),
    ]
    prefs = {
        "energy_sources": [
            {"type": "grid", "flow_from": [{"stat_energy_from": "sensor.p1_import"}]}
        ],
        "device_consumption": [{"stat_consumption": "sensor.ev_energy"}],
    }
    house = await build(tmp_path, devices, sensors, prefs)
    house.powers = {"sensor.p1_power": lambda f: f["seen"], "sensor.ev_power": lambda f: f["car"]}
    house.counters = {
        "sensor.p1_import": lambda f: f["seen"],
        "sensor.ev_energy": lambda f: f["car"],
    }
    house.kwh = {"sensor.p1_import": 100, "sensor.ev_energy": 10}
    await house.run({"seen": 1000.0, "car": 3700.0}, minutes=60)
    hm = house.hm
    view = await energy(hm, "nl", 3)
    assert view is not None
    live = view["live"]
    assert live["house"] == 0 and live["sum"] == {"in": 1000, "out": 3700, "gap": 2700}
    quarters = await _quarters(hm)
    assert all(r["house_w"] == 0 and r["gap_kwh"] > 0 for r in quarters[1:])
    assert all(adds_up(*_in_out(r), gap=r["gap_kwh"]) for r in quarters)
    [day] = await _days(hm)
    assert day["gap_kwh"] == pytest.approx(sum(r["gap_kwh"] for r in quarters))
    assert view["todaySum"]["gap"] > 0
    past = [p for p in view["chart"] if p["past"]]
    assert past and all(abs(_up_down(p)[0] - _up_down(p)[1]) <= 6 for p in past)
    assert any(p["gap"] > 0 for p in past)
    # The line on the screen, and Check-up.
    gap_line = hm.languages.text("nl", "ui.energy.sum.gap_now", kw="2,7 kW")
    assert gap_line == "Er gaat 2,7 kW meer uit dan erin komt. Waarschijnlijk mist een meting."
    await house.clock.advance(16 * 60)
    hm._last_review = None
    await hm.tick()
    await hm.settled()
    card = next(c for c in tidy_view(hm)["broken"] if c["kind"] == "energy_missing")
    assert [m["what"] for m in card["energyMissing"]] == ["sum"]
    assert not card["heavy"] and card["open"] == "/config/energy"
    assert hm.energy is not None and not hm.energy.setup.controllable()  # nothing to steer
    await hm.stop()


def test_a_little_less_left_is_a_meter_that_ticked_later() -> None:
    """Meters that tick a moment apart are no missing measurement: within 5 % the house is 0
    without a gap; beyond it the gap stands apart."""
    small = balance(1000, 1030, 50)
    assert small.house == 0 and small.gap == 0
    big = balance(1000, 1300, 50)
    assert big.house == 0 and big.gap == 300 and big.out == 1300
    fine = balance(1000, 400, 50)
    assert fine.house == 600 and fine.into == fine.out == 1000


def test_a_total_and_its_parts_count_once() -> None:
    """Every meter of the sun counts – unless one is the total of the others: a plant's total
    with its two inverters, or two meters of one system that say the same."""
    assert solar_total([1800, 1200], ["a", "b"]) == (3000, [0, 1])
    assert solar_total([3000, 1800, 1200], ["s", "s", "s"]) == (3000, [0])
    assert solar_total([1500, 1490], ["s", "s"]) == (1500, [0])
    assert solar_total([1500, 1490], ["a", "b"]) == (2990, [0, 1])  # two systems: both
    assert solar_total([None, 700], ["a", "b"]) == (700, [1])


# -- the power in Home Assistant's energy settings, in every form it has (power_config) --------

POWER_DEVICES = {"p1": "Slimme meter", "net": "Netmeter", "pv": "Omvormer", "bat": "Thuisbatterij"}
W = "W"
POWER_SENSORS = [
    Sensor("sensor.p1_import", "p1", "Afname", "energy", "kWh", "100", "p1"),
    Sensor("sensor.p1_export", "p1", "Teruglevering", "energy", "kWh", "50", "p1"),
    Sensor("sensor.grid_net", "net", "Net", "power", W, "0", "net"),
    Sensor("sensor.grid_net_inverted", "net", "Net omgekeerd", "power", W, "0", "net"),
    Sensor("sensor.grid_in", "net", "Afname vermogen", "power", W, "0", "net"),
    Sensor("sensor.grid_out", "net", "Teruglevering vermogen", "power", W, "0", "net"),
    Sensor("sensor.pv_energy", "pv", "Opgewekt", "energy", "kWh", "900", "pv"),
    Sensor("sensor.pv_power", "pv", "Vermogen", "power", W, "0", "pv"),
    Sensor("sensor.bat_in", "bat", "Geladen", "energy", "kWh", "10", "bat"),
    Sensor("sensor.bat_out", "bat", "Ontladen", "energy", "kWh", "10", "bat"),
    Sensor("sensor.bat_soc", "bat", "Lading", "battery", "%", "50", "bat"),
    Sensor("sensor.bat_net", "bat", "Vermogen", "power", W, "0", "bat"),
    Sensor("sensor.bat_net_inverted", "bat", "Vermogen omgekeerd", "power", W, "0", "bat"),
    Sensor("sensor.bat_give", "bat", "Ontlaadvermogen", "power", W, "0", "bat"),
    Sensor("sensor.bat_charge", "bat", "Laadvermogen", "power", W, "0", "bat"),
    # Per direction, as the battery sees it; "van de zon" says sun, and is still no sun meter.
    Sensor("sensor.bat_from_grid", "bat", "Laden van het net", "power", W, "0", "bat"),
    Sensor("sensor.bat_from_solar", "bat", "Laden van de zon", "power", W, "0", "bat"),
    Sensor("sensor.bat_to_home", "bat", "Naar het huis", "power", W, "0", "bat"),
    Sensor("sensor.bat_to_grid", "bat", "Naar het net", "power", W, "0", "bat"),
    Sensor("sensor.bat_e_from_grid", "bat", "Geladen van het net", "energy", "kWh", "1", "bat"),
    Sensor("sensor.bat_e_from_solar", "bat", "Geladen van de zon", "energy", "kWh", "1", "bat"),
    Sensor("sensor.bat_e_to_home", "bat", "Ontladen naar huis", "energy", "kWh", "1", "bat"),
    Sensor("sensor.bat_e_to_grid", "bat", "Ontladen naar het net", "energy", "kWh", "1", "bat"),
]
GRID_FORMS: dict[str, dict[str, Any]] = {
    "standard": {"power_config": {"stat_rate": "sensor.grid_net"}},  # + from the grid
    "inverted": {"power_config": {"stat_rate_inverted": "sensor.grid_net_inverted"}},
    "two": {
        "power_config": {"stat_rate_from": "sensor.grid_in", "stat_rate_to": "sensor.grid_out"}
    },
}
BATTERY_FORMS: dict[str, dict[str, Any]] = {
    "standard": {"power_config": {"stat_rate": "sensor.bat_net"}},  # + to the house: giving
    "inverted": {"power_config": {"stat_rate_inverted": "sensor.bat_net_inverted"}},
    "two": {
        "power_config": {"stat_rate_from": "sensor.bat_give", "stat_rate_to": "sensor.bat_charge"}
    },
    "directions": {
        "power_config": {
            "stat_rate_from_grid": "sensor.bat_from_grid",
            "stat_rate_from_solar": "sensor.bat_from_solar",
            "stat_rate_to_home": "sensor.bat_to_home",
            "stat_rate_to_grid": "sensor.bat_to_grid",
        }
    },
}


def _power_prefs(grid: str, battery: str, legacy: bool) -> dict[str, Any]:
    if legacy:  # before Home Assistant kept one grid source per meter: lists per direction
        grid_source = {
            "type": "grid",
            "flow_from": [{"stat_energy_from": "sensor.p1_import"}],
            "flow_to": [{"stat_energy_to": "sensor.p1_export"}],
            "power": [GRID_FORMS[grid]],
        }
    else:
        grid_source = {
            "type": "grid",
            "stat_energy_from": "sensor.p1_import",
            "stat_energy_to": "sensor.p1_export",
            **GRID_FORMS[grid],
        }
    if battery == "directions":  # kWh per direction as well
        energy = {
            f"stat_energy_{d}": f"sensor.bat_e_{d}"
            for d in ("from_grid", "from_solar", "to_home", "to_grid")
        }
    else:
        energy = {"stat_energy_to": "sensor.bat_in", "stat_energy_from": "sensor.bat_out"}
    return {
        "energy_sources": [
            grid_source,
            {"type": "solar", "stat_energy_from": "sensor.pv_energy"},
            {"type": "battery", **energy, "stat_soc": "sensor.bat_soc", **BATTERY_FORMS[battery]},
        ]
    }


def _wire_power(house: House) -> None:
    net = lambda f: f["import"] - f["export"]  # noqa: E731
    charge = lambda f: f["from_grid"] + f["from_solar"]  # noqa: E731
    give = lambda f: f["to_home"] + f["to_grid"]  # noqa: E731
    house.powers = {
        "sensor.grid_net": net,
        "sensor.grid_net_inverted": lambda f: -net(f),
        "sensor.grid_in": lambda f: f["import"],
        "sensor.grid_out": lambda f: f["export"],
        "sensor.pv_power": lambda f: f["pv"],
        "sensor.bat_net": lambda f: give(f) - charge(f),
        "sensor.bat_net_inverted": lambda f: charge(f) - give(f),
        "sensor.bat_give": give,
        "sensor.bat_charge": charge,
        **{
            f"sensor.bat_{d}": (lambda f, d=d: f[d])
            for d in ("from_grid", "from_solar", "to_home", "to_grid")
        },
    }
    house.counters = {
        "sensor.p1_import": lambda f: f["import"],
        "sensor.p1_export": lambda f: f["export"],
        "sensor.pv_energy": lambda f: f["pv"],
        "sensor.bat_in": charge,
        "sensor.bat_out": give,
        **{
            f"sensor.bat_e_{d}": (lambda f, d=d: f[d])
            for d in ("from_grid", "from_solar", "to_home", "to_grid")
        },
    }
    for s in POWER_SENSORS:
        if s.kind == "energy":
            house.kwh[s.entity_id] = float(s.state)


@pytest.mark.parametrize(
    ("grid", "battery", "legacy"),
    [
        ("standard", "standard", False),
        ("inverted", "inverted", False),
        ("two", "two", False),
        ("two", "directions", True),
        ("standard", "directions", False),
    ],
)
async def test_every_form_of_power_in_the_energy_settings(
    tmp_path: Path, grid: str, battery: str, legacy: bool
) -> None:
    """Home Assistant's energy settings name a power for the grid and the battery in several
    forms (``power_config``): one sensor with + and −, one that counts the other way, two
    sensors (from and to), or – for a battery – one per direction, with kWh per direction too.
    HouseMind reads each as Home Assistant says it counts, before its own search, without
    learning a sign; a battery's "charged from the sun" is no sun of its own. Charging from
    the sun and giving in the evening: the sum adds up both ways."""
    house = await build(tmp_path, POWER_DEVICES, POWER_SENSORS, _power_prefs(grid, battery, legacy))
    hm = house.hm
    assert hm.energy is not None
    assert len(hm.energy.setup.solar_parts) == 1  # only the inverter
    _wire_power(house)
    still = {"from_grid": 0.0, "to_grid": 0.0}
    day = {"import": 0.0, "export": 600.0, "pv": 2400.0, "from_solar": 1200.0, "to_home": 0.0}
    await house.run({**still, **day}, minutes=30)
    view = await energy(hm, "nl", 3)
    assert view is not None
    live = view["live"]
    assert (live["solar"], live["grid"], live["batteries"][0]["watts"]) == (2400, -600, 1200)
    assert live["house"] == 600 and live["sum"] == {"in": 2400, "out": 2400, "gap": 0}
    evening = {"import": 900.0, "export": 0.0, "pv": 0.0, "from_solar": 0.0, "to_home": 500.0}
    await house.run({**still, **evening}, minutes=30)
    view = await energy(hm, "nl", 3)
    assert view is not None
    live = view["live"]
    assert (live["solar"], live["grid"], live["batteries"][0]["watts"]) == (0, 900, -500)
    assert live["house"] == 1400 and live["sum"] == {"in": 1400, "out": 1400, "gap": 0}
    for row in await _quarters(hm):
        assert row["gap_kwh"] == 0 and adds_up(*_in_out(row)), row
    assert sum(r["battery_in_kwh"] for r in await _quarters(hm)) > 0.3  # its own counters
    assert await hm.db.get_setting("energy_battery_signs") is None  # nothing to learn
    assert await hm.energy.missing(hm.world.states, house.clock.now()) == []  # type: ignore[union-attr]
    await hm.stop()
