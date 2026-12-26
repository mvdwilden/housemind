"""The energy setup of a house, found without any manual work (E8.1).

Home Assistant's energy settings say which meters exist (grid, solar, battery, gas, water and
devices). From there HouseMind looks at the *devices* of those meters for live power sensors and
for what can be controlled (the export limit). The home battery and the car are only read
(E8.4). What the energy settings name comes first – every battery, every charge point among the
devices, every meter of the sun (E8.22) –, then the power sensor of the same device, and only
then a name. Chargers, cars, heat pumps and appliances are recognised by their HA data, the
icon a person chose in HA and by words from the language files (``energy_words.*``), so a new
language adds words without code.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from housemind.brain.icons import from_ha
from housemind.core.model import Entity, HouseModel, State
from housemind.energy.money import price_unit
from housemind.energy.price_actions import PriceAction, price_sensor
from housemind.energy.prices import parse_series
from housemind.i18n.catalog import Languages
from housemind.knowledge.reading import forgiving, read_yaml
from housemind.knowledge.words import has_word as words_have

WORD_KEYS = (
    "home_battery",
    "car",
    "charger",
    "export_limit",
    "heat_pump",
    "remote_start",
    "appliance",
    "start",
    "not_start",
    "plug",
    "grid",
    "solar",
    "battery",
    "consumption",
    "legionella",
)


def energy_words(languages: Languages) -> dict[str, list[str]]:
    """All words for every energy role, from every language file."""
    words: dict[str, list[str]] = {key: [] for key in WORD_KEYS}
    for texts in languages.languages.values():
        for key in WORD_KEYS:
            raw = texts.get(f"energy_words.{key}")
            if raw:
                words[key].extend(w.strip().lower() for w in raw.split(",") if w.strip())
    return words


def _has_word(text: str, words: Iterable[str]) -> bool:
    """A word at the start of a word ("laadpaal" in "laadpaalstroom"); a short word only as a
    whole word, so "car" never matches "carbon monoxide" nor "zon" "zonwering"."""
    return words_have(text, words, whole_up_to=4)  # one rule (code QA 3, punt 4)


# One way to read a live power: one sensor, or the phases of one meter added up. A sensor that
# counts the other way starts with "-": two sensors of the energy settings, from and to, are
# ("sensor.from", "-sensor.to").
Reading = tuple[str, ...]

# Home Assistant's energy settings, per battery direction, from the battery's point of view: what
# it charged from the grid and the sun, and what it gave to the house and the grid – in kWh
# (``stat_energy_…``) and in W (``stat_rate_…`` in ``power_config``).
CHARGE_DIRECTIONS = ("from_grid", "from_solar")
GIVE_DIRECTIONS = ("to_home", "to_grid")


def entity_of(part: str) -> str:
    """The entity of a part of a reading, without the sign."""
    return part.removeprefix("-")


def power_reading(source: dict[str, Any], battery: bool = False) -> Reading | None:
    """The power the energy settings name for a source (E8.22), in HouseMind's direction:
    + is from the grid, + is the sun, + is a battery charging. Home Assistant's own rule is
    that + goes to the house; ``power_config`` says how the sensors are set up – one sensor,
    one that counts the other way (``stat_rate_inverted``), two sensors (``stat_rate_from``
    and ``stat_rate_to``) or, for a battery, a sensor per direction. It goes before
    ``stat_rate``, which Home Assistant then fills itself. What HA says counts: no sign is
    learned for it."""
    config = source.get("power_config")
    parts: list[tuple[str, int]] = []  # sensor, +1 when its + goes to the house
    if isinstance(config, dict):
        if config.get("stat_rate"):
            parts = [(str(config["stat_rate"]), 1)]
        elif config.get("stat_rate_inverted"):
            parts = [(str(config["stat_rate_inverted"]), -1)]
        elif config.get("stat_rate_from") and config.get("stat_rate_to"):
            parts = [(str(config["stat_rate_from"]), 1), (str(config["stat_rate_to"]), -1)]
        else:
            parts = [
                (str(config[f"stat_rate_{d}"]), 1 if d in GIVE_DIRECTIONS else -1)
                for d in (*CHARGE_DIRECTIONS, *GIVE_DIRECTIONS)
                if config.get(f"stat_rate_{d}")
            ]
    if not parts and source.get("stat_rate"):
        parts = [(str(source["stat_rate"]), 1)]
    if not parts:
        return None
    flip = -1 if battery else 1  # a battery: + is charging, away from the house
    return tuple(e if sign * flip > 0 else f"-{e}" for e, sign in parts)


@dataclass(slots=True)
class Appliance:
    """A device people prepare and HouseMind may start at the best moment (E3.4)."""

    name: str
    start: str  # button or switch that starts it
    ready: str  # binary_sensor: the device allows a remote start
    power: str | None = None


@dataclass(slots=True)
class SolarPart:
    """One meter of the sun – an inverter, or panels on the DC side of a battery system: its kWh
    counters in the energy settings (if any) and every way to read its power now, best first.
    Two parts are two meters and both count (E8.22); one device is always one part."""

    device_id: str | None = None
    energy: list[str] = field(default_factory=list)
    readings: list[Reading] = field(default_factory=list)
    entry: str | None = None  # the integration, to tell a total from its parts
    named: bool = False  # its counter is in Home Assistant's energy settings
    name: str = ""


@dataclass(slots=True)
class BatterySource:
    """One home battery as Home Assistant's energy settings name it (E8.22): kWh in and out – in
    total or per direction –, its power, already + for charging (``power_reading``), and how
    full it is (``stat_soc``)."""

    energy_in: list[str] = field(default_factory=list)
    energy_out: list[str] = field(default_factory=list)
    rate: Reading | None = None
    soc: str | None = None


@dataclass(slots=True)
class Charger:
    """A charge point, only read (E8.4): what it charged (kWh, from the energy settings), its
    power now, whether a car is plugged in, and how full the car is when a car's integration
    says so."""

    name: str
    device_id: str | None = None
    energy: list[str] = field(default_factory=list)
    powers: list[Reading] = field(default_factory=list)
    plugged: str | None = None
    car_soc: str | None = None
    named: bool = False  # in Home Assistant's energy settings (its devices)
    area_id: str | None = None
    sensors: list[str] = field(default_factory=list)  # what made it one, without a device

    @property
    def key(self) -> str:
        return self.device_id or (self.energy[0] if self.energy else self.name)


@dataclass(slots=True)
class EnergySetup:
    grid_import: list[str] = field(default_factory=list)  # energy meters (kWh)
    grid_export: list[str] = field(default_factory=list)
    price: str | None = None  # price entity per kWh (from the energy settings)
    fixed_price: float | None = None
    export_price: str | None = None
    fixed_export: float | None = None  # what a kWh given back earns, always the same
    solar_energy: list[str] = field(default_factory=list)
    solar_forecast_entries: list[str] = field(default_factory=list)
    battery_in: list[str] = field(default_factory=list)
    battery_out: list[str] = field(default_factory=list)
    gas: list[str] = field(default_factory=list)
    water: list[str] = field(default_factory=list)
    device_meters: list[str] = field(default_factory=list)
    grid_power: str | None = None  # W, positive = taking from the grid
    solar_power: str | None = None
    battery_soc: str | None = None
    battery_power: str | None = None  # W, positive = charging
    charger_power: str | None = None  # W, what the car charges with
    car_soc: str | None = None
    car_plugged: str | None = None
    export_limit: str | None = None  # number
    boilers: list[str] = field(default_factory=list)  # every water_heater
    # The boilers with a switch, choice or setting on their own device for the legionella
    # programme: those do it themselves (E8.12).
    boiler_legionella: set[str] = field(default_factory=set)
    heat_pumps: list[str] = field(default_factory=list)  # every climate that is a heat pump
    appliances: list[Appliance] = field(default_factory=list)
    users: list[str] = field(default_factory=list)  # power sensors of devices that use energy
    managed: list[str] = field(default_factory=list)  # "charger" / "battery": another system steers
    # Every home battery, each on its own (E8.17); the single fields above are the first one.
    batteries: list[Any] = field(default_factory=list)
    manager_entities: set[str] = field(default_factory=set)
    # Every way to read the grid, the sun and the home battery live, best first: the first
    # that has a value when it is read counts. The single fields above are the first of each.
    grid_readings: list[Reading] = field(default_factory=list)
    solar_readings: list[Reading] = field(default_factory=list)
    battery_readings: list[Reading] = field(default_factory=list)
    # Every meter of the sun, every home battery the energy settings name and every charge
    # point, each on its own (E8.21, E8.22).
    solar_parts: list[SolarPart] = field(default_factory=list)
    battery_sources: list[BatterySource] = field(default_factory=list)
    chargers: list[Charger] = field(default_factory=list)
    car_socs: list[str] = field(default_factory=list)

    def readings(self, part: str) -> list[Reading]:
        """The ways to read "grid", "solar" or "battery"; a setup made by hand with only the
        single field reads that one."""
        found, single = {
            "grid": (self.grid_readings, self.grid_power),
            "solar": (self.solar_readings, self.solar_power),
            "battery": (self.battery_readings, self.battery_power),
        }[part]
        return found or ([(single,)] if single else [])

    @property
    def has_any(self) -> bool:
        return bool(self.grid_import or self.grid_power or self.solar_energy or self.price)

    def controllable(self) -> list[str]:
        """What the energy plan may steer (each still through the safety gate)."""
        found = [self.export_limit] if self.export_limit else []
        found += self.boilers + self.heat_pumps
        return found + [a.start for a in self.appliances]

    def summary(self) -> dict[str, Any]:
        return {
            "grid": bool(self.grid_import or self.grid_power),
            "solar": bool(self.solar_energy or self.solar_power),
            "battery": bool(self.battery_soc or self.battery_in),
            "car": bool(self.chargers or self.car_plugged or self.charger_power or self.car_soc),
            "boiler": bool(self.boilers),
            "heatPump": bool(self.heat_pumps),
            "prices": bool(self.price or self.fixed_price),
            "appliances": len(self.appliances),
            "managedCharger": "charger" in self.managed,
            "managedBattery": "battery" in self.managed,
        }


def _flows(source: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = source.get(key)
    return [f for f in value if isinstance(f, dict)] if isinstance(value, list) else []


def _siblings(model: HouseModel, entity_ids: Iterable[str]) -> list[Entity]:
    devices = {
        model.entities[e].device_id
        for e in entity_ids
        if e in model.entities and model.entities[e].device_id
    }
    return [e for e in model.entities.values() if e.device_id in devices]


def _is_car(model: HouseModel, entity: Entity) -> bool:
    """A car's battery is never on a smoke, CO, gas or leak detector: such a detector never
    becomes "the car", so its low battery is always reported. Short words match whole words
    only; this is the second safeguard."""
    if entity.device_id is None:
        return True  # a sensor made in HA (a car's app as a template): its name decides
    return not any(
        e.domain == "binary_sensor" and e.device_class in SAFETY
        for e in model.on_device(entity.device_id)
    )


SAFETY = frozenset({"smoke", "carbon_monoxide", "gas", "moisture"})


def _label(model: HouseModel, entity: Entity) -> str:
    return model.words_of(entity)


def _power(entities: Iterable[Entity]) -> str | None:
    for entity in entities:
        if entity.domain == "sensor" and entity.device_class == "power":
            return entity.entity_id
    return None


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _own(model: HouseModel, entity: Entity) -> str:
    """What a sensor says it is itself, without its room's and its device's name:
    "solaredge_grid_power" on the device "solaredge" says "grid_power", so a brand in a device
    name decides nothing, and "Utility room solar power" says "solar power" – a room's name
    ("utility") never makes the sun the grid."""
    object_id = entity.entity_id.split(".", 1)[1]
    name = entity.name
    area = model.area_of(entity.entity_id)
    if area is not None and area.name:
        slug = _slug(area.name)
        if slug and object_id.startswith(f"{slug}_"):
            object_id = object_id[len(slug) + 1 :]
        if name.lower().startswith(f"{area.name.lower()} "):
            name = name[len(area.name) + 1 :]
    device = model.devices.get(entity.device_id or "")
    if device is not None and device.name:
        slug = _slug(device.name)
        if slug and object_id.startswith(f"{slug}_"):
            object_id = object_id[len(slug) + 1 :]
        if name.lower().startswith(f"{device.name.lower()} "):
            name = name[len(device.name) + 1 :]
    return f"{object_id} {name}"


# The words that say what a power sensor measures, per part.
_SAYS = {
    "grid": ("grid",),
    "solar": ("solar",),
    "battery": ("home_battery", "battery"),
    "car": ("charger", "car"),
    "consumption": ("consumption",),
    "limit": ("export_limit",),
}
# What a power sensor of each part may never also say it is.
_NOT = {
    "grid": ("solar", "battery", "car", "limit"),
    "solar": ("grid", "battery", "car", "consumption"),
    "battery": ("grid", "solar", "car", "consumption"),
    "car": ("grid", "solar", "battery", "limit"),
}


def _says(text: str, words: dict[str, list[str]], part: str) -> bool:
    return any(_has_word(text, words[key]) for key in _SAYS[part])


def _readings(
    model: HouseModel,
    entities: Iterable[Entity],
    words: dict[str, list[str]],
    part: str,
    other: tuple[str, ...],
    said_only: bool = False,
) -> list[Reading]:
    """Every way to read one live power from these sensors, best first. A sensor whose own
    name says it is this part goes first, then one whose device's name says so, then one that
    says nothing; one total goes before the phases (or strings) of a meter added up. A sensor
    whose own name says it is something else never counts: the grid's power on the solar
    panels' device is not the sun. Which one has a value is asked each time it is read, so one
    that is "unknown" or offline gives way to the next."""
    ranked: list[tuple[int, int, Reading]] = []
    phases: dict[tuple[int, str | None, str], list[str]] = {}
    for entity in entities:
        if entity.domain != "sensor" or entity.device_class != "power" or entity.disabled:
            continue
        if entity.entity_category == "config":
            continue  # a setting (a limit), never a measurement
        own = _own(model, entity)
        if any(_says(own, words, o) for o in other):
            continue
        device = model.devices.get(entity.device_id or "")
        rank = (
            0
            if _says(own, words, part)
            else 1
            if device is not None and _says(device.name, words, part)
            else 2
        )
        if said_only and rank == 2:
            continue
        own = own.lower().replace("_", " ")
        if _PART.search(own):  # a phase or a string of panels: added up without a total
            phases.setdefault((rank, entity.device_id, _PART.sub("", own)), []).append(
                entity.entity_id
            )
        else:
            ranked.append((0, rank, (entity.entity_id,)))
    ranked += [(1, key[0], tuple(ids)) for key, ids in phases.items()]
    return [reading for _, _, reading in sorted(ranked, key=lambda r: r[:2])]


def _first(readings: list[Reading]) -> str | None:
    return entity_of(readings[0][0]) if readings else None


def battery_powers(
    model: HouseModel, entities: Iterable[Entity], words: dict[str, list[str]]
) -> list[str]:
    """The power sensors of a battery's own device: the ones that say "battery" (by their own
    name or the device's), else any that says nothing – never the sun's power of an inverter
    the battery is part of."""
    said = _readings(model, entities, words, "battery", _NOT["battery"], said_only=True)
    found = said or _readings(model, entities, words, "battery", _NOT["battery"])
    return [r[0] for r in found if len(r) == 1]


def find_price_series(states: dict[str, State], currency: str | None = None) -> str | None:
    """A sensor with a price per kWh (or MWh) and today's and tomorrow's prices in its
    attributes – whatever integration made it, also when it is not in the energy settings, and
    in whatever money the house pays (audit P3-05). One in the house's own currency goes first,
    then the one that looks furthest ahead; everything else that has a price (costs today, a
    session price, a tariff without a series) is ignored."""
    best: tuple[int, datetime, int, str] | None = None
    for entity_id, state in states.items():
        if not entity_id.startswith("sensor."):
            continue
        own = price_unit(state.attributes.get("unit_of_measurement"), currency)
        if not own:
            continue
        slots = parse_series(state, currency=currency)
        if len(slots) < 12:
            continue  # not a series of hours or quarters
        key = (own, slots[-1].end, len(slots), entity_id)
        if best is None or key[:3] > best[:3]:
            best = key
    return best[3] if best else None


@forgiving
def load_managers(directories: Iterable[Path]) -> set[str]:
    """Integration names of energy managers from the knowledge layers (E3.53)."""
    found: set[str] = set()
    for directory in directories:
        path = directory / "managers.yaml"
        if path.exists():
            raw = read_yaml(path)
            found |= {str(p).lower() for p in raw.get("platforms") or []}
    return found


def detect(
    model: HouseModel,
    states: dict[str, State],
    prefs: dict[str, Any],
    words: dict[str, list[str]],
    managers: set[str] | None = None,
    currency: str | None = None,
    price_actions: dict[str, PriceAction] | None = None,
) -> EnergySetup:
    setup = EnergySetup()
    solar_sources: list[dict[str, Any]] = []
    grid_rates: list[Reading] = []  # the grid's power from the energy settings, per source
    # Another system that steers energy devices itself (E3.53): its own controls are never
    # used, and what it steers is only watched.
    managed = {
        e.entity_id
        for e in model.entities.values()
        if (e.platform or "").lower() in (managers or set())
        or (
            model.devices.get(e.device_id or "")
            and (model.devices[e.device_id or ""].integration or "").lower() in (managers or set())
        )
    }
    setup.manager_entities = managed
    managed_devices = {
        model.entities[e].device_id or "" for e in managed if model.entities[e].device_id
    }
    labels = [_label(model, model.entities[e]) for e in managed]
    if any(_has_word(label, words["charger"]) for label in labels):
        setup.managed.append("charger")
    if any(_has_word(label, words["home_battery"]) for label in labels):
        setup.managed.append("battery")
    model = HouseModel(
        floors=model.floors,
        areas=model.areas,
        devices=model.devices,
        entities={k: v for k, v in model.entities.items() if k not in managed},
    )
    for source in prefs.get("energy_sources") or []:
        if not isinstance(source, dict):
            continue
        kind = source.get("type")
        if kind == "grid":
            # Home Assistant keeps one grid source per meter now (stat_energy_from and _to,
            # their prices, their power); older ones a list of meters per direction.
            if source.get("stat_energy_from"):
                setup.grid_import.append(str(source["stat_energy_from"]))
            if source.get("stat_energy_to"):
                setup.grid_export.append(str(source["stat_energy_to"]))
            if source.get("entity_energy_price") and not setup.price:
                setup.price = str(source["entity_energy_price"])
            if isinstance(source.get("number_energy_price"), int | float):
                setup.fixed_price = float(source["number_energy_price"])
            if source.get("entity_energy_price_export") and not setup.export_price:
                setup.export_price = str(source["entity_energy_price_export"])
            if isinstance(source.get("number_energy_price_export"), int | float):
                setup.fixed_export = float(source["number_energy_price_export"])
            for flow in [*_flows(source, "power"), source]:
                if (reading := power_reading(flow)) is not None:
                    grid_rates.append(reading)
            for flow in _flows(source, "flow_from"):
                if flow.get("stat_energy_from"):
                    setup.grid_import.append(str(flow["stat_energy_from"]))
                if flow.get("entity_energy_price") and not setup.price:
                    setup.price = str(flow["entity_energy_price"])
                if isinstance(flow.get("number_energy_price"), int | float):
                    setup.fixed_price = float(flow["number_energy_price"])
            for flow in _flows(source, "flow_to"):
                if flow.get("stat_energy_to"):
                    setup.grid_export.append(str(flow["stat_energy_to"]))
                if flow.get("entity_energy_price"):
                    setup.export_price = str(flow["entity_energy_price"])
                if isinstance(flow.get("number_energy_price"), int | float):
                    setup.fixed_export = float(flow["number_energy_price"])
        elif kind == "solar":
            if source.get("stat_energy_from"):
                setup.solar_energy.append(str(source["stat_energy_from"]))
            setup.solar_forecast_entries += [
                str(e) for e in source.get("config_entry_solar_forecast") or []
            ]
            solar_sources.append(source)
        elif kind == "battery":
            found = BatterySource(
                rate=power_reading(source, battery=True),
                soc=str(source["stat_soc"]) if source.get("stat_soc") else None,
            )
            # In total, or per direction: charged from the grid and the sun, given to the house
            # and the grid.
            charged = [source.get("stat_energy_to")]
            charged += [source.get(f"stat_energy_{d}") for d in CHARGE_DIRECTIONS]
            given = [source.get("stat_energy_from")]
            given += [source.get(f"stat_energy_{d}") for d in GIVE_DIRECTIONS]
            found.energy_in = [str(e) for e in charged if e]
            found.energy_out = [str(e) for e in given if e]
            setup.battery_in += found.energy_in
            setup.battery_out += found.energy_out
            if found.energy_in or found.energy_out or found.rate:
                setup.battery_sources.append(found)
        elif kind == "gas" and source.get("stat_energy_from"):
            setup.gas.append(str(source["stat_energy_from"]))
        elif kind == "water" and source.get("stat_energy_from"):
            setup.water.append(str(source["stat_energy_from"]))
    consumers: list[dict[str, Any]] = []
    for device in prefs.get("device_consumption") or []:
        if isinstance(device, dict) and device.get("stat_consumption"):
            setup.device_meters.append(str(device["stat_consumption"]))
            consumers.append(device)

    # No price in HA's energy settings: look for a price series that is already in HA (E8.1).
    if not setup.price and setup.fixed_price is None:
        setup.price = find_price_series(states, currency) or price_sensor(
            model, states, price_actions or {}, currency
        )

    # Live power: what the energy settings name and the sensors on the meters' devices; only
    # without those, any sensor whose own name says it is the grid or the sun (never a
    # forecast's device that happens to say "solar" next to a real meter).
    sensors = list(model.entities.values())

    def live(
        part: str, first: Reading | None, meters: list[str], other: tuple[str, ...]
    ) -> list[Reading]:
        readings: list[Reading] = [first] if first else []
        readings += _readings(model, _siblings(model, meters), words, part, other)
        if not readings:
            readings = _readings(model, sensors, words, part, other, said_only=True)
        return list(dict.fromkeys(readings))

    # Every grid source with a power counts: one connection's power, or two connections added.
    grid_rate = tuple(e for r in grid_rates for e in r) or None
    setup.grid_readings = live("grid", grid_rate, setup.grid_import, _NOT["grid"])
    # The powers the energy settings name for the grid and the batteries are never a sun of their
    # own – not even a battery's "charged from the sun".
    named = {entity_of(e) for r in grid_rates for e in r}
    named |= {entity_of(e) for b in setup.battery_sources for e in b.rate or ()}
    setup.solar_parts = _solar_parts(model, solar_sources, setup, words, named)
    if not setup.solar_parts:
        sun = live("solar", None, setup.solar_energy, _NOT["solar"])
        if sun:
            setup.solar_parts = [SolarPart(readings=sun)]
    setup.solar_readings = setup.solar_parts[0].readings if setup.solar_parts else []
    setup.grid_power = _first(setup.grid_readings)
    setup.solar_power = _first(setup.solar_readings)

    # The home battery: its device from the energy settings, else by words.
    battery = _siblings(model, setup.battery_in + setup.battery_out)
    if not battery:
        battery = [
            e
            for e in model.entities.values()
            if _has_word(_label(model, e), words["home_battery"])
            and not _has_word(_label(model, e), words["car"])
        ]
    for entity in battery:
        if entity.domain == "sensor" and entity.device_class == "battery" and not setup.battery_soc:
            setup.battery_soc = entity.entity_id
    setup.battery_readings = [(setup.battery_power,)] if setup.battery_power else []
    setup.battery_readings += [(e,) for e in battery_powers(model, battery, words)]
    setup.battery_readings = list(dict.fromkeys(setup.battery_readings))
    setup.battery_power = _first(setup.battery_readings)

    # Charger and car, only read (E8.4). Never a setting or a hidden entity, such as the
    # cable lock or the LED.
    by_name: dict[str, list[Entity]] = {}
    for entity in model.entities.values():
        if entity.entity_category or entity.hidden or entity.disabled:
            continue
        label = _label(model, entity)
        if _has_word(label, words["charger"]):
            if entity.domain == "sensor" and entity.device_class == "power":
                by_name.setdefault(entity.device_id or entity.entity_id, []).append(entity)
            elif entity.domain == "binary_sensor" and (
                entity.device_class == "plug" or _has_word(label, words["plug"])
            ):
                setup.car_plugged = setup.car_plugged or entity.entity_id
        if (
            entity.domain == "sensor"
            and entity.device_class == "battery"
            and _has_word(label, words["car"])
            and _is_car(model, entity)
        ):
            setup.car_socs.append(entity.entity_id)
            setup.car_soc = setup.car_soc or entity.entity_id
        if entity.domain == "number" and _has_word(label, words["export_limit"]):
            setup.export_limit = setup.export_limit or entity.entity_id
        if entity.domain == "water_heater":
            setup.boilers.append(entity.entity_id)
        if entity.domain == "climate" and _has_word(label, words["heat_pump"]):
            setup.heat_pumps.append(entity.entity_id)

    # Appliances that may be started remotely (E3.4): only a washing machine, dryer or
    # dishwasher – never a cooking appliance – and only with a control that really starts it
    # (never pause, stop or resume). One per device.
    seen: set[str] = set()
    for ready in model.entities.values():
        if (
            ready.domain != "binary_sensor"
            or not ready.device_id
            or ready.device_id in seen
            or not _has_word(_label(model, ready), words["remote_start"])
            or not _has_word(_label(model, ready), words["appliance"])
        ):
            continue
        siblings = [e for e in _siblings(model, [ready.entity_id]) if e is not ready]
        start = next((e for e in siblings if _starts(e, words)), None)
        if start is not None:
            seen.add(ready.device_id)
            device = model.devices.get(ready.device_id)
            setup.appliances.append(
                Appliance(
                    name=device.name if device else start.name,
                    start=start.entity_id,
                    ready=ready.entity_id,
                    power=_power(siblings),
                )
            )

    setup.boiler_legionella = {
        boiler
        for boiler in setup.boilers
        if any(
            e.domain in ("switch", "select", "number", "binary_sensor", "sensor")
            and _has_word(_label(model, e), words["legionella"])
            for e in _siblings(model, [boiler])
        )
    }

    setup.chargers = _chargers(model, consumers, by_name, setup, words)
    setup.charger_power = next(
        (r[0] for c in setup.chargers for r in c.powers if len(r) == 1), None
    )
    setup.users = _users(model, setup, managed_devices, words["appliance"])
    return setup


def _device_of(model: HouseModel, entity_ids: Iterable[str | None]) -> str | None:
    for entity_id in entity_ids:
        entity = model.entities.get(entity_id or "")
        if entity is not None and entity.device_id:
            return entity.device_id
    return None


def _system(model: HouseModel, setup: EnergySetup) -> set[str]:
    """The devices of the energy system: those of the grid's, the sun's and the batteries'
    meters in the energy settings, and of the power and charge HouseMind reads for them – an
    inverter's own "charger", which charges the home battery, lives there (E8.22)."""
    meters = [*setup.grid_import, *setup.grid_export, *setup.solar_energy]
    meters += [*setup.battery_in, *setup.battery_out]
    meters += [entity_of(e) for b in setup.battery_sources for e in b.rate or ()]
    readings = [*setup.grid_readings, *setup.solar_readings, *setup.battery_readings]
    readings += [r for part in setup.solar_parts for r in part.readings]
    meters += [entity_of(e) for reading in readings for e in reading]
    meters += [e for e in (setup.battery_soc, setup.grid_power, setup.solar_power) if e]
    found = {model.entities[e].device_id for e in meters if e in model.entities}
    return {d for d in found if d}


