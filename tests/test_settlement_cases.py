# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Special cases of an operating cost statement.

* A unit takes no part in a cost type (own entrance: no staircase cleaning).
* A shop has usable area and no living area.
* The owner lives in one of his flats.
* The cost of a flat in a condominium comes from the statement of its property manager.
* A database of the schema before these cases is brought up to date.

All figures are made up and small enough to check in the head.
"""
import datetime
import sqlite3
from decimal import Decimal

import pytest

from uimmo import contacts, files, leases, properties, receipts
from uimmo.billing import engine, settlement
from uimmo.db import Database
from uimmo.errors import ValidationError
from uimmo.version import SCHEMA_VERSION

from tests.test_document_groups import schema_with_base_type

FIRST, LAST = datetime.date(2025, 1, 1), datetime.date(2025, 12, 31)


def whole_year(units: list) -> list:
    return [engine.Slot(f'L{unit.id}', unit.id, unit.id, FIRST, LAST, 365, unit.label) for unit in units]


def cents(result, unit_id: int) -> int:
    return result.total(f'L{unit_id}')


# ── the arithmetic ───────────────────────────────────────────────────────────

def test_a_unit_left_out_carries_nothing_and_the_others_share_all():
    units = [engine.Unit(1, 'A', Decimal(50)), engine.Unit(2, 'B', Decimal(50)), engine.Unit(3, 'C', Decimal(100))]
    item = engine.Item(1, 'Reinigung', 100000, 'living_area', excluded=frozenset({3}))
    result = engine.allocate(FIRST, LAST, units, whole_year(units), [item])
    assert [cents(result, n) for n in (1, 2, 3)] == [50000, 50000, 0]
    assert {share.total_basis for share in result.shares} == {Decimal(100)}, 'the basis shown is that of those who share'
    assert not [share for share in result.shares if share.slot_key == 'L3']
    assert result.warnings == []


@pytest.mark.parametrize('key', ['units', 'persons', 'share', 'total_area'])
def test_leaving_out_works_with_every_key(key):
    units = [engine.Unit(1, 'A', Decimal(50), Decimal(0), 100), engine.Unit(2, 'B', Decimal(70), Decimal(0), 300)]
    item = engine.Item(1, 'Garten', 9999, key, excluded=frozenset({2}))
    result = engine.allocate(FIRST, LAST, units, whole_year(units), [item])
    assert (cents(result, 1), cents(result, 2)) == (9999, 0)


def test_a_direct_cost_reaches_its_unit_even_when_the_unit_is_left_out_of_the_cost_type():
    units = [engine.Unit(1, 'A', Decimal(50)), engine.Unit(2, 'B', Decimal(50))]
    item = engine.Item(1, 'Reinigung', 5000, 'direct', unit_id=2, excluded=frozenset({2}))
    assert cents(engine.allocate(FIRST, LAST, units, whole_year(units), [item]), 2) == 5000


def test_living_and_usable_area_together():
    units = [engine.Unit(1, 'Laden', Decimal(0), Decimal(85)), engine.Unit(2, 'Wohnung', Decimal(60), Decimal(0)),
             engine.Unit(3, 'Mit Keller', Decimal(95), Decimal(5))]
    result = engine.allocate(FIRST, LAST, units, whole_year(units), [engine.Item(1, 'Grundsteuer', 24500, 'total_area')])
    assert [cents(result, n) for n in (1, 2, 3)] == [8500, 6000, 10000]
    assert result.warnings == []


def test_a_shop_without_living_area_is_named_when_costs_go_by_living_area():
    units = [engine.Unit(1, 'Laden', Decimal(0), Decimal(85)), engine.Unit(2, 'Wohnung', Decimal(60))]
    items = [engine.Item(1, 'Grundsteuer', 6000, 'living_area'), engine.Item(2, 'Versicherung', 3000, 'living_area')]
    result = engine.allocate(FIRST, LAST, units, whole_year(units), items)
    assert cents(result, 1) == 0
    assert result.warnings == ['Laden: ohne Wohnfläche und deshalb nicht beteiligt an: Grundsteuer, Versicherung.']


def test_a_garage_and_a_unit_left_out_are_not_named():
    units = [engine.Unit(1, 'Garage', Decimal(0), Decimal(16), expects_area=False), engine.Unit(2, 'Wohnung', Decimal(60)),
             engine.Unit(3, 'Ohne', Decimal(0))]
    item = engine.Item(1, 'Grundsteuer', 6000, 'living_area', excluded=frozenset({3}))
    assert engine.allocate(FIRST, LAST, units, whole_year(units), [item]).warnings == []


# ── a small house in the database ────────────────────────────────────────────

@pytest.fixture
def house(db, cost):
    """A house with three flats of 50, 50 and 100 square metres; flat A and B are rented."""
    ids = {'top': properties.save(db, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Haus',
                                             'LandArea': 400.0, 'LivingArea': 200.0, 'Country': 'Deutschland', 'IsActive': 1})}
    for name, area in (('A', 50.0), ('B', 50.0), ('C', 100.0)):
        ids[name] = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': ids['top'],
                                               'Abbreviation': f'Haus-{name}', 'LivingArea': area, 'IsActive': 1})
    for name, last in (('A', 'Anders'), ('B', 'Brandt'), ('owner', 'Eigner')):
        ids[f'person{name}'] = contacts.save(db, None, {'ContactType': 'Person', 'LastName': last, 'Country': 'Deutschland'})
    for name in ('A', 'B'):
        ids[f'lease{name}'] = leases.save(db, None, {'PropertyID': ids[name], 'StartDate': '2020-01-01'}, [ids[f'person{name}']])
        leases.save_term(db, ids[f'lease{name}'], None, {'ValidFrom': '2020-01-01', 'OperatingAdvanceCents': 10000, 'Persons': 1})
    return ids


def book(db, cost, code: str, amount: int, property_id: int) -> None:
    db.insert('Bookings', {'BookingDate': '2025-06-30', 'AmountCents': -amount, 'CostTypeID': cost(code),
                           'PropertyID': property_id, 'PeriodFrom': '2025-01-01', 'PeriodTo': '2025-12-31'})


def result_of(db, house, **changes) -> dict:
    number = settlement.create(db, house['top'], '2025-01-01', '2025-12-31', **changes)
    return settlement.compute(db, number)


def by_unit(computed: dict) -> dict:
    out = {}
    for row in computed['rows']:
        out[row['unit']['Abbreviation']] = out.get(row['unit']['Abbreviation'], 0) + row['cost_cents']
    return out


# ── taking no part ───────────────────────────────────────────────────────────

def test_a_flat_marked_as_taking_no_part_pays_nothing_of_that_cost(db, cost, house):
    book(db, cost, 'GEBAEUDEREINIGUNG', 60000, house['top'])
    book(db, cost, 'GRUNDSTEUER', 40000, house['top'])
    settlement.set_exclusions(db, house['top'], cost('GEBAEUDEREINIGUNG'), [house['A']])
    computed = result_of(db, house)
    # cleaning: B 50 and C 100 of 150 square metres; land tax: all three
    assert by_unit(computed) == {'Haus-A': 10000, 'Haus-B': 20000 + 10000, 'Haus-C': 40000 + 20000}
    cleaning = next(item for item in computed['items'] if item['Label'] == 'Gebäudereinigung')
    assert cleaning['Excluded'] == ['Haus-A'] and computed['warnings'] == []


def test_the_marks_can_be_changed_and_removed(db, cost, house):
    cleaning = cost('GEBAEUDEREINIGUNG')
    settlement.set_exclusions(db, house['top'], cleaning, [house['A'], house['B']])
    assert settlement.exclusions(db, house['top']) == {cleaning: {house['A'], house['B']}}
    settlement.set_exclusions(db, house['top'], cleaning, [house['B']])
    assert settlement.exclusions(db, house['top']) == {cleaning: {house['B']}}
    settlement.set_exclusions(db, house['top'], cleaning, [])
    assert settlement.exclusions(db, house['top']) == {}


def test_not_every_unit_can_be_left_out(db, cost, house):
    with pytest.raises(ValidationError):
        settlement.set_exclusions(db, house['top'], cost('GARTENPFLEGE'), [house['A'], house['B'], house['C']])
    assert settlement.exclusions(db, house['top']) == {}


def test_a_unit_of_another_house_is_ignored(db, cost, house):
    other = properties.save(db, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Fremd',
                                       'LandArea': 1.0, 'LivingArea': 1.0, 'Country': 'Deutschland', 'IsActive': 1})
    settlement.set_exclusions(db, house['top'], cost('GARTENPFLEGE'), [other, house['A']])
    assert settlement.exclusions(db, house['top']) == {cost('GARTENPFLEGE'): {house['A']}}


# ── the owner lives in a flat ────────────────────────────────────────────────

@pytest.fixture
def own_use(db, house):
    lease = leases.save(db, None, {'PropertyID': house['C'], 'StartDate': '2019-01-01', 'IsOwnUse': 1}, [house['personowner']])
    leases.save_term(db, lease, None, {'ValidFrom': '2019-01-01', 'Persons': 2})
    return lease


def test_the_owners_persons_count_when_costs_go_by_persons(db, cost, house, own_use):
    book(db, cost, 'MUELL', 40000, house['top'])
    computed = result_of(db, house)
    assert by_unit(computed) == {'Haus-A': 10000, 'Haus-B': 10000, 'Haus-C': 20000}
    assert (computed['tenant_cents'], computed['own_use_cents'], computed['vacancy_cents']) == (20000, 20000, 0)
    own = next(row for row in computed['rows'] if row['own_use'])
    assert own['tenants'] == 'Eigennutzung (Eigner)' and own['advance_cents'] == 0


def test_without_the_mark_an_empty_flat_counts_no_persons(db, cost, house):
    book(db, cost, 'MUELL', 40000, house['top'])
    assert by_unit(result_of(db, house)) == {'Haus-A': 20000, 'Haus-B': 20000, 'Haus-C': 0}


def test_the_owner_gets_no_letter_and_is_no_tenant(db, cost, house, own_use, monkeypatch):
    book(db, cost, 'MUELL', 40000, house['top'])
    number = settlement.create(db, house['top'], '2025-01-01', '2025-12-31')
    settlement.finalize(db, number, today='2026-03-01')
    stored = {row['UnitID']: row for row in settlement.results(db, number)}
    assert stored[house['C']]['DocumentID'] is None and stored[house['C']]['LeaseID'] == own_use
    assert stored[house['A']]['DocumentID'] is not None
    assert db.get('Contacts', house['personowner'])['IsTenant'] == 0
    assert db.get('Contacts', house['personA'])['IsTenant'] == 1


def test_a_house_only_the_owner_lives_in_cannot_be_finished(db, cost):
    top = properties.save(db, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Allein',
                                     'LandArea': 300.0, 'LivingArea': 120.0, 'Country': 'Deutschland', 'IsActive': 1})
    owner = contacts.save(db, None, {'ContactType': 'Person', 'LastName': 'Eigner', 'Country': 'Deutschland'})
    leases.save(db, None, {'PropertyID': top, 'StartDate': '2019-01-01', 'IsOwnUse': 1}, [owner])
    book(db, cost, 'GRUNDSTEUER', 40000, top)
    number = settlement.create(db, top, '2025-01-01', '2025-12-31')
    with pytest.raises(ValidationError):
        settlement.finalize(db, number, today='2026-03-01')


def test_own_use_needs_the_owner_as_its_user(db, house):
    with pytest.raises(ValidationError) as refused:
        leases.save(db, None, {'PropertyID': house['C'], 'StartDate': '2019-01-01', 'IsOwnUse': 1}, [])
    assert 'Eigentümer' in refused.value.message


def test_own_use_is_named_in_lists_and_owes_nothing(db, house, own_use):
    row = next(lease for lease in leases.list_all(db) if lease['ID'] == own_use)
    assert leases.who(row) == 'Eigennutzung (Eigner)'
    assert (own_use, 'Haus-C – Eigennutzung (Eigner)') in leases.options(db)
    assert own_use not in [lease['ID'] for lease in leases.arrears(db, '2025-12-31')]


# ── positions from the statement of a property manager ───────────────────────

@pytest.fixture
def paper(db, house):
    document, _ = files.store(db, 'Documents', 'Abrechnung.pdf', b'%PDF-1.4 made up', links=[('Property', house['A'])],
                              values={'DocumentTypes': 'weg_statement', 'DocumentDate': '2026-03-01',
                                      'PropertyID': house['A']})
    return document


def test_positions_become_direct_costs_of_the_flat(db, cost, house, paper):
    number = settlement.create(db, house['top'], '2025-01-01', '2025-12-31')
    count = settlement.add_statement_items(db, number, paper, house['A'], [
        {'CostTypeID': cost('MUELL'), 'AmountCents': 48000, 'Label': 'Müllabfuhr', 'SourceTotalCents': 240000,
         'SourceKey': 'Einheiten 1 von 5'},
        {'CostTypeID': cost('VERSICHERUNG'), 'AmountCents': 60060}])
    assert count == 2
    computed = settlement.compute(db, number)
    assert by_unit(computed) == {'Haus-A': 108060, 'Haus-B': 0, 'Haus-C': 0}
    item = next(i for i in computed['items'] if i['Label'] == 'Müllabfuhr')
    assert (item['AllocationKey'], item['UnitID'], item['SourceTotalCents'], item['SourceKey'], item['DocumentID']) == \
        ('direct', house['A'], 240000, 'Einheiten 1 von 5', paper)


def test_taking_the_same_paper_again_replaces_what_it_gave_before(db, cost, house, paper):
    number = settlement.create(db, house['top'], '2025-01-01', '2025-12-31')
    settlement.add_statement_items(db, number, paper, house['A'], [{'CostTypeID': cost('MUELL'), 'AmountCents': 48000},
                                                                   {'CostTypeID': cost('AUFZUG'), 'AmountCents': 1000}])
    settlement.add_statement_items(db, number, paper, house['A'], [{'CostTypeID': cost('MUELL'), 'AmountCents': 50000}])
    assert [(i['Label'], i['AmountCents']) for i in settlement.items(db, number)] == [('Müllbeseitigung', 50000)]


def test_fetching_the_bookings_again_leaves_the_positions_of_the_paper(db, cost, house, paper):
    number = settlement.create(db, house['top'], '2025-01-01', '2025-12-31')
    settlement.add_statement_items(db, number, paper, house['A'], [{'CostTypeID': cost('MUELL'), 'AmountCents': 48000}])
    book(db, cost, 'GRUNDSTEUER', 21840, house['A'])
    book(db, cost, 'MUELL', 500, house['A'])
    settlement.rebuild_items(db, number)
    assert sorted((i['Label'], i['AmountCents'], i['DocumentID']) for i in settlement.items(db, number)) == [
        ('Grundsteuer', 21840, None), ('Müllbeseitigung', 500, None), ('Müllbeseitigung', 48000, paper)]


def test_a_flat_with_positions_from_a_paper_and_no_land_tax_gets_a_hint(db, cost, house, paper):
    number = settlement.create(db, house['top'], '2025-01-01', '2025-12-31')
    settlement.add_statement_items(db, number, paper, house['A'], [{'CostTypeID': cost('MUELL'), 'AmountCents': 48000}])
    assert settlement.compute(db, number)['hints'] == [
        'Haus-A: Es ist keine Grundsteuer angesetzt. Die Abrechnung einer Hausverwaltung enthält sie in der Regel nicht.']
    book(db, cost, 'GRUNDSTEUER', 21840, house['A'])
    settlement.rebuild_items(db, number)
    assert settlement.compute(db, number)['hints'] == []


@pytest.mark.parametrize('lines, unit', [
    ([], 'A'),                                                      # nothing chosen
    ([{'CostTypeID': None, 'AmountCents': 100}], 'A'),              # no cost type
    ([{'CostTypeID': 'MUELL', 'AmountCents': None}], 'A'),          # no amount
    ([{'CostTypeID': 'MUELL', 'AmountCents': 100, 'LaborCents': 200}], 'A'),
    ([{'CostTypeID': 'MUELL', 'AmountCents': 100}], 'top'),         # the house is no unit of itself here
])
def test_what_cannot_be_taken_is_refused_and_nothing_changes(db, cost, house, paper, lines, unit):
    number = settlement.create(db, house['top'], '2025-01-01', '2025-12-31')
    for entry in lines:
        if isinstance(entry['CostTypeID'], str):
            entry['CostTypeID'] = cost(entry['CostTypeID'])
    with pytest.raises(ValidationError):
        settlement.add_statement_items(db, number, paper, house[unit], lines)
    assert settlement.items(db, number) == []


def test_a_finished_statement_takes_nothing(db, cost, house, paper):
    book(db, cost, 'MUELL', 40000, house['top'])
    number = settlement.create(db, house['top'], '2025-01-01', '2025-12-31')
    settlement.finalize(db, number, today='2026-03-01')
    with pytest.raises(ValidationError):
        settlement.add_statement_items(db, number, paper, house['A'], [{'CostTypeID': cost('MUELL'), 'AmountCents': 1}])


def test_only_papers_of_the_house_and_the_year_are_offered(db, house, paper):
    files.store(db, 'Documents', 'Alt.pdf', b'%PDF-1.4 older', values={
        'DocumentTypes': 'weg_statement', 'DocumentDate': '2025-03-01', 'PropertyID': house['A'],
        'PeriodFrom': '2024-01-01', 'PeriodTo': '2024-12-31'})
    files.store(db, 'Documents', 'Rechnung.pdf', b'%PDF-1.4 invoice', values={
        'DocumentTypes': 'invoice', 'DocumentDate': '2026-03-01', 'PropertyID': house['A']})
    number = settlement.create(db, house['top'], '2025-01-01', '2025-12-31')
    assert [doc['ID'] for doc in settlement.statement_documents(db, number)] == [paper]


# ── the schema before ────────────────────────────────────────────────────────

def old_schema() -> str:
    """The schema of version 1: today's without what later versions added."""
    text = schema_with_base_type()
    cuts = [
        ("    UploadedBy TEXT NOT NULL DEFAULT '',\n    IsFiledOnly INTEGER NOT NULL DEFAULT 0\n", "    UploadedBy TEXT NOT NULL DEFAULT ''\n"),
        ("    CreatedAt TEXT NOT NULL,\n    IsOwnUse INTEGER NOT NULL DEFAULT 0\n", "    CreatedAt TEXT NOT NULL\n"),
        ("    SortOrder INTEGER NOT NULL DEFAULT 0,\n    DocumentID INTEGER REFERENCES Documents(ID) ON DELETE SET NULL,\n"
         "    SourceTotalCents INTEGER,\n    SourceKey TEXT NOT NULL DEFAULT ''\n", "    SortOrder INTEGER NOT NULL DEFAULT 0\n"),
    ]
    for new, old in cuts:
        assert text.count(new) == 1
        text = text.replace(new, old)
    start = text.index('CREATE TABLE PropertyCostExclusions')
    return text[:start] + text[text.index(');', start) + 2:]


