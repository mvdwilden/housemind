"""Namen en indeling, the rules (E14.3, design 130): what could be clearer in Home Assistant, in
any house. First what the house does itself; nothing HouseMind is not sure of is ticked. Each
test fails without the build; what it checks is its docstring."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from housemind.brain import naming
from housemind.brain.names import Names, load_lexicons
from housemind.core.model import Area, Category, Device, Entity, HouseModel, Label
from housemind.ha.translate import aims_of
from housemind.knowledge.labels import load_label_hints
from housemind.knowledge.naming import load_naming_words

KNOWLEDGE = [Path(__file__).resolve().parents[1] / "knowledge"]
LEXICONS = load_lexicons(KNOWLEDGE)
HINTS, WORDS = load_label_hints(KNOWLEDGE), load_naming_words(KNOWLEDGE)
ROOMS = {"living": "Woonkamer", "kitchen": "Keuken", "hall": "Hal", "closet": "Meterkast"}


class Building:
    """A house put together device by device."""

    def __init__(self, rooms: dict[str, str] = ROOMS, language: str = "nl") -> None:
        self.model = HouseModel()
        self.language = language
        self.configured: list[naming.Configured] = []
        for area_id, name in rooms.items():
            self.model.areas[area_id] = Area(area_id, name)

    def device(
        self, name: str, area_id: str | None, entity_id: str, *parts: str, **kw: Any
    ) -> Building:
        of_entity = {k: kw.pop(k) for k in ("device_class", "platform") if k in kw}
        device_id = f"d-{entity_id}"
        self.model.devices[device_id] = Device(device_id, name, area_id, **kw)
        for i, one in enumerate((entity_id, *parts)):
            extra = of_entity if i == 0 else {}
            self.model.entities[one] = Entity(
                one, f"r-{one}", name, device_id, unique_id=f"u-{one}", **extra
            )
        return self

    def lamps(self, style: str, area_id: str = "living", count: int = 6) -> Building:
        for i in range(1, count + 1):
            room = self.model.areas[area_id].name
            name = style.format(room=room, n=i)
            self.device(name, area_id, f"light.{area_id}_{i}")
        return self

    def automation(
        self, name: str, *parts: str, category: str | None = None, **kw: Any
    ) -> Building:
        entity_id = f"automation.a{len(self.configured)}"
        categories = {"automation": category} if category else {}
        self.model.entities[entity_id] = Entity(
            entity_id,
            f"r-{entity_id}",
            name,
            unique_id=entity_id,
            categories=categories,
            labels=kw.pop("labels", ()),
        )
        self.configured.append(naming.Configured(entity_id, "automation", name, parts, **kw))
        return self

    def house(self, **kw: Any) -> naming.House:
        return naming.House(
            self.model,
            LEXICONS[self.language],
            Names(self.model, LEXICONS).ordinary,
            HINTS,
            WORDS,
            self.language,
            configured=tuple(self.configured),
            all_lamps="Alle lampen",
            lamps="Lampen",
            **kw,
        )

    def find(self, kind: str, **kw: Any) -> dict[str, naming.Proposal]:
        return {p.name: p for p in naming.find(self.house(**kw)) if p.kind == kind}


# -- the name ----------------------------------------------------------------------------------


def test_a_house_with_clear_names_gets_no_proposals() -> None:
    """Short names, each in its room: nothing to say. Nor about a number, a year or a word
    HouseMind does not know."""
    b = Building()
    for name in ("Leeslamp", "Lamp 2", "Ledstrip links", "Bolletje", "Sfeerlamp 2024", "OLED"):
        b.device(name, "living", f"light.{name.lower().replace(' ', '_')}")
    assert naming.find(b.house()) == []


def test_the_room_in_front_stays_where_the_house_does_it_so() -> None:
    """Most names begin with the room: that stays. Only the ones that do it another way are
    named, with the same sign in between."""
    b = Building().lamps("{room} - Lamp {n}")
    b.device("Presence Sensor - Keuken", "kitchen", "binary_sensor.p", device_class="occupancy")
    found = b.find("name")
    assert {n: p.to for n, p in found.items()} == {
        "Presence Sensor - Keuken": "Keuken - Presence Sensor"
    }
    assert found["Presence Sensor - Keuken"].why == "style"


def test_what_is_left_alone_says_too_how_the_house_does_it() -> None:
    """The lamps hang in groups and are left alone: they get no new name, but they do say that
    this house puts the room in front, and their names are taken (found in a real house,
    07-12-2026)."""
    b = Building().lamps("{room} - Lamp {n}")
    b.model.left_alone |= {f"light.living_{i}" for i in range(1, 7)}
    b.device("Lamp 1 - Woonkamer", "living", "light.l")
    b.device("Presence Sensor - Keuken", "kitchen", "binary_sensor.p", device_class="occupancy")
    assert {n: p.to for n, p in b.find("name").items()} == {
        "Lamp 1 - Woonkamer": "Woonkamer - Lamp 7",
        "Presence Sensor - Keuken": "Keuken - Presence Sensor",
    }


def test_the_room_goes_out_where_an_administrator_wants_it_so() -> None:
    """'Kamer in de naam: weghalen': the short name, as Home Assistant advises."""
    b = Building().lamps("{room} - Lamp {n}", count=2).device("Leeslamp", "living", "light.r")
    found = b.find("name", style=naming.SHORT)
    assert {n: p.to for n, p in found.items()} == {
        "Woonkamer - Lamp 1": "Lamp 1",
        "Woonkamer - Lamp 2": "Lamp 2",
    }
    assert b.find("name", style=naming.KEEP) == {}


def test_what_is_left_of_a_name_says_what_it_is() -> None:
    """Without the room, only whose it is ("Sophie"), which one ("links") or another room would be
    left: that is no name for a thing. With an ordinary word for it, it gets that word; else the
    name stays as it is (found in a real house, 07-12-2026)."""
    b = Building()
    for name in ("Woonkamer Sophie", "Woonkamer links", "Woonkamer Keuken", "Woonkamer Radio"):
        b.device(name, "living", f"media_player.{name[-3:].lower()}")
    b.device("Woonkamer - Sophie", "living", "light.s").device(
        "Woonkamer Links", "living", "light.l"
    )
    b.device("WKR Daan", "living", "media_player.w")
    people = {"sophie", "daan"}
    found = b.find("name", style=naming.SHORT, person=lambda w: w.lower() in people)
    assert {n: p.to for n, p in found.items()} == {
        "Woonkamer Radio": "Radio",
        "Woonkamer - Sophie": "Lamp Sophie",
        "Woonkamer Links": "Lamp links",
        "WKR Daan": "Woonkamer Daan",
    }


def test_a_technical_name_becomes_what_it_is() -> None:
    """A lamp called after its type is a lamp. Where HouseMind has no word for it, a person
    says it: that one is never ticked."""
    b = Building().device("SW_0x00158d0001", "living", "light.x", manufacturer="Acme")
    b.device("TDX-3400-4F2A9D", "living", "media_player.y")
    found = b.find("name")
    assert found["SW_0x00158d0001"].to == "Lamp" and found["SW_0x00158d0001"].ticked
    unknown = found["TDX-3400-4F2A9D"]
    assert unknown.to == "" and not unknown.ticked and unknown.why == "technical"


def test_what_is_clear_in_a_technical_name_stays() -> None:
    """'Wasmachine 0x00158d0001' is the washing machine; only the code goes."""
    b = Building().device("Wasmachine 0x00158d0001", "kitchen", "switch.w")
    assert b.find("name")["Wasmachine 0x00158d0001"].to == "Wasmachine"


def test_a_short_room_is_written_out() -> None:
    """WKR fits one room: the living room. A word that fits two rooms, or is a word itself,
    stays."""
    b = Building().device("WKR lampje", "living", "light.a").device("TV spots", "living", "light.b")
    found = b.find("name", style=naming.KEEP)
    assert found["WKR lampje"].to == "Woonkamer - Lampje" and found["WKR lampje"].why == "short"
    assert "TV spots" not in found


def test_an_address_goes_out_of_a_name() -> None:
    """A postcode with the house number, as some cameras have it."""
    b = Building().device("1234AB21 - Voordeur", "hall", "camera.f")
    found = b.find("name")["1234AB21 - Voordeur"]
    assert found.to == "Voordeur" and found.why == "postcode"


def test_a_group_of_lamps_is_not_called_after_its_room() -> None:
    """The group 'Keuken' in the kitchen becomes 'Alle lampen'."""
    b = Building()
    for i in (1, 2, 3):
        b.device(f"Lamp {i}", "kitchen", f"light.k{i}")
    b.model.entities["light.kitchen"] = Entity(
        "light.kitchen", "r", "Keuken", area_id="kitchen", unique_id="g", platform="group"
    )
    b.model.groups["light.kitchen"] = ["light.k1", "light.k2", "light.k3"]
    b.model.group_area["light.kitchen"] = "kitchen"
    found = b.find("name")["Keuken"]
    assert found.to == "Alle lampen" and found.why == "as_room" and found.on == "entity"


def test_the_same_name_twice_in_a_room_gets_a_number() -> None:
    """Two lamps 'Lamp' in one room; in another room the same name is fine. One television that
    two integrations see is one television."""
    b = Building()
    for entity_id, area in (("light.a", "living"), ("light.b", "living"), ("light.c", "hall")):
        b.device("Staande lamp", area, entity_id)
    b.device("Televisie", "living", "media_player.t", platform="cast")
    b.device("Televisie", "living", "media_player.u", platform="tv")
    found = [p for p in naming.find(b.house()) if p.kind == "name"]
    assert [(p.entity_id, p.to) for p in found] == [("light.b", "Staande lamp 2")]


def test_two_proposals_never_give_two_things_one_name() -> None:
    """Two technical lamps in one room: 'Lamp' and 'Lamp 2', also beside one that is called
    'Lamp' already."""
    b = Building().device("Lamp", "living", "light.z")
    b.device("SW_0x00158d0001", "living", "light.x").device("SW_0x00158d0002", "living", "light.y")
    names = {p.to for p in b.find("name").values()}
    assert names == {"Lamp 2", "Lamp 3"}


def test_programs_phones_and_what_is_left_alone_do_not_count() -> None:
    """A program, a phone, something switched off and something on 'Met rust laten'."""
    b = Building().device("0xABCDEF12345", "living", "light.a", service=True)
    b.device("0xABCDEF12346", "living", "light.b", disabled=True)
    b.device("0xABCDEF12347", "living", "light.c", platform="mobile_app")
    b.device("0xABCDEF12348", "living", "light.d")
    b.model.left_alone.add("light.d")
    assert naming.find(b.house()) == []


def test_another_language() -> None:
    """The word is in the language of the house."""
    b = Building({"living": "Wohnzimmer"}, "de").device("SW_0x00158d0001", "living", "light.x")
    assert b.find("name")["SW_0x00158d0001"].to == "Lampe"


# -- the room ----------------------------------------------------------------------------------


def test_the_name_says_the_room() -> None:
    """Without a room, and the name mentions one: that room. Without a word of it, a person
    chooses."""
    b = Building().device("Lamp Keuken", None, "light.a").device("Schemerlamp", None, "light.b")
    found = b.find("room")
    assert found["Lamp Keuken"].to == "kitchen" and found["Lamp Keuken"].ticked
    assert found["Lamp Keuken"].joins  # and it says what that means
    assert found["Schemerlamp"].to == "" and not found["Schemerlamp"].ticked


def test_another_room_is_a_careful_proposal() -> None:
    """The name mentions another room than where it is – a switch in the meter cupboard that
    switches the kitchen. It would join that room's rules: said, and not ticked."""
    b = Building().device("Keuken spots", "closet", "switch.a")
    found = b.find("room")["Keuken spots"]
    assert found.to == "kitchen" and found.joins and not found.ticked


