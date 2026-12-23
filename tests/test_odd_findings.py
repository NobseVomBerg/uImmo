# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""What playing the unusual cases found (``uimmo.demo.oddities``), each close to where it was wrong."""
import contextlib
import re
from urllib.parse import urlencode

import pytest

from tests.web_client import clean_state, flash, reader, rows, site, value, writer  # noqa: F401
from uimmo import banking, contacts, files, leases, meters, properties, receipts, suggest
from uimmo.db import open_client
from uimmo.demo.browser import FormError, Page
from uimmo.receipts import isolated
from uimmo.util import keyword_count, make_iban, matching, natural

OWN, FIRST, SECOND, UNKNOWN = (make_iban('DE', f'66666666{number:010d}') for number in (1, 2, 3, 4))


# ── who pays, and for what ───────────────────────────────────────────────────

@pytest.fixture
def house(db):
    """Jan Müller rents flat A for 650, Jana Müller flat B for 700; both have a deposit of 1.500 agreed."""
    ids = {'top': properties.save(db, None, {
        'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Hof', 'LandArea': 400.0, 'LivingArea': 200.0,
        'IsActive': 1})}
    for letter, first, rent in (('A', 'Jan', 65000), ('B', 'Jana', 70000)):
        ids[letter] = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': ids['top'],
                                                 'Abbreviation': f'Hof-{letter}', 'LivingArea': 100.0, 'IsActive': 1})
        ids[first] = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': first, 'LastName': 'Müller'})
        ids[f'lease{letter}'] = leases.save(db, None, {'PropertyID': ids[letter], 'StartDate': '2024-01-01',
                                                       'DepositCents': 150000}, [ids[first]])
        leases.save_term(db, ids[f'lease{letter}'], None, {'ValidFrom': '2024-01-01', 'ColdRentCents': rent - 15000,
                                                           'OperatingAdvanceCents': 15000, 'Persons': 1})
    ids['account'] = banking.save_account(db, None, {'Name': 'Mieten', 'AccountType': 'Rent', 'IBAN': OWN})
    return db, ids


def offered(house_, cents: int, name: str, purpose: str, iban: str = UNKNOWN, day: str = '2025-03-03') -> list:
    db, ids = house_
    banking.import_rows(db, ids['account'], [{
        'BookingDate': day, 'ValueDate': day, 'AmountCents': cents, 'CounterpartyName': name, 'CounterpartyIBAN': iban,
        'Purpose': purpose, 'EndToEndID': '', 'MandateRef': '', 'CreditorID': '', 'BankRef': f'{day}{cents}{purpose}{name}'}])
    return suggest.suggest(db, dict(db.one('SELECT * FROM BankTransactions ORDER BY ID DESC LIMIT 1')))


@pytest.mark.parametrize('payer, cents, lease, safe', [
    ('Jan Müller', 65000, 'leaseA', True), ('Jana Mueller', 70000, 'leaseB', True), ('MUELLER, JANA', 70000, 'leaseB', True),
    ('Jana Müller', 65000, 'leaseB', False),        # her rent is 700; 650 is the rent of Jan
    ('J. Müller', 65000, 'leaseA', False),          # Jan or Jana: the amount alone does not decide who it was
    ('Familie Müller', 70000, 'leaseB', False),
])
def test_two_tenants_of_one_name_are_told_apart_or_left_to_the_user(house, payer, cents, lease, safe):
    best = offered(house, cents, payer, 'Miete Maerz')[0]
    assert (best.lines[0]['LeaseID'], best.safe) == (house[1][lease], safe), best.title


def test_a_known_account_decides_between_namesakes(house):
    db, ids = house
    contacts.add_iban(db, ids['Jana'], SECOND)
    best = offered(house, 65000, 'J. Müller', 'Miete Maerz', SECOND)[0]
    assert best.lines[0]['LeaseID'] == ids['leaseB'] and not best.safe
    assert offered(house, 70000, 'J. Müller', 'Miete April', SECOND, '2025-04-02')[0].safe


