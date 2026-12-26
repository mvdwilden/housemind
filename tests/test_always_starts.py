"""HouseMind always starts (E13.13, E13.21, E16.6; audit of 0.4.58): one mistake in a file, in
its memory or in what Home Assistant says costs that one thing, never the eye on smoke and
water. Each test fails on 0.4.58."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestServer

from housemind.brain import settings_file
from housemind.brain.start_over import factory_reset, start_safely, the_word
from housemind.core.clock import SimulatedClock, SystemClock
from housemind.core.model import Source
from housemind.demo.houses import load_demo_house
from housemind.ha.translate import parse_state
from housemind.ha.websocket import WebSocketHomeAssistant
from housemind.memory.database import Database
from housemind.runtime import HouseMind, Paths
from housemind.safety.emergency import Emergency
from tests.ha_ws_server import TOKEN, FakeWsServer

ROOT = Path(__file__).resolve().parents[1]
EVENING = datetime(2026, 12, 21, 19, 0, tzinfo=UTC)
SMOKE = "binary_sensor.kitchen_smoke"


def build(data: Path, own: Path | None = None) -> HouseMind:
    clock = SimulatedClock(EVENING)
    house = load_demo_house("family_home", clock, "nl")
    house.ha.notify_services.add("persistent_notification")
    knowledge = [ROOT / "knowledge", *([own] if own is not None else [])]
    return HouseMind(clock, house.ha, Paths(knowledge, data), set())


async def guards(hm: HouseMind) -> None:
    """Whatever is wrong, smoke still puts the lamps on."""
    await hm.ha.simulate(SMOKE, "on")  # type: ignore[attr-defined]
    await hm.settled()
    assert hm.status.emergency is Emergency.SMOKE
    assert hm.ha.states["light.kitchen"].state == "on"  # type: ignore[attr-defined]


OWN_FILES = (
    "languages/nl.yaml",
    "catalog/x.yaml",
    "skills/x.yaml",
    "scenes/x.yaml",
    "themes/x.yaml",
    "security/cameras.yaml",
    "security/guarded.yaml",
    "vesta/nl.yaml",
    "names/nl.yaml",
    "news/nl.yaml",
    "countries/nl.yaml",
    "energy/managers.yaml",
    "energy/integrations.yaml",
    "energy/price_basis.yaml",
    "manual/help-links.yaml",
    "hand.yaml",
    "settings.yaml",
    "labels.yaml",
    "naming.yaml",
    "tested_ha.yaml",
    "speech_engines.yaml",
    "ai_tasks.yaml",
)


@pytest.mark.parametrize(
    ("mistake", "text"),
    [
        ("a forgotten bracket", "a: [1, 2\n b: {"),
        ("a list", "- this\n- is\n- a list\n"),
        ("another shape", "{skills: 3, scenes: x, settings: {a: 1}, languages: 4, a: {b: [1]}}"),
        ("not text", "\x00\x01"),
    ],
)
async def test_a_mistake_in_a_file_of_ones_own(tmp_path: Path, mistake: str, text: str) -> None:
    """Such a mistake in any file HouseMind reads – all of them wrong at once here: it starts,
    with its own knowledge, and an administrator hears which files are left out."""
    own = tmp_path / "own"
    for name in OWN_FILES:
        path = own / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    hm = build(tmp_path / "data", own)
    await hm.start(autorun=False)
    assert hm.safe_mode is None and hm.activated
    assert hm.languages.text("nl", "safe.title") == "HouseMind staat in de veilige stand"
    assert "light_on_entry" in hm.skill_params and hm.catalog.kinds
    told = [t for t in hm._raised if t.startswith("left_out:file:")]
    if mistake != "another shape":
        assert "left_out:file:labels.yaml" in told and "left_out:file:hand.yaml" in told
        note = await hm.db.fetchone(
            "SELECT text_key, params FROM notifications WHERE topic = ?", (told[0],)
        )
        assert note is not None and "why" in note["params"]
    await guards(hm)
    await hm.stop()


async def test_a_file_that_is_right_again_is_told_no_more(tmp_path: Path) -> None:
    """The message goes by itself at the next start."""
    own = tmp_path / "own"
    own.mkdir()
    (own / "labels.yaml").write_text("parts: [", encoding="utf-8")
    hm = build(tmp_path / "data", own)
    await hm.start(autorun=False)
    assert "left_out:file:labels.yaml" in hm._raised
    await hm.stop()
    (own / "labels.yaml").write_text("parts: {}\n", encoding="utf-8")
    hm = build(tmp_path / "data", own)
    await hm.start(autorun=False)
    assert "left_out:file:labels.yaml" not in hm._raised
    await hm.stop()


async def test_a_damaged_memory_is_the_safe_mode(tmp_path: Path) -> None:
    """After a power cut the file is no database any more: it stays as it is, and only the
    emergency reactions work."""
    (tmp_path / "housemind.db").write_bytes(b"not a database at all, " * 100)
    hm = build(tmp_path)
    await hm.start(autorun=False)
    assert hm.safe_mode == "damaged"
    kept = (tmp_path / "housemind.db").read_bytes()
    assert kept.startswith(b"not a database at all")
    await guards(hm)
    await hm.stop()


async def test_a_full_disk_still_guards_the_house(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing can be written anywhere: HouseMind runs from memory."""
    real = Database._connect

    def full(self: Database, where: str | None = None) -> sqlite3.Connection:
        if where is None:
            raise sqlite3.OperationalError("database or disk is full")
        return real(self, where)

    monkeypatch.setattr(Database, "_connect", full)
    hm = build(tmp_path)
    await hm.start(autorun=False)
    assert hm.safe_mode == "full"
    await guards(hm)
    await hm.stop()


