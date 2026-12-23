# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Payments of tenants who move, pay their deposit in instalments and an old debt bit by bit: see ``moving_house``."""
import pytest

from tests.moving_house import (LOOK_AT, MONA, NEW_RENT, OFFICE, OLD_RENT, OTHER, PAID_OFF, PAYMENTS, TAREK, book_up_to, build, let, pay,
                                pay_all, said)
from uimmo import banking, contacts, leases, properties, suggest, tenancies
from uimmo.util import make_iban


@pytest.fixture
def house(db):
    return db, build(db)


# ── one payment after the other ──────────────────────────────────────────────

def test_every_payment_is_split_the_way_it_is_meant(house):
    """The whole story. What is marked safe must be right, and only what is new needs a look."""
    db, _ = house
    for place, payment in enumerate(PAYMENTS):
        best = suggest.suggest(db, pay(house, *payment[:5]))[0]
        assert said(house, best) == payment[5], (payment[0], best.title, best.reasons)
        assert best.safe == (place not in LOOK_AT), (payment[0], best.score, best.reasons)
        banking.book(db, db.val('SELECT MAX(ID) FROM BankTransactions'), best.lines, source='suggestion')
    account = {row['Month'][:7]: row['DiffCents'] for key in ('old', 'new') for year in (2025, 2026)
               for row in leases.account(db, leases.get(db, house[1][key]), year)}
    assert account['2025-06'] == -OLD_RENT + 4 * PAID_OFF
    assert {month: cents for month, cents in account.items() if cents and month != '2025-06'} \
        == {'2025-02': -1429, '2025-07': 1742, **{month: -NEW_RENT for month in account if month > '2026-01'}}


def test_each_says_why(house):
    db, _ = house
    wanted = {2: 'von der Kaution sind noch 1.200,00 € nicht gebucht', 4: 'wie am 28.03.2025',
              7: 'damit ist die Kaution vollständig', 8: '06/2025', 11: 'Die Kaution ist schon vollständig gebucht'}
    for place, payment in enumerate(PAYMENTS):
        best = suggest.suggest(db, pay(house, *payment[:5]))[0]
        if place in wanted:
            assert any(wanted[place] in reason for reason in best.reasons), (payment[0], best.reasons)
        banking.book(db, db.val('SELECT MAX(ID) FROM BankTransactions'), best.lines, source='suggestion')


def test_after_the_move_the_flat_left_behind_is_not_offered(house):
    """Both leases know the payer and the account; only one of them is running."""
    book_up_to(house, 7)
    db, ids = house
    found = suggest.suggest(db, pay(house, '2025-09-30', NEW_RENT, 'Mona Winter', MONA, 'Miete'))
    assert {line['LeaseID'] for s in found for line in s.lines if s.kind == 'lease'} == {ids['new']}
    assert found[0].safe and said(house, found[0]) == [('MIETE', 'new', '2025-10', NEW_RENT)]


def test_a_rent_paid_late_goes_to_the_flat_of_its_month(house):
    book_up_to(house, 7)
    best = suggest.suggest(house[0], pay(house, '2025-09-03', OLD_RENT, 'Mona Winter', MONA, 'Miete Juni 2025'))[0]
    assert said(house, best) == [('MIETE', 'old', '2025-06', OLD_RENT)] and best.safe


@pytest.mark.parametrize('cents, lines, safe', [
    (62258, [('MIETE', 'old', '2025-07', 26839), ('MIETE', 'new', '2025-07', 35419)], True),      # by days, to the cent
    (OLD_RENT, [('MIETE', 'old', '2025-07', 26839), ('MIETE', 'new', '2025-07', 37161)], False),  # the old rent for the whole month
    (NEW_RENT, [('MIETE', 'old', '2025-07', 26839), ('MIETE', 'new', '2025-07', 34161)], False),
    (26839, [('MIETE', 'old', '2025-07', 26839)], True), (35419, [('MIETE', 'new', '2025-07', 35419)], True)])
def test_the_month_of_the_move_is_shared_by_two_flats(house, cents, lines, safe):
    book_up_to(house, 5)
    best = suggest.suggest(house[0], pay(house, '2025-07-02', cents, 'Mona Sommerfeld', MONA, 'Miete Juli'))[0]
    assert (said(house, best), best.safe) == (lines, safe), best.reasons


# ── the deposit ──────────────────────────────────────────────────────────────

