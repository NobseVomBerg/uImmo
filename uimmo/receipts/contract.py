# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The way from an uploaded tenancy agreement to its lease.

A contract among the documents is a paper; what rent is due, who pays and how costs are spread
follows from the lease. So a contract without a lease is not finished, whatever its status says:
it waits (``lease_documents``), and the pages lead on from it.

``lease_draft`` fills the form of the lease with all that is known - first what the user typed at
the document or linked it to, then what the reader made of its text. Nothing of it is stored
before he saves that form; ``finish_lease`` then puts the paper to the lease and completes it. Who
only wants to keep the paper of a tenancy long ended says so (``file_only``), and it waits no longer.
"""
from dataclasses import dataclass, field

from .. import contacts, files, leases, properties
from ..errors import NotFound
from ..util import fold, overlap, to_date
from . import lease, rules

MAX_TENANTS = 3
MAX_OFFERED = 3                 # leases a paper may belong to
FAR = '9999-12-31'

#: what the reader calls a value -> the column of the lease or of its first rent
COLUMNS = {'property_id': 'PropertyID', 'reference': 'Reference', 'start': 'StartDate', 'end': 'EndDate',
           'cold_rent': 'ColdRentCents', 'operating_advance': 'OperatingAdvanceCents',
           'heating_advance': 'HeatingAdvanceCents', 'other': 'OtherCents', 'deposit': 'DepositCents', 'persons': 'Persons'}


#: SQL: a document ``d`` is a tenancy agreement whose lease is still to be made (``needs_lease`` for lists)
WAITING = ("((',' || d.DocumentTypes || ',') LIKE '%,lease,%' AND d.IsFiledOnly = 0 AND NOT EXISTS (SELECT 1 FROM "
           "DocumentLinks w WHERE w.DocumentID = d.ID AND w.EntityType = 'Lease'))")


@dataclass
class Draft:
    """What the form of a new lease is filled with."""
    values: dict = field(default_factory=dict)      # column -> value, without the tenants
    tenants: list = field(default_factory=list)     # contact IDs; a dict (see ``lease.people_in``) for who is no contact yet
    reading: lease.LeaseReading = None              # what the contract says, to show beside it
    notes: list = field(default_factory=list)
    leases: list = field(default_factory=list)      # rows of ``leases.list_all`` the paper may belong to


def is_contract(doc) -> bool:
    return 'lease' in (doc['DocumentTypes'] or '').split(',')


def lease_of(db, doc):
    """What a tenancy agreement says about the lease (``lease.LeaseReading``), or None for any
    other document. Like ``statement_of`` it works on the text kept when the document was
    read; a contract without one gives a reading with nothing but a note."""
    return _reading(db, doc, rules.ReadContext(db)) if is_contract(doc) else None


def _reading(db, doc, ctx) -> lease.LeaseReading:
    row = db.one('SELECT Text FROM DocumentTexts WHERE DocumentID = ?', (doc['ID'],))
    return lease.read(row['Text'] if row else '', ctx)


# ── which contracts wait ─────────────────────────────────────────────────────

def leases_of(db, document_id) -> list:
    """The IDs of the leases a document is linked to."""
    return [r['EntityID'] for r in db.q("SELECT EntityID FROM DocumentLinks WHERE DocumentID = ? AND EntityType = 'Lease' "
                                        'ORDER BY EntityID', (document_id,))]


def needs_lease(db, doc) -> bool:
    """Whether a document is a tenancy agreement whose lease is still to be made."""
    return is_contract(doc) and not doc['IsFiledOnly'] and not leases_of(db, doc['ID'])


def lease_documents(db, property_ids=None) -> list:
    """The tenancy agreements that wait for their lease, newest first. ``property_ids``: only those
    of these properties (by their own property or a link)."""
    rows = [dict(r) for r in db.q(f'SELECT d.* FROM Documents d WHERE {WAITING} ORDER BY d.DocumentDate DESC, d.ID DESC')]
    if property_ids is None:
        return rows
    wanted = set(property_ids)
    return [row for row in rows if row['PropertyID'] in wanted or wanted & set(_linked(db, row['ID'], 'Property'))]


def _linked(db, document_id, entity_type: str) -> list:
    return [r['EntityID'] for r in db.q('SELECT EntityID FROM DocumentLinks WHERE DocumentID = ? AND EntityType = ? '
                                        'ORDER BY EntityID', (document_id, entity_type))]


# ── the draft of the lease ───────────────────────────────────────────────────

def lease_draft(db, doc, property_id=None) -> Draft:
    """What the form of a new lease is filled with from a document. ``property_id``: the unit whose
    page led here; it counts before everything the document says."""
    ctx = rules.ReadContext(db)
    reading = _reading(db, doc, ctx) if is_contract(doc) else None
    typed = doc['Status'] == 'confirmed'            # before that its columns hold guesses of the reader, not the user's words
    out = Draft(reading=reading)
    if reading is not None:
        out.values = {column: reading.get(name) for name, column in COLUMNS.items() if name in reading.fields}
        out.notes = list(reading.notes)
    if typed:
        out.values.update({column: doc[name] for name, column in (('PeriodFrom', 'StartDate'), ('PeriodTo', 'EndDate'))
                           if doc[name]})
    unit = _unit(db, doc, property_id, typed, out.values.pop('PropertyID', None))
    if unit:
        out.values['PropertyID'] = unit
        out.notes = [note for note in out.notes if not note.endswith(lease.CHOOSE_UNIT)]
    out.tenants = _tenants(db, doc, reading, typed, unit, ctx, out.notes)
    out.leases = _candidates(db, unit, out)
    return out


def _unit(db, doc, wanted, typed: bool, read):
    """The unit the lease is for: one that can be let, not a house with units."""
    def rentable(property_id) -> bool:
        return bool(property_id) and db.get('Properties', property_id) is not None and not properties.has_units(db, property_id)

    if rentable(wanted):
        return wanted
    if typed and rentable(doc['PropertyID']):
        return doc['PropertyID']
    linked = [property_id for property_id in _linked(db, doc['ID'], 'Property') if rentable(property_id)]
    if len(linked) == 1:
        return linked[0]
    return next((property_id for property_id in (read, doc['PropertyID']) if rentable(property_id)), None)


def _tenants(db, doc, reading, typed: bool, unit, ctx, notes: list) -> list:
    """Contacts first - chosen at the document, linked to it, found in the text - then whoever else
    the contract names."""
    top = properties.top_of(db, unit)['ID'] if unit else None
    owners = {row['ContactID'] for prop in {unit, top} - {None} for row in properties.ownerships(db, property_id=prop)}
    known = {contact['ID']: contact for contact in ctx.contacts}

    def can_rent(contact) -> bool:
        """The landlord and a firm he works with may well be linked to a contract; they rent nothing."""
        return contact['ID'] not in owners and (contact['IsTenant'] or not (contact['IsOwner'] or contact['IsSupplier']))

    chosen = ([doc['ContactID']] if typed and doc['ContactID'] else []) + _linked(db, doc['ID'], 'Contact')
    chosen = [contact_id for contact_id in dict.fromkeys(chosen) if contact_id in known and can_rent(known[contact_id])]
    chosen = list(dict.fromkeys(chosen + (reading.get('tenants', []) if reading else [])))[:MAX_TENANTS]
    others = _not_covered(reading.people if reading else [], [_words(known[contact_id]) for contact_id in chosen])
    others = others[:MAX_TENANTS - len(chosen)]
    if others:
        notes[:] = [note for note in notes if not note.startswith(lease.NAMED)]      # they stand in the form now
    for person in others:
        like = [contacts.display_name(contact) for contact in ctx.contacts if _resembles(contact, person)]
        if like:
            notes.append(f"„{contacts.display_name({'Company': '', **person})}“ steht hier als neuer Kontakt. Es gibt schon: "
                         f"{' / '.join(like[:3])}. Ist das dieselbe Person, bitte diese in der Liste wählen.")
    return chosen + others


def _words(contact) -> set:
    return set(fold(contacts.display_name(contact)).split())


def _not_covered(people: list, chosen: list) -> list:
    """Those of the people a contract names who are none of the chosen contacts (sets of words).

    One contact may be two of them ("Eheleute Rita und Georg Vogt"). And a contact is written its own
    way ("Lena-Marie Vogt" for "Lena Vogt"), so one that is nobody's exact match stands for whoever
    resembles him most. If he resembles nobody, the user knows better than the contract who rents, and
    nobody is added to his choice."""
    def name(person) -> set:
        return set(fold(f"{person['FirstName']} {person['LastName']}").split())

    left = list(people)
    loose = []
    for words in chosen:
        others = [person for person in left if not name(person) <= words]
        if len(others) == len(left):
            loose.append(words)
        left = others
    for words in loose:
        shared = [(len(words & name(person)), -index) for index, person in enumerate(left)]
        best = max(shared, default=(0, 0))
        if not best[0]:
            return []
        left.pop(-best[1])
    return left


def _resembles(contact, person) -> bool:
    """The same last name and a first name in common."""
    if person['Salutation'] == 'Firma' or not contact['LastName'] or fold(contact['LastName']) != fold(person['LastName']):
        return False
    return bool(set(fold(contact['FirstName']).split()) & set(fold(person['FirstName']).split()))


def _candidates(db, unit, draft: Draft) -> list:
    """The leases that exist already and that a paper may belong to: of the same unit at the same
    time, or, where the unit is not known, of the same people. The likeliest first: the same
    people, then the start nearest to that of the contract, without one the latest."""
    start, end = draft.values.get('StartDate'), draft.values.get('EndDate')
    people = {tenant for tenant in draft.tenants if isinstance(tenant, int)}
    found = []
    for row in leases.list_all(db, property_ids=[unit] if unit else None):
        same = bool(people & {tenant['ID'] for tenant in leases.tenants(db, row['ID'])})
        if unit and (not start or overlap(row['StartDate'], row['EndDate'], start, max(start, end or FAR))) or not unit and same:
            begins = to_date(row['StartDate'])
            away = abs((begins - to_date(start)).days) if start else -begins.toordinal()
            found.append((not same, away, row['ID'], row))
    return [row for *_, row in sorted(found)[:MAX_OFFERED]]


# ── the end of the way ───────────────────────────────────────────────────────

def finish_lease(db, document_id, lease_id) -> None:
    """Put a document to the lease it is the contract of and complete it: that user, unit and time
    are known now. What he typed at the document himself stays."""
    doc, row = db.get('Documents', document_id), leases.get(db, lease_id)
    if doc is None:
        raise NotFound('document')
    typed = doc['Status'] == 'confirmed'
    tenants = leases.tenants(db, lease_id)
    known = {'PropertyID': row['PropertyID'], 'ContactID': tenants[0]['ID'] if tenants else None,
             'PeriodFrom': row['StartDate'], 'PeriodTo': row['EndDate']}
    values = {column: value for column, value in known.items() if not (typed and doc[column])}
    if doc['DocumentTypes'] in ('', 'other'):
        values['DocumentTypes'] = 'lease'
    with db.tx():
        files.add_link(db, 'Documents', document_id, 'Lease', lease_id, rename=False)
        if not _linked(db, document_id, 'Property'):
            files.add_link(db, 'Documents', document_id, 'Property', row['PropertyID'], rename=False)
        db.update('Documents', document_id, {**values, 'Status': 'confirmed', 'IsFiledOnly': 0})
        db.log('update', 'Documents', document_id, 'Mietvertrag')
        files.refresh_name(db, 'Documents', document_id)


def file_only(db, document_id, on: bool = True) -> None:
    """Keep a document without what is expected of it: a contract without a lease, a bill without a payment. ``on``:
    False to expect it again."""
    if db.get('Documents', document_id) is None:
        raise NotFound('document')
    with db.tx():
        db.update('Documents', document_id, {'Status': 'confirmed', 'IsFiledOnly': 1} if on else {'IsFiledOnly': 0})
        db.log('update', 'Documents', document_id, 'nur abgelegt' if on else 'wieder offen')
        files.refresh_name(db, 'Documents', document_id)
