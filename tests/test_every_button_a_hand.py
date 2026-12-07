"""Every button is the residents' hand, whatever it operates (E4.20, design 124; the
administrator, 04-12-2026: "leer van wat er gebeurt met afstandsbedieningen die ook eventueel
het licht, media, gordijnen, beveiliging of iets anders aan gaan zetten, uit gaan zetten of
dimmen" – for every Home Assistant installation, not only theirs).

In the real house a lamp in a bedroom was never switched again: an automation that only switched
its own switch to where it already was made HouseMind take that lamp for the residents' own
switch, and leave it alone for good. Before, a button was only the hand when it switched lamps;
a remote for the curtains, the music or a scene kept its devices 'alleen kijken'. Now an
automation that only a person's press starts counts as that person, whatever it operates – with a
message along too – and a device is never its own button; safety stays as it was. Each test
fails without the change; what it checks is its docstring."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from housemind.core.model import Source
from housemind.knowledge.catalog import Step
from housemind.safety.gate import ActionRequest, Layer, Outcome
from housemind.server import views
from tests.test_hand_automations import WALL, _request, _sources, _start
from tests.test_whats_new import _person

CURTAIN = "cover.living_curtain"
CURTAINS = "automation.curtain_remote"
CURTAINS_CONFIG: dict[str, Any] = {  # a remote with open and close for the curtains
    "id": "4001",
    "alias": "Woonkamer - gordijnen afstandsbediening",
    "triggers": [
        {
            "trigger": "device",
            "domain": "mqtt",
            "device_id": "remote-2",
            "type": "action",
            "subtype": "open",
            "id": "open",
        },
        {
            "trigger": "device",
            "domain": "mqtt",
            "device_id": "remote-2",
            "type": "action",
            "subtype": "close",
            "id": "close",
        },
    ],
    "actions": [
        {
            "choose": [
                {
                    "conditions": [{"condition": "trigger", "id": ["open"]}],
                    "sequence": [{"action": "cover.open_cover", "target": {"entity_id": CURTAIN}}],
                },
                {
                    "conditions": [{"condition": "trigger", "id": ["close"]}],
                    "sequence": [{"action": "cover.close_cover", "target": {"entity_id": CURTAIN}}],
                },
            ]
        }
    ],
}
EVENING = "automation.evening_button"
EVENING_CONFIG: dict[str, Any] = {  # a button for the evening: hall lamp, the tv, a message
    "id": "4002",
    "alias": "Knop avond",
    "triggers": [
        {"trigger": "device", "domain": "mqtt", "device_id": "b", "type": "action", "subtype": "on"}
    ],
    "actions": [
        {"action": "light.toggle", "target": {"entity_id": "light.hall"}},
        {"action": "media_player.turn_on", "target": {"entity_id": "media_player.living_tv"}},
        {"scene": "scene.evening"},
        {"action": "notify.notify", "data": {"message": "Goedenavond"}},
    ],
}
SELF = "automation.kitchen_switch_itself"
SELF_CONFIG: dict[str, Any] = {  # as 'Zolder - Smart Switch Toggle' in the real house
    "id": "4003",
    "alias": "Keuken - schakelaar zichzelf",
    "triggers": [
        {
            "trigger": "device",
            "domain": "switch",
            "type": "turned_on",
            "entity_id": f"reg-{WALL}",
            "id": "aan",
        },
        {
            "trigger": "device",
            "domain": "switch",
            "type": "turned_off",
            "entity_id": f"reg-{WALL}",
            "id": "uit",
        },
    ],
    "actions": [
        {
            "choose": [
                {
                    "conditions": [{"condition": "trigger", "id": ["aan"]}],
                    "sequence": [{"action": "switch.turn_on", "target": {"entity_id": WALL}}],
                },
                {
                    "conditions": [{"condition": "trigger", "id": ["uit"]}],
                    "sequence": [{"action": "switch.turn_off", "target": {"entity_id": WALL}}],
                },
            ]
        }
    ],
}


async def test_a_remote_for_the_curtains_is_the_hand(tmp_path: Path) -> None:
    """A remote that opens and closes the living room curtains: the curtains are not only
    watched any more, the automation is the hand, and pressing 'open' counts as the person
    who pressed – HouseMind keeps off the curtains for a while (people win)."""
    hm, _clock, ha = await _start(tmp_path, {CURTAINS: CURTAINS_CONFIG})
    assert hm.gate is not None
    assert hm.automations.readings[CURTAINS].hand is Source.PHYSICAL
    assert CURTAIN not in hm.gate.state.other_system
    await ha.simulate(CURTAIN, "closed", by=Source.AUTOMATION)  # closed, as in the evening
    hm.gate.state.people_win_until.pop(CURTAIN, None)
    seen = _sources(ha)
    await ha.press("open")
    assert ha.states[CURTAIN].state == "open"
    assert [c.source for c in seen if c.entity_id == CURTAIN] == [Source.PHYSICAL]
    assert CURTAIN in hm.gate.state.people_win_until
    await hm.stop()


async def test_a_button_with_music_a_scene_and_a_message_is_the_hand(tmp_path: Path) -> None:
    """A button that toggles the hall lamp, turns on the tv, starts a scene and sends a
    message is the hand too: the hall lamp and the tv are not only watched, and what the
    button does to the lamp counts as the person who pressed."""
    hm, _clock, ha = await _start(tmp_path, {EVENING: EVENING_CONFIG})
    assert hm.gate is not None
    assert hm.automations.readings[EVENING].hand is Source.PHYSICAL
    assert not {"light.hall", "media_player.living_tv"} & hm.gate.state.other_system
    seen = _sources(ha)
    await ha.press("on")
    assert ha.states["light.hall"].state == "on"
    assert [c.source for c in seen if c.entity_id == "light.hall"] == [Source.PHYSICAL]
    await hm.stop()


async def test_a_switch_that_starts_itself_stays_a_lamp(tmp_path: Path) -> None:
    """An automation that switches its own switch to where it already is – as in the real
    house – does not make that switch the residents' own: it stays a lamp of the room, and on
    Autonomous HouseMind switches it."""
    hm, clock, ha = await _start(tmp_path, {SELF: SELF_CONFIG})
    assert hm.gate is not None and hm.skills is not None and hm.learning is not None
    assert WALL not in hm.gate.state.hand_switches
    assert WALL not in hm.gate.state.other_system
    hm.gate.state.roles[WALL] = "light"  # a switch that is a lamp
    hm.skills.forget()
    assert WALL in [e.entity_id for e in hm.skills._entities("kitchen", "light")]
    hm.learning.steps[("light_on_entry", "kitchen")] = Step.AUTONOMOUS
    decision = await hm.consider(_request(clock, WALL, "switch.turn_on"))
    assert decision is not None and decision.executed
    assert ha.states[WALL].state == "on"
    await hm.stop()


async def test_what_is_new_names_what_housemind_may_now_operate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After the update to 0.4.20, on Involved, What is new says once which devices HouseMind
    may operate now: the curtains of the remote and the switch that was taken for its own
    button. A house without such a button gets no such line."""
    monkeypatch.setattr(views, "__version__", "0.4.20")
    hm, _clock, _ha = await _start(tmp_path, {CURTAINS: CURTAINS_CONFIG, SELF: SELF_CONFIG})
    assert hm.gate is not None
    hm.gate.state.roles[WALL] = "light"
    await _person(hm, "user-3", 3, {"onboarded": True, "seen_version": "0.4.19"})
    await hm._refresh_people()
    viewer = await views.load_viewer(hm, "user-3", None, True)
    news = views.whats_new(hm, viewer, "nl")
    assert news is not None
    names = sorted(
        (hm.model.entities[CURTAIN].name, hm.model.entities[WALL].name), key=str.casefold
    )
    assert news["list"][-1] == f"Dit mag HouseMind nu ook bedienen: {', '.join(names)}."
    await hm.stop()

    hm, _clock, _ha = await _start(tmp_path / "none", {})
    await _person(hm, "user-3", 3, {"onboarded": True, "seen_version": "0.4.19"})
    await hm._refresh_people()
    viewer = await views.load_viewer(hm, "user-3", None, True)
    news = views.whats_new(hm, viewer, "nl")
    assert news is not None and not [line for line in news["list"] if "nu ook" in line]
    await hm.stop()


