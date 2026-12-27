"""A house of our own for a test, in a few lines: any rooms, ids, devices and people – so a
test can say "a house without phones" or "a house in Swedish" (audit of 0.4.58, round 2)."""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from housemind.core.clock import SimulatedClock
from housemind.core.model import Area, Device, Entity, Floor, HouseModel, State
from housemind.ha.adapter import HAConfig, HAUser
from housemind.ha.fake import FakeHomeAssistant
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind, Paths

ROOT = Path(__file__).resolve().parents[1]
ZONE = ZoneInfo("Europe/Amsterdam")
DIM = {"supported_color_modes": ["brightness"]}


def at(day: int, hour: int, minute: int = 0, month: int = 11) -> datetime:
    """A moment in this house's own time."""
    return datetime(2026, month, day, hour, minute, tzinfo=ZONE).astimezone(UTC)


# (entity id, room id or None, name, state, device class or None, attributes or None)
Thing = tuple[str, str | None, str, str, str | None, dict[str, Any] | None]


def make(
    clock: SimulatedClock,
    rooms: dict[str, str],
    things: Iterable[Thing],
    people: Iterable[str] = ("home",),
    *,
    language: str = "nl",
    platform: str = "demo",
    floors: dict[str, str] | None = None,
    phones: bool = False,
) -> FakeHomeAssistant:
    """``people``: per person where they are ("home", "not_home"); none: a house without
    persons in Home Assistant. ``floors``: room id → floor id; else all on one floor.
    ``phones``: everyone has the app of Home Assistant on their phone."""
    model, states, now = HouseModel(), {}, clock.now()
    for i, floor in enumerate(dict.fromkeys((floors or {}).values()) or ("ground",)):
        model.floors[floor] = Floor(floor, floor.title(), i)
    for room, name in rooms.items():
        model.areas[room] = Area(room, name, (floors or {}).get(room, next(iter(model.floors))))
    for entity_id, room, name, state, device_class, extra in things:
        device = f"dev.{entity_id}"
        attributes = {"friendly_name": name, **(extra or {})}
        if device_class:
            attributes["device_class"] = device_class
        model.devices[device] = Device(device, name, room, platform)
        model.entities[entity_id] = Entity(
            entity_id=entity_id,
            registry_id=f"r-{entity_id}",
            name=name,
            device_id=device,
            area_id=room,
            device_class=device_class,
            unit=attributes.get("unit_of_measurement"),
            platform=platform,
            capabilities={k: v for k, v in attributes.items() if k == "supported_color_modes"},
            original_name=name,
        )
        states[entity_id] = State(entity_id, state, attributes, now)
    users = []
    for i, where in enumerate(people, 1):
        person, name, user = f"person.resident_{i}", f"Bewoner {i}", f"demo-user-{i}"
        users.append(HAUser(user, name, is_admin=i == 1))
        model.entities[person] = Entity(person, f"r-{person}", name, platform="person")
        about: dict[str, Any] = {"friendly_name": name, "user_id": user}
        if phones:
            phone = f"device_tracker.phone_{i}"
            model.entities[phone] = Entity(phone, f"r-{phone}", name, platform="mobile_app")
            states[phone] = State(phone, where, {}, now)
            about["device_trackers"] = [phone]
        states[person] = State(person, where, about, now)
    model.entities["sun.sun"] = Entity("sun.sun", "r-sun", "Sun", platform="sun")
    ha = FakeHomeAssistant(
        clock,
        model,
        states,
        HAConfig(
            version="2026.10.0", language=language, country="NL", time_zone="Europe/Amsterdam"
        ),
    )
    ha.users_list = users or [HAUser("demo-user-1", "Bewoner 1", is_admin=True)]
    ha.notify_services = {f"mobile_app_phone_{i}" for i in range(1, len(users) + 1)}
    return ha


async def begin(
    ha: FakeHomeAssistant,
    clock: SimulatedClock,
    data: Path,
    *,
    level: int = 3,
    autonomous: bool = True,
    pets: Iterable[str] = (),
) -> HouseMind:
    """HouseMind in that house, set up and learning; on Autonoom everywhere if asked."""
    data.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], data), set(pets))
    await hm.start(autorun=False)
    for user in ha.users_list:
        await hm.db.execute(
            "INSERT OR REPLACE INTO people(user_id, display_name, level, consents, created)"
            " VALUES(?,?,?,?,?)",
            (user.id, user.name, level, json.dumps({}), clock.now().isoformat()),
        )
    await hm._refresh_people()
    await hm.set_house_setting("consent_learning", True)
    if autonomous:
        all_autonomous(hm)
    return hm


def all_autonomous(hm: HouseMind) -> None:
    assert hm.learning is not None
    for skill in hm.skill_params:
        for room in hm.model.areas:
            hm.learning.steps[(skill, room)] = Step.AUTONOMOUS


async def run_until(hm: HouseMind, clock: SimulatedClock, when: datetime, step: float = 60) -> None:
    while clock.now() < when:
        await clock.advance(min(step, (when - clock.now()).total_seconds()))
        await hm.tick()
