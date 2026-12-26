"""Vesta does what was asked, and nothing more (E10.43, E10.44, E10.48; final check of 0.5.0:
R3-P1-08 and R3-P1-12). "Wat gaan we eten?" put the kitchen light on, "Wanneer gaan we op
vakantie?" put the house on vacation, "Alle lampen in de keuken uit" was about the whole house,
"de leeslamp in de woonkamer" about every lamp there, and what she did not follow ("over vijf
minuutjes", "maar laat de keuken aan") she left out. Each test fails on 0.5.0."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from housemind.core.model import Area, Entity, State
from housemind.world.house_mode import HouseMode
from tests.test_vesta_everyday_words import DIMS, EVENING, KITCHEN, USER, _house, _said

CEILING, READING = "light.living_ceiling", "light.living_reading"
HALL = "light.hall"
BEDROOM, CHILD = "light.bedroom", "light.bedroom_child"
ON, OFF = "light.turn_on", "light.turn_off"
EVERY = (CEILING, READING, KITCHEN, BEDROOM, "light.hall", "light.bathroom")


async def _lit(ha: Any, lamps: tuple[str, ...] = EVERY, state: str = "on") -> None:
    for lamp in lamps:
        await ha.simulate(lamp, state, dict(ha.states[lamp].attributes))


# -- a question, "not" and what was: nothing starts (R3-P1-08) ---------------------------------

NO_MOMENT = {
    "nl": [
        "Wat gaan we eten?",
        "Wat gaan we eten",
        "Wie gaat er koken?",
        "Ik ga nu niet lezen",
        "Geen film vanavond",
        "Heb je die film gezien?",
        "Straks een film",
        "Gisteren film gekeken",
        "Koken is leuk",
        "Ben je ziek?",
        "Ik ben niet ziek",
        "Ben ik morgen vrij?",
        "Is het filmavond?",  # as the manual says it
    ],
    "en": [
        "What are we cooking?",
        "I'm not reading now",
        "Who is cooking tonight?",
        "No movie tonight",
        "Did you see the movie?",
        "Movie tomorrow",
        "I am not sick",
        "Are you sick?",
        "Is it film night?",
    ],
    "de": [
        "Was gibt es zu essen?",
        "Ich will nicht lesen",
        "Wer will heute kochen?",
        "Kein Film heute",
        "Später ein Film",
        "Ich bin nicht krank",
        "Bist du krank?",
        "Ist heute Filmabend?",
    ],
    "fr": [
        "Qui va cuisiner ?",
        "Pas de film ce soir",
        "Tu as vu le film ?",
        "Je ne veux pas lire",
        "Demain un film",
        "Je ne suis pas malade",
        "Es-tu malade ?",
        "C'est soirée film ?",
    ],
}


@pytest.mark.parametrize("lang", list(NO_MOMENT))
async def test_talking_about_it_starts_no_moment(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    await _lit(ha, state="off")
    assert hm.world is not None
    for text in NO_MOMENT[lang]:
        assert await _said(hm, ha, text, lang) == [], text
        assert hm.days.notes == {}, text
    await hm.stop()


A_MOMENT = {
    "nl": ["Film", "We gaan film kijken", "Tijd om te lezen", "Ik ga nu lezen", "Vesta, koken!"],
    "en": ["Movie", "We are watching a movie", "Time to read", "Cooking in the kitchen"],
    "de": ["Film", "Wir schauen einen Film", "Zeit zum Lesen", "Kochen in der Küche"],
    "fr": ["Film", "On regarde un film", "Je vais lire", "Cuisiner dans la cuisine"],
}


@pytest.mark.parametrize("lang", list(A_MOMENT))
async def test_a_moment_still_starts_when_you_say_it(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    for text in A_MOMENT[lang]:
        await _lit(ha, state="off")
        await ha.simulate("cover.living_curtain", "open", {"current_position": 100})
        assert await _said(hm, ha, text, lang) != [], text
    await hm.stop()


NO_MODE = {
    "nl": [
        "Wanneer gaan we op vakantie?",
        "Wanneer gaan we op vakantie",
        "We gaan niet op vakantie",
        "Morgen gaan we op vakantie",
        "Mijn zus is op vakantie",
        "Vorig jaar waren we op vakantie",
        "Komt er vanavond oppas?",
        "Er komt geen oppas",
        "Heb je pauze?",
        "Is de auto vol om 7:00?",
    ],
    "en": [
        "When are we on vacation?",
        "We are not on vacation",
        "My sister is on vacation",
        "Is the babysitter coming tonight?",
        "The babysitter is coming tomorrow",
    ],
    "de": [
        "Wann sind wir im Urlaub?",
        "Wir sind nicht im Urlaub",
        "Meine Schwester ist im Urlaub",
        "Kommt heute der Babysitter?",
    ],
    "fr": [
        "Quand est-ce qu'on est en vacances ?",
        "On n'est pas en vacances",
        "Ma sœur est en vacances",
        "La baby-sitter arrive demain",
    ],
}


@pytest.mark.parametrize("lang", list(NO_MODE))
async def test_talking_about_it_changes_no_house_mode(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    assert hm.world is not None
    before = hm.world.modes.mode
    for text in NO_MODE[lang]:
        said = await _said(hm, ha, text, lang)
        assert hm.world.modes.mode is before and hm.gate.state.paused_until is None, text
        assert said == [], text
    await hm.stop()


MODES = {
    "nl": [
        ("We gaan op vakantie", HouseMode.VACATION),
        ("Vakantiestand uit", HouseMode.HOME),
        ("We gaan vandaag op vakantie!", HouseMode.VACATION),
        ("Hoi Vesta, we zijn weer thuis", HouseMode.HOME),
        ("De oppas komt er nu aan", HouseMode.GUESTS),
        ("Zet de gastenstand uit", HouseMode.HOME),
        ("Zet de vakantiestand aan", HouseMode.VACATION),
    ],
    "en": [
        ("We are going on vacation", HouseMode.VACATION),
        ("Turn vacation mode off", HouseMode.HOME),
        ("We have guests", HouseMode.GUESTS),
        ("We are back home", HouseMode.HOME),
    ],
    "de": [
        ("Wir fahren in den Urlaub", HouseMode.VACATION),
        ("Urlaubsmodus aus", HouseMode.HOME),
        ("Wir haben Gäste", HouseMode.GUESTS),
        ("Wir sind wieder zu Hause", HouseMode.HOME),
    ],
    "fr": [
        ("Nous partons en vacances", HouseMode.VACATION),
        ("Éteins le mode vacances", HouseMode.HOME),
        ("Nous avons des invités", HouseMode.GUESTS),
        ("Nous sommes rentrés", HouseMode.HOME),
    ],
}


@pytest.mark.parametrize("lang", list(MODES))
async def test_the_house_mode_when_you_say_so(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    assert hm.world is not None
    for text, mode in MODES[lang]:
        await _said(hm, ha, text, lang)
        assert hm.world.modes.mode is mode, text
    await hm.stop()


async def test_she_says_how_the_house_mode_works(tmp_path: Path) -> None:
    """Not sure enough: nothing changes, and she says what to say."""
    hm, ha = await _house(tmp_path)
    assert hm.world is not None
    before = hm.world.modes.mode
    reply = await hm.talk("Morgen gaan we op vakantie", "nl", 3, USER)
    assert "niets veranderd" in reply["text"] and "vakantiestand aan" in reply["text"]
    reply = await hm.talk("Vanavond oppas", "nl", 3, USER)
    assert "niets veranderd" in reply["text"] and "gastenstand aan" in reply["text"]
    assert hm.world.modes.mode is before and ha.calls == []
    await hm.stop()


async def test_taking_it_back_still_works_after_not_good(tmp_path: Path) -> None:
    """ "Niet" about something else is no "do not undo"."""
    hm, ha = await _house(tmp_path)
    await ha.simulate(KITCHEN, "off")
    from housemind.brain.conversation import Conversation

    talk = Conversation()
    await hm.talk("Doe het licht in de keuken aan", "nl", 3, USER, conversation=talk)
    await hm.settled()
    assert ha.states[KITCHEN].state == "on"
    await hm.talk("Dat was niet goed, zet dat terug", "nl", 3, USER, conversation=talk)
    await hm.settled()
    assert ha.states[KITCHEN].state == "off"
    await hm.stop()


# -- a named room or lamp goes before "all" (R3-P1-12) ----------------------------------------

ALL_HERE = {
    "nl": [
        "Doe alle lampen in de woonkamer uit",
        "Alle lichten uit in de woonkamer",
        "Alles uit in de woonkamer",
    ],
    "en": [
        "Turn off all the lights in the living room",
        "Turn everything off in the living room",
        "Everything off in the living room",
    ],
    "de": ["Mach alle Lampen im Wohnzimmer aus", "Alles aus im Wohnzimmer"],
    "fr": ["Éteins toutes les lumières du salon", "Éteins tout dans le salon"],
}


@pytest.mark.parametrize("lang", list(ALL_HERE))
async def test_all_of_a_room_is_only_that_room(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    for text in ALL_HERE[lang]:
        await _lit(ha)
        done = await _said(hm, ha, text, lang)
        assert {(d, a) for d, a, _ in done} == {(CEILING, OFF), (READING, OFF)}, text
    await hm.stop()


async def test_all_of_a_floor_is_only_that_floor(tmp_path: Path) -> None:
    hm, ha = await _house(tmp_path)
    await _lit(ha)
    done = await _said(hm, ha, "Doe alle lampen boven uit")
    assert {d for d, _, _ in done} == {BEDROOM, "light.bathroom"}
    await _lit(ha)
    whole = await hm.talk("Doe alle lampen uit", "nl", 3, USER)
    steps = {s.entity_id for s in hm.orb.pending[whole["confirm_do"]].steps}
    assert {KITCHEN, CEILING, BEDROOM} <= steps  # without a place: the whole house, after a yes
    await hm.stop()


ONE_LAMP = {
    "nl": [
        ("Doe de leeslamp in de woonkamer uit", READING),
        ("Doe de leeslamp uit", READING),
        ("Leeslamp uit in de woonkamer", READING),
        ("Doe de plafondlamp woonkamer uit", CEILING),
        ("Doe het nachtlampje uit", CHILD),
    ],
    "en": [
        ("Turn off the reading lamp in the living room", READING),
        ("Turn off the reading lamp", READING),
        ("Turn the ceiling light in the living room off", CEILING),
    ],
    "de": [
        ("Mach die Leselampe im Wohnzimmer aus", READING),
        ("Schalte die Leselampe aus", READING),
        ("Mach die Deckenleuchte im Wohnzimmer aus", CEILING),
    ],
    "fr": [
        ("Éteins le plafonnier du salon", CEILING),
        ("Éteins la lampe de lecture du salon", READING),
    ],
}


@pytest.mark.parametrize("lang", list(ONE_LAMP))
async def test_a_lamp_by_its_name_is_only_that_lamp(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    for text, lamp in ONE_LAMP[lang]:
        await _lit(ha, (*EVERY, CHILD))
        done = await _said(hm, ha, text, lang)
        assert [(d, a) for d, a, _ in done] == [(lamp, OFF)], (text, done)
    await hm.stop()


async def test_two_lamps_by_their_names(tmp_path: Path) -> None:
    hm, ha = await _house(tmp_path)
    floor = Entity("light.floor", "r-floor", "Staande lamp", area_id="living", platform="hue")
    ha.model.entities[floor.entity_id] = floor
    ha.states[floor.entity_id] = State(floor.entity_id, "on", DIMS, EVENING)
    await hm._refresh_model()
    await _lit(ha)
    done = await _said(hm, ha, "Doe de leeslamp en de staande lamp uit")
    assert {d for d, _, _ in done} == {READING, "light.floor"}
    await _lit(ha, (*EVERY, "light.floor"))
    assert {d for d, _, _ in await _said(hm, ha, "Doe de staande lamp uit")} == {"light.floor"}
    await _lit(ha, (*EVERY, "light.floor"))
    done = await _said(hm, ha, "Doe de lampen in de woonkamer uit")
    assert {d for d, _, _ in done} == {CEILING, READING, "light.floor"}  # the kind: all of them
    # In the hall there is no reading lamp: she does not take the one of another room for it.
    await _lit(ha, (*EVERY, "light.floor"))
    assert await _said(hm, ha, "Doe de leeslamp in de gang en de keuken uit") == []
    await hm.stop()


async def test_a_question_about_one_lamp(tmp_path: Path) -> None:
    hm, ha = await _house(tmp_path)
    await _lit(ha, state="off")
    await _lit(ha, (CEILING,))
    reply = await hm.talk("Is de leeslamp in de woonkamer aan?", "nl", 3, USER)
    assert "leeslamp" in reply["text"] and "uit" in reply["text"], reply["text"]
    assert "plafond" not in reply["text"]
    await hm.stop()


async def test_the_bedroom_of_someone(tmp_path: Path) -> None:
    """ "De slaapkamer van Robin" is the room called Slaapkamer Robin."""
    hm, ha = await _house(tmp_path)
    ha.model.areas["robin"] = Area("robin", "Slaapkamer Robin")
    own = Entity("light.robin", "r-robin", "Lamp", area_id="robin", platform="hue")
    ha.model.entities[own.entity_id] = own
    ha.states[own.entity_id] = State(own.entity_id, "on", DIMS, EVENING)
    await hm._refresh_model()
    for text in ("Doe het licht in de slaapkamer van Robin uit", "Doe Slaapkamer Robin uit"):
        await _lit(ha, (*EVERY, "light.robin"))
        assert [d for d, _, _ in await _said(hm, ha, text)] == ["light.robin"], text
    await _lit(ha, (*EVERY, "light.robin"))
    assert [d for d, _, _ in await _said(hm, ha, "Doe de slaapkamerlamp uit")] == [BEDROOM]
    await hm.stop()


# -- a word she does not follow: nothing, and she says which (R3-P1-12) ------------------------

NOT_FOLLOWED = {
    "nl": [
        ("Doe het licht in de keuken over vijf minuutjes uit", "minuutjes"),
        ("Doe het licht in de keuken uit voordat ik ga slapen", "voordat"),
        ("Doe het licht in de keuken uit voor het slapen gaan", "slapen"),
        ("Doe zondag het licht in de keuken uit", "zondag"),
        ("Doe het licht in de keuken een tijdje uit", "tijdje"),
        ("Doe de keukenlamp en de koelkast uit", "koelkast"),
        ("Doe het licht en de koelkast in de keuken uit", "koelkast"),
        ("Doe alle lampen uit maar laat de keuken aan", ""),
        ("Doe alle lampen uit maar de keuken", "maar"),
        ("Het licht in de keuken gaat steeds vanzelf uit", ""),
        ("Ik heb het licht in de keuken al uit gedaan", ""),
        ("Het licht in de keuken ging gisteren zomaar uit", ""),
        ("De lamp in de keuken is uit", ""),
    ],
    "en": [
        ("Turn off the kitchen light at ten", "ten"),
        ("Turn off the kitchen light on Sunday", "sunday"),
        ("Turn off the kitchen light at bedtime", "bedtime"),
        ("Turn off the kitchen light in case nobody is home", "case"),
        ("Turn off all lights but the kitchen", "but"),
        ("Turn off all the lights other than the kitchen", "other than"),
        ("The kitchen light keeps turning off", ""),
        ("I already turned off the kitchen light", ""),
        ("The kitchen light went off yesterday", ""),
    ],
    "de": [
        ("Mach das Licht in der Küche um zehn aus", "zehn"),
        ("Mach das Licht in der Küche aus, bevor ich schlafen gehe", "bevor"),
        ("Mach das Licht in der Küche am Sonntag aus", "sonntag"),
        ("Mach das Licht in der Küche abends aus", "abends"),
        ("Das Licht in der Küche geht ständig von selbst aus", ""),
        ("Ich habe das Licht in der Küche schon aus gemacht", ""),
    ],
    "fr": [
        ("Éteins la lumière de la cuisine dimanche", "dimanche"),
        ("Éteins la lumière de la cuisine le soir", "soir"),
        ("La lumière de la cuisine est encore éteinte", ""),
        ("Il fait 2 degrés de trop dans la chambre", ""),
    ],
}


@pytest.mark.parametrize("lang", list(NOT_FOLLOWED))
async def test_half_understood_is_not_done(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    for text, word in NOT_FOLLOWED[lang]:
        await _lit(ha)
        ha.calls.clear()
        reply = await hm.talk(text, lang, 3, USER)
        await hm.settled()
        assert ha.calls == [] and not reply.get("confirm_do"), (text, reply["text"])
        assert word in str(reply["text"]).lower(), (text, reply["text"])
    await hm.stop()


STILL_DONE = {
    "nl": [
        "Het is al zo donker, doe het licht in de keuken aan",
        "Ik wil graag dat het licht in de keuken aan gaat",
        "Zou je het licht in de keuken even aan kunnen doen?",
        "Mag het licht in de keuken nu aan",
        "Doe nu meteen het licht in de keuken aan, dankjewel",
        "Vesta, doe jij het licht in de keuken eens aan",
    ],
    "en": [
        "It is so dark here, turn on the kitchen light",
        "I want the kitchen light on",
        "Could you turn the kitchen light on for me please",
    ],
    "de": [
        "Es ist so dunkel hier, mach das Licht in der Küche an",
        "Ich möchte das Licht in der Küche an haben",
        "Kannst du mir bitte das Licht in der Küche anmachen",
    ],
    "fr": [
        "Il fait sombre ici, allume la lumière de la cuisine",
        "Je voudrais la lumière de la cuisine allumée",
        "Peux-tu allumer la lumière de la cuisine s'il te plaît",
    ],
}


@pytest.mark.parametrize("lang", list(STILL_DONE))
async def test_the_words_around_a_command_do_not_stop_it(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    for text in STILL_DONE[lang]:
        await ha.simulate(KITCHEN, "off")
        done = await _said(hm, ha, text, lang)
        assert [(d, a) for d, a, _ in done] == [(KITCHEN, ON)], (text, done)
    await hm.stop()


async def test_a_fridge_only_after_a_yes(tmp_path: Path) -> None:
    """She knows the fridge, but what keeps the food good she does not switch off at once."""
    fridge = Entity("switch.fridge", "r-fridge", "Koelkast", area_id="kitchen", platform="x")
    hm, ha = await _house(tmp_path, more=[(fridge, State("switch.fridge", "on", {}, EVENING))])
    ha.calls.clear()
    reply = await hm.talk("Zet de koelkast uit", "nl", 3, USER)
    assert ha.calls == [] and reply["confirm_do"], reply["text"]
    await hm.stop()


SAID_AROUND = {
    "nl": [
        "Doe het licht in de keuken aan want het is donker",
        "Zou je misschien het licht in de keuken aan willen doen?",
        "Schakel de verlichting in de keuken in",
        "Hé Vesta, doe jij even het licht in de keuken aan?",
        "Doe het licht bij het aanrecht in de keuken aan",
        "Doe het licht in de keuken aan omdat ik straks ga koken",
    ],
    "en": [
        "Turn on the kitchen light because it is dark",
        "Would you mind turning on the kitchen light",
        "Turn on the light over the sink in the kitchen",
    ],
    "de": [
        "Mach das Licht in der Küche an, weil es dunkel ist",
        "Mach das Licht über der Spüle in der Küche an",
    ],
    "fr": [
        "Allume la lumière de la cuisine car il fait sombre",
        "Rallume la lumière de la cuisine",
    ],
}


@pytest.mark.parametrize("lang", list(SAID_AROUND))
async def test_a_reason_a_courtesy_and_where_a_lamp_stands(tmp_path: Path, lang: str) -> None:
    """Why someone wants it, "misschien" and "bij het aanrecht" are no part of what has to be
    done, and no words she does not follow: the kitchen has one lamp."""
    hm, ha = await _house(tmp_path, lang)
    for text in SAID_AROUND[lang]:
        await ha.simulate(KITCHEN, "off")
        assert await _said(hm, ha, text, lang) == [(KITCHEN, ON, {})], text
    await hm.stop()
