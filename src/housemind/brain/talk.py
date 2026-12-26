"""Conversation without AI (H8.2, E10.15): fixed questions and commands from the language files.

The words live in ``talk.words.*`` (comma separated), so a new language needs no code. House
rules are recognised by their first word ("never" …) and always read back before saving.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from housemind.core.model import HouseModel
from housemind.i18n.catalog import Languages

# Order matters: "why not" before "why", a house rule before everything else.
# Intents that do something; a question about them ("how does …") never does it.
ACTIONS = {"charge", "battery", "undo", "pause", "resume", "vacation", "guests", "home_again"}
INTENTS = (
    "erase",  # never on a spoken command: she says where it is (E13.17)
    "vacation",  # the house modes by voice (E3.40)
    "guests",
    "home_again",
    "battery",  # the home battery and the car: she explains and gives a tip (E8.5)
    "charge",
    "name",
    "why_not",
    "why",
    "undo",
    "pause",
    "resume",
    "status",
    "help",
)
# The kinds of device Vesta controls by kind ("het licht", "de rolluiken"), by their function
# (design 51): words per kind in orb.kinds.<function>.
KINDS = ("lamp", "cover", "room_climate", "fan", "player", "appliance_start", "vacuum", "lock")
_TIME = re.compile(r"(?<!\d)([01]?\d|2[0-3])(?:[:.]([0-5]\d))?(?!\d|\s*%)")
_PCT = re.compile(r"(\d{2,3})\s*%")


def _words(languages: Languages, lang: str, key: str) -> list[str]:
    raw = languages.text(lang, key)
    if raw == key:
        return []
    return [w.strip().lower() for w in raw.split(",") if w.strip()]


def normalise(text: str) -> str:
    return " ".join(re.sub(r"[?!.,;]+", " ", text.lower()).split())


# Scripts without spaces between the words, or with the ending written on: a name in them is
# looked for anywhere.
_NO_SPACES = re.compile(r"[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_LONG_NAME = 5  # letters: only a longer room name may be the start of a longer word
# What stands between the two parts of one word: "keuken-lamp", "Küchenlampe", "stationslicht".
_JOINTS = ("", "-", "s", "n", "en", "es", "e")
# More than one, or a small one: "vloerlampen", "bureaulampje", "Stehlampen", "lampadaires".
_ENDINGS = "(?:'?s|es|n|en|er|x|jes?|tjes?|pjes?|chen|lein)?"
ROOM_ENDINGS = "(?:['’]?s|es|je|tje|pje|chen|lein)?"


def name_in(
    text: str, name: str, room: bool = False, loose: bool = False, kinds: Iterable[str] = ()
) -> re.Match[str] | None:
    """Where a sentence names something of the house: only as a word of its own (E10.43), a
    longer name also as more than one or a small one. "Hallo" is not the hall, and "half elf"
    neither. ``room``: with a genitive or as a small one ("des Wohnzimmers", "het kantoortje"),
    but "de slaapkamers" is not one of them; ``loose``: also a long room name at the start of a
    longer word, for a question about "het keukenraam"; ``kinds``: also with a word for its kind
    written on, "Kerstboom" in "kerstboomverlichting". Both come in through ``normalise``."""
    if len(name) < 2:
        return None
    said = re.escape(name)
    if _NO_SPACES.search(name):
        return re.search(said, text)
    ending = "" if len(name) < _LONG_NAME else ROOM_ENDINGS if room else _ENDINGS
    found = re.search(rf"(?<!\w){said}{ending}(?!\w)", text)
    if found is None and len(name) >= _LONG_NAME and (tails := [re.escape(k) for k in kinds]):
        joints = "|".join(_JOINTS)
        found = re.search(rf"(?<!\w){said}(?:{joints})(?:{'|'.join(tails)})(?!\w)", text)
    if found is None and loose and len(name) >= _LONG_NAME:
        found = re.search(rf"(?<!\w){said}", text)
    return found


def kind_words(languages: Languages, lang: str) -> set[str]:
    """The everyday words for the devices Vesta controls: licht, lamp, gordijnen …"""
    return {w for kind in KINDS for w in _words(languages, lang, f"orb.kinds.{kind}")}


def apart(text: str, rooms: Iterable[str], kinds: set[str], keep: Iterable[str] = ()) -> str:
    """One word for a room and a device taken apart: "keukenlamp" is "keuken lamp" (E10.43).
    Only when both halves are known, and never a word that is a name itself (``keep``): what
    she does not know stays a word she does not know."""
    names = sorted({normalise(r) for r in rooms if r}, key=len, reverse=True)
    whole = {*names, *kinds, *keep}

    def split(found: re.Match[str]) -> str:
        word = found.group().lower()
        if word in whole:
            return found.group()
        for name in names:
            if len(name) < 2 or not word.startswith(name):
                continue
            rest = word[len(name) :]
            for joint in _JOINTS:
                if rest.startswith(joint) and rest[len(joint) :] in kinds:
                    return f"{name} {rest[len(joint) :]}"
        return found.group()

    return re.sub(r"[\w'’-]+", split, text)


def area_named(text: str, model: HouseModel) -> str | None:
    """The room a sentence names: the longest name that is a word of its own, or else a long
    name at the start of a longer word ("keukendeur")."""
    t = normalise(text)
    areas = sorted(model.areas.values(), key=lambda a: -len(a.name))
    for loose in (False, True):
        for area in areas:
            if name_in(t, normalise(area.name), room=True, loose=loose) is not None:
                return area.id
    return None


def intent(text: str, lang: str, languages: Languages) -> str | None:
    return said_as(text, lang, languages)[0]


def said_as(text: str, lang: str, languages: Languages) -> tuple[str | None, str]:
    """What someone wants from HouseMind itself, and the words that said so."""
    t = normalise(text)
    if not t:
        return None, ""
    never = _words(languages, lang, "rules.words.never")
    if any(t.startswith(w + " ") for w in never):
        return "rule", ""
    # "Hoe werkt de pauze?" is a question about it, never the thing itself.
    explaining = any(
        re.search(rf"(?<!\w){re.escape(w)}(?!\w)", t)
        for w in _words(languages, lang, "talk.words.explain")
    )
    for name in INTENTS:
        if explaining and name in ACTIONS:
            continue
        for word in _words(languages, lang, f"talk.words.{name}"):
            if not re.search(rf"(?<!\w){re.escape(word)}(?!\w)", t):
                continue
            if name == "why" and len(t.split()) > len(word.split()) + 3:
                continue  # "Waarom werkt mijn microfoon niet?" asks about something else
            return name, word
    return None, ""


def charge_wish(text: str, lang: str, languages: Languages) -> tuple[tuple[int, int] | None, float]:
    """A time (hour, minute) and a percentage from "charge the car full by 7:00"."""
    t = normalise(text.replace("%", " %"))
    pct = 100.0
    match = _PCT.search(t)
    if match:
        pct = max(10.0, min(100.0, float(match.group(1))))
    elif not any(
        re.search(rf"(?<!\w){re.escape(w)}(?!\w)", t)
        for w in _words(languages, lang, "talk.words.full")
    ):
        pct = 0.0  # no amount said: the usual target
    clock = _TIME.search(text)
    when = (int(clock.group(1)), int(clock.group(2) or 0)) if clock else None
    return when, pct


def find_target(text: str, model: HouseModel) -> tuple[str | None, str | None]:
    """A device or room named in the text: (entity_id, area_id)."""
    t = normalise(text)
    for entity in sorted(model.entities.values(), key=lambda e: -len(e.name or "")):
        if entity.name and name_in(t, normalise(entity.name)) is not None:
            return entity.entity_id, entity.area_id
    return None, area_named(text, model)


def part_named(text: str, lang: str, languages: Languages) -> str | None:
    """A part of the house named in the text ("pauzeer de verlichting"): lighting, covers …"""
    t = normalise(text)
    for part in PARTS:
        for word in _words(languages, lang, f"talk.know.part.{part}"):
            if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", t):
                return part
    return None


def answer_word(text: str, lang: str, languages: Languages) -> str | None:
    """A short answer to her question: "yes", "no" or "not_now" (also through Assist)."""
    t = normalise(text)
    if not t:
        return None
    for phrase in _words(languages, lang, "talk.words.not_now"):
        if t == phrase or t.startswith(phrase + " "):
            return "not_now"
    first = t.split()[0]
    for kind in ("yes", "no"):
        words = {
            w for phrase in _words(languages, lang, f"talk.words.{kind}") for w in phrase.split()
        }
        if first in words and len(t.split()) <= 4:
            return kind
    return None


# The parts one can pause by voice (E4.33).
PARTS = (
    "lighting",
    "covers",
    "climate",
    "air",
    "energy",
    "water",
    "media",
    "cleaning",
    "garden",
    "household",
)