@pytest.mark.parametrize('purpose, codes', [
    ('Mietkaution Mueller', ['KAUTION']), ('Kaution Mietende Hof-A', ['KAUTION']), ('Kaution Mieter Jan Mueller', ['KAUTION']),
    ('Miete und Kaution 1. Rate', ['MIETE', 'KAUTION']), ('Kaution Rest + Miete 03/2025', ['MIETE', 'KAUTION'])])
def test_a_purpose_with_deposit_and_rent_is_not_all_deposit(house, cost, purpose, codes):
    """ "Miete und Kaution" was booked as deposit, all of it and marked safe."""
    best = offered(house, 115000, 'Jan Müller', purpose)[0]
    names = {cost(code): code for code in ('MIETE', 'KAUTION')}
    assert [names.get(line['CostTypeID']) for line in best.lines] == codes, best.title
    if len(codes) == 2:
        assert [line['AmountCents'] for line in best.lines] == [65000, 50000] and not best.safe


def test_a_deposit_paid_back_less_a_rent_is_looked_at(house, cost):
    best = offered(house, -85000, 'Jan Müller', 'Rueckzahlung Kaution abzgl. Miete August', day='2025-09-05')[0]
    assert best.lines[0]['CostTypeID'] == cost('KAUTION') and not best.safe


@pytest.mark.parametrize('purpose', ['Ruecklastschrift Miete 03/2025', 'SEPA Lastschriftrückgabe Miete März 2025 mangels Deckung',
                                     'Rückgabe Lastschrift 03/2025', 'RETOURE SEPA-LASTSCHRIFT MIETE 03/2025'])
def test_a_debit_that_comes_back_takes_the_rent_of_its_month_back(house, cost, purpose):
    best = offered(house, -65000, 'Jan Müller', purpose, day='2025-03-10')[0]
    assert (best.lines[0]['CostTypeID'], best.lines[0]['AmountCents'], best.lines[0]['PeriodFrom']) \
        == (cost('MIETE'), -65000, '2025-03-01'), best.title


def test_money_to_a_tenant_without_a_word_is_no_returned_debit(house, cost):
    best = offered(house, -65000, 'Jan Müller', 'Ueberweisung')[0]
    assert best.lines[0]['CostTypeID'] == cost('BK_ABRECHNUNG') and not best.safe


def test_flat_and_garage_need_the_same_tenant(house):
    """650 and 700 add up to 1.350, but they are two people who share a name."""
    found = offered(house, 135000, 'Familie Müller', 'Miete')
    assert all(len({line['LeaseID'] for line in s.lines}) == 1 for s in found)


def test_two_garages_of_one_rent_leave_the_choice_to_the_user(house):
    db, ids = house
    contacts.add_iban(db, ids['Jan'], FIRST)
    for number in (1, 2):
        garage = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Garage', 'ParentID': ids['top'],
                                            'Abbreviation': f'Hof-G{number}', 'IsActive': 1})
        lease = leases.save(db, None, {'PropertyID': garage, 'StartDate': '2024-01-01'}, [ids['Jan']])
        leases.save_term(db, lease, None, {'ValidFrom': '2024-01-01', 'OtherCents': 5000, 'Persons': 0})
    one = offered(house, 70000, 'Jan Müller', 'Miete mit Garage', FIRST)
    assert len(one[0].lines) == 2 and not one[0].safe and len(one[1].lines) == 2
    both = offered(house, 75000, 'Jan Müller', 'Miete mit beiden Garagen', FIRST, '2025-04-02')
    assert len(both[0].lines) == 3 and both[0].safe


@pytest.mark.parametrize('cents, purpose, code', [
    (12000, 'Gutschrift Allgemeinstrom 2025', 'ALLGEMEINSTROM'), (4500, 'Erstattung Grundsteuer', 'GRUNDSTEUER'),
    (3000, 'Guthaben Wasser 2025', 'WASSER')])
def test_a_supplier_who_pays_back_lowers_the_cost(house, cost, cents, purpose, code):
    best = offered(house, cents, 'Stadtwerke Beispielstadt', purpose)[0]
    assert best.lines[0]['CostTypeID'] == cost(code) and best.lines[0]['AmountCents'] == cents and not best.safe


