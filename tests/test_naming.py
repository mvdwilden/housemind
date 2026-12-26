"""Namen en indeling in Check-up (E14.3, design 130), from the side of the administrator: what
'Doe maar' changes in Home Assistant, what it never touches, and that everything can go back.
Each test fails without the build; what it checks is its docstring."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from aiohttp.test_utils import TestClient, TestServer

from housemind.ai.providers import AIResult
from housemind.brain import settings_file
from housemind.core.clock import SimulatedClock
from housemind.core.model import Device, Entity, Label, State
from housemind.demo.houses import load_demo_house
from housemind.ha.adapter import HAUser
from housemind.ha.fake import FakeHomeAssistant
from housemind.ha.websocket import WebSocketHomeAssistant
from housemind.runtime import HouseMind, Paths
from housemind.safety.gate import Layer
from housemind.server.logbook import logbook
from housemind.server.naming_view import naming_view
from housemind.server.web import create_app
from tests.test_ai import FakeAI, enable
from tests.test_screens import viewer

ROOT = Path(__file__).resolve().parents[1]
NOON = datetime(2026, 12, 7, 11, 0, tzinfo=UTC)
ADMIN, RESIDENT = "demo-user-1", "demo-user-2"
DESK, POWER, LOOSE = "light.desk", "sensor.desk_power", "light.loose"
NAME, ROOM = "naming_name:d-desk", "naming_room:d-loose"


def _device(ha: FakeHomeAssistant, device: Device, *entities: Entity) -> None:
    ha.model.devices[device.id] = device
    for entity in entities:
        ha.model.entities[entity.entity_id] = replace(
            entity, device_id=device.id, unique_id=f"u-{entity.entity_id}"
        )
        ha.states[entity.entity_id] = State(
            entity.entity_id, "off", {"friendly_name": entity.name}, NOON - timedelta(days=1)
        )


async def _start(tmp_path: Path) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    """A small house with clear names – "Keuken lamp" in the kitchen – and two that are not: a
    lamp called after its code, and a lamp for the kitchen that has no room."""
    clock = SimulatedClock(NOON)
    house = load_demo_house("simple", clock, "nl")
    ha = house.ha
    ha.users_list.append(HAUser(RESIDENT, "Bewoner 2", is_admin=False))
    code = "SW_0x00158d0001"
    _device(
        ha,
        Device("d-desk", code, "living", "zha", "Acme", "SW-1"),
        Entity(DESK, "r-desk", code, follows_device=True, original_name=code),
        Entity(POWER, "r-power", f"{code} vermogen", original_name=f"{code} vermogen"),
    )
    _device(ha, Device("d-loose", "Lamp Keuken", None, "zha"), Entity(LOOSE, "r-l", "Lamp Keuken"))
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set(house.pet_areas))
    await hm.start(autorun=False)
    for user_id in (ADMIN, RESIDENT):
        await hm.db.execute(
            "INSERT INTO people(user_id, display_name, level, created) VALUES(?,?,?,?)",
            (user_id, f"Bewoner {user_id[-1]}", 4, clock.now().isoformat()),
        )
    await hm._refresh_people()
    return hm, clock, ha


async def _items(hm: HouseMind) -> dict[str, dict[str, Any]]:
    return {item["key"]: item for item in (await naming_view(hm))["items"]}


# -- looking ------------------------------------------------------------------------------------


async def test_it_shows_now_and_the_proposal_and_changes_nothing(tmp_path: Path) -> None:
    """The lamp with a code is a lamp, in the way this house names things; the lamp without a
    room belongs in the kitchen. Looking, and a day of living, change nothing."""
    hm, clock, ha = await _start(tmp_path)
    items = await _items(hm)
    assert items[NAME]["now"] == "SW_0x00158d0001" and items[NAME]["to"] == "Woonkamer lamp"
    assert items[NAME]["room"] == "Woonkamer" and items[NAME]["icon"] == "lamp"
    assert items[ROOM]["now"] == "" and items[ROOM]["to"] == "Keuken" and items[ROOM]["ticked"]
    for _ in range(24):
        await clock.advance(3600)
        hm._last_review = None
        await hm.tick()
        await hm.settled()
    assert ha.order_writes == []
    await hm.stop()


async def test_a_thing_is_never_called_after_a_resident(tmp_path: Path) -> None:
    """With the room out of the names, 'Woonkamer Sophie' would be just 'Sophie': HouseMind knows
    that is someone who lives here, and leaves the name as it is."""
    hm, _, ha = await _start(tmp_path)
    ha.users_list.append(HAUser("demo-user-3", "Sophie", is_admin=False))
    for key, name in (("cast", "Woonkamer Sophie"), ("radio", "Woonkamer radio")):
        _device(
            ha,
            Device(f"d-{key}", name, "living", "cast"),
            Entity(f"media_player.{key}", f"r-{key}", name),
        )
    await hm._refresh_model()
    await hm._refresh_labels()
    assert await hm.naming_style("short")
    items = await _items(hm)
    assert "naming_name:d-cast" not in items
    assert items["naming_name:d-radio"]["to"] == "Radio"
    await hm.stop()


async def test_laat_zo_is_not_asked_again(tmp_path: Path) -> None:
    """'Laat zo' takes it off the list, until an administrator turns that back."""
    hm, _, _ = await _start(tmp_path)
    assert await hm.tidy_choose(NAME, "leave", ADMIN)
    assert NAME not in await _items(hm)
    assert await hm.tidy_undo_choice(NAME)
    assert NAME in await _items(hm)
    await hm.stop()


async def test_what_is_broken_needs_no_better_name(tmp_path: Path) -> None:
    """A thing Check-up already calls double or gone is not in the list too – also not when it is
    on one card with others of its integration."""
    clock = SimulatedClock(NOON)
    house = load_demo_house("extended", clock, "nl")
    gone, code = "switch.old_freezer", "SW_0x00158d0001"
    devices = house.ha.model.devices
    devices[gone] = replace(devices[gone], name=code)
    house.ha.model.entities[gone] = replace(house.ha.model.entities[gone], name=code)
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path), set(house.pet_areas))
    await hm.start(autorun=False)
    await hm.naming_load()
    assert gone in {p.entity_id for p in await hm.naming_look()}
    await clock.advance(16 * 60)
    hm._last_review = None
    await hm.tick()
    await hm.settled()
    card = next(f for f in hm.tidy_findings if f.kind == "not_provided_group")
    assert gone in card.follows
    assert gone not in {p.entity_id for p in await hm.naming_look()}
    await hm.stop()


# -- 'Doe maar' ------------------------------------------------------------------------------------


async def test_doe_maar_changes_the_name_and_never_an_id(tmp_path: Path) -> None:
    """The device gets its new name, the part that bears the old name goes along, and the lamp
    that follows its device gets none of its own. Every id stays; HouseMind knows it at once."""
    hm, _, ha = await _start(tmp_path)
    ids = set(ha.model.entities)
    assert await hm.naming_do([{"key": NAME}], ADMIN) == {"done": 1, "failed": 0}
    assert ha.model.devices["d-desk"].name == "Woonkamer lamp"
    assert ha.model.devices["d-desk"].named_by_person
    assert ha.model.entities[POWER].name == "Woonkamer lamp vermogen"
    named = {target for _, target, changes in ha.order_writes if "name" in changes}
    assert named == {"d-desk", POWER}
    assert set(ha.model.entities) == ids
    assert hm.model.devices["d-desk"].name == "Woonkamer lamp"
    assert NAME not in await _items(hm)
    await hm.stop()


async def test_what_people_say_goes_on_working(tmp_path: Path) -> None:
    """The old name stays a name to say; names someone gave it before stay too."""
    hm, _, ha = await _start(tmp_path)
    ha.aliases[DESK] = ["Bureaulamp"]
    await hm.naming_do([{"key": NAME}], ADMIN)
    assert ha.aliases[DESK] == ["Bureaulamp", "SW_0x00158d0001"]
    assert POWER not in ha.aliases  # nobody says the name of a meter
    await hm.stop()


async def test_an_administrator_may_say_the_name_and_the_room(tmp_path: Path) -> None:
    """Their own name, without spaces around it; a room that is not there does nothing."""
    hm, _, ha = await _start(tmp_path)
    wanted = [{"key": NAME, "value": "  Leeslamp \n bureau "}, {"key": ROOM, "value": "moon"}]
    assert await hm.naming_do(wanted, ADMIN) == {"done": 1, "failed": 1}
    assert ha.model.devices["d-desk"].name == "Leeslamp bureau"
    assert ha.model.devices["d-loose"].area_id is None
    assert await hm.naming_do([{"key": ROOM, "value": "hall"}], ADMIN) == {"done": 1, "failed": 0}
    assert ha.model.devices["d-loose"].area_id == "hall"
    area = hm.model.area_of(LOOSE)
    assert area is not None and area.id == "hall"  # the rules of the hall hold for it now
    await hm.stop()


async def test_only_what_is_in_the_list_can_be_changed(tmp_path: Path) -> None:
    """A key that is no proposal does nothing: not for another device, not for another kind."""
    hm, _, ha = await _start(tmp_path)
    wanted = [{"key": "naming_name:light.kitchen", "value": "X"}, {"key": "x"}, {}]
    assert await hm.naming_do(wanted, ADMIN) == {"done": 0, "failed": 0}
    assert ha.order_writes == []
    await hm.stop()


async def test_a_label_comes_beside_the_others_and_a_new_one_is_made_once(tmp_path: Path) -> None:
    """Two sockets with a lamp: one new label, for both. A label that was there stays."""
    hm, _, ha = await _start(tmp_path)
    ha.model.labels["mine"] = Label("mine", "Van mij")
    for i in (1, 2):
        _device(
            ha,
            Device(f"d-s{i}", f"Woonkamer stekker {i}", "living", "zha", labels=("mine",)),
            Entity(f"switch.s{i}", f"r-s{i}", f"Woonkamer stekker {i}"),
        )
    await hm._refresh_model()
    assert hm.gate is not None
    hm.gate.state.roles.update({"switch.s1": "light", "switch.s2": "light"})
    keys = ["naming_label:d-s1", "naming_label:d-s2"]
    items = await _items(hm)
    assert all(items[k]["fresh"] and not items[k]["ticked"] for k in keys)
    assert items[keys[0]]["now"] == "Van mij" and items[keys[0]]["to"] == "Licht"
    assert (await hm.naming_do([{"key": k} for k in keys], ADMIN))["done"] == 2
    made = [label for label in ha.model.labels.values() if label.name == "Licht"]
    assert len(made) == 1
    assert ha.model.devices["d-s1"].labels == ("mine", made[0].id)
    assert ha.model.devices["d-s2"].labels == ("mine", made[0].id)
    assert (await hm.naming_back(ADMIN))["back"] == 2
    assert ha.model.devices["d-s1"].labels == ("mine",)
    assert made[0].id in ha.model.labels  # HouseMind deletes nothing
    await hm.stop()


async def test_what_home_assistant_refuses_stays_in_the_list(tmp_path: Path) -> None:
    """A change that fails is said, and is still there to try again; the rest goes on."""
    hm, _, ha = await _start(tmp_path)
    ha.registry_refuses.add("d-desk")
    result = await hm.naming_do([{"key": NAME}, {"key": ROOM}], ADMIN)
    assert result == {"done": 1, "failed": 1}
    assert NAME in await _items(hm)
    assert [d["kind"] for d in (await naming_view(hm))["done"]] == ["room"]
    await hm.stop()


async def test_the_gate_lets_only_a_person_and_only_these_fields(tmp_path: Path) -> None:
    """Never an id, never switching off or hiding; never from a rule or an AI; not while the
    alarm goes. Putting back is always allowed."""
    hm, clock, ha = await _start(tmp_path)
    gate = hm.gate
    assert gate is not None

    async def ask(changes: dict[str, Any], layer: Layer = Layer.PERSON_ANSWER) -> str | None:
        done = await gate.submit_naming("entity", DESK, changes, layer, clock.now(), ADMIN)
        return done.reason

    for changes in ({"new_entity_id": "light.x"}, {"disabled_by": "user"}, {"hidden_by": "user"}):
        assert await ask(changes) == "not_allowed", changes
    assert await ask({}) == "not_allowed"
    for layer in (Layer.AI, Layer.HOUSE_RULE):
        assert await ask({"name": "X"}, layer) == "person_only"
    gate.state.alarm = True
    assert await ask({"name": "X"}) == "paused"
    assert ha.order_writes == []
    assert await ask({"name": None}, Layer.RESTORE) is None
    await hm.stop()


# -- 'Zet terug' ---------------------------------------------------------------------------------


async def test_zet_terug_gives_everything_as_it_was(tmp_path: Path) -> None:
    """The name of the integration, the part that went along, the room, the names to say: as
    before 'Doe maar'. And then it is a proposal again."""
    hm, _, ha = await _start(tmp_path)
    before = (dict(ha.model.devices), dict(ha.model.entities))
    ha.aliases[DESK] = ["Bureaulamp"]
    await hm.naming_do([{"key": NAME}, {"key": ROOM}], ADMIN)
    done = (await naming_view(hm))["done"]
    assert [(d["kind"], d["was"], d["now"]) for d in done] == [
        ("room", "", "Keuken"),
        ("name", "SW_0x00158d0001", "Woonkamer lamp"),
    ]
    assert await hm.naming_back(ADMIN) == {"back": 2, "kept": 0, "failed": 0}
    assert (ha.model.devices, ha.model.entities) == before
    assert ha.aliases[DESK] == ["Bureaulamp"]
    view = await naming_view(hm)
    assert view["done"] == [] and {NAME, ROOM} <= {i["key"] for i in view["items"]}
    await hm.stop()


async def test_one_of_them_goes_back(tmp_path: Path) -> None:
    hm, _, ha = await _start(tmp_path)
    await hm.naming_do([{"key": NAME}, {"key": ROOM}], ADMIN)
    row = next(d for d in (await naming_view(hm))["done"] if d["kind"] == "room")
    assert (await hm.naming_back(ADMIN, row["id"]))["back"] == 1
    assert ha.model.devices["d-loose"].area_id is None
    assert ha.model.devices["d-desk"].name == "Woonkamer lamp"
    await hm.stop()


async def test_what_someone_changed_since_stays_theirs(tmp_path: Path) -> None:
    """Someone gave the lamp another name in Home Assistant: 'Zet terug' leaves it, with
    everything that goes with it – and says so."""
    hm, _, ha = await _start(tmp_path)
    await hm.naming_do([{"key": NAME}, {"key": ROOM}], ADMIN)
    await ha.set_in_registry("device", "d-desk", {"name": "Mijn lamp"})
    assert await hm.naming_back(ADMIN) == {"back": 1, "kept": 1, "failed": 0}
    assert ha.model.devices["d-desk"].name == "Mijn lamp"
    assert ha.model.entities[POWER].name == "Woonkamer lamp vermogen"
    assert (await naming_view(hm))["done"] == []
    await hm.stop()


async def test_new_names_stay_when_housemind_goes(tmp_path: Path) -> None:
    """Giving the house back (E13.19) leaves the names: they are Home Assistant's now."""
    hm, _, ha = await _start(tmp_path)
    await hm.naming_do([{"key": NAME}], ADMIN)
    assert (await hm.give_back(True, ADMIN, unlink=False))["ok"]
    assert ha.model.devices["d-desk"].name == "Woonkamer lamp"
    await hm.stop()


