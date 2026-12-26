"""A garage door or a gate by any spelling, and what may be a door as well as a lamp (E9.3, E9.4;
final audit, R3-P1-01). 0.5.0 still opened "Garage deur", "Voorhek" and "Porte garage" when the
burglar alarm went off, at smoke, by movement or when someone asked. Now two layers: more ways of
writing are known, and what goes only on and off and may be a door is left alone until it is sure.
Each test fails without the change."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from housemind.brain.levels import Standen
from housemind.brain.security import _alarm_requests
from housemind.core.clock import SimulatedClock
from housemind.core.model import Device, Entity, State
from housemind.demo.houses import load_demo_house
from housemind.ha.fake import FakeHomeAssistant
from housemind.runtime import HouseMind, Paths
from housemind.safety.emergency import Emergency
from housemind.safety.gate import ActionRequest, Layer
from housemind.server.views import house_knowledge

ROOT = Path(__file__).resolve().parents[1]
EVENING = datetime(2026, 12, 21, 19, 0, tzinfo=UTC)
ONOFF: dict[str, Any] = {"supported_color_modes": ["onoff"]}
DIMS: dict[str, Any] = {"supported_color_modes": ["brightness"]}
COVER: dict[str, Any] = {"supported_features": 15, "current_position": 0}

Extra = tuple[Entity, str, dict[str, Any]]


async def house(
    tmp_path: Path, *extra: Extra, devices: tuple[Device, ...] = ()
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
    hm = HouseMind(clock, demo.ha, Paths([ROOT / "knowledge"], tmp_path), set())
    await hm.start(autorun=False)
    return hm, clock, demo.ha


def thing(entity_id: str, name: str, area: str = "utility", **more: Any) -> Entity:
    return Entity(entity_id, f"r-{entity_id}", name, area_id=area, **more)


def may(hm: HouseMind, entity_id: str, layer: Layer, action: str = "") -> bool:
    """Whether the fixed limits let it through; a step or a pause is something else."""
    assert hm.gate is not None
    action = action or f"{entity_id.split('.')[0]}.turn_on"
    request = ActionRequest(layer, entity_id, action, {}, "x", created_at=hm.clock.now())
    reason = hm.gate.evaluate(request).reason or ""
    return not (reason.startswith("hard_limit") or reason == "maybe_a_door")


# The names of the final audit: a door by any spelling, in the languages of HouseMind and others.
DOORS = """
Garagedeur | Garage deur | Garage-deur | Deur garage | Garage opener | Opener garage | Garage poort
Poortje tuin | Tuinpoortje | Poorten | Oprijhek | Voorhek | Hekje | Draaihek | Schuifpoort
Voordeur openen | Open voordeur | Deur open | Slot voordeur | Voordeurslot | Elektrische sluitplaat
Overheaddeur | Garagedeuren | Deur ontgrendelen | Slagboom | Zoemer voordeur | Toegangspoort
Garage door | Garage Door Opener | Overhead door | Front door unlock | Unlatch | Door buzzer
Gate | Gates | Electric gate | Side gate | Garage doors | Roller shutter door | Barrier
Garage Door 2 | Door opener | Bay door
Garagentor | Garagentore | Garagentoröffner | Garage Tor | Tor Einfahrt | Haustür öffnen
Türsummer | Türöffner | Elektroschloss | Pforte | Gartenpforte | Drehtor | Flügeltor | Kipptor
Doppeltor | Falttor | Carporttor | Türschloss | Schranke
Porte de garage | Porte garage | Portail | Portails | Ouverture porte | Barrière | Gâche
Portail coulissant | Portillon | Ouvre-porte | Serrure | Grille d'entrée
Cancello | Portone | Porta garage | Apricancello | Puerta garaje | Puerta de garaje | Portón
Brama | Brama garażowa | Garážová vrata | Garageport | Grind | Garasjeport | Autotallin ovi
Garázskapu | Garaj kapısı | Гаражные ворота | Γκαραζόπορτα | ガレージドア | 车库门 | Ușă garaj
Garažna vrata
"""
NAMES = [name.strip() for line in DOORS.split("\n") for name in line.split("|") if name.strip()]
# These may be a lamp at that door as well: only the switch and the lamp by itself are held.
PERHAPS = [
    *("Voordeur", "Tuindeur", "Schuifdeur", "Front door", "Main door", "Entry door", "Haustür"),
    *("Porte d'entrée", "Grille", "Drzwi", "Ytterdörr", "Дверь"),
]


async def test_a_door_by_any_spelling_never_opens(tmp_path: Path) -> None:
    """Whatever Home Assistant makes of it – a switch, a button, a cover, a lamp that only goes on
    and off – and whoever asks: not a voice at the window, not smoke, not HouseMind."""
    assert len(NAMES) > 90
    extra: list[Extra] = []
    for n, name in enumerate(NAMES):
        extra += [
            (thing(f"switch.x{n}", name), "off", {}),
            (thing(f"button.x{n}", name), "unknown", {}),
            (thing(f"cover.x{n}", name), "closed", {}),
            (thing(f"light.x{n}", name, platform="shelly"), "off", ONOFF),
        ]
    hm, _clock, _ha = await house(tmp_path, *extra)
    open_ = []
    for n, name in enumerate(NAMES):
        for entity_id, action in (
            (f"switch.x{n}", "switch.turn_on"),
            (f"button.x{n}", "button.press"),
            (f"cover.x{n}", "cover.open_cover"),
            (f"light.x{n}", "light.turn_on"),
        ):
            for layer in (Layer.PERSON, Layer.EMERGENCY, Layer.REFLEX):
                if may(hm, entity_id, layer, action):
                    open_.append((name, entity_id.split(".")[0], layer.value))
    assert open_ == []
    await hm.stop()


async def test_a_front_door_may_be_a_lamp(tmp_path: Path) -> None:
    """ "Voordeur" is the lamp there in one house and the lock in the next. HouseMind never
    switches it by itself, also not at smoke; a person may ask for the lamp by its name, but not
    for the switch: that could be the lock, and the voice someone at the letterbox."""
    extra: list[Extra] = []
    for n, name in enumerate(PERHAPS):
        extra += [
            (thing(f"switch.x{n}", name), "off", {}),
            (thing(f"button.x{n}", name), "unknown", {}),
            (thing(f"light.x{n}", name, platform="shelly"), "off", ONOFF),
        ]
    hm, clock, _ha = await house(tmp_path, *extra)
    assert hm.emergencies is not None and hm.skills is not None
    for n, name in enumerate(PERHAPS):
        for layer in (Layer.EMERGENCY, Layer.REFLEX, Layer.PLANNER, Layer.AI, Layer.HOUSE_RULE):
            assert not may(hm, f"light.x{n}", layer), (name, layer)
            assert not may(hm, f"switch.x{n}", layer), (name, layer)
        assert may(hm, f"light.x{n}", Layer.PERSON), name
        assert not may(hm, f"switch.x{n}", Layer.PERSON), name
        assert not may(hm, f"button.x{n}", Layer.PERSON, "button.press"), name
    fire = hm.emergencies.requests_for(Emergency.SMOKE, "binary_sensor.hall_smoke", "hall")
    alarm = _alarm_requests(hm, "alarm:x", clock.now())
    assert not [r.entity_id for r in (*fire, *alarm) if ".x" in r.entity_id]
    assert "light.garage" in {r.entity_id for r in alarm}  # "Lamp": surely a lamp
    assert not [e for e in hm.skills._entities("utility", "light") if ".x" in e.entity_id]
    await hm.stop()


async def test_whatever_goes_on_and_off_in_the_garage(tmp_path: Path) -> None:
    """A relay in the garage without a word for a lamp may be its door. One that dims, or says it
    is a lamp by its name, its id or its device, is a lamp."""
    lamp = Device("d-lamp", "Plafondlamp garage", "garage")
    hm, _clock, _ha = await house(
        tmp_path,
        (thing("light.relais_7", "Relais 7", "garage", platform="shelly"), "off", ONOFF),
        (thing("light.garage_3", "Garage", "hall", platform="shelly"), "off", ONOFF),
        (thing("switch.garage_3", "Garage", "hall"), "off", {}),
        (thing("light.a", "Garage", "garage"), "off", DIMS),
        (thing("light.b", "Lamp garage", "garage"), "off", ONOFF),
        (thing("light.garagelamp", "Garage", "garage"), "off", ONOFF),
        (thing("light.d", "Kanaal 1", "garage", device_id="d-lamp"), "off", ONOFF),
        (thing("switch.vriezer", "Vriezer", "garage"), "off", {}),
        (thing("light.oprit", "Oprit", "garden"), "off", ONOFF),
        devices=(lamp,),
    )
    assert hm.gate is not None
    unsure = hm.gate.state.guarded.unsure
    assert {"light.relais_7", "light.garage_3", "switch.garage_3"} <= unsure
    lamps = {"light.a", "light.b", "light.garagelamp", "light.d", "switch.vriezer", "light.oprit"}
    assert not lamps & hm.gate.state.guarded.every
    await hm.stop()


async def test_what_is_no_door(tmp_path: Path) -> None:
    """Words that only look like one, the switches of a camera at the front door, and a blind."""
    camera = Device("d-cam", "Voordeur", "garden")
    plain = ("Motor zwembad", "Bibliotheek", "Temperatuur", "Netwerkpoorten", "Grille-pain")
    hm, _clock, _ha = await house(
        tmp_path,
        *((thing(f"switch.n{i}", n), "off", {}) for i, n in enumerate(plain)),
        (thing("camera.voordeur", "Voordeur", device_id="d-cam"), "idle", {}),
        (thing("switch.siren", "Voordeur sirene", device_id="d-cam"), "off", {}),
        (thing("switch.setting", "Voordeur melding", entity_category="config"), "off", {}),
        (thing("cover.blind", "Rolluik voordeur", "living"), "open", {}),
        (thing("cover.shade", "Achterdeur", "living", device_class="shade"), "open", {}),
        (thing("light.outdoor", "Outdoor", "garden"), "off", ONOFF),
        devices=(camera,),
    )
    assert hm.gate is not None
    ours = {f"switch.n{i}" for i in range(len(plain))}
    ours |= {"switch.siren", "switch.setting", "cover.blind", "cover.shade", "light.outdoor"}
    assert not ours & hm.gate.state.guarded.every
    await hm.stop()


async def test_all_lamps_is_no_door(tmp_path: Path) -> None:
    """ "Doe het licht in de gang aan" leaves it alone; by its name, someone may ask for it."""
    hm, _clock, ha = await house(
        tmp_path, (thing("light.voordeur", "Voordeur", "hall", platform="shelly"), "off", ONOFF)
    )
    await hm.talk("doe het licht in de gang aan", "nl", 3, "demo-user-1")
    await hm.settled()
    assert ha.states["light.hall"].state == "on"
    assert ha.states["light.voordeur"].state == "off"
    await hm.talk("doe de voordeur aan", "nl", 3, "demo-user-1")
    await hm.settled()
    assert ha.states["light.voordeur"].state == "on"
    await hm.stop()


async def test_an_administrator_says_what_it_is(tmp_path: Path) -> None:
    """One question: Klopt and it is a lamp like any other, also at smoke; Klopt niet and it never
    goes on, whoever asks. Kept over a restart, and in the words of every language."""
    hm, clock, ha = await house(
        tmp_path,
        (thing("light.voordeur", "Voordeur", "hall", platform="shelly"), "off", ONOFF),
        (thing("light.relais_7", "Relais 7", "garage", platform="shelly"), "off", ONOFF),
        (thing("switch.voordeur", "Voordeur", "hall"), "off", {}),
    )
    for lang in ("nl", "en", "de", "fr"):
        rows = [r for r in house_knowledge(hm, lang)["rows"] if r["field"] == "lamp"]
        said = {(r["name"], r["id"]) for r in rows}
        assert said == {
            ("Voordeur", "entity:light.voordeur:lamp"),
            ("Voordeur", "entity:switch.voordeur:lamp"),
            ("Relais 7", "entity:light.relais_7:lamp"),
        }, lang
        assert not [v for r in rows for v in r.values() if str(v).startswith("ui.")], lang
    assert await hm.answer_knowledge("entity:light.voordeur:lamp", True)
    assert await hm.answer_knowledge("entity:light.relais_7:lamp", False)
    assert await hm.answer_knowledge("entity:switch.voordeur:role", True, "light")
    for _ in range(2):
        assert may(hm, "light.voordeur", Layer.EMERGENCY)
        assert may(hm, "switch.voordeur", Layer.PERSON)
        assert not may(hm, "light.relais_7", Layer.PERSON)
        assert hm.skills is not None
        assert "light.voordeur" in {e.entity_id for e in hm.skills._entities("hall", "light")}
        await hm.stop()
        hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
        await hm.start(autorun=False)
    await hm.stop()


async def test_a_lamp_proves_itself(tmp_path: Path) -> None:
    """Learned instead of asked: in the garage, on for ten minutes on three days is a lamp. A
    relay that opens a door gives a short pulse, and stays unsure however often. And what is
    called a door too: there "on" may be the door that stands open."""
    standing_open = {"light.voordeur": "Voordeur", "light.garage_9": "Garage"}
    hm, clock, ha = await house(
        tmp_path,
        (thing("light.relais_8", "Relais 8", "garage", platform="shelly"), "off", ONOFF),
        (thing("light.relais_7", "Relais 7", "garage", platform="shelly"), "off", ONOFF),
        *(
            (thing(e, name, "garage", platform="shelly"), "off", ONOFF)
            for e, name in standing_open.items()
        ),
    )
    for _ in range(3):
        assert not may(hm, "light.relais_8", Layer.EMERGENCY)
        for entity_id in ("light.relais_7", "light.relais_8", *standing_open):
            await ha.simulate(entity_id, "on")
        await clock.advance(1)
        await ha.simulate("light.relais_7", "off")
        await clock.advance(20 * 60)
        await hm._prove_lamps()
        for entity_id in ("light.relais_8", *standing_open):
            await ha.simulate(entity_id, "off")
        await clock.advance(24 * 3600 - 20 * 60 - 1)
    assert may(hm, "light.relais_8", Layer.EMERGENCY)
    still = {"light.relais_7", *standing_open}
    assert not [e for e in still if may(hm, e, Layer.EMERGENCY)]
    assert {f.subject for f in hm._to_confirm() if f.field == "lamp"} == still
    await ha.simulate("binary_sensor.hall_smoke", "on")
    await hm.settled()
    assert {ha.states[e].state for e in still} == {"off"}
    await hm.stop()


async def test_a_switch_called_a_door_is_asked_about_too(tmp_path: Path) -> None:
    """ "Say in Brain what it is", and there was nothing to say it with. Klopt, and it is a lamp:
    by voice, and with the others. Klopt niet, and it never goes on. The lamp of which an
    administrator set the standen before the update needs no question."""
    hm, clock, ha = await house(
        tmp_path,
        (thing("switch.voordeur", "Voordeur", "hall"), "off", {}),
        (thing("switch.achterdeur", "Achterdeur", "hall"), "off", {}),
        (thing("light.haustuer", "Haustür", "hall", platform="shelly"), "off", ONOFF),
        (thing("light.tuindeur", "Tuindeur", "hall", platform="shelly"), "off", ONOFF),
    )
    asked = {f.subject for f in hm._to_confirm() if f.field == "lamp"}
    ours = {"switch.voordeur", "switch.achterdeur", "light.haustuer", "light.tuindeur"}
    assert asked == ours
    assert await hm.answer_knowledge("entity:switch.voordeur:lamp", True)
    assert await hm.answer_knowledge("entity:switch.achterdeur:lamp", False)
    assert await hm.levels_save("light.haustuer", {**Standen().to_json(), "keep": "on"})
    assert await hm.off_wait_save("light.tuindeur", 3)
    for _ in range(2):
        assert not [f for f in hm._to_confirm() if f.field == "lamp"]
        assert may(hm, "switch.voordeur", Layer.PERSON) and hm.is_lamp("switch.voordeur")
        assert not may(hm, "switch.achterdeur", Layer.PERSON)
        assert may(hm, "light.haustuer", Layer.EMERGENCY)
        assert may(hm, "light.tuindeur", Layer.EMERGENCY)
        await hm.stop()
        hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
        await hm.start(autorun=False)
    await hm.stop()


async def test_always_on_is_a_lamp(tmp_path: Path) -> None:
    """A lamp HouseMind kept on by a house rule for three days is one."""
    front = (thing("light.voordeur", "Voordeur", "hall", platform="shelly"), "off", ONOFF)
    hm, clock, _ha = await house(tmp_path, front)
    for day in range(3):
        at = (clock.now() - timedelta(days=day + 1)).isoformat()
        await hm.db.execute(
            "INSERT INTO decisions (at, source_layer, entity_id, action, data, outcome, trace) "
            "VALUES (?, 'house_rule', 'light.voordeur', 'light.turn_on', '{}', 'executed', '[]')",
            (at,),
        )
    await hm._prove_lamps()
    assert may(hm, "light.voordeur", Layer.EMERGENCY)
    await hm.stop()


async def test_off_and_close_open_nothing(tmp_path: Path) -> None:
    """What may be a door may always go off, or shut: that opens nothing."""
    hm, _clock, ha = await house(
        tmp_path,
        (thing("light.voordeur", "Voordeur", "hall", platform="shelly"), "on", ONOFF),
        (thing("switch.voordeur", "Voordeur", "hall"), "on", {}),
        (thing("cover.tuindeur", "Tuindeur", "living"), "open", COVER),
    )
    assert hm.gate is not None and "cover.tuindeur" in hm.gate.state.guarded.unsure
    for layer in (Layer.PERSON, Layer.REFLEX):
        assert may(hm, "light.voordeur", layer, "light.turn_off")
        assert may(hm, "switch.voordeur", layer, "switch.turn_off")
        assert may(hm, "cover.tuindeur", layer, "cover.close_cover")
        assert may(hm, "cover.tuindeur", layer, "cover.stop_cover")
        assert not may(hm, "cover.tuindeur", layer, "cover.open_cover")
        assert not may(hm, "cover.tuindeur", layer, "cover.set_cover_position")
    await hm.talk("doe het licht in de gang uit", "nl", 3, "demo-user-1")
    await hm.settled()
    assert ha.states["light.voordeur"].state == "off"
    answer = await hm.talk("doe het licht in de gang aan", "nl", 3, "demo-user-1")
    await hm.settled()
    assert answer["text"] and ha.states["light.voordeur"].state == "off"
    await hm.stop()


async def test_the_shutter_of_the_terrace_door(tmp_path: Path) -> None:
    """ "Terrassentür" without a kind: often the shutter in front of it. HouseMind asks, with a
    door as its own guess; after an answer it is what the administrator said – also when that was
    before the update. Its name says so itself in "Plissé achterdeur"."""
    names = ("Terrassentür", "Porte-fenêtre", "Balkontür", "Patio door")
    curtains = (
        *("Plissé achterdeur", "Raffstore Terrassentür", "Duette schuifdeur", "Voilage porte"),
        *("Lamellen Balkontür", "Rolladen Terrassentür", "Drapes patio door", "Sheers back door"),
    )
    hm, clock, ha = await house(
        tmp_path,
        *((thing(f"cover.d{n}", name, "living"), "closed", COVER) for n, name in enumerate(names)),
        *(
            (thing(f"cover.c{n}", name, "living"), "closed", COVER)
            for n, name in enumerate(curtains)
        ),
    )
    guess = {f.subject: f.value["yes"] for f in hm._to_confirm() if f.field == "covering"}
    assert {e: yes for e, yes in guess.items() if e[6] in "cd" and e[7:].isdigit()} == {
        **{f"cover.d{n}": False for n in range(len(names))},
        **{f"cover.c{n}": True for n in range(len(curtains))},
    }
    # "No curtain, I think." – "Klopt niet", it is one.
    assert await hm.answer_knowledge("entity:cover.d0:covering", False)
    assert await hm.answer_knowledge("entity:cover.d1:covering", True)
    for _ in range(2):
        assert hm.gate is not None
        assert may(hm, "cover.d0", Layer.REFLEX, "cover.open_cover")
        assert hm.model.entities["cover.d0"].device_class == "shade"
        assert "cover.d0" not in hm.gate.state.roles
        assert not may(hm, "cover.d1", Layer.PERSON, "cover.open_cover")
        assert not may(hm, "cover.d2", Layer.PERSON, "cover.open_cover")
        await hm.stop()
        hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
        await hm.start(autorun=False)
    await hm.stop()


async def test_more_words_for_a_lamp(tmp_path: Path) -> None:
    """At the door or in the garage: whoever calls it "Plafonnier" or "Strahler" has no door."""
    lamps = [
        *("TL-balk", "Neonröhre", "Strahler", "Plafonnier", "Applique", "Projecteur", "Ampoule"),
        *("Néon", "Armatuur", "Lantaarn poort", "Front door sconce", "Strahler Tor"),
        "Guirlande portail",
    ]
    places = ["Plafond", "Ceiling", "Decke", "Werkbank", "Strip", "Tube", "Établi"]
    others = ["Kastdeur", "Closet door", "Schranktür", "Porte-manteau"]
    hm, _clock, _ha = await house(
        tmp_path,
        *(
            (thing(f"light.g{n}", name, "garage", platform="shelly"), "off", ONOFF)
            for n, name in enumerate([*lamps, *places])
        ),
        *(
            (thing(f"light.h{n}", name, "hall", platform="shelly"), "off", ONOFF)
            for n, name in enumerate([*lamps, *others])
        ),
        (thing("light.no", "Garagedeur plafond", "hall", platform="shelly"), "off", ONOFF),
        (thing("light.no2", "Deur plafond", "garage", platform="shelly"), "off", ONOFF),
    )
    assert hm.gate is not None
    held = hm.gate.state.guarded.every
    assert not [
        hm.model.entities[e].name
        for e in held
        if e[:7] in ("light.g", "light.h") and e[7:].isdigit()
    ]
    assert {"light.no", "light.no2"} <= held
    await hm.stop()


async def test_an_update_keeps_the_lamps_housemind_switches(tmp_path: Path) -> None:
    """A lamp HouseMind switched on itself on three days before the update is one: nothing
    changes in that house, and nobody is asked."""
    front = (thing("light.voordeur", "Voordeur", "hall", platform="shelly"), "off", ONOFF)
    hm, clock, ha = await house(tmp_path, front)
    for day in range(3):
        at = (clock.now() - timedelta(days=day + 1)).isoformat()
        await hm.db.execute(
            "INSERT INTO decisions (at, source_layer, entity_id, action, data, outcome, trace) "
            "VALUES (?, 'reflex', 'light.voordeur', 'light.turn_on', '{}', 'executed', '[]')",
            (at,),
        )
    await hm.stop()
    hm = HouseMind(clock, ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    assert may(hm, "light.voordeur", Layer.REFLEX) and may(hm, "light.voordeur", Layer.EMERGENCY)
    assert not [f for f in hm._to_confirm() if f.field == "lamp"]
    await hm.stop()


@pytest.mark.parametrize("name", ["Garage deur", "Voorhek", "Porte garage", "Voordeur"])
async def test_the_alarm_goes_off(tmp_path: Path, name: str) -> None:
    """From the resident's side: the burglar alarm, then smoke. The lamps go on, the door stays."""
    hm, clock, ha = await house(
        tmp_path, (thing("light.relais_7", name, "hall", platform="shelly"), "off", ONOFF)
    )
    for entity_id, state in (
        ("alarm_control_panel.home", "triggered"),
        ("binary_sensor.hall_smoke", "on"),
    ):
        await ha.simulate(entity_id, state)
        await hm.settled()
        await clock.advance(5)
        await hm.tick()
        await hm.settled()
        assert ha.states["light.hall"].state == "on"
        assert ha.states["light.relais_7"].state == "off"
    await hm.stop()


