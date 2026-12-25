# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Fixed receipt rules: ``rules.read_text`` on invented receipt texts and a small client database."""
import pytest

from uimmo import banking, contacts, properties
from uimmo.receipts import rules
from uimmo.util import fmt_iban, make_iban

OWN = make_iban('DE', '100000000000000001')
SUPPLIER = make_iban('DE', '200000000000000002')
OTHER = make_iban('DE', '300000000000000003')

# fields whose quote is the line of the receipt they were read from
LINE_FIELDS = ('document_type', 'date', 'amount', 'labor', 'vat', 'invoice_number', 'period_from', 'period_to',
               'counterparty_iban')


def squash(text):
    return ' '.join(text.split())


def read(db, text):
    return rules.read_text(text, rules.ReadContext(db))


def assert_quoted(reading, text):
    """Every field carries a quote or a reason; the line fields quote a line of the text."""
    flat = squash(text)
    for name, entry in reading.fields.items():
        assert entry['quote'], f'{name} has neither a quote nor a reason'
        assert entry['source'] in ('rule', 'context', 'model')
        if name in LINE_FIELDS:
            assert squash(entry['quote']) in flat, f'quote of {name} is not in the text'


def make_property(db, abbreviation='BSP12', street='Beispielweg 12', **extra):
    values = {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': abbreviation, 'Name': 'Haus',
              'Street': street, 'PostalCode': '12345', 'City': 'Musterstadt', 'LandArea': 500.0,
              'LivingArea': 120.0}
    values.update(extra)
    return properties.save(db, None, values)


def make_supplier(db, company='Beispiel Sanitär GmbH', ibans=(), supplier=1, **extra):
    values = {'ContactType': 'Company', 'Company': company, 'IsSupplier': supplier}
    values.update(extra)
    return contacts.save(db, None, values, iban_list=list(ibans))


CRAFTSMAN = f"""Beispiel Sanitär GmbH · Musterweg 1 · 12345 Musterstadt
Rechnung
Rechnungsnummer: RE-2025-0042
Rechnungsdatum: 14.03.2025
Leistungsdatum: 10.03.2025
Objekt: Beispielweg 12
Position 1 Reparatur Heizkörper 400,00
Nettobetrag 1.000,00 EUR
zzgl. 19% MwSt 190,00 EUR
Gesamtbetrag brutto 1.190,00 EUR
Davon Lohnanteil 600,00 EUR
Bitte überweisen auf IBAN {fmt_iban(SUPPLIER)}
"""

PROPERTY_TAX = """Stadt Beispielstadt · Steueramt
Bescheid über Grundbesitzabgaben für das Kalenderjahr 2025
Kassenzeichen: 4711.0815.12
Bescheiddatum: 20.01.2025
Objekt: Beispielweg 12, 12345 Musterstadt
Grundsteuer B 412,00 EUR
Jahresbetrag 412,00 EUR
Fällig am 15.02.2025: 103,00 EUR
"""

WATER = """Wasserwerke Beispielstadt GmbH
Wasserabrechnung
Datum: 15.01.2026
Rechnungsnummer 2025-W-0007
Abrechnungszeitraum 01.01.2025 - 31.12.2025
Verbrauch 120 m³
Bisher gezahlte Abschläge 300,00 EUR
Nachzahlung 87,65 EUR
"""

INSURANCE = """Beispiel Versicherung AG
Beitragsrechnung Wohngebäudeversicherung
Versicherungsschein-Nr.: WG-123456
Beitragsjahr 2025
Jahresbeitrag 530,40 EUR
Fälligkeit: 15.01.2025
"""


# ── the four kinds of receipt ────────────────────────────────────────────────

def test_craftsman_invoice(db, cost):
    """A tradesman's invoice: gross total (not the net amount), labour, number, date, supplier IBAN."""
    make_property(db)
    reading = read(db, CRAFTSMAN)
    assert reading.get('document_type') == 'invoice'
    assert reading.get('invoice_number') == 'RE-2025-0042'
    assert reading.get('date') == '2025-03-14'
    assert reading.get('amount') == 119000
    assert reading.get('labor') == 60000
    assert reading.get('vat') == 19000
    assert reading.get('counterparty_iban') == SUPPLIER
    assert reading.get('cost_type_id') == cost('INSTANDHALTUNG')
    assert 'period_from' not in reading.fields
    assert 'RE-2025-0042' in reading.keys
    assert reading.notes == []
    assert_quoted(reading, CRAFTSMAN)


