"""A house in July for the tests of what keeps the sun out (E6.5–E6.7): the sunscreen in the
garden, the curtains in the living room, a sunny day of 27 degrees and little wind."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, Source, State
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.world.house_mode import HouseMode

ROOT = Path(__file__).resolve().parents[1]
NOON = datetime(2026, 7, 14, 11, 30, tzinfo=UTC)  # 13:30 in Amsterdam, the sun in the south
AMSTERDAM = {"latitude": 52.37, "longitude": 4.90}
SCREEN, CURTAIN = "cover.garden_awning", "cover.living_curtain"
SHUTTER = "cover.bedroom_shutter"
WEATHER = "weather.home"
CALM = {"wind_speed": 10.0, "wind_gust_speed": 16.0, "wind_speed_unit": "km/h", "temperature": 27}
ADMIN = "demo-user-1"

Prepare = Callable[[Any], None]


class House:
    """HouseMind in that house, with the clock and Home Assistant."""

    def __init__(self, hm: HouseMind, clock: SimulatedClock, ha: Any) -> None:
        self.hm, self.clock, self.ha = hm, clock, ha

    async def run(self, minutes: float, step: float = 60) -> None:
        for _ in range(round(minutes * 60 / step)):
            await self.clock.advance(step)
            await self.hm.tick()
        await self.hm.settled()

    async def weather(self, state: str = "sunny", **attributes: Any) -> None:
        await self.ha.simulate(WEATHER, state, {**CALM, **attributes})

    async def warm(self, degrees: float, room: str = "climate.living") -> None:
        await self.ha.simulate(room, "off", {"current_temperature": degrees})

    def state(self, entity_id: str = SCREEN) -> str:
        return str(self.ha.states[entity_id].state)

    def calls(self, entity_id: str = SCREEN) -> list[str]:
        return [c[0].split(".")[1] for c in self.ha.calls if c[1] == entity_id]

    def lamps_on(self, area_id: str = "living") -> list[str]:
        found = [e.entity_id for e in self.ha.model.in_area(area_id)]
        return [e for e in found if e.startswith("light.") and self.state(e) == "on"]

    async def hand(self, state: str, entity_id: str = SCREEN, by: Source = Source.PERSON) -> None:
        """Somebody opens or closes it."""
        at = {"current_position": 100 if state == "open" else 0}
        await self.ha.simulate(entity_id, state, at, by=by)

    async def leave(self, gone: bool = True) -> None:
        """Everybody out of the house, or back in."""
        for entity_id in [e for e in self.ha.states if e.startswith("person.")]:
            await self.ha.simulate(entity_id, "not_home" if gone else "home")

    def mode(self, mode: HouseMode) -> None:
        assert self.hm.world is not None
        self.hm.world.modes.mode = mode
        self.hm.world.modes.since = self.clock.now()


async def summer(
    tmp_path: Path,
    at: datetime = NOON,
    closed_is_in: bool | None = True,
    warm: float = 24.5,
    step: str | None = "autonomous",
    prepare: Prepare | None = None,
    rooms: tuple[str, ...] = ("sunscreen@garden", "covers_shade@living"),
) -> House:
    clock = SimulatedClock(at)
    demo = load_demo_house("extended", clock, "nl")
    ha = demo.ha
    ha.config = replace(ha.config, **AMSTERDAM)
    before = at - timedelta(hours=8)
    ha.states[WEATHER] = State(WEATHER, "sunny", dict(CALM), before)
    old = ha.states["climate.living"]
    ha.states["climate.living"] = State(
        "climate.living", "off", {**old.attributes, "current_temperature": warm}, before
    )
    for entity_id in (SCREEN, CURTAIN, SHUTTER):
        was = ha.states[entity_id]
        ha.states[entity_id] = State(entity_id, was.state, dict(was.attributes), before)
    if closed_is_in is False:
        ha.states[SCREEN] = State(SCREEN, "open", dict(ha.states[SCREEN].attributes), before)
    if prepare is not None:
        prepare(ha)
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set(demo.pet_areas))
    await hm.start(autorun=False)
    if closed_is_in is not None:
        await hm.answer_knowledge(f"entity:{SCREEN}:rolled_up", closed_is_in)
    if step is not None:
        for one in rooms:
            await hm.set_admin_step(one, step, ADMIN)
    house = House(hm, clock, ha)
    house.mode(HouseMode.HOME)
    return house


def sensor(
    entity_id: str, name: str, value: str, kind: str, unit: str | None, area: str = "garden"
) -> Prepare:
    """A sensor of the house's own."""

    def add(ha: Any) -> None:
        ha.model.entities[entity_id] = Entity(
            entity_id, f"r-{entity_id}", name, area_id=area, device_class=kind, unit=unit
        )
        extra = {"unit_of_measurement": unit} if unit else {}
        ha.states[entity_id] = State(
            entity_id, value, {"device_class": kind, **extra}, NOON - timedelta(hours=8)
        )

    return add
