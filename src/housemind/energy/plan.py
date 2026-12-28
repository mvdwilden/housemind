"""The energy plan per quarter for the coming 36 hours (H10.2, B-34, B-37).

Explainable rules instead of a black box, fast enough for a small computer:

- what is running is finished first: a plan made again each quarter never breaks off a block
  half way (E8.8, audit P2-09)
- boiler: extra warm in the cheapest two hours or on surplus sun, only when that pays after the
  warmth that leaks away, and only as warm as needed until the next cheap moment (E8.11); the
  legionella round stays, before its last day, unless the boiler does it itself (E8.12)
- heat pump: preheat – or, while it cools, precool – by the comfort band before an expensive
  peak, only when that pays after what the house loses meanwhile (E8.10)
- appliances that allow a remote start: in the cheapest two hours (E3.4)
- negative prices: shift use first, then limit what is given back (E8.13)
- peak limit: everything HouseMind plans takes a moment in which the quarter's power stays
  below the limit (E8.14, audit P1-19). The legionella round and comfort go first; an extra
  warm boiler that fits nowhere is left out
- the administrator's goal (E8.2): lowest cost (default), own power first, least CO₂ (own sun
  first as well: Home Assistant has no forecast of the grid's CO₂), or a mix

The home battery and the car are not in it: HouseMind only watches them (E8.4, B-250), and
cannot tell what they will do. A battery that steers itself is not in the expected grid either;
the chart says so ("without battery and car").

The plan is pure: the same forecast gives the same plan. Each step carries a reason key and
values for the plain-language explanation (E8.18).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from housemind.energy.heat import BOILER_KWH_PER_C, HOUSE_KWH_PER_C, kept, worth
from housemind.energy.model import EnergySettings, Slot
from housemind.energy.prices import QUARTER

Q_H = 0.25  # hours in a quarter
BOILER_W = 2000.0
PREHEAT_W = 600.0
APPLIANCE_W = 600.0
WINDOW = 8  # two hours of quarters
SPREAD = 0.10  # euro per kWh: the price difference from which shifting is worth it
HOT_C = 59.5  # a thermostat that shows this has reached 60 °C
LONGEST_ROUND = 24  # quarters: a legionella round from cold water takes hours
STAY_ON = timedelta(hours=8)  # a round that has not reached 60 °C yet goes on at most this long
NOISE_W = 300.0  # so little above the limit never breaks off a block that is running


@dataclass(frozen=True, slots=True)
class Boiler:
    """One boiler of the house: what it is at, and what was learned about it (design 36)."""

    entity: str
    base: float  # what people set it to
    now_c: float | None = None
    # Per quarter of the slots: the degrees expected to be used, and heated by itself.
    use: tuple[float, ...] = ()
    heat: tuple[float, ...] = ()
    loss: float = 0.25 / 30  # how fast extra warmth leaks away, share per hour
    max_c: float | None = None  # its own limit
    sensed: bool = True  # its temperature is known
    legionella_due: bool = False
    legionella_by: datetime | None = None  # the round must be done before this (E8.12)


@dataclass(slots=True)
class Step:
    device: str  # boiler | heat_pump | appliance | export
    action: str  # heat | preheat | precool | start | limit
    start: datetime
    end: datetime
    why: str
    params: dict[str, Any] = field(default_factory=dict)
    value: float | None = None
    target: str | None = None  # the appliance or the boiler
    saving: float = 0.0


@dataclass(frozen=True, slots=True)
class Start:
    """Where the plan starts from."""

    boilers: tuple[Boiler, ...] = ()
    heat_base: float | None = None
    appliances_ready: tuple[str, ...] = ()
    month_peak_kw: float | None = None
    has_heat_pump: bool = False
    has_export_limit: bool = False
    capacity_minimum_kw: float | None = None
    # Storing warmth (design 36): how fast the house loses it (share per hour); whether learning
    # is still young; and the parts that rest because they did not pay (E8.15).
    house_loss: float = 0.05
    young: bool = True
    resting: frozenset[str] = frozenset()
    euro: float = 1.0  # about how many of the house's currency make one euro
    cooling: bool = False  # the heat pumps cool now: before a peak they go lower (E8.10)
    running: tuple[Step, ...] = ()  # blocks of the last plan that began and have not ended
    busy_until: tuple[datetime, ...] = ()  # appliances HouseMind started that still run
    grid_now_w: float | None = None  # what the house takes now, without HouseMind's own blocks
    # Per quarter whether people are up and at home then: the heating stays low while the house
    # sleeps, so storing warmth then is a promise nobody keeps (E8.10). Empty: always.
    lived: tuple[bool, ...] = ()


# In which order steps that begin together are told.
_ORDER = ("boiler", "heat_pump", "appliance", "export")


@dataclass(slots=True)
class Plan:
    made: datetime
    slots: list[Slot]
    steps: list[Step]
    boiler_w: list[float]
    grid_w: list[float]
    # What else HouseMind plans to use per quarter – preheating, an appliance it starts – so
    # the chart can draw it and in and out add up after now too (E8.21).
    extra_w: list[float] = field(default_factory=list)
    # The limit the plan stayed under (E8.14), and whose it is: "own" the administrator's,
    # "month" this month's highest peak, "country" the least the grid company counts.
    limit_kw: float | None = None
    limit_from: str = ""

    def now(self, moment: datetime) -> dict[str, Step]:
        """The step of every device at this moment."""
        found: dict[str, Step] = {}
        for step in self.steps:
            if step.start <= moment < step.end:
                several = step.device in ("appliance", "boiler")
                key = f"{step.device}:{step.target}" if several else step.device
                found.setdefault(key, step)
        return found


def _prices(slots: list[Slot]) -> tuple[list[float], list[float]]:
    known = [s.buy for s in slots if s.buy is not None]
    fallback = sorted(known)[len(known) // 2] if known else 0.25
    buy, sell = [], []
    last_buy, last_sell = fallback, fallback
    for s in slots:
        last_buy = s.buy if s.buy is not None else last_buy
        last_sell = s.sell if s.sell is not None else last_sell
        buy.append(last_buy)
        sell.append(last_sell)
    return buy, sell


def _effective(buy: list[float], sell: list[float], surplus_w: list[float]) -> list[float]:
    """What an extra kWh costs: the grid price, or – with sun to spare – what giving it back
    would have earned."""
    return [s if surplus_w[i] > 500 else buy[i] for i, s in enumerate(sell)]


SUN_W = 500.0  # surplus sun from which a quarter counts as "own power"
# Own sun first, whatever the price: a quarter without sun weighs this much more (€/kWh).
NO_SUN_WEIGHT = 1.0


def _goal_cost(
    goal: str, buy: list[float], sell: list[float], surplus: list[float], euro: float = 1.0
) -> list[float]:
    """The weight of using a kWh in each quarter, by the goal (E8.2). Lowest cost: what it costs.
    Own power and least CO₂: own sun first, then the cheapest grid quarters. Mix: sun at half."""
    effective = _effective(buy, sell, surplus)
    if goal in ("own_power", "co2"):
        extra = NO_SUN_WEIGHT * euro
        return [0.0 if surplus[i] > SUN_W else buy[i] + extra for i in range(len(buy))]
    if goal == "mix":
        return [effective[i] * (0.5 if surplus[i] > SUN_W else 1.0) for i in range(len(buy))]
    return effective


def _blocks(flags: list[bool]) -> list[tuple[int, int]]:
    out, start = [], None
    for i, on in enumerate([*flags, False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            out.append((start, i))
            start = None
    return out


def peak_limit(start: Start, settings: EnergySettings) -> tuple[float | None, str]:
    """The limit on a quarter's power and whose it is (E8.14)."""
    if settings.peak_limit_kw is not None:
        return settings.peak_limit_kw, "own"
    if start.capacity_minimum_kw is None:
        return None, ""
    peak = start.month_peak_kw or 0.0
    if peak > start.capacity_minimum_kw:
        return peak, "month"
    return start.capacity_minimum_kw, "country"


