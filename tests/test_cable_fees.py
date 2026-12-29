# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Monthly fees for cable television and internet in an operating cost statement.

They were operating costs up to June 2024 (section 2 no. 15 of the Betriebskostenverordnung). The cost type for them is still
there, because power, the check of an aerial and the charge for fibre go on. So a statement says when it charges tenants for the
time after that day, and it says nothing where there is nothing to look at. All amounts are made up.
"""
import contextlib
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.test_new_advance import House
from tests.test_new_advance_page import browser, notes  # noqa: F401
from tests.test_web_pages import markup_problems
from tests.web_client import clean_state, reader, site, writer  # noqa: F401
from uimmo import bulk, files
from uimmo.billing import settlement
from uimmo.db import open_client
from uimmo.demo.browser import Page

FEE, CABLE = 3990, 'Antenne / Breitband'
SAID = 'Monatliche Gebühren für Kabel, Fernsehen und Internet sind seit Juli 2024 keine Betriebskosten mehr (§ 2 Nr. 15 BetrKV).'
STAYS = ('Betriebsstrom, Prüfung der Antenne und Glasfaserbereitstellungsentgelt bleiben umlagefähig; heißt der Posten so, entfällt dieser '
         'Hinweis.')


def pay(house, day: str, code: str = 'ANTENNE', cents: int = FEE, place: int = None, period: tuple = (None, None)) -> int:
    """A payment from the bank account, booked to the first flat or to ``place``."""
    db, place = house.db, place or house.flats[0]
    account = db.val('SELECT ID FROM BankAccounts') or db.insert('BankAccounts', {'Name': 'Mietenkonto'})
    tx = db.insert('BankTransactions', {'BankAccountID': account, 'BookingDate': day, 'AmountCents': -cents, 'CounterpartyName': 'Nordlicht Netze GmbH',
                                        'Purpose': f'Kundennr. 4711 {day}', 'DedupKey': f'{day} {code} {place} {cents}', 'Status': 'booked'})
    db.insert('Bookings', {'TransactionID': tx, 'BookingDate': day, 'AmountCents': -cents, 'CostTypeID': house.cost(code), 'PropertyID': place,
                           'PeriodFrom': period[0], 'PeriodTo': period[1]})
    return tx


def every_month(house, year: int, code: str = 'ANTENNE', months=range(1, 13), place: int = None) -> list:
    return [pay(house, f'{year}-{month:02d}-03', code, place=place) for month in months]


def told(house) -> list:
    """``[(position, cents for the time after June 2024)]`` the statement points to."""
    return [(item['Label'], cents) for item, cents in settlement.cable_fees(house.db, house.computed())]


def item_of(house, label: str = CABLE) -> dict:
    return next(item for item in settlement.items(house.db, house.number) if item['Label'] == label)


def change(house, label: str = CABLE, **values) -> None:
    item = item_of(house, label)
    kept = {name: item[name] for name in ('AllocationKey', 'MeterType', 'UnitID', 'AmountCents', 'LaborCents', 'IsIncluded', 'Label')}
    settlement.save_item(house.db, house.number, item['ID'], {**kept, **values})


@pytest.fixture
def house(db, cost):
    out = House(db, cost)
    out.let()
    return out


# ── when there is something to say ───────────────────────────────────────────

def test_a_year_of_fees_after_june_2024_is_named(house):
    every_month(house, 2025)
    house.settle()
    assert told(house) == [(CABLE, 12 * FEE)]


def test_of_the_year_2024_only_the_second_half_is_named(house):
    every_month(house, 2024)
    house.settle('2024-01-01', '2024-12-31')
    assert told(house) == [(CABLE, 6 * FEE)] and item_of(house)['AmountCents'] == 12 * FEE


@pytest.mark.parametrize('first, last, paid', [
    ('2023-01-01', '2023-12-31', [(2023, range(1, 13))]), ('2024-01-01', '2024-12-31', [(2024, range(1, 7))]),
    ('2023-07-01', '2024-06-30', [(2023, range(7, 13)), (2024, range(1, 7))])])
def test_what_was_paid_up_to_june_2024_is_fine(house, first, last, paid):
    for year, months in paid:
        every_month(house, year, months=months)
    house.settle(first, last)
    assert item_of(house)['AmountCents'] and told(house) == []


def test_a_bill_for_the_whole_of_2024_counts_by_its_days(house):
    """184 of 366 days are after June. The day it was paid says nothing where the bill names its time."""
    pay(house, '2024-01-15', cents=36600, period=('2024-01-01', '2024-12-31'))
    house.settle('2024-01-01', '2024-12-31')
    assert told(house) == [(CABLE, 18400)]


@pytest.mark.parametrize('period, late', [
    (('2024-06-01', '2024-06-30'), 0), (('2024-07-01', '2024-07-31'), 3100), (('2024-06-30', '2024-07-01'), 1550), (('2024-06-15', None), 0),
    (('2024-07-01', None), 3100)])
def test_the_day_between_is_the_last_of_june(house, period, late):
    pay(house, '2024-08-01', cents=3100, period=period)
    house.settle('2024-01-01', '2024-12-31')
    assert told(house) == ([(CABLE, late)] if late else [])


def test_a_statement_from_july_on_is_all_after_it(house):
    pay(house, '2024-07-03')
    house.settle('2024-07-01', '2025-06-30')
    assert told(house) == [(CABLE, FEE)]


def test_each_flat_and_the_house_have_a_position_of_their_own(house):
    house.let(1, 'Rehbein')
    for place in (house.top, *house.flats):
        every_month(house, 2024, place=place, months=(6, 7))
    house.settle('2024-01-01', '2024-12-31')
    found = settlement.cable_fees(house.db, house.computed())
    assert sorted((item['UnitAbbreviation'] or '', cents) for item, cents in found) == [('', FEE), ('Tanne-1', FEE), ('Tanne-2', FEE)]


# ── whom it concerns ─────────────────────────────────────────────────────────

def test_what_no_tenant_carries_is_not_named(house):
    """The owner may pay for an empty flat and for the one they live in what they like."""
    every_month(house, 2025, place=house.flats[1])
    house.settle()
    assert item_of(house)['AmountCents'] == 12 * FEE and told(house) == []
    house.let(1, 'Eigner', IsOwnUse=1)
    assert [row['own_use'] for row in house.computed()['rows']] == [False, True] and told(house) == []


def test_the_lease_of_a_shop_is_free_in_what_it_passes_on(house):
    """Section 556 BGB, and with it the list of operating costs, is for homes only (section 578)."""
    house.db.execute("UPDATE Properties SET ObjectType = 'Commercial' WHERE ID = ?", (house.flats[0],))
    every_month(house, 2025)
    house.settle()
    assert told(house) == []


def test_a_cost_of_the_house_is_named_as_soon_as_one_home_carries_a_part_of_it(house):
    house.db.execute("UPDATE Properties SET ObjectType = 'Commercial' WHERE ID = ?", (house.flats[0],))
    every_month(house, 2025, place=house.top)
    house.settle()
    assert told(house) == [], 'the shop is let and the flat is empty'
    house.let(1, 'Rehbein', start='2025-12-01')
    assert told(house) == [(CABLE, 12 * FEE)]


# ── what the user has decided ────────────────────────────────────────────────

def test_a_position_that_is_switched_off_is_not_named(house):
    every_month(house, 2025)
    house.settle()
    change(house, IsIncluded=0)
    assert told(house) == []


@pytest.mark.parametrize('year, cents, late', [
    (2024, 6 * FEE, 0), (2024, 6 * FEE - 1, 0), (2024, 6 * FEE + 1000, 1000), (2024, 0, 0), (2025, 1000, 1000), (2025, 0, 0), (2025, -500, 0)])
def test_an_amount_by_hand_counts_as_it_stands(house, year, cents, late):
    """Half of 2024 entered by hand is right; what is above it can only be for the time after June."""
    every_month(house, year)
    house.settle(f'{year}-01-01', f'{year}-12-31')
    change(house, AmountCents=cents)
    assert told(house) == ([(CABLE, late)] if late else [])


@pytest.mark.parametrize('label', [
    'Glasfaserbereitstellungsentgelt', 'Betriebsstrom Antennenverstärker', 'Strom Kabelanlage', 'Prüfung der Antennenanlage', 'Wartung Antenne'])
def test_what_is_still_passed_on_is_left_alone_once_it_is_called_so(house, label):
    every_month(house, 2025)
    house.settle()
    change(house, Label=label)
    assert told(house) == []


def test_payments_booked_as_something_else_are_gone_after_fetching_them_again(house):
    paid = every_month(house, 2024)
    house.settle('2024-01-01', '2024-12-31')
    done = bulk.change(house.db, paid[6:], house.cost('SONSTIGE_AUSGABE'))
    assert done.count == 6
    assert told(house) == [(CABLE, None)], 'the draft still charges them, and its amount is no longer that of the bookings'
    settlement.rebuild_items(house.db, house.number)
    assert told(house) == [] and item_of(house)['AmountCents'] == 6 * FEE


# ── other positions that are cable or internet ───────────────────────────────

@pytest.mark.parametrize('label, named', [
    ('Kabel-Internet', True), ('Kabelanschluss', True), ('KABELGEBÜHREN', True), ('TV-Kabel', True), ('Breitbandanschluss', True), ('Internet und Telefon', True),
    ('Fernsehempfang', True), ('Glasfaser Haus 4', True), ('Sonstige Betriebskosten', False), ('Wartung Rauchwarnmelder', False),
    ('Strom Kabelverstärker', False), ('Dachrinnenreinigung', False), ('Aufkabelung', False)])
def test_another_kind_of_cost_is_named_when_it_is_called_cable_or_internet(house, label, named):
    every_month(house, 2025, 'SONSTIGE_BK')
    house.settle()
    change(house, 'Sonstige Betriebskosten', Label=label)
    assert told(house) == ([(label, 12 * FEE)] if named else [])


def test_a_kind_of_cost_of_ones_own_counts_by_its_number(house):
    own = house.db.insert('CostTypes', {'Code': 'SAT', 'Name': 'Satellitenschüssel', 'Kind': 'expense', 'CostGroup': 'operating', 'IsAllocatable': 1,
                                        'AllocationKey': 'units', 'MeterType': '', 'BetrKVNo': 15, 'Keywords': '', 'SortOrder': 900, 'IsActive': 1})
    fibre = house.db.insert('CostTypes', {'Code': 'GLAS', 'Name': 'Glasfaserbereitstellungsentgelt', 'Kind': 'expense', 'CostGroup': 'operating',
                                          'IsAllocatable': 1, 'AllocationKey': 'units', 'MeterType': '', 'BetrKVNo': 15, 'Keywords': '', 'SortOrder': 901,
                                          'IsActive': 1})
    assert own and fibre
    pay(house, '2025-03-03', 'SAT')
    pay(house, '2025-03-03', 'GLAS', 500)
    house.settle()
    assert told(house) == [('Satellitenschüssel', FEE)]


def test_a_position_by_hand_or_from_a_paper_names_no_part_it_cannot_know(house):
    paper, _ = files.store(house.db, 'Documents', 'Abrechnung.pdf', b'%PDF-1.4 made up', links=[('Property', house.flats[0])], values={
        'DocumentTypes': 'weg_statement', 'DocumentDate': '2026-03-01', 'PropertyID': house.flats[0]})
    line = {'CostTypeID': house.cost('ANTENNE'), 'AmountCents': 18000, 'Label': 'Kabelanschluss'}
    by_hand = {**line, 'Label': 'Internet', 'AllocationKey': 'units', 'MeterType': '', 'IsIncluded': 1}
    for year, late in ((2023, []), (2024, [('Internet', None), ('Kabelanschluss', None)]), (2025, [('Internet', 18000), ('Kabelanschluss', 18000)])):
        house.settle(f'{year}-01-01', f'{year}-12-31')
        settlement.add_statement_items(house.db, house.number, paper, house.flats[0], [line])
        settlement.save_item(house.db, house.number, None, dict(by_hand))
        assert sorted(told(house)) == late, year


# ── on the page ──────────────────────────────────────────────────────────────

@pytest.fixture
def paid(site):
    """The first flat with its fees of two years, in a draft of each."""
    with contextlib.closing(open_client(site.a, 'test')) as db:
        house = House(db, lambda code: db.val('SELECT ID FROM CostTypes WHERE Code = ?', (code,)))
        house.let()
        every_month(house, 2024)
        every_month(house, 2025)
        pay(house, '2025-07-01', 'GRUNDSTEUER', 24000)
        house.address = {year: f"/settlements?id={house.settle(f'{year}-01-01', f'{year}-12-31')}" for year in (2024, 2025)}
    return house


def about_cable(page: Page) -> list:
    return [note for note in notes(page) if 'Nr. 15' in note]


def test_the_draft_says_it_and_what_can_be_done(browser, paid):  # noqa: F811
    page = browser.get(paid.address[2025])
    assert about_cable(page) == [f'{CABLE} (Tanne-1): {SAID} Bitte auf eine nicht umlagefähige Kostenart buchen und die Kosten neu holen, oder hier '
                                 f'nicht aufnehmen. {STAYS}']
    assert about_cable(browser.get(paid.address[2024]))[0].startswith(f'{CABLE} (Tanne-1), davon 239,40 € ab Juli 2024: {SAID}')
    assert markup_problems(page.text) == []


def test_from_the_note_to_the_payments_and_back_without_them(browser, paid):  # noqa: F811
    """The way a user goes: the name in the note leads to the payments, they are ticked and booked otherwise, the draft fetches them again."""
    page = browser.get(paid.address[2024])
    listing = browser.get(page.link(f'{CABLE} (Tanne-1)'))
    form = listing.form('/transactions/selection')
    ticks = [box.value for box in form.named('tx')]
    assert len(ticks) == 6 and '03.07.2024' in listing.plain() and '03.06.2024' not in listing.plain()
    done = browser.submit(form, {'tx': ticks, 'cost_type': form.option('cost_type', 'Sonstige Ausgabe (A)')}, 'Auswahl ändern')
    assert done.flash[1] == 'success'
    page = browser.get(paid.address[2024])
    assert about_cable(page)[0].startswith(f'{CABLE} (Tanne-1): {SAID}')
    page = browser.submit(page.form('/settlements/update'), button='Kosten neu aus den Buchungen holen')
    assert about_cable(page) == [] and '239,40' in page.plain()


def test_the_way_to_the_payments_keeps_to_the_house_and_the_time(browser, paid):  # noqa: F811
    links = {year: parse_qs(urlsplit(browser.get(address).link(f'{CABLE} (Tanne-1)')).query, keep_blank_values=True)
             for year, address in paid.address.items()}
    same = {'search': [CABLE], 'status': ['booked'], 'account': [''], 'property': [str(paid.top)]}
    assert links == {2024: {**same, 'from': ['2024-07-01'], 'to': ['2024-12-31']}, 2025: {**same, 'from': ['2025-01-01'], 'to': ['2025-12-31']}}


def test_unticked_or_called_what_it_is_the_note_goes(browser, paid):  # noqa: F811
    page = browser.get(paid.address[2025])
    form = page.form('/settlements/update')
    number = next(field.name[len('Label'):] for field in form.fields if field.name.startswith('Label') and field.value == CABLE)
    assert about_cable(browser.submit(form, {f'IsIncluded{number}': False}, 'Speichern')) == []
    page = browser.submit(browser.get(paid.address[2025]).form('/settlements/update'), {f'IsIncluded{number}': True}, 'Speichern')
    assert len(about_cable(page)) == 1
    page = browser.submit(page.form('/settlements/update'), {f'Label{number}': 'Glasfaserbereitstellungsentgelt'}, 'Speichern')
    assert about_cable(page) == []


def test_a_position_without_payments_leads_nowhere(browser, paid):  # noqa: F811
    """Entered by hand it can only be left out here."""
    page = browser.get(paid.address[2025])
    form = page.form('/settlements/update')
    page = browser.submit(form, {'newCostTypeID': form.option('newCostTypeID', CABLE), 'newAmountCents': '120', 'newKey': form.option('newKey', 'Einheiten')},
                          'Hinzufügen')
    assert about_cable(page)[0].startswith(f'{CABLE} (Tanne-1); {CABLE}: {SAID} Bitte auf eine') and CABLE not in [text for text, _ in page.links]
    form = page.form('/settlements/update')
    number = next(field.name[len('Label'):] for field in form.fields if field.name.startswith('Label') and field.value == CABLE)
    page = browser.submit(form, {f'IsIncluded{number}': False}, 'Speichern')
    assert about_cable(page) == [f'{CABLE}: {SAID} Bitte hier nicht aufnehmen. {STAYS}']


def test_a_finished_statement_says_it_too_and_offers_nothing_to_tick(browser, paid):  # noqa: F811
    page = browser.submit(browser.get(paid.address[2025]).form('/settlements/update'), button='Abschließen und PDFs ablegen')
    assert page.flash[1] == 'success', page.flash
    assert about_cable(page) == [f'{CABLE} (Tanne-1): {SAID} Zum Ändern die Abrechnung wieder öffnen.']


def test_who_may_only_read_sees_the_note(reader, paid):  # noqa: F811
    page = Page(reader.get(paid.address[2025]))
    assert about_cable(page) == [f'{CABLE} (Tanne-1): {SAID}']


def test_a_label_is_shown_as_text(browser, paid):  # noqa: F811
    page = browser.get(paid.address[2025])
    form = page.form('/settlements/update')
    number = next(field.name[len('Label'):] for field in form.fields if field.name.startswith('Label') and field.value == CABLE)
    page = browser.submit(form, {f'Label{number}': 'Kabel <b onclick=x>&amp;'}, 'Speichern')
    assert about_cable(page)[0].startswith('Kabel <b onclick=x>&amp; (Tanne-1): ') and markup_problems(page.text) == []
