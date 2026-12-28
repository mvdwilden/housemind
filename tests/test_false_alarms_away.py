"""Two messages that were wrong after everyone left (28-12-2026): water people used before they
went out taken for a leak (E9.30), and a door inside the house reported as left open (E9.32)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from housemind.brain.briefing import findings
from housemind.brain.water import WaterWatch
from housemind.core.clock import SimulatedClock
from housemind.core.model import State
from housemind.runtime import HouseMind
from housemind.world.house_mode import HouseMode
from tests.own_house import Thing, at, begin, make
from tests.test_water import start

TZ = ZoneInfo("Europe/Amsterdam")
PARAMS = {"sleep_hours": 2, "away_minutes": 30, "home_hours": 6}
METER = "sensor.water"


class Meter:
    """A water meter and the house around it, a look every half minute."""

    def __init__(self, at_: datetime) -> None:
        self.now, self.total = at_, 1000.0
        self.watch = WaterWatch([METER])

    def run(self, mode: str, seconds: int, litres: float = 0.0, each: int = 0) -> datetime | None:
        """``litres`` once at the start, or every ``each`` seconds; when it looked like a leak."""
        found = None
        for second in range(0, seconds, 30):
            if litres and (second % each == 0 if each else second == 0):
                self.total += litres
            state = State(METER, f"{self.total}", {"unit_of_measurement": "L"}, self.now)
            self.watch.update({METER: state}, self.now, "2026-12-28", mode)
            if found is None and self.watch.suspect(PARAMS) is not None:
                found = self.now
            self.now += timedelta(seconds=30)
        return found


def test_water_from_before_they_left_is_no_leak() -> None:
    """As it went that afternoon: the tap at 15:30, one litre at 15:45, gone at 15:48. Ten
    minutes later the house was empty, and at once there was a leak that was none."""
    meter = Meter(datetime(2026, 12, 28, 15, 0, tzinfo=UTC))
    meter.run("home", 30 * 60)
    meter.run("home", 3 * 60, 1.5, each=30)
    meter.run("home", 12 * 60)
    meter.run("home", 14 * 60, 1.0)
    assert meter.run("away", 4 * 3600) is None


@pytest.mark.parametrize(
    ("mode", "after"), [("away", timedelta(minutes=30)), ("sleep", timedelta(hours=2))]
)
def test_a_tap_left_running_is_told_all_the_same(mode: str, after: timedelta) -> None:
    """It counts from the moment the house is empty or asleep, wherever in the quarter that is."""
    for minutes in (3, 11, 14):
        meter = Meter(datetime(2026, 12, 28, 15, 0, tzinfo=UTC))
        meter.run("home", (30 + minutes) * 60, 0.5, each=60)
        began = meter.now
        found = meter.run(mode, 4 * 3600, 0.5, each=60)
        assert found is not None
        assert after <= found - began <= after + timedelta(minutes=2)
        assert meter.watch.suspect(PARAMS) is not None


def test_on_vacation_is_the_same_empty_house() -> None:
    meter = Meter(datetime(2026, 12, 28, 15, 0, tzinfo=UTC))
    assert meter.run("away", 16 * 60, 0.5, each=60) is None
    assert meter.run("vacation", 16 * 60, 0.5, each=60) is not None


def test_six_hours_count_through_every_mode() -> None:
    """A tap that never stops is told after six hours, however often the mode changed."""
    meter = Meter(datetime(2026, 12, 28, 15, 0, tzinfo=UTC))
    found = None
    for turn in range(40):
        mode = "guests" if turn % 2 else "away"
        found = found or meter.run(mode, 10 * 60, 0.5, each=60)
    assert found is not None
    gone = found - datetime(2026, 12, 28, 15, 0, tzinfo=UTC)
    assert timedelta(hours=5, minutes=55) <= gone <= timedelta(hours=6, minutes=15)


async def _run(
    hm: HouseMind, clock: SimulatedClock, ha: Any, minutes: int, litres: float
) -> HouseMode:
    """So many minutes with ``litres`` every five of them; the mode is the house's own."""
    for _ in range(minutes // 5):
        value = float(ha.states["sensor.water_meter"].state) + litres / 1000
        await ha.simulate("sensor.water_meter", f"{value:.4f}")
        for _ in range(5):
            await clock.advance(60)
            await hm.tick()
    assert hm.world is not None
    return hm.world.modes.mode


async def _all(ha: Any, where: str) -> None:
    for person in [e for e in ha.states if e.startswith("person.")]:
        await ha.simulate(person, where)


async def test_leaving_after_a_shower_tells_no_leak(tmp_path: Path) -> None:
    """The whole house: water until they leave, and then none. A tap left running is told."""
    hm, clock, ha = await start(datetime(2026, 10, 19, 15, 0, tzinfo=TZ), tmp_path)
    await _run(hm, clock, ha, 45, 20)
    await _all(ha, "not_home")
    assert await _run(hm, clock, ha, 5, 20) is not HouseMode.AWAY
    assert await _run(hm, clock, ha, 60, 0) is HouseMode.AWAY
    assert "water_running" not in hm._raised
    await _all(ha, "home")
    assert await _run(hm, clock, ha, 40, 20) is HouseMode.HOME
    await _all(ha, "not_home")
    assert await _run(hm, clock, ha, 35, 20) is HouseMode.AWAY
    assert "water_running" not in hm._raised
    await _run(hm, clock, ha, 10, 20)
    assert "water_running" in hm._raised
    await hm.stop()


async def test_the_message_stays_while_the_water_runs(tmp_path: Path) -> None:
    """Told while the house slept: waking up must not take it away."""
    hm, clock, ha = await start(datetime(2026, 10, 19, 3, 0, tzinfo=TZ), tmp_path)
    await ha.simulate("valve.water_main", "closed")  # no tap to ask about: only the message
    assert hm.world is not None
    hm.world.modes.mode = HouseMode.SLEEP
    assert await _run(hm, clock, ha, 200, 0.6) is HouseMode.SLEEP
    assert "water_running" in hm._raised
    await ha.simulate("binary_sensor.hall_motion", "on")
    assert await _run(hm, clock, ha, 30, 0.6) is HouseMode.HOME
    assert "water_running" in hm._raised
    await _run(hm, clock, ha, 40, 0)
    assert "water_running" not in hm._raised  # nothing ran for a whole quarter: solved
    await hm.stop()


# -- a door inside the house (E9.32) ------------------------------------------------------------

ROOMS = {"w": "WC", "l": "Woonkamer", "h": "Hal beneden", "g": "Garage", "s": "Slaapkamer"}
CONTACTS: list[Thing] = [
    ("binary_sensor.wc", "w", "WC - Deursensor", "off", "door", None),
    ("binary_sensor.bedroom", "s", "Slaapkamerdeur", "off", "door", None),
    ("binary_sensor.bedroom_window", "s", "Raam slaapkamer", "off", "door", None),
    ("binary_sensor.living", "l", "Woonkamer - Deursensor", "off", "door", None),  # nobody knows
    ("binary_sensor.front", "h", "Voordeur - Deursensor", "off", "door", None),
    ("binary_sensor.garage", "g", "Garage - Deursensor", "off", "garage_door", None),
]
INSIDE = {"binary_sensor.wc", "binary_sensor.bedroom"}
OUT = {e for e, *_ in CONTACTS} - INSIDE


async def _house(tmp_path: Path) -> tuple[HouseMind, SimulatedClock, Any]:
    clock = SimulatedClock(at(10, 12))
    ha = make(clock, ROOMS, CONTACTS)
    return await begin(ha, clock, tmp_path), clock, ha


async def _empty(hm: HouseMind) -> set[str]:
    assert hm.world is not None
    hm.world.modes.mode = HouseMode.AWAY
    await hm._security_checks(hm.world.look(hm.clock.now()))
    return {
        t.removeprefix("open_when_away:") for t in hm._raised if t.startswith("open_when_away:")
    }


async def test_only_what_leads_outside_is_reported(tmp_path: Path) -> None:
    hm, _, ha = await _house(tmp_path)
    assert hm.openings == INSIDE | OUT
    for entity_id in INSIDE | OUT:
        await ha.simulate(entity_id, "on")
    assert await _empty(hm) == OUT
    assert hm.world is not None
    names = {
        name
        for kind, name in findings(hm.model, hm.world.states, {}, set(), hm.openings_out)
        if kind == "open"
    }
    assert not names & {"WC - Deursensor", "Slaapkamerdeur"}
    assert {"Raam slaapkamer", "Voordeur - Deursensor"} <= names
    await hm.stop()


async def test_a_message_about_a_door_inside_goes_away(tmp_path: Path) -> None:
    """An administrator says the door only leads to another room: the message about it goes."""
    hm, _, ha = await _house(tmp_path)
    await ha.simulate("binary_sensor.living", "on")
    assert await _empty(hm) == {"binary_sensor.living"}
    hm.doors_inside = hm.doors_inside | {"binary_sensor.living"}
    assert await _empty(hm) == set()
    await hm.stop()
