# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Which lease the money of a tenant is for, when a booking names only the flat.

The account of a tenant and the advances in a statement go by the lease of a booking and not by its property: in the month of a move two
tenants pay for one flat, and a deposit goes back when somebody else lives there already. Who books by hand thinks of the flat, though.
So the lease is worked out here from the property, the time and the payer (:meth:`Tenancies.find`). If only one can be meant, it is that
one, and a rent gets its month as well (:meth:`Tenancies.month`). If there are several, the user is asked (:class:`Unclear`). If there is
none - somebody moved out years ago, and nobody enters their lease any more -, the booking has none.

Every booking made by hand goes through this (:func:`uimmo.banking.book`), and so does what a rule or a word proposes
(:mod:`uimmo.suggest`). What was booked before is found by :func:`loose`.
"""
import datetime
from collections import Counter
from typing import NamedTuple

from . import contacts, leases
from .errors import ValidationError
from .tenancies import PAID_LATE, Ledger
from .tenant_payments import AFTER_END, BEFORE_START, names_of, usual_month, words_of
from .util import MONTHS, add_months, clean_iban, fmt_date, fold, month_end, month_start, to_date, tokens

DEPOSIT, STATEMENT = 'KAUTION', 'BK_ABRECHNUNG'
#: the kinds of cost that are for a tenancy
TENANCY = frozenset({*leases.RENT_CODES, DEPOSIT, STATEMENT})
GIVEN_BACK, SETTLED = 400, 730      # days after the end of a lease in which its deposit goes back, and a statement is paid
PAID_EARLY = 15                     # days before the first of its month a rent usually comes at most
INSTALMENTS = 100                   # days after the start of a lease in which its deposit is paid, in three parts at most
PAYER, ONLY = 'Zahlung des Mieters', 'einziger Mietvertrag in dieser Zeit'
AMOUNT, TIME = 'Betrag passt zu diesem Mietvertrag', 'Zeit passt am besten zu diesem Mietvertrag'
USUAL, NEAR = 2, 1                  # the time fits, or it does for a debt or for somebody about to move in
LEAD = 2                            # points one lease must be ahead of the others, see Tenancies.find
NAMED = 3                           # leases a question names at most
_MONTHS = {fold(name): number for name, number in MONTHS.items()}


class Unclear(ValidationError):
    """Several leases may be meant. ``choice``: which; ``number``: of the line, counted from 1."""

    def __init__(self, message: str, choice: list, number: int = 1):
        super().__init__(message, 'LeaseID')
        self.choice, self.number = choice, number


class Found(NamedTuple):
    """``lease``: the one that is meant, and ``why``. ``choice``: it is not told which of these. ``theirs``: those of the payer, if
    they are for something else than what was chosen or for another time."""
    lease: dict = None
    why: str = ''
    choice: tuple = ()
    theirs: tuple = ()


class Tenancies:
    """The leases of a stock, with all their tenants can be recognised by."""

    def __init__(self, db, found: list = None, own_ibans: set = None, owners: contacts.Owners = None, ledger: Ledger = None):
        """``found`` and the rest: what :class:`uimmo.suggest.Context` has loaded already."""
        self.ledger = ledger or Ledger(db)
        self.leases = [lease for lease in (_load(db, self.ledger) if found is None else found) if not lease['IsOwnUse']]
        self.by_id = {lease['ID']: lease for lease in self.leases}
        self.names = {word for lease in self.leases for person in lease['TenantList'] for word in tokens(person['FirstName'], 2).union(*names_of(person))}
        self.full_names, self.surnames = ({lease['ID']: [words for person in lease['TenantList'] for words in names(person)] for lease in self.leases}
                                          for names in (contacts.full_names, names_of))
        self.own_ibans = {row[0] for row in db.q("SELECT IBAN FROM BankAccounts WHERE IBAN <> ''")} if own_ibans is None else own_ibans
        self.owners = owners or contacts.Owners(db)
        places = db.q('SELECT ID, ParentID, Abbreviation, Street, City FROM Properties')
        self.place_of = {row['ID']: row['Abbreviation'] for row in places}
        # "Miete Mai" names no tenant called Mai, and "Miete Am Berg 4" none called Berg
        self.no_names = set(_MONTHS).union(*(tokens(f"{row['Street']} {row['City']}") for row in places))
        parts = Counter(row['ParentID'] for row in places)
        self.units = {row['ID']: parts[row['ID']] or 1 for row in places}                   # how many things can be let there
        self.units[None] = sum(not parts[row['ID']] for row in places)

    def find(self, code: str, line: dict, day: str, tx=None) -> Found:
        """The lease a line of a booking is for. ``day``: when it was paid. ``tx``: the bank movement, None for cash.

        The payer tells, if they are known as a tenant. Between several leases of theirs, and where nobody knows the payer, one has
        to be ahead by two points: the usual time counts two, an amount that is to the cent what they owe two as well, and that the
        same account has paid for it before one. Where nobody knows the payer and only the house was chosen, or nothing, the user is
        asked: the leases of the other flats may not have been entered yet."""
        back, place, purpose = line['AmountCents'] < 0, line.get('PropertyID'), (tx['Purpose'] if tx else line.get('Text')) or ''
        iban, of_owner = clean_iban(tx['CounterpartyIBAN']) if tx else '', tx is not None and self.owners.paid(tx)
        if iban in self.own_ibans or of_owner and back:
            return Found()                      # put aside, from one account of the owner to another
        says = words_of(purpose, day, self.names)

        def time(lease: dict) -> int:
            return _in_time(lease, code, line, day, says.debt or says.perhaps_debt)

        here = [lease for lease in self.leases if place in (None, lease['PropertyID'], lease['ParentID'])]
        fits = [lease for lease in here if time(lease)]
        if not fits and code == DEPOSIT and back:
            fits = [lease for lease in here if lease['StartDate'] <= day <= (lease['EndDate'] or day)]          # a part of it, and they stay
        # an owner hands in what tenants gave them: neither their name nor their account says whose it is, only the purpose
        payer, account = ('', '') if of_owner or not tx else (tx['CounterpartyName'], iban)
        theirs, certain = self._leases_of(line.get('ContactID'), account, payer, purpose)
        paid_for = {lease['ID'] for lease in here if account and account in lease['RuleIbans']}
        if theirs:
            of_them = [lease for lease in fits if lease in theirs]
            if not of_them:
                before = [lease for lease in theirs if lease in here]
                if certain and len(before) == 1 and not line.get('PeriodFrom') and not any(map(time, theirs)):
                    return Found(before[0], PAYER)          # a debt, paid when somebody else lives there already
                # they live elsewhere now, or their time here is over
                return Found(choice=_sorted(fits + theirs), theirs=_sorted([lease for lease in theirs if time(lease)] or theirs))
            possible, why = of_them, PAYER
        else:
            # the account has paid for somebody who has left. An authority pays for one tenant after the other, a mother does not
            left = [lease for lease in here if lease['ID'] in paid_for] if paid_for.isdisjoint(lease['ID'] for lease in fits) else []
            if left and not fits:
                return Found(choice=_sorted(left), theirs=_sorted(left))
            possible, why = fits + left, ONLY
            if self.units.get(place, 1) > 1:
                return Found(choice=_sorted(possible))
        if len(possible) == 1:
            return Found(possible[0], why)
        points = {lease['ID']: 2 * (time(lease) == USUAL) + 2 * self._agrees(lease, code, line, day) + (lease['ID'] in paid_for)
                  for lease in possible}
        first, second = sorted([*points.values(), 0, 0], reverse=True)[:2]
        lease = next((lease for lease in fits if points.get(lease['ID']) == first), None)
        if lease and first - second >= LEAD:
            return Found(lease, AMOUNT if self._agrees(lease, code, line, day) else why if theirs else TIME)
        return Found(choice=_sorted(possible))

    def _leases_of(self, contact_id, account: str, payer: str, purpose: str) -> tuple:
        """The leases of the tenants a payment is known to be from: ``(leases, certain)``. Certain is a contact, an account of their
        own or a full name; a surname others may have as well."""
        def named(names: dict, shortest: int) -> list:
            texts = (tokens(payer, shortest), frozenset()), (tokens(purpose, shortest), self.no_names)
            return [lease for lease in self.leases if any(name <= words and not name <= others for words, others in texts for name in names[lease['ID']])]

        known = [lease for lease in self.leases if contact_id in lease['TenantIDs'] or account and account in lease['Ibans']]
        known += [lease for lease in named(self.full_names, 2) if lease not in known]
        return (known, True) if known else (named(self.surnames, 3), False)

    def _agrees(self, lease: dict, code: str, line: dict, day: str) -> bool:
        """Is an amount to the cent what a lease owes at that time?"""
        cents = abs(line['AmountCents'])
        if code == DEPOSIT:
            return cents == lease['DepositCents']
        month, near = month_start(line.get('PeriodFrom') or day), (0,) if line.get('PeriodFrom') else (0, 1, -1)
        return code == leases.WHOLE_RENT and (cents == self.ledger.rent(lease['ID'], min(day, lease['EndDate'] or day))
                                              or any(cents == self.ledger.due(lease['ID'], add_months(month, off)) for off in near))

    def settle(self, code: str, line: dict, day: str, tx=None) -> dict:
        """What is missing in a line (:meth:`columns`), {} if it is for no lease here. Raises :class:`Unclear`. Where the lease has been
        chosen that is the month at most, and only for just the rent of it: of anything else the user knows more."""
        if line.get('LeaseID'):
            lease = self.by_id.get(line['LeaseID']) if code in leases.RENT_CODES else None
            month = self.month(lease, line, day, tx) if lease else ''
            return _period(month) if month and line['AmountCents'] == self.ledger.due(lease['ID'], month) else {}
        found = self.find(code, line, day, tx)
        if found.choice:
            raise Unclear(f"{self._question(found, line)} Bitte den Mietvertrag wählen oder „ohne Mietvertrag“.", list(found.choice))
        return self.columns(found.lease, code, line, day, tx) if found.lease else {}

    def columns(self, lease: dict, code: str, line: dict, day: str, tx=None) -> dict:
        """``LeaseID`` and ``PropertyID``: the house was enough to find the lease, what is booked is for its flat. And the period of a
        rent that names none."""
        out = {'LeaseID': lease['ID'], 'PropertyID': lease['PropertyID'] if line.get('PropertyID') in (None, lease['ParentID']) else line['PropertyID']}
        month = self.month(lease, line, day, tx) if code in leases.RENT_CODES and not line.get('PeriodFrom') else ''
        return {**out, **_period(month)} if month else out

    def month(self, lease: dict, line: dict, day: str, tx=None) -> str:
        """The month a rent is for, if that is certain: the one its purpose names, else the one it was paid in or, in the last days of
        one, the next. '' if both may be meant, if the month before lacks as much, or if the purpose speaks of a debt or of several
        months: then the account counts it by the day, until the user says what it is for."""
        says, cents = words_of((tx['Purpose'] if tx else line.get('Text')) or '', day, self.names), line['AmountCents']
        if cents <= 0 or says.debt or says.perhaps_debt or says.more_months or says.statement:
            return ''

        def lacks(month: str) -> int:
            return self.ledger.lacks(lease['ID'], month)

        # "Miete Emil Mai" does not speak of May
        theirs = {_MONTHS.get(word) for name in self.surnames[lease['ID']] for word in name}
        if says.month and to_date(says.month).month not in theirs:
            return says.month if cents <= lacks(says.month) else ''
        current = month_start(max(day, lease['StartDate']))                 # what comes before they move in is for the first month
        before = add_months(current, -1)
        # it may be for a month that lacks as much, or that nothing came for yet: somebody pays all of it for half a month
        possible = [month for month in dict.fromkeys((current, max(current, usual_month(day))))
                    if lacks(month) >= cents or 0 < lacks(month) == self.ledger.due(lease['ID'], month)]
        if len(possible) != 1 or lacks(possible[0]) < cents or lacks(before) >= cents and self.ledger.shows(lease['ID'], before):
            return ''
        return possible[0]

    def _question(self, found: Found, line: dict) -> str:
        chosen = line.get('PropertyID')
        place = self.place_of.get(chosen, '')
        if found.theirs and place and not any(chosen in (lease['PropertyID'], lease['ParentID']) for lease in found.theirs):
            whose = ' und '.join(f"{leases.who(lease)} ({lease['Abbreviation']})" for lease in found.theirs[:NAMED])
            return f'Die Zahlung kommt von {whose}, gewählt ist {place}.'
        *others, last = [f'{leases.who(lease)} ({days(lease)})' for lease in (found.theirs or found.choice)]
        named = f"{', '.join(others)} und {last}" if others else last
        if found.theirs:
            return f'Der Mietvertrag des Zahlers passt zeitlich nicht: {named}.'
        if not place:
            return 'Ohne Objekt lässt sich der Mietvertrag nicht bestimmen.'
        if len(found.choice) == 1:
            return f'{place} hat mehrere Einheiten.'
        return f'Zu {place} passen mehrere Mietverträge{f": {named}" if len(found.choice) <= NAMED else ""}.'


def _period(month: str) -> dict:
    return {'PeriodFrom': month, 'PeriodTo': month_end(month)}


def _sorted(found: list) -> tuple:
    return tuple(sorted(found, key=lambda lease: (lease['Abbreviation'].casefold(), lease['StartDate'])))


def name_of(lease: dict) -> str:
    """A lease as lists name it: "Ahorn7-EG – Quast, Ida"."""
    return f"{lease['Abbreviation']} – {leases.who(lease)}"


def days(lease: dict) -> str:
    return f"{fmt_date(lease['StartDate'])} – {fmt_date(lease['EndDate'])}" if lease['EndDate'] else f"ab {fmt_date(lease['StartDate'])}"


def _load(db, ledger: Ledger) -> list:
    """The leases as :class:`uimmo.suggest.Context` has them, as far as they are needed here."""
    people, accounts, rules, out = {}, {}, {}, []
    for row in db.q('SELECT t.LeaseID, c.* FROM LeaseTenants t JOIN Contacts c ON c.ID = t.ContactID ORDER BY t.IsPrimary DESC, c.LastName, c.ID'):
        people.setdefault(row['LeaseID'], []).append(dict(row))
    for row in db.q('SELECT ContactID, IBAN FROM ContactBankAccounts'):
        accounts.setdefault(row['ContactID'], set()).add(row['IBAN'])
    for row in db.q("SELECT r.LeaseID, r.MatchIBAN FROM BookingRules r LEFT JOIN CostTypes c ON c.ID = r.CostTypeID "
                    "WHERE r.IsActive = 1 AND r.LeaseID IS NOT NULL AND r.MatchIBAN <> '' AND c.Kind IS NOT 'expense'"):
        rules.setdefault(row['LeaseID'], set()).add(row['MatchIBAN'])
    for row in db.q('SELECT l.*, p.Abbreviation, p.ParentID, p.ObjectType FROM Leases l JOIN Properties p ON p.ID = l.PropertyID '
                    'ORDER BY p.Abbreviation COLLATE NOCASE, l.StartDate'):
        tenants = people.get(row['ID'], [])
        out.append({**dict(row), 'TenantList': tenants, 'TenantIDs': {person['ID'] for person in tenants},
                    'Tenants': ' / '.join(contacts.display_name(person) for person in tenants),
                    'Ibans': {iban for person in tenants for iban in accounts.get(person['ID'], ())},
                    'RuleIbans': {iban for other in ledger.related(row['ID']) for iban in rules.get(other, ())}})
    return out


def _in_time(lease: dict, code: str, line: dict, day: str, debt: bool = False) -> int:
    """Can a line be for a lease, by the time it names or else by the day it was paid? ``USUAL``, ``NEAR`` or 0. ``debt``: the purpose
    speaks of an old one, and then the day says little."""
    start, end, paid = to_date(lease['StartDate']), to_date(lease['EndDate']) or datetime.date.max, to_date(day)
    first, last = line.get('PeriodFrom'), line.get('PeriodTo')
    if first:
        # without an end it is a month: that is how the app writes down a rent
        first, last = (first, last) if last else (month_start(first), month_end(first))
        return USUAL if start <= to_date(last) and end >= to_date(first) else 0
    early, late, back = (start - paid).days, (paid - end).days, line['AmountCents'] < 0
    if code == DEPOSIT:
        if back:
            return USUAL if -BEFORE_START <= late <= GIVEN_BACK else 0
        return 0 if early > BEFORE_START or late > 0 else USUAL if -early <= INSTALMENTS else NEAR
    if code == STATEMENT:
        return USUAL if early <= 0 and late <= SETTLED else 0
    # a rent: the months it can be for, by how early and how late one is paid
    first, last = paid - datetime.timedelta(days=PAID_LATE), paid + datetime.timedelta(days=PAID_EARLY)
    first = first if first.day == 1 else to_date(add_months(first.isoformat(), 1))
    if start <= to_date(month_end(last.isoformat())) and end >= first:
        return NEAR if debt else USUAL
    return NEAR if 0 < early <= BEFORE_START or early <= 0 and late <= (GIVEN_BACK if debt else AFTER_END if back else 0) else 0


class Loose(NamedTuple):
    """Bookings that name no lease, oldest first: those that are meant for this one, and those that may be for another as well."""
    meant: list
    unclear: list


def loose(db, units: list) -> dict:
    """The rents, advances and deposits that were booked without a lease: ``{lease ID: Loose}``. Not among them: where somebody said that
    there is none (``NoLease``), and what may be for any of many leases. ``units``: the IDs of the properties whose leases are asked
    for; what was booked for their house, or for no property at all, may be for them as well."""
    units = tuple(units)
    these = ', '.join('?' for _ in units)
    rows = db.q('SELECT b.*, c.Code, c.Name AS CostTypeName, t.CounterpartyName, t.CounterpartyIBAN, t.Purpose FROM Bookings b '
                'JOIN CostTypes c ON c.ID = b.CostTypeID LEFT JOIN BankTransactions t ON t.ID = b.TransactionID '
                f"WHERE b.LeaseID IS NULL AND b.NoLease = 0 AND c.Code IN ({', '.join('?' for _ in TENANCY)}) AND (b.PropertyID IS NULL OR "
                f'b.PropertyID IN ({these}) OR b.PropertyID IN (SELECT ParentID FROM Properties WHERE ID IN ({these}))) '
                'ORDER BY b.BookingDate, b.ID', (*TENANCY, *units, *units))
    out, known = {}, Tenancies(db) if rows else None
    for row in map(dict, rows):
        found = known.find(row['Code'], row, row['BookingDate'], row if row['TransactionID'] else None)
        if found.lease:
            out.setdefault(found.lease['ID'], Loose([], [])).meant.append(row)
        for lease in found.choice if len(found.choice) <= NAMED else ():
            out.setdefault(lease['ID'], Loose([], [])).unclear.append(row)
    return out
