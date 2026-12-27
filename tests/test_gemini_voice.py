"""Vesta's voice from Google Gemini (E10.50, E10.51, E10.53, E12.22, E15.12, chapter 164).

Nothing here goes to Google: ``FakeTalker`` stands in for it, and the real client talks to a
small server in the test. Each test fails without what its docstring says."""

from __future__ import annotations

import asyncio
import base64
import json
import re
import sqlite3
import time
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from housemind.ai import voice as module
from housemind.ai.keystore import KeyStore
from housemind.ai.privacy import Labels
from housemind.ai.voice import (
    MODELS,
    SECOND,
    GeminiTalker,
    Speaker,
    VoiceConfig,
    VoiceUnavailable,
    in_order,
    key_like,
    sentences,
    wav_header,
    without_names,
)
from housemind.brain import start_over
from housemind.core.model import Entity, State
from housemind.ha.adapter import Voice
from housemind.parts import own_voice
from housemind.runtime import HouseMind
from housemind.server.web import create_app
from tests.helpers import next_message, ticks
from tests.test_bridge import start

KEY = "AIza" + "x" * 35  # the shape of a key, and nobody's
ENGINE = "tts.vesta"
SOUND = b"\x01\x00" * 12_000  # half a second
ADMIN = {"X-Remote-User-Id": "demo-user-1"}


def _voices(locale: str) -> list[Speaker]:
    """As Google lists them: in no useful order."""
    low = locale.lower()
    return [
        Speaker(f"{low}-concierge-2", locale, "male", "low"),
        Speaker(f"{low}-assistant-10", locale, "female", "high", True),
        Speaker(f"{low}-assistant-2", locale, "female", "medium", True),
        Speaker(f"{low}-narrator-1", locale, "female", "low"),
        Speaker(f"{low}-assistant-1", locale, "male", "medium", True),
    ]


@dataclass
class FakeTalker:
    """Google, as the test wants it: what it was asked, and how it answers."""

    said: list[tuple[str, str, str]] = field(default_factory=list)  # text, voice, model
    looked: list[str] = field(default_factory=list)
    keys: list[str] = field(default_factory=list)
    refuse: dict[str, str] = field(default_factory=dict)  # model → reason
    breaks: bool = False  # halfway
    pause: float = 0.0  # between the first sound and the rest
    hold: asyncio.Event | None = None  # nothing comes until this is set
    locales: tuple[str, ...] = ("nl-NL", "en-US", "en-GB", "de-DE", "fr-FR")

    def __call__(self, key: str) -> FakeTalker:
        self.keys.append(key)
        return self

    async def speak(self, text: str, voice: str, model: str) -> AsyncGenerator[bytes | int]:
        self.said.append((text, voice, model))
        if model in self.refuse:
            raise VoiceUnavailable(self.refuse[model])
        if self.hold is not None:
            await self.hold.wait()
        yield SOUND
        await asyncio.sleep(self.pause)
        if self.breaks:
            raise VoiceUnavailable("unreachable")
        yield SOUND
        yield 25  # tokens: a second

    async def voices(self, locale: str) -> list[Speaker]:
        self.looked.append(locale)
        if "key" in self.refuse:
            raise VoiceUnavailable("key")
        return _voices(locale) if locale in self.locales else []

    async def close(self) -> None:
        pass


async def _at_once(seconds: float) -> None:
    await asyncio.sleep(0)


async def settled(hm: HouseMind) -> None:
    """What the voice does beside the core is done."""
    for _ in range(200):
        busy = [*hm.gemini._work]
        if hm.gemini._recording is not None and not hm.gemini._recording.done():
            busy.append(hm.gemini._recording)
        if not busy:
            return
        await asyncio.wait(busy, timeout=5)


async def house(
    tmp_path: Path, on: bool = True, engine: bool = True
) -> tuple[HouseMind, Any, Any, FakeTalker]:
    """The demo house with a cloud engine and one in the house, and with the voice turned on
    the way an administrator does it."""
    hm, clock, ha = await start(tmp_path)
    google = FakeTalker()
    hm.gemini.make = google
    hm.gemini.wait = _at_once
    for name in ("tts.cloud", "tts.piper"):
        ha.states[name] = State(name, "unknown", {}, clock.now())
        ha.model.entities[name] = Entity(name, f"r-{name}", name, platform=name[4:])
    ha.voice = Voice("tts.cloud", "nl-NL", "Colette")
    if engine:
        ha.model.entities[ENGINE] = Entity(ENGINE, "r-vesta", "Vesta", platform="housemind")
        ha.states[ENGINE] = State(ENGINE, "unknown", {}, clock.now())
    await hm._refresh_model()
    if on:
        await hm.gemini.configure(VoiceConfig(enabled=True), KEY)
        await own_voice.turned_on(hm, "demo-user-1")
        await settled(hm)
    return hm, clock, ha, google


