"""Converting Home Assistant JSON into HouseMind types. Pure functions, easy to test."""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from housemind.core.model import (
    Area,
    Category,
    Context,
    Device,
    Entity,
    Floor,
    HouseModel,
    Label,
    Source,
    State,
)
from housemind.ha.adapter import (
    HAAutomation,
    HAConfigEntry,
    HAFailedRun,
    HAFlip,
    HALightRhythm,
    HAScript,
    HAStep,
    HATrigger,
    HistoryChange,
)
from housemind.knowledge.words import plain

_LOGGER = logging.getLogger(__name__)

# Steps inside an automation's actions that change no device (waiting, checking, variables).
_GROUPS = ("and", "or", "not")  # conditions together, also in short form: {"or": [...]}
_NO_EFFECT = frozenset(
    {"delay", "wait_template", "wait_for_trigger", "condition", "stop", "variables", *_GROUPS}
)
# Steps where a sequence may stop, wait for long or go another way.
_MAY_STOP = frozenset(
    {"condition", "stop", "wait_template", "wait_for_trigger", "choose", "if", *_GROUPS}
)
_TARGET_KEYS = ("entity_id", "area_id", "device_id", "floor_id", "label_id")
_DIM = ("brightness_increase", "brightness_decrease")  # a lamp's device actions (E4.20)
# What a switch does when it is flipped (E5.34).
# "light.turn_{{ trigger.to_state.state }}": the word on or off comes from the switch itself.
_AS_THE_SWITCH = re.compile(r"^(\w+\.turn_)\{\{\s*trigger\.to_state\.state\s*\}\}$")
_TOLD_BY_STATE = re.compile(
    r"^\{\{\s*trigger\.to_state\.state\s*(==|!=)\s*['\"](on|off)['\"]\s*\}\}$"
)
_TOLD_BY_ID = re.compile(r"^\{\{\s*trigger\.id\s*(==|!=)\s*['\"]([^'\"]+)['\"]\s*\}\}$")
_FLIP_TYPES = {
    "turned_on": ("on",),
    "turned_off": ("off",),
    "toggled": ("on", "off"),
    "changed_states": ("on", "off"),
}


def parse_time(value: str | None) -> datetime:
    if not value:
        return datetime.now(UTC)
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return datetime.now(UTC)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def parse_context(raw: dict[str, Any] | None) -> Context | None:
    if not raw or not raw.get("id"):
        return None
    return Context(id=str(raw["id"]), user_id=raw.get("user_id"), parent_id=raw.get("parent_id"))