SYSTEM_DEVICES = 8  # an energy system's integration has at most this many devices


def _solar_parts(
    model: HouseModel,
    sources: list[dict[str, Any]],
    setup: EnergySetup,
    words: dict[str, list[str]],
    named: set[str],
) -> list[SolarPart]:
    """Every meter of the sun (E8.22): one part per device the energy settings name, with its
    counters and its power; then the power of panels elsewhere in the energy system – on the DC
    side of a battery system – that the settings do not name. Never a forecast's own sensors,
    and never a second part on a device that already has one."""
    parts: dict[str, SolarPart] = {}
    for source in sources:
        energy = str(source.get("stat_energy_from") or "") or None
        rate = power_reading(source)
        first = energy or (entity_of(rate[0]) if rate else None)
        device = _device_of(model, [first])
        key = device or first or ""
        if not key:
            continue
        part = parts.setdefault(
            key, SolarPart(device_id=device, named=True, name=model.device_name(first or ""))
        )
        if energy:
            part.energy.append(energy)
        if rate:
            part.readings.append(rate)
        entity = model.entities.get(first or "")
        part.entry = part.entry or (entity.config_entry_id if entity else None)
    for part in parts.values():
        if len(part.readings) > 1:  # two strings of one inverter, each with its power: added up
            part.readings = [tuple(e for r in part.readings for e in r)]
        if part.device_id is not None:
            siblings = list(model.on_device(part.device_id))
            part.readings += _readings(model, siblings, words, "solar", _NOT["solar"])
        part.readings = list(dict.fromkeys(part.readings))
    if not parts:
        return []
    forecasts = set(setup.solar_forecast_entries)
    system = _system(model, setup)
    # The integrations of the meters – never one that holds many devices (a hub such as MQTT):
    # that is no energy system of its own.
    devices_of: dict[str, set[str]] = {}
    for entity in model.entities.values():
        if entity.config_entry_id and entity.device_id:
            devices_of.setdefault(entity.config_entry_id, set()).add(entity.device_id)
    entries = {
        entry
        for e in [*setup.grid_import, *setup.solar_energy, *setup.battery_in, *setup.battery_out]
        if e in model.entities
        and (entry := model.entities[e].config_entry_id)
        and len(devices_of.get(entry, ())) <= SYSTEM_DEVICES
    }
    used = {p.device_id for p in parts.values() if p.device_id}
    # A home battery's own device is no sun meter ("charging from the sun" is the battery's), unless
    # the device itself is an inverter with a battery.
    for battery in setup.battery_sources:
        ids = [*battery.energy_in, *battery.energy_out]
        ids += [entity_of(e) for e in battery.rate or ()]
        device = _device_of(model, ids)
        owner = model.devices.get(device or "")
        if device and not (owner is not None and _says(owner.name, words, "solar")):
            used.add(device)
    others: dict[str, list[Entity]] = {}
    for entity in model.entities.values():
        if (
            entity.device_id is None
            or entity.entity_id in named
            or entity.device_id in used
            or entity.config_entry_id in forecasts
            or not (entity.device_id in system or entity.config_entry_id in entries)
        ):
            continue
        others.setdefault(entity.device_id, []).append(entity)
    out = list(parts.values())
    for device_id, entities in others.items():
        found = _readings(model, entities, words, "solar", _NOT["solar"], said_only=True)
        if found:
            entry = next((e.config_entry_id for e in entities if e.config_entry_id), None)
            out.append(SolarPart(device_id=device_id, readings=found, entry=entry))
    return out


