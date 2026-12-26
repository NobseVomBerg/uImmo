# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""One payee, several flats: which one is a payment for?

A manager takes the house money of two flats and a garage from one account. The purposes are the same but for a
number, or only the mandate or the amount differs. Booked by hand once each, the rest must follow - and with only
the first of them booked, nothing may be taken for sure that is for another.
"""
import contextlib

import pytest

from tests import random_payees
from tests.test_web_pages import markup_problems
from tests.web_client import clean_state, site, writer  # noqa: F401
from uimmo import banking, bulk, payees, properties, suggest
from uimmo.db import open_client
from uimmo.payees import Paid, Payee
from uimmo.util import make_iban

MANAGER, ACCOUNT = 'WEG Eichenweg 4 c/o Hausverwaltung Lindental', make_iban('DE', '500105170004712001')
UNITS = {'WE2': '4711-002', 'WE7': '4711-007', 'TG3': '4711-103'}
PLACE = {'Country': 'Deutschland', 'IsActive': 1}


class Stock:
    """Two flats and a garage of one association, a house of one's own beside it, and what the manager took."""

    def __init__(self, db):
        self.db, self.number, self.truth = db, 0, {}
        house = properties.save(db, None, {**PLACE, 'OwnershipType': 'Condominium', 'ObjectType': 'Building', 'Abbreviation': 'Eichen4', 'LandArea': 900.0,
                                           'LivingArea': 800.0, 'ShareTotal': 1000, 'Street': 'Eichenweg 4', 'PostalCode': '54321', 'City': 'Beispielstadt'})
        properties.save(db, None, {**PLACE, 'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Solo', 'LandArea': 1.0, 'LivingArea': 1.0})
        self.units = {name: properties.save(db, None, {
            **PLACE, 'OwnershipType': 'Unit', 'ObjectType': 'Garage' if name == 'TG3' else 'Apartment', 'ParentID': house, 'Share': 80,
            'Abbreviation': f'Eichen4-{name}', 'LivingArea': None if name == 'TG3' else 70.0}) for name in UNITS}
        self.account = db.insert('BankAccounts', {'Name': 'Girokonto'})
        self.house_money = db.val("SELECT ID FROM CostTypes WHERE Code = 'HAUSGELD'")

    def paid(self, day: str, purpose: str, cents: int = -25000, unit: str = None, mandate: str = '', name: str = MANAGER) -> int:
        self.number += 1
        tx = self.db.insert('BankTransactions', {
            'BankAccountID': self.account, 'BookingDate': day, 'AmountCents': cents, 'CounterpartyName': name, 'CounterpartyIBAN': ACCOUNT,
            'Purpose': purpose, 'MandateRef': mandate, 'DedupKey': f'k{self.number}'})
        self.truth[tx] = unit
        return tx

    def years(self, text, cents, first: int = 2023, last: int = 2025, units=UNITS, mandate=None) -> dict:
        """Every month a payment for each unit: ``{ID: unit}``. ``text`` and ``cents`` are asked with unit, year and month."""
        return {self.paid(f'{year}-{month:02d}-02', text(unit, year, month), -cents(unit, year), unit, mandate(unit) if mandate else ''): unit
                for year in range(first, last + 1) for month in range(1, 13) for unit in units}

    def book(self, tx: int, unit: str = None, learn: bool = True) -> None:
        amount = self.db.get('BankTransactions', tx)['AmountCents']
        banking.book(self.db, tx, [{'AmountCents': amount, 'CostTypeID': self.house_money, 'PropertyID': self.units[unit or self.truth[tx]]}], learn=learn)

    def teach(self, txs, units=UNITS, times: int = 1) -> None:
        """Book the first payments of each unit by hand, as a user does who starts at the top of the list."""
        for unit in units:
            for tx in [tx for tx in txs if self.truth[tx] == unit][:times]:
                self.book(tx)

    def tell(self, tx: int) -> tuple:
        row = self.db.get('BankTransactions', tx)
        place, sure, why = Payee(self.db, row).tell(row, self.house_money)
        return next((name for name, number in self.units.items() if number == place), None), sure, why

    def book_safe(self, txs) -> tuple:
        """``(booked, wrong, left)`` of the mass booking."""
        done = suggest.book_safe(self.db, list(txs))
        wrong = [tx for tx in txs for row in self.db.q('SELECT PropertyID FROM Bookings WHERE TransactionID = ?', (tx,))
                 if row['PropertyID'] != self.units[self.truth[tx]]]
        return done['Booked'], len(wrong), done['Skipped']


