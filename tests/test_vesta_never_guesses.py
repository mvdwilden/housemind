"""Vesta does what you say, or nothing (E10.43, E10.44, E10.48; audit of 0.4.58, P1-13, P1-14,
P2-26). Fixed sentences per language, said to her in the demo house. On 0.4.58 "Doe het licht
niet aan" put it on, "over 10 minuten" was 10%, "auf 18 Grad" failed, and "Zet de koelkast in de
keuken uit" put out the lamp there."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from housemind.brain.rules import parse_rule
from housemind.core.clock import SimulatedClock
from housemind.core.model import Area, Entity, State
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from tests.test_ai import FakeAI, enable

ROOT = Path(__file__).resolve().parents[1]
EVENING = datetime(2026, 12, 7, 20, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))
USER = "demo-user-1"
LAMP, VALVE = "light.kitchen", "climate.bedroom"
ON, OFF, WARM = "light.turn_on", "light.turn_off", "climate.set_temperature"


async def _house(tmp_path: Path, lang: str) -> tuple[HouseMind, Any, SimulatedClock]:
    clock = SimulatedClock(EVENING.astimezone(UTC))
    ha = load_demo_house("family_home", clock, lang).ha
    ha.model.entities["scene.film"] = Entity("scene.film", "r-film", "Filmavond", area_id="living")
    ha.states["scene.film"] = State("scene.film", "unknown", {}, clock.now())
    ha.exposed = None
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set())
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,?,?,?)",
        (USER, "Resident 1", 3, json.dumps({}), clock.now().isoformat()),
    )
    await hm._refresh_people()
    await ha.simulate(LAMP, "off")
    return hm, ha, clock


# What must be done with exactly these words: sentence, device, action, data.
DONE: dict[str, list[tuple[str, str, str, dict[str, Any]]]] = {
    "nl": [
        ("Doe het licht in de keuken aan", LAMP, ON, {}),
        ("Zet de verwarming in de slaapkamer op 18 graden", VALVE, WARM, {"temperature": 18.0}),
        ("Zet de verwarming in de slaapkamer op 18,5 graden", VALVE, WARM, {"temperature": 18.5}),
        ("Dim het licht in de keuken naar 40%", LAMP, ON, {"brightness_pct": 40}),
        ("Maak de slaapkamer 1 graad warmer", VALVE, WARM, {"temperature": 19.5}),
        ("Licht in de keuken 20% feller", LAMP, ON, {"brightness_pct": 60}),
        ("Kun je het licht in de keuken even uitdoen alsjeblieft?", LAMP, OFF, {}),
        ("Kun je het licht in de keuken aandoen als je wilt?", LAMP, ON, {}),
        ("Doe het licht in de keuken uit als het kan", LAMP, OFF, {}),
    ],
    "en": [
        ("Turn the kitchen light on", LAMP, ON, {}),
        ("Set the bedroom heating to 18 degrees", VALVE, WARM, {"temperature": 18.0}),
        ("Dim the kitchen light to 40 percent", LAMP, ON, {"brightness_pct": 40}),
        ("Make the bedroom 2 degrees warmer", VALVE, WARM, {"temperature": 20.0}),
        ("Can you switch off the lights in the kitchen please", LAMP, OFF, {}),
        ("Turn the kitchen light on if you can", LAMP, ON, {}),
    ],
    "de": [
        ("Mach das Licht in der Küche an", LAMP, ON, {}),
        ("Stelle die Heizung im Schlafzimmer auf 18 Grad", VALVE, WARM, {"temperature": 18.0}),
        ("Dimme das Licht in der Küche auf 40 Prozent", LAMP, ON, {"brightness_pct": 40}),
        ("Mach die Vorhänge im Wohnzimmer zu", "cover.living_curtain", "cover.close_cover", {}),
        ("Mach die Vorhänge im Wohnzimmer auf", "cover.living_curtain", "cover.open_cover", {}),
        ("Schalte das Licht in der Küche aus", LAMP, OFF, {}),
        ("Mach das Licht in der Küche an, wenn es geht", LAMP, ON, {}),
    ],
    "fr": [
        ("Allume la lumière dans la cuisine", LAMP, ON, {}),
        ("Règle le chauffage de la chambre sur 18 degrés", VALVE, WARM, {"temperature": 18.0}),
        ("Mets la lumière de la cuisine à 40 %", LAMP, ON, {"brightness_pct": 40}),
        ("Éteins la lumière de la cuisine s'il te plaît", LAMP, OFF, {}),
        ("Allume la lumière dans la cuisine si tu peux", LAMP, ON, {}),
    ],
}  # fmt: skip

# What is more than "do this now", or about something she does not know: nothing happens, and
# she says which word it was.
NOTHING: dict[str, list[tuple[str, str]]] = {
    "nl": [
        ("Doe het licht in de keuken niet aan", "niet"),
        ("Zet het licht in de keuken nooit aan", "nooit"),
        ("Zet alle lampen aan behalve in de keuken", "behalve"),
        ("Alle lampen aan op de keuken na", "na"),
        ("Doe het licht in de keuken over 10 minuten aan", "minuten"),
        ("Doe het licht in de keuken over een kwartier aan", "kwartier"),
        ("Zet het licht in de keuken aan om 7", "7"),
        ("Zet het licht in de keuken aan om half acht", "om half"),
        ("Doe het licht in de keuken aan om 23:00", "23:00"),
        ("Doe het licht in de keuken aan als ik thuiskom", "als"),
        ("Doe het licht in de keuken straks aan", "straks"),
        ("Zet de koelkast in de keuken aan", "koelkast"),
        ("Zet de wekker in de keuken aan", "wekker"),
        ("Zet het alarmsysteem in de gang uit", "alarmsysteem"),
    ],
    "en": [
        ("Turn on the kitchen light in 10 minutes", "minutes"),
        ("Turn on all lights except the kitchen", "except"),
        ("Turn on the kitchen light at 7 pm", "7 pm"),
        ("Turn on the light in the kitchen when I get home", "when"),
        ("Turn on the fridge in the kitchen", "fridge"),
    ],
    "de": [
        ("Schalte das Licht in der Küche nicht ein", "nicht"),
        ("Mach das Licht in der Küche in 10 Minuten an", "minuten"),
        ("Alle Lampen an außer in der Küche", "außer"),
        ("Schalte den Kühlschrank in der Küche ein", "kühlschrank"),
    ],
    "fr": [
        ("Allume la lumière de la cuisine dans 10 minutes", "minutes"),
        ("Allume toutes les lumières sauf dans la cuisine", "sauf"),
        ("Allume la lumière de la cuisine à 19h30", "19h30"),
        ("Allume la cafetière dans la cuisine", "cafetière"),
    ],
}


@pytest.mark.parametrize("lang", DONE)
async def test_the_everyday_sentences(tmp_path: Path, lang: str) -> None:
    hm, ha, clock = await _house(tmp_path, lang)
    for said, entity_id, action, data in DONE[lang]:
        if entity_id == VALVE:
            await ha.simulate(VALVE, "heat", {"temperature": 18.5 if "18" not in said else 17})
            if "2 degrees" in said:
                await ha.simulate(VALVE, "heat", {"temperature": 18})
        ha.calls.clear()
        await clock.advance(5)
        reply = await hm.talk(said, lang, 3, USER)
        assert ha.calls == [(action, entity_id, data)], (said, reply["text"])
    await hm.stop()


@pytest.mark.parametrize("lang", NOTHING)
async def test_not_sure_is_not_done(tmp_path: Path, lang: str) -> None:
    hm, ha, _clock = await _house(tmp_path, lang)
    for said, word in NOTHING[lang]:
        ha.calls.clear()
        reply = await hm.talk(said, lang, 3, USER)
        assert ha.calls == [] and not reply.get("confirm_do"), (said, ha.calls)
        assert word in str(reply["text"]).lower(), (said, reply["text"])
    await hm.stop()


async def test_the_name_of_a_room_or_device_is_no_word_of_it(tmp_path: Path) -> None:
    """A room called "Morgen" and a lamp called "Lamp 2": no time and no value."""
    hm, ha, clock = await _house(tmp_path, "nl")
    ha.model.areas["late"] = Area("late", "Morgen")
    ha.model.entities["light.two"] = Entity("light.two", "r-2", "Lamp 2", area_id="late")
    ha.states["light.two"] = State("light.two", "off", {"friendly_name": "Lamp 2"}, clock.now())
    await hm._refresh_model()
    ha.calls.clear()
    await hm.talk("Doe het licht in Morgen aan", "nl", 3, USER)
    assert ha.calls == [("light.turn_on", "light.two", {})]
    ha.calls.clear()
    await hm.talk("Doe het licht in de keuken morgen aan", "nl", 3, USER)
    assert ha.calls == []  # here it is tomorrow
    await hm.stop()


async def test_two_rooms_in_one_sentence(tmp_path: Path) -> None:
    hm, ha, _clock = await _house(tmp_path, "nl")
    await ha.simulate("light.hall", "off")
    ha.calls.clear()
    await hm.talk("Doe het licht in de keuken en de gang aan", "nl", 3, USER)
    assert {e for _, e, _ in ha.calls} == {LAMP, "light.hall"}
    ha.calls.clear()
    await hm.talk("en niet in de gang", "nl", 3, USER)  # nothing guessed after a command either
    assert ha.calls == []
    await hm.stop()


async def test_what_she_says_fits_what_was_asked(tmp_path: Path) -> None:
    """A door is refused as a door, a scene as a scene; a question says the number; and a command
    is not answered with a piece of the manual."""
    hm, ha, _clock = await _house(tmp_path, "nl")
    ha.calls.clear()
    door = await hm.talk("Doe de deur in de woonkamer open", "nl", 3, USER)
    assert "deur, slot, garage of poort" in door["text"]
    scene = await hm.talk("Zet filmavond aan", "nl", 3, USER)
    assert "scène of script" in scene["text"]
    much = await hm.talk("Zet de verwarming in de slaapkamer op 10 graden", "nl", 3, USER)
    assert "10 °C" in much["text"] and "{" not in much["text"] and much["confirm_do"]
    alarm = await hm.talk("Zet het alarm aan", "nl", 3, USER)
    assert "certificeerde" not in alarm["text"] and len(alarm["text"]) < 160
    assert ha.calls == []
    await hm.stop()


@pytest.mark.parametrize(
    ("lang", "said", "until"),
    [
        ("en", "Never open the curtains before 7 pm", "19:00"),
        ("en", "Never open the curtains before 7:30 a.m.", "07:30"),
        ("en", "Never open the curtains before 12 am", "00:00"),
        ("en", "Never open the curtains before 7", "07:00"),
        ("nl", "Nooit de gordijnen open voor 19.30", "19:30"),
    ],
)
async def test_a_time_with_am_or_pm(tmp_path: Path, lang: str, said: str, until: str) -> None:
    """ "7 pm" was read back as 07:00 (P3-09)."""
    hm, _ha, _clock = await _house(tmp_path, lang)
    rule = parse_rule(said, lang, hm.languages, hm.model)
    assert rule is not None and rule.time_to is not None
    assert rule.time_to.strftime("%H:%M") == until
    await hm.stop()


async def test_with_ai_the_sentence_goes_to_the_ai(tmp_path: Path) -> None:
    """With AI on, "behalve" and "straks" are for the AI, that is told what the home can do; the
    core guesses nothing beside it."""
    hm, ha, _clock = await _house(tmp_path, "nl")
    ai = FakeAI([{"answer": "Dat kan ik alleen meteen doen.", "do": []}])
    await enable(hm, ai)
    ha.calls.clear()
    reply = await hm.talk("Doe het licht in de keuken over 10 minuten aan", "nl", 3, USER)
    assert ha.calls == [] and "alleen meteen" in str(reply["text"])
    assert "only do things right away" in ai.sent[-1][0] + ai.sent[-1][1]
    await hm.stop()
