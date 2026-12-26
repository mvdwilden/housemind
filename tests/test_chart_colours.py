"""The charts take their colours from the scheme that shows (E11.23, E11.24, audit P3-19). They
had fixed colours, chosen on a dark background; on Licht seven of the ten could hardly be seen.
``frontend/src/lib/chartcolours.test.ts`` tests the colours, ``tests/test_ui_chart_colours.py``
the charts in a browser; here: no chart has a colour of its own again."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

COMPONENTS = Path(__file__).resolve().parent.parent / "frontend" / "src" / "components"
CHARTS = ["EnergyPlan", "EnergyClock", "EnergyFlow", "SystemRing", "RhythmCard", "DayRibbon"]


@pytest.mark.parametrize("chart", CHARTS)
def test_a_chart_has_no_colour_of_its_own(chart: str) -> None:
    """Only the variables of the scheme, so a scheme someone made holds here too."""
    style = (COMPONENTS / f"{chart}.svelte").read_text().split("<style>")[1]
    fixed = re.findall(
        r"(?:fill|stroke|background|color|border[a-z-]*):[^;]*#[0-9a-fA-F]{3,8}", style
    )
    assert fixed == []


@pytest.mark.parametrize("chart", ["EnergyPlan", "EnergyClock", "SystemRing"])
def test_a_part_of_a_chart_is_not_see_through(chart: str) -> None:
    """``opacity`` on a part brought a good colour under 3:1 again. Only the tint behind the
    bars and the line under your finger may let through."""
    style = (COMPONENTS / f"{chart}.svelte").read_text().split("<style>")[1]
    through = [line.strip() for line in style.splitlines() if re.search(r"[^-]opacity:", line)]
    assert [line for line in through if not re.match(r"\.(neg-band|past-band|cross) ", line)] == []
