# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The address of a tenant: that of the flat they rent, unless they have one of their own.

Whoever is entered together with a lease is but a name. The contact shows the address of the flat, and nothing is
copied: it follows when they move to another flat of the stock and when the address of the building is corrected.
What was typed in for the contact goes first. After they moved out the new address is missing, and the contact says so.
"""
import contextlib
import json
import re
from types import SimpleNamespace

import pytest

from tests.web_client import PASSWORD, clean_state, reader, site, value, writer  # noqa: F401
from uimmo import addresses, contacts, leases, properties, system
from uimmo.billing import letter
from uimmo.db import open_client
from uimmo.demo.browser import Browser

TODAY = '2026-03-15'
PLACE = {'PostalCode': '54321', 'City': 'Beispielstadt', 'Country': 'Deutschland'}
ULME, LINDE = ('Ulmenweg 4', '54321', 'Beispielstadt'), ('Lindenallee 9', '54321', 'Beispielstadt')
OWN, NOTHING = ('Am Bach 12', '54322', 'Neudorf'), ('', '', '')
FIELDS = ('Street', 'PostalCode', 'City')


# ── a small stock ────────────────────────────────────────────────────────────

def house(db, short: str, street: str, **more) -> int:
    return properties.save(db, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': short, 'Street': street,
                                      **PLACE, 'LandArea': 500.0, 'LivingArea': 200.0, 'IsActive': 1, **more})


def unit(db, parent: int, short: str, kind: str = 'Apartment', **more) -> int:
    return properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': kind, 'ParentID': parent, 'Abbreviation': short,
                                      'LivingArea': 80.0 if kind == 'Apartment' else None, 'IsActive': 1, **more})


def person(db, first: str = 'Thea', last: str = 'Probst', **more) -> int:
    return contacts.save(db, None, {'ContactType': 'Person', 'FirstName': first, 'LastName': last, 'IsTenant': 1, **more})


def let(db, unit_id: int, people, start: str = '2024-01-01', end: str = None, **more) -> int:
    return leases.save(db, None, {'PropertyID': unit_id, 'StartDate': start, 'EndDate': end, **more},
                       people if isinstance(people, list) else [people])


@pytest.fixture
def places(db) -> SimpleNamespace:
    """One of each kind of unit, every one at a street of its own."""
    top = house(db, 'Ulme', ULME[0])
    return SimpleNamespace(
        top=top, flat=unit(db, top, 'Ulme-EG'), other=unit(db, top, 'Ulme-Linde', Street=LINDE[0], **PLACE),
        garage=unit(db, top, 'Ulme-G1', 'Garage', Street='Am Anger 3', **PLACE),
        space=unit(db, top, 'Ulme-P1', 'ParkingSpace', Street='Am Anger 5', **PLACE),
        field=unit(db, top, 'Ulme-Acker', 'Land', Street='Feldweg 1', **PLACE),
        shop=unit(db, top, 'Ulme-Laden', 'Commercial', Street='Am Markt 2', **PLACE, UsableArea=60.0),
        cellar=unit(db, top, 'Ulme-Keller', 'Other', Street='Kellergasse 8', **PLACE),
        studio=unit(db, top, 'Ulme-Atelier', 'Other', Street='Malerwinkel 6', **PLACE, LivingArea=45.0))


# ── where a contact lives ────────────────────────────────────────────────────

@pytest.mark.parametrize('rented, street', [
    ([('flat', '2024-01-01', None)], 'Ulmenweg 4'),
    ([('flat', '2026-06-01', None)], 'Ulmenweg 4'),                                 # moves in later: known already
    ([('flat', '2024-01-01', TODAY)], 'Ulmenweg 4'),                                # the last day
    ([('flat', '2024-01-01', '2026-03-14')], ''),                                   # gone, and nobody knows where to
    ([('flat', '2024-01-01', '2025-12-31'), ('other', '2026-01-01', None)], 'Lindenallee 9'),
    ([('flat', '2024-01-01', '2026-03-31'), ('other', '2026-04-01', None)], 'Ulmenweg 4'),       # the move is still to come
    ([('flat', '2024-01-01', '2026-02-28'), ('other', '2026-04-01', None)], 'Lindenallee 9'),    # between the two
    ([('flat', '2024-01-01', '2026-03-31'), ('other', '2026-03-01', None)], 'Lindenallee 9'),    # both for a month
    ([('other', '2026-09-01', None), ('flat', '2026-06-01', '2026-08-31')], 'Ulmenweg 4'),       # the first of two to come
    ([('garage', '2024-01-01', None)], ''), ([('space', '2024-01-01', None)], ''),
    ([('field', '2024-01-01', None)], ''), ([('cellar', '2024-01-01', None)], ''),
    ([('studio', '2024-01-01', None)], 'Malerwinkel 6'),                            # somebody can live there
    ([('flat', '2024-01-01', None), ('garage', '2025-01-01', None)], 'Ulmenweg 4'),
    ([('flat', '2024-01-01', '2025-12-31'), ('garage', '2024-01-01', None)], ''),   # left the flat, kept the garage
    ([('shop', '2024-01-01', None)], 'Am Markt 2'),
    ([('flat', '2024-01-01', None), ('shop', '2025-01-01', None)], 'Ulmenweg 4'),   # lives in the one, works in the other
])
def test_a_contact_has_the_address_of_the_flat_it_rents(db, places, rented, street):
    who = person(db)
    for key, start, end in rented:
        let(db, getattr(places, key), who, start, end)
    row = addresses.listed(db, today=TODAY)[0]
    assert (row['Street'], row['City']) == (street, 'Beispielstadt' if street else '')
    assert contacts.get(db, who)['Street'] == '', 'nothing is copied into the contact'


def test_everybody_in_the_lease_and_the_owner_who_lives_there_have_it(db, places):
    pair = [person(db, 'Thea', 'Probst'), person(db, 'Arne', 'Probst')]
    let(db, places.flat, pair)
    let(db, places.other, person(db, 'Marta', 'Eigner', IsTenant=0, IsOwner=1), IsOwnUse=1)
    person(db, 'Gerd', 'Klempner', IsTenant=0, IsSupplier=1)
    assert {row['FirstName']: row['Street'] for row in addresses.listed(db, today=TODAY)} == {
        'Thea': 'Ulmenweg 4', 'Arne': 'Ulmenweg 4', 'Marta': 'Lindenallee 9', 'Gerd': ''}


@pytest.mark.parametrize('what, since, until, street', [
    ('flat', '2025-10-01', None, 'Ulmenweg 4'), ('top', '2025-10-01', None, 'Ulmenweg 4'),       # the flat, or the whole house
    ('flat', '2025-10-01', '2026-02-28', ''),                                                   # and sold it again
    ('top', '2019-01-01', None, ''),                                                            # an heir who moved out
    ('other', '2025-10-01', None, '')])
def test_who_buys_the_flat_they_rented_still_lives_there(db, places, what, since, until, street):
    who = person(db)
    let(db, places.flat, who, '2021-01-01', '2025-09-30')
    properties.add_ownership(db, getattr(places, what), who, 1, 1, since, until)
    assert addresses.listed(db, today=TODAY)[0]['Street'] == street
    let(db, places.flat, person(db, 'Arne', 'Winkler'), '2026-01-01')
    assert addresses.listed(db, today=TODAY)[0]['Street'] == '', 'let to somebody else since'


def test_the_owner_who_no_longer_uses_the_flat_is_gone(db, places):
    who = person(db)
    properties.add_ownership(db, places.flat, who, 1, 1, '2025-08-01', None)
    let(db, places.flat, who, '2025-08-01', '2025-09-30', IsOwnUse=1)
    assert addresses.listed(db, today=TODAY)[0]['Street'] == ''


def test_an_address_of_ones_own_goes_first(db, places):
    who = person(db, **dict(zip(FIELDS, OWN)))
    let(db, places.flat, who)
    assert tuple(addresses.listed(db, today=TODAY)[0][name] for name in FIELDS) == OWN


def test_a_copy_of_the_flats_address_is_none_of_ones_own(db, places):
    """Typed in by hand before the contact showed it. The spelling of the building counts then."""
    let(db, places.flat, person(db, Street='ulmenweg 4', City='Beispielstadt'))
    assert tuple(addresses.listed(db, today=TODAY)[0][name] for name in FIELDS) == ULME


# ── the letter to a tenant ───────────────────────────────────────────────────

def recipient(db, lease_id: int, today: str = TODAY) -> list:
    lease = leases.get(db, lease_id)
    return letter._recipient(db, {'lease': lease, 'unit': properties.get(db, lease['PropertyID'])}, today)


def test_the_letter_about_the_old_flat_goes_to_the_new_one(db, places):
    who = person(db)
    old = let(db, places.flat, who, end='2025-12-31')
    new = let(db, places.other, who, '2026-01-01')
    assert recipient(db, old) == recipient(db, new) == ['Thea Probst', 'Lindenallee 9', '54321 Beispielstadt']
    assert recipient(db, old, '2025-12-15')[1] == 'Ulmenweg 4', 'while they still live there'


def test_the_letter_about_a_garage_goes_to_the_flat(db, places):
    who = person(db)
    garage = let(db, places.garage, who)
    assert recipient(db, garage)[1] == 'Am Anger 3', 'nothing better is known'
    let(db, places.flat, who)
    assert recipient(db, garage)[1] == 'Ulmenweg 4'


def test_who_rents_two_flats_gets_each_letter_where_it_belongs(db, places):
    who = person(db)
    both = [let(db, places.flat, who), let(db, places.other, who, '2025-01-01')]
    assert [recipient(db, lease)[1] for lease in both] == ['Ulmenweg 4', 'Lindenallee 9']


def test_who_moved_out_gets_the_letter_at_the_new_address_once_it_is_known(db, places):
    who = person(db)
    first, last = let(db, places.flat, who, end='2024-12-31'), let(db, places.other, who, '2025-01-01', '2025-12-31')
    for lease in (first, last):
        assert recipient(db, lease)[1:] == ['Lindenallee 9', '54321 Beispielstadt'], 'where they lived last'
    db.update('Contacts', who, dict(zip(FIELDS, OWN)))
    for lease in (first, last):
        assert recipient(db, lease)[1:] == ['Am Bach 12', '54322 Neudorf']


def test_one_known_address_is_enough_for_all_tenants_of_a_lease(db, places):
    """The letter names both and goes to the first of them, unless only the other one has said where they are now."""
    pair = [person(db, 'Thea', 'Probst'), person(db, 'Arne', 'Probst')]
    lease = let(db, places.flat, pair, end='2025-12-31')
    assert recipient(db, lease) == ['Thea Probst', 'Arne Probst', 'Ulmenweg 4', '54321 Beispielstadt']
    db.update('Contacts', pair[1], dict(zip(FIELDS, OWN)))
    assert recipient(db, lease) == ['Thea Probst', 'Arne Probst', 'Am Bach 12', '54322 Neudorf']
    db.update('Contacts', pair[0], {'Street': 'Ulmenweg 4'})                        # the old one says nothing new
    assert recipient(db, lease) == ['Thea Probst', 'Arne Probst', 'Am Bach 12', '54322 Neudorf']
    db.update('Contacts', pair[0], {'Street': ''})
    let(db, places.other, pair[0], '2026-01-01')
    assert recipient(db, lease) == ['Thea Probst', 'Arne Probst', 'Lindenallee 9', '54321 Beispielstadt']


def test_the_letter_has_the_whole_address_the_contact_shows(db):
    """The line "Adresszusatz" too, and the country of a building abroad."""
    flat = unit(db, house(db, 'Berg', 'Bergweg 1', PostalCode='9999', City='Musterdorf', Country='Österreich'), 'Berg-EG')
    lease = let(db, flat, [person(db, AddressExtra='Hinterhaus'), person(db, 'Arne')])
    assert recipient(db, lease) == ['Thea Probst', 'Arne Probst', 'Hinterhaus', 'Bergweg 1', '9999 Musterdorf', 'Österreich']


# ── the page of a contact ────────────────────────────────────────────────────

@pytest.fixture
def stock(site) -> SimpleNamespace:
    """Two houses with a flat each in client A."""
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        ulme, linde = house(db_, 'Ulme', ULME[0]), house(db_, 'Linde', LINDE[0])
        return SimpleNamespace(client=site.a, ulme=ulme, linde=linde, flat=unit(db_, ulme, 'Ulme-EG'), other=unit(db_, linde, 'Linde-EG'))


@pytest.fixture
def browser(site) -> Browser:
    system.set_grant(system.create_user('anna', PASSWORD, 'Anna'), site.a, 'write')
    user = Browser()
    user.sign_in('anna', PASSWORD)
    return user


@pytest.fixture
def tenant(browser, stock) -> int:
    """Entered with the lease of the flat, as "neuer Kontakt …"."""
    form = browser.get(browser.get(f'/properties?id={stock.flat}').link('Neuer Mietvertrag')).form('/leases/save')
    page = browser.submit(form, {'Tenant1': 'new', 'Tenant1Salutation': 'Frau', 'Tenant1FirstName': 'Thea', 'Tenant1LastName': 'Probst',
                                 'StartDate': '2024-02-01', 'ColdRentCents': '500,00'})
    assert page.status == 200
    return value(stock.client, 'SELECT ID FROM Contacts')


def contact_form(browser, who: int):
    return browser.get(f'/contacts?id={who}').form('/contacts/save')


def in_form(form) -> tuple:
    return tuple(form.value(name) for name in FIELDS)


def stored(client_id: int, who: int) -> tuple:
    return tuple(value(client_id, f'SELECT {name} FROM Contacts WHERE ID = ?', (who,)) for name in FIELDS)


def in_list(page) -> dict:
    """``{name: address}`` of the rows of the list."""
    found = re.findall(r'<tr[^>]* data-href="/contacts\?[^>]*>(.*?)</tr>', page.text, re.S)
    cells = [[re.sub(r'<[^>]+>', '', cell) for cell in re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)] for row in found]
    return {row[0]: row[2] for row in cells}


def change(client_id: int, sql: str, params=()) -> None:
    with contextlib.closing(open_client(client_id, 'test')) as db_:
        db_.execute(sql, params)


def move(stock, who: int) -> None:
    """From the flat to the one in the other house."""
    with contextlib.closing(open_client(stock.client, 'test')) as db_:
        db_.execute("UPDATE Leases SET EndDate = '2025-06-30' WHERE PropertyID = ?", (stock.flat,))
        let(db_, stock.other, who, '2025-07-01')


def test_a_tenant_entered_with_the_lease_shows_the_address_of_the_flat(browser, stock, tenant):
    page = browser.get(f'/contacts?id={tenant}')
    assert in_form(page.form('/contacts/save')) == ULME
    assert 'Wie die Einheit Ulme-EG. Nur ändern, wenn die Postanschrift eine andere ist.' in page.plain()
    assert in_list(page) == {'Probst, Thea': 'Ulmenweg 4, 54321 Beispielstadt'}
    assert stored(stock.client, tenant) == NOTHING


def test_who_only_reads_sees_the_same(reader, stock, tenant):
    page = reader.get(f'/contacts?id={tenant}').text
    assert re.search(r'name="Street"[^>]* value="Ulmenweg 4"', page) and 'Wie die Einheit Ulme-EG.' in page


def test_saving_something_else_stores_no_address(browser, stock, tenant):
    page = browser.submit(contact_form(browser, tenant), {'Phone': '01234 5678'}, 'Speichern')
    assert in_form(page.form('/contacts/save')) == ULME and stored(stock.client, tenant) == NOTHING
    assert value(stock.client, 'SELECT Phone FROM Contacts') == '01234 5678'


def test_another_address_is_kept_until_the_fields_are_cleared(browser, stock, tenant):
    page = browser.submit(contact_form(browser, tenant), dict(zip(FIELDS, OWN)), 'Speichern')
    assert in_form(page.form('/contacts/save')) == stored(stock.client, tenant) == OWN
    assert 'Eigene Anschrift. Leer gelassen, gilt die der Einheit Ulme-EG: Ulmenweg 4, 54321 Beispielstadt.' in page.plain()
    assert in_list(page) == {'Probst, Thea': 'Am Bach 12, 54322 Neudorf'}
    page = browser.submit(page.form('/contacts/save'), dict.fromkeys(FIELDS, ''), 'Speichern')
    assert in_form(page.form('/contacts/save')) == ULME and stored(stock.client, tenant) == NOTHING


def test_the_address_follows_a_correction_of_the_building_and_a_move(browser, stock, tenant):
    change(stock.client, "UPDATE Properties SET Street = 'Ulmenweg 4a' WHERE ID = ?", (stock.ulme,))
    assert in_form(contact_form(browser, tenant)) == ('Ulmenweg 4a', *ULME[1:])
    move(stock, tenant)
    page = browser.get(f'/contacts?id={tenant}')
    assert in_form(page.form('/contacts/save')) == LINDE and 'Wie die Einheit Linde-EG.' in page.plain()


def test_a_form_opened_before_does_not_bring_an_old_address_back(browser, stock, tenant):
    form = contact_form(browser, tenant)
    move(stock, tenant)
    page = browser.submit(form, {'Phone': '01234 5678'}, 'Speichern')
    assert in_form(page.form('/contacts/save')) == LINDE and stored(stock.client, tenant) == NOTHING
    form = page.form('/contacts/save')
    change(stock.client, "UPDATE Properties SET Street = 'Lindenallee 9a' WHERE ID = ?", (stock.linde,))
    page = browser.submit(form, {'Phone': '01234 9999'}, 'Speichern')
    assert in_form(page.form('/contacts/save')) == ('Lindenallee 9a', *LINDE[1:]) and stored(stock.client, tenant) == NOTHING
    form = page.form('/contacts/save')
    change(stock.client, "UPDATE Leases SET EndDate = '2025-09-30' WHERE PropertyID = ?", (stock.other,))
    page = browser.submit(form, {'Phone': '01234 5678'}, 'Speichern')
    assert in_form(page.form('/contacts/save')) == stored(stock.client, tenant) == NOTHING


def test_the_address_of_the_flat_they_left_is_named_as_such(browser, stock, tenant):
    """Typed in by hand once, it stays when they move. Nothing is changed in silence, but the page tells."""
    change(stock.client, "UPDATE Contacts SET Street = 'Ulmenweg 4', PostalCode = '54321', City = 'Beispielstadt'")
    move(stock, tenant)
    page = browser.get(f'/contacts?id={tenant}')
    assert in_form(page.form('/contacts/save')) == ULME
    assert ('Noch die Anschrift von Ulme-EG, Mietende 30.06.2025. Leer gelassen, gilt die der Einheit Linde-EG: '
            'Lindenallee 9, 54321 Beispielstadt.') in page.plain()
    change(stock.client, "UPDATE Leases SET EndDate = '2025-09-30' WHERE PropertyID = ?", (stock.other,))
    assert 'Mietende in Ulme-EG am 30.06.2025. Das ist noch die alte Anschrift.' in browser.get(f'/contacts?id={tenant}').plain()


def test_after_they_moved_out_the_new_address_is_missing(browser, stock, tenant):
    change(stock.client, "UPDATE Leases SET EndDate = '2025-06-30'")
    page = browser.get(f'/contacts?id={tenant}')
    assert in_form(page.form('/contacts/save')) == NOTHING and in_list(page) == {'Probst, Thea': ''}
    assert 'Mietende in Ulme-EG am 30.06.2025. Die neue Anschrift fehlt noch.' in page.plain()
    page = browser.submit(page.form('/contacts/save'), dict(zip(FIELDS, ULME)), 'Speichern')
    assert stored(stock.client, tenant) == ULME and 'Mietende in Ulme-EG am 30.06.2025. Das ist noch die alte Anschrift.' in page.plain()
    page = browser.submit(page.form('/contacts/save'), dict(zip(FIELDS, OWN)), 'Speichern')
    assert stored(stock.client, tenant) == OWN and 'Mietende in' not in page.plain()


def test_a_lease_that_starts_later_is_named_with_its_day(browser, stock, tenant):
    change(stock.client, "UPDATE Leases SET StartDate = '2099-02-01'")
    page = browser.get(f'/contacts?id={tenant}')
    assert in_form(page.form('/contacts/save')) == ULME
    assert 'Wie die Einheit Ulme-EG, gemietet ab 01.02.2099. Nur ändern, wenn die Postanschrift eine andere ist.' in page.plain()


def test_a_flat_without_an_address_is_named(browser, stock, tenant):
    change(stock.client, "UPDATE Properties SET Street = '', PostalCode = '', City = ''")
    page = browser.get(f'/contacts?id={tenant}')
    assert in_form(page.form('/contacts/save')) == NOTHING and 'Die Einheit Ulme-EG hat noch keine Anschrift.' in page.plain()
    browser.submit(page.form('/contacts/save'), {'Phone': '01234 5678'}, 'Speichern')
    assert stored(stock.client, tenant) == NOTHING


def test_the_country_belongs_to_the_address(browser, stock, tenant):
    """Shown with that of the flat and not stored with it: who moves on from there does not take it along."""
    change(stock.client, "UPDATE Properties SET Country = 'Österreich' WHERE ID = ?", (stock.ulme,))
    form = contact_form(browser, tenant)
    assert form.value('Country') == 'Österreich'
    browser.submit(form, {'Phone': '01234 5678'}, 'Speichern')
    assert value(stock.client, 'SELECT Country FROM Contacts') == 'Deutschland'
    page = browser.submit(contact_form(browser, tenant), {**dict(zip(FIELDS, OWN)), 'Country': 'Schweiz', 'IBANs': 'DE00 1234'}, 'Speichern')
    assert page.status == 400 and page.form('/contacts/save').value('Country') == 'Schweiz'
    browser.submit(page.form('/contacts/save'), {'IBANs': ''}, 'Speichern')
    assert contact_form(browser, tenant).value('Country') == value(stock.client, 'SELECT Country FROM Contacts') == 'Schweiz'


def test_an_address_without_a_street_is_refused_for_a_tenant(browser, stock, tenant):
    """The letter would go to the flat all the same, and the form would seem to have forgotten the place."""
    page = browser.submit(contact_form(browser, tenant), {'Street': '', 'PostalCode': '', 'City': 'Neudorf'}, 'Speichern')
    assert page.status == 400 and 'Für eine eigene Anschrift fehlen Straße und Hausnummer.' in page.plain()
    assert in_form(page.form('/contacts/save')) == ('', '', 'Neudorf') and stored(stock.client, tenant) == NOTHING


def test_an_address_without_a_street_is_fine_for_everybody_else(browser, stock, tenant):
    page = browser.submit(browser.get('/contacts?new=1').form('/contacts/save'), {'LastName': 'Klempner', 'City': 'Neudorf'}, 'Speichern')
    page = browser.submit(page.form('/contacts/save'), {'Phone': '01234 5678'}, 'Speichern')
    assert page.status == 200 and in_list(page)['Klempner'] == 'Neudorf'
    change(stock.client, "UPDATE Leases SET EndDate = '2025-06-30'")
    page = browser.submit(contact_form(browser, tenant), {'City': 'Neudorf'}, 'Speichern')
    assert page.status == 200 and in_list(page)['Probst, Thea'] == 'Neudorf'
    assert 'Mietende in Ulme-EG am 30.06.2025. Die neue Anschrift fehlt noch.' in page.plain()


@pytest.mark.parametrize('typed', [ULME, OWN])
def test_a_refused_form_shows_what_was_typed(browser, stock, tenant, typed):
    page = browser.submit(contact_form(browser, tenant), {**dict(zip(FIELDS, typed)), 'IBANs': 'DE00 1234'}, 'Speichern')
    assert page.status == 400 and in_form(page.form('/contacts/save')) == typed
    page = browser.submit(page.form('/contacts/save'), {'IBANs': ''}, 'Speichern')
    assert in_form(page.form('/contacts/save')) == typed and stored(stock.client, tenant) == (NOTHING if typed == ULME else OWN)


def test_a_copy_keeps_the_address_its_form_showed(browser, stock, tenant):
    page = browser.submit(contact_form(browser, tenant), {'FirstName': 'Arne'}, 'Als neu speichern')
    copy = value(stock.client, "SELECT ID FROM Contacts WHERE FirstName = 'Arne'")
    assert copy != tenant and in_form(page.form('/contacts/save')) == stored(stock.client, copy) == ULME


# ── list, search and interface ───────────────────────────────────────────────

def test_the_list_is_searched_and_sorted_by_the_address_it_shows(browser, stock, tenant):
    with contextlib.closing(open_client(stock.client, 'test')) as db_:
        let(db_, stock.other, person(db_, 'Arne', 'Winkler'))
        person(db_, 'Gerd', 'Bachmann', IsTenant=0, IsSupplier=1, **dict(zip(FIELDS, OWN)))
    assert list(in_list(browser.get('/contacts?search=ulmenweg'))) == ['Probst, Thea']
    assert list(in_list(browser.get('/contacts?search=54321'))) == ['Probst, Thea', 'Winkler, Arne']
    assert list(in_list(browser.get('/contacts?role=IsSupplier'))) == ['Bachmann, Gerd']
    link = next(href for text, href in browser.get('/contacts?role=').links if text.startswith('Anschrift'))
    assert list(in_list(browser.get(link))) == ['Bachmann, Gerd', 'Winkler, Arne', 'Probst, Thea']


def test_the_interface_gives_the_same_address(writer, stock, tenant):
    found = json.loads(writer.get('/api/v1/contacts?search=ulmenweg').text)
    assert [tuple(row[name] for name in ('DisplayName', *FIELDS)) for row in found] == [('Probst, Thea', *ULME)]
