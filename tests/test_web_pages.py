# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Pages of the web layer on demo data: markup rules, XSS, saving a property, statement import, booking, SQL console, export.

Everything runs through ``http.process`` without a socket. Names, IBANs and amounts are made up.
"""
import contextlib
import csv
import io
import json
import re
import sqlite3
import zipfile
from html import unescape

import pytest

from tests.web_client import (PASSWORD, Client, admin, clean_state, counts, flash, get_paths, rows,  # noqa: F401
                              reader, site, stranger, value, writer, demo)
from uimmo import banking, contacts, files, pdfgen, properties, receipts, system
from uimmo.db import open_client
from uimmo.demo import papers
from uimmo.util import make_iban
from uimmo.web import http

EVIL = '<script>alert(1)</script>"\'><img src=x onerror=alert(1)>'
OWN_IBAN = make_iban('DE', '123456789012345678')
OTHER_IBAN = make_iban('DE', '987654321098765432')
PROPERTY_FORM = {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Page-1', 'LandArea': '500',
                 'LivingArea': '120', 'Country': 'Deutschland', 'ShareTotal': '10000', 'IsActive': '1'}

TAG = re.compile(r'<([a-zA-Z][a-zA-Z0-9-]*)((?:\s+[^\s"\'<>/=]+(?:\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s"\'=<>`]+))?)*)\s*/?>')
ATTRIBUTE = re.compile(r'([^\s"\'<>/=]+)(?:\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s"\'=<>`]+)))?')
SCRIPT_BODY = re.compile(r'<script\b[^>]*>(.*?)</script>', re.S | re.I)
ID_TABLES = {'/properties': 'Properties', '/contacts': 'Contacts', '/leases': 'Leases', '/accounts': 'BankAccounts',
             '/transactions': 'BankTransactions', '/documents': 'Documents', '/pictures': 'Pictures',
             '/settlements': 'Settlements', '/transactions/rules': 'BookingRules', '/masterdata/meters': 'Meters'}


@contextlib.contextmanager
def client_db(client_id):
    """The database of a client for direct set-up."""
    with contextlib.closing(open_client(client_id, 'test')) as db:
        yield db


def markup_problems(text: str) -> list:
    """What breaks the content security policy in a page: inline script or style, event attributes, javascript: links."""
    problems = []
    for found in TAG.finditer(text):
        name, attributes = found.group(1).lower(), found.group(2)
        if name == 'style':
            problems.append('style element')
        has_source = False
        for attribute in ATTRIBUTE.finditer(attributes):
            key = attribute.group(1).lower()
            val = unescape(next((g for g in attribute.groups()[1:] if g is not None), ''))
            if key == 'src':
                has_source = True
            if key.startswith('on'):
                problems.append(f'event attribute {key} on <{name}>')
            if key == 'style':
                problems.append(f'style attribute on <{name}>')
            if val.strip().lower().replace('\t', '').startswith('javascript:'):
                problems.append(f'javascript: in {key} of <{name}>')
        if name == 'script' and not has_source:
            problems.append('script without src')
    problems += [f'script with content: {body[:40]!r}' for body in SCRIPT_BODY.findall(text) if body.strip()]
    return problems


def demo_urls(site_ids) -> list:
    """Every GET address with the period 'all', and with the first record opened where the page has records."""
    urls = []
    for path in get_paths():
        urls.append(f'{path}?year=all')
        if path in ID_TABLES:
            first = value(site_ids.a, f'SELECT MIN(ID) FROM {ID_TABLES[path]}')
            if first:
                urls.append(f'{path}?year=all&id={first}')
    urls += [f'/admin/users?id={system.list_users()[0]["ID"]}', f'/admin/clients?id={site_ids.a}']
    return urls


def html_pages(browser, urls) -> dict:
    """``{address: response}`` of the answers that are HTML pages."""
    answers = {url: browser.get(url) for url in urls}
    return {url: r for url, r in answers.items() if r.body and r.header('Content-Type', '').startswith('text/html')}


# ── markup rules ─────────────────────────────────────────────────────────────

def test_every_page_has_a_strict_content_security_policy(demo, site):
    """Each HTML page carries a CSP header without 'unsafe-inline' and 'unsafe-eval'."""
    pages = html_pages(demo, demo_urls(site))
    assert len(pages) >= 25
    wrong = {}
    for url, response in pages.items():
        policy = response.header('Content-Security-Policy') or ''
        if not policy or "'unsafe-inline'" in policy or "'unsafe-eval'" in policy:
            wrong[url] = policy
    assert wrong == {}


def test_no_page_has_inline_script_style_handlers_or_javascript_links(demo, site):
    """No <script> with content, no on* or style attribute, no javascript: link on any page."""
    pages = html_pages(demo, demo_urls(site))
    assert len(pages) >= 25
    found = {url: markup_problems(r.text) for url, r in pages.items()}
    assert {url: p for url, p in found.items() if p} == {}


def test_the_markup_check_finds_what_it_looks_for():
    """The checker itself: it reports each kind of violation and passes a clean page."""
    assert markup_problems('<script>x()</script>')
    assert markup_problems('<a href="javascript:alert(1)">x</a>')
    assert markup_problems('<img src=x onerror=alert(1)>')
    assert markup_problems('<p style="color:red">x</p>')
    assert markup_problems('<script src="/a.js">x()</script>')
    assert markup_problems('<a href="/x" class="pill">x</a><script src="/static/app.js?v=1"></script>') == []


def test_every_page_loads_only_its_own_script(demo):
    """The one script of a page is /static/app.js."""
    sources = re.findall(r'<script[^>]*\ssrc="([^"]*)"', demo.get('/properties').text)
    assert [s.split('?')[0] for s in sources] == ['/static/app.js']


# ── the accounts under the master data ───────────────────────────────────────

def _header_row(page: str, start: str, end: str) -> list:
    """The links of a row of the header, and the page one is on in brackets."""
    row = re.search(f'{re.escape(start)}(.*?){re.escape(end)}', page, re.S).group(1)
    return [f'[{on}]' if on else link for link, on in re.findall(r'<a href="[^"]*">([^<]*)</a>|<span class="activePage">([^<]*)</span>', row)]


def test_the_accounts_have_no_place_of_their_own_in_the_main_menu(reader):
    """Asked for by the owner of a stock."""
    menu = _header_row(reader.get('/accounts').text, '<nav class="menuLinks">', '</nav>')
    assert 'Konten' not in menu and '[Stammdaten]' in menu and 'Buchungen' in menu
    assert 'Konten' not in _header_row(reader.get('/').text, '<nav class="menuLinks">', '</nav>')


@pytest.mark.parametrize('address, name', [('/masterdata', 'Kostenarten'), ('/accounts', 'Konten'),
                                           ('/masterdata/keys', 'Umlageschlüssel je Objekt'), ('/masterdata/meters', 'Zähler')])
def test_every_page_of_the_master_data_leads_to_the_others(reader, address, name):
    names = ['Kostenarten', 'Konten', 'Umlageschlüssel je Objekt', 'Zähler']
    assert _header_row(reader.get(address).text, '<div class="menu2">', '<div class="menu3">') \
        == [f'[{n}]' if n == name else n for n in names]


def test_a_refused_account_is_shown_in_the_same_place(writer):
    page = writer.post('/accounts/save', {'Name': '', 'AccountType': 'Rent', 'IsActive': '1'})
    assert page.status == 400
    assert _header_row(page.text, '<div class="menu2">', '<div class="menu3">')[1] == '[Konten]'


# ── XSS ──────────────────────────────────────────────────────────────────────

def _evil_data(site) -> dict:
    """Records whose texts are an attack string, made with the domain functions. Returns the IDs."""
    ids = {}
    with client_db(site.a) as db:
        ids['contact'] = contacts.save(db, None, {'ContactType': 'Company', 'Company': EVIL, 'LastName': EVIL,
                                                  'Street': EVIL, 'Notes': EVIL})
        ids['property'] = properties.save(db, None, {
            'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': EVIL, 'Name': EVIL, 'Street': EVIL,
            'LandArea': 100.0, 'LivingArea': 50.0, 'ShareTotal': 10000, 'Country': 'Deutschland', 'Notes': EVIL})
        ids['account'] = banking.save_account(db, None, {'Name': EVIL, 'AccountType': 'Giro', 'IBAN': OWN_IBAN,
                                                         'Holder': EVIL, 'BankName': EVIL})
        banking.import_rows(db, ids['account'], [{
            'BookingDate': '2025-03-03', 'ValueDate': '2025-03-03', 'AmountCents': -12050, 'CounterpartyName': EVIL,
            'CounterpartyIBAN': OTHER_IBAN, 'Purpose': EVIL, 'EndToEndID': '', 'MandateRef': '', 'CreditorID': '',
            'BankRef': ''}], 'evil.xml', 'camt')
        ids['transaction'] = db.val('SELECT MAX(ID) FROM BankTransactions')
        cost = db.val("SELECT ID FROM CostTypes WHERE Kind = 'expense' ORDER BY ID LIMIT 1")
        banking.book(db, ids['transaction'], [{'AmountCents': -12050, 'CostTypeID': cost, 'PropertyID': ids['property'],
                                               'ContactID': ids['contact'], 'Text': EVIL}])
        banking.import_rows(db, ids['account'], [{
            'BookingDate': '2025-03-04', 'ValueDate': '2025-03-04', 'AmountCents': 5000, 'CounterpartyName': EVIL,
            'CounterpartyIBAN': OTHER_IBAN, 'Purpose': EVIL + ' open', 'EndToEndID': '', 'MandateRef': '',
            'CreditorID': '', 'BankRef': ''}], 'evil2.xml', 'camt')
        ids['open'] = db.val('SELECT MAX(ID) FROM BankTransactions')
        document = pdfgen.Document(title=EVIL)
        document.text(f'{EVIL} Rechnung Nr. 4711 Rechnungsbetrag 119,00 EUR')
        ids['document'], _ = files.store(db, 'Documents', 'evil.pdf', document.render(), links=[('Property', ids['property'])],
                                         values={'Description': EVIL, 'CounterpartyName': EVIL, 'InvoiceNumber': EVIL})
        receipts.read_document(db, ids['document'])
        try:
            import io as _io
            from PIL import Image
            buffer = _io.BytesIO()
            Image.new('RGB', (8, 8), (200, 30, 30)).save(buffer, 'PNG')
            ids['picture'], _ = files.store(db, 'Pictures', 'evil.png', buffer.getvalue(), links=[('Property', ids['property'])],
                                            values={'Description': EVIL})
        except ImportError:
            pass
        db.set_setting('sender_name', EVIL)
    return ids


def test_attack_strings_never_become_markup(admin, site):
    """With an attack string in contact, property, account, transaction, booking, document and picture, no page shows it as markup."""
    ids = _evil_data(site)
    system.create_user('evil', PASSWORD, EVIL)
    system.create_client(EVIL)
    urls = [f'{path}?year=all' for path in get_paths()]
    urls += [f'/properties?year=all&id={ids["property"]}', f'/contacts?year=all&id={ids["contact"]}',
             f'/accounts?year=all&id={ids["account"]}', f'/transactions?year=all&id={ids["transaction"]}',
             f'/transactions?year=all&id={ids["open"]}', f'/documents?year=all&id={ids["document"]}',
             f'/transactions/journal?year=all&property={ids["property"]}', f'/admin/users?id={system.list_users()[0]["ID"]}',
             f'/admin/clients?id={site.b}']
    if 'picture' in ids:
        urls.append(f'/pictures?year=all&id={ids["picture"]}')
    answers = {url: admin.get(url) for url in urls}
    pages = {url: r for url, r in answers.items() if r.body and r.header('Content-Type', '').startswith('text/html')}
    assert len(pages) >= 25
    leaked = [url for url, r in pages.items() if '<script>alert(1)' in r.text or '<img src=x' in r.text]
    assert leaked == []
    assert {url: markup_problems(r.text) for url, r in pages.items() if markup_problems(r.text)} == {}
    escaped = '&lt;script&gt;alert(1)'
    for key, url in (('property', f'/properties?year=all&id={ids["property"]}'), ('contact', f'/contacts?year=all&id={ids["contact"]}'),
                     ('account', f'/accounts?year=all&id={ids["account"]}'),
                     ('transaction', f'/transactions?year=all&id={ids["transaction"]}'),
                     ('document', f'/documents?year=all&id={ids["document"]}')):
        assert escaped in pages[url].text, f'{key}: {url}'
    if 'picture' in ids:
        assert escaped in pages[f'/pictures?year=all&id={ids["picture"]}'].text


def test_an_attack_string_in_a_posted_field_comes_back_escaped(writer, site):
    """A wrong form that holds an attack string in the street is shown again with the text escaped."""
    form = {**PROPERTY_FORM, 'Abbreviation': '', 'Street': EVIL}
    response = writer.post('/properties/save', form)
    assert response.status == 400
    assert '<img src=x' not in response.text and '<script>alert(1)' not in response.text
    assert markup_problems(response.text) == []
    assert '&lt;img src=x' in response.text


# ── saving a property ────────────────────────────────────────────────────────

def test_a_valid_property_is_saved_and_opened(writer, site):
    """A valid form gives 303 to /properties?id=N, and the row exists with its values."""
    response = writer.post('/properties/save', {**PROPERTY_FORM, 'Street': 'Teststrasse 5'})
    new_id = value(site.a, "SELECT ID FROM Properties WHERE Abbreviation = 'Page-1'")
    assert new_id and (response.status, response.header('Location')) == (303, f'/properties?id={new_id}')
    assert rows(site.a, 'SELECT Street, LandArea, LivingArea FROM Properties') == [('Teststrasse 5', 500.0, 120.0)]
    assert flash(writer.get(f'/properties?id={new_id}')) == ('Gespeichert.', 'success')


def test_a_property_without_abbreviation_shows_the_error_and_keeps_the_input(writer, site):
    """Without the abbreviation: 400, the message names the field, the street typed in is still in the form."""
    response = writer.post('/properties/save', {**PROPERTY_FORM, 'Abbreviation': '', 'Street': 'Teststrasse 5'})
    assert response.status == 400
    text, kind = flash(response)
    assert kind == 'error' and 'Kürzel' in text
    assert re.search(r'name="Street" value="Teststrasse 5"', response.text)
    assert counts(site.a)['Properties'] == 0


def test_a_duplicate_abbreviation_is_refused(writer, site):
    """A second property with the same abbreviation (other case) is refused with 400."""
    writer.post('/properties/save', PROPERTY_FORM)
    response = writer.post('/properties/save', {**PROPERTY_FORM, 'Abbreviation': 'page-1'})
    assert response.status == 400 and flash(response)[1] == 'error'
    assert counts(site.a)['Properties'] == 1


@pytest.mark.parametrize('field, bad', [('LandArea', 'abc'), ('LivingArea', '-5'), ('ShareTotal', '1.5'),
                                        ('OwnershipType', 'Nonsense'), ('ObjectType', '')])
def test_bad_property_values_are_refused(writer, site, field, bad):
    """Unreadable or impossible values give 400 and store nothing."""
    response = writer.post('/properties/save', {**PROPERTY_FORM, field: bad})
    assert response.status == 400
    assert counts(site.a)['Properties'] == 0


def test_a_property_is_changed_by_its_id(writer, site):
    """Saving with the id updates the row and does not make a second one."""
    writer.post('/properties/save', PROPERTY_FORM)
    new_id = value(site.a, 'SELECT ID FROM Properties')
    response = writer.post('/properties/save', {**PROPERTY_FORM, 'id': new_id, 'Name': 'Changed'})
    assert response.status == 303
    assert rows(site.a, 'SELECT Name FROM Properties') == [('Changed',)]


def test_a_property_is_deleted(writer, site):
    """POST /properties/delete removes the row and goes to the list."""
    writer.post('/properties/save', PROPERTY_FORM)
    new_id = value(site.a, 'SELECT ID FROM Properties')
    response = writer.post('/properties/delete', {'id': new_id})
    assert (response.status, response.header('Location')) == (303, '/properties')
    assert counts(site.a)['Properties'] == 0


def test_deleting_an_unknown_property_does_not_crash(writer):
    """An id that does not exist gives a 404 page, not an error."""
    assert writer.post('/properties/delete', {'id': '9999'}).status == 404
    assert writer.post('/properties/delete', {'id': 'x'}).status == 404


def test_a_page_with_a_strange_id_does_not_crash(writer):
    """Ids that are no numbers or do not exist show the plain list."""
    for query in ('id=abc', 'id=999999', 'id=-1', 'id=1%27', 'id=' + '9' * 40):
        assert writer.get('/properties?' + query).status == 200


# ── statement import ─────────────────────────────────────────────────────────

IMPORT_ROWS = [
    {'BookingDate': '2025-03-03', 'ValueDate': '2025-03-03', 'AmountCents': 120000, 'CounterpartyName': 'Test Mieter',
     'CounterpartyIBAN': OTHER_IBAN, 'Purpose': 'Miete Maerz Testwohnung', 'EndToEndID': '', 'MandateRef': '',
     'CreditorID': '', 'BankRef': ''},
    {'BookingDate': '2025-03-05', 'ValueDate': '2025-03-05', 'AmountCents': -4550, 'CounterpartyName': 'Test Stadtwerke',
     'CounterpartyIBAN': OTHER_IBAN, 'Purpose': 'Abschlag Testwasser', 'EndToEndID': '', 'MandateRef': '',
     'CreditorID': '', 'BankRef': ''},
    {'BookingDate': '2025-03-07', 'ValueDate': '2025-03-07', 'AmountCents': -9900, 'CounterpartyName': 'Test Versicherung',
     'CounterpartyIBAN': OTHER_IBAN, 'Purpose': 'Gebaeudeversicherung Test', 'EndToEndID': '', 'MandateRef': '',
     'CreditorID': '', 'BankRef': ''},
]


@pytest.fixture
def statement(writer, site):
    """A bank account of client A and a camt file with three rows for it."""
    with client_db(site.a) as db:
        account = banking.save_account(db, None, {'Name': 'Test Rent', 'AccountType': 'Rent', 'IBAN': OWN_IBAN})
    return account, papers.camt_statement(IMPORT_ROWS, OWN_IBAN, 0, 'T1')


def _upload(browser, data, name='statement.xml'):
    return browser.post('/transactions/import/upload', files=[('file', name, data, 'application/xml')])


def _token(response) -> str:
    found = re.fullmatch(r'/transactions/import\?token=([0-9a-f]{32})', response.header('Location') or '')
    assert found, response.header('Location')
    return found.group(1)


def test_an_upload_leads_to_a_preview_with_the_rows(writer, statement):
    """The upload answers 303 to the import page with a 32-hex token; the preview lists the three purposes as 'neu'."""
    response = _upload(writer, statement[1])
    assert response.status == 303
    page = writer.get(f'/transactions/import?token={_token(response)}')
    assert page.status == 200
    for row in IMPORT_ROWS:
        assert row['Purpose'] in page.text
    assert page.text.count('bg-green">neu<') == 3
    assert 'Neue Umsätze importieren' in page.text


def test_a_statement_of_an_unknown_account_says_where_to_enter_it(writer):
    """The accounts are no longer in the main menu: who needs one here is led there."""
    page = writer.get(f"/transactions/import?token={_token(_upload(writer, papers.camt_statement(IMPORT_ROWS, OTHER_IBAN, 0, 'T1')))}")
    told = re.search(r'<p class="errorColor">(.*?)</p>', page.text).group(1)
    assert '<a href="/accounts?new=1">Stammdaten → Konten</a>' in told


def test_the_preview_stores_nothing(writer, statement, site):
    """Before the confirmation no transaction exists."""
    _upload(writer, statement[1])
    assert counts(site.a)['BankTransactions'] == 0


def test_the_confirmation_stores_the_three_rows(writer, statement, site):
    """POST /transactions/import/confirm stores 3 rows for the account and removes the staged file."""
    token = _token(_upload(writer, statement[1]))
    response = writer.post('/transactions/import/confirm', {'token': token})
    assert response.status == 303
    assert rows(site.a, 'SELECT BankAccountID, COUNT(*) FROM BankTransactions GROUP BY BankAccountID') == [(statement[0], 3)]
    assert flash(writer.get('/transactions'))[0].startswith('3 Umsätze importiert')
    assert writer.get(f'/transactions/import?token={token}').status == 404


def test_the_same_file_again_shows_only_duplicates(writer, statement, site):
    """After an import the same file shows 'doppelt' for every row and offers no import button."""
    writer.post('/transactions/import/confirm', {'token': _token(_upload(writer, statement[1]))})
    page = writer.get(f'/transactions/import?token={_token(_upload(writer, statement[1]))}')
    assert page.text.count('bg-gray">doppelt<') == 3
    assert 'Neue Umsätze importieren' not in page.text


def test_a_confirmed_duplicate_adds_nothing(writer, statement, site):
    """Confirming the second upload leaves three rows."""
    writer.post('/transactions/import/confirm', {'token': _token(_upload(writer, statement[1]))})
    writer.post('/transactions/import/confirm', {'token': _token(_upload(writer, statement[1]))})
    assert counts(site.a)['BankTransactions'] == 3


@pytest.mark.parametrize('token', ['a' * 32, '../x', '..%2Fx', '', 'A' * 32, 'a' * 31, '../../immo', 'a' * 32 + '/..'])
def test_an_unknown_or_malformed_token_gives_404(writer, statement, token):
    """Preview and confirmation refuse tokens that are no staged upload; the path never leaves the import folder."""
    if token:
        assert writer.get('/transactions/import?token=' + token).status == 404
    assert writer.post('/transactions/import/confirm', {'token': token}).status == 404


def test_a_file_that_is_no_statement_is_refused(writer, statement, site):
    """A text file without bank rows gives a message of type error and stages nothing."""
    response = _upload(writer, b'this is not a statement', 'x.txt')
    assert response.status == 303 and response.header('Location') == '/'
    assert flash(writer.get('/transactions/import'))[1] == 'error'
    assert counts(site.a)['BankTransactions'] == 0


def test_an_upload_without_a_file_is_refused(writer, statement):
    """No file part gives the message 'Bitte eine Datei wählen.'."""
    writer.post('/transactions/import/upload', {'account': ''}, files=None)
    assert flash(writer.get('/transactions/import')) == ('Bitte eine Datei wählen.', 'error')


def test_a_reader_cannot_upload(reader, statement):
    """Uploading a statement needs the role write."""
    assert _upload(reader, statement[1]).status == 403


# ── the drop area for statements ─────────────────────────────────────────────

DROP = {'Accept': 'application/json'}
ZONE = 'data-dropzone="/transactions/import/upload"'


def _dropped(browser, files):
    """What the script of the page sends when files are dropped: every file as ``file``, the answer as JSON."""
    return browser.post('/transactions/import/upload', files=[('file', name, data, 'application/octet-stream')
                                                             for name, data in files], headers=DROP)


def test_the_pages_of_the_bank_show_the_drop_area(writer, reader, one_transaction):
    """With and without a chosen movement, and on the import page - for those who may import."""
    pages = ('/transactions?year=all', f'/transactions?id={one_transaction[0]}&year=all', '/transactions/import')
    for address in pages:
        page = writer.get(address).text
        assert page.count(ZONE) == 1 and 'Kontoauszüge hochladen' in page, address
        assert re.search(ZONE + r'[^>]*>[^<]*<input type="file" multiple', page), address      # several files at once
        assert ZONE not in reader.get(address).text, address


def test_a_dropped_file_is_answered_with_the_address_of_its_preview(writer, statement, site):
    response = _dropped(writer, [('statement.xml', statement[1])])
    assert response.status == 200 and response.header('Content-Type').startswith('application/json')
    address = json.loads(response.text)['redirect']
    assert re.fullmatch(r'/transactions/import\?token=[0-9a-f]{32}', address)
    assert writer.get(address).text.count('bg-green">neu<') == 3
    assert counts(site.a)['BankTransactions'] == 0


def test_several_dropped_files_share_one_preview_and_one_import(writer, statement, site):
    with client_db(site.a) as db:
        second = banking.save_account(db, None, {'Name': 'Test Giro', 'AccountType': 'Giro', 'IBAN': OTHER_IBAN})
    other = papers.camt_statement([{**IMPORT_ROWS[0], 'CounterpartyIBAN': OWN_IBAN, 'Purpose': 'Umbuchung Test'}],
                                  OTHER_IBAN, 0, 'T2')
    address = json.loads(_dropped(writer, [('maerz.xml', statement[1]), ('giro.xml', other)]).text)['redirect']
    page = writer.get(address).text
    assert page.count('bg-green">neu<') == 4 and 'Test Rent' in page and 'Test Giro' in page
    assert writer.post('/transactions/import/confirm', {'token': address.split('=')[1]}).status == 303
    assert rows(site.a, 'SELECT BankAccountID, COUNT(*) FROM BankTransactions GROUP BY BankAccountID ORDER BY 1') \
        == [(statement[0], 3), (second, 1)]
    assert rows(site.a, 'SELECT FileName, RowCount FROM Imports ORDER BY ID') == [('maerz.xml', 3), ('giro.xml', 1)]


def test_the_same_statement_dropped_twice_is_imported_once(writer, statement, site):
    address = json.loads(_dropped(writer, [('a.xml', statement[1]), ('b.xml', statement[1])]).text)['redirect']
    writer.post('/transactions/import/confirm', {'token': address.split('=')[1]})
    assert counts(site.a)['BankTransactions'] == 3
    assert flash(writer.get('/transactions'))[0] == '3 Umsätze importiert, 3 waren schon vorhanden.'


def test_one_unreadable_file_among_the_dropped_refuses_all_and_names_it(writer, statement, site):
    response = _dropped(writer, [('maerz.xml', statement[1]), ('<b>notizen</b>.txt', b'this is not a statement')])
    assert response.status == 400
    message = json.loads(response.text)['error']
    assert message.startswith('bnotizenb.txt: ') or message.startswith('notizen'), message
    assert counts(site.a)['BankTransactions'] == 0 and not list((site_imports(site)).glob('*.json'))


def test_too_many_dropped_files_are_refused(writer, statement):
    response = _dropped(writer, [(f'{number}.xml', statement[1]) for number in range(25)])
    assert response.status == 400 and 'Höchstens 24' in json.loads(response.text)['error']


def test_a_drop_without_a_file_and_a_drop_by_a_reader(writer, reader, statement):
    response = writer.post('/transactions/import/upload', {'account': ''}, headers=DROP)
    assert response.status == 400 and json.loads(response.text) == {'error': 'Bitte eine Datei wählen.'}
    assert _dropped(reader, [('statement.xml', statement[1])]).status == 403


def site_imports(site):
    with client_db(site.a) as db:
        folder = db.files_dir / 'imports'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


# ── booking ──────────────────────────────────────────────────────────────────

@pytest.fixture
def one_transaction(writer, site):
    """An open transaction of -120,50 EUR, a property and an expense cost type."""
    with client_db(site.a) as db:
        account = banking.save_account(db, None, {'Name': 'Test Giro', 'AccountType': 'Giro', 'IBAN': OWN_IBAN})
        banking.import_rows(db, account, [{**IMPORT_ROWS[1], 'AmountCents': -12050}], 'x.xml', 'camt')
        tx = db.val('SELECT ID FROM BankTransactions')
        cost = db.val("SELECT ID FROM CostTypes WHERE Kind = 'expense' ORDER BY ID LIMIT 1")
        prop = properties.save(db, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Book-1',
                                          'LandArea': 100.0, 'LivingArea': 50.0, 'ShareTotal': 10000})
    return tx, cost, prop


def _line(amount, cost, prop, text='Test'):
    return {'amount': [amount], 'cost_type': [str(cost)], 'property': [str(prop)], 'lease': [''], 'contact': [''],
            'period_from': ['2025-01-01'], 'period_to': ['2025-12-31'], 'text': [text], 'labor': ['']}


def _status(site, tx):
    return value(site.a, 'SELECT Status FROM BankTransactions WHERE ID = ?', (tx,))


def test_booking_a_transaction_marks_it_booked(writer, site, one_transaction):
    """POST /transactions/book with a matching line: status 'booked' and one booking."""
    tx, cost, prop = one_transaction
    response = writer.post('/transactions/book', {'id': tx, **_line('-120,50', cost, prop)})
    assert response.status == 303
    assert _status(site, tx) == 'booked'
    assert rows(site.a, 'SELECT AmountCents, CostTypeID, PropertyID, PeriodFrom, PeriodTo FROM Bookings') == [
        (-12050, cost, prop, '2025-01-01', '2025-12-31')]


def test_booking_in_two_lines_adds_up(writer, site, one_transaction):
    """A split into two lines that sum to the amount is accepted."""
    tx, cost, prop = one_transaction
    form = {'id': tx}
    for name in ('amount', 'cost_type', 'property', 'lease', 'contact', 'period_from', 'period_to', 'text', 'labor'):
        form[name] = _line('', cost, prop)[name] * 2
    form['amount'] = ['-100,00', '-20,50']
    assert writer.post('/transactions/book', form).status == 303
    assert rows(site.a, 'SELECT AmountCents FROM Bookings ORDER BY ID') == [(-10000,), (-2050,)]


def test_a_wrong_sum_is_refused_with_a_message(writer, site, one_transaction):
    """A line that does not add up comes back in the editor with a message of type error; the transaction stays open."""
    tx, cost, prop = one_transaction
    response = writer.post('/transactions/book', {'id': tx, **_line('-100,00', cost, prop)})
    assert response.status == 400 and 'name="amount" value="-100,00"' in response.text
    text, kind = flash(response)
    assert kind == 'error' and 'Kontobewegung' in text
    assert _status(site, tx) == 'open'
    assert counts(site.a)['Bookings'] == 0


def test_booking_with_incomplete_lines_is_refused(writer, site, one_transaction):
    """Columns of different length are refused with a message and nothing is booked."""
    tx, cost, prop = one_transaction
    form = {'id': tx, **_line('-120,50', cost, prop)}
    form['text'] = []
    assert writer.post('/transactions/book', form).status == 303
    assert flash(writer.get('/transactions'))[1] == 'error'
    assert _status(site, tx) == 'open'


@pytest.mark.parametrize('amount, cost_override', [('abc', None), ('-120,50', 999999), ('-120,50', 'x')])
def test_booking_with_bad_values_is_refused(writer, site, one_transaction, amount, cost_override):
    """An unreadable amount or an unknown cost type books nothing."""
    tx, cost, prop = one_transaction
    line = _line(amount, cost_override if cost_override is not None else cost, prop)
    response = writer.post('/transactions/book', {'id': tx, **line})
    assert response.status == 400 and flash(response)[1] == 'error'
    assert _status(site, tx) == 'open'


def test_unbooking_makes_it_open_again(writer, site, one_transaction):
    """POST /transactions/unbook removes the bookings and the status is 'open'."""
    tx, cost, prop = one_transaction
    writer.post('/transactions/book', {'id': tx, **_line('-120,50', cost, prop)})
    assert _status(site, tx) == 'booked'
    assert writer.post('/transactions/unbook', {'id': tx}).status == 303
    assert _status(site, tx) == 'open'
    assert counts(site.a)['Bookings'] == 0


def test_booking_an_unknown_transaction_gives_404(writer, one_transaction):
    """An id without a transaction gives a 404 page."""
    _, cost, prop = one_transaction
    assert writer.post('/transactions/book', {'id': '99999', **_line('-120,50', cost, prop)}).status == 404


def test_a_reader_cannot_book(reader, site, one_transaction):
    """Booking needs the role write."""
    tx, cost, prop = one_transaction
    assert reader.post('/transactions/book', {'id': tx, **_line('-120,50', cost, prop)}).status == 403
    assert _status(site, tx) == 'open'


# ── SQL console ──────────────────────────────────────────────────────────────

@pytest.fixture
def probe(admin, site):
    """A setting row the console tests change."""
    with client_db(site.a) as db:
        db.set_setting('probe', 'before')


def _probe(site) -> str:
    return value(site.a, "SELECT Value FROM Settings WHERE Key = 'probe'")


def _output(response) -> str:
    found = re.search(r'<pre class="output">(.*?)</pre>', response.text, re.S)
    assert found, 'no output block'
    return unescape(found.group(1))


def test_a_select_shows_its_rows(admin, probe):
    """SELECT answers 200 with the rows in the output block."""
    response = admin.post('/settings/sql', {'sql': "SELECT Key, Value FROM Settings WHERE Key = 'probe'"})
    assert response.status == 200
    assert 'Key | Value' in _output(response) and 'probe | before' in _output(response)


def test_an_update_without_the_tick_changes_nothing(admin, site, probe):
    """Without write=1 an UPDATE is refused with 'Fehler' and the row stays."""
    response = admin.post('/settings/sql', {'sql': "UPDATE Settings SET Value = 'after' WHERE Key = 'probe'"})
    assert 'Fehler' in _output(response)
    assert _probe(site) == 'before'


def test_an_update_with_the_tick_changes_the_row(admin, site, probe):
    """With write=1 the UPDATE runs and is logged."""
    response = admin.post('/settings/sql', {'sql': "UPDATE Settings SET Value = 'after' WHERE Key = 'probe'", 'write': '1'})
    assert 'OK, 1 Zeilen geändert.' in _output(response)
    assert _probe(site) == 'after'
    assert value(site.a, "SELECT COUNT(*) FROM ChangeLog WHERE Action = 'sql'") == 1


def test_a_failing_second_statement_rolls_everything_back(admin, site, probe):
    """Two statements with write=1, the second fails: the first is undone."""
    sql = "UPDATE Settings SET Value = 'after' WHERE Key = 'probe'; SELECT * FROM NoSuchTable"
    response = admin.post('/settings/sql', {'sql': sql, 'write': '1'})
    assert 'Fehler' in _output(response) and 'Nichts wurde geändert.' in _output(response)
    assert _probe(site) == 'before'


def test_a_semicolon_inside_a_string_does_not_split_the_statement(admin, site, probe):
    """A ';' in a text literal belongs to the statement."""
    admin.post('/settings/sql', {'sql': "UPDATE Settings SET Value = 'a;b' WHERE Key = 'probe'", 'write': '1'})
    assert _probe(site) == 'a;b'


def test_an_empty_console_command_does_not_crash(admin):
    """An empty command answers 200 with '(keine Ausgabe)'."""
    response = admin.post('/settings/sql', {'sql': ''})
    assert response.status == 200 and '(keine Ausgabe)' in _output(response)


def test_the_read_only_mode_cannot_be_switched_off_from_inside(admin, site, probe):
    """Without write=1 even 'PRAGMA query_only = OFF; UPDATE ...' leaves the row alone."""
    admin.post('/settings/sql', {'sql': "PRAGMA query_only = OFF; UPDATE Settings SET Value = 'after' WHERE Key = 'probe'"})
    assert _probe(site) == 'before'


def test_the_console_cannot_reach_for_another_database_file(admin, site, probe):
    """ATTACH is refused with and without write=1: the console stays inside the client's own database."""
    for extra in ({}, {'write': '1'}):
        response = admin.post('/settings/sql', {'sql': "ATTACH DATABASE 'other.db' AS other", **extra})
        assert 'Fehler' in response.text