def test_craftsman_quotes_name_their_lines(db):
    """The quotes of the amount and the labour are the lines they were read from."""
    reading = read(db, CRAFTSMAN)
    assert reading.fields['amount']['quote'] == 'Gesamtbetrag brutto 1.190,00 EUR'
    assert reading.fields['labor']['quote'] == 'Davon Lohnanteil 600,00 EUR'
    assert reading.fields['date']['quote'] == 'Rechnungsdatum: 14.03.2025'
    assert reading.fields['invoice_number']['quote'] == 'Rechnungsnummer: RE-2025-0042'


def test_property_tax_notice(db, cost):
    """A Grundsteuerbescheid: notice, Kassenzeichen, Jahresbetrag, calendar year as period, cost type."""
    reading = read(db, PROPERTY_TAX)
    assert reading.get('document_type') == 'notice'
    assert reading.get('invoice_number') == '4711.0815.12'
    assert reading.get('date') == '2025-01-20'
    assert reading.get('amount') == 41200
    assert reading.get('period_from') == '2025-01-01'
    assert reading.get('period_to') == '2025-12-31'
    assert reading.get('cost_type_id') == cost('GRUNDSTEUER')
    assert reading.get('counterparty_name') == 'Stadt Beispielstadt'
    assert_quoted(reading, PROPERTY_TAX)


def test_water_statement_with_period_and_back_payment(db, cost):
    """A water statement: period from the stated range, Nachzahlung as the total, not the advances."""
    reading = read(db, WATER)
    assert reading.get('document_type') == 'water'
    assert reading.get('period_from') == '2025-01-01'
    assert reading.get('period_to') == '2025-12-31'
    assert reading.get('amount') == 8765
    assert reading.get('date') == '2026-01-15'
    assert reading.get('invoice_number') == '2025-W-0007'
    assert reading.get('cost_type_id') == cost('WASSER')
    assert reading.get('counterparty_name') == 'Wasserwerke Beispielstadt GmbH'
    assert reading.notes == []
    assert_quoted(reading, WATER)


def test_insurance_premium(db, cost):
    """An insurance premium: Jahresbeitrag as the total, the year as period, the policy number."""
    reading = read(db, INSURANCE)
    assert reading.get('document_type') == 'insurance'
    assert reading.get('amount') == 53040
    assert reading.get('period_from') == '2025-01-01'
    assert reading.get('period_to') == '2025-12-31'
    assert reading.get('invoice_number') == 'WG-123456'
    assert reading.get('cost_type_id') == cost('VERSICHERUNG')
    assert reading.get('counterparty_name') == 'Beispiel Versicherung AG'
    assert_quoted(reading, INSURANCE)


# ── what the client already knows ────────────────────────────────────────────

def test_property_is_found_by_its_street(db):
    """The street of a property written in the receipt names the property."""
    other = make_property(db, 'AND3', 'Andereweg 3')
    wanted = make_property(db)
    reading = read(db, CRAFTSMAN)
    assert reading.get('property_id') == wanted
    assert reading.get('property_id') != other
    assert 'Beispielweg 12' in reading.fields['property_id']['quote']
    assert reading.fields['property_id']['source'] == 'rule'


def test_property_is_found_by_its_abbreviation(db):
    """The abbreviation counts even when written with a dash or blank, if it is long enough."""
    wanted = make_property(db, 'BSP12', 'Ganz andere Straße 99')
    make_property(db, 'AND3', 'Andereweg 3')
    reading = read(db, 'Rechnung\nObjekt BSP-12\nGesamtbetrag 10,00 EUR\n')
    assert reading.get('property_id') == wanted


def test_unit_named_beats_its_building(db):
    """A unit named by its own abbreviation is more specific than the building named by its street."""
    top = make_property(db)
    unit = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': top,
                                      'Abbreviation': 'WE-A3-01', 'Name': 'Wohnung 1'})
    reading = read(db, 'Rechnung\nBeispielweg 12, Wohnung WE-A3-01\nGesamtbetrag 10,00 EUR\n')
    assert reading.get('property_id') == unit


def test_only_property_is_taken_as_default(db):
    """With exactly one whole object and no hint in the text, that object is offered, as context."""
    only = make_property(db)
    reading = read(db, 'Rechnung\nGesamtbetrag 10,00 EUR\n')
    assert reading.get('property_id') == only
    assert reading.fields['property_id']['source'] == 'context'
    assert reading.fields['property_id']['quote']


