# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Starting with an empty stock: a short help in the form, and a flat that brings its building.

Whoever owns one flat in a condominium enters the flat. The building it lies in is created
along with it, as far as the form says something about it; what is missing there is named and
filled in later. Addresses and numbers are made up.
"""
import contextlib
import re

import pytest

from tests.web_client import clean_state, flash, reader, rows, site, value, writer  # noqa: F401
from uimmo import properties
from uimmo.db import open_client
from uimmo.errors import ValidationError

FLAT = {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'Abbreviation': 'Garten5-WE3', 'Name': 'Wohnung 3',
        'Street': 'Gartenweg 5', 'PostalCode': '12345', 'City': 'Musterstadt', 'Country': 'Deutschland',
        'Location': '1. OG Mitte', 'LivingArea': '80', 'Share': '1250', 'ShareTotal': '10000', 'Rooms': '3',
        'ConstructionYear': '1978', 'IsActive': '1'}
HOUSE = {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Linden12', 'LandArea': '500',
         'LivingArea': '120', 'Country': 'Deutschland', 'ShareTotal': '10000', 'IsActive': '1'}
HELP_BOX = re.compile(r'<div[^>]*\bid="propertyHelp"[^>]*>')


def help_box(response) -> str:
    """The opening tag of the help box of a page."""
    found = HELP_BOX.search(response.text)
    assert found, 'no help box on the page'
    return found.group(0)


def properties_of(client_id) -> dict:
    """``{abbreviation: row}`` of all properties of a client."""
    with contextlib.closing(open_client(client_id)) as db:
        return {row['Abbreviation']: dict(row) for row in db.q('SELECT * FROM Properties')}


# ── help ─────────────────────────────────────────────────────────────────────

def test_the_form_has_a_help_button_that_opens_the_help(writer):
    page = writer.get('/properties?new=1')
    assert re.search(r'<button[^>]*\bdata-toggle="#propertyHelp"[^>]*>\?</button>', page.text)
    assert 'Wohnung in einer WEG' in page.text


def test_the_help_is_open_while_the_stock_is_empty(writer):
    assert 'hidden' not in help_box(writer.get('/properties'))


def test_the_help_is_closed_once_there_is_an_object(writer):
    assert writer.post('/properties/save', HOUSE).status == 303
    assert 'hidden' in help_box(writer.get('/properties?new=1'))


def test_the_help_is_short(writer):
    """It is a help to get started, not a manual."""
    page = writer.get('/properties').text
    start = HELP_BOX.search(page).end()
    text = re.sub(r'<[^>]+>', ' ', page[start:page.index('</div>', start)])
    assert 20 < len(text.split()) <= 90


def test_the_help_leads_to_a_form_for_a_flat(writer):
    page = writer.get('/properties').text
    assert 'href="/properties?new=1&amp;as=unit"' in page
    form = writer.get('/properties?new=1&as=unit').text
    assert re.search(r'<option value="Unit" selected>', form)
    assert re.search(r'<option value="Apartment" selected>', form)


def test_a_reader_gets_the_help_without_links_to_a_new_object(reader):
    page = reader.get('/properties').text
    assert HELP_BOX.search(page) and 'as=unit' not in page


# ── a flat brings its building ───────────────────────────────────────────────

def test_a_flat_without_an_object_creates_its_building(writer, site):
    response = writer.post('/properties/save', FLAT)
    assert response.status == 303
    found = properties_of(site.a)
    assert set(found) == {'Garten5', 'Garten5-WE3'}
    building, flat = found['Garten5'], found['Garten5-WE3']
    assert response.header('Location') == f"/properties?id={flat['ID']}"
    assert (building['OwnershipType'], building['ObjectType'], building['ParentID']) == ('Condominium', 'Building', None)
    assert (building['Street'], building['PostalCode'], building['City']) == ('Gartenweg 5', '12345', 'Musterstadt')
    assert (building['ShareTotal'], building['ConstructionYear'], building['IsActive']) == (10000, 1978, 1)
    assert (building['LandArea'], building['LivingArea'], building['Share']) == (None, None, None)
    assert (flat['OwnershipType'], flat['ParentID'], flat['Share'], flat['LivingArea']) == ('Unit', building['ID'], 1250, 80.0)
    assert flat['Street'] == '', 'the address stands once, at the building'


def test_the_message_names_the_building_and_what_is_missing(writer, site):
    response = writer.post('/properties/save', FLAT)
    text, kind = flash(writer.get(response.header('Location')))
    assert kind == 'success'
    assert 'Garten5' in text and 'Grundstücksfläche' in text and 'Wohnfläche' in text


def test_the_sum_of_shares_of_the_form_goes_to_the_building(writer, site):
    writer.post('/properties/save', {**FLAT, 'Share': '125', 'ShareTotal': '1000'})
    assert properties_of(site.a)['Garten5']['ShareTotal'] == 1000


def test_both_are_written_to_the_change_log(writer, site):
    writer.post('/properties/save', FLAT)
    logged = rows(site.a, "SELECT Details FROM ChangeLog WHERE Entity = 'Properties' AND Action = 'insert' ORDER BY ID")
    assert [line[0] for line in logged] == ['Garten5', 'Garten5-WE3']


def test_the_flat_shows_the_address_of_its_building(writer, site):
    response = writer.post('/properties/save', FLAT)
    page = writer.get(response.header('Location')).text
    assert 'Gartenweg 5, 12345 Musterstadt' in page


def test_the_building_says_what_is_missing_until_it_is_filled_in(writer, site):
    writer.post('/properties/save', FLAT)
    building = properties_of(site.a)['Garten5']
    address = f"/properties?id={building['ID']}"
    assert 'Es fehlen noch: Grundstücksfläche, Wohnfläche.' in writer.get(address).text
    form = {'id': building['ID'], 'OwnershipType': 'Condominium', 'ObjectType': 'Building', 'Abbreviation': 'Garten5',
            'Street': 'Gartenweg 5', 'PostalCode': '12345', 'City': 'Musterstadt', 'Country': 'Deutschland',
            'ShareTotal': '10000', 'IsActive': '1'}
    assert writer.post('/properties/save', form).status == 400, 'saving the building asks for what is missing'
    assert writer.post('/properties/save', {**form, 'LandArea': '1200', 'LivingArea': '640'}).status == 303
    assert 'Es fehlen noch' not in writer.get(address).text


def test_the_flat_points_to_what_its_building_lacks(writer, site):
    response = writer.post('/properties/save', FLAT)
    building = properties_of(site.a)['Garten5']
    page = writer.get(response.header('Location')).text
    assert f'href="/properties?id={building["ID"]}"' in page and 'Es fehlen noch' in page


def test_a_flat_without_a_share_is_refused_and_nothing_is_stored(writer, site):
    response = writer.post('/properties/save', {**FLAT, 'Share': ''})
    assert response.status == 400 and 'Miteigentumsanteil' in flash(response)[0]
    assert value(site.a, 'SELECT COUNT(*) FROM Properties') == 0


def test_a_share_above_the_sum_is_refused_and_nothing_is_stored(writer, site):
    response = writer.post('/properties/save', {**FLAT, 'Share': '1250', 'ShareTotal': '1000'})
    assert response.status == 400
    assert value(site.a, 'SELECT COUNT(*) FROM Properties') == 0


def test_a_flat_with_an_object_creates_no_building(writer, site):
    writer.post('/properties/save', {**HOUSE, 'OwnershipType': 'Condominium', 'Abbreviation': 'Garten5'})
    parent = properties_of(site.a)['Garten5']['ID']
    response = writer.post('/properties/save', {**FLAT, 'ParentID': parent})
    assert response.status == 303 and flash(writer.get(response.header('Location')))[0] == 'Gespeichert.'
    assert set(properties_of(site.a)) == {'Garten5', 'Garten5-WE3'}


def test_a_unit_saved_without_a_sum_of_shares_does_not_crash(writer, site):
    """The sum of shares belongs to the object; a unit's form may leave it empty."""
    writer.post('/properties/save', {**HOUSE, 'OwnershipType': 'Condominium', 'Abbreviation': 'Garten5', 'ShareTotal': '1000'})
    parent = properties_of(site.a)['Garten5']['ID']
    response = writer.post('/properties/save', {**FLAT, 'ParentID': parent, 'Share': '125', 'ShareTotal': ''})
    assert response.status == 303
    assert properties_of(site.a)['Garten5-WE3']['ShareTotal'] == 1000


