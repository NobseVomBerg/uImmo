# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Tests for uimmo.billing.engine.allocate: keys, tenant changes, vacancy, fallbacks and exact sums."""
import datetime
from decimal import Decimal

import pytest

from uimmo.billing.engine import Item, Slot, Unit, allocate

D = datetime.date
FIRST, LAST = D(2024, 1, 1), D(2024, 12, 31)        # 366 days
DAYS = 366
H1 = (D(2024, 1, 1), D(2024, 6, 30))                # 182 days
H2 = (D(2024, 7, 1), D(2024, 12, 31))               # 184 days


def _units():
    return [Unit(1, 'Wohnung A', living_area=Decimal('60'), usable_area=Decimal('70'), share=300,
                 consumption={'water': Decimal('40'), 'heat': Decimal('900')}),
            Unit(2, 'Wohnung B', living_area=Decimal('40'), usable_area=Decimal('45'), share=200,
                 consumption={'water': Decimal('60'), 'heat': Decimal('100')})]


def _full_slots(persons_a=2, persons_b=3):
    return [Slot('a', 1, 11, FIRST, LAST, person_days=persons_a * DAYS),
            Slot('b', 2, 12, FIRST, LAST, person_days=persons_b * DAYS)]


def _changing_slots():
    """Unit A: tenant until 30 June, vacant afterwards. Unit B: one tenant all year."""
    return [Slot('a1', 1, 11, *H1, person_days=2 * 182),
            Slot('a2', 1, None, *H2, person_days=0),
            Slot('b', 2, 12, FIRST, LAST, person_days=3 * DAYS)]


def _cents(result, item_id, slot):
    return sum(s.cents for s in result.shares if s.item_id == item_id and s.slot_key == slot)


def _assert_exact(result, items):
    """Every item's shares add up to its amount, and the labor part likewise."""
    for item in items:
        mine = [s for s in result.shares if s.item_id == item.id]
        assert sum(s.cents for s in mine) == item.amount_cents, item.label
        assert sum(s.labor_cents for s in mine) == item.labor_cents, item.label


# -- keys -------------------------------------------------------------------

def test_living_area_with_two_units():
    """A year-long split by living area gives 60 : 40."""
    items = [Item(1, 'Grundsteuer', 100000, 'living_area')]
    result = allocate(FIRST, LAST, _units(), _full_slots(), items)
    assert result.warnings == []
    assert _cents(result, 1, 'a') == 60000 and _cents(result, 1, 'b') == 40000
    share = result.of_slot('a')[0]
    assert share.key == 'living_area'
    assert share.own_basis == Decimal('60') and share.total_basis == Decimal('100')
    _assert_exact(result, items)


def test_living_area_remainder_cent_is_not_lost():
    """An amount that does not divide evenly still sums exactly."""
    items = [Item(1, 'Wasser', 100001, 'living_area')]
    result = allocate(FIRST, LAST, _units(), _full_slots(), items)
    assert (_cents(result, 1, 'a'), _cents(result, 1, 'b')) == (60001, 40000)
    _assert_exact(result, items)


def test_tenant_change_with_vacancy_splits_by_days():
    """Unit A's tenant gets 182 days, the vacancy 184; slots cover the period without gaps."""
    slots = _changing_slots()
    assert sum(s.days for s in slots if s.unit_id == 1) == DAYS
    items = [Item(1, 'Müllabfuhr', 366000, 'living_area')]
    result = allocate(FIRST, LAST, _units(), slots, items)
    assert result.warnings == []
    total_weight = 60 * 182 + 60 * 184 + 40 * 366
    assert _cents(result, 1, 'a1') == round(366000 * 60 * 182 / total_weight)
    assert _cents(result, 1, 'a2') == round(366000 * 60 * 184 / total_weight)
    assert _cents(result, 1, 'b') == round(366000 * 40 * 366 / total_weight)
    assert _cents(result, 1, 'a1') + _cents(result, 1, 'a2') + _cents(result, 1, 'b') == 366000
    _assert_exact(result, items)


def test_vacancy_share_is_reported_with_its_own_slot():
    """The vacancy slot gets a share of its own, which stays with the owner."""
    result = allocate(FIRST, LAST, _units(), _changing_slots(), [Item(1, 'Versicherung', 50000, 'living_area')])
    assert [s.slot_key for s in result.shares] == ['a1', 'a2', 'b']
    assert result.total('a2') > 0
    assert result.total('a1') + result.total('a2') + result.total('b') == 50000
    assert result.total('a1') < result.total('a2')                # 182 days against 184


