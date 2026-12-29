"""Somebody at the door in the phone app (E11.67, E9.21, E9.24; design 182.1), and a camera on
request (E11.61, design 182.2): who sees what, when, and what she says when it cannot."""

from __future__ import annotations

import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from housemind.brain import looking
from housemind.brain.notify import ALL_CAMERAS, Kind
from housemind.core.clock import SimulatedClock
from housemind.core.model import Device, Entity, State
from housemind.ha.fake import FakeHomeAssistant
from housemind.runtime import HouseMind
from housemind.server.web import create_app
from tests.test_cameras import DAY, camera_pushes, everyone_away, fire, start
from tests.test_phone_line import PhoneInHand

FRONT = "camera.front_door"


@asynccontextmanager
async def house(
    tmp_path: Path, at: datetime = DAY
) -> AsyncIterator[tuple[HouseMind, SimulatedClock, FakeHomeAssistant, Any]]:
    hm, clock, ha = await start(tmp_path, at=at)
    ha.pictures = {e: e.encode() for e in ha.states if e.startswith("camera.")}
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:

        async def phone(who: str = "demo-user-1") -> PhoneInHand:
            headers = {
                "Authorization": f"Bearer {await hm.integration_secret()}",
                "X-HouseMind-User": who,
            }
            return PhoneInHand(await client.ws_connect("/integration/phone", headers=headers))

        yield hm, clock, ha, phone
    await hm.stop()


async def _state(phone: PhoneInHand, ring: bool = True) -> dict[str, Any]:
    while True:
        state = await phone.until("state")
        if ("ring" in state) is ring:
            return state


async def test_somebody_rings_while_you_are_home(tmp_path: Path) -> None:
    """B-749 – B-751: the picture at once, one quiet message, and after ten minutes it is over."""
    async with house(tmp_path) as (hm, clock, ha, phone):
        mine = await phone()
        await mine.hello()
        await fire(ha, clock, "event.doorbell", "ring")
        ring = (await _state(mine))["ring"]
        front = looking.key_of(hm, FRONT)
        assert ring["camera"] == front and ring["text"] == "Er wordt aangebeld · Gang"
        told = mine.last
        assert told["text"] == "Er is aangebeld om 14:00 (Gang)."
        assert told["camera"] == front and "buttons" not in told
        assert camera_pushes(ha) == []  # the bell itself rings

        # Once more, five minutes later: the same message, and the picture again.
        await clock.advance(5 * 60)
        await fire(ha, clock, "event.doorbell", "ring")
        again = (await _state(mine))["ring"]
        assert again["id"] != ring["id"]
        changed = mine.last
        assert changed["id"] == told["id"]
        assert changed["text"] == "Er is 2 keer aangebeld, het laatst om 14:05 (Gang)."

        # Nobody stands there any more: nothing to look at in that message.
        await clock.advance(10 * 60 + 1)
        await hm.tick()
        over = (await mine.until("message"))["message"]
        assert over["id"] == changed["id"] and over["state"] == "over" and "camera" not in over


async def test_who_opens_the_app_then_sees_the_door_too(tmp_path: Path) -> None:
    async with house(tmp_path) as (hm, clock, ha, phone):
        await hm.chat.came_by("demo-user-1", "p1")
        await fire(ha, clock, "event.doorbell", "ring")
        await clock.advance(40)
        assert "ring" in await (await phone()).hello()
        await clock.advance(30)
        late = await (await phone()).hello()
        assert "ring" not in late
        assert late["messages"][-1]["text"].startswith("Er is aangebeld")


async def test_who_has_no_app_gets_no_message(tmp_path: Path) -> None:
    async with house(tmp_path) as (hm, clock, ha, _):
        await fire(ha, clock, "event.doorbell", "ring")
        assert not await hm.db.fetchall("SELECT * FROM chat")


async def test_the_doorbells_own_camera_hangs_outside(tmp_path: Path) -> None:
    """B-750: also when Home Assistant has the doorbell in the hall – and only that camera."""
    async with house(tmp_path) as (hm, _, _, _):
        hm.model.entities["camera.hall"] = Entity("camera.hall", "h1", "Gang", None, "hall")
        assert hm.world is not None and hm.cameras is not None
        hm.world.states["camera.hall"] = hm.world.states[FRONT]
        by_id = {c.entity_id: c for c in looking.cameras(hm)}
        assert by_id[FRONT].bell and by_id[FRONT].outside
        assert not by_id["camera.hall"].bell and not by_id["camera.hall"].outside
        assert looking.cameras(hm)[0].entity_id == FRONT  # the door first
        assert "camera.hall" not in {c.entity_id for c in looking.may_see(hm, True)}