async def test_the_lamps_day_says_you_with_a_button(tmp_path: Path) -> None:
    """Vandaag met deze lamp: the hall lamp switched on with the evening button says "Jij, met
    een knop"; switched off on the wall itself, "Jij, met de hand"."""
    hm, _clock, ha = await _start(tmp_path, {EVENING: EVENING_CONFIG})
    await ha.press("on")
    await ha.simulate("light.hall", "off", by=Source.PHYSICAL)
    day = views._lamp_today(hm, "nl", "light.hall")["events"]
    assert [e["who"] for e in day][-2:] == ["Jij, met een knop", "Jij, met de hand"]
    await hm.stop()


async def test_a_button_never_loosens_safety(tmp_path: Path) -> None:
    """A remote that arms and disarms the alarm and locks and unlocks the front door is the
    hand too – but HouseMind itself still never disarms the alarm and never opens the lock."""
    config: dict[str, Any] = {
        "id": "4004",
        "alias": "Afstandsbediening alarm",
        "triggers": [
            {
                "trigger": "device",
                "domain": "mqtt",
                "device_id": "r",
                "type": "action",
                "subtype": "arm",
            },
            {
                "trigger": "device",
                "domain": "mqtt",
                "device_id": "r",
                "type": "action",
                "subtype": "disarm",
            },
        ],
        "actions": [
            {
                "action": "alarm_control_panel.alarm_arm_away",
                "target": {"entity_id": "alarm_control_panel.home"},
            },
            {
                "action": "alarm_control_panel.alarm_disarm",
                "target": {"entity_id": "alarm_control_panel.home"},
            },
            {"action": "lock.unlock", "target": {"entity_id": "lock.front_door"}},
        ],
    }
    hm, clock, _ha = await _start(tmp_path, {"automation.alarm_remote": config})
    assert hm.gate is not None
    assert hm.automations.readings["automation.alarm_remote"].hand is Source.PHYSICAL
    for entity_id, action in (
        ("alarm_control_panel.home", "alarm_control_panel.alarm_disarm"),
        ("lock.front_door", "lock.unlock"),
        ("lock.front_door", "lock.open"),
    ):
        request = ActionRequest(
            Layer.REFLEX,
            entity_id,
            action,
            {},
            reason="test",
            area_id="hall",
            created_at=clock.now(),
        )
        decision = await hm.gate.submit(request)
        assert decision.outcome is Outcome.DENIED, action
    await hm.stop()
