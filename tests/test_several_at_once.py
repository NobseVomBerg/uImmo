# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Several bank movements in one go: ticked in the list, then booked as one kind of cost, changed or taken back.

Five years of statements are read in at once, and nobody books three hundred payments one by one. The dangers of doing it
all at once are the subject here: a tick too many, a rent without its lease, a year booked wrong by one click.
"""
import contextlib
import datetime
import re

import pytest

from tests.test_house_money import ACCOUNT, ADMIN, HOUSE_MONEY, RESERVE, RIGHT, SELDOM, SERVICE, WRONG, Stock
from tests.test_web_pages import markup_problems
from tests.web_client import clean_state, reader, rows, site, value, writer  # noqa: F401
from uimmo import banking, bulk, contacts, leases, properties, suggest
from uimmo.db import open_client
from uimmo.demo.browser import Browser
from uimmo.errors import ValidationError
from uimmo.util import make_iban, natural
from uimmo.web import pages_transactions

REPAIR, TAX = 'Instandhaltung / Reparatur', 'Grundsteuer'


@pytest.fixture
def stock(db):
    return Stock(db)


@pytest.fixture
def service(db):
    return Stock(db, payee=SERVICE)


def tenant(stock, name: str = 'Quast', cents: int = 50000) -> int:
    """A lease of the flat; returns its ID. The rent is paid from an account that is known."""
    person = contacts.save(stock.db, None, {'ContactType': 'Person', 'FirstName': 'Ida', 'LastName': name, 'Country': 'Deutschland'},
                           [make_iban('DE', '500105170004711009')])
    lease = leases.save(stock.db, None, {'PropertyID': stock.flat, 'StartDate': '2024-01-01', 'DepositCents': 100000}, [person])
    leases.save_term(stock.db, lease, None, {'ValidFrom': '2024-01-01', 'ColdRentCents': cents, 'OperatingAdvanceCents': 0, 'Persons': 1})
    return lease


def rent(stock, purpose: str = 'Miete', cents: int = 50000) -> int:
    return stock.paid(purpose, 'Ida Quast', cents, make_iban('DE', '500105170004711009'))


def lines(stock) -> list:
    return [dict(row) for row in stock.db.q('SELECT * FROM Bookings ORDER BY TransactionID, ID')]


# ── book what is open ────────────────────────────────────────────────────────

def test_the_open_ones_become_bookings_of_one_kind(stock):
    paid = [stock.paid(f'Beitrag {month}') for month in range(60)]
    done = bulk.book(stock.db, paid, stock.cost(HOUSE_MONEY), stock.flat)
    assert (done.count, done.left, done.places) == (60, {}, {stock.flat: 60})
    assert {(row['CostTypeID'], row['PropertyID'], row['AmountCents'], row['LeaseID'], row['Source']) for row in lines(stock)} \
        == {(stock.cost(HOUSE_MONEY), stock.flat, -28000, None, 'manual')}
    assert sorted(row['Text'] for row in lines(stock)) == sorted(f'Beitrag {month}' for month in range(60))
    assert not stock.db.val("SELECT COUNT(*) FROM BankTransactions WHERE Status = 'open'")
    assert stock.offers(stock.paid())[0] == (HOUSE_MONEY, True), 'and the next one is proposed for sure'


def test_without_an_object_each_goes_where_it_says(stock):
    eleven = properties.save(stock.db, None, {
        'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Eiche3', 'Street': 'Eichenallee 3', 'PostalCode': '54321',
        'City': 'Beispielstadt', 'Country': 'Deutschland', 'LandArea': 900.0, 'LivingArea': 600.0, 'IsActive': 1})
    town = [stock.paid(purpose, 'Stadt Beispielstadt', -9000, make_iban('DE', '500105170004711003'))
            for purpose in ('Eichenallee 3', 'Birkenweg 12 Whg 2', 'Bescheid 4711')]
    done = bulk.book(stock.db, town, stock.cost(TAX))
    assert dict(done.places) == {eleven: 1, stock.flat: 1, None: 1} and [row['PropertyID'] for row in lines(stock)] == [eleven, stock.flat, None]


def test_what_is_booked_or_ignored_is_not_booked_over(stock):
    """A tick too many - "all" in a list that shows everything - must not turn a year of repairs into house money."""
    before, ignored, waiting = stock.paid('Dach'), stock.paid(), stock.paid()
    stock.book(before, REPAIR)
    banking.ignore(stock.db, ignored)
    done = bulk.book(stock.db, [before, ignored, waiting, waiting], stock.cost(HOUSE_MONEY))
    assert done.count == 1 and dict(done.left) == {bulk.BOOKED: 1, bulk.IGNORED: 1} and stock.booked() == [REPAIR, HOUSE_MONEY]


def test_a_movement_of_nothing_does_not_stop_the_others(stock):
    """Some banks close a year with a line of 0,00 €."""
    paid = [stock.paid(), stock.paid('Abschluss', '', 0, ''), stock.paid()]
    done = bulk.book(stock.db, paid, stock.cost(HOUSE_MONEY))
    assert done.count == 2 and dict(done.left) == {bulk.NOTHING: 1} and done.rest == []


@pytest.mark.parametrize('kind', ['Miete', 'Kaution', 'Betriebskosten-Vorauszahlung', 'Ergebnis Nebenkostenabrechnung'])
def test_a_tenant_is_booked_at_the_lease(stock, kind):
    """A rent without its lease would be missing on the account of the tenant, for years and unseen."""
    tenant(stock)
    paid = [rent(stock), rent(stock, 'Rate')]
    done = bulk.book(stock.db, paid, stock.cost(kind))
    assert done.count == 0 and dict(done.left) == {bulk.TENANT: 2} and lines(stock) == []


def test_rent_of_somebody_who_has_no_lease_here_can_be_booked(stock):
    """Five years back somebody else lived there, and nobody enters that contract any more. What came later is for the lease there is."""
    lease = tenant(stock)
    account = make_iban('DE', '500105170004711010')
    paid = [stock.paid('Miete', 'Olga Früher', 45000, account, f'2021-{month:02d}-03') for month in (1, 2, 3)]
    done = bulk.book(stock.db, paid, stock.cost('Miete'), stock.flat)
    assert done.count == 3 and {(row['LeaseID'], row['PropertyID']) for row in lines(stock)} == {(None, stock.flat)} and not done.leases
    done = bulk.book(stock.db, [stock.paid('Miete', 'Jonte Brehm', 50000, make_iban('DE', '500105170004711011'))], stock.cost('Miete'), stock.flat)
    assert dict(done.leases) == {'Birke12-WE2 – Quast, Ida': 1} and lines(stock)[-1]['LeaseID'] == lease


def test_what_the_user_says_counts_for_anything_else(service):
    """Money of a tenant that is no rent - a private sale, say - is what the user says it is."""
    tenant(service)
    assert bulk.book(service.db, [rent(service, 'Fahrrad', 7000)], service.cost('Privat (Entnahme / Einlage)')).count == 1


# ── change what is booked ────────────────────────────────────────────────────

def test_several_bookings_get_another_kind(service):
    paid = service.wrong_year()
    service.db.execute("UPDATE Bookings SET PeriodFrom = '2025-01-01', PeriodTo = '2025-01-31', Text = 'Januar', LaborCents = 100 WHERE ID = 1")
    before = lines(service)
    done = bulk.change(service.db, paid, service.cost(RIGHT))
    assert (done.count, dict(done.before), dict(done.left)) == (8, {WRONG: 8}, {})
    changed = {name: row[name] for row in lines(service)[:1] for name in row}
    assert [changed[name] for name in ('PeriodFrom', 'PeriodTo', 'Text', 'LaborCents')] == ['2025-01-01', '2025-01-31', 'Januar', 100]
    kept = ('TransactionID', *(name for name in banking.LINE_FIELDS if name != 'CostTypeID'), 'BookingDate')
    assert [[row[name] for name in kept] for row in lines(service)] == [[row[name] for name in kept] for row in before]
    assert service.booked() == [RIGHT] * 8 and service.rules() == [(RIGHT, 8)], 'the mistake is forgotten'
    assert service.offers(service.paid())[0] == (RIGHT, True), 'and the next one is right'


def test_what_was_left_out_keeps_the_question_open(service):
    paid = service.wrong_year()
    bulk.change(service.db, paid[:3], service.cost(RIGHT))
    assert dict(service.rules()) == {WRONG: 0, RIGHT: 3} and service.offers(service.paid())[0] == (RIGHT, False)
    bulk.change(service.db, paid[3:7], service.cost(RIGHT))
    assert service.offers(service.paid())[0] == (RIGHT, True), 'seven against one'


def test_only_the_object_can_be_changed(stock):
    paid = [stock.paid() for _ in range(3)]
    stock.book(paid[0], HOUSE_MONEY, property_id=stock.house)
    stock.book(paid[1], RESERVE, property_id=stock.house)
    stock.book(paid[2], RESERVE, property_id=stock.flat)
    done = bulk.change(stock.db, paid, property_id=stock.flat)
    assert (done.count, dict(done.left)) == (2, {bulk.SAME: 1}) and stock.booked() == [HOUSE_MONEY, RESERVE, RESERVE]
    assert {row['PropertyID'] for row in lines(stock)} == {stock.flat}


def test_house_money_finds_its_flat(stock):
    """Administration was booked to the house or to nothing. An object somebody has chosen stays."""
    paid = [stock.paid('Beitrag Whg 2'), stock.paid('Beitrag Whg 2'), stock.paid('Beitrag Whg 5')]
    other = properties.save(stock.db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': stock.house, 'Abbreviation': 'Birke12-WE5',
                                             'Name': 'Wohnung 5', 'LivingArea': 60.0, 'Share': 100, 'IsActive': 1})
    stock.book(paid[0], ADMIN, property_id=stock.house)
    stock.book(paid[1], ADMIN, property_id=other)
    stock.book(paid[2], ADMIN)
    stock.db.execute('UPDATE Bookings SET PropertyID = NULL WHERE TransactionID = ?', (paid[2],))
    assert dict(bulk.change(stock.db, paid, stock.cost(REPAIR)).places) == {} and [row['PropertyID'] for row in lines(stock)] == [stock.house, other, None]
    assert dict(bulk.change(stock.db, paid, stock.cost(HOUSE_MONEY)).places) == {stock.flat: 1, other: 1}
    assert [row['PropertyID'] for row in lines(stock)] == [stock.flat, other, other]


def test_split_payments_and_those_of_a_lease_stay_as_they_are(service):
    lease, split = tenant(service), service.paid()
    banking.book(service.db, split, [{'AmountCents': -20000, 'CostTypeID': service.cost(RIGHT), 'PropertyID': service.flat},
                                     {'AmountCents': -8000, 'CostTypeID': service.cost(SELDOM), 'PropertyID': service.flat}])
    paid, waiting = rent(service), service.paid()
    banking.book(service.db, paid, [{'AmountCents': 50000, 'CostTypeID': service.cost('Miete'), 'LeaseID': lease}])
    before = lines(service)
    done = bulk.change(service.db, [split, paid, waiting], service.cost(WRONG))
    assert done.count == 0 and dict(done.left) == {bulk.SPLIT: 1, bulk.LEASE: 1, bulk.OPEN: 1} and lines(service) == before


# ── take bookings back ───────────────────────────────────────────────────────

def test_bookings_are_taken_back_whatever_they_are(service):
    lease, paid, waiting = tenant(service), service.wrong_year(3), service.paid()
    month = rent(service)
    banking.book(service.db, month, [{'AmountCents': 50000, 'CostTypeID': service.cost('Miete'), 'LeaseID': lease}])
    done = bulk.reopen(service.db, [*paid, month, waiting])
    assert done.count == 4 and dict(done.left) == {bulk.OPEN: 1} and lines(service) == []
    assert WRONG not in dict(service.rules()) and suggest.book_safe(service.db, paid)['Booked'] == 0, 'nothing brings the mistake back'
    assert service.offers(paid[0]) == []


# ── what cannot be ───────────────────────────────────────────────────────────

@pytest.mark.parametrize('call, said', [
    (lambda service, paid: bulk.book(service.db, [], service.cost(WRONG)), 'mindestens eine Kontobewegung'),
    (lambda service, paid: bulk.book(service.db, [*paid, 4711], service.cost(RIGHT)), 'gibt es nicht mehr'),
    (lambda service, paid: bulk.book(service.db, paid, None), 'Bitte die Kostenart wählen'),
    (lambda service, paid: bulk.book(service.db, paid, 4711), 'Bitte die Kostenart wählen'),
    (lambda service, paid: bulk.change(service.db, paid), 'was sich ändern soll'),
    (lambda service, paid: bulk.change(service.db, paid, 4711), 'Bitte eine Kostenart wählen'),
    (lambda service, paid: bulk.change(service.db, paid, None, 4711), 'Objekt existiert nicht'),
    (lambda service, paid: bulk.reopen(service.db, [*paid, 4711]), 'gibt es nicht mehr')])
def test_all_or_nothing(service, call, said):
    paid = [*service.wrong_year(2), service.paid()]
    before = lines(service)
    with pytest.raises(ValidationError) as refused:
        call(service, paid)
    assert said in refused.value.message and lines(service) == before


def test_an_object_that_is_gone_books_none_of_them(stock):
    paid = [stock.paid(), stock.paid()]
    with pytest.raises(ValidationError):
        bulk.book(stock.db, paid, stock.cost(ADMIN), 4711)
    assert lines(stock) == [] and stock.rules() == []


# ── on the page ──────────────────────────────────────────────────────────────

ALL, SELECTION = '/transactions?year=all&status=', '/transactions/selection'
KINDS = 'SELECT c.Name, COUNT(*) FROM Bookings b JOIN CostTypes c ON c.ID = b.CostTypeID GROUP BY c.ID ORDER BY c.SortOrder'


@pytest.fixture
def wrong(site):  # noqa: F811
    """The stock of the first client after the mass booking, with one payment that is still open."""
    with contextlib.closing(open_client(site.a, 'test')) as db:
        found = Stock(db, payee=SERVICE)
        found.booked_ids = found.wrong_year()
        found.cost_of = {name: found.cost(name) for name in (WRONG, RIGHT, SELDOM, 'Miete')}
        found.open_id = found.paid()
    found.client = site.a
    return found


@pytest.fixture
def browser(writer):  # noqa: F811
    out = Browser('immo.test')
    out.cookie, out.csrf = writer.cookie, writer.csrf
    return out


def buttons(form) -> list:
    return [button[0] for button in form.buttons]


def test_the_wrong_ones_are_found_ticked_and_changed(browser, wrong):
    page = browser.get(f'{ALL}&search=Gartenpflege')
    form = page.form(SELECTION)
    assert len(form.named('tx')) == 9 - 1 and not any(box.checked for box in form.named('tx')) and markup_problems(page.text) == []
    assert buttons(form) == ['Auswahl ändern', 'Buchungen aufheben'], 'nothing here is open'
    assert 'aria-label="03.02.2025 Holm Dienste GmbH -280,00 € auswählen"' in page.text
    chosen = [box.value for box in form.named('tx')]
    page = browser.submit(form, {'tx': chosen, 'cost_type': form.option('cost_type', 'Gebäudereinigung')}, button='Auswahl ändern')
    assert page.flash == ('8 Buchungen geändert auf „Gebäudereinigung“ (vorher 8 × Gartenpflege).', 'success')
    assert rows(wrong.client, KINDS) == [(RIGHT, 8)] and 'search=Gartenpflege' in page.url
    page = browser.get(f'{ALL}&search=')
    assert re.search(r'bg-green">\d\d %</span>Gebäudereinigung', page.text), 'and the open one is sure to be the same'
    assert buttons(page.form(SELECTION)) == ['Auswahl buchen', 'Auswahl ändern', 'Buchungen aufheben']


def test_the_open_ones_are_booked_and_the_message_says_where(browser, wrong):
    form = browser.get(f'{ALL}&search=').form(SELECTION)
    page = browser.submit(form, {'tx': [box.value for box in form.named('tx')], 'cost_type': wrong.cost_of[RIGHT]}, button='Auswahl buchen')
    assert page.flash == ('1 Kontobewegung gebucht auf „Gebäudereinigung“ (1 × Birke12).\n'
                          'Nicht dabei: 8 × schon gebucht. Gebuchtes ändert „Auswahl ändern“.', 'warn')
    assert rows(wrong.client, KINDS) == [(RIGHT, 1), (WRONG, 8)]
    # what is left is still ticked and the kind still chosen: one more click
    form = page.form(SELECTION)
    assert page.status == 200 and sorted(box.value for box in form.named('tx') if box.checked) == sorted(str(tx) for tx in wrong.booked_ids)
    page = browser.submit(form, button='Auswahl ändern')
    assert page.flash == ('8 Buchungen geändert auf „Gebäudereinigung“ (vorher 8 × Gartenpflege).', 'success')
    assert rows(wrong.client, KINDS) == [(RIGHT, 9)] and not any(box.checked for box in page.form(SELECTION).named('tx'))


def test_a_chosen_object_goes_to_all_of_them(browser, wrong):
    form = browser.get(f'{ALL}&search=').form(SELECTION)
    page = browser.submit(form, {'tx': [str(wrong.open_id)], 'cost_type': wrong.cost_of[SELDOM], 'property': str(wrong.house)}, button='Auswahl buchen')
    assert page.flash == ('1 Kontobewegung gebucht auf „Hauswart“, Objekt Birke12.', 'success')
    page = browser.submit(page.form(SELECTION), {'tx': [str(tx) for tx in wrong.booked_ids[:2]], 'property': str(wrong.house)}, button='Auswahl ändern')
    assert page.flash == ('2 Buchungen geändert auf Objekt Birke12.', 'success')
    assert rows(wrong.client, 'SELECT PropertyID, COUNT(*) FROM Bookings GROUP BY PropertyID ORDER BY 1') == [(wrong.house, 3), (wrong.flat, 6)]


def test_taking_back_asks_first_and_opens_them_again(browser, wrong):
    page = browser.get(f'{ALL}&search=')
    assert re.search(r'data-confirm="Die Buchungen aller angekreuzten Kontobewegungen aufheben\?[^"]*"[^>]*>Buchungen aufheben<', page.text)
    page = browser.submit(page.form(SELECTION), {'tx': [str(tx) for tx in wrong.booked_ids]}, button='Buchungen aufheben')
    assert page.flash == ('8 Buchungen aufgehoben.', 'success') and rows(wrong.client, KINDS) == []
    assert buttons(page.form(SELECTION)) == ['Auswahl buchen'] and rows(wrong.client, 'SELECT COUNT(*) FROM BookingRules') == [(0,)]


@pytest.mark.parametrize('changes, button, said', [
    ({'tx': []}, 'Auswahl buchen', 'Bitte mindestens eine Kontobewegung ankreuzen.'),
    ({}, 'Auswahl buchen', 'Bitte die Kostenart wählen, auf die gebucht werden soll.'),
    ({}, 'Auswahl ändern', 'Bitte wählen, was sich ändern soll: die Kostenart, das Objekt oder beides.'),
    ({'cost_type': RIGHT}, 'Auswahl buchen', 'Nichts gebucht: 2 × schon gebucht. Gebuchtes ändert „Auswahl ändern“.'),
    ({'cost_type': WRONG}, 'Auswahl ändern', 'Nichts geändert: 2 × schon so gebucht.')])
def test_a_refused_selection_keeps_its_ticks(browser, wrong, changes, button, said):
    form = browser.get(f'{ALL}&search=Holm&id={wrong.open_id}').form(SELECTION)
    ticked = [str(tx) for tx in wrong.booked_ids[2:4]]
    sent = {'tx': ticked, **changes}
    if 'cost_type' in changes:
        sent['cost_type'] = str(wrong.cost_of[changes['cost_type']])
    page = browser.submit(form, sent, button=button)
    assert page.status == 400 and page.flash == (said, 'error') and rows(wrong.client, KINDS) == [(WRONG, 8)]
    again = page.form(SELECTION)
    assert sorted(box.value for box in again.named('tx') if box.checked) == sorted(sent['tx']) and len(again.named('tx')) == 9
    assert again.value('cost_type') == sent.get('cost_type', '') and f'id={wrong.open_id}' in again.value('back')


def test_the_tenants_are_named_when_they_are_left_out(browser, wrong):
    with contextlib.closing(open_client(wrong.client, 'test')) as db:
        wrong.db = db
        tenant(wrong)
        rents = [str(rent(wrong)) for _ in range(2)]
    form = browser.get(f'{ALL}&search=').form(SELECTION)
    page = browser.submit(form, {'tx': rents, 'cost_type': wrong.cost_of['Miete']}, button='Auswahl buchen')
    assert page.flash == ('Nichts gebucht: 2 × Zahlung von Mietern. Zahlungen von Mietern bitte beim Mietvertrag buchen, dort bekommen '
                          'sie ihren Monat.', 'error')


def test_who_may_only_read_cannot_tick(reader, wrong):  # noqa: F811
    page = reader.get(ALL).text
    assert 'name="tx"' not in page and 'Auswahl' not in page and 'Sichere Vorschläge buchen' not in page and markup_problems(page) == []
    assert reader.post(SELECTION, {'tx': '1', 'do': 'reopen'}).status == 403 and value(wrong.client, 'SELECT COUNT(*) FROM Bookings') == 8


def test_an_ignored_one_has_no_box(browser, wrong):
    with contextlib.closing(open_client(wrong.client, 'test')) as db:
        banking.ignore(db, wrong.open_id)
    page = browser.get(f'{ALL}&search=')
    assert len(page.form(SELECTION).named('tx')) == 8 and 'ignoriert' in page.plain()
    assert SELECTION not in browser.get('/transactions?year=all&status=ignored').text


def test_a_stranger_among_the_ticked_changes_nothing(browser, wrong):
    form = browser.get(f'{ALL}&search=').form(SELECTION)
    with contextlib.closing(open_client(wrong.client, 'test')) as db:
        db.execute('DELETE FROM BankTransactions WHERE ID = ?', (wrong.open_id,))
    page = browser.submit(form, {'tx': [box.value for box in form.named('tx')], 'cost_type': wrong.cost_of[RIGHT]}, button='Auswahl ändern')
    assert page.flash == ('Eine der Kontobewegungen gibt es nicht mehr. Bitte die Liste neu laden.', 'error') and rows(wrong.client, KINDS) == [(WRONG, 8)]


# ── all of one payee ─────────────────────────────────────────────────────────

def test_a_payment_says_how_the_others_of_its_payee_are_booked(browser, wrong):
    page = browser.get(f'/transactions?id={wrong.open_id}&year=2025&status=open&search=')
    assert 'Dieselbe Gegenseite 8 × Gartenpflege – alle zeigen' in page.plain() and markup_problems(page.text) == []
    page = browser.get(page.link('alle zeigen'))
    assert len(page.form(SELECTION).named('tx')) == 9 and f'value="{ACCOUNT}"' in page.text
    assert 'Dieselbe Gegenseite' not in page.plain()


def test_a_payee_without_an_account_goes_by_the_name(browser, wrong):
    with contextlib.closing(open_client(wrong.client, 'test')) as db:
        wrong.db = db
        cash, other = (wrong.paid('Karte', 'Baumarkt Holm', cents, '') for cents in (-900, -901))
        nobody = wrong.paid('Entgelt', '', -5, '')
        banking.ignore(db, other)
    assert 'Dieselbe Gegenseite 1 × ignoriert' in browser.get(f'/transactions?id={cash}&year=all&status=').plain()
    assert 'Dieselbe Gegenseite' not in browser.get(f'/transactions?id={nobody}&year=all&status=').plain()


def test_a_payment_that_was_put_right_stays_open_on_the_page(browser, wrong):
    page = browser.get(f'/transactions?id={wrong.booked_ids[2]}&year=all&status=')
    form = next(form for form in page.forms if form.splits)
    page = browser.submit(form, {'cost_type': [str(wrong.cost_of[RIGHT])]}, button='Buchen')
    assert page.flash == ('Geändert.', 'success') and f'id={wrong.booked_ids[2]}' in page.url
    assert 'Dieselbe Gegenseite 7 × Gartenpflege, 1 × offen' in page.plain()


# ── all safe ones ────────────────────────────────────────────────────────────

def _question(page) -> str:
    return re.search(r'data-confirm="([^"]*)"[^>]*>Sichere Vorschläge buchen<', page.text).group(1)


def test_the_question_before_a_mass_booking_says_what_it_will_do(browser, wrong):
    page = browser.get('/transactions?year=all&status=open')
    assert _question(page).endswith('mindestens 85 % erreicht? Zurzeit ist das: 1 × Gartenpflege.')
    page = browser.press(page, 'Sichere Vorschläge buchen')
    assert page.flash == ('1 Bewegungen gebucht (1 × Gartenpflege), 0 brauchen einen Blick.', 'success')


def test_the_question_says_when_nothing_is_sure(browser, wrong):
    with contextlib.closing(open_client(wrong.client, 'test')) as db:
        db.execute('DELETE FROM BookingRules')
    page = browser.get('/transactions?year=all&status=open')
    assert _question(page).endswith('Zurzeit ist kein Vorschlag sicher genug.')
    assert browser.press(page, 'Sichere Vorschläge buchen').flash[0] == '0 Bewegungen gebucht, 1 brauchen einen Blick.'


# ── rules ────────────────────────────────────────────────────────────────────

def test_a_learned_rule_that_was_changed_by_hand_is_kept(browser, wrong):
    """Otherwise a correction would take it away: no payment is booked the way it says."""
    rule = value(wrong.client, 'SELECT ID FROM BookingRules')
    form = browser.get(f'/transactions/rules?id={rule}').form('/transactions/rules/save')
    page = browser.submit(form, {'CostTypeID': wrong.cost_of[RIGHT]}, button='Speichern')
    assert page.flash == ('Gespeichert.', 'success') and 'von Hand' in page.plain()
    form = browser.get(f'{ALL}&search=').form(SELECTION)
    browser.submit(form, {'tx': [str(wrong.booked_ids[0])], 'cost_type': wrong.cost_of[SELDOM]}, button='Auswahl ändern')
    assert rows(wrong.client, 'SELECT ID, CostTypeID, IsLearned FROM BookingRules ORDER BY ID')[0] == (rule, wrong.cost_of[RIGHT], 0)
    question = _question(browser.get('/transactions?year=all&status=open'))
    assert question.endswith('Zurzeit ist das: 1 × Gebäudereinigung.')


def test_a_learned_rule_that_was_switched_off_does_not_come_back(browser, wrong):
    rule = value(wrong.client, 'SELECT ID FROM BookingRules')
    browser.submit(browser.get(f'/transactions/rules?id={rule}').form('/transactions/rules/save'), {'IsActive': False}, button='Speichern')
    form = browser.get(f'{ALL}&search=').form(SELECTION)
    browser.submit(form, {'tx': [str(wrong.open_id)], 'cost_type': wrong.cost_of[WRONG], 'property': str(wrong.flat)}, button='Auswahl buchen')
    assert rows(wrong.client, 'SELECT ID, IsActive FROM BookingRules') == [(rule, 0)]


def test_the_rule_of_a_lease_stays_learned(browser, wrong):
    with contextlib.closing(open_client(wrong.client, 'test')) as db:
        wrong.db = db
        rule = db.insert('BookingRules', {'Name': 'Amt', 'MatchIBAN': ACCOUNT, 'Direction': 'in', 'CostTypeID': wrong.cost_of['Miete'],
                                          'LeaseID': tenant(wrong), 'IsLearned': 1, 'HitCount': 3})
    browser.submit(browser.get(f'/transactions/rules?id={rule}').form('/transactions/rules/save'), {'Name': 'Sozialamt'}, button='Speichern')
    assert rows(wrong.client, f'SELECT Name, IsLearned, HitCount FROM BookingRules WHERE ID = {rule}') == [('Sozialamt', 1, 3)]


# ── the kinds of cost ────────────────────────────────────────────────────────

@pytest.mark.parametrize('address, name', [(ALL, 'cost_type'), ('/transactions/journal?year=all', 'cost_type'), ('/transactions/journal', 'CostTypeID'),
                                           ('/transactions/rules', 'CostTypeID')])
def test_the_kinds_of_cost_to_choose_from_stand_in_the_order_of_the_alphabet(browser, wrong, address, name):
    page = browser.get(address)
    names = [text for _, text, _ in next(form for form in page.forms if form.has(name)).named(name)[0].options][1:]
    assert len(names) > 30 and names == sorted(names, key=natural) and names[0].startswith('Antenne') and names[-1].startswith('Wasserversorgung')


# ── very long lists ──────────────────────────────────────────────────────────

def test_every_year_there_are_movements_of_can_be_chosen(browser, wrong):
    def years(page):
        return [text for text, _ in page.links if re.fullmatch(r'20\d\d', text)]
    this_year = datetime.date.today().year
    with contextlib.closing(open_client(wrong.client, 'test')) as db:
        db.execute("UPDATE BankTransactions SET BookingDate = ? || '-03-03' WHERE ID = ?", (str(this_year - 1), wrong.open_id))
        db.execute("UPDATE BankTransactions SET BookingDate = ? || '-03-03' WHERE ID <> ?", (str(this_year), wrong.open_id))
        assert years(browser.get(ALL)) == [str(this_year - back) for back in range(4)]
        db.execute("UPDATE BankTransactions SET BookingDate = ? || '-03-03' WHERE ID = ?", (str(this_year - 5), wrong.open_id))
    assert years(browser.get(ALL)) == years(browser.get('/documents')) == [str(this_year - back) for back in range(6)]
    page = browser.get(f'/transactions?year={this_year - 5}&status=')
    assert len(page.form(SELECTION).named('tx')) == 1
    with contextlib.closing(open_client(wrong.client, 'test')) as db:
        db.execute("UPDATE BankTransactions SET BookingDate = '1996-03-03' WHERE ID = ?", (wrong.open_id,))
    assert len(years(browser.get(ALL))) == 12, 'a wrong date in a statement does not fill the row'


def test_a_list_that_is_cut_says_so_and_all_of_it_can_be_booked(browser, wrong, monkeypatch):
    monkeypatch.setattr(pages_transactions, 'MAX_ROWS', 3)
    with contextlib.closing(open_client(wrong.client, 'test')) as db:
        wrong.db = db
        for month in (5, 6, 7):
            wrong.paid(day=f'2024-0{month}-05')
    page = browser.get(f'{ALL}&search=')
    assert 'Gezeigt sind 3 von 12.' in page.plain() and '12 Bewegungen, 4 offen' in page.plain() and len(page.form(SELECTION).named('tx')) == 3
    page = browser.get('/transactions?year=all&status=open')
    assert _question(page).endswith('Unter den ersten 3 offenen ist das zurzeit: 3 × Gartenpflege.')
    assert browser.press(page, 'Sichere Vorschläge buchen').flash[0].startswith('4 Bewegungen gebucht (4 × Gartenpflege)')
