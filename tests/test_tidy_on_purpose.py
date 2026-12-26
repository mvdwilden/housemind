"""'Bewust uit' per thing (E14.12, audit P2-34): a choice counts before the cards are made. A
choice on one thing holds when a second thing of the same integration goes away, and a choice on
a card with a few things is about those things only – what breaks there later shows. Choices from
before that are taken along. Each test fails without it; what it checks is its docstring."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from housemind.brain import settings_file, tidy, tidy_system
from housemind.core.clock import SimulatedClock
from housemind.core.model import Device, Entity, HouseModel, State
from housemind.demo.houses import load_demo_house
from housemind.ha.adapter import HAConfigEntry
from housemind.ha.fake import FakeHomeAssistant
from housemind.runtime import HouseMind, Paths
from housemind.server.tidy_view import tidy_view

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("Europe/Amsterdam")
NOW = datetime(2026, 12, 25, 11, 0, tzinfo=UTC)
LONG_AGO = NOW - timedelta(days=30)
ADMIN = "demo-user-1"
ZHA = HAConfigEntry("zha1", "zha", "Zigbee", "loaded")
WINDOW, TREE = "light.christmas_window", "light.christmas_tree"
SMOKE, SMOKE_BATTERY, BENCH = "binary_sensor.attic_smoke", "sensor.attic_battery", "light.bench"


# -- the rules alone ----------------------------------------------------------------------------


def _house(away: dict[str, datetime], entry: str | None = "zha1") -> tuple[HouseModel, Any]:
    """Two Christmas lamps, a smoke detector with its battery, a lamp on a bench and one on the
    porch that always works; the others away since then."""
    model, states = HouseModel(), {}
    for device, entity_id, category in (
        ("d-window", WINDOW, None),
        ("d-tree", TREE, None),
        ("d-smoke", SMOKE, None),
        ("d-smoke", SMOKE_BATTERY, "diagnostic"),
        ("d-bench", BENCH, None),
        ("d-porch", "light.porch", None),
    ):
        model.devices[device] = Device(device, device, None, "zha")
        model.entities[entity_id] = Entity(
            entity_id,
            f"r-{entity_id}",
            entity_id,
            device_id=device,
            platform="zha",
            config_entry_id=entry,
            entity_category=category,
        )
        value = "unavailable" if entity_id in away else "on"
        states[entity_id] = State(entity_id, value, {}, away.get(entity_id, LONG_AGO))
    return model, states


def _loose(model: HouseModel, states: Any, entries: Any = (ZHA,)) -> list[tidy.Finding]:
    return tidy.find(model, states, list(entries), [], set(), NOW, {}, set(states)).loose


def _shown(
    loose: list[tidy.Finding], marks: list[tidy.Mark], model: HouseModel, at: datetime = NOW
) -> dict[str, tuple[str, ...]]:
    kept = {m.target: m for m in marks}
    found = tidy.cards(tidy.apply_marks(loose, kept, model, at, at.astimezone(TZ)))
    return {f.key: f.follows for f in found}


def _mark(target: str, how: str = "always", **more: Any) -> tidy.Mark:
    return tidy.Mark(target, how, at=(NOW - timedelta(days=5)).isoformat(), **more)


def test_each_thing_by_itself_stays_quiet_when_they_are_away_together() -> None:
    """Both lamps were put 'Bewust uit', each on its own card. Away together they are no card of
    their integration; with one more lamp away, only that one shows."""
    model, states = _house({WINDOW: LONG_AGO, TREE: LONG_AGO})
    marks = [_mark(WINDOW), _mark(TREE)]
    assert _shown(_loose(model, states), marks, model) == {}
    model, states = _house({WINDOW: LONG_AGO, TREE: LONG_AGO, BENCH: LONG_AGO})
    assert list(_shown(_loose(model, states), marks, model)) == [f"unavailable:{BENCH}"]


def test_a_whole_device_is_quiet_when_each_thing_in_it_is() -> None:
    """The smoke detector was put 'Bewust uit' while its battery still answered. The battery has
    no card of its own, so the choice holds when that goes too. One lamp's choice says nothing
    about another device."""
    model, states = _house({SMOKE: LONG_AGO, SMOKE_BATTERY: LONG_AGO})
    loose = _loose(model, states)
    assert _shown(loose, [], model) == {"device_down:d-smoke": (SMOKE, SMOKE_BATTERY)}
    assert _shown(loose, [_mark(SMOKE)], model) == {}
    assert _shown(loose, [_mark(WINDOW)], model) != {}


def test_a_choice_for_the_dark_or_until_a_date_does_not_undo_another() -> None:
    """A choice that is over, or not for now, does not bring back what another keeps quiet."""
    model, states = _house({WINDOW: LONG_AGO})
    loose = _loose(model, states)
    over = _mark(WINDOW, "until", until="2026-12-01")
    assert _shown(loose, [over], model)
    device = _mark("d-window")
    assert _shown(loose, [over, device], model) == {}


OLD = "zha1"  # before 0.4.59 a choice on a card was kept on the whole integration


def _settled(
    mark: tidy.Mark, model: HouseModel, loose: list[tidy.Finding], sources: tuple[str, ...] = (OLD,)
) -> tidy.Mark:
    kept = tidy.settle_marks({mark.target: mark}, loose, model, set(sources), NOW, NOW)
    return kept[mark.target]


def test_an_older_choice_is_about_what_was_away_then() -> None:
    """The administrator once put a card with two lamps 'Bewust uit'. The smoke detector went
    away after that: it was never on that card, so it shows. The lamps stay quiet."""
    after = NOW - timedelta(days=2)
    away = {WINDOW: LONG_AGO, TREE: LONG_AGO, SMOKE: after, SMOKE_BATTERY: after, BENCH: after}
    model, states = _house(away)
    loose = _loose(model, states)
    old = _mark(OLD)
    settled = _settled(old, model, loose)
    assert settled.only == (TREE, WINDOW)
    shown = _shown(loose, [settled], model)
    assert set(shown) == {"device_down:d-smoke", f"unavailable:{BENCH}"}
    assert _settled(settled, model, loose) == settled  # once


def test_an_older_choice_asks_once_when_nobody_knows_what_it_was_about() -> None:
    """Everything works at the update; weeks later two lamps go away. They may have been on that
    card or not: nothing is hidden and nothing just comes back. 'Klopt dit nog?' – and a yes is
    about these two."""
    model, states = _house({})
    old = _mark(OLD)
    assert _settled(old, model, _loose(model, states)) == old  # nothing away: nothing to ask
    after = NOW - timedelta(days=2)
    model, states = _house({WINDOW: after, TREE: after})
    loose = _loose(model, states)
    asked = _settled(old, model, loose)
    cards = tidy.cards(tidy.apply_marks(loose, {OLD: asked}, model, NOW, NOW.astimezone(TZ)))
    assert [(f.kind, f.detail["review"]) for f in cards] == [("unavailable_group", OLD)]
    yes = tidy.confirmed(asked, loose, model)
    assert yes.only == (TREE, WINDOW)


def test_an_older_choice_on_an_integration_that_was_down_is_about_all_of_it() -> None:
    """The integration itself did not start since before the choice: that card is about all of it,
    so nothing under it comes back."""
    down = HAConfigEntry("zha1", "zha", "Zigbee", "setup_retry")
    model, states = _house(dict.fromkeys((WINDOW, TREE, SMOKE, SMOKE_BATTERY, BENCH), LONG_AGO))
    states["light.porch"] = replace(states["light.porch"], state="unavailable")
    loose = _loose(model, states, (down,))
    settled = _settled(_mark(OLD), model, loose)
    assert settled.card == "integration_down" and settled.only == ()
    assert _shown(loose, [settled], model) == {}
    model, states = _house({WINDOW: NOW - timedelta(hours=5)})
    assert _shown(_loose(model, states), [settled], model) == {}


@pytest.mark.parametrize("how", ["dark", "hours"])
def test_an_older_choice_for_a_part_of_the_day_stays(how: str) -> None:
    """For the dark or fixed hours nothing stays hidden: what is broken shows outside them."""
    model, states = _house({WINDOW: LONG_AGO, TREE: LONG_AGO})
    old = _mark(OLD, how, start="06:00", end="23:00")
    loose = _loose(model, states)
    assert _settled(old, model, loose) == old
    assert tidy.confirmed(old, loose, model) == old


def test_an_older_choice_without_an_integration_or_on_a_thing() -> None:
    """Things from YAML or a template have no integration: the choice was on their platform. A
    choice on one device, and one about an integration this house has not, stay as they are."""
    away = {WINDOW: LONG_AGO, TREE: LONG_AGO}
    model, states = _house(away, entry=None)
    loose = _loose(model, states)
    old = _mark("platform:zha")
    assert _settled(old, model, loose, ("platform:zha",)).only == (TREE, WINDOW)
    for other in (_mark("d-window"), _mark("other-house")):
        assert _settled(other, model, loose) == other


def test_a_mark_reads_what_it_knows() -> None:
    """A mark from an earlier version, one with something a later version added, and nonsense."""
    old = {"target": "zha1", "how": "always", "start": None, "review_at": "", "at": "", "by": None}
    assert tidy.read_mark(old) == tidy.Mark("zha1", "always")
    later = {**old, "only": [WINDOW], "card": "unavailable_group", "something_new": 3}
    assert tidy.read_mark(later) == tidy.Mark(
        "zha1", "always", card="unavailable_group", only=(WINDOW,)
    )
    for bad in (None, [], {"how": "always"}, {"target": "x", "how": "sometimes"}):
        assert tidy.read_mark(bad) is None
    model, states = _house({WINDOW: LONG_AGO})
    odd = _mark(WINDOW, review_at="soon")  # no moment: it never asks, and nothing stops
    assert _shown(_loose(model, states), [odd], model) == {}


def test_after_an_update_what_was_on_the_card_does_not_count() -> None:
    """What is 'Bewust uit' is not lost after an update (E14.10); the rest of it is."""
    model, states = _house({WINDOW: LONG_AGO, BENCH: LONG_AGO})
    marks = {"zha1#1": _mark("zha1#1", card="unavailable_group", only=(WINDOW,))}
    before = {"working": [WINDOW, BENCH], "loaded": ["zha1"]}
    lost, _ = tidy_system.compare(before, model, states, [ZHA], tidy.marked(marks))
    assert lost == [BENCH]


# -- in a house ---------------------------------------------------------------------------------


async def _start(tmp_path: Path) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    clock = SimulatedClock(NOW)
    house = load_demo_house("average", clock, "nl")
    ha = house.ha
    model, states = _house({})
    ha.model.devices.update(model.devices)
    names = {WINDOW: "Kerstlamp raam", TREE: "Kerstboom", BENCH: "Bank", SMOKE: "Rookmelder"}
    for entity_id, entity in model.entities.items():
        ha.model.entities[entity_id] = replace(entity, name=names.get(entity_id, entity_id))
        said = {"friendly_name": names.get(entity_id, entity_id)}
        ha.states[entity_id] = replace(states[entity_id], attributes=said)
    ha.config_entries_list = [*ha.config_entries_list, ZHA]
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set(house.pet_areas))
    await hm.start(autorun=False)
    await clock.advance(16 * 60)
    return hm, clock, ha


async def _away(ha: FakeHomeAssistant, clock: SimulatedClock, *entity_ids: str) -> None:
    for entity_id in entity_ids:
        await ha.simulate(entity_id, "unavailable")
    await clock.advance(2 * 3600)


def _zigbee(hm: HouseMind) -> list[dict[str, Any]]:
    """The cards of the Zigbee integration, as the page gets them."""
    return [c for c in tidy_view(hm)["broken"] if (c.get("source") or {}).get("id") == "zha1"]


async def test_the_choice_on_a_card_is_about_that_card(tmp_path: Path) -> None:
    """Two Christmas lamps away: one card. 'Bewust uit, altijd' on it; the line at 'Wat je
    besloot' says which lamps. Later the smoke detector and a lamp of the same integration go
    away: both show, also after a restart. 'Terugdraaien' brings the card back."""
    hm, clock, ha = await _start(tmp_path)
    await _away(ha, clock, WINDOW, TREE)
    await hm.tidy_round()
    [card] = _zigbee(hm)
    assert card["kind"] == "unavailable_group" and card["followsCount"] == 2
    assert await hm.tidy_mark(card["markTarget"], "always", ADMIN)
    assert _zigbee(hm) == []
    [line] = tidy_view(hm)["marks"]
    assert line["name"] == "Zigbee: Kerstboom, Kerstlamp raam"
    await _away(ha, clock, SMOKE, SMOKE_BATTERY, BENCH)
    await hm.tidy_round()
    assert {c["kind"] for c in _zigbee(hm)} == {"device_down", "unavailable"}
    hm._tidy_loaded = False  # read again, as after a restart
    await hm.tidy_round()
    assert {c["target"] for c in _zigbee(hm)} == {"d-smoke", BENCH}
    assert await hm.tidy_unmark(line["target"])
    assert {c["kind"] for c in _zigbee(hm)} == {"device_down", "unavailable_group"}
    await hm.stop()


async def test_two_choices_on_one_integration(tmp_path: Path) -> None:
    """First the Christmas lamps always, later two other things until a date: two choices, each
    with its own line, and each turned back by itself."""
    hm, clock, ha = await _start(tmp_path)
    await _away(ha, clock, WINDOW, TREE)
    await hm.tidy_round()
    assert await hm.tidy_mark("zha1", "always", ADMIN)
    await _away(ha, clock, SMOKE, BENCH)
    await hm.tidy_round()
    assert await hm.tidy_mark("zha1", "until", ADMIN, until="2026-12-31")
    assert _zigbee(hm) == [] and len(tidy_view(hm)["marks"]) == 2
    until = next(m for m in tidy_view(hm)["marks"] if m["how"] == "until")
    await hm.tidy_unmark(until["target"])
    [card] = _zigbee(hm)
    assert {e["entityId"] for e in card["follows"]} == {SMOKE, BENCH}
    await hm.stop()


async def test_after_ninety_days_the_question_is_about_that_choice(tmp_path: Path) -> None:
    """After 90 days the two lamps come back with 'Klopt dit nog?', beside a new card for what is
    away since: two cards with their own key. 'Ja, laat zo' is about the lamps only."""
    hm, clock, ha = await _start(tmp_path)
    await _away(ha, clock, WINDOW, TREE)
    await hm.tidy_round()
    await hm.tidy_mark("zha1", "always", ADMIN)
    await clock.advance(91 * 24 * 3600)
    await _away(ha, clock, SMOKE, BENCH)
    await hm.tidy_round()
    cards = _zigbee(hm)
    assert len({c["key"] for c in cards}) == len(cards) == 2
    asked = next(c for c in cards if c.get("review"))
    assert asked["can"] == ["review"]
    assert {e["entityId"] for e in asked["follows"]} == {WINDOW, TREE}
    assert await hm.tidy_review_ok(asked["review"])
    [card] = _zigbee(hm)
    assert {e["entityId"] for e in card["follows"]} == {SMOKE, BENCH} and "review" not in card
    # A choice on the new card: not on the one that was just answered.
    assert await hm.tidy_mark(card["markTarget"], "always", ADMIN)
    assert _zigbee(hm) == []
    await hm.stop()


async def test_an_older_choice_is_taken_along_and_kept(tmp_path: Path) -> None:
    """A house with a choice from before: at the first round it is about the lamps, and that is
    kept. While Home Assistant can not say its integrations, nothing is decided."""
    old = {"target": "zha1", "how": "always", "review_at": "2027-03-01T00:00:00+00:00"}
    hm, clock, ha = await _start(tmp_path)
    await _away(ha, clock, WINDOW, TREE)
    old["at"] = clock.now().isoformat()
    await clock.advance(60)
    await hm.db.set_setting("tidy_marks", {"zha1": old})
    hm._tidy_loaded = False
    await _away(ha, clock, BENCH)

    async def silent() -> list[HAConfigEntry]:
        raise TimeoutError

    real, ha.config_entries = ha.config_entries, silent  # type: ignore[method-assign]
    await hm.tidy_round()
    assert hm._tidy_marks["zha1"].only == ()
    ha.config_entries = real  # type: ignore[method-assign]
    await hm.tidy_round()
    assert [c["target"] for c in _zigbee(hm)] == [BENCH]
    kept = await hm.db.get_setting("tidy_marks")
    assert kept["zha1"]["only"] == [TREE, WINDOW]
    await hm.stop()


async def test_a_choice_while_a_round_is_working_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The administrator chooses while the hourly round is still reading Home Assistant's
    history: when it is done, the card is still gone; and turned back in the meantime, it is
    there."""
    hm, clock, ha = await _start(tmp_path)
    await _away(ha, clock, WINDOW)
    await hm.tidy_round()
    go, asked = asyncio.Event(), asyncio.Event()
    real = ha.history

    async def slow(*args: Any, **kw: Any) -> Any:
        asked.set()
        await go.wait()
        return await real(*args, **kw)

    monkeypatch.setattr(ha, "history", slow)
    round_ = asyncio.create_task(hm.tidy_round())
    await asyncio.wait_for(asked.wait(), 10)
    assert await hm.tidy_mark(WINDOW, "always", ADMIN)
    go.set()
    await round_
    assert _zigbee(hm) == []
    go.clear()
    asked.clear()
    await _away(ha, clock, TREE)
    round_ = asyncio.create_task(hm.tidy_round())
    await asyncio.wait_for(asked.wait(), 10)
    assert await hm.tidy_unmark(WINDOW)  # a round is working already: it does not wait for it
    assert [c["target"] for c in _zigbee(hm)] == [WINDOW]
    go.set()
    await round_
    assert [c["kind"] for c in _zigbee(hm)] == ["unavailable_group"]
    await hm.stop()