def test_the_deposit_moves_along(house):
    """What was paid for flat 2 counts for flat 3; nobody has to book it over."""
    db, ids = house
    book_up_to(house, 7)
    ledger = tenancies.Ledger(db)
    assert ledger.chain(ids['new']) == ledger.chain(ids['old']) == [ids['old'], ids['new']]
    assert ledger.chain(ids['couple']) == [ids['couple']]
    assert ledger.deposit(ids['new']) == {'Agreed': 125000, 'Before': 85000, 'Paid': 30000, 'Back': 0, 'Open': 10000, 'Over': 0}
    assert ledger.deposit(ids['old']) == {'Agreed': 160000, 'Before': 0, 'Paid': 85000, 'Back': 0, 'Open': 0, 'Over': 0}
    book_up_to(house, 1, PAYMENTS[7:8])
    assert tenancies.Ledger(db).deposit(ids['new'])['Open'] == 0


def test_a_deposit_paid_back_and_paid_anew_is_right_as_well(house, cost):
    db, ids = house
    book_up_to(house, 5)
    for day, cents, lease in (('2025-07-20', -85000, 'old'), ('2025-07-21', 125000, 'new')):
        banking.save_manual_booking(db, None, {'BookingDate': day, 'AmountCents': cents, 'CostTypeID': cost('KAUTION'),
                                               'LeaseID': ids[lease]})
    assert tenancies.Ledger(db).deposit(ids['new']) \
        == {'Agreed': 125000, 'Before': 0, 'Paid': 125000, 'Back': 0, 'Open': 0, 'Over': 0}


def test_a_deposit_given_back_at_the_end_is_not_open_again(house, cost):
    """They have left for good. What went back is not asked for once more, and no later payment is taken for it."""
    db, ids = house
    book_up_to(house, len(PAYMENTS))
    db.update('Leases', ids['new'], {'EndDate': '2026-04-30'})
    back = pay(house, '2026-06-10', -110000, 'Mona Winter', MONA, 'Kaution zurueck abzgl. Schaden')
    banking.book(db, back['ID'], [{'AmountCents': -110000, 'CostTypeID': cost('KAUTION'), 'LeaseID': ids['new']}])
    ledger = tenancies.Ledger(db)
    assert ledger.deposit(ids['new']) == {'Agreed': 125000, 'Before': 85000, 'Paid': 40000, 'Back': 110000, 'Open': 0, 'Over': 0}
    assert ledger.open_deposit(ids['new']) == 0


def test_a_deposit_of_the_old_flat_that_is_higher_leaves_something_over(house):
    db, ids = house
    pay(house, '2025-02-11', 160000, 'Tarek Winter', TAREK, 'Kaution Winter')
    best = suggest.suggest(db, dict(db.one('SELECT * FROM BankTransactions')))[0]
    assert best.safe and said(house, best) == [('KAUTION', 'old', None, 160000)]
    banking.book(db, db.val('SELECT MAX(ID) FROM BankTransactions'), best.lines)
    assert tenancies.Ledger(db).deposit(ids['new']) \
        == {'Agreed': 125000, 'Before': 160000, 'Paid': 0, 'Back': 0, 'Open': 0, 'Over': 35000}


@pytest.mark.parametrize('purpose', ['Mietee + Kaution', 'Kaution und mehr', 'Kaution Winter'])
def test_more_than_a_rent_with_nothing_but_the_deposit_named_is_no_safe_deposit(house, purpose):
    """790 is the rent and an instalment. The word before "Kaution" may be one nobody knows."""
    book_up_to(house, 2)
    contacts.add_iban(house[0], house[1]['mona'], MONA)
    found = suggest.suggest(house[0], pay(house, '2025-02-27', 79000, 'Mona Sommerfeld', MONA, purpose))
    assert not found[0].safe
    assert [('MIETE', 'old', '2025-03', OLD_RENT), ('KAUTION', 'old', None, 15000)] in [said(house, s) for s in found]


def test_an_instalment_seen_before_is_found_whatever_the_words_are(house):
    book_up_to(house, 3)
    best = suggest.suggest(house[0], pay(house, '2025-03-28', 79000, 'Mona Sommerfeld', MONA, 'Kaution'))[0]
    assert said(house, best) == PAYMENTS[3][5] and best.safe


# ── a debt paid off bit by bit ───────────────────────────────────────────────

def test_the_debt_goes_to_the_oldest_month_that_lacks_as_much(house):
    """February lacks 14,29: forty euros are not for that."""
    db, ids = house
    book_up_to(house, 8)
    missing = tenancies.Ledger(db).missing(ids['new'], '2025-10-01')
    assert missing == [(ids['old'], '2025-02-01', 1429), (ids['old'], '2025-06-01', OLD_RENT)]


def test_a_debt_nobody_knows_of_is_no_safe_booking(house):
    """Every month is paid. The tenants speak of a debt all the same: it may be older than the stock."""
    db, ids = house
    june = ('2025-05-28', 79000, 'Mona Sommerfeld', MONA, 'Miete + Kaution', [('MIETE', 'old', '2025-06', OLD_RENT), ('KAUTION', 'old', None, 15000)])
    book_up_to(house, 9, PAYMENTS[:5] + [june] + PAYMENTS[5:8])
    best = suggest.suggest(db, pay(house, *PAYMENTS[8][:5]))[0]
    assert said(house, best) == [('MIETE', 'new', '2025-10', NEW_RENT), ('MIETE', 'new', None, PAID_OFF)] and not best.safe
    assert any('kein Monat' in reason for reason in best.reasons), best.reasons


