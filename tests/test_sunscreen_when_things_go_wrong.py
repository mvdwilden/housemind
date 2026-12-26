"""What an independent reviewer broke in the sunscreen and the curtains (E6.5, E6.6, design 166.7):
groups, a motor that hangs, wind that comes back, and what Vesta does with a sunscreen."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.shade import _empty
from housemind.core.model import Entity, Source, State
from housemind.runtime import HouseMind, Paths
from housemind.server.logbook import logbook
from housemind.server.views import Viewer
from housemind.world.house_mode import HouseMode
from tests.shade_house import (
    ADMIN,
    CURTAIN,
    NOON,
    ROOT,
    SCREEN,
    SHUTTER,
    House,
    sensor,
    summer,
)
from tests.test_ai import FakeAI, enable

PRESENCE = "binary_sensor.living_presence"
STORM = {"wind_speed": 70.0, "wind_gust_speed": 95.0}
HARD = {"wind_speed": 40.0, "wind_gust_speed": 48.0}
TWO, GROUP = "cover.awning_two", "cover.both_awnings"


def cover(ha: Any, entity_id: str, name: str, area: str, kind: str | None, *of: str) -> None:
    """One more cover, or a group of covers (``of``), closed since this morning."""
    ha.model.entities[entity_id] = Entity(
        entity_id,
        f"r-{entity_id}",
        name,
        area_id=area,
        device_class=kind,
        platform="group" if of else "test",
    )
    members = {"entity_id": list(of)} if of else {}
    ha.states[entity_id] = State(
        entity_id,
        "closed",
        {"current_position": 0, "device_class": kind, **members},
        NOON - timedelta(hours=8),
    )


def told(house: House) -> list[str]:
    return [topic for topic in house.hm._raised if "sunscreen" in topic]


# -- groups ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "kind", "hidden"),
    [("Zonneschermen", None, False), ("Schermen", "awning", False), ("Schermen", "awning", True)],
)
async def test_two_in_a_group(tmp_path: Path, name: str, kind: str | None, hidden: bool) -> None:
    """Each has a side of its own that is in: they go one by one, out and in – also when Home
    Assistant shows only the group and hides them."""

    def add(ha: Any) -> None:
        cover(ha, TWO, "Zonnescherm links", "garden", "awning")
        cover(ha, GROUP, name, "garden", kind, SCREEN, TWO)
        for one in (SCREEN, TWO):
            ha.model.entities[one] = replace(ha.model.entities[one], hidden=hidden)

    house = await summer(tmp_path, prepare=add)
    await house.hm.answer_knowledge(f"entity:{TWO}:rolled_up", True)
    await house.run(15)
    assert (house.state(), house.state(TWO)) == ("open", "open")
    await house.weather("rainy", **STORM)
    await house.run(2)
    assert (house.state(), house.state(TWO)) == ("closed", "closed")
    assert house.calls(GROUP) == []
    await house.hm.stop()


@pytest.mark.parametrize("kind", ["shade", "curtain"])
async def test_a_curtain_and_a_sunscreen_in_one_group(tmp_path: Path, kind: str) -> None:
    """The curtains open in the morning, the sunscreen beside them stays in."""

    def add(ha: Any) -> None:
        one = replace(ha.model.entities[SCREEN], area_id="living", device_id=None)
        ha.model.entities[SCREEN] = one
        ha.states[CURTAIN] = State(
            CURTAIN, "closed", {"current_position": 0}, NOON - timedelta(hours=8)
        )
        cover(ha, "cover.all_living", "Raambekleding", "living", kind, SCREEN, CURTAIN)

    rooms = ("covers_open_morning@living", "sunscreen@living")
    early = NOON.replace(hour=5, minute=50)
    house = await summer(tmp_path, at=early, prepare=add, rooms=rooms, warm=20)
    await house.weather("rainy", **STORM)
    await house.run(90)
    assert house.calls("cover.all_living") == []
    assert house.calls() == []
    assert house.state(CURTAIN) == "open"
    await house.hm.stop()


# -- wind that comes back, a motor that hangs -----------------------------------------------------


async def test_let_out_in_a_lull(tmp_path: Path) -> None:
    """The half hour of somebody's own is for who saw the wind, not for who let it out before."""
    house = await summer(tmp_path, warm=20.0)
    await house.weather(wind_speed=33.0)
    await house.run(3)
    await house.weather()
    await house.run(10)
    await house.hand("open")
    await house.run(3)
    assert house.state() == "open"
    await house.weather(wind_speed=35.0, wind_gust_speed=48.0)
    await house.run(2)
    assert house.state() == "closed"
    await house.hm.stop()


