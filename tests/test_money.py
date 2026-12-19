# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Tests for uimmo.money: parsing, rounding, display text and exact allocation."""
from decimal import Decimal

import pytest

from uimmo import money


# -- parse ------------------------------------------------------------------

@pytest.mark.parametrize('text, cents', [
    ('1.234,56', 123456),
    ('1234,56', 123456),
    ('1234.56', 123456),
    ('12', 1200),
    ('12,5', 1250),
    ('0,05', 5),
    ('-41,25', -4125),
    ('+7,00', 700),
    ('1.500', 150000),
    ('1.234.567,89', 123456789),
    ('  12,50  ', 1250),
    ('12,50 €', 1250),
    ('12,50€', 1250),
    ('12,50 EUR', 1250),
    ('-1.000,00 €', -100000),
    ('12,50\u00a0€', 1250),
    ('\u221241,25', -4125),
])
def test_parse_accepts_german_and_plain_notation(text, cents):
    """Valid German and plain notations give the exact cents."""
    assert money.parse(text) == cents


@pytest.mark.parametrize('text', [
    '1e5', '1E5', 'nan', 'inf', '-inf', '1,234', '1,2,3', '', '   ', '€', 'abc', '1 234,00',
    '1.23.4', '1234.567', '12,345', '--5', '1,5e2', '\u0661\u0662\u0663', '\uff11\uff12',
    '12 €€', '0x10', '1_000',
])
def test_parse_rejects_unreadable_text(text):
    """Exponents, special values, three decimals, empty text, inner spaces and foreign digits raise ValueError."""
    with pytest.raises(ValueError):
        money.parse(text)


@pytest.mark.parametrize('value', [None, 12, 12.5, Decimal('1.5'), b'12'])
def test_parse_rejects_non_text(value):
    """Anything but a string raises ValueError."""
    with pytest.raises(ValueError):
        money.parse(value)


def test_parse_rejects_text_that_is_too_long():
    """More than thirty characters are refused."""
    with pytest.raises(ValueError):
        money.parse('1' * 31)


def test_parse_rejects_amounts_beyond_the_limit():
    """An amount of 10**13 cents or more is an error, the largest allowed value passes."""
    assert money.parse('99999999999,99') == money.MAX_CENTS - 1
    with pytest.raises(ValueError):
        money.parse('100000000000,00')


def test_parse_or_none():
    """Empty and unreadable text give None, valid text gives cents."""
    assert money.parse_or_none('') is None
    assert money.parse_or_none('  ') is None
    assert money.parse_or_none('1e5') is None
    assert money.parse_or_none(None) is None
    assert money.parse_or_none('3,50') == 350


# -- to_cents ---------------------------------------------------------------

@pytest.mark.parametrize('value, cents', [
    (Decimal('0.005'), 1),
    (Decimal('0.004'), 0),
    (Decimal('2.675'), 268),
    (Decimal('-0.005'), -1),
    (Decimal('-2.675'), -268),
    (Decimal('1.00'), 100),
    (5, 500),
    ('12.345', 1235),
    ('-0.01', -1),
])
def test_to_cents_rounds_half_up(value, cents):
    """Rounding is commercial: halves go away from zero."""
    assert money.to_cents(value) == cents


@pytest.mark.parametrize('value', [1.5, 0.1, True, False])
def test_to_cents_rejects_float_and_bool(value):
    """Floats and bools raise TypeError."""
    with pytest.raises(TypeError):
        money.to_cents(value)


@pytest.mark.parametrize('value', ['abc', '', 'nan', Decimal('NaN'), Decimal('Infinity'), 10 ** 11])
def test_to_cents_rejects_unusable_values(value):
    """Non-numbers, non-finite values and huge amounts raise ValueError."""
    with pytest.raises(ValueError):
        money.to_cents(value)


@pytest.mark.parametrize('value', ['1e99', Decimal('1E+30')])
def test_to_cents_rejects_huge_exponents_with_value_error(value):
    """An amount with a huge exponent raises ValueError, not a decimal error."""
    with pytest.raises(ValueError):
        money.to_cents(value)


# -- display ----------------------------------------------------------------

@pytest.mark.parametrize('cents, text', [
    (0, '0,00 €'),
    (5, '0,05 €'),
    (-5, '-0,05 €'),
    (123456, '1.234,56 €'),
    (-123456789, '-1.234.567,89 €'),
    (99999, '999,99 €'),
    (100000, '1.000,00 €'),
])
def test_fmt_german_display(cents, text):
    """fmt writes thousands points, a decimal comma and the euro sign."""
    assert money.fmt(cents) == text


def test_fmt_without_symbol_and_none():
    """The symbol can be left out and None gives empty text."""
    assert money.fmt(123456, symbol=False) == '1.234,56'
    assert money.fmt(None) == ''
    assert money.fmt(None, symbol=False) == ''


