"""What HouseMind leaves out for an AI or for Google comes back as the real name (chapter 174,
E10.51, E10.60, E12.23, E15.12).

An administrator heard "iemand" all day, in talks and in the briefings (28-12-2026). The biggest
cause: somebody with "van der" in their surname made "iemand" of every "van" Vesta said."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from housemind.ai.privacy import (
    Book,
    Labels,
    also_names,
    everyday_words,
    label_words,
    nobody_words,
    words_of,
)
from housemind.ai.providers import AIResult
from housemind.ai.voice import without_names
from housemind.brain.names import Names, PlainNames, load_lexicons
from housemind.core.model import Area, Device, Entity, Floor, HouseModel, State
from housemind.ha.adapter import HAUser
from housemind.i18n.catalog import load_languages
from housemind.knowledge.area_roles import ROLE_ORDER
from housemind.parts import own_voice
from housemind.runtime import HouseMind
from tests.test_ai import ROOT, FakeAI, enable, start
from tests.test_flowing_conversation import notices
from tests.test_gemini_voice import house as voice_house
from tests.test_gemini_voice import settled

LANGUAGES = load_languages([ROOT / "knowledge" / "languages"])
VOCABULARY = words_of(LANGUAGES)
EVERYDAY = everyday_words(LANGUAGES)
NOBODY = nobody_words(LANGUAGES)
WORDS = label_words(LANGUAGES, ROLE_ORDER)
ANNA = "Anna van der Berg"


def build(model: HouseModel, *people: str, accounts: tuple[str, ...] = (), **roles: str) -> Labels:
    return Labels.build(
        model,
        roles,
        people,
        VOCABULARY,
        accounts=accounts,
        everyday=EVERYDAY,
        nobody=NOBODY | {"acme"},
        also_names=also_names(LANGUAGES),
        words=WORDS,
    )


def a_house() -> HouseModel:
    model = HouseModel()
    for area_id, name in (("anna", "Slaapkamer Anna"), ("tom", "Slaapkamer Tom"), ("hall", "Hal")):
        model.areas[area_id] = Area(area_id, name)
    model.floors["up"] = Floor("up", "Verdieping Klaartje")
    for entity_id, name, area in (
        ("light.bed", "Slaapkamer Anna Lamp", "anna"),
        ("lock.front", "Voordeur", "hall"),
        ("scene.day", "Dag", None),
        ("scene.off", "Alles uit", None),
        ("sun.sun", "Zon", None),
        ("zone.home", "Thuis", None),
        ("conversation.home_assistant", "Home Assistant", None),
        ("sensor.oven", "Oven", "hall"),
        ("script.klaartje", "Dag Klaartje", None),
    ):
        model.entities[entity_id] = Entity(
            entity_id, f"r-{entity_id}", name, None, area, named_by_person=True
        )
    return model


def names_of(model: HouseModel, *people: str) -> PlainNames:
    names = Names(model, load_lexicons([ROOT / "knowledge"]))
    names.reset(list(people), {})
    return PlainNames(names, "nl")


ROLES = {"anna": "bedroom", "tom": "bedroom", "hall": "hall"}


# -- the voice --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "said",
    [
        "De lampen van de keuken zijn uit.",
        "Vandaag kostte stroom een deel van de dag meer.",
        "De lampen boven de eettafel zijn aan, en het tablet ook.",
    ],
)
def test_an_ordinary_word_is_never_someone(said: str) -> None:
    """ "van" of a surname, "boven" of an account and the tablet's own account."""
    labels = build(a_house(), ANNA, accounts=("Acme Tablet", "tablet boven"), **ROLES)
    who = [ANNA, "Acme Tablet"]
    assert without_names(said, labels, "iemand", "iemands", {}, who) == said


