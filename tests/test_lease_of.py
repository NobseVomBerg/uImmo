# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""A rent booked to the flat finds its lease.

The account of a tenant goes by the lease of a booking. Who books by hand thinks of the flat, and a rent without its lease is missing
in that account and in the statement, for years and unseen. So the app enters the lease where only one can be meant, and asks where
there are several. It must not put a payment on the account of the wrong tenant without a word. All names and amounts are made up.
"""
import sqlite3

import pytest

from tests import random_leases
from tests.test_document_groups import schema_without_no_lease
from tests.test_new_advance import House
from uimmo import banking, bulk, contacts, lease_of, leases, receipts, suggest
from uimmo.billing import settlement
from uimmo.db import Database
from uimmo.errors import ValidationError
from uimmo.util import make_iban
from uimmo.version import SCHEMA_VERSION

RENT = 60000                        # what House.let agrees on: 500 cold and 100 in advance
KNOWN, OTHER, STRANGE, OWN, UNKNOWN = (make_iban('DE', f'5001051700047110{number:02d}') for number in (9, 10, 11, 12, 13))


class Stock(House):
    """Two flats and a bank account. Payments are entered as the bank statement brings them."""

    def __init__(self, db, cost):
        super().__init__(db, cost)
        self.account = db.insert('BankAccounts', {'Name': 'Mietenkonto', 'IBAN': OWN})
        self.count = 0

    def paid(self, day: str, name: str = 'Jonte Brehm', cents: int = RENT, iban: str = STRANGE, purpose: str = 'Dauerauftrag') -> int:
        self.count += 1
        return self.db.insert('BankTransactions', {
            'BankAccountID': self.account, 'BookingDate': day, 'AmountCents': cents, 'CounterpartyName': name, 'CounterpartyIBAN': iban,
            'Purpose': purpose, 'DedupKey': f'k{self.count}', 'Status': 'open'})

    def book(self, tx: int, code: str = 'MIETE', place: int = None, **more) -> dict:
        """Book a payment in one line; returns the row that is stored."""
        cents = self.db.get('BankTransactions', tx)['AmountCents']
        banking.book(self.db, tx, [{'AmountCents': cents, 'CostTypeID': self.cost(code), 'PropertyID': place, **more}])
        return dict(self.db.one('SELECT * FROM Bookings WHERE TransactionID = ? ORDER BY ID DESC', (tx,)))

    def lease_for(self, *paid, code: str = 'MIETE', place: int = None, **more):
        """The lease a payment is booked to, or ``'?'`` if the user is asked. ``paid``: as for :meth:`paid`, ``more``: columns of the booking."""
        assert more.keys() <= set(banking.LINE_FIELDS)
        try:
            return self.book(self.paid(*paid), code, place, **more)['LeaseID']
        except lease_of.Unclear:
            return '?'

    def named(self, lease: int, first: str = 'Ida', iban: str = '') -> int:
        """Give the tenant of a lease a first name and an account. Returns the lease."""
        person = leases.tenants(self.db, lease)[0]
        self.db.update('Contacts', person['ID'], {'FirstName': first})
        if iban:
            contacts.add_iban(self.db, person['ID'], iban)
        return lease

    def owes(self, lease: int, year: int = 2025) -> int:
        """What is missing in the account of a tenant."""
        return -sum(month['DiffCents'] for month in leases.account(self.db, leases.get(self.db, lease), year))

    def offers(self, tx: int) -> list:
        """``[(cost type, lease, safe)]``, the best first."""
        return [(way.lines[0]['CostTypeName'], way.lines[0]['LeaseID'], way.safe)
                for way in suggest.suggest(self.db, self.db.get('BankTransactions', tx))]

    def before(self, *paid, code: str = 'MIETE', place: int = None) -> int:
        """A payment as it was booked before this version: to the flat, to no lease, and with a rule learned from it."""
        tx, place = self.paid(*paid), place or self.flats[0]
        row = self.db.get('BankTransactions', tx)
        self.db.insert('Bookings', {'TransactionID': tx, 'BookingDate': row['BookingDate'], 'AmountCents': row['AmountCents'],
                                    'CostTypeID': self.cost(code), 'PropertyID': place, 'Text': row['Purpose']})
        self.db.update('BankTransactions', tx, {'Status': 'booked'})
        rule = self.db.one('SELECT ID, HitCount FROM BookingRules WHERE MatchIBAN = ? AND LeaseID IS NULL', (row['CounterpartyIBAN'],))
        if rule:
            self.db.update('BookingRules', rule['ID'], {'HitCount': rule['HitCount'] + 1})
        else:
            self.db.insert('BookingRules', {'Name': row['CounterpartyName'], 'MatchIBAN': row['CounterpartyIBAN'], 'Direction': 'in', 'HitCount': 1,
                                            'CostTypeID': self.cost(code), 'PropertyID': place, 'IsLearned': 1, 'IsActive': 1})
        return tx


@pytest.fixture
def stock(db, cost):
    return Stock(db, cost)


# ── one lease ────────────────────────────────────────────────────────────────

def test_a_rent_for_a_flat_is_booked_to_its_lease(stock):
    lease = stock.let()
    for month in range(1, 13):
        assert stock.book(stock.paid(f'2025-{month:02d}-03'), place=stock.flats[0])['LeaseID'] == lease
    assert stock.owes(lease) == 0
    stock.costs(5000)
    stock.settle()
    assert [(row['advance_cents'], row['balance_cents']) for row in stock.computed()['rows'] if row['lease']] == [(120000, -115000)]


@pytest.mark.parametrize('code', sorted(lease_of.TENANCY))
def test_all_that_only_tenants_pay_finds_it(stock, code):
    lease = stock.let()
    assert stock.lease_for('2025-03-03', code=code, place=stock.flats[0]) == lease


@pytest.mark.parametrize('code, cents', [
    ('HAUSGELD', -RENT), ('INSTANDHALTUNG', -RENT), ('GRUNDSTEUER', -RENT), ('SONSTIGE_AUSGABE', -RENT), ('SONSTIGE_EINNAHME', RENT), ('PRIVAT', RENT),
    ('UMBUCHUNG', RENT)])
def test_everything_else_needs_none_and_gets_none(stock, code, cents):
    stock.let()
    assert stock.lease_for('2025-03-03', 'Holm Dienste GmbH', cents, code=code, place=stock.flats[0]) is None


def test_without_the_flat_only_the_payer_tells(stock):
    """The other flat may be let as well, only nobody has entered its lease yet."""
    lease = stock.named(stock.let(1))
    for month, place in enumerate((None, stock.top), 3):
        assert stock.lease_for(f'2025-{month:02d}-03', place=place) == '?'
        row = stock.book(stock.paid(f'2025-{month:02d}-03', 'Ida Quast', iban=KNOWN), place=place)
        assert (row['LeaseID'], row['PropertyID']) == (lease, stock.flats[1]), 'the flat comes along with the lease'


def test_an_account_that_paid_for_somebody_is_not_enough_without_the_flat(stock):
    """An authority that pays the same rent for two, and nobody has entered the lease of the second one."""
    lease = stock.let(1)
    assert stock.lease_for('2025-03-03', 'Jobcenter Beispielstadt', place=stock.flats[1]) == lease
    assert stock.lease_for('2025-04-03', 'Jobcenter Beispielstadt') == '?'
    assert stock.lease_for('2025-04-03', 'Jobcenter Beispielstadt', place=stock.top) == '?'


def test_where_there_is_only_one_thing_to_let_nobody_has_to_choose_it(stock):
    lease = stock.let()
    stock.db.execute('DELETE FROM Properties WHERE ID = ?', (stock.flats[1],))
    for place in (None, stock.top, stock.flats[0]):
        row = stock.book(stock.paid('2025-03-03'), place=place)
        assert (row['LeaseID'], row['PropertyID']) == (lease, stock.flats[0])


def test_a_lease_that_is_chosen_stays(stock):
    stock.let()
    other = stock.let(1, 'Rehbein')
    assert stock.lease_for('2025-03-03', place=stock.flats[0], LeaseID=other) == other


def test_each_line_of_a_payment_finds_its_own(stock):
    lease, other = stock.let(), stock.let(1, 'Rehbein')
    tx = stock.paid('2025-03-03', cents=2 * RENT)
    banking.book(stock.db, tx, [{'AmountCents': RENT, 'CostTypeID': stock.cost('MIETE'), 'PropertyID': flat} for flat in stock.flats])
    assert [row['LeaseID'] for row in banking.bookings_of(stock.db, tx)] == [lease, other]


def test_who_paid_is_known_from_then_on(stock):
    """A partner with another name: after one payment booked by hand the next is recognised, with its lease and its month."""
    lease = stock.let()
    stock.let(1, 'Rehbein')
    stock.book(stock.paid('2025-01-03'), place=stock.flats[0])
    following = stock.paid('2025-02-03')
    assert stock.offers(following)[0] == ('Miete', lease, True)
    assert suggest.book_safe(stock.db, [following])['Booked'] == 1
    assert stock.db.val('SELECT PeriodFrom FROM Bookings WHERE TransactionID = ?', (following,)) == '2025-02-01'


# ── who moved, and when ──────────────────────────────────────────────────────

@pytest.fixture
def moved(stock):
    """Quast left the first flat in the middle of June, Rehbein came the day after. Kern has lived in the second one all the time."""
    stock.old = stock.named(stock.let(0, 'Quast', '2020-01-01', '2025-06-15'), iban=KNOWN)
    stock.new = stock.named(stock.let(0, 'Rehbein', '2025-06-16'), 'Mia')
    stock.beside = stock.named(stock.let(1, 'Kern', '2020-01-01'), 'Ole', OTHER)
    return stock


NOBODY, OLD, NEW, BESIDE = ('Jonte Brehm', RENT, STRANGE), ('Ida Quast', RENT, KNOWN), ('Mia Rehbein', RENT, STRANGE), ('Ole Kern', RENT, OTHER)


@pytest.mark.parametrize('day, payer, meant', [
    # nobody knows the payer: the time decides, and near the move it does not
    ('2025-03-03', NOBODY, 'old'), ('2025-05-03', NOBODY, 'old'), ('2025-05-20', NOBODY, '?'), ('2025-06-03', NOBODY, '?'), ('2025-07-03', NOBODY, '?'),
    ('2025-07-14', NOBODY, '?'), ('2025-07-17', NOBODY, 'new'), ('2025-12-30', NOBODY, 'new'),
    # the payer is one of them
    ('2025-06-03', OLD, 'old'), ('2025-06-20', OLD, 'old'), ('2025-05-20', NEW, 'new'), ('2025-07-03', NEW, 'new'),
    # an old debt, long after somebody else has moved in
    ('2025-11-03', OLD, 'old'), ('2026-09-03', OLD, 'old'),
    # somebody who lives next door: one of the two is wrong, the flat or the payer
    ('2025-03-03', BESIDE, '?'), ('2025-11-03', BESIDE, '?')])
def test_the_day_and_the_payer_say_which_lease(moved, day, payer, meant):
    assert moved.lease_for(day, *payer, place=moved.flats[0]) == {'old': moved.old, 'new': moved.new, '?': '?'}[meant]


@pytest.mark.parametrize('period, payer, meant', [
    (('2025-05-01', '2025-05-31'), NOBODY, 'old'), (('2025-05-01', None), NOBODY, 'old'), (('2025-06-01', '2025-06-15'), NOBODY, 'old'),
    (('2025-06-16', '2025-06-30'), NOBODY, 'new'), (('2025-07-01', None), NOBODY, 'new'), (('2025-06-01', '2025-06-30'), NOBODY, '?'),
    (('2025-06-01', None), NOBODY, '?'), (('2025-06-01', None), OLD, 'old'), (('2025-06-01', None), NEW, 'new'), (('2025-09-01', None), OLD, '?')])
def test_the_time_a_rent_is_for_says_more_than_the_day_it_came(moved, period, payer, meant):
    found = moved.lease_for('2025-07-03', *payer, place=moved.flats[0], PeriodFrom=period[0], PeriodTo=period[1])
    assert found == {'old': moved.old, 'new': moved.new, '?': '?'}[meant]


def test_who_has_moved_inside_the_house_and_pays_for_the_old_flat_is_asked_about(moved):
    """The rent of today is due for the new flat, and the old one was chosen out of habit - or it is a debt."""
    moved.db.execute('UPDATE Leases SET EndDate = ? WHERE ID = ?', ('2025-06-15', moved.beside))
    later = moved.let(1, 'Quast', '2025-06-16')
    moved.db.execute('UPDATE LeaseTenants SET ContactID = ? WHERE LeaseID = ?', (leases.tenants(moved.db, moved.old)[0]['ID'], later))
    with pytest.raises(lease_of.Unclear, match='^Die Zahlung kommt von Quast, Ida .Tanne-2., gewählt ist Tanne-1. Bitte den Mietvertrag wählen'):
        moved.book(moved.paid('2025-09-03', *OLD), place=moved.flats[0])
    assert moved.lease_for('2025-09-03', *OLD, place=moved.flats[1]) == later
    assert moved.lease_for('2025-09-03', *OLD) == later, 'without a flat the account alone says it'


def test_who_paid_for_somebody_before_they_moved_is_known_afterwards(moved):
    """A partner with another name. The new flat was let to somebody else before, whose rent comes from an account nobody knows either."""
    moved.db.execute('UPDATE Leases SET EndDate = ? WHERE ID = ?', ('2025-06-15', moved.beside))
    later = moved.let(1, 'Quast', '2025-06-16')
    moved.db.execute('UPDATE LeaseTenants SET ContactID = ? WHERE LeaseID = ?', (leases.tenants(moved.db, moved.old)[0]['ID'], later))
    assert moved.lease_for('2025-03-03', *NOBODY, place=moved.flats[0]) == moved.old
    known = lease_of.Tenancies(moved.db).by_id
    assert known[later]['RuleIbans'] == known[moved.old]['RuleIbans'] == {STRANGE} and not known[moved.new]['RuleIbans']
    by_context = suggest.Context(moved.db).tenancies.by_id
    assert {lease: known[lease]['RuleIbans'] for lease in known} == {lease: by_context[lease]['RuleIbans'] for lease in by_context}


@pytest.mark.parametrize('day, cents, payer, meant', [
    ('2025-05-20', 150000, NOBODY, 'new'), ('2025-05-20', 150000, NEW, 'new'), ('2025-07-20', 150000, NOBODY, 'new'),
    ('2025-01-20', 150000, NOBODY, 'old'),
    # it goes back when somebody else lives there already
    ('2025-09-10', -150000, NOBODY, 'old'), ('2026-04-10', -150000, OLD, 'old'), ('2025-09-10', -150000, OLD, 'old'), ('2025-09-10', -150000, NEW, 'new')])
def test_a_deposit_comes_early_and_goes_late(moved, day, cents, payer, meant):
    name, _, iban = payer
    assert moved.lease_for(day, name, cents, iban, code='KAUTION', place=moved.flats[0]) == {'old': moved.old, 'new': moved.new, '?': '?'}[meant]


def test_a_part_of_the_deposit_goes_back_to_somebody_who_stays(stock):
    lease = stock.let()
    assert stock.lease_for('2025-09-10', 'Jonte Brehm', -20000, code='KAUTION', place=stock.flats[0]) == lease


@pytest.mark.parametrize('period, payer, meant', [
    ((None, None), NOBODY, '?'), ((None, None), OLD, 'old'), (('2024-01-01', '2024-12-31'), NOBODY, 'old'), (('2025-01-01', '2025-12-31'), NOBODY, '?'),
    (('2025-01-01', '2025-12-31'), NEW, 'new'), (('2026-01-01', '2026-12-31'), NOBODY, 'new')])
def test_what_a_statement_came_to_is_for_the_time_of_the_statement(moved, period, payer, meant):
    found = moved.lease_for('2026-04-10', payer[0], -4200, payer[2], code='BK_ABRECHNUNG', place=moved.flats[0], PeriodFrom=period[0], PeriodTo=period[1])
    assert found == {'old': moved.old, 'new': moved.new, '?': '?'}[meant]


# ── who paid ─────────────────────────────────────────────────────────────────

def test_the_full_name_says_more_than_the_surname(stock):
    """Two called Kern in two flats. The flat of the one is chosen for a payment of the other."""
    jan, jana = stock.named(stock.let(0, 'Kern'), 'Jan'), stock.named(stock.let(1, 'Kern'), 'Jana')
    assert stock.lease_for('2025-03-03', 'Jan Kern', place=stock.flats[0]) == jan
    assert stock.lease_for('2025-04-03', 'Jana Kern', RENT, OTHER, place=stock.flats[0]) == '?'
    assert stock.lease_for('2025-04-03', 'Jana Kern', RENT, OTHER, place=stock.top) == jana
    assert stock.lease_for('2025-05-03', 'Kern', RENT, UNKNOWN, place=stock.top) == '?'
    assert stock.lease_for('2025-05-03', 'Kern', RENT, UNKNOWN, place=stock.flats[1]) == jana


@pytest.fixture
def raised(stock):
    """Quast paid 600 until the middle of June, Rehbein pays 770 since then."""
    stock.old = stock.named(stock.let(0, 'Quast', '2020-01-01', '2025-06-15', DepositCents=150000))
    stock.new = stock.named(stock.let(0, 'Rehbein', '2025-06-16', cold=67000, DepositCents=201000), 'Mia')
    return stock


@pytest.mark.parametrize('day, cents, purpose, meant', [
    # near the move the amount tells: the whole rent, or that of half a month
    ('2025-06-03', 60000, 'Dauerauftrag', 'old'), ('2025-06-03', 30000, 'Dauerauftrag', 'old'), ('2025-06-17', 77000, 'Dauerauftrag', 'new'),
    ('2025-06-17', 38500, 'Dauerauftrag', 'new'), ('2025-06-03', 77000, 'Dauerauftrag', 'new'), ('2025-06-17', 70000, 'Dauerauftrag', '?'),
    # not yet there, and just their rent
    ('2025-05-06', 77000, 'Dauerauftrag', '?'), ('2025-05-06', 60000, 'Dauerauftrag', 'old'), ('2025-05-06', 20000, 'Dauerauftrag', 'old'),
    # a debt may be that of somebody who has left
    ('2025-09-03', 5000, 'Rate Mietrückstand', '?'), ('2025-09-03', 5000, 'Dauerauftrag', 'new'), ('2027-09-03', 5000, 'Rate Mietrückstand', 'new'),
    ('2025-03-03', 5000, 'Rate Mietrückstand', 'old')])
def test_where_nobody_knows_the_payer_time_and_amount_tell(raised, day, cents, purpose, meant):
    found = raised.lease_for(day, 'Jonte Brehm', cents, STRANGE, purpose, place=raised.flats[0])
    assert found == {'old': raised.old, 'new': raised.new, '?': '?'}[meant]


def test_a_deposit_to_the_cent_is_that_of_who_owes_it(raised):
    assert raised.lease_for('2025-05-06', 'Jonte Brehm', 201000, code='KAUTION', place=raised.flats[0]) == raised.new
    assert raised.lease_for('2025-05-06', 'Karla Stein', 150000, OTHER, code='KAUTION', place=raised.flats[0]) == '?'


def test_who_has_paid_for_somebody_who_left_is_asked_about(raised):
    """It may be the mother of the one with a debt, or an authority that pays for the next one now."""
    assert raised.lease_for('2025-03-03', place=raised.flats[0]) == raised.old
    assert raised.lease_for('2025-09-03', 'Jonte Brehm', 5000, place=raised.flats[0]) == '?'
    assert raised.lease_for('2025-09-03', 'Jonte Brehm', 60000, place=raised.flats[0]) == '?'
    assert raised.lease_for('2025-09-03', 'Jonte Brehm', 77000, place=raised.flats[0]) == raised.new, 'just the rent of who lives there'
    assert raised.lease_for('2025-10-03', 'Jonte Brehm', 5000, place=raised.flats[0]) == raised.new, 'and they have paid for them now'


def test_a_street_and_a_month_are_no_names(stock):
    lease = stock.let(0, 'Holm')
    stock.let(1, 'Tannenhain')
    stock.let(1, 'Mai', '2010-01-01', '2019-12-31')
    assert stock.lease_for('2025-03-03', 'Jonte Brehm', RENT, STRANGE, 'Miete Am Tannenhain 4', place=stock.flats[0]) == lease
    assert stock.lease_for('2025-05-03', 'Jonte Brehm', RENT, STRANGE, 'Miete Mai', place=stock.flats[0]) == lease
    assert stock.lease_for('2025-06-03', 'Tannenhain', RENT, OTHER, place=stock.flats[0]) == '?', 'as the payer it is a name'


def test_what_an_owner_pays_in_is_no_payment_of_theirs(stock):
    """They hand in what the tenant gave them in cash, and share a surname with somebody next door."""
    lease = stock.let()
    stock.let(1, 'Eigner')
    contacts.save(stock.db, None, {'ContactType': 'Person', 'FirstName': 'Max', 'LastName': 'Eigner', 'Country': 'Deutschland', 'IsOwner': 1})
    assert stock.lease_for('2025-03-03', 'Max Eigner', place=stock.flats[0]) == lease


@pytest.mark.parametrize('name, iban', [('Mietenkonto', OWN), ('Max Eigner', STRANGE)])
def test_a_deposit_that_is_put_aside_is_not_given_back(stock, name, iban):
    """From the current account to that for deposits: the tenant gets nothing."""
    stock.let()
    contacts.save(stock.db, None, {'ContactType': 'Person', 'FirstName': 'Max', 'LastName': 'Eigner', 'Country': 'Deutschland', 'IsOwner': 1})
    assert stock.lease_for('2025-03-03', name, -150000, iban, code='KAUTION', place=stock.flats[0]) is None


def test_cash_is_told_by_the_contact(stock):
    lease = stock.let()
    other = stock.let(1, 'Rehbein')
    cash = {'BookingDate': '2025-03-03', 'AmountCents': RENT, 'CostTypeID': stock.cost('MIETE'), 'PropertyID': stock.top}
    with pytest.raises(lease_of.Unclear) as asked:
        banking.save_manual_booking(stock.db, None, cash)
    assert asked.value.field == 'LeaseID' and {one['ID'] for one in asked.value.choice} == {lease, other}
    booked = banking.save_manual_booking(stock.db, None, {**cash, 'ContactID': leases.tenants(stock.db, other)[0]['ID']})
    assert stock.db.val('SELECT LeaseID FROM Bookings WHERE ID = ?', (booked,)) == other


def receipt(stock, day: str, code: str = 'KAUTION', cents: int = 150000) -> int:
    """The receipt for money a tenant handed over, for the first flat."""
    return stock.db.insert('Documents', {
        'DocumentTypes': 'receipt', 'DocumentDate': day, 'FileName': 'quittung.pdf', 'UploadedAt': day, 'Description': 'Quittung', 'AmountCents': cents,
        'CostTypeID': stock.cost(code), 'PropertyID': stock.flats[0]})


def test_a_receipt_for_cash_finds_the_lease_or_says_where_to_choose_it(moved):
    booked = moved.db.get('Bookings', receipts.pay_in_cash(moved.db, receipt(moved, '2025-06-18')))
    assert (booked['LeaseID'], booked['AmountCents']) == (moved.old, -150000), 'the deposit of the one who left goes back'
    with pytest.raises(ValidationError, match='Der Mietvertrag dazu ist nicht klar. Bitte die Barzahlung im Journal buchen'):
        receipts.pay_in_cash(moved.db, receipt(moved, '2025-06-03', 'MIETE', RENT))
    assert moved.db.val('SELECT COUNT(*) FROM Bookings') == 1


def test_a_receipt_put_to_a_payment_finds_the_lease_or_says_where_to_choose_it(moved):
    paid, unclear, paper = moved.paid('2025-03-03'), moved.paid('2025-06-03'), receipt(moved, '2025-03-03', 'MIETE', RENT)
    chosen = receipts.booked_as(moved.db, moved.db.get('Documents', paper))
    with pytest.raises(ValidationError, match='Zur Zahlung vom 03.06.2025 ist der Mietvertrag nicht klar. Bitte hier nur verknüpfen'):
        receipts.attach(moved.db, paper, [paid, unclear], chosen)
    assert moved.db.val('SELECT COUNT(*) FROM Bookings') == moved.db.val('SELECT COUNT(*) FROM DocumentLinks') == 0, 'all of them or none'
    receipts.attach(moved.db, paper, [paid], chosen)
    assert moved.db.val('SELECT LeaseID FROM Bookings WHERE TransactionID = ?', (paid,)) == moved.old


# ── none ─────────────────────────────────────────────────────────────────────

def test_somebody_whose_lease_nobody_enters_any_more_has_none(stock):
    stock.let(start='2024-01-01')
    assert stock.lease_for('2021-03-03', 'Olga Früher', place=stock.flats[0]) is None
    assert stock.lease_for('2021-03-03', 'Olga Früher', place=stock.flats[1]) is None


def test_the_owner_in_their_own_flat_owes_no_rent(stock):
    stock.let(0, 'Eigner', IsOwnUse=1)
    assert stock.lease_for('2025-03-03', place=stock.flats[0]) is None


def test_who_says_there_is_none_is_not_asked_again(moved):
    tx = moved.paid('2025-06-03')
    row = moved.book(tx, place=moved.flats[0], NoLease=1)
    assert (row['LeaseID'], row['NoLease']) == (None, 1)
    kept = {name: row[name] for name in banking.LINE_FIELDS}
    banking.book(moved.db, tx, [{**kept, 'Text': 'Untermieter'}])
    assert moved.db.val('SELECT NoLease FROM Bookings WHERE TransactionID = ?', (tx,)) == 1
    assert moved.book(moved.paid('2025-03-03', cents=-RENT), 'HAUSGELD', moved.flats[0], NoLease=1)['NoLease'] == 0, 'a cost has none anyway'
    assert moved.book(moved.paid('2025-06-03'), place=moved.flats[0], NoLease=1, LeaseID=moved.old)['NoLease'] == 0


TWO = 'Quast, Ida (01.01.2020 – 15.06.2025) und Rehbein, Mia (ab 16.06.2025)'


@pytest.mark.parametrize('place, day, payer, said', [
    ('Tanne-1', '2025-06-03', NOBODY, f'Zu Tanne-1 passen mehrere Mietverträge: {TWO}.'),
    ('Tanne', '2025-06-03', NOBODY, f'Zu Tanne passen mehrere Mietverträge: {TWO.replace(" und", ",")} und Kern, Ole (ab 01.01.2020).'),
    ('Tanne-1', '2025-06-03', BESIDE, 'Die Zahlung kommt von Kern, Ole (Tanne-2), gewählt ist Tanne-1.'),
    ('Tanne-1', '2025-09-03', ('Quast', RENT, STRANGE), 'Der Mietvertrag des Zahlers passt zeitlich nicht: Quast, Ida (01.01.2020 – 15.06.2025).'),
    (None, '2025-06-03', NOBODY, 'Ohne Objekt lässt sich der Mietvertrag nicht bestimmen.')])
def test_the_question_says_what_is_to_be_decided(moved, place, day, payer, said):
    with pytest.raises(lease_of.Unclear) as asked:
        moved.book(moved.paid(day, *payer), place=moved.db.val('SELECT ID FROM Properties WHERE Abbreviation = ?', (place,)))
    assert str(asked.value) == f'{said} Bitte den Mietvertrag wählen oder „ohne Mietvertrag“.'
    assert moved.db.val('SELECT COUNT(*) FROM Bookings') == 0


def test_a_house_is_not_enough_though_only_one_flat_seems_to_be_let(stock):
    stock.let()
    with pytest.raises(lease_of.Unclear, match='^Tanne hat mehrere Einheiten. Bitte den Mietvertrag wählen'):
        stock.book(stock.paid('2025-03-03'), place=stock.top)


def test_an_authority_that_pays_for_one_tenant_after_the_other_is_asked_about(moved):
    """It paid for the old one before. That says nothing about who lives there now."""
    office = 'Jobcenter Beispielstadt', RENT, STRANGE
    assert moved.lease_for('2025-03-03', *office, place=moved.flats[0]) == moved.old
    assert moved.lease_for('2025-09-03', *office, place=moved.flats[0]) == '?'
    assert moved.lease_for('2025-09-03', *office, 'Miete Mia Rehbein', place=moved.flats[0]) == moved.new, 'the purpose names her'
    assert moved.lease_for('2025-10-03', *office, place=moved.flats[0]) == moved.new, 'known for both, and only one of them lives there'


@pytest.mark.parametrize('day, purpose, cents, month', [
    ('2025-03-03', 'Dauerauftrag', RENT, '2025-03-01'), ('2025-03-30', 'Dauerauftrag', RENT, None), ('2025-03-20', 'Miete April', RENT, '2025-04-01'),
    ('2025-03-03', 'Teilzahlung', RENT // 2, '2025-03-01'), ('2025-03-03', 'Mietrückstand Januar', RENT, None),
    ('2025-03-03', 'zwei Mieten', 2 * RENT, None),
    ('2025-03-03', 'Miete Januar und Februar', RENT, None)])
def test_a_rent_gets_its_month_where_that_can_be_told(stock, day, purpose, cents, month):
    stock.let()
    assert stock.book(stock.paid(day, cents=cents, purpose=purpose), place=stock.flats[0])['PeriodFrom'] == month


def test_who_pays_at_the_end_of_the_month_pays_for_the_next(stock):
    """The first one of the statement is for a month of which nobody knows here whether it was paid. After it they follow each other."""
    stock.let(start='2025-01-01')
    days = ('2024-12-30', '2025-01-30', '2025-02-27', '2025-03-30')
    assert [stock.book(stock.paid(day), place=stock.flats[0])['PeriodFrom'] for day in days] == [f'2025-{month:02d}-01' for month in (1, 2, 3, 4)]
    assert stock.book(stock.paid('2025-04-10', cents=-RENT), place=stock.flats[0])['PeriodFrom'] is None, 'money back is for no month'


def test_a_lease_that_is_chosen_gets_the_month_as_well(moved):
    """Asked for the lease, the user chooses it and thinks no more of the month. If that is certain and the sum is just the rent, it is entered."""
    asked = moved.paid('2025-07-10')
    assert moved.book(asked, place=moved.flats[0], LeaseID=moved.new)['PeriodFrom'] == '2025-07-01'
    assert moved.book(moved.paid('2025-08-10', 'Karla Stein', 5000, UNKNOWN), LeaseID=moved.new)['PeriodFrom'] is None, 'a part of something'
    assert moved.book(moved.paid('2025-07-30', 'Karla Stein', RENT, UNKNOWN), LeaseID=moved.beside)['PeriodFrom'] is None, 'July or August'
    tx = moved.paid('2025-08-04', cents=2 * RENT)
    banking.book(moved.db, tx, [{'AmountCents': RENT, 'CostTypeID': moved.cost('MIETE'), 'LeaseID': moved.new} for _ in range(2)])
    assert {row['PeriodFrom'] for row in banking.bookings_of(moved.db, tx)} == {None}, 'in several lines the user says it'


def test_a_rent_without_a_month_is_nothing_else_than_a_rent(stock):
    """The next one was called doubtful for it: the same sum had been more than just the rent."""
    lease = stock.named(stock.let(), iban=KNOWN)
    stock.before('2025-02-27', *OLD)
    stock.db.execute('UPDATE Bookings SET LeaseID = ?', (lease,))
    way = suggest.suggest(stock.db, stock.db.get('BankTransactions', stock.paid('2025-04-03', *OLD, 'Miete April')))[0]
    assert (way.lines[0]['PeriodFrom'], [reason for reason in way.reasons if 'mehr als nur die Miete' in reason]) == ('2025-04-01', [])


def test_a_month_that_is_typed_stays(stock):
    stock.let()
    row = stock.book(stock.paid('2025-03-03'), place=stock.flats[0], PeriodFrom='2025-02-01', PeriodTo='2025-02-28')
    assert (row['PeriodFrom'], row['PeriodTo']) == ('2025-02-01', '2025-02-28')


# ── what is proposed ─────────────────────────────────────────────────────────

@pytest.mark.parametrize('name', ['Ida Quast', 'Quast', 'Jonte Brehm', 'Jobcenter Beispielstadt'])
@pytest.mark.parametrize('purpose', ['Miete {month:02d}/2025', 'Dauerauftrag'])
def test_one_rent_without_a_lease_does_not_take_the_year_along(stock, name, purpose):
    """Booked to the flat by hand once, before this version. The rule learned from it was safe, and one click booked the rest the same way:
    9000 euros that were missing in the account of the tenant."""
    lease = stock.named(stock.let())
    stock.let(1, 'Rehbein')
    stock.before('2025-01-03', name, RENT, STRANGE, purpose.format(month=1))
    others = [stock.paid(f'2025-{month:02d}-03', name, RENT, STRANGE, purpose.format(month=month)) for month in range(2, 13)]
    assert stock.offers(others[0])[0][:2] == ('Miete', lease)
    suggest.book_safe(stock.db, others)
    assert stock.db.val("SELECT COUNT(*) FROM Bookings WHERE LeaseID IS NULL AND BookingDate > '2025-02-01'") == 0
    left = stock.db.get('BankTransactions', others[0])
    if left['Status'] == 'open':                # one look, and the rest is known
        banking.book(stock.db, others[0], suggest.suggest(stock.db, left)[0].lines)
        assert suggest.book_safe(stock.db, others)['Booked'] == 10
    assert stock.owes(lease) == RENT and stock.db.val('SELECT COUNT(*) FROM Bookings WHERE LeaseID = ? AND PeriodFrom IS NOT NULL', (lease,)) == 11


def test_a_word_alone_brings_the_lease_and_the_month_but_no_certainty(stock):
    lease = stock.let()
    way = suggest.suggest(stock.db, stock.db.get('BankTransactions', stock.paid('2025-02-27', purpose='Miete März Tanne-1')))[0]
    assert (way.lines[0]['LeaseID'], way.lines[0]['PeriodFrom'], way.lines[0]['PeriodTo'], way.safe) == (lease, '2025-03-01', '2025-03-31', False)
    assert way.title == 'Miete: Tanne-1 – Quast' and 'einziger Mietvertrag in dieser Zeit' in way.reasons


@pytest.mark.parametrize('day', ['2025-03-03', '2025-03-30'])
def test_the_word_rent_adds_nothing_to_the_proposal_of_the_lease(stock, day):
    """One card for the rent of Quast, and not a second one for a rent of theirs without a month."""
    lease = stock.named(stock.let(), iban=KNOWN)
    stock.before('2025-01-03', 'Ida Quast', RENT, KNOWN)
    offered = [offer[:2] for offer in stock.offers(stock.paid(day, 'Ida Quast', RENT, KNOWN, 'Miete Tanne-1'))]
    assert offered.count(('Miete', lease)) == 1


def test_where_several_can_be_meant_the_proposal_asks(moved):
    moved.before('2025-05-03', 'Jonte Brehm', RENT, STRANGE)
    way = suggest.suggest(moved.db, moved.db.get('BankTransactions', moved.paid('2025-06-03')))[0]
    assert way.lines[0]['LeaseID'] is None and way.details['Unclear'] and not way.safe
    assert 'mehrere Mietverträge sind möglich' in way.reasons


def test_the_rents_of_somebody_without_a_lease_go_on_by_themselves(stock):
    stock.let(start='2024-01-01')
    stock.before('2021-01-03', 'Olga Früher', RENT, OTHER)
    assert stock.offers(stock.paid('2021-02-03', 'Olga Früher', RENT, OTHER))[0] == ('Miete', None, True)


# ── several at once ──────────────────────────────────────────────────────────

def strangers(moved, book, months) -> list:
    """One payment each from accounts nobody knows."""
    return [book(f'2025-{month:02d}-03', f'Jonte Brehm {month}', RENT, make_iban('DE', f'5001051700047113{month:02d}')) for month in months]


def test_several_rents_in_one_go_find_their_leases(moved):
    paid = strangers(moved, moved.paid, (2, 3, 6, 9))
    done = bulk.book(moved.db, paid, moved.cost('MIETE'), moved.flats[0])
    assert done.count == 3 and dict(done.left) == {bulk.UNCLEAR: 1} and done.rest == [paid[2]]
    assert dict(done.leases) == {'Tanne-1 – Quast, Ida': 2, 'Tanne-1 – Rehbein, Mia': 1}
    assert [row['LeaseID'] for row in moved.db.q('SELECT LeaseID FROM Bookings ORDER BY BookingDate')] == [moved.old, moved.old, moved.new]


def test_rents_booked_before_get_their_lease_by_booking_them_the_same_way_again(moved):
    paid = strangers(moved, moved.before, (2, 3, 6))
    done = bulk.change(moved.db, paid, moved.cost('MIETE'))
    assert done.count == 2 and dict(done.left) == {bulk.UNCLEAR: 1} and dict(done.leases) == {'Tanne-1 – Quast, Ida': 2}
    assert dict(bulk.change(moved.db, paid[:2], moved.cost('MIETE')).left) == {bulk.LEASE: 2}


def test_another_flat_means_another_lease(moved):
    """What was said about a booking without a lease was said for its flat and its kind."""
    tx = moved.paid('2025-06-03')
    moved.book(tx, place=moved.flats[0], NoLease=1)
    assert dict(bulk.change(moved.db, [tx], moved.cost('MIETE')).left) == {bulk.SAME: 1}
    assert bulk.change(moved.db, [tx], None, moved.flats[1]).count == 1
    assert tuple(moved.db.one('SELECT LeaseID, NoLease FROM Bookings')) == (moved.beside, 0)


# ── what was booked before ───────────────────────────────────────────────────

def test_what_was_booked_without_a_lease_is_found_and_put_to_it(moved):
    paid = [moved.before(f'2025-{month:02d}-03', 'Jonte Brehm', RENT, STRANGE, f'Miete {month}') for month in range(1, 6)]
    deposit = moved.before('2025-09-10', 'Ida Quast', -150000, KNOWN, code='KAUTION')
    unclear, theirs = moved.before('2025-06-03', 'Karla Stein', RENT, UNKNOWN), moved.paid('2025-06-04', *NEW)
    moved.book(theirs, place=moved.flats[0], NoLease=1)
    found = lease_of.loose(moved.db, moved.flats)
    assert {lease: tuple([row['TransactionID'] for row in rows] for rows in those) for lease, those in found.items()} == {
        moved.old: ([*paid, deposit], [unclear]), moved.new: ([], [unclear])}, 'and the one that may be for both is named at both'
    assert moved.owes(moved.old) == 5 * RENT + RENT // 2
    assert bulk.to_lease(moved.db, moved.old) == 6
    assert moved.owes(moved.old) == RENT // 2 and not any(those.meant for those in lease_of.loose(moved.db, moved.flats).values())
    assert {moved.db.val('SELECT LeaseID FROM Bookings WHERE TransactionID = ?', (tx,)) for tx in [*paid, deposit]} == {moved.old}
    assert [row['Text'] for row in moved.db.q('SELECT Text FROM Bookings WHERE LeaseID = ? AND AmountCents > 0 ORDER BY BookingDate', (moved.old,))] == [
        f'Miete {month}' for month in range(1, 6)], 'nothing else about them has changed'
    assert moved.db.val('SELECT LeaseID FROM Bookings WHERE TransactionID = ?', (unclear,)) is None


def test_the_rule_that_knew_no_lease_goes_with_the_last_of_them(stock):
    lease = stock.let()
    stock.let(1, 'Rehbein')
    for month in (1, 2, 3):
        stock.before(f'2025-{month:02d}-03')
    bulk.to_lease(stock.db, lease)
    assert [tuple(row) for row in stock.db.q('SELECT LeaseID, MatchIBAN FROM BookingRules')] == [(lease, STRANGE)]
    assert stock.offers(stock.paid('2025-04-03'))[0] == ('Miete', lease, True)


def test_a_payment_in_parts_and_cash_find_it_as_well(stock):
    lease = stock.let()
    tx = stock.before('2025-01-03', 'Jonte Brehm', RENT + 5000)
    stock.db.execute('UPDATE Bookings SET AmountCents = ? WHERE TransactionID = ?', (RENT, tx))
    for transaction, cents, code in ((tx, 5000, 'SONSTIGE_EINNAHME'), (None, 700, 'MIETE_SONSTIGE')):
        stock.db.insert('Bookings', {'TransactionID': transaction, 'BookingDate': '2025-01-03', 'AmountCents': cents, 'CostTypeID': stock.cost(code),
                                     'PropertyID': stock.flats[0]})
    assert bulk.to_lease(stock.db, lease) == 2
    assert [tuple(row) for row in stock.db.q('SELECT AmountCents, LeaseID FROM Bookings ORDER BY AmountCents')] == [
        (700, lease), (5000, None), (RENT, lease)]


def test_a_statement_says_that_rents_are_missing(stock):
    lease = stock.let()
    stock.costs(5000)
    for month in range(1, 13):
        stock.before(f'2025-{month:02d}-03')
    stock.before('2026-01-03')
    stock.settle()
    assert [row['lease']['ID'] for row in settlement.loose_payments(stock.db, stock.computed())] == [lease]
    bulk.to_lease(stock.db, lease)
    assert settlement.loose_payments(stock.db, stock.computed()) == []


def test_a_statement_says_so_of_both_where_it_is_not_clear_whose_rent_it_is(moved):
    moved.costs(5000)
    moved.settle()
    assert settlement.loose_payments(moved.db, moved.computed()) == []
    moved.before('2025-06-03', 'Karla Stein', RENT, UNKNOWN)
    moved.before('2024-06-03', 'Karla Stein', RENT, UNKNOWN)
    assert [row['lease']['ID'] for row in settlement.loose_payments(moved.db, moved.computed())] == [moved.old, moved.new]
    moved.db.execute("UPDATE Settlements SET AdvanceMode = 'agreed'")
    assert settlement.loose_payments(moved.db, moved.computed()) == [], 'then it does not matter what was paid'


# ── a cost that was put to a lease ───────────────────────────────────────────

def test_who_is_paid_for_a_cost_is_no_tenant(stock):
    """The internet of a flat, booked with its lease. The provider was taken for the tenant, and the next bill for money back to them."""
    lease = stock.let()
    stock.let(1, 'Rehbein')
    row = stock.book(stock.paid('2025-01-05', 'Nordlicht Netze GmbH', -3990, OTHER, 'Kundennr. 4711'), 'SONSTIGE_AUSGABE', LeaseID=lease)
    assert (row['LeaseID'], row['PropertyID']) == (lease, stock.flats[0])
    assert stock.offers(stock.paid('2025-02-05', 'Nordlicht Netze GmbH', -3990, OTHER, 'Kundennr. 4711'))[0] == ('Sonstige Ausgabe', None, True)
    assert contacts.by_iban(stock.db, OTHER) is None


def test_a_rule_that_took_a_provider_for_a_tenant_counts_no_more(stock):
    lease = stock.let()
    stock.db.insert('BookingRules', {'Name': 'Nordlicht Netze GmbH', 'MatchIBAN': OTHER, 'Direction': 'out', 'LeaseID': lease, 'IsLearned': 1,
                                     'HitCount': 3, 'CostTypeID': stock.cost('SONSTIGE_AUSGABE'), 'PropertyID': stock.flats[0], 'IsActive': 1})
    assert stock.offers(stock.paid('2025-02-05', 'Nordlicht Netze GmbH', -3990, OTHER, 'Kundennr. 4711')) == []
    assert stock.lease_for('2025-03-03', 'Nordlicht Netze GmbH', RENT, OTHER, place=stock.top) == '?', 'they are no tenant'


# ── made-up houses ───────────────────────────────────────────────────────────

@pytest.mark.parametrize('seed', [11, 15, 18, 33, 35, 43, 80])
def test_no_payment_goes_to_the_wrong_lease_unseen(seed):
    """Those of ``tests/random_leases.py`` that notice it when a part of the reasoning is missing. After a change run more of them, with new
    numbers."""
    count, wrong, _ = random_leases.run(seed)
    assert not wrong, '\n'.join(wrong)
    asked, right = (sum(number for (how, _), number in count.items() if how == name) for name in ('asked', 'right'))
    assert asked < 0.2 * right, 'and most of them need no question'


# ── a stock of the version before ────────────────────────────────────────────

def test_a_stock_of_the_version_before_keeps_its_bookings(tmp_path):
    con = sqlite3.connect(tmp_path / 'old.db')
    con.executescript(schema_without_no_lease())
    con.execute("INSERT INTO CostTypes (ID, Code, Name, Kind) VALUES (1, 'MIETE', 'Miete', 'income')")
    con.execute("INSERT INTO Bookings (ID, BookingDate, AmountCents, CostTypeID, Text, CreatedAt) "
                "VALUES (5, '2025-01-03', 60000, 1, 'Januar', '2025-01-03')")
    con.execute('PRAGMA user_version = 8')
    con.commit()
    con.close()
    database = Database(tmp_path / 'old.db')
    try:
        assert database.val('PRAGMA user_version') == SCHEMA_VERSION
        assert tuple(database.one('SELECT ID, AmountCents, LeaseID, NoLease, Text FROM Bookings')) == (5, 60000, None, 0, 'Januar')
        assert database.q('PRAGMA foreign_key_check') == []
    finally:
        database.close()


def test_the_question_is_a_message_for_the_user():
    assert issubclass(lease_of.Unclear, ValidationError)
