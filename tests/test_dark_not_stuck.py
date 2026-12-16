"""A room that stayed dark once does not teach itself to stay dark (the administrator,
01-12-2026: why do the lights in two bedrooms and the upstairs hall not go on by themselves
when someone walks in?). In a real house the hall upstairs was on Autonomous,
the presence sensor saw someone dozens of times an evening, and the light never went on – only
the night light at night. HouseMind learns per room when it is dark enough for light (E4.7):
a coming in where no lamp went on taught "no light wanted", HouseMind's own light taught nothing.
So every evening the hall stayed dark, it learned once more that it should stay dark.

Now only people teach it: on Autonomous nobody switching is no answer; HouseMind's own light
that nobody put out, after sunset, is light wanted; when it is really dark outside what a room
learned never keeps the light off; Brein says what was learned; Vergeet forgets it. Each test
fails without the change; what it checks is its docstring."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from housemind.brain.learning import LIGHT, NONE, Learning
from housemind.brain.when import When
from housemind.knowledge.catalog import Step
from tests.helpers import wait_seconds as _wait
from tests.test_real_house_counts import _house

HALL_MOTION = "binary_sensor.hall_motion"
HALL_LAMP = "light.hall"


async def _walk_through(hm, ha, clock, times: int) -> None:  # type: ignore[no-untyped-def]
    for _ in range(times):
        await ha.simulate(HALL_MOTION, "on")
        await _wait(hm, clock, 15)
        await ha.simulate(HALL_MOTION, "off")
        await _wait(hm, clock, 12 * 60)  # gone, and the moment of coming in is over


async def test_a_hall_that_stayed_dark_does_not_teach_itself_to_stay_dark(
    tmp_path: Path,
) -> None:
    """The hall is on Autonomous. One evening HouseMind is paused, and people walk through the
    dark hall eight times without light. After the pause someone comes in: the light goes on.
    Before, those eight evenings without light taught "no light wanted here", for good."""
    hm, clock, ha = await _house(tmp_path, located=True)
    assert hm.learning is not None and hm.world is not None
    hm.world.modes.manual = True  # the evening stays an evening at home
    # Someone is still up in the living room: the walks run past 21:00, and in a hall where the
    # dog may be, only someone who sat there is no dog once the house may sleep (E3.36).
    await ha.simulate("binary_sensor.living_presence", "on")
    hm.learning.steps[("light_on_entry", "hall")] = Step.AUTONOMOUS
    await hm.pause(0)
    await _walk_through(hm, ha, clock, 8)
    assert ha.states[HALL_LAMP].state == "off"
    await hm.pause(None)
    await ha.simulate(HALL_MOTION, "on")
    await _wait(hm, clock, 5)
    assert ha.states[HALL_LAMP].state == "on"
    await hm.stop()


def _arrive(learning: Learning, at: datetime, sun: float, housemind: str = "") -> None:
    learning.arrived(
        "light_on_entry", "hall", [HALL_LAMP], at, {"sun": sun}, True, False, "c", f"g{at}", at
    )
    if housemind:
        learning.arrivals[-1].housemind = housemind
    learning.expire(at + timedelta(minutes=5))


def _counts(learning: Learning) -> dict[str, float]:
    out: dict[str, float] = {}
    for (_area, _measure, _band, outcome), count in learning.levels.items():
        out[outcome] = out.get(outcome, 0.0) + count.weight
    return out


def test_only_people_teach_when_it_is_dark_enough() -> None:
    """Nobody switching teaches "no light" only while HouseMind just watches; on Autonomous it
    teaches nothing. HouseMind's own light that nobody put out is light wanted – after sunset,
    never by day (a sunny afternoon behind a curtain is no dark, B-508)."""
    at = datetime(2026, 12, 1, 18, 0, tzinfo=UTC)
    watching = Learning(db=None, installed_at=datetime(2026, 11, 1, tzinfo=UTC))  # type: ignore[arg-type]
    watching.acting = lambda skill, area: False
    _arrive(watching, at, -10.0)
    assert _counts(watching) == {NONE: 1.0}
    acting = Learning(db=None, installed_at=datetime(2026, 11, 1, tzinfo=UTC))  # type: ignore[arg-type]
    acting.acting = lambda skill, area: True
    _arrive(acting, at, -10.0)
    assert _counts(acting) == {}
    _arrive(acting, at + timedelta(hours=1), -15.0, housemind="executed")
    assert _counts(acting) == {LIGHT: 1.0}
    _arrive(acting, at + timedelta(hours=2), 20.0, housemind="executed")
    assert _counts(acting) == {LIGHT: 1.0}  # by day: nothing


def test_really_dark_outside_the_learned_line_never_keeps_the_light_off() -> None:
    """A room where people came in without light many times: in the twilight that still says
    "light enough"; when the sun is far under the horizon the general rule decides."""
    learning = Learning(db=None, installed_at=datetime(2026, 11, 1, tzinfo=UTC))  # type: ignore[arg-type]
    now = datetime(2026, 12, 1, 18, 0, tzinfo=UTC)
    for sun in (1.0, 1.5, 2.0, -10.0, -12.0, -14.0, -15.0):
        learning._level("hall", {"sun": sun}, NONE, now)
    assert learning.dark("hall", {"sun": 1.0}, now) is False  # twilight: as people showed it
    assert learning.dark("hall", {"sun": -12.0}, now) is None  # really dark: the general rule


async def test_brein_says_what_was_learned_and_vergeet_forgets_it(tmp_path: Path) -> None:
    """In Brein the rule says it honestly when people here wanted no light even at the
    darkest: only when it is really dark outside – not the general "lux < 40". Vergeet dit
    forgets what HouseMind learned of the dark in that room too."""
    hm, _clock, _ha = await _house(tmp_path, located=True)
    assert hm.learning is not None
    now = hm.clock.now()
    for sun in (-8.0, -10.0, -12.0, -14.0, -16.0, -18.0):
        hm.learning._level("hall", {"sun": sun}, NONE, now)
    said = When(hm, "nl").row("light_on_entry", "hall", Step.AUTONOMOUS, 4)
    assert "pas als het buiten echt donker is" in said["whenDetail"], said
    assert await hm.forget_pair("light_on_entry", "hall")
    assert not [k for k in hm.learning.levels if k[0] == "hall"]
    said = When(hm, "nl").row("light_on_entry", "hall", Step.AUTONOMOUS, 4)
    assert "echt donker" not in said["whenDetail"]
    await hm.stop()