@pytest.mark.parametrize(
    ("said", "without", "with_names"),
    [
        ("Anna van der Berg is thuis.", "Iemand is thuis.", "Anna is thuis."),
        ("Goedemorgen, Anna. Het regent.", "Goedemorgen. Het regent.", None),
        ("Het licht in de slaapkamer van Anna is aan.", "Het licht in de slaapkamer is aan.", None),
        ("De telefoon van Anna is leeg.", "De telefoon van iemand is leeg.", None),
        ("Mevrouw Berg belt.", "Mevrouw iemand belt.", "Mevrouw iemand belt."),
    ],
)
def test_first_names_only_after_a_yes_and_never_a_surname(
    said: str, without: str, with_names: str | None
) -> None:
    labels = build(a_house(), ANNA, **ROLES)
    rooms = {"Slaapkamer Anna": "slaapkamer", "Slaapkamer Tom": "slaapkamer", "Hal": "hal"}
    assert without_names(said, labels, "iemand", "iemands", rooms, [ANNA]) == without
    heard = without_names(said, labels, "iemand", "iemands", rooms, [ANNA], True)
    assert heard == (with_names or said)


# -- out, and back ----------------------------------------------------------------------------


def test_every_label_comes_back_as_the_real_name() -> None:
    model = a_house()
    labels = build(model, ANNA, "Anna", "Tom", **ROLES)
    names = names_of(model, ANNA, "Tom")
    said = "Anna, het licht in Slaapkamer Anna is aan en Voordeur en Verdieping Klaartje zijn open."
    sent = labels.pseudonymise(said)
    assert not any(n in sent for n in ("Anna", "Klaartje", "Voordeur")), sent
    assert "[" not in sent
    back = labels.restore(sent, names)
    assert back.startswith("Anna, het licht in de slaapkamer van Anna is aan en de voordeur")
    assert "Verdieping Klaartje" in back and not labels.unreadable(back)
    lock = next(label for label, (entity, _) in labels.apart.items() if entity == "lock.front")
    assert labels.entity_id(lock) is None  # an AI can name it, and do nothing with it


def test_a_person_is_one_person_and_says_the_first_name() -> None:
    labels = build(a_house(), ANNA, "Anna", "Tom de Wit", "Tom Bakker", **ROLES)
    assert labels.pseudonymise("Anna") == labels.pseudonymise(ANNA)
    assert labels.restore(labels.pseudonymise(ANNA), {}) == "Anna"
    assert labels.restore(labels.pseudonymise("Tom Bakker"), {}) == "Tom Bakker"  # there are two


@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("In de bedroom_1 brandt licht.", "In de slaapkamer van Anna brandt licht."),
        ("De bedroom_1 is warm.", "De slaapkamer van Anna is warm."),
        ("Een light_1 zie ik niet.", "Een lamp in de slaapkamer van Anna zie ik niet."),
        ("In slaapkamer 2 brandt niets.", "In de slaapkamer van Tom brandt niets."),
        ("Het is in slaapkamer 2 graden warmer.", "Het is in slaapkamer 2 graden warmer."),
        ("Lamp 1 is aan.", "de lamp in de slaapkamer van Anna is aan."),
    ],
)
def test_a_name_brings_its_own_article_and_a_rewritten_label_counts(
    written: str, read: str
) -> None:
    """An AI made "slaapkamer 1" of bedroom_1, and "een de oven in de keuken" was heard."""
    model = a_house()
    labels = build(model, ANNA, "Tom", **ROLES)
    assert labels.restore(written, names_of(model, ANNA, "Tom")) == read


def test_a_room_without_its_person_has_no_small_word_left() -> None:
    model = HouseModel()
    model.areas["t"] = Area("t", "Kamer van Tom")
    model.areas["h"] = Area("h", "Hobbyhoek van Emma")
    names = names_of(model, "Tom", "Emma")
    assert (names.get("area:t"), names.get("area:h")) == ("de kamer", "de Hobbyhoek")


