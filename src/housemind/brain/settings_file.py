"""Saving the house's settings as a file, and reading them back in (E13.20, E13.21, 20.18).

One readable file, ``housemind-instellingen-JJJJ-MM-DD.json``: the house settings (never a key or
a secret, also not nested), the house rules, people's own moments, the roles of rooms an
administrator chose, what people answered about the house (E3.20), what is left alone or
protected, limits and steps set by hand, the parts, the standen and the wait of each lamp, the
temperatures of each room, what happens at an alarm, and the thresholds. No conversations, no
logbook, no people, and no consents: a yes is given in this house, so HouseMind asks again.
Reading it back shows first what will change; devices and rooms this house does not have are
skipped. A file of a newer version, another format, or with a part that is not what it should be
is refused, with the reason: then nothing changes. What does not succeed halfway is put back as
it was. Every setting goes through the same checks as on the screen, and a file never loosens
safety: the protected list only grows, and no room loses a role that protects (QA 2, M-2).
"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import TYPE_CHECKING, Any

from housemind import __version__
from housemind.brain import house_settings, room_temps
from housemind.brain.house_knowledge import CONFIRMED, SUGGESTED, split_key
from housemind.brain.rules import acceptable
from housemind.energy.model import EnergySettings
from housemind.knowledge.area_roles import ROLE_ORDER

if TYPE_CHECKING:
    from housemind.runtime import HouseMind

_LOGGER = logging.getLogger(__name__)

FORMAT = "housemind-settings"
VERSION = 1
SECRET_WORDS = ("secret", "token", "password", "key")
WHO = "by"  # who chose a step or "Bewust uit": no people in the file
# What each part of the file has to be; a part that is not there stays as it is in this house.
SHAPES: dict[str, type] = {
    "settings": dict,
    "house_rules": list,
    "scenes": list,
    "area_roles": dict,
    "house_knowledge": list,
}
PER_LAMP = ("lamp_stands", "lamp_off_wait")
# The house settings that travel with the file: what people chose, nothing learned or secret,
# and no consent (learning, forwarding questions: QA 2, M-2).
SETTING_KEYS = house_settings.FILE_KEYS  # the one table (code QA 3, punt 1)
# A role that protects: a garage keeps a roller door shut, a room inside gets the whole smoke
# reaction. A file never takes such a role away (QA 2, M-2).
PROTECTIVE_ROLES = frozenset({"garage"})
RULE_COLUMNS = (
    "scope_type",
    "scope_id",
    "effect",
    "action",
    "value",
    "time_from",
    "time_to",
    "conditions",
    "source_text",
)


# What people answered about the house (E3.20) travels too. The kind of a room goes with the
# roles; what an automation does is only read. Which part of the answer is the person's own.
KNOWN_FIELDS = {
    "role": "role",
    "function": "function",
    "temperature": "sensor",
    "opening": "yes",
    "status_led": "yes",
    "one_door": "yes",
    "covering": "yes",
    "detector": "yes",
    "lamp": "yes",
    "button": "yes",
    "rolled_up": "yes",
    "works": "yes",
    "senses": "yes",
    "leads_out": "yes",
}


def _clean(value: Any) -> Any:
    """Never a key or a secret, also not deeper inside a setting."""
    if isinstance(value, dict):
        return {
            k: _clean(v)
            for k, v in value.items()
            if k != WHO and not any(word in str(k).lower() for word in SECRET_WORDS)
        }
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def name(hm: HouseMind) -> str:
    return f"housemind-instellingen-{hm.clock.now().date().isoformat()}.json"


async def make(hm: HouseMind) -> dict[str, Any]:
    """The settings file of this house."""
    settings = {}
    for key in SETTING_KEYS:
        value = await hm.db.get_setting(key)
        if value is not None:
            settings[key] = _clean(value)
    rules = [
        {c: row[c] for c in RULE_COLUMNS}
        for row in await hm.db.fetchall("SELECT * FROM house_rules WHERE enabled = 1 ORDER BY id")
    ]
    scenes = [
        {"area_id": r["area_id"], "key": r["key"], "name": r["name"], "states": r["states"]}
        for r in await hm.db.fetchall("SELECT * FROM scenes WHERE source = 'person' ORDER BY id")
    ]
    roles = {
        str(r["area_id"]): str(r["role"])
        for r in await hm.db.fetchall("SELECT * FROM areas WHERE role_source = 'person'")
        if r["role"]
    }
    return {
        "format": FORMAT,
        "version": VERSION,
        "housemind": __version__,
        "made": hm.clock.now().isoformat(),
        "settings": settings,
        "house_rules": rules,
        "scenes": scenes,
        "area_roles": roles,
        "house_knowledge": _knowledge(hm),
    }


def _knowledge(hm: HouseMind) -> list[dict[str, Any]]:
    """What people answered about the house: only the answer, not what it was derived from."""
    out = []
    for finding in sorted(hm.knowledge.findings.values(), key=lambda f: f.key):
        part = KNOWN_FIELDS.get(finding.field)
        if part is None or finding.status == SUGGESTED or part not in finding.value:
            continue
        if (finding.kind, finding.field) == ("area", "role"):
            continue
        out.append(
            {
                "about": finding.key,
                part: finding.value[part],
                "right": finding.status == CONFIRMED,
                "own": finding.source == "person",
            }
        )
    return out


def _fit_knowledge(hm: HouseMind, raw: Any, skipped: list[str]) -> list[dict[str, Any]]:
    """The answers for this house: about something it has, that nobody answered here yet, and
    never one that makes a door or a window no longer count as one (it only gets safer)."""
    out = []
    for one in raw if isinstance(raw, list) else []:
        about = split_key(str(one.get("about"))) if isinstance(one, dict) else None
        if about is None:
            continue
        kind, subject, field = about
        part = KNOWN_FIELDS.get(field)
        here = subject in (hm.model.areas if kind == "area" else hm.model.entities)
        if part is None or part not in one or not here or (kind, field) == ("area", "role"):
            skipped.append(subject)
            continue
        found = hm.knowledge.get(kind, subject, field)
        if found is not None and found.status != SUGGESTED:
            continue  # answered in this house: that stays
        no_door = field == "opening" and bool(one[part]) is not bool(one.get("right"))
        no_cover = field == "covering" and subject not in hm.covering_doubts()
        no_sensor = field == "temperature" and one[part] not in hm.model.entities
        no_alarm = field == "detector" and subject not in hm.detector_doubts()
        no_lamp = field == "lamp" and subject not in hm.lamp_doubts()
        no_button = field == "button" and subject not in hm.button_doubts()
        no_screen = field == "rolled_up" and subject not in hm.screen_doubts()
        no_works = field == "works" and subject not in hm.works_doubts()
        no_sense = field == "senses" and subject not in hm.sense_doubts()
        no_way = field == "leads_out" and subject not in hm.doors_unsure
        no_kind = no_cover or no_alarm or no_lamp or no_button or no_screen or no_works
        no_kind = no_kind or no_sense or no_way
        if no_door or no_sensor or no_kind:
            skipped.append(subject)
            continue
        out.append(one)
    # What it works goes first: once its role is known, that is no question any more (E9.3).
    return sorted(out, key=lambda one: not str(one["about"]).endswith(":works"))


async def _take_knowledge(hm: HouseMind, one: dict[str, Any]) -> bool:
    """One answer, given the way the screen gives it, with the screen's checks."""
    about = str(one["about"])
    kind, subject, field = split_key(about) or ("", "", "")
    part = KNOWN_FIELDS[field]
    value = one[part]
    if one.get("own") and field in ("role", "function"):
        return isinstance(value, str) and await hm.answer_knowledge(about, True, value)
    said = {part: value, "options": [value]} if field == "temperature" else {part: value}
    if field == "detector":
        said |= {"what": hm.detector_doubts().get(subject)}  # which kind its name says here
    if field == "senses":
        said |= {"what": hm.sense_doubts().get(subject)}
    if field == "works":
        what = hm.works_doubts().get(subject)
        if what is None:
            return False  # nothing here that asks for it any more
        said |= {"what": what}
    now = hm.clock.now()
    await hm.knowledge.suggest(kind, subject, field, said, None, now, None, "rules", again=True)
    return await hm.answer_knowledge(about, bool(one.get("right")))


