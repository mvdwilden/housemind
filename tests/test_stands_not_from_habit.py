"""How bright a lamp goes on is what is set in Standen, not what it happened to be on (E5.36,
design 160; the administrator, 24-12-2026: the standen must have the upper hand over what
HouseMind learned). Not made for that one house: the demo houses, any room, any lamp.

Two things made HouseMind learn a brightness nobody chose. A lamp that is switched on comes back
where it was – where HouseMind itself had put it – and every such "on" counted, so Gedimd kept
itself alive: a garage stayed on 5% for weeks while its Normaal was 98%. And an automation for
one lamp of a group (a coffee corner on full) made the whole group report "100%" without saying
who did it: that counted as someone's hand, and the kitchen "chose" Maximaal. Now only someone
who puts a burning lamp on another stand and leaves it there teaches, three times. Each test
fails without the change, except where its docstring says what it keeps."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.levels import Standen
from housemind.brain.readiness import readiness
from housemind.core.model import Source
from tests.test_day_rhythm import (
    AFTERNOON,
    EVENING,
    GROUP,
    LAMP,
    LUX,
    RHYTHM,
    SENSOR,
    _autonomous,
    _house,
    _lamp,
    _without,
)
from tests.test_orb_housemate import _say

STANDEN = {"pct": [5, 40, 70, 100]}
ELSEWHERE = replace(RHYTHM, lights=("light.kitchen",))  # the living room lamp is in no group
LOW = replace(RHYTHM, min_brightness=1, max_brightness=10)


async def _wait(hm: Any, clock: Any, seconds: float) -> None:
    while seconds > 0:
        step = min(10.0, seconds)
        await clock.advance(step)
        await hm.tick()
        seconds -= step


async def _living(
    tmp_path: Path, at: datetime = EVENING, rhythm: Any = ELSEWHERE, stands: bool = True
) -> tuple[Any, Any, Any]:
    START[0] = at
    hm, clock, ha = await _house(tmp_path, start=at, rhythm=rhythm)
    if stands:
        assert await hm.levels_save(GROUP, {**Standen().to_json(), **STANDEN})
    await _autonomous(hm)
    return hm, clock, ha


def _bright(pct: float) -> dict[str, Any]:
    return {"brightness": round(pct * 255 / 100)}


START = [EVENING]  # the hour of the day this test is about


async def _come_in(hm: Any, clock: Any, ha: Any, hour: int | None = None) -> float | None:
    """They stay a quarter of an hour, go, and the lamps go off. The next day at that hour – or
    this one – someone comes in: how bright it goes on."""
    await _wait(hm, clock, 15 * 60)
    await ha.simulate(SENSOR, "off")
    await _wait(hm, clock, 5 * 60)
    for lamp in ("light.living_reading", "light.living_mood", LAMP, GROUP):
        await ha.simulate(lamp, "off", by=Source.AUTOMATION)
    local = clock.now().astimezone(EVENING.tzinfo)
    then = (local + timedelta(days=1)).replace(hour=hour or START[0].hour, minute=0, second=0)
    await clock.advance((then - local).total_seconds())
    await hm.tick()
    await ha.simulate(LUX, "2")
    await ha.simulate(SENSOR, "on")
    state, pct, _ = _lamp(ha, GROUP)
    assert state == "on"
    return pct


async def _choose(hm: Any, clock: Any, ha: Any, pct: float, stays: float = 70) -> None:
    await ha.simulate(GROUP, "on", _bright(pct), by=Source.PERSON)
    await _wait(hm, clock, stays)


# -- what a lamp happened to be on ---------------------------------------------------------------


@pytest.mark.parametrize("by", [Source.PHYSICAL, Source.PERSON, Source.AUTOMATION])
async def test_a_plain_on_does_not_keep_a_lamp_dimmed(tmp_path: Path, by: Source) -> None:
    """Five times the switch, the app or an automation puts the lamp on, and it comes back at its
    5%. Then someone comes in in the evening: Normaal, as it is set. It stayed at 5%."""
    hm, clock, ha = await _living(tmp_path)
    for _ in range(5):
        await ha.simulate(GROUP, "on", _bright(5), by=by)
        await _wait(hm, clock, 120)
        await ha.simulate(GROUP, "off", by=by)
        await _wait(hm, clock, 120)
    assert await _come_in(hm, clock, ha) == 40
    await hm.stop()


async def test_by_day_it_is_helder(tmp_path: Path) -> None:
    """The same by day: Helder. It was the 5% the lamp used to come back at."""
    hm, clock, ha = await _living(tmp_path, AFTERNOON)
    for _ in range(5):
        await ha.simulate(GROUP, "on", _bright(5), by=Source.PHYSICAL)
        await _wait(hm, clock, 60)
        await ha.simulate(GROUP, "off", by=Source.PHYSICAL)
        await _wait(hm, clock, 60)
    assert await _come_in(hm, clock, ha) == 70
    await hm.stop()


async def test_a_lamp_that_comes_up_slowly_chooses_nothing(tmp_path: Path) -> None:
    """A dimmer that fades up to full after a press on "on" reports a few steps on its way."""
    hm, clock, ha = await _living(tmp_path)
    for _ in range(4):
        await ha.simulate(GROUP, "on", _bright(5), by=Source.PHYSICAL)
        for pct in (30, 70, 100):
            await clock.advance(1)
            await ha.simulate(GROUP, "on", _bright(pct), by=Source.PHYSICAL)
        await _wait(hm, clock, 120)
        await ha.simulate(GROUP, "off", by=Source.PHYSICAL)
        await _wait(hm, clock, 120)
    assert await _come_in(hm, clock, ha) == 40
    await hm.stop()


async def test_without_that_integration_the_standen_say_it_too(tmp_path: Path) -> None:
    """A house where HouseMind makes the day's rhythm itself: it lay between what the lamps had
    been on, so 100% in the evening made every evening Maximaal."""
    START[0] = EVENING
    hm, clock, ha = await _without(tmp_path, EVENING)
    assert await hm.levels_save(GROUP, {**Standen().to_json(), **STANDEN})
    for _ in range(4):
        await ha.simulate(GROUP, "on", _bright(100), by=Source.PHYSICAL)
        await _wait(hm, clock, 120)
        await ha.simulate(GROUP, "off", by=Source.PHYSICAL)
        await _wait(hm, clock, 120)
    hm._daylight_own_kept.clear()
    assert await _come_in(hm, clock, ha) == 40
    await hm.stop()


# -- an automation for one lamp of the group ------------------------------------------------------


@pytest.mark.parametrize("rhythm", [LOW, ELSEWHERE])
@pytest.mark.parametrize("group_first", [False, True])
async def test_one_lamp_of_a_group_on_full_teaches_nothing(
    tmp_path: Path, rhythm: Any, group_first: bool
) -> None:
    """The coffee corner: the room is dark, an automation puts one lamp of the group on full,
    and the group reports 100% by itself, before or after that lamp. Four evenings. It is
    nobody's choice. (On a day's rhythm it taught only when the group was first.)"""
    hm, clock, ha = await _living(tmp_path, rhythm=rhythm)

    async def coffee() -> None:
        by = {GROUP: Source.PHYSICAL, LAMP: Source.AUTOMATION}
        for lamp in (GROUP, LAMP) if group_first else (LAMP, GROUP):
            await ha.simulate(lamp, "on", _bright(100), by=by[lamp])
        await _wait(hm, clock, 120)

    for _ in range(4):
        assert await _come_in(hm, clock, ha) == 40
        await coffee()
        await _wait(hm, clock, 40 * 60)
        for lamp in (LAMP, GROUP):
            await ha.simulate(lamp, "off", by=Source.AUTOMATION)
        await _wait(hm, clock, 60)
        await coffee()
    assert await _come_in(hm, clock, ha) == 40
    await hm.stop()


# -- what people really choose --------------------------------------------------------------------


@pytest.mark.parametrize("rhythm", [LOW, ELSEWHERE])
async def test_three_evenings_another_stand_goes_first(tmp_path: Path, rhythm: Any) -> None:
    """Keeps it (E5.35): they come in, the lamp goes to Normaal, and they turn it up to full.
    After the third time it starts there, and the card says it was learned."""
    hm, clock, ha = await _living(tmp_path, rhythm=rhythm)
    assert hm.learning is not None
    hm.learning.first_seen[("light_on_entry", "living")] = clock.now()
    for _ in range(3):
        assert await _come_in(hm, clock, ha) == 40
        await _choose(hm, clock, ha, 100)
    assert await _come_in(hm, clock, ha) == 100
    card = await _card(hm)
    assert "’s avonds op Maximaal" in card["when"], card["when"]
    await hm.stop()


async def test_asking_vesta_is_choosing_too(tmp_path: Path) -> None:
    """Three evenings "zet de lampen … op 100%": HouseMind carries it out, but they chose it."""
    hm, clock, ha = await _living(tmp_path)
    for _ in range(3):
        assert await _come_in(hm, clock, ha) == 40
        await _say(hm, "Zet het licht in de woonkamer op 100%")
        assert _lamp(ha, GROUP)[1] == 100
        await _wait(hm, clock, 70)
    assert await _come_in(hm, clock, ha) == 100
    await hm.stop()


async def test_putting_it_back_within_a_minute_is_no_choice(tmp_path: Path) -> None:
    """Trying a brighter light and going back, or bright for a moment to find something."""
    hm, clock, ha = await _living(tmp_path)
    for _ in range(4):
        assert await _come_in(hm, clock, ha) == 40
        await _choose(hm, clock, ha, 100, stays=20)
        await _choose(hm, clock, ha, 40)
    assert await _come_in(hm, clock, ha) == 40
    await hm.stop()


async def test_an_evening_says_nothing_about_the_day(tmp_path: Path) -> None:
    """Chosen in the evening, three times: by day it is still Helder. It took the evening's."""
    hm, clock, ha = await _living(tmp_path)
    for _ in range(3):
        await _come_in(hm, clock, ha)
        await _choose(hm, clock, ha, 5)
    assert await _come_in(hm, clock, ha) == 5
    assert await _come_in(hm, clock, ha, AFTERNOON.hour) == 70
    await hm.stop()


