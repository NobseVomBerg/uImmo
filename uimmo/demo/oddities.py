# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The third demo stock: the unusual cases of letting, each played through the forms.

Three heirs own an old mill with rooms, a tower and a loft, a row of garages, a field and a coach
house, and nothing with them is ordinary: rooms let one by one, two tenants of the same name, a
mother who pays, a debit that comes back, a deposit in instalments, a meter that is exchanged.

Each case is a method marked with :func:`case`. It enters what it needs itself, on top of
:meth:`Oddities.basics`, and says with :meth:`expect` what a user would see at the end. So any
case can be played alone, again and again, in an empty stock::

    python -m uimmo.demo.oddities                       all cases, in a new folder that is named at the end
    python -m uimmo.demo.oddities --list                the names of the cases
    python -m uimmo.demo.oddities meter_exchange        this one only
    python -m uimmo.demo.oddities --data DIR ...        in a folder of your choice, to look at the result in the app

``ensure_demo`` plays all of them for the demo user, the tests play the same ones.
"""
import argparse
import datetime
import io
import re
import sys
import tempfile
import zipfile

from .. import pdfgen
from ..util import make_iban
from . import papers
from .browser import Browser, FormError
from .steps import Steps, WalkError

YEAR = 2025
OWNERS = 'Erbengemeinschaft Vogelsang'
OWNER_ADDRESS = ['Am Mühlrad 1', '54321 Beispielstadt']
PLACE = {'PostalCode': '54321', 'City': 'Beispielstadt'}
CASES = []


def iban(number: int, country: str = 'DE') -> str:
    return make_iban('AT', f'77777{number:011d}') if country == 'AT' else make_iban('DE', f'77777777{number:010d}')


OWN_IBAN, DEPOSIT_IBAN = iban(100), iban(101)


def case(title: str):
    """Mark a method as a case; ``title`` is the German sentence the report shows."""
    def mark(method):
        CASES.append((method.__name__, title))
        return method
    return mark


def movement(day: str, cents: int, name: str, account: str, purpose: str) -> dict:
    return {'BookingDate': day, 'ValueDate': day, 'AmountCents': cents, 'CounterpartyName': name,
            'CounterpartyIBAN': account, 'Purpose': purpose, 'EndToEndID': '', 'MandateRef': '', 'CreditorID': '',
            'BankRef': f'{day}-{abs(cents)}-{len(purpose)}'}


class Oddities(Steps):
    def __init__(self, browser: Browser, log=None):
        super().__init__(browser, log)
        self.played, self.failed = [], []           # names of the cases; (name, sentence)
        self.statements = 0

    # ── what every case stands on ───────────────────────────────────────────

    def basics(self) -> None:
        self.sender(OWNERS, OWNER_ADDRESS, OWN_IBAN)
        self.account('rent', 'Mietkonto Vogelsang', 'Mietenkonto', OWN_IBAN, OWNERS, 850000, f'{YEAR - 1}-12-31')
        self.account('deposit', 'Kautionskonto Vogelsang', 'Kautionskonto', DEPOSIT_IBAN, OWNERS)
        self.person('adele', 'Adele', 'Vogelsang', IsOwner='1')
        self.person('bruno', 'Bruno', 'Vogelsang-Meyer', 'Herr', IsOwner='1')
        self.person('caecilie', 'Cäcilie', 'van der Berg', IsOwner='1')
        self.whole('Mühle', Name='Alte Mühle', Street='Am Mühlrad 1', **PLACE, LandArea='4200', LivingArea='420',
                   UsableArea='90', ConstructionYear='1794')
        for who, share in (('adele', '1/2'), ('bruno', '1/4'), ('caecilie', '1/4')):
            self.owner('Mühle', who, share, '2019-11-01')

    def bank(self, *rows) -> None:
        """Drop one statement of the rent account with these movements."""
        self.statements += 1
        name = f'Auszug {self.statements:02d}.xml'
        done = self.import_statements([(name, papers.camt_statement(list(rows), OWN_IBAN, 0, f'VOG{self.statements:03d}'))])
        self.expect(done.flash[0].startswith(f'{len(rows)} '), f'{name}: {done.flash[0]}')

    def ref(self, *what) -> tuple:
        """A line as :meth:`Steps.offered` gives it: cost type code, property key, lease key, cents."""
        code, unit, lease, cents = what
        return (str(self.cost_type(code)), str(self.ids['property'][unit]) if unit else '',
                str(self.ids['lease'][lease]) if lease else '', cents)

    def best(self, words: str) -> tuple:
        """The page of a movement and its first suggestion ``(title, safe, lines, form)``."""
        page = self.movement(words)
        cards = self.cards(page)
        self.expect(cards, f'„{words}“: kein Vorschlag.')
        return page, cards[0]

    # ── tenants and rents ───────────────────────────────────────────────────

    @case('Zimmerweise vermietet, ein Zimmer wechselt zur Monatsmitte den Mieter')
    def room_by_room(self) -> None:
        for number, area in ((1, '20'), (2, '18'), (3, '22')):
            self.unit(f'Mühle-Z{number}', 'Mühle', Name=f'Zimmer {number}', Location='EG Wohngemeinschaft', LivingArea=area)
        for key, first, last, salutation, account in (
                ('lina', 'Lina', 'Okafor', 'Frau', 201), ('tom', 'Tom', 'Ørsted', 'Herr', 202),
                ('yuki', 'Yuki', 'Tanaka', 'Frau', 203), ('mehmet', 'Mehmet', 'Çelik', 'Herr', 204)):
            self.person(key, first, last, salutation, IsTenant='1', Iban=iban(account))
        self.lease('z1', 'Mühle-Z1', ['lina'], f'{YEAR}-01-01', rent=38000, advance=7000)
        self.lease('z2a', 'Mühle-Z2', ['tom'], f'{YEAR}-01-01', f'{YEAR}-05-15', rent=35000, advance=7000)
        self.lease('z2b', 'Mühle-Z2', ['mehmet'], f'{YEAR}-05-16', rent=36000, advance=7000)
        self.lease('z3', 'Mühle-Z3', ['yuki'], f'{YEAR}-01-01', rent=40000, advance=7000)
        # what a tenant works out: the whole rent times days by days of the month
        half_tom, half_mehmet = 20323, 22194
        self.bank(movement(f'{YEAR}-05-02', half_tom, 'Tom Ørsted', iban(202), 'Miete Zimmer 2 Mai anteilig 15 Tage'),
                  movement(f'{YEAR}-05-16', half_mehmet, 'Mehmet Çelik', iban(204), 'Miete Zimmer 2 ab 16. Mai'),
                  movement(f'{YEAR}-05-03', 45000, 'Lina Okafor', iban(201), 'Miete Zimmer 1 Mai'),
                  movement(f'{YEAR}-05-04', 47000, 'Yuki Tanaka', iban(203), 'Miete Zimmer 3 Mai'))
        for words, unit, lease, cents in (
                ('anteilig 15 Tage', 'Mühle-Z2', 'z2a', half_tom), ('ab 16. Mai', 'Mühle-Z2', 'z2b', half_mehmet),
                ('Zimmer 1 Mai', 'Mühle-Z1', 'z1', 45000), ('Zimmer 3 Mai', 'Mühle-Z3', 'z3', 47000)):
            _, (title, safe, lines, form) = self.best(words)
            self.expect(safe and lines == [self.ref('MIETE', unit, lease, cents)], f'{words}: angeboten wird {title}, {lines}')
            self.book(form)
        self.expect(self.tenant_account('z2a', YEAR)['Mai 2025'] == (half_tom, half_tom, 0), 'Z2: Der halbe Mai geht nicht auf.')
        self.expect(self.tenant_account('z2b', YEAR)['Mai 2025'] == (half_mehmet, half_mehmet, 0), 'Z2: Der Nachmieter geht nicht auf.')

    @case('Zwei Mieter mit demselben Nachnamen, einer zahlt zufällig die Miete des anderen')
    def same_surname(self) -> None:
        self.unit('Mühle-Loft', 'Mühle', Name='Loft', LivingArea='80')
        self.unit('Mühle-Kammer', 'Mühle', Name='Kammer', LivingArea='35')
        self.person('jan', 'Jan', 'Müller', 'Herr', IsTenant='1')
        self.person('jana', 'Jana', 'Müller', IsTenant='1')
        self.lease('jan', 'Mühle-Loft', ['jan'], f'{YEAR}-01-01', rent=52000, advance=13000)
        self.lease('jana', 'Mühle-Kammer', ['jana'], f'{YEAR}-01-01', rent=60000, advance=10000)
        self.bank(movement(f'{YEAR}-03-03', 65000, 'Jana Müller', iban(212), 'Miete Maerz Rest folgt'),
                  movement(f'{YEAR}-03-04', 65000, 'Jan Mueller', iban(211), 'Miete Maerz Loft'),
                  movement(f'{YEAR}-03-20', 5000, 'Jana Müller', iban(212), 'Rest Miete Maerz'))
        page, (title, safe, lines, form) = self.best('Rest folgt')
        self.expect(lines == [self.ref('MIETE', 'Mühle-Kammer', 'jana', 65000)] and not safe,
                    f'Jana zahlt 650 €: angeboten wird {title}' + (' als sicher' if safe else ''))
        self.book(form)
        _, (title, safe, lines, form) = self.best('Maerz Loft')
        self.expect(lines == [self.ref('MIETE', 'Mühle-Loft', 'jan', 65000)], f'Jan zahlt 650 €: angeboten wird {title}')
        self.book(form)
        _, (title, _, lines, form) = self.best('Rest Miete Maerz')
        self.expect(lines == [self.ref('MIETE', 'Mühle-Kammer', 'jana', 5000)], f'Janas Rest: angeboten wird {title}')
        self.book(form)
        self.expect(self.tenant_account('jana', YEAR)['März 2025'] == (70000, 70000, 0), 'Janas März geht nicht auf.')
        self.expect(self.tenant_account('jan', YEAR)['März 2025'] == (65000, 65000, 0), 'Jans März geht nicht auf.')

    @case('Wohnung und Garage in einer Überweisung')
    def flat_and_garage(self) -> None:
        self.whole('Hof', kind='Garage', Name='Garagenhof', Street='Am Mühlrad 3', **PLACE, LandArea='300')
        self.unit('Hof-G1', 'Hof', 'Garage', Name='Garage 1')
        self.unit('Mühle-OG', 'Mühle', Name='Wohnung OG', LivingArea='74')
        self.person('svenja', 'Svenja', 'Kowalczyk', IsTenant='1', Iban=iban(221))
        self.lease('og', 'Mühle-OG', ['svenja'], f'{YEAR}-01-01', rent=61000, advance=14000)
        self.lease('g1', 'Hof-G1', ['svenja'], f'{YEAR}-01-01', other=5500, persons=0)
        self.bank(movement(f'{YEAR}-03-03', 80500, 'Svenja Kowalczyk', iban(221), 'Miete und Garage 03/2025'),
                  movement(f'{YEAR}-04-02', 75000, 'Svenja Kowalczyk', iban(221), 'Miete 04/2025'),
                  movement(f'{YEAR}-04-02', 5500, 'Svenja Kowalczyk', iban(221), 'Garage 04/2025'))
        both = sorted([self.ref('MIETE', 'Mühle-OG', 'og', 75000), self.ref('MIETE', 'Hof-G1', 'g1', 5500)])
        _, (title, _, lines, form) = self.best('Miete und Garage 03/2025')
        self.expect(lines == both, f'Wohnung und Garage zusammen: angeboten wird {title}, {lines}')
        self.book(form)
        for words, lines_wanted in (('Miete 04/2025', [both[0] if both[0][3] == 75000 else both[1]]),
                                    ('Garage 04/2025', [both[0] if both[0][3] == 5500 else both[1]])):
            _, (title, safe, lines, form) = self.best(words)
            self.expect(safe and lines == lines_wanted, f'{words}: angeboten wird {title}')
            self.book(form)
        for key, due in (('og', 75000), ('g1', 5500)):
            account = self.tenant_account(key, YEAR)
            self.expect(account['März 2025'] == account['April 2025'] == (due, due, 0), f'{key}: Mieterkonto geht nicht auf.')

    @case('Eine Lastschrift platzt, die Miete kommt ein zweites Mal')
    def returned_debit(self) -> None:
        self.unit('Mühle-DG', 'Mühle', Name='Wohnung DG', LivingArea='58')
        self.person('igor', 'Igor', 'Petrow', 'Herr', IsTenant='1', Iban=iban(231))
        self.lease('dg', 'Mühle-DG', ['igor'], f'{YEAR}-01-01', rent=54000, advance=11000)
        self.bank(movement(f'{YEAR}-04-01', 65000, 'Igor Petrow', iban(231), 'Miete DG 04/2025'),
                  movement(f'{YEAR}-04-07', -65000, 'Igor Petrow', iban(231), 'Ruecklastschrift Miete DG 04/2025 mangels Deckung'),
                  movement(f'{YEAR}-04-15', 65000, 'Igor Petrow', iban(231), 'Miete DG 04/2025 zweiter Versuch'))
        for words, cents in (('mangels Deckung', -65000), ('zweiter Versuch', 65000)):
            _, (title, _, lines, form) = self.best(words)
            self.expect(lines == [self.ref('MIETE', 'Mühle-DG', 'dg', cents)], f'{words}: angeboten wird {title}, {lines}')
            self.book(form)
        april = self.tenant_account('dg', YEAR)['April 2025']
        self.expect(april == (65000, 0, -65000), f'Nach der Rückgabe: {april}')
        page = self.search(self.open('/transactions?status=open&year=all'), 'DG 04/2025')
        self.expect(len(self.rows(page)) == 1, 'Die erste Zahlung müsste noch offen sein.')
        self.accept(self.open(self.targets(page)[0]), 'Miete 04/2025')
        self.expect(self.tenant_account('dg', YEAR)['April 2025'] == (65000, 65000, 0), 'Am Ende geht der April nicht auf.')

    @case('Die Mutter überweist für den Sohn, mit anderem Namen')
    def paid_by_the_mother(self) -> None:
        self.unit('Mühle-Turm', 'Mühle', Name='Turmzimmer', LivingArea='24')
        self.person('paul', 'Paul', 'Winzer', 'Herr', IsTenant='1')
        self.lease('turm', 'Mühle-Turm', ['paul'], f'{YEAR}-02-01', rent=30000, advance=6000)
        self.bank(movement(f'{YEAR}-02-03', 36000, 'Gerda Holm', iban(241), 'fuer meinen Sohn, Februar'),
                  movement(f'{YEAR}-03-03', 36000, 'Gerda Holm', iban(241), 'fuer meinen Sohn, Maerz'))
        page = self.movement('Sohn, Februar')
        self.expect(not any(safe for _, safe, _, _ in self.cards(page)), 'Für eine Unbekannte darf nichts sicher sein.')
        self.book_lines(page, [{'amount': 36000, 'cost_type': 'MIETE', 'property': 'Mühle-Turm', 'lease': 'turm',
                                'from': f'{YEAR}-02-01', 'to': f'{YEAR}-02-28', 'text': 'Miete 02/2025'}])
        _, (title, safe, lines, form) = self.best('Sohn, Maerz')
        self.expect(safe and lines == [self.ref('MIETE', 'Mühle-Turm', 'turm', 36000)],
                    f'Beim zweiten Mal müsste die Zuordnung gelernt sein: {title}')
        self.book(form)

    @case('Mieten gebucht, bevor es den Mietvertrag gab, und eine im Monat des Mieterwechsels')
    def rent_booked_to_the_flat(self) -> None:
        """Who books by hand chooses the flat and thinks no further. But the account of a tenant goes by the lease."""
        self.unit('Mühle-Backhaus', 'Mühle', Name='Altes Backhaus', LivingArea='41')
        self.person('ruth', 'Ruth', 'Amsel', 'Frau', IsTenant='1')
        self.person('nils', 'Nils', 'Fährmann', 'Herr', IsTenant='1')
        self.bank(*(movement(f'{YEAR}-{month:02d}-02', 50000, 'Selma Winkelmann', iban(401), f'Backhaus Nr. {month}') for month in (1, 2, 5)),
                  movement(f'{YEAR}-03-04', 50000, 'Jobst Winkelmann', iban(402), 'Backhaus Nr. 3 fuer meine Schwester'),
                  movement(f'{YEAR}-06-18', 20000, 'Arne Lundgren', iban(403), 'Backhaus erste Rate'))

        def to_the_flat(words: str, expect: str = 'success', **more):
            form = self.editor(self.movement(words))
            return self.send(form, {'cost_type': self.cost_type('MIETE'), 'property': self.ids['property']['Mühle-Backhaus'], **more}, 'Buchen', expect)
        for month in (1, 2):
            said = to_the_flat(f'Backhaus Nr. {month}').flash[0]
            self.expect(said == 'Gebucht.', f'Ohne Mietvertrag gibt es nichts zu sagen: {said}')
        self.lease('back1', 'Mühle-Backhaus', ['ruth'], f'{YEAR}-01-01', f'{YEAR}-06-15', rent=41000, advance=9000)
        self.lease('back2', 'Mühle-Backhaus', ['nils'], f'{YEAR}-06-16', rent=43000, advance=9000)
        page = self.open(f"/leases?id={self.ids['lease']['back1']}&year={YEAR}")
        self.expect('2 Zahlungen, zusammen 1.000,00 €, gehören wohl zu diesem Mietvertrag, sind aber ohne ihn gebucht.' in page.plain(),
                    'Der Mietvertrag nennt die beiden Mieten nicht, die ihm fehlen.')
        self.press(page, 'Diesem Mietvertrag zuordnen')
        said = to_the_flat('fuer meine Schwester').flash[0]
        self.expect(said == f'Gebucht. Mietvertrag: Mühle-Backhaus – Amsel, Ruth (03/{YEAR}).', f'Im März kommt nur ein Mietvertrag in Frage: {said}')
        _, (title, safe, lines, form) = self.best('Backhaus Nr. 5')
        self.expect(safe and lines == [self.ref('MIETE', 'Mühle-Backhaus', 'back1', 50000)], f'Nun müsste die App das Konto kennen: {title}')
        self.book(form)
        months = self.tenant_account('back1', YEAR)
        self.expect([months[f'{name} {YEAR}'][2] for name in ('Januar', 'Februar', 'März', 'Mai')] == [0, 0, 0, 0], f'Es geht nicht auf: {months}')
        said = to_the_flat('erste Rate', 'error').flash[0]
        self.expect(said.startswith('Zu Mühle-Backhaus passen mehrere Mietverträge: Amsel, Ruth'), f'Im Juni müsste die App nachfragen: {said}')
        to_the_flat('erste Rate', lease=self.ids['lease']['back2'])
        self.expect(self.tenant_account('back2', YEAR)[f'Juni {YEAR}'] == (26000, 20000, -6000), 'Die Rate steht nicht beim Nachmieter.')

    @case('Kaution in drei Raten mit der Miete, am Ende abzüglich Schaden zurück')
    def deposit_in_instalments(self) -> None:
        self.unit('Mühle-EG', 'Mühle', Name='Wohnung EG', LivingArea='66')
        self.person('aylin', 'Aylin', 'Demirtaş', IsTenant='1', Iban=iban(251))
        self.lease('eg', 'Mühle-EG', ['aylin'], f'{YEAR}-02-01', f'{YEAR}-08-31', rent=60000, advance=15000, deposit=180000)
        rows = [movement(f'{YEAR}-0{month}-01', 135000, 'Aylin Demirtaş', iban(251), f'Miete und Kaution Teil {month - 1}')
                for month in (2, 3, 4)]
        rows += [movement(f'{YEAR}-05-02', 75000, 'Aylin Demirtaş', iban(251), 'Miete 05/2025 EG'),
                 movement(f'{YEAR}-10-15', -150000, 'Aylin Demirtaş', iban(251), 'Rueckzahlung Kaution abzgl. Tuerschaden')]
        self.bank(*rows)
        for part in (1, 2, 3):
            page = self.movement(f'Kaution Teil {part}')
            wanted = sorted([self.ref('MIETE', 'Mühle-EG', 'eg', 75000), self.ref('KAUTION', 'Mühle-EG', 'eg', 60000)])
            card = next((c for c in self.cards(page) if c[2] == wanted), None)
            self.expect(card, f'Rate {part}: Miete und Kaution werden nicht angeboten, sondern {[c[0] for c in self.cards(page)]}')
            self.book(card[3])
        _, (title, safe, lines, form) = self.best('Miete 05/2025 EG')
        self.expect(safe and lines == [self.ref('MIETE', 'Mühle-EG', 'eg', 75000)], f'Nach der letzten Rate: {title}')
        self.book(form)
        _, (title, _, lines, form) = self.best('abzgl. Tuerschaden')
        self.expect(lines == [self.ref('KAUTION', 'Mühle-EG', 'eg', -150000)], f'Rückzahlung: angeboten wird {title}')
        self.book(form)
        # what is kept for the damaged door leaves the deposit and becomes an income, without the bank
        for cents, code in ((-30000, 'KAUTION'), (30000, 'SONSTIGE_EINNAHME')):
            self.cash(f'{YEAR}-10-15', cents, code, 'Mühle-EG', 'eg', 'Einbehalt Türschaden')
        journal = self.choose(self.open('/transactions/journal?year=all'), 'cost_type', 'Kaution (N)')
        cents = [self.cents(row[5]) for row in self.rows(journal) if 'Mühle-EG' in row[1]]
        self.expect(sum(cents) == 0 and len(cents) == 5, f'Die Kaution müsste bei null stehen: {cents}')
        self.open('/transactions/journal?cost_type=')

    @staticmethod
    def cents(text: str) -> int:
        from .. import money
        return money.parse(text.replace('€', '').strip())

    def cash(self, day: str, cents: int, code: str, unit: str = '', lease: str = '', text: str = '', **more) -> int:
        """A booking without a bank movement, entered in the journal."""
        form = self.open('/transactions/journal').form('/transactions/journal/save')
        page = self.send(form, {'BookingDate': day, 'AmountCents': self.eur(cents), 'CostTypeID': self.cost_type(code),
                                'PropertyID': self.ids['property'][unit] if unit else '',
                                'LeaseID': self.ids['lease'][lease] if lease else '', 'Text': text, **more})
        return self.id_in(page)

    @case('Umzug im Haus: Kaution in Raten, eine ausgefallene Miete, ein früherer Name und ein falsches Jahr')
    def moving_in_the_house(self) -> None:
        """A couple moves from one flat of the mill to a smaller one in the middle of August. Their deposit comes in
        instalments and goes along, the rent of July never came and is paid off bit by bit, and until autumn the
        account of one of them is still in the former name."""
        for name, area in (('Mühle-West', '64'), ('Mühle-Nord', '58')):
            self.unit(name, 'Mühle', Name=name.replace('-', ' '), LivingArea=area)
        self.person('ole', 'Ole', 'Lindqvist', 'Herr', IsTenant='1', Iban=iban(371))
        self.person('thea', 'Thea', 'Lindqvist', IsTenant='1')
        both = ['ole', 'thea']
        self.lease('west', 'Mühle-West', both, f'{YEAR}-03-10', f'{YEAR}-08-18', rent=43000, advance=13000, deposit=135000, persons=2)
        # the new lease gets last year's date; the app asks, because the couple leaves the other flat a year later to the day
        self.lease('nord', 'Mühle-Nord', both, f'{YEAR - 1}-08-18', rent=40000, advance=13000, deposit=110000, persons=2)
        page = self.open(f"/leases?id={self.ids['lease']['nord']}&year=all")
        self.expect(f'Ist der 18.08.{YEAR} gemeint?' in page.plain(), 'Das falsche Jahr im Mietbeginn fällt nicht auf.')
        page = self.press(page, f'Mietbeginn auf 18.08.{YEAR} ändern')
        self.expect('Umgezogen aus Mühle-West' in page.plain(), 'Der neue Vertrag schließt nicht an den alten an.')
        before, now = 'Thea Marquardt', 'Thea Lindqvist'
        with_deposit = 'Miete und Kautionsrate Lindqvist/Marquardt'
        self.bank(movement(f'{YEAR}-03-10', 45000, 'Ole Lindqvist', iban(371), 'Kaution 1. Rate Lindqvist'),
                  movement(f'{YEAR}-03-11', 39742, 'Ole Lindqvist', iban(371), 'Miete Maerz anteilig Lindqvist'),
                  movement(f'{YEAR}-03-28', 71000, before, iban(372), with_deposit),                      # 560 and 150
                  movement(f'{YEAR}-04-28', 71000, before, iban(372), with_deposit),
                  movement(f'{YEAR}-05-28', 71000, before, iban(372), with_deposit),
                  movement(f'{YEAR}-07-29', 71000, before, iban(372), with_deposit),                      # August; that of July is missing
                  movement(f'{YEAR}-08-28', 58000, before, iban(372), 'Miete, Kaution letzter Teil'),     # 530 and 50
                  movement(f'{YEAR}-09-29', 61000, before, iban(372), 'Miete Lindqvist + 80E Mietschuld'))        # 530 and 80
        page = self.click(self.open(f"/leases?id={self.ids['lease']['nord']}&year={YEAR}"), 'Ansehen und buchen')
        self.expect('8 offene Zahlungen' in page.plain(), 'Auch was unter dem früheren Namen kam, gehört in die Liste.')
        page = self.send(page.form('/leases/payments/book'))                        # what is safe is ticked already
        # who pays there is not certain yet, but one look shows that every line is split the way it was meant
        page = self.send(page.form('/leases/payments/book'), {'tx': self.boxes(page, 'tx')})
        self.expect('/leases/payments' not in page.url, 'Es bleiben Zahlungen übrig.')
        account = {**self.tenant_account('west', YEAR), **{f'{month} neu': row for month, row in self.tenant_account('nord', YEAR).items()}}
        self.expect(account[f'Juli {YEAR}'] == (56000, 8000, -48000), f'Juli: Die erste Rate von 80 € fehlt: {account}')
        self.expect(account[f'August {YEAR}'][2] == 0 and account[f'August {YEAR} neu'][2] >= 0, f'Der Umzugsmonat geht nicht auf: {account}')
        self.expect(all(account[f'{month} {YEAR}'][2] == 0 for month in ('März', 'April', 'Mai', 'Juni'))
                    and all(account[f'{month} {YEAR} neu'][2] == 0 for month in ('September', 'Oktober')),
                    f'Die übrigen Monate gehen nicht auf: {account}')
        said = self.open(f"/leases?id={self.ids['lease']['nord']}&year={YEAR}").plain()
        self.expect('Vereinbart 1.100,00 € Aus dem vorigen Vertrag 900,00 € Hier gezahlt 200,00 € Noch offen –' in said,
                    f"Die Kaution ist nicht vollständig: {said[said.find('Vereinbart'):][:160]}")
        # from now on the account is known, and so is what the 80 are for; these three are left to whoever tries the page
        self.bank(*[movement(f'{YEAR}-{day}', 61000, now, iban(372), 'Miete Lindqvist + 80E Mietschuld') for day in ('10-29', '11-27', '12-29')])
        page = self.click(self.open(f"/leases?id={self.ids['lease']['nord']}&year={YEAR}"), 'Ansehen und buchen')
        self.expect('3 offene Zahlungen' in page.plain() and len(self.ticked(page, 'tx')) == 3, 'Die weiteren Raten müssten jetzt sicher sein.')

    @case('Ein Acker, verpachtet gegen eine Zahlung im Jahr')
    def field_by_the_year(self) -> None:
        self.whole('Acker', kind='Grundstück', Name='Acker am Bach', **PLACE, LandArea='12000')
        self.company('biohof', 'Biohof Grünschnabel GbR', IsTenant='1', IsSupplier='', Iban=iban(261))
        self.lease('acker', 'Acker', ['biohof'], f'{YEAR}-01-01', rent=3000, persons=0)
        self.bank(movement(f'{YEAR}-10-01', 36000, 'Biohof Gruenschnabel GbR', iban(261), 'Pacht 2025 Acker am Bach'))
        page, (title, safe, _, _) = self.best('Pacht 2025')
        self.expect(not safe, f'Eine Jahrespacht gegen eine Monatsmiete darf nicht sicher sein: {title}')
        self.book_lines(page, [{'amount': 36000, 'cost_type': 'MIETE', 'property': 'Acker', 'lease': 'acker',
                                'from': f'{YEAR}-01-01', 'to': f'{YEAR}-12-31', 'text': 'Pacht 2025'}])
        account = self.tenant_account('acker', YEAR)
        self.expect(len(account) == 12 and all(month == (3000, 3000, 0) for month in account.values()),
                    f'Die Pacht gilt für zwölf Monate, das Konto zeigt {account}')

    @case('Zwei Monatsmieten auf einmal')
    def two_months_at_once(self) -> None:
        self.unit('Mühle-Anbau', 'Mühle', Name='Anbau', LivingArea='44')
        self.person('noor', 'Noor', 'Haddad', IsTenant='1', Iban=iban(271, 'AT'))
        self.lease('anbau', 'Mühle-Anbau', ['noor'], f'{YEAR}-06-01', rent=43000, advance=9000)
        self.bank(movement(f'{YEAR}-06-02', 104000, 'Noor Haddad', iban(271, 'AT'), 'Miete Juni und Juli 2025 wg. Urlaub'))
        page, (title, safe, _, _) = self.best('wg. Urlaub')
        self.expect(not safe, f'Zwei Mieten auf einmal brauchen einen Blick: {title}')
        self.book_lines(page, [{'amount': 104000, 'cost_type': 'MIETE', 'property': 'Mühle-Anbau', 'lease': 'anbau',
                                'from': f'{YEAR}-06-01', 'to': f'{YEAR}-07-31', 'text': 'Miete Juni und Juli'}])
        account = self.tenant_account('anbau', YEAR)
        self.expect(account['Juni 2025'] == account['Juli 2025'] == (52000, 52000, 0), f'Juni und Juli: {account}')

    @case('Die Eigentümerin zahlt ein: eine Miete, die sie bar bekam, und eigenes Geld')
    def paid_in_by_the_owner(self) -> None:
        """One rent is handed over in cash, and Adele pays it into the account, for the books. She pays in money of her own
        as well, once just as much. Only the purpose says which is which."""
        self.unit('Mühle-Erker', 'Mühle', Name='Erkerwohnung', LivingArea='39')
        self.person('milan', 'Milan', 'Dworak', 'Herr', IsTenant='1')
        self.lease('erker', 'Mühle-Erker', ['milan'], f'{YEAR}-04-01', rent=36000, advance=8000)
        his, hers = ('Milan Dworak', iban(381)), ('Adele Vogelsang', iban(391))
        self.bank(movement(f'{YEAR}-04-03', 44000, *his, 'Miete Erker'),
                  movement(f'{YEAR}-05-05', 44000, *his, 'Miete Erker'),
                  movement(f'{YEAR}-05-20', 44000, *hers, 'Vorschuss Dachdecker'),
                  movement(f'{YEAR}-06-06', 44000, *hers, 'Miete Juni Milan Dworak, bar erhalten'),
                  movement(f'{YEAR}-06-12', 90000, *hers, 'Einlage Heizung'),
                  movement(f'{YEAR}-07-03', 44000, *his, 'Miete Erker'))
        page = self.click(self.open(f"/leases?id={self.ids['lease']['erker']}&year={YEAR}"), 'Ansehen und buchen')
        self.expect('4 offene Zahlungen' in page.plain() and self.boxes(page, 'tx', 'bar erhalten')
                    and not any(words in page.plain() for words in ('Dachdecker', 'Heizung')),
                    'Zu den Zahlungen des Mieters gehört die bare Miete, das eigene Geld der Eigentümerin nicht.')
        self.expect(not self.cards(self.movement('Vorschuss Dachdecker')), 'Für das eigene Geld wird etwas angeboten.')
        page = self.send(page.form('/leases/payments/book'), {'tx': self.boxes(page, 'tx')})
        account = self.tenant_account('erker', YEAR)
        self.expect(all(account[f'{month} {YEAR}'] == (44000, 44000, 0) for month in ('April', 'Mai', 'Juni', 'Juli')),
                    f'April bis Juli gehen nicht auf: {account}')
        # once said, it is known for the next time
        self.book_lines(self.movement('Vorschuss Dachdecker'), [{'amount': 44000, 'cost_type': 'PRIVAT'}])
        _, (title, safe, lines, form) = self.best('Einlage Heizung')
        self.expect(safe and [(line[0], line[3]) for line in lines] == [(str(self.cost_type('PRIVAT')), 90000)],
                    f'Die zweite Einlage: angeboten wird {title}')
        self.book(form)

    @case('Alter Mietvertrag: Die Vorauszahlung wurde zweimal angepasst, die Abrechnungen dazu kommen später')
    def old_lease_adjusted(self) -> None:
        self.unit('Mühle-Kontor', 'Mühle', Name='Altes Kontor', Location='1. OG', LivingArea='64')
        self.person('greta', 'Greta', 'Thorvald', IsTenant='1', Iban=iban(395))
        self.lease('kontor', 'Mühle-Kontor', ['greta'], f'{YEAR - 4}-03-01', rent=53500, advance=12500, persons=2)
        def paid(first: int, last: int, cents: int) -> list:
            return [movement(f'{YEAR}-{month:02d}-03', cents, 'Greta Thorvald', iban(395), 'Miete altes Kontor') for month in range(first, last + 1)]
        self.bank(*paid(1, 6, 68500), *paid(7, 9, 71000))
        page = self.open(f"/leases?id={self.ids['lease']['kontor']}&year={YEAR}")
        self.expect('Wurde die Miete angepasst?' in page.plain() and self.marks(page) == [False, False],
                    'Es kommt mehr, als im Mietvertrag steht: Danach müsste gefragt werden, ohne etwas anzukreuzen.')
        head = ['Erbengemeinschaft Vogelsang, Am Mühlrad 1, 54321 Beispielstadt', 'Frau Greta Thorvald, Altes Kontor']
        page = self.drop(page, '/documents/upload', [
            ('Abrechnung erstes Jahr.pdf', sheet(
                f'Nebenkostenabrechnung {YEAR - 2}', *head, f'21.05.{YEAR - 1}', f'Abrechnungszeitraum: 01.01.{YEAR - 2} - 31.12.{YEAR - 2}',
                'Grundsteuer 402,10 €', 'Wasser und Abwasser 611,85 €', 'Müllabfuhr 288,40 €', 'Versicherung 514,65 €',
                'Summe Ihrer Kosten 1.817,00 €', 'Ihre Vorauszahlungen 12 x 125,00 € = 1.500,00 €', 'Nachzahlung 317,00 €',
                f'Ihre monatliche Vorauszahlung erhöht sich ab dem 01.07.{YEAR - 1} von 125,00 € auf 150,00 €.'), 'application/pdf'),
            ('Abrechnung zweites Jahr.pdf', sheet(
                f'Nebenkostenabrechnung {YEAR - 1}', *head, f'19.05.{YEAR}', f'Abrechnungszeitraum: 01.01.{YEAR - 1} - 31.12.{YEAR - 1}',
                'Summe Ihrer Kosten 2.004,00 €', 'Ihre Vorauszahlungen 1.650,00 €', 'Nachzahlung 354,00 €', f'Neue Miete ab 01.07.{YEAR}',
                'Grundmiete 535,00 €', 'Betriebskostenvorauszahlung 175,00 €', 'Gesamtmiete 710,00 €'), 'application/pdf')])
        self.expect('Darin stehen 2 neue Miethöhen' in page.flash[0] and self.marks(page) == [True, True],
                    f'Beide Abrechnungen nennen eine neue Miete: {page.flash}')
        page = self.send(page.form('/leases/terms/take'))
        self.expect('Wurde die Miete angepasst?' not in page.plain(), 'Nach dem Eintragen wird noch einmal gefragt.')
        page = self.click(page, 'Ansehen und buchen')
        self.expect(len(self.ticked(page, 'tx')) == 9, f"Mit den neuen Miethöhen ist jede Zahlung sicher: {len(self.ticked(page, 'tx'))} von 9")
        self.send(page.form('/leases/payments/book'))
        account = self.tenant_account('kontor', YEAR)
        self.expect(all(account[f'{month} {YEAR}'][2] == 0 for month in ('Januar', 'Juni', 'Juli', 'September')),
                    f'Das Mieterkonto geht nicht auf: {account}')
        # what came next nobody has explained yet; it is left to whoever tries the page
        self.bank(*paid(10, 12, 73500))
        page = self.open(f"/leases?id={self.ids['lease']['kontor']}&year={YEAR}")
        self.expect(self.marks(page) == [False] and 'Ein Dokument dazu fehlt.' in page.plain(),
                    'Seit Oktober kommt wieder mehr: Danach wird nicht gefragt.')

    # ── costs ───────────────────────────────────────────────────────────────

    @case('Eine Rechnung für zwei Häuser, erst falsch aufgeteilt')
    def one_invoice_two_houses(self) -> None:
        self.whole('Remise', Name='Remise', Street='Am Mühlrad 5', **PLACE, LandArea='250', LivingArea='90')
        self.company('kehrer', 'Kaminkehrer Schwarz & Söhne', Iban=iban(281))
        self.bank(movement(f'{YEAR}-03-12', -18035, 'Kaminkehrer Schwarz & Soehne', iban(281), 'RE 77-3 Muehle und Remise'))
        page = self.movement('RE 77-3')
        lines = [{'amount': -10035, 'cost_type': 'SCHORNSTEINFEGER', 'property': 'Mühle', 'labor': 6000,
                  'from': f'{YEAR}-01-01', 'to': f'{YEAR}-12-31'},
                 {'amount': -8000, 'cost_type': 'SCHORNSTEINFEGER', 'property': 'Remise', 'labor': 4000,
                  'from': f'{YEAR}-01-01', 'to': f'{YEAR}-12-31'}]
        page = self.book_lines(page, [lines[0], {**lines[1], 'amount': -8100}], refused=True)       # 1 € too much
        self.expect('-181,35' in page.flash[0], f'Meldung bei falscher Summe: {page.flash[0]}')
        typed = [field.value for field in self.editor(page).named('amount')]
        self.expect(typed == ['-100,35', '-81,00'], f'Nach der Ablehnung stehen im Editor {typed} statt der eingegebenen Zeilen.')
        self.book_lines(page, lines)                                # goes on from what was typed
        for house, cents in (('Mühle', -10035), ('Remise', -8000)):
            journal = self.open(f"/transactions/journal?year={YEAR}&property={self.ids['property'][house]}")
            found = [row for row in self.rows(journal) if row[2] == 'Schornsteinreinigung']
            self.expect([self.cents(row[5]) for row in found] == [cents], f'{house}: im Journal steht {found}')
        self.open('/transactions/journal?property=')

    @case('Der Versorger zahlt etwas zurück')
    def money_back_from_a_supplier(self) -> None:
        self.company('werke', 'Stadtwerke Beispielstadt', Iban=iban(291))
        self.bank(movement(f'{YEAR}-02-10', -9000, 'Stadtwerke Beispielstadt', iban(291), 'Abschlag Allgemeinstrom Am Muehlrad 1'),
                  movement(f'{YEAR}-11-20', 12345, 'Stadtwerke Beispielstadt', iban(291), 'Gutschrift Allgemeinstrom Am Muehlrad 1'))
        for words, cents in (('Abschlag Allgemeinstrom', -9000), ('Gutschrift Allgemeinstrom', 12345)):
            _, (title, _, lines, form) = self.best(words)
            self.expect(lines == [self.ref('ALLGEMEINSTROM', 'Mühle', '', cents)], f'{words}: angeboten wird {title}, {lines}')
            self.book(form)

    @case('Bar bezahlt, vertippt, korrigiert, wieder gelöscht')
    def paid_in_cash(self) -> None:
        booking = self.cash(f'{YEAR}-07-14', -4550, 'INSTANDHALTUNG', 'Mühle', text='Schlüsseldienst bar')
        form = self.open(f'/transactions/journal?id={booking}').form('/transactions/journal/save')
        self.expect(form.value('AmountCents') == '-45,50', f"Betrag im Formular: {form.value('AmountCents')}")
        self.send(form, {'AmountCents': '-54,50'}, button='Speichern')
        page = self.open(f'/transactions/journal?id={booking}&year={YEAR}')
        self.expect(['-54,50 €'] == [row[5] for row in self.rows(page) if 'Schlüsseldienst' in row[3]], 'Die Korrektur fehlt.')
        self.send(page.form('/transactions/journal/save'), button='Löschen')
        page = self.open(f'/transactions/journal?year={YEAR}')
        self.expect(not [row for row in self.rows(page) if 'Schlüsseldienst' in row[3]], 'Die gelöschte Buchung steht noch da.')

    @case('Gas: Abschläge das ganze Jahr, eine Abrechnung von Juli bis Juni')
    def gas_from_july_to_june(self) -> None:
        self.whole('Brennerei', Name='Alte Brennerei', Street='Am Mühlrad 17', **PLACE, LandArea='500', LivingArea='130')
        self.person('jonte', 'Jonte', 'Kessler', 'Herr', IsTenant='1')
        self.lease('brennerei', 'Brennerei', ['jonte'], '2022-01-01', rent=80000, heating=18000)
        self.company('gas', 'Nordgas Beispielland GmbH', Iban=iban(341))
        paid = [(f'{YEAR}-{month:02d}-01', -18000) for month in range(8, 13)] + [
            (f'{YEAR + 1}-{month:02d}-01', -18000) for month in range(1, 7)] + [(f'{YEAR + 1}-08-01', -19000)]
        self.bank(*[movement(day, cents, 'Nordgas Beispielland GmbH', iban(341), f'Abschlag Erdgas {day[5:7]}/{day[:4]} Kd-Nr. 550217')
                    for day, cents in paid],
                  movement(f'{YEAR + 1}-07-21', -8460, 'Nordgas Beispielland GmbH', iban(341), 'Rechnung NG-7781 Kd-Nr. 550217'))
        self.upload('gas:vertrag', 'Gasliefervertrag.pdf', sheet(
            'Vertrag über die Lieferung von Erdgas', 'Nordgas Beispielland GmbH', 'Kundennummer: 550217', f'Datum: 14.06.{YEAR}',
            'Lieferstelle: Am Mühlrad 17, 54321 Beispielstadt', 'Der monatliche Abschlag wird jährlich angepasst.'))
        self.save_paper('gas:vertrag')
        page = self.upload('gas:rechnung', 'Gasrechnung.pdf', sheet(
            'Jahresabrechnung Erdgas', 'Nordgas Beispielland GmbH', 'Rechnungsnummer: NG-7781', 'Kundennummer: 550217',
            f'Datum: 08.07.{YEAR + 1}', 'Verbrauchsstelle: Am Mühlrad 17, 54321 Beispielstadt',
            f'Abrechnungszeitraum 01.07.{YEAR} bis 30.06.{YEAR + 1}', 'Gesamtbetrag 2.064,60 EUR',
            'Geleistete Abschläge 1.980,00 EUR', 'Nachzahlung 84,60 EUR'))
        form = page.form('/documents/save')
        read = [str(form.value(name)) for name in ('AmountCents', 'PeriodFrom', 'PeriodTo', 'PropertyID', 'CostTypeID')]
        self.expect(read == ['84,60', f'{YEAR}-07-01', f'{YEAR + 1}-06-30', str(self.ids['property']['Brennerei']),
                             str(self.cost_type('HEIZUNG'))], f'Aus der Gasrechnung wurde gelesen: {read}')
        self.save_paper('gas:rechnung')
        done = self.put_payments('gas:rechnung', book=True)
        self.expect(done.flash[0].startswith('12 Kontobewegungen verknüpft, 12 gebucht.'),
                    f'Zur Rechnung gehören elf Abschläge und der Rest, der Abschlag danach nicht: {done.flash[0]}')
        done = self.put_payments('gas:vertrag')
        self.expect(done.flash[0] == '13 Kontobewegungen verknüpft.', f'Zum Vertrag gehören alle Zahlungen: {done.flash[0]}')
        for key, count in (('gas:rechnung', 12), ('gas:vertrag', 13)):
            self.expect(f'🏦 {count}' in ' '.join(self.paper_row(key)), f'In der Liste der Dokumente steht {self.paper_row(key)}.')
        row = self.rows(self.search(self.open('/transactions?status=&year=all'), 'Erdgas 03/'))
        self.expect(len(row) == 1 and row[0][-1] == '📎 2', f'Am Abschlag für März hängen Vertrag und Rechnung, die Liste zeigt {row}')
        # the rest is for both years: divided by days, as the bill names no parts
        page = self.send(self.editor(self.movement('NG-7781')), button='Zum Jahreswechsel teilen', expect='info')
        parts = [[field.value for field in self.editor(page).named(name)] for name in ('amount', 'period_from', 'period_to')]
        self.expect(parts == [['-42,65', '-41,95'], [f'{YEAR}-07-01', f'{YEAR + 1}-01-01'], [f'{YEAR}-12-31', f'{YEAR + 1}-06-30']],
                    f'Geteilt zum Jahreswechsel: {parts}')
        self.book(self.editor(page))
        self.settle('Brennerei', f'{YEAR}-01-01', f'{YEAR}-12-31')
        plain = self.open(f"/settlements?id={self.ids['settlement']['Brennerei']}").plain()
        self.expect('Zeitraum über die Abrechnung hinaus' in plain and '2.064,60 € 1.040,78 € 942,65 €' in plain,
                    'Die Abrechnung vergleicht nicht, was nach Tagen in ihr Jahr gehört und was dort gebucht ist.')

    @case('Die Abrechnung passt die Vorauszahlungen an, auch in einer Staffelmiete, und wird noch einmal geöffnet')
    def advances_from_the_statement(self) -> None:
        """Three flats in an old granary cost the same. One tenant pays too little and has a graduated rent, one pays far too much, one
        has moved out. The letters name the new advance, and a cost that was typed in wrong comes to light afterwards."""
        self.whole('Kornhaus', Name='Kornspeicher', Street='Am Mühlrad 23', **PLACE, LandArea='800', LivingArea='180')
        for number, first, last in ((1, 'Fenja', 'Olbrich'), (2, 'Aris', 'Kallweit'), (3, 'Levke', 'Torum')):
            self.unit(f'Kornhaus-{number}', 'Kornhaus', Name=f'Wohnung {number}', LivingArea='60')
            self.person(first.lower(), first, last, IsTenant='1')
        self.lease('korn1', 'Kornhaus-1', ['fenja'], f'{YEAR - 2}-01-01', rent=48000, advance=9000, heating=6000)
        self.lease('korn2', 'Kornhaus-2', ['aris'], f'{YEAR - 3}-05-01', rent=50000, advance=26000)
        self.lease('korn3', 'Kornhaus-3', ['levke'], f'{YEAR - 4}-01-01', f'{YEAR}-10-31', rent=47000, advance=15000)
        step = f'{datetime.date.today().year + 3}-01-01'
        self.rent_from('korn1', step, 51000, 9000, 6000)                    # the next step, agreed when they moved in
        for cents, code in ((-410400, 'VERSICHERUNG'), (-208800, 'HEIZUNG')):       # 114 and 58 a month for each flat
            self.cash(f'{YEAR}-12-30', cents, code, 'Kornhaus', text='Jahreskosten', PeriodFrom=f'{YEAR}-01-01', PeriodTo=f'{YEAR}-12-31')
        self.settle('Kornhaus', f'{YEAR}-01-01', f'{YEAR}-12-31')
        address, theirs = f"/settlements?id={self.ids['settlement']['Kornhaus']}", self.ids['lease']
        form = self.open(address).form('/settlements/update')
        self.expect([int(box.value) for box in form.named('lease')] == [theirs['korn1'], theirs['korn2']],
                    'Wer ausgezogen ist, braucht keine neue Vorauszahlung.')
        shown = [form.value(name) for name in (f"operating{theirs['korn1']}", f"heating{theirs['korn1']}", f"operating{theirs['korn2']}")]
        self.expect(shown == ['114,00', '58,00', '172,00'], f'Vorgeschlagen wird {shown}.')
        done = self.new_advances('Kornhaus')
        self.expect('2 Anschreiben nennen eine neue Vorauszahlung ab ' in done.flash[0], f'Nach dem Übernehmen: {done.flash[0]}')
        self.expect(len(self.rents('korn1')) == 2, 'Ein Entwurf darf am Mietvertrag nichts ändern.')
        self.expect(self.finish('Kornhaus') == 3, 'Es müssten drei Anschreiben sein.')
        rents = self.rents('korn1')
        self.expect([row[1:5] for row in rents[1:]] == [['480,00 €', '114,00 €', '58,00 €', '652,00 €'], ['510,00 €', '114,00 €', '58,00 €', '682,00 €']],
                    f'Auch die nächste Staffel müsste die neue Vorauszahlung haben: {rents}')
        # one bill was typed in wrong: 78 a month for the heating
        page = self.press(self.open(address), 'Wieder öffnen')
        self.expect('Die 2 neuen Vorauszahlungen sind aus den Mietverträgen wieder entfernt.' in page.flash[0] and len(self.rents('korn1')) == 2,
                    f'Nach dem Wiederöffnen: {page.flash[0]}')
        form = page.form('/settlements/update')
        heating = next(field.name for field in form.fields if field.name.startswith('Label') and field.value == 'Heizung').replace('Label', '')
        page = self.send(form, {f'AmountCents{heating}': '2808'})
        self.expect(page.form('/settlements/update').value(f"heating{theirs['korn1']}") == '78,00', 'Der Vorschlag folgt den Kosten nicht.')
        self.finish('Kornhaus')
        self.expect([row[3] for row in self.rents('korn1')] == ['60,00 €', '78,00 €', '78,00 €'], f"Am Ende steht im Mietvertrag: {self.rents('korn1')}")

    @case('Angebot, Rechnung und Abnahme zu einer Zahlung')
    def three_papers_for_one_payment(self) -> None:
        self.company('zimmerei', 'Zimmerei Balken & Sohn', Iban=iban(351))
        self.bank(movement(f'{YEAR}-05-20', -119000, 'Zimmerei Balken & Sohn', iban(351), 'Neues Tor Muehle RE 2025-88'))
        head = ['Zimmerei Balken & Sohn', f'Datum: 02.05.{YEAR}', 'Bauvorhaben: Tor an der Alten Mühle, Am Mühlrad 1']
        for key, name, lines in (('tor:angebot', 'Angebot', ['Wir bieten an: Tor aus Lärche, 1.190,00 EUR']),
                                 ('tor:rechnung', 'Rechnung', ['Rechnungsnummer: 2025-88', 'Gesamtbetrag 1.190,00 EUR']),
                                 ('tor:abnahme', 'Abnahmeprotokoll', ['Das Tor schließt. Keine Mängel.'])):
            self.upload(key, f'{name} Mühlentor.pdf', sheet(name, *head, *lines))
        done = self.put_papers('Neues Tor Muehle', 'Angebot', 'Rechnung Zimmerei', 'Abnahmeprotokoll')
        self.expect(done.flash[0] == '3 Dokumente verknüpft.', f'Drei Dokumente auf einmal: {done.flash[0]}')
        row = self.rows(self.search(self.open('/transactions?status=&year=all'), 'Neues Tor Muehle'))
        self.expect(len(row) == 1 and row[0][-1] == '📎 3', f'In der Liste der Buchungen steht {row}')
        page = self.movement('Neues Tor Muehle')
        shown = page.text.split('id="documents"')[1].split('</table>')[0]
        self.expect(all(f"/documents?id={self.ids['document'][key]}\"" in shown for key in ('tor:angebot', 'tor:rechnung', 'tor:abnahme')),
                    'Nicht alle drei Dokumente stehen an der Kontobewegung.')
        # one of them belongs elsewhere after all
        self.press(page, '✖', {'id': self.ids['document']['tor:abnahme'], 'link_type': 'Transaction'}, expect=None)
        row = self.rows(self.search(self.open('/transactions?status=&year=all'), 'Neues Tor Muehle'))
        self.expect(row[0][-1] == '📎 2', f'Nach dem Lösen steht in der Liste {row}')

    @case('Ein Kassenbon bar bezahlt, ein alter nur abgelegt')
    def till_receipts(self) -> None:
        def bon(day: str, goods: str, amount: str) -> bytes:
            return sheet('Baumarkt Beispielstadt', 'Kassenbon', f'{goods} {amount}', f'SUMME EUR {amount}', f'Bar EUR {amount}', day)
        self.upload('bon', 'IMG_0815.pdf', bon(f'12.05.{YEAR} 10:12', 'Scharniere', '42,50'))
        self.expect('Quittung / Kassenbon' in self.paper_row('bon') and '42,50 €' in self.paper_row('bon'),
                    f"Der Kassenbon steht so in der Liste: {self.paper_row('bon')}")
        refused = self.press(self.paper('bon'), 'Bar bezahlt: buchen', expect='error')
        self.expect('fehlt die Kostenart' in refused.flash[0], f'Ohne Kostenart: {refused.flash[0]}')
        self.save_paper('bon', CostTypeID=self.cost_type('INSTANDHALTUNG'), PropertyID=self.ids['property']['Mühle'])
        self.press(self.paper('bon'), 'Bar bezahlt: buchen')
        journal = [row for row in self.rows(self.open(f'/transactions/journal?year={YEAR}&property=&cost_type=')) if row[5] == '-42,50 €']
        self.expect(len(journal) == 1 and journal[0][2] == 'Instandhaltung / Reparatur' and '📎' in journal[0][-1],
                    f'Im Journal steht {journal}')
        self.upload('bon:alt', 'IMG_0021.pdf', bon('03.03.2016 09:41', 'Rasensamen', '17,80'))
        self.save_paper('bon:alt', button='Nur ablegen')
        waiting = [row[3] for row in self.rows(self.open('/documents?status=unbooked&year=all&type=&property=&search='))]
        self.expect(not [name for name in waiting if 'Baumarkt' in name or 'IMG' in name],
                    f'Auf eine Kontobewegung warten noch: {waiting}')
        self.open('/documents?status=')

    @case('Falsch gebucht, aufgehoben, ignoriert, doch gebraucht')
    def wrong_and_right_again(self) -> None:
        self.bank(movement(f'{YEAR}-08-05', -23800, 'Dachdeckerei Hoch', iban(301), 'Ziegel Muehle nach Sturm'))
        page = self.movement('nach Sturm')
        self.book_lines(page, [{'amount': -23800, 'cost_type': 'GARTENPFLEGE', 'property': 'Mühle'}], learn=False)
        self.press(self.movement('nach Sturm'), 'Buchung aufheben')
        self.press(self.movement('nach Sturm'), 'Ignorieren')
        row = self.rows(self.search(self.open('/transactions?status=ignored&year=all'), 'nach Sturm'))
        self.expect(len(row) == 1 and row[0][4] == 'ignoriert', f'Unter „ignoriert“ steht {row}')
        self.press(self.movement('nach Sturm'), 'Buchung aufheben')
        self.book_lines(self.movement('nach Sturm'), [{'amount': -23800, 'cost_type': 'INSTANDHALTUNG', 'property': 'Mühle'}])
        row = self.rows(self.search(self.open('/transactions?status=booked&year=all'), 'nach Sturm'))
        self.expect(len(row) == 1 and row[0][4] == 'Instandhaltung / Reparatur', f'Am Ende gebucht: {row}')

    @case('Hausgeld, das niemand so nennt: ein Jahr falsch gebucht und auf einmal berichtigt')
    def house_money_without_its_name(self) -> None:
        self.whole('Pappel8', 'WEG (Gemeinschaft)', Name='WEG Pappelweg 8', Street='Pappelweg 8', **PLACE, LandArea='800', LivingArea='500',
                   ShareTotal='1000')
        self.unit('Pappel8-WE4', 'Pappel8', Name='Wohnung 4', LivingArea='62', Share='95')
        cents = -24500

        def paid(*months) -> list:
            return [movement(f'{YEAR}-{month:02d}-02', cents, 'Hausverwaltung Erlengrund', iban(323), f'Pappelweg 8 Whg 4 Nr. {month:02d}')
                    for month in months]
        self.bank(*paid(*range(1, 9)))
        _, (title, safe, lines, _) = self.best('Whg 4 Nr. 01')
        right = [self.ref('HAUSGELD', 'Pappel8-WE4', '', cents)]
        self.expect(lines == right and not safe, f'Angeboten wird {title}, {lines}')
        # somebody takes the name of the payee for what it is about
        waiting = self.search(self.open('/transactions?status=open&year=all'), 'Erlengrund')
        done = self.together(waiting, 'Auswahl buchen', 'VERWALTUNG', 'Pappel8')
        self.expect(done.flash[0] == '8 Kontobewegungen gebucht auf „Verwaltungskosten“, Objekt Pappel8.', f'Gebucht: {done.flash[0]}')
        self.bank(*paid(9))
        page, (title, safe, _, _) = self.best('Whg 4 Nr. 09')
        self.expect(title.endswith('Verwaltungskosten') and not safe, f'{title}: Was an eine WEG geht, sind nie sicher Verwaltungskosten.')
        self.expect('Dieselbe Gegenseite 8 × Verwaltungskosten' in page.plain(), 'Die Zahlung sagt nicht, wie die anderen gebucht sind.')
        done = self.together(self.open(page.link('alle zeigen')), 'Auswahl ändern', 'HAUSGELD', expect='warn')
        self.expect(done.flash[0].startswith('8 Buchungen geändert auf „Hausgeld (WEG)“ (vorher 8 × Verwaltungskosten). Objekt ergänzt: '
                                             '8 × Pappel8-WE4.\nNicht dabei: 1 × noch offen.'), f'Geändert: {done.flash[0]}')
        done = self.send(done.form('/transactions/selection'), button='Auswahl buchen')            # it is still ticked, and the kind chosen
        self.expect(done.flash[0] == '1 Kontobewegung gebucht auf „Hausgeld (WEG)“ (1 × Pappel8-WE4).', f'Der letzte: {done.flash[0]}')
        self.bank(*paid(10))
        _, (title, safe, lines, form) = self.best('Whg 4 Nr. 10')
        self.expect(safe and lines == right, f'Im Oktober wird {title} angeboten, {lines}')
        self.book(form)

    @case('Einkäufe vom Mietkonto: alle auf einmal privat, einer war doch für das Haus')
    def shopping_from_the_rent_account(self) -> None:
        self.bank(*(movement(f'{YEAR}-10-{day:02d}', -1000 - 7 * day, shop, account, f'Kartenzahlung Kasse {day}')
                    for day in range(1, 13) for shop, account in [(('Feinkost Olive', iban(312)), ('Buchhandlung Eselsohr', iban(313)))[day % 2]]))
        page = self.search(self.open('/transactions?status=open&year=all'), 'Kartenzahlung Kasse')
        done = self.together(page, 'Auswahl buchen', 'PRIVAT')
        self.expect(done.flash[0].startswith('12 Kontobewegungen gebucht auf „Privat (Entnahme / Einlage)“'), f'Gebucht: {done.flash[0]}')
        page = self.search(self.open('/transactions?status=&year=all'), 'Kartenzahlung Kasse')
        self.together(page, 'Buchungen aufheben', '', '', 'Kasse 7')
        page = self.search(self.open('/transactions?status=&year=all'), 'Kartenzahlung Kasse')
        done = self.together(page, 'Auswahl buchen', 'SONSTIGE_AUSGABE', 'Mühle', expect='warn')               # "all" once more, by mistake
        self.expect('Nicht dabei: 11 × schon gebucht' in done.flash[0], f'Was schon gebucht war, muss bleiben: {done.flash[0]}')
        kinds = [row[4] for row in self.rows(done)]
        self.expect(kinds.count('Privat (Entnahme / Einlage)') == 11 and kinds.count('Sonstige Ausgabe') == 1, f'Am Ende steht da: {kinds}')

    @case('Kontoauszüge überschneiden sich, ein Import wird zurückgenommen')
    def overlapping_statements(self) -> None:
        rows = [movement(f'{YEAR}-09-{day:02d}', -1000 - day, 'Bäckerei Krume', iban(311), f'Brötchen Nr. {day}')
                for day in (1, 2, 3, 4)]
        self.bank(*rows[:3])
        data = papers.camt_statement(rows[1:], OWN_IBAN, 0, 'VOGX')
        done = self.import_statements([('Auszug ueberschneidend.xml', data)])
        self.expect(done.flash[0] == '1 Umsätze importiert, 2 waren schon vorhanden.', f'Zweiter Auszug: {done.flash[0]}')
        page = self.search(self.open('/transactions?status=&year=all'), 'Brötchen')
        self.expect(len(self.rows(page)) == 4, 'Es müssten vier Bewegungen sein.')
        history = self.open('/transactions/import')
        newest = max(int(fields['id']) for _, url, fields in history.posters if url == '/transactions/import/delete')
        self.press(history, '✖', {'id': newest})
        page = self.search(self.open('/transactions?status=&year=all'), 'Brötchen')
        self.expect([row[2] for row in self.rows(page)] == [f'Brötchen Nr. {n}' for n in (3, 2, 1)],
                    f'Nach der Rücknahme: {[row[2] for row in self.rows(page)]}')

    # ── papers, meters, people ──────────────────────────────────────────────

    @case('Foto, Textdokument, doppelte und unbrauchbare Dateien auf einmal')
    def a_heap_of_files(self) -> None:
        text = io.BytesIO()
        with zipfile.ZipFile(text, 'w') as archive:
            archive.writestr('word/document.xml', '<w:document/>')
        photo = picture('Quittung Baumarkt 23,80 EUR')
        files = [('Quittung Baumarkt.png', photo, 'image/png'), ('Hausordnung Mühle.docx', text.getvalue(), 'application/octet-stream'),
                 ('Kopie von Quittung.png', photo, 'image/png'), ('Virus.exe', b'MZ nothing', 'application/octet-stream'),
                 ('Kaputt.pdf', b'this is no pdf', 'application/pdf')]
        page = self.drop(self.open(f"/properties?id={self.ids['property']['Mühle']}"), '/documents/upload', files)
        told = page.flash[0]
        self.expect(told.startswith('2 Dokumente') and '1 war schon vorhanden' in told and 'Virus.exe' in told
                    and 'Kaputt.pdf' in told, f'Meldung nach dem Ablegen: {told}')
        # by the names of the files: what the photo is called in the end depends on whether Tesseract could read it
        for words in ('Quittung Baumarkt', 'Hausordnung'):
            listing = self.open(f"/documents?year=all&property={self.ids['property']['Mühle']}&status=&type=")
            self.expect(len(self.rows(self.search(listing, words))) == 1, f'„{words}“ ist unter den Dokumenten des Objekts nicht zu finden.')

    @case('Ein Mietvertrag, aus dem nichts zu lesen ist, wird am Dokument ergänzt')
    def contract_completed_among_the_papers(self) -> None:
        self.whole('Torhaus', Name='Torhaus', Street='Am Mühlrad 15', **PLACE, LandArea='300', LivingArea='60')
        gesa = self.person('gesa', 'Gesa', 'Torwächter', IsTenant='1')
        house = self.ids['property']['Torhaus']
        self.upload_contract('torhaus', 'Scan vom Hausmeister.pdf', sheet(
            'Mietvertrag', 'Vordruck, von Hand ausgefüllt. Alle Angaben stehen auf den folgenden Seiten.'), f'/properties?id={house}')
        # the user leaves the form that opens and looks for his paper among the others
        self.expect('Vertrag fehlt' in self.paper_row('torhaus'), f"In der Liste der Dokumente steht {self.paper_row('torhaus')}.")
        form = self.open(f"/documents?id={self.ids['document']['torhaus']}&year=all").form('/documents/save')
        page = self.send(form, {'ContactID': gesa, 'PeriodFrom': f'{YEAR}-04-01', 'PeriodTo': f'{YEAR + 2}-03-31'},
                         button='Speichern und weiter zum Mietvertrag', expect='info')
        form = page.form('/leases/save')
        filled = [str(form.value(name)) for name in ('PropertyID', 'Tenant1', 'StartDate', 'EndDate')]
        self.expect(filled == [str(house), str(gesa), f'{YEAR}-04-01', f'{YEAR + 2}-03-31'],
                    f'Was am Dokument ergänzt wurde, steht nicht im Formular des Mietvertrags: {filled}')
        saved = self.send(form, {'ColdRentCents': self.eur(48000), 'OperatingAdvanceCents': self.eur(9000)},
                          button='Mietvertrag speichern')
        self.ids['lease']['torhaus'] = self.id_in(saved)
        self.expect('bestätigt' in self.paper_row('torhaus'), f"Nach dem Speichern steht am Dokument {self.paper_row('torhaus')}.")
        self.expect('Torwächter, Gesa' in self.open(f'/properties?id={house}').plain(), 'Am Torhaus steht der Mietvertrag nicht.')

    @case('Ein Betrag im Mietvertrag ist nicht zu lesen und wird neben dem Dokument ergänzt')
    def amount_lost_in_the_scan(self) -> None:
        unit = self.unit('Mühle-Remise', 'Mühle', Name='Wohnung in der Remise', LivingArea='52')
        page = self.upload_contract('remise', 'Mietvertrag Rabenau.pdf', sheet(
            'Mietvertrag', f'Vermieter: {OWNERS}', 'Mieterin: Tilda Rabenau, Neuer Weg 6, 54321 Beispielstadt', f'Mietbeginn: 01.06.{YEAR}',
            '1) Grundmiete: 455 EUR', '2) Betriebskosten: 85 EUR', '3) Nutzung des Gartens: Z4 FUR', 'Gesamtmiete: 564 EUR', 'Kaution: 910 EUR'),
            f'/properties?id={unit}')
        self.expect('Es fehlen 24,00 €.' in page.plain(), 'Beim Anlegen steht nicht, dass ein Teil der Miete fehlt.')
        self.ids['lease']['remise'] = self.id_in(self.send(page.form('/leases/save'), button='Mietvertrag speichern'))     # in a hurry
        self.expect('910,00 €' not in self.paper_row('remise'), f"In der Liste steht die Kaution als Betrag: {self.paper_row('remise')}")
        self.expect('Es fehlen 24,00 €.' in self.paper('remise').plain(), 'Am Dokument steht nicht, dass ein Teil der Miete fehlt.')
        done = self.save_beside('remise', OtherCents='24')
        self.expect('Die Beträge ergeben die Gesamtmiete des Vertrags: 564,00 €' in done.plain(), 'Die Miete stimmt noch immer nicht mit dem Vertrag.')
        due = self.tenant_account('remise', YEAR).get(f'Juni {YEAR}', (0,))[0]
        self.expect(due == 56400, f'Fällig sind im Mieterkonto {due} Cent.')
        # a year later: the new rent is typed in wrong and corrected, not deleted
        self.rent_from('remise', f'{YEAR + 1}-06-01', 74500, 8500, other=2400)
        page = self.change_rent('remise', f'{YEAR + 1}-06-01', ColdRentCents='475')
        self.expect('584,00 €' in page.plain() and '854,00 €' not in page.plain(), 'Die berichtigte Miethöhe steht nicht beim Mietvertrag.')

    @case('Zwei Mieter, die nur im hochgeladenen Vertrag stehen')
    def tenants_named_by_the_contract(self) -> None:
        unit = self.unit('Mühle-Süd', 'Mühle', Name='Wohnung Süd', LivingArea='55')
        page = self.upload_contract('sued', f'{YEAR}0220 Mietvertrag Moosbach.pdf', sheet(
            'Wohnraummietvertrag', 'zwischen', f"{OWNERS}, {', '.join(OWNER_ADDRESS)}", '- Vermieter -', 'und',
            'Frau Runa Moosbach und Herrn Silas Farnkraut, Neuer Weg 2, 54321 Beispielstadt', '- Mieter -',
            '§ 1 Vermietet wird die Wohnung Süd im Haus Am Mühlrad 1 in 54321 Beispielstadt.',
            f'§ 2 Das Mietverhältnis beginnt am 01.04.{YEAR} und läuft auf unbestimmte Zeit.',
            '§ 3 Grundmiete 510,00 EUR, Betriebskostenvorauszahlung 110,00 EUR, Gesamtmiete 620,00 EUR monatlich.',
            f'Beispielstadt, den 20.02.{YEAR}'))
        form = page.form('/leases/save')
        people = [form.value(f'Tenant{place}{name}') for place in (1, 2) for name in ('', 'Salutation', 'FirstName', 'LastName')]
        self.expect(people == ['new', 'Frau', 'Runa', 'Moosbach', 'new', 'Herr', 'Silas', 'Farnkraut'],
                    f'Die Mieter aus dem Vertrag stehen nicht im Formular: {people}')
        self.expect(str(form.value('PropertyID')) == str(unit) and form.value('ColdRentCents') == '510,00',
                    'Einheit und Miete aus dem Vertrag stehen nicht im Formular.')
        saved = self.send(form, button='Mietvertrag speichern')
        self.ids['lease']['sued'] = self.id_in(saved)
        self.expect('Moosbach, Runa' in saved.flash[0] and 'Farnkraut, Silas' in saved.flash[0], f'Gemeldet wird: {saved.flash[0]}')
        for name in ('Moosbach', 'Farnkraut'):
            listing = self.search(self.click(self.open('/contacts?role='), 'Mieter'), name)
            self.expect(len(self.rows(listing)) == 1, f'{name} steht nicht unter den Mietern.')
        self.open('/contacts?role=')

    @case('Ein Vertrag kommt zum Mietverhältnis nach, ein alter bleibt nur Papier')
    def contracts_found_in_the_attic(self) -> None:
        unit = self.unit('Mühle-Speicher', 'Mühle', Name='Speicherwohnung', LivingArea='48')
        self.person('ole', 'Ole', 'Hufschmied', 'Herr', IsTenant='1')
        self.lease('speicher', 'Mühle-Speicher', ['ole'], '2019-07-01', rent=39000, advance=8000)
        page = self.upload_contract('ole', 'Mietvertrag Hufschmied.pdf', sheet(
            'Mietvertrag', f'Vermieter: {OWNERS}', 'Mieter: Ole Hufschmied', 'Mietbeginn: 01.07.2019', 'Kaltmiete 390,00 EUR'),
            f'/properties?id={unit}')
        done = self.press(page, 'Zu diesem Vertrag legen')
        self.expect(self.id_in(done) == self.ids['lease']['speicher'] and 'Mietvertrag Hufschmied' in done.plain(),
                    'Der nachgereichte Vertrag liegt nicht am Mietverhältnis.')
        # the rents belong to the paper by way of the lease: nobody puts them there one by one
        self.bank(movement(f'{YEAR}-05-02', 47000, 'Ole Hufschmied', iban(361), 'Miete Speicher 05/2025'))
        self.accept(self.movement('Miete Speicher'), 'Miete 05/2025')
        self.expect('Über den Mietvertrag gehören schon dazu: 1 Buchung, zusammen 470,00 €' in self.paper('ole').plain(),
                    'Am hochgeladenen Mietvertrag stehen seine Mieten nicht.')
        page = self.upload_contract('frida', 'Mietvertrag Altmann.pdf', sheet(
            'Mietvertrag', f'Vermieter: {OWNERS}', 'Mieter: Frida Altmann', 'Mietbeginn: 01.03.1998', 'Mietende: 30.06.2019'),
            f'/properties?id={unit}')
        waiting = 'Mietvertrag hochgeladen, aber noch nicht angelegt'
        self.expect(waiting in self.open('/leases').plain(), 'Unter „Mietverträge“ fehlt der Hinweis auf den wartenden Vertrag.')
        self.press(page, 'Nur ablegen')
        self.expect('nur abgelegt' in self.paper_row('frida'), f"In der Liste der Dokumente steht {self.paper_row('frida')}.")
        self.expect(waiting not in self.open('/leases').plain(), 'Der abgelegte Vertrag wird noch immer angemahnt.')

    @case('Zählertausch mitten im Jahr, danach zieht der Mieter aus')
    def meter_exchange(self) -> None:
        self.whole('Kutsche', Name='Kutscherhaus', Street='Am Mühlrad 7', **PLACE, LandArea='600', LivingArea='150')
        for key, area in (('Kutsche-A', '75'), ('Kutsche-B', '75')):
            self.unit(key, 'Kutsche', Name=f'Wohnung {key[-1]}', LivingArea=area)
        self.person('kurt', 'Kurt', 'Ziegler', 'Herr', IsTenant='1', Iban=iban(321))
        self.person('nele', 'Nele', 'Brandstätter', IsTenant='1', Iban=iban(322))
        self.lease('ka', 'Kutsche-A', ['kurt'], '2020-01-01', rent=50000, advance=10000)
        self.lease('kb', 'Kutsche-B', ['nele'], '2020-01-01', rent=50000, advance=10000)
        self.meter('alt', 'Kutsche-A', 'Kaltwasser', 'ALT-1', [(f'{YEAR - 1}-12-31', 800), (f'{YEAR}-06-17', 830)])
        self.meter('neu', 'Kutsche-A', 'Kaltwasser', 'NEU-1', [(f'{YEAR}-06-17', 2), (f'{YEAR}-12-31', 32)])
        self.meter('b', 'Kutsche-B', 'Kaltwasser', 'B-1', [(f'{YEAR - 1}-12-31', 100), (f'{YEAR}-12-31', 140)])
        page = self.click(self.open(f"/properties?id={self.ids['property']['Kutsche']}"), 'Umlageschlüssel')
        self.send(page.form('/masterdata/keys/save'), {f"key{self.cost_type('WASSER')}": 'consumption:water'}, button='Speichern')
        self.cash(f'{YEAR}-12-30', -50000, 'WASSER', 'Kutsche', text='Wasser 2025', PeriodFrom=f'{YEAR}-01-01',
                  PeriodTo=f'{YEAR}-12-31')
        self.settle('Kutsche', f'{YEAR}-01-01', f'{YEAR}-12-31')
        page = self.open(f"/settlements?id={self.ids['settlement']['Kutsche']}")
        plain = page.plain()
        self.expect('fehlen Zählerstände' not in plain, 'Der Zählertausch wird nicht verstanden: „fehlen Zählerstände“.')
        # 30 + 30 cubic metres on two meters against 40: 300 of 500 euros
        self.expect(re.search(r'Kutsche-A Ziegler, Kurt \S+ – \S+ 365 300,00 €', plain), 'Kutsche-A müsste 300 € tragen.')
        # he is gone before the letters are written, and has not said where to
        self.change_lease('ka', EndDate=f'{YEAR + 1}-02-28')
        missing = 'Die neue Anschrift fehlt noch. Im Anschreiben steht die von Kutsche-A, Mietende 28.02.'
        page = self.open(f"/settlements?id={self.ids['settlement']['Kutsche']}")
        self.expect(missing in page.plain(), 'Das Anschreiben ginge an die alte Wohnung, und die Abrechnung sagt es nicht.')
        self.send(self.click(page, 'Ziegler, Kurt').form('/contacts/save'),
                  {'Street': 'Talweg 3', 'PostalCode': '54322', 'City': 'Neudorf'}, button='Speichern')
        page = self.open(f"/settlements?id={self.ids['settlement']['Kutsche']}")
        self.expect(missing not in page.plain(), 'Die neue Anschrift steht am Kontakt, und die Abrechnung vermisst sie weiter.')
        self.expect(self.finish('Kutsche') == 2, 'Es müssten zwei Anschreiben sein.')

    @case('Ein vermietetes Haus wird aufgeteilt, der Mietvertrag bekommt seine Wohnung')
    def divided_later(self) -> None:
        """The barn was entered as one object and let. Then it gets two flats, and its lease belongs to neither of them."""
        self.whole('Scheune', Name='Ausgebaute Scheune', Street='Am Mühlrad 19', **PLACE, LandArea='450', LivingArea='140')
        self.person('fiete', 'Fiete', 'Tenne', 'Herr', IsTenant='1')
        self.lease('scheune', 'Scheune', ['fiete'], f'{YEAR - 1}-03-01', rent=48000, advance=9000)
        rent = self.cash(f'{YEAR}-04-02', 57000, 'MIETE', 'Scheune', 'scheune', 'Miete April bar')
        self.cash(f'{YEAR}-05-15', -42000, 'GRUNDSTEUER', 'Scheune', text='Grundsteuer 2025', PeriodFrom=f'{YEAR}-01-01',
                  PeriodTo=f'{YEAR}-12-31')
        for name in ('Scheune-EG', 'Scheune-OG'):
            self.unit(name, 'Scheune', Name=f'Wohnung {name[-2:]}', LivingArea='70')
        number = self.settle('Scheune', f'{YEAR}-01-01', f'{YEAR}-12-31')
        page = self.open(f'/settlements?id={number}')
        self.expect('Tenne, Fiete : Der Mietvertrag hängt am ganzen Objekt' in page.plain(),
                    'Der Mieter fehlt in der Abrechnung, und sie sagt es nicht.')
        form = self.click(page, 'Einheit zuordnen').form('/leases/unit')
        page = self.send(form, {'unit': self.ids['property']['Scheune-EG']}, button='Einheit zuordnen')
        self.expect('Mietvertrag ohne Einheit' not in page.plain(), 'Der Mietvertrag hat eine Einheit, und das Objekt vermisst sie weiter.')
        plain = self.open(f'/settlements?id={number}').plain()
        self.expect(re.search(r'Scheune-EG Tenne, Fiete \S+ – \S+ 365 210,00 € 90,00 €', plain) and 'hängt am ganzen Objekt' not in plain,
                    'Die Abrechnung müsste dem Mieter die Hälfte der Grundsteuer und seine Vorauszahlung zurechnen.')
        booked = self.open(f'/transactions/journal?id={rent}').form('/transactions/journal/save').value('PropertyID')
        self.expect(str(booked) == str(self.ids['property']['Scheune-EG']), 'Die gebuchte Miete ist nicht mitgegangen.')

    @case('Ein Haus für drei Zwecke: selbst bewohnt, eigene Firma mit Keller, zwei Wohnungen vermietet')
    def lived_in_worked_in_and_let(self) -> None:
        """Adele lives on the ground floor and has her own firm in the office and the cellar; there is no lease with herself.
        What the roof cost is split by the space each of them has, the cellar is the firm's alone."""
        self.whole('Werkhof', Name='Werkhof', Street='Am Mühlrad 21', **PLACE, LandArea='800', LivingArea='320', UsableArea='40')
        for name, kind, area, more in (('EG', 'Wohnung', '100', ''), ('Büro', 'Gewerbe', '80', '40'), ('OG1', 'Wohnung', '70', ''),
                                       ('OG2', 'Wohnung', '70', '')):
            self.unit(f'Werkhof-{name}', 'Werkhof', kind, Name=name, LivingArea=area, UsableArea=more)
        self.person('mika', 'Mika', 'Hollerbusch', 'Herr', IsTenant='1')
        self.person('lou', 'Lou', 'Sandner', IsTenant='1')
        self.lease('wohnt', 'Werkhof-EG', ['adele'], '2020-01-01', persons=2, IsOwnUse=True, OwnUseKind='private')
        self.lease('firma', 'Werkhof-Büro', ['adele'], '2020-01-01', IsOwnUse=True, OwnUseKind='business')
        self.lease('mika', 'Werkhof-OG1', ['mika'], '2021-01-01', rent=60000, advance=10000)
        self.lease('lou', 'Werkhof-OG2', ['lou'], '2021-01-01', rent=60000, advance=10000)
        self.cash(f'{YEAR}-05-20', -1190000, 'INSTANDHALTUNG', 'Werkhof', text='Dach neu gedeckt', VatCents='19 %')
        self.cash(f'{YEAR}-09-04', -595000, 'INSTANDHALTUNG', 'Werkhof-Büro', text='Kellerräume saniert', VatCents='19 %')
        self.cash(f'{YEAR}-06-02', 70000, 'MIETE', 'Werkhof-OG1', 'mika', 'Miete Juni bar')
        page = self.open(f"/transactions/year?property={self.ids['property']['Werkhof']}&year={YEAR}")
        plain = page.plain()
        self.expect('Wohn- und Nutzfläche , teils direkt -17.850,00 € -4.627,78 € -3.305,55 € -9.916,67 € 1.583,33 €' in plain,
                    'Dach und Keller müssten sich auf vermietet, privat und Firma verteilen, mit der MwSt der Firma.')
        self.expect('Miete direkt 700,00 € 700,00 €' in plain, 'Die Miete müsste ganz bei „vermietet“ stehen.')
        self.expect('Eigene Firma (Vogelsang, Adele)' in plain and 'Eigennutzung (Vogelsang, Adele)' in plain,
                    'Wohnung und Büro der Eigentümerin sind nicht zu unterscheiden.')
        self.open('/transactions/year?property=')           # the filter would stay on

    @case('Der Mieter kauft das Haus')
    def tenant_becomes_owner(self) -> None:
        self.whole('Schmiede', Name='Alte Schmiede', Street='Am Mühlrad 9', **PLACE, LandArea='400', LivingArea='110')
        self.person('wanda', 'Wanda', 'Käufer', IsTenant='1', Iban=iban(331))
        self.owner('Schmiede', 'adele', '1/1', '2019-11-01', f'{YEAR}-09-30')
        self.lease('schmiede', 'Schmiede', ['wanda'], '2021-01-01', rent=90000)
        self.change_lease('schmiede', EndDate=f'{YEAR}-09-30')
        offered = self.open(f"/properties?id={self.ids['property']['Schmiede']}").form('/properties/ownership/add').named('contact')
        self.expect('Käufer, Wanda' not in [label for _, label, _ in offered[0].options],
                    'Wer nicht als Eigentümer markiert ist, darf nicht zur Auswahl stehen.')
        self.change_contact('wanda', IsOwner=True)
        self.owner('Schmiede', 'wanda', '1/1', f'{YEAR}-10-01')
        page = self.open(f"/contacts?id={self.ids['contact']['wanda']}")
        text = page.plain()
        self.expect('Mieter Schmiede' in text and 'Eigentümer Schmiede 1/1' in text, 'Die Käuferin steht nicht als Mieterin und Eigentümerin da.')
        self.expect(page.form('/contacts/save').value('Street') == 'Am Mühlrad 9', 'Die Käuferin wohnt weiter dort, der Kontakt weiß es nicht.')
        listing = self.search(self.click(self.open('/contacts?role='), 'Eigentümer'), 'Käufer')
        self.expect(len(self.rows(listing)) == 1, 'Unter „Eigentümer“ fehlt die Käuferin.')
        self.click(listing, 'alle')

    @case('Anführungszeichen, spitze Klammern, Akzente – und alles wieder finden')
    def strange_names(self) -> None:
        self.company('loewe', 'Müller & Söhne „Zum Löwen“ <GmbH>', City="Sankt O'Hara", Notes='100 % Bio_Laden')
        self.person('zoe', 'Zoë', "D'Árcy-Łukasz", Email='zoe@example.org')
        self.unit('Mühle-Süd/1', 'Mühle', 'Gewerbe', Name='Laden „Süd“ <b>neu</b>', UsableArea='42,5')
        page = self.open(f"/properties?id={self.ids['property']['Mühle-Süd/1']}")
        self.expect('<b>neu</b>' not in page.text and 'Laden „Süd“ <b>neu</b>' in page.plain().replace('&lt;', '<'),
                    'Der Name muss als Text erscheinen, nicht als Auszeichnung.')
        for words in ('mueller', 'MÜLLER', 'zum löwen', "o'hara", '<gmbh>', 'soehne'):
            found = self.rows(self.search(self.open('/contacts?role='), words))
            self.expect(any('Zum Löwen' in row[0] for row in found), f'Die Suche nach „{words}“ findet die Firma nicht.')
        for words in ('zoe', "d'arcy", 'lukasz', 'Łukasz'):
            found = self.rows(self.search(self.open('/contacts?role='), words))
            self.expect(any('Zoë' in row[0] for row in found), f'Die Suche nach „{words}“ findet Zoë nicht.')
        found = self.rows(self.search(self.open('/contacts?role='), "Zoë D'Árcy"))
        self.expect(len(found) == 1, 'Vorname und Name in der üblichen Reihenfolge finden Zoë nicht.')
        found = self.rows(self.search(self.open('/contacts?role='), '%'))
        self.expect(len(found) < 5, 'Ein Prozentzeichen in der Suche findet alles.')

    # ── lists: views, filters, order ────────────────────────────────────────

    @case('Listen umschalten, filtern, sortieren und auf der Seite bleiben')
    def lists_in_every_order(self) -> None:
        self.whole('Zeile', Name='Häuserzeile', Street='Am Mühlrad 11', **PLACE, LandArea='900', LivingArea='210')
        for number, area in ((2, '50'), (10, '90'), (1, '70')):
            self.unit(f'Zeile-{number}', 'Zeile', Name=f'Haus {number}', LivingArea=area)

        def units(page) -> list:
            return [row[0] for row in self.rows(page) if row[0].startswith('Zeile-')]

        page = self.click(self.open('/properties'), 'nur Einheiten')
        self.expect(units(page) == ['Zeile-1', 'Zeile-2', 'Zeile-10'], f'Nach Kürzel: {units(page)}')
        page = self.sort(page, 'Kürzel')
        self.expect(units(page) == ['Zeile-10', 'Zeile-2', 'Zeile-1'], f'Nach Kürzel rückwärts: {units(page)}')
        page = self.sort(page, 'Wohnfl.')
        self.expect(units(page) == ['Zeile-10', 'Zeile-1', 'Zeile-2'], f'Größte Wohnung zuerst: {units(page)}')
        page = self.sort(page, 'Wohnfl.')
        self.expect(units(page) == ['Zeile-2', 'Zeile-1', 'Zeile-10'], f'Kleinste Wohnung zuerst: {units(page)}')
        page = self.click(page, 'umfangreich')
        wide = [row[1] for row in self.rows(page) if row[1].startswith('Zeile-')]          # a picture stands first here
        self.expect(wide == ['Zeile-2', 'Zeile-1', 'Zeile-10'], f'Die Sortierung geht beim Umschalten verloren: {wide}')
        self.open('/contacts')
        page = self.open('/properties')
        self.expect(self.sorted_by(page) == ('Wohnfl.', 'ascending'), 'Die Sortierung ist nach einem Seitenwechsel weg.')
        page = self.click(self.click(page, 'kompakt'), 'alle')
        names = [row[0] for row in self.rows(page)]
        at = names.index('Zeile')
        self.expect(names[at + 1:at + 4] == ['Zeile-2', 'Zeile-1', 'Zeile-10'], f'Einheiten stehen nicht unter ihrem Haus: {names}')
        self.sort(page, 'Kürzel')

    @case('Suchen, sortieren und die Liste von oben nach unten buchen')
    def book_down_the_list(self) -> None:
        self.whole('Reihe', Name='Reihenhäuser', Street='Am Mühlrad 13', **PLACE, LandArea='700', LivingArea='280')
        rows = []
        for number, (first, last, rent) in enumerate((('Anton', 'Aal', 50000), ('Berta', 'Barsch', 70000), ('Cora', 'Dorsch', 60000),
                                                      ('Emil', 'Forelle', 80000)), 1):
            key = first.lower()
            self.unit(f'Reihe-{number}', 'Reihe', Name=f'Reihenhaus {number}', LivingArea='70')
            self.person(key, first, last, 'Herr' if first in ('Anton', 'Emil') else 'Frau', IsTenant='1', Iban=iban(400 + number))
            self.lease(key, f'Reihe-{number}', [key], f'{YEAR}-01-01', rent=rent)
            rows.append(movement(f'{YEAR}-03-0{number}', rent, f'{first} {last}', iban(400 + number),
                                 'Reihenhausmiete 03/2025' if number < 4 else 'Haus vier 03/2025'))
        self.bank(*rows)
        page = self.search(self.open('/transactions?status=&year=all&account=&property='), 'Reihenhausmiete')
        page = self.sort(page, 'Betrag')
        self.expect([row[1] for row in self.rows(page)] == ['Berta Barsch', 'Cora Dorsch', 'Anton Aal'],
                    f'Größter Betrag zuerst: {[row[1] for row in self.rows(page)]}')
        shown = self.open(self.targets(page)[0])
        after = self.b.submit(self.cards(shown)[0][3])
        self.stats['forms'] += 1
        self.expect('Cora Dorsch' in after.plain().split('Kontobewegung Datum')[-1][:200] and len(self.rows(after)) == 3,
                    'Nach dem Buchen müsste die nächste Zeile derselben Liste kommen, mit Suche und Sortierung.')
        done = self.press(after, 'Sichere Vorschläge buchen')
        self.expect(done.flash[0].startswith('2 Bewegungen gebucht'), f'„Dieser Liste“ sind noch zwei offen, gemeldet: {done.flash[0]}')
        other = self.rows(self.search(self.open('/transactions?status=open&year=all'), 'Haus vier'))
        self.expect(len(other) == 1, 'Gebucht wurde auch, was die Liste gar nicht zeigte.')
        self.sort(self.open('/transactions?status='), 'Datum')

    # ── playing ─────────────────────────────────────────────────────────────

    def play(self, client_name: str, only=None, stop: bool = True) -> None:
        """Enter the basics and play the cases, all or those named. ``stop`` False goes on after a case that
        failed and collects the sentences in ``failed``."""
        self.choose_stock(client_name)
        self.basics()
        for name, title in CASES:
            if only and name not in only:
                continue
            try:
                getattr(self, name)()
            except (WalkError, FormError) as error:
                if stop:
                    raise WalkError(f'{title}: {error}') from None
                self.failed.append((name, str(error)))
            else:
                self.played.append(name)
                self.log(title)