@pytest.mark.parametrize('purpose, cents, lines, safe', [
    ('Mietnachzahlung Winter 40 Euro', PAID_OFF, [('MIETE', 'old', '2025-06', PAID_OFF)], False),
    ('Mietrueckstand Juni', OLD_RENT, [('MIETE', 'old', '2025-06', OLD_RENT)], True),
    ('Rueckstand', OLD_RENT, [('MIETE', 'old', '2025-06', OLD_RENT)], True)])
def test_a_debt_paid_on_its_own(house, purpose, cents, lines, safe):
    book_up_to(house, 8)
    best = suggest.suggest(house[0], pay(house, '2025-09-15', cents, 'Mona Winter', MONA, purpose))[0]
    assert (said(house, best), best.safe) == (lines, safe), best.reasons


def test_the_rest_of_an_earlier_month_is_seen_without_a_word(house):
    """100 short in April, 100 more in May: that is the missing part and not a deposit."""
    db, ids = house
    db.update('Leases', ids['couple'], {'DepositCents': 100000})
    for day, cents in (('2025-03-03', 58000), ('2025-04-03', 48000)):
        tx = pay(house, day, cents, 'Ruth Albers', OTHER, 'Miete')
        banking.book(db, tx['ID'], suggest.suggest(db, tx)[0].lines)
    best = suggest.suggest(db, pay(house, '2025-05-03', 68000, 'Ruth Albers', OTHER, 'Miete'))[0]
    assert said(house, best) == [('MIETE', 'couple', '2025-05', 58000), ('MIETE', 'couple', '2025-04', 10000)] and not best.safe


@pytest.mark.parametrize('purpose', ['Nachzahlung Nebenkosten 2024', 'Abrechnung 2024', 'Betriebskostenabrechnung Nachzahlung'])
def test_the_result_of_a_statement_is_no_debt(house, cost, purpose):
    best = suggest.suggest(house[0], pay(house, '2025-05-20', 12345, 'Ruth Albers', OTHER, purpose))[0]
    assert [line['CostTypeID'] for line in best.lines] == [cost('BK_ABRECHNUNG')], best.title


def test_a_rent_and_the_result_of_a_statement_in_one(house):
    found = suggest.suggest(house[0], pay(house, '2025-05-02', 70345, 'Ruth Albers', OTHER, 'Miete + Nachzahlung Nebenkosten 2024'))
    assert said(house, found[0]) == [('MIETE', 'couple', '2025-05', 58000), ('BK_ABRECHNUNG', 'couple', None, 12345)]
    assert not found[0].safe


# ── who pays ─────────────────────────────────────────────────────────────────

def test_one_of_two_tenants_with_different_names_is_enough(house):
    db, ids = house
    best = suggest.suggest(db, pay(house, '2025-05-02', 58000, 'Piet Dorn', make_iban('DE', '555555550000000009'), 'Miete'))[0]
    assert best.safe and best.lines[0]['LeaseID'] == ids['couple'] and 'Name des Mieters' in best.reasons


def test_a_former_name_is_a_search_word_of_the_contact(house):
    db, ids = house
    contacts.save(db, ids['mona'], {'LastName': 'Winter', 'MatchText': 'Sommerfeld'})
    best = suggest.suggest(db, pay(house, '2025-03-03', OLD_RENT, 'Mona Sommerfeld', MONA, 'Miete Maerz'))[0]
    assert best.safe and best.lines[0]['LeaseID'] == ids['old'] and 'Name des Mieters' in best.reasons


def test_the_account_is_remembered_for_the_tenant_whose_name_fits_best(house):
    """Mona is not the first tenant of the lease, and the account is still in the former name."""
    book_up_to(house, 3)
    db, ids = house
    assert contacts.ibans(db, ids['mona']) == [MONA] and contacts.ibans(db, ids['tarek']) == [TAREK]


def test_a_learned_account_moves_along(house):
    """An authority pays; it has no name in common with the tenants, so its account becomes a rule of the lease."""
    db, ids = house
    for day, cents, month in (('2025-05-02', OLD_RENT, '2025-05'), ('2025-08-02', NEW_RENT, '2025-08')):
        tx = pay(house, day, cents, 'Amt fuer Soziales', OFFICE, 'KdNr 4711 Winter')
        best = suggest.suggest(db, tx)[0]
        assert best.lines[0]['LeaseID'] == ids['old' if month < '2025-07' else 'new'] and best.lines[0]['PeriodFrom'] == f'{month}-01'
        banking.book(db, tx['ID'], best.lines)
    assert suggest.suggest(db, pay(house, '2025-09-02', NEW_RENT, 'Amt fuer Soziales', OFFICE, 'KdNr 4711 Winter'))[0].safe


