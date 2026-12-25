# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""A house of mixed use: one flat private, a flat and the cellar of the own firm, two flats let.

What a year cost is split by what the units are used for (:mod:`uimmo.usage`). A cost of one unit
belongs to its use, a cost of the house goes by the key of its cost type, and the parts always add
up to the cost. A vacancy belongs to its flat. The tax contained in a cost follows the cost.
"""
import contextlib
import random
import re
import sqlite3

import pytest

from tests.test_document_groups import without_uses
from tests.web_client import clean_state, flash, reader, rows, site, value, writer  # noqa: F401
from uimmo import banking, contacts, leases, money, properties, receipts, usage
from uimmo.billing import settlement
from uimmo.db import Database, open_client, schema
from uimmo.errors import ValidationError
from uimmo.receipts import rules
from uimmo.version import SCHEMA_VERSION

YEAR = ('2025-01-01', '2025-12-31')
HOUSE = {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Erle8', 'LandArea': 500.0, 'LivingArea': 320.0,
         'UsableArea': 40.0, 'Country': 'Deutschland', 'IsActive': 1}
# 100 private, 80 + 40 of the firm, 2 x 70 let: 360 square metres
UNITS = {'privat': ('Apartment', 100.0, None), 'firma': ('Commercial', 80.0, 40.0), 'we3': ('Apartment', 70.0, None),
         'we4': ('Apartment', 70.0, None)}


def cost(db, code: str) -> int:
    return db.val('SELECT ID FROM CostTypes WHERE Code = ?', (code,))


def person(db, name: str, **more) -> int:
    return contacts.save(db, None, {'ContactType': 'Person', 'LastName': name, 'Country': 'Deutschland', **more})


def let(db, place: int, who: int, start: str = '2020-01-01', end: str = None, use: str = '', persons: int = 1) -> int:
    values = {'PropertyID': place, 'StartDate': start, 'EndDate': end}
    if use:
        values.update(IsOwnUse=1, OwnUseKind=use)
    lease = leases.save(db, None, values, [who])
    leases.save_term(db, lease, None, {'ValidFrom': start, 'Persons': persons, 'ColdRentCents': 0 if use else 60000,
                                       'OperatingAdvanceCents': 0 if use else 10000})
    return lease


def fill(db) -> dict:
    ids = {'house': properties.save(db, None, dict(HOUSE))}
    for name, (kind, living, usable) in UNITS.items():
        ids[name] = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': kind, 'ParentID': ids['house'], 'IsActive': 1,
                                               'Abbreviation': f'Erle8-{name}', 'LivingArea': living, 'UsableArea': usable})
    owner = person(db, 'Eigner', IsOwner=1)
    ids['own'] = let(db, ids['privat'], owner, use='private', persons=2)
    ids['firm'] = let(db, ids['firma'], owner, use='business', persons=0)
    ids['kern'] = let(db, ids['we3'], person(db, 'Kern'))
    ids['lang'] = let(db, ids['we4'], person(db, 'Lang'), persons=2)
    return ids


@pytest.fixture
def house(db):
    return fill(db)


def book(db, code: str, cents: int, place: int, day: str = '2025-06-01', lease: int = None, vat: int = 0, first: str = None,
         last: str = None) -> int:
    return db.insert('Bookings', {'BookingDate': day, 'AmountCents': cents, 'CostTypeID': cost(db, code), 'PropertyID': place, 'LeaseID': lease,
                                  'PeriodFrom': first, 'PeriodTo': last, 'VatCents': vat})


def split(db, house, code: str, period=YEAR, by_date: bool = True) -> dict:
    found = usage.overview(db, house['house'], period, by_date)
    row = next(row for row in found['rows'] if row['Code'] == code)
    assert sum(row['by_use'].values()) == row['total']
    return row['by_use']


# ── by what is it split ──────────────────────────────────────────────────────

def test_a_cost_of_a_unit_belongs_to_its_use(db, house):
    book(db, 'INSTANDHALTUNG', -800000, house['firma'])                    # the cellar of the firm
    book(db, 'INSTANDHALTUNG', -30000, house['we3'])
    book(db, 'INSTANDHALTUNG', -5000, house['privat'])
    assert split(db, house, 'INSTANDHALTUNG') == {'business': -800000, 'let': -30000, 'private': -5000}


def test_a_roof_goes_by_living_and_usable_area(db, house):
    book(db, 'INSTANDHALTUNG', -1200000, house['house'])
    assert split(db, house, 'INSTANDHALTUNG') == {'private': -333333, 'business': -400000, 'let': -466667}


def test_what_tenants_share_goes_by_the_key_of_the_statement(db, house):
    """The part of the owner is the same in both: one key for one kind of cost."""
    book(db, 'GRUNDSTEUER', -72000, house['house'], first=YEAR[0], last=YEAR[1])
    book(db, 'MUELL', -50000, house['house'], first=YEAR[0], last=YEAR[1])
    assert split(db, house, 'GRUNDSTEUER') == {'private': -22500, 'business': -18000, 'let': -31500}      # living area
    assert split(db, house, 'MUELL') == {'private': -20000, 'let': -30000}                                # persons
    db.insert('PropertyCostKeys', {'PropertyID': house['house'], 'CostTypeID': cost(db, 'GRUNDSTEUER'), 'AllocationKey': 'total_area'})
    assert split(db, house, 'GRUNDSTEUER') == {'private': -20000, 'business': -24000, 'let': -28000}
    computed = settlement.compute(db, settlement.create(db, house['house'], *YEAR))
    assert (computed['tenant_cents'], computed['own_use_cents']) == (28000 + 30000, 44000 + 20000)


def test_another_kind_of_cost_can_have_a_key_of_its_own_and_leave_units_out(db, house):
    book(db, 'INSTANDHALTUNG', -90000, house['house'])
    db.insert('PropertyCostKeys', {'PropertyID': house['house'], 'CostTypeID': cost(db, 'INSTANDHALTUNG'), 'AllocationKey': 'units'})
    assert split(db, house, 'INSTANDHALTUNG') == {'private': -22500, 'business': -22500, 'let': -45000}
    settlement.set_exclusions(db, house['house'], cost(db, 'INSTANDHALTUNG'), [house['privat']])
    assert split(db, house, 'INSTANDHALTUNG') == {'business': -30000, 'let': -60000}


def test_rents_belong_to_their_lease_and_deposits_do_not_count(db, house):
    book(db, 'MIETE', 70000, house['we3'], lease=house['kern'])
    book(db, 'KAUTION', 180000, house['we3'], lease=house['kern'])
    book(db, 'TILGUNG', -50000, house['house'])
    found = usage.overview(db, house['house'], YEAR)
    assert [(row['Code'], row['by_use']) for row in found['rows']] == [('MIETE', {'let': 70000})]
    assert found['income'] == {'let': 70000} and found['expense'] == {} and found['income_total'] == 70000


def test_income_of_the_whole_house_counts_as_let_and_is_named(db, house):
    book(db, 'SONSTIGE_EINNAHME', 12000, house['house'])
    found = usage.overview(db, house['house'], YEAR)
    assert found['rows'][0]['by_use'] == {'let': 12000} and found['house_income'] == 12000


def test_a_house_without_units_is_its_own_unit(db):
    place = properties.save(db, None, {**HOUSE, 'Abbreviation': 'Solo'})
    let(db, place, person(db, 'Eigner'), use='private')
    book(db, 'INSTANDHALTUNG', -10000, place)
    book(db, 'SONSTIGE_EINNAHME', 500, place)
    found = usage.overview(db, place, YEAR)
    assert (found['expense'], found['income'], found['house_income']) == ({'private': -10000}, {'private': 500}, 0)


# ── time ─────────────────────────────────────────────────────────────────────

def test_a_repair_belongs_to_the_use_of_its_day(db, house):
    leases.put_right(db, house['own'], 'EndDate', '2025-06-30')
    let(db, house['privat'], person(db, 'Neu'), '2025-07-01')
    book(db, 'INSTANDHALTUNG', -10000, house['privat'], '2025-02-10')
    book(db, 'INSTANDHALTUNG', -3000, house['privat'], '2025-09-10')
    assert split(db, house, 'INSTANDHALTUNG') == {'private': -10000, 'let': -3000}


def test_a_cost_with_a_period_goes_by_the_days_of_its_period(db, house):
    leases.put_right(db, house['own'], 'EndDate', '2025-06-30')
    let(db, house['privat'], person(db, 'Neu'), '2025-07-01')
    book(db, 'VERWALTUNG', -36500, house['privat'], '2026-01-15', first=YEAR[0], last=YEAR[1])
    assert split(db, house, 'VERWALTUNG', by_date=False) == {'private': -18100, 'let': -18400}
    assert usage.overview(db, house['house'], YEAR)['rows'] == []                                  # paid in the next year
    assert split(db, house, 'VERWALTUNG', ('2026-01-01', '2026-12-31')) == {'private': -18100, 'let': -18400}


@pytest.mark.parametrize('before, after, use, why', [
    ('', '', 'let', 'nie'), ('', 'let', 'let', 'danach'), ('let', 'let', 'let', 'danach'), ('let', '', 'let', 'davor'),
    ('private', '', 'private', 'davor'), ('business', 'business', 'business', 'danach'), ('private', 'let', 'let', 'danach'),
    ('let', 'private', 'private', 'danach')])
def test_a_vacancy_belongs_to_what_the_flat_is_used_for_next(db, house, before, after, use, why):
    flat = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': house['house'], 'IsActive': 1,
                                      'Abbreviation': 'Erle8-leer', 'LivingArea': 50.0})
    who = person(db, 'Wechsel')
    if before:
        let(db, flat, who, '2020-01-01', '2025-03-31', '' if before == 'let' else before)
    if after:
        let(db, flat, who, '2025-10-01', None, '' if after == 'let' else after)
    book(db, 'INSTANDHALTUNG', -40000, flat, '2025-06-15')                 # renovated while it is empty
    assert split(db, house, 'INSTANDHALTUNG') == {use: -40000}
    empty = [row for row in usage.overview(db, house['house'], YEAR)['occupied'] if row['unit'] == 'Erle8-leer' and not row['lease']]
    assert [(row['use'], row['because']) for row in empty] == [(use, why)] * len(empty) and empty


def test_every_unit_is_listed_with_its_use(db, house):
    leases.put_right(db, house['lang'], 'EndDate', '2025-08-31')
    listed = [(row['unit'], row['who'], row['first'], row['last'], row['use'])
              for row in usage.overview(db, house['house'], YEAR)['occupied']]
    assert listed == [('Erle8-firma', 'Eigene Firma (Eigner)', *YEAR, 'business'), ('Erle8-privat', 'Eigennutzung (Eigner)', *YEAR, 'private'),
                      ('Erle8-we3', 'Kern', *YEAR, 'let'), ('Erle8-we4', 'Lang', '2025-01-01', '2025-08-31', 'let'),
                      ('Erle8-we4', 'Leerstand', '2025-09-01', '2025-12-31', 'let')]


def test_all_years_at_once(db, house):
    book(db, 'INSTANDHALTUNG', -100, house['we3'], '2019-05-01')
    book(db, 'INSTANDHALTUNG', -200, house['we3'], '2025-05-01')
    found = usage.overview(db, house['house'], None)
    assert found['expense'] == {'let': -300}
    assert (found['occupied'][0]['first'], found['occupied'][0]['last']) == ('2019-05-01', '2019-12-31')
    empty = properties.save(db, None, {**HOUSE, 'Abbreviation': 'Neu'})
    assert usage.overview(db, empty, None)['occupied'] == []


# ── the tax ──────────────────────────────────────────────────────────────────

def test_the_tax_follows_the_cost_and_a_refund_takes_it_back(db, house):
    book(db, 'INSTANDHALTUNG', -1190000, house['house'], vat=190000)
    book(db, 'INSTANDHALTUNG', -11900, house['firma'], vat=1900)
    book(db, 'INSTANDHALTUNG', 2380, house['firma'], vat=380)
    found = usage.overview(db, house['house'], YEAR)
    row = found['rows'][0]
    # a third of the roof is the firm's
    assert row['vat'] == {'private': 52778, 'business': 63333 + 1900 - 380, 'let': 73889} and found['vat'] == row['vat']
    assert sum(row['vat'].values()) == 190000 + 1900 - 380


def test_a_rent_has_no_tax_here(db, house):
    book(db, 'MIETE', 70000, house['we3'], lease=house['kern'], vat=100)
    assert usage.overview(db, house['house'], YEAR)['vat'] == {}


@pytest.mark.parametrize('text, gross, cents', [
    ('19 %', -11900, 1900), ('19%', 11900, 1900), ('7 %', 10700, 700), ('19 %', 10000, 1597), ('19,00', 11900, 1900), ('19', 11900, 1900),
    ('-19,00', -11900, 1900), ('5,5 %', 10550, 550), ('0 %', 100, 0)])
def test_the_tax_is_typed_as_an_amount_or_as_its_rate(text, gross, cents):
    assert money.parse_tax(text, gross) == cents


@pytest.mark.parametrize('text, gross', [('19 %', None), ('190 %', 100), ('neunzehn', 100), ('% 19', 100), ('', 100), ('19 % ca.', 100)])
def test_an_unreadable_tax_is_refused(text, gross):
    with pytest.raises(ValueError):
        money.parse_tax(text, gross)


def test_the_tax_is_not_larger_than_the_amount(db, house):
    line = {'BookingDate': '2025-05-01', 'AmountCents': -1000, 'CostTypeID': cost(db, 'INSTANDHALTUNG'), 'PropertyID': house['firma']}
    with pytest.raises(ValidationError, match='MwSt'):
        banking.save_manual_booking(db, None, {**line, 'VatCents': 1001})
    number = banking.save_manual_booking(db, None, {**line, 'VatCents': 160})
    assert db.get('Bookings', number)['VatCents'] == 160
    assert db.get('Bookings', banking.save_manual_booking(db, None, line))['VatCents'] == 0


def test_the_tax_is_split_at_the_turn_of_the_year(db):
    parts = banking.split_by_year({'AmountCents': -11900, 'VatCents': 1900, 'LaborCents': 0, 'PeriodFrom': '2025-07-01', 'PeriodTo': '2026-06-30'})
    assert [part['AmountCents'] for part in parts] == [-5999, -5901] and sum(part['VatCents'] for part in parts) == 1900


@pytest.mark.parametrize('lines, cents', [
    ('Nettobetrag 100,00 EUR\nzzgl. 19 % MwSt 19,00 EUR\nRechnungsbetrag 119,00 EUR', 1900),
    ('Rechnungsbetrag 119,00 EUR\nenthaltene Umsatzsteuer 19 %: 19,00', 1900),
    ('SUMME EUR 10,70\n7 % USt 0,70 auf 10,00', 70),
    ('Rechnungsbetrag 412,00 EUR\n19 % MwSt 65,79', 6579),                         # a cent beside: rounded line by line
    ('Rechnungsbetrag inkl. 19 % MwSt 119,00 EUR', None),                            # no line has its amount
    ('Nettobetrag 200,00\n19 % MwSt 19,00\n7 % MwSt 7,00\nRechnungsbetrag 226,00', None),      # two rates: which part is whose?
    ('Material 19,00\nRechnungsbetrag 119,00', None),
    ('USt-IdNr. DE999999999\nRechnungsbetrag 119,00', None)])
def test_the_tax_of_a_bill_is_read_only_where_it_fits(db, lines, cents):
    reading = rules.read_text(f'Malerbetrieb Pinsel GmbH\nRechnung Nr. 2025-044\n{lines}\n', rules.ReadContext(db))
    assert reading.get('vat') == cents


def test_the_tax_of_a_bill_goes_into_its_booking(db, house):
    account = db.insert('BankAccounts', {'Name': 'Miete', 'CreatedAt': '2025-01-01'})
    moved = [db.insert('BankTransactions', {'BankAccountID': account, 'BookingDate': f'2025-0{month}-01', 'AmountCents': cents, 'DedupKey': str(month)})
             for month, cents in ((3, -11900), (4, -4000), (5, -7900))]
    bills = [db.insert('Documents', {'DocumentTypes': 'invoice', 'DocumentDate': '2025-02-20', 'FileName': f'{number}.pdf', 'UploadedAt': '2025-02-20',
                                     'AmountCents': 11900, 'VatCents': 1900, 'CostTypeID': cost(db, 'INSTANDHALTUNG'), 'PropertyID': house['firma'],
                                     'Status': 'confirmed'}) for number in range(3)]
    receipts.attach(db, bills[0], moved[:1], receipts.booked_as(db, db.get('Documents', bills[0])))
    receipts.attach(db, bills[1], moved[1:], receipts.booked_as(db, db.get('Documents', bills[1])))
    receipts.pay_in_cash(db, bills[2])
    assert [row['VatCents'] for row in db.q('SELECT VatCents FROM Bookings ORDER BY ID')] == [1900, 639, 1261, 1900]


# ── a stock of the version before ────────────────────────────────────────────

def test_who_lived_in_his_own_flat_still_does(tmp_path):
    con = sqlite3.connect(tmp_path / 'old.db')
    con.executescript(without_uses(schema.SCHEMA))
    con.execute("INSERT INTO Properties (ID, OwnershipType, Abbreviation, CreatedAt) VALUES (1, 'Sole', 'Alt', '2025-01-01')")
    con.execute("INSERT INTO Leases (ID, PropertyID, StartDate, CreatedAt, IsOwnUse) VALUES (1, 1, '2020-01-01', '2025-01-01', 1)")
    con.execute(f'PRAGMA user_version = {SCHEMA_VERSION - 1}')
    con.commit()
    con.close()
    with contextlib.closing(Database(tmp_path / 'old.db')) as database:
        assert tuple(database.one('SELECT IsOwnUse, OwnUseKind FROM Leases')) == (1, 'private')
        assert leases.use_of(database.get('Leases', 1)) == 'private'


# ── nothing gets lost ────────────────────────────────────────────────────────

@pytest.mark.parametrize('seed', range(12))
def test_the_parts_are_the_whole_whatever_happens_in_the_house(db, house, seed):
    dice = random.Random(seed)
    leases.put_right(db, house['kern'], 'EndDate', f'2025-{dice.randint(1, 12):02d}-15')
    leases.put_right(db, house['firm'], 'EndDate', f'2025-{dice.randint(1, 12):02d}-28')
    codes = ['GRUNDSTEUER', 'WASSER', 'MUELL', 'ANTENNE', 'INSTANDHALTUNG', 'ZINSEN', 'VERWALTUNG', 'SONSTIGE_EINNAHME']
    for code in codes[:-1]:
        db.insert('PropertyCostKeys', {'PropertyID': house['house'], 'CostTypeID': cost(db, code), 'AllocationKey': dice.choice(
            ['living_area', 'usable_area', 'total_area', 'units', 'persons', 'share'])})
    total, tax = 0, 0
    for _ in range(60):
        month, cents = dice.randint(1, 12), dice.choice([-1, 1]) * dice.randint(1, 999999)
        vat, period = dice.randint(0, abs(cents)), dice.choice([(None, None), YEAR, (f'2025-{month:02d}-01', None), ('2024-07-01', '2025-06-30')])
        code = dice.choice(codes)
        book(db, code, cents, house[dice.choice(['house', *UNITS])], f'2025-{month:02d}-11', vat=vat, first=period[0], last=period[1])
        total, tax = total + cents, tax + (0 if code == 'SONSTIGE_EINNAHME' else vat if cents < 0 else -vat)
    found = usage.overview(db, house['house'], YEAR)
    assert all(sum(row['by_use'].values()) == row['total'] for row in found['rows'])
    assert sum(found['income'].values()) + sum(found['expense'].values()) == found['income_total'] + found['expense_total'] == total
    assert sum(found['vat'].values()) == tax


def test_a_unit_without_an_area_is_named_once(db, house):
    db.update('Properties', house['we4'], {'LivingArea': None})
    for month in (1, 2, 3):
        book(db, 'INSTANDHALTUNG', -1000, house['house'], f'2025-0{month}-05')
    book(db, 'ZINSEN', -1000, house['house'])
    assert usage.overview(db, house['house'], YEAR)['notes'] == [
        'Erle8-we4: ohne Wohn- oder Nutzfläche und deshalb nicht beteiligt an: Instandhaltung / Reparatur, Darlehenszinsen.']


# ── the pages ────────────────────────────────────────────────────────────────

@pytest.fixture
def stock(site):
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        ids = fill(db_)
        book(db_, 'INSTANDHALTUNG', -1190000, ids['house'], vat=190000)
        book(db_, 'MIETE', 70000, ids['we3'], lease=ids['kern'])
        book(db_, 'GRUNDSTEUER', -36000, ids['house'], '2026-02-01', first=YEAR[0], last=YEAR[1])
    return ids


def table_of(page: str) -> list:
    """The lines of the first table as lists of texts."""
    table = re.search(r'<table[^>]*id="uses".*?</table>|<div[^>]*id="uses".*?</table>', page, re.S).group(0)
    return [[' '.join(re.sub(r'<[^>]+>', ' ', cell).split()) for cell in re.findall(r'<t[dh][^>]*>(.*?)</t[dh]>', line, re.S)]
            for line in re.findall(r'<tr[^>]*>(.*?)</tr>', table, re.S)]


def test_the_page_shows_the_uses_side_by_side(writer, stock):
    page = writer.get(f"/transactions/year?property={stock['house']}&year=2025").text
    lines = table_of(page)
    assert lines[0] == ['Kostenart', 'Aufgeteilt nach', 'Gesamt', 'vermietet', 'privat', 'Firma', 'darin MwSt (Firma)']
    assert ['Miete', 'direkt', '700,00 €', '700,00 €', '', '', ''] in lines
    assert ['Instandhaltung / Reparatur', 'Wohn- und Nutzfläche', '-11.900,00 €', '-4.627,78 €', '-3.305,55 €', '-3.966,67 €', '633,33 €'] in lines
    assert not any(line[0] == 'Grundsteuer' for line in lines)                                     # paid in 2026
    assert 'Eigene Firma (Eigner)' in page and 'Kaution, Tilgung und Umbuchungen zählen nicht mit' in page
    by_period = table_of(writer.get('/transactions/year?basis=period').text)
    assert any(line[0] == 'Grundsteuer' for line in by_period)


def test_a_flat_shows_the_year_of_its_house(writer, stock):
    page = writer.get(f"/transactions/year?property={stock['we3']}&year=2025").text
    assert '<h2>Erle8' in page and '-11.900,00 €' in page


def test_without_a_choice_all_objects_are_listed(writer, site, stock):
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        properties.save(db_, None, {**HOUSE, 'Abbreviation': 'Zweithaus'})
        db_.insert('Bookings', {'BookingDate': '2025-03-03', 'AmountCents': -990, 'CostTypeID': cost(db_, 'BANKGEBUEHREN')})
    page = writer.get('/transactions/year?property=&year=2025').text
    assert f'property={stock["house"]}' in page and 'Zweithaus' in page
    assert re.search(r'ohne Objekt.*?-9,90 €', page, re.S)


def test_a_house_that_is_only_let_has_no_empty_columns(writer, site):
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        place = properties.save(db_, None, {**HOUSE, 'Abbreviation': 'Solo'})
        let(db_, place, person(db_, 'Kern'))
        book(db_, 'INSTANDHALTUNG', -10000, place)
    assert table_of(writer.get(f'/transactions/year?property={place}&year=2025').text)[0] == ['Kostenart', 'Aufgeteilt nach', 'Gesamt', 'vermietet']


def test_the_form_of_the_lease_asks_who_uses_it(writer, site, stock):
    page = writer.get(f"/leases?id={stock['firm']}").text
    assert re.search(r'<tr[^>]*data-only-for="IsOwnUse=1"[^>]*>.*?<option value="business" selected', page, re.S)
    form = {'id': stock['firm'], 'PropertyID': stock['firma'], 'Tenant1': value(site.a, "SELECT ID FROM Contacts WHERE LastName = 'Eigner'"),
            'StartDate': '2020-01-01', 'PaymentDay': '3', 'IsOwnUse': '1', 'OwnUseKind': 'private'}
    assert writer.post('/leases/save', form).status == 303
    kind = 'SELECT IsOwnUse, OwnUseKind FROM Leases WHERE ID = ?'
    assert rows(site.a, kind, (stock['firm'],)) == [(1, 'private')]
    writer.post('/leases/save', {**form, 'OwnUseKind': 'business'})
    assert rows(site.a, kind, (stock['firm'],)) == [(1, 'business')]
    writer.post('/leases/save', {name: text for name, text in form.items() if name != 'IsOwnUse'} | {'OwnUseKind': 'business'})
    assert rows(site.a, kind, (stock['firm'],)) == [(0, 'private')]        # a tenant is no use of the owner


def test_the_keys_of_the_other_costs_are_chosen_beside_those_of_the_statement(writer, site, stock):
    page = writer.get(f"/masterdata/keys?property={stock['house']}").text
    assert 'Nur für die Jahresübersicht' in page and 'Darlehenszinsen' in page and 'Kautionen' not in page
    number = value(site.a, "SELECT ID FROM CostTypes WHERE Code = 'ZINSEN'")
    post = {'property': stock['house'], 'cost_type': number}
    writer.post('/masterdata/keys/save', {**post, 'AllocationKey': 'living_area'})
    assert rows(site.a, 'SELECT AllocationKey FROM PropertyCostKeys WHERE CostTypeID = ?', (number,)) == [('living_area',)]
    writer.post('/masterdata/keys/save', {**post, 'AllocationKey': 'total_area'})      # what it is anyway
    assert rows(site.a, 'SELECT AllocationKey FROM PropertyCostKeys WHERE CostTypeID = ?', (number,)) == []


def test_the_tax_is_typed_at_the_booking(writer, site, stock):
    form = {'BookingDate': '2025-08-01', 'AmountCents': '-119,00', 'CostTypeID': value(site.a, "SELECT ID FROM CostTypes WHERE Code = 'INSTANDHALTUNG'"),
            'PropertyID': stock['firma'], 'VatCents': '19 %'}
    assert writer.post('/transactions/journal/save', form).status == 303
    assert value(site.a, 'SELECT VatCents FROM Bookings ORDER BY ID DESC') == 1900
    refused = writer.post('/transactions/journal/save', {**form, 'VatCents': 'viel'})
    assert refused.status == 400 and 'zum Beispiel 19 %' in flash(refused)[0]
    assert writer.post('/transactions/journal/save', {**form, 'AmountCents': '', 'VatCents': '19 %'}).status == 400


def test_who_may_only_read_sees_the_overview(reader, stock):
    assert '-11.900,00 €' in reader.get(f"/transactions/year?property={stock['house']}&year=2025").text


def test_an_empty_stock_has_an_empty_overview(writer):
    assert writer.get('/transactions/year').status == 200
