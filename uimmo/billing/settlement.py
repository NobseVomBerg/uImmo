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
* ``finalize`` freezes the statement: the results are stored, a PDF per lease is written and
  filed as a document, and the items can no longer be edited until the statement is reopened.
"""
import datetime
import json
from decimal import Decimal

from .. import files, leases, meters, money, properties
from ..choices import ALLOCATION_KEYS, METER_TYPES
from ..errors import NotFound, ValidationError
from ..util import now, overlap, to_date
from . import engine

ADVANCE_CODES = ('BK_VORAUSZAHLUNG', 'HK_VORAUSZAHLUNG')
MAX_DAYS = 366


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


def delete(db, settlement_id) -> None:
    settlement = get(db, settlement_id)
    with db.tx():
        _drop_documents(db, settlement_id)
        db.execute("DELETE FROM DocumentLinks WHERE EntityType = 'Settlement' AND EntityID = ?", (settlement_id,))
        db.delete('Settlements', settlement_id)
        db.log('delete', 'Settlements', settlement_id, settlement['Title'])


# ── items ────────────────────────────────────────────────────────────────────

def key_for(db, top_id: int, cost_type) -> tuple:
    """Allocation key and meter type of a cost type on an object: the object's own choice, else the default."""
    own = db.one('SELECT AllocationKey, MeterType FROM PropertyCostKeys WHERE PropertyID = ? AND CostTypeID = ?',
                 (top_id, cost_type['ID']))
    if own:
        return own['AllocationKey'], own['MeterType']
    return cost_type['AllocationKey'], cost_type['MeterType']


def rebuild_items(db, settlement_id) -> None:
    """Bring the items in line with the bookings. Amounts set by hand stay as they are."""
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
                for r in db.q('SELECT * FROM SettlementItems WHERE SettlementID = ?', (settlement_id,))}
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


def delete_item(db, settlement_id, item_id) -> None:
    _draft(db, settlement_id)
    with db.tx():
        db.execute('DELETE FROM SettlementItems WHERE ID = ? AND SettlementID = ?', (item_id, settlement_id))


# ── computing ────────────────────────────────────────────────────────────────

def _decimal(value) -> Decimal:
    return Decimal(str(value)) if value is not None else Decimal(0)


def _person_days(db, lease, first: datetime.date, last: datetime.date) -> int:
    """Persons times days for a lease between two days, following the persons of its terms."""
    terms = leases.terms(db, lease['ID'])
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


def _slots(db, units: list, first: datetime.date, last: datetime.date):
    slots, lease_of = [], {}
    for unit in units:
        cursor, gap = first, 0
        for lease in leases.list_all(db, property_ids=[unit['ID']], period=(first, last)):
            shared = overlap(lease['StartDate'], lease['EndDate'], first, last)
            if not shared or shared[0] < cursor:
                continue
            if shared[0] > cursor:
                gap += 1
                slots.append(engine.Slot(f"V{unit['ID']}-{gap}", unit['ID'], None, cursor,
                                         shared[0] - datetime.timedelta(days=1), 0, 'Leerstand'))
            key = f"L{lease['ID']}"
            slots.append(engine.Slot(key, unit['ID'], lease['ID'], shared[0], shared[1],
                                     _person_days(db, lease, shared[0], shared[1]), lease['Tenants']))
            lease_of[key] = lease
            cursor = shared[1] + datetime.timedelta(days=1)
        if cursor <= last:
            gap += 1
            slots.append(engine.Slot(f"V{unit['ID']}-{gap}", unit['ID'], None, cursor, last, 0, 'Leerstand'))
    return slots, lease_of


def _advances(db, settlement, lease, slot) -> int:
    if settlement['AdvanceMode'] == 'agreed':
        return leases.agreed_advances(db, lease, slot.first.isoformat(), slot.last.isoformat())
    marks = ', '.join('?' for _ in ADVANCE_CODES)
    return db.val(
        f'SELECT COALESCE(SUM(b.AmountCents), 0) FROM Bookings b JOIN CostTypes c ON c.ID = b.CostTypeID '
        f'WHERE b.LeaseID = ? AND c.Code IN ({marks}) AND COALESCE(b.PeriodFrom, b.BookingDate) BETWEEN ? AND ?',
        (lease['ID'], *ADVANCE_CODES, settlement['PeriodFrom'], settlement['PeriodTo']))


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
                         row['Share'] or 0) for row in unit_rows]
    slots, lease_of = _slots(db, unit_rows, first, last)
    abbreviation = {row['ID']: row['Abbreviation'] for row in unit_rows}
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
                    i['LaborCents']) for i in included])
    warnings.extend(result.warnings)

    item_by_id = {i['ID']: i for i in all_items}
    unit_by_id = {u['ID']: u for u in unit_rows}
    rows = []
    for slot in slots:
        shares = result.of_slot(slot.key)
        lease = lease_of.get(slot.key)
        cost = sum(s.cents for s in shares)
        advance = _advances(db, settlement, lease, slot) if lease else 0
        rows.append({
            'slot': slot, 'unit': unit_by_id[slot.unit_id], 'lease': lease,
            'tenants': lease['Tenants'] if lease else 'Leerstand (Eigentümer)',
            'lines': [{'item': item_by_id[s.item_id], 'share': s} for s in shares],
            'cost_cents': cost, 'labor_cents': sum(s.labor_cents for s in shares),
            'advance_cents': advance, 'balance_cents': cost - advance if lease else cost})
    total = sum(i['AmountCents'] for i in included)
    allocated = sum(r['cost_cents'] for r in rows)
    if allocated != total:
        warnings.append(f'Von {money.fmt(total)} wurden {money.fmt(allocated)} verteilt.')
    return {'settlement': settlement, 'property': top, 'first': first, 'last': last,
            'period_days': (last - first).days + 1, 'units': units, 'slots': slots, 'items': all_items,
            'rows': rows, 'warnings': warnings, 'total_cents': total,
            'tenant_cents': sum(r['cost_cents'] for r in rows if r['lease']),
            'vacancy_cents': sum(r['cost_cents'] for r in rows if not r['lease'])}


