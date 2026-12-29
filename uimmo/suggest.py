# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Suggestions for booking a bank transaction.

Nothing here books anything. ``suggest`` looks at one transaction and returns ways it could be
booked, each with a score from 0 to 99 and the reasons behind it, best first. The page shows
them; the user picks one, changes it or books by hand. Only a suggestion at or above
``SAFE_SCORE`` may be booked in bulk, and only when the user asks for that.

Where a suggestion comes from, in the order they are tried:

``lease``     money from (or to) a tenant: whose it is and what it is for is worked out in
              :mod:`uimmo.tenant_payments`, with the accounts of the tenants at hand.
``document``  an unlinked receipt with the same amount, backed by its number in the purpose,
              the bank account or the name of the sender.
``transfer``  the other side is one of the client's own accounts.
``rule``      a rule, written by hand or learned from an earlier booking.
``keyword``   a word in the purpose that belongs to a cost type, or a known supplier. What an association of flat owners or
              its manager gets is house money, whether the purpose says so or not.

:func:`plan` does the same for everything the tenants of a lease have paid and nobody has booked yet.
"""
import re
from collections import Counter

from . import contacts, files, lease_of, leases, payees, properties, tenancies, tenant_payments
from .errors import ValidationError
from .lease_of import TENANCY
from .suggestion import SAFE_SCORE, Suggestion
from .suggestion import line as _line
from .util import add_months, clean_iban, fold, keyword_count, month_start, squeeze, to_date, tokens

# a supplier or an authority pays something back
PAID_BACK = ('gutschrift', 'guthaben', 'erstattung', 'rueckzahlung', 'ueberzahlung', 'storno')
#: groups of costs that are always for a property; interest, an accountant or a private payment need none
OF_A_PROPERTY = frozenset({'operating', 'maintenance', 'weg'})
# an association of flat owners: "WEG" as a word of its own with the one after it, or what else it is called
_WEG, _OWNERS = re.compile(r'(?<![\w.-])(weg|w\.\s?e\.\s?g\.)(?!\w)\W*(\w*)', re.I), ('eigentuemergem', 'eigentgem', 'wohnungseig')
_STREET = re.compile(r'(?:weg|str|stra(?:ss|ß)e|allee|platz|gasse|ring|damm|ufer|hof)$|^(?:geld|beitrag|konto|umlage)', re.I)
# who manages houses, by their name; an authority does not
_MANAGER = re.compile(''.join(f'(?<!{of})' for of in ('stadt', 'gemeinde', 'kreis', 'amts', 'bezirks', 'landes', 'finanz', 'kirchen')) + 'verwaltung')
_BILLED = frozenset({'rechnung', 'rechnungsnr', 'rechnungsnummer', 'rg', 'rgnr'})


class Context:
    """Everything the suggestions look up, loaded once for a page. ``last`` is the context before a booking was
    made, in a bulk run: the movements it has sorted by what they can be recognised by are not sorted again."""

    def __init__(self, db, last: 'Context' = None):
        self.db = db
        self._open, self.booked, self._days_of, self.purposes = \
            (last._open, last.booked, last._days_of, last.purposes) if last else (None, set(), {}, {})
        self.cost_types = [dict(r) for r in db.q('SELECT * FROM CostTypes WHERE IsActive = 1 ORDER BY SortOrder')]
        for cost_type in self.cost_types:
            words = [word.strip() for word in cost_type['Keywords'].split(',')]
            cost_type['Marks'] = [(word, squeeze(word)) for word in words if squeeze(word)]
        self.cost_by_code = {c['Code']: c for c in self.cost_types}
        self.cost_by_id = {c['ID']: c for c in self.cost_types}
        self.props = properties.tree(db)
        self.prop_by_id = {p['ID']: p for p in self.props}
        self.shared = [p for p in self.props if p['OwnershipType'] == 'Condominium']        # the houses of several owners
        self._mentioned, self._payees = {}, {}
        self.rules = [dict(r) for r in db.q('SELECT * FROM BookingRules WHERE IsActive = 1 ORDER BY HitCount DESC, ID')]
        self._times = {}
        self.own_ibans = {r['IBAN'] for r in db.q("SELECT IBAN FROM BankAccounts WHERE IBAN <> ''")}
        self.owners = contacts.Owners(db)
        self.contact_by_iban = {}
        for row in db.q('SELECT b.IBAN, c.* FROM ContactBankAccounts b JOIN Contacts c ON c.ID = b.ContactID ORDER BY c.ID'):
            self.contact_by_iban.setdefault(row['IBAN'], dict(row))
        self.suppliers = [dict(r) for r in db.q('SELECT * FROM Contacts WHERE IsSupplier = 1')]
        for supplier in self.suppliers:
            supplier['Tokens'] = tokens(contacts.display_name(supplier))
            supplier['Marks'] = [squeeze(m) for m in supplier['MatchText'].split(',') if len(squeeze(m)) >= 4]
        self._load_tenancies()
        self.documents = [dict(r) for r in db.q(
            f'SELECT d.* FROM Documents d WHERE {files.UNPAID} AND d.AmountCents IS NOT NULL')]
        self.account_property = {}
        for row in db.q("SELECT BankAccountID, COUNT(*) AS N, MIN(EntityID) AS PropertyID FROM BankAccountLinks "
                        "WHERE EntityType = 'Property' GROUP BY BankAccountID"):
            if row['N'] == 1:
                self.account_property[row['BankAccountID']] = row['PropertyID']
        tops = [p for p in self.props if not p['Depth'] and p['IsActive']]
        self.only_property = tops[0]['ID'] if len(tops) == 1 else None

    def _load_tenancies(self) -> None:
        """The leases with everything a payment can be recognised by, and the accounts of their tenants."""
        db, self.leases, ibans, rules = self.db, leases.list_all(self.db), {}, {}
        for row in db.q('SELECT ContactID, IBAN FROM ContactBankAccounts'):
            ibans.setdefault(row['ContactID'], set()).add(row['IBAN'])
        for rule in self.rules:
            if rule['LeaseID'] and rule['MatchIBAN'] and self.cost_by_id.get(rule['CostTypeID'], {}).get('Kind') != 'expense':
                rules.setdefault(rule['LeaseID'], set()).add(rule['MatchIBAN'])
        self.lease_by_id = {lease['ID']: lease for lease in self.leases}
        # whom an account, a word of a name or the reference of a lease leads to
        self.tenants, self.leases_of, self.tenants_by_word, self.leases_by_iban, self.references = {}, {}, {}, {}, []
        self.names, self.first_names = set(), {}            # every word in the name of a tenant, and who has a first name
        for lease in self.leases:
            lease['TenantList'] = leases.tenants(db, lease['ID'])
            lease['TenantIDs'] = {person['ID'] for person in lease['TenantList']}
            lease['Ibans'] = {iban for person in lease['TenantIDs'] for iban in ibans.get(person, ())}
            for person in lease['TenantList']:
                person['Names'], person['FirstNames'] = tenant_payments.names_of(person), set(fold(person['FirstName']).split())
                self.names |= person['FirstNames'].union(*person['Names'])
                if lease['IsOwnUse']:
                    continue                                # an owner who lives in the house is no tenant
                self.tenants[person['ID']] = person
                self.leases_of.setdefault(person['ID'], set()).add(lease['ID'])
                for word in set().union(*person['Names']):
                    self.tenants_by_word.setdefault(word, set()).add(person['ID'])
                for word in person['FirstNames']:
                    self.first_names.setdefault(word, set()).add(person['ID'])
            if len(squeeze(lease['Reference'])) >= 3:
                self.references.append((squeeze(lease['Reference']), lease['ID']))
        self.ledger = tenancies.Ledger(db, self.leases)
        for lease in self.leases:
            # who has paid for these tenants once pays for them after a move as well
            lease['RuleIbans'] = {iban for other in self.ledger.related(lease['ID']) for iban in rules.get(other, ())} if rules else set()
            for iban in () if lease['IsOwnUse'] else lease['Ibans'] | lease['RuleIbans']:
                self.leases_by_iban.setdefault(iban, set()).add(lease['ID'])
        self.tenancies = lease_of.Tenancies(db, self.leases, self.own_ibans, self.owners, self.ledger)
        self.linked_leases = {}         # transaction ID -> leases whose documents it hangs on
        for row in db.q("SELECT t.EntityID AS TransactionID, l.EntityID AS LeaseID FROM DocumentLinks t JOIN DocumentLinks l "
                        "ON l.DocumentID = t.DocumentID WHERE t.EntityType = 'Transaction' AND l.EntityType = 'Lease'"):
            self.linked_leases.setdefault(row['TransactionID'], set()).add(row['LeaseID'])
        self.same_account = {}          # account -> leases its other payments are for (_find_account)
        self.accounts_seen, self.worked_out, self.rows_worked_out, self.in_sequence = set(), {}, 0, False       # see _work_out
        self._concerning, self.plans, self.recognised, self.known_months, self._told = {}, {}, {}, {}, {}

    @property
    def open_rows(self) -> dict:
        """The movements nobody has booked yet, by all that can lead to a lease: the account, each word of the payer
        and of the purpose, and the ID of a lease whose reference or whose document they carry."""
        if self._open is None:
            self._open = {}
            for row in map(dict, self.db.q("SELECT * FROM BankTransactions WHERE Status = 'open'")):
                flat = squeeze(row['Purpose'])
                for key in {clean_iban(row['CounterpartyIBAN'])} | tokens(row['CounterpartyName']) | tokens(row['Purpose']) \
                        | self.linked_leases.get(row['ID'], set()) | {lease_id for reference, lease_id in self.references if reference in flat}:
                    self._open.setdefault(key, []).append(row)
        return self._open

    def open_concerning(self, lease_ids) -> list:
        """The open movements that may be for one of these leases, oldest first."""
        key = frozenset(lease_ids)
        if key not in self._concerning:
            theirs = [self.lease_by_id[lease_id] for lease_id in key]
            marks = key.union(*(lease['Ibans'] | lease['RuleIbans'] for lease in theirs),
                              *(name for lease in theirs for person in lease['TenantList'] for name in person['Names']),
                              (iban for iban, found in self.same_account.items() if not key.isdisjoint(found)))
            rows = {row['ID']: row for mark in marks for row in self.open_rows.get(mark, ()) if row['ID'] not in self.booked}
            self._concerning[key] = sorted((row for row in rows.values() if not key.isdisjoint(tenant_payments.recognise(self, row))),
                                           key=lambda row: (row['BookingDate'], row['ID']))
        return self._concerning[key]

    def told(self, lease_id) -> dict:
        """What the payments of these tenants say about the day they pay on (:func:`uimmo.tenant_payments.told`)."""
        first = self.ledger.chain(lease_id)[0]
        if first not in self._told:
            self._told[first] = tenant_payments.told(self, first)
        return self._told[first]

    def is_repeated(self, tx) -> bool:
        """Does the same payer write the same words at another time of the year as well? Then they are those of a standing
        order, and the month they name was right once - unless that is in the year after, when it is that month again."""
        payer = clean_iban(tx['CounterpartyIBAN']), tx['CounterpartyName'] if not tx['CounterpartyIBAN'] else ''
        if payer not in self._days_of:
            days = self._days_of[payer] = {}
            for row in self.db.q('SELECT Purpose, BookingDate FROM BankTransactions WHERE CounterpartyIBAN = ? AND AmountCents > 0'
                                 + (' AND CounterpartyName = ?' if payer[1] else ''), payer if payer[1] else payer[:1]):
                days.setdefault(squeeze(row['Purpose']), []).append(to_date(row['BookingDate']))
        for day in self._days_of[payer].get(squeeze(tx['Purpose']), ()):
            apart = abs((day - to_date(tx['BookingDate'])).days)
            if 25 <= apart % 365 <= 340:
                start = month_start(day)
                if apart <= 70 or {start, add_months(start, 1)}.isdisjoint(tenant_payments.named_months(tx['Purpose'], day.isoformat(), self.names)):
                    return True
        return False

    def times(self, rule) -> int:
        """How many payments are booked the way a learned rule says (:func:`uimmo.banking.times_booked`)."""
        from . import banking
        if rule['ID'] not in self._times:
            self._times[rule['ID']] = banking.times_booked(self.db, rule)
        return self._times[rule['ID']]

    def mentioned(self, purpose: str, cost_type=None):
        """The property a purpose names, or None (:func:`uimmo.properties.find_mentioned`). For house money "Whg 2" is enough if
        there is only one house of several owners."""
        if purpose not in self._mentioned:
            self._mentioned[purpose] = properties.find_mentioned(self.props, purpose)[0]
        named = self._mentioned[purpose]
        if named is None and cost_type and cost_type['CostGroup'] == 'weg' and len(self.shared) == 1:
            return properties.unit_mentioned(self.props, self.shared[0], purpose)[0]
        return named

    def payee(self, tx) -> payees.Payee:
        """Everything the other party of a payment was paid."""
        key = clean_iban(tx['CounterpartyIBAN']) or tx['CounterpartyName']
        if key not in self._payees:
            self._payees[key] = payees.Payee(self.db, tx)
        return self._payees[key]


# ── helpers ──────────────────────────────────────────────────────────────────

def guess_property(ctx: Context, tx, cost_type=None):
    """``(PropertyID, reason)`` for a transaction without a lease, or ``(None, '')``. What this payee was paid for before says
    more than the name of the house, and less than that of a flat. Private money and what goes from one own
    account to another is for no property."""
    group = cost_type['CostGroup'] if cost_type else ''
    if group == 'transfer':
        return None, ''
    named, linked = ctx.mentioned(tx['Purpose']), ctx.account_property.get(tx['BankAccountID'])
    place, sure, why = ctx.payee(tx).tell(tx, cost_type['ID']) if cost_type else (None, False, '')
    said = ctx.mentioned(tx['Purpose'], cost_type)
    if sure and place in ctx.prop_by_id and (said is None or said['ID'] in (place, ctx.prop_by_id[place]['ParentID'])):
        return place, why
    if named:
        found, why = named['ID'], f"Verwendungszweck nennt {named['Abbreviation']}"
    elif linked:
        found, why = linked, 'Konto gehört zu diesem Objekt'
    else:
        found, why = ctx.only_property, 'einziges Objekt' if ctx.only_property else ''
    return _flat_of_association(ctx, tx, found, why) if group == 'weg' else (found, why)


def _flat_of_association(ctx: Context, tx, found, why: str):
    """What an association of flat owners gets is paid for a flat. If the purpose names no house, the only one there is with
    several owners is meant; and in that house the flat it names ("Whg 2"), or the only one."""
    only = ctx.shared[0]['ID'] if len(ctx.shared) == 1 else None
    if only and not ctx.mentioned(tx['Purpose']) and only not in (found, ctx.prop_by_id.get(found, {}).get('ParentID')):
        found, why = only, 'einzige WEG im Bestand'
    house = next((prop for prop in ctx.shared if prop['ID'] == found), None)
    if house is None:
        return found, why
    flats = [prop for prop in ctx.props if prop['ParentID'] == found]
    flat = properties.unit_mentioned(ctx.props, house, tx['Purpose'])[0] or (flats[0] if len(flats) == 1 else None)
    return (flat['ID'], f"{why}, darin {flat['Abbreviation']}") if flat else (found, why)


def names_association(text: str) -> bool:
    """Does a text name an association of flat owners? "WEG" is one at the beginning ("WEG Birkenweg 12"), after a house number
    ("Birkenweg 12 WEG"), before the name of a street and in capitals after a word that is not. "Neuer Weg 7" and "AM WEG" are
    streets."""
    if any(mark in squeeze(text) for mark in _OWNERS):
        return True
    for found in _WEG.finditer(text):
        before = text[:found.start()].split()
        if not before or re.search(r'\d\s?[a-z]?$', ' '.join(before[-2:]), re.I) or _STREET.search(found.group(2)) \
                or found.group(1).isupper() and not before[-1].isupper():
            return True
    return False


def as_kind(ctx: Context, tx, cost_type, property_id=None) -> dict:
    """The one line of a booking for a kind of cost: its property, if none is given, and its contact are those the app recognises."""
    supplier, _ = _supplier(ctx, tx)
    return _line(tx['AmountCents'], cost_type, property_id or guess_property(ctx, tx, cost_type)[0], None,
                 supplier['ID'] if supplier else None, tx['Purpose'][:120])


# ── sources ──────────────────────────────────────────────────────────────────

def lacks_property(rule) -> bool:
    """Is a rule - with the group of its costs - for something that belongs to a property, and does not say to which?"""
    return not rule['PropertyID'] and rule['CostGroup'] in OF_A_PROPERTY


def wants_property(ctx: Context, line: dict) -> str:
    """What is still to be chosen before a proposed line can be booked with one click: ``'Objekt'``, ``'Wohnung'`` or ''.

    A payment booked for no property teaches a rule for none, and house money belongs to a flat, not to the house."""
    if line['LeaseID'] or len(ctx.props) < 2 or ctx.cost_by_id[line['CostTypeID']]['CostGroup'] not in OF_A_PROPERTY:
        return ''
    if not line['PropertyID']:
        return 'Objekt'
    flats = sum(prop['ParentID'] == line['PropertyID'] for prop in ctx.props) if ctx.cost_by_id[line['CostTypeID']]['CostGroup'] == 'weg' else 0
    return 'Wohnung' if flats > 1 else ''


def wants(ctx: Context, way) -> str:
    """What is still to be chosen before a proposal can be booked with one click: ``'Objekt'``, ``'Wohnung'``, ``'Mietvertrag'`` or ''."""
    return next(filter(None, (wants_property(ctx, line) for line in way.lines)), '') or ('Mietvertrag' if way.details.get('Unclear') else '')


def _is_paid_back(tx) -> bool:
    return tx['AmountCents'] > 0 and any(word in squeeze(tx['Purpose']) for word in PAID_BACK)


def _direction_ok(cost_type, incoming: bool, paid_back: bool) -> bool:
    """Does the money flow the way this kind of cost does? A supplier who pays something back turns it round."""
    if cost_type['Kind'] == 'neutral':
        return True
    if incoming and cost_type['Kind'] == 'expense':
        return paid_back
    return (cost_type['Kind'] == 'income') == incoming


def _keyword_guess(ctx: Context, tx, purpose_only: bool = False):
    """Best cost type by keywords: ``(cost type, [keywords found])`` or ``(None, [])``.

    Keywords in the purpose come first, those in the name of the other party only break ties:
    the purpose says what a payment is for, the name only who got it ("Hausgeld" paid to a
    "Hausverwaltung" is Hausgeld, not administration). And who writes "Hausgeld" pays it, whatever else
    stands beside it: the manager it goes to, or what it covers ("Hausgeld mit Heizkosten")."""
    purpose, name = tx['Purpose'], '' if purpose_only else tx['CounterpartyName']
    purpose_flat, purpose_words, name_flat, name_words = squeeze(purpose), set(fold(purpose).split()), squeeze(name), set(fold(name).split())
    paid_back = _is_paid_back(tx)
    best, best_hits, best_weight = None, [], (False, False, 0, 0)
    for cost_type in ctx.cost_types:
        if not _direction_ok(cost_type, tx['AmountCents'] > 0, paid_back):
            continue
        hits, in_purpose, in_name = [], 0, 0
        for keyword, mark in cost_type['Marks']:
            if (len(mark) >= 5 and mark in purpose_flat and keyword_count(mark, purpose)) or mark in purpose_words:
                hits.append(keyword)
                in_purpose += len(mark)
            elif (len(mark) >= 5 and mark in name_flat and keyword_count(mark, name)) or mark in name_words:
                hits.append(keyword)
                in_name += len(mark)
        # the purpose decides, the name breaks ties; money paid back lowers the cost it was paid for
        weight = (paid_back and cost_type['Kind'] == 'expense', cost_type['Code'] == 'HAUSGELD' and in_purpose > 0, in_purpose, in_name)
        if hits and weight > best_weight:
            best, best_hits, best_weight = cost_type, hits, weight
    return best, best_hits


def _purpose_has_keyword(cost_type, tx) -> bool:
    """Does the purpose carry a keyword of this cost type?"""
    words = set(fold(tx['Purpose']).split())
    return any((len(mark) >= 5 and keyword_count(mark, tx['Purpose'])) or mark in words for _, mark in cost_type['Marks'])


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

    * up to ten points for how many payments are booked the way the rule says, ten for a rule written by hand;
    * five when the purpose carries a keyword of the rule's cost type, and fifteen off when
      it carries the keyword of another one - a supplier that bills water and electricity
      from one account is told apart by what the purpose says;
    * fifteen off for "administration" learned from a payment that looks like house money: it was the only proposal
      once. Who means it writes that rule by hand;
    * five when the purpose names the rule's property, fifteen off when it names another;
      a house and its flats do not contradict each other, but only the only flat of a house
      is confirmed by the house being named.
    """
    out = []
    iban = clean_iban(tx['CounterpartyIBAN'])
    name = fold(tx['CounterpartyName'])
    direction = 'in' if tx['AmountCents'] > 0 else 'out'
    placed = {(rule['CostTypeID'], rule['MatchIBAN'], rule['MatchName'], rule['MatchPurpose']) for rule in ctx.rules if rule['PropertyID']}
    by_keyword, _ = _keyword_guess(ctx, tx, purpose_only=True) if ctx.rules else (None, [])
    for rule in ctx.rules:
        if rule['LeaseID'] or rule['Direction'] not in ('any', direction):
            continue
        cost_type = ctx.cost_by_id.get(rule['CostTypeID'])
        if cost_type is None:
            continue
        if not rule['PropertyID'] and rule['IsLearned'] and cost_type['CostGroup'] in OF_A_PROPERTY \
                and (rule['CostTypeID'], rule['MatchIBAN'], rule['MatchName'], rule['MatchPurpose']) in placed:
            continue            # learned before anybody said which property it is for
        named = ctx.mentioned(tx['Purpose'], cost_type)
        checks, carried = [], ''
        if rule['MatchIBAN']:
            checks.append((rule['MatchIBAN'] == iban, 85, 'Bankverbindung'))
        if rule['MatchName']:
            checks.append((fold(rule['MatchName']) in name, 70, 'Name'))
        if rule['MatchPurpose']:
            carried = payees.carries(tx['Purpose'], rule['MatchPurpose'])
            checks.append((carried != '', 70, 'Verwendungszweck'))
        if not checks or not all(hit for hit, _, _ in checks):
            continue
        times = ctx.times(rule) if rule['IsLearned'] else 0
        score = max(base for _, base, _ in checks) + (min(10, times) if rule['IsLearned'] else 10)
        property_id = rule['PropertyID']
        reasons = [('gelernte Regel: ' if rule['IsLearned'] else 'Regel: ') + ' und '.join(why for _, _, why in checks)]
        if times > 1:
            reasons.append(f'{times}-mal so gebucht')
        said = _purpose_has_keyword(cost_type, tx) and not (
            cost_type['Code'] == 'VERWALTUNG' and by_keyword is not None and by_keyword['Code'] == 'HAUSGELD')      # "Hausgeld Hausverwaltung …"
        if said:
            score += 5
        elif by_keyword is not None:
            score -= 15
            reasons.append(f"Verwendungszweck deutet auf {by_keyword['Name']}")
        elif cost_type['Code'] == 'VERWALTUNG' and rule['IsLearned'] and _for_association(ctx, tx):
            score -= 15
            reasons.append('an eine WEG geht meist Hausgeld')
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
            property_id, why = guess_property(ctx, tx, cost_type)
            if why:
                reasons.append(why)
        way = Suggestion(max(1, min(99, score)), 'rule', cost_type['Name'], reasons,
                         [_line(tx['AmountCents'], cost_type, property_id, None, rule['ContactID'], tx['Purpose'][:120])], key=f"rule{rule['ID']}",
                         # corrected since, and nobody has confirmed it again; what the purpose says outweighs that
                         details={'Refuted': bool(rule['IsLearned']) and not rule['HitCount'] and not said,
                                  'Written': carried == 'whole' and not rule['IsLearned'], 'raw': score})
        if carried == 'part':
            way.doubt('die Nummer der Regel geht im Verwendungszweck weiter', 15)
        wanted = wants_property(ctx, way.lines[0])
        if wanted == 'Objekt' or wanted and rule['IsLearned']:
            way.doubt('noch keinem Objekt zugeordnet' if wanted == 'Objekt' else 'steht nur beim Haus, noch bei keiner Wohnung')
        out.append(way)
    return out