@pytest.mark.parametrize('text, count', [
    ('Jan Müller', 0), ('Müllers Mühle', 0), ('Müllabfuhr Müller', 1), ('Restmüll, Biomüll', 2), ('Mü llabfuhr', 1), ('', 0),
    ('MÜLLERIN', 0), ('Müller-Müll GmbH', 1)])
def test_a_surname_is_no_keyword(text, count):
    assert keyword_count('muell', text) == count


def test_mr_mueller_is_no_refuse_collection(house, cost):
    """ "Müll" is in "Müller": tenants and craftsmen of that name were offered as refuse collection."""
    from uimmo.receipts import rules
    db, _ = house
    for cents, name, purpose in ((65000, 'Jan Müller', 'Hallo'), (-20000, 'Dachdeckerei Müller', 'Rechnung 12 Müller')):
        found = offered(house, cents, name, purpose)
        assert all(s.lines[0]['CostTypeID'] != cost('MUELL') for s in found), name
    assert offered(house, -9000, 'Entsorgung Nord', 'Müllabfuhr 2025')[0].lines[0]['CostTypeID'] == cost('MUELL')
    reading = rules.read_text('Dachdeckerei Müller GmbH\nRechnung Nr. 2025-12\nReparatur Dach\nRechnungsbetrag 200,00 EUR\n',
                              rules.ReadContext(db))
    assert reading.get('cost_type_id') == cost('INSTANDHALTUNG')


def test_income_without_such_a_word_is_no_expense(house, cost):
    found = offered(house, 12000, 'Otto Fremd', 'Strom')
    assert all(s.lines[0]['CostTypeID'] != cost('ALLGEMEINSTROM') for s in found)


# ── what is due and what was paid ────────────────────────────────────────────

def test_a_part_of_a_month_is_the_part_of_the_whole_rent(house):
    """350 and 70 for 15 of 31 days are 203,23 together; rounded one by one they gave 203,22."""
    db, ids = house
    lease = leases.save(db, None, {'PropertyID': properties.save(db, None, {
        'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': ids['top'], 'Abbreviation': 'Hof-C', 'IsActive': 1}),
        'StartDate': '2025-01-01', 'EndDate': '2025-05-15'}, [ids['Jan']])
    leases.save_term(db, lease, None, {'ValidFrom': '2025-01-01', 'ColdRentCents': 35000, 'OperatingAdvanceCents': 7000, 'Persons': 1})
    due = leases.due_in_month(db, leases.get(db, lease), '2025-05-01')
    assert sum(due.values()) == 20323 and set(due) == {'KALTMIETE', 'BK_VORAUSZAHLUNG'}
    assert leases.due_in_month(db, leases.get(db, lease), '2025-04-01') == {'BK_VORAUSZAHLUNG': 7000, 'KALTMIETE': 35000}


def book(house_, cost, cents: int, first: str, last, day: str = '2025-02-03', lease: str = 'leaseA') -> None:
    db, ids = house_
    banking.save_manual_booking(db, None, {'BookingDate': day, 'AmountCents': cents, 'CostTypeID': cost('MIETE'),
                                           'LeaseID': ids[lease], 'PeriodFrom': first, 'PeriodTo': last})


def paid(house_, year: int, lease: str = 'leaseA') -> dict:
    db, ids = house_
    return {row['Month'][:7]: row['PaidCents'] for row in leases.account(db, leases.get(db, ids[lease]), year) if row['PaidCents']}


def test_a_payment_for_several_months_counts_for_each(house, cost):
    book(house, cost, 195000, '2025-02-01', '2025-04-30')
    assert paid(house, 2025) == {'2025-02': 65000, '2025-03': 65000, '2025-04': 65000}
    db, ids = house
    assert leases.paid_advances(db, leases.get(db, ids['leaseA']), '2025-01-01', '2025-12-31') == 3 * 15000


