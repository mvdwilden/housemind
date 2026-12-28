"""Vesta knows every appliance somebody names (E10.59, design 173.6). The administrator,
27-12-2026: "Heb ik een oven?" and "Heb ik een vaatwasser?" got a no twice, while HouseMind had
both. An AI got a number for the name, for privacy, and nothing about that number – they were off,
and HouseMind never works an oven – so it made "you do not have that" of it.

Through the same door as a person: ``hm.talk``. Without an AI, and what goes to one."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.runtime import HouseMind
from tests.test_ai import FakeAI, enable
from tests.test_appliances import say, start


async def ask(hm: HouseMind, text: str, lang: str = "nl") -> str:
    reply: dict[str, Any] = await hm.talk(text, lang, 3, "demo-user-1")
    return str(reply["text"])


async def test_do_i_have_an_oven(tmp_path: Path) -> None:
    """The two questions of the administrator, both off: yes, where, and how it is."""
    hm, _clock, _ha = await start(tmp_path)
    for question, thing in (("Heb ik een oven?", "oven"), ("Heb ik een vaatwasser?", "vaatwasser")):
        said = (await ask(hm, question)).lower()
        assert f"de {thing} in de keuken" in said and "uit" in said, said
        assert not said.startswith("nee"), said
    await hm.stop()


async def test_is_it_on_is_it_ready_and_when(tmp_path: Path) -> None:
    """A question gets its yes or no first, and the time when the appliance knows it."""
    hm, clock, ha = await start(tmp_path)
    assert (await ask(hm, "Staat de oven aan?")).lower().startswith("nee")
    await say(hm, clock, ha, "sensor.oven_status", "run")
    ends = clock.now() + timedelta(minutes=75)
    await say(hm, clock, ha, "sensor.oven_eindtijd", ends.isoformat())
    said = await ask(hm, "Staat de oven aan?")
    assert said.startswith(("Ja", "Klopt")) and "bezig, klaar om 13:15" in said, said
    assert (await ask(hm, "Is de oven klaar?")).startswith("Nee")
    assert "13:15" in await ask(hm, "Hoe laat is de oven klaar?")
    await say(hm, clock, ha, "sensor.oven_status", "finished", 600)
    assert (await ask(hm, "Is de oven klaar?")).startswith(("Ja", "Klopt"))
    await hm.stop()


async def test_what_people_call_its_work(tmp_path: Path) -> None:
    """ "Is de vaat klaar?" is about the dishwasher; "is de was klaar?" about the machine."""
    hm, clock, ha = await start(tmp_path)
    await say(hm, clock, ha, "sensor.vaatwasser_status", "run")
    assert "bezig" in await ask(hm, "Is de vaat klaar?")
    await say(hm, clock, ha, "binary_sensor.washer_running", "on")
    assert "bezig" in await ask(hm, "Is de was klaar?")
    await hm.stop()


async def test_what_is_not_there_is_not_there(tmp_path: Path) -> None:
    """No coffee machine in Home Assistant: an honest no, and why. A lamp that is there: yes."""
    hm, _clock, _ha = await start(tmp_path)
    said = await ask(hm, "Heb ik een koffiemachine?")
    assert "koffiemachine" in said and "Home Assistant" in said, said
    assert (await ask(hm, "Heb ik een lamp in de keuken?")).startswith(("Ja", "Zeker"))
    await hm.stop()


@pytest.mark.parametrize(
    ("lang", "question", "yes"),
    [
        ("en", "Do I have a dishwasher?", ("Yes", "Certainly")),
        ("de", "Habe ich einen Geschirrspüler?", ("Ja", "Sicher")),
        ("fr", "Est-ce que j'ai un lave-vaisselle ?", ("Oui", "Bien sûr")),
    ],
)
async def test_in_every_language(
    tmp_path: Path, lang: str, question: str, yes: tuple[str, ...]
) -> None:
    hm, _clock, _ha = await start(tmp_path)
    said = await ask(hm, question, lang)
    assert said.startswith(yes), said
    await hm.stop()


async def test_a_command_is_still_a_command(tmp_path: Path) -> None:
    """ "Zet de oven aan" is no question: the hard limit answers (E9.5), and nothing goes on."""
    hm, _clock, ha = await start(tmp_path)
    await ask(hm, "Zet de oven aan")
    assert not [c for c in ha.calls if "oven" in c[1]]
    await hm.stop()


async def test_what_an_ai_gets_of_what_you_name(tmp_path: Path) -> None:
    """A question only an AI understands: the word "oven" is nobody's name and stays (E12.23), and
    with it goes what it is, its room and how it is – so it never says that it is not there."""
    hm, _clock, _ha = await start(tmp_path)
    fake = FakeAI([{"answer": "Ja, met de oven kan dat.", "about_house": True}])
    await enable(hm, fake)
    await hm.ask("Kan ik in de oven ook langzaam garen, denk je?", "nl", "demo-user-1")
    system, user, _ = fake.sent[-1]
    data = json.loads(user.split("<data>", 1)[1].rsplit("</data>", 1)[0])
    (label, facts), *more = data["house"]["named"].items()
    assert not more and hm.ai.labels.entity_id(label) and "de oven" in data["question"]
    assert facts == {"exists": True, "room": facts["room"], "what": "oven", "state": "off"}
    assert facts["room"] in data["house"]["rooms"]
    assert "never say that it is not there" in system
    await hm.stop()


async def test_an_ai_also_hears_of_a_lamp_that_is_off_elsewhere(tmp_path: Path) -> None:
    """Not only appliances: any device that is off, in a room the question does not name."""
    hm, _clock, ha = await start(tmp_path)
    await ha.simulate("light.living_reading", "off")
    name = hm.model.entities["light.living_reading"].name
    named = hm.house_facts(f"Past er een andere kleur bij {name}?")["named"]
    assert [f["state"] for f in named.values()] == ["off"]
    assert "named" not in hm.house_facts("Hoe gaat het?")
    await hm.stop()
