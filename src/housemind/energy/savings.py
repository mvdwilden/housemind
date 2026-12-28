"""Measuring the saving honestly (E1.2, E1.9) and the base load (E8.17).

The first two weeks HouseMind only measures. From those days it learns two simple things:

1. **how much** the house takes from the grid on a day, from the cold (degree days), the sun
   and whether it is a weekend – with the directions physics allows (colder never means less,
   more sun never means more); what the car charges counts one to one;
2. **how dear** the house buys: the price it paid compared with that day's average price.

After the baseline, each day is compared with "the same day without HouseMind": the expected
kWh at that day's average price times the baseline ratio. Extra use by HouseMind (battery
losses, extra hot water) counts as cost, buying at better moments counts as a saving. Shown
honestly, also when it turns out worse. No promised percentage.

Two weeks teach the two things only roughly, and the days after them have other weather. How far
the comparison may be off is worked out with it (R3-P2-02): in a house where HouseMind did
nothing at all, it said that May had cost € 28 too much. An amount is said only when it is
larger than that.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from housemind.world.calendar import is_weekend

MIN_DAYS = 7
SURE = 2.3  # so many times the usual miss: one in twenty times it is more, with this few days
BESIDE = 0.25  # this far outside the weather of the first weeks says nothing about it


@dataclass(frozen=True, slots=True)
class BaselineModel:
    fixed: float  # kWh per day from the grid for the house itself
    per_degree_day: float  # ≥ 0
    per_solar_kwh: float  # ≤ 0
    weekend: float
    price_ratio: float  # price paid ÷ the day's average price, during the baseline
    days: int
    # How well it fits (``uncertainty``): what each day was looked at by, the usual miss in kWh,
    # how sure the numbers above are together, the weather of those days, and how much the price
    # ratio differs from day to day.
    names: tuple[str, ...] = ()
    miss: float = 0.0
    inverse: tuple[tuple[float, ...], ...] = ()
    seen: dict[str, tuple[float, float]] = field(default_factory=dict)
    ratio_miss: float = 0.0

    def expected_kwh(
        self, degree_days: float | None, solar_kwh: float | None, weekend: bool, car_kwh: float
    ) -> float:
        own = (
            self.fixed
            + self.per_degree_day * (degree_days or 0.0)
            + self.per_solar_kwh * (solar_kwh or 0.0)
            + (self.weekend if weekend else 0.0)
        )
        return max(0.0, own) + car_kwh

    def expected_cost(self, kwh: float, avg_price: float) -> float:
        return kwh * avg_price * self.price_ratio


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float] | None:
    """Gaussian elimination for a small system; ``None`` when it has no single answer."""
    size = len(vector)
    m = [[*row, vector[i]] for i, row in enumerate(matrix)]
    for col in range(size):
        pivot = max(range(col, size), key=lambda r: abs(m[r][col]))
        if abs(m[pivot][col]) < 1e-9:
            return None
        m[col], m[pivot] = m[pivot], m[col]
        for r in range(size):
            if r != col:
                factor = m[r][col] / m[col][col]
                m[r] = [a - factor * b for a, b in zip(m[r], m[col], strict=True)]
    return [m[i][size] / m[i][i] for i in range(size)]


def _least_squares(xs: list[list[float]], ys: list[float]) -> list[float] | None:
    k = len(xs[0])
    matrix = [[sum(x[i] * x[j] for x in xs) for j in range(k)] for i in range(k)]
    vector = [sum(x[i] * y for x, y in zip(xs, ys, strict=True)) for i in range(k)]
    return _solve(matrix, vector)


def _weekend(day: str, country: str | None) -> bool:
    return is_weekend(date.fromisoformat(day), country)


def fit(days: list[dict[str, Any]], country: str | None = None) -> BaselineModel | None:
    """Least squares over whole baseline days, keeping the directions physics allows."""
    rows = [d for d in days if not d.get("planning") and d.get("avg_price")]
    if len(rows) < MIN_DAYS:
        return None
    ys = [float(d["import_kwh"]) - float(d.get("car_kwh") or 0.0) for d in rows]
    columns = {
        "degree_days": [float(d.get("degree_days") or 0.0) for d in rows],
        "solar": [float(d.get("solar_kwh") or 0.0) for d in rows],
        "weekend": [1.0 if _weekend(str(d["day"]), country) else 0.0 for d in rows],
    }
    names = [n for n in columns if len(set(columns[n])) > 1]  # only what varies
    coefficients: dict[str, float] = {}
    while True:
        xs = [[1.0, *(columns[n][i] for n in names)] for i in range(len(rows))]
        solved = _least_squares(xs, ys)
        if solved is None:
            names = names[:-1]
            continue
        found = dict(zip(["fixed", *names], solved, strict=True))
        wrong = [
            n
            for n in names
            if (n == "degree_days" and found[n] < 0) or (n == "solar" and found[n] > 0)
        ]
        if not wrong:
            coefficients = found
            break
        names = [n for n in names if n not in wrong]
    names = [n for n in columns if n in coefficients]
    xs = [[1.0, *(columns[n][i] for n in names)] for i in range(len(rows))]
    size = len(xs[0])
    square = [[sum(x[i] * x[j] for x in xs) for j in range(size)] for i in range(size)]
    inverse = [
        _solve(square, [1.0 if i == k else 0.0 for i in range(size)]) or [0.0] * size
        for k in range(size)
    ]
    of = [coefficients.get("fixed", sum(ys) / len(ys)), *(coefficients[n] for n in names)]
    missed = [
        y - sum(a * b for a, b in zip(of, x, strict=True)) for x, y in zip(xs, ys, strict=True)
    ]
    miss = math.sqrt(sum(m * m for m in missed) / max(1, len(rows) - size))
    paid = sum(float(d["cost"]) + _export_value(d) for d in rows)
    at_average = sum(float(d["import_kwh"]) * float(d["avg_price"]) for d in rows)
    ratio = paid / at_average if at_average > 0 else 1.0
    ratios = [
        (float(d["cost"]) + _export_value(d)) / (float(d["import_kwh"]) * float(d["avg_price"]))
        for d in rows
        if float(d["import_kwh"]) > 0.5
    ]
    off = [r - ratio for r in ratios]
    return BaselineModel(
        fixed=coefficients.get("fixed", sum(ys) / len(ys)),
        per_degree_day=coefficients.get("degree_days", 0.0),
        per_solar_kwh=coefficients.get("solar", 0.0),
        weekend=coefficients.get("weekend", 0.0),
        price_ratio=ratio,
        days=len(rows),
        names=tuple(names),
        miss=miss,
        inverse=tuple(tuple(row) for row in inverse),
        seen={n: (min(v), max(v)) for n, v in columns.items() if n != "weekend"},
        ratio_miss=math.sqrt(sum(o * o for o in off) / len(off)) if off else 0.0,
    )


def _export_value(day: dict[str, Any]) -> float:
    """Cost is net of what was given back; add that back to get what was paid for import."""
    return (
        0.0
        if not day.get("export_kwh")
        else float(day["export_kwh"]) * float(day.get("avg_price") or 0.0)
    )


def expected_for(
    model: BaselineModel, day: dict[str, Any], country: str | None = None
) -> tuple[float, float] | None:
    """Expected kWh and cost of this day without HouseMind."""
    if not day.get("avg_price"):
        return None
    kwh = model.expected_kwh(
        day.get("degree_days"),
        day.get("solar_kwh"),
        _weekend(str(day["day"]), country),
        float(day.get("car_kwh") or 0.0),
    )
    cost = model.expected_cost(kwh, float(day["avg_price"])) - _export_value(day)
    return kwh, cost


def uncertainty(
    model: BaselineModel, days: list[dict[str, Any]], country: str | None = None
) -> float | None:
    """How far the expected cost of these days together may be off by itself, in money. None: their
    weather is so different from that of the first weeks that those say nothing about it."""
    if not days:
        return None
    facts = {
        "degree_days": [float(d.get("degree_days") or 0.0) for d in days],
        "solar": [float(d.get("solar_kwh") or 0.0) for d in days],
        "weekend": [1.0 if _weekend(str(d["day"]), country) else 0.0 for d in days],
    }
    for name, (low, high) in model.seen.items():
        usual, room = sum(facts[name]) / len(days), max(high - low, 0.1 * high) * BESIDE
        if not low - room <= usual <= high + room:
            return None
    size = len(model.names) + 1
    weights = [float(d.get("avg_price") or 0.0) * model.price_ratio for d in days]
    xs = [[1.0, *(facts[n][i] for n in model.names)] for i in range(len(days))]
    summed = [sum(w * x[k] for w, x in zip(weights, xs, strict=True)) for k in range(size)]
    together = sum(
        summed[i] * model.inverse[i][j] * summed[j] for i in range(size) for j in range(size)
    )
    variance = model.miss**2 * (sum(w * w for w in weights) + together)
    at_average = [
        float(d.get("baseline_kwh") or 0.0) * float(d.get("avg_price") or 0.0) for d in days
    ]
    variance += model.ratio_miss**2 * (
        sum(a * a for a in at_average) + sum(at_average) ** 2 / max(1, model.days)
    )
    return SURE * math.sqrt(max(0.0, variance))


def base_load_w(night_house_w: list[float]) -> float | None:
    """The base load: a low value of the house's own use at night (10th percentile)."""
    values = sorted(v for v in night_house_w if v > 0)
    if len(values) < 8:
        return None
    return values[len(values) // 10]