def test_a_payment_across_the_turn_of_the_year_is_in_both_years(house, cost):
    book(house, cost, 260000, '2024-11-01', '2025-02-28', '2024-11-04')
    assert paid(house, 2024) == {'2024-11': 65000, '2024-12': 65000}
    assert paid(house, 2025) == {'2025-01': 65000, '2025-02': 65000}
    db, ids = house
    assert leases.paid_advances(db, leases.get(db, ids['leaseA']), '2025-01-01', '2025-12-31') == 2 * 15000


def test_it_is_spread_by_what_is_due_and_every_cent_stays(house, cost):
    db, ids = house
    leases.save_term(db, ids['leaseA'], None, {'ValidFrom': '2025-03-01', 'ColdRentCents': 80000, 'OperatingAdvanceCents': 15000,
                                               'Persons': 1})
    book(house, cost, 160001, '2025-02-01', '2025-03-31')
    assert paid(house, 2025) == {'2025-02': 65000, '2025-03': 95001}
    book(house, cost, -100, '2025-05-01', '2025-07-31')
    assert sum(paid(house, 2025).values()) == 159901


def test_a_period_within_one_month_and_one_without_an_end_stay_in_their_month(house, cost):
    book(house, cost, 65000, '2025-06-10', '2025-06-20')
    book(house, cost, 65000, '2025-07-01', None)
    book(house, cost, 65000, None, None, '2025-08-05')
    assert paid(house, 2025) == {'2025-06': 65000, '2025-07': 65000, '2025-08': 65000}


# ── meters ───────────────────────────────────────────────────────────────────

def meter(house_, number: str, *readings, unit: str = 'A') -> None:
    db, ids = house_
    new = meters.save(db, None, {'PropertyID': ids[unit], 'MeterType': 'water', 'Number': number, 'IsActive': 1})
    for day, value_ in readings:
        meters.add_reading(db, new, day, value_)


def used(house_, first: str, last: str, unit: str = 'A') -> tuple:
    return meters.consumption(house_[0], house_[1][unit], 'water', first, last)


def test_an_exchanged_meter_and_the_new_one_count_for_their_time(house):
    meter(house, 'ALT', ('2024-12-31', 800), ('2025-06-17', 830))
    meter(house, 'NEU', ('2025-06-18', 2), ('2025-12-31', 32))
    assert used(house, '2025-01-01', '2025-12-31') == (60, ['Zählerwechsel am 17.06.2025: ALT → NEU. Beide zählen für ihre Zeit.'])
    total, notes = used(house, '2025-07-01', '2025-12-31')                       # a tenant who came after it
    assert 27 < total < 30 and notes == []
    assert used(house, '2025-01-01', '2025-03-31')[1] == []                      # and one who left before
    assert 'ALT: Für den Zeitraum 01.01.2024 bis 30.06.2024 fehlen Zählerstände.' in used(house, '2024-01-01', '2024-06-30')[1]


def test_two_meters_side_by_side_are_no_exchange(house):
    meter(house, 'KÜCHE', ('2024-12-31', 10), ('2025-12-31', 30))
    meter(house, 'BAD', ('2024-12-31', 100), ('2025-12-31', 150))
    assert used(house, '2025-01-01', '2025-12-31') == (70, [])


def test_a_forgotten_reading_is_still_told_and_not_taken_for_an_exchange(house):
    meter(house, 'KÜCHE', ('2024-12-31', 10))
    meter(house, 'BAD', ('2024-12-31', 100), ('2025-12-31', 150))
    total, notes = used(house, '2025-01-01', '2025-12-31')
    assert total == 50 and len(notes) == 1 and 'KÜCHE' in notes[0] and 'fehlen Zählerstände' in notes[0]


def test_the_last_reading_is_shown_with_its_unit_and_a_german_date(writer, site):
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        top = properties.save(db_, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Hof', 'LandArea': 1.0,
                                          'LivingArea': 1.0, 'IsActive': 1})
        new = meters.save(db_, None, {'PropertyID': top, 'MeterType': 'water', 'Number': 'KW', 'IsActive': 1})
        meters.add_reading(db_, new, '2025-12-31', 1234.5)
    page = writer.get('/masterdata/meters').text
    assert '1234,5 m³ (31.12.2025)' in page and '2025-12-31' not in page


# ── searching and sorting ────────────────────────────────────────────────────

