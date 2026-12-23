# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Documents and payments, put together by hand and from either side.

The case behind it: gas is paid in monthly instalments and settled once a year, from July to June. So one bill
has a dozen payments; a contract or a tenancy agreement has as many as it runs months; and one payment may
have the offer, the bill and the receipt. Not all of that is found by itself, but all of it can be chosen.
"""
import contextlib
import html
import re
from html.parser import HTMLParser
from types import SimpleNamespace

import pytest

from tests.web_client import clean_state, flash, reader, rows, site, value, writer  # noqa: F401
from uimmo import banking, contacts, files, leases, money, properties, receipts
from uimmo.db import open_client
from uimmo.errors import NotFound, ValidationError
from uimmo.util import make_iban

GAS, GARDEN, OWN, TENANT = (make_iban('DE', f'99999999000000000{n}') for n in range(1, 5))
INSTALMENT, REST, TOTAL = -12000, -14640, 146640
MONTHS = [f'2024-{month:02d}-01' for month in range(8, 13)] + [f'2025-{month:02d}-01' for month in range(1, 7)]
PDF = b'%PDF-1.4 '


@contextlib.contextmanager
def opened(client_id):
    with contextlib.closing(open_client(client_id, 'test')) as db_:
        yield db_


@pytest.fixture
def gas(site):
    """A house with its account: eleven instalments for gas, the rest after the bill, and payments that have nothing to do
    with it, one of them of the same amount."""
    with opened(site.a) as db_:
        house = properties.save(db_, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Haus',
                                            'LandArea': 400.0, 'LivingArea': 200.0, 'Country': 'Deutschland', 'IsActive': 1})
        supplier = contacts.save(db_, None, {'ContactType': 'Company', 'Company': 'Stadtwerke Beispielstadt GmbH',
                                             'Country': 'Deutschland'}, [GAS])
        account = banking.save_account(db_, None, {'Name': 'Hauskonto', 'AccountType': 'Rent', 'IBAN': OWN})
        paid = [(day, INSTALMENT, 'Stadtwerke Beispielstadt GmbH', GAS, 'Abschlag Gas V-77120') for day in MONTHS]
        paid.append(('2025-07-21', REST, 'Stadtwerke Beispielstadt GmbH', GAS, 'Gasrechnung GA-2025-118'))
        paid += [('2025-03-01', INSTALMENT, 'Gartenbau Kahl', GARDEN, 'Hecke'), ('2025-03-03', 83000, 'Ida Brandt', TENANT, 'Miete')]
        banking.import_rows(db_, account, [{
            'BookingDate': day, 'ValueDate': day, 'AmountCents': cents, 'CounterpartyName': name, 'CounterpartyIBAN': iban,
            'Purpose': purpose, 'BankRef': f'{day}-{name}'} for day, cents, name, iban, purpose in paid])
        costs = {r['Code']: r['ID'] for r in db_.q('SELECT Code, ID FROM CostTypes')}
        bill, _ = files.store(db_, 'Documents', 'gas.pdf', PDF + b'gas', values={
            'DocumentTypes': 'energy', 'DocumentDate': '2025-07-07', 'Description': 'Gasrechnung 2024/25', 'AmountCents': TOTAL,
            'InvoiceNumber': 'GA-2025-118', 'ContactID': supplier, 'CostTypeID': costs['HEIZUNG'], 'PropertyID': house,
            'PeriodFrom': '2024-07-01', 'PeriodTo': '2025-06-30', 'Status': 'confirmed'})
        of_supplier = [r['ID'] for r in db_.q('SELECT ID FROM BankTransactions WHERE CounterpartyIBAN = ? ORDER BY BookingDate', (GAS,))]
        ids = {r['CounterpartyName']: r['ID'] for r in db_.q('SELECT ID, CounterpartyName FROM BankTransactions')}
    return SimpleNamespace(client=site.a, house=house, supplier=supplier, account=account, bill=bill, costs=costs, all=of_supplier,
                           instalments=of_supplier[:-1], rest=of_supplier[-1], garden=ids['Gartenbau Kahl'], rent=ids['Ida Brandt'])


def _store(client_id, name: str = 'scan.pdf', **values) -> int:
    with opened(client_id) as db_:
        return files.store(db_, 'Documents', name, PDF + name.encode(), values=values or None)[0]


def _linked(client_id, document: int) -> list:
    return [entity for _, entity in rows(client_id, 'SELECT EntityType, EntityID FROM DocumentLinks WHERE DocumentID = ? AND '
                                                    "EntityType = 'Transaction' ORDER BY EntityID", (document,))]


def _boxes(page: str, name: str) -> dict:
    """The boxes of a list: ``{ID: is it ticked}``, in the order of the page."""
    tags = re.findall(rf'<input[^>]*type="checkbox"[^>]*name="{name}"[^>]*>', page)
    return {int(re.search(r'value="(\d+)"', box).group(1)): ' checked' in box for box in tags}


def _picker(client, document: int, query: str = '') -> str:
    return client.get(f'/documents/movements?document={document}&year=all{query}').text


def _text(page: str) -> str:
    return ' '.join(html.unescape(re.sub(r'<[^>]*>', ' ', page)).split())


# ── the payments of a bill ───────────────────────────────────────────────────

def test_the_list_shows_what_fits_with_its_reasons(writer, gas):
    page = _picker(writer, gas.bill)
    assert set(_boxes(page, 'tx')) == set(gas.all) and not any(_boxes(page, 'tx').values())
    assert 'Bankverbindung' in page and 'Verwendungszweck nennt GA-2025-118' in page
    assert set(_boxes(_picker(writer, gas.bill, '&show=all'), 'tx')) == {*gas.all, gas.garden, gas.rent}


def test_a_year_of_instalments_is_put_to_its_bill_in_one_go(writer, gas):
    answer = writer.post('/documents/movements/link', {'document': gas.bill, 'tx': gas.all})
    page = writer.get(answer.header('Location'))
    assert flash(page) == ('12 Kontobewegungen verknüpft.', 'success')
    assert _linked(gas.client, gas.bill) == sorted(gas.all)
    assert value(gas.client, 'SELECT COUNT(*) FROM Bookings') == 0, 'linking books nothing'
    said = _text(page.text)
    assert f'12 Zahlungen {money.fmt(-TOTAL)}' in said and 'Laut Dokument' not in said, 'the sum is the amount: nothing to add'
    # they add up: nothing more is offered, and the bill waits for nothing
    assert 'Gleicher Betrag' not in said and 'Bar bezahlt' not in said
    assert not re.search('Gasrechnung', writer.get('/documents?status=unbooked&year=all&view=compact').text)
    assert 'status=booked' not in page.text and '🏦 12' in page.text


def test_a_bill_that_names_only_the_rest_says_so_beside_the_sum(writer, gas):
    """What most yearly bills print: "Nachzahlung 146,40 EUR". The payments of the year are another number, and both are right."""
    def said():
        return _text(writer.get(f'/documents?id={gas.bill}&year=all').text)
    with opened(gas.client) as db_:
        db_.update('Documents', gas.bill, {'AmountCents': -REST})
        receipts.attach(db_, gas.bill, [gas.rest])
        assert 'Laut Dokument' not in said() and '11 weitere Kontobewegungen passen' in said()
        receipts.attach(db_, gas.bill, gas.instalments)
    assert f'12 Zahlungen {money.fmt(-TOTAL)}' in said()
    assert f'Laut Dokument zu zahlen: {money.fmt(-REST)}. Diese Zahlung ist dabei.' in said()


def test_they_can_be_booked_in_the_same_step(writer, gas):
    page = _picker(writer, gas.bill)
    chosen = {name: re.search(rf'<select name="{name}">.*?</select>', page, re.S).group(0) for name in ('CostTypeID', 'PropertyID')}
    assert f'value="{gas.costs["HEIZUNG"]}" selected' in chosen['CostTypeID'] and f'value="{gas.house}" selected' in chosen['PropertyID']
    answer = writer.post('/documents/movements/link', {'document': gas.bill, 'tx': gas.all, 'book': '1',
                                                       'CostTypeID': gas.costs['HEIZUNG'], 'PropertyID': gas.house})
    assert flash(writer.get(answer.header('Location')))[0] == '12 Kontobewegungen verknüpft, 12 gebucht.'
    booked = rows(gas.client, 'SELECT AmountCents, CostTypeID, PropertyID, ContactID, PeriodFrom, PeriodTo, Source FROM Bookings '
                              'ORDER BY BookingDate')
    # nothing says which days an instalment is for: it counts for the day it was paid
    assert booked == [(cents, gas.costs['HEIZUNG'], gas.house, gas.supplier, None, None, 'document')
                      for cents in [INSTALMENT] * 11 + [REST]]
    assert value(gas.client, "SELECT COUNT(*) FROM BankTransactions WHERE Status = 'booked'") == 12


def test_what_is_booked_already_stays_as_it_is(writer, gas):
    with opened(gas.client) as db_:
        banking.book(db_, gas.instalments[0], [{'AmountCents': INSTALMENT, 'CostTypeID': gas.costs['WASSER'], 'Text': 'von Hand'}])
    answer = writer.post('/documents/movements/link', {'document': gas.bill, 'tx': gas.instalments[:3], 'book': '1',
                                                       'CostTypeID': gas.costs['HEIZUNG'], 'PropertyID': gas.house})
    assert flash(writer.get(answer.header('Location')))[0] == '3 Kontobewegungen verknüpft, 2 gebucht.'
    assert rows(gas.client, 'SELECT CostTypeID, Text FROM Bookings WHERE TransactionID = ?', (gas.instalments[0],)) \
        == [(gas.costs['WASSER'], 'von Hand')]


def test_linked_ones_are_marked_and_the_rest_can_follow_later(writer, gas):
    writer.post('/documents/movements/link', {'document': gas.bill, 'tx': gas.instalments[:2]})
    page = _picker(writer, gas.bill)
    assert set(_boxes(page, 'tx')) == set(gas.all[2:]) and 'zugeordnete (2)' in _text(page) and 'passende (10)' in _text(page)
    shown = _picker(writer, gas.bill, '&show=linked')
    assert not _boxes(shown, 'tx') and shown.count('schon zugeordnet') >= 2
    answer = writer.post('/documents/movements/link', {'document': gas.bill, 'tx': [gas.instalments[0], gas.rest]})
    assert flash(writer.get(answer.header('Location')))[0] == 'Verknüpft.', 'only one of the two is new'
    assert len(_linked(gas.client, gas.bill)) == 3


def test_a_payment_that_does_not_fit_can_be_chosen_too(writer, gas):
    """The bank account is another one, the name is another one: the user knows better."""
    answer = writer.post('/documents/movements/link', {'document': gas.bill, 'tx': [gas.garden]})
    assert answer.status == 303 and _linked(gas.client, gas.bill) == [gas.garden]


def test_the_filters_of_the_list_keep_the_document(writer, gas):
    page = _picker(writer, gas.bill, '&show=all')
    links = [html.unescape(href) for href in re.findall(r'<a class="pill[^"]*" href="([^"]*)"|<a href="([^"]*)" class="pill', page)
             for href in href if href]
    assert len(links) >= 6 and all(f'document={gas.bill}' in href for href in links)
    forms = [form for form in re.findall(r'<form[^>]*method="get".*?</form>', page, re.S) if 'name="search"' in form]
    assert len(forms) == 1 and f'name="document" value="{gas.bill}"' in forms[0]
    found = _boxes(writer.get(f'/documents/movements?document={gas.bill}&year=all&show=all&search=Hecke').text, 'tx')
    assert set(found) == {gas.garden}
    assert set(_boxes(writer.get(f'/documents/movements?document={gas.bill}&year=2024').text, 'tx')) == set(gas.instalments[:5])
    assert list(_boxes(_picker(writer, gas.bill, '&sort=datum'), 'tx')) == gas.all
    assert list(_boxes(_picker(writer, gas.bill, '&sort=-datum'), 'tx')) == gas.all[::-1]


def test_ticks_survive_a_refusal(writer, gas):
    back = f'/documents/movements?document={gas.bill}&year=all&show=all'
    answer = writer.post('/documents/movements/link', {'document': gas.bill, 'tx': [gas.garden, gas.rest], 'book': '1',
                                                       'CostTypeID': '', 'PropertyID': '', 'back': back})
    assert (answer.status, flash(answer)[0]) == (400, 'Zum Buchen bitte eine Kostenart wählen.')
    ticked = {tx for tx, on in _boxes(answer.text, 'tx').items() if on}
    assert ticked == {gas.garden, gas.rest} and _linked(gas.client, gas.bill) == []


@pytest.mark.parametrize('ticked, said', [
    ([], 'Bitte mindestens eine Kontobewegung ankreuzen.'), (['x'], 'Bitte mindestens eine Kontobewegung ankreuzen.'),
    (['1', '4711'], 'Eine der Kontobewegungen gibt es nicht mehr. Bitte die Liste neu laden.')])
def test_nothing_or_something_unknown_changes_nothing(writer, gas, ticked, said):
    answer = writer.post('/documents/movements/link', {'document': gas.bill, 'tx': ticked})
    assert (answer.status, flash(answer)) == (400, (said, 'error')) and _linked(gas.client, gas.bill) == []


def test_unknown_documents_and_other_roles(writer, reader, gas):
    assert writer.get('/documents/movements?document=4711').status == 404
    assert writer.post('/documents/movements/link', {'document': 4711, 'tx': [gas.rest]}).status == 404
    assert writer.get('/documents/movements').status == 303 and writer.get('/documents/choose').status == 303
    page = _picker(reader, gas.bill)
    assert 'GA-2025-118' in page and not _boxes(page, 'tx') and '/documents/movements/link' not in page
    assert reader.post('/documents/movements/link', {'document': gas.bill, 'tx': [gas.rest]}).status == 403
    assert _linked(gas.client, gas.bill) == []


def test_a_link_can_be_taken_back_one_by_one(writer, gas):
    writer.post('/documents/movements/link', {'document': gas.bill, 'tx': gas.all})
    page = writer.get(f'/documents?id={gas.bill}&year=all').text
    assert page.count('data-post="/files/unlink"') == 12
    writer.post('/files/unlink', {'kind': 'Documents', 'id': gas.bill, 'link_type': 'Transaction', 'link_id': gas.rest})
    assert _linked(gas.client, gas.bill) == sorted(gas.instalments)


def test_a_long_row_of_payments_is_cut_on_the_page_of_the_document(writer, gas):
    with opened(gas.client) as db_:
        more = [db_.insert('BankTransactions', {'BankAccountID': gas.account, 'BookingDate': f'2023-{n:02d}-01', 'AmountCents': -5000,
                                                'CounterpartyName': 'Stadtwerke', 'DedupKey': f'old{n}'}) for n in range(1, 4)]
    # a year of monthly payments and the rest at its end is the usual case and stands there whole
    writer.post('/documents/movements/link', {'document': gas.bill, 'tx': [*gas.all, more[0]]})
    page = writer.get(f'/documents?id={gas.bill}&year=all').text
    assert page.count('data-post="/files/unlink"') == 13 and 'weitere</a>' not in page and '13 Zahlungen' in page
    writer.post('/documents/movements/link', {'document': gas.bill, 'tx': more[1:]})
    page = writer.get(f'/documents?id={gas.bill}&year=all').text
    assert page.count('data-post="/files/unlink"') == 13 and '… und 2 weitere</a>' in page and '15 Zahlungen' in page
    assert _picker(writer, gas.bill, '&show=linked').count('✓') == 15


# ── what a bill says beside its amount ───────────────────────────────────────

def _bill(gas, **values) -> int:
    return _store(gas.client, 'bill.pdf', **{'DocumentTypes': 'invoice', 'DocumentDate': '2025-07-10', 'Description': 'Wartung',
                                             'AmountCents': -REST, 'LaborCents': 9000, 'CostTypeID': gas.costs['HEIZUNG'],
                                             'PropertyID': gas.house, 'Status': 'confirmed', **values})


def _attach(gas, document: int, ticked: list) -> list:
    with opened(gas.client) as db_:
        receipts.attach(db_, document, ticked, receipts.booked_as(db_, dict(db_.get('Documents', document))))
    marks = ', '.join('?' for _ in ticked)
    return rows(gas.client, f'SELECT AmountCents, LaborCents, PeriodFrom, PeriodTo, Text FROM Bookings WHERE TransactionID IN ({marks}) '
                            'ORDER BY BookingDate', tuple(ticked))


def test_the_one_payment_of_the_amount_gets_period_and_labour(gas):
    document = _bill(gas, PeriodFrom='2025-07-01', PeriodTo='2025-07-31')
    assert _attach(gas, document, [gas.rest]) == [(REST, 9000, '2025-07-01', '2025-07-31', 'Wartung')]


def test_two_halves_share_the_labour_to_the_cent(gas):
    document = _bill(gas, AmountCents=24000, LaborCents=10001, PeriodFrom='2025-01-01', PeriodTo='2025-12-31')
    assert _attach(gas, document, gas.instalments[5:7]) == [
        (INSTALMENT, 5001, '2025-01-01', '2025-12-31', 'Wartung'), (INSTALMENT, 5000, '2025-01-01', '2025-12-31', 'Wartung')]


def test_payments_that_do_not_add_up_get_neither(gas):
    document = _bill(gas, AmountCents=99900, PeriodFrom='2025-01-01', PeriodTo='2025-12-31')
    assert _attach(gas, document, gas.instalments[5:7]) == [(INSTALMENT, 0, None, None, 'Abschlag Gas V-77120')] * 2


def test_a_booked_period_over_the_turn_of_the_year_is_mentioned(writer, gas):
    document = _bill(gas, PeriodFrom='2024-07-01', PeriodTo='2025-06-30')
    answer = writer.post('/documents/movements/link', {'document': document, 'tx': [gas.rest], 'book': '1',
                                                       'CostTypeID': gas.costs['HEIZUNG'], 'PropertyID': gas.house})
    said = flash(writer.get(answer.header('Location')))[0]
    assert said.startswith('Verknüpft und gebucht. Der Zeitraum reicht über den Jahreswechsel') and 'teilen' in said


def test_one_click_still_links_and_books_the_payment_that_matches(writer, gas):
    document = _bill(gas, InvoiceNumber='GA-2025-118')
    page = writer.get(f'/documents?id={document}&year=all').text
    assert 'Gleicher Betrag' in page and 'Verknüpfen und buchen' in page
    answer = writer.post('/documents/book', {'id': document, 'tx': gas.rest, 'back': f'/documents?id={document}'})
    assert flash(writer.get(answer.header('Location'))) == ('Verknüpft und gebucht.', 'success')
    assert rows(gas.client, 'SELECT AmountCents, CostTypeID FROM Bookings') == [(REST, gas.costs['HEIZUNG'])]


def test_without_a_cost_type_the_message_says_where_to_choose_it(writer, gas):
    document = _bill(gas, CostTypeID=None, InvoiceNumber='GA-2025-118')
    answer = writer.post('/documents/book', {'id': document, 'tx': gas.rest})
    assert flash(writer.get(answer.header('Location')))[0] == 'Am Dokument fehlt die Kostenart. Bitte oben wählen und speichern.'
    assert _linked(gas.client, document) == []


# ── contracts and statements ─────────────────────────────────────────────────

def test_a_contract_has_many_payments_and_waits_for_none(writer, gas):
    """In the end it is a standing bill."""
    contract = _store(gas.client, 'vertrag.pdf', DocumentTypes='contract', DocumentDate='2020-02-01', Description='Gasvertrag',
                      ContactID=gas.supplier, InvoiceNumber='V-77120', Status='confirmed')
    page = writer.get(f'/documents?id={contract}&year=all').text
    assert '12 Kontobewegungen passen nach Bankverbindung, Nummer oder Name.' in _text(page) and 'Bar bezahlt' not in page
    assert set(_boxes(_picker(writer, contract), 'tx')) == set(gas.all)
    writer.post('/documents/movements/link', {'document': contract, 'tx': gas.all})
    writer.post('/documents/movements/link', {'document': gas.bill, 'tx': gas.all})
    assert _linked(gas.client, contract) == _linked(gas.client, gas.bill) == sorted(gas.all)
    assert 'Laut Dokument' not in writer.get(f'/documents?id={contract}&year=all').text


@pytest.fixture
def lease(gas):
    with opened(gas.client) as db_:
        flat = properties.save(db_, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': gas.house,
                                           'Abbreviation': 'Haus-A', 'LivingArea': 100.0, 'IsActive': 1})
        tenant = contacts.save(db_, None, {'ContactType': 'Person', 'FirstName': 'Ida', 'LastName': 'Brandt', 'Country': 'Deutschland'},
                               [TENANT])
        lease_id = leases.save(db_, None, {'PropertyID': flat, 'StartDate': '2024-01-01'}, [tenant])
        paper, _ = files.store(db_, 'Documents', 'miete.pdf', PDF + b'lease', links=[('Lease', lease_id)], values={
            'DocumentTypes': 'lease', 'DocumentDate': '2023-12-01', 'Description': 'Mietvertrag Brandt', 'Status': 'confirmed'})
    return SimpleNamespace(id=lease_id, flat=flat, tenant=tenant, paper=paper)


def test_a_tenancy_agreement_finds_its_rents_and_can_be_put_to_them(writer, gas, lease):
    assert set(_boxes(_picker(writer, lease.paper), 'tx')) == {gas.rent}
    page = _picker(writer, lease.paper)
    assert 'name="CostTypeID"' not in page, 'a rent is booked at the movement, with its month'
    answer = writer.post('/documents/movements/link', {'document': lease.paper, 'tx': [gas.rent], 'book': '1',
                                                       'CostTypeID': gas.costs['MIETE'], 'PropertyID': ''})
    assert answer.status == 400 and 'nicht am Vertrag' in flash(answer)[0] and _linked(gas.client, lease.paper) == []
    writer.post('/documents/movements/link', {'document': lease.paper, 'tx': [gas.rent]})
    assert _linked(gas.client, lease.paper) == [gas.rent]


def test_a_tenancy_agreement_shows_what_was_booked_to_its_lease(writer, gas, lease):
    """Nobody has to link sixty rents by hand to see them."""
    page = writer.get(f'/documents?id={lease.paper}&year=all').text
    assert 'Über den Mietvertrag gehören schon dazu' not in page
    with opened(gas.client) as db_:
        banking.book(db_, gas.rent, [{'AmountCents': 83000, 'CostTypeID': gas.costs['MIETE'], 'LeaseID': lease.id}])
    page = writer.get(f'/documents?id={lease.paper}&year=all').text
    assert 'Über den Mietvertrag gehören schon dazu: 1 Buchung, zusammen 830,00 €' in _text(page)
    link = html.unescape(re.search(r'href="(/transactions/journal\?lease=[^"]*)"', page).group(1))
    assert '830,00' in writer.get(link).text


def test_a_statement_for_a_tenant_is_put_to_the_payment_on_it(writer, gas, lease):
    statement = _store(gas.client, 'nka.pdf', DocumentTypes='operating_statement', DocumentDate='2025-02-20', AmountCents=83000,
                       Description='Nebenkosten 2024', ContactID=lease.tenant, PropertyID=lease.flat, Status='confirmed')
    page = _picker(writer, statement)
    assert set(_boxes(page, 'tx')) == {gas.rent}
    assert f'value="{gas.costs["BK_ABRECHNUNG"]}" selected' in page
    writer.post('/documents/movements/link', {'document': statement, 'tx': [gas.rent], 'book': '1',
                                              'CostTypeID': gas.costs['BK_ABRECHNUNG'], 'PropertyID': lease.flat})
    assert rows(gas.client, 'SELECT AmountCents, CostTypeID, PropertyID, ContactID FROM Bookings') \
        == [(83000, gas.costs['BK_ABRECHNUNG'], lease.flat, lease.tenant)]


def test_a_plan_can_be_put_to_a_payment_but_is_not_booked_by(writer, gas):
    plan = _store(gas.client, 'plan.pdf', DocumentTypes='plans', Description='Grundriss')
    page = _picker(writer, plan)
    assert set(_boxes(page, 'tx')) == {*gas.all, gas.garden, gas.rent} and 'name="CostTypeID"' not in page
    writer.post('/documents/movements/link', {'document': plan, 'tx': [gas.garden]})
    assert _linked(gas.client, plan) == [gas.garden]


# ── who is paid ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize('payee, paid, same', [
    ('Stadt Beispielstadt', 'Stadt Beispielstadt Stadtkasse', True), ('Stadt Beispielstadt', 'Jobcenter Beispielstadt', False),
    ('Stadt Beispielstadt', 'Stadtwerke Beispielstadt GmbH', False), ('Gemeinde Neudorf', 'Gemeinde Altdorf', False),
    ('Stadtwerke Beispielstadt GmbH', 'STADTWERKE BEISPIELSTADT ENERGIE UND WASSER', True),
    ('Gartenbau Grünwerk', 'Grünwerk GmbH', True), ('Gartenbau Grünwerk', 'Gartenbau Kahl', False),
    ('Rainer Brandt Schornsteinfegermeister', 'Brandt, Rainer', True), ('Rainer Brandt Schornsteinfegermeister', 'Ida Brandt', False),
    ('Stadt', 'Stadt Beispielstadt', False), ('', 'Gartenbau Kahl', False), ('Gartenbau Kahl', '', False)])
def test_a_payee_is_told_by_the_whole_name(gas, payee, paid, same):
    """One shared word may be the place or the trade: the notice of a town fitted the payments of its job centre."""
    bill = _store(gas.client, 'bescheid.pdf', DocumentTypes='notice', DocumentDate='2025-01-10', CounterpartyName=payee)
    with opened(gas.client) as db_:
        found = receipts.Payee(db_, db_.get('Documents', bill)).reasons(
            {'AmountCents': -100, 'CounterpartyIBAN': '', 'CounterpartyName': paid, 'Purpose': ''})
    assert found == (['Name'] if same else [])


def test_two_people_of_one_surname_are_told_apart(gas, lease):
    """A surname is enough as long as only one contact has it."""
    def names(*payers):
        with opened(gas.client) as db_:
            payee = receipts.Payee(db_, db_.get('Documents', lease.paper))
            return [payee.reasons({'AmountCents': 1, 'CounterpartyIBAN': '', 'CounterpartyName': name, 'Purpose': ''}) for name in payers]
    assert names('Brandt', 'Ida Brandt', 'Kai Brandt', 'Ida Mai') == [['Name'], ['Name'], ['Name'], []]
    with opened(gas.client) as db_:
        contacts.save(db_, None, {'ContactType': 'Person', 'FirstName': 'Kai', 'LastName': 'Brandt', 'Country': 'Deutschland'}, [])
    assert names('Brandt', 'Ida Brandt', 'Kai Brandt', 'Ida Mai') == [[], ['Name'], [], []]


def test_what_is_booked_as_another_cost_belongs_to_another_bill(writer, gas):
    """Water and gas from one supplier, with one bank account: what is booked as water is no instalment of the gas bill. It
    stands under "alle", and what names the bill fits however it was booked."""
    with opened(gas.client) as db_:
        for tx, code in [(gas.instalments[0], 'WASSER'), (gas.instalments[1], 'WASSER'), (gas.instalments[2], 'HEIZUNG'), (gas.rest, 'WASSER')]:
            cents = db_.get('BankTransactions', tx)['AmountCents']
            banking.book(db_, tx, [{'AmountCents': cents, 'CostTypeID': gas.costs[code]}])
        assert set(receipts.movements_for(db_, db_.get('Documents', gas.bill))) == {*gas.instalments[2:], gas.rest}
        found = receipts.documents_for(db_, 'Transaction', gas.instalments[0])
        assert [match['doc']['ID'] for match in found] == []
        # without a cost type of its own a paper says nothing about it
        db_.update('Documents', gas.bill, {'CostTypeID': None})
        assert set(receipts.movements_for(db_, db_.get('Documents', gas.bill))) == set(gas.all)
    assert set(_boxes(_picker(writer, gas.bill, '&show=all'), 'tx')) == {*gas.all, gas.garden, gas.rent}


# ── several documents at one payment ─────────────────────────────────────────

@pytest.fixture
def papers(gas):
    """The offer, the bill and the receipt for the same hedge, and a paper of somebody else."""
    common = {'CounterpartyName': 'Gartenbau Kahl', 'DocumentDate': '2025-02-25', 'Status': 'confirmed'}
    return [_store(gas.client, 'a.pdf', DocumentTypes='contract', Description='Angebot Hecke', **common),
            _store(gas.client, 'b.pdf', DocumentTypes='invoice', Description='Rechnung Hecke', AmountCents=-INSTALMENT, **common),
            _store(gas.client, 'c.pdf', DocumentTypes='receipt', Description='Quittung Hecke', AmountCents=-INSTALMENT, **common),
            _store(gas.client, 'd.pdf', DocumentTypes='plans', Description='Gartenplan', DocumentDate='2025-02-25')]


def test_a_payment_takes_three_documents_in_one_go(writer, gas, papers):
    address = f'/transactions?id={gas.garden}&year=all'
    page = writer.get(address).text
    assert set(_boxes(page, 'id')) == set(papers[:3]), 'the plan names nobody'
    answer = writer.post('/files/link', {'kind': 'Documents', 'id': papers[:3], 'link_type': 'Transaction', 'link_id': gas.garden,
                                         'back': address})
    page = writer.get(answer.header('Location'))
    assert flash(page) == ('3 Dokumente verknüpft.', 'success')
    assert rows(gas.client, 'SELECT DocumentID, EntityID FROM DocumentLinks ORDER BY DocumentID') == [(paper, gas.garden) for paper in papers[:3]]
    for name in ('Angebot Hecke', 'Rechnung Hecke', 'Quittung Hecke'):
        assert name in page.text
    assert '📎 3' in page.text and 'title="3 Dokumente"' in page.text, 'the row of the list only counts them'
    assert not _boxes(page.text, 'id'), 'nothing is offered twice'


def test_any_document_can_be_chosen_for_a_payment(writer, gas, papers):
    page = writer.get(f'/documents/choose?transaction={gas.garden}&year=all').text
    found = list(_boxes(page, 'id'))
    assert set(found) == {*papers, gas.bill} and set(found[:3]) == set(papers[:3]), 'what fits comes first'
    assert f'transaction={gas.garden}' in html.unescape(re.search(r'<a[^>]*class="pill"[^>]*>|<a[^>]*href="[^"]*"[^>]*pill[^>]*>', page).group(0))
    assert set(_boxes(writer.get(f'/documents/choose?transaction={gas.garden}&year=all&search=Gartenplan').text, 'id')) == {papers[3]}
    back = f'/transactions?id={gas.garden}&year=all'
    answer = writer.post('/files/link', {'kind': 'Documents', 'id': [papers[3], papers[1]], 'link_type': 'Transaction',
                                         'link_id': gas.garden, 'back': back})
    assert answer.header('Location') == back and flash(writer.get(back))[0] == '2 Dokumente verknüpft.'
    assert set(_boxes(writer.get(f'/documents/choose?transaction={gas.garden}&year=all').text, 'id')) == {papers[0], papers[2], gas.bill}


def test_all_or_none_of_the_documents(writer, gas, papers):
    link = {'kind': 'Documents', 'link_type': 'Transaction', 'link_id': gas.garden, 'back': '/transactions'}
    assert writer.post('/files/link', {**link, 'id': [papers[0], 4711]}).status == 404
    writer.post('/files/link', {**link, 'id': []})
    assert flash(writer.get('/transactions')) == ('Bitte mindestens ein Dokument ankreuzen.', 'error')
    assert value(gas.client, 'SELECT COUNT(*) FROM DocumentLinks') == 0


def test_an_instalment_finds_its_yearly_bill_and_the_contract(gas):
    """From the side of the payment: the amounts differ, the payee is the same."""
    contract = _store(gas.client, 'vertrag.pdf', DocumentTypes='contract', DocumentDate='2020-02-01', ContactID=gas.supplier)
    with opened(gas.client) as db_:
        found = receipts.documents_for(db_, 'Transaction', gas.instalments[3])
        assert {match['doc']['ID'] for match in found} == {gas.bill, contract} and all(match['score'] == 0 for match in found)
        assert receipts.documents_for(db_, 'Transaction', gas.rent) == []


def test_a_reader_sees_the_documents_and_chooses_none(reader, gas, papers):
    assert not _boxes(reader.get(f'/transactions?id={gas.garden}&year=all').text, 'id')
    page = reader.get(f'/documents/choose?transaction={gas.garden}&year=all').text
    assert 'Rechnung Hecke' in page and not _boxes(page, 'id') and 'Auswahl verknüpfen' not in page


# ── paid without an account ──────────────────────────────────────────────────

BON = {'DocumentTypes': 'receipt', 'DocumentDate': '2025-03-14', 'Description': 'Dübel und Spachtel', 'AmountCents': 2849,
       'LaborCents': 0, 'Status': 'confirmed'}


def test_a_receipt_paid_in_cash_becomes_a_booking_with_one_click(writer, gas):
    document = _store(gas.client, 'bon.pdf', **BON, CostTypeID=gas.costs['INSTANDHALTUNG'], PropertyID=gas.house)
    assert 'Bar bezahlt: buchen' in writer.get(f'/documents?id={document}&year=all').text
    answer = writer.post('/documents/cash', {'id': document, 'back': f'/documents?id={document}&year=all'})
    page = writer.get(answer.header('Location'))
    assert flash(page) == (f'Als Barzahlung gebucht: {money.fmt(-2849)} am 14.03.2025. Ändern lässt sich das im Journal.', 'success')
    assert rows(gas.client, 'SELECT TransactionID, BookingDate, AmountCents, CostTypeID, PropertyID, Text FROM Bookings') \
        == [(None, '2025-03-14', -2849, gas.costs['INSTANDHALTUNG'], gas.house, 'Dübel und Spachtel')]
    assert 'Bar bezahlt: buchen' not in page.text and 'ohne Konto' in page.text and '🏦' in page.text
    assert 'Dübel' not in writer.get('/documents?status=unbooked&year=all&view=compact').text
    booking = value(gas.client, 'SELECT ID FROM Bookings')
    journal = writer.get(f'/transactions/journal?id={booking}&year=all').text
    assert 'Dübel und Spachtel' in journal and '📎' in journal and f'/documents?id={document}' in journal


def test_a_deleted_cash_booking_leaves_the_receipt_waiting_again(writer, gas):
    document = _store(gas.client, 'bon.pdf', **BON, CostTypeID=gas.costs['INSTANDHALTUNG'])
    writer.post('/documents/cash', {'id': document})
    writer.post('/transactions/journal/delete', {'id': value(gas.client, 'SELECT ID FROM Bookings')})
    assert rows(gas.client, 'SELECT * FROM DocumentLinks') == []
    assert 'Dübel' in writer.get('/documents?status=unbooked&year=all&view=compact').text


def test_cash_needs_an_amount_and_a_cost_type(writer, gas):
    for missing, said in (({'AmountCents': None}, 'Für die Barzahlung fehlt der Betrag. Bitte oben eintragen und speichern.'),
                          ({}, 'Am Dokument fehlt die Kostenart. Bitte oben wählen und speichern.')):
        document = _store(gas.client, f'bon{len(missing)}.pdf', **{**BON, **missing},
                          **({'CostTypeID': gas.costs['INSTANDHALTUNG']} if missing else {}))
        answer = writer.post('/documents/cash', {'id': document, 'back': f'/documents?id={document}&year=all'})
        assert flash(writer.get(answer.header('Location'))) == (said, 'error')
    assert value(gas.client, 'SELECT COUNT(*) FROM Bookings') == 0


def test_a_credit_paid_out_in_cash_is_an_income(gas):
    document = _store(gas.client, 'bon.pdf', **BON, CostTypeID=gas.costs['SONSTIGE_EINNAHME'])
    with opened(gas.client) as db_:
        booking = db_.get('Bookings', receipts.pay_in_cash(db_, document))
        assert booking['AmountCents'] == 2849


def test_a_booking_in_the_journal_takes_documents_too(writer, gas, papers):
    with opened(gas.client) as db_:
        booking = banking.save_manual_booking(db_, None, {
            'BookingDate': '2025-02-26', 'AmountCents': INSTALMENT, 'CostTypeID': gas.costs['GARTENPFLEGE'], 'PropertyID': gas.house,
            'ContactID': None, 'LeaseID': None, 'PeriodFrom': None, 'PeriodTo': None, 'Text': 'Hecke', 'LaborCents': 0})
    assert set(_boxes(writer.get(f'/documents/choose?booking={booking}&year=all').text, 'id')) == {*papers, gas.bill}
    back = f'/transactions/journal?id={booking}&year=all'
    writer.post('/files/link', {'kind': 'Documents', 'id': papers[1:3], 'link_type': 'Booking', 'link_id': booking, 'back': back})
    page = writer.get(back).text
    assert '📎 2' in page and 'Rechnung Hecke' in page and 'Quittung Hecke' in page
    with opened(gas.client) as db_:
        assert [p['EntityType'] for p in receipts.payments_of(db_, papers[1])] == ['Booking']


def test_the_booking_of_a_movement_has_its_documents_there(gas, papers):
    """Otherwise the same payment would have two lists of documents."""
    with opened(gas.client) as db_:
        banking.book(db_, gas.garden, [{'AmountCents': INSTALMENT, 'CostTypeID': gas.costs['GARTENPFLEGE']}])
        booking = db_.val('SELECT ID FROM Bookings')
        with pytest.raises(ValidationError, match='gehört zu einer Kontobewegung'):
            files.add_link(db_, 'Documents', papers[1], 'Booking', booking)
        with pytest.raises(NotFound):
            receipts.payment(db_, 'Booking', booking)
        with pytest.raises(NotFound):
            receipts.payment(db_, 'Booking', 4711)


# ── operated by a program ───────────────────────────────────────────────

class Controls(HTMLParser):
    """The controls of a page that have no name for whoever does not see what stands beside them."""

    def __init__(self, page: str):
        super().__init__()
        self.labels, self.button, self.nameless = 0, None, []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'label':
            self.labels += 1
        elif tag == 'button':
            self.button = [attrs, '']
        elif tag in ('input', 'select', 'textarea') and attrs.get('type') != 'hidden' and not self.labels \
                and not attrs.get('aria-label') and not attrs.get('title'):
            self.nameless.append((tag, attrs.get('name')))

    def handle_endtag(self, tag):
        if tag == 'label':
            self.labels -= 1
        elif tag == 'button':
            attrs, text = self.button
            # a title explains a button; programs that take it for the name would not find what is written on it
            if attrs.get('aria-label', '' if attrs.get('title') else text).strip() == '' \
                    or len(text) > 1 and attrs.get('aria-label', text) != text:
                self.nameless.append((tag, text))
            self.button = None

    def handle_data(self, data):
        if self.button:
            self.button[1] += data


def test_every_control_has_a_name_where_documents_and_payments_meet(writer, gas, lease, papers):
    with opened(gas.client) as db_:
        cash = receipts.pay_in_cash(db_, _store(gas.client, 'bon.pdf', **BON, CostTypeID=gas.costs['INSTANDHALTUNG']))
        receipts.attach(db_, gas.bill, gas.all[:3])
    for address in ('/documents?year=all', f'/documents?id={gas.bill}&year=all', f'/documents?id={papers[1]}&year=all',
                    f'/documents/movements?document={gas.bill}&year=all&show=all', f'/documents/choose?transaction={gas.garden}&year=all',
                    f'/transactions?id={gas.all[0]}&year=all', f'/transactions?id={gas.garden}&year=all',
                    f'/transactions/journal?id={cash}&year=all'):
        assert Controls(writer.get(address).text).nameless == [], address
