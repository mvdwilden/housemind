"""Which devices a sentence is about, by what they are called (E10.43, E10.48).

"De leeslamp in de woonkamer" is one lamp, not every lamp of the living room; "de staande lamp en
de leeslamp" are two. What a sentence says of a device – next to the words of a command, its room,
and words for a whole kind such as "licht" (``orb.words.any``) – has to be in what a device here
is called. A word that nobody answers to stays a word she does not know, and then nothing is
done: before, "de leeslamp" was every lamp there, and "de koelkast" beside a lamp was left out.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import pairwise
from typing import TYPE_CHECKING, Any

from housemind.brain.orb.act import DEFAULT_EXPOSED, KIND_DOMAINS
from housemind.brain.talk import normalise

if TYPE_CHECKING:
    from housemind.brain.orb.understand import Intent, Understanding
    from housemind.core.model import Entity

_TOKENS = re.compile(r"[\w'’-]+")
_ENDING = re.compile(r"(?:'?s|es|n|en|e|er|x|jes?|tjes?|pjes?|chen|lein)?")
_LEAST = 4  # letters: only then with an ending, or as a part of one word
COMMANDED = DEFAULT_EXPOSED | {"input_boolean", "lock", "script", "valve"}
# Kinds she never takes together: "de droger" is not the dishwasher because that is all there is.
ONE_BY_ONE = frozenset({"appliance_start"})


@dataclass(slots=True)
class Named:
    """What was found: the devices, whether a whole kind is named beside them, whether one name
    is in more than one room, and the words that nothing here is called by."""

    devices: list[str] = field(default_factory=list)
    beside: bool = False
    same: bool = False
    left: list[str] = field(default_factory=list)
    words: list[str] = field(default_factory=list)  # the words of the sentence that named them


class Which:
    def __init__(self, hm: Any, understanding: Understanding) -> None:
        self.hm = hm
        self.understanding = understanding

    # -- words -------------------------------------------------------------------------

    def any_words(self, lang: str) -> list[str]:
        return self.understanding.words(lang, "orb.words.any")

    def _tail(self, word: str, lang: str) -> str:
        """The word for a whole kind that this word ends with: "leeslamp" ends with "lamp"."""
        ends = (w for w in self.any_words(lang) if len(word) >= len(w) + 3 and word.endswith(w))
        return next(ends, "")

    def _stem(self, word: str, lang: str) -> str:
        """ "Leeslamp" and "leeslicht" are both "lees": what kind of lamp it is."""
        tail = self._tail(word, lang)
        return word[: -len(tail)].rstrip("-'’") if tail else word

    def _kinds_said(self, words: str, lang: str) -> set[str]:
        """The kinds of device these words name: "bedverwarming" is heating, "bed" is none."""
        ends = {tail for w in _TOKENS.findall(words) if (tail := self._tail(w, lang))}
        return {
            kind
            for kind in KIND_DOMAINS
            for w in self.understanding.words(lang, f"orb.kinds.{kind}")
            if w in ends or re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", words)
        }

    def _another_kind(self, entity: Entity, kinds: set[str], lang: str) -> bool:
        """Whether this is plainly something else than what was said, by what it is or by what it
        is called: "de bedlampjes" are never the "bedverwarming" (E10.43). A plug that is just
        called "Kerstboom" may be the "kerstboomverlichting"."""
        if not kinds or any(self._is(entity, kind) for kind in kinds):
            return False
        if any(self._is(entity, kind) for kind in KIND_DOMAINS):
            return True
        named = self._kinds_said(normalise(entity.name or ""), lang)
        return bool(named) and not named & kinds

    def _plug_for(self, entity: Entity, kind: str, lang: str) -> bool:
        """Whether this plug may be what a word for this kind means: for a lamp when nothing says
        it is something else, for another kind only when it is called that. A sunscreen says
        which lamp is meant: ``Hands.beside_a_screen`` (E6.5)."""
        if kind == "lamp" and self.hm.a_screen(entity.entity_id):
            return True
        if self._another_kind(entity, {kind}, lang):
            return False
        return kind == "lamp" or kind in self._kinds_said(normalise(entity.name or ""), lang)

    def _means(self, word: str, entity: Entity, names: set[str], lang: str) -> bool:
        """Whether this word of the sentence is what this device is called."""
        if word in names:
            return True
        if not any(self._alike(word, name, lang) for name in names):
            return False
        tail = self._tail(word, lang)
        return not (tail and self._another_kind(entity, self._kinds_said(tail, lang), lang))

    def _alike(self, said: str, name: str, lang: str) -> bool:
        said, name = re.sub(r"['’]s$", "", said), re.sub(r"['’]s$", "", name)
        if said == name:
            return True
        one, other = self._stem(said, lang), self._stem(name, lang)
        if one == other:
            return True
        short, long = sorted((one, other), key=len)
        return (
            len(short) >= _LEAST
            and long.startswith(short)
            and _ENDING.fullmatch(long[len(short) :]) is not None
        )

    def _names(self, entity: Entity, lang: str) -> list[set[str]]:
        """The words that tell this device from the others: those of its name in Home Assistant,
        and those of its plain name – without its room and without "lamp"."""
        hm = self.hm
        thing = hm.names.thing(entity.entity_id, lang)
        rooms: set[str] = set()
        area = hm.model.areas.get(hm.names.area_of(entity.entity_id) or "")
        if area is not None:
            for name in (*hm.knowing.room_names(area), hm.names.room(area.id, lang)):
                rooms |= set(_TOKENS.findall(normalise(name)))
        nothing = {*self.any_words(lang), *self.understanding.words(lang, "orb.words.article")}
        small = set(self.understanding.words(lang, "orb.words.small"))
        found = []
        for name in (entity.name or "", f"{thing.noun} {thing.side}" if thing is not None else ""):
            words = set(_TOKENS.findall(normalise(name))) - rooms - nothing
            if words:
                found.append(words - small or words)  # "Floor lamp": nothing else tells it
        return found

    def called(self, entity: Entity, lang: str) -> set[str]:
        return set().union(*self._names(entity, lang))

    def _whole(self, entity: Entity, said: list[str], lang: str) -> bool:
        """Whether one of its names is said completely: "Kerstboom" for that plug."""
        return any(
            all(any(self._means(w, entity, {n}, lang) for w in said) for n in names)
            for names in self._names(entity, lang)
        )

    # -- devices -----------------------------------------------------------------------

    def _pool(self, kinds: list[str]) -> list[Entity]:
        """What a command can be about: of these kinds, or anything she may switch."""
        hm = self.hm
        found = []
        for entity in hm.knowing._candidates():
            if entity.domain not in COMMANDED:
                continue
            if kinds and not any(self._is(entity, kind) for kind in kinds):
                continue
            found.append(entity)
        return found

    def _is(self, entity: Entity, kind: str) -> bool:
        functions = self.hm.world.functions if self.hm.world else {}
        members = self.hm.model.groups.get(entity.entity_id, ())
        function = functions.get(entity.entity_id)
        if function is None and members:
            function = functions.get(next(iter(members)))
        if function is not None:
            return bool(function == kind)
        return entity.domain in KIND_DOMAINS.get(kind, ())

    def _groups(
        self, said: list[str], called: dict[str, set[str]], lang: str
    ) -> tuple[list[list[str]], list[int]]:
        """Per thing that was named the devices called so, and the words nobody is called by."""
        known = self.hm.model.entities
        fits = {
            entity_id: frozenset(
                i for i, word in enumerate(said) if self._means(word, known[entity_id], names, lang)
            )
            for entity_id, names in called.items()
        }
        todo, groups = set(range(len(said))), []
        while todo:
            best = max(
                (one & todo for one in fits.values()),
                key=lambda one: (len(one), -min(one, default=0)),
                default=frozenset(),
            )
            if not best:
                break
            groups.append([e for e, one in fits.items() if one & todo == best])
            todo -= best
        return groups, sorted(todo)

    def _whole_name(self, entity_id: str, rest: str) -> bool:
        name = normalise(self.hm.model.entities[entity_id].name or "")
        return bool(name) and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", rest) is not None

    def find(self, intent: Intent, rest: str, lang: str) -> Named:
        """``rest``: the command without the names of the rooms in it."""
        understanding, hands = self.understanding, self.hm.orb.hands
        generic = set(self.any_words(lang))
        words = [w for w in _TOKENS.findall(normalise(rest)) if not w.isdigit()]
        about = understanding.left(rest, lang)
        near = set(understanding.words(lang, "orb.words.near"))
        pool = self._pool(intent.kinds)
        called = {e.entity_id: self.called(e, lang) for e in pool}
        small = {w for names in called.values() for w in names}
        small &= set(understanding.words(lang, "orb.words.small"))
        said = [w for w in about if w not in generic]
        for word, then in pairwise(words):  # "the floor lamp"
            if word in small and then in generic and word not in said:
                said.append(word)
        if not said:
            return Named()
        if len(intent.kinds) == 1:
            # "Kerstboomverlichting", and the plug behind it is just called Kerstboom; "the bed
            # heating", and that is a plug called so.
            for entity in self._pool([]):
                if entity.entity_id in called or not self._whole(entity, said, lang):
                    continue
                if self._plug_for(entity, intent.kinds[0], lang):
                    called[entity.entity_id] = self.called(entity, lang)
        if not intent.kinds:
            # Nothing says what it is: then its whole name, or "nachtlampje" for a lamp.
            lamp = {e.entity_id for e in pool if self._is(e, "lamp")}
            called = {
                e: names
                for e, names in called.items()
                if names
                and (
                    self._whole(self.hm.model.entities[e], said, lang)
                    or (
                        e in lamp
                        and any(
                            self._tail(w, lang)
                            and self._means(w, self.hm.model.entities[e], names, lang)
                            for w in said
                        )
                    )
                )
            }
        here = {e: names for e, names in called.items() if hands._in_place(e, intent)}
        numbers = [w for w in _TOKENS.findall(normalise(rest)) if w.isdigit()]
        groups, left = self._groups(said, here, lang)
        kinds = {
            kind: {w for one in understanding.words(lang, f"orb.kinds.{kind}") for w in one.split()}
            for kind in intent.kinds
        }
        # "De rolluiken", and nothing there is called that: then every one of its kind.
        some = [words for kind, words in kinds.items() if kind not in ("lamp", *ONE_BY_ONE)]
        whole = [i for i in left if any(said[i] in words for words in some)]
        left = [i for i in left if i not in whole and said[i] not in near]
        if left and intent.place:
            more, still = self._groups([said[i] for i in left], called, lang)
            groups, left = groups + more, [left[i] for i in still]
        found = Named(left=[said[i] for i in left])
        found.words = [w for i, w in enumerate(said) if i not in left and i not in whole]
        for group in groups:
            exact = [e for e in group if numbers and set(numbers) & called[e]]
            # The one that is called just this goes before "Tuin zonnescherm".
            exact = exact or [e for e in group if self._whole_name(e, rest)]
            members = {m for e in group for m in self.hm.model.groups.get(e, ())}
            chosen = [e for e in exact or group if e not in members]
            rooms = {hands.area_of(e) for e in chosen}
            found.same = found.same or (len(rooms) > 1 and not intent.place)
            found.devices += [e for e in chosen if e not in found.devices]
        alone = sum(
            1
            for w in found.words
            if self._stem(w, lang) == w and not any(w in one for one in kinds.values())
        )
        kind_said = [w for w in words if w in generic]
        more_kinds = len(kind_said) > min(alone, len(groups))
        both = understanding.words(lang, "orb.words.and")
        plug = any(e not in {p.entity_id for p in pool} for e in found.devices)
        plug = plug and any(w in both for w in words)  # "het licht en de koelkast"
        found.beside = bool(found.devices) and (more_kinds or bool(whole) or plug)
        return found
