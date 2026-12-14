"""At night no full light from a lamp that cannot dim (E5.12; the administrator, 14-12-2026:
"Ik wil alleen weten waarom HouseMind niet heeft bedacht om het licht gedimd te zetten 's
nachts").

In a real house someone came into the bathroom at two at night. HouseMind put the lamps that dim
on at their Gedimd, and at the same moment the switch behind the wall switch, which powers a lamp
that only goes on and off: full light, while the house slept. Now, while the house sleeps, a lamp
or switch that cannot dim stays off when a lamp there that dims goes on; without such a lamp it
does go on, so nobody stands in the dark. The first test fails without the change, the other two
keep it from leaving anyone in the dark; what each checks is its docstring."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from housemind.brain.levels import Standen
from housemind.core.clock import SimulatedClock
from housemind.core.model import Source
from housemind.ha.fake import FakeHomeAssistant
from housemind.runtime import HouseMind
from housemind.world.house_mode import HouseMode
from tests.test_switch_lamp_counts import CEILING, MIRROR, MOTION, _all_off, _bathroom, _visit

NIGHT = datetime(2026, 10, 20, 0, 0, tzinfo=UTC)  # two at night in Amsterdam


async def _used(hm: HouseMind, clock: SimulatedClock, ha: FakeHomeAssistant, *lamps: str) -> None:
    """People use these lamps in the bathroom: each switched on by hand at the door, then all
    off and the room empty."""
    for lamp in lamps:
        await ha.simulate(lamp, "on", by=Source.PHYSICAL)
    await ha.simulate(MOTION, "on")
    await _all_off(hm, clock, ha)


async def _night(hm: HouseMind, clock: SimulatedClock) -> None:
    """Two at night, the house asleep for hours."""
    assert hm.world is not None
    await clock.advance((NIGHT - clock.now()).total_seconds())
    hm.world.modes.mode = HouseMode.SLEEP
    hm.world.modes.since = clock.now() - timedelta(hours=3)
    hm.world.modes.manual = True
    await hm.tick()


def _pct(ha: FakeHomeAssistant, lamp: str) -> int | None:
    state = ha.states[lamp]
    brightness = state.attributes.get("brightness")
    if state.state != "on" or not isinstance(brightness, int | float):
        return None
    return round(brightness * 100 / 255)


async def test_at_night_a_switch_stays_off_when_a_lamp_that_dims_goes_on(tmp_path: Path) -> None:
    """People use both the ceiling lamp, which dims, and the switch of the mirror lamp in the
    bathroom. Someone comes in at two at night while the house sleeps: the ceiling lamp goes on
    at its Gedimd, the mirror lamp stays off – also with its choice at Gedimd left as it is."""
    hm, clock, ha = await _bathroom(tmp_path)
    assert hm.learning is not None
    await _used(hm, clock, ha, CEILING, MIRROR)
    assert hm.learning.usual_lights("bathroom") == {CEILING, MIRROR}
    await _night(hm, clock)
    await _visit(hm, clock, ha)
    assert ha.states[CEILING].state == "on"
    assert _pct(ha, CEILING) == hm.light_levels.real(CEILING, 15)  # its Gedimd
    assert ha.states[MIRROR].state == "off", "a full light while the house sleeps"
    await hm.stop()


async def test_at_night_a_switch_alone_still_goes_on(tmp_path: Path) -> None:
    """People only use the switch of the mirror lamp in the bathroom. Someone comes in at night:
    there is no lamp that dims, so the mirror lamp does go on – nobody stands in the dark."""
    hm, clock, ha = await _bathroom(tmp_path)
    assert hm.learning is not None
    await _used(hm, clock, ha, MIRROR)
    assert hm.learning.usual_lights("bathroom") == {MIRROR}
    await _night(hm, clock)
    await _visit(hm, clock, ha)
    assert ha.states[MIRROR].state == "on"
    await hm.stop()


async def test_at_night_a_switch_goes_on_when_the_lamp_that_dims_is_always_off(
    tmp_path: Path,
) -> None:
    """The ceiling lamp of the bathroom is on Altijd uit: HouseMind never puts it on. Someone
    comes in at night: the mirror lamp goes on, because the ceiling lamp stays off."""
    hm, clock, ha = await _bathroom(tmp_path)
    await _used(hm, clock, ha, CEILING, MIRROR)
    assert await hm.levels_save(CEILING, {**Standen().to_json(), "keep": "off"})
    await _night(hm, clock)
    await _visit(hm, clock, ha)
    assert ha.states[CEILING].state == "off"
    assert ha.states[MIRROR].state == "on"
    await hm.stop()
