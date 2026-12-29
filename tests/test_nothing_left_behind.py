"""What HouseMind promises about somebody's data (E12.4, E12.8, E15.4, E15.6, E15.7, E15.9,
E18.15; audit of 0.4.58): forgotten is forgotten everywhere, erased is gone from the file too,
the diagnostics package holds no name, and a key goes to nobody else. Each test fails on 0.4.58."""

from __future__ import annotations

import json
import logging
import sqlite3
import stat
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml

from housemind.ai.keystore import KeyStore
from housemind.ai.service import AIConfig
from housemind.memory.database import Database
from housemind.memory.forgetting import OWN_ROWS, who_columns
from housemind.runtime import HouseMind
from housemind.support import diagnostics
from tests.test_always_starts import EVENING, ROOT, build

GONE = "demo-user-2"
SECRET = "geheimezin over mijn bloeddruk"


async def _where(hm: HouseMind, needle: str) -> set[str]:
    found = set()
    for table in await hm.db.fetchall("SELECT name FROM sqlite_master WHERE type = 'table'"):
        for row in await hm.db.fetchall(f"SELECT * FROM {table['name']}"):
            fields = dict(row)
            place = f"{table['name']}.{fields.get('key', '')}"
            found |= {f"{place}.{k}" for k, v in fields.items() if needle in str(v)}
    return found


async def test_forgotten_everywhere_also_in_the_file(tmp_path: Path) -> None:
    """Everything one person did in the app, then "Vergeet mij": the id and the words are in no
    table, no setting and not in the file any more; what is about the house stays."""
    hm = build(tmp_path)
    await hm.start(autorun=False)
    now = hm.clock.now().isoformat()
    await hm.db.execute(
        "INSERT INTO people(user_id, display_name, level, consents, created) VALUES(?,?,4,'{}',?)",
        (GONE, "Bewoner Twee", now),
    )
    await hm._keep_talk(SECRET, "Goed.", (GONE, None), "app", None)
    await hm.set_admin_step("lighting", "observe", GONE)
    await hm.set_parts({"ventilation": "off"}, GONE, True)
    lamp = next(e for e in hm.model.entities if e.startswith("light."))
    await hm.tidy_mark(lamp, "always", GONE)
    await hm.tidy_choose("missing_ref:automation.x", "leave", GONE)
    await hm.db.set_setting("care", {"person": "person.resident_2", "contact": GONE})
    await hm.db.execute(
        "INSERT INTO ai_log(at, purpose, provider, model, sent, received, ok, cost)"
        " VALUES(?, 'ask', 'x', 'x', ?, 'antwoord', 1, 0.25)",
        (now, json.dumps({"question": SECRET})),
    )
    assert len(await _where(hm, GONE)) > 4
    await hm.db.checkpoint()
    copy = tmp_path / "housemind.v99.bak"  # from before an update
    copy.write_bytes((tmp_path / "housemind.db").read_bytes())
    (tmp_path / "housemind.v98.bak").write_bytes(b"half a copy " + GONE.encode())
    assert await hm.forget_me(GONE)
    assert await _where(hm, GONE) == set() and await _where(hm, "geheimezin") == set()
    for file in tmp_path.glob("housemind.*"):  # noqa: ASYNC240
        assert b"geheimezin" not in file.read_bytes() and GONE.encode() not in file.read_bytes()
    assert copy.exists() and not (tmp_path / "housemind.v98.bak").exists()
    assert (await hm.db.get_setting("admin_step"))["lighting"]["step"] == "observe"
    cost = await hm.db.fetchone("SELECT sum(cost) AS c FROM ai_log")
    assert cost is not None and cost["c"] == 0.25
    assert "care_contact_gone" in hm._raised  # nobody would hear it when it stays quiet
    await hm.stop()
    again = build(tmp_path)  # and the next start reads what is left
    await again.start(autorun=False)
    assert again.safe_mode is None and await _where(again, GONE) == set()
    await again.stop()


