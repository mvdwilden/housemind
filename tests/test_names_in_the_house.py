"""How Vesta names things, checked against the real house (B-507). The administrator's wish
(29-11-2026): "Kan je alle apparaten nakijken in apparaten en kijk voornamelijk naar de
benamingen en of ze wel overeenkomen … Kijk even of anderen ook verkeerd staan en fix het
maar." In Brein › Apparaten, "Hoe Vesta het zegt" had, for the real house:

- five curtains "een van de gordijnen", as the helper "Gordijnen automatisch" counted as a
  second curtain in each room;
- eight lamps that were all "de lamp boven de eettafel", and two terrace lamps both "de lamp
  links op het terras" (left above, left below);
- "de lamp in de kast" in two bedrooms, and the bathroom's "de lamp op de wc" next to the WC;
- a person as "van der": what was left of a resident's full name;
- "TERRAS zonwering" in the meter cupboard as "de zonwering in de meterkast";
- a gong button and HouseMind's own choice as "de sensor" / "een van de sensoren";
- a Zigbee group's scene as "een van de lampen".

Each test fails without the change; what it checks is its docstring."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from housemind.core.clock import SimulatedClock
from housemind.core.model import Area, Device, Entity, State
from housemind.server import views
from tests.test_group_lamps import _thing
from tests.test_groups import DIMMABLE, _house


def _entity(
    ha: Any,
    clock: SimulatedClock,
    entity_id: str,
    name: str,
    area: str | None,
    device: str | None = None,
    state: str = "off",
) -> None:
    ha.model.entities[entity_id] = Entity(
        entity_id, f"r-{entity_id}", name, area_id=area, device_id=device
    )
    ha.states[entity_id] = State(entity_id, state, dict(DIMMABLE), clock.now())


def _rooms(ha: Any, clock: SimulatedClock) -> None:
    """The real house's rooms and things, in the demo house's rooms where they fit."""
    for area_id, name in (
        ("wc", "WC"),
        ("terrace", "Terras"),
        ("meter", "Meterkast"),
        ("music", "Muziekkamer"),
    ):
        ha.model.areas[area_id] = Area(area_id, name)
    # Curtains next to their helper.
    _entity(ha, clock, "cover.kitchen_curtains", "Gordijnen - Keuken", "kitchen", state="open")
    _entity(
        ha,
        clock,
        "input_boolean.kitchen_curtains_auto",
        "Keuken - Gordijnen automatisch",
        "kitchen",
    )
    # Eight lamps above the dining table, one more lamp in that room.
    for i in range(1, 9):
        _thing(ha, clock, f"light.table_{i}", f"Eettafel - Lamp {i}", "living", ("M", "Bulb"))
    # The terrace: left above and left below.
    for side in ("links boven", "links onder", "rechts boven"):
        lamp = f"light.terrace_{side.replace(' ', '_')}"
        _thing(ha, clock, lamp, f"Terras - {side}", "terrace", ("M", "Wall"))
    # A cupboard lamp in two bedrooms, each next to another lamp.
    for area in ("bedroom", "guest_room"):
        _thing(ha, clock, f"light.{area}_kast", f"{area} - Kast", area, ("M", "Strip"))
        _thing(ha, clock, f"light.{area}_lamp", f"{area} - Lamp", area, ("M", "Bulb"))
    # The bathroom's WC lamp, next to the room WC with its own lamp.
    _thing(ha, clock, "light.bath_wc", "Badkamer - WC Lamp 1", "bathroom", ("M", "Bulb"))
    _thing(ha, clock, "light.wc_lamp", "WC - Lamp 1", "wc", ("M", "Bulb"))
    # A relay in the meter cupboard for the terrace's awning.
    _entity(ha, clock, "switch.terrace_awning", "TERRAS zonwering", "meter")
    # A media player without a room, named after the music room.
    _entity(ha, clock, "media_player.music", "Muziekkamer", None, state="idle")
    # A gong button on a device that only measures.
    ha.model.devices["d-hub"] = Device("d-hub", "Hub", "kitchen", "demo", "M", "Hub")
    _entity(ha, clock, "sensor.hub_temperature", "Hub Temperatuur", None, "d-hub")
    _entity(ha, clock, "button.hub_gong", "Gong afspelen", None, "d-hub")
    # A person.
    _entity(ha, clock, "person.resident", "Anna van der Berg", None, state="home")


async def _names(tmp_path: Path) -> tuple[Any, dict[str, str]]:
    hm, _ha, _clock = await _house(tmp_path, _rooms)
    hm.names.reset(["Anna van der Berg"])
    rows = {r["id"]: r["vesta"] for r in views.devices(hm, "nl")}
    return hm, rows


async def test_a_helper_is_not_one_curtain_more(tmp_path: Path) -> None:
    """The only curtain of the kitchen is "het gordijn in de keuken"; the helper next to it
    is said by its own name, not as a curtain."""
    hm, rows = await _names(tmp_path)
    assert rows["cover.kitchen_curtains"] == "het gordijn in de keuken"
    assert hm.names.device("input_boolean.kitchen_curtains_auto", "nl") == (
        "Keuken Gordijnen automatisch"
    )
    await hm.stop()


async def test_a_word_more_lamps_share_tells_nothing(tmp_path: Path) -> None:
    """Eight lamps above the table are each "een van de lampen boven de eettafel"; the terrace's
    lamps take a second word when one is not enough: "links boven", "links onder"."""
    hm, rows = await _names(tmp_path)
    assert rows["light.table_1"] == "een van de lampen boven de eettafel"
    assert rows["light.terrace_links_boven"] == "de lamp links boven op het terras"
    assert rows["light.terrace_links_onder"] == "de lamp links onder op het terras"
    assert rows["light.terrace_rechts_boven"] == "de lamp rechts op het terras"
    await hm.stop()


async def test_a_spot_another_room_has_too_names_its_room(tmp_path: Path) -> None:
    """A cupboard lamp in two bedrooms says whose room; the bathroom's WC lamp says it is in
    the bathroom, so it is never taken for the WC's."""
    hm, rows = await _names(tmp_path)
    assert rows["light.bedroom_kast"] == "de lamp in de kast in de slaapkamer"
    assert rows["light.guest_room_kast"] == "de lamp in de kast in de logeerkamer"
    assert rows["light.bath_wc"] == "de lamp op de wc in de badkamer"
    await hm.stop()


