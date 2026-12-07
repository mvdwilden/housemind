"""Day types (E3.43) and daylight (H3.1)."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from functools import lru_cache

import holidays

SATURDAY_SUNDAY = frozenset({5, 6})


class DayType(StrEnum):
    WORKDAY = "workday"
    FREE = "free"  # the weekend of the country
    HOLIDAY = "holiday"
    DEVIANT = "deviant"  # e.g. working from home or ill: not learned as the normal pattern


@lru_cache(maxsize=32)
def _holidays(country: str, year: int) -> holidays.HolidayBase:
    try:
        return holidays.country_holidays(country, years=year)
    except NotImplementedError:
        return holidays.HolidayBase()


def weekend(country: str | None, year: int) -> frozenset[int]:
    """The free days of the week, Monday 0: Saturday and Sunday, or the country's own – Friday
    and Saturday in a good part of the world."""
    found = getattr(_holidays(country.upper(), year), "weekend", None) if country else None
    return frozenset(found) if found else SATURDAY_SUNDAY


def is_weekend(day: date, country: str | None) -> bool:
    return day.weekday() in weekend(country, day.year)


def day_type(day: date, country: str | None) -> DayType:
    if country and day in _holidays(country.upper(), day.year):
        return DayType.HOLIDAY
    return DayType.FREE if is_weekend(day, country) else DayType.WORKDAY


def time_bucket(moment: datetime, minutes: int = 30) -> str:
    """The 30-minute time slot used for learning (B-08), e.g. ``"18:30"``."""
    slot = (moment.hour * 60 + moment.minute) // minutes * minutes
    return f"{slot // 60:02d}:{slot % 60:02d}"


def is_dark(sun_elevation: float | None, lux: float | None, lux_threshold: float = 40.0) -> bool:
    """Dark enough for light: a light sensor wins over the sun position."""
    if lux is not None:
        return lux < lux_threshold
    if sun_elevation is not None:
        return sun_elevation < 3.0
    return False