@pytest.mark.parametrize("stuck", ["opening", "closing"])
async def test_a_motor_that_hangs(tmp_path: Path, stuck: str) -> None:
    """On its way for minutes: it hangs, so it is out – asked in, and people hear of it."""
    house = await summer(tmp_path)
    await house.run(10)
    await house.ha.simulate(SCREEN, stuck, {"current_position": 60}, by=Source.HOUSEMIND)
    before = len(house.calls())
    await house.weather("rainy", **STORM)
    await house.run(5)
    assert house.calls()[before:] == ["close_cover"]
    await house.hm.stop()


async def test_not_reachable_while_out(tmp_path: Path) -> None:
    house = await summer(tmp_path)
    await house.run(10)
    assert house.state() == "open"
    await house.ha.simulate(SCREEN, "unavailable")
    await house.weather("rainy", **STORM)
    await house.run(4)
    assert told(house) == []
    await house.run(3)
    assert len(told(house)) == 1
    await house.ha.simulate(SCREEN, "closed", {"current_position": 0})
    await house.run(2)
    assert told(house) == []
    await house.hm.stop()


async def test_not_reachable_while_in(tmp_path: Path) -> None:
    house = await summer(tmp_path, warm=20.0)
    await house.run(10)
    await house.ha.simulate(SCREEN, "unavailable")
    await house.weather("rainy", **STORM)
    await house.run(12)
    assert told(house) == []
    await house.hm.stop()


async def test_a_question_nobody_answers_in_a_storm(tmp_path: Path) -> None:
    """On Voorstellen it asks – and after five minutes of storm says it is still out."""
    house = await summer(tmp_path, step="propose", warm=20)
    await house.hand("open")
    await house.run(5)
    await house.weather("rainy", **STORM)
    await house.run(7)
    assert len(told(house)) == 1
    await house.hm.stop()


@pytest.mark.parametrize(
    ("position", "state", "closed_is_in"),
    [(2, "closed", True), (1, "open", True), (98, "open", False)],
)
async def test_as_good_as_in(tmp_path: Path, position: int, state: str, closed_is_in: bool) -> None:
    """A motor that stops a hair before the end is in: no command again, no message."""
    house = await summer(tmp_path, warm=20.0, closed_is_in=closed_is_in)
    await house.ha.simulate(SCREEN, state, {"current_position": position}, by=Source.HOUSEMIND)
    await house.weather("rainy")
    await house.run(12)
    assert (house.calls(), told(house)) == ([], [])
    await house.hm.stop()


async def test_a_wind_meter_that_hangs(tmp_path: Path) -> None:
    """Its own says 0, the weather says it blows: not out."""
    own = sensor("sensor.wind_here", "Windsnelheid", "0", "wind_speed", "km/h")
    house = await summer(tmp_path, prepare=own)
    await house.weather("sunny", wind_speed=44.0, wind_gust_speed=49.0)
    await house.run(15)
    assert house.calls() == []
    await house.hm.stop()


async def test_undo_does_not_roll_it_out_in_a_storm(tmp_path: Path) -> None:
    house = await summer(tmp_path)
    await house.run(10)
    await house.weather("rainy")
    await house.run(2)
    assert house.state() == "closed"
    last = [
        i
        for i, one in house.hm.recent.items()
        if one.decision.request.entity_id == SCREEN
        and one.decision.request.action == "cover.close_cover"
    ][-1]
    await house.weather("rainy", **STORM)
    answer = await house.hm.undo(last, ADMIN)
    assert answer == {"ok": False, "reason": "screen_wind"}
    assert house.state() == "closed"
    await house.hm.stop()


