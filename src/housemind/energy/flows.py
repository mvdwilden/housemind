"""One sum for Energie, everywhere (E8.21): what comes in is what goes out.

In: the sun, what comes from the grid, what the home batteries give. Out: the house, every car
that charges, what goes into the batteries, what goes to the grid. The house is the rest – now,
per quarter, per day and in the chart – so the sum always adds up. When more would go out than
comes in, by more than a little, a measurement is missing: then HouseMind does not round it
away in silence. The house is 0 and the difference stands apart, so the screen can say so in
one line and Check-up can say what is missing.

Only read (E8.4): nothing here steers a battery or a car.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from housemind.core.model import State
from housemind.energy.battery import Battery, Signs, empty, watts
from housemind.energy.meter import Rates, live, power
from housemind.energy.setup import Charger, EnergySetup

SHARE = 0.05  # more out than in by more than this share: a measurement is missing (E8.21)
FLOOR_W = 50.0  # … and by more than this much: a meter that just ticked is no missing one
FLOOR_QUARTER_KWH = 0.01
FLOOR_DAY_KWH = 0.1


@dataclass(frozen=True, slots=True)
class Balance:
    """In and out, the house as the rest, and what went out without coming in (``gap``)."""

    into: float
    out: float
    house: float
    gap: float = 0.0


def balance(into: float, known_out: float, floor: float) -> Balance:
    """The house is what is left. Less than nothing left, by more than ``SHARE`` (and the
    floor): that is the gap, never rounded away; a little less is a meter that ticked a moment
    later, and the house is 0."""
    rest = into - known_out
    if rest >= 0:
        return Balance(into, into, rest)
    short = -rest
    gap = short if short > max(SHARE * max(into, known_out), floor) else 0.0
    return Balance(into, known_out, 0.0, gap)


def solar_total(
    values: list[float | None], entries: list[str | None]
) -> tuple[float | None, list[int]]:
    """The sun of every meter added up (E8.22), and which meters counted. Unless one is the
    total of the others: then only that one – a plant's total with its inverters, or two
    meters of one system that say the same."""
    known = [(i, v) for i, v in enumerate(values) if v is not None]
    if not known:
        return None, []
    if len(known) > 1:
        top, most = max(known, key=lambda k: k[1])
        rest = sum(v for i, v in known if i != top)
        same_system = len({entries[i] for i, _ in known}) == 1 and entries[top] is not None
        if (
            most > 200
            and abs(most - rest) <= SHARE * most + FLOOR_W
            and (len(known) > 2 or same_system)
        ):
            return most, [top]
    return sum(v for _, v in known), [i for i, _ in known]


@dataclass(slots=True)
class Flow:
    """One box of the flow: its power now, and whether that is roughly, from a kWh counter
    over the last minutes."""

    watts: float | None
    about: bool = False


@dataclass(slots=True)
class Now:
    """Everything that flows now, each battery and each charge point on its own."""

    solar: Flow
    grid: Flow  # + from the grid, − to it
    batteries: list[tuple[Battery, Flow]] = field(default_factory=list)  # + charging
    chargers: list[tuple[Charger, Flow]] = field(default_factory=list)
    solar_parts: list[float | None] = field(default_factory=list)
    sensors: dict[str, tuple[str, float]] = field(default_factory=dict)  # battery: sensor, raw W

    @property
    def battery_w(self) -> float | None:
        known = [f.watts for _, f in self.batteries if f.watts is not None]
        return sum(known) if known else None

    @property
    def car_w(self) -> float | None:
        known = [f.watts for _, f in self.chargers if f.watts is not None]
        return sum(known) if known else None

    def sum(self) -> Balance | None:
        """The sum now; without the grid nobody knows what the house uses."""
        if self.grid.watts is None:
            return None
        grid = self.grid.watts
        batteries = [f.watts or 0.0 for _, f in self.batteries]
        into = (self.solar.watts or 0.0) + max(grid, 0.0) + sum(max(-b, 0.0) for b in batteries)
        out = max(-grid, 0.0) + sum(max(b, 0.0) for b in batteries)
        out += sum(max(f.watts or 0.0, 0.0) for _, f in self.chargers)
        return balance(into, out, FLOOR_W)


def read_now(
    setup: EnergySetup,
    states: dict[str, State],
    signs: Signs | None = None,
    rates: Rates | None = None,
) -> Now:
    """What flows now. A power sensor first; without one the kWh counter over the last minutes,
    roughly (``about``)."""

    def counted(*parts: list[str]) -> float | None:
        if rates is None:
            return None
        found = [rates.watts(ids) if ids else 0.0 for ids in parts]
        if not any(ids for ids in parts) or any(v is None for v in found):
            return None
        return found[0] if len(found) == 1 else (found[0] or 0.0) - (found[1] or 0.0)

    grid = Flow(live(states, setup.readings("grid")))
    if grid.watts is None and (setup.grid_import or setup.grid_export):
        about = counted(setup.grid_import, setup.grid_export)
        grid = Flow(about, about is not None)
    parts: list[float | None] = []
    rough = False
    for part in setup.solar_parts:
        value = live(states, part.readings)
        if value is None and part.energy:
            value = counted(part.energy)
            rough = rough or value is not None
        parts.append(value)
    if setup.solar_parts:
        total, used = solar_total(parts, [p.entry for p in setup.solar_parts])
        solar = Flow(total, rough and total is not None)
        parts = [v if i in used else None for i, v in enumerate(parts)]
    else:  # a setup made by hand, with one power only
        solar = Flow(live(states, setup.readings("solar")))
    now = Now(solar, grid, solar_parts=parts)
    batteries = [b for b in setup.batteries if not empty(b, states)]
    if not setup.batteries and setup.battery_readings:
        batteries = [
            Battery("", soc=setup.battery_soc, powers=[r[0] for r in setup.battery_readings])
        ]
    for battery in batteries:
        value, sensor = watts(battery, states, signs)
        flow = Flow(value)
        if sensor is not None:  # a sensor whose sign is learned, not one HA names
            now.sensors[battery.key] = (sensor, power(states, sensor) or 0.0)
        if value is None and (battery.energy_in or battery.energy_out):
            about = counted(battery.energy_in, battery.energy_out)
            flow = Flow(about, about is not None)
        now.batteries.append((battery, flow))
    chargers = list(setup.chargers)
    if not chargers and setup.charger_power:
        chargers = [Charger("", powers=[(setup.charger_power,)])]
    for charger in chargers:
        flow = Flow(live(states, charger.powers))
        if flow.watts is None and charger.energy:
            about = counted(charger.energy)
            flow = Flow(about, about is not None)
        now.chargers.append((charger, flow))
    return now