def test_the_read_only_console_still_describes_tables(admin, site, probe):
    """Reading pragmas such as table_info work without write=1."""
    response = admin.post('/settings/sql', {'sql': 'PRAGMA table_info(Settings)'})
    assert 'Fehler' not in response.text and 'Value' in response.text


# ── export and backup ────────────────────────────────────────────────────────

def _contact(site, **values):
    with client_db(site.a) as db:
        return contacts.save(db, None, {'ContactType': 'Person', 'LastName': 'Export', **values})


def test_the_csv_starts_with_a_bom_and_the_header(admin, site):
    """GET /settings/export?table=Contacts: UTF-8 BOM, then the column names."""
    _contact(site)
    response = admin.get('/settings/export?table=Contacts')
    assert response.status == 200 and response.body.startswith(b'\xef\xbb\xbfID;ContactType;')
    assert response.header('Content-Disposition').startswith('attachment')


@pytest.mark.parametrize('note', ['=1+1', '+1+1', '-2+3', '@SUM(A1)'])
def test_a_formula_in_a_note_gets_an_apostrophe(admin, site, note):
    """A cell that starts with =, +, - or @ is written with a leading apostrophe."""
    _contact(site, Notes=note)
    table = list(csv.reader(io.StringIO(admin.get('/settings/export?table=Contacts').body.decode('utf-8-sig')),
                            delimiter=';'))
    notes = table[1][table[0].index('Notes')]
    assert notes == "'" + note


