"""Stale air is said when it matters (E7.6, design 128).

In the real house the heads-up for stale air was 'for your information': it stood in the
Logbook, and the phone only got it in the overview at 19:00 – if the air was still bad by then.
'Open a window' only helps now. And HouseMind looked once a quarter of an hour: the word came
up to half an hour after the air turned bad, and two breaths on the sensor a quarter apart were
enough for it. Each test fails without the change."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from housemind.core.clock import SimulatedClock
from housemind.runtime import HouseMind
from tests.helpers import ticks
from tests.test_shower_and_air import BEDROOM_MOTION, CO2, TOPIC, TZ, _open, _start

AFTERNOON = datetime(2026, 11, 23, 14, 0, tzinfo=TZ)
PHONE = "notify.mobile_app_phone_1"
ROOT = Path(__file__).resolve().parents[1]


async def _air(hm: HouseMind, clock: SimulatedClock, ha: Any, ppm: int, minutes: int) -> None:
    """The CO₂ is ``ppm`` for this many minutes, with HouseMind's rounds."""
    await ha.simulate(CO2, str(ppm))
    await ticks(hm, clock, minutes)


def _pushed(ha: Any) -> list[tuple[str, str]]:
    """Which phones got the heads-up, and what it says."""
    return [(n[0], n[2]) for n in ha.notifications if n[3].get("tag") == TOPIC]


async def _in_the_bedroom(
    tmp_path: Path, at: datetime = AFTERNOON
) -> tuple[HouseMind, Any, SimulatedClock]:
    """Someone is in the bedroom, the air is fine, and the review round has just been."""
    hm, ha, clock = await _start(tmp_path, at)
    await ha.simulate(BEDROOM_MOTION, "on")
    hm._last_review = None
    await _air(hm, clock, ha, 900, 1)
    return hm, ha, clock


async def test_stale_air_reaches_the_phone_at_once(tmp_path: Path) -> None:
    """After a quarter of an hour of stale air the phone gets it, in the afternoon and not in
    the overview of 19:00. It stands on Huis as an important message, and Vesta asks attention."""
    hm, ha, clock = await _in_the_bedroom(tmp_path)
    await _air(hm, clock, ha, 1300, 14)
    assert not _pushed(ha)  # not a quarter of an hour yet
    await _air(hm, clock, ha, 1350, 2)
    pushed = _pushed(ha)
    assert [p[0] for p in pushed] == [PHONE]
    assert "bedompt" in pushed[0][1] and "1.350 ppm" in pushed[0][1]
    assert [n["kind"] for n in await hm.notifications() if n["topic"] == TOPIC] == ["important"]
    assert hm.vesta_state(user_id="demo-user-1") == ("attention", TOPIC)
    await _air(hm, clock, ha, 1400, 40)
    assert len(_pushed(ha)) == 1  # one word, not one each minute
    await _air(hm, clock, ha, 900, 2)  # a window opened
    assert TOPIC not in await _open(hm)
    assert (PHONE, TOPIC) in ha.cleared  # and off the phone
    await hm.stop()


async def test_two_breaths_on_the_sensor_are_no_stale_air(tmp_path: Path) -> None:
    """The air is bad for two minutes, twice, a quarter of an hour apart – exactly when the
    review round looks. That is not a quarter of an hour of stale air."""
    hm, ha, clock = await _in_the_bedroom(tmp_path)
    for _ in range(3):
        await _air(hm, clock, ha, 900, 13)
        await _air(hm, clock, ha, 1600, 2)
    assert TOPIC not in await _open(hm)
    assert not _pushed(ha)
    await hm.stop()