async def heard(take: Any) -> bytes:
    return b"".join([piece async for piece in take.sound()])


# -- which voice ----------------------------------------------------------------------------------


def test_the_recommended_voice_follows_one_rule_for_every_language() -> None:
    """A woman's voice made for an assistant, the lowest number – "2" before "10"."""
    for locale in ("nl-NL", "en-US", "de-DE"):
        assert in_order(_voices(locale))[0].id == f"{locale.lower()}-assistant-2"
    only = [Speaker("xx-b", "xx", "male"), Speaker("xx-a", "xx", "male")]
    assert in_order(only)[0].id == "xx-a"  # a language without a woman's voice


async def test_vesta_speaks_with_it_everywhere_once_there_is_a_key_and_a_yes(
    tmp_path: Path,
) -> None:
    """Speakers, screens and her pipeline get it; without the yes nothing changes, and turned
    off she has the voice back that she had."""
    hm, _, ha, google = await house(tmp_path, on=False)
    assert hm.speech.voice == ha.voice
    await hm.gemini.configure(VoiceConfig(enabled=True), KEY)
    await own_voice.look(hm)
    assert await hm.gemini.status() == "needs_consent" and google.looked == []
    assert hm.speech.voice == ha.voice
    with pytest.raises(VoiceUnavailable):
        await hm.gemini.say("Hallo", "nl")
    await own_voice.turned_on(hm, "demo-user-1")
    mine = Voice(ENGINE, "nl-NL", "nl-nl-assistant-2", own=True)
    assert hm.speech.voice == mine and hm.speech.ordinary == ha.voice
    assert await hm.vesta_audio("Hallo", "nl") and ha.sounds[-1] == ("Hallo", mine)
    # Someone who reads English hears the same kind of voice in English.
    await hm.gemini.look(own_voice.locales(hm, "en"))
    english = await hm.voice_for("en")
    assert english is not None and english.voice == "en-us-assistant-2"
    await hm.gemini.consent("demo-user-1", False)
    await own_voice.refresh(hm)
    assert hm.speech.voice == ha.voice and hm.gemini.config.enabled is False
    await hm.stop()


async def test_her_own_pipeline_follows_and_goes_back(tmp_path: Path) -> None:
    """HouseMind's Assist pipeline speaks with the new voice, and with the former one after."""
    hm, _, ha, _ = await house(tmp_path, on=False)
    agent = "conversation.vesta"
    ha.model.entities[agent] = Entity(agent, "r-agent", "Vesta", platform="housemind")
    await hm._refresh_model()
    from housemind.brain import setting_up

    assert await setting_up.make_pipeline(hm)
    before = ha.pipelines[-1]["tts_engine"], ha.pipelines[-1]["tts_voice"]
    await hm.gemini.configure(VoiceConfig(enabled=True), KEY)
    await own_voice.turned_on(hm, "demo-user-1")
    assert (ha.pipelines[-1]["tts_engine"], ha.pipelines[-1]["tts_voice"]) == (
        ENGINE,
        "nl-nl-assistant-2",
    )
    await hm.gemini.configure(VoiceConfig(enabled=False))
    await own_voice.refresh(hm)
    assert (ha.pipelines[-1]["tts_engine"], ha.pipelines[-1]["tts_voice"]) == before
    await hm.stop()


async def test_a_chosen_voice_counts_and_other_languages_get_the_same_kind(tmp_path: Path) -> None:
    hm, _, _, _ = await house(tmp_path)
    await hm.gemini.look(own_voice.locales(hm, "de"))
    await hm.gemini.configure(
        VoiceConfig(True, "nl-nl-concierge-2", 10, hm.gemini.config.consent_at, "demo-user-1")
    )
    dutch, german = await hm.voice_for("nl"), await hm.voice_for("de")
    assert dutch is not None and dutch.voice == "nl-nl-concierge-2"
    assert german is not None and german.voice == "de-de-assistant-1"  # a man's voice too
    assert hm.gemini.on  # another voice asks for no new yes; another key does
    await hm.gemini.configure(VoiceConfig(True, None, 10, "x", "y"), KEY + "2")
    assert not hm.gemini.on
    await hm.stop()


# -- what goes to Google --------------------------------------------------------------------------


def _labels(*people: str, rooms: tuple[str, ...] = (), common: tuple[str, ...] = ()) -> Labels:
    labels = Labels(vocabulary=frozenset(common))
    labels.people = [(p, f"resident_{i}") for i, p in enumerate(people)]
    labels.personal = [(r, f"bedroom_{i}") for i, r in enumerate(rooms)] + labels.people
    return labels


