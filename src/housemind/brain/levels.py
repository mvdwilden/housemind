"""Standen voor lampen (E5.8, E5.11, E5.12, E5.13, E5.14, E5.17, E5.25,
design 73): four standen per lamp – Gedimd, Normaal,
Helder and Maximaal – each with the brightness that feels like that stand on this lamp, and a
colour as far as the lamp can.

The brain reckons in felt percentages everywhere. The four standen are fixed points on that
scale (15, 35, 60 and 100); each lamp turns a felt percentage into its own by going straight
between its standen (B-406). The start values are those points themselves, so a lamp nobody
set does exactly what it always did.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from housemind.core.model import HouseModel, State

SETTING = "lamp_stands"  # not "light_levels": that is when it is dark enough (E4.7)
# How long each lamp waits before it goes off once its room is empty (E5.4): its own, not
# with the standen, as a group's lamps share its standen but never a wait.
WAIT_SETTING = "lamp_off_wait"
# The lamps whose standen are switched off (the administrator, 16-12-2026): HouseMind goes by
# what it learned, and what was set waits until the switch goes on again.
OFF_SETTING = "lamp_stands_off"
WAIT_MAX = 30  # minutes, as the learned wait (E5.2)
STANDS = ("dim", "normal", "bright", "full")
FELT = (15.0, 35.0, 60.0, 100.0)  # where the four standen sit on the felt scale
START = (15, 35, 60, 100)
START_COLOURS: tuple[dict[str, Any], ...] = (
    {"kelvin": 2200},  # Gedimd begins warm (E5.11)
    {"rhythm": True},
    {"rhythm": True},
    {"rhythm": True},
)
# The colours a stand may have on a lamp that can show colours: Home Assistant's own colour
# names, so the safety gate only lets a word from this row through (B-407).
COLOURS = (
    "orange",
    "red",
    "hotpink",
    "mediumpurple",
    "royalblue",
    "turquoise",
    "limegreen",
    "gold",
)
WHITE = 4000  # safety: full and white (E5.8)
KELVIN = (2200, 6500)  # what a lamp that does not say its range is taken to do
COLOUR_MODES = frozenset({"hs", "rgb", "rgbw", "rgbww", "xy"})
DIM_MODES = frozenset({"brightness", "white", "color_temp"}) | COLOUR_MODES
SOURCES = ("own", "group", "start")
# What HouseMind does with the lamp (E5.31): its standen, as it learns and the rules ask; always
# on, on one of its standen, never off; or always off: never on by itself.
KEEPS = ("stands", "on", "off")
ALWAYS_ON = "always_on"  # the skill of putting a lamp on Altijd aan back on (E5.31)


@dataclass(frozen=True, slots=True)
class Standen:
    """The standen of one lamp."""

    pct: tuple[int, ...] = START
    colour: tuple[dict[str, Any], ...] = START_COLOURS
    dim: str = "keep"  # a lamp that only goes on and off, at Gedimd: "keep" or "off" (E5.12)
    rhythm: bool = True  # follows HouseMind's own day's rhythm (E5.25)
    keep: str = "stands"  # "stands", "on" (Altijd aan) or "off" (Altijd uit) (E5.31)
    keep_stand: int = len(STANDS) - 1  # Altijd aan: on this stand, Maximaal unless chosen

    def to_json(self) -> dict[str, Any]:
        found: dict[str, Any] = {
            "pct": list(self.pct),
            "colour": [dict(c) for c in self.colour],
            "dim": self.dim,
            "rhythm": self.rhythm,
        }
        if self.keep != "stands":
            found["keep"] = self.keep
            found["keep_stand"] = self.keep_stand
        return found


def _colour(raw: Any, low: int, high: int) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    if raw.get("rhythm") is True:
        return {"rhythm": True}
    kelvin = raw.get("kelvin")
    if isinstance(kelvin, int | float) and not isinstance(kelvin, bool):
        return {"kelvin": int(max(low, min(high, round(kelvin))))}
    name = raw.get("name")
    if isinstance(name, str) and name in COLOURS:
        return {"name": name}
    return None


def from_json(raw: Any, kelvin: tuple[int, int] = KELVIN) -> Standen | None:
    """Standen from the screen or the database, checked: four percentages from 1 to 100, each
    at least the one before – all four may be 100 (E5.11) –, colours this lamp can show, and
    what HouseMind does with it (E5.31). None when it does not fit."""
    if not isinstance(raw, dict):
        return None
    pct = raw.get("pct", list(START))
    if (
        not isinstance(pct, list)
        or len(pct) != len(STANDS)
        or not all(isinstance(p, int | float) and not isinstance(p, bool) for p in pct)
    ):
        return None
    whole = tuple(round(p) for p in pct)
    if whole[0] < 1 or whole[-1] > 100 or any(b < a for a, b in pairwise(whole)):
        return None
    colours = raw.get("colour", [dict(c) for c in START_COLOURS])
    if not isinstance(colours, list) or len(colours) != len(STANDS):
        return None
    checked = [_colour(c, *kelvin) for c in colours]
    if any(c is None for c in checked):
        return None
    dim = raw.get("dim", "keep")
    if dim not in ("keep", "off"):
        return None
    keep = raw.get("keep", "stands")
    stand = raw.get("keep_stand", len(STANDS) - 1)
    if (
        keep not in KEEPS
        or isinstance(stand, bool)
        or not isinstance(stand, int)
        or not 0 <= stand < len(STANDS)
    ):
        return None
    return Standen(
        whole,
        tuple(c for c in checked if c is not None),
        dim,
        raw.get("rhythm") is not False,
        keep,
        stand,
    )


def stand_of(felt: float) -> int | None:
    """The stand a felt percentage is, when it is one of the four exactly."""
    for index, point in enumerate(FELT):
        if abs(felt - point) < 0.5:
            return index
    return None


def nearest(felt: float) -> int:
    """The stand nearest a felt percentage (E5.15); halfway goes to the softer one."""
    return min(range(len(FELT)), key=lambda index: (abs(felt - FELT[index]), index))


def between(felt: float) -> tuple[int | None, int | None]:
    """The standen a felt percentage lies between: (None, 0) below Gedimd, (i, i) on one."""
    exact = stand_of(felt)
    if exact is not None:
        return exact, exact
    if felt < FELT[0]:
        return None, 0
    for index in range(len(FELT) - 1):
        if FELT[index] < felt < FELT[index + 1]:
            return index, index + 1
    return len(FELT) - 1, len(FELT) - 1


def capability(modes: Collection[str] | None) -> str:
    """What a lamp can: ``colour``, ``white`` (warm to white), ``dim`` or ``onoff``."""
    found = set(modes or ())
    if found & COLOUR_MODES:
        return "colour"
    if "color_temp" in found:
        return "white"
    if found & DIM_MODES:
        return "dim"
    return "onoff"


def _line(points: tuple[float, ...], into: tuple[float, ...], value: float) -> float:
    """Straight between neighbouring points: ``value`` on ``points`` read on ``into``."""
    value = max(points[0], min(points[-1], value))
    for index in range(len(points) - 1):
        a, b = points[index], points[index + 1]
        if value <= b or index == len(points) - 2:
            if b == a:
                return into[index + 1]
            return into[index] + (value - a) * (into[index + 1] - into[index]) / (b - a)
    return into[-1]


class LightLevels:
    """The standen of the lamps in this house, and the working out with them."""

    def __init__(
        self,
        model: HouseModel,
        own: Mapping[str, Standen] | None = None,
        waits: Mapping[str, int] | None = None,
    ) -> None:
        self.model = model
        self.own: dict[str, Standen] = dict(own or {})
        self.waits: dict[str, int] = dict(waits or {})  # lamp → minutes (E5.4)
        self.off: set[str] = set()  # lamps and groups whose standen are switched off

    # -- the database ---------------------------------------------------------------------

    def load(self, raw: Any) -> None:
        self.own = {}
        if not isinstance(raw, dict):
            return
        for entity_id, value in raw.items():
            found = from_json(value, (1, 100000))  # the lamp's own range is checked on saving
            if found is not None:
                self.own[str(entity_id)] = found

    def dump(self) -> dict[str, Any]:
        return {e: s.to_json() for e, s in sorted(self.own.items())}

    def load_waits(self, raw: Any) -> None:
        self.waits = {}
        if isinstance(raw, dict):
            for entity_id, value in raw.items():
                minutes = wait_from(value)
                if minutes is not None:
                    self.waits[str(entity_id)] = minutes

    def dump_waits(self) -> dict[str, int]:
        return dict(sorted(self.waits.items()))

    def load_off(self, raw: Any) -> None:
        self.off = {str(e) for e in raw if isinstance(e, str)} if isinstance(raw, list) else set()

    def dump_off(self) -> list[str]:
        return sorted(self.off)

    # -- standen on or off, per lamp ------------------------------------------------------

    def _owner(self, entity_id: str) -> str:
        """Whose settings count for this lamp: the group that steers it, or the lamp itself."""
        group = self.model.steered_by.get(entity_id)
        return group if group is not None and group != entity_id else entity_id

    def active(self, entity_id: str) -> bool:
        """The standen of this lamp are on: what was set for it – its standen, Altijd aan or
        uit, its minutes before off – goes before what HouseMind learned. A lamp nobody set has
        them off; one switched off keeps what was set for later."""
        owner = self._owner(entity_id)
        if owner in self.off:
            return False
        return owner in self.own or owner in self.waits or entity_id in self.waits

    # -- how long a lamp waits before it goes off (E5.4) ---------------------------------

    def off_wait(self, entity_id: str) -> int | None:
        """The minutes this lamp waits once its room is empty, when someone set them: its own,
        or those of the group that steers it. None: the room's learned wait counts."""
        if self._owner(entity_id) in self.off:
            return None  # its standen are off: the room's learned wait counts
        return self.stored_wait(entity_id)

    def stored_wait(self, entity_id: str) -> int | None:
        """The minutes set for this lamp, also while its standen are off."""
        found = self.waits.get(entity_id)
        if found is not None:
            return found
        owner = self._owner(entity_id)
        return self.waits.get(owner) if owner != entity_id else None

    def along(self, entity_id: str, place: Collection[str]) -> int | None:
        """The minutes of the lamps around it, for a switch or plug that is a lamp and has none
        of its own (E5.33): where someone set every lamp of the place – "at once" in a bathroom
        –, the lamp behind the switch goes off with them, with the last one. It burned on for a
        minute, and a room with a lamp on is lit for whoever comes back (23-12-2026). None: its
        own minutes, or the room's learned wait. ``place``: the lamps of its room, or of the
        part of the room it is in."""
        if entity_id.startswith("light.") or self._owner(entity_id) in self.off:
            return None
        if self.off_wait(entity_id) is not None:
            return None
        waits = [
            self.off_wait(lamp)
            for lamp in place
            if lamp.startswith("light.") and self.kept(lamp) is None
        ]
        found = [wait for wait in waits if wait is not None]
        return max(found) if found and len(found) == len(waits) else None

    def wait_of(self, entity_id: str, place: Collection[str]) -> int | None:
        """The minutes that count for this lamp: its own, or those of the lamps around it."""
        own = self.off_wait(entity_id)
        return own if own is not None else self.along(entity_id, place)

    # -- what a lamp is -------------------------------------------------------------------

    def _modes(self, entity_id: str, states: Mapping[str, State] | None = None) -> list[str]:
        entity = self.model.entities.get(entity_id)
        modes = entity.capabilities.get("supported_color_modes") if entity else None
        if not modes and states is not None and (state := states.get(entity_id)) is not None:
            modes = state.attributes.get("supported_color_modes")
        return [str(m) for m in modes or ()]

    def can(self, entity_id: str) -> str:
        return capability(self._modes(entity_id))

    def kelvin(self, entity_id: str) -> tuple[int, int]:
        """The warmest and the whitest this lamp can show."""
        entity = self.model.entities.get(entity_id)
        caps = entity.capabilities if entity else {}
        low, high = caps.get("min_color_temp_kelvin"), caps.get("max_color_temp_kelvin")
        if isinstance(low, int | float) and isinstance(high, int | float) and low < high:
            return int(low), int(high)
        return KELVIN

    # -- which standen count --------------------------------------------------------------

    def of(self, entity_id: str) -> tuple[Standen, str, str | None]:
        """The standen of a lamp, where they come from, and the lamp they come from: its own,
        else the start (B-406, B-507). Never another lamp's: a lamp of the same make does not
        lend its standen (the administrator's choice of 29-11-2026). Only a lamp that a group
        steers has the standen of that group, whatever they are: HouseMind switches the group,
        never that lamp by itself (E3.29). Standen switched off count as none."""
        found, source, origin = self.stored(entity_id)
        if source != "start" and self._owner(entity_id) in self.off:
            return Standen(), "start", origin
        return found, source, origin

    def stored(self, entity_id: str) -> tuple[Standen, str, str | None]:
        """As ``of``, also while the standen are off: what the window shows and keeps."""
        group = self.model.steered_by.get(entity_id)
        if group is not None and group != entity_id:
            found = self.own.get(group)
            return (found, "group", group) if found is not None else (Standen(), "start", group)
        found = self.own.get(entity_id)
        if found is not None:
            return found, "own", entity_id
        return Standen(), "start", None

    def standen(self, entity_id: str) -> Standen:
        return self.of(entity_id)[0]

    def has_stands(self, entity_id: str) -> bool:
        """The standen of this lamp are on – its own or its group's (E5.15, E5.36): then every
        rule takes one of the four, as they are set, and nothing learned goes before them. With
        only the minutes set, the four are the start values its window shows (B-642)."""
        return self.active(entity_id)

    def follows_rhythm(self, entity_id: str) -> bool:
        return self.standen(entity_id).rhythm

    def dim_off(self, entity_id: str) -> bool:
        return self.standen(entity_id).dim == "off"

    def kept(self, entity_id: str) -> str | None:
        """Altijd aan ("on") or Altijd uit ("off") for this lamp, its own or its group's
        (E5.31); None when HouseMind goes by its standen."""
        keep = self.standen(entity_id).keep
        return keep if keep != "stands" else None

    def kept_on(self) -> dict[str, int]:
        """The lamps on Altijd aan, each with its stand (E5.31): the lamps and groups that have
        their own standen – a lamp a group steers goes with its group."""
        return {
            e: s.keep_stand
            for e, s in sorted(self.own.items())
            if s.keep == "on" and e not in self.off
        }

    # -- the working out ------------------------------------------------------------------

    def real(self, entity_id: str, felt: float) -> int:
        """A felt percentage on this lamp."""
        pct = self.standen(entity_id).pct
        if pct == START:
            return max(1, min(100, round(felt)))
        value = _line((0.0, *FELT), (0.0, *(float(p) for p in pct)), float(felt))
        return max(1, min(100, round(value)))

    def felt(self, entity_id: str, real: float) -> float:
        """What this lamp's own percentage feels like on the scale of the brain. Standen with
        the same percentage: the brightest of them, so a lamp at 100% with all four at 100%
        is Maximaal, not Gedimd (E5.11)."""
        pct = self.standen(entity_id).pct
        if pct == START:
            return float(real)
        for index in range(len(pct) - 1, -1, -1):
            if abs(float(real) - pct[index]) < 0.5:
                return FELT[index]
        return round(_line((0.0, *(float(p) for p in pct)), (0.0, *FELT), float(real)), 1)

    def colour_data(
        self,
        entity_id: str,
        stand: int,
        allowed: Collection[str],
        rhythm_kelvin: float | None = None,
        fallback_kelvin: float | None = None,
    ) -> dict[str, Any]:
        """The colour of a stand on this lamp, as far as it may be told (B-407): a fixed colour
        first, else the day's rhythm, else what the rule says."""
        colour = self.standen(entity_id).colour[stand]
        can = self.can(entity_id)
        if "name" in colour and can == "colour" and "color_name" in allowed:
            return {"color_name": colour["name"]}
        kelvin: float | None
        if "kelvin" in colour:
            kelvin = float(colour["kelvin"])
        else:
            kelvin = rhythm_kelvin if rhythm_kelvin is not None else fallback_kelvin
        if kelvin is None or "color_temp_kelvin" not in allowed:
            return {}
        low, high = self.kelvin(entity_id)
        return {"color_temp_kelvin": int(max(low, min(high, round(kelvin))))}

    def stand_data(
        self,
        entity_id: str,
        stand: int,
        allowed: Collection[str],
        rhythm_kelvin: float | None = None,
        fallback_kelvin: float | None = None,
    ) -> dict[str, Any]:
        """What a lamp is told for one of its standen: its own brightness and colour."""
        data: dict[str, Any] = {}
        if "brightness_pct" in allowed:
            data["brightness_pct"] = self.real(entity_id, FELT[stand])
        data.update(self.colour_data(entity_id, stand, allowed, rhythm_kelvin, fallback_kelvin))
        return data


