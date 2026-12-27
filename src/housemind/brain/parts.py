"""Parts on and off (E4.3, E13.8, B-320 – B-326): one list, per part Uit, Observeren,
Voorstellen or Autonoom. It replaces "Hoe ver HouseMind mag gaan" and the experimental ticks.

Off is asleep: HouseMind does nothing with the part – no acting, no proposals, no notices – and
does not learn from it. What it learned stays as it was, without fading; on again, it goes on
where it was. The emergency reactions are no part: they always work (E9.7).
"""

from __future__ import annotations

from typing import Any

from housemind.brain.household import EXPERIMENTAL

__all__ = [
    "ALL",
    "CORE",
    "EXPERIMENTAL",
    "HA_DOMAINS",
    "MESSAGES",
    "PLAIN",
    "STATES",
    "default",
    "from_before",
    "kinds",
    "merged",
    "pause_keys",
]

STATES = ("off", "observe", "propose", "autonomous")
CORE = ("lighting", "covers", "climate", "air", "water", "energy")
ALL = CORE + EXPERIMENTAL
# The Home Assistant domains of the parts HouseMind always limited per domain (E4.1).
HA_DOMAINS = {"lighting": ("light",), "covers": ("cover",), "climate": ("climate",)}
# The parts a device belongs to by what it is, also when no skill asked (E4.3).
PLAIN = ("lighting", "covers", "climate", "air", "water")


# These only give messages: nothing to learn or to take over, so on or off (E11.64).
MESSAGES = ("household", "care")


# Under which names a pause of a part is kept (E4.33): Home Assistant's kinds of its devices,
# and the part itself for what they do not say, such as an extractor on a switch.
_PAUSED = {
    "lighting": ("light",),
    "covers": ("cover",),
    "climate": ("climate", "water_heater"),
    "air": ("air", "fan", "humidifier"),
    "media": ("media", "media_player"),
    "cleaning": ("cleaning", "vacuum"),
    "garden": ("garden", "lawn_mower"),
}


def pause_keys(part: str | None) -> tuple[str, ...]:
    return _PAUSED.get(part, (part,)) if part else ()


def kinds(part: str | None) -> tuple[str, ...]:
    """Home Assistant's kinds of a part's devices; none where the part has no kind of its own
    (energy, water)."""
    return tuple(k for k in _PAUSED.get(part or "", ()) if k != part or k == "climate")


def default(part: str) -> str:
    """A core part is on without a limit; an experimental part is off until it is chosen."""
    return "off" if part in EXPERIMENTAL else "autonomous"


def from_before(caps: dict[str, Any], experimental: list[Any]) -> dict[str, str]:
    """The list from the settings of before: the limit per Home Assistant domain, and the
    experimental parts that were ticked (B-320)."""
    chosen = {str(d) for d in experimental}
    out = {part: default(part) for part in ALL}
    for part, domains in HA_DOMAINS.items():
        steps = [str(caps[d]) for d in domains if str(caps.get(d)) in STATES]
        if steps:
            out[part] = min(steps, key=STATES.index)
    for part in EXPERIMENTAL:
        out[part] = "autonomous" if part in chosen else "off"
    return out


def merged(current: dict[str, str], change: Any, expert: bool) -> dict[str, str]:
    """A change to the list, as far as it is allowed: known parts and states only, and off
    for a core part only by an Expert administrator (E4.3)."""
    out = {part: current.get(part, default(part)) for part in ALL}
    if not isinstance(change, dict):
        return out
    for part, state in change.items():
        if part not in out or state not in STATES:
            continue
        if state == "off" and part in CORE and not expert:
            continue
        out[part] = state
    return out