def _settle_property(ctx: Context, tx, by_rule: list) -> None:
    """One payee, one kind of cost, several objects - a town that sends the land tax for each flat, a manager who takes the
    house money of two: which of the rules is meant, and is that sure?

    What somebody wrote into a rule of their own comes first, then a property the purpose names, then what the payments
    booked so far have in common (:mod:`uimmo.payees`). While only one property is known, a payment that
    looks like one for another is not sure."""
    several = 'für diesen Empfänger gibt es Regeln zu mehreren Objekten'
    for kind in {way.lines[0]['CostTypeID'] for way in by_rule}:
        ways = [way for way in by_rule if way.lines[0]['CostTypeID'] == kind]
        written = [way for way in ways if way.details['Written']]
        if written:
            meant = {way.lines[0]['PropertyID'] for way in written}
            for way in ways:
                if len(meant) > 1:
                    way.doubt(several)
                elif way.lines[0]['PropertyID'] not in meant:
                    way.doubt('eine eigene Regel passt genauer', 15)
            continue
        named = (ctx.mentioned(tx['Purpose'], ctx.cost_by_id[kind]) or {}).get('ID')
        place, sure, why = ctx.payee(tx).tell(tx, kind)
        known = {way.lines[0]['PropertyID'] for way in ways} | set(ctx.payee(tx).groups(kind))
        for way in ways:
            own = way.lines[0]['PropertyID']
            if own is not None and own == place and sure:
                if known - {own}:
                    way.reasons.append(why)
                    if named not in (None, own, ctx.prop_by_id.get(own, {}).get('ParentID')):
                        way.doubt(several)
                continue
            foreign = ctx.payee(tx).foreign(tx, own, kind) if place is None and own not in (None, named) and len(ctx.props) > 1 else ''
            if foreign:
                way.doubt(foreign)
                way.lines[0]['PropertyID'] = None           # for another one, and nobody has said yet for which
            elif known - {own} and (own != named or sure):
                if place is not None and own != place and own != named:
                    way.score = max(1, min(way.score, SAFE_SCORE) - 20)         # behind the right one, even if that is in doubt
                way.doubt(several)
            elif own is not None and own != named and len(ctx.props) > 1:
                doubt = ctx.payee(tx).stranger(tx, own, kind)
                if doubt:
                    way.doubt(doubt)


