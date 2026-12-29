# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""A whole stock entered through the forms, and what must have come out of it.

``uimmo.demo.walk`` signs in and fills in form after form: a house with a shop, three rented
flats and one the owners live in; four flats in three condominiums whose managers each write
their statement differently; the bank statement, the papers, every booking, the statements
to the tenants. The run stops by itself when a form refuses what it should take. These tests
look at the result and compare it with the figures the papers were made from
(``uimmo.demo.walk_papers``) - never with what the app computed.
"""
import contextlib
from fractions import Fraction
from types import SimpleNamespace

import pytest

from tests.test_web_pages import markup_problems
from tests.web_client import Client
from uimmo import config, files, money, receipts, system
from uimmo.billing import settlement
from uimmo.db import open_client
from uimmo.demo import walk, walk_papers as world
from uimmo.receipts import text

PASSWORD = 'walk-through-2025'
HOUSE_TOTAL = sum(cents for invoice in world.INVOICES.values() for _, cents in invoice['lines'])


@pytest.fixture(scope='module')
def done(tmp_path_factory):
    """The run, once for all tests of this module (the better part of a minute)."""
    root = tmp_path_factory.mktemp('walk') / 'data'
    before = config.data_root()
    config.set_data_root(root)
    system._failures.clear()
    system.init()
    user = system.create_user('walker', PASSWORD, 'Walker', is_admin=True)
    client = system.create_client('Durchlauf')
    system.set_grant(user, client, 'write')
    result = walk.run('walker', PASSWORD, 'Durchlauf')
    yield SimpleNamespace(walk=result, client=client, root=root, ids=result.ids)
    config.set_data_root(before)


@pytest.fixture(autouse=True)
def data_root(done):
    """Instead of a fresh data directory per test: all tests here look at the stock of the run."""
    before = config.data_root()
    config.set_data_root(done.root)
    yield done.root
    config.set_data_root(before)


@pytest.fixture
def db(done):
    with contextlib.closing(open_client(done.client, 'test')) as database:
        yield database


@pytest.fixture
def computed(done, db):
    return {key: settlement.compute(db, number) for key, number in done.ids['settlement'].items()}


def rows_of(result, unit: str) -> list:
    return [row for row in result['rows'] if row['unit']['Abbreviation'] == unit]


def line(row, label: str):
    return next((entry['share'] for entry in row['lines'] if entry['item']['Label'] == label), None)


def near(cents: int, exact) -> bool:
    """A share that the largest-remainder method may have moved by a cent."""
    return abs(cents - exact) < 1


# ── the run itself ───────────────────────────────────────────────────────────

def test_the_run_went_through_every_step(done):
    stats = done.walk.stats
    assert stats['movements'] == len(world.movements()) == 290
    assert stats['papers'] == 7 + 3 * len(world.UNIT_WEG)
    assert stats['letters'] == 9 and stats['forms'] > 300


def test_no_safe_suggestion_was_wrong(done):
    assert done.walk.stats['safe_wrong'] == 0, done.walk.findings


def test_most_movements_were_booked_by_suggestion(done):
    stats = done.walk.stats
    assert stats['booked_safe'] + stats['booked_offer'] + stats['booked_by_hand'] == 290
    assert stats['booked_safe'] >= 275
    assert stats['booked_by_hand'] <= 4, 'first payments to a new payee and the split water bill'


def test_every_field_of_the_papers_was_read_right(done):
    stats = done.walk.stats
    assert (stats['fields_wrong'], stats['fields_empty']) == (0, 0), done.walk.findings
    assert stats['fields_right'] >= 90


def test_the_written_contracts_filled_the_forms_of_their_leases(done):
    """Three contracts, each written another way: what the form of the new lease showed was right."""
    stats = done.walk.stats
    assert stats['contracts'] == len(world.CONTRACTS) == 3
    assert (stats['contract_wrong'], stats['contract_empty']) == (0, 0), done.walk.findings
    assert stats['contract_right'] == 30


@pytest.mark.parametrize('key', sorted(world.CONTRACTS))
def test_a_contract_hangs_on_its_lease_and_is_no_bill(done, db, key):
    lease = db.get('Leases', done.ids['lease'][key])
    assert lease['DepositCents'] == world.CONTRACTS[key]['deposit']
    document = db.one("SELECT d.* FROM Documents d JOIN DocumentLinks l ON l.DocumentID = d.ID WHERE l.EntityType = 'Lease' "
                      'AND l.EntityID = ?', (lease['ID'],))
    assert document['DocumentTypes'] == 'lease'
    assert (document['AmountCents'], document['CostTypeID'], document['LaborCents']) == (None, None, 0)
    assert receipts.lease_documents(db) == []                         # none is offered a second time


def test_the_stored_files_are_named_by_what_they_are(done, db):
    """A look into the folder must tell the papers apart without the app."""
    names = {row['FileName'] for row in db.q('SELECT FileName FROM Documents')}
    tenant = world.CONTACTS[world.LEASES['we5']['tenants'][0]]['LastName']
    assert any(f' - Esche8-WE5 - Mietvertrag {tenant} - ' in name for name in names), sorted(names)
    assert any(' - Birke12-WE2 - Wirtschaftsplan Hausverwaltung Kranich GmbH - ' in name for name in names), sorted(names)
    assert not [name for name in names if len(name.split(' - ')) < 4], 'a name of nothing but date, object and number'


def test_every_movement_carries_the_booking_it_needs(done, db):
    code = {row['ID']: row['Code'] for row in db.q('SELECT ID, Code FROM CostTypes')}
    name = {row['ID']: row['Abbreviation'] for row in db.q('SELECT ID, Abbreviation FROM Properties')}
    assert db.val("SELECT COUNT(*) FROM BankTransactions WHERE Status <> 'booked'") == 0
    for movement in world.movements():
        tx = db.one('SELECT ID, AmountCents FROM BankTransactions WHERE Purpose = ?', (movement['Purpose'],))
        booked = sorted((code[b['CostTypeID']], name.get(b['PropertyID']), b['AmountCents'])
                        for b in db.q('SELECT * FROM Bookings WHERE TransactionID = ?', (tx['ID'],)))
        wanted = sorted((code[entry['cost_type']], name[entry['property']], entry['amount'])
                        for entry in done.walk.right_lines(movement['Is']))
        assert booked == wanted, movement['Purpose']
        assert sum(amount for _, _, amount in booked) == tx['AmountCents']


def test_the_second_flat_of_a_house_did_not_get_a_second_house(db):
    tops = [row['Abbreviation'] for row in db.q('SELECT Abbreviation FROM Properties WHERE ParentID IS NULL ORDER BY ID')]
    assert tops == ['Ahorn7', 'Birke12', 'Kastanie3', 'Esche8']
    assert db.val("SELECT COUNT(*) FROM Properties WHERE ParentID = (SELECT ID FROM Properties WHERE Abbreviation = 'Birke12')") == 2


# ── the house the owners have alone ──────────────────────────────────────────

def test_the_house_spreads_every_cent(computed):
    house = computed['Ahorn7']
    assert house['total_cents'] == HOUSE_TOTAL == 700855
    assert house['tenant_cents'] + house['own_use_cents'] + house['vacancy_cents'] == HOUSE_TOTAL
    assert house['warnings'] == []


def test_the_shop_takes_part_with_its_usable_area(computed):
    """Land tax goes by living and usable area: 85 of 405 square metres."""
    shop = rows_of(computed['Ahorn7'], 'Ahorn7-Laden')[0]
    assert near(line(shop, 'Grundsteuer').cents, Fraction(128400 * 85, 405))
    assert line(shop, 'Grundsteuer').total_basis == 405


def test_the_flat_with_its_own_entrance_pays_no_staircase_no_garden_no_light(computed):
    flat = rows_of(computed['Ahorn7'], 'Ahorn7-EG')[0]
    labels = {entry['item']['Label'] for entry in flat['lines']}
    assert not labels & {'Gebäudereinigung', 'Gartenpflege', 'Beleuchtung / Allgemeinstrom'}
    assert {'Grundsteuer', 'Wasserversorgung', 'Entwässerung', 'Müllbeseitigung', 'Schornsteinreinigung'} <= labels
    assert near(line(flat, 'Grundsteuer').cents, Fraction(128400 * 60, 405))


def test_the_others_share_what_the_flat_is_left_out_of(computed):
    """Cleaning: without the ground floor flat and the shop 260 square metres remain."""
    first = rows_of(computed['Ahorn7'], 'Ahorn7-OG1')[0]
    cleaning = line(first, 'Gebäudereinigung')
    assert (cleaning.total_basis, cleaning.cents) == (260, 156000 * 95 // 260)
    assert line(first, 'Gartenpflege').total_basis == 345
    assert line(rows_of(computed['Ahorn7'], 'Ahorn7-Laden')[0], 'Gebäudereinigung') is None
    assert line(rows_of(computed['Ahorn7'], 'Ahorn7-Laden')[0], 'Gartenpflege') is not None


def test_water_goes_by_the_meters(computed):
    first = rows_of(computed['Ahorn7'], 'Ahorn7-OG1')[0]
    assert near(line(first, 'Wasserversorgung').cents, Fraction(98640 * 162, 392))
    assert line(first, 'Wasserversorgung').total_basis == 392


def test_the_flat_the_owners_live_in_stays_with_them(done, db, computed):
    own = rows_of(computed['Ahorn7'], 'Ahorn7-DG')
    assert len(own) == 1 and own[0]['own_use'] and own[0]['tenants'].startswith('Eigennutzung (')
    assert own[0]['cost_cents'] == computed['Ahorn7']['own_use_cents'] > 100000
    stored = db.one('SELECT * FROM SettlementResults WHERE SettlementID = ? AND UnitID = ?',
                    (done.ids['settlement']['Ahorn7'], done.ids['property']['Ahorn7-DG']))
    assert stored['DocumentID'] is None and stored['AdvanceCents'] == 0


def test_a_change_of_tenants_divides_the_flat_by_days(computed):
    lang, empty, kovac = rows_of(computed['Ahorn7'], 'Ahorn7-OG2')
    assert (lang['slot'].days, empty['slot'].days, kovac['slot'].days) == (181, 31, 153)
    assert empty['lease'] is None and empty['cost_cents'] == computed['Ahorn7']['vacancy_cents'] > 0
    tax = [line(row, 'Grundsteuer').cents for row in (lang, empty, kovac)]
    assert near(sum(tax), Fraction(128400 * 95, 405)) or abs(sum(tax) - 128400 * 95 / 405) <= 1
    assert line(empty, 'Wasserversorgung') is None, 'an empty flat uses no water'
    assert near(line(lang, 'Wasserversorgung').cents, Fraction(98640 * 48, 392))


def test_each_tenant_of_the_house_got_a_letter_with_his_figures(done, db, computed):
    results = [dict(r) for r in db.q('SELECT * FROM SettlementResults WHERE SettlementID = ? AND DocumentID IS NOT NULL',
                                     (done.ids['settlement']['Ahorn7'],))]
    assert len(results) == 5
    flat = rows_of(computed['Ahorn7'], 'Ahorn7-EG')[0]
    stored = next(r for r in results if r['UnitID'] == done.ids['property']['Ahorn7-EG'])
    content, _, _ = text.extract(files.path_of(db, 'Documents', db.get('Documents', stored['DocumentID'])).read_bytes(),
                                 'application/pdf')
    assert 'Demir' in content and 'Guthaben' in content
    assert 'Gebäudereinigung' not in content and 'Grundsteuer' in content
    assert stored['BalanceCents'] == flat['cost_cents'] - 12 * world.LEASES['eg']['advance'] < 0


def test_the_new_advance_is_a_twelfth_of_what_the_letter_says(done, db):
    """In whole euros, for everybody who still lives there, and just as it stands in the letter. Who came in August pays what
    the flat costs in a year, not in five months."""
    entered = 0
    results = db.q('SELECT r.*, s.NewAdvanceFrom FROM SettlementResults r JOIN Settlements s ON s.ID = r.SettlementID WHERE r.DocumentID IS NOT NULL')
    for result in map(dict, results):
        rents = db.q('SELECT * FROM LeaseTerms WHERE LeaseID = ? ORDER BY ValidFrom', (result['LeaseID'],))
        if result['OccupiedTo'] < walk.PERIOD[1]:
            assert len(rents) == 1, 'who has moved out gets no new advance'
            continue
        agreed, euros = rents[0], int(Fraction(result['CostCents'] * 365, result['Days'] * 1200) + Fraction(1, 2))
        advances = [sum(rent[name] for name in ('OperatingAdvanceCents', 'HeatingAdvanceCents')) for rent in rents]
        if euros * 100 == advances[0]:
            assert len(rents) == 1
            continue
        assert advances[1:] == [euros * 100] and rents[1]['ColdRentCents'] == agreed['ColdRentCents'], (result, advances)
        assert (rents[1]['ValidFrom'], rents[1]['DocumentID']) == (result['NewAdvanceFrom'], result['DocumentID'])
        content, _, _ = text.extract(files.path_of(db, 'Documents', db.get('Documents', result['DocumentID'])).read_bytes(), 'application/pdf')
        assert f'monatlich {money.fmt(agreed["ColdRentCents"] + euros * 100)}' in ' '.join(content.split())
        entered += 1
    assert entered == done.walk.stats['advances'] >= 7


# ── the flats in the condominiums ────────────────────────────────────────────

@pytest.mark.parametrize('unit', list(world.UNIT_WEG))
def test_a_flat_carries_what_its_manager_says_can_be_passed_on(done, db, computed, unit):
    weg = world.UNIT_WEG[unit]
    row = rows_of(computed[weg], unit)[0]
    taken = {entry['item']['Label']: entry['share'].cents for entry in row['lines'] if entry['item']['DocumentID']}
    assert taken == world.passed_on(unit)
    assert all(entry['item']['DocumentID'] == done.ids['document'][f'statement:{unit}']
               for entry in row['lines'] if entry['item']['DocumentID'])
    left_out = [item['AmountCents'] for item in computed[weg]['items'] if not item['IsIncluded'] and item['UnitAbbreviation'] == unit]
    assert sum(taken.values()) + sum(left_out) == world.statement_totals(unit)['allocatable']


def test_the_cable_its_manager_still_passes_on_is_left_out(db, computed):
    """Lerche counts it as before July 2024. The draft said so, and the run took the tick away."""
    out = [(item['Label'], item['AmountCents'], item['BetrKVNo']) for item in computed['Kastanie3']['items'] if not item['IsIncluded']]
    assert out == [('Kabelanschluss', 18000, 15)]
    assert [settlement.cable_fees(db, one) for one in computed.values()] == [[]] * len(computed)
    assert not [item for key, one in computed.items() for item in one['items'] if not item['IsIncluded'] and key != 'Kastanie3']


@pytest.mark.parametrize('unit', list(world.UNIT_WEG))
def test_the_land_tax_comes_from_the_owners_own_booking(computed, unit):
    """No manager knows it; it was paid to the town and booked to the flat."""
    weg = world.UNIT_WEG[unit]
    row = rows_of(computed[weg], unit)[0]
    tax = world.WEGS[weg]['units'][unit]['tax']
    own = [entry for entry in row['lines'] if not entry['item']['DocumentID']]
    assert [(entry['item']['Label'], entry['share'].cents) for entry in own] == [('Grundsteuer', tax)]
    assert row['cost_cents'] == sum(world.passed_on(unit).values()) + tax
    assert computed[weg]['hints'] == []


def test_nothing_that_cannot_be_passed_on_reached_a_tenant(db):
    labels = {row['Label'] for row in db.q('SELECT Label FROM SettlementItems WHERE DocumentID IS NOT NULL')}
    assert labels and not {label for label in labels if any(
        word in label for word in ('Verwalter', 'Instand', 'Reparatur', 'Rücklage', 'Konto', 'Bank'))}


def test_a_part_that_can_be_passed_on_is_taken_as_that_part(computed):
    """Lerche passes on 80 percent of the caretaker."""
    row = rows_of(computed['Kastanie3'], 'Kastanie3-WE11')[0]
    entry = next(e for e in world.statement_lines('Kastanie3-WE11') if e['label'] == 'Hausmeister')
    assert entry['allocatable'] < entry['share']
    assert line(row, 'Hausmeister').cents == entry['allocatable'] == 49152


def test_two_flats_in_one_house_are_settled_each_for_itself(computed):
    house = computed['Birke12']
    second, fourth = rows_of(house, 'Birke12-WE2')[0], rows_of(house, 'Birke12-WE4')[0]
    assert second['lease']['Tenants'] != fourth['lease']['Tenants']
    assert second['cost_cents'] != fourth['cost_cents']
    assert house['total_cents'] == second['cost_cents'] + fourth['cost_cents']
    assert second['balance_cents'] == second['cost_cents'] - 12 * world.LEASES['we2']['advance']


def test_the_letter_of_a_flat_names_the_cost_of_the_house_and_the_key(done, db):
    result = db.one('SELECT * FROM SettlementResults WHERE SettlementID = ? AND UnitID = ?',
                    (done.ids['settlement']['Birke12'], done.ids['property']['Birke12-WE2']))
    content, _, _ = text.extract(files.path_of(db, 'Documents', db.get('Documents', result['DocumentID'])).read_bytes(),
                                 'application/pdf')
    flat = ' '.join(content.split())
    assert 'Gebäudeversicherung 2.860,00 € MEA 210 von 1.000 600,60 €' in flat
    assert 'Grundsteuer (Birke12-WE2) 218,40 € direkt 218,40 €' in flat and 'Frau Nora Feld' in flat


def test_where_the_paper_names_no_cost_of_the_house_none_is_stored(db, done):
    """Sperber lists only the owner's shares."""
    rows = db.q('SELECT SourceTotalCents FROM SettlementItems WHERE DocumentID = ?',
                (done.ids['document']['statement:Esche8-WE5'],))
    assert rows and all(row['SourceTotalCents'] is None for row in rows)