async def test_a_card_that_went_is_not_chosen_for_the_whole_integration(tmp_path: Path) -> None:
    """The lamps came back while the page still showed their card: the choice is not made, as it
    would be about nothing – and never about all of Zigbee."""
    hm, clock, ha = await _start(tmp_path)
    await _away(ha, clock, WINDOW, TREE)
    await hm.tidy_round()
    await ha.simulate(WINDOW, "on")
    await ha.simulate(TREE, "on")
    await hm.tidy_round()
    assert not await hm.tidy_mark("zha1", "always", ADMIN)
    assert hm._tidy_marks == {}
    await hm.stop()


async def test_the_things_on_the_card_travel_in_the_settings_file(tmp_path: Path) -> None:
    """The choice goes along to a house that has those lamps, and not to one without them."""
    hm, clock, ha = await _start(tmp_path / "a")
    await _away(ha, clock, WINDOW, TREE)
    await hm.tidy_round()
    await hm.tidy_mark("zha1", "always", ADMIN)
    made = await settings_file.make(hm)
    other, _, _ = await _start(tmp_path / "b")
    assert (await settings_file.apply(other, made))["ok"]
    assert other._tidy_marks["zha1#1"].only == (TREE, WINDOW)
    clock = SimulatedClock(NOW)
    small = load_demo_house("simple", clock, "nl")
    third = HouseMind(clock, small.ha, Paths([ROOT / "knowledge"], tmp_path / "c"), set())
    await third.start(autorun=False)
    assert WINDOW in (await settings_file.preview(third, made))["skipped"]
    assert (await settings_file.apply(third, made))["ok"]
    assert third._tidy_marks == {}
    for one in (hm, other, third):
        await one.stop()