async def test_whatever_else_goes_wrong_ends_in_the_safe_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last safety net: a fault nobody thought of, halfway through the start."""

    async def broken(self: HouseMind) -> None:
        if self.start_safe is None:
            raise RuntimeError("something nobody thought of")

    monkeypatch.setattr(HouseMind, "_load_days", broken)
    first = build(tmp_path)
    hm = await start_safely(first, lambda: first.ha)
    assert hm is not first and hm.safe_mode == "start" and not hm.activated
    for lang in ("nl", "en", "de", "fr"):
        for why in ("start", "full", "damaged", "unwritable"):
            assert hm.languages.text(lang, f"safe.{why}") != f"safe.{why}"
    await guards(hm)
    # And nothing is erased here: it promised to leave the data as it is.
    word = the_word(hm, "nl")
    assert await factory_reset(hm, word, "nl", None) == {"ok": False, "reason": "safe"}
    assert not hm.restart_requested.is_set()
    await hm.stop()


async def test_a_damaged_house_rule_costs_only_that_rule(tmp_path: Path) -> None:
    """The others keep protecting, and an administrator hears which one no longer does."""
    hm = build(tmp_path)
    await hm.start(autorun=False)
    insert = (
        "INSERT INTO house_rules(created, scope_type, scope_id, effect, action, time_from,"
        " source_text) VALUES('x', 'house', '*', 'never', 'close', ?, ?)"
    )
    await hm.db.execute(insert, ("25:99", "nooit na vijfentwintig uur"))
    await hm.db.execute(insert, ("22:00", "nooit na tien uur"))
    await hm.stop()
    hm = build(tmp_path)
    await hm.start(autorun=False)
    assert hm.safe_mode is None and [r.source_text for r in hm.rules.rules] == ["nooit na tien uur"]
    assert "left_out:rule:nooit na vijfentwintig uur" in hm._raised
    await hm.stop()


def test_a_time_zone_nobody_knows() -> None:
    """Every hour is off then, but the house is guarded."""
    from housemind.runtime import known_zone

    assert known_zone("Mars/Base") == "UTC" and known_zone("") == "UTC"
    assert known_zone("Europe/Amsterdam") == "Europe/Amsterdam"


async def test_what_someone_chose_survives_a_restart(tmp_path: Path) -> None:
    """A thermostat set by hand, an update, and HouseMind still keeps off it as long as it would
    have – and no longer than that."""
    hm = build(tmp_path)
    await hm.start(autorun=False)
    chosen = next(e for e in hm.model.entities if e.startswith("climate."))
    await hm.ha.simulate(chosen, "heat", {"temperature": 22.5}, by=Source.PERSON)  # type: ignore[attr-defined]
    await hm.settled()
    assert hm.gate is not None
    until = hm.gate.state.people_win_until[chosen]
    await hm.stop()
    again = build(tmp_path)
    await again.start(autorun=False)
    assert again.gate is not None
    assert again.gate.state.people_win_until[chosen] == until
    assert chosen in again.gate.state.hand_at
    await again.stop()
    later = build(tmp_path)
    await later.clock.advance((until - EVENING).total_seconds())  # type: ignore[attr-defined]
    await later.start(autorun=False)
    assert later.gate is not None and chosen not in later.gate.state.people_win_until
    await later.stop()


# -- what Home Assistant says ---------------------------------------------------------------


async def on_the_line(fake: FakeWsServer) -> tuple[WebSocketHomeAssistant, TestServer]:
    server = TestServer(fake.app())
    await server.start_server()
    ha = WebSocketHomeAssistant(
        SystemClock(), TOKEN, url=str(server.make_url("/api/websocket")), timeout_s=5
    )
    ha.retry_delays = (0.02, 0.05, 0.05)
    return ha, server


async def until(so: Callable[[], bool]) -> None:
    """Wait for it, two seconds at most."""
    for _ in range(200):
        if so():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it did not happen")


@pytest.mark.parametrize(
    "refused",
    [
        "config/floor_registry/list",
        "config/area_registry/list",
        "config/device_registry/list",
        "config/entity_registry/list",
        "auth/current_user",
    ],
)
async def test_a_list_home_assistant_refuses_costs_only_that_list(refused: str) -> None:
    """An older Home Assistant without floors, or a token that may not see a registry."""
    fake = FakeWsServer()
    fake.refuse[refused] = "unknown_command"
    ha, server = await on_the_line(fake)
    try:
        await ha.connect()
        assert "light.kitchen" in (await ha.load_model()).entities
    finally:
        await ha.close()
        await server.close()


async def test_odd_rows_and_values_cost_only_themselves() -> None:
    """An entity without an id, colour modes that are empty, a number that is a word, and a
    unit that is a number: that one kept the house from starting."""
    fake = FakeWsServer()
    lamp = fake.states["light.kitchen"]
    odd = {**lamp["attributes"], "supported_color_modes": None, "supported_features": "x"}
    fake.replace["get_states"] = [
        {"state": "on"},
        {**lamp, "attributes": odd, "last_changed": "yesterday"},
        {**lamp, "entity_id": "light.hall"},
        {"entity_id": "sensor.odd", "state": "1", "attributes": {"unit_of_measurement": 3}},
        {"entity_id": "sensor.empty", "state": "1", "attributes": "none"},
    ]
    fake.replace["config/area_registry/list"] = [{"name": "Nowhere"}, {"area_id": "hall"}]
    ha, server = await on_the_line(fake)
    try:
        await ha.connect()
        model = await ha.load_model()
        assert {"light.kitchen", "light.hall"} <= set(model.entities)
        assert set(model.areas) == {"hall"}
        states = await ha.get_states()
        assert states["sensor.odd"].attributes["unit_of_measurement"] == "3"  # text is text
        assert states["sensor.empty"].attributes == {}
    finally:
        await ha.close()
        await server.close()


async def test_a_line_that_keeps_dropping_is_found_again_once() -> None:
    """The Supervisor signs in and hangs up while Home Assistant restarts. Each time that
    happened, 0.4.58 started one more search beside the others, and one event was handled 11 to
    1700 times."""
    fake = FakeWsServer()
    ha, server = await on_the_line(fake)
    seen: list[str] = []
    back: list[bool] = []

    async def heard(change: Any) -> None:
        seen.append(change.entity_id)

    async def told(connected: bool) -> None:
        back.append(connected)

    try:
        await ha.connect()
        ha.on_state_change(heard)
        ha.on_connection(told)
        fake.hanging_up = 6
        fake.subscriptions.clear()
        for ws in list(fake.sockets):
            fake.sockets.remove(ws)
            await ws.close()
        most = 0
        for _ in range(200):
            searching = [t for t in asyncio.all_tasks() if t.get_name() == "housemind-ha-again"]
            most = max(most, len(searching))
            if back and back[-1] and not searching:
                break
            await asyncio.sleep(0.01)
        assert ha.connected and most == 1 and back == [False, True]
        old = fake.states["light.kitchen"]
        await fake.push_state_changed("light.kitchen", old, {**old, "state": "on"})
        await asyncio.sleep(0.2)
        assert seen == ["light.kitchen"]
    finally:
        await ha.close()
        await server.close()


async def test_a_line_that_closes_before_the_greeting_is_tried_again() -> None:
    """While Home Assistant restarts, the way to it is there before it is: the line opens and
    closes without a word. 0.4.58 never tried again after that – blind until someone restarted
    HouseMind – and at the start it took it for a broken HouseMind."""
    fake = FakeWsServer()
    fake.silent = 1
    ha, server = await on_the_line(fake)
    back: list[bool] = []

    async def told(connected: bool) -> None:
        back.append(connected)

    try:
        await ha.connect()  # at the start
        ha.on_connection(told)
        fake.silent = 2
        for ws in list(fake.sockets):
            fake.sockets.remove(ws)
            await ws.close()
        await until(lambda: back == [False, True])
        assert ha.connected and fake.silent == 0
    finally:
        await ha.close()
        await server.close()


async def test_nothing_ends_the_search_for_home_assistant(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever goes wrong while connecting again, it is tried again."""
    fake = FakeWsServer()
    ha, server = await on_the_line(fake)
    real, failing = ha._open, [RuntimeError("odd"), KeyError("odder")]

    async def opening() -> None:
        if failing:
            raise failing.pop()
        await real()

    try:
        await ha.connect()
        monkeypatch.setattr(ha, "_open", opening)
        for ws in list(fake.sockets):
            fake.sockets.remove(ws)
            await ws.close()
        await until(lambda: not failing and ha.connected)
    finally:
        await ha.close()
        await server.close()


