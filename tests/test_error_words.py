"""The words that say what went wrong can be read in every colour scheme (audit P2-45). They were
brown on dark blue, 1.8:1 where 4.5:1 is needed – also in Hoog contrast, which exists to be
readable. Now each scheme has a colour for them, and a scheme of the administrator's own that does
not name one gets one. Each test fails without the change; what it checks is its docstring."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from housemind.knowledge.themes import contrast, load_schemes
from tests.test_themes import GOOD, ROOT, SHIPPED

FRONTEND = ROOT / "frontend" / "src"
GROUNDS = ("inkt", "vlak", "verhoogd")  # the page, a card or window, a button on it


def _worst(colours: dict[str, str]) -> float:
    return min(contrast(colours["fout"], colours[on]) for on in GROUNDS)


@pytest.mark.parametrize("scheme", sorted(p.stem for p in SHIPPED.glob("*.yaml")))
def test_what_went_wrong_is_readable_in_every_shipped_scheme(scheme: str) -> None:
    """At least 4.5:1 on every background, light and dark, and 7:1 in Hoog contrast – every file
    in the folder, so a scheme that comes later too. Its own colour, not a fallback."""
    found = load_schemes([SHIPPED]).by_id[scheme]
    assert _worst(found.colours) >= (7.0 if found.level == "AAA" else 4.5)
    assert "fout:" in (SHIPPED / f"{scheme}.yaml").read_text(encoding="utf-8")


def test_an_own_scheme_from_before_gets_a_readable_colour(tmp_path: Path) -> None:
    """A file the administrator made before this colour existed stays in the list and works: the
    scheme's own red when that is readable everywhere, else its text. So does one with a red that
    is only just readable on a card, and one that asks 7:1."""
    red = GOOD
    pale = GOOD.replace("zee", "bleek").replace("#06121C", "#1F3345")
    pale = pale.replace("#FF6B7A", "#F25A6B").replace("#5F7D99", "#6F8FAE")
    strict = GOOD.replace("zee", "streng").replace("niveau: AA", "niveau: AAA")
    strict = strict.replace("#9FB6CC", "#C9D8E6").replace("#4FC3F7", "#8FDcFF")
    strict = strict.replace("#FF6B7A", "#FFA0AA").replace("#FF9E5E", "#FFB98C")
    for name, text in (("zee", red), ("bleek", pale), ("streng", strict)):
        (tmp_path / f"{name}.yaml").write_text(text, encoding="utf-8")
    found = load_schemes([SHIPPED, tmp_path], own=tmp_path)
    assert not found.problems
    assert found.by_id["zee"].colours["fout"] == found.by_id["zee"].colours["nood"]
    assert found.by_id["bleek"].colours["fout"] == found.by_id["bleek"].colours["tekst"]
    for name, need in (("zee", 4.5), ("bleek", 4.5), ("streng", 7.0)):
        assert _worst(found.by_id[name].colours) >= need


def test_an_own_colour_that_cannot_be_read_says_so(tmp_path: Path) -> None:
    """The colour named in an own file is checked like the others: too pale or no colour at all,
    and the file stays out with the reason."""
    line = '  leren: "#F2C46B"\n'
    for name, value in (("vaal", "#6E2A0C"), ("woord", "rood"), ("goed", "#FFA0AA")):
        text = GOOD.replace("zee", name).replace(line, f'{line}  fout: "{value}"\n')
        (tmp_path / f"{name}.yaml").write_text(text, encoding="utf-8")
    found = load_schemes([tmp_path], own=tmp_path)
    assert set(found.by_id) == {"goed"} and found.by_id["goed"].colours["fout"] == "#FFA0AA"
    why = {(p.file, p.code, p.role) for p in found.problems}
    assert why == {
        ("own/vaal.yaml", "contrast", "fout"),
        ("own/woord.yaml", "not_a_colour", "fout"),
    }


def test_the_page_itself_has_a_readable_one_before_the_schemes_are_in() -> None:
    """Before HouseMind answered, the app shows the colours of its own style sheet: light and
    dark each with a readable colour for these words."""
    css = (FRONTEND / "app.css").read_text(encoding="utf-8")
    blocks = [b for b in re.findall(r"\{([^{}]*)\}", css) if "--ink:" in b]
    assert len(blocks) == 3  # dark, the device's own light, light chosen
    for block in blocks:
        colour = dict(re.findall(r"--(\w+): (#[0-9a-f]{6})", block))
        for on in ("ink", "surface", "raised"):
            assert contrast(colour["error"], colour[on]) >= 4.5, (block, on)


def test_the_banner_colour_is_never_used_for_words() -> None:
    """The dark colour behind 'Geen verbinding' is a background; as the colour of words it is what
    could not be read."""
    words = re.compile(r"(?<![-\w])color:\s*var\(--alert\)")
    files = [p for p in FRONTEND.rglob("*") if p.suffix in (".svelte", ".css")]
    assert files and not [p.name for p in files if words.search(p.read_text(encoding="utf-8"))]