def _settle_lease(ctx: Context, tx, ways: list) -> None:
    """A rule, a word or a receipt knows the flat of a rent at most. The lease that is meant goes into the proposal, for the user to see.
    Safe it is not: this payer has paid nothing for it yet, or :mod:`uimmo.tenant_payments` would know them. Once booked it does."""
    for way in ways:
        line, code = way.lines[0], ctx.cost_by_id[way.lines[0]['CostTypeID']]['Code']
        if code not in TENANCY or line['LeaseID']:
            continue
        found = ctx.tenancies.find(code, line, tx['BookingDate'], tx)
        if found.choice:
            way.details['Unclear'] = True
            way.reasons.append('mehrere Mietverträge sind möglich')
            way.doubt('noch keinem Mietvertrag zugeordnet')
        if not found.lease:
            continue
        line.update(ctx.tenancies.columns(found.lease, code, line, tx['BookingDate'], tx))
        way.title = f'{way.title}: {lease_of.name_of(found.lease)}'
        way.reasons.append(found.why)
        way.doubt('von diesem Zahler kam für den Mietvertrag noch nichts')


def _for_association(ctx: Context, tx) -> str:
    """Why a payment is house money though its purpose names no kind of cost, or ''.

    It goes to an association of flat owners, or to a manager while the house it is for - or, if nothing says which, any house
    of this stock - belongs to several owners."""
    house_money = ctx.cost_by_code.get('HAUSGELD')
    if house_money is None or not _direction_ok(house_money, tx['AmountCents'] > 0, _is_paid_back(tx)):
        return ''
    if names_association(tx['CounterpartyName']):
        why = 'Gegenseite ist eine WEG'
    elif names_association(tx['Purpose']) and _BILLED.isdisjoint(fold(tx['Purpose']).split()):
        why = 'Verwendungszweck nennt eine WEG'
    elif _MANAGER.search(squeeze(tx['CounterpartyName'])) and _has_several_owners(ctx, tx):
        why = 'Hausverwaltung einer WEG'
    else:
        return ''
    said, _ = _keyword_guess(ctx, tx, purpose_only=True)
    return why if said is None or said['Kind'] == 'income' else ''