# -- the curtains ---------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["blind", "shade", "shutter", "curtain"])
async def test_a_screen_called_a_curtain(tmp_path: Path, kind: str) -> None:
    """ "Screen zuid" may well hang outside: not down in hard wind, and up when that comes."""

    def add(ha: Any) -> None:
        one = replace(ha.model.entities[CURTAIN], name="Screen zuid", device_class=kind)
        ha.model.entities[CURTAIN] = one

    house = await summer(tmp_path, prepare=add, rooms=("covers_shade@living",))
    await house.weather("sunny", **STORM)
    await house.run(25)
    assert house.calls(CURTAIN) == []
    await house.weather("sunny")
    await house.run(45)
    assert house.state(CURTAIN) == "closed"
    await house.weather("sunny", **HARD)
    await house.run(2)
    assert house.state(CURTAIN) == "open"
    await house.hm.stop()


@pytest.mark.parametrize("bed", [False, True])
async def test_who_lies_down_sleeps_on(tmp_path: Path, bed: bool) -> None:
    """A cloud does not open the shutter over somebody who went to lie down."""
    sensor_id = "binary_sensor.bedroom_bed"

    def add(ha: Any) -> None:
        if bed:
            sensor(sensor_id, "Bed bezet", "off", "occupancy", None, "bedroom")(ha)

    house = await summer(tmp_path, prepare=add, rooms=("covers_shade@bedroom",))
    await house.warm(24.0, "climate.bedroom")
    await house.run(20)
    assert house.state(SHUTTER) == "closed"
    await house.ha.simulate("binary_sensor.bedroom_motion", "on")
    if bed:
        await house.ha.simulate(sensor_id, "on")
    await house.run(3)
    await house.ha.simulate("binary_sensor.bedroom_motion", "off")
    await house.run(20)
    await house.weather("cloudy")
    await house.run(60)
    assert house.state(SHUTTER) == "closed"
    if not bed:  # nobody moved for hours: nobody is there any more
        await house.run(150, step=300)
        assert house.state(SHUTTER) == "open"
    await house.hm.stop()


async def test_a_door_that_stands_open(tmp_path: Path) -> None:
    """The door to the terrace is open, so somebody went out: no shutter between them and home."""
    door = "binary_sensor.terrace_door"

    def add(ha: Any) -> None:
        sensor(door, "Terrasdeur", "on", "door", None, "living")(ha)
        one = replace(ha.model.entities[CURTAIN], name="Rolluik terras", device_class="shutter")
        ha.model.entities[CURTAIN] = one

    house = await summer(tmp_path, prepare=add, rooms=("covers_shade@living",))
    await house.run(30)
    assert house.calls(CURTAIN) == []
    await house.ha.simulate(door, "off")
    await house.run(20)
    assert house.state(CURTAIN) == "closed"
    await house.hm.stop()


async def test_somebody_there_while_all_are_away(tmp_path: Path) -> None:
    """Every phone is gone, and somebody sits there: not over their head."""
    house = await summer(tmp_path, rooms=("covers_shade@living",))
    await house.run(60, step=600)
    assert house.hm.world is not None
    now = house.clock.now()
    world = house.hm.world.snapshot(now)
    world = replace(world, mode=HouseMode.AWAY, mode_since=now - timedelta(hours=1))
    seen = world.occupancy["living"]
    for there in (True, False):
        rooms = {**world.occupancy, "living": replace(seen, occupied=there)}
        assert _empty(replace(world, occupancy=rooms), "living", timedelta(minutes=15)) != there
    await house.hm.stop()


async def test_a_dark_thunderstorm_at_noon(tmp_path: Path) -> None:
    """Dark for ten minutes is no evening: who comes in after it gets daylight again."""
    lux = "sensor.garden_lux"
    add = sensor(lux, "Licht buiten", "50000", "illuminance", "lx")
    house = await summer(tmp_path, prepare=add, rooms=("covers_shade@living",))
    await house.run(20)
    assert house.state(CURTAIN) == "closed"
    await house.weather("lightning-rainy")
    await house.ha.simulate(lux, "2")
    await house.run(8)
    assert house.state(CURTAIN) == "closed"
    await house.weather("cloudy")
    await house.ha.simulate(lux, "20000")
    await house.run(3)
    await house.ha.simulate(PRESENCE, "on")
    await house.run(2)
    assert house.state(CURTAIN) == "open"
    await house.hm.stop()


