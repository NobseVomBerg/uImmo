# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The arithmetic of an operating cost statement. Pure functions, no database.

A statement covers one object and one period. The object has **units**; each unit is occupied
by **slots** that together cover every day of the period: a lease, or a vacancy (whose share
stays with the owner). Each **item** is one cost with an allocation key. ``allocate`` splits
every item across the slots:

``living_area``, ``usable_area``, ``total_area``, ``units``, ``share``
    The unit's weight (its square metres, 1, its co-ownership share) times the days of the
    slot. A flat that changes hands is thereby divided by days. ``total_area`` adds living
    and usable area, for a house with flats and shops.
``consumption``
    What was metered. Where the slots carry their own consumption it is used as it is;
    otherwise the unit's consumption is divided among its slots by days.
``persons``
    Person-days: the persons living in the unit times the days they did. A vacancy weighs 0.
``direct``
    The whole item goes to one unit, divided among its slots by days.

Every split uses the largest-remainder method, so the shares of an item add up to the item
to the cent. Where a key cannot work (no areas, no persons, no consumption) the item falls
back to another key and the result says so - nothing is divided by zero and nothing is
silently dropped.

An item can leave units out (``excluded``): a flat with its own entrance takes no part in the
cleaning of the staircase. The others share the whole item, and the basis shown is theirs.
A unit that has no area while its neighbours share a cost by area carries nothing of it; the
result says that too, because it is more often a forgotten number than an intention.
"""
import datetime
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction

from .. import money
from ..choices import ALLOCATION_KEYS

FALLBACK = {'persons': 'living_area', 'consumption': 'living_area', 'living_area': 'units',
            'usable_area': 'living_area', 'total_area': 'living_area', 'share': 'living_area',
            'direct': 'living_area'}
AREA_KEYS = {'living_area': 'Wohnfläche', 'usable_area': 'Nutzfläche', 'total_area': 'Wohn- oder Nutzfläche',
             'share': 'Miteigentumsanteil'}


@dataclass
class Unit:
    id: int
    label: str
    living_area: Decimal = Decimal(0)
    usable_area: Decimal = Decimal(0)
    share: int = 0
    consumption: dict = field(default_factory=dict)        # meter type -> Decimal
    expects_area: bool = True                              # False: a garage, a parking space


@dataclass
class Slot:
    key: str
    unit_id: int
    lease_id: int            # None for a vacancy
    first: datetime.date
    last: datetime.date
    person_days: int = 0
    label: str = ''
    consumption: dict = None    # meter type -> Decimal metered in this slot; None: divide the unit's by days

    @property
    def days(self) -> int:
        return (self.last - self.first).days + 1


@dataclass
class Item:
    id: int
    label: str
    amount_cents: int
    key: str
    meter_type: str = ''
    unit_id: int = None
    labor_cents: int = 0
    excluded: frozenset = frozenset()                      # ids of units that take no part


@dataclass
class Share:
    item_id: int
    slot_key: str
    cents: int
    labor_cents: int
    key: str                 # the key that was really used
    own_basis: Decimal       # the slot's weight in the unit of the key (m², persons-days, ...)
    total_basis: Decimal     # what all slots weigh together


@dataclass
class Result:
    shares: list
    warnings: list
    without: dict = field(default_factory=dict)            # (unit, key of an area) -> costs it has no part in for want of it

    def of_slot(self, slot_key: str) -> list:
        return [s for s in self.shares if s.slot_key == slot_key]

    def total(self, slot_key: str) -> int:
        return sum(s.cents for s in self.shares if s.slot_key == slot_key)


def _unit_weight(unit: Unit, key: str, meter_type: str) -> Decimal:
    if key == 'living_area':
        return Decimal(unit.living_area or 0)
    if key == 'usable_area':
        return Decimal(unit.usable_area or 0)
    if key == 'total_area':
        return Decimal(unit.living_area or 0) + Decimal(unit.usable_area or 0)
    if key == 'units':
        return Decimal(1)
    if key == 'share':
        return Decimal(unit.share or 0)
    if key == 'consumption':
        return Decimal(unit.consumption.get(meter_type, 0) or 0)
    raise ValueError(f'unknown allocation key {key!r}')


def _weights(item: Item, key: str, units: dict, slots: list, period_days: int):
    """Per slot ``(weight for the split, basis to show)`` and the total basis to show.
    Returns None when the key gives no weight at all."""
    pairs = []
    out = item.excluded if key != 'direct' else frozenset()
    if key == 'persons':
        days = [0 if slot.unit_id in out else slot.person_days for slot in slots]
        pairs = [(Fraction(value), Decimal(value)) for value in days]
        total = Decimal(sum(days))
    elif key == 'direct':
        if item.unit_id not in units:
            return None
        pairs = [(Fraction(slot.days if slot.unit_id == item.unit_id else 0),
                  Decimal(slot.days if slot.unit_id == item.unit_id else 0)) for slot in slots]
        total = Decimal(sum(slot.days for slot in slots if slot.unit_id == item.unit_id))
    elif key == 'consumption' and any(slot.consumption is not None for slot in slots):
        # metered per occupancy: a reading at the change of tenants divides the unit exactly
        used = [Decimal(0) if slot.unit_id in out else Decimal((slot.consumption or {}).get(item.meter_type, 0) or 0)
                for slot in slots]
        pairs = [(Fraction(value), value) for value in used]
        total = sum(used, Decimal(0))
    else:
        for slot in slots:
            weight = Decimal(0) if slot.unit_id in out else _unit_weight(units[slot.unit_id], key, item.meter_type)
            # the weight of the unit, counted for the days of the slot
            pairs.append((Fraction(weight) * slot.days, weight * slot.days / period_days))
        total = sum((_unit_weight(unit, key, item.meter_type) for unit in units.values() if unit.id not in out),
                    Decimal(0))
    if sum(p[0] for p in pairs) <= 0:
        return None
    return pairs, total


def without_area(without: dict) -> list:
    """The sentences for ``Result.without``."""
    return [f'{label}: ohne {AREA_KEYS[key]} und deshalb nicht beteiligt an: {", ".join(labels)}.'
            for (label, key), labels in without.items()]


def allocate(first: datetime.date, last: datetime.date, units: list, slots: list, items: list) -> Result:
    """Split every item across the slots. ``units`` and ``slots`` belong to one object; the
    slots of each unit must cover the period without gaps and overlaps."""
    period_days = (last - first).days + 1
    by_id = {unit.id: unit for unit in units}
    shares, warnings, without = [], [], {}
    for unit in units:
        covered = sum(slot.days for slot in slots if slot.unit_id == unit.id)
        if covered != period_days:
            warnings.append(f'{unit.label}: Mietverträge und Leerstand decken {covered} statt {period_days} Tage ab.')
    for item in items:
        key, found, tried = item.key, None, set()
        while key not in tried:
            tried.add(key)
            found = _weights(item, key, by_id, slots, period_days)
            if found:
                break
            key = FALLBACK.get(key, 'units')
        if not found:
            warnings.append(f'{item.label}: Die Kosten ließen sich nach keinem Schlüssel verteilen.')
            continue
        if key != item.key:
            warnings.append(f'{item.label}: Der Schlüssel „{ALLOCATION_KEYS.get(item.key, item.key)}“ ergibt keine '
                            f'Anteile. Verteilt wurde nach „{ALLOCATION_KEYS[key]}“.')
        pairs, total = found
        if key in AREA_KEYS:
            for unit in units:
                if unit.expects_area and unit.id not in item.excluded and not _unit_weight(unit, key, item.meter_type):
                    without.setdefault((unit.label, key), []).append(item.label)
        weights = [p[0] for p in pairs]
        cents = money.allocate(item.amount_cents, weights)
        labor = money.allocate(item.labor_cents, weights) if item.labor_cents else [0] * len(weights)
        for slot, part, labor_part, (_, basis) in zip(slots, cents, labor, pairs):
            if part or basis:
                shares.append(Share(item.id, slot.key, part, labor_part, key, basis, total))
    return Result(shares, warnings + without_area(without), without)
