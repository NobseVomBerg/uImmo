# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Changing how the costs of a house are shared, the way a user goes about it.

Every line used to have a button of its own. Who changed two lines and pressed one of them read "Gespeichert."
and had lost the other. What was saved never reached a statement that was begun, and the page of the house did
not lead to its keys at all. Now a page is saved as a whole, by whichever button, and says what it did.
"""
import contextlib
import html
import re
from types import SimpleNamespace

import pytest

from tests.web_client import clean_state, reader, rows, site, value, writer  # noqa: F401
from uimmo import contacts, leases, properties
from uimmo.billing import settlement
from uimmo.db import open_client
from uimmo.demo.browser import Browser, FormError
from uimmo.errors import ValidationError

YEAR = ('2025-01-01', '2025-12-31')
COSTS = {'GRUNDSTEUER': 72000, 'WASSER': 60000, 'VERSICHERUNG': 90000, 'ANTENNE': 24000}
OPEN, FINISH = '/settlements?id={}', 'Abschließen und PDFs ablegen'


@pytest.fixture
def stock(site, writer):
    """A house with a flat (70 square metres) and a shop (30, of them all usable) that are let, and a statement begun."""
    with contextlib.closing(open_client(site.a, 'test')) as db:
        here = SimpleNamespace(client=site.a, costs={row['Code']: row['ID'] for row in db.q('SELECT ID, Code FROM CostTypes')})
        base = {'Country': 'Deutschland', 'IsActive': 1}
        here.house = properties.save(db, None, {**base, 'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Hof8', 'LandArea': 400.0,
                                                'LivingArea': 70.0, 'UsableArea': 30.0, 'Street': 'Hofweg 8', 'PostalCode': '54321', 'City': 'Beispielstadt'})
        for name, kind, living, usable in (('flat', 'Apartment', 70.0, None), ('shop', 'Commercial', None, 30.0)):
            unit = properties.save(db, None, {**base, 'OwnershipType': 'Unit', 'ObjectType': kind, 'ParentID': here.house, 'LivingArea': living,
                                              'UsableArea': usable, 'Abbreviation': f'Hof8-{name}'})
            setattr(here, name, unit)
            who = contacts.save(db, None, {'ContactType': 'Person', 'LastName': name.title(), 'Country': 'Deutschland'})
            lease = leases.save(db, None, {'PropertyID': unit, 'StartDate': '2020-01-01'}, [who])
            leases.save_term(db, lease, None, {'ValidFrom': '2020-01-01', 'Persons': 1, 'OperatingAdvanceCents': 5000})
        for code, cents in COSTS.items():
            db.insert('Bookings', {'BookingDate': '2025-06-01', 'AmountCents': -cents, 'CostTypeID': here.costs[code], 'PropertyID': here.house})
        here.statement = settlement.create(db, here.house, *YEAR, 'agreed')
    here.keys = f'/masterdata/keys?property={here.house}'
    return here


@pytest.fixture
def user(writer):
    """The same user in the browser that fills in the forms that are there and presses the buttons that are there."""
    browser = Browser()
    browser.cookie, browser.host = writer.cookie, writer.host
    return browser


def keys_of(stock) -> dict:
    """The keys chosen for the house, by the code of the cost type."""
    return {code: (key, meter) for code, key, meter in rows(
        stock.client, 'SELECT c.Code, k.AllocationKey, k.MeterType FROM PropertyCostKeys k JOIN CostTypes c ON c.ID = k.CostTypeID')}


def items_of(stock) -> dict:
    return {code: (key, meter, unit) for code, key, meter, unit in rows(
        stock.client, 'SELECT c.Code, i.AllocationKey, i.MeterType, i.UnitID FROM SettlementItems i JOIN CostTypes c ON c.ID = i.CostTypeID')}


def key(stock, code: str) -> str:
    return f'key{stock.costs[code]}'


def row_of(page, code: str) -> str:
    """The line of a cost in the statement, by the name of its cost type."""
    return re.search(rf'name="Label(\d+)" value="{re.escape(code)}', page.text).group(1)


# ── the way there ────────────────────────────────────────────────────────────

def test_the_house_and_its_flats_lead_to_the_keys(user, stock):
    for place in (stock.house, stock.flat):
        assert user.get(f'/properties?id={place}').link('Umlageschlüssel') == stock.keys
    assert user.get(OPEN.format(stock.statement)).link('Umlageschlüssel des Objekts') == stock.keys


def test_a_house_without_units_has_nothing_to_share(user, stock, site):
    with contextlib.closing(open_client(site.a, 'test')) as db:
        alone = properties.save(db, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Solo', 'LandArea': 1.0, 'LivingArea': 1.0})
    with pytest.raises(FormError):
        user.get(f'/properties?id={alone}').link('Umlageschlüssel')


# ── the keys of a house ──────────────────────────────────────────────────────

def test_all_lines_are_saved_at_once(user, stock):
    page = user.get(stock.keys)
    assert [form.action for form in page.forms].count('/masterdata/keys/save') == 1 and '💾' not in page.text
    page = user.submit(page.form('/masterdata/keys/save'), {
        key(stock, 'GRUNDSTEUER'): 'total_area', key(stock, 'VERSICHERUNG'): 'total_area', key(stock, 'WASSER'): 'consumption:water',
        key(stock, 'ZINSEN'): 'units', f"without{stock.costs['ANTENNE']}": [stock.shop]}, 'Speichern')
    assert page.flash[1] == 'success' and page.flash[0].startswith('Gespeichert.') and page.url == stock.keys
    assert keys_of(stock) == {'GRUNDSTEUER': ('total_area', ''), 'VERSICHERUNG': ('total_area', ''), 'WASSER': ('consumption', 'water'),
                              'ZINSEN': ('units', '')}
    assert rows(stock.client, 'SELECT PropertyID, CostTypeID FROM PropertyCostExclusions') == [(stock.shop, stock.costs['ANTENNE'])]
    form = page.form('/masterdata/keys/save')
    assert form.value(key(stock, 'WASSER')) == 'consumption:water' and form.value(key(stock, 'MUELL')) == 'persons'
    assert page.plain().count('abweichend') == 5                    # said in words, not only by a colour


def test_what_is_as_usual_again_is_no_choice_any_more(user, stock):
    form = user.get(stock.keys).form('/masterdata/keys/save')
    form = user.submit(form, {key(stock, 'GRUNDSTEUER'): 'units', key(stock, 'WASSER'): 'consumption:hot_water'}, 'Speichern').form('/masterdata/keys/save')
    page = user.submit(form, {key(stock, 'GRUNDSTEUER'): 'living_area', key(stock, 'WASSER'): 'persons'}, 'Speichern')
    assert keys_of(stock) == {} and 'abweichend' not in page.plain()


def test_saving_without_a_change_says_so(user, stock):
    page = user.submit(user.get(stock.keys).form('/masterdata/keys/save'), {}, 'Speichern')
    assert page.flash == ('Es war nichts zu ändern.', 'info') and keys_of(stock) == {}


def test_metering_is_chosen_together_with_what_is_metered(user, stock):
    """A key without its meter could be chosen before and was refused; the choice was lost with the message."""
    field = user.get(stock.keys).form('/masterdata/keys/save').named(key(stock, 'WASSER'))[0]
    offered = {name: label for name, label, _ in field.options}
    assert 'consumption' not in offered and offered['consumption:water'] == 'Verbrauch Kaltwasser (m³)' and 'direct' not in offered


def test_a_refused_page_keeps_what_was_chosen_and_stores_nothing(user, stock):
    form = user.get(stock.keys).form('/masterdata/keys/save')
    cleaning = f"without{stock.costs['GEBAEUDEREINIGUNG']}"
    page = user.submit(form, {key(stock, 'GRUNDSTEUER'): 'units', cleaning: [stock.flat, stock.shop]}, 'Speichern')
    assert page.status == 400 and page.flash == ('Gebäudereinigung: Mindestens eine Einheit muss die Kosten tragen.', 'error')
    again = page.form('/masterdata/keys/save')
    assert again.value(key(stock, 'GRUNDSTEUER')) == 'units' and [box.checked for box in again.named(cleaning)] == [True, True]
    assert keys_of(stock) == {} and value(stock.client, 'SELECT COUNT(*) FROM PropertyCostExclusions') == 0


@pytest.mark.parametrize('wrong', ['', 'direct', 'consumption', 'consumption:beer', 'nonsense', 'direct:1'])
def test_a_key_that_is_none_is_refused(writer, stock, wrong):
    number = stock.costs['GRUNDSTEUER']
    form = {'property': stock.house, 'cost_type': [number], f'key{number}': wrong}
    assert writer.post('/masterdata/keys/save', form).status == 400 and keys_of(stock) == {}


def test_who_may_only_read_sees_the_keys_as_text(reader, stock):
    page = reader.get(stock.keys).text
    assert 'Wohnfläche' in page and '<select name="key' not in page and 'keys/save' not in page


def test_every_choice_has_a_name_of_its_own(user, stock):
    for page in (user.get(stock.keys), user.get(OPEN.format(stock.statement))):
        names = re.findall(r'<select[^>]*name="[Kk]ey\d+"[^>]*aria-label="([^"]*)"', page.text)
        assert len(names) >= 4 and len(set(names)) == len(names) and 'Umlageschlüssel Grundsteuer' in names


# ── what it does to a statement that was begun ───────────────────────────────

def test_a_new_key_reaches_the_draft_and_not_the_finished_statement(user, stock, site):
    with contextlib.closing(open_client(site.a, 'test')) as db:
        done = settlement.create(db, stock.house, *YEAR, 'agreed', 'Fertig')
        db.execute("UPDATE Settlements SET Status = 'final' WHERE ID = ?", (done,))
    page = user.submit(user.get(stock.keys).form('/masterdata/keys/save'), {key(stock, 'GRUNDSTEUER'): 'total_area'}, 'Speichern')
    assert page.flash[0] == 'Gespeichert. Auch übernommen in den Entwurf „Betriebskostenabrechnung 2025 Hof8“.'
    found = 'SELECT i.AllocationKey FROM SettlementItems i WHERE i.CostTypeID = ? ORDER BY i.SettlementID'
    assert rows(stock.client, found, (stock.costs['GRUNDSTEUER'],)) == [('total_area',), ('living_area',)]
    assert '216,00 €' in user.get(OPEN.format(stock.statement)).plain()             # 30 of 100 square metres of 720 euros


def test_a_key_chosen_in_the_draft_stays_and_is_named(user, stock):
    page = user.get(OPEN.format(stock.statement))
    number = row_of(page, 'Grundsteuer')
    assert 'am Objekt gilt' not in page.plain()
    user.submit(page.form('/settlements/update'), {f'Key{number}': 'units'}, 'Speichern')
    saved = user.submit(user.get(stock.keys).form('/masterdata/keys/save'), {key(stock, 'GRUNDSTEUER'): 'total_area'}, 'Speichern')
    assert saved.flash[0] == 'Gespeichert.' and items_of(stock)['GRUNDSTEUER'] == ('units', '', None)
    page = user.get(OPEN.format(stock.statement))
    assert 'Grundsteuer (am Objekt gilt Wohn- und Nutzfläche)' in page.plain()
    page = user.submit(page.form('/settlements/update'), {}, 'Schlüssel des Objekts übernehmen')
    assert items_of(stock)['GRUNDSTEUER'] == ('total_area', '', None) and 'am Objekt gilt' not in page.plain()


# ── the lines of a statement ─────────────────────────────────────────────────

def test_the_statement_is_saved_as_a_whole(user, stock):
    page = user.get(OPEN.format(stock.statement))
    tax, water, cover = (row_of(page, name) for name in ('Grundsteuer', 'Wasserversorgung', 'Sach- und Haftpflichtversicherung'))
    page = user.submit(page.form('/settlements/update'), {
        'Title': 'Abrechnung Hof', f'Key{tax}': 'total_area', f'Key{water}': f'direct:{stock.flat}', f'AmountCents{cover}': '800,00',
        f'LaborCents{cover}': '20', f'Label{cover}': 'Versicherungen', f'IsIncluded{water}': False}, 'Speichern')
    assert page.flash == ('Gespeichert.', 'success') and '<h2>Abrechnung Hof</h2>' in page.text and '💾' not in page.text
    assert items_of(stock)['GRUNDSTEUER'] == ('total_area', '', None) and items_of(stock)['WASSER'] == ('direct', '', stock.flat)
    assert rows(stock.client, 'SELECT Label, AmountCents, LaborCents, IsManual FROM SettlementItems WHERE ID = ?', (cover,)) \
        == [('Versicherungen', 80000, 2000, 1)]
    assert value(stock.client, 'SELECT IsIncluded FROM SettlementItems WHERE ID = ?', (water,)) == 0


@pytest.mark.parametrize('button', ['Kosten neu aus den Buchungen holen', '✖', FINISH])
def test_no_button_of_the_statement_throws_away_what_was_typed(user, stock, button):
    page = user.get(OPEN.format(stock.statement))
    cover = row_of(page, 'Sach- und Haftpflichtversicherung')
    done = user.submit(page.form('/settlements/update'), {f'Key{cover}': 'total_area', 'Notes': 'Rücksprache'}, button)
    assert done.flash[1] == 'success', done.flash
    assert items_of(stock)['VERSICHERUNG'] == ('total_area', '', None)
    assert rows(stock.client, 'SELECT Status, Notes FROM Settlements') == [('final' if button == FINISH else 'draft', 'Rücksprache')]
    assert len(items_of(stock)) == len(COSTS) - (button == '✖')


def test_a_position_is_added_by_whichever_button(user, stock):
    for button, code in (('Hinzufügen', 'HAUSWART'), ('Speichern', 'AUFZUG')):
        form = user.get(OPEN.format(stock.statement)).form('/settlements/update')
        user.submit(form, {'newCostTypeID': stock.costs[code], 'newAmountCents': '120,00', 'newKey': 'units'}, button)
    assert {code for code, (chosen, *_) in items_of(stock).items() if chosen == 'units'} == {'ANTENNE', 'HAUSWART', 'AUFZUG'}


def test_an_unreadable_amount_costs_nothing_else(user, stock):
    page = user.get(OPEN.format(stock.statement))
    tax, cover = row_of(page, 'Grundsteuer'), row_of(page, 'Sach- und Haftpflichtversicherung')
    for button in ('Speichern', FINISH):
        page = user.submit(user.get(OPEN.format(stock.statement)).form('/settlements/update'),
                           {f'AmountCents{cover}': 'viel', f'Key{tax}': 'units', 'Title': 'Neu'}, button)
        assert page.status == 400 and page.flash == ('Sach- und Haftpflichtversicherung: Der Betrag ist nicht lesbar.', 'error')
        form = page.form('/settlements/update')
        assert (form.value(f'AmountCents{cover}'), form.value(f'Key{tax}'), form.value('Title')) == ('viel', 'units', 'Neu')
    assert items_of(stock)['GRUNDSTEUER'] == ('living_area', '', None)
    assert rows(stock.client, 'SELECT Title, Status FROM Settlements') == [('Betriebskostenabrechnung 2025 Hof8', 'draft')]


def test_a_line_of_another_statement_is_not_touched(writer, stock, site):
    with contextlib.closing(open_client(site.a, 'test')) as db:
        other = settlement.create(db, stock.house, '2024-01-01', '2024-12-31')
        line = settlement.save_item(db, other, None, {'CostTypeID': stock.costs['AUFZUG'], 'AmountCents': 100, 'AllocationKey': 'units'})
    form = {'id': stock.statement, 'Title': 'x', 'AdvanceMode': 'agreed', 'item': [line], f'Label{line}': 'Fremd', f'Key{line}': 'units',
            f'AmountCents{line}': '5'}
    assert writer.post('/settlements/update', form).status == 404
    assert value(site.a, 'SELECT AmountCents FROM SettlementItems WHERE ID = ?', (line,)) == 100


# ── the domain ───────────────────────────────────────────────────────────────

def test_the_keys_of_a_house_are_all_or_nothing(stock, site):
    with contextlib.closing(open_client(site.a, 'test')) as db:
        fine = {stock.costs['GRUNDSTEUER']: ('units', '', [])}
        for wrong in (('direct', '', []), ('consumption', '', []), ('units', '', [stock.flat, stock.shop])):
            with pytest.raises(ValidationError):
                settlement.set_keys(db, stock.house, {**fine, stock.costs['AUFZUG']: wrong})
            assert db.q('SELECT * FROM PropertyCostKeys') == []
        assert settlement.set_keys(db, stock.house, fine) == (1, ['Betriebskostenabrechnung 2025 Hof8'])
        assert settlement.set_keys(db, stock.house, fine) == (0, [])


def test_the_page_escapes_the_name_of_a_cost(user, stock, site):
    with contextlib.closing(open_client(site.a, 'test')) as db:
        db.update('CostTypes', stock.costs['AUFZUG'], {'Name': 'Aufzug <b>"neu"</b>'})
    page = user.get(stock.keys)
    assert '<b>"neu"' not in page.text
    assert page.text.count(html.escape('Aufzug <b>"neu"</b>')) >= 4             # the line, its choice and both boxes
