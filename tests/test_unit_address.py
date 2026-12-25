# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The address of a flat: that of its building, unless it has one of its own.

A building with several entrances has several house numbers, sometimes in two streets, and a
flat belongs to one of them. The form of a flat shows the address that holds for it. Left as it
is, it stays that of the building and follows every change there; changed, it is the flat's own.
"""
import contextlib
import html
import re

import pytest

from tests.web_client import clean_state, flash, reader, site, writer  # noqa: F401
from uimmo import properties
from uimmo.db import open_client
from uimmo.errors import ValidationError

FIELDS = ('Street', 'PostalCode', 'City')
PLACE = {'PostalCode': '54321', 'City': 'Beispielstadt', 'Country': 'Deutschland'}
FLAT = {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'Abbreviation': 'Haupt-WE3', 'Name': 'Wohnung 3',
        'Street': 'Hauptstraße 1', **PLACE, 'LivingArea': '80', 'Share': '125', 'ShareTotal': '1000', 'IsActive': '1'}


def stored(client_id, abbreviation: str) -> dict:
    with contextlib.closing(open_client(client_id, 'test')) as db_:
        return dict(db_.one('SELECT * FROM Properties WHERE Abbreviation = ?', (abbreviation,)))


def form_of(page: str) -> dict:
    """What the form of a property would send: its inputs and chosen options."""
    form = re.search(r'<form method="post" action="/properties/save">(.*?)</form>', page, re.S)
    assert form, 'no property form on the page'
    out = {}
    for field in re.findall(r'<input[^>]*>', form.group(1)):
        name, value = re.search(r'name="([^"]*)"', field), re.search(r'value="([^"]*)"', field)
        if name and ('type="checkbox"' not in field or ' checked' in field):
            out[name.group(1)] = html.unescape(value.group(1)) if value else ''
    for name, options in re.findall(r'<select[^>]*name="([^"]*)"[^>]*>(.*?)</select>', form.group(1), re.S):
        chosen = re.search(r'<option[^>]*value="([^"]*)"[^>]*selected', options)
        out[name] = chosen.group(1) if chosen else ''
    out.pop('with_files', None)
    return out


def address_in(form: dict) -> tuple:
    return tuple(form[name] for name in FIELDS)


@pytest.fixture
def flat(writer, site):
    """The flat entered without an object: its building came along. Returns the address of its page."""
    response = writer.post('/properties/save', FLAT)
    assert response.status == 303
    return response.header('Location')


# ── the form ─────────────────────────────────────────────────────────────────

def test_the_form_of_a_flat_shows_the_address_of_its_building(writer, flat):
    """Reported: the list showed the address, the form of the flat was empty."""
    page = writer.get(flat).text
    assert address_in(form_of(page)) == ('Hauptstraße 1', '54321', 'Beispielstadt')
    assert 'Wie das Gebäude Haupt.' in page


def test_saving_it_unchanged_leaves_the_address_with_the_building(writer, site, flat):
    form = form_of(writer.get(flat).text)
    assert writer.post('/properties/save', {**form, 'Rooms': '3'}).status == 303
    assert (stored(site.a, 'Haupt-WE3')['Street'], stored(site.a, 'Haupt-WE3')['Rooms']) == ('', 3.0)
    building = stored(site.a, 'Haupt')
    changed = {**form_of(writer.get(f"/properties?id={building['ID']}").text), 'Street': 'Hauptstraße 1-5',
               'LandArea': '900', 'LivingArea': '640'}
    response = writer.post('/properties/save', changed)
    assert response.status == 303
    assert 'Die neue Anschrift gilt auch für: Haupt-WE3.' in flash(writer.get(response.header('Location')))[0]
    assert address_in(form_of(writer.get(flat).text))[0] == 'Hauptstraße 1-5'


def test_a_flat_can_have_another_number_or_another_street(writer, site, flat):
    form = form_of(writer.get(flat).text)
    assert writer.post('/properties/save', {**form, 'Street': 'Nebengasse 2'}).status == 303
    own = stored(site.a, 'Haupt-WE3')
    assert tuple(own[name] for name in FIELDS) == ('Nebengasse 2', '54321', 'Beispielstadt')
    assert stored(site.a, 'Haupt')['Street'] == 'Hauptstraße 1'
    page = writer.get(flat).text
    assert address_in(form_of(page)) == ('Nebengasse 2', '54321', 'Beispielstadt')
    assert 'Eigene Anschrift. Das Gebäude Haupt: Hauptstraße 1, 54321 Beispielstadt.' in page
    assert 'Nebengasse 2, 54321 Beispielstadt' in page.split('gridRightCol')[0]                    # and in the list


def test_an_own_address_does_not_follow_the_building(writer, site, flat):
    writer.post('/properties/save', {**form_of(writer.get(flat).text), 'Street': 'Hauptstraße 3'})
    building = stored(site.a, 'Haupt')
    response = writer.post('/properties/save', {
        **form_of(writer.get(f"/properties?id={building['ID']}").text), 'Street': 'Hauptstraße 1-5', 'LandArea': '900',
        'LivingArea': '640'})
    assert flash(writer.get(response.header('Location')))[0] == 'Gespeichert.'
    assert address_in(form_of(writer.get(flat).text))[0] == 'Hauptstraße 3'


@pytest.mark.parametrize('back', [('Hauptstraße 1', '54321', 'Beispielstadt'), ('Hauptstr. 1', '54321', 'beispielstadt'),
                                  ('', '', ''), ('', '54321', 'Beispielstadt'), ('Hauptstraße 1', '', '')])
def test_the_address_of_the_building_or_none_ends_the_own_address(writer, site, flat, back):
    writer.post('/properties/save', {**form_of(writer.get(flat).text), 'Street': 'Nebengasse 2'})
    response = writer.post('/properties/save', {**form_of(writer.get(flat).text), **dict(zip(FIELDS, back))})
    assert response.status == 303
    assert tuple(stored(site.a, 'Haupt-WE3')[name] for name in FIELDS) == ('', '', '')
    assert 'Wie das Gebäude Haupt.' in writer.get(flat).text


def test_a_town_without_a_street_is_refused_and_kept_in_the_form(writer, site, flat):
    """An address of its own begins with a street; without one the town would be lost without a word."""
    response = writer.post('/properties/save', {**form_of(writer.get(flat).text), 'Street': '', 'City': 'Neudorf'})
    assert response.status == 400 and 'Straße und Hausnummer' in flash(response)[0]
    assert address_in(form_of(response.text)) == ('', '54321', 'Neudorf')


def test_a_new_unit_starts_with_the_address_of_its_object(writer, site, flat):
    building = stored(site.a, 'Haupt')['ID']
    page = writer.get(f'/properties?new=1&parent={building}').text
    form = form_of(page)
    assert address_in(form) == ('Hauptstraße 1', '54321', 'Beispielstadt')
    more = {**form, 'Abbreviation': 'Haupt-WE7', 'Share': '100'}
    assert writer.post('/properties/save', more).status == 303
    assert stored(site.a, 'Haupt-WE7')['Street'] == ''
    assert writer.post('/properties/save', {**more, 'Abbreviation': 'Haupt-WE9', 'Street': 'Hauptstraße 5'}).status == 303
    assert stored(site.a, 'Haupt-WE9')['Street'] == 'Hauptstraße 5'
    assert writer.get('/properties?new=1&parent=999').status == 200


def test_moving_a_unit_to_another_object_does_not_take_the_old_address_along(writer, site, flat):
    """The form shows the address of the first building. That is no address of the unit's own."""
    writer.post('/properties/save', {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Linde',
                                     'Street': 'Lindenweg 8', **PLACE, 'LandArea': '500', 'LivingArea': '200', 'IsActive': '1'})
    other = stored(site.a, 'Linde')['ID']
    form = form_of(writer.get(flat).text)
    assert writer.post('/properties/save', {**form, 'ParentID': other}).status == 303
    assert stored(site.a, 'Haupt-WE3')['Street'] == ''
    assert address_in(form_of(writer.get(flat).text))[0] == 'Lindenweg 8'
    writer.post('/properties/save', {**form_of(writer.get(flat).text), 'Street': 'Am Hang 2'})       # its own goes with it
    building = stored(site.a, 'Haupt')['ID']
    assert writer.post('/properties/save', {**form_of(writer.get(flat).text), 'ParentID': building}).status == 303
    assert stored(site.a, 'Haupt-WE3')['Street'] == 'Am Hang 2'


