"""The reaction time on Expert is honest (B-508). The administrator's screenshot of Over
HouseMind (30-11-2026): the line had no label – "ui.about_facts.reaction_label" – and said
"hooguit 158365 ms". That was no slow reaction: a lamp going off minutes after the room became
empty was timed from the moment the sensor went off. Now only what HouseMind does at once on a
change counts. Each test fails without the change; what it checks is its docstring."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from housemind.knowledge.catalog import Step
from tests.test_groups import _house

ROOT = Path(__file__).resolve().parents[1]
LAMP = "light.living_ceiling"


def _nothing(ha: object, clock: object) -> None:
    """The family house as it is."""


async def test_a_lamp_going_off_later_is_no_reaction(tmp_path: Path) -> None:
    """Someone comes into the living room: the light goes on, and that is timed. They leave; the
    lamp waits its own two minutes, dims and goes out. Those minutes are no reaction time: the
    meter keeps only the light going on."""
    hm, ha, clock = await _house(tmp_path, _nothing)
    assert hm.learning is not None
    for skill in ("light_on_entry", "light_off_leave"):
        hm.learning.steps[(skill, "living")] = Step.AUTONOMOUS
    assert await hm.off_wait_save(LAMP, 2)  # its own wait: off two minutes after
    await ha.simulate("binary_sensor.living_presence", "on")
    assert ha.states[LAMP].state == "on"
    timed = len(hm.status.reactions)
    assert timed >= 1
    await ha.simulate("binary_sensor.living_presence", "off")
    for _ in range(60):  # half an hour, without the minute's round: only what was planned
        await clock.advance(30)
        await hm.settled()
    assert ha.states[LAMP].state == "off"
    assert len(hm.status.reactions) == timed, hm.status.reactions
    await hm.stop()


def test_every_line_of_over_housemind_has_its_label() -> None:
    """Each line of 'Goed om te weten' has a label in every language: no key on the screen."""
    sheet = (ROOT / "frontend" / "src" / "sheets" / "About.svelte").read_text()
    keys = set(re.findall(r'key: "([a-z_]+)"', sheet))
    assert "reaction" in keys
    for lang in ("nl", "en", "de", "fr"):
        texts = yaml.safe_load((ROOT / "knowledge" / "languages" / f"{lang}.yaml").read_text())
        facts = texts["ui"]["about_facts"]
        missing = sorted(k for k in keys if f"{k}_label" not in facts)
        assert not missing, (lang, missing)