def _cupboard() -> Building:
    b = Building()
    for i, name in enumerate(("Keuken spots", "Hal groep", "Woonkamer zonwering", "TV groep")):
        b.device(name, "closet", f"switch.g{i}")
    for label in ("Curtains", "Media"):
        b.model.labels[label.lower()] = Label(label.lower(), label)
    return b


def test_the_groups_of_a_meter_cupboard_stay_there() -> None:
    """Three switches or more in one room that are called after other rooms: they give the house
    its power. Nobody wants them in the kitchen, where a rule could switch them off, or among the
    curtains (found in a real house, 07-12-2026)."""
    b = _cupboard()
    assert b.find("room") == {} and b.find("label") == {}
    b.device("Keuken lamp", "closet", "light.l")  # a lamp in the cupboard is another matter
    assert list(b.find("room")) == ["Keuken lamp"]
    b.device("Zonwering", "living", "switch.z")  # and a socket in a room too
    assert {n: p.to for n, p in b.find("label").items()} == {"Zonwering": "curtains"}


def test_a_switch_in_the_cupboard_that_is_a_lamp_may_go() -> None:
    """HouseMind knows for sure that it switches lamps in the kitchen: there it belongs."""
    roles = {"switch.g0": "light"}
    found = _cupboard().find("room", roles=roles, sure=frozenset(roles))
    assert {n: p.to for n, p in found.items()} == {"Keuken spots": "kitchen"}
    assert not found["Keuken spots"].ticked


