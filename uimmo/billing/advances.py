# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The advance payment that follows from a statement, from the proposal to the rent of the lease.

A statement tells what a flat costs, and each time it does the advance should follow. :func:`advise` works out for every tenant
who stays what their costs come to in a month. What the user takes of it (:func:`choose`) stands in the letters, and with the
statement finished it is the rent of the lease from that day on (:func:`enter`), with the letter as its paper. Opening the
statement again takes both back (:func:`take_back`).

What is proposed is the costs of the statement by the month, in whole euros and with nothing on top. Who was there for a part of
the time gets the amount of all of it. Where heating has an advance of its own, each of the two follows its own costs. The box is
ticked only where the difference is worth a letter and nothing speaks against it - and no letter says anything the user has not
put there.
"""
import datetime
import json
import math
from dataclasses import dataclass, field
from fractions import Fraction

from .. import leases, money, rent_changes, suggest
from ..errors import ValidationError
from ..rent_changes import ADVANCES, HEATING, NAMES, OPERATING, WHOLE
from ..util import add_months, days_inclusive, fmt_date, month_end, month_start, overlap, to_date
from .letter import due_days

HEATING_COSTS = frozenset({4, 5, 6})    # numbers in section 2 of the BetrKV: heating, hot water, both from one plant
LEAST, PERCENT = 200, 3                 # cents and percent: who pays so little too much or too little needs no letter
MUCH = 2000                             # cents: more than half as much again, and this on top, is worth a look
ENOUGH = 183                            # days a tenant has to have been there for their costs to speak for a year
SOON = 3                                # months after the day in which a lease that ends needs no new advance
AHEAD = 12                              # months the user can choose the first day from

FITS = 'Die bisherige Vorauszahlung passt.'
MORE = 'Das ist viel mehr als bisher. Stehen in der Abrechnung Kosten, die nicht jedes Jahr kommen?'
LESS = 'Das ist viel weniger als bisher. Fehlen in der Abrechnung noch Kosten?'
OPEN_RENT = 'Im Mietvertrag ist noch offen, ob die Miete angepasst wurde.'
NOT_AGREED = 'Im Mietvertrag steht keine Vorauszahlung.'
#: the part that has an advance and no costs -> what is said about it
_WITHOUT_COSTS = {
    HEATING: 'In der Abrechnung stehen keine Heizkosten, im Mietvertrag aber eine Vorauszahlung dafür.',
    OPERATING: 'In der Abrechnung stehen nur Heizkosten, im Mietvertrag aber auch eine Vorauszahlung für Betriebskosten.'}
_AMOUNTS = (*WHOLE, 'Persons')


@dataclass
class Outlook:
    """The advance of one tenant as a statement sees it. Rents are rows of ``LeaseTerms``, a part is a column of them."""
    row: dict                   # of settlement.compute
    day: str                    # the first day of the new advance
    before: dict                # the rent until then
    planned: dict               # the rent the lease has for that day: the same, unless one is entered for it
    later: list                 # the rents that begin after that day
    parts: list                 # the advances that are agreed
    costs: dict                 # part -> what it costs in a month by the statement, in cents
    per_month: int              # the same for all costs
    proposed: dict = None       # part -> cents, None where the statement does not tell
    chosen: dict = None         # part -> cents as the letter is to say it, None where it says nothing
    by_hand: bool = False       # the user has entered another advance for that day already
    ticked: bool = False        # what the box shows: the choice of the user, before that a proposal
    notes: list = field(default_factory=list)       # worth knowing
    doubts: list = field(default_factory=list)      # worth a look before it is taken

    @property
    def lease_id(self) -> int:
        return self.row['lease']['ID']

    @property
    def after(self) -> dict:
        """The amounts and the persons of the rent from that day on."""
        return {**{name: self.planned[name] for name in _AMOUNTS}, **(self.chosen or {})}

    @property
    def is_news(self) -> bool:
        """Does the letter have something to say? The amount there is anyway needs no word."""
        return self.chosen is not None and any(self.after[part] != rent[part] for rent in (self.before, self.planned) for part in ADVANCES)

    @property
    def lines(self) -> list:
        """``[(name, cents before, cents after)]`` of the parts of the rent, for the letter."""
        return [(NAMES[name], self.before[name], self.after[name]) for name in WHOLE if self.before[name] or self.after[name]]

    @property
    def followers(self) -> list:
        """The later rents that were entered with the advance of today and are to have the new one."""
        same = []
        for rent in self.later:
            if any(rent[part] != self.planned[part] for part in ADVANCES):
                break
            same.append(rent)
        return same


# ── what a month costs ───────────────────────────────────────────────────────

def _half_up(value: Fraction) -> int:
    return math.floor(value + Fraction(1, 2))


def _months(first, last) -> Fraction:
    """How many months a time has. One that is not there as a whole counts by its days."""
    total, month = Fraction(0), month_start(first)
    while month <= to_date(last).isoformat():
        total += Fraction(days_inclusive(*overlap(first, last, month, month_end(month))), days_inclusive(month, month_end(month)))
        month = add_months(month, 1)
    return total


def _by_month(computed: dict, row: dict, cents: int) -> Fraction:
    """What costs of a tenant come to in a month. Who was there for a part of the time only is counted as if it had been all
    of it, so the same flat has the same amount for whoever lives there."""
    return Fraction(cents * computed['period_days'], row['slot'].days) / _months(computed['first'], computed['last'])


def per_month(computed: dict, row: dict) -> int:
    return _half_up(_by_month(computed, row, row['cost_cents']))


# ── the outlook of a tenant ──────────────────────────────────────────────────

def first_day(db, today: str) -> str:
    """The day a new advance begins on if nobody says otherwise: the first of a month as soon as the rest of the statement is
    due. So a tenant has as long to change a standing order as to pay."""
    due = to_date(today) + datetime.timedelta(days=min(max(due_days(db), 1), 335))
    return due.isoformat() if due.day == 1 else add_months(due, 1)


def days(today: str) -> list:
    """The first days to choose from."""
    return [add_months(today, number) for number in range(1, AHEAD + 1)]


def outlook(db, computed: dict, row: dict, day: str):
    """The advance of one tenant from ``day`` on, None where there is none to speak of: the owner, an empty flat, a flat without
    costs, a tenant who has left by then."""
    lease = row['lease']
    if not lease or row['own_use'] or row['cost_cents'] <= 0 or (lease['EndDate'] or day) < day:
        return None
    rents = leases.terms(db, lease['ID'])
    if not rents:
        return None
    before = ([rent for rent in rents if rent['ValidFrom'] < day] or rents[:1])[-1]
    planned = next((rent for rent in rents if rent['ValidFrom'] == day), before)
    parts = [part for part in ADVANCES if planned[part]]
    shares = {part: row['cost_cents'] for part in parts}
    if len(parts) > 1:
        shares[HEATING] = sum(line['share'].cents for line in row['lines'] if line['item']['BetrKVNo'] in HEATING_COSTS)
        shares[OPERATING] -= shares[HEATING]
    exact = {part: _by_month(computed, row, cents) for part, cents in shares.items()}
    found = Outlook(row, day, before, planned, [rent for rent in rents if rent['ValidFrom'] > day], parts,
                    {part: _half_up(cents) for part, cents in exact.items()}, per_month(computed, row))
    found.by_hand = any(planned[part] != before[part] for part in ADVANCES) and not rent_changes.is_our_letter(db, planned['DocumentID'])
    if found.by_hand:
        found.proposed = {part: planned[part] for part in parts}
    elif parts and all(cents > 0 for cents in exact.values()):
        euros = money.allocate(_half_up(sum(exact.values()) / 100), list(exact.values()))
        found.proposed = {part: 100 * euro for part, euro in zip(exact, euros)} if any(euros) else None
    stored = db.one('SELECT * FROM SettlementAdvances WHERE SettlementID = ? AND LeaseID = ?', (computed['settlement']['ID'], lease['ID']))
    if stored:
        typed = {part: stored[part] for part in parts if stored[part] is not None}
        found.chosen = {**{part: planned[part] for part in parts}, **typed} if typed else found.proposed
    return found


def in_letter(db, computed: dict, row: dict):
    """The new advance the letter to a tenant names, None if it names none."""
    day = computed['settlement']['NewAdvanceFrom']
    found = outlook(db, computed, row, day) if day else None
    return found if found and found.is_news else None


def letters(computed: dict) -> tuple:
    """``(how many letters of a draft name a new advance, from which day on)``, the day None where none does."""
    count = sum(1 for row in computed['rows'] if row['new_advance'])
    return count, computed['settlement']['NewAdvanceFrom'] if count else None


def _judge(computed: dict, found: Outlook, ctx) -> bool:
    """Say what is worth a look before the advance of a tenant is taken, and whether it is proposed."""
    now = sum(found.planned[part] for part in ADVANCES)
    if not found.parts:
        found.doubts.append(NOT_AGREED)
        return False
    if found.by_hand:
        if found.chosen in (None, found.proposed):
            found.notes.append('So steht es ab diesem Tag schon im Mietvertrag.')
        else:
            found.doubts.append(f'Im Mietvertrag stehen ab diesem Tag bisher {money.fmt(now)}.')
        return True
    empty = next((part for part in found.parts if found.costs[part] <= 0), None)
    if empty:
        found.doubts.append(_WITHOUT_COSTS[empty])
        return False
    new, there = sum((found.proposed or {}).values()), found.row['slot'].days
    fits = 100 * abs(new - now) < max(100 * LEAST, PERCENT * now)
    if fits:
        found.notes.append(FITS)
    elif 2 * new > 3 * now + 2 * MUCH:
        found.doubts.append(MORE)
    elif 3 * new < 2 * now:
        found.doubts.append(LESS)
    if there < computed['period_days']:
        (found.doubts if there < ENOUGH else found.notes).append(f'Hochgerechnet aus {there} Tagen.')
    end = found.row['lease']['EndDate']
    if end and end < add_months(found.day, SOON):
        found.doubts.append(f'Das Mietverhältnis endet am {fmt_date(end)}.')
    same, other = found.followers, found.later[len(found.followers):]
    if same:
        since = fmt_date(same[0]['ValidFrom'])
        found.notes.append(f'Gilt auch für die Miethöhe ab {since}.' if len(same) == 1 else f'Gilt auch für die {len(same)} Miethöhen ab {since}.')
    if other:
        found.doubts.append(f"Ab {fmt_date(other[0]['ValidFrom'])} steht im Mietvertrag schon eine andere Vorauszahlung: "
                            f'{money.fmt(sum(other[0][part] for part in ADVANCES))}.')
    if rent_changes.proposals(ctx.db, found.lease_id, suggest.plan(ctx.db, found.lease_id, ctx)[1]):
        found.doubts.append(OPEN_RENT)
    return not fits and not found.doubts


def _about_the_statement(db, computed: dict, today: str) -> list:
    """What speaks against a new advance by this statement at all."""
    current, out = computed['settlement'], []
    if db.one('SELECT 1 FROM Settlements WHERE PropertyID = ? AND PeriodTo > ? AND PeriodTo < ?', (current['PropertyID'], current['PeriodTo'], today)):
        out.append('Für dieses Objekt gibt es schon eine Abrechnung über einen späteren Zeitraum.')
    elif add_months(current['PeriodTo'], 13) <= today:
        out.append('Der Abrechnungszeitraum ist seit mehr als einem Jahr vorbei.')
    if _months(computed['first'], computed['last']) < 12:
        out.append('Die Abrechnung umfasst kein ganzes Jahr.')
    return out


def advise(db, computed: dict, today: str) -> tuple:
    """``(outlooks, reasons)`` for a draft: the advance of every tenant who stays, ticked where the user has taken it or, as long
    as they have not decided, where it is proposed; and what about the statement itself speaks against new ones."""
    day = computed['settlement']['NewAdvanceFrom']
    is_decided, reasons = bool(day), _about_the_statement(db, computed, today)
    found = [each for each in (outlook(db, computed, row, day if day and day > today else first_day(db, today)) for row in computed['rows']) if each]
    ctx = suggest.Context(db) if found else None
    for each in found:
        is_proposed = _judge(computed, each, ctx)
        each.ticked = each.chosen is not None if is_decided else is_proposed and not reasons
    return found, reasons


# ── into the letters ─────────────────────────────────────────────────────────

def choose(db, computed: dict, day: str, wanted: dict, today: str = None) -> int:
    """Store what the letters of a draft are to say: from ``day`` on the advances in ``wanted``, lease ID -> {part: cents} or None for
    what is proposed for that day; nothing for everybody else. What is proposed is not kept as a number and follows the costs as
    long as they change. Returns how many letters have something to say."""
    current = computed['settlement']
    if current['Status'] != 'draft':
        raise ValidationError('Die Abrechnung ist abgeschlossen. Zum Ändern muss sie wieder geöffnet werden.')
    first = to_date(day)
    if first is None or first.day != 1:
        raise ValidationError('Bitte den Ersten eines Monats wählen: Eine Miete gilt für ganze Monate.')
    if day <= (today or datetime.date.today().isoformat()):
        raise ValidationError('Die neue Vorauszahlung kann erst nach dem heutigen Tag beginnen.')
    offered = {each.lease_id: each for each in (outlook(db, computed, row, day) for row in computed['rows']) if each}
    rows, news = [], 0
    for lease_id, amounts in wanted.items():
        found = offered.get(lease_id)
        if found is None:
            raise ValidationError('Eine gewählte Vorauszahlung gehört nicht zu dieser Abrechnung. Bitte die Seite neu laden.')
        amounts = found.proposed or {} if amounts is None else amounts
        for part, cents in amounts.items():
            if part not in found.parts:
                raise ValidationError(f"{found.row['tenants']}: Im Mietvertrag steht keine {NAMES[part]}.")
            if cents < 0:
                raise ValidationError(f"{found.row['tenants']}: Eine Vorauszahlung ist nicht negativ.")
        if set(amounts) != set(found.parts) or not sum(amounts.values()):
            raise ValidationError(f"{found.row['tenants']}: Für die neue Vorauszahlung fehlt der Betrag.")
        found.chosen = amounts
        news += found.is_news
        rows.append({'SettlementID': current['ID'], 'LeaseID': lease_id, **({} if amounts == found.proposed else amounts)})
    with db.tx():
        _forget(db, current['ID'])
        for row in rows:
            db.insert('SettlementAdvances', row)
        db.update('Settlements', current['ID'], {'NewAdvanceFrom': day})
        db.log('update', 'Settlements', current['ID'], f'Neue Vorauszahlungen: {news}')
    return news


def _forget(db, settlement_id) -> None:
    db.execute('DELETE FROM SettlementAdvances WHERE SettlementID = ?', (settlement_id,))
    db.update('Settlements', settlement_id, {'NewAdvanceFrom': None})


# ── into the leases, and out again ───────────────────────────────────────────

def _put(db, lease_id: int, rent: dict, values: dict) -> dict:
    """Store a rent of a lease, a new one or one that is there, and return what :func:`take_back` needs to know."""
    was = {name: rent[name] for name in (*ADVANCES, 'DocumentID') if name in values} if rent else None
    term_id = leases.save_term(db, lease_id, rent['ID'] if rent else None, values)
    return {'id': term_id, 'was': was, 'now': {name: value for name, value in values.items() if name != 'DocumentID'}}


def enter(db, found: Outlook, document_id: int) -> dict:
    """Make the advance a letter names the rent of its lease. A rent that begins on the same day stays one and keeps its paper;
    later ones that were entered with the old advance get the new one. Returns what the statement remembers of it."""
    new, there = found.after, found.planned if found.planned['ValidFrom'] == found.day else None
    has_paper = there and there['DocumentID'] and not rent_changes.is_our_letter(db, there['DocumentID'])
    done = [_put(db, found.lease_id, there, {'ValidFrom': found.day, **new, 'DocumentID': there['DocumentID'] if has_paper else document_id})]
    for rent in found.followers:
        done.append(_put(db, found.lease_id, rent, {
            'ValidFrom': rent['ValidFrom'], **{name: rent[name] for name in _AMOUNTS}, **{part: new[part] for part in ADVANCES}}))
    return {'lease': found.lease_id, 'unit': found.row['unit']['Abbreviation'], 'tenants': found.row['tenants'],
            'before': {name: found.before[name] for name in WHOLE}, 'after': {name: new[name] for name in WHOLE}, 'terms': done}


def entered(settlement) -> list:
    """What the letters of a finished statement made of the advances, as :func:`enter` returned it."""
    return json.loads(settlement['Snapshot'] or '{}').get('new_advances', []) if settlement['Status'] == 'final' else []


def take_back(db, settlement, today: str = None) -> dict:
    """Take the rents out of the leases again that the letters of a finished statement put there, before it is opened or deleted.

    ``{'taken', 'kept', 'holds'}``: for how many leases that was done; how many have been changed by hand since and stay; and
    whether the day has come. Then the tenants pay the new advance already and all of it stays: what is decided next starts
    from there."""
    out = {'taken': 0, 'kept': 0, 'holds': False}
    changes = entered(settlement)
    if changes and settlement['NewAdvanceFrom'] <= (today or datetime.date.today().isoformat()):
        _forget(db, settlement['ID'])
        return {**out, 'holds': True}
    for change in changes:
        found = [(term, db.get('LeaseTerms', term['id'])) for term in change['terms']]
        as_it_was = [term for term, rent in found if rent and all(rent[name] == value for name, value in term['now'].items())]
        for term in as_it_was:
            was = term['was']
            if was is None:
                leases.delete_term(db, term['id'])
                continue
            if was.get('DocumentID') and not db.get('Documents', was['DocumentID']):
                was['DocumentID'] = None                    # that paper is gone as well by now
            db.update('LeaseTerms', term['id'], was)
        if any(rent for _, rent in found):
            out['taken' if len(as_it_was) == sum(1 for _, rent in found if rent) else 'kept'] += 1
    return out
