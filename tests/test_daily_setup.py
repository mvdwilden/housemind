"""Setting up and keeping it, as the final audit of 0.5.0 (round 3) tried it: a lamp that is
replaced, a house without rooms or without a phone, and a settings file that is damaged or misses
half of what was chosen."""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain import settings_file
from housemind.brain.rules import parse_rule
from housemind.core.clock import SimulatedClock
from housemind.core.model import Area, Device, Entity, HouseModel, State
from housemind.memory import moving
from housemind.runtime import HouseMind
from housemind.server import views
from tests.own_house import DIM, Thing, at, begin, make, run_until

HEAT = {
    "temperature": 20.0,
    "current_temperature": 20.0,
    "hvac_modes": ["heat", "off"],
    "min_temp": 5,
    "max_temp": 30,
}


def lamp(name: str, room: str = "kitchen", entity_id: str = "light.old") -> Thing:
    return (entity_id, room, name, "off", None, DIM)


# -- a device in the place of another (R3-P2-26) -------------------------------------------------


def _put_in(model: HouseModel, states: dict[str, State], name: str, now: datetime) -> None:
    model.devices["dev.new"] = Device("dev.new", name, "kitchen", "demo")
    model.entities["light.new"] = Entity(
        "light.new", "r-new", name, device_id="dev.new", area_id="kitchen", platform="demo",
        capabilities=dict(DIM), original_name=name,
    )  # fmt: skip
    states["light.new"] = State("light.new", "off", {"friendly_name": name, **DIM}, now)


@pytest.mark.parametrize("answer", ["yes", "no", "other name"])
async def test_a_new_lamp_in_the_place_of_the_old_one(tmp_path: Path, answer: str) -> None:
    """The old lamp goes, a new one comes with the same name in the same room. "Met rust laten"
    was gone without a word, and the new lamp went on. Now one question, and only after a yes the
    settings of the old one hold for it: two plugs called the same may feed a lamp and a freezer."""
    clock = SimulatedClock(at(10, 12))
    ha = make(clock, {"kitchen": "Keuken"}, [lamp("Keukenlamp")])
    hm = await begin(ha, clock, tmp_path)
    assert await hm.set_house_setting("excluded", ["light.old"])
    assert await hm.off_wait_save("light.old", 4)
    await run_until(hm, clock, at(12, 12), 3600)
    del ha.model.entities["light.old"], ha.model.devices["dev.light.old"], ha.states["light.old"]
    await hm._refresh_model()
    _put_in(ha.model, ha.states, "Spots" if answer == "other name" else "Keukenlamp", clock.now())
    await run_until(hm, clock, at(13, 12), 3600)
    await hm._refresh_model()
    await hm.tick()
    assert not hm.restart_requested.is_set()
    asked = await hm.db.fetchall("SELECT id FROM notifications WHERE topic = 'replaced'")
    assert len(asked) == int(answer != "other name")
    shown = await views.notifications(hm, "nl", True, "demo-user-1")
    cards = [c for c in shown if c["id"] in {row["id"] for row in asked}]
    assert [c["actions"] for c in cards] == [["yes", "no"]] * len(asked)
    if asked:
        # A restart in between asks nothing twice.
        await hm.stop()
        hm = await begin(ha, clock, tmp_path)
        await hm.tick()
        again = await hm.db.fetchall("SELECT id FROM notifications WHERE topic = 'replaced'")
        assert len(again) == 1 and "replaced" in hm._raised
        if answer == "yes":  # not in the middle of an emergency
            hm.status.emergency = "smoke"
            await hm.kept.answer_replaced(True)
            assert not hm.restart_requested.is_set()
            hm.status.emergency = None
            await hm.kept.ask_replaced()
        else:
            await hm.kept.answer_replaced(False)
        assert "replaced" not in hm._raised
    same = answer == "yes"
    assert hm.restart_requested.is_set() is same
    await hm.stop()
    hm = await begin(ha, clock, tmp_path)
    try:
        assert await hm.setting("excluded") == (["light.new"] if same else ["light.old"])
        assert ("light.new" in hm.light_levels.waits) is same
        await hm._refresh_model()
        await hm.tick()
        assert not hm.restart_requested.is_set() and "replaced" not in hm._raised  # once
    finally:
        await hm.stop()


