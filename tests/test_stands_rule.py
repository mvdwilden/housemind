"""Standen aan: niets wat HouseMind leerde gaat ervoor – and what Brein says is what happens
(E5.4, E5.7, E5.11, E5.35, E5.36, design 171; the administrator, 27-12-2026: "2 minuten is 2
minuten en geen 6 minuten"). With the standen off, HouseMind decides as it learned.

Not made for one house: the demo houses, any lamp, any room, every language. Each test fails
without the change, except where its docstring says what it keeps."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.levels import Standen
from housemind.brain.when import when
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind
from tests.test_automation_in_row import _expert, _row
from tests.test_day_rhythm import AFTERNOON, GROUP, _lamp, _without
from tests.test_day_rhythm import _come_in as _enter
from tests.test_lamp_off_wait import (
    CEILING,
    COLOUR,
    PRESENCE,
    READING,
    evening_in_the_living_room,
    local,
    nobody_there,
    pct,
    start,
    until,
)
from tests.test_outside_arrival import ARRIVAL, DRIVE, _away
from tests.test_real_house_counts import _until
from tests.test_stands_not_from_habit import ELSEWHERE, LOW, STANDEN, _choose, _come_in, _living

LANGS = ("nl", "en", "de", "fr")


def _off(hm: HouseMind, lang: str = "nl", step: Step = Step.AUTONOMOUS) -> str:
    return when(hm, lang, "light_off_leave", "living", step, 4)["when"]


def _lamps_of_the_room(hm: HouseMind) -> list[str]:
    return [
        e.entity_id
        for e in hm.model.entities.values()
        if e.entity_id.startswith("light.")
        and (area := hm.model.area_of(e.entity_id)) is not None
        and area.id == "living"
        and hm.model.steered_by.get(e.entity_id) in (None, e.entity_id)
    ]


# -- the sentence says the minutes that count ------------------------------------------------------


async def test_two_minutes_is_two_minutes_in_the_sentence_and_in_the_room(tmp_path: Path) -> None:
    """The room learned 6 minutes; every lamp has 2 at Standen. Brein said "6 minuten". It says
    2, says where that comes from, and the lamps do it."""
    hm, clock, ha = await evening_in_the_living_room(tmp_path)
    assert hm.learning is not None
    hm.learning.seed_hold("living", 6.0, clock.now())
    assert "als er 6 minuten niemand meer is" in _off(hm)  # keeps it: nothing set, so learned
    lamps = _lamps_of_the_room(hm)
    assert len(lamps) > 1
    for lamp in lamps:
        assert await hm.off_wait_save(lamp, 2)
    said = _off(hm)
    assert "als er 2 minuten niemand meer is, eerst 1 minuut gedimd" in said, said
    assert said.endswith("; zo staat het bij Standen."), said
    assert "6" not in said, said
    empty = await nobody_there(hm, clock, ha)
    await until(clock, hm, empty + timedelta(seconds=50))
    assert pct(ha, READING) == 100
    await until(clock, hm, empty + timedelta(seconds=62))
    await until(clock, hm, empty + timedelta(seconds=90))
    assert pct(ha, READING) == 15  # the warning, inside the two minutes
    await until(clock, hm, empty + timedelta(minutes=2, seconds=5))
    assert all(ha.states[lamp].state == "off" for lamp in lamps)
    await hm.stop()


async def test_lamps_with_other_minutes_are_each_named(tmp_path: Path) -> None:
    """One lamp 1 minute, one at once, the third as the room learned: each with its own time."""
    hm, clock, _ha = await evening_in_the_living_room(tmp_path, colour=True)
    assert hm.learning is not None
    hm.learning.seed_hold("living", 6.0, clock.now())
    assert await hm.off_wait_save(READING, 1)
    assert await hm.off_wait_save(CEILING, 0)
    said = _off(hm)
    reading, ceiling, third = (hm.model.entities[e].name for e in (READING, CEILING, COLOUR))
    assert (
        f"als er niemand meer is: {ceiling} meteen, {reading} na 1 minuut, {third} na 6 minuten,"
        " eerst even gedimd; zo staat het bij Standen."
    ) in said, said
    await hm.stop()


async def test_at_zero_it_says_as_soon_as_nobody_is_there(tmp_path: Path) -> None:
    hm, _clock, _ha = await evening_in_the_living_room(tmp_path)
    for lamp in _lamps_of_the_room(hm):
        assert await hm.off_wait_save(lamp, 0)
    said = _off(hm)
    assert "zodra er niemand meer is; zo staat het bij Standen." in said, said
    assert "gedimd" not in said, said  # at 0 there is no warning
    await hm.stop()


async def test_a_half_minute_is_said_as_people_say_it(tmp_path: Path) -> None:
    """Learned seven and a half minutes: "7,5 minuten", not "450 seconden"."""
    hm, clock, _ha = await evening_in_the_living_room(tmp_path)
    assert hm.learning is not None
    hm.learning.seed_hold("living", 7.5, clock.now())
    assert "als er 7,5 minuten niemand meer is" in _off(hm)
    assert "for 7.5 minutes" in _off(hm, "en")
    await hm.stop()


async def test_a_lamp_that_stays_on_is_not_in_the_sentence(tmp_path: Path) -> None:
    """Altijd aan: HouseMind never puts it off, so the sentence has no time for it."""
    hm, _clock, _ha = await evening_in_the_living_room(tmp_path)
    for lamp in _lamps_of_the_room(hm):
        assert await hm.off_wait_save(lamp, 2)
    assert await hm.levels_save(READING, {**Standen().to_json(), "keep": "on", "keep_stand": 1})
    assert await hm.off_wait_save(READING, 9)
    said = _off(hm)
    assert "als er 2 minuten niemand meer is" in said and "9" not in said, said
    await hm.stop()


@pytest.mark.parametrize("lang", LANGS)
async def test_every_language_says_the_set_minutes(tmp_path: Path, lang: str) -> None:
    """The same in every language and at every step: the set minutes, never the learned ones."""
    hm, clock, _ha = await evening_in_the_living_room(tmp_path)
    assert hm.learning is not None
    hm.learning.seed_hold("living", 6.0, clock.now())
    lamps = _lamps_of_the_room(hm)

    async def put(*minutes: int) -> list[str]:
        for i, lamp in enumerate(lamps):
            assert await hm.off_wait_save(lamp, minutes[min(i, len(minutes) - 1)])
        steps = (Step.AUTONOMOUS, Step.PROPOSE, Step.OBSERVE)
        return [_off(hm, lang, step) for step in steps]

    for minutes in ((2,), (0,), (3, 2), (0, 2)):
        for said in await put(*minutes):
            assert "{" not in said and "when." not in said and "  " not in said, said
            assert "6" not in said, said
            assert ("2" in said) == (2 in minutes), said
    await hm.stop()


# -- standen on: nothing learned; standen off: as learned ------------------------------------------


@pytest.mark.parametrize("rhythm", [LOW, ELSEWHERE])
async def test_three_evenings_another_stand_changes_nothing(tmp_path: Path, rhythm: Any) -> None:
    """Until 0.6.7 three evenings of turning it up made HouseMind start on full, whatever was
    set. A hand counts for that evening; the next one it is the stand that was set."""
    hm, clock, ha = await _living(tmp_path, rhythm=rhythm)
    for _ in range(4):
        assert await _come_in(hm, clock, ha) == 40
        await _choose(hm, clock, ha, 100)
    assert await _come_in(hm, clock, ha) == 40
    await hm.stop()


async def test_what_an_older_version_kept_is_gone_after_the_update(tmp_path: Path) -> None:
    """A house that comes from 0.6.5 has such choices in its memory: they no longer count, and
    nothing else that was learned goes with them."""
    hm, clock, ha = await _living(tmp_path)
    assert hm.learning is not None
    for name, key in (("light_chosen", "brightness_pct"), ("light_on_entry", "brightness_pct")):
        await hm.db.execute(
            "INSERT INTO skill_values(skill, area_id, bucket, key, mean, weight, updated)"
            " VALUES(?, 'living', 'evening', ?, 100, 9, ?)",
            (name, key, clock.now().isoformat()),
        )
    await hm.learning.load()
    kept = {k[0] for k in hm.learning.values}
    assert "light_chosen" not in kept and "light_on_entry" in kept
    rows = await hm.db.fetchall("SELECT skill FROM skill_values WHERE skill = 'light_chosen'")
    assert not rows
    assert await _come_in(hm, clock, ha) == 40
    await hm.stop()


async def test_only_the_minutes_set_is_standen_on_too(tmp_path: Path) -> None:
    """Whoever only set the minutes sees the four start values in the same window, with the
    standen on. The lamp goes by those, not by the 22% this room learned. With its standen off
    it does what it learned – brightness and minutes – and the sentence says so."""
    hm, clock, ha = await start(local(19, 20, 0), tmp_path)
    assert hm.learning is not None
    hm.learning.values[("light_on_entry", "living", "*", "brightness_pct")] = (
        22.0,
        5.0,
        clock.now(),
    )
    hm.learning.seed_hold("living", 6.0, clock.now())
    for lamp in _lamps_of_the_room(hm):
        assert await hm.off_wait_save(lamp, 2)
    await ha.simulate(PRESENCE, "on")
    await clock.advance(11)
    await hm.tick()
    assert pct(ha, READING) == 35  # Normaal, as the window shows it
    await ha.simulate(PRESENCE, "off")
    await until(clock, hm, clock.now() + timedelta(minutes=3))
    assert ha.states[READING].state == "off"

    for lamp in _lamps_of_the_room(hm):
        assert await hm.levels_use(lamp, False)
    said = _off(hm)
    assert "als er 6 minuten niemand meer is" in said and "Standen" not in said, said
    await ha.simulate(PRESENCE, "on")
    await clock.advance(11)
    await hm.tick()
    assert pct(ha, READING) == 22
    empty = await nobody_there(hm, clock, ha)
    await until(clock, hm, empty + timedelta(minutes=4))
    assert ha.states[READING].state == "on"
    await hm.stop()


async def test_switching_the_standen_on_keeps_what_was_learned_for_later(tmp_path: Path) -> None:
    """What people chose beside the day's rhythm was erased when an administrator saved the
    standen. Off again, HouseMind should go by what it learned – so it stays."""
    hm, clock, _ha = await _living(tmp_path, rhythm=LOW, stands=False)
    assert hm.learning is not None
    slot = ("day_rhythm", "living", "evening", "brightness_pct")
    hm.learning.values[slot] = (20.0, 5.0, clock.now())
    assert await hm.levels_save(GROUP, {**Standen().to_json(), **STANDEN})
    assert await hm.levels_use(GROUP, False)
    assert await hm.levels_use(GROUP, True)
    assert slot in hm.learning.values
    await hm.stop()


async def test_the_days_rhythm_has_no_learned_shift_with_the_standen_on(tmp_path: Path) -> None:
    """People here chose a whiter light beside the day's rhythm. With the standen on the colour
    is the rhythm's own; with them off, it is shifted as learned."""
    hm, clock, ha = await _living(tmp_path, rhythm=LOW, stands=False)
    assert hm.learning is not None
    part = "evening"
    hm.learning.values[("day_rhythm", "living", part, "color_temp_kelvin")] = (
        900.0,
        9.0,
        clock.now(),
    )

    async def colour() -> Any:
        await _come_in(hm, clock, ha)
        return _lamp(ha, GROUP)[2]

    learned = await colour()
    assert await hm.levels_save(GROUP, {**Standen().to_json(), **STANDEN})
    plain = await colour()
    assert learned is not None and plain is not None and learned > plain
    assert await hm.levels_use(GROUP, False)
    assert await colour() == learned
    await hm.stop()