NAMES = ['Müller, Jan', 'Mueller, Jana', "D'Árcy-Łukasz, Zoë", 'Zimmer 1', 'Zimmer 10', '100 % Bio_Laden', 'Ørsted, Tom']


@pytest.mark.parametrize('typed, found', [
    ('müller', [0, 1]), ('Jan Müller', [0, 1]), ('Jana Müller', [1]), ('Müller, Jan', [0, 1]), ('zoe', [2]), ('lukasz zoe', [2]),
    ('Zimmer 1', [3, 4]), ('zimmer 10', [4]), ('%', [5]), ('_', [5]), ('orsted', [6]), ('gibt es nicht', []), ('Tom Zoe', [])])
def test_what_a_search_box_finds(typed, found):
    assert matching(list(range(len(NAMES))), typed, lambda i: NAMES[i]) == found


def test_the_text_of_papers_is_searched_for_signs_as_they_are(writer, site):
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        for name, text in (('eins', 'Skonto 2 % bei Zahlung'), ('zwei', 'MÜLLABFUHR 2025')):
            document, _ = files.store(db_, 'Documents', f'{name}.pdf', f'%PDF-1.4 {name}'.encode(), values={'Description': name})
            db_.execute('INSERT INTO DocumentTexts (DocumentID, Text) VALUES (?, ?)', (document, text))

    def found(words):
        page = writer.get('/documents?' + urlencode({'year': 'all', 'search': words})).text
        return [name for name in ('eins', 'zwei') if f'>{name}<' in page]
    assert found('%') == ['eins'] and found('_') == [] and found('Skonto 2 %') == ['eins']
    assert found('müllabfuhr') == ['zwei'] and found('Müllabfuhr') == ['zwei'] and found('zwei') == ['zwei']


def test_numbers_in_texts_are_sorted_by_their_size():
    assert sorted(['WE10', 'we2', 'Äpfel', 'WE1', 'Apfel'], key=natural) == ['Äpfel', 'Apfel', 'WE1', 'we2', 'WE10']


# ── the booking editor ───────────────────────────────────────────────────────

def _movement(client_id, cents: int = -10000, purpose: str = 'Rechnung') -> tuple:
    with contextlib.closing(open_client(client_id, 'test')) as db_:
        account = db_.val('SELECT ID FROM BankAccounts') or banking.save_account(
            db_, None, {'Name': 'Konto', 'AccountType': 'Giro', 'IBAN': OWN})
        banking.import_rows(db_, account, [{
            'BookingDate': '2025-03-03', 'ValueDate': '2025-03-03', 'AmountCents': cents, 'CounterpartyName': 'Irgendwer',
            'CounterpartyIBAN': '', 'Purpose': purpose, 'EndToEndID': '', 'MandateRef': '', 'CreditorID': '', 'BankRef': purpose}])
        cost_type = db_.val("SELECT ID FROM CostTypes WHERE Code = 'INSTANDHALTUNG'")
        return db_.val('SELECT MAX(ID) FROM BankTransactions'), cost_type


def test_the_button_for_another_line_is_where_the_script_looks_for_it(writer, site):
    """It stood outside the editor: a click did nothing, and a booking could never be split in a browser."""
    tx, _ = _movement(site.a)
    page = writer.get(f'/transactions?id={tx}&year=2025').text
    editor = re.search(r'<form[^>]*data-split-editor[^>]*>(.*?)</form>', page, re.S)
    assert editor and re.search(r'data-total="-10000"', editor.group(0))
    for part in ('data-add-line', 'data-rest', 'data-remove-line', '<tbody>', 'name="amount"'):
        assert part in editor.group(1), part


def test_the_browser_of_the_runs_cannot_press_a_button_that_does_nothing():
    """The runs added the line by themselves and never noticed. Now they need the button to work."""
    class Answer:
        status, body = 200, b''

        def __init__(self, text):
            self.text = text

        def header(self, name, default=''):
            return 'text/html' if name == 'Content-Type' else default
    line = '<input name="amount" value="1">'
    outside = Page(Answer(f'<form action="/b"><div data-split-editor>{line}</div><button data-add-line>+</button></form>')).forms[0]
    inside = Page(Answer(f'<form action="/b" data-split-editor>{line}<button data-add-line>+</button></form>')).forms[0]
    with pytest.raises(FormError, match='Zeile hinzufügen'):
        outside.repeat_last(['amount'])
    inside.repeat_last(['amount'])
    assert len(inside.named('amount')) == 2