def test_only_one_that_surely_took_its_place() -> None:
    """Not two with that name, not one that was there all along, not one that came long after."""
    rooms = {"kitchen": Area("kitchen", "Keuken", None)}

    def house(*lamps: tuple[str, str]) -> HouseModel:
        entities = {
            f"light.{n}": Entity(f"light.{n}", n, name, area_id="kitchen") for n, name in lamps
        }
        return HouseModel(areas=rooms, entities=entities)

    day = date(2026, 11, 1)

    def after(*houses: tuple[int, HouseModel]) -> dict[str, str]:
        kept: dict[str, moving.Place] = {}
        for days, one in houses:
            kept = moving.places(json.loads(json.dumps(moving.dump_places(kept))))
            kept = moving.look(kept, one, day + timedelta(days=days))
        return moving.replaced(kept)

    old, new = ("a", "Lamp"), ("b", "lamp ")
    assert after((0, house(old)), (3, house(new))) == {"light.a": "light.b"}
    assert after((0, house(old)), (3, house(old, new)), (5, house(new))) == {"light.a": "light.b"}
    assert after((0, house(old, new)), (3, house(new))) == {}
    assert after((0, house(old)), (3, house(old, new)), (30, house(new))) == {}
    assert after((0, house(old)), (3, house(new, ("c", "Lamp")))) == {}
    assert after((0, house(old)), (3, house()), (40, house(new))) == {}
    assert after((0, house(old)), (3, house(("b", "Spots")))) == {}


# -- a house without rooms, a house without a phone (R3-P2-21, R3-P2-22) -------------------------


async def test_a_house_without_rooms_hears_why_nothing_happens(tmp_path: Path) -> None:
    clock = SimulatedClock(at(10, 12))
    things: list[Thing] = [(f"light.l{i}", None, f"Lamp {i}", "off", None, DIM) for i in range(3)]
    ha = make(clock, {}, things)
    hm = await begin(ha, clock, tmp_path)
    try:
        await run_until(hm, clock, at(10, 13), 300)
        rows = await hm.db.fetchall("SELECT params FROM notifications WHERE topic = 'no_rooms'")
        assert [json.loads(r["params"])["count"] for r in rows] == [3]
        viewer = await views.load_viewer(hm, "demo-user-1", "B", True)
        viewer.level = 4
        shown = {p["domain"]: p["text"] for p in (await views.snapshot(hm, viewer))["readiness"]}
        assert shown["lighting"] == hm.languages.text("nl", "ui.ready.no_rooms")
        ha.model.areas["living"] = Area("living", "Woonkamer", None)
        first = ha.model.entities["light.l0"]
        ha.model.entities["light.l0"] = replace(first, area_id="living")
        await hm._refresh_model()
        await run_until(hm, clock, at(10, 14), 300)
        assert hm.without_rooms() == 0 and "no_rooms" not in hm._raised
    finally:
        await hm.stop()


@pytest.mark.parametrize("phones", [True, False])
async def test_no_promise_of_a_message_on_a_phone_that_is_not_there(
    tmp_path: Path, phones: bool
) -> None:
    clock = SimulatedClock(at(10, 12))
    ha = make(clock, {"kitchen": "Keuken"}, [lamp("Keukenlamp")], phones=phones)
    if not phones:
        ha.notify_services = set()
    hm = await begin(ha, clock, tmp_path)
    try:
        viewer = await views.load_viewer(hm, "demo-user-1", "B", True)
        first = views.you_get(hm, viewer, "nl")[0]
        key = "emergency_always" if phones else "emergency_no_phone"
        assert first == hm.languages.text("nl", f"ui.you_get.{key}")
        await run_until(hm, clock, at(11, 13), 1800)
        rows = await hm.db.fetchall("SELECT 1 FROM notifications WHERE topic = 'no_push'")
        assert len(rows) == int(not phones)
        await run_until(hm, clock, at(13, 13), 3600)
        rows = await hm.db.fetchall("SELECT 1 FROM notifications WHERE topic = 'no_push'")
        assert len(rows) == int(not phones)  # said once
    finally:
        await hm.stop()