@pytest.mark.parametrize("learned", [None, 5.0, 8.0, 12.0])
async def test_no_opening_before_the_evening_shuts_them(
    tmp_path: Path, learned: float | None
) -> None:
    """Once shut and nobody there: shut until the morning, whatever height the evening learned."""
    at = datetime(2026, 9, 8, 14, 0, tzinfo=UTC)
    rooms = ("covers_shade@living", "covers_close_dark@living")
    house = await summer(tmp_path, at=at, rooms=rooms)
    assert house.hm.learning is not None and house.hm.world is not None
    if learned is not None:
        key = ("covers_close_dark", "living", "*", "sun_elevation")
        house.hm.learning.values[key] = (learned, 9.0, house.clock.now())
    for _ in range(60):
        house.hm.world.modes.set_manual(HouseMode.HOME, house.clock.now())
        await house.run(5)
    assert house.calls(CURTAIN) == ["close_cover"]
    await house.hm.stop()


@pytest.mark.parametrize("off", ["part", "observe", "pause"])
async def test_a_lamp_at_once_when_the_curtains_stay_shut(tmp_path: Path, off: str) -> None:
    house = await summer(tmp_path, rooms=("covers_shade@living", "light_on_entry@living"))
    await house.run(20)
    await house.ha.simulate("sensor.living_light_level", "3")
    await house.run(10)
    assert house.state(CURTAIN) == "closed"
    if off == "part":
        house.hm.parts_off["covers"] = {"by": ADMIN, "at": house.clock.now().isoformat()}
    if off == "observe":
        await house.hm.set_admin_step("covers_shade@living", "observe", ADMIN)
    if off == "pause":
        assert house.hm.gate is not None
        house.hm.gate.state.paused_domains["cover"] = house.clock.now() + timedelta(hours=5)
    await house.ha.simulate(PRESENCE, "on")
    await house.hm.settled()
    await house.run(5 / 60, step=5)
    shut, lamps = house.state(CURTAIN), house.lamps_on()
    assert (shut == "open") != bool(lamps), (shut, lamps)  # one of the two, at once
    await house.hm.stop()


# -- what Vesta does ------------------------------------------------------------------------------


async def test_an_idea_of_ai_asks_first_in_the_wind(tmp_path: Path) -> None:
    house = await summer(tmp_path, warm=26.0, step="observe")
    await house.weather("sunny", **HARD)
    await house.run(3)
    hm = house.hm

    class Opens(FakeAI):
        async def complete(self, *args: Any, **kwargs: Any) -> Any:
            label = hm.ai.labels.to_label[SCREEN]
            do = [{"device": label, "action": "cover.open_cover", "data": {}}]
            self.replies = [{"answer": "", "about_house": True, "do": do, "suggestions": []}]
            return await super().complete(*args, **kwargs)

    await enable(hm, Opens([]))
    text = "het is hier binnen veel te warm, kun je daar iets aan doen?"
    answer = await hm.talk(text, "nl", 3, ADMIN)
    assert "confirm_do" in answer
    assert house.calls() == []
    await hm.stop()


