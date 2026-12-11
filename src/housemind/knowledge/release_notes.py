"""Reading the public release notes of Home Assistant (E14.16, E15.2, design 150).

Only fetching public text, like a knowledge update: nothing about the house goes along – no
integration, no name, no address; only which public monthly versions are asked for. What the
notes say is laid beside the house in the brain (``brain.release_notes``)."""

from __future__ import annotations

import aiohttp

from housemind.brain.release_notes import MAX_POST, RELEASE_API, Change, changes, post_source

TIMEOUT = aiohttp.ClientTimeout(total=30)
HEADERS = {"User-Agent": "HouseMind", "Accept": "application/vnd.github+json"}


async def read(versions: list[str]) -> tuple[list[Change], list[str]]:
    """The changes of each monthly version, and the versions that could not be read: for
    those, no changes does not mean none."""
    found: list[Change] = []
    unread: list[str] = []
    async with aiohttp.ClientSession(timeout=TIMEOUT, headers=HEADERS) as session:
        for version in versions:
            try:
                part = await _one(session, version)
            except (aiohttp.ClientError, TimeoutError, ValueError):
                part = None
            if part is None:
                unread.append(version)
            else:
                found.extend(part)
    return found, unread


async def _one(session: aiohttp.ClientSession, version: str) -> list[Change] | None:
    async with session.get(RELEASE_API.format(version=version)) as response:
        if response.status != 200:
            return None
        release = await response.json(content_type=None)
    body = release.get("body") if isinstance(release, dict) else None
    where = post_source(str(body or ""))
    if where is None:
        return None
    post, source = where
    async with session.get(source) as response:
        if response.status != 200:
            return None
        raw = await response.content.read(MAX_POST + 1)
    if len(raw) > MAX_POST:
        return None
    return changes(raw.decode("utf-8", "replace"), version, post)
