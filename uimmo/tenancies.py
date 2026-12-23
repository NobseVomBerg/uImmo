# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Tenants over time: who moved from which flat to which, what they still owe, and where their deposit is.

A lease stands for itself: its unit, its dates, its rent. The people in it do not. Whoever moves inside the
house gets a new lease and keeps the account they pay from, their debts and their deposit. So leases of the same
people that follow each other are read as one story here (:meth:`Ledger.chain`), and nothing has to be booked
over: what was paid on the deposit of the old flat counts for the new one.

A :class:`Ledger` loads what it is asked for and keeps it. :meth:`Ledger.add` counts a booking that is only
proposed; so a whole list of payments can be worked out one after the other before a line of it is written.
What rests on a guess is remembered as such (:meth:`Ledger.guessed`).
"""
from . import leases
from .util import add_months, to_date

MAX_GAP, MAX_OVERLAP = 92, 62           # days between the end of one lease and the start of the next one of the same people


# ── which leases follow each other ───────────────────────────────────────────

def rows(db) -> list:
    """All leases with their unit and the IDs of their tenants."""
    people = {}
    for row in db.q('SELECT LeaseID, ContactID FROM LeaseTenants'):
        people.setdefault(row['LeaseID'], set()).add(row['ContactID'])
    return [{**dict(row), 'TenantIDs': people.get(row['ID'], set())} for row in db.q(
        'SELECT l.*, p.Abbreviation, p.ObjectType FROM Leases l JOIN Properties p ON p.ID = l.PropertyID ORDER BY l.StartDate, l.ID')]


def pairs(found) -> list:
    """``(a lease that has an end, another one)`` of the same people for the same kind of unit."""
    of_person, out = {}, {}
    for row in found:
        for person in () if row['IsOwnUse'] else row['TenantIDs']:
            of_person.setdefault(person, []).append(row)
    for same in of_person.values():
        for one in same:
            for other in same:
                if one is not other and one['EndDate'] and leases.same_kind(one['ObjectType'], other['ObjectType']):
                    out[one['ID'], other['ID']] = (one, other)
    return list(out.values())


def moves(found) -> dict:
    """``{lease ID: ID of the lease that follows it}``: the same people, one lease ending about when the next one starts.

    That is a move, or a new contract for the same flat. Flatmates who part have two leases to follow and
    so none; nothing would say with whom the deposit went."""
    after, before = {}, {}
    for one, other in pairs(found):
        days = (to_date(other['StartDate']) - to_date(one['EndDate'])).days
        if other['StartDate'] > one['StartDate'] and -MAX_OVERLAP <= days <= MAX_GAP:
            after.setdefault(one['ID'], []).append((abs(days), other))
            before.setdefault(other['ID'], []).append((abs(days), one))

    def nearest(near: list):
        near = sorted(near, key=lambda entry: entry[0])
        if len(near) > 1 and (near[0][0] == near[1][0] or len({frozenset(row['TenantIDs']) for _, row in near}) > 1):
            return None
        return near[0][1]['ID']

    out = {}
    for earlier, near in after.items():
        later = nearest(near)
        if later is not None and nearest(before[later]) == earlier:
            out[earlier] = later
    return out


# ── what is owed and what was paid ───────────────────────────────────────────

class Ledger:
    """The accounts of all tenants: rents by month and the deposit, over the leases that follow each other."""

    def __init__(self, db, found=None):
        self.db = db
        self.leases = {row['ID']: row for row in (rows(db) if found is None else found)}
        self.after = moves(self.leases.values())
        self.before = {later: earlier for earlier, later in self.after.items()}
        self.codes = {row['ID']: row['Code'] for row in db.q('SELECT ID, Code FROM CostTypes')}
        self._due, self._paid, self._deposits, self._beside, self._guessed = {}, {}, {}, {}, set()

    def fork(self) -> 'Ledger':
        """A second ledger that says the same; what is added to it does not show in this one."""
        out = Ledger.__new__(Ledger)
        out.__dict__.update(self.__dict__)
        out._paid = {lease_id: dict(months) for lease_id, months in self._paid.items()}
        out._deposits = {lease_id: list(booked) for lease_id, booked in self._deposits.items()}
        out._beside = {lease_id: list(entries) for lease_id, entries in self._beside.items()}
        out._guessed = set(self._guessed)
        return out

    def chain(self, lease_id) -> list:
        """The IDs of the leases that follow each other, the first one first; of one that stands alone just its own."""
        out = [lease_id]
        while out[0] in self.before:
            out.insert(0, self.before[out[0]])
        while out[-1] in self.after:
            out.append(self.after[out[-1]])
        return out

    def related(self, lease_id) -> set:
        """The leases a payment of these tenants may be for: their moves, and whatever else one of them rents."""
        people = self.leases[lease_id]['TenantIDs']
        return set(self.chain(lease_id)) | {row['ID'] for row in self.leases.values()
                                            if people & row['TenantIDs'] and not row['IsOwnUse']}

    # rents

    def due(self, lease_id, month: str) -> int:
        """What a lease owes for a month (ISO day of its first)."""
        if (lease_id, month) not in self._due:
            self._due[lease_id, month] = sum(leases.due_in_month(self.db, self.leases[lease_id], month).values())
        return self._due[lease_id, month]

    def rent(self, lease_id, day: str) -> int:
        """The rent of a whole month as it is agreed on a day."""
        term = leases.term_at(self.db, lease_id, day)
        return leases.total_of(term) if term else 0

    def paid(self, lease_id) -> dict:
        """``{month: cents}`` of the rents booked to a lease."""
        if lease_id not in self._paid:
            months = {}
            for month, _, cents in leases.paid_by_month(self.db, self.leases[lease_id], leases.RENT_CODES, '1900-01-01', '9999-12-31'):
                months[month] = months.get(month, 0) + cents
            self._paid[lease_id] = months
        return self._paid[lease_id]

    def lacks(self, lease_id, month: str) -> int:
        """What of the rent of a month is not paid; negative when more was paid than is due."""
        return self.due(lease_id, month) - self.paid(lease_id).get(month, 0)

    def open_in(self, lease_id, month: str) -> list:
        """What the leases of a chain lack for one month: ``[(lease ID, cents)]``, empty once it is paid.
        In the month of a move the whole rent is often booked to one of the two flats; what is too much
        there is not missing at the other one."""
        lacks = [(each, self.lacks(each, month)) for each in self.chain(lease_id)]
        left, out = sum(cents for _, cents in lacks), []
        for each, cents in lacks:
            cents = min(cents, left)
            if cents > 0:
                out.append((each, cents))
                left -= cents
        return out

    def missing(self, lease_id, before: str) -> list:
        """The months before ``before`` that are not paid in full, oldest first: ``[(lease ID, month, cents)]``.

        Counted from the first month anything was booked for. A lease may be older than the stock, and of the
        time before that nobody knows here what was paid."""
        months = [month for each in self.chain(lease_id) for month, cents in self.paid(each).items() if cents]
        out, month = [], min(months, default=before)
        while month < before:
            out += [(each, month, cents) for each, cents in self.open_in(lease_id, month)]
            month = add_months(month, 1)
        return out

    def debt(self, lease_id, before: str, cents: int):
        """Where a payment on an old debt belongs: ``(lease ID, month, what that month lacks)`` or None.

        To the oldest month that lacks as much. If none does, to the one that lacks most, unless the payment is
        more than double that: a debt is not paid off with the last few cents of some month."""
        missing = self.missing(lease_id, before)
        enough = [entry for entry in missing if entry[2] >= cents]
        most = max(missing, key=lambda entry: entry[2], default=None)
        return enough[0] if enough else most if most and most[2] * 2 >= cents else None

    # the deposit

    def _deposit_booked(self, lease_id) -> list:
        """What was booked as deposit to one lease: ``[paid, paid back]``, both without a sign."""
        if lease_id not in self._deposits:
            booked = [row['AmountCents'] for row in self.db.q(
                "SELECT b.AmountCents FROM Bookings b JOIN CostTypes c ON c.ID = b.CostTypeID WHERE b.LeaseID = ? AND c.Code = 'KAUTION'",
                (lease_id,))]
            self._deposits[lease_id] = [sum(cents for cents in booked if cents > 0), -sum(cents for cents in booked if cents < 0)]
        return self._deposits[lease_id]

    def deposit(self, lease_id) -> dict:
        """How the deposit of a lease stands: ``Agreed`` in it, ``Paid`` and paid ``Back`` for it, and ``Before``, what the
        tenants brought along from the leases before it. ``Open`` is what of the agreed sum is still to come, ``Over``
        what is too much. Both are 0 once they have moved on, for the deposit went with them, and once it was
        given back at the end."""
        chain, agreed = self.chain(lease_id), self.leases[lease_id]['DepositCents']
        paid, back = self._deposit_booked(lease_id)
        before = sum(earlier - returned for earlier, returned in map(self._deposit_booked, chain[:chain.index(lease_id)]))
        lacks = agreed - before - paid + back if agreed and chain[-1] == lease_id and not self._given_back(lease_id) else 0
        return {'Agreed': agreed, 'Before': before, 'Paid': paid, 'Back': back, 'Open': max(lacks, 0), 'Over': max(-lacks, 0)}

    def _given_back(self, lease_id) -> bool:
        return bool(self.leases[lease_id]['EndDate'] and self._deposit_booked(lease_id)[1])

    def open_deposit(self, lease_id) -> int:
        """What can still be paid on the deposit agreed in a lease, to whichever lease of the chain the rest was booked."""
        if self._given_back(lease_id):
            return 0
        booked = [self._deposit_booked(each) for each in self.chain(lease_id)]
        return max(self.leases[lease_id]['DepositCents'] - sum(paid - back for paid, back in booked), 0)

    # habits

    def _what_was_beside(self, lease_id) -> list:
        """What stood beside the rent in the payments of a chain so far: ``[(kind, cents, day, sure)]``."""
        chain = self.chain(lease_id)
        if chain[0] not in self._beside:
            payments = {}
            for row in self.db.q(f"SELECT * FROM Bookings WHERE TransactionID IS NOT NULL AND LeaseID IN ({', '.join('?' for _ in chain)}) "
                                 'ORDER BY BookingDate, ID', chain):
                payments.setdefault((row['BookingDate'], row['TransactionID']), []).append(row)
            self._beside[chain[0]] = [entry for (day, _), lines in payments.items() for entry in self._sorted_out(day, lines, True)]
        return self._beside[chain[0]]

    def _sorted_out(self, day: str, lines, sure: bool) -> list:
        rents, deposit = {}, 0
        for line in lines:
            code = self.codes.get(line['CostTypeID'])
            if code in leases.RENT_CODES:
                month = (line['PeriodFrom'] or '')[:7]
                rents[month] = rents.get(month, 0) + line['AmountCents']
            elif code == 'KAUTION':
                deposit += line['AmountCents']
        out = [('deposit', deposit, day, sure)] if rents and deposit > 0 else []
        # the rent is the one of the latest month; what is for an earlier one, or for none, was a debt
        return out + ([('arrears', sum(rents.values()) - rents[max(rents)], day, sure)] if len(rents) > 1 else [])

    def seen(self, lease_id, kind: str, cents: int) -> tuple:
        """When so many cents beside a rent were last booked as this kind (``deposit``, ``arrears``): ``(day, sure)``.
        ``('', False)`` if never; not sure when that is itself only a guess (:meth:`add`)."""
        found = [(sure, day) for each, amount, day, sure in self._what_was_beside(lease_id) if (each, amount) == (kind, cents)]
        sure, day = max(found, default=(False, ''))
        return day, sure

    # what is only proposed

    def guessed(self, lease_id) -> bool:
        """Does what this ledger says about a chain rest on a booking that needs a look first?"""
        return self.chain(lease_id)[0] in self._guessed

    def add(self, day: str, lines: list, sure: bool = False) -> None:
        """Count the lines of a booking as if it were made. Nothing is stored."""
        mine = [line for line in lines if line['LeaseID'] in self.leases]
        for first, lease_id in {self.chain(line['LeaseID'])[0]: line['LeaseID'] for line in mine}.items():
            self._what_was_beside(lease_id).extend(self._sorted_out(day, lines, sure))
            if not sure:
                self._guessed.add(first)
        for line in mine:
            lease_id, code, cents = line['LeaseID'], self.codes.get(line['CostTypeID']), line['AmountCents']
            if code in leases.RENT_CODES:
                month, paid = (line['PeriodFrom'] or day)[:8] + '01', self.paid(lease_id)
                paid[month] = paid.get(month, 0) + cents
            elif code == 'KAUTION':
                self._deposit_booked(lease_id)[cents < 0] += abs(cents)