# -- the screen, the Logboek and the message -------------------------------------------------------


async def _next(ws: Any, what: str = "naming") -> dict[str, Any]:
    while True:
        message = await ws.receive_json(timeout=5)
        if message["type"] == "data" and message.get("what") == what:
            return message["data"]  # type: ignore[no-any-return]


async def test_the_page_is_only_for_administrators(tmp_path: Path) -> None:
    """A resident sees nothing of it and changes nothing; an administrator looks, does, puts
    back, leaves and chooses how the house names things."""
    hm, _, ha = await _start(tmp_path)
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        other = await client.ws_connect("/api/ws", headers={"X-Remote-User-Id": RESIDENT})
        await other.send_json({"type": "hello", "browserLanguage": "nl"})
        await other.send_json({"type": "get", "what": "naming"})
        await other.send_json({"type": "naming", "do": "apply", "items": [{"key": NAME}]})
        await other.send_json({"type": "naming", "do": "style", "style": "short"})
        ws = await client.ws_connect("/api/ws", headers={"X-Remote-User-Id": ADMIN})
        await ws.send_json({"type": "hello", "browserLanguage": "nl"})
        await ws.send_json({"type": "get", "what": "naming"})
        before = await _next(ws)
        assert ha.order_writes == [] and before["style"] == "keep"
        assert {NAME, ROOM} <= {i["key"] for i in before["items"]}
        assert {"id": "kitchen", "name": "Keuken"} in before["rooms"]
        await ws.send_json({"type": "naming", "do": "apply", "items": [{"key": ROOM}]})
        after = await _next(ws)
        assert after["done"][0]["now"] == "Keuken"
        await ws.send_json({"type": "naming", "do": "back", "id": after["done"][0]["id"]})
        assert (await _next(ws))["done"] == []
        await ws.send_json({"type": "naming", "do": "leave", "key": ROOM})
        assert ROOM not in {i["key"] for i in (await _next(ws))["items"]}
        await ws.send_json({"type": "tidy", "do": "undo_choice", "key": ROOM})
        assert ROOM in {i["key"] for i in (await _next(ws))["items"]}
        await ws.send_json({"type": "naming", "do": "style", "style": "short"})
        short = await _next(ws)
        assert short["style"] == "short"
        assert "naming_name:light.kitchen" in {i["key"] for i in short["items"]}
    await hm.stop()


