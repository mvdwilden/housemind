"""A switch is what its automation makes of it (24-12-2026). The administrator of a real house:
"A switch can also switch over: from on to off is a trigger, and from off to on too. On is not
always on. Look at how Home Assistant has it, and take that over – for every house." There, two
switches on the stairs switch one lamp over with every press, and in the toilet the door flips
the wall switch, which works the lamps. HouseMind reads that from the automations: what a press
does, and which lamps an automation works through a switch. Once it works those lamps itself,
every press still does something and the residents' own limit on burning still holds. Each test
fails without the change; what it checks is its docstring."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from housemind.brain.automations import Status, SwitchWay
from housemind.core.clock import SimulatedClock
from housemind.core.model import Entity, Source, State
from housemind.ha.fake import FakeHomeAssistant
from housemind.knowledge.catalog import Step
from housemind.runtime import HouseMind
from housemind.server import views
from tests.test_hand_automations import LAMP, WALL, WALL_CONFIG, WALL_SWITCH
from tests.test_hand_automations import _start as _kitchen
from tests.test_one_door_room import DOOR, _house, _move
from tests.test_one_door_room import LAMP as TOILET_LAMP
from tests.test_rhythm import local, until

STAIRS = "switch.stairs_up"
STAIRS_LAMP = "light.hall"
TOILET_WALL = "switch.toilet_wall"
TOILET_HAND = "automation.toilet_wall"
SPOT = "light.toilet_spot"
DOOR_ON, DOOR_OFF, TOO_LONG = "automation.door_on", "automation.door_off", "automation.too_long"


def _light(service: str, lamp: str, **data: Any) -> dict[str, Any]:
    step: dict[str, Any] = {"action": f"light.{service}", "target": {"entity_id": lamp}}
    return step | ({"data": data} if data else {})


def _flips(service: str) -> dict[str, Any]:
    return {"action": f"switch.{service}", "target": {"entity_id": TOILET_WALL}}


async def _with(ha: FakeHomeAssistant, hm: HouseMind, *configs: dict[str, Any]) -> None:
    for config in configs:
        await ha.add_automation(str(config["entity"]), str(config["alias"]), config)
    await hm._refresh_model()
    await hm.settled()


async def _add_switch(
    ha: FakeHomeAssistant, entity_id: str, name: str, area_id: str, device: str | None = None
) -> None:
    entity = Entity(entity_id, f"reg-{entity_id}", name, area_id=area_id, device_id=device)
    await ha.add_entity(entity, State(entity_id, "off", {}, ha._clock.now()))


def _device(hm: HouseMind, entity_id: str) -> dict[str, Any]:
    return next(d for d in views.devices(hm, "nl") if d["id"] == entity_id)


ON_ID = {"condition": "trigger", "id": ["on"]}
OFF_ID = {"condition": "trigger", "id": ["off"]}
BY_ID = [
    {"trigger": "device", "domain": "switch", "type": "turned_on", "entity_id": "@", "id": "on"},
    {"trigger": "device", "domain": "switch", "type": "turned_off", "entity_id": "@", "id": "off"},
]
ANY = [{"trigger": "state", "entity_id": [STAIRS]}]
HALL_ON = {"condition": "state", "entity_id": STAIRS_LAMP, "state": "on"}
SAME = "{{ trigger.to_state.state == 'on' }}"
TOGGLE = _light("toggle", STAIRS_LAMP)
OVER: dict[str, tuple[Any, Any]] = {
    "a branch for each way, each switches over": (
        BY_ID,
        [
            {
                "choose": [
                    {
                        "conditions": [ON_ID],
                        "sequence": [_light("toggle", STAIRS_LAMP, brightness_pct=10)],
                    },
                    {"conditions": [OFF_ID], "sequence": [TOGGLE]},
                ]
            }
        ],
    ),
    "any change": (ANY, [TOGGLE]),
    "on or off": ([{**ANY[0], "to": ["on", "off"]}], [TOGGLE]),
    "a device that is switched over": (
        [{"trigger": "device", "domain": "switch", "type": "changed_states", "entity_id": "@"}],
        [TOGGLE],
    ),
    "is the lamp on, then off, else on": (
        ANY,
        [
            {
                "if": [HALL_ON],
                "then": [_light("turn_off", STAIRS_LAMP)],
                "else": [_light("turn_on", STAIRS_LAMP)],
            }
        ],
    ),
}
FOLLOWS: dict[str, tuple[Any, Any]] = {
    "a branch for each way": (
        BY_ID,
        [
            {
                "choose": [
                    {"conditions": [ON_ID], "sequence": [_light("turn_on", STAIRS_LAMP)]},
                    {"conditions": [OFF_ID], "sequence": [_light("turn_off", STAIRS_LAMP)]},
                ]
            }
        ],
    ),
    "the word of the switch": (ANY, [_light("turn_{{ trigger.to_state.state }}", STAIRS_LAMP)]),
    "a template": (
        ANY,
        [
            {
                "if": [{"condition": "template", "value_template": SAME}],
                "then": [_light("turn_on", STAIRS_LAMP)],
                "else": [_light("turn_off", STAIRS_LAMP)],
            }
        ],
    ),
    "the switch as it is": (
        ANY,
        [
            {
                "choose": [
                    {
                        "conditions": [{"condition": "state", "entity_id": STAIRS, "state": "on"}],
                        "sequence": [_light("turn_on", STAIRS_LAMP)],
                    }
                ],
                "default": [_light("turn_off", STAIRS_LAMP)],
            }
        ],
    ),
}


def _stairs(how: tuple[Any, Any]) -> dict[str, Any]:
    triggers = [{**t, "entity_id": f"reg-{STAIRS}"} if t["entity_id"] == "@" else t for t in how[0]]
    return {
        "entity": "automation.stairs",
        "id": "5001",
        "alias": "Trap",
        "triggers": triggers,
        "actions": how[1],
    }


@pytest.mark.parametrize("written", list(OVER))
async def test_every_press_switches_over_however_it_is_written(
    tmp_path: Path, written: str
) -> None:
    """A switch of which every press switches the lamp over: Apparaten says so, and neither there
    nor in the room's window does it stand as on, whatever it says itself."""
    hm, _clock, ha = await _kitchen(tmp_path, {})
    await _add_switch(ha, STAIRS, "Trap boven", "bedroom")
    await _with(ha, hm, _stairs(OVER[written]))
    await ha.simulate(STAIRS, "on")
    await hm.settled()
    assert hm.switch_ways[STAIRS] == (SwitchWay.OVER, (STAIRS_LAMP,))
    row = _device(hm, STAIRS)
    lamp = hm.model.entities[STAIRS_LAMP].name
    assert row["works"].startswith(f"Elke druk zet {lamp} om") and row["state"] == "zet om"
    room = next(r for r in views.rooms(hm, "nl", 3) if r["id"] == "bedroom")
    shown = next(d for d in room["devices"] if d["id"] == STAIRS)
    assert shown["state"] == "zet om" and shown["on"] is False
    assert lamp in await hm.why_device(STAIRS, "nl")
    await hm.stop()