def test_a_refused_booking_comes_back_with_what_was_typed(writer, site):
    tx, cost_type = _movement(site.a)
    empty = {name: ['', ''] for name in ('property', 'lease', 'contact', 'period_from', 'period_to')}
    form = {'id': tx, 'back': f'/transactions?id={tx}&year=2025&search=Rechnung', 'amount': ['-60,00', '-50'], **empty,
            'cost_type': [str(cost_type), ''], 'text': ['Dach & Fach', 'Rinne "Nord"'], 'labor': ['12,5', '']}
    for change, message in (({}, 'Zeile 2: Bitte eine Kostenart wählen.'), ({'amount': ['-60', 'viel']}, 'Zeile 2: Der Betrag ist nicht lesbar.'),
                            ({'cost_type': [str(cost_type)] * 2}, 'Die Zeilen ergeben -110,00 €')):
        response = writer.post('/transactions/book', {**form, **change})
        assert response.status == 400 and message in flash(response)[0], change
        typed = {**form, **change}
        shown = Page(response).forms
        editor = next(f for f in shown if f.action == '/transactions/book' and not f.card)
        for name in ('amount', 'cost_type', 'text', 'labor'):
            assert [field.sent() for field in editor.named(name)] == typed[name], name
        assert 'name="search" value="Rechnung"' in response.text                 # still in the list the user came from
    assert value(site.a, 'SELECT COUNT(*) FROM Bookings') == 0
    assert writer.post('/transactions/book', {**form, 'amount': ['-60', '-40'], 'cost_type': [str(cost_type)] * 2}).status == 303
    assert rows(site.a, 'SELECT AmountCents, Text FROM Bookings ORDER BY ID') == [(-6000, 'Dach & Fach'), (-4000, 'Rinne "Nord"')]


def test_a_mutilated_booking_form_is_refused_as_before(writer, site):
    tx, cost_type = _movement(site.a)
    response = writer.post('/transactions/book', {'id': tx, 'amount': ['-100'], 'cost_type': []})
    assert response.status == 303 and value(site.a, 'SELECT COUNT(*) FROM Bookings') == 0
    assert writer.post('/transactions/book', {'id': '999'}).status in (303, 404)


def test_the_journal_says_that_it_shows_one_lease_only(writer, site):
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        top = properties.save(db_, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Hof', 'LandArea': 1.0,
                                          'LivingArea': 1.0, 'IsActive': 1})
        tenant = contacts.save(db_, None, {'ContactType': 'Person', 'LastName': 'Brandt'})
        lease = leases.save(db_, None, {'PropertyID': top, 'StartDate': '2024-01-01'}, [tenant])
    page = writer.get(f'/transactions/journal?lease={lease}&year=all').text
    assert 'Nur Buchungen zum Mietvertrag' in page and 'Hof – Brandt' in page
    assert 'href="/transactions/journal?year=all">Alle Buchungen zeigen' in page
    assert 'Nur Buchungen zum Mietvertrag' not in writer.get('/transactions/journal?lease=999').text


def test_the_filters_of_a_page_can_be_reached_in_a_narrow_window():
    """Found in the browser at 1024 pixels: the row of filters was cut off, the search box of the
    movements and the switch of the journal lay outside and could not be reached."""
    from pathlib import Path
    css = Path('uimmo/web/static/immo.css').read_text(encoding='utf-8')
    assert re.search(r'^\.menu2\s*\{[^}]*overflow-x:\s*auto', css, re.M)
    assert re.search(r'^\.menu2 > \*\s*\{[^}]*flex:\s*none', css, re.M)


# ── owners to choose from ────────────────────────────────────────────────────

