# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Receipt recognition: from an uploaded file to a filled-in document row and a suggestion
which bank transaction it belongs to.

The steps, each in its own module:

1. ``text``   - get the text out of the file (PDF text layer, OCR where available);
2. ``rules``  - read type, date, amount, number, sender, period, property and cost type with
                fixed rules;
3. ``model``  - optionally let a local language model fill what the rules left empty;
4. here       - write the reading into the document (never over values the user confirmed)
                and find the bank transactions the receipt fits.

Reading never assigns anything for good. The document gets the status ``read``; it becomes
``confirmed`` when the user saves it.
"""
import json

from .. import files, suggest
from ..choices import DOCUMENT_TYPES, VOUCHER_TYPES
from ..errors import NotFound
from ..util import now, tokens
from . import isolated, lease, model, rules, statement, text

__all__ = ['read_document', 'read_new', 'matching_transactions', 'model_settings', 'reading_of', 'statement_of',
           'lease_of', 'lease_documents']

#: document types whose cost table is read (``statement.read``)
STATEMENT_TYPES = frozenset({'weg_statement', 'budget'})

# reading field -> document column
_COLUMNS = {'date': 'DocumentDate', 'amount': 'AmountCents', 'invoice_number': 'InvoiceNumber',
            'counterparty_name': 'CounterpartyName', 'counterparty_iban': 'CounterpartyIBAN',
            'contact_id': 'ContactID', 'property_id': 'PropertyID', 'cost_type_id': 'CostTypeID',
            'period_from': 'PeriodFrom', 'period_to': 'PeriodTo', 'labor': 'LaborCents'}
#: what only a bill has; read from any other kind of document it is a number that means something else
_VOUCHER_ONLY = ('amount', 'cost_type_id', 'labor')
_EMPTY = {'AmountCents': None, 'InvoiceNumber': '', 'CounterpartyName': '', 'CounterpartyIBAN': '',
          'ContactID': None, 'PropertyID': None, 'CostTypeID': None, 'PeriodFrom': None, 'PeriodTo': None,
          'LaborCents': 0}


def model_settings(db) -> dict:
    return {'endpoint': db.setting('model_endpoint').strip(), 'name': db.setting('model_name').strip()}


def reading_of(doc) -> dict:
    """The stored reading of a document as a dict (empty when there is none)."""
    try:
        return json.loads(doc['Reading']) if doc['Reading'] else {}
    except ValueError:
        return {}


def statement_of(db, doc):
    """The cost table of a property manager's statement or budget (``statement.Statement``), or
    None for any other document. Works on the text kept when the document was read and never
    reads the file itself, so a page can call it."""
    if not STATEMENT_TYPES & set((doc['DocumentTypes'] or '').split(',')):
        return None
    row = db.one('SELECT Text FROM DocumentTexts WHERE DocumentID = ?', (doc['ID'],))
    if row is None:
        return statement.Statement(notes=['Das Dokument ist noch nicht gelesen. Bitte „Neu lesen“ wählen.'])
    cost_types = [dict(r) for r in db.q('SELECT ID, Code, Name, Keywords, IsAllocatable FROM CostTypes WHERE IsActive = 1')]
    return statement.read(row['Text'], cost_types)


def lease_of(db, doc):
    """What a tenancy agreement says about the lease (``lease.LeaseReading``), or None for any
    other document. Like :func:`statement_of` it works on the text kept when the document was
    read; a contract without one gives a reading with nothing but a note."""
    if 'lease' not in (doc['DocumentTypes'] or '').split(','):
        return None
    row = db.one('SELECT Text FROM DocumentTexts WHERE DocumentID = ?', (doc['ID'],))
    return lease.read(row['Text'] if row else '', rules.ReadContext(db))


def lease_documents(db, property_ids=None) -> list:
    """The tenancy agreements among the documents that belong to no lease yet, newest first.
    ``property_ids``: only those of these properties (by their own property or a link)."""
    rows = [dict(r) for r in db.q(
        "SELECT d.* FROM Documents d WHERE (',' || d.DocumentTypes || ',') LIKE '%,lease,%' AND NOT EXISTS "
        "(SELECT 1 FROM DocumentLinks l WHERE l.DocumentID = d.ID AND l.EntityType = 'Lease') "
        'ORDER BY d.DocumentDate DESC, d.ID DESC')]
    if property_ids is None:
        return rows
    wanted = set(property_ids)
    return [row for row in rows if row['PropertyID'] in wanted or wanted & {
        link['EntityID'] for link in db.q("SELECT EntityID FROM DocumentLinks WHERE DocumentID = ? AND "
                                          "EntityType = 'Property'", (row['ID'],))}]


def _text_of(db, doc, trusted: bool = False):
    """Text of a document, extracted once and kept. Returns ``(text, note)``.

    The file is read in a child process (``isolated``) - in this process only with ``trusted``,
    for files the app made itself. Only a text is kept: a reading that did not finish or found
    nothing is tried again the next time, when the reader is free or Tesseract is installed."""
    row = db.one('SELECT Text FROM DocumentTexts WHERE DocumentID = ?', (doc['ID'],))
    if row is not None:
        return row['Text'], ''
    try:
        data = files.path_of(db, 'Documents', doc).read_bytes()
    except (NotFound, OSError):
        return '', 'Die Datei zum Beleg fehlt.'
    if trusted:
        result = isolated.Extract(*text.extract(data, doc['MimeType']), True)
    else:
        result = isolated.extract(data, doc['MimeType'])
    if result.complete and result.text.strip():
        db.execute('INSERT OR REPLACE INTO DocumentTexts (DocumentID, Text) VALUES (?, ?)', (doc['ID'], result.text))
    return result.text, result.note


def read_document(db, document_id: int, use_model: bool = False, ctx=None, trusted: bool = False) -> dict:
    """Read one document and store the result. Returns the reading as a dict.

    A confirmed document keeps its values: only the reading itself is renewed, for comparison.
    ``trusted``: the file was made by the app itself (demo data) and is read in this process;
    never for an uploaded file.
    """
    doc = db.get('Documents', document_id)
    if doc is None:
        raise NotFound('document')
    ctx = ctx or rules.ReadContext(db)
    content, note = _text_of(db, doc, trusted)
    reading = rules.read_text(content, ctx)
    if note:
        reading.notes.insert(0, note)
    read_by = 'Regeln'
    settings = model_settings(db)
    if use_model and settings['endpoint'] and settings['name']:
        record = None
        if len(content.strip()) >= text.MIN_TEXT:
            record = model.read(settings['endpoint'], settings['name'], text=content)
        elif doc['MimeType'].startswith('image/'):
            try:
                record = model.read(settings['endpoint'], settings['name'],
                                    image=files.path_of(db, 'Documents', doc).read_bytes())
            except (NotFound, OSError):
                record = None
        if record is None:
            reading.notes.append('Das Modell hat keine verwertbare Antwort gegeben. Es gilt, was die Regeln lasen.')
        else:
            model.merge_into(reading, record, content if len(content.strip()) >= text.MIN_TEXT else None)
            read_by = f"Regeln + {settings['name']}"

    type_code = reading.get('document_type')
    if type_code in STATEMENT_TYPES:
        _as_statement(db, reading, content, type_code)
    elif type_code in DOCUMENT_TYPES and type_code not in VOUCHER_TYPES:
        for name in _VOUCHER_ONLY:                      # a contract or a plan is no bill, whatever numbers it holds
            reading.fields.pop(name, None)
        for name in ('counterparty_name', 'counterparty_iban'):
            if reading.fields.get(name, {}).get('source') == 'rule':
                del reading.fields[name]                # and nobody issued it: only a known contact stays
    values = {'Reading': json.dumps(reading.as_dict(), ensure_ascii=False), 'ReadAt': now(), 'ReadBy': read_by}
    if doc['Status'] != 'confirmed':
        values.update(_EMPTY)
        for name, column in _COLUMNS.items():
            if name in reading.fields:
                values[column] = reading.fields[name]['value']
        if 'date' not in reading.fields:
            values.pop('DocumentDate', None)
        if type_code in DOCUMENT_TYPES:
            values['DocumentTypes'] = type_code
            values['BaseType'] = files.document_defaults(type_code)['BaseType']
        cost_type = db.get('CostTypes', values.get('CostTypeID')) if values.get('CostTypeID') else None
        if cost_type is not None and values.get('BaseType', doc['BaseType']) == 'voucher':
            values['CostBearer'] = 'tenant' if cost_type['IsAllocatable'] else 'owner'
        if not doc['Description']:
            label = DOCUMENT_TYPES.get(values.get('DocumentTypes', doc['DocumentTypes']), '')
            who = [part for part in (values.get('CounterpartyName'), values.get('InvoiceNumber')) if part]
            made = ' '.join(([label] if type_code else []) + who)[:200]
            # the name the user gave his file says more than "Mietvertrag" - unless the reading knows
            # more than the type: "Rechnung allgemein" alone replaces no "Quittung Baumarkt"
            named = files.upload_words(db, 'Documents', doc)
            values['Description'] = named if named and (not who or tokens(made) <= tokens(named)) else made
        values['Status'] = 'read'
    with db.tx():
        db.update('Documents', document_id, values)
        files.refresh_name(db, 'Documents', document_id)
    return reading.as_dict()


def _as_statement(db, reading, content: str, type_code: str) -> None:
    """Correct what the rules for invoices make of a property manager's statement or budget: such a
    paper has many kinds of cost and none of its own, its sums are not what is paid, and no
    labour share stands for the whole. What is paid is the result of the statement."""
    for name in ('cost_type_id', 'labor', 'amount'):
        reading.fields.pop(name, None)
    cost_types = [dict(r) for r in db.q('SELECT ID, Code, Name, Keywords, IsAllocatable FROM CostTypes WHERE IsActive = 1')]
    found = statement.read(content, cost_types)
    if type_code == 'weg_statement' and found.result_cents is not None:
        reading.set('amount', abs(found.result_cents),
                    'Ergebnis der Abrechnung: ' + ('Nachzahlung' if found.result_cents > 0 else 'Guthaben'))


def read_new(db, use_model: bool = False) -> int:
    """Read every document that has not been read yet. Returns how many."""
    ctx = rules.ReadContext(db)
    ids = [r['ID'] for r in db.q("SELECT ID FROM Documents WHERE Status = 'new' ORDER BY ID")]
    for document_id in ids:
        read_document(db, document_id, use_model, ctx)
    return len(ids)


def matching_transactions(db, doc, limit: int = 5) -> list:
    """Bank transactions a receipt fits, best first: ``[{'tx', 'score', 'reasons'}]``.
    Transactions the receipt is already attached to are left out."""
    if doc['AmountCents'] is None:
        return []
    out = []
    rows = db.q(
        "SELECT t.*, a.Name AS AccountName FROM BankTransactions t JOIN BankAccounts a ON a.ID = t.BankAccountID "
        "WHERE ABS(t.AmountCents) = ? AND t.Status <> 'ignored' AND NOT EXISTS (SELECT 1 FROM DocumentLinks l "
        "WHERE l.DocumentID = ? AND l.EntityType = 'Transaction' AND l.EntityID = t.ID)",
        (abs(doc['AmountCents']), doc['ID']))
    for row in rows:
        score, reasons = suggest.document_score(dict(row), doc)
        if score:
            out.append({'tx': dict(row), 'score': score, 'reasons': reasons})
    out.sort(key=lambda m: (-m['score'], m['tx']['BookingDate']))
    return out[:limit]