async def test_the_logboek_says_who_changed_how_many(tmp_path: Path) -> None:
    """One line for one 'Doe maar', and one for putting it back: not one per thing."""
    hm, clock, _ = await _start(tmp_path)
    await hm.naming_do([{"key": NAME}, {"key": ROOM}], ADMIN)
    await clock.advance(60)
    await hm.naming_back(ADMIN)
    found = await logbook(hm, await viewer(hm, 4), ADMIN, "nl")
    lines = [i["text"] for i in found["items"] if i["type"] == "naming"]
    assert lines == [
        "Namen en indeling: 2 dingen teruggezet, door Bewoner 1.",
        "Namen en indeling: 2 dingen aangepast in Home Assistant, door Bewoner 1.",
    ]
    await hm.stop()


async def test_forget_me_takes_the_name_off_what_they_did(tmp_path: Path) -> None:
    """'Vergeet mij' (E15.6): what was changed stays and can still go back, without who did it."""
    hm, _, _ = await _start(tmp_path)
    await hm.naming_do([{"key": NAME}, {"key": ROOM}], ADMIN)
    done = await hm.naming_done()
    await hm.naming_back(ADMIN, done[0]["id"])
    assert await hm.forget_me(ADMIN)
    rows = await hm.db.fetchall("SELECT user_id, back_by FROM naming_changes")
    assert [(r["user_id"], r["back_by"]) for r in rows] == [(None, None), (None, None)]
    assert len(await hm.naming_done()) == 1
    await hm.stop()


