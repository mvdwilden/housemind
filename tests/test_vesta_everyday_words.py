"""Vesta understands the words people really use (E10.43, E10.44, E10.48; final check of 0.5.0:
R3-P1-09, R3-P1-10, R3-P1-11). Without an AI "keukenlamp" was a word she did not know, "Hallo"
was the room Hal, and "20% omhoog" put a lamp at 50% down to 20%. Each test fails on 0.5.0 as it
was checked."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import yaml

from housemind.brain.conversation import Conversation
from housemind.brain.rules import parse_rule
from housemind.core.clock import SimulatedClock
from housemind.core.model import Area, Entity, State
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths

ROOT = Path(__file__).resolve().parents[1]
EVENING = datetime(2026, 12, 7, 20, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))
USER = "demo-user-1"
KITCHEN, BEDROOM, LIVING = "light.kitchen", "light.bedroom", "light.living_ceiling"
CURTAIN, VALVE = "cover.living_curtain", "climate.bedroom"
ON, OFF, WARM = "light.turn_on", "light.turn_off", "climate.set_temperature"
SHUT = "cover.close_cover"
DIMS = {"supported_color_modes": ["brightness"]}


async def _house(
    tmp_path: Path, lang: str = "nl", rooms: dict[str, str] | None = None, more: Any = ()
) -> tuple[HouseMind, Any]:
    clock = SimulatedClock(EVENING.astimezone(UTC))
    ha = load_demo_house("family_home", clock, lang).ha
    for area_id, name in (rooms or {}).items():
        found = ha.model.areas.get(area_id)
        ha.model.areas[area_id] = replace(found, name=name) if found else Area(area_id, name)
    for entity, state in more:
        ha.model.entities[entity.entity_id] = entity
        ha.states[entity.entity_id] = state
    ha.exposed = None
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set())
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,?,?,?)",
        (USER, "Resident 1", 3, json.dumps({}), clock.now().isoformat()),
    )
    await hm._refresh_people()
    return hm, ha


async def _said(hm: HouseMind, ha: Any, text: str, lang: str = "nl") -> list[tuple[Any, ...]]:
    before = len(ha.calls)
    await hm.talk(text, lang, 3, USER)
    await hm.settled()
    return [(call[1], call[0], call[2]) for call in ha.calls[before:]]


# -- a room and a kind of device in one word --------------------------------------------------

ONE_WORD: dict[str, list[tuple[str, str, str]]] = {
    "nl": [
        ("Doe de keukenlamp aan", KITCHEN, ON),
        ("Doe het keukenlicht aan", KITCHEN, ON),
        ("Doe de keukenlampen aan", KITCHEN, ON),
        ("Keukenverlichting aan", KITCHEN, ON),
        ("Zet de slaapkamerlamp aan", BEDROOM, ON),
        ("Kun je de keukenlamp even aandoen?", KITCHEN, ON),
        ("Doe de keuken-lamp aan", KITCHEN, ON),
        ("Doe de woonkamergordijnen dicht", CURTAIN, SHUT),
    ],
    "de": [
        ("Mach die Küchenlampe an", KITCHEN, ON),
        ("Schalte das Küchenlicht ein", KITCHEN, ON),
        ("Schlafzimmerlampe an", BEDROOM, ON),
        ("Mach die Wohnzimmervorhänge zu", CURTAIN, SHUT),
    ],
    "en": [("Turn on the kitchen light", KITCHEN, ON), ("Kitchenlight on", KITCHEN, ON)],
    "fr": [("Allume la lampe de la cuisine", KITCHEN, ON)],
}  # fmt: skip


@pytest.mark.parametrize("lang", ONE_WORD)
async def test_a_room_and_a_device_in_one_word(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    for text, device, action in ONE_WORD[lang]:
        for lamp in (KITCHEN, BEDROOM):
            await ha.simulate(lamp, "off")
        await ha.simulate(CURTAIN, "open")
        done = await _said(hm, ha, text, lang)
        assert [(d, a) for d, a, _ in done] == [(device, action)], (text, done)
    await hm.stop()


async def test_a_question_in_one_word(tmp_path: Path) -> None:
    hm, ha = await _house(tmp_path)
    await ha.simulate(KITCHEN, "on")
    said = (await hm.talk("Is de keukenlamp aan?", "nl", 3, USER))["text"]
    assert "de lamp in de keuken is aan" in said
    await hm.stop()


async def test_a_lamp_called_that_goes_before_the_room(tmp_path: Path) -> None:
    """A lamp someone named Keukenlamp is that one lamp, not every lamp of the kitchen."""
    own = Entity("light.k2", "r-k2", "Keukenlamp", area_id="kitchen", platform="hue")
    hm, ha = await _house(tmp_path, more=[(own, State("light.k2", "off", DIMS, EVENING))])
    await ha.simulate(KITCHEN, "off")
    assert [d for d, _, _ in await _said(hm, ha, "Doe de keukenlamp aan")] == ["light.k2"]
    await ha.simulate("light.k2", "off")
    done = {d for d, _, _ in await _said(hm, ha, "Doe de keukenlampen aan")}
    assert done == {KITCHEN, "light.k2"}
    await hm.stop()


async def test_a_word_that_is_really_unknown_stays_unknown(tmp_path: Path) -> None:
    """Taken apart only when both parts are known: never guessed (E10.43)."""
    hm, ha = await _house(tmp_path)
    await ha.simulate(KITCHEN, "off")
    for text in ("Doe de keukenmachine aan", "Doe de keukenkoelkast aan", "Doe de blurplamp aan"):
        assert await _said(hm, ha, text) == [], text
    await hm.stop()


# -- a room only by its whole name ------------------------------------------------------------


async def test_hello_is_no_room(tmp_path: Path) -> None:
    hm, ha = await _house(tmp_path, rooms={"hall": "Hal"})
    for text in ("Hallo Vesta, doe het licht in de keuken aan", "Hallo, doe de keukenlamp aan"):
        await ha.simulate(KITCHEN, "off")
        await ha.simulate("light.hall", "off")
        assert [d for d, _, _ in await _said(hm, ha, text)] == [KITCHEN], text
    # … and the hall itself is still understood, also in one word.
    await ha.simulate("light.hall", "off")
    assert [d for d, _, _ in await _said(hm, ha, "Doe de hallamp aan")] == ["light.hall"]
    await ha.simulate("light.hall", "off")
    assert [d for d, _, _ in await _said(hm, ha, "Doe het licht in de hal aan")] == ["light.hall"]
    await hm.stop()


async def test_no_short_room_or_device_in_a_longer_word(tmp_path: Path) -> None:
    """In any house and language: "Bad" is not in "bedankt" or "Badeschaum", "Bar" not in
    "alstublieft barst"; and a lamp called Hal is not in "Hallo"."""
    hal = Entity("light.h2", "r-h2", "Hal", area_id="living", platform="hue")
    hm, ha = await _house(
        tmp_path, rooms={"hall": "Bar"}, more=[(hal, State("light.h2", "off", DIMS, EVENING))]
    )
    await ha.simulate(KITCHEN, "off")
    done = await _said(hm, ha, "Hallo, doe de barbecue uit en zet de keuken aan")
    assert "light.h2" not in [d for d, _, _ in done] and "light.hall" not in [d for d, _, _ in done]
    assert hm.orb.read("Doe het licht in de barkast aan", "nl").areas == []
    assert hm.orb.read("Doe het licht in de bar aan", "nl").areas == ["hall"]
    await hm.stop()


async def test_half_past_ten_is_no_hall(tmp_path: Path) -> None:
    """A house rule read the same way: "half elf" is not the room Hal, and "de hallamp" is."""
    hm, _ha = await _house(tmp_path, rooms={"hall": "Hal"})
    for text, scope in (
        ("Nooit de lampen aan na half elf", ("house", "*")),
        ("Nooit de hallamp aan na 23:00", ("area", "hall")),
        ("Nooit het licht in de hal aan na 23:00", ("area", "hall")),
        ("Nooit de keukenlamp aan na 23:00", ("area", "kitchen")),
    ):
        rule = parse_rule(text, "nl", hm.languages, hm.model)
        assert rule is not None and (rule.scope_type, rule.scope_id) == scope, text
    await hm.stop()


# -- up and down, from how it is now ----------------------------------------------------------

UP_DOWN: dict[str, list[tuple[str, str, str, dict[str, Any]]]] = {
    "nl": [
        ("Zet het licht in de keuken 20% omhoog", KITCHEN, ON, {"brightness_pct": 70}),
        ("Zet de keukenlamp 20% omlaag", KITCHEN, ON, {"brightness_pct": 30}),
        ("Zet het licht in de keuken 20% hoger", KITCHEN, ON, {"brightness_pct": 70}),
        ("Zet het licht in de keuken omhoog naar 60%", KITCHEN, ON, {"brightness_pct": 60}),
        ("Dim het licht in de keuken met 20%", KITCHEN, ON, {"brightness_pct": 30}),
        ("Dim het licht in de keuken 20%", KITCHEN, ON, {"brightness_pct": 20}),
        ("Zet het licht in de keuken wat omlaag", KITCHEN, ON, {"brightness_pct": 25}),
        ("Zet de verwarming in de slaapkamer 2 graden omhoog", VALVE, WARM, {"temperature": 20.0}),
        ("Zet de verwarming in de slaapkamer 1 graad omlaag", VALVE, WARM, {"temperature": 17.0}),
        ("Zet de verwarming in de slaapkamer omhoog", VALVE, WARM, {"temperature": 19.0}),
    ],
    "en": [
        ("Turn the kitchen light up 20%", KITCHEN, ON, {"brightness_pct": 70}),
        ("Turn the kitchen light down by 20 percent", KITCHEN, ON, {"brightness_pct": 30}),
        ("Turn the kitchen light down to 20%", KITCHEN, ON, {"brightness_pct": 20}),
        ("Turn the bedroom heating up 2 degrees", VALVE, WARM, {"temperature": 20.0}),
    ],
    "de": [
        ("Stelle das Licht in der Küche 20 % höher", KITCHEN, ON, {"brightness_pct": 70}),
        ("Dreh die Heizung im Schlafzimmer 2 Grad hoch", VALVE, WARM, {"temperature": 20.0}),
        ("Dreh die Heizung im Schlafzimmer 1 Grad runter", VALVE, WARM, {"temperature": 17.0}),
    ],
    "fr": [
        ("Monte la lumière de la cuisine de 20 %", KITCHEN, ON, {"brightness_pct": 70}),
        ("Baisse le chauffage de la chambre de 1 degré", VALVE, WARM, {"temperature": 17.0}),
    ],
}  # fmt: skip


@pytest.mark.parametrize("lang", UP_DOWN)
async def test_up_and_down_count_from_now(tmp_path: Path, lang: str) -> None:
    hm, ha = await _house(tmp_path, lang)
    for text, device, action, data in UP_DOWN[lang]:
        await ha.simulate(KITCHEN, "on", {**ha.states[KITCHEN].attributes, "brightness": 128})
        attributes = {**ha.states[VALVE].attributes, "temperature": 18.0}
        await ha.simulate(VALVE, "heat", attributes)
        done = await _said(hm, ha, text, lang)
        assert done == [(device, action, data)], (text, done)
    await hm.stop()


async def test_a_shutter_a_part_up_or_down(tmp_path: Path) -> None:
    """ "20% omhoog" is that much more open; "40% dicht" stays 60% open, and without a number it
    goes all the way."""
    blind = Entity(
        "cover.k", "r-k", "Rolluik", area_id="kitchen", platform="x", device_class="shutter",
        capabilities={}, supported_features=15,
    )  # fmt: skip
    state = State("cover.k", "open", {"current_position": 50, "supported_features": 15}, EVENING)
    hm, ha = await _house(tmp_path, more=[(blind, state)])
    for text, action, data in (
        ("Zet het rolluik in de keuken 20% omhoog", "cover.set_cover_position", {"position": 70}),
        ("Zet het rolluik in de keuken 20% omlaag", "cover.set_cover_position", {"position": 30}),
        ("Doe het rolluik in de keuken 40% dicht", "cover.set_cover_position", {"position": 60}),
        ("Doe het rolluik in de keuken omhoog", "cover.open_cover", {}),
    ):
        await ha.simulate("cover.k", "closed", state.attributes)
        await ha.simulate("cover.k", "open", state.attributes)
        if not data:
            await ha.simulate("cover.k", "closed", {**state.attributes, "current_position": 0})
        assert await _said(hm, ha, text) == [("cover.k", action, data)], text
    await hm.stop()


async def test_a_bit_brighter_after_a_percentage(tmp_path: Path) -> None:
    """ "Iets feller" after "op 40%" is one step, not 40% more."""
    hm, ha = await _house(tmp_path)
    talk = Conversation()
    for text, pct in (("Zet het licht in de keuken op 40%", 40), ("iets feller", 65)):
        before = len(ha.calls)
        await hm.talk(text, "nl", 3, USER, conversation=talk)
        await hm.settled()
        assert [c[2] for c in ha.calls[before:]] == [{"brightness_pct": pct}], text
    await hm.stop()


async def test_darker_puts_no_lamp_on(tmp_path: Path) -> None:
    hm, ha = await _house(tmp_path)
    await ha.simulate(KITCHEN, "off")
    assert await _said(hm, ha, "Zet het licht in de keuken 20% omlaag") == []
    await hm.stop()


# -- after the independent check of the repairs ---------------------------------------------------

TWO_THINGS = {
    "nl": [
        "Doe de keukenlamp uit en de slaapkamerlamp aan",
        "Doe de keukenlamp uit en laat de slaapkamerlamp aan",
        "Zet de keukenlamp op 30% en de slaapkamerlamp op 60%",
        "Doe het licht in de keuken uit en de verwarming in de slaapkamer op 20 graden",
        "Doe het licht in de keuken uit en de gordijnen in de woonkamer dicht",
    ],
    "en": [
        "Turn off the kitchen light and turn on the bedroom light",
        "Turn the kitchen light off, turn the bedroom light on",
    ],
    "de": ["Mach das Licht in der Küche aus und im Schlafzimmer an"],
    "fr": ["Éteins la lumière de la cuisine et allume celle de la chambre"],
}


@pytest.mark.parametrize("lang", list(TWO_THINGS))
async def test_two_things_in_one_sentence(tmp_path: Path, lang: str) -> None:
    """Without an AI one action was read, and every room in the sentence got it: the lamp that had
    to stay on went off. Now nothing happens, and she says to ask one by one (E10.43)."""
    hm, ha = await _house(tmp_path, lang)
    said = yaml.safe_load((ROOT / "knowledge" / "vesta" / f"{lang}.yaml").read_text())["orb_two"]
    ways = [way.split("{")[0] for ways in said.values() for way in ways]
    for text in TWO_THINGS[lang]:
        before = len(ha.calls)
        answer = await hm.talk(text, lang, 3, USER)
        await hm.settled()
        assert ha.calls[before:] == [], text
        assert any(answer["text"].startswith(way) for way in ways), (text, answer["text"])
    await hm.stop()


ONE_THING = [
    ("Doe het licht in de keuken en de slaapkamer uit", {KITCHEN, BEDROOM}),
    ("Doe de keukenlamp en de slaapkamerlamp aan", {KITCHEN, BEDROOM}),
    ("Dim de keuken en de slaapkamer naar 30%", {KITCHEN, BEDROOM}),
    ("Doe de keukenlamp aan en op 40%", {KITCHEN}),
]


async def test_one_thing_for_two_rooms_is_still_done(tmp_path: Path) -> None:
    hm, ha = await _house(tmp_path)
    for lamp in (KITCHEN, BEDROOM):
        await ha.simulate(lamp, "on", {**DIMS, "brightness": 200})
    for text, lamps in ONE_THING:
        assert {c[0] for c in await _said(hm, ha, text)} == lamps, text
    await hm.stop()


WARMTH = {
    "nl": ["Zet de temperatuur in de slaapkamer omlaag", "Temperatuur omlaag in de slaapkamer"],
    "en": ["Lower the temperature in the bedroom", "Turn the temperature in the bedroom down"],
    "de": ["Mach die Temperatur im Schlafzimmer runter"],
    "fr": ["Baisse la température de la chambre"],
}


@pytest.mark.parametrize("lang", list(WARMTH))
async def test_the_temperature_is_no_curtain(tmp_path: Path, lang: str) -> None:
    """ "Omlaag" closed the shutter of the bedroom, in every version so far."""
    hm, ha = await _house(tmp_path, lang)
    for text in WARMTH[lang]:
        done = await _said(hm, ha, text, lang)
        assert [c[:2] for c in done] == [(VALVE, WARM)], (text, done)
    await hm.stop()


async def test_the_heating_down_to_a_number(tmp_path: Path) -> None:
    hm, ha = await _house(tmp_path, "en")
    done = await _said(hm, ha, "Turn the heating in the bedroom down to 16", "en")
    assert [(c[0], c[1], c[2]["temperature"]) for c in done] == [(VALVE, WARM, 16.0)]
    await hm.stop()


MORE_OR_SMALL = {
    "nl": [
        ("Bureaulamp", "Doe het bureaulampje aan"),
        ("Vloerlamp", "Doe de vloerlampen aan"),
        ("Kerstboom", "Doe de kerstboomverlichting aan"),
    ],
    "en": [("Lantern", "Turn on the lanterns")],
    "de": [("Stehlampe", "Mach die Stehlampen an")],
    "fr": [("Lampadaire", "Allume les lampadaires")],
}


@pytest.mark.parametrize("lang", list(MORE_OR_SMALL))
async def test_a_device_as_more_than_one_or_a_small_one(tmp_path: Path, lang: str) -> None:
    """Whole words only, and "het bureaulampje" was a word she did not know."""
    for i, (name, text) in enumerate(MORE_OR_SMALL[lang]):
        lamp = Entity("light.own", "r-own", name, area_id="living")
        hm, ha = await _house(
            tmp_path / str(i), lang, more=[(lamp, State("light.own", "off", DIMS, EVENING))]
        )
        assert [c[:2] for c in await _said(hm, ha, text, lang)] == [("light.own", ON)], text
        rule = parse_rule(
            {"nl": "Nooit", "en": "Never turn on", "de": "Nie", "fr": "N'allume jamais"}[lang]
            + text.split(" ", 1 if lang != "en" else 2)[-1].join((" ", " "))
            + {"nl": "", "en": "", "de": "einschalten", "fr": ""}[lang],
            lang,
            hm.languages,
            hm.model,
        )
        assert rule is not None and rule.scope_id == "light.own", (text, rule)
        await hm.stop()


async def test_a_room_by_its_longer_word(tmp_path: Path) -> None:
    """ "Im Badezimmer", and the room is called "Bad"; "hallway" for "Hall"."""
    for lang, rooms, text in (
        ("de", {"bathroom": "Bad"}, "Mach das Licht im Badezimmer an"),
        ("en", None, "Turn on the hallway light"),
    ):
        hm, ha = await _house(tmp_path / lang, lang, rooms)
        where = {hm.names.area_of(c[0]) for c in await _said(hm, ha, text, lang)}
        assert where == {"bathroom" if lang == "de" else "hall"}, text
        await hm.stop()


NOT_FOR_THE_HOUSE = {
    "nl": [
        "Nooit het nachtlampje aan na 23 uur",
        "Nooit licht aan na half elf",
        "Nooit licht aan als wij slapen",
        "Nooit licht aan in het weekend",
    ],
    "en": ["Never turn on the bunk light after 11 pm"],
    "de": ["Nie das Licht im Wintergarten nach 23 Uhr einschalten"],
    "fr": ["N'allume jamais la veilleuse après 23 heures"],
}


@pytest.mark.parametrize("lang", list(NOT_FOR_THE_HOUSE))
async def test_a_word_she_does_not_know_makes_no_rule_for_the_house(
    tmp_path: Path, lang: str
) -> None:
    """A rule about one lamp she does not know held for every lamp of the house, all day."""
    hm, _ = await _house(tmp_path, lang)
    for text in NOT_FOR_THE_HOUSE[lang]:
        assert not hm.understand_rule(text, lang)["ok"], text
    if lang == "nl":
        for text, scope in {
            "Nooit de lampen aan voor 7:00": "house",
            "Nooit de gordijnen open voor 7:00": "house",
            "Nooit warmer dan 21 graden": "house",
            "Nooit de hele nacht de lampen in de keuken uit": None,
            "Nooit de lampen in de keuken aan na 22.30 uur": "area",
        }.items():
            made = hm.understand_rule(text, lang)
            assert (made["rule"].scope_type if made["ok"] else None) == scope, text
    await hm.stop()


# -- what 0.4.58 did understand ---------------------------------------------------------------


async def test_the_only_lamp_of_a_room_by_any_word(tmp_path: Path) -> None:
    """ "Plafondlicht", "keukentafellamp": no name here, but the kitchen has one lamp. A room with
    two: she does not guess which, and says that she does not know the word."""
    hm, ha = await _house(tmp_path)
    for text in ("Doe het plafondlicht in de keuken aan", "Doe de keukentafellamp aan"):
        await ha.simulate(KITCHEN, "off")
        assert await _said(hm, ha, text) == [(KITCHEN, ON, {})], text
    second = Entity("light.k2", "r-k2", "Keukenkast", area_id="kitchen", platform="hue")
    hm, ha = await _house(
        tmp_path / "two", more=[(second, State("light.k2", "off", DIMS, EVENING))]
    )
    await ha.simulate(KITCHEN, "off")
    for word in ("plafondlicht", "keukentafellamp"):
        said = (await hm.talk(f"Doe {word} in de keuken aan", "nl", 3, USER))["text"]
        assert f"‘{word}’" in said and not ha.calls, word
    await hm.stop()


@pytest.mark.parametrize(
    "text",
    [
        "Mach die Badezimmerlampe an",
        "Mach das Badezimmerlicht an",
        "Mach die Deckenlampe im Bad an",
    ],
)
async def test_a_long_word_for_a_room_in_one_word(tmp_path: Path, text: str) -> None:
    hm, ha = await _house(tmp_path, "de", rooms={"bathroom": "Bad"})
    await ha.simulate("light.bathroom", "off")
    assert [d for d, _, _ in await _said(hm, ha, text, "de")] == ["light.bathroom"]
    await hm.stop()


async def test_a_small_room(tmp_path: Path) -> None:
    hm, ha = await _house(tmp_path)
    await ha.simulate(KITCHEN, "off")
    assert await _said(hm, ha, "Doe het licht in het keukentje aan") == [(KITCHEN, ON, {})]
    await hm.stop()


async def test_and_that_lamp_too(tmp_path: Path) -> None:
    """The next sentence of a conversation, with the room and the lamp in one word."""
    hm, ha = await _house(tmp_path)
    talk = Conversation()
    for lamp in (KITCHEN, BEDROOM):
        await ha.simulate(lamp, "on")
    await hm.talk("Doe de keukenlamp uit", "nl", 3, USER, conversation=talk)
    await hm.settled()
    before = len(ha.calls)
    await hm.talk("En de slaapkamerlamp ook", "nl", 3, USER, conversation=talk)
    await hm.settled()
    assert [(c[1], c[0]) for c in ha.calls[before:]] == [(BEDROOM, OFF)]
    await hm.stop()


@pytest.mark.parametrize(
    ("lang", "text"),
    [
        ("nl", "Doe de keukenlamp uit, de slaapkamerlamp mag aan blijven"),
        ("nl", "Doe de keukenlamp uit, de slaapkamerlamp mag aanblijven"),
        ("en", "Turn off the kitchen light, the bedroom light can stay on"),
        ("de", "Mach die Küchenlampe aus, die Schlafzimmerlampe darf anbleiben"),
        ("fr", "Éteins la lampe de la cuisine, la lampe de la chambre peut rester allumée"),
    ],
)
async def test_a_lamp_that_may_stay_on(tmp_path: Path, lang: str, text: str) -> None:
    """Never the opposite of what was said (E10.43): the bedroom keeps its light."""
    hm, ha = await _house(tmp_path, lang)
    for lamp in (KITCHEN, BEDROOM):
        await ha.simulate(lamp, "on")
    assert BEDROOM not in [d for d, _, _ in await _said(hm, ha, text, lang)]
    await hm.stop()


async def test_two_degrees_lower(tmp_path: Path) -> None:
    """ "Op 2 graden lager" is that much less, never a room at 2 degrees."""
    hm, ha = await _house(tmp_path)
    was = float(ha.states[VALVE].attributes["temperature"])
    did = await _said(hm, ha, "Zet de verwarming in de slaapkamer op 2 graden lager")
    assert did == [(VALVE, WARM, {"temperature": was - 2})]
    await hm.stop()