@dataclass(slots=True)
class _Load:
    """What is expected from the grid per quarter, with what the plan adds to it, held against
    the limit (E8.14)."""

    base: list[float]
    limit_w: float | None
    added: list[float]

    def over(self, first: int, count: int, watts: float) -> float:
        """How far this use would go over the limit (W), in its worst quarter; 0: it fits."""
        if self.limit_w is None:
            return 0.0
        quarters = range(first, min(len(self.base), first + max(1, count)))
        worst = max((self.base[i] + self.added[i] for i in quarters), default=0.0)
        return max(0.0, worst + watts - self.limit_w)

    def add(self, drawn: list[float], first: int, count: int, watts: float) -> None:
        for i in range(first, min(len(self.base), first + count)):
            self.added[i] += watts
            drawn[i] += watts


def _best_window(
    cost: list[float], load: _Load, first: int, last: int, length: int, busy: int, watts: float
) -> int | None:
    """Where a use that must happen fits best: least over the limit, then cheapest."""
    best: tuple[float, float, int] | None = None
    for i in range(first, max(first, last - length + 1)):
        found = (load.over(i, busy, watts), sum(cost[i : i + length]) / length, i)
        if best is None or found[:2] < best[:2]:
            best = found
    return best[2] if best is not None else None


def make_plan(slots: list[Slot], start: Start, settings: EnergySettings, made: datetime) -> Plan:
    n = len(slots)
    times = [s.start for s in slots]
    buy, sell = _prices(slots)
    house = [s.house_w for s in slots]
    solar = [s.solar_w for s in slots]
    surplus = [max(0.0, solar[i] - house[i]) for i in range(n)]
    cost = _goal_cost(settings.goal, buy, sell, surplus, start.euro)
    steps: list[Step] = []
    boiler_w = [0.0] * n
    extra_w = [0.0] * n
    spread = SPREAD * start.euro
    horizon_24 = min(n, 96)
    limit_kw, limit_from = peak_limit(start, settings)
    base_w = [house[i] - solar[i] for i in range(n)]
    if n and start.grid_now_w is not None:  # a car charging now is in no forecast
        base_w[0] = max(base_w[0], start.grid_now_w)
    load = _Load(base_w, limit_kw * 1000 if limit_kw is not None else None, [0.0] * n)

    def at(i: int) -> datetime:
        return times[min(i, n - 1)] if i < n else times[-1] + QUARTER

    def index(moment: datetime) -> int:
        """The first quarter from this moment on."""
        return next((i for i, t in enumerate(times) if t >= moment), n)

    # -- what is running is finished (E8.8, audit P2-09) --------------------------------------
    free: dict[str, int] = {}  # per device, from which quarter it is free again
    for until in start.busy_until:
        load.add(extra_w, 0, index(until), APPLIANCE_W)
    for step in start.running:
        if step.device == "heat_pump" and start.has_heat_pump:
            free["heat_pump"] = index(step.end)
            load.add(extra_w, 0, free["heat_pump"], PREHEAT_W)
            steps.append(step)
    for boiler in start.boilers:
        for step in start.running:
            if step.device != "boiler" or step.target != boiler.entity:
                continue
            step = _goes_on(step, boiler, settings, made)
            count = _quarters(step.value, boiler)
            if not boiler.sensed:  # nothing tells how warm it is by now: what is left of it
                count = max(0, count - int((made - step.start) / QUARTER))
            count = min(index(step.end), count)
            legionella = step.why == "legionella"
            if not legionella and count and load.over(0, count, BOILER_W) > NOISE_W:
                continue  # extra warmth moves to another quarter (E8.14)
            free[boiler.entity] = index(step.end)
            load.add(boiler_w, 0, count, BOILER_W)
            steps.append(step)

    # -- the legionella round first: it always happens (E8.12) ---------------------------------
    done = {s.target for s in steps if s.why == "legionella"}
    for boiler in start.boilers:
        if boiler.legionella_due and boiler.entity not in done:
            by = boiler.legionella_by
            last = horizon_24 if by is None else index(by)
            found = _round(boiler, load, cost, free.get(boiler.entity, 0), last, at)
            if found is not None:
                step, begin, count = found
                load.add(boiler_w, begin, count, BOILER_W)
                steps.append(step)
                free[boiler.entity] = n  # one plan, one block per boiler

    # -- appliances (E3.4) -------------------------------------------------------------------
    for entity in start.appliances_ready if "appliance" not in start.resting else ():
        window = _best_window(cost, load, 0, min(n, 48), WINDOW, WINDOW, APPLIANCE_W)
        if window is None:
            continue
        load.add(extra_w, window, WINDOW, APPLIANCE_W)
        # What waiting brings: the same run now or at the cheapest moment (E8.15).
        kwh = APPLIANCE_W * WINDOW * Q_H / 1000
        saving = (sum(buy[:WINDOW]) - sum(buy[window : window + WINDOW])) / WINDOW * kwh
        steps.append(
            Step(
                "appliance",
                "start",
                at(window),
                at(window + 1),
                "appliance_cheapest",
                {"start": at(window), "gain": round(saving, 2)},
                target=entity,
                saving=max(0.0, saving),
            )
        )

    # -- expensive peaks (for the heat pump) -------------------------------------------------
    ranked = sorted(buy[:horizon_24]) or [0.0]
    top_quarter = ranked[int(len(ranked) * 0.75)] if len(ranked) > 3 else ranked[-1]
    # A peak is in the top quarter of the day *and* clearly above the middle price.
    peak_level = max(top_quarter, ranked[len(ranked) // 2] + spread)
    peaks = _blocks([buy[i] >= peak_level and i < horizon_24 for i in range(n)])

    # -- heat pump: preheat or precool (E8.10) -------------------------------------------------
    if (
        start.has_heat_pump
        and start.heat_base is not None
        and "heat_pump" not in start.resting
        and "heat_pump" not in free
    ):
        for a, b in peaks:
            first = max(0, a - WINDOW)
            for i in range(first, min(a, len(start.lived))):
                if not start.lived[i]:
                    first = i + 1  # not while they sleep or are out
            while a - first >= 4 and load.over(first, a - first, PREHEAT_W) > 0:
                first += 1  # begin later, when there is room under the limit (E8.14)
            if a - first < 4:
                continue
            now_price = sum(buy[first:a]) / (a - first)
            later = sum(buy[a:b]) / (b - a)
            hours = ((a + b) / 2 - (first + a) / 2) / 4
            pays = worth(
                now_price,
                later,
                kept(start.house_loss, hours),
                settings.comfort_band_c * HOUSE_KWH_PER_C,
                start.young,
                start.euro,
            )
            if pays.ok:
                load.add(extra_w, first, a - first, PREHEAT_W)
                steps.append(
                    Step(
                        "heat_pump",
                        "precool" if start.cooling else "preheat",
                        at(first),
                        at(a),
                        "heat_pump_peak",
                        {
                            "start": at(first),
                            "end": at(a),
                            "peak": at(a),
                            "peak_end": at(b),
                            **pays.params(),
                        },
                        value=settings.comfort_band_c,
                        saving=pays.gain,
                    )
                )
                break  # one preheat per plan is enough

    # -- boilers extra warm (E8.10, E8.11): all in the same window, each as warm as it needs;
    # the sun one boiler uses is no longer there for the next ----------------------------------
    for boiler in start.boilers:
        if boiler.entity in free or "boiler" in start.resting:
            continue
        spare = [max(0.0, surplus[i] - boiler_w[i]) for i in range(n)]
        extra = _extra_warm(boiler, start, settings, load, buy, sell, spare, cost, horizon_24, at)
        if extra is not None:
            step, begin, count = extra
            load.add(boiler_w, begin, count, BOILER_W)
            steps.append(step)

    # -- giving back at a negative price (E8.13) ------------------------------------------------
    grid = [house[i] + boiler_w[i] + extra_w[i] - solar[i] for i in range(n)]
    if start.has_export_limit and "export" not in start.resting:
        for a, b in _blocks([sell[i] < 0 and grid[i] < 0 for i in range(n)]):
            steps.append(
                Step(
                    "export",
                    "limit",
                    at(a),
                    at(b),
                    "negative_price",
                    {"start": at(a), "end": at(b)},
                    value=0.0,
                )
            )
    steps.sort(key=lambda s: (s.start, _ORDER.index(s.device)))
    return Plan(made, slots, steps, boiler_w, grid, extra_w, limit_kw, limit_from)


def _quarters(value: float | None, boiler: Boiler, slack: float = 0.0) -> int:
    """How many quarters the boiler heats to get there (K4: 200 litres, 2 kW)."""
    rise = max(0.0, (value or 0.0) + slack - (boiler.now_c or boiler.base))
    return int(rise * BOILER_KWH_PER_C / (BOILER_W * Q_H / 1000) + 0.999)


def _setting(value: float, boiler: Boiler) -> float:
    """A half degree the boiler can be set to: never above its own limit (audit P2-10)."""
    if boiler.max_c is not None and round(value * 2) / 2 > boiler.max_c:
        return math.floor(boiler.max_c * 2) / 2
    return round(value * 2) / 2


def _goes_on(step: Step, boiler: Boiler, settings: EnergySettings, now: datetime) -> Step:
    """A running boiler block: as it was, but never above a limit set meanwhile, and a
    legionella round goes on until the water really was 60 °C."""
    if step.why != "legionella":
        cap = _setting(max(boiler.base, settings.boiler_max_c), boiler)
        return replace(step, value=cap) if step.value is not None and step.value > cap else step
    cold = boiler.sensed and boiler.now_c is not None and boiler.now_c < HOT_C
    if cold and boiler.legionella_due and step.end - now <= QUARTER:
        longer = min(step.end + QUARTER, step.start + STAY_ON)
        if longer > step.end:
            return replace(step, end=longer, params={**step.params, "end": longer})
    return step


def _round(
    boiler: Boiler, load: _Load, cost: list[float], first: int, last: int, at: Any
) -> tuple[Step, int, int] | None:
    """The weekly legionella round (E8.12): at the cheapest moment or with sun, always before
    its last day, and long enough to reach 60 °C from how warm the water is."""
    hot = _setting(max(60.0, boiler.base), boiler)
    if hot < HOT_C:
        return None  # the boiler cannot get there: Energie says so
    count = max(1, _quarters(hot, boiler))
    # Without a thermometer nothing says when it is hot: twice the usual time.
    length = max(WINDOW, min(LONGEST_ROUND, count + 2 if boiler.sensed else 2 * count))
    window = _best_window(cost, load, first, last, length, count, BOILER_W)
    if window is None:
        window = first  # no longer time enough before its last day: now
    if window >= len(cost):
        return None
    params = {"start": at(window), "end": at(window + length), "temperature": hot}
    step = Step(
        "boiler",
        "heat",
        at(window),
        at(window + length),
        "legionella",
        params,
        value=hot,
        target=boiler.entity,
    )
    return step, window, count


def _extra_warm(
    boiler: Boiler,
    start: Start,
    settings: EnergySettings,
    load: _Load,
    buy: list[float],
    sell: list[float],
    surplus: list[float],
    cost: list[float],
    horizon: int,
    at: Any,
) -> tuple[Step, int, int] | None:
    """Extra warm water only when it pays after what leaks away, and only as warm as needed
    until the next cheap moment (E8.11). Without the boiler's temperature nothing can be
    learned: then only sun to spare or a negative price (B-279). In the cheapest two hours that
    leave the house under its limit; nowhere room means no extra warmth (E8.14)."""
    windows = range(max(0, horizon - WINDOW + 1))
    for window in sorted(windows, key=lambda i: (sum(cost[i : i + WINDOW]) / WINDOW, i)):
        step, count = _warm_at(window, boiler, start, settings, buy, sell, surplus, at)
        if load.over(window, count, BOILER_W) == 0:
            return (step, window, count) if step is not None else None
    return None


def _warm_at(
    window: int,
    boiler: Boiler,
    start: Start,
    settings: EnergySettings,
    buy: list[float],
    sell: list[float],
    surplus: list[float],
    at: Any,
) -> tuple[Step | None, int]:
    """Extra warmth in the two hours from ``window``, when that pays, and how many quarters
    the boiler then heats."""
    n = len(buy)
    base = boiler.base
    end = min(n, window + WINDOW)
    sun = all(surplus[i] > BOILER_W for i in range(window, end))
    negative = sum(buy[window:end]) / max(1, end - window) < 0
    now_price = sum((sell if sun else buy)[window:end]) / max(1, end - window)
    if sun and settings.goal in ("own_power", "co2"):
        now_price = 0.0  # E8.2: the administrator chose own sun first, whatever it earns
    elif sun and settings.goal == "mix":
        now_price /= 2
    # When the warmth would otherwise have been bought: the boiler's own heating, else its use.
    ahead = range(end, min(n, end + 96))
    weights = [_at(boiler.heat, i) for i in ahead]
    if sum(weights) < 0.5:
        weights = [_at(boiler.use, i) for i in ahead]
    if sum(weights) < 0.5:
        weights = [1.0 for _ in ahead]
    total = sum(weights) or 1.0
    later = sum(w * buy[i] for w, i in zip(weights, ahead, strict=True)) / total
    middle = (window + end) / 2
    hours = sum(w * (i - middle) / 4 for w, i in zip(weights, ahead, strict=True)) / total
    share = kept(boiler.loss, hours)
    cap = settings.boiler_max_c
    if boiler.max_c is not None:
        cap = min(cap, boiler.max_c)
    need = sum(_at(boiler.use, i) for i in ahead) or 10.0  # K4: a day's use, roughly
    extra = max(0.0, min(cap, base + need * (1 + boiler.loss * hours)) - base)
    if negative:
        extra = max(0.0, cap - base)
    pays = worth(now_price, later, share, extra * BOILER_KWH_PER_C, start.young, start.euro)
    hot = _setting(min(cap, base + extra), boiler)
    count = max(1, min(WINDOW, _quarters(hot, boiler)))
    if extra < 1.0 or not (pays.ok if boiler.sensed else sun or negative):
        return None, count
    why = "negative_price" if negative else ("boiler_sun" if sun else "boiler_cheap")
    params: dict[str, Any] = {"start": at(window), "end": at(end), "temperature": hot}
    params |= pays.params()
    step = Step(
        "boiler",
        "heat",
        at(window),
        at(end),
        why,
        params,
        value=hot,
        target=boiler.entity,
        saving=pays.gain,
    )
    return step, count


def _at(values: tuple[float, ...], i: int) -> float:
    return values[i] if i < len(values) else 0.0
