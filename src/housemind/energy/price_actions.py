"""Coming prices that Home Assistant only gives as the answer of an action (E8.1, audit P1-20).

Home Assistant's own price integrations show the price of now as a sensor, and today's and
tomorrow's only when asked. Which action that is, how to ask and where time and price stand in
the answer is data (``knowledge/energy/price_actions.yaml``). Asking is reading: the adapter only
calls an action Home Assistant lists as one that does nothing but answer.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from housemind.core.model import Entity, HouseModel, State
from housemind.energy import money
from housemind.energy.prices import (
    PriceSlot,
    agrees,
    current_price,
    parse_series,
    possible,
    rows_of,
    slots_of,
)
from housemind.ha.adapter import HomeAssistant
from housemind.knowledge.reading import forgiving, read_yaml

_LOGGER = logging.getLogger(__name__)
PUBLISHED = 13  # from this hour of the house's day tomorrow's prices are awaited
SOON = timedelta(minutes=30)  # ask again while they are awaited
LATER = timedelta(hours=3)
WAIT_S = 2.0  # a round never waits longer for an answer: the next one takes it


@dataclass(frozen=True, slots=True)
class PriceAction:
    platform: str  # the integration of the price entity
    action: str
    data: dict[str, Any] = field(default_factory=dict)
    each_day: bool = False  # it answers for one day at a time
    time: str = "start"
    price: str = "price"
    factor: float = 1.0  # from the price in the answer to a price per kWh
    sensor: tuple[str, ...] = ()
    not_sensor: tuple[str, ...] = ()

    def asks(self, entry: str, first: date, last: date) -> list[dict[str, Any]]:
        """What to send for these days: one question, or one per day."""
        days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
        spans = [(d, d) for d in days] if self.each_day else [(first, last)]
        return [
            {
                key: _filled(
                    value,
                    {
                        "{entry}": entry,
                        "{day}": begin.isoformat(),
                        "{from}": f"{begin.isoformat()} 00:00:00",
                        "{until}": f"{end.isoformat()} 23:59:59",
                    },
                )
                for key, value in self.data.items()
            }
            for begin, end in spans
        ]


def _filled(value: Any, known: dict[str, str]) -> Any:
    if isinstance(value, str):
        for name, text in known.items():
            value = value.replace(name, text)
    return value


@forgiving
def load_price_actions(directories: Iterable[Path]) -> dict[str, PriceAction]:
    """By integration; a later folder adds one or replaces one."""
    found: dict[str, PriceAction] = {}
    for directory in directories:
        path = directory / "price_actions.yaml"
        if not path.exists():
            continue
        for platform, raw in (read_yaml(path).get("integrations") or {}).items():
            domain, _, name = str(raw["action"]).partition(".")
            if domain != platform or not name:
                continue  # an integration is only ever asked for its own prices
            found[str(platform)] = PriceAction(
                platform=str(platform),
                action=str(raw["action"]),
                data=dict(raw.get("data") or {}),
                each_day=bool(raw.get("each_day")),
                time=str(raw.get("time") or "start"),
                price=str(raw.get("price") or "price"),
                factor=0.001 if str(raw.get("per") or "").lower() == "mwh" else 1.0,
                sensor=tuple(str(w) for w in raw.get("sensor") or []),
                not_sensor=tuple(str(w) for w in raw.get("not_sensor") or []),
            )
    return found


def price_sensor(
    model: HouseModel, states: dict[str, State], how: dict[str, PriceAction], currency: str | None
) -> str | None:
    """The sensor with the price of now of an integration whose coming prices can be asked, for
    a house whose energy settings name no price. More of them – two areas, two homes – and
    nothing to choose by: none."""
    found = []
    for entity in model.entities.values():
        about = how.get(entity.platform or "")
        if about is None or entity.domain != "sensor" or entity.disabled or not about.sensor:
            continue
        name = f"{entity.unique_id or ''} {entity.translation_key or ''}".lower()
        state = states.get(entity.entity_id)
        unit = state.attributes.get("unit_of_measurement") if state is not None else None
        if (
            any(word in name for word in about.sensor)
            and not any(word in name for word in about.not_sensor)
            and money.price_unit(unit, currency)
        ):
            found.append(entity.entity_id)
    return found[0] if len(found) == 1 else None


@dataclass(slots=True)
class ComingPrices:
    """What is known of the prices to come: what the price entity itself tells, else what its
    integration answered."""

    how: dict[str, PriceAction] = field(default_factory=dict)
    currency: str | None = None
    entity: Entity | None = None  # the price entity
    answered: list[PriceSlot] = field(default_factory=list)
    _asked: datetime | None = None
    _asking: asyncio.Task[list[PriceSlot]] | None = None
    _read: tuple[State | None, datetime, list[PriceSlot]] | None = None

    def watch(self, entity: Entity | None) -> None:
        if (entity and entity.entity_id) != (self.entity and self.entity.entity_id):
            self.answered, self._asked, self._asking = [], None, None
        self.entity = entity

    def action(self) -> PriceAction | None:
        return self.how.get(self.entity.platform or "") if self.entity is not None else None

    def series(self, state: State | None, now: datetime) -> list[PriceSlot]:
        """All prices known, in time order; ``now`` in the house's own time."""
        hour = now.replace(minute=0, second=0, microsecond=0)
        if self._read is None or self._read[0] is not state or self._read[1] != hour:
            self._read = (state, hour, parse_series(state, now, self.currency))
        told = self._read[2]
        return told if told and told[-1].end > now else (self.answered or told)

    async def ask(self, ha: HomeAssistant, state: State | None, now: datetime) -> None:
        """Ask the integration for today's and tomorrow's prices, when it only tells them so.
        In the background: a slow answer never holds up a round."""
        how = self.action()
        if how is None or self.entity is None or state is None:
            return
        if self._asking is None:
            told = parse_series(state, now, self.currency)
            if (told and told[-1].end > now) or not self._due(now):
                return
            self._asked = now
            self._asking = asyncio.create_task(
                self._answer(ha, how, self.entity.config_entry_id or "", state, now)
            )
        await asyncio.wait({self._asking}, timeout=WAIT_S)
        if not self._asking.done():
            return
        asking, self._asking = self._asking, None
        if asking.cancelled() or (error := asking.exception()) is not None:
            _LOGGER.info("No answer to %s: %s", how.action, None if asking.cancelled() else error)
        elif found := asking.result():
            self.answered = found

    def _due(self, now: datetime) -> bool:
        if self._asked is None:
            return True
        last = now.date() + timedelta(days=1 if now.hour >= PUBLISHED else 0)
        known = self.answered[-1].end.astimezone(now.tzinfo) if self.answered else None
        short = known is None or known - timedelta(minutes=1) < now or known.date() < last
        if known is not None and known.date() == last and known.hour < 20:
            short = True  # only a part of that day
        return now - self._asked >= (SOON if short else LATER)

    async def _answer(
        self, ha: HomeAssistant, how: PriceAction, entry: str, state: State, now: datetime
    ) -> list[PriceSlot]:
        today = now.date()
        answers = [
            await ha.read_action(how.action, data)
            for data in how.asks(entry, today, today + timedelta(days=1))
        ]
        price = current_price(state, self.currency)
        euro = money.per_euro(self.currency or "EUR")
        return read_answers(how, answers, price, now, euro)


