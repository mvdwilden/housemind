"""Looking at the cameras in the phone app (E11.61, design 179.6): outside always, inside only an
administrator and only while everyone is away or the alarm goes off. HouseMind passes the picture
on and keeps nothing of it."""

from __future__ import annotations

import base64
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from aiohttp.test_utils import TestClient, TestServer

from housemind.core.clock import SimulatedClock
from housemind.runtime import HouseMind
from housemind.server.web import create_app
from housemind.world.house_mode import HouseMode
from tests.own_house import Thing, at, begin, make
from tests.test_phone_line import PhoneInHand

ROOMS = {"drive": "Oprit", "living": "Woonkamer", "garage": "Garage"}
CAMERAS: list[Thing] = [
    ("camera.drive", "drive", "Oprit camera", "idle", None, None),
    ("camera.living", "living", "Woonkamer camera", "idle", None, None),
    ("camera.garage", "garage", "Garage camera", "idle", None, None),
    ("camera.somewhere", None, "Ergens", "idle", None, None),  # nobody said where it hangs
    ("camera.gone", "drive", "Kapot", "unavailable", None, None),
]


@asynccontextmanager
async def house(tmp_path: Path) -> AsyncIterator[tuple[HouseMind, Any, Any]]:
    clock = SimulatedClock(at(10, 12))
    ha = make(clock, ROOMS, CAMERAS, ("home", "home"))
    hm = await begin(ha, clock, tmp_path)
    ha.pictures = {e: e.encode() for e, *_ in CAMERAS}
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:

        async def phone(who: str) -> PhoneInHand:
            headers = {
                "Authorization": f"Bearer {await hm.integration_secret()}",
                "X-HouseMind-User": who,
            }
            return PhoneInHand(await client.ws_connect("/integration/phone", headers=headers))

        yield hm, ha, phone
    await hm.stop()


async def _look(phone: PhoneInHand, camera: Any) -> bytes | None:
    await phone.ws.send_json({"type": "look", "camera": camera})
    answer = await phone.until("picture")
    assert answer["camera"] == camera
    return base64.b64decode(answer["jpeg"]) if "jpeg" in answer else None


async def _people(hm: HouseMind) -> tuple[str, str]:
    users = {u.is_admin: u.id for u in await hm.ha.users()}
    return users[True], users[False]


async def test_who_may_look_where(tmp_path: Path) -> None:
    async with house(tmp_path) as (hm, ha, phone):
        admin_id, other_id = await _people(hm)
        admin, other = await phone(admin_id), await phone(other_id)
        for one in (admin, other):
            welcome = await one.hello()
            assert [c["name"] for c in welcome["cameras"]] == ["Oprit camera"]
        outside = welcome["cameras"][0]["id"]
        assert "camera" not in outside and "drive" not in outside  # no id of Home Assistant
        assert await _look(admin, outside) == b"camera.drive"
        assert await _look(other, outside) == b"camera.drive"

        # Everyone is away: inside too, but only for an administrator.
        assert hm.world is not None
        hm.world.modes.mode = HouseMode.AWAY
        await hm._notify()
        names = {c["id"]: c["name"] for c in (await admin.until("state"))["cameras"]}
        assert sorted(names.values()) == [
            "Ergens",
            "Garage camera",
            "Oprit camera",
            "Woonkamer camera",
        ]
        living = next(k for k, name in names.items() if name.startswith("Woonkamer"))
        assert await _look(admin, living) == b"camera.living"
        assert await _look(other, living) is None

        # Someone came home while the administrator was looking: the next picture is not there.
        hm.world.modes.mode = HouseMode.HOME
        assert await _look(admin, living) is None
        # The alarm goes off while someone is home: then it is.
        hm.security.going["alarm:x"] = object()
        assert await _look(admin, living) == b"camera.living"
        assert await _look(other, living) is None
        assert set(ha.looked) == {"camera.drive", "camera.living"}


async def test_nothing_else_is_a_camera(tmp_path: Path) -> None:
    async with house(tmp_path) as (hm, ha, phone):
        admin_id, _ = await _people(hm)
        mine = await phone(admin_id)
        await mine.hello()
        for wrong in ("camera.drive", "camera.living", "../states", "", None, 7, ["camera.drive"]):
            assert await _look(mine, wrong) is None
        assert ha.looked == []


async def test_a_camera_that_gives_nothing(tmp_path: Path) -> None:
    async with house(tmp_path) as (hm, ha, phone):
        admin_id, _ = await _people(hm)
        mine = await phone(admin_id)
        outside = (await mine.hello())["cameras"][0]["id"]
        ha.pictures = {}
        assert await _look(mine, outside) is None
        assert not await hm.db.fetchall("SELECT * FROM chat")  # nothing of it is kept