@pytest.mark.parametrize("closed_is_in", [True, False])
async def test_ai_speaks_of_in_and_out_like_people(tmp_path: Path, closed_is_in: bool) -> None:
    """To AI open is out and closed is in, also on a motor that has it the other way round."""
    house = await summer(tmp_path, warm=26.0, step="observe", closed_is_in=closed_is_in)
    hm = house.hm
    rolled_in, out = ("closed", "open") if closed_is_in else ("open", "closed")
    await house.hand(out)

    class Closes(FakeAI):
        async def complete(self, *args: Any, **kwargs: Any) -> Any:
            label = hm.ai.labels.to_label[SCREEN]
            do = [{"device": label, "action": "cover.close_cover", "data": {}}]
            self.replies = [{"answer": "", "about_house": True, "do": do, "suggestions": []}]
            return await super().complete(*args, **kwargs)

    await enable(hm, Closes([]))
    text = "het is hier binnen veel te donker, kun je daar iets aan doen?"
    label = hm.ai.labels.to_label[SCREEN]
    rooms = hm.house_facts(text, also=("garden",))["rooms"].values()
    assert [r["devices"][label]["state"] for r in rooms if label in r.get("devices", {})] == [
        "open"
    ]
    await hm.talk(text, "nl", 3, ADMIN)
    assert house.state() == rolled_in
    await hm.stop()


SAID = {
    "nl": (
        "Tuin zonnescherm",
        [
            "haal het zonnescherm in",
            "rol het zonnescherm op",
            "zonnescherm omhoog",
            "doe het zonnescherm in de tuin in",
            "haal het zonnescherm in, het gaat regenen",
            "kun je het zonnescherm inrollen?",
            "haal de zonwering in",
            "doe het zonnescherm dicht",
        ],
        [
            "doe het zonnescherm uit",
            "doe het zonnescherm in de tuin uit",
            "zonnescherm omlaag",
            "laat het zonnescherm zakken",
            "doe het zonnescherm open",
        ],
    ),
    "en": (
        "Garden awning",
        ["bring in the awning", "roll up the garden awning", "retract the awning", "awning in"],
        ["roll out the awning", "put the awning out", "lower the garden awning", "awning down"],
    ),
    "de": (
        "Markise",
        ["fahr die Markise ein", "hol die Markise ein", "Markise rein", "mach die Markise zu"],
        ["fahr die Markise aus", "roll die Markise aus", "Markise raus", "Markise runter"],
    ),
    "fr": (
        "Store banne",
        ["rentre le store", "enroule le store", "remonte le store banne", "ferme le store banne"],
        ["sors le store", "déroule le store", "descends le store banne", "ouvre le store banne"],
    ),
}


@pytest.mark.parametrize("lang", list(SAID))
@pytest.mark.parametrize("closed_is_in", [True, False])
async def test_in_and_out_as_people_say_it(tmp_path: Path, lang: str, closed_is_in: bool) -> None:
    """Up is in and down is out, and so it goes on a motor that has it the other way round."""
    name, ins, outs = SAID[lang]

    def add(ha: Any) -> None:
        ha.model.entities[SCREEN] = replace(ha.model.entities[SCREEN], name=name)

    house = await summer(tmp_path, prepare=add, warm=20.0, closed_is_in=closed_is_in)
    rolled_in, out = ("closed", "open") if closed_is_in else ("open", "closed")
    for said, was, then in [
        *((one, out, rolled_in) for one in ins),
        *((one, rolled_in, out) for one in outs),
    ]:
        await house.hand(was)
        answer = await house.hm.talk(said, lang, 3, ADMIN)
        assert house.state() == then, (said, answer["text"])
    await house.hm.stop()


@pytest.mark.parametrize("closed_is_in", [True, False, None])
async def test_all_the_curtains_and_the_sunscreen(
    tmp_path: Path, closed_is_in: bool | None
) -> None:
    """Every curtain open is no sunscreen out; all shut takes it in, if it is known how."""
    house = await summer(tmp_path, warm=20.0, closed_is_in=closed_is_in, step=None)
    hm = house.hm
    screen_in = "closed" if closed_is_in is not False else "open"
    out = "open" if screen_in == "closed" else "closed"
    await house.hand(screen_in)
    await house.hand("closed", CURTAIN)
    await hm.talk("doe alle gordijnen open", "nl", 3, ADMIN)
    assert (house.state(CURTAIN), house.state()) == ("open", screen_in)
    await house.hand(out)
    answer = await hm.talk("doe alles dicht", "nl", 3, ADMIN)
    if "confirm_do" in answer:
        await hm.orb.confirmed(answer["confirm_do"], True, "nl")
    assert house.state(CURTAIN) == "closed"
    assert house.state() == (out if closed_is_in is None else screen_in)
    await hm.stop()