@pytest.fixture
def stock(db):
    return Stock(db)


def numbered(unit, year, month):
    return f'Hausgeld {month:02d}/{year} Obj. {UNITS[unit]} WEG Eichenweg 4'


def silent(unit, year, month):
    return f'Hausgeld {month:02d}/{year} WEG Eichenweg 4'


def alike(unit, year):
    return 25000


def raised(unit, year):
    return {'WE2': 25000, 'WE7': 31000, 'TG3': 2500}[unit] + 1000 * (year - 2023)


# ── taking a purpose apart ───────────────────────────────────────────────────

def _row(purpose: str, **more) -> dict:
    return {'ID': 1, 'AmountCents': -100, 'BookingDate': '2025-01-02', 'Purpose': purpose, 'MandateRef': '', 'EndToEndID': '', **more}


@pytest.mark.parametrize('one, other', [
    ('Hausgeld 01/2025 Whg 2', 'Hausgeld 12/2026 Whg 2'), ('Hausgeld Januar 2025', 'Hausgeld Dezember 2025'), ('Hausgeld Jan. 25 WE 2', 'Hausgeld Feb. 25 WE 2'),
    ('Rate 02.01.2025', 'Rate 03.11.2026'), ('Hausgeld 2025-01', 'Hausgeld 2025-02'), ('Hausgeld 01 2025', 'Hausgeld 02 2025'),
    ('Grundsteuer Q1 2025', 'Grundsteuer Q3 2026'), ('Abrechnung 2023/2024', 'Abrechnung 2024/2025'), ('HAUSGELD MAERZ', 'Hausgeld April')])
def test_days_and_months_make_no_difference(one, other):
    assert Paid(_row(one)).words == Paid(_row(other)).words


def test_a_break_inside_a_word_makes_no_other_series(stock):
    txs = [stock.paid(f'2025-0{month}-02', text, unit='WE2') for month, text in enumerate(
        ('Hausgeld Januar Garage', 'Hausg eld Februar Garage', 'Hausgeld Mä rz Garage', 'Hausgeld April Gar age', 'Hausgeld Ma i Garage'), 1)]
    payee = Payee(stock.db, stock.db.get('BankTransactions', txs[0]))
    assert len(payee.series) == 1 and Paid(_row('Hausgeld Janu ar 2025')).words == ('hausgeld',)


@pytest.mark.parametrize('purpose, marks', [
    ('Hausgeld 01/2025 Obj. 4711-002', {'4711002'}), ('Hausgeld Whg 2', {'whg2'}), ('Hausgeld WE2', {'we2'}), ('2', set()), ('Hausgeld Januar 2025', set()),
    ('Obj. 4711/002, Kd 55', {'4711002', 'kd55'}), ('Marianne Holm 7', {'holm7'}), ('Maibach 7', {'maibach7'})])
def test_the_numbers_that_can_name_something(purpose, marks):
    assert {value for kind, value in Paid(_row(purpose)).marks if kind == 'number'} == marks


@pytest.mark.parametrize('one, other, same', [
    ('Obj. 1071/5', 'Obj. 1071/10', True), ('Whg 1', 'WE 2', True), ('WE1', 'Wohnung 12', True), ('4711-002', '4711-007', True), ('Kd 55', 'Rg 77', False),
    ('Kd 1234', 'Beleg 987654', False)])
def test_numbers_that_stand_in_the_same_place(one, other, same):
    kinds = [set(Paid(_row(purpose)).kinds.values()) for purpose in (one, other)]
    assert (kinds[0] == kinds[1]) is same


@pytest.mark.parametrize('purpose, has', [
    ('Obj. 4711-002 WEG', True), ('Obj 4711 002', True), ('Obj. 4711-0 02', True), ('OBJ.4711/002.', True), ('Obj. 4711-0021', False),
    ('Obj. 14711-002', False), ('Obj. 4711-020', False), ('', False)])
def test_a_number_is_whole_even_where_a_bank_broke_it(purpose, has):
    assert Paid(_row(purpose)).has(('number', '4711002')) is has


# ── what tells them apart ────────────────────────────────────────────────────