def test_the_choice_survives_a_refused_form(writer, site, flat):
    """The object is changed, something else is wrong: on the second try the old address must still not stick."""
    writer.post('/properties/save', {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Linde',
                                     'Street': 'Lindenweg 8', **PLACE, 'LandArea': '500', 'LivingArea': '200', 'IsActive': '1'})
    form = {**form_of(writer.get(flat).text), 'ParentID': stored(site.a, 'Linde')['ID']}
    refused = writer.post('/properties/save', {**form, 'Abbreviation': ''})
    assert refused.status == 400
    assert writer.post('/properties/save', {**form_of(refused.text), 'Abbreviation': 'Haupt-WE3'}).status == 303
    assert stored(site.a, 'Haupt-WE3')['Street'] == ''


def test_a_whole_object_has_no_note_on_a_building(writer, reader, site, flat):
    building = stored(site.a, 'Haupt')['ID']
    page = writer.get(f'/properties?id={building}').text
    assert 'Wie das Gebäude' not in page and 'Eigene Anschrift' not in page
    assert address_in(form_of(reader.get(flat).text))[0] == 'Hauptstraße 1'


# ── the address as it is used ────────────────────────────────────────────────

def make(db, abbreviation, parent=None, **values) -> int:
    base = {'OwnershipType': 'Unit' if parent else 'Condominium', 'ObjectType': 'Apartment' if parent else 'Building',
            'ParentID': parent, 'Abbreviation': abbreviation, 'IsActive': 1, **PLACE}
    base.update({'Share': 100} if parent else {'LandArea': 900.0, 'LivingArea': 640.0, 'ShareTotal': 1000})
    return properties.save(db, None, {**base, **values})


