from __future__ import annotations

from pathlib import Path

import pytest

from housemind.ai import live
from housemind.knowledge.catalog import Catalog
from housemind.knowledge.loader import load_catalog
from housemind.runtime import HouseMind
from housemind.safety import gate

ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE = ROOT / "knowledge"


@pytest.fixture(scope="session")
def catalog() -> Catalog:
    loaded, report = load_catalog([KNOWLEDGE / "catalog"])
    assert not report.warnings, report.warnings
    return loaded


@pytest.fixture(autouse=True)
def house_already_on(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """A new installation waits for the introduction (E13.4); the tests of everything else
    start with a house that is already on. ``@pytest.mark.fresh_install`` tests the wait."""
    if request.node.get_closest_marker("fresh_install") is None:
        monkeypatch.setattr(HouseMind, "FRESH_INACTIVE", False)


@pytest.fixture(autouse=True)
def answers_in_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """In the house HouseMind waits a quarter of a second for a device's answer and then goes on
    (E16.1). The pretended devices answer at once, but a busy computer may take longer: so the
    order of things in a test never depends on that. tests/test_silent_lamp.py tests the wait."""
    monkeypatch.setattr(gate, "ANSWER_S", 20.0)


@pytest.fixture(autouse=True)
def talks_without_pauses(monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody can answer her question only once they heard it, and the sound of it takes its
    time. The pretended people hear everything at once; test_phone_calls.py tests that time."""
    monkeypatch.setattr(live, "REACTS_S", -600.0)
