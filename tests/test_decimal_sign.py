"""The decimal sign comes from the reader's language file, everywhere on the screen (E11.20,
audit P3-13). The savings per day and the AI's costs always had a point, also in Dutch, German
and French; and a language someone made themselves got the browser's sign, not its own.

``frontend/src/lib/numbers.test.ts`` tests the function; here: no screen goes round it."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SCREENS = Path(__file__).resolve().parent.parent / "frontend" / "src"
# Positions in a drawing, not text; and the one place where numbers are written.
DRAWS = {"lib/dayview.ts", "lib/livinghouse.ts", "lib/show.ts", "lib/numbers.ts"}
OWN_WAY = re.compile(
    r"\.toFixed\([1-9]|FractionDigits: [^0]|format\.decimal|toLocaleString\((lang|language)?\)"
)
WHOLE = re.compile(r"Math\.round\([^\n]*\)\.toLocaleString")  # thousands, no decimals


def test_no_screen_writes_a_decimal_its_own_way() -> None:
    """Every number with decimals goes through ``decimals``, ``money`` or ``percentage``. A new
    screen that writes one itself shows up here."""
    found = []
    for file in sorted([*SCREENS.rglob("*.svelte"), *SCREENS.rglob("*.ts")]):
        name = file.relative_to(SCREENS).as_posix()
        if name in DRAWS or ".test." in name:
            continue
        for number, line in enumerate(file.read_text().splitlines(), 1):
            if OWN_WAY.search(line) and not WHOLE.search(line):
                found.append(f"{name}:{number} {line.strip()[:90]}")
    assert found == []


@pytest.mark.parametrize("wrong", ["{day.cost.toFixed(2)}", "{cost.toLocaleString(lang)}"])
def test_the_check_sees_what_was_wrong(wrong: str) -> None:
    """The lines of before are the kind this looks for."""
    assert OWN_WAY.search(wrong)
