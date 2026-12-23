# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Dates of a lease that can hardly be right: what gives them away, what is asked, and the two answers.

The house is that of ``moving_house``: flat 2 from 10 February to 14 July 2025, flat 3 from 14 July on."""
import json

import pytest

from tests.moving_house import build
from tests.test_tenant_payments_page import opened, text_of
from tests.web_client import clean_state, flash, reader, rows, site, value, writer  # noqa: F401
from uimmo import files, lease_dates, leases, properties, tenancies
from uimmo.errors import ValidationError


@pytest.fixture
def house(db):
    return db, build(db)


def paper(db, lease_id, day, *, name='vertrag.pdf', read=None, uploaded='2026-08-01 10:00:00', types='lease', **values) -> int:
    """A tenancy agreement of that day, put to a lease."""
    document, _ = files.store(db, 'Documents', name, f'%PDF-1.4 {name} {day} {lease_id}'.encode(), links=[('Lease', lease_id)] if lease_id else [],
                              values={'DocumentTypes': types, 'DocumentDate': day, 'Description': 'Mietvertrag', 'Status': 'confirmed', **values})
    db.execute('UPDATE Documents SET UploadedAt = ?, Reading = ? WHERE ID = ?',
               (uploaded, json.dumps({'fields': {'date': {'value': read, 'quote': 'Ort, den …'}}}) if read else '', document))
    return document


def asked(db) -> dict:
    """``{lease ID: (column, meant)}``"""
    return {lease_id: (question.column, question.meant) for lease_id, question in lease_dates.questions(db).items()}


# ── the other lease of the same people ───────────────────────────────────────

def test_right_dates_ask_nothing(house):
    db, ids = house
    assert lease_dates.slips(db) == [] and lease_dates.questions(db) == {}
    paper(db, ids['old'], '2025-01-20')
    paper(db, ids['new'], '2025-07-01')
    assert lease_dates.questions(db) == {}


def test_a_year_typed_wrong_is_named(house):
    """The lease of flat 3 begins a year too early: then the tenants had two flats at once, and nobody moved."""
    db, ids = house
    db.update('Leases', ids['new'], {'StartDate': '2024-07-14'})
    slip, = lease_dates.slips(db)
    assert (slip['Earlier']['ID'], slip['Later']['ID']) == (ids['old'], ids['new'])
    assert slip['Fixes'] == [(ids['new'], 'StartDate', '2025-07-14')]
    assert tenancies.Ledger(db).chain(ids['new']) == [ids['new']]
    assert asked(db) == {ids['new']: ('StartDate', '2025-07-14')} and lease_dates.questions(db)[ids['new']].other['ID'] == ids['old']


def test_an_end_typed_wrong_leaves_two_explanations(house):
    db, ids = house
    db.update('Leases', ids['old'], {'EndDate': '2026-07-14'})
    slip, = lease_dates.slips(db)
    assert slip['Fixes'] == [(ids['new'], 'StartDate', '2026-07-14'), (ids['old'], 'EndDate', '2025-07-14')]
    assert asked(db) == {ids['new']: ('StartDate', '2026-07-14'), ids['old']: ('EndDate', '2025-07-14')}


def test_a_contract_that_fits_leaves_one_of_them(house):
    db, ids = house
    db.update('Leases', ids['old'], {'EndDate': '2026-07-14'})
    paper(db, ids['new'], '2025-07-01')
    assert asked(db) == {ids['old']: ('EndDate', '2025-07-14')}, 'the start of flat 3 is that of its contract'


def test_a_start_a_year_too_late_is_a_slip_as_well(house):
    db, ids = house
    db.update('Leases', ids['new'], {'StartDate': '2026-07-14'})
    slip, = lease_dates.slips(db)
    assert slip['Fixes'] == [(ids['new'], 'StartDate', '2025-07-14'), (ids['old'], 'EndDate', '2026-07-14')]


def test_two_flats_at_the_same_time_are_no_slip(house):
    """Somebody may well rent two flats, one of them for their parents."""
    db, ids = house
    db.update('Leases', ids['new'], {'StartDate': '2025-03-01'})
    assert lease_dates.questions(db) == {}


def test_who_pays_for_both_flats_has_both(house, cost):
    db, ids = house
    db.update('Leases', ids['new'], {'StartDate': '2024-07-14'})
    for flat in ('old', 'new'):
        db.insert('Bookings', {'BookingDate': '2025-03-03', 'AmountCents': 61000, 'CostTypeID': cost('MIETE'), 'LeaseID': ids[flat],
                               'PropertyID': leases.get(db, ids[flat])['PropertyID'], 'Text': 'Miete', 'CreatedAt': '2025-03-03 10:00:00'})
    assert lease_dates.questions(db) == {}


# ── the contract ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize('start, signed, meant', [
    ('2023-05-09', '2024-04-30', '2024-05-09'),         # the year typed wrong
    ('2025-04-01', '2026-01-20', '2026-04-01'), ('2025-12-31', '2026-12-31', '2026-12-31'),
    ('2024-02-29', '2025-02-20', '2025-02-28'),
    ('2025-05-09', '2024-04-30', '2024-05-09'),         # or a year ahead
    ('2020-05-01', '2024-04-30', None)])                # signed long after the start: asked, but nobody knows more
def test_a_start_that_does_not_go_with_its_contract(house, start, signed, meant):
    db, ids = house
    db.update('Leases', ids['couple'], {'StartDate': start})
    paper(db, ids['couple'], signed)
    assert asked(db) == {ids['couple']: ('StartDate', meant)} and lease_dates.questions(db)[ids['couple']].signed == signed


@pytest.mark.parametrize('start, signed', [
    ('2024-06-01', '2024-04-30'), ('2024-04-15', '2024-04-30'), ('2024-04-01', '2024-04-30'),      # signed when they had moved in
    ('2024-12-01', '2024-04-30'), ('2025-03-01', '2024-04-30')])                                   # a flat that is still being built
def test_a_start_that_goes_with_it(house, start, signed):
    db, ids = house
    db.update('Leases', ids['couple'], {'StartDate': start})
    paper(db, ids['couple'], signed)
    assert lease_dates.questions(db) == {}


@pytest.mark.parametrize('start, expected', [
    ('2023-04-30', '2024-04-30'), ('2023-05-04', '2024-05-04'), ('2023-06-15', None), ('2020-04-30', None)])
def test_the_date_in_the_name_of_a_file_may_be_that_of_the_scan(house, start, expected):
    """Only a year to the day, or nearly, says something then."""
    db, ids = house
    db.update('Leases', ids['couple'], {'StartDate': start})
    paper(db, ids['couple'], '2024-04-30', name='20240430 Vertrag.pdf')
    assert asked(db) == ({ids['couple']: ('StartDate', expected)} if expected else {})


def test_the_day_of_the_upload_is_no_day_of_a_contract(house):
    db, ids = house
    db.update('Leases', ids['couple'], {'StartDate': '2025-08-01'})
    document = paper(db, ids['couple'], '2026-08-01')
    assert lease_dates.questions(db) == {}
    db.update('Documents', document, {'Reading': json.dumps({'fields': {'date': {'value': '2026-08-01', 'quote': 'Ort, den 1.8.2026'}}})})
    assert asked(db) == {ids['couple']: ('StartDate', '2026-08-01')}, 'unless it is the day it was signed'


def test_only_the_first_contract_counts(house):
    """An amendment comes later, and no other paper is a contract."""
    db, ids = house
    paper(db, ids['couple'], '2023-12-01')
    paper(db, ids['couple'], '2026-01-10', name='nachtrag.pdf')
    paper(db, ids['couple'], '2026-01-10', name='protokoll.pdf', types='handover')
    assert lease_dates.questions(db) == {}


def test_the_contract_and_the_move_say_the_same(house):
    db, ids = house
    db.update('Leases', ids['new'], {'StartDate': '2024-07-14'})
    paper(db, ids['new'], '2025-07-01')
    question, = lease_dates.questions(db).values()
    assert (question.lease['ID'], question.meant, question.signed, question.other['ID']) == (ids['new'], '2025-07-14', '2025-07-01', ids['old'])


def test_an_owner_in_their_own_flat_is_not_asked(house):
    db, ids = house
    db.update('Leases', ids['couple'], {'StartDate': '2020-01-01', 'IsOwnUse': 1})
    paper(db, ids['couple'], '2021-01-01')
    assert lease_dates.questions(db) == {}


# ── the answers ──────────────────────────────────────────────────────────────

def test_the_date_is_put_right_with_all_that_hangs_on_it(house):
    db, ids = house
    db.update('Leases', ids['new'], {'StartDate': '2024-07-14', 'Reference': 'MV-3', 'Notes': 'Keller 7'})
    db.execute("UPDATE LeaseTerms SET ValidFrom = '2024-07-14' WHERE LeaseID = ?", (ids['new'],))
    document = paper(db, ids['new'], '2025-07-01', PeriodFrom='2024-07-14')
    lease_dates.put_right(db, ids['new'], '2025-07-14')
    lease = leases.get(db, ids['new'])
    assert [lease[name] for name in ('StartDate', 'EndDate', 'DepositCents', 'Reference', 'Notes')] \
        == ['2025-07-14', None, 125000, 'MV-3', 'Keller 7']
    assert [tenant['ID'] for tenant in leases.tenants(db, ids['new'])] == [ids['tarek'], ids['mona']]
    assert [term['ValidFrom'] for term in leases.terms(db, ids['new'])] == ['2025-07-14']
    assert db.get('Documents', document)['PeriodFrom'] == '2025-07-14', 'the paper was filed with the same wrong day'
    assert lease_dates.questions(db) == {} and tenancies.Ledger(db).chain(ids['new']) == [ids['old'], ids['new']]


def test_a_paper_with_a_period_of_its_own_keeps_it(house):
    db, ids = house
    document = paper(db, ids['new'], '2025-07-01', PeriodFrom='2025-08-01')
    leases.put_right(db, ids['new'], 'StartDate', '2025-07-20')
    assert db.get('Documents', document)['PeriodFrom'] == '2025-08-01'


@pytest.mark.parametrize('day', ['2025-07-15', '', None, 'x'])
def test_only_the_date_that_was_asked_for_is_taken(house, day):
    db, ids = house
    db.update('Leases', ids['new'], {'StartDate': '2024-07-14'})
    with pytest.raises(ValidationError, match='hat sich etwas geändert'):
        lease_dates.put_right(db, ids['new'], day)
    assert leases.get(db, ids['new'])['StartDate'] == '2024-07-14'


def test_what_is_right_is_not_asked_again(house):
    db, ids = house
    db.update('Leases', ids['new'], {'StartDate': '2024-07-14'})
    lease_dates.confirm(db, ids['new'])
    assert lease_dates.questions(db) == {}
    db.update('Leases', ids['new'], {'StartDate': '2024-07-20'})
    assert asked(db) == {ids['new']: ('StartDate', '2025-07-20')}, 'another date is another question'


def test_one_answer_leaves_the_other_question(house):
    """The start of flat 3 is right, so the end of flat 2 is not."""
    db, ids = house
    db.update('Leases', ids['old'], {'EndDate': '2026-07-14'})
    lease_dates.confirm(db, ids['new'])
    assert asked(db) == {ids['old']: ('EndDate', '2025-07-14')}


# ── on the pages ─────────────────────────────────────────────────────────────

@pytest.fixture
def stock(site):
    """The lease of flat 3 was entered a year too early, and its contract is of the right year."""
    with opened(site.a) as db_:
        ids = build(db_)
        db_.update('Leases', ids['new'], {'StartDate': '2024-07-14'})
        db_.execute("UPDATE LeaseTerms SET ValidFrom = '2024-07-14' WHERE LeaseID = ?", (ids['new'],))
        ids['paper'] = paper(db_, ids['new'], '2025-07-01')
    ids['client'] = site.a
    return ids


QUESTION = ('Stimmt der Mietbeginn? Für Ufer9-WE3 ist der Mietbeginn 14.07.2024 eingetragen. Der Mietvertrag ist vom 01.07.2025. '
            'Der Vertrag derselben Mieter für Ufer9-WE2 endet am 14.07.2025. Ist der 14.07.2025 gemeint?')


def test_the_lease_asks_and_the_list_points_to_it(writer, stock):
    page = writer.get(f"/leases?id={stock['new']}&year=all").text
    assert QUESTION in text_of(page) and 'Mietbeginn auf 14.07.2025 ändern Mietbeginn stimmt so' in text_of(page)
    assert text_of(page).count('Datum prüfen') == 1
    assert 'Stimmt der Mietbeginn?' not in text_of(writer.get(f"/leases?id={stock['old']}&year=all").text)
    assert '1 Mietverträge mit einem fraglichen Datum' in text_of(writer.get('/').text)
    assert QUESTION in text_of(writer.get(f"/leases/payments?id={stock['old']}").text), 'their payments depend on it'


def test_one_click_puts_it_right(writer, stock):
    back = f"/leases?id={stock['new']}"
    answer = writer.post('/leases/dates', {'lease': stock['new'], 'date': '2025-07-14', 'back': back})
    assert answer.header('Location') == back
    page = writer.get(back)
    assert flash(page)[0] == 'Gespeichert. Eingetragen ist jetzt der 14.07.2025.'
    assert 'Stimmt der Mietbeginn?' not in text_of(page.text) and 'Umgezogen aus Ufer9-WE2' in text_of(page.text)
    assert 'fraglichen Datum' not in writer.get('/').text


def test_the_other_click_leaves_it(writer, stock):
    writer.post('/leases/dates', {'lease': stock['new'], 'back': '/leases'})
    assert value(stock['client'], 'SELECT StartDate FROM Leases WHERE ID = ?', (stock['new'],)) == '2024-07-14'
    assert 'Stimmt der Mietbeginn?' not in text_of(writer.get(f"/leases?id={stock['new']}&year=all").text)


def test_answers_that_do_not_fit(writer, reader, stock):
    assert writer.post('/leases/dates', {'lease': 4711}).status == 404
    assert writer.post('/leases/dates', {'lease': 4711, 'date': '2025-07-14'}).status == 404
    answer = writer.post('/leases/dates', {'lease': stock['new'], 'date': '2023-01-01', 'back': f"/leases?id={stock['new']}"})
    assert 'hat sich etwas geändert' in flash(writer.get(answer.header('Location')))[0]
    assert reader.post('/leases/dates', {'lease': stock['new'], 'date': '2025-07-14'}).status == 403
    page = reader.get(f"/leases?id={stock['new']}&year=all").text
    assert QUESTION in text_of(page) and '/leases/dates' not in page
    assert value(stock['client'], 'SELECT StartDate FROM Leases WHERE ID = ?', (stock['new'],)) == '2024-07-14'


def test_a_new_lease_is_asked_about_while_it_is_made(writer, stock):
    """The start stands below its field in the form, and after saving on the page of the lease."""
    with opened(stock['client']) as db_:
        unit = properties.save(db_, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': stock['house'],
                                           'Abbreviation': 'Ufer9-WE4', 'LivingArea': 40.0, 'Share': 50, 'IsActive': 1})
        document = paper(db_, None, '2025-10-20', PeriodFrom='2024-11-01', PropertyID=unit, ContactID=stock['ruth'])
    page = text_of(writer.get(f'/leases?document={document}').text)
    assert 'Der Mietvertrag ist vom 20.10.2025. Ist der 01.11.2025 gemeint?' in page
    form = {'document': document, 'PropertyID': unit, 'Tenant1': stock['ruth'], 'StartDate': '2024-11-01', 'ColdRentCents': '400,00', 'Persons': '1'}
    answer = writer.post('/leases/save', form)
    page = writer.get(answer.header('Location') + '&year=all')
    assert 'Bitte noch ein Datum prüfen.' in flash(page)[0]
    assert 'Für Ufer9-WE4 ist der Mietbeginn 01.11.2024 eingetragen.' in text_of(page.text)


def test_the_account_of_a_lease_that_ended_shows_its_last_year(writer, site):
    with opened(site.a) as db_:
        ids = build(db_)
        db_.update('Leases', ids['new'], {'StartDate': '2025-07-14', 'EndDate': '2025-12-31'})
    assert 'Mieterkonto 2025' in text_of(writer.get(f"/leases?id={ids['new']}&year=all").text)
    assert 'Mieterkonto 2024' in text_of(writer.get(f"/leases?id={ids['new']}&year=2024").text), 'unless another one is chosen'


def test_the_day_of_the_move_is_explained(writer, site):
    with opened(site.a) as db_:
        ids = build(db_)
    assert 'Der Umzugstag 14.07.2025 zählt schon für die neue Wohnung.' in text_of(writer.get(f"/leases?id={ids['old']}&year=2025").text)
    assert 'Umzugstag' not in text_of(writer.get(f"/leases?id={ids['new']}&year=2025").text)
