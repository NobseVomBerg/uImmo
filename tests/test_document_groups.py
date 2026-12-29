# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""What a document is good for follows from its type.

There was a second choice beside the types, "Grundtyp", that said the same once more and could contradict
them: a bill ticked by hand stayed a "Basisdokument" and waited for no payment, and a tenancy agreement was
one although it is paid every month. Now the types stand in three groups: bills and receipts, contracts and
statements of one's own, and papers that are only kept.
"""
import contextlib
import html
import json
import re
import sqlite3

import pytest

from tests.test_document_form import _read, _row
from tests.test_receipt_rules import read as read_text
from tests.web_client import clean_state, flash, rows, site, value, writer  # noqa: F401
from uimmo import banking, choices, files, suggest
from uimmo.db import Database, open_client, schema
from uimmo.version import SCHEMA_VERSION
from uimmo.web.pages_documents import PRICE_FIELDS

OLD_TYPES = {'invoice', 'notice', 'water', 'energy', 'heating', 'insurance', 'operating_statement', 'weg_statement', 'budget',
             'lease', 'handover', 'plans', 'partition', 'land_register', 'energy_certificate', 'bank_statement', 'letter', 'other'}


def _store(client_id, name: str = 'scan.pdf', **values) -> int:
    with contextlib.closing(open_client(client_id, 'test')) as db_:
        return files.store(db_, 'Documents', name, f'%PDF-1.4 {name}'.encode(), values=values or None)[0]


def _movement(client_id, cents: int, day: str = '2025-03-20', name: str = 'Malerbetrieb Pinsel GmbH', purpose: str = '') -> int:
    with contextlib.closing(open_client(client_id, 'test')) as db_:
        account = db_.val('SELECT MIN(ID) FROM BankAccounts') or db_.insert('BankAccounts', {'Name': 'Konto'})
        return db_.insert('BankTransactions', {'BankAccountID': account, 'BookingDate': day, 'AmountCents': cents,
                                               'CounterpartyName': name, 'Purpose': purpose, 'DedupKey': f'{day}{cents}{purpose}'})


def _page(client, document: int) -> str:
    return client.get(f'/documents?id={document}&year=all&status=&type=').text


def _shown(client, query: str) -> set:
    """The descriptions in the list of the documents under these filters."""
    page = client.get(f'/documents?year=all&view=compact&{query}').text
    lines = re.findall(r'<tr[^>]* data-href="[^>]*>(.*?)</tr>', page, re.S)
    cells = [re.findall(r'<td[^>]*>(.*?)</td>', line, re.S) for line in lines]
    return {html.unescape(re.sub(r'<[^>]*>', '', line[3])) for line in cells}


def _waiting(client) -> int:
    """How many bills without a payment the start page counts."""
    return int(re.search(r'<span class="kpi">(\d+)</span></td><td><a href="[^"]*">Rechnungen ohne Kontobewegung', client.get('/').text).group(1))


# ── three groups ─────────────────────────────────────────────────────────────

def test_every_type_stands_in_one_group_and_none_is_lost():
    codes = [code for _, _, types in choices.DOCUMENT_GROUPS.values() for code in types]
    assert len(codes) == len(set(codes)) and set(codes) == OLD_TYPES | {'receipt', 'contract'} == set(choices.DOCUMENT_TYPES)
    assert choices.BILL_TYPES < choices.PRICED_TYPES and 'lease' not in choices.PRICED_TYPES


@pytest.mark.parametrize('codes, group', [
    ('invoice', 'bill'), ('lease,invoice', 'bill'), ('plans,contract', 'standing'), ('lease', 'standing'), ('plans', 'file'),
    ('other', 'file'), ('', 'file'), ('no such type', 'file')])
def test_a_bill_among_the_types_makes_a_document_one(codes, group):
    assert choices.document_group(codes) == group


def test_the_form_shows_the_types_in_their_groups_and_no_second_choice(writer, site):
    page = _page(writer, _store(site.a, DocumentTypes='invoice'))
    assert not [word for word in ('Grundtyp', 'BaseType', 'Basisdokument', 'buchungsrelevant') if word in page]
    assert re.findall(r'<legend>([^<]*)</legend>', page) == [heading for heading, _, _ in choices.DOCUMENT_GROUPS.values()]
    for heading, meaning, types in choices.DOCUMENT_GROUPS.values():
        part = page.split(f'<legend>{heading}</legend>')[1].split('</fieldset>')[0]
        assert meaning in html.unescape(part)
        assert [re.search(r'value="([^"]*)"', box).group(1) for box in re.findall(r'<input[^>]*name="DocumentTypes"[^>]*>', part)] \
            == list(types)
    assert '<span class="activePage">Dokumente</span>' in page
    assert re.search(r'<a[^>]*href="/documents"[^>]*>([^<]*)<', writer.get('/').text).group(1) == 'Dokumente'


@pytest.mark.parametrize('types, priced, labor', [
    ('invoice', True, True), ('receipt', True, True), ('weg_statement', True, True), ('lease,invoice', True, True),
    ('contract', True, False), ('budget', True, False), ('operating_statement', True, False),
    ('lease', False, False), ('plans', False, False), ('other', False, False)])
def test_the_rows_of_the_form_follow_from_the_types(writer, site, types, priced, labor):
    page = _page(writer, _store(site.a, DocumentTypes=types))
    assert {name: ' hidden' not in _row(page, name) for name in (*PRICE_FIELDS, 'LaborCents', 'VatCents')} \
        == {**dict.fromkeys(PRICE_FIELDS, priced), 'LaborCents': labor, 'VatCents': labor}
    for name in ('DocumentDate', 'Description', 'ContactID', 'PropertyID', 'PeriodFrom', 'PeriodTo'):
        assert _row(page, name) == '<tr>', name


def test_a_paper_ticked_as_a_bill_is_one_at_once(writer, site):
    """The trap of the second choice: it stayed on "Basisdokument", so the bill waited for nothing and was never suggested."""
    document, movement = _store(site.a), _movement(site.a, -47600, purpose='RE 2025-044')
    assert _shown(writer, 'status=unbooked') == set()
    assert writer.post('/documents/save', {'id': document, 'DocumentTypes': ['invoice'], 'DocumentDate': '2025-03-14', 'Description':
                       'Treppenhaus', 'AmountCents': '476,00', 'InvoiceNumber': '2025-044'}).status == 303
    assert rows(site.a, 'SELECT DocumentTypes, AmountCents, Status FROM Documents') == [('invoice', 47600, 'confirmed')]
    assert _shown(writer, 'status=unbooked') == {'Treppenhaus'}
    assert _waiting(writer) == 1
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        found = suggest.suggest(db_, dict(db_.get('BankTransactions', movement)))
    assert found[0].document_id == document


def test_a_paper_that_is_no_bill_after_all_waits_for_no_payment(writer, site):
    document = _read(site.a, 'scan.pdf', 'Malerbetrieb Pinsel GmbH\nRechnung Nr. 2025-044\nRechnungsbetrag 476,00 EUR\n')
    assert len(_shown(writer, 'status=unbooked')) == 1
    writer.post('/documents/save', {'id': document, 'DocumentTypes': ['energy_certificate'], 'DocumentDate': '2025-03-14'})
    assert _shown(writer, 'status=unbooked') == set()
    assert value(site.a, 'SELECT AmountCents FROM Documents') == 47600                  # nothing typed or read is lost
    assert ' hidden' in _row(_page(writer, document), 'AmountCents')


def test_a_contract_has_an_amount_but_no_labour_share(writer, site):
    """What the hidden row holds is neither checked nor stored."""
    document = _store(site.a, DocumentTypes='contract')
    form = {'id': document, 'DocumentTypes': ['contract'], 'DocumentDate': '2025-01-02', 'AmountCents': '180,00', 'LaborCents': 'viel'}
    assert writer.post('/documents/save', form).status == 303
    assert rows(site.a, 'SELECT AmountCents, LaborCents FROM Documents') == [(18000, 0)]
    answer = writer.post('/documents/save', {**form, 'CounterpartyIBAN': 'DE00 keine IBAN'})
    assert answer.status == 400 and 'keine gültige IBAN' in flash(answer)[0]


def test_the_list_filters_by_type_and_by_a_whole_group(writer, site):
    names = {'invoice': 'Dachrinne', 'receipt': 'Dübel', 'lease': 'Mietvertrag Brandt', 'contract': 'Heizungswartung', 'plans': 'Grundriss'}
    for types, name in names.items():
        _store(site.a, f'{name}.pdf', DocumentTypes=types, Description=name, DocumentDate='2025-03-14')
    assert _shown(writer, 'type=') == set(names.values())
    assert _shown(writer, 'type=bill') == {'Dachrinne', 'Dübel'}
    assert _shown(writer, 'type=standing') == {'Mietvertrag Brandt', 'Heizungswartung'}
    assert _shown(writer, 'type=file') == {'Grundriss'}
    assert _shown(writer, 'type=receipt') == {'Dübel'}
    page = writer.get('/documents?type=bill&year=all').text
    assert re.search(r'<option[^>]*value="bill"[^>]*selected', page)
    assert [html.unescape(name) for name in re.findall(r'<optgroup label="([^"]*)"', page)] \
        == [heading for heading, _, _ in choices.DOCUMENT_GROUPS.values()]


# ── what the reader makes of a paper ─────────────────────────────────────────

BON = ('BAUMARKT MUSTER\nMusterallee 4, 12345 Beispielstadt\nDübel 8 mm 4,99\nSpachtelmasse 23,50\nSUMME EUR 28,49\n'
       'Bar EUR 30,00\nRückgeld EUR 1,51\n14.03.2025 17:32\n')
MANAGER = ('Verwaltervertrag\nzwischen der Wohnungseigentümergemeinschaft Birkenweg 12 und der Hausverwaltung Kranich GmbH\n'
           'Zur Grundvergütung gehören Jahresabrechnung, Wirtschaftsplan und der Einzug des Hausgeldes.\n')


@pytest.mark.parametrize('text, kind', [
    (BON, 'receipt'),
    ('Quittung Nr. 12\nüber 80,00 EUR\nGartenpflege März 2025\nBetrag dankend erhalten', 'receipt'),
    ('Quittung\nRechnung Nr. 12 bar bezahlt\n80,00 EUR', 'receipt'),
    ('Malerbetrieb Pinsel GmbH\nRechnung Nr. 7\nRechnungsbetrag 80,00 EUR\nDiese Rechnung gilt als Quittung.', 'invoice'),
    ('Wartungsvertrag\nzwischen Marta Eigner und der Heizungsbau Flamme GmbH\nDie Abrechnung erfolgt einmal im Jahr.', 'contract'),
    (MANAGER, 'contract'),
    ('Vertrag über die Lieferung von Erdgas\nStadtwerke Beispielstadt GmbH\nVerbrauch laut Zähler', 'contract'),
    ('Messdienst Tropf GmbH\nGerätemietvertrag\nWasserzähler, je Jahr 48,00 EUR', 'contract'),
    ('Beispiel Versicherung AG\nVersicherungsschein\nWohngebäudeversicherung\nJahresbeitrag 812,40 EUR', 'contract'),
    ('Beispiel Versicherung AG\nVersicherungsschein-Nr.: WG-1\nIhre Wohngebäudeversicherung\nJahresbeitrag 812,40 EUR', 'insurance'),
    ('Beispiel Versicherung AG\nVersicherungsschein und Beitragsrechnung\nJahresbeitrag 812,40 EUR', 'insurance'),
    ('Heizungsbau Flamme GmbH\nRechnung Nr. 88\nWartung laut Wartungsvertrag\nGesamtbetrag 180,00 EUR', 'invoice'),
    ('Heizungsbau Flamme GmbH\nWartungsvertrag 4711\nRechnungsnummer 88\nGesamtbetrag 180,00 EUR', 'invoice'),
    ('Stadtwerke Beispielstadt GmbH\nIhr Liefervertrag\nSehr geehrte Frau Eigner,\nunsere Preise ändern sich.', None),
    ('Marta Eigner\nKündigung\nHiermit kündige ich den Wartungsvertrag zum 31.12.2025.', None),
    ('Mietvertrag\nzwischen Marta Eigner und Ida Brandt\n§ 1 Mieträume\nEin Wartungsvertrag besteht.', 'lease'),
    ('Teilungserklärung\nDer Verwaltervertrag wird gesondert geschlossen.', 'partition'),
])
def test_a_receipt_and_a_contract_are_told_from_a_bill(db, text, kind):
    """In doubt a paper is what asks for a payment: a bill taken for a contract would never be missed."""
    assert read_text(db, text).get('document_type') == kind


@pytest.mark.parametrize('name, types', [
    ('Quittung Gärtner.png', 'receipt'), ('Kassenbon 14.03.2025.jpg', 'receipt'), ('Wartungsvertrag Heizung.pdf', 'contract'),
    ('Mietvertrag Brandt.pdf', 'lease'), ('Rechnung Dachrinne.png', 'invoice'), ('Abrechnung.pdf', 'other'), ('IMG_2025.jpg', 'other')])
def test_the_name_of_a_file_nobody_can_read_says_what_it_is(site, name, types):
    _read(site.a, name, '')
    assert value(site.a, 'SELECT DocumentTypes FROM Documents') == types


def test_a_receipt_is_read_like_a_bill(site):
    _read(site.a, 'scan.png', BON)
    assert rows(site.a, 'SELECT DocumentTypes, AmountCents, DocumentDate FROM Documents') == [('receipt', 2849, '2025-03-14')]


def test_a_contract_keeps_its_issuer_and_only_an_amount_that_is_named(site):
    _read(site.a, 'scan.pdf', 'Heizungsbau Flamme GmbH\nWartungsvertrag\nVertragsnummer: W-2024-17\nJahresbetrag 180,00 EUR\n'
                              'Lohnkosten 120,00 EUR\n')
    _read(site.a, 'scan2.pdf', 'Heizungsbau Flamme GmbH\nWartungsvertrag\nAnfahrt 45,00 EUR, je Stunde 80,00 EUR\n')
    assert rows(site.a, 'SELECT DocumentTypes, AmountCents, InvoiceNumber, CounterpartyName, LaborCents FROM Documents ORDER BY ID') == [
        ('contract', 18000, 'W-2024-17', 'Heizungsbau Flamme GmbH', 0), ('contract', None, '', 'Heizungsbau Flamme GmbH', 0)]
    assert not json.loads(value(site.a, 'SELECT Reading FROM Documents WHERE ID = 2'))['notes']


def test_a_statement_for_a_tenant_has_the_amount_that_is_paid_on_it(site):
    """Not what the house cost in a year."""
    _read(site.a, 'scan.pdf', 'Nebenkostenabrechnung 2024\nGesamtbetrag der Kosten 5.432,10 EUR\nNachzahlung 134,00 EUR\n')
    _read(site.a, 'scan2.pdf', 'Nebenkostenabrechnung 2023\nGesamtbetrag der Kosten 5.432,10 EUR\n')
    assert rows(site.a, 'SELECT DocumentTypes, AmountCents FROM Documents ORDER BY ID') == [
        ('operating_statement', 13400), ('operating_statement', None)]


# ── a stock of the version before ────────────────────────────────────────────

def schema_without_no_lease() -> str:
    """The schema of version 0.8, where nobody could say that a rent belongs to no lease."""
    column = "    NoLease INTEGER NOT NULL DEFAULT 0,\n"
    assert schema.SCHEMA.count(column) == 1
    return schema.SCHEMA.replace(column, '')


def schema_without_new_advances() -> str:
    """The schema of version 0.7, whose statements had nothing to say about the advance to come."""
    text = schema_without_no_lease()
    column, start = "    FinalizedAt TEXT,\n    NewAdvanceFrom TEXT\n", text.index('CREATE TABLE SettlementAdvances')
    assert text.count(column) == 1
    return (text[:start] + text[text.index(');', start) + 2:]).replace(column, "    FinalizedAt TEXT\n")


def schema_with_base_type() -> str:
    """The schema of version 0.4, where every document had a "BaseType" and no rent knew its paper."""
    line, before = "    DocumentTypes TEXT NOT NULL DEFAULT 'other',\n", schema_without_new_advances()
    paper = "    DocumentID INTEGER REFERENCES Documents(ID) ON DELETE SET NULL,\n    UNIQUE (LeaseID, ValidFrom)\n"
    assert before.count(line) == before.count(paper) == 1 and 'BaseType' not in before
    return (without_uses(before).replace(line, line + "    BaseType TEXT NOT NULL DEFAULT 'basic' CHECK (BaseType IN ('basic', 'voucher')),\n")
            .replace(paper, "    UNIQUE (LeaseID, ValidFrom)\n"))


def without_uses(text: str) -> str:
    """A schema from before it was known who uses what is not let, and what tax a cost contains."""
    use, tax = ",\n    OwnUseKind TEXT NOT NULL DEFAULT 'private'\n", '    VatCents INTEGER NOT NULL DEFAULT 0,\n'
    assert (text.count(use), text.count(tax)) == (1, 2)
    return text.replace(use, '\n').replace(tax, '')


@pytest.mark.parametrize('types, base, now', [
    ('other', 'voucher', 'invoice'), ('', 'voucher', 'invoice'), ('plans', 'voucher', 'invoice,plans'),
    ('letter,plans', 'voucher', 'invoice,letter,plans'), ('water', 'voucher', 'water'), ('lease', 'voucher', 'lease'),
    ('operating_statement', 'voucher', 'operating_statement'), ('invoice', 'basic', 'invoice'), ('other', 'basic', 'other'),
    ('lease', 'basic', 'lease')])
def test_a_document_stays_what_the_user_made_it(tmp_path, types, base, now):
    con = sqlite3.connect(tmp_path / 'old.db')
    con.executescript(schema_with_base_type())
    con.execute("INSERT INTO Documents (ID, DocumentTypes, BaseType, DocumentDate, FileName, AmountCents, Status, UploadedAt) "
                "VALUES (7, ?, ?, '2025-03-14', '20250314 - a - 7.pdf', 47600, 'confirmed', '2025-03-15 10:00:00')", (types, base))
    con.execute("INSERT INTO DocumentLinks (DocumentID, EntityType, EntityID) VALUES (7, 'Transaction', 3)")
    con.execute('PRAGMA user_version = 4')
    con.commit()
    con.close()
    database = Database(tmp_path / 'old.db')
    try:
        assert database.val('PRAGMA user_version') == SCHEMA_VERSION
        assert tuple(database.one('SELECT ID, DocumentTypes, DocumentDate, FileName, AmountCents, Status, IsFiledOnly FROM Documents')) \
            == (7, now, '2025-03-14', '20250314 - a - 7.pdf', 47600, 'confirmed', 0)
        assert 'BaseType' not in {row['name'] for row in database.q('PRAGMA table_info(Documents)')}
        assert database.val("SELECT COUNT(*) FROM DocumentLinks WHERE DocumentID = 7 AND EntityType = 'Transaction'") == 1
        assert database.q('PRAGMA foreign_key_check') == []
    finally:
        database.close()


# ── a bill nobody will find a payment for ────────────────────────────────────

FILE_BUTTON = re.compile(r'<button[^>]*name="next"[^>]*value="file"[^>]*>|<button[^>]*value="file"[^>]*name="next"[^>]*>')


def test_a_bill_can_be_kept_without_a_payment(writer, site):
    """An old one, or one paid from an account that is not here: it must not stand among the open ones for ever."""
    document = _store(site.a, DocumentTypes='invoice', Description='Alte Rechnung', AmountCents=47600, DocumentDate='2025-03-14')
    assert _shown(writer, 'status=unbooked') == {'Alte Rechnung'} and FILE_BUTTON.search(_page(writer, document))
    answer = writer.post('/documents/save', {'id': document, 'DocumentTypes': ['invoice'], 'DocumentDate': '2025-03-14',
                                             'Description': 'Alte Rechnung', 'AmountCents': '476,00', 'next': 'file'})
    page = writer.get(answer.header('Location'))
    assert flash(page) == ('Nur abgelegt. Eine Kontobewegung lässt sich später noch zuordnen.', 'success')
    assert 'nur abgelegt' in page.text and _shown(writer, 'status=unbooked') == set()
    assert _waiting(writer) == 0
    movement = _movement(site.a, -47600, purpose='Pinsel')
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        assert not [s for s in suggest.suggest(db_, dict(db_.get('BankTransactions', movement))) if s.document_id]
        files.add_link(db_, 'Documents', document, 'Transaction', movement)          # and then it turns up after all
    assert value(site.a, 'SELECT IsFiledOnly FROM Documents') == 0
    assert not FILE_BUTTON.search(_page(writer, document)), 'a paid bill needs no such button'


def test_a_tenancy_agreement_kept_without_a_lease_stays_so_with_a_payment(site):
    """There "nur abgelegt" says something else: that no lease is wanted for it."""
    document, movement = _store(site.a, DocumentTypes='lease', IsFiledOnly=1), _movement(site.a, 83000)
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        files.add_link(db_, 'Documents', document, 'Transaction', movement)
    assert value(site.a, 'SELECT IsFiledOnly FROM Documents') == 1


def test_a_filed_tenancy_agreement_that_was_a_bill_waits_for_its_payment(writer, site):
    document = _store(site.a, DocumentTypes='lease', IsFiledOnly=1, Description='Doch eine Rechnung')
    writer.post('/documents/save', {'id': document, 'DocumentTypes': ['invoice'], 'DocumentDate': '2025-03-14',
                                    'Description': 'Doch eine Rechnung'})
    assert _shown(writer, 'status=unbooked') == {'Doch eine Rechnung'}


def test_a_contract_or_a_plan_never_waits(writer, site):
    for types in ('contract', 'budget', 'operating_statement', 'lease', 'plans'):
        _store(site.a, f'{types}.pdf', DocumentTypes=types, AmountCents=10000)
    assert _shown(writer, 'status=unbooked') == set()
    assert not FILE_BUTTON.search(_page(writer, 1))


# ── the interface for programs ───────────────────────────────────────────────

def test_the_api_names_the_group(writer, site):
    document = _store(site.a, DocumentTypes='contract', DocumentDate='2025-03-14')
    entry = next(e for e in json.loads(writer.get('/api/v1/documents').text) if e['ID'] == document)
    assert (entry['DocumentTypes'], entry['Group']) == ('contract', 'standing') and 'BaseType' not in entry


def test_booking_with_a_bill_links_it_once(site):
    document, movement = _store(site.a, DocumentTypes='invoice', IsFiledOnly=1), _movement(site.a, -47600)
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        kind = db_.val("SELECT ID FROM CostTypes WHERE Code = 'INSTANDHALTUNG'")
        for _ in range(2):
            banking.book(db_, movement, [{'AmountCents': -47600, 'CostTypeID': kind}], document_id=document)
    assert rows(site.a, 'SELECT EntityType, EntityID FROM DocumentLinks') == [('Transaction', movement)]
    assert value(site.a, 'SELECT IsFiledOnly FROM Documents') == 0
