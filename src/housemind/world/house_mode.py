"""House mode: home, away, sleep, vacation, guests (H3.1, E2.8).

Rules (simple, explainable, tunable later by learning):
- away: no resident home (phones) and no human occupancy anywhere for 10 minutes;
- vacation: away for more than 24 hours (offered as a proposal, not forced);
- guests: occupancy while no resident is home for more than 3 minutes – could also be
  someone unexpected, so it is reported, and treated carefully (E2.8);
- sleep: at night, residents home, no activity in living areas for 20 minutes and the
  bedroom lights off; wake-up on activity outside bedrooms after 05:00. Nothing moving is no
  sleep yet where only a motion sensor watches, or nothing at all: someone may sit still
  there. Then it also takes a sign: the usual bedtime, somebody put the lamps there out this
  evening – or HouseMind did, and nobody moved for an hour: who still reads waves for light –
  or, while no bedtime is learned, an hour of quiet late at night. A television that plays is
  someone (E3.46). Well before the usual time to get up, who is up for a moment – a glass of
  water, the toilet – wakes nobody else: the house is up once they stay up;
- a house where Home Assistant can follow nobody's phone is lived in all the same (E3.31): it
  is empty after a door and then nobody, or after hours of nothing by day, never by night;
- a person may set the mode by hand; that holds until the next clear transition: who is
  home changes, 12 hours pass, or – for home or sleep – the night begins or ends, so
  that 'home' chosen in the afternoon does not keep the house awake all night;
- the alarm (E9.10, 16.6): armed away is a strong sign for away – at once, without the ten
  minutes – and armed night for sleep; while it is armed for the night the house stays
  asleep.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from enum import StrEnum

QUIET = timedelta(minutes=20)  # nothing in the living rooms: asleep, with a sign of it
# Without a phone to follow (E3.31): nobody seen for this long after a door, or for hours.
DOOR_THEN_NOBODY = timedelta(minutes=20)
SAME_MOMENT = timedelta(minutes=1)  # the hall still sees who just went out of the door
HOURS_OF_NOBODY = timedelta(hours=4)
# … and while no outside door moved since the last sure sign of a person: they are still in, also
# when all that is seen may be the pet.
STAYED_AT_MOST = timedelta(hours=12)
STILL_LEAVING = timedelta(minutes=10)  # after "away" by hand: who is seen now is on the way out
HERE_AGAIN = timedelta(hours=2)  # on vacation: longer than someone who waters the plants
# The alarm on for a house without people (E9.10).
ARMED_EMPTY = frozenset({"armed_away", "armed_vacation"})
# Going to bed without a sensor that sees someone sit still (E3.46).
BED_EARLIER = timedelta(minutes=30)  # from this long before the usual bedtime
LAMPS_OUT_FROM = 19  # lamps that went out this evening, not this morning
LATE_CLOCK, LATE_QUIET = time(23, 30), timedelta(hours=1)
# Up long before the usual time (E3.46): only who stays up this long is getting up.
UP_EARLY, STAYS_UP = timedelta(minutes=30), timedelta(minutes=10)
A_PAUSE = timedelta(minutes=5)  # nothing seen for this long: they went back to bed
UP_BY_CLOCK = 9  # a house where nothing senses anyone is up by then


def night_by_clock(local: datetime) -> bool:
    """The house's night by the clock: from 21:00 until 05:00."""
    return local.hour >= 21 or local.hour < 5


class HouseMode(StrEnum):
    HOME = "home"
    AWAY = "away"
    SLEEP = "sleep"
    VACATION = "vacation"
    GUESTS = "guests"


@dataclass(frozen=True, slots=True)
class ModeInputs:
    now_local: datetime
    residents_home: int
    occupied_areas: frozenset[str]
    living_activity: datetime | None  # last activity in non-bedroom areas
    bedroom_lights_on: bool
    alarm: str | None = None  # the state of "the alarm", if the house has one
    # Can Home Assistant tell of anyone whether they are home (E3.31)?
    followed: bool = True
    seen_at: datetime | None = None  # last time anyone was seen indoors, perhaps the pet
    person_at: datetime | None = None  # … and surely a person: a hand, a room without pets
    door_at: datetime | None = None  # a door of the house last opened or closed
    shut_in: bool = False  # no such door moved since the last sure sign of a person
    senses: bool = True  # is there anything indoors that senses people?
    # The living rooms (E3.46): does a sensor there see someone sit still, does something play,
    # and since when are all their lamps out, after one was on – by a hand, or by HouseMind?
    sees_still: bool = True
    playing: bool = False
    lamps_out_at: datetime | None = None
    lamps_out_by_hand: bool = True
    lamps_on: bool = False  # one of them burns
    bedroom_activity: datetime | None = None  # last movement in a bedroom
    bed_at: datetime | None = None  # this evening's usual bedtime, when it is learned
    up_at: datetime | None = None  # this morning's usual time to get up, when it is learned


