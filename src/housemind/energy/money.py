"""Money as the house counts it (E8.3): the currency Home Assistant is set to, its sign, and how
large it is. The energy plan weighs amounts ("at least two cents more back"); in kronor or yen
the same amount is another number."""

from __future__ import annotations

_SIGNS = {
    "EUR": "€", "GBP": "£", "USD": "$", "CAD": "$", "AUD": "$", "NZD": "$", "SEK": "kr",
    "DKK": "kr", "NOK": "kr", "ISK": "kr", "CZK": "Kč", "PLN": "zł", "HUF": "Ft", "RON": "lei",
    "JPY": "¥", "CNY": "¥", "INR": "₹", "KRW": "₩", "ILS": "₪", "TRY": "₺", "UAH": "₴",
    "BRL": "R$", "ZAR": "R",
}  # fmt: skip
# About how many make one euro. It only has to be the right size, so it does not follow the
# exchange rate; a currency that is not here is taken to be about a euro.
_PER_EURO = {
    "SEK": 11.0, "NOK": 11.5, "DKK": 7.5, "ISK": 145.0, "CZK": 25.0, "PLN": 4.3, "HUF": 400.0,
    "RON": 5.0, "BGN": 2.0, "RSD": 117.0, "UAH": 48.0, "TRY": 45.0, "ILS": 4.0, "ZAR": 20.0,
    "JPY": 165.0, "CNY": 8.0, "TWD": 36.0, "HKD": 9.0, "KRW": 1600.0, "INR": 95.0, "THB": 38.0,
    "PHP": 65.0, "MYR": 5.0, "IDR": 18000.0, "VND": 29000.0, "BRL": 6.0, "MXN": 20.0,
    "CLP": 1050.0, "COP": 4700.0, "ARS": 1500.0,
}  # fmt: skip


def sign(currency: str) -> str:
    """ "€" for EUR; the code itself for one without a sign of its own here."""
    return _SIGNS.get(currency, currency)


def per_euro(currency: str) -> float:
    return _PER_EURO.get(currency, 1.0)
