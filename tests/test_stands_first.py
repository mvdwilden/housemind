"""What is set in Standen goes first (E5.35, E5.31, design 159; the administrator, 24-12-2026:
"Ik krijg nog steeds het gevoel dat de standen in Housemind niet de overhand hebben ten opzichte
van de regels die Housemind heeft geleerd"). Not made for that one house: the demo houses, any
room. Three things kept the standen from being followed:

- whoever was back within two minutes, after HouseMind had put the lamps out as they were set,
  stood in the dark for as long as they stayed;
- which of the four standen a lamp got came from the old day's rhythm: a group that never went
  above 10% asked for Gedimd in the middle of the day;
- a lamp on Altijd aan was tried again and again, and every refusal was a line in the Logboek.

Each test fails without the change, except where its docstring says what it keeps."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.daylight import asked
from housemind.brain.levels import Standen
from housemind.brain.readiness import readiness
from housemind.core.model import Source
from housemind.safety.gate import ActionRequest, Decision, Layer, Outcome
from housemind.server.logbook import logbook
from housemind.world.house_mode import HouseMode
from tests.test_bathroom_off_at_once import CEILING, EVENING, MIRROR, _gone, _in, _on, _wait
from tests.test_bathroom_off_at_once import _house as _bathroom
from tests.test_day_rhythm import (
    AFTERNOON,
    GROUP,
    LUX,
    RHYTHM,
    SENSOR,
    ZONE,
    _autonomous,
    _house,
    _lamp,
    _rounds,
)
from tests.test_day_rhythm import EVENING as LIVING_EVENING
from tests.test_goodnight import _asleep
from tests.test_goodnight import _evening as _bedtime
from tests.test_outside_evening import AFTERNOON as AT_DUSK
from tests.test_outside_evening import LAMP as GARDEN
from tests.test_outside_evening import _evening_decisions, _garden, _until
from tests.test_screens import viewer

BOTH = {CEILING, MIRROR}
SOFT = replace(RHYTHM, min_brightness=1, max_brightness=10)  # never above 10%, as in a real hall
STANDEN = {"pct": [1, 5, 20, 24]}


# -- back a moment later -----------------------------------------------------------------------


@pytest.mark.parametrize(("own", "away"), [(0, 20), (0, 60), (0, 110), (1, 60), (1, 62), (1, 110)])
async def test_who_is_back_soon_has_light_again(tmp_path: Path, own: int, away: int) -> None:
    """Five minutes in the bathroom, a moment away – the lamps went out as they were set – and
    back: all of them on again, also for who comes back the very second they went out."""
    hm, clock, ha = await _bathroom(tmp_path, EVENING)
    for lamp in BOTH:
        assert await hm.off_wait_save(lamp, own)
    await _in(hm, clock, ha)
    await _wait(hm, clock, 300)
    assert _on(ha) == BOTH
    await _gone(hm, clock, ha, away)
    assert _on(ha) == set()
    await _in(hm, clock, ha)
    assert _on(ha) == BOTH
    await hm.stop()


async def test_the_lamp_that_was_out_comes_back_beside_one_that_waits_longer(
    tmp_path: Path,
) -> None:
    """The ceiling lamp waits a minute, the other one five: back after a minute and a half the
    other one still burns, and the ceiling lamp comes on again too."""
    hm, clock, ha = await _bathroom(tmp_path, EVENING)
    assert await hm.off_wait_save(CEILING, 1)
    assert await hm.off_wait_save(MIRROR, 5)
    await _in(hm, clock, ha)
    await _wait(hm, clock, 300)
    await _gone(hm, clock, ha, 90)
    assert _on(ha) == {MIRROR}
    await _in(hm, clock, ha)
    assert _on(ha) == BOTH
    await hm.stop()


async def test_what_someone_put_out_stays_out(tmp_path: Path) -> None:
    """Keeps it (E4.17): they switched the ceiling lamp off themselves. Out of the room and back
    within a minute: only the lamp HouseMind put out comes on again."""
    hm, clock, ha = await _bathroom(tmp_path, EVENING)
    for lamp in BOTH:
        assert await hm.off_wait_save(lamp, 0)
    await _in(hm, clock, ha)
    await _wait(hm, clock, 300)
    await ha.simulate(CEILING, "off", by=Source.PHYSICAL)
    await _wait(hm, clock, 60)
    await _gone(hm, clock, ha, 40)
    assert _on(ha) == set()
    await _in(hm, clock, ha)
    assert _on(ha) == {MIRROR}
    await hm.stop()


async def test_a_sensor_that_blinks_puts_nothing_on(tmp_path: Path) -> None:
    """Keeps it: they switched everything off and stayed. The sensor loses them for a moment;
    HouseMind had put nothing out, so nothing goes on."""
    hm, clock, ha = await _bathroom(tmp_path, EVENING)
    for lamp in BOTH:
        assert await hm.off_wait_save(lamp, 0)
    await _in(hm, clock, ha)
    await _wait(hm, clock, 300)
    for lamp in sorted(BOTH):
        await ha.simulate(lamp, "off", by=Source.PHYSICAL)
    await _wait(hm, clock, 60)
    await _gone(hm, clock, ha, 40)
    await _in(hm, clock, ha)
    assert _on(ha) == set()
    await hm.stop()


async def test_who_chose_another_lamp_while_away_keeps_that(tmp_path: Path) -> None:
    """Keeps it: HouseMind put both out, and then someone put one on again: that is the light
    they chose, so the other one stays out."""
    hm, clock, ha = await _bathroom(tmp_path, EVENING)
    for lamp in BOTH:
        assert await hm.off_wait_save(lamp, 0)
    await _in(hm, clock, ha)
    await _wait(hm, clock, 300)
    await _gone(hm, clock, ha, 30)
    assert _on(ha) == set()
    await ha.simulate(MIRROR, "on", by=Source.PERSON)
    await _wait(hm, clock, 10)
    await _in(hm, clock, ha)
    assert _on(ha) == {MIRROR}
    await hm.stop()


# -- how bright: the standen say it ------------------------------------------------------------


async def _living(tmp_path: Path, at: datetime, rhythm: Any = SOFT) -> tuple[Any, Any, Any]:
    hm, clock, ha = await _house(tmp_path, start=at, rhythm=rhythm)
    assert await hm.levels_save(GROUP, {**Standen().to_json(), **STANDEN})
    await _autonomous(hm)
    await ha.simulate(LUX, "2")
    await ha.simulate(SENSOR, "on")
    return hm, clock, ha


@pytest.mark.parametrize(("at", "pct"), [(AFTERNOON, 20), (LIVING_EVENING, 5)])
async def test_a_rhythm_that_stays_low_does_not_make_every_stand_dimmed(
    tmp_path: Path, at: datetime, pct: int
) -> None:
    """The group goes from 1% to 10%; the lamp has its standen at 1, 5, 20 and 24%. Someone comes
    in: Helder by day and Normaal in the evening, each as that lamp has it. It was 1% both
    times."""
    hm, _clock, ha = await _living(tmp_path, at)
    assert _lamp(ha, GROUP)[:2] == ("on", pct)
    await hm.stop()


async def test_the_lamp_that_burns_goes_along_from_stand_to_stand(tmp_path: Path) -> None:
    """On since the afternoon, towards the evening: from Helder to Normaal, and the colour still
    follows the day. It was Gedimd all along."""
    hm, clock, ha = await _living(tmp_path, datetime(2026, 11, 7, 15, 0, tzinfo=ZONE))
    first = _lamp(ha, GROUP)
    assert first[1] == 20
    await clock.advance(40)
    await _rounds(hm, clock, 4 * 60)
    later = _lamp(ha, GROUP)
    assert later[:2] == ("on", 5) and later[2] < first[2]
    await hm.stop()


@pytest.mark.parametrize(("at", "pct"), [(AFTERNOON, 20), (LIVING_EVENING, 5)])
async def test_a_bright_rhythm_does_not_make_every_stand_the_brightest(
    tmp_path: Path, at: datetime, pct: int
) -> None:
    """A group that goes from 60% to 100%: still Helder by day and Normaal in the evening, as
    that lamp has them. It was Maximaal by day, in a dining room that was set to 60%."""
    bright = replace(RHYTHM, min_brightness=60, max_brightness=100)
    hm, _clock, ha = await _living(tmp_path, at, bright)
    assert _lamp(ha, GROUP)[:2] == ("on", pct)
    await hm.stop()


async def test_the_card_of_a_bright_rhythm_says_the_standen_too(tmp_path: Path) -> None:
    """It said "overdag op Maximaal, ’s avonds en ’s nachts op Normaal"."""
    bright = replace(RHYTHM, min_brightness=40, max_brightness=100)
    hm, clock, _ha = await _living(tmp_path, LIVING_EVENING, bright)
    assert hm.learning is not None
    hm.learning.first_seen[("light_on_entry", "living")] = clock.now()
    parts = await readiness(hm, "nl", 4, True)
    rows = [s for p in parts for s in p.get("skills", [])]
    card = next(r for r in rows if r["skill"] == "light_on_entry" and r["area"] == "living")
    said = "overdag op Helder, ’s avonds op Normaal, ’s nachts op Gedimd"
    assert said in card["when"], card["when"]
    await hm.stop()


def test_which_stand_goes_with_the_part_of_the_day() -> None:
    """Day Helder, evening Normaal, night Gedimd, whatever the rhythm's own percentages; and
    what people often chose by hand goes before it."""
    assert asked(1.0, "day", None) == 60
    assert asked(0.0, "evening", None) == 35
    assert asked(0.5, "evening", None) == 47.5
    assert asked(0.0, "night", None) == 15
    assert asked(0.0, "evening", 15.0) == 15  # they put it on Gedimd every evening


async def test_the_card_says_the_standen(tmp_path: Path) -> None:
    """Klaar voor autonomie? said "overdag tot 10%, ’s avonds 1%", which is not what the lamp
    does: it says the standen, and that they say how bright."""
    hm, clock, _ha = await _living(tmp_path, LIVING_EVENING)
    assert hm.learning is not None
    hm.learning.first_seen[("light_on_entry", "living")] = clock.now()
    for lang, bright, normal in (
        ("nl", "Helder", "Normaal"),
        ("en", "Bright", "Normal"),
        ("de", "Hell", "Normal"),
        ("fr", "Vif", "Normal"),
    ):
        parts = await readiness(hm, lang, 4, True)
        rows = [s for p in parts for s in p.get("skills", [])]
        card = next(r for r in rows if r["skill"] == "light_on_entry" and r["area"] == "living")
        assert bright in card["when"] and normal in card["when"], card["when"]
        assert "10%" not in card["when"] and "10 %" not in card["when"], card["when"]
        assert hm.languages.text(lang, "when.detail.day_rhythm_stands") in card["whenDetail"]
    await hm.stop()


# -- Altijd aan: not tried, and not in the Logboek ---------------------------------------------


async def _lines(hm: Any, entity_id: str) -> list[str]:
    """Every line of the Logboek about this lamp, as an administrator on Expert reads it."""
    log = await logbook(hm, await viewer(hm, 4), "demo-user-1", "nl")
    name = hm.model.entities[entity_id].name
    return [str(i.get("text")) for i in log["items"] if name in str(i.get("text"))]


KEPT = {"pct": [15, 35, 60, 100], "colour": [{"rhythm": True}] * 4, "dim": "keep"}


async def test_a_lamp_that_stays_on_is_not_in_the_logbook(tmp_path: Path) -> None:
    """The mirror on Altijd aan. In and out of the bathroom, to bed, and someone switches it off:
    it stays on or goes on again, and the Logboek has not one line about it. The other lamp has
    its lines as always. Whoever asks why at the lamp hears it is on Altijd aan."""
    hm, clock, ha = await _bathroom(tmp_path, EVENING)
    assert hm.world is not None and hm.skills is not None
    assert await hm.levels_save(MIRROR, {**KEPT, "keep": "on", "keep_stand": 3})
    assert await hm.off_wait_save(CEILING, 0)
    await _wait(hm, clock, 60)
    assert ha.states[MIRROR].state == "on"
    for _ in range(3):
        await _in(hm, clock, ha)
        assert _on(ha) == BOTH
        await _gone(hm, clock, ha, 5 * 60)
        assert _on(ha) == {MIRROR}
    await ha.simulate(MIRROR, "off", by=Source.PHYSICAL)
    await _wait(hm, clock, 40 * 60)
    assert ha.states[MIRROR].state == "on"
    hm.world.modes.mode = HouseMode.SLEEP
    await _wait(hm, clock, 10 * 60)
    assert ha.states[MIRROR].state == "on"
    assert await _lines(hm, MIRROR) == []
    assert await _lines(hm, CEILING)
    rows = await hm.db.fetchall(
        "SELECT outcome, action FROM decisions WHERE entity_id = ?", (MIRROR,)
    )
    assert {(r["outcome"], r["action"]) for r in rows} == {("executed", "switch.turn_on")}
    for lang in ("nl", "en", "de", "fr"):
        assert await hm.why_device(MIRROR, lang) == hm.languages.text(lang, "gate.reason.always_on")
    await hm.stop()


async def test_a_lamp_that_stays_off_is_not_tried(tmp_path: Path) -> None:
    """Altijd uit: every time someone came in HouseMind wanted it on and refused itself."""
    hm, clock, ha = await _bathroom(tmp_path, EVENING)
    assert await hm.levels_save(MIRROR, {**KEPT, "keep": "off", "keep_stand": 3})
    await _in(hm, clock, ha)
    assert _on(ha) == {CEILING}
    assert await _lines(hm, MIRROR) == []
    assert MIRROR not in hm.last_not_done
    await hm.stop()


async def test_at_bedtime_it_is_left_alone(tmp_path: Path) -> None:
    """The house goes to sleep: the toilet lamp on Altijd aan stays on, and HouseMind did not even
    want it off."""
    hm, ha = await _bedtime(tmp_path)
    assert await hm.levels_save("light.toilet", {**KEPT, "keep": "on", "keep_stand": 0})
    await _asleep(hm)
    assert ha.states["light.toilet"].state == "on"
    assert "light.toilet" not in hm.last_not_done
    assert not [d for d in hm.status.thoughts if d.request.entity_id == "light.toilet"]
    await hm.stop()


@pytest.mark.parametrize("keep", ["on", "off"])
async def test_outside_it_is_left_alone(tmp_path: Path, keep: str) -> None:
    """The garden lamp on Altijd aan or Altijd uit: the evening light outside does not put it on
    at dusk, nor off at the end of the evening."""
    hm, clock, ha = await _garden(tmp_path, HouseMode.AWAY)
    assert await hm.levels_save(GARDEN, {**KEPT, "keep": keep, "keep_stand": 1})
    await _until(hm, clock, AT_DUSK + timedelta(hours=1), step=30)
    await _until(hm, clock, AT_DUSK + timedelta(hours=10), step=120)
    assert ha.states[GARDEN].state == keep
    assert _evening_decisions(hm) == [] and GARDEN not in hm.last_not_done
    await hm.stop()


async def test_what_was_written_before_is_out_of_sight_too(tmp_path: Path) -> None:
    """The refusals an earlier version wrote down stay in the database for a week: the Logboek
    does not show them any more."""
    hm, clock, _ha = await _bathroom(tmp_path, EVENING)
    request = ActionRequest(
        Layer.REFLEX, MIRROR, "switch.turn_off", {}, "nobody_home", "light_off_leave", "bathroom",
        created_at=clock.now(),
    )  # fmt: skip
    for reason in ("always_on", "always_off"):
        await hm._record(Decision(request, Outcome.DENIED, reason, None, (), clock.now()))
    await clock.advance(timedelta(minutes=1).total_seconds())
    assert await _lines(hm, MIRROR) == []
    await hm._record(Decision(request, Outcome.DENIED, "human_control", None, (), clock.now()))
    assert await _lines(hm, MIRROR)  # another reason still shows
    await hm.stop()
