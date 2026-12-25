# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""A tenancy agreement among the documents once its lease is there.

Found by the owner of a stock: the reader had missed one part of the rent and said that the sum was wrong - at a
place where nothing could be typed. What the contract says is held by its lease, so the box beside the paper is a
form of that lease now: its values, under each what the contract says, and whether they add up to the rent it names.

The same document showed its deposit as the amount to pay. An early version took the largest number of a contract
for one; the form hides that column since, and so must everything else.
"""
import contextlib
import html
import json
import re

import pytest

from tests.test_contract_to_lease import _lease, plain
from tests.test_document_groups import _movement
from tests.test_lease_from_document import CONTRACT, _field, _stock
from tests.web_client import clean_state, flash, reader, rows, site, value, writer  # noqa: F401
from uimmo import files, leases, receipts
from uimmo.db import open_client

#: a part of the rent is lost in the scan: 540 + 95 + 35 = 670
SCANNED = (CONTRACT.replace('Grundmiete 700,00 EUR', 'Grundmiete: 540 € |').replace('Betriebskostenvorauszahlung 150,00 EUR', 'Betriebskosten: 95 € i|')
           .replace('Heizkostenvorauszahlung 90,00 EUR', 'Für den Anschluss: 3S C').replace('940,00', '670,00').replace('2.100,00', '1.080,00'))
RENT = {'ColdRentCents': '540,00', 'OperatingAdvanceCents': '95,00', 'Persons': '2', 'DepositCents': '1.080,00', 'Reference': 'MV-2024-01'}
TITLE = 'Mietvertrag: gelesene Angaben'
SAVE = 'Im Mietvertrag speichern'


def linked(client, site, text=SCANNED, **changes) -> dict:
    """The stock of ``_stock`` with the lease made from its contract."""
    ids = _stock(site.a, text)
    ids['lease'] = _lease(client, ids, document=ids['doc'], **{**RENT, **changes})
    return ids


def address(ids) -> str:
    return f"/documents?id={ids['doc']}&year=all"


def box(page: str) -> str:
    """The box of the page with what was read from the contract."""
    found = re.search(rf'<div[^>]*><h2>{TITLE}</h2>.*?(?=<div[^>]*><h2>|$)', page, re.S)
    assert found, 'no box'
    return found.group(0)


def fields(page: str) -> dict:
    """The form of the lease in it, as a browser sends it."""
    sent = {}
    for found in re.findall(r'<input[^>]*>', box(page)):
        name, shown = re.search(r'name="([^"]*)"', found), re.search(r'value="([^"]*)"', found)
        if name:
            sent[name.group(1)] = html.unescape(shown.group(1)) if shown else ''
    return sent


def put(client, ids, page=None, **changes):
    """Change fields of the box and save it."""
    form = fields(page or client.get(address(ids)).text)
    unknown = [name for name in changes if f'lease_{name}' not in form]
    assert not unknown, unknown
    return client.post('/documents/lease/save', {**form, **{f'lease_{name}': text for name, text in changes.items()}})


def lease_row(site, lease: int) -> tuple:
    return rows(site.a, 'SELECT Reference, StartDate, EndDate, DepositCents FROM Leases WHERE ID = ?', (lease,))[0]


def rents(site, lease: int) -> list:
    return rows(site.a, 'SELECT ValidFrom, ColdRentCents, OperatingAdvanceCents, HeatingAdvanceCents, OtherCents, Persons FROM LeaseTerms '
                        'WHERE LeaseID = ? ORDER BY ValidFrom', (lease,))


# ── the box is a form of the lease ───────────────────────────────────────────

def test_the_missing_part_of_the_rent_is_typed_in_beside_the_contract(writer, site):
    ids = linked(writer, site)
    page = writer.get(address(ids)).text
    shown = fields(page)
    assert {name: shown[f'lease_{name}'] for name in ('ColdRentCents', 'OperatingAdvanceCents', 'HeatingAdvanceCents', 'OtherCents', 'DepositCents',
                                                      'Persons', 'StartDate', 'EndDate', 'Reference')} == {
        'ColdRentCents': '540,00', 'OperatingAdvanceCents': '95,00', 'HeatingAdvanceCents': '0,00', 'OtherCents': '0,00', 'DepositCents': '1080,00',
        'Persons': '2', 'StartDate': '2024-02-01', 'EndDate': '', 'Reference': 'MV-2024-01'}
    said = plain(box(page))
    assert '„Grundmiete: 540 € |“' in said                                             # what the contract says
    assert '635,00 €' in said and '670,00 €' in said and 'Es fehlen 35,00 €.' in said
    assert f'href="/leases?id={ids["lease"]}"' in box(page)

    answer = put(writer, ids, OtherCents='35')
    assert answer.status == 303 and answer.header('Location').endswith('#lease')
    assert rents(site, ids['lease']) == [('2024-02-01', 54000, 9500, 0, 3500, 2)]
    page = writer.get(answer.header('Location'))
    assert flash(page)[0].startswith('Im Mietvertrag gespeichert.')
    said = plain(box(page.text))
    assert 'Es fehlen' not in said and '670,00 €' in said
    assert re.search(r'class="successColor">[^<]*670,00 €', box(page.text))


def test_everything_the_contract_says_can_be_put_right(writer, site):
    ids = linked(writer, site)
    answer = put(writer, ids, Reference='MV 24/1', StartDate='2024-03-01', EndDate='2027-02-28', DepositCents='1.000,00', ColdRentCents='545',
                 OperatingAdvanceCents='90', HeatingAdvanceCents='35', Persons='3')
    assert answer.status == 303
    assert lease_row(site, ids['lease']) == ('MV 24/1', '2024-03-01', '2027-02-28', 100000)
    assert rents(site, ids['lease']) == [('2024-03-01', 54500, 9000, 3500, 0, 3)]         # the first rent starts with the lease
    assert rows(site.a, 'SELECT PeriodFrom, PeriodTo FROM Documents') == [('2024-03-01', None)]          # and so does its contract
    said = plain(box(writer.get(address(ids)).text))
    assert 'Im Vertrag gelesen: 01.02.2024' in said and 'Im Vertrag gelesen: 540,00 €' in said and 'Im Vertrag gelesen: 1.080,00 €' in said


def test_the_rest_of_the_lease_stays_as_it_is(writer, site):
    ids = linked(writer, site, PaymentDay='15', Notes='Klingelt zweimal.', Tenant2='new', Tenant2FirstName='Ben', Tenant2LastName='Arndt')
    writer.post('/leases/term/save', {'lease': ids['lease'], 'term_ValidFrom': '2025-02-01', 'term_ColdRentCents': '560', 'term_Persons': '2'})
    before = rows(site.a, 'SELECT ContactID, IsPrimary FROM LeaseTenants ORDER BY IsPrimary DESC, ContactID')
    page = writer.get(address(ids)).text
    assert 'spätere' in plain(box(page)).lower()                       # the box is about the first rent and says so
    assert put(writer, ids, page, OtherCents='35').status == 303
    assert rents(site, ids['lease']) == [('2024-02-01', 54000, 9500, 0, 3500, 2), ('2025-02-01', 56000, 0, 0, 0, 2)]
    assert rows(site.a, 'SELECT PropertyID, PaymentDay, IsOwnUse, Notes FROM Leases') == [(ids['B'], 15, 0, 'Klingelt zweimal.')]
    assert rows(site.a, 'SELECT ContactID, IsPrimary FROM LeaseTenants ORDER BY IsPrimary DESC, ContactID') == before


def test_a_lease_without_a_rent_gets_its_first_one(writer, site):
    ids = linked(writer, site)
    writer.post('/leases/term/delete', {'id': value(site.a, 'SELECT ID FROM LeaseTerms')})
    assert 'Im Vertrag gelesen: 540,00 €' in plain(box(writer.get(address(ids)).text))
    assert put(writer, ids, ColdRentCents='540', Persons='').status == 303
    assert rents(site, ids['lease']) == [('2024-02-01', 54000, 0, 0, 0, 1)]


@pytest.mark.parametrize('changes, name, said', [
    ({'OtherCents': 'viel', 'ColdRentCents': '541'}, 'OtherCents', 'Betrag'),
    ({'DepositCents': '-5', 'ColdRentCents': '541'}, 'DepositCents', 'nicht negativ'),
    ({'OtherCents': '-5', 'ColdRentCents': '541'}, 'OtherCents', 'nicht negativ'),
    ({'StartDate': '', 'ColdRentCents': '541'}, 'StartDate', 'Diese Angabe fehlt'),
    ({'EndDate': '2023-01-01', 'ColdRentCents': '541'}, 'EndDate', 'vor dem Mietbeginn')])
def test_what_makes_no_sense_is_refused_and_stays_in_the_form(writer, site, changes, name, said):
    ids = linked(writer, site)
    before = lease_row(site, ids['lease']), rents(site, ids['lease'])
    answer = put(writer, ids, **changes)
    assert answer.status == 400 and said in flash(answer)[0]
    assert fields(answer.text)['lease_ColdRentCents'] == '541,00'
    assert f'name="lease_{name}"' in answer.text and 'fieldError' in box(answer.text)
    assert (lease_row(site, ids['lease']), rents(site, ids['lease'])) == before
    assert _field(answer.text, 'Description') == 'Mietvertrag Brandt'                    # the document is open as before
    # and the corrected form goes back to where it was opened
    again = put(writer, ids, answer.text, **{**{column: '' for column in changes if column not in ('StartDate', 'ColdRentCents')}, 'StartDate': '2024-02-01'})
    assert again.status == 303 and f"id={ids['doc']}" in again.header('Location')


def test_the_list_keeps_its_filters(writer, site):
    ids = linked(writer, site)
    page = writer.get(address(ids) + '&search=Brandt').text
    assert 'search=Brandt' in put(writer, ids, page, OtherCents='35').header('Location')
    refused = put(writer, ids, page, OtherCents='viel')
    assert refused.status == 400 and 'search=Brandt' in fields(refused.text)['back']


def test_only_the_lease_of_the_document_can_be_changed_here(writer, site):
    ids = linked(writer, site)
    other = _lease(writer, ids, PropertyID=ids['A'], StartDate='2020-01-01', ColdRentCents='410')
    form = {**fields(writer.get(address(ids)).text), 'lease_ColdRentCents': '1'}
    for wrong in ({'lease': other}, {'lease': 99}, {'lease': ''}, {'document': 99}, {'document': ''}):
        assert writer.post('/documents/lease/save', {**form, **wrong}).status == 404, wrong
    assert rents(site, other)[0][1] == 41000 and rents(site, ids['lease'])[0][1] == 54000


def test_who_may_only_read_sees_the_values_and_no_button(writer, reader, site):
    ids = linked(writer, site)
    page = reader.get(address(ids)).text
    assert fields(page)['lease_ColdRentCents'] == '540,00' and SAVE not in page and 'Es fehlen 35,00 €.' in plain(box(page))
    assert SAVE in writer.get(address(ids)).text
    assert put(reader, ids, page, ColdRentCents='1').status == 403
    assert rents(site, ids['lease'])[0][1] == 54000


# ── what was open when the contract was read ─────────────────────────────────

def test_questions_the_lease_has_answered_are_not_asked_again(writer, site):
    """Who the tenants are and which flat it is were asked on, long after both had been chosen."""
    text = SCANNED.replace('- Mieter -', '').replace('Frau Ida Brandt, Lindenweg 3, 54323 Altbach\n', '').replace('Wohnung B im Haus', 'Wohnung im Haus')
    ids = _stock(site.a, text, linked_to='house')
    asked = plain(box(writer.get(address(ids)).text))
    assert 'Wer mietet' in asked and 'bitte selbst wählen' in asked and 'ist nicht die Summe' in asked
    ids['lease'] = _lease(writer, ids, document=ids['doc'], **{**RENT, 'OtherCents': '35'})
    said = plain(box(writer.get(address(ids)).text))
    for settled in ('Wer mietet', 'bitte selbst wählen', 'ist nicht die Summe', 'Bitte prüfen'):
        assert settled not in said, settled


def test_a_stepped_rent_is_named_until_its_steps_are_there(writer, site):
    ids = linked(writer, site, SCANNED + 'Es ist eine Staffelmiete vereinbart.\n')
    assert 'Staffel- oder Indexmiete' in plain(box(writer.get(address(ids)).text))
    writer.post('/leases/term/save', {'lease': ids['lease'], 'term_ValidFrom': '2025-02-01', 'term_ColdRentCents': '560'})
    assert 'Staffel- oder Indexmiete' not in plain(box(writer.get(address(ids)).text))


def test_a_start_that_can_hardly_be_right_is_named_here_too(writer, site):
    ids = linked(writer, site, StartDate='2023-02-01')
    assert 'Ist der 01.02.2024 gemeint?' in plain(box(writer.get(address(ids)).text))
    assert 'Ist der' not in plain(box(writer.get(put(writer, ids, StartDate='2024-02-01').header('Location')).text))


def test_a_contract_nobody_can_read_shows_what_its_lease_holds(writer, site):
    ids = linked(writer, site, None)
    page = writer.get(address(ids)).text
    said = plain(box(page))
    assert fields(page)['lease_ColdRentCents'] == '540,00' and 'nichts lesen' in said and 'Es fehlen' not in said
    assert put(writer, ids, page, OtherCents='35').status == 303 and rents(site, ids['lease'])[0][4] == 3500


def test_a_contract_without_a_whole_rent_asks_for_no_sum(writer, site):
    ids = linked(writer, site, SCANNED.replace('Gesamtmiete 670,00 EUR\n', ''))
    said = plain(box(writer.get(address(ids)).text))
    assert '635,00 €' in said and 'Es fehlen' not in said and 'zu viel' not in said


def test_one_contract_for_two_leases_is_right_together(writer, site):
    """A flat and its garage in one paper: the whole rent is that of both."""
    ids = linked(writer, site)
    garage = _lease(writer, ids, PropertyID=ids['A'], ColdRentCents='35')
    with contextlib.closing(open_client(site.a, 'test')) as db:
        files.add_link(db, 'Documents', ids['doc'], 'Lease', garage)
    page = writer.get(address(ids)).text
    assert box(page).count(f'>{SAVE}<') == 2 and 'Es fehlen' not in plain(box(page))
    first, second = (form for form in re.findall(r'<form.*?</form>', box(page), re.S) if SAVE in form)
    assert f'name="lease" value="{ids["lease"]}"' in first.replace("'", '"') and f'value="{garage}"' in second
    form = {**{name: '' for name in ('lease_Reference', 'lease_EndDate')}, 'document': ids['doc'], 'lease': garage,
            'lease_StartDate': '2024-02-01', 'lease_ColdRentCents': '40'}
    assert writer.post('/documents/lease/save', form).status == 303
    assert rents(site, garage) == [('2024-02-01', 4000, 0, 0, 0, 1)] and rents(site, ids['lease'])[0][1] == 54000
    assert '5,00 € sind zu viel' in plain(box(writer.get(address(ids)).text))


# ── before there is a lease ──────────────────────────────────────────────────

def test_without_a_lease_the_box_says_where_its_values_go(writer, reader, site):
    ids = _stock(site.a, SCANNED)
    page = writer.get(address(ids)).text
    assert 'lease_ColdRentCents' not in page and SAVE not in page
    said = plain(box(page))
    assert 'Vorschläge' in said and 'Formular des Mietvertrags' in said
    assert 'Es fehlen 35,00 €.' in said and 'Grundmiete: 540 € |' in said
    assert 'Formular des Mietvertrags' not in plain(box(reader.get(address(ids)).text))
    assert writer.post('/documents/lease/save', {'document': ids['doc'], 'lease': 1, 'lease_StartDate': '2024-02-01'}).status == 404


def test_another_document_of_the_lease_has_no_such_box(writer, site):
    ids = linked(writer, site)
    with contextlib.closing(open_client(site.a, 'test')) as db:
        letter = files.store(db, 'Documents', 'Brief.pdf', b'%PDF-1.4 letter', [('Lease', ids['lease'])], values={'DocumentTypes': 'letter'})[0]
    page = writer.get(f'/documents?id={letter}&year=all').text
    assert TITLE not in page and 'lease_ColdRentCents' not in page


# ── a contract has no amount to pay ──────────────────────────────────────────

@pytest.fixture
def old(writer, site) -> dict:
    """A confirmed contract with what an early version read in it as if it were a bill."""
    ids = _stock(site.a, SCANNED)
    with contextlib.closing(open_client(site.a, 'test')) as db:
        cost = db.val("SELECT ID FROM CostTypes WHERE Code = 'INSTANDHALTUNG'") or db.val("SELECT MIN(ID) FROM CostTypes WHERE Kind = 'expense'")
        ids['cost'] = cost
        found = {'document_type': 'lease', 'date': '2024-01-15', 'amount': 108000, 'counterparty_name': 'Marta Eigner', 'cost_type_id': cost,
                 'invoice_number': 'T 99-12', 'period_from': '1996-01-01', 'period_to': '1996-12-31', 'labor': 4500, 'property_id': ids['B']}
        reading = {'fields': {name: {'value': what, 'quote': f'Fundstelle {name}', 'source': 'rule'} for name, what in found.items()}, 'keys': [],
                   'notes': ['Kein beschrifteter Gesamtbetrag gefunden. Genommen wurde der größte Betrag des Belegs.', 'Sonst fiel nichts auf.']}
        db.update('Documents', ids['doc'], {
            'AmountCents': 108000, 'CounterpartyName': 'Marta Eigner', 'CounterpartyIBAN': 'DE02120300000000202051', 'CostTypeID': cost,
            'Status': 'confirmed', 'Reading': json.dumps(reading), 'ReadAt': '2024-01-16 10:00:00', 'ReadBy': 'Regeln'})
        files.store(db, 'Documents', 'Rechnung.pdf', b'%PDF-1.4 bill', values={
            'DocumentTypes': 'invoice', 'DocumentDate': '2024-03-01', 'Description': 'Rechnung Maler', 'AmountCents': 47600, 'CounterpartyName': 'Malerbetrieb Pinsel'})
        files.store(db, 'Documents', 'Hausmeister.pdf', b'%PDF-1.4 contract', values={
            'DocumentTypes': 'contract', 'DocumentDate': '2024-04-01', 'Description': 'Vertrag Hausmeister', 'AmountCents': 9000, 'CounterpartyName': 'Hausdienst Blank'})
    return ids


def listed(page: str) -> list:
    """The rows of the list: their cells as text."""
    return [[plain(cell) for cell in re.findall(r'<td[^>]*>(.*?)</td>', line, re.S)]
            for line in re.findall(r'<tr[^>]* data-href="[^>]*>(.*?)</tr>', page, re.S)]


def test_the_deposit_is_no_amount_of_the_contract(writer, site, old):
    for view, amount, issuer in (('compact', 4, None), ('full', 6, 4)):
        lines = {line[3]: line for line in listed(writer.get(f'/documents?year=all&view={view}').text)}
        assert lines['Mietvertrag Brandt'][amount] == '' and lines['Rechnung Maler'][amount] == '476,00 €', view
        assert lines['Vertrag Hausmeister'][amount] == '90,00 €'
        if issuer:
            assert lines['Mietvertrag Brandt'][issuer] == '' and lines['Rechnung Maler'][issuer] == 'Malerbetrieb Pinsel'
    for way in ('betrag', '-betrag'):                            # a row without a value comes last, whichever way
        assert [line[3] for line in listed(writer.get(f'/documents?year=all&view=compact&sort={way}').text)][-1] == 'Mietvertrag Brandt', way
    assert value(site.a, 'SELECT AmountCents FROM Documents WHERE ID = ?', (old['doc'],)) == 108000       # the column is left alone


def test_nor_where_documents_are_chosen_for_a_payment(writer, site, old):
    paid = _movement(site.a, 108000, '2024-02-03', 'Marta Eigner', 'Danke')
    page = writer.get(f'/documents/choose?transaction={paid}&year=all').text
    line = next(line for line in re.findall(r'<tr[^>]*>(?:(?!</tr>).)*Mietvertrag Brandt.*?</tr>', page, re.S))
    assert 'data-pick="0"' in line and '1.080,00' not in line and 'Marta Eigner' not in line
    facts = plain(writer.get(f"/documents/movements?document={old['doc']}&year=all").text)
    assert 'Aussteller' not in facts
    with contextlib.closing(open_client(site.a, 'test')) as db:
        doc = db.get('Documents', old['doc'])
        assert receipts.movements_for(db, doc) == {}                                    # neither its amount nor its issuer is one
        assert receipts.documents_for(db, 'Transaction', paid) == []


def test_a_kind_of_cost_it_never_had_keeps_no_payment_away(writer, site, old):
    """The rent of the tenant was "paid for something else": for repairs, said the column nobody sees."""
    with contextlib.closing(open_client(site.a, 'test')) as db:
        db.update('Documents', old['doc'], {'ContactID': old['tenant']})
        rent = db.val("SELECT ID FROM CostTypes WHERE Code = 'MIETE'")
        paid = _movement(site.a, 67000, '2024-02-03', 'Ida Brandt', 'Miete Februar')
        db.insert('Bookings', {'TransactionID': paid, 'BookingDate': '2024-02-03', 'AmountCents': 67000, 'CostTypeID': rent, 'PropertyID': old['B']})
        db.update('BankTransactions', paid, {'Status': 'booked'})
        assert list(receipts.movements_for(db, db.get('Documents', old['doc']))) == [paid]
        assert [match['doc']['ID'] for match in receipts.documents_for(db, 'Transaction', paid)] == [old['doc']]


def test_nor_in_the_interface_for_programs(writer, site, old):
    found = {doc['ID']: doc for doc in json.loads(writer.get('/api/v1/documents').text)}
    contract = found[old['doc']]
    assert (contract['AmountCents'], contract['CounterpartyName'], contract['CostTypeID']) == (None, '', None)
    assert sorted(doc['AmountCents'] for number, doc in found.items() if number != old['doc']) == [9000, 47600]


def test_an_old_reading_shows_only_what_a_contract_has(writer, site, old):
    page = writer.get(address(old)).text
    shown = plain(page.split('<h2>Erkennung</h2>')[1].split('<h2>')[0])
    for wrong in ('Betrag', '1.080,00', 'Aussteller', 'Marta Eigner', 'Kostenart', 'Zeitraum', '1996', 'Nummer', 'T 99-12', 'Lohnanteil'):
        assert wrong not in shown, wrong
    assert '15.01.2024' in shown and 'Mietvertrag' in shown and 'Sonst fiel nichts auf.' in shown
    # turned into a bill it shows everything again
    writer.post('/documents/save', {'id': old['doc'], 'DocumentTypes': 'invoice', 'DocumentDate': '2024-01-15'})
    shown = plain(writer.get(address(old)).text.split('<h2>Erkennung</h2>')[1].split('<h2>')[0])
    assert '1.080,00 €' in shown and 'Marta Eigner' in shown and 'Genommen wurde der größte Betrag' in shown


def test_a_letter_keeps_its_sender_and_has_no_amount(writer, site):
    with contextlib.closing(open_client(site.a, 'test')) as db:
        files.store(db, 'Documents', 'Brief.pdf', b'%PDF-1.4 letter', values={
            'DocumentTypes': 'letter', 'Description': 'Brief', 'AmountCents': 1234, 'CounterpartyName': 'Stadt Beispielstadt'})
    line = listed(writer.get('/documents?year=all&view=full').text)[0]
    assert line[3:7] == ['Brief', 'Stadt Beispielstadt', line[5], '']


# ── a rent that was typed in wrong, on the page of the lease ─────────────────

def test_a_rent_can_be_changed_instead_of_deleted(writer, reader, site):
    ids = linked(writer, site)
    writer.post('/leases/term/save', {'lease': ids['lease'], 'term_ValidFrom': '2025-02-01', 'term_ColdRentCents': '560', 'term_Persons': '2'})
    first, second = (row[0] for row in rows(site.a, 'SELECT ID FROM LeaseTerms ORDER BY ValidFrom'))
    page = writer.get(f"/leases?id={ids['lease']}").text
    link = f"/leases?id={ids['lease']}&amp;term={second}"
    assert link in page and link not in reader.get(f"/leases?id={ids['lease']}").text
    opened = writer.get(f"/leases?id={ids['lease']}&term={second}").text
    form = re.search(r'<form[^>]*action="/leases/term/save".*?</form>', opened, re.S).group(0)
    assert _field(form, 'term_ColdRentCents') == '560,00' and _field(form, 'term_ValidFrom') == '2025-02-01' and _field(form, 'id') == str(second)
    answer = writer.post('/leases/term/save', {'id': second, 'lease': ids['lease'], 'back': _field(form, 'back').replace('&amp;', '&'),
                                              'term_ValidFrom': '2025-03-01', 'term_ColdRentCents': '565', 'term_OtherCents': '35', 'term_Persons': '2'})
    assert answer.status == 303 and answer.header('Location').startswith(f"/leases?id={ids['lease']}") and 'term=' not in answer.header('Location')
    assert rents(site, ids['lease']) == [('2024-02-01', 54000, 9500, 0, 0, 2), ('2025-03-01', 56500, 0, 0, 3500, 2)]
    # two rents from the same day are one too many
    refused = writer.post('/leases/term/save', {'id': second, 'lease': ids['lease'], 'term_ValidFrom': '2024-02-01', 'term_ColdRentCents': '1'})
    assert refused.status == 400 and 'schon eine Miethöhe' in flash(refused)[0]
    form = re.search(r'<form[^>]*action="/leases/term/save".*?</form>', refused.text, re.S).group(0)            # what was typed is still there
    assert _field(form, 'term_ColdRentCents') == '1,00' and _field(form, 'id') == str(second) and '<details open' in refused.text
    assert rents(site, ids['lease'])[1][1] == 56500 and first != second


def test_the_rent_of_another_lease_is_not_reached_through_this_one(writer, site):
    ids = linked(writer, site)
    other = _lease(writer, ids, PropertyID=ids['A'], StartDate='2020-01-01', ColdRentCents='410')
    foreign = value(site.a, 'SELECT ID FROM LeaseTerms WHERE LeaseID = ?', (other,))
    form = {'id': foreign, 'lease': ids['lease'], 'term_ValidFrom': '2026-01-01', 'term_ColdRentCents': '1'}
    assert writer.post('/leases/term/save', form).status == 404
    assert rents(site, other) == [('2020-01-01', 41000, 0, 0, 0, 1)] and len(rents(site, ids['lease'])) == 1
    page = writer.get(f"/leases?id={ids['lease']}&term={foreign}").text                     # nothing to change here: the form for a new one
    form = re.search(r'<form[^>]*action="/leases/term/save".*?</form>', page, re.S).group(0)
    assert _field(form, 'term_ValidFrom') == '' and _field(form, 'term_ColdRentCents') == '540,00' and 'name="id"' not in form


def test_a_deposit_is_not_negative(writer, site):
    ids = _stock(site.a, SCANNED)
    form = {'PropertyID': ids['B'], 'Tenant1': ids['tenant'], 'StartDate': '2024-02-01', 'DepositCents': '-100'}
    answer = writer.post('/leases/save', form)
    assert answer.status == 400 and 'Die Kaution ist nicht negativ.' in flash(answer)[0]
    assert value(site.a, 'SELECT COUNT(*) FROM Leases') == 0


def test_putting_a_lease_right_is_one_step(writer, site):
    """Either all of it is stored or nothing: a rent that is refused leaves the dates alone too."""
    ids = linked(writer, site)
    with contextlib.closing(open_client(site.a, 'test')) as db:
        wrong = {'Reference': 'X', 'StartDate': '2024-05-01', 'EndDate': None, 'DepositCents': 1, 'Persons': -1, 'ColdRentCents': 1,
                 'OperatingAdvanceCents': None, 'HeatingAdvanceCents': None, 'OtherCents': None}
        with pytest.raises(Exception, match='Personenzahl'):
            leases.put_agreed(db, ids['lease'], wrong)
    assert lease_row(site, ids['lease']) == ('MV-2024-01', '2024-02-01', None, 108000)
    assert rents(site, ids['lease']) == [('2024-02-01', 54000, 9500, 0, 0, 2)]
