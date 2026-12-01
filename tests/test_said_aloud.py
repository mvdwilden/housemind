"""The morning briefing and the bedtime check are said aloud, also with a resident without a
phone of their own, and what was said is in the Logboek (the administrator, 01-12-2026: "ik
heb de laatste paar dagen niet gemerkt dat de speakers worden gebruikt om in de ochtend en
avond rapport uit te brengen. Werkt dit nog? En wordt dit ook getoond in het logboek?").

In the real house "Er wonen mensen zonder eigen telefoon" was on. Such a resident counts as
Carefree on shared speakers (E3.31), and on Carefree HouseMind says nothing by itself – so the
briefing was never said, and the bedtime check came as a message instead. Now what someone at
home switched on for themselves is said; everything else stays as calm as before, and guests
still keep it quiet. Each test fails without the change, except the one that checks nothing
else got louder; what it checks is its docstring."""

from __future__ import annotations

from pathlib import Path

from housemind.core.model import Source
from housemind.server import views
from housemind.server.logbook import logbook
from housemind.world.house_mode import HouseMode
from tests.test_briefing import evening_on_the_sofa, local, start, wake_up


async def test_the_morning_briefing_is_said_with_a_resident_without_a_phone(
    tmp_path: Path,
) -> None:
    """The house wakes up and someone walks into the kitchen: the briefing is said there,
    though a resident without a phone may be home."""
    hm, clock, ha = await start(local(19, 6, 55), tmp_path)
    await hm.set_house_setting("phoneless_residents", True)
    await wake_up(hm, clock, ha)
    assert [target for target, _ in ha.spoken] == ["assist_satellite.kitchen"]
    assert "Tandarts" in ha.spoken[0][1]
    await hm.stop()


async def test_the_bedtime_check_is_said_with_a_resident_without_a_phone(
    tmp_path: Path,
) -> None:
    """Someone goes to bed and everything is closed: HouseMind says so quietly in the bedroom,
    though a resident without a phone may be home."""
    hm, clock, ha = await start(local(19, 21, 50), tmp_path, satellites=("bedroom",))
    await hm.set_house_setting("phoneless_residents", True)
    await evening_on_the_sofa(hm, clock, ha)
    await ha.simulate("light.bedroom", "on", by=Source.PHYSICAL)
    ok = hm.vesta_phrases.variants("nl", "bedtime_ok", False)
    assert [t for t, _ in ha.spoken] == ["assist_satellite.bedroom"] and ha.spoken[0][1] in ok
    await hm.stop()


async def test_anything_else_stays_quiet_and_guests_keep_the_briefing_quiet(
    tmp_path: Path,
) -> None:
    """With a resident without a phone, something HouseMind would say by itself – a washing
    machine that is done – stays as quiet as on Carefree. With guests, the briefing too."""
    hm, clock, ha = await start(local(19, 6, 55), tmp_path)
    await hm.set_house_setting("phoneless_residents", True)
    assert hm.world is not None
    await ha.simulate("binary_sensor.kitchen_motion", "on")
    await clock.advance(30)
    await hm.tick()
    snapshot = hm.world.look(clock.now())
    assert snapshot.occupied("kitchen")
    assert not await hm.say(snapshot, "kitchen", "De wasmachine is klaar.", "reminder")
    await hm.set_house_setting("phoneless_residents", False)
    assert await hm.say(snapshot, "kitchen", "De wasmachine is klaar.", "reminder")
    await hm.stop()

    hm, clock, ha = await start(local(19, 6, 55), tmp_path / "guests")
    assert hm.world is not None
    await hm.set_house_setting("phoneless_residents", True)
    assert await hm.set_house_mode("guests")  # "Er komt oppas"
    hm._woke = clock.now().astimezone(local(19, 0).tzinfo)  # the house just woke up
    await ha.simulate("binary_sensor.kitchen_motion", "on")
    for _ in range(4):
        await clock.advance(60)
        await hm.tick()
    assert hm.world.modes.mode is HouseMode.GUESTS
    assert ha.spoken == []  # guests: shared speakers as on Carefree (E2.8)
    await hm.stop()


async def test_what_was_said_aloud_is_in_the_logboek(tmp_path: Path) -> None:
    """The briefing said in the kitchen is one line in the Logboek – in which room, word for
    word – instead of the morning card beside it; the bedtime check said in the bedroom too.
    What HouseMind says by itself otherwise keeps no words."""
    hm, clock, ha = await start(local(19, 6, 55), tmp_path)
    await hm.set_house_setting("phoneless_residents", True)
    await wake_up(hm, clock, ha)
    said = ha.spoken[0][1]
    viewer = await views.load_viewer(hm, "demo-user-1", None, trusted_local=False)
    items = (await logbook(hm, viewer, "demo-user-1", "nl"))["items"]
    lines = [i for i in items if i["type"] == "said"]
    assert [(i["kind"], i["title"], i["text"]) for i in lines] == [
        ("briefing", "Vandaag in het kort, hardop gezegd in Keuken", said)
    ]
    assert not [i for i in items if i["type"] == "briefing"]  # once, not twice
    await hm.stop()

    hm, clock, ha = await start(local(19, 21, 50), tmp_path / "evening", satellites=("bedroom",))
    await evening_on_the_sofa(hm, clock, ha)
    await ha.simulate("light.bedroom", "on", by=Source.PHYSICAL)
    viewer = await views.load_viewer(hm, "demo-user-2", None, trusted_local=False)
    items = (await logbook(hm, viewer, "demo-user-2", "nl"))["items"]
    lines = [i for i in items if i["type"] == "said"]
    assert [(i["kind"], i["text"]) for i in lines] == [("bedtime", ha.spoken[0][1])]
    assert lines[0]["title"].startswith("Voor het slapen, hardop gezegd in ")
    rows = await hm.db.fetchall("SELECT kind, text FROM spoken")
    assert [(r["kind"], r["text"] is not None) for r in rows] == [("bedtime", True)]
    await hm.stop()
