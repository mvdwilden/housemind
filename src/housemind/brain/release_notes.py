"""Before an update of Home Assistant (E14.16, design 150): what its public release notes call
'backward-incompatible changes', laid beside the integrations of this house.

Only reading public text: nothing about the house goes out (E15.2). The monthly release post
of Home Assistant holds a section 'Backward-incompatible changes' with one block per change:

    {% details "Mealie" %}
    The `mealie` integration now requires Mealie version 2 or later.
    ([@someone] - [#153203]) ([mealie docs])
    {% enddetails %}

The ``([mealie docs])`` links name the integrations it is about. Patch releases seldom have such
changes and their notes have no such section; only the monthly versions are read, and the
screen says so."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Where the notes are. The GitHub release of a monthly version holds only the link to its post;
# the post's own text is in the website's public repository.
RELEASE_API = "https://api.github.com/repos/home-assistant/core/releases/tags/{version}"
POST_SOURCE = (
    "https://raw.githubusercontent.com/home-assistant/home-assistant.io/current/source/_posts/"
    "{year}-{month}-{day}-release-{tag}.markdown"
)
MAX_POST = 2 * 1024 * 1024  # bytes: a post is about 50 kB
MAX_VERSIONS = 6  # monthly versions read at most: half a year behind is enough to warn
MAX_TEXT = 600  # characters of a change kept, for the screen and the AI

_VERSION = re.compile(r"^(\d{4})\.(\d{1,2})\.(\d+)")
_POST = re.compile(r"home-assistant\.io/blog/(\d{4})/(\d{2})/(\d{2})/release-(\d{6})/?")
_SECTION = re.compile(r"^##\s+Backward-incompatible changes\s*$", re.MULTILINE)
_BLOCK = re.compile(r'\{%\s*details\s+"([^"]+)"\s*%\}(.*?)\{%\s*enddetails\s*%\}', re.DOTALL)
_DOCS = re.compile(r"\[([a-z0-9_]+) docs\]")
_LINKS = re.compile(r"\(\[@[^\]]*\][^)]*\)|\(\[[a-z0-9_]+ docs\]\)")


@dataclass(frozen=True, slots=True)
class Change:
    """One backward-incompatible change of one monthly version."""

    version: str  # "2026.11"
    title: str  # the block's title, mostly the integration's name
    domains: tuple[str, ...]  # the integrations it is about
    text: str  # the explanation, shortened, without the links
    url: str  # the post, to read it all


def monthly(version: str) -> tuple[int, int] | None:
    found = _VERSION.match(version or "")
    if found is None:
        return None
    year, month = int(found.group(1)), int(found.group(2))
    return (year, month) if 1 <= month <= 12 else None


def months_between(installed: str, latest: str) -> list[str]:
    """The monthly versions an update from ``installed`` to ``latest`` passes, ``2026.11.0``
    and so on: not the one installed, up to and including the latest one's month. At most the
    last MAX_VERSIONS."""
    start, end = monthly(installed), monthly(latest)
    if start is None or end is None or end <= start:
        return []
    out: list[str] = []
    year, month = start
    while (year, month) < end:
        month += 1
        if month > 12:
            year, month = year + 1, 1
        out.append(f"{year}.{month}.0")
    return out[-MAX_VERSIONS:]


def post_source(release_body: str) -> tuple[str, str] | None:
    """From the GitHub release of a monthly version: the post's address and the address of
    its text."""
    found = _POST.search(release_body or "")
    if found is None:
        return None
    year, month, day, tag = found.groups()
    post = f"https://www.home-assistant.io/blog/{year}/{month}/{day}/release-{tag}/"
    return post, POST_SOURCE.format(year=year, month=month, day=day, tag=tag)


def changes(markdown: str, version: str, url: str) -> list[Change]:
    """The blocks of the section 'Backward-incompatible changes'. A post without the section
    has none."""
    section = _SECTION.search(markdown or "")
    if section is None:
        return []
    rest = markdown[section.end() :]
    following = re.search(r"^##\s", rest, re.MULTILINE)
    body = rest[: following.start()] if following else rest
    out = []
    month = ".".join(version.split(".")[:2])
    for title, block in _BLOCK.findall(body):
        domains = tuple(dict.fromkeys(_DOCS.findall(block)))
        text = " ".join(_LINKS.sub("", block).split())
        if len(text) > MAX_TEXT:
            text = text[: MAX_TEXT - 1].rsplit(" ", 1)[0] + "…"
        out.append(Change(month, title.strip(), domains, text, url))
    return out


def touching(found: list[Change], domains: set[str]) -> list[Change]:
    """The changes about an integration this house has."""
    return [c for c in found if domains & set(c.domains)]
