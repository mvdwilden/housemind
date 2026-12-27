"""Household appliances (E3.56, E10.57, E10.58, design 173): an oven, a dishwasher or a washing
machine is one appliance, also when Home Assistant makes forty entities of it.

``knowledge/appliances.yaml`` says what each entity of it means: by the fixed name its
integration gives it, by the kind of an event, by its state, and else by plain words per
language. From that: what the appliance does now, until when, and what it has to say – ready,
preheated, salt nearly empty. HouseMind only tells it; it never starts an appliance (E9.5).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from housemind.core.model import Entity, HouseModel, State, StateChange
from housemind.knowledge.reading import forgiving, read_yaml
from housemind.knowledge.words import has_word

# In this order: a "washer dryer" is a washing machine, a "dishwasher" is no washer.
KINDS = (
    "dishwasher", "washer", "dryer", "microwave", "oven", "hob", "freezer", "fridge", "coffee",
)  # fmt: skip
COOKING = frozenset({"oven", "hob", "microwave"})
# That these stopped means that they are ready. An oven a person switches off, a fridge rests
# between two times of cooling: those are only ready when they say so (E10.58).
_STOPPED_IS_READY = frozenset({"dishwasher", "washer", "dryer"})
_COLD = frozenset({"fridge", "freezer"})  # always on: its cooling comes and goes
# What has one of these is something else: a robot, a television, a car, an air conditioner.
_OTHER = frozenset(
    {"vacuum", "lawn_mower", "media_player", "camera", "climate", "water_heater", "device_tracker"}
)
_STATES = ("finished", "help", "fault", "running", "waiting", "paused", "stopped")
_GONE = frozenset({"unavailable", "unknown", ""})
_MEASURES = frozenset({"power", "energy", "temperature", "timestamp", "duration"})
_ON_OFF = frozenset({"on", "off", "none"})
# A sensor that says what an appliance does, when it does not list what it can say.
_STATE_WORDS = re.compile(r"status|state|toestand|zustand|[eé]tat|phase|program")
_MINUTES = {"s": 1 / 60, "min": 1.0, "h": 60.0}
TOPIC = "appliance:"  # for who is home
ALERT = "appliance_alert:"  # also for who is away: food that spoils (E10.57)
TOPICS = (TOPIC, ALERT)


@dataclass(frozen=True, slots=True)
class Signal:
    key: str
    group: str  # "now", "help" or "supply"
    keys: frozenset[str]
    levels: frozenset[str]
    events: frozenset[str]
    states: frozenset[str]
    kinds: frozenset[str]  # only of these appliances; empty: of every kind
    away: bool  # also for who is not home
    out: frozenset[str] = frozenset()  # of its keys: really empty, not nearly (E10.57)


@dataclass(frozen=True, slots=True)
class Book:
    """What is in ``knowledge/appliances.yaml``."""

    states: Mapping[str, frozenset[str]] = field(default_factory=dict)
    yes: frozenset[str] = frozenset()
    finish_time: frozenset[str] = frozenset()
    remaining: frozenset[str] = frozenset()
    signals: Mapping[str, Signal] = field(default_factory=dict)
    numbers: Mapping[str, float] = field(default_factory=dict)

    def says(self, state: str) -> str | None:
        """What a state of the appliance itself means: "running", "finished" …"""
        plain = _plain(state)
        return next((k for k in _STATES if plain in self.states.get(k, ())), None)


def _plain(text: object) -> str:
    """ "In use", "in-use" and "in_use" are the same."""
    return re.sub(r"[\s\-]+", "_", str(text).strip().lower())


@forgiving
def load_book(directories: list[Path]) -> Book:
    """The knowledge; a later folder adds to it, and replaces a signal it names itself."""
    states: dict[str, set[str]] = {}
    lists: dict[str, set[str]] = {"says_yes": set(), "finish_time": set(), "remaining": set()}
    signals: dict[str, Signal] = {}
    numbers: dict[str, float] = {}
    for directory in directories:
        path = directory / "appliances.yaml"
        if not path.is_file():
            continue
        raw = read_yaml(path)
        for name, values in (raw.get("states") or {}).items():
            states.setdefault(str(name), set()).update(_plain(v) for v in values)
        for name, found in lists.items():
            found.update(_plain(v) for v in raw.get(name) or ())
        for name, spec in (raw.get("signals") or {}).items():
            of = {
                key: frozenset(_plain(v) for v in spec.get(key) or ())
                for key in ("keys", "levels", "events", "states", "kinds", "out")
            }
            signals[str(name)] = Signal(
                str(name), str(spec["group"]), away=bool(spec.get("away")), **of
            )
        numbers.update({k: float(v) for k, v in raw.items() if isinstance(v, int | float)})
    return Book(
        {k: frozenset(v) for k, v in states.items()},
        frozenset(lists["says_yes"]),
        frozenset(lists["finish_time"]),
        frozenset(lists["remaining"]),
        signals,
        numbers,
    )


@dataclass(slots=True)
class Appliance:
    """One appliance of the house and what its entities are."""

    key: str  # its device in Home Assistant, else its first entity
    kind: str
    name: str
    area_id: str | None
    entities: tuple[str, ...]
    states: tuple[str, ...] = ()  # what may say what it does
    power: str | None = None
    running: str | None = None  # an on/off sensor that says it works
    door: str | None = None
    ends_at: str | None = None
    minutes_left: str | None = None
    signals: dict[str, list[str]] = field(default_factory=dict)  # signal -> its entities
    events: tuple[str, ...] = ()
    switches: tuple[str, ...] = ()
    could: dict[str, list[str]] = field(default_factory=dict)  # off in Home Assistant (B-652)
    says_ready: bool = False  # it says itself when a program is over


@dataclass(slots=True)
class Now:
    """What an appliance does: "running", "paused", "finished", "waiting", "help", "fault",
    "off", "silent" (its power meter stands still) or "gone" (no connection); until when, and
    what it asks for."""

    state: str
    until: datetime | None = None
    asks: tuple[str, ...] = ()


@dataclass(slots=True)
class _Run:
    since: datetime
    by: str  # the entity that said so
    heard: datetime  # when that last changed
    moved: bool = True  # False: a power meter nobody saw change yet (E10.58, B-653)
    quiet_since: datetime | None = None


class Appliances:
    """Every household appliance of the house, followed as it goes."""

    def __init__(self, model: HouseModel, book: Book, words: Mapping[str, list[str]]) -> None:
        self.model, self.book, self.words = model, book, words
        self.all: dict[str, Appliance] = {}
        self._of: dict[str, str] = {}
        self._runs: dict[str, _Run] = {}
        self.done: dict[tuple[str, str], datetime] = {}  # (appliance, moment) -> since when
        self._events: dict[tuple[str, str], datetime] = {}  # what only an event told
        self.index()

    # -- which there are -------------------------------------------------------------------

    def index(self) -> None:
        """Again after the house changed in Home Assistant; what runs goes on."""
        groups: dict[str, list[Entity]] = {}
        for entity in self.model.entities.values():
            if entity.device_id:
                groups.setdefault(entity.device_id, []).append(entity)
            elif (kind := self._kind([entity.name, entity.entity_id])) is not None:
                area = self.model.area_of(entity.entity_id)
                groups.setdefault(f"{kind}@{area.id if area else ''}", []).append(entity)
        self.all, self._of = {}, {}
        for key, entities in groups.items():
            if (found := self._appliance(key, entities)) is not None:
                self.all[found.key] = found
                self._of.update(dict.fromkeys(found.entities, found.key))
        for run in [k for k in self._runs if k not in self.all]:
            del self._runs[run]

    def _kind(self, names: Iterable[str | None]) -> str | None:
        text = " ".join(n for n in names if n)
        return next((k for k in KINDS if has_word(text, self.words.get(k, ()))), None)

    def _appliance(self, key: str, entities: list[Entity]) -> Appliance | None:
        if any(e.domain in _OTHER and not e.disabled for e in entities):
            return None
        device = self.model.devices.get(key)
        kind = self._kind([device.name]) if device is not None else None
        if kind is None:  # a name that does not say it: then most of what is in it must
            kinds = [self._kind((e.entity_id, e.name, e.translation_key)) for e in entities]
            kind = max(set(kinds), key=kinds.count)
        if kind is None:
            return None
        live = [e for e in entities if not e.disabled]
        found = Appliance(
            key if device is not None else entities[0].entity_id,
            kind,
            device.name if device is not None else entities[0].name,
            next((a.id for e in entities if (a := self.model.area_of(e.entity_id))), None),
            tuple(e.entity_id for e in live),
        )
        states: list[str] = []
        for entity in live:
            self._sort(found, entity, states)
        for entity in entities:
            if entity.off_by_integration and (signal := self._signal(entity, kind)) is not None:
                found.could.setdefault(signal.key, []).append(entity.entity_id)
        found.states = tuple(states)
        found.could = {k: v for k, v in found.could.items() if k not in found.signals}
        told = found.states or found.signals or found.events or found.power or found.running
        return found if told else None

    def _sort(self, found: Appliance, entity: Entity, states: list[str]) -> None:
        """What this entity of it is."""
        name, key = entity.entity_id, _plain(entity.translation_key or "")
        own = f"{entity.name} {name.split('.', 1)[1]}".lower()
        signal = self._signal(entity, found.kind)
        if signal is not None:
            found.signals.setdefault(signal.key, []).append(name)
            found.says_ready = found.says_ready or signal.key == "done"
        elif entity.domain == "event":
            found.events = (*found.events, name)
        elif entity.domain == "switch":
            found.switches = (*found.switches, name)
        elif entity.domain == "binary_sensor":
            if entity.device_class in ("running", "power", "heat"):
                found.running = found.running or name
            elif entity.device_class in ("door", "opening"):
                found.door = found.door or name
        elif entity.domain == "sensor":
            if entity.device_class == "power":
                found.power = found.power or name
            elif key in self.book.finish_time and entity.device_class in ("timestamp", None):
                found.ends_at = found.ends_at or name
            elif key in self.book.remaining and entity.unit in ("s", "min", "h"):
                found.minutes_left = found.minutes_left or name
            elif entity.device_class in ("enum", None) and not entity.unit:
                options = {_plain(o) for o in entity.capabilities.get("options") or ()}
                known = options & frozenset().union(*self.book.states.values())
                if known - _ON_OFF or (not options and _STATE_WORDS.search(f"{key} {own}")):
                    states.append(name)
                    if options & self.book.states.get("finished", frozenset()):
                        found.says_ready = True

    def _signal(self, entity: Entity, kind: str) -> Signal | None:
        """Which signal an entity is, by its fixed name, or else by its words."""
        if entity.domain not in ("sensor", "binary_sensor"):
            return None
        key = _plain(entity.translation_key or "")
        for signal in self.book.signals.values():
            if signal.kinds and kind not in signal.kinds:
                continue
            if key and (key in signal.keys or key in signal.levels):
                return signal
        if key or entity.device_class in _MEASURES:
            return None  # its integration says what it is, and that is none of these
        own = f"{entity.name} {entity.entity_id.split('.', 1)[1].replace('_', ' ')}"
        for signal in self.book.signals.values():
            if signal.kinds and kind not in signal.kinds:
                continue
            if has_word(own, self.words.get(f"signal.{signal.key}", ())):
                return signal
        return None

    def of(self, entity_id: str) -> Appliance | None:
        return self.all.get(self._of.get(entity_id, ""))

    # -- what they do ----------------------------------------------------------------------

    def start(self, states: Mapping[str, State], now: datetime) -> None:
        """What runs already when HouseMind starts."""
        for appliance in self.all.values():
            for name in self._workers(appliance):
                state = states.get(name)
                if state is not None and self._says(appliance, name, state) == "running":
                    since = min(state.last_changed, now)
                    moved = name != appliance.power  # a meter first has to show it measures
                    self._runs[appliance.key] = _Run(since, name, since, moved)
                    break

    @staticmethod
    def _workers(a: Appliance) -> tuple[str, ...]:
        """What says whether it works: its own word first, a power meter only without that."""
        own = (*a.states, *((a.running,) if a.running else ()))
        return own or ((a.power,) if a.power else ())

    def _says(self, a: Appliance, name: str, state: State) -> str | None:
        if not state.available or _plain(state.state) in _GONE:
            return None
        if name == a.power:
            watts = _number(state.state)
            if watts is None:
                return None
            return "running" if watts > self.book.numbers.get("running_watts", 10) else "stopped"
        if name == a.running:
            return "running" if state.state == "on" else "stopped"
        return self.book.says(state.state)

    def changed(self, change: StateChange, now: datetime) -> bool:
        """An entity of an appliance changed. True when something may have to be said now: an
        oven says "finished" for a few seconds only (E10.58)."""
        appliance = self.of(change.entity_id)
        if appliance is None or change.new is None:
            return False
        name, state = change.entity_id, change.new
        if change.old is not None and change.old.state == state.state and name[:6] != "event.":
            return False
        if name in appliance.events:
            return self._event(appliance, state, change.old, now)
        for key, entities in appliance.signals.items():
            if name in entities and self.book.signals[key].group == "now":
                if self._yes(name, state) and change.old is not None and change.old.available:
                    return self._moment(appliance, key, now)
                return False
        if name not in self._workers(appliance):
            return False
        says = self._says(appliance, name, state)
        if says is None and state.available and change.old is not None:
            for signal in self.book.signals.values():
                if signal.group == "now" and _plain(state.state) in signal.states:
                    return self._moment(appliance, signal.key, now)
        # A number after "no connection" is where the meter stood, not something that happened.
        old = change.old if change.old is not None and change.old.available else None
        moved = name != appliance.power or (old is not None and _number(old.state) is not None)
        return self._follow(appliance, name, says, now, moved)

    def _event(self, a: Appliance, state: State, old: State | None, now: datetime) -> bool:
        kind = _plain(state.attributes.get("event_type") or "")
        if not state.available or old is None or not old.available or old.state == state.state:
            return False  # it came back on the network, or nothing new happened
        for signal in self.book.signals.values():
            if kind in signal.events and not (signal.kinds and a.kind not in signal.kinds):
                if signal.group == "now":
                    return self._moment(a, signal.key, now)
                self._events[(a.key, signal.key)] = now
                return True
        return False

    def _moment(self, a: Appliance, key: str, now: datetime) -> bool:
        if key == "done":
            self._runs.pop(a.key, None)
        if (a.key, key) in self.done:
            return False  # said already: "finished" and "program finished" are the same moment
        self.done[(a.key, key)] = now
        return True

    def _follow(
        self, a: Appliance, name: str, says: str | None, now: datetime, moved: bool
    ) -> bool:
        """Working, and then not any more."""
        run = self._runs.get(a.key)
        if says == "running":
            fresh = run is None
            if run is None:
                run = self._runs[a.key] = _Run(now, name, now, moved)
            started = moved and (fresh or not run.moved)
            run.heard, run.moved, run.quiet_since = now, run.moved or moved, None
            if not started:
                return False
            over = [k for k in self.done if k[0] == a.key]
            for k in over:
                del self.done[k]  # it started again: "ready" is no news any more
            for k in [k for k in self._events if k[0] == a.key]:
                del self._events[k]
            return bool(over)
        if says == "finished":
            # Only after it worked: a machine that still says "finished" at the start is no news.
            return run is not None and self._moment(a, "done", now)
        if says != "stopped" or run is None or run.by != name:
            return False
        if name == a.power:
            if not run.moved:  # one and the same number until now: that was no program (B-653)
                del self._runs[a.key]
                return False
            run.quiet_since = run.quiet_since or now  # the round says when it is really over
            return False
        return self._stopped(a, run, now)

    def _stopped(self, a: Appliance, run: _Run, ended: datetime) -> bool:
        del self._runs[a.key]
        ran = ended - run.since >= timedelta(minutes=self.book.numbers.get("ran_minutes", 10))
        if a.says_ready or a.kind not in _STOPPED_IS_READY or not ran:
            return False  # it would have said so, or somebody switched it off (E10.58)
        return self._moment(a, "done", ended)

    def _yes(self, name: str, state: State) -> bool:
        if not state.available:
            return False
        entity = self.model.entities.get(name)
        if entity is not None and entity.unit == "%":
            level = _number(state.state)
            return level is not None and level <= self.book.numbers.get("low_at", 10)
        return _plain(state.state) in self.book.yes

    def round(self, now: datetime, quiet_hours: bool = False) -> None:
        """Every half minute: a power meter that stays quiet, and news that gets old – not while
        it still waits for the morning (E10.39)."""
        quiet = timedelta(minutes=self.book.numbers.get("quiet_minutes", 5))
        for key, run in list(self._runs.items()):
            if run.quiet_since is not None and now - run.quiet_since >= quiet:
                self._stopped(self.all[key], run, run.quiet_since)
            elif run.by == self.all[key].power and now - run.heard >= self._still:
                del self._runs[key]  # the meter stopped measuring: it says nothing any more
        if quiet_hours:
            self.done = dict.fromkeys(self.done, now)
        hours = timedelta(hours=self.book.numbers.get("done_hours", 2))
        for of in (self.done, self._events):
            limit = hours if of is self.done else timedelta(days=1)
            for k in [k for k, at in of.items() if now - at >= limit or k[0] not in self.all]:
                del of[k]

    @property
    def _still(self) -> timedelta:
        return timedelta(hours=self.book.numbers.get("still_hours", 2))

    def word(self, a: Appliance, key: str, states: Mapping[str, State]) -> str:
        """Which words say it: "salt" is nearly empty, "salt_out" really is (E10.57, B-654)."""
        signal = self.book.signals.get(key)
        for name in a.signals.get(key, ()) if signal is not None and signal.out else ():
            entity, state = self.model.entities.get(name), states.get(name)
            if entity is not None and state is not None and self._yes(name, state):
                if signal is not None and _plain(entity.translation_key or "") in signal.out:
                    return f"{key}_out"
        return key

    def open(self, states: Mapping[str, State], now: datetime) -> dict[str, tuple[Appliance, str]]:
        """What there is to say now, by its topic ("appliance:salt:…")."""
        sure = timedelta(seconds=self.book.numbers.get("sure_seconds", 60))
        found: dict[str, tuple[Appliance, str]] = {}
        for (key, moment), _ in self.done.items():
            if (appliance := self.all.get(key)) is not None:
                found[self._topic(moment, key)] = (appliance, moment)
        for (key, signal), _ in self._events.items():
            if (appliance := self.all.get(key)) is not None:
                found[self._topic(signal, key)] = (appliance, signal)
        for a in self.all.values():
            for signal in self._asks(a, states, now, sure):
                found[self._topic(signal, a.key)] = (a, signal)
        return found

    def _topic(self, signal: str, key: str) -> str:
        """One per kind of message and appliance: so "Niet meer tonen" is about that (E10.42)."""
        return f"{ALERT if self.book.signals[signal].away else TOPIC}{signal}:{key}"

    def _asks(
        self, a: Appliance, states: Mapping[str, State], now: datetime, sure: timedelta
    ) -> list[str]:
        found = []
        for key, entities in a.signals.items():
            if self.book.signals[key].group == "now":
                continue
            for name in entities:
                state = states.get(name)
                if state is None or now - state.last_changed < sure or not self._yes(name, state):
                    continue
                found.append(key)
                break
        for name in a.states:
            state = states.get(name)
            if state is None or now - state.last_changed < sure:
                continue
            says = self._says(a, name, state)
            if says in ("help", "fault") and says not in found:
                found.append(says)
        return found

    def now(self, a: Appliance, states: Mapping[str, State], at: datetime) -> Now:
        """What it does now, for the screen and for Vesta."""
        asks = tuple(self._asks(a, states, at, timedelta(0)))
        said = [
            says
            for name in self._workers(a)
            if (state := states.get(name)) is not None
            and (says := self._says(a, name, state)) is not None
        ]
        if a.kind in _COLD:
            plug = states.get(a.switches[0]) if len(a.switches) == 1 else None
            off = plug is not None and plug.state == "off"
            wrong = next((w for w in ("fault", "help") if w in said), None)
            if said or off:
                return Now(wrong or ("off" if off else "on"), None, asks)
        run = self._runs.get(a.key)
        if a.power in self._workers(a) and "running" in said and not (run and run.moved):
            meter = states[a.power or ""]  # it says "a lot" and nobody saw it measure (B-653)
            silent = at - meter.last_changed >= self._still
            return Now("silent" if silent else "unknown", None, asks)
        for wanted in ("fault", "help", "paused", "running", "waiting"):
            if wanted in said:
                until = self._until(a, states, at) if wanted in ("running", "paused") else None
                return Now(wanted, until, asks)
        if run is not None:
            return Now("running", self._until(a, states, at), asks)
        if (a.key, "done") in self.done:
            return Now("finished", None, asks)
        if said:
            return Now("off", None, asks)
        known = [states[n] for n in a.entities if n in states]
        if known and not any(s.available for s in known):
            return Now("gone", None, asks)
        switch = states.get(a.switches[0]) if len(a.switches) == 1 else None
        if switch is not None and switch.state in ("on", "off") and not a.signals:
            return Now("on" if switch.state == "on" else "off", None, asks)
        return Now("unknown", None, asks)

    def _until(self, a: Appliance, states: Mapping[str, State], at: datetime) -> datetime | None:
        state = states.get(a.ends_at or "")
        if state is not None and state.available:
            try:
                ends = datetime.fromisoformat(state.state.replace("Z", "+00:00"))
            except ValueError:
                ends = None
            if ends is not None and ends.tzinfo is not None and ends > at:
                return ends
        state = states.get(a.minutes_left or "")
        left = _number(state.state) if state is not None and state.available else None
        if left is not None and left > 0:
            unit = self.model.entities[a.minutes_left or ""].unit
            return at + timedelta(minutes=left * _MINUTES[unit or "min"])
        return None

    def tells(self, a: Appliance) -> list[str]:
        """Which messages this appliance can give, as Home Assistant is now."""
        found = [k for k in self.book.signals if k in a.signals]
        stops = bool(self._workers(a)) and a.kind in _STOPPED_IS_READY
        if "done" not in found and a.kind not in _COLD and (a.says_ready or stops):
            found.insert(0, "done")
        if a.events:
            can = {
                _plain(t)
                for e in a.events
                for t in self.model.entities[e].capabilities.get("event_types") or ()
            }
            found += [k for k, s in self.book.signals.items() if s.events & can]
        return [k for k in self.book.signals if k in found]


def words_of(languages: Any, own: Iterable[str]) -> dict[str, list[str]]:
    """The words for the kinds and for what they say: of the house's own languages in full, of
    the others only the longer ones – "four" is an oven in French and a number in English."""
    found: dict[str, list[str]] = {}
    mine = set(own)
    for language, texts in languages.languages.items():
        for key, raw in texts.items():
            for part, name in (("appliance_kinds.", ""), ("appliance_signals.", "signal.")):
                if key.startswith(part):
                    words = [w.strip().lower() for w in str(raw).split(",")]
                    words = [w for w in words if w and (language in mine or len(w) > 4)]
                    found.setdefault(name + key.removeprefix(part), []).extend(words)
    return found


def _number(text: object) -> float | None:
    try:
        return float(str(text))
    except ValueError:
        return None
