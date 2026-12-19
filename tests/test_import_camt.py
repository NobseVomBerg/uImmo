# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""CAMT importer: camt.053 documents built in the test, read by ``camt.parse_xml`` / ``parse_zip``."""
import io
import zipfile

import pytest

from uimmo import importers
from uimmo.importers import camt
from uimmo.importers.base import ImportError_
from uimmo.util import make_iban

NS08 = 'urn:iso:std:iso:20022:tech:xsd:camt.053.001.08'
NS02 = 'urn:iso:std:iso:20022:tech:xsd:camt.053.001.02'
OWN = make_iban('DE', '100000000000000001')
OTHER = make_iban('DE', '200000000000000002')
THIRD = make_iban('DE', '300000000000000003')


def balance(code, amount, ccy='EUR', indicator='CRDT'):
    return (f'<Bal><Tp><CdOrPrtry><Cd>{code}</Cd></CdOrPrtry></Tp><Amt Ccy="{ccy}">{amount}</Amt>'
            f'<CdtDbtInd>{indicator}</CdtDbtInd></Bal>')


def tx(amount=None, name=None, iban=None, party='Dbtr', purposes=(), end_to_end=None, mandate=None,
       creditor_id=None, indicator=None):
    """One TxDtls element; ``party`` says whether ``name``/``iban`` sit under Dbtr or Cdtr."""
    account = 'DbtrAcct' if party == 'Dbtr' else 'CdtrAcct'
    refs = ''
    if end_to_end is not None:
        refs += f'<EndToEndId>{end_to_end}</EndToEndId>'
    if mandate is not None:
        refs += f'<MndtId>{mandate}</MndtId>'
    out = f'<TxDtls><Refs>{refs}</Refs>' if refs else '<TxDtls>'
    if amount is not None:
        out += f'<Amt Ccy="EUR">{amount}</Amt>'
    if indicator:
        out += f'<CdtDbtInd>{indicator}</CdtDbtInd>'
    parties = ''
    if name or creditor_id:
        parties += f'<{party}>'
        if name:
            parties += f'<Nm>{name}</Nm>'
        if creditor_id:
            parties += (f'<Id><PrvtId><Othr><Id>{creditor_id}</Id><SchmeNm><Prtry>SEPA</Prtry></SchmeNm></Othr>'
                        f'</PrvtId></Id>')
        parties += f'</{party}>'
    if iban:
        parties += f'<{account}><Id><IBAN>{iban}</IBAN></Id></{account}>'
    if parties:
        out += f'<RltdPties>{parties}</RltdPties>'
    if purposes:
        out += '<RmtInf>' + ''.join(f'<Ustrd>{p}</Ustrd>' for p in purposes) + '</RmtInf>'
    return out + '</TxDtls>'


def entry(amount, indicator, day='2025-03-03', details='', status='BOOK', value_day=None, ref=None,
          ccy='EUR', version='08'):
    sts = '' if status is None else (f'<Sts><Cd>{status}</Cd></Sts>' if version == '08' else f'<Sts>{status}</Sts>')
    out = f'<Ntry><Amt Ccy="{ccy}">{amount}</Amt><CdtDbtInd>{indicator}</CdtDbtInd>{sts}'
    out += f'<BookgDt><Dt>{day}</Dt></BookgDt>'
    if value_day:
        out += f'<ValDt><Dt>{value_day}</Dt></ValDt>'
    if ref:
        out += f'<AcctSvcrRef>{ref}</AcctSvcrRef>'
    if details:
        out += f'<NtryDtls>{details}</NtryDtls>'
    return out + '</Ntry>'


def statement(entries, balances=(), iban=OWN, ccy=None):
    acct = f'<Acct><Id><IBAN>{iban}</IBAN></Id>' + (f'<Ccy>{ccy}</Ccy>' if ccy else '') + '</Acct>'
    return f'<Stmt><Id>S1</Id>{acct}{"".join(balances)}{"".join(entries)}</Stmt>'


def document(statements, ns=NS08, container='BkToCstmrStmt'):
    if isinstance(statements, str):
        statements = [statements]
    return (f'<?xml version="1.0" encoding="UTF-8"?><Document xmlns="{ns}"><{container}>'
            f'{"".join(statements)}</{container}></Document>').encode('utf-8')


def balanced(*entries, opening='100.00', closing='130.00', **kwargs):
    return statement(list(entries), [balance('OPBD', opening), balance('CLBD', closing)], **kwargs)


def one(data):
    statements = camt.parse_xml(data)
    assert len(statements) == 1
    return statements[0]