async def test_a_doorbell_without_a_camera_only_tells(tmp_path: Path) -> None:
    async with house(tmp_path) as (hm, clock, ha, phone):
        for entity_id in [e for e in hm.model.entities if e.startswith("camera.")]:
            del hm.model.entities[entity_id]
        assert hm.cameras is not None and hm.world is not None
        hm.cameras.build(hm.world.states)
        mine = await phone()
        assert (await mine.hello())["cameras"] == []
        await fire(ha, clock, "event.doorbell", "ring")
        told = (await mine.until("message"))["message"]
        assert told["text"].startswith("Er is aangebeld") and "camera" not in told
        assert "ring" not in await (await phone()).hello()


# -- while nobody is home (E9.21, E9.24, B-752) ------------------------------------------------


async def test_every_ring_is_a_notice_while_everyone_is_away(tmp_path: Path) -> None:
    """Somebody on the driveway just before does not make the bell a quiet change of that
    message, and a second visitor is told with a sound too."""
    async with house(tmp_path) as (hm, clock, ha, phone):
        mine = await phone()
        await mine.hello()
        await everyone_away(hm, clock, ha)
        await ha.simulate("binary_sensor.driveway_person", "on")
        before = len(camera_pushes(ha))
        assert before
        await clock.advance(20)
        await fire(ha, clock, "event.doorbell", "ring")
        rings = camera_pushes(ha)[before:]
        assert rings and all("aangebeld" in p[2] for p in rings)
        assert not any((p[3] or {}).get("alert_once") for p in rings)
        assert rings[0][3]["image"] == f"/api/camera_proxy/{FRONT}"
        while "aangebeld" not in (told := (await mine.until("message"))["message"])["text"]:
            pass
        assert told["camera"] == looking.key_of(hm, FRONT) and told["tone"] == "important"

        await clock.advance(20)  # right after: the same visitor
        await fire(ha, clock, "event.doorbell", "ring")
        assert all((p[3] or {}).get("alert_once") for p in camera_pushes(ha)[before + len(rings) :])
        count = len(camera_pushes(ha))
        await clock.advance(5 * 60)
        await fire(ha, clock, "event.doorbell", "ring")
        new = camera_pushes(ha)[count:]
        assert new and not any((p[3] or {}).get("alert_once") for p in new)
        assert "3 keer aangebeld" in new[0][2]


@pytest.mark.parametrize("key", ["camera:hall:doorbell", ALL_CAMERAS])
async def test_a_bell_somebody_switched_off_stays_off(tmp_path: Path, key: str) -> None:
    async with house(tmp_path) as (hm, clock, ha, phone):
        mine = await phone()
        await mine.hello()
        assert hm.router is not None
        await hm.router.mute(key, {"text_key": "x", "params": {}}, clock.now())
        await everyone_away(hm, clock, ha)
        await fire(ha, clock, "event.doorbell", "ring")
        assert not [p for p in camera_pushes(ha) if "aangebeld" in p[2]]


# -- asked for (E11.61, B-753, B-754) ----------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "lang", "wanted"),
    [
        ("Laat de oprit zien", "nl", "camera.driveway"),
        ("Laat me de camera van de oprit eens zien, alsjeblieft", "nl", "camera.driveway"),
        ("Kun je de oprit laten zien?", "nl", "camera.driveway"),
        ("Camera oprit", "nl", "camera.driveway"),
        ("Laat de camera buiten zien", "nl", FRONT),
        ("Vesta, toon de deurbel", "nl", FRONT),
        ("Wie staat er voor de deur?", "nl", FRONT),
        ("camera's", "nl", FRONT),
        ("Show me the driveway", "en", "camera.driveway"),
        ("Can I see the camera in the driveway?", "en", "camera.driveway"),
        ("Who's at the door?", "en", FRONT),
        ("Zeig mir die Kamera draußen", "de", FRONT),
        ("Kann ich die Einfahrt sehen?", "de", "camera.driveway"),
        ("Wer steht vor der Tür?", "de", FRONT),
        ("Montre-moi la caméra de l'allée", "fr", "camera.driveway"),
        ("Qui est à la porte ?", "fr", FRONT),
        # As people talk: a greeting before it, a thank-you after it.
        ("Hey Vesta, laat de oprit zien", "nl", "camera.driveway"),
        ("Hoi Vesta, laat de oprit even zien, dank je wel", "nl", "camera.driveway"),
        ("Hey Vesta, show me the driveway, thanks", "en", "camera.driveway"),
        ("Hallo Vesta, zeig mir die Einfahrt, danke", "de", "camera.driveway"),
        ("Salut Vesta, montre-moi l'allée, merci beaucoup", "fr", "camera.driveway"),
        # In one word.
        ("Laat de opritcamera zien", "nl", "camera.driveway"),
        ("Zeig mir die Einfahrtkamera", "de", "camera.driveway"),
        ("Zeig mir die Einfahrtskamera", "de", "camera.driveway"),
        ("Toon de deurcamera", "nl", FRONT),
        ("Zeig mir die Türkamera", "de", FRONT),
        ("Door camera", "en", FRONT),
        ("Deurbelcamera", "nl", FRONT),
    ],
)
async def test_what_somebody_wants_to_see(
    tmp_path: Path, text: str, lang: str, wanted: str
) -> None:
    async with house(tmp_path) as (hm, _, _, _):
        area = hm.model.area_of("camera.driveway")
        assert area is not None
        area_name = {"nl": "Oprit", "en": "Driveway", "de": "Einfahrt", "fr": "Allée"}[lang]
        object.__setattr__(area, "name", area_name)
        found = looking.asked_for(hm, text, lang)
        assert found and found.cameras[0].entity_id == wanted


