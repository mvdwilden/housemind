"""Prices per quarter of an hour from a price entity that is already in Home Assistant (E8.1).

Many price integrations put today's and tomorrow's prices in attributes: as lists of items with a
time and a value, as a list with only the 24 (or 96) values of a day, or as times with a value –
each with their own key names and units. HouseMind reads any such form generically (no brands)
and normalises to currency per kWh, per quarter of an hour. Home Assistant's own integrations
give the coming prices only as the answer of an action: which, stands in ``price_actions.yaml``
(audit P1-20).

What looks like a list of prices is only taken as one when it can be one: a price per kWh that
no house ever paid, or a list that does not agree with the price of now, is left alone.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any

from housemind.core.model import State
from housemind.energy import money
from housemind.knowledge.reading import forgiving, read_yaml

QUARTER = timedelta(minutes=15)
HOUR = timedelta(hours=1)
START_KEYS = ("start", "start_time", "startsAt", "starts_at", "from", "time", "datetime", "begin")
END_KEYS = ("end", "end_time", "endsAt", "ends_at", "till", "until", "to")
VALUE_KEYS = (
    "value",
    "price",
    "total",
    "price_per_kwh",
    "electricity_price",
    "marketPrice",
    "market_price",
    "energy_price",
    "value_inc_vat",
    "per_kwh",
)
# Euro per kWh: more than any household ever paid for one, also on the wildest day of the market.
# Above it a number is something else, or in another unit than it says.
MOST = 10.0


@dataclass(frozen=True, slots=True)
class PriceSlot:
    start: datetime
    end: datetime
    price: float  # currency per kWh


def unit_factor(unit: str | None, currency: str | None = None) -> float:
    """Factor from the entity's unit to currency per kWh (ct/kWh, öre/kWh, €/MWh …)."""
    u = (unit or "").lower().replace(" ", "")
    factor = 1.0
    if "mwh" in u:
        factor = 1 / 1000
    elif "kwh" not in u and u.endswith("/wh"):
        factor = 1000.0
    if money.is_hundredth(unit, currency):
        factor /= 100
    return factor


def _time(value: Any, now: datetime | None = None) -> datetime | None:
    """A moment; one without a time zone is in the house's own time."""
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str) and len(value) >= 10:  # "24" or "0.21" is no moment
        try:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if moment.tzinfo:
        return moment
    return moment.replace(tzinfo=now.tzinfo if now is not None and now.tzinfo else UTC)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        return float(value)
    except ValueError:
        return None


Row = tuple[datetime, datetime | None, float]  # from, until (if it says so), as it is written


def rows_of(
    items: list[Any], starts: tuple[str, ...], prices: tuple[str, ...], now: datetime
) -> list[Row]:
    """The rows of a list whose names are known; what lacks a time or a price is left out."""
    out: list[Row] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        start = next((t for k in starts if (t := _time(item.get(k), now)) is not None), None)
        price = next((p for k in prices if (p := _number(item.get(k))) is not None), None)
        if start is not None and price is not None:
            end = next((t for k in END_KEYS if (t := _time(item.get(k), now)) is not None), None)
            out.append((start, end, price))
    return out


def _row(
    item: dict[str, Any], keys: tuple[str, ...], now: datetime | None
) -> tuple[Row, bool] | None:
    """One item of a list: when, and the price – by the names integrations use for it, else by
    what it is: the only number next to a time. And whether a name said it is the price."""
    times = {k: found for k, v in item.items() if (found := _time(v, now)) is not None}
    if not times:
        return None
    start = next((times[k] for k in START_KEYS if k in times), None)
    end = next((times[k] for k in END_KEYS if k in times), None)
    if start is None:
        start = min(times.values())
    if end is None and len(times) > 1:
        end = max(times.values())
    for key in keys:
        if key in item and (price := _number(item[key])) is not None:
            return (start, end, price), True
    numbers = [
        float(v) for v in item.values() if isinstance(v, int | float) and not isinstance(v, bool)
    ]
    return ((start, end, numbers[0]), False) if len(numbers) == 1 else None


def _rows(value: Any, keys: tuple[str, ...], now: datetime | None) -> tuple[list[Row], bool]:
    """The rows of one list of items, or of times with a value, and whether names said so."""
    if isinstance(value, dict):
        found = [(_time(k, now), _number(v)) for k, v in value.items()]
        if not found or any(t is None or v is None for t, v in found):
            return [], False
        return [(t, None, v) for t, v in found if t is not None and v is not None], False
    if not isinstance(value, list) or not value or not isinstance(value[0], dict):
        return [], False
    read = [_row(item, keys, now) for item in value if isinstance(item, dict)]
    known = [row for row in read if row is not None]
    named = [row for row, by_name in known if by_name]
    return (named, True) if named else ([row for row, _ in known], False)


