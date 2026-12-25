# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""A house that was let as a whole object and gets its flats later.

Its lease stays at the house and belongs to none of the flats. The statement only looks at the
flats: it showed all of them as vacant, without the tenant, without what he paid in advance and
without a word. Now the object and the statement say so, and the lease is given its flat there.
"""
import contextlib
import re

import pytest

from tests.web_client import clean_state, flash, reader, rows, site, value, writer  # noqa: F401
from uimmo import contacts, leases, properties
from uimmo.billing import settlement
from uimmo.db import open_client
from uimmo.errors import ValidationError

HOUSE = {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Ulme4', 'Street': 'Ulmenweg 4', 'PostalCode': '54321',
         'City': 'Beispielstadt', 'LandArea': 400.0, 'LivingArea': 200.0, 'Country': 'Deutschland', 'IsActive': 1}
FLAT = {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'LivingArea': 100.0, 'IsActive': 1}
YEAR = ('2025-01-01', '2025-12-31')


def cost(db, code: str) -> int:
    return db.val('SELECT ID FROM CostTypes WHERE Code = ?', (code,))


def book(db, code: str, cents: int, place: int, lease=None) -> int:
    return db.insert('Bookings', {'BookingDate': '2025-05-03', 'AmountCents': cents, 'CostTypeID': cost(db, code), 'PropertyID': place,
                                  'LeaseID': lease, 'PeriodFrom': '2025-05-01', 'PeriodTo': '2025-05-31'})


def tenant(db, name: str) -> int:
    return contacts.save(db, None, {'ContactType': 'Person', 'LastName': name, 'Country': 'Deutschland'})


def let(db, place: int, name: str, start: str = '2020-01-01', end: str = None) -> int:
    lease = leases.save(db, None, {'PropertyID': place, 'StartDate': start, 'EndDate': end, 'Reference': f'Nr. {name}',
                                   'DepositCents': 90000}, [tenant(db, name)])
    leases.save_term(db, lease, None, {'ValidFrom': start, 'ColdRentCents': 50000, 'OperatingAdvanceCents': 10000, 'Persons': 1})
    return lease


def fill(db) -> dict:
    """The house, let to Kern as a whole object, with a year of costs; then two flats."""
    ids = {'house': properties.save(db, None, dict(HOUSE))}
    ids['lease'] = let(db, ids['house'], 'Kern')
    ids['tax'] = book(db, 'GRUNDSTEUER', -60000, ids['house'])
    ids['rent'] = book(db, 'MIETE', 60000, ids['house'], ids['lease'])
    ids['deposit'] = book(db, 'KAUTION', 90000, ids['house'], ids['lease'])
    for name in ('EG', 'OG'):
        ids[name] = properties.save(db, None, {**FLAT, 'ParentID': ids['house'], 'Abbreviation': f'Ulme4-{name}'})
    return ids


@pytest.fixture
def house(db):
    return fill(db)


def without_unit(db, house, period=None) -> list:
    return [lease['ID'] for lease in leases.without_unit(db, house['house'], period)]


# ── which leases it is about ─────────────────────────────────────────────────

def test_a_house_without_flats_is_let_as_it_is(db):
    place = properties.save(db, None, dict(HOUSE))
    let(db, place, 'Kern')
    assert leases.without_unit(db, place) == []


def test_the_lease_that_stayed_at_the_house_is_found(db, house):
    assert without_unit(db, house) == [house['lease']]
    assert leases.without_unit(db, house['EG']) == []


def test_only_a_lease_of_that_time_counts(db, house):
    leases.put_right(db, house['lease'], 'PropertyID', house['EG'])
    assert without_unit(db, house) == []
    # the whole house was let to somebody before it was divided
    before = leases.save(db, None, {'PropertyID': house['EG'], 'StartDate': '2010-01-01', 'EndDate': '2019-12-31'}, [tenant(db, 'Vorher')])
    db.update('Leases', before, {'PropertyID': house['house']})
    assert without_unit(db, house) == [before]
    assert without_unit(db, house, YEAR) == [] and without_unit(db, house, ('2019-01-01', '2019-12-31')) == [before]


# ── the statement ────────────────────────────────────────────────────────────

def test_the_statement_names_the_lease_it_does_not_count(db, house):
    number = settlement.create(db, house['house'], *YEAR, 'agreed')
    computed = settlement.compute(db, number)
    assert [lease['ID'] for lease in computed['without_unit']] == [house['lease']]
    assert computed['vacancy_cents'] == 60000                       # what was shown without a word
    leases.to_unit(db, house['lease'], house['EG'])
    computed = settlement.compute(db, number)
    assert computed['without_unit'] == []
    assert [(row['unit']['Abbreviation'], row['tenants'], row['cost_cents'], row['advance_cents']) for row in computed['rows']] == [
        ('Ulme4-EG', 'Kern', 30000, 120000), ('Ulme4-OG', 'Leerstand (Eigentümer)', 30000, 0)]


# ── giving it its flat ───────────────────────────────────────────────────────

def test_the_lease_goes_to_its_flat_with_everything_that_is_its_own(db, house):
    before = leases.get(db, house['lease'])
    leases.to_unit(db, house['lease'], house['OG'])
    assert leases.get(db, house['lease']) == {**before, 'PropertyID': house['OG']}
    assert [t['LastName'] for t in leases.tenants(db, house['lease'])] == ['Kern'] and len(leases.terms(db, house['lease'])) == 1


def test_the_payments_of_the_tenant_go_along_and_the_costs_of_the_house_stay(db, house):
    water = book(db, 'WASSER', -8000, house['house'], house['lease'])       # to be spread: it would become a cost of the flat alone
    others = book(db, 'MIETE', 60000, house['house'])
    leases.to_unit(db, house['lease'], house['EG'])
    place = {name: db.get('Bookings', number)['PropertyID'] for name, number in (
        ('rent', house['rent']), ('deposit', house['deposit']), ('tax', house['tax']), ('water', water), ('others', others))}
    assert place == {'rent': house['EG'], 'deposit': house['EG'], 'tax': house['house'], 'water': house['house'], 'others': house['house']}


def test_the_payments_stay_where_they_are_when_a_lease_moves_between_flats(db, house):
    """That corrects a lease; which flat a payment was booked to is another question."""
    leases.to_unit(db, house['lease'], house['EG'])
    leases.put_right(db, house['lease'], 'PropertyID', house['OG'])
    assert db.get('Bookings', house['rent'])['PropertyID'] == house['EG']


def test_only_a_flat_of_that_house_is_taken(db, house):
    other = properties.save(db, None, {**HOUSE, 'Abbreviation': 'Ulme6'})
    for place in (other, house['house'], None, 4711):
        with pytest.raises(ValidationError, match='Einheit'):
            leases.to_unit(db, house['lease'], place)
    leases.to_unit(db, house['lease'], house['EG'])
    with pytest.raises(ValidationError, match='Einheit'):            # it has one; the form of the lease changes it
        leases.to_unit(db, house['lease'], house['OG'])


def test_a_flat_that_is_let_at_that_time_is_not_offered_and_refused(db, house):
    let(db, house['EG'], 'Brandt', '2024-01-01')
    lease = leases.without_unit(db, house['house'])[0]
    assert [unit['Abbreviation'] for unit in leases.free_units(db, lease)] == ['Ulme4-OG']
    with pytest.raises(ValidationError, match='im selben Zeitraum'):
        leases.to_unit(db, house['lease'], house['EG'])
    assert leases.get(db, house['lease'])['PropertyID'] == house['house']
    assert db.get('Bookings', house['rent'])['PropertyID'] == house['house']


# ── the pages ────────────────────────────────────────────────────────────────

BOX = 'Mietvertrag ohne Einheit'
SAID = 'hängt am ganzen Objekt'


@pytest.fixture
def stock(site):
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        ids = fill(db_)
        ids['statement'] = settlement.create(db_, ids['house'], *YEAR, 'agreed')
    return ids


def place_of(site, stock) -> int:
    return value(site.a, 'SELECT PropertyID FROM Leases WHERE ID = ?', (stock['lease'],))


def test_the_page_of_the_house_offers_the_flats(writer, site, stock):
    page = writer.get(f"/properties?id={stock['house']}").text
    assert BOX in page and 'Kern' in page
    form = re.search(r'<form method="post" action="/leases/unit".*?</form>', page, re.S).group(0)
    assert re.findall(r'<option value="(\d*)"', form) == ['', str(stock['EG']), str(stock['OG'])] and 'selected' not in form
    assert 'aria-label="Einheit für den Mietvertrag Kern"' in form and 'aria-label="Einheit zuordnen: Kern"' in form
    done = writer.post('/leases/unit', {'lease': stock['lease'], 'unit': stock['EG'], 'back': f"/properties?id={stock['house']}"})
    assert done.status == 303 and place_of(site, stock) == stock['EG']
    page = writer.get(done.header('Location'))
    assert flash(page) == ('Der Mietvertrag Kern gehört jetzt zu Ulme4-EG.', 'success') and BOX not in page.text


def test_without_a_choice_nothing_happens(writer, site, stock):
    done = writer.post('/leases/unit', {'lease': stock['lease'], 'unit': '', 'back': f"/properties?id={stock['house']}"})
    page = writer.get(done.header('Location')) if done.status == 303 else done
    assert flash(page)[1] == 'error' and 'Einheit' in flash(page)[0]
    assert place_of(site, stock) == stock['house']


def test_the_statement_says_who_is_missing_and_leads_to_the_house(writer, stock):
    page = writer.get(f"/settlements?id={stock['statement']}").text
    assert SAID in page
    assert f'<a href="/properties?id={stock["house"]}#without-unit">Einheit zuordnen</a>' in page
    assert 'id="without-unit"' in writer.get(f"/properties?id={stock['house']}").text
    writer.post('/leases/unit', {'lease': stock['lease'], 'unit': stock['EG']})
    assert SAID not in writer.get(f"/settlements?id={stock['statement']}").text


def test_who_may_only_read_is_told_and_gets_no_button(reader, stock):
    page = reader.get(f"/properties?id={stock['house']}").text
    assert BOX in page and 'action="/leases/unit"' not in page
    assert SAID in reader.get(f"/settlements?id={stock['statement']}").text
    assert reader.post('/leases/unit', {'lease': stock['lease'], 'unit': stock['EG']}).status == 403


def test_no_flat_is_free(writer, site, stock):
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        for name in ('EG', 'OG'):
            let(db_, stock[name], f'Neu {name}', '2024-01-01')
    page = writer.get(f"/properties?id={stock['house']}").text
    assert BOX in page and 'action="/leases/unit"' not in page and 'jede Einheit schon einen Mietvertrag' in page


def test_the_first_flat_of_a_let_house_says_what_is_left_to_do(writer, site):
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        house = properties.save(db_, None, dict(HOUSE))
        let(db_, house, 'Kern')
    form = {**FLAT, 'ParentID': house, 'Street': HOUSE['Street'], 'PostalCode': HOUSE['PostalCode'], 'City': HOUSE['City'],
            'Country': 'Deutschland', 'LivingArea': '100'}
    done = writer.post('/properties/save', {**form, 'Abbreviation': 'Ulme4-EG'})
    said, kind = flash(writer.get(done.header('Location')))
    assert kind == 'success' and 'Am Objekt Ulme4 hängt noch ein Mietvertrag' in said
    lease = rows(site.a, 'SELECT ID FROM Leases')[0][0]
    writer.post('/leases/unit', {'lease': lease, 'unit': value(site.a, "SELECT ID FROM Properties WHERE Abbreviation = 'Ulme4-EG'")})
    done = writer.post('/properties/save', {**form, 'Abbreviation': 'Ulme4-OG'})
    assert flash(writer.get(done.header('Location')))[0] == 'Gespeichert.'