@pytest.mark.parametrize('unit', list(world.UNIT_WEG))
def test_the_budget_tells_the_new_house_money(done, db, unit):
    weg = world.WEGS[world.UNIT_WEG[unit]]
    found = receipts.statement_of(db, db.get('Documents', done.ids['document'][f'budget:{unit}']))
    assert (found.monthly_cents, found.monthly_from) == (weg['units'][unit]['new'], weg['new_from'])
    assert found.sums_ok is True and found.allocatable_cents == world.statement_totals(unit)['allocatable']


# ── the pages of the stock ───────────────────────────────────────────────────

def test_the_pages_of_the_stock_open_and_keep_the_content_security_policy(done):
    browser = Client()
    assert browser.login('walker', PASSWORD).status == 303
    ids = done.ids
    statement = ids['document']['statement:Kastanie3-WE11']
    pages = ['/', '/properties', f"/properties?id={ids['property']['Birke12']}", f"/leases?id={ids['lease']['dg']}",
             f"/masterdata/keys?property={ids['property']['Ahorn7']}", f"/settlements?id={ids['settlement']['Ahorn7']}",
             f"/settlements?id={ids['settlement']['Kastanie3']}", f'/documents?id={statement}&year=all',
             f"/documents?id={ids['document']['budget:Esche8-WE5']}&year=all", '/transactions?year=all&status=']
    for address in pages:
        response = browser.get(address)
        assert response.status == 200, address
        assert markup_problems(response.text) == [], address
    keys = browser.get(f"/masterdata/keys?property={ids['property']['Ahorn7']}").text
    assert 'Nimmt nicht teil' in keys and keys.count(' checked') >= 4
    paper = browser.get(f'/documents?id={statement}&year=all').text
    assert 'Die Summen des Papiers stimmen mit den gelesenen Zeilen überein.' in paper
    assert 'Eigennutzung' in browser.get(f"/settlements?id={ids['settlement']['Ahorn7']}").text