def test_tenant_change_within_one_unit_splits_that_units_share_by_days():
    """Together the two slots of one unit get what the unit would get alone."""
    items = [Item(1, 'Grundsteuer', 100000, 'living_area')]
    whole = allocate(FIRST, LAST, _units(), _full_slots(), items)
    split = allocate(FIRST, LAST, _units(), _changing_slots(), items)
    assert _cents(split, 1, 'a1') + _cents(split, 1, 'a2') == _cents(whole, 1, 'a')
    assert _cents(split, 1, 'b') == _cents(whole, 1, 'b')


def test_persons_use_person_days_and_vacancy_weighs_zero():
    """Person-days decide; the vacancy gets no share and no row."""
    items = [Item(1, 'Müll', 90000, 'persons')]
    result = allocate(FIRST, LAST, _units(), _changing_slots(), items)
    assert result.warnings == []
    assert _cents(result, 1, 'a2') == 0
    assert result.of_slot('a2') == []
    assert _cents(result, 1, 'a1') + _cents(result, 1, 'b') == 90000
    assert abs(_cents(result, 1, 'a1') - 90000 * 364 / (364 + 1098)) < 1
    share = result.of_slot('a1')[0]
    assert share.key == 'persons' and share.own_basis == Decimal(364) and share.total_basis == Decimal(364 + 1098)
    _assert_exact(result, items)


def test_units_key_splits_by_days_not_by_area():
    """Every unit weighs one, counted for the slot's days."""
    items = [Item(1, 'Schornsteinfeger', 20000, 'units')]
    result = allocate(FIRST, LAST, _units(), _full_slots(), items)
    assert _cents(result, 1, 'a') == _cents(result, 1, 'b') == 10000
    assert result.of_slot('a')[0].total_basis == Decimal(2)
    _assert_exact(result, items)


def test_units_key_with_odd_amount():
    """An odd amount goes to the earlier slot on a tie and still sums."""
    items = [Item(1, 'Gebühr', 10001, 'units')]
    result = allocate(FIRST, LAST, _units(), _full_slots(), items)
    assert (_cents(result, 1, 'a'), _cents(result, 1, 'b')) == (5001, 5000)


def test_share_key_uses_ownership_shares():
    """Shares of 300 and 200 give 3 : 2."""
    items = [Item(1, 'Rücklage', 50000, 'share')]
    result = allocate(FIRST, LAST, _units(), _full_slots(), items)
    assert (_cents(result, 1, 'a'), _cents(result, 1, 'b')) == (30000, 20000)
    _assert_exact(result, items)


def test_usable_area_key():
    """Usable areas 70 and 45 give 70 : 45."""
    items = [Item(1, 'Hausmeister', 11500, 'usable_area')]
    result = allocate(FIRST, LAST, _units(), _full_slots(), items)
    assert (_cents(result, 1, 'a'), _cents(result, 1, 'b')) == (7000, 4500)


def test_consumption_uses_the_meter_type():
    """The meter type of the item picks the unit's readings."""
    items = [Item(1, 'Wasser', 100000, 'consumption', meter_type='water'),
             Item(2, 'Heizung', 100000, 'consumption', meter_type='heat')]
    result = allocate(FIRST, LAST, _units(), _full_slots(), items)
    assert result.warnings == []
    assert (_cents(result, 1, 'a'), _cents(result, 1, 'b')) == (40000, 60000)
    assert (_cents(result, 2, 'a'), _cents(result, 2, 'b')) == (90000, 10000)
    assert result.of_slot('a')[0].key == 'consumption'
    _assert_exact(result, items)


def test_consumption_with_vacancy_counts_days():
    """A unit's consumption is spread over its slots by days."""
    items = [Item(1, 'Wasser', 100000, 'consumption', meter_type='water')]
    result = allocate(FIRST, LAST, _units(), _changing_slots(), items)
    assert _cents(result, 1, 'a1') + _cents(result, 1, 'a2') == 40000
    assert _cents(result, 1, 'b') == 60000
    assert _cents(result, 1, 'a1') < _cents(result, 1, 'a2')


def test_direct_goes_to_one_unit_only():
    """A direct item reaches only the named unit's slots, split by days."""
    items = [Item(1, 'Aufzug', 36600, 'direct', unit_id=1)]
    result = allocate(FIRST, LAST, _units(), _changing_slots(), items)
    assert result.warnings == []
    assert _cents(result, 1, 'b') == 0 and result.of_slot('b') == []
    assert _cents(result, 1, 'a1') + _cents(result, 1, 'a2') == 36600
    assert _cents(result, 1, 'a1') == 18200 and _cents(result, 1, 'a2') == 18400
    assert result.of_slot('a1')[0].key == 'direct'
    _assert_exact(result, items)


