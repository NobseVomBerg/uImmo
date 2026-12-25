# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Leases: who rents which unit, from when to when, and for how much.

A lease belongs to one unit and has one or more tenants. An owner who lives in one of his flats
is entered the same way, marked as own use (``IsOwnUse``): the persons count when costs are
spread, but nothing is owed and no statement is written. ``OwnUseKind`` says whether he lives
there or his own firm works there; who both are is one person, so there is no contract. What the tenants owe each month is
not a column of the lease but a row of ``LeaseTerms`` with a start date: a rent increase or a
new advance payment is a new term, and the old one stays as history.

A house without units is let as its own unit. When it gets units later, its lease stays at the
house and belongs to none of them (:func:`without_unit`) until the user says to which
(:func:`to_unit`).

The tenant account compares what the terms say is due (Soll) with what was booked to the
lease (Ist), month by month.
"""
import calendar
import datetime
import sqlite3

from . import contacts
from .errors import NotFound, ValidationError
from .money import allocate
from .util import add_months, month_end, overlap, to_date

# term column -> cost type code the payment is booked to
COMPONENTS = (
    ('OperatingAdvanceCents', 'BK_VORAUSZAHLUNG'),
    ('HeatingAdvanceCents', 'HK_VORAUSZAHLUNG'),
    ('OtherCents', 'MIETE_SONSTIGE'),
    ('ColdRentCents', 'KALTMIETE'),
)
#: the cost type a rent is booked to as it arrives: one sum, whatever it is made of
WHOLE_RENT = 'MIETE'
ADVANCE_CODES = ('BK_VORAUSZAHLUNG', 'HK_VORAUSZAHLUNG')
MAX_MONTHS = 120                # months one payment is spread over at most
#: setting: this and the ID of a lease -> the changes of its rent the user does not want (:mod:`uimmo.rent_changes`)
NO_CHANGE = 'rent_change_no:'
RENT_CODES = (WHOLE_RENT,) + tuple(code for _, code in COMPONENTS)
#: who leaves a flat and rents a garage has not moved there; everything else is a place to live in
_KINDS = {'Garage': 'parking', 'ParkingSpace': 'parking', 'Commercial': 'business'}


def get(db, lease_id) -> dict:
    row = db.get('Leases', lease_id)
    if row is None:
        raise NotFound('lease')
    return dict(row)


def tenants(db, lease_id) -> list:
    """Contacts of a lease, the primary tenant first."""
    return [dict(r) for r in db.q(
        'SELECT c.*, t.IsPrimary FROM LeaseTenants t JOIN Contacts c ON c.ID = t.ContactID '
        'WHERE t.LeaseID = ? ORDER BY t.IsPrimary DESC, c.LastName, c.ID', (lease_id,))]


def tenant_names(db, lease_id) -> str:
    return ' / '.join(contacts.display_name(c) for c in tenants(db, lease_id))


def terms(db, lease_id) -> list:
    return [dict(r) for r in db.q('SELECT * FROM LeaseTerms WHERE LeaseID = ? ORDER BY ValidFrom', (lease_id,))]


def term_at(db, lease_id, day):
    """The term in force on ``day`` (ISO text): the latest one that started on or before it.
    Before the first term starts, the first term counts. None for a lease without terms."""
    rows = terms(db, lease_id)
    if not rows:
        return None
    current = rows[0]
    for row in rows:
        if row['ValidFrom'] <= day:
            current = row
    return current


def total_of(term) -> int:
    return sum(term[column] for column, _ in COMPONENTS)


def list_all(db, property_ids=None, period=None, active_on=None) -> list:
    """Leases with unit and tenant texts. ``period`` = (from, to) keeps leases touching it."""
    rows = [dict(r) for r in db.q(
        'SELECT l.*, p.Abbreviation, p.Name AS PropertyName, p.ParentID, p.ObjectType FROM Leases l '
        'JOIN Properties p ON p.ID = l.PropertyID ORDER BY p.Abbreviation COLLATE NOCASE, l.StartDate')]
    out = []
    for row in rows:
        if property_ids is not None and row['PropertyID'] not in property_ids:
            continue
        if period and not overlap(row['StartDate'], row['EndDate'], period[0], period[1]):
            continue
        if active_on and not (row['StartDate'] <= active_on and (row['EndDate'] is None or row['EndDate'] >= active_on)):
            continue
        row['Tenants'] = tenant_names(db, row['ID'])
        out.append(row)
    return out


def without_unit(db, property_id, period=None) -> list:
    """The leases that stayed at a whole object when it got units. They belong to none of its units, so a statement,
    which looks at the units, does not see them. ``period`` = (from, to) keeps those touching it."""
    if db.val('SELECT 1 FROM Properties WHERE ParentID = ? LIMIT 1', (property_id,)) is None:
        return []
    return list_all(db, property_ids=[property_id], period=period)


def free_units(db, lease) -> list:
    """The units of the object a lease stayed at that are not let while it runs."""
    return [dict(unit) for unit in db.q('SELECT * FROM Properties WHERE ParentID = ? ORDER BY Abbreviation COLLATE NOCASE, ID',
                                        (lease['PropertyID'],))
            if not any(overlap(lease['StartDate'], lease['EndDate'], other['StartDate'], other['EndDate'])
                       for other in db.q('SELECT StartDate, EndDate FROM Leases WHERE PropertyID = ?', (unit['ID'],)))]


def who(lease) -> str:
    """The tenants of a row of :func:`list_all` as they are named in lists."""
    names = lease['Tenants'] or 'ohne Mieter'
    if not lease['IsOwnUse']:
        return names
    return f'Eigene Firma ({names})' if lease['OwnUseKind'] == 'business' else f'Eigennutzung ({names})'


def use_of(lease) -> str:
    """What a unit is used for under a lease, one of ``choices.USES``."""
    return lease['OwnUseKind'] if lease['IsOwnUse'] else 'let'


def label(db, lease) -> str:
    unit = db.get('Properties', lease['PropertyID'])
    return f"{unit['Abbreviation']} – {who({**lease, 'Tenants': tenant_names(db, lease['ID'])})}"


def options(db) -> list:
    return [(lease['ID'], f"{lease['Abbreviation']} – {who(lease)}"
             + (f" (bis {to_date(lease['EndDate']).strftime('%d.%m.%Y')})" if lease['EndDate'] else ''))
            for lease in list_all(db)]


def save(db, lease_id, values: dict, tenant_ids: list) -> int:
    """Insert or update a lease with its tenants. The first tenant is the primary one."""
    unit = db.get('Properties', values.get('PropertyID'))
    if unit is None:
        raise ValidationError('Bitte die vermietete Einheit wählen.', 'PropertyID')
    if db.val('SELECT 1 FROM Properties WHERE ParentID = ? LIMIT 1', (unit['ID'],)):
        raise ValidationError('Dieses Objekt hat Einheiten. Bitte die vermietete Einheit wählen.', 'PropertyID')
    if not values.get('StartDate'):
        raise ValidationError('Der Mietbeginn fehlt.', 'StartDate')
    if values.get('EndDate') and values['EndDate'] < values['StartDate']:
        raise ValidationError('Das Mietende liegt vor dem Mietbeginn.', 'EndDate')
    if (values.get('DepositCents') or 0) < 0:
        raise ValidationError('Die Kaution ist nicht negativ.', 'DepositCents')
    if not 1 <= (values.get('PaymentDay') or 3) <= 31:
        raise ValidationError('Der Zahltag liegt zwischen 1 und 31.', 'PaymentDay')
    tenant_ids = list(dict.fromkeys(int(t) for t in tenant_ids if t))
    values['IsOwnUse'] = 1 if values.get('IsOwnUse') else 0
    if not tenant_ids:
        raise ValidationError('Bitte den Eigentümer wählen, der die Einheit nutzt.' if values['IsOwnUse']
                              else 'Ein Mietvertrag braucht mindestens einen Mieter.', 'Tenants')
    for other in db.q('SELECT ID, StartDate, EndDate FROM Leases WHERE PropertyID = ? AND ID IS NOT ?',
                      (unit['ID'], lease_id)):
        if overlap(values['StartDate'], values.get('EndDate'), other['StartDate'], other['EndDate']):
            raise ValidationError('Für diese Einheit gibt es im selben Zeitraum schon einen Mietvertrag.', 'StartDate')
    with db.tx():
        if lease_id is None:
            lease_id = db.insert('Leases', values)
            db.log('insert', 'Leases', lease_id)
        else:
            before = db.get('Leases', lease_id)
            if before is None:
                raise NotFound('lease')
            db.update('Leases', lease_id, values)
            _first_term_follows(db, lease_id, before['StartDate'], values['StartDate'])
            _contract_follows(db, lease_id, before, values)
            if unit['ParentID'] is not None and unit['ParentID'] == before['PropertyID']:
                _payments_follow(db, lease_id, unit)
            db.log('update', 'Leases', lease_id)
        db.execute('DELETE FROM LeaseTenants WHERE LeaseID = ?', (lease_id,))
        for position, contact_id in enumerate(tenant_ids):
            if db.get('Contacts', contact_id) is None:
                raise ValidationError('Ein gewählter Mieter existiert nicht mehr.', 'Tenants')
            db.insert('LeaseTenants', {'LeaseID': lease_id, 'ContactID': contact_id, 'IsPrimary': int(position == 0)})
            if not values['IsOwnUse']:
                db.update('Contacts', contact_id, {'IsTenant': 1})
    return lease_id


def put_right(db, lease_id, column: str, value) -> None:
    """Correct the start, the end or the unit of a lease and nothing else."""
    lease = get(db, lease_id)
    save(db, lease_id, {**{name: lease[name] for name in ('PropertyID', 'StartDate', 'EndDate', 'PaymentDay', 'IsOwnUse')}, column: value},
         [tenant['ID'] for tenant in tenants(db, lease_id)])


def to_unit(db, lease_id, unit_id) -> None:
    """Give a lease that stayed at the whole object the unit it is about. Its payments go along."""
    lease, unit = get(db, lease_id), db.get('Properties', unit_id)
    if unit is None or unit['ParentID'] is None or unit['ParentID'] != lease['PropertyID']:
        raise ValidationError('Bitte eine Einheit des Objekts wählen, an dem der Mietvertrag hängt.', 'PropertyID')
    put_right(db, lease_id, 'PropertyID', unit['ID'])


def put_agreed(db, lease_id, values: dict) -> None:
    """Put right what its contract says about a lease: number, start, end and deposit, and the first rent with the number
    of persons. The unit, the tenants and every later rent stay as they are."""
    lease = get(db, lease_id)
    with db.tx():
        save(db, lease_id, {**{name: lease[name] for name in ('PropertyID', 'PaymentDay', 'IsOwnUse')},
                            **{name: values[name] for name in ('Reference', 'StartDate', 'EndDate')}, 'DepositCents': values['DepositCents'] or 0},
             [tenant['ID'] for tenant in tenants(db, lease_id)])
        first = next(iter(terms(db, lease_id)), {'ID': None, 'ValidFrom': values['StartDate']})
        save_term(db, lease_id, first['ID'], {
            'ValidFrom': first['ValidFrom'], 'Persons': 1 if values['Persons'] is None else values['Persons'],
            **{column: values[column] or 0 for column, _ in COMPONENTS}})


def _first_term_follows(db, lease_id, before: str, start: str) -> None:
    """The rent agreed from the first day on is agreed from the first day on when that day is corrected."""
    dates = [term['ValidFrom'] for term in terms(db, lease_id)]
    if start != before and dates[:1] == [before] and all(start < later for later in dates[1:]):
        db.execute('UPDATE LeaseTerms SET ValidFrom = ? WHERE LeaseID = ? AND ValidFrom = ?', (start, lease_id, before))


def _payments_follow(db, lease_id, unit) -> None:
    """What was booked to a lease at the whole object is about its unit, once it has one. A cost that is spread among the
    units stays at the object: at the unit it would be a cost of this unit alone."""
    db.execute('UPDATE Bookings SET PropertyID = ? WHERE LeaseID = ? AND PropertyID = ? '
               'AND CostTypeID IN (SELECT ID FROM CostTypes WHERE IsAllocatable = 0)', (unit['ID'], lease_id, unit['ParentID']))


def _contract_follows(db, lease_id, before, values: dict) -> None:
    """The contract among the documents was filed with the dates of its lease; one that is corrected here was wrong there too."""
    for column, name in (('PeriodFrom', 'StartDate'), ('PeriodTo', 'EndDate')):
        if before[name] and values.get(name) not in (None, before[name]):
            db.execute(f"UPDATE Documents SET {column} = ? WHERE {column} = ? AND ',' || DocumentTypes || ',' LIKE '%,lease,%' AND ID IN "
                       "(SELECT DocumentID FROM DocumentLinks WHERE EntityType = 'Lease' AND EntityID = ?)",
                       (values[name], before[name], lease_id))


def delete(db, lease_id) -> None:
    get(db, lease_id)
    try:
        with db.tx():
            for table in ('DocumentLinks', 'PictureLinks'):
                db.execute(f"DELETE FROM {table} WHERE EntityType = 'Lease' AND EntityID = ?", (lease_id,))
            db.execute('DELETE FROM Settings WHERE Key = ?', (f'{NO_CHANGE}{lease_id}',))
            db.delete('Leases', lease_id)
            db.log('delete', 'Leases', lease_id)
    except sqlite3.IntegrityError:
        raise ValidationError('Zu diesem Mietvertrag gibt es Buchungen oder Abrechnungen. Er kann nicht gelöscht '
                              'werden; trage stattdessen ein Mietende ein.') from None


def save_term(db, lease_id, term_id, values: dict) -> int:
    """Insert or update one of the rents of a lease."""
    get(db, lease_id)
    if term_id is not None and not db.one('SELECT 1 FROM LeaseTerms WHERE ID = ? AND LeaseID = ?', (term_id, lease_id)):
        raise NotFound('term')
    if not values.get('ValidFrom'):
        raise ValidationError('„Gültig ab“ fehlt.', 'ValidFrom')
    for column, _ in COMPONENTS:
        if (values.get(column) or 0) < 0:
            raise ValidationError('Beträge einer Miete sind nicht negativ.', column)
    if (values.get('Persons') or 0) < 0:
        raise ValidationError('Die Personenzahl ist nicht negativ.', 'Persons')
    if db.one('SELECT 1 FROM LeaseTerms WHERE LeaseID = ? AND ValidFrom = ? AND ID IS NOT ?',
              (lease_id, values['ValidFrom'], term_id)):
        raise ValidationError('Zu diesem Datum gibt es schon eine Miethöhe.', 'ValidFrom')
    with db.tx():
        if term_id is None:
            term_id = db.insert('LeaseTerms', {**values, 'LeaseID': lease_id})
        else:
            db.update('LeaseTerms', term_id, values)
        db.log('update', 'Leases', lease_id, 'Miethöhe')
    return term_id


def delete_term(db, term_id) -> None:
    with db.tx():
        db.delete('LeaseTerms', term_id)


# ── what is due ──────────────────────────────────────────────────────────────

def same_kind(one: str, other: str) -> bool:
    """May a lease for one type of object follow one for the other when somebody moves?"""
    return _KINDS.get(one) == _KINDS.get(other)


def is_parking(object_type: str) -> bool:
    return _KINDS.get(object_type) == 'parking'


def is_business(object_type: str) -> bool:
    return _KINDS.get(object_type) == 'business'


def moves_on_last_day(db, lease) -> bool:
    """Does the next lease of the same people start on the very day this one ends? That day belongs to the new unit
    then: nobody pays two rents for the day of a move."""
    if not lease['EndDate'] or lease['StartDate'] == lease['EndDate']:
        return False
    here = db.val('SELECT ObjectType FROM Properties WHERE ID = ?', (lease['PropertyID'],))
    return any(same_kind(here, row['ObjectType']) for row in db.q(
        'SELECT p.ObjectType FROM Leases n JOIN Properties p ON p.ID = n.PropertyID WHERE n.StartDate = ? AND n.ID <> ? AND n.IsOwnUse = 0 '
        'AND EXISTS (SELECT 1 FROM LeaseTenants a JOIN LeaseTenants b ON b.ContactID = a.ContactID WHERE a.LeaseID = n.ID AND b.LeaseID = ?)',
        (lease['EndDate'], lease['ID'], lease['ID'])))


def due_in_month(db, lease, month_start_iso: str) -> dict:
    """What a lease owes for one calendar month: ``{cost type code: cents}``, empty when the
    lease does not touch the month. A month the lease covers only partly is charged by days: the
    whole rent is, as the tenant works it out and transfers it, and its parts add up to that. The day of a move
    counts once (:func:`moves_on_last_day`)."""
    first = to_date(month_start_iso)
    last = to_date(month_end(month_start_iso))
    shared = overlap(lease['StartDate'], lease['EndDate'], first, last)
    if not shared:
        return {}
    term = term_at(db, lease['ID'], shared[0].isoformat())
    if term is None:
        return {}
    days = (shared[1] - shared[0]).days + 1
    if lease['EndDate'] and to_date(lease['EndDate']) <= last and moves_on_last_day(db, lease):
        days -= 1
    month_days = calendar.monthrange(first.year, first.month)[1]
    amounts = [term[column] for column, _ in COMPONENTS]
    if days != month_days and sum(amounts):
        whole = (sum(amounts) * days * 2 + month_days) // (month_days * 2)     # rounded half up, integers only
        amounts = allocate(whole, amounts)
    return {code: amount for (_, code), amount in zip(COMPONENTS, amounts) if amount}


def paid_by_month(db, lease, codes, first, last) -> list:
    """``[(month, cost type code, cents)]`` of what was booked to a lease for the time from ``first`` to
    ``last``; ``month`` is the ISO day of its first.

    A booking counts for the month its period starts in, without a period for the month of its
    date. One whose period covers several months - two rents at once, the rent of a field paid
    once a year - counts for each of them, by what is due there."""
    first, last = to_date(first).isoformat(), to_date(last).isoformat()
    marks = ', '.join('?' for _ in codes)
    out = []
    for row in db.q(
            f"SELECT c.Code, b.AmountCents, COALESCE(b.PeriodFrom, b.BookingDate) AS Start, b.PeriodTo FROM Bookings b "
            f"JOIN CostTypes c ON c.ID = b.CostTypeID WHERE b.LeaseID = ? AND c.Code IN ({marks}) "
            f"AND COALESCE(b.PeriodFrom, b.BookingDate) <= ? AND COALESCE(b.PeriodTo, b.PeriodFrom, b.BookingDate) >= ? "
            f"ORDER BY b.ID", (lease['ID'], *codes, last, first)):
        months = [row['Start'][:8] + '01']
        while row['PeriodTo'] and add_months(months[-1], 1) <= row['PeriodTo'] and len(months) < MAX_MONTHS:
            months.append(add_months(months[-1], 1))
        if len(months) == 1:
            if first <= row['Start'] <= last:
                out.append((months[0], row['Code'], row['AmountCents']))
            continue
        weights = [sum(due_in_month(db, lease, month).values()) for month in months]
        parts = allocate(abs(row['AmountCents']), weights if sum(weights) else [1] * len(months))
        sign = 1 if row['AmountCents'] > 0 else -1
        out += [(month, row['Code'], sign * part) for month, part in zip(months, parts)
                if first[:8] + '01' <= month <= last]
    return out


def agreed_advances(db, lease, first, last) -> int:
    """Sum of the advance payments a lease owes for the months from ``first`` to ``last``."""
    total = 0
    month = to_date(first).replace(day=1).isoformat()
    while month <= to_date(last).isoformat():
        due = due_in_month(db, lease, month)
        total += sum(due.get(code, 0) for code in ADVANCE_CODES)
        month = add_months(month, 1)
    return total


def paid_advances(db, lease, first, last) -> int:
    """What a lease paid towards its advance payments in the months from ``first`` to ``last``.

    A rent is booked as one sum (``WHOLE_RENT``). Of the rents of a month the agreed advance
    counts as paid before anything else: a tenant who pays too little is short of rent, which
    his account shows, and not of his advance - so nothing is asked of him twice. What he pays
    above the agreed rent is a credit in his account and no advance, until a new rent in the
    lease says so. A part that was booked as an advance on its own counts as booked.
    Which month a booking belongs to: :func:`paid_by_month`."""
    months = {}
    for month, code, cents in paid_by_month(db, lease, (WHOLE_RENT, *ADVANCE_CODES), first, last):
        months.setdefault(month, [0, 0])[1 if code == WHOLE_RENT else 0] += cents
    total = 0
    for month, (as_advance, as_rent) in months.items():
        total += as_advance
        if as_rent > 0:
            due = due_in_month(db, lease, month)
            agreed = sum(due.get(code, 0) for code in ADVANCE_CODES)
            total += min(max(agreed - as_advance, 0), as_rent)
    return total


def account(db, lease, year: int) -> list:
    """Tenant account of one year: per month what was due, what was booked and the difference.

    Only rent and advance payments count, each for the months it is for (:func:`paid_by_month`).
    """
    paid = {}
    for month, _, cents in paid_by_month(db, lease, RENT_CODES, f'{year}-01-01', f'{year}-12-31'):
        paid[month] = paid.get(month, 0) + cents
    rows = []
    for month in range(1, 13):
        start = datetime.date(year, month, 1).isoformat()
        due = sum(due_in_month(db, lease, start).values())
        got = paid.get(start, 0)
        if due or got:
            rows.append({'Month': start, 'DueCents': due, 'PaidCents': got, 'DiffCents': got - due})
    return rows


def arrears(db, until: str) -> list:
    """Leases whose payments up to the month of ``until`` fall short of what was due, largest first.
    Looks at the calendar year of ``until``."""
    year = int(until[:4])
    out = []
    for lease in list_all(db, period=(f'{year}-01-01', until)):
        if lease['IsOwnUse']:
            continue
        rows = [r for r in account(db, lease, year) if r['Month'] <= until]
        missing = -sum(r['DiffCents'] for r in rows)
        if missing > 0:
            out.append({**lease, 'MissingCents': missing})
    return sorted(out, key=lambda r: -r['MissingCents'])