def _has_several_owners(ctx: Context, tx) -> bool:
    """Does the house a payment is for belong to an association? Without knowing which house: does any?"""
    prop = ctx.prop_by_id.get(guess_property(ctx, tx)[0])
    return bool(ctx.shared) if prop is None else ctx.prop_by_id.get(prop['ParentID'], prop) in ctx.shared


def _keyword_suggestions(ctx: Context, tx) -> list:
    cost_type, hits = _keyword_guess(ctx, tx)
    guesses = [(cost_type, 40 + min(20, 10 * (len(hits) - 1)), 'Stichwort ' + ', '.join(f'„{h}“' for h in hits[:3]))] if hits else []
    for_association = _for_association(ctx, tx)
    if for_association:
        # "Hausverwaltung" says who gets the money and not what for: their own work is the second guess
        guesses = [(ctx.cost_by_code['HAUSGELD'], 40, for_association)] + [(other, 35, why) for other, _, why in guesses]
    supplier, how = _supplier(ctx, tx)
    known, points = ([f'Kontakt {contacts.display_name(supplier)} ({how})'], 10) if supplier else ([], 0)
    return [Suggestion(score + points, 'keyword', kind['Name'], [why, *known, *filter(None, [guess_property(ctx, tx, kind)[1]])],
                       [as_kind(ctx, tx, kind)], key=f"kw{kind['ID']}") for kind, score, why in guesses]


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
                property_id, why = guess_property(ctx, tx, cost_type)
                if why:
                    reasons.append(why)
        period = (doc['PeriodFrom'], doc['PeriodTo']) if doc['PeriodFrom'] else None
        labor, vat = (min(doc[name] or 0, abs(tx['AmountCents'])) for name in ('LaborCents', 'VatCents'))
        title = f"Beleg: {doc['Description'] or doc['CounterpartyName'] or doc['FileName']}"
        out.append(Suggestion(score, 'document', title, reasons,
                              [_line(tx['AmountCents'], cost_type, property_id, None, doc['ContactID'],
                                     (doc['Description'] or tx['Purpose'])[:120], period, labor, vat)],
                              document_id=doc['ID'], key=f"doc{doc['ID']}"))
    return out


