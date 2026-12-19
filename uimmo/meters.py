# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Meters and their readings; the consumption of a unit in a period.

A meter belongs to a property (usually a unit) and has a type. Consumption in a period is the
meter value at its end minus the value at its start. Readings are rarely taken on the exact
day: between two readings the value is taken to grow evenly, and a reading up to
``TOLERANCE_DAYS`` before or after the period still stands for its end.
"""
import datetime
import sqlite3
from decimal import Decimal

from .choices import METER_TYPES
from .errors import NotFound, ValidationError
from .util import to_date

TOLERANCE_DAYS = 31


def list_all(db, property_ids=None) -> list:
    rows = [dict(r) for r in db.q(
        'SELECT m.*, p.Abbreviation, (SELECT COUNT(*) FROM MeterReadings r WHERE r.MeterID = m.ID) AS ReadingCount, '
        '(SELECT r.ReadingDate || \' : \' || r.Value FROM MeterReadings r WHERE r.MeterID = m.ID '
        ' ORDER BY r.ReadingDate DESC LIMIT 1) AS LastReading '
        'FROM Meters m JOIN Properties p ON p.ID = m.PropertyID ORDER BY p.Abbreviation COLLATE NOCASE, m.MeterType, m.ID')]
    if property_ids is not None:
        rows = [r for r in rows if r['PropertyID'] in property_ids]
    return rows


def get(db, meter_id) -> dict:
    row = db.get('Meters', meter_id)
    if row is None:
        raise NotFound('meter')
    return dict(row)


def save(db, meter_id, values: dict) -> int:
    if db.get('Properties', values.get('PropertyID')) is None:
        raise ValidationError('Bitte das Objekt des Zählers wählen.', 'PropertyID')
    if values.get('MeterType') not in METER_TYPES:
        raise ValidationError('Bitte eine Zählerart wählen.', 'MeterType')
    with db.tx():
        if meter_id is None:
            meter_id = db.insert('Meters', values)
        else:
            get(db, meter_id)
            db.update('Meters', meter_id, values)
        db.log('update', 'Meters', meter_id)
    return meter_id


def delete(db, meter_id) -> None:
    get(db, meter_id)
    with db.tx():
        db.delete('Meters', meter_id)
        db.log('delete', 'Meters', meter_id)


def readings(db, meter_id) -> list:
    return [dict(r) for r in db.q('SELECT * FROM MeterReadings WHERE MeterID = ? ORDER BY ReadingDate DESC', (meter_id,))]


def add_reading(db, meter_id, day: str, value: float, notes: str = '') -> None:
    get(db, meter_id)
    if to_date(day) is None:
        raise ValidationError('Das Ablesedatum fehlt.', 'ReadingDate')
    if value is None or value < 0:
        raise ValidationError('Der Zählerstand fehlt.', 'Value')
    try:
        with db.tx():
            db.insert('MeterReadings', {'MeterID': meter_id, 'ReadingDate': day, 'Value': value, 'Notes': notes[:200]})
    except sqlite3.IntegrityError:
        raise ValidationError('Für diesen Tag gibt es schon einen Zählerstand.', 'ReadingDate') from None


def delete_reading(db, reading_id) -> None:
    with db.tx():
        db.delete('MeterReadings', reading_id)


def _value_at(rows: list, day: datetime.date):
    """The meter value on a day, from the readings around it: between two readings the value
    grows evenly, beyond the first or last reading it stands still for up to ``TOLERANCE_DAYS``.
    None when the day lies further out, or when there are no readings."""
    if not rows:
        return None
    dated = [(to_date(r['ReadingDate']), Decimal(str(r['Value']))) for r in rows]
    if day <= dated[0][0]:
        return dated[0][1] if (dated[0][0] - day).days <= TOLERANCE_DAYS else None
    if day >= dated[-1][0]:
        return dated[-1][1] if (day - dated[-1][0]).days <= TOLERANCE_DAYS else None
    for (before, low), (after, high) in zip(dated, dated[1:]):
        if before <= day <= after:
            return low + (high - low) * (day - before).days / (after - before).days
    return None


def consumption(db, property_id: int, meter_type: str, first, last):
    """``(Decimal consumption, [notes])`` of all meters of one type on a property from the
    morning of ``first`` to the evening of ``last``.

    The value at each end is read off the line through the readings (:func:`_value_at`), so a
    reading taken when a tenant moved out divides the year where it really divided, and a
    reading a few days off the end of the year still counts for the year."""
    first, last = to_date(first), to_date(last)
    total, notes = Decimal(0), []
    for meter in db.q('SELECT * FROM Meters WHERE PropertyID = ? AND MeterType = ? ORDER BY ID', (property_id, meter_type)):
        rows = db.q('SELECT * FROM MeterReadings WHERE MeterID = ? ORDER BY ReadingDate', (meter['ID'],))
        name = meter['Number'] or f"Zähler {meter['ID']}"
        start = _value_at(rows, first - datetime.timedelta(days=1))      # the reading of the evening before
        end = _value_at(rows, last)
        if start is None or end is None:
            notes.append(f'{name}: Für den Zeitraum {first.strftime("%d.%m.%Y")} bis {last.strftime("%d.%m.%Y")} '
                         'fehlen Zählerstände.')
            continue
        if end < start:
            notes.append(f'{name}: Der Endstand ist kleiner als der Anfangsstand (Zählerwechsel?). Nicht gezählt.')
            continue
        total += end - start
    return total, notes
