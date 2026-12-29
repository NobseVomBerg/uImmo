# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Operating cost statements: from bookings to a statement per tenant.

A statement (``Settlements``) belongs to one whole object and one period of at most a year.

* Its **items** (``SettlementItems``) are collected from the bookings: every allocatable cost
  type that was booked to the object or one of its units, for a period that starts within the
  statement's period. A cost booked to the object is spread over all units by the key of its
  cost type; a cost booked to a unit goes to that unit alone. An item's amount can be
  overridden by hand (``IsManual``), items can be added and switched off.
* ``compute`` turns the items, the leases, the meter readings and the advance payments into a
  result per occupancy. Nothing is stored; the page shows it as a preview.
* A unit can be left out of a cost type (``PropertyCostExclusions``): the others share it.
* An occupancy by the owner himself (a lease with ``IsOwnUse``) counts like a tenant when the
  cost is spread, but its share stays with the owner and no letter is written.
* The owner of a flat in a condominium gets the cost of his flat from the statement of the
  property manager. ``add_statement_items`` takes its positions as direct costs of the flat.
* ``finalize`` freezes the statement: the results are stored, a PDF per lease is written and
  filed as a document, and the items can no longer be edited until the statement is reopened.
* The advance that follows from the result - proposed, in the letter, in the lease - is worked
  out in :mod:`uimmo.billing.advances`.
"""
import datetime
import json
import re
from decimal import Decimal

from .. import files, lease_of, leases, meters, money, properties
from ..choices import ALLOCATION_KEYS, METER_TYPES
from ..errors import NotFound, ValidationError
from ..util import days_inclusive, fmt_date, fold, now, overlap, to_date
from . import advances, engine

MAX_DAYS = 366

#: Monthly fees for cable, television and internet were operating costs up to the last of these days (section 2 no. 15 a and b of the
#: Betriebskostenverordnung). What is left of that number: power, the check of an aerial, the charge for making fibre available.
CABLE_NUMBER, CABLE_UNTIL, CABLE_AFTER = 15, '2024-06-30', '2024-07-01'
_CABLE = re.compile(r'\b(?:kabel|breitband|internet|fernseh|glasfaser)')
_STILL_PASSED_ON = re.compile(r'strom|bereitstellung|wartung|pruefung')


def list_all(db, property_ids=None) -> list:
    rows = [dict(r) for r in db.q(
        'SELECT s.*, p.Abbreviation, p.Name AS PropertyName FROM Settlements s JOIN Properties p ON p.ID = s.PropertyID '
        'ORDER BY s.PeriodFrom DESC, s.ID DESC')]
    if property_ids is not None:
        rows = [r for r in rows if r['PropertyID'] in property_ids]
    return rows


def get(db, settlement_id) -> dict:
    row = db.get('Settlements', settlement_id)
    if row is None:
        raise NotFound('settlement')
    return dict(row)


def _draft(db, settlement_id) -> dict:
    settlement = get(db, settlement_id)
    if settlement['Status'] != 'draft':
        raise ValidationError('Die Abrechnung ist abgeschlossen. Zum Ändern muss sie wieder geöffnet werden.')
    return settlement


def create(db, property_id, period_from: str, period_to: str, advance_mode: str = 'paid', title: str = '') -> int:
    if db.get('Properties', property_id) is None:
        raise ValidationError('Bitte ein Objekt wählen.', 'PropertyID')
    top = properties.top_of(db, property_id)
    first, last = to_date(period_from), to_date(period_to)
    if first is None or last is None or last < first:
        raise ValidationError('Der Abrechnungszeitraum ist ungültig.', 'PeriodFrom')
    if (last - first).days + 1 > MAX_DAYS:
        raise ValidationError('Ein Abrechnungszeitraum umfasst höchstens ein Jahr.', 'PeriodTo')
    if advance_mode not in ('paid', 'agreed'):
        advance_mode = 'paid'
    if not title:
        whole_year = first.month == 1 and first.day == 1 and last.month == 12 and last.day == 31
        span = str(first.year) if whole_year else f"{first.strftime('%d.%m.%Y')} – {last.strftime('%d.%m.%Y')}"
        title = f"Betriebskostenabrechnung {span} {top['Abbreviation']}"
    with db.tx():
        settlement_id = db.insert('Settlements', {
            'PropertyID': top['ID'], 'PeriodFrom': first.isoformat(), 'PeriodTo': last.isoformat(),
            'Title': title[:150], 'AdvanceMode': advance_mode})
        rebuild_items(db, settlement_id)
        db.log('insert', 'Settlements', settlement_id, title)
    return settlement_id


def update(db, settlement_id, title: str, advance_mode: str, notes: str) -> None:
    _draft(db, settlement_id)
    if advance_mode not in ('paid', 'agreed'):
        raise ValidationError('Unbekannte Art der Vorauszahlungen.', 'AdvanceMode')
    with db.tx():
        db.update('Settlements', settlement_id, {'Title': title.strip()[:150] or 'Betriebskostenabrechnung',
                                                 'AdvanceMode': advance_mode, 'Notes': notes[:2000]})


def delete(db, settlement_id, today: str = None) -> None:
    settlement = get(db, settlement_id)
    with db.tx():
        advances.take_back(db, settlement, today)
        _drop_documents(db, settlement_id)
        db.execute("DELETE FROM DocumentLinks WHERE EntityType = 'Settlement' AND EntityID = ?", (settlement_id,))
        db.delete('Settlements', settlement_id)
        db.log('delete', 'Settlements', settlement_id, settlement['Title'])


# ── items ────────────────────────────────────────────────────────────────────

def usual_key(cost_type) -> tuple:
    """Allocation key and meter type of a cost type where the object has no choice of its own. A cost no tenant shares has
    none by itself; the overview of a year splits it by all the space there is."""
    if cost_type['AllocationKey'] == 'direct' and not cost_type['IsAllocatable']:
        return 'total_area', ''
    return cost_type['AllocationKey'], cost_type['MeterType']


def key_for(db, top_id: int, cost_type) -> tuple:
    """Allocation key and meter type of a cost type on an object: the object's own choice, else the usual one."""
    own = db.one('SELECT AllocationKey, MeterType FROM PropertyCostKeys WHERE PropertyID = ? AND CostTypeID = ?',
                 (top_id, cost_type['ID']))
    if own:
        return own['AllocationKey'], own['MeterType']
    return usual_key(cost_type)