def test_credit_and_debit_signs_and_counterparty():
    """A credit is positive with the Dbtr as counterparty, a debit negative with the Cdtr."""
    credit = entry('50.00', 'CRDT', details=tx(name='Erika Muster', iban=OTHER, party='Dbtr'))
    debit = entry('20.00', 'DBIT', day='2025-03-04',
                  details=tx(name='Stadtwerke Beispiel', iban=THIRD, party='Cdtr'))
    result = one(document(balanced(credit, debit)))
    assert result.format == 'CAMT'
    assert result.iban == OWN
    first, second = result.rows
    assert first['AmountCents'] == 5000
    assert first['CounterpartyName'] == 'Erika Muster'
    assert first['CounterpartyIBAN'] == OTHER
    assert first['BookingDate'] == '2025-03-03'
    assert second['AmountCents'] == -2000
    assert second['CounterpartyName'] == 'Stadtwerke Beispiel'
    assert second['CounterpartyIBAN'] == THIRD
    assert result.warnings == []


def test_credit_ignores_cdtr_and_debit_ignores_dbtr():
    """The own side of the transaction is never taken as the counterparty."""
    details = ('<TxDtls><RltdPties><Dbtr><Nm>Zahler</Nm></Dbtr><DbtrAcct><Id><IBAN>' + OTHER + '</IBAN></Id></DbtrAcct>'
               '<Cdtr><Nm>Ich selbst</Nm></Cdtr><CdtrAcct><Id><IBAN>' + OWN + '</IBAN></Id></CdtrAcct>'
               '</RltdPties></TxDtls>')
    credit = entry('10.00', 'CRDT', details=details)
    debit = entry('10.00', 'DBIT', details=details)
    result = one(document(statement([credit, debit])))
    assert (result.rows[0]['CounterpartyName'], result.rows[0]['CounterpartyIBAN']) == ('Zahler', OTHER)
    assert (result.rows[1]['CounterpartyName'], result.rows[1]['CounterpartyIBAN']) == ('Ich selbst', OWN)


def test_purpose_joins_several_ustrd():
    """Several Ustrd lines become one purpose, separated by single blanks."""
    details = tx(name='A', purposes=['Miete März', 'Wohnung 3', '  ', 'Objekt Beispielweg'])
    row = one(document(statement([entry('1.00', 'CRDT', details=details)]))).rows[0]
    assert row['Purpose'] == 'Miete März Wohnung 3 Objekt Beispielweg'


def test_purpose_falls_back_to_additional_information():
    """Without Ustrd the AddtlNtryInf of the entry is the purpose."""
    plain = entry('1.00', 'CRDT').replace('</Ntry>', '<AddtlNtryInf>Entgeltabschluss</AddtlNtryInf></Ntry>')
    row = one(document(statement([plain]))).rows[0]
    assert row['Purpose'] == 'Entgeltabschluss'
    assert row['CounterpartyName'] == ''
    assert row['CounterpartyIBAN'] == ''


def test_references_mandate_creditor_and_bank_ref():
    """EndToEndId, mandate, creditor ID and AcctSvcrRef are carried into the row."""
    details = tx(name='Versicherung Beispiel', iban=THIRD, party='Cdtr', end_to_end='E2E-1', mandate='MANDAT-7',
                 creditor_id='DE98ZZZ09999999999')
    row = one(document(statement([entry('9.90', 'DBIT', details=details, ref='BANKREF-9')]))).rows[0]
    assert row['EndToEndID'] == 'E2E-1'
    assert row['MandateRef'] == 'MANDAT-7'
    assert row['CreditorID'] == 'DE98ZZZ09999999999'
    assert row['BankRef'] == 'BANKREF-9'


def test_end_to_end_notprovided_is_empty():
    """The placeholder NOTPROVIDED is no reference."""
    details = tx(name='A', end_to_end='NOTPROVIDED')
    row = one(document(statement([entry('1.00', 'CRDT', details=details)]))).rows[0]
    assert row['EndToEndID'] == ''


def test_value_date_is_read():
    """The value date of the entry ends up in ValueDate."""
    row = one(document(statement([entry('1.00', 'CRDT', value_day='2025-03-05')]))).rows[0]
    assert row['ValueDate'] == '2025-03-05'


def test_booking_date_falls_back_to_value_date():
    """An entry without BookgDt is dated by its ValDt."""
    raw = entry('1.00', 'CRDT', value_day='2025-03-05').replace('<BookgDt><Dt>2025-03-03</Dt></BookgDt>', '')
    row = one(document(statement([raw]))).rows[0]
    assert row['BookingDate'] == '2025-03-05'