def test_a_door_between_two_rooms_stays_where_it_is() -> None:
    """'Deur Keuken' in the hall is the door from the hall to the kitchen. And a person who gave
    one part a room of its own knows better."""
    b = Building().device("Deur Keuken", "hall", "binary_sensor.d", device_class="door")
    b.device("Lamp Keuken", "hall", "light.a")
    b.model.entities["light.a"] = replace(b.model.entities["light.a"], area_id="hall")
    assert b.find("room") == {}


def test_an_automation_that_steers_the_whole_room_is_named() -> None:
    """It would go along with 'Alles uit': said, and not ticked."""
    b = Building().device("Lamp Keuken", None, "light.a")
    b.automation("Alles uit", "lighting", aims=("area:kitchen",))
    found = b.find("room")["Lamp Keuken"]
    assert found.warns == ("Alles uit",) and not found.ticked


def test_what_an_automation_aims_at() -> None:
    """Rooms, floors and labels it steers as a whole, also in a template; no device."""
    config = {
        "actions": [
            {"action": "light.turn_off", "target": {"area_id": ["kitchen"], "label_id": "lights"}},
            {"action": "light.turn_on", "target": {"entity_id": "light.x"}},
            {"variables": {"all": "{{ floor_entities('Boven') }}"}},
        ]
    }
    assert {"area:kitchen", "label:lights", "floor:boven"} <= set(aims_of(config))
    assert not any("light.x" in aim for aim in aims_of(config))