async def test_every_table_with_a_person_in_it_is_covered(tmp_path: Path) -> None:
    """A new table cannot be forgotten: whoever adds one that is about a person alone chooses."""
    db = Database(tmp_path / "x.db")
    await db.open()
    columns = await db._run(who_columns)
    must_have = {t for t, c in columns.items() for _, may_be_empty in c if not may_be_empty}
    assert must_have <= OWN_ROWS and set(columns) >= OWN_ROWS
    await db.close()


async def test_a_file_from_before_gets_smaller_at_night(tmp_path: Path) -> None:
    """What was erased takes no room and is not to be read back in a backup."""
    path = tmp_path / "x.db"
    db = Database(path)
    await db.open()
    await db.close()
    old = sqlite3.connect(path, isolation_level=None)
    old.execute("PRAGMA journal_mode=DELETE")
    old.execute("PRAGMA auto_vacuum=NONE")
    old.execute("VACUUM")
    assert old.execute("PRAGMA auto_vacuum").fetchone()[0] == 0
    long_ago = (EVENING - timedelta(days=60)).isoformat()
    rows = [(long_ago, "light.x", f"oudgeheim {i} " + "x" * 200) for i in range(5000)]
    old.executemany(
        "INSERT INTO events(at, entity_id, new_state, source) VALUES(?,?,?,'device')", rows
    )
    old.close()
    before = path.stat().st_size
    db = Database(path)
    await db.open()
    await db.cleanup(EVENING)
    vacuum = await db.fetchone("PRAGMA auto_vacuum")
    assert vacuum is not None and vacuum[0] == 2
    await db.close()
    assert path.stat().st_size < before / 4 and b"oudgeheim" not in path.read_bytes()


async def test_the_diagnostics_package_holds_no_name(tmp_path: Path) -> None:
    """Lines as HouseMind and its libraries write them, with every kind of name in them."""
    own = tmp_path / "own"
    (own / "catalog").mkdir(parents=True)
    (own / "catalog" / "voorbeeldnaam.yaml").write_text("kinds: [", encoding="utf-8")
    hm = build(tmp_path / "data", own)
    hm.ha.model.areas = {  # type: ignore[attr-defined]
        k: type(a)(a.id, a.name, a.floor_id, ("Pietjes hol",)) if k == "living" else a
        for k, a in hm.ha.model.areas.items()  # type: ignore[attr-defined]
    }
    await hm.start(autorun=False)
    diagnostics.RECENT.records.clear()
    log = logging.getLogger("housemind.test")
    device = next(d.name for d in hm.model.devices.values())
    room = next(iter(hm.model.areas.values()))
    for line in (
        f"Step failed for {device}",
        f"Reading {room.name} failed",
        f"KeyError: '{room.id}'",
        "Is it warm in Pietjes hol",
        "Service mobile_app_iphone_van_voorbeeldnaam not found",
        "Cannot connect to host voorbeeldnaam-thuis.local:8123 ssl:default",
        "Cannot connect to host [2001:db8:0:1:abcd::12]:8123",
        "Device 02:00:00:11:22:33 left",
        "401 invalid x-api-key sk-voorbeeld-ABCDEFG1234567",
        "Skipped knowledge file /config/housemind/catalog/voorbeeldnaam.yaml: bad",
        "home at 52.12345, 4.67890",
        "light.kitchen did not answer in 1.25 s",
    ):
        log.warning(line)
    said = "\n".join((await hm.diagnostics())["log"][-12:]).lower()
    for secret in (
        device.lower(),
        room.name.lower(),
        f"'{room.id}'",
        "pietjes",
        "voorbeeld",
        "2001:db8",
        "02:00:00",
        "abcdefg",
        "52.12",
        "light.kitchen",
    ):
        assert secret not in said, secret
    assert "did not answer in 1.25 s" in said and "keyerror" in said  # still of use
    await hm.stop()


