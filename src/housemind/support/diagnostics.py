"""The diagnostics package (E18.15): one button, to share when something is wrong.

It holds versions, how much HouseMind knows and does (counts only), house settings without
anything secret, and the last warnings and errors – with every device, room, person and
address replaced by a neutral label. No names, no history of the house, no keys (E15.4, E15.9).
"""

from __future__ import annotations

import contextlib
import logging
import platform
import re
from collections import deque
from collections.abc import Iterable
from typing import Any

from housemind.ai.privacy import IPV6, MAC
from housemind.knowledge.words import fold

ENTITY = re.compile(r"\b([a-z_]+)\.([a-z0-9_]+)\b")
# In this order: what a longer one holds is not looked for again (E18.15, audit P2-36).
PATTERNS = (
    (re.compile(r"\b(?:https?|wss?)://\S+"), "<link>"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "<email>"),
    (re.compile(r"\b(?:sk|pk|key|token|bearer)[-_ ][\w.-]{8,}|\beyJ[\w.-]+", re.I), "<key>"),
    (re.compile(r"(?i)(?<=\bhost )\[?[\w.:%-]+\]?"), "<address>"),
    (
        re.compile(
            r"(?i)\b[\w-]+(?:\.[\w-]+)*\.(?:local|lan|home|internal|arpa|casa|org|net|com)\b"
        ),
        "<address>",
    ),
    (MAC, "<address>"),
    (IPV6, "<address>"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "<address>"),
    # A file of the house – those of HouseMind itself say where something went wrong.
    (re.compile(r"(?<![\w<])(?!\S*/(?:site-packages|src/housemind)/)(?:/[\w.@+-]+){2,}"), "<file>"),
    (re.compile(r"-?\b\d{1,3}\.\d{4,}\b"), "<number>"),  # where the house is
)
# After the entities, which are longer and get a number of their own.
LATER = (
    (re.compile(r"\bmobile_app_\w+"), "mobile_app_<name>"),
    (re.compile(r"\b(?=\w*\d)[A-Za-z0-9_-]{24,}\b"), "<key>"),
)
KEEP = {"housemind", "asyncio", "aiohttp", "logging", "json", "yaml"}  # module names


class RecentLog(logging.Handler):
    """Keeps the last warnings and errors in memory (never written anywhere else)."""

    def __init__(self, size: int = 300) -> None:
        super().__init__(level=logging.WARNING)
        self.records: deque[str] = deque(maxlen=size)

    def emit(self, record: logging.LogRecord) -> None:
        with contextlib.suppress(Exception):  # a log handler must never fail
            self.records.append(self.format(record))


RECENT = RecentLog()
RECENT.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))


def _names(names: Iterable[str]) -> re.Pattern[str]:
    """Every name, also as Home Assistant writes it in an id ("iphone_van_anna")."""
    every = {n.strip() for n in names if n and len(n.strip()) >= 2}
    every |= {re.sub(r"[\W_]+", "_", fold(n)).strip("_") for n in every}
    longest = sorted((n for n in every if len(n) >= 2), key=len, reverse=True)
    if not longest:
        return re.compile(r"(?!)")
    found = "|".join(re.escape(n) if len(n) > 2 else f"(?-i:{re.escape(n)})" for n in longest)
    return re.compile(rf"(?<![^\W_])(?:{found})(?![^\W_])", re.IGNORECASE)


def anonymise(text: str, names: list[str]) -> str:
    """Replace device ids, names, addresses and links by neutral labels."""
    labels: dict[str, str] = {}

    def entity(match: re.Match[str]) -> str:
        domain, rest = match.group(1), match.group(0)
        if domain in KEEP or domain.startswith("housemind") or match.group(2) == "py":
            return rest
        if rest not in labels:
            labels[rest] = f"{domain}.device_{len(labels) + 1}"
        return labels[rest]

    for pattern, instead in PATTERNS:
        text = pattern.sub(instead, text)
    text = ENTITY.sub(entity, text)
    for pattern, instead in LATER:
        text = pattern.sub(instead, text)
    return _names(names).sub("<name>", text)


def package(facts: dict[str, Any], names: list[str]) -> dict[str, Any]:
    return {
        "python": platform.python_version(),
        **facts,
        "log": [anonymise(line, names) for line in RECENT.records],
    }