def test_a_number_booked_once_for_each(stock):
    txs = stock.years(numbered, alike)
    stock.teach(txs)
    assert stock.tell(list(txs)[40]) == ('WE7', True, 'Kennung 4711007 wie bisher')
    assert stock.book_safe(txs) == (105, 0, 0)


def test_the_garage_nobody_has_booked_yet_is_not_guessed(stock):
    txs = stock.years(numbered, alike)
    stock.teach(txs, ('WE2', 'WE7'))
    garage = [tx for tx in txs if txs[tx] == 'TG3']
    assert {stock.tell(tx) for tx in garage} == {(None, False, '')}
    assert stock.book_safe(txs) == (70, 0, 36)
    stock.book(garage[0])
    assert stock.book_safe(txs) == (35, 0, 0)


@pytest.mark.parametrize('text, cents, mandate', [
    (numbered, alike, None), (numbered, raised, None), (silent, raised, None), (silent, alike, None), (silent, alike, lambda unit: f'M-{UNITS[unit]}'),
    (lambda unit, year, month: f'Hausgeld {month:02d}/{year}' + (' Garage' if unit == 'TG3' else ' Wohnung'), alike, None)])
def test_with_only_the_first_flat_known_nothing_is_booked_to_it_that_is_not_its(stock, text, cents, mandate):
    """The trap: 24 of 36 payments went "safely" to the wrong flat."""
    txs = stock.years(text, cents, mandate=mandate)
    stock.teach(txs, ('WE2',))
    assert stock.book_safe(txs)[1] == 0


def test_only_the_mandate_differs(stock):
    txs = stock.years(silent, alike, mandate=lambda unit: f'MANDAT-{UNITS[unit]}')
    stock.teach(txs)
    assert stock.tell(list(txs)[31]) == ('WE7', True, 'gleiches Mandat wie bisher') and stock.book_safe(txs) == (105, 0, 0)


def test_only_a_word_differs(stock):
    txs = stock.years(lambda unit, year, month: f"Hausgeld {month:02d}/{year} {'Tiefgarage' if unit == 'TG3' else 'Wohnung'}", alike, units=('WE2', 'TG3'))
    stock.teach(txs, ('WE2', 'TG3'))
    assert stock.book_safe(txs) == (70, 0, 0)


def test_only_the_amount_differs(stock):
    """Sure within a year; the first month after a raise needs a look at each of them."""
    txs = stock.years(silent, raised)
    stock.teach(txs)
    assert stock.book_safe(txs) == (33, 0, 72)
    for year in (2024, 2025):
        stock.teach([tx for tx in txs if stock.db.get('BankTransactions', tx)['BookingDate'][:4] == str(year)])
        assert stock.book_safe(txs)[:2] == (33, 0)


def test_amounts_that_change_places_with_a_raise_are_not_sure(stock):
    """250 and 260 euros become 260 and 270: the 260 of January is the other flat's."""
    cents = lambda unit, year: {'WE2': 25000, 'WE7': 26000}[unit] + 1000 * (year - 2023)       # noqa: E731
    txs = stock.years(silent, cents, last=2024, units=('WE2', 'WE7'))
    stock.teach(txs, ('WE2', 'WE7'))
    assert stock.book_safe(txs) == (22, 0, 24)


def test_nothing_differs_at_all(stock):
    txs = stock.years(silent, alike, units=('WE2', 'WE7'))
    stock.teach(txs, ('WE2', 'WE7'), times=2)
    assert stock.book_safe(txs)[0] == 0


def test_the_number_of_an_invoice_tells_nothing(stock):
    first = stock.paid('2025-01-10', 'Rechnung 20250017 Reparatur', unit='WE2')
    other = stock.paid('2025-02-10', 'Rechnung 20250044 Reparatur', unit='WE7')
    for tx in (first, other):
        stock.book(tx)
    assert not stock.tell(stock.paid('2025-03-10', 'Rechnung 20250071 Reparatur'))[1]


def test_what_was_corrected_counts_as_it_is_now(stock):
    txs = list(stock.years(numbered, alike, last=2023))
    stock.book(txs[0], 'WE7')                                   # by mistake
    stock.book(txs[1], 'WE7')
    assert stock.tell(txs[3])[0] == 'WE7'
    stock.book(txs[0], 'WE2')
    assert stock.tell(txs[3])[:2] == ('WE2', True) and stock.tell(txs[4])[:2] == ('WE7', True)