async def test_out_of_the_room_for_a_moment_is_the_same_quarter(tmp_path: Path) -> None:
    """Someone sits still, or fetches a drink: the room counts as empty for three minutes. The
    quarter of an hour goes on. Out for longer, and it begins anew."""
    for out, told in ((3, True), (6, False)):
        hm, ha, clock = await _in_the_bedroom(tmp_path / str(out))
        await _air(hm, clock, ha, 1300, 6)
        assert hm.world is not None
        await ha.simulate(BEDROOM_MOTION, "off")
        for _ in range(30):  # until the room counts as empty
            await ha.simulate(CO2, "1300")
            if not hm.world.snapshot(clock.now()).occupancy["bedroom"].occupied:
                break
            await ticks(hm, clock, 1)
        assert not hm.world.snapshot(clock.now()).occupancy["bedroom"].occupied
        await ticks(hm, clock, out)
        assert TOPIC not in await _open(hm)
        await ha.simulate(BEDROOM_MOTION, "on")
        await ticks(hm, clock, 9)
        assert (TOPIC in await _open(hm)) is told, out
        await hm.stop()


async def test_who_is_away_is_not_asked_to_open_a_window(tmp_path: Path) -> None:
    """An important message nobody reacted to also goes to the administrators after a quarter
    of an hour. Not this one: an administrator who is away cannot open the window."""
    hm, ha, clock = await _in_the_bedroom(tmp_path)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,?,?,?)",
        ("demo-user-2", "Resident 2", 3, json.dumps({}), clock.now().isoformat()),
    )
    await ha.simulate("person.resident_1", "not_home")  # the administrator
    await hm._refresh_people()
    await _air(hm, clock, ha, 1300, 60)
    assert [p[0] for p in _pushed(ha)] == ["notify.mobile_app_phone_2"]
    await hm.stop()


async def test_the_word_goes_away_when_the_house_goes_to_sleep(tmp_path: Path) -> None:
    """The house goes to sleep with the air still stale: the message does not keep Vesta
    orange in the night; the morning briefing says how the night was."""
    hm, ha, clock = await _in_the_bedroom(tmp_path, datetime(2026, 11, 23, 18, 0, tzinfo=TZ))
    await _air(hm, clock, ha, 1300, 17)
    assert TOPIC in await _open(hm)
    assert await hm.set_house_mode("sleep")
    await _air(hm, clock, ha, 1300, 2)
    assert TOPIC not in await _open(hm)
    assert (PHONE, TOPIC) in ha.cleared
    await hm.stop()


async def test_a_sensor_that_is_away_for_a_moment_takes_no_word_with_it(tmp_path: Path) -> None:
    """Home Assistant restarts and the sensor has no value for two minutes: the message stays,
    as the air is as stale as before."""
    hm, ha, clock = await _in_the_bedroom(tmp_path)
    await _air(hm, clock, ha, 1300, 17)
    assert TOPIC in await _open(hm)
    await ha.simulate(CO2, "unavailable")
    await ticks(hm, clock, 2)
    hm._last_review = None
    await hm.tick()
    assert TOPIC in await _open(hm)
    await _air(hm, clock, ha, 1280, 2)
    assert TOPIC in await _open(hm) and len(_pushed(ha)) == 1
    await hm.stop()


def _manual(lang: str) -> str:
    return (ROOT / "knowledge" / "manual" / f"{lang}.html").read_text()


async def test_the_manual_and_the_news_say_it_is_important(tmp_path: Path) -> None:
    """What's new tells it in four languages, and the manual calls the heads-up important."""
    hm, _ha, _clock = await _in_the_bedroom(tmp_path)
    words = {
        "nl": ("Bedompte lucht", "Belangrijk"),
        "en": ("Stuffy air", "Important"),
        "de": ("Stickige Luft", "Wichtig"),
        "fr": ("Air confiné", "Important"),
    }
    for lang, (head, kind) in words.items():
        assert "CO₂" in hm.news[lang]["0.4.23"]["list"][0], lang
        item = _manual(lang).split(f"</svg>{head}</p>", 1)[1].split("</div>", 1)[0]
        assert item.endswith(f"{kind}</p>"), (lang, item[-120:])
    await hm.stop()
