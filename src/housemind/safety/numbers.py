"""The emergency number of the house's country (E9.18; final audit, R3-P2-08): for a fire and for
a break-in, from ``knowledge/security/emergency_numbers.yaml``. A country that is not there has no
number, and then no call button: a wrong number costs time. Read at the start, so that nothing
waits for the disk while something is on fire (E9.7)."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from housemind.knowledge.reading import forgiving, read_yaml

_LOGGER = logging.getLogger(__name__)
FILE = "emergency_numbers.yaml"
_NUMBER = re.compile(r"[0-9]{2,6}")


@dataclass(slots=True)
class EmergencyNumbers:
    fire: dict[str, str] = field(default_factory=dict)  # per country
    police: dict[str, str] = field(default_factory=dict)
    zones: dict[str, str] = field(default_factory=dict)  # a time zone that is one country

    def of(self, country: str | None, time_zone: str | None, fire: bool) -> str | None:
        """The number to call, or None: unknown here."""
        code = (country or self.zones.get(time_zone or "") or "").upper()
        return (self.fire if fire else self.police).get(code)

    def _put(self, codes: Iterable[Any], fire: Any, police: Any) -> None:
        # In a file of your own without quotes NO reads as "no", and 0101 as 65.
        for code in ("NO" if c is False else str(c).strip().upper() for c in codes):
            for kept, number in ((self.fire, fire), (self.police, police)):
                if number is None:
                    continue
                if isinstance(number, str) and _NUMBER.fullmatch(number):
                    kept[code] = number
                else:
                    _LOGGER.warning("Write it in quotes, for %s: %r", code, number)


@forgiving
def load_numbers(directories: Iterable[Path]) -> EmergencyNumbers:
    """A later folder – the administrator's own – adds a country or replaces its number."""
    found = EmergencyNumbers()
    for directory in directories:
        path = directory / FILE
        if not path.exists():
            continue
        raw = read_yaml(path) or {}
        for number, codes in (raw.get("numbers") or {}).items():
            found._put(str(codes).split(","), number, number)
        for code, own in (raw.get("apart") or {}).items():
            found._put([code], own.get("fire"), own.get("police"))
        found.zones.update({str(z): str(c) for z, c in (raw.get("time_zones") or {}).items()})
    return found
