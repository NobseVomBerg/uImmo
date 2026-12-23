# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Tenants who move inside the house, pay their deposit in instalments and an old debt bit by bit.

Mona and Tarek Winter rent flat 2 from 10 February 2025 (640 a month, deposit 1.600) and move to flat 3
on 14 July (610 a month, deposit 1.250). Mona was called Sommerfeld until the summer, and so was the holder
of the account. The rent of June never came. What each payment is for follows from its amount, from what
is still open and from how the ones before were booked - never from its first word alone.

``house`` in the functions below is ``(database, IDs)``; :func:`build` makes both.
"""
from uimmo import banking, contacts, leases, properties
from uimmo.util import make_iban

OWN, MONA, TAREK, OTHER, OFFICE = (make_iban('DE', f'55555555{number:010d}') for number in (1, 2, 3, 4, 5))
OLD_RENT, NEW_RENT = 64000, 61000
PAID_OFF = 4000             # what they put on top each month for the rent of June

#: day, cents, payer, account, purpose - and what it is booked as: (code, flat, month, cents)
PAYMENTS = [
    ('2025-02-11', 40000, 'Tarek Winter', TAREK, 'Kaution Wohnung 2, Winter', [('KAUTION', 'old', None, 40000)]),
    ('2025-02-11', 42000, 'Tarek Winter', TAREK, 'Miete anteilig, Winter', [('MIETE', 'old', '2025-02', 42000)]),
    ('2025-02-27', 79000, 'Mona Sommerfeld', MONA, 'Miete und Kautionsrate Sommerfeld/Winter',
     [('MIETE', 'old', '2025-03', OLD_RENT), ('KAUTION', 'old', None, 15000)]),
    ('2025-03-28', 79000, 'Mona Sommerfeld', MONA, 'Miete und Kautionsrate Sommerfeld/Winter',
     [('MIETE', 'old', '2025-04', OLD_RENT), ('KAUTION', 'old', None, 15000)]),
    ('2025-04-29', 79000, 'Mona Sommerfeld', MONA, 'Miete fuer Mai, Winter/Sommerfeld',          # the deposit is not named
     [('MIETE', 'old', '2025-05', OLD_RENT), ('KAUTION', 'old', None, 15000)]),
    ('2025-06-27', 79000, 'Mona Sommerfeld', MONA, 'Miete und Kautionsrate Sommerfeld/Winter',   # July: thirteen days of flat 2
     [('MIETE', 'old', '2025-07', 26839), ('MIETE', 'new', '2025-07', 37161), ('KAUTION', 'new', None, 15000)]),
    ('2025-07-30', 76000, 'Mona Sommerfeld', MONA, 'Mite und Kautionsrate Sommerfeld/Winter',    # a slip of the pen
     [('MIETE', 'new', '2025-08', NEW_RENT), ('KAUTION', 'new', None, 15000)]),
    ('2025-08-28', 71000, 'Mona Winter', MONA, 'Miete, Kaution letzter Teil. Winter',
     [('MIETE', 'new', '2025-09', NEW_RENT), ('KAUTION', 'new', None, 10000)]),
    ('2025-09-29', 65000, 'Mona Winter', MONA, 'Miete, dazu 40E auf unsere Mietschulden',
     [('MIETE', 'new', '2025-10', NEW_RENT), ('MIETE', 'old', '2025-06', PAID_OFF)]),
    ('2025-10-28', 65000, 'Mona Winter', MONA, 'Miete / 40 E Miet Schulden Winter',              # a bank that breaks the words
     [('MIETE', 'new', '2025-11', NEW_RENT), ('MIETE', 'old', '2025-06', PAID_OFF)]),
    ('2025-11-28', 65000, 'Mona Winter', MONA, 'Miete, 40E Miet-Nachzahlung Winter',
     [('MIETE', 'new', '2025-12', NEW_RENT), ('MIETE', 'old', '2025-06', PAID_OFF)]),
    ('2025-12-29', 65000, 'Mona Winter', MONA, 'Kaution, Miete Winter',                          # the deposit is complete
     [('MIETE', 'new', '2026-01', NEW_RENT), ('MIETE', 'old', '2025-06', PAID_OFF)]),
]
#: which of them need a look: too little for the days of February, the first instalment, the month of the move, and the
#: last, which speaks of a deposit that is complete
LOOK_AT = {1, 2, 5, 11}


def build(db) -> dict:
    """Three flats of a house, and who lives there: ``{name: ID}``. Flat 1 is let to Ruth Albers and Piet Dorn, who do not
    share a name."""
    ids = {'house': properties.save(db, None, {
        'OwnershipType': 'Condominium', 'ObjectType': 'Building', 'Abbreviation': 'Ufer9', 'LandArea': 600.0, 'LivingArea': 210.0,
        'ShareTotal': 1000, 'IsActive': 1})}
    for number in (1, 2, 3):
        ids[number] = properties.save(db, None, {
            'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': ids['house'], 'Abbreviation': f'Ufer9-WE{number}',
            'LivingArea': 70.0, 'Share': 300, 'IsActive': 1})
    for key, first, last, account in (('mona', 'Mona', 'Winter', None), ('tarek', 'Tarek', 'Winter', TAREK),
                                      ('ruth', 'Ruth', 'Albers', OTHER), ('piet', 'Piet', 'Dorn', None)):
        ids[key] = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': first, 'LastName': last},
                                 [account] if account else None)
    ids['couple'] = let(db, ids[1], [ids['ruth'], ids['piet']], '2024-01-01', None, 58000, 0)
    ids['old'] = let(db, ids[2], [ids['tarek'], ids['mona']], '2025-02-10', '2025-07-14', OLD_RENT, 160000)
    ids['new'] = let(db, ids[3], [ids['tarek'], ids['mona']], '2025-07-14', None, NEW_RENT, 125000)
    ids['account'] = banking.save_account(db, None, {'Name': 'Mieten', 'AccountType': 'Rent', 'IBAN': OWN})
    return ids


def let(db, unit, tenants, start, end, rent, deposit=0, **more) -> int:
    lease = leases.save(db, None, {'PropertyID': unit, 'StartDate': start, 'EndDate': end, 'DepositCents': deposit, **more}, tenants)
    advance = 15000 if rent > 30000 else 0
    leases.save_term(db, lease, None, {'ValidFrom': start, 'ColdRentCents': rent - advance, 'OperatingAdvanceCents': advance, 'Persons': 2})
    return lease


def pay(house_, day, cents, name, iban, purpose) -> dict:
    db, ids = house_
    banking.import_rows(db, ids['account'], [{
        'BookingDate': day, 'ValueDate': day, 'AmountCents': cents, 'CounterpartyName': name, 'CounterpartyIBAN': iban,
        'Purpose': purpose, 'EndToEndID': '', 'MandateRef': '', 'CreditorID': '', 'BankRef': f'{day}{cents}{purpose}{name}'}])
    return dict(db.one('SELECT * FROM BankTransactions ORDER BY ID DESC LIMIT 1'))


def pay_all(house_, payments=None) -> list:
    return [pay(house_, *payment[:5]) for payment in (PAYMENTS if payments is None else payments)]


def said(house_, suggestion) -> list:
    """The lines of a suggestion the way ``PAYMENTS`` has them."""
    db, ids = house_
    codes = {row['ID']: row['Code'] for row in db.q('SELECT ID, Code FROM CostTypes')}
    flats = {ids[key]: key for key in ('old', 'new', 'couple')}
    return [(codes[line['CostTypeID']], flats.get(line['LeaseID'], line['LeaseID']), (line['PeriodFrom'] or '')[:7] or None,
             line['AmountCents']) for line in suggestion.lines]


def book_up_to(house_, count: int, payments=None) -> None:
    """Import the first payments and book them as they are meant."""
    db, ids = house_
    cost = {row['Code']: row['ID'] for row in db.q('SELECT ID, Code FROM CostTypes')}
    for payment in (payments or PAYMENTS)[:count]:
        tx = pay(house_, *payment[:5])
        banking.book(db, tx['ID'], [{
            'AmountCents': cents, 'CostTypeID': cost[code], 'LeaseID': ids[flat],
            'PeriodFrom': f'{month}-01' if month else None, 'PeriodTo': f'{month}-28' if month else None}
            for code, flat, month, cents in payment[5]])
