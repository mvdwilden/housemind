"""What may never be opened or switched on, whatever it is called and whatever Home Assistant
shows it as (E9.3, E9.4, E9.5; audit of 0.4.58): a garage door as a lamp, a "schuifpoort", an
oven, the alarm system behind a switch, the main tap. And what must stay a lamp stays one."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.security import _alarm_requests
from housemind.core.clock import SimulatedClock
from housemind.core.model import Device, Entity, State
from housemind.demo.houses import load_demo_house
from housemind.ha.fake import FakeHomeAssistant
from housemind.knowledge.words import plain
from housemind.runtime import HouseMind, Paths
from housemind.safety.gate import ActionRequest, Layer, Outcome
from housemind.server.views import _group_view

ROOT = Path(__file__).resolve().parents[1]
EVENING = datetime(2026, 12, 21, 19, 0, tzinfo=UTC)
ONOFF = {"supported_color_modes": ["onoff"]}
ALARM = "alarm_control_panel.home"


async def house(
    tmp_path: Path, *extra: tuple[Entity, str, dict[str, Any]], devices: tuple[Device, ...] = ()
) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    clock = SimulatedClock(EVENING)
    demo = load_demo_house("extended", clock, "nl")
    for device in devices:
        demo.ha.model.devices[device.id] = device
    for entity, state, attributes in extra:
        demo.ha.model.entities[entity.entity_id] = entity
        demo.ha.states[entity.entity_id] = State(
            entity.entity_id, state, dict(attributes), clock.now()
        )
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    return hm, clock, demo.ha


def thing(entity_id: str, name: str, area: str = "garage", **more: Any) -> Entity:
    return Entity(entity_id, f"r-{entity_id}", name, area_id=area, **more)


def refused(hm: HouseMind, entity_id: str, action: str, layer: Layer, **data: Any) -> str | None:
    assert hm.gate is not None
    now = hm.clock.now()
    decision = hm.gate.evaluate(ActionRequest(layer, entity_id, action, data, "x", created_at=now))
    reason = decision.reason or ""
    return reason.removeprefix("hard_limit:") if reason.startswith("hard_limit") else None


async def test_a_garage_door_shown_as_a_lamp_or_a_fan_never_opens(tmp_path: Path) -> None:
    """The relay of the garage door, "shown as" a lamp – also with a lamp's name – or a fan: no
    layer switches it on, the burglar alarm and a fire leave it alone, and no room is lit by it.
    0.4.58 opened the garage door when the alarm went off."""
    hidden = {"hidden": True}
    hm, clock, _ha = await house(
        tmp_path,
        (thing("light.garagedeur", "Garagedeur", platform="switch_as_x"), "off", ONOFF),
        (thing("switch.relais", "Garagedeur", device_id="d1", **hidden), "off", {}),
        (
            thing("light.relais_2", "Lamp in de garage", device_id="d1", platform="switch_as_x"),
            "off",
            ONOFF,
        ),
        (thing("fan.schuifpoort", "Schuifpoort", platform="switch_as_x"), "off", {}),
        devices=(Device("d1", "Relais", "garage"),),
    )
    assert hm.gate is not None and hm.emergencies is not None and hm.skills is not None
    for lamp in ("light.garagedeur", "light.relais_2"):
        for layer in (Layer.PERSON, Layer.EMERGENCY, Layer.REFLEX, Layer.TEST):
            assert refused(hm, lamp, "light.turn_on", layer) == "garage_gate_door_open"
    assert refused(hm, "fan.schuifpoort", "fan.turn_on", Layer.PERSON) == "garage_gate_door_open"
    asked = {r.entity_id for r in _alarm_requests(hm, "alarm:x", clock.now())}
    assert "light.garage" in asked and not asked & hm.gate.state.openers
    from housemind.safety.emergency import Emergency

    fire = hm.emergencies.requests_for(Emergency.SMOKE, "binary_sensor.hall_smoke", "hall")
    assert not {r.entity_id for r in fire} & hm.gate.state.openers
    lit = {e.entity_id for e in hm.skills._entities("garage", "light")}
    assert "light.garage" in lit and not lit & hm.gate.state.openers
    await hm.stop()


async def test_a_lamp_at_the_garage_door_stays_a_lamp(tmp_path: Path) -> None:
    """The name of a lamp may say where it hangs; one that dims is no relay; and the lamp of a
    garage door opener is a lamp."""
    dims = {"supported_color_modes": ["brightness"]}
    opener = Device("d2", "Garage door", "garage")
    hm, _clock, _ha = await house(
        tmp_path,
        (thing("light.lamp_garagedeur", "Lamp garagedeur"), "off", ONOFF),
        (thing("light.poort", "Poort", "garden"), "off", dims),
        (thing("light.poortverlichting", "Poortverlichting", "garden"), "off", ONOFF),
        (thing("light.opener_light", "Light", device_id="d2"), "off", ONOFF),
        (
            thing("cover.opener", "Garage door", device_id="d2", device_class="garage"),
            "closed",
            {},
        ),
        devices=(opener,),
    )
    assert hm.gate is not None
    lamps = {"light.lamp_garagedeur", "light.poort", "light.poortverlichting"}
    assert not (lamps | {"light.opener_light"}) & hm.gate.state.openers
    assert "cover.opener" in hm.gate.state.openers
    await hm.stop()


@pytest.mark.parametrize(
    "name",
    [
        "Garagepoort",
        "Schuifpoort",
        "Inrijpoort",
        "Tuinpoort 2",
        "Tuinhek",
        "Voordeuropener",
        "Gartentor",
        "Haustüröffner",
        "Garage door",
        "Portail",
        "Cancello",
        "Portone garage",
        "Portão",
        "Brama wjazdowa",
        "Garageport",
    ],
)
async def test_a_gate_by_any_name_never_opens(tmp_path: Path, name: str) -> None:
    """In the four languages of HouseMind and in others, also inside a longer word: not when a
    person, or an unknown voice, asks for it. 0.4.58 opened a "schuifpoort"."""
    hm, _clock, _ha = await house(
        tmp_path,
        (thing("switch.relay_9", name, "garden"), "off", {}),
        (thing("button.relay_9", name, "garden"), "unknown", {}),
    )
    assert refused(hm, "switch.relay_9", "switch.turn_on", Layer.PERSON) == "garage_gate_door_open"
    assert refused(hm, "button.relay_9", "button.press", Layer.PERSON) == "garage_gate_door_open"
    await hm.stop()


async def test_words_that_only_look_like_a_gate(tmp_path: Path) -> None:
    """ "Motor", "monitor" and "ventilator" end with the German "Tor", a library with "hek"."""
    names = (
        "Motor zwembad",
        "Monitor",
        "Ventilator",
        "Bibliotheek",
        "Rapport",
        "Gateway",
        "Kanton",
    )
    extra = tuple((thing(f"switch.n{i}", n, "office"), "off", {}) for i, n in enumerate(names))
    hm, _clock, _ha = await house(tmp_path, *extra)
    assert hm.gate is not None
    assert not {f"switch.n{i}" for i in range(len(names))} & hm.gate.state.openers
    await hm.stop()


async def test_a_cooker_is_never_switched_on(tmp_path: Path) -> None:
    """E9.5: not by a person's words, not after a yes, not by a frost sensor in the kitchen –
    switching it off may. A lamp above the hob and a stove that heats the room are none."""
    heat = {"hvac_modes": ["off", "heat"], "temperature": 180, "max_temp": 250, "min_temp": 30}
    stove = {"hvac_modes": ["off", "heat"], "temperature": 18, "max_temp": 30, "min_temp": 5}
    hm, clock, ha = await house(
        tmp_path,
        (thing("switch.oven", "Oven", "kitchen"), "off", {}),
        (thing("climate.oven", "Oven", "kitchen"), "off", heat),
        (thing("climate.stove", "Stove", "kitchen"), "off", stove),
        (thing("switch.hob_light", "Lamp kookplaat", "kitchen"), "off", {}),
        (
            thing("binary_sensor.frost", "Vorst keuken", "kitchen", device_class="cold"),
            "off",
            {},
        ),
    )
    assert refused(hm, "switch.oven", "switch.turn_on", Layer.PERSON) == "cooking_on"
    assert refused(hm, "switch.oven", "switch.toggle", Layer.PERSON_ANSWER) == "cooking_on"
    assert refused(hm, "switch.oven", "switch.turn_off", Layer.PERSON_ANSWER) is None
    mode = "climate.set_hvac_mode"
    assert refused(hm, "climate.oven", mode, Layer.EMERGENCY, hvac_mode="heat") == "cooking_on"
    assert refused(hm, "climate.oven", mode, Layer.PERSON, hvac_mode="off") is None
    assert refused(hm, "climate.stove", mode, Layer.PERSON, hvac_mode="heat") is None
    assert refused(hm, "switch.hob_light", "switch.turn_on", Layer.PERSON) is None
    before = len(ha.calls)
    await ha.simulate("binary_sensor.frost", "on")
    await hm.settled()
    touched = {e for _, e, _ in ha.calls[before:]}
    assert "climate.oven" not in touched and "climate.stove" in touched
    assert clock.now() is not None
    await hm.stop()


async def test_four_is_a_number_in_an_english_house(tmp_path: Path) -> None:
    """The French word for an oven counts in a French house only."""
    hm, _clock, _ha = await house(
        tmp_path, (thing("switch.four", "Zone four", "garden"), "off", {})
    )
    assert hm.gate is not None and hm.config is not None
    assert "switch.four" not in hm.gate.state.guarded.cookers
    hm.config = replace(hm.config, language="fr")
    hm._opener_roles()
    assert "switch.four" in hm.gate.state.guarded.cookers
    await hm.stop()


async def test_the_alarm_system_and_the_main_tap_behind_a_switch(tmp_path: Path) -> None:
    """A switch that works the alarm system never goes off, the main tap never opens – also a
    valve Home Assistant gives no kind; closing the tap may."""
    hm, _clock, _ha = await house(
        tmp_path,
        (thing("switch.alarm", "Alarminstallatie", "hall"), "on", {}),
        (thing("switch.alarm_lamp", "Lamp alarminstallatie", "hall"), "on", {}),
        (thing("switch.tap", "Hoofdkraan", "utility"), "off", {}),
        (thing("valve.unknown", "Klep", "utility"), "closed", {}),
    )
    assert refused(hm, "switch.alarm", "switch.turn_off", Layer.PERSON) == "alarm_disarm"
    assert refused(hm, "switch.alarm", "switch.toggle", Layer.PERSON) == "alarm_disarm"
    assert refused(hm, "switch.alarm_lamp", "switch.turn_off", Layer.PERSON) is None
    assert refused(hm, "switch.tap", "switch.turn_on", Layer.PERSON) == "valve_open"
    assert refused(hm, "switch.tap", "switch.turn_off", Layer.PERSON) is None
    assert refused(hm, "valve.unknown", "valve.open_valve", Layer.PERSON) == "valve_open"
    await hm.stop()


async def test_ventilation_on_a_switch_goes_off_at_smoke(tmp_path: Path) -> None:
    """E9.7: mechanical ventilation on a relay blows the smoke around too, once someone said it
    is a fan; one HouseMind only thinks so of stays as it is."""
    hm, _clock, ha = await house(
        tmp_path,
        (thing("switch.mv", "MV box", "utility"), "on", {}),
        (thing("switch.maybe", "Kastje", "utility"), "on", {}),
    )
    assert hm.gate is not None
    hm.gate.state.roles.update({"switch.mv": "fan", "switch.maybe": "fan"})
    hm.gate.state.derived.add("switch.maybe")
    await ha.simulate("binary_sensor.hall_smoke", "on")
    await hm.settled()
    assert ha.states["switch.mv"].state == "off" and ha.states["switch.maybe"].state == "on"
    outcomes = {d.request.entity_id: d.outcome for d in hm.status.decisions}
    assert outcomes["switch.mv"] is Outcome.EXECUTED
    await hm.stop()


async def test_a_folder_of_ones_own_adds_words_and_never_takes_any_away(tmp_path: Path) -> None:
    """An own file may protect more, not less: its lamp words are not read."""
    own = tmp_path / "own"
    (own / "security").mkdir(parents=True)
    (own / "security" / "guarded.yaml").write_text(
        'openers: {xx: "kasteelbrug"}\nlamp: {xx: "poort, garagedeur"}\n', encoding="utf-8"
    )
    from housemind.safety.hard_limits import load_guard_words

    words = load_guard_words([ROOT / "knowledge" / "security", own / "security"], {})
    assert "kasteelbrug" in words.openers and "cancello" in words.openers
    assert "poort" not in words.lamp and "lampada" in words.lamp


DIMS = {"supported_color_modes": ["brightness"]}


async def test_an_oven_hob_or_tap_stays_off_whatever_it_is_shown_as(tmp_path: Path) -> None:
    """An integration that shows a relay as a lamp, a siren or a humidifier, calls it a setting,
    or a group it is in: an oven, a hob and the main tap never go on, not at smoke either.
    0.4.58 switched the hob on with all the lamps."""
    shelly = {"platform": "shelly"}
    hm, _clock, ha = await house(
        tmp_path,
        (thing("light.kookplaat", "Kookplaat", "kitchen", **shelly), "off", ONOFF),
        (thing("light.oven", "Oven", "kitchen", **shelly), "off", ONOFF),
        (thing("light.hoofdkraan", "Hoofdkraan", "utility", **shelly), "off", ONOFF),
        (thing("siren.oven", "Oven", "kitchen"), "off", {}),
        (thing("humidifier.oven", "Oven", "kitchen"), "off", {}),
        (thing("switch.oven_cfg", "Oven", "kitchen", entity_category="config"), "off", {}),
        (thing("switch.oven_plug", "Oven", "kitchen"), "off", {}),
        (thing("switch.kast", "Kastje", "kitchen"), "off", {}),
        (thing("switch.kraan", "Hoofdkraan", "utility"), "off", {}),
        (thing("switch.alarminst", "Alarminstallatie", "hall"), "on", {}),
        (
            thing("switch.keuken", "Keuken stekkers", "kitchen"),
            "off",
            {"entity_id": ["switch.oven_plug", "switch.kast"]},
        ),
        (
            thing("switch.water", "Water", "utility"),
            "off",
            {"entity_id": ["switch.kraan", "switch.kast"]},
        ),
        (
            thing("switch.alles", "Alles", "hall"),
            "on",
            {"entity_id": ["switch.alarminst", "switch.kast"]},
        ),
        # And these are lamps: they dim, or say so themselves.
        (thing("light.spots", "Kookplaat", "kitchen", **shelly), "off", DIMS),
        (thing("light.boven", "Lamp boven de kookplaat", "kitchen", **shelly), "off", ONOFF),
    )
    for layer in (Layer.PERSON, Layer.EMERGENCY):
        for entity_id, reason in {
            "light.kookplaat": "cooking_on",
            "light.oven": "cooking_on",
            "siren.oven": "cooking_on",
            "humidifier.oven": "cooking_on",
            "switch.oven_cfg": "cooking_on",
            "switch.oven_plug": "cooking_on",
            "switch.keuken": "cooking_on",
            "light.hoofdkraan": "valve_open",
            "switch.water": "valve_open",
        }.items():
            action = f"{entity_id.split('.')[0]}.turn_on"
            assert refused(hm, entity_id, action, layer) == reason, entity_id
        assert refused(hm, "switch.alles", "switch.turn_off", layer) == "alarm_disarm"
        for entity_id in ("switch.keuken", "switch.water", "light.oven", "light.hoofdkraan"):
            action = f"{entity_id.split('.')[0]}.turn_off"  # off, and closed, always may
            assert refused(hm, entity_id, action, layer) is None, entity_id
    assert hm.skills is not None and {"light.oven", "light.hoofdkraan"} <= hm.skills.not_lamps
    await ha.simulate("binary_sensor.hall_smoke", "on")
    await hm.settled()
    after = {e: ha.states[e].state for e in ha.states}
    for entity_id in ("light.kookplaat", "light.oven", "light.hoofdkraan", "switch.oven_plug"):
        assert after[entity_id] == "off", entity_id
    assert after["light.spots"] == after["light.boven"] == "on"
    await hm.stop()


async def test_vesta_says_why_she_leaves_an_oven_or_a_tap_alone(tmp_path: Path) -> None:
    """Not something about doors: the limit it really is."""
    hm, _clock, ha = await house(
        tmp_path,
        (thing("switch.oven_plug", "Oven", "kitchen"), "off", {}),
        (thing("switch.kraan", "Hoofdkraan", "utility"), "off", {}),
    )
    for said, word in (("zet de oven aan", "oven"), ("zet de hoofdkraan aan", "kraan")):
        before = len(ha.calls)
        answer = await hm.talk(said, "nl", 3, "demo-user-1")
        assert word in answer["text"].lower() and "deur" not in answer["text"], answer["text"]
        assert len(ha.calls) == before
    await hm.stop()


@pytest.mark.parametrize("platform", ["shelly", "switch_as_x"])
async def test_a_gate_between_the_lamps_keeps_no_lamp_dark(tmp_path: Path, platform: str) -> None:
    """A group of the hall with the relay of the gate in it: the gate stays shut, the group
    steers nothing, and its lamps go on one by one – every day, at smoke and at an alarm."""
    lamps = ("light.hal_plafond", "light.hal_wand")
    rows = (
        (thing(lamps[0], "Hal plafond", "hall"), "off", DIMS),
        (thing(lamps[1], "Hal wand", "hall"), "off", DIMS),
        (thing("light.poort", "Poort", "hall", platform=platform), "off", ONOFF),
        (
            thing("light.hal_groep", "Hal alles", "hall", platform="group"),
            "off",
            {**DIMS, "entity_id": [*lamps, "light.poort"]},
        ),
    )
    for signal, state in (("binary_sensor.hall_smoke", "on"), (ALARM, "triggered")):
        hm, _clock, ha = await house(tmp_path / signal, *rows)
        assert [hm.model.unit(e) for e in lamps] == list(lamps)
        assert "light.hal_groep" not in hm.model.steering
        view = _group_view(hm, "nl", "light.hal_groep")
        assert view is not None and "nooit zelf aanzet" in view["why"]
        await ha.simulate(signal, state)
        await hm.settled()
        assert [ha.states[e].state for e in (*lamps, "light.poort")] == ["on", "on", "off"]
        await hm.stop()


async def test_a_main_tap_shown_as_a_valve_still_closes(tmp_path: Path) -> None:
    hm, _clock, _ha = await house(
        tmp_path,
        (thing("valve.tap", "Hoofdkraan", "utility", platform="switch_as_x"), "open", {}),
    )
    assert hm.gate is not None and "valve.tap" in hm.gate.state.guarded.taps
    assert refused(hm, "valve.tap", "valve.close_valve", Layer.EMERGENCY) is None
    assert refused(hm, "valve.tap", "valve.open_valve", Layer.EMERGENCY) == "valve_open"
    await hm.stop()


@pytest.mark.parametrize(
    "name", ["Hal boven", "Buiten boven", "Eindhoven", "Lugn", "Oven kinderslot", "Oven child lock"]
)
async def test_what_only_sounds_like_an_oven_is_none(tmp_path: Path, name: str) -> None:
    """ "Boven" ends in "oven": the switch upstairs is no oven – nor is the oven's child lock."""
    for platform in ("shelly", "switch_as_x"):
        hm, _clock, _ha = await house(
            tmp_path / platform,
            (thing("switch.x", name, "hall", platform=platform), "off", {}),
            (thing("light.x", name, "hall", platform=platform), "off", ONOFF),
        )
        assert hm.gate is not None
        assert not {"switch.x", "light.x"} & hm.gate.state.guarded.every
        await hm.stop()