def test_two_properties_without_hint_give_no_property(db):
    """With several objects and no hint nothing is guessed."""
    make_property(db)
    make_property(db, 'AND3', 'Andereweg 3')
    assert 'property_id' not in read(db, 'Rechnung\nGesamtbetrag 10,00 EUR\n').fields


def test_supplier_is_found_by_iban(db):
    """A supplier whose IBAN stands in the receipt gives contact_id and counterparty_name."""
    supplier = make_supplier(db, ibans=[SUPPLIER])
    reading = read(db, CRAFTSMAN)
    assert reading.get('contact_id') == supplier
    assert reading.get('counterparty_name') == 'Beispiel Sanitär GmbH'
    assert reading.fields['contact_id']['source'] == 'context'
    assert reading.get('counterparty_iban') == SUPPLIER
    assert_quoted(reading, CRAFTSMAN)


def test_supplier_is_found_by_name_at_the_edge(db):
    """Without a matching IBAN a supplier is found by its name in the head of the receipt."""
    supplier = make_supplier(db)
    reading = read(db, 'Beispiel Sanitär GmbH\nRechnung\nGesamtbetrag 10,00 EUR\n')
    assert reading.get('contact_id') == supplier


def test_supplier_is_found_by_match_text(db):
    """A match text of a contact (squeezed, at least four characters) finds it."""
    supplier = make_supplier(db, 'Firma Eins GmbH', MatchText='Sanitaer Beispiel')
    reading = read(db, 'Rechnung\nSanitär-Beispiel, Musterweg 1\nGesamtbetrag 10,00 EUR\n')
    assert reading.get('contact_id') == supplier


def test_contact_that_is_no_supplier_is_not_found_by_name(db):
    """A tenant or owner named in the receipt is not taken as its issuer."""
    make_supplier(db, supplier=0, IsTenant=1)
    reading = read(db, 'Beispiel Sanitär GmbH\nRechnung\nGesamtbetrag 10,00 EUR\n')
    assert 'contact_id' not in reading.fields


def test_contact_found_by_iban_even_when_not_a_supplier(db):
    """The IBAN match does not ask for the supplier role."""
    contact = make_supplier(db, supplier=0, IsTenant=1, ibans=[SUPPLIER])
    assert read(db, CRAFTSMAN).get('contact_id') == contact


def test_own_iban_is_not_the_counterparty(db):
    """An IBAN of the client's own account is never taken as the issuer's IBAN."""
    banking.save_account(db, None, {'Name': 'Mietenkonto', 'IBAN': OWN, 'AccountType': 'Rent'})
    text = f'Beispiel GmbH\nRechnung\nAbbuchung von Konto {fmt_iban(OWN)}\nÜberweisung an {fmt_iban(OTHER)}\n'
    reading = read(db, text)
    assert reading.get('counterparty_iban') == OTHER
    assert OWN not in [e['value'] for e in reading.fields.values()]


def test_only_own_iban_gives_no_counterparty_iban(db):
    """A receipt that names only the client's own IBAN yields no counterparty IBAN."""
    banking.save_account(db, None, {'Name': 'Mietenkonto', 'IBAN': OWN, 'AccountType': 'Rent'})
    reading = read(db, f'Rechnung\nIhr Konto {fmt_iban(OWN)}\nGesamtbetrag 10,00 EUR\n')
    assert 'counterparty_iban' not in reading.fields


def test_cost_type_by_keyword(db, cost):
    """The keywords of the cost types choose the cost type: tax, water, insurance."""
    assert read(db, PROPERTY_TAX).get('cost_type_id') == cost('GRUNDSTEUER')
    assert read(db, WATER).get('cost_type_id') == cost('WASSER')
    assert read(db, INSURANCE).get('cost_type_id') == cost('VERSICHERUNG')
    assert 'Stichwort' in read(db, INSURANCE).fields['cost_type_id']['quote']


def test_income_cost_types_are_not_offered(db, cost):
    """Only expense cost types are candidates, whatever the keywords say."""
    reading = read(db, 'Rechnung\nKaltmiete Nebenkosten Guthaben Kaution\nGesamtbetrag 10,00 EUR\n')
    assert reading.get('cost_type_id') not in (cost('KALTMIETE'), cost('BK_VORAUSZAHLUNG'), cost('KAUTION'))


# ── doubtful input ───────────────────────────────────────────────────────────

def test_empty_text_gives_a_note_and_no_fields(db):
    """No text at all: no field, one note."""
    for text in ('', '   \n\n ', None):
        reading = read(db, text)
        assert reading.fields == {}
        assert reading.notes == ['Das Dokument enthält keinen lesbaren Text.']