@pytest.mark.parametrize(
    ("said", "sent"),
    [
        ("Goedemorgen, Sophie. Het regent.", "Goedemorgen. Het regent."),
        ("Sophie, de was is klaar.", "De was is klaar."),
        ("Sophie is thuis. Tom ook.", "Iemand is thuis. Iemand ook."),
        ("De telefoon van sophie is leeg.", "De telefoon van iemand is leeg."),
        ("Sophies telefoon is leeg.", "Iemands telefoon is leeg."),
        ("Het licht in de Slaapkamer Sophie is uit.", "Het licht in de Slaapkamer is uit."),
        ("Het raam in de Kamer van Tom staat open.", "Het raam in de Kamer staat open."),
        ("Het is warm in de Sophie.", "Het is warm in de slaapkamer."),
        ("De automaat staat aan.", "De automaat staat aan."),  # "tom" in no word
        ("Er staan twee rozen, zei Roos.", "Er staan twee rozen, zei iemand."),
        ("Sophie de Vries is er.", "Iemand is er."),
    ],
)
def test_no_name_of_a_person_goes_to_google(said: str, sent: str) -> None:
    labels = _labels(
        "Sophie de Vries",
        "Sophie",
        "Tom",
        "Roos",
        rooms=("Slaapkamer Sophie", "Kamer van Tom", "Sophie"),
        common=("roos",),
    )
    rooms = {"Slaapkamer Sophie": "slaapkamer", "Sophie": "slaapkamer", "Keuken": "keuken"}
    assert without_names(said, labels, "iemand", "iemands", rooms) == sent


async def test_only_the_sentence_goes_without_names_and_never_before_they_are_known(
    tmp_path: Path,
) -> None:
    """While HouseMind starts it does not know the names yet: then nothing goes."""
    hm, _, _, google = await house(tmp_path)
    person = hm._people[0].name
    google.said.clear()
    await hm.gemini.say(f"Goedemorgen, {person}. De voordeur is op slot.", "nl-NL")
    await settled(hm)
    assert google.said == [("Goedemorgen. De voordeur is op slot.", "nl-nl-assistant-2", MODELS[0])]
    hm._labels_built = False
    with pytest.raises(VoiceUnavailable, match="starting"):
        await hm.gemini.say("Nog een zin.", "nl-NL")
    assert len(google.said) == 1
    await hm.stop()


async def test_no_spoken_word_is_kept_only_numbers(tmp_path: Path) -> None:
    """The memory counts sentences, seconds and money (E12.22), never what she said."""
    hm, clock, _, _ = await house(tmp_path)
    await hm.db.execute("DELETE FROM voice_use")
    await heard(await hm.gemini.say("Een heel bijzondere zin.", "nl"))
    await settled(hm)
    row = await hm.db.fetchone("SELECT * FROM voice_use")
    assert row is not None and (row["sentences"], row["seconds"]) == (1, 1.0)
    assert row["cost"] == pytest.approx(25 * 9 / 1_000_000)
    with sqlite3.connect(hm.db.path) as copy:
        dump = "\n".join(copy.iterdump())
    assert "voice_use" in dump and "bijzondere" not in dump and KEY not in dump
    await hm.db.cleanup(clock.now() + timedelta(days=63))
    assert await hm.db.fetchone("SELECT * FROM voice_use") is None
    await hm.stop()


# -- never silent ---------------------------------------------------------------------------------


async def test_the_same_sentence_is_made_once(tmp_path: Path) -> None:
    """Two rooms at once, and again a minute later: Google is asked one time."""
    hm, _, _, google = await house(tmp_path)
    google.said.clear()
    one, two = await asyncio.gather(
        hm.gemini.say("Goedenavond.", "nl"), hm.gemini.say("Goedenavond.", "nl")
    )
    assert await heard(one) == await heard(two) == SOUND * 2
    assert await heard(await hm.gemini.say("Goedenavond.", "nl")) == SOUND * 2
    assert len(google.said) == 1
    await hm.stop()


async def test_the_second_model_steps_in_and_then_her_ordinary_voice(tmp_path: Path) -> None:
    """Too many requests at the first model: the second. Both: a reason, at once, and neither
    is asked again within the minute."""
    hm, clock, _, google = await house(tmp_path)
    google.said.clear()
    google.refuse = {MODELS[0]: "limit"}
    assert await heard(await hm.gemini.say("Een.", "nl")) == SOUND * 2
    assert [m for _, _, m in google.said] == list(MODELS)
    await hm.gemini.say("Twee.", "nl")
    assert google.said[-1] == ("Twee.", "nl-nl-assistant-2", MODELS[1]) and len(google.said) == 3
    google.refuse = dict.fromkeys(MODELS, "limit")
    with pytest.raises(VoiceUnavailable, match="limit"):
        await hm.gemini.say("Drie.", "nl")
    asked = len(google.said)
    with pytest.raises(VoiceUnavailable, match="limit"):
        await hm.gemini.say("Vier.", "nl")
    assert len(google.said) == asked
    google.refuse = {}
    await clock.advance(61)
    await hm.gemini.say("Vijf.", "nl")
    assert google.said[-1][2] == MODELS[0]
    await hm.stop()