def charges(
    model: HouseModel, entity: Entity | None, text: str, words: dict[str, list[str]]
) -> bool:
    """Whether a device in the energy settings is a charge point or a car: the icon a person
    chose in Home Assistant says so, or its name does in any language (laadpaal, wallbox,
    EV charger, charge point …). A detector's battery is never "the car"."""
    if entity is not None:
        icons = {from_ha(e.icon) for e in model.on_device(entity.device_id or "")}
        if from_ha(entity.icon) in ("charger", "car") or icons & {"charger", "car"}:
            return True
    if _has_word(text, words["charger"]):
        return True
    return _has_word(text, words["car"]) and (entity is None or _is_car(model, entity))


def _chargers(
    model: HouseModel,
    consumers: list[dict[str, Any]],
    by_name: dict[str, list[Entity]],
    setup: EnergySetup,
    words: dict[str, list[str]],
) -> list[Charger]:
    """Every charge point (E8.22): first the devices of the energy settings that are one, with
    what they charged in kWh; then their power, from the settings or the same device; only then
    a device whose name says it is one. A device of the energy system itself – the battery
    system's own "charger" – counts only when its name also says car."""
    found: list[Charger] = []
    meters = {str(c["stat_consumption"]) for c in consumers}
    for item in consumers:
        meter = str(item["stat_consumption"])
        if str(item.get("included_in_stat") or "") in meters:
            continue  # part of another device in the settings: counted there
        entity = model.entities.get(meter)
        text = f"{item.get('name') or ''} {_label(model, entity) if entity else meter}"
        if not charges(model, entity, text, words):
            continue
        device = entity.device_id if entity is not None else None
        name = str(item.get("name") or "") or (
            model.device_name(meter) if entity is not None else meter
        )
        charger = next((c for c in found if device and c.device_id == device), None)
        if charger is None:
            charger = Charger(name, device, named=True)
            found.append(charger)
        charger.energy.append(meter)
        if (rate := power_reading(item)) is not None:
            charger.powers.append(rate)
    if found:
        # The energy settings name the charge points: Home Assistant is the source (E8.22), so
        # no other device becomes "the car" by its name.
        by_name = {}
    system = _system(model, setup)
    for device_id, entities in by_name.items():
        if any(c.device_id == device_id for c in found):
            continue
        if device_id in system and not any(
            _has_word(_label(model, e), words["car"]) for e in entities
        ):
            continue  # a battery system's own charger, not the car's
        owner = model.devices.get(device_id)
        found.append(
            Charger(
                owner.name if owner else entities[0].name,
                device_id if owner else None,
                sensors=[e.entity_id for e in entities],
            )
        )
    for charger in found:
        own = list(model.on_device(charger.device_id)) if charger.device_id else []
        if charger.device_id is None:
            own = [
                model.entities[e] for e in charger.energy + charger.sensors if e in model.entities
            ]
        charger.powers += _readings(model, own, words, "car", _NOT["car"])
        charger.powers = list(dict.fromkeys(charger.powers))
        charger.plugged = next(
            (
                e.entity_id
                for e in own
                if e.domain == "binary_sensor"
                and not (e.entity_category or e.hidden or e.disabled)
                and (e.device_class == "plug" or _has_word(_label(model, e), words["plug"]))
            ),
            None,
        )
        area = model.area_of(own[0].entity_id) if own else None
        charger.area_id = area.id if area is not None else None
    # How full the car is (from a car's integration): with one charge point that car; with more,
    # the car in the same room.
    for charger in found:
        socs = list(setup.car_socs)
        if len(found) > 1:
            socs = [
                e for e in socs if (a := model.area_of(e)) is not None and a.id == charger.area_id
            ]
        charger.car_soc = socs[0] if socs else None
    return found


