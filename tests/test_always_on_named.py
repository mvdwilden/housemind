"""Altijd aan has a name (E5.31): when HouseMind puts a lamp on Altijd aan back on, the
Logboek says so in the house's language, never an internal word such as 'Skills.always_on'.
(The lamp's Vandaag list that showed it first is gone, 16-12-2026.)

Written from the administrator's side: they set a lamp on Altijd aan, it goes on, and they
read the Logboek to see who did it."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from housemind.brain.levels import ALWAYS_ON, Standen
from housemind.core.clock import SimulatedClock
from housemind.core.model import Source
from housemind.demo.houses import load_demo_house
from housemind.runtime import HouseMind, Paths
from housemind.server.logbook import logbook
from tests.test_screens import viewer

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("Europe/Amsterdam")
LAMP = "light.living_reading"
LANGS = ("nl", "en", "de", "fr")


async def test_the_logbook_names_always_on_in_every_language(tmp_path: Path) -> None:
    clock = SimulatedClock(datetime(2026, 10, 19, 21, 0, tzinfo=TZ).astimezone(UTC))
    house = load_demo_house("family_home", clock, "nl")
    hm = HouseMind(clock, house.ha, Paths([ROOT / "knowledge"], tmp_path))
    await hm.start(autorun=False)
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,?,?,?)",
        ("demo-user-1", "Resident 1", 4, json.dumps({}), clock.now().isoformat()),
    )
    await hm._refresh_people()
    hm.activated = True
    assert hm.gate is not None
    hm.gate.state.inactive = False
    await house.ha.simulate(LAMP, "off", by=Source.AUTOMATION)  # off, not by a hand
    assert await hm.levels_save(LAMP, {**Standen().to_json(), "keep": "on"})
    end = clock.now() + timedelta(minutes=1)
    while clock.now() < end:
        await clock.advance(30)
        await hm.tick()
    assert house.ha.states[LAMP].state == "on", "Altijd aan puts the lamp on"
    admin = await viewer(hm, 4)
    for lang in LANGS:
        log = await logbook(hm, admin, "demo-user-1", lang)
        name = hm.model.entities[LAMP].name
        done = [str(i["text"]) for i in log["items"] if i.get("outcome") == "executed"]
        lines = [line for line in done if name in line]
        chosen = hm.languages.text(lang, "ui.stands.keep.on")  # 'Altijd aan' in the window
        assert lines and chosen.lower() in lines[0].lower(), (lang, lines)
        assert "skills." not in lines[0].lower(), (lang, lines)
        # The rule's own name, wherever HouseMind names a rule: never the key itself.
        assert hm.languages.text(lang, f"skills.{ALWAYS_ON}") != f"skills.{ALWAYS_ON}", lang
    await hm.stop()
