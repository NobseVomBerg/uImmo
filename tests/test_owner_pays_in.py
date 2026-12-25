# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""What owners pay into the account of the rents: now and then the money a tenant gave them in cash, mostly something else.

Whoever names a tenant once pays for them the next time as well: that is right for a mother or an authority. An owner has to
do with all tenants, so there only the purpose tells.
"""
import contextlib
import html
import re

import pytest

from tests.moving_house import NEW_RENT, OTHER, OWN, build, let, pay, said
from tests.web_client import clean_state, reader, rows, site, value, writer  # noqa: F401
from uimmo import banking, contacts, properties, suggest
from uimmo.db import open_client
from uimmo.util import make_iban

HERS = make_iban('DE', '555555550000000006')
#: what Ruth Albers and Piet Dorn pay in flat 1. 580 are agreed, so each needs a look, and one too many would move all that follow
RENTS = [(f'2025-{month:02d}-08', 60000, 'Ruth Albers', OTHER, 'Miete') for month in range(1, 7)]
HANDED_IN = ('2025-03-20', 21400, 'Käthe Grünwald', HERS, 'Ruth Albers Nachzahlung Nebenkosten, bar')
MUCH_ELSE = [('2025-02-06', 120000, 'KAETHE GRUENWALD', HERS, 'Zuschuss Dachrinne'),
             ('2025-04-24', 58000, 'Käthe Grünwald', HERS, 'fuer die neue Pumpe'), ('2025-05-05', 90000, 'Käthe und Jan Grünwald', HERS, '')]
AS_USUAL = [(day, [('MIETE', 'couple', day[:7], cents)]) for day, cents, *_ in RENTS]


@pytest.fixture
def house(db):
    return db, build(db)


@pytest.fixture
def owner(house):
    """Käthe Grünwald, to whom the house belongs."""
    return contacts.save(house[0], None, {'ContactType': 'Person', 'FirstName': 'Käthe', 'LastName': 'Grünwald', 'IsOwner': 1})


def listed(house, lease='couple') -> list:
    """The list of the open payments of a lease: ``(day, what it would be booked as)``."""
    return [(tx['BookingDate'], said(house, best)) for tx, best in suggest.plan(house[0], house[1][lease])[0]]


def ways(house, *payment) -> list:
    return [way for way in suggest.suggest(house[0], pay(house, *payment)) if way.kind == 'lease']


def book(house, tx, code: str, lease: str = None, month: str = None) -> None:
    db, ids = house
    banking.book(db, tx['ID'], [{'AmountCents': tx['AmountCents'], 'LeaseID': ids.get(lease), 'PeriodFrom': month and f'{month}-01',
                                 'PeriodTo': month and f'{month}-28',
                                 'CostTypeID': db.val('SELECT ID FROM CostTypes WHERE Code = ?', (code,))}])


# ── who is an owner ──────────────────────────────────────────────────────────

def _by_name(db, ids):
    contacts.save(db, None, {'ContactType': 'Person', 'FirstName': 'Käthe Marie', 'LastName': 'Grünwald', 'IsOwner': 1})


def _by_account(db, ids):
    contacts.save(db, None, {'ContactType': 'Company', 'Company': 'Hausbesitz am Ufer', 'IsOwner': 1}, [HERS])


def _by_search_word(db, ids):
    contacts.save(db, None, {'ContactType': 'Company', 'Company': 'Hausbesitz am Ufer', 'MatchText': 'Ufer KG, Grünwald', 'IsOwner': 1})


def _by_what_is_theirs(db, ids):
    person = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': 'Käthe', 'LastName': 'Grünwald'})
    properties.add_ownership(db, ids['house'], person, 1, 1, '2020-01-01', None)
    db.update('Contacts', person, {'IsOwner': 0})


def _by_living_there(db, ids):
    """In a flat of the house: then they stand in a lease as well, marked as own use."""
    _by_name(db, ids)
    flat = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': ids['house'],
                                      'Abbreviation': 'Ufer9-WE4', 'LivingArea': 70.0, 'Share': 100, 'IsActive': 1})
    let(db, flat, [db.val("SELECT ID FROM Contacts WHERE LastName = 'Grünwald'")], '2020-01-01', None, 0, IsOwnUse=1)


def _by_the_account_paid_into(db, ids):
    db.update('BankAccounts', ids['account'], {'Holder': 'Jan und Käthe Grünwald'})


def _by_the_letters(db, ids):
    db.set_setting('sender_name', 'Käthe Grünwald')


def _by_an_earlier_booking(db, ids):
    book((db, ids), pay((db, ids), '2025-01-20', 25000, 'K. Grünwald', HERS, 'bis zum Monatsende'), 'PRIVAT')


def _by_an_earlier_booking_without_an_account(db, ids):
    book((db, ids), pay((db, ids), '2025-01-20', 25000, 'Käthe Grünwald', '', 'bis zum Monatsende'), 'PRIVAT')


@pytest.mark.parametrize('known', [_by_name, _by_account, _by_search_word, _by_what_is_theirs, _by_living_there, _by_the_account_paid_into,
                                   _by_the_letters, _by_an_earlier_booking, _by_an_earlier_booking_without_an_account])
def test_what_an_owner_pays_in_besides_is_not_among_the_rents(house, known):
    """One of the payments names the tenant and belongs into the list. Those that say something else do not, and every rent
    stays in its month."""
    known(*house)
    for payment in sorted([*RENTS, HANDED_IN, *MUCH_ELSE]):
        pay(house, *payment)
    assert listed(house) == sorted([*AS_USUAL, ('2025-03-20', [('BK_ABRECHNUNG', 'couple', None, 21400)])])


def test_words_that_only_an_owner_writes_are_enough(house):
    """Nobody has entered whose house it is."""
    for payment in sorted([*RENTS, HANDED_IN, ('2025-02-06', 120000, 'Käthe Grünwald', HERS, 'Bareinlage Fruehjahr'),
                           ('2025-05-05', 90000, 'Käthe Grünwald', HERS, 'Kapital einlage'),            # a bank that breaks the words
                           ('2025-05-06', -30000, 'Käthe Grünwald', HERS, 'Entnahme')]):
        pay(house, *payment)
    assert listed(house) == sorted([*AS_USUAL, ('2025-03-20', [('BK_ABRECHNUNG', 'couple', None, 21400)])])


def test_who_is_no_owner_pays_for_the_same_tenants_again(house, owner):
    """The mother of a tenant named them once; a deposit is one whatever else the word for it may mean."""
    pay(house, '2025-02-03', 58000, 'Gerda Grünwald', HERS, 'Miete Ruth Albers')
    pay(house, '2025-03-03', 58000, 'Gerda Grünwald', HERS, 'wie besprochen')
    pay(house, '2025-03-04', 20000, 'Gerda Grünwald', HERS, 'Einlage fuer die Kaution')
    found = suggest.plan(house[0], house[1]['couple'])[0]
    assert [tx['BookingDate'] for tx, _ in found] == ['2025-02-03', '2025-03-03', '2025-03-04']
    assert not any('Eigentümer' in reason for _, best in found for reason in best.reasons)


# ── what the purpose says ────────────────────────────────────────────────────

@pytest.mark.parametrize('purpose', ['Miete April Ruth Albers bar', 'bar von Albers fuer April', 'April, MV-2024-17 bar'])
def test_a_payment_that_names_the_tenant_is_theirs(house, owner, purpose):
    db, ids = house
    db.update('Leases', ids['couple'], {'Reference': 'MV-2024-17'})
    best = ways(house, '2025-04-22', 58000, 'Käthe Grünwald', HERS, purpose)[0]
    assert said(house, best) == [('MIETE', 'couple', '2025-04', 58000)]
    assert [day for day, _ in listed(house)] == ['2025-04-22']


@pytest.mark.parametrize('purpose, cents, code', [
    ('Ruth Albers Nebenkosten bar erhalten', 21400, 'BK_ABRECHNUNG'), ('Nebenkosten Albers bar', 21400, 'BK_ABRECHNUNG'),
    ('Heizkosten 2024 Albers', 9000, 'BK_ABRECHNUNG'), ('Miete Ruth Albers bar', 21400, 'MIETE'), ('Miete Albers', 4500, 'MIETE'),
    ('Ruth Albers bar', 21400, 'MIETE')])
def test_what_names_the_tenant_is_listed_even_if_all_rents_are_paid(house, owner, purpose, cents, code):
    """A bare word like "Miete" would book it to nobody. And "Nebenkosten" beside a rent that is paid are those of a statement."""
    for payment in sorted([*RENTS, ('2025-04-24', cents, 'Käthe Grünwald', HERS, purpose)]):
        pay(house, *payment)
    found = dict(listed(house))
    assert found.pop('2025-04-24')[0][:2] == (code, 'couple')
    assert sorted(found.items()) == AS_USUAL, 'and no other payment moves on for it'


def test_running_costs_after_the_end_of_a_lease_are_those_of_a_statement(house, owner):
    """The statement comes when they have left. Another tenant has the surname of the payer."""
    db, ids = house
    db.update('Leases', ids['couple'], {'EndDate': '2025-03-31'})
    contacts.save(db, ids['mona'], {'LastName': 'Grünwald'})
    tx = pay(house, '2025-07-23', 21400, 'Käthe Grünwald', HERS, 'Nebenkosten 2024 Ruth Albers bar')
    assert [said(house, way) for way in suggest.suggest(db, tx)][0] == [('BK_ABRECHNUNG', 'couple', None, 21400)]
    assert listed(house) == [('2025-07-23', [('BK_ABRECHNUNG', 'couple', None, 21400)])] and listed(house, 'new') == []


def test_the_advances_a_tenant_pays_beside_the_rent_are_rent(house):
    """The two parts of the rent in two payments, whichever comes first: that is no statement."""
    for day, cents, purpose in (('2025-04-02', 43000, 'Kaltmiete'), ('2025-04-03', 15000, 'Nebenkosten'), ('2025-05-02', 15000, 'Nebenkosten'),
                                ('2025-05-03', 43000, 'Kaltmiete'), ('2025-06-02', 58000, 'Miete'), ('2025-06-03', 15000, 'Nebenkosten Juni')):
        pay(house, day, cents, 'Ruth Albers', OTHER, purpose)
    assert [lines[0][:3] for _, lines in listed(house)] == [('MIETE', 'couple', f'2025-{month}') for month in ('04', '04', '05', '05', '06', '06')]


def test_a_payment_put_to_the_contract_is_theirs(house, owner):
    from uimmo import files
    db, ids = house
    paper, _ = files.store(db, 'Documents', 'Vertrag.pdf', b'%PDF-1.4 contract', links=[('Lease', ids['couple'])],
                           values={'DocumentTypes': 'lease', 'Status': 'confirmed'}, today='2025-01-01')
    tx = pay(house, '2025-04-22', 58000, 'Käthe Grünwald', HERS, 'im Umschlag')
    assert listed(house) == []
    files.add_link(db, 'Documents', paper, 'Transaction', tx['ID'], rename=False)
    assert listed(house) == [('2025-04-22', [('MIETE', 'couple', '2025-04', 58000)])]


@pytest.mark.parametrize('purpose, code', [('Miete April bar', 'MIETE'), ('Kaution bar', 'KAUTION'), ('Mietrueckstand', 'MIETE'),
                                           ('Nebenkostenabrechnung 2024 bar', 'BK_ABRECHNUNG')])
@pytest.mark.parametrize('booked', [False, True])
def test_what_only_a_tenant_owes_is_shown_without_a_name_and_wants_a_look(house, owner, purpose, code, booked):
    """They have handed in the money of these tenants before, and of nobody else: likely theirs, but not certain."""
    db, ids = house
    before = pay(house, '2025-03-08', 58000, 'Käthe Grünwald', HERS, 'Miete Maerz Ruth Albers')
    if booked:
        book(house, before, 'MIETE', 'couple', '2025-03')
    best = ways(house, '2025-04-08', 58000, 'Käthe Grünwald', HERS, purpose)[0]
    assert said(house, best)[0][:2] == (code, 'couple') and not best.safe
    assert 'Gegenseite ist der Eigentümer, und der Verwendungszweck nennt keinen Mieter' in best.reasons
    assert listed(house)[-1][0] == '2025-04-08'


@pytest.mark.parametrize('purpose', ['Miete April bar', 'Miete April bar, Kaethe Gruenwald'])
def test_an_owner_who_lives_in_the_house_is_no_tenant(house, purpose):
    """They stand in a lease with their account, and sign what they hand in."""
    _by_living_there(*house)
    contacts.add_iban(house[0], house[0].val("SELECT ID FROM Contacts WHERE LastName = 'Grünwald'"), HERS)
    pay(house, '2025-03-08', 58000, 'Käthe Grünwald', HERS, 'Miete Maerz Ruth Albers')
    best = ways(house, '2025-04-08', 58000, 'Käthe Grünwald', HERS, purpose)[0]
    assert said(house, best) == [('MIETE', 'couple', '2025-04', 58000)] and not best.safe
    assert [day for day, _ in listed(house)] == ['2025-03-08', '2025-04-08']


def test_the_words_have_to_be_those_of_a_tenant(house, owner):
    """The account of the rents is no rent, and neither is every statement or whatever is in arrears."""
    pay(house, *HANDED_IN)
    for purpose in ('Mietenkonto ausgleichen', 'Abrechnung Handwerker', 'Erstattung Auslagen', 'Rueckstand Stadtwerke', 'Garage streichen', 'Mai'):
        assert ways(house, '2025-04-24', 58000, 'Käthe Grünwald', HERS, purpose) == [], purpose


def test_money_for_another_tenant_is_not_for_the_one_paid_for_before(house, owner):
    """The name of the other one is enough, however well the sum would fit here."""
    book(house, pay(house, '2025-03-08', 58000, 'Käthe Grünwald', HERS, 'Miete Maerz Ruth Albers'), 'MIETE', 'couple', '2025-03')
    pay(house, '2025-04-08', 58000, 'Käthe Grünwald', HERS, 'Miete April Winter bar')
    assert listed(house) == [] and [day for day, _ in listed(house, 'old')] == ['2025-04-08']


@pytest.mark.parametrize('purpose', ['Urlaub', 'Miete April', 'Miete April Ruth Albers', 'Entnahme Mieten Maerz', 'Entnahme Albers', 'Kaution'])
def test_what_an_owner_takes_out_is_theirs(house, owner, purpose):
    """Most of all the rents that have come in."""
    book(house, pay(house, '2025-03-08', 58000, 'Käthe Grünwald', HERS, 'Miete Maerz Ruth Albers'), 'MIETE', 'couple', '2025-03')
    pay(house, '2025-04-08', 58000, 'Ruth Albers', OTHER, 'Miete')
    assert ways(house, '2025-04-10', -58000, 'Käthe Grünwald', HERS, purpose) == []
    assert listed(house) == [('2025-04-08', [('MIETE', 'couple', '2025-04', 58000)])]


def test_a_withdrawal_says_so_itself(house):
    """Nobody has entered whose house it is, and they have handed in money of a tenant before."""
    db, ids = house
    book(house, pay(house, '2025-03-08', 58000, 'Käthe Grünwald', HERS, 'Miete Maerz Ruth Albers'), 'MIETE', 'couple', '2025-03')
    best = suggest.suggest(db, pay(house, '2025-04-10', -200000, 'Käthe Grünwald', HERS, 'Entnahme Mieten Maerz'))[0]
    assert best.kind == 'keyword' and best.title.startswith('Privat') and listed(house) == []


@pytest.mark.parametrize('purpose, code', [('Kaution Ruth Albers bar zurueck', 'KAUTION'), ('Entnahme fuer Kaution Ruth Albers', 'KAUTION'),
                                           ('Guthaben Nebenkosten Ruth Albers, bar', 'BK_ABRECHNUNG')])
def test_what_an_owner_takes_out_for_a_tenant_who_is_named_is_for_them(house, owner, purpose, code):
    pay(house, '2025-04-02', -20000, 'Käthe Grünwald', HERS, purpose)
    assert listed(house) == [('2025-04-02', [(code, 'couple', None, -20000)])]


def test_a_debit_that_came_back_is_no_withdrawal(house, owner):
    """Some banks name whoever had collected it, with their own account."""
    pay(house, '2025-04-01', 58000, 'Ruth Albers', OTHER, 'Miete April Albers')
    pay(house, '2025-04-07', -58000, 'Käthe Grünwald', OWN, 'Ruecklastschrift Miete April Albers')
    assert listed(house) == [('2025-04-01', [('MIETE', 'couple', '2025-04', 58000)]), ('2025-04-07', [('MIETE', 'couple', '2025-04', -58000)])]


# ── people who are both, or have the same name ───────────────────────────────

def test_a_tenant_who_owns_something_pays_a_rent_as_before(house):
    db, ids = house
    db.update('Contacts', ids['ruth'], {'IsOwner': 1})
    for payment in [*RENTS, ('2025-07-08', 60000, 'Ruth Albers', OTHER, 'wie immer'), ('2025-08-08', 60000, 'R. Albers', OTHER, 'wie immer')]:
        pay(house, *payment)
    assert listed(house) == [*AS_USUAL, *((f'2025-{month}-08', [('MIETE', 'couple', f'2025-{month}', 60000)]) for month in ('07', '08'))]


def test_an_owner_with_the_surname_of_a_tenant(house):
    """The mother of Ruth Albers owns the house: her name alone makes nothing a rent, and least of all a safe one."""
    contacts.save(house[0], None, {'ContactType': 'Person', 'FirstName': 'Hanne', 'LastName': 'Albers', 'IsOwner': 1})
    payer = ('Hanne Albers', HERS)
    assert ways(house, '2025-02-08', 58000, *payer, 'Zuschuss Dachrinne') == []
    assert ways(house, '2025-02-08', 58000, *payer, 'Miete') == []
    assert ways(house, '2025-02-09', 58000, *payer, 'Zuschuss Albers') == []                # that is the payer
    for purpose in ('Miete Albers', 'Zuschuss Ruth Albers'):                                # an owner owes no rent
        best = ways(house, '2025-04-08', 58000, *payer, purpose)[0]
        assert best.reasons[0] == 'Verwendungszweck nennt den Mieter' and not best.safe


def test_the_account_of_an_owner_is_not_kept_with_a_tenant_of_the_same_first_name(house):
    """It would stand there as the account of the tenant, and everything from it would be theirs."""
    db, ids = house
    contacts.save(db, None, {'ContactType': 'Person', 'FirstName': 'Ruth', 'LastName': 'Grünwald', 'IsOwner': 1})
    tx = pay(house, '2025-03-08', 58000, 'Ruth Grünwald', HERS, 'Miete Maerz Ruth Albers bar')
    book(house, tx, 'MIETE', 'couple', '2025-03')
    assert contacts.ibans(db, ids['ruth']) == [OTHER]
    best = ways(house, '2025-04-08', 58000, 'Ruth Grünwald', HERS, 'Miete April Ruth Albers bar')[0]
    assert best.safe and said(house, best) == [('MIETE', 'couple', '2025-04', 58000)], 'the second time it is known what they do'
    contacts.add_iban(db, ids['ruth'], HERS)                                                # an earlier version did that
    assert ways(house, '2025-04-24', 58000, 'Ruth Grünwald', HERS, 'Zuschuss Dachrinne') == []


def test_the_account_of_a_tenant_who_owns_something_is_kept_with_them(house):
    db, ids = house
    db.update('Contacts', ids['mona'], {'IsOwner': 1})
    account = make_iban('DE', '555555550000000008')
    book(house, pay(house, '2025-08-28', NEW_RENT, 'Mona Winter', account, 'Miete September'), 'MIETE', 'new', '2025-09')
    assert contacts.ibans(db, ids['mona']) == [account]


# ── beside the other suggestions ─────────────────────────────────────────────

@pytest.mark.parametrize('purpose', ['Ruth Albers bar', 'Miete April Ruth Albers', 'Ruth Albers Nachzahlung Nebenkosten', 'Einlage von Ruth Albers'])
def test_what_names_a_tenant_is_not_private_because_the_rest_was(house, owner, purpose):
    """After the first ones are booked as private money there is a rule for this account."""
    db, ids = house
    for day in ('2025-01-20', '2025-02-20', '2025-03-20'):
        book(house, pay(house, day, 90000, 'Käthe Grünwald', HERS, 'Zuschuss Dachrinne'), 'PRIVAT')
    tx = pay(house, '2025-04-08', 58000, 'Käthe Grünwald', HERS, purpose)
    best = suggest.suggest(db, tx)[0]
    assert best.kind == 'lease' and best.lines[0]['LeaseID'] == ids['couple']
    assert [day for day, _ in listed(house)] == ['2025-04-08']
    suggest.book_safe(db, [tx['ID']])
    assert not db.val("SELECT COUNT(*) FROM Bookings b JOIN CostTypes c ON c.ID = b.CostTypeID WHERE c.Code = 'PRIVAT' AND b.TransactionID = ?",
                      (tx['ID'],))
    another = suggest.suggest(db, pay(house, '2025-04-24', 90000, 'Käthe Grünwald', HERS, 'Zuschuss Dachrinne'))[0]
    assert another.safe and another.title.startswith('Privat')


def test_what_goes_out_is_not_certainly_private_when_a_tenant_is_named(house, owner):
    """Likely it is, but that wants a look."""
    db, ids = house
    book(house, pay(house, '2025-03-20', -90000, 'Käthe Grünwald', HERS, 'Urlaub'), 'PRIVAT')
    best, other = suggest.suggest(db, pay(house, '2025-04-10', -4500, 'Käthe Grünwald', HERS, 'Schluessel Albers'))[:2]
    assert best.title.startswith('Privat') and not best.safe and 'kann auch zu einem Mietvertrag gehören' in best.reasons
    assert other.kind == 'lease' and listed(house) == []


def test_bare_running_costs_are_never_certain(house):
    """From the tenant's own account and in full name, after the rent of the month."""
    for payment in [*RENTS, ('2025-04-24', 21400, 'Ruth Albers', OTHER, 'Nebenkosten')]:
        pay(house, *payment)
    (best,) = [way for tx, way in suggest.plan(house[0], house[1]['couple'])[0] if tx['BookingDate'] == '2025-04-24']
    assert said(house, best) == [('BK_ABRECHNUNG', 'couple', None, 21400)] and not best.safe