async def _hour(hm: HouseMind, clock: SimulatedClock, hours: int = 1) -> list[dict[str, Any]]:
    for _ in range(hours):
        await clock.advance(3600)
        hm._last_review = None
        await hm.tick()
        await hm.settled()
    rows = await hm.db.fetchall(
        "SELECT topic, kind, concerns, text_key, params FROM notifications "
        "WHERE topic LIKE 'tidy:%'"
    )
    return [{**dict(r), "params": json.loads(r["params"])} for r in rows]


async def test_the_line_waits_until_housemind_is_set_up(tmp_path: Path) -> None:
    """Right after installing, HouseMind says nothing at all yet. The line is not lost: it comes
    once it is set up."""
    hm, clock, ha = await _start(tmp_path)
    for i in (1, 2, 3):
        _device(
            ha,
            Device(f"d-x{i}", f"Lamp Gang {i}", None, "zha"),
            Entity(f"light.x{i}", f"r-x{i}", f"Lamp Gang {i}"),
        )
    await hm._refresh_model()
    hm.activated = False
    assert await _hour(hm, clock, 30) == []
    hm.activated = True
    assert [r for r in await _hour(hm, clock, 72) if r["topic"] == "tidy:naming"]
    await hm.stop()


async def test_one_line_after_installing_and_never_again(tmp_path: Path) -> None:
    """With three or more things that could be clearer: one line for the administrators, in the
    bundle, not on a day Check-up says something else. Two are no reason for a line."""
    hm, clock, ha = await _start(tmp_path)
    assert not [r for r in await _hour(hm, clock, 2) if r["topic"] == "tidy:naming"]
    for i in (1, 2, 3):
        _device(
            ha,
            Device(f"d-x{i}", f"Lamp Gang {i}", None, "zha"),
            Entity(f"light.x{i}", f"r-x{i}", f"Lamp Gang {i}"),
        )
    await hm._refresh_model()
    seen: dict[str, list[int]] = {}
    for hour in range(72):
        for row in await _hour(hm, clock):
            seen.setdefault(row["topic"], []).append(hour)
    assert len([t for t in seen if t == "tidy:naming"]) == 1
    rows = [r for r in await _hour(hm, clock) if r["topic"] == "tidy:naming"]
    assert len(rows) == 1 and rows[0]["kind"] == "info" and rows[0]["concerns"] == "admins"
    text = hm.languages.text("nl", rows[0]["text_key"], **rows[0]["params"])
    assert "duidelijker" in text and "Bekijken" in text
    days: dict[str, list[str]] = {}
    for row in await hm.db.fetchall(
        "SELECT topic, at FROM notifications "
        "WHERE topic IN ('tidy:naming', 'tidy:overview') OR topic LIKE 'tidy:new:%'"
    ):
        day = datetime.fromisoformat(row["at"]).astimezone(ZoneInfo("Europe/Amsterdam")).date()
        days.setdefault(str(day), []).append(row["topic"])
    assert all(len(topics) == 1 for topics in days.values()), days
    await hm.stop()


