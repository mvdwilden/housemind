"""When, why and who (E3.43, E10.43, E10.44; the second reviewer of 0.5.1). "Gaat het regenen, doe
dan …" is for later, "…, de baby slaapt" only says why, "…, die bij het raam staat" says which one,
and "alles uit, maar laat de gang maar aan" keeps the hall on: it went off, and only it did. "Ik
neem even pauze" is their own break, and "de hond is ziek" makes no sick day."""

from __future__ import annotations

from pathlib import Path

import pytest

from housemind.world.house_mode import HouseMode
from tests.test_vesta_around_the_command import _lit
from tests.test_vesta_everyday_words import USER, _house

NOTHING = {
    "nl": [
        # What has to stay as it is
        "Alle lampen uit, maar laat de gang maar aan",
        "Alle lampen uit maar doe de gang maar weer aan",
        "Doe de lampen beneden uit, maar laat de keuken nog maar aan",
        "Doe de lampen uit, de grote is nodig",
        # Which one
        "Doe de lamp in de woonkamer uit, die bij het raam staat",
        # When
        "Gaat het regenen, doe dan het licht in de keuken uit",
        "Is de film afgelopen, doe dan het licht in de keuken uit",
        "Slaapt iedereen, doe dan het licht in de keuken uit",
        "Eenmaal thuis, doe het licht in de keuken uit",
        # Said to someone else
        "Ik zei tegen Tim: doe het licht in de keuken uit",
    ],
    "en": [
        "Turn everything off, and the hall, leave that on",
        "Turn off the living room light, the one by the window",
        "Should it rain, turn off the kitchen light",
        "Upon leaving, turn off the kitchen light",
        "Come midnight, turn off the kitchen light",
        "The moment I'm gone, turn off the kitchen light",
        "I told him to turn off the kitchen light",
        "Pause the movie",
    ],
    "de": [
        "Mach die Lampe im Wohnzimmer aus, die auf dem Tisch steht",
        "Regnet es, mach das Licht in der Küche aus",
        "Ist der Film zu Ende, mach das Licht in der Küche aus",
        "Kommt jemand, mach das Licht in der Küche aus",
        "Mist, das Essen",
    ],
    "fr": [
        "Éteins tout, et le couloir, laisse-le allumé",
        "S'il pleut, éteins la lumière de la cuisine",
        "Dès qu'on part, éteins la lumière de la cuisine",
        "Une fois le film fini, éteins la lumière de la cuisine",
        "En rentrant, éteins la lumière de la cuisine",
        "Je suis dans la cuisine",
        "Eh bien, quel film",
    ],
}


@pytest.mark.parametrize("lang", list(NOTHING))
async def test_for_later_or_with_an_exception_she_does_nothing(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    for text in NOTHING[lang]:
        await _lit(ha)
        ha.calls.clear()
        reply = await hm.talk(text, lang, 3, USER)
        await hm.settled()
        assert ha.calls == [] and not reply.get("confirm_do"), (text, reply["text"])
    await hm.stop()


WHY = {
    "nl": [
        "Doe het licht in de keuken uit, de zon schijnt al",
        "Doe het licht in de keuken uit, Eva slaapt",
        "De kinderen slapen, doe het licht in de keuken uit",
        "Is goed, doe het licht in de keuken maar uit",
        "Doe het licht in de keuken uit, dat is zuiniger",
    ],
    "en": [
        "Turn off the kitchen light, the dog wants to go out",
        "Turn off the kitchen light, nobody's in there",
        "Could you be a love and turn off the kitchen light?",
    ],
    "de": [
        "Mach das Licht in der Küche aus, der Postbote kommt",
        "Mach das Licht in der Küche aus, meine Frau schläft",
        "Mach das Licht in der Küche aus, das ist mir zu hell",
    ],
    "fr": [
        "Éteins la lumière de la cuisine, les voisins nous voient",
        "S'il te plaît, éteins la lumière de la cuisine",
        "Je n'y vois rien, éteins la lumière de la cuisine",
    ],
}


@pytest.mark.parametrize("lang", list(WHY))
async def test_a_reason_changes_nothing(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    for text in WHY[lang]:
        await _lit(ha)
        ha.calls.clear()
        reply = await hm.talk(text, lang, 3, USER)
        await hm.settled()
        assert [c[:2] for c in ha.calls] == [("light.turn_off", "light.kitchen")], (text, reply)
    await hm.stop()


OWN = {
    "nl": ["Ik neem even pauze", "Tijd voor pauze", "De hond is ziek", "De badkamer is vrij"],
    "en": ["Let's take a break", "I'm off to bed", "I'm off, bye!", "The dog is sick"],
    "de": ["Ich mache jetzt Pause", "Lass uns eine Pause machen", "Das Bad ist jetzt frei"],
    "fr": ["Je fais une pause", "Le chat est malade", "Le bruit me rend malade"],
}
DAYS = {
    "nl": ("Onze dochter is ziek", "sick"),
    "en": ("I'm off today", "day_off"),
    "de": ("Ich habe heute frei", "day_off"),
    "fr": ("Je suis malade", "sick"),
}


@pytest.mark.parametrize("lang", list(OWN))
async def test_their_break_is_not_hers_and_a_dog_has_no_sick_day(tmp_path: Path, lang: str) -> None:
    hm, _ha = await _house(tmp_path, lang)
    for text in OWN[lang]:
        await hm.talk(text, lang, 3, USER)
        assert hm.gate is not None and hm.gate.state.paused_until is None, text
        assert hm.days.notes == {}, text
        assert hm.world is not None and hm.world.modes.mode is HouseMode.HOME, text
    said, kind = DAYS[lang]
    await hm.talk(said, lang, 3, USER)
    assert [k for k, _ in hm.days.notes.values()] == [kind]
    await hm.stop()


async def test_two_devices_in_two_rooms(tmp_path: Path) -> None:
    """ "Doe de tv en de lamp in de keuken uit": the television, in the living room, stayed on and
    she did not say so."""
    hm, ha = await _house(tmp_path, "nl")
    tv = next(e for e in ha.states if e.startswith("media_player."))
    for text in ("Doe de tv en het licht in de keuken uit", "Het licht in de keuken uit en de tv"):
        await _lit(ha)
        await ha.simulate(tv, "on")
        ha.calls.clear()
        reply = await hm.talk(text, "nl", 3, USER)
        await hm.settled()
        assert {c[1] for c in ha.calls} == {tv, "light.kitchen"}, (text, reply["text"])
    await hm.stop()


async def test_she_asks_which_room_and_hears_where_they_are(tmp_path: Path) -> None:
    from housemind.brain.conversation import Conversation

    hm, ha = await _house(tmp_path, "nl")
    await _lit(ha)
    ha.calls.clear()
    chat = Conversation()
    assert (await hm.talk("Doe het licht uit", "nl", 3, USER, conversation=chat))["choices"]
    await hm.talk("Ik ben in de keuken aan het koken", "nl", 3, USER, conversation=chat)
    await hm.settled()
    assert [c[:2] for c in ha.calls] == [("light.turn_off", "light.kitchen")]
    await hm.stop()
