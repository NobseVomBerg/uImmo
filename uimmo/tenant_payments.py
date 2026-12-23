# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""What a payment of a tenant is for. Asked by :mod:`uimmo.suggest`; nothing here books anything.

First, *whose* it is (:func:`recognise`). The bank account says so, or the name of the payer - one of the
tenants is enough, and a former name under "Suchbegriffe" counts like the present one -, a document of the
lease the payment hangs on, or the purpose.

Then, *what for* (:class:`_Payment`). Leases of the same tenants that follow each other are one story
(:class:`uimmo.tenancies.Ledger`), and the month paid for says which of them is meant. What comes on top of a
rent is an instalment of the deposit, a part of an old debt or the result of a statement: what the purpose
names, as far as the accounts bear it out, or what the same sum was the last time.

A way to book a payment is rated safe only when every cent of it is explained.
"""
import itertools
import re
from dataclasses import dataclass

from . import leases
from .money import fmt, parse_or_none
from .suggestion import SAFE_SCORE, Suggestion, line
from .util import MONTHS, add_months, clean_iban, fold, month_end, month_start, squeeze, to_date, tokens

# words that say "rent" and nothing else ("Mietkaution", "Mieter" and "Mietende" do not); the last ones are slips of the pen
RENT_WORDS = frozenset('miete mieten kaltmiete warmmiete gesamtmiete monatsmiete mietzahlung mete mite meite mitee mieet mietee'.split())
DEPOSIT = ('kaution', 'mietsicherheit')
# the result of a statement: likely with one of the first words, for certain when one of the others is named as well
STATEMENT = ('nachzahlung', 'abrechnung', 'guthaben', 'erstattung')
COSTS = ('abrechnung', 'nebenkosten', 'betriebskosten', 'heizkosten')
# a direct debit that came back, as banks write it (folded, without spaces)
RETURNED = ('ruecklast', 'lastschriftrueckgabe', 'rueckgabelastschrift', 'rueckbelastung', 'nichteinloesung',
            'mangelsdeckung', 'retoure')

_MONTH_YEAR = re.compile(r'(?<![0-9.])(0?[1-9]|1[0-2]) ?[./-] ?(20[0-9]{2})(?![0-9])')
_FOLDED_MONTHS = {fold(name): number for name, number in MONTHS.items()}
_SEPARATOR = re.compile(r'[+,;&/|]|\bund\b|\bplus\b', re.IGNORECASE)
_REST = re.compile(r'\b(?:rest|restliche|offene|ausstehende|fehlende|rueckstaendige) ?miete\b|\bmiete rest\b')
_CENTS = r'(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+)(?:,[0-9]{2})?'
_AMOUNT = re.compile(rf'(?<![\w.,/-])({_CENTS}) ?(?:€|euro?\b|e\b)|(?:€|\beuro?) ?({_CENTS})(?![\w,.])', re.IGNORECASE)

BEFORE_START, AFTER_END = 45, 200       # days a tenant may pay before the lease starts and after it ended
AMBIGUOUS = 15                          # points two explanations have to be apart to be told apart


def short(month: str) -> str:
    return to_date(month).strftime('%m/%Y')


# ── what the purpose says ────────────────────────────────────────────────────

def named_month(tx):
    """First day of the month the purpose of a payment names, or None."""
    day, purpose = to_date(tx['BookingDate']), tx['Purpose'] or ''
    named = _MONTH_YEAR.search(purpose)
    if named:
        return f'{named.group(2)}-{int(named.group(1)):02d}-01'
    words = fold(purpose).split()
    for position, word in enumerate(words):
        if word in _FOLDED_MONTHS:
            year = day.year
            if position + 1 < len(words) and re.fullmatch(r'20[0-9]{2}', words[position + 1]):
                year = int(words[position + 1])
            elif _FOLDED_MONTHS[word] == 1 and day.month == 12:
                year += 1                      # "Miete Januar", paid in December
            elif _FOLDED_MONTHS[word] == 12 and day.month == 1:
                year -= 1
            return f'{year}-{_FOLDED_MONTHS[word]:02d}-01'
    return None


def usual_month(day: str) -> str:
    """First day of the month a rent paid on ``day`` is for when nothing else is said: that of the day, or the
    next one for a payment in the last days of a month."""
    start = month_start(day)
    return add_months(start, 1) if to_date(day).day >= 25 else start


class _Purpose:
    """The purpose of a payment. Banks break words anywhere, so most is looked for without the spaces."""

    def __init__(self, tx):
        text = tx['Purpose'] or ''
        self.flat, self.words, self.tokens = squeeze(text), set(fold(text).split()), tokens(text)
        self.month = named_month(tx)
        self.rent = bool(self.words & RENT_WORDS)
        self.deposit = any(word in self.flat for word in DEPOSIT)
        self.last_part = self.deposit and any(word in self.flat for word in ('letzte', 'restkaution', 'kautionrest'))
        costs = any(word in self.flat for word in COSTS)
        parts = _SEPARATOR.split(text)          # "Kaution Rest + Miete" speaks of no rest of a rent
        self.debt = any('mietschuld' in squeeze(part) or 'mietrueckst' in squeeze(part) or _REST.search(fold(part)) for part in parts) \
            or not costs and any(word in self.flat for word in ('mietnachzahl', 'rueckstand', 'rueckstaend'))
        # "Miete Nachzahlung" may be either: the rest of a rent or the result of a statement
        self.perhaps_debt = not self.debt and not costs and self.rent and 'nachzahl' in self.flat
        self.statement = any(word in self.flat for word in STATEMENT) and (costs or not (self.debt or self.perhaps_debt))
        self.returned = tx['AmountCents'] < 0 and any(word in self.flat for word in RETURNED)
        self.amounts = {parse_or_none(first or second) for first, second in _AMOUNT.findall(text)}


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


def _in_time(ledger, lease, day) -> bool:
    """Can somebody pay for a lease on this day? One that was followed by another stays open as long as that does."""
    end = to_date(ledger.leases[ledger.chain(lease['ID'])[-1]]['EndDate'])
    return (to_date(lease['StartDate']) - day).days <= BEFORE_START and (end is None or (day - end).days <= AFTER_END)


def _people(ctx, found: set, words: set) -> tuple:
    """The IDs of the tenants whose name is among the words ``found``, and of those who are there with their first name as well."""
    people = ctx.tenants
    some = {key for word in found for key in ctx.tenants_by_word.get(word, ()) if any(name <= found for name in people[key]['Names'])}
    return some, {key for key in some if not people[key]['FirstNames'] or people[key]['FirstNames'] & words}


def recognise(ctx, tx, says: _Purpose = None) -> dict:
    """The leases a payment may be for: ``{lease ID: _Known}``."""
    says = says or _Purpose(tx)
    day, iban = to_date(tx['BookingDate']), clean_iban(tx['CounterpartyIBAN'])
    payer = set(fold(tx['CounterpartyName']).split())
    paying, paying_in_full = _people(ctx, tokens(tx['CounterpartyName']), payer)
    named, named_in_full = _people(ctx, says.tokens, says.words)
    # whom the purpose speaks of; "Miete Mai" does not speak of a tenant called Mai
    meant = named_in_full or _people(ctx, says.tokens - set(_FOLDED_MONTHS), says.words)[0]
    linked = {each for lease_id in ctx.linked_leases.get(tx['ID'], ()) for each in ctx.ledger.chain(lease_id)}
    referred = {lease_id for reference, lease_id in ctx.references if reference in says.flat}
    same_account = ctx.same_account.get(iban, set())
    possible = linked.union(referred, same_account, ctx.leases_by_iban.get(iban, ()), *(ctx.leases_of[person] for person in paying | named))
    out = {}
    for lease in ctx.leases if possible else ():
        if lease['ID'] not in possible or lease['IsOwnUse'] or not _in_time(ctx.ledger, lease, day):
            continue
        mine, score, reasons, doubt = lease['TenantIDs'], 0, [], ''
        if lease['ID'] in linked:
            score = 60
            reasons.append('mit einem Dokument des Mietvertrags verknüpft')
        if iban in lease['Ibans']:
            score = max(score, 55)
            reasons.append('Bankverbindung des Mieters')
        elif iban in lease['RuleIbans']:
            score = max(score, 50)
            reasons.append('von diesem Konto wurde für den Mietvertrag schon gezahlt')
        if paying & mine and (paying_in_full & mine or not paying_in_full - mine):
            if not reasons and paying - mine and not paying_in_full & mine:
                # "J. Müller" may be Jan or Jana: without a known account nothing decides
                doubt = 'mehrere Mieter mit diesem Namen'
            score += 40
            reasons.append('Name des Mieters')
        elif named_in_full & mine or named & mine and not paying & mine:
            # "Miete Müller" from Jan Müller speaks of the payer, "Miete Jana Müller" does not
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
        out[lease['ID']] = _Known(score, reasons, doubt, elsewhere=bool(meant) and not meant & mine)
    return out


# ── what it is for ───────────────────────────────────────────────────────────

class _Story:
    """The leases of the same tenants that follow each other, and why the payment may be theirs."""

    def __init__(self, ctx, chain, known):
        self.leases = [ctx.lease_by_id[lease_id] for lease_id in chain]
        self.id, self.known = chain[0], known
        self.best = max(known.values(), key=lambda one: one.score)
        self.elsewhere = all(one.elsewhere for one in known.values())

    def who(self, lease) -> _Known:
        return self.known.get(lease['ID'], self.best)


@dataclass
class _Rent:
    """What the tenants may take for the rent of a month: ``parts`` are ``[(lease, cents)]``."""
    cents: int
    parts: list
    whose: dict = None                  # not to the cent what is due, but the rent of this lease for a whole month
    note: str = ''


def _roundness(cents: int) -> int:
    """People agree on 50 or 200 a month and not on 182,10."""
    return next((points for points, step in ((4, 10000), (3, 5000), (2, 1000), (1, 500)) if cents % step == 0), 0)


class _Payment:
    """One payment and the accounts of the tenants it may come from."""

    def __init__(self, ctx, tx):
        self.ctx, self.tx, self.ledger = ctx, tx, ctx.ledger
        self.amount, self.day, self.says = tx['AmountCents'], tx['BookingDate'], _Purpose(tx)
        self.month = self.says.month or usual_month(self.day)
        stories = {}
        for lease_id, known in recognise(ctx, tx, self.says).items():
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
        month, notes = self._month_of(story)
        out = self._whole_rent(story, month, notes) + self._with_rest(story, month, notes) + self._old_debt(story, month, notes)
        if says.deposit:
            # "Miete und Kaution": one sum for both. That all of it is deposit is the last thing to think of
            out.append(self._whole_deposit(story, -30, ['Verwendungszweck nennt die Kaution und die Miete'], at_most=SAFE_SCORE - 25))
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
             month: str = None):
        """A suggestion; None when the stock has no cost type for one of its lines. ``fits``: the amount is
        explained to the cent, whether or not that is certain. ``month``: it is the rent of this month and nothing else."""
        if None in lines:
            return None
        ids = list(dict.fromkeys(entry['LeaseID'] for entry in lines))
        units = ' und '.join(dict.fromkeys(self.ctx.lease_by_id[each]['Abbreviation'] for each in ids))
        lease = self.ctx.lease_by_id[ids[0]]
        known = story.who(lease)
        raw = known.score + bonus
        way = Suggestion(max(1, min(99, raw)), 'lease', f"{what}: {units} – {lease['Tenants']}", known.reasons + reasons, lines,
                         key=('leases' if len(ids) > 1 else 'lease') + '-'.join(map(str, ids)) + suffix,
                         details={'raw': raw, 'Story': frozenset({story.id}), 'Fits': fits, 'Elsewhere': story.elsewhere, 'Month': month})
        if not sure:
            way.score = min(way.score, SAFE_SCORE - 1)
        if known.doubt:
            way.score = min(way.score, SAFE_SCORE - 5)
            way.reasons.append(known.doubt)
        return way

    # rent

    def _month_of(self, story) -> tuple:
        """The month a payment is for, and what speaks against it: ``(month, reasons)``.

        A month that is paid already is not paid once more: without a month in the purpose it is the next one."""
        month, ledger = self.month, self.ledger

        def due(start):
            return sum(ledger.due(lease['ID'], start) for lease in story.leases)

        if not due(month):
            following = add_months(month, 1)
            return (following, []) if not self.says.month and due(following) else (month, [])       # the lease is about to start
        lacking = sum(cents for _, cents in ledger.open_in(story.id, month))
        paid_twice = [f'für {short(month)} ist die Miete schon gebucht']
        if lacking and (self.says.month or lacking == due(month) or self.amount <= lacking or self.amount * 2 <= due(month)):
            return month, []
        if not self.says.month and self.amount * 2 > due(month):
            following = month
            for _ in range(12):
                following = add_months(following, 1)
                if ledger.open_in(story.id, following):
                    return following, paid_twice
        return month, paid_twice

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

    def _whole_rent(self, story, month: str, notes: list) -> list:
        """All of it is rent for one month."""
        says, amount, bonus = self.says, self.amount, 5 if 'miete' in self.says.flat else 0
        rents, what = self._rents(story, month), f'Miete {short(month)}'
        if not rents:
            lease = min(story.leases, key=lambda one: self._days_off(one, month))
            return [self._way(story, what, [self._rent_line(lease, month, amount)], bonus - 30,
                              [f'im {short(month)} ist keine Miete fällig'], False)]
        singles = [_Rent(cents, [(lease, cents)]) for lease, cents in rents[0].parts]
        rent = next((rent for rent in rents + singles if rent.cents == amount), None)
        out, ledger = [], self.ledger
        if rent:
            reasons = [rent.note or ('Betrag entspricht der Sollmiete' if notes or not any(
                ledger.paid(lease['ID']).get(month) for lease, _ in rent.parts) else 'Betrag entspricht dem Rest, der noch offen ist')]
            against = notes + (['Verwendungszweck nennt auch die Kaution'] if says.deposit else []) \
                + (['Verwendungszweck nennt einen Rückstand'] if (says.debt or says.perhaps_debt) and not says.month else [])
            out.append(self._way(story, what, [self._rent_line(lease, month, cents) for lease, cents in rent.parts],
                                 bonus + (20 if notes else 40), reasons + against, not rent.whose and not against, fits=True, month=month))
            if rent.whose:
                out.append(self._way(story, what, [self._rent_line(rent.whose, month, amount)], bonus, ['ohne Aufteilung'], False))
            return out
        total = rents[0].cents
        left, lines = amount, []
        for place, (lease, cents) in enumerate(rents[0].parts):        # the old flat first, all that is left to the last one
            cents = left if place == len(rents[0].parts) - 1 else min(cents, left)
            left -= cents
            lines += [self._rent_line(lease, month, cents)] if cents else []
        # the tenant is clear, the amount is not what the lease says: a short payment, a rent that changed, or
        # something that rides along. It is booked as rent all the same - but it is worth a look in every case.
        return [self._way(story, what, lines, bonus + 4 * min(amount, total) // max(amount, total) - (20 if notes else 0),
                          [f'Betrag weicht vom Soll ab ({fmt(total)})'] + notes, False)]

    @staticmethod
    def _days_off(lease, day: str) -> int:
        start, end, day = to_date(lease['StartDate']), to_date(lease['EndDate']), to_date(day)
        return (start - day).days if day < start else (day - end).days if end and day > end else 0

    def _with_rest(self, story, month: str, notes: list, only: str = '') -> list:
        """A rent and what is left of the payment, for each thing that may be the rest (``only``: this one).
        Where several sums may be the rent, the one counts that leaves the most sensible rest."""
        best = {}
        for rent in self._rents(story, month):
            rest = self.amount - rent.cents
            if rest <= 0:
                continue
            for kind, points, sure, lines, reasons, what in self._rest(story, month, rent.parts[-1][0], rest):
                if only and kind != only:
                    continue
                bonus = points + (_roundness(rest) if points > 0 else 0) + (5 if self.says.rent else 0) - (20 if notes else 0)
                way = self._way(story, f'Miete {short(month)} {what}',
                                [self._rent_line(lease, month, cents) for lease, cents in rent.parts] + lines, bonus,
                                [rent.note] * bool(rent.note) + reasons + notes, sure and not rent.whose and not notes, kind, fits=points >= 40)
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
            certain = booked or says.deposit and rest == still_open and settled
            points = (40 if certain or day else 25) if says.deposit else 40 if day and silent else -1
            out.append(('d', points, certain and silent and not (says.last_part and rest < still_open),
                        [self._line(lease, 'KAUTION', rest, 'Kaution (Rate)')], reasons, 'mit Rate der Kaution'))
        complete = ['Die Kaution ist schon vollständig gebucht'] if says.deposit and lease['DepositCents'] and not still_open else []
        # a part of an old debt
        day, booked = ledger.seen(story.id, 'arrears', rest)
        debt = ledger.debt(story.id, month, rest)
        named = says.debt or says.perhaps_debt
        if debt and (named or day or debt[2] == rest):
            owing, earlier, lacks = debt
            reasons = [f'in {short(earlier)} fehlen noch {fmt(lacks)}']
            if day:
                reasons.append(f"so aufgeteilt wie am {to_date(day).strftime('%d.%m.%Y')}")
            certain = settled and lacks >= rest and (booked or says.debt and rest in says.amounts)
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

    def _old_debt(self, story, month: str, notes: list) -> list:
        """All of it is for a month that was not paid in full."""
        says, amount, ledger = self.says, self.amount, self.ledger
        if says.month:
            return []                                                   # then that is the month, see _whole_rent
        named, before = says.debt or says.perhaps_debt, add_months(month_start(self.day), 1)
        lacking = sum(cents for _, cents in ledger.open_in(story.id, month))
        if amount == lacking and not named:
            return []                                                   # the rent of the month, as every month
        same = [entry for entry in ledger.missing(story.id, before) if entry[2] == amount]
        debt = same[0] if same else ledger.debt(story.id, before, amount) if named and (not says.rent or amount < lacking) else None
        if debt:
            owing, earlier, lacks = debt
            sure = says.debt and not says.rent and len(same) == 1 and not ledger.guessed(story.id)
            return [self._way(story, f'Rückstand {short(earlier)}', [self._rent_line(
                self.ctx.lease_by_id[owing], earlier, amount, f'Miete {short(earlier)} (Rückstand)')],
                (40 if named else 30 if notes else 10) if same else 25,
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
        # so many write "Kaution" for a transfer that has the rent in it as well
        month, notes = self._month_of(story)
        split = self._with_rest(story, month, notes, only='d')
        rest = split[0].lines[-1]['AmountCents'] if split else 0
        if split and self.amount not in (still_open, lease['DepositCents']) \
                and (split[0].details['Fits'] or _roundness(rest) >= _roundness(self.amount)):
            whole.doubt('so viel wie eine Miete und eine Rate der Kaution')
        return [whole] + split

    def _statement(self, story) -> list:
        """The purpose speaks of the result of a statement: of the year it names, or of the last one."""
        out, says, why = [], self.says, 'Verwendungszweck nennt eine Abrechnung'
        if says.rent and self.amount > 0:
            month, notes = self._month_of(story)
            out += self._with_rest(story, month, notes, only='b')
            out += [way for way in self._whole_rent(story, month, notes + [why]) if way.details['Fits']]
        year = re.search(r'(?<![0-9])20[0-9]{2}(?![0-9])', self.tx['Purpose'] or '')
        year = year.group() if year else str(int(self.day[:4]) - 1)
        theirs = [lease for lease in story.leases if lease['StartDate'][:4] <= year <= (lease['EndDate'] or '9999')[:4]]
        alone = not out                                                 # nothing speaks of a rent beside it
        return out + [self._settlement(story, lease, 25, why, alone)
                      for lease in theirs or [min(story.leases, key=lambda one: self._days_off(one, self.day))]]

    def _settlement(self, story, lease, bonus: int, why: str, sure: bool):
        return self._way(story, 'Abrechnung', [self._line(lease, 'BK_ABRECHNUNG', self.amount, 'Nebenkostenabrechnung')], bonus, [why], sure, 'a')

    def _money_back(self, story) -> list:
        """Money that goes to the tenants, or a debit that came back."""
        says = self.says
        if says.deposit:
            if not says.rent:
                return [self._whole_deposit(story, 30, ['Verwendungszweck nennt die Kaution'], back=True)]
            return [self._whole_deposit(story, -30, ['Verwendungszweck nennt die Kaution und die Miete'], back=True, at_most=SAFE_SCORE - 25)]
        if says.returned:
            return self._returned(story)
        if says.statement:
            return self._statement(story)
        lease = min(reversed(story.leases), key=lambda one: self._days_off(one, self.day))
        return [self._settlement(story, lease, -25, 'Auszahlung an den Mieter ohne erkennbaren Grund', False)]

    def _returned(self, story) -> list:
        """A rent that was collected and came back: for the last month that was paid, unless one is named."""
        ledger, month, bonus = self.ledger, self.month, 5 if 'miete' in self.says.flat else 0

        def paid(start):
            return sum(ledger.paid(lease['ID']).get(start, 0) for lease in story.leases)

        if not self.says.month:
            month = next((start for start in (month, add_months(month, -1), add_months(month, -2)) if paid(start) >= -self.amount), month)
        running = [lease for lease in story.leases if ledger.due(lease['ID'], month)]
        lease = max(running, key=lambda one: ledger.paid(one['ID']).get(month, 0), default=None) \
            or min(story.leases, key=lambda one: self._days_off(one, month))
        due = ledger.due(lease['ID'], month)
        fits = due == -self.amount
        why = f'im {short(month)} ist keine Miete fällig' if not due else 'Betrag entspricht der Sollmiete' if fits \
            else f'Betrag weicht vom Soll ab ({fmt(due)})'
        return [self._way(story, f'Rückbuchung Miete {short(month)}', [self._rent_line(lease, month, self.amount)],
                          bonus + (40 if fits else 0 if due else -30), [why, 'Rückgabe einer Lastschrift'], fits, fits=fits)]

    # several leases

    def _together(self) -> list:
        """One transfer for several leases of a tenant - flat and garage. Offered when their rents add up to the
        cent. Leases belong together only when somebody is a tenant in all of them."""
        says, found = self.says, []
        if self.amount < 0 or says.deposit and not says.rent or says.statement:
            return []
        entries = []
        for story in self.stories:
            lacking = self.ledger.open_in(story.id, self.month)
            parts = [(self.ctx.lease_by_id[each], cents) for each, cents in lacking]
            if parts:
                entries.append((story, parts, sum(cents for _, cents in parts)))
        for size in range(2, min(len(entries), 5) + 1):
            for group in itertools.combinations(entries[:5], size):
                people = [set.union(*(lease['TenantIDs'] for lease, _ in parts)) for _, parts, _ in group]
                if set.intersection(*people) and sum(cents for *_, cents in group) == self.amount:
                    found.append(group)
        out = []
        for group in found[:2]:
            known = [story.who(parts[0][0]) for story, parts, _ in group]
            way = self._way(group[0][0], f'Miete {short(self.month)}',
                            [self._rent_line(lease, self.month, cents) for _, parts, _ in group for lease, cents in parts],
                            min(one.score for one in known) + 45 - known[0].score,
                            [f'Betrag entspricht der Summe von {len(group)} Mieten'],
                            len(found) == 1 and not any(one.doubt for one in known) and not (says.deposit or says.debt), fits=True)
            way.details['Story'] = frozenset(story.id for story, *_ in group)
            out.append(way)
        return out

    # which one is it

    def _weigh(self, out: list) -> None:
        """Compare the ways with each other: what fits two tenants about equally well is safe for neither.

        Compared before the cap at 99, so that a matching amount still tells two leases of one tenant apart."""
        meant = [way.details['raw'] for way in out if not way.details['Elsewhere'] and way.details['Fits']]
        for way in out if meant else ():
            if way.details['Elsewhere']:
                # somebody pays for others, says so, and the sum is theirs to the cent: then it is theirs
                way.details['raw'] = min(way.details['raw'] - 40, max(meant) - 1)
                way.score = max(1, min(way.score, way.details['raw'], SAFE_SCORE - 5))
                way.reasons.append('Verwendungszweck nennt andere Mieter')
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
