"""A lamp that cannot dim says "aan", not "100%" (18-12-2026). The administrator saw a switch as
a lamp at 100% in Kaarten and Netwerk. A lamp that only goes on and off – a switch or plug that
is a lamp, or a light without brightness – now says it is on: on its room's card and in the
room's line, also in the window Netwerk opens. A lamp that dims still shows how bright, also at
100%. Each test fails without the change; what it checks is its docstring."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from housemind.core.model import Entity, State
from housemind.server import views
from tests.test_house_knowledge_derived import _start


def _room(hm: Any, area_id: str) -> dict[str, Any]:
    return next(r for r in views.rooms(hm, "nl", 3) if r["id"] == area_id)


async def test_a_light_that_cannot_dim_says_on(tmp_path: Path) -> None:
    """The hall light goes only on and off. On, its room's card says it is on – no
    percentage – and the room's line says "licht aan"."""
    hm, _clock, ha = await _start(tmp_path)
    await ha.simulate("light.hall", "on")
    await hm.settled()
    room = _room(hm, "hall")
    lamp = next(a for a in room["active"] if a["icon"] == "lamp")
    assert lamp.get("onOff") is True
    assert "licht aan" in room["summary"] and "%" not in room["summary"]
    await hm.stop()


async def test_a_switch_that_is_a_lamp_says_on(tmp_path: Path) -> None:
    """A wall socket in the bedroom that is the lamp there: on, its card says it is on, not 100%,
    the room's line says "licht aan" and its drawing is lit. Off, the line says nothing of light."""

    async def setup(ha: Any, clock: Any) -> None:
        plug = Entity("switch.bedroom_lamp", "reg-plug", "Lamp", area_id="bedroom")
        await ha.add_entity(plug, State(plug.entity_id, "on", {}, clock.now()))

    hm, _clock, ha = await _start(tmp_path, setup=setup)
    hm.world.functions["switch.bedroom_lamp"] = "lamp"  # the switch is the room's lamp
    room = _room(hm, "bedroom")
    plug = next(d for d in room["devices"] if d["id"] == "switch.bedroom_lamp")
    assert plug["icon"] == "lamp" and plug.get("onOff") is True
    assert "licht aan" in room["summary"] and room["lightsOn"] == 1, room["summary"]
    await ha.simulate("switch.bedroom_lamp", "off")
    await hm.settled()
    hm.world.functions["switch.bedroom_lamp"] = "lamp"
    room = _room(hm, "bedroom")
    assert "licht" not in room["summary"] and room["lightsOn"] == 0, room["summary"]
    await hm.stop()


async def test_a_plug_that_is_no_lamp_says_nothing_of_light(tmp_path: Path) -> None:
    """A socket with something else on it is on: the room's line says nothing of light."""

    async def setup(ha: Any, clock: Any) -> None:
        plug = Entity("switch.bedroom_lamp", "reg-plug", "Socket", area_id="bedroom")
        await ha.add_entity(plug, State(plug.entity_id, "on", {}, clock.now()))

    hm, _clock, _ha = await _start(tmp_path, setup=setup)
    hm.world.functions["switch.bedroom_lamp"] = "outlet"
    room = _room(hm, "bedroom")
    assert "licht" not in room["summary"] and room["lightsOn"] == 0, room["summary"]
    await hm.stop()


async def test_a_lamp_that_dims_still_shows_how_bright(tmp_path: Path) -> None:
    """The kitchen light dims. At full it shows 100%, at half 50%, never "aan"; with the hall
    light on as well the room line of the kitchen says its percentage."""
    hm, _clock, ha = await _start(tmp_path)
    await ha.simulate("light.kitchen", "on", {"brightness": 255})
    await hm.settled()
    room = _room(hm, "kitchen")
    lamp = next(a for a in room["active"] if a["icon"] == "lamp")
    assert lamp["pct"] == 100 and "onOff" not in lamp
    assert "licht 100%" in room["summary"]
    await ha.simulate("light.kitchen", "on", {"brightness": 128})
    await hm.settled()
    room = _room(hm, "kitchen")
    assert next(a for a in room["active"] if a["icon"] == "lamp")["pct"] == 50
    assert "licht 50%" in room["summary"]
    await hm.stop()
