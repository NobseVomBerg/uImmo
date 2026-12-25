# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Made-up leases over some years: the rent changes again and again, and nobody has entered it.

``python -m tests.random_rents <first seed> <count> [scan]`` works out ``count`` of them and prints what
:mod:`uimmo.rent_changes` proposed wrongly; with ``scan`` the papers have the slips of a scan. Each lease has the papers of
some of its years (:class:`tests.random_papers.Paper`) and what was paid from some month on: a tenant changes the standing
order a little late, forgets a month, pays once another sum. What is known beforehand is when the rent became what.
"""
import collections
import multiprocessing
import os
import random
import sys

from tests.random_papers import SLIPS, Paper, misread
from uimmo import rent_changes
from uimmo.util import add_months

COLD, OPERATING, HEATING, OTHER = rent_changes.WHOLE


class Accounts:
    """What of a ledger counts here: the months that are paid."""

    def __init__(self, paid: dict, from_the_start: bool):
        self._paid, self._from_the_start = paid, from_the_start

    def paid(self, _) -> dict:
        return self._paid

    def chain(self, lease_id) -> list:
        return [lease_id]

    def from_the_start(self, _) -> bool:
        return self._from_the_start

    def open_deposit(self, _) -> int:
        return 0

    def missing(self, _, __) -> list:
        return []


def split(rent: dict, shape: str) -> tuple:
    """The rent the way a lease has it: 'three' columns, the advances in one ('two') or all of it ('one')."""
    cold, op, heat = rent['cold'], rent['op'], rent['heat']
    return {'three': (cold, op, heat, 0), 'two': (cold, op + heat, 0, 0), 'one': (cold + op + heat, 0, 0, 0)}[shape]


class Years:
    """One lease: ``changes`` has ``(day, rent)`` for each time it became another one, ``papers`` those that are there."""

    def __init__(self, seed: int, all_papers: bool = False, scanned: bool = False):
        rnd = random.Random(seed)
        self.shape = rnd.choice(['two', 'two', 'two', 'three', 'one'])
        first, last = rnd.randint(2016, 2020), rnd.randint(2021, 2024)
        rent = {'op': rnd.randrange(6000, 15000, 500), 'heat': rnd.randrange(5000, 12000, 500), 'cold': rnd.randrange(30000, 90000, 500)}
        self.lease = {'ID': 1, 'StartDate': f'{first}-{rnd.randint(1, 12):02d}-01', 'EndDate': None, 'IsOwnUse': 0}
        self.levels = [{'ID': 1, 'ValidFrom': self.lease['StartDate'], **dict(zip(rent_changes.WHOLE, split(rent, self.shape), strict=True)),
                        'Persons': 2, 'DocumentID': None}]
        self.changes, self.papers, known = [], [], 1 if all_papers else rnd.random()
        for year in range(first + 1, last + 1):
            paper = Paper(rnd.randrange(10 ** 9), year, rent)
            if paper.after != rent:
                self.changes.append((paper.start, paper.after))
            rent = paper.after
            if rnd.random() < known:
                self.papers.append(paper)
                if scanned:                                     # with some of the slips, and not with a word that it is a scan
                    paper.text = misread(paper.text, rnd, rnd.sample(range(len(SLIPS)), rnd.randint(1, 4)))
        self.paid = self._payments(rnd, f'{last + 2}-06-01')

    def _payments(self, rnd, end: str) -> dict:
        """What came by month. The bank movements begin with the lease, somewhere later or not at all."""
        begin = rnd.choice([self.lease['StartDate'], f'{rnd.randint(2020, 2025)}-{rnd.randint(1, 12):02d}-01', f'{rnd.randint(2020, 2025)}-01-01', end])
        self.from_the_start = begin <= self.lease['StartDate']
        first = sum(self.levels[0][column] for column in rent_changes.WHOLE)
        steps = [('', first)] + [(add_months(day, rnd.choice([0, 0, 0, 0, 1, 2])), sum(rent.values())) for day, rent in self.changes]
        out, month = {}, max(begin, self.lease['StartDate'])
        while month < end:
            if rnd.random() > .02:
                more = rnd.randrange(500, 30000) if rnd.random() < .02 else 0
                out[month] = max((step for step in steps if step[0] <= month), key=lambda step: step[0])[1] + more
            month = add_months(month, 1)
        return out

    def proposals(self, there=None, levels: list = None) -> list:
        """``there``: the numbers of the papers put to the lease so far, else all. ``levels``: the rents entered by now."""
        papers, levels = [], levels or self.levels
        read = {number: paper.read() for number, paper in enumerate(self.papers, 1) if there is None or number in there}
        for number, got in read.items():
            if got.says_how_much and all(row['DocumentID'] != number for row in levels):
                paper = self.papers[number - 1]
                papers.append(rent_changes._Paper({'ID': number}, got, paper.written, bool(paper.period)))
        entered = {row['ID']: read[row['DocumentID']] for row in levels if row['DocumentID']}
        papers.sort(key=lambda paper: paper.place)
        return rent_changes._worked_out(self.lease, levels, Accounts(self.paid, self.from_the_start), papers, frozenset(), entered)

    def one_by_one(self, seed: int) -> list:
        """The papers come in any order, and what is sure is entered at once. What needs a look is put right before, and what puts a
        rent right that is entered already is taken. Returns the days with a rent that is wrong in the end."""
        levels, there = [dict(row) for row in self.levels], set()
        truth = {day: rent for day, rent in self.changes}
        for number in random.Random(seed).sample(range(1, len(self.papers) + 1), len(self.papers)):
            there.add(number)
            for _ in range(20):
                chosen = [each for each in self.proposals(there, levels) if each.day and (
                    each.sure or each.keys[0].startswith('t') or each.document and each.day in truth)]
                if not chosen:
                    break
                for each in chosen:
                    values = each.values if each.sure or not each.document or self._is(each.values, truth[each.day]) else \
                        dict(zip(rent_changes.WHOLE, split(truth[each.day], 'three' if self.shape == 'three' else 'two'), strict=True))
                    row = {'ValidFrom': each.day, 'Persons': 2, **values, 'DocumentID': each.document['ID'] if each.document else None}
                    if each.term_id:
                        next(level for level in levels if level['ID'] == each.term_id).update(row if each.document else each.values)
                    elif all(level['ValidFrom'] != each.day for level in levels):
                        levels.append({'ID': len(levels) + 1, **row})
                levels.sort(key=lambda row: row['ValidFrom'])
            else:
                return ['no end']
        entered = {row['ValidFrom']: row for row in levels}
        return [day for day, rent in truth.items() if day in entered and not self._is(entered[day], rent)]

    def _is(self, values: dict, rent: dict) -> bool:
        amounts = tuple(values[column] for column in rent_changes.WHOLE)
        return amounts in {split(rent, shape) for shape in ('three', 'two', self.shape)}

    def judge(self) -> list:
        """A verdict for each proposal, and one for each change nobody was told of though its paper is there."""
        out, found = [], self.proposals()
        before = self.levels[0]
        for each in found:
            near = any(sum(rent.values()) == each.total and day <= (each.day or day) for day, rent in self.changes)
            if each.document:
                fair = self._fair(each, self.papers[each.document['ID'] - 1], before)
                before = each.values if each.sure else before
                out.append('WRONG: a sure one' if each.sure and not fair else
                           f"paper: {'sure, ' if each.sure else ''}{'right' if fair else 'the sum is right' if near else 'off'}")
            else:
                out.append(f"payments: {'the sum is right' if near else 'off'}")
        told = {each.day for each in found} | {each.total for each in found}
        out += ['missing' for paper in self.papers if paper.after != paper.before and paper.start not in told and sum(paper.after.values()) not in told]
        return out

    def _fair(self, each, paper, was: dict) -> bool:
        """Whether a proposal has the day and the amounts of its paper. What that does not name is what it is, or what is known
        of the time before (``was``): nobody has told of a change of it."""
        cold, op, heat, _ = (each.values[column] for column in rent_changes.WHOLE)
        now = paper.after
        if each.day != paper.start or paper.total not in (None, each.total):
            return False
        if each.total == sum(now.values()):
            return not op and not heat or cold == now['cold'] and (op, heat) in ((now['op'], now['heat']), (now['op'] + now['heat'], 0))
        if 'cold' in paper.new:
            return cold == now['cold'] and (op, heat) == (was[OPERATING], was[HEATING])
        return op + heat == now['op'] + now['heat'] and cold == was[COLD] and bool(was[OPERATING] or was[HEATING])


def _verdicts(job: tuple) -> tuple:
    seed, scanned = job
    return seed, Years(seed, scanned=scanned).judge()


def main(first: int, count: int, scanned: bool) -> int:
    verdicts = collections.Counter()
    with multiprocessing.Pool(min(8, os.cpu_count() or 1)) as pool:
        results = pool.map(_verdicts, [(seed, scanned) for seed in range(first, first + count)], chunksize=25)
    for seed, said in results:
        lease = Years(seed, scanned=scanned)
        verdicts.update(said)
        if 'WRONG: a sure one' in said or 'missing' in said and not scanned:
            print(f'--- {seed} {said} {lease.shape} {lease.levels[0]}')
            for day, rent in lease.changes:
                print('   ', day, rent, sum(rent.values()))
            for each in lease.proposals():
                print('    >', each.sure, each.day, each.total, each.values, each.keys, each.reasons, each.doubts)
    for verdict, number in sorted(verdicts.items()):
        print(f'{number:7} {verdict}')
    return sum(number for verdict, number in verdicts.items() if 'WRONG' in verdict)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(1 if main(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:] == ['scan']) else 0)
