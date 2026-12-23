# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""What ``receipts.lease`` reads from the text of a tenancy agreement.

The contracts here are made up, each written the way another landlord writes his. What is read
fills the form of a new lease and nothing else, so the rule is the one of all readers: a value
that is not certain stays empty and is said in a note.
"""
import pytest

from uimmo import contacts, properties
from uimmo.receipts import lease, rules

PARTIES = '''Wohnraummietvertrag
zwischen
Jana und Felix Sommer, Am Hang 4, 54321 Beispielstadt
- Vermieter -
und
Frau Ida Brandt, geb. 03.04.1988, Lindenweg 3, 54323 Altbach
- Mieter -
wird folgender Mietvertrag geschlossen:
'''
TABLE = PARTIES + '''§ 1 Mieträume
Vermietet wird die Wohnung Nr. 5 im Dachgeschoss des Hauses Eschenring 8, 54323 Altbach, Wohnfläche 88,00 m².
Die Wohnung wird von 3 Personen bezogen.
§ 2 Mietzeit
Das Mietverhältnis beginnt am 01.01.2024 und läuft auf unbestimmte Zeit.
Die Kündigung ist spätestens am 3. Werktag eines Kalendermonats zulässig.
§ 3 Miete
Grundmiete 790,00 EUR
Betriebskostenvorauszahlung 160,00 EUR
Heizkostenvorauszahlung 80,00 EUR
Stellplatz Nr. 4 35,00 EUR
Gesamtmiete 1.065,00 EUR
§ 5 Kaution
Der Mieter leistet eine Mietsicherheit in Höhe von 2.370,00 EUR.
'''
SENTENCES = '''Mietvertrag Nr. MV-2018-09
Vermieter: Jana Sommer und Felix Sommer, Am Hang 4, 54321 Beispielstadt
Mieter: Svenja Albrecht und Jörg Albrecht, bisher wohnhaft Neuer Weg 2, 54321 Beispielstadt
1. Mietsache ist die Wohnung im 1. OG des Hauses Ahornstraße 7 in Beispielstadt.
2. Das Mietverhältnis beginnt am 1. September 2018.
3. Die monatliche Nettokaltmiete beträgt 880,- €. Daneben zahlt der Mieter eine Vorauszahlung auf die
Betriebskosten in Höhe von 210 € monatlich.
4. Die Mieter zahlen eine Kaution von 2.640 Euro.
'''


@pytest.fixture
def stock(db):
    """A house with two flats, a flat in a condominium, the owners and three tenants."""
    ids = {}
    house = properties.save(db, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Ahorn7',
                                       'Street': 'Ahornstraße 7', 'PostalCode': '54321', 'City': 'Beispielstadt',
                                       'LandArea': 600.0, 'LivingArea': 200.0, 'Country': 'Deutschland', 'IsActive': 1})
    ids['house'] = house
    for key, name in (('og1', 'Wohnung 1. OG'), ('og2', 'Wohnung 2. OG')):
        ids[key] = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': house,
                                              'Abbreviation': f'Ahorn7-{key.upper()}', 'Name': name, 'IsActive': 1})
    ids['we5'] = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'Abbreviation': 'Esche8-WE5',
                                            'Name': 'Wohnung 5', 'Street': 'Eschenring 8', 'PostalCode': '54323',
                                            'City': 'Altbach', 'Share': 240, 'ShareTotal': 1000, 'IsActive': 1})
    people = {'jana': ('Jana', 'Sommer'), 'felix': ('Felix', 'Sommer'), 'brandt': ('Ida', 'Brandt'),
              'svenja': ('Svenja', 'Albrecht'), 'joerg': ('Jörg', 'Albrecht')}
    for key, (first, last) in people.items():
        ids[key] = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': first, 'LastName': last,
                                            'Country': 'Deutschland'})
    for owner in ('jana', 'felix'):
        for top in (house, properties.top_of(db, ids['we5'])['ID']):
            properties.add_ownership(db, top, ids[owner], 1, 2, '2015-06-01', None)
    return db, ids


def read(stock_, text):
    db, _ = stock_
    return lease.read(text, rules.ReadContext(db))


def test_a_contract_with_a_table_of_amounts_is_read_completely(stock):
    _, ids = stock
    found = read(stock, TABLE)
    assert found.get('tenants') == [ids['brandt']]
    assert found.get('property_id') == ids['we5']
    assert found.get('start') == '2024-01-01' and found.get('end') is None
    assert (found.get('cold_rent'), found.get('operating_advance'), found.get('heating_advance'), found.get('other')) \
        == (79000, 16000, 8000, 3500)
    assert found.get('deposit') == 237000 and found.get('persons') == 3
    assert found.sums_ok is True and found.notes == []


def test_each_value_comes_with_the_line_it_was_taken_from(stock):
    found = read(stock, TABLE)
    assert found.fields['cold_rent']['quote'] == 'Grundmiete 790,00 EUR'
    assert found.fields['start']['quote'].startswith('Das Mietverhältnis beginnt am 01.01.2024')
    assert 'Ida Brandt' in found.fields['tenants']['quote'] and 'Sommer' not in found.fields['tenants']['quote']


def test_a_contract_in_sentences_with_amounts_without_cents(stock):
    _, ids = stock
    found = read(stock, SENTENCES)
    assert found.get('tenants') == [ids['svenja'], ids['joerg']]
    assert found.get('property_id') == ids['og1']
    assert found.get('start') == '2018-09-01'
    assert (found.get('cold_rent'), found.get('operating_advance'), found.get('deposit')) == (88000, 21000, 264000)
    assert found.get('heating_advance') is None and found.get('other') is None
    assert found.get('reference') == 'MV-2018-09'
    assert found.sums_ok is None


def test_the_landlords_are_never_offered_as_tenants(stock):
    """A contract that names the tenant first: the block before the word "Mieter" must not be the landlords'."""
    _, ids = stock
    text = TABLE.replace('- Vermieter -', '(nachfolgend Vermieter genannt)').replace('- Mieter -', '(nachfolgend Mieterin)')
    assert read(stock, text).get('tenants') == [ids['brandt']]
    swapped = ('Mietvertrag\nMieter und Vermieter schließen diesen Vertrag.\nJana und Felix Sommer, Am Hang 4\n'
               'Das Mietverhältnis beginnt am 01.01.2024.\n')
    found = read(stock, swapped)
    assert found.get('tenants') is None
    assert any('Wer mietet' in note for note in found.notes)


