# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""CSV importer: ``csvbank.parse`` on exports built in the test."""
import pytest

from uimmo.importers import csvbank
from uimmo.importers.base import ImportError_
from uimmo.util import make_iban

OWN = make_iban('DE', '100000000000000001')
OTHER = make_iban('DE', '200000000000000002')
THIRD = make_iban('DE', '300000000000000003')

HEADER_A = ('Buchungsdatum;Wertstellung;Status;Zahlungspflichtige*r;Zahlungsempfänger*in;Verwendungszweck;'
            'Umsatztyp;IBAN;Betrag (€);Gläubiger-ID;Mandatsreferenz;Kundenreferenz')
HEADER_B = 'Buchungstag;Valutadatum;Begünstigter/Zahlungspflichtiger;Kontonummer/IBAN;Verwendungszweck;Betrag;Währung'


def variant_a(*rows, header=HEADER_A, iban=OWN):
    """A bank export with a preamble (account line with IBAN) and the first heading variant."""
    lines = ['Umsatzanzeige;Beispielbank', f'IBAN;{iban}', 'Zeitraum;01.03.2025 - 31.03.2025', '', header, *rows]
    return ('\n'.join(lines) + '\n').encode('utf-8')


def variant_b(*rows):
    lines = ['Kontoauszug Beispielkonto', '', HEADER_B, *rows]
    return ('\n'.join(lines) + '\n').encode('cp1252')


def test_outgoing_payment_takes_the_payee_as_counterparty():
    """For money going out the counterparty is the Zahlungsempfänger, the IBAN column is theirs."""
    data = variant_a(f'03.03.2025;03.03.2025;Gebucht;Erika Muster;Stadtwerke Beispiel;Abschlag März;Lastschrift;'
                     f'{OTHER};-41,25;DE98ZZZ09999999999;MANDAT-7;E2E-1')
    result = csvbank.parse(data)
    assert result.format == 'CSV'
    assert len(result.rows) == 1
    row = result.rows[0]
    assert row['AmountCents'] == -4125
    assert row['CounterpartyName'] == 'Stadtwerke Beispiel'
    assert row['CounterpartyIBAN'] == OTHER
    assert row['BookingDate'] == '2025-03-03'
    assert row['ValueDate'] == '2025-03-03'
    assert row['CreditorID'] == 'DE98ZZZ09999999999'
    assert row['MandateRef'] == 'MANDAT-7'
    assert row['EndToEndID'] == 'E2E-1'
    assert row['BankRef'] == ''
    assert result.warnings == []


def test_incoming_payment_takes_the_payer_as_counterparty():
    """For money coming in the counterparty is the Zahlungspflichtige."""
    data = variant_a(f'04.03.2025;04.03.2025;Gebucht;Erika Muster;Hausverwaltung Beispiel;Miete März;Gutschrift;'
                     f'{OTHER};1.234,56;;;')
    row = csvbank.parse(data).rows[0]
    assert row['AmountCents'] == 123456
    assert row['CounterpartyName'] == 'Erika Muster'


def test_preamble_iban_is_the_account():
    """An IBAN in the lines above the heading is taken as the account of the statement."""
    assert csvbank.parse(variant_a(f'03.03.2025;;;A;B;Z;;{OTHER};1,00;;;')).iban == OWN


def test_no_preamble_iban_gives_empty_account():
    """Without an IBAN above the heading the account stays empty."""
    data = f'{HEADER_A}\n03.03.2025;;;A;B;Z;;{OTHER};1,00;;;\n'.encode('utf-8')
    assert csvbank.parse(data).iban == ''


def test_posting_text_is_added_to_the_purpose():
    """The Umsatztyp is appended to the purpose in brackets unless the purpose already says it."""
    data = variant_a('03.03.2025;;;A;B;Miete März;Überweisung;;1,00;;;',
                     '04.03.2025;;;A;B;Überweisung Miete;Überweisung;;1,00;;;')
    first, second = csvbank.parse(data).rows
    assert first['Purpose'] == 'Miete März (Überweisung)'
    assert second['Purpose'] == 'Überweisung Miete'


def test_euro_sign_and_eur_heading_both_name_the_amount():
    """'Betrag (€)' and 'Betrag (EUR)' are the same column."""
    for header in (HEADER_A, HEADER_A.replace('Betrag (€)', 'Betrag (EUR)')):
        rows = csvbank.parse(variant_a('03.03.2025;;;A;B;Z;;;12,50;;;', header=header)).rows
        assert [r['AmountCents'] for r in rows] == [1250]


