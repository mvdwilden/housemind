"""The Orb as a housemate (E10.43–E10.49, E11.57, design 144, B-535), from the user's side.

A fixed set of real sentences – the ones from the administrator's own Logboek that went wrong,
and everyday questions and commands – said to Vesta in the demo house: what happens in the
house, what she says (short, the answer first, plain names), what the Logboek shows and what
HouseMind learns. Each test fails with the old road (trefwoorden, a command became a proposal).
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from housemind.brain.speech import speakers
from housemind.core.clock import SimulatedClock
from housemind.core.model import Device, Entity, Source, State
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server.logbook import logbook
from housemind.server.views import Viewer
from tests.test_ai import FakeAI, enable

ROOT = Path(__file__).resolve().parents[1]
EVENING = datetime(2026, 12, 7, 17, 10, tzinfo=ZoneInfo("Europe/Amsterdam"))
USER = "demo-user-1"


async def _house(tmp_path: Path) -> tuple[HouseMind, object, SimulatedClock]:
    clock = SimulatedClock(EVENING.astimezone(UTC))
    house = load_demo_house("family_home", clock, "nl")
    ha = house.ha
    lock = Entity("lock.front_door", "r-lock", "Voordeur", area_id="hall")
    ha.model.entities[lock.entity_id] = lock
    ha.states[lock.entity_id] = State(lock.entity_id, "locked", {}, clock.now())
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path), set())
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,?,?,?)",
        (USER, "Resident 1", 3, json.dumps({}), clock.now().isoformat()),
    )
    await hm._refresh_people()
    return hm, ha, clock


async def _say(hm: HouseMind, text: str, **kw: object) -> dict[str, object]:
    return await hm.talk(text, "nl", 3, USER, **kw)  # type: ignore[arg-type]


def _sentences(text: str) -> int:
    return len([s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s])


async def test_a_command_is_done_not_proposed(tmp_path: Path) -> None:
    """ "Doe de gordijnen dicht" became "Ik stel voor om ze dicht te doen" and nothing happened;
    "Kan je het licht … uitdoen?" said "Komt voor elkaar" but HouseMind's own rule (someone
    switched it by hand) stopped it."""
    hm, ha, _clock = await _house(tmp_path)
    await ha.simulate("cover.living_curtain", "open")
    reply = await _say(hm, "Doe de gordijnen dicht in de woonkamer.")
    assert ha.states["cover.living_curtain"].state in ("closed", "closing")
    assert "stel voor" not in str(reply["text"]).lower()
    assert _sentences(str(reply["text"])) <= 2
    # Switched on by hand a moment ago: HouseMind keeps off it – but not off your own command.
    await ha.simulate("light.kitchen", "on", by=Source.PERSON)
    reply = await _say(hm, "Kan je het licht in de keuken uitdoen?")
    assert ha.states["light.kitchen"].state == "off"
    text = str(reply["text"])
    assert "keuken" in text.lower() and "met de hand" not in text
    assert "light." not in text and "schakelaar" not in text and "statuslampje" not in text
    await hm.stop()


async def test_a_slip_of_the_tongue_and_questions_about_the_house(tmp_path: Path) -> None:
    """ "Door de gordijnen in de woonkamer dicht" gave "Woonkamer is uit, zag ik net";
    "Welke lichten staan aan?" gave "er is niets aan" while lights were on; "De gordijnen nog
    niet dicht?" answered the opposite."""
    hm, ha, _clock = await _house(tmp_path)
    await ha.simulate("cover.living_curtain", "open")
    await _say(hm, "Door de gordijnen in de woonkamer dicht.")
    assert ha.states["cover.living_curtain"].state in ("closed", "closing")
    await ha.simulate("cover.living_curtain", "open")
    reply = str((await _say(hm, "De gordijnen nog niet dicht?"))["text"]).lower()
    assert "open" in reply and "dicht" not in reply
    for light in ("light.kitchen", "light.bedroom"):
        await ha.simulate(light, "on")
    for light in ("light.living_ceiling", "light.living_reading", "light.hall"):
        await ha.simulate(light, "off")
    reply = str((await _say(hm, "Welke lichten staan aan?"))["text"]).lower()
    assert "keuken" in reply and "slaapkamer" in reply and "niets" not in reply
    await hm.stop()


async def test_big_things_first_ask_and_unclear_ones_ask_which(tmp_path: Path) -> None:
    """The whole house waits for a yes; "Doe het licht uit" without a room asks which one, with
    the rooms as buttons, and the room said next finishes the command."""
    hm, ha, _clock = await _house(tmp_path)
    lights = ["light.kitchen", "light.hall", "light.bedroom", "light.living_ceiling"]
    for light in lights:
        await ha.simulate(light, "on")
    reply = await _say(hm, "Doe overal het licht uit")
    token = reply.get("confirm_do")
    assert isinstance(token, str)
    assert all(ha.states[light].state == "on" for light in lights)  # nothing before the yes
    said = await hm.orb.confirmed(token, True, "nl")
    assert said and all(ha.states[light].state == "off" for light in lights)
    await ha.simulate("light.kitchen", "on")
    await ha.simulate("light.hall", "on")
    from housemind.brain.conversation import Conversation

    talking = Conversation()
    await ha.simulate("light.bedroom", "off")
    reply = await _say(hm, "Doe het licht aan", conversation=talking)
    choices = list(reply.get("choices") or [])  # type: ignore[call-overload]
    assert "Slaapkamer" in choices and "Keuken" not in choices[:2]  # where it is still off first
    await _say(hm, "Slaapkamer", conversation=talking)
    assert ha.states["light.bedroom"].state == "on"
    await hm.stop()


