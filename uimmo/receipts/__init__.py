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
4. here       - write the reading into the document (never over values the user confirmed).
5. ``payments`` - find the payments a document fits, and put it to those the user chooses.

Reading never assigns anything for good. The document gets the status ``read``; it becomes
``confirmed`` when the user saves it. Two kinds of paper have more to read than a bill:
``statement`` takes the cost table from the statement of a property manager, and ``lease`` the
terms from a tenancy agreement, which ``contract`` leads on to the lease itself. And a paper to a
tenant may name the rent to come: ``adjustment`` finds it.
"""
import json

from .. import files
from ..choices import BILL_TYPES, DOCUMENT_TYPES, PRICED_TYPES
from ..errors import NotFound
from ..util import fold, now, tokens
from . import adjustment, isolated, lease, model, rules, statement, text
from .contract import (file_only, finish_lease, is_contract, lease_documents, lease_draft, lease_of, leases_of,
                       needs_lease)
from .payments import (Payee, attach, booked_as, contracts_of, documents_for, matching_transactions, movements_for, pay_in_cash,
                       payment, payments_of, rents_of)

__all__ = ['read_document', 'read_new', 'model_settings', 'reading_of', 'shown_reading', 'day_of', 'is_scan', 'statement_of', 'adjustment_of',
           'is_contract', 'lease_of', 'lease_documents', 'lease_draft', 'leases_of', 'needs_lease', 'finish_lease',
           'file_only', 'Payee', 'attach', 'booked_as', 'contracts_of', 'documents_for', 'matching_transactions', 'movements_for', 'pay_in_cash',
           'payment', 'payments_of', 'rents_of']

#: document types whose cost table is read (``statement.read``)
STATEMENT_TYPES = frozenset({'weg_statement', 'budget'})

# reading field -> document column
_COLUMNS = {'date': 'DocumentDate', 'amount': 'AmountCents', 'invoice_number': 'InvoiceNumber',
            'counterparty_name': 'CounterpartyName', 'counterparty_iban': 'CounterpartyIBAN',
            'contact_id': 'ContactID', 'property_id': 'PropertyID', 'cost_type_id': 'CostTypeID',
            'period_from': 'PeriodFrom', 'period_to': 'PeriodTo', 'labor': 'LaborCents', 'vat': 'VatCents'}
DECLARED = 'beim Hochladen so angegeben'
#: what only a bill has; read from any other kind of document it is a number that means something else
_BILL_ONLY = ('amount', 'cost_type_id', 'labor', 'vat')
#: what the rules for bills may find in a tenancy agreement and ``lease`` knows better
_OF_LEASE = ('invoice_number', 'counterparty_name', 'counterparty_iban', 'period_from', 'period_to')
_EMPTY = {'AmountCents': None, 'InvoiceNumber': '', 'CounterpartyName': '', 'CounterpartyIBAN': '',
          'ContactID': None, 'PropertyID': None, 'CostTypeID': None, 'PeriodFrom': None, 'PeriodTo': None,
          'LaborCents': 0, 'VatCents': 0}


def model_settings(db) -> dict:
    return {'endpoint': db.setting('model_endpoint').strip(), 'name': db.setting('model_name').strip()}


def reading_of(doc) -> dict:
    """The stored reading of a document as a dict (empty when there is none)."""
    try:
        return json.loads(doc['Reading']) if doc['Reading'] else {}
    except ValueError:
        return {}


def shown_reading(doc) -> dict:
    """The reading of a document without what its types do not have: a tenancy agreement was read as a bill once, and its
    deposit is no amount to pay. What a contract does say is read anew each time (``lease_of``); of the stored reading only
    what a model found adds to it."""
    reading, types = reading_of(doc), set((doc['DocumentTypes'] or '').split(','))
    if not reading or PRICED_TYPES & types:
        return reading
    of_lease = _OF_LEASE if is_contract(doc) else ()
    return {**reading,
            'fields': {name: found for name, found in reading.get('fields', {}).items()
                       if name not in _BILL_ONLY and (name not in of_lease or found.get('source') == 'model')},
            # an early version spoke of a "Beleg" in them
            'notes': [note for note in reading.get('notes', []) if note.replace('Belegs', 'Dokuments') not in rules.AMOUNT_NOTES]}


def day_of(doc) -> tuple:
    """``(day, sure)`` on which a paper was written; ``(None, False)`` where nobody knows it. Sure is what was read in it -
    of a tenancy agreement what stands above the signatures - or typed by the user. A date in the name of a file may as
    well be that of the scan, and the day of the upload, which stands in where there is no other, says nothing."""
    day = doc['DocumentDate']
    if day and reading_of(doc).get('fields', {}).get('date', {}).get('value') == day:
        return day, True
    if not day or day == doc['UploadedAt'][:10]:
        return None, False
    return day, day != files.date_from_name(doc['OriginalName'])


def is_scan(doc) -> bool:
    """Whether the text of a document was recognised in a picture: then a digit in it may be another one."""
    return text.is_recognised(reading_of(doc).get('notes', []))


def adjustment_of(db, doc):
    """What a paper says about the rent to come (``adjustment.Adjustment``), None as long as it is not read. Like
    ``statement_of`` it works on the text kept when the document was read."""
    row = db.one('SELECT Text FROM DocumentTexts WHERE DocumentID = ?', (doc['ID'],))
    return adjustment.read(row['Text'], doc['PeriodTo'], day_of(doc)[0]) if row else None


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
        return '', 'Die Datei zum Dokument fehlt.'
    if trusted:
        result = isolated.Extract(*text.extract(data, doc['MimeType']), True)
    else:
        result = isolated.extract(data, doc['MimeType'])
    if result.complete and result.text.strip():
        db.execute('INSERT OR REPLACE INTO DocumentTexts (DocumentID, Text) VALUES (?, ?)', (doc['ID'], result.text))
    return result.text, result.note


def read_document(db, document_id: int, use_model: bool = False, ctx=None, trusted: bool = False, kind: str = '') -> dict:
    """Read one document and store the result. Returns the reading as a dict.

    A confirmed document keeps its values: only the reading itself is renewed, for comparison.
    ``trusted``: the file was made by the app itself (demo data) and is read in this process;
    never for an uploaded file. ``kind``: the document type as the user declared it, by the place
    he dropped the paper on; the reader does not decide it then.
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

    _set_kind(reading, doc, kind)
    type_code, who = reading.get('document_type'), None
    if type_code in STATEMENT_TYPES:
        _as_statement(db, reading, content, type_code)
    elif type_code == 'lease':
        who = _as_lease(reading, content, ctx)
    elif type_code in DOCUMENT_TYPES and type_code not in BILL_TYPES:
        _as_no_bill(reading, type_code)
    _where_put(db, reading, document_id)
    values = {'Reading': json.dumps(reading.as_dict(), ensure_ascii=False), 'ReadAt': now(), 'ReadBy': read_by}
    if doc['Status'] != 'confirmed':
        values.update(_EMPTY)
        for name, column in _COLUMNS.items():
            if name in reading.fields:
                values[column] = reading.fields[name]['value']
        earlier = reading_of(doc).get('fields', {}).get('date')
        if 'date' not in reading.fields and earlier and earlier['value'] == doc['DocumentDate']:
            # an earlier reading found a date where this one finds none: back to that of the upload
            values['DocumentDate'] = files.date_from_name(doc['OriginalName']) or doc['UploadedAt'][:10]
        if type_code in DOCUMENT_TYPES:
            values['DocumentTypes'] = type_code
        cost_type = db.get('CostTypes', values.get('CostTypeID')) if values.get('CostTypeID') else None
        if cost_type is not None and PRICED_TYPES & set(values.get('DocumentTypes', doc['DocumentTypes']).split(',')):
            values['CostBearer'] = 'tenant' if cost_type['IsAllocatable'] else 'owner'
        if not doc['Description']:
            label = DOCUMENT_TYPES.get(values.get('DocumentTypes', doc['DocumentTypes']), '')
            if type_code in ('contract', 'receipt'):
                label = rules.title_word(reading.fields['document_type']['quote'], type_code)
            is_lease = who is not None
            if not is_lease:
                who = [part for part in (values.get('CounterpartyName'), values.get('InvoiceNumber')) if part]
            made = ' '.join(([label] if type_code else []) + who)[:200]
            # the name the file was given by its user says more than "Mietvertrag Brandt" - unless the reading knows more than
            # the type or the sender alone: neither replaces a "Dachrinne Hinterhaus" or an "Angebot Mühlentor"
            named = files.upload_words(db, 'Documents', doc)
            values['Description'] = named if named and (
                is_lease or not type_code or not who or tokens(made) <= tokens(named)) else made
        values['Status'] = 'read'
    with db.tx():
        db.update('Documents', document_id, values)
        files.refresh_name(db, 'Documents', document_id)
    return reading.as_dict()