def suggest(db, tx, ctx: Context = None) -> list:
    """Ways to book ``tx`` (a row of ``BankTransactions``), best first."""
    ctx = ctx or Context(db)
    by_lease = _tenant_ways(ctx, tx)
    found = by_lease + _transfer_suggestions(ctx, tx)
    by_rule = _rule_suggestions(ctx, tx)
    _settle_property(ctx, tx, by_rule)
    by_rule.sort(key=lambda s: -s.score)
    rivals = len(by_rule) > 1 and by_rule[0].score - by_rule[1].score < 5 and (
        by_rule[0].lines[0]['CostTypeID'], by_rule[0].lines[0]['PropertyID']) != (
        by_rule[1].lines[0]['CostTypeID'], by_rule[1].lines[0]['PropertyID'])
    # what most payments of this payee are booked as was corrected on one of them: a mistake, or that one an exception?
    disputed = bool(by_rule) and by_rule[0].details['Refuted']
    for candidate in by_rule:
        if candidate.details['Refuted']:
            candidate.doubt('zuletzt anders gebucht', 10)
    for candidate in by_rule if disputed else by_rule[:2] if rivals else ():
        # one supplier, two kinds of cost, and nothing in the purpose that tells them apart
        candidate.doubt('mehrere Regeln passen gleich gut')
    by_word = _keyword_suggestions(ctx, tx)
    # "Kaution" says less than "Kaution" of a tenant, however unsure it is what they have paid. And what an owner pays in for a
    # tenant is not private because all the rest from this account was
    theirs = any(way.details['raw'] >= 20 or tx['AmountCents'] > 0 and not way.details['Elsewhere'] for way in by_lease)
    for candidate in by_rule + by_word if by_lease else ():
        cost_type = ctx.cost_by_id[candidate.lines[0]['CostTypeID']]
        private = cost_type['CostGroup'] == 'transfer'
        if theirs and (private or cost_type['Code'] in TENANCY):
            candidate.score = max(1, min(candidate.score, by_lease[0].score - 1))
        elif private:
            candidate.doubt('kann auch zu einem Mietvertrag gehören')
    plain = by_rule + by_word
    plain.sort(key=lambda s: -s.score)
    plain = _document_suggestions(ctx, tx, plain[0] if plain else None) + plain
    _settle_lease(ctx, tx, plain)
    found += plain
    # equal scores: the lease that fits better before the cap at 99, then receipts, then the rule more payments speak for, then by name
    found.sort(key=lambda s: (-s.score, s.kind != 'lease', -s.details['raw'] if s.kind == 'lease' else 0, s.kind != 'document',
                              -s.details.get('raw', 0), s.title))
    unique, seen = [], set()
    for item in found:
        # a rule and a keyword that say the same are one suggestion, not two
        same = tuple((line['CostTypeID'], line['PropertyID'], line['LeaseID'], line['AmountCents'],
                      line['PeriodFrom']) for line in item.lines)
        if item.document_id is None and same in seen:
            continue
        seen.add(same)
        if item.kind == 'lease':
            seen.add(tuple((*entry[:-1], None) for entry in same))         # and one for the same lease without its month says less
        unique.append(item)
    return unique[:6]


