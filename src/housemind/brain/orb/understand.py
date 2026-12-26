"""Understanding a sentence to Vesta (E10.43, B-535): one intention, before anything is answered.

What is said or typed becomes one ``Intent``: what kind of sentence it is (a question, a command,
a why, something about HouseMind itself, or unclear), what it is about – rooms, a floor, the whole
house, kinds of devices or named devices – and what to do or which value. Without an AI this is
done with the sentence's own build, from the words in the language files (``orb.words.*``,
``orb.kinds.*``): a question word or a question mark, a command verb or "kun je …", the parts that
say on, off, open, closed, warmer … Nothing is guessed: what is not sure stays open, and then
Vesta asks back once, or the AI is asked to understand it. "Not", "except", "in ten minutes" and
"when" (``orb.words.hold``) change what a command means: it is then never done as if they were
not said (E10.43), and neither is a command about a thing she does not know.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from housemind.brain.talk import KINDS, normalise

if TYPE_CHECKING:
    from housemind.i18n.catalog import Languages

# What a command can be, in the order a sentence is read: longer phrases first within a list.
ACTIONS = ("on", "off", "open", "close", "stop", "warmer", "colder", "brighter", "dimmer")
_NUMBER = re.compile(
    r"(?<![\w.,])(\d{1,3}(?:[.,]\d)?)\s*"
    r"(%|°c|°f|°|graden|graad|procent|degrees?|grad|degrés?|per ?cent|pour ?cent|prozent)?(?!\w)"
)
# A time of the day, in any language: "19:30", "7 pm", "7h", "19h30".
_CLOCK = re.compile(r"(?<![\w.,])\d{1,2}(?::\d{2}|\s?h(?:\d{2})?|\s?[ap]\.?m\.?)(?!\w)")
_WORDS = re.compile(r"[^\W\d_][\w'’-]*")
_LEAST = 5.0  # degrees: nobody means a room at less, with "lager" or "warmer" in the sentence
# The words of a command itself: whatever else is in it, is what it is about.
_OF_A_COMMAND = (
    *ACTIONS,
    *("courtesy", "polite", "question", "do_verbs", "half", "everywhere", "downstairs", "upstairs"),
    *("up", "down", "to", "by", "small", "warmth"),
)


@dataclass(slots=True)
class Intent:
    kind: str = "unclear"  # ask, do, why, why_not, self, unclear
    action: str | None = None  # on, off, open, close, stop, warmer, colder, brighter, dimmer, set
    value: float | None = None
    unit: str | None = None  # "%", "°"
    areas: list[str] = field(default_factory=list)
    floors: list[str] = field(default_factory=list)
    everywhere: bool = False
    kinds: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    polite: bool = False  # "kun je …": a request, not a question
    question: bool = False
    phrase: str = ""  # the words that said the action ("naar beneden" is no floor then)
    relative: bool = False  # the value is how much more or less ("2 graden warmer")
    way: str | None = None  # up or down: brighter, warmer or further open, from how it is now
    held: str | None = None  # the word that makes it more than "do this now": not, except, later
    unknown: str | None = None  # what it is about, when that is nothing she knows

    @property
    def place(self) -> bool:
        return bool(self.areas or self.floors or self.everywhere)

    @property
    def target(self) -> bool:
        return bool(self.kinds or self.entities)


def _words(languages: Languages, lang: str, key: str) -> list[str]:
    raw = languages.text(lang, key)
    if raw == key:
        return []
    found = [w.strip().lower() for w in raw.split(",") if w.strip()]
    return sorted(found, key=len, reverse=True)


def _has(text: str, word: str) -> bool:
    return re.search(rf"(?<![\w']){re.escape(word)}(?![\w'])", text) is not None


def _first(text: str, words: list[str]) -> str | None:
    for word in words:
        if _has(text, word):
            return word
    return None


def _starts(text: str, words: list[str]) -> bool:
    return any(text == w or text.startswith(w + " ") for w in words)


class Understanding:
    """The words of the house and of every language, for reading one sentence."""

    def __init__(self, languages: Languages) -> None:
        self.languages = languages

    def words(self, lang: str, key: str) -> list[str]:
        return _words(self.languages, lang, key)

    def read(self, text: str, lang: str) -> Intent:
        """The sentence's own build: question or command, the action and value in it. Rooms
        and devices are found by the runtime (they need the house)."""
        raw = text.strip()
        t = normalise(raw)
        intent = Intent()
        if not t:
            return intent
        intent.polite = _starts(t, self.words(lang, "orb.words.polite"))
        asking = raw.endswith("?") or _starts(t, self.words(lang, "orb.words.question"))
        intent.question = asking and not intent.polite
        rest = t
        for polite in self.words(lang, "orb.words.polite"):
            if rest.startswith(polite + " "):
                rest = rest[len(polite) :].strip()
                break
        found: list[tuple[int, str, str]] = []
        for action in ACTIONS:
            for word in self.words(lang, f"orb.words.{action}"):
                if _has(rest, word):
                    found.append((-len(word), action, word))
                    break
        if found:
            # The longest phrase wins: "naar beneden" over "beneden" (a floor).
            _, intent.action, intent.phrase = min(found)
            off = next((one for one in found if one[1] == "off"), None)
            down = (*self.words(lang, "orb.words.up"), *self.words(lang, "orb.words.down"))
            if off is not None and intent.phrase in down:
                _, intent.action, intent.phrase = off  # "turn the lights off down in the hall"
            for way, key in (("up", "orb.words.up"), ("down", "orb.words.down")):
                if intent.phrase in self.words(lang, key):
                    intent.way = way
        self._value(intent, raw.lower(), rest, lang)
        commanding = intent.polite or _starts(rest, self.words(lang, "orb.words.do_verbs"))
        if _first(t, self.words(lang, "orb.words.everywhere")):
            intent.everywhere = True
        if commanding and not intent.question:
            intent.kind = "do"
        elif intent.question:
            intent.kind = "ask"
        elif intent.action is not None:
            intent.kind = "do"  # "Licht uit in de keuken", "Rolluiken omlaag"
        return intent

    def _value(self, intent: Intent, said: str, rest: str, lang: str) -> None:
        """The number in it, and what that makes of the action (E10.44). "Op 40 %", "auf 18
        Grad" and "naar 21": that is what it becomes, whatever the words around it say – "auf"
        is also German for open. "2 graden warmer", "20 % feller", "20 % omhoog": that much more
        than it is now. "40 % dicht": for a cover 60 % open. A number that says neither is no
        value ("lamp 2")."""
        number = _NUMBER.search(said)
        to = self.words(lang, "orb.words.to")
        exact = more = False
        if number is not None:
            before = said[: number.start()].rstrip()
            exact = any(before == w or before.endswith(f" {w}") for w in to)
            by = self.words(lang, "orb.words.by")
            more = any(before.endswith(f" {w}") for w in by)  # "dim het licht met 20 %"
            unit = (number.group(2) or "").replace(" ", "")
            if not unit and not exact:
                return
            intent.value = float(number.group(1).replace(",", "."))
            if unit in ("%", "procent", "percent", "prozent", "pourcent"):
                intent.unit = "%"
            elif unit:
                intent.unit = "°"
        elif _first(rest, self.words(lang, "orb.words.half")):
            intent.value, intent.unit, exact = 50.0, "%", True
        else:
            return
        by_degrees = intent.way is not None or intent.action in ("warmer", "colder")
        if exact and by_degrees and intent.unit == "°" and (intent.value or 0) < _LEAST:
            exact, more = False, True  # "op 2 graden lager": that much less, never 2 degrees
        if exact:
            intent.way = None  # "omhoog naar 60 %": that is what it becomes
        if intent.way is not None:
            intent.relative = True
        elif intent.action in ("warmer", "colder", "brighter", "dimmer"):
            if exact or (rest.startswith(intent.phrase) and not more):  # "Dim het licht 40 %"
                intent.action = "set"
            else:
                intent.relative = True
        elif intent.action in ("open", "close"):
            if intent.unit is not None or exact or intent.phrase in to:
                if intent.action == "close" and intent.unit == "%" and not exact:
                    intent.value = 100 - intent.value
                intent.action = "set"
        elif intent.action in (None, "on"):
            intent.action = "set"

    def clauses(self, text: str, lang: str) -> list[str]:
        """The parts of a sentence that can each say something else: "doe de keukenlamp uit" and
        "laat de hallamp aan"."""
        joined = "|".join(
            rf"(?<![\w']){re.escape(w)}(?![\w'])" for w in self.words(lang, "orb.words.and")
        )
        parts = re.split(rf"[,;.!]+(?!\d)|{joined}" if joined else r"[,;.!]+(?!\d)", text.lower())
        return [part.strip() for part in parts if part and part.strip()]

    def says(self, clause: str, lang: str) -> tuple[str | None, float | None, str | None] | None:
        """What this part of the sentence wants – an action, a value and its unit – or None when
        it wants nothing of its own ("en in de hal"). "An" and "ein" are also other words in
        German, "on" in English: they only say so at the end, or before where it is."""
        one = self.read(clause, lang)
        if one.action is None:
            return None
        small, articles = self.words(lang, "orb.words.small"), self.words(lang, "orb.words.article")
        verb = one.phrase in self.words(lang, "orb.words.do_verbs") or " " in one.phrase
        if one.action in ("on", "off") and not verb:
            t = normalise(clause)
            after = re.split(rf"(?<![\w']){re.escape(one.phrase)}(?![\w'])", t)[-1].split()
            if after and (after[0] in articles or after[0] not in small):
                return None
        return one.action, one.value, one.unit

    def held(self, rest: str, lang: str) -> str | None:
        """The word in it that makes it more than "do this now": "niet", "behalve", "over een
        kwartier", "als", a time. ``rest``: the sentence without the names of the house."""
        t = normalise(rest)
        for kind in self.words(lang, "orb.words.courtesy"):  # "als je wilt": no condition
            t = re.sub(rf"(?<![\w']){re.escape(kind)}(?![\w'])", " ", t)
        if (word := _first(t, self.words(lang, "orb.words.hold"))) is not None:
            return word
        clock = _CLOCK.search(rest.lower())
        return clock.group().strip() if clock is not None else None

    def loose_number(self, rest: str, lang: str) -> str | None:
        """A number that says nothing she understands: "om 7", "lamp 2"."""
        number = _NUMBER.search(rest.lower())
        if number is None or number.group(2):
            return None
        before = rest.lower()[: number.start()].rstrip()
        to = self.words(lang, "orb.words.to")
        return None if any(before == w or before.endswith(f" {w}") for w in to) else number.group(1)

    def unknown(self, rest: str, lang: str) -> str | None:
        """What a command is about that is nothing she knows: "de koelkast". Before, "Zet de
        koelkast in de keuken uit" put out the lamp there."""
        t = normalise(rest)
        for key in _OF_A_COMMAND:
            for word in self.words(lang, f"orb.words.{key}"):
                t = re.sub(rf"(?<![\w']){re.escape(word)}(?![\w'])", " ", t)
        for unit in ("graden", "graad", "procent", "degrees", "degree", "percent", "grad"):
            t = re.sub(rf"(?<!\w){unit}(?!\w)", " ", t)
        for unit in ("degrés", "degré", "pour cent", "pourcent", "prozent", "c", "f"):
            t = re.sub(rf"(?<!\w){unit}(?!\w)", " ", t)
        left = _WORDS.findall(t)
        return " ".join(left[:3]) if left else None

    def kinds(self, text: str, lang: str) -> list[str]:
        """The kinds of device the sentence names, by their everyday words."""
        t = normalise(text)
        return [kind for kind in KINDS if _first(t, self.words(lang, f"orb.kinds.{kind}"))]

    def warmth(self, text: str, lang: str) -> bool:
        """It says "de temperatuur": then it is about the heating, and no curtain or lamp."""
        return _first(normalise(text), self.words(lang, "orb.words.warmth")) is not None

    def why(self, text: str, lang: str) -> str | None:
        """ "Waarom …?" – and whether it asks why something did *not* happen."""
        t = normalise(text)
        if not _first(t, self.words(lang, "talk.words.why")):
            return None
        return "why_not" if _first(t, self.words(lang, "talk.words.not")) else "why"

    def floor_words(self, text: str, lang: str, phrase: str = "") -> tuple[bool, bool]:
        """ "Beneden" and "boven": the ground floor, and the floors above it – not when those
        words said the action ("naar beneden")."""
        t = normalise(text)
        if phrase:
            t = re.sub(rf"(?<![\w']){re.escape(phrase)}(?![\w'])", " ", t)
        down = _first(t, self.words(lang, "orb.words.downstairs")) is not None
        up = _first(t, self.words(lang, "orb.words.upstairs")) is not None
        return down, up
