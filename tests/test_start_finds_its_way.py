"""A fault while starting is over when it is over (E13.13, E16.6; final check of 0.5.0: R3-P1-05,
R3-P2-01). A line that dropped for a second left HouseMind in the safe mode for good, with "the
disk" as the reason – and what it had learned of the day's rhythm was wiped. One part that could
not start took the whole house along. Each test fails on 0.5.0 as it was checked."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiohttp
import pytest

from housemind.brain import start_over
from housemind.brain.start_over import start_again, start_safely
from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.energy.manager import EnergyManager
from housemind.ha.fake import FakeHomeAssistant
from housemind.ha.websocket import HAConnectionError
from housemind.kept import Kept
from housemind.memory.database import Database
from housemind.runtime import HouseMind, Paths
from housemind.safety.emergency import Emergency
from housemind.server import web

ROOT = Path(__file__).resolve().parents[1]
EVENING = datetime(2026, 12, 21, 19, 0, tzinfo=UTC)
SMOKE = "binary_sensor.kitchen_smoke"
LAMP = "light.kitchen"


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tests do not wait between two tries, and no round runs by itself."""
    monkeypatch.setattr(start_over, "RETRY_S", (0.0,) * 5, raising=False)
    start = HouseMind.start

    async def quietly(self: HouseMind, autorun: bool = True) -> None:
        await start(self, autorun=False)

    monkeypatch.setattr(HouseMind, "start", quietly)


class House:
    def __init__(self, data: Path) -> None:
        self.clock = SimulatedClock(EVENING)
        self.ha: FakeHomeAssistant = load_demo_house("family_home", self.clock, "nl").ha
        self.ha.notify_services.add("persistent_notification")
        self.data = data

    def hm(self) -> HouseMind:
        return HouseMind(self.clock, self.ha, Paths([ROOT / "knowledge"], self.data), set())

    async def start(self) -> HouseMind:
        return await start_safely(self.hm(), lambda: self.ha)

    def drops(self, what: str, times: int, error: Callable[[], BaseException]) -> None:
        real, left = getattr(self.ha, what), [times]

        async def call(*args: Any, **kwargs: Any) -> Any:
            if left[0] > 0:
                left[0] -= 1
                raise error()
            return await real(*args, **kwargs)

        setattr(self.ha, what, call)

    def told(self) -> list[str]:
        return [
            n[2] for n in self.ha.notifications if n[1] == "HouseMind staat in de veilige stand"
        ]


async def guards(hm: HouseMind) -> None:
    await hm.ha.simulate(LAMP, "off")  # type: ignore[attr-defined]
    await hm.ha.simulate(SMOKE, "on")  # type: ignore[attr-defined]
    await hm.settled()
    assert hm.status.emergency is Emergency.SMOKE
    assert hm.ha.states[LAMP].state == "on"  # type: ignore[attr-defined]


# -- a line that drops --------------------------------------------------------------------------


@pytest.mark.parametrize("what", ["load_model", "get_states", "users"])
@pytest.mark.parametrize(
    "error",
    [
        lambda: ConnectionResetError("Cannot write to closing transport"),
        lambda: HAConnectionError("not connected"),
        lambda: TimeoutError(),
        lambda: aiohttp.ClientConnectionError("gone"),
    ],
)
async def test_a_line_that_drops_while_starting(
    tmp_path: Path, what: str, error: Callable[[], BaseException]
) -> None:
    """It is tried again, and HouseMind is there as always – without a word to anybody."""
    house = House(tmp_path)
    house.drops(what, 2, error)
    hm = await house.start()
    assert hm.safe_mode is None and hm.activated
    assert house.told() == []
    await hm.stop()


async def test_what_it_learned_is_still_there(tmp_path: Path) -> None:
    """A start that did not succeed writes nothing: not the rhythm, not what people chose."""
    db = Database(tmp_path / "housemind.db")
    await db.open()
    rhythm = {"seen": {"2026-12-20": "06:45"}, "asleep_from": "23:10"}
    chosen = {
        "climate.bedroom": {
            "until": "2026-12-21T22:00:00+00:00",
            "at": "2026-12-21T18:30:00+00:00",
            "left": False,
            "come_in": False,
        }
    }
    await db.set_setting("rhythm", rhythm)
    await db.set_setting("hands", chosen)
    await db.close()
    house = House(tmp_path)
    house.drops("get_states", 99, lambda: ConnectionResetError("gone"))
    hm = house.hm()
    with pytest.raises(ConnectionResetError):
        await hm.start()
    await hm.stop()
    await db.open()
    assert await db.get_setting("rhythm") == rhythm
    assert await db.get_setting("hands") == chosen
    await db.close()


async def test_home_assistant_stays_away_long(tmp_path: Path) -> None:
    """However often it fails, HouseMind keeps trying and never gives up."""
    house = House(tmp_path)
    house.drops("get_states", 13, lambda: HAConnectionError("not connected"))
    hm = await house.start()
    assert hm.safe_mode in (None, "connection")
    if hm.safe_mode is not None:
        await house.clock.advance(120)
        await hm.tick()
        assert hm.restart_requested.is_set()
        hm = await start_again(hm, lambda: house.ha)
    assert hm.safe_mode is None
    await hm.stop()