def test_a_tenant_without_a_contact_is_named_and_not_guessed(stock):
    found = read(stock, TABLE.replace('Ida Brandt', 'Carla Neumann'))
    assert found.get('tenants') is None
    assert any('Carla Neumann' in note and 'Kontakt' in note for note in found.notes)


def test_a_second_tenant_without_a_contact_is_not_passed_over(stock):
    """Found in the browser: one of two tenants was a contact, and nothing said that the other was missing."""
    _, ids = stock
    found = read(stock, TABLE.replace('Frau Ida Brandt, geb.', 'Frau Ida Brandt und Herrn Carl Neumann, geb.'))
    assert found.get('tenants') == [ids['brandt']]
    assert any('Carl Neumann' in note and 'Nicht zu jedem Namen' in note for note in found.notes)


def test_a_fixed_term_gives_the_end(stock):
    by_range = TABLE.replace('Das Mietverhältnis beginnt am 01.01.2024 und läuft auf unbestimmte Zeit.',
                             'Mietzeit: 01.01.2024 bis 31.12.2025')
    found = read(stock, by_range)
    assert (found.get('start'), found.get('end')) == ('2024-01-01', '2025-12-31')
    by_sentence = TABLE.replace('und läuft auf unbestimmte Zeit.', '.\nDas Mietverhältnis ist befristet und endet am '
                                '31.12.2025, ohne dass es einer Kündigung bedarf.')
    found = read(stock, by_sentence)
    assert (found.get('start'), found.get('end')) == ('2024-01-01', '2025-12-31')


def test_a_waiver_of_notice_is_no_end(stock):
    text = TABLE.replace('und läuft auf unbestimmte Zeit.', 'und läuft auf unbestimmte Zeit. Beide Seiten verzichten '
                         'bis zum 31.12.2026 auf eine Kündigung.')
    assert read(stock, text).get('end') is None


def test_a_total_that_is_not_the_sum_is_said(stock):
    found = read(stock, TABLE.replace('Gesamtmiete 1.065,00 EUR', 'Gesamtmiete 1.100,00 EUR'))
    assert found.sums_ok is False
    assert any('1.100,00' in note and 'Summe' in note for note in found.notes)
    assert found.get('cold_rent') == 79000


def test_a_rent_that_includes_the_costs_is_no_cold_rent(stock):
    text = PARTIES + 'Das Mietverhältnis beginnt am 01.01.2024.\nDie Miete beträgt 950,00 EUR einschließlich aller Nebenkosten.\n'
    found = read(stock, text)
    assert found.get('cold_rent') is None and found.get('operating_advance') is None
    assert any('einschließlich' in note for note in found.notes)