async def test_a_lock_that_is_a_lamp_in_home_assistant(tmp_path: Path) -> None:
    """A relay on the lock of a door, made a lamp in Home Assistant and called only "Slot": at
    smoke it opened that door. A lamp with a word for a lamp stays one, and a child lock that is
    a switch gets no question."""
    locks = ["Slot", "Slot 2", "Slot berging", "Motorslot", "Lock", "Side lock", "Schloss"]
    locks += ["Verrou", "Lås", "Замок", "Zoemer"]
    lamps = [
        "Slotlampje",
        "Open haard",
        "Open keuken",
        "Lamp bij het slot",
        "Blockhut",
        "Kinderslot",
    ]
    extra: list[Extra] = [
        (thing(f"light.x{n}", name, platform="shelly"), "off", ONOFF)
        for n, name in enumerate([*locks, *lamps])
    ]
    extra += [(thing("switch.a", "Kinderslot"), "off", {}), (thing("switch.b", "Lock"), "off", {})]
    hm, _clock, _ha = await house(tmp_path, *extra)
    held = {n for n in range(len(extra) - 2) if not may(hm, f"light.x{n}", Layer.EMERGENCY)}
    assert held == set(range(len(locks)))
    asked = {e for e in hm.lamp_doubts() if e.startswith(("light.x", "switch.a", "switch.b"))}
    assert asked == {f"light.x{n}" for n in range(len(locks))}
    await hm.stop()
