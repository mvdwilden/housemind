"""Who may make a house rule (final audit, R3-P2-03; E4.31, E15.9). In the app only an
administrator makes a rule for a room, a kind of device or the whole house. Through Home Assistant
– the action ``housemind.house_rule`` and Assist – any resident could: no light in someone else's
bedroom. The same check on every road. Each test fails without the change."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from housemind.brain.rules import HouseRule
from housemind.core.clock import SimulatedClock
from housemind.runtime import HouseMind
from housemind.server.web import create_app
from tests.own_house import DIM, at, begin, make

ADMIN, RESIDENT = "demo-user-1", "demo-user-2"
A_ROOM = "nooit licht aan in de slaapkamer"
ONLY_ADMIN = "Een regel voor een hele ruimte, een soort apparaat of het hele huis maakt een"


async def _house(tmp_path: Path) -> HouseMind:
    clock = SimulatedClock(at(10, 20))
    rooms = {"living": "Woonkamer", "bed": "Slaapkamer"}
    things: list[Any] = [
        ("light.living", "living", "Lamp", "off", None, DIM),
        ("light.bed", "bed", "Bedlamp", "off", None, DIM),
        ("cover.bed", "bed", "Gordijn", "closed", "curtain", None),
    ]
    return await begin(make(clock, rooms, things, ("home", "home")), clock, tmp_path)


async def _by_action(hm: HouseMind, tmp_path: Path, text: str, who: str | None) -> dict[str, Any]:
    app = create_app(hm, tmp_path, ingress_only=False)
    head = {"Authorization": f"Bearer {await hm.integration_secret()}"}
    said = {"action": "house_rule", "text": text, "language": "nl", "confirm": True}
    async with TestClient(TestServer(app)) as client:
        answer = await client.post(
            "/integration/action", json={**said, **({"user_id": who} if who else {})}, headers=head
        )
        found: dict[str, Any] = await answer.json()
        return found


async def test_the_action_asks_what_the_app_asks(tmp_path: Path) -> None:
    """A resident without administrator rights, someone unknown, and an administrator."""
    hm = await _house(tmp_path)
    refused = await _by_action(hm, tmp_path, A_ROOM, RESIDENT)
    assert not refused["ok"] and refused["message"].startswith(ONLY_ADMIN)
    assert not (await _by_action(hm, tmp_path, A_ROOM, None))["ok"]
    assert not (await _by_action(hm, tmp_path, A_ROOM, "someone-else"))["ok"]
    assert hm.rules.rules == []
    assert (await _by_action(hm, tmp_path, A_ROOM, ADMIN))["saved"]
    assert [r.scope_type for r in hm.rules.rules] == ["area"]
    await hm.stop()


async def test_assist_asks_what_the_app_asks(tmp_path: Path) -> None:
    hm = await _house(tmp_path)
    refused = await hm.assist(A_ROOM, "nl", "een", RESIDENT)
    assert refused["text"].startswith(ONLY_ADMIN) and not refused["continue"]
    await hm.assist("ja", "nl", "een", RESIDENT)
    assert hm.rules.rules == []
    asked = await hm.assist(A_ROOM, "nl", "twee", ADMIN)
    assert asked["continue"]
    await hm.assist("ja", "nl", "twee", ADMIN)
    assert [r.scope_type for r in hm.rules.rules] == ["area"]
    await hm.stop()


async def test_at_the_yes_it_still_has_to_be_an_administrator(tmp_path: Path) -> None:
    """Asked as an administrator, and none any more when the yes comes."""
    hm = await _house(tmp_path)
    ha: Any = hm.ha
    assert (await hm.assist(A_ROOM, "nl", "een", ADMIN))["continue"]
    for user in ha.users_list:
        user_id = user.id
        if user_id == ADMIN:
            ha.users_list = [type(user)(ADMIN, user.name, is_admin=False), *ha.users_list[1:]]
            break
    said = await hm.assist("ja", "nl", "een", ADMIN)
    assert said["text"].startswith(ONLY_ADMIN)
    assert hm.rules.rules == []
    await hm.stop()


@pytest.mark.parametrize("how", ["conflicts", "replaces", "also"])
async def test_a_small_rule_does_not_take_away_a_big_one(tmp_path: Path, how: str) -> None:
    """A rule for one device that replaces one for a room is as big as what it takes away."""
    hm = await _house(tmp_path)
    room = HouseRule("area", "bed", "never", category="lighting", source_text="kamer")
    room_id = await hm.save_rule(room, ADMIN)
    lamp = HouseRule("entity", "light.bed", "always", category="lighting", source_text="lamp")
    made: dict[str, Any] = {"rule": lamp, "conflicts": []}
    assert await hm.rule_refused(RESIDENT, made) is None
    made[how] = [room] if how == "also" else [room_id]
    assert await hm.rule_refused(RESIDENT, made) == "rules.admin_scope"
    assert await hm.rule_refused(ADMIN, made) is None
    await hm.stop()