def test_only_a_total_is_no_cold_rent_either(stock):
    found = read(stock, PARTIES + 'Mietbeginn: 01.01.2024\nGesamtmiete monatlich: 950,00 EUR\n')
    assert found.get('cold_rent') is None
    assert any('950,00' in note and 'Gesamtmiete' in note for note in found.notes)


def test_one_amount_for_operating_and_heating_costs_stands_with_the_operating_costs(stock):
    text = PARTIES + 'Kaltmiete 700,00 EUR\nBetriebs- und Heizkostenvorauszahlung 240,00 EUR\nGesamt 940,00 EUR\n'
    found = read(stock, text)
    assert (found.get('cold_rent'), found.get('operating_advance'), found.get('heating_advance')) == (70000, 24000, None)
    assert found.sums_ok is True
    assert any('in einem Betrag' in note for note in found.notes)
    bracket = PARTIES + 'Kaltmiete 700,00 EUR\nBetriebskostenvorauszahlung (inkl. Heizkosten) 240,00 EUR\n'
    found = read(stock, bracket)
    assert (found.get('operating_advance'), found.get('heating_advance')) == (24000, None)


def test_a_label_alone_on_its_line_takes_the_amount_of_the_next(stock):
    found = read(stock, PARTIES + 'Grundmiete\n790,00 EUR\nBetriebskostenvorauszahlung\n160,00 EUR\n')
    assert (found.get('cold_rent'), found.get('operating_advance')) == (79000, 16000)


def test_labels_in_one_column_and_amounts_in_the_next_are_not_paired(stock):
    """A table read column by column: which amount belongs to which label cannot be told."""
    found = read(stock, PARTIES + 'Grundmiete\nBetriebskostenvorauszahlung\nHeizkostenvorauszahlung\n790,00 EUR\n160,00 EUR\n'
                                  '80,00 EUR\n')
    assert found.get('cold_rent') is None and found.get('operating_advance') is None and found.get('heating_advance') is None


@pytest.mark.parametrize('line', [
    'Die Miete erhöht sich ab dem 01.01.2026 auf 850,00 EUR.',
    'Die Betriebskosten betrugen im Vorjahr jährlich 1.900,00 EUR.',
    'Die Wohnung hat eine Miete je m² von 9,50 EUR bei 88,00 m².',
    'Miete: 3 Zimmer, 88,00 m², 2021',
    'Die Kaution beträgt drei Monatsmieten.',
    'Heizung: Gaszentralheizung, Baujahr 1998',
])
def test_lines_that_only_look_like_an_amount_of_the_lease(stock, line):
    found = read(stock, PARTIES + line + '\n')
    for name in ('cold_rent', 'operating_advance', 'heating_advance', 'other', 'deposit'):
        assert found.get(name) is None, name


def test_a_deposit_measured_in_rents_is_the_amount_behind_it(stock):
    text = PARTIES + 'Nettokaltmiete: 720,00 €\nDie Mieter zahlen eine Kaution in Höhe von drei Nettokaltmieten, das sind 2.160,00 €.\n'
    found = read(stock, text)
    assert (found.get('cold_rent'), found.get('deposit')) == (72000, 216000)


def test_the_parties_in_one_sentence(stock):
    _, ids = stock
    text = ('Mietvertrag über Wohnraum\nZwischen Jana Sommer und Felix Sommer, Am Hang 4, 54321 Beispielstadt (nachfolgend\n'
            'Vermieter genannt) und Frau Ida Brandt (nachfolgend Mieterin genannt) wird folgender Vertrag geschlossen.\n')
    found = read(stock, text)
    assert found.get('tenants') == [ids['brandt']]
    assert found.tenant_text == 'Frau Ida Brandt'


def test_a_later_rent_of_a_stepped_lease_is_left_to_the_user(stock):
    text = TABLE.replace('§ 5 Kaution', 'Staffelmiete: Die Grundmiete erhöht sich ab dem 01.01.2026 auf 830,00 EUR.\n§ 5 Kaution')
    found = read(stock, text)
    assert found.get('cold_rent') == 79000
    assert any('Staffel' in note for note in found.notes)


def test_dates_that_are_not_the_start(stock):
    text = PARTIES + ('Die Kündigungsfrist beginnt am 01.02.2024.\nBeginn der Renovierung: 05.12.2023\n'
                      'Übergabe der Wohnung am 28.12.2023.\n')
    assert read(stock, text).get('start') is None
    assert read(stock, text + 'Mietbeginn: 1.1.2024\n').get('start') == '2024-01-01'


