# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The form of a document asks for what its kind of document has.

Amount, issuer, cost type, who bears the cost and the labour share belong to a bill. A tenancy
agreement, a plan or a letter has none of them: the reader must not find them there, the form
must not ask for them, and saving must not touch them.
"""
import contextlib
import json
import re
from pathlib import Path

from tests.web_client import clean_state, flash, rows, site, value, writer  # noqa: F401
from uimmo import files, receipts
from uimmo.db import open_client
from uimmo.web.pages_documents import VOUCHER_FIELDS

CONTRACT = ('Mietvertrag\nzwischen Marta Eigner - Vermieter - und Ida Brandt - Mieter -\nMietbeginn: 01.11.2021\n'
            'Vermietet wird die Wohnung EG rechts, verwaltet von der Hausverwaltung Beispiel GmbH, Marktplatz 9.\n'
            'Kaltmiete 1.000,00 EUR\nBetriebskostenvorauszahlung 300,00 EUR\nGesamtmiete 1.300,00 EUR\n'
            'Schönheitsreparaturen und Instandhaltung trägt der Mieter. Lohnkosten 80,00 EUR je Stunde.\n')
INVOICE = ('Malerbetrieb Pinsel GmbH\nRechnung Nr. 2025-044\nRechnungsdatum: 14.03.2025\nReparatur Treppenhaus\n'
           'Lohnkosten 300,00 EUR\nRechnungsbetrag 476,00 EUR\n')


def _read(client_id, name: str, text: str) -> int:
    """A stored document with this text, read by the rules."""
    with contextlib.closing(open_client(client_id, 'test')) as db_:
        document, _ = files.store(db_, 'Documents', name, f'%PDF-1.4 {name}'.encode())
        db_.execute('INSERT INTO DocumentTexts (DocumentID, Text) VALUES (?, ?)', (document, text))
        receipts.read_document(db_, document)
    return document


def _row(page: str, name: str) -> str:
    """The opening tag of the table row that holds a field."""
    found = re.search(rf'<tr[^>]*>(?=<td>[^<]*</td><td>(?:<div[^>]*>)?<(?:input|select|label)[^>]*name="{name}")', page)
    assert found, name
    return found.group(0)


def test_a_contract_is_read_as_no_bill(writer, site):
    """Its rent is no amount to pay, "Instandhaltung" in a clause is no cost type, an hourly rate no labour share."""
    document = _read(site.a, 'scan.pdf', CONTRACT)
    stored = rows(site.a, 'SELECT DocumentTypes, BaseType, AmountCents, CostTypeID, LaborCents, CostBearer FROM Documents')
    assert stored == [('lease', 'basic', None, None, 0, '')]
    # nobody issued it; the scanner gave the file no name, so the tenant does
    assert rows(site.a, 'SELECT CounterpartyName, Description FROM Documents') == [('', 'Mietvertrag Brandt')]
    reading = json.loads(value(site.a, 'SELECT Reading FROM Documents'))
    assert not {'amount', 'cost_type_id', 'labor', 'counterparty_name'} & set(reading['fields'])
    page = writer.get(f'/documents?id={document}&year=all').text
    assert 'Kostenart</td>' not in page.split('Erkennung')[-1]


def test_a_bill_is_still_read_as_one(writer, site):
    _read(site.a, 'scan.pdf', INVOICE)
    stored = rows(site.a, 'SELECT DocumentTypes, BaseType, AmountCents, LaborCents FROM Documents')
    assert stored == [('invoice', 'voucher', 47600, 30000)]


def test_the_ground_floor_is_no_company(writer, site):
    """ "EG" in a line near the top made that line the issuer: "eG" is a legal form, "EG" a floor."""
    _read(site.a, 'scan.pdf', 'Rechnung Nr. 77\nLeistungsort: Wohnung EG rechts\nRechnungsbetrag 50,00 EUR\n')
    _read(site.a, 'scan2.pdf', 'Rechnung Nr. 78\nWohnungsbau Beispiel eG\nRechnungsbetrag 60,00 EUR\n')
    assert rows(site.a, 'SELECT CounterpartyName FROM Documents ORDER BY ID') == [('',), ('Wohnungsbau Beispiel eG',)]


def test_the_name_of_the_upload_describes_a_document_the_reading_knows_less_about(writer, site):
    _read(site.a, '20211031 Mietvertrag Maier, Schulz.pdf', CONTRACT)
    assert rows(site.a, 'SELECT Description, DocumentDate FROM Documents') == [('Mietvertrag Maier, Schulz', '2021-10-31')]
    assert value(site.a, 'SELECT FileName FROM Documents') == '20211031 - ohne Zuordnung - Mietvertrag Maier, Schulz - 1.pdf'


def test_the_form_of_a_contract_hides_what_only_a_bill_has(writer, site):
    document = _read(site.a, 'scan.pdf', CONTRACT)
    page = writer.get(f'/documents?id={document}&year=all').text
    for name in VOUCHER_FIELDS:
        assert 'data-only-for="BaseType=voucher"' in _row(page, name) and ' hidden' in _row(page, name), name
    for name in ('DocumentDate', 'Description', 'ContactID', 'PropertyID', 'PeriodFrom', 'PeriodTo', 'BaseType'):
        assert _row(page, name) == '<tr>', name


def test_the_form_of_a_bill_shows_everything(writer, site):
    document = _read(site.a, 'scan.pdf', INVOICE)
    page = writer.get(f'/documents?id={document}&year=all').text
    for name in VOUCHER_FIELDS:
        assert _row(page, name) == '<tr data-only-for="BaseType=voucher">', name


def test_saving_a_contract_neither_checks_nor_changes_the_fields_of_a_bill(writer, site):
    """The hidden rows are still sent by the browser. A document that was a bill before keeps its values."""
    document = _read(site.a, 'scan.pdf', INVOICE)
    before = rows(site.a, f"SELECT {', '.join(VOUCHER_FIELDS)} FROM Documents")
    response = writer.post('/documents/save', {
        'id': document, 'DocumentTypes': ['lease'], 'BaseType': 'basic', 'DocumentDate': '2021-10-31',
        'Description': 'Mietvertrag Brandt', 'AmountCents': 'viel', 'CounterpartyIBAN': 'DE00 keine IBAN',
        'LaborCents': '-1', 'CostTypeID': '99999', 'CostBearer': 'niemand', 'InvoiceNumber': 'x' * 500})
    assert response.status == 303
    assert rows(site.a, f"SELECT {', '.join(VOUCHER_FIELDS)} FROM Documents") == before
    assert rows(site.a, 'SELECT DocumentTypes, BaseType, Description, Status FROM Documents') \
        == [('lease', 'basic', 'Mietvertrag Brandt', 'confirmed')]
    assert value(site.a, 'SELECT COUNT(*) FROM ContactBankAccounts') == 0


def test_saving_a_bill_checks_them_as_before(writer, site):
    document = _read(site.a, 'scan.pdf', INVOICE)
    form = {'id': document, 'DocumentTypes': ['invoice'], 'BaseType': 'voucher', 'DocumentDate': '2025-03-14',
            'AmountCents': '476,00', 'CounterpartyIBAN': 'DE00 keine IBAN'}
    response = writer.post('/documents/save', form)
    assert response.status == 400 and 'keine gültige IBAN' in flash(response)[0]
    assert writer.post('/documents/save', {**form, 'CounterpartyIBAN': '', 'LaborCents': '120,00'}).status == 303
    assert rows(site.a, 'SELECT AmountCents, LaborCents, Status FROM Documents') == [(47600, 12000, 'confirmed')]


def test_a_contract_can_be_made_a_bill_and_then_takes_the_fields(writer, site):
    document = _read(site.a, 'scan.pdf', CONTRACT)
    response = writer.post('/documents/save', {'id': document, 'DocumentTypes': ['invoice'], 'BaseType': 'voucher',
                                              'DocumentDate': '2021-10-31', 'AmountCents': '1.300,00'})
    assert response.status == 303
    assert value(site.a, 'SELECT AmountCents FROM Documents') == 130000
    page = writer.get(f'/documents?id={document}&year=all').text
    assert ' hidden' not in _row(page, 'AmountCents')


def test_the_script_follows_the_select_that_decides_the_rows():
    """Without the script every row would stay as the server drew it until the form is saved."""
    script = (Path(__file__).resolve().parent.parent / 'uimmo' / 'web' / 'static' / 'app.js').read_text(encoding='utf-8')
    body = script.split('function showRowsFor(form)')[1].split('\n  }\n')[0]
    assert "tr[data-only-for]" in body and 'row.hidden = control.value !== parts[1]' in body
    assert 'showRowsFor(e.target.form)' in script
    style = (Path(__file__).resolve().parent.parent / 'uimmo' / 'web' / 'static' / 'immo.css').read_text(encoding='utf-8')
    assert '.form-table tr[hidden]' in style
