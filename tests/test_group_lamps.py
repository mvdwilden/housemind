"""Lamps in a group, and each lamp its own standen (B-507). The administrator's question
(29-11-2026), with a screenshot from the real house: "Waar komt deze logica vandaan? Ik snap hem
niet." The four lamps of a bedroom, in one Zigbee2MQTT group, each said "Volgt de standen van de
groep WC - Lamp 1" – a lamp in another room, of the same make. The group itself took its standen
"van hetzelfde type als Badkamer": every Zigbee2MQTT group has the same make and model in Home
Assistant. And Vesta called the group "een van de lampen in de slaapkamer", while it is all four
of them. The administrator's choice the same evening: "ik wil dat alle verlichtingen zijn/haar
eigen standen krijgen en niet overnemen van een ander".

Each test fails without the change; what it checks is its docstring."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

from housemind.brain.levels import Standen
from housemind.brain.maintenance import offline
from housemind.core.clock import SimulatedClock
from housemind.core.model import Device, Entity, State
from housemind.runtime import HouseMind
from housemind.server import views
from tests.test_groups import DIMMABLE, _house

GUEST = [f"light.guest_{i}" for i in range(1, 5)]
BATH = ["light.bath_1", "light.bath_2"]
WC = Standen((3, 8, 20, 90), tuple({"kelvin": 2700} for _ in range(4)))
BATH_STANDEN = Standen((10, 30, 60, 100), tuple({"kelvin": 4000} for _ in range(4)))


def _thing(
    ha: Any,
    clock: SimulatedClock,
    entity_id: str,
    name: str,
    area: str,
    make: tuple[str, str],
    members: list[str] | None = None,
) -> None:
    """A lamp or a Zigbee2MQTT group as Home Assistant has it: on a device of its own."""
    device = f"d-{entity_id}"
    ha.model.devices[device] = Device(device, name, area, "mqtt", *make)
    extra: dict[str, Any] = {"device_id": device, "area_id": area}
    attributes: dict[str, Any] = dict(DIMMABLE)
    if members is not None:
        extra |= {"platform": "mqtt", "unique_id": f"{len(members)}_light_zigbee2mqtt"}
        attributes["group_entities"] = members
    ha.model.entities[entity_id] = Entity(entity_id, f"r-{entity_id}", name, **extra)
    ha.states[entity_id] = State(entity_id, "off", attributes, clock.now())


def _real_house(ha: Any, clock: SimulatedClock) -> None:
    """The real house: four downlights of one make in a Zigbee2MQTT group in one room; the
    WC's lamp of that same make, with standen of its own; the bathroom's group of other
    lamps, with standen of its own too."""
    downlight, group = ("Make", "Downlight"), ("Zigbee2MQTT", "Group")
    for i, lamp in enumerate(GUEST, 1):
        _thing(ha, clock, lamp, f"Logeerkamer - Lamp {i}", "guest_room", downlight)
    _thing(ha, clock, "light.guest", "Logeerkamer", "guest_room", group, GUEST)
    _thing(ha, clock, "light.wc_1", "WC - Lamp 1", "toilet", downlight)
    for i, lamp in enumerate(BATH, 1):
        _thing(ha, clock, lamp, f"Badkamer - Spot {i}", "bathroom", ("Other", "Spot"))
    _thing(ha, clock, "light.bath", "Badkamer", "bathroom", group, BATH)


async def _with_standen(tmp_path: Path) -> HouseMind:
    hm, _ha, _clock = await _house(tmp_path, _real_house)
    await hm.levels_save("light.wc_1", WC.to_json())
    await hm.levels_save("light.bath", BATH_STANDEN.to_json())
    return hm


async def test_the_lamps_of_a_group_name_their_group(tmp_path: Path) -> None:
    """Brein › Apparaten: each lamp in the group follows the standen of the group that steers
    it, and says so with that group's name – not the name of a lamp in another room."""
    hm = await _with_standen(tmp_path)
    assert all(hm.model.steered_by.get(lamp) == "light.guest" for lamp in GUEST)
    rows = {r["id"]: r for r in views.devices(hm, "nl")}
    for lamp in GUEST:  # the group on the start values: no other lamp's name anywhere
        assert rows[lamp]["partOf"]["name"] == "Logeerkamer"
        assert rows[lamp]["levels"]["sourceName"] == ""
    await hm.levels_save("light.guest", WC.to_json())
    rows = {r["id"]: r for r in views.devices(hm, "nl")}
    for lamp in GUEST:
        levels = rows[lamp]["levels"]
        assert rows[lamp]["partOf"]["name"] == "Logeerkamer"
        assert levels["edit"] is False
        assert (levels["source"], levels["sourceName"]) == ("group", "Logeerkamer")
        assert levels["pct"] == list(WC.pct)
        assert hm.light_levels.real(lamp, 15) == hm.light_levels.real("light.guest", 15) == 3
    await hm.stop()