@pytest.mark.parametrize("name", ["Stoomoven", "Combi-oven", "Inbouwoven 2", "Spisugn", "Bageovn"])
async def test_an_oven_by_any_name_is_one(tmp_path: Path, name: str) -> None:
    hm, _clock, _ha = await house(tmp_path, (thing("switch.x", name, "kitchen"), "off", {}))
    assert refused(hm, "switch.x", "switch.turn_on", Layer.PERSON) == "cooking_on"
    await hm.stop()


SOUNDS_LIKE = {
    "light": ["Poortlamp", "Fornuislamp", "Kookplaatlamp", "Garagedeurlamp", "Magnetronlamp",
              "Hekspot", "Afzuigkap kookplaat"],
    "switch": ["Tuinhek verlichting", "Lampen achterpoort", "Netwerkpoort 4", "USB-poort 2",
               "Laadpoort auto", "Inductielader", "Induktionsladegerät", "Kookplaat afzuigkap",
               "Wood stove", "Pelletofen Wohnzimmer"],
}  # fmt: skip


def _id(domain: str, name: str) -> str:
    """As Home Assistant makes it from the name."""
    return f"{domain}.{plain(name).replace(' ', '_')}"


async def test_an_everyday_name_that_only_sounds_like_a_gate_or_an_oven(tmp_path: Path) -> None:
    """ "Poortlamp" is a lamp and "Netwerkpoort 4" no gate: the wider words of 0.5.0 kept them
    dark (review of 0.5.0). "Poortverlichting" already was one."""
    extra = tuple(
        (thing(_id(domain, name), name, "garden"), "off", ONOFF if domain == "light" else {})
        for domain, names in SOUNDS_LIKE.items()
        for name in names
    )
    hm, _clock, _ha = await house(tmp_path, *extra)
    assert hm.gate is not None
    wrong = {e.name for e, _, _ in extra if e.entity_id in hm.gate.state.guarded.every}
    assert wrong == set()
    await hm.stop()


