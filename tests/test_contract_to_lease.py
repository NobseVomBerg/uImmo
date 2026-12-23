# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""From an uploaded tenancy agreement to the lease: nobody should have to look for the next step.

Found by the owner of a stock: a contract dropped on the page of a flat, completed under "Belege"
and saved there was "bestätigt" - and yet there was no lease, not in the list and not at the flat,
and nothing said so. So a contract leads to its lease from wherever it is dropped, what was typed
at the document comes along, and as long as the lease is missing the pages say it.
"""
import contextlib
import html
import json
import re

import pytest

from tests.test_lease_from_document import CONTRACT, _field, _stock
from tests.web_client import clean_state, flash, reader, rows, site, value, writer  # noqa: F401
from uimmo import contacts, files, leases, pdfgen, properties, receipts
from uimmo.db import open_client
from uimmo.receipts import isolated

JSON = {'Accept': 'application/json'}
TWO_NEW = CONTRACT.replace('Frau Ida Brandt', 'Frau Lena Vogt und Herr Max Reiter')
MISSING = 'Vertrag fehlt'
ON_WARD = 'Speichern und weiter zum Mietvertrag'


@pytest.fixture
def texts(monkeypatch):
    """What the reader finds in a file, by its content: no child process, no real PDF."""
    known = {}
    monkeypatch.setattr(isolated, 'extract', lambda data, mime, *more, **named: isolated.Extract(
        known.get(data, ''), 1, '' if known.get(data) else 'Kein lesbarer Text.', True))
    return known


def drop(client, papers, **fields) -> str:
    """Drop files ``[(name, content)]`` on an upload area; returns where the page goes then."""
    answer = client.post('/documents/upload', {'back': '/documents', **fields}, headers=JSON,
                         files=[('file', name, data, 'application/pdf') for name, data in papers])
    assert answer.status == 200, answer.text
    return json.loads(answer.text)['redirect']


def paper(texts, text=CONTRACT, number=1) -> bytes:
    data = f'%PDF-1.4 paper {number}'.encode()
    texts[data] = text
    return data


def plain(page: str) -> str:
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', page)).split())


def document(site, document_id=1) -> dict:
    with contextlib.closing(open_client(site.a, 'test')) as db:
        return dict(db.get('Documents', document_id))


def save_document(client, ids, **changes):
    """Save the form of the document as the browser sends it, with these changes."""
    form = {'id': ids['doc'], 'DocumentTypes': 'lease', 'BaseType': 'basic', 'DocumentDate': '2024-01-15',
            'Description': 'Mietvertrag Brandt', 'back': f"/documents?id={ids['doc']}&year=all", **changes}
    return client.post('/documents/save', form)


# ── dropping a contract ──────────────────────────────────────────────────────

def test_a_contract_dropped_on_a_flat_opens_the_form_of_its_lease(writer, site, texts):
    ids = _stock(site.a)
    target = drop(writer, [('Mietvertrag Neu.pdf', paper(texts))], back=f"/properties?id={ids['B']}",
                  link_type='Property', link_id=ids['B'])
    new = value(site.a, 'SELECT MAX(ID) FROM Documents')
    assert target == f"/leases?new=1&document={new}&property={ids['B']}"
    page = writer.get(target)
    said, kind = flash(page)
    assert '„Mietvertrag Neu“ ist abgelegt und als Mietvertrag erkannt' in said and 'erst mit dem Speichern' in said
    assert kind == 'info'
    assert (_field(page.text, 'PropertyID'), _field(page.text, 'StartDate')) == (str(ids['B']), '2024-02-01')


def test_a_contract_dropped_among_the_documents_does_the_same(writer, site, texts):
    _stock(site.a, doc_type='other')
    target = drop(writer, [('Mietvertrag Neu.pdf', paper(texts))])
    assert target == f"/leases?new=1&document={value(site.a, 'SELECT MAX(ID) FROM Documents')}"


def test_a_real_pdf_goes_the_whole_way(writer, site):
    ids = _stock(site.a, doc_type='other')
    sheet = pdfgen.Document(title='Mietvertrag')
    for line in CONTRACT.splitlines():
        sheet.text(line)
    page = writer.get(drop(writer, [('Mietvertrag Neu.pdf', sheet.render())]))
    assert (_field(page.text, 'Tenant1'), _field(page.text, 'ColdRentCents')) == (str(ids['tenant']), '700,00')


def test_several_papers_stay_where_they_are_and_say_what_is_missing(writer, site, texts):
    ids = _stock(site.a, doc_type='other')
    back = f"/properties?id={ids['B']}"
    bill = paper(texts, 'Rechnung Nr. 4711\nRechnungsbetrag 119,00 EUR', 3)
    target = drop(writer, [('a.pdf', paper(texts)), ('b.pdf', paper(texts, CONTRACT + 'Zweitschrift', 2)), ('c.pdf', bill)],
                  back=back, link_type='Property', link_id=ids['B'])
    assert target == back
    assert flash(writer.get(target)) == ('3 Dokumente abgelegt und gelesen. 2 davon sind Mietverträge, die noch nicht '
                                         'angelegt sind.', 'warn')
    drop(writer, [('d.pdf', paper(texts, CONTRACT + 'Drittschrift', 4)), ('e.pdf', paper(texts, 'Rechnung Nr. 4712', 5))], back=back)
    assert '1 davon ist ein Mietvertrag, der noch nicht angelegt ist.' in flash(writer.get(back))[0]


def test_any_other_paper_stays_where_it_was_dropped(writer, site, texts):
    ids = _stock(site.a)
    back = f"/properties?id={ids['B']}"
    assert drop(writer, [('c.pdf', paper(texts, 'Rechnung Nr. 4711'))], back=back, link_type='Property', link_id=ids['B']) == back
    assert flash(writer.get(back)) == ('1 Dokument abgelegt und gelesen.', 'success')


def _lease(client, ids, **changes) -> int:
    answer = client.post('/leases/save', {'PropertyID': ids['B'], 'Tenant1': ids['tenant'], 'StartDate': '2024-02-01', **changes})
    assert answer.status == 303, flash(answer)
    return int(re.search(r'id=(\d+)', answer.header('Location')).group(1))


def test_a_contract_dropped_on_its_lease_is_where_it_belongs(writer, site, texts):
    ids = _stock(site.a, doc_type='other')
    lease = _lease(writer, ids)
    back = f'/leases?id={lease}'
    assert drop(writer, [('Mietvertrag.pdf', paper(texts))], back=back, link_type='Lease', link_id=lease) == back
    assert flash(writer.get(back))[0] == '1 Dokument abgelegt und gelesen.'


def test_a_contract_dropped_on_a_booking_does_not_lead_away(writer, site, texts):
    _stock(site.a)
    with contextlib.closing(open_client(site.a, 'test')) as db:
        account = db.insert('BankAccounts', {'Name': 'Konto'})
        movement = db.insert('BankTransactions', {'BankAccountID': account, 'BookingDate': '2024-01-02', 'AmountCents': 100,
                                                  'DedupKey': 'x'})
    back = f'/transactions?id={movement}'
    assert drop(writer, [('Mietvertrag.pdf', paper(texts))], back=back, link_type='Transaction', link_id=movement) == back


def test_the_same_contract_dropped_again_leads_on_until_it_has_its_lease(writer, site, texts):
    ids = _stock(site.a, doc_type='other')
    data = paper(texts)
    first = drop(writer, [('Mietvertrag.pdf', data)])
    assert drop(writer, [('Mietvertrag.pdf', data)]) == first
    assert 'war schon abgelegt' in flash(writer.get(first))[0]
    document_id = int(first.split('document=')[1])
    _lease(writer, ids, document=document_id)
    assert drop(writer, [('Mietvertrag.pdf', data)]) == f'/documents?id={document_id}&year=all'


def test_a_scan_nobody_can_read_is_known_by_the_name_of_its_file(writer, site, texts):
    _stock(site.a)
    assert drop(writer, [('20251015 Mietvertrag Lindner.pdf', b'%PDF-1.4 scan 1')]).startswith('/leases?new=1&document=')
    assert drop(writer, [('scan0001.pdf', b'%PDF-1.4 scan 2')]).startswith('/documents?id=')
    assert drop(writer, [('Kündigung Mietvertrag Lindner.pdf', b'%PDF-1.4 scan 3')]).startswith('/documents?id=')
    assert rows(site.a, 'SELECT DocumentTypes, DocumentDate FROM Documents ORDER BY ID')[1] == ('lease', '2025-10-15')


def test_a_paper_belongs_to_the_place_it_was_dropped_on(writer, site, texts):
    """Dropped on a flat, its form said "Objekt: –" all the same, or named the house only."""
    ids = _stock(site.a, doc_type='other')
    house = 'Rechnung Nr. 4712\nLeistungsort: Hauptstraße 1, 54321 Beispielstadt'

    def belongs_to(data, place=None, name='Papier.pdf'):
        drop(writer, [(name, data)], **({'link_type': 'Property', 'link_id': place} if place else {}))
        return value(site.a, 'SELECT PropertyID FROM Documents ORDER BY ID DESC LIMIT 1')

    assert belongs_to(b'%PDF-1.4 scan 1', ids['B'], '20251015 Mietvertrag Lindner.pdf') == ids['B']
    assert belongs_to(paper(texts, 'Rechnung Nr. 4711', 1), ids['B']) == ids['B']       # not the only house there is
    assert belongs_to(paper(texts, house, 2)) == ids['house']
    assert belongs_to(paper(texts, house, 3), ids['B']) == ids['B']
    # it names another flat: that stands, the user sees both and decides
    assert belongs_to(paper(texts, CONTRACT, 4), ids['A']) == ids['B']


def test_the_upload_area_above_the_empty_form_takes_every_paper_as_a_contract(writer, reader, site, texts):
    ids = _stock(site.a, doc_type='other')
    page = writer.get(f"/leases?new=1&property={ids['A']}").text
    area = html.unescape(re.search(r'data-dropzone="/documents/upload"[^>]*data-fields="([^"]*)"', page).group(1))
    fields = json.loads(area)
    assert fields['as'] == 'lease' and (fields['link_type'], fields['link_id']) == ('Property', ids['A'])
    assert page.index('data-dropzone') < page.index('action="/leases/save"')
    target = drop(writer, [('scan0001.pdf', b'%PDF-1.4 scan 2')], **fields)
    new = value(site.a, 'SELECT MAX(ID) FROM Documents')
    assert target == f"/leases?new=1&document={new}&property={ids['A']}"
    assert (document(site, new)['DocumentTypes'], document(site, new)['BaseType']) == ('lease', 'basic')
    # what the reader takes for a bill is a contract all the same, and has no amount
    drop(writer, [('b.pdf', paper(texts, 'Rechnung Nr. 4711\nRechnungsbetrag 119,00 EUR'))], **{'as': 'lease'})
    last = document(site, value(site.a, 'SELECT MAX(ID) FROM Documents'))
    assert (last['DocumentTypes'], last['BaseType'], last['AmountCents']) == ('lease', 'basic', None)
    assert 'data-dropzone' not in reader.get('/leases?new=1').text


def test_a_paper_that_lies_there_as_something_else_becomes_the_contract(writer, site, texts):
    """Uploaded once as a scan without text, it is "Sonstiges". Dropped on the leases it is the contract."""
    ids = _stock(site.a)
    scan = b'%PDF-1.4 scan 2'
    drop(writer, [('scan0001.pdf', scan)])
    new = value(site.a, 'SELECT MAX(ID) FROM Documents')
    assert drop(writer, [('scan0001.pdf', scan)], **{'as': 'lease'}) == f'/leases?new=1&document={new}'
    _lease(writer, ids, document=new)
    assert document(site, new)['DocumentTypes'] == 'lease'


# ── the page of the document ─────────────────────────────────────────────────

def test_what_is_typed_at_the_document_stands_in_the_form_of_the_lease(writer, site):
    """The case itself: contact and period completed under "Belege", then saved."""
    ids = _stock(site.a, 'Mietvertrag\nüber eine Wohnung, handschriftlich ausgefüllt\n', linked_to=None)
    page = writer.get(f"/documents?id={ids['doc']}&year=all").text
    assert 'Zu diesem Dokument gibt es noch keinen Mietvertrag' in plain(page) and ON_WARD in page and 'Nur ablegen' in page
    assert 'Speichern und bestätigen' not in page
    answer = save_document(writer, ids, ContactID=ids['tenant'], PropertyID=ids['B'], PeriodFrom='2024-03-01',
                           PeriodTo='2025-02-28')
    assert answer.header('Location') == f"/leases?new=1&document={ids['doc']}"
    page = writer.get(answer.header('Location'))
    assert 'Jetzt fehlt noch der Mietvertrag' in flash(page)[0]
    assert {name: _field(page.text, name) for name in ('PropertyID', 'Tenant1', 'StartDate', 'EndDate')} == {
        'PropertyID': str(ids['B']), 'Tenant1': str(ids['tenant']), 'StartDate': '2024-03-01', 'EndDate': '2025-02-28'}


def test_a_confirmed_contract_without_a_lease_does_not_look_finished(writer, site):
    ids = _stock(site.a)
    save_document(writer, ids)
    listing = plain(writer.get('/documents?year=all').text)
    assert MISSING in listing and 'bestätigt' not in listing.split('Beschreibung')[1]
    assert MISSING in plain(writer.get(f"/properties?id={ids['B']}").text)              # and at the flat
    _lease(writer, ids, document=ids['doc'])
    listing = plain(writer.get('/documents?year=all').text)
    assert MISSING not in listing and 'bestätigt' in listing.split('Beschreibung')[1]
    assert MISSING not in plain(writer.get(f"/properties?id={ids['B']}").text)


def test_a_contract_can_be_filed_without_a_lease(writer, site):
    """The old contract of tenants who are long gone."""
    ids = _stock(site.a)
    answer = save_document(writer, ids, Description='Vertrag von früher', next='file')
    assert answer.header('Location') == f"/documents?id={ids['doc']}&year=all"
    stored = document(site)
    assert (stored['Status'], stored['IsFiledOnly'], stored['Description']) == ('confirmed', 1, 'Vertrag von früher')
    page = writer.get(answer.header('Location')).text
    assert 'nur abgelegt' in page and MISSING not in page and ON_WARD not in page and 'Speichern und bestätigen' in page
    again = f"/leases?new=1&amp;document={ids['doc']}"
    assert f'href="{again}"' in page and 'Doch einen Mietvertrag anlegen' in page
    for place in ('/leases', '/', f"/properties?id={ids['B']}"):
        assert again not in writer.get(place).text, place
    save_document(writer, ids, Description='Vertrag von früher, EG')                     # saved again, it stays so
    assert (document(site)['IsFiledOnly'], document(site)['Description']) == (1, 'Vertrag von früher, EG')
    _lease(writer, ids, document=ids['doc'])
    assert document(site)['IsFiledOnly'] == 0


def test_a_paper_that_becomes_a_contract_leads_on_and_one_that_is_none_does_not(writer, site):
    ids = _stock(site.a, doc_type='other')
    page = writer.get(f"/documents?id={ids['doc']}&year=all").text
    assert 'Speichern und bestätigen' in page and ON_WARD not in page
    assert save_document(writer, ids).header('Location') == f"/leases?new=1&document={ids['doc']}"
    answer = save_document(writer, ids, DocumentTypes='handover')
    assert answer.header('Location') == f"/documents?id={ids['doc']}&year=all"
    assert flash(writer.get(answer.header('Location')))[0] == 'Gespeichert und bestätigt.'


def test_the_paper_of_a_lease_names_it_at_the_top(writer, site):
    ids = _stock(site.a)
    lease = _lease(writer, ids, document=ids['doc'])
    page = writer.get(f"/documents?id={ids['doc']}&year=all").text
    assert 'Gehört zum Mietvertrag Haupt1-B – Brandt, Ida' in plain(page)
    assert page.index(f'href="/leases?id={lease}"') < page.index('name="DocumentDate"')
    assert 'Speichern und bestätigen' in page and ON_WARD not in page
    assert save_document(writer, ids).header('Location') == f"/documents?id={ids['doc']}&year=all"


def test_a_reader_sees_what_is_missing_and_no_button(reader, site):
    ids = _stock(site.a)
    page = reader.get(f"/documents?id={ids['doc']}&year=all").text
    assert MISSING in page and ON_WARD not in page and 'Nur ablegen' not in page
    for place in ('/leases', f"/properties?id={ids['B']}"):
        page = reader.get(place).text
        assert 'Mietvertrag Brandt' in page and 'Nur ablegen' not in page and 'document=' not in page, place
    assert reader.post('/documents/file-only', {'document': ids['doc']}).status == 403


# ── the form of the lease ────────────────────────────────────────────────────

def test_what_was_typed_counts_before_what_was_read_and_both_are_shown(writer, site):
    ids = _stock(site.a)
    other = {**ids}
    with contextlib.closing(open_client(site.a, 'test')) as db:
        other['person'] = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': 'Nora', 'LastName': 'Feld'})
    save_document(writer, ids, ContactID=other['person'], PropertyID=ids['A'], PeriodFrom='2024-03-01')
    page = writer.get(f"/leases?new=1&document={ids['doc']}").text
    assert (_field(page, 'PropertyID'), _field(page, 'Tenant1'), _field(page, 'Tenant2'), _field(page, 'StartDate')) \
        == (str(ids['A']), str(other['person']), str(ids['tenant']), '2024-03-01')
    text = plain(page)
    assert 'Im Vertrag gelesen: 01.02.2024' in text and 'Im Vertrag gelesen: Haupt1-B' in text
    assert 'Im Vertrag gelesen: 700,00' not in text                                     # there the two agree


def test_what_only_the_reader_wrote_into_the_document_does_not_count_as_typed(writer, site):
    ids = _stock(site.a)
    with contextlib.closing(open_client(site.a, 'test')) as db:
        db.update('Documents', ids['doc'], {'Status': 'read', 'PeriodFrom': '1999-01-01', 'PropertyID': ids['A']})
    page = writer.get(f"/leases?new=1&document={ids['doc']}").text
    assert (_field(page, 'PropertyID'), _field(page, 'StartDate')) == (str(ids['B']), '2024-02-01')


def test_linked_contacts_are_tenants_but_never_the_landlord(writer, site):
    ids = _stock(site.a, 'Mietvertrag ohne lesbare Angaben zur Miete')
    with contextlib.closing(open_client(site.a, 'test')) as db:
        firm = contacts.save(db, None, {'ContactType': 'Company', 'Company': 'Hausverwaltung Kranich GmbH', 'IsSupplier': 1})
        for contact in (ids['owner'], firm, ids['tenant']):
            files.add_link(db, 'Documents', ids['doc'], 'Contact', contact)
    page = writer.get(f"/leases?new=1&document={ids['doc']}").text
    assert (_field(page, 'Tenant1'), _field(page, 'Tenant2')) == (str(ids['tenant']), '')


def test_tenants_without_a_contact_are_filled_in_and_made_with_the_lease(writer, site):
    ids = _stock(site.a, TWO_NEW)
    page = writer.get(f"/leases?new=1&document={ids['doc']}").text
    names = [(_field(page, f'Tenant{n}'), _field(page, f'Tenant{n}Salutation'), _field(page, f'Tenant{n}FirstName'),
              _field(page, f'Tenant{n}LastName')) for n in (1, 2, 3)]
    assert names == [('new', 'Frau', 'Lena', 'Vogt'), ('new', 'Herr', 'Max', 'Reiter'), ('', '', '', '')]
    assert value(site.a, 'SELECT COUNT(*) FROM Contacts') == 2                          # nothing before the form is saved
    form = {'document': ids['doc'], 'PropertyID': ids['B'], 'StartDate': '2024-02-01', 'Persons': '2'}
    for number, (choice, salutation, first, last) in enumerate(names[:2], 1):
        form.update({f'Tenant{number}': choice, f'Tenant{number}Salutation': salutation, f'Tenant{number}FirstName': first,
                     f'Tenant{number}LastName': last})
    answer = writer.post('/leases/save', form)
    assert answer.status == 303, flash(answer)
    assert rows(site.a, 'SELECT Salutation, FirstName, LastName, ContactType, IsTenant FROM Contacts ORDER BY ID')[2:] \
        == [('Frau', 'Lena', 'Vogt', 'Person', 1), ('Herr', 'Max', 'Reiter', 'Person', 1)]
    said = flash(writer.get(answer.header('Location')))[0]
    assert 'Mietvertrag angelegt' in said and 'Vogt, Lena' in said and 'Reiter, Max' in said


def test_one_known_and_one_new_tenant(writer, site):
    ids = _stock(site.a, CONTRACT.replace('Frau Ida Brandt', 'Frau Ida Brandt und Herrn Carl Neumann'))
    page = writer.get(f"/leases?new=1&document={ids['doc']}").text
    assert (_field(page, 'Tenant1'), _field(page, 'Tenant2'), _field(page, 'Tenant2FirstName'), _field(page, 'Tenant2LastName')) \
        == (str(ids['tenant']), 'new', 'Carl', 'Neumann')


def test_who_was_chosen_at_the_document_is_not_offered_as_new_again(writer, site):
    """The contact is written another way than the contract: it is the same person."""
    ids = _stock(site.a, TWO_NEW)
    with contextlib.closing(open_client(site.a, 'test')) as db:
        lena = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': 'Lena-Marie', 'LastName': 'Vogt'})
        nobody = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': 'Nora', 'LastName': 'Feld'})
    save_document(writer, ids, ContactID=lena)
    page = writer.get(f"/leases?new=1&document={ids['doc']}").text
    assert (_field(page, 'Tenant1'), _field(page, 'Tenant2'), _field(page, 'Tenant2LastName')) == (str(lena), 'new', 'Reiter')
    save_document(writer, ids, ContactID=nobody)                # somebody the contract does not name: then nobody is guessed
    page = writer.get(f"/leases?new=1&document={ids['doc']}").text
    assert (_field(page, 'Tenant1'), _field(page, 'Tenant2')) == (str(nobody), '')


def test_a_couple_kept_as_one_contact_is_no_new_tenant_besides(writer, site):
    """Found by the walk: the contract names two people, the contact is both of them."""
    ids = _stock(site.a, CONTRACT.replace('Frau Ida Brandt', 'Eheleute Rita und Georg Vogt'))
    with contextlib.closing(open_client(site.a, 'test')) as db:
        pair = contacts.save(db, None, {'ContactType': 'Person', 'Salutation': 'Eheleute', 'FirstName': 'Rita und Georg',
                                        'LastName': 'Vogt'})
    page = writer.get(f"/leases?new=1&document={ids['doc']}").text
    assert (_field(page, 'Tenant1'), _field(page, 'Tenant2')) == (str(pair), '')


def test_a_refused_lease_leaves_no_contact_behind_and_keeps_the_names(writer, site):
    ids = _stock(site.a, TWO_NEW)
    _lease(writer, ids)
    form = {'document': ids['doc'], 'PropertyID': ids['B'], 'StartDate': '2024-05-01', 'Tenant1': 'new',
            'Tenant1FirstName': 'Lena', 'Tenant1LastName': 'Vogt'}
    answer = writer.post('/leases/save', form)                                          # the flat is let at that time
    assert answer.status == 400 and 'im selben Zeitraum schon einen Mietvertrag' in flash(answer)[0]
    assert value(site.a, 'SELECT COUNT(*) FROM Contacts') == 2
    assert (_field(answer.text, 'Tenant1'), _field(answer.text, 'Tenant1LastName')) == ('new', 'Vogt')


def test_a_new_tenant_needs_a_name_nobody_has_yet(writer, site):
    ids = _stock(site.a)
    form = {'PropertyID': ids['B'], 'StartDate': '2024-05-01', 'Tenant1': 'new'}
    answer = writer.post('/leases/save', form)
    assert answer.status == 400 and 'Name' in flash(answer)[0]
    answer = writer.post('/leases/save', {**form, 'Tenant1FirstName': 'ida', 'Tenant1LastName': 'BRANDT'})
    assert answer.status == 400 and '„Brandt, Ida“ gibt es schon' in flash(answer)[0]
    assert value(site.a, 'SELECT COUNT(*) FROM Contacts') == 2 and value(site.a, 'SELECT COUNT(*) FROM Leases') == 0


def test_a_new_tenant_can_be_named_on_an_empty_form_too(writer, site):
    ids = _stock(site.a)
    _lease(writer, ids, Tenant1='new', Tenant1Salutation='Firma', Tenant1LastName='Blumen Winter e.K.')
    assert rows(site.a, 'SELECT ContactType, Company, FirstName, LastName, IsTenant FROM Contacts ORDER BY ID DESC LIMIT 1') \
        == [('Company', 'Blumen Winter e.K.', '', '', 1)]
    # an owner who uses the flat himself is no tenant
    _lease(writer, ids, PropertyID=ids['A'], Tenant1='new', Tenant1FirstName='Emil', Tenant1LastName='Eigner', IsOwnUse='1')
    assert rows(site.a, 'SELECT LastName, IsTenant, IsOwner FROM Contacts ORDER BY ID DESC LIMIT 1') == [('Eigner', 0, 1)]


def test_the_rows_of_a_new_tenant_show_only_when_one_is_chosen(writer, site):
    ids = _stock(site.a, TWO_NEW)
    page = writer.get(f"/leases?new=1&document={ids['doc']}").text
    row = {n: re.search(rf'<tr([^>]*)><td>[^<]*</td><td><input[^>]*name="Tenant{n}LastName"', page).group(1) for n in (1, 3)}
    assert 'data-only-for="Tenant1=new"' in row[1] and 'hidden' not in row[1]
    assert 'data-only-for="Tenant3=new"' in row[3] and 'hidden' in row[3]


def test_saving_the_lease_finishes_the_document(writer, site):
    ids = _stock(site.a, linked_to=None)
    lease = _lease(writer, ids, document=ids['doc'], EndDate='2026-01-31')
    stored = document(site)
    assert (stored['Status'], stored['PropertyID'], stored['ContactID'], stored['PeriodFrom'], stored['PeriodTo']) \
        == ('confirmed', ids['B'], ids['tenant'], '2024-02-01', '2026-01-31')
    assert rows(site.a, 'SELECT EntityType, EntityID FROM DocumentLinks ORDER BY EntityType') \
        == [('Lease', lease), ('Property', ids['B'])]
    assert 'Haupt1-B' in stored['FileName']


def test_what_was_typed_at_the_document_stays_there(writer, site):
    ids = _stock(site.a, linked_to='house')
    save_document(writer, ids, PropertyID=ids['house'], PeriodFrom='2024-01-15')
    _lease(writer, ids, document=ids['doc'])
    stored = document(site)
    assert (stored['PropertyID'], stored['PeriodFrom'], stored['ContactID']) == (ids['house'], '2024-01-15', ids['tenant'])
    assert ('Property', ids['B']) not in rows(site.a, 'SELECT EntityType, EntityID FROM DocumentLinks')


# ── the lease is there already ───────────────────────────────────────────────

def test_the_paper_of_a_lease_that_exists_is_put_there(writer, site):
    """The lease was typed in, the paper is found later."""
    ids = _stock(site.a)
    lease = _lease(writer, ids, StartDate='2024-01-01')
    page = writer.get(f"/leases?new=1&document={ids['doc']}").text
    text = plain(page)
    assert 'Gehört das Dokument zu einem vorhandenen Vertrag?' in text and 'Zu diesem Vertrag legen' in text
    assert page.index('Zu diesem Vertrag legen') < page.index('action="/leases/save"')
    answer = writer.post('/leases/attach', {'document': ids['doc'], 'lease': lease})
    assert answer.header('Location') == f'/leases?id={lease}'
    assert (value(site.a, 'SELECT COUNT(*) FROM Leases'), document(site)['Status']) == (1, 'confirmed')
    assert ('Lease', lease) in rows(site.a, 'SELECT EntityType, EntityID FROM DocumentLinks')
    assert 'Mietvertrag Brandt' in writer.get(f'/leases?id={lease}').text
    with contextlib.closing(open_client(site.a, 'test')) as db:
        assert receipts.lease_documents(db) == []


@pytest.mark.parametrize('changes, asked', [
    ({'PropertyID': 'A'}, False),                                                      # another flat
    ({'EndDate': '2024-01-31', 'StartDate': '2020-01-01'}, False),                     # the lease before
    ({'EndDate': '2024-02-15', 'StartDate': '2020-01-01'}, True)])
def test_only_a_lease_of_that_flat_at_that_time_is_asked_about(writer, site, changes, asked):
    ids = _stock(site.a)
    with contextlib.closing(open_client(site.a, 'test')) as db:
        other = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': 'Nora', 'LastName': 'Feld'})
    _lease(writer, ids, **{**changes, 'Tenant1': other, 'PropertyID': ids[changes.get('PropertyID', 'B')]})
    page = plain(writer.get(f"/leases?new=1&document={ids['doc']}").text)
    assert ('Zu diesem Vertrag legen' in page) is asked
    assert ('zuerst dort das Mietende eintragen' in page) is asked


def test_a_scan_without_a_date_asks_about_the_lease_of_the_flat(writer, site):
    ids = _stock(site.a, text=None)
    _lease(writer, ids)
    assert 'Zu diesem Vertrag legen' in writer.get(f"/leases?new=1&document={ids['doc']}").text


def test_a_scan_nobody_can_read_does_not_claim_to_have_filled_the_form(writer, site):
    ids = _stock(site.a, text=None)
    address = f"/leases?new=1&document={ids['doc']}"
    page = plain(writer.get(address).text)
    assert 'Vorbelegt aus' not in page and 'Zum Dokument „Mietvertrag Brandt“' in page and 'erst mit dem Speichern' in page
    save_document(writer, ids, ContactID=ids['tenant'])                                 # with what was typed there it is filled
    assert 'Vorbelegt aus „Mietvertrag Brandt“' in plain(writer.get(address).text)


def test_attaching_needs_both_to_exist(writer, reader, site):
    ids = _stock(site.a)
    lease = _lease(writer, ids)
    assert writer.post('/leases/attach', {'document': '99', 'lease': lease}).status == 404
    assert writer.post('/leases/attach', {'document': ids['doc'], 'lease': '99'}).status == 404
    assert reader.post('/leases/attach', {'document': ids['doc'], 'lease': lease}).status == 403
    assert value(site.a, "SELECT COUNT(*) FROM DocumentLinks WHERE EntityType = 'Lease'") == 0


def test_a_contract_that_has_its_lease_says_so_before_a_second_one_is_made(writer, site):
    """The back button of the browser shows the filled form once more."""
    ids = _stock(site.a)
    lease = _lease(writer, ids, document=ids['doc'])
    page = writer.get(f"/leases?new=1&document={ids['doc']}").text
    assert 'Dieses Dokument gehört schon zum Mietvertrag' in plain(page) and f'href="/leases?id={lease}"' in page
    assert 'Zu diesem Vertrag legen' not in page


# ── where one looks for it ───────────────────────────────────────────────────

def test_a_waiting_contract_stands_where_one_looks_for_the_lease(writer, site):
    ids = _stock(site.a)
    save_document(writer, ids)                                                          # "bestätigt" does not end it
    address = f"/leases?new=1&amp;document={ids['doc']}"
    listing = writer.get('/leases?year=2019').text                                      # whatever period is chosen
    assert f'href="{address}"' in listing and listing.index(address) < listing.index('class="listTable')
    for place in ('B', 'house'):
        page = writer.get(f'/properties?id={ids[place]}').text
        assert page.index(f'{address}&amp;property={ids[place]}') < page.index('action="/properties/save"'), place
    assert address not in writer.get(f"/properties?id={ids['A']}").text
    todo = writer.get('/').text
    assert re.search(r'<span class="kpi">1</span></td><td><a href="/leases">[^<]*nicht angelegt', todo)
    assert re.search(r'<span class="kpi">0</span></td><td><a href="[^"]*">Belege warten auf Bestätigung', todo)


def test_the_filters_of_the_papers_go_by_what_their_badges_say(writer, site):
    """The overview counts a waiting contract for itself. The list behind its other number must not hold it too."""
    ids = _stock(site.a)
    with contextlib.closing(open_client(site.a, 'test')) as db:
        files.store(db, 'Documents', 'Rechnung.pdf', b'%PDF-1.4 bill', values={
            'Status': 'read', 'DocumentTypes': 'invoice', 'Description': 'Rechnung Feger', 'DocumentDate': '2024-01-15'})
        db.update('Documents', ids['doc'], {'Status': 'read'})

    def listed(status):
        table = writer.get(f'/documents?status={status}&year=all').text.split('class="listTable')[1].split('</table>')[0]
        return [name for name in ('Mietvertrag Brandt', 'Rechnung Feger') if name in table]

    assert (listed('read'), listed('waiting'), listed('confirmed')) == (['Rechnung Feger'], ['Mietvertrag Brandt'], [])
    assert re.search(r'<span class="kpi">1</span></td><td><a href="[^"]*">Belege warten auf Bestätigung', writer.get('/').text)
    save_document(writer, ids)                                                          # "bestätigt" it is not yet
    assert (listed('waiting'), listed('confirmed')) == (['Mietvertrag Brandt'], [])
    assert 'status=waiting' in writer.get('/documents?status=&year=all').text
    _lease(writer, ids, document=ids['doc'])
    assert (listed('waiting'), listed('confirmed')) == ([], ['Mietvertrag Brandt'])
    assert 'status=waiting' not in writer.get('/documents?status=&year=all').text       # nothing waits, no filter for it
    assert 'class="pill active">Vertrag fehlt' in writer.get('/documents?status=waiting').text       # but never in secret


def test_a_contract_of_no_object_is_seen_although_the_list_is_filtered(writer, site):
    ids = _stock(site.a, 'Mietvertrag ohne Anschrift', linked_to=None)
    assert f"document={ids['doc']}" in writer.get(f"/leases?property={ids['A']}&filter=1").text


def test_filing_from_there_ends_it(writer, site):
    ids = _stock(site.a)
    back = f"/properties?id={ids['B']}"
    assert '"/documents/file-only"' in writer.get(back).text
    answer = writer.post('/documents/file-only', {'document': ids['doc'], 'back': back})
    assert answer.header('Location') == back and flash(writer.get(back))[1] == 'success'
    assert (document(site)['IsFiledOnly'], document(site)['Status']) == (1, 'confirmed')
    assert 'nur abgelegt' in writer.get(back).text and '"/documents/file-only"' not in writer.get(back).text
    assert writer.post('/documents/file-only', {'document': '99'}).status == 404


def test_a_deleted_lease_leaves_its_contract_waiting_again(writer, site):
    ids = _stock(site.a)
    lease = _lease(writer, ids, document=ids['doc'])
    writer.post('/leases/delete', {'id': lease})
    assert f"document={ids['doc']}" in writer.get('/leases').text


def test_the_reading_of_a_contract_fills_the_document_with_what_concerns_the_lease(writer, site, texts):
    """The period of a contract is the time of the lease, its contact the tenant, its day the day it was signed:
    not the birthday of the tenant, under which the paper was gone from the list of the year."""
    ids = _stock(site.a, doc_type='other')
    text = CONTRACT.replace('Frau Ida Brandt,', 'Frau Ida Brandt, geb. 03.04.1988,') + 'Beispielstadt, den 12.01.2024\n'
    drop(writer, [('Vertrag.pdf', paper(texts, text))])
    stored = document(site, value(site.a, 'SELECT MAX(ID) FROM Documents'))
    assert (stored['DocumentDate'], stored['PeriodFrom'], stored['PeriodTo'], stored['ContactID'], stored['PropertyID']) \
        == ('2024-01-12', '2024-02-01', None, ids['tenant'], ids['B'])
    notes = json.loads(stored['Reading'])['notes']
    assert not [note for note in notes if 'betrag' in note.lower() or 'erste Datum' in note], notes


def test_the_name_of_the_file_dates_a_contract_that_names_no_day(writer, site, texts):
    _stock(site.a, doc_type='other')
    text = CONTRACT.replace('Frau Ida Brandt,', 'Frau Ida Brandt, geb. 03.04.1988,')
    drop(writer, [('20240110 Vertrag.pdf', paper(texts, text))])
    assert value(site.a, 'SELECT DocumentDate FROM Documents ORDER BY ID DESC LIMIT 1') == '2024-01-10'


# ── the draft itself ─────────────────────────────────────────────────────────

def test_the_draft_keeps_apart_what_is_a_unit_and_what_is_a_house(db):
    house = properties.save(db, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'H', 'LandArea': 1.0,
                                       'LivingArea': 1.0, 'Street': 'Hauptstraße 1', 'IsActive': 1})
    unit = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'Abbreviation': 'H-1', 'ParentID': house,
                                      'IsActive': 1})
    alone = properties.save(db, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'E', 'LandArea': 1.0,
                                       'LivingArea': 1.0, 'IsActive': 1})
    document_id, _ = files.store(db, 'Documents', 'Mietvertrag.pdf', b'%PDF-1.4 x', values={'DocumentTypes': 'lease'})
    doc = dict(db.get('Documents', document_id))
    found = {place: receipts.lease_draft(db, doc, place).values.get('PropertyID') for place in (None, house, unit, alone)}
    assert found == {None: None, house: None, unit: unit, alone: alone}
    assert leases.list_all(db) == []
