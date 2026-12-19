# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Made-up master data and bank movements for the demo client.

Everything here is invented: names, addresses, account numbers (valid check digits, a bank
code that does not exist). Dates are fixed - the demo covers 2025 completely and 2026 up to
November - so the data set is the same on every machine and on every day.

The story: Erika Beispiel owns an apartment house with four flats and a garage
(``Linden12``) and one flat in a condominium (``Garten5-WE3``). In flat 2 the tenants change in
the middle of 2025, with a month of vacancy in between. One tenant's rent comes from an
authority, one tenant pays short once and makes up for it, one supplier bills water and
electricity from the same account.
"""
import calendar
import datetime

from .. import banking, contacts, leases, meters, properties
from ..util import MONTH_NAMES, make_iban

FIRST_MONTH = (2025, 1)
LAST_MONTH = (2026, 11)
OPENING_BALANCE_CENTS = 845000


def iban(number: int) -> str:
    return make_iban('DE', f'99999999{number:010d}')


OWN_IBAN = iban(1000100)
PRIVATE_IBAN = iban(1000200)
IBANS = {
    'berger': iban(2001), 'yilmaz': iban(2002), 'hoffmann': iban(2003), 'nowak': iban(2004),
    'jobcenter': iban(2005), 'lindqvist': iban(2006),
    'stadtwerke': iban(3001), 'stadt': iban(3002), 'abfall': iban(3003), 'versicherung': iban(3004),
    'hausmeister': iban(3005), 'schornsteinfeger': iban(3006), 'garten': iban(3007), 'gas': iban(3008),
    'sanitaer': iban(3009), 'hausverwaltung': iban(3010),
}

SUPPLIERS = [
    ('stadtwerke', 'Stadtwerke Musterstadt GmbH', 'Am Wasserturm 3', 'stadtwerke musterstadt'),
    ('stadt', 'Stadt Musterstadt', 'Rathausplatz 1', 'steueramt'),
    ('abfall', 'Abfallwirtschaft Musterkreis', 'Deponieweg 9', 'abfallwirtschaft'),
    ('versicherung', 'Nordlicht Versicherung AG', 'Hafenstraße 20', 'nordlicht'),
    ('hausmeister', 'Hausmeisterservice Krause', 'Werkstattgasse 4', ''),
    ('schornsteinfeger', 'Bezirksschornsteinfeger Brandt', 'Kaminweg 2', ''),
    ('garten', 'Gartenbau Grünwerk', 'Baumschulenweg 11', 'gruenwerk'),
    ('gas', 'Wärme Musterland GmbH', 'Energiepark 5', 'waerme musterland'),
    ('sanitaer', 'Sanitär Tropfnass GmbH', 'Rohrstraße 8', 'tropfnass'),
    ('hausverwaltung', 'Hausverwaltung Sonnenhof GmbH', 'Sonnenhof 1', 'sonnenhof'),
]


def master_data(db) -> dict:
    """Create properties, contacts, leases, accounts and meters. Returns their IDs by a short name."""
    ids = {}

    def prop(key, **values):
        ids[key] = properties.save(db, None, {'Country': 'Deutschland', 'IsActive': 1, **values})

    prop('Linden12', OwnershipType='Sole', ObjectType='Building', Abbreviation='Linden12', Name='Mehrfamilienhaus',
         Street='Lindenstraße 12', PostalCode='12345', City='Musterstadt', LandArea=780.0, LivingArea=273.0,
         UsableArea=64.0, ConstructionYear=1994, Notes='Vier Wohnungen, eine Garage, Gaszentralheizung.')
    for number, where, area, rooms in ((1, 'EG links', 62.0, 2), (2, 'EG rechts', 78.0, 3),
                                       (3, '1. OG links', 78.0, 3), (4, '1. OG rechts', 55.0, 2)):
        prop(f'WE{number}', OwnershipType='Unit', ObjectType='Apartment', ParentID=ids['Linden12'],
             Abbreviation=f'Linden12-WE{number}', Name=f'Wohnung {number}', Location=where, LivingArea=area, Rooms=rooms)
    prop('GA1', OwnershipType='Unit', ObjectType='Garage', ParentID=ids['Linden12'], Abbreviation='Linden12-GA1',
         Name='Garage', Location='Hof', UsableArea=16.0)
    prop('Garten5', OwnershipType='Condominium', ObjectType='Building', Abbreviation='Garten5', Name='WEG Gartenweg 5',
         Street='Gartenweg 5', PostalCode='12345', City='Musterstadt', LandArea=1200.0, LivingArea=640.0,
         ShareTotal=10000, ConstructionYear=1978, Notes='Acht Wohnungen. Verwaltet von der Hausverwaltung Sonnenhof.')
    prop('W3', OwnershipType='Unit', ObjectType='Apartment', ParentID=ids['Garten5'], Abbreviation='Garten5-WE3',
         Name='Wohnung 3', Location='1. OG Mitte', LivingArea=80.0, Share=1250, Rooms=3)

    def person(key, salutation, first, last, **values):
        ids[key] = contacts.save(db, None, {'ContactType': 'Person', 'Salutation': salutation, 'FirstName': first,
                                            'LastName': last, 'Country': 'Deutschland', **values},
                                 [IBANS[key]] if key in IBANS else [])

    person('owner', 'Frau', 'Erika', 'Beispiel', Street='Musterallee 1', PostalCode='12345', City='Musterstadt',
           IsOwner=1, Email='erika@beispiel.example')
    person('berger', 'Frau', 'Anna', 'Berger', IsTenant=1)
    person('yilmaz', 'Herr', 'Cem', 'Yilmaz', IsTenant=1, Street='Neue Gasse 7', PostalCode='12345', City='Musterstadt')
    person('yilmaz2', 'Frau', 'Leyla', 'Yilmaz', IsTenant=1)
    person('hoffmann', 'Herr', 'Jonas', 'Hoffmann', IsTenant=1)
    person('nowak', 'Herr', 'Piotr', 'Nowak', IsTenant=1)
    person('schulze', 'Frau', 'Marta', 'Schulze', IsTenant=1)
    person('lindqvist', 'Herr', 'Tobias', 'Lindqvist', IsTenant=1)
    # the IBANs of Hoffmann and Schulze's payer are deliberately unknown: the first booking teaches them
    db.execute('DELETE FROM ContactBankAccounts WHERE ContactID = ?', (ids['hoffmann'],))
    for key, name, street, marks in SUPPLIERS:
        ids[key] = contacts.save(db, None, {'ContactType': 'Company', 'Company': name, 'Street': street,
                                            'PostalCode': '12345', 'City': 'Musterstadt', 'Country': 'Deutschland',
                                            'IsSupplier': 1, 'MatchText': marks}, [IBANS[key]])

    properties.add_ownership(db, ids['Linden12'], ids['owner'], 1, 1, '2015-04-01', None)
    properties.add_ownership(db, ids['W3'], ids['owner'], 1, 1, '2019-07-01', None)

    def lease(key, unit, tenants, start, end, deposit, reference, terms):
        ids[key] = leases.save(db, None, {'PropertyID': ids[unit], 'StartDate': start, 'EndDate': end,
                                          'DepositCents': deposit, 'PaymentDay': 3, 'Reference': reference},
                               [ids[t] for t in tenants])
        for valid_from, cold, operating, heating, other, persons in terms:
            leases.save_term(db, ids[key], None, {
                'ValidFrom': valid_from, 'ColdRentCents': cold, 'OperatingAdvanceCents': operating,
                'HeatingAdvanceCents': heating, 'OtherCents': other, 'Persons': persons})

    lease('L-berger', 'WE1', ['berger'], '2021-05-01', None, 156000, 'MV-2021-01',
          [('2021-05-01', 52000, 11000, 6000, 0, 1), ('2026-01-01', 54000, 12000, 6500, 0, 1)])
    lease('L-yilmaz', 'WE2', ['yilmaz', 'yilmaz2'], '2019-03-01', '2025-06-30', 192000, 'MV-2019-02',
          [('2019-03-01', 64000, 15000, 8000, 0, 3)])
    lease('L-hoffmann', 'WE2', ['hoffmann'], '2025-08-01', None, 207000, 'MV-2025-02',
          [('2025-08-01', 69000, 14000, 8000, 0, 2)])
    lease('L-nowak', 'WE3', ['nowak'], '2018-10-01', None, 180000, 'MV-2018-03',
          [('2018-10-01', 63000, 15000, 8000, 0, 4)])
    lease('L-schulze', 'WE4', ['schulze'], '2023-02-01', None, 141000, 'MV-2023-04',
          [('2023-02-01', 47000, 10000, 5500, 0, 1)])
    lease('L-garage', 'GA1', ['berger'], '2022-01-01', None, 0, 'MV-2022-GA',
          [('2022-01-01', 0, 0, 0, 4500, 0)])
    lease('L-lindqvist', 'W3', ['lindqvist'], '2022-09-01', None, 216000, 'MV-2022-W3',
          [('2022-09-01', 72000, 16000, 0, 0, 2)])

    ids['account'] = banking.save_account(db, None, {
        'Name': 'Mietenkonto', 'AccountType': 'Rent', 'IBAN': OWN_IBAN, 'BankName': 'Musterbank', 'IsActive': 1,
        'Holder': 'Erika Beispiel', 'OpeningBalanceCents': OPENING_BALANCE_CENTS, 'OpeningDate': '2024-12-31'})
    ids['deposit'] = banking.save_account(db, None, {
        'Name': 'Kautionskonto Berger', 'AccountType': 'Deposit', 'IBAN': iban(1000300), 'BankName': 'Musterbank',
        'IsActive': 1, 'Holder': 'Erika Beispiel', 'OpeningBalanceCents': 156000, 'OpeningDate': '2021-05-10'})
    with db.tx():
        banking.link_account(db, ids['account'], 'Contact', ids['owner'])
        banking.link_account(db, ids['deposit'], 'Contact', ids['berger'])

    readings = {'WE1': [('2024-12-31', 412.3), ('2025-12-31', 455.9)],
                'WE2': [('2024-12-31', 688.0), ('2025-06-30', 729.4), ('2025-12-31', 761.2)],
                'WE3': [('2024-12-31', 1033.5), ('2025-12-31', 1151.0)],
                'WE4': [('2024-12-31', 251.2), ('2025-12-31', 289.7)]}
    for unit, values in readings.items():
        meter = meters.save(db, None, {'PropertyID': ids[unit], 'MeterType': 'water', 'Number': f'KW-{unit}', 'IsActive': 1})
        for day, value in values:
            meters.add_reading(db, meter, day, value)
    water = db.val("SELECT ID FROM CostTypes WHERE Code = 'WASSER'")
    with db.tx():
        db.execute("INSERT INTO PropertyCostKeys (PropertyID, CostTypeID, AllocationKey, MeterType) VALUES (?, ?, 'consumption', 'water')",
                   (ids['Linden12'], water))
        for key, value in (('sender_name', 'Erika Beispiel'), ('sender_address', 'Musterallee 1\n12345 Musterstadt'),
                           ('sender_iban', OWN_IBAN)):
            db.set_setting(key, value)
    return ids


# ── bank movements ───────────────────────────────────────────────────────────

def _months():
    year, month = FIRST_MONTH
    while (year, month) <= LAST_MONTH:
        yield year, month
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def movements() -> list:
    """All bank movements of the demo account, oldest first, as rows for ``banking.import_rows``."""
    rows = []

    def add(day, cents, name, account, purpose, creditor=''):
        rows.append({'BookingDate': day.isoformat(), 'ValueDate': day.isoformat(), 'AmountCents': cents,
                     'CounterpartyName': name, 'CounterpartyIBAN': account, 'Purpose': purpose,
                     'EndToEndID': '', 'MandateRef': f'MND-{sum(map(ord, creditor)) % 9000 + 1000}' if creditor else '',
                     'CreditorID': creditor, 'BankRef': ''})

    for year, month in _months():
        def day(number):
            return datetime.date(year, month, min(number, calendar.monthrange(year, month)[1]))
        stamp = f'{month:02d}/{year}'
        # rents
        add(day(1), 69000 if year == 2025 else 72500, 'Anna Berger', IBANS['berger'], f'Miete {MONTH_NAMES[month - 1]} {year}')
        add(day(1), 4500, 'Anna Berger', IBANS['berger'], f'Garage Lindenstr. 12 {stamp}')
        if (year, month) <= (2025, 6):
            add(day(3), 87000, 'Cem und Leyla Yilmaz', IBANS['yilmaz'], 'MIETE WOHNUNG 2 LINDENSTR. 12')
        following = (year + 1, 1) if month == 12 else (year, month + 1)
        if following >= (2025, 8):                       # pays at the end of the month for the next one
            add(day(28), 91000, 'Jonas Hoffmann', IBANS['hoffmann'], f'Miete {following[1]:02d}/{following[0]} Hoffmann')
        nowak = {(2025, 4): 80000, (2025, 5): 92000}.get((year, month), 86000)
        add(day(5), nowak, 'Piotr Nowak', IBANS['nowak'], 'Miete Nowak Lindenstr 12 WE3')
        add(day(2), 62500, 'Jobcenter Musterstadt', IBANS['jobcenter'], f'KdNr 77812 Schulze, Marta Miete {month:02d}.{year}')
        add(day(2), 88000, 'Tobias Lindqvist', IBANS['lindqvist'], 'Miete Gartenweg 5 Whg 3')
        # running costs
        add(day(10), -14800, 'Stadtwerke Musterstadt GmbH', IBANS['stadtwerke'],
            'Abschlag Wasser/Abwasser Vertragskonto 400123456 Lindenstr. 12', 'DE98ZZZ00000012345')
        add(day(10), -3800, 'Stadtwerke Musterstadt GmbH', IBANS['stadtwerke'],
            'Abschlag Allgemeinstrom Vertragskonto 400987654 Lindenstr. 12', 'DE98ZZZ00000012345')
        add(day(12), -31000, 'Wärme Musterland GmbH', IBANS['gas'], 'Abschlag Erdgas Kundennummer 880012 Lindenstr. 12',
            'DE98ZZZ00000067890')
        add(day(20), -12000, 'Hausmeisterservice Krause', IBANS['hausmeister'],
            f'Hausmeisterservice Lindenstr. 12 Rechnung HM-{year}-{month:02d}')
        add(day(1), -31000, 'Hausverwaltung Sonnenhof GmbH', IBANS['hausverwaltung'], f'Hausgeld Gartenweg 5 WE 3 {stamp}')
        add(day(31), -690, '', '', f'Entgeltabschluss {stamp}')
        if month in (2, 5, 8, 11):
            add(day(15), -18650, 'Stadt Musterstadt', IBANS['stadt'],
                'Grundsteuer B Kassenzeichen 50123456789 Lindenstr. 12', 'DE98ZZZ00000011111')
        if month in (3, 9):
            add(day(15), -31240, 'Abfallwirtschaft Musterkreis', IBANS['abfall'],
                f'Abfallgebühren {year} Lindenstr. 12 Buchungszeichen 7700815')
        if month in (3, 6, 9, 12):
            add(day(31), -250000, 'Erika Beispiel', PRIVATE_IBAN, 'Entnahme')
        if month == 1:
            add(day(10), -84230, 'Nordlicht Versicherung AG', IBANS['versicherung'],
                f'Wohngebäudeversicherung VS-Nr. 77-123456 Beitrag {year}')
            add(day(10), -9680, 'Nordlicht Versicherung AG', IBANS['versicherung'],
                f'Haus- und Grundbesitzerhaftpflicht VS-Nr. 77-654321 Beitrag {year}')

    def single(iso, cents, name, account, purpose):
        add(datetime.date.fromisoformat(iso), cents, name, account, purpose)

    single('2025-04-22', -28560, 'Gartenbau Grünwerk', IBANS['garten'], 'RE 2025-041 Gartenpflege Lindenstr. 12')
    single('2025-06-12', -41200, 'Sanitär Tropfnass GmbH', IBANS['sanitaer'], 'Rechnung 20250611 Wasserhahn Lindenstr. 12 WE3')
    single('2025-07-20', -192000, 'Cem Yilmaz', IBANS['yilmaz'], 'Rueckzahlung Kaution Lindenstr. 12 WE2')
    single('2025-07-25', 207000, 'Jonas Hoffmann', IBANS['hoffmann'], 'Kaution Lindenstr. 12 WE2')
    single('2025-09-18', -32130, 'Gartenbau Grünwerk', IBANS['garten'], 'RE 2025-102 Gartenpflege Lindenstr. 12')
    single('2025-10-14', -7854, 'Bezirksschornsteinfeger Brandt', IBANS['schornsteinfeger'], 'Rechnung 2025-1187 Lindenstr. 12')
    single('2026-02-12', -9635, 'Stadtwerke Musterstadt GmbH', IBANS['stadtwerke'],
           'Jahresabrechnung Wasser 2025 Vertragskonto 400123456 Rechnung 26-0004471')
    single('2026-04-21', -29750, 'Gartenbau Grünwerk', IBANS['garten'], 'RE 2026-038 Gartenpflege Lindenstr. 12')
    single('2026-10-13', -8120, 'Bezirksschornsteinfeger Brandt', IBANS['schornsteinfeger'], 'Rechnung 2026-1042 Lindenstr. 12')
    rows.sort(key=lambda r: r['BookingDate'])
    return rows


# Which lease a payment of rent belongs to: (words in name and purpose, lease key). The first
# match counts, so the garage stands before the flat of the same tenant.
EXPECTED_LEASES = [
    ('garage', 'L-garage'), ('anna berger', 'L-berger'), ('yilmaz', 'L-yilmaz'), ('hoffmann', 'L-hoffmann'),
    ('nowak', 'L-nowak'), ('schulze', 'L-schulze'), ('lindqvist', 'L-lindqvist'),
]

# What a careful person would book the expenses as: (words in name and purpose, cost type code,
# property key from ``master_data``). The demo flow uses it as "the user's decision" where no
# suggestion is safe yet, and the tests use it to measure how good the suggestions are.
EXPECTED = [
    ('jahresabrechnung wasser', 'WASSER', 'Linden12'),
    ('wasser abwasser', 'WASSER', 'Linden12'),
    ('allgemeinstrom', 'ALLGEMEINSTROM', 'Linden12'),
    ('grundsteuer', 'GRUNDSTEUER', 'Linden12'),
    ('abfallgebuehren', 'MUELL', 'Linden12'),
    ('versicherung', 'VERSICHERUNG', 'Linden12'),
    ('haftpflicht', 'VERSICHERUNG', 'Linden12'),
    ('hausmeisterservice', 'HAUSWART', 'Linden12'),
    ('gartenpflege', 'GARTENPFLEGE', 'Linden12'),
    ('schornsteinfeger', 'SCHORNSTEINFEGER', 'Linden12'),
    ('erdgas', 'HEIZUNG', 'Linden12'),
    ('wasserhahn', 'INSTANDHALTUNG', 'WE3'),
    ('hausgeld', 'HAUSGELD', 'W3'),
    ('entgeltabschluss', 'BANKGEBUEHREN', None),
    ('entnahme', 'PRIVAT', None),
]
