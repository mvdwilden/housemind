"""What a voice from a cloud gets of what Vesta says (E10.12, E15.2; final audit of 0.5.0,
R3-P2-13): no names of people and no appointments, until an administrator says yes to that voice.
In the house, and in an emergency, the whole sentence."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, State
from housemind.ha.adapter import Voice
from housemind.parts import own_voice
from housemind.runtime import HouseMind
from housemind.server import views
from tests.own_house import DIM, at, begin, make

PEOPLE = ("Robin van der Berg", "Fenna")
NAMES = {"kamer": "Slaapkamer Fenna", "keuken": "Keuken"}
SAID = "Goedemorgen, Robin. Fenna is thuis. Om 09:30 Tandarts met Sanne."


async def _house(tmp_path: Path, engine: str) -> tuple[HouseMind, Any, SimulatedClock]:
    clock = SimulatedClock(at(10, 12))
    things: list[Any] = [
        ("light.a", "kamer", "Lamp", "off", None, DIM),
        ("light.b", "keuken", "Lamp", "off", None, DIM),
        (engine, None, "Stem van buiten", "unknown", None, {}),
        ("assist_satellite.keuken", "keuken", "Speaker", "idle", None, {}),
    ]
    ha = make(clock, NAMES, things, people=("home", "home"))
    for i, name in enumerate(PEOPLE):
        person = f"person.resident_{i + 1}"
        ha.users_list[i] = replace(ha.users_list[i], name=name)
        ha.model.entities[person] = replace(ha.model.entities[person], name=name)
        state = ha.states[person]
        ha.states[person] = replace(state, attributes={**state.attributes, "friendly_name": name})
    ha.voice = Voice(engine, "nl-NL", "stem")
    hm = await begin(ha, clock, tmp_path)
    hm._briefing_data = (clock.now(), [], [{"summary": "Tandarts met Sanne", "start": "x"}])
    await own_voice.refresh(hm)
    await hm._check_speech(clock.now())
    return hm, ha, clock


@pytest.mark.parametrize("engine", ["tts.cloud_say", "tts.iets_onbekends"])
async def test_without_a_yes_no_name_and_no_appointment(tmp_path: Path, engine: str) -> None:
    hm, ha, _clock = await _house(tmp_path, engine)
    try:
        await hm.vesta_audio(SAID, "nl")
        await hm.speech.say("keuken", SAID, "briefing", hm.clock.now())
        sent = [text for text, _voice in ha.sounds] + [s[1] for s in ha.spoken]
        assert len(sent) == 2
        for text in sent:
            assert text == "Goedemorgen. Iemand is thuis. Om 09:30 een afspraak."
        # What was said stays as it was in the Logboek, in the house.
        row = await hm.db.fetchone("SELECT text FROM spoken ORDER BY rowid DESC LIMIT 1")
        assert row is not None and row["text"] == SAID
        assert own_voice.for_assist(hm, "De lamp in Slaapkamer Fenna is aan.", "nl")
    finally:
        await hm.stop()


async def test_a_voice_in_the_house_says_it_all(tmp_path: Path) -> None:
    hm, ha, _clock = await _house(tmp_path, "tts.piper")
    try:
        await hm.vesta_audio(SAID, "nl")
        assert ha.sounds[-1][0] == SAID
        assert own_voice.cloud_engine(hm) is None
    finally:
        await hm.stop()


async def test_one_question_and_after_a_yes_first_names_only(tmp_path: Path) -> None:
    hm, ha, clock = await _house(tmp_path, "tts.cloud_say")
    try:
        snapshot = hm.world.snapshot(clock.now())  # type: ignore[union-attr]
        await own_voice.notices(hm, snapshot)
        assert own_voice.CLOUD_TOPIC in hm._raised
        shown = await views.vesta_settings(hm, "nl")
        assert not any(e["names"] for e in shown["engines"])
        await own_voice.answer_cloud(hm, True)
        assert own_voice.CLOUD_TOPIC not in hm._raised
        await hm.vesta_audio("Goedemorgen, Robin van der Berg. Om 09:30 Tandarts met Sanne.", "nl")
        assert ha.sounds[-1][0] == "Goedemorgen, Robin. Om 09:30 Tandarts met Sanne."
        await own_voice.notices(hm, snapshot)
        assert own_voice.CLOUD_TOPIC not in hm._raised  # asked once
        # The yes is for this voice: another one from a cloud is asked about again.
        ha.voice = Voice("tts.andere_cloud", "nl-NL", "stem")
        hm._voices.clear()
        await own_voice.refresh(hm)
        await hm.vesta_audio("Fenna is thuis.", "nl")
        assert ha.sounds[-1][0] == "Iemand is thuis."
        # And taken back in Huisinstellingen.
        assert await hm.set_house_setting("cloud_names", {"tts.cloud_say": False})
        assert hm.cloud_voices["tts.cloud_say"] is False
        assert not await hm.set_house_setting("cloud_names", {"x": True})
    finally:
        await hm.stop()


async def test_in_an_emergency_the_whole_name_of_the_room(tmp_path: Path) -> None:
    """Which room it is comes first: "slaapkamer Fenna", also with a voice from a cloud."""
    hm, ha, clock = await _house(tmp_path, "tts.cloud_say")
    try:
        text = "Er is rook in Slaapkamer Fenna."
        await hm.speech.say("keuken", text, "emergency", clock.now())
        assert ha.spoken[-1][1] == text
        hm.gemini.urgent(text)
        await hm.vesta_audio(text, "nl")
        assert ha.sounds[-1][0] == text
    finally:
        await hm.stop()


async def test_a_satellite_speaks_with_its_own_pipeline(tmp_path: Path) -> None:
    """Her voice works in the house, but this satellite was given a pipeline with another one."""
    hm, ha, _clock = await _house(tmp_path, "tts.piper")
    try:
        ha.pipelines = [
            {"id": "a", "name": "Thuis", "tts_engine": "tts.piper"},
            {"id": "b", "name": "Buiten", "tts_engine": "tts.cloud_say"},
        ]
        choice, device = "select.keuken_assistent", "dev.assist_satellite.keuken"
        hm.model.entities[choice] = Entity(choice, f"r-{choice}", "Assistent", device_id=device)
        hm._speech_checked = None
        await hm._check_speech(hm.clock.now())
        for pipeline, said in (("Thuis", "Fenna is thuis."), ("Buiten", "Iemand is thuis.")):
            assert hm.world is not None
            hm.world.states[choice] = State(choice, pipeline, {}, hm.clock.now())
            await hm.speech.say("keuken", "Fenna is thuis.", "test", hm.clock.now())
            assert ha.spoken[-1][1] == said, pipeline
    finally:
        await hm.stop()


async def test_the_question_has_a_yes_and_a_no_in_the_app(tmp_path: Path) -> None:
    hm, _ha, clock = await _house(tmp_path, "tts.cloud_say")
    try:
        assert hm.world is not None
        await own_voice.notices(hm, hm.world.look(clock.now()))
        shown = await views.notifications(hm, "nl", True, "demo-user-1")
        asked = [c for c in shown if "Mijn stem komt van" in c["text"]]
        assert [c["actions"] for c in asked] == [["yes", "no"]]
        others = await views.notifications(hm, "nl", False, "demo-user-2")
        assert not [c for c in others if "Mijn stem komt van" in c["text"]]
    finally:
        await hm.stop()


async def test_a_voice_nobody_knows_counts_as_a_cloud(tmp_path: Path) -> None:
    """Just after a start, or when Home Assistant said nothing: no names go along by accident."""
    hm, _ha, _clock = await _house(tmp_path, "tts.piper")
    try:
        said = "Fenna is thuis."
        for known in (None, {"answers": {}, "pipelines": {}}):
            hm.speech_out = known
            assert own_voice.for_assist(hm, said, "nl") == "Iemand is thuis."
            assert hm._speech_checked is None  # and it is looked up again
        hm.speech_out = {"answers": {"Thuis": "tts.piper"}, "pipelines": {"Thuis": "tts.piper"}}
        assert own_voice.for_assist(hm, said, "nl") == said
        hm._labels_built = False
        hm.speech_out = None
        assert "Fenna" not in own_voice.for_assist(hm, said, "nl")
    finally:
        await hm.stop()


async def test_an_unrelated_pipeline_takes_no_names_away(tmp_path: Path) -> None:
    """The satellite follows the preferred pipeline, which speaks in the house; another one, with
    a voice from a cloud, is nobody's."""
    hm, ha, _clock = await _house(tmp_path, "tts.piper")
    try:
        ha.pipelines = [
            {"id": "a", "name": "Thuis", "tts_engine": "tts.piper", "preferred": True},
            {"id": "b", "name": "Buiten", "tts_engine": "tts.cloud_say"},
        ]
        choice, device = "select.keuken_assistent", "dev.assist_satellite.keuken"
        hm.model.entities[choice] = Entity(choice, f"r-{choice}", "Assistent", device_id=device)
        assert hm.world is not None
        hm.world.states[choice] = State(choice, "preferred", {}, hm.clock.now())
        hm._speech_checked = None
        await hm._check_speech(hm.clock.now())
        await hm.speech.say("keuken", "Fenna is thuis.", "test", hm.clock.now())
        assert ha.spoken[-1][1] == "Fenna is thuis."
    finally:
        await hm.stop()