def test_an_existing_flat_does_not_get_a_second_building(writer, site):
    writer.post('/properties/save', FLAT)
    flat = properties_of(site.a)['Garten5-WE3']['ID']
    response = writer.post('/properties/save', {**FLAT, 'id': flat, 'ParentID': ''})
    assert response.status == 400
    assert value(site.a, 'SELECT COUNT(*) FROM Properties') == 2


def test_a_reader_cannot_create_a_flat(reader, site):
    assert reader.post('/properties/save', FLAT).status == 403
    assert value(site.a, 'SELECT COUNT(*) FROM Properties') == 0


# ── the abbreviation of the building ─────────────────────────────────────────

@pytest.fixture
def db(site):
    with contextlib.closing(open_client(site.a, 'test')) as database:
        yield database


def flat_values(**changes) -> dict:
    values = {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'Abbreviation': 'Garten5-WE3', 'Street': 'Gartenweg 5',
              'PostalCode': '12345', 'City': 'Musterstadt', 'Country': 'Deutschland', 'Share': 1250, 'ShareTotal': 10000,
              'IsActive': 1}
    values.update(changes)
    return values


def building_of(db, unit_id) -> dict:
    return properties.get(db, properties.get(db, unit_id)['ParentID'])


@pytest.mark.parametrize('abbreviation, street, expected', [
    ('Garten5-WE3', 'Gartenweg 5', 'Garten5'),            # what stands before the last hyphen
    ('Garten5 WE3', 'Gartenweg 5', 'Garten5'),            # or before the last space
    ('Nord-Haus-B-2', '', 'Nord-Haus-B'),
    ('WE3', 'Gartenweg 5', 'Gartenweg5'),                 # nothing to cut: the street
    ('WE3', '', 'WE3-Haus'),                              # no street either
    ('-WE3', '', '-WE3-Haus'),
])
def test_the_building_is_named_after_the_flat_or_the_street(db, abbreviation, street, expected):
    unit = properties.save(db, None, flat_values(Abbreviation=abbreviation, Street=street))
    assert building_of(db, unit)['Abbreviation'] == expected