def test_entry_without_any_date_is_dropped_with_warning():
    """An entry with no date cannot be read: it is dropped and the statement says so."""
    raw = entry('1.00', 'CRDT').replace('<BookgDt><Dt>2025-03-03</Dt></BookgDt>', '')
    result = one(document(statement([raw])))
    assert result.rows == []
    assert camt.WARNINGS['bad_entry'] in result.warnings


def test_camt_002_namespace_and_plain_status():
    """Version .02 with a plain Sts text is read like .08."""
    credit = entry('50.00', 'CRDT', details=tx(name='Erika Muster'), version='02')
    result = one(document(balanced(credit, closing='150.00'), ns=NS02))
    assert [r['AmountCents'] for r in result.rows] == [5000]
    assert result.warnings == []


def test_balance_matches_gives_no_warning():
    """Opening balance plus entries equal the closing balance: no warning."""
    result = one(document(balanced(entry('50.00', 'CRDT'), entry('20.00', 'DBIT'))))
    assert result.warnings == []


def test_balance_mismatch_warns():
    """A closing balance that does not fit the entries gives the balance warning."""
    result = one(document(balanced(entry('50.00', 'CRDT'), entry('20.00', 'DBIT'), closing='131.00')))
    assert result.warnings == [camt.WARNINGS['balance']]
    assert len(result.rows) == 2


def test_balance_with_debit_indicator():
    """A negative opening balance (DBIT) is signed correctly."""
    data = document(statement([entry('50.00', 'CRDT')],
                              [balance('OPBD', '10.00', indicator='DBIT'), balance('CLBD', '40.00')]))
    assert one(data).warnings == []


def test_missing_balances_warn():
    """A statement without balances cannot be checked and says so."""
    result = one(document(statement([entry('50.00', 'CRDT')])))
    assert result.warnings == [camt.WARNINGS['no_balance']]


def test_only_one_balance_warns():
    """With only a closing balance the completeness is not checked either."""
    result = one(document(statement([entry('50.00', 'CRDT')], [balance('CLBD', '150.00')])))
    assert result.warnings == [camt.WARNINGS['no_balance']]


def test_pending_entry_is_skipped_with_warning():
    """An entry with status PDNG is not read and not counted into the balance check."""
    result = one(document(balanced(entry('50.00', 'CRDT'), entry('99.00', 'DBIT', status='PDNG'),
                                   closing='150.00')))
    assert [r['AmountCents'] for r in result.rows] == [5000]
    assert result.warnings == [camt.WARNINGS['skipped_status']]


def test_entry_without_status_is_booked_in_a_statement():
    """In a statement (camt.053) an entry without status counts as booked."""
    result = one(document(balanced(entry('50.00', 'CRDT', status=None), closing='150.00')))
    assert len(result.rows) == 1


def test_entry_without_status_is_skipped_in_a_report():
    """In a report (camt.052) an entry without status is not known to be booked."""
    data = document(f'<Rpt><Id>R1</Id><Acct><Id><IBAN>{OWN}</IBAN></Id></Acct>'
                    + entry('50.00', 'CRDT', status=None) + '</Rpt>', container='BkToCstmrAcctRpt')
    result = one(data)
    assert result.rows == []
    assert camt.WARNINGS['skipped_status'] in result.warnings


def test_batch_entry_with_matching_parts_is_split():
    """A batch entry whose parts add up to its amount gives one row per part."""
    details = (tx(amount='10.00', name='Mieter Eins', iban=OTHER, purposes=['Miete Eins'])
               + tx(amount='20.00', name='Mieter Zwei', iban=THIRD, purposes=['Miete Zwei']))
    result = one(document(balanced(entry('30.00', 'CRDT', details=details), closing='130.00')))
    assert [(r['AmountCents'], r['CounterpartyName'], r['CounterpartyIBAN']) for r in result.rows] == [
        (1000, 'Mieter Eins', OTHER), (2000, 'Mieter Zwei', THIRD)]
    assert [r['Purpose'] for r in result.rows] == ['Miete Eins', 'Miete Zwei']
    assert result.warnings == []


def test_batch_debit_parts_are_negative():
    """The parts of a debit batch are negative, with the Cdtr as counterparty."""
    details = (tx(amount='10.00', name='Lieferant Eins', party='Cdtr')
               + tx(amount='5.50', name='Lieferant Zwei', party='Cdtr'))
    result = one(document(balanced(entry('15.50', 'DBIT', details=details), closing='84.50')))
    assert [(r['AmountCents'], r['CounterpartyName']) for r in result.rows] == [
        (-1000, 'Lieferant Eins'), (-550, 'Lieferant Zwei')]


