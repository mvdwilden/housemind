"""Which drawing a room gets on its card (E11.55): one of HouseMind's own, from what the house
already says – nobody is asked. It is only a picture: what HouseMind does in a room comes from
its role (E3.23), never from here.

In this order: the icon a person chose for the room in Home Assistant, when it speaks of one of
the special rooms ("mdi:piano"); the name of the room, with the words of every loaded language
("Muziekkamer"); its role; the icon once more, for a room whose name says nothing ("mdi:bed").
What is left gets ``other``: a friendly room without a purpose.

From the same words: what stands around the house in the living house (E11.54) – a garage, a
terrace, a garden.
"""

from __future__ import annotations

import re

from housemind.brain.icons import _pattern, from_ha
from housemind.core.model import Area
from housemind.i18n.catalog import Languages
from housemind.knowledge.area_roles import ROLE_ORDER

# The special rooms, in the order their words are tried: a wine cellar before a cellar. The same
# keys as the drawings in frontend/src/lib; ``child_bedroom`` is the playroom too.
ANYWHERE = frozenset({"other", "living", "office", "utility", "garage", "outside"})
PLAIN = frozenset({"other", "utility"})
OUTDOORS = frozenset({"other", "outside", "garage"})
SPECIAL: dict[str, frozenset[str]] = {  # the roles of a room whose name may say it
    "cinema": ANYWHERE,
    "games": ANYWHERE,
    "music": ANYWHERE,
    "library": ANYWHERE,
    "tv": ANYWHERE,
    "dressing": ANYWHERE,
    "hobby": ANYWHERE,
    "gym": ANYWHERE,
    "wellness": ANYWHERE,
    "pool": ANYWHERE,
    "bar": ANYWHERE,
    "calm": ANYWHERE,
    "pets": ANYWHERE,
    "practice": ANYWHERE,
    "velvet": ANYWHERE,
    "baby": ANYWHERE | {"child_bedroom", "bedroom"},
    "child_bedroom": ANYWHERE,
    "conservatory": ANYWHERE | {"dining"},
    "utility": PLAIN | {"kitchen"},  # "Bijkeuken": no kitchen
    "workshop": PLAIN | OUTDOORS,
    "terrace": OUTDOORS,
    "driveway": OUTDOORS,
    # Where a room is says less than what it is for: "Zolder badkamer" stays a bathroom.
    "technical": PLAIN,
    "pantry": PLAIN,
    "attic": PLAIN,
    "cellar": PLAIN,
}
KINDS = (*dict.fromkeys((*ROLE_ORDER, *SPECIAL, "other")),)

# The icons of Home Assistant (mdi) that speak of a special room; a name not listed loses its
# last part and is tried again ("guitar-acoustic" → "guitar").
HA_ICONS = {
    "piano": "music", "guitar": "music", "violin": "music", "music": "music",
    "theater": "cinema", "movie": "cinema", "popcorn": "cinema", "projector": "cinema",
    "television": "tv", "bookshelf": "library", "library": "library", "book": "library",
    "wardrobe": "dressing", "tshirt-crew": "dressing", "palette": "hobby", "brush": "hobby",
    "needle": "hobby", "dumbbell": "gym", "weight-lifter": "gym", "hot-tub": "wellness",
    "spa": "wellness", "pool": "pool", "swim": "pool", "controller": "games",
    "gamepad": "games", "billiards": "games", "bullseye-arrow": "games", "glass-cocktail": "bar",
    "glass-wine": "bar", "bottle-wine": "bar", "beer": "bar", "home-roof": "attic",
    "stairs-down": "cellar", "food-variant": "pantry", "package-variant": "pantry",
    "server": "technical", "meter-electric": "technical", "fuse": "technical",
    "hammer": "workshop", "tools": "workshop", "toolbox": "workshop", "saw-blade": "workshop",
    "greenhouse": "conservatory", "balcony": "terrace", "grill": "terrace",
    "road": "driveway", "baby": "baby", "teddy-bear": "child_bedroom",
    "toy-brick": "child_bedroom", "yoga": "calm", "meditation": "calm", "dog": "pets",
    "cat": "pets", "paw": "pets", "medical-bag": "practice", "handcuffs": "velvet",
}  # fmt: skip
# The icon of a plain room, for a room without a role: the set of E11.14 on the drawings.
ICON_ROLES = {
    "bed": "bedroom", "child": "child_bedroom", "bath": "bathroom", "toilet": "toilet",
    "kitchen": "kitchen", "dining": "dining", "sofa": "living", "hall": "hall",
    "office": "office", "washer": "utility", "garage_door": "garage", "outside": "outside",
}  # fmt: skip