@pytest.mark.parametrize('cents, text', [(0, '0.00'), (7, '0.07'), (-7, '-0.07'), (123456, '1234.56'), (-100, '-1.00')])
def test_plain_machine_text(cents, text):
    """plain writes a decimal point and no grouping."""
    assert money.plain(cents) == text
    assert money.plain(None) == ''


@pytest.mark.parametrize('cents, text', [(0, '0,00'), (-7, '-0,07'), (123456, '1234,56')])
def test_form_value_uses_a_comma_without_grouping(cents, text):
    """form_value is the text of an amount field."""
    assert money.form_value(cents) == text
    assert money.form_value(None) == ''


@pytest.mark.parametrize('cents', [0, 1, -1, 99, 100, 123456, -123456, 10 ** 12, money.MAX_CENTS - 1])
def test_text_forms_round_trip(cents):
    """parse reads back what fmt, plain and form_value write."""
    assert money.parse(money.fmt(cents)) == cents
    assert money.parse(money.plain(cents)) == cents
    assert money.parse(money.form_value(cents)) == cents


# -- allocate ---------------------------------------------------------------

def test_allocate_gives_the_larger_remainder_the_extra_cent():
    """Left-over cents go to the largest remainders first."""
    assert money.allocate(5, [1, 2]) == [2, 3]
    assert money.allocate(100, [1, 1, 1]) == [34, 33, 33]


def test_allocate_ties_go_to_the_earlier_part():
    """With equal remainders the earlier part comes first."""
    assert money.allocate(1, [1, 1, 1]) == [1, 0, 0]
    assert money.allocate(2, [1, 2, 1]) == [1, 1, 0]


def test_allocate_orders_by_remainder_not_by_position():
    """A later part with a larger remainder beats an earlier one."""
    # exact: 3.333.., 1.666.. -> floors 3, 1, one cent left, larger remainder is the second part
    assert money.allocate(5, [2, 1]) == [3, 2]


def test_allocate_negative_total_sums_exactly():
    """A negative total is split exactly, too."""
    parts = money.allocate(-100, [1, 1, 1])
    assert sum(parts) == -100
    assert sorted(parts) == [-34, -33, -33]
    assert parts == [-33, -33, -34]


def test_allocate_zero_weight_gets_nothing():
    """A part with weight 0 stays at 0 cents."""
    assert money.allocate(100, [0, 1, 0]) == [0, 100, 0]


def test_allocate_zero_total():
    """Zero cents give zero parts."""
    assert money.allocate(0, [1, 2, 3]) == [0, 0, 0]


def test_allocate_single_weight_takes_everything():
    """One weight gets the full total."""
    assert money.allocate(-777, [3]) == [-777]


@pytest.mark.parametrize('weights', [
    [1, 2, 3],
    [Decimal('0.1'), Decimal('0.2'), Decimal('0.7')],
    [0.1, 0.2, 0.7],
    [55.5, 44.5, 12.25],
    [Decimal('33.33'), 33.33, 33],
])
def test_allocate_accepts_int_float_and_decimal_weights(weights):
    """Weights of every numeric kind give parts that add up to the total."""
    for total in (0, 1, 7, 100, 9999, -1, -7, -10001):
        parts = money.allocate(total, weights)
        assert len(parts) == len(weights)
        assert sum(parts) == total


def test_allocate_float_weights_use_their_short_text_form():
    """0.1 and 0.2 behave like exact one and two tenths."""
    assert money.allocate(30, [0.1, 0.2]) == [10, 20]
    assert money.allocate(30, [0.1, 0.2]) == money.allocate(30, [Decimal('0.1'), Decimal('0.2')])


def test_allocate_sums_exactly_over_many_cases():
    """Over a grid of totals and weight sets the parts always add up to the total and stay close to the exact share."""
    weight_sets = [[1, 1, 1], [3, 5, 7], [1, 0, 2], [10, 10, 10, 10, 10, 10, 10], [1, 999999], [Decimal('0.3'), 0.3, 2]]
    for weights in weight_sets:
        for total in range(-250, 251, 7):
            parts = money.allocate(total, weights)
            assert sum(parts) == total
            whole = sum(money._fraction(w) for w in weights)
            for part, w in zip(parts, weights):
                exact = total * money._fraction(w) / whole
                assert abs(part - exact) < 1


def test_allocate_rejects_negative_weights():
    """A negative weight is an error."""
    with pytest.raises(ValueError):
        money.allocate(100, [1, -1, 3])


@pytest.mark.parametrize('weights', [[0, 0], [], [0.0]])
def test_allocate_rejects_weights_that_add_up_to_nothing(weights):
    """A weight sum of 0 is an error."""
    with pytest.raises(ValueError):
        money.allocate(100, weights)