# -- the settings file (R3-P2-40, R3-P2-41) ------------------------------------------------------


async def _house(path: Path) -> HouseMind:
    clock = SimulatedClock(at(10, 12))
    things: list[Thing] = [
        lamp("Keukenlamp", "kitchen", "light.kitchen"),
        lamp("Leeslamp", "living", "light.reading"),
        ("climate.living", "living", "Thermostaat", "heat", None, HEAT),
        ("cover.living", "living", "Gordijn", "open", "curtain", {"supported_features": 15}),
    ]
    ha = make(clock, {"kitchen": "Keuken", "living": "Woonkamer"}, things)
    hm = await begin(ha, clock, path, level=4, autonomous=False)
    assert hm.rules is not None
    rule = parse_rule("nooit de gordijnen in de woonkamer open", "nl", hm.languages, hm.model)
    await hm.save_rule(rule, "demo-user-1")
    return hm


async def _chosen(hm: HouseMind) -> None:
    assert await hm.levels_save("light.kitchen", {"pct": [10, 30, 55, 90]})
    assert await hm.off_wait_save("light.kitchen", 4)
    assert await hm.levels_use("light.reading", False)
    warm = {"heat": {"home": 20.5, "sleep": 18.0, "away": 16.0}, "after_h": 1.0}
    assert await hm.room_temps_save("living", warm)
    assert await hm.set_house_setting("alarm_open_covers", ["cover.living"])
    assert await hm.set_house_setting("parts", {"media": "off"})
    assert await hm.set_admin_step("light_on_entry@kitchen", "autonomous", "demo-user-1")


async def test_the_file_has_what_was_set_per_lamp_and_per_room(tmp_path: Path) -> None:
    """After the factory settings somebody read their file back in, and every lamp had lost its
    standen, its wait and every room its temperatures."""
    hm = await _house(tmp_path / "one")
    await _chosen(hm)
    made = json.loads(json.dumps(await settings_file.make(hm)))
    assert "demo-user-1" not in json.dumps(made)  # no people in it
    await hm.stop()
    hm = await _house(tmp_path / "two")
    try:
        assert not hm.light_levels.own
        done = await settings_file.apply(hm, made)
        assert done["ok"] and done["skipped"] == []
        assert list(hm.light_levels.own["light.kitchen"].pct) == [10, 30, 55, 90]
        assert hm.light_levels.waits == {"light.kitchen": 4}
        assert hm.light_levels.off == {"light.reading"}
        assert hm.skills is not None
        warm = hm.skills.room_temps["living"]
        assert warm.heat is not None and (warm.heat.home, warm.after_h) == (20.5, 1.0)
        assert hm.security.open_covers == {"cover.living"}
        assert hm.parts["media"] == "off"
        # And again after a start.
        assert await hm.db.get_setting("lamp_off_wait") == {"light.kitchen": 4}
    finally:
        await hm.stop()


async def test_a_lamp_this_house_does_not_have_is_named(tmp_path: Path) -> None:
    hm = await _house(tmp_path)
    try:
        made = await settings_file.make(hm)
        made["settings"]["lamp_off_wait"] = {"light.gone": 4, "light.kitchen": 5}
        made["settings"]["room_temperatures"] = {"attic": {"after_h": 1.0}}
        shown = await settings_file.preview(hm, made)
        assert shown["skipped"] == ["attic", "light.gone"]
        assert (await settings_file.apply(hm, made))["ok"]
        assert hm.light_levels.waits == {"light.kitchen": 5}
    finally:
        await hm.stop()