def test_an_authority_that_pays_for_two_tenants_is_told_apart_by_the_name(house):
    """Both rents are the same. After the first booking the account stood for the first tenant alone, whoever was named."""
    db, ids = house
    leases.save_term(db, ids['couple'], None, {'ValidFrom': '2025-02-01', 'ColdRentCents': OLD_RENT, 'Persons': 2})
    tx = pay(house, '2025-04-02', OLD_RENT, 'Amt fuer Soziales', OFFICE, 'KdNr 4711 Winter, Mona')
    banking.book(db, tx['ID'], suggest.suggest(db, tx)[0].lines)
    for day, purpose, key in (('2025-04-03', 'KdNr 8822 Dorn, Piet', 'couple'), ('2025-05-02', 'KdNr 4711 Winter, Mona', 'old')):
        tx = pay(house, day, OLD_RENT, 'Amt fuer Soziales', OFFICE, purpose)
        found = suggest.suggest(db, tx)
        assert found[0].lines[0]['LeaseID'] == ids[key], (purpose, found[0].title)
        assert all(not s.safe for s in found if s.kind == 'lease' and s.lines[0]['LeaseID'] != ids[key])
        banking.book(db, tx['ID'], found[0].lines)
    best = suggest.suggest(db, pay(house, '2025-06-02', OLD_RENT, 'Amt fuer Soziales', OFFICE, 'KdNr 8822 Dorn, Piet'))[0]
    assert best.lines[0]['LeaseID'] == ids['couple'] and best.safe


def test_a_payment_put_to_the_contract_belongs_to_its_lease(house):
    """The user has said where it belongs; the name of a stranger does not change that."""
    from uimmo import files
    db, ids = house
    paper, _ = files.store(db, 'Documents', 'Vertrag.pdf', b'%PDF-1.4 contract', links=[('Lease', ids['couple'])],
                           values={'DocumentTypes': 'lease', 'Status': 'confirmed'}, today='2025-01-01')
    tx = pay(house, '2025-05-02', 58000, 'Otto Fremd', OFFICE, 'wie besprochen')
    assert not any(s.kind == 'lease' for s in suggest.suggest(db, tx))
    files.add_link(db, 'Documents', paper, 'Transaction', tx['ID'], rename=False)
    best = suggest.suggest(db, tx)[0]
    assert best.lines[0]['LeaseID'] == ids['couple'] and any('verknüpft' in reason for reason in best.reasons)


# ── the same month twice ─────────────────────────────────────────────────────

def test_a_second_payment_in_a_month_that_is_paid_is_for_the_next(house):
    """Paid on the 3rd and on the 24th: the second one was taken for March again, and marked safe."""
    db, _ = house
    for day in ('2025-03-03', '2025-03-24'):
        tx = pay(house, day, 58000, 'Ruth Albers', OTHER, 'Miete')
        best = suggest.suggest(db, tx)[0]
        banking.book(db, tx['ID'], best.lines)
    assert said(house, best) == [('MIETE', 'couple', '2025-04', 58000)] and not best.safe
    assert any('03/2025' in reason and 'schon' in reason for reason in best.reasons), best.reasons


def test_a_month_named_a_second_time_is_looked_at(house):
    db, _ = house
    for day in ('2025-03-03', '2025-03-24'):
        best = suggest.suggest(db, pay(house, day, 58000, 'Ruth Albers', OTHER, 'Miete Maerz 2025'))[0]
        assert said(house, best) == [('MIETE', 'couple', '2025-03', 58000)] and best.safe == (day == '2025-03-03')
        banking.book(db, db.val('SELECT MAX(ID) FROM BankTransactions'), best.lines)


def test_a_rent_in_two_parts_adds_up(house):
    db, _ = house
    for day, cents, safe in (('2025-03-03', 30000, False), ('2025-03-17', 28000, True)):
        best = suggest.suggest(db, pay(house, day, cents, 'Ruth Albers', OTHER, 'Miete Maerz'))[0]
        assert said(house, best) == [('MIETE', 'couple', '2025-03', cents)] and best.safe == safe, best.reasons
        banking.book(db, db.val('SELECT MAX(ID) FROM BankTransactions'), best.lines)


# ── a lease with the wrong year ──────────────────────────────────────────────

