"""The energy meter: what the house took, gave back, made and paid per quarter and per day.

Counters come from the meters in HA's energy settings (kWh, always increasing): the grid, every
meter of the sun, every home battery and every charge point. Without a counter the live power
is integrated. The house is the rest, and a quarter or a day where more went out than came in
keeps that difference apart (E8.21). The cost uses the quarter's price, with tax and VAT from
the country file when the price entity gives market prices (E8.3).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from housemind.core.model import State
from housemind.energy.country import CountryRules
from housemind.energy.setup import EnergySetup, Reading
from housemind.memory.database import Database

if TYPE_CHECKING:
    from housemind.energy.battery import Signs


def _number(state: State | None) -> float | None:
    if state is None:
        return None
    try:
        value = float(state.state)
    except ValueError:
        return None
    unit = str(state.attributes.get("unit_of_measurement") or "").lower()
    if unit == "wh":
        value /= 1000
    elif unit == "mwh":
        value *= 1000
    elif unit == "kw":
        value *= 1000  # power in W
    return value


def total(states: dict[str, State], entity_ids: list[str]) -> float | None:
    values = [_number(states.get(e)) for e in entity_ids]
    known = [v for v in values if v is not None]
    return sum(known) if known else None


def power(states: dict[str, State], entity_id: str | None) -> float | None:
    return _number(states.get(entity_id)) if entity_id else None


def live(states: dict[str, State], readings: list[Reading]) -> float | None:
    """The first reading that has a value now, in W; the phases of a meter only when each has
    one, so a missing phase never makes the grid look smaller. A part that starts with "-"
    counts the other way (E8.22)."""
    for reading in readings:
        values = [v for e in reading if (v := _signed(states, e)) is not None]
        if reading and len(values) == len(reading):
            return sum(values)
    return None


def _signed(states: dict[str, State], part: str) -> float | None:
    if part.startswith("-"):
        value = power(states, part[1:])
        return -value if value is not None else None
    return power(states, part)


RATE_WINDOW = timedelta(minutes=10)  # a counter's last minutes, for a power without a sensor
RATE_SPAN = timedelta(minutes=2)  # at least this long, or it says nothing yet
# No house takes, gives or makes more than this: a counter that jumps further made a mistake.
MOST_KW = 250.0
SMALL_STEP = 1.0  # kWh: more than this at once, back to the old value, is no use of the house


@dataclass(slots=True)
class Counted:
    """What a kWh counter is believed to show (R3-P2-35). A counter only goes up. One that shows
    less may have begun again – or its plug fell away for a moment and it said 0. Only when it
    stays low the next time it is read, it began again; when it is back where it was, nothing
    happened. One that jumps further than any house can use was wrong before, or is now."""

    last: dict[str, float] = field(default_factory=dict)  # what each really showed last
    low: dict[str, float] = field(default_factory=dict)  # less than that, seen once
    before: dict[str, float] = field(default_factory=dict)  # what it showed before it began again
    late: set[str] = field(default_factory=set)  # what it counted now covers more than this time

    def read(self, now: dict[str, float], hours: float) -> dict[str, float]:
        """How much each counted since the last time, for those that say it for sure. What says
        nothing now keeps its last value: the next time covers both."""
        found: dict[str, float] = {}
        self.late = set()
        for entity_id, value in now.items():
            last = self.last.get(entity_id)
            if last is None:
                self.last[entity_id] = value
                continue
            if value < last:
                began = self.low.get(entity_id)
                if began is None or value < began:
                    self.low[entity_id] = value
                    continue
                self.before[entity_id] = last
                last = began  # still low: it began again
            elif self.low.pop(entity_id, None) is not None:
                self.late.add(entity_id)  # it was a slip
            self.low.pop(entity_id, None)
            old = self.before.get(entity_id)
            if old is not None and value >= old:
                # Back above what it showed before in one step: it had said 0 for a while. A meter
                # that really began again comes there little by little.
                del self.before[entity_id]
                if value - last > (value - old) + SMALL_STEP:
                    last = old
                    self.late.add(entity_id)
            self.last[entity_id] = value
            if value - last <= MOST_KW * max(hours, 0.25):
                found[entity_id] = value - last
        for entity_id in [e for e in self.last if e not in now]:
            del self.last[entity_id]  # away: nothing is known until it was read twice again
            self.low.pop(entity_id, None)
        return found


@dataclass(slots=True)
class Rates:
    """How fast kWh counters went up over the last minutes, as power: 'now' for what has no
    power sensor – roughly, and the screen says so (E8.22)."""

    seen: dict[str, list[tuple[datetime, float]]] = field(default_factory=dict)
    low: dict[str, tuple[datetime, float]] = field(default_factory=dict)  # less, seen once

    def note(self, now: datetime, states: dict[str, State], entity_ids: Iterable[str]) -> None:
        for entity_id in entity_ids:
            value = _number(states.get(entity_id))
            if value is None:
                continue
            rows = self.seen.setdefault(entity_id, [])
            if rows and now <= rows[-1][0]:
                continue
            if rows and value < rows[-1][1]:
                began = self.low.get(entity_id)
                if began is None or value < began[1]:
                    self.low[entity_id] = (now, value)  # a slip, or it began again: see next time
                    continue
                rows[:] = [began]  # still low: it began again
            self.low.pop(entity_id, None)
            if rows and value - rows[-1][1] > MOST_KW * max(
                (now - rows[-1][0]).total_seconds() / 3600, 0.25
            ):
                rows.clear()  # wrong then, or wrong now
            rows.append((now, value))
            while len(rows) > 2 and now - rows[1][0] >= RATE_WINDOW:
                rows.pop(0)

    def watts(self, entity_ids: Iterable[str]) -> float | None:
        total = 0.0
        for entity_id in entity_ids:
            rows = self.seen.get(entity_id) or []
            if len(rows) < 2 or rows[-1][0] - rows[0][0] < RATE_SPAN:
                return None
            hours = (rows[-1][0] - rows[0][0]).total_seconds() / 3600
            total += (rows[-1][1] - rows[0][1]) / hours * 1000
        return total


@dataclass(slots=True)
class Quarter:
    start: datetime
    import_kwh: float = 0.0
    export_kwh: float = 0.0
    solar_kwh: float = 0.0
    battery_in_kwh: float = 0.0
    battery_out_kwh: float = 0.0
    car_kwh: float = 0.0
    house_w: float = 0.0
    price: float | None = None
    export_price: float | None = None
    gap_kwh: float = 0.0  # more went out than came in: a measurement is missing (E8.21)
    # Per battery power sensor: its average as it reads, and the kWh charged and given – for
    # learning which way it counts (E8.22). Not stored.
    learn: list[tuple[str, float, float, float]] = field(default_factory=list)

    hours: float = 0.25  # how long it was measured: the first after a start is shorter
    # The average power taken from the grid (kW), when that was really measured: what a grid
    # company that counts peaks would count (E8.14, audit P1-19). Not stored.
    peak_kw: float | None = None

    @property
    def house_kwh(self) -> float:
        return self.house_w * self.hours / 1000

    @property
    def cost(self) -> float:
        buy = self.import_kwh * (self.price or 0.0)
        sell = self.export_kwh * (self.export_price if self.export_price is not None else 0.0)
        return buy - sell


@dataclass(slots=True)
class Meter:
    db: Database
    samples: list[dict[str, float]] = field(default_factory=list)
    counted: Counted = field(default_factory=Counted)
    quarter_start: datetime | None = None
    rates: Rates = field(default_factory=Rates)
    counted_at: datetime | None = None  # when the counters were read

    def sample(
        self,
        setup: EnergySetup,
        states: dict[str, State],
        now: datetime | None = None,
        signs: Signs | None = None,
    ) -> None:
        """Called every tick: live power, for quarters without counters and the profiles."""
        from housemind.energy.flows import read_now

        if now is not None:
            self.rates.note(now, states, _all_counters(setup))
        flows = read_now(setup, states, signs, self.rates)
        row: dict[str, float] = {}
        if flows.grid.watts is not None:
            row["grid"] = flows.grid.watts
            if not flows.grid.about:
                row["measured"] = max(0.0, flows.grid.watts)
        taken = [_number(states.get(e)) for e in setup.grid_import]
        if taken and None not in taken:
            row["taken"] = sum(v for v in taken if v is not None)
        if flows.solar.watts is not None:
            row["solar"] = flows.solar.watts
        for i, value in enumerate(flows.solar_parts):
            if value is not None:
                row[f"solar:{i}"] = value
        for battery, flow in flows.batteries:
            if flow.watts is not None:
                row[f"battery:{battery.key}"] = flow.watts
        for key, (sensor, raw) in flows.sensors.items():
            row[f"raw:{key}:{sensor}"] = raw
        for charger, flow in flows.chargers:
            if flow.watts is not None:
                row[f"car:{charger.key}"] = flow.watts
        for key, value in (("battery", flows.battery_w), ("car", flows.car_w)):
            if value is not None:
                row[key] = value
        self.samples.append(row)

    def _counters(self, setup: EnergySetup, states: dict[str, State]) -> dict[str, float]:
        """What every counter shows now, per entity."""
        found = {}
        for entity_id in _all_counters(setup):
            value = _number(states.get(entity_id))
            if value is not None:
                found[entity_id] = value
        return found

    def close(
        self,
        setup: EnergySetup,
        states: dict[str, State],
        start: datetime,
        price: float | None,
        export_price: float | None,
        now: datetime | None = None,
    ) -> Quarter:
        """End the quarter that began at ``start`` and start the next one. Power without a
        counter counts for as long as the counters counted – the first quarter after a start
        is shorter – so the two always cover the same time (E8.21)."""
        from housemind.energy.flows import FLOOR_QUARTER_KWH, balance, solar_total

        quarter = Quarter(start, price=price, export_price=export_price)
        hours = 0.25
        if now is not None and self.counted_at is not None and now > self.counted_at:
            hours = min(1.0, (now - self.counted_at).total_seconds() / 3600)
        went_up = self.counted.read(self._counters(setup, states), hours)

        def mean(key: str) -> float | None:
            values = [s[key] for s in self.samples if key in s]
            return sum(values) / len(values) if values else None

        def delta(entity_ids: list[str]) -> float | None:
            """What these counters counted this quarter; nothing known when one of them has
            no value at either end."""
            if not entity_ids:
                return None
            if any(e not in went_up for e in entity_ids):
                return None
            return sum(went_up[e] for e in entity_ids)

        def kwh(watts: float | None, sign: float = 1.0) -> float:
            return max(0.0, sign * watts) * hours / 1000 if watts is not None else 0.0

        grid = mean("grid")
        imported, exported = delta(setup.grid_import), delta(setup.grid_export)
        # After a slip the counter covers the quarter before it as well, which the power already
        # filled in; and no two quarters together are a peak.
        late = bool(self.counted.late.intersection(setup.grid_import + setup.grid_export))
        if late and grid is not None:
            imported = exported = None
        quarter.import_kwh = imported if imported is not None else kwh(grid)
        quarter.export_kwh = exported if exported is not None else kwh(grid, -1.0)
        if 0.2 <= hours < 1.0:  # a whole quarter: a kettle in five minutes is no peak
            # A counter that kept counting is what the grid company reads; one that counts once
            # an hour says nothing about a quarter: then the power itself.
            counts = not late and len({s["taken"] for s in self.samples if "taken" in s}) >= 3
            power = mean("measured")
            if imported is not None and counts:
                quarter.peak_kw = imported / hours
            elif power is not None:
                quarter.peak_kw = power / 1000

        # The sun: every meter, its counter where it has one (E8.22) – never one that is only
        # the total of the others twice.
        if setup.solar_parts:
            counted = [delta(p.energy) for p in setup.solar_parts]
            means = [mean(f"solar:{i}") for i in range(len(setup.solar_parts))]
            powers = [
                m if m is not None else (c * 4000 if c is not None else None)
                for c, m in zip(counted, means, strict=True)
            ]
            _, used = solar_total(powers, [p.entry for p in setup.solar_parts])
            for i in used:
                part = counted[i]
                quarter.solar_kwh += part if part is not None else kwh(means[i])
        else:
            solar = mean("solar")
            quarter.solar_kwh = solar * hours / 1000 if solar is not None else 0.0

        # Every home battery and every charge point, each with its own counters.
        if setup.batteries:
            for battery in setup.batteries:
                watts = mean(f"battery:{battery.key}")
                charged, given = delta(battery.energy_in), delta(battery.energy_out)
                quarter.battery_in_kwh += charged if charged is not None else kwh(watts)
                quarter.battery_out_kwh += given if given is not None else kwh(watts, -1.0)
                if charged is not None and given is not None:
                    prefix = f"raw:{battery.key}:"
                    raws = [
                        (k, [s[k] for s in self.samples if k in s])
                        for k in sorted({k for s in self.samples for k in s})
                        if k.startswith(prefix)
                    ]
                    if raws:
                        sensor, values = max(raws, key=lambda r: len(r[1]))
                        raw = sum(values) / len(values)
                        quarter.learn.append((sensor[len(prefix) :], raw, charged, given))
        else:  # a setup made by hand
            watts = mean("battery")
            charged, given = delta(setup.battery_in), delta(setup.battery_out)
            quarter.battery_in_kwh = charged if charged is not None else kwh(watts)
            quarter.battery_out_kwh = given if given is not None else kwh(watts, -1.0)
        if setup.chargers:
            for charger in setup.chargers:
                charged = delta(charger.energy)
                quarter.car_kwh += (
                    charged if charged is not None else kwh(mean(f"car:{charger.key}"))
                )
        else:
            quarter.car_kwh = kwh(mean("car"))

        # The house is the rest; what went out without coming in stays apart (E8.21).
        into = quarter.import_kwh + quarter.solar_kwh + quarter.battery_out_kwh
        out = quarter.export_kwh + quarter.battery_in_kwh + quarter.car_kwh
        found = balance(into, out, FLOOR_QUARTER_KWH)
        quarter.house_w = found.house * 1000 / hours
        quarter.hours = hours
        quarter.gap_kwh = found.gap
        self.counted_at = now
        self.samples = []
        return quarter

    async def store(
        self, quarter: Quarter, day: str, outdoor_c: float | None, planning: bool
    ) -> None:
        await self.db.execute(
            "INSERT OR REPLACE INTO energy_quarters(start, import_kwh, export_kwh, solar_kwh, "
            "battery_in_kwh, battery_out_kwh, car_kwh, house_w, price, export_price, cost, "
            "house_kwh, gap_kwh) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                quarter.start.isoformat(),
                quarter.import_kwh,
                quarter.export_kwh,
                quarter.solar_kwh,
                quarter.battery_in_kwh,
                quarter.battery_out_kwh,
                quarter.car_kwh,
                quarter.house_w,
                quarter.price,
                quarter.export_price,
                quarter.cost,
                quarter.house_kwh,
                quarter.gap_kwh,
            ),
        )
        # Per day also the house, the batteries and the car, so the day's sum can be told
        # (E8.21).
        await self.db.execute(
            "INSERT INTO energy_days(day, import_kwh, export_kwh, solar_kwh, car_kwh, cost, "
            "outdoor_sum, outdoor_n, price_sum, price_n, planning, house_kwh, battery_in_kwh, "
            "battery_out_kwh, gap_kwh) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(day) DO UPDATE SET "
            "import_kwh = import_kwh + excluded.import_kwh, "
            "export_kwh = export_kwh + excluded.export_kwh, "
            "solar_kwh = solar_kwh + excluded.solar_kwh, car_kwh = car_kwh + excluded.car_kwh, "
            "cost = cost + excluded.cost, outdoor_sum = outdoor_sum + excluded.outdoor_sum, "
            "outdoor_n = outdoor_n + excluded.outdoor_n, "
            "price_sum = price_sum + excluded.price_sum, price_n = price_n + excluded.price_n, "
            "planning = max(planning, excluded.planning), "
            "house_kwh = house_kwh + excluded.house_kwh, "
            "battery_in_kwh = battery_in_kwh + excluded.battery_in_kwh, "
            "battery_out_kwh = battery_out_kwh + excluded.battery_out_kwh, "
            "gap_kwh = gap_kwh + excluded.gap_kwh",
            (
                day,
                quarter.import_kwh,
                quarter.export_kwh,
                quarter.solar_kwh,
                quarter.car_kwh,
                quarter.cost,
                outdoor_c or 0.0,
                1 if outdoor_c is not None else 0,
                quarter.price or 0.0,
                1 if quarter.price is not None else 0,
                int(planning),
                quarter.house_kwh,
                quarter.battery_in_kwh,
                quarter.battery_out_kwh,
                quarter.gap_kwh,
            ),
        )

    async def days(self, limit: int = 60) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT * FROM energy_days ORDER BY day DESC LIMIT ?", (limit,)
        )
        out = []
        for r in rows:
            day = dict(r)
            n = int(day["outdoor_n"] or 0)
            day["outdoor_c"] = day["outdoor_sum"] / n if n else None
            day["degree_days"] = max(0.0, 18 - day["outdoor_c"]) if n else None
            m = int(day["price_n"] or 0)
            day["avg_price"] = day["price_sum"] / m if m else None
            out.append(day)
        return out


def prices_for(
    country: CountryRules,
    raw: float | None,
    market: bool,
    day_of: datetime,
    export_raw: float | None,
) -> tuple[float | None, float | None]:
    """The price a household pays for a kWh, and what a kWh given back is worth (E8.3). What the
    house's own energy settings in Home Assistant say about giving back goes first; the
    country's rules are for a house that says nothing (audit P2-11)."""
    if raw is None:
        return None, export_raw
    buy = country.all_in(raw) if market else raw
    if export_raw is not None:
        return buy, export_raw  # at a negative price giving back costs money
    if country.net_metering(day_of.date()):
        return buy, buy  # netted: a kWh given back is worth a kWh taken
    return buy, raw if market else raw / (1 + country.vat) - country.energy_tax_per_kwh


def _all_counters(setup: EnergySetup) -> list[str]:
    """Every kWh counter the meter follows: the grid, the sun, each battery and each charge
    point (E8.22)."""
    found = [*setup.grid_import, *setup.grid_export]
    found += [e for p in setup.solar_parts for e in p.energy] or setup.solar_energy
    found += [e for b in setup.batteries for e in (*b.energy_in, *b.energy_out)]
    if not setup.batteries:
        found += [*setup.battery_in, *setup.battery_out]
    found += [e for c in setup.chargers for e in c.energy]
    return list(dict.fromkeys(found))
