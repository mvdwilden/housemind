"""The Check-up says nothing is wrong when nothing is (E14.4, E14.5, audit P2-39): two alike lamps
are no duplicate because Home Assistant gave the second a number, and an integration that only
has buttons, messages or voices is not broken because it never measures. Each test fails without
it; what it checks is its docstring."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from housemind.brain import tidy
from housemind.core.model import Device, Entity, HouseModel, State
from housemind.ha.adapter import HAConfigEntry

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
LONG_AGO = NOW - timedelta(days=3)
HUE = HAConfigEntry("e1", "hue", "Hue", "loaded")

Row = tuple[str, str, str | None, str]  # entity id, name, device, state


def _find(*rows: Row, gone: tuple[str, ...] = (), valued: bool = True) -> list[tidy.Finding]:
    """A house with these things of one integration; ``gone``: devices no longer there."""
    model, states = HouseModel(), {}
    for entity_id, name, device, state in rows:
        if device and device not in gone:
            model.devices[device] = Device(device, name, None, "hue")
        model.entities[entity_id] = Entity(
            entity_id,
            f"r-{entity_id}",
            name,
            device_id=device,
            platform="hue",
            config_entry_id="e1",
        )
        states[entity_id] = State(entity_id, state, {}, LONG_AGO)
    had = set(states) if valued else set()
    return tidy.find(model, states, [HUE], [], set(), NOW, {}, had).findings


def _kinds(found: list[tidy.Finding]) -> dict[str, str]:
    return {f.target: f.kind for f in found}


@pytest.mark.parametrize("names", [("Spot", "Spot 2"), ("Spot", "Spot"), ("Стенна", "стенна")])
@pytest.mark.parametrize("away", ["light.spot", "light.spot_2"])
def test_two_alike_lamps_are_two_lamps(names: tuple[str, str], away: str) -> None:
    """One of two alike lamps has no power, whichever has the number and whatever they are called:
    it is not available, and nobody is asked to switch it off for good."""
    rows = [
        (e, n, d, "unavailable" if e == away else "on")
        for e, n, d in zip(("light.spot", "light.spot_2"), names, ("d1", "d2"), strict=True)
    ]
    assert _kinds(_find(*rows)) == {away: "unavailable"}


def test_a_plug_for_something_else_is_no_duplicate() -> None:
    """'Stekker' and 'Stekker kerstboom' without a device each: two names, two things."""
    found = _find(
        ("switch.plug", "Stekker", None, "on"),
        ("switch.plug_2", "Stekker kerstboom", None, "unavailable"),
    )
    assert _kinds(found) == {"switch.plug_2": "unavailable"}


@pytest.mark.parametrize("away", ["sensor.power", "sensor.power_2"])
def test_the_same_thing_twice_is_still_a_duplicate(away: str) -> None:
    """Twice on one device, twice without a device under the same name, or left behind by a device
    that is gone: that is a duplicate, whichever of the two still works."""

    def state(entity_id: str) -> str:
        return "unavailable" if entity_id == away else "12"

    one, two = "sensor.power", "sensor.power_2"
    works = two if away == one else one
    same_device = _find((one, "Vermogen", "d1", state(one)), (two, "Verbruik", "d1", state(two)))
    no_device = _find((one, "Vermogen", None, state(one)), (two, "vermogen ", None, state(two)))
    left_behind = _find(
        (one, "Vermogen", "d-old" if away == one else "d1", state(one)),
        (two, "Vermogen", "d-old" if away == two else "d1", state(two)),
        gone=("d-old",),
    )
    for found in (same_device, no_device, left_behind):
        assert _kinds(found) == {away: "duplicate"}
        assert found[0].suggest == works


def test_more_than_one_that_works_is_no_answer() -> None:
    """The one without a number is away and two with a number work: which is it? Not said."""
    found = _find(
        ("sensor.power", "Vermogen", "d1", "unavailable"),
        ("sensor.power_2", "Vermogen", "d1", "3"),
        ("sensor.power_3", "Vermogen", "d1", "4"),
    )
    assert _kinds(found) == {"sensor.power": "unavailable"}


@pytest.mark.parametrize("domain", ["button", "notify", "event", "tts", "stt", "image", "scene"])
def test_an_integration_that_never_measures_is_not_broken(domain: str) -> None:
    """A messenger or a voice service: its things have no value until they are used, for ever.
    That is how they are, also after a restart forgot when they were used."""
    rows: list[Row] = [(f"{domain}.a{n}", f"A{n}", "d1", "unknown") for n in range(4)]
    assert _find(*rows) == []
    assert _find(*rows, valued=False) == []


def test_an_integration_that_should_measure_and_does_not_still_shows() -> None:
    """Three sensors without a value for days, beside buttons nobody pressed: that one measures
    nothing, and the card names the sensors. With only one sensor nothing is said, as before."""
    buttons: list[Row] = [(f"button.b{n}", f"B{n}", "d1", "unknown") for n in range(3)]
    sensors: list[Row] = [(f"sensor.s{n}", f"S{n}", "d1", "unknown") for n in range(3)]
    [card] = _find(*buttons, *sensors, valued=False)
    assert card.kind == "integration_silent"
    assert card.follows == ("sensor.s0", "sensor.s1", "sensor.s2")
    assert _find(*buttons, *sensors[:1], valued=False) == []


def test_buttons_that_are_really_away_still_show() -> None:
    """'Unavailable' is something else than 'never used': then their integration is away."""
    rows: list[Row] = [(f"button.b{n}", f"B{n}", f"d{n}", "unavailable") for n in range(3)]
    [card] = _find(*rows)
    assert card.kind == "integration_silent"
