"""Not waiting too long (E9.7, E16.6): work that may be slow or fail, next to what may not."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine, Iterable
from typing import Any

_LOGGER = logging.getLogger(__name__)
_going: set[asyncio.Task[Any]] = set()  # a task nobody holds would be thrown away halfway


def _keep(work: Coroutine[Any, Any, Any], name: str) -> asyncio.Task[Any]:
    def done(task: asyncio.Task[Any]) -> None:
        _going.discard(task)
        if not task.cancelled() and (error := task.exception()) is not None:
            _LOGGER.error("%s failed", name, exc_info=error)

    task = asyncio.create_task(work, name=f"housemind-{name}")
    _going.add(task)
    task.add_done_callback(done)
    return task


async def within[T](work: Coroutine[Any, Any, T], seconds: float, name: str) -> T | None:
    """What this work gives, when it does within this time. It is never broken off halfway: too
    slow, it goes on by itself; does it fail, then it is logged. None in both cases."""
    task = _keep(work, name)
    done, _ = await asyncio.wait({task}, timeout=seconds)
    if not done or task.cancelled() or task.exception() is not None:
        return None
    return task.result()  # type: ignore[no-any-return]


async def together(works: Iterable[Coroutine[Any, Any, Any]], seconds: float, name: str) -> None:
    """All of these at the same time, waiting at most this long for the slowest."""
    tasks = {_keep(work, name) for work in works}
    if tasks:
        await asyncio.wait(tasks, timeout=seconds)