def test_only_contacts_marked_as_owners_can_be_chosen_as_owner(writer, site):
    """Asked for by the user: the select box held every tenant and supplier as well."""
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        top = properties.save(db_, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Hof', 'LandArea': 1.0,
                                          'LivingArea': 1.0, 'IsActive': 1})
        tenant = contacts.save(db_, None, {'ContactType': 'Person', 'LastName': 'Mieterin', 'IsTenant': 1})
    page = writer.get(f'/properties?id={top}').text
    assert 'Noch kein Kontakt ist als Eigentümer markiert' in page and 'action="/properties/ownership/add"' not in page
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        owner = contacts.save(db_, None, {'ContactType': 'Person', 'LastName': 'Eignerin', 'IsOwner': 1})
    form = Page(writer.get(f'/properties?id={top}')).form('/properties/ownership/add')
    assert [label for _, label, _ in form.named('contact')[0].options] == ['Eignerin']
    writer.post('/properties/ownership/add', {'property': top, 'contact': tenant, 'share': '1/1'})
    assert 'nicht als Eigentümer markiert' in flash(writer.get(f'/properties?id={top}'))[0]
    assert value(site.a, 'SELECT COUNT(*) FROM Ownerships') == 0
    assert writer.post('/properties/ownership/add', {'property': top, 'contact': owner, 'share': '1/1'}).status == 303
    assert value(site.a, 'SELECT COUNT(*) FROM Ownerships') == 1


def test_a_condominium_shows_the_owners_of_its_flats_and_takes_none_itself(writer, reader, site):
    """Asked for by the user: ownership hangs on the flats; the building only shows it."""
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        top = properties.save(db_, None, {'OwnershipType': 'Condominium', 'ObjectType': 'Building', 'Abbreviation': 'Weg', 'LandArea': 1.0,
                                          'LivingArea': 1.0, 'ShareTotal': 1000, 'IsActive': 1})
        empty = writer.get(f'/properties?id={top}').text
        assert 'Noch keine Wohnungen angelegt.' in empty and 'action="/properties/ownership/add"' not in empty
        flats = [properties.save(db_, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': top, 'Share': 100,
                                             'Abbreviation': f'Weg-{number}', 'IsActive': 1}) for number in (1, 2, 3)]
        owner = contacts.save(db_, None, {'ContactType': 'Person', 'FirstName': 'Ada', 'LastName': 'Eignerin', 'IsOwner': 1})
        other = contacts.save(db_, None, {'ContactType': 'Company', 'Company': 'Wohnen <AG>', 'IsOwner': 1})
        properties.add_ownership(db_, flats[0], owner, 1, 2, '2015-06-01', None)
        properties.add_ownership(db_, flats[0], other, 1, 2, '2015-06-01', '2020-12-31')
        properties.add_ownership(db_, flats[1], other, 1, 1, '2010-01-01', None)
    for browser in (writer, reader):
        page = browser.get(f'/properties?id={top}').text
        box = page.split('Eigentümer der Wohnungen')[1].split('</table>')[0]
        shown = [[re.sub(r'<[^>]+>', '', c) for c in re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)]
                 for row in re.findall(r'<tr[^>]*>(.*?)</tr>', box.split('<tbody>')[1], re.S)]
        assert shown == [['Weg-1', 'Eignerin, Ada', '1/2', '01.06.2015', 'laufend', ''],
                         ['Weg-1', 'Wohnen &lt;AG&gt;', '1/2', '01.06.2015', '31.12.2020', ''],
                         ['Weg-2', 'Wohnen &lt;AG&gt;', '1/1', '01.01.2010', 'laufend', ''],
                         ['Weg-3', 'noch keiner eingetragen', '', '', '', '']]
        assert f'href="/properties?id={flats[0]}"' in box and 'ownership' not in page
    assert 'action="/properties/ownership/add"' in writer.get(f'/properties?id={flats[2]}').text       # there it is entered
    writer.post('/properties/ownership/add', {'property': top, 'contact': owner, 'share': '1/1'})
    assert 'an ihrer Wohnung' in flash(writer.get(f'/properties?id={top}'))[0]
    assert value(site.a, 'SELECT COUNT(*) FROM Ownerships') == 3