# -- outside ---------------------------------------------------------------------------------------


async def test_coming_home_the_lamp_keeps_its_own_minutes(tmp_path: Path) -> None:
    """The driveway lamp has 2 minutes at Standen and the house learned 7.5 for coming home: it
    goes out after 2, and the card says 2."""
    hm, clock, ha = await _away(tmp_path)
    await _expert(hm)
    assert hm.learning is not None
    hm.learning.values[(ARRIVAL, "driveway", "*", "on_minutes")] = (7.5, 9.0, clock.now())
    assert await hm.off_wait_save(DRIVE, 2)
    row = await _row(hm, ARRIVAL, "driveway")
    assert "en 2 minuten later weer uit" in row["when"], row["when"]
    await ha.simulate("person.resident_1", "home")
    home = clock.now()
    assert ha.states[DRIVE].state == "on"
    await _until(hm, clock, home + timedelta(minutes=1, seconds=30), step=30)
    assert ha.states[DRIVE].state == "on"
    await _until(hm, clock, home + timedelta(minutes=2, seconds=30), step=30)
    assert ha.states[DRIVE].state == "off"
    await hm.stop()


async def test_coming_home_at_zero_there_is_still_light_to_walk_in(tmp_path: Path) -> None:
    """0 minutes: nobody is seen outside, but somebody just came home. One minute, not none."""
    hm, clock, ha = await _away(tmp_path)
    assert await hm.off_wait_save(DRIVE, 0)
    await ha.simulate("person.resident_1", "home")
    home = clock.now()
    await _until(hm, clock, home + timedelta(seconds=40), step=20)
    assert ha.states[DRIVE].state == "on"
    await _until(hm, clock, home + timedelta(seconds=80), step=20)
    assert ha.states[DRIVE].state == "off"
    await hm.stop()


@pytest.mark.parametrize("stands", ["never set", "on", "off"])
async def test_the_houses_own_rhythm_uses_no_learned_colour_with_the_standen_on(
    tmp_path: Path, stands: str
) -> None:
    """A house where HouseMind makes the day's rhythm itself, between the colours the room
    learned: 3000 K day and evening. With the standen on "Dagritme" is the rhythm itself, white
    by day; without them, or with them off, it keeps the 3000 K."""
    hm, clock, ha = await _without(tmp_path, AFTERNOON)
    assert hm.learning is not None
    for slot in ("free|13:00", "free|20:00"):
        hm.learning.values[("light_on_entry", "living", slot, "color_temp_kelvin")] = (
            3000.0,
            5.0,
            clock.now(),
        )
    hm._daylight_own_kept.clear()
    if stands != "never set":
        assert await hm.levels_save(GROUP, {**Standen().to_json(), **STANDEN})
        assert await hm.levels_use(GROUP, stands == "on")
    await _enter(ha)
    state, _, kelvin = _lamp(ha, GROUP)
    assert state == "on" and kelvin is not None
    assert kelvin > 3700 if stands == "on" else kelvin == 3000
    await hm.stop()