def exclusions(db, top_id) -> dict:
    """``{cost type ID: set of unit IDs}``: the units of an object that take no part in a cost type."""
    out = {}
    for row in db.q('SELECT e.PropertyID, e.CostTypeID FROM PropertyCostExclusions e '
                    'JOIN Properties p ON p.ID = e.PropertyID WHERE p.ParentID = ?', (top_id,)):
        out.setdefault(row['CostTypeID'], set()).add(row['PropertyID'])
    return out


def set_exclusions(db, top_id, cost_type_id, unit_ids) -> None:
    """Store which units of an object take no part in a cost type. At least one unit must remain."""
    units = {r['ID'] for r in db.q('SELECT ID FROM Properties WHERE ParentID = ?', (top_id,))}
    chosen = {int(u) for u in unit_ids if u} & units
    if chosen and chosen == units:
        raise ValidationError('Mindestens eine Einheit muss die Kosten tragen.')
    with db.tx():
        for unit_id in units:
            db.execute('DELETE FROM PropertyCostExclusions WHERE PropertyID = ? AND CostTypeID = ?',
                       (unit_id, cost_type_id))
        for unit_id in sorted(chosen):
            db.execute('INSERT INTO PropertyCostExclusions (PropertyID, CostTypeID) VALUES (?, ?)',
                       (unit_id, cost_type_id))


def same_key(one: tuple, other: tuple) -> bool:
    """Whether two ``(key, meter type)`` share costs alike. The meter type only means something where consumption counts."""
    return one[0] == other[0] and (one[0] != 'consumption' or one[1] == other[1])


def set_keys(db, top_id, choices: dict) -> tuple:
    """Store how an object shares its costs: ``{cost type ID: (key, meter type, IDs of the units that take no part)}``. All
    of them or, if one cannot be, none.

    A draft goes along: where a position still had the key of the object it gets the new one. A key that was chosen in the
    draft stays (:func:`other_keys` names it), and a finished statement is not touched. Returns how many cost types changed
    and the titles of the drafts that followed."""
    changed, drafts = 0, {}
    left_out = exclusions(db, top_id)
    with db.tx():
        for cost_type_id, (key, meter_type, without) in choices.items():
            cost_type = db.get('CostTypes', cost_type_id)
            if cost_type is None:
                raise NotFound('cost type')
            if key not in ALLOCATION_KEYS or key == 'direct' or key == 'consumption' and meter_type not in METER_TYPES:
                raise ValidationError(f"{cost_type['Name']}: Bitte einen Umlageschlüssel wählen.")
            before, new = key_for(db, top_id, cost_type), (key, meter_type if key == 'consumption' else '')
            try:
                set_exclusions(db, top_id, cost_type_id, without)
            except ValidationError as error:
                raise ValidationError(f"{cost_type['Name']}: {error.message}") from None
            other_units = left_out.get(cost_type_id, set()) != {int(unit) for unit in without if unit}
            if same_key(before, new) and not other_units:
                continue
            changed += 1
            db.execute('DELETE FROM PropertyCostKeys WHERE PropertyID = ? AND CostTypeID = ?', (top_id, cost_type_id))
            if not same_key(new, usual_key(cost_type)):
                db.insert('PropertyCostKeys', {'PropertyID': top_id, 'CostTypeID': cost_type_id, 'AllocationKey': new[0], 'MeterType': new[1]})
            for item in db.q("SELECT i.*, s.Title FROM SettlementItems i JOIN Settlements s ON s.ID = i.SettlementID WHERE s.PropertyID = ? "
                             "AND s.Status = 'draft' AND i.CostTypeID = ? AND i.UnitID IS NULL AND i.DocumentID IS NULL", (top_id, cost_type_id)):
                follows = same_key((item['AllocationKey'], item['MeterType']), before) and not same_key(before, new)
                if follows:
                    db.update('SettlementItems', item['ID'], {'AllocationKey': new[0], 'MeterType': new[1]})
                if follows or other_units:
                    drafts[item['SettlementID']] = item['Title']
        if changed:
            db.log('update', 'Properties', top_id, f'Umlageschlüssel ({changed})')
    return changed, [drafts[number] for number in sorted(drafts)]