def picture(text: str) -> bytes:
    """A small picture with a line of text, or the smallest picture there is without Pillow."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        import base64
        return base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M8AAAMBAQDJ/pLvAAAAAElFTkSuQmCC')
    image = Image.new('RGB', (480, 160), 'white')
    ImageDraw.Draw(image).text((20, 70), text, fill='black')
    out = io.BytesIO()
    image.save(out, 'PNG')
    return out.getvalue()


def sheet(title: str, *lines) -> bytes:
    """A page of text as PDF, the way a word processor writes one: it is read without Tesseract."""
    doc = pdfgen.Document(title=title, author=OWNERS, created=datetime.datetime(YEAR, 1, 2, 9, 0))
    doc.text(title, size=14, bold=True)
    doc.space(10)
    for line in lines:
        doc.text(line, size=10)
    return doc.render()


def report(run: Oddities) -> str:
    titles = dict(CASES)
    lines = [f"Sonderfälle: {len(run.played)} von {len(run.played) + len(run.failed)} gehen auf, "
             f"{run.stats['forms']} Formulare, {run.b.requests} Anfragen."]
    lines += [f'  - {titles[name]}: {sentence}' for name, sentence in run.failed]
    return '\n'.join(lines)


def run(user: str, password: str, client_name: str, log=None, only=None, stop: bool = True) -> Oddities:
    """Sign in, play the cases in the stock ``client_name`` and sign out. Returns the run."""
    browser = Browser()
    page = browser.sign_in(user, password)
    if page.status != 200 or not browser.cookie:
        raise WalkError('Die Anmeldung für die Sonderfälle hat nicht geklappt.')
    done = Oddities(browser, log)
    done.play(client_name, only, stop)
    browser.submit(browser.get('/settings/about').form('/logout'))
    return done


def main(arguments=None) -> int:
    parser = argparse.ArgumentParser(prog='python -m uimmo.demo.oddities', description='Sonderfälle über die Formulare durchspielen.')
    parser.add_argument('cases', nargs='*', help='nur diese Fälle (Namen siehe --list)')
    parser.add_argument('--data', help='Datenverzeichnis (Standard: ein neuer Ordner)')
    parser.add_argument('--list', action='store_true', help='die Fälle auflisten')
    options = parser.parse_args(arguments)
    if options.list:
        print('\n'.join(f'{name:28} {title}' for name, title in CASES))
        return 0
    unknown = [name for name in options.cases if name not in dict(CASES)]
    if unknown:
        parser.error(f"unbekannt: {', '.join(unknown)} (siehe --list)")
    from .. import config, system
    from . import DEMO_PASSWORD, DEMO_USER, ODDITIES_CLIENT
    config.set_data_root(options.data or tempfile.mkdtemp(prefix='uimmo-sonderfaelle-'))
    system.init()
    user = next((u['ID'] for u in system.list_users() if u['UserName'] == DEMO_USER), None) \
        or system.create_user(DEMO_USER, DEMO_PASSWORD, 'Demo', is_admin=system.user_count() == 0)
    if any(c['Name'] == ODDITIES_CLIENT for c in system.list_clients()):
        print(f'Den Bestand „{ODDITIES_CLIENT}“ gibt es in {config.data_root()} schon. Bitte einen anderen Ordner nehmen.')
        return 1
    system.set_grant(user, system.create_client(ODDITIES_CLIENT), 'write')
    done = run(DEMO_USER, DEMO_PASSWORD, ODDITIES_CLIENT, log=lambda text: print(f'  ✔ {text}'), only=options.cases or None,
               stop=False)
    print(report(done))
    print(f'Daten: {config.data_root()}')
    return 1 if done.failed else 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