def test_batch_entry_with_wrong_sum_is_one_row_with_warning():
    """Parts that do not add up to the batch amount: one row for the batch and a warning."""
    details = (tx(amount='10.00', name='Mieter Eins', purposes=['Miete Eins'])
               + tx(amount='15.00', name='Mieter Zwei', purposes=['Miete Zwei']))
    result = one(document(balanced(entry('30.00', 'CRDT', details=details), closing='130.00')))
    assert [r['AmountCents'] for r in result.rows] == [3000]
    assert result.rows[0]['CounterpartyName'] == ''
    assert result.warnings == [camt.WARNINGS['split_mismatch']]


def test_batch_entry_with_part_without_amount_is_one_row():
    """A part without its own amount cannot be summed: the batch stays one row."""
    details = tx(amount='10.00', name='Mieter Eins') + tx(name='Mieter Zwei')
    result = one(document(balanced(entry('30.00', 'CRDT', details=details), closing='130.00')))
    assert [r['AmountCents'] for r in result.rows] == [3000]


def test_reversal_entry_is_marked():
    """A reversal (RvslInd true) gets the prefix Storno in its purpose."""
    raw = entry('5.00', 'DBIT', details=tx(name='A', purposes=['Rueckgabe'])).replace(
        '<NtryDtls>', '<RvslInd>true</RvslInd><NtryDtls>')
    row = one(document(statement([raw]))).rows[0]
    assert row['Purpose'] == 'Storno: Rueckgabe'


def test_foreign_currency_statement_gives_no_rows():
    """A statement in USD is not read: no rows and one warning."""
    data = document(statement([entry('50.00', 'CRDT', ccy='USD')],
                              [balance('OPBD', '1.00', 'USD'), balance('CLBD', '51.00', 'USD')], ccy='USD'))
    result = one(data)
    assert result.rows == []
    assert len(result.warnings) == 1
    assert 'nicht auf Euro' in result.warnings[0]


def test_one_foreign_entry_makes_the_statement_foreign():
    """Even one entry in another currency keeps the whole statement from being read."""
    result = one(document(statement([entry('50.00', 'CRDT'), entry('5.00', 'CRDT', ccy='USD')])))
    assert result.rows == []
    assert 'nicht auf Euro' in result.warnings[0]


def test_unreadable_amount_is_dropped_with_warning():
    """An entry with a non-numeric amount is dropped, the others are kept."""
    result = one(document(statement([entry('abc', 'CRDT'), entry('7.00', 'CRDT')])))
    assert [r['AmountCents'] for r in result.rows] == [700]
    assert camt.WARNINGS['bad_entry'] in result.warnings


def test_unknown_indicator_is_dropped_with_warning():
    """An unknown credit/debit indicator makes the entry unreadable."""
    result = one(document(statement([entry('7.00', 'XXXX')])))
    assert result.rows == []
    assert camt.WARNINGS['bad_entry'] in result.warnings


def test_amount_rounds_half_up_to_cents():
    """Amounts with more than two decimals are rounded half up to whole cents."""
    result = one(document(statement([entry('0.005', 'CRDT')])))
    assert result.rows[0]['AmountCents'] == 1


def test_several_statements_get_numbered_labels():
    """A document with two statements gives two results labelled by number."""
    data = document([balanced(entry('50.00', 'CRDT'), closing='150.00'),
                     balanced(entry('5.00', 'CRDT'), opening='0.00', closing='5.00', iban=OTHER)])
    results = camt.parse_xml(data, 'datei.xml')
    assert [r.label for r in results] == ['datei.xml (Auszug 1)', 'datei.xml (Auszug 2)']
    assert [r.iban for r in results] == [OWN, OTHER]


def test_iban_is_normalised():
    """Spaces and lower case in the statement IBAN are removed."""
    spaced = ' '.join([OWN[i:i + 4] for i in range(0, len(OWN), 4)]).lower()
    assert one(document(statement([entry('1.00', 'CRDT')], iban=spaced))).iban == OWN


def test_dtd_is_refused():
    """A document with a DOCTYPE is refused for safety."""
    data = (b'<?xml version="1.0"?><!DOCTYPE Document [<!ENTITY x "y">]><Document xmlns="' + NS08.encode()
            + b'"><BkToCstmrStmt/></Document>')
    with pytest.raises(ImportError_) as error:
        camt.parse_xml(data)
    assert 'DTD' in str(error.value)


def test_plain_doctype_without_entity_is_refused():
    """Even a bare DOCTYPE without entities is refused."""
    with pytest.raises(ImportError_):
        camt.parse_xml(b'<!DOCTYPE Document><Document/>')