def other_keys(db, settlement_id) -> list:
    """The positions of a draft that are shared by another key than the object says: ``[(item, key, meter type)]`` with
    what the object says. The user chose it here, or the object got its key before drafts went along."""
    settlement = get(db, settlement_id)
    if settlement['Status'] != 'draft':
        return []
    found = []
    for item in items(db, settlement_id):
        if item['UnitID'] is None and item['DocumentID'] is None:
            usual = key_for(db, settlement['PropertyID'], db.get('CostTypes', item['CostTypeID']))
            if not same_key(usual, (item['AllocationKey'], item['MeterType'])):
                found.append((item, *usual))
    return found


def take_keys(db, settlement_id) -> int:
    """Share the positions of a draft the way its object says. Returns how many changed."""
    _draft(db, settlement_id)
    found = other_keys(db, settlement_id)
    with db.tx():
        for item, key, meter_type in found:
            db.update('SettlementItems', item['ID'], {'AllocationKey': key, 'MeterType': meter_type})
    return len(found)


def rebuild_items(db, settlement_id) -> None:
    """Bring the items in line with the bookings. Amounts set by hand stay as they are, and so
    do the items taken from a statement of the property manager."""
    settlement = _draft(db, settlement_id)
    top_id = settlement['PropertyID']
    scope = properties.scope_ids(db, top_id)
    marks = ', '.join('?' for _ in scope)
    booked = db.q(
        f'SELECT b.CostTypeID, CASE WHEN b.PropertyID = ? THEN NULL ELSE b.PropertyID END AS UnitID, '
        f'-SUM(b.AmountCents) AS Cost, SUM(b.LaborCents) AS Labor FROM Bookings b '
        f'JOIN CostTypes c ON c.ID = b.CostTypeID WHERE c.IsAllocatable = 1 AND b.PropertyID IN ({marks}) '
        f'AND COALESCE(b.PeriodFrom, b.BookingDate) BETWEEN ? AND ? GROUP BY b.CostTypeID, UnitID',
        (top_id, *scope, settlement['PeriodFrom'], settlement['PeriodTo']))
    existing = {(r['CostTypeID'], r['UnitID']): dict(r)
                for r in db.q('SELECT * FROM SettlementItems WHERE SettlementID = ? AND DocumentID IS NULL',
                              (settlement_id,))}
    seen = set()
    with db.tx():
        for row in booked:
            cost_type = db.get('CostTypes', row['CostTypeID'])
            ident = (row['CostTypeID'], row['UnitID'])
            seen.add(ident)
            if ident in existing:
                values = {'BookedCents': row['Cost']}
                if not existing[ident]['IsManual']:
                    values.update(AmountCents=row['Cost'], LaborCents=row['Labor'] or 0)
                db.update('SettlementItems', existing[ident]['ID'], values)
                continue
            key, meter_type = ('direct', '') if row['UnitID'] else key_for(db, top_id, cost_type)
            db.insert('SettlementItems', {
                'SettlementID': settlement_id, 'CostTypeID': row['CostTypeID'], 'UnitID': row['UnitID'],
                'Label': cost_type['Name'], 'AmountCents': row['Cost'], 'BookedCents': row['Cost'],
                'AllocationKey': key, 'MeterType': meter_type, 'LaborCents': row['Labor'] or 0,
                'SortOrder': cost_type['SortOrder']})
        for ident, item in existing.items():
            if ident in seen:
                continue
            if item['IsManual']:
                db.update('SettlementItems', item['ID'], {'BookedCents': 0})
            else:
                db.delete('SettlementItems', item['ID'])


def items(db, settlement_id) -> list:
    return [dict(r) for r in db.q(
        'SELECT i.*, c.Name AS CostTypeName, c.BetrKVNo, u.Abbreviation AS UnitAbbreviation FROM SettlementItems i '
        'JOIN CostTypes c ON c.ID = i.CostTypeID LEFT JOIN Properties u ON u.ID = i.UnitID '
        'WHERE i.SettlementID = ? ORDER BY i.SortOrder, i.ID', (settlement_id,))]