def test_direct_to_unknown_unit_falls_back_with_a_warning():
    """A direct item whose unit does not exist is divided by living area and says so."""
    items = [Item(1, 'Aufzug', 10000, 'direct', unit_id=99)]
    result = allocate(FIRST, LAST, _units(), _full_slots(), items)
    assert len(result.warnings) == 1 and 'Aufzug' in result.warnings[0]
    assert (_cents(result, 1, 'a'), _cents(result, 1, 'b')) == (6000, 4000)
    assert result.of_slot('a')[0].key == 'living_area'


def test_period_shorter_than_a_year():
    """A partial period works with slots of that period."""
    first, last = D(2025, 2, 1), D(2025, 2, 28)
    slots = [Slot('a', 1, 11, first, last), Slot('b', 2, 12, first, last)]
    items = [Item(1, 'Strom', 1000, 'living_area')]
    result = allocate(first, last, _units(), slots, items)
    assert result.warnings == []
    assert (_cents(result, 1, 'a'), _cents(result, 1, 'b')) == (600, 400)


# -- labor ------------------------------------------------------------------

def test_labor_is_split_in_the_same_ratio_and_sums_exactly():
    """Labor cents follow the item's weights and add up exactly."""
    items = [Item(1, 'Gartenpflege', 100001, 'living_area', labor_cents=33333),
             Item(2, 'Reinigung', 77777, 'persons', labor_cents=10001),
             Item(3, 'Wartung', 5000, 'units', labor_cents=1)]
    result = allocate(FIRST, LAST, _units(), _changing_slots(), items)
    _assert_exact(result, items)
    a = [s for s in result.shares if s.item_id == 1 and s.slot_key == 'b'][0]
    assert abs(a.labor_cents - 33333 * a.cents / 100001) < 1.01
    assert sum(s.labor_cents for s in result.shares if s.item_id == 3) == 1


def test_no_labor_gives_zero_labor_shares():
    """Items without labor have zero labor in every share."""
    result = allocate(FIRST, LAST, _units(), _full_slots(), [Item(1, 'x', 999, 'units')])
    assert all(s.labor_cents == 0 for s in result.shares)


def test_labor_follows_the_fallback_key():
    """When the key falls back, labor follows the fallback weights too."""
    items = [Item(1, 'Reinigung', 10000, 'persons', labor_cents=5000)]
    slots = [Slot('a', 1, None, FIRST, LAST), Slot('b', 2, None, FIRST, LAST)]
    result = allocate(FIRST, LAST, _units(), slots, items)
    assert (result.of_slot('a')[0].labor_cents, result.of_slot('b')[0].labor_cents) == (3000, 2000)
    _assert_exact(result, items)


# -- fallbacks and warnings -------------------------------------------------

def test_persons_without_persons_fall_back_to_living_area():
    """No person-days at all: living area is used and a warning names both keys."""
    slots = [Slot('a', 1, 11, FIRST, LAST), Slot('b', 2, 12, FIRST, LAST)]
    items = [Item(1, 'Müll', 10000, 'persons')]
    result = allocate(FIRST, LAST, _units(), slots, items)
    assert len(result.warnings) == 1
    assert 'Müll' in result.warnings[0] and 'Personen' in result.warnings[0] and 'Wohnfläche' in result.warnings[0]
    assert (_cents(result, 1, 'a'), _cents(result, 1, 'b')) == (6000, 4000)
    assert {s.key for s in result.shares} == {'living_area'}
    _assert_exact(result, items)


def test_living_area_without_areas_falls_back_to_units():
    """No areas at all: every unit weighs one."""
    units = [Unit(1, 'A'), Unit(2, 'B')]
    items = [Item(1, 'Steuer', 10001, 'living_area')]
    result = allocate(FIRST, LAST, units, _full_slots(), items)
    assert len(result.warnings) == 1 and 'Einheiten' in result.warnings[0]
    assert (_cents(result, 1, 'a'), _cents(result, 1, 'b')) == (5001, 5000)
    assert {s.key for s in result.shares} == {'units'}


def test_consumption_without_readings_falls_back_to_living_area():
    """No readings for the meter type: living area is used."""
    items = [Item(1, 'Gas', 10000, 'consumption', meter_type='gas')]
    result = allocate(FIRST, LAST, _units(), _full_slots(), items)
    assert len(result.warnings) == 1
    assert (_cents(result, 1, 'a'), _cents(result, 1, 'b')) == (6000, 4000)