def test_not_xml_is_refused():
    """Text that is no XML raises ImportError_."""
    with pytest.raises(ImportError_):
        camt.parse_xml(b'this is not xml')


def test_xml_that_is_no_camt_is_refused():
    """Well-formed XML of another kind raises ImportError_."""
    with pytest.raises(ImportError_):
        camt.parse_xml(b'<Document xmlns="urn:other"><Foo/></Document>')
    with pytest.raises(ImportError_):
        camt.parse_xml(b'<Invoice/>')


def test_camt_without_statement_is_refused():
    """A CAMT container without any statement raises ImportError_."""
    with pytest.raises(ImportError_):
        camt.parse_xml(document([]))


def test_oversized_xml_is_refused(monkeypatch):
    """A document above the size limit is refused before it is parsed."""
    monkeypatch.setattr(camt, 'MAX_XML_BYTES', 50)
    with pytest.raises(ImportError_) as error:
        camt.parse_xml(document(balanced(entry('1.00', 'CRDT'))))
    assert 'zu groß' in str(error.value)


def make_zip(files: dict) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def test_zip_with_two_xml_files():
    """Every XML file of a ZIP is read, in order, labelled by its file name."""
    first = document(balanced(entry('50.00', 'CRDT'), closing='150.00'))
    second = document(balanced(entry('5.00', 'CRDT'), opening='0.00', closing='5.00', iban=OTHER))
    results = camt.parse_zip(make_zip({'a.xml': first, 'b.xml': second, 'readme.txt': 'ignored'}))
    assert [r.label for r in results] == ['a.xml', 'b.xml']
    assert [r.iban for r in results] == [OWN, OTHER]
    assert [r.rows[0]['AmountCents'] for r in results] == [5000, 500]


def test_zip_without_xml_is_refused():
    """A ZIP holding no XML file raises ImportError_."""
    with pytest.raises(ImportError_):
        camt.parse_zip(make_zip({'notes.txt': 'hello'}))


def test_zip_ignores_macos_resource_files():
    """Resource-fork entries under __MACOSX/ are not read as statements."""
    good = document(balanced(entry('50.00', 'CRDT'), closing='150.00'))
    results = camt.parse_zip(make_zip({'a.xml': good, '__MACOSX/a.xml': b'junk'}))
    assert len(results) == 1


def test_broken_zip_is_refused():
    """Bytes that are no archive raise ImportError_."""
    with pytest.raises(ImportError_):
        camt.parse_zip(b'PK\x03\x04 this is not a zip')


def test_zip_with_bad_xml_inside_is_refused():
    """An XML file inside a ZIP that is no CAMT document raises ImportError_."""
    with pytest.raises(ImportError_):
        camt.parse_zip(make_zip({'a.xml': b'<x/>'}))


def test_parse_upload_chooses_by_content():
    """parse_upload picks the reader from the content: XML, ZIP, CSV; the name matters little."""
    xml = document(balanced(entry('50.00', 'CRDT'), closing='150.00'))
    assert importers.parse_upload('x.dat', xml)[0].format == 'CAMT'
    assert importers.parse_upload('x.dat', b'\xef\xbb\xbf' + xml)[0].format == 'CAMT'
    assert importers.parse_upload('x.dat', make_zip({'a.xml': xml}))[0].format == 'CAMT'
    csv_data = 'Buchungstag;Betrag\n01.03.2025;12,50\n'.encode('utf-8')
    result = importers.parse_upload('export.csv', csv_data)
    assert len(result) == 1
    assert result[0].format == 'CSV'
    assert result[0].rows[0]['AmountCents'] == 1250


def test_parse_upload_zip_is_recognised_by_content():
    """A ZIP is recognised by its first bytes even with a wrong file name."""
    xml = document(balanced(entry('50.00', 'CRDT'), closing='150.00'))
    assert importers.parse_upload('statement.csv', make_zip({'a.xml': xml}))[0].format == 'CAMT'


def test_parse_upload_unknown_format_is_refused():
    """Binary data without separators and without a known suffix raises ImportError_."""
    with pytest.raises(ImportError_):
        importers.parse_upload('x.bin', b'\x00\x01\x02\x03')


def test_parse_upload_too_large_is_refused(monkeypatch):
    """A file above MAX_UPLOAD_BYTES is refused at once."""
    monkeypatch.setattr(importers, 'MAX_UPLOAD_BYTES', 10)
    with pytest.raises(ImportError_):
        importers.parse_upload('x.csv', b'Buchungstag;Betrag\n' * 5)