def test_second_variant_in_cp1252():
    """A cp1252 export with Buchungstag/Valutadatum/Währung is read, umlauts included."""
    data = variant_b(f'03.03.25;04.03.25;Müller & Söhne;{OTHER};Rechnung 17;-15.000;EUR')
    assert b'\xfc' in data
    result = csvbank.parse(data)
    assert len(result.rows) == 1
    row = result.rows[0]
    assert row['AmountCents'] == -1500000
    assert row['CounterpartyName'] == 'Müller & Söhne'
    assert row['CounterpartyIBAN'] == OTHER
    assert row['BookingDate'] == '2025-03-03'
    assert row['ValueDate'] == '2025-03-04'
    assert row['Purpose'] == 'Rechnung 17'


@pytest.mark.parametrize('text,cents', [('1.234,56', 123456), ('-15.000', -1500000), ('-41,25', -4125),
                                        ('1234,56', 123456), ('12', 1200), ('-0,05', -5), ('+7,00', 700)])
def test_amount_notations(text, cents):
    """German amount notations in the Betrag column give the right cents."""
    data = variant_a(f'03.03.2025;;;A;B;Z;;;{text};;;')
    assert csvbank.parse(data).rows[0]['AmountCents'] == cents


@pytest.mark.parametrize('text,iso', [('31.03.25', '2025-03-31'), ('31.03.2025', '2025-03-31'),
                                      ('2025-03-31', '2025-03-31'), ('1.3.25', '2025-03-01')])
def test_date_notations(text, iso):
    """Dates as TT.MM.JJ, TT.MM.JJJJ and ISO give ISO text."""
    assert csvbank.parse(variant_a(f'{text};;;A;B;Z;;;1,00;;;')).rows[0]['BookingDate'] == iso


def test_row_without_booking_day_is_skipped_with_warning():
    """A pending row without Buchungstag is skipped and counted in a warning."""
    data = variant_a('03.03.2025;;;A;B;Z;;;1,00;;;', ';;Vorgemerkt;A;B;Z;;;2,00;;;')
    result = csvbank.parse(data)
    assert [r['AmountCents'] for r in result.rows] == [100]
    assert result.warnings == ['1 Zeilen ohne Buchungstag (vorgemerkte Umsätze) wurden übergangen.']


def test_foreign_currency_row_is_skipped_with_warning():
    """A row in USD is not read and is counted in a warning."""
    data = variant_b(f'03.03.25;04.03.25;Firma Beispiel;{OTHER};Zweck;10,00;EUR',
                     f'04.03.25;04.03.25;Firma Beispiel;{OTHER};Zweck;20,00;USD')
    result = csvbank.parse(data)
    assert [r['AmountCents'] for r in result.rows] == [1000]
    assert result.warnings == ['1 Zeilen in fremder Währung wurden übergangen.']


def test_euro_sign_as_currency_is_accepted():
    """A currency cell holding the euro sign counts as euro."""
    data = variant_b('03.03.25;04.03.25;Firma Beispiel;;Zweck;10,00;€')
    assert len(csvbank.parse(data).rows) == 1


def test_unreadable_amount_row_is_skipped_with_warning():
    """A row whose amount is no German number is skipped and counted."""
    data = variant_a('03.03.2025;;;A;B;Z;;;1,00;;;', '04.03.2025;;;A;B;Z;;;abc;;;', '05.03.2025;;;A;B;Z;;;1,234;;;')
    result = csvbank.parse(data)
    assert len(result.rows) == 1
    assert result.warnings == ['2 Zeilen mit unlesbarem Betrag wurden übergangen.']


def test_unrecognised_headings_are_refused_with_the_names_found():
    """A file without a recognisable heading row raises ImportError_ that lists the column names."""
    data = 'Foo;Bar;Baz\n1;2;3\n'.encode('utf-8')
    with pytest.raises(ImportError_) as error:
        csvbank.parse(data)
    message = str(error.value)
    assert 'Foo' in message and 'Bar' in message and 'Baz' in message
    assert 'Buchungstag' in message


def test_empty_file_is_refused():
    """An empty file raises ImportError_ and says that nothing was found."""
    with pytest.raises(ImportError_) as error:
        csvbank.parse(b'')
    assert 'nichts' in str(error.value)


def test_heading_with_date_but_no_amount_is_refused():
    """A heading with a date column but neither Betrag nor Soll/Haben is no statement."""
    with pytest.raises(ImportError_):
        csvbank.parse('Buchungstag;Verwendungszweck\n01.03.2025;x\n'.encode('utf-8'))