# -- the label and the category ----------------------------------------------------------------


def test_one_lamp_misses_the_label_of_all_the_others() -> None:
    """Nine of ten lamps have 'Lights': the tenth may have it too. In a house that labels two of
    ten, nobody said so."""
    b = Building().lamps("Lamp {n}", count=10)
    b.model.labels["lights"] = Label("lights", "Lights")
    for i in range(1, 10):
        device = f"d-light.living_{i}"
        b.model.devices[device] = replace(b.model.devices[device], labels=("lights",))
    found = b.find("label")
    assert list(found) == ["Lamp 10"] and found["Lamp 10"].to == "lights"
    assert found["Lamp 10"].on == "device"
    for i in range(1, 8):
        device = f"d-light.living_{i}"
        b.model.devices[device] = replace(b.model.devices[device], labels=())
    assert b.find("label") == {}


def test_a_socket_gets_the_label_of_what_hangs_on_it() -> None:
    """Home Assistant sees a switch, HouseMind knows a lamp hangs on it: the label the house
    already has for that, in whatever language. Without one: a new label, unticked. What only an
    AI said is unticked too."""
    b = Building().device("Hoek", "living", "switch.a")
    roles = {"switch.a": "light"}
    new = b.find("label", roles=roles, sure=frozenset(roles))["Hoek"]
    assert new.to == "new:light" and not new.ticked
    b.model.labels["l1"] = Label("l1", "Éclairage")
    known = b.find("label", roles=roles, sure=frozenset(roles))["Hoek"]
    assert known.to == "l1" and known.ticked and known.helps
    unsure = b.find("label", roles=roles)["Hoek"]
    assert unsure.ai and not unsure.ticked


def test_a_socket_that_is_ordered_already_gets_no_other_label() -> None:
    """Someone gave it 'Energie': that says what it is for, whatever its name says."""
    b = Building().device("Zonwering", "living", "switch.z")
    b.model.labels |= {"c": Label("c", "Curtains"), "e": Label("e", "Energie")}
    assert b.find("label")["Zonwering"].to == "c"
    b.model.devices["d-switch.z"] = replace(b.model.devices["d-switch.z"], labels=("e",))
    assert b.find("label") == {}


def test_an_automation_gets_the_category_it_is_about() -> None:
    """The house's own category for lamps, whatever it is called; one that has a category keeps
    it, and one about two things gets none."""
    b = Building()
    b.model.categories["c1"] = Category("c1", "automation", "Lights")
    b.automation("Gang bij beweging", "lighting").automation("Tuin", "covers", category="c1")
    b.automation("Filmavond", "lighting", "media")
    found = b.find("category")
    assert {n: p.to for n, p in found.items()} == {"Gang bij beweging": "c1"}
    assert found["Gang bij beweging"].ticked