def _known(hm: HouseMind, key: str) -> bool:
    """A device, a room or a part key this house has."""
    if key in hm.model.entities:
        return True
    if key.startswith("area:"):
        return key[5:] in hm.model.areas
    if "@" in key:
        return key.partition("@")[2] in hm.model.areas
    return "." not in key  # a part or a domain


def _fit(hm: HouseMind, data: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """What of the file fits this house, and what is skipped (by name)."""
    skipped: list[str] = []
    settings: dict[str, Any] = {}
    for key, value in (data.get("settings") or {}).items():
        if key not in SETTING_KEYS:
            continue
        if key in ("excluded", "protected") and isinstance(value, list):
            skipped += [str(e) for e in value if str(e) not in hm.model.entities]
            value = [e for e in value if str(e) in hm.model.entities]
        elif key == "pet_areas" and isinstance(value, list):
            skipped += [str(a) for a in value if str(a) not in hm.model.areas]
            value = [a for a in value if str(a) in hm.model.areas]
        elif key in PER_LAMP and isinstance(value, dict):
            skipped += [str(e) for e in value if str(e) not in hm.model.entities]
            value = {k: v for k, v in value.items() if str(k) in hm.model.entities}
        elif key == "lamp_stands_off" and isinstance(value, list):
            skipped += [str(e) for e in value if str(e) not in hm.model.entities]
            value = [e for e in value if str(e) in hm.model.entities]
        elif key == "room_temperatures" and isinstance(value, dict):
            skipped += [str(a) for a in value if str(a) not in hm.model.areas]
            value = {k: v for k, v in value.items() if str(k) in hm.model.areas}
        elif key in ("admin_max_step", "admin_step") and isinstance(value, dict):
            skipped += [str(k) for k in value if not _known(hm, str(k))]
            value = {k: v for k, v in value.items() if _known(hm, str(k))}
        elif key in ("tidy_choices", "tidy_marks") and isinstance(value, dict):
            # A choice is 'kind:target', 'Bewust uit' just the target: an entity, a device or
            # an integration (B-244).
            aim = {
                str(k): str(k).partition(":")[2] if key == "tidy_choices" else str(k) for k in value
            }
            here = {t for t in aim.values() if t in hm.model.devices or _known(hm, t)}
            skipped += [t for t in aim.values() if t not in here]
            value = {k: v for k, v in value.items() if aim[str(k)] in here}
            for k, v in list(value.items()):  # 'Bewust uit' on a card with several things
                things = v.get("only") if isinstance(v, dict) else None
                if not isinstance(things, list) or not things:
                    continue
                there = [t for t in things if t in hm.model.devices or t in hm.model.entities]
                skipped += [str(t) for t in things if t not in there]
                if there:
                    value[k] = {**v, "only": there}
                else:
                    del value[k]
        settings[key] = _clean(value)
    rules = []
    for rule in data.get("house_rules") or []:
        if not isinstance(rule, dict):
            continue
        scope, target = str(rule.get("scope_type")), str(rule.get("scope_id"))
        if (scope == "entity" and target not in hm.model.entities) or (
            scope == "area" and target not in hm.model.areas
        ):
            skipped.append(target)
            continue
        row = {c: _text(rule.get(c)) for c in RULE_COLUMNS}
        if not acceptable(row):
            skipped.append(str(rule.get("source_text") or target))  # 95 degrees, or half a rule
            continue
        rules.append(row)
    scenes = []
    for scene in data.get("scenes") or []:
        if not isinstance(scene, dict):
            continue
        named = scene.get("name") is None or isinstance(scene.get("name"), str)
        if str(scene.get("area_id")) in hm.model.areas and named and scene.get("key"):
            scenes.append(scene)
        else:
            skipped.append(
                str(scene.get("name") if named and scene.get("name") else "")
                or str(scene.get("area_id"))
            )
    roles = {}
    for area_id, role in (data.get("area_roles") or {}).items():
        now = hm.area_roles.get(area_id)
        if (
            area_id in hm.model.areas
            and role in ROLE_ORDER
            and not (now in PROTECTIVE_ROLES and role != now)
            and not (role == "outside" and now != "outside")
        ):
            roles[area_id] = str(role)
        else:
            skipped.append(area_id)
    fitting = {
        "settings": settings,
        "house_rules": rules,
        "scenes": scenes,
        "area_roles": roles,
        "house_knowledge": _fit_knowledge(hm, data.get("house_knowledge"), skipped),
    }
    return fitting, sorted(set(skipped))


def _refused(data: Any) -> str | None:
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        return "format"
    version = data.get("version")
    if not isinstance(version, int) or version > VERSION:
        return "newer"
    if any(part in data and not isinstance(data[part], what) for part, what in SHAPES.items()):
        return "damaged"  # a list that is no list: read as empty it would wipe every rule
    for part in ("house_rules", "scenes"):
        if any(not isinstance(row, dict) for row in data.get(part) or []):
            return "damaged"  # and so would a list of things that are no rules
    return None


def _replaces(data: dict[str, Any], fitting: dict[str, Any]) -> bool:
    """The rules of the file come in the place of those of the house – not when none of them can
    be used here: then the house keeps its own."""
    return "house_rules" in data and (bool(fitting["house_rules"]) or not data["house_rules"])


async def preview(hm: HouseMind, data: Any) -> dict[str, Any]:
    """'Dit verandert': per group what reading the file would replace, and what is skipped."""
    reason = _refused(data)
    if reason is not None:
        return {"ok": False, "reason": reason}
    try:
        fitting, skipped = _fit(hm, data)
    except (TypeError, ValueError, AttributeError, KeyError):
        return {"ok": False, "reason": "damaged"}
    changed = [
        key
        for key, value in fitting["settings"].items()
        if _clean(await hm.db.get_setting(key)) != value
    ]
    return {
        "ok": True,
        "made": data.get("made"),
        "changes": {
            "settings": changed,
            "house_rules": len(fitting["house_rules"]) if _replaces(data, fitting) else None,
            "scenes": len(fitting["scenes"]) if "scenes" in data else None,
            "area_roles": len(fitting["area_roles"]),
            "house_knowledge": len(fitting["house_knowledge"]),
        },
        "skipped": skipped,
    }


async def apply(hm: HouseMind, data: Any) -> dict[str, Any]:
    """Replace those parts with the file's; the rest stays (after the administrator's yes)."""
    shown = await preview(hm, data)
    if not shown["ok"]:
        return shown
    fitting, _ = _fit(hm, data)
    now = hm.clock.now().isoformat()
    before = await _as_it_is(hm)

    def replace(conn: sqlite3.Connection) -> None:
        """All or nothing: a file that breaks off halfway once left a house without rules."""
        if _replaces(data, fitting):
            conn.execute("UPDATE house_rules SET enabled = 0 WHERE enabled = 1")
        for rule in fitting["house_rules"]:
            conn.execute(
                f"INSERT INTO house_rules(created, created_by, {', '.join(RULE_COLUMNS)}) "
                f"VALUES(?, NULL, {', '.join('?' for _ in RULE_COLUMNS)})",
                (now, *[rule[c] for c in RULE_COLUMNS]),
            )
        if "scenes" in data:
            conn.execute("DELETE FROM scenes WHERE source = 'person'")
        for scene in fitting["scenes"]:
            conn.execute(
                "INSERT OR REPLACE INTO scenes(area_id, key, name, source, states, created_at) "
                "VALUES(?,?,?, 'person', ?, ?)",
                (
                    scene["area_id"],
                    str(scene.get("key")),
                    scene.get("name"),
                    _text(scene.get("states")) or "{}",
                    now,
                ),
            )
        for area_id, role in fitting["area_roles"].items():
            conn.execute(
                "UPDATE areas SET role = ?, role_source = 'person' WHERE area_id = ?",
                (role, area_id),
            )

    try:
        await hm.db.transaction(replace)
        for key, value in fitting["settings"].items():
            try:
                taken = await _set(hm, key, value)
            except (ValueError, TypeError, KeyError, AttributeError):
                taken = False  # not what this setting looks like: the house keeps its own
            if not taken:
                shown["skipped"].append(key)
        await hm.reload_settings()
    except Exception:
        _LOGGER.exception("The settings file could not be read in; everything goes back")
        await _put_back(hm, before)
        return {"ok": False, "reason": "failed"}
    for one in fitting["house_knowledge"]:
        if not await _take_knowledge(hm, one):
            shown["skipped"].append(str(one["about"]))
    shown["skipped"] = sorted(set(shown["skipped"]))
    return shown


Before = tuple[dict[str, Any], list[int], list[dict[str, Any]], list[dict[str, Any]]]


async def _as_it_is(hm: HouseMind) -> Before:
    """Everything a file may replace, as it is now: when something fails, it goes back."""
    kept = {key: await hm.db.get_setting(key) for key in (*SETTING_KEYS, "parts_off")}
    rules = await hm.db.fetchall("SELECT id FROM house_rules WHERE enabled = 1")
    scenes = await hm.db.fetchall("SELECT * FROM scenes WHERE source = 'person'")
    areas = await hm.db.fetchall("SELECT area_id, role, role_source FROM areas")
    return kept, [int(r["id"]) for r in rules], [dict(r) for r in scenes], [dict(r) for r in areas]


async def _put_back(hm: HouseMind, before: Before) -> None:
    settings, rules, scenes, areas = before

    def back(conn: sqlite3.Connection) -> None:
        conn.execute("UPDATE house_rules SET enabled = 0 WHERE enabled = 1")
        conn.executemany("UPDATE house_rules SET enabled = 1 WHERE id = ?", [(r,) for r in rules])
        conn.execute("DELETE FROM scenes WHERE source = 'person'")
        for row in scenes:
            names = ", ".join(row)
            marks = ", ".join("?" for _ in row)
            conn.execute(f"INSERT INTO scenes({names}) VALUES({marks})", tuple(row.values()))
        for row in areas:
            conn.execute(
                "UPDATE areas SET role = ?, role_source = ? WHERE area_id = ?",
                (row["role"], row["role_source"], row["area_id"]),
            )

    await hm.db.transaction(back)
    for key, value in settings.items():
        await hm.db.set_setting(key, value)
    await hm.reload_settings()


async def _set(hm: HouseMind, key: str, value: Any) -> bool:
    """One setting from the file, through the same checks as on the screen (QA 2, M-2); a bad
    value is left out and the house keeps its own."""
    if key == "protected":
        if not isinstance(value, list):
            return False
        current = {str(e) for e in await hm.setting("protected") or []}
        added = {str(e) for e in value if str(e) in hm.model.entities}
        await hm.db.set_setting(key, sorted(current | added))  # the list only grows
        return True
    if key == "admin_step":
        ok = isinstance(value, dict)
        for k, v in (value if isinstance(value, dict) else {}).items():
            step = v.get("step") if isinstance(v, dict) else v
            ok = (
                await hm.set_admin_step(str(k), step if isinstance(step, str) else None, None)
                and ok
            )
        return ok
    if key == "thresholds":
        ok = isinstance(value, dict)
        for part, values in (value if isinstance(value, dict) else {}).items():
            ok = (
                await hm.set_thresholds(str(part), values if isinstance(values, dict) else None)
                and ok
            )
        return ok
    if key == "energy":
        if hm.energy is None:
            return False
        await hm.energy.save_settings(EnergySettings.within(value, hm.energy.settings))
        return True
    if key in ("tidy_choices", "tidy_marks"):
        return await hm.tidy_read_in(key, value)
    if key == "naming_style":  # the room in the names in Home Assistant (E14.3)
        return isinstance(value, str) and await hm.naming_style(value)
    if key in PER_LAMP:  # a lamp of its own each, checked against what that lamp can
        if not isinstance(value, dict):
            return False
        save = hm.levels_save if key == "lamp_stands" else hm.off_wait_save
        return all([await save(str(lamp), one) for lamp, one in value.items()])
    if key == "lamp_stands_off":
        if not isinstance(value, list):
            return False
        return all([await hm.levels_use(str(lamp), False) for lamp in value])
    if key == "room_temperatures":
        return await hm.room_temps_read_in(room_temps.parse(value))
    return await hm.set_house_setting(key, value)


def _text(value: Any) -> Any:
    """Columns that hold JSON as text get text again."""
    if isinstance(value, dict | list):
        return json.dumps(value)
    return value