def _starts(entity: Entity, words: dict[str, list[str]]) -> bool:
    """A button or switch whose own name says it starts the program."""
    if entity.domain not in ("button", "switch"):
        return False
    own = f"{entity.entity_id.split('.', 1)[1]} {entity.name}"
    return _has_word(own, words["start"]) and not _has_word(
        own, words["not_start"] + words["remote_start"]
    )


# Domains of devices that use energy themselves: a plug, a lamp, a heater, a fan.
CONSUMER_DOMAINS = frozenset(
    {"switch", "light", "fan", "climate", "water_heater", "humidifier", "vacuum", "media_player"}
)
_PHASE = re.compile(r"(?<![a-z0-9])l[1-3](?![0-9])")
# A part of one meter: a phase, or one string of panels of an inverter (PV1, MPPT 2, string 3).
_PART = re.compile(r"(?<![a-z0-9])(?:l[1-3]|pv ?[1-9]|mppt ?[1-9]|string ?[1-9])(?![0-9])")


def _users(
    model: HouseModel, setup: EnergySetup, managed_devices: set[str], appliance: list[str]
) -> list[str]:
    """One power sensor per device that uses energy – not the meters of the energy system."""
    system = managed_devices | {
        model.entities[e].device_id or ""
        for e in (
            setup.grid_power,
            setup.solar_power,
            setup.battery_power,
            setup.battery_soc,
            setup.export_limit,
        )
        if e and e in model.entities
    }
    per_device: dict[str, list[Entity]] = {}
    for entity in model.entities.values():
        if entity.device_id and entity.device_id not in system:
            per_device.setdefault(entity.device_id, []).append(entity)
    found: list[str] = []
    for device_id, entities in per_device.items():
        device = model.devices.get(device_id)
        if not any(e.domain in CONSUMER_DOMAINS for e in entities) and not (
            device and _has_word(device.name, appliance)
        ):
            continue
        power = [
            e
            for e in entities
            if e.domain == "sensor"
            and e.device_class == "power"
            and not _PHASE.search(f"{e.entity_id} {e.name}".lower().replace("_", " "))
        ]
        if power:
            found.append(power[0].entity_id)
    return found
