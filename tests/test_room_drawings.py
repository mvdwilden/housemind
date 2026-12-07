"""Which drawing a room gets (E11.55): from the icon in Home Assistant, its name or its role."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from housemind.brain.room_drawings import HA_ICONS, ICON_ROLES, KINDS, SPECIAL, RoomDrawings
from housemind.core.model import Area
from housemind.i18n.catalog import Languages, load_languages
from housemind.knowledge.area_roles import ROLE_ORDER, area_role, role_words

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def languages() -> Languages:
    return load_languages(ROOT / "knowledge" / "languages")


def drawing(languages: Languages, name: str, icon: str | None = None, *aliases: str) -> str:
    area = Area(name.lower().replace(" ", "_"), name, icon=icon, aliases=aliases)
    role = area_role(area, role_words(languages))
    return RoomDrawings(languages).of(area, role)


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        # The rooms the administrator named.
        ("Kleedkamer", "dressing"),
        ("Inloopkast", "dressing"),
        ("Hobbykamer", "hobby"),
        ("Muziekkamer", "music"),
        ("TV-kamer", "tv"),
        ("Tv kamer", "tv"),
        ("SM kamer", "velvet"),
        ("Thuisbioscoop", "cinema"),
        ("Bibliotheek", "library"),
        # And more.
        ("Fitnessruimte", "gym"),
        ("Sauna", "wellness"),
        ("Zwembad", "pool"),
        ("Gameroom", "games"),
        ("Poolkamer", "games"),
        ("Wijnkelder", "bar"),
        ("Kelder", "cellar"),
        ("Zolder", "attic"),
        ("Meterkast", "technical"),
        ("Voorraadkast", "pantry"),
        ("Werkplaats", "workshop"),
        ("Schuur", "workshop"),
        ("Serre", "conservatory"),
        ("Wintertuin", "conservatory"),
        ("Dakterras", "terrace"),
        ("Balkon", "terrace"),
        ("Oprit", "driveway"),
        ("Babykamer", "baby"),
        ("Speelkamer", "child_bedroom"),
        ("Yogaruimte", "calm"),
        ("Hondenkamer", "pets"),
        ("Praktijk", "practice"),
        # Other languages.
        ("Home cinema", "cinema"),
        ("Walk-in closet", "dressing"),
        ("Music room", "music"),
        ("Pool room", "games"),
        ("Swimming pool", "pool"),
        ("Nursery", "baby"),
        ("Playroom", "child_bedroom"),
        ("Heimkino", "cinema"),
        ("Ankleidezimmer", "dressing"),
        ("Weinkeller", "bar"),
        ("Dachboden", "attic"),
        ("Bibliothèque", "library"),
        ("Cave à vin", "bar"),
        ("Grenier", "attic"),
        ("Véranda", "conservatory"),
        # A plain room keeps its own drawing …
        ("Woonkamer", "living"),
        ("Salon", "living"),
        ("Keuken", "kitchen"),
        ("Badkamer zolder", "bathroom"),
        ("Zolder slaapkamer", "bedroom"),
        ("Trap kelder", "hall"),
        ("Voortuin", "outside"),
        ("Garage", "garage"),
        ("Bijkeuken", "utility"),
        # … and a room whose name says nothing gets the one without a purpose.
        ("Kamer 3", "other"),
        ("De Ark", "other"),
        ("Barbara", "other"),
    ],
)
def test_the_name_says_which_drawing(languages: Languages, name: str, kind: str) -> None:
    assert drawing(languages, name) == kind


def test_the_icon_a_person_chose_in_home_assistant_goes_first(languages: Languages) -> None:
    assert drawing(languages, "Kamer 3", "mdi:piano") == "music"
    assert drawing(languages, "Woonkamer", "mdi:bookshelf") == "library"
    assert drawing(languages, "Kamer 3", "mdi:guitar-acoustic") == "music"  # a kind of guitar
    # The icon of a plain room only says it when nothing else does.
    assert drawing(languages, "Kamer 3", "mdi:bed-king-outline") == "bedroom"
    assert drawing(languages, "Muziekkamer", "mdi:sofa") == "music"
    assert drawing(languages, "Keuken", "mdi:home") == "kitchen"


def test_another_name_of_the_room_counts_after_its_own(languages: Languages) -> None:
    assert drawing(languages, "Kamer 3", None, "Muziekkamer") == "music"
    assert drawing(languages, "Bibliotheek", None, "Muziekkamer") == "library"


def test_every_kind_has_words_in_every_language_and_a_drawing(languages: Languages) -> None:
    for code, texts in languages.languages.items():
        for kind in SPECIAL:
            assert texts.get(f"room_drawings.{kind}"), (code, kind)
    assert set(HA_ICONS.values()) <= set(SPECIAL)
    assert set(ICON_ROLES.values()) <= set(ROLE_ORDER)
    lib = ROOT / "frontend" / "src" / "lib"
    special = re.search(
        r"SPECIAL: Record<string, Draw> = \{(.*?)\};", (lib / "roomspecial.ts").read_text(), re.S
    )
    plain = re.search(
        r"DRAWINGS: Record<string, Draw> = \{(.*?)\};", (lib / "roomdrawing.ts").read_text(), re.S
    )
    assert special and plain
    drawn = set(re.findall(r"\b([a-z_]+)\b(?=\s*[,:])", special[1] + plain[1]))
    assert set(KINDS) <= drawn, set(KINDS) - drawn