def test_french_keeps_its_de() -> None:
    labels = build(a_house(), **ROLES)
    assert labels.restore("le mur de bedroom_1", {"area:anna": "la chambre"}) == (
        "le mur de la chambre"
    )


def test_what_was_left_out_of_a_question_comes_back_in_its_answer_only() -> None:
    labels, book = build(a_house()), Book()
    sent = labels.pseudonymise("Kan de droger 2400 watt aan? Mail a@b.nl of bel 2400.", book)
    assert sent == "Kan de droger number_1 watt aan? Mail email_1 of bel number_1."
    assert labels.restore("Ja, number_1 watt mag.", {}, book) == "Ja, 2400 watt mag."
    assert labels.unreadable(labels.restore("Ja, number_1 watt mag.", {}, Book()))
    key = "abcdefghijklmnopqrstuvwxyz012345"
    assert key not in labels.pseudonymise(key, book) and key not in book.kept.values()


def test_a_count_of_housemind_itself_is_no_code() -> None:
    labels = build(a_house(), ANNA)
    assert labels.own_words("Zelf gedaan: 2406 keer, voor Anna.") == (
        "Zelf gedaan: 2406 keer, voor resident_1."
    )
    assert "0612345678" not in labels.own_words("Bel 0612345678.")


def test_everyday_words_stay_and_a_lock_never_does() -> None:
    """A scene "Dag" and a zone "Thuis" made "de hele [device]" of the whole day."""
    labels = build(a_house(), **ROLES)
    said = "Ik kan de hele dag thuis op de zon leven: alles uit, zegt Home Assistant. En de oven?"
    assert labels.pseudonymise(said) == said
    assert "voordeur" not in labels.pseudonymise("Staat de voordeur open?").lower()
    assert "Klaartje" not in labels.pseudonymise("Zet Dag Klaartje aan")


def test_a_word_that_is_a_first_name_too_never_stays() -> None:
    """A scene "Max" may be about a child nobody told HouseMind about."""
    model = a_house()
    model.entities["scene.max"] = Entity("scene.max", "r-m", "Max", named_by_person=True)
    model.entities["sensor.mark"] = Entity("sensor.mark", "r-k", "Mark", named_by_person=True)
    labels = build(model, "Mark de Wit")
    sent = labels.pseudonymise("Zet Max aan. Waar is mark?")
    assert "max" not in sent.lower() and "mark" not in sent.lower(), sent
    assert labels.known_words("Kamer Max") == "Kamer [name]"


def test_an_account_that_is_nobody() -> None:
    labels = build(a_house(), accounts=("Acme Tablet", "tablet boven", "Tablet Emma"))
    assert {n for n, _ in labels.people} == {"Emma"}


def test_a_dishwasher_is_a_word_and_a_camera_is_not() -> None:
    model = a_house()
    model.devices["d"] = Device("d", "Vaatwasser", "hall")
    for entity_id in ("binary_sensor.dishwasher_door", "switch.dishwasher"):
        model.entities[entity_id] = Entity(entity_id, f"r-{entity_id}", None, "d", "hall")
    model.devices["f"] = Device("f", "Achterdeur", "hall")
    model.entities["binary_sensor.back"] = Entity("binary_sensor.back", "r-b", None, "f", "hall")
    model.devices["cam"] = Device("cam", "Camera", "hall")
    model.entities["camera.hall"] = Entity("camera.hall", "r-c", "Camera", "cam", "hall")
    sent = build(model, **ROLES).pseudonymise("Camera, Achterdeur en Vaatwasser")
    assert "camera" not in sent.lower() and "deur" not in sent.lower()
    assert sent.endswith("Vaatwasser")


# -- in the running house -----------------------------------------------------------------------