def test_what_home_assistant_means_as_a_list_is_a_list() -> None:
    """One integration that says "yes" where a list belongs: a person's trackers, what an air
    conditioner can do. That is one value less, never a house that does not start."""
    said = {"device_trackers": True, "hvac_modes": "heat", "fan_modes": ["low"], "options": None}
    state = parse_state({"entity_id": "climate.x", "state": "heat", "attributes": said})
    assert state is not None
    assert state.attributes == {
        "device_trackers": [],
        "hvac_modes": ["heat"],
        "fan_modes": ["low"],
        "options": None,
    }


async def test_one_odd_message_does_not_make_it_deaf(monkeypatch: pytest.MonkeyPatch) -> None:
    """A message that is no message: the next one is heard."""
    fake = FakeWsServer()
    ha, server = await on_the_line(fake)
    heard = asyncio.Event()

    async def listener(_change: Any) -> None:
        heard.set()

    try:
        await ha.connect()
        ha.on_state_change(listener)
        for ws in fake.sockets:
            await ws.send_str("{this is not json")
            await ws.send_str("[1, null]")
        old = fake.states["light.kitchen"]
        await fake.push_state_changed("light.kitchen", old, {**old, "state": "on"})
        await asyncio.wait_for(heard.wait(), 3)
    finally:
        await ha.close()
        await server.close()


