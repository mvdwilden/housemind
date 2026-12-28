"""Understanding a sentence to Vesta (E10.43, B-535): one intention, before anything is answered.

What is said or typed becomes one ``Intent``: what kind of sentence it is (a question, a command,
a why, something about HouseMind itself, or unclear), what it is about – rooms, a floor, the whole
house, kinds of devices or named devices – and what to do or which value. Without an AI this is
done with the sentence's own build, from the words in the language files (``orb.words.*``,
``orb.kinds.*``): a question word or a question mark, a command verb or "kun je …", the parts that
say on, off, open, closed, warmer … Nothing is guessed: what is not sure stays open, and then
Vesta asks back once, or the AI is asked to understand it. "Not", "except", "in ten minutes" and
"when" (``orb.words.hold``) change what a command means: it is then never done as if they were
not said (E10.43), and neither is a command about a thing she does not know. Someone who tells
how it is ("het licht in de keuken gaat steeds uit") asks for nothing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import TYPE_CHECKING

from housemind.brain.talk import KINDS, normalise

if TYPE_CHECKING:
    from housemind.i18n.catalog import Languages

# What a command can be, in the order a sentence is read: longer phrases first within a list.
ACTIONS = (
    *("on", "off", "open", "close", "stop", "warmer", "colder", "brighter", "dimmer"),
    *("pause", "play"),
)
_NUMBER = re.compile(
    r"(?<![\w.,])(\d{1,3}(?:[.,]\d)?)\s*"
    r"(%|°c|°f|°|graden|graad|procent|degrees?|grad|degrés?|per ?cent|pour ?cent|prozent)?(?!\w)"
)
# A time of the day, in any language: "19:30", "7 pm", "7h", "19h30".
_CLOCK = re.compile(r"(?<![\w.,])\d{1,2}(?::\d{2}|\s?h(?:\d{2})?|\s?[ap]\.?m\.?)(?!\w)")
_WORDS = re.compile(r"[^\W\d_][\w'’-]*")
_ELIDED = re.compile(r"(?<![\w'’])([ld]['’])(?=\w)")  # French: the article written on to its word
_PARTS = re.compile(r"[,;.!?:]+(?!\d)")
# "Hoi Vesta, …": up to her own name it says who is meant, not what.
_CALLED = re.compile(r"^(?:[\w'’]+\s+){0,2}(?:vesta|housemind)\s+")
_LEAST = 5.0  # degrees: nobody means a room at less, with "lager" or "warmer" in the sentence
# The words of a command itself: whatever else is in it, is what it is about.
_OF_A_COMMAND = (
    *ACTIONS,
    *("courtesy", "polite", "question", "do_verbs", "half", "everywhere", "downstairs", "upstairs"),
    *("up", "down", "to", "by", "small", "warmth"),
)


@dataclass(slots=True)
class Intent:
    kind: str = "unclear"  # ask, do, tell, why, why_not, self, unclear
    action: str | None = None  # one of ACTIONS, or set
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
    shut_by: float | None = None  # "20 % dicht": that much, for what goes in and out (E6.5)
    held: str | None = None  # the word that makes it more than "do this now": not, except, later
    unknown: str | None = None  # what it is about, when that is nothing she knows
    said: str = ""  # the part of the sentence that is the command: "het is donker, [licht aan]"
    same: bool = False  # what it names is called so in more than one room
    two: bool = False  # it names two things that she cannot tell apart well enough

    @property
    def place(self) -> bool:
        return bool(self.areas or self.floors or self.everywhere)

    @property
    def target(self) -> bool:
        return bool(self.kinds or self.entities)


def _words(languages: Languages, lang: str, key: str) -> list[str]:
    raw = languages.text(lang, key)
    return [] if raw == key else list(_split(raw))


@lru_cache(maxsize=2048)
def _split(raw: str) -> tuple[str, ...]:
    found = [w.strip().lower() for w in raw.split(",") if w.strip()]
    return tuple(sorted(found, key=len, reverse=True))


def _has(text: str, word: str) -> bool:
    if "…" not in word and word not in text:
        return False
    if "…" in word:  # "schakel … in": a verb whose second half ends the sentence
        first, last = (re.escape(part.strip()) for part in word.split("…"))
        return re.search(rf"(?<![\w']){first}\s.*\s{last}$", text) is not None
    ends = "" if word[-1] in "'’" else r"(?![\w'])"  # "lorsqu'on part": it goes on
    return re.search(rf"(?<![\w']){re.escape(word)}{ends}", text) is not None


def _first(text: str, words: list[str]) -> str | None:
    for word in words:
        if _has(text, word):
            return word
    return None


def _starts(text: str, words: list[str]) -> bool:
    return any(
        text == w or text.startswith(w + " ") or (w[-1] in "'’" and text.startswith(w))
        for w in words
    )


def _without(text: str, words: list[str], elided: bool = False) -> str:
    """``elided``: also "n'" where it is written on to the next word ("n'y")."""
    for word in words:
        if word not in text:
            continue
        ends = "" if elided and word[-1] in "'’" else r"(?![\w'])"
        text = re.sub(rf"(?<![\w']){re.escape(word)}{ends}", " ", text)
    return " ".join(text.split())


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
        may = self._may(t, lang)
        intent.polite = may is not None or _starts(t, self._polite(lang))
        asking = raw.endswith("?") or _starts(t, self.words(lang, "orb.words.question"))
        intent.question = asking and not intent.polite
        rest = t
        for polite in [*self._polite(lang), *([may] if may else [])]:
            if rest.startswith(polite + " "):
                rest = rest[len(polite) :].strip()
                break
        found: list[tuple[int, str, str]] = []
        for action in ACTIONS:
            for word in self.words(lang, f"orb.words.{action}"):
                if _has(rest, word) and not self._before_a_place(rest, word, lang):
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
            # "Licht uit in de keuken", "Rolluiken omlaag"; "de lamp in de keuken is uit" is none.
            intent.kind = "tell" if self.telling(rest, lang) else "do"
        return intent

    def _before_a_place(self, text: str, word: str, lang: str) -> bool:
        """ "Auf dem Flur": where it is, and not that something has to open."""
        if word not in self.words(lang, "orb.words.to"):
            return False
        articles = "|".join(map(re.escape, self.words(lang, "orb.words.article")))
        found = re.findall(rf"(?<![\w']){re.escape(word)}(?![\w'])(\s+(?:{articles})\s)?", text)
        return bool(found) and all(found)

    def telling(self, text: str, lang: str) -> bool:
        """Someone says how it is or was, and asks for nothing: "het licht gaat steeds uit", "ik
        heb het al uit gedaan" – "ik wil dat het uit gaat" does ask for it."""
        t = _CALLED.sub("", normalise(text))
        ordered = _starts(t, [*self.words(lang, "orb.words.do_verbs"), *self._polite(lang)])
        if ordered or _first(t, self.words(lang, "orb.words.wish")):
            return False
        return _first(t, self.words(lang, "orb.words.tells")) is not None

    def _polite(self, lang: str) -> list[str]:
        return self.words(lang, "orb.words.polite")

    def _may(self, t: str, lang: str) -> str | None:
        """ "Kan het licht in de gang uit?" asks for it; "kan dat ook?" does not."""
        first = next((w for w in self.words(lang, "orb.words.may") if t.startswith(w + " ")), None)
        does = ("on", "off", "open", "close", "warmer", "colder", "brighter")
        ends = (w for a in does for w in self.words(lang, f"orb.words.{a}"))
        return first if first and any(t.endswith(" " + w) for w in ends) else None

    def without_manners(self, text: str, lang: str, names: str = "") -> str:
        """Without a greeting and without what it is for: "goedemorgen, doe het licht aan", "alle
        lampen uit voor de nacht", "alle lampen uit, nacht!" (E10.43). ``names``: what the
        devices here are called, that stays."""
        greeting, any_ = self.words(lang, "orb.words.greeting"), self.words(lang, "orb.words.any")
        left = text
        for phrase in self.words(lang, "orb.words.purpose"):
            if phrase not in names:
                said = rf"(?<![\w'’]){re.escape(phrase)}(?![\w'’])"
                left = re.sub(said, " ", left, flags=re.IGNORECASE)
        for word in [*greeting, *self.words(lang, "orb.words.bye")]:
            alone = rf"(^|[,;.!?])\s*{re.escape(word)}\s*(?=[,;.!?]|$)"
            left = re.sub(alone, r"\1", left, flags=re.IGNORECASE)
        for word in greeting:
            found = re.match(rf"\s*{re.escape(word)}\s+(?=(\S+))", left, flags=re.IGNORECASE)
            if found is not None and normalise(found.group(1)) not in any_:
                left = left[found.end() :]
        left = re.sub(r"\s+", " ", left).strip(" ,;")
        return left if normalise(left) else text

    def without_why(self, text: str, lang: str) -> str:
        """ "Doe het licht aan, want straks ga ik koken": what follows a command says why, and
        changes nothing about what has to be done now. What comes after the reason does: "want
        het is laat, maar niet de leeslamp"."""
        for word in self.words(lang, "orb.words.why"):
            found = re.search(rf"(?<![\w'’]){re.escape(word)}(?![\w'’])", text.lower())
            if found is not None and self.read(text[: found.start()], lang).kind == "do":
                before = text[: found.start()].rstrip(" ,;")
                after = self._after_why(text[found.end() :], lang)
                text = f"{before}, {after}" if after else before
        return text

    def _after_why(self, reason: str, lang: str) -> str:
        """What is said after a reason: from a comma, "maar" or "behalve" on."""
        turns = [*self.words(lang, "orb.words.contrast"), *self.words(lang, "orb.words.except")]
        joined = "|".join(map(re.escape, turns))
        found = re.search(rf"[,;.!?]+(?!\d)|(?<![\w'’])(?:{joined})(?![\w'’])", reason.lower())
        return "" if found is None else reason[found.start() :].strip(" ,;.!?")

    def remark(self, part: str, lang: str, before: bool = False) -> bool:
        """What someone says beside a command, about themselves or how it is: "ik ga slapen", "er
        wordt gebeld", "de baby slaapt". Nothing in it may change what was asked: no "niet",
        "straks" or "alleen", no number and nothing to do. "Ik zie niks" is one too, and
        ``before`` the command also "ik kan niet slapen"."""
        t = _CALLED.sub("", normalise(part))
        first = self.words(lang, "orb.words.i_we")
        own = _starts(t, [*first, *self.words(lang, "orb.words.it")])
        if not own and not self._reason(part, lang, before):
            return False
        nothing = self.words(lang, "orb.words.nothing")
        if _starts(t, first) and (before or _first(t, nothing)):
            t = _without(t, [*nothing, *self.words(lang, "talk.words.not")], elided=True)
        if self.held(t, lang) or _NUMBER.search(part.lower()):
            return False
        if _first(t, self.words(lang, "orb.words.meant")):
            return False
        return self.read(t, lang).action is None

    def _reason(self, part: str, lang: str, before: bool) -> bool:
        """ "De zon schijnt al", "Eva slaapt": someone or something, and what they do. Without
        such a word it may as well be a device or an exception: "de grote bij het raam"."""
        t = normalise(part)
        name = not before and part.strip()[:1].isupper()  # in the middle of a sentence
        if not name and not _starts(t, self.words(lang, "orb.words.someone")):
            return False
        no = [*self.words(lang, "orb.words.needed"), *self.words(lang, "orb.words.which_one")]
        if _first(t, no) or self.condition(part, lang):
            return False
        does = self.words(lang, "orb.words.does")
        return _first(t.partition(" ")[2], does) is not None or _starts(t, does)

    def condition(self, part: str, lang: str) -> str | None:
        """ "Gaat het regenen, doe dan …", "une fois le film fini, …", "upon leaving, …": said
        before a command, it makes it one for later (E10.43). "Is goed, doe maar" does not."""
        t = _CALLED.sub("", normalise(part))
        starts = [
            w  # "… une fois": anywhere in it
            for w in self.words(lang, "orb.words.if_first")
            if (_has(t, w[2:]) if w.startswith("… ") else _starts(t, [w]))
        ]
        words = t.split()
        if not starts or len(words) < 2:
            return None
        does = [*self.words(lang, "orb.words.does"), *self.words(lang, "orb.words.tells")]
        if len(words) == 2 and starts[0] in does:
            keys = ("i_we", "it", "others", "someone")
            who = [w for key in keys for w in self.words(lang, f"orb.words.{key}")]
            if words[1] not in who and not part.split()[-1][:1].isupper():
                return None  # "is goed", "komt goed"
        return " ".join(words[:3])

    def command(self, text: str, lang: str) -> tuple[str, list[str], list[str]]:
        """The part of what was said that is the command, and what was said before and after it.
        "Het is al zo donker, doe het licht in de keuken aan, ik ga koken": the first and the last
        part say why, and are no part of what has to be done (E10.43). What only might belong to
        it stays in it: "doe het licht uit, de koelkast ook"."""
        parts = [p for part in _PARTS.split(text) for p in self._why_first(part.strip(), lang) if p]
        ordering = [i for i, part in enumerate(parts) if self._orders(part, lang)]
        if len(parts) < 2 or not ordering:
            return text, [], []
        verbs = [*self.words(lang, "orb.words.do_verbs"), *self._polite(lang)]
        whole = _starts(_CALLED.sub("", normalise(parts[ordering[0]])), verbs)
        keep, before, after = [], [], []
        for i, part in enumerate(parts):
            which = self.words(lang, "orb.words.which_one")
            one = _starts(_CALLED.sub("", normalise(part)), which)  # "…, die bij het raam staat"
            aside = (self.telling(part, lang) and not one) or not self.left(part, lang)
            if i in ordering:
                keep.append(i)
            elif i < ordering[0] and (whole or aside or self.remark(part, lang, before=True)):
                before.append(part)
            elif aside or (i > ordering[0] and self.remark(part, lang)):
                after.append(part)
            else:
                keep.append(i)
        asked = text.strip().endswith("?") and (keep[-1] == len(parts) - 1 or not whole)
        return ", ".join(parts[i] for i in keep) + ("?" if asked else ""), before, after

    def _orders(self, part: str, lang: str) -> bool:
        """A command; "…, will you?" after one is none by itself."""
        one = self.read(part, lang)
        says = one.action is not None or one.value is not None or bool(self.left(part, lang))
        return one.kind == "do" and says

    def _why_first(self, part: str, lang: str) -> list[str]:
        """ "Het is zo donker doe het licht aan", as speech is written down: without a comma."""
        does = {w for action in ACTIONS for w in self.words(lang, f"orb.words.{action}")}
        for verb in [*self._polite(lang), *self.words(lang, "orb.words.do_verbs")]:
            if verb not in part.lower():
                continue
            found = re.search(rf"(?<![\w'’]){re.escape(verb)}(?=\s+\S+\s+\S)", part.lower())
            if found is None or not found.start():
                continue
            before = part[: found.start()]
            if len(before.split()) < 2 or self.read(before, lang).action is not None:
                continue
            told = verb not in does and self.telling(before, lang)
            if told or self.remark(before, lang, before=True):
                return [before.strip(), part[found.start() :]]
        return [part]

    def screen_way(self, text: str, lang: str) -> str:
        """A sunscreen goes in and out, and up is in: "haal het zonnescherm in", "roll up the
        awning". Said with the word for a curtain, so the rest is read as always (E6.5)."""
        best: tuple[int, int, int, str] | None = None
        small = "|".join(map(re.escape, self.words(lang, "orb.words.small")))
        for key, says in (
            ("orb.words.screen_in", "orb.words.screen_shut"),
            ("orb.words.screen_out", "orb.words.screen_open"),
        ):
            for phrase in self.words(lang, key):
                verb, split, last = phrase.rpartition("…")
                last = rf"(?<![\w'’])({re.escape(last.strip())})(?![\w'’])"
                if split:  # only where the sentence, or this part of it, ends
                    last += rf"(?=(?:\s+(?:{small}))*\s*(?:[,;.!?]|$))"
                if verb.strip():
                    last = rf"(?<![\w'’]){re.escape(verb.strip())}(?![\w'’]).*?{last}"
                found = re.search(last, text, flags=re.IGNORECASE)
                if found is not None and (best is None or len(phrase) > best[0]):
                    word = self.words(lang, says)[0]
                    best = (len(phrase), *found.span(1), word)
        return text if best is None else text[: best[1]] + best[3] + text[best[2] :]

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
                    intent.shut_by = intent.value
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
        if (word := self._quits(t, lang)) is not None:
            return word
        clock = _CLOCK.search(rest.lower())
        return clock.group().strip() if clock is not None else None

    def _quits(self, t: str, lang: str) -> str | None:
        """ "Stop met het licht uitdoen", "hör auf, das Licht auszumachen": the opposite of it."""
        t = _CALLED.sub("", t)
        for word in self.words(lang, "orb.words.quit"):
            first, _, last = word.partition(" … ")  # "hou nou eens op met"
            between = rf"\s(?:\S+\s){{0,3}}{re.escape(last)}(?!\w)"
            if _starts(t, [word]) or (last and re.match(re.escape(first) + between, t)):
                return first
        for word in self.words(lang, "orb.words.stop"):
            if _starts(t, [word]):
                rest = t[len(word) :]
                does = [w for a in ("on", "off") for w in self.words(lang, f"orb.words.{a}")]
                return word if _first(rest, does) else None
        return None

    def loose_number(self, rest: str, lang: str) -> str | None:
        """A number that says nothing she understands: "om 7", "lamp 2", "op 19 graden om 7"."""
        to = self.words(lang, "orb.words.to")
        for number in _NUMBER.finditer(rest.lower()):
            before = rest.lower()[: number.start()].rstrip()
            if number.group(2) or any(before == w or before.endswith(f" {w}") for w in to):
                continue
            return number.group(1)
        return None

    def left(self, rest: str, lang: str) -> list[str]:
        """The words of a sentence that are not those of a command itself: what it is about."""
        t = normalise(rest)
        for key in _OF_A_COMMAND:
            t = _without(t, self.words(lang, f"orb.words.{key}"))
        for unit in (
            "graden",
            "graad",
            "graadje",
            "graadjes",
            "procent",
            "degrees",
            "degree",
            "percent",
            "grad",
        ):
            t = re.sub(rf"(?<!\w){unit}(?!\w)", " ", t)
        for unit in ("degrés", "degré", "pour cent", "pourcent", "prozent", "c", "f"):
            t = re.sub(rf"(?<!\w){unit}(?!\w)", " ", t)
        return _WORDS.findall(t)

    def unknown(self, rest: str, lang: str) -> str | None:
        """What a command is about that is nothing she knows: "de koelkast". Before, "Zet de
        koelkast in de keuken uit" put out the lamp there."""
        left = self.left(rest, lang)
        return " ".join(left[:3]) if left else None

    def exception(self, text: str, lang: str) -> str | None:
        """ "Alle lampen uit maar de keuken": what comes after "maar" says no action of its own,
        or another one ("maar laat de gang maar aan"), so it is what has to stay as it is. "Doe
        het licht maar uit in de keuken" is no such."""
        for word in self.words(lang, "orb.words.contrast"):
            for found in re.finditer(rf"(?<![\w']){re.escape(word)}(?![\w'])", text.lower()):
                before, after = text[: found.start()], text[found.end() :]
                first, then = self.read(before, lang).action, self.read(after, lang).action
                about = self.left(after, lang) or self.floor_words(after, lang) != (False, False)
                if first and about and (then is None or then != first):
                    return word
        return None

    def has(self, text: str, lang: str, words: str) -> bool:
        """One of these words is in it, as a whole word."""
        return _first(normalise(text), self.words(lang, words)) is not None

    def asks(self, text: str, lang: str) -> bool:
        """A question: "wanneer gaan we op vakantie", "komt er oppas?" – not a polite command."""
        t = _CALLED.sub("", normalise(text))
        if self._may(t, lang) is not None:
            return False
        if _starts(t, [*self._polite(lang), *self.words(lang, "orb.words.do_verbs")]):
            return False
        parts = [_CALLED.sub("", normalise(part)) for part in _PARTS.split(text)]
        first = next((part for part in parts if len(part.split()) > 1), t)  # "kom, we gaan eten"
        asked = _starts(first, self.words(lang, "orb.words.question"))
        return asked or text.strip().endswith("?")

    def denied(self, text: str, phrase: str, lang: str) -> bool:
        """ "Niet" where these words are said: "zet dat niet terug" – not "dat was niet goed, zet
        dat terug", also not without the comma, as speech is written down."""
        parts = [normalise(part) for part in _PARTS.split(text)]
        parts = [part for part in parts if _has(part, phrase)] or [normalise(text)]
        no = self.words(lang, "talk.words.not")
        verbs = self.words(lang, "orb.words.do_verbs")
        for part in parts:
            before, _, after = part.partition(phrase)
            if _starts(phrase, verbs) and _first(" ".join(before.split()[-1:]), no) is None:
                before = ""  # "dat was niet goed zet dat terug"
            if _first(f"{before} {after}", no) is not None:
                return True
        return False

    def of_today(self, text: str, lang: str) -> bool:
        """What someone says about today or tomorrow: "ik ben ziek" – not "ben je ziek?", "ik ben
        niet ziek", "gisteren was ik ziek" or "mijn collega is ziek"."""
        no = [*self.words(lang, "talk.words.not"), *self.words(lang, "orb.words.past")]
        no += self.words(lang, "orb.words.elsewhere")
        return not self.asks(text, lang) and _first(normalise(text), no) is None

    def of_us(self, text: str, phrases: list[str], names: list[str], lang: str) -> bool:
        """Whether "ziek" or "vrij" is about who lives here: "ik ben morgen vrij", "onze dochter
        is ziek" – not "de hond is ziek", "de badkamer is vrij" or "ik word ziek van die herrie"
        (E3.43). ``phrases``: the words for such a day; ``names``: who lives here."""
        phrases = sorted(phrases, key=len, reverse=True)
        for part in _PARTS.split(self.without_manners(text, lang)):
            t = _CALLED.sub("", normalise(part))
            if _first(t, phrases) is None:
                continue
            t = _without(_without(t, phrases), [*self.words(lang, "orb.words.day"), *names])
            if not self.left(t, lang):
                return True
        return False

    def now(self, text: str, phrases: list[str], lang: str, mode: str | None = None) -> bool:
        """Whether a moment or a house mode is really said, and for now (E10.43): "we gaan op
        vakantie", "tijd om te lezen". Not in a question, not with "niet" or "morgen", not about
        yesterday or about someone else, not when it only talks about it ("het eten is lekker",
        "ik moet nog koken"), and not when there is more in it than she understands.
        ``phrases``: the words that name it, and the names of rooms; ``mode``: what the house
        mode is called, or None for a moment."""
        text = self.without_manners(text, lang)
        if self.asks(text, lang):
            return False
        phrases = sorted(phrases, key=len, reverse=True)
        parts = [_CALLED.sub("", normalise(part)) for part in _PARTS.split(text)]
        mine = [i for i, part in enumerate(parts) if _first(part, phrases)]
        asks = self.words(lang, "orb.words.question")
        if not mine or any(_starts(parts[i], asks) for i in mine):
            return False  # "eh bien, quel film"
        for part in parts[mine[-1] + 1 :]:  # "Hoera, film": only what follows says more about it
            if self.left(part, lang) and not self.remark(part, lang):
                return False
        whole = " ".join(_without(part, phrases) for part in parts)
        no = [*self.words(lang, "orb.words.past"), *self.words(lang, "orb.words.others")]
        no += self.words(lang, "orb.words.talk")
        if _first(whole, no) or self.held(whole, lang) or self.loose_number(whole, lang):
            return False
        for i in mine:
            if self._told(parts[i], phrases, lang) or self._wished(parts[i], phrases, lang, mode):
                return False
        t = " ".join(_without(parts[i], phrases) for i in mine)
        if mode is None:
            quits = _first(t, self.words(lang, "talk.words.pause"))
            if quits or self.read(t, lang).action in ("off", "stop", "close"):
                return False  # "stop de film", "film uit", "pauzeer de film"
        t = _without(
            t, [*self.words(lang, "orb.words.begin"), *self.words(lang, "orb.words.start")]
        )
        if mode is not None:  # "haal de vakantiestand eraf", "we zijn terug van vakantie"
            t = _without(
                t, [*self.words(lang, "orb.words.end"), *self.words(lang, "orb.words.away")]
            )
        return not self.left(t, lang)

    def _told(self, part: str, phrases: list[str], lang: str) -> bool:
        """It says how it is: "de film is uit", "het is hier gezellig", "we gaan zo eten"."""
        phrase = _first(part, phrases) or ""
        before, _, after = (one.strip() for one in part.partition(phrase))
        tells = self.words(lang, "orb.words.tells")
        if _starts(after, tells) and not _first(after, self.words(lang, "orb.words.here")):
            return True
        if _starts(before, self.words(lang, "orb.words.it_is")):
            return not any(w in part for w in self.words(lang, "orb.words.occasion"))
        around = f"{' '.join(before.split()[1:])} | {after}"  # "zo, we gaan eten" is now
        return _first(around, self.words(lang, "orb.words.soon")) is not None

    def _wished(self, part: str, phrases: list[str], lang: str, mode: str | None) -> bool:
        """It asks for nothing to start: "kun je koken?", "ik wil op vakantie"."""
        rest = _without(part, phrases)
        starts = [*self.words(lang, "orb.words.start"), *self.words(lang, "orb.words.do_verbs")]
        starts += [w for a in ("on", "off") for w in self.words(lang, f"orb.words.{a}")]
        polite = _starts(part, self._polite(lang))
        wish = mode is not None and _first(rest, self.words(lang, "orb.words.wish")) is not None
        if mode is not None and _has(part, normalise(mode)):
            polite = wish = False  # "de vakantiestand graag"
        return (polite or wish) and _first(rest, starts) is None

    def paused(self, text: str, phrase: str, more: list[str], lang: str) -> bool:
        """Whether "pauze" or "ga verder" is about HouseMind: "pauzeer een uur" – not "pauzeer de
        muziek", "in de pauze eten we" or "de pauze is voorbij" (E10.43). ``more``: the words for
        a part of the house that can be paused by itself."""
        t = _CALLED.sub("", normalise(self.without_manners(text, lang)))
        own = _starts(t, self.words(lang, "orb.words.i_we"))
        if own and _first(t, self.words(lang, "orb.words.wish")) is None:
            return False  # "ik neem even pauze"
        if _first(t, self.words(lang, "orb.words.ours")):
            return False  # "tijd voor pauze"
        if _first(_without(t, [phrase]), self.words(lang, "orb.words.tells")):
            return False  # "ik heb pauze"
        t = _ELIDED.sub(r"\1 ", t)  # "mets l'éclairage en pause"
        t = _without(t, [phrase, *more, *self.words(lang, "orb.words.hold")])
        t = _without(
            t, [*self.words(lang, "orb.words.begin"), *self.words(lang, "orb.words.start")]
        )
        return not self.left(_NUMBER.sub(" ", t), lang)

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
        # "De lamp boven het aanrecht" is no floor, "doe boven het licht uit" is.
        near = "|".join(map(re.escape, self.words(lang, "orb.words.near")))
        articles = "|".join(map(re.escape, self.words(lang, "orb.words.article")))
        for found in re.finditer(rf"(?<![\w'])(?:{near})\s+(?:{articles})\s*([\w'’-]+)", t):
            if not self.kinds(found.group(1), lang):
                t = t.replace(found.group(), " ")
        down = _first(t, self.words(lang, "orb.words.downstairs")) is not None
        up = _first(t, self.words(lang, "orb.words.upstairs")) is not None
        return down, up
