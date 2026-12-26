"""The words of ``knowledge/naming.yaml`` (E14.3): what HouseMind needs to see that a name, a
label or a category in Home Assistant could be clearer."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from housemind.knowledge.reading import forgiving, read_yaml
from housemind.knowledge.words import plain


@dataclass(slots=True)
class Group:
    """One of the groups things are ordered in: light, covers, climate …"""

    parts: tuple[str, ...] = ()
    icon: str | None = None
    words: set[str] = field(default_factory=set)


@dataclass(slots=True)
class NamingWords:
    not_short: set[str] = field(default_factory=set)
    units: set[str] = field(default_factory=set)
    joining: dict[str, set[str]] = field(default_factory=dict)
    groups: dict[str, Group] = field(default_factory=dict)
    energy: set[str] = field(default_factory=set)

    def group_of(self, part: str) -> str | None:
        """The group a part of the house belongs to."""
        return next((key for key, group in self.groups.items() if part in group.parts), None)

    def group_named(self, name: str) -> str | None:
        """The group a label or category of the house says by its name; None for none or two."""
        said = f" {plain(name)} "
        found = {
            key for key, group in self.groups.items() if any(f" {w} " in said for w in group.words)
        }
        return found.pop() if len(found) == 1 else None


@forgiving
def load_naming_words(directories: Iterable[Path]) -> NamingWords:
    """The words of every knowledge folder together (a house may add its own)."""
    words = NamingWords()
    for directory in directories:
        path = directory / "naming.yaml"
        if not path.is_file():
            continue
        raw: dict[str, Any] = read_yaml(path)
        words.not_short |= {str(w).lower() for w in raw.get("not_short") or ()}
        words.units |= {str(w).lower() for w in raw.get("units") or ()}
        words.energy |= {plain(str(w)) for w in raw.get("energy") or ()}
        for language, small in (raw.get("joining") or {}).items():
            words.joining.setdefault(str(language), set()).update(str(w).lower() for w in small)
        for key, spec in (raw.get("groups") or {}).items():
            group = words.groups.setdefault(str(key), Group())
            group.parts = tuple(dict.fromkeys((*group.parts, *(spec.get("parts") or ()))))
            group.icon = spec.get("icon") or group.icon
            group.words |= {plain(str(w)) for w in spec.get("words") or ()}
    return words