def test_the_list_and_the_page_say_the_same_when_the_first_rent_came_in_cash(house, owner):
    """That the money of January was theirs has to be seen, and the bank movements begin with it. What rests on that is not
    safe, wherever it is shown."""
    db, ids = house
    pay(house, '2025-01-06', 58000, 'Käthe Grünwald', HERS, 'Miete Januar Ruth Albers bar')
    rows_ = [pay(house, f'2025-{month}-03', 58000, 'Ruth Albers', OTHER, 'Miete') for month in ('02', '03', '04')]
    page = {tx['ID']: (said(house, best), best.safe) for tx, best in suggest.plan(db, ids['couple'])[0]}
    for order in (rows_, rows_[::-1]):
        ctx = suggest.Context(db)
        for row in order:
            best = suggest.suggest(db, row, ctx)[0]
            assert (said(house, best), best.safe) == page[row['ID']] == ([('MIETE', 'couple', row['BookingDate'][:7], 58000)], False)


# ── on the pages ─────────────────────────────────────────────────────────────

def test_the_pages_do_not_count_it_among_the_payments_of_the_tenants(writer, site):
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        ids = build(db_)
        contacts.save(db_, None, {'ContactType': 'Person', 'FirstName': 'Käthe', 'LastName': 'Grünwald', 'IsOwner': 1})
        for payment in [*RENTS, HANDED_IN, *MUCH_ELSE]:
            pay((db_, ids), *payment)

    def text(address: str) -> str:
        return ' '.join(html.unescape(re.sub(r'<[^>]*>', ' ', writer.get(address).text)).split())
    assert '7 offene Zahlungen, zusammen 3.814,00 €' in text(f"/leases/payments?id={ids['couple']}")
    assert '7 offene Zahlungen, zusammen 3.814,00 €' in text(f"/leases?id={ids['couple']}")
    other = value(site.a, "SELECT ID FROM BankTransactions WHERE Purpose = 'Zuschuss Dachrinne'")
    assert 'Zu dieser Kontobewegung gibt es keinen Vorschlag.' in text(f'/transactions?id={other}&year=all'), 'it waits there to be booked'
