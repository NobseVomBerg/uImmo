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
import heapq
import statistics
from typing import NamedTuple

from . import leases
from .util import add_months, clean_iban, squeeze, to_date

MAX_GAP, MAX_OVERLAP = 92, 62           # days between the end of one lease and the start of the next one of the same people
PAID_AHEAD, PAID_LATE = -31, 45         # days after the first of its month a rent is paid; later than that it is a debt
WITH_THE_KEYS = 10                      # days before or after they moved in: that is the first rent and no habit
EARLY, LATE = -7, 10                    # days off the usual one that are nothing special
CAME_BACK = 60                          # days in which a direct debit may be returned, about eight weeks


class _Habit(NamedTuple):
    """What a payment says about the ones to come. ``day``: the rent for ``place``, ``(lease ID, month)``, was paid so many days
    after the first of that month. ``deposit`` and ``arrears``: so many cents came with it, and for a debt its ``place``. ``rent``: all
    of the payment, so many cents, was the rent for the month in ``place``; ``mixed``: it was that and something else, ``other``:
    no rent at all. Those three know the ``purpose``. ``tx``: the ID of the payment."""
    kind: str
    number: int
    day: str
    sure: bool
    tx: int
    account: str = ''
    place: tuple = None
    purpose: str = ''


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
        self._first_day = db.val('SELECT MIN(BookingDate) FROM BankTransactions')
        self._due, self._paid, self._open, self._deposits, self._habits, self._guessed = {}, {}, {}, {}, {}, set()

    def fork(self) -> 'Ledger':
        """A second ledger that says the same; what is added to it does not show in this one."""
        out = Ledger.__new__(Ledger)
        out.__dict__.update(self.__dict__)
        out._paid = {lease_id: dict(months) for lease_id, months in self._paid.items()}
        out._open = dict(self._open)
        out._deposits = {lease_id: list(booked) for lease_id, booked in self._deposits.items()}
        out._habits = {lease_id: list(entries) for lease_id, entries in self._habits.items()}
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
        there is not missing at the other one. And a month never lacks more than its rent, even if a debit came back
        that nobody has seen coming in."""
        chain = self.chain(lease_id)
        if (chain[0], month) not in self._open:
            lacks = [(each, min(self.lacks(each, month), self.due(each, month))) for each in chain]
            left, out = sum(cents for _, cents in lacks), []
            for each, cents in lacks:
                cents = min(cents, left)
                if cents > 0:
                    out.append((each, cents))
                    left -= cents
            self._open[chain[0], month] = out
        return self._open[chain[0], month]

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

    def from_the_start(self, lease_id) -> bool:
        """Do the bank movements begin before these tenants moved in? If not, nobody knows here what was paid before, and what
        may still be owed from that time. Ten days, for the first rent comes a little early."""
        start = to_date(self.leases[self.chain(lease_id)[0]]['StartDate'])
        return bool(self._first_day) and (to_date(self._first_day) - start).days <= 10

    def shows(self, lease_id, month: str) -> bool:
        """Would a rent for this month be known here? If the lease is older than the bank movements, only when something is
        booked for an earlier month, or when it was collected and came back."""
        return self.from_the_start(lease_id) \
            or any(cents and earlier < month for each in self.chain(lease_id) for earlier, cents in self.paid(each).items()) \
            or any(habit.kind == 'rent' and habit.number < 0 and habit.place[1] == month for habit in self._habits_of(lease_id))

    def debt(self, lease_id, before: str, cents: int, named: str = None):
        """Where a payment on an old debt belongs: ``(lease ID, month, what that month lacks, sure)`` or None.

        To the month that is ``named``, or to the one the last instalment was for, as long as it lacks as much; otherwise
        to the oldest one that does. That is sure only when there is no other, and none from before the bank movements
        (:meth:`from_the_start`). Where another one lacks as much, the month of the last instalment is not sure either, if
        nobody knows here what it lacks (:meth:`shows`). If none lacks as much, to the one that lacks most, unless the
        payment is more than double that: a debt is not paid off with the last few cents of some month."""
        missing = self.missing(lease_id, before)
        enough = [entry for entry in missing if entry[2] >= cents]
        if enough:
            last = max((habit for habit in self._habits_of(lease_id) if habit.kind == 'arrears' and habit.place),
                       key=lambda habit: (habit.sure, habit.day), default=None)
            same = [entry for entry in enough if entry[1] == named] if named else [entry for entry in enough if last and entry[:2] == last.place]
            if same:
                sure = len(same) == 1 and (bool(named) or len(enough) == 1 or self.shows(lease_id, same[0][1]))
            else:
                sure = len(enough) == 1 and not named and self.from_the_start(lease_id)
            return (*(same or enough)[0], sure)
        most = max(missing, key=lambda entry: entry[2], default=None)
        return (*most, False) if most and most[2] * 2 >= cents else None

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

    def _habits_of(self, lease_id) -> list:
        """What the payments for the leases of a chain say about habits, see :meth:`_sorted_out`."""
        chain = self.chain(lease_id)
        if chain[0] not in self._habits:
            theirs, lines = f"FROM Bookings WHERE LeaseID IN ({', '.join('?' for _ in chain)})", {}
            for row in self.db.q(f'SELECT * {theirs} ORDER BY ID', chain):
                lines.setdefault(row['TransactionID'], []).append(row)
            self._habits[chain[0]] = [habit for tx in self.db.q(
                f'SELECT * FROM BankTransactions WHERE ID IN (SELECT TransactionID {theirs}) ORDER BY BookingDate, ID', chain)
                for habit in self._sorted_out(tx, lines[tx['ID']], True, True)]
        return self._habits[chain[0]]

    def _sorted_out(self, tx, lines, sure: bool, month_sure: bool) -> list:
        """What the lines of one payment say about habits. The rents of two months that follow each other say nothing about
        the day they pay: that may be one in advance, or one that is late."""
        day, total, account, rents, deposit = tx['BookingDate'], tx['AmountCents'], clean_iban(tx['CounterpartyIBAN']), {}, 0
        for line in lines:
            code = self.codes.get(line['CostTypeID'])
            if code in leases.RENT_CODES:
                place = (line['PeriodFrom'] or '')[:7], line['LeaseID']
                rents[place] = rents.get(place, 0) + line['AmountCents']
            elif code == 'KAUTION':
                deposit += line['AmountCents']
        months = {month for month, _ in rents}
        if months == {''} and [total] == [self.due(lease_id, f'{day[:7]}-01') for _, lease_id in rents]:
            # just the rent, and nobody said of which month: that tells nothing, neither for nor against the next one
            return [_Habit('rent', total, day, False, tx['ID'], account, (max(rents)[1], f'{day[:7]}-01'), tx['Purpose'])]
        if len(months) != 1 or months == {''} or sum(rents.values()) != total:
            out = [_Habit('mixed' if rents else 'other', total, day, sure, tx['ID'], account, None, tx['Purpose'])]
        else:
            out = [_Habit('rent', total, day, sure, tx['ID'], account, (max(rents)[1], f'{max(months)}-01'), tx['Purpose'])]
        if not rents or total < 0:
            return out                                                  # what comes back says nothing about the day they pay
        if deposit > 0:
            out.append(_Habit('deposit', deposit, day, sure, tx['ID']))
        # the rent is the one of the month nearest to the day; what is for an earlier one, or for none, was a debt
        late = {month: (to_date(day) - to_date(f'{month}-01')).days for month in months if month}
        nearest = min(late, key=lambda month: abs(late[month]), default='')
        if nearest and late[nearest] <= PAID_LATE:
            if add_months(f'{nearest}-01', -1)[:7] not in months and self._tells(max(rents)[1], f'{nearest}-01', late[nearest]):
                out.append(_Habit('day', late[nearest], day, month_sure, tx['ID'], account, (max(rents)[1], f'{nearest}-01')))
            rents = {place: cents for place, cents in rents.items() if place[0] < nearest}
        if rents:
            month, lease_id = max(rents)
            place = (lease_id, f'{month}-01') if month and len(rents) == 1 else None
            out.append(_Habit('arrears', sum(rents.values()), day, sure, tx['ID'], place=place))
        return out

    def _tells(self, lease_id, month: str, late: int) -> bool:
        """Does a rent paid ``late`` days after the first of its month say when they usually pay? The first one does not: it is
        due when they get the keys. Unless they live there from the first of a month on and paid it a good while before or after."""
        moved_in = self.leases[self.chain(lease_id)[0]]['StartDate']
        return PAID_AHEAD <= late <= PAID_LATE and (moved_in[:7] != month[:7] or moved_in[8:10] == '01' and abs(late) > WITH_THE_KEYS)

    def seen(self, lease_id, kind: str, cents: int, place: tuple = None) -> tuple:
        """When so many cents beside a rent were last booked as this kind (``deposit``, ``arrears``): ``(day, sure)``.
        ``('', False)`` if never; not sure when that is itself only a guess (:meth:`add`). ``place``: only what was for
        the debt of this lease and month."""
        found = [(habit.sure, habit.day) for habit in self._habits_of(lease_id)
                 if (habit.kind, habit.number) == (kind, cents) and place in (None, habit.place)]
        sure, day = max(found, default=(False, ''))
        return day, sure

    def booked_as_rent(self, lease_id, cents: int, day: str, account: str, month: str, words: tuple = ()) -> str:
        """The day on which so many cents from this account were booked as the rent of another month and nothing else, or ''.
        What somebody has looked at once need not be looked at every month - as long as the rent agreed is the same as it
        was then, the same sum was not something else at a time nearer to ``day``, and it came at about the same time of
        the month: what was paid long after its month was a debt. ``words``: one of them has to stand in the purpose of
        that payment as well, or nobody has looked at what they say."""
        last = self._last_time(lease_id, cents, day, account)
        if last is None or last.kind != 'rent' or last.place[1] == month or words and not any(word in squeeze(last.purpose) for word in words):
            return ''
        if abs((to_date(last.day) - to_date(last.place[1])).days - (to_date(day) - to_date(month)).days) > 15:
            return ''
        then, now = (sum(self.due(each, start) for each in self.chain(lease_id)) for start in (last.place[1], month))
        return last.day if then == now else ''

    def _last_time(self, lease_id, cents: int, day: str, account: str):
        """What the same sum from this account was at the time nearest to ``day``. That it was the rent and nothing else has
        to be certain; that it was something else need not be."""
        same = [habit for habit in self._habits_of(lease_id) if habit.number == cents and habit.account == account
                and (habit.kind in ('mixed', 'other') or habit.kind == 'rent' and habit.sure)]
        return min(same, key=lambda habit, on=to_date(day): abs((to_date(habit.day) - on).days), default=None)

    def was_more(self, lease_id, cents: int, day: str, account: str) -> str:
        """The day on which the same sum was a rent and something else, or '' if the last time it was not."""
        last = self._last_time(lease_id, cents, day, account)
        return last.day if last and last.kind == 'mixed' else ''

    def came_in(self, lease_id, cents: int, day: str, account: str) -> list:
        """The payments of just this sum in the eight weeks before ``day`` that have not come back yet, the last one first.
        Any account will do when the bank does not say from which one the money was taken back."""
        same = [habit for habit in self._habits_of(lease_id) if habit.kind in ('rent', 'mixed', 'other') and abs(habit.number) == cents
                and account in ('', habit.account) and 0 < (to_date(day) - to_date(habit.day)).days <= CAME_BACK]
        out = []
        for habit in sorted(same, key=lambda habit: habit.day):
            if habit.number > 0:
                out.insert(0, habit)
            else:
                del out[:1]
        return out

    def came_before(self, lease_id, cents: int, account: str) -> bool:
        """Did just this sum come from this account before, whatever it was for?"""
        return any(habit.number == cents and habit.kind in ('rent', 'mixed', 'other') and habit.account == account
                   for habit in self._habits_of(lease_id))

    def rents_of(self, lease_id) -> list:
        """The payments that have a rent of these tenants in them: ``[(account, ID, day, cents)]``."""
        return [(habit.account, habit.tx, habit.day, habit.number) for habit in self._habits_of(lease_id)
                if habit.kind in ('rent', 'mixed') and habit.number > 0]

    def rhythm(self, lease_id, day: str, account: str, named: list = (), beside: set = frozenset()) -> tuple:
        """When these tenants pay from this account: how many days after the first of the month a rent is for, ``(days, sure)``.
        The middle one of the five payments around that day; ``(None, False)`` if there is none, if most of them say
        something else, or if all there is came after the end of its month: once is late, and no habit.

        ``named``: the payments from there that are open and name their month, ``[(ID, day, month, days after its first)]``. One
        may be out of turn, two or more are a habit. ``beside``: the IDs of those that say nothing, for another rent came
        within a few days (both from :func:`uimmo.tenant_payments.told`). What is only proposed counts, and is not sure, as
        long as nothing better is known. An account of its own has its own habits: the office pays before the month
        begins, and the tenant the rest of the rent when the wages come. Of several payments for one month the first one
        counts; what follows is what was missing."""
        first, sure, guesses = {}, set(), []
        for habit in self._habits_of(lease_id):
            if habit.kind == 'day' and habit.tx not in beside:
                entry, key = (habit.day, habit.tx, habit.number), (habit.account, habit.place[1])
                first[key] = min(first.get(key, entry), entry)
                if not habit.sure:
                    guesses.append((key, entry))
                elif habit.account == account:
                    sure.add((key, entry))
        told = set(sure)
        for tx, on, month, late in named:
            if tx not in beside and self._tells(lease_id, month, late):
                entry, key = (on, tx, late), (account, month)
                first[key] = min(first.get(key, entry), entry)
                told.add((key, entry))
        sure, told, guesses = ([entry for key, entry in found if entry == first[key]] for found in (sure, told, guesses))
        certain = bool(sure) or len(told) > 1
        found = sorted(told) if certain else guesses
        near = [late for *_, late in heapq.nsmallest(5, found, key=lambda one, on=to_date(day): abs((to_date(one[0]) - on).days))]
        days = statistics.median_low(near) if near else None
        if not near or near[1:] and sum(EARLY <= each - days <= LATE for each in near) * 2 <= len(near) or near == [days] and days > 31:
            return None, False
        return days, certain

    # what is only proposed

    def guessed(self, lease_id, month: str = None) -> bool:
        """Does what this ledger says about a chain, or about one ``month`` of it, rest on a booking that needs a look first?"""
        first = self.chain(lease_id)[0]
        return (first if month is None else (first, month)) in self._guessed

    def add(self, tx, lines: list, sure: bool = False, month_sure: bool = False) -> None:
        """Count the lines for a payment as if it were booked. Nothing is stored. ``month_sure``: the month of the rent is
        certain, whatever the rest is."""
        mine = [line for line in lines if line['LeaseID'] in self.leases]
        for first in {self.chain(line['LeaseID'])[0] for line in mine}:
            theirs = [line for line in mine if self.chain(line['LeaseID'])[0] == first]
            self._habits_of(first).extend(self._sorted_out(tx, theirs, sure, month_sure))
            if not sure:
                self._guessed.add(first)
        for line in mine:
            lease_id, code, cents = line['LeaseID'], self.codes.get(line['CostTypeID']), line['AmountCents']
            if code in leases.RENT_CODES:
                month, paid = (line['PeriodFrom'] or tx['BookingDate'])[:8] + '01', self.paid(lease_id)
                paid[month] = paid.get(month, 0) + cents
                if not sure:
                    self._guessed.add((self.chain(lease_id)[0], month))
                self._open.pop((self.chain(lease_id)[0], month), None)
            elif code == 'KAUTION':
                self._deposit_booked(lease_id)[cents < 0] += abs(cents)
