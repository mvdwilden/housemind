"""Altijd aan has a name (E5.31): HouseMind puts a lamp on Altijd aan back on. The Logboek has
no line about it (the administrator, 24-12-2026: "vul het logboek niet met meldingen over
apparaten dat altijd aan blijft"); whoever asks "Waarom?" at the lamp reads it in the house's
language, never an internal word such as 'Skills.always_on'.

Written from the administrator's side: they set a lamp on Altijd aan, it goes on, and they
read the Logboek and the lamp's own row."""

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


async def test_the_lamp_says_always_on_and_the_logbook_does_not(tmp_path: Path) -> None:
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
        assert not [i for i in log["items"] if name in str(i.get("text"))], lang
        chosen = hm.languages.text(lang, "ui.stands.keep.on")  # 'Altijd aan' in the window
        why = await hm.why_device(LAMP, lang)
        assert chosen.lower() in why.lower(), (lang, why)
        assert "skills." not in why.lower(), (lang, why)
        # The rule's own name, wherever HouseMind names a rule: never the key itself.
        assert hm.languages.text(lang, f"skills.{ALWAYS_ON}") != f"skills.{ALWAYS_ON}", lang
    await hm.stop()