async def test_is_it_out(tmp_path: Path) -> None:
    house = await summer(tmp_path, warm=20.0, closed_is_in=False)
    await house.hand("open", CURTAIN)
    await house.hand("closed")  # out, on this motor
    said = (await house.hm.talk("welke raambekleding staat open?", "nl", 3, ADMIN))["text"]
    assert "zonnescherm" in said  # a question counts it with the others; an order does not
    await house.hand("closed")  # out, on this motor
    assert "is open" in (await house.hm.talk("is het zonnescherm uit?", "nl", 3, ADMIN))["text"]
    await house.hand("open")
    assert "is dicht" in (await house.hm.talk("is het zonnescherm uit?", "nl", 3, ADMIN))["text"]
    said = (await house.hm.talk("is het zonnescherm opgerold?", "nl", 3, ADMIN))["text"]
    assert "is dicht" in said
    for lang, stop, stopped in (
        ("nl", "stop het zonnescherm", "gestopt"),
        ("en", "stop the awning", "stopped"),
        ("de", "stopp die Markise", "gestoppt"),
        ("fr", "arrête le rideau", "arrêté"),
    ):
        assert stopped in (await house.hm.talk(stop, lang, 3, ADMIN))["text"]
    await house.hm.stop()


@pytest.mark.parametrize("closed_is_in", [True, False])
async def test_the_logbook_says_in_and_out(tmp_path: Path, closed_is_in: bool) -> None:
    """ "Opened, because it storms" is what the motor did, and not what happened."""
    house = await summer(tmp_path, closed_is_in=closed_is_in)
    await house.run(30)
    await house.weather("sunny", wind_speed=60.0)
    await house.run(10)
    admin = Viewer(ADMIN, "Demo", 4, True)
    lines = (await logbook(house.hm, admin, ADMIN, "nl"))["items"]
    said = [line["text"] for line in lines if "zonnescherm" in line.get("text", "")]
    assert [("ingehaald" in one, "uitgerold" in one) for one in said if "Ik heb" in one] == [
        (True, False),
        (False, True),
    ]
    await house.hm.stop()


# -- the second look: what else is in the sentence, and how far ------------------------------------

BESIDE = {
    "nl": [
        "doe de lamp bij het zonnescherm uit",
        "doe het licht onder het zonnescherm uit",
        "dim de lamp onder het zonnescherm",
        "zet de muziek bij het zonnescherm uit",
    ],
    "en": ["dim the light under the awning down", "turn off the light under the awning"],
    "de": ["mach das Licht unter der Markise aus", "mach das Licht an der Markise an"],
    "fr": ["baisse la lumière du store banne", "éteins la lumière sous le store banne"],
}


@pytest.mark.parametrize("lang", list(BESIDE))
async def test_a_lamp_beside_the_sunscreen(tmp_path: Path, lang: str) -> None:
    """The sunscreen says which lamp: it does not move itself, whichever way it is."""

    def add(ha: Any) -> None:
        ha.model.entities[SCREEN] = replace(ha.model.entities[SCREEN], name=SAID[lang][0])

    house = await summer(tmp_path, prepare=add, warm=20.0)
    lamp = "light.garden"  # the lamps out there, as one
    for said in BESIDE[lang]:
        for was in ("open", "closed"):
            await house.hand(was)
            await house.ha.simulate(lamp, "on", by=Source.PERSON)
            answer = await house.hm.talk(said, lang, 3, ADMIN)
            assert (house.calls(), house.state()) == ([], was), (said, answer["text"])
    await house.ha.simulate(lamp, "on", by=Source.PERSON)
    off = {"nl": 0, "en": 1, "de": 0, "fr": 1}[lang]
    await house.hm.talk(BESIDE[lang][off], lang, 3, ADMIN)
    assert house.state(lamp) == "off"
    await house.hm.stop()