# -- the AI's address and key (E12.4, E15.9) ------------------------------------------------


def test_an_address_goes_only_with_a_service_that_has_one() -> None:
    """After an own address, Anthropic was asked at that address, with the new key."""
    old = "http://192.168.1.9:1234/v1"
    for service in ("anthropic", "gemini"):
        assert AIConfig.from_dict({"provider": service, "base_url": old}).base_url is None
    assert AIConfig.from_dict({"provider": "openai_compatible", "base_url": old}).base_url == old
    task = "ai_task.house"
    assert AIConfig.from_dict({"provider": "home_assistant", "base_url": task}).base_url == task
    assert AIConfig.from_dict({"provider": "home_assistant", "base_url": old}).base_url is None
    assert AIConfig.from_dict({"provider": "openai", "base_url": task}).base_url is None


async def test_a_key_does_not_go_to_another_address(tmp_path: Path) -> None:
    """The same kind of service at somebody else's address: the old key is erased, unless a new
    one comes with it. Another path at the same address keeps it."""
    hm = build(tmp_path)
    await hm.start(autorun=False)

    def at(url: str) -> AIConfig:
        return AIConfig(enabled=True, provider="openai_compatible", base_url=url)

    await hm.ai.configure(at("https://one.example/v1"), api_key="sk-one")
    await hm.ai.configure(at("https://one.example/v2"))
    assert hm.ai.keys.get("ai:openai_compatible") == "sk-one"
    await hm.ai.configure(at("https://two.example/v1"))
    assert hm.ai.keys.get("ai:openai_compatible") is None
    await hm.ai.configure(at("https://three.example/v1"), api_key="sk-three")
    assert hm.ai.keys.get("ai:openai_compatible") == "sk-three"
    await hm.stop()


def test_a_key_is_written_in_one_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A power cut halfway leaves the keys there were; a damaged file asks for the key again
    instead of stopping the start."""
    store = KeyStore(tmp_path)
    store.set("ai:x", "one")
    for name in ("key", "store"):
        assert stat.S_IMODE((tmp_path / name).stat().st_mode) == 0o600

    def cut(*args: Any) -> None:
        raise OSError("power cut")

    with monkeypatch.context() as patch:
        patch.setattr("housemind.ai.keystore.os.replace", cut)
        with pytest.raises(OSError, match="power"):
            store.set("ai:x", "two")
    assert KeyStore(tmp_path).get("ai:x") == "one"
    (tmp_path / "key").write_bytes(b"half")
    assert KeyStore(tmp_path).get("ai:x") is None
    store.set("ai:x", "three")
    assert store.get("ai:x") == "three"


async def test_another_assistant_gets_the_question_without_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A general question to an assistant of Home Assistant: as to HouseMind's own AI, only the
    question, and the name is back in the answer (E12.8)."""
    hm = build(tmp_path)
    await hm.start(autorun=False)
    who = next(p.name for p in await hm.ha.users())
    asked: list[str] = []

    async def converse(agent: str, text: str, lang: str) -> str:
        asked.append(text)
        return f"Leuk voor {text.split()[-1]}"

    monkeypatch.setattr(hm.ha, "converse", converse, raising=False)
    monkeypatch.setattr(hm, "forward_agents", lambda: ["conversation.cloud"])
    await hm.db.set_setting("assist_forward", "agent:conversation.cloud")
    reply = await hm._forward(f"Verzin iets voor a@b.nl en {who}", "nl")
    assert asked == ["Verzin iets voor email_1 en resident_1"]
    assert reply == f"Leuk voor {who}"  # two of them are called that: the whole name
    await hm.stop()


def test_everyone_who_lives_there_sees_the_app() -> None:
    """Home Assistant shows an App to administrators only, unless it says otherwise (E2.4)."""
    config = yaml.safe_load((ROOT / "ha_app_stable" / "config.yaml").read_text(encoding="utf-8"))
    assert config["panel_admin"] is False