def save_item(db, settlement_id, item_id, values: dict) -> int:
    """Insert (``item_id`` None) or change an item of a draft."""
    settlement = _draft(db, settlement_id)
    if values.get('AllocationKey') not in ALLOCATION_KEYS:
        raise ValidationError('Bitte einen Umlageschlüssel wählen.', 'AllocationKey')
    if values['AllocationKey'] == 'consumption' and values.get('MeterType') not in METER_TYPES:
        raise ValidationError('Der Schlüssel „Verbrauch“ braucht eine Zählerart.', 'MeterType')
    if values['AllocationKey'] != 'consumption':
        values['MeterType'] = ''
    unit_id = values.get('UnitID') or None
    if values['AllocationKey'] == 'direct':
        if unit_id is None or unit_id not in properties.scope_ids(db, settlement['PropertyID']):
            raise ValidationError('Die Direktzuordnung braucht eine Einheit dieses Objekts.', 'UnitID')
    else:
        unit_id = None
    values['UnitID'] = unit_id
    if not isinstance(values.get('AmountCents'), int):
        raise ValidationError('Der Betrag fehlt.', 'AmountCents')
    values['LaborCents'] = values.get('LaborCents') or 0
    if values['LaborCents'] < 0 or values['LaborCents'] > abs(values['AmountCents']):
        raise ValidationError('Der Lohnanteil ist größer als der Betrag.', 'LaborCents')
    with db.tx():
        if item_id is None:
            cost_type = db.get('CostTypes', values.get('CostTypeID'))
            if cost_type is None:
                raise ValidationError('Bitte eine Kostenart wählen.', 'CostTypeID')
            values.setdefault('Label', cost_type['Name'])
            values['Label'] = values['Label'] or cost_type['Name']
            item_id = db.insert('SettlementItems', {**values, 'SettlementID': settlement_id, 'IsManual': 1,
                                                    'SortOrder': cost_type['SortOrder']})
        else:
            current = db.one('SELECT * FROM SettlementItems WHERE ID = ? AND SettlementID = ?', (item_id, settlement_id))
            if current is None:
                raise NotFound('item')
            values.pop('CostTypeID', None)
            values['IsManual'] = int(values['AmountCents'] != current['BookedCents'] or bool(current['IsManual'])
                                     and current['BookedCents'] == 0)
            db.update('SettlementItems', item_id, values)
    return item_id


def add_statement_items(db, settlement_id, document_id, unit_id, lines: list) -> int:
    """Take positions of a statement of the property manager into a draft, as direct costs of
    one unit. ``lines``: dicts with ``CostTypeID``, ``AmountCents`` (the share of the unit) and
    optionally ``Label``, ``SourceTotalCents`` (cost of the whole house), ``SourceKey`` (its key
    as the statement names it), ``LaborCents``. What was taken from the same document for the
    same unit before is replaced. Returns how many items the draft got."""
    settlement = _draft(db, settlement_id)
    if db.get('Documents', document_id) is None:
        raise NotFound('document')
    units = {u['ID'] for u in properties.units_of(db, settlement['PropertyID'])}
    if unit_id not in units:
        raise ValidationError('Bitte die Einheit wählen, für die die Abrechnung gilt.', 'UnitID')
    rows = []
    for line in lines:
        cost_type = db.get('CostTypes', line.get('CostTypeID'))
        if cost_type is None:
            raise ValidationError('Bitte zu jedem gewählten Posten eine Kostenart wählen.', 'CostTypeID')
        if not isinstance(line.get('AmountCents'), int):
            raise ValidationError('Der Betrag fehlt.', 'AmountCents')
        labor = line.get('LaborCents') or 0
        if labor < 0 or labor > abs(line['AmountCents']):
            raise ValidationError('Der Lohnanteil ist größer als der Betrag.', 'LaborCents')
        rows.append({'SettlementID': settlement_id, 'CostTypeID': cost_type['ID'], 'UnitID': unit_id,
                     'Label': (line.get('Label') or cost_type['Name'])[:120], 'AmountCents': line['AmountCents'],
                     'BookedCents': 0, 'AllocationKey': 'direct', 'MeterType': '', 'LaborCents': labor,
                     'IsIncluded': 1, 'IsManual': 1, 'SortOrder': cost_type['SortOrder'], 'DocumentID': document_id,
                     'SourceTotalCents': line.get('SourceTotalCents'), 'SourceKey': (line.get('SourceKey') or '')[:60]})
    if not rows:
        raise ValidationError('Es ist kein Posten gewählt.')
    with db.tx():
        db.execute('DELETE FROM SettlementItems WHERE SettlementID = ? AND DocumentID = ? AND UnitID = ?',
                   (settlement_id, document_id, unit_id))
        for row in rows:
            db.insert('SettlementItems', row)
        db.log('update', 'Settlements', settlement_id, f'{len(rows)} Posten aus Dokument {document_id}')
    return len(rows)


def statement_documents(db, settlement_id) -> list:
    """The statements of a property manager that belong to the object of a settlement or to one
    of its units and do not clearly cover another year. Document rows with ``Taken``: how many
    items of this settlement came from the document."""
    settlement = get(db, settlement_id)
    scope = properties.scope_ids(db, settlement['PropertyID'])
    marks = ', '.join('?' for _ in scope)
    rows = db.q(
        f"SELECT d.*, (SELECT COUNT(*) FROM SettlementItems i WHERE i.SettlementID = ? AND i.DocumentID = d.ID) AS Taken "
        f"FROM Documents d WHERE (',' || d.DocumentTypes || ',') LIKE '%,weg_statement,%' AND (d.PropertyID IN ({marks}) "
        f"OR EXISTS (SELECT 1 FROM DocumentLinks l WHERE l.DocumentID = d.ID AND l.EntityType = 'Property' "
        f"AND l.EntityID IN ({marks}))) ORDER BY d.DocumentDate, d.ID", (settlement_id, *scope, *scope))
    return [dict(r) for r in rows
            if not r['PeriodFrom'] or overlap(r['PeriodFrom'], r['PeriodTo'] or r['PeriodFrom'],
                                              settlement['PeriodFrom'], settlement['PeriodTo'])]


