"""Build the example of the wall tablet for the website (E11.56): docs/try, for GitHub Pages.

The example is the same one as in the demo house (``components/ShowHouse.svelte``). This takes
the texts it uses from ``knowledge/languages``, builds the page with Vite, and notes what it
was made from, so a test can tell when it is out of date.

Usage: ``python tools/build_try.py`` (needs Node, like the frontend)
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
TEXTS = FRONTEND / "src" / "try" / "texts.json"
OUT = ROOT / "docs" / "try"
NOTE = OUT / "made-from.txt"
# What the page is made of; a change here means building it again.
SOURCES = (
    "src/try/Page.svelte",
    "src/try/main.ts",
    "src/try/index.html",
    "src/try/texts.json",
    "src/components/ShowHouse.svelte",
    "src/components/LivingHouse.svelte",
    "src/lib/show.ts",
    "src/lib/livinghouse.ts",
    "src/lib/numbers.ts",
    "src/views/Tablet.svelte",
    "vite.try.config.ts",
)
# Where it says something.
SPOKEN = (
    "src/try/Page.svelte",
    "src/components/ShowHouse.svelte",
    "src/components/ProposalCard.svelte",
    "src/views/Tablet.svelte",
    "src/lib/numbers.ts",  # the decimal sign of the numbers in the drawing
    "src/lib/show.ts",
)
# Texts whose key is put together while the page runs.
WHOLE = (
    "show.",
    "orb.",
    "weather.",
    "living_house.",
    "ui.knowledge.room.",
    "ui.tablet.",
    "scenes.name.",
    "status.people_home.",
)


def flat(tree: dict[str, Any], start: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in tree.items():
        name = f"{start}{key}"
        if isinstance(value, dict):
            out.update(flat(value, f"{name}."))
        else:
            out[name] = str(value)
    return out


def used() -> set[str]:
    """Every text key the page asks for by its full name."""
    found: set[str] = set()
    for name in SPOKEN:
        found |= set(re.findall(r'\bt\(\s*"([\w.-]+)"', (FRONTEND / name).read_text("utf-8")))
        found |= set(re.findall(r'"(show\.\w+)"', (FRONTEND / name).read_text("utf-8")))
    return found


def texts() -> dict[str, Any]:
    site = yaml.safe_load((ROOT / "docs" / "site-src" / "content.yaml").read_text("utf-8"))
    out: dict[str, Any] = {}
    for code, language in site["languages"].items():
        words = flat(yaml.safe_load((ROOT / f"knowledge/languages/{code}.yaml").read_text("utf-8")))
        voice = yaml.safe_load((ROOT / f"knowledge/vesta/{code}.yaml").read_text("utf-8"))
        keys = sorted(k for k in words if k in used() or k.startswith(WHOLE))
        out[code] = {
            "name": language["name"],
            "vesta": voice["name"],
            "texts": {k: words[k] for k in keys},
        }
    return out


def as_json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1) + "\n"


def made_from() -> str:
    digest = hashlib.sha256()
    for name in SOURCES:
        digest.update((FRONTEND / name).read_bytes())
    return digest.hexdigest()


def build() -> None:
    TEXTS.write_text(as_json(texts()), encoding="utf-8")
    npx = shutil.which("npx")
    if npx is None:
        raise SystemExit("npx is needed (Node), as for the frontend")
    subprocess.run(  # noqa: S603 - our own build
        [npx, "vite", "build", "--config", "vite.try.config.ts", "--logLevel", "warn"],
        cwd=FRONTEND,
        check=True,
    )
    NOTE.write_text(made_from() + "\n", encoding="utf-8")


if __name__ == "__main__":
    build()
    for path in sorted(OUT.iterdir()):
        print(f"wrote {path.relative_to(ROOT)} ({path.stat().st_size // 1024} kB)")
