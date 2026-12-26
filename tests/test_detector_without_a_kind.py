"""A smoke or leak detector that comes in without a kind (E9.7, E3.2; audit of 0.4.58, P2-27):
through MQTT, a template or a simple integration. HouseMind did nothing with it at a fire, and
did not say so. Each test fails without the change; what it checks is its docstring."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from housemind.core.clock import SimulatedClock
from housemind.runtime import HouseMind
from housemind.safety.emergency import Emergency
from tests.own_house import DIM, at, begin, make

ROOMS = {"attic": "Zolder", "laundry": "Bijkeuken"}
LAMPS = [("light.attic", "attic", "Lamp", "off", None, DIM)]


def _sensor(name: str, kind: str | None = None, area: str = "attic") -> tuple[Any, ...]:
    entity = "binary_sensor." + "".join(c if c.isalnum() else "_" for c in name.lower())
    return (entity, area, name, "off", kind, None)


async def _house(tmp_path: Path, *sensors: tuple[Any, ...]) -> tuple[HouseMind, Any]:
    clock = SimulatedClock(at(10, 20))
    ha = make(clock, ROOMS, [*LAMPS, *sensors])
    return await begin(ha, clock, tmp_path), ha


SMOKE = "binary_sensor.rookmelder_zolder"
KEY = f"entity:{SMOKE}:detector"


async def test_a_smoke_detector_without_a_kind_gets_one_question(tmp_path: Path) -> None:
    """Before the answer it does not count, and the question says so. After yes the lamps go on
    and everyone hears it, also after a rebuild of the house; after no it stays quiet."""
    hm, ha = await _house(tmp_path, _sensor("Rookmelder zolder"))
    found = hm.knowledge.get("entity", SMOKE, "detector")
    assert found is not None and found.value == {"yes": True, "what": "smoke"}
    for lang in ("nl", "en", "de", "fr"):
        key, params = hm._question(found)
        said = hm.languages.text(lang, key, **params)
        assert "Rookmelder zolder" in said and "{" not in said and "knowledge." not in said
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    assert ha.states["light.attic"].state == "off"
    await ha.simulate(SMOKE, "off")

    assert await hm.answer_knowledge(KEY, True)
    assert hm.emergencies is not None
    assert hm.emergencies.emergency_for(SMOKE) is Emergency.SMOKE
    await hm._refresh_model()
    assert hm.emergencies.emergency_for(SMOKE) is Emergency.SMOKE
    await ha.simulate(SMOKE, "on")
    await hm.settled()
    assert ha.states["light.attic"].state == "on"
    assert any("Rook" in str(n[2]) for n in ha.notifications)
    await ha.simulate(SMOKE, "off")
    await hm.settled()

    assert await hm.reopen_knowledge(KEY)
    assert await hm.answer_knowledge(KEY, False)
    assert hm.emergencies.emergency_for(SMOKE) is None
    await hm.stop()


@pytest.mark.parametrize(
    "name,what",
    [
        ("Waterlek wasmachine", "moisture"),
        ("Water leak kitchen", "moisture"),
        ("CO alarm", "carbon_monoxide"),
        ("Gaslek meterkast", "gas"),
        ("Rauchmelder Flur", "smoke"),
        ("Détecteur de fumée", "smoke"),
        ("Fuite de gaz", "gas"),
        ("Rookmelder batterij laag", None),
        ("Smoke detector test", None),
        ("CO2 hoog", None),
        ("Regensensor", None),
        ("Voordeur", None),
    ],
)
async def test_which_sensors_it_asks_about(tmp_path: Path, name: str, what: str | None) -> None:
    """In every language of HouseMind, and not about a battery, a test button or CO₂."""
    kind = "safety" if name == "CO alarm" else None
    hm, _ = await _house(tmp_path, _sensor(name, kind))
    assert list(hm.detector_doubts().values()) == ([what] if what else [])
    await hm.stop()


async def test_a_detector_that_has_its_kind_asks_nothing(tmp_path: Path) -> None:
    """The usual detector: it counts by itself, as before."""
    hm, _ = await _house(tmp_path, _sensor("Rookmelder zolder", "smoke"))
    assert not hm.detector_doubts() and hm.emergencies is not None
    assert hm.emergencies.emergency_for(SMOKE) is Emergency.SMOKE
    await hm.stop()