def crossing(db, settlement_id) -> list:
    """Costs for days of this statement and for days beyond it. A booking counts as a whole where its period starts, so they
    need a look: split them at their payment, or put another amount into the item.

    A bill stands here once, however it was paid: a yearly bill from July to June has its instalments and the rest at the
    end, and only together they say anything. ``[{'Kind', 'ID', 'Label', 'PeriodFrom', 'PeriodTo', 'AmountCents',
    'ShareCents', 'BookedCents', 'IsOpen'}]``: the record, what of it is booked to this object, the part of that for the
    days of the statement, what counts in the statement now, and whether a booking itself reaches beyond the period."""
    from .. import receipts
    settlement = get(db, settlement_id)
    first, last = settlement['PeriodFrom'], settlement['PeriodTo']
    scope = properties.scope_ids(db, settlement['PropertyID'])
    booked = [dict(r) for r in db.q(
        'SELECT b.*, c.Name AS CostTypeName FROM Bookings b JOIN CostTypes c ON c.ID = b.CostTypeID WHERE c.IsAllocatable = 1 '
        f"AND b.PropertyID IN ({', '.join('?' for _ in scope)}) ORDER BY b.BookingDate, b.ID", tuple(scope))]

    def reaches_out(row) -> bool:
        return bool(row['PeriodFrom'] and row['PeriodTo'] and row['PeriodFrom'] <= last and row['PeriodTo'] >= first
                    and (row['PeriodFrom'] < first or row['PeriodTo'] > last))

    def entry(kind: str, row_id: int, label: str, row, rows: list) -> dict:
        cents = -sum(b['AmountCents'] for b in rows)
        inside = days_inclusive(*overlap(row['PeriodFrom'], row['PeriodTo'], first, last))
        share = money.allocate(abs(cents), [inside, days_inclusive(row['PeriodFrom'], row['PeriodTo']) - inside])[0]
        return {'Kind': kind, 'ID': row_id, 'Label': label, 'PeriodFrom': row['PeriodFrom'], 'PeriodTo': row['PeriodTo'],
                'AmountCents': cents, 'ShareCents': share if cents >= 0 else -share,
                'BookedCents': -sum(b['AmountCents'] for b in rows if first <= (b['PeriodFrom'] or b['BookingDate']) <= last),
                'IsOpen': any(reaches_out(b) for b in rows)}

    out, of_bill = [], set()
    for doc in db.q(f'SELECT d.* FROM Documents d WHERE {files.BILL} AND d.PeriodFrom IS NOT NULL ORDER BY d.DocumentDate, d.ID'):
        if not reaches_out(doc):
            continue
        paid = {(p['EntityType'], p['EntityID']): p['AmountCents'] for p in receipts.payments_of(db, doc['ID'])}
        rows = [b for b in booked if ('Booking', b['ID']) in paid or ('Transaction', b['TransactionID']) in paid]
        # a part of the payments proves nothing: they are the amount, or no other one in the period of the bill is left
        whole = abs(sum(paid.values())) == abs(doc['AmountCents'] or 0) or len(paid) > 1 and not receipts.movements_for(db, doc)
        if not rows or not whole:
            continue
        of_bill |= {b['ID'] for b in rows}
        found = entry('Document', doc['ID'], doc['Description'] or doc['OriginalName'], doc, rows)
        decided = all(b['PeriodFrom'] and not reaches_out(b) for b in rows)         # every part has days of its own
        if not decided and found['ShareCents'] != found['BookedCents']:
            out.append(found)
    for b in booked:
        if b['ID'] not in of_bill and reaches_out(b):
            kind, row_id = ('Transaction', b['TransactionID']) if b['TransactionID'] else ('Booking', b['ID'])
            out.append(entry(kind, row_id, b['Text'] or b['CostTypeName'], b, [b]))
    return out


def delete_item(db, settlement_id, item_id) -> None:
    _draft(db, settlement_id)
    with db.tx():
        db.execute('DELETE FROM SettlementItems WHERE ID = ? AND SettlementID = ?', (item_id, settlement_id))


# ── computing ────────────────────────────────────────────────────────────────

def _decimal(value) -> Decimal:
    return Decimal(str(value)) if value is not None else Decimal(0)


def person_days(terms: list, first: datetime.date, last: datetime.date) -> int:
    """Persons times days between two days, following the persons of the terms of a lease."""
    if not terms:
        return (last - first).days + 1
    total = 0
    for index, term in enumerate(terms):
        start = first if index == 0 else max(first, to_date(term['ValidFrom']))
        end = last if index == len(terms) - 1 else min(last, to_date(terms[index + 1]['ValidFrom'])
                                                       - datetime.timedelta(days=1))
        if start <= end:
            total += term['Persons'] * ((end - start).days + 1)
    return total


def occupancies(units: list, leases_of: dict, terms_of: dict, first: datetime.date, last: datetime.date) -> tuple:
    """Who has each unit from ``first`` to ``last``, vacancies included: the slots of the engine and ``{key of a slot: its
    lease}``. ``leases_of``: unit ID -> its leases by their start; ``terms_of``: lease ID -> its rents."""
    slots, lease_of = [], {}
    for unit in units:
        cursor, gap = first, 0
        for lease in leases_of.get(unit['ID'], ()):
            shared = overlap(lease['StartDate'], lease['EndDate'], first, last)
            if not shared or shared[0] < cursor:
                continue
            if shared[0] > cursor:
                gap += 1
                slots.append(engine.Slot(f"V{unit['ID']}-{gap}", unit['ID'], None, cursor,
                                         shared[0] - datetime.timedelta(days=1), 0, 'Leerstand'))
            key = f"L{lease['ID']}"
            slots.append(engine.Slot(key, unit['ID'], lease['ID'], shared[0], shared[1],
                                     person_days(terms_of[lease['ID']], shared[0], shared[1]),
                                     leases.who(lease) if lease['IsOwnUse'] else lease['Tenants']))
            lease_of[key] = lease
            cursor = shared[1] + datetime.timedelta(days=1)
        if cursor <= last:
            gap += 1
            slots.append(engine.Slot(f"V{unit['ID']}-{gap}", unit['ID'], None, cursor, last, 0, 'Leerstand'))
    return slots, lease_of