# ── finalising ───────────────────────────────────────────────────────────────

def _drop_documents(db, settlement_id) -> None:
    for row in db.q('SELECT DocumentID FROM SettlementResults WHERE SettlementID = ? AND DocumentID IS NOT NULL',
                    (settlement_id,)):
        if db.get('Documents', row['DocumentID']) is not None:
            files.delete(db, 'Documents', row['DocumentID'])
    db.execute('DELETE FROM SettlementResults WHERE SettlementID = ?', (settlement_id,))


def finalize(db, settlement_id, today: str = None) -> dict:
    """Freeze a statement: store the results and file one PDF per lease. Returns the computation."""
    from . import letter
    settlement = _draft(db, settlement_id)
    computed = compute(db, settlement_id)
    if not any(i['IsIncluded'] for i in computed['items']):
        raise ValidationError('Die Abrechnung enthält keine Kosten.')
    if not any(r['lease'] for r in computed['rows']):
        raise ValidationError('Im Abrechnungszeitraum gibt es für dieses Objekt keinen Mietvertrag.')
    today = today or datetime.date.today().isoformat()
    with db.tx():
        _drop_documents(db, settlement_id)
        for row in computed['rows']:
            slot = row['slot']
            document_id = None
            # a lease that carries no cost and paid no advance (a garage) gets no letter
            if row['lease'] and (row['cost_cents'] or row['advance_cents']):
                pdf = letter.build(db, computed, row, today)
                document_id, _ = files.store(
                    db, 'Documents', f"Abrechnung {settlement_id} {slot.key}.pdf", pdf,
                    links=[('Property', slot.unit_id), ('Lease', slot.lease_id), ('Settlement', settlement_id)],
                    values={'DocumentTypes': 'operating_statement', 'BaseType': 'basic', 'DocumentDate': today,
                            'Description': f"{settlement['Title']} – {row['tenants']}"[:200], 'Status': 'confirmed',
                            'AmountCents': abs(row['balance_cents'])})
            db.insert('SettlementResults', {
                'SettlementID': settlement_id, 'UnitID': slot.unit_id, 'LeaseID': slot.lease_id,
                'DocumentID': document_id, 'OccupiedFrom': slot.first.isoformat(), 'OccupiedTo': slot.last.isoformat(),
                'Days': slot.days, 'CostCents': row['cost_cents'], 'AdvanceCents': row['advance_cents'],
                'BalanceCents': row['balance_cents']})
        snapshot = {
            'items': [{k: i[k] for k in ('Label', 'AmountCents', 'AllocationKey', 'MeterType', 'LaborCents',
                                         'IsIncluded', 'UnitID')} for i in computed['items']],
            'rows': [{'unit': r['unit']['Abbreviation'], 'tenants': r['tenants'], 'days': r['slot'].days,
                      'cost': r['cost_cents'], 'advance': r['advance_cents'], 'balance': r['balance_cents']}
                     for r in computed['rows']],
            'warnings': computed['warnings']}
        db.update('Settlements', settlement_id, {'Status': 'final', 'FinalizedAt': now(),
                                                 'Snapshot': json.dumps(snapshot, ensure_ascii=False)})
        db.log('finalize', 'Settlements', settlement_id, settlement['Title'])
    return computed


def reopen(db, settlement_id) -> None:
    """Make a final statement a draft again. Its PDFs are removed; they are written anew on finalising."""
    settlement = get(db, settlement_id)
    if settlement['Status'] != 'final':
        return
    with db.tx():
        _drop_documents(db, settlement_id)
        db.update('Settlements', settlement_id, {'Status': 'draft', 'FinalizedAt': None, 'Snapshot': ''})
        db.log('reopen', 'Settlements', settlement_id, settlement['Title'])


def results(db, settlement_id) -> list:
    return [dict(r) for r in db.q('SELECT * FROM SettlementResults WHERE SettlementID = ? ORDER BY ID', (settlement_id,))]