def test_total_without_label_takes_the_largest_amount(db):
    """Without a labelled total the largest amount is used, with a note."""
    text = 'Rechnung\nPosition 1 Dichtung 12,00\nPosition 2 Armatur 99,50\nPosition 3 Schraube 3,10\n'
    reading = read(db, text)
    assert reading.get('amount') == 9950
    assert any('größte Betrag' in note for note in reading.notes)
    assert reading.fields['amount']['quote'] == 'Position 2 Armatur 99,50'


def test_negative_total_is_positive_with_note(db):
    """A credit note: the amount is stored positive, the note says it was negative."""
    reading = read(db, 'Gutschrift\nGesamtbetrag -45,00 EUR\n')
    assert reading.get('amount') == 4500
    assert any('negativ' in note for note in reading.notes)


def test_several_total_lines_take_the_last_with_note(db):
    """Two different labelled totals: the last wins and a note says there were several."""
    reading = read(db, 'Rechnung\nGesamtbetrag 100,00 EUR\nZahlbetrag 90,00 EUR\n')
    assert reading.get('amount') == 9000
    assert any('Mehrere Zeilen' in note for note in reading.notes)


def test_equal_total_lines_need_no_note(db):
    """The same total twice is no doubt."""
    reading = read(db, 'Rechnung\nGesamtbetrag 100,00 EUR\nZu zahlender Betrag 100,00 EUR\n')
    assert reading.get('amount') == 10000
    assert reading.notes == []


def test_weak_label_is_noted(db):
    """A line that says only 'Summe' is a weak total and the note says so."""
    reading = read(db, 'Rechnung\nSumme 25,00 EUR\n')
    assert reading.get('amount') == 2500
    assert any('ohne eindeutige Bezeichnung' in note for note in reading.notes)


def test_net_amount_is_no_total(db):
    """A line with the net amount only is not taken as total; the largest amount is the fallback."""
    reading = read(db, 'Rechnung\nNettobetrag 100,00 EUR\n')
    assert any('größte Betrag' in note for note in reading.notes)


def test_advance_payment_is_no_total(db):
    """A weakly labelled line about an advance payment does not count as the total."""
    reading = read(db, 'Rechnung\nVorauszahlung Betrag 300,00 EUR\nGesamtbetrag 50,00 EUR\n')
    assert reading.get('amount') == 5000


def test_text_without_amounts_gives_no_amount(db):
    """No money amount in the text: no amount field and no note about it."""
    reading = read(db, 'Rechnung\nVielen Dank für Ihren Auftrag.\n')
    assert 'amount' not in reading.fields
    assert reading.notes == []


def test_labour_larger_than_total_is_dropped(db):
    """A labour share above the total is nonsense and is not offered."""
    reading = read(db, 'Rechnung\nGesamtbetrag 100,00 EUR\nLohnanteil 200,00 EUR\n')
    assert reading.get('amount') == 10000
    assert 'labor' not in reading.fields


def test_date_without_label_is_noted(db):
    """An unlabelled first date in the head is used, with a note."""
    reading = read(db, 'Beispiel GmbH\n20.03.2025\nRechnung\nGesamtbetrag 10,00 EUR\n')
    assert reading.get('date') == '2025-03-20'
    assert any('ohne Bezeichnung' in note for note in reading.notes)


def test_due_date_is_not_the_document_date(db):
    """Due date and delivery date do not count as the date of the receipt."""
    reading = read(db, 'Rechnung\nFällig am 31.03.2025\nLieferdatum 01.03.2025\nGesamtbetrag 10,00 EUR\n')
    assert 'date' not in reading.fields


def test_period_with_reversed_dates_is_ignored(db):
    """A range whose end lies before its start is no period."""
    reading = read(db, 'Rechnung\nAbrechnungszeitraum 31.12.2025 - 01.01.2025\nGesamtbetrag 10,00 EUR\n')
    assert 'period_from' not in reading.fields


def test_period_in_words_and_with_bis(db):
    """A period written with 'bis' and a month name is read."""
    reading = read(db, 'Rechnung\nLeistungszeitraum 1. März 2025 bis 31. März 2025\nGesamtbetrag 10,00 EUR\n')
    assert (reading.get('period_from'), reading.get('period_to')) == ('2025-03-01', '2025-03-31')


