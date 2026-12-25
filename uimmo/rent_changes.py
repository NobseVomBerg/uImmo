# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""A rent that has changed since the lease was signed, and nobody has entered it yet.

What a tenant pays is seldom for long what the contract says: the yearly statement raises the advance, a letter the
rent. Here that is one more row of ``LeaseTerms`` with a first day of its own. Two things tell of one that is missing:

* a paper put to the lease that names the new advance or the new rent (:mod:`uimmo.receipts.adjustment`);
* the payments: month after month the same sum, and it is more than agreed.

:func:`proposals` puts both together, each proposal a whole rent that only has to be confirmed. What a paper leaves
open - whether "Miete" is the cold rent or all of it, whether "die Vorauszahlung" is one of the two or both - follows
from what fits: the rent before, what it was before by the words of the paper, the sum it names, and what is paid since.

A proposal is sure where a paper names the day and the amount and nothing speaks against it; of a scan only where the
payments say the same. What only the payments tell never is: more may come for another reason. Nothing is stored before
the user says so (:func:`take`), and what they do not want is not proposed again (:func:`refuse`).
"""
import re
from dataclasses import dataclass, field, replace

from . import leases, receipts, suggest
from .errors import NotFound, ValidationError
from .leases import total_of
from .money import fmt
from .receipts.adjustment import PARTS, Adjustment
from .util import STOP_WORDS, add_months, fmt_date, fold, month_end, month_start, to_date

MIN_MONTHS = 3                  # the same sum in so many months is no accident
MAX_ODD = 2                     # months with another sum between them that do not end such a time
LEAST = 200                     # cents: who pays less than that too much has rounded up
MUCH = 20000                    # cents: more than half as much again, and half of this on top, is no raise
INSTALMENT = 5000               # cents: nobody pays off a deposit by less than that a month
CLEAR = 3                       # one meaning is clear when the next best needs a change so many times as large
SAME_DAY = 31                   # days a rent typed in by hand may lie beside the one a paper names
NEAR = 2                        # months after the day of a paper in which other payments are about the same change
MAX_OFFERED = 3                 # leases a statement may belong to
LATEST = 12                     # months after a paper in which payments can still be about what it says: every year there is a new one

COLD, OPERATING, HEATING, OTHER = 'ColdRentCents', 'OperatingAdvanceCents', 'HeatingAdvanceCents', 'OtherCents'
ADVANCES, WHOLE = (OPERATING, HEATING), (COLD, OPERATING, HEATING, OTHER)
NAMES = {COLD: 'Kaltmiete', OPERATING: 'Betriebskosten-Vorauszahlung', HEATING: 'Heizkosten-Vorauszahlung', OTHER: 'Sonstiges'}
#: a letter can change any part of the rent, a statement only the advances
STATEMENTS = frozenset({'operating_statement', 'heating'})
PAPERS = STATEMENTS | {'letter', 'other', ''}
#: a tenancy agreement is not read for a new rent, unless it is one that changes another
_AMENDS = re.compile(r'\bnachtrag|aenderungsvereinbarung|mieterhoehung|mietanpassung|anpassung (?:der|ihrer) (?:miete|vorauszahlung)')
_COLUMNS = {'cold': {COLD}, 'other': {OTHER}, 'heating': {HEATING}, 'operating': {OPERATING}, 'advance': set(ADVANCES)}
_ADVANCE_WORDS = ('heating', 'operating', 'advance')
_IN_ORDER = ('cold', 'other', *_ADVANCE_WORDS, 'rent', 'pay')
_CHANGED = ('Seit die Seite gezeigt wurde, hat sich etwas geändert. Eingetragen ist noch nichts: '
            'Bitte die Miethöhen noch einmal ansehen.')


@dataclass
class Proposal:
    """A rent of a lease as it would be entered. ``values`` and ``before`` have the amounts and the persons of a row of
    ``LeaseTerms``."""
    lease_id: int
    day: str                    # its first day, None where nothing tells it
    values: dict
    before: dict                # the rent it follows, stored or proposed itself
    keys: tuple                 # what it comes from: 'd' and the ID of the document, or 'p' with month and sum of the payments
    document: dict = None
    term_id: int = None         # the row that is put right, where the lease has one for that day
    quotes: dict = field(default_factory=dict)      # 'ValidFrom', 'Total' or a column -> the words of the paper
    reasons: list = field(default_factory=list)
    doubts: list = field(default_factory=list)

    @property
    def total(self) -> int:
        return total_of(self.values)

    @property
    def complete(self) -> bool:
        """Is there something to enter? Without a day, or where the words of a paper fit nowhere, it only fills the form."""
        return bool(self.day) and self.values != self.before

    @property
    def sure(self) -> bool:
        return bool(self.document and self.complete and not self.doubts)

    @property
    def mark(self) -> str:
        """Another one as soon as anything of it changes: what is entered is what was shown."""
        return '|'.join(map(str, (self.lease_id, '+'.join(self.keys), self.day, self.term_id or '',
                                  *(self.values[name] for name in (*WHOLE, 'Persons')))))


def _short(month: str) -> str:
    return to_date(month).strftime('%m/%Y')


# ── what is paid month after month ───────────────────────────────────────────

@dataclass
class _Time:
    """Months in which the same sum came, one after the other but for a few."""
    cents: int
    months: list
    goes_on: bool               # the last month anything is known for is one of them


def _whole_month(lease, month: str) -> bool:
    return lease['StartDate'] <= month and month_end(month) <= (lease['EndDate'] or '9999-12-31')


def _times(lease, paid: dict) -> list:
    """The times in which month after month the same sum was paid, in their order. A month without a payment or with
    another sum - two rents at once, the rest of a statement - does not end one. Months in which the tenants moved are left
    out, for they are charged by days."""
    months = sorted(month for month, cents in paid.items() if cents > 0 and _whole_month(lease, month))
    found = []
    for cents in {paid[month] for month in months}:
        run = []
        for place in [place for place, month in enumerate(months) if paid[month] == cents] + [None]:
            if run and (place is None or place - run[-1] > MAX_ODD + 1):
                if len(run) >= MIN_MONTHS:
                    found.append(_Time(cents, [months[each] for each in run], run[-1] == len(months) - 1))
                run = []
            run.append(place)
    out = []
    for time in sorted(found, key=lambda each: (-len(each.months), each.months[0])):       # of two that run into each other the longer one
        if all(time.months[-1] < other.months[0] or other.months[-1] < time.months[0] for other in out):
            out.append(time)
    return sorted(out, key=lambda each: each.months[0])


def _told(time: _Time, first: str) -> str:
    if time.goes_on:
        return f'Seit {_short(first)} werden jeden Monat {fmt(time.cents)} gezahlt'
    return f'Von {_short(first)} bis {_short(time.months[-1])} wurden jeden Monat {fmt(time.cents)} gezahlt'


# ── what a paper means for this lease ────────────────────────────────────────

@dataclass
class _Reading:
    """One way to understand a paper."""
    base: dict                  # the rent before as this way takes it: a lease with one sum may hold an advance in it
    values: dict                # the rent that follows
    meant: dict = field(default_factory=dict)       # a word of the paper -> the columns it was taken for
    guesses: list = field(default_factory=list)     # what of it is worked out and not said
    against: list = field(default_factory=list)
    before: list = field(default_factory=list)      # what the paper says it was, and the lease says something else
    unfit: list = field(default_factory=list)       # words of the paper that have no place in it
    open: list = field(default_factory=list)        # what stays to be looked at even if the sum is right
    fits: int = 0
    was_right: bool = False     # the whole rent before is the one the paper starts from

    @property
    def score(self) -> int:
        return 3 * len(self.unfit) + len(self.before) + len(self.against) - self.fits

    @property
    def said(self) -> set:
        """The columns the paper names, alone or as the sum of the advances."""
        return {column for columns in self.meant.values() if len(columns) < len(WHOLE) for column in columns}


def _in_one_sum(rent: dict) -> bool:
    return not rent[OPERATING] and not rent[HEATING]


def _were(got: Adjustment) -> dict:
    """What the parts of the rent were by the words of the paper."""
    out = {kind: got.new[kind] - cents for kind, cents in got.more.items() if kind in got.new}
    if got.total is not None and 'total' in got.more:
        out['total'] = got.total - got.more['total']
    return {**out, **got.old}


def _starts(before: dict, got: Adjustment, paid) -> list:
    """Where the readings begin: with the rent before as the lease has it, and where that is one sum also with the two parts
    it may consist of - by what the paper says about the time before, or by what is paid since."""
    out, were = [_Reading(before, before)], _were(got)
    if not _in_one_sum(before) or not {'cold', *_ADVANCE_WORDS} & set(got.new):
        return out                                              # nor is there a reason to take it apart for a new sum
    parts = {OPERATING: were.get('operating', were.get('advance', 0)), HEATING: were.get('heating', 0)}
    if not any(parts.values()) and 'cold' in were:
        parts[OPERATING] = before[COLD] - were['cold']
    by_paper = any(parts.values())
    if not by_paper and paid and got.total is None:
        advances = sum(got.new.get(kind, 0) for kind in _ADVANCE_WORDS)
        if advances and 'cold' not in got.new:
            parts[OPERATING] = before[COLD] + before[OTHER] + advances - paid
        elif 'cold' in got.new and not advances:
            parts[OPERATING] = paid - got.new['cold'] - before[OTHER]
    held = sum(parts.values())
    if held and min(parts.values()) >= 0 and held < before[COLD]:
        base = {**before, **parts, COLD: before[COLD] - held}
        guess = [f'Im Mietvertrag steht bisher keine Vorauszahlung. Angenommen ist, dass die alte ({fmt(held)}) in der Kaltmiete steckt.']
        out.append(_Reading(base, base, guesses=guess) if by_paper else _Reading(base, base, open=guess))
    return out


def _meanings(kind: str, base: dict, got: Adjustment, by: bool = False) -> list:
    """The columns a word may stand for, the likeliest first. ``by``: it says how much more it is."""
    if by and _in_one_sum(base) and kind in _ADVANCE_WORDS:
        return [WHOLE]                                          # the one sum rises by as much
    if kind == 'operating':
        return [(OPERATING,), ADVANCES] if base[HEATING] and 'heating' not in {**got.new, **got.more} else [(OPERATING,)]
    if kind == 'advance':
        return [ADVANCES, (OPERATING,), (HEATING,)] if base[OPERATING] and base[HEATING] else [ADVANCES]
    return {'cold': [(COLD,)], 'other': [(OTHER,)], 'heating': [(HEATING,)], 'total': [WHOLE], 'rent': [(COLD,), WHOLE],
            'pay': [WHOLE, ADVANCES]}[kind]


def _takes(base: dict, columns: tuple, statement: bool, said: set) -> list:
    """Of which columns one may have changed when only their sum is said. ``said``: those the paper names themselves."""
    if len(columns) == 1:
        return [column for column in columns if column not in said]
    advances = [column for column in ADVANCES if base[column] and column not in said]
    if columns == ADVANCES:
        return advances or [column for column in ADVANCES if column not in said][:1]
    cold = [COLD] if COLD not in said else []
    if _in_one_sum(base):
        return cold
    return advances or cold if statement else cold + advances


def _with_word(one: _Reading, kind: str, cents: int, by: bool, got: Adjustment, statement: bool) -> list:
    """The ways a reading goes on with one more word of the paper."""
    out, said = [], one.said
    for columns in _meanings(kind, one.base, got, by):
        rest = cents + (sum(one.base[column] for column in columns) if by else 0) - sum(one.values[column] for column in columns)
        for column in _takes(one.base, columns, statement, said) if rest else [None]:
            if column and one.values[column] + rest < 0:
                continue
            values = {**one.values, column: one.values[column] + rest} if column else one.values
            now = replace(one, values=values, meant={**one.meant, kind: columns})
            if column and said and len(columns) == len(WHOLE):
                note = [f'{NAMES[column]}: errechnet aus der Gesamtmiete, die das Dokument nennt.']
                # with a second part the paper does not name, even the right sum does not tell which of them has changed
                alone = not any(one.values[other] for other in WHOLE if other != column and other not in said)
                now = replace(now, guesses=one.guesses + note) if alone else replace(now, open=one.open + note)
            out.append(now)
    if not out or kind in ('rent', 'pay', 'total') and one.values != one.base:          # the sum may hold what is no part of this lease
        name = PARTS.get(kind, 'Gesamtmiete')
        out.append(replace(one, unfit=[*one.unfit, f'{name} laut Dokument {fmt(cents)}: Das passt nicht zu den übrigen Beträgen.']))
    return out


def _readings(before: dict, got: Adjustment, statement: bool, paid) -> list:
    """Every way to understand what a paper says about the rent, from the rent before."""
    words = [(kind, got.new[kind], False) for kind in _IN_ORDER if kind in got.new]
    words += [(kind, cents, True) for kind, cents in got.more.items() if kind not in got.new and not (kind == 'total' and got.total is not None)]
    if got.total is not None:
        words.append(('total', got.total, False))
    out = _starts(before, got, paid)
    for word in words:
        out = [following for one in out for following in _with_word(one, *word, got, statement)]
    return out


def _weigh(one: _Reading, got: Adjustment, paid) -> _Reading:
    """The reading with what speaks for it and against it. ``paid``: the sum that comes since that day, None if nobody knows."""
    fits, was_right, against, before, guesses, said = 0, False, list(one.against), [], list(one.guesses), one.said
    for kind, cents in _were(got).items():
        ways = [one.meant[kind]] if kind in one.meant else _meanings(kind, one.base, got)
        here = [sum(one.base[column] for column in columns) for columns in ways]
        if cents in here:
            fits, was_right = fits + 1, was_right or len(ways[here.index(cents)]) == len(WHOLE)
        else:
            before.append(f"{PARTS.get(kind, 'Gesamtmiete')} laut Dokument bisher {fmt(cents)}, hier {fmt(here[0])}. Fehlt davor eine Anpassung?")
    if all(len(columns) < len(WHOLE) for columns in one.meant.values()):
        new = [column for column in (OPERATING, HEATING, OTHER) if one.values[column] and not one.base[column]]
        if _in_one_sum(one.base) and set(new) & set(ADVANCES) and COLD not in said:
            guesses.append('Im Mietvertrag steht bisher keine Vorauszahlung. Steckt sie in der Kaltmiete, ist diese noch zu kürzen.')
        elif _in_one_sum(one.base) and COLD in said and not said & set(ADVANCES):
            guesses.append('Im Mietvertrag steht die Miete in einer Summe, das Dokument nennt nur die Kaltmiete. Fehlt hier die Vorauszahlung?')
        else:
            guesses += [f'{NAMES[column]}: steht bisher nicht im Mietvertrag.' for column in new if column == OTHER or not set(ADVANCES) <= said]
    if paid == total_of(one.values):
        fits += 2
    elif paid:
        against.append(f"Gezahlt werden seitdem {'weiterhin' if paid == total_of(one.base) else 'aber'} {fmt(paid)} im Monat.")
    return replace(one, fits=fits, was_right=was_right, against=against, before=before, guesses=guesses)


def _understood(before: dict, got: Adjustment, statement: bool, paid) -> _Reading:
    """The reading that fits best. Where another one fits as well and is no far cry from it, the paper does not say what it
    means."""
    def change(one: _Reading) -> int:
        return abs(total_of(one.values) - total_of(before))

    best, *others = sorted((_weigh(one, got, paid) for one in _readings(before, got, statement, paid)),
                           key=lambda one: (one.score, len(one.guesses) + len(one.open), change(one)))
    others = [one for one in others if one.score == best.score and one.values != best.values]
    if any(total_of(one.values) == total_of(best.values) for one in others):
        return replace(best, open=[*best.open, 'Das Dokument nennt nur eine Summe. Bitte prüfen, welcher Teil der Miete sich ändert.'])
    if any(change(one) < CLEAR * max(change(best), 500) for one in others):
        return replace(best, open=[*best.open, 'Welcher Teil der Miete gemeint ist, sagt das Dokument nicht eindeutig.'])
    return best


# ── the rents of one lease ───────────────────────────────────────────────────

@dataclass
class _Paper:
    doc: dict
    got: Adjustment
    written: str = None         # the day of the paper or the end of the time it settles, None if nobody knows it
    statement: bool = True
    shared: bool = False        # it belongs to other leases as well
    names_tenant: bool = True
    scanned: bool = False       # its text was recognised in a picture

    @property
    def key(self) -> str:
        return f"d{self.doc['ID']}"

    @property
    def place(self) -> str:
        """Where it stands in the order of time."""
        return self.got.start or self.written or ''


class _Rents:
    """The rents of a lease in their order: those it has, and those that are proposed on the way."""

    def __init__(self, lease, levels: list, ledger, refused=frozenset()):
        self.lease, self.levels, self.refused, self.found = lease, levels, refused, []
        self.paid = ledger.paid(lease['ID'])
        self.times = _times(lease, self.paid)
        self.owes_deposit, self.missing = ledger.open_deposit(lease['ID']) > 0, ledger.missing
        # the first month anything is known for: before it the same may have been paid for years
        months = [month for each in ledger.chain(lease['ID']) for month, cents in ledger.paid(each).items() if cents]
        self.first_known = None if ledger.from_the_start(lease['ID']) else min(months, default=None)

    def _until(self, day: str, stored: bool = False) -> list:
        """``[(first day, rent, the proposal it is or None)]`` in order, those that begin before a day. Before the first one
        begins, the first one counts. ``stored``: without the proposals."""
        rents = {row['ValidFrom']: (row['ValidFrom'], row, None) for row in self.levels}
        if not stored:
            rents.update({each.day: (each.day, each.values, each) for each in self.found if each.day})
        return [rents[each] for each in sorted(rents) if each < day] or [rents[min(rents)]]

    def before(self, day: str, stored: bool = False) -> dict:
        """The rent in force the day before one."""
        _, row, _ = self._until(day, stored)[-1]
        return {name: row[name] for name in (*WHOLE, 'Persons')}

    def _agreed(self, month: str, stored: bool = False) -> int:
        return total_of(self.before(month[:8] + '02', stored))

    # from a paper

    def add_paper(self, paper: _Paper, days: list) -> None:
        """``days``: from when on the papers of this lease say something new."""
        day, doubts = paper.got.start, []
        if day is None:
            day, doubts = self._day_from_payments(paper)
        elif day <= self.lease['StartDate'] or self.lease['EndDate'] and day > self.lease['EndDate']:
            return
        change, (_, _, told) = None, self._until(day or '9999-12-31')[-1]
        if day and told and not told.document:          # who pays a new rent some months early has the paper for it later
            self.found.remove(told)
            change = self._from_paper(paper, day, days, doubts)
            if change and change.total == told.total:
                change.doubts.append(f'Gezahlt wird der Betrag schon seit {_short(told.day)}.')
                change.keys += told.keys
            else:
                self.found.append(told)
                change = None
        change = change or self._from_paper(paper, day, days, doubts)
        if change:
            self._put_beside(change)

    def _put_beside(self, change: Proposal) -> None:
        """Two papers may speak of the same day: the statement and the letter that came with it, or a corrected one."""
        twin = next((each for each in self.found if change.day and each.day == change.day), None)
        if twin and twin.total == change.total:
            kept, other = (change, twin) if change.sure and not twin.sure else (twin, change)
            kept.keys += other.keys
            self.found[self.found.index(twin)] = kept
            return
        if twin:
            for each in (twin, change):
                each.doubts.append('Zwei Dokumente nennen für diesen Tag verschiedene Beträge.')
        self.found.append(change)

    def _since(self, day: str, days: list) -> tuple:
        """``(time, its first month since a day)``: what came month after month from then on, until the next rent; ``(None, None)``
        where that is not known. What came only later tells nothing: there may have been another change in between."""
        until = min((each for each in [row['ValidFrom'] for row in self.levels] + days if each > day), default='9999')
        found = []
        for time in self.times:
            months = [month for month in time.months if day <= month_end(month) and month < until]
            if months:
                found.append((time, months))
        if len(found) > 1 and len(found[0][1]) <= NEAR:
            del found[0]                                        # the standing order was changed a little late
        if not found or len(found[0][1]) < MIN_MONTHS - 1:
            return None, None
        time, (first, *_) = found[0]
        sooner = any(cents and day <= month_end(month) and month < first for month, cents in self.paid.items())
        return (time, first) if first <= add_months(month_start(day), NEAR + 1 if sooner else LATEST) else (None, None)

    def _was_paid(self, day: str, cents: int) -> bool:
        """Did just this sum come month after month until a day, or shortly before it?"""
        return bool(day) and any(time.cents == cents and any(add_months(month_start(day), -NEAR - 1) <= month < day for month in time.months)
                                 for time in self.times)

    def _from_paper(self, paper: _Paper, day: str, days: list, doubts: list):
        """What a paper proposes, None where it changes nothing or is entered already."""
        got, before = paper.got, self.before(day or '9999-12-31')
        time, first = self._since(day, days) if day else (None, None)
        # where the bank movements begin only later, they can say that a reading is right, but not which one it is
        begins = not first or first <= add_months(month_start(day), NEAR + 1)
        best = _understood(before, got, paper.statement, time.cents if time and begins else None)
        if not begins and time.cents != total_of(best.values):
            time = None
        unused = any(kind not in best.meant for kind in [*got.new, *(['total'] if got.total is not None else [])])
        if best.values == before and not unused:
            return None
        total, there = total_of(best.values), None
        for row in self.levels if day else ():
            if row['ValidFrom'] == day or total_of(row) == total and abs((to_date(row['ValidFrom']) - to_date(day)).days) <= SAME_DAY:
                there = row
        if there and total_of(there) == total and not unused:
            return None
        change = Proposal(self.lease['ID'], day, best.values, before, (paper.key,), paper.doc, there['ID'] if there else None,
                          self._quotes(best, got), doubts=list(doubts))
        paid = time is not None and time.cents == total
        if paid:                            # then the sum is right, whatever the words of the paper leave open
            change.reasons += [_told(time, first) + '.', *best.before]
            change.keys += tuple(_payment_key(time, month) for month in self._more_in(time)[:1])
        else:
            change.doubts += best.before + best.against + best.guesses + self._odd(paper, best, total_of(before))
        change.doubts += best.unfit + best.open + self._rests_on(best, day, paid or got.total == total)
        by_the_sum = [column for column in WHOLE if best.values[column] != best.base[column] and column not in best.said]
        if by_the_sum and not best.open and any(best.values[column] for column in WHOLE if column not in {*by_the_sum, *best.said}) \
                and not best.was_right and not self._was_paid(day, total_of(before)):
            change.doubts.append(f'Das Dokument nennt nur eine Summe. Angenommen ist: {NAMES[by_the_sum[0]]}.')
        if got.start and not got.start_sure and not (paid and first == month_start(day)):
            change.doubts.append('Das Jahr zu diesem Tag steht nicht im Dokument.')
        change.doubts += [note for note in got.notes if not note.startswith('Der Tag steht')]
        if there:
            change.doubts.append(f'Eingetragen sind für diesen Tag bisher {fmt(total_of(there))}.')
        # a digit that was recognised as another one shows only where the payments tell the day and the sum as well
        if paper.scanned and not (paid and month_start(day) <= time.months[0] <= add_months(month_start(day), NEAR)):
            change.doubts.append('Das Dokument ist ein Scan. Bitte Datum und Betrag vergleichen.')
        return change

    def _rests_on(self, best: _Reading, day: str, sum_is_right: bool) -> list:
        """What the paper does not name comes from the rent before. That may be a proposal which is not sure itself; then only a
        single part can still be told by the sum, and the sum of two advances does not tell how they are split."""
        first, _, base = self._until(day or '9999-12-31')[-1]
        unsaid = [column for column in WHOLE if best.values[column] and column not in best.said]
        split = best.values[HEATING] and ADVANCES in best.meant.values()
        if not base or base.sure or not split and len(unsaid) <= sum_is_right:
            return []
        return [f'Was das Dokument nicht nennt, ist aus der Miete ab {fmt_date(first)} übernommen, die selbst noch zu prüfen ist.']

    def _odd(self, paper: _Paper, best: _Reading, was: int) -> list:
        """What is worth a look as long as no payment says that the sum is right."""
        out = [] if paper.names_tenant else ['Im Dokument steht kein Name dieser Mieter.']
        if paper.shared:
            out.append('Das Dokument gehört zu mehreren Mietverträgen.')
        advances, were = (sum(rent[column] for column in ADVANCES) for rent in (best.values, best.base))
        total = total_of(best.values)
        if were and advances > 3 * were + 5000 or 2 * total > 3 * was + MUCH:
            out.append('Das ist viel mehr als bisher.')
        elif 3 * total < 2 * was:
            out.append('Das ist viel weniger als bisher.')
        first = self.levels[0]['ValidFrom']
        if paper.got.start and paper.got.start < first:
            out.append(f'Die erste Miethöhe im Mietvertrag gilt erst ab {fmt_date(first)}. Was das Dokument nicht nennt, ist von dort übernommen.')
        return out

    def _day_from_payments(self, paper: _Paper) -> tuple:
        """Where a paper does not say from when on: since when the sum it comes to is paid."""
        for time in self.times if paper.written else ():
            first = time.months[0]
            if add_months(paper.written, -1) <= first <= add_months(paper.written, LATEST) and time.cents != self._agreed(first):
                if total_of(_understood(self.before(first), paper.got, paper.statement, time.cents).values) == time.cents:
                    return first, ['Ab wann, sagt das Dokument nicht. Seit diesem Monat kommt der Betrag.']
        return None, ['Ab wann, sagt das Dokument nicht. Bitte selbst eintragen.']

    @staticmethod
    def _quotes(best: _Reading, got: Adjustment) -> dict:
        out = {'ValidFrom': got.quotes['start']} if 'start' in got.quotes else {}
        for kind, columns in best.meant.items():
            changed = next((column for column in columns if best.values[column] != best.base[column]), columns[0])
            if kind in got.quotes:
                out.setdefault('Total' if len(columns) == len(WHOLE) else changed, got.quotes[kind])
        return out

    # from a rent that is entered

    def carry_on(self, row: dict, got: Adjustment = None) -> None:
        """Papers come in any order. A rent entered from a later one has what that did not name from the rent before, and that
        was an older one than it is now. Told by a part that goes back to what it was, beside one that does not. ``got``: what
        the paper of the row says; the parts it names are right, and all of them where it names their sum."""
        *older, (first, before, base) = self._until(row['ValidFrom'])
        if base and not base.sure or got and total_of(row) in (got.total, got.new.get('pay'), got.new.get('rent')) \
                or _in_one_sum(row) != _in_one_sum(before):
            return
        named = set().union(*(_COLUMNS.get(kind, ()) for kind in got.new)) if got else set()
        away, back = {column for column in WHOLE if row[column] != before[column]}, []
        for part in [(COLD,), (OTHER,), *([(OPERATING,), (HEATING,)] if named & set(ADVANCES) else [ADVANCES])]:
            if away & set(part) and not named & set(part) and (len(part) > 1 or before[part[0]] and row[part[0]]) \
                    and any(all(rent[column] == row[column] for column in part) for _, rent, _ in older):
                back += [column for column in part if column in away]
        if not back or away <= set(back):
            return
        values = {**{name: row[name] for name in (*WHOLE, 'Persons')}, **{column: before[column] for column in back}}
        time, month = self._since(row['ValidFrom'], [])
        key = f"t{row['ID']}:{total_of(values)}"
        if key in self.refused or time and time.cents == total_of(row):
            return
        change = Proposal(self.lease['ID'], row['ValidFrom'], values, self.before(row['ValidFrom']), (key,), term_id=row['ID'], reasons=[
            f'{NAMES[column]}: Ab {fmt_date(first)} sind es {fmt(before[column])}, hier steht noch der Betrag davor ({fmt(row[column])}).'
            for column in back])
        change.reasons += [_told(time, month) + '.'] if time and time.cents == change.total else []
        change.doubts.append(f'Eingetragen sind für diesen Tag bisher {fmt(total_of(row))}.')
        self.found.append(change)

    # from the payments

    def add_steps(self, until: str = '9999') -> None:
        """A rent for each time in which more came than was agreed. ``until``: as far as it shows before that day."""
        for number, time in enumerate(self.times):
            for _ in range(len(self.levels) + len(self.found) + 1):
                months = [month for month in self._more_in(time) if month < until and abs(time.cents - self._agreed(month)) >= LEAST]
                if len(months) < MIN_MONTHS or not self._is_new_rent(number, time, months[0]):
                    break
                self.found.append(self._paid_since(time, months[0]))

    def _more_in(self, time: _Time) -> list:
        """The months of a time in which more came than what is entered."""
        return [month for month in time.months if time.cents - self._agreed(month, True) >= LEAST]

    def _is_new_rent(self, number: int, time: _Time, first: str) -> bool:
        if _payment_key(time, first) in self.refused:
            return False
        agreed = self._agreed(first, True)
        if any(later.cents == agreed for later in self.times[number + 1:]):
            return False                                        # they went back to it: a debt paid off, no new rent
        if 2 * time.cents > 3 * agreed + MUCH:
            return False                                        # that is two rents, or somebody else's
        if self._may_be_deposit(first) and self.first_known is None and time.cents - agreed >= INSTALMENT:
            return False
        for each in self.found:
            # a paper has its say about these months, and what is paid instead stands beside it
            if each.document and each.day and (month_start(each.day) <= first <= add_months(month_start(each.day), NEAR)
                                               or each.day > first and each.total == time.cents):
                return False
        return True

    def _may_be_deposit(self, first: str) -> bool:
        """Who has moved in lately and owes the deposit may pay it off beside the rent."""
        return self.owes_deposit and first < add_months(self.lease['StartDate'], 12)

    def _paid_since(self, time: _Time, first: str) -> Proposal:
        before, stored = self.before(first[:8] + '02'), self.before(first[:8] + '02', True)
        column = COLD if _in_one_sum(before) else OPERATING if before[OPERATING] else HEATING
        if before[column] + time.cents < total_of(before):
            before = stored
        values = {**before, column: before[column] + time.cents - total_of(before)}
        change = Proposal(self.lease['ID'], first, values, before, (_payment_key(time, first),),
                          reasons=[f'{_told(time, first)}, {fmt(time.cents - total_of(stored))} mehr als eingetragen.'])
        start, there = self.levels[0], next((row for row in self.levels if row['ValidFrom'] == first), None)
        earlier = any(cents > 0 and month < first and _whole_month(self.lease, month) for month, cents in self.paid.items())
        if self.first_known is None and not earlier and self.before(start['ValidFrom']) == before:
            there = start                                       # it was never less
        if there:
            change.day, change.term_id = there['ValidFrom'], there['ID']
            change.doubts.append(f'Eingetragen sind für diesen Tag {fmt(total_of(there))}. Stimmt der Betrag dort?')
        else:
            assumed = '' if _in_one_sum(before) else f' Angenommen ist, dass sich die {NAMES[column]} geändert hat.'
            change.doubts.append('Ein Dokument dazu fehlt.' + assumed)
        if self.first_known == first:
            change.doubts.append('Die Kontobewegungen beginnen erst dann: Der Betrag kann schon länger gelten.')
        unpaid = [month for _, month, cents in self.missing(self.lease['ID'], first) if 2 * cents >= total_of(stored)]
        if unpaid and time.cents - total_of(stored) >= INSTALMENT // 2:
            change.doubts.append(f'Die Miete {_short(unpaid[-1])} ist offen: Es können auch Raten dafür sein.')
        if self._may_be_deposit(first):
            change.doubts.append('Die Kaution ist noch nicht ganz gezahlt: Es können auch Raten davon sein.')
        return change


def _payment_key(time: _Time, first: str) -> str:
    return f'p{first[:7]}:{time.cents}'


# ── which papers ─────────────────────────────────────────────────────────────

#: SQL: a document ``d`` is no statement the app made itself; the rents in those are the ones it has
_NOT_OUR_OWN = "NOT EXISTS (SELECT 1 FROM DocumentLinks s WHERE s.DocumentID = d.ID AND s.EntityType = 'Settlement')"


def _types(doc) -> set:
    return set((doc['DocumentTypes'] or '').split(','))


def is_statement(doc) -> bool:
    return bool(_types(doc) & STATEMENTS)


def _may_name_a_rent(doc, text: str) -> bool:
    """By what kind of paper it is. The first rent of a lease is from its contract, so that is none of them."""
    return bool(_types(doc) & PAPERS) or 'lease' in _types(doc) and bool(_AMENDS.search(fold((text or '')[:1000])))


def is_our_letter(db, document_id) -> bool:
    """Whether a document is a statement the app wrote itself."""
    return db.one("SELECT 1 FROM DocumentLinks WHERE DocumentID = ? AND EntityType = 'Settlement'", (document_id,)) is not None


def is_read(db, doc) -> bool:
    """Whether a document is a paper that may name a new rent."""
    row = db.one(f'SELECT x.Text FROM Documents d LEFT JOIN DocumentTexts x ON x.DocumentID = d.ID WHERE d.ID = ? AND {_NOT_OUR_OWN}', (doc['ID'],))
    return row is not None and _may_name_a_rent(doc, row['Text'])


def _names(db, lease_id) -> set:
    """The words that tell the tenants of a lease in a paper."""
    return {word for tenant in leases.tenants(db, lease_id) for word in re.findall(r'\w{3,}', f"{tenant['LastName']} {tenant['Company']}".lower())
            if word not in STOP_WORDS}


def _found_in(names: set, text: str) -> int:
    """How many of the names a text has as words of their own."""
    low = text.lower()
    return sum(1 for name in names if name in low and re.search(rf'(?<!\w){re.escape(name)}(?!\w)', low))


def _papers(db, lease_id) -> list:
    """The papers of a lease that name a new rent and are not entered yet, in the order of time."""
    out, names = [], _names(db, lease_id)
    for doc in db.q("SELECT d.*, x.Text, (SELECT COUNT(*) FROM DocumentLinks o WHERE o.DocumentID = d.ID AND o.EntityType = 'Lease') AS Leases "
                    "FROM Documents d JOIN DocumentLinks l ON l.DocumentID = d.ID AND l.EntityType = 'Lease' AND l.EntityID = ? "
                    f'JOIN DocumentTexts x ON x.DocumentID = d.ID WHERE {_NOT_OUR_OWN} '
                    'AND NOT EXISTS (SELECT 1 FROM LeaseTerms t WHERE t.DocumentID = d.ID AND t.LeaseID = ?)', (lease_id, lease_id)):
        got = receipts.adjustment_of(db, doc) if _may_name_a_rent(doc, doc['Text']) else None
        if got and got.says_how_much:
            row = {name: doc[name] for name in doc.keys() if name not in ('Text', 'Leases')}
            out.append(_Paper(row, got, receipts.day_of(doc)[0] or doc['PeriodTo'], is_statement(doc), doc['Leases'] > 1,
                              not names or _found_in(names, doc['Text']) > 0, receipts.is_scan(doc)))
    return sorted(out, key=lambda paper: (paper.place, paper.doc['ID']))


def likely_leases(db, doc) -> list:
    """The leases a statement may belong to that nobody has put to one: whose tenants it names, in the time it settles."""
    row, found = db.one('SELECT Text FROM DocumentTexts WHERE DocumentID = ?', (doc['ID'],)), []
    for lease in leases.list_all(db, period=(doc['PeriodFrom'], doc['PeriodTo']) if doc['PeriodFrom'] and doc['PeriodTo'] else None) if row else ():
        count = 0 if lease['IsOwnUse'] else _found_in(_names(db, lease['ID']), row['Text'])
        if count:
            found.append((count, lease))
    best = max((count for count, _ in found), default=0)
    return [lease for count, lease in found if count == best][:MAX_OFFERED]


def loose_papers(db, lease_id) -> list:
    """The statements that name the tenants of a lease and a new rent, and are not put to any."""
    names = _names(db, lease_id)
    rows = db.q(f"SELECT d.*, x.Text FROM Documents d JOIN DocumentTexts x ON x.DocumentID = d.ID WHERE {_NOT_OUR_OWN} "
                "AND NOT EXISTS (SELECT 1 FROM DocumentLinks l WHERE l.DocumentID = d.ID AND l.EntityType = 'Lease') "
                "AND ((',' || d.DocumentTypes || ',') LIKE '%,operating_statement,%' OR (',' || d.DocumentTypes || ',') LIKE '%,heating,%') "
                'ORDER BY d.DocumentDate, d.ID')
    return [dict(doc) for doc in rows if _found_in(names, doc['Text']) and receipts.adjustment_of(db, doc).says_how_much
            and lease_id in {lease['ID'] for lease in likely_leases(db, doc)}]


# ── asking and answering ─────────────────────────────────────────────────────


def _refused(db, lease_id) -> set:
    return set(db.setting(f'{leases.NO_CHANGE}{lease_id}').split())


def _worked_out(lease, levels: list, ledger, papers: list, refused, entered: dict) -> list:
    """``entered``: ID of a rent of the lease -> what the paper it is from says, if there is one."""
    rents, days = _Rents(lease, levels, ledger, refused), [paper.got.start for paper in papers if paper.got.start]
    for _, _, _, entry in sorted([(row['ValidFrom'], 0, row['ID'], row) for row in levels]
                                 + [(paper.place, 1, paper.doc['ID'], paper) for paper in papers], key=lambda each: each[:3]):
        if isinstance(entry, _Paper):
            rents.add_steps(entry.place)
            rents.add_paper(entry, days)
        else:
            rents.add_steps(entry['ValidFrom'])
            rents.carry_on(entry, entered.get(entry['ID']))
    rents.add_steps()
    return sorted(rents.found, key=lambda each: each.day or '9999')


def _says(db, rent: dict):
    """What the paper of a rent of the lease says. A letter of our own names the whole of it."""
    return Adjustment(total=total_of(rent)) if is_our_letter(db, rent['DocumentID']) else \
        receipts.adjustment_of(db, db.get('Documents', rent['DocumentID']))


def proposals(db, lease_id, ledger, with_refused: bool = False) -> list:
    """The rents of a lease that are to be entered, by their day. ``ledger``: the accounts as :func:`uimmo.suggest.plan` leaves
    them, so payments count that nobody has booked yet. ``with_refused``: those as well the user has said no to."""
    lease, levels = leases.get(db, lease_id), leases.terms(db, lease_id)
    if lease['IsOwnUse'] or not levels:
        return []
    refused = set() if with_refused else _refused(db, lease_id)
    entered = {row['ID']: _says(db, row) for row in levels if row['DocumentID']}
    return _worked_out(lease, levels, ledger, [paper for paper in _papers(db, lease_id) if paper.key not in refused], refused, entered)


def of_tenants(db, lease_id, ledger) -> list:
    """The same for every lease the tenants of one have."""
    return [each for one in sorted(ledger.related(lease_id)) for each in proposals(db, one, ledger)]


def _shown(db, lease_id, marks: list) -> list:
    """The proposals with these marks, as long as they are still the same."""
    if db.get('Leases', lease_id) is None:
        raise NotFound('lease')
    found = {each.mark: each for each in of_tenants(db, lease_id, suggest.plan(db, lease_id)[1])}
    if not all(mark in found for mark in marks):
        raise ValidationError(_CHANGED)
    return [found[mark] for mark in dict.fromkeys(marks)]


def take(db, lease_id, marks: list) -> list:
    """Enter proposals as they were shown, all of them or none, and return them. ``lease_id``: the lease whose tenants they
    were shown for."""
    if not marks:
        raise ValidationError('Bitte mindestens eine Miethöhe ankreuzen.')
    with db.tx():
        chosen = _shown(db, lease_id, marks)
        if not all(each.complete for each in chosen):
            raise ValidationError('Bei einer Miethöhe fehlt der Tag oder der Betrag. Bitte mit ✏️ eintragen.')
        if len({(each.lease_id, each.day) for each in chosen}) < len(chosen):
            raise ValidationError('Für einen Tag lässt sich nur eine Miethöhe eintragen. Bitte nur eine davon ankreuzen.')
        for each in chosen:                                     # a rent that is only put right keeps the paper it has
            leases.save_term(db, each.lease_id, each.term_id, {
                'ValidFrom': each.day, **each.values, **({'DocumentID': each.document['ID']} if each.document else {})})
    return chosen


def refuse(db, lease_id, mark: str) -> None:
    """The rent has not changed by this: do not ask again."""
    with db.tx():
        (one,) = _shown(db, lease_id, [mark])
        db.set_setting(f'{leases.NO_CHANGE}{one.lease_id}', ' '.join(sorted(_refused(db, one.lease_id) | set(one.keys))))
        db.log('update', 'Leases', one.lease_id, 'Miethöhe: keine Anpassung')


def has_refused(db, lease_id) -> bool:
    return bool(_refused(db, lease_id))


def ask_again(db, lease_id) -> None:
    """Propose everything again the user has said no to."""
    leases.get(db, lease_id)
    db.execute('DELETE FROM Settings WHERE Key = ?', (f'{leases.NO_CHANGE}{lease_id}',))
