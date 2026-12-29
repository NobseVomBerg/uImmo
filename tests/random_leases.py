# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Made-up houses whose rents are all booked by hand, to the flat and without a word about the lease.

``python -m tests.random_leases <first seed> <count> [more]`` works out ``count`` of them and prints every payment that went to the lease of
somebody else; with ``more`` also every rent that got another month than its own, and every question that did not name the right lease.
Tenants come and go, at the end of a month or in the middle of one, and some flats are empty for a while. Some pay themselves; for some
it is a partner with another name, an authority that pays for several, or the owner who hands in cash, and for some it comes in two parts.
Rents come early or late, old debts long after somebody has moved out, and deposits go back when the next one lives there already. A rent
is raised, and nobody enters that; the leases of a flat are not entered at all. The user chooses the flat, now and then the house or
nothing, and sometimes the month; asked for the lease, they choose the right one.
"""
import collections
import contextlib
import datetime
import multiprocessing
import os
import random
import sys
import tempfile
from pathlib import Path

from uimmo import banking, config, contacts, lease_of, leases, properties
from uimmo.db import Database
from uimmo.util import add_months, make_iban, month_end, to_date

LAST_NAMES = ('Holm', 'Quast', 'Reimers', 'Tietz', 'Kern', 'Brandt', 'Stein', 'Vogt', 'Lorenz', 'Seidel', 'Arndt', 'Pohl', 'Mai', 'Berg', 'Franke',
              'Ziegler', 'Adler', 'Busch', 'Conrad', 'Dietz', 'Ebert', 'Fink', 'Gebhardt', 'Hauser', 'Iversen', 'Jansen', 'Kruse', 'Lindner', 'Marx',
              'Noack', 'Otto', 'Petersen', 'Rabe', 'Sievers', 'Thoma', 'Ulrich', 'Wendt', 'Zander', 'Behrens', 'Clausen', 'Decker', 'Engel', 'Fuchs',
              'Geiger', 'Hansen')
FIRST_NAMES = ('Ida', 'Ole', 'Mia', 'Jan', 'Lena', 'Tom', 'Rosa', 'Karl', 'Ute', 'Finn', 'Nele', 'Emil', 'Olga', 'Paul', 'Anni', 'Bert')
PARTNERS = ('Jonte Brehm', 'Karla Sommer', 'Milan Horvat', 'Greta Lund', 'Tarek Nassar', 'Selma Koch', 'Hugo Wirth', 'Elif Aydin')
OFFICE, OWNER = 'Jobcenter Beispielstadt', 'Max Eigner'
OFFICE_IBAN, OWNER_IBAN = make_iban('DE', '500105170999999999'), make_iban('DE', '500105170888888888')
FIRST, LAST = '2022-01-01', '2024-12-31'


def day_of(month: str, off: int) -> str:
    return (to_date(month) + datetime.timedelta(days=off)).isoformat()


class World:
    """The flats, their tenants one after the other, and every payment with the lease it is for."""

    def __init__(self, seed: int):
        self.rng, self.leases, self.payments = random.Random(seed), [], []
        rng, people = self.rng, list(LAST_NAMES)
        rng.shuffle(people)
        flats = rng.choice((2, 3, 4, 6))
        missing = rng.randrange(flats) if rng.random() < 0.3 else None          # nobody has entered the leases of this one
        for flat in range(flats):
            start = rng.choice((FIRST, '2019-04-01', '2021-10-15'))
            while start < LAST:
                end = month_end(add_months(max(start, FIRST), rng.choice((5, 9, 14, 22, 60))))
                if rng.random() < 0.3:
                    end = end[:8] + rng.choice(('14', '15', '20'))
                self.leases.append(self._lease(flat, start, end if end < LAST else None, people, missing))
                start = day_of(end, 1) if rng.random() < 0.7 else day_of(add_months(end, rng.choice((1, 2))), 0)
        for lease in self.leases:
            self._pays(lease)
        self.payments.sort(key=lambda paid: (paid['day'], paid['cents']))

    def _lease(self, flat: int, start: str, end: str, people: list, missing: int) -> dict:
        rng, number = self.rng, len(self.leases)
        # two with the same surname, unless nobody has entered the lease of one of them: then the name says the wrong thing
        again = self.leases and missing is None and rng.random() < 0.12
        return {'flat': flat, 'start': start, 'end': end, 'first': FIRST_NAMES[(number * 5 + 3) % len(FIRST_NAMES)],
                'last': rng.choice(self.leases)['last'] if again else people[number % len(people)],
                'rent': rng.randrange(400, 1100) * 100 if rng.random() < 0.7 else 60000, 'raise': rng.choice((0, 0, 0, 2000, 5000)),
                'who': rng.choice(('self', 'self', 'self', 'partner', 'partner', 'office', 'owner')), 'part': rng.random() < 0.12,
                'partner': PARTNERS[number % len(PARTNERS)], 'iban': make_iban('DE', f'500105170{number:09d}'), 'known': rng.random() < 0.3,
                'off': rng.choice((0, 1, 2, 2, 4, 9, 14, -2, -3)), 'entered': flat != missing}

    def _paid(self, lease: dict, day: str, cents: int, code: str, month: str = None, text: str = '', by: str = '') -> None:
        """One payment, as whoever pays for this tenant writes it."""
        if not FIRST <= day <= LAST:
            return
        rng, tenant, by = self.rng, f"{lease['first']} {lease['last']}", by or lease['who']
        name, iban = {'self': (tenant, lease['iban']), 'partner': (lease['partner'], lease['iban']),
                      'office': (OFFICE, OFFICE_IBAN), 'owner': (OWNER, OWNER_IBAN)}[by]
        said = [text or rng.choice(('Miete', 'Dauerauftrag', 'Überweisung', '', 'Miete Am Berg 4'))]
        if by == 'office' and rng.random() < 0.7 or by == 'owner' and rng.random() < 0.6:
            said.append(tenant if rng.random() < 0.7 else lease['last'])
        self.payments.append({'lease': lease, 'by': by, 'day': day, 'cents': cents, 'code': code, 'name': name, 'iban': iban, 'month': month,
                              'purpose': ' '.join(filter(None, said)), 'typed': month is not None and rng.random() < 0.25,
                              'place': rng.choices(('flat', 'house', None), (85, 10, 5))[0]})

    def _pays(self, lease: dict) -> None:
        rng, month = self.rng, lease['start'][:8] + '01'
        self._paid(lease, day_of(lease['start'], rng.randrange(-20, 10)), 3 * lease['rent'], 'KAUTION', text=rng.choice(('Kaution', '')))
        while month <= (lease['end'] or LAST):
            if rng.random() > 0.02:                             # a rent that never came
                late = rng.randrange(8, 38) if rng.random() < 0.04 else 0
                rent = lease['rent'] + (lease['raise'] if month >= add_months(lease['start'], 13) else 0)       # nobody enters that
                part = rent * 2 // 5 if lease['part'] else 0
                if part:
                    self._paid(lease, day_of(month, -2), part, 'MIETE', month, by='office')
                self._paid(lease, day_of(max(month, lease['start']), lease['off'] + late), rent - part, 'MIETE', month)
            month = add_months(month, 1)
        if lease['end'] and rng.random() < 0.2:                 # an old debt in instalments
            for number in range(rng.randrange(1, 4)):
                # what an owner or an authority pays for one tenant after the other nobody could put to the right one without a word
                text = 'Rate Mietrückstand' if lease['who'] in ('owner', 'office') else rng.choice(('Rate Mietrückstand', 'Rate', ''))
                self._paid(lease, day_of(lease['end'], rng.randrange(12, 60) + 31 * number), 5000, 'MIETE', text=text)
        if lease['end'] and rng.random() < 0.8:
            self._paid(lease, day_of(lease['end'], rng.randrange(5, 300)), -3 * lease['rent'], 'KAUTION', text=rng.choice(('Kaution zurück', '')))


def set_up(db, world: World) -> tuple:
    """Enter the house, its flats, the owner and the leases. Returns ``({place: property ID}, account)``."""
    house = properties.save(db, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Berg4', 'Street': 'Am Berg 4',
                                       'PostalCode': '54321', 'City': 'Beispielstadt', 'Country': 'Deutschland', 'LandArea': 900.0, 'LivingArea': 600.0, 'IsActive': 1})
    places = {None: None, 'house': house}
    for flat in range(6):
        places[flat] = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': house, 'LivingArea': 60.0, 'IsActive': 1,
                                                  'Abbreviation': f'Berg4-W{flat + 1}'})
    person = {'ContactType': 'Person', 'Country': 'Deutschland'}
    contacts.save(db, None, {**person, 'FirstName': 'Max', 'LastName': 'Eigner', 'IsOwner': 1})
    for lease in world.leases:
        lease['ID'] = None
        if lease['entered']:
            tenant = contacts.save(db, None, {**person, 'FirstName': lease['first'], 'LastName': lease['last']},
                                   [lease['iban']] if lease['known'] and lease['who'] == 'self' else None)
            lease['ID'] = leases.save(db, None, {'PropertyID': places[lease['flat']], 'StartDate': lease['start'], 'EndDate': lease['end'],
                                                 'DepositCents': 3 * lease['rent']}, [tenant])
            leases.save_term(db, lease['ID'], None, {'ValidFrom': lease['start'], 'ColdRentCents': lease['rent'], 'Persons': 1})
    return places, db.insert('BankAccounts', {'Name': 'Mietenkonto'})


def of(lease: dict) -> str:
    return f"W{lease['flat'] + 1} {lease['last']} {lease['start']} – {lease['end']}"


def run(seed: int) -> tuple:
    """Book everything of one house by hand and compare. Returns the counts, the payments that went to the wrong lease, and what else
    was not quite right, each as a sentence."""
    world, count, wrong, off = World(seed), collections.Counter(), [], []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        config.set_data_root(Path(folder) / 'data')
        with contextlib.closing(Database(Path(folder) / 'immo.db')) as db:
            db.user_name, db.conn.isolation_level = 'test', None
            db.conn.execute('PRAGMA synchronous = OFF')
            kind = {row['Code']: row['ID'] for row in db.q('SELECT ID, Code FROM CostTypes')}
            places, account = set_up(db, world)
            for number, paid in enumerate(world.payments):
                lease = paid['lease']
                tx = db.insert('BankTransactions', {
                    'BankAccountID': account, 'BookingDate': paid['day'], 'AmountCents': paid['cents'], 'CounterpartyName': paid['name'],
                    'CounterpartyIBAN': paid['iban'], 'Purpose': paid['purpose'], 'DedupKey': f'k{number}', 'Status': 'open'})
                line = {'AmountCents': paid['cents'], 'CostTypeID': kind[paid['code']],
                        'PropertyID': places[lease['flat'] if paid['place'] == 'flat' else paid['place']]}
                if paid['typed']:
                    line.update(PeriodFrom=paid['month'], PeriodTo=month_end(paid['month']))
                by = f"{paid['by']}{'' if paid['code'] == 'MIETE' else ' Kaution'}" if lease['entered'] else 'not entered'
                told = f"{seed}: {paid['day']} {paid['code']} {paid['cents'] / 100:.2f} „{paid['name']} · {paid['purpose']}“ ({by}, {paid['place']}" \
                       f"{', Monat ' + paid['month'][:7] if paid['typed'] else ''}): {of(lease)}"
                try:
                    banking.book(db, tx, [line])
                except lease_of.Unclear as asked:
                    count['asked', by] += 1
                    if lease['entered'] and lease['ID'] not in {one['ID'] for one in asked.choice}:
                        count['asked amiss', by] += 1
                        off.append(f'{told}, gefragt: {asked}')
                    banking.book(db, tx, [{**line, 'LeaseID': lease['ID'], 'NoLease': int(not lease['entered'])}])
                    continue
                row = db.one('SELECT LeaseID, PeriodFrom FROM Bookings WHERE TransactionID = ?', (tx,))
                if row['LeaseID'] != lease['ID']:
                    count['none' if row['LeaseID'] is None else 'WRONG', by] += 1
                    wrong += [f"{told}, gebucht für {of(one)}" for one in world.leases if one['ID'] == row['LeaseID'] and one['ID']]
                    continue
                count['right', by] += 1
                if row['PeriodFrom'] and paid['month'] and not paid['typed']:
                    count['month right' if row['PeriodFrom'] == paid['month'] else 'month off', by] += 1
                    off += [f"{told}, {paid['month'][:7]} ist gebucht als {row['PeriodFrom'][:7]}"] if row['PeriodFrom'] != paid['month'] else []
    return count, wrong, off


def report(total: collections.Counter) -> str:
    names, kinds = ('right', 'asked', 'none', 'WRONG', 'asked amiss', 'month right', 'month off'), sorted({by for _, by in total})
    lines = [f"{'':16}" + ''.join(f'{name:>12}' for name in names)]
    lines += [f'{by:16}' + ''.join(f'{total[name, by]:12}' for name in names) for by in kinds]
    lines.append(f"{'all':16}" + ''.join(f'{sum(total[name, by] for by in kinds):12}' for name in names))
    return '\n'.join(lines)


def main(first: int, number: int, more: bool = False) -> bool:
    """Work out ``number`` houses. True if something was wrong."""
    total, wrong, off = collections.Counter(), [], []
    with multiprocessing.Pool(max(1, min(10, (os.cpu_count() or 2) - 4))) as pool:
        for count, amiss, others in pool.imap_unordered(run, range(first, first + number)):
            total += count
            wrong += amiss
            off += others
    print(*wrong[:40], *(off if more else ()), report(total), sep='\n')
    return bool(wrong)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(1 if main(int(sys.argv[1]), int(sys.argv[2]), 'more' in sys.argv) else 0)
