# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Several bank transactions in one go: those a user has ticked in the list.

``book``    the open ones become bookings of one kind of cost
``change``  what is booked gets another kind of cost, another property or both
``reopen``  bookings are taken back

Each does this one thing and leaves all other rows alone: one tick too many must not book over a year of work. What was
left alone is counted with its reason, so that the page can say so. Every booking goes through :mod:`uimmo.banking` like
one made by hand - with its checks, and with what it teaches.
"""
from collections import Counter
from dataclasses import dataclass, field

from . import banking, lease_of, leases, suggest
from .errors import ValidationError

#: why a row was left alone
OPEN, BOOKED, IGNORED, SPLIT, LEASE, TENANT, UNCLEAR, SAME, NOTHING = \
    'open', 'booked', 'ignored', 'split', 'lease', 'tenant', 'unclear', 'same', 'nothing'


@dataclass
class Done:
    count: int = 0
    before: Counter = field(default_factory=Counter)        # change: the names of the kinds of cost the bookings had
    places: Counter = field(default_factory=Counter)        # the IDs of the properties the app found for them, None for none
    leases: Counter = field(default_factory=Counter)        # the leases it found, by name
    left: Counter = field(default_factory=Counter)          # reason -> rows
    rest: list = field(default_factory=list)                # the IDs of those rows another button would work on

    def leave(self, tx: dict, reason: str) -> None:
        self.left[reason] += 1
        if reason not in (SAME, IGNORED, NOTHING):
            self.rest.append(tx['ID'])

    def book(self, db, tx: dict, line: dict) -> bool:
        """Book a payment in this line, or leave it alone if it is a rent and nobody can tell for which lease."""
        try:
            banking.book(db, tx['ID'], [line])
        except lease_of.Unclear:
            self.leave(tx, UNCLEAR)
            return False
        self.count += 1
        lease_id = db.val('SELECT LeaseID FROM Bookings WHERE TransactionID = ?', (tx['ID'],)) if not line.get('LeaseID') else None
        self.leases.update([leases.label(db, leases.get(db, lease_id))] if lease_id else [])
        return True


def book(db, tx_ids: list, cost_type_id, property_id=None) -> Done:
    """Book the open ones as one kind of cost, each in one line with its purpose as the text. Without ``property_id`` each
    goes to the property the app recognises for it, or to none.

    A rent needs its lease and its month, and a deposit its lease. What the app takes for a payment of a tenant is therefore
    not booked as one of these here: that is done on the page of the lease, where all their payments stand together."""
    rows, cost_type = banking.ticked(db, tx_ids), db.get('CostTypes', cost_type_id)
    if cost_type is None:
        raise ValidationError('Bitte die Kostenart wählen, auf die gebucht werden soll.')
    ctx, done = suggest.Context(db), Done()
    with db.tx():
        for tx in rows:
            if tx['Status'] != OPEN:
                done.leave(tx, tx['Status'])
            elif not tx['AmountCents']:
                done.leave(tx, NOTHING)
            elif cost_type['Code'] in suggest.TENANCY and any(way.kind == 'lease' for way in suggest.suggest(db, tx, ctx)):
                done.leave(tx, TENANT)
            else:
                line = suggest.as_kind(ctx, tx, cost_type, property_id)
                if done.book(db, tx, line):
                    done.places[line['PropertyID']] += 1
    return done


def change(db, tx_ids: list, cost_type_id=None, property_id=None) -> Done:
    """Give the booked ones another kind of cost, another property or both; everything else about them stays. Only house money
    without a flat gets the one the app recognises, and a rent without a lease the one that is meant. A payment in several lines and
    one booked to a lease stay as they are: what one of them should become, the others need not."""
    rows = banking.ticked(db, tx_ids)
    if cost_type_id is None and property_id is None:
        raise ValidationError('Bitte wählen, was sich ändern soll: die Kostenart, das Objekt oder beides.')
    ctx, done = suggest.Context(db), Done()
    with db.tx():
        for tx in rows:
            lines = banking.bookings_of(db, tx['ID'])
            if tx['Status'] != BOOKED:
                done.leave(tx, tx['Status'])
            elif len(lines) != 1 or lines[0]['LeaseID']:
                done.leave(tx, SPLIT if len(lines) != 1 else LEASE)
            else:
                before = lines[0]
                flat = None if property_id or not cost_type_id else _flat(ctx, tx, before, ctx.cost_by_id.get(cost_type_id))
                line = {**before, 'CostTypeID': cost_type_id or before['CostTypeID'], 'PropertyID': property_id or flat or before['PropertyID']}
                if line == before and not _lacks_lease(ctx, tx, before):
                    done.leave(tx, SAME)
                    continue
                # that there is no lease was said of this flat and this kind of cost
                if done.book(db, tx, line if line == before else {**line, 'NoLease': 0}):
                    done.before[before['CostTypeName']] += 1
                    done.places.update([flat] if flat else [])
    return done


def _lacks_lease(ctx: suggest.Context, tx: dict, line: dict) -> bool:
    """Is a booking for a lease, and names none? Then it is not yet what it should be, though nothing else about it changes."""
    if line['CostTypeCode'] not in lease_of.TENANCY or line['NoLease']:
        return False
    found = ctx.tenancies.find(line['CostTypeCode'], line, tx['BookingDate'], tx)
    return bool(found.lease or found.choice)


def to_lease(db, lease_id) -> int:
    """Put the bookings that are meant for a lease and name none to it (:func:`uimmo.lease_of.loose`), a rent with its month if that can be
    told. Nothing else about them changes. Returns how many they are."""
    theirs = lease_of.loose(db, [leases.get(db, lease_id)['PropertyID']]).get(lease_id)
    found = theirs.meant if theirs else []
    ids = {row['ID'] for row in found}

    def put(line: dict, code: str, tx=None) -> dict:
        if line['ID'] not in ids:
            return line
        known = lease_of.Tenancies(db)              # with what those before have paid
        return {**line, **known.columns(known.by_id[lease_id], code, line, line['BookingDate'], tx)}

    with db.tx():                       # one after the other: which month still lacks a rent depends on those before
        for row in found:
            if row['TransactionID'] is None:
                banking.save_manual_booking(db, row['ID'], put(row, row['Code']))
            elif db.val('SELECT LeaseID FROM Bookings WHERE ID = ?', (row['ID'],)) is None:
                lines = banking.bookings_of(db, row['TransactionID'])
                if any(line['ID'] == row['ID'] for line in lines):      # not yet booked with another line of the same payment
                    banking.book(db, row['TransactionID'], [put(line, line['CostTypeCode'], row) for line in lines], ask=False)
    return len(found)


def _flat(ctx: suggest.Context, tx: dict, before: dict, cost_type):
    """The flat a booking belongs to that becomes house money and has no property yet, or only the house. None if it cannot be told."""
    house = ctx.prop_by_id.get(before['PropertyID'])
    if cost_type is None or cost_type['CostGroup'] != 'weg' or house and house['OwnershipType'] != 'Condominium':
        return None
    found = ctx.prop_by_id.get(suggest.guess_property(ctx, tx, cost_type)[0])
    return found['ID'] if found and found['ID'] != before['PropertyID'] and (house is None or found['ParentID'] == house['ID']) else None


def reopen(db, tx_ids: list) -> Done:
    """Take the bookings back; the bank transactions are open again."""
    done = Done()
    with db.tx():
        for tx in banking.ticked(db, tx_ids):
            if tx['Status'] == BOOKED:
                banking.unbook(db, tx['ID'])
                done.count += 1
            else:
                done.left[tx['Status']] += 1
    return done