@pytest.mark.parametrize("written", list(FOLLOWS))
async def test_on_is_on_however_it_is_written(tmp_path: Path, written: str) -> None:
    """A switch that is on for on and off for off is told apart from one that switches over."""
    hm, _clock, ha = await _kitchen(tmp_path, {})
    await _add_switch(ha, STAIRS, "Trap boven", "bedroom")
    await _with(ha, hm, _stairs(FOLLOWS[written]))
    await ha.simulate(STAIRS, "on")
    await hm.settled()
    assert hm.switch_ways[STAIRS] == (SwitchWay.FOLLOWS, (STAIRS_LAMP,))
    row = _device(hm, STAIRS)
    assert row["works"].endswith("aan is aan, uit is uit.") and row["state"] == "on"
    await hm.stop()


async def test_not_said_where_it_cannot_be_told(tmp_path: Path) -> None:
    """Only one way does something, or it hangs on something else: HouseMind says nothing about
    what a press does, rather than something that is not so."""
    hm, _clock, ha = await _kitchen(tmp_path, {})
    await _add_switch(ha, STAIRS, "Trap boven", "bedroom")
    dark = {"condition": "numeric_state", "entity_id": "sensor.lux", "below": 5}
    for triggers, does in (
        ([{**ANY[0], "to": "on"}], [TOGGLE]),
        (ANY, [{"if": [dark], "then": [TOGGLE]}]),
    ):
        await _with(ha, hm, _stairs((triggers, does)))
        assert STAIRS in hm.lamp_switches and STAIRS not in hm.switch_ways
        assert "works" not in _device(hm, STAIRS)
    await hm.stop()


