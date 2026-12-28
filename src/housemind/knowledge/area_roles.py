"""Area roles from area names, in any loaded language (E3.23).

Without AI the role comes from words in the language files; an administrator can change it
from level 3 (stored in the database). Unknown names get the neutral role "other".
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from housemind.core.model import Area
from housemind.i18n.catalog import Languages
from housemind.knowledge.words import plain

ROLE_ORDER = (
    "child_bedroom",
    "guest_room",
    "bedroom",
    "bathroom",
    "toilet",
    "kitchen",
    "dining",
    "living",
    "hall",
    "office",
    "utility",
    "garage",
    "outside",
)
SLEEPING_ROLES = frozenset({"bedroom", "child_bedroom", "guest_room"})
# Rooms people pass through (E3.47): someone coming in is someone up, but nobody stays there
# for long – a presence sensor that keeps seeing "someone" there at night is no one up.
PASSING_ROLES = frozenset({"hall"})


# Whose bathroom it is says less than that it is one: "Guest Bathroom", "Kids Toilet", "Hall
# Bathroom" and "Master Bath" are where people go at night (E5.12), not rooms people sleep in.
WET_ROLES = frozenset({"bathroom", "toilet"})

WHOLE = "="  # in front of a word that counts only as a whole word
AND = "and"  # not a role: "slaapkamer en badkamer" is first of all a bedroom
WITH = "with"  # not a role: what comes after it only belongs to the room ("met badkamer")
INDOORS = "indoors"  # not a role: names of rooms inside that carry an outside word


def role_words(languages: Languages) -> dict[str, list[str]]:
    """The words of the languages HouseMind speaks, then those of ``knowledge/rooms.yaml``."""
    words: dict[str, list[str]] = {role: [] for role in ROLE_ORDER}
    for texts in languages.languages.values():
        for role in ROLE_ORDER:
            raw = texts.get(f"area_roles.{role}")
            if raw:
                words[role].extend(w.strip().lower() for w in raw.split(",") if w.strip())
    for role in ROLE_ORDER:
        own = set(words[role])
        words[role] += [WHOLE + w for w in languages.rooms.get(role, ()) if w not in own]
    for key in (WITH, AND):
        words[key] = [
            *(
                w.strip().lower()
                for texts in languages.languages.values()
                for w in (texts.get(f"area_roles.{key}") or "").split(",")
                if w.strip()
            ),
            *languages.rooms.get(key, ()),
        ]
    # A garden room and a conservatory are rooms people sit in, whatever their name begins or
    # ends with; what kind of room, HouseMind asks once (E3.23).
    inside: list[str] = []
    for texts in languages.languages.values():
        raw = texts.get("room_drawings.conservatory") or ""
        inside += [w.strip().lower() for w in raw.split(",") if w.strip()]
    words[INDOORS] = [w for w in inside if w not in words["outside"]]
    return words


COMPOUND_ROLES = frozenset({"outside", "garage"})
LONG = 6  # a word this long also counts at the end of a compound: "hoofdslaapkamer"
START = 4  # and one this long at the start: "trappenhuis" – but "den" is never "Dennenkamer"


@dataclass(frozen=True, slots=True, order=True)
class _Found:
    """How well a word fits: the whole word, the end of a compound (that says what the room
    is: "keukentuin" is a garden), then its start; and the longest word wins ("bijkeuken" is no
    kitchen)."""

    fit: int
    length: int
    order: int  # the role's place in ROLE_ORDER, the first first
    role: str


def _fit(word: str, token: str, role: str, whole: bool) -> int:
    if word == token:
        return 3
    if token.endswith(word) and (len(word) >= LONG or (role in COMPOUND_ROLES and not whole)):
        return 2
    if token.startswith(word) and len(word) >= (LONG if whole else START):
        return 1
    return 0


def _before(tokens: list[str], words: list[str], short: bool) -> list[str] | None:
    """The room itself in "Slaapkamer met badkamer" or "Bedroom ensuite"; None without such a
    word, or when it comes first. ``short``: a word of one letter counts – not in "Children's
    bathroom", where that letter is no word."""
    for raw in words:
        if len(raw) == 1 and not short:
            continue
        parts = plain(raw).split()
        for i in range(1, len(tokens) - len(parts) + 1):
            if parts and tokens[i : i + len(parts)] == parts:
                return tokens[:i]
    return None


def _role_of(name: str, words: dict[str, list[str]]) -> str | None:
    tokens = [re.sub(r"(?<=[^\W\d_])\d+$", "", t) for t in plain(name).split()]
    short = re.search(r"['’`]|_", name) is None
    room = _before(tokens, words.get(WITH, []), short)
    if room is not None and (role := _role_of(" ".join(room), words)) is not None:
        return role
    signs = re.search(r"\w\s*[/&+]\s*(?=\w)", name)
    both = _before(tokens, words.get(AND, []), short) or (
        plain(name[: signs.end()]).split() if signs is not None else None
    )
    if both is not None and _role_of(" ".join(both), words) == "bedroom":
        return "bedroom"
    best: dict[int, _Found] = {}  # per word of the name

    def found(place: range, fit: int, length: int, role: str) -> None:
        one = _Found(fit, length, -ROLE_ORDER.index(role), role)
        for i in place:
            if i not in best or best[i] < one:
                best[i] = one

    for role in ROLE_ORDER:
        for raw in words.get(role, ()):
            whole = raw.startswith(WHOLE)
            parts = plain(raw).split()
            if len(parts) == 1:
                for i, token in enumerate(tokens):
                    if fit := _fit(parts[0], token, role, whole):
                        found(range(i, i + 1), fit, len(parts[0]), role)
                continue
            for i in range(len(tokens) - len(parts) + 1):
                here = tokens[i : i + len(parts)]
                if here[:-1] == parts[:-1] and here[-1].startswith(parts[-1]) and parts:
                    # Several words together say more than each on its own: "salle de bain".
                    found(range(i, i + len(parts)), 4, len(plain(raw)), role)
    if (name_ := f" {' '.join(tokens)} ") and any(
        f" {plain(w)} " in name_ for w in words.get(INDOORS, ())
    ):
        best = {i: one for i, one in best.items() if one.role != "outside"}
    if not best:
        return None
    sure = max(one.fit for one in best.values())
    clear = {one.role for one in best.values() if one.fit >= min(sure, 3)}
    clear = clear & WET_ROLES or clear
    return next(role for role in ROLE_ORDER if role in clear)


def area_role(area: Area, words: dict[str, list[str]]) -> str:
    """From the name people gave the room; its id only when the name says nothing, for a room
    that was renamed keeps the id of its old name."""
    return _role_of(area.name, words) or _role_of(area.id, words) or "other"
