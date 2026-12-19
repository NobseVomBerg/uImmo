# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Bank statements as CSV, as German banks export them.

There is no standard. What the exports share is a heading row with recognisable names, so the
reader looks for that row and maps its columns by name (``COLUMNS``): booking day, amount,
the other party, its IBAN, the purpose. Lines above the heading are the bank's preamble; an
IBAN found there is taken as the account. A file whose headings are not recognised is refused
with the list of names that were found - nothing is guessed.

Amounts are read strictly in German notation (``money.parse``), dates as ``TT.MM.JJJJ``,
``TT.MM.JJ`` or ISO. A row without a booking day (a pending entry) is skipped and counted.
"""
import csv
import io

from .. import money
from ..util import find_ibans, fold, parse_date
from .base import ImportError_, Statement, reference, text

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 50_000
MAX_PREAMBLE = 40

# meaning -> folded heading names, most specific first
COLUMNS = {
    'date': ('buchungstag', 'buchungsdatum', 'buchung', 'datum'),
    'value_date': ('valutadatum', 'wertstellung', 'wertstellungstag', 'valuta', 'wert'),
    'amount': ('betrag eur', 'betrag', 'umsatz in eur', 'umsatz'),
    'debit': ('soll',),
    'credit': ('haben',),
    'payer': ('zahlungspflichtige r',),
    'payee': ('zahlungsempfaenger in',),
    'name': ('beguenstigter zahlungspflichtiger', 'name zahlungsbeteiligter', 'auftraggeber empfaenger',
             'empfaenger zahlungspflichtiger', 'auftraggeber beguenstigter', 'gegenpartei', 'empfaenger',
             'auftraggeber', 'name'),
    'iban': ('kontonummer iban', 'iban zahlungsbeteiligter', 'iban gegenkonto', 'gegenkonto iban', 'iban',
             'kontonummer'),
    'purpose': ('verwendungszweck', 'vorgang verwendungszweck', 'buchungstext'),
    'posting_text': ('buchungstext', 'umsatztyp', 'umsatzart'),
    'currency': ('waehrung',),
    'end_to_end': ('kundenreferenz end to end', 'kundenreferenz', 'end to end referenz'),
    'mandate': ('mandatsreferenz',),
    'creditor': ('glaeubiger id',),
}


def _decode(data: bytes) -> str:
    for encoding in ('utf-8-sig', 'cp1252'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ImportError_('Die CSV-Datei ließ sich nicht lesen.')


def _delimiter(sample: str) -> str:
    counts = {d: sample.count(d) for d in (';', '\t', ',')}
    return max(counts, key=counts.get)


def _map_columns(header: list) -> dict:
    """``{meaning: column index}`` for a heading row."""
    names = [fold(cell) for cell in header]
    mapping = {}
    for meaning, wanted in COLUMNS.items():
        for candidate in wanted:
            for index, name in enumerate(names):
                if name == candidate and index not in mapping.values():
                    mapping[meaning] = index
                    break
            if meaning in mapping:
                break
    # "Buchungstext" is the purpose only where no real purpose column exists
    if mapping.get('purpose') == mapping.get('posting_text'):
        mapping.pop('posting_text', None)
    return mapping


def _is_header(mapping: dict) -> bool:
    return 'date' in mapping and ('amount' in mapping or ('debit' in mapping and 'credit' in mapping))


def parse(data: bytes) -> Statement:
    if len(data) > MAX_BYTES:
        raise ImportError_('Die CSV-Datei ist zu groß.')
    content = _decode(data)
    lines = content.splitlines()
    delimiter = _delimiter('\n'.join(lines[:MAX_PREAMBLE]))
    try:
        rows = list(csv.reader(io.StringIO(content), delimiter=delimiter))
    except csv.Error:
        raise ImportError_('Die CSV-Datei ließ sich nicht lesen.') from None
    if len(rows) > MAX_ROWS:
        raise ImportError_('Die CSV-Datei hat zu viele Zeilen. Bitte einen kürzeren Zeitraum exportieren.')

    header_at, mapping = None, {}
    for index, row in enumerate(rows[:MAX_PREAMBLE]):
        candidate = _map_columns(row)
        if _is_header(candidate):
            header_at, mapping = index, candidate
            break
    if header_at is None:
        seen = ', '.join(text(c, 30) for c in (rows[0] if rows else [])[:12])
        raise ImportError_('Die CSV-Datei wurde nicht als Kontoauszug erkannt: Es fehlt eine Kopfzeile mit '
                           f'Buchungstag und Betrag. Gefunden: {seen or "nichts"}.')

    statement = Statement(format='CSV')
    preamble = ' '.join(' '.join(row) for row in rows[:header_at])
    ibans = find_ibans(preamble)
    statement.iban = ibans[0] if ibans else ''

    def cell(row, meaning) -> str:
        index = mapping.get(meaning)
        return row[index].strip() if index is not None and index < len(row) else ''

    skipped = unreadable = foreign = 0
    for row in rows[header_at + 1:]:
        if not any(c.strip() for c in row):
            continue
        day = parse_date(cell(row, 'date'))
        if day is None:
            skipped += 1
            continue
        currency = cell(row, 'currency').upper()
        if currency and currency not in ('EUR', '€'):
            foreign += 1
            continue
        try:
            if 'amount' in mapping:
                amount = money.parse(cell(row, 'amount'))
            else:
                credit, debit = money.parse_or_none(cell(row, 'credit')), money.parse_or_none(cell(row, 'debit'))
                if credit is None and debit is None:
                    raise ValueError('no amount')        # a row that moves nothing is not a transaction
                amount = (credit or 0) - abs(debit or 0)
        except ValueError:
            unreadable += 1
            continue
        if 'payer' in mapping and 'payee' in mapping:
            name = cell(row, 'payee') if amount < 0 else cell(row, 'payer')
        else:
            name = cell(row, 'name') or cell(row, 'payee') or cell(row, 'payer')
        purpose = cell(row, 'purpose')
        posting = cell(row, 'posting_text')
        if posting and fold(posting) not in fold(purpose):
            purpose = f'{purpose} ({posting})' if purpose else posting
        found = find_ibans(cell(row, 'iban'))
        statement.rows.append({
            'BookingDate': day,
            'ValueDate': parse_date(cell(row, 'value_date')),
            'AmountCents': amount,
            'CounterpartyName': text(name, 140),
            'CounterpartyIBAN': found[0] if found else '',
            'Purpose': text(purpose),
            'EndToEndID': reference(cell(row, 'end_to_end')),
            'MandateRef': reference(cell(row, 'mandate')),
            'CreditorID': reference(cell(row, 'creditor')),
            'BankRef': '',
        })
    # exports list the newest entry first; keep the order of the days, oldest first
    statement.rows.sort(key=lambda r: r['BookingDate'])
    if skipped:
        statement.warnings.append(f'{skipped} Zeilen ohne Buchungstag (vorgemerkte Umsätze) wurden übergangen.')
    if unreadable:
        statement.warnings.append(f'{unreadable} Zeilen mit unlesbarem Betrag wurden übergangen.')
    if foreign:
        statement.warnings.append(f'{foreign} Zeilen in fremder Währung wurden übergangen.')
    if not statement.rows:
        statement.warnings.append('Die Datei enthält keine lesbaren Umsätze.')
    return statement