async def test_setting_the_standen_anew_makes_them_count_again(tmp_path: Path) -> None:
    """They often chose Maximaal; then an administrator sets this lamp's standen: those count.
    Bewaren without another stand – only the wait, say – leaves what was learned."""
    hm, clock, ha = await _living(tmp_path)
    for _ in range(3):
        await _come_in(hm, clock, ha)
        await _choose(hm, clock, ha, 100)
    assert await hm.levels_save(GROUP, {**Standen().to_json(), **STANDEN})
    assert await _come_in(hm, clock, ha) == 100
    assert await hm.levels_save(GROUP, {**Standen().to_json(), "pct": [5, 45, 70, 100]})
    assert await _come_in(hm, clock, ha) == 45
    await hm.learning.save()
    await hm.learning.reload()  # also after a restart
    assert hm.learning.chosen_stand("living", "evening") is None
    await hm.stop()


async def test_a_lamp_without_standen_goes_by_what_it_learned(tmp_path: Path) -> None:
    """Keeps it (E5.26): nobody set anything for this lamp, so what the house does decides."""
    hm, clock, ha = await _living(tmp_path, stands=False)
    for _ in range(5):
        await ha.simulate(GROUP, "on", _bright(22), by=Source.PERSON)
        await _wait(hm, clock, 120)
        await ha.simulate(GROUP, "off", by=Source.PERSON)
        await _wait(hm, clock, 120)
    assert await _come_in(hm, clock, ha) == 22
    await hm.stop()


# -- what the card says ---------------------------------------------------------------------------


async def _card(hm: Any, lang: str = "nl") -> dict[str, Any]:
    parts = await readiness(hm, lang, 4, True)
    rows = [s for p in parts for s in p.get("skills", [])]
    return next(r for r in rows if r["skill"] == "light_on_entry" and r["area"] == "living")


async def test_the_card_says_what_is_set(tmp_path: Path) -> None:
    """Klaar voor autonomie? said "’s avonds tussen Gedimd en Normaal" for a garage whose lamps
    have four standen: it says the stand per part of the day."""
    hm, clock, ha = await _living(tmp_path)
    assert hm.learning is not None
    hm.learning.first_seen[("light_on_entry", "living")] = clock.now()
    for _ in range(4):
        await ha.simulate(GROUP, "on", _bright(20), by=Source.PHYSICAL)
        await _wait(hm, clock, 60)
        await ha.simulate(GROUP, "off", by=Source.PHYSICAL)
        await _wait(hm, clock, 60)
    said = (await _card(hm))["when"]
    assert "overdag op Helder, ’s avonds op Normaal, ’s nachts op Gedimd" in said, said
    await hm.stop()