def test_two_flats_in_one_sum_belong_to_neither(stock):
    txs = stock.years(numbered, alike)
    stock.teach(txs)
    assert stock.tell(stock.paid('2026-01-02', 'Hausgeld 01/2026 Obj. 4711-002 u. 4711-007', -50000)) == (None, False, '')


@pytest.mark.parametrize('purpose, cents', [
    ('Abrechnung 2024 Nachzahlung Obj. 4711-007', -18250), ('Guthaben Hausgeldabrechnung 2024 Obj. 4711-007', 9400)])
def test_the_result_of_the_year_finds_its_flat(stock, purpose, cents):
    txs = stock.years(numbered, alike)
    stock.teach(txs)
    assert stock.tell(stock.paid('2025-06-20', purpose, cents))[0] == 'WE7'


def test_one_flat_that_pays_twice_a_month_stays_sure(stock):
    """Flat and garage that are one unit here: both payments are for it, and after one month that is known."""
    txs = stock.years(numbered, alike, units=('WE2', 'TG3'))
    stock.truth.update(dict.fromkeys(txs, 'WE2'))
    first = list(txs)[:2]
    for tx in first:
        stock.book(tx)
    assert stock.book_safe(txs) == (70, 0, 0)


@pytest.mark.parametrize('second', ['Hausgeld {:02d}/2025 Obj. 1071/10', 'Hausgeld {:02d}/2025 Garage Obj. 1071/5'])
def test_a_flat_bought_late_that_pays_each_quarter_is_noticed(stock, second):
    """Its few payments stand where the first flat has none, because one of those came some days early."""
    old = [stock.paid(f'{year}-{month:02d}-02', f'Hausgeld {month:02d}/{year} Wohnung Obj. 1071/5', unit='WE2') for year in (2023, 2024) for month in range(1, 13)]
    old += [stock.paid(f'2025-0{month}-02', f'Hausgeld 0{month}/2025 Wohnung Obj. 1071/5', unit='WE2') for month in (1, 2, 3, 5, 6)]
    new = [stock.paid(f'2025-0{month}-02', second.format(month), unit='WE7') for month in (4, 7)]
    stock.book(old[0])
    assert stock.book_safe(old[1:] + new)[1:] == (0, 2)


@pytest.mark.parametrize('days, crowded', [
    (['01-02', '02-02', '03-02', '04-02'], False), (['01-02', '02-02', '02-27', '04-02'], False), (['01-30', '03-01', '03-30', '04-30'], False),
    (['01-02', '02-02', '02-03', '04-02'], True), (['01-02', '01-04', '04-02', '04-03'], True), (['01-02', '02-02', '03-02', '03-28'], False),
    (['01-02', '01-28', '02-02', '03-02'], True)])
def test_a_payment_some_days_early_or_late_is_no_second_one(days, crowded):
    rows = [Paid({**_row('x'), 'BookingDate': f'2025-{day}'}) for day in days]
    assert Payee._is_crowded(rows, '2025-02-01') is crowded


def test_a_payee_with_one_payment_a_month_is_sure_as_before(stock):
    txs = [stock.paid(f'2025-{month:02d}-15', f'Abschlag Rg {1000 + 37 * month}', unit='WE2', name='Stadtwerke') for month in range(1, 13)]
    stock.book(txs[0])
    row = stock.db.get('BankTransactions', txs[5])
    assert Payee(stock.db, row).stranger(row, stock.units['WE2'], stock.house_money) == ''


def test_a_payee_without_an_account_is_known_by_name(db):
    stock = Stock(db)
    tx = stock.paid('2025-01-02', 'x', unit='WE2')
    db.execute("UPDATE BankTransactions SET CounterpartyIBAN = ''")
    stock.book(tx)
    assert [paid.target for paid in Payee(db, db.get('BankTransactions', tx)).rows] == [(stock.house_money, stock.units['WE2'])]
    assert payees.RECURS == 3


# ── what somebody wrote into a rule ──────────────────────────────────────────