def test_with_the_wrong_year_nothing_is_safe_but_the_right_flat_comes_first(house):
    db, ids = house
    db.update('Leases', ids['new'], {'StartDate': '2024-07-14'})
    db.execute("UPDATE LeaseTerms SET ValidFrom = '2024-07-14' WHERE LeaseID = ?", (ids['new'],))
    for place, payment in enumerate(PAYMENTS[:5]):
        tx = pay(house, *payment[:5])
        best = suggest.suggest(db, tx)[0]
        assert said(house, best) == payment[5], (payment[0], best.title, best.reasons)
        assert not best.safe or place >= 3, (payment[0], best.reasons)              # the same sum was booked to this flat before
        banking.book(db, tx['ID'], best.lines)


def test_the_first_rent_follows_the_start_of_its_lease(house):
    db, ids = house
    lease = leases.get(db, ids['new'])
    leases.save(db, ids['new'], {**{name: lease[name] for name in ('PropertyID', 'EndDate', 'DepositCents')}, 'StartDate': '2025-07-20'},
                [ids['tarek'], ids['mona']])
    assert [term['ValidFrom'] for term in leases.terms(db, ids['new'])] == ['2025-07-20']


# ── the day of the move ──────────────────────────────────────────────────────

def test_the_day_of_the_move_counts_once(house):
    """The old lease ends on the day the new one starts. Nobody owes two rents for that day: it belongs to the new flat."""
    db, ids = house
    old, new = (leases.get(db, ids[flat]) for flat in ('old', 'new'))
    due = [sum(leases.due_in_month(db, lease, '2025-07-01').values()) for lease in (old, new)]
    assert due == [26839, 35419]                                                    # 13 and 18 of 31 days
    db.update('Leases', ids['new'], {'StartDate': '2025-07-15'})
    assert sum(leases.due_in_month(db, old, '2025-07-01').values()) == 28903, 'then the old flat has the fourteenth'


@pytest.mark.parametrize('kind', ['Garage', 'ParkingSpace', 'Commercial'])
def test_a_garage_from_the_last_day_on_takes_nothing_from_the_flat(house, kind):
    db, ids = house
    db.update('Leases', ids['new'], {'StartDate': '2025-08-01'})
    garage = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': kind, 'ParentID': ids['house'],
                                        'Abbreviation': 'Ufer9-G1', 'Share': 10, 'IsActive': 1})
    let(db, garage, [ids['mona']], '2025-07-14', None, 5000)
    assert sum(leases.due_in_month(db, leases.get(db, ids['old']), '2025-07-01').values()) == 28903


def test_somebody_else_who_moves_in_somewhere_that_day_changes_nothing(house):
    db, ids = house
    db.execute('DELETE FROM LeaseTenants WHERE LeaseID = ?', (ids['new'],))
    db.insert('LeaseTenants', {'LeaseID': ids['new'], 'ContactID': ids['ruth'], 'IsPrimary': 1})
    assert sum(leases.due_in_month(db, leases.get(db, ids['old']), '2025-07-01').values()) == 28903


# ── who follows whom ─────────────────────────────────────────────────────────

def test_flatmates_who_part_have_no_next_lease_in_common(house):
    db, ids = house
    db.update('Leases', ids['new'], {'EndDate': '2025-12-31'})
    for number, tenant in ((4, 'tarek'), (5, 'mona')):
        unit = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': ids['house'],
                                          'Abbreviation': f'Ufer9-WE{number}', 'LivingArea': 40.0, 'Share': 50, 'IsActive': 1})
        ids[tenant + '2'] = let(db, unit, [ids[tenant]], '2026-01-01', None, 40000)
    ledger = tenancies.Ledger(db)
    assert ledger.chain(ids['new']) == [ids['old'], ids['new']] and ledger.chain(ids['mona2']) == [ids['mona2']]


def test_a_garage_does_not_follow_a_flat(house):
    db, ids = house
    garage = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Garage', 'ParentID': ids['house'],
                                        'Abbreviation': 'Ufer9-G1', 'Share': 10, 'IsActive': 1})
    ids['garage'] = let(db, garage, [ids['mona']], '2025-07-14', None, 15000)
    assert tenancies.Ledger(db).chain(ids['new']) == [ids['old'], ids['new']]
    assert tenancies.Ledger(db).chain(ids['garage']) == [ids['garage']]


# ── all payments at once ─────────────────────────────────────────────────────

def test_the_plan_for_all_is_the_same_as_one_after_the_other(house):
    """Nothing is booked yet. Each payment is worked out as if the ones before were."""
    db, ids = house
    pay_all(house)
    pay(house, '2025-03-03', 58000, 'Ruth Albers', OTHER, 'Miete')                       # somebody else's
    for lease in ('old', 'new'):
        rows, ledger = suggest.plan(db, ids[lease])
        assert [said(house, best) for _, best in rows] == [payment[5] for payment in PAYMENTS]
        assert ledger.missing(ids['new'], '2026-02-01') == [(ids['old'], '2025-02-01', 1429), (ids['old'], '2025-06-01', OLD_RENT - 4 * PAID_OFF)]
        assert ledger.deposit(ids['new'])['Open'] == 0
    assert db.val('SELECT COUNT(*) FROM Bookings') == 0


