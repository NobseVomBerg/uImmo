# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""What a payment of a tenant is for. Asked by :mod:`uimmo.suggest`; nothing here books anything.

First, *whose* it is (:func:`recognise`). The bank account says so, or the name of the payer - one of the
tenants is enough, and a former name under "Suchbegriffe" counts like the present one -, a document of the
lease the payment hangs on, or the purpose.

Then, *what for* (:class:`_Payment`). Leases of the same tenants that follow each other are one story
(:class:`uimmo.tenancies.Ledger`), and the month paid for says which of them is meant. The purpose names that
month, or the day tells it, together with the days these tenants have paid on so far. What comes on top of a
rent is an instalment of the deposit, a part of an old debt or the result of a statement: what the purpose
names, as far as the accounts bear it out, or what the same sum was the last time.

A way to book a payment is rated safe only when every cent of it is explained.
"""
import datetime
import itertools
import re
import statistics
from dataclasses import dataclass, replace

from . import leases
from .money import fmt, parse_or_none
from .suggestion import SAFE_SCORE, Suggestion, line
from .tenancies import EARLY, LATE
from .util import MONTHS, add_months, clean_iban, fold, month_end, month_start, squeeze, to_date, tokens

# words that say "rent" and nothing else ("Mietkaution", "Mieter" and "Mietende" do not); the last ones are slips of the pen
RENT_WORDS = frozenset('miete mieten kaltmiete warmmiete gesamtmiete monatsmiete wohnungsmiete garagenmiete stellplatzmiete mietzahlung '
                       'mete mite meite mitee mieet mietee'.split())
DEPOSIT = ('kaution', 'mietsicherheit')
PARKING = ('garage', 'stellplatz', 'parkplatz', 'carport')
# the result of a statement: likely with one of the first words, for certain when one of the others is named as well
STATEMENT = ('nachzahlung', 'abrechnung', 'guthaben', 'erstattung')
COSTS = ('abrechnung', 'nebenkosten', 'betriebskosten', 'heizkosten')
OWED = ('mietschuld', 'mietrueckst', 'mietnachzahl', 'restmiete')
# an owner's own money that goes into the account or out of it
PRIVATE = ('einlage', 'entnahme')
# a direct debit that came back, as banks write it (folded, without spaces)
RETURNED = ('ruecklast', 'lastschriftrueckgabe', 'rueckgabelastschrift', 'rueckbelastung', 'nichteinloesung',
            'mangelsdeckung', 'retoure')

_MONTH_YEAR = re.compile(r'(?<![0-9.])(0?[1-9]|1[0-2]) ?[./-] ?(20[0-9]{2})(?![0-9])')
_MONTH_SHORT_YEAR = re.compile(r'(?<![\w./-])(0?[1-9]|1[0-2])/([0-9]{2})(?![\w./-])')
_FOLDED_MONTHS = {fold(name): number for name, number in MONTHS.items()}
_SHORT_MONTHS = {'jan': 1, 'feb': 2, 'mrz': 3, 'maer': 3, 'mar': 3, 'apr': 4, 'jun': 6, 'jul': 7, 'aug': 8, 'sep': 9, 'sept': 9, 'okt': 10,
                 'nov': 11, 'dez': 12}
_SEPARATOR = re.compile(r'(?<![0-9])[,/]|[,/](?![0-9])|[+;&|]|\bund\b|\bplus\b', re.IGNORECASE)
_REST = re.compile(r'\b(?:rest|restliche|offene|ausstehende|fehlende|rueckstaendige) ?miete\b|\bmiete rest\b')
_CENTS = r'(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+)(?:,[0-9]{2})?'
_AMOUNT = re.compile(rf'(?<![\w.,/-])({_CENTS}) ?(?:€|euro?\b|e\b)|(?:€|\beuro?) ?({_CENTS})(?![\w,.])', re.IGNORECASE)

ELSEWHERE = 'Verwendungszweck nennt andere Mieter'
FROM_OWNER = 'Gegenseite ist der Eigentümer, und der Verwendungszweck nennt keinen Mieter'
BEFORE_START, AFTER_END = 45, 200       # days a tenant may pay before the lease starts and after it ended
AMBIGUOUS = 15                          # points two explanations have to be apart to be told apart
FIRST_DAYS = 10                         # a rent paid within so many days of a month is for that month


def short(month: str) -> str:
    return to_date(month).strftime('%m/%Y')


# ── what the purpose says ────────────────────────────────────────────────────

def named_months(purpose: str, day: str, names=frozenset(), ahead: int = 2) -> list:
    """First days of the months a purpose names. ``names``: words that are names here and so no short form of a month
    ("Miete Jan Kern").

    Without a year it is the last month of that name, unless that begins within the next two (``ahead``): a rent is
    paid late or a little early, and not half a year ahead."""
    paid = to_date(day)

    def near(digits: str) -> bool:
        # "04/25" is a month in 2025, "04/12" the fourth of twelve instalments
        return abs(2000 + int(digits) - paid.year) <= 1

    out = [f'{year}-{int(month):02d}-01' for month, year in _MONTH_YEAR.findall(purpose)]
    out += [f'20{year}-{int(month):02d}-01' for month, year in _MONTH_SHORT_YEAR.findall(purpose) if near(year)]
    words = re.findall('[a-z]+|[0-9]+', fold(purpose))
    for word, following in zip(words, words[1:] + ['']):
        month = _FOLDED_MONTHS.get(word) or (None if word in names else _SHORT_MONTHS.get(word))
        if month and re.fullmatch('20[0-9]{2}', following):
            out.append(f'{following}-{month:02d}-01')
        elif month and re.fullmatch('[0-9]{2}', following) and near(following):
            out.append(f'20{following}-{month:02d}-01')
        elif month:
            off = (month - paid.month) % 12
            out.append(add_months(day, off if off <= ahead else off - 12))
    return list(dict.fromkeys(out))


def usual_month(day: str) -> str:
    """First day of the month a rent paid on ``day`` is for when nothing else is said: that of the day, or the
    next one for a payment in the last days of a month."""
    start = month_start(day)
    return add_months(start, 1) if to_date(day).day >= 25 else start


def late_in_the_month(day: str) -> bool:
    """Is a rent paid on this day for another month, or by somebody who pays late? The day alone does not tell."""
    return to_date(day).day > FIRST_DAYS + 1


class _Purpose:
    """The purpose of a payment. Banks break words anywhere, so most is looked for without the spaces. What stands between
    two commas or beside a "+" speaks of one thing: "Miete Dezember, Rückstand November"."""

    def __init__(self, tx, names=frozenset()):
        text = tx['Purpose'] or ''
        self.flat, self.words, self.tokens = squeeze(text), set(fold(text).split()), tokens(text)
        self.rent = bool(self.words & RENT_WORDS)
        self.deposit = any(word in self.flat for word in DEPOSIT)
        self.running_costs = any(word in self.flat for word in COSTS[1:])
        self.last_part = self.deposit and any(word in self.flat for word in ('letzte', 'restkaution', 'kautionrest'))
        self.parking = any(word in self.flat for word in PARKING)
        costs = any(word in self.flat for word in COSTS)
        self.debt = self.perhaps_debt = False
        months, of_debts, rent_apart = [], [], False
        for part in _SEPARATOR.split(text):         # "Kaution Rest + Miete" speaks of no rest of a rent
            flat, words, named = squeeze(part), fold(part), named_months(part, tx['BookingDate'], names)
            debt = 'mietschuld' in flat or 'mietrueckst' in flat or bool(_REST.search(words)) or bool(named) and 'rest' in words.split() \
                or not costs and any(word in flat for word in ('mietnachzahl', 'rueckstand', 'rueckstaend'))
            # "Miete Nachzahlung" may be either: the rest of a rent or the result of a statement
            perhaps = not debt and not costs and self.rent and 'nachzahl' in flat
            self.debt, self.perhaps_debt = self.debt or debt, self.perhaps_debt or perhaps
            if debt or perhaps:
                of_debts += named_months(part, tx['BookingDate'], names, ahead=0)       # nobody owes the rent of a month to come
            else:
                months += named
            rent_apart = rent_apart or not (debt or perhaps) and bool(named or RENT_WORDS.intersection(words.split()))
        self.perhaps_debt = self.perhaps_debt and not self.debt
        #: a rent and a debt, each named: then the month of the debt is not that of the rent
        self.both = rent_apart and (self.debt or self.perhaps_debt)
        self.month = next(iter(months if self.both else months + of_debts), None)
        self.debt_month = next(iter(of_debts), None) if self.both else None
        self.more_months = bool(set(months) - {self.month})
        self.statement = any(word in self.flat for word in STATEMENT) and (costs or not (self.debt or self.perhaps_debt))
        self.returned = tx['AmountCents'] < 0 and any(word in self.flat for word in RETURNED)
        # what an owner pays in or takes out: "Miete Mai bar" is of a tenant, whoever brings it, but "Mieten Mai" that go out are not
        owed = self.rent or any(word in self.flat for word in OWED)
        settled = self.deposit or self.statement and self.running_costs
        self.of_a_tenancy = tx['AmountCents'] > 0 and (owed or settled)
        self.private = not self.of_a_tenancy and any(word in self.flat for word in PRIVATE)
        self.withdrawn = tx['AmountCents'] < 0 and (owed or self.private) and not settled
        self.amounts = {parse_or_none(first or second) for first, second in _AMOUNT.findall(text)} - {None, 0}


def known_month(ctx, tx, lease_id):
    """The month a rent of these tenants paid on such a day is for, when their habit or the first days of a month tell; None if
    it takes a look at their other payments, or if the purpose names another month."""
    key = tx['ID'], ctx.ledger.chain(lease_id)[0]
    if key not in ctx.known_months:
        late, sure = _rhythm(ctx, lease_id, tx['BookingDate'], clean_iban(tx['CounterpartyIBAN']))
        month, off = _by_habit(tx['BookingDate'], late if sure else 0)
        known = EARLY <= off <= LATE if sure else 0 <= off <= LATE
        ctx.known_months[key] = month if known and read_purpose(ctx, tx).month in (None, month) else None
    return ctx.known_months[key]


def _rhythm(ctx, lease_id, day: str, account: str) -> tuple:
    return ctx.ledger.rhythm(lease_id, day, account, *ctx.told(lease_id).get(account, ()))


def told(ctx, lease_id) -> dict:
    """What the payments for these tenants say about the day they pay on, by account: ``(named, beside)``. ``named``: the open
    ones that are nothing but a rent and name its month, ``[(ID, day, month, days after its first)]``, but not what is so
    little that it is the rest of one. ``beside``: the IDs of those that came within a few days of another rent, booked
    or not. One of the two is early, or late, and it does not show which."""
    chain, rents, named = set(ctx.ledger.chain(lease_id)), {}, {}
    for account, tx, day, cents in ctx.ledger.rents_of(lease_id):
        rents.setdefault(account, {})[tx] = day, cents
    for row in ctx.open_concerning(ctx.ledger.related(lease_id)):
        says, account = read_purpose(ctx, row), clean_iban(row['CounterpartyIBAN'])
        if row['AmountCents'] <= 0 or says.statement or says.deposit and not says.rent or chain.isdisjoint(recognise(ctx, row)):
            continue
        rents.setdefault(account, {})[row['ID']] = row['BookingDate'], row['AmountCents']
        if says.month and not (says.more_months or says.debt or says.perhaps_debt or ctx.is_repeated(row)):
            named.setdefault(account, []).append(
                (row['ID'], row['BookingDate'], says.month, (to_date(row['BookingDate']) - to_date(says.month)).days))
    out = {}
    for account, found in rents.items():
        beside, last = set(), {}
        for tx, one in sorted(found.items(), key=lambda entry: entry[1]):
            last = {other: rent for other, rent in last.items() if (to_date(one[0]) - to_date(rent[0])).days <= FIRST_DAYS}
            near = [other for other, rent in last.items() if _side_by_side(rent, one)]
            beside.update([tx, *near] if near else [])
            last[tx] = one
        usual = statistics.median_high(cents for _, cents in found.values())
        out[account] = [one for one in named.get(account, []) if found[one[0]][1] * 2 > usual], beside
    return out


def _side_by_side(one: tuple, other: tuple) -> bool:
    """Two payments, ``(day, cents)`` each, that came within a few days and may both be a rent. That of a garage is no rent of a flat."""
    return abs((to_date(one[0]) - to_date(other[0])).days) <= FIRST_DAYS and max(one[1], other[1]) <= 2 * min(one[1], other[1])


def comes_first(ctx, older, tx, month: '_Month') -> bool:
    """Is an older rent as likely the one for ``month``? It names the same one, whoever has paid it, or it came from the same
    account a few days before this one, and about as near to the usual day."""
    one, other = ((row['BookingDate'], row['AmountCents']) for row in (older, tx))
    if read_purpose(ctx, older).month == month.start and one[1] * 2 > other[1] \
            and not recognise(ctx, older).keys().isdisjoint(recognise(ctx, tx)):
        return True
    return month.off is not None and abs(month.off - (to_date(other[0]) - to_date(one[0])).days) <= abs(month.off) + 3 \
        and _side_by_side(one, other) and clean_iban(older['CounterpartyIBAN']) == clean_iban(tx['CounterpartyIBAN'])


def _by_habit(day: str, late: int) -> tuple:
    """The month for which somebody pays on ``day`` who usually does so ``late`` days after the first of it, and how many days
    off that this payment is."""
    month = month_start(to_date(day) + datetime.timedelta(days=15 - late))
    return month, (to_date(day) - to_date(month)).days - late


# ── whose payment it is ──────────────────────────────────────────────────────

def names_of(person) -> list:
    """The names a person or company goes by, each as a set of words: the present one and the "Suchbegriffe"."""
    texts = [person['LastName'], person['Company'], *(person['MatchText'] or '').split(',')]
    return [words for words in map(tokens, texts) if words]


@dataclass
class _Known:
    """Why a payment may come from the tenants of a lease."""
    score: int
    reasons: list
    doubt: str = ''                     # what forbids to book it without a look
    elsewhere: bool = False             # the purpose speaks of somebody else
    in_full: bool = False               # it names one of these tenants with first and last name


def _in_time(ledger, lease, day) -> bool:
    """Can somebody pay for a lease on this day? One that was followed by another stays open as long as that does."""
    end = to_date(ledger.leases[ledger.chain(lease['ID'])[-1]]['EndDate'])
    return (to_date(lease['StartDate']) - day).days <= BEFORE_START and (end is None or (day - end).days <= AFTER_END)


def _people(ctx, found: set, words: set) -> tuple:
    """The IDs of the tenants whose name is among the words ``found``, and of those who are there with their first name as well."""
    people = ctx.tenants
    some = {key for word in found for key in ctx.tenants_by_word.get(word, ()) if any(name <= found for name in people[key]['Names'])}
    return some, {key for key in some if not people[key]['FirstNames'] or people[key]['FirstNames'] & words}


def _first_name_of_another(ctx, payer: set, mine: set) -> bool:
    """Is a word in the name of the payer the first name of a tenant who is none of ``mine``? A surname of theirs does not count."""
    surnames = set().union(*(name for person in mine for name in ctx.tenants[person]['Names']))
    return any(ctx.first_names.get(word, mine) - mine for word in payer - surnames)


def words_of(purpose: str, day: str, names=frozenset()) -> _Purpose:
    """What a purpose says, for a payment that need not be a movement of an account."""
    return _Purpose({'Purpose': purpose, 'BookingDate': day, 'AmountCents': 1}, names)


def read_purpose(ctx, tx) -> _Purpose:
    if tx['ID'] not in ctx.purposes:
        ctx.purposes[tx['ID']] = _Purpose(tx, ctx.names)
    return ctx.purposes[tx['ID']]


def recognise(ctx, tx) -> dict:
    """The leases a payment may be for: ``{lease ID: _Known}``."""
    if tx['ID'] not in ctx.recognised:
        ctx.recognised[tx['ID']] = _recognise(ctx, tx, read_purpose(ctx, tx))
    return ctx.recognised[tx['ID']]


def _recognise(ctx, tx, says: _Purpose) -> dict:
    day, iban = to_date(tx['BookingDate']), clean_iban(tx['CounterpartyIBAN'])
    payer = set(fold(tx['CounterpartyName']).split())
    paying, paying_in_full = _people(ctx, tokens(tx['CounterpartyName']), payer)
    named, named_in_full = _people(ctx, says.tokens, says.words)
    # whom the purpose speaks of; "Miete Mai" does not speak of a tenant called Mai
    by_name, in_full = _people(ctx, says.tokens - set(_FOLDED_MONTHS), says.words)
    meant = named_in_full or by_name
    linked = {each for lease_id in ctx.linked_leases.get(tx['ID'], ()) for each in ctx.ledger.chain(lease_id)}
    referred = {lease_id for reference, lease_id in ctx.references if reference in says.flat}
    same_account = ctx.same_account.get(iban, set())
    of_owner = not says.returned and (says.private or ctx.owners.paid(tx))
    by_payer = paying_in_full if of_owner else paying                   # the surname of an owner is not that of a tenant
    possible = linked.union(referred, same_account, ctx.leases_by_iban.get(iban, ()), *(ctx.leases_of[person] for person in paying | named))
    out = {}
    for lease in ctx.leases if possible else ():
        if lease['ID'] not in possible or lease['IsOwnUse'] or not _in_time(ctx.ledger, lease, day):
            continue
        mine, score, reasons, doubt = lease['TenantIDs'], 0, [], ''
        # "Miete Müller" from Jan Müller speaks of the payer - not if that is an owner, who owes no rent -, "Miete Jana Müller"
        # does not, and of no other Müller
        spoken_of = named_in_full & mine or named & mine and not in_full and (not paying & mine or of_owner and says.of_a_tenancy)
        elsewhere = bool(meant) and not meant & mine
        unnamed = False
        if of_owner and not (paying_in_full & mine or lease['ID'] in linked | referred):
            # an owner has to do with all tenants: neither their account nor their name says who is meant, only the purpose
            if says.withdrawn or not spoken_of and (elsewhere or not says.of_a_tenancy):
                continue
            unnamed = not spoken_of
        if lease['ID'] in linked:
            score = 60
            reasons.append('mit einem Dokument des Mietvertrags verknüpft')
        if iban in lease['Ibans']:
            score = max(score, 55)
            reasons.append('Bankverbindung des Mieters')
        elif iban in lease['RuleIbans']:
            score = max(score, 50)
            reasons.append('von diesem Konto wurde für den Mietvertrag schon gezahlt')
        if by_payer & mine and (paying_in_full & mine or not paying_in_full - mine):
            if not reasons and not paying_in_full & mine:
                if paying - mine:
                    # "J. Müller" may be Jan or Jana: without a known account nothing decides
                    doubt = 'mehrere Mieter mit diesem Namen'
                elif _first_name_of_another(ctx, payer, mine):
                    doubt = 'der Vorname ist der eines anderen Mieters'
            score += 40
            reasons.append('Name des Mieters')
        elif spoken_of:
            score += 30 if named_in_full & mine else 20
            reasons.append('Verwendungszweck nennt den Mieter')
            if any(ctx.tenants[person]['FirstNames'] & payer for person in mine):
                score += 10
                reasons.append('Vorname des Mieters')
        if not score and lease['ID'] in same_account:
            score, doubt = 45, 'nur erkannt am Konto, von dem auch andere Zahlungen dieser Mieter kommen'
        if lease['ID'] in referred:
            score += 20
            reasons.append(f"Verwendungszweck nennt {lease['Reference']}")
        if not score:
            continue
        unit = squeeze(lease['Abbreviation'])
        if len(unit) >= 4 and unit in says.flat:
            score += 10
            reasons.append(f"Verwendungszweck nennt {lease['Abbreviation']}")
        if says.parking and leases.is_parking(lease['ObjectType']):
            score += 10
            reasons.append('Verwendungszweck nennt Garage oder Stellplatz')
        if unnamed:
            doubt = FROM_OWNER
        elif elsewhere and in_full and not doubt:
            doubt = ELSEWHERE                                           # an office pays for more than one Müller
        out[lease['ID']] = _Known(score, reasons, doubt, elsewhere, bool(in_full & mine))
    return out


# ── what it is for ───────────────────────────────────────────────────────────

class _Story:
    """The leases of the same tenants that follow each other, and why the payment may be theirs."""

    def __init__(self, ctx, chain, known):
        self.leases = [ctx.lease_by_id[lease_id] for lease_id in chain]
        self.id, self.known = chain[0], known
        self.best = max(known.values(), key=lambda one: one.score)
        self.elsewhere = all(one.elsewhere for one in known.values())
        self.in_full = any(one.in_full for one in known.values())

    def who(self, lease) -> _Known:
        return self.known.get(lease['ID'], self.best)


@dataclass
class _Rent:
    """What the tenants may take for the rent of a month: ``parts`` are ``[(lease, cents)]``."""
    cents: int
    parts: list
    whose: dict = None                  # not to the cent what is due, but the rent of this lease for a whole month
    note: str = ''


@dataclass
class _Month:
    """The month a payment is for."""
    start: str
    against: tuple = ()                 # why that wants a look
    points: int = 0                     # how much less likely it is
    known: bool = False                 # the purpose names it, or these tenants always pay it on such a day
    plain: bool = True                  # named, or what the day alone tells
    off: int = None                     # how many days before or after the usual one it came; None when it is named, or nothing usual is known


def _roundness(cents: int) -> int:
    """People agree on 50 or 200 a month and not on 182,10."""
    return next((points for points, step in ((4, 10000), (3, 5000), (2, 1000), (1, 500)) if cents % step == 0), 0)


class _Payment:
    """One payment and the accounts of the tenants it may come from."""

    def __init__(self, ctx, tx):
        self.ctx, self.tx, self.ledger = ctx, tx, ctx.ledger
        self.amount, self.day, self.says = tx['AmountCents'], tx['BookingDate'], read_purpose(ctx, tx)
        self.account = clean_iban(tx['CounterpartyIBAN'])
        self.month = self.says.month or usual_month(self.day)
        stories = {}
        for lease_id, known in recognise(ctx, tx).items():
            stories.setdefault(tuple(self.ledger.chain(lease_id)), {})[lease_id] = known
        self.stories = [_Story(ctx, chain, known) for chain, known in stories.items()]

    def ways(self) -> list:
        out = [way for story in self.stories for way in self._ways_of(story) if way] + self._together()
        self._weigh(out)
        out.sort(key=lambda way: (not way.safe, -way.details['raw']))
        for better, way in zip(out, out[1:]):
            way.score = min(way.score, better.score)        # a doubt takes a few points; it does not turn the order round
        return out

    def _ways_of(self, story) -> list:
        says = self.says
        if self.amount < 0:
            return self._money_back(story)
        if says.deposit and not says.rent and not says.debt:
            return self._deposit(story)
        if says.statement and not says.debt:
            return self._statement(story)
        month = self._month_of(story)
        out = self._whole_rent(story, month) + self._with_rest(story, month) + self._old_debt(story, month)
        if says.deposit:
            # "Miete und Kaution": one sum for both. That all of it is deposit is the last thing to think of
            out.append(self._whole_deposit(story, -30, ['Verwendungszweck nennt die Kaution und die Miete'], at_most=SAFE_SCORE - 25))
        if says.running_costs and not (says.rent or says.month) and (month.points or not self._lacks(story, month.start)):
            # "Nebenkosten", and the rent is paid with all that belongs to it, or none is due: then it is what a statement came to
            out += self._statement(story, called_so=False)
        return out

    # pieces of a suggestion

    def _line(self, lease, code: str, cents: int, text: str, month=None):
        """None in a stock that has switched this cost type off. For "Miete" it falls back to the cold rent."""
        cost_type = self.ctx.cost_by_code.get(code) or (self.ctx.cost_by_code.get('KALTMIETE') if code == leases.WHOLE_RENT else None)
        tenant = lease['TenantList'][0]['ID'] if lease['TenantList'] else None
        return cost_type and line(cents, cost_type, lease['PropertyID'], lease['ID'], tenant, text,
                                  (month, month_end(month)) if month else None)

    def _rent_line(self, lease, month: str, cents: int, text: str = '') -> dict:
        """The rent in one line, as it came: tenants transfer their rent and not its parts. Those are
        worked out from the lease where they matter (``leases.paid_advances``)."""
        return self._line(lease, leases.WHOLE_RENT, cents, text or f'Miete {short(month)}', month)

    def _way(self, story, what: str, lines: list, bonus: int, reasons: list, sure: bool, suffix: str = '', fits: bool = False,
             month: _Month = None, only_rent: bool = False):
        """A suggestion; None when the stock has no cost type for one of its lines. ``fits``: the amount is
        explained to the cent, whether or not that is certain. ``month``: of the rent in it; ``only_rent``: it is that and nothing else."""
        if None in lines:
            return None
        ids = list(dict.fromkeys(entry['LeaseID'] for entry in lines))
        units = ' und '.join(dict.fromkeys(self.ctx.lease_by_id[each]['Abbreviation'] for each in ids))
        lease = self.ctx.lease_by_id[ids[0]]
        known = story.who(lease)
        raw = known.score + bonus
        way = Suggestion(max(1, min(99, raw)), 'lease', f"{what}: {units} – {lease['Tenants']}", known.reasons + reasons, lines,
                         key=('leases' if len(ids) > 1 else 'lease') + '-'.join(map(str, ids)) + suffix,
                         details={'raw': raw, 'Story': frozenset({story.id}), 'Fits': fits, 'Named': story.in_full, 'Elsewhere': story.elsewhere,
                                  'Month': month and replace(month, against=month.against + ((known.doubt,) if known.doubt else ())),
                                  'OnlyRent': only_rent})
        if not sure:
            way.score = min(way.score, SAFE_SCORE - 1)
        if known.doubt:
            way.score = min(way.score, SAFE_SCORE - 5)
            way.reasons.append(known.doubt)
        return way

    # rent

    def _due(self, story, month: str) -> int:
        return sum(self.ledger.due(lease['ID'], month) for lease in story.leases)

    def _lacks(self, story, month: str) -> int:
        return sum(cents for _, cents in self.ledger.open_in(story.id, month))

    def _month_of(self, story) -> _Month:
        """The month a payment is for. The one the purpose names, unless that is over and paid, or a standing order has
        named it for ever: few people change its text."""
        named, usual = self.says.month, self._usual_month(story)
        if not named:
            return usual
        if self.ctx.is_repeated(self.tx):
            beside = self._beside(story, named) if named in (add_months(usual.start, -1), add_months(usual.start, 1)) else []
            against = [*usual.against, *(why for why, _ in beside[:1])]
            says_nothing = ['derselbe Text steht auch bei Zahlungen für andere Monate'] if against and named != usual.start else []
            return replace(usual, against=(*against, *says_nothing))
        if self._lacks(story, named):
            against = [f'für {short(usual.start)} ist noch keine Miete gebucht'] if named > usual.start and self._lacks(story, usual.start) \
                else self._unseen(story, named) if named < usual.start else []
            return _Month(named, tuple(against), known=True)
        due = self._due(story, named)
        if named >= month_start(self.day):
            return _Month(named, (f'für {short(named)} ist die Miete schon gebucht',), 20) if due else _Month(named, known=True)
        why = 'ist die Miete schon gebucht' if due else 'ist keine fällig'
        return _Month(usual.start, (f'Verwendungszweck nennt {short(named)}, aber dafür {why}',), 20)

    def _usual_month(self, story) -> _Month:
        """The month a payment is for when none is named.

        Who pays about when a month begins pays for that month, and in the last days of one for the next. But whoever pays
        at the end of the month for that month, or long before the next one, does so every time: the payments whose
        month is certain tell (:meth:`uimmo.tenancies.Ledger.rhythm`). Without them, two months in question are a
        question. A month that is paid already is not paid once more, then it is the next one."""
        ledger, day, current, plain = self.ledger, to_date(self.day), month_start(self.day), usual_month(self.day)
        late, sure = _rhythm(self.ctx, story.id, self.day, self.account)
        guess = () if sure or late is None else ('Monat wie bei den Zahlungen davor',)

        def off(month) -> int:
            return (day - to_date(month)).days - late

        def answer(month, *against, points=0):
            return _Month(month, (*against, *guess), points, sure and not against and EARLY <= off(month) <= LATE, month == plain,
                          None if late is None else off(month))

        if late is not None and not 0 <= late <= FIRST_DAYS:
            month = _by_habit(self.day, late)[0]
            asks, older = not EARLY <= off(month) <= LATE, month if off(month) > 0 else add_months(month, -1)
        else:
            month, asks = plain, not sure or plain > current
            older = current if late_in_the_month(self.day) else add_months(current, -1)
        newer = add_months(older, 1)
        guess += tuple(f'für {short(one)} ist eine Zahlung erst vorgeschlagen, noch nicht gebucht'
                       for one in (older, newer) if asks and ledger.guessed(story.id, one))
        # a month the purpose names as a debt is not the one the rent is for
        older_fits, newer_fits = (self._fits(story, one) for one in (older, newer)) if asks and older != self.says.debt_month else (0, 0)
        if older_fits and older_fits > newer_fits:
            return answer(older, *self._unseen(story, older))           # the amount tells, or the newer one is paid
        if month == older and 0 < older_fits < newer_fits:
            return answer(newer, f'für {short(older)} fehlt auch noch Miete')               # the new rent, before it is due
        begun = story.leases[0]['StartDate']
        if older_fits and older_fits == newer_fits:
            if older == month_start(begun) and abs((day - to_date(begun)).days) <= FIRST_DAYS:
                return answer(older)                                    # the first rent comes with the keys
            if ledger.shows(story.id, older):
                open_since = f'für {short(older)} ist noch keine Miete gebucht'
                return answer(newer, open_since) if month == current == newer \
                    else answer(older, f'{open_since}, sonst wäre es die für {short(newer)}')
            if month == current == older:
                return answer(older, f'mitten im Monat gezahlt, vielleicht schon für {short(newer)}')
            if month == older:
                return answer(older, *self._unseen(story, older))
        due, lacking = self._due(story, month), self._lacks(story, month)
        if not due:
            following = add_months(month, 1)
            return answer(following if self._due(story, following) else month)                     # the lease is about to start
        if lacking and (lacking == due or self.amount <= lacking or self.amount * 2 <= due):
            return answer(month)
        paid_twice = f'für {short(month)} ist die Miete schon gebucht'
        for ahead in range(1, 13) if self.amount * 2 > due else ():
            if self._lacks(story, add_months(month, ahead)):
                return answer(add_months(month, ahead), paid_twice, points=20)
        return answer(month, paid_twice, points=20)

    def _unseen(self, story, month: str) -> list:
        """The doubt whether a month lacks what it seems to: a part of it may have come before the bank movements begin."""
        return [] if self.ledger.shows(story.id, month) else [f'ob die Miete für {short(month)} fehlt, zeigen die Kontobewegungen hier nicht']

    def _fits(self, story, month: str) -> int:
        """Can the payment be for this month? 2: to the cent, 1: nothing came for it yet, or more than this is open, 0: it is paid."""
        lacking = self._lacks(story, month)
        if lacking and any(rent.cents == self.amount for rent in self._rents(story, month)):
            return 2
        return int(bool(lacking) and (lacking == self._due(story, month) or self.amount <= lacking))

    def _beside(self, story, month: str) -> list:
        """What the other leases of these tenants - that of the garage - lack in this month: ``[(what to say about it, cents)]``.
        If the month is paid only by a guess, it may be all of the rent."""
        people = set().union(*(lease['TenantIDs'] for lease in story.leases))
        others = [other for other in self.stories if other is not story and any(lease['TenantIDs'] & people for lease in other.leases)]
        lacking = [(other, self._due(other, month) if self.ledger.guessed(other.id, month) else self._lacks(other, month)) for other in others]
        return [(f"für {other.leases[-1]['Abbreviation']} ist die Miete {short(month)} noch nicht ganz gebucht", cents)
                for other, cents in lacking if cents]

    def _rents(self, story, month: str) -> list:
        """What may be meant by the rent of a month, the likeliest first.

        In the month of a move two leases share it by days. Hardly anybody works that out: most pay the
        rent of the old flat or that of the new one for the whole month."""
        ledger, by_id = self.ledger, self.ctx.lease_by_id
        lacking = ledger.open_in(story.id, month) \
            or [(lease['ID'], ledger.due(lease['ID'], month)) for lease in story.leases if ledger.due(lease['ID'], month)]
        parts = [(by_id[lease_id], cents) for lease_id, cents in lacking]
        total = sum(cents for _, cents in parts)
        out = [_Rent(total, parts)] if parts else []
        if len(parts) > 1:
            (old, cents), (new, _) = parts[0], parts[-1]
            paid = sum(ledger.paid(lease['ID']).get(month, 0) for lease in story.leases)
            change = 'Umzugs' if old['PropertyID'] != new['PropertyID'] else 'Vertragswechsels'
            for lease, day, which in ((old, old['EndDate'], 'bisherige'), (new, new['StartDate'], 'neue')):
                whole = ledger.rent(lease['ID'], day) - paid
                if whole > cents and whole not in [rent.cents for rent in out]:
                    out.append(_Rent(whole, [(old, cents), (new, whole - cents)], lease,
                                     f'Monat des {change}: die {which} Miete, nach Tagen auf beide Verträge verteilt'))
        return out

    def _whole_rent(self, story, found: _Month) -> list:
        """All of it is rent for one month."""
        month, says, amount, bonus = found.start, self.says, self.amount, 5 if 'miete' in self.says.flat else 0
        rents, what = self._rents(story, month), f'Miete {short(month)}'
        if not rents:
            lease = min(story.leases, key=lambda one: self._days_off(one, month))
            return [self._way(story, what, [self._rent_line(lease, month, amount)], bonus - 30,
                              [f'im {short(month)} ist keine Miete fällig'], False, month=found)]
        out, ledger = [], self.ledger
        rent = next((rent for rent in rents if rent.cents == amount), None)
        if not rent and len(rents[0].parts) > 1 and not ledger.came_before(story.id, amount, self.account):
            # the share of one flat in the month of a move. A sum that came before is not that, whatever the days happen to make
            rent = next((_Rent(cents, [(lease, cents)]) for lease, cents in rents[0].parts if cents == amount), None)
        before = ledger.booked_as_rent(story.id, amount, self.day, self.account, month)
        as_before = [f"so gebucht wie am {to_date(before).strftime('%d.%m.%Y')}"] if before else []
        speaks_of = (['Verwendungszweck nennt einen Rückstand'] if (says.debt or says.perhaps_debt) and (says.both or not says.month) else []) \
            + (['Verwendungszweck nennt mehrere Monate'] if says.more_months else [])
        if rent:
            is_rest = not found.points and any(ledger.paid(lease['ID']).get(month) for lease, _ in rent.parts)
            reasons = [rent.note or ('Betrag entspricht dem Rest, der noch offen ist' if is_rest else 'Betrag entspricht der Sollmiete')]
            against = [*found.against, *speaks_of]
            if says.deposit and says.rent and ledger.booked_as_rent(story.id, amount, self.day, self.account, month, DEPOSIT):
                reasons += as_before                                    # they write "Miete und Kaution" every month
            elif says.deposit:
                against.append('Verwendungszweck nennt auch die Kaution')
            if (says.debt or says.perhaps_debt) and not says.parking:   # as much as the garage costs, and a part of the other rent
                against += [why for why, cents in self._beside(story, month) if cents > amount][:1]
            more = ledger.was_more(story.id, amount, self.day, self.account)
            if more:
                against.append(f"derselbe Betrag war am {to_date(more).strftime('%d.%m.%Y')} mehr als nur die Miete")
            certain = not rent.whose and not against and not (is_rest and ledger.guessed(story.id))
            out.append(self._way(story, what, [self._rent_line(lease, month, cents) for lease, cents in rent.parts],
                                 bonus + 40 - found.points, reasons + against, certain, fits=True, month=found, only_rent=True))
            if rent.whose:
                out.append(self._way(story, what, [self._rent_line(rent.whose, month, amount)], bonus, ['ohne Aufteilung'], False, month=found))
            return out
        total = rents[0].cents
        left, lines = amount, []
        for place, (lease, cents) in enumerate(rents[0].parts):        # the old flat first, all that is left to the last one
            cents = left if place == len(rents[0].parts) - 1 else min(cents, left)
            left -= cents
            lines += [self._rent_line(lease, month, cents)] if cents else []
        # the tenant is clear, the amount is not what the lease says: a short payment, a rent that changed, or something
        # that rides along. It is booked as rent all the same, but it is worth a look - the first time. Where the office
        # pays a part of the rent every month, or two people share it, the same sum is the same thing again.
        moving = sum(ledger.due(lease['ID'], month) > 0 for lease in story.leases) > 1
        again = bool(before) and amount <= total and not moving and not (speaks_of or says.deposit)
        return [self._way(story, what, lines, bonus + 4 * min(amount, total) // max(amount, total) + (20 if again else 0) - found.points,
                          [f'Betrag weicht vom Soll ab ({fmt(total)})', *found.against, *(as_before if again else [])],
                          again and not found.against and not ledger.guessed(story.id), month=found)]

    @staticmethod
    def _days_off(lease, day: str) -> int:
        start, end, day = to_date(lease['StartDate']), to_date(lease['EndDate']), to_date(day)
        return (start - day).days if day < start else (day - end).days if end and day > end else 0

    def _with_rest(self, story, found: _Month, only: str = '') -> list:
        """A rent and what is left of the payment, for each thing that may be the rest (``only``: this one).
        Where several sums may be the rent, the one counts that leaves the most sensible rest."""
        best, month = {}, found.start
        rents = self._rents(story, month)
        either = any(rent.cents == self.amount for rent in rents)       # in the month of a move it may be all of the other rent
        for rent in rents:
            rest = self.amount - rent.cents
            if rest <= 0:
                continue
            for kind, points, sure, lines, reasons, what in self._rest(story, month, rent.parts[-1][0], rest):
                if only and kind != only:
                    continue
                bonus = points + (_roundness(rest) if points > 0 else 0) + (5 if self.says.rent else 0) - found.points
                named = self.says.amounts
                if named and named.isdisjoint((rest, rent.cents, self.amount)):
                    sums = ' und '.join(fmt(cents) for cents in sorted(named)[:2])
                    sure, reasons = False, [*reasons, f'Verwendungszweck nennt {sums}, über die Miete hinaus sind es aber {fmt(rest)}']
                if either:
                    sure, reasons = False, [*reasons, 'so viel ist im Monat des Umzugs auch eine ganze Miete']
                way = self._way(story, f'Miete {short(month)} {what}',
                                [self._rent_line(lease, month, cents) for lease, cents in rent.parts] + lines, bonus,
                                [rent.note] * bool(rent.note) + reasons + [*found.against],
                                sure and not rent.whose and not found.against, kind, fits=points >= 40, month=found)
                if way and (kind not in best or way.details['raw'] > best[kind].details['raw']):
                    best[kind] = way
        return list(best.values())

    def _rest(self, story, month: str, lease, rest: int) -> list:
        """What can be left over after a rent: ``[(kind, points, sure, lines, reasons, what)]``."""
        out, says, ledger = [], self.says, self.ledger
        settled = not ledger.guessed(story.id)                         # what is owed and what is open is certain
        # an instalment of the deposit
        still_open = ledger.open_deposit(lease['ID'])
        day, booked = ledger.seen(story.id, 'deposit', rest)
        if 0 < rest <= still_open:
            reasons = [f'von der Kaution sind noch {fmt(still_open)} nicht gebucht']
            if rest == still_open:
                reasons = ['damit ist die Kaution vollständig']
            elif says.last_part:
                reasons = [f'laut Verwendungszweck die letzte Rate; danach fehlen aber noch {fmt(still_open - rest)}']
            if day:
                reasons.append(f"so aufgeteilt wie am {to_date(day).strftime('%d.%m.%Y')}")
            silent = not (says.debt or says.perhaps_debt or says.statement)
            # an instalment as high as the rent, and nobody says so: they may be the rents of two months
            twice = not says.deposit and rest in (self._due(story, month), self._due(story, add_months(month, 1)))
            if twice:
                reasons.append('so viel wie zwei Mieten')
            was_debt, _ = ledger.seen(story.id, 'arrears', rest)
            if was_debt > day:
                reasons.append(f"derselbe Betrag war am {to_date(was_debt).strftime('%d.%m.%Y')} Teil eines Rückstands")
            garage = self._beside(story, month) if rest == still_open and not booked else []
            if garage:
                reasons.append(garage[0][0])
            certain = was_debt <= day and (booked and not twice or says.deposit and says.rent and rest == still_open and settled and not garage)
            points = (40 if certain or day else 25) if says.deposit else 40 if day and silent else -1
            out.append(('d', points, certain and silent and not (says.last_part and rest < still_open),
                        [self._line(lease, 'KAUTION', rest, 'Kaution (Rate)')], reasons, 'mit Rate der Kaution'))
        complete = ['Die Kaution ist schon vollständig gebucht'] if says.deposit and lease['DepositCents'] and not still_open else []
        # a part of an old debt
        day, _ = ledger.seen(story.id, 'arrears', rest)
        debt = ledger.debt(story.id, month, rest, says.debt_month)
        named = says.debt or says.perhaps_debt
        if debt and (named or day or debt[2] == rest):
            owing, earlier, lacks, placed = debt
            reasons = [f'in {short(earlier)} fehlen noch {fmt(lacks)}']
            if day:
                reasons.append(f"so aufgeteilt wie am {to_date(day).strftime('%d.%m.%Y')}")
            others = [] if placed else [short(start) for _, start, cents in ledger.missing(story.id, month) if cents >= rest and start != earlier]
            if others:
                reasons.append(f"Miete fehlt auch in {', '.join(others[:3])}")
            again = ledger.seen(story.id, 'arrears', rest, (owing, earlier))[1]        # and not for another debt
            certain = settled and placed and lacks >= rest \
                and (again or says.debt and (rest in says.amounts or says.debt_month == earlier and rest == lacks))
            points = 40 if certain or day else 25 if named else 10
            if not named and (says.statement or says.deposit and rest <= still_open):
                points = 10                             # what the purpose names comes before what was usual so far
            out.append(('r', points, certain and not says.statement and not says.deposit,
                        [self._rent_line(self.ctx.lease_by_id[owing], earlier, rest, f'Miete {short(earlier)} (Rückstand)')],
                        complete + reasons, f'und Rückstand {short(earlier)}'))
        elif says.debt:
            out.append(('r', 20, False, [self._line(lease, leases.WHOLE_RENT, rest, 'Mietrückstand')],
                        ['es ist kein Monat bekannt, in dem so viel fehlt'], 'und Mietrückstand'))
        # the result of a statement
        if says.statement or says.perhaps_debt:
            out.append(('b', 25 if says.statement else 15, False, [self._line(lease, 'BK_ABRECHNUNG', rest, 'Nebenkostenabrechnung')],
                        ['der Rest gehört wohl zu einer Abrechnung'], 'und Abrechnung'))
        # the next rent as well
        following = ledger.open_in(story.id, add_months(month, 1))
        if following and sum(cents for _, cents in following) == rest:
            out.append(('n', 10, False, [self._rent_line(self.ctx.lease_by_id[each], add_months(month, 1), cents) for each, cents in following],
                        ['so viel wie zwei Mieten'], f'und {short(add_months(month, 1))}'))
        return out

    def _old_debt(self, story, found: _Month) -> list:
        """All of it is for a month that was not paid in full."""
        says, amount, ledger = self.says, self.amount, self.ledger
        if says.month:
            return []                                                   # then that is the month, see _whole_rent
        named, before = says.debt or says.perhaps_debt, add_months(month_start(self.day), 1)
        lacking = self._lacks(story, found.start)
        if amount == lacking and not named:
            return []                                                   # the rent of the month, as every month
        same = [entry for entry in ledger.missing(story.id, before) if entry[2] == amount]
        overdue = [entry for entry in same if (to_date(self.day) - to_date(entry[1])).days > FIRST_DAYS]
        same = overdue or same
        debt = same[0] if same else ledger.debt(story.id, before, amount) if named and (not says.rent or amount < lacking) else None
        if debt:
            owing, earlier, lacks = debt[:3]
            sure = says.debt and not says.rent and len(overdue) == 1 and ledger.from_the_start(story.id) and not ledger.guessed(story.id)
            return [self._way(story, f'Rückstand {short(earlier)}', [self._rent_line(
                self.ctx.lease_by_id[owing], earlier, amount, f'Miete {short(earlier)} (Rückstand)')],
                (40 if says.rent else 45) if named and same else 25 if not same else 30 if found.points else 10,
                [f'in {short(earlier)} fehlt genau dieser Betrag' if same else f'in {short(earlier)} fehlen noch {fmt(lacks)}'], sure, 'o',
                fits=bool(same))]
        if says.debt and not says.rent and not debt:
            lease = min(story.leases, key=lambda one: self._days_off(one, self.day))
            return [self._way(story, 'Mietrückstand', [self._line(lease, leases.WHOLE_RENT, amount, 'Mietrückstand')], 15,
                              ['es ist kein Monat bekannt, in dem so viel fehlt'], False, 'o')]
        return []

    # deposit, statement, money that goes back

    def _whole_deposit(self, story, bonus: int, reasons: list, back: bool = False, at_most: int = 99):
        """All of it is deposit: for the lease that starts about now, or when it is paid back for the one that ended."""
        def distance(lease):
            return abs((to_date((lease['EndDate'] if back else None) or lease['StartDate']) - to_date(self.day)).days)
        begun = [lease for lease in story.leases if (to_date(lease['StartDate']) - to_date(self.day)).days <= BEFORE_START]
        lease = min([lease for lease in begun if lease['EndDate']] if back and begun[0]['EndDate'] else begun or story.leases, key=distance)
        near = distance(lease)
        way = self._way(story, 'Kaution', [self._line(lease, 'KAUTION', self.amount, 'Kaution')],
                        bonus + (3 if near <= 31 else 2 if near <= 92 else 1 if near <= 183 else 0), reasons, True, 'k')
        if way:
            way.score = min(way.score, at_most)
        return way

    def _deposit(self, story) -> list:
        """The purpose names the deposit and no rent."""
        whole = self._whole_deposit(story, 30, ['Verwendungszweck nennt die Kaution'])
        if whole is None:
            return []
        lease = self.ctx.lease_by_id[whole.lines[0]['LeaseID']]
        still_open = self.ledger.open_deposit(lease['ID'])
        if lease['DepositCents']:
            if self.amount == still_open:
                whole.reasons.append('damit ist die Kaution vollständig')
            elif self.amount > still_open:
                whole.doubt(f'von der Kaution sind nur {fmt(still_open)} nicht gebucht')
            elif self.says.last_part:
                whole.doubt(f'laut Verwendungszweck die letzte Rate; danach fehlen aber noch {fmt(still_open - self.amount)}')
        elif any(self.ledger.open_deposit(other['ID']) for one in self.stories for other in one.leases):
            whole.details['raw'] -= 20                                  # the deposit is agreed in another lease of theirs
            whole.doubt('in diesem Mietvertrag ist keine Kaution vereinbart')
        # so many write "Kaution" for a transfer that has the rent in it as well, or that is the rent
        month = self._month_of(story)
        split = self._with_rest(story, month, only='d')
        rest = split[0].lines[-1]['AmountCents'] if split else 0
        if split and self.amount not in (still_open, lease['DepositCents']) \
                and (split[0].details['Fits'] or _roundness(rest) >= _roundness(self.amount)):
            whole.doubt('so viel wie eine Miete und eine Rate der Kaution')
        if not month.points and self._lacks(story, month.start) and any(rent.cents == self.amount for rent in self._rents(story, month.start)):
            whole.doubt(f'so viel wie die Miete für {short(month.start)}, und die ist noch nicht gebucht')
            split += self._whole_rent(story, replace(month, points=20))
        return [whole] + split

    def _statement(self, story, called_so: bool = True) -> list:
        """The purpose speaks of the result of a statement: of the year it names, or of the last one."""
        out, says = [], self.says
        bonus, why = (25, 'Verwendungszweck nennt eine Abrechnung') if called_so \
            else (15, 'Verwendungszweck nennt Nebenkosten, und an der Miete fehlt nichts')
        if says.rent and self.amount > 0:
            month = self._month_of(story)
            out += self._with_rest(story, month, only='b')
            out += [way for way in self._whole_rent(story, replace(month, against=(*month.against, why))) if way and way.details['Fits']]
        year = re.search(r'(?<![0-9])20[0-9]{2}(?![0-9])', self.tx['Purpose'] or '')
        year = year.group() if year else str(int(self.day[:4]) - 1)
        theirs = [lease for lease in story.leases if lease['StartDate'][:4] <= year <= (lease['EndDate'] or '9999')[:4]]
        alone = called_so and not out and not (says.rent and self.amount > 0)       # nothing speaks of a rent beside it
        return out + [self._settlement(story, lease, bonus, why, alone)
                      for lease in theirs or [min(story.leases, key=lambda one: self._days_off(one, self.day))]]

    def _settlement(self, story, lease, bonus: int, why: str, sure: bool):
        return self._way(story, 'Abrechnung', [self._line(lease, 'BK_ABRECHNUNG', self.amount, 'Nebenkostenabrechnung')], bonus, [why], sure, 'a')

    def _money_back(self, story) -> list:
        """Money that goes to the tenants, or a debit that came back."""
        says = self.says
        if says.deposit and not says.rent:
            return [self._whole_deposit(story, 30, ['Verwendungszweck nennt die Kaution'], back=True)]
        came = self.ledger.came_in(story.id, -self.amount, self.day, self.account)
        if says.returned:
            return self._returned(story, came)
        if says.statement:
            return self._statement(story)
        out = self._returned(story, came) if came else []               # just what came lately, and the bank does not say why it goes back
        if says.deposit:
            return out + [self._whole_deposit(story, -30, ['Verwendungszweck nennt die Kaution und die Miete'], back=True, at_most=SAFE_SCORE - 25)]
        lease = min(reversed(story.leases), key=lambda one: self._days_off(one, self.day))
        return out + [self._settlement(story, lease, -25, 'Auszahlung an den Mieter ohne erkennbaren Grund', False)]

    def _returned(self, story, came: list) -> list:
        """A rent that was collected and came back: the last payment of just this sum (``came``), or the last one with the words
        that are repeated here. Without one it is for the month that is named, or the last one that was paid, and wants a look."""
        ledger, says, month, bonus = self.ledger, self.says, self.month, 5 if 'miete' in self.says.flat else 0
        same_words = [one for one in came if one.purpose and squeeze(one.purpose) in says.flat]
        same_month = [one for one in came if says.month and one.place and one.place[1] == says.month]
        likely = same_words or same_month or came
        if likely and likely[0].place:
            last = likely[0]
            lease, month = self.ctx.lease_by_id[last.place[0]], last.place[1]
            days = (to_date(self.day) - to_date(last.day)).days
            certain = says.returned and last.sure and [one.day for one in likely].count(last.day) == 1 \
                and (days <= FIRST_DAYS or len(came) == 1) and (bool(same_words) or says.month in (None, month))
            reasons = [f"kam am {to_date(last.day).strftime('%d.%m.%Y')}"]
        else:
            months, certain, reasons = (month, add_months(month, -1), add_months(month, -2)), False, []
            month = says.month or next((start for start in months if sum(
                ledger.paid(one['ID']).get(start, 0) for one in story.leases) >= -self.amount), month)
            running = [lease for lease in story.leases if ledger.due(lease['ID'], month)]
            lease = max(running, key=lambda one: ledger.paid(one['ID']).get(month, 0), default=None) \
                or min(story.leases, key=lambda one: self._days_off(one, month))
        due = ledger.due(lease['ID'], month)
        fits = due == -self.amount
        why = f'im {short(month)} ist keine Miete fällig' if not due else 'Betrag entspricht der Sollmiete' if fits \
            else f'Betrag weicht vom Soll ab ({fmt(due)})'
        return [self._way(story, f'Rückbuchung Miete {short(month)}', [self._rent_line(lease, month, self.amount)],
                          bonus + (40 if fits else 0 if due else -30),
                          [why, *(['Rückgabe einer Lastschrift'] if says.returned else []), *reasons], fits and certain,
                          fits=fits, month=_Month(month), only_rent=True)]         # not "known": what came before counts first

    # several leases

    def _together(self) -> list:
        """One transfer for several leases of a tenant - flat and garage. Offered when their rents add up to the
        cent. Leases belong together only when somebody is a tenant in all of them."""
        says, found = self.says, []
        if self.amount < 0 or says.deposit and not says.rent or says.statement:
            return []
        entries, months = [], {story.id: self._month_of(story) for story in self.stories} if len(self.stories) > 1 else {}
        for story in self.stories if months else ():
            lacking = self.ledger.open_in(story.id, months[story.id].start)
            parts = [(self.ctx.lease_by_id[each], cents) for each, cents in lacking]
            if parts:
                entries.append((story, parts, sum(cents for _, cents in parts)))
        for size in range(2, min(len(entries), 5) + 1):
            for group in itertools.combinations(entries[:5], size):
                people = [set.union(*(lease['TenantIDs'] for lease, _ in parts)) for _, parts, _ in group]
                if set.intersection(*people) and sum(cents for *_, cents in group) == self.amount \
                        and len({months[story.id].start for story, *_ in group}) == 1:
                    found.append(group)
        out = []
        for group in found[:2]:
            known, month = [story.who(parts[0][0]) for story, parts, _ in group], months[group[0][0].id].start
            against = list(dict.fromkeys(reason for story, *_ in group for reason in months[story.id].against))
            settled = not any(cents < self._due(story, month) and self.ledger.guessed(story.id) for story, _, cents in group)
            way = self._way(group[0][0], f'Miete {short(month)}',
                            [self._rent_line(lease, month, cents) for _, parts, _ in group for lease, cents in parts],
                            min(one.score for one in known) + 45 - known[0].score,
                            [f'Betrag entspricht der Summe von {len(group)} Mieten'] + against,
                            len(found) == 1 and settled and not against and not any(one.doubt for one in known)
                            and not (says.deposit or says.debt or says.perhaps_debt or says.more_months), fits=True, month=months[group[0][0].id])
            if way:
                way.details['Story'] = frozenset(story.id for story, *_ in group)
                out.append(way)
        return out

    # which one is it

    def _weigh(self, out: list) -> None:
        """Compare the ways with each other: what fits two tenants about equally well is safe for neither.

        Compared before the cap at 99, so that a matching amount still tells two leases of one tenant apart."""
        meant = [way.details['raw'] for way in out if not way.details['Elsewhere'] and (way.details['Fits'] or way.details['Named'])]
        for way in out if meant else ():
            if way.details['Elsewhere']:
                # somebody pays for others, says so, and the sum is theirs to the cent: then it is theirs
                way.details['raw'] = min(way.details['raw'] - 40, max(meant) - 1)
                way.score = max(1, min(way.score, way.details['raw'], SAFE_SCORE - 5))
                way.reasons += [ELSEWHERE] if ELSEWHERE not in way.reasons else []
        for way in [way for way in out if way.safe]:
            for other in out:
                if other is way:
                    continue
                if other.details['Story'] != way.details['Story']:
                    if other.details['raw'] > way.details['raw'] - AMBIGUOUS:
                        way.doubt('mehrere Mietverträge passen ähnlich gut')
                elif other.safe and [(one['LeaseID'], one['CostTypeID'], one['PeriodFrom'], one['AmountCents']) for one in other.lines] \
                        != [(one['LeaseID'], one['CostTypeID'], one['PeriodFrom'], one['AmountCents']) for one in way.lines]:
                    way.doubt('mehrere Erklärungen passen')
                    other.doubt('mehrere Erklärungen passen')


def ways_to_book(ctx, tx) -> list:
    """The ways a payment from or to a tenant can be booked, best first; empty when it is nobody's."""
    return _Payment(ctx, tx).ways()
