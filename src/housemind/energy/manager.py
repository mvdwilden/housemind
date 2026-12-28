"""The energy manager: setup, meter, profiles and forecasts per quarter (H10.1, E8.1)."""

from __future__ import annotations

import copy
import logging
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from housemind.core.clock import Clock
from housemind.core.model import WHOLE_HOUSE, Area, HouseModel, State
from housemind.energy import money
from housemind.energy.battery import Signs, find_batteries
from housemind.energy.country import CountryRules
from housemind.energy.flows import Now, read_now
from housemind.energy.heat import (
    BOILER_KWH_PER_C,
    BOILER_LOSS,
    HOUSE_KWH_PER_C,
    HOUSE_LOSS,
    HeatModel,
    kept,
)
from housemind.energy.integrations import Integrations
from housemind.energy.ledger import Block, Ledger
from housemind.energy.meter import MOST_KW, Counted, Meter, Quarter, prices_for
from housemind.energy.model import EnergySettings, Slot
from housemind.energy.own import Ownership
from housemind.energy.plan import (
    HOT_C,
    WINDOW,
    Boiler,
    Plan,
    Start,
    Step,
    make_plan,
    peak_limit,
)
from housemind.energy.price_actions import ComingPrices, PriceAction
from housemind.energy.prices import (
    QUARTER,
    PriceBasis,
    PriceWords,
    current_price,
    parse_series,
    per_quarter,
    price_basis,
    quarter_floor,
)
from housemind.energy.profile import Profiles
from housemind.energy.savings import base_load_w, expected_for, fit, uncertainty
from housemind.energy.setup import EnergySetup, detect
from housemind.energy.solar import watts_at
from housemind.energy.solar_margin import SolarMargin
from housemind.ha.adapter import HomeAssistant
from housemind.memory.database import Database
from housemind.safety.gate import ActionRequest, Layer
from housemind.world.calendar import day_type
from housemind.world.weather import sources

_LOGGER = logging.getLogger(__name__)

HORIZON = timedelta(hours=36)
# HouseMind no longer steers the home battery or the car (E8.4, B-248): what it still had set
# on them goes back once, and what it learned about them is wiped (K2).
LEGACY_SKILLS = frozenset({"energy_battery", "energy_charging"})
LEGACY_SETTINGS = (
    "battery_calibration",
    "battery_remote",
    "battery_calibrate",
    "departures",
    "charge_once",
)
INFO_ONLY = "energy_info_only"
DAY_START = "energy_day_start"
SIGNS = "energy_battery_signs"  # which way each battery's power counts, learned (E8.22)
DEFAULT_HOUSE_W = 400.0
ROUNDS = "legionella_rounds"
PEAKS = "energy_month_peaks"
HELD = (WINDOW - 1) * QUARTER  # so long at 60 °C counts as a round, without a thermometer
RETRY = timedelta(hours=16)  # after a round that did not get to 60 °C
MANY = 3  # so many rounds in a row that did not get to 60 °C: said, and tried once a week