def test_what_rests_on_a_guess_is_a_guess(house):
    """The first instalment needs a look; the ones like it are safe only once it is booked."""
    db, ids = house
    pay_all(house)
    rows, _ = suggest.plan(db, ids['old'])
    assert [place for place, (_, best) in enumerate(rows) if best.safe] == [0]
    for tx, best in rows[1:3]:
        banking.book(db, tx['ID'], best.lines)
    rows, _ = suggest.plan(db, ids['old'])
    assert [best.safe for _, best in rows[:4]] == [True, True, True, False]              # the deposit, April, May; July is the move


def test_a_payment_that_names_nobody_is_theirs_when_the_account_is(house):
    db, ids = house
    pay(house, '2025-02-27', 79000, 'Mona Sommerfeld', MONA, 'Miete + Kaution T Winter')
    nameless = pay(house, '2025-03-28', OLD_RENT, 'M. S.', MONA, 'Miete April')
    rows, _ = suggest.plan(db, ids['old'])
    assert [tx['ID'] for tx, _ in rows][1:] == [nameless['ID']]
    for best in (rows[1][1], suggest.suggest(db, nameless)[0]):
        assert said(house, best) == [('MIETE', 'old', '2025-04', OLD_RENT)] and not best.safe
        assert any('Konto' in reason for reason in best.reasons)


def test_money_that_goes_to_an_account_known_only_from_what_came_from_there(house):
    """The deposit goes back to an account in a former name. The list begins with it, the newest one, and only found
    "Kaution". What goes to a supplier is not the tenants', though they are named when some of it comes back."""
    db, ids = house
    for day, month in (('2025-02-28', 'Maerz'), ('2025-03-28', 'April')):
        pay(house, day, OLD_RENT, 'Mona Alt', MONA, f'Miete {month} Winter')
    back = pay(house, '2025-12-03', -30000, 'Mona Alt', MONA, 'Rueckzahlung Kaution')
    shown = suggest.suggest(db, back)[0]
    assert shown.lines[0]['LeaseID'] in (ids['old'], ids['new']) and not shown.safe, (shown.title, shown.reasons)
    pay(house, '2025-04-10', 4200, 'Werke Musterstadt', OFFICE, 'Guthaben Strom Tarek Winter')
    for day in ('2025-03-01', '2025-05-02'):
        bill = pay(house, day, -8000, 'Werke Musterstadt', OFFICE, 'Abrechnung Strom Treppenhaus')
        assert all(line['LeaseID'] is None for way in suggest.suggest(db, bill) for line in way.lines)


def test_the_account_of_an_authority_is_nobodys_own(house):
    db, ids = house
    pay(house, '2025-04-02', OLD_RENT, 'Amt fuer Soziales', OFFICE, 'KdNr 4711 Winter, Mona')
    pay(house, '2025-04-02', 58000, 'Amt fuer Soziales', OFFICE, 'KdNr 8822 Dorn, Piet')
    pay(house, '2025-04-02', 41000, 'Amt fuer Soziales', OFFICE, 'KdNr 9933')
    rows, _ = suggest.plan(db, ids['old'])
    assert [tx['Purpose'] for tx, _ in rows] == ['KdNr 4711 Winter, Mona']


def test_booking_the_safe_ones_does_not_depend_on_the_order_of_the_list(house):
    """The newest stands on top of the list. A debt can only be placed once everything before it is booked."""
    db, ids = house
    book_up_to(house, 3)
    later = [pay(house, *payment[:5])['ID'] for payment in PAYMENTS[3:]]
    suggest.book_safe(db, later[::-1])
    booked = {row['TransactionID']: row for row in db.q('SELECT TransactionID, COUNT(*) AS N FROM Bookings GROUP BY TransactionID')}
    assert [tx in booked for tx in later[:3]] == [True, True, False]                     # the month of the move waits for a look
    for tx in later:
        for line in db.q('SELECT * FROM Bookings WHERE TransactionID = ?', (tx,)):       # whatever was booked is right
            place = 3 + later.index(tx)
            codes = {row['ID']: row['Code'] for row in db.q('SELECT ID, Code FROM CostTypes')}
            flats = {ids[key]: key for key in ('old', 'new')}
            assert (codes[line['CostTypeID']], flats[line['LeaseID']], (line['PeriodFrom'] or '')[:7] or None, line['AmountCents']) \
                in PAYMENTS[place][5]


def test_a_debt_is_not_placed_while_older_payments_wait(house):
    """June looks unpaid because its payment is still open - the forty euros must not go there."""
    db, ids = house
    book_up_to(house, 8)
    pay(house, '2025-06-03', OLD_RENT, 'Mona Sommerfeld', MONA, 'Miete')
    best = suggest.suggest(db, pay(house, *PAYMENTS[8][:5]))[0]
    assert said(house, best) == [('MIETE', 'new', '2025-10', NEW_RENT), ('MIETE', 'new', None, PAID_OFF)] and not best.safe