async def _all(hm: HouseMind) -> dict[str, Any]:
    made = await settings_file.make(hm)
    del made["made"]
    return copy.deepcopy(made)


@pytest.mark.parametrize(
    ("part", "damaged"),
    [
        ("house_rules", {"a": 1}),
        ("settings", ["x"]),
        ("area_roles", ["living"]),
        ("scenes", "none"),
        ("house_knowledge", {}),
    ],
)
async def test_a_damaged_file_changes_nothing(tmp_path: Path, part: str, damaged: Any) -> None:
    """House rules that were no list wiped every rule, and the screen said that it worked."""
    hm = await _house(tmp_path)
    try:
        before = await _all(hm)
        file = {**copy.deepcopy(before), part: damaged}
        file["settings"] = file["settings"] if part == "settings" else {"vesta_name": "Hera"}
        for read in (settings_file.preview, settings_file.apply):
            assert await read(hm, file) == {"ok": False, "reason": "damaged"}
        assert await _all(hm) == before
        assert hm.rules is not None and len(hm.rules.rules) == 1
    finally:
        await hm.stop()


async def test_a_part_that_is_not_in_the_file_stays(tmp_path: Path) -> None:
    hm = await _house(tmp_path)
    try:
        file = await settings_file.make(hm)
        del file["house_rules"]
        shown = await settings_file.preview(hm, file)
        assert shown["changes"]["house_rules"] is None
        assert (await settings_file.apply(hm, file))["ok"]
        assert hm.rules is not None and len(hm.rules.rules) == 1
    finally:
        await hm.stop()


async def test_what_fails_halfway_goes_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Half a file: Vesta was called Hera, and the rules had not been read in."""
    hm = await _house(tmp_path)
    try:
        await _chosen(hm)
        before = await _all(hm)
        file = copy.deepcopy(before) | {"house_rules": []}
        file["settings"] |= {"vesta_name": "Hera", "lamp_off_wait": {"light.kitchen": 9}}
        as_ever = hm.reload_settings
        times: list[int] = []

        async def breaks() -> None:
            times.append(1)
            if len(times) == 1:
                raise RuntimeError("the disk is full")
            await as_ever()

        monkeypatch.setattr(hm, "reload_settings", breaks)
        assert await settings_file.apply(hm, file) == {"ok": False, "reason": "failed"}
        assert await _all(hm) == before
        assert hm.light_levels.waits == {"light.kitchen": 4}
        assert hm.rules is not None and len(hm.rules.rules) == 1
        assert hm.vesta_name("nl") != "Hera"
    finally:
        await hm.stop()


async def test_a_list_that_is_no_list_wipes_no_rules(tmp_path: Path) -> None:
    """[1, null] for house rules, or rules that all cannot be here: the house keeps its own."""
    clock = SimulatedClock(at(10, 12))
    hm = await begin(make(clock, {"kitchen": "Keuken"}, [lamp("Lamp")]), clock, tmp_path)
    try:
        await hm.db.execute(
            "INSERT INTO house_rules(created, scope_type, scope_id, effect, action, source_text)"
            " VALUES('x', 'house', '*', 'never', 'close', 'de goede regel')"
        )
        good = await settings_file.make(hm)
        for bad in ({"house_rules": [1, None]}, {"scenes": ["x"]}):
            shown = await settings_file.apply(hm, {**good, **bad})
            assert shown == {"ok": False, "reason": "damaged"}
        odd = {**good["settings"], "tidy_marks": {"a": {"only": 5}}, "excluded": [{"a": 1}]}
        assert isinstance(await settings_file.preview(hm, {**good, "settings": odd}), dict)
        wrong = [{**good["house_rules"][0], "effect": "maybe"}]
        shown = await settings_file.apply(hm, {**good, "house_rules": wrong})
        assert shown["ok"] and shown["changes"]["house_rules"] is None and shown["skipped"]
        await hm.rules.load(hm.db)
        assert [r.source_text for r in hm.rules.rules] == ["de goede regel"]
    finally:
        await hm.stop()
