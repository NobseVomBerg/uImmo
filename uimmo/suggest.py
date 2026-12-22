# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Suggestions for booking a bank transaction.

Nothing here books anything. ``suggest`` looks at one transaction and returns ways it could be
booked, each with a score from 0 to 99 and the reasons behind it, best first. The page shows
them; the user picks one, changes it or books by hand. Only a suggestion at or above
``SAFE_SCORE`` may be booked in bulk, and only when the user asks for that.

Where a suggestion comes from, in the order they are tried:

``lease``     money from (or to) a tenant: the bank account, the name or the lease reference
              points to a lease. The rent is one line, also when a debit comes back; one transfer
              for flat and garage is a line for each of the two leases.
``document``  an unlinked receipt with the same amount, backed by its number in the purpose,
              the bank account or the name of the sender.
``transfer``  the other side is one of the client's own accounts.
``rule``      a rule, written by hand or learned from an earlier booking.
``keyword``   a word in the purpose that belongs to a cost type, or a known supplier.
"""
import datetime
import itertools
import re
from dataclasses import dataclass, field

from . import contacts, leases, properties
from .util import MONTHS, add_months, clean_iban, fold, keyword_count, month_end, squeeze, to_date, tokens

SAFE_SCORE = 85
_MONTH_YEAR = re.compile(r'(?<![0-9.])(0?[1-9]|1[0-2]) ?[./-] ?(20[0-9]{2})(?![0-9])')
# words that say "rent" and nothing else ("Mietkaution", "Mieter" and "Mietende" do not)
RENT_WORDS = frozenset({'miete', 'mieten', 'kaltmiete', 'warmmiete', 'gesamtmiete', 'monatsmiete', 'mietzahlung'})
# a direct debit that came back, as banks write it (folded, without spaces)
RETURNED = ('ruecklast', 'lastschriftrueckgabe', 'rueckgabelastschrift', 'rueckbelastung', 'nichteinloesung',
            'mangelsdeckung', 'retoure')
# a supplier or an authority pays something back
PAID_BACK = ('gutschrift', 'guthaben', 'erstattung', 'rueckzahlung', 'ueberzahlung', 'storno')
_FOLDED_MONTHS = {fold(name): number for name, number in MONTHS.items()}


@dataclass
class Suggestion:
    score: int
    kind: str
    title: str
    reasons: list
    lines: list
    document_id: int = None
    key: str = ''
    details: dict = field(default_factory=dict)

    @property
    def safe(self) -> bool:
        return self.score >= SAFE_SCORE


class Context:
    """Everything the suggestions look up, loaded once for a page or a bulk run."""

    def __init__(self, db):
        self.db = db
        self.cost_types = [dict(r) for r in db.q('SELECT * FROM CostTypes WHERE IsActive = 1 ORDER BY SortOrder')]
        self.cost_by_code = {c['Code']: c for c in self.cost_types}
        self.cost_by_id = {c['ID']: c for c in self.cost_types}
        self.props = properties.tree(db)
        self.prop_by_id = {p['ID']: p for p in self.props}
        self.rules = [dict(r) for r in db.q('SELECT * FROM BookingRules WHERE IsActive = 1 ORDER BY HitCount DESC, ID')]
        self.own_ibans = {r['IBAN'] for r in db.q("SELECT IBAN FROM BankAccounts WHERE IBAN <> ''")}
        self.contact_by_iban = {}
        for row in db.q('SELECT b.IBAN, c.* FROM ContactBankAccounts b JOIN Contacts c ON c.ID = b.ContactID ORDER BY c.ID'):
            self.contact_by_iban.setdefault(row['IBAN'], dict(row))
        self.suppliers = [dict(r) for r in db.q('SELECT * FROM Contacts WHERE IsSupplier = 1')]
        for supplier in self.suppliers:
            supplier['Tokens'] = tokens(contacts.display_name(supplier))
            supplier['Marks'] = [squeeze(m) for m in supplier['MatchText'].split(',') if len(squeeze(m)) >= 4]
        self.leases = []
        for lease in leases.list_all(db):
            people = leases.tenants(db, lease['ID'])
            lease['TenantList'] = people
            lease['Ibans'] = {iban for person in people for iban in contacts.ibans(db, person['ID'])}
            lease['NameTokens'] = set()
            for person in people:
                lease['NameTokens'] |= tokens(person['LastName'] or person['Company'])
            # what tells two tenants of one name apart: (first names, last name) as words of any length
            lease['FullNames'] = [(set(fold(p['FirstName']).split()), set(fold(p['LastName'] or p['Company']).split()))
                                  for p in people]
            lease['RuleIbans'] = {r['MatchIBAN'] for r in self.rules if r['LeaseID'] == lease['ID'] and r['MatchIBAN']}
            self.leases.append(lease)
        self.documents = [dict(r) for r in db.q(
            "SELECT d.* FROM Documents d WHERE d.BaseType = 'voucher' AND d.AmountCents IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM DocumentLinks l WHERE l.DocumentID = d.ID AND l.EntityType = 'Transaction')")]
        self.account_property = {}
        for row in db.q("SELECT BankAccountID, COUNT(*) AS N, MIN(EntityID) AS PropertyID FROM BankAccountLinks "
                        "WHERE EntityType = 'Property' GROUP BY BankAccountID"):
            if row['N'] == 1:
                self.account_property[row['BankAccountID']] = row['PropertyID']
        tops = [p for p in self.props if not p['Depth'] and p['IsActive']]
        self.only_property = tops[0]['ID'] if len(tops) == 1 else None


# ── helpers ──────────────────────────────────────────────────────────────────

def rent_month(tx) -> str:
    """First day of the month a rent payment is for: the month the purpose names, else the
    month of the booking date - or the next one for a payment in the last days of a month."""
    day = to_date(tx['BookingDate'])
    purpose = tx['Purpose'] or ''
    named = _MONTH_YEAR.search(purpose)
    if named:
        return datetime.date(int(named.group(2)), int(named.group(1)), 1).isoformat()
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
            return datetime.date(year, _FOLDED_MONTHS[word], 1).isoformat()
    start = day.replace(day=1).isoformat()
    return add_months(start, 1) if day.day >= 25 else start


def guess_property(ctx: Context, tx):
    """``(PropertyID, reason)`` for a transaction without a lease, or ``(None, '')``."""
    named, _ = properties.find_mentioned(ctx.props, tx['Purpose'])
    if named:
        return named['ID'], f"Verwendungszweck nennt {named['Abbreviation']}"
    linked = ctx.account_property.get(tx['BankAccountID'])
    if linked:
        return linked, 'Konto gehört zu diesem Objekt'
    if ctx.only_property:
        return ctx.only_property, 'einziges Objekt'
    return None, ''


def _line(amount, cost_type, property_id=None, lease_id=None, contact_id=None, text='', period=None, labor=0) -> dict:
    return {'AmountCents': amount, 'CostTypeID': cost_type['ID'], 'CostTypeName': cost_type['Name'],
            'PropertyID': property_id, 'LeaseID': lease_id, 'ContactID': contact_id, 'Text': text,
            'PeriodFrom': period[0] if period else None, 'PeriodTo': period[1] if period else None,
            'LaborCents': labor}


def rent_cost_type(ctx: Context):
    """The cost type a rent is booked to: "Miete". A stock that has switched it off falls back to the cold rent."""
    return ctx.cost_by_code.get(leases.WHOLE_RENT) or ctx.cost_by_code['KALTMIETE']


def rent_lines(ctx: Context, amount: int, lease, month: str, deposit: int = 0) -> list:
    """The lines for a payment of rent: the rent in one line, as it came - a tenant transfers his
    rent and not its parts (those are worked out from the lease where they matter,
    ``leases.paid_advances``). ``deposit``: cents of the payment that are an instalment of the
    deposit, booked in a second line."""
    period = (month, month_end(month))
    tenant = lease['TenantList'][0]['ID'] if lease['TenantList'] else None
    lines = [_line(amount - deposit, rent_cost_type(ctx), lease['PropertyID'], lease['ID'], tenant,
                   f"Miete {to_date(month).strftime('%m/%Y')}", period)]
    if deposit:
        lines.append(_line(deposit, ctx.cost_by_code['KAUTION'], lease['PropertyID'], lease['ID'], tenant, 'Kaution (Rate)'))
    return lines


def open_deposit(ctx: Context, lease) -> int:
    """What of the deposit of a lease has not been booked yet, in cents; 0 when none is agreed or all is paid."""
    if not lease['DepositCents'] or 'KAUTION' not in ctx.cost_by_code:
        return 0
    booked = ctx.db.val('SELECT COALESCE(SUM(AmountCents), 0) FROM Bookings WHERE LeaseID = ? AND CostTypeID = ?',
                        (lease['ID'], ctx.cost_by_code['KAUTION']['ID']))
    return max(lease['DepositCents'] - booked, 0)


# ── sources ──────────────────────────────────────────────────────────────────

def _named_in_full(lease, words: set) -> bool:
    """Is one of the tenants meant with first and last name?"""
    return any(last and last <= words and (first & words or not first) for first, last in lease['FullNames'])


def _together(ctx: Context, tx, known: list) -> list:
    """One transfer for several leases of a tenant - flat and garage: ``known`` are the leases this payer
    is known from, as ``(lease, score, reasons, month, due, sure)``. Offered when their rents add up to
    the cent. Two leases belong together only when somebody is a tenant in both."""
    out = []
    for size in range(2, min(len(known), 5) + 1):
        for group in itertools.combinations(known[:5], size):
            people = [{person['ID'] for person in entry[0]['TenantList']} for entry in group]
            if set.intersection(*people) and sum(entry[4] for entry in group) == tx['AmountCents']:
                out.append(group)
    found = []
    for group in out[:2]:
        lines = [line for lease, _, _, month, due, _ in group for line in rent_lines(ctx, due, lease, month)]
        month = group[0][3]
        score = min(entry[1] for entry in group) + 45
        found.append(Suggestion(
            min(99, score) if len(out) == 1 and all(entry[5] for entry in group) else min(score, SAFE_SCORE - 1), 'lease',
            f"Miete {to_date(month).strftime('%m/%Y')}: " + ' und '.join(entry[0]['Abbreviation'] for entry in group)
            + f" – {group[0][0]['Tenants']}",
            group[0][2] + [f'Betrag entspricht der Summe von {len(group)} Mieten'], lines,
            key='leases' + '-'.join(str(entry[0]['ID']) for entry in group), details={'Month': month, 'raw': score}))
    return found


def _lease_suggestions(ctx: Context, tx) -> list:
    out, known = [], []
    day = to_date(tx['BookingDate'])
    amount = tx['AmountCents']
    iban = clean_iban(tx['CounterpartyIBAN'])
    name_tokens = tokens(tx['CounterpartyName'])
    purpose_tokens = tokens(tx['Purpose'])
    purpose_flat = squeeze(tx['Purpose'])
    purpose_words = set(fold(tx['Purpose']).split())
    payer_words = set(fold(tx['CounterpartyName']).split())
    names_deposit = 'kaution' in purpose_flat or 'mietsicherheit' in purpose_flat
    names_rent = bool(purpose_words & RENT_WORDS)
    returned = amount < 0 and any(word in purpose_flat for word in RETURNED)
    in_full = {lease['ID'] for lease in ctx.leases if _named_in_full(lease, payer_words)}
    for lease in ctx.leases:
        start = to_date(lease['StartDate']) - datetime.timedelta(days=45)
        end = (to_date(lease['EndDate']) or datetime.date(9999, 1, 1))
        if day < start or (lease['EndDate'] and day > end + datetime.timedelta(days=200)):
            continue
        score, reasons = 0, []
        if iban and iban in lease['Ibans']:
            score += 55
            reasons.append('Bankverbindung des Mieters')
        elif iban and iban in lease['RuleIbans']:
            score += 50
            reasons.append('von diesem Konto wurde für den Mietvertrag schon gezahlt')
        by_name_only = False
        if lease['NameTokens'] and lease['NameTokens'] <= name_tokens:
            namesakes = [other for other in ctx.leases if other['NameTokens'] == lease['NameTokens']
                         and {p['ID'] for p in other['TenantList']} != {p['ID'] for p in lease['TenantList']}]
            if lease['ID'] in in_full or not any(other['ID'] in in_full for other in namesakes):
                score += 40
                reasons.append('Name des Mieters')
                # "J. Müller" may be Jan or Jana: without a known account nothing decides
                by_name_only = not reasons[:-1] and bool(namesakes) and lease['ID'] not in in_full
        elif lease['NameTokens'] and lease['NameTokens'] <= purpose_tokens:
            score += 20
            reasons.append('Verwendungszweck nennt den Mieter')
        reference = squeeze(lease['Reference'])
        if len(reference) >= 3 and reference in purpose_flat:
            score += 20
            reasons.append(f"Verwendungszweck nennt {lease['Reference']}")
        if not score:
            continue
        unit = squeeze(lease['Abbreviation'])
        if len(unit) >= 4 and unit in purpose_flat:
            score += 10
            reasons.append(f"Verwendungszweck nennt {lease['Abbreviation']}")
        tenant = lease['TenantList'][0]['ID'] if lease['TenantList'] else None
        title = f"{lease['Abbreviation']} – {lease['Tenants']}"

        if names_deposit:
            lines = [_line(amount, ctx.cost_by_code['KAUTION'], lease['PropertyID'], lease['ID'], tenant, 'Kaution')]
            why = 'Verwendungszweck nennt die Kaution'
            if not names_rent:
                out.append(Suggestion(min(99, score + 30), 'lease', f'Kaution: {title}', reasons + [why], lines,
                                      key=f"lease{lease['ID']}k", details={'raw': score + 30}))
                continue
            # "Miete und Kaution": one sum for both, how much of it is which has to be looked at
            out.append(Suggestion(min(SAFE_SCORE - 25, score), 'lease', f'Kaution: {title}', reasons + [why + ' und die Miete'],
                                  lines, key=f"lease{lease['ID']}k", details={'raw': score - 30}))
            if amount < 0:
                continue
        settles = any(word in purpose_flat for word in ('nachzahlung', 'abrechnung', 'guthaben', 'erstattung'))
        if (settles or amount < 0) and not returned:
            if not settles:
                score -= 25
                reasons.append('Auszahlung an den Mieter ohne erkennbaren Grund')
            else:
                score += 25
                reasons.append('Verwendungszweck nennt eine Abrechnung')
            lines = [_line(amount, ctx.cost_by_code['BK_ABRECHNUNG'], lease['PropertyID'], lease['ID'], tenant,
                           'Nebenkostenabrechnung')]
            out.append(Suggestion(max(1, min(99, score)), 'lease', f'Abrechnung: {title}', reasons, lines,
                                  key=f"lease{lease['ID']}a", details={'raw': score}))
            continue

        month, identity = rent_month(tx), score
        due = leases.due_in_month(ctx.db, lease, month)
        total = sum(due.values())
        if not total:
            score -= 30
            reasons.append(f"im {to_date(month).strftime('%m/%Y')} ist keine Miete fällig")
        elif abs(amount) == total:
            score += 40
            reasons.append('Betrag entspricht der Sollmiete')
        else:
            from .money import fmt
            reasons.append(f'Betrag weicht vom Soll ab ({fmt(total)})')
        if total and amount > 0:
            known.append((lease, identity, reasons[:-1], month, total, not by_name_only))
        if 'miete' in purpose_flat:
            score += 5
        if returned:
            reasons.append('Rückgabe einer Lastschrift')
        shown = min(99, score)
        if by_name_only or names_deposit:
            shown = min(shown, SAFE_SCORE - 5)
            if by_name_only:
                reasons.append('mehrere Mieter mit diesem Namen')
        if abs(amount) != total:
            # the tenant is clear, the amount is not what the lease says: a short payment, a rent
            # that changed, something that rides along, or another lease of the same tenant. It
            # is booked as rent all the same - but it is worth a look in every case.
            shown = min(shown, SAFE_SCORE - 1)
        label = f"{'Rückbuchung ' if returned else ''}Miete {to_date(month).strftime('%m/%Y')}"
        details = {'Month': month, 'DueCents': total, 'raw': score}
        out.append(Suggestion(max(1, shown), 'lease', f'{label}: {title}', reasons,
                              rent_lines(ctx, amount, lease, month), key=f"lease{lease['ID']}", details=details))
        extra = amount - total if total else 0
        still_open = open_deposit(ctx, lease) if extra > 0 else 0
        if 0 < extra <= still_open:
            # The one thing tenants do pay together with the rent: the deposit, in instalments. Offered
            # right below the plain rent and not above it: more than the rent is as often a month made up
            # for, and the deposit of a lease older than the stock was never booked here.
            # When the purpose names both, it is what the tenant says.
            from .money import fmt
            place = 1 if names_deposit else -1
            out.append(Suggestion(max(1, min(shown + place, SAFE_SCORE - 1)), 'lease', f'{label} mit Rate der Kaution: {title}',
                                  reasons + [f'von der Kaution sind noch {fmt(still_open)} nicht gebucht'],
                                  rent_lines(ctx, amount, lease, month, deposit=extra), key=f"lease{lease['ID']}d",
                                  details={**details, 'raw': score + place}))
    return out + _together(ctx, tx, known)


def _direction_ok(cost_type, tx) -> bool:
    """Does the money flow the way this kind of cost does? A supplier who pays something back turns it round."""
    if cost_type['Kind'] == 'neutral':
        return True
    amount = tx['AmountCents']
    if amount > 0 and cost_type['Kind'] == 'expense':
        return any(word in squeeze(tx['Purpose']) for word in PAID_BACK)
    return (cost_type['Kind'] == 'income') == (amount > 0)


def _keyword_guess(ctx: Context, tx, purpose_only: bool = False):
    """Best cost type by keywords: ``(cost type, [keywords found])`` or ``(None, [])``.

    Keywords in the purpose come first, those in the name of the other party only break ties:
    the purpose says what a payment is for, the name only who got it ("Hausgeld" paid to a
    "Hausverwaltung" is Hausgeld, not administration)."""
    purpose, name = tx['Purpose'], '' if purpose_only else tx['CounterpartyName']
    purpose_flat, purpose_words, name_words = squeeze(purpose), set(fold(purpose).split()), set(fold(name).split())
    paid_back = tx['AmountCents'] > 0 and any(word in purpose_flat for word in PAID_BACK)
    best, best_hits, best_weight = None, [], (False, 0, 0)
    for cost_type in ctx.cost_types:
        if not _direction_ok(cost_type, tx):
            continue
        hits, in_purpose, in_name = [], 0, 0
        for keyword in (k.strip() for k in cost_type['Keywords'].split(',')):
            mark = squeeze(keyword)
            if not mark:
                continue
            if (len(mark) >= 5 and keyword_count(mark, purpose)) or mark in purpose_words:
                hits.append(keyword)
                in_purpose += len(mark)
            elif (len(mark) >= 5 and keyword_count(mark, name)) or mark in name_words:
                hits.append(keyword)
                in_name += len(mark)
        # the purpose decides, the name breaks ties; money paid back lowers the cost it was paid for
        weight = (paid_back and cost_type['Kind'] == 'expense', in_purpose, in_name)
        if hits and weight > best_weight:
            best, best_hits, best_weight = cost_type, hits, weight
    return best, best_hits


def _purpose_has_keyword(cost_type, tx) -> bool:
    """Does the purpose carry a keyword of this cost type?"""
    words = set(fold(tx['Purpose']).split())
    return any((len(mark) >= 5 and keyword_count(mark, tx['Purpose'])) or mark in words
               for mark in (squeeze(k) for k in cost_type['Keywords'].split(',')) if mark)


def _supplier(ctx: Context, tx):
    iban = clean_iban(tx['CounterpartyIBAN'])
    if iban in ctx.contact_by_iban:
        return ctx.contact_by_iban[iban], 'Bankverbindung'
    name_tokens = tokens(tx['CounterpartyName'])
    name = fold(tx['CounterpartyName'])
    flat = squeeze(f"{tx['CounterpartyName']} {tx['Purpose']}")
    for supplier in ctx.suppliers:
        # a single common word is no name: "Stadt Musterstadt" must not claim "Jobcenter Musterstadt"
        if len(supplier['Tokens']) >= 2 and supplier['Tokens'] <= name_tokens:
            return supplier, 'Name'
        if supplier['Tokens'] and fold(contacts.display_name(supplier)) in name:
            return supplier, 'Name'
        if any(mark in flat for mark in supplier['Marks']):
            return supplier, 'Suchbegriff des Kontakts'
    return None, ''


def _rule_suggestions(ctx: Context, tx) -> list:
    """Suggestions from rules. All criteria of a rule must hold. On top of the base score:

    * up to ten points for how often the rule was confirmed, ten for a rule written by hand;
    * five when the purpose carries a keyword of the rule's cost type, and fifteen off when
      it carries the keyword of another one - a supplier that bills water and electricity
      from one account is told apart by what the purpose says;
    * five when the purpose names the rule's property, fifteen off when it names another;
      a house and its flats do not contradict each other, but only the only flat of a house
      is confirmed by the house being named.
    """
    out = []
    iban = clean_iban(tx['CounterpartyIBAN'])
    name = fold(tx['CounterpartyName'])
    purpose = fold(tx['Purpose'])
    direction = 'in' if tx['AmountCents'] > 0 else 'out'
    by_keyword, _ = _keyword_guess(ctx, tx, purpose_only=True)
    named, _ = properties.find_mentioned(ctx.props, tx['Purpose'])
    for rule in ctx.rules:
        if rule['LeaseID'] or rule['Direction'] not in ('any', direction):
            continue
        cost_type = ctx.cost_by_id.get(rule['CostTypeID'])
        if cost_type is None:
            continue
        checks = []
        if rule['MatchIBAN']:
            checks.append((rule['MatchIBAN'] == iban, 85, 'Bankverbindung'))
        if rule['MatchName']:
            checks.append((fold(rule['MatchName']) in name, 70, 'Name'))
        if rule['MatchPurpose']:
            checks.append((fold(rule['MatchPurpose']) in purpose, 70, 'Verwendungszweck'))
        if not checks or not all(hit for hit, _, _ in checks):
            continue
        score = max(base for _, base, _ in checks) + min(10, rule['HitCount']) + (0 if rule['IsLearned'] else 10)
        property_id = rule['PropertyID']
        reasons = [('gelernte Regel: ' if rule['IsLearned'] else 'Regel: ') + ' und '.join(why for _, _, why in checks)]
        if rule['HitCount'] > 1:
            reasons.append(f"{rule['HitCount']}-mal so gebucht")
        if _purpose_has_keyword(cost_type, tx):
            score += 5
        elif by_keyword is not None:
            score -= 15
            reasons.append(f"Verwendungszweck deutet auf {by_keyword['Name']}")
        if named is not None and property_id:
            if property_id == named['ID']:
                score += 5
            elif property_id == named.get('ParentID'):
                pass        # the purpose names a flat, the rule its house: no contradiction, no confirmation
            elif ctx.prop_by_id.get(property_id, {}).get('ParentID') == named['ID']:
                # the purpose names the house, the rule one of its flats: that confirms the
                # rule only when the house has no other flat it could mean
                if sum(1 for p in ctx.props if p.get('ParentID') == named['ID']) == 1:
                    score += 5
            else:
                score -= 15
                reasons.append(f"Verwendungszweck nennt {named['Abbreviation']}")
        if not property_id:
            property_id, why = guess_property(ctx, tx)
            if why:
                reasons.append(why)
        out.append(Suggestion(max(1, min(99, score)), 'rule', cost_type['Name'], reasons,
                              [_line(tx['AmountCents'], cost_type, property_id, None, rule['ContactID'],
                                     tx['Purpose'][:120])], key=f"rule{rule['ID']}"))
    return out


def _keyword_suggestions(ctx: Context, tx) -> list:
    cost_type, hits = _keyword_guess(ctx, tx)
    supplier, how = _supplier(ctx, tx)
    if cost_type is None:
        return []
    score = 40 + min(20, 10 * (len(hits) - 1))
    reasons = ['Stichwort ' + ', '.join(f'„{h}“' for h in hits[:3])]
    if supplier:
        score += 10
        reasons.append(f'Kontakt {contacts.display_name(supplier)} ({how})')
    property_id, why = guess_property(ctx, tx)
    if why:
        reasons.append(why)
    return [Suggestion(score, 'keyword', cost_type['Name'], reasons,
                       [_line(tx['AmountCents'], cost_type, property_id, None, supplier['ID'] if supplier else None,
                              tx['Purpose'][:120])], key=f"kw{cost_type['ID']}")]


def _transfer_suggestions(ctx: Context, tx) -> list:
    iban = clean_iban(tx['CounterpartyIBAN'])
    if not iban or iban not in ctx.own_ibans:
        return []
    return [Suggestion(92, 'transfer', 'Umbuchung zwischen eigenen Konten', ['Gegenkonto ist ein eigenes Konto'],
                       [_line(tx['AmountCents'], ctx.cost_by_code['UMBUCHUNG'], None, None, None, tx['Purpose'][:120])],
                       key='transfer')]


def document_score(tx, doc) -> tuple:
    """How well a receipt fits a transaction: ``(score, reasons)``, score 0 when it does not.
    The amount must be equal; number, bank account, name and date add to it."""
    if doc['AmountCents'] is None or abs(doc['AmountCents']) != abs(tx['AmountCents']):
        return 0, []
    score, reasons = 40, ['gleicher Betrag']
    purpose = squeeze(tx['Purpose'])
    number = squeeze(doc['InvoiceNumber'])
    if len(number) >= 4 and number in purpose:
        score += 35
        reasons.append(f"Verwendungszweck nennt {doc['InvoiceNumber']}")
    iban = clean_iban(tx['CounterpartyIBAN'])
    if iban and iban == clean_iban(doc['CounterpartyIBAN']):
        score += 25
        reasons.append('Bankverbindung des Belegs')
    sender = tokens(doc['CounterpartyName'])
    if sender and len(sender & tokens(tx['CounterpartyName'])) * 2 >= len(sender):
        score += 15
        reasons.append('Name des Ausstellers')
    doc_day, tx_day = to_date(doc['DocumentDate']), to_date(tx['BookingDate'])
    if doc_day and tx_day:
        distance = (tx_day - doc_day).days
        if -5 <= distance <= 60:
            score += 10
            reasons.append(f'{abs(distance)} Tage zwischen Beleg und Zahlung')
        elif distance < -30 or distance > 200:
            score -= 20
    if len(reasons) == 1:
        return 0, []                       # the amount alone proves nothing
    return max(1, min(99, score)), reasons


def _document_suggestions(ctx: Context, tx, fallback) -> list:
    out = []
    for doc in ctx.documents:
        score, reasons = document_score(tx, doc)
        if not score:
            continue
        cost_type = ctx.cost_by_id.get(doc['CostTypeID'])
        property_id = doc['PropertyID']
        if cost_type is None and 'weg_statement' in (doc['DocumentTypes'] or '').split(','):
            # what the statement of a property manager ends in is house money, whichever way it flows:
            # an additional payment, or a credit that lowers what was paid
            cost_type = ctx.cost_by_code.get('HAUSGELD')
            reasons.append('Ergebnis einer Hausgeldabrechnung')
        if cost_type is None and fallback is not None:
            cost_type = ctx.cost_by_id.get(fallback.lines[0]['CostTypeID'])
            reasons.append('Kostenart aus ' + ('gelernter Regel' if fallback.kind == 'rule' else 'Stichwort'))
        if cost_type is None:
            cost_type = ctx.cost_by_code['SONSTIGE_AUSGABE' if tx['AmountCents'] < 0 else 'SONSTIGE_EINNAHME']
            score = max(1, score - 25)
            reasons.append('am Beleg steht noch keine Kostenart')
        if not property_id:
            property_id = fallback.lines[0]['PropertyID'] if fallback else None
            if not property_id:
                property_id, why = guess_property(ctx, tx)
                if why:
                    reasons.append(why)
        period = (doc['PeriodFrom'], doc['PeriodTo']) if doc['PeriodFrom'] else None
        labor = min(doc['LaborCents'] or 0, abs(tx['AmountCents']))
        title = f"Beleg: {doc['Description'] or doc['CounterpartyName'] or doc['FileName']}"
        out.append(Suggestion(score, 'document', title, reasons,
                              [_line(tx['AmountCents'], cost_type, property_id, None, doc['ContactID'],
                                     (doc['Description'] or tx['Purpose'])[:120], period, labor)],
                              document_id=doc['ID'], key=f"doc{doc['ID']}"))
    return out


def suggest(db, tx, ctx: Context = None) -> list:
    """Ways to book ``tx`` (a row of ``BankTransactions``), best first."""
    ctx = ctx or Context(db)
    by_lease = sorted(_lease_suggestions(ctx, tx), key=lambda s: -s.details['raw'])
    # one per lease: the rent with an instalment of the deposit is a second way to book the same lease
    leases_found = [s for s in by_lease if not s.key.endswith('d')]
    if len(leases_found) > 1 and leases_found[0].details['raw'] - leases_found[1].details['raw'] < 15:
        # two leases fit about equally well: neither may be booked without a look.
        # Compared before the cap at 99, so that a matching amount still tells two leases
        # of one tenant apart (flat and garage).
        for candidate in leases_found[:2]:
            if candidate.score >= SAFE_SCORE:
                candidate.score = SAFE_SCORE - 5
                candidate.reasons.append('mehrere Mietverträge passen ähnlich gut')
    found = by_lease + _transfer_suggestions(ctx, tx)
    by_rule = sorted(_rule_suggestions(ctx, tx), key=lambda s: -s.score)
    if len(by_rule) > 1 and by_rule[0].score - by_rule[1].score < 5 and (
            by_rule[0].lines[0]['CostTypeID'], by_rule[0].lines[0]['PropertyID']) != (
            by_rule[1].lines[0]['CostTypeID'], by_rule[1].lines[0]['PropertyID']):
        # one supplier, two kinds of cost, and nothing in the purpose that tells them apart
        for candidate in by_rule[:2]:
            if candidate.score >= SAFE_SCORE:
                candidate.score = SAFE_SCORE - 5
                candidate.reasons.append('mehrere Regeln passen gleich gut')
    named, _ = properties.find_mentioned(ctx.props, tx['Purpose'])
    for candidate in by_rule:
        # one payee, one kind of cost, several objects (a town that sends the land tax for each
        # flat): a rule is only as good as the purpose naming exactly its object
        line = candidate.lines[0]
        others = any(other.lines[0]['CostTypeID'] == line['CostTypeID'] and other.lines[0]['PropertyID'] != line['PropertyID']
                     for other in by_rule)
        if others and candidate.score >= SAFE_SCORE and (named is None or named['ID'] != line['PropertyID']):
            candidate.score = SAFE_SCORE - 5
            candidate.reasons.append('für diesen Empfänger gibt es Regeln zu mehreren Objekten')
    plain = by_rule + _keyword_suggestions(ctx, tx)
    plain.sort(key=lambda s: -s.score)
    found += _document_suggestions(ctx, tx, plain[0] if plain else None) + plain
    # equal scores: the lease that fits better before the cap at 99, then receipts, then by name
    found.sort(key=lambda s: (-s.score, -s.details.get('raw', 0), s.kind != 'document', s.title))
    unique, seen = [], set()
    for item in found:
        # a rule and a keyword that say the same are one suggestion, not two
        same = tuple((line['CostTypeID'], line['PropertyID'], line['LeaseID'], line['AmountCents'],
                      line['PeriodFrom']) for line in item.lines)
        if item.document_id is None and same in seen:
            continue
        seen.add(same)
        unique.append(item)
    return unique[:6]


def book_safe(db, tx_ids: list) -> dict:
    """Book every listed open transaction whose best suggestion is safe. Returns the counts.

    The context is rebuilt after every booking: a receipt must not be used twice, and a rule
    learned from one booking may make the next one safe.
    """
    from . import banking
    booked, skipped = 0, 0
    for tx_id in tx_ids:
        tx = banking.get_transaction(db, tx_id)
        if tx['Status'] != 'open':
            continue
        found = suggest(db, tx)
        if found and found[0].safe:
            banking.book(db, tx_id, found[0].lines, source='suggestion', document_id=found[0].document_id)
            booked += 1
        else:
            skipped += 1
    return {'Booked': booked, 'Skipped': skipped}
