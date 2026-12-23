# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Dates of a lease that can hardly be right, and what was probably meant.

A year is quickly typed wrong, and what follows is hard to see: rent is due for a time in which nobody lived
there, the tenants seem to have two flats, or none, and their payments fit neither. Two things give it away:

* the contract. It is signed about when the tenants move in, not long after that, and not a year away from it;
* the other lease of the same people. Whoever moves leaves one flat about when they get the next. Where that is
  so with another year only, the year is wrong.

Nothing is changed here on its own: :func:`questions` asks. The user says what was meant (:func:`put_right`) or
that the dates are right as they are (:func:`confirm`), and is not asked again until one of them changes.
"""
import datetime
from dataclasses import dataclass

from . import files, leases, receipts, tenancies
from .errors import ValidationError
from .util import overlap, to_date

SLIP = 31                       # days two dates may be apart once a wrong year is put right
EARLY = 183                     # days a contract is signed ahead at most, where that is to explain another start
_CONFIRMED = 'lease_dates_ok:'  # setting: this and the ID of a lease -> the dates that are right as they are


@dataclass
class Question:
    lease: dict                 # row of ``tenancies.rows``
    column: str                 # what is in doubt: 'StartDate' or 'EndDate'
    meant: str = None           # the date that would fit, None where nothing says so
    signed: str = None          # the day of the contract, when it speaks against the date
    other: dict = None          # the other lease of the same people, when that does

    @property
    def date(self) -> str:
        return self.lease[self.column]


# ── the contract ─────────────────────────────────────────────────────────────

def signed_on(doc) -> tuple:
    """``(day, sure)`` of a tenancy agreement; ``(None, False)`` where nobody knows it. Sure is what was read above the
    signatures or typed by the user. A date in the name of a file may as well be that of the scan, and the day of
    the upload, which stands in where there is no other, says nothing."""
    day = doc['DocumentDate']
    if day and receipts.reading_of(doc).get('fields', {}).get('date', {}).get('value') == day:
        return day, True
    if not day or day == doc['UploadedAt'][:10]:
        return None, False
    return day, day != files.date_from_name(doc['OriginalName'])


def _other_year(iso: str, years: int) -> str:
    day = to_date(iso)
    try:
        return day.replace(year=day.year + years).isoformat()
    except ValueError:                                              # the 29th of February
        return datetime.date(day.year + years, 2, 28).isoformat()


def start_in_doubt(start: str, signed: str, sure: bool = True) -> tuple:
    """Does a lease that starts then go badly with a contract of that day, and when does it start probably:
    ``(bool, day or None)``. With a day that is not sure only a year to the day, or nearly, is a sign."""
    def after(day: str) -> int:
        return (to_date(day) - to_date(signed)).days

    if -SLIP <= after(start) < 365 - SLIP:
        return False, None
    first, last = (-SLIP, EARLY) if sure else (-7, 7)
    meant = next((day for day in (_other_year(start, 1), _other_year(start, -1)) if first <= after(day) <= last), None)
    return bool(meant or sure and after(start) < 0), meant


def _contracts(db) -> dict:
    """``{lease ID: (day, sure)}`` of its contract: the first one, later ones only change it. A sure day comes first."""
    found = {}
    for doc in db.q("SELECT d.*, l.EntityID AS LeaseID FROM Documents d JOIN DocumentLinks l ON l.DocumentID = d.ID "
                    "WHERE l.EntityType = 'Lease' AND d.DocumentDate IS NOT NULL"):
        day, sure = signed_on(doc) if receipts.is_contract(doc) else (None, False)
        if day:
            found.setdefault(doc['LeaseID'], []).append((day, sure))
    return {lease_id: min(days, key=lambda entry: (not entry[1], entry[0])) for lease_id, days in found.items()}


# ── the other leases of the same people ──────────────────────────────────────

def slips(db, found=None) -> list:
    """Two leases of the same people whose dates fit together with another year only: one starts a year to the day,
    or nearly, before or after the other ended. ``[{'Earlier', 'Later', 'Fixes': [(lease ID, column, date)]}]``.
    Somebody who really pays for both flats is left in peace."""
    found = tenancies.rows(db) if found is None else found
    after, out = tenancies.moves(found), []
    for one, other in tenancies.pairs(found):
        if one['ID'] in after or other['ID'] in after.values():
            continue
        for years in (1, -1):
            start, end = _other_year(other['StartDate'], years), _other_year(one['EndDate'], -years)
            if abs((to_date(start) - to_date(one['EndDate'])).days) > SLIP:
                continue
            fixes = []
            if start > one['StartDate'] and start <= (other['EndDate'] or start):
                fixes.append((other['ID'], 'StartDate', start))
            if end >= one['StartDate']:
                fixes.append((one['ID'], 'EndDate', end))
            if fixes and not _pay_for_both(db, one, other):
                out.append({'Earlier': one, 'Later': other, 'Fixes': fixes})
    return out


def _pay_for_both(db, one, other) -> bool:
    """Is there rent for both leases in the time they share?"""
    shared = overlap(one['StartDate'], one['EndDate'], other['StartDate'], other['EndDate'])
    return bool(shared) and all(
        sum(cents for *_, cents in leases.paid_by_month(db, row, leases.RENT_CODES, *shared)) > 0 for row in (one, other))


# ── asking ───────────────────────────────────────────────────────────────────

def _dates(lease) -> str:
    return f"{lease['StartDate']}|{lease['EndDate'] or ''}"


def questions(db) -> dict:
    """``{lease ID: Question}``, at most one for each lease."""
    found = tenancies.rows(db)
    by_id = {lease['ID']: lease for lease in found if not lease['IsOwnUse']}
    said = {row['Key'][len(_CONFIRMED):]: row['Value'] for row in db.q('SELECT * FROM Settings WHERE Key LIKE ?', (f'{_CONFIRMED}%',))}
    settled = {lease_id for lease_id, lease in by_id.items() if said.get(str(lease_id)) == _dates(lease)}
    out, starts_right = {}, set(settled)
    for lease_id, (day, sure) in _contracts(db).items():
        if lease_id not in by_id or lease_id in settled:
            continue
        odd, meant = start_in_doubt(by_id[lease_id]['StartDate'], day, sure)
        if odd:
            out[lease_id] = Question(by_id[lease_id], 'StartDate', meant, signed=day)
        elif sure:
            starts_right.add(lease_id)
    for slip in slips(db, found):
        pair = (slip['Earlier'], slip['Later'])
        known = {lease['ID'] for lease in pair if lease['ID'] in out and out[lease['ID']].meant}     # its contract explains it
        for lease_id, column, day in slip['Fixes']:
            other = pair[0] if pair[1]['ID'] == lease_id else pair[1]
            if lease_id in known and out[lease_id].column == column:
                out[lease_id].other = other
            elif not (known or lease_id in settled or column == 'StartDate' and lease_id in starts_right):
                out[lease_id] = Question(by_id[lease_id], column, day, other=other)
    return out


def confirm(db, lease_id) -> None:
    """The dates of a lease are right as they are."""
    with db.tx():
        db.set_setting(f'{_CONFIRMED}{lease_id}', _dates(leases.get(db, lease_id)))
        db.log('update', 'Leases', lease_id, 'Daten bestätigt')


def put_right(db, lease_id, day: str) -> None:
    """Take the date that is asked for. Any other one is typed into the lease itself."""
    question = questions(db).get(leases.get(db, lease_id)['ID'])
    if question is None or not day or question.meant != day:
        raise ValidationError('Seit die Seite gezeigt wurde, hat sich etwas geändert. Bitte das Datum noch einmal ansehen.')
    leases.put_right(db, lease_id, question.column, day)