def _set_kind(reading, doc, kind: str) -> None:
    """The type of a document where the text does not decide it: as the user declared it, now or when he
    uploaded it, or as the name of his file says - of a scan nobody can read that is all there is."""
    earlier = reading_of(doc).get('fields', {}).get('document_type') or {}
    kind = kind or (earlier['value'] if earlier.get('source') == 'user' else '')
    if kind:
        reading.set('document_type', kind, DECLARED, 'user')
    elif not reading.get('document_type') and rules.kind_in_name(doc['OriginalName']):
        reading.set('document_type', rules.kind_in_name(doc['OriginalName']), f"Dateiname: {doc['OriginalName']}")


def _where_put(db, reading, document_id: int) -> None:
    """A paper dropped on the page of a property belongs there, unless its text names another. One that names
    only the house of that unit says the same, less exactly."""
    linked = db.q("SELECT p.ID, p.ParentID FROM DocumentLinks l JOIN Properties p ON p.ID = l.EntityID "
                  "WHERE l.DocumentID = ? AND l.EntityType = 'Property'", (document_id,))
    if len(linked) != 1:
        return
    read = reading.fields.get('property_id')
    if read is None or read['source'] == 'context' or read['value'] == linked[0]['ParentID']:
        reading.set('property_id', linked[0]['ID'], DECLARED, 'user')


