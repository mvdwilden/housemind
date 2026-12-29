"""The phone in Test het huis (E17.15, E17.6; design 182.3): the message that would come, on a
drawn phone, and for real only to whoever tests and asks for it."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from housemind.brain import looking
from housemind.runtime import HouseMind
from housemind.server import views
from tests.helpers import until
from tests.test_cameras import start
from tests.test_phone_doorbell import FRONT, house

ME = "demo-user-1"


def _phone(hm: HouseMind, area: str, *chosen: str, who: str | None = ME) -> dict[str, Any]:
    allowed = [s["key"] for s in hm.test_view("nl", area, [])["situations"]]
    assert set(chosen) <= set(allowed), (chosen, allowed)
    found = hm.test_view("nl", area, list(chosen), who)["phone"]
    assert isinstance(found, dict)
    return found


async def _kept(hm: HouseMind) -> int:
    row = await hm.db.fetchone("SELECT count(*) AS n FROM notifications")
    assert row is not None
    return int(row["n"])


async def test_the_words_buttons_and_people_of_the_real_message(tmp_path: Path) -> None:
    hm, _, ha = await start(tmp_path)
    before = await _kept(hm)
    smoke = _phone(hm, "hall", "smoke")["messages"]
    assert len(smoke) == 1 and smoke[0]["tone"] == "emergency"
    assert "Rook" in smoke[0]["text"] and hm.model.areas["hall"].name in smoke[0]["text"]
    assert smoke[0]["who"] == "Dit krijgt iedereen."
    # Nothing is chosen, and nothing HouseMind asks first: no message.
    quiet = _phone(hm, "hall")
    assert quiet["messages"] == [] and quiet["none"] == "Er komt geen bericht."
    assert not quiet["send"]
    # Only looking: nothing was told, nobody got anything.
    assert await _kept(hm) == before and ha.notifications == [] and hm.status.emergency is None
    await hm.stop()


async def test_the_alarm_and_a_window_while_away(tmp_path: Path) -> None:
    hm, _, ha = await start(tmp_path)
    alarm = _phone(hm, "living", "alarm")["messages"][0]
    assert alarm["tone"] == "emergency" and "Het alarm gaat af" in alarm["text"]
    room = next(a for a in hm.model.areas if set(hm._test_room(a).openings) & set(hm.openings_out))
    away = _phone(hm, room, "away", "window")["messages"]
    assert any("open" in m["text"] and m["who"] == "Dit krijgt iedereen." for m in away)
    assert len(away) <= 3
    assert not any(e in hm._raised for e in list(hm._raised) if e.startswith("open:"))
    assert ha.notifications == []
    await hm.stop()


async def test_a_question_only_where_housemind_asks_first(tmp_path: Path) -> None:
    """On Observeren nothing is asked; on Voorstellen it is, with its two buttons."""
    from housemind.knowledge.catalog import Step

    hm, _, _ = await start(tmp_path)
    assert _phone(hm, "living", "someone", "dark")["messages"] == []
    assert hm.learning is not None
    hm.learning.steps[("light_on_entry", "living")] = Step.PROPOSE
    asked = _phone(hm, "living", "someone", "dark")["messages"]
    assert asked and asked[0]["tone"] == "learning" and asked[0]["text"].endswith("?")
    assert asked[0]["buttons"] == ["Doe het", "Nu niet"]
    # Asleep no question goes to a phone.
    assert not [
        m for m in _phone(hm, "living", "sleep", "dark")["messages"] if m["tone"] == "learning"
    ]
    await hm.stop()


async def test_somebody_rings_only_in_the_room_of_the_doorbell(tmp_path: Path) -> None:
    hm, _, _ = await start(tmp_path)
    assert "ring" not in [s["key"] for s in hm.test_view("nl", "kitchen", [])["situations"]]
    home = _phone(hm, "hall", "ring")["messages"][0]
    assert home["tone"] == "info" and home["camera"] and "aangebeld" in home["text"]
    assert home["who"].startswith("Dit staat zonder geluid")
    away = _phone(hm, "hall", "ring", "away")["messages"][0]
    assert away["tone"] == "important" and "Er is niemand thuis" in away["text"]
    assert hm.test_choose("hall", ["ring"], "alarm", True) == ["alarm"]
    await hm.stop()


async def test_only_the_tester_gets_it_and_it_does_nothing(tmp_path: Path) -> None:
    """The number of the emergency services stands under the real one: in a test that button only
    says that it was a test."""
    async with house(tmp_path) as (hm, clock, _, phone):
        mine, other = await phone(), await phone("demo-user-2")
        await mine.hello()
        await other.hello()
        shown = _phone(hm, "hall", "smoke")
        assert shown["send"] and shown["sent"] is None
        assert await hm.test_phone("nl", "hall", ["smoke"], ME) is None
        got = (await mine.until("message"))["message"]
        assert got["text"] == f"Test: {shown['messages'][0]['text']}"
        assert got["tone"] == "important" and hm.status.emergency is None
        labels = [b["label"] for b in got.get("buttons", [])]
        assert labels == shown["messages"][0]["buttons"]
        assert not any(b.get("open") for b in got.get("buttons", []))
        assert _phone(hm, "hall", "smoke")["sent"]
        await other.quiet()
        assert not [m for m in other.got if m["type"] == "message"]
        if labels:
            assert await mine.tap(got["id"], got["buttons"][0]["id"])
            assert mine.last["text"] == "Dit was een test. Er is niets gedaan."
        await clock.advance(61)
        await hm.settled()
        assert _phone(hm, "hall", "smoke")["sent"] is None
        assert mine.messages[got["id"]]["state"] in ("over", "answered")


async def test_the_door_opens_on_the_testers_phone(tmp_path: Path) -> None:
    async with house(tmp_path) as (hm, clock, _, phone):
        mine, other = await phone(), await phone("demo-user-2")
        await mine.hello()
        await other.hello()
        assert await hm.test_phone("nl", "hall", ["ring"], ME) is None
        while "ring" not in (state := await mine.until("state")):
            pass
        assert state["ring"]["camera"] == looking.key_of(hm, FRONT)
        assert state["ring"]["text"].startswith("Test:")
        assert mine.last["camera"] == state["ring"]["camera"]
        await other.quiet()
        assert not [m for m in other.got if "ring" in m]
        assert hm.security.rung is None and hm.security.doorbell is None  # no wall tablet
        await clock.advance(61)
        await hm.settled()


async def test_without_a_phone_it_says_so(tmp_path: Path) -> None:
    hm, _, ha = await start(tmp_path)
    for person in hm._people:
        object.__setattr__(person, "notify_services", [])
    shown = _phone(hm, "hall", "smoke")
    assert not shown["send"] and "Ik ken nog geen telefoon van je" in shown["why"]
    said = await hm.test_phone("nl", "hall", ["smoke"], ME)
    assert said == shown["why"] and ha.notifications == []
    await hm.stop()


async def test_nothing_is_sent_that_would_not_come(tmp_path: Path) -> None:
    hm, _, ha = await start(tmp_path)
    assert await hm.test_phone("nl", "hall", [], ME) == "In deze situatie komt er geen bericht."
    assert ha.notifications == []
    await hm.stop()


async def test_it_is_over_after_a_restart_and_a_second_one_has_its_own_minute(
    tmp_path: Path,
) -> None:
    hm, clock, _ = await start(tmp_path)

    async def open_() -> int:
        rows = await hm.db.fetchall(
            "SELECT id FROM notifications WHERE topic LIKE 'test_phone:%' AND resolved_at IS NULL"
        )
        return len(rows)

    assert await hm.test_phone("nl", "hall", ["smoke"], ME) is None
    await clock.advance(40)
    assert await hm.test_phone("nl", "hall", ["smoke"], ME) is None
    await clock.advance(30)  # the minute of the first one is over
    for _ in range(50):  # nothing may happen, so there is nothing to wait for
        await asyncio.sleep(0)
    assert await open_() == 1
    await clock.advance(31)
    await hm.settled()
    assert await open_() == 0
    # HouseMind stops while one is open.
    assert await hm.test_phone("nl", "hall", ["smoke"], ME) is None
    await hm.stop()
    again = HouseMind(clock, hm.ha, hm.paths)
    await again.start(autorun=False)
    left = await again.db.fetchall(
        "SELECT id FROM notifications WHERE topic LIKE 'test_phone:%' AND resolved_at IS NULL"
    )
    assert not left
    await again.stop()


async def test_a_real_fire_ends_the_message_of_a_test(tmp_path: Path) -> None:
    hm, _, ha = await start(tmp_path)
    assert await hm.test_phone("nl", "hall", ["smoke"], ME) is None
    assert f"test_phone:{ME}" in hm._raised
    await ha.simulate("binary_sensor.bedroom_smoke", "on")
    await until(lambda: f"test_phone:{ME}" not in hm._raised)
    assert any(t.startswith("emergency:") for t in hm._raised)
    await hm.stop()


async def test_a_test_cannot_be_switched_off(tmp_path: Path) -> None:
    """Niet meer tonen under it would leave every later test without a message."""
    hm, _, _ = await start(tmp_path, {1: 4})
    assert await hm.test_phone("nl", "hall", ["smoke"], ME) is None
    row = await hm.db.fetchone("SELECT * FROM notifications WHERE topic LIKE 'test_phone:%'")
    assert row is not None
    item = views.notice_item(hm, "nl", dict(row), True, ME)
    assert item is not None and "mute" not in item
    await hm.stop()