def _whole(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _each(rows: Iterable[dict[str, Any]], what: str) -> Iterator[tuple[dict[str, Any], str]]:
    """Every row of a registry that has an id. An odd integration once gave one without: that
    is one device less, never a house that does not start (E16.6)."""
    for row in rows:
        name = row.get(what) if isinstance(row, dict) else None
        if name:
            yield row, str(name)
        else:
            _LOGGER.warning("Home Assistant gave a row without %s; left out", what)


# What Home Assistant means as text, whatever an integration put there.
_TEXTS = ("unit_of_measurement", "device_class", "state_class", "friendly_name")
# What it means as a list: what these can do, and which trackers a person has.
_LISTS = (
    "device_trackers",
    "effect_list",
    "fan_modes",
    "hvac_modes",
    "options",
    "preset_modes",
    "source_list",
    "supported_color_modes",
    "swing_modes",
)


def _attributes(raw: Any) -> dict[str, Any]:
    """The attributes of a state, the ones that are text as text and lists as a list: a unit
    that was a number once kept the whole house from starting (E16.6)."""
    out = dict(raw) if isinstance(raw, dict) else {}
    for key in _TEXTS:
        if out.get(key) is not None and not isinstance(out[key], str):
            out[key] = str(out[key])
    for key in _LISTS:
        if out.get(key) is not None and not isinstance(out[key], list):
            out[key] = [out[key]] if isinstance(out[key], str) else []
    return out


def parse_state(raw: dict[str, Any] | None) -> State | None:
    if not raw or not raw.get("entity_id"):
        return None
    return State(
        entity_id=str(raw["entity_id"]),
        state=str(raw.get("state", "unknown")),
        attributes=_attributes(raw.get("attributes")),
        last_changed=parse_time(raw.get("last_changed")),
        context=parse_context(raw.get("context")),
    )


def build_model(
    floors: list[dict[str, Any]],
    areas: list[dict[str, Any]],
    devices: list[dict[str, Any]],
    entities: list[dict[str, Any]],
    states: dict[str, State],
    labels: list[dict[str, Any]] | None = None,
    categories: dict[str, list[dict[str, Any]]] | None = None,
) -> HouseModel:
    """Combine the registries with state attributes into one house model.

    Device class, features, unit and colour modes come from the state attributes, which HA
    always fills in for active entities; the registry adds ids, areas and categories.
    """
    model = HouseModel()
    for raw in labels or []:  # labels and categories: hints, never leading (E3.14)
        if raw.get("label_id"):
            model.labels[str(raw["label_id"])] = Label(
                str(raw["label_id"]), str(raw.get("name") or raw["label_id"]), raw.get("icon")
            )
    for scope, found in (categories or {}).items():
        for raw in found or []:
            if raw.get("category_id"):
                model.categories[str(raw["category_id"])] = Category(
                    str(raw["category_id"]), scope, str(raw.get("name") or ""), raw.get("icon")
                )
    for f, floor_id in _each(floors, "floor_id"):
        model.floors[floor_id] = Floor(floor_id, f.get("name") or floor_id, f.get("level"))
    for a, area_id in _each(areas, "area_id"):
        model.areas[area_id] = Area(
            area_id,
            a.get("name") or area_id,
            a.get("floor_id"),
            tuple(str(x) for x in a.get("aliases") or ()),
            tuple(str(x) for x in a.get("labels") or ()),
            a.get("icon") or None,
        )
    for d, device_id in _each(devices, "id"):
        name = d.get("name_by_user") or d.get("name") or device_id
        model.devices[device_id] = Device(
            device_id,
            name,
            d.get("area_id"),
            d.get("integration"),
            d.get("manufacturer"),
            d.get("model"),
            tuple(
                f"{pair[0]}:{pair[1]}"
                for pair in d.get("identifiers") or ()
                if isinstance(pair, list | tuple) and len(pair) == 2
            ),
            tuple(str(x) for x in d.get("labels") or ()),
            service=d.get("entry_type") == "service",
            disabled=d.get("disabled_by") is not None,
            named_by_person=bool(d.get("name_by_user")),
        )
    registry = {entity_id: e for e, entity_id in _each(entities, "entity_id")}
    for entity_id in sorted(set(registry) | set(states)):
        reg = registry.get(entity_id, {})
        state = states.get(entity_id)
        attrs = state.attributes if state else {}
        capabilities: dict[str, Any] = dict(reg.get("capabilities") or {})
        modes = attrs.get("supported_color_modes")
        if isinstance(modes, list | tuple | set | frozenset):
            capabilities["supported_color_modes"] = list(modes)
        for key in ("options", "event_types"):  # what a sensor or an event can say (E3.56)
            if entity_id.startswith(("sensor.", "event.")) and isinstance(attrs.get(key), list):
                capabilities[key] = list(attrs[key])
        name = (
            reg.get("name") or reg.get("original_name") or attrs.get("friendly_name") or entity_id
        )
        model.entities[entity_id] = Entity(
            entity_id=entity_id,
            registry_id=str(reg.get("id") or entity_id),
            name=str(name),
            device_id=reg.get("device_id"),
            area_id=reg.get("area_id"),
            device_class=attrs.get("device_class")
            or reg.get("device_class")
            or reg.get("original_device_class"),
            supported_features=_whole(
                attrs.get("supported_features") or reg.get("supported_features")
            ),
            unit=attrs.get("unit_of_measurement") or reg.get("unit_of_measurement"),
            entity_category=reg.get("entity_category"),
            disabled=reg.get("disabled_by") is not None,
            hidden=reg.get("hidden_by") is not None,
            off_by_integration=reg.get("disabled_by") == "integration",
            platform=reg.get("platform"),
            capabilities=capabilities,
            unique_id=str(reg["unique_id"]) if reg.get("unique_id") is not None else None,
            translation_key=reg.get("translation_key"),
            labels=tuple(str(x) for x in reg.get("labels") or ()),
            categories={
                str(scope): str(category)
                for scope, category in (reg.get("categories") or {}).items()
                if category
            },
            config_entry_id=reg.get("config_entry_id"),
            original_name=reg.get("original_name"),
            named_by_person=bool(reg.get("name")),
            follows_device=bool(reg.get("has_entity_name")),
            icon=reg.get("icon") or None,  # only what a person chose; never original_icon
        )
    return model


_ENTITY_ID = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
_REF_KEYS = {"entity_id": "entity", "entities": "entity", "device_id": "device", "area_id": "area"}


def refs_of(config: Any) -> tuple[str, ...]:
    """Every explicit reference in a configuration: ``entity_id``, ``device_id`` and
    ``area_id`` in triggers, conditions, actions, targets and a blueprint's input (B-236).
    A template is left out: what it points to is not certain. A scene it makes itself with
    ``scene.create`` is ``creates:scene.…``: it exists only after the first run."""
    found: list[str] = []

    def add(kind: str, value: Any) -> None:
        for item in value if isinstance(value, list) else [value]:
            if not isinstance(item, str):
                continue
            for part in (p.strip() for p in item.split(",")):
                if not part or "{" in part or part in ("all", "none"):
                    continue
                if kind == "entity" and not _ENTITY_ID.match(part):
                    continue
                found.append(f"{kind}:{part}")

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            # A scene the configuration makes itself (scene.create) exists once it ran.
            if node.get("action", node.get("service")) == "scene.create":
                scene_id = _mapping(node.get("data")).get("scene_id")
                if isinstance(scene_id, str) and scene_id and "{" not in scene_id:
                    found.append(f"creates:scene.{scene_id}")
            for key, value in node.items():
                kind = _REF_KEYS.get(str(key))
                if kind is not None and not isinstance(value, dict):
                    add(kind, value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(config)
    return tuple(dict.fromkeys(found))


_AIM_KEYS = {"area_id": "area", "floor_id": "floor", "label_id": "label"}
_AIM_TEMPLATE = re.compile(
    r"\b(area|floor|label)_(?:entities|devices|areas)\(\s*['\"]([^'\"]+)['\"]"
)


def aims_of(config: Any) -> tuple[str, ...]:
    """The rooms, floors and labels a configuration steers as a whole: ``area:keuken``. What
    gets that room or label later is steered too, so HouseMind says so first (E14.3). Also the
    ones a template names, by their id or their name."""
    found: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                kind = _AIM_KEYS.get(str(key))
                if kind is not None:
                    found.extend(f"{kind}:{i}" for i in _ids(value) if "{" not in i)
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, str) and "{" in node:
            found.extend(f"{kind}:{plain(name)}" for kind, name in _AIM_TEMPLATE.findall(node))
            found.extend(f"{kind}:{name}" for kind, name in _AIM_TEMPLATE.findall(node))

    walk(config)
    return tuple(dict.fromkeys(found))


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return list(value) if isinstance(value, list | tuple) else [value]


def _ids(value: Any) -> tuple[str, ...]:
    """Entity, area or device ids: one string, a comma separated string or a list."""
    out: list[str] = []
    for item in _as_list(value):
        if isinstance(item, str):
            out += [part.strip() for part in item.split(",") if part.strip()]
    return tuple(out)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        return float(value)
    except ValueError:
        return None  # an entity id as the limit: not a fixed number


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _single(value: Any) -> str | None:
    items = [v for v in _as_list(value) if isinstance(v, str)]
    return items[0] if len(items) == 1 else None


def _duration(value: Any) -> float | None:
    """Home Assistant's "for" in seconds: {hours, minutes, seconds}, "HH:MM[:SS]" or a number
    of seconds; a template says nothing (E5.2)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, dict):
        units = {"days": 86400, "hours": 3600, "minutes": 60, "seconds": 1, "milliseconds": 0.001}
        total = 0.0
        for unit, factor in units.items():
            if unit in value:
                number = _number(value[unit])
                if number is None:
                    return None  # a template in one of them
                total += number * factor
        return total
    if isinstance(value, str):
        pieces = value.strip().split(":")
        try:
            numbers = [float(p) for p in pieces]
        except ValueError:
            return None
        if len(numbers) == 1:
            return numbers[0]
        if len(numbers) in (2, 3):
            hours, minutes, seconds = [*numbers, 0.0][:3]  # HH:MM or HH:MM:SS
            return hours * 3600 + minutes * 60 + seconds
    return None


def _all_triggers(raw: Any) -> list[Any]:
    """The triggers of an automation in one row: Home Assistant also takes a list of them inside
    another ("triggers" in a trigger)."""
    found: list[Any] = []
    for item in _as_list(raw):
        if isinstance(item, list):
            found += _all_triggers(item)
        elif isinstance(item, dict) and "triggers" in item:
            if item.get("enabled") is not False:
                found += _all_triggers(item["triggers"])
        else:
            found.append(item)
    return found


def _offset(value: Any) -> float:
    """A sun trigger's offset in seconds: "-00:45:00" is before it."""
    early = isinstance(value, str) and value.strip().startswith("-")
    seconds = _duration(value.strip().lstrip("+-") if isinstance(value, str) else value)
    return 0.0 if seconds is None else -seconds if early else seconds


def _worked_out(raw: dict[str, Any], waits: Any = None) -> bool:
    """A template says how long it waits, or whether it counts at all (B-595)."""
    return (waits is not None and _duration(waits) is None) or isinstance(raw.get("enabled"), str)


def _by_day(item: dict[str, Any]) -> bool:
    """A condition that is only true while it is light: after sunrise, before sunset, or above a
    level and not below one – the level itself may be a helper."""
    if item.get("condition") == "numeric_state":
        return item.get("above") is not None and item.get("below") is None
    after, before = item.get("after"), item.get("before")
    if after == "sunset" or before == "sunrise":
        return after == "sunrise" or before == "sunset"  # odd, and surely not simply "dark"
    return after == "sunrise" or before == "sunset"


def parse_trigger(raw: Any) -> HATrigger | None:
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return None
    platform = raw.get("trigger") or raw.get("platform")
    if not isinstance(platform, str):
        return None
    if platform in ("sun", "zone"):
        to = _single(raw.get("event"))
    elif platform == "device":
        to = _single(raw.get("type"))
    elif platform == "event":
        to = _single(raw.get("event_type"))  # which event: a button, an action in the app (E4.20)
    elif platform == "mqtt":
        to = _single(raw.get("topic"))  # where it comes from: "zigbee2mqtt/button/action"
    else:
        to = _single(raw.get("to"))
    attribute = raw.get("attribute")
    subtype = raw.get("subtype") if platform == "device" else None
    # A trigger like "occupancy.cleared" has its wait under options (E3.52).
    waits = raw.get("for", _mapping(raw.get("options")).get("for"))
    return HATrigger(
        platform=platform,
        # A trigger like "switch.turned_on" names its entities under target (E4.20).
        entity_ids=_ids(raw.get("entity_id")) + _ids(_mapping(raw.get("target")).get("entity_id")),
        to=to,
        subtype=str(subtype) if isinstance(subtype, str | int) else None,
        attribute=attribute if isinstance(attribute, str) else None,
        below=_number(raw.get("below")),
        above=_number(raw.get("above")),
        at=_single(raw.get("at")),
        for_s=_duration(waits),
        days=platform == "time" and bool(raw.get("weekday")),
        offset_s=_offset(raw.get("offset")) if platform == "sun" else 0.0,
        zone=_single(raw.get("zone")) if platform == "zone" else None,
        worked_out=_worked_out(raw, waits),
    )


def _grouped(found: list[HATrigger], kind: str) -> list[HATrigger]:
    """What stands inside "or" or "not" says something else than on its own (B-595)."""
    return found if kind == "and" else [replace(c, group=c.group or kind) for c in found]


def parse_conditions(raw: Any) -> list[HATrigger]:
    """What must be true for an automation, in the terms of a trigger, also inside and/or/not:
    to say in plain words what it does (E12.13, B-346) and what is its own (E4.26); a template
    stays a template."""
    found: list[HATrigger] = []
    for item in _as_list(raw):
        if isinstance(item, str):
            found.append(HATrigger(platform="template"))  # a template in short form
            continue
        if not isinstance(item, dict) or item.get("enabled") is False:
            continue
        kind = item.get("condition")
        if kind in _GROUPS:
            found += _grouped(parse_conditions(item.get("conditions")), str(kind))
            continue
        if kind is None:  # together in short form: {"or": [...]}
            for group in _GROUPS:
                found += _grouped(parse_conditions(item.get(group)), group)
            continue
        if not isinstance(kind, str):
            continue
        attribute = item.get("attribute")
        to = item.get("state") if kind == "state" else item.get("type")
        if kind == "sun":
            to = item.get("after") or item.get("before")
        found.append(
            HATrigger(
                platform=kind,
                entity_ids=_ids(item.get("entity_id")),
                to=_single(to),
                attribute=attribute if isinstance(attribute, str) else None,
                below=_number(item.get("below")),
                above=_number(item.get("above")),
                at=_single(item.get("after") or item.get("before")) if kind == "time" else None,
                for_s=_duration(item.get("for")),
                offset_s=max(
                    (_offset(item.get(f"{side}_offset")) for side in ("after", "before")), key=abs
                ),
                zone=_single(item.get("zone")) if kind == "zone" else None,
                worked_out=_worked_out(item, item.get("for")),
                by_day=kind in ("sun", "numeric_state") and _by_day(item),
            )
        )
    return found


def _on_the_way(actions: Any) -> tuple[list[HATrigger], list[HATrigger]]:
    """What must be true somewhere inside the actions (E4.26) – choose, if, a condition between
    two steps, repeat – and what they wait for, as a trigger. Not which trigger or side it was:
    that says nothing of the house."""
    asked: list[HATrigger] = []
    waits: list[HATrigger] = []
    for raw in _as_list(actions):
        if isinstance(raw, list):
            inside = _on_the_way(raw)
            asked += inside[0]
            waits += inside[1]
            continue
        if isinstance(raw, str):
            asked += parse_conditions(raw)  # a template between two steps, in short form
            continue
        if not isinstance(raw, dict) or raw.get("enabled") is False:
            continue
        repeat = _mapping(raw.get("repeat"))
        for option in _as_list(raw.get("choose")):
            asked += parse_conditions(_mapping(option).get("conditions"))
        for said in (raw.get("if"), repeat.get("while"), repeat.get("until")):
            asked += parse_conditions(said)
        if "condition" in raw or set(_GROUPS) & set(raw):
            asked += parse_conditions(raw)
        if "wait_template" in raw:
            waits.append(HATrigger(platform="template"))
        waits += [t for t in map(parse_trigger, _all_triggers(raw.get("wait_for_trigger"))) if t]
        for branch in _branches(raw):
            inside = _on_the_way(branch)
            asked += inside[0]
            waits += inside[1]
    return [c for c in asked if c.platform != "trigger"], waits


def _walk(
    actions: Any,
    steps: list[HAStep],
    other: list[int],
    starts: list[str] | None = None,
    besides: list[str] | None = None,
) -> None:
    """Collect the device actions of an automation, also inside choose, if and repeat –
    and the scenes and scripts it starts (E11.45), and what each other action is (E4.20)."""

    def aside(what: str) -> None:
        other[0] += 1
        if besides is not None:
            besides.append(what)

    for raw in _as_list(actions):
        if isinstance(raw, list):
            _walk(raw, steps, other, starts, besides)
            continue
        if not isinstance(raw, dict) or raw.get("enabled") is False:
            continue
        nested = False
        for option in _as_list(raw.get("choose")):
            if isinstance(option, dict):
                _walk(option.get("sequence"), steps, other, starts, besides)
                nested = True
        for key in ("then", "else", "default", "sequence", "parallel"):
            if key in raw:
                _walk(raw[key], steps, other, starts, besides)
                nested = True
        repeat = raw.get("repeat")
        if isinstance(repeat, dict):
            _walk(repeat.get("sequence"), steps, other, starts, besides)
            nested = True
        if starts is not None and isinstance(raw.get("scene"), str):
            starts.append(raw["scene"])  # the short form: {"scene": "scene.evening"}
        action = raw.get("action") or raw.get("service")
        if isinstance(action, str) and _AS_THE_SWITCH.match(action.strip()):
            for side in ("on", "off"):  # on or off, as the switch that starts it (E5.34)
                both = {k: v for k, v in raw.items() if k not in ("action", "service")}
                both["action"] = _AS_THE_SWITCH.sub(rf"\g<1>{side}", action.strip())
                _walk(both, steps, other, starts, besides)
            continue
        if starts is not None and isinstance(action, str):
            starts.extend(_started(action, raw))
        if isinstance(action, str) and "." in action:
            target = _mapping(raw.get("target"))
            data = _mapping(raw.get("data"))
            ids = {
                key: _ids(target.get(key)) + _ids(data.get(key)) + _ids(raw.get(key))
                for key in _TARGET_KEYS
            }
            if ids["floor_id"] or ids["label_id"]:
                aside("target")  # a target HouseMind cannot resolve to devices
            steps.append(
                HAStep(
                    action=action,
                    entity_ids=ids["entity_id"],
                    area_ids=ids["area_id"],
                    device_ids=ids["device_id"],
                    data={k: v for k, v in data.items() if k not in _TARGET_KEYS},
                )
            )
        elif raw.get("device_id") and isinstance(raw.get("domain"), str) and raw.get("type"):
            # A device action: {"type": "turn_on", "domain": "light", "device_id": …}; also
            # toggling, and a remote dimming a lamp (E4.20).
            dims = raw["domain"] == "light" and raw["type"] in _DIM
            if raw["type"] in ("turn_on", "turn_off", "toggle") or dims:
                steps.append(
                    HAStep(
                        action=f"{raw['domain']}.{raw['type']}",
                        entity_ids=_ids(raw.get("entity_id")),
                        device_ids=_ids(raw.get("device_id")),
                    )
                )
            else:
                aside(f"device:{raw['domain']}")  # opening a curtain, playing music …
        elif not nested and not (_NO_EFFECT & set(raw)) and "if" not in raw:
            # A scene in its short form, events and anything else HouseMind does not do.
            aside("scene" if isinstance(raw.get("scene"), str) else "other")


def _branches(raw: dict[str, Any]) -> list[Any]:
    """The sequences inside one action: choose, if, repeat and the like."""
    found = [o.get("sequence") for o in _as_list(raw.get("choose")) if isinstance(o, dict)]
    found += [raw[key] for key in ("then", "else", "default", "sequence", "parallel") if key in raw]
    repeat = raw.get("repeat")
    if isinstance(repeat, dict):
        found.append(repeat.get("sequence"))
    return found


def _lamps_end(actions: Any) -> bool | None:
    """What a sequence leaves its lamps as (E3.52): True when the last it does with lamps is
    put them out or bring a scene back, or when it only switches them over and back; False when
    it leaves them on, None without lamps. With a choice every way through has to end so."""
    over = _switched_over(actions)
    if over:
        return _back(over)
    for raw in reversed(_as_list(actions)):
        if isinstance(raw, list):
            found = _lamps_end(raw)
        elif not isinstance(raw, dict) or raw.get("enabled") is False:
            continue
        else:
            found = _action_ends(raw)
        if found is not None:
            return found
    return None


def _action_ends(raw: dict[str, Any]) -> bool | None:
    inside = [end for end in map(_lamps_end, _branches(raw)) if end is not None]
    if inside:
        return all(inside)
    if isinstance(raw.get("scene"), str):
        return True
    domain, service = _service(raw)
    if domain == "scene":
        return True if service == "turn_on" else None  # scene.create only remembers
    if domain in ("light", "switch") and service in ("turn_on", "turn_off", "toggle"):
        return service == "turn_off"
    return None


def _service(raw: dict[str, Any]) -> tuple[str, str]:
    """The domain and service of one action, also of a device action."""
    action = raw.get("action") or raw.get("service")
    if isinstance(action, str):
        domain, _, service = action.partition(".")
        return domain, service
    return str(raw.get("domain") or ""), str(raw.get("type") or "")


def _back(over: Counter[str]) -> bool:
    """Switched over an even number of times, every lamp is as it was."""
    return all(times % 2 == 0 for times in over.values())


def _switched_over(actions: Any) -> Counter[str] | None:
    """How often a sequence switches each lamp over (E3.52): a warning that blinks. None when
    it does anything else with a lamp, or may stop or wait with a lamp not as it was."""
    found: Counter[str] = Counter()
    for raw in _as_list(actions):
        if isinstance(raw, dict) and raw.get("enabled") is False:
            continue
        # A string is a condition in its short form.
        may_stop = isinstance(raw, str) or (isinstance(raw, dict) and bool(_MAY_STOP & set(raw)))
        over = None if may_stop and not _back(found) else _action_over(raw)
        if over is None:
            return None
        found.update(over)
    return found


def _action_over(raw: Any) -> Counter[str] | None:
    if isinstance(raw, list):
        return _switched_over(raw)
    if not isinstance(raw, dict):
        return Counter()
    found: Counter[str] = Counter()
    if branches := _branches(raw):
        repeat = raw.get("repeat")
        count = repeat.get("count") if isinstance(repeat, dict) else 1
        # One way of more, or repeated until something: only back as it was is certain.
        certain = count if isinstance(count, int) and not {"choose", "if"} & set(raw) else None
        for over in map(_switched_over, branches):
            if over is None or (certain is None and not _back(over)):
                return None
            for lamp, times in over.items():
                found[lamp] += times * (1 if certain is None else certain)
        return found
    domain, service = _service(raw)
    if isinstance(raw.get("scene"), str) or domain in ("scene", "homeassistant"):
        return None
    if domain not in ("light", "switch") or service not in ("turn_on", "turn_off", "toggle"):
        return found
    places = (_mapping(raw.get("target")), _mapping(raw.get("data")), raw)
    lamps = {ref for place in places for key in _TARGET_KEYS for ref in _ids(place.get(key))}
    return Counter(lamps) if service == "toggle" and lamps else None


# -- what a switch does when it is flipped (E5.34) ------------------------------------------


@dataclass(frozen=True, slots=True)
class _Flipped:
    """One way of a switch, as the trigger that hears it names it."""

    entity: str
    side: str  # on, off
    trigger_id: str


def _sides(raw: dict[str, Any]) -> tuple[str, ...]:
    """Which ways of a switch this trigger hears: on, off, or both."""
    platform = str(raw.get("trigger") or raw.get("platform") or "")
    if platform == "device":
        return _FLIP_TYPES.get(str(raw.get("type")), ())
    domain, _, what = platform.partition(".")
    if what:
        return _FLIP_TYPES.get(what, ()) if domain in ("switch", "input_boolean") else ()
    if platform != "state" or raw.get("attribute"):
        return ()
    to = [str(v) for v in _as_list(raw.get("to")) if v is not None]
    came = [str(v) for v in _as_list(raw.get("from")) if v is not None]
    never = [str(v) for v in _as_list(raw.get("not_to")) if v is not None]
    return tuple(
        side
        for side in ("on", "off")
        if (not to or side in to) and side not in never and came != [side]
    )


def _told(condition: Any, when: _Flipped) -> bool | None:
    """Whether a condition holds for this way of the switch; None: that depends on the house."""
    if isinstance(condition, str):
        text = condition.strip()
        for told, value in ((_TOLD_BY_STATE, when.side), (_TOLD_BY_ID, when.trigger_id)):
            if value and (match := told.match(text)) is not None:
                return (value == match.group(2)) is (match.group(1) == "==")
        return None
    if not isinstance(condition, dict):
        return None
    if condition.get("enabled") is False:
        return True
    kind = condition.get("condition")
    for group in ("and", "or", "not"):
        if kind == group or (kind is None and group in condition):
            parts = _as_list(condition.get("conditions", condition.get(group)))
            inside = [_told(c, when) for c in parts]
            if group == "and":
                return _all(inside)
            some = None if None in inside and True not in inside else True in inside
            return some if group == "or" or some is None else not some
    if kind == "trigger":
        return when.trigger_id in [str(i) for i in _as_list(condition.get("id"))]
    if kind == "template":
        return _told(str(condition.get("value_template") or ""), when)
    about = _ids(condition.get("entity_id")) == (when.entity,)
    if about and when.side and not condition.get("for") and not condition.get("attribute"):
        if kind == "state":
            return when.side in [str(v) for v in _as_list(condition.get("state"))]
        if kind == "device" and condition.get("type") in ("is_on", "is_off"):
            return bool(condition["type"] == f"is_{when.side}")
    return None


def _all(told: list[bool | None]) -> bool | None:
    if False in told:
        return False
    return None if None in told else True


def _turned_over(raw: dict[str, Any]) -> list[HAStep] | None:
    """ "Is the lamp on, then off, else on": that is switching it over, however it is written."""
    ways = [
        (o.get("conditions"), o.get("sequence"))
        for o in _as_list(raw.get("choose"))
        if isinstance(o, dict)
    ]
    if "if" in raw:
        ways = [(raw["if"], raw.get("then"))]
    lamps: set[str] = set()
    does: dict[str, str] = {}
    found: list[HAStep] = []
    for conditions, sequence in [*ways, (None, raw.get("default", raw.get("else")))]:
        if sequence is None and conditions is None:
            continue
        steps: list[HAStep] = []
        other = [0]
        _walk(sequence, steps, other)
        if other[0] or len(steps) != 1 or len(steps[0].entity_ids) != 1:
            return None
        domain, _, service = steps[0].action.partition(".")
        if service not in ("turn_on", "turn_off"):
            return None
        side = "off" if service == "turn_on" else "on"  # how the lamp is before it
        if conditions is not None:
            asked = _as_list(conditions)
            if len(asked) != 1 or not isinstance(asked[0], dict):
                return None
            one = asked[0]
            says = one.get("state") if one.get("condition") == "state" else None
            if one.get("condition") == "device":
                says = str(one.get("type") or "").removeprefix("is_")
            if says != side or _ids(one.get("entity_id")) != steps[0].entity_ids:
                return None
        does[side] = domain
        lamps |= set(steps[0].entity_ids)
        found = [HAStep(f"{domain}.toggle", steps[0].entity_ids)]
    return found if set(does) == {"on", "off"} and len(lamps) == 1 else None


def _done_when(actions: Any, when: _Flipped) -> list[HAStep] | None:
    """The device actions this way of the switch leads to, or None when that depends on
    something else, or when it also does what HouseMind cannot follow."""
    found: list[HAStep] = []
    for raw in _as_list(actions):
        if isinstance(raw, dict) and raw.get("enabled") is False:
            continue
        if isinstance(raw, str) or (isinstance(raw, dict) and "condition" in raw):
            holds = _told(raw, when)
            if holds is None:
                return None
            if not holds:
                return found  # it stops here
            continue
        inside: Any = None
        if isinstance(raw, list):
            inside = raw
        elif not isinstance(raw, dict) or "repeat" in raw:
            return None
        elif "choose" in raw or "if" in raw:
            ways = [
                (o.get("conditions"), o.get("sequence"))
                for o in _as_list(raw.get("choose"))
                if isinstance(o, dict)
            ]
            if "if" in raw:
                ways = [(raw["if"], raw.get("then"))]
            inside = raw.get("default", raw.get("else"))
            for conditions, sequence in ways:
                holds = _all([_told(c, when) for c in _as_list(conditions)])
                if holds is None:
                    if (over := _turned_over(raw)) is None:
                        return None
                    inside, found = [], found + over
                    break
                if holds:
                    inside = sequence
                    break
        elif "sequence" in raw or "parallel" in raw:
            inside = raw.get("sequence", raw.get("parallel"))
        else:
            step = dict(raw)
            for key in ("action", "service"):
                if isinstance(step.get(key), str):
                    step[key] = _AS_THE_SWITCH.sub(rf"\g<1>{when.side}", step[key].strip())
            other = [0]
            one: list[HAStep] = []
            starts: list[str] = []
            _walk(step, one, other, starts)
            if other[0] or starts:
                return None
            found += one
            continue
        deeper = _done_when(inside, when)
        if deeper is None:
            return None
        found += deeper
    return found


def _may_do(actions: Any, when: _Flipped) -> list[HAStep]:
    """The device actions this trigger can lead to (B-595): not those on a way that is for
    another one, as in one automation for the whole house with a way for each room."""
    found: list[HAStep] = []
    for raw in _as_list(actions):
        if isinstance(raw, dict) and raw.get("enabled") is False:
            continue
        if isinstance(raw, str) or (isinstance(raw, dict) and {"condition", *_GROUPS} & set(raw)):
            if _told(raw, when) is False:
                return found
            continue
        inside: list[Any] = []
        if isinstance(raw, dict) and ("choose" in raw or "if" in raw):
            ways = [
                (o.get("conditions"), o.get("sequence"))
                for o in _as_list(raw.get("choose"))
                if isinstance(o, dict)
            ]
            if "if" in raw:
                ways = [(raw["if"], raw.get("then"))]
            for conditions, sequence in ways:
                holds = _all([_told(c, when) for c in _as_list(conditions)])
                if holds is not False:
                    inside.append(sequence)
                if holds:
                    break
            else:
                inside.append(raw.get("default", raw.get("else")))
        elif isinstance(raw, list):
            inside = [raw]
        elif isinstance(raw, dict) and ("sequence" in raw or "parallel" in raw):
            inside = [raw.get("sequence", raw.get("parallel"))]
        else:
            _walk(raw, found, [0])
        for way in inside:
            found += _may_do(way, when)
    return found


def _leads(raw: dict[str, Any], number: int, conditions: Any, actions: Any) -> tuple[HAStep, ...]:
    refs = _ids(raw.get("entity_id")) + _ids(_mapping(raw.get("target")).get("entity_id"))
    when = _Flipped(
        refs[0] if len(refs) == 1 else "",
        _single(raw.get("to")) or "",
        str(raw["id"]) if raw.get("id") is not None else str(number),
    )
    if any(_told(c, when) is False for c in _as_list(conditions)):
        return ()
    return tuple(_may_do(actions, when))


def flips_of(triggers: list[Any], conditions: Any, actions: Any) -> tuple[HAFlip, ...]:
    """What each way of every switch that starts this automation does (E5.34): a switch that is
    on while the lamp is on, or one that switches the lamp over whichever way it goes."""
    sides: dict[str, dict[str, list[HAStep] | None]] = {}
    for number, raw in enumerate(triggers):
        if not isinstance(raw, dict) or raw.get("enabled") is False:
            continue
        told = str(raw["id"]) if raw.get("id") is not None else str(number)
        refs = _ids(raw.get("entity_id")) + _ids(_mapping(raw.get("target")).get("entity_id"))
        for entity in refs:
            for side in _sides(raw):
                when = _Flipped(entity, side, told)
                may = _all([_told(c, when) for c in _as_list(conditions)])
                done = None if may is None else _done_when(actions, when) if may else []
                known = sides.setdefault(entity, {})
                before = known.get(side, [])
                known[side] = None if before is None or done is None else before + done

    def side_of(entity: str, side: str) -> tuple[HAStep, ...] | None:
        done = sides[entity].get(side, [])
        return None if done is None else tuple(done)

    return tuple(HAFlip(e, side_of(e, "on"), side_of(e, "off")) for e in sides)


def _longest_wait(actions: Any) -> float:
    """The longest wait in a sequence, in seconds; a wait with a template counts as a minute."""
    longest = 0.0
    for raw in _as_list(actions):
        if isinstance(raw, list):
            longest = max(longest, _longest_wait(raw))
        elif isinstance(raw, dict) and raw.get("enabled") is not False:
            if "delay" in raw:
                seconds = _duration(raw["delay"])
                longest = max(longest, 60.0 if seconds is None else seconds)
            for inside in _branches(raw):
                longest = max(longest, _longest_wait(inside))
    return longest


def _first_wait(actions: Any) -> tuple[float, bool]:
    """How long a sequence waits before the first thing it does, in seconds, and whether it does
    anything. With more ways through it, the longest; a template counts as a minute."""
    waited = 0.0
    for raw in _as_list(actions):
        if not isinstance(raw, list) and (not isinstance(raw, dict) or raw.get("enabled") is False):
            continue
        if isinstance(raw, dict) and "delay" in raw:
            seconds = _duration(raw["delay"])
            waited += 60.0 if seconds is None else seconds
            continue
        inside = [_first_wait(b) for b in ([raw] if isinstance(raw, list) else _branches(raw))]
        if inside:
            waited += max(seconds for seconds, _ in inside)
        if any(acts for _, acts in inside) or (not inside and not _NO_EFFECT & set(raw)):
            return waited, True
    return waited, False


def _started(action: str, raw: dict[str, Any]) -> list[str]:
    """The scenes and scripts an action starts: scene.turn_on, script.turn_on or a script
    called by its own name."""
    domain, _, service = action.partition(".")
    if domain not in ("scene", "script"):
        return []
    if service in ("turn_on", "toggle", "apply", "create"):
        target = _mapping(raw.get("target"))
        data = _mapping(raw.get("data"))
        found = _ids(target.get("entity_id")) + _ids(data.get("entity_id"))
        return [e for e in found + _ids(raw.get("entity_id")) if e.startswith(f"{domain}.")]
    return [action] if domain == "script" and service not in ("turn_off", "reload") else []


def parse_automation(state: State, config: dict[str, Any] | None) -> HAAutomation:
    """An automation from its state and its configuration (``automation/config``)."""
    attrs = state.attributes
    name = str(attrs.get("friendly_name") or state.entity_id)
    config_id = attrs.get("id") or (config or {}).get("id")
    if not config:
        return HAAutomation(
            state.entity_id,
            name,
            state.state == "on",
            str(config_id) if config_id else None,
            readable=False,
        )
    raw_triggers = _all_triggers(config.get("triggers", config.get("trigger")))
    actions = config.get("actions", config.get("action"))
    conditions = config.get("conditions", config.get("condition"))
    triggers = tuple(
        replace(t, leads=_leads(raw, number, conditions, actions))
        for number, raw in enumerate(raw_triggers)
        if (t := parse_trigger(raw)) is not None
    )
    steps: list[HAStep] = []
    other = [0]
    starts: list[str] = []
    besides: list[str] = []
    _walk(actions, steps, other, starts, besides)
    over = _switched_over(actions)
    within, waits = _on_the_way(actions)
    return HAAutomation(
        entity_id=state.entity_id,
        name=name,
        enabled=state.state == "on",
        config_id=str(config_id) if config_id else None,
        triggers=triggers,
        steps=tuple(steps),
        other=other[0],
        besides=tuple(besides),
        starts=tuple(dict.fromkeys(starts)),
        refs=refs_of(config),
        aims=aims_of(config),
        conditions=tuple(parse_conditions(conditions)),
        within=tuple(within),
        waits=tuple(waits),
        ends=_lamps_end(actions) is True,
        wait_s=_longest_wait(actions),
        first_wait_s=_first_wait(actions)[0],
        over_and_back=_back(over) if over else False,
        flips=flips_of(raw_triggers, conditions, actions),
    )


def parse_script(state: State, config: dict[str, Any] | None) -> HAScript:
    """A script from its state and its configuration (``script/config``), to show where it
    acts – never to run, change or delete it (E1.12)."""
    name = str(state.attributes.get("friendly_name") or state.entity_id)
    if not config:
        return HAScript(state.entity_id, name, readable=False)
    steps: list[HAStep] = []
    starts: list[str] = []
    _walk(config.get("sequence"), steps, [0], starts)
    return HAScript(
        state.entity_id,
        name,
        tuple(steps),
        tuple(dict.fromkeys(starts)),
        refs=refs_of(config),
        aims=aims_of(config),
    )


def form_values(fields: Any) -> dict[str, Any]:
    """The values in a form of Home Assistant by field name, also those in a folded section
    (half a group's settings are under "advanced")."""
    values: dict[str, Any] = {}
    for field in fields if isinstance(fields, list) else []:
        if not isinstance(field, dict):
            continue
        if isinstance(field.get("schema"), list):
            values.update(form_values(field["schema"]))
        elif "name" in field:
            shown = (field.get("description") or {}).get("suggested_value")
            values[str(field["name"])] = field.get("default", shown)
    return values


def parse_light_rhythm(entry_id: str, title: str, options: dict[str, Any]) -> HALightRhythm:
    """One group's settings (E5.20): the fields of its options, in that integration's words."""
    plain = HALightRhythm(entry_id, title)

    def number(key: str, default: float) -> float:
        found = _number(options.get(key))
        return default if found is None else found

    def clock(key: str) -> str | None:
        value = options.get(key)
        return None if value in (None, "", "None", "none") else str(value)

    return HALightRhythm(
        entry_id,
        title,
        _ids(options.get("lights")),
        number("min_brightness", plain.min_brightness),
        number("max_brightness", plain.max_brightness),
        number("min_color_temp", plain.min_kelvin),
        number("max_color_temp", plain.max_kelvin),
        number("sleep_brightness", plain.sleep_brightness),
        number("sleep_color_temp", plain.sleep_kelvin),
        number("interval", plain.interval_s),
        number("transition", plain.transition_s),
        number("initial_transition", plain.initial_transition_s),
        options.get("only_once") is True,
        clock("sunrise_time"),
        clock("min_sunrise_time"),
        clock("max_sunrise_time"),
        number("sunrise_offset", plain.sunrise_offset_s),
        clock("sunset_time"),
        clock("min_sunset_time"),
        clock("max_sunset_time"),
        number("sunset_offset", plain.sunset_offset_s),
        str(options.get("brightness_mode") or plain.brightness_mode),
        number("brightness_mode_time_dark", plain.time_dark_s),
        number("brightness_mode_time_light", plain.time_light_s),
    )


def parse_failed_run(domain: str, raw: dict[str, Any]) -> HAFailedRun | None:
    """A run from ``trace/list`` that ended in an error (E14.16): an error of its own, or a
    stop with an error. Conditions that did not pass are no error."""
    error = raw.get("error")
    if not error and raw.get("script_execution") != "error":
        return None
    item = raw.get("item_id")
    stamp = raw.get("timestamp")
    started = _when(stamp.get("start")) if isinstance(stamp, dict) else None
    if not item or started is None:
        return None
    return HAFailedRun(domain, str(item), started, str(error or "error")[:300])


def parse_config_entry(raw: dict[str, Any]) -> HAConfigEntry | None:
    """An integration from ``config_entries/get`` (B-236); one HA ignores is left out."""
    if not raw.get("entry_id") or raw.get("source") == "ignore":
        return None
    return HAConfigEntry(
        str(raw["entry_id"]),
        str(raw.get("domain") or ""),
        str(raw.get("title") or raw.get("domain") or ""),
        str(raw.get("state") or "loaded"),
        raw.get("disabled_by") is not None,
    )


def _when(value: Any) -> datetime | None:
    if isinstance(value, int | float):
        return datetime.fromtimestamp(float(value), UTC)
    if isinstance(value, str):
        try:
            return parse_time(value)
        except ValueError:
            return None
    return None


def _cause_of(entry: dict[str, Any], own_user_id: str | None) -> tuple[Source, str | None]:
    """Who did a change, from its logbook entry – as live (E11.38): HouseMind's own user,
    a person, an automation or script, else a switch or the device itself."""
    user = entry.get("context_user_id")
    if user and user == own_user_id:
        return Source.HOUSEMIND, None
    if user:
        return Source.PERSON, None
    kind = entry.get("context_event_type")
    domain = entry.get("context_domain")
    if kind in ("automation_triggered", "script_started") or domain in ("automation", "script"):
        cause = entry.get("context_entity_id")
        return Source.AUTOMATION, cause if isinstance(cause, str) else None
    return Source.PHYSICAL, None


def parse_history(raw: Any, logbook: Any, own_user_id: str | None) -> list[HistoryChange]:
    """Changes from ``history/history_during_period`` (the compressed form: ``s``, ``a``,
    ``lu``, ``lc``) with who did each from ``logbook/get_events``, oldest first (E4.14)."""
    book: dict[tuple[str, str], list[tuple[datetime, Source, str | None]]] = {}
    for entry in logbook if isinstance(logbook, list) else []:
        if not isinstance(entry, dict):
            continue
        entity_id, state, when = (
            entry.get("entity_id"),
            entry.get("state"),
            _when(entry.get("when")),
        )
        if not isinstance(entity_id, str) or not isinstance(state, str) or when is None:
            continue
        source, cause = _cause_of(entry, own_user_id)
        book.setdefault((entity_id, state), []).append((when, source, cause))
    out: list[HistoryChange] = []
    for entity_id, rows in raw.items() if isinstance(raw, dict) else []:
        attributes: dict[str, Any] = {}
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict) or not isinstance(row.get("s"), str):
                continue
            at = _when(row.get("lc", row.get("lu")))
            if at is None:
                continue
            if isinstance(row.get("a"), dict):
                attributes = dict(row["a"])
            source, cause = Source.UNKNOWN, None
            for when, who, why in book.get((entity_id, row["s"]), []):
                if abs((when - at).total_seconds()) <= 2:
                    source, cause = who, why
                    break
            out.append(HistoryChange(entity_id, row["s"], dict(attributes), at, source, cause))
    out.sort(key=lambda change: change.at)
    return out
