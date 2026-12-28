"""The agreements of the Source of Truth that a program can check (final audit of 0.5.0,
R3-P2-45): what it says must be so, and stay so."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CODE = ROOT / "src" / "housemind"


def _where(pattern: str) -> dict[str, int]:
    """In which files of the code, and how often."""
    found = {}
    for path in sorted(CODE.rglob("*.py")):
        times = len(re.findall(pattern, path.read_text(encoding="utf-8")))
        if times:
            found[str(path.relative_to(CODE))] = times
    return found


def test_one_way_out_to_a_device() -> None:
    """Only the safety gate gives a device an order (E9.1): the adapters are what it uses."""
    ways = set(_where(r"\.call_action\(")) - {"ha/fake.py", "ha/websocket.py", "ha/adapter.py"}
    assert ways == {"safety/gate.py"}
    # Z-Wave lamps in one radio message: each of them was judged by the gate first.
    together = set(_where(r"\.multicast\(")) - {"ha/fake.py", "ha/websocket.py"}
    assert together <= {"parts/thinking.py"}


def test_looking_changes_nothing() -> None:
    """Only the brain's round and the emergencies move the house on; a screen, a question to
    Vesta, an AI and a message look (design 70.1). The history plays a world of its own."""
    assert set(_where(r"world\.snapshot\(")) <= {
        "parts/thinking.py",
        "parts/emergencies.py",
        "brain/history.py",
    }


def test_no_new_place_takes_a_lamp_by_its_kind() -> None:
    """A lamp behind a switch is a lamp too (E5.33): new code asks ``is_lamp``. These are the
    places where the kind itself is meant; the number may only go down."""
    now = _where(r"""startswith\(\(?["']light\.""")
    assert sum(now.values()) <= 21, now


def test_the_languages_a_room_is_known_in() -> None:
    """Rooms are recognised in the app's own languages and in seventeen others (E1.11)."""
    text = (ROOT / "knowledge" / "rooms.yaml").read_text(encoding="utf-8")
    own = {p.stem for p in (ROOT / "knowledge" / "languages").glob("*.yaml")}
    raw = yaml.safe_load(text)
    codes = {k for k in _codes(raw) if k not in own}
    assert len(own) == 4 and len(codes) == 17, sorted(codes)


def _codes(raw: object) -> set[str]:
    found: set[str] = set()
    if isinstance(raw, dict):
        for key, value in raw.items():
            if isinstance(key, str) and re.fullmatch(r"[a-z]{2}(-[A-Za-z]+)?", key):
                found.add(key)
            found |= _codes(value)
    return found
