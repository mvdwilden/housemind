"""The example of the wall tablet (E11.56): one example, in the demo house and as a web page on
GitHub (docs/try). The web page is built from the app's own screen and the app's own words; these
tests say when it has to be built again. How it looks and works: tests/test_ui_living_house.py."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
AGAIN = "out of date: run python tools/build_try.py"


def _tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_try", ROOT / "tools" / "build_try.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_web_page_has_the_words_of_the_app() -> None:
    tool = _tool()
    texts = tool.texts()
    assert set(texts) == {"en", "nl", "de", "fr"}
    assert tool.TEXTS.read_text(encoding="utf-8") == tool.as_json(texts), AGAIN
    # Every text the page asks for by its name is there, in every language; a text that counts
    # has one for one and one for more.
    for code, language in texts.items():
        for key in tool.used():
            there = key in language["texts"] or f"{key}.other" in language["texts"]
            assert there, f"{code} has no {key}"


def test_the_web_page_is_built_from_the_app_as_it_is_now() -> None:
    tool = _tool()
    assert tool.NOTE.read_text(encoding="utf-8").strip() == tool.made_from(), AGAIN
    page = (tool.OUT / "index.html").read_text(encoding="utf-8")
    for name in re.findall(r'(?:src|href)="\./([^"]+)"', page):
        assert (tool.OUT / name).exists(), name


def test_the_web_page_loads_nothing_from_elsewhere() -> None:
    """No fonts, scripts or pictures from another site: nobody is followed (E15)."""
    out = _tool().OUT
    page = (out / "index.html").read_text(encoding="utf-8")
    style = (out / "try.css").read_text(encoding="utf-8")
    assert not re.findall(r'(?:src|href)="(?:https?:)?//', page)
    assert not re.findall(r"url\(\s*['\"]?(?:https?:)?//", style)


def test_the_site_leads_to_it_in_every_language() -> None:
    for code in ("en", "nl", "de", "fr"):
        prefix = "" if code == "en" else "../"
        page = ROOT / "docs" / ("index.html" if code == "en" else f"{code}/index.html")
        assert f'href="{prefix}try/?lang={code}"' in page.read_text(encoding="utf-8")