def test_a_sentence_that_the_paper_breaks_is_still_read(stock):
    """Found by the run through the forms: a paragraph ends its lines where the paper is full."""
    text = PARTIES + ('Das Mietverhältnis beginnt am 01.01.2024 und läuft auf unbestimmte Zeit. Die Kündigung ist spätestens am\n'
                      'dritten Werktag eines Kalendermonats zulässig. Die Wohnung wird von 2\nPersonen bewohnt. Das '
                      'Mietverhältnis ist befristet und endet am\n31.12.2025.\n')
    found = read(stock, text)
    assert (found.get('start'), found.get('end'), found.get('persons')) == ('2024-01-01', '2025-12-31', 2)
    assert 'Personen bewohnt' in found.fields['persons']['quote']
    broken = PARTIES + 'Das Mietverhältnis beginnt am\n1. März 2024.\n'
    assert read(stock, broken).get('start') == '2024-03-01'


def test_a_date_far_behind_the_word_is_not_its_date(stock):
    text = PARTIES + ('Mit Beginn des Mietverhältnisses übergibt der Vermieter die Schlüssel. Der Mieter hat die Wohnung bei '
                      'einer Besichtigung am 02.12.2023 gesehen.\n')
    assert read(stock, text).get('start') is None


def test_the_house_alone_is_not_a_unit(stock):
    """The lease form needs the flat. A contract that names only a house with several flats leaves it open."""
    _, ids = stock
    text = PARTIES + 'Vermietet wird eine Wohnung im Haus Ahornstraße 7 in Beispielstadt.\nMietbeginn: 01.01.2024\n'
    found = read(stock, text)
    assert found.get('property_id') is None
    assert any('Ahorn7' in note and 'Einheit' in note for note in found.notes)


def test_the_address_of_the_landlords_is_not_the_flat(stock):
    """The landlords live in a house of their own that is in the stock too."""
    _, ids = stock
    text = TABLE.replace('Am Hang 4, 54321 Beispielstadt', 'Ahornstraße 7, 54321 Beispielstadt')
    assert read(stock, text).get('property_id') == ids['we5']


def test_a_text_that_is_no_contract_gives_nothing_but_notes(stock):
    for text in ('', '   \n', 'M i e t v e r t r a g\n~~ ,.- 79o,oo EUR ;; Mi eter\n', 'Rechnung 4711\nBetrag 79,00 EUR\n'):
        found = read(stock, text)
        assert found.fields == {}, text
        assert found.notes, text


def test_very_long_and_strange_texts_do_not_stop_the_reader(stock):
    found = read(stock, TABLE + ('Miete ' * 5000) + '\n' + ('(' * 3000) + '\n' + ('9' * 4000) + ',00 EUR\n' + '\x00\ufffd' * 500)
    assert found.get('cold_rent') == 79000


def test_the_reading_can_be_shown_as_a_dict(stock):
    data = read(stock, TABLE).as_dict()
    assert set(data) == {'fields', 'notes', 'people', 'sums_ok', 'tenant_text', 'total_cents'}
    assert data['total_cents'] == 106500


# ── amounts the reader has no word for ───────────────────────────────────────

NAMELESS = 'Für den Anschluss zahlt der Mieter: 35 € |'
RENT = PARTIES + f'''§ 3 Miete
Grundmiete: 540 € |
Vorauszahlung auf die Betriebskosten: 95 € i|
{NAMELESS}
Gesamtmiete: 670 €
Kaution: 1.080,00 €
'''
AMOUNTS = ('cold_rent', 'operating_advance', 'heating_advance', 'other')


def amounts(found) -> tuple:
    return tuple(found.get(name) for name in AMOUNTS)


def test_an_amount_missing_to_the_whole_rent_stands_under_other_costs(stock):
    """Found by the owner of a stock: the contract listed a third amount under a name of its own. It was passed
    over without a word, and the sum did not fit."""
    found = read(stock, RENT)
    assert amounts(found) == (54000, 9500, None, 3500)
    assert found.fields['other']['quote'] == NAMELESS
    assert found.sums_ok is True and found.total_cents == 67000
    assert [note for note in found.notes if 'Gesamtmiete' in note] == [
        'Unter „Sonstiges“ steht der Betrag, der zur Gesamtmiete noch fehlte: 35,00 €. Ist er eine Vorauszahlung, gehört er zu '
        'den Betriebs- oder Heizkosten.']