async def test_one_question_that_never_gets_an_answer(tmp_path: Path) -> None:
    """Home Assistant is there, but one part of HouseMind cannot reach what it needs: after a
    few tries the rest starts without it."""
    house = House(tmp_path)

    async def silent(*args: Any, **kwargs: Any) -> None:
        raise TimeoutError

    real = EnergyManager.start
    EnergyManager.start = silent  # type: ignore[method-assign]
    try:
        hm = await house.start()
    finally:
        EnergyManager.start = real  # type: ignore[method-assign]
    assert hm.safe_mode is None and hm.energy is None
    await hm.stop()


# -- the safe mode ends by itself ---------------------------------------------------------------


async def _fault(monkeypatch: pytest.MonkeyPatch, there: list[bool]) -> None:
    real = HouseMind._load_days

    async def days(self: HouseMind) -> None:
        if there[0] and self.start_safe is None:
            raise RuntimeError("something nobody thought of")
        await real(self)

    monkeypatch.setattr(HouseMind, "_load_days", days)


async def _until_it_tries(house: House, hm: HouseMind) -> None:
    for _ in range(300):
        if hm.restart_requested.is_set():
            return
        await house.clock.advance(60)
        await hm.tick()
    raise AssertionError("it does not try again")


async def test_the_safe_mode_tries_again_by_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    there = [True]
    await _fault(monkeypatch, there)
    house = House(tmp_path)
    hm = await house.start()
    assert hm.safe_mode == "start" and len(house.told()) == 1
    waits = []
    for _ in range(3):  # it still fails: safe again, and the phones stay quiet
        began = house.clock.now()
        await _until_it_tries(house, hm)
        waits.append((house.clock.now() - began).total_seconds())
        hm = await start_again(hm, lambda: house.ha)
        assert hm.safe_mode == "start"
    assert waits == sorted(waits) and waits[0] <= 600 and waits[-1] > waits[0]
    assert len(house.told()) == 1
    await guards(hm)
    # Not in the middle of an emergency: then the lamps would lose their guard.
    await house.clock.advance(7200)
    await hm.tick()
    assert not hm.restart_requested.is_set()
    await house.ha.simulate(SMOKE, "off")
    await hm.settled()
    there[0] = False
    await _until_it_tries(house, hm)
    hm = await start_again(hm, lambda: house.ha)
    assert hm.safe_mode is None and hm.activated
    over = hm.languages.text("nl", "safe.over")
    assert [n for n in house.ha.notifications if n[2] == over], "it says that it is over"
    await hm.stop()


async def test_from_the_safe_mode_it_tries_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While it tries, nobody has an eye on smoke. So it does not wait and try six times over,
    as at a first start: once, and the guard is back."""
    waited: list[float] = []
    real_sleep = start_over.asyncio.sleep

    async def sleep(seconds: float, *more: Any) -> None:
        waited.append(seconds)
        await real_sleep(0)

    await _fault(monkeypatch, [True])
    house = House(tmp_path)
    hm = await house.start()
    assert hm.safe_mode == "start"
    monkeypatch.setattr(start_over, "RETRY_S", (1.0, 2.0, 5.0, 10.0, 20.0))
    monkeypatch.setattr(HouseMind, "_load_days", _never_an_answer)
    monkeypatch.setattr(start_over.asyncio, "sleep", sleep)
    hm = await start_again(hm, lambda: house.ha)
    assert hm.safe_mode is not None
    assert sum(waited) < 1, waited
    await guards(hm)
    await hm.stop()


async def _never_an_answer(self: HouseMind) -> None:
    if self.start_safe is None:
        raise TimeoutError


async def test_a_try_from_the_safe_mode_that_hangs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A question that never gets an answer: the guard comes back after a while all the same."""
    await _fault(monkeypatch, [True])
    house = House(tmp_path)
    hm = await house.start()

    async def hangs(self: HouseMind) -> None:
        if self.start_safe is None:
            await asyncio.Event().wait()

    monkeypatch.setattr(HouseMind, "_load_days", hangs)
    monkeypatch.setattr(start_over, "SAFE_TRY_S", 3.0, raising=False)
    hm = await asyncio.wait_for(start_again(hm, lambda: house.ha), 40)
    assert hm.safe_mode is not None
    await guards(hm)
    await hm.stop()


