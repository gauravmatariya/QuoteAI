"""Exact Decimal arithmetic and Indian currency/quantity formatting helpers."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

PAISE_QUANT = Decimal("0.01")
RATE_QUANT = Decimal("0.0001")


def to_decimal(value: Any, *, field_name: str = "value") -> Decimal:
    """Parse a numeric or string value into a finite Decimal without float drift."""
    if isinstance(value, Decimal):
        d = value
    elif isinstance(value, bool) or value is None:
        raise ValueError(f"{field_name} must be a numeric decimal, got {value!r}")
    elif isinstance(value, int):
        d = Decimal(value)
    elif isinstance(value, float):
        d = Decimal(str(value))
    elif isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        if not cleaned:
            raise ValueError(f"{field_name} cannot be empty")
        try:
            d = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid decimal for {field_name}: {value!r}") from exc
    else:
        raise ValueError(f"Unsupported type for {field_name}: {type(value).__name__}")

    if not d.is_finite():
        raise ValueError(f"{field_name} must be finite")
    return d


def money_round(value: Decimal) -> Decimal:
    """Round monetary amount to nearest minor unit (paise) using ROUND_HALF_UP."""
    return value.quantize(PAISE_QUANT, rounding=ROUND_HALF_UP)


def fmt_money_str(value: Decimal) -> str:
    """Format Decimal as canonical 2-decimal string without scientific notation."""
    return f"{money_round(value):.2f}"


def fmt_qty_str(value: Decimal) -> str:
    """Format quantity Decimal cleanly while preserving significant precision."""
    normalized = value.normalize()
    s = format(normalized, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def _indian_group_int(int_part: str) -> str:
    if len(int_part) <= 3:
        return int_part
    last3 = int_part[-3:]
    rest = int_part[:-3]
    groups = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    return ",".join(reversed(groups)) + "," + last3


def fmt_currency_display(value: Decimal, currency: str = "INR") -> str:
    """Format monetary Decimal with Indian grouping for INR or standard grouping otherwise."""
    rounded = money_round(value)
    sign = "-" if rounded < 0 else ""
    abs_str = f"{abs(rounded):.2f}"
    int_part, dec_part = abs_str.split(".")
    if currency.upper() == "INR":
        grouped = _indian_group_int(int_part)
        return f"{sign}\u20b9{grouped}.{dec_part}"
    grouped = f"{int(int_part):,}"
    symbols = {"USD": "$", "EUR": "\u20ac", "GBP": "\u00a3", "AED": "AED "}
    sym = symbols.get(currency.upper(), f"{currency.upper()} ")
    return f"{sign}{sym}{grouped}.{dec_part}"
