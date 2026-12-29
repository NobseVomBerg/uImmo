# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Papers and payments: what was paid on a document, and which documents a payment has.

One paper may have many payments - a yearly bill its instalments and the rest at the end, a contract
whatever was paid on it, a tenancy agreement the rents - and one payment several papers: the offer, the
bill, the receipt. So the user can choose from both sides. What fits is named with its reasons and comes
first; nothing is linked or booked before it has been ticked.

A payment is a movement of an account ('Transaction') or, paid in cash, a booking without one ('Booking').
"""
import datetime

from .. import banking, contacts, files, leases, money, suggest
from ..choices import document_group
from ..errors import NotFound, ValidationError
from ..lease_of import Unclear
from ..util import clean_iban, fmt_date, fold, squeeze, to_date, tokens
from .contract import is_contract, leases_of

SAME_AMOUNT, NUMBER, ON_THIS_LEASE = 'gleicher Betrag', 'Verwendungszweck nennt ', 'für diesen Mietvertrag gebucht'
#: how long after a bill its payment may come, and how far around a paper without a period its payments lie
_LATE, _AROUND = datetime.timedelta(days=180), datetime.timedelta(days=366)
#: the kind of cost of a paper that names none itself
_USUAL_COST = {'operating_statement': 'BK_ABRECHNUNG', 'weg_statement': 'HAUSGELD', 'budget': 'HAUSGELD'}


def _name(text) -> set:
    """The words of a name. "Stadt" is one of them here: a town is not its waterworks."""
    words = tokens(text)
    return words | {'stadt', 'gemeinde'} & set(fold(text).split()) if words else words


class Payee:
    """Who is paid on a document, or who pays on it, as payments show it: bank accounts, numbers, names."""

    def __init__(self, db, doc):
        doc = files.as_typed(doc)
        self.amount = abs(doc['AmountCents']) if doc['AmountCents'] else None
        people, numbers = [doc['ContactID']], [doc['InvoiceNumber']]
        if document_group(doc['DocumentTypes']) == 'standing':
            for lease_id in leases_of(db, doc['ID']):               # the rent comes from the tenants
                numbers.append(leases.get(db, lease_id)['Reference'])
                people += [person['ID'] for person in leases.tenants(db, lease_id)]
        self.ibans, self.names = {clean_iban(doc['CounterpartyIBAN'])}, [(_name(doc['CounterpartyName']), set())]
        known = [person for person in (db.get('Contacts', key) for key in dict.fromkeys(people) if key) if person is not None]
        for person in known:
            self.ibans |= set(contacts.ibans(db, person['ID']))
            # a surname is enough until somebody else has it too
            others = {row['ID'] for row in db.q("SELECT ID FROM Contacts WHERE LastName = ? COLLATE NOCASE AND LastName <> ''",
                                                (person['LastName'],))} - {each['ID'] for each in known}
            self.names.append((_name(person['LastName'] or person['Company']), tokens(person['FirstName']) if others else set()))
            self.names += [(_name(word), set()) for word in person['MatchText'].split(',')]          # a former name, say
        self.ibans.discard('')
        self.names = [(words, first) for words, first in self.names if words]
        self.numbers = {squeeze(number): number for number in numbers if len(squeeze(number)) >= 4}

    def reasons(self, tx) -> list:
        """What a payment has in common with the document."""
        found = [SAME_AMOUNT] if self.amount and abs(tx['AmountCents']) == self.amount else []
        if clean_iban(tx['CounterpartyIBAN']) in self.ibans:
            found.append('Bankverbindung')
        purpose = squeeze(tx['Purpose'])
        found += [f'{NUMBER}{number}' for mark, number in self.numbers.items() if mark in purpose][:1]
        name = _name(tx['CounterpartyName'])
        # one name holds the other whole: a single word they share may be the place or the trade
        if name and any((words <= name or name <= words) and (not first or first & name) for words, first in self.names):
            found.append('Name')
        return found


def fits(reasons: list) -> bool:
    """An equal amount alone proves nothing."""
    return any(reason != SAME_AMOUNT for reason in reasons)


# ── the payments of a document ───────────────────────────────────────────────

def payments_of(db, document_id) -> list:
    """What was paid on a document, newest first: ``EntityType`` and ``EntityID`` of the link and what a list shows."""
    return [dict(r) for r in db.q(
        "SELECT l.EntityType, l.EntityID, t.BookingDate, t.AmountCents, t.CounterpartyName AS Name, t.Purpose, t.Status "
        "FROM DocumentLinks l JOIN BankTransactions t ON t.ID = l.EntityID WHERE l.DocumentID = ? AND l.EntityType = 'Transaction' "
        "UNION ALL SELECT l.EntityType, l.EntityID, b.BookingDate, b.AmountCents, c.Name, b.Text, 'booked' "
        'FROM DocumentLinks l JOIN Bookings b ON b.ID = l.EntityID JOIN CostTypes c ON c.ID = b.CostTypeID '
        "WHERE l.DocumentID = ? AND l.EntityType = 'Booking' ORDER BY 3 DESC, 2 DESC", (document_id, document_id))]


def rents_of(db, doc):
    """What is booked to the leases of a tenancy agreement: ``[(lease ID, bookings, sum)]``."""
    if not is_contract(doc):
        return []
    return [(lease_id, *tuple(db.one('SELECT COUNT(*), COALESCE(SUM(AmountCents), 0) FROM Bookings WHERE LeaseID = ?', (lease_id,))))
            for lease_id in leases_of(db, doc['ID'])]


def matching_transactions(db, doc, limit: int = 5) -> list:
    """Bank transactions of the amount of a document that fit it in more than that, best first:
    ``[{'tx', 'score', 'reasons'}]``. Transactions the document is already attached to are left out."""
    if doc['AmountCents'] is None:
        return []
    out = []
    rows = db.q(
        "SELECT t.*, a.Name AS AccountName FROM BankTransactions t JOIN BankAccounts a ON a.ID = t.BankAccountID "
        "WHERE ABS(t.AmountCents) = ? AND t.Status <> 'ignored' AND NOT EXISTS (SELECT 1 FROM DocumentLinks l "
        "WHERE l.DocumentID = ? AND l.EntityType = 'Transaction' AND l.EntityID = t.ID)",
        (abs(doc['AmountCents']), doc['ID']))
    for row in rows:
        score, reasons = suggest.document_score(dict(row), doc)
        if score:
            out.append({'tx': dict(row), 'score': score, 'reasons': reasons})
    out.sort(key=lambda m: (-m['score'], m['tx']['BookingDate']))
    return out[:limit]


def _days_of(doc) -> tuple:
    """The first and the last day on which any payment to the payee is one on this document.

    The instalments of a bill lie in its period: the next one is for the next bill already. A bill in advance is also paid
    before its period, and one without a period says nothing. On a contract everything is paid while it runs, on a
    statement for a tenant only what comes after it."""
    date, first, last = (to_date(doc[name]) for name in ('DocumentDate', 'PeriodFrom', 'PeriodTo'))
    if 'operating_statement' in doc['DocumentTypes'].split(','):
        return date, date + _AROUND
    if document_group(doc['DocumentTypes']) != 'bill':
        return first or datetime.date.min, last or datetime.date.max
    return (min(first, date), last) if first and last else (date - _AROUND, date + _AROUND)


def movements_for(db, doc) -> dict:
    """The bank transactions that fit a document whatever their amount - the instalments of a bill, the payments on a
    contract - and are not put to it yet, with the reasons: ``{transaction ID: reasons}``. What names the bill or has its
    amount fits after its period too: the rest of a yearly bill. What is booked as another kind of cost does not: one
    supplier may send a bill for water and one for gas."""
    of_lease = leases_of(db, doc['ID']) if is_contract(doc) else []
    if of_lease:
        return _movements_of_tenants(db, doc, of_lease)
    doc = files.as_typed(doc)
    payee, (first, last) = Payee(db, doc), _days_of(doc)
    date, found = to_date(doc['DocumentDate']), {}
    other = _booked_otherwise(db, doc)
    for row in db.q("SELECT t.* FROM BankTransactions t WHERE t.Status <> 'ignored' AND NOT EXISTS (SELECT 1 FROM DocumentLinks l "
                    "WHERE l.DocumentID = ? AND l.EntityType = 'Transaction' AND l.EntityID = t.ID)", (doc['ID'],)):
        day, reasons = to_date(row['BookingDate']), payee.reasons(row)
        named = any(reason == SAME_AMOUNT or reason.startswith(NUMBER) for reason in reasons)
        if fits(reasons) and (named or row['ID'] not in other) and (first <= day <= last or named and date <= day <= date + _LATE):
            found[row['ID']] = reasons
    return found


def _movements_of_tenants(db, doc, lease_ids: list) -> dict:
    """The same for a tenancy agreement: what is booked on its lease or, still open, proposed for it."""
    found, ctx = {}, suggest.Context(db)
    for lease_id in lease_ids:
        found.update({row['TransactionID']: [ON_THIS_LEASE] for row in db.q(
            'SELECT DISTINCT TransactionID FROM Bookings WHERE LeaseID = ? AND TransactionID IS NOT NULL', (lease_id,))})
        found.update({tx['ID']: best.reasons for tx, best in suggest.plan(db, lease_id, ctx)[0]
                      if any(line['LeaseID'] == lease_id for line in best.lines)})
    linked = {paid['EntityID'] for paid in payments_of(db, doc['ID']) if paid['EntityType'] == 'Transaction'}
    return {tx_id: reasons for tx_id, reasons in found.items() if tx_id not in linked}


def _booked_otherwise(db, doc) -> set:
    """The bank transactions booked as other kinds of cost than the one of a document; none if it has none itself."""
    if not doc['CostTypeID']:
        return set()
    return {row['TransactionID'] for row in db.q(
        'SELECT TransactionID FROM Bookings WHERE TransactionID IS NOT NULL GROUP BY TransactionID HAVING SUM(CostTypeID = ?) = 0',
        (doc['CostTypeID'],))}


# ── the documents of a payment ───────────────────────────────────────────────

def payment(db, entity_type: str, entity_id) -> dict:
    """A payment of either kind with the columns of a bank transaction."""
    if entity_type == 'Transaction':
        return banking.get_transaction(db, entity_id)
    row = db.get('Bookings', entity_id) if entity_type == 'Booking' else None
    if row is None or row['TransactionID'] is not None:
        raise NotFound('booking')
    person = db.get('Contacts', row['ContactID']) if row['ContactID'] else None
    return {'ID': row['ID'], 'BookingDate': row['BookingDate'], 'AmountCents': row['AmountCents'], 'Purpose': row['Text'],
            'CounterpartyName': contacts.display_name(person) if person else '', 'CounterpartyIBAN': '', 'Status': 'booked'}


def documents_for(db, entity_type: str, entity_id, rows: list = None) -> list:
    """The documents that fit a payment and are not put to it yet, best first: ``[{'doc', 'score', 'reasons'}]``.

    A bill of the same amount comes first, with its score. Then, without one, whatever has the same payee: a contract,
    or a yearly bill for one of its instalments. ``rows``: only these documents."""
    paid = payment(db, entity_type, entity_id)
    linked = {doc['ID'] for doc in files.linked_to(db, 'Documents', entity_type, entity_id)}
    booked = {row['CostTypeID'] for row in db.q('SELECT CostTypeID FROM Bookings WHERE ' + (
        'TransactionID = ?' if entity_type == 'Transaction' else 'ID = ?'), (entity_id,))}
    day, found, of_tenants = to_date(paid['BookingDate']), [], None
    for doc in map(files.as_typed, rows if rows is not None else db.q('SELECT * FROM Documents')):
        group = document_group(doc['DocumentTypes'])
        if doc['ID'] in linked or group == 'file':
            continue
        of_lease = leases_of(db, doc['ID']) if is_contract(doc) else []
        score, reasons = suggest.document_score(paid, doc) if group == 'bill' else (0, [])
        if of_lease:
            # what is booked on a lease belongs to its contract without a link: see ``contracts_of``
            of_tenants = _proposed_leases(db, paid) if of_tenants is None else of_tenants
            reasons = next((of_tenants[lease_id] for lease_id in of_lease if lease_id in of_tenants), [])
        elif not score:
            reasons = Payee(db, doc).reasons(paid)
            if booked and doc['CostTypeID'] and doc['CostTypeID'] not in booked and not any(r.startswith(NUMBER) for r in reasons):
                continue                                    # paid for something else: see ``movements_for``
        if score or of_lease and reasons or fits(reasons):
            found.append(((-score, abs((to_date(doc['DocumentDate']) - day).days), -doc['ID']), doc, score, reasons))
    found.sort(key=lambda entry: entry[0])
    return [{'doc': doc, 'score': score, 'reasons': reasons} for _, doc, score, reasons in found]


def _proposed_leases(db, paid: dict) -> dict:
    """The leases an open bank transaction is proposed for, with the reasons."""
    best = next((way for way in suggest.suggest(db, paid) if way.kind == 'lease'), None) if paid['Status'] == 'open' else None
    return {line['LeaseID']: best.reasons for line in best.lines} if best else {}


def contracts_of(db, entity_type: str, entity_id) -> list:
    """The tenancy agreements a payment belongs to through the leases it is booked on, without those it is linked to."""
    column = 'TransactionID' if entity_type == 'Transaction' else 'ID'
    return [doc for doc in map(dict, db.q(
        "SELECT * FROM Documents d WHERE d.ID IN (SELECT l.DocumentID FROM DocumentLinks l JOIN Bookings b ON b.LeaseID = l.EntityID "
        f"WHERE l.EntityType = 'Lease' AND b.{column} = ?) AND NOT EXISTS (SELECT 1 FROM DocumentLinks k WHERE k.DocumentID = d.ID "
        'AND k.EntityType = ? AND k.EntityID = ?) ORDER BY d.DocumentDate, d.ID', (entity_id, entity_type, entity_id))) if is_contract(doc)]


# ── linking and booking ──────────────────────────────────────────────────────

def booked_as(db, doc) -> dict:
    """What payments on a document are booked as if the user says nothing else: the cost type of the document or the usual
    one of its kind, and its property."""
    code = next((_USUAL_COST[code] for code in doc['DocumentTypes'].split(',') if code in _USUAL_COST), '')
    return {'CostTypeID': doc['CostTypeID'] or db.val('SELECT ID FROM CostTypes WHERE Code = ? AND IsActive = 1', (code,)),
            'PropertyID': doc['PropertyID']}


def _shares(doc, paid: list) -> dict:
    """What a bill says beside its amount, for the payments it is put to: ``{transaction ID: columns of the booking}``.

    Its period, its labour share and its tax belong to the one payment of its amount. Several that add up to it share the
    labour and the tax, and the period too if that lies within one year. Instalments get neither: nothing says which part of the period they are for,
    and without one a booking counts for the day it was paid."""
    out = {tx['ID']: {} for tx in paid}
    if document_group(doc['DocumentTypes']) != 'bill' or not doc['AmountCents']:
        return out
    total = abs(doc['AmountCents'])
    within = {name: min(doc[name] or 0, total) for name in ('LaborCents', 'VatCents')}
    period = {'PeriodFrom': doc['PeriodFrom'], 'PeriodTo': doc['PeriodTo']}
    whole = [tx for tx in paid if abs(tx['AmountCents']) == total]
    if len(whole) == 1:
        out[whole[0]['ID']] = {**period, **within}
    elif len(paid) > 1 and abs(sum(tx['AmountCents'] for tx in paid)) == total:
        same = period if (doc['PeriodFrom'] or '')[:4] == (doc['PeriodTo'] or doc['PeriodFrom'] or '')[:4] else {}
        out = {tx['ID']: dict(same) for tx in paid}
        for name, cents in within.items():
            for tx, share in zip(paid, money.allocate(cents, [abs(tx['AmountCents']) for tx in paid])):
                out[tx['ID']][name] = share
    return out


def _booking(db, doc, book: dict) -> dict:
    """The part of a booking that is the same for all payments on a document."""
    if not book['CostTypeID']:
        raise ValidationError('Zum Buchen bitte eine Kostenart wählen.')
    of_lease = leases_of(db, doc['ID']) if document_group(doc['DocumentTypes']) == 'standing' else []
    return {**book, 'ContactID': doc['ContactID'], 'LeaseID': of_lease[0] if len(of_lease) == 1 else None}


def attach(db, document_id, tx_ids: list, book: dict = None) -> dict:
    """Put a document to bank transactions, to all of them or to none. ``book``: also book the open ones among them, as
    this ``CostTypeID`` and ``PropertyID`` (see ``booked_as``); what is booked already stays as it is. Returns how many
    were ``{'Linked', 'Booked'}`` and how many of those bookings are for days of two years (``'Crossing'``)."""
    doc = db.get('Documents', document_id)
    if doc is None:
        raise NotFound('document')
    paid = banking.ticked(db, tx_ids)
    waiting = [tx for tx in paid if tx['Status'] == 'open'] if book else []
    if waiting and is_contract(doc):
        raise ValidationError('Mieten werden unter „Zahlungen der Mieter“ oder an der Kontobewegung gebucht, nicht am Vertrag. '
                              'Bitte hier nur verknüpfen.')
    common = _booking(db, doc, book) if waiting else {}
    shares = _shares(doc, paid)
    known = {p['EntityID'] for p in payments_of(db, document_id) if p['EntityType'] == 'Transaction'}
    with db.tx():
        for tx in paid:
            files.add_link(db, 'Documents', document_id, 'Transaction', tx['ID'], rename=False)
        for tx in waiting:
            text = (doc['Description'] if shares[tx['ID']] else tx['Purpose']) or doc['Description'] or tx['Purpose']
            try:
                banking.book(db, tx['ID'], [{'AmountCents': tx['AmountCents'], 'Text': text[:300], **common, **shares[tx['ID']]}],
                             source='document')
            except Unclear:
                raise ValidationError(f"Zur Zahlung vom {fmt_date(tx['BookingDate'])} ist der Mietvertrag nicht klar. Bitte hier nur verknüpfen "
                                      'und an der Kontobewegung buchen.') from None
    crossing = sum(len(banking.split_by_year({'AmountCents': tx['AmountCents'], **shares[tx['ID']]})) > 1 for tx in waiting)
    return {'Linked': len({tx['ID'] for tx in paid} - known), 'Booked': len(waiting), 'Crossing': crossing}


def pay_in_cash(db, document_id) -> int:
    """Book a bill that was paid without a bank account, as what it says, and put it to that booking. Returns its ID."""
    doc = db.get('Documents', document_id)
    if doc is None:
        raise NotFound('document')
    if document_group(doc['DocumentTypes']) != 'bill' or not doc['AmountCents']:
        raise ValidationError('Für die Barzahlung fehlt der Betrag. Bitte oben eintragen und speichern.')
    line = _booking(db, doc, booked_as(db, doc))
    spent = db.get('CostTypes', line['CostTypeID'])['Kind'] != 'income'
    with db.tx():
        try:
            booking_id = banking.save_manual_booking(db, None, {
                **line, 'BookingDate': doc['DocumentDate'], 'AmountCents': -abs(doc['AmountCents']) if spent else abs(doc['AmountCents']),
                'Text': doc['Description'], 'PeriodFrom': doc['PeriodFrom'], 'PeriodTo': doc['PeriodTo'],
                **{name: min(doc[name] or 0, abs(doc['AmountCents'])) for name in ('LaborCents', 'VatCents')}})
        except Unclear:
            raise ValidationError('Der Mietvertrag dazu ist nicht klar. Bitte die Barzahlung im Journal buchen und das Dokument dort '
                                  'verknüpfen.') from None
        files.add_link(db, 'Documents', document_id, 'Booking', booking_id, rename=False)
    return booking_id
