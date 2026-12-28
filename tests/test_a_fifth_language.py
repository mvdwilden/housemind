"""A language is files, and no code (final audit of 0.5.0, R3-P2-47): how a noun gets its article,
how numbers are written, and what is still missing: that comes in English, and HouseMind says
so."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml

from housemind.brain.names import Names, load_lexicons
from housemind.core.clock import SimulatedClock
from housemind.i18n.catalog import PARTS, incomplete, load_languages
from housemind.knowledge import validate
from housemind.runtime import HouseMind, Paths
from tests.own_house import DIM, ROOT, at, make

SHIPPED = ROOT / "knowledge"
SPANISH = """
grammar:
  articles:
    nom: {m: el, f: la, n: el, pl: los}
  guess: m
  within: en
  thing_first: true
  links: [de]
  together: {de el: del, a el: al}
and: "y"
one_of: ""
of: "de"
numbers: [uno, dos]
fillers: [de, el, la, en]
nouns:
  lámpara: [f, lámparas]
  ventilador: [m, ventiladores]
places:
  salón: [m, en]
defaults: {light: lámpara, fan: ventilador}
states: {"on": [encendido, encendida, encendidos, encendidas]}
"""


def _own(folder: Path, *parts: str) -> Path:
    """A folder of somebody's own with a fifth language: these parts of it."""
    for part in parts:
        (folder / part).mkdir(parents=True, exist_ok=True)
        if part == "names":
            (folder / part / "es.yaml").write_text(SPANISH, encoding="utf-8")
            continue
        source = SHIPPED / part / f"en.{PARTS[part]}"
        text = source.read_text(encoding="utf-8")
        if part == "languages":
            raw = yaml.safe_load(text)
            raw["format"] |= {"language_name": "Español", "decimal": ",", "thousands": "."}
            text = yaml.safe_dump(raw, allow_unicode=True, sort_keys=False)
        (folder / part / f"es.{PARTS[part]}").write_text(text, encoding="utf-8")
    return folder


def test_a_lamp_in_spanish_has_a_spanish_article(tmp_path: Path) -> None:
    """She said "the lámpara en the salón"."""
    clock = SimulatedClock(at(10, 12))
    things = [
        ("light.a", "sala", "Lámpara", "off", None, DIM),
        ("fan.a", "sala", "Ventilador", "off", None, {}),
    ]
    model = make(clock, {"sala": "Salón"}, things).model
    names = Names(model, load_lexicons([SHIPPED, _own(tmp_path, "names")]))
    assert names.device("light.a", "es") == "la lámpara en el salón"
    assert names.device("fan.a", "es") == "el ventilador en el salón"
    assert names.device("light.a", "nl").startswith("de ")  # and the others as they were


def test_no_language_stands_in_the_code() -> None:
    """The four languages of HouseMind have what they need in their files, like any other."""
    source = (ROOT / "src" / "housemind" / "brain" / "names.py").read_text(encoding="utf-8")
    for code in ("nl", "en", "de", "fr"):
        assert f'"{code}":' not in source and f'== "{code}"' not in source, code
        rules = yaml.safe_load((SHIPPED / "names" / f"{code}.yaml").read_text())["grammar"]
        assert set(rules["articles"]["nom"]) == {"m", "f", "n", "pl"} and rules["within"]
    languages = load_languages([SHIPPED / "languages"])
    said = {code: languages.whole(code, 1600) for code in ("nl", "en", "de", "fr")}
    assert said == {"nl": "1.600", "en": "1,600", "de": "1.600", "fr": "1\u202f600"}


def test_what_a_language_still_lacks(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert incomplete([SHIPPED]) == {}
    own = _own(tmp_path / "own", "languages", "names")
    assert incomplete([SHIPPED, own]) == {"es": ["vesta", "manual", "news"]}
    whole = tmp_path / "all"
    shutil.copytree(SHIPPED, whole)
    _own(whole, "languages")
    assert validate.main([str(whole)]) == 0
    said = capsys.readouterr().out
    assert "MISSING es: vesta/es" in said and "MISSING es: names/es" in said


async def test_the_administrators_hear_which_part_is_in_english(tmp_path: Path) -> None:
    own = _own(tmp_path / "own", "languages")
    clock = SimulatedClock(at(10, 12))
    ha = make(clock, {"sala": "Salón"}, [("light.a", "sala", "Lámpara", "off", None, DIM)])
    hm = HouseMind(clock, ha, Paths([SHIPPED, own], tmp_path / "data"))
    await hm.start(autorun=False)
    try:
        assert "left_out:language:es" in hm._raised
        row = await hm.db.fetchone(
            "SELECT params FROM notifications WHERE topic = 'left_out:language:es'"
        )
        assert row is not None and "handleiding" in row["params"]
        assert json.loads(row["params"])["name"] == "Español"
    finally:
        await hm.stop()