def test_labelled_period_beats_an_unlabelled_one(db):
    """A range next to the word Zeitraum wins over an earlier unlabelled range."""
    text = 'Rechnung\nGültig 01.01.2024 - 31.12.2024\nAbrechnungszeitraum 01.01.2025 - 31.12.2025\n'
    assert read(db, text).get('period_from') == '2025-01-01'


def test_reading_as_dict_and_set_ignores_empty_values():
    """Reading.set drops empty values and cuts long quotes; as_dict hands out all three parts."""
    reading = rules.Reading()
    reading.set('amount', None, 'x')
    reading.set('invoice_number', '', 'x')
    reading.set('date', '2025-01-01', 'q' * 500)
    assert list(reading.fields) == ['date']
    assert len(reading.fields['date']['quote']) == 200
    assert reading.get('amount', 'none') == 'none'
    assert set(reading.as_dict()) == {'fields', 'keys', 'notes'}


def test_very_long_text_is_cut(db):
    """Only MAX_LINES lines are read: an amount after that is not seen."""
    text = 'Rechnung\n' + 'x\n' * rules.MAX_LINES + 'Gesamtbetrag 10,00 EUR\n'
    assert 'amount' not in read(db, text).fields


# ── a paper about a lease is not the lease ───────────────────────────────────

TENANCY = 'Wohnraummietvertrag\nzwischen Jana Sommer und Ida Brandt\n§ 1 Mieträume\n§ 2 Kündigung\nAnlage: Übergabeprotokoll\n'


@pytest.mark.parametrize('text, kind', [
    (TENANCY, 'lease'),
    ('Untermietvertrag\nzwischen Ida Brandt und Carl Neumann', 'lease'),
    ('Hausverwaltung Kranich GmbH, Marktplatz 9\nMietvertrag Nr. 12\nMieter: Ida Brandt', 'lease'),
    ('Wohnungsübergabeprotokoll\nzum Mietvertrag vom 12.12.2023\nMieter: Ida Brandt', 'handover'),
    ('Ida Brandt\nKündigung des Mietvertrags\nhiermit kündige ich zum 31.03.2026.', 'letter'),
    ('Mieterhöhung nach § 558 BGB\nMietvertrag vom 12.12.2023', 'letter'),
    ('Hausverwaltung Kranich GmbH\nIhr Mietvertrag Wohnung 5\nSehr geehrte Frau Brandt,\nanbei erhalten Sie die Hausordnung.', 'letter'),
    ('Messdienst Tropf GmbH\nRechnung Nr. 4711\nGerätemietvertrag 7788, Wasserzähler\nVerbrauchserfassung\nGesamtbetrag 89,00 EUR', 'water'),
    ('Handwerker Muster\nRechnung Nr. 4712\nlaut Mietvertrag § 8\nGesamtbetrag 89,00 EUR', 'invoice'),
])
def test_what_stands_first_says_whether_a_paper_is_the_lease_itself(db, text, kind):
    """A contract leads to the form of a new lease. A notice, a protocol or a bill that names one must not."""
    assert read(db, text).get('document_type') == kind


@pytest.mark.parametrize('name, kind', [
    ('20251015 Mietvertrag Lindner.pdf', 'lease'), ('Wohnraummietvertrag_EG.PDF', 'lease'), ('mietvertrag.jpg', 'lease'),
    ('Kündigung Mietvertrag Lindner.pdf', ''), ('Übergabeprotokoll zum Mietvertrag.pdf', ''), ('scan0001.pdf', ''),
    ('Rechnung 4711.pdf', 'invoice'), ('Handwerkerrechnung.pdf', 'invoice'), ('Jahresabrechnung.pdf', ''),
    ('Wohnflächenberechnung.pdf', ''), ('Quittung zur Rechnung 4711.pdf', 'receipt'), ('Gerätemietvertrag.pdf', 'contract'),
    ('Kündigung Wartungsvertrag.pdf', ''), ('', '')])
def test_the_name_of_a_file_tells_what_it_is(name, kind):
    assert rules.kind_in_name(name) == kind


def test_a_birthday_is_not_the_day_of_a_paper(db):
    text = 'Mietvertrag\nFrau Ida Brandt, geb. 03.04.1988, Lindenweg 3\nHerr Carl Neumann, geboren am 05.06.1987\n'
    assert read(db, text).get('date') is None
    assert read(db, text + 'Beispielstadt, 12.12.2023').get('date') == '2023-12-12'
    assert read(db, 'Gebäudeversicherung Muster AG\nGebühr vom 03.04.2025').get('date') == '2025-04-03'
