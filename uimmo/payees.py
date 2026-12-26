# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Telling apart what one payee is paid for.

A manager takes the house money of every flat from one account, a town the land tax of every house. The
purposes are the same but for a number, sometimes only the mandate or the amount differs. Which property a
payment is for is found in what was booked before: nothing is learned here and nothing stored, so a booking
that is corrected corrects this too.

All payments of a payee, booked or not, fall into **series**: the same words and the same numbers, without days,
months and what changes every time, such as the number of an invoice. A property is recognised by

1. **a mark**: a number in the purpose, or the mandate, that its payments have and those for no other;
2. **its series**, if one comes regularly and was only ever booked for it;
3. **the amount**, where one series holds several properties. A raise makes amounts change places, so it only
   counts in a month in which the payee took exactly the known amounts, one for each property.

Being sure needs more than fitting. A series with more payments than months holds something the user has not said yet.
That is how the second flat is noticed while only the first is known (:meth:`Payee.stranger`): it must not be booked to it.
"""
import functools
import re
from collections import Counter

from .util import add_months, clean_iban, fold, month_start, squeeze

RECURS = 3                      # payments with a number that make it more than the number of an invoice
_MOST = 0.8                     # of the payments for a property have its mark: one special levy without it does not matter
_FLAT = frozenset({'we', 'whg', 'wohnung', 'wohneinheit', 'einheit', 'top', 'app', 'apartment', 'apt', 'wohnungsnr', 'whgnr'})
_NEAR = 3                       # months before and after a payment that show how many come at a time
_EARLY, _LATE = 7, 24           # a payment on such a day may be the one of the month before or after
_MAX_ROWS = 600                 # of one payee, the latest: ten years for five flats
_CHUNK = re.compile(r'\w+(?:[-/.]\w+)*')
_YEAR = r'(?:19|20)\d{2}'
_MONTHS = ('jan', 'feb', 'maer', 'mrz', 'mar', 'apr', 'mai', 'jun', 'jul', 'aug', 'sep', 'okt', 'nov', 'dez')
_DATE = re.compile(rf'(?:{_YEAR}(?:[-/.]{_YEAR}|[-/.]\d{{2}})?|{_YEAR}[-/.]?\d{{2}}[-/.]?\d{{2}}|\d{{1,2}}[-/.]\d{{1,2}}(?:[-/.](?:{_YEAR}|\d{{2}}))?'
                   rf'|(?:0?[1-9]|1[0-2])[-/.](?:{_YEAR}|[1-4]\d)|q[1-4](?:[-/.]?{_YEAR})?)\Z', re.I)


def _is_month(word: str) -> bool:
    return word.startswith(_MONTHS) and re.fullmatch(
        r'(?:jan(?:uar|ner)?|feb(?:ruar|er)?|maerz|mrz|mar|apr(?:il)?|mai|juni?|juli?|aug(?:ust)?|sept?(?:ember)?|okt(?:ober)?|nov(?:ember)?|dez(?:ember)?)'
        r'\d{0,4}', word) is not None


@functools.lru_cache(maxsize=8192)
def _chunks(text: str) -> tuple:
    """The words and numbers of a purpose, those of days, months and years left out: they change with every payment."""
    out, found = [], _CHUNK.findall(text)
    for index in range(len(found) - 1, 0, -1):                  # "Janu ar": banks break a purpose anywhere
        if not _is_month(fold(found[index])) and not _is_month(fold(found[index - 1])) and _is_month(fold(found[index - 1] + found[index])):
            found[index - 1:index + 1] = [found[index - 1] + found[index]]
    for index, chunk in enumerate(found):
        flat = fold(chunk)
        behind = found[index + 1] if index + 1 < len(found) else ''
        if not flat or _DATE.match(chunk) or _is_month(flat) \
                or re.fullmatch(r'0?[1-9]|1[0-2]', chunk) and re.fullmatch(_YEAR, behind):          # "01 2025"
            continue
        out.append(flat)
    return tuple(out)


@functools.lru_cache(maxsize=4096)
def _whole(value: str):
    """Pattern for a number in folded text. Banks break a purpose anywhere, so a blank may stand inside it, but it is whole."""
    return re.compile(r'(?<![a-z0-9])' + ' ?'.join(map(re.escape, value)) + r'(?![a-z0-9])')


def carries(text: str, words: str) -> str:
    """Does a purpose carry the words somebody wrote into a rule? ``'whole'``, ``'part'`` if a number goes on where they
    end - "Obj. 1" in "Obj. 10" -, or ``''``."""
    folded, wanted = fold(text), fold(words)
    if sum(sign.isdigit() for sign in wanted) >= 4 and _whole(wanted.replace(' ', '')).search(folded):
        return 'whole'
    if wanted not in folded:
        return ''
    ends = ('(?<![0-9])' if wanted[:1].isdigit() else '') + re.escape(wanted) + ('(?![0-9])' if wanted[-1:].isdigit() else '')
    return 'whole' if re.search(ends, folded) else 'part'


def _marks(chunks: tuple) -> dict:
    """The numbers in a purpose that can name something, and what kind of number each is: by the word before it, or by its
    digits if there is none. A short one only means something with that word: "Whg 2"."""
    marks = {}
    for index, chunk in enumerate(chunks):
        flat, before = chunk.replace(' ', ''), chunks[index - 1].replace(' ', '') if index else ''
        if not any(sign.isdigit() for sign in flat):
            continue
        label = re.match('[a-z]*', flat)[0] or (before if before.isalpha() else '')
        label = 'flat' if label in _FLAT else label or re.sub('[0-9]', '0', flat)
        if len(flat) >= 4 or not flat.isdigit():
            marks[flat] = label
        elif before:
            marks[before + flat] = label
    return marks


def _one_word_apart(some: tuple, others: tuple) -> bool:
    """Do two purposes say the same but for one word: "Hausgeld Garage" and "Hausgeld Wohnung"?"""
    return len(set(some)) > 1 and len(set(some) - set(others)) == len(set(others) - set(some)) == 1


class Paid:
    """One payment, taken apart. ``target`` is ``(cost type, property)`` of its booking, None while it is open."""

    def __init__(self, row, target=None):
        self.id, self.amount, self.month, self.target = row['ID'], row['AmountCents'], month_start(row['BookingDate']), target
        self.day = int(row['BookingDate'][8:10])
        self.text, self.flat = fold(row['Purpose']), squeeze(row['Purpose'])
        chunks = _chunks(row['Purpose'])
        self.words = tuple(chunk for chunk in chunks if not any(sign.isdigit() for sign in chunk))
        self.mandate = fold(row['MandateRef']).replace(' ', '')
        self.kinds = {('number', mark): label for mark, label in _marks(chunks).items()}       # which numbers stand in the same place
        if self.mandate:
            self.kinds['mandate', self.mandate] = 'mandate'
        self.marks = set(self.kinds)

    def has(self, mark: tuple) -> bool:
        """Does it carry a mark?"""
        kind, value = mark
        return mark in self.marks or kind == 'number' and value in self.flat and _whole(value).search(self.text) is not None


class Payee:
    """What one account was paid, or one name without an account."""

    def __init__(self, db, tx):
        iban = clean_iban(tx['CounterpartyIBAN'])
        where, value = ('t.CounterpartyIBAN = ?', iban) if iban else ("t.CounterpartyIBAN = '' AND t.CounterpartyName = ?", tx['CounterpartyName'])
        self.rows = []
        for row in db.q(
                'SELECT t.*, COUNT(b.ID) AS Lines, MIN(b.CostTypeID) AS CostTypeID, MIN(b.PropertyID) AS PropertyID, MIN(b.LeaseID) AS LeaseID '
                f"FROM BankTransactions t LEFT JOIN Bookings b ON b.TransactionID = t.ID WHERE {where} AND t.Status <> 'ignored' "
                'GROUP BY t.ID ORDER BY t.BookingDate DESC, t.ID DESC LIMIT ?', (value, _MAX_ROWS)):
            whole = row['Lines'] == 1 and row['PropertyID'] is not None and row['LeaseID'] is None
            self.rows.append(Paid(row, (row['CostTypeID'], row['PropertyID']) if whole else None))
        self.count = Counter(mark for paid in self.rows for mark in paid.marks)
        self.recurring = sorted(mark for mark, count in self.count.items() if count >= RECURS)
        self._own, self._series = {}, None

    # ── series ──────────────────────────────────────────────────────────────

    def key(self, paid: Paid) -> tuple:
        """What makes a payment one of a series: which way the money goes, the words, and the marks that come again."""
        return paid.amount > 0, ''.join(paid.words), tuple(mark for mark in self.recurring if paid.has(mark))

    @property
    def series(self) -> dict:
        if self._series is None:
            self._series = {}
            for paid in self.rows:
                self._series.setdefault(self.key(paid), []).append(paid)
        return self._series

    @staticmethod
    def _is_regular(rows: list) -> bool:
        """Does a series come several times a year? What comes once in a while says nothing about whom it is for."""
        months = sorted({paid.month for paid in rows})
        return any(add_months(first, _NEAR * 2) >= third for first, third in zip(months, months[2:]))

    @staticmethod
    def _is_crowded(rows: list, month: str, places: int = 1) -> bool:
        """Is there a month around this one with more payments than ``places``? One that came some days early or late does not
        count: it stands at the other end of the month than the one of that month, and the month it was for has none though
        there is one every month. (With a payment each quarter the month beside is always empty.)"""
        by_month = {}
        for paid in rows:
            by_month.setdefault(paid.month, []).append(paid.day)
        begin, end = min(by_month, default=month), max(by_month, default=month)
        for near in range(-_NEAR, _NEAR + 1):
            this = add_months(month, near)
            days = by_month.get(this, ())
            before, after = add_months(this, -1), add_months(this, 1)
            early = any(day >= _LATE for day in days) and any(day < _LATE for day in days) \
                and after not in by_month and before in by_month and (after > end or add_months(this, 2) in by_month)
            late = any(day <= _EARLY for day in days) and any(day > _EARLY for day in days) \
                and before not in by_month and before > begin and add_months(this, -2) in by_month
            if len(days) - early - late > places:
                return True
        return False

    def _pays_twice(self, rows: list, property_id) -> bool:
        """Is it usual that this property is paid for twice a month in this way - a flat and its garage in one?"""
        months = Counter(paid.month for paid in rows if paid.target and paid.target[1] == property_id)
        twice = sum(count > 1 for count in months.values())
        return twice > 1 and twice * 2 >= len(months)

    def _is_alone(self, rows: list, tx: Paid, property_id) -> bool:
        """Do these payments hold one property only, around ``tx`` and around one of those booked for it? The flat that was
        bought last year and booked first says nothing about the years before."""
        if self._pays_twice(rows, property_id):
            return True
        booked = [paid for paid in rows if paid.target and paid.target[1] == property_id and paid.id != tx.id]
        return not self._is_crowded(rows, tx.month) and (
            not booked or any(not self._is_crowded(rows, month) for month in {paid.month for paid in booked}))

    def _has_a_twin(self, tx: Paid, marks=()) -> bool:
        """Is there one in the same month that says the same but for one word, and carries these marks as well? A special levy
        for two flats comes on one day, "… Holm" and "… Reimers"."""
        return any(paid.month == tx.month and paid.id != tx.id and (paid.amount > 0) == (tx.amount > 0)
                   and _one_word_apart(paid.words, tx.words) and all(paid.has(mark) for mark in marks) for paid in self.rows)

    @staticmethod
    def _usual_words(rows: list) -> tuple:
        """The words of a series as most of its payments have them: in some a bank broke one."""
        return Counter(paid.words for paid in rows).most_common(1)[0][0]

    def _other_word(self, tx: Paid, property_id) -> str:
        """Says a payment "Hausgeld Garage" where the regular ones for this property say "Hausgeld Wohnung"? A sentence, or ''."""
        said = {self.key(paid) for paid in self.rows if paid.target and paid.target[1] == property_id and (paid.amount > 0) == (tx.amount > 0)}
        if self.key(tx) in said:
            return ''
        here = self._usual_words(self.series.get(self.key(tx), [tx]))
        for words in sorted({self._usual_words(self.series[each]) for each in said if self._is_regular(self.series[each])}):
            if _one_word_apart(words, here):
                (gone,), (new,) = set(words) - set(here), set(here) - set(words)
                return f'hier steht „{new}“, bisher „{gone}“'
        return ''

    # ── what belongs to a property ──────────────────────────────────────────

    def groups(self, cost_type_id=None) -> dict:
        """``{property: its payments}``, for one kind of cost or for all."""
        out = {}
        for paid in self.rows:
            if paid.target and cost_type_id in (None, paid.target[0]):
                out.setdefault(paid.target[1], []).append(paid)
        return out

    def marks_of(self, property_id, cost_type_id=None) -> list:
        """The marks the payments for a property have and those for no other property of this payee, the longest first."""
        known = (property_id, cost_type_id)
        if known not in self._own:
            mine = self.groups(cost_type_id).get(property_id, [])
            others = [paid for paid in self.rows if paid.target and paid.target[1] != property_id]
            self._own[known] = sorted((
                mark for mark in {mark for paid in mine for mark in paid.marks}
                if self.count[mark] >= RECURS and sum(paid.has(mark) for paid in mine) >= _MOST * len(mine)
                and not any(paid.has(mark) for paid in others)), key=lambda mark: (-len(mark[1]), mark))
        return self._own[known]

    # ── which property a payment is for ─────────────────────────────────────

    def tell(self, row, cost_type_id=None) -> tuple:
        """``(property, sure, reason)``: whom of those paid before this payment is for; ``(None, False, '')`` if nothing says."""
        tx = Paid(row)
        own = {place: self.marks_of(place, cost_type_id) for place in self.groups(cost_type_id)}
        fits = [place for place, marks in own.items() if marks and all(tx.has(mark) for mark in marks)]
        touched = {place for place, marks in own.items() if any(tx.has(mark) for mark in marks)}
        rows = self.series.get(self.key(tx), [])
        known = {paid.target[1] for paid in rows if paid.id != tx.id and paid.target and cost_type_id in (None, paid.target[0])}
        found = (None, False, '')
        # what a new payment has in common with the only property known so far may be in all this payee gets
        if len(fits) == 1 and touched == set(fits) and (len(own) > 1 or known):
            place, = fits
            theirs = [paid for paid in self.rows if all(paid.has(mark) for mark in own[place])]
            # the result of a year stands beside the monthly payments, not in the place of one
            alone = self._is_alone([paid for paid in theirs if self._is_regular(self.series[self.key(paid)])] or theirs, tx, place)
            kind, value = own[place][0]
            found = (place, alone and not self._other_word(tx, place) and not self._has_a_twin(tx, own[place]),
                     'gleiches Mandat wie bisher' if kind == 'mandate' else f'Kennung {value} wie bisher')
        if not found[1] and len(known) == 1 and touched <= known:
            place, = known
            found = place, self._is_regular(rows) and self._is_alone(rows, tx, place), 'gleicher Verwendungszweck wie bisher'
        if len(known) > 1 and not touched:
            found = self._by_amount(tx, rows, known)
        return found

    @staticmethod
    def _by_amount(tx: Paid, rows: list, known: set) -> tuple:
        paid_by = {}                                            # amount -> the properties it was paid for
        for paid in rows:
            if paid.target and paid.target[1] in known and paid.id != tx.id:
                paid_by.setdefault(paid.amount, set()).add(paid.target[1])
        if len(paid_by.get(tx.amount, ())) != 1:
            return None, False, ''
        place, = paid_by[tx.amount]
        owners = [paid_by.get(paid.amount, set()) for paid in [tx, *(paid for paid in rows if paid.id != tx.id and paid.month == tx.month)]]
        complete = len(owners) == len(known) and all(len(owner) == 1 for owner in owners) and set().union(*owners) == known
        alone = not Payee._is_crowded([paid for paid in rows if paid.amount == tx.amount], tx.month) \
            and not Payee._is_crowded(rows, tx.month, len(known))
        # more different amounts in one month than properties known: one is missing yet, and its amount may have been this one once
        amounts = {}
        for paid in rows:
            amounts.setdefault(paid.month, set()).add(paid.amount)
        all_known = all(len(different) <= len(known) for different in amounts.values())
        return place, complete and alone and all_known, 'gleicher Betrag wie bisher'

    # ── a payment for something not known yet ───────────────────────────────

    def foreign(self, row, property_id, cost_type_id) -> str:
        """What a payment carries that says it is not for this property: another number in the same place, another word. Or ''."""
        tx = Paid(row)
        missing = {mark for mark in self.marks_of(property_id, cost_type_id) if not tx.has(mark)}
        kinds = {paid.kinds[mark] for paid in self.rows for mark in missing & paid.marks}
        if any(label in kinds for mark, label in tx.kinds.items() if mark not in missing):
            return 'trägt eine andere Kennung als die bisherigen Zahlungen'
        return self._other_word(tx, property_id)

    def stranger(self, row, property_id, cost_type_id) -> str:
        """Why a payment may be for another property than the only one this payee is known for, or ''. To be asked where
        :meth:`tell` is not sure."""
        tx = Paid(row)
        key = self.key(tx)
        theirs = {self.key(paid) for paid in self.rows if paid.target and paid.target[1] == property_id}
        if not all(self._is_alone(self.series[each], tx, property_id) for each in theirs | {key} if each in self.series
                   and (each == key or self._is_regular(self.series[each]))):
            return 'an diesen Empfänger gehen mehrere gleichartige Zahlungen im Monat'
        if not theirs:
            return ''
        if self._has_a_twin(tx):
            return 'im selben Monat geht noch eine fast gleiche Zahlung an diesen Empfänger'
        kinds = {paid.kinds[mark] for paid in self.rows for mark in paid.marks.intersection(
            mark for mark in self.marks_of(property_id, cost_type_id) if not tx.has(mark))}
        own = {mark: label for paid in self.rows if self.key(paid) in theirs for mark, label in paid.kinds.items()}
        for other, paid in self.series.items():
            if other in theirs or any(each.target for each in paid):
                continue
            if other[0] == key[0] and self._is_regular(paid) \
                    or any(mark not in own and label in kinds for each in paid for mark, label in each.kinds.items()):
                return 'an diesen Empfänger gehen noch andere Zahlungen'
        return ''