# -- a door that flips the switch, which works the lamp ------------------------------------


def _toilet(*, one: bool = False) -> list[dict[str, Any]]:
    """The wall switch works the lamp; the door flips the switch – with an automation for on
    and one for off, or one that switches it over; and after ten minutes it goes off."""
    door = [{"trigger": "state", "entity_id": DOOR, "to": "on"}]

    def when(state: str) -> list[dict[str, Any]]:
        return [{"condition": "state", "entity_id": TOILET_WALL, "state": state}]

    hand = {
        **_stairs(FOLLOWS["a branch for each way"]),
        "entity": TOILET_HAND,
        "id": "5010",
        "alias": "Wandschakelaar",
        "triggers": [{**t, "entity_id": f"reg-{TOILET_WALL}"} for t in BY_ID],
        "actions": [
            {
                "choose": [
                    {"conditions": [ON_ID], "sequence": [_light("turn_on", TOILET_LAMP)]},
                    {"conditions": [OFF_ID], "sequence": [_light("turn_off", TOILET_LAMP)]},
                ]
            }
        ],
    }
    two = [
        {
            "entity": DOOR_ON,
            "id": "5011",
            "alias": "Deur: licht aan",
            "triggers": door,
            "conditions": when("off"),
            "actions": [_flips("turn_on")],
        },
        {
            "entity": DOOR_OFF,
            "id": "5012",
            "alias": "Deur: licht uit",
            "triggers": door,
            "conditions": when("on"),
            "actions": [_flips("turn_off")],
        },
    ]
    single = [
        {
            "entity": DOOR_ON,
            "id": "5013",
            "alias": "Deur: licht om",
            "triggers": door,
            "actions": [_flips("toggle")],
        }
    ]
    late = {
        "entity": TOO_LONG,
        "id": "5014",
        "alias": "Na 10 minuten uit",
        "triggers": [
            {
                "trigger": "state",
                "entity_id": TOILET_LAMP,
                "to": "on",
                "for": {"hours": 0, "minutes": 10, "seconds": 0},
            }
        ],
        "actions": [_flips("turn_off")],
    }
    return [hand, *(single if one else two), late]