async def test_never_a_door_and_only_what_assist_may_control(tmp_path: Path) -> None:
    """A door is never opened, also when asked; what Home Assistant did not give Assist is not
    controlled – she says so in one sentence."""
    hm, ha, _clock = await _house(tmp_path)
    reply = str((await _say(hm, "Doe de voordeur open"))["text"])
    assert ha.states["lock.front_door"].state == "locked"
    assert "nooit" in reply.lower()
    hm.assist_exposed = {"light.kitchen"}
    await ha.simulate("light.living_ceiling", "off")
    await ha.simulate("light.living_reading", "off")
    reply = str((await _say(hm, "Doe het licht in de woonkamer aan"))["text"])
    assert ha.states["light.living_ceiling"].state == "off"
    assert "Assist" in reply
    await hm.stop()


async def test_a_command_teaches_as_your_hand(tmp_path: Path) -> None:
    """What the Orb did counted as HouseMind's own doing, so nothing was learned from it. Now it
    is the person's hand: HouseMind keeps off it for a while and learns, as from a wall switch."""
    hm, ha, _clock = await _house(tmp_path)
    assert hm.gate is not None
    await ha.simulate("light.kitchen", "on")
    hm.gate.state.people_win_until.pop("light.kitchen", None)
    await _say(hm, "Doe het licht in de keuken uit")
    assert ha.states["light.kitchen"].state == "off"
    assert "light.kitchen" in hm.gate.state.people_win_until  # the hand: kept off for a while
    reply = str((await _say(hm, "zet terug"))["text"])
    assert ha.states["light.kitchen"].state == "on" and reply
    await hm.stop()


async def test_not_understood_is_short_and_why_not_explains(tmp_path: Path) -> None:
    """Without an AI an unknown question got a piece of the manual or nonsense; "Waarom zijn de
    lichten … niet aan?" got only "Dat weet ik niet"."""
    hm, _ha, _clock = await _house(tmp_path)
    reply = str((await _say(hm, "Hoe laat vertrekt de trein naar Utrecht?"))["text"])
    assert "Doe het licht" in reply and _sentences(reply) <= 2
    reply = str((await _say(hm, "Waarom zijn de lichten in de slaapkamer niet aan?"))["text"])
    assert "iemand zie" in reply  # when the light does go on
    await hm.stop()


async def test_with_an_ai_the_ai_understands_and_housemind_does(tmp_path: Path) -> None:
    """With an AI, a command came back as a proposal; now the AI only understands it and
    HouseMind does it, saying itself what Home Assistant reported."""
    hm, ha, _clock = await _house(tmp_path)
    await ha.simulate("light.kitchen", "on")
    fake = FakeAI([])
    await enable(hm, fake)
    label = next(k for k, v in hm.ai.labels.to_id.items() if v == "light.kitchen")
    fake.replies.append({"answer": "", "do": [{"device": label, "action": "light.turn_off"}]})
    reply = await _say(hm, "Het is te fel daar waar we koken, mag dat uit?")
    assert ha.states["light.kitchen"].state == "off"
    assert "keuken" in str(reply["text"]).lower() and not reply.get("proposals")
    await hm.stop()


async def test_every_conversation_in_the_logbook_and_aloud_only_with_a_microphone(
    tmp_path: Path,
) -> None:
    """Only the app kept a conversation, and only for the person; Assist, a voice satellite and
    the wall tablet were nowhere. A speaker without a microphone was used to speak."""
    hm, _ha, _clock = await _house(tmp_path)
    await hm.assist("Welke lichten staan aan?", "nl", "c1", None, None)
    admin = Viewer(USER, "Resident 1", 3, True, {"language": "nl"})
    other = Viewer("someone", "Other", 3, False, {"language": "nl"})
    mine = await logbook(hm, admin, USER, "nl")
    theirs = await logbook(hm, other, "someone", "nl")
    talks = [i for i in mine["items"] if i["type"] == "talk"]
    assert talks and talks[0]["via"] == "Via Assist"
    assert not [i for i in theirs["items"] if i["type"] == "talk"]
    model = hm.model
    plain = Entity("media_player.kitchen_speaker", "r-sp", "Speaker", area_id="kitchen")
    model.entities[plain.entity_id] = replace(plain, device_class="speaker")
    assert "kitchen" not in speakers(model)  # no microphone: not for her voice
    assert "kitchen" in speakers(model, warning=True)  # but the warning in an emergency
    await hm.stop()


async def test_said_to_a_voice_device_here_is_its_room(tmp_path: Path) -> None:
    """ "Doe het licht aan" to a voice device in the kitchen: she asked which room, or guessed.
    Said to a voice device, "here" is its room (E10.45): the kitchen light goes on, and the
    Logboek says where it was said (E11.57)."""
    hm, ha, _clock = await _house(tmp_path)
    hm.model.devices["voice-kitchen"] = Device("voice-kitchen", "Voice", area_id="kitchen")
    said = await hm.assist("Doe het licht aan", "nl", "c1", USER, "voice-kitchen")
    assert ha.states["light.kitchen"].state == "on"
    assert ha.states["light.living_ceiling"].state == "off"
    assert "keuken" in said["text"].lower() and said["continue"] is False
    admin = Viewer(USER, "Resident 1", 3, True, {"language": "nl"})
    talks = [i for i in (await logbook(hm, admin, USER, "nl"))["items"] if i["type"] == "talk"]
    assert talks[0]["via"] == "Via een spraakapparaat (Keuken)"
    await hm.stop()