def test_every_page_says_the_same(house):
    """The list of the movements looks at one payment at a time, the newest first; the plan goes through all of them."""
    db, ids = house
    everything = pay_all(house)
    rows, _ = suggest.plan(db, ids['new'])
    ctx = suggest.Context(db)
    for (tx, best), row, payment in zip(rows[::-1], everything[::-1], PAYMENTS[::-1]):
        shared, alone = suggest.suggest(db, row, ctx)[0], suggest.suggest(db, row)[0]
        assert tx['ID'] == row['ID'] and said(house, shared) == said(house, alone) == said(house, best) == payment[5]
        assert (shared.score, shared.reasons) == (alone.score, alone.reasons) == (best.score, best.reasons)


def test_two_payments_for_one_month_are_not_both_safe(house):
    """Both are open, and each on its own is just the rent of March."""
    db, ids = house
    first, second = (pay(house, day, 58000, 'Ruth Albers', OTHER, 'Miete') for day in ('2025-03-03', '2025-03-24'))
    ctx = suggest.Context(db)
    assert [suggest.suggest(db, tx, ctx)[0].safe for tx in (second, first)] == [False, True]
    assert said(house, suggest.suggest(db, second)[0]) == [('MIETE', 'couple', '2025-04', 58000)]


def test_one_payment_too_many_does_not_push_the_others_on(house):
    """Paid twice in March, then every month as usual: only the second one of March needs a look."""
    db, ids = house
    days = ('2025-03-03', '2025-03-24', '2025-04-02', '2025-05-02', '2025-06-03')
    rows = [pay(house, day, 58000, 'Ruth Albers', OTHER, 'Miete') for day in days]
    found, _ = suggest.plan(db, ids['couple'])
    assert [(best.lines[0]['PeriodFrom'][:7], best.safe) for _, best in found] == [
        ('2025-03', True), ('2025-07', False), ('2025-04', True), ('2025-05', True), ('2025-06', True)]
    ctx = suggest.Context(db)
    for tx, (_, best) in list(zip(rows, found))[::-1]:
        shown = suggest.suggest(db, tx, ctx)[0]
        assert (said(house, shown), shown.score, shown.reasons) == (said(house, best), best.score, best.reasons)


def test_the_first_rent_paid_early_leaves_the_next_one_in_doubt(house):
    """The lease starts in March. One transfer in the middle of February, one on the 1st of March: both are the first rent."""
    db, ids = house
    account = make_iban('DE', '555555550000000021')
    ida = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': 'Ida', 'LastName': 'Kern'}, [account])
    unit = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': ids['house'],
                                      'Abbreviation': 'Ufer9-WE4', 'LivingArea': 40.0, 'Share': 100, 'IsActive': 1})
    lease = let(db, unit, [ida], '2025-03-01', None, 45000)
    early, second = (pay(house, day, 45000, 'Ida Kern', account, 'Miete') for day in ('2025-02-14', '2025-03-01'))
    ctx = suggest.Context(db)
    assert [suggest.suggest(db, tx, ctx)[0].safe for tx in (second, early)] == [False, True]
    assert [(best.lines[0]['PeriodFrom'], best.safe) for _, best in suggest.plan(db, lease)[0]] == [('2025-03-01', True), ('2025-04-01', False)]


def test_what_the_purpose_names_comes_before_what_was_usual(house):
    """The payment of July was never made: 150 of the deposit are open. The last one names the deposit, forty euros were a debt so far."""
    db, ids = house
    pay_all(house, PAYMENTS[:6] + PAYMENTS[7:])
    rows, ledger = suggest.plan(db, ids['new'])
    assert [said(house, best) for _, best in rows[:-1]] == [payment[5] for payment in PAYMENTS[:6] + PAYMENTS[7:-1]]
    assert said(house, rows[-1][1]) == [('MIETE', 'new', '2026-01', NEW_RENT), ('KAUTION', 'new', None, PAID_OFF)] and not rows[-1][1].safe
    assert ledger.deposit(ids['new'])['Open'] == 15000 - PAID_OFF and (ids['new'], '2025-08-01', NEW_RENT) in ledger.missing(ids['new'], '2026-01-01')


def test_a_last_instalment_that_leaves_something_open_is_named(house):
    """The tenants think they are done. One payment is missing, or it was never made."""
    db, ids = house
    book_up_to(house, 6)
    best = suggest.suggest(db, pay(house, *PAYMENTS[7][:5]))[0]
    assert said(house, best) == PAYMENTS[7][5] and not best.safe
    assert any('letzte Rate' in reason and '150,00' in reason for reason in best.reasons), best.reasons


