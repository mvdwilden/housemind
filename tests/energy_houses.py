"""Small energy houses for the tests of the sum (E8.21, E8.22): a model with devices, the energy
settings of Home Assistant, and a driver that moves the power sensors and lets the kWh counters
follow them, so what HouseMind reads always adds up – unless a test leaves a meter out."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from housemind.core.clock import SimulatedClock
from housemind.core.model import Device, Entity, HouseModel, State
from housemind.ha.adapter import HAConfig
from housemind.ha.fake import FakeHomeAssistant
from housemind.runtime import HouseMind, Paths

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 11, 25, 11, 0, tzinfo=UTC)


@dataclass(frozen=True)
class Sensor:
    entity_id: str
    device: str  # a key of the house's devices
    name: str
    kind: str  # device class: power, energy, battery, enum …
    unit: str | None
    state: str = "0"
    entry: str | None = None  # the integration
    domain_icon: str | None = None


@dataclass
class House:
    hm: HouseMind
    ha: FakeHomeAssistant
    clock: SimulatedClock
    # Per power sensor how it follows the true flows (W), per counter the flow it counts (kWh).
    powers: dict[str, Callable[[dict[str, float]], float]] = field(default_factory=dict)
    counters: dict[str, Callable[[dict[str, float]], float]] = field(default_factory=dict)
    kwh: dict[str, float] = field(default_factory=dict)

    async def run(self, flows: dict[str, float], minutes: int = 45, step: int = 5) -> None:
        """``minutes`` of these flows (W): every ``step`` minutes the power sensors show them
        and the counters count them; HouseMind ticks."""
        for _ in range(minutes // step):
            for entity_id, how in self.counters.items():
                self.kwh[entity_id] = self.kwh.get(entity_id, 0.0) + how(flows) * step / 60 / 1000
                await self.ha.simulate(entity_id, f"{self.kwh[entity_id]:.4f}")
            for entity_id, how in self.powers.items():
                await self.ha.simulate(entity_id, f"{how(flows):.0f}")
            await self.clock.advance(step * 60)
            await self.hm.tick()
        await self.hm.settled()


async def build(
    tmp_path: Path,
    devices: dict[str, str],
    sensors: list[Sensor],
    prefs: dict[str, Any],
    language: str = "nl",
) -> House:
    clock = SimulatedClock(T0)
    model = HouseModel()
    for key, name in devices.items():
        model.devices[f"dev.{key}"] = Device(f"dev.{key}", name, None, "demo")
    states: dict[str, State] = {}
    for s in sensors:
        model.entities[s.entity_id] = Entity(
            entity_id=s.entity_id,
            registry_id=f"demo-{s.entity_id}",
            name=s.name,
            device_id=f"dev.{s.device}",
            device_class=s.kind,
            unit=s.unit,
            config_entry_id=s.entry,
            original_name=s.name,
            icon=s.domain_icon,
        )
        attrs: dict[str, Any] = {
            "friendly_name": f"{devices[s.device]} {s.name}",
            "device_class": s.kind,
        }
        if s.unit:
            attrs["unit_of_measurement"] = s.unit
        if s.kind == "energy":
            attrs["state_class"] = "total_increasing"
        states[s.entity_id] = State(s.entity_id, s.state, attrs, T0)
    config = HAConfig(version="2026.11.0", language=language, country="NL")
    ha = FakeHomeAssistant(clock, model, states, config, energy=prefs)
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    return House(hm, ha, clock)


def adds_up(into: float, out: float, gap: float = 0.0, slack: float = 0.02) -> bool:
    """In is out, plus what went out without coming in, within rounding."""
    return abs(into + gap - out) <= max(slack * max(into, out), 0.06)