async def test_accounts_of_home_assistant_itself_are_nobody(tmp_path: Path) -> None:
    hm, _, ha = await start(tmp_path)
    ha.users_list += [
        HAUser("sys", "Koppeling boven", False, system_generated=True),
        HAUser("tab", "Tablet keuken", False),
    ]
    await hm._refresh_labels()
    called = {n for n, _ in hm.ai.labels.people}
    assert "Emma" in called and not called & {"boven", "Koppeling", "Tablet", "keuken"}
    await hm.stop()


async def test_the_answer_says_who_and_what_and_a_choice_still_counts(tmp_path: Path) -> None:
    hm, _, _ = await start(tmp_path)
    who = hm.ai.labels.pseudonymise("Emma")
    room = hm.ai.labels.area("hobby")
    fake = FakeAI(
        [
            {"answer": f"{who} is in {room}, bij de light_999."},
            {"answer": f"{who} is in {room}."},
            {"answer": "Goed.", "reply": f"Vraag het {who}"},
        ]
    )
    await enable(hm, fake)
    # A label that is not of this house is never read out.
    assert not (await hm.ask("Waar is Emma?", "nl", "demo-user-1"))["ok"]
    answer = await hm.ask("Waar is Emma?", "nl", "demo-user-1")
    assert answer["ok"] and answer["message"].startswith("Emma is in de Hobbyhoek."), answer
    data = json.loads(fake.sent[0][1].removeprefix("<data>\n").removesuffix("\n</data>"))
    assert "only_you_home" not in data["house"]  # three are home
    told = await hm.ai.ask(
        "die laatste",
        "nl",
        {},
        {},
        conversation={
            "turns": [],
            "asked": {"kind": "ai", "text": "Wie?", "choices": ["Niemand", "Vraag het Emma"]},
        },
    )
    assert told.reply == "Vraag het Emma"
    await hm.stop()


async def test_alone_at_home_the_ai_knows_it_is_you(tmp_path: Path) -> None:
    """Who asks is known: "Wie ben ik?" is answered with the name, which itself stays home
    (28-12-2026: "een naam heb ik niet voor je"). And alone at home, who is seen is "you"."""
    hm, clock, ha = await start(tmp_path)
    assert hm.world is not None
    for entity_id in [e for e in hm.world.states if e.startswith("person.")][1:]:
        gone = State(entity_id, "not_home", {}, clock.now())
        ha.states[entity_id] = hm.world.states[entity_id] = gone
    person = hm._people[0]
    hm._people[0] = replace(person, home=True)
    hm.world.heads.clear()
    assert hm.world.people_shown(clock.now()) == (1, False)
    who = hm.ai.labels.person(person.name)
    assert who is not None
    fake = FakeAI([{"answer": f"Jij bent {who}."}, {"answer": "Geen idee."}])
    await enable(hm, fake)
    said = await hm.ask("Wie ben ik?", "nl", person.user_id)
    data = json.loads(fake.sent[0][1].removeprefix("<data>\n").removesuffix("\n</data>"))
    assert data["house"]["only_you_home"] is True and data["house"]["you_talk_to"] == who
    assert person.name not in fake.sent[0][1] and said["message"] == f"Jij bent {person.name}."
    await hm.ask("Wie ben ik?", "nl", None)  # a wall tablet: nobody in particular
    data = json.loads(fake.sent[1][1].removeprefix("<data>\n").removesuffix("\n</data>"))
    assert "you_talk_to" not in data["house"] and "only_you_home" not in data["house"]
    await hm.stop()


class FormAI(FakeAI):
    """An AI that holds itself to the form, and refuses one that is not closed – as Claude."""

    forms = True

    def __init__(self, replies: list[Any]) -> None:
        super().__init__(replies)
        self.given: list[dict[str, Any] | None] = []

    async def complete(
        self,
        system: str,
        user: str,
        model: str,
        max_tokens: int,
        form: dict[str, Any] | None = None,
    ) -> AIResult:
        self.given.append(form)
        if form is not None and form.get("additionalProperties") is not False:
            return AIResult(ok=False, error="http_400")
        return await super().complete(system, user, model, max_tokens)


