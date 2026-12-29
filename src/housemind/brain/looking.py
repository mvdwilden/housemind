"""Looking at a camera in the phone app (E11.61, E11.67; design 179.6, 182).

Which cameras there are, what each is called, who may look at which now, and which one somebody
asks for in their own words: "laat de oprit zien", "wie staat er voor de deur?". That last is
read from the words in the language files and the rooms and cameras of this house, without an AI,
and only when nothing else is in the sentence (B-754).

HouseMind itself never looks at a picture and keeps none (E9.19).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from housemind.brain.notify import camera_key
from housemind.brain.talk import normalise
from housemind.world.house_mode import HouseMode

if TYPE_CHECKING:
    from housemind.runtime import HouseMind

# French: the article written on to its word ("l'allée"), so a room is found after it.
_ELIDED = re.compile(r"(?<![\w'’])([ld]['’])(?=\w)")
NAMES_SHOWN = 6  # so many cameras are named when there is none where somebody asked


@dataclass(frozen=True, slots=True)
class Camera:
    entity_id: str
    key: str  # a number that says nothing: the app gets no ids of Home Assistant (E11.59)
    name: str
    area_id: str | None
    outside: bool
    bell: bool  # the camera of a doorbell itself
    works: bool


def key_of(hm: HouseMind, entity_id: str) -> str:
    assert hm.router is not None
    return camera_key(hm.router.signer, {"url": f"entityId:{entity_id}"})


def cameras(hm: HouseMind) -> list[Camera]:
    """Every camera of the house, that of the doorbell first. One of which HouseMind does not
    know that it hangs outside, counts as inside; the camera of a doorbell hangs outside, also
    when Home Assistant has the doorbell in the hall (B-750)."""
    if hm.world is None or hm.cameras is None or hm.router is None:
        return []
    bells = hm.cameras.bells()
    names = _names(hm)
    found = []
    for entity in hm.cameras.places():
        area = hm.model.area_of(entity.entity_id)
        state = hm.world.states.get(entity.entity_id)
        bell = entity.entity_id in bells
        found.append(
            Camera(
                entity.entity_id,
                key_of(hm, entity.entity_id),
                names.get(entity.entity_id) or (area.name if area else ""),
                area.id if area else None,
                bell or (area is not None and hm.area_roles.get(area.id) == "outside"),
                bell,
                state is not None and state.available,
            )
        )
    return sorted(found, key=lambda c: not c.bell)


def _names(hm: HouseMind) -> dict[str, str]:
    """What people call them: "Oprit", not "A1234 Oprit High resolution channel". The name of
    the camera's device, when its own name only adds which stream it is, without a number that
    several cameras begin with."""
    assert hm.cameras is not None
    names = {}
    for entity in hm.cameras.places():
        device = hm.model.devices.get(entity.device_id or "")
        name = entity.name or ""
        if device is not None and device.name and name.lower().startswith(device.name.lower()):
            name = device.name
        names[entity.entity_id] = name
    first = Counter(n.split()[0] for n in names.values() if len(n.split()) > 1)
    for entity_id, name in names.items():
        word, _, rest = name.partition(" ")
        if rest.strip() and first[word] > 1 and any(c.isdigit() for c in word):
            names[entity_id] = rest.strip()[:1].upper() + rest.strip()[1:]
    return names


def inside_too(hm: HouseMind, admin: bool) -> bool:
    """Inside only an administrator, while everyone is away or the alarm goes off."""
    assert hm.world is not None
    nobody = hm.world.modes.mode in (HouseMode.AWAY, HouseMode.VACATION)
    return admin and (nobody or bool(hm.security.going))


def may_see(hm: HouseMind, admin: bool) -> list[Camera]:
    """The cameras this person may look at now."""
    found = cameras(hm)
    inside = bool(found) and inside_too(hm, admin)
    return [c for c in found if c.works and (c.outside or inside)]


# -- asked for in words ------------------------------------------------------------------------


def _plain(text: str) -> str:
    return _ELIDED.sub(r"\1 ", normalise(text))


def _take(text: str, words: list[str]) -> tuple[str, bool]:
    """The text without these words, and whether one was in it. "laat … zien": both halves."""
    found = False
    for word in words:
        if "…" in word:
            first, last = (re.escape(part.strip()) for part in word.split("…"))
            new = re.sub(rf"(?<![\w']){first}(?![\w'])(.*)\s{last}(?![\w'])", r" \1 ", text)
        else:
            ends = "" if word[-1] in "'’" else r"(?![\w'])"
            new = re.sub(rf"(?<![\w']){re.escape(word)}{ends}", " ", text)
        if new != text:
            found, text = True, " ".join(new.split())
    return text, found


@dataclass(frozen=True, slots=True)
class Wanted:
    cameras: list[Camera]  # none: there is no camera there
    at_door: bool = False  # "wie staat er voor de deur?": also a question of its own


def asked_for(hm: HouseMind, text: str, lang: str, admin: bool = True) -> Wanted | None:
    """The cameras somebody wants to see, or None: the sentence is about something else. Whoever is
    no administrator only hears of cameras outside: one inside is as if it is not there."""
    understanding = hm.orb.understanding

    # "Tuincamera", "Einfahrtkamera": the same as with a space. The word itself is the first one.
    itself = _plain(hm.languages.text(lang, "orb.words.camera").split(",")[0])
    joined = re.compile(rf"(?<=\w)(?={re.escape(itself)})")

    def plain(what: str) -> str:
        return joined.sub(" ", _plain(what))

    def words(key: str) -> list[str]:
        found = understanding.words(lang, f"orb.words.{key}")
        return [joined.sub(" ", _ELIDED.sub(r"\1 ", w)) for w in found]

    def called(name: str) -> list[str]:
        return [name, f"{name}s"] if name else []  # "Einfahrtskamera"

    rest = plain(text)
    all_of_it = [*words("at_door"), *words("camera"), *words("show")]
    if not any(_take(rest, [word])[1] for word in all_of_it):
        return None  # nearly every sentence: nothing more to do
    rest, at_door = _take(rest, words("at_door"))
    there = [c for c in cameras(hm) if admin or c.outside]
    # First what things are called here: a camera "Street view", a room "Voordeur".
    named: list[Camera] = []
    by_name = False  # "Tuin camera", a whole name that says camera itself
    for camera in sorted(there, key=lambda c: -len(c.name)):
        whole = plain(camera.name)
        bare, of_itself = _take(whole, words("camera"))
        rest, entirely = _take(rest, [whole] if whole else [])
        rest, found = _take(rest, called(bare))
        by_name = by_name or (entirely and of_itself)
        named += [camera] if found or entirely else []
    in_rooms: list[Camera] = []
    in_a_room = False
    for area in sorted(hm.model.areas.values(), key=lambda a: -len(a.name)):
        rest, found = _take(rest, called(plain(area.name)))
        if found:
            in_a_room = True
            in_rooms += [c for c in there if c.area_id == area.id]
    rest, shows = _take(rest, words("show"))
    _, says_camera = _take(rest, words("camera"))
    says_camera = says_camera or by_name
    rest, says_bell = _take(rest, words("bell"))  # first: "deurcamera" is the bell's
    rest, _ = _take(rest, words("camera"))
    rest, outside = _take(rest, words("outside"))
    if not (at_door or says_camera or shows):
        return None
    for key in ("look_fill", "courtesy", "polite", "greeting"):
        rest, _ = _take(rest, words(key))
    rest, _ = _take(rest, [hm.vesta_name(lang).lower(), "housemind"])
    if rest:
        return None
    if at_door or says_bell:
        bells = [c for c in there if c.bell]
        found_ = bells or named or in_rooms
        if not found_ and not at_door and not in_a_room:
            found_ = [c for c in there if c.outside]
        return Wanted(found_, at_door)
    if named:
        return Wanted(named)
    if in_a_room:
        # "Laat de keuken zien" without a camera there is not about a camera.
        return Wanted(in_rooms) if in_rooms or says_camera else None
    if outside:
        return Wanted([c for c in there if c.outside])
    return Wanted(there) if says_camera else None


def answer(
    hm: HouseMind, text: str, lang: str, user_id: str | None, channel: str
) -> dict[str, Any] | None:
    """What she says when somebody wants to see a camera, with the camera when they may; None
    when the sentence is about something else."""
    person = hm._person(user_id)
    admin = person is not None and person.is_admin
    wanted = asked_for(hm, text, lang, admin)
    if wanted is None:
        return None

    def said(key: str, **values: Any) -> dict[str, Any]:
        return {"text": hm.languages.text(lang, f"phone.camera.{key}", **values)}

    if channel != "phone":
        # Who stands at the door is a question like any other there; and a house in which nobody
        # uses the app has nothing to be sent to.
        if wanted.at_door or not hm.chat.anybody():
            return None
        return said("where") if cameras(hm) else said("none")
    open_now = may_see(hm, admin)
    for camera in wanted.cameras:
        if camera in open_now:
            return {**said("here", name=camera.name), "camera": camera.key}
    if not wanted.cameras:
        names = ", ".join(c.name for c in open_now[:NAMES_SHOWN])
        return said("not_there", names=names) if names else said("none")
    if all(c.outside for c in wanted.cameras) or inside_too(hm, admin):
        return said("silent", name=wanted.cameras[0].name)
    return said("inside")