@pytest.mark.parametrize('lines, expected', [
    ('Anschluss: 20 €\nGartennutzung: 15 €', (54000, 9500, None, 3500)),                       # together they are what is missing
    ('Nebenkosten für den Anschluss: 35 €', (54000, 13000, None, None)),                       # a second advance adds to the first
    ('Die Heizung wird über einen eigenen Zähler abgerechnet, der im Keller des Hauses hängt und vom Mieter selbst abgelesen wird: 35 €',
     (54000, 9500, None, 3500)),                                                               # too far behind the word to be named by it
])
def test_other_ways_to_say_the_missing_amount(stock, lines, expected):
    found = read(stock, RENT.replace(NAMELESS, lines))
    assert amounts(found) == expected
    assert found.sums_ok is True


@pytest.mark.parametrize('line, expected', [
    ('Sonstige Kosten: 35 C |', (54000, 9500, None, 3500)),
    ('Sonstige Kosten betragen 35 ie|', (54000, 9500, None, 3500)),
    ('Verwaltungskosten: 35', (54000, 9500, None, 3500)),
    ('Kabelanschluss = 35,- &', (54000, 9500, None, 3500)),
    ('Stellplatz: 35 C', (54000, 9500, None, 3500)),
    ('Heizkosten: 35 C', (54000, 9500, 3500, None)),
])
def test_the_missing_amount_is_found_without_its_euro_sign(stock, line, expected):
    """A scan makes anything of a euro sign. The number alone would be a guess, but it is the very one that is missing."""
    found = read(stock, RENT.replace(NAMELESS, line))
    assert amounts(found) == expected and found.sums_ok is True
    assert any(entry['quote'] == line for entry in found.fields.values())
    # without the whole rent of the contract nothing says so
    assert amounts(read(stock, RENT.replace(NAMELESS, line).replace('Gesamtmiete: 670 €\n', ''))) == (54000, 9500, None, None)


def test_an_amount_alone_on_its_line_is_shown_with_the_words_above_it(stock):
    found = read(stock, RENT.replace(NAMELESS, 'Für den Anschluss an das Netz zahlt der Mieter jeden Monat\n35 €'))
    assert found.get('other') == 3500
    assert found.fields['other']['quote'] == 'Für den Anschluss an das Netz zahlt der Mieter jeden Monat 35 €'


@pytest.mark.parametrize('line, expected', [
    ('Grundmiete: 9,00 €/m² x 60 m² = 540 €', (54000, None, None, None)),
    ('Grundmiete (60 m²): 9,00 EUR je qm, monatlich 540,00 EUR', (54000, None, None, None)),
    ('Grundmiete 9,00 € pro Quadratmeter', (None, None, None, None)),
    ('Betriebskosten: 1,50 €/m² = 90,00 €', (None, 9000, None, None)),
])
def test_a_price_for_a_square_metre_is_no_rent(stock, line, expected):
    assert amounts(read(stock, PARTIES + line + '\n')) == expected


def test_what_an_amount_consists_of_does_not_take_its_name(stock):
    found = read(stock, PARTIES + 'Kaltmiete 540 €\nNebenkosten (Betriebskosten 60 €, Heizkosten 70 €) 130 €\nWarmmiete 670 €\n')
    assert amounts(found) == (54000, 13000, None, None) and found.sums_ok is True
    assert found.fields['operating_advance']['quote'].endswith('130 €')


def test_the_whole_rent_may_stand_above_its_parts(stock):
    text = RENT.replace('Gesamtmiete: 670 €\n', '').replace('Grundmiete:', 'Die Gesamtmiete beträgt 670 € und besteht aus:\nGrundmiete:')
    assert amounts(read(stock, text)) == (54000, 9500, None, 3500)


@pytest.mark.parametrize('lines', [
    'Für den Anschluss zahlt der Mieter: 40 €',                                    # another amount
    'Anschluss: 20 €\nGartennutzung: 25 €',                                        # neither one nor both
    'Grundsteuer jährlich 35 €',
    'Die Vormieter zahlten zuletzt (Anschluss 35 €) weniger.',
    'Für den Anschluss zahlt der Mieter noch nichts.' + '\nHausordnung' * 14 + '\nMeldung an die Hausverwaltung: 35 €',
    'Für jeden verlorenen Schlüssel zahlt der Mieter 35 €.',                       # exactly what is missing, but paid once
    'Für jeden verlorenen Schlüssel zahlt der Mieter\n35 € innerhalb eines Monats.',
    'Kleinreparaturen trägt der Mieter bis 35 €.',
    'Je Mahnung: 35 €',
    'Schornsteinfeger 35 € jährlich',
    'Stromzähler Nr.: 35',                                                         # a number, but no amount
    'Wohnung Nr.: 35',
    'Kabelanschluss: 35 Tage nach Einzug',
    'Gartenanteil: 35 m²',
])
def test_what_does_not_make_up_the_rent_is_not_taken_for_a_part_of_it(stock, lines):
    text = RENT.replace(NAMELESS + '\nGesamtmiete: 670 €', 'Gesamtmiete: 670 €\n' + lines)
    found = read(stock, text)
    assert amounts(found) == (54000, 9500, None, None)
    assert found.sums_ok is False
    assert any('(670,00 €)' in note and 'Es fehlen 35,00 €.' in note for note in found.notes)