@dataclass(slots=True)
class EnergyManager:
    db: Database
    ha: HomeAssistant
    clock: Clock
    country: CountryRules
    time_zone: str
    country_code: str | None = None
    setup: EnergySetup = field(default_factory=EnergySetup)
    settings: EnergySettings = field(default_factory=EnergySettings)
    meter: Meter | None = None
    profiles: Profiles | None = None
    quarter_start: datetime | None = None
    solar: dict[datetime, float] = field(default_factory=dict)  # start of an hour -> Wh
    _solar_read: datetime | None = None
    last_quarter: Quarter | None = None
    plan: Plan | None = None
    since: datetime | None = None  # first measured quarter (start of the baseline)
    _plan_key: tuple[Any, ...] = ()
    _boiler_bases: dict[str, float] = field(default_factory=dict)
    # What HouseMind set itself, and what it was before (B-203): only that is ever put back –
    # never a limit a person or the law set (E8.16).
    own: Ownership | None = None
    _saved: tuple[Any, ...] = ()  # what was last written to the database
    _heat_bases: dict[str, float] = field(default_factory=dict)
    _legionella_at: dict[str, str] = field(default_factory=dict)  # per boiler, the last time
    # Per boiler about its next round (E8.12): "by", its last day; "self", the last one was the
    # boiler's own; "short", how often HouseMind's own did not reach 60 °C, "tried" the last.
    _rounds: dict[str, dict[str, Any]] = field(default_factory=dict)
    _hot_since: dict[str, datetime] = field(default_factory=dict)  # set to 60 °C or more
    # Each month's highest quarter-hour power in kW (E8.14), measured, over a restart.
    _peaks: dict[str, float] = field(default_factory=dict)
    _started: dict[str, datetime] = field(default_factory=dict)  # appliances, until when
    _opened: dict[str, tuple[datetime, Block]] = field(default_factory=dict)  # their lines
    managers: set[str] = field(default_factory=set)
    # What price entities say about what is in their price (E8.19): from the knowledge files.
    price_words: PriceWords = field(default_factory=PriceWords)
    # The prices to come: from the price entity, else asked from its integration (P1-20).
    coming: ComingPrices = field(default_factory=ComingPrices)
    _moves: bool = False  # the price was seen changing through the day
    _export_moves: bool = False
    # What is different per integration, for writing sparingly (integrations.yaml, K3).
    integrations: Integrations = field(default_factory=Integrations)
    # What the energy screen read, with when it was read (code QA 3, punt 18).
    _read: dict[str, tuple[tuple[Any, ...], dict[str, Any]]] = field(default_factory=dict)
    # How far the solar forecast was off, for the margin Expert sees (B-225).
    solar_margin: SolarMargin | None = None
    info_only: bool = False  # B-248 done: the battery and the car are only watched
    # What storing warmth costs in this house: boiler and room, learned (design 36, B-269).
    heat: HeatModel | None = None
    # What each block should bring and brought; parts that rest (36.7, 36.8, E8.15).
    ledger: Ledger | None = None
    # The device meters at the start of the day, for what each used today (E8.17, B-255).
    _day_start: dict[str, Any] = field(default_factory=dict)
    signs: Signs = field(default_factory=Signs)
    # Whether people are usually up and at home then (the rhythm), set by the runtime (E8.10).
    lived_in: Callable[[datetime], bool] | None = None
    idle: bool = False  # Energy is off or paused: it plans, and does nothing (E4.3, E4.33)
    _meter_seen: dict[str, float] = field(default_factory=dict)  # each device meter, just before
    weather_source: str | None = None  # the one the house goes by (world/weather.py)

    async def start(
        self,
        model: HouseModel,
        states: dict[str, State],
        words: dict[str, list[str]],
        managers: set[str] | None = None,
        price_words: PriceWords | None = None,
        integrations: Integrations | None = None,
        price_actions: dict[str, PriceAction] | None = None,
    ) -> None:
        self.coming = ComingPrices(dict(price_actions or {}), self.country.currency)
        self.managers = set(managers or ())
        self.info_only = await self.db.get_setting(INFO_ONLY) is True
        self.price_words = price_words or PriceWords()
        self.integrations = integrations or Integrations()
        self.meter = Meter(self.db)
        self.profiles = Profiles(self.db)
        await self.profiles.load()
        self.solar_margin = SolarMargin(self.db)
        await self.solar_margin.load()
        self.heat = HeatModel(self.db)
        await self.heat.load()
        self.ledger = Ledger(self.db)
        await self.ledger.load()
        self.settings = EnergySettings.from_dict(await self.db.get_setting("energy"))
        since = await self.db.get_setting("energy_since")
        self.since = datetime.fromisoformat(since) if since else None
        old = await self.db.get_setting("energy_own") or {}
        self._day_start = await self.db.get_setting(DAY_START) or {}
        votes = await self.db.get_setting(SIGNS) or {}
        self.signs = Signs(
            {str(k): int(v) for k, v in votes.items() if isinstance(v, int)}
            if isinstance(votes, dict)
            else {}
        )
        await self.refresh(model, states, words)
        await self._watch_prices(self.clock.now())
        legionella = await self.db.get_setting("legionella_at")
        if isinstance(legionella, str) and self.setup.boilers:  # from when there was only one
            legionella = {self.setup.boilers[0]: legionella}
        self._legionella_at = dict(legionella) if isinstance(legionella, dict) else {}
        rounds = await self.db.get_setting(ROUNDS)
        self._rounds = {
            str(k): dict(v)
            for k, v in (rounds.items() if isinstance(rounds, dict) else ())
            if isinstance(v, dict)
        }
        self._saved = (dict(self._legionella_at), copy.deepcopy(self._rounds))
        await self._load_peaks(self.clock.now())
        self.own = Ownership(self.db)
        first = None
        if isinstance(old, dict) and "items" not in old:  # written by the first energy build
            first = {**old, "export_limit": self.setup.export_limit}
        await self.own.load(states, first)

    async def refresh(
        self, model: HouseModel, states: dict[str, State], words: dict[str, list[str]]
    ) -> None:
        try:
            prefs = await self.ha.energy_preferences()
        except Exception:
            _LOGGER.warning("Could not read Home Assistant's energy settings")
            prefs = {}
        self.setup = detect(
            model, states, prefs, words, self.managers, self.country.currency, self.coming.how
        )
        self.coming.watch(model.entities.get(self.setup.price or ""))
        batteries = find_batteries(model, states, self.setup, words)
        self.setup.batteries = batteries
        if batteries:
            first = batteries[0]
            self.setup.battery_soc = self.setup.battery_soc or first.soc
            self.setup.battery_readings = list(
                dict.fromkeys(self.setup.battery_readings + first.readings())
            )
            self.setup.battery_power = self.setup.battery_power or first.power

    async def save_settings(self, settings: EnergySettings) -> None:
        self.settings = settings
        await self.db.set_setting("energy", asdict(settings))

    # -- prices ---------------------------------------------------------------------------

    def price_basis(self, states: dict[str, State]) -> PriceBasis:
        """What the price entity says is in its price (E8.19)."""
        return price_basis(states.get(self.setup.price or ""), self.price_words)

    def _market(self, states: dict[str, State]) -> bool:
        """A bare market price gets the country's tax and VAT added (E8.3). Only what the
        integration states, or what the administrator chose, counts – never a guess from how
        high the prices are, which can take a price with VAT for a bare one (E8.19)."""
        if self.settings.price_mode != "auto":
            return self.settings.price_mode == "market"
        return self.price_basis(states).kind == "market"

    def raw_prices(
        self, states: dict[str, State], start: datetime, quarters: int
    ) -> list[float | None]:
        """The price of each quarter as Home Assistant gives it. A price that moves through the
        day is only filled in where it is known: the price of now says nothing about tonight
        (audit P1-20). One that stays the same is known for every quarter."""
        state = states.get(self.setup.price or "")
        price = current_price(state, self.country.currency)
        if price is None:
            price = self.setup.fixed_price
        slots = self.coming.series(state, start.astimezone(self._tz))
        steady = self.prices_ahead(states, start) == "fixed"
        found = per_quarter(slots, start, quarters, price if steady else None)
        if found and found[0] is None:
            found[0] = price
        return found

    def raw_export(
        self, states: dict[str, State], start: datetime, quarters: int
    ) -> list[float | None]:
        """What Home Assistant's energy settings say a kWh given back earns, for each quarter;
        None where they do not say it (E8.3, audit P2-11)."""
        s = self.setup
        if s.export_price is None:
            return [s.fixed_export] * quarters
        if s.export_price == s.price:
            raw = self.raw_prices(states, start, quarters)
            # The same price for both, while it is netted: worth exactly what is paid, with tax.
            day = [(start + q * QUARTER).astimezone(self._tz).date() for q in range(quarters)]
            return [
                None if self.country.net_metering(d) else r for d, r in zip(day, raw, strict=True)
            ]
        state = states.get(s.export_price)
        price = current_price(state, self.country.currency)
        slots = parse_series(state, start.astimezone(self._tz), self.country.currency)
        found = per_quarter(slots, start, quarters, None if self._export_moves else price)
        if found and found[0] is None:
            found[0] = price
        return found

    def prices_ahead(self, states: dict[str, State], now: datetime) -> str:
        """Whether the coming prices are "known", stay the same all day ("fixed"), or are
        "missing": the price moves and nothing says what it will be. "none" without a price."""
        if self.setup.price is None:
            return "none" if self.setup.fixed_price is None else "fixed"
        slots = self.coming.series(states.get(self.setup.price), now.astimezone(self._tz))
        if slots and slots[-1].end > now + QUARTER:
            return "known"
        if slots or self._moves or self.coming.action() is not None:
            return "missing"
        return "fixed"

    async def _watch_prices(self, now: datetime) -> None:
        """A price that was four different ones in two days moves with the market; a day and a
        night tariff do not."""
        rows = await self.db.fetchall(
            "SELECT COUNT(DISTINCT ROUND(price, 4)) AS buy, "
            "COUNT(DISTINCT ROUND(export_price, 4)) AS sell FROM energy_quarters WHERE start >= ?",
            ((now - timedelta(hours=48)).isoformat(),),
        )
        self._moves = bool(rows) and int(rows[0]["buy"] or 0) >= 4
        self._export_moves = bool(rows) and int(rows[0]["sell"] or 0) >= 4

    # -- every tick -----------------------------------------------------------------------

    async def _save_own(self) -> None:
        """What HouseMind changed itself survives a restart: the register (B-203), and the
        legionella moment, so a boiler without a temperature gets no boost every day."""
        if self.own is not None:
            await self.own.save()
        saved = (dict(self._legionella_at), copy.deepcopy(self._rounds))
        if saved == self._saved:
            return
        self._saved = saved
        if self._legionella_at:
            await self.db.set_setting("legionella_at", dict(self._legionella_at))
        await self.db.set_setting(ROUNDS, copy.deepcopy(self._rounds))

    # -- what HouseMind set itself (B-203, B-204) --------------------------------------------

    def owned(self) -> set[str]:
        return set(self.own.items) if self.own is not None else set()

    def watch_own(self, states: dict[str, State], now: datetime) -> list[str]:
        """Let go of what somebody else changed in the meantime (E8.16)."""
        return self.own.check(states, now) if self.own is not None else []

    def done(self, request: ActionRequest, before: State | None, now: datetime) -> None:
        if self.own is not None:
            self.own.done(request, before, now)
        if (
            request.skill == "energy_appliance"
            and request.layer is not Layer.RESTORE
            and self.ledger is not None
            and self.plan is not None
        ):
            self._started[request.entity_id] = now + WINDOW * QUARTER
            step = self.plan.now(now).get(f"appliance:{request.entity_id}")
            if step is not None:  # an appliance started: its line in the ledger (36.7)
                key = f"appliance:{request.entity_id}:{step.start.isoformat()}"
                before_it = len(self.ledger.blocks)
                block = self.ledger.open("appliance", key, step.start, step.end, step.saving)
                if len(self.ledger.blocks) > before_it:
                    self._opened[request.entity_id] = (now, block)

    def not_done(self, entity_id: str, at: datetime) -> None:
        """What ``done`` wrote down did not happen, it turns out (E1.8)."""
        if self.own is not None:
            self.own.not_done(entity_id, at)
        opened = self._opened.pop(entity_id, None)
        if opened is not None and opened[0] == at:  # an appliance that never started
            self._started.pop(entity_id, None)
            if self.ledger is not None and opened[1] in self.ledger.blocks:
                self.ledger.blocks.remove(opened[1])

    def give_back(
        self, states: dict[str, State], now: datetime, why: str, only: set[str] | None, area_of: Any
    ) -> list[ActionRequest]:
        """Put back what HouseMind set: when it pauses, stops or the plan no longer needs it."""
        area_of = _whole_house(area_of)
        if self.own is None:
            return []
        sign = money.sign(self.country.currency)
        return [
            replace(request, facts={**request.facts, "currency": sign})
            for request in self.own.give_back(states, now, why, only, area_of)
        ]

    def fallback(self) -> list[dict[str, Any]]:
        """For the watchdog in the integration (B-204)."""
        return self.own.fallback() if self.own is not None else []

    def handed_back(self) -> None:
        """The watchdog gave everything back while HouseMind was silent (B-204)."""
        if self.own is not None:
            self.own.handed_back()

    def legacy_give_back(
        self, states: dict[str, State], now: datetime, area_of: Any
    ) -> list[ActionRequest]:
        """What HouseMind still had set on the battery or the charger goes back (B-248)."""
        if self.own is None:
            return []
        for entity_id, owned in list(self.own.items.items()):
            if owned.skill in LEGACY_SKILLS and entity_id not in states:
                self.own.items.pop(entity_id)  # gone from Home Assistant: nothing to put back
        legacy = self._legacy()
        return self.give_back(states, now, "info_only", legacy, area_of) if legacy else []

    def _legacy(self) -> set[str]:
        if self.own is None:
            return set()
        return {e for e, owned in self.own.items.items() if owned.skill in LEGACY_SKILLS}

    def legacy_left(self) -> bool:
        return bool(self._legacy())

    async def wipe_legacy(self) -> None:
        """What HouseMind learned and was told about steering the battery and the car (K2)."""
        for key in LEGACY_SETTINGS:
            await self.db.set_setting(key, None)
        self.info_only = True
        await self.db.set_setting(INFO_ONLY, True)

    async def tick(self, now: datetime, states: dict[str, State]) -> Quarter | None:
        """Sample live power; at each new quarter close the previous one (meter, profiles)."""
        assert self.meter is not None and self.profiles is not None
        self._follow_water(states, now)
        await self._save_own()
        if not self.setup.has_any:
            return None
        await self._read_solar(now)
        await self.coming.ask(self.ha, states.get(self.setup.price or ""), now.astimezone(self._tz))
        await self._start_of_day(now, states)
        self.meter.sample(self.setup, states, now, self.signs)
        current = quarter_floor(now)
        if self.quarter_start is None:
            self.quarter_start = current
            self.meter.counted = Counted(self.meter._counters(self.setup, states))
            self.meter.counted_at = now
            self.meter.samples = []
            return None
        if current <= self.quarter_start:
            return None
        start = self.quarter_start
        raw = self.raw_prices(states, start, 1)[0]
        market = self._market(states)
        export = self.raw_export(states, start, 1)[0]
        buy, sell = prices_for(self.country, raw, market, start, export)
        quarter = self.meter.close(self.setup, states, start, buy, sell, now)
        local = start.astimezone(self._tz)
        dtype = day_type(local.date(), self.country_code).value
        index = local.hour * 4 + local.minute // 15
        if self.since is None:
            self.since = start
            await self.db.set_setting("energy_since", start.isoformat())
        await self.meter.store(
            quarter, local.date().isoformat(), self.outdoor(states), self.planning(start)
        )
        # A quarter with a missing measurement teaches nothing; nor does one in which HouseMind
        # itself heated: the plan would count that twice, and find no room for it (E8.14).
        if not quarter.gap_kwh and not self._own_load(states, start):
            await self.profiles.learn("house", dtype, index, quarter.house_w)
        await self._note_peak(quarter, local.strftime("%Y-%m"))
        if any([self.signs.learn(*found) for found in quarter.learn]):
            await self.db.set_setting(SIGNS, dict(self.signs.votes))
        await self._learn_heat(current, states, dtype, index)
        await self._book(current, states)
        if self.setup.solar_energy or self.setup.solar_power:
            await self.profiles.learn("solar", "all", index, quarter.solar_kwh * 4000)
            if self.solar_margin is not None:
                await self.solar_margin.quarter(start, quarter.solar_kwh, self.solar)
        await self._watch_prices(current)
        new_day = current.astimezone(self._tz).date() != local.date()
        self.quarter_start = current
        self.last_quarter = quarter
        if new_day:
            await self._close_day(local.date().isoformat())
        return quarter

    async def _learn_heat(
        self, now: datetime, states: dict[str, State], dtype: str, index: int
    ) -> None:
        """Each quarter: what each boiler used and heated by itself, how fast it and the house
        cool down (B-269, B-274)."""
        assert self.heat is not None and self.profiles is not None
        for boiler in self.setup.boilers:
            other = self._other(boiler)
            temp = _float(states.get(boiler), "current_temperature")
            ours = self.own is not None and self.own.owns(boiler)
            hour = now.astimezone(self._tz).hour
            found = self.heat.boiler_quarter(now, temp, ours, 1 <= hour < 5, other)
            if found is not None:
                used, heated = found
                await self.profiles.learn(_named("boiler_use", other), dtype, index, used)
                await self.profiles.learn(_named("boiler_heat", other), dtype, index, heated)
        for heat_pump in self.setup.heat_pumps:
            heat = states.get(heat_pump)
            self.heat.room_quarter(
                now,
                _float(heat, "current_temperature"),
                self.outdoor(states),
                _float(heat, "temperature"),
                heat_pump,
            )
        await self.heat.save()

    def _other(self, boiler: str) -> str:
        """Empty for the first boiler – what it learned keeps its place – else the boiler."""
        return "" if boiler in self.setup.boilers[:1] else boiler

    # -- the ledger: expected and measured per block (36.7, 36.8) ---------------------------

    def resting(self, now: datetime) -> frozenset[str]:
        return self.ledger.resting(now) if self.ledger is not None else frozenset()

    async def _book(self, now: datetime, states: dict[str, State]) -> None:
        """Open a line for each block HouseMind is carrying out, follow it, and measure it
        once its warmth has been used."""
        if self.ledger is None or self.plan is None or not self.planning(now):
            return
        s = self.setup
        for step in self.plan.steps:
            if not step.start <= now - QUARTER < step.end and not step.start <= now < step.end:
                continue
            key = f"{step.device}:{step.start.isoformat()}"
            doing = False
            data: dict[str, Any] = {}
            entity: str | None = None
            if step.device == "boiler":
                entity = step.target or ""
                if self._other(entity):
                    key = f"{step.device}:{entity}:{step.start.isoformat()}"
            if entity is not None and step.why != "legionella":
                doing = self.own is not None and self.own.owns(entity)
                data = {
                    "entity": entity,
                    "temp": _float(states.get(entity), "current_temperature"),
                    "sun": step.why == "boiler_sun",
                    "measure_at": (step.end + timedelta(hours=24)).isoformat(),
                }
            elif step.device == "heat_pump":
                # The heat pump that really preheats; with none, the first is followed.
                doing_it = [e for e in s.heat_pumps if self._preheats(e, states)]
                doing = bool(doing_it)
                heat_pump = next(iter(doing_it or s.heat_pumps), "")
                heat = states.get(heat_pump)
                peak_end = step.params.get("peak_end", step.end)
                data = {
                    "temp": _float(heat, "current_temperature"),
                    "band": float(step.value or 1.0),
                    "cool": step.action == "precool",
                    "measure_at": peak_end.isoformat()
                    if isinstance(peak_end, datetime)
                    else step.end.isoformat(),
                }
            elif step.device == "export":
                doing = self.own is not None and self.own.owns(s.export_limit or "")
            found = self.ledger.find(key) or self.ledger.running(step.device, now, entity)
            if found is None and doing:
                found = self.ledger.open(
                    step.device, key, step.start, step.end, step.saving, **data
                )
            if found is not None and step.device in ("boiler", "heat_pump"):
                seen = entity if step.device == "boiler" else heat_pump
                temp = _float(states.get(seen or ""), "current_temperature")
                if temp is not None and found.data.get("cool"):  # how far it cooled down
                    found.data["max"] = min(float(found.data.get("max") or temp), temp)
                elif temp is not None:
                    found.data["max"] = max(float(found.data.get("max") or temp), temp)
        for block in self.ledger.due(now):
            self.ledger.close(block, await self._measured(block), now)
        await self.ledger.save(now)

    async def _measured(self, block: Block) -> float:
        """What a block brought, on what was measured (36.7): an estimate, not a second house."""
        start, end = datetime.fromisoformat(block.start), datetime.fromisoformat(block.end)
        rows = await self.db.fetchall(
            "SELECT start, price, export_price, solar_kwh, house_w FROM energy_quarters "
            "WHERE start >= ? AND start < ? ORDER BY start",
            (start.isoformat(), (end + timedelta(hours=24)).isoformat()),
        )
        during = [r for r in rows if r["start"] < end.isoformat()]
        after = [r for r in rows if r["start"] >= end.isoformat()]

        def average(found: list[Any], key: str) -> float | None:
            values = [float(r[key]) for r in found if r[key] is not None]
            return sum(values) / len(values) if values else None

        if block.part == "boiler":
            first, top = block.data.get("temp"), block.data.get("max")
            paid = average(during, "export_price" if block.data.get("sun") else "price")
            later = average(after, "price")
            if first is None or top is None or paid is None or later is None:
                return block.expected
            hours = 12.0  # on average the stored warmth is used half a day later
            other = self._other(str(block.data.get("entity") or ""))
            share = kept(self.heat.loss_of(other) if self.heat else BOILER_LOSS, hours)
            return max(0.0, float(top) - float(first)) * BOILER_KWH_PER_C * (later * share - paid)
        if block.part == "heat_pump":
            first, top = block.data.get("temp"), block.data.get("max")
            measure_at = datetime.fromisoformat(str(block.data.get("measure_at") or block.end))
            peak = [r for r in after if r["start"] < measure_at.isoformat()]
            paid, later = average(during, "price"), average(peak, "price")
            if first is None or top is None or paid is None or later is None:
                return block.expected
            moved = float(first) - float(top) if block.data.get("cool") else top - float(first)
            degrees = min(float(block.data.get("band") or 1.0), max(0.0, moved))
            hours = (measure_at - start).total_seconds() / 3600 / 2
            share = kept(self.heat.house_loss if self.heat else HOUSE_LOSS, hours)
            return degrees * HOUSE_KWH_PER_C * (later * share - paid)
        if block.part == "export":
            avoided = 0.0
            for r in during:
                sell = r["export_price"]
                spare = float(r["solar_kwh"]) - float(r["house_w"]) * 0.25 / 1000
                if sell is not None and float(sell) < 0 and spare > 0:
                    avoided += spare * -float(sell)
            return avoided
        return block.expected  # an appliance: the plan's own estimate

    # -- savings (E1.9) and base load (E8.17) -----------------------------------------------

    async def _close_day(self, day: str) -> None:
        """A whole day is done: compare it with what it would have cost without HouseMind."""
        assert self.meter is not None
        days = await self.meter.days(400)
        first = self.since.astimezone(self._tz).date().isoformat() if self.since else None
        row = next((d for d in days if d["day"] == day), None)
        if row is None or not row["planning"]:
            return
        model = fit([d for d in days if d["day"] not in (first, day)], self.country_code)
        expected = expected_for(model, row, self.country_code) if model is not None else None
        if expected is None:
            return
        await self.db.execute(
            "UPDATE energy_days SET baseline_kwh = ?, baseline_cost = ? WHERE day = ?",
            (round(expected[0], 3), round(expected[1], 4), day),
        )

    async def _read_once(
        self, name: str, now: datetime, read: Callable[[], Awaitable[dict[str, Any]]]
    ) -> dict[str, Any]:
        """What the energy screen reads, once until a quarter is written, the day turns or
        measuring ends – not at every screen update (code QA 3, punt 18). A copy: whoever
        changes it does not change what is kept."""
        stamp = (self.db.energy_written, self._midnight(now), self.planning(now))
        kept = self._read.get(name)
        if kept is None or kept[0] != stamp:
            kept = self._read[name] = (stamp, await read())
        return copy.deepcopy(kept[1])

    async def savings(self, now: datetime) -> dict[str, Any]:
        return await self._read_once("savings", now, lambda: self._savings(now))

    async def _savings(self, now: datetime) -> dict[str, Any]:
        assert self.meter is not None
        days = await self.meter.days(400)
        compared = [d for d in days if d["planning"] and d["baseline_cost"] is not None]
        total = sum(float(d["baseline_cost"]) - float(d["cost"]) for d in compared)
        kwh = sum(float(d["baseline_kwh"] or 0) - float(d["import_kwh"]) for d in compared)
        # How far that comparison may be off by itself: less than that is no saving, and no loss.
        first = self.since.astimezone(self._tz).date().isoformat() if self.since else None
        model = fit([d for d in days if d["day"] != first], self.country_code)
        miss = uncertainty(model, compared, self.country_code) if model is not None else None
        return {
            "measuring": not self.planning(now),
            "daysLeft": self.baseline_days_left(now),
            "total": round(total, 2),
            "kwh": round(kwh, 1),
            "miss": round(miss, 2) if miss is not None else None,
            "sure": miss is not None and abs(total) > miss,
            "compared": len(compared),
            "days": [
                {
                    "day": d["day"],
                    "cost": round(float(d["cost"]), 2),
                    "expected": round(float(d["baseline_cost"]), 2),
                    "saving": round(float(d["baseline_cost"]) - float(d["cost"]), 2),
                }
                for d in sorted(compared, key=lambda d: d["day"])[-14:]
            ],
        }

    async def insights(self, now: datetime, states: dict[str, State]) -> dict[str, Any]:
        """Base load at night, what it costs a year, and the biggest users now (E8.17)."""
        since = (now - timedelta(days=7)).isoformat()
        rows = await self.db.fetchall(
            "SELECT start, house_w, price FROM energy_quarters WHERE start >= ?", (since,)
        )
        night = [
            float(r["house_w"])
            for r in rows
            if 1 <= datetime.fromisoformat(r["start"]).astimezone(self._tz).hour < 5
        ]
        base = base_load_w(night)
        prices = sorted(float(r["price"]) for r in rows if r["price"] is not None)
        price = prices[len(prices) // 2] if prices else None
        users = []
        for entity_id in self.setup.users:
            state = states.get(entity_id)
            watts = _float(state) if state is not None else None
            if watts is not None and watts > 5:
                users.append((watts, entity_id))
        users.sort(reverse=True)
        return {
            "baseW": round(base) if base is not None else None,
            "baseYearKwh": round(base * 8.76) if base is not None else None,
            "baseYearCost": round(base * 8.76 * price) if base is not None and price else None,
            "users": [{"entity": e, "watts": round(w)} for w, e in users[:5]],
        }

    # -- now and today (E8.17, B-252, B-255) ------------------------------------------------

    async def missing(self, states: dict[str, State], now: datetime) -> list[dict[str, str]]:
        """What Energie misses to make its sum exact, for Check-up (E8.21): a meter in the
        energy settings without any power, a home battery or charge point that is not in the
        energy settings, and a day so far whose sum did not add up. Only said: HouseMind
        changes nothing in Home Assistant."""
        from housemind.energy.battery import empty
        from housemind.energy.flows import FLOOR_DAY_KWH

        s = self.setup
        found: list[dict[str, str]] = []
        if (s.grid_import or s.grid_export) and not s.grid_readings:
            found.append({"what": "grid_power", "name": ""})
        for part in s.solar_parts:
            if part.named and part.energy and not part.readings:
                found.append({"what": "solar_power", "name": part.name})
        for battery in s.batteries:
            if empty(battery, states):
                continue
            if not battery.named:
                found.append({"what": "battery_settings", "name": battery.name})
            elif not battery.powers and not battery.rate:
                found.append({"what": "battery_power", "name": battery.name})
        for charger in s.chargers:
            if not charger.named:
                found.append({"what": "charger_settings", "name": charger.name})
            elif not charger.powers:
                found.append({"what": "charger_power", "name": charger.name})
        today = await self.today(now)
        if float(today.get("gap_kwh") or 0.0) > FLOOR_DAY_KWH:
            found.append({"what": "sum", "name": "", "kwh": f"{float(today['gap_kwh']):.1f}"})
        if self.prices_ahead(states, now) == "missing":
            found.append({"what": "prices_ahead", "name": ""})  # E8.1, audit P1-20
        return found

    def flows_now(self, states: dict[str, State]) -> Now:
        """What flows now: the sun, the grid, each battery and each charge point (E8.21)."""
        rates = self.meter.rates if self.meter is not None else None
        return read_now(self.setup, states, self.signs, rates)

    def _midnight(self, now: datetime) -> datetime:
        local = now.astimezone(self._tz)
        return local.replace(hour=0, minute=0, second=0, microsecond=0)

    async def today(self, now: datetime) -> dict[str, Any]:
        """Today so far, from the closed quarters: kWh in and out, and what it cost."""
        return await self._read_once("today", now, lambda: self._today(now))

    async def _today(self, now: datetime) -> dict[str, Any]:
        rows = await self.db.fetchall(
            "SELECT SUM(import_kwh) AS import_kwh, SUM(export_kwh) AS export_kwh, "
            "SUM(solar_kwh) AS solar_kwh, SUM(battery_in_kwh) AS battery_in_kwh, "
            "SUM(battery_out_kwh) AS battery_out_kwh, SUM(car_kwh) AS car_kwh, "
            "SUM(COALESCE(NULLIF(house_kwh, 0), house_w / 4000.0)) AS house_kwh, "
            "SUM(gap_kwh) AS gap_kwh, "
            "SUM(cost) AS cost, COUNT(*) AS n FROM energy_quarters WHERE start >= ?",
            (self._midnight(now).astimezone(UTC).isoformat(),),
        )
        row = dict(rows[0]) if rows else {}
        return {k: float(v or 0.0) for k, v in row.items()}

    async def month_cost(self, now: datetime) -> float:
        month = now.astimezone(self._tz).strftime("%Y-%m")
        rows = await self.db.fetchall(
            "SELECT SUM(cost) AS cost FROM energy_days WHERE day LIKE ?", (f"{month}-%",)
        )
        return float(rows[0]["cost"] or 0.0) if rows else 0.0

    async def measured(self, now: datetime, hours: int = 12) -> list[dict[str, Any]]:
        """The closed quarters of today, at most the last ``hours``: what really happened, for
        the part of the chart before now (B-253). Power in watts: kWh per quarter × 4000."""
        since = max(self._midnight(now), now - timedelta(hours=hours)).astimezone(UTC)
        rows = await self.db.fetchall(
            "SELECT * FROM energy_quarters WHERE start >= ? ORDER BY start", (since.isoformat(),)
        )
        return [
            {
                "start": datetime.fromisoformat(r["start"]),
                "price": r["price"],
                "solar": float(r["solar_kwh"]) * 4000,
                "house": float(r["house_kwh"]) * 4000 if r["house_kwh"] else float(r["house_w"]),
                "battery": (float(r["battery_in_kwh"]) - float(r["battery_out_kwh"])) * 4000,
                "car": float(r["car_kwh"]) * 4000,
                "grid": (float(r["import_kwh"]) - float(r["export_kwh"])) * 4000,
                "gap": float(r["gap_kwh"] or 0.0) * 4000,
            }
            for r in rows
        ]

    async def _start_of_day(self, now: datetime, states: dict[str, State]) -> None:
        """What each device meter showed when the day began – or when HouseMind first saw it
        today – so 'today' is the difference (E8.17, B-255)."""
        if not self.setup.device_meters:
            return
        day = now.astimezone(self._tz).date().isoformat()
        same_day = self._day_start.get("day") == day
        values = dict(self._day_start.get("values") or {}) if same_day else {}
        changed = not same_day
        for entity_id in self.setup.device_meters:
            value = _float(states.get(entity_id))
            if value is None:
                continue
            before, self._meter_seen[entity_id] = self._meter_seen.get(entity_id), value
            unit = str((states[entity_id].attributes or {}).get("unit_of_measurement") or "")
            most = MOST_KW / 4 * (1000 if unit.lower() == "wh" else 1)
            slip = before is not None and value - before > most  # it said 0 for a moment
            if entity_id not in values or slip:
                values[entity_id] = value
                changed = True
        if changed:
            self._day_start = {"day": day, "values": values}
            await self.db.set_setting(DAY_START, self._day_start)

    def users_today(self, states: dict[str, State]) -> list[tuple[str, float]]:
        """The biggest users of today in kWh, from the devices in the energy settings (E8.17)."""
        start = self._day_start.get("values") or {}
        found = []
        for entity_id in self.setup.device_meters:
            now_value, then = _float(states.get(entity_id)), start.get(entity_id)
            if now_value is None or not isinstance(then, int | float):
                continue
            unit = str((states[entity_id].attributes or {}).get("unit_of_measurement") or "")
            used = (now_value - then) / (1000 if unit.lower() == "wh" else 1)
            if used > 0.01:
                found.append((entity_id, used))
        return sorted(found, key=lambda x: -x[1])[:5]

    async def _read_solar(self, now: datetime) -> None:
        if self._solar_read is not None and now - self._solar_read < timedelta(hours=1):
            return
        self._solar_read = now
        try:
            self.solar = await self.ha.solar_forecast()
        except Exception:
            self.solar = {}

    @property
    def _tz(self) -> ZoneInfo:
        return ZoneInfo(self.time_zone)

    def outdoor(self, states: dict[str, State]) -> float | None:
        """How cold it is, from the weather source the house goes by, else the next that says."""
        for entity_id in sources(states, self.weather_source):
            value = states[entity_id].attributes.get("temperature")
            if isinstance(value, int | float):
                return float(value)
        return None

    # -- what HouseMind expects -----------------------------------------------------------

    def forecast(self, states: dict[str, State], now: datetime) -> list[Slot]:
        """Price, sun and own use for every quarter of the coming 36 hours."""
        assert self.profiles is not None
        start = quarter_floor(now)
        quarters = int(HORIZON / QUARTER)
        raw = self.raw_prices(states, start, quarters)
        export = self.raw_export(states, start, quarters)
        market = self._market(states)
        sun = watts_at(self.solar, [start + q * QUARTER for q in range(quarters)])
        slots = []
        for q in range(quarters):
            moment = start + q * QUARTER
            buy, sell = prices_for(self.country, raw[q], market, moment, export[q])
            local = moment.astimezone(self._tz)
            index = local.hour * 4 + local.minute // 15
            dtype = day_type(local.date(), self.country_code).value
            solar_w = sun[q]
            if solar_w is None:
                solar_w = self.profiles.get("solar", "all", index) or 0.0
            house_w = self.profiles.get("house", dtype, index) or DEFAULT_HOUSE_W
            slots.append(Slot(moment, buy, sell, max(0.0, solar_w), max(0.0, house_w)))
        return slots

    # -- the plan and carrying it out (H10.2) ---------------------------------------------

    def planning(self, now: datetime) -> bool:
        """After the baseline the plan acts; before, HouseMind only measures (E1.9)."""
        return self.since is not None and now - self.since >= BASELINE

    def baseline_days_left(self, now: datetime) -> int:
        if self.since is None:
            return BASELINE.days
        return max(0, BASELINE.days - (now - self.since).days)

    def _own_legionella(self, boiler: str, states: dict[str, State]) -> bool:
        """The boiler has its own legionella programme (E8.12): a mode or a control."""
        if boiler in self.setup.boiler_legionella:
            return True
        options = (states.get(boiler) or State("", "", {}, datetime.min)).attributes.get(
            "operation_list"
        )
        return any("legion" in str(o).lower() for o in options or [])

    def _preheats(self, heat_pump: str, states: dict[str, State]) -> bool:
        """The heat pump is set warmer – or, cooling, colder – than people set it: the plan
        preheats or precools with it."""
        wish = _float(states.get(heat_pump), "temperature")
        base = self._heat_bases.get(heat_pump)
        return wish is not None and base is not None and abs(wish - base) >= 0.4

    # -- the legionella round (E8.12) -------------------------------------------------------

    def _follow_water(self, states: dict[str, State], now: datetime) -> None:
        """When each boiler was last hot enough against legionella: its water measured, or,
        without a thermometer, set to 60 °C for the length of a round (audit P2-10)."""
        for entity in self.setup.boilers:
            state = states.get(entity)
            water = _float(state, "current_temperature")
            target = _float(state, "temperature")
            if not _runs(state) or (water is None and (target is None or target < HOT_C)):
                self._hot_since.pop(entity, None)
                continue
            owned = self.own.items.get(entity) if self.own is not None else None
            if water is None:
                begun = datetime.fromisoformat(owned.last or owned.at) if owned else now
                if now - self._hot_since.setdefault(entity, begun) < HELD:
                    continue
            elif water < HOT_C:
                continue
            last = self._legionella_at.get(entity)
            ago = now - datetime.fromisoformat(last) if last is not None else None
            if ago is None or ago >= QUARTER:
                self._legionella_at[entity] = now.isoformat()
            if ago is None or ago >= timedelta(hours=12):  # not still warm from the last time
                self._rounds[entity] = {} if owned else {"self": True}

    def _missed_rounds(self, now: datetime) -> None:
        """A round of HouseMind that is over and never got to 60 °C: again tomorrow, and after
        three of them once a week – and Energie says so."""
        for step in self.plan.steps if self.plan is not None else ():
            entity = step.target or ""
            if step.why != "legionella" or step.end > now:
                continue
            if self.own is None or not self.own.owns(entity):
                continue  # it was never carried out
            last = self._legionella_at.get(entity)
            if last is None or datetime.fromisoformat(last) < step.start:
                short = int(self._rounds.get(entity, {}).get("short") or 0) + 1
                self._rounds[entity] = {"short": short, "tried": now.isoformat()}

    def _legionella(
        self, entity: str, states: dict[str, State], base: float, now: datetime
    ) -> tuple[bool, datetime | None]:
        """Whether this boiler needs a round, and before when. HouseMind's own come a day early,
        so there is a cheap moment to choose before the week is over; a boiler that gets there
        by itself is first given its whole week (E8.12, audit P2-09)."""
        if self._own_legionella(entity, states) or base >= HOT_C or self._too_cold(entity, states):
            return False, None
        about = self._rounds.get(entity, {})
        last = self._legionella_at.get(entity)
        week = datetime.fromisoformat(last) + timedelta(days=7) if last else now
        if now < (week if about.get("self") else week - timedelta(days=1)):
            return False, None
        if about.get("tried"):  # it did not get there: the next day, later on once a week
            wait = timedelta(days=7) if int(about.get("short") or 0) >= MANY else RETRY
            if now - datetime.fromisoformat(about["tried"]) < wait:
                return False, None
        if not self.planning(now):
            return True, None  # shown, not done yet (E8.8)
        by = datetime.fromisoformat(about["by"]) if about.get("by") else None
        if by is None or by <= now:
            by = max(week, now + timedelta(days=1))
            self._rounds[entity] = {**about, "by": by.isoformat()}
        return True, by

    def _too_cold(self, entity: str, states: dict[str, State]) -> bool:
        """The boiler itself cannot be set to 60 °C."""
        top = _float(states.get(entity), "max_temp")
        return top is not None and top < HOT_C

    def not_hot(self, states: dict[str, State]) -> list[str]:
        """The boilers HouseMind cannot do a round against legionella with: they cannot be set
        to 60 °C, or did not get there three times."""
        return [
            entity
            for entity in self.setup.boilers
            if not self._own_legionella(entity, states)
            and (
                self._too_cold(entity, states)
                or int(self._rounds.get(entity, {}).get("short") or 0) >= MANY
            )
        ]

    def _boiler(
        self, entity: str, states: dict[str, State], now: datetime, slots: list[Slot]
    ) -> Boiler | None:
        """One boiler for the plan; none when it is off or does not tell what it is set to."""
        state = states.get(entity)
        if not _runs(state):
            return None
        target = _float(state, "temperature")
        owned = self.own.items.get(entity) if self.own is not None else None
        if owned is not None:  # what people set it to, not what HouseMind made of it
            before = _float(State(entity, owned.before, {}, now))
            self._boiler_bases[entity] = before if before is not None else target or 0.0
        elif target is not None:
            self._boiler_bases[entity] = target
        base = self._boiler_bases.get(entity)
        if not base:
            return None
        current = _float(state, "current_temperature")
        other = self._other(entity)
        use: list[float] = []
        heated: list[float] = []
        for slot in slots if self.profiles is not None else []:
            assert self.profiles is not None
            local = slot.start.astimezone(self._tz)
            dtype = day_type(local.date(), self.country_code).value
            index = local.hour * 4 + local.minute // 15
            use.append(self.profiles.get(_named("boiler_use", other), dtype, index) or 0.0)
            heated.append(self.profiles.get(_named("boiler_heat", other), dtype, index) or 0.0)
        due, by = self._legionella(entity, states, base, now)
        return Boiler(
            entity,
            base,
            current,
            use=tuple(use),
            heat=tuple(heated),
            loss=self.heat.loss_of(other) if self.heat else BOILER_LOSS,
            max_c=_float(state, "max_temp"),
            sensed=current is not None,
            legionella_due=due,
            legionella_by=by,
        )

    def start_state(
        self, states: dict[str, State], now: datetime, slots: list[Slot] | None = None
    ) -> Start:
        s = self.setup
        self._follow_water(states, now)
        # Only a heat pump that heats or cools can store something in the house (E7.1).
        modes = {e: st.state for e in s.heat_pumps if (st := states.get(e)) is not None}
        active = [e for e, mode in modes.items() if mode in ("heat", "cool")]
        cooling = bool(active) and all(modes[e] == "cool" for e in active)
        for heat_pump in s.heat_pumps:
            wish = _float(states.get(heat_pump), "temperature")
            if wish is not None and self.heat_offset(heat_pump) == 0.0:
                self._heat_bases[heat_pump] = wish
        known = [self._heat_bases[e] for e in active if e in self._heat_bases]
        boilers = [self._boiler(e, states, now, slots or []) for e in s.boilers]
        ready = []
        for appliance in s.appliances:
            state = states.get(appliance.ready)
            if state is not None and state.state == "on":
                ready.append(appliance.start)
        self._started = {e: until for e, until in self._started.items() if until > now}
        model = self.heat
        start = Start(
            boilers=tuple(b for b in boilers if b is not None),
            heat_base=known[0] if known else None,
            appliances_ready=tuple(ready),
            month_peak_kw=self.month_peak(now),
            has_heat_pump=bool(active),
            has_export_limit=bool(s.export_limit),
            capacity_minimum_kw=self.country.capacity_minimum_kw,
            house_loss=model.house_loss if model else HOUSE_LOSS,
            young=model.young(now) if model else True,
            resting=self.resting(now),
            euro=money.per_euro(self.country.currency),
            cooling=cooling,
            running=self._running(now, cooling),
            busy_until=tuple(self._started.values()),
            lived=tuple(self.lived_in(s.start) for s in slots or []) if self.lived_in else (),
        )
        if peak_limit(start, self.settings)[0] is None:
            return start
        return replace(start, grid_now_w=self._grid_now(states, now))

    def _running(self, now: datetime, cooling: bool) -> tuple[Step, ...]:
        """The blocks of the last plan that began and are not over: they are finished (E8.8)."""
        return tuple(
            step
            for step in (self.plan.steps if self.plan is not None else ())
            if step.start <= now < step.end
            and (
                step.device == "boiler"
                or (step.device == "heat_pump" and cooling == (step.action == "precool"))
            )
        )

    # -- the peak of a quarter (E8.14) --------------------------------------------------------

    def _own_load(self, states: dict[str, State], moment: datetime) -> float:
        """What HouseMind's own blocks were expected to use in this quarter (W), when it really
        carried them out."""
        if self.plan is None or not self.plan.slots or self.own is None:
            return 0.0
        i = int((moment - self.plan.slots[0].start) / QUARTER)
        if not 0 <= i < len(self.plan.slots):
            return 0.0
        heats = any(self.own.owns(boiler) for boiler in self.setup.boilers)
        stores = any(self._preheats(e, states) for e in self.setup.heat_pumps)
        return (self.plan.boiler_w[i] if heats else 0.0) + (
            self.plan.extra_w[i] if stores or self._started else 0.0
        )

    def _grid_now(self, states: dict[str, State], now: datetime) -> float | None:
        """What the house takes from the grid now, without what HouseMind itself runs."""
        watts = self.flows_now(states).grid.watts
        return max(0.0, watts - self._own_load(states, now)) if watts is not None else None

    async def _load_peaks(self, now: datetime) -> None:
        saved = await self.db.get_setting(PEAKS)
        if isinstance(saved, dict):
            self._peaks = {str(k): float(v) for k, v in saved.items() if isinstance(v, int | float)}
            return
        # The first time: this month so far, from the quarters already kept. A meter that counts
        # once an hour shows four times too much after three quarters of nothing: left out.
        local = now.astimezone(self._tz)
        begin = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        rows = await self.db.fetchall(
            "SELECT import_kwh AS kwh FROM energy_quarters WHERE start >= ? ORDER BY start",
            (begin.astimezone(UTC).isoformat(),),
        )
        kwh = [float(row["kwh"]) for row in rows]
        real = [
            k for i, k in enumerate(kwh) if any(kwh[max(0, i - 1) : i]) or any(kwh[i + 1 : i + 2])
        ]
        if real:
            self._peaks = {local.strftime("%Y-%m"): max(real) * 4}

    async def _note_peak(self, quarter: Quarter, month: str) -> None:
        """This month's highest quarter-hour power, as a capacity tariff counts it."""
        if quarter.peak_kw is None or quarter.peak_kw <= self._peaks.get(month, 0.0):
            return
        self._peaks[month] = round(quarter.peak_kw, 3)
        self._peaks = {m: self._peaks[m] for m in sorted(self._peaks)[-13:]}
        await self.db.set_setting(PEAKS, self._peaks)

    def month_peak(self, now: datetime) -> float | None:
        """This month's highest measured quarter-hour power; None when nothing measured it."""
        return self._peaks.get(now.astimezone(self._tz).strftime("%Y-%m"))

    def peak_known(self, now: datetime) -> bool:
        """Whether a quarter's power can be measured here: a power sensor of the grid, or a
        counter that keeps counting."""
        return bool(self.setup.grid_readings) or self.month_peak(now) is not None

    def replan(self, states: dict[str, State], now: datetime, force: bool = False) -> Plan | None:
        """Plan again every quarter, and at once on new prices (B-37)."""
        if not self.setup.has_any:
            return None
        prices = self.coming.series(states.get(self.setup.price or ""), now.astimezone(self._tz))
        key = (quarter_floor(now), prices[-1].end if prices else None)
        if not force and key == self._plan_key and self.plan is not None:
            return self.plan
        self._plan_key = key
        self._follow_water(states, now)
        self._missed_rounds(now)
        slots = self.forecast(states, now)
        self.plan = make_plan(slots, self.start_state(states, now, slots), self.settings, now)
        return self.plan

    def heat_offset(self, entity_id: str) -> float:
        """Comfort-band shift for a heat pump while the plan preheats, or – below zero – while
        it precools (E8.10)."""
        if entity_id not in self.setup.heat_pumps or self.plan is None or self.idle:
            return 0.0
        now = self.clock.now()
        if not self.planning(now):
            return 0.0
        step = self.plan.now(now).get("heat_pump")
        if step is None:
            return 0.0
        band = float(step.value or 0.0)
        return -band if step.action == "precool" else band

    def has_set(self, entity_id: str) -> bool:
        """This device is set by the energy plan now, and goes back by it (E8.16)."""
        return self.own is not None and self.own.owns(entity_id)

    def store_request(
        self, entity_id: str, wanted: float, now: datetime, area_of: Any
    ) -> ActionRequest | None:
        """The heat pump a little warmer – or colder – before the peak: a step of the energy plan
        like the boiler's, with its own step in Klaar voor autonomie? (E8.10, E8.8)."""
        step = self.plan.now(now).get("heat_pump") if self.plan is not None else None
        if step is None:
            return None
        data = {"temperature": wanted}
        return self._request(
            entity_id, "climate.set_temperature", data, "energy_heat_pump", step, "", now, area_of
        )

    def _request(
        self,
        entity: str,
        action: str,
        data: dict[str, Any],
        skill: str,
        step: Step | None,
        why: str,
        now: datetime,
        area_of: Any,
        **facts: Any,
    ) -> ActionRequest:
        area = _whole_house(area_of)(entity)
        facts.setdefault("block", self._block(skill, step))
        params = {
            k: v.astimezone(self._tz).strftime("%H:%M") if isinstance(v, datetime) else v
            for k, v in (step.params if step is not None else {}).items()
        }
        return ActionRequest(
            Layer.PLANNER,
            entity,
            action,
            data,
            reason="energy",
            skill=skill,
            area_id=area.id if area else None,
            created_at=now,
            facts={
                "why": step.why if step is not None else why,
                "params": params,
                "currency": money.sign(self.country.currency),
                "context": f"energy|{now.astimezone(self._tz).strftime('%H:%M')}",
                **facts,
            },
        )

    def _block(self, skill: str, step: Step | None) -> str:
        """What one question and one situation of learning is about (E8.8): one step of the
        plan (its end stays the same when the plan is made again each quarter)."""
        return f"{skill}:{step.action}:{step.end.isoformat()}" if step is not None else skill

    def block_end(self, skill: str, now: datetime) -> datetime | None:
        """Until when a "Do it" for this part of energy counts (E8.8, B-217)."""
        device = {
            "energy_boiler": "boiler",
            "energy_heat_pump": "heat_pump",
            "energy_export": "export",
        }.get(skill)
        steps = self.plan.now(now).values() if self.plan is not None and device else []
        return max((x.end for x in steps if x.device == device), default=None)

    def requests(
        self, states: dict[str, State], now: datetime, area_of: Any
    ) -> list[ActionRequest]:
        """What must change right now to follow the plan – as action requests for the gate.
        What the plan no longer needs goes back to what it was before HouseMind (B-203)."""
        area_of = _whole_house(area_of)
        if not self.planning(now):
            # During the baseline HouseMind steers nothing (E1.9, E8.8).
            return self.give_back(states, now, "measuring", None, area_of)
        if self.plan is None:
            return []
        s = self.setup
        steps = self.plan.now(now)
        out: list[ActionRequest] = []

        def request(
            entity: str,
            action: str,
            data: dict[str, Any],
            skill: str,
            step: Step | None,
            why: str,
            **facts: Any,
        ) -> None:
            out.append(self._request(entity, action, data, skill, step, why, now, area_of, **facts))

        def give_back(entity: str | None, why: str) -> None:
            if entity and self.own is not None and self.own.owns(entity):
                out.extend(self.give_back(states, now, why, {entity}, area_of))

        # Boilers (E8.10): extra warm in their window, back to what they were afterwards.
        for boiler in s.boilers:
            step = steps.get(f"boiler:{boiler}")
            if step is not None and step.value:
                target = float(step.value)
                current_target = _float(states.get(boiler), "temperature")
                if current_target is not None and abs(current_target - target) >= 0.5:
                    request(
                        boiler,
                        "water_heater.set_temperature",
                        {"temperature": target},
                        "energy_boiler",
                        step,
                        "boiler_back",
                    )
            else:
                give_back(boiler, "boiler_back")

        # The heat pump that stored warmth for the peak goes back once it is there (E8.16); it is
        # set by the room's own rule, which knows whether they are up (brain/skills.py).
        if "heat_pump" not in steps:
            for heat_pump in s.heat_pumps:
                give_back(heat_pump, "heat_pump_back")

        # Appliances that allow a remote start (E3.4).
        for appliance in s.appliances:
            step = steps.get(f"appliance:{appliance.start}")
            ready = states.get(appliance.ready)
            if step is not None and ready is not None and ready.state == "on":
                action = (
                    "button.press" if appliance.start.startswith("button.") else "switch.turn_on"
                )
                request(appliance.start, action, {}, "energy_appliance", step, "appliance_cheapest")

        # Giving back at a negative price (E8.13): back to exactly what it was, never to the
        # maximum, so a lower limit set by a person or the law stays (E8.16).
        if s.export_limit:
            step = steps.get("export")
            limit = states.get(s.export_limit)
            now_value = _float(limit)
            if step is not None:
                if limit is not None and now_value is not None and abs(now_value) > 0.5:
                    request(
                        s.export_limit,
                        "number.set_value",
                        {"value": 0.0},
                        "energy_export",
                        step,
                        "export_normal",
                        unit=str(limit.attributes.get("unit_of_measurement") or ""),
                    )
            else:
                give_back(s.export_limit, "export_normal")
        return out


BASELINE = timedelta(days=14)  # E1.9: the first two weeks HouseMind only measures


def _runs(state: State | None) -> bool:
    """A boiler that is there and not switched off."""
    return state is not None and state.available and state.state != "off"


def _named(name: str, other: str) -> str:
    """What is learned about one boiler: the first keeps the plain name, the others their own."""
    return f"{name}:{other}" if other else name


def _float(state: State | None, attribute: str | None = None) -> float | None:
    if state is None:
        return None
    raw = state.attributes.get(attribute) if attribute else state.state
    try:
        return float(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def _shows(state: State | None, action: str, data: dict[str, Any]) -> bool:
    """The entity already shows what this action would set."""
    if state is None:
        return False
    if action == "select.select_option":
        return state.state == str(data.get("option"))
    if action.endswith("turn_on"):
        return state.state == "on"
    if action.endswith("turn_off"):
        return state.state == "off"
    if action == "number.set_value":
        current = _float(state)
        return current is not None and abs(current - float(data.get("value", 0))) < 0.5
    return False


_HOUSE = Area(WHOLE_HOUSE, "")


def _whole_house(area_of: Any) -> Any:
    """An energy device without a room learns for the whole house (E8.8): never Observe
    forever only because Home Assistant has no room for it."""
    if getattr(area_of, "whole_house", False):
        return area_of

    def find(entity_id: str) -> Area:
        return area_of(entity_id) or _HOUSE

    find.whole_house = True  # type: ignore[attr-defined]
    return find
