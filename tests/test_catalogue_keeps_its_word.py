"""What the device catalogue names, HouseMind really does (audit of 0.4.58, P1-21, P3-23). It
named twelve things nobody had built then – shade against the sun, an awning in at wind and rain –
and the public list is made from it."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import yaml

from housemind import __version__
from housemind.knowledge.loader import load_catalog

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "build_device_catalogue", ROOT / "tools" / "build_device_catalogue.py"
)
assert SPEC is not None and SPEC.loader is not None
TOOL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TOOL)


def _table(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("| ")]


def test_every_skill_of_the_catalogue_exists() -> None:
    """In the skills file, or named in the code itself: the energy plan, an emergency."""
    catalog, _ = load_catalog([ROOT / "knowledge" / "catalog"])
    built = set(yaml.safe_load((ROOT / "knowledge/skills/core.yaml").read_text())["skills"])
    code = "".join(p.read_text() for p in (ROOT / "src" / "housemind").rglob("*.py"))
    promised = {(k.key, s) for k in catalog.kinds.values() for s in k.skills}
    assert [(k, s) for k, s in sorted(promised) if s not in built and f'"{s}"' not in code] == []
    assert set(TOOL.BESIDE) <= set(catalog.kinds)


def test_the_public_list_is_of_this_version() -> None:
    """The rows of docs/device-catalogue.md are those of the knowledge files: run
    ``python tools/build_device_catalogue.py`` after a change."""
    made = (ROOT / "docs" / "device-catalogue.md").read_text()
    assert _table(made) == _table(TOOL.build())
    assert f"HouseMind {__version__}," in made
    assert "sun protection" not in made and "Awning" in made
