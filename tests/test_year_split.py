# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""A cost for days of two years: a gas bill from July to June.

A booking counts as a whole where its period starts. So the statement for the tenants needs it in parts, one
for each year. The editor of a payment proposes them by days, the user may type what the bill says itself,
and the statement names every cost that still reaches beyond its period.
"""
import re

import pytest

from tests.test_document_payments import INSTALMENT, REST, TOTAL, _boxes, _store, _text, gas, opened  # noqa: F401
from tests.web_client import clean_state, flash, rows, site, value, writer  # noqa: F401
from uimmo import banking, files, money, receipts
from uimmo.billing import settlement
from uimmo.errors import ValidationError

LINE = {'AmountCents': -123456, 'CostTypeID': 7, 'PropertyID': 3, 'LeaseID': None, 'ContactID': None, 'Text': 'Gas',
        'PeriodFrom': '2024-07-01', 'PeriodTo': '2025-06-30', 'LaborCents': 10001, 'VatCents': 0}


# ── the parts ────────────────────────────────────────────────────────────────

def test_the_parts_are_the_whole_and_each_has_its_year():
    parts = banking.split_by_year(LINE)
    assert [(p['PeriodFrom'], p['PeriodTo'], p['AmountCents'], p['LaborCents']) for p in parts] == [
        ('2024-07-01', '2024-12-31', -62235, 5042), ('2025-01-01', '2025-06-30', -61221, 4959)]     # 184 and 181 days
    assert sum(p['AmountCents'] for p in parts) == LINE['AmountCents'] and sum(p['LaborCents'] for p in parts) == 10001
    assert all({**p, **{key: LINE[key] for key in ('AmountCents', 'PeriodFrom', 'PeriodTo', 'LaborCents')}} == LINE for p in parts)


def test_three_years_and_a_refund():
    parts = banking.split_by_year({**LINE, 'AmountCents': 100000, 'LaborCents': 0, 'PeriodFrom': '2023-12-31', 'PeriodTo': '2025-01-01'})
    assert [p['AmountCents'] for p in parts] == [272, 99456, 272]
    assert [(p['PeriodFrom'], p['PeriodTo']) for p in parts] == [
        ('2023-12-31', '2023-12-31'), ('2024-01-01', '2024-12-31'), ('2025-01-01', '2025-01-01')]


@pytest.mark.parametrize('change', [
    {'PeriodFrom': '2025-01-01', 'PeriodTo': '2025-12-31'}, {'PeriodTo': None}, {'PeriodFrom': None}, {'AmountCents': 0},
    {'PeriodFrom': '2025-06-30', 'PeriodTo': '2024-07-01'}])
def test_other_lines_stay_as_they_are(change):
    line = {**LINE, **change}
    assert banking.split_by_year(line) == [line]


def test_a_century_is_refused():
    with pytest.raises(ValidationError, match='Der Zeitraum ist zu lang'):
        banking.split_by_year({**LINE, 'PeriodFrom': '1900-01-01'})


# ── the button of the editor ─────────────────────────────────────────────────

def _editor(tx_id: int, *lines) -> dict:
    """What the form of a payment sends. ``lines``: (amount, cost type, property, from, to)."""
    names = ('amount', 'cost_type', 'property', 'period_from', 'period_to')
    form = {name: [str(line[n]) for line in lines] for n, name in enumerate(names)}
    empty = {name: [''] * len(lines) for name in ('lease', 'contact', 'text', 'labor')}
    return {'id': tx_id, 'back': f'/transactions?id={tx_id}&year=all', **form, **empty}


def _typed(page: str) -> list:
    """The lines of the editor on a page: (amount, from, to)."""
    fields = {name: re.findall(rf'<input[^>]*name="{name}"[^>]*?value="([^"]*)"', page) for name in ('amount', 'period_from', 'period_to')}
    return list(zip(*fields.values()))


def test_the_button_proposes_the_parts_and_books_nothing(writer, gas):
    assert 'formaction="/transactions/split-year"' in writer.get(f'/transactions?id={gas.rest}&year=all').text
    answer = writer.post('/transactions/split-year', _editor(gas.rest, ('-146,40', gas.costs['HEIZUNG'], gas.house, '2024-07-01', '2025-06-30')))
    assert (answer.status, flash(answer)[1]) == (200, 'info') and flash(answer)[0].startswith('Nach Tagen geteilt.')
    lines = _typed(answer.text)
    assert lines[:2] == [('-73,80', '2024-07-01', '2024-12-31'), ('-72,60', '2025-01-01', '2025-06-30')]
    assert value(gas.client, 'SELECT COUNT(*) FROM Bookings') == 0
    # the numbers of the bill itself are typed over the proposal, and that is what counts
    form = _editor(gas.rest, ('-100,00', gas.costs['HEIZUNG'], gas.house, '2024-07-01', '2024-12-31'),
                   ('-46,40', gas.costs['HEIZUNG'], gas.house, '2025-01-01', '2025-06-30'))
    assert writer.post('/transactions/book', form).status == 303
    assert rows(gas.client, 'SELECT AmountCents, PeriodFrom, PropertyID FROM Bookings ORDER BY PeriodFrom') \
        == [(-10000, '2024-07-01', gas.house), (-4640, '2025-01-01', gas.house)]


def test_without_a_period_over_the_year_the_button_says_what_is_missing(writer, gas):
    answer = writer.post('/transactions/split-year', _editor(gas.rest, ('-146,40', gas.costs['HEIZUNG'], gas.house, '', '')))
    assert answer.status == 200 and 'Zeitraum von' in flash(answer)[0] and flash(answer)[1] == 'warn'
    assert _typed(answer.text)[0][0] == '-146,40'


def test_an_amount_nobody_can_read_stays_on_the_page(writer, gas):
    answer = writer.post('/transactions/split-year', _editor(gas.rest, ('viel', gas.costs['HEIZUNG'], gas.house, '2024-07-01', '2025-06-30')))
    assert flash(answer)[1] == 'error' and 'value="viel"' in answer.text and value(gas.client, 'SELECT COUNT(*) FROM Bookings') == 0


# ── the statement for the tenants ────────────────────────────────────────────

def _statement(db_, gas, year: int) -> int:
    return settlement.create(db_, gas.house, f'{year}-01-01', f'{year}-12-31')


def _cost(db_, statement: int) -> int:
    settlement.rebuild_items(db_, statement)
    return sum(item['AmountCents'] for item in settlement.items(db_, statement))


def test_a_bill_paid_at_once_is_named_until_it_is_split(gas):
    whole = {'AmountCents': REST, 'CostTypeID': gas.costs['HEIZUNG'], 'PropertyID': gas.house, 'Text': 'Gas',
             'PeriodFrom': '2024-07-01', 'PeriodTo': '2025-06-30'}
    with opened(gas.client) as db_:
        banking.book(db_, gas.rest, [whole])
        years = {year: _statement(db_, gas, year) for year in (2024, 2025)}
        assert {year: _cost(db_, number) for year, number in years.items()} == {2024: -REST, 2025: 0}     # the trap
        found = {year: settlement.crossing(db_, number) for year, number in years.items()}
        assert [(c['Kind'], c['ID'], c['AmountCents'], c['ShareCents'], c['BookedCents']) for c in found[2024] + found[2025]] \
            == [('Transaction', gas.rest, 14640, 7380, 14640), ('Transaction', gas.rest, 14640, 7260, 0)]
        banking.book(db_, gas.rest, banking.split_by_year(whole))
        assert {year: _cost(db_, number) for year, number in years.items()} == {2024: 7380, 2025: 7260}
        assert [settlement.crossing(db_, number) for number in years.values()] == [[], []]


def test_a_yearly_bill_with_instalments_is_compared_as_a_whole(gas):
    """Five instalments count for 2024, six and the rest for 2025: what the bill says by days is something else."""
    with opened(gas.client) as db_:
        receipts.attach(db_, gas.bill, gas.all, receipts.booked_as(db_, dict(db_.get('Documents', gas.bill))))
        years = {year: _statement(db_, gas, year) for year in (2024, 2025)}
        found = {year: settlement.crossing(db_, number) for year, number in years.items()}
        shares = money.allocate(TOTAL, [184, 181])
        assert [(c['Kind'], c['ID'], c['AmountCents'], c['ShareCents'], c['BookedCents']) for c in found[2024] + found[2025]] == [
            ('Document', gas.bill, TOTAL, shares[0], 5 * -INSTALMENT), ('Document', gas.bill, TOTAL, shares[1], 6 * -INSTALMENT - REST)]
        # the user moves what is missing in 2024 there, with the rest payment
        missing = shares[0] - 5 * -INSTALMENT
        rest = {'CostTypeID': gas.costs['HEIZUNG'], 'PropertyID': gas.house}
        banking.book(db_, gas.rest, [{**rest, 'AmountCents': -missing, 'PeriodFrom': '2024-12-01', 'PeriodTo': '2024-12-31'},
                                     {**rest, 'AmountCents': REST + missing, 'PeriodFrom': '2025-01-01', 'PeriodTo': '2025-06-30'}])
        assert [settlement.crossing(db_, number) for number in years.values()] == [[], []]
        assert {year: _cost(db_, number) for year, number in years.items()} == {2024: shares[0], 2025: shares[1]}


def test_a_bill_that_names_only_the_rest_is_compared_with_all_its_payments(gas):
    """The usual one: "Nachzahlung 146,40 EUR". Its amount is one payment of twelve."""
    with opened(gas.client) as db_:
        db_.update('Documents', gas.bill, {'AmountCents': -REST})
        receipts.attach(db_, gas.bill, gas.all, receipts.booked_as(db_, dict(db_.get('Documents', gas.bill))))
        assert rows(gas.client, 'SELECT PeriodFrom, PeriodTo FROM Bookings WHERE TransactionID = ?', (gas.rest,)) == [('2024-07-01', '2025-06-30')]
        statement = _statement(db_, gas, 2024)
        shares = money.allocate(TOTAL, [184, 181])

        def found():
            return [(c['Kind'], c['AmountCents'], c['ShareCents'], c['BookedCents'], c['IsOpen']) for c in settlement.crossing(db_, statement)]
        assert found() == [('Document', TOTAL, shares[0], 5 * -INSTALMENT - REST, True)], 'the rest counts as a whole where the period starts'
        whole = dict(db_.one('SELECT * FROM Bookings WHERE TransactionID = ?', (gas.rest,)))
        banking.book(db_, gas.rest, banking.split_by_year(whole))
        assert found() == [('Document', TOTAL, shares[0], 5 * -INSTALMENT + 7380, False)], 'nothing is wrong any more, but it is no reading'
        # with an instalment missing the bill says nothing, and the rest is named for itself
        banking.book(db_, gas.rest, [whole])
        files.remove_link(db_, 'Documents', gas.bill, 'Transaction', gas.instalments[2])
        assert found() == [('Transaction', -REST, 7380, -REST, True)]


def test_a_part_of_the_payments_proves_nothing(gas):
    with opened(gas.client) as db_:
        receipts.attach(db_, gas.bill, [gas.rest], receipts.booked_as(db_, dict(db_.get('Documents', gas.bill))))
        assert settlement.crossing(db_, _statement(db_, gas, 2025)) == []


def test_what_is_no_cost_of_the_tenants_is_not_named(gas):
    with opened(gas.client) as db_:
        banking.book(db_, gas.rest, [{'AmountCents': REST, 'CostTypeID': gas.costs['INSTANDHALTUNG'], 'PropertyID': gas.house,
                                      'PeriodFrom': '2024-07-01', 'PeriodTo': '2025-06-30'}])
        assert settlement.crossing(db_, _statement(db_, gas, 2024)) == []


def test_the_page_of_the_statement_says_so(writer, gas):
    with opened(gas.client) as db_:
        receipts.attach(db_, gas.bill, gas.all, receipts.booked_as(db_, dict(db_.get('Documents', gas.bill))))
        statement = _statement(db_, gas, 2024)
        quiet = _statement(db_, gas, 2022)
    page = writer.get(f'/settlements?id={statement}').text
    said = _text(page)
    assert 'Zeitraum über die Abrechnung hinaus' in said and f'/documents?id={gas.bill}' in page
    assert ' '.join(money.fmt(cents) for cents in (TOTAL, money.allocate(TOTAL, [184, 181])[0], 60000)) in said
    assert 'Zeitraum über die Abrechnung hinaus' not in _text(writer.get(f'/settlements?id={quiet}').text)
