"""What an AI in the cloud never gets (E12.9, E12.17, E15.4; audit P1-17): a name somebody gave,
whatever it looks like. Only words HouseMind has in its own lists go along; what it does not know
can be a name. Each test fails on 0.4.58."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from housemind.ai.privacy import (
    Labels,
    OwnNames,
    device_facts,
    entity_facts,
    load_own_names,
    words_of,
)
from housemind.core.model import Area, Device, Entity, Floor, HouseModel, State
from housemind.i18n.catalog import load_languages
from housemind.parts.ha_changes import daily_words

ROOT = Path(__file__).resolve().parents[1]
LANGUAGES = load_languages([ROOT / "knowledge" / "languages"])
OWN = load_own_names([ROOT / "knowledge"])


def labels(model: HouseModel | None = None, *people: str) -> Labels:
    return Labels.build(
        model or HouseModel(),
        {},
        people,
        words_of(LANGUAGES),
        tuple(daily_words(LANGUAGES, "street_ends")),
        OWN,
    )


@pytest.mark.parametrize(
    ("name", "sent"),
    [
        ("Sofietje", None),
        ("Kamer van Sofietje", "Kamer van [name]"),
        ("kamer lotje", "kamer [name]"),
        ("Boekenhoek", None),  # "boeken" is in no list: rather not sent than a name
        ("Atelier", "Atelier"),
        ("Cuarto Lucía", None),
        ("Dormitorio Lucía", "Dormitorio [name]"),
        ("山山の部屋", None),
        ("Hobbykamer 2", "Hobbykamer 2"),
    ],
)
def test_of_a_room_only_words_housemind_knows(name: str, sent: str | None) -> None:
    """Also for a child without a phone, whom nobody told HouseMind about."""
    assert labels().known_words(name) == sent


def test_another_name_of_a_room_and_a_floor_stay_home() -> None:
    model = HouseModel()
    model.floors["f"] = Floor("f", "Verdieping Klaartje")
    model.areas["a"] = Area("a", "Zolder", "f", ("Pietjes hol",))
    said = labels(model).pseudonymise("Is het warm in Pietjes hol en op Verdieping Klaartje?")
    assert "Piet" not in said and "Klaar" not in said and "room_1" in said


@pytest.mark.parametrize(
    ("person", "question", "sent"),
    [
        ("Anna Smit", "Annas lamp en Anna's bed", "resident_1 lamp en resident_1's bed"),
        ("Bo de Wit", "Waar is Bo?", "Waar is resident_1?"),
        ("Šárka Nová", "Kde je Šárka?", "Kde je resident_1?"),
        ("Жанна Дуб", "Где Жанна?", "Где resident_1?"),
        ("noor bakker", "waar is noor", "waar is resident_1"),
        ("川川 山山", "山山さんはどこ", "resident_1さんはどこ"),
        ("Hélène", "où est Hélène", "où est resident_1"),
    ],
)
def test_a_name_in_any_script_and_any_form(person: str, question: str, sent: str) -> None:
    assert labels(None, person).pseudonymise(question) == sent


def test_a_name_that_is_a_plain_word_leaves_that_word_alone() -> None:
    """Someone called "Den" or "An": the word in a sentence stays, the name goes."""
    out = labels(None, "Den Hall").pseudonymise("Is Den home? Light in the den, please")
    assert out == "Is resident_1 home? Light in the den, please"


@pytest.mark.parametrize(
    "said",
    [
        "Dorpsstraat 12",
        "dorpsstraat 12a",
        "Achterweg 3",
        "12 High Street",
        "12 rue de la Paix",
        "Schillerstraße 44",
        "Lange Kade 5",
        "AA:BB:CC:DD:EE:FF",
        "fe80::1c2d:3e4f",
        "2001:0db8:85a3:0000:0000:8a2e:0370:7334",
        "192.168.1.20",
    ],
)
def test_an_address_in_the_question_stays_home(said: str) -> None:
    out = labels().pseudonymise(f"Ik woon op {said}, wat nu?")
    assert "[address]" in out and "12" not in out and "AA" not in out


@pytest.mark.parametrize(
    "said",
    [
        "Wij zijn weg 3 dagen",
        "Zet over 10 minuten de lamp op 40 procent",
        "Is het om 7:30 of 07:30:00 licht?",
        "Ben onderweg 10 minuten",
        "Turn on 2 lamps on the terrace",
        "Doe 5 lampen uit",
    ],
)
def test_a_plain_question_stays_as_it_is(said: str) -> None:
    assert labels().pseudonymise(said) == said


def _entity(platform: str, name: str, maker: str | None = None) -> tuple[HouseModel, Entity]:
    model = HouseModel()
    if maker is not None:
        model.devices["d"] = Device("d", "Box", manufacturer=maker)
    entity = Entity(
        "switch.x",
        "r",
        name,
        device_id="d" if maker is not None else None,
        platform=platform,
        original_name=name,
    )
    model.entities["switch.x"] = entity
    return model, entity


@pytest.mark.parametrize(
    ("platform", "maker", "goes"),
    [
        ("template", None, False),
        ("command_line", None, False),
        ("esphome", "Espressif", False),
        ("mqtt", "", False),
        ("mqtt", "IKEA", True),
        ("zha", "IKEA", True),
        ("esphome", "Apollo", True),
    ],
)
def test_a_name_people_typed_themselves(platform: str, maker: str | None, goes: bool) -> None:
    """A template's name is somebody's own, whatever Home Assistant calls it."""
    model, entity = _entity(platform, "Kachel Riet", maker)
    facts = entity_facts(model, labels(model), entity)
    assert ("name" in facts) is goes


def test_a_standing_somebody_made_and_the_name_of_an_automation() -> None:
    now = datetime(2026, 12, 25, tzinfo=UTC)
    state = State("climate.x", "heat", {"preset_mode": "Truusje slaapt"}, now)
    assert "Truusje" not in str(device_facts("climate.x", state))
    eco = State("climate.x", "heat", {"preset_mode": "eco"}, now)
    assert device_facts("climate.x", eco)["preset_mode"] == "eco"
    model = HouseModel()
    model.entities["automation.x"] = Entity("automation.x", "r", "Nachtlamp Fientje")
    said = labels(model).pseudonymise("De automatisering ‘Nachtlamp Fientje’ staat uit")
    assert "Fientje" not in said


def test_a_missing_list_is_no_reason_to_send_more() -> None:
    """Without the file nothing is known of integrations: only what a person named is held
    back then, as before."""
    assert not OwnNames().named(*_entity("template", "Kachel Riet"))
    assert OWN.named(*_entity("template", "Kachel Riet"))
