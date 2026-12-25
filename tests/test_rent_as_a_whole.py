# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""A tenant transfers his rent, not its parts.

What arrives on the account is booked as "Miete" in one line, whatever the amount: the agreed
rent, more, less. What of it was cold rent and what an advance payment is worked out where it
matters - in the tenant account and in the operating cost statement - and not in the bank
movement. The one thing that may ride along with a rent is an instalment of the deposit.
"""
import sqlite3

import pytest

from uimmo import banking, contacts, leases, properties, suggest
from uimmo.billing import settlement
from uimmo.db import Database
from uimmo.db.seed import COST_TYPES
from uimmo.util import make_iban
from uimmo.version import SCHEMA_VERSION

from tests.test_document_groups import schema_with_base_type

OWN = make_iban('DE', '777777770000000001')
TENANT = make_iban('DE', '777777770000000002')
STRANGER = make_iban('DE', '777777770000000003')
RENT, ADVANCE, HEATING, PARKING = 60000, 12000, 8000, 3000
TOTAL = RENT + ADVANCE + HEATING + PARKING


@pytest.fixture
def stock(db):
    """A house with two flats; flat A is rented since 2020 for 830 a month, of which 200 are advances."""
    ids = {'house': properties.save(db, None, {
        'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Haus', 'LandArea': 400.0, 'LivingArea': 200.0,
        'Country': 'Deutschland', 'IsActive': 1})}
    for letter in 'AB':
        ids[letter] = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': ids['house'],
                                                 'Abbreviation': f'Haus-{letter}', 'LivingArea': 100.0, 'IsActive': 1})
    ids['tenant'] = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': 'Ida', 'LastName': 'Brandt',
                                             'Country': 'Deutschland'}, [TENANT])
    ids['lease'] = leases.save(db, None, {'PropertyID': ids['A'], 'StartDate': '2020-01-01', 'DepositCents': 180000},
                               [ids['tenant']])
    leases.save_term(db, ids['lease'], None, {
        'ValidFrom': '2020-01-01', 'ColdRentCents': RENT, 'OperatingAdvanceCents': ADVANCE,
        'HeatingAdvanceCents': HEATING, 'OtherCents': PARKING, 'Persons': 1})
    ids['account'] = banking.save_account(db, None, {'Name': 'Mieten', 'AccountType': 'Rent', 'IBAN': OWN})
    return db, ids


def movement(stock_, day: str, cents: int, purpose: str = 'Miete', iban: str = TENANT, name: str = 'Ida Brandt') -> dict:
    db, ids = stock_
    banking.import_rows(db, ids['account'], [{
        'BookingDate': day, 'ValueDate': day, 'AmountCents': cents, 'CounterpartyName': name, 'CounterpartyIBAN': iban,
        'Purpose': purpose, 'EndToEndID': '', 'MandateRef': '', 'CreditorID': '', 'BankRef': f'{day}-{cents}-{purpose}'}])
    return dict(db.one('SELECT * FROM BankTransactions ORDER BY ID DESC LIMIT 1'))


def lines_of(found, cost) -> list:
    codes = {cost(code): code for code in ('MIETE', 'KAUTION', 'KALTMIETE', 'BK_VORAUSZAHLUNG', 'HK_VORAUSZAHLUNG',
                                           'MIETE_SONSTIGE', 'BK_ABRECHNUNG')}
    return [(codes.get(line['CostTypeID'], '?'), line['AmountCents']) for line in found.lines]


def book_rent(stock_, cost, day: str, cents: int) -> None:
    """Import a payment of the tenant and book it the way the first suggestion says."""
    db, _ = stock_
    tx = movement(stock_, day, cents)
    banking.book(db, tx['ID'], suggest.suggest(db, tx)[0].lines, source='suggestion')


# ── the cost type ────────────────────────────────────────────────────────────

def test_a_new_stock_knows_rent_as_one_cost_type(db):
    rows = {r['Code']: dict(r) for r in db.q("SELECT * FROM CostTypes WHERE CostGroup IN ('rent', 'advance')")}
    assert (rows['MIETE']['Name'], rows['MIETE']['Kind'], rows['MIETE']['IsActive']) == ('Miete', 'income', 1)
    assert rows['MIETE']['SortOrder'] < min(r['SortOrder'] for code, r in rows.items() if code != 'MIETE')
    assert 'miete' in rows['MIETE']['Keywords'].split(',')
    assert 'miete' not in rows['KALTMIETE']['Keywords'].split(',')          # the plain word means the whole rent


def old_stock(path, keywords: str = 'miete,kaltmiete,grundmiete'):
    """A database as version 0.2 left it: the tables and the cost types of then, one booking of cold rent."""
    con = sqlite3.connect(path)
    con.executescript(schema_with_base_type().replace("    UploadedBy TEXT NOT NULL DEFAULT '',\n    IsFiledOnly INTEGER NOT NULL DEFAULT 0\n",
                                            "    UploadedBy TEXT NOT NULL DEFAULT ''\n"))                    # added by version 0.4
    for order, row in enumerate([r for r in COST_TYPES if r[0] != 'MIETE'], 1):
        con.execute('INSERT INTO CostTypes (Code, Name, Kind, CostGroup, IsAllocatable, AllocationKey, MeterType, BetrKVNo, '
                    'Keywords, SortOrder) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                    (*row[:8], keywords if row[0] == 'KALTMIETE' else row[8], order * 10))
    con.execute("INSERT INTO Bookings (BookingDate, AmountCents, CostTypeID, CreatedAt) SELECT '2025-01-03', 60000, ID, "
                "'2025-01-03' FROM CostTypes WHERE Code = 'KALTMIETE'")
    con.execute('PRAGMA user_version = 2')
    con.commit()
    con.close()


def test_an_existing_stock_gets_the_cost_type_and_keeps_its_bookings(tmp_path):
    old_stock(tmp_path / 'old.db')
    database = Database(tmp_path / 'old.db')
    try:
        assert database.val('PRAGMA user_version') == SCHEMA_VERSION == 8
        rent = database.one("SELECT * FROM CostTypes WHERE Code = 'MIETE'")
        assert (rent['Name'], rent['Kind'], rent['CostGroup'], rent['AllocationKey']) == ('Miete', 'income', 'rent', 'direct')
        assert rent['SortOrder'] < database.val("SELECT SortOrder FROM CostTypes WHERE Code = 'KALTMIETE'")
        assert database.val("SELECT Keywords FROM CostTypes WHERE Code = 'KALTMIETE'") == 'kaltmiete,grundmiete,nettomiete'
        assert database.val("SELECT COUNT(*) FROM CostTypes WHERE Code = 'MIETE'") == 1
        kept = database.one('SELECT b.AmountCents, c.Code FROM Bookings b JOIN CostTypes c ON c.ID = b.CostTypeID')
        assert (kept['AmountCents'], kept['Code']) == (60000, 'KALTMIETE')
    finally:
        database.close()


def test_keywords_the_user_changed_are_left_alone(tmp_path):
    old_stock(tmp_path / 'old.db', keywords='miete,pacht')
    database = Database(tmp_path / 'old.db')
    try:
        assert database.val("SELECT Keywords FROM CostTypes WHERE Code = 'KALTMIETE'") == 'miete,pacht'
    finally:
        database.close()


# ── what is suggested ────────────────────────────────────────────────────────

def test_the_agreed_rent_is_one_line_and_safe(stock, cost):
    db, ids = stock
    best = suggest.suggest(db, movement(stock, '2025-03-03', TOTAL))[0]
    assert lines_of(best, cost) == [('MIETE', TOTAL)] and best.safe
    line = best.lines[0]
    assert (line['LeaseID'], line['PropertyID'], line['ContactID']) == (ids['lease'], ids['A'], ids['tenant'])
    assert (line['PeriodFrom'], line['PeriodTo'], line['Text']) == ('2025-03-01', '2025-03-31', 'Miete 03/2025')


@pytest.mark.parametrize('cents', [TOTAL + 2500, TOTAL - 6000, 1, 3 * TOTAL])
def test_more_or_less_than_agreed_is_still_rent_in_one_line(stock, cost, cents):
    """Booked as it came. Only a look is asked for: the amount is not what the lease says."""
    db, _ = stock
    db.update('Leases', stock[1]['lease'], {'DepositCents': 0})
    found = suggest.suggest(db, movement(stock, '2025-03-03', cents))
    assert lines_of(found[0], cost) == [('MIETE', cents)]
    assert not found[0].safe and any('weicht vom Soll ab' in reason for reason in found[0].reasons)
    assert all('KALTMIETE' not in [code for code, _ in lines_of(s, cost)] for s in found)


def test_no_suggestion_splits_a_rent_into_its_parts_any_more(stock, cost):
    db, _ = stock
    for cents in (TOTAL, TOTAL + 100, ADVANCE, RENT):
        for found in suggest.suggest(db, movement(stock, '2025-04-02', cents, purpose=f'Miete April {cents}')):
            parts = {code for code, _ in lines_of(found, cost)}
            assert not parts & {'KALTMIETE', 'BK_VORAUSZAHLUNG', 'HK_VORAUSZAHLUNG', 'MIETE_SONSTIGE'}, (cents, parts)


def test_a_rent_from_somebody_unknown_is_rent_and_not_cold_rent(stock, cost):
    """No lease fits (another account, another name): the word "Miete" still says what it is."""
    db, _ = stock
    found = suggest.suggest(db, movement(stock, '2025-03-03', 45000, 'Miete Maerz', STRANGER, 'Otto Fremd'))
    assert found and lines_of(found[0], cost) == [('MIETE', 45000)] and not found[0].safe


# ── the deposit that rides along ─────────────────────────────────────────────

def test_more_than_the_rent_while_the_deposit_is_open_offers_an_instalment(stock, cost):
    """As the second way, right below the plain rent: more than the rent is as often a month made up for,
    and the deposit of a lease older than the stock was never booked here."""
    db, ids = stock
    found = suggest.suggest(db, movement(stock, '2025-03-03', TOTAL + 60000))
    assert lines_of(found[0], cost) == [('MIETE', TOTAL + 60000)]
    assert lines_of(found[1], cost) == [('MIETE', TOTAL), ('KAUTION', 60000)]
    assert not found[0].safe and not found[1].safe
    assert any('Kaution' in reason and '1.800,00' in reason for reason in found[1].reasons)
    assert {line['LeaseID'] for line in found[1].lines} == {ids['lease']}
    assert sum(line['AmountCents'] for line in found[1].lines) == TOTAL + 60000


def instalments(db, tx, cost) -> list:
    return [lines_of(s, cost) for s in suggest.suggest(db, tx) if any(code == 'KAUTION' for code, _ in lines_of(s, cost))]


def test_what_is_booked_to_the_deposit_counts(stock, cost):
    """1.800 agreed, 1.500 paid: 300 can still be an instalment, 400 cannot."""
    db, ids = stock
    tx = movement(stock, '2020-01-02', 150000, 'Kaution')
    banking.book(db, tx['ID'], suggest.suggest(db, tx)[0].lines, source='manual')
    assert instalments(db, movement(stock, '2025-03-03', TOTAL + 30000), cost) == [[('MIETE', TOTAL), ('KAUTION', 30000)]]
    assert instalments(db, movement(stock, '2025-04-03', TOTAL + 40000), cost) == []


def test_without_an_open_deposit_nothing_is_split_off(stock, cost):
    db, ids = stock
    db.update('Leases', ids['lease'], {'DepositCents': 0})
    found = suggest.suggest(db, movement(stock, '2025-03-03', TOTAL + 60000))
    assert [lines_of(s, cost) for s in found if s.kind == 'lease'] == [[('MIETE', TOTAL + 60000)]]


def test_a_payment_that_names_the_deposit_is_the_deposit(stock, cost):
    db, _ = stock
    best = suggest.suggest(db, movement(stock, '2025-03-03', 60000, 'Kaution 2. Rate'))[0]
    assert lines_of(best, cost) == [('KAUTION', 60000)]


# ── where the parts are worked out ───────────────────────────────────────────

def test_the_tenant_account_counts_the_rent_as_paid(stock, cost):
    db, ids = stock
    book_rent(stock, cost, '2025-01-03', TOTAL)
    book_rent(stock, cost, '2025-02-03', TOTAL - 5000)
    account = {row['Month']: (row['DueCents'], row['PaidCents'], row['DiffCents'])
               for row in leases.account(db, leases.get(db, ids['lease']), 2025)}
    assert account['2025-01-01'] == (TOTAL, TOTAL, 0)
    assert account['2025-02-01'] == (TOTAL, TOTAL - 5000, -5000)
    assert leases.arrears(db, '2025-02-28')[0]['MissingCents'] == 5000


def paid(stock_, first='2025-01-01', last='2025-12-31') -> int:
    db, ids = stock_
    return leases.paid_advances(db, leases.get(db, ids['lease']), first, last)


def test_a_rent_paid_in_full_holds_the_advance_that_was_agreed(stock, cost):
    for month in range(1, 13):
        book_rent(stock, cost, f'2025-{month:02d}-03', TOTAL)
    assert paid(stock) == 12 * (ADVANCE + HEATING)
    assert paid(stock, '2025-04-01', '2025-06-30') == 3 * (ADVANCE + HEATING)


def test_a_short_payment_is_missing_rent_and_the_advance_is_paid(stock, cost):
    """The advance is covered first; what is missing shows in the tenant account and nowhere twice."""
    book_rent(stock, cost, '2025-01-03', TOTAL - 6000)
    assert paid(stock) == ADVANCE + HEATING


def test_a_payment_smaller_than_the_advance_is_all_the_advance_there_is(stock, cost):
    book_rent(stock, cost, '2025-01-03', 5000)
    assert paid(stock) == 5000


def test_more_than_agreed_is_no_higher_advance(stock, cost):
    """A tenant who pays more has a credit in his account. It becomes an advance when the lease says so."""
    db, ids = stock
    db.update('Leases', ids['lease'], {'DepositCents': 0})
    book_rent(stock, cost, '2025-01-03', TOTAL + 5000)
    assert paid(stock) == ADVANCE + HEATING
    leases.save_term(db, ids['lease'], None, {'ValidFrom': '2025-01-01', 'ColdRentCents': RENT, 'OtherCents': PARKING,
                                              'OperatingAdvanceCents': ADVANCE + 5000, 'HeatingAdvanceCents': HEATING,
                                              'Persons': 1})
    assert paid(stock) == ADVANCE + HEATING + 5000


def test_two_payments_for_one_month_count_together(stock, cost):
    book_rent(stock, cost, '2025-01-03', 10000)
    book_rent(stock, cost, '2025-01-17', TOTAL - 10000)
    assert paid(stock) == ADVANCE + HEATING


def test_a_month_without_a_payment_holds_no_advance(stock, cost):
    book_rent(stock, cost, '2025-01-03', TOTAL)
    book_rent(stock, cost, '2025-03-03', TOTAL)
    assert paid(stock) == 2 * (ADVANCE + HEATING)


def test_parts_booked_one_by_one_still_count_and_never_twice(stock, cost):
    """Bookings from before, or a tenant who transfers his advance on its own."""
    db, ids = stock

    def by_hand(day, parts):
        tx = movement(stock, day, sum(cents for _, cents in parts))
        banking.book(db, tx['ID'], [{'AmountCents': cents, 'CostTypeID': cost(code), 'LeaseID': ids['lease'],
                                     'PropertyID': ids['A'], 'PeriodFrom': day[:8] + '01'} for code, cents in parts],
                     source='manual')

    by_hand('2025-01-03', [('KALTMIETE', RENT), ('BK_VORAUSZAHLUNG', ADVANCE), ('HK_VORAUSZAHLUNG', HEATING),
                           ('MIETE_SONSTIGE', PARKING)])
    assert paid(stock) == ADVANCE + HEATING
    by_hand('2025-02-03', [('BK_VORAUSZAHLUNG', ADVANCE)])              # the advance alone ...
    book_rent(stock, cost, '2025-02-04', TOTAL - ADVANCE)               # ... and the rest as rent
    assert paid(stock, '2025-02-01', '2025-02-28') == ADVANCE + HEATING
    by_hand('2025-03-03', [('BK_VORAUSZAHLUNG', ADVANCE + HEATING + 4000)])     # booked as an advance: it is one
    assert paid(stock, '2025-03-01', '2025-03-31') == ADVANCE + HEATING + 4000


def test_the_statement_takes_the_advances_from_the_rents(stock, cost):
    db, ids = stock
    for month in range(1, 13):
        book_rent(stock, cost, f'2025-{month:02d}-03', TOTAL if month != 6 else TOTAL + 5000)
    db.update('Leases', ids['lease'], {'DepositCents': 0})
    number = settlement.create(db, ids['house'], '2025-01-01', '2025-12-31', advance_mode='paid')
    row = next(r for r in settlement.compute(db, number)['rows'] if r['lease'])
    assert row['advance_cents'] == 12 * (ADVANCE + HEATING)
    settlement.update(db, number, 'Abrechnung', 'agreed', '')
    assert next(r for r in settlement.compute(db, number)['rows'] if r['lease'])['advance_cents'] == 12 * (ADVANCE + HEATING)
