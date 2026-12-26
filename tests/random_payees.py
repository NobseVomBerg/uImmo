# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Made-up managers who take the house money of several flats from one account, for some years.

``python -m tests.random_payees <first seed> <count>`` works out ``count`` of them and prints every payment that went to the
wrong flat though it called itself safe. Each manager has a way of writing: a number for each flat, a customer number
they share, a mandate, only a word, or nothing at all; amounts are raised, a flat is bought later, a garage is paid each
quarter, a payment slips into the month before, a year ends with a payment or a refund. The user does what a user does: books one
payment by hand, lets the app book all safe ones, and books the next one that is left.
"""
import collections
import contextlib
import multiprocessing
import os
import random
import sys
import tempfile
from pathlib import Path

from uimmo import banking, config, properties, suggest, system
from uimmo.db import open_client
from uimmo.util import make_iban

ACCOUNT = make_iban('DE', '500105170004713001')
MONTHS = ('Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember')
HOUSES = (('Eichen4', 'Eichenweg 4'), ('Buchen9', 'Buchenallee 9'))
MAX_BY_HAND = 40


class World:
    """A manager, the flats, and every payment with the flat it is for."""

    def __init__(self, seed: int):
        self.seed, self.rng = seed, random.Random(seed)
        rng = self.rng
        self.style = rng.choice(('number', 'number', 'short', 'mandate', 'word', 'amount', 'nothing', 'name'))
        self.count, self.two_houses = rng.choice((2, 2, 3, 4)), rng.random() < 0.3
        self.customer = f'Kd. {rng.randrange(1000, 99999)}' if rng.random() < 0.4 else ''
        self.running, self.street, self.month = rng.random() < 0.25, rng.random() < 0.5, rng.choice(('{m:02d}/{y}', '{name} {y}', '{name}', '{m:02d}.{y}', '', '01.{m:02d}.{y}'))
        base = rng.randrange(1000, 9999)
        numbers = rng.choice((lambda i: f'{base}-{i + 1:03d}', lambda i: f'{base}{i + 1}', lambda i: f'{base}/{(i + 1) * 5}', lambda i: str(base + 7 * i)))
        self.flats = [{'number': numbers(i), 'short': rng.choice(('Whg', 'WE', 'Einheit')) + f' {i + 1}', 'house': i % 2 if self.two_houses else 0,
                       'mandate': f'M{base}{i + 1:02d}', 'word': ('Wohnung', 'Garage', 'Laden', 'Keller')[i], 'name': ('Holm', 'Quast', 'Reimers', 'Tietz')[i],
                       'amount': rng.randrange(80, 450) * 100 if rng.random() < 0.7 else 25000, 'every': 3 if i and rng.random() < 0.2 else 1,
                       'from': 0 if not i or rng.random() < 0.6 else rng.randrange(1, 30), 'raise': rng.choice((0, 500, 1000, 2500)), 'raised in': rng.choice((1, 1, 7))}
                      for i in range(self.count)]
        self.payments = sorted(self._payments(), key=lambda paid: (paid['BookingDate'], paid['Purpose']))

    def _text(self, flat: dict, what: str, year: int, month: int) -> str:
        parts = [what, self.month.format(m=month, y=year, name=MONTHS[month - 1])]
        parts.append({'number': f"Obj. {flat['number']}", 'short': flat['short'], 'word': flat['word'], 'name': flat['name']}.get(self.style, ''))
        parts += [self.customer, HOUSES[flat['house']][1] if self.street else '', f'Beleg {self.rng.randrange(100000, 999999)}' if self.running else '']
        text = ' '.join(part for part in parts if part)
        if self.rng.random() < 0.03:                            # a bank breaks the line anywhere
            cut = self.rng.randrange(1, len(text))
            text = f'{text[:cut]} {text[cut:]}'
        return text

    def _payments(self):
        rng = self.rng
        for flat in self.flats:
            for index in range(flat['from'], 36):
                year, month = 2023 + index // 12, index % 12 + 1
                if index % flat['every']:
                    continue
                amount = flat['amount'] + flat['raise'] * (index // 12 + (month >= flat['raised in']) - (flat['raised in'] == 1))
                day = f'{year}-{month:02d}-{rng.randrange(1, 5):02d}'
                if rng.random() < 0.04 and month > 1:
                    day = f'{year}-{month - 1:02d}-28'
                yield self._paid(flat, day, -amount, self._text(flat, 'Hausgeld', year, month))
                if month == 6 and index >= flat['from'] + 6 and rng.random() < 0.7:
                    result = rng.randrange(-60000, 40000)
                    what = f'Abrechnung {year - 1} ' + ('Guthaben Hausgeld' if result > 0 else 'Nachzahlung Hausgeld')
                    yield self._paid(flat, f'{year}-06-{rng.randrange(10, 28)}', result or 100, self._text(flat, what, year, month))
        if rng.random() < 0.3:
            for flat in self.flats:
                yield self._paid(flat, '2025-05-20', -150000, self._text(flat, 'Sonderumlage Dach', 2025, 5))

    def _paid(self, flat: dict, day: str, amount: int, purpose: str) -> dict:
        return {'BookingDate': day, 'AmountCents': amount, 'Purpose': purpose, 'MandateRef': flat['mandate'] if self.style == 'mandate' and amount < 0 else '',
                'flat': self.flats.index(flat)}


def run(seed: int) -> tuple:
    """``(Counter, [what went wrong])`` of one manager."""
    world, count, wrong = World(seed), collections.Counter(), []
    with tempfile.TemporaryDirectory() as folder:
        config.set_data_root(Path(folder))
        system.init()
        with contextlib.closing(open_client(system.create_client('X'), 'test')) as db:
            houses = [properties.save(db, None, {
                'OwnershipType': 'Condominium', 'ObjectType': 'Building', 'Abbreviation': short, 'Street': street, 'PostalCode': '54321', 'City': 'Beispielstadt',
                'LandArea': 900.0, 'LivingArea': 800.0, 'ShareTotal': 1000, 'Country': 'Deutschland', 'IsActive': 1}) for short, street in HOUSES]
            flats = [properties.save(db, None, {
                'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': houses[flat['house']], 'Abbreviation': f"{HOUSES[flat['house']][0]}-T{index + 1}",
                'LivingArea': 70.0, 'Share': 80, 'Country': 'Deutschland', 'IsActive': 1}) for index, flat in enumerate(world.flats)]
            account = db.insert('BankAccounts', {'Name': 'Girokonto'})
            kind = db.val("SELECT ID FROM CostTypes WHERE Code = 'HAUSGELD'")
            truth = {}
            for number, paid in enumerate(world.payments):
                truth[db.insert('BankTransactions', {**{name: value for name, value in paid.items() if name != 'flat'}, 'BankAccountID': account,
                                                     'CounterpartyName': 'Hausverwaltung Lindental', 'CounterpartyIBAN': ACCOUNT, 'DedupKey': f'k{number}'})] = flats[paid['flat']]
            newest_first, by_hand = world.rng.random() < 0.5, set()
            for _ in range(MAX_BY_HAND):
                suggest.book_safe(db, list(truth))
                left = [row['ID'] for row in db.q("SELECT ID FROM BankTransactions WHERE Status = 'open' ORDER BY BookingDate, ID")]
                if not left:
                    break
                tx = left[-1 if newest_first else 0]
                by_hand.add(tx)
                banking.book(db, tx, [{'AmountCents': db.get('BankTransactions', tx)['AmountCents'], 'CostTypeID': kind, 'PropertyID': truth[tx]}])
            for row in db.q('SELECT t.*, b.PropertyID FROM BankTransactions t LEFT JOIN Bookings b ON b.TransactionID = t.ID ORDER BY t.BookingDate, t.ID'):
                how = 'by hand' if row['ID'] in by_hand else 'left' if row['Status'] == 'open' else 'safe' if row['PropertyID'] == truth[row['ID']] else 'WRONG'
                count[world.style, how] += 1
                if how == 'WRONG':
                    wrong.append(f"{seed} ({world.style}): {row['BookingDate']} {row['AmountCents']} „{row['Purpose']}“ {row['MandateRef']} "
                                 f"-> {flats.index(row['PropertyID']) + 1 if row['PropertyID'] in flats else row['PropertyID']}, right: {flats.index(truth[row['ID']]) + 1}")
    return count, wrong


def main(first: int, number: int) -> bool:
    """Work out ``number`` managers. True if something was wrong."""
    count, wrong = collections.Counter(), []
    with multiprocessing.Pool(max(1, min(10, (os.cpu_count() or 2) - 4))) as pool:
        for found, lines in pool.imap_unordered(run, range(first, first + number)):
            count += found
            wrong += lines
    for style in sorted({style for style, _ in count}):
        print(f'{style:8}', ', '.join(f'{how}: {count[style, how]}' for how in ('safe', 'by hand', 'left', 'WRONG')))
    print(*wrong[:40], sep='\n')
    print(f'{len(wrong)} wrong of {sum(count.values())}, in {len({line.split()[0] for line in wrong})} of {number} stocks')
    return bool(wrong)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(1 if main(int(sys.argv[1]), int(sys.argv[2])) else 0)