@pytest.mark.parametrize('purpose, words, found', [
    ('Hausgeld Obj. 4711-002 WEG', '4711-002', 'whole'), ('Hausgeld Obj. 4711-0 02 WEG', '4711-002', 'whole'), ('Obj 4711 002', '4711-002', 'whole'),
    ('Obj. 10', 'Obj. 1', 'part'), ('Obj. 1, WEG', 'Obj. 1', 'whole'), ('Obj. 4711-0021', '4711-002', 'part'), ('Nr 14711', '4711', 'part'),
    ('Kontoführung Januar', 'kontofuehrung', 'whole'), ('Hausgeldabrechnung', 'hausgeld', 'whole'), ('Rechnung 12', 'Obj. 1', '')])
def test_the_words_of_a_rule(purpose, words, found):
    assert payees.carries(purpose, words) == found


def _write_rule(stock, number: str, unit: str, **more) -> int:
    return stock.db.insert('BookingRules', {'Name': unit, 'MatchIBAN': ACCOUNT, 'MatchPurpose': number, 'Direction': 'any',
                                            'CostTypeID': stock.house_money, 'PropertyID': stock.units[unit], **more})


def _best(stock, tx: int):
    return suggest.suggest(stock.db, stock.db.get('BankTransactions', tx))[0]


def test_own_rules_come_before_what_is_learned_from_their_bookings(stock):
    """The first payment booked by a rule of one's own taught the account alone, and nothing else was sure after that."""
    for unit, number in UNITS.items():
        _write_rule(stock, number, unit)
    assert stock.book_safe(stock.years(numbered, alike)) == (108, 0, 0)


def test_an_own_rule_beats_what_was_booked_otherwise(stock):
    txs = list(stock.years(numbered, alike, last=2023))
    stock.book(txs[0], 'WE7')
    stock.book(txs[3], 'WE7')
    _write_rule(stock, UNITS['WE2'], 'WE2')
    way = _best(stock, txs[6])
    assert way.safe and way.lines[0]['PropertyID'] == stock.units['WE2']


def test_two_own_rules_that_fit_are_not_sure(stock):
    for unit in ('WE2', 'WE7'):
        _write_rule(stock, UNITS[unit], unit)
    assert not _best(stock, stock.paid('2025-01-02', 'Hausgeld 01/2025 Obj. 4711-002 u. 4711-007', -50000)).safe


def test_a_rule_for_object_1_is_not_sure_of_object_10(stock):
    _write_rule(stock, 'Obj. 1', 'WE2')
    ten = stock.paid('2025-01-02', 'Hausgeld 01/2025 Obj. 10')
    assert not _best(stock, ten).safe and _best(stock, stock.paid('2025-01-02', 'Hausgeld 01/2025 Obj. 1')).safe
    _write_rule(stock, 'Obj. 10', 'WE7')
    way = _best(stock, ten)
    assert way.safe and way.lines[0]['PropertyID'] == stock.units['WE7']


# ── a rule that does not say which property ──────────────────────────────────

def nowhere(unit, year, month):
    return f'Hausgeld {month:02d}/{year}'


@pytest.fixture
def two_houses(stock):
    """With a second association nothing says which house is meant."""
    properties.save(stock.db, None, {**PLACE, 'OwnershipType': 'Condominium', 'ObjectType': 'Building', 'Abbreviation': 'Ulme4', 'LandArea': 9.0,
                                     'LivingArea': 9.0, 'ShareTotal': 1000})
    return stock


def test_house_money_for_the_house_alone_is_not_sure(stock):
    """There is only one association, but two flats and a garage in it."""
    txs = list(stock.years(nowhere, alike, last=2023, units=('WE2',)))
    way = _best(stock, txs[0])
    banking.book(stock.db, txs[0], way.lines)
    assert stock.db.get('Properties', way.lines[0]['PropertyID'])['Abbreviation'] == 'Eichen4'
    assert 'steht nur beim Haus, noch bei keiner Wohnung' in _best(stock, txs[1]).reasons and stock.book_safe(txs[1:])[0] == 0


def test_house_money_for_no_property_is_never_sure(two_houses):
    """Accepted with one click, the first payment went nowhere, and all others "safely" after it."""
    stock = two_houses
    txs = list(stock.years(nowhere, alike, last=2023, units=('WE2',)))
    way = _best(stock, txs[0])
    assert way.lines[0]['PropertyID'] is None
    banking.book(stock.db, txs[0], way.lines)
    assert 'noch keinem Objekt zugeordnet' in _best(stock, txs[1]).reasons and stock.book_safe(txs[1:]) == (0, 0, 11)