async def test_too_slow_is_no_silence_and_the_sound_is_there_the_next_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hm, _, _, google = await house(tmp_path)
    monkeypatch.setattr(module, "START_S", 0.05)
    google.said.clear()
    google.hold = asyncio.Event()
    with pytest.raises(VoiceUnavailable, match="slow"):
        await hm.gemini.say("Het eten is klaar.", "nl")
    google.hold.set()
    await settled(hm)
    assert await heard(await hm.gemini.say("Het eten is klaar.", "nl")) == SOUND * 2
    assert len(google.said) == 1
    await hm.stop()


async def test_a_little_ahead_before_it_begins(monkeypatch: pytest.MonkeyPatch) -> None:
    """The first sound comes at once and the rest slowly: it begins with a second of it, or what
    there is after half a second. A short sentence does not wait, and one that broke off before
    anybody heard it is for the ordinary voice (B-615)."""
    second = module.SECOND

    async def pieces(take: module.Take, *sizes: int, every: float = 0.0) -> None:
        for size in sizes:
            take.add(b"1" * size)
            await asyncio.sleep(every)

    quick = module.Take()
    work = asyncio.create_task(pieces(quick, *[second // 4] * 8, every=0.01))
    await quick.filled(second, 5.0)
    assert second <= quick.size < second * 2
    await work

    slow = module.Take()
    slow.add(b"1" * 100)
    before = time.monotonic()
    await slow.filled(second, 0.05)
    assert time.monotonic() - before < 1.0 and slow.size == 100

    short = module.Take()
    short.add(b"1" * 100)
    short.finish()
    before = time.monotonic()
    await short.filled(second, 5.0)
    assert time.monotonic() - before < 0.5

    broken = module.Take()
    broken.add(b"1" * 100)
    broken.finish("busy")
    with pytest.raises(module.VoiceUnavailable):
        await broken.filled(second, 5.0)


async def test_the_months_amount_holds_and_the_administrator_hears_it_once(tmp_path: Path) -> None:
    """At 80% and at 100% one message; used up means nothing more goes to Google (E12.22)."""
    hm, clock, _, google = await house(tmp_path)
    day = clock.now().date().isoformat()
    await hm.db.execute("DELETE FROM voice_use")
    await hm.db.execute("INSERT INTO voice_use VALUES(?,?,?,?)", (day, 1, 1, 8.1))
    snapshot = hm.world.snapshot(clock.now())  # type: ignore[union-attr]
    for _ in range(3):
        await own_voice.notices(hm, snapshot)
    told = [t for t in hm._raised if t.startswith("voice_budget_warn")]
    assert len(told) == 1
    google.said.clear()
    await hm.db.execute("UPDATE voice_use SET cost = 10.0")
    with pytest.raises(VoiceUnavailable, match="budget"):
        await hm.gemini.say("Nog een zin.", "nl")
    assert google.said == [] and await own_voice.status(hm) == "budget"
    await own_voice.notices(hm, snapshot)
    assert any(t.startswith("voice_budget_empty") for t in hm._raised)
    # A new month: she has it again.
    await clock.advance(timedelta(days=20).total_seconds())
    assert await own_voice.status(hm) == "on"
    await hm.stop()


@pytest.mark.parametrize("reason", ["key", "free"])
async def test_a_wrong_or_free_key_is_said_and_not_tried_every_sentence(
    tmp_path: Path, reason: str
) -> None:
    hm, clock, _, google = await house(tmp_path)
    google.said.clear()
    google.refuse = dict.fromkeys(MODELS, reason)
    for sentence in ("Een.", "Twee."):
        with pytest.raises(VoiceUnavailable, match=reason):
            await hm.gemini.say(sentence, "nl")
    assert len(google.said) == 1 and await own_voice.status(hm) == reason
    snapshot = hm.world.snapshot(clock.now())  # type: ignore[union-attr]
    await own_voice.notices(hm, snapshot)
    assert f"voice_{reason}" in hm._raised
    google.refuse = {}
    await clock.advance(3601)
    await heard(await hm.gemini.say("Drie.", "nl"))
    assert await own_voice.status(hm) == "on"
    await own_voice.notices(hm, snapshot)
    assert f"voice_{reason}" not in hm._raised
    await hm.stop()


async def test_without_the_speech_entity_in_home_assistant_she_keeps_her_ordinary_voice(
    tmp_path: Path,
) -> None:
    """Home Assistant is still starting, or runs without the integration: no silence."""
    hm, clock, ha, _ = await house(tmp_path)
    room = next(iter(hm.speech.devices), None)
    if room is None:
        room = next(iter(hm.model.areas))
        ha.model.entities["assist_satellite.test"] = Entity(
            "assist_satellite.test", "r-sat", "Speaker", area_id=room
        )
        ha.states["assist_satellite.test"] = State(
            "assist_satellite.test", "idle", {}, hm.clock.now()
        )
        await hm._refresh_model()
    assert await hm.speech.say(room, "Hallo", "now", clock.now())
    assert ha.spoken_with[-1] is not None and ha.spoken_with[-1].own
    ha.mute_engines.add(ENGINE)  # HA refuses it: said again with the other
    assert await hm.speech.say(room, "Hallo", "now", clock.now())
    assert ha.spoken_with[-1] == ha.voice
    ha.mute_engines.clear()
    await ha.simulate(ENGINE, "unavailable")
    assert await hm.speech.say(room, "Hallo", "now", clock.now())
    assert ha.spoken_with[-1] == ha.voice
    assert await hm.vesta_audio("Hallo", "nl") and ha.sounds[-1][1] == ha.voice
    await hm.stop()


async def test_who_speaks_when_google_does_not(tmp_path: Path) -> None:
    """Her ordinary voice first, then an engine that works in the house; never her own
    entity, which would ask itself."""
    hm, _, _, _ = await house(tmp_path)
    view = own_voice.for_ha(hm)
    assert view is not None and view["language"] == "nl-NL" and view["voice"].endswith("-2")
    assert [v["engine"] for v in view["reserve"]["nl-NL"]] == ["tts.cloud", "tts.piper"]
    assert view["reserve"]["nl-NL"][0]["voice"] == "Colette"
    assert view["voices"]["nl-NL"][0] == {
        "id": "nl-nl-assistant-2",
        "name": "Stem 1 (vrouw, midden)",
    }
    await hm.stop()


# -- an emergency (E10.53) ------------------------------------------------------------------------


def _satellites(hm: HouseMind, ha: Any) -> None:
    room = next(iter(hm.model.areas))
    ha.model.entities["assist_satellite.test"] = Entity(
        "assist_satellite.test", "r-sat", "Speaker", area_id=room
    )
    ha.states["assist_satellite.test"] = State("assist_satellite.test", "idle", {}, hm.clock.now())


@pytest.mark.parametrize(
    "sensor", ["binary_sensor.hall_smoke", "alarm_control_panel.test"], ids=["smoke", "alarm"]
)
async def test_every_warning_is_recorded_beforehand_and_waits_for_no_internet(
    tmp_path: Path, sensor: str
) -> None:
    """Smoke in the hall and the alarm going off, with Google gone: every sentence that is
    said was recorded before, word for word, also the ones that come again."""
    hm, clock, ha, google = await house(tmp_path, on=False)
    _satellites(hm, ha)
    if sensor.startswith("alarm"):
        ha.model.entities[sensor] = Entity(sensor, "r-alarm", "Alarm")
        ha.states[sensor] = State(sensor, "armed_away", {}, clock.now())
    await hm._refresh_model()
    await hm.gemini.configure(VoiceConfig(enabled=True), KEY)
    await own_voice.turned_on(hm, "demo-user-1")
    await settled(hm)
    google.refuse = dict.fromkeys(MODELS, "unreachable")
    asked = len(google.said)
    ha.spoken.clear()
    await ha.simulate(sensor, "triggered" if sensor.startswith("alarm") else "on")
    await hm.settled()
    await ticks(hm, clock, 2)
    assert len(ha.spoken) >= 3
    for _, text in ha.spoken:
        for sentence in sentences(text):
            speaker = hm.gemini.speaker(["nl-NL"])
            assert speaker is not None and hm.gemini._read(speaker, sentence), sentence
        take = await hm.gemini.say(text, "nl-NL")
        assert take.length and take.length >= SECOND  # all of it is there: nothing to wait for
    assert len(google.said) == asked
    await hm.stop()


async def test_a_warning_never_loses_what_it_is_about(tmp_path: Path) -> None:
    """The core of it was not recorded: her ordinary voice says all of it. A sentence beside
    the core that was not: left out."""
    hm, _, _, google = await house(tmp_path)
    asked = len(google.said)
    hm.gemini.urgent("Rook gemeten in de nieuwe kamer. Ga naar buiten.")
    with pytest.raises(VoiceUnavailable, match="not_recorded"):
        await hm.gemini.say("Let op. Rook gemeten in de nieuwe kamer. Ga naar buiten.", "nl")
    known = sorted(own_voice.warnings(hm))[0]
    hm.gemini.urgent(known)
    take = await hm.gemini.say(f"{known} Dit is nog nooit gezegd.", "nl")
    assert await heard(take) == SOUND * 2 + bytes(SECOND // 5)
    assert len(google.said) == asked
    await hm.stop()


async def test_a_room_with_a_persons_name_keeps_it_in_the_house(tmp_path: Path) -> None:
    """The warning must say which room; that name does not go to Google. So it is not
    recorded, and her ordinary voice says the warning."""
    hm, _, _, google = await house(tmp_path)
    person = hm._people[0].name.split()[0]
    hm.gemini.record({f"Rook gemeten in de Slaapkamer {person}."}, "nl")
    await settled(hm)
    assert not any(person.lower() in text.lower() for text, _, _ in google.said)
    assert not any("Rook gemeten in de Slaapkamer." in text for text, _, _ in google.said)
    await hm.stop()


async def test_what_is_recorded_follows_the_house_and_goes_when_it_is_off(tmp_path: Path) -> None:
    hm, _, _, google = await house(tmp_path)
    lines = own_voice.warnings(hm)
    assert len(list(hm.gemini.folder.glob("*.pcm"))) == len(lines) > 5
    asked = len(google.said)
    await own_voice.look(hm)
    await settled(hm)
    assert len(google.said) == asked  # nothing new, nothing recorded again
    hm.gemini.record({"Alleen deze."}, "nl")
    await settled(hm)
    assert len(list(hm.gemini.folder.glob("*.pcm"))) == 1
    await hm.gemini.configure(VoiceConfig(enabled=False))
    assert not list(hm.gemini.folder.glob("*.pcm"))
    await hm.stop()


def test_the_factory_settings_take_the_recordings_and_the_key(tmp_path: Path) -> None:
    from housemind.runtime import Paths

    KeyStore(tmp_path / "secrets").set("ai:gemini", KEY)
    (tmp_path / "voice").mkdir()
    (tmp_path / "voice" / "x.pcm").write_bytes(b"1")
    start_over.wipe(Paths([], tmp_path))
    assert not (tmp_path / "voice").exists() and not KeyStore(tmp_path / "secrets").has("ai:gemini")


# -- to Home Assistant ----------------------------------------------------------------------------


async def test_home_assistant_gets_the_sound_or_a_reason_at_once(tmp_path: Path) -> None:
    hm, _, _, google = await house(tmp_path)
    secret = {"Authorization": f"Bearer {await hm.integration_secret()}"}
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        assert (await client.post("/integration/speak", json={"text": "Hallo"})).status == 401
        state = await (await client.get("/integration/state", headers=secret)).json()
        assert state["voice"]["name"] == "Vesta" and KEY not in json.dumps(state)
        body = {"text": "Hallo.", "language": "nl-NL", "voice": "nl-nl-concierge-2"}
        answer = await client.post("/integration/speak", json=body, headers=secret)
        assert answer.status == 200 and answer.content_type == "audio/wav"
        sound = await answer.read()
        assert sound[:4] == b"RIFF" and sound[44:] == SOUND * 2
        assert google.said[-1][1] == "nl-nl-concierge-2"  # another of its voices, chosen in HA
        google.breaks = True  # before anybody heard it: a reason, and the ordinary voice (B-615)
        answer = await client.post("/integration/speak", json={"text": "Kort."}, headers=secret)
        assert answer.status == 409
        google.pause = module.FILL_S * 2  # and when it had begun
        with pytest.raises(Exception):  # noqa: B017 - cut off: whole it would be kept
            answer = await client.post(
                "/integration/speak", json={"text": "Iets anders."}, headers=secret
            )
            await answer.read()
        google.breaks, google.pause = False, 0.0
        google.refuse = dict.fromkeys(MODELS, "unreachable")
        answer = await client.post(
            "/integration/speak", json={"text": "Weer iets."}, headers=secret
        )
        assert answer.status == 409 and await answer.json() == {"reason": "unreachable"}
        long = await client.post("/integration/speak", json={"text": "a" * 5000}, headers=secret)
        assert long.status == 409
        await hm.gemini.consent(None, False)
        state = await (await client.get("/integration/state", headers=secret)).json()
        assert state["voice"] is None
    await hm.stop()


def test_a_wav_with_and_without_a_length() -> None:
    assert len(wav_header()) == len(wav_header(100)) == 44
    assert wav_header(100)[40:44] == (100).to_bytes(4, "little")


# -- the screen -----------------------------------------------------------------------------------


async def _settings(ws: Any) -> dict[str, Any]:
    await ws.send_json({"type": "get", "what": "settings"})
    while (view := await next_message(ws, "data"))["what"] != "settings":
        pass
    assert KEY not in json.dumps(view)  # the key never comes back to a screen
    return view["data"]["gemini"]  # type: ignore[no-any-return]


async def test_an_administrator_fills_in_the_key_says_yes_and_listens(tmp_path: Path) -> None:
    """The whole way on the screen (E10.50, E15.12): what does not look like a key is not
    kept, one Bewaren, one yes that says what goes – and nothing goes to Google before it."""
    hm, _, _, google = await house(tmp_path, on=False)
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        ws = await client.ws_connect("/api/ws", headers=ADMIN)
        await ws.send_json({"type": "hello", "browserLanguage": "nl"})
        await next_message(ws, "snapshot")
        config = {"enabled": True, "voice": "", "monthlyBudget": 12}
        change = {"type": "voice_config", "config": config, "key": "my password"}
        await ws.send_json({"type": "save", "changes": [change]})
        assert "herkent deze sleutel niet" in (await next_message(ws, "saved"))["text"]
        assert not hm.gemini.keys.has("ai:gemini")
        await ws.send_json({"type": "save", "changes": [{**change, "key": KEY}]})
        await next_message(ws, "saved")
        gemini = await _settings(ws)
        assert gemini["status"] == "needs_consent" and gemini["hasKey"] and not gemini["consent"]
        assert gemini["example"]["sent"] == "Goedemorgen. De voordeur is op slot."
        early = await client.post("/api/voice", json={"voice": "nl-nl-assistant-2"}, headers=ADMIN)
        assert early.status == 400 and gemini["voices"] == []
        assert google.keys == google.looked == google.said == []
        await ws.send_json({"type": "voice_consent"})
        await next_message(ws, "saved")
        assert hm.gemini.on and hm.gemini.config.monthly_budget == 12
        assert hm.gemini.config.consent_by == "demo-user-1"
        gemini = await _settings(ws)
        assert gemini["voices"][0]["name"] == "Stem 1 (vrouw, midden)" and gemini["consent"]
        other = gemini["voices"][1]["id"]
        sample = await client.post("/api/voice", json={"voice": other}, headers=ADMIN)
        assert (await sample.read())[:4] == b"RIFF"
        text = hm.languages.text("nl", "ui.settings.gemini.sample")
        assert (text, other, MODELS[0]) in google.said
        google.refuse = dict.fromkeys(MODELS, "limit")
        sample = await client.post("/api/voice", json={"voice": other}, headers=ADMIN)
        assert sample.status == 409 and await sample.json() == {"error": "limit"}
        change = {"type": "voice_config", "config": {**config, "enabled": False}, "forget": True}
        await ws.send_json({"type": "save", "changes": [change]})
        await next_message(ws, "saved")
        assert (await _settings(ws))["status"] == "off"
        assert not hm.gemini.has_key and not hm.gemini.keys.has("ai:gemini")
        await ws.close()
    await hm.stop()


async def test_only_an_administrator_chooses_and_listens(tmp_path: Path) -> None:
    hm, _, _, google = await house(tmp_path)
    before, asked = hm.gemini.config, len(google.said)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,?,?,?)",
        ("demo-user-2", "Resident 2", 3, "{}", hm.clock.now().isoformat()),
    )
    other = {"X-Remote-User-Id": "demo-user-2"}
    async with TestClient(TestServer(create_app(hm, tmp_path, ingress_only=False))) as client:
        body = {"voice": "nl-nl-assistant-2"}
        assert (await client.post("/api/voice", json=body, headers=other)).status == 403
        ws = await client.ws_connect("/api/ws", headers=other)
        await ws.send_json({"type": "hello", "browserLanguage": "nl"})
        await next_message(ws, "snapshot")
        await ws.send_json({"type": "voice_config", "config": {"enabled": False}, "forget": True})
        await next_message(ws, "saved")
        await ws.send_json({"type": "voice_consent", "yes": False})
        await next_message(ws, "saved")
        await ws.close()
    assert hm.gemini.config == before and hm.gemini.on and len(google.said) == asked
    await hm.stop()


async def test_a_wrong_key_shows_after_the_yes(tmp_path: Path) -> None:
    """The first thing asked of Google is which voices there are: a wrong key shows there,
    and is not asked again every quarter of an hour."""
    hm, clock, _, google = await house(tmp_path, on=False)
    google.refuse = {"key": "key"}
    await hm.gemini.configure(VoiceConfig(enabled=True), KEY)
    await own_voice.turned_on(hm, "demo-user-1")
    assert await own_voice.status(hm) == "key"
    looked = len(google.looked)
    await own_voice.look(hm)
    assert len(google.looked) == looked
    google.refuse = {}
    await clock.advance(3601)
    await own_voice.look(hm)
    assert await own_voice.status(hm) == "on" and hm.speech.voice is not None
    await hm.stop()


async def test_the_status_says_what_is_still_needed(tmp_path: Path) -> None:
    hm, clock, ha, _ = await house(tmp_path, engine=False)
    assert await own_voice.status(hm) == "link"
    await hm.bridge_contact(True)
    assert await own_voice.status(hm) == "restart"  # HA runs, with the integration of before
    await hm.bridge_contact(True, speaks=True)
    assert await own_voice.status(hm) == "soon"  # after the restart: the entity is coming
    ha.model.entities[ENGINE] = Entity(ENGINE, "r-vesta", "Vesta", platform="housemind")
    ha.states[ENGINE] = State(ENGINE, "unknown", {}, clock.now())
    await hm._refresh_model()
    assert await own_voice.status(hm) == "on"
    assert hm.speech.voice is not None and hm.speech.voice.own
    await hm.stop()


async def test_it_is_the_same_after_a_restart(tmp_path: Path) -> None:
    hm, _, _, google = await house(tmp_path)
    looked = len(google.looked)
    await hm.gemini._in_trouble("free")
    await hm.gemini.load()
    assert hm.gemini.on and hm.gemini.trouble == "free"
    assert hm.gemini.speaker(["nl-NL"]) == in_order(_voices("nl-NL"))[0]
    await hm.gemini.look(["nl-NL"])
    assert len(google.looked) == looked  # the voices are kept a week
    await hm.stop()


# -- the real client, to a server in this test ----------------------------------------------------


def _event(data: dict[str, Any]) -> bytes:
    return b"data: " + json.dumps(data).encode() + b"\n\n"


async def test_the_client_asks_what_google_expects_and_reads_what_comes() -> None:
    """One long line of sound in pieces, the tokens at the end, the key only in a header, and
    the request to keep nothing."""
    asked: list[tuple[dict[str, Any], str | None, str]] = []

    async def interactions(request: web.Request) -> web.StreamResponse:
        asked.append(
            (await request.json(), request.headers.get("x-goog-api-key"), str(request.url))
        )
        answer = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await answer.prepare(request)
        big = {"delta": {"type": "audio", "data": base64.b64encode(SOUND * 20).decode()}}
        raw = _event({"event_type": "interaction.created"}) + _event(big)
        for at in range(0, len(raw), 9000):
            await answer.write(raw[at : at + 9000])
        usage = {"usage": {"total_output_tokens": 250}}
        await answer.write(_event({"event_type": "interaction.completed", "interaction": usage}))
        return answer

    app = web.Application()
    app.router.add_post("/interactions", interactions)
    async with TestServer(app) as server:
        talker = GeminiTalker(KEY, str(server.make_url("/")))
        got = [piece async for piece in talker.speak("Hallo.", "nl-nl-assistant-2", MODELS[0])]
        await talker.close()
    assert b"".join(p for p in got if isinstance(p, bytes)) == SOUND * 20 and got[-1] == 250
    body, key, url = asked[0]
    assert body["store"] is False and body["model"] == MODELS[0] and key == KEY and KEY not in url
    assert body["generation_config"]["speech_config"] == [{"voice": "nl-nl-assistant-2"}]
    assert KEY not in repr(talker)


@pytest.mark.parametrize(
    ("status", "text", "reason"),
    [
        (400, '{"error": {"details": [{"reason": "API_KEY_INVALID"}]}}', "key"),
        (403, "{}", "key"),
        (400, '{"error": {"message": "unknown voice"}}', "refused"),
        (429, "Quota exceeded on Free Tier", "free"),
        (429, "metric: generate_content_free_tier_requests", "free"),
        (429, "Quota exceeded on Tier 1", "limit"),
        (503, "high demand", "busy"),
    ],
)
async def test_what_google_refuses_has_a_reason(status: int, text: str, reason: str) -> None:
    async def no(request: web.Request) -> web.Response:
        return web.Response(status=status, text=text)

    app = web.Application()
    app.router.add_post("/interactions", no)
    app.router.add_get("/voices", no)
    async with TestServer(app) as server:
        talker = GeminiTalker(KEY, str(server.make_url("/")))
        with pytest.raises(VoiceUnavailable, match=reason):
            [p async for p in talker.speak("Hallo.", "v", MODELS[0])]
        with pytest.raises(VoiceUnavailable, match=reason):
            await talker.voices("nl-NL")
        await talker.close()


async def test_no_internet_is_a_reason_too() -> None:
    talker = GeminiTalker(KEY, "http://127.0.0.1:9")
    with pytest.raises(VoiceUnavailable, match="unreachable"):
        [p async for p in talker.speak("Hallo.", "v", MODELS[0])]
    await talker.close()


def test_only_what_looks_like_a_key_is_ever_sent() -> None:
    assert key_like(KEY) and key_like("AQ." + "Ab_-9" * 10)
    for wrong in ("", "hunter2", "my long password with spaces in it 123", "x" * 400, KEY + "\n"):
        assert not key_like(wrong)


def test_the_same_words_in_every_language() -> None:
    """The recordings are found by the sentence: no language may end one in another way."""
    assert sentences("Een. Twee! Drie? Vier… Vijf") == ["Een.", "Twee!", "Drie?", "Vier…", "Vijf"]
    assert re.fullmatch(r"[0-9a-f]{40}", module._name(Speaker("a", "nl-NL"), "Een."))
