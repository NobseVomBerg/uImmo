# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""What an object brought in and cost, split by what its units are used for.

A house can be let in part, lived in by its owner in part and used by his own firm in part
(``choices.USES``). Each part is treated differently in his tax return, so he needs every cost
three times: whole, and what of it belongs to each use. This module does the arithmetic from the
bookings; nothing here is stored.

* What is booked to a lease belongs to the use of that lease.
* A cost of one unit belongs to the use of that unit.
* A cost of the whole object is spread over all units by the key of its cost type, with the
  arithmetic of the statement (:mod:`uimmo.billing.engine`) and with its keys: what tenants share
  is split here as it is split there. For the other costs see ``settlement.usual_key``.
* Income of the whole object without a lease counts as let; the page names the sum.

The use is that of the days a booking is for: its period, or the day it was paid. A repair in
February is the owner's if he moved out in June, whatever the flat is used for since.

A vacancy belongs to its flat: to the use that comes next, since a flat is renovated for whoever
moves in, or to the last one if nothing comes. A unit that never had an occupant counts as let.

The tax contained in a cost (``Bookings.VatCents``) goes with the cost. Tax on rents is no
subject of this app.
"""
import datetime
from collections import namedtuple
from decimal import Decimal

from . import leases, meters, money, properties
from .billing import engine, settlement
from .choices import USES
from .util import to_date

Cost = namedtuple('Cost', 'type_id unit_id')            # unit_id None: of the whole object


class _House:
    """An object with its units and everybody who ever had one of them."""

    def __init__(self, db, top: dict, all_leases: list):
        self.db, self.top = db, top
        self.units = properties.units_of(db, top['ID'])
        self.parts = [engine.Unit(unit['ID'], unit['Abbreviation'], Decimal(str(unit['LivingArea'] or 0)), Decimal(str(unit['UsableArea'] or 0)),
                                  unit['Share'] or 0, expects_area=unit['ObjectType'] not in properties.NO_LIVING_AREA) for unit in self.units]
        ids = {unit['ID'] for unit in self.units}
        self.leases_of, self.terms_of = {}, {}
        for lease in sorted((lease for lease in all_leases if lease['PropertyID'] in ids), key=lambda lease: lease['StartDate']):
            self.leases_of.setdefault(lease['PropertyID'], []).append(lease)
            self.terms_of[lease['ID']] = leases.terms(db, lease['ID'])
        self.left_out = settlement.exclusions(db, top['ID'])
        self._keys, self._used = {}, {}

    def key(self, cost_type) -> tuple:
        if cost_type['ID'] not in self._keys:
            self._keys[cost_type['ID']] = settlement.key_for(self.db, self.top['ID'], cost_type)
        return self._keys[cost_type['ID']]

    def slots(self, first: datetime.date, last: datetime.date) -> list:
        """``[(slot, use, because)]``. ``because`` is said of a vacancy: what its use follows from."""
        slots, lease_of = settlement.occupancies(self.units, self.leases_of, self.terms_of, first, last)
        return [(slot, leases.use_of(lease_of[slot.key]), '') if slot.key in lease_of else (slot, *self._vacant(slot)) for slot in slots]

    def _vacant(self, slot) -> tuple:
        after, before = None, None
        for lease in self.leases_of.get(slot.unit_id, ()):
            if to_date(lease['StartDate']) > slot.last:
                after = after or lease
            else:
                before = lease
        if after or before:
            return leases.use_of(after or before), 'danach' if after else 'davor'
        return 'let', 'nie'

    def consumption(self, unit_id: int, meter_type: str, first: datetime.date, last: datetime.date) -> tuple:
        wanted = (unit_id, meter_type, first, last)
        if wanted not in self._used:
            self._used[wanted] = meters.consumption(self.db, *wanted)
        return self._used[wanted]


def _add(sums: dict, use: str, cents: int) -> None:
    if cents:
        sums[use] = sums.get(use, 0) + cents


def _span(booking, key: str) -> tuple:
    """The days a booking is for. What was metered on a single day says little: such a cost goes by its year."""
    first = to_date(booking['PeriodFrom'] or booking['BookingDate'])
    if not booking['PeriodTo'] and key == 'consumption':
        return datetime.date(first.year, 1, 1), datetime.date(first.year, 12, 31)
    return first, to_date(booking['PeriodTo']) if booking['PeriodFrom'] and booking['PeriodTo'] else first


def overview(db, property_id, period=None, by_date: bool = True, all_leases: list = None) -> dict:
    """The bookings of an object in a period (None: all there are) by cost type and use.

    ``by_date``: those paid in the period, else those for it, as in the journal. ``all_leases``: ``leases.list_all``,
    for who asks for many objects. All sums are signed like the bookings, and ``vat`` counts what was paid as positive.

    ``rows``         per cost type ``Code``, ``Name``, ``Kind``, ``total``, ``by_use``, ``vat`` (both ``{use: cents}``), ``key`` (key and
                     meter type its part of the whole object goes by, or None) and ``direct`` (part of it belongs to a unit or a lease)
    ``income``, ``expense``, ``vat``     sums per use; ``income_total``, ``expense_total``
    ``occupied``     who had which unit in the period, and what for
    ``house_income`` what counts as let because it belongs to no unit
    ``notes``        sentences about what could not be split as wanted
    """
    top = properties.top_of(db, property_id)
    known = leases.list_all(db) if all_leases is None else all_leases
    house, use_of_lease = _House(db, top, known), {lease['ID']: leases.use_of(lease) for lease in known}
    scope = properties.scope_ids(db, top['ID'])
    has_units = len(scope) > 1
    day = 'b.BookingDate' if by_date else 'COALESCE(b.PeriodFrom, b.BookingDate)'
    bookings = db.q(
        f"SELECT b.* FROM Bookings b JOIN CostTypes c ON c.ID = b.CostTypeID WHERE c.Kind <> 'neutral' AND b.PropertyID IN "
        f"({', '.join('?' for _ in scope)})" + (f' AND {day} BETWEEN ? AND ?' if period else ''), (*scope, *(period or ())))
    types = {row['ID']: dict(row) for row in db.q('SELECT * FROM CostTypes ORDER BY SortOrder, ID')}
    rows = {}
    out = {'top': top, 'house_income': 0, 'notes': [], 'income': {}, 'expense': {}, 'vat': {}, 'income_total': 0, 'expense_total': 0}
    spans = {}                                          # (first, last) -> {Cost: [cents, tax]}
    for booking in bookings:
        kind, cents = types[booking['CostTypeID']], booking['AmountCents']
        tax = 0 if kind['Kind'] == 'income' else booking['VatCents'] if cents < 0 else -booking['VatCents']
        row = rows.setdefault(kind['ID'], {'ID': kind['ID'], 'Code': kind['Code'], 'Name': kind['Name'], 'Kind': kind['Kind'], 'total': 0,
                                           'by_use': {}, 'vat': {}, 'key': None, 'direct': False})
        row['total'] += cents
        whole = has_units and booking['PropertyID'] == top['ID']
        use = use_of_lease.get(booking['LeaseID'])
        if use is None and whole and kind['Kind'] == 'income':
            use = 'let'
            out['house_income'] += cents
        if use:
            row['direct'] = True
            _add(row['by_use'], use, cents)
            _add(row['vat'], use, tax)
            continue
        if whole:
            row['key'] = house.key(kind)
        else:
            row['direct'] = True
        costs = spans.setdefault(_span(booking, row['key'][0] if whole else ''), {})
        sums = costs.setdefault(Cost(kind['ID'], None if whole else booking['PropertyID']), [0, 0])
        sums[0] += cents
        sums[1] += tax
    without = {}
    for (first, last), costs in sorted(spans.items()):
        _split(house, first, last, costs, types, rows, out['notes'], without)
    out['notes'] += engine.without_area(without)
    out['rows'] = [rows[number] for number in types if number in rows]
    for row in out['rows']:
        out[f"{row['Kind']}_total"] += row['total']
        for use, cents in row['by_use'].items():
            _add(out[row['Kind']], use, cents)
        for use, cents in row['vat'].items():
            _add(out['vat'], use, cents)
    days = [booking['BookingDate'] for booking in bookings]
    shown = period or ((min(days), max(days)) if days else None)
    out['occupied'] = [
        {'unit': next(unit['Abbreviation'] for unit in house.units if unit['ID'] == slot.unit_id), 'unit_id': slot.unit_id,
         'lease': slot.lease_id, 'who': slot.label, 'first': slot.first.isoformat(), 'last': slot.last.isoformat(), 'use': use, 'because': because}
        for slot, use, because in (house.slots(to_date(shown[0]), to_date(shown[1])) if shown else ())]
    out['without_unit'] = leases.without_unit(db, top['ID'], shown) if shown else []
    return out


def _split(house: _House, first, last, costs: dict, types: dict, rows: dict, notes: list, without: dict) -> None:
    """Spread the costs for one span of days over the units, and add the parts to ``rows`` under the use of each."""
    items, metered = [], set()
    for number, (cost, (cents, tax)) in enumerate(costs.items()):
        key, meter_type = house.key(types[cost.type_id]) if cost.unit_id is None else ('direct', '')
        if key == 'consumption':
            metered.add(meter_type)
        # what the engine calls labour is a second amount split like the first: here it is the tax
        items.append(engine.Item(number, types[cost.type_id]['Name'], cents, key, meter_type, cost.unit_id, labor_cents=tax,
                                 excluded=frozenset(house.left_out.get(cost.type_id, ())) if cost.unit_id is None else frozenset()))
    occupied = house.slots(first, last)
    use_of = {slot.key: use for slot, use, _ in occupied}
    for slot, _, _ in occupied:
        slot.consumption = {}
        for meter_type in metered:
            slot.consumption[meter_type], said = house.consumption(slot.unit_id, meter_type, slot.first, slot.last)
            unit = next(part.label for part in house.parts if part.id == slot.unit_id)
            notes += [note for note in (f'{unit}: {text}' for text in said) if note not in notes]
    result = engine.allocate(first, last, house.parts, [slot for slot, _, _ in occupied], items)
    for place, labels in result.without.items():
        known = without.setdefault(place, [])
        known += [label for label in labels if label not in known]
    said = set(engine.without_area(result.without))
    notes += [note for note in result.warnings if note not in said and note not in notes]
    for number, cost in enumerate(costs):
        row = rows[cost.type_id]
        for share in result.shares:
            if share.item_id == number:
                _add(row['by_use'], use_of[share.slot_key], share.cents)
                _add(row['vat'], use_of[share.slot_key], share.labor_cents)
        lost = costs[cost][0] - sum(share.cents for share in result.shares if share.item_id == number)
        if lost:
            notes.append(f"{row['Name']}: {money.fmt(lost)} ließen sich keiner Nutzung zuordnen.")


def uses_of(found: dict) -> list:
    """The uses an overview has something to say about, in their order."""
    seen = {*found['income'], *found['expense'], *(row['use'] for row in found['occupied'])}
    return [use for use in USES if use in seen] or ['let']