async def test_the_choice_travels_in_the_settings_file(tmp_path: Path) -> None:
    """How the house names its things goes along to a new installation; what HouseMind changed
    in this Home Assistant does not."""
    hm, _, _ = await _start(tmp_path / "a")
    assert await hm.naming_style("short") and not await hm.naming_style("x")
    made = await settings_file.make(hm)
    assert made["settings"]["naming_style"] == "short"
    other, _, _ = await _start(tmp_path / "b")
    assert (await naming_view(other))["style"] == "keep"
    assert (await settings_file.apply(other, made))["ok"]
    assert (await naming_view(other))["style"] == "short"
    await hm.stop()
    await other.stop()


# -- with an AI ----------------------------------------------------------------------------------


class NamingAI(FakeAI):
    """An AI that calls an Acme media player an amplifier, and is not sure of the rest."""

    def __init__(self) -> None:
        super().__init__([])

    async def complete(self, system: str, user: str, model: str, max_tokens: int) -> AIResult:
        self.sent.append((system, user, model))
        data = json.loads(user.removeprefix("<data>\n").removesuffix("\n</data>"))
        reply: dict[str, Any] = {}
        if "devices" in data:
            reply["names"] = {
                label: {"name": "versterker", "certainty": 0.9}
                if facts["domain"] == "media_player"
                else {"name": "iets", "certainty": 0.2}
                for label, facts in data["devices"].items()
            }
        return AIResult(ok=True, text=json.dumps(reply), input_tokens=900, output_tokens=300)

    def asked(self) -> list[dict[str, Any]]:
        sent = [u for _, u, _ in self.sent if '"devices"' in u]
        return [
            dict(json.loads(u.removeprefix("<data>\n").removesuffix("\n</data>"))["devices"])
            for u in sent
        ]


