"""What somebody or something else did (E11.38), for the Logboek.

The Logboek is about HouseMind: what it did, left or saw. "Who put that lamp out?" had no answer
when HouseMind was not the one (audit of 0.4.58, P2-30). Home Assistant knows, so HouseMind asks
it, only when someone wants to see it, and keeps nothing of it itself: a list of who did what and
when would be a diary of the people here (QA 2, M-6; E15.7).

A name is never told, only the way: through an app, by a switch or the device itself, by an
automation. What HouseMind did has its own lines, with why.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from housemind.brain.filters import part_of
from housemind.core.model import Source
from housemind.ha.websocket import HAConnectionError

if TYPE_CHECKING:
    from housemind.ha.adapter import HistoryChange
    from housemind.runtime import HouseMind

OPERATED = frozenset({"light", "cover", "fan", "lock", "climate"})
OFFLINE = frozenset({"unavailable", "unknown", ""})
MOVING = {"opening": "open", "closing": "closed", "unlocking": "unlocked", "locking": "locked"}
# Home Assistant is asked in small steps, so a big house never holds it up.
CHUNK = 60
MOST = 400  # lines; the newest
WAIT_S = 45.0
WHO = {
    Source.PERSON: "app",
    Source.AUTOMATION: "automation",
    Source.PHYSICAL: "switch",
    Source.OTHER_SYSTEM: "other_system",
}


def devices(hm: HouseMind) -> list[str]:
    """What is operated in this house, each once: a lamp of a group that steers it is its group."""
    out = []
    for entity_id, entity in hm.model.entities.items():
        if entity.hidden or entity.disabled or entity.entity_category:
            continue
        if entity.platform == "housemind":
            continue
        if entity.domain in OPERATED or hm.is_lamp(entity_id):
            unit = hm.model.unit(entity_id)
            if unit is None or unit == entity_id:
                out.append(entity_id)
    return sorted(out)


async def by_others(hm: HouseMind, lang: str, since: datetime, until: datetime) -> dict[str, Any]:
    """The lines, the newest first; ``asked`` False when Home Assistant did not answer."""
    wanted, changes = devices(hm), []
    # From a minute before: how each device was when the period began.
    start = since - timedelta(minutes=1)
    try:
        async with asyncio.timeout(WAIT_S):
            for i in range(0, len(wanted), CHUNK):
                changes += await hm.ha.history(wanted[i : i + CHUNK], start, until)
    except (HAConnectionError, TimeoutError):
        return {"items": [], "asked": False}
    return {"items": _lines(hm, lang, changes, since), "asked": True}


def _lines(
    hm: HouseMind, lang: str, changes: list[HistoryChange], since: datetime
) -> list[dict[str, Any]]:
    from housemind.server.logbook import when_of

    roles = hm.gate.state.roles if hm.gate is not None else {}
    last: dict[str, str] = {}
    out: list[dict[str, Any]] = []
    for change in sorted(changes, key=lambda c: c.at):
        state = MOVING.get(change.state, change.state)
        before = last.get(change.entity_id)
        if state in OFFLINE:
            continue  # it dropped off the network: nobody did that
        last[change.entity_id] = state
        if before is None or before == state or change.at < since:
            continue  # its first, only a detail of it, or back on the network
        if change.source in (Source.HOUSEMIND, Source.SIGNAL):
            continue
        entity = hm.model.entities[change.entity_id]
        area = hm.model.area_of(change.entity_id)
        out.append(
            {
                "type": "other",
                "id": f"{change.entity_id}|{change.at.isoformat()}",
                "text": hm.languages.text(
                    lang, _state_key(hm, lang, state), name=entity.name, state=state
                ),
                "who": _who(hm, lang, change.source, change.cause),
                "area": area.name if area is not None else "",
                "part": part_of(change.entity_id, roles),
                **when_of(hm, change.at),
            }
        )
    out.reverse()
    return out[:MOST]


def _state_key(hm: HouseMind, lang: str, state: str) -> str:
    key = f"ui.logbook.other.{state}"
    return key if hm.languages.text(lang, key) != key else "ui.logbook.other.state"


def _who(hm: HouseMind, lang: str, source: Source, cause: str | None) -> str:
    way = WHO.get(source, "unknown")
    entity = hm.model.entities.get(cause or "")
    if way == "automation" and entity is not None:
        return hm.languages.text(lang, "ui.logbook.by.automation_named", name=entity.name)
    return hm.languages.text(lang, f"ui.logbook.by.{way}")