async def test_what_is_around_the_order(tmp_path: Path) -> None:
    """Why somebody wants it says nothing about the way it goes; an English screen is a tablet."""
    house = await summer(tmp_path, warm=20.0)
    hm = house.hm
    await house.hand("closed")
    await hm.talk("doe het zonnescherm uit, het is te licht binnen", "nl", 3, ADMIN)
    assert house.state() == "open"
    await hm.talk("Roll up the sunshade", "en", 3, ADMIN)
    assert house.state() == "closed"
    for asked in (
        "How do I show HouseMind on a wall screen?",
        "Can I turn the text on the screen up?",
    ):
        said = (await hm.talk(asked, "en", 3, ADMIN))["text"]
        assert "awning" not in said and "sunscreen" not in said, said
    assert "closed" in (await hm.talk("is the sunshade out?", "en", 3, ADMIN))["text"]
    await hm.stop()


@pytest.mark.parametrize("closed_is_in", [True, False])
async def test_how_far_in_and_out(tmp_path: Path, closed_is_in: bool) -> None:
    """Up and in is less far out, whatever its motor calls nought; and so she says it."""

    def add(ha: Any) -> None:
        one = replace(ha.model.entities[SCREEN], supported_features=15)
        ha.model.entities[SCREEN] = one

    house = await summer(tmp_path, prepare=add, warm=20.0, closed_is_in=closed_is_in)
    for said, lang, was, then in (
        ("haal het zonnescherm 20% in", "nl", 0, 0),
        ("haal het zonnescherm 20% in", "nl", 50, 30),
        ("zonnescherm 20% omhoog", "nl", 50, 30),
        ("zonnescherm 20% omlaag", "nl", 50, 70),
        ("zet het zonnescherm wat hoger", "nl", 0, 0),
        ("zet het zonnescherm wat hoger", "nl", 50, 25),
        ("doe het zonnescherm 40% dicht", "nl", 100, 60),
        ("zet het zonnescherm op 30%", "nl", 100, 30),
        ("rol het zonnescherm in tot 30%", "nl", 100, 30),
        ("bring the sunshade 20% in", "en", 50, 30),
        ("Sonnenschutz 20 % höher", "de", 50, 30),
        ("mets la protection solaire à 30 %", "fr", 0, 30),
    ):
        at = was if closed_is_in else 100 - was
        state = "closed" if at == 0 else "open"
        await house.ha.simulate(SCREEN, state, {"current_position": at}, by=Source.PERSON)
        before = len(house.ha.calls)
        answer = (await house.hm.talk(said, lang, 3, ADMIN))["text"]
        asked = [c[2]["position"] for c in house.ha.calls[before:]]
        assert asked == ([] if was == then else [then if closed_is_in else 100 - then]), said
        assert f"{then}%" in answer.replace("\u202f", "").replace(" %", "%"), (said, answer)
    await house.hm.stop()


@pytest.mark.parametrize("somebody", [False, True])
@pytest.mark.parametrize("evening", [None, "observe", "propose"])
async def test_nobody_shuts_them_in_the_evening(
    tmp_path: Path, evening: str | None, somebody: bool
) -> None:
    """Where the evening rule does nothing, HouseMind opens what it shut itself: before, the room
    stayed dark until somebody opened it."""
    at = datetime(2026, 9, 8, 14, 0, tzinfo=UTC)
    house = await summer(tmp_path, at=at, rooms=("covers_shade@living",))
    if evening is not None:
        await house.hm.set_admin_step("covers_close_dark@living", evening, ADMIN)
    await house.run(20)
    assert house.state(CURTAIN) == "closed"
    if somebody:
        while house.clock.now().hour < 17:
            await house.run(30, step=300)
        await house.ha.simulate(PRESENCE, "on")
    while house.clock.now().hour < 18 or house.clock.now().minute < 15:
        await house.run(5)
    assert house.state(CURTAIN) == "open"
    assert house.calls(CURTAIN)[:2] == ["close_cover", "open_cover"]
    await house.hm.stop()


