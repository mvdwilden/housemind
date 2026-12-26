"""Namen en indeling (E14.3): names, rooms, labels and categories in Home Assistant that could be
clearer. ``brain/naming.py`` finds them; here is what happens after an administrator's 'Doe maar',
and how it goes back.

- Nothing changes without 'Doe maar' on the page: not on Autonoom, not from a message.
- Only names, rooms, labels and categories. An id never changes, so automations and dashboards go
  on; nothing is deleted.
- An old name stays as a name to say, so "Keuken lamp 1 aan" still works.
- Every change is kept with how it was (``naming_changes``): back one by one, or all. What someone
  changed in Home Assistant since then stays as they made it.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from housemind.ai.privacy import thing_facts
from housemind.ai.service import Found
from housemind.brain import naming
from housemind.brain.filters import PARTS, part_of, parts_of
from housemind.brain.notify import Kind
from housemind.knowledge.naming import NamingWords, load_naming_words
from housemind.knowledge.words import plain
from housemind.parts import Part
from housemind.safety.gate import Layer

if TYPE_CHECKING:
    from datetime import datetime

    from housemind.ai.service import AIService
    from housemind.brain.automations import Automations
    from housemind.brain.house_knowledge import HouseKnowledge
    from housemind.brain.names import Names
    from housemind.brain.tidy import Finding
    from housemind.core.clock import Clock
    from housemind.core.model import Device, Entity, HouseModel
    from housemind.ha.adapter import HAScript, HomeAssistant
    from housemind.knowledge.labels import LabelHints
    from housemind.memory.database import Database
    from housemind.safety.gate import SafetyGate
    from housemind.world.world import World

_LOGGER = logging.getLogger(__name__)

PER_QUESTION = 20  # devices in one question to an AI; the rest the next time
TOPIC = "tidy:naming"  # the one line after installing
GONE = ("duplicate", "not_provided")  # a card of its own in Check-up already says what it is
TELLS_FROM = 3  # fewer than this is no reason for a line
# What people say the name of: there an old name keeps working.
SPOKEN = frozenset({"light", "switch", "cover", "climate", "fan", "media_player", "lock", "vacuum"})


class NamingPart(Part):
    """Namen en indeling (E14.3): what could be clearer, 'Doe maar' and 'Zet terug'."""

    if TYPE_CHECKING:  # what this part uses of HouseMind (it is mixed into HouseMind)
        activated: bool
        ai: AIService
        automations: Automations
        clock: Clock
        db: Database
        gate: SafetyGate | None
        ha: HomeAssistant
        knowledge: HouseKnowledge
        label_hints: LabelHints
        languages: Any
        model: HouseModel
        names: Names
        paths: Any
        scripts: list[HAScript]
        tidy_findings: list[Finding]
        world: World | None
        _tidy_choices: dict[str, dict[str, Any]]

        def _language(self) -> str: ...
        async def _tidy_load(self) -> None: ...
        async def _refresh_model(self) -> None: ...
        async def _notify(self) -> None: ...
        async def _read(self, kind: str, found: Found) -> None: ...
        async def _unsure(self) -> dict[str, str]: ...
        async def _new_unsure(self, keys: list[str]) -> None: ...
        async def _tidy_raise(
            self, kind: Kind, topic: str, text_key: str, params: dict[str, Any]
        ) -> None: ...
        async def setting(self, key: str) -> Any: ...

    naming_words: NamingWords
    naming_chosen: str | None  # the room in the names: keep or short; None: as the house does it
    naming_ai: dict[str, str]  # what an AI would call a thing
    _naming_lock: asyncio.Lock
    _naming_loaded: bool

    def _naming_setup(self) -> None:
        """The starting values (from ``HouseMind.__init__``)."""
        self.naming_words = load_naming_words(self.paths.knowledge)
        self.naming_chosen = None
        self.naming_ai = {}
        self._naming_lock = asyncio.Lock()
        self._naming_loaded = False

    async def naming_load(self) -> None:
        """What an administrator chose and left, and what an AI called things."""
        await self._tidy_load()
        if self._naming_loaded:
            return
        style = await self.setting("naming_style")
        self.naming_chosen = style if style in (naming.KEEP, naming.SHORT) else None
        stored = await self.db.get_setting("naming_ai", {})
        self.naming_ai = {
            str(k): str(v) for k, v in (stored.items() if isinstance(stored, dict) else []) if v
        }
        self._naming_loaded = True

    # -- what could be clearer ---------------------------------------------------------------

    def naming_house(self) -> naming.House:
        language = self._language()
        found = self.gate.state.roles if self.gate is not None else {}
        # A switch people work a lamp with is no lamp: never named after one (E5.32).
        roles = {e: r for e, r in found.items() if not self._hm.own_switch(e)}
        unsure = self.gate.state.from_ai | self.gate.state.derived if self.gate else set()
        text = self.languages.text
        return naming.House(
            model=self.model.apart(),  # it is looked through beside the core (E14.1)
            lexicon=self.names._lexicon(language),
            ordinary=self.names.ordinary,
            hints=self.label_hints,
            words=self.naming_words,
            language=language,
            person=self.names._person,
            style=self.naming_chosen,
            roles=roles,
            sure=frozenset(roles) - frozenset(unsure),
            configured=tuple(self._naming_configured()),
            names=dict(self.naming_ai),
            all_lamps=text(language, "naming.all_lamps"),
            lamps=text(language, "naming.lamps"),
        )

    async def naming_look(self, house: naming.House | None = None) -> list[naming.Proposal]:
        """Everything that could be clearer and that nobody left as it is. What is broken does
        not need a better name: that has its own card in Check-up. Beside the core, in a thread:
        in a big house this takes a while, and a lamp never waits for it (E14.1, audit P2-40)."""
        found = await asyncio.to_thread(naming.find, house or self.naming_house())
        gone = {
            target
            for f in self.tidy_findings
            if f.kind.removesuffix("_group") in GONE
            for target in (f.target, *f.follows)
        }
        return [
            p
            for p in found
            if p.key not in self._tidy_choices and not {p.target, p.entity_id} & gone
        ]

    def _naming_configured(self) -> list[naming.Configured]:
        """The automations, scripts and scenes: what they are about and what they aim at."""
        roles = self.gate.state.roles if self.gate is not None else {}
        out: list[naming.Configured] = []
        for reading in self.automations.readings.values():
            auto = reading.automation
            out.append(
                naming.Configured(
                    auto.entity_id,
                    "automation",
                    auto.name,
                    tuple(parts_of(self.model, roles, auto.steps)),
                    auto.aims,
                    self._naming_said_part(auto.entity_id),
                )
            )
        for script in self.scripts:
            parts = tuple(parts_of(self.model, roles, script.steps))
            out.append(
                naming.Configured(
                    script.entity_id,
                    "script",
                    script.name,
                    parts,
                    script.aims,
                    self._naming_said_part(script.entity_id),
                )
            )
        for entity_id, state in self.world.states.items() if self.world is not None else ():
            members = state.attributes.get("entity_id") if entity_id.startswith("scene.") else None
            if not isinstance(members, list):
                continue
            name = str(state.attributes.get("friendly_name") or entity_id)
            out.append(
                naming.Configured(entity_id, "scene", name, self._naming_scene_parts(members))
            )
        return sorted(out, key=lambda c: c.entity_id)

    def _naming_scene_parts(self, members: list[Any]) -> tuple[str, ...]:
        roles = self.gate.state.roles if self.gate is not None else {}
        found = {part_of(m, roles) for m in members if isinstance(m, str)}
        return tuple(p for p in PARTS if p in found)

    def _naming_said_part(self, entity_id: str) -> str | None:
        """What an AI said an automation is about, when the rules could not tell (E12.13)."""
        finding = self.knowledge.findings.get(("automation", entity_id, "summary"))
        part = finding.value.get("part") if finding is not None else None
        return str(part) if part and part != "other" else None

    # -- what an AI may say -----------------------------------------------------------------------

    async def _read_names(self) -> None:
        """Technical names HouseMind has no word for ("TDX-3400"): an AI says in plain words
        what the device is. It gets kind, make and type; never a name a person gave, and no
        camera, lock or alarm. Only to propose, unticked."""
        if self.ai.status() != "on":
            return
        await self.naming_load()
        house = self.naming_house()
        unsure = await self._unsure()
        todo = [
            thing
            for thing in await asyncio.to_thread(naming.for_an_ai, house, set(self._tidy_choices))
            if f"naming:{thing.target}" not in unsure
        ][:PER_QUESTION]
        facts = {t.target: thing_facts(self.model, self.ai.labels, t.main) for t in todo}
        found = await self.ai.suggest_names(facts, self._language()) if facts else Found()
        not_sure: list[str] = []
        for thing in todo:
            answer = found.answers.get(thing.target)
            if answer is None:
                continue
            name = naming.said_by_ai(house, thing, str(answer["name"]))
            if name is None:
                not_sure.append(f"naming:{thing.target}")
            else:
                self.naming_ai[thing.target] = name
        await self._new_unsure(not_sure)
        if found.answers:
            there = self.model.devices.keys() | self.model.entities.keys()
            self.naming_ai = {k: v for k, v in sorted(self.naming_ai.items()) if k in there}
            await self.db.set_setting("naming_ai", self.naming_ai)
        await self._read("names", found)

    # -- one line, once ---------------------------------------------------------------------------

    async def _naming_tell(self, day: str, quiet: bool) -> set[str]:
        """After installing, one line for the administrators: what could be clearer (E14.3). Never
        again, and not on a day Check-up already said something."""
        told = await self.db.get_setting("naming_told")
        if told is not None:
            return {TOPIC} if told == day else set()  # it stands until the end of that day
        if (
            quiet or not self.activated
        ):  # not before it is set up: then nobody hears a thing (E13.4)
            return set()
        await self.naming_load()
        found = await self.naming_look()
        if len(found) < TELLS_FROM:
            return set()
        await self._tidy_raise(Kind.INFO, TOPIC, "notify.tidy.naming", {"count": len(found)})
        await self.db.set_setting("naming_told", day)
        return {TOPIC}

    # -- 'Doe maar' -----------------------------------------------------------------------------

    async def naming_do(self, wanted: list[dict[str, Any]], user_id: str) -> dict[str, int]:
        """'Doe maar' (E14.3): the proposals an administrator ticked, one by one through the
        gate. A name or a room may be their own choice. What is no longer there is left out; the
        rest is all done, however long the list is (audit P3-27)."""
        async with self._naming_lock:
            await self.naming_load()
            there = {p.key: p for p in await self.naming_look()}
            at = self.clock.now()
            made: dict[str, str] = {}
            done = failed = 0
            for item in wanted:
                proposal = there.pop(str(item.get("key") or ""), None)  # each thing once
                if proposal is None:
                    continue
                to = self._naming_value(proposal, item.get("value"))
                word = self.naming_word(proposal, to)
                if to and to.startswith(naming.NEW) and proposal.kind in ("label", "category"):
                    to = await self._naming_made(proposal, to, made)
                if to and await self._naming_change(proposal, to, word, user_id, at):
                    done += 1
                else:
                    failed += 1
            if done:
                await self._refresh_model()  # HouseMind reads the new names and rooms at once
                await self._notify()
        return {"done": done, "failed": failed}

    def _naming_value(self, proposal: naming.Proposal, value: Any) -> str:
        """What it becomes: the proposal, or what the administrator made of it."""
        if proposal.kind == "name":
            name = " ".join(str(value or proposal.to).split())[: naming.LONGEST].strip()
            return name if name.isprintable() else ""
        if proposal.kind == "room":
            area_id = str(value or proposal.to)
            return area_id if area_id in self.model.areas else ""
        return proposal.to

    async def _naming_made(self, proposal: naming.Proposal, to: str, made: dict[str, str]) -> str:
        """The id of a new label or category: made once, and not when its name is there."""
        group = to.removeprefix(naming.NEW)
        scope = proposal.target.split(".", 1)[0] if proposal.kind == "category" else ""
        key = f"{scope}:{group}"
        if key in made:
            return made[key]
        name = self.languages.text(self._language(), f"naming.group.{group}")
        icon = self.naming_words.groups[group].icon if group in self.naming_words.groups else None
        found: str | None
        if scope:
            found = next(
                (
                    c.id
                    for c in self.model.categories.values()
                    if c.scope == scope and plain(c.name) == plain(name)
                ),
                None,
            ) or await self.ha.new_category(scope, name, icon)
        else:
            found = next(
                (x.id for x in self.model.labels.values() if plain(x.name) == plain(name)), None
            ) or await self.ha.new_label(name, icon)
        if found:
            made[key] = found
        return found or ""

    async def _naming_change(
        self, proposal: naming.Proposal, to: str, word: str, user_id: str, at: datetime
    ) -> bool:
        """One change, and how it was. The first step is what was asked; the steps after it keep
        the rest in line: a part that bears the old name, and the old name to say."""
        was = self.naming_now(proposal)
        spoken = self._naming_spoken(proposal)
        steps: list[dict[str, Any]] = []
        for step in self._naming_steps(proposal, to):
            if await self._naming_write(step, step["after"], Layer.PERSON_ANSWER, user_id):
                steps.append(step)
            elif not steps:
                return False
        if proposal.kind == "name":
            steps += await self._naming_keep_spoken(spoken, user_id)
        await self.db.execute(
            "INSERT INTO naming_changes(at, user_id, kind, target, name, was, became, steps, "
            "status) VALUES(?,?,?,?,?,?,?,?,'done')",
            (
                at.isoformat(),
                user_id,
                proposal.kind,
                proposal.target,
                proposal.name,
                was,
                word,
                json.dumps(steps),
            ),
        )
        return True

    def naming_now(self, proposal: naming.Proposal) -> str:
        """How it is now, in words: its name, its room or its labels."""
        if proposal.kind == "name":
            return proposal.name
        if proposal.kind == "room":
            area = self.model.areas.get(proposal.area_id or "")
            return area.name if area is not None else ""
        entity = self.model.entities.get(proposal.entity_id)
        device = self.model.devices.get(entity.device_id or "") if entity else None
        if proposal.kind == "label":
            ids = [*(entity.labels if entity else ()), *(device.labels if device else ())]
            return ", ".join(
                dict.fromkeys(self.model.labels[i].name for i in ids if i in self.model.labels)
            )
        return ""

    def naming_word(self, proposal: naming.Proposal, to: str) -> str:
        """What it becomes, in words."""
        if to.startswith(naming.NEW) and proposal.kind in ("label", "category"):
            group = to.removeprefix(naming.NEW)
            return str(self.languages.text(self._language(), f"naming.group.{group}"))
        held: dict[str, dict[str, Any]] = {
            "room": self.model.areas,
            "label": self.model.labels,
            "category": self.model.categories,
        }
        found = held.get(proposal.kind, {}).get(to)
        return str(found.name) if found is not None else to

    def _naming_steps(self, proposal: naming.Proposal, to: str) -> list[dict[str, Any]]:
        on, target = proposal.on, proposal.target
        first: dict[str, Any] = {"on": on, "target": target, "before": None, "after": to}
        if proposal.kind == "label":
            return [{**first, "field": "labels"}]
        if proposal.kind == "category":
            return [{**first, "field": "categories"}]
        holder: Device | Entity | None = (
            self.model.devices.get(target) if on == "device" else self.model.entities.get(target)
        )
        if holder is None:
            return []
        if proposal.kind == "room":
            return [{**first, "field": "area_id", "before": holder.area_id}]
        before = holder.name if holder.named_by_person else None
        steps = [{**first, "field": "name", "before": before}]
        if on == "device":
            steps += self._naming_parts(target, holder.name, to)
        return steps

    def _naming_parts(self, device_id: str, old: str, new: str) -> list[dict[str, Any]]:
        """The parts of a device that bear its old name themselves ("Keuken lamp vermogen"):
        Home Assistant does not change those along."""
        out: list[dict[str, Any]] = []
        for entity in self.model.on_device(device_id):
            if entity.disabled or (entity.follows_device and not entity.named_by_person):
                continue
            name = entity.name
            if not entity.unique_id or not name.casefold().startswith(old.casefold()):
                continue
            rest = name[len(old) :]
            if rest and rest[0].isalnum():
                continue  # "Lamp" in "Lampen": another word
            out.append(
                {
                    "on": "entity",
                    "target": entity.entity_id,
                    "field": "name",
                    "before": name if entity.named_by_person else None,
                    "after": f"{new}{rest}",
                }
            )
        return out

    def _naming_spoken(self, proposal: naming.Proposal) -> dict[str, str]:
        """The names people may say now for what gets a new one; not one that something else
        has too."""
        if proposal.kind != "name" or self.world is None:
            return {}
        said: dict[str, str] = {}
        for entity_id, state in self.world.states.items():
            if entity_id.split(".", 1)[0] in SPOKEN:
                said[entity_id] = str(state.attributes.get("friendly_name") or "")
        mine = (
            self.model.on_device(proposal.target)
            if proposal.on == "device"
            else [e for e in (self.model.entities.get(proposal.target),) if e is not None]
        )
        counts: dict[str, int] = {}
        for name in said.values():
            counts[plain(name)] = counts.get(plain(name), 0) + 1
        return {
            e.entity_id: said[e.entity_id]
            for e in mine
            if said.get(e.entity_id)
            and not (e.hidden or e.disabled or e.entity_category)
            and counts[plain(said[e.entity_id])] == 1
        }

    async def _naming_keep_spoken(
        self, spoken: dict[str, str], user_id: str
    ) -> list[dict[str, Any]]:
        """The old name stays a name to say, so what people are used to saying still works."""
        steps: list[dict[str, Any]] = []
        for entity_id, name in spoken.items():
            step = {"on": "entity", "target": entity_id, "field": "aliases", "after": name}
            if await self._naming_write(step, name, Layer.PERSON_ANSWER, user_id):
                steps.append(step)
        return steps

    async def _naming_write(
        self, step: dict[str, Any], value: Any, layer: Layer, user_id: str | None
    ) -> bool:
        """One field of one thing, through the gate. Labels and names to say are added to what
        is there – or, going back, taken away from it."""
        assert self.gate is not None
        kind, target, field = str(step["on"]), str(step["target"]), str(step["field"])
        back = layer is Layer.RESTORE
        change: Any = value
        if field == "labels":
            holder = self._naming_holder(kind, target)
            labels = [x for x in (holder.labels if holder else ()) if x != step["after"]]
            change = labels if back else [*labels, value]
        elif field == "categories":
            change = {target.split(".", 1)[0]: None if back else value}
        elif field == "aliases":
            names = await self.ha.spoken_names(target)
            if names is None or (not back and value in names):
                return False
            others = [x for x in names if x != step["after"]]
            change = others if back else [*others, value]
        decision = await self.gate.submit_naming(
            kind, target, {field: change}, layer, self.clock.now(), user_id
        )
        if decision.executed and field == "labels":  # a second label for the same thing
            holder = self._naming_holder(kind, target)
            if holder is not None:
                held: dict[str, Any] = (
                    self.model.devices if kind == "device" else (self.model.entities)
                )
                held[target] = replace(holder, labels=tuple(change))
        return bool(decision.executed)

    def _naming_holder(self, kind: str, target: str) -> Device | Entity | None:
        if kind == "device":
            return self.model.devices.get(target)
        return self.model.entities.get(target)

    # -- 'Zet terug' ----------------------------------------------------------------------------

    async def naming_done(self) -> list[dict[str, Any]]:
        """What HouseMind changed and what can still go back, the newest first."""
        rows = await self.db.fetchall(
            "SELECT id, at, kind, name, was, became FROM naming_changes WHERE status = 'done' "
            "ORDER BY id DESC"
        )
        return [dict(row) for row in rows]

    async def naming_back(self, user_id: str | None, change: int | None = None) -> dict[str, int]:
        """'Zet terug', one or all: as it was before 'Doe maar'. What someone changed in Home
        Assistant since then stays as they made it ('De mens wint')."""
        async with self._naming_lock:
            await self._refresh_model()  # what it is now, also what was changed a moment ago
            rows = await self.db.fetchall(
                "SELECT id, steps FROM naming_changes WHERE status = 'done' ORDER BY id DESC"
            )
            at = self.clock.now().isoformat()
            result = {"back": 0, "kept": 0, "failed": 0}
            for row in rows:
                if change is not None and int(row["id"]) != change:
                    continue
                status = await self._naming_undo(json.loads(row["steps"]), user_id)
                result[status] += 1
                if status != "failed":
                    await self.db.execute(
                        "UPDATE naming_changes SET status = ?, back_at = ?, back_by = ? "
                        "WHERE id = ?",
                        (status, at, user_id, row["id"]),
                    )
            if result["back"]:
                await self._refresh_model()
                await self._notify()
        return result

    async def _naming_undo(self, steps: list[dict[str, Any]], user_id: str | None) -> str:
        """back, kept (someone changed it, or it is gone) or failed."""
        if not steps or not self._naming_as_left(steps[0]):
            return "kept"  # theirs now, and so is what goes with it
        for step in steps:  # what it was about first; the rest follows it
            ok = not self._naming_as_left(step) or await self._naming_write(
                step, step.get("before"), Layer.RESTORE, user_id
            )
            if not ok and step is steps[0]:
                return "failed"
        return "back"

    def _naming_as_left(self, step: dict[str, Any]) -> bool:
        """Still as HouseMind left it, so it may go back."""
        holder = self._naming_holder(str(step["on"]), str(step["target"]))
        if holder is None:
            return False
        field, after = step["field"], step["after"]
        if field == "labels":
            return after in holder.labels
        if field == "categories":
            scope = str(step["target"]).split(".", 1)[0]
            return bool(getattr(holder, "categories", {}).get(scope) == after)
        if field == "aliases":
            return True  # only the name HouseMind added goes
        return bool(getattr(holder, field) == after)

    async def naming_style(self, style: str) -> bool:
        """'Kamer in de naam: laten staan / weghalen'."""
        if style not in (naming.KEEP, naming.SHORT):
            return False
        await self.naming_load()
        self.naming_chosen = style
        await self.db.set_setting("naming_style", style)
        return True
