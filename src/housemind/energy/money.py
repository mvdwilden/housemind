"""Money as the house counts it (E8.3): the currency Home Assistant is set to, its sign, how
large it is, and how a price per kWh writes it. The energy plan weighs amounts ("at least two
cents more back"); in kronor or yen the same amount is another number."""

from __future__ import annotations

import re

_SIGNS = {
    "EUR": "€", "GBP": "£", "USD": "$", "CAD": "$", "AUD": "$", "NZD": "$", "SEK": "kr",
    "DKK": "kr", "NOK": "kr", "ISK": "kr", "CZK": "Kč", "PLN": "zł", "HUF": "Ft", "RON": "lei",
    "JPY": "¥", "CNY": "¥", "INR": "₹", "KRW": "₩", "ILS": "₪", "TRY": "₺", "UAH": "₴",
    "BRL": "R$", "ZAR": "R", "IDR": "Rp", "THB": "฿", "PHP": "₱", "VND": "₫", "BGN": "лв",
}  # fmt: skip
# A hundredth of a currency, as a price per kWh writes it: "ct/kWh", "öre/kWh", "p/kWh".
_HUNDREDTHS = frozenset(
    ("ct", "cts", "cent", "cents", "eurocent", "eurocents", "c", "¢", "p", "pence", "öre", "øre",
     "ore", "snt", "sent", "rp", "rappen", "gr", "grosz", "groszy", "hal", "haléř", "haléřů",
     "sen", "bani", "fillér", "paisa", "kuruş", "agorot", "centavos", "centimes")
)  # fmt: skip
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


def _amount_of(unit: str | None) -> tuple[str, str]:
    """ "EUR/kWh" as what is paid and what for: ("eur", "kwh")."""
    text = str(unit or "").lower().replace(" per ", "/")
    paid, _, per = text.partition("/")
    return paid.strip().strip("."), per.strip()


def is_hundredth(unit: str | None, currency: str | None = None) -> bool:
    """A price in cents, öre, pence …: not when that is what the house's whole currency is
    written as ("Rp" is a rupiah in Indonesia, a hundredth of a franc in Switzerland)."""
    paid, _ = _amount_of(unit)
    if currency and paid in (currency.lower(), sign(currency).lower()):
        return False
    return re.sub(r"[\s€$£]", "", paid) in _HUNDREDTHS  # also "ct €" and "€ct"


def price_unit(unit: str | None, currency: str | None = None) -> int:
    """How surely this is the unit of a price of electricity: 2 in the house's own currency
    (Home Assistant says which, E8.3), 1 in other money, 0 for anything else."""
    paid, per = _amount_of(unit)
    if per not in ("kwh", "mwh", "wh") or not paid:
        return 0
    if currency and (
        paid in (currency.lower(), sign(currency).lower())
        or (sign(currency) == "$" and paid.endswith("$"))
    ):
        return 2
    if is_hundredth(unit, currency):
        return 2  # nothing says of which currency: the house's
    codes = {c.lower() for c in (*_SIGNS, *_PER_EURO, "CHF")}
    return int(paid in codes or paid in {s.lower() for s in _SIGNS.values()})