async def test_a_room_in_the_name_is_where_it_is(tmp_path: Path) -> None:
    """The awning's relay in the meter cupboard is "de zonwering op het terras"; a player
    without a room, named after the music room, is in the music room."""
    hm, rows = await _names(tmp_path)
    assert rows["switch.terrace_awning"] == "de zonwering op het terras"
    assert hm.names.device("media_player.music", "nl").endswith("in de muziekkamer")
    await hm.stop()


async def test_a_button_on_a_measuring_device_says_what_it_does(tmp_path: Path) -> None:
    """A gong button on a device that only measures is "Gong afspelen", not "de sensor"."""
    hm, _rows = await _names(tmp_path)
    assert hm.names.device("button.hub_gong", "nl") == "Gong afspelen"
    await hm.stop()


async def test_no_bits_of_a_persons_name(tmp_path: Path) -> None:
    """A person is never "van der": the small words go with the name they belong to."""
    hm, _rows = await _names(tmp_path)
    assert "van der" not in hm.names.device("person.resident", "nl").replace("Anna van der", "")
    assert hm.names.device("person.resident", "nl") != "van der"
    assert hm.names.tokens("Lamp van der Berg", hm.names.lexicons["nl"]) == ["Lamp"]
    await hm.stop()


async def test_a_groups_scene_is_its_lamps(tmp_path: Path) -> None:
    """A Zigbee2MQTT group's scene belongs to the group's device: Vesta says the group's lamps,
    not "een van de lampen"."""

    def build(ha: Any, clock: SimulatedClock) -> None:
        group = ("Zigbee2MQTT", "Group")
        lamps = [f"light.guest_{i}" for i in (1, 2)]
        for i, lamp in enumerate(lamps, 1):
            _thing(ha, clock, lamp, f"Logeerkamer - Lamp {i}", "guest_room", ("M", "Bulb"))
        _thing(ha, clock, "light.guest", "Logeerkamer", "guest_room", group, lamps)
        _entity(ha, clock, "scene.guest_0", "Scene 0", "guest_room", "d-light.guest")

    hm, _ha, _clock = await _house(tmp_path, build)
    assert hm.names.device("scene.guest_0", "nl") == "de lampen in de logeerkamer"
    await hm.stop()
