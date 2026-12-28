"""Vesta, as the final audit of 0.5.0 (round 3) asked her things: what is broken, why something did
not happen, to pause the television, to turn the heating off – and what goes to an AI."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.orb.understand import Intent
from housemind.core.clock import SimulatedClock
from housemind.runtime import HouseMind
from housemind.safety.gate import ActionRequest, Decision, Layer, Outcome
from tests.own_house import DIM, ROOT, Thing, at, begin, make
from tests.test_ai import FakeAI, enable

USER = "demo-user-1"
HEAT = {
    "temperature": 20.0,
    "current_temperature": 20.0,
    "hvac_modes": ["auto", "heat", "off"],
    "min_temp": 5,
    "max_temp": 30,
}
WORDS: dict[str, dict[str, str]] = {
    "nl": {"living": "Woonkamer", "kitchen": "Keuken", "down": "Beneden"},
    "en": {"living": "Living room", "kitchen": "Kitchen", "down": "Ground floor"},
    "de": {"living": "Wohnzimmer", "kitchen": "Küche", "down": "Erdgeschoss"},
    "fr": {"living": "Salon", "kitchen": "Cuisine", "down": "Rez-de-chaussée"},
}


async def house(tmp_path: Path, lang: str = "nl") -> tuple[HouseMind, Any]:
    clock = SimulatedClock(at(10, 12))
    named = WORDS[lang]
    things: list[Thing] = [
        ("light.kitchen", "kitchen", "Lamp", "on", None, {**DIM, "brightness": 200}),
        ("cover.kitchen", "kitchen", "Shutter", "open", "shutter", {"supported_features": 15}),
        ("climate.kitchen", "kitchen", "Thermostat", "auto", None, HEAT),
        ("climate.living", "living", "Radiator", "heat", None, {**HEAT, "hvac_modes": ["heat"]}),
        ("media_player.tv", "living", "TV", "playing", "tv", {}),
        ("siren.hall", "living", "Sirene", "off", None, {}),
    ]
    rooms = {k: named[k] for k in ("living", "kitchen")}
    ha = make(clock, rooms, things, language=lang)
    return await begin(ha, clock, tmp_path, autonomous=False), ha


async def say(hm: HouseMind, text: str, lang: str = "nl") -> dict[str, Any]:
    reply: dict[str, Any] = await hm.talk(text, lang, 3, USER)
    return reply


# -- what is broken (R3-P2-18) -------------------------------------------------------------------

BROKEN = {
    "nl": ("Wat is er stuk?", "Is er iets kapot?", "Werkt alles nog?", "Zijn er storingen?"),
    "en": ("What is broken?", "Is something broken?", "Does everything still work?"),
    "de": ("Was ist kaputt?", "Ist etwas defekt?", "Funktioniert noch alles?"),
    "fr": ("Quelque chose est en panne ?", "Tout fonctionne encore ?", "Qu'est-ce qui est cassé ?"),
}


@pytest.mark.parametrize("lang", list(BROKEN))
async def test_what_is_broken_is_not_all_quiet(tmp_path: Path, lang: str) -> None:
    """ "Wat is er stuk?" got "het is rustig in huis", with ten things broken."""
    hm, _ = await house(tmp_path, lang)
    asked: list[str] = []
    tidy = hm.knowing._tidy
    hm.knowing._tidy = lambda t, *a: asked.append(t) or tidy(t, *a)  # type: ignore[method-assign,func-returns-value]
    try:
        for question in BROKEN[lang]:
            assert await say(hm, question, lang)
        assert len(asked) == len(BROKEN[lang])
        # "Wat is er?" is still how things are.
        before = len(asked)
        await say(hm, {"nl": "Hoe gaat het?"}.get(lang, "status"), lang)
        assert len(asked) == before
    finally:
        await hm.stop()


def _examples(lang: str) -> list[str]:
    """What the manual says you can ask: the first commands, and what waits for you."""
    text = (ROOT / "knowledge" / "manual" / f"{lang}.html").read_text(encoding="utf-8")
    part = text.split('id="vesta-wat-je-kunt-vragen"', 1)[1].split("</ul>", 1)[0]
    rows = [re.sub(r"\s+", " ", row) for row in part.split("<li>")[1:]]
    quoted = re.findall(r"[„“\"«]\s*([^„“”\"«»]+?\s?\?)\s*[”“\"»]", rows[3])
    return [*re.findall(r'<span class="typ">([^<]+)</span>', rows[1])[:5], *quoted]


@pytest.mark.parametrize("lang", list(WORDS))
async def test_what_the_manual_says_you_can_ask_she_understands(tmp_path: Path, lang: str) -> None:
    """The German and the French example of the manual got an answer about something else."""
    examples = _examples(lang)
    assert len(examples) == 8, examples
    hm, _ = await house(tmp_path, lang)
    lost: list[str] = []
    beyond = hm.orb._beyond

    async def out(text: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
        lost.append(text)
        return await beyond(text, *args, **kwargs)

    hm.orb._beyond = out  # type: ignore[method-assign]
    try:
        for one in examples:
            await say(hm, one, lang)
        assert lost == []
    finally:
        await hm.stop()


# -- the television and HouseMind (R3-P2-16) -----------------------------------------------------


@pytest.mark.parametrize(
    ("lang", "pause", "on"),
    [
        ("nl", "Pauzeer de tv", "Ga verder met de tv"),
        ("nl", "Zet de muziek op pauze", "Speel de muziek verder"),
        ("en", "Pause the TV", "Resume the TV"),
        ("de", "Pausiere den Fernseher", "Spiel den Fernseher weiter"),
        ("fr", "Mets la télé en pause", "Reprends la télé"),
    ],
)
async def test_pausing_the_television_pauses_the_television(
    tmp_path: Path, lang: str, pause: str, on: str
) -> None:
    hm, ha = await house(tmp_path, lang)
    try:
        reply = await say(hm, pause, lang)
        assert ha.states["media_player.tv"].state == "paused", reply
        assert hm.paused_until() is None and not hm.paused_domains()
        reply = await say(hm, on, lang)
        assert ha.states["media_player.tv"].state == "playing", reply
    finally:
        await hm.stop()


async def test_pausing_housemind_or_a_part_still_does_that(tmp_path: Path) -> None:
    hm, ha = await house(tmp_path)
    try:
        await say(hm, "Pauzeer media")
        assert hm.paused_domains() and ha.states["media_player.tv"].state == "playing"
        await say(hm, "Ga verder")
        assert not hm.paused_domains()
        await say(hm, "Pauzeer een uur")
        assert hm.paused_until() is not None
    finally:
        await hm.stop()


# -- the heating off (R3-P2-14) ------------------------------------------------------------------


async def test_the_heating_off_after_a_yes_and_on_as_it_was(tmp_path: Path) -> None:
    """She said that the thermostat could not, while it can."""
    hm, ha = await house(tmp_path)
    try:
        reply = await say(hm, "Zet de verwarming in de keuken uit")
        assert "uitzetten" in reply["text"] and ha.states["climate.kitchen"].state == "auto"
        said = await hm.orb.confirmed(reply["confirm_do"], True, "nl")
        assert ha.states["climate.kitchen"].state == "off"
        assert said is not None and "tot iemand de verwarming weer aanzet" in said
        reply = await say(hm, "Zet de verwarming in de keuken aan")
        assert not reply.get("confirm_do") and ha.states["climate.kitchen"].state == "auto"
        # A valve without a mode off cannot, and then she says so.
        reply = await say(hm, "Zet de verwarming in de woonkamer uit")
        assert not reply.get("confirm_do") and ha.states["climate.living"].state == "heat"
    finally:
        await hm.stop()


async def test_an_ai_that_turns_the_heating_off_asks_first_too(tmp_path: Path) -> None:
    hm, ha = await house(tmp_path)
    try:
        device = hm.ai.labels.to_label["climate.kitchen"]
        does = [{"device": device, "action": "climate.turn_off", "data": {}}]
        await enable(hm, FakeAI([{"answer": "Gedaan.", "do": does}]))
        reply = await say(hm, "Het mag daar wel wat minder met dat ding in de keuken")
        assert reply.get("confirm_do") and ha.states["climate.kitchen"].state == "auto"
        await hm.orb.confirmed(reply["confirm_do"], True, "nl")
        assert ha.states["climate.kitchen"].state == "off"
    finally:
        await hm.stop()


# -- why, about the right thing (R3-P2-48) -------------------------------------------------------


async def test_a_why_never_answers_about_something_else(tmp_path: Path) -> None:
    """Asked why the siren did not go off, she gave the reason of a lamp."""
    hm, _ = await house(tmp_path)
    try:
        assert hm.gate is not None
        order = ActionRequest(
            Layer.PLANNER,
            "light.kitchen",
            "light.turn_off",
            {},
            skill="light_off_leave",
            area_id="kitchen",
            created_at=hm.clock.now(),
        )
        decision = await hm.consider(order)
        assert decision is None or decision.outcome is not Outcome.EXECUTED
        assert "light.kitchen" in hm.sending.last_not_done
        lamp = (await say(hm, "Waarom ging het licht in de keuken niet uit?"))["text"]
        siren = (await say(hm, "Waarom ging de sirene niet af?"))["text"]
        heating = (await say(hm, "Waarom ging de verwarming in de woonkamer niet aan?"))["text"]
        assert lamp not in (siren, heating)
        why = hm.why_not("light.kitchen", "nl", plain=True)
        assert why in lamp and why not in siren and why not in heating
        # And of what did happen: nothing there is nothing there.
        done = (await say(hm, "Waarom deed je dat in de woonkamer?"))["text"]
        assert done == hm.languages.text("nl", "talk.nothing_done_there")
        # Cold in a room is about the room, not about the last lamp there.
        cold = (await say(hm, "Waarom is het koud in de woonkamer?"))["text"]
        assert "20" in cold and "lamp" not in cold.lower()
    finally:
        await hm.stop()


# -- to the AI (R3-P2-12) ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "ours"),
    [
        ("Waarom is het hier zo koud?", True),
        ("Kun je het wat knusser maken?", True),
        ("Is er iets raars gebeurd vannacht?", True),
        ("Mijn zoon kan niet slapen", True),
        ("Wat is de hoofdstad van Frankrijk?", False),
        ("Wie schreef Max Havelaar?", False),
        ("Ik ga even lezen op de bank", True),
        ("Waarom is het koud in de keuken?", True),
        # "Vandaag", "ik" and "mijn" in a question make it nothing about this house.
        ("Wie won vandaag de Tour de France?", False),
        ("Wat moet ik mijn moeder geven voor haar verjaardag?", False),
    ],
)
async def test_what_she_is_not_sure_of_goes_to_the_ai(
    tmp_path: Path, text: str, ours: bool
) -> None:
    """With an AI on, "waarom is het hier zo koud?" got "that is not about the house". A question
    about the world stays here until an administrator turned such questions on (E12.8)."""
    hm, _ = await house(tmp_path)
    fake = FakeAI([{"answer": "Omdat het raam openstaat."}])
    try:
        await enable(hm, fake)
        reply = await say(hm, text)
        assert ("raam openstaat" in reply["text"]) is ours
    finally:
        await hm.stop()


# -- what a second look at these repairs found ---------------------------------------------------

ALL_OF_IT = {
    "nl": ("Pauzeer alles", "Pauzeer de verlichting", "Ga verder met de verlichting"),
    "en": ("Pause everything", "Pause the lighting", "Continue with the lighting"),
    "de": ("Pausiere alles", "Pausiere die Beleuchtung", "Mach weiter mit der Beleuchtung"),
    "fr": ("Mets tout en pause", "Mets l'éclairage en pause", "Reprends l'éclairage"),
}


@pytest.mark.parametrize("lang", list(ALL_OF_IT))
async def test_everything_and_a_part_are_housemind_itself(tmp_path: Path, lang: str) -> None:
    """ "Pauzeer alles" paused the television, and HouseMind went on."""
    hm, ha = await house(tmp_path, lang)
    everything, part, go_on = ALL_OF_IT[lang]
    try:
        assert hm.gate is not None
        await say(hm, part, lang)
        assert "light" in hm.paused_domains(), hm.paused_domains()
        await say(hm, go_on, lang)
        assert "light" not in hm.paused_domains()
        await say(hm, everything, lang)
        assert hm.paused_until() is not None
        assert ha.states["media_player.tv"].state == "playing"
    finally:
        await hm.stop()


@pytest.mark.parametrize(
    ("warm", "wish", "outside", "before", "mode"),
    [
        (29.0, None, None, None, "cool"),  # a hot day: it heated
        (16.0, None, None, None, "heat"),
        (23.5, 24.0, 28.0, None, "cool"),  # near the wish the weather says it
        (21.5, 21.0, 8.0, None, "heat"),
        (15.0, 21.0, 4.0, "cool", "heat"),  # put off while cooling in August; it is December now
        (22.0, 21.0, 18.0, "cool", "cool"),
        (22.0, 21.0, 18.0, "heat_cool", "heat_cool"),
    ],
)
async def test_the_air_conditioner_on_does_what_the_room_needs(
    tmp_path: Path,
    warm: float,
    wish: float | None,
    outside: float | None,
    before: str | None,
    mode: str,
) -> None:
    clock = SimulatedClock(at(10, 12))
    airco = {
        **{"temperature": wish, "current_temperature": warm, "min_temp": 16, "max_temp": 30},
        "hvac_modes": ["off", "cool", "heat", "heat_cool" if before == "heat_cool" else "fan_only"],
    }
    things: list[Thing] = [("climate.a", "living", "Airco", "off", None, airco)]
    if outside is not None:
        things.append(("weather.home", None, "Weer", "sunny", None, {"temperature": outside}))
    ha = make(clock, {"living": "Woonkamer"}, things)
    hm = await begin(ha, clock, tmp_path, autonomous=False)
    try:
        if before is not None:
            hm.orb.hands.restore_was_on({"climate.a": before})
        await say(hm, "Zet de airco aan")
        assert ha.states["climate.a"].state == mode
    finally:
        await hm.stop()


async def test_after_a_restart_it_goes_on_as_it_was(tmp_path: Path) -> None:
    """Off by Vesta, a restart, and on again: on "auto", with its own schedule, as before."""
    hm, ha = await house(tmp_path)
    clock = hm.clock
    assert isinstance(clock, SimulatedClock)
    reply = await say(hm, "Zet de verwarming in de keuken uit")
    await hm.orb.confirmed(reply["confirm_do"], True, "nl")
    assert ha.states["climate.kitchen"].state == "off"
    await hm.stop()
    hm = await begin(ha, clock, tmp_path, autonomous=False)
    try:
        await say(hm, "Zet de verwarming in de keuken aan")
        assert ha.states["climate.kitchen"].state == "auto"
    finally:
        await hm.stop()


async def test_her_question_in_german_has_the_right_case(tmp_path: Path) -> None:
    """ "Soll ich der Rollladen in der Küche schließen?" """
    hm, _ = await house(tmp_path, "de")
    try:
        step = hm.orb.hands.step("cover.kitchen", Intent(kind="do", action="close"))
        assert step is not None
        doing = hm.orb._doing([step], "de")
        assert "den Rollladen" in doing and "der Rollladen" not in doing
    finally:
        await hm.stop()


@pytest.mark.parametrize(
    ("lang", "warmer", "dark"),
    [
        ("nl", "Waarom is het warmer in de keuken?", "Waarom is het donker in de keuken?"),
        ("en", "Why is it warmer in the kitchen?", "Why is it dark in the kitchen?"),
        ("de", "Warum ist es in der Küche wärmer?", "Warum ist es in der Küche dunkel?"),
        ("fr", "Pourquoi fait-il plus chaud dans la cuisine ?", "Pourquoi la cuisine est sombre ?"),
    ],
)
async def test_why_it_is_warm_or_dark_in_a_room(
    tmp_path: Path, lang: str, warmer: str, dark: str
) -> None:
    """Warm is about the heating, or how warm it is; dark is about the lamps – never the other."""
    hm, _ = await house(tmp_path, lang)
    try:
        assert hm.gate is not None and hm.world is not None

        async def do(entity: str, action: str, data: dict[str, Any], skill: str) -> str:
            before = hm.world.states[entity]  # type: ignore[union-attr]
            order = ActionRequest(
                Layer.PLANNER, entity, action, data, skill=skill, area_id="kitchen",
                created_at=hm.clock.now(),
            )  # fmt: skip
            decision = Decision(order, Outcome.EXECUTED, None, None, (), hm.clock.now())
            await hm.sending.record(decision, before)
            return " ".join(hm.explain(decision, 3, lang, True))

        lamp = await do("light.kitchen", "light.turn_off", {}, "light_off_leave")
        said = (await say(hm, warmer, lang))["text"]
        assert "20" in said and said != lamp
        assert (await say(hm, dark, lang))["text"] == lamp
        heat = await do(
            "climate.kitchen", "climate.set_temperature", {"temperature": 21.0}, "heat_on_presence"
        )
        assert (await say(hm, warmer, lang))["text"] == heat
        assert (await say(hm, dark, lang))["text"] == lamp
    finally:
        await hm.stop()