@pytest.mark.parametrize(
    "text",
    [
        "Laat de temperatuur in de keuken zien",
        "Laat de keuken zien",
        "Zet de camera uit",
        "Staat de camera aan?",
        "Camera aan",
        "Is er iemand op de camera te zien?",
        "Laat zien wat je vandaag deed",
        "Hoe warm is het buiten?",
        "Doe het licht buiten aan",
        "Is de voordeur dicht?",
        "Zie je iemand op de oprit?",
        "Wat zag de camera vannacht?",
        "Laat de camera van de oprit zien als er iemand aanbelt",
        "Laat de temperatuur buiten zien",
        "Laat de helderheid op de oprit zien",
        "Heb je een camera?",
        "Zijn er beelden?",
        "Laat een voorbeeld zien",
        "Hoi, dank je wel",
        ("Show me the temperature outside", "en"),
        ("Show me the brightness of the driveway", "en"),
        ("Do you have a camera?", "en"),
        ("Look at this", "en"),
        ("Zeig mir die Temperatur draußen", "de"),
        ("Ist das ein Bild?", "de"),
        ("Montre-moi la température dehors", "fr"),
        ("Tu as une caméra ?", "fr"),
    ],
)
async def test_what_is_about_something_else(tmp_path: Path, text: str | tuple[str, str]) -> None:
    said, lang = (text, "nl") if isinstance(text, str) else text
    async with house(tmp_path) as (hm, _, _, _):
        assert looking.asked_for(hm, said, lang) is None


async def test_it_opens_on_the_phone_where_it_was_asked(tmp_path: Path) -> None:
    async with house(tmp_path) as (hm, _, _, phone):
        mine, tablet = await phone(), await phone()
        await mine.hello()
        await tablet.hello()
        assert await mine.say("Laat de oprit zien")
        key = looking.key_of(hm, "camera.driveway")
        assert mine.last["camera"] == key and mine.last["text"].startswith("Hier is het beeld")
        assert [m["camera"] for m in mine.got if m["type"] == "show"] == [key]
        await tablet.quiet()
        assert not [m for m in tablet.got if m["type"] == "show"]


async def test_she_says_why_not(tmp_path: Path) -> None:
    """Inside while somebody is home, no camera there, one that gives nothing – and on a screen."""
    async with house(tmp_path) as (hm, _, ha, _):
        hm.model.entities["camera.living"] = Entity("camera.living", "l1", "Living", None, "living")
        assert hm.world is not None
        hm.world.states["camera.living"] = hm.world.states[FRONT]
        living = hm.model.areas["living"].name

        def said(text: str, who: str = "demo-user-1", channel: str = "phone") -> dict[str, Any]:
            reply = looking.answer(hm, text, "nl", who, channel)
            assert reply is not None
            return reply

        inside = said(f"Laat de camera in de {living} zien")
        assert "niemand thuis" in inside["text"] and "camera" not in inside
        nowhere = said("Laat de camera in de keuken zien")
        assert nowhere["text"].startswith("Daar heb ik geen camera om te laten zien. Wel hier:")
        assert living not in nowhere["text"]  # not one that is not shown now
        await ha.simulate("camera.driveway", "unavailable")
        assert "geeft nu geen beeld" in said("Laat de oprit zien")["text"]
        # On a screen: where it can – only in a house where somebody uses the app, and who stands
        # at the door is a question like any other there.
        asked = "Laat de oprit zien"
        assert looking.answer(hm, asked, "nl", "demo-user-1", "app") is None
        await hm.chat.came_by("demo-user-1", "p1")
        screen = said(asked, channel="app")
        assert "iPhone-app" in screen["text"] and "camera" not in screen
        for channel in ("app", "assist"):
            asked = "Wie staat er voor de deur?"
            assert looking.answer(hm, asked, "nl", "demo-user-1", channel) is None
        # Whoever is no administrator does not hear that there is one inside.
        for person in hm._people:
            object.__setattr__(person, "is_admin", False)
        assert said(f"Laat de camera in de {living} zien") == said(
            "Laat de camera in de keuken zien"
        )
        assert looking.asked_for(hm, f"Laat de {living} zien", "nl", False) is None