async def test_an_ai_says_what_it_is_and_gets_no_name(tmp_path: Path) -> None:
    """A technical name HouseMind has no word for: the AI gets the kind, the make and the type,
    and says 'versterker'. It stands as a proposal from AI, unticked. Never the name a person
    gave, and no camera or lock."""
    hm, _, ha = await _start(tmp_path)
    _device(
        ha,
        Device("d-amp", "TDX-3400-4F2A9D", "living", "acme", "Acme", "TDX-34"),
        Entity("media_player.amp", "r-amp", "TDX-3400-4F2A9D"),
    )
    _device(
        ha,
        Device("d-own", "0xEMMA12345", "living", "x", "Acme", "Z-99", named_by_person=True),
        Entity("sensor.own", "r-own", "0xEMMA12345"),
    )
    _device(
        ha,
        Device("d-lock", "DL_0x00158d0009", "hall", "x", "Acme", "Bolt"),
        Entity("lock.front", "r-lock", "DL_0x00158d0009"),
        Entity("sensor.front", "r-front", "DL_0x00158d0009 x"),
    )
    await hm._refresh_model()
    key = "naming_name:d-amp"
    assert (await _items(hm))[key]["to"] == ""
    fake = NamingAI()
    await enable(hm, fake)
    assert hm.read_house_soon(now=True)
    await hm.ai_jobs.idle()
    asked = fake.asked()
    assert len(asked) == 1
    amp = next(f for f in asked[0].values() if f["domain"] == "media_player")
    assert amp["manufacturer"] == "Acme" and amp["model"] == "TDX-34"
    said = json.dumps(asked)
    for never in ("4F2A9D", "EMMA", "lock", "Bolt", "Woonkamer", "0x00158d"):
        assert never not in said, never
    item = (await _items(hm))[key]
    assert item["to"] == "Woonkamer versterker" and item["ai"] and not item["ticked"]
    assert (await _items(hm))["naming_name:d-own"]["to"] == ""  # not sure: a person says it
    # Asked once; and it is still there after a restart.
    hm.read_house_soon(now=True)
    await hm.ai_jobs.idle()
    assert len(fake.asked()) == 1
    assert await hm.db.get_setting("naming_ai") == {"d-amp": "Versterker"}
    assert ha.order_writes == []
    await hm.stop()