def read_answers(
    how: PriceAction, answers: Iterable[Any], price: float | None, now: datetime, euro: float = 1.0
) -> list[PriceSlot]:
    """The prices in the answers: the list that says for now what the price entity says. An
    integration may answer for more areas or homes, each its own list by name."""
    lists: dict[str, list[Any]] = {}
    for answer in answers:
        for name, items in _lists(answer):
            lists.setdefault(name, []).extend(items)
    good = []
    for items in lists.values():
        slots = slots_of(rows_of(items, (how.time,), (how.price,), now), how.factor)
        if possible(slots, euro) and agrees(slots, price, now, euro):
            good.append(slots)
    if len(good) > 1 and price is not None:
        good.sort(key=lambda s: _apart(s, price, now))
        return good[0]
    return good[0] if len(good) == 1 else []  # more of them, and nothing to choose by


def _apart(slots: list[PriceSlot], price: float, now: datetime) -> float:
    return next((abs(s.price - price) for s in slots if s.start <= now < s.end), float("inf"))


def _lists(answer: Any, name: str = "", depth: int = 3) -> Iterable[tuple[str, list[Any]]]:
    if isinstance(answer, list):
        yield name, answer
    elif isinstance(answer, dict) and depth:
        for key, value in answer.items():
            yield from _lists(value, f"{name}/{key}", depth - 1)
