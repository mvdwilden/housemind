"""Doing something in an emergency (E9.7, E9.8, E9.14): every device at once.

One device that answers slowly, or not at all, never holds up another: each device gets its own
place, a place is held at most ``PLACE_S``, and the gate gives up on whoever does not answer: that
is "did not respond". Not everything in the same instant either: a radio network loses messages
when a whole house talks at once. What belongs together – a thermostat that first has to heat and
then gets its temperature, a lamp that turns red after its group turned white – goes in order.

Every request still passes the safety gate, one by one: the hard limits hold in an emergency too.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine, Iterable
from dataclasses import dataclass, field
from typing import Any

from housemind.core.waiting import within
from housemind.safety.gate import ActionRequest, Decision

_LOGGER = logging.getLogger(__name__)

AT_ONCE = 12  # devices talked to at the same time
PLACE_S = 1.0  # a device that does not answer makes room for the next after this
FIRST_WORD_S = 1.0  # the message never waits longer than this for the devices
KEEP_S = 0.5  # and a device never waits longer than this for the disk
EVERYTHING_WAIT_S = 30.0  # the longest one part of a reaction may hold up its last word


@dataclass(slots=True)
class Reaction:
    """One reaction on its way: what is done so far, while the rest still goes on."""

    submit: Callable[[ActionRequest], Awaitable[Decision]]
    record: Callable[[Decision], Coroutine[Any, Any, object]]  # may fail or be slow
    requests: Iterable[ActionRequest]
    # Still going on? A detector that went quiet stops what was not sent yet.
    going: Callable[[], bool] = field(default=lambda: True)
    # What a request waits for: the same key goes in order.
    together: Callable[[ActionRequest], str] = field(default=lambda request: request.entity_id)
    decisions: list[Decision] = field(default_factory=list)
    _task: asyncio.Task[None] | None = None

    def begin(self) -> Reaction:
        self._task = asyncio.create_task(self._run(), name="housemind-reaction")
        return self

    async def within(self, seconds: float | None) -> bool:
        """Wait until everything answered, at most this long. True when it did."""
        assert self._task is not None
        done, _ = await asyncio.wait({self._task}, timeout=seconds)
        return bool(done)

    async def _run(self) -> None:
        places = asyncio.Semaphore(AT_ONCE)
        chains: dict[str, list[ActionRequest]] = {}
        for request in self.requests:
            chains.setdefault(self.together(request), []).append(request)
        await asyncio.gather(*(self._chain(places, chain) for chain in chains.values()))

    async def _chain(self, places: asyncio.Semaphore, requests: list[ActionRequest]) -> None:
        late: list[asyncio.Task[None]] = []
        for request in requests:
            async with places:
                if not self.going():
                    break
                one = asyncio.create_task(self._one(request))
                await asyncio.wait({one}, timeout=PLACE_S)
            late.append(one)
        await asyncio.gather(*late)

    async def _one(self, request: ActionRequest) -> None:
        try:
            decision = await self.submit(request)
        except Exception:
            _LOGGER.exception("An emergency request failed for %s", request.entity_id)
            return
        self.decisions.append(decision)
        # A full or slow disk: the house still gets its light and its message.
        await within(self.record(decision), KEEP_S, "keeping what was done in an emergency")
