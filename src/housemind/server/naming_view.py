"""What 'Namen en indeling' in Check-up shows (E14.3): every proposal as Nu → Voorstel, and what
HouseMind changed and can put back. Only for administrators."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from housemind.brain import naming
from housemind.server.tidy_view import _icon

if TYPE_CHECKING:
    from housemind.runtime import HouseMind

SHOWN_WARNINGS = 3  # automations named with a warning; the rest is a number


async def naming_view(hm: HouseMind) -> dict[str, Any]:
    await hm.naming_load()
    house = hm.naming_house()
    style = naming.style_of(house, naming.things(hm.model))
    rooms = sorted(hm.model.areas.values(), key=lambda area: area.name.casefold())
    return {
        "style": naming.KEEP if style.keep else naming.SHORT,
        "rooms": [{"id": area.id, "name": area.name} for area in rooms],
        "items": [_item(hm, p) for p in hm.naming_look(house)],
        "done": [
            {
                "id": int(row["id"]),
                "at": row["at"],
                "kind": row["kind"],
                "name": row["name"],
                "now": row["became"],
                "was": row["was"],
            }
            for row in await hm.naming_done()
        ],
    }


def _item(hm: HouseMind, p: naming.Proposal) -> dict[str, Any]:
    area = hm.model.areas.get(p.area_id or "")
    return {
        "key": p.key,
        "kind": p.kind,
        "name": p.name,
        "room": area.name if area is not None else None,
        "icon": _icon(hm, p.entity_id),
        "now": hm.naming_now(p),
        "to": hm.naming_word(p, p.to) if p.to else "",
        "value": p.to,
        "fresh": p.to.startswith(naming.NEW) and p.kind in ("label", "category"),
        "why": p.why,
        "params": p.params,
        "ticked": p.ticked,
        "ai": p.ai,
        "helps": p.helps,
        "joins": p.joins,
        "warns": list(p.warns[:SHOWN_WARNINGS]),
        "warnsMore": max(0, len(p.warns) - SHOWN_WARNINGS),
    }