async def test_a_satellite_that_follows_a_voice_from_a_cloud_is_asked_about(tmp_path: Path) -> None:
    """Hers works in the house, but the satellite follows the preferred pipeline: then there is a
    question, and a tick, for that voice. An assistant that only writes keeps every name."""
    hm, ha, clock = await _house(tmp_path, "tts.piper")
    try:
        ha.pipelines = [
            {"id": "a", "name": "Buiten", "tts_engine": "tts.cloud_say", "preferred": True}
        ]
        hm._speech_checked = None
        await hm._check_speech(clock.now())
        assert own_voice.cloud_engine(hm) == "tts.cloud_say"
        hm.speech_out = {"silent": True, "answers": {}, "pipelines": {}}
        assert own_voice.for_assist(hm, "Fenna is thuis.", "nl") == "Fenna is thuis."
    finally:
        await hm.stop()


async def test_an_appointment_called_as_a_part_of_a_word(tmp_path: Path) -> None:
    hm, ha, clock = await _house(tmp_path, "tts.cloud_say")
    try:
        hm._briefing_data = (clock.now(), [], [{"summary": "Werk", "start": "x"}])
        await hm.vesta_audio("De Werkkamer is warm. Om 09:00 Werk.", "nl")
        assert ha.sounds[-1][0] == "De Werkkamer is warm. Om 09:00 een afspraak."
    finally:
        await hm.stop()