def test_an_ordinary_note_is_not_changed(admin, site):
    """Text without a formula mark is written as it is."""
    _contact(site, Notes='plain text; with semicolon')
    table = list(csv.reader(io.StringIO(admin.get('/settings/export?table=Contacts').body.decode('utf-8-sig')),
                            delimiter=';'))
    assert table[1][table[0].index('Notes')] == 'plain text; with semicolon'


@pytest.mark.parametrize('table', ['NoSuchTable', 'sqlite_master', 'Contacts; DROP TABLE Contacts', 'Contacts--', '../x', 'contacts '])
def test_an_unknown_table_gives_404(admin, site, table):
    """Only real tables can be exported; the name never reaches the SQL text unchecked."""
    _contact(site)
    assert admin.get('/settings/export?table=' + table.replace(' ', '%20')).status == 404
    assert counts(site.a)['Contacts'] == 1


def test_the_sql_export_of_a_table_quotes_text(admin, site):
    """format=sql writes INSERT lines with doubled quotes."""
    _contact(site, Notes="it's")
    text = admin.get('/settings/export?table=Contacts&format=sql').text
    assert text.startswith('INSERT INTO Contacts') and "'it''s'" in text


def test_the_backup_is_a_zip_with_the_database(admin, site, tmp_path):
    """GET /settings/backup answers a ZIP that holds immo.db with the client's data."""
    _contact(site, Notes='in the backup')
    response = admin.get('/settings/backup')
    assert response.status == 200 and response.header('Content-Type') == 'application/zip'
    with zipfile.ZipFile(io.BytesIO(response.body)) as archive:
        assert 'immo.db' in archive.namelist()
        target = tmp_path / 'restored.db'
        target.write_bytes(archive.read('immo.db'))
    with contextlib.closing(sqlite3.connect(target)) as con:
        assert con.execute("SELECT Notes FROM Contacts WHERE LastName = 'Export'").fetchone() == ('in the backup',)
    assert value(site.a, "SELECT COUNT(*) FROM ChangeLog WHERE Action = 'backup'") == 1


def test_the_backup_leaves_no_snapshot_behind(admin, site):
    """The temporary copy of the database is removed after the backup."""
    admin.get('/settings/backup')
    with client_db(site.a) as db:
        assert list((db.files_dir / 'backups').glob('*')) == []


def test_the_backup_holds_the_uploaded_files(admin, site):
    """Documents of the client are in the ZIP under documents/."""
    with client_db(site.a) as db:
        files.store(db, 'Documents', 'a.txt', b'hello backup')
    with zipfile.ZipFile(io.BytesIO(admin.get('/settings/backup').body)) as archive:
        names = [n for n in archive.namelist() if n.startswith('documents/')]
        assert len(names) == 1 and archive.read(names[0]) == b'hello backup'


def test_a_reader_may_export_but_not_use_the_console(reader):
    """Export is a GET and open to readers; the console is for administrators."""
    assert reader.get('/settings/export?table=Settings').status == 200
    assert reader.post('/settings/sql', {'sql': 'SELECT 1'}).status == 403