async def test_shut_over_the_night(tmp_path: Path) -> None:
    """The house goes to sleep with them shut: they open when it is up again, not at night. By
    then it is light, and the sun does not reach the window yet."""
    at = datetime(2026, 9, 8, 14, 0, tzinfo=UTC)
    house = await summer(tmp_path, at=at, rooms=("covers_shade@living",))
    await house.run(20)
    house.mode(HouseMode.SLEEP)
    assert house.hm.world is not None
    while house.clock.now().hour != 5 or house.clock.now().minute < 30:
        house.hm.world.modes.set_manual(HouseMode.SLEEP, house.clock.now())
        await house.run(5)
    assert house.state(CURTAIN) == "closed"
    house.hm.world.modes.set_manual(HouseMode.HOME, house.clock.now())
    await house.run(5)
    assert house.state(CURTAIN) == "open"
    await house.hm.stop()


async def test_who_comes_in_at_dusk(tmp_path: Path) -> None:
    """The evening shuts them at eight degrees here: no opening at six, to shut a minute later."""
    at = datetime(2026, 9, 8, 14, 0, tzinfo=UTC)
    rooms = ("covers_shade@living", "covers_close_dark@living")
    house = await summer(tmp_path, at=at, rooms=rooms)
    assert house.hm.learning is not None
    key = ("covers_close_dark", "living", "*", "sun_elevation")
    house.hm.learning.values[key] = (8.0, 9.0, house.clock.now())
    while house.clock.now().hour < 17 or house.clock.now().minute < 25:
        await house.run(5)
    await house.ha.simulate(PRESENCE, "on")
    await house.run(15)
    assert house.calls(CURTAIN) == ["close_cover"]
    await house.hm.stop()


async def test_let_out_in_the_rain_and_then_it_blows(tmp_path: Path) -> None:
    """Who let it out in the rain did not see that wind."""
    house = await summer(tmp_path, warm=20.0)
    await house.weather("rainy")
    await house.run(5)
    await house.hand("open")
    await house.run(3)
    assert house.state() == "open"
    await house.weather("rainy", **HARD)
    await house.run(2)
    assert house.state() == "closed"
    await house.hm.stop()


async def test_let_out_in_gusts_that_come_and_go(tmp_path: Path) -> None:
    """They saw this wind: half an hour theirs, also when it is quiet for a while in between."""
    house = await summer(tmp_path, warm=20.0)
    gusts, quiet = {"wind_gust_speed": 42.0}, {"wind_gust_speed": 38.0}
    await house.weather(**gusts)
    await house.run(5)
    await house.hand("open")
    await house.run(5)
    await house.weather(**quiet)
    await house.run(7)
    await house.weather(**gusts)
    await house.run(14)
    assert house.state() == "open"
    await house.run(8)
    assert house.state() == "closed"
    await house.hm.stop()


@pytest.mark.parametrize("by", ["housemind", "person"])
async def test_not_reachable_after_a_restart(tmp_path: Path, by: str) -> None:
    """It was out, and since HouseMind started again nobody can reach it: they hear of it."""
    house = await summer(tmp_path, warm=20.0 if by == "person" else 24.5)
    if by == "person":
        await house.hand("open")
    await house.run(10)
    assert house.state() == "open"
    await house.hm.stop()
    await house.ha.simulate(SCREEN, "unavailable")
    hm = HouseMind(house.clock, house.ha, Paths([ROOT / "knowledge"], tmp_path), set())
    await hm.start(autorun=False)
    again = House(hm, house.clock, house.ha)
    await again.weather("rainy", **STORM)
    await again.run(8)
    assert len(told(again)) == 1
    await hm.stop()


@pytest.mark.parametrize(
    ("name", "sunscreen"),
    [
        ("Projector screen", False),
        ("Screen beamer", False),
        ("Screen thuisbioscoop", False),
        ("Screen zuid", True),
        ("Zonnescherm bij de beamer", True),
    ],
)
async def test_a_screen_to_look_at(tmp_path: Path, name: str, sunscreen: bool) -> None:
    house = await summer(
        tmp_path, prepare=lambda ha: cover(ha, "cover.one", name, "living", None), step=None
    )
    assert house.hm.a_screen("cover.one") is sunscreen
    await house.hm.stop()
