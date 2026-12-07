"""Degrees (E1.11). HouseMind thinks in degrees Celsius; people read and type them in the unit
their Home Assistant is set to."""

from __future__ import annotations

CELSIUS = "°C"
FAHRENHEIT = "°F"


def is_fahrenheit(unit: str) -> bool:
    return unit.strip().upper().endswith("F")


def to_celsius(fahrenheit: float) -> float:
    return (fahrenheit - 32) * 5 / 9


def to_fahrenheit(celsius: float) -> float:
    return celsius * 9 / 5 + 32


def step(unit: str) -> float:
    """How fine a person sets a temperature: half degrees Celsius, whole degrees Fahrenheit."""
    return 1.0 if is_fahrenheit(unit) else 0.5


def shown(celsius: float, unit: str) -> float:
    """A temperature as a person in this house reads it."""
    return to_fahrenheit(celsius) if is_fahrenheit(unit) else celsius


def shown_step(celsius: float, unit: str) -> float:
    """The same on the step a person sets it in: 20.5 °C, 69 °F."""
    fine = step(unit)
    return round(shown(celsius, unit) / fine) * fine


def typed(value: float, unit: str) -> float:
    """What a person in this house typed or said, in degrees Celsius."""
    return to_celsius(value) if is_fahrenheit(unit) else value


def difference(celsius: float, unit: str) -> float:
    """So many degrees warmer or colder, as a person in this house counts them."""
    return round(celsius * 9 / 5) if is_fahrenheit(unit) else celsius