async def test_without_an_ai_it_works_too(tmp_path: Path) -> None:
    """No AI: the same list, and a person types the names HouseMind has no word for."""
    hm, _, ha = await _start(tmp_path)
    _device(
        ha,
        Device("d-amp", "TDX-3400-4F2A9D", "living", "acme"),
        Entity("media_player.amp", "r-amp", "TDX-3400-4F2A9D"),
    )
    await hm._refresh_model()
    key = "naming_name:d-amp"
    assert await hm.naming_do([{"key": key}], ADMIN) == {"done": 0, "failed": 1}
    assert (await hm.naming_do([{"key": key, "value": "Versterker"}], ADMIN))["done"] == 1
    assert ha.model.devices["d-amp"].name == "Versterker"
    await hm.stop()


# -- what goes to Home Assistant -------------------------------------------------------------------


async def test_the_words_home_assistant_understands() -> None:
    """A device's name is the one a person gives it, so the integration's stays underneath; an
    entity's fields go as they are; anything else never goes out."""
    ha = WebSocketHomeAssistant(SimulatedClock(NOON), "token")
    sent: list[dict[str, Any]] = []

    async def command(message: dict[str, Any], *_: Any, **__: Any) -> Any:
        sent.append(message)
        return {"entity_entry": {"aliases": ["x"]}, "aliases": [None, "x"], "label_id": "l1"}

    ha._command = command  # type: ignore[method-assign]
    assert (await ha.set_in_registry("device", "d1", {"name": "Lamp"})).ok
    assert (await ha.set_in_registry("entity", "light.x", {"area_id": "hall"})).ok
    assert not (await ha.set_in_registry("entity", "light.x", {"new_entity_id": "light.y"})).ok
    assert not (await ha.set_in_registry("device", "d1", {"disabled_by": "user"})).ok
    assert await ha.new_label("Licht", "mdi:lightbulb") == "l1"
    assert await ha.spoken_names("light.x") == [None, "x"]
    assert sent == [
        {"type": "config/device_registry/update", "device_id": "d1", "name_by_user": "Lamp"},
        {"type": "config/entity_registry/update", "entity_id": "light.x", "area_id": "hall"},
        {"type": "config/label_registry/create", "name": "Licht", "icon": "mdi:lightbulb"},
        {"type": "config/entity_registry/get", "entity_id": "light.x"},
    ]
