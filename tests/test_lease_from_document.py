# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""A new lease filled from an uploaded tenancy agreement: the pages that offer it, the form
that shows what was read, and the link between the two that saving makes.

Nothing is stored by the reading itself: the form is filled, the user saves.
"""
import contextlib
import re

from tests.web_client import clean_state, flash, reader, rows, site, value, writer  # noqa: F401
from uimmo import contacts, files, properties
from uimmo.db import open_client

CONTRACT = '''Mietvertrag Nr. MV-2024-01
zwischen
Marta Eigner, Am Hang 4, 54321 Beispielstadt
- Vermieter -
und
Frau Ida Brandt, Lindenweg 3, 54323 Altbach
- Mieter -
Vermietet wird die Wohnung B im Haus Hauptstraße 1 in Beispielstadt. Sie wird von 2 Personen bezogen.
Das Mietverhältnis beginnt am 01.02.2024.
Grundmiete 700,00 EUR
Betriebskostenvorauszahlung 150,00 EUR
Heizkostenvorauszahlung 90,00 EUR
Gesamtmiete 940,00 EUR
Die Kaution beträgt 2.100,00 EUR.
'''


def _stock(client_id, text=CONTRACT, linked_to='unit', doc_type='lease'):
    """A house with two flats, landlord and tenant, and an uploaded contract. Returns the IDs."""
    ids = {}
    with contextlib.closing(open_client(client_id, 'test')) as db_:
        ids['house'] = properties.save(db_, None, {
            'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Haupt1', 'Street': 'Hauptstraße 1',
            'City': 'Beispielstadt', 'LandArea': 400.0, 'LivingArea': 200.0, 'Country': 'Deutschland', 'IsActive': 1})
        for letter in 'AB':
            ids[letter] = properties.save(db_, None, {
                'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': ids['house'],
                'Abbreviation': f'Haupt1-{letter}', 'Name': f'Wohnung {letter}', 'LivingArea': 100.0, 'IsActive': 1})
        ids['owner'] = contacts.save(db_, None, {'ContactType': 'Person', 'FirstName': 'Marta', 'LastName': 'Eigner',
                                                 'Country': 'Deutschland'})
        ids['tenant'] = contacts.save(db_, None, {'ContactType': 'Person', 'FirstName': 'Ida', 'LastName': 'Brandt',
                                                  'Country': 'Deutschland'})
        properties.add_ownership(db_, ids['house'], ids['owner'], 1, 1, '2015-01-01', None)
        links = {'unit': [('Property', ids['B'])], 'house': [('Property', ids['house'])], None: []}[linked_to]
        ids['doc'], _ = files.store(db_, 'Documents', 'Mietvertrag Brandt.pdf', b'%PDF-1.4 made up contract', links, values={
            'DocumentTypes': doc_type, 'DocumentDate': '2024-01-15', 'Description': 'Mietvertrag Brandt'})
        if text is not None:
            db_.execute('INSERT INTO DocumentTexts (DocumentID, Text) VALUES (?, ?)', (ids['doc'], text))
    return ids


def _field(page: str, name: str) -> str:
    """The value a form field of a page shows (input or chosen option)."""
    found = re.search(rf'<input[^>]*name="{name}"[^>]*>', page)
    if found:
        shown = re.search(r'value="([^"]*)"', found.group(0))
        return shown.group(1) if shown else ''
    box = re.search(rf'<select[^>]*name="{name}".*?</select>', page, re.S)
    chosen = re.search(r'<option[^>]*value="([^"]*)"[^>]*selected', box.group(0)) if box else None
    return chosen.group(1) if chosen else ''


def test_the_form_of_a_new_lease_is_filled_from_the_contract(writer, site):
    ids = _stock(site.a)
    page = writer.get(f"/leases?new=1&document={ids['doc']}").text
    assert 'Vorbelegt aus „Mietvertrag Brandt“' in page
    assert 'Mietvertrag speichern' in page and f'src="/file/document?id={ids["doc"]}#' in page        # the paper beside the form
    expected = {'PropertyID': str(ids['B']), 'Tenant1': str(ids['tenant']), 'Tenant2': '', 'Reference': 'MV-2024-01',
                'StartDate': '2024-02-01', 'EndDate': '', 'ColdRentCents': '700,00', 'OperatingAdvanceCents': '150,00',
                'HeatingAdvanceCents': '90,00', 'OtherCents': '', 'DepositCents': '2100,00', 'Persons': '2',
                'PaymentDay': '3', 'document': str(ids['doc'])}
    assert {name: _field(page, name) for name in expected} == expected
    assert 'Grundmiete 700,00 EUR' in page                        # the line each value comes from
    assert 'Die gelesenen Beträge ergeben die Gesamtmiete des Vertrags: 940,00' in page


def test_nothing_is_stored_before_the_form_is_saved(writer, site):
    ids = _stock(site.a)
    writer.get(f"/leases?new=1&document={ids['doc']}")
    writer.get(f"/documents?id={ids['doc']}&year=all")
    assert value(site.a, 'SELECT COUNT(*) FROM Leases') == 0
    assert value(site.a, "SELECT COUNT(*) FROM DocumentLinks WHERE EntityType = 'Lease'") == 0


def test_saving_links_the_document_to_the_lease(writer, site):
    ids = _stock(site.a)
    response = writer.post('/leases/save', {
        'document': ids['doc'], 'PropertyID': ids['B'], 'Tenant1': ids['tenant'], 'StartDate': '2024-02-01',
        'ColdRentCents': '700,00', 'OperatingAdvanceCents': '150,00', 'HeatingAdvanceCents': '90,00', 'Persons': '2'})
    assert response.status == 303
    lease = value(site.a, 'SELECT ID FROM Leases')
    assert rows(site.a, "SELECT DocumentID, EntityID FROM DocumentLinks WHERE EntityType = 'Lease'") == [(ids['doc'], lease)]
    assert rows(site.a, 'SELECT ColdRentCents, OperatingAdvanceCents, HeatingAdvanceCents, Persons FROM LeaseTerms') \
        == [(70000, 15000, 9000, 2)]
    page = writer.get(response.header('Location'))
    assert flash(page)[0] == 'Mietvertrag angelegt. Das Dokument ist mit dem Vertrag verknüpft.'
    assert 'Mietvertrag Brandt' in page.text                      # in the documents of the lease


def test_a_refused_form_keeps_its_document(writer, site):
    ids = _stock(site.a)
    response = writer.post('/leases/save', {'document': ids['doc'], 'PropertyID': ids['B'], 'Tenant1': ids['tenant'],
                                           'StartDate': '', 'ColdRentCents': '711,00'})
    assert response.status == 400
    assert _field(response.text, 'document') == str(ids['doc']) and _field(response.text, 'ColdRentCents') == '711,00'
    assert 'Vorbelegt aus „Mietvertrag Brandt“' in response.text
    assert value(site.a, "SELECT COUNT(*) FROM DocumentLinks WHERE EntityType = 'Lease'") == 0


def test_the_pages_that_lead_to_the_filled_form(writer, reader, site):
    ids = _stock(site.a)
    address = f"/leases?new=1&amp;document={ids['doc']}"
    assert f"{address}&amp;property={ids['B']}" in writer.get(f"/properties?id={ids['B']}").text       # the flat
    assert f"{address}&amp;property={ids['house']}" in writer.get(f"/properties?id={ids['house']}").text
    assert address not in writer.get(f"/properties?id={ids['A']}").text                                # another flat
    assert 'Speichern und weiter zum Mietvertrag' in writer.get(f"/documents?id={ids['doc']}&year=all").text   # the document
    assert f'{address}"' in writer.get('/leases?new=1').text                                           # the empty form
    for page in (f"/properties?id={ids['B']}", f"/documents?id={ids['doc']}&year=all", '/leases?new=1'):
        assert address not in reader.get(page).text, page
    assert 'Mietvertrag: gelesene Angaben' in reader.get(f"/documents?id={ids['doc']}&year=all").text


def test_once_linked_the_document_is_offered_no_more(writer, site):
    ids = _stock(site.a)
    writer.post('/leases/save', {'document': ids['doc'], 'PropertyID': ids['B'], 'Tenant1': ids['tenant'],
                                 'StartDate': '2024-02-01'})
    lease = value(site.a, 'SELECT ID FROM Leases')
    address = f"/leases?new=1&amp;document={ids['doc']}"
    for page in (f"/properties?id={ids['B']}", f"/documents?id={ids['doc']}&year=all", '/leases?new=1'):
        assert address not in writer.get(page).text, page
    assert f'href="/leases?id={lease}"' in writer.get(f"/documents?id={ids['doc']}&year=all").text


def test_the_unit_comes_from_where_the_document_hangs(writer, site):
    """A contract whose text names no flat, uploaded on the page of flat B."""
    ids = _stock(site.a, CONTRACT.replace('die Wohnung B im Haus Hauptstraße 1', 'eine Wohnung'))
    assert _field(writer.get(f"/leases?new=1&document={ids['doc']}").text, 'PropertyID') == str(ids['B'])


def test_a_document_of_the_house_takes_the_unit_from_its_text_or_leaves_it_open(writer, site):
    ids = _stock(site.a, linked_to='house')
    page = writer.get(f"/leases?new=1&document={ids['doc']}&property={ids['house']}").text
    assert _field(page, 'PropertyID') == str(ids['B'])
    for table in ('DocumentTexts', 'DocumentLinks'):
        with contextlib.closing(open_client(site.a, 'test')) as db_:
            db_.execute(f'DELETE FROM {table}')
    assert _field(writer.get(f"/leases?new=1&document={ids['doc']}").text, 'PropertyID') == ''


def test_the_page_of_a_unit_decides_the_unit(writer, site):
    ids = _stock(site.a, linked_to=None)
    page = writer.get(f"/leases?new=1&document={ids['doc']}&property={ids['A']}").text
    assert _field(page, 'PropertyID') == str(ids['A'])


def test_a_scan_without_text_still_becomes_the_document_of_the_lease(writer, site):
    ids = _stock(site.a, text=None)
    page = writer.get(f"/leases?new=1&document={ids['doc']}").text
    assert 'keinen lesbaren Text' in page
    assert _field(page, 'PropertyID') == str(ids['B']) and _field(page, 'ColdRentCents') == ''
    assert _field(page, 'Persons') == '1'
    assert 'keinen lesbaren Text' in writer.get(f"/documents?id={ids['doc']}&year=all").text


def test_a_tenant_without_a_contact_is_said_and_filled_in_as_a_new_one(writer, site):
    ids = _stock(site.a, CONTRACT.replace('Ida Brandt', 'Carla Neumann'))
    page = writer.get(f"/leases?new=1&document={ids['doc']}").text
    assert 'Im Vertrag als Mieter genannt: „Frau Carla Neumann, Lindenweg 3, 54323 Altbach“' in page
    assert 'Noch kein Kontakt: Neumann, Carla.' in page
    assert (_field(page, 'Tenant1'), _field(page, 'Tenant1FirstName'), _field(page, 'Tenant1LastName')) == ('new', 'Carla', 'Neumann')


def test_another_kind_of_document_fills_nothing_but_can_be_linked(writer, site):
    ids = _stock(site.a, doc_type='other')
    page = writer.get(f"/leases?new=1&document={ids['doc']}").text
    assert _field(page, 'ColdRentCents') == '' and 'Grundmiete' not in page
    assert 'Mietvertrag: gelesene Angaben' not in writer.get(f"/documents?id={ids['doc']}&year=all").text
    assert f"document={ids['doc']}" not in writer.get('/leases?new=1').text


def test_a_document_that_does_not_exist(writer, site):
    ids = _stock(site.a)
    assert writer.get('/leases?new=1&document=999').status == 404
    form = {'document': '999', 'PropertyID': ids['B'], 'Tenant1': ids['tenant'], 'StartDate': '2024-02-01'}
    assert writer.post('/leases/save', form).status == 404
    assert value(site.a, 'SELECT COUNT(*) FROM Leases') == 0


def test_the_document_of_an_existing_lease_is_not_changed_by_a_form(writer, site):
    """``document`` belongs to a new lease: editing one must not link whatever number a form carries."""
    ids = _stock(site.a)
    writer.post('/leases/save', {'PropertyID': ids['B'], 'Tenant1': ids['tenant'], 'StartDate': '2024-02-01'})
    lease = value(site.a, 'SELECT ID FROM Leases')
    writer.post('/leases/save', {'id': lease, 'document': ids['doc'], 'PropertyID': ids['B'], 'Tenant1': ids['tenant'],
                                 'StartDate': '2024-03-01'})
    assert value(site.a, 'SELECT StartDate FROM Leases') == '2024-03-01'
    assert value(site.a, "SELECT COUNT(*) FROM DocumentLinks WHERE EntityType = 'Lease'") == 0


def test_a_reader_cannot_save(reader, site):
    ids = _stock(site.a)
    form = {'document': ids['doc'], 'PropertyID': ids['B'], 'Tenant1': ids['tenant'], 'StartDate': '2024-02-01'}
    assert reader.post('/leases/save', form).status == 403


def test_what_the_contract_says_is_shown_as_text_and_never_as_markup(writer, site):
    ids = _stock(site.a, CONTRACT.replace('Frau Ida Brandt', '<script>alert(1)</script> Carla <b>Neu'))
    for address in (f"/leases?new=1&document={ids['doc']}", f"/documents?id={ids['doc']}&year=all"):
        page = writer.get(address).text
        assert '<script>alert' not in page and '&lt;script&gt;alert(1)' in page
