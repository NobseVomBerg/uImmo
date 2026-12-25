# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Money as integer cents.

Amounts are stored and summed as whole cents, so sums are exact. This module is the only
place where text becomes cents and cents become text. Never use float for money.
"""
import math
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from fractions import Fraction

MAX_CENTS = 10 ** 13          # one hundred billion euros: beyond this an amount is an error
_CENT = Decimal('0.01')
_MAX_LENGTH = 30
# German notation: optional thousands points in groups of three, at most two decimals after a comma.
_GERMAN = re.compile(r'[+-]?(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+)(?:,[0-9]{1,2})?')
# Plain notation: the point is the decimal point.
_PLAIN = re.compile(r'[+-]?[0-9]+\.[0-9]{1,2}')
_RATE = re.compile(r'([0-9]{1,2}(?:[.,][0-9]{1,2})?)\s*%')


def to_cents(value) -> int:
    """Euro value (Decimal, int or numeric text with a decimal point) to cents, rounded half up."""
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError('money is never a float or a bool')
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f'not an amount: {value!r}') from None
    # checked before rounding: quantize itself fails on huge exponents such as 1E+30
    if not number.is_finite() or abs(number) * 100 >= MAX_CENTS:
        raise ValueError(f'not an amount or too large: {value!r}')
    return int((number.quantize(_CENT, rounding=ROUND_HALF_UP)) * 100)


def parse(text) -> int:
    """Amount typed by a person or read from a file, to cents.

    ``1.234,56``, ``1234,56``, ``-41,25``, ``12`` and ``1.500`` (fifteen hundred) are German
    notation; ``1234.56`` is plain notation. A trailing ``€`` or ``EUR`` is ignored. Anything
    else raises ValueError: exponents, three decimals, digits of other scripts, inner spaces.
    """
    if not isinstance(text, str):
        raise ValueError('not an amount')
    s = text.replace('\u00a0', ' ').replace('\u202f', ' ').strip()
    for suffix in ('€', 'EUR'):
        if s.endswith(suffix):
            s = s[:-len(suffix)].rstrip()
    s = s.replace('\u2212', '-')
    if not s or len(s) > _MAX_LENGTH or not s.isascii():
        raise ValueError(f'not an amount: {text!r}')
    if _GERMAN.fullmatch(s):
        return to_cents(Decimal(s.replace('.', '').replace(',', '.')))
    if _PLAIN.fullmatch(s):
        return to_cents(Decimal(s))
    raise ValueError(f'not an amount: {text!r}')


def parse_or_none(text):
    """Like :func:`parse`, but empty text and unreadable text give None."""
    try:
        return parse(text) if isinstance(text, str) and text.strip() else None
    except ValueError:
        return None


def tax_within(gross_cents: int, rate) -> int:
    """The tax a gross amount contains at a rate in percent: 19 in 119,00 are 19,00. Rounded half up, never negative."""
    rate = Fraction(rate)
    return math.floor(Fraction(abs(int(gross_cents))) * rate / (100 + rate) + Fraction(1, 2))


def parse_tax(text, gross_cents=None) -> int:
    """The tax contained in an amount, typed as an amount or as the rate it was charged at ("19 %"). Never negative: it has
    the direction of its amount. Raises ValueError like :func:`parse`, and for a rate without an amount to go by."""
    found = _RATE.fullmatch(text.replace('\u00a0', ' ').strip()) if isinstance(text, str) else None
    if not found:
        return abs(parse(text))
    if gross_cents is None:
        raise ValueError('a rate of nothing')
    return tax_within(gross_cents, Decimal(found.group(1).replace(',', '.')))


def fmt(cents, symbol: bool = True) -> str:
    """Cents as German display text: ``1.234,56 €``. None gives an empty string."""
    if cents is None:
        return ''
    cents = int(cents)
    sign = '-' if cents < 0 else ''
    euros, rest = divmod(abs(cents), 100)
    grouped = f'{euros:,}'.replace(',', '.')
    return f'{sign}{grouped},{rest:02d}' + (' €' if symbol else '')


def plain(cents) -> str:
    """Cents as machine text with a decimal point: ``1234.56`` (CSV, form values, JSON)."""
    if cents is None:
        return ''
    cents = int(cents)
    sign = '-' if cents < 0 else ''
    euros, rest = divmod(abs(cents), 100)
    return f'{sign}{euros}.{rest:02d}'


def form_value(cents) -> str:
    """Cents as the text an amount field shows: ``1234,56`` without grouping."""
    return plain(cents).replace('.', ',')


def _fraction(weight) -> Fraction:
    if isinstance(weight, (int, Fraction)) and not isinstance(weight, bool):
        return Fraction(weight)
    if isinstance(weight, Decimal):
        return Fraction(weight)
    # float weights (areas, meter readings) go through their short text form, not their binary value
    return Fraction(str(weight))


def allocate(total_cents: int, weights) -> list:
    """Split ``total_cents`` in proportion to ``weights`` so that the parts add up exactly.

    Largest remainder method: every part gets its share rounded down, the cents left over go
    to the parts with the largest remainders (ties: the earlier part). All weights must be
    non-negative and their sum positive.
    """
    shares = [_fraction(w) for w in weights]
    if any(w < 0 for w in shares):
        raise ValueError('negative weight')
    whole = sum(shares)
    if whole <= 0:
        raise ValueError('weights add up to nothing')
    exact = [Fraction(int(total_cents)) * w / whole for w in shares]
    parts = [math.floor(e) for e in exact]
    left = int(total_cents) - sum(parts)
    order = sorted(range(len(parts)), key=lambda i: (-(exact[i] - parts[i]), i))
    for i in order[:left]:
        parts[i] += 1
    return parts
