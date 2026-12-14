"""Altijd aan has a name (E5.19, E5.31): when HouseMind puts a lamp on Altijd aan back on,
the lamp's Vandaag list says so in the house's language – the same words as the choice in
the Standen window –, never an internal word such as 'Skills.always_on'.

Written from the administrator's side: they set a lamp on Altijd aan, it goes on, and they
open the lamp in Brein › Apparaten to see who did it."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from housemind.brain.levels import ALWAYS_ON, Standen
from housemind.core.clock import SimulatedClock
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server import views

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("Europe/Amsterdam")
LAMP = "light.living_reading"
LANGS = ("nl", "en", "de", "fr")


async def test_the_vandaag_list_names_always_on_in_every_language(tmp_path: Path) -> None:
    clock = SimulatedClock(datetime(2026, 10, 19, 21, 0, tzinfo=TZ).astimezone(UTC))
    house = load_demo_house("family_home", clock, "nl")
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,?,?,?)",
        ("demo-user-1", "Resident 1", 4, json.dumps({}), clock.now().isoformat()),
    )
    await hm._refresh_people()
    assert await hm.levels_save(LAMP, {**Standen().to_json(), "keep": "on"})
    end = clock.now() + timedelta(minutes=1)
    while clock.now() < end:
        await clock.advance(30)
        await hm.tick()
    assert house.ha.states[LAMP].state == "on", "Altijd aan puts the lamp on"
    for lang in LANGS:
        rows = {r["id"]: r for r in views.devices(hm, lang)}
        on = [e["who"] for e in rows[LAMP]["levels"]["today"]["events"] if e["on"]]
        chosen = hm.languages.text(lang, "ui.stands.keep.on")  # 'Altijd aan' in the window
        assert on, lang
        assert on[-1].startswith(chosen), (lang, on[-1])
        assert "skills." not in on[-1].lower(), (lang, on[-1])
        # The rule's own name, wherever HouseMind names a rule: never the key itself.
        assert hm.languages.text(lang, f"skills.{ALWAYS_ON}") != f"skills.{ALWAYS_ON}", lang
    await hm.stop()