def book_safe(db, tx_ids: list) -> dict:
    """Book every listed open transaction whose best suggestion is safe. Returns the counts, ``Kinds`` how many as what.

    In the order of their days: what tenants still owe shows only when all they paid before is booked.
    The context is rebuilt after every booking: a receipt must not be used twice, and a rule
    learned from one booking may make the next one safe.
    """
    from . import banking
    booked, skipped, kinds, ctx = 0, 0, Counter(), Context(db)
    for tx in sorted((banking.get_transaction(db, tx_id) for tx_id in tx_ids), key=lambda tx: (tx['BookingDate'], tx['ID'])):
        if tx['Status'] != 'open':
            continue
        ctx.rows_worked_out = 0                 # that limit is for one page
        found = suggest(db, tx, ctx)
        if found and found[0].safe:
            banking.book(db, tx['ID'], found[0].lines, source='suggestion', document_id=found[0].document_id)
            booked += 1
            kinds[found[0].kinds] += 1
            ctx.booked.add(tx['ID'])
            ctx = Context(db, ctx)
        else:
            skipped += 1
    return {'Booked': booked, 'Skipped': skipped, 'Kinds': dict(kinds)}


# ── the payments of a tenant one after the other ─────────────────────────────

MAX_IN_SEQUENCE, MAX_WORKED_OUT = 200, 1200     # open payments of the same tenants, and of all tenants of a page