def _advances(db, settlement, lease, slot) -> int:
    if settlement['AdvanceMode'] == 'agreed':
        return leases.agreed_advances(db, lease, slot.first.isoformat(), slot.last.isoformat())
    return leases.paid_advances(db, lease, settlement['PeriodFrom'], settlement['PeriodTo'])


def compute(db, settlement_id) -> dict:
    """Everything a statement shows, computed from the current data."""
    settlement = get(db, settlement_id)
    top = properties.get(db, settlement['PropertyID'])
    first, last = to_date(settlement['PeriodFrom']), to_date(settlement['PeriodTo'])
    unit_rows = properties.units_of(db, top['ID'])
    all_items = items(db, settlement_id)
    included = [i for i in all_items if i['IsIncluded']]
    warnings = []

    meter_types = {i['MeterType'] for i in included if i['AllocationKey'] == 'consumption'}
    units = [engine.Unit(row['ID'], row['Abbreviation'], _decimal(row['LivingArea']), _decimal(row['UsableArea']),
                         row['Share'] or 0, expects_area=row['ObjectType'] not in properties.NO_LIVING_AREA)
             for row in unit_rows]
    leases_of, terms_of = {}, {}
    for lease in leases.list_all(db, property_ids=[row['ID'] for row in unit_rows], period=(first, last)):
        leases_of.setdefault(lease['PropertyID'], []).append(lease)
        terms_of[lease['ID']] = leases.terms(db, lease['ID'])
    slots, lease_of = occupancies(unit_rows, leases_of, terms_of, first, last)
    abbreviation = {row['ID']: row['Abbreviation'] for row in unit_rows}
    left_out = exclusions(db, top['ID'])
    for item in all_items:
        spread = item['AllocationKey'] != 'direct' and item['UnitID'] is None
        item['ExcludedIDs'] = frozenset(u for u in left_out.get(item['CostTypeID'], ()) if u in abbreviation) \
            if spread else frozenset()
        item['Excluded'] = sorted(abbreviation[u] for u in item['ExcludedIDs'])
    for slot in slots:
        slot.consumption = {}
        for meter_type in meter_types:
            used, notes = meters.consumption(db, slot.unit_id, meter_type, slot.first, slot.last)
            slot.consumption[meter_type] = used
            for note in notes:
                text = f'{abbreviation[slot.unit_id]}: {note}'
                if text not in warnings:
                    warnings.append(text)
    result = engine.allocate(first, last, units, slots, [
        engine.Item(i['ID'], i['Label'], i['AmountCents'], i['AllocationKey'], i['MeterType'], i['UnitID'],
                    i['LaborCents'], i['ExcludedIDs']) for i in included])
    warnings.extend(result.warnings)

    item_by_id = {i['ID']: i for i in all_items}
    unit_by_id = {u['ID']: u for u in unit_rows}
    rows = []
    for slot in slots:
        shares = result.of_slot(slot.key)
        lease = lease_of.get(slot.key)
        own_use = bool(lease and lease['IsOwnUse'])
        cost = sum(s.cents for s in shares)
        advance = _advances(db, settlement, lease, slot) if lease and not own_use else 0
        rows.append({
            'slot': slot, 'unit': unit_by_id[slot.unit_id], 'lease': lease, 'own_use': own_use,
            'tenants': slot.label if lease else 'Leerstand (Eigentümer)',
            'lines': [{'item': item_by_id[s.item_id], 'share': s} for s in shares],
            'cost_cents': cost, 'labor_cents': sum(s.labor_cents for s in shares),
            'advance_cents': advance, 'balance_cents': cost - advance, 'new_advance': None})
    hints = []
    tax = db.val("SELECT ID FROM CostTypes WHERE Code = 'GRUNDSTEUER'")
    for unit in unit_rows:
        from_paper = any(i['DocumentID'] and i['UnitID'] == unit['ID'] for i in included)
        if from_paper and not any(i['CostTypeID'] == tax and i['UnitID'] in (None, unit['ID']) for i in included):
            hints.append(f"{unit['Abbreviation']}: Es ist keine Grundsteuer angesetzt. Die Abrechnung einer "
                         'Hausverwaltung enthält sie in der Regel nicht.')
    total = sum(i['AmountCents'] for i in included)
    allocated = sum(r['cost_cents'] for r in rows)
    if allocated != total:
        warnings.append(f'Von {money.fmt(total)} wurden {money.fmt(allocated)} verteilt.')
    computed = {'settlement': settlement, 'property': top, 'first': first, 'last': last,
                'period_days': (last - first).days + 1, 'units': units, 'slots': slots, 'items': all_items,
                'rows': rows, 'warnings': warnings, 'hints': hints, 'total_cents': total,
                'without_unit': leases.without_unit(db, top['ID'], (first, last)),
                'tenant_cents': sum(r['cost_cents'] for r in rows if r['lease'] and not r['own_use']),
                'own_use_cents': sum(r['cost_cents'] for r in rows if r['own_use']),
                'vacancy_cents': sum(r['cost_cents'] for r in rows if not r['lease'])}
    if settlement['Status'] == 'draft':                     # a finished one remembers what it said (``advances.entered``)
        for row in rows:
            row['new_advance'] = advances.in_letter(db, computed, row)
    return computed