# ── several leases of one family ─────────────────────────────────────────────

def test_three_flats_with_the_same_rent_are_safe_for_none(house):
    """Only the first two were compared: the third stayed safe and came first."""
    db, ids = house
    for number in (4, 5):
        unit = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': ids['house'],
                                          'Abbreviation': f'Ufer9-WE{number}', 'LivingArea': 40.0, 'Share': 40, 'IsActive': 1})
        let(db, unit, [ids['ruth']], '2024-06-01', None, 58000)
    found = [s for s in suggest.suggest(db, pay(house, '2025-03-03', 58000, 'Ruth Albers', OTHER, 'Miete')) if s.kind == 'lease']
    assert len({s.lines[0]['LeaseID'] for s in found}) == 3 and not any(s.safe for s in found)


def test_who_pays_for_somebody_else_of_the_same_name_says_so(house):
    """Both flats cost the same. The account is Piet's, the purpose names Lena."""
    db, ids = house
    lena = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': 'Lena', 'LastName': 'Dorn'})
    unit = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': ids['house'],
                                      'Abbreviation': 'Ufer9-WE4', 'LivingArea': 40.0, 'Share': 40, 'IsActive': 1})
    other = let(db, unit, [lena], '2024-06-01', None, 58000)
    contacts.add_iban(db, ids['piet'], MONA)
    found = suggest.suggest(db, pay(house, '2025-03-03', 58000, 'Piet Dorn', MONA, 'Miete Lena Dorn'))
    assert found[0].lines[0]['LeaseID'] == other and not any(s.safe for s in found)
    own = suggest.suggest(db, pay(house, '2025-03-04', 58000, 'Piet Dorn', MONA, 'Miete'))[0]
    assert own.lines[0]['LeaseID'] == ids['couple'] and own.safe


def test_the_month_of_may_is_no_tenant(house):
    db, ids = house
    may = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': 'Karla', 'LastName': 'Mai'})
    unit = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': ids['house'],
                                      'Abbreviation': 'Ufer9-WE4', 'LivingArea': 40.0, 'Share': 40, 'IsActive': 1})
    let(db, unit, [may], '2024-06-01', None, 58000)
    best = suggest.suggest(db, pay(house, '2025-05-02', 58000, 'Ruth Albers', OTHER, 'Miete Mai'))[0]
    assert best.lines[0]['LeaseID'] == ids['couple'] and best.safe


def test_a_garage_moves_with_its_tenants(house):
    """Flat and garage in one transfer, before the move and after it."""
    db, ids = house
    garage = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Garage', 'ParentID': ids['house'],
                                        'Abbreviation': 'Ufer9-G1', 'Share': 10, 'IsActive': 1})
    ids['garage'] = let(db, garage, [ids['tarek'], ids['mona']], '2025-02-10', None, 4500)
    for day, cents, flat in (('2025-05-02', OLD_RENT + 4500, 'old'), ('2025-09-02', NEW_RENT + 4500, 'new')):
        best = suggest.suggest(db, pay(house, day, cents, 'Tarek Winter', TAREK, 'Miete'))[0]
        assert {line['LeaseID'] for line in best.lines} == {ids[flat], ids['garage']} and best.safe, best.title


def test_a_debit_that_came_back_belongs_to_the_month_that_was_paid(house):
    """Collected on the 2nd, returned on the 27th: the rule for the last days of a month made it one for April."""
    db, ids = house
    tx = pay(house, '2025-03-03', 58000, 'Ruth Albers', OTHER, 'Miete')
    banking.book(db, tx['ID'], suggest.suggest(db, tx)[0].lines)
    best = suggest.suggest(db, pay(house, '2025-03-27', -58000, 'Ruth Albers', OTHER, 'Ruecklastschrift Miete'))[0]
    assert said(house, best) == [('MIETE', 'couple', '2025-03', -58000)] and best.safe


def test_a_stock_without_these_cost_types_gets_no_suggestion_for_them(house):
    """Switched off under "Stammdaten": "Kaution" ended in an error page."""
    db, ids = house
    db.execute("UPDATE CostTypes SET IsActive = 0 WHERE Code IN ('KAUTION', 'BK_ABRECHNUNG')")
    for cents, purpose in ((79000, 'Miete + Kaution'), (40000, 'Kaution'), (-40000, 'Kaution zurueck'), (12345, 'Nachzahlung Nebenkosten 2024'),
                           (70000, 'Miete + Nachzahlung Nebenkosten'), (-5000, 'Guthaben Nebenkosten 2024')):
        found = suggest.suggest(db, pay(house, '2025-02-27', cents, 'Tarek Winter', TAREK, purpose))
        assert all(line['CostTypeName'] not in ('Kaution', 'Nebenkostenabrechnung') for s in found for line in s.lines), purpose