def test_an_object_of_that_name_is_offered_instead_of_a_second_building(db):
    """Two flats of one house entered one after the other: the second one belongs to the building of the first."""
    first = properties.save(db, None, flat_values())
    with pytest.raises(ValidationError) as refused:
        properties.save(db, None, flat_values(Abbreviation='garten5-WE4'))
    assert refused.value.field == 'ParentID' and 'Garten5' in refused.value.message
    assert db.val('SELECT COUNT(*) FROM Properties') == 2
    second = properties.save(db, None, flat_values(Abbreviation='Garten5-WE4', ParentID=properties.get(db, first)['ParentID']))
    assert properties.get(db, second)['ParentID'] == properties.get(db, first)['ParentID']


def test_a_taken_abbreviation_is_not_used_for_the_building(db):
    for taken in ('gartenweg5', 'WE3-Haus'):
        properties.save(db, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': taken,
                                   'LandArea': 500.0, 'LivingArea': 120.0, 'Country': 'Deutschland', 'IsActive': 1})
    unit = properties.save(db, None, flat_values(Abbreviation='WE3'))
    assert building_of(db, unit)['Abbreviation'] == 'WE3-Haus2'
    names = [row['Abbreviation'].lower() for row in db.q('SELECT Abbreviation FROM Properties')]
    assert len(names) == len(set(names)) == 4


def test_the_sum_of_shares_falls_back_to_the_usual_one(db):
    unit = properties.save(db, None, flat_values(ShareTotal=None))
    assert building_of(db, unit)['ShareTotal'] == 10000


def test_missing_names_what_a_whole_object_lacks(db):
    unit = properties.save(db, None, flat_values())
    building = building_of(db, unit)
    assert properties.missing(building) == 'Es fehlen noch: Grundstücksfläche, Wohnfläche.'
    assert properties.missing(properties.get(db, unit)) == '', 'a unit needs neither'
    land = properties.save(db, None, {'OwnershipType': 'Sole', 'ObjectType': 'Land', 'Abbreviation': 'Wiese',
                                      'LandArea': 900.0, 'Country': 'Deutschland', 'IsActive': 1})
    assert properties.missing(properties.get(db, land)) == ''


def test_a_failing_flat_leaves_no_building_behind(db):
    with pytest.raises(ValidationError):
        properties.save(db, None, flat_values(Share=0))
    with pytest.raises(ValidationError):
        properties.save(db, None, flat_values(LivingArea=-1.0))
    assert db.val('SELECT COUNT(*) FROM Properties') == 0