def _tenant_ways(ctx: Context, tx) -> list:
    """What a payment of a tenant can be for, best first, in the light of what else they paid - booked or not.

    A payment is worked out as if the others that are still open were booked the way they are proposed. So
    the list of the movements, the page of one of them and that of the lease say the same."""
    if tx['ID'] in ctx.worked_out:
        return ctx.worked_out[tx['ID']]
    if not ctx.in_sequence:
        _find_account(ctx, tx)
    ways = tenant_payments.ways_to_book(ctx, tx)
    if ways and not ctx.in_sequence and tx['Status'] == 'open':
        related = set().union(*(ctx.ledger.related(entry['LeaseID']) for entry in ways[0].lines))
        if not _stands_alone(ctx, tx, ways[0], ctx.open_concerning(related)):
            _work_out(ctx, related)
            if tx['ID'] in ctx.worked_out:
                return ctx.worked_out[tx['ID']]
            for way in ways:                        # too many of them
                way.doubt('andere Zahlungen dieser Mieter sind noch offen')
    return ways


def _stands_alone(ctx: Context, tx, best: Suggestion, rows: list) -> bool:
    """Can a payment be judged without the others that are open? The usual rent of a month can, as long as the day of each
    older one tells its month, and that is another one. Everything else - instalments, debts, what is too much, people of
    whom nobody knows yet when they pay - depends on them."""
    if not (best.safe and best.details['OnlyRent'] and best.details['Month'].plain):
        return len(rows) <= 1
    month = best.details['Month'].start
    before = add_months(month, -1)
    paid_early = not any(ctx.ledger.due(entry['LeaseID'], before) for entry in best.lines)     # then it is for the first month
    taken = (None, month, before) if paid_early else (None, month)
    chain, account = ctx.ledger.chain(best.lines[0]['LeaseID']), clean_iban(tx['CounterpartyIBAN'])
    for row in rows:
        if (row['BookingDate'], row['ID']) < (tx['BookingDate'], tx['ID']):
            if not best.details['Month'].known and clean_iban(row['CounterpartyIBAN']) != account:
                return False                                            # it takes a look whether that was theirs
            known = tenant_payments.known_month(ctx, row, chain[0])
            if known in taken or row['AmountCents'] < 0:                # what came back may have been for this month
                return False
            if row['AmountCents'] == tx['AmountCents'] != sum(ctx.ledger.due(each, known) for each in chain):
                return False                                            # the same sum was more than the rent then
    return True


