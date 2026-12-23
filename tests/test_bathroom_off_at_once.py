"""The whole bathroom goes off as it is set (E5.33, E3.37, design 157; the administrator,
23-12-2026: "Controleer waar de badkamer niet meteen uitgaat, zoals het ingesteld is bij standen
voor de badkamerverlichting"). Not made for that one house: the demo house, any bathroom.

In a real house every lamp of the bathroom was set to go off at once. Two things kept it lit. The
lamp behind the wall switch had no Standen, so it waited the minute the room had taught – and a
room with a lamp on is lit, so whoever came back stood in the light of that one lamp. And after a
shower the air kept someone there: the presence sensor had seen the person all through the shower
and saw nobody at 08:09, but the humidity fell two points only at 08:27. Each test fails without
the change, except where its docstring says what it keeps."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, Source, State
from housemind.demo.houses import load_demo_house
from housemind.ha.fake import FakeHomeAssistant
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind, Paths
from housemind.server import views
from housemind.world.house_mode import HouseMode
from housemind.world.shower import BLIND, SEES, ShowerWatch

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("Europe/Amsterdam")
PRESENCE = "binary_sensor.bathroom_presence"  # it sees who stands still too
HUMIDITY = "sensor.bathroom_humidity"
CEILING = "light.bathroom"
MIRROR = "switch.bathroom_mirror"  # a switch behind the wall switch: it powers a lamp
# The humidity of a real bathroom during a morning shower: someone in it from 07:55 until 08:09:18.
SHOWER = [
    ("07:02:10", 52.5), ("08:02:10", 53.5), ("08:07:29", 54.6), ("08:07:49", 56.1),
    ("08:07:59", 57.3), ("08:09:00", 56.3), ("08:27:32", 55.3),
]  # fmt: skip


async def _wait(hm: HouseMind, clock: SimulatedClock, seconds: float) -> None:
    """Exactly this long, with a round every ten seconds and one at the end."""
    left = seconds
    while left > 0:
        step = min(10.0, left)
        await clock.advance(step)
        await hm.tick()
        left -= step


async def _house(
    tmp_path: Path, at: datetime, *, new: bool = True, house: Any = None
) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    clock = SimulatedClock(at.astimezone(UTC))
    ha = house or load_demo_house("family_home", clock, "nl").ha
    ha.clock = clock
    if new:
        for entity_id, name, cls, state in (
            (PRESENCE, "Badkamer aanwezigheid", "occupancy", "off"),
            (MIRROR, "Badkamer spiegel", None, "off"),
        ):
            await ha.add_entity(
                Entity(entity_id, f"reg-{entity_id}", name, area_id="bathroom", device_class=cls),
                State(entity_id, state, {"friendly_name": name}, clock.now()),
            )
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set())
    await hm.start(autorun=False)
    assert hm.gate is not None and hm.skills is not None and hm.learning is not None
    assert hm.world is not None
    hm.activated, hm.gate.state.inactive = True, False
    hm.gate.state.roles[MIRROR] = "light"  # it powers a lamp: a label, a Klopt …
    hm.skills.forget()
    await hm._refresh_model()
    hm.gate.state.roles[MIRROR] = "light"
    for skill in ("light_on_entry", "light_off_leave", "night_light"):
        hm.learning.steps[(skill, "bathroom")] = Step.AUTONOMOUS
    hm.learning.lights_used["bathroom"] = {CEILING, MIRROR}
    hm.world.modes.mode = HouseMode.HOME
    return hm, clock, ha


def _line(hm: HouseMind, entity_id: str) -> str:
    row = {r["id"]: r for r in views.devices(hm, "nl")}[entity_id]
    return str(row["levels"]["offWait"]["line"])


def _on(ha: FakeHomeAssistant) -> set[str]:
    return {e for e in (CEILING, MIRROR) if ha.states[e].state == "on"}


async def _in(hm: HouseMind, clock: SimulatedClock, ha: FakeHomeAssistant) -> None:
    await ha.simulate(PRESENCE, "on")
    await _wait(hm, clock, 30)


async def _gone(
    hm: HouseMind, clock: SimulatedClock, ha: FakeHomeAssistant, seconds: float = 1
) -> None:
    await ha.simulate(PRESENCE, "off")
    await _wait(hm, clock, seconds)


EVENING = datetime(2026, 12, 23, 21, 0, tzinfo=TZ)


async def test_the_lamp_behind_a_switch_goes_off_with_the_other_lamps(tmp_path: Path) -> None:
    """Every lamp of the bathroom on "at once": the lamp behind the switch too, the moment
    nobody is there – and its row says why. It stayed on for the minute the room had taught."""
    hm, clock, ha = await _house(tmp_path, EVENING)
    assert await hm.off_wait_save(CEILING, 0)
    await _in(hm, clock, ha)
    assert _on(ha) == {CEILING, MIRROR}
    await _gone(hm, clock, ha)
    assert _on(ha) == set()
    assert _line(hm, MIRROR) == "Meteen uit als er niemand meer is · zoals de andere lampen hier"
    await hm.stop()


async def test_who_comes_back_after_a_minute_gets_all_the_light(tmp_path: Path) -> None:
    """Back within the minute the switch still burned: the room counted as lit, and the ceiling
    lamp stayed off for as long as someone was there."""
    hm, clock, ha = await _house(tmp_path, EVENING)
    assert await hm.off_wait_save(CEILING, 0)
    await _in(hm, clock, ha)
    await _gone(hm, clock, ha, 40)
    await _in(hm, clock, ha)
    assert _on(ha) == {CEILING, MIRROR}
    await hm.stop()


async def test_a_lamp_behind_a_switch_has_minutes_of_its_own(tmp_path: Path) -> None:
    """The Standen window is there for it too: five minutes, whatever the other lamps do. It
    could not be set at all."""
    hm, clock, ha = await _house(tmp_path, EVENING)
    assert await hm.off_wait_save(CEILING, 0)
    row = {r["id"]: r for r in views.devices(hm, "nl")}[MIRROR]
    assert row["levels"]["can"] == "onoff" and row["levels"]["edit"]
    assert await hm.off_wait_save(MIRROR, 5)
    assert _line(hm, MIRROR) == "Uit na 5 min zonder beweging · jouw keuze"
    await _in(hm, clock, ha)
    await _gone(hm, clock, ha)
    assert _on(ha) == {MIRROR}
    await _wait(hm, clock, 4 * 60)
    assert _on(ha) == {MIRROR}
    await _wait(hm, clock, 70)
    assert _on(ha) == set()
    await hm.stop()


async def test_where_a_lamp_is_not_set_the_switch_keeps_the_learned_wait(tmp_path: Path) -> None:
    """Nobody set the lamps of the room: the lamp behind the switch waits as the room taught, as
    before; and with its Standen switched off it does so too, whatever the others do."""
    hm, clock, ha = await _house(tmp_path, EVENING)
    assert hm.learning is not None
    hm.learning.seed_hold("bathroom", 4.0, clock.now())
    assert _line(hm, MIRROR) == "Uit na 4 min zonder beweging · geleerd"
    assert await hm.off_wait_save(CEILING, 0)
    assert await hm.levels_use(MIRROR, False)
    assert _line(hm, MIRROR) == "Uit na 4 min zonder beweging · geleerd"
    await _in(hm, clock, ha)
    await _gone(hm, clock, ha, 60)
    assert _on(ha) == {MIRROR}
    await hm.stop()


async def test_a_lamp_behind_a_switch_can_stay_on(tmp_path: Path) -> None:
    """Altijd aan for the lamp behind a switch: HouseMind never puts it out, and puts it back on
    after someone switched it off."""
    hm, clock, ha = await _house(tmp_path, EVENING)
    assert await hm.levels_save(MIRROR, {"pct": [15, 35, 60, 100], "colour": [{"rhythm": True}] * 4,
                                         "dim": "keep", "keep": "on", "keep_stand": 3})  # fmt: skip
    await _wait(hm, clock, 60)
    assert ha.states[MIRROR].state == "on"
    await _in(hm, clock, ha)
    await _gone(hm, clock, ha, 20 * 60)
    assert _on(ha) == {MIRROR}
    await ha.simulate(MIRROR, "off", by=Source.PHYSICAL)
    await _wait(hm, clock, 40 * 60)
    assert ha.states[MIRROR].state == "on"
    await hm.stop()


async def test_a_switch_for_something_else_has_no_standen(tmp_path: Path) -> None:
    """Keeps it to lamps: a switch HouseMind does not know as a lamp, or only thinks so of, has
    no Standen, and none can be saved for it."""
    hm, _clock, _ha = await _house(tmp_path, EVENING)
    assert hm.gate is not None
    del hm.gate.state.roles[MIRROR]
    assert "levels" not in {r["id"]: r for r in views.devices(hm, "nl")}[MIRROR]
    assert not await hm.off_wait_save(MIRROR, 0)
    hm.gate.state.roles[MIRROR] = "light"
    hm.gate.state.from_ai = {MIRROR}
    assert not hm.is_lamp(MIRROR)
    hm.gate.state.from_ai = set()
    assert hm.is_lamp(MIRROR)
    await hm.stop()


# -- after a shower ---------------------------------------------------------------------------


def _at(day: int, hhmmss: str) -> datetime:
    return datetime.fromisoformat(f"2026-12-{day}T{hhmmss}").replace(tzinfo=TZ)


async def _until(hm: HouseMind, clock: SimulatedClock, moment: datetime) -> None:
    left = (moment - clock.now()).total_seconds()
    if left > 0:
        await _wait(hm, clock, left)


async def _shower(
    hm: HouseMind,
    clock: SimulatedClock,
    ha: FakeHomeAssistant,
    day: int,
    seen: list[tuple[str, str]],
) -> datetime:
    """The real morning: the humidity as it was, and what the presence sensor said. Returns when
    the bathroom was dark, or the end."""
    events = [(_at(day, t), HUMIDITY, str(v)) for t, v in SHOWER]
    events += [(_at(day, t), PRESENCE, state) for t, state in seen]
    dark: datetime | None = None
    left = _at(day, seen[-1][0])
    for moment, entity_id, state in sorted(events):
        while clock.now() < moment:
            step = min(5.0, (moment - clock.now()).total_seconds())
            await _wait(hm, clock, step)
            if dark is None and clock.now() > left and not _on(ha):
                dark = clock.now()
        await ha.simulate(entity_id, state)
        await _wait(hm, clock, 0.5)
        if dark is None and clock.now() > left and not _on(ha):
            dark = clock.now()
    return dark or clock.now()


async def test_after_a_shower_the_light_goes_off_when_they_leave(tmp_path: Path) -> None:
    """The real morning, twice. The first shower HouseMind sees with this sensor: off two to
    three minutes after they left, not eighteen. It saw that the sensor sees someone under the
    shower: the next morning off at once. Kept over a restart, and Brein says it."""
    hm, clock, ha = await _house(tmp_path, _at(21, "07:00:00"))
    assert hm.world is not None
    for lamp in (CEILING, MIRROR):
        assert await hm.off_wait_save(lamp, 0)
    seen = [("07:55:38", "on"), ("08:09:18", "off")]
    dark = await _shower(hm, clock, ha, 21, seen)
    assert dark <= _at(21, "08:12:00"), dark
    assert hm.world.occupancy.showers.sight == {"bathroom": SEES}
    await _wait(hm, clock, 60)
    await hm.stop()
    hm, clock, ha = await _house(tmp_path, _at(22, "07:00:00"), new=False, house=ha)
    assert hm.world is not None
    assert hm.world.occupancy.showers.sight == {"bathroom": SEES}
    dark = await _shower(hm, clock, ha, 22, seen)
    assert dark <= _at(22, "08:09:20"), dark
    await hm.stop()


async def test_behind_a_curtain_the_light_stays_on(tmp_path: Path) -> None:
    """Keeps what E3.37 is for: a sensor that loses someone behind the curtain. The humidity
    climbs on while it sees nobody, and there they are again: this sensor does not see a shower,
    so the light stays on, that time and the next, also on "at once"."""
    hm, clock, ha = await _house(tmp_path, _at(21, "07:30:00"))
    assert hm.world is not None
    for lamp in (CEILING, MIRROR):
        assert await hm.off_wait_save(lamp, 0)
    for day in (21, 22):
        await _until(hm, clock, _at(day, "07:58:00"))
        await _in(hm, clock, ha)
        for value in (53, 55, 58):  # the water runs, someone still in sight
            await ha.simulate(HUMIDITY, str(value))
            await _wait(hm, clock, 40)
        await ha.simulate(PRESENCE, "off")  # behind the curtain
        for value in (60, 61, 60, 62, 64, 63, 63, 65):  # jumping down on the way, as it does
            await _wait(hm, clock, 60)
            assert _on(ha), (day, value)
            await ha.simulate(HUMIDITY, str(value))
        await _in(hm, clock, ha)  # out of the shower, in sight again
        assert hm.world.occupancy.showers.sight == {"bathroom": BLIND}
        await ha.simulate(HUMIDITY, "62")
        await _wait(hm, clock, 6 * 60)
        await _gone(hm, clock, ha)
        await ha.simulate(HUMIDITY, "52")
        await _wait(hm, clock, 60)
        assert _on(ha) == set()
    await hm.stop()


async def test_three_good_showers_make_up_for_one_lost(tmp_path: Path) -> None:
    """Someone shut the curtain once: from then on the air decides, until three showers in a row
    the sensor saw through. Settings that make no sense are nothing."""
    watch = ShowerWatch(sight={"bathroom": BLIND})
    watch.index({HUMIDITY: "bathroom"})
    for day in (21, 22, 23):
        assert not watch.sees("bathroom")
        for t, value in SHOWER:
            watch.see(HUMIDITY, str(value), _at(day, t), True)
            watch.look("bathroom", t < "08:09:18", _at(day, t))
        assert not watch.showering("bathroom", _at(day, "08:40:00"))
    assert watch.sees("bathroom")


def test_the_air_that_dries_is_no_second_shower() -> None:
    """The humidity as it was on another morning: the water was off at 08:08:48, and the next
    reading – lower than in the shower, but far above that of before it – was a new shower at
    once. Drying is no shower; the water on again is."""
    readings = [
        ("03:32:16", 51.1), ("08:02:32", 52.1), ("08:03:12", 54.5), ("08:03:33", 57.9),
        ("08:03:48", 60.1), ("08:04:03", 57.9), ("08:05:09", 55.8), ("08:08:01", 55.1),
        ("08:09:50", 55.9), ("08:11:23", 54.5), ("08:12:00", 54.0),
    ]  # fmt: skip
    watch = ShowerWatch()
    watch.index({HUMIDITY: "bathroom"})
    now, i, on = _at(22, "08:02:00"), 0, []
    while now < _at(22, "08:13:00"):
        while i < len(readings) and _at(22, readings[i][0]) <= now:
            watch.see(HUMIDITY, str(readings[i][1]), _at(22, readings[i][0]), True)
            i += 1
        if watch.showering("bathroom", now):
            on.append(now)
        now += timedelta(seconds=10)
    assert on and on[-1] <= _at(22, "08:08:50"), on[-1]
    for t, value in (("08:14:00", 55.2), ("08:14:30", 56.4)):  # the water on again
        watch.see(HUMIDITY, str(value), _at(22, t), True)
    assert watch.showering("bathroom", _at(22, "08:14:31"))


def test_a_bathroom_that_dries_slowly_is_not_a_shower_for_long() -> None:
    """Without a presence sensor only the air says it. It fell a point and then stood still for
    eighteen minutes: ten minutes without climbing is long enough."""
    watch = ShowerWatch()
    watch.index({HUMIDITY: "bathroom"})
    for t, value in SHOWER[:-1]:
        watch.see(HUMIDITY, str(value), _at(23, t), True)
    assert watch.showering("bathroom", _at(23, "08:17:50"))
    assert not watch.showering("bathroom", _at(23, "08:18:10"))