def test_an_owner_once_entered_at_the_condominium_is_shown_and_can_be_removed(writer, reader, site):
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        top = properties.save(db_, None, {'OwnershipType': 'Condominium', 'ObjectType': 'Building', 'Abbreviation': 'Weg', 'LandArea': 1.0,
                                          'LivingArea': 1.0, 'ShareTotal': 1000, 'IsActive': 1})
        owner = contacts.save(db_, None, {'ContactType': 'Person', 'LastName': 'Eignerin', 'IsOwner': 1})
        entry = properties.add_ownership(db_, top, owner, 1, 1, '2015-06-01', None)
    page = Page(writer.get(f'/properties?id={top}'))
    assert 'Am Gebäude selbst ist ein Eigentümer eingetragen' in page.text and 'am Gebäude' in page.text
    assert page.poster('✖', {'id': entry})[0] == '/properties/ownership/remove'
    assert 'ownership/remove' not in reader.get(f'/properties?id={top}').text
    writer.post('/properties/ownership/remove', {'id': entry})
    assert 'Am Gebäude selbst' not in writer.get(f'/properties?id={top}').text


def test_a_reader_sees_no_hint_about_marking_owners(reader, site):
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        top = properties.save(db_, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Hof', 'LandArea': 1.0,
                                          'LivingArea': 1.0, 'IsActive': 1})
    page = reader.get(f'/properties?id={top}').text
    assert 'als Eigentümer markiert' not in page and 'Kein Eigentümer eingetragen' in page


# ── a photo that is read ─────────────────────────────────────────────────────

@pytest.mark.parametrize('name, said, description, kind', [
    ('Quittung Baumarkt.png', 'Quittung Baumarkt 23,80 EUR', 'Quittung Baumarkt', 'receipt'),
    ('Dachrinne Hinterhaus.png', 'Rechnung ueber 180,00 EUR', 'Dachrinne Hinterhaus', 'invoice'),
    ('IMG_20250314.png', 'Quittung Baumarkt 23,80 EUR', 'Quittung', 'receipt'),       # a camera's name says nothing
    ('Dachrinne.png', 'Rechnung Nr. 4711 vom 14.03.2025 180,00 EUR', 'Rechnung 4711', 'invoice'),
])
def test_a_type_alone_does_not_replace_the_name_the_user_gave(db, monkeypatch, name, said, description, kind):
    """Where Tesseract is installed, "Quittung Baumarkt.png" became "Rechnung"."""
    monkeypatch.setattr(isolated, 'extract', lambda *_, **__: isolated.Extract(said, 1, isolated.text.NOTE_OCR, True))
    row_id, _ = files.store(db, 'Documents', name, b'\x89PNG\r\n\x1a\n' + name.encode())
    receipts.read_document(db, row_id)
    row = db.get('Documents', row_id)
    assert (row['Description'], row['DocumentTypes']) == (description, kind)


@pytest.mark.parametrize('name, description', [
    ('Angebot Mühlentor.png', 'Angebot Mühlentor'), ('Abnahmeprotokoll Mühlentor.png', 'Abnahmeprotokoll Mühlentor'),
    ('IMG_20250502.png', 'Zimmerei Balken GmbH')])                      # nothing better is known
def test_papers_of_one_sender_can_be_told_apart(db, monkeypatch, name, description):
    """An offer and a protocol are of no type the reader knows. Both were called by their sender alone."""
    contacts.save(db, None, {'ContactType': 'Company', 'Company': 'Zimmerei Balken GmbH', 'IsSupplier': 1})
    monkeypatch.setattr(isolated, 'extract', lambda *_, **__: isolated.Extract(
        'Zimmerei Balken GmbH\nTor an der Alten Mühle', 1, isolated.text.NOTE_OCR, True))
    row_id, _ = files.store(db, 'Documents', name, b'\x89PNG\r\n\x1a\n' + name.encode())
    receipts.read_document(db, row_id)
    row = db.get('Documents', row_id)
    assert (row['Description'], row['DocumentTypes'], row['CounterpartyName']) == (description, 'other', 'Zimmerei Balken GmbH')