async def test_the_name_people_use(tmp_path: Path) -> None:
    """Not the number several cameras begin with, nor which stream it is."""
    async with house(tmp_path) as (hm, _, _, _):
        assert hm.cameras is not None
        for entity in hm.cameras.places():
            device = hm.model.devices[entity.device_id or ""]
            object.__setattr__(device, "name", f"A12 {entity.entity_id.split('.')[1]}")
            object.__setattr__(entity, "name", f"{device.name} High resolution channel")
        assert {c.name for c in looking.cameras(hm)} >= {"Front_door", "Driveway"}


async def test_a_camera_may_be_called_like_a_word_for_looking(tmp_path: Path) -> None:
    async with house(tmp_path) as (hm, _, _, _):
        assert hm.cameras is not None
        entity = next(e for e in hm.cameras.places() if e.entity_id == "camera.driveway")
        object.__setattr__(entity, "name", "Street View")
        object.__setattr__(entity, "device_id", None)
        found = looking.asked_for(hm, "Show me the street view", "en")
        assert found and [c.entity_id for c in found.cameras] == ["camera.driveway"]


@pytest.mark.parametrize(
    ("name", "lang"),
    [("Schuur camera", "nl"), ("Schuurcamera", "nl"), ("Shed camera", "en"), ("Abri caméra", "fr")],
)
async def test_only_the_name_of_a_camera_is_enough(tmp_path: Path, name: str, lang: str) -> None:
    async with house(tmp_path) as (hm, _, _, _):
        assert hm.cameras is not None
        entity = next(e for e in hm.cameras.places() if e.entity_id == "camera.driveway")
        object.__setattr__(entity, "name", name)
        object.__setattr__(entity, "device_id", None)
        found = looking.asked_for(hm, name, lang)
        assert found and [c.entity_id for c in found.cameras] == ["camera.driveway"]


# -- what an independent look found (29-12-2026) -------------------------------------------------


async def test_the_next_visitor_comes_through_after_somebody_closed_the_first(
    tmp_path: Path,
) -> None:
    """ "Ik kijk ernaar" closed the topic while it was quiet, and with it every later ring."""
    async with house(tmp_path) as (hm, clock, ha, _):
        await everyone_away(hm, clock, ha)
        await fire(ha, clock, "event.doorbell", "ring")
        topic = next(t for t in hm._raised if t.endswith(FRONT) and ":doorbell:" in t)
        await hm.close_notice(topic)
        count = len(camera_pushes(ha))
        await clock.advance(20)  # the same visitor: closed is closed
        await fire(ha, clock, "event.doorbell", "ring")
        assert len(camera_pushes(ha)) == count
        await clock.advance(5 * 60)
        await fire(ha, clock, "event.doorbell", "ring")
        assert "3 keer aangebeld" in camera_pushes(ha)[-1][2]


@pytest.mark.parametrize("how", ["muted", "all", "later"])
async def test_what_is_switched_off_opens_no_picture(tmp_path: Path, how: str) -> None:
    async with house(tmp_path) as (hm, clock, ha, phone):
        assert hm.router is not None
        key, now = "camera:hall:doorbell", clock.now()
        if how == "later":
            await hm.router.later("demo-user-1", key, now + timedelta(hours=8), now)
        else:
            await hm.router.mute(key if how == "muted" else ALL_CAMERAS, {}, now)
        await hm.chat.came_by("demo-user-1", "p1")
        await fire(ha, clock, "event.doorbell", "ring")
        assert "ring" not in await (await phone()).hello()
        shown = hm.test_view("nl", "hall", ["ring"], "demo-user-1")["phone"]
        assert shown["messages"] == [] and "staat uit" in shown["none"] and not shown["send"]