# Around the house (E11.54): the words of ``house_outdoors.*``, which count at the start and at
# the end of a word ("Achtertuin").
OUTDOOR_PARTS = ("garage", "terrace", "garden")
OUTDOOR_WORDS = (*OUTDOOR_PARTS, "high")  # high: a balcony, a roof terrace – not on the ground
GARDEN_ICONS = re.compile(r"mdi:(flower|tree|pine-tree|grass|sprout|leaf|tulip|mower|robot-mower)")


def from_icon(icon: str | None) -> str | None:
    """The special room an icon of Home Assistant speaks of, or ``None``."""
    name = icon.split(":", 1)[1].lower() if icon and ":" in icon else ""
    while name:
        if name in HA_ICONS:
            return HA_ICONS[name]
        name = name.rpartition("-")[0]
    return None


def _words(languages: Languages, key: str) -> list[str]:
    """The words of every loaded language under one key."""
    found: set[str] = set()
    for texts in languages.languages.values():
        raw = texts.get(key)
        if isinstance(raw, str):
            found |= {w.strip().lower().replace("-", " ") for w in raw.split(",") if w.strip()}
    return sorted(found)


class RoomDrawings:
    """Chooses the drawing of a room; the words come from the language files
    (``room_drawings.*``), compiled once. Kept per room until what it depends on changes."""

    def __init__(self, languages: Languages) -> None:
        self.words: dict[str, re.Pattern[str]] = {}
        for kind in SPECIAL:
            found = _words(languages, f"room_drawings.{kind}")
            if found:
                self.words[kind] = re.compile("|".join(_pattern(w) for w in found))
        self.outside: dict[str, re.Pattern[str]] = {}
        for part in OUTDOOR_WORDS:
            found = _words(languages, f"house_outdoors.{part}")
            if found:
                parts = (rf"\b{re.escape(w)}|{re.escape(w)}\b" for w in found)
                self.outside[part] = re.compile("|".join(parts))
        self._kept: dict[tuple[object, ...], str] = {}
        self._parts: dict[tuple[object, ...], tuple[str, ...]] = {}

    def of(self, area: Area, role: str | None) -> str:
        key = (area.id, area.name, area.aliases, area.icon, role)
        kept = self._kept.get(key)
        if kept is None:
            if len(self._kept) > 1000:
                self._kept.clear()
            kept = self._kept[key] = self._choose(area, role or "other")
        return kept

    def _choose(self, area: Area, role: str) -> str:
        chosen = from_icon(area.icon)
        if chosen is not None:
            return chosen
        # The name first, the other names after it: "Muziekkamer", also called "Zolder".
        for name in (area.name, *area.aliases):
            text = name.replace("_", " ").replace("-", " ").lower()
            for kind, roles in SPECIAL.items():
                pattern = self.words.get(kind)
                if role in roles and pattern is not None and pattern.search(text):
                    return kind
        if role != "other":
            return role
        return ICON_ROLES.get(from_ha(area.icon) or "", "other")

    def outdoors(self, area: Area, role: str | None) -> tuple[str, ...]:
        """Which part of the living house this room is: ``garage``, ``terrace`` or ``garden`` –
        two for "Tuin en terras", none for a room indoors, a balcony or the driveway."""
        key = (area.id, area.name, area.aliases, area.icon, role)
        kept = self._parts.get(key)
        if kept is None:
            if len(self._parts) > 1000:
                self._parts.clear()
            kept = self._parts[key] = self._around(area, role or "other")
        return kept

    def _around(self, area: Area, role: str) -> tuple[str, ...]:
        if role not in OUTDOORS:
            return ()
        name = " ".join((area.name, *area.aliases)).replace("_", " ").replace("-", " ").lower()

        def says(part: str) -> bool:
            pattern = self.outside.get(part)
            return pattern is not None and pattern.search(name) is not None

        # A shed ("Schuur", "Tuinhuis") and a carport are no garage, a "Tuinkamer" is no garden –
        # but a "Garage met werkplaats" is a garage.
        kind = self.of(area, role)
        if says("garage") or (role == "garage" and kind not in ("workshop", "driveway")):
            return ("garage",)
        icon = area.icon or ""
        if role == "garage" or kind in ("workshop", "conservatory"):
            return ()
        if says("high"):
            return ()
        # The name goes before the icon: Home Assistant has no icon of a terrace, so a room called
        # that often has the one of a balcony.
        terrace = says("terrace") or (kind == "terrace" and not icon.startswith("mdi:balcony"))
        garden = says("garden") or (
            role == "outside" and not terrace and GARDEN_ICONS.match(icon) is not None
        )
        return tuple(p for p, found in (("terrace", terrace), ("garden", garden)) if found)