def test_an_amount_that_is_counted_already_is_not_counted_again(stock):
    text = RENT.replace(NAMELESS, 'Stellplatz 35 €\nZahlbar jeden Monat: 35 €').replace('670 €', '715 €')
    found = read(stock, text)
    assert found.get('other') == 3500 and found.sums_ok is False
    assert any('Es fehlen 45,00 €.' in note for note in found.notes)


def test_too_much_is_named_too(stock):
    found = read(stock, RENT.replace(NAMELESS, 'Stellplatz 35 €').replace('670 €', '650 €'))
    assert found.sums_ok is False
    assert any('20,00 € sind zu viel' in note for note in found.notes)


def test_a_further_amount_is_named_where_the_contract_states_no_whole_rent(stock):
    """Nothing tells whether it belongs to the rent, so it is not filled in - and not passed over either."""
    text = RENT.replace('Gesamtmiete: 670 €\n', '')
    found = read(stock, text.replace(NAMELESS, 'Sonstige Kosten 35 €'))
    assert amounts(found) == (54000, 9500, None, None) and found.sums_ok is None
    assert any('„Sonstige Kosten 35 €“' in note for note in found.notes)
    found = read(stock, text.replace(NAMELESS, 'Nebenkosten für den Anschluss: 35 €'))
    assert amounts(found) == (54000, 9500, None, None)
    assert any('„Nebenkosten für den Anschluss: 35 €“' in note for note in found.notes)
    found = read(stock, RENT.replace(NAMELESS, 'Sonstige Kosten 40 €'))
    assert any('Es fehlen 35,00 €.' in note for note in found.notes) and any('„Sonstige Kosten 40 €“' in note for note in found.notes)
    for harmless in ('Kleinreparaturen trägt der Mieter bis 100,00 EUR.', 'Für jede Mahnung zahlt der Mieter 35 €',
                     'Die Betriebskosten von 95 € sind mit der Miete zu zahlen.', 'Die Nebenkosten betrugen zuletzt 1.140,00 EUR.'):
        assert read(stock, text.replace(NAMELESS, harmless)).notes == [], harmless


def test_the_same_extra_in_two_places_counts_once(stock):
    text = RENT.replace(NAMELESS, 'Stellplatz Nr. 4: 35 €\nEinbauküche 25 €') + 'Der Stellplatz kostet 35 €.\n'
    found = read(stock, text.replace('670 €', '695 €'))
    assert found.get('other') == 6000 and found.sums_ok is True
    found = read(stock, text.replace('küche 25 €', 'küche 25 €, Garage 30 €').replace('670 €', '725 €'))
    assert found.get('other') == 9000 and found.sums_ok is True                             # two extras in one line are two


def test_a_rent_per_month_is_a_rent(stock):
    """ "pro Monat" and "je Monat" were taken for "je m²", and the amount was left out."""
    found = read(stock, PARTIES + 'Grundmiete pro Monat 540,00 EUR\nBetriebskosten je Monat: 95 €\nMiete je m²: 9,50 €\n')
    assert amounts(found) == (54000, 9500, None, None) and found.notes == []


@pytest.mark.parametrize('line, name, cents', [
    ('Die Kaution beträgt insgesamt 1.080,00 EUR.', 'deposit', 108000),
    ('Kaltmiete insgesamt 540,00 EUR', 'cold_rent', 54000),
    ('Nebenkosten insgesamt 130,00 EUR', 'operating_advance', 13000),
    ('Betriebskosten und Heizkosten insgesamt 130,00 EUR', 'operating_advance', 13000),
    ('Garage gesamt 35,00 EUR', 'other', 3500),
])
def test_the_sum_of_something_else_is_not_the_whole_rent(stock, line, name, cents):
    found = read(stock, PARTIES + line + '\n')
    assert found.get(name) == cents
    assert found.total_cents is None and found.sums_ok is None