def test_a_database_of_the_schema_before_is_brought_up_to_date(tmp_path):
    path = tmp_path / 'old.db'
    con = sqlite3.connect(path)
    con.executescript(old_schema())
    con.execute("INSERT INTO Properties (ID, OwnershipType, Abbreviation, CreatedAt) VALUES (1, 'Sole', 'Alt', '2025-01-01')")
    con.execute("INSERT INTO Leases (ID, PropertyID, StartDate, CreatedAt) VALUES (1, 1, '2020-01-01', '2025-01-01')")
    con.execute('PRAGMA user_version = 1')
    con.commit()
    con.close()
    database = Database(path)
    try:
        assert database.val('PRAGMA user_version') == SCHEMA_VERSION == 7
        assert database.one('SELECT IsOwnUse, StartDate FROM Leases WHERE ID = 1')['IsOwnUse'] == 0
        assert database.val('SELECT COUNT(*) FROM PropertyCostExclusions') == 0
        columns = {row['name'] for row in database.q('PRAGMA table_info(SettlementItems)')}
        assert {'DocumentID', 'SourceTotalCents', 'SourceKey'} <= columns
    finally:
        database.close()


def test_a_migrated_database_has_the_tables_and_columns_of_a_new_one(tmp_path):
    def shape(database) -> dict:
        tables = [row['name'] for row in database.q("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return {table: sorted((c['name'], c['type'], c['notnull']) for c in database.q(f'PRAGMA table_info({table})'))
                for table in tables}

    con = sqlite3.connect(tmp_path / 'old.db')
    con.executescript(old_schema())
    con.execute('PRAGMA user_version = 1')
    con.commit()
    con.close()
    old, new = Database(tmp_path / 'old.db'), Database(tmp_path / 'new.db')
    try:
        assert shape(old) == shape(new)
    finally:
        old.close()
        new.close()


def test_a_contract_confirmed_before_the_column_was_there_still_waits_for_its_lease(tmp_path):
    """Version 0.4 can tell a contract that is only filed. One that was confirmed earlier was never asked about."""
    con = sqlite3.connect(tmp_path / 'old.db')
    con.executescript(old_schema())
    for document_id, kind in ((1, 'lease'), (2, 'lease'), (3, 'invoice')):
        con.execute("INSERT INTO Documents (ID, DocumentTypes, DocumentDate, Status, UploadedAt) VALUES (?, ?, '2024-01-15', "
                    "'confirmed', '2025-01-01')", (document_id, kind))
    con.execute("INSERT INTO DocumentLinks (DocumentID, EntityType, EntityID) VALUES (2, 'Lease', 1)")
    con.execute('PRAGMA user_version = 1')
    con.commit()
    con.close()
    database = Database(tmp_path / 'old.db')
    try:
        assert [doc['ID'] for doc in receipts.lease_documents(database)] == [1]
        assert database.val('SELECT SUM(IsFiledOnly) FROM Documents') == 0
    finally:
        database.close()