def test_fallback_chain_ends_at_units():
    """Share without any shares and areas ends at units, with one warning."""
    units = [Unit(1, 'A'), Unit(2, 'B')]
    items = [Item(1, 'Rücklage', 1000, 'share')]
    result = allocate(FIRST, LAST, units, _full_slots(), items)
    assert len(result.warnings) == 1 and 'Einheiten' in result.warnings[0]
    assert (_cents(result, 1, 'a'), _cents(result, 1, 'b')) == (500, 500)


def test_item_that_cannot_be_split_is_reported_not_dropped_silently():
    """Without any slots no key works: the item gets a warning and no shares."""
    result = allocate(FIRST, LAST, _units(), [], [Item(1, 'Verloren', 1000, 'units')])
    assert result.shares == []
    assert any('Verloren' in w and 'keinem Schlüssel' in w for w in result.warnings)


def test_warning_when_slots_do_not_cover_the_period():
    """A unit whose slots leave days uncovered produces a warning with the day counts."""
    slots = [Slot('a', 1, 11, D(2024, 1, 1), D(2024, 6, 30)), Slot('b', 2, 12, FIRST, LAST)]
    result = allocate(FIRST, LAST, _units(), slots, [Item(1, 'x', 1000, 'units')])
    assert len(result.warnings) == 1
    assert 'Wohnung A' in result.warnings[0] and '182' in result.warnings[0] and '366' in result.warnings[0]
    _assert_exact(result, [Item(1, 'x', 1000, 'units')])


def test_warning_when_slots_overlap():
    """Overlapping slots count too many days and are reported."""
    slots = [Slot('a', 1, 11, FIRST, LAST), Slot('a2', 1, 13, D(2024, 12, 1), LAST), Slot('b', 2, 12, FIRST, LAST)]
    result = allocate(FIRST, LAST, _units(), slots, [Item(1, 'x', 1000, 'units')])
    assert any('Wohnung A' in w for w in result.warnings)


def test_complete_cover_gives_no_warning():
    """Full cover and a working key give no warnings at all."""
    result = allocate(FIRST, LAST, _units(), _changing_slots(),
                      [Item(1, 'x', 1000, 'living_area'), Item(2, 'y', 1000, 'units'), Item(3, 'z', 1000, 'persons')])
    assert result.warnings == []


# -- exact sums in every case -----------------------------------------------

KEYS = ['living_area', 'usable_area', 'units', 'persons', 'share', 'consumption', 'direct']


@pytest.mark.parametrize('key', KEYS)
@pytest.mark.parametrize('amount', [1, 7, 99999, 123457, 1000000001])
@pytest.mark.parametrize('slots_factory', [_full_slots, _changing_slots])
def test_shares_always_add_up_to_the_item(key, amount, slots_factory):
    """For every key, amount and slot layout the shares of an item sum to its amount_cents."""
    items = [Item(1, 'Posten', amount, key, meter_type='water', unit_id=1, labor_cents=amount // 3)]
    result = allocate(FIRST, LAST, _units(), slots_factory(), items)
    _assert_exact(result, items)


@pytest.mark.parametrize('key', KEYS)
@pytest.mark.parametrize('amount', [-1, -7, -12345, -1000003])
def test_credit_items_sum_exactly(key, amount):
    """A negative item (credit) is split exactly, with labor of the same sign."""
    items = [Item(1, 'Gutschrift', amount, key, meter_type='heat', unit_id=2, labor_cents=amount // 2)]
    result = allocate(FIRST, LAST, _units(), _changing_slots(), items)
    _assert_exact(result, items)
    assert all(s.cents <= 0 for s in result.shares)


def test_many_items_each_sum_exactly():
    """A mixed list of items, including a credit and a zero item, sums per item."""
    items = [Item(1, 'a', 123457, 'living_area', labor_cents=1111),
             Item(2, 'b', -5001, 'persons'),
             Item(3, 'c', 0, 'units'),
             Item(4, 'd', 77, 'consumption', meter_type='water', labor_cents=7),
             Item(5, 'e', 1000, 'direct', unit_id=2)]
    result = allocate(FIRST, LAST, _units(), _changing_slots(), items)
    _assert_exact(result, items)
    assert result.total('b') == _cents(result, 2, 'b') + sum(_cents(result, i, 'b') for i in (1, 3, 4, 5))


def test_result_helpers():
    """of_slot returns the slot's shares and total adds their cents."""
    items = [Item(1, 'a', 1000, 'units'), Item(2, 'b', 500, 'units')]
    result = allocate(FIRST, LAST, _units(), _full_slots(), items)
    assert len(result.of_slot('a')) == 2
    assert result.total('a') == 750 and result.total('b') == 750
    assert result.total('missing') == 0 and result.of_slot('missing') == []