def colour_now(attributes: Mapping[str, Any], allowed: Collection[str]) -> dict[str, Any]:
    """The colour a lamp shows now, as far as it may be told it again (E5.3): its kelvin in
    colour temperature mode, else its hue and saturation. Empty when it cannot be given back."""
    mode = attributes.get("color_mode")
    hs = attributes.get("hs_color")
    kelvin = attributes.get("color_temp_kelvin")
    if (
        mode != "color_temp"
        and "hs_color" in allowed
        and isinstance(hs, list | tuple)
        and len(hs) == 2
        and all(isinstance(v, int | float) and not isinstance(v, bool) for v in hs)
    ):
        return {"hs_color": [round(float(hs[0]), 1), round(float(hs[1]), 1)]}
    if (
        "color_temp_kelvin" in allowed
        and isinstance(kelvin, int | float)
        and not isinstance(kelvin, bool)
    ):
        return {"color_temp_kelvin": int(kelvin)}
    return {}


def wait_from(raw: Any) -> int | None:
    """Whole minutes from 0 to WAIT_MAX, from the screen or the database; None otherwise."""
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        return None
    minutes = round(raw)
    return minutes if 0 <= minutes <= WAIT_MAX and abs(raw - minutes) < 1e-9 else None


def white(entity_id: str, levels: LightLevels | None, allowed: Collection[str]) -> dict[str, Any]:
    """Full and white for safety (E5.8): white only where the lamp can show it."""
    data: dict[str, Any] = {}
    if "brightness_pct" in allowed:
        data["brightness_pct"] = 100
    if "color_temp_kelvin" in allowed:
        low, high = levels.kelvin(entity_id) if levels is not None else KELVIN
        data["color_temp_kelvin"] = max(low, min(high, WHITE))
    return data