@dataclass(slots=True)
class HouseModeMachine:
    mode: HouseMode = HouseMode.HOME
    since: datetime | None = None
    manual: bool = False
    # People said themselves that nobody is home, and it is still so – also once ``manual`` is over.
    said_empty: bool = False
    _empty_since: datetime | None = None
    _strangers_since: datetime | None = None
    suggest_vacation: bool = False
    guests_unconfirmed: bool = False
    _manual_residents: int | None = None
    _fewer_at: datetime | None = None  # "away" by hand: when the last of them really left
    # Residents without a phone of their own in HA, such as children (E3.31): someone inside
    # while every phone is away is someone at home, not an unexpected visitor.
    phoneless: bool = False
    # Home Assistant can follow nobody (E3.31): everyone here is without a phone.
    followed: bool = True
    # One of the residents cannot be followed, whatever the others' phones say (E3.31).
    unfollowed: bool = False
    # Someone inside while no phone is at home, at the last look.
    without_phone_in: bool = False
    _began: datetime | None = None
    _here_again: datetime | None = None
    _up_since: datetime | None = None  # who is up long before the usual time, since when
    # "Zijn jullie op vakantie?" was answered no: not asked again until someone is home (E3.40).
    vacation_declined: bool = False

    @property
    def without_phone(self) -> bool:
        """Someone inside may be a resident without a phone to follow (E3.31): said by an
        administrator, or because Home Assistant can follow nobody here."""
        return self.phoneless or not self.followed

    @property
    def maybe_someone(self) -> bool:
        """Also when Home Assistant cannot follow one of the residents: for the alarm alone,
        which then never goes on by itself for an empty house (E9.11). What a sensor sees where
        pets may be stays the pet: who is home goes by the phones there are (E3.36)."""
        return self.without_phone or self.unfollowed

    def set_manual(self, mode: HouseMode, now: datetime, residents: int | None = None) -> None:
        """A person chose the mode; it holds until who is home changes (or 12 hours), and
        home or sleep also until the night begins or ends (E3.39). Vacation then lasts until
        a resident comes home (E3.40). ``residents``: how many are home at that moment, so whoever
        comes in a second later is seen as coming home."""
        self.mode, self.since, self.manual = mode, now, True
        self.said_empty = mode in (HouseMode.AWAY, HouseMode.VACATION)
        self.guests_unconfirmed = False
        self._manual_residents, self._fewer_at = residents, None
        if mode is HouseMode.VACATION:
            self.suggest_vacation = False

    def _on_vacation(self, i: ModeInputs) -> bool:
        """Vacation lasts until a resident comes home (E3.40) – not when the last ones leave
        after it was turned on; also one without a phone, once they stay (B-594). Someone inside
        while no resident is home is reported."""
        now = i.now_local
        self.followed = i.followed
        if self._without_phone_too(i) and self._stays(i):
            self.manual, self._manual_residents, self._here_again = False, None, None
            self.guests_unconfirmed = False
            return self._switch(HouseMode.HOME, now)
        before = self._manual_residents
        self._manual_residents = i.residents_home
        if before is not None and i.residents_home > before:
            self.manual, self._manual_residents = False, None
            self.guests_unconfirmed = False
            return self._switch(HouseMode.HOME, now)
        if i.residents_home == 0 and i.occupied_areas:
            self._strangers_since = self._strangers_since or now
            if now - self._strangers_since >= timedelta(minutes=3):
                self.guests_unconfirmed = True
        else:
            self._strangers_since = None
        return False

    def _switch(self, mode: HouseMode, now: datetime) -> bool:
        if mode is self.mode:
            return False
        self.mode, self.since, self.manual = mode, now, False
        self.said_empty = False
        if mode is HouseMode.HOME:
            self._empty_since = None  # they are in now, however long it was empty before
        return True

    def chosen_with(self) -> int | None:
        """How many residents were home when a person chose the mode that holds now: kept over a
        restart, so who came home meanwhile is noticed."""
        return self._manual_residents if self.manual else None

    def restore(self, mode: HouseMode, since: datetime, said: bool, residents: int | None) -> None:
        """The mode from before a restart (E3.40): what a person chose is still their choice."""
        if residents is not None:
            self.set_manual(mode, since)
            self._manual_residents = residents
        self.mode, self.since, self.said_empty = mode, since, said

    def update(self, i: ModeInputs) -> bool:
        """Re-evaluate; returns True when the mode changed."""
        now = i.now_local
        self.without_phone_in = i.residents_home == 0 and bool(i.occupied_areas)
        if self.mode is HouseMode.VACATION:
            return self._on_vacation(i)
        if self.manual:
            if self._manual_residents is None:
                self._manual_residents = i.residents_home
            expired = self.since is not None and now - self.since.astimezone(
                now.tzinfo
            ) >= timedelta(hours=12)
            # Home or sleep chosen by day ends when the night begins, chosen at night when it
            # ends: the house goes on by itself from there.
            turned = (
                self.mode in (HouseMode.HOME, HouseMode.SLEEP)
                and self.since is not None
                and night_by_clock(self.since.astimezone(now.tzinfo)) != night_by_clock(now)
            )
            away = self.mode is HouseMode.AWAY
            back = away and self._without_phone_too(i) and self._seen_again(i)
            if away and i.residents_home < self._manual_residents:  # "we are leaving", and they do
                self._manual_residents, self._fewer_at = i.residents_home, now
            # … but one of them stays at home all the same.
            back = back or (
                i.residents_home > 0
                and self._fewer_at is not None
                and now - self._fewer_at >= STILL_LEAVING
            )
            if (
                i.residents_home == self._manual_residents
                and not expired
                and not turned
                and not back
            ):
                self.followed = i.followed
                return False
            self.manual = False
        anyone_inside = bool(i.occupied_areas)
        residents = i.residents_home or int(self._perhaps_home(i, anyone_inside))
        # Empty house
        if residents == 0 and not anyone_inside:
            self._strangers_since = None
            self._empty_since = self._empty_since or now
            if self.mode in (HouseMode.HOME, HouseMode.SLEEP, HouseMode.GUESTS):
                armed = i.alarm in ARMED_EMPTY  # a strong sign: no need to wait (16.6)
                if armed or now - self._empty_since >= timedelta(minutes=10):
                    return self._switch(HouseMode.AWAY, now)
            if (
                self.mode is HouseMode.AWAY
                and self.since
                and now - self.since >= timedelta(hours=24)
                and not self.vacation_declined
            ):
                self.suggest_vacation = True
            return False
        self._empty_since = None
        # Someone inside but no resident home
        if residents == 0 and anyone_inside:
            self._strangers_since = self._strangers_since or now
            if self.mode is not HouseMode.GUESTS and now - self._strangers_since >= timedelta(
                minutes=3
            ):
                self.guests_unconfirmed = not self.manual
                return self._switch(HouseMode.GUESTS, now)
            return False
        self._strangers_since = None
        self.suggest_vacation = False
        self.vacation_declined = False
        # Residents home
        if self.mode in (HouseMode.AWAY, HouseMode.VACATION, HouseMode.GUESTS):
            self.guests_unconfirmed = False
            return self._switch(HouseMode.HOME, now)
        hour = now.hour
        night = night_by_clock(now) or self._sleeps_by_day(i)
        quiet = i.living_activity is None or now - i.living_activity >= QUIET
        if self.mode is HouseMode.HOME and i.alarm == "armed_night":
            return self._switch(HouseMode.SLEEP, now)  # armed for the night: asleep (16.6)
        if (
            self.mode is HouseMode.HOME
            and night
            and quiet
            and not i.bedroom_lights_on
            and self._gone_to_bed(i)
        ):
            return self._switch(HouseMode.SLEEP, now)
        if (
            self.mode is HouseMode.SLEEP
            and i.alarm != "armed_night"
            and hour >= 5
            and (self._is_up(i) or self._up_by_now(i))
        ):
            return self._switch(HouseMode.HOME, now)
        return False

    def _perhaps_home(self, i: ModeInputs, anyone_inside: bool) -> bool:
        """No phone at home: is someone there all the same (E3.31)? With the alarm on for an
        empty house, someone inside is not taken for a resident because no phone says so."""
        self.followed = i.followed
        if anyone_inside:
            return self.phoneless or (not i.followed and i.alarm not in ARMED_EMPTY)
        return not i.followed and not self._left(i)

    def _without_phone_too(self, i: ModeInputs) -> bool:
        """Whoever comes home may have no phone to tell (E3.31): nobody can be followed, or one
        of the residents cannot – a child after school, while the parents said "we are leaving"
        (B-594). Not with the alarm on for an empty house, where someone can be followed."""
        return not i.followed or (self.maybe_someone and i.alarm not in ARMED_EMPTY)

    def _seen_again(self, i: ModeInputs) -> bool:
        """Someone is seen in the house since it became empty – not who was still leaving, and
        not the pet (E3.36): surely a person, or anyone after an outside door moved."""
        if self.since is None:
            return False
        empty = self.since.astimezone(i.now_local.tzinfo) + STILL_LEAVING
        if i.person_at is not None and i.person_at > empty:
            return True
        if i.door_at is None or i.door_at <= empty or i.seen_at is None:
            return False
        return i.seen_at >= i.door_at - SAME_MOMENT

    def _stays(self, i: ModeInputs) -> bool:
        """On vacation without a phone to follow: surely a person, and still there two hours
        later, they are back. Shorter is someone who waters the plants, and that is reported –
        also when the cat walks about after they went out of the door again (E3.36, B-593). A
        door in between ends nothing by itself: they walk the dog and are back (B-594)."""
        now, person = i.now_local, i.person_at
        if (
            person is None
            or i.seen_at is None
            or not self._seen_again(i)
            or now - i.seen_at >= HERE_AGAIN
        ):
            self._here_again = None
            return False
        went = not i.shut_in if i.door_at is not None else None  # out again, after they were seen
        if went is not False and now - person >= (HERE_AGAIN if went else HOURS_OF_NOBODY):
            self._here_again = None
            return False
        self._here_again = self._here_again or person
        return (i.seen_at if went is False else person) - self._here_again >= HERE_AGAIN

    def _left(self, i: ModeInputs) -> bool:
        """Nobody can be followed and nobody is seen: did they all leave? Someone sitting still
        or asleep is not seen either, so it takes a door and then nobody, or hours of nobody –
        by day only, and not before the house usually gets up."""
        now = i.now_local
        if i.alarm in ARMED_EMPTY:
            return True
        if self.mode in (HouseMode.AWAY, HouseMode.VACATION):
            return not self._seen_again(i)
        self._began = self._began or now
        if not i.senses or i.playing or night_by_clock(now):
            return False
        up = i.up_at or now.replace(hour=UP_BY_CLOCK, minute=0, second=0, microsecond=0)
        seen = max(i.seen_at or self._began, self._began)
        if i.door_at is not None and i.door_at >= max(up, seen - SAME_MOMENT):
            return now - i.door_at >= DOOR_THEN_NOBODY
        person = max(i.person_at or self._began, self._began, up)
        stays = i.shut_in and now - seen < HOURS_OF_NOBODY  # something moves, nobody went out
        return now - person >= (STAYED_AT_MOST if stays else HOURS_OF_NOBODY)

    def _sleeps_by_day(self, i: ModeInputs) -> bool:
        """A house that usually goes to bed at another time than the evening (E3.41): someone
        with night shifts. Its night starts at that time, as it learned."""
        if i.bed_at is None or not 5 <= i.bed_at.hour < 21:
            return False
        return i.bed_at - BED_EARLIER <= i.now_local < i.bed_at + timedelta(hours=8)

    def _gone_to_bed(self, i: ModeInputs) -> bool:
        """Nothing moves in the living rooms: are they asleep, or watching a film (E3.46)?"""
        now = i.now_local
        if i.playing:
            return False
        if i.sees_still:
            return True  # it sees who sits still, and sees nobody
        moved, out = i.living_activity, i.lamps_out_at
        in_bed = i.bedroom_activity is not None and (moved is None or i.bedroom_activity >= moved)
        own = out is not None and not i.lamps_out_by_hand  # HouseMind thought nobody was there
        if (i.lamps_on or own) and not in_bed and moved is not None and now - moved < LATE_QUIET:
            return False  # someone reads by a lamp, also after the usual bedtime
        if i.bed_at is not None and now >= i.bed_at - BED_EARLIER:
            return True
        if out is not None and (out.hour >= LAMPS_OUT_FROM or out.hour < 5):
            if timedelta(0) <= now - out < timedelta(hours=12):
                if i.lamps_out_by_hand:
                    return now - out >= QUIET
                if now - out >= LATE_QUIET and (moved is None or now - moved >= LATE_QUIET):
                    return True
        if i.bed_at is not None:
            return False
        late = now.time() >= LATE_CLOCK or now.hour < 5
        return late and (i.living_activity is None or now - i.living_activity >= LATE_QUIET)

    def _is_up(self, i: ModeInputs) -> bool:
        """Someone moves outside the bedrooms in the morning: the house is up – long before its
        usual time only once they stay up (E3.46). Until then they get the light of the night
        and whoever still sleeps keeps the dark."""
        now, moved = i.now_local, i.living_activity
        if moved is None or now - moved >= A_PAUSE:
            self._up_since = None
        if moved is None or now - moved >= timedelta(minutes=2):
            return False
        if i.up_at is None or now >= i.up_at - UP_EARLY:
            return True
        self._up_since = self._up_since or now
        return now - self._up_since >= STAYS_UP

    def _up_by_now(self, i: ModeInputs) -> bool:
        """In the morning of a house where nothing senses anyone: up at the usual time, or by
        the clock. Before, such a house was still asleep the next afternoon."""
        now = i.now_local
        if i.senses or night_by_clock(now):
            return False
        if self.since is not None and now - self.since.astimezone(now.tzinfo) < timedelta(hours=1):
            return False
        return now >= i.up_at if i.up_at is not None else now.hour >= UP_BY_CLOCK