# -- a settings file that is not right (E13.21) ---------------------------------------------


async def test_a_settings_file_is_read_as_strictly_as_the_screen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """95 degrees, a rule without an effect and a time that is none are skipped and named; and
    a file that breaks off halfway leaves the house rules as they were."""
    hm = build(tmp_path)
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO house_rules(created, scope_type, scope_id, effect, action, source_text)"
        " VALUES('x', 'house', '*', 'never', 'close', 'de goede regel')"
    )
    await hm.rules.load(hm.db)
    made = await settings_file.make(hm)
    good = made["house_rules"][0]
    made["house_rules"] += [
        {**good, "effect": "limit", "action": "heat", "value": 95, "source_text": "nooit boven 95"},
        {**good, "effect": "maybe", "source_text": "misschien"},
        {**good, "time_from": "25:99", "source_text": "na vijfentwintig uur"},
    ]
    shown = await settings_file.preview(hm, made)
    assert shown["changes"]["house_rules"] == 1
    assert {"nooit boven 95", "misschien", "na vijfentwintig uur"} <= set(shown["skipped"])

    made["scenes"] = [{"area_id": next(iter(hm.model.areas)), "key": None, "states": {}}]
    monkeypatch.setattr(settings_file, "RULE_COLUMNS", (*settings_file.RULE_COLUMNS, "nothing"))
    with pytest.raises(sqlite3.Error):
        await settings_file.apply(hm, made)
    await hm.rules.load(hm.db)
    assert [r.source_text for r in hm.rules.rules] == ["de goede regel"]
    await hm.stop()