# ── letters ──────────────────────────────────────────────────────────────────

def has_letter(row: dict) -> bool:
    """A lease that carries no cost and paid no advance (a garage) gets no letter, and the owner does not write to himself."""
    return bool(row['lease'] and not row['own_use'] and (row['cost_cents'] or row['advance_cents']))


def without_advance(db, computed: dict) -> list:
    """The rows of tenants whose lease names no advance for the time they were there and who have paid none. Their letters ask for
    all of the costs, which is wrong wherever the advance is a part of a rent that was entered as one sum."""
    return [row for row in computed['rows'] if row['lease'] and not row['own_use'] and row['cost_cents'] > 0 and not row['advance_cents']
            and not leases.agreed_advances(db, row['lease'], row['slot'].first.isoformat(), row['slot'].last.isoformat())]


def loose_payments(db, computed: dict) -> list:
    """The rows of those for whom a rent or an advance of that time is booked, or may be, that names no lease (:func:`uimmo.lease_of.loose`).
    The advance that counts as paid is too low by it, and the letter would ask for it once more."""
    if computed['settlement']['AdvanceMode'] != 'paid':
        return []
    rows, first, last = [row for row in computed['rows'] if row['lease']], computed['first'].isoformat(), computed['last'].isoformat()
    found, codes = lease_of.loose(db, {row['unit']['ID'] for row in rows}), (leases.WHOLE_RENT, *leases.ADVANCE_CODES)
    return [row for row in rows if any(one['Code'] in codes and first <= (one['PeriodFrom'] or one['BookingDate']) <= last
                                       for those in found.get(row['lease']['ID'], ()) for one in those)]


def cable_fees(db, computed: dict) -> list:
    """The positions that charge the tenant of a flat for cable or internet after June 2024: ``[(item, cents)]``. ``cents`` is the part
    of the amount for the time after it, or None if that cannot be told (:func:`_after_june_2024`).

    A position is meant by the number of its cost type or by its own name, and no longer once its name says what is still passed on.
    What only the owner carries is nobody's concern, and the lease of a shop is free in what it passes on (section 578 BGB)."""
    homes = [row for row in computed['rows'] if row['lease'] and not row['own_use'] and not leases.is_business(row['unit']['ObjectType'])]
    carried = {line['item']['ID'] for row in homes for line in row['lines'] if line['share'].cents > 0}
    out = []
    for item in computed['items']:
        name = fold(item['Label'])
        if item['ID'] not in carried or _STILL_PASSED_ON.search(name) or item['BetrKVNo'] != CABLE_NUMBER and not _CABLE.search(name):
            continue
        late = _after_june_2024(db, computed, item)
        if late != 0:
            out.append((item, late))
    return out


def _after_june_2024(db, computed: dict, item: dict):
    """What of a position is for the days after ``CABLE_UNTIL``, in cents. In a statement that began before, its bookings tell: each by
    its period, without one by its day. None if there are none (a position by hand or from a paper) or if they have changed since
    the draft fetched them."""
    first, last = computed['first'].isoformat(), computed['last'].isoformat()
    if first > CABLE_UNTIL or last <= CABLE_UNTIL:
        return item['AmountCents'] if first > CABLE_UNTIL else 0
    for place in (item['UnitID'], computed['property']['ID']):      # a cost of the house can be given to one flat by hand
        rows = db.q('SELECT AmountCents, COALESCE(PeriodFrom, BookingDate) AS Start, COALESCE(PeriodTo, PeriodFrom, BookingDate) AS Until '
                    'FROM Bookings WHERE CostTypeID = ? AND PropertyID = ? AND COALESCE(PeriodFrom, BookingDate) BETWEEN ? AND ?',
                    (item['CostTypeID'], place, first, last))
        if not rows or -sum(row['AmountCents'] for row in rows) != item['BookedCents']:
            continue
        before = 0
        for row in rows:
            days = [days_inclusive(row['Start'], min(row['Until'], CABLE_UNTIL)), days_inclusive(max(row['Start'], CABLE_AFTER), row['Until'])]
            part = money.allocate(abs(row['AmountCents']), days)[0]
            before += part if row['AmountCents'] < 0 else -part
        return max(0, item['AmountCents'] - before)
    return None


