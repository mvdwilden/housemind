"""The Orb as a housemate (E10.43–E10.48, design 144, B-535): one road for every sentence.

Whatever is said or typed to Vesta – in the app, on the wall tablet or through Assist – goes the
same three steps:

1. **Understand** (``understand``): one intention – a question, a command, a why, something
   about HouseMind itself – with what it is about and what to do. Nothing is guessed: what is
   not sure is asked back once, with buttons, or an AI understands it when one is on.
2. **The house**: a question gets its answer from what HouseMind knows; a command goes through
   the gate as the person's own hand (``act``), and what was big waits for a yes.
3. **Say** (``say``): the answer first, short, in plain names, with what Home Assistant reported.

The AI never decides and never switches: it understands and words; HouseMind checks and does.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from housemind.brain.names import sentence_case
from housemind.brain.orb.act import Hands, Result, Step
from housemind.brain.orb.say import Words
from housemind.brain.orb.understand import Intent, Understanding
from housemind.brain.talk import apart, kind_words, name_in, normalise

if TYPE_CHECKING:
    from housemind.brain.conversation import Conversation

UNDO_FOR = timedelta(minutes=10)  # "zet terug" after a command (E10.44)
FOLLOW_FOR = timedelta(minutes=5)  # "en in de keuken ook" (E12.19)
WHICH_ROOMS = 4  # rooms she offers as buttons when it is not clear which one is meant


@dataclass(slots=True)
class Pending:
    """A big command that waits for a yes (E10.44)."""

    steps: list[Step]
    user_id: str | None
    channel: str
    at: datetime


@dataclass(slots=True)
class Memory:
    """What the conversation is about, for what comes next: the last command or the one that
    still needs a room, and what it did – for "zet terug"."""

    intent: Intent | None = None
    at: datetime | None = None
    waiting: bool = False  # it still needs a room
    done: list[int] = field(default_factory=list)
    done_at: datetime | None = None


def _goes_on(
    first: tuple[str | None, float | None, str | None],
    then: tuple[str | None, float | None, str | None],
) -> bool:
    """ "Dim de keuken en de hal naar 30%": the value belongs to the action before it."""
    dims = first[0] in ("dimmer", "brighter", "open", "close") and then[2] != "°"
    warms = first[0] in ("warmer", "colder") and then[2] != "%"
    return first[1] is None and then[0] == "set" and (dims or warms)


class Orb:
    def __init__(self, hm: Any) -> None:
        self.hm = hm
        self.hands = Hands(hm)
        self.words = Words(hm)
        self.pending: dict[str, Pending] = {}

    @property
    def understanding(self) -> Understanding:
        """Always with the language files as they are now (they are loaded at the start)."""
        return Understanding(self.hm.languages)

    # -- understanding with the house ------------------------------------------------------

    def read(self, text: str, lang: str) -> Intent:
        """The sentence's build, with the rooms, floors and devices of this house."""
        hm = self.hm
        text = self.apart(text, lang)
        intent = self.understanding.read(text, lang)
        t = normalise(text)
        knowing = hm.knowing
        intent.areas = knowing.areas(t, lang, loose=intent.kind != "do")
        down, up = self.understanding.floor_words(text, lang, intent.phrase)
        if (down or up) and not intent.areas:
            for floor in hm.model.floors.values():
                level = floor.level if floor.level is not None else 0
                if (down and level <= 0) or (up and level >= 1):
                    intent.floors.append(floor.id)
        intent.kinds = self.understanding.kinds(text, lang)
        if not intent.kinds:
            device = knowing._device(t, lang)
            if device is not None and not self._elsewhere(device, intent, t):
                intent.entities = [device]
            elif self.understanding.warmth(text, lang):  # "zet de temperatuur omlaag"
                intent.kinds = ["room_climate"]
        if intent.kinds == ["room_climate"] and intent.value is not None and intent.unit is None:
            intent.unit = "°"  # "de verwarming op 18"
        rest = self._without_names(text.lower(), intent, lang)
        intent.held = self.understanding.held(rest, lang)
        if intent.held is None and intent.kind == "do":
            intent.held = self.understanding.loose_number(rest, lang)
        if not intent.target:
            intent.unknown = self.understanding.unknown(rest, lang)
            if intent.unknown is not None and intent.kind == "do":
                self._the_only_lamp(intent, lang)
        return intent

    def _the_only_lamp(self, intent: Intent, lang: str) -> None:
        """ "De plafondlamp in de keuken", "de keukentafellamp": nothing here is called that. With
        one lamp in that room it is clear which one is meant; with more she says that she does not
        know it (E10.43)."""
        word = str(intent.unknown)
        lamps = tuple(w for w in self.understanding.words(lang, "orb.kinds.lamp") if len(w) > 3)
        if " " in word or not word.endswith(lamps):
            return
        intent.areas = intent.areas or self.hm.knowing.areas(word, lang, loose=True)
        if intent.areas and len(self.hands.devices(replace(intent, kinds=["lamp"]))) == 1:
            intent.kinds, intent.unknown = ["lamp"], None

    def two_things(self, text: str, lang: str) -> bool:
        """ "Doe de keukenlamp uit en de hallamp aan": two commands in one sentence, each about
        something of its own. Before, both lamps did what one of them had to (E10.43)."""
        said: list[tuple[tuple[str | None, float | None, str | None], set[str]]] = []
        for clause in self.understanding.clauses(self.apart(text, lang), lang):
            wants = self.understanding.says(clause, lang)
            if wants is None:
                continue
            one = self.read(clause, lang)
            about = {*one.areas, *one.floors, *one.kinds, *one.entities}
            said.append((wants, about))
        first, *more = said or [((None, None, None), set())]
        return any(
            wants != first[0] and about and not about <= first[1] and not _goes_on(first[0], wants)
            for wants, about in more
        )

    def apart(self, text: str, lang: str) -> str:
        """ "Keukenlamp" as "keuken lamp", when no device is called that (E10.43)."""
        hm = self.hm
        t = normalise(text)
        rooms = [n for a in hm.model.areas.values() for n in hm.knowing.room_names(a)]
        if hm.names is not None:
            rooms += [hm.names.room(a, lang) for a in hm.model.areas]
        named = (normalise(e.name) for e in hm.knowing._candidates() if e.name)
        keep = {w for name in named if name_in(t, name) for w in re.findall(r"[\w'’-]+", name)}
        return apart(text, rooms, kind_words(hm.languages, lang), keep)

    def _elsewhere(self, entity_id: str, intent: Intent, t: str) -> bool:
        """ "De deur in de woonkamer", and the only door she knows is in the hall: not that one,
        unless it was called by its full name."""
        if intent.kind != "do" or not intent.areas:
            return False
        area = self.hands.area_of(entity_id)
        name = normalise(self.hm.model.entities[entity_id].name or "")
        return area is not None and area not in intent.areas and not name_in(t, name)

    def _without_names(self, text: str, intent: Intent, lang: str) -> str:
        """The sentence without the names of the rooms and devices found in it: "Morgenkamer",
        "Lamp 2" and "Als het regent" say nothing about when or not."""
        hm = self.hm
        names: list[str] = []
        for area_id in intent.areas:
            area = hm.model.areas[area_id]
            room = hm.names.room(area_id, lang)
            names += [area.name, *area.aliases, room, *re.findall(r"[\w'’-]+", room)]
        for floor_id in intent.floors:
            names.append(hm.model.floors[floor_id].name)
        for entity_id in intent.entities:
            names.append(hm.model.entities[entity_id].name or "")
            thing = hm.names.thing(entity_id, lang)
            if thing is not None:
                names += re.findall(r"[\w'’-]+", f"{thing.noun} {thing.place} {thing.side}")
        held = set(self.understanding.words(lang, "orb.words.hold"))
        small = "|".join(map(re.escape, self.understanding.words(lang, "orb.words.small")))
        for name in sorted({n.lower() for n in names if n}, key=len, reverse=True):
            # A room called "Morgen" is meant in "in Morgen", not in "doe het morgen".
            after = rf"(?<!\w)(?:{small})\s+" if name in held else r"(?<!\w)"
            text = re.sub(rf"{after}{re.escape(name)}(?!\w)", " \0 ", text)
        return text.replace("\0", " ")

    def _memory(self, conversation: Conversation | None) -> Memory | None:
        if conversation is None:
            return None
        memory = conversation.memory if isinstance(conversation.memory, Memory) else None
        if memory is None:
            memory = Memory()
            conversation.memory = memory
        return memory

    def _follow(self, intent: Intent, memory: Memory | None, now: datetime) -> Intent:
        """ "En in de keuken ook", "iets lichter", or the room she asked for: the command so far,
        completed with what is said now."""
        if memory is None or memory.intent is None or memory.at is None:
            return intent
        if now - memory.at > FOLLOW_FOR:
            return intent
        before = memory.intent
        if memory.waiting and intent.place and not intent.target and intent.action is None:
            return replace(
                before, areas=intent.areas, floors=intent.floors, everywhere=intent.everywhere
            )
        too = intent.place and intent.kinds == before.kinds and not intent.entities
        if too and intent.kind != "ask" and intent.action is None and intent.value is None:
            intent = replace(intent, kinds=[])  # "en de hallamp ook", after another lamp
        if intent.kind != "ask" and not intent.target and (intent.place or intent.action):
            # "Iets feller" after "op 40%" is a step brighter, not 40% brighter.
            new = intent if intent.action or intent.value is not None else before
            return replace(
                before,
                kind="do",
                action=new.action,
                value=new.value,
                unit=new.unit,
                way=new.way,
                relative=new.relative,
                areas=intent.areas or before.areas,
                floors=intent.floors or before.floors,
                everywhere=intent.everywhere or (before.everywhere and not intent.place),
            )
        return intent

    # -- the one road ----------------------------------------------------------------------

    async def answer(
        self,
        text: str,
        lang: str,
        level: int,
        user_id: str | None,
        channel: str = "app",
        conversation: Conversation | None = None,
        on_partial: Any = None,
        sure: bool = False,
        here: str | None = None,
    ) -> dict[str, Any] | None:
        hm = self.hm
        t = hm.languages.text
        now = hm.clock.now()
        memory = self._memory(conversation)
        # Setting a step and a house rule: read back, then yes or no (E4.25, E4.30).
        from housemind.brain import stepwish

        wish = stepwish.find(hm, text, lang)
        if wish is not None:
            if not wish["found"]:
                return {"text": t(lang, "talk.step.not_found")}
            said = t(lang, "talk.step.confirm", what=wish["what"], step=wish["stepName"])
            return {"text": said, "confirm_step": wish}
        from housemind.brain.talk import intent as said_intent

        found = said_intent(text, lang, hm.languages)
        if found == "rule":
            result = await hm.understand_rule_text(text, lang)
            if not result["ok"]:
                return {"text": result["message"]}
            reply = t(lang, "talk.rule_confirm", rule=result["read_back"].rstrip("."))
            reply += hm.rules.clash(result["conflicts"], lang, hm.languages, hm.model)
            return {"text": reply, "confirm_rule": result}
        # "Zet dat terug": what she did in this conversation after your yes (E12.19).
        topic = conversation.topic if conversation is not None else None
        if found == "undo" and topic is not None and topic.decision is not None:
            result = await hm.undo(topic.decision, user_id)
            topic.decision = None
            return {"text": t(lang, "talk.undone" if result["ok"] else "talk.cannot_undo")}
        # "Zet terug", "nee, toch niet": what she just did in this conversation (E10.44).
        if found == "undo" and memory is not None and memory.done and memory.done_at is not None:
            if now - memory.done_at <= UNDO_FOR:
                ok = all([(await hm.undo(i, user_id))["ok"] for i in memory.done])
                memory.done, memory.done_at = [], None
                return {"text": t(lang, "talk.undone" if ok else "talk.cannot_undo")}
        plain = self.apart(text, lang)
        why = self.understanding.why(plain, lang)
        said = self.read(plain, lang)
        intent = self._follow(said, memory, now)
        if intent is not said:  # "en niet in de keuken": the command of before, but not as such
            intent = replace(intent, held=said.held, unknown=said.unknown)
        named = intent.target or intent.place
        # A why about something in the house; "Waarom werkt mijn microfoon niet?" is about the
        # app, and goes on to the manual or the AI (QA 2, M-14).
        if why == "why_not" and named:
            return {"text": hm._why_not_said(plain, lang)}
        if why == "why" and (named or len(normalise(text).split()) <= 4):
            return {"text": self._why(intent, lang, level)}
        two = intent.kind == "do" and self.two_things(plain, lang)
        if two and hm.ai.status() != "on":  # an AI understands both; without one, one by one
            return {"text": self.words.fact(lang, "orb_two", user_id, example=self._example(lang))}
        if intent.kind == "do" and (intent.target or intent.place) and not two:
            done = await self._do(intent, lang, user_id, channel, here, memory, now)
            if done is not None:
                return done
        if (
            intent.kind == "ask"
            and intent.target
            and intent.action in ("on", "off", "open", "close")
        ):
            asked = self._which_now(intent, plain, lang, user_id)
            if asked is not None:
                return {"text": asked}
        known = await self._self(found, plain, lang, level, user_id, channel)
        if known is not None:
            return known
        if sure:
            return None
        return await self._beyond(
            text, lang, level, user_id, channel, conversation, on_partial, intent.kind == "do"
        )

    # -- commands --------------------------------------------------------------------------

    async def _do(
        self,
        intent: Intent,
        lang: str,
        user_id: str | None,
        channel: str,
        here: str | None,
        memory: Memory | None,
        now: datetime,
    ) -> dict[str, Any] | None:
        hm, words = self.hm, self.words
        if intent.action is None and intent.value is None:
            return None  # "Pauzeer de verlichting": nothing to switch, something else
        if intent.held is not None or intent.unknown is not None:
            # Never guessed (E10.43): the AI understands it, or she says what she did not.
            if hm.ai.status() == "on":
                return None
            doors = self.understanding.words(lang, "orb.words.doors")
            if intent.held is None and intent.action == "open" and intent.unknown in doors:
                why = t_(hm, lang, "orb.never.door")
                return {"text": words.fact(lang, "orb_never", user_id, why=why)}
            topic = "orb_held" if intent.held is not None else "orb_unknown"
            word, example = intent.held or intent.unknown, self._example(lang)
            return {"text": words.fact(lang, topic, user_id, word=word, example=example)}
        if not intent.target:
            # A place and an action only: on, off, lighter for the lamps; open and closed for
            # the covers; warmer and a temperature for the heating.
            if intent.action in ("warmer", "colder") or intent.unit == "°":
                intent.kinds = ["room_climate"]
            elif intent.action in ("open", "close", "stop") and intent.unit is None:
                intent.kinds = ["cover"]
            else:
                intent.kinds = ["lamp"]
        if intent.action is None:
            return {
                "text": words.fact(lang, "orb_not_understood", user_id, example=self._example(lang))
            }
        if intent.kinds and not intent.place and here is not None:
            intent.areas = [here]  # a wall tablet or a voice satellite: the room it is in
        if intent.kinds and not intent.place:
            rooms = self.hands.rooms_with(intent)
            if len(rooms) > 1 and hm.ai.status() == "on":
                return None  # not sure which room: the AI understands it (E10.48)
            if len(rooms) > 1:
                if memory is not None:
                    memory.intent, memory.at, memory.waiting = intent, now, True
                names = [hm.names.room(a, lang) for a in rooms[:WHICH_ROOMS]]
                choices = [sentence_case(n) for n in names] + [t_(hm, lang, "orb.everywhere")]
                return {"text": words.fact(lang, "orb_which_room", user_id), "choices": choices}
        devices = self.hands.devices(intent)
        if not devices and (unsure := self.hands.perhaps_doors(intent)):
            from housemind.brain.orb.act import Result

            first = self.hands.step(unsure[0], intent)
            if first is not None:
                left = Result(refused=[(first, "maybe_a_door")])
                return {"text": words.result(left, lang, user_id)}
        if not devices:
            return {"text": self._not_found(intent, lang, user_id)}
        steps: list[Step] = []
        cannot: list[str] = []
        for device in devices:
            one = self.hands.step(device, intent)
            if one is None or self.hands.cannot(one, user_id):
                cannot.append(device)
            else:
                steps.append(one)
        never = [s for s in steps if self.hands.never(s, user_id)]
        if never:
            # A door, a lock, a garage, the alarm off: never, also when asked (E9, E10.44).
            from housemind.brain.orb.act import Result

            refused = Result(refused=[(s, self.hands.why_not(s, user_id)) for s in never])
            return {"text": words.result(refused, lang, user_id)}
        shut = [
            s.entity_id for s in steps if not self.hands.exposed(hm.model.entities[s.entity_id])
        ]
        steps = [s for s in steps if s.entity_id not in shut]
        if not steps and shut:
            thing, _, _ = words.names(shut, lang)
            return {"text": words.fact(lang, "orb_not_exposed", user_id, thing=thing)}
        if not steps:
            thing, _, _ = words.names(cannot, lang)
            return {"text": words.fact(lang, "orb_cannot", user_id, thing=thing)}
        if memory is not None:
            memory.intent, memory.at, memory.waiting = intent, now, False
        if self.hands.needs_yes(intent, steps):
            token = secrets.token_urlsafe(8)
            self.pending[token] = Pending(steps, user_id, channel, now)
            todo = [s for s in steps if not s.already]
            doing = self._doing(todo, lang)
            said = words.fact(lang, "orb_confirm", user_id, doing=doing, count=len(todo))
            return {"text": said, "confirm_do": token}
        return await self._run(steps, lang, user_id, channel, memory)

    async def confirmed(self, token: str, yes: bool, lang: str) -> str | None:
        """Her yes or no to a big command (E10.44): then it is done, or nothing."""
        pending = self.pending.pop(token, None)
        if pending is None:
            return None
        if not yes or self.hm.clock.now() - pending.at > timedelta(minutes=3):
            return self.words.fact(lang, "answer_no", pending.user_id) or None
        done = await self._run(pending.steps, lang, pending.user_id, pending.channel, None)
        return str(done["text"])

    async def _run(
        self,
        steps: list[Step],
        lang: str,
        user_id: str | None,
        channel: str,
        memory: Memory | None,
    ) -> dict[str, Any]:
        result: Result = await self.hands.run(steps, user_id, channel)
        if memory is not None and result.decisions:
            memory.done, memory.done_at = list(result.decisions), self.hm.clock.now()
        return {"text": self.words.result(result, lang, user_id), "done": len(result.done)}

    def _doing(self, steps: list[Step], lang: str) -> str:
        """What she will do, as in a question: "de lampen in het hele huis uitdoen"."""
        hm = self.hm
        first = steps[0]
        key = first.action.replace(".", "_")
        said, _, _ = self.words.names([s.entity_id for s in steps], lang)
        if value := self.words.value(first, lang):  # "op 18 °C zetten", "op 40% zetten"
            return str(hm.languages.text(lang, "ask.number_set_value", device=said, value=value))
        text = hm.languages.text(lang, f"ask.{key}", device=said)
        if text == f"ask.{key}":
            text = hm.languages.text(lang, "ask.other", device=said)
        return str(text)

    def _not_found(self, intent: Intent, lang: str, user_id: str | None) -> str:
        hm = self.hm
        kind = intent.kinds[0] if intent.kinds else "lamp"
        what = hm.languages.text(lang, f"orb.kind_name.{kind}")
        where = ""
        if intent.areas:
            where = hm.names.where(intent.areas[0], lang) or hm.names.room(intent.areas[0], lang)
        return self.words.fact(lang, "orb_not_found", user_id, kind=what, where=where).replace(
            " .", "."
        )

    def _example(self, lang: str) -> str:
        """One real example from this house: a room with lamps."""
        hm = self.hm
        room = next(iter(self.hands.rooms_with(Intent(kinds=["lamp"]))), None)
        where = hm.names.where(room, lang) if room else ""
        return str(hm.languages.text(lang, "orb.example", where=where)).replace("  ", " ")

    # -- questions -------------------------------------------------------------------------

    def _which_now(self, intent: Intent, text: str, lang: str, user_id: str | None) -> str | None:
        """ "Welke lichten staan aan?", "Zijn de gordijnen nog niet dicht?": by what the devices
        are (their function), in the place asked – never a status light."""
        hm = self.hm
        state_of = {"on": "on", "off": "off", "open": "open", "close": "closed"}
        asked = state_of.get(intent.action or "")
        if asked is None or hm.world is None:
            return None
        negated = bool(
            self.understanding.words(lang, "talk.words.not")
            and any(
                re.search(rf"(?<![\w']){re.escape(w)}(?![\w'])", normalise(text))
                for w in self.understanding.words(lang, "talk.words.not")
            )
        )
        if negated:
            asked = {"on": "off", "off": "on", "open": "closed", "closed": "open"}[asked]
        from housemind.brain.knowing import state_of as seen

        ask_intent = replace(intent, entities=[])
        found: list[str] = []
        looked: dict[str, str] = {}  # every device asked about, with its state now
        for entity_id in self.hands.devices(ask_intent) if intent.kinds else intent.entities:
            leaves = hm.names._leaves([entity_id])
            for leaf in leaves:
                entity = hm.model.entities.get(leaf)
                state = hm.world.states.get(leaf)
                if entity is None or state is None:
                    continue
                now = seen(entity, state.state)
                if now is not None:
                    looked[leaf] = now
                if now == asked and leaf not in found:
                    found.append(leaf)
        lexicon = hm.names._lexicon(lang)
        order = {e: i for i, e in enumerate(hm.model.entities)}  # as the house lists them
        found.sort(key=lambda e: order.get(e, 0))
        which = any(
            re.search(rf"(?<![\w']){re.escape(w)}(?![\w'])", normalise(text))
            for w in self.understanding.words(lang, "talk.know.which")
        )
        if not which and len(looked) == 1 and (intent.place or intent.entities):
            # "Is de lamp in de keuken aan?": yes or no, and how it is (E10.46).
            ((one, now_is),) = looked.items()
            if now_is == "unknown":
                return None
            thing, _, gender = self.words.names([one], lang)
            topic = "know_state_yes" if now_is == asked else "know_state_no"
            state = lexicon.state(now_is, gender) if lexicon else now_is
            return self.words.fact(lang, topic, user_id, thing=thing, state=state)
        if not found and 0 < len(looked) <= 3 and intent.place:
            # "Zijn de lampen in de gang aan?" – no: how they are now, by name.
            states = set(looked.values())
            if len(states) == 1 and "unknown" not in states:
                thing, many, gender = self.words.names(list(looked), lang)
                now_said = lexicon.state(states.pop(), gender, many) if lexicon else ""
                topic = "know_many" if many else "know_state_is"
                return self.words.fact(
                    lang, topic, user_id, things=thing, thing=thing, state=now_said
                )
        if not found:
            said = lexicon.state(asked) if lexicon else asked
            return self.words.fact(lang, "know_none", user_id, state=said)
        thing, many, gender = self.words.names(found, lang)
        said = lexicon.state(asked, gender, many) if lexicon else asked
        topic = "know_many" if many else "know_state_is"
        return self.words.fact(lang, topic, user_id, things=thing, thing=thing, state=said)

    def _why(self, intent: Intent, lang: str, level: int) -> str:
        """Why something happened: the last thing HouseMind did there, or else the last thing."""
        hm = self.hm
        done = [r for r in hm.recent.values() if r.decision.executed]
        if intent.target or intent.place:
            devices = set(self.hands.devices(intent)) | set(intent.entities)
            mine = [r for r in done if r.decision.request.entity_id in devices]
            done = mine or done
        if not done:
            return str(hm.languages.text(lang, "talk.nothing_done"))
        return " ".join(hm.explain(done[-1].decision, max(level, 2), lang, True))

    # -- HouseMind itself ------------------------------------------------------------------

    async def _self(
        self,
        found: str | None,
        text: str,
        lang: str,
        level: int,
        user_id: str | None,
        channel: str,
    ) -> dict[str, Any] | None:
        """What is about HouseMind itself, never about a device: a day, a moment, the house
        mode, pause and go on, undo, the car, her name, how things are – and what she knows."""
        hm = self.hm
        t = hm.languages.text
        from housemind.brain.days import day_wish
        from housemind.brain.talk import part_named

        wish = day_wish(text, hm._day_words) if found in (None, "status") else None
        if wish is not None:
            kind, offset = wish
            await hm.note_day(offset, kind, "said")
            when = "tomorrow" if offset else "today"
            if kind is None:
                return {"text": t(lang, f"days.said.normal_{when}")}
            return {"text": t(lang, f"days.said.{when}", kind=t(lang, f"days.kind.{kind}"))}
        moment = hm._scene_from_text(text) if found in (None, "status") else None
        if moment is not None:
            scene_area, scene = moment
            result = await hm.activate_scene(scene_area, scene.id, user_id)
            if result.get("failed"):  # never "Goed" for what did not happen (audit P2-42)
                return {"text": t(lang, "ui.done_partly" if result["done"] else "ui.not_done")}
            area = hm.model.areas.get(scene_area)
            name = hm.scene_name(scene, lang)
            return {"text": t(lang, "scenes.said.done", name=name, area=area.name if area else "")}
        if found == "charge":
            return {"text": hm._charge_wish(text, lang)}
        if found == "battery":
            return {"text": t(lang, "talk.battery_not")}
        if found == "undo":
            done = [
                r
                for r in hm.recent.values()
                if r.decision.executed
                and not r.undone
                and r.decision.request.layer.value not in ("emergency", "person_answer")
            ]
            if not done:
                return {"text": t(lang, "talk.nothing_to_undo")}
            result = await hm.undo(done[-1].id, user_id)
            return {"text": t(lang, "talk.undone" if result["ok"] else "talk.cannot_undo")}
        if found == "erase":
            return {"text": t(lang, "talk.erase_where")}  # never on a spoken command (E13.17)
        if found in ("vacation", "guests", "home_again"):
            mode = {"vacation": "vacation", "guests": "guests", "home_again": "home"}[found]
            await hm.set_house_mode(mode)
            if mode == "vacation" and not hm._lived_in_on:
                mode = "vacation_quiet"
            return {"text": t(lang, f"talk.mode_{mode}")}
        if found in ("pause", "resume"):
            part = part_named(text, lang, hm.languages)
            if part is not None:
                minutes = 60 if found == "pause" else None
                await hm.pause_part(part, minutes, user_id, await hm.admin_user(user_id))
                key = "talk.paused_part" if found == "pause" else "talk.resumed_part"
                return {"text": sentence_case(t(lang, key, part=t(lang, f"ui.domain.{part}")))}
            if found == "pause":
                await hm.pause(60, user_id, await hm.admin_user(user_id))
                return {"text": t(lang, "talk.paused")}
            await hm.pause(None, user_id)
            for domain in list(hm.paused_domains()):
                await hm.pause_domain(domain, None, user_id)
            return {"text": t(lang, "talk.resumed")}
        if found == "status":
            from housemind.brain.voice import Moment

            who = next((p for p in hm._people if p.user_id == user_id), None)
            admin = who.is_admin if who else False
            line = await hm.vesta_line(user_id, level, admin, lang, Moment.TAP)
            return {"text": line.text}
        if found == "name":
            return {"text": hm.vesta_says(lang, "about_me", user_id)}
        who = next((p for p in hm._people if p.user_id == user_id), None)
        spoken = "assist" if channel in ("assist", "satellite") else "app"  # no screen there
        known = await hm.knowing.answer(
            text, lang, level, user_id, bool(who and who.is_admin), spoken
        )
        if known is not None:
            return dict(known)
        if found == "help":
            return {"text": t(lang, "talk.help")}
        return None

    # -- beyond the house's own words ------------------------------------------------------

    async def _beyond(
        self,
        text: str,
        lang: str,
        level: int,
        user_id: str | None,
        channel: str,
        conversation: Conversation | None,
        on_partial: Any,
        command: bool = False,
    ) -> dict[str, Any]:
        """The AI understands it, when there is one (E10.48); else the manual for a real
        question about HouseMind, else honestly and short: not understood, with an example. A
        command is never answered with a piece of the manual, only with where to look."""
        hm = self.hm
        from housemind.brain.library import STRONG, WEAK

        hits = hm.library.search(text, lang, level=level)
        best = hits[0] if hits else None
        fits = best is not None and hm.library.fits(text, lang, best[1])
        if hm.ai.status() == "on":
            helpful = best is not None and fits and best[0] >= WEAK  # the Help knows of it
            reply = await self._with_ai(
                text, lang, user_id, channel, conversation, on_partial, hits, helpful
            )
            if reply is not None:
                return reply
        if best is not None and fits and best[0] >= STRONG and not command:
            return dict(hm._from_help(best[1], lang, user_id, channel))
        if channel == "assist" and hm.ai.status() != "on":
            return {"text": await hm._forward(text, lang)}
        if best is not None and fits and best[0] >= WEAK:
            more = hm._more(best[1])
            title = more["title"] if more is not None else best[1].title
            said = hm.vesta_fact(lang, "know_unsure", user_id, title=title)
            return {"text": said, **({"more": more} if more is not None else {})}
        example = self._example(lang)
        return {"text": self.words.fact(lang, "orb_not_understood", user_id, example=example)}

    async def _with_ai(
        self,
        text: str,
        lang: str,
        user_id: str | None,
        channel: str,
        conversation: Conversation | None,
        on_partial: Any,
        hits: list[Any],
        helpful: bool,
    ) -> dict[str, Any] | None:
        hm = self.hm
        talking = conversation is not None and bool(conversation.asked or conversation.turns)
        if not hm._about_house(text) and not talking and not helpful:
            return {"text": await hm._forward(text, lang, spoken=channel == "assist")}
        answer = await hm.ask(text, lang, user_id, [p for _, p in hits], conversation, on_partial)
        if not answer["ok"]:
            return {"text": answer["message"], "away": answer["message"]}
        if not answer.get("about_house", True) and not talking:
            return {"text": await hm._forward(text, lang, spoken=channel == "assist")}
        if answer.get("confirm_rule"):
            change = answer["confirm_rule"]
            said = hm.languages.text(lang, "talk.rule_change_confirm", rule=change["read_back"])
            return {"text": said, "confirm_rule": change, "via_ai": True}
        commands = answer.get("commands") or []
        if commands:
            # What the person asked, understood by the AI: done as their hand, and said in
            # HouseMind's own words with what Home Assistant reported (E10.48).
            memory = self._memory(conversation)
            steps = [
                Step(
                    r.entity_id,
                    r.action,
                    dict(r.data),
                    self.hands.area_of(r.entity_id),
                    _after(r.action, r.data),
                )
                for r in commands
                if r.entity_id in hm.model.entities
                and self.hands.exposed(hm.model.entities[r.entity_id])
            ]
            if not steps:
                thing, _, _ = self.words.names([r.entity_id for r in commands], lang)
                return {"text": self.words.fact(lang, "orb_not_exposed", user_id, thing=thing)}
            if self.hands.needs_yes(Intent(kind="do"), steps):
                token = secrets.token_urlsafe(8)
                self.pending[token] = Pending(steps, user_id, channel, hm.clock.now())
                doing = self._doing(steps, lang)
                said = self.words.fact(lang, "orb_confirm", user_id, doing=doing, count=len(steps))
                return {"text": said, "confirm_do": token, "via_ai": True}
            done = await self._run(steps, lang, user_id, channel, memory)
            return {**done, "via_ai": True}
        reply: dict[str, Any] = {
            "text": answer["message"],
            "proposals": answer.get("proposals", []),
            "via_ai": True,
            "reply": answer.get("reply", ""),
            "choices": answer.get("choices", []),
        }
        used = next((p for _, p in hits if p.key == answer.get("section")), None)
        more = hm._more(used) if used is not None and channel != "assist" else None
        if more is not None:
            reply["more"] = more
        return reply


def _after(action: str, data: dict[str, Any]) -> str:
    service = action.split(".", 1)[1]
    if data:
        return "set"
    return {
        "turn_on": "on",
        "turn_off": "off",
        "open_cover": "open",
        "close_cover": "closed",
        "lock": "locked",
        "stop_cover": "stopped",
    }.get(service, "set")


def t_(hm: Any, lang: str, key: str) -> str:
    return str(hm.languages.text(lang, key))