async def test_nothing_opens_over_an_emergency_or_before_it_is_set_up(tmp_path: Path) -> None:
    async with house(tmp_path) as (hm, clock, ha, phone):
        await fire(ha, clock, "event.doorbell", "ring")
        assert "ring" in await (await phone()).hello()
        await ha.simulate("binary_sensor.hall_smoke", "on")
        await hm.settled()
        assert hm.status.emergency is not None
        assert "ring" not in await (await phone()).hello()
        await ha.simulate("binary_sensor.hall_smoke", "off")
        await hm.settled()
        hm.activated = False
        assert "ring" not in await (await phone()).hello()


async def test_a_long_leak_does_not_hide_the_door(tmp_path: Path) -> None:
    """In the first quarter of an hour of an emergency nothing opens over it, whatever it is; after
    that somebody at the door may well be the help. During smoke never."""
    async with house(tmp_path) as (hm, clock, ha, phone):
        assert hm.world is not None

        async def ring() -> bool:
            await fire(ha, clock, "event.doorbell", "ring")
            return "ring" in await (await phone()).hello()

        snapshot = hm.world.snapshot(clock.now())
        hot = {"name": "Stekker", "temperature": {"degrees": 95.0, "digits": 0}}
        await hm._raise(Kind.EMERGENCY, "device_hot:x", "notify.device_very_hot", hot, snapshot)
        assert not await ring()
        await clock.advance(16 * 60)
        assert await ring()
        await ha.simulate("binary_sensor.hall_smoke", "on")
        await hm.settled()
        await clock.advance(16 * 60)
        assert not await ring()


async def test_a_full_disk_keeps_no_door_shut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with house(tmp_path) as (hm, clock, ha, phone):
        mine = await phone()
        await mine.hello()
        execute = hm.db.execute

        async def full(sql: str, *rest: Any) -> Any:
            if "INTO detections" in sql:
                raise sqlite3.OperationalError("database or disk is full")
            return await execute(sql, *rest)

        monkeypatch.setattr(hm.db, "execute", full)
        await fire(ha, clock, "event.doorbell", "ring")
        assert (await _state(mine))["ring"]["camera"] == looking.key_of(hm, FRONT)
        assert mine.last["text"].startswith("Er is aangebeld")


async def test_two_doorbells_in_one_place_are_two_notices(tmp_path: Path) -> None:
    async with house(tmp_path) as (hm, clock, ha, _):
        assert hm.world is not None and hm.cameras is not None
        back = "event.back_doorbell"
        hm.model.entities[back] = Entity(back, "b1", "Achterdeurbel", None, "hall", "doorbell")
        # Its own camera, on a device of its own, in the same room.
        hm.model.devices["device.back"] = Device("device.back", "Achterdeur", "hall", "x")
        hm.model.entities["camera.back"] = Entity("camera.back", "b2", "Achterdeur", "device.back")
        object.__setattr__(hm.model.entities[back], "device_id", "device.back")
        now = clock.now()
        for entity_id in (back, "camera.back"):
            ha.states[entity_id] = State(entity_id, "unknown", {}, now)
            hm.world.states[entity_id] = ha.states[entity_id]
        hm.cameras.build(hm.world.states)
        await everyone_away(hm, clock, ha)
        await fire(ha, clock, "event.doorbell", "ring")
        await clock.advance(40)
        await fire(ha, clock, back, "ring")
        images = [p[3]["image"] for p in camera_pushes(ha) if "aangebeld" in p[2]]
        assert images[0].endswith(FRONT) and images[-1].endswith("camera.back")
        assert not (camera_pushes(ha)[-1][3] or {}).get("alert_once")


async def test_home_again_after_a_restart_closes_it(tmp_path: Path) -> None:
    async with house(tmp_path) as (hm, clock, ha, _):
        await everyone_away(hm, clock, ha)
        await fire(ha, clock, "event.doorbell", "ring")
        hm.security.windows.clear()  # HouseMind started again meanwhile
        await hm.tick()
        assert [t for t in hm._raised if ":doorbell:" in t]
        await ha.simulate("person.resident_1", "home")
        await hm.tick()
        assert not [t for t in hm._raised if ":doorbell:" in t]


async def test_typed_on_one_phone_while_the_other_is_in_a_call(tmp_path: Path) -> None:
    """The picture opens where it was asked, not on the phone somebody calls with."""
    async with house(tmp_path) as (hm, _, _, phone):
        typing, calling = await phone(), await phone()
        await calling.hello()
        await typing.hello()
        session = next(p for p in hm.chat.lines).user_id
        assert session == "demo-user-1"
        assert await typing.say("Laat de oprit zien")
        assert [m for m in typing.got if m["type"] == "show"]
        await calling.quiet()
        assert not [m for m in calling.got if m["type"] == "show"]