async def test_a_stop_that_goes_wrong_is_no_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The old one does not close as it should: the new one starts all the same."""
    house = House(tmp_path)
    hm = await house.start()

    async def broken() -> None:
        raise RuntimeError("the line did not close")

    monkeypatch.setattr(house.ha, "close", broken)
    hm = await start_again(hm, lambda: house.ha)
    assert hm.safe_mode is None and hm.started
    await guards(hm)


async def test_a_memory_that_needs_someone_is_not_tried_again(tmp_path: Path) -> None:
    """A damaged file gets no better by trying: it stays as it is until someone does
    something."""
    (tmp_path / "housemind.db").write_bytes(b"not a database at all, " * 100)
    house = House(tmp_path)
    hm = await house.start()
    assert hm.safe_mode == "damaged"
    for _ in range(30):
        await house.clock.advance(3600)
        await hm.tick()
    assert not hm.restart_requested.is_set()
    await hm.stop()


async def test_the_watchdog_hears_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Home Assistant's look at how HouseMind is says "safe", not that all is well – and it is
    no reason to start it again and again."""
    await _fault(monkeypatch, [True])
    house = House(tmp_path)
    hm = await house.start()
    request: Any = type("Request", (), {"app": {web.APP_KEY: hm}})()
    said = await web.health(request)
    assert said.status == 200 and said.text == '{"status": "safe"}'  # nothing of the house in it
    await hm.stop()


def test_every_reason_has_its_own_words() -> None:
    from housemind.i18n.catalog import load_languages

    languages = load_languages([ROOT / "knowledge" / "languages"])
    for lang in ("nl", "en", "de", "fr"):
        for key in ("connection", "over"):
            said = languages.text(lang, f"safe.{key}")
            assert said != f"safe.{key}"
            assert "schijf" not in said and "disk" not in said and "Platte" not in said


# -- one part that cannot start -------------------------------------------------------------------

PARTS = ("energy", "speech", "water", "scenes", "link", "daylight", "history")


def _break(monkeypatch: pytest.MonkeyPatch, part: str) -> None:
    async def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError(f"no {part}")

    def broken_now(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError(f"no {part}")

    if part == "energy":
        monkeypatch.setattr(EnergyManager, "start", broken)
    elif part == "speech":
        monkeypatch.setattr("housemind.starting.speakers", broken_now)
    elif part == "water":
        monkeypatch.setattr("housemind.starting.meters", broken_now)
    elif part == "scenes":
        monkeypatch.setattr(HouseMind, "_load_scenes", broken)
    elif part == "link":
        monkeypatch.setattr(HouseMind, "_update_integration", broken)
    elif part == "daylight":
        monkeypatch.setattr(HouseMind, "_daylight_start", broken)
    elif part == "history":
        monkeypatch.setattr("housemind.brain.history.load", broken)


@pytest.mark.parametrize("part", PARTS)
async def test_one_part_that_cannot_start_costs_only_that_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, part: str
) -> None:
    """The light, the heating and the guard go on; an administrator hears which part is not
    there, and the message goes once it is."""
    with monkeypatch.context() as broken:
        _break(broken, part)
        house = House(tmp_path)
        hm = await house.start()
        assert hm.safe_mode is None and hm.activated, part
        topic = f"left_out:part:{part}"
        assert topic in hm._raised
        row = await hm.db.fetchone("SELECT text_key FROM notifications WHERE topic = ?", (topic,))
        assert row is not None and row["text_key"] == f"notify.left_out.part_{part}"
        for lang in ("nl", "en", "de", "fr"):
            said = hm.languages.text(lang, f"notify.left_out.part_{part}")
            assert not said.startswith("notify.")
        for _ in range(20):  # and the rounds go on without it
            await house.clock.advance(60)
            await hm.tick()
        await hm.talk("doe het licht in de keuken aan", "nl", 3, "demo-user-1")
        assert house.ha.states[LAMP].state == "on"
        await guards(hm)
        await hm.stop()
    hm = await house.start()
    assert topic not in hm._raised
    await hm.stop()


async def test_the_safe_mode_starts_whatever_is_wrong(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guard on smoke and water does not hang on any other part."""

    async def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("wrong")

    def broken_now(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("wrong")

    for part in PARTS:
        _break(monkeypatch, part)
    for name in (
        "_load_days", "_load_house_settings", "_apply_label_roles", "_load_knowledge",
        "_sync_automations", "_refresh_labels", "_self_check", "_test_start", "_load_heat_cool",
        "_load_room_temps", "_read_z2m_groups", "_load_habit_words",
    ):  # fmt: skip
        monkeypatch.setattr(HouseMind, name, broken)
    for name in ("restore_house_mode", "restore_hands", "restore_curtains", "restore_lamps"):
        monkeypatch.setattr(Kept, name, broken)
    for name in ("_sort_temperatures", "_sort_openings", "_index_groups"):
        monkeypatch.setattr(HouseMind, name, broken_now)
    house = House(tmp_path)
    hm = await house.start()
    assert hm.safe_mode == "start"
    await guards(hm)
    await house.clock.advance(60)
    await hm.tick()
    await hm.stop()


async def test_a_price_whose_unit_is_a_number(tmp_path: Path) -> None:
    """The one odd value it was found with, also where the entrance does not read it as text."""
    from dataclasses import replace

    house = House(tmp_path)
    for entity_id, state in list(house.ha.states.items()):
        if entity_id.startswith("sensor."):
            odd = {**state.attributes, "unit_of_measurement": 5}
            house.ha.states[entity_id] = replace(state, attributes=odd)
    hm = await house.start()
    assert hm.safe_mode is None
    await guards(hm)
    await hm.stop()