@pytest.fixture
def entrances(db):
    """One condominium with the numbers 1 to 11: two flats at number 3, one at 11, one round the corner.
    The abbreviation is short, so that only the street can name the house."""
    top = make(db, 'HS1', Street='Hauptstraße 1-11')
    ids = {'top': top}
    for number, street in ((4, 'Hauptstraße 3'), (7, 'Hauptstraße 3'), (20, 'Hauptstraße 11'), (31, 'Nebengasse 2')):
        ids[number] = make(db, f'HS1-WE{number}', top, Name=f'Wohnung {number}', Street=street)
    return db, ids


@pytest.mark.parametrize('text, wanted', [
    ('Grundsteuer Hauptstr. 3 Whg 7', 7), ('Miete Hauptstr. 3 WE4', 4),
    ('Hauptstraße 3, 54321 Beispielstadt, Wohnung Nr. 7', 7),
    ('Reparatur Hauptstr. 3', 'top'),               # two flats have this number: which one cannot be told
    ('Reparatur Hauptstr. 3 Whg 20', 'top'),        # number and flat contradict each other
    ('Rechnung Hauptstr. 11', 20), ('Nebengasse 2 Miete', 31), ('Rechnung Hauptstr. 1-11', 'top'),
    ('Hauptstr. 31', None), ('Nebengasse 21', None), ('Hauptstr. 111 Whg 7', None),
])
def test_a_text_finds_the_flat_by_its_own_address_only_if_it_is_the_only_one(entrances, text, wanted):
    db, ids = entrances
    found, _ = properties.find_mentioned(properties.tree(db), text)
    assert (found['ID'] if found else None) == ids.get(wanted), text


def test_a_copy_of_the_buildings_address_does_not_make_a_flat_of_every_paper(db):
    """Stocks from before may hold such copies: "Ahornstr. 7" is the house, not its first flat."""
    top = make(db, 'AH', Street='Ahornstraße 7')
    flats = [make(db, f'AH-WE{number}', top, Name=f'Wohnung {number}') for number in (1, 2)]
    for flat_id in flats:
        db.execute("UPDATE Properties SET Street = 'Ahornstr. 7' WHERE ID = ?", (flat_id,))
    tree = properties.tree(db)
    assert properties.find_mentioned(tree, 'Grundsteuer Ahornstraße 7')[0]['ID'] == top
    assert properties.find_mentioned(tree, 'Ahornstraße 7 Whg 2')[0]['ID'] == flats[1]


@pytest.mark.parametrize('text, found', [
    ('Ahornstr. 7', True), ('AHORNSTRASSE 7', True), ('Ahorn-Straße 7, 54321 Ort', True), ('Ahornst r. 7', True),
    ('Miete Ahornstr.7 EG', True), ('Ahornstr. 72', False), ('Ahornstr. 7 54321 Beispielstadt', True)])
def test_a_house_number_is_a_whole_number(db, text, found):
    make(db, 'AH', Street='Ahornstraße 7')
    assert (properties.find_mentioned(properties.tree(db), text)[0] is not None) is found


def test_the_rules_hold_for_every_way_to_save(db):
    """Not only the form: what equals the address of the building is not stored twice."""
    top = make(db, 'Haupt', Street='Hauptstraße 1')
    same = make(db, 'Haupt-A', top, Street='Hauptstr. 1')
    own = make(db, 'Haupt-B', top, Street='Hauptstr. 3')
    assert properties.get(db, same)['Street'] == '' and properties.get(db, own)['Street'] == 'Hauptstr. 3'
    assert properties.address(db, properties.get(db, same))['Street'] == 'Hauptstraße 1'
    assert properties.address(db, properties.get(db, own))['Street'] == 'Hauptstr. 3'
    with pytest.raises(ValidationError, match='Straße und Hausnummer'):
        make(db, 'Haupt-C', top, Street='', City='Neudorf')


def test_the_letter_to_a_tenant_goes_to_the_address_of_his_flat(entrances):
    from uimmo import contacts, leases
    from uimmo.billing import letter
    db, ids = entrances
    tenant = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': 'Ida', 'LastName': 'Brandt'})
    lease = leases.save(db, None, {'PropertyID': ids[31], 'StartDate': '2024-01-01'}, [tenant])
    row = {'unit': properties.get(db, ids[31]), 'lease': leases.get(db, lease)}
    assert letter._address_field(db, row, '2025-03-01')[-2:] == ['Nebengasse 2', '54321 Beispielstadt']