def _as_lease(reading, content: str, ctx) -> list:
    """Correct what the rules for invoices make of a tenancy agreement: it has no amount to pay, its contact
    is the tenant, its period the time of the lease and its date the day it was signed - any other date without
    a word before it may be a birthday. Returns the last names of the tenants, for the description."""
    found = lease.read(content, ctx)
    for name in _BILL_ONLY:
        reading.fields.pop(name, None)
    for name in (*_OF_LEASE, 'contact_id'):
        if reading.fields.get(name, {}).get('source') != 'model':
            reading.fields.pop(name, None)
    day, line = lease.signing_day(content)
    if day:
        reading.set('date', day, line)
    elif rules.NOTE_DATE in reading.notes:
        reading.fields.pop('date', None)
    reading.notes = [note for note in reading.notes if note != rules.NOTE_DATE and note not in rules.AMOUNT_NOTES]
    for name, target, source in (('reference', 'invoice_number', 'rule'), ('start', 'period_from', 'rule'),
                                 ('end', 'period_to', 'rule'), ('property_id', 'property_id', 'rule')):
        if name in found.fields:
            reading.set(target, found.get(name), found.fields[name]['quote'], source)
    if found.get('tenants'):
        reading.set('contact_id', found.get('tenants')[0], found.fields['tenants']['quote'], 'context')
    return [', '.join(person['LastName'] for person in found.people)] if found.people else []


def _as_no_bill(reading, type_code: str) -> None:
    """Correct what the rules for invoices make of a paper that asks for no payment, whatever numbers it holds. A
    contract keeps who it is with, its kind of cost and an amount that is named as one; a statement for a tenant what
    is left to pay on it. Everything else has none of it, and nobody issued it: only a known contact stays."""
    amount, drop = reading.fields.get('amount'), ['labor', 'vat']
    if type_code == 'contract':
        named = amount and not {rules.NOTE_LARGEST, rules.NOTE_WEAK} & set(reading.notes)
    else:
        named = amount and type_code == 'operating_statement' and any(
            word in fold(amount['quote']) for word in ('nachzahlung', 'guthaben'))
        drop += ['cost_type_id'] + [name for name in ('counterparty_name', 'counterparty_iban')
                                    if reading.fields.get(name, {}).get('source') == 'rule']
    for name in drop if named else drop + ['amount']:
        reading.fields.pop(name, None)
    if not named:
        reading.notes = [note for note in reading.notes if note not in rules.AMOUNT_NOTES]


def _as_statement(db, reading, content: str, type_code: str) -> None:
    """Correct what the rules for invoices make of a property manager's statement or budget: such a
    paper has many kinds of cost and none of its own, its sums are not what is paid, and no
    labour share stands for the whole. What is paid is the result of the statement."""
    for name in ('cost_type_id', 'labor', 'vat', 'amount'):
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
