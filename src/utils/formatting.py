"""Deterministic Decimal and Indian currency (INR) formatting utilities."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Union

NumberLike = Union[Decimal, int, float, str]

_TWO_PLACES = Decimal("0.01")


def to_decimal(value: NumberLike) -> Decimal:
    """Convert any numeric input safely into a 2-decimal-place Decimal."""
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, float)):
        dec = Decimal(str(value))
    elif isinstance(value, str):
        cleaned = (
            value.strip()
            .replace("₹", "")
            .replace("INR", "")
            .replace(",", "")
            .strip()
        )
        if not cleaned:
            raise ValueError("Cannot parse empty string as Decimal")
        try:
            dec = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid currency/numeric value: {value!r}") from exc
    else:
        raise TypeError(f"Unsupported numeric type: {type(value).__name__}")
    return dec.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _group_indian_integer(digits: str) -> str:
    """Format an integer digit string using Indian numbering (3,2,2,...)."""
    if len(digits) <= 3:
        return digits
    last_three = digits[-3:]
    prefix = digits[:-3]
    groups: list[str] = []
    while len(prefix) > 2:
        groups.append(prefix[-2:])
        prefix = prefix[:-2]
    if prefix:
        groups.append(prefix)
    groups.reverse()
    return f"{','.join(groups)},{last_three}"


def format_inr(
    amount: NumberLike,
    include_paise: bool = False,
    symbol: str = "₹",
) -> str:
    """Format an amount in Indian numbering system, e.g. 450000 -> '₹4,50,000'."""
    dec = to_decimal(amount)
    sign = "-" if dec < 0 else ""
    abs_dec = abs(dec)

    integer_part = int(abs_dec)
    paise_part = abs_dec - Decimal(integer_part)
    grouped_int = _group_indian_integer(str(integer_part))

    if include_paise or paise_part != Decimal("0.00"):
        paise_str = f"{abs_dec:.2f}".split(".")[1]
        return f"{sign}{symbol}{grouped_int}.{paise_str}"
    return f"{sign}{symbol}{grouped_int}"


def format_inr_words(amount: NumberLike) -> str:
    """Convert an INR amount into natural spoken Indian English words for TTS."""
    dec = to_decimal(amount)
    whole = int(round(abs(dec)))
    if whole == 0:
        return "zero rupees"

    crores = whole // 10_000_000
    rem = whole % 10_000_000
    lakhs = rem // 100_000
    rem %= 100_000
    thousands = rem // 1_000
    hundreds_rem = rem % 1_000

    parts: list[str] = []
    if crores:
        parts.append(f"{crores} crore")
    if lakhs:
        parts.append(f"{lakhs} lakh")
    if thousands:
        parts.append(f"{thousands} thousand")
    if hundreds_rem:
        parts.append(str(hundreds_rem))

    prefix = "minus " if dec < 0 else ""
    return f"{prefix}{' '.join(parts)} rupees"
