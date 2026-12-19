# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Bank statements in CAMT format (ISO 20022 XML): camt.053 and camt.052.

Reads the versions .02, .04 and .08 by local element name, so the namespace does not matter.
A file may hold several statements, a ZIP several files. The logic follows the reader of
uBuchhaltung (``importers/camt.py``); amounts end up as integer cents here.

What is checked, and reported as a warning rather than silently fixed:

* opening balance + entries must equal the closing balance,
* an entry that is not booked (pending, information) is skipped,
* a batch entry is split into its parts only when the parts add up to the batch,
* a statement in another currency than euro is not read at all.
"""
import io
import zipfile
from decimal import Decimal, InvalidOperation

from ..money import to_cents
from ..util import parse_date
from .base import ImportError_, Statement, reference, text
from .safe_xml import UnsafeXml, parse_untrusted_xml

MAX_XML_BYTES = 20 * 1024 * 1024
MAX_ZIP_ENTRIES = 50
MAX_ZIP_TOTAL_BYTES = 100 * 1024 * 1024
MAX_ZIP_RATIO = 200
MAX_AMOUNT = Decimal('1e11')
CONTAINERS = {'BkToCstmrStmt': 'Stmt', 'BkToCstmrAcctRpt': 'Rpt'}

WARNINGS = {
    'balance': 'Anfangssaldo und Umsätze ergeben nicht den Schlusssaldo. Der Auszug ist möglicherweise unvollständig.',
    'no_balance': 'Der Auszug nennt keinen Anfangs- oder Schlusssaldo. Die Vollständigkeit ist nicht geprüft.',
    'split_mismatch': 'Die Einzelbeträge einer Sammelbuchung ergeben nicht ihre Summe. Sie wurde als ein Umsatz gelesen.',
    'skipped_status': 'Vorgemerkte Umsätze wurden übergangen.',
    'bad_entry': 'Ein Umsatz war nicht lesbar und wurde übergangen.',
}


def _local(tag) -> str:
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''


def _children(el, name) -> list:
    return [c for c in el if _local(c.tag) == name] if el is not None else []


def _path(el, *names):
    for name in names:
        if el is None:
            return None
        el = next((c for c in el if _local(c.tag) == name), None)
    return el


def _text(el, *names) -> str:
    node = _path(el, *names)
    return (node.text or '').strip() if node is not None else ''


def _amount(node) -> Decimal:
    raw = (node.text or '').strip() if node is not None else ''
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ImportError_('Betrag nicht lesbar.') from None
    if not value.is_finite() or abs(value) >= MAX_AMOUNT:
        raise ImportError_('Betrag nicht lesbar.')
    return value


def _signed(amount: Decimal, indicator: str) -> Decimal:
    if indicator == 'DBIT':
        return -amount
    if indicator == 'CRDT':
        return amount
    raise ImportError_('Unbekannte Soll/Haben-Kennung.')


def _date(el):
    if el is None:
        return None
    return parse_date((_text(el, 'Dt') or _text(el, 'DtTm'))[:10])


def _booked(entry, strict: bool) -> bool:
    status = _text(entry, 'Sts') or _text(entry, 'Sts', 'Cd') or _text(entry, 'Sts', 'Prtry')
    return status == 'BOOK' if status else not strict


def _currency(node):
    """Currency named at an ``Amt`` element: None when it names none."""
    if node is None or node.get('Ccy') is None:
        return None
    return node.get('Ccy').strip().upper()


def _foreign(stmt) -> bool:
    mentions = [_text(stmt, 'Acct', 'Ccy').upper() or None]
    mentions += [_currency(_path(entry, 'Amt')) for entry in _children(stmt, 'Ntry')]
    mentions += [_currency(_path(bal, 'Amt')) for bal in _children(stmt, 'Bal')]
    return any(m is not None and m != 'EUR' for m in mentions)


def _creditor_id(tx) -> str:
    for holder in (_path(tx, 'RltdPties', 'Cdtr', 'Id', 'PrvtId'), _path(tx, 'RltdPties', 'Cdtr', 'Pty', 'Id', 'PrvtId')):
        for other in _children(holder, 'Othr'):
            if _text(other, 'SchmeNm', 'Prtry').upper() == 'SEPA':
                return reference(_text(other, 'Id'))
    return ''


def _row(entry, tx, value: Decimal, day: str, prefix: str) -> dict:
    name = iban = ''
    purpose = ''
    if tx is not None:
        party, account = ('Dbtr', 'DbtrAcct') if value > 0 else ('Cdtr', 'CdtrAcct')
        related = _path(tx, 'RltdPties')
        name = _text(related, party, 'Nm') or _text(related, party, 'Pty', 'Nm')
        iban = _text(related, account, 'Id', 'IBAN').replace(' ', '').upper()
        lines = [(u.text or '').strip() for u in _children(_path(tx, 'RmtInf'), 'Ustrd')]
        purpose = ' '.join(line for line in lines if line) or _text(tx, 'AddtlTxInf')
    purpose = purpose or _text(entry, 'AddtlNtryInf')
    return {
        'BookingDate': day,
        'ValueDate': _date(_path(entry, 'ValDt')),
        'AmountCents': to_cents(value),
        'CounterpartyName': text(name, 140),
        'CounterpartyIBAN': iban if iban.isalnum() and len(iban) <= 34 else '',
        'Purpose': text(prefix + purpose),
        'EndToEndID': reference(_text(tx, 'Refs', 'EndToEndId')),
        'MandateRef': reference(_text(tx, 'Refs', 'MndtId')),
        'CreditorID': _creditor_id(tx) if tx is not None else '',
        'BankRef': reference(_text(entry, 'AcctSvcrRef')),
    }


def _entry_rows(entry, amount: Decimal, indicator: str, day: str, warnings: list) -> list:
    prefix = 'Storno: ' if _text(entry, 'RvslInd').lower() == 'true' else ''
    details = [t for d in _children(entry, 'NtryDtls') for t in _children(d, 'TxDtls')]
    if len(details) > 1:
        parts = []
        for tx in details:
            node = _path(tx, 'Amt')
            if node is None or _currency(node) not in (None, 'EUR'):
                parts = None
                break
            parts.append((tx, _signed(_amount(node), _text(tx, 'CdtDbtInd') or indicator)))
        if parts is not None:
            if sum(p[1] for p in parts) == _signed(amount, indicator):
                return [_row(entry, tx, value, day, prefix) for tx, value in parts]
            warnings.append('split_mismatch')
    return [_row(entry, details[0] if len(details) == 1 else None, _signed(amount, indicator), day, prefix)]


def _balance(stmt, codes):
    for bal in _children(stmt, 'Bal'):
        if _text(bal, 'Tp', 'CdOrPrtry', 'Cd') in codes:
            return _signed(_amount(_path(bal, 'Amt')), _text(bal, 'CdtDbtInd'))
    return None


def _statement(stmt, strict: bool, label: str) -> Statement:
    iban = (_text(stmt, 'Acct', 'Id', 'IBAN') or _text(stmt, 'Acct', 'Id', 'Othr', 'Id')).replace(' ', '').upper()
    result = Statement(format='CAMT', iban=iban, label=label)
    if _foreign(stmt):
        result.warnings.append('Der Auszug lautet nicht auf Euro und wurde nicht gelesen.')
        return result
    found, total, skipped = [], Decimal(0), False
    for entry in _children(stmt, 'Ntry'):
        if not _booked(entry, strict):
            skipped = True
            continue
        try:
            amount = _amount(_path(entry, 'Amt'))
            indicator = _text(entry, 'CdtDbtInd')
            day = _date(_path(entry, 'BookgDt')) or _date(_path(entry, 'ValDt'))
            if day is None:
                raise ImportError_('Datum fehlt.')
            rows = _entry_rows(entry, amount, indicator, day, found)
            total += _signed(amount, indicator)
            result.rows.extend(rows)
        except ImportError_:
            found.append('bad_entry')
    if skipped:
        found.append('skipped_status')
    try:
        opening, closing = _balance(stmt, ('OPBD', 'PRCD')), _balance(stmt, ('CLBD',))
        if opening is None or closing is None:
            found.append('no_balance')
        elif to_cents(opening + total) != to_cents(closing):
            found.append('balance')
    except ImportError_:
        found.append('balance')
    result.warnings = [WARNINGS[key] for key in dict.fromkeys(found)]
    return result


def parse_xml(data: bytes, label: str = '') -> list:
    """Statements of one CAMT document."""
    try:
        # a byte order mark or blank lines before the declaration are no reason to refuse a statement
        root = parse_untrusted_xml(data.lstrip(b'\xef\xbb\xbf \t\r\n'), MAX_XML_BYTES)
    except UnsafeXml as error:
        if error.reason == 'too_large':
            raise ImportError_('Die XML-Datei ist zu groß.') from None
        if error.reason == 'dtd':
            raise ImportError_('XML mit DTD oder Entity-Deklaration wird aus Sicherheitsgründen nicht gelesen.') from None
        raise ImportError_('Die Datei ist kein gültiges XML.') from None
    frames = [c for c in root if _local(c.tag) in CONTAINERS] if _local(root.tag) == 'Document' else []
    if len(frames) != 1:
        raise ImportError_('Die Datei ist kein CAMT-Kontoauszug (camt.053) und kein CAMT-Kontobericht (camt.052).')
    kind = CONTAINERS[_local(frames[0].tag)]
    statements = _children(frames[0], kind)
    if not statements:
        raise ImportError_('Die Datei enthält keinen Kontoauszug.')
    out = []
    for number, stmt in enumerate(statements, 1):
        name = label if len(statements) == 1 else f'{label} (Auszug {number})'.strip()
        out.append(_statement(stmt, kind == 'Rpt', name))
    return out


def parse_zip(data: bytes) -> list:
    """Statements of all XML files in a ZIP. The archive is read in memory, never unpacked to disk."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ImportError_('Die Datei ist kein gültiges ZIP-Archiv.') from None
    out, total = [], 0
    with archive:
        infos = [i for i in archive.infolist() if not i.is_dir() and i.filename.lower().endswith('.xml')
                 and not i.filename.startswith('__MACOSX/')]
        if not infos:
            raise ImportError_('Das ZIP enthält keine XML-Dateien.')
        if len(infos) > MAX_ZIP_ENTRIES:
            raise ImportError_(f'Das ZIP enthält mehr als {MAX_ZIP_ENTRIES} XML-Dateien.')
        for info in infos:
            if info.flag_bits & 0x1:
                raise ImportError_('Verschlüsselte ZIP-Archive werden nicht gelesen.')
            if info.file_size > MAX_XML_BYTES or (
                    info.compress_size and info.file_size / info.compress_size > MAX_ZIP_RATIO):
                raise ImportError_('Eine Datei im ZIP ist zu groß oder unplausibel stark gepackt.')
            try:
                with archive.open(info) as handle:
                    content = handle.read(MAX_XML_BYTES + 1)          # never trust the stated size
            except (zipfile.BadZipFile, NotImplementedError, RuntimeError):
                raise ImportError_('Eine Datei im ZIP ist nicht lesbar.') from None
            total += len(content)
            if len(content) > MAX_XML_BYTES or total > MAX_ZIP_TOTAL_BYTES:
                raise ImportError_('Das ZIP ist entpackt zu groß.')
            out.extend(parse_xml(content, text(info.filename, 80)))
    return out
