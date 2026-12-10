"""Understanding a sentence to Vesta (E10.43, B-535): one intention, before anything is answered.

What is said or typed becomes one ``Intent``: what kind of sentence it is (a question, a command,
a why, something about HouseMind itself, or unclear), what it is about – rooms, a floor, the whole
house, kinds of devices or named devices – and what to do or which value. Without an AI this is
done with the sentence's own build, from the words in the language files (``orb.words.*``,
``orb.kinds.*``): a question word or a question mark, a command verb or "kun je …", the parts that
say on, off, open, closed, warmer … Nothing is guessed: what is not sure stays open, and then
Vesta asks back once, or the AI is asked to understand it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from housemind.brain.talk import normalise

if TYPE_CHECKING:
    from housemind.i18n.catalog import Languages

# What a command can be, in the order a sentence is read: longer phrases first within a list.
ACTIONS = ("on", "off", "open", "close", "stop", "warmer", "colder", "brighter", "dimmer")
# The kinds of device Vesta controls by kind ("het licht", "de rolluiken"), by their function
# (design 51): words per kind in orb.kinds.<function>.
KINDS = (
    "lamp",
    "cover",
    "room_climate",
    "fan",
    "player",
    "appliance_start",
    "vacuum",
    "lock",
)
_NUMBER = re.compile(
    r"(?<![\w.,])(\d{1,3}(?:[.,]\d)?)\s*"
    r"(%|°|°c|graden|graad|procent|degrees?|grad|degrés?|pour ?cent|prozent)?(?!\w)"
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
        number = _NUMBER.search(t)
        if number is not None:
            intent.value = float(number.group(1).replace(",", "."))
            unit = (number.group(2) or "").replace(" ", "")
            if unit in ("%", "procent", "percent", "prozent", "pourcent"):
                intent.unit = "%"
            elif unit:
                intent.unit = "°"
        elif _first(t, self.words(lang, "orb.words.half")):
            intent.value, intent.unit = 50.0, "%"
        if intent.value is not None and intent.action in (None, "on"):
            intent.action = "set"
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

    def kinds(self, text: str, lang: str) -> list[str]:
        """The kinds of device the sentence names, by their everyday words."""
        t = normalise(text)
        return [kind for kind in KINDS if _first(t, self.words(lang, f"orb.kinds.{kind}"))]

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