@pytest.mark.parametrize('line', [
    'Die Miete beträgt insgesamt 670,00 EUR.', 'Miete, Nebenkosten und Stellplatz insgesamt 670,00 EUR', 'Insgesamt 670,00 EUR',
    'Die Gesamtmiete inklusive Nebenkosten beträgt 670,00 EUR.'])
def test_the_whole_rent_in_other_words(stock, line):
    found = read(stock, PARTIES + line + '\n')
    assert found.total_cents == 67000 and amounts(found) == (None, None, None, None)


def test_the_sum_of_deposit_and_rent_is_neither(stock):
    found = read(stock, PARTIES + 'Vor dem Einzug sind Kaution und Miete, insgesamt 1.750,00 EUR, zu zahlen.\n')
    assert found.total_cents is None and found.get('deposit') is None and amounts(found) == (None, None, None, None)


def test_a_sum_on_the_way_is_not_the_whole_rent(stock):
    text = PARTIES + ('Betriebskosten 95,00 EUR\nHeizkosten 60,00 EUR\nVorauszahlungen insgesamt 155,00 EUR\nGrundmiete 540,00 EUR\n'
                      'Gesamtmiete 695,00 EUR\n')
    found = read(stock, text)
    assert found.total_cents == 69500 and found.sums_ok is True


@pytest.mark.parametrize('line, expected', [
    ('Grundmiete einschließlich Stellplatz 540,00 EUR', (54000, None, None, None)),
    ('Die Miete einschließlich Stellplatz beträgt 540,00 EUR.', (54000, None, None, None)),
    ('Grundmiete inkl. Garage und Einbauküche: 540 €', (54000, None, None, None)),
    ('Betriebskostenvorauszahlung einschließlich Heizkosten 240,00 EUR', (None, 24000, None, None)),
    ('Die Miete beträgt einschließlich Nebenkosten 950,00 EUR.', (None, None, None, None)),
    ('Grundmiete einschließlich Betriebskosten 950,00 EUR', (None, None, None, None)),
])
def test_what_an_amount_includes_does_not_name_it(stock, line, expected):
    found = read(stock, PARTIES + line + '\n')
    assert amounts(found) == expected
    if expected == (None, None, None, None):
        assert any('einschließlich' in note for note in found.notes)


# ── where the tenants stand ──────────────────────────────────────────────────

NEW_TENANT = 'Carla Neumann, Lindenweg 3, 54323 Altbach'


@pytest.mark.parametrize('head', [
    'Vermieter bzw. Mieter füllen die grauen Felder aus.\n1. Vermieter: Jana Sommer, Am Hang 4\n2. Mieter: {}',
    'Vertrag zwischen Vermieter und Mieter\nVermieter: Jana Sommer\nMieter: {}',
    'Vermieter/Mieter\nVermieter: Jana Sommer\nMieter:\n{}',
    'zwischen\nVermieter\nJana Sommer, Am Hang 4, 54321 Beispielstadt\nund\nMieter\n{}',
    'Vermieter\nKarl Huber, Am Hang 4, 54321 Beispielstadt\nMieter\n{}',
    'zwischen dem Vermieter Karl Huber und der Mieterin {}',
    'zwischen\nKarl Huber, Am Hang 4, 54321 Beispielstadt\n(Vermieter)\nund\n{}\n(Mieter)',
    'Karl Huber, Am Hang 4, 54321 Beispielstadt\n(Vermieter)\n{}\n(Mieter)',
])
def test_the_tenants_are_found_wherever_the_contract_names_them(stock, head):
    """The first "Mieter" of a contract may be part of a heading, and the words for the parties may stand above the
    names or behind them. The landlord is never taken for the tenant."""
    _, ids = stock
    end = '\nwird folgender Mietvertrag geschlossen.\n§ 1 Mietsache\n'
    found = read(stock, 'Mietvertrag\n' + head.format(NEW_TENANT) + end)
    assert [(p['FirstName'], p['LastName']) for p in found.people] == [('Carla', 'Neumann')]
    assert any(note.startswith(lease.NAMED) and 'Carla Neumann' in note for note in found.notes)
    assert read(stock, 'Mietvertrag\n' + head.format('Ida Brandt, Lindenweg 3') + end).get('tenants') == [ids['brandt']]