def test_rows_are_sorted_by_date_ascending():
    """Exports list the newest first; the rows come out oldest first, equal days keep their order."""
    data = variant_a('05.03.2025;;;A;B;fünf;;;5,00;;;', '03.03.2025;;;A;B;drei a;;;3,00;;;',
                     '03.03.2025;;;A;B;drei b;;;4,00;;;', '04.03.2025;;;A;B;vier;;;4,00;;;')
    assert [r['Purpose'] for r in csvbank.parse(data).rows] == ['drei a', 'drei b', 'vier', 'fünf']


def test_sorting_crosses_the_year_boundary():
    """Sorting is by date, not by the text of the German notation."""
    data = variant_a('02.01.2026;;;A;B;neu;;;1,00;;;', '30.12.2025;;;A;B;alt;;;1,00;;;')
    assert [r['Purpose'] for r in csvbank.parse(data).rows] == ['alt', 'neu']


def test_debit_and_credit_columns():
    """Soll/Haben columns replace Betrag: debit is negative whatever its sign in the file."""
    data = ('Buchungstag;Name;Verwendungszweck;Soll;Haben\n'
            '03.03.2025;Lieferant Beispiel;Rechnung;12,00;\n'
            '04.03.2025;Lieferant Beispiel;Rechnung;-3,50;\n'
            '05.03.2025;Erika Muster;Miete;;50,00\n').encode('utf-8')
    result = csvbank.parse(data)
    assert [r['AmountCents'] for r in result.rows] == [-1200, -350, 5000]
    assert [r['CounterpartyName'] for r in result.rows] == ['Lieferant Beispiel', 'Lieferant Beispiel', 'Erika Muster']


def test_row_without_debit_or_credit_is_skipped():
    """A row with both Soll and Haben empty moves nothing: it is skipped and counted, not read as 0 cents."""
    data = 'Buchungstag;Name;Soll;Haben\n03.03.2025;Firma Beispiel;;\n'.encode('utf-8')
    result = csvbank.parse(data)
    assert result.rows == []
    assert any('unlesbarem Betrag' in warning for warning in result.warnings)


def test_tab_delimited_file():
    """The delimiter is guessed: a tab-separated export is read like a semicolon one."""
    data = 'Buchungstag\tBetrag\tVerwendungszweck\n03.03.2025\t-8,00\tKontoführung\n'.encode('utf-8')
    row = csvbank.parse(data).rows[0]
    assert (row['AmountCents'], row['Purpose']) == (-800, 'Kontoführung')


def test_quoted_field_with_delimiter_and_line_break():
    """A quoted purpose that contains the delimiter and a line break stays one field, on one line."""
    data = ('Buchungstag;Betrag;Verwendungszweck\n03.03.2025;-1,00;"Miete; Wohnung 3\nMärz"\n').encode('utf-8')
    row = csvbank.parse(data).rows[0]
    assert row['Purpose'] == 'Miete; Wohnung 3 März'


def test_file_without_rows_warns():
    """A file with a heading but no entries gives no rows and a warning."""
    result = csvbank.parse(variant_a())
    assert result.rows == []
    assert result.warnings == ['Die Datei enthält keine lesbaren Umsätze.']


def test_placeholder_references_are_dropped():
    """NOTPROVIDED in the Kundenreferenz column is no reference."""
    data = variant_a('03.03.2025;;;A;B;Z;;;1,00;;;NOTPROVIDED')
    assert csvbank.parse(data).rows[0]['EndToEndID'] == ''


def test_invalid_iban_in_column_is_ignored():
    """A cell that holds no valid IBAN gives an empty counterparty IBAN."""
    data = variant_a('03.03.2025;;;A;B;Z;;DE00 1234 5678 9012 3456 78;1,00;;;')
    assert csvbank.parse(data).rows[0]['CounterpartyIBAN'] == ''


def test_oversized_file_is_refused(monkeypatch):
    """A file above MAX_BYTES raises ImportError_."""
    monkeypatch.setattr(csvbank, 'MAX_BYTES', 10)
    with pytest.raises(ImportError_):
        csvbank.parse(variant_a('03.03.2025;;;A;B;Z;;;1,00;;;'))


def test_too_many_rows_are_refused(monkeypatch):
    """More rows than MAX_ROWS raise ImportError_."""
    monkeypatch.setattr(csvbank, 'MAX_ROWS', 3)
    rows = [f'0{i}.03.2025;;;A;B;Z;;;1,00;;;' for i in range(1, 6)]
    with pytest.raises(ImportError_):
        csvbank.parse(variant_a(*rows))


def test_booking_text_alone_is_the_purpose_without_purpose_column():
    """With only a Buchungstext column (no Verwendungszweck) it serves as the purpose."""
    data = 'Buchungstag;Betrag;Buchungstext\n03.03.2025;-1,00;Gebühr\n'.encode('utf-8')
    assert csvbank.parse(data).rows[0]['Purpose'] == 'Gebühr'