def _day(values: list[Any], day: datetime) -> list[Row]:
    """The values of one whole day without times: per hour, half hour or quarter – 23 or 25
    hours when the clock changes. Any other number of values is no day of prices."""
    begin = datetime.combine(day.date(), time(0), tzinfo=day.tzinfo).astimezone(UTC)
    after = datetime.combine(day.date() + timedelta(days=1), time(0), tzinfo=day.tzinfo)
    hours = round((after.astimezone(UTC) - begin) / HOUR)
    if not hours or len(values) % hours or len(values) // hours not in (1, 2, 4):
        return []
    step = HOUR / (len(values) // hours)
    out: list[Row] = []
    for i, value in enumerate(values):
        if isinstance(value, int | float) and not isinstance(value, bool):
            out.append((begin + i * step, begin + (i + 1) * step, float(value)))
        elif value is not None:
            return []
    return out


_HOUR_KEY = re.compile(r"^(.*?)(\d{2})h$")  # "price_08h", "price_next_day_08h"


def _whole_days(attributes: dict[str, Any], now: datetime | None) -> list[Row]:
    """A day of values without a time: the attribute's name says which day it is."""
    if now is None:
        return []
    days: dict[str, list[Any]] = {
        k: v for k, v in attributes.items() if isinstance(v, list) and len(v) >= 23
    }
    hours: dict[str, dict[int, Any]] = {}
    for key, value in attributes.items():
        if (found := _HOUR_KEY.match(key)) is not None and _number(value) is not None:
            hours.setdefault(found[1], {})[int(found[2])] = value
    for stem, by_hour in hours.items():  # one attribute per hour
        if len(by_hour) >= 23:
            days[stem or "today"] = [by_hour.get(h) for h in range(24)]
    out: list[Row] = []
    for key, values in days.items():
        if "tomorrow" in key.lower() or "next_day" in key.lower():
            out += _day(values, now + timedelta(days=1))
        elif "today" in key.lower() or key in hours:
            out += _day(values, now)
    return out


def slots_of(rows: Iterable[Row], factor: float) -> list[PriceSlot]:
    """In time order; an item without an end ends where the next one begins."""
    found = {start: (end, price * factor) for start, end, price in rows}
    starts = sorted(found)
    gaps = sorted(b - a for a, b in itertools.pairwise(starts) if b > a)
    step = gaps[len(gaps) // 2] if gaps else HOUR
    slots = []
    for i, start in enumerate(starts):
        end, price = found[start]
        if end is None or end <= start:
            end = starts[i + 1] if i + 1 < len(starts) else start + step
        slots.append(PriceSlot(start, end, price))
    return slots


def _near(slots: list[PriceSlot], now: datetime) -> list[float]:
    """The prices around now: the entity may follow its own list a little later."""
    return [s.price for s in slots if s.start - QUARTER <= now < s.end + QUARTER]


def possible(slots: list[PriceSlot], euro: float = 1.0) -> bool:
    """These can be prices per kWh, in a currency of which ``euro`` make one euro."""
    return bool(slots) and all(abs(s.price) <= MOST * euro for s in slots)


def agrees(slots: list[PriceSlot], price: float | None, now: datetime, euro: float = 1.0) -> bool:
    """The list says about the same for now as the entity itself; also when one of the two does
    not know now."""
    near = _near(slots, now)
    if price is None or not near:
        return True
    return min(abs(p - price) for p in near) <= max(0.02 * euro, 0.1 * abs(price))


def _far_off(slots: list[PriceSlot], price: float | None, now: datetime, euro: float) -> bool:
    """The list is in another unit than the entity: tens of times its price of now."""
    near = _near(slots, now)
    if price is None or not near or abs(price) < 0.01 * euro:
        return False
    return min(abs(p) for p in near) > 30 * abs(price)


def parse_series(
    state: State | None, now: datetime | None = None, currency: str | None = None
) -> list[PriceSlot]:
    """All price slots found in the attributes of a price entity, in time order. ``now`` in the
    house's own time, for a day of values without times; with it, a list is also held against
    the price of now."""
    if state is None or not state.attributes:
        return []
    euro = money.per_euro(currency or "EUR")
    factor = unit_factor(state.attributes.get("unit_of_measurement"), currency)
    price = current_price(state, currency)
    named: list[Row] = []
    others: list[list[Row]] = []
    for value in state.attributes.values():
        rows, by_name = _rows(value, VALUE_KEYS, now)
        if by_name:
            named += rows
        elif rows:
            others.append(rows)
    if named:
        slots = slots_of(named, factor)
        if possible(slots, euro) and not (now and _far_off(slots, price, now, euro)):
            return slots
    # Nothing called a price: what can be nothing else, and says the same as the entity.
    others.append(_whole_days(state.attributes, now or state.last_changed))
    found: list[PriceSlot] = []
    for rows in others:
        slots = slots_of(rows, factor)
        if not possible(slots, euro) or (now and not agrees(slots, price, now, euro)):
            continue
        if not found or slots[0].start >= found[-1].end or slots[-1].end <= found[0].start:
            found = sorted([*found, *slots], key=lambda s: s.start)  # today, and tomorrow
    if now and price is not None and not _near(found, now):
        return []  # only of another day, and nothing to hold it against
    return found


def current_price(state: State | None, currency: str | None = None) -> float | None:
    """The price of now, as the entity itself says it; a price that cannot be is none."""
    if state is None:
        return None
    try:
        price = float(state.state)
    except ValueError:
        return None
    price *= unit_factor(state.attributes.get("unit_of_measurement"), currency)
    return price if abs(price) <= MOST * money.per_euro(currency or "EUR") else None


def quarter_floor(moment: datetime) -> datetime:
    return moment.replace(minute=moment.minute - moment.minute % 15, second=0, microsecond=0)


def per_quarter(
    slots: list[PriceSlot], start: datetime, quarters: int, fallback: float | None
) -> list[float | None]:
    """A price for every quarter from ``start``; unknown quarters use ``fallback``."""
    out: list[float | None] = []
    index = 0
    for q in range(quarters):
        moment = start + q * QUARTER
        while index < len(slots) and slots[index].end <= moment:
            index += 1
        if index < len(slots) and slots[index].start <= moment < slots[index].end:
            out.append(slots[index].price)
        else:
            out.append(fallback)
    return out


# -- what is in the price (E8.19, B-153) -----------------------------------------------------


@dataclass(frozen=True, slots=True)
class PriceWords:
    """From the knowledge files: the attributes and name words that say what a price holds."""

    extra_costs: tuple[str, ...] = ()
    vat: tuple[str, ...] = ()
    names: dict[str, tuple[str, ...]] = field(default_factory=dict)


@forgiving
def load_price_words(directories: Iterable[Path]) -> PriceWords:
    extra: list[str] = []
    vat: list[str] = []
    names: dict[str, list[str]] = {}
    for directory in directories:
        path = directory / "price_basis.yaml"
        if not path.exists():
            continue
        raw = read_yaml(path)
        extra += [str(k) for k in raw.get("extra_costs") or []]
        vat += [str(k) for k in raw.get("vat") or []]
        for kind, words in (raw.get("names") or {}).items():
            names.setdefault(str(kind), []).extend(str(w).lower() for w in words or [])
    return PriceWords(tuple(extra), tuple(vat), {k: tuple(v) for k, v in names.items()})


@dataclass(frozen=True, slots=True)
class PriceBasis:
    """What the integration says is in its price. ``kind``: "all_in" (energy tax and VAT in it),
    "market" (the bare market price), "no_extra" (nothing added to the market price; about VAT
    it says nothing unless ``vat`` is set), "extra" (costs were added), or "unknown"."""

    kind: str = "unknown"
    vat: bool | None = None


def _named(text: str, words: tuple[str, ...]) -> bool:
    return any(word and word in text for word in words)


def price_basis(state: State | None, words: PriceWords) -> PriceBasis:
    """Only what the price entity states – in its attributes or in its own name."""
    if state is None:
        return PriceBasis()
    attrs = state.attributes
    vat = next((attrs[k] for k in words.vat if isinstance(attrs.get(k), bool)), None)
    name = f"{attrs.get('friendly_name') or ''} {state.entity_id}".lower().replace("_", " ")
    if _named(name, words.names.get("all_in", ())):
        return PriceBasis("all_in", True if vat is None else vat)
    if _named(name, words.names.get("market", ())):
        return PriceBasis("market", vat)
    extra = next(
        (
            attrs[k]
            for k in words.extra_costs
            if isinstance(attrs.get(k), int | float) and not isinstance(attrs.get(k), bool)
        ),
        None,
    )
    if extra is not None:
        return PriceBasis("extra" if extra > 0 else "no_extra", vat)
    return PriceBasis("unknown", vat)
