"""The expected sun at one moment (E8.1), from the hours Home Assistant's solar forecast gives.

Such an hour begins at a whole hour of the house's own clock. In India, or in the south of
Australia, that is half past in UTC, in Nepal a quarter to (audit P3-01); a forecast may also go
per half hour. So the forecast itself says when each stretch begins and how long it is.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta

HOUR = timedelta(hours=1)


def watts_at(forecast: Mapping[datetime, float], moments: Iterable[datetime]) -> list[float | None]:
    """The expected power of the sun (W) at each moment; None where the forecast says nothing."""
    hours = {start.astimezone(UTC): wh for start, wh in forecast.items()}
    starts = sorted(hours)
    out: list[float | None] = []
    for moment in moments:
        i = bisect_right(starts, moment) - 1
        if i < 0 or moment - starts[i] >= HOUR:
            out.append(None)
            continue
        length = min(HOUR, starts[i + 1] - starts[i]) if i + 1 < len(starts) else HOUR
        out.append(hours[starts[i]] * (HOUR / length))
    return out