def test_the_property_said_once_is_enough(two_houses):
    stock = two_houses
    txs = list(stock.years(nowhere, alike, last=2023, units=('WE2',)))
    for tx in txs[:3]:
        banking.book(stock.db, tx, _best(stock, tx).lines)
    stock.book(txs[3])
    assert stock.book_safe(txs[4:]) == (8, 0, 0)


@pytest.mark.parametrize('code, sure', [('VERWALTUNG', True), ('ZINSEN', True), ('GRUNDSTEUER', False), ('INSTANDHALTUNG', False)])
def test_only_what_belongs_to_a_property_needs_one(stock, code, sure):
    first, second = (stock.paid(f'2025-0{month}-10', 'Abbuchung', name='Holm') for month in (1, 2))
    kind = stock.db.val('SELECT ID FROM CostTypes WHERE Code = ?', (code,))
    banking.book(stock.db, first, [{'AmountCents': -25000, 'CostTypeID': kind}])
    assert _best(stock, second).safe is sure


@pytest.mark.parametrize('learned', [0, 1])
def test_a_rule_for_the_account_alone_does_not_take_the_second_flat_along(stock, learned):
    txs = list(stock.years(numbered, alike, last=2023, units=('WE2', 'WE7')))
    _write_rule(stock, '', 'WE2', IsLearned=learned, HitCount=6)
    assert stock.book_safe(txs)[1] == 0


# ── together with corrections, and with booking what is ticked ───────────────

def contract(unit, year, month):
    """Without the word for house money: that would outweigh any correction."""
    return f'Vertrag {UNITS[unit]} {month:02d}/{year}'


@pytest.mark.parametrize('text', [numbered, contract])
def test_putting_right_one_flat_leaves_the_other_sure(stock, text):
    txs = list(stock.years(text, alike, last=2023, units=('WE2', 'WE7')))
    for tx in txs[:12]:
        stock.book(tx, 'WE2')                                   # as the app did before it could tell them apart
    for tx in txs[1:12:2]:
        stock.book(tx, 'WE7')
    assert stock.book_safe(txs[12:]) == (12, 0, 0)


@pytest.mark.parametrize('take_back', [
    lambda db, txs: [banking.unbook(db, tx) for tx in txs], lambda db, txs: bulk.reopen(db, txs),
    lambda db, txs: [banking.ignore(db, tx) or db.update('BankTransactions', tx, {'Status': 'open'}) for tx in txs]], ids=['unbook', 'reopen', 'ignore'])
def test_what_is_taken_back_by_hand_is_not_booked_again_by_itself(stock, take_back):
    """The number says which flat it is, not whether house money was right."""
    txs = list(stock.years(contract, alike, last=2023, units=('WE2', 'WE7')))
    stock.teach(txs, ('WE2', 'WE7'), times=6)
    take_back(stock.db, [txs[2], txs[4]])                       # both of the first flat
    way = _best(stock, txs[2])
    assert 'zuletzt anders gebucht' in way.reasons and way.lines[0]['PropertyID'] == stock.units['WE2']
    assert stock.book_safe([txs[2], txs[4]])[0] == 0
    assert stock.book_safe(txs[13::2]) == (6, 0, 0), 'the other flat has nothing to do with it'
    stock.book(txs[2])
    assert stock.book_safe(txs) == (7, 0, 0), 'confirmed by hand, it counts again'


def test_another_kind_of_cost_for_one_flat_is_a_correction_of_the_kind(stock):
    txs = list(stock.years(contract, alike, last=2023, units=('WE2', 'WE7')))
    stock.teach(txs, ('WE2', 'WE7'), times=6)
    reserve = stock.db.val("SELECT ID FROM CostTypes WHERE Code = 'RUECKLAGE'")
    banking.book(stock.db, txs[2], [{'AmountCents': -25000, 'CostTypeID': reserve, 'PropertyID': stock.units['WE2']}])
    assert not _best(stock, txs[12]).safe and _best(stock, txs[13]).safe


def test_the_property_is_recognised_for_what_is_booked_by_its_kind(stock):
    txs = list(stock.years(numbered, alike, last=2023))
    stock.teach(txs)
    ctx = suggest.Context(stock.db)
    found = {stock.truth[tx]: suggest.as_kind(ctx, stock.db.get('BankTransactions', tx), ctx.cost_by_code['HAUSGELD'])['PropertyID'] for tx in txs[-3:]}
    assert found == stock.units


