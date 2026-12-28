"""What HouseMind knows of this moment and keeps over a restart or an update: who may still be in,
what people chose by hand, the fans it put on itself, vacation – and which device is which when
Home Assistant gives it another id. Written when it changed, read back at the start."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from housemind.brain.notify import (
    Kind,
)
from housemind.core.model import HouseModel
from housemind.memory import moving
from housemind.world.house_mode import HouseMode
from housemind.world.shower import SETTING as SHOWER_SIGHT
from housemind.world.shower import sight_from
from housemind.world.world import WorldState

if TYPE_CHECKING:
    from housemind.runtime import HouseMind

_LOGGER = logging.getLogger(__name__)

REPLACED_TOPIC = "replaced"


class Kept:
    def __init__(self, hm: HouseMind) -> None:
        self.hm = hm
        self.perhaps: dict[str, str] = {}  # old id → the new device perhaps in its place (E3.7)
        self._asked_about: list[str] | None = None  # None: a question may be open from before
        self._start_anew = False
        self._hands: dict[str, Any] = {}  # what people chose, as it is in the memory
        self._fans: list[str] = []  # the fans it put on itself, as written down (E7.4)
        self._mode: dict[str, Any] | None = None  # vacation or guests, kept (E3.40)
        self._lamps: dict[str, str] = {}  # when bedroom lamps went on, kept (E3.46)
        self._who_left: dict[str, datetime] = {}  # who may still be in, kept (E3.36)
        self._heads: dict[str, Any] | None = None  # how many are home, kept (E3.54)
        self._modes: dict[str, str] = {}  # how a heater was on before Vesta put it off
        self._sight: dict[str, int] = {}  # which sensors see a shower, kept (E3.37)

    async def follow_ids(self) -> None:
        """A device got another id in Home Assistant: what HouseMind keeps moves along, before
        anything of it is read (E3.7). Then it remembers the ids as they are now."""
        hm = self.hm
        if hm.safe_mode is not None:
            return
        before = dict(await hm.db.get_setting(moving.IDS) or {})
        now = moving.ids_of(hm.model.entities.values())
        ids = moving.moved(before, now)
        taken = await hm.db.get_setting(moving.REPLACED) or {}
        took_over = {old: new for old, new in taken.items() if new in hm.model.entities}
        if ids := {**took_over, **ids}:
            await hm.db.move_entities(ids)
            folder = hm.paths.data / "snapshots"
            await asyncio.to_thread(moving.move_in_files, folder, ids)
            _LOGGER.info("%s devices have another id in Home Assistant: moved along", len(ids))
        if (known := {**before, **now}) != before:
            await hm.db.set_setting(moving.IDS, known)
        if taken:
            await hm.db.set_setting(moving.REPLACED, None)
        await self.note_places(hm.model, took_over)

    async def note_places(self, model: HouseModel, over: dict[str, str] | None = None) -> None:
        """Which device is where, for one that may take the place of another (R3-P2-26): with the
        same name in the same room. ``over``: what moved already."""
        hm = self.hm
        raw = await hm.db.get_setting(moving.PLACES)
        today = hm.clock.now().date()
        found = moving.look(moving.places(raw), model, today)
        done = {*(over or {}), *(over or {}).values()}
        found = {n: p for n, p in found.items() if not (p.gone and p.entity_id in done)}
        if (kept := moving.dump_places(found)) != raw:
            await hm.db.set_setting(moving.PLACES, kept)
        no = await hm.db.get_setting(moving.NOT_REPLACED) or {}
        perhaps = {o: n for o, n in moving.replaced(found).items() if no.get(o) != n}
        self.perhaps = {o: n for o, n in perhaps.items() if await hm.db.keeps([o])}

    async def ask_replaced(self) -> None:
        """Is the new one what the old one was? Asked, never guessed: two plugs that are both
        called "Stekker" may feed a lamp and a freezer. One question for all of them."""
        hm = self.hm
        if hm.world is None:
            return
        if self._start_anew and hm.status.emergency is None and not hm.testing():
            self._start_anew = False
            hm.restart_requested.set()
        news = sorted(n for n in self.perhaps.values() if n in hm.model.entities)
        before = news if self._asked_about is None and news else self._asked_about
        if before != news and REPLACED_TOPIC in hm._raised:
            await hm._resolve(REPLACED_TOPIC)
        self._asked_about = news
        if not news or REPLACED_TOPIC in hm._raised:
            return
        await hm._raise(
            Kind.IMPORTANT,
            REPLACED_TOPIC,
            "notify.replaced",
            {"names": {"list": [hm.model.entities[n].name for n in news]}, "count": len(news)},
            hm.world.look(hm.clock.now()),
            concerns="admins",
            actions=(("yes", "notify.answer.yes"), ("no", "notify.answer.no")),
        )

    async def answer_replaced(self, yes: bool) -> None:
        """Yes: everything of the old ones moves along, at the start that follows at once (see
        ``follow_ids``) – not in the middle of an emergency or a test. No: they are something
        else, and it is not asked again."""
        hm = self.hm
        found, self.perhaps = self.perhaps, {}
        await hm._resolve(REPLACED_TOPIC)
        if not found:
            return
        key = moving.REPLACED if yes else moving.NOT_REPLACED
        await hm.db.set_setting(key, {**(await hm.db.get_setting(key) or {}), **found})
        self._start_anew = yes
        await self.ask_replaced()

    async def remember_house_mode(self, snapshot: WorldState) -> None:
        """Vacation and guests chosen by a person survive a restart (E3.40); once the house
        left them, nothing is kept. Away is kept with since when, so that a restart does not
        start the 24 hours before the heating goes lower again (E7.1), and with a 'no' to
        'Zijn jullie op vakantie?', so that it is not asked again (E10.32)."""
        hm = self.hm
        assert hm.world is not None
        modes = hm.world.modes
        chosen = modes.mode in (HouseMode.VACATION, HouseMode.AWAY) or (
            modes.mode is HouseMode.GUESTS and modes.manual
        )
        more: dict[str, Any] = {"declined": True} if modes.vacation_declined else {}
        if modes.said_empty:
            more["said"] = True  # people said that nobody is home (E3.36)
        if (residents := modes.chosen_with()) is not None:
            more["residents"] = residents
        value = (
            {"mode": modes.mode.value, "since": modes.since.isoformat(), **more}
            if chosen and modes.since is not None
            else None
        )
        if value != self._mode:
            self._mode = value
            await hm.db.set_setting("house_mode", value)

    async def restore_house_mode(self) -> None:
        hm = self.hm
        assert hm.world is not None
        raw = await hm.db.get_setting("house_mode")
        self._mode = raw if isinstance(raw, dict) else None
        if not self._mode:
            return
        try:
            mode = HouseMode(str(self._mode["mode"]))
            since = datetime.fromisoformat(str(self._mode["since"]))
        except (KeyError, ValueError):
            return
        residents = self._mode.get("residents")
        if mode is HouseMode.AWAY or isinstance(residents, int):
            # Away without anyone who chose it: the house goes on from there; whoever is home now
            # brings it back at the next look (E7.1). What a person chose stays theirs.
            said = bool(self._mode.get("said"))
            chosen = residents if isinstance(residents, int) else None
            hm.world.modes.restore(mode, since, said, chosen)
            hm.world.modes.vacation_declined = bool(self._mode.get("declined"))
            return
        hm.world.modes.set_manual(mode, since)

    async def remember_who_left(self) -> None:
        """Who may still be in, over a restart (E3.36); written at most every five minutes."""
        hm = self.hm
        assert hm.world is not None
        found, kept = hm.world.who_left(), self._who_left
        if found.keys() == kept.keys() and all(
            abs(at - kept[key]) < timedelta(minutes=5) for key, at in found.items()
        ):
            return
        self._who_left = found
        value = {key: at.isoformat() for key, at in found.items()}
        await hm.db.set_setting("who_left", value or None)

    async def restore_who_left(self) -> None:
        hm = self.hm
        assert hm.world is not None
        raw = await hm.db.get_setting("who_left")
        for key, at in (raw if isinstance(raw, dict) else {}).items():
            try:
                self._who_left[str(key)] = datetime.fromisoformat(str(at))
            except ValueError:
                continue
        hm.world.restore_who_left(self._who_left)

    async def remember_heads(self) -> None:
        """How many people are home, over a restart (E3.54): at night nobody is seen again who
        lies still. Written when the number changes, else at most every five minutes."""
        hm = self.hm
        assert hm.world is not None
        found, kept = hm.world.heads.kept(), self._heads
        if found is not None and kept is not None:
            same = found["seen"].keys() == kept["seen"].keys() and found["door"] == kept["door"]
            times = [datetime.fromisoformat(max(f["seen"].values())[0]) for f in (found, kept)]
            if same and abs(times[0] - times[1]) < timedelta(minutes=5):
                return
        if found != kept:
            self._heads = found
            await hm.db.set_setting("heads", found)

    async def restore_heads(self) -> None:
        hm = self.hm
        assert hm.world is not None
        hm.world.heads.restore(await hm.db.get_setting("heads"))
        self._heads = hm.world.heads.kept()

    async def remember_lamps(self) -> None:
        """When each bedroom lamp went on, so that a lamp that is always on stays known as such
        after a restart; lamps gone from Home Assistant are dropped (E3.46)."""
        hm = self.hm
        assert hm.world is not None
        kept = {
            entity_id: since.isoformat()
            for entity_id, since in hm.world.lamps_on_since.items()
            if entity_id in hm.model.entities
        }
        if kept != self._lamps:
            self._lamps = kept
            await hm.db.set_setting("lamps_on_since", kept)

    async def restore_lamps(self) -> None:
        hm = self.hm
        assert hm.world is not None
        raw = await hm.db.get_setting("lamps_on_since")
        for entity_id, since in (raw if isinstance(raw, dict) else {}).items():
            try:
                hm.world.lamps_on_since[str(entity_id)] = datetime.fromisoformat(str(since))
            except ValueError:
                continue
        self._lamps = {k: v.isoformat() for k, v in hm.world.lamps_on_since.items()}

    async def remember_hands(self) -> None:
        """What people chose themselves and until when HouseMind keeps off it (E4.17): an update
        or a restart in between must not turn a thermostat or a curtain back (audit P2-07)."""
        hm = self.hm
        assert hm.gate is not None
        state, now = hm.gate.state, hm.clock.now()
        kept = {
            entity_id: {
                "until": until.isoformat(),
                "at": state.hand_at.get(entity_id, now).isoformat(),
                "left": entity_id in state.released,
                "come_in": entity_id in state.come_in,
            }
            for entity_id, until in state.people_win_until.items()
            if now < until and entity_id in hm.model.entities
        }
        if kept != self._hands:
            self._hands = kept
            await hm.db.set_setting("hands", kept)

    async def remember_fans(self) -> None:
        """The fans HouseMind put on itself, so that after an update during a shower they still go
        off once the air is dry (E7.4)."""
        hm = self.hm
        fans = hm.skills.fans_on() if hm.skills is not None else []
        if fans != self._fans:
            self._fans = fans
            await hm.db.set_setting("fans_on", fans or None)

    async def restore_fans(self) -> None:
        hm = self.hm
        raw = await hm.db.get_setting("fans_on")
        self._fans = [str(e) for e in raw] if isinstance(raw, list) else []
        if hm.skills is not None:
            hm.skills.restore_fans(e for e in self._fans if e in hm.model.entities)

    async def remember_modes(self) -> None:
        """How a heater was on before Vesta put it off, to put it on like that again (E10.44)."""
        modes = self.hm.orb.hands.was_on()
        if modes != self._modes:
            self._modes = modes
            await self.hm.db.set_setting("modes_before_off", modes or None)

    async def restore_modes(self) -> None:
        raw = await self.hm.db.get_setting("modes_before_off")
        self._modes = {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
        self.hm.orb.hands.restore_was_on(self._modes)

    async def restore_hands(self) -> None:
        hm = self.hm
        assert hm.gate is not None
        state, now = hm.gate.state, hm.clock.now()
        raw = await hm.db.get_setting("hands")
        for entity_id, one in (raw if isinstance(raw, dict) else {}).items():
            try:
                until, at = (datetime.fromisoformat(str(one[k])) for k in ("until", "at"))
                over = now >= until
            except (KeyError, TypeError, ValueError):
                continue
            if over or entity_id not in hm.model.entities:
                continue
            state.people_win_until[entity_id], state.hand_at[entity_id] = until, at
            if one.get("left"):
                state.released.add(entity_id)
            if one.get("come_in"):
                state.come_in.add(entity_id)

    async def restore_curtains(self) -> None:
        """What HouseMind did or asked with the curtains today, from its own decisions: it does
        that once a day, so curtains someone closed again stay closed after an update (E6.1)."""
        hm = self.hm
        assert hm.skills is not None and hm.world is not None
        now = hm.clock.now()
        local = now.astimezone(hm.world.tz)
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(now.tzinfo)
        for row in await hm.db.fetchall(
            "SELECT trace FROM decisions WHERE at >= ? AND entity_id LIKE 'cover.%' "
            "AND outcome IN ('executed', 'proposed')",
            (midnight.isoformat(),),
        ):
            with contextlib.suppress(ValueError, AttributeError):  # one damaged line is skipped
                trace = json.loads(str(row["trace"]))
                hm.skills.did_today(str(trace.get("skill")), str(trace.get("area")), local.date())

    async def remember_shower_sight(self) -> None:
        """Whether the presence sensor of each bathroom sees someone under the shower, as the
        showers showed it (E3.37): kept, so it is not learned again after a restart."""
        hm = self.hm
        assert hm.world is not None
        kept = {a: s for a, s in hm.world.occupancy.showers.sight.items() if s}
        if kept != self._sight:
            self._sight = kept
            await hm.db.set_setting(SHOWER_SIGHT, kept)

    async def restore_shower_sight(self) -> None:
        hm = self.hm
        assert hm.world is not None
        raw = await hm.db.get_setting(SHOWER_SIGHT)
        self._sight = sight_from(raw)
        hm.world.occupancy.showers.sight = dict(self._sight)