def _by_device(configs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The same, as Home Assistant's own editor often writes it: the switch as a device, a
    second lamp as a device next to the first, and the door off as an action of the device."""
    hand, on, off, late = configs
    wall = {"device_id": "dev-wall"}
    for way in hand["actions"][0]["choose"]:
        way["sequence"][0]["target"]["device_id"] = "dev-spot"
    for trigger in hand["triggers"]:
        trigger["device_id"] = "dev-wall"
    on["actions"] = [{"action": "switch.turn_on", "metadata": {}, "target": wall, "data": {}}]
    step = {"type": "turn_off", "domain": "switch", "entity_id": f"reg-{TOILET_WALL}", **wall}
    off["actions"] = [step]
    late["actions"] = [{"action": "switch.turn_off", "metadata": {}, "target": wall, "data": {}}]
    for config in (on, off):
        config["triggers"] = [{"trigger": "state", "entity_id": [DOOR], "to": ["on"]}]
    return [hand, on, off, late]


async def _toilet_house(
    tmp_path: Path, how: str = "two", step: Step = Step.AUTONOMOUS
) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    hm, clock, ha = await _house(tmp_path)
    await hm.set_house_setting("consent_learning", True)
    assert hm.learning is not None
    for skill in ("light_on_entry", "light_off_leave"):
        hm.learning.steps[(skill, "toilet")] = step
    await _add_switch(ha, TOILET_WALL, "Schakelaar toilet", "toilet", "dev-wall")
    configs = _toilet(one=how == "one")
    if how == "by device":
        await _add_switch(ha, SPOT, "Spot toilet", "toilet", "dev-spot")
        configs = _by_device(configs)
    await _with(ha, hm, *configs)
    await hm.match_automations(None)
    await hm.settled()
    return hm, clock, ha


def _off(ha: FakeHomeAssistant, *automations: str) -> set[str]:
    return {a for a in automations if a in ha.states and ha.states[a].state == "off"}


@pytest.mark.parametrize("how", ["two", "one", "by device"])
async def test_on_autonomous_the_door_goes_off_and_the_switch_stays(
    tmp_path: Path, how: str
) -> None:
    """HouseMind sees that the door works the lamp, through the switch. On Autonomous it does
    that itself: the automations of the door and of the ten minutes go off, the wall switch
    keeps its own. Coming in and going out then work as HouseMind has it set."""
    hm, clock, ha = await _toilet_house(tmp_path, how)
    theirs = {DOOR_ON, TOO_LONG} | (set() if how == "one" else {DOOR_OFF})
    assert _off(ha, DOOR_ON, DOOR_OFF, TOO_LONG, TOILET_HAND) == theirs
    assert all(hm.automations.status[a] is Status.TURNED_OFF for a in theirs)
    assert hm.gate is not None and TOILET_LAMP not in hm.gate.state.other_system
    assert TOILET_WALL in hm.gate.state.hand_switches
    await _move(ha, clock, hm, "on")
    assert ha.states[TOILET_LAMP].state == "on"
    await _move(ha, clock, hm, "off")
    await until(clock, hm, local(19, 20, 5))
    assert ha.states[TOILET_LAMP].state == "on"  # someone is in
    await _move(ha, clock, hm, "on")
    await _move(ha, clock, hm, "off")
    await until(clock, hm, local(19, 20, 20))
    assert ha.states[TOILET_LAMP].state == "off"
    await hm.stop()


async def test_below_autonomous_the_door_works_the_lamp(tmp_path: Path) -> None:
    """Not on Autonomous: the automations stay on, and HouseMind keeps off the lamp the door
    works through the switch – not two that switch the same lamp."""
    hm, _clock, ha = await _toilet_house(tmp_path, step=Step.PROPOSE)
    assert not _off(ha, DOOR_ON, DOOR_OFF, TOO_LONG, TOILET_HAND)
    assert hm.gate is not None and TOILET_LAMP in hm.gate.state.other_system
    await hm.stop()


async def test_a_door_left_open_keeps_no_light_on_forever(tmp_path: Path) -> None:
    """The residents let the lamp burn ten minutes at most. HouseMind took that over, so it does
    the same where it cannot tell: the door stays open, or someone only looked in and shut it."""
    hm, clock, ha = await _toilet_house(tmp_path)
    await _move(ha, clock, hm, "on")
    await until(clock, hm, local(19, 20, 8))
    assert ha.states[TOILET_LAMP].state == "on"
    await until(clock, hm, local(19, 20, 15))
    assert ha.states[TOILET_LAMP].state == "off"
    await _move(ha, clock, hm, "off")
    await _move(ha, clock, hm, "on")
    await _move(ha, clock, hm, "off")  # only looked in
    assert ha.states[TOILET_LAMP].state == "on"
    await until(clock, hm, local(19, 20, 30))
    assert ha.states[TOILET_LAMP].state == "off"
    await hm.stop()


# -- every press does something ------------------------------------------------------------


async def _ours(
    tmp_path: Path, step: Step = Step.AUTONOMOUS
) -> tuple[HouseMind, SimulatedClock, FakeHomeAssistant]:
    """The kitchen on Autonomous with someone in it; its lamp is on, and the wall switch still
    stands on off."""
    hm, clock, ha = await _kitchen(tmp_path, {WALL_SWITCH: WALL_CONFIG})
    assert hm.learning is not None and hm.gate is not None
    for skill in ("light_on_entry", "light_off_leave"):
        hm.learning.steps[(skill, "kitchen")] = step
    await ha.simulate("binary_sensor.kitchen_motion", "on")
    await ha.simulate(LAMP, "on", {"brightness": 128}, by=Source.AUTOMATION)
    await clock.advance(60)
    await hm.settled()
    return hm, clock, ha


async def _press(ha: FakeHomeAssistant, hm: HouseMind, state: str, by: Source) -> None:
    await ha.simulate(WALL, state, by=by)
    await hm.settled()


async def test_a_press_that_would_do_nothing_switches_over(tmp_path: Path) -> None:
    """The lamp is on and the switch goes on: that press means off. The next, the switch goes
    off with the lamp off, means on again – at its stand. It counts as the hand: HouseMind
    does not switch the lamp back, and the Logboek says why."""
    hm, clock, ha = await _ours(tmp_path)
    assert "Elke druk werkt" in _device(hm, WALL)["works"]
    await _press(ha, hm, "on", Source.PHYSICAL)
    assert ha.states[LAMP].state == "off"
    assert hm.gate is not None and hm.gate.state.people_win_until[LAMP] > clock.now()
    last = hm.recent[max(hm.recent)].decision
    assert "je op de schakelaar drukte" in " ".join(hm.explain(last, 2, "nl"))
    await clock.advance(60)
    await hm.tick()
    assert ha.states[LAMP].state == "off"
    await _press(ha, hm, "off", Source.PHYSICAL)
    assert ha.states[LAMP].state == "on" and ha.states[LAMP].attributes.get("brightness")
    await hm.stop()


async def test_a_press_is_left_as_it_is_where_it_should(tmp_path: Path) -> None:
    """A press that does what it says, a switch flipped by an automation or in the app, one that
    comes back on the network, the light that only just came on, and a room HouseMind does not
    work itself: the lamp stays as its automation leaves it. Guards what must stay so."""
    for name, step, by in (
        ("automation", Step.AUTONOMOUS, Source.AUTOMATION),
        ("app", Step.AUTONOMOUS, Source.PERSON),
        ("not ours", Step.PROPOSE, Source.PHYSICAL),
    ):
        hm, clock, ha = await _ours(tmp_path / name, step)
        await _press(ha, hm, "on", by)
        assert ha.states[LAMP].state == "on", name
        await hm.stop()
    hm, clock, ha = await _ours(tmp_path / "back")
    await ha.simulate(WALL, "unavailable")
    await _press(ha, hm, "on", Source.PHYSICAL)
    assert ha.states[LAMP].state == "on"
    await _press(ha, hm, "off", Source.PHYSICAL)  # its automation puts the lamp out
    assert ha.states[LAMP].state == "off"
    await ha.simulate(LAMP, "on", by=Source.AUTOMATION)
    await clock.advance(3)
    await _press(ha, hm, "on", Source.PHYSICAL)  # coming in: light and press together
    assert ha.states[LAMP].state == "on"
    await hm.stop()


async def test_a_switch_that_was_on_for_long_is_no_press(tmp_path: Path) -> None:
    """'The switch has been on for ten minutes' starts by the clock: no hand, so HouseMind reads
    what it does with the lamp behind the switch."""
    hm, _clock, ha = await _toilet_house(tmp_path, step=Step.PROPOSE)
    config = _toilet()[-1] | {"entity": "automation.long", "id": "5020", "alias": "Lang aan"}
    config["triggers"] = [{**config["triggers"][0], "entity_id": TOILET_WALL}]
    await _with(ha, hm, config)
    reading = hm.automations.readings["automation.long"]
    assert reading.hand is None and reading.controls == {TOILET_LAMP}
    assert hm.world is not None and hm.world.occupancy.burn_limits == {"toilet": 600.0}
    await hm.stop()


async def test_where_a_switch_that_switches_over_stands_is_no_one(tmp_path: Path) -> None:
    """Flipped to on, such a switch may just have put the lamp out: that is no one coming in.
    The lamp itself says which it was."""
    for name, how, someone in (("over", OVER, False), ("follows", FOLLOWS, True)):
        hm, _clock, ha = await _kitchen(tmp_path / name, {})
        await _add_switch(ha, STAIRS, "Trap boven", "bedroom")
        await _with(ha, hm, _stairs(next(iter(how.values()))))
        await ha.simulate(STAIRS, "on", by=Source.PHYSICAL)
        await hm.settled()
        assert hm.world is not None
        assert (hm.world.occupancy.areas["bedroom"].last_hand_on is not None) is someone, name
        await hm.stop()