# ── the pages ────────────────────────────────────────────────────────────────

def test_the_list_says_which_flat(writer, site):  # noqa: F811
    with contextlib.closing(open_client(site.a, 'test')) as db:
        stock = Stock(db)
        txs = list(stock.years(numbered, alike, last=2023))
        stock.teach(txs)
    page = writer.get('/transactions?year=all&status=&search=4711-007').text
    assert page.count('<td>Eichen4-WE7</td>') == 12 and '<td>Eichen4-WE2</td>' not in page
    assert markup_problems(page) == []
    assert writer.get('/transactions?year=all&status=booked&search=Eichen4-TG3').text.count('<td>Eichen4-TG3</td>') == 1


def test_nothing_is_booked_with_one_click_while_the_flat_is_open(writer, site):  # noqa: F811
    """That click taught rules without a property."""
    with contextlib.closing(open_client(site.a, 'test')) as db:
        stock = Stock(db)
        txs = list(stock.years(numbered, alike, last=2023))
        page = writer.get(f'/transactions?year=all&id={txs[0]}').text
        assert '>Wohnung wählen<' in page and '>Übernehmen<' not in page, 'the house is known, the flat is not'
        stock.book(txs[0])
        page = writer.get(f'/transactions?year=all&id={txs[3]}').text
        assert '>Übernehmen<' in page and markup_problems(page) == []
        way = _best(stock, txs[4])
        assert way.lines[0]['PropertyID'] is None and 'trägt eine andere Kennung als die bisherigen Zahlungen' in way.reasons
        page = writer.get(f'/transactions?year=all&id={txs[4]}').text
        assert '>Objekt wählen<' in page and '>Übernehmen<' not in page
        assert 'autofocus' in writer.get(f'/transactions?year=all&id={txs[4]}&use=kw{stock.house_money}').text


def test_the_page_says_how_the_flats_are_told_apart(writer, site):  # noqa: F811
    with contextlib.closing(open_client(site.a, 'test')) as db:
        stock = Stock(db)
        txs = list(stock.years(numbered, alike, last=2023))
        stock.book(txs[0])
        rule = db.val('SELECT ID FROM BookingRules')
        assert 'für mehrere Objekte gezahlt' not in writer.get(f'/transactions/rules?id={rule}').text
        stock.book(txs[1])
    assert 'bei diesem Objekt: Kennung 4711002.' in writer.get(f'/transactions/rules?id={rule}').text


def test_the_page_says_where_the_property_is_missing(writer, site):  # noqa: F811
    with contextlib.closing(open_client(site.a, 'test')) as db:
        kinds = {code: db.val('SELECT ID FROM CostTypes WHERE Code = ?', (code,)) for code in ('HAUSGELD', 'VERWALTUNG')}
        ids = {code: db.insert('BookingRules', {'Name': code, 'MatchIBAN': ACCOUNT, 'CostTypeID': kind, 'IsLearned': 1}) for code, kind in kinds.items()}
    page = writer.get(f"/transactions/rules?id={ids['HAUSGELD']}").text
    assert page.count('>fehlt<') == 1 and 'hier fehlt es noch' in page and markup_problems(page) == []
    assert f'/transactions?search={ACCOUNT}&amp;year=all' in page
    assert 'hier fehlt es noch' not in writer.get(f"/transactions/rules?id={ids['VERWALTUNG']}").text


# ── made-up managers ─────────────────────────────────────────────────────────

@pytest.mark.parametrize('seed', [5030, 5043, 5234, 20002, 20186, 20199, 60073, 90098, 300027, 350064, 420483, 500253, 730177])
def test_no_payment_goes_to_the_wrong_flat_unseen(seed):
    """Those of ``tests/random_payees.py`` that once found a mistake. After a change run more of them, with new numbers."""
    count, wrong = random_payees.run(seed)
    assert not wrong, '\n'.join(wrong)
    if count.total() == sum(count[style, how] for style, how in count if style in ('number', 'short', 'word')):
        assert sum(count[key] for key in count if key[1] == 'safe') > 0.8 * count.total(), 'and most of them needed no look'
