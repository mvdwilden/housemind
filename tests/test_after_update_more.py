"""More from 'Na de laatste update' (E14.10, E14.16, design 150), from the administrator's side.

Every update is followed – also an integration, an app or the firmware of a device –, the
automations and scripts that fail since show with their trace in Home Assistant, after the last
look one line says how it went, the updates before it stay in a short history, and before a new
version of Home Assistant the changes in its public release notes that touch this house show."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain import release_notes as rn
from housemind.brain.release_notes import Change
from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.ha.adapter import HAFailedRun
from housemind.ha.fake import FakeHomeAssistant
from housemind.runtime import HouseMind, Paths
from housemind.server.tidy_view import tidy_view

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 10, 27, 11, 0, tzinfo=UTC)
FIRMWARE = "update.hall_sensor_firmware"

# A part of a release post in the form Home Assistant writes them (made up for this test).
POST = """
## Integrations

Lots of new things.

## Backward-incompatible changes

Some changes may need you to act.

{% details "Garden pump" %}

The `garden_pump` integration no longer has the `speed` attribute.
Use the new speed sensor instead.

([@someone] - [#1234]) ([garden_pump docs])

{% enddetails %}

{% details "Groups react to their members" %}

A group is now assumed when one of its members is.

([@another] - [#5678]) ([group docs]) ([light docs])

{% enddetails %}

## All changes

Everything else.
"""


def test_the_release_notes_are_read_as_home_assistant_writes_them() -> None:
    assert rn.months_between("2026.10.3", "2026.12.1") == ["2026.11.0", "2026.12.0"]
    assert rn.months_between("2026.12.0", "2026.12.2") == []  # a patch in the same month
    assert rn.months_between("2026.11.2", "2027.1.0") == ["2026.12.0", "2027.1.0"]
    body = "https://www.home-assistant.io/blog/2026/11/04/release-202611/"
    post, source = rn.post_source(body) or ("", "")
    assert post == body
    assert source.endswith("/source/_posts/2026-11-04-release-202611.markdown")
    found = rn.changes(POST, "2026.11.0", post)
    assert [(c.title, c.domains, c.version) for c in found] == [
        ("Garden pump", ("garden_pump",), "2026.11"),
        ("Groups react to their members", ("group", "light"), "2026.11"),
    ]
    assert "speed sensor" in found[0].text and "@someone" not in found[0].text
    assert [c.title for c in rn.touching(found, {"light", "zwave_js"})] == [
        "Groups react to their members"
    ]
    assert rn.changes("## Integrations\n\nNothing breaks.", "2026.11.0", post) == []


async def _start(tmp_path: Path) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    clock = SimulatedClock(NOW)
    house = load_demo_house("extended", clock, "nl")
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path), set(house.pet_areas))
    await hm.start(autorun=False)
    await house.ha.simulate(
        FIRMWARE, "off", {"installed_version": "1.0", "title": "Hall sensor firmware"}
    )
    await clock.advance(16 * 60)
    await _look(hm)
    await clock.advance(3600)
    await hm.tidy_round()  # what works now: the state from before a next update
    return hm, clock, house.ha


async def _look(hm: HouseMind) -> None:
    hm._last_review = None
    await hm.tick()
    await hm.settled()  # the look runs beside the core


async def _until(hm: HouseMind, clock: SimulatedClock, minutes: int) -> None:
    for _ in range(minutes // 15):
        await clock.advance(15 * 60)
        await _look(hm)


async def test_a_firmware_update_is_followed_too(tmp_path: Path) -> None:
    """The firmware of a device is updated while Home Assistant runs on: HouseMind names it as
    Home Assistant does and looks again after 30 minutes."""
    hm, clock, ha = await _start(tmp_path)
    await ha.simulate(FIRMWARE, "off", {"installed_version": "1.1"})
    await _until(hm, clock, 105)  # the hourly round sees it, half an hour later the first look
    update = tidy_view(hm)["update"]
    assert update is not None
    assert update["things"] == [
        {
            "key": FIRMWARE,
            "part": None,
            "name": "Hall sensor firmware",
            "from": "1.0",
            "to": "1.1",
        }
    ]
    assert len(update["checks"]) == 1  # counted from the update, not from an old connection
    await hm.stop()


async def test_failing_automations_the_line_after_the_last_look_and_the_history(
    tmp_path: Path,
) -> None:
    """After an update of Home Assistant an automation fails: it shows with its trace in Home
    Assistant. After the last look one line in the Logboek says so, and with the next update
    this one goes to the history, with what went wrong then."""
    hm, clock, ha = await _start(tmp_path)
    await ha.add_automation("automation.evening_lights", "Avondlicht", {"id": "1700000000001"})
    await _until(hm, clock, 15)
    assert "automation.evening_lights" in hm.model.entities
    await ha.drop()
    await ha.come_back(version="2026.11.0")
    update_at = clock.now()
    ha.failed = [
        HAFailedRun("automation", "1700000000001", update_at - timedelta(hours=3), "old"),
        HAFailedRun("script", "evening_scene", update_at + timedelta(minutes=5), "Entity is gone"),
    ]
    await _until(hm, clock, 45)
    update = tidy_view(hm)["update"]
    assert update["done"] is None and len(update["checks"]) == 1
    assert [e["name"] for e in update["errors"]] == ["evening_scene"]  # not the one from before
    assert update["errors"][0]["open"] == "/config/script/trace/evening_scene"
    ha.failed.append(
        HAFailedRun("automation", "1700000000001", update_at + timedelta(hours=1), "Unknown action")
    )
    await _until(hm, clock, 24 * 60 + 15)
    update = tidy_view(hm)["update"]
    assert len(update["checks"]) == 4
    assert {e["name"] for e in update["errors"]} == {"Avondlicht", "evening_scene"}
    trace = next(e for e in update["errors"] if e["domain"] == "automation")
    assert trace["open"] == f"/config/automation/trace/{'1700000000001'}"
    assert update["done"] == "errors"
    rows = await hm.db.fetchall(
        "SELECT topic, text_key, concerns FROM notifications WHERE topic LIKE 'update_done:%'"
    )
    assert [(r["text_key"], r["concerns"]) for r in rows] == [
        ("notify.tidy.update_errors", "admins")
    ]
    assert tidy_view(hm)["history"] == []  # the last update is shown above, not twice
    # The next update: the one before goes in the history with what went wrong then.
    await ha.simulate(FIRMWARE, "off", {"installed_version": "1.1"})
    await _until(hm, clock, 60)
    history = tidy_view(hm)["history"]
    assert len(history) == 1
    assert history[0]["things"][0]["part"] == "core" and history[0]["errors"] == 2
    assert history[0]["looked"] == 4
    await hm.stop()


async def test_two_updates_close_together_are_one(tmp_path: Path) -> None:
    """Home Assistant and then a device's firmware within the day: one update, both named,
    measured against what worked before the first, looked at again from the second."""
    hm, clock, ha = await _start(tmp_path)
    await ha.drop()
    await ha.come_back(version="2026.11.0")
    await _until(hm, clock, 45)
    assert len(tidy_view(hm)["update"]["checks"]) == 1
    before = hm.tidy_update["before"] if hm.tidy_update else None
    await ha.simulate(FIRMWARE, "off", {"installed_version": "1.1"})
    await _until(hm, clock, 15)
    if hm.tidy_update is not None and FIRMWARE not in hm.tidy_update["to"]:
        await _until(hm, clock, 45)  # the hourly round sees it
    update = tidy_view(hm)["update"]
    assert [t["key"] for t in update["things"]] == ["core", FIRMWARE]
    record = hm.tidy_update
    assert record is not None and record["before"] == before  # what worked before the first
    assert record["at"] > record["since"]  # the looks start again from the second
    assert all(check >= record["at"] for check in record["checks"])
    assert update["since"] == record["since"]
    assert tidy_view(hm)["history"] == []
    await hm.stop()


@pytest.fixture
def notes(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """The public release notes, without the internet: what HouseMind asked for."""
    asked: list[list[str]] = []

    async def read(self: HouseMind, versions: list[str]) -> tuple[list[Change], list[str]]:
        asked.append(versions)
        domain = next(d for _, d in self.tidy_entry_names.values() if d)
        url = "https://www.home-assistant.io/blog/2026/11/04/release-202611/"
        return [
            Change("2026.11", "Something of this house", (domain,), "It changed.", url),
            Change("2026.12", "Something else", ("not_in_this_house",), "Not here.", url),
        ], ["2026.12.0"]

    monkeypatch.setattr(HouseMind, "_tidy_read_notes", read)
    return asked


async def test_before_an_update_what_touches_this_house(
    tmp_path: Path, notes: list[list[str]]
) -> None:
    hm, clock, ha = await _start(tmp_path)
    assert tidy_view(hm)["coming"] is None
    core = "update.home_assistant_core_update"
    waiting = {"installed_version": "2026.10.0", "latest_version": "2026.12.1"}
    await ha.simulate(core, "on", {**waiting, "title": "Home Assistant Core"})
    await hm.db.set_setting("knowledge_updates", False)  # fetching public knowledge is off
    await _until(hm, clock, 15)
    assert notes == [] and tidy_view(hm)["coming"] is None
    await hm.db.set_setting("knowledge_updates", True)
    await _until(hm, clock, 15)
    assert notes == [["2026.11.0", "2026.12.0"]]
    view = tidy_view(hm)
    coming = view["coming"]
    assert coming["from"] == "2026.10.0" and coming["to"] == "2026.12.1"
    assert [c["title"] for c in coming["changes"]] == ["Something of this house"]
    assert coming["changes"][0]["integrations"]  # by the name the house knows it by
    assert coming["changes"][0]["text"] == "It changed." and coming["changes"][0]["ai"] is False
    assert coming["unread"] == ["2026.12"]  # said: there may be something in it too
    # Not again every quarter; once more after some hours, for what could not be read.
    await _until(hm, clock, 60)
    assert len(notes) == 1
    await _until(hm, clock, 6 * 60)
    assert len(notes) == 2
    # Installed: nothing waits any more.
    await ha.simulate(core, "off", {"installed_version": "2026.12.1"})
    await _until(hm, clock, 15)
    assert tidy_view(hm)["coming"] is None
    await hm.stop()


async def test_the_ai_may_word_a_change_in_the_house_language(
    tmp_path: Path, notes: list[list[str]]
) -> None:
    """With AI on, each change that touches the house gets one plain sentence in the house's
    language, in the AI's colour; only the public text goes along."""
    from housemind.ai.providers import AIResult
    from housemind.ai.service import AIConfig
    from tests.test_ai import FakeAI

    hm, clock, ha = await _start(tmp_path)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, created) VALUES(?,?,?,?)",
        ("demo-user-1", "Resident 1", 4, clock.now().isoformat()),
    )
    await hm._refresh_people()
    await hm.ai.configure(AIConfig(enabled=True, provider="anthropic"), "sk-test-123")
    await hm.ai.give_consent("demo-user-1")

    class Notes(FakeAI):
        """Answers only the question about the release notes; the AI reads the house too."""

        async def complete(self, system: str, user: str, model: str, max_tokens: int) -> Any:
            if "release notes" not in system:
                return AIResult(ok=True, text="{}", input_tokens=10, output_tokens=1)
            return await super().complete(system, user, model, max_tokens)

    fake = Notes([{"changes": {"change_1": "Deze koppeling werkt na de update anders."}}])
    hm.ai.provider = fake  # type: ignore[assignment]
    waiting = {"installed_version": "2026.10.0", "latest_version": "2026.11.1"}
    core = "update.home_assistant_core_update"
    await ha.simulate(core, "on", {**waiting, "title": "Home Assistant Core"})
    await _until(hm, clock, 15)
    change = tidy_view(hm)["coming"]["changes"][0]
    assert change["text"] == "Deze koppeling werkt na de update anders." and change["ai"] is True
    sent = next(user for system, user, _ in fake.sent if "release notes" in system)
    assert "It changed." in sent and "Not here." not in sent  # only what touches the house
    await hm.stop()