def undeliverable(db, computed: dict, today: str = None) -> list:
    """The letters that will not arrive because nobody knows where the tenant lives, one ``(row, recipient)`` for each tenant. A
    draft is judged as of today. A finished statement remembers which of its letters it was: the address may be known by now
    (``recipient.is_known``), but the letter on file has the old one."""
    from . import letter
    current = computed['settlement']
    today = today or datetime.date.today().isoformat()
    filed = json.loads(current['Snapshot'] or '{}').get('undeliverable', ())         # not there before 0.5.7
    lost = {}
    for row in filter(has_letter, computed['rows']):
        recipient = letter.recipient(db, row, today)
        is_lost = row['slot'].lease_id in filed if current['Status'] == 'final' else not recipient.is_known
        if is_lost:
            lost.setdefault(recipient.contact['ID'], (row, recipient))
    return list(lost.values())


# ── finalising ───────────────────────────────────────────────────────────────

def _drop_documents(db, settlement_id) -> None:
    for row in db.q('SELECT DocumentID FROM SettlementResults WHERE SettlementID = ? AND DocumentID IS NOT NULL',
                    (settlement_id,)):
        if db.get('Documents', row['DocumentID']) is not None:
            files.delete(db, 'Documents', row['DocumentID'])
    db.execute('DELETE FROM SettlementResults WHERE SettlementID = ?', (settlement_id,))


def finalize(db, settlement_id, today: str = None) -> dict:
    """Freeze a statement: store the results, file one PDF per lease and enter the new advances the letters name. Returns the
    computation."""
    from . import letter
    settlement = _draft(db, settlement_id)
    computed = compute(db, settlement_id)
    if not any(i['IsIncluded'] for i in computed['items']):
        raise ValidationError('Die Abrechnung enthält keine Kosten.')
    if not any(r['lease'] and not r['own_use'] for r in computed['rows']):
        raise ValidationError('Im Abrechnungszeitraum gibt es für dieses Objekt keinen Mietvertrag.')
    today = today or datetime.date.today().isoformat()
    if any(r['new_advance'] for r in computed['rows']) and settlement['NewAdvanceFrom'] <= today:
        raise ValidationError(f"Die neue Vorauszahlung soll ab {fmt_date(settlement['NewAdvanceFrom'])} gelten. Das geht erst ab einem "
                              'Monat nach dem Anschreiben: Bitte unter „Neue Vorauszahlungen“ einen späteren übernehmen.')
    entered = []
    with db.tx():
        _drop_documents(db, settlement_id)
        for row in computed['rows']:
            slot = row['slot']
            document_id = None
            if has_letter(row):
                pdf = letter.build(db, computed, row, today)
                document_id, _ = files.store(
                    db, 'Documents', f"Abrechnung {settlement_id} {slot.key}.pdf", pdf,
                    links=[('Property', slot.unit_id), ('Lease', slot.lease_id), ('Settlement', settlement_id)],
                    values={'DocumentTypes': 'operating_statement', 'DocumentDate': today,
                            'Description': f"{settlement['Title']} – {row['tenants']}"[:200], 'Status': 'confirmed',
                            'AmountCents': abs(row['balance_cents'])})
            if row['new_advance']:
                entered.append(advances.enter(db, row['new_advance'], document_id))
            db.insert('SettlementResults', {
                'SettlementID': settlement_id, 'UnitID': slot.unit_id, 'LeaseID': slot.lease_id,
                'DocumentID': document_id, 'OccupiedFrom': slot.first.isoformat(), 'OccupiedTo': slot.last.isoformat(),
                'Days': slot.days, 'CostCents': row['cost_cents'], 'AdvanceCents': row['advance_cents'],
                'BalanceCents': row['balance_cents']})
        snapshot = {
            'items': [{k: i[k] for k in ('Label', 'AmountCents', 'AllocationKey', 'MeterType', 'LaborCents',
                                         'IsIncluded', 'UnitID', 'Excluded', 'DocumentID', 'SourceTotalCents',
                                         'SourceKey')} for i in computed['items']],
            'rows': [{'unit': r['unit']['Abbreviation'], 'tenants': r['tenants'], 'days': r['slot'].days,
                      'cost': r['cost_cents'], 'advance': r['advance_cents'], 'balance': r['balance_cents']}
                     for r in computed['rows']],
            'warnings': computed['warnings'],
            'new_advances': entered,
            'undeliverable': [row['slot'].lease_id for row in filter(has_letter, computed['rows'])
                              if not letter.recipient(db, row, today).is_known]}
        db.update('Settlements', settlement_id, {'Status': 'final', 'FinalizedAt': now(),
                                                 'Snapshot': json.dumps(snapshot, ensure_ascii=False)})
        db.log('finalize', 'Settlements', settlement_id, settlement['Title'])
    return computed


def reopen(db, settlement_id, today: str = None) -> dict:
    """Make a final statement a draft again. Its PDFs are removed; they are written anew on finalising. Returns what became of
    the rents that came with them (``advances.take_back``)."""
    settlement = get(db, settlement_id)
    with db.tx():
        done = advances.take_back(db, settlement, today)
        if settlement['Status'] == 'final':
            _drop_documents(db, settlement_id)
            db.update('Settlements', settlement_id, {'Status': 'draft', 'FinalizedAt': None, 'Snapshot': ''})
            db.log('reopen', 'Settlements', settlement_id, settlement['Title'])
    return done


def results(db, settlement_id) -> list:
    return [dict(r) for r in db.q('SELECT * FROM SettlementResults WHERE SettlementID = ? ORDER BY ID', (settlement_id,))]