PERSONA = {"name": "Vesta", "formal": False, "sentences": 2, "moment": "by_itself"}


async def _says(hm: HouseMind, text: str) -> str | None:
    names = PlainNames(hm.names, "nl")
    return await hm.ai.vesta(PERSONA, [{"kind": "other", "facts": {"text": text}}], "nl", names)


async def test_vestas_own_sentence_is_taken_at_once_and_names_everyone(tmp_path: Path) -> None:
    """Every morning the AI refused the form (http 400), and the second try came too late."""
    hm, _, _ = await start(tmp_path)
    who = hm.ai.labels.pseudonymise("Emma")
    fake = FormAI(
        [
            {"text": f"Kijk, {who} is er. Er ging 2406 keer iets aan."},
            {"text": "Kijk, iemand is er."},
        ]
    )
    await enable(hm, fake)
    said = await _says(hm, "Emma is thuis. 2406 keer iets gedaan.")
    assert said == "Kijk, Emma is er. Er ging 2406 keer iets aan."
    assert [form is not None for form in fake.given] == [True]  # once, and taken
    assert "Emma" not in fake.sent[0][1]
    assert await _says(hm, "Emma is weer weg.") is None  # it made "someone" of Emma: her own words
    await hm.stop()


async def test_the_weekly_report_has_its_numbers(tmp_path: Path) -> None:
    hm, _, _ = await start(tmp_path)
    fake = FormAI([{"text": "Ik heb zelf 2406 keer ingegrepen."}])
    await enable(hm, fake)
    said = await hm.ai.report_words(["Zelf gedaan: 2406 keer."], [], "nl", hm.names)
    assert said == "Ik heb zelf 2406 keer ingegrepen." and "[number]" not in fake.sent[0][1]
    await hm.stop()


# -- first names aloud, after a yes of its own ----------------------------------------------------


async def test_it_asks_once_whether_first_names_may_go_along(tmp_path: Path) -> None:
    hm, _, _, google = await voice_house(tmp_path)
    person = hm._people[0].name
    first = person.split()[0]
    await notices(hm)
    assert own_voice.TALK_TOPIC in hm._raised and own_voice.NAMES_TOPIC not in hm._raised
    await own_voice.answer_talk(hm, "demo-user-1", False)
    await notices(hm)
    assert own_voice.NAMES_TOPIC in hm._raised  # never two questions at a time
    google.said.clear()
    await hm.gemini.say(f"{person} is thuis.", "nl")
    await settled(hm)
    assert google.said[0][0] == "Iemand is thuis."
    await own_voice.answer_names(hm, "demo-user-1", True)
    await notices(hm)
    assert own_voice.NAMES_TOPIC not in hm._raised and hm.gemini.config.names_by == "demo-user-1"
    google.said.clear()
    await hm.gemini.say(f"{person} is thuis.", "nl")
    await settled(hm)
    assert f"{first} is thuis." in [text for text, _, _ in google.said]
    assert await hm.forget_me("demo-user-1")
    assert hm.gemini.says_names and hm.gemini.config.names_by is None
    await hm.stop()


async def test_a_no_to_names_stays_a_no(tmp_path: Path) -> None:
    hm, _, _, _ = await voice_house(tmp_path)
    await own_voice.answer_talk(hm, "demo-user-1", False)
    await own_voice.answer_names(hm, "demo-user-1", False)
    await notices(hm)
    assert own_voice.NAMES_TOPIC not in hm._raised and not hm.gemini.says_names
    # Chosen without the yes: nothing goes yet.
    hm.gemini.config.names = True
    assert not hm.gemini.says_names
    await hm.gemini.consent("demo-user-1", True)
    assert hm.gemini.says_names
    await hm.gemini.consent("demo-user-1", False)
    assert not hm.gemini.config.names and hm.gemini.config.names_at is None
    await hm.stop()
