"""The Logboek keeps a week (the administrator, 10-12-2026: "Het logboek hoeft niet meer dan 7
dagen te zijn, dus maximaal 7 dagen bewaren, en alles wat ouder is, mag automatisch weggegooid
worden"), from the user's side: what the Logboek shows, what the night's cleanup throws away,
and what 'Mijn gegevens' says about it. Each test fails without the change; what it checks is
its docstring."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

from housemind.brain.notify import Kind
from housemind.knowledge.catalog import Step
from housemind.server import views
from housemind.server.logbook import logbook
from tests.test_screens import kitchen_light_on, start, viewer

TABLES = ("decisions", "conversations", "spoken", "part_changes", "alarm_log")


async def _count(hm: Any, table: str) -> int:
    row = await hm.db.fetchone(f"SELECT count(*) AS n FROM {table}")
    return int(row["n"])


async def _age_everything(hm: Any, days: float) -> None:
    """Every line of the Logboek as if it happened ``days`` ago."""
    at = (hm.clock.now() - timedelta(days=days)).isoformat()
    for table in (*TABLES, "ai_log"):
        await hm.db.execute(f"UPDATE {table} SET at = ?", (at,))


async def _one_of_each(hm: Any) -> None:
    """A decision, a conversation, something said aloud, a part turned off, the alarm on and a
    question to an AI with its cost."""
    assert hm.learning is not None
    hm.learning.steps[("light_on_entry", "kitchen")] = Step.AUTONOMOUS
    done = await hm.consider(kitchen_light_on())
    assert done is not None and done.executed
    now = hm.clock.now().isoformat()
    await hm.db.execute(
        "INSERT INTO conversations(at, user_id, question, answer) VALUES(?,?,?,?)",
        (now, "demo-user-1", "hoe gaat het?", "Goed."),
    )
    await hm.db.execute(
        "INSERT INTO spoken(at, area_id, kind, text) VALUES(?,?,?,?)",
        (now, "living", "briefing", "Goedemorgen."),
    )
    await hm.db.execute(
        "INSERT INTO part_changes(at, part, state, user_id) VALUES(?,?,?,?)",
        (now, "lighting", "off", "demo-user-1"),
    )
    await hm.db.execute(
        "INSERT INTO alarm_log(at, alarm, state) VALUES(?,?,?)", (now, "alarm.house", "armed_away")
    )
    await hm.db.execute(
        "INSERT INTO ai_log(at, purpose, provider, model, instruction, sent, received, "
        "input_tokens, output_tokens, cost, ok) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (now, "ask", "anthropic", "model", "Why", "<data>{}</data>", "ok", 10, 5, 0.25, 1),
    )


async def test_the_night_throws_away_what_is_older_than_a_week(tmp_path: Path) -> None:
    """After a week the night's cleanup throws away the lines of the Logboek: what HouseMind
    did and why, conversations, what it said aloud, parts and the alarm turned on and off. Of a
    question to an AI only its cost stays for the month's budget – what was sent and what came
    back goes. Six days old, everything stays; after 30 days the AI's cost goes too."""
    hm, _clock, _ha = await start(tmp_path)
    await _one_of_each(hm)
    await _age_everything(hm, 6)
    await hm.db.cleanup(hm.clock.now())
    assert [await _count(hm, t) for t in TABLES] == [1, 1, 1, 1, 1]  # six days: all there
    await _age_everything(hm, 8)
    await hm.db.cleanup(hm.clock.now())
    assert [await _count(hm, t) for t in TABLES] == [0, 0, 0, 0, 0]
    asked = await hm.db.fetchall("SELECT * FROM ai_log")
    assert len(asked) == 1 and asked[0]["cost"] == 0.25  # the budget still counts it
    assert (asked[0]["sent"], asked[0]["received"], asked[0]["instruction"]) == ("", "", None)
    await _age_everything(hm, 31)
    await hm.db.cleanup(hm.clock.now())
    assert await _count(hm, "ai_log") == 0
    await hm.stop()


async def test_the_logbook_shows_no_line_older_than_a_week(tmp_path: Path) -> None:
    """Even before the night's cleanup the Logboek shows nothing older than a week: not under
    Laatste 2 dagen (where the latest conversations used to come from any day), not under
    Laatste 7 dagen, not on a day picked further back, and there is no Laatste 30 dagen."""
    hm, _clock, _ha = await start(tmp_path)
    await _one_of_each(hm)
    await _age_everything(hm, 9)
    admin = await viewer(hm, 4)
    for choice in (None, "week", "month"):
        log = await logbook(hm, admin, "demo-user-1", "nl", choice)
        kinds = {i["type"] for i in log["items"]}
        assert not kinds & {"done", "talk", "said", "part", "alarm", "ai"}, (choice, kinds)
    log = await logbook(hm, admin, "demo-user-1", "nl")
    back = (date.fromisoformat(log["today"]) - timedelta(days=9)).isoformat()
    picked = await logbook(hm, admin, "demo-user-1", "nl", "day", back)
    assert not [i for i in picked["items"] if i["type"] != "briefing"]
    assert log["oldest"] == (date.fromisoformat(log["today"]) - timedelta(days=6)).isoformat()
    # Three days old, it is there under Laatste 7 dagen.
    await _age_everything(hm, 3)
    week = await logbook(hm, admin, "demo-user-1", "nl", "week")
    kinds = {i["type"] for i in week["items"]}
    assert {"done", "talk", "said", "part", "alarm", "ai"} <= kinds
    await hm.stop()


async def test_every_line_knows_its_day_also_a_notification_that_waits(tmp_path: Path) -> None:
    """The date beside the time (the administrator, 10-12-2026): a notification that waits for
    you, on top of the Logboek, knows its day as well as its time, like every line below it."""
    hm, clock, _ha = await start(tmp_path)
    assert hm.world is not None
    await hm._raise(
        Kind.IMPORTANT,
        "open:door",
        "notify.open_when_away",
        {"device": "deur"},
        hm.world.snapshot(clock.now()),
    )
    admin = await viewer(hm, 4)
    snap = await views.snapshot(hm, admin)
    waiting = snap["notifications"]
    assert waiting and all(n["day"] == n["day"][:10] and len(n["day"]) == 10 for n in waiting)
    log = await logbook(hm, admin, "demo-user-1", "nl")
    assert waiting[0]["day"] == log["today"]
    await hm.stop()


async def test_my_data_says_the_logbook_keeps_a_week(tmp_path: Path) -> None:
    """'Mijn gegevens' says it in plain words: the Logboek a week, the rest as before; and the
    conversations it counts are those of that week."""
    hm, _clock, _ha = await start(tmp_path)
    terms = views.keep_terms("nl", hm)
    assert any(t.startswith("7 dagen: het Logboek.") for t in terms), terms
    month = next(t for t in terms if t.startswith("30 dagen:"))
    assert "gesprekken" not in month and "HouseMind deed" not in month
    await viewer(hm, 3)  # someone the house knows
    for days in (9, 2):
        await hm.db.execute(
            "INSERT INTO conversations(at, user_id, question, answer) VALUES(?,?,?,?)",
            ((hm.clock.now() - timedelta(days=days)).isoformat(), "demo-user-1", "hoi?", "Hoi."),
        )
    mine = await hm.my_data("demo-user-1", "nl")
    assert mine["known"] and mine["conversations"] == 1  # "1 gesprek ... in de laatste 7 dagen"
    await hm.stop()
