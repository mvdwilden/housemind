"""Which speech device in Home Assistant talks to which assistant (E13.10, design 168).

A speech device has a list in Home Assistant with the assistant it talks to, and often a second
one for its second wake word. That list keeps the *name* of the pipeline. Give a pipeline another
name and the choice is gone: Home Assistant puts the list on "preferred", its own first choice,
and tells nobody. So before HouseMind gives Vesta's pipeline another name it looks which lists
are on her, and puts exactly those on her new name.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from housemind.core.model import State

PREFERRED = "preferred"  # Home Assistant's word for "the assistant I like best"


def devices_with(
    pipeline: str, pipelines: Iterable[dict[str, Any]], states: Iterable[State]
) -> list[str]:
    """The lists that are on this pipeline now. Such a list is known by its choices, "preferred"
    and every pipeline, so it holds for each brand and each way a device is linked. Of two
    pipelines with one name Home Assistant takes the first: a choice for that name is only this
    pipeline's when it comes first."""
    names = [(p.get("id"), p.get("name")) for p in pipelines if p.get("name")]
    name = next((n for i, n in names if i == pipeline), None)
    if name is None or next(i for i, n in names if n == name) != pipeline:
        return []
    choices = {PREFERRED, *(str(n) for _, n in names)}
    return sorted(
        s.entity_id
        for s in states
        if s.entity_id.startswith("select.")
        and s.state == name
        and choices <= set(s.attributes.get("options") or ())
    )


def free_name(name: str, pipeline: str | None, pipelines: Iterable[dict[str, Any]]) -> str:
    """Her name for her pipeline; "Name (HouseMind)" when another pipeline has it already, or a
    speech device would end up with that one."""
    taken = {p.get("name") for p in pipelines if p.get("id") != pipeline}
    return f"{name} (HouseMind)" if name in taken else name