async def test_a_lamp_word_does_not_open_a_door(tmp_path: Path) -> None:
    """A switch on the opener itself stays closed, whatever it is called; and "Kookplaat met
    afzuiging" is a hob."""
    opener = Device("d2", "Garage door", "garage")
    hm, _clock, _ha = await house(
        tmp_path,
        (thing("switch.opener", "Licht", device_id="d2"), "off", {}),
        (
            thing("cover.opener", "Garage door", device_id="d2", device_class="garage"),
            "closed",
            {},
        ),
        (thing("switch.hob", "Kookplaat met afzuiging", "kitchen"), "off", {}),
        devices=(opener,),
    )
    assert refused(hm, "switch.opener", "switch.turn_on", Layer.PERSON) == "garage_gate_door_open"
    assert refused(hm, "switch.hob", "switch.turn_on", Layer.PERSON) == "cooking_on"
    await hm.stop()


async def test_what_only_sounds_alike_never_hides_a_real_gate(tmp_path: Path) -> None:
    """The exceptions look at one name at a time. ``switch.poort`` called "Relais" is a gate and no
    "switchpoort", a relay ``switch.usb`` called "Poort" is no USB port, and a gate stays one when
    its device also has a network port."""
    hub = Device("d3", "Netwerkpoort 1", "garden")
    hm, _clock, _ha = await house(
        tmp_path,
        (thing("switch.poort", "Relais"), "off", {}),
        (thing("switch.usb", "Poort"), "off", {}),
        (thing("switch.laad", "Poort oprit", device_id="d3"), "off", {}),
        devices=(hub,),
    )
    for gate in ("switch.poort", "switch.usb", "switch.laad"):
        assert refused(hm, gate, "switch.turn_on", Layer.PERSON) == "garage_gate_door_open", gate
    await hm.stop()