def _work_out(ctx: Context, related: set) -> tuple:
    """Go through the open payments that concern these leases and count each as it is proposed: first those that are
    just the rent of a month and no older one can change that, so that one odd payment does not push all that follow
    it a month on, then the others, both from the oldest to the newest. What rests on a proposal that needs a look
    is not safe itself.

    Returns ``([(transaction, suggestion)], ledger)``, by day, and keeps the ways to book each one in the context."""
    key = entangled(ctx, related)
    if key in ctx.plans:
        return ctx.plans[key]
    before, found, ledger = ctx.ledger, {}, ctx.ledger.fork()
    if ctx.rows_worked_out >= MAX_WORKED_OUT:
        return [], ledger
    rows = ctx.open_concerning(key)[:MAX_IN_SEQUENCE]
    ctx.rows_worked_out += len(rows)
    ctx.in_sequence, ctx.ledger = True, ledger
    try:
        for usual in (True, False):
            # the leases an older payment may be for that has to wait, those of one that came back, sums with more in them than a rent,
            # and the rents that have to wait
            undecided, back, more, waiting = set(), set(), set(), []
            for tx in rows:
                if tx['ID'] in found:
                    continue
                ways = suggest(ctx.db, tx, ctx)
                best = next((way for way in ways if way.kind == 'lease'), None)
                if best is None:
                    continue
                theirs = set(tenant_payments.recognise(ctx, tx))
                first, month, all_so_far = best is ways[0], best.details['Month'], undecided.isdisjoint(theirs)
                one_story = len({ledger.chain(lease_id)[0] for lease_id in theirs}) == 1            # a flat, and no garage
                paid = clean_iban(tx['CounterpartyIBAN']), tx['AmountCents']
                in_turn = all_so_far or month and month.known and one_story and back.isdisjoint(theirs) \
                    and not any(tenant_payments.comes_first(ctx, older, tx, month) for older in waiting)
                if usual and not (first and best.safe and best.details['OnlyRent'] and month.plain and paid not in more and in_turn):
                    undecided |= theirs
                    if best.details['OnlyRent'] and tx['AmountCents'] < 0:
                        back |= theirs
                    elif len(best.lines) > 1:
                        more.add(paid)
                    if month and tx['AmountCents'] > 0:
                        waiting.append(tx)
                    continue
                ctx.worked_out[tx['ID']] = [way for way in ways if way.kind == 'lease']
                if first or best.score >= 40:
                    # one payment out of turn does not tell when they usually pay
                    ledger.add(tx, best.lines, sure=first and best.safe,
                               month_sure=(all_so_far or not usual) and first and month is not None and not month.against)
                    found[tx['ID']] = best
    finally:
        ctx.in_sequence, ctx.ledger = False, before
    ctx.plans[key] = [(tx, found[tx['ID']]) for tx in rows if tx['ID'] in found], ledger
    return ctx.plans[key]


def entangled(ctx: Context, lease_ids: set) -> frozenset:
    """These leases, and those of other tenants for whom one of the open payments may be as well: two tenants called Kern.
    All of them are worked out together, or each side would claim the same payment."""
    while True:
        for tx in list(ctx.open_concerning(lease_ids)):
            _find_account(ctx, tx)
        found = {lease_id for tx in ctx.open_concerning(lease_ids) for lease_id in tenant_payments.recognise(ctx, tx)}
        if found <= lease_ids:
            return frozenset(lease_ids)
        lease_ids = lease_ids.union(*map(ctx.ledger.related, found))


def _find_account(ctx: Context, tx) -> None:
    """The account of a payment that names nobody may be one from which others that are open name a tenant.
    Then it is likely theirs as well - unless it has paid for other tenants too, as that of an authority does, or
    more goes there than comes from there: a supplier may name a tenant when money comes back."""
    iban = clean_iban(tx['CounterpartyIBAN'])
    if not iban or iban in ctx.accounts_seen or iban in ctx.own_ibans or iban in ctx.leases_by_iban:
        return
    ctx.accounts_seen.add(iban)
    rows = ctx.open_rows.get(iban, [])[:MAX_IN_SEQUENCE]
    coming = [row for row in rows if row['AmountCents'] > 0]
    found = {lease_id for row in (coming if len(coming) * 2 > len(rows) else ())
             for lease_id, known in tenant_payments.recognise(ctx, row).items() if known.score >= 30}
    if found:
        found |= {row['LeaseID'] for row in ctx.db.q(
            'SELECT DISTINCT b.LeaseID FROM Bookings b JOIN BankTransactions t ON t.ID = b.TransactionID '
            'WHERE t.CounterpartyIBAN = ? AND b.LeaseID IS NOT NULL', (iban,)) if row['LeaseID'] in ctx.lease_by_id}
        if all(found <= ctx.ledger.related(lease_id) for lease_id in found):
            ctx.same_account[iban] = {each for lease_id in found for each in ctx.ledger.chain(lease_id)}
            ctx._concerning.clear()
            ctx._told.clear()
            for row in (tx, *ctx.open_rows.get(iban, ())):
                ctx.recognised.pop(row['ID'], None)


def plan(db, lease_id, ctx: Context = None) -> tuple:
    """What the tenants of a lease have paid and nobody has booked yet, oldest first, and how it can be booked:
    ``([(transaction, suggestion)], ledger)``. The ledger counts all of it as if it were booked. Of very many
    payments it is the oldest ``MAX_IN_SEQUENCE``."""
    ctx = ctx or Context(db)
    related = ctx.ledger.related(lease_id)
    found, ledger = _work_out(ctx, related)
    return [(tx, best) for tx, best in found if not related.isdisjoint(entry['LeaseID'] for entry in best.lines)], ledger


def book_planned(db, lease_id, shown: dict) -> list:
    """Book payments the way :func:`plan` proposes them, all that are named or none, and return them.

    ``shown``: transaction ID -> the mark (``Suggestion.mark``) of what the user was shown for it. A proposal that is
    another one by now - somebody has booked, imported or corrected something in the meantime - is not booked."""
    from . import banking
    if not shown:
        raise ValidationError('Bitte mindestens eine Zahlung ankreuzen.')
    with db.tx():
        chosen = [(tx, best) for tx, best in plan(db, lease_id)[0] if shown.get(tx['ID']) == best.mark]
        if len(chosen) < len(shown):
            raise ValidationError('Seit die Liste gezeigt wurde, hat sich etwas geändert. Gebucht ist noch nichts: '
                                  'Bitte die Aufteilung noch einmal ansehen.')
        for tx, best in chosen:
            banking.book(db, tx['ID'], best.lines, source='suggestion')
    return [tx for tx, _ in chosen]
