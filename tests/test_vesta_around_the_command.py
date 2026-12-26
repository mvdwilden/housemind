"""What is said around a command, and talk that starts nothing (E10.43, E10.44; the check of 0.5.1).
In the first 0.5.1 everything after "want" was thrown away, also "maar niet de leeslamp"; "voor de
nacht" was the night light, "we zijn terug van vakantie" was not followed, and "stop de
vakantiestand" put it on. Said here in other words than the lists in the language files."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from housemind.brain.conversation import Conversation
from housemind.world.house_mode import HouseMode
from tests.test_vesta_everyday_words import KITCHEN, USER, _house, _said
from tests.test_vesta_only_what_was_asked import CEILING, HALL, OFF, ON, READING, _lit

NOT_DONE = {
    "nl": [
        "Doe de lampen in de woonkamer uit want het is al laat, maar niet de leeslamp",
        "Doe de lampen in de woonkamer uit want het is al laat maar niet de leeslamp",
        "Doe alle lampen uit want we gaan naar bed, behalve in de gang",
        "Doe het licht in de keuken uit omdat we weg gaan, maar pas over een kwartier",
        "Doe de lampen in de woonkamer uit, de leeslamp is nog nodig",
        "Doe alle lampen uit, in de keuken ben ik nog bezig",
        "Stop met het licht in de keuken uitdoen",
        "Hou eens op met het licht in de keuken uitdoen",
        "Laat mij het licht in de keuken uitdoen",
        "Moet het licht in de keuken uit",
        "Zet de slaapkamer op 19 graden om 7",
    ],
    "en": [
        "Turn off the living room lights because it is late, but not the reading lamp",
        "Turn off the kitchen light since we are leaving, but wait until we are gone",
        "Stop turning off the kitchen light",
        "Set the bedroom to 19 degrees at 7",
        "Turn off the kitchen light in a bit",
        "Turn off all the lights at night",
    ],
    "de": [
        "Mach die Lampen im Wohnzimmer aus, weil es spät ist, aber nicht die Leselampe",
        "Hör auf, das Licht in der Küche auszumachen",
        "Mach das Licht in der Küche aus, weil wir gehen, aber erst in zehn Minuten",
    ],
    "fr": [
        "Éteins les lampes du salon parce qu'il est tard, mais pas la lampe de lecture",
        "Arrête d'éteindre la lumière de la cuisine",
        "Éteins la lumière de la cuisine car on part, mais seulement dans dix minutes",
    ],
}


@pytest.mark.parametrize("lang", list(NOT_DONE))
async def test_what_changes_a_command_is_heard(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    for text in NOT_DONE[lang]:
        await _lit(ha)
        ha.calls.clear()
        reply = await hm.talk(text, lang, 3, USER)
        await hm.settled()
        assert ha.calls == [] and not reply.get("confirm_do"), (text, reply["text"])
    await hm.stop()


DONE = {
    "nl": [
        "Doe het licht in de keuken uit, ik ga zitten",
        "Doe het licht in de keuken uit hoor, we gaan naar buiten",
        "Nou doe het licht in de keuken maar effe uit joh",
        "Goedemorgen Vesta doe het licht in de keuken uit",
        "Ik kan niet slapen, doe het licht in de keuken uit",
        "Ik ga koken doe het licht in de keuken uit",
        "Kan het licht in de keuken uit?",
        "Doe al het licht in de keuken uit svp",
        "Zet het licht in de keuken op 0%",
        "Doe het licht in de keuken uit, ik zie er niks van",
    ],
    "en": [
        "Turn off the kitchen light, I want to sleep",
        "Turn off the kitchen light, thank you so much",
        "Turn off the kitchen light, will you?",
        "Good evening Vesta turn off the kitchen light",
        "Can the light in the kitchen go off?",
    ],
    "de": [
        "Mach das Licht in der Küche aus, wir gehen raus",
        "Mach mal eben das Licht in der Küche aus, vielen Dank",
        "Guten Morgen, mach das Licht in der Küche aus",
        "Kann das Licht in der Küche aus?",
    ],
    "fr": [
        "Éteins la lumière de la cuisine, on va dormir",
        "Éteins la lumière de la cuisine stp, merci beaucoup",
        "Est-ce que tu peux éteindre la lumière de la cuisine ?",
        "Éteignez la lumière de la cuisine",
    ],
}


@pytest.mark.parametrize("lang", list(DONE))
async def test_a_remark_beside_a_command_does_not_stop_it(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    for text in DONE[lang]:
        await _lit(ha)
        assert await _said(hm, ha, text, lang) == [(KITCHEN, OFF, {})], text
    await hm.stop()


NIGHT = {
    "nl": ["Doe alle lampen uit voor de nacht", "Alle lampen uit, nacht!"],
    "en": ["Turn off all the lights for the night"],
    "de": ["Mach alle Lichter für die Nacht aus"],
    "fr": ["Éteins toutes les lumières pour la nuit"],
}


@pytest.mark.parametrize("lang", list(NIGHT))
async def test_for_the_night_is_no_night_light(tmp_path: Path, lang: str) -> None:
    """The whole house: that asks for a yes. The night light by its name is still one lamp."""
    hm, ha = await _house(tmp_path, lang)
    for text in NIGHT[lang]:
        await _lit(ha)
        ha.calls.clear()
        reply = await hm.talk(text, lang, 3, USER)
        await hm.settled()
        assert ha.calls == [] and reply.get("confirm_do"), (text, reply["text"])
    await hm.stop()


NOTHING_STARTS = {
    "nl": [
        "Kun je koken?",
        "Ik moet nog koken",
        "We gaan zo eten",
        "Het eten is echt lekker",
        "Het is hier gezellig",
        "De film is uit",
        "Stop de film",
        "Ik wil op vakantie",
        "De vakantiestand is uit",
        "De oppas gaat naar huis",
        "Op vakantie is het heerlijk",
        "De pauze is voorbij",
        "Pauzeer de muziek",
        "Ik heb pauze",
        "Mijn collega is ziek",
        "Doe het licht op zolder aan",
    ],
    "en": [
        "Can you cook?",
        "The movie is over",
        "Stop the movie",
        "We need a babysitter",
        "Vacation mode is off",
        "Pause the music",
        "My boss is sick",
    ],
    "de": [
        "Kannst du kochen?",
        "Der Film ist vorbei",
        "Stopp den Film",
        "Der Urlaubsmodus ist aus",
        "Mein Chef ist krank",
    ],
    "fr": [
        "Tu peux lire ?",
        "Le film est très bien",
        "Arrête le film",
        "Mon collègue est malade",
    ],
}


@pytest.mark.parametrize("lang", list(NOTHING_STARTS))
async def test_talk_starts_nothing(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    assert hm.world is not None
    await _lit(ha, state="off")
    before = hm.world.modes.mode
    for text in NOTHING_STARTS[lang]:
        assert await _said(hm, ha, text, lang) == [], text
        assert hm.world.modes.mode is before and hm.gate.state.paused_until is None, text
        assert hm.days.notes == {}, text
    await hm.stop()


STARTS = {
    "nl": ["Jongens, eten!", "Hoera, film", "Ik ga nu eerst koken", "Kun je de film starten"],
    "en": ["We're having dinner", "We're watching a movie", "I'm gonna read"],
    "de": ["Ich gehe jetzt lesen", "Film ab!", "Kommt, wir essen"],
    "fr": ["C'est l'heure du film", "On va lire"],
}


@pytest.mark.parametrize("lang", list(STARTS))
async def test_a_moment_in_everyday_words(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    for text in STARTS[lang]:
        await _lit(ha, state="off")
        assert await _said(hm, ha, text, lang) != [], text
    await hm.stop()


MODES = {
    "nl": [
        ("Joepie, we gaan op vakantie", HouseMode.VACATION),
        ("We zijn terug van vakantie", HouseMode.HOME),
        ("Zet de vakantiestand aan", HouseMode.VACATION),
        ("Stop de vakantiestand", HouseMode.HOME),
        ("De oppas is er al", HouseMode.GUESTS),
        ("Haal de gastenstand eraf", HouseMode.HOME),
    ],
    "en": [
        ("We're on vacation now", HouseMode.VACATION),
        ("We're back from vacation", HouseMode.HOME),
        ("Enable vacation mode", HouseMode.VACATION),
        ("Stop vacation mode", HouseMode.HOME),
    ],
    "de": [
        ("Wir fahren jetzt in den Urlaub", HouseMode.VACATION),
        ("Wir sind zurück aus dem Urlaub", HouseMode.HOME),
    ],
    "fr": [
        ("Nous partons en vacances", HouseMode.VACATION),
        ("Nous sommes de retour de vacances", HouseMode.HOME),
        ("Active le mode vacances", HouseMode.VACATION),
        ("Arrête le mode vacances", HouseMode.HOME),
    ],
}


@pytest.mark.parametrize("lang", list(MODES))
async def test_coming_home_and_stopping_a_house_mode(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    assert hm.world is not None
    for text, mode in MODES[lang]:
        await _said(hm, ha, text, lang)
        assert hm.world.modes.mode is mode, text
    await hm.stop()


async def _talked(hm: Any, ha: Any, *said: str) -> list[tuple[str, str]]:
    talk = Conversation()
    ha.calls.clear()
    for text in said:
        await hm.talk(text, "nl", 3, USER, conversation=talk)
        await hm.settled()
    return [(call[1], call[0]) for call in ha.calls]


async def test_in_a_conversation(tmp_path: Path) -> None:
    """Taking it back without a comma, as speech is written down, and saying which room."""
    hm, ha = await _house(tmp_path)
    await _lit(ha, state="off")
    done = await _talked(
        hm, ha, "Doe het licht in de keuken aan", "Dat was niet goed zet dat terug"
    )
    assert done == [(KITCHEN, ON), (KITCHEN, OFF)]
    await _lit(ha)
    done = await _talked(hm, ha, "Doe het licht uit", "De woonkamer bedoel ik")
    assert {e for e, _ in done} == {CEILING, READING}
    await _lit(ha)
    assert await _said(hm, ha, "Doe het licht in de gang uit, ik ga naar de keuken") == [
        (HALL, OFF, {})
    ]
    await hm.stop()


async def test_a_long_story_does_not_keep_the_house_waiting(tmp_path: Path) -> None:
    """The longest sentence the app sends, five hundred letters, is read in a moment."""
    import time

    hm, _ = await _house(tmp_path)
    began = time.perf_counter()
    hm.orb.read("doe het licht in de keuken aan en " * 14 + "nu", "nl")
    assert time.perf_counter() - began < 5.0  # 0.1 s here; a busy computer is slower
    await hm.stop()