def test_an_automation_that_also_sends_a_message_is_not_about_messages() -> None:
    """It does something HouseMind has no word for, and tells so: then HouseMind does not know
    what it is about. One that only tells is about messages."""
    b = Building()
    b.model.categories["m"] = Category("m", "automation", "Meldingen")
    b.automation("Planning", "messages", "other").automation("Post", "messages")
    assert {n: p.to for n, p in b.find("category").items()} == {"Post": "m"}


def test_a_new_category_only_where_it_helps() -> None:
    """Three automations need no categories; from five on HouseMind proposes one, unticked."""
    b = Building()
    for i in range(4):
        b.automation(f"Gordijn {i}", "covers")
    assert b.find("category") == {}
    b.automation("Gordijn 5", "covers")
    found = b.find("category")
    assert len(found) == 5 and {p.to for p in found.values()} == {"new:covers"}
    assert not any(p.ticked for p in found.values())


def test_an_automation_goes_with_its_family() -> None:
    """Those that begin with 'Batterij - ' are in one category: so is the new one."""
    b = Building()
    b.model.categories["c9"] = Category("c9", "automation", "Zonnedak")
    for what in ("laden", "ontladen", "rusten"):
        b.automation(f"Batterij - {what}", category="c9")
    b.automation("Batterij - sparen")
    found = b.find("category")["Batterij - sparen"]
    assert found.to == "c9" and found.why == "family" and found.ticked


# -- what an AI says ---------------------------------------------------------------------------


def test_an_ai_s_word_is_unticked_and_only_a_plain_one_counts() -> None:
    """'Versterker' for a technical name: 'van AI', unticked. Not a make, a type, a room or a
    code; not what it is called already."""
    b = Building().device(
        "TDX-3400-4F2A9D", "living", "media_player.y", manufacturer="Acme", model="TDX-3400"
    )
    house = b.house()
    thing = naming.for_an_ai(house)[0]
    assert thing.name == "TDX-3400-4F2A9D"
    for said in ("Acme versterker", "TDX-3400", "Versterker woonkamer", "unknown", "x", "A1 B2"):
        assert naming.said_by_ai(house, thing, said) is None, said
    assert naming.said_by_ai(house, thing, "versterker") == "Versterker"
    found = b.find("name", names={thing.target: "Versterker"})["TDX-3400-4F2A9D"]
    assert found.to == "Versterker" and found.ai and not found.ticked


def test_a_small_unknown_word_only_goes_to_an_ai() -> None:
    """'vebus' may be made up by an integration, or a word HouseMind does not know: it is not
    named as technical, unless an AI has a better word."""
    b = Building().device("vebus", "closet", "sensor.v")
    assert b.find("name") == {}
    assert [t.name for t in naming.for_an_ai(b.house())] == ["vebus"]
    found = b.find("name", names={"d-sensor.v": "Omvormer"})["vebus"]
    assert found.to == "Omvormer" and found.why == "technical" and not found.ticked


def test_no_camera_lock_or_alarm_goes_to_an_ai() -> None:
    """What guards the house stays in the house; nor what was left as it is."""
    b = Building().device("CAM_0x00158d0001", "hall", "sensor.a", "camera.a")
    b.device("DL_0x00158d0001", "hall", "sensor.b", "lock.b")
    b.device("AL_0x00158d0001", "hall", "sensor.c", "alarm_control_panel.c")
    b.device("XX_0x00158d0001", "hall", "sensor.d")
    assert [t.name for t in naming.for_an_ai(b.house())] == ["XX_0x00158d0001"]
    assert naming.for_an_ai(b.house(), {"naming_name:d-sensor.d"}) == []


def test_what_helps_housemind_comes_first() -> None:
    """A room and a clear name make HouseMind wiser: those are on top."""
    b = Building().lamps("Lamp {n}", count=20)
    b.model.labels["lights"] = Label("lights", "Lights")
    for i in range(1, 20):
        device = f"d-light.living_{i}"
        b.model.devices[device] = replace(b.model.devices[device], labels=("lights",))
    b.device("Lamp Keuken", None, "light.a")
    found = naming.find(b.house())
    assert found[0].kind == "room" and found[0].helps and not found[-1].helps
