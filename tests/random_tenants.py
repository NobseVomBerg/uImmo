# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Made-up lives of tenants: what they pay on which day, and what each payment is for.

The other tests hold cases somebody thought of. Here they are drawn by lot: tenants who pay when the month
begins, at the end of it or long before, who move inside the house or leave it, share the rent, pay the deposit
in instalments, leave a month out and pay it off later, pay two months before a holiday, get a higher rent and
forget about it, name the month or write something that does not fit. In every other house the owner pays in some
of the rents, given to them in cash, and a lot of their own money comes and goes. :func:`run` imports what a few
households have paid and compares what is proposed with what was meant. A suggestion may need a look, and it may be
wrong then. One that calls itself safe may not, and nothing of the owner's own may stand among the payments of a tenant.

    python -m tests.random_tenants FIRST_SEED COUNT

prints every suggestion that is safe and wrong, and how many were right. ``tests/test_random_tenants.py`` runs
a few of them each time.
"""
import collections
import datetime
import random
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from uimmo import banking, contacts, leases, properties, suggest
from uimmo.db import Database
from uimmo.money import fmt
from uimmo.util import MONTH_NAMES, add_months, make_iban, month_end, to_date

FIRST = 'Anna Ben Clara David Emma Felix Greta Hugo Ida Jonas Klara Leon Mara Nils Olga Paul Rosa Simon Tessa Uwe'.split()
LAST = 'Ahrens Bruckner Carstens Dahlke Eggers Fromm Gerdes Haller Iversen Jessen Kallweit Lorenzen Matthies Nissen'.split()
FORMER = 'Altenburg'
DAY = datetime.timedelta(days=1)
LAST_MONTH = '2025-12-01'

#: how many days after the first of the month a rent is for people pay it, and how many of them do
HABITS = {'before it begins': ((-6, -1), 35), 'when it begins': ((0, 7), 35), 'at its end': ((24, 30), 12),
          'long before': ((-17, -11), 8), 'some time': ((0, 20), 10)}


@dataclass
class Payment:
    day: str
    name: str
    account: str
    purpose: str
    meant: list                         # (code, lease ID, month or None, cents)
    kind: str

    @property
    def cents(self) -> int:
        return sum(entry[3] for entry in self.meant)


@dataclass
class Debt:
    lease: int
    month: str
    cents: int


class Household:
    """One or two tenants, the leases they have one after the other, and what they pay until the end of 2025."""

    def __init__(self, rnd, db, flats, people, number, since):
        self.rnd, self.db, self.people, self.payments, self.since = rnd, db, people, [], since
        self.start = datetime.date(2024, rnd.randint(1, 8), rnd.choice([1, 1, 1, 16, rnd.randint(2, 28)]))
        self.rents = [rnd.randrange(40000, 90000, rnd.choice([500, 1000, 37])) for _ in range(2)]
        if rnd.random() < .15:
            self.rents[1] = self.rents[0]
        self.deposits = [rnd.choice([rent * 2, rent * 3, round(rent * 2.5 / 5000) * 5000]) for rent in self.rents]
        self.moved = None
        if rnd.random() < .6:
            self.moved = to_date(add_months(self.start.isoformat(), rnd.randint(3, 10))).replace(day=rnd.choice([1, 16, 20, rnd.randint(2, 28)]))
        self.left = None
        if rnd.random() < .2:
            self.left = (self.moved or self.start) + DAY * rnd.randint(150, 400)
            self.left = to_date(month_end(self.left.isoformat())) if rnd.random() < .6 else self.left
        self.leases = [self._let(flats[0], self.start, self.moved or self.left, self.rents[0], self.deposits[0])]
        if self.moved:
            self.leases.append(self._let(flats[1], self.moved if rnd.random() < .6 else self.moved + DAY, self.left, self.rents[1], self.deposits[1]))
        self.garage_rent = rnd.randrange(4000, 9000, 500) if rnd.random() < .15 else 0
        self.garage = self._let(flats[2], self.start, self.left, self.garage_rent, 0) if self.garage_rent else None
        self.garage_apart = rnd.random() < .5
        self.accounts = [make_iban('DE', f'{number:08d}{place:010d}') for place in range(len(people))]
        self.payer = rnd.randrange(len(people))
        self.former_until = '2024-01-01'                                # so long the second one's account is in a former name
        if len(people) > 1 and rnd.random() < .4:
            self.former_until = (datetime.date(2024, 1, 1) + DAY * rnd.randint(100, 700)).isoformat()
            if rnd.random() < .4:
                db.execute('UPDATE Contacts SET MatchText = ? WHERE ID = ?', (FORMER, people[-1][0]))
        # who paid what before the bank movements begin nobody can know: there, late for this month looks like early for the next
        habits = {name: habit for name, habit in HABITS.items() if name != 'at its end' or self.start >= since}
        self.days, self.other_days = rnd.choices([days for days, _ in habits.values()], [many for _, many in habits.values()], k=2)
        self.raised, self.forgets = self._raise(), rnd.choice([0, 0, 1, 2])
        # so much of the rent comes from an authority, or from the other one of the two
        self.share, self.office = rnd.randrange(20000, 35000, 1000) if rnd.random() < .16 else 0, len(people) == 1 or rnd.random() < .3
        self.standing_order = self._text(f'Miete {MONTH_NAMES[self.start.month - 1]}') if rnd.random() < .05 else ''   # the same words for ever
        self.deposit_word = rnd.random() < .15                          # goes on writing "Miete und Kaution"
        self._live()

    def _let(self, flat, start, end, rent, deposit) -> int:
        lease = leases.save(self.db, None, {'PropertyID': flat, 'StartDate': start.isoformat(), 'EndDate': end and end.isoformat(),
                                            'DepositCents': deposit}, [person[0] for person in self.people])
        advance = 10000 if rent > 20000 else 0
        leases.save_term(self.db, lease, None, {'ValidFrom': start.isoformat(), 'ColdRentCents': rent - advance,
                                                'OperatingAdvanceCents': advance, 'Persons': 1})
        return lease

    def _raise(self):
        """The last lease gets a higher rent after a while: its first month, or None."""
        if self.rnd.random() > .2:
            return None
        month = add_months((self.moved or self.start).isoformat(), self.rnd.randint(6, 9))
        more = self.rnd.randrange(1000, 6000, 250)
        more += 250 * (more == self.garage_rent)                        # else nobody could say which of the two they forgot
        leases.save_term(self.db, self.leases[-1], None, {
            'ValidFrom': month, 'ColdRentCents': self.rents[-1 if self.moved else 0] - 10000 + more, 'OperatingAdvanceCents': 10000, 'Persons': 1})
        return month

    # what they do

    def _due(self, month, chain=True) -> list:
        found = self.leases if chain else [self.garage] if self.garage else []
        sums = [(lease, sum(leases.due_in_month(self.db, leases.get(self.db, lease), month).values())) for lease in found]
        return [(lease, cents) for lease, cents in sums if cents]

    def _day_for(self, month, days=None) -> datetime.date:
        first, (earliest, latest) = to_date(month), days or self.days
        return max(first + DAY * self.rnd.randint(earliest, latest), self.start - DAY * self.rnd.randint(0, 5))

    def _text(self, *parts) -> str:
        rnd, (_, first, last) = self.rnd, self.people[self.payer]
        name = rnd.choice([f'{first} {last}', last, ' und '.join(person[1] for person in self.people) + f' {last}', ''])
        text = rnd.choice([' + ', ' und ', ', ', '/', ' plus ']).join(part for part in parts if part)
        return f'{text} {name}'.strip() if rnd.random() < .8 else f'{name} {text}'.strip()

    def _word(self, month) -> str:
        """How they call a rent. Some name the month, some with the year, some write nothing at all."""
        year, number = month[:4], int(month[5:7])
        return self.rnd.choice(['Miete', 'Miete', 'Miete', 'Monatsmiete', '', f'Miete {MONTH_NAMES[number - 1]}',
                                f'Miete {MONTH_NAMES[number - 1][:3]}. {year}', f'Miete {number:02d}/{year}', f'Miete {number:02d}/{year[2:]}'])

    def _pay(self, day, meant, text, kind, office=False, payer=None) -> None:
        payer = self.payer if payer is None else payer
        _, first, last = self.people[payer]
        day, meant = day.isoformat(), [entry for entry in meant if entry[3]]
        if len(self.people) > 1 and payer == len(self.people) - 1 and day < self.former_until:
            last = FORMER
        name, account = (f'{first} {last}', self.accounts[payer]) if not office else ('Jobcenter Musterland', make_iban('DE', '700000000000000007'))
        if meant and day <= month_end(LAST_MONTH):
            self.payments.append(Payment(day, name, account, text, meant, kind))

    def _live(self) -> None:
        rnd, start = self.rnd, self.start.isoformat()[:8] + '01'
        self.debts, self.instalment = [], 0
        self.way = rnd.choice(['once', 'with the rent', 'with the rent', 'alone'])      # how they pay the deposit
        self.parts, self.usual_part = [], 0
        if self.way == 'once':
            self._pay(self.start - DAY * rnd.randint(0, 10), [('KAUTION', self.leases[0], None, self.deposits[0])], self._text('Kaution'), 'deposit')
        else:
            # the lower or the higher one of the new flat, or as was agreed at first
            whole, count = self.deposits[-1 if self.moved and rnd.random() < .8 else 0], rnd.choice([3, 3, 4, 5, 6])
            self.usual_part = each = round(whole / count / 1000) * 1000
            self.parts = [each] * (count - 1) + [whole - each * (count - 1)]
        self.left_out = rnd.sample(range(2, 14), rnd.choice([0, 0, 1, 1, 2]))
        in_advance = rnd.randrange(3, 12) if rnd.random() < .06 else None                # two rents at once, before a holiday
        month, place = start, 0
        while month <= LAST_MONTH:
            if place == in_advance and not (self.parts or self.debts) and len(self._due(month)) == len(self._due(add_months(month, 1))) == 1:
                both = [('MIETE', lease, each, cents) for each in (month, add_months(month, 1)) for lease, cents in self._due(each)]
                day = self._day_for(month)
                if rnd.random() < .5:
                    self._pay(day, both, self._text(rnd.choice(['Miete', 'zwei Mieten', f'Miete {MONTH_NAMES[int(month[5:7]) - 1]}'])), 'two rents')
                else:
                    words = [self._word(line[2]) for line in both]      # each with a transfer of its own, on one day if one of them is named
                    apart = set(words) <= {'Miete', 'Monatsmiete', ''}
                    for later, (line, word) in enumerate(zip(both, words)):
                        self._pay(day + DAY * later * apart, [line], self._text(word), 'two rents apart')
                month, place = add_months(month, 1), place + 1
            elif self._due(month):
                self._month(month, place)
            month, place = add_months(month, 1), place + 1
        paid = sum(entry[3] for payment in self.payments for entry in payment.meant if entry[0] == 'KAUTION')
        if self.left and paid:
            self._pay(self.left + DAY * rnd.randint(5, 120), [('KAUTION', self.leases[-1], None, -paid)],
                      self._text(rnd.choice(['Kaution', 'Rückzahlung Kaution', 'Kaution zurück'])), 'deposit back')

    def _month(self, month, place) -> None:
        """What they pay for one month, or that they do not."""
        rnd, due = self.rnd, self._due(month)
        if month <= self.since.isoformat():
            self.debts = []                                             # what is left of an older debt nobody can know here
        if place in self.left_out and len(due) == 1:
            self.debts.append(Debt(due[0][0], month, due[0][1]))
            return
        day, word, extra, kind = self._day_for(month), self._word(month), '', 'rent'
        rent = [('MIETE', lease, month, cents) for lease, cents in due]
        if len(due) == 2 and rnd.random() < .7:                         # in the month of a move hardly anybody counts the days
            whole = rnd.choice(self.rents)
            old = min(due[0][1], whole)
            rent, kind = [('MIETE', due[0][0], month, old), ('MIETE', due[1][0], month, whole - old)], 'move'
        elif self.raised and self.raised <= month < add_months(self.raised, self.forgets):
            old = self.rents[-1 if self.moved else 0]
            self.debts.append(Debt(due[0][0], month, due[0][1] - old))
            rent, kind = [('MIETE', due[0][0], month, old)], 'old rent'
        elif rnd.random() < .02 and (self.garage_apart or not self.garage):         # else nobody can say which of the two it lacks
            short = rnd.randrange(5000, 20000, 1000)
            self.debts.append(Debt(due[0][0], month, short))
            rent, kind = [('MIETE', due[0][0], month, due[0][1] - short)] + rent[1:], 'too little'
        for lease, cents in self._due(month, chain=False):
            if self.garage_apart:
                self._pay(day, [('MIETE', lease, month, cents)], self._text(rnd.choice(['Garage', 'Miete Garage', 'Stellplatz'])), 'garage')
            else:
                rent.append(('MIETE', lease, month, cents))
        shared = self.share if self.share < rent[0][3] and len(due) == 1 else 0         # which of two flats it is for nobody could tell
        if shared:
            code, lease, _, cents = rent[0]
            rent[0] = (code, lease, month, cents - shared)
            if self.office:
                self._pay(to_date(month) - DAY * rnd.randint(1, 4), [(code, lease, month, self.share)],
                          f'KdU {month[5:7]}/{month[:4]} {self.people[0][2]}, {self.people[0][1]}', 'office', office=True)
            else:
                self._pay(self._day_for(month, self.other_days), [(code, lease, month, self.share)], self._text(self._word(month)), 'share',
                          payer=1 - self.payer)
        more, extra = self._on_top(place, day, in_full=kind not in ('old rent', 'too little'))
        flat = sum(cents for _, cents in due)
        agreed, paid = flat + sum(cents for _, cents in self._due(month, chain=False) if not self.garage_apart), sum(entry[3] for entry in rent)
        if more and any(paid != lacking and paid + more[1][3] in (lacking, lacking + self.usual_part) for lacking in (agreed, agreed - shared, flat)):
            more, extra = None, ''                                      # nobody could tell that from the rent agreed, or that and the usual part
        kind = f'{kind} + {more[0]}' if more and kind != 'rent' else more[0] if more else kind
        text = self.standing_order if self.standing_order and not more else self._text(word or (extra and 'Miete'), extra)
        self._pay(day, rent + (more[1:] if more else []), text, kind)
        if kind == 'rent' and len(rent) == 1 and rnd.random() < .01:
            code, lease, _, cents = rent[0]
            self._pay(day + DAY * rnd.randint(1, 3), [(code, lease, month, -cents)], f'Rücklastschrift {text}', 'came back')
            self._pay(day + DAY * rnd.randint(4, 9), rent, self._text('Miete'), 'rent again')

    def _on_top(self, place, day, in_full: bool) -> tuple:
        """What comes with a rent: ``([kind, line], what they write)``; or something that they pay apart from it. Who does not
        pay the rent ``in_full`` pays off no old debt with it: that would be the rent, and less of the debt."""
        rnd = self.rnd
        lease = self.leases[-1] if self.moved and day >= self.moved else self.leases[0]
        if self.parts and self.way == 'with the rent' and place:
            cents = self.parts.pop(0)
            return ['deposit', ('KAUTION', lease, None, cents)], rnd.choice([
                'Kaution', 'Rate Kaution', 'Kautionsrate', '', 'Kaution' if self.parts else 'Kaution letzter Teil'])
        if self.parts and self.way == 'alone':
            self._pay(day + DAY * rnd.randint(0, 3), [('KAUTION', lease, None, self.parts.pop(0))],
                      self._text(rnd.choice(['Kaution', 'Kaution Rate', 'Mietkaution'])), 'deposit')
        elif self.debts and in_full and rnd.random() < .7:
            return self._pay_off(day)
        elif rnd.random() < .015:
            cents, year = rnd.randrange(2500, 30000, 1) * rnd.choice([1, 1, -1]), int(day.isoformat()[:4]) - 1
            if cents > 0 and rnd.random() < .5:
                return ['statement', ('BK_ABRECHNUNG', lease, None, cents)], rnd.choice([f'Nebenkosten {year}', 'Nachzahlung Nebenkosten'])
            self._pay(day + DAY * rnd.randint(0, 12), [('BK_ABRECHNUNG', lease, None, cents)], self._text(rnd.choice([
                f'Nebenkostenabrechnung {year}', f'Abrechnung {year}'])), 'statement')
        return None, 'Kaution' if self.deposit_word and place > 6 else ''

    def _pay_off(self, day) -> tuple:
        """An old debt, all of it or a part, with the rent or in a payment of its own."""
        rnd, debt = self.rnd, self.debts[0]
        month, year = MONTH_NAMES[int(debt.month[5:7]) - 1], debt.month[:4]
        if not self.instalment and rnd.random() < .35 or debt.cents < 5000:
            self.debts.pop(0)
            line = ('MIETE', debt.lease, debt.month, debt.cents)
            if rnd.random() < .3:
                return ['debt', line], rnd.choice(['Mietschuld', f'Rest {month}', 'Rückstand', f'Rückstand {month}'])
            self._pay(day + DAY * rnd.randint(0, 3), [line], self._text(rnd.choice([
                f'Miete {month}', f'Miete {month} {year}', f'Mietrückstand {month}', f'Nachzahlung Miete {month}',
                'Mietrückstand', 'Rest Miete'])), 'debt')
            return None, ''
        if len(self.debts) > 1 and not self.instalment and rnd.random() < .3:
            self.debts.append(self.debts.pop(0))                        # not the oldest one first
            debt = self.debts[0]
        self.instalment = self.instalment or rnd.choice([4000, 6000, 7500, 10000, 15000])
        cents = min(self.instalment, debt.cents)
        debt.cents -= cents
        if not debt.cents:
            self.debts.pop(0)
        # "Kaution" from habit, unless just as much of it is open: then everybody would take it for that
        paid = sum(entry[3] for payment in self.payments for entry in payment.meant if entry[0] == 'KAUTION')
        from_habit = self.deposit_word and cents not in [agreed - paid for agreed in self.deposits]
        return ['debt', ('MIETE', debt.lease, debt.month, cents)], rnd.choice([
            'Mietschuld', f'{cents // 100}€ Mietschulden', 'Mietrückstand', 'Rückstand', 'Mietnachzahlung', '', 'Rest Miete',
            'Kaution' if from_habit else 'Mietschuld'])


class Owner:
    """Whose house it is: what a few tenants gave them in cash they pay in, and beside that their own money comes and goes.
    That they are the owner is entered or not; then they say themselves what is theirs."""

    COMES, GOES = ('Einlage', 'Einlage Heizung'), ('Entnahme', 'Entnahme Mieten')
    COMES_IF_KNOWN, GOES_IF_KNOWN = ('Zuschuss Dach', 'fuer die neue Pumpe', 'Puffer', ''), ('Mieten', 'Urlaub', '')

    def __init__(self, rnd, db, households, bank_account, since):
        tenants = [person[1:] for household in households for person in household.people]
        self.rnd, self.payments = rnd, []
        # not seldom a relative of a tenant, or somebody of the same first name
        first, last = rnd.choice([name for name in [(rnd.choice(FIRST), rnd.choice(LAST)), (rnd.choice(FIRST), rnd.choice(tenants)[1]),
                                                    (rnd.choice(tenants)[0], rnd.choice(LAST))] if name not in tenants] or [('Vera', 'Zander')])
        self.name, self.account = f'{first} {last}', make_iban('DE', f'{rnd.randrange(20000000, 90000000)}0000000042')
        known = rnd.choice(['contact', 'account', 'holder', 'no'])
        if known in ('contact', 'account'):
            contacts.save(db, None, {'ContactType': 'Person', 'FirstName': first, 'LastName': last, 'IsOwner': 1},
                          [self.account] if known == 'account' else None)
        elif known == 'holder':
            db.update('BankAccounts', bank_account, {'Holder': self.name})
        for household in rnd.sample(households, rnd.randint(1, len(households))):
            self._hand_in(household)
        comes, goes = (self.COMES, self.GOES) if known == 'no' else (self.COMES + self.COMES_IF_KNOWN, self.GOES + self.GOES_IF_KNOWN)
        for _ in range(rnd.randint(2, 12)):
            day, incoming = since + DAY * rnd.randrange((to_date(month_end(LAST_MONTH)) - since).days), rnd.random() < .6
            cents = rnd.choice([rnd.choice(rnd.choice(households).rents), rnd.randrange(10000, 300000, 5000)])
            self._add(day, rnd.choice(comes if incoming else goes), [('PRIVAT', None, None, cents if incoming else -cents)], 'own')

    def _add(self, day, purpose: str, meant: list, kind: str) -> None:
        self.payments.append(Payment(day.isoformat(), self.name, self.account, purpose, meant, kind))

    def _hand_in(self, household) -> None:
        """Some of the rents of a household come from the owner now, a few days later and in their words. They always name
        the tenant, and mostly the month. A debit that came back was none of these."""
        rnd = self.rnd
        often, back = rnd.choice([.05, .2, .9]), [payment.meant[0][1:3] for payment in household.payments if payment.kind == 'came back']
        for payment in [payment for payment in household.payments
                        if payment.kind == 'rent' and payment.meant[0][1:3] not in back and rnd.random() < often]:
            household.payments.remove(payment)
            self._add(to_date(payment.day) + DAY * rnd.randint(0, 6), self._words(household, 'Miete', payment.meant[0][2]), payment.meant, 'cash')
        if rnd.random() < .3:
            lease, day = household.leases[0], household.start + DAY * rnd.randint(200, 500)
            day = min(day, (household.left or day) + DAY * 90)          # a year later it is for nobody who has lived there
            self._add(day, self._words(household, f'Nebenkosten {day.year - 1}'), [('BK_ABRECHNUNG', lease, None, rnd.randrange(2500, 30000))], 'cash')

    def _words(self, household, what: str, month: str = '') -> str:
        rnd, (_, first, last) = self.rnd, self.rnd.choice(household.people)
        if month:
            name = MONTH_NAMES[int(month[5:7]) - 1]
            what += rnd.choice([f' {name}', f' {name} {month[:4]}', f' {month[5:7]}/{month[:4]}', ''])
        return rnd.choice(['{0} {1} bar', '{1} {0}', '{1} {0} bar erhalten', '{0}, {1}']).format(what, rnd.choice([f'{first} {last}', f'{last}, {first}']))


class Stock:
    """A database with one to three households, their payments imported, and what each of them means."""

    def __init__(self, folder: Path, seed: int):
        rnd = random.Random(seed)
        self.seed, self.folder, self.db = seed, folder, Database(folder / 'immo.db')
        self.db.user_name = 'test'
        self.db.execute('PRAGMA synchronous = OFF')
        db = self.db
        house = properties.save(db, None, {'OwnershipType': 'Condominium', 'ObjectType': 'Building', 'Abbreviation': 'Hof', 'LandArea': 500.0,
                                           'LivingArea': 600.0, 'ShareTotal': 1000, 'IsActive': 1})
        flats = [properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Garage' if number % 3 == 2 else 'Apartment', 'ParentID': house,
                                            'Abbreviation': f'Hof-W{number}', 'LivingArea': 60.0, 'Share': 100, 'IsActive': 1})
                 for number in range(9)]
        account = banking.save_account(db, None, {'Name': 'Konto', 'AccountType': 'Rent', 'IBAN': make_iban('DE', '999999990000000001')})
        since = datetime.date(2024, 10, 1) if rnd.random() < .25 else datetime.date(2023, 12, 1)       # the first day of the bank movements
        names, firsts, self.households = rnd.sample(LAST, 3), rnd.sample(FIRST, 6), []
        if rnd.random() < .25:
            names[1] = names[0]                                         # two households of one name
        for number in range(rnd.choice([1, 2, 3])):
            people = [(contacts.save(db, None, {'ContactType': 'Person', 'FirstName': first, 'LastName': names[number]}, None), first, names[number])
                      for first in firsts[number * 2:number * 2 + rnd.choice([1, 2])]]
            self.households.append(Household(rnd, db, flats[number * 3:number * 3 + 3], people, 10000000 + seed * 10 + number, since))
        lot = random.Random(f'owner {seed}')                            # of their own, so that the lives of the tenants stay as they were
        self.owner = Owner(lot, db, self.households, account, since) if lot.random() < .5 else None
        fee = Payment(since.isoformat(), 'Testbank', '', 'Kontoführung', [('NICHT_UMLEGBAR', None, None, -500)], 'fee')        # so the period shows
        paying = self.households + [self.owner] * bool(self.owner)
        payments = [fee] + sorted((payment for each in paying for payment in each.payments if payment.day >= since.isoformat()),
                                  key=lambda payment: payment.day)
        banking.import_rows(db, account, [{
            'BookingDate': payment.day, 'ValueDate': payment.day, 'AmountCents': payment.cents, 'CounterpartyName': payment.name,
            'CounterpartyIBAN': payment.account, 'Purpose': payment.purpose, 'EndToEndID': '', 'MandateRef': '', 'CreditorID': '',
            'BankRef': f'{place}'} for place, payment in enumerate(payments)])
        self.rows = [dict(row) for row in db.q('SELECT * FROM BankTransactions WHERE AmountCents <> ? OR CounterpartyName <> ? '
                                               'ORDER BY BookingDate, ID', (fee.cents, fee.name))]
        self.truth = {row['ID']: payments[int(row['BankRef'])] for row in self.rows}
        self.codes = {row['ID']: row['Code'] for row in db.q('SELECT ID, Code FROM CostTypes')}
        # a deposit counts for all leases that follow each other, whichever it is booked to
        self.same = {lease: household.leases[0] for household in self.households for lease in household.leases}

    def total(self, lines) -> dict:
        out = collections.Counter()
        for code, lease, month, cents in lines:
            out[code, self.same.get(lease, lease) if code != 'MIETE' else lease, month if code == 'MIETE' else None] += cents
        return {key: cents for key, cents in out.items() if cents}

    def proposed(self, best) -> dict:
        return self.total((self.codes[line['CostTypeID']], line['LeaseID'], line['PeriodFrom'] and line['PeriodFrom'][:8] + '01', line['AmountCents'])
                          for line in best.lines)

    def book_as_meant(self, tx) -> None:
        cost = {code: ident for ident, code in self.codes.items()}
        banking.book(self.db, tx['ID'], [{'AmountCents': cents, 'CostTypeID': cost[code], 'LeaseID': lease, 'PeriodFrom': month,
                                          'PeriodTo': month and month_end(month)} for code, lease, month, cents in self.truth[tx['ID']].meant])


class Undo(Exception):
    """Takes back what was booked to look at it."""


class Result:
    """What came out: ``count`` by stage, and ``wrong``, one text for each suggestion that is safe and wrong."""

    def __init__(self):
        self.count, self.wrong = collections.Counter(), []

    def compare(self, stock, stage, tx, best) -> None:
        payment = stock.truth[tx['ID']]
        proposed, meant = stock.proposed(best), stock.total(payment.meant)
        self.count[stage, 'safe' if best.safe else 'look', 'right' if proposed == meant else 'wrong'] += 1
        self.count['kind', stage, payment.kind, 'safe' if best.safe else 'look', 'right' if proposed == meant else 'wrong'] += 1
        if best.safe and proposed != meant:
            self.wrong.append(f'seed {stock.seed}, {stage}: {payment.day} {fmt(payment.cents)} '
                              f'{payment.name!r} {payment.purpose!r} ({payment.kind})\n'
                              f'    proposed {proposed}\n    meant    {meant}\n    {best.score}: {best.reasons}')


def run(seed: int, result: Result = None) -> Result:
    """The payments of one made-up stock: all of them before anything is booked, then what the button for the safe ones books,
    then one after the other, each booked as it was meant."""
    result, folder = result or Result(), Path(tempfile.mkdtemp(prefix='uimmo-tenants-'))
    try:
        stock = Stock(folder, seed)
        db, ctx, shown = stock.db, suggest.Context(stock.db), {}
        for household in stock.households:
            for tx, best in suggest.plan(db, household.leases[0], ctx)[0]:
                if tx['ID'] not in shown:
                    shown[tx['ID']] = best
                    result.compare(stock, 'plan', tx, best)
        for tx in stock.rows:                                           # a tenant's payment or not: with an owner only the purpose tells
            if stock.truth[tx['ID']].kind in ('own', 'cash') and (tx['ID'] in shown) != (stock.truth[tx['ID']].kind == 'cash'):
                result.wrong.append(f'seed {seed}: {stock.truth[tx["ID"]]} is {"" if tx["ID"] in shown else "not "}among the payments of the tenants')
        ctx = suggest.Context(db)
        for tx in stock.rows[::-1]:                                     # the list of the movements, the newest first
            best = next(iter(suggest.suggest(db, tx, ctx)), None)
            planned = shown.get(tx['ID'])
            if best and planned and (best.safe, stock.proposed(best)) != (planned.safe, stock.proposed(planned)):
                result.count['list', 'differs from', 'plan'] += 1
            if best:
                result.compare(stock, 'list', tx, best)
        try:
            with db.tx():
                suggest.book_safe(db, [tx['ID'] for tx in stock.rows])
                for tx in stock.rows:
                    lines = [dict(row) for row in db.q('SELECT * FROM Bookings WHERE TransactionID = ?', (tx['ID'],))]
                    if lines:
                        result.compare(stock, 'all safe', tx, suggest.Suggestion(99, 'lease', '', ['gebucht'], lines))
                raise Undo
        except Undo:
            pass
        ctx = suggest.Context(db)
        for tx in stock.rows:
            best = next(iter(suggest.suggest(db, tx, ctx)), None)
            if best:
                result.compare(stock, 'one by one', tx, best)
            else:
                result.count['one by one', 'nothing', stock.truth[tx['ID']].kind] += 1
            stock.book_as_meant(tx)
            ctx.booked.add(tx['ID'])
            ctx = suggest.Context(db, ctx)
        db.close()
        return result
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def main() -> int:
    first, many = int(sys.argv[1]), int(sys.argv[2])
    result = Result()
    for seed in range(first, first + many):
        run(seed, result)
    sys.stdout.reconfigure(encoding='utf-8')
    for text in result.wrong:
        print('WRONG', text)
    for key, value in sorted(result.count.items(), key=str):
        print('COUNT', key, value)
    return 1 if result.wrong else 0


if __name__ == '__main__':
    sys.exit(main())
