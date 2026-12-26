"""Which weather the house goes by (E10.11, E11.54).

Many houses have more than one weather source, and they do not always agree: one said "pouring"
every day, with no rain at all (18-12-2026). HouseMind chooses one that agrees with itself
(``VestaPart._weather_source``) and everything goes by that one: the briefing, the drawn house,
the robot mower, the word about an open window in the rain and the energy plan. Before the
choice is made, or when the chosen one says nothing, it is the first by name that does.
"""

from __future__ import annotations

from collections.abc import Mapping

from housemind.core.model import State

NOTHING = ("unknown", "unavailable", "")
# Rain or worse now: a window open, a mower that waits.
RAIN = frozenset({"rainy", "pouring", "lightning-rainy", "snowy-rainy", "hail"})
WET = RAIN | {"snowy"}  # not for a robot mower either


def sources(states: Mapping[str, State], chosen: str | None = None) -> list[str]:
    """The weather sources of the house, the chosen one first."""
    return sorted((e for e in states if e.startswith("weather.")), key=lambda e: (e != chosen, e))


def weather_now(states: Mapping[str, State], chosen: str | None = None) -> State | None:
    """What the weather is, from the source the house goes by."""
    return next(
        (states[e] for e in sources(states, chosen) if states[e].state not in NOTHING), None
    )
