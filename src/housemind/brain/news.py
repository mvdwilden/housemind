"""What is new, per level (E18.6, QA 2 M-36): nothing on Carefree – it just works –, one
sentence on Informed, and a short list on Involved and Expert, in the person's own language.
Once per version, until the person has read it. The full change list, in English, stays in
Home Assistant's app store (E13.11): for one version it can be hundreds of lines.

The words live in ``knowledge/news/<language>.yaml``, per version: ``one`` and ``list``. A line
of the list may name a fact of this house, such as ``{devices}``; without that fact the line is
left out.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from string import Formatter
from typing import Any

from housemind.knowledge.reading import forgiving, read_yaml


@forgiving
def load(knowledge: list[Path]) -> dict[str, dict[str, dict[str, Any]]]:
    """Per language, per version: what is new."""
    news: dict[str, dict[str, dict[str, Any]]] = {}
    for folder in knowledge:
        for path in sorted((folder / "news").glob("*.yaml")):
            raw = read_yaml(path)
            news.setdefault(path.stem, {}).update({str(k): v for k, v in raw.items()})
    return news


def view(
    news: dict[str, dict[str, dict[str, Any]]],
    lang: str,
    level: int,
    version: str,
    facts: Mapping[str, str] | None = None,
) -> dict[str, Any] | None:
    """What one person sees, by level; None when there is nothing for them. ``facts`` fill the
    lines that name something of this house (E4.20: which devices HouseMind may now operate)."""
    if level <= 1:
        return None
    entry = news.get(lang, {}).get(version) or news.get("en", {}).get(version)
    if not entry:
        return None
    out: dict[str, Any] = {"version": version}
    if level == 2:
        out["one"] = str(entry.get("one", ""))
    else:
        out["list"] = [
            line for item in entry.get("list", []) if (line := _filled(str(item), facts or {}))
        ]
    return out


def _filled(line: str, facts: Mapping[str, str]) -> str | None:
    """The line with this house's facts in it, or None when one of them is not there."""
    names = [name for _, name, _, _ in Formatter().parse(line) if name]
    if not names:
        return line
    if not all(facts.get(name) for name in names):
        return None
    return line.format_map({name: facts[name] for name in names})