async def test_no_lamp_borrows_the_standen_of_another(tmp_path: Path) -> None:
    """A group or a lamp without standen of its own keeps the start values: never those of a
    lamp of the same make (the WC's lamp) nor of another group (the bathroom's). Its lamps
    follow it there too, and work as they always did."""
    hm = await _with_standen(tmp_path)
    rows = {r["id"]: r for r in views.devices(hm, "nl")}
    group = rows["light.guest"]["levels"]
    assert (group["source"], group["sourceName"], group["edit"]) == ("start", "", True)
    assert group["pct"] == list(Standen().pct)
    assert not hm.light_levels.has_stands("light.guest")
    for lamp in GUEST:
        assert hm.light_levels.of(lamp) == (Standen(), "start", "light.guest")
        assert not hm.light_levels.has_stands(lamp)
        assert hm.light_levels.real(lamp, 15) == 15
    assert hm.light_levels.of("light.bath")[1] == "own"
    await hm.stop()


async def test_vesta_calls_a_group_the_lamps_in_it(tmp_path: Path) -> None:
    """Vesta's words for the group are all its lamps – "de lampen in de logeerkamer" – and a
    lamp in it stays one of them. Also in German, with the right case."""
    hm = await _with_standen(tmp_path)
    rows = {r["id"]: r for r in views.devices(hm, "nl")}
    assert rows["light.guest"]["vesta"] == "de lampen in de logeerkamer"
    assert rows["light.guest_1"]["vesta"] == "een van de lampen in de logeerkamer"
    assert hm.names.device("light.guest", "de", "dat").startswith("den Lampen ")
    await hm.stop()


async def test_a_group_is_not_one_lamp_more(tmp_path: Path) -> None:
    """A room with one lamp and a group of just that lamp has one lamp: Vesta says "de lamp
    in de garage", not "een van de lampen"."""

    def garage(ha: Any, clock: SimulatedClock) -> None:
        _thing(ha, clock, "light.garage_1", "Garage - Lamp 1", "garage", ("Make", "Downlight"))
        _thing(
            ha,
            clock,
            "light.garage",
            "Garage",
            "garage",
            ("Zigbee2MQTT", "Group"),
            ["light.garage_1"],
        )

    hm, _ha, _clock = await _house(tmp_path, garage)
    assert hm.names.device("light.garage_1", "nl") == "de lamp in de garage"
    await hm.stop()


async def test_a_silent_group_is_told_by_its_lamps(tmp_path: Path) -> None:
    """A group that stays unavailable for a day is not a message of its own: its lamps are,
    each by itself – so Vesta never says "de lampen … reageert niet"."""
    hm, ha, clock = await _house(tmp_path, _real_house)
    long_ago = clock.now() - timedelta(hours=30)
    for entity_id in ("light.guest", *GUEST):
        ha.states[entity_id] = State(entity_id, "unavailable", dict(DIMMABLE), long_ago)
    found = {f.topic.rsplit(":", 1)[-1] for f in offline(hm.model, ha.states, clock.now())}
    assert "d-light.guest" not in found
    assert {f"d-{lamp}" for lamp in GUEST} <= found
    await hm.stop()