def test_a_tenant_whose_address_stands_below_the_name(stock):
    found = read(stock, 'Mietvertrag\nVermieter:\nJana Sommer\nAm Hang 4\nMieter:\nCarla Neumann\nLindenweg 3\n54323 Altbach\n§ 1 Mietsache\n')
    assert [(p['FirstName'], p['LastName']) for p in found.people] == [('Carla', 'Neumann')]
    found = read(stock, 'Mietvertrag\nVermieter: Jana Sommer\nMieter:\nName: Carla Neumann\nAnschrift: Lindenweg 3\n§ 1 Mietsache\n')
    assert [(p['FirstName'], p['LastName']) for p in found.people] == [('Carla', 'Neumann')]


@pytest.mark.parametrize('head', [
    'Vermieter bzw. Mieter\n§ 1 Der Vermieter übergibt die Schlüssel, der Mieter prüft sie.',
    'Vermieter und Mieter vereinbaren:\nDer Vermieter Jana Sommer übergibt dem Mieter die Wohnung.',
    'Hinweise für Mieter und Vermieter\nMieter und Vermieter erhalten je eine Ausfertigung.',
])
def test_a_contract_that_names_no_tenant_says_so(stock, head):
    found = read(stock, f'Mietvertrag\n{head}\n')
    assert found.get('tenants') is None and found.people == []
    assert any('Wer mietet' in note for note in found.notes)


# ── who the tenants are, for those who are no contact yet ────────────────────

@pytest.mark.parametrize('named, people', [
    ('Frau Lena Vogt und Herr Max Reiter, Lindenweg 3, 54323 Altbach', [('Frau', 'Lena', 'Vogt'), ('Herr', 'Max', 'Reiter')]),
    ('Herrn Max Reiter, geb. 01.02.1990, und Lena Vogt, geboren am 03.04.1991, beide wohnhaft Lindenweg 3',
     [('Herr', 'Max', 'Reiter'), ('', 'Lena', 'Vogt')]),
    ('den Eheleuten Anke und Paul Riedel', [('', 'Anke', 'Riedel'), ('', 'Paul', 'Riedel')]),
    ('Svenja Albrecht & Jörg Albrecht', [('', 'Svenja', 'Albrecht'), ('', 'Jörg', 'Albrecht')]),
    ('Frau Dr. Cäcilie van der Berg-Müller', [('Frau', 'Dr. Cäcilie', 'van der Berg-Müller')]),
    ('Anna Maria Vogel', [('', 'Anna Maria', 'Vogel')]),
    ('LENA VOGT', [('', 'Lena', 'Vogt')]),
    ('Familie Yılmaz, Neuer Weg 2', [('Familie', '', 'Yılmaz')]),
    ('Müller & Söhne GmbH, vertreten durch Karl Müller, Marktplatz 3', [('Firma', '', 'Müller & Söhne GmbH')]),
    ('Blumen Winter e.K.', [('Firma', '', 'Blumen Winter e.K.')]),
    ('1. Max Reiter, geb. 01.02.1990 2. Lena Vogt', [('', 'Max', 'Reiter'), ('', 'Lena', 'Vogt')]),
])
def test_the_names_of_the_tenants_are_taken_apart(named, people):
    assert [(p['Salutation'], p['FirstName'], p['LastName']) for p in lease.people_in(named)] == people


@pytest.mark.parametrize('named', [
    '', 'Lindenweg 3, 54323 Altbach', 'Lena Vogt Neuer Weg 2 54323 Altbach', '~~ ,.- 79o,oo', 'siehe Anlage', 'der Unterzeichner',
    'Mustermann, Max', 'Vogt', 'Am Mühlrad', 'die unterzeichnenden Personen dieses Vertrags sowie deren Kinder'])
def test_what_is_no_clear_name_is_left_to_the_user(named):
    assert lease.people_in(named) == []


def test_the_reading_names_everybody_the_contract_names(stock):
    found = read(stock, TABLE.replace('Frau Ida Brandt, geb.', 'Frau Ida Brandt und Herrn Carl Neumann, geb.'))
    assert [(p['FirstName'], p['LastName']) for p in found.people] == [('Ida', 'Brandt'), ('Carl', 'Neumann')]


@pytest.mark.parametrize('end, day', [
    ('Beispielstadt, den 12.12.2023\n(Vermieter)  (Mieter)', '2023-12-12'),
    ('Ort, Datum: Beispielstadt, 12.12.2023', '2023-12-12'),
    ('Beispielstadt, 12.12.2023        Altbach, 14.12.2023', '2023-12-12'),
    ('Übergabe der Wohnung am 28.12.2023.', None),
    ('Ida Brandt, 03.04.1988', None),
    ('', None)])
def test_the_day_a_contract_was_signed(end, day):
    assert lease.signing_day(TABLE + end)[0] == day
