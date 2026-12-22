# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The second demo stock, entered through the forms and nothing else.

:mod:`uimmo.demo.flows` fills the first demo stock by calling the domain functions. This run
does what a person does: it signs in, changes to the stock and then fills in form after form
(:mod:`uimmo.demo.browser`) - contacts, the house with its shop and flats, three condominiums,
leases, keys, meters; it uploads the bank statement and the papers, confirms what was read,
books every movement and writes the statements for 2025.

Along the way it measures what the app offered: how many fields of a paper were read right,
how many movements a suggestion booked. And it stops at once when a form refuses something it
should take, or lacks a field: that is the point of going through the forms.

The world it enters is described in :mod:`uimmo.demo.walk_papers`.
"""
import html
import re

from .. import money
from . import walk_papers as world
from .browser import Browser, FormError

YEAR = world.YEAR
PERIOD = (f'{YEAR}-01-01', f'{YEAR}-12-31')
WEG_HOUSES = {      # what the owner knows about the houses of the condominiums and adds after the first flat
    'Birke12': dict(Name='WEG Birkenweg 12', LandArea='900', LivingArea='340'),
    'Kastanie3': dict(Name='WEG Kastanienallee 3', LandArea='2100', LivingArea='1180'),
    'Esche8': dict(Name='WEG Eschenring 8', LandArea='780', LivingArea='420'),
}
PAPER_TYPES = {'grundsteuer': 'notice', 'wasser': 'water', 'strom': 'energy', 'feger': 'invoice', 'putz': 'invoice',
               'garten': 'invoice', 'muell': 'notice'}


class WalkError(Exception):
    """A form did not do what the run needed."""


class Walk:
    def __init__(self, browser: Browser, log=None):
        self.b = browser
        self.log = log or (lambda text: None)
        self.ids = {'contact': {}, 'property': {}, 'lease': {}, 'document': {}, 'settlement': {}, 'meter': {}}
        self.cost_types = {}                # code -> ID
        self.stats = {'forms': 0, 'fields_right': 0, 'fields_empty': 0, 'fields_wrong': 0, 'papers': 0,
                      'booked_safe': 0, 'booked_offer': 0, 'booked_by_hand': 0, 'safe_wrong': 0, 'movements': 0,
                      'split_by_hand': 0, 'contracts': 0, 'contract_right': 0, 'contract_empty': 0, 'contract_wrong': 0,
                      'statement_lines': 0, 'letters': 0}
        self.findings = []                  # what the run had to correct, as sentences

    # ── helpers ─────────────────────────────────────────────────────────────

    def send(self, form, changes=None, button=None, expect='success', files=None):
        """Send a form and insist on the kind of message that follows. Returns the page."""
        try:
            page = self.b.submit(form, changes, button, files)
        except FormError as error:
            raise WalkError(str(error)) from None
        self.stats['forms'] += 1
        kind = page.flash[1] if page.flash else None
        if expect and kind != expect:
            raise WalkError(f"{form.action}: erwartet „{expect}“, bekommen {page.status} {page.flash}")
        return page

    def open(self, path: str):
        page = self.b.get(path)
        if page.status != 200:
            raise WalkError(f'{path}: Status {page.status}')
        return page

    @staticmethod
    def id_in(page) -> int:
        found = re.search(r'[?&]id=(\d+)', page.url)
        if not found:
            raise WalkError(f'Nach dem Speichern steht keine Nummer in der Adresse: {page.url}')
        return int(found.group(1))

    @staticmethod
    def eur(cents: int) -> str:
        return money.form_value(cents)

    # ── the steps ───────────────────────────────────────────────────────────

    def run(self, client_name: str) -> dict:
        self.choose_stock(client_name)
        self.settings_and_account()
        self.contacts()
        self.house()
        self.condominiums()
        self.owners()
        self.leases()
        self.keys()
        self.meters()
        self.bank_statement()
        self.papers()
        self.book_all()
        self.settle_house()
        self.settle_condominiums()
        return self.stats

    def choose_stock(self, client_name: str) -> None:
        page = self.open('/settings/about')
        if any(form.action == '/switch-client' for form in page.forms):      # only shown with more than one stock
            form = page.form('/switch-client')
            self.b.submit(form, {'client': form.option('client', client_name)})
        page = self.open('/')
        if client_name not in page.plain():
            raise WalkError('Der Wechsel in den Bestand hat nicht geklappt.')
        types = self.open('/masterdata')
        for found in re.finditer(r'data-href="/masterdata\?id=(\d+)"[^>]*><td[^>]*>([^<]+)</td>', types.text):
            self.cost_types[html.unescape(found.group(2))] = int(found.group(1))
        self.log('Bestand gewählt')

    def cost_type(self, code: str) -> int:
        """ID of a cost type, looked up by its name as the list of cost types shows it."""
        from ..db.seed import COST_TYPES
        name = next(row[1] for row in COST_TYPES if row[0] == code)
        if name not in self.cost_types:
            raise WalkError(f'Die Kostenart „{name}“ steht nicht in den Stammdaten.')
        return self.cost_types[name]

    def settings_and_account(self) -> None:
        page = self.open('/settings')
        self.send(page.form('/settings/save'), {'sender_name': world.OWNERS,
                                               'sender_address': '\n'.join(world.OWNER_ADDRESS),
                                               'sender_iban': world.OWN_IBAN})
        page = self.open('/accounts?new=1')
        form = page.form('/accounts/save')
        self.send(form, {'Name': 'Mietkonto Sommer', 'AccountType': form.option('AccountType', 'Mietenkonto'),
                         'IBAN': world.OWN_IBAN, 'Holder': world.OWNERS,
                         'OpeningBalanceCents': self.eur(world.OPENING_BALANCE_CENTS), 'OpeningDate': f'{YEAR - 1}-12-31'})
        self.log('Einstellungen und Konto')

    def contacts(self) -> None:
        for key, data in world.CONTACTS.items():
            form = self.open('/contacts?new=1').form('/contacts/save')
            changes = {name: value for name, value in data.items() if name not in ('Iban', 'IsOwner', 'IsTenant', 'IsSupplier')}
            for flag in ('IsOwner', 'IsTenant', 'IsSupplier'):
                changes[flag] = bool(data.get(flag))
            if data.get('Iban'):
                changes['IBANs'] = data['Iban']
            page = self.send(form, changes, button='Speichern')
            self.ids['contact'][key] = self.id_in(page)
        self.log(f"{len(world.CONTACTS)} Kontakte")

    def house(self) -> None:
        form = self.open('/properties?new=1').form('/properties/save')
        page = self.send(form, {**world.HOUSE, 'OwnershipType': form.option('OwnershipType', 'Alleineigentum'),
                                'ObjectType': form.option('ObjectType', 'Gebäude')}, button='Speichern')
        house = self.ids['property']['Ahorn7'] = self.id_in(page)
        for abbreviation, data in world.HOUSE_UNITS.items():
            form = self.open(page.link('Neue Einheit')).form('/properties/save')
            if form.value('OwnershipType') != 'Unit' or str(form.value('ParentID')) != str(house):
                raise WalkError('„Neue Einheit“ belegt Eigentumsform und Objekt nicht vor.')
            changes = {name: value for name, value in data.items() if name != 'water'}
            saved = self.send(form, {**changes, 'Abbreviation': abbreviation}, button='Speichern')
            self.ids['property'][abbreviation] = self.id_in(saved)
        self.log('Haus mit fünf Einheiten')

    def condominiums(self) -> None:
        for weg_key, weg in world.WEGS.items():
            postal, city = weg['place'].split(' ', 1)
            for position, (abbreviation, flat) in enumerate(weg['units'].items()):
                start = self.open('/properties?new=1')
                form = self.open(start.link('Wohnung in einer WEG:')).form('/properties/save')
                changes = {'Abbreviation': abbreviation, 'Name': f"Wohnung {flat['no']}", 'Location': flat['Location'],
                           'LivingArea': flat['LivingArea'], 'Rooms': flat['Rooms'], 'Share': flat['share'],
                           'ShareTotal': weg['share_total']}
                if position == 0:
                    # the first flat: no object yet, the building comes along
                    page = self.send(form, {**changes, 'Street': weg['street'], 'PostalCode': postal, 'City': city},
                                     button='Speichern')
                    if weg_key not in page.flash[0]:
                        raise WalkError(f'Das Gebäude {weg_key} wurde nicht mit angelegt: {page.flash[0]}')
                    unit = self.ids['property'][abbreviation] = self.id_in(page)
                    house_form = self.open(f'/properties?id={unit}').form('/properties/save')
                    if house_form.value('Street') != weg['street']:
                        raise WalkError(f'{abbreviation}: Das Formular der Wohnung zeigt die Anschrift des Gebäudes nicht.')
                    house = self.ids['property'][weg_key] = int(house_form.value('ParentID'))
                    house_page = self.open(f'/properties?id={house}')
                    if 'Es fehlen noch' not in house_page.plain():
                        raise WalkError('Am mit angelegten Gebäude steht nicht, was fehlt.')
                    self.send(house_page.form('/properties/save'), WEG_HOUSES[weg_key], button='Speichern')
                else:
                    # a second flat of the same house: without "Gehört zu" the app must point to the house
                    refused = self.send(form, changes, button='Speichern', expect='error')
                    if weg_key not in refused.flash[0]:
                        raise WalkError(f'Die zweite Wohnung ohne Objekt: unerwartete Meldung {refused.flash[0]}')
                    form = refused.form('/properties/save')
                    page = self.send(form, {**changes, 'ParentID': form.option('ParentID', weg_key)}, button='Speichern')
                    self.ids['property'][abbreviation] = self.id_in(page)
        self.log('drei WEG-Häuser mit vier eigenen Wohnungen')

    def owners(self) -> None:
        tops = ['Ahorn7'] + list(world.UNIT_WEG)
        for abbreviation in tops:
            for who in ('jana', 'felix'):
                page = self.open(f"/properties?id={self.ids['property'][abbreviation]}")
                self.send(page.form('/properties/ownership/add'),
                          {'contact': self.ids['contact'][who], 'share': '1/2', 'from': '2015-06-01'})
        self.log('Eigentümer eingetragen')

    def contract(self, key: str, page):
        """Drop the written contract of a lease on the page of its unit and open the form the app
        fills from it. Counts what was filled in right. Returns the form."""
        lease, extra = world.LEASES[key], world.CONTRACTS[key]
        name, pdf = world.contract(key)
        zone = next((index for index, (url, _) in enumerate(page.zones) if url == '/documents/upload'), None)
        if zone is None:
            raise WalkError('Die Seite der Einheit hat keine Ablagefläche für Dokumente.')
        page = self.b.drop(page, [(name, pdf, 'application/pdf')], zone)
        self.stats['forms'] += 1
        offered = [href for text, href in page.links if text.startswith('Mietvertrag anlegen aus')]
        if len(offered) != 1:
            raise WalkError(f'{name}: Die Einheit bietet nicht an, den Mietvertrag aus dem Dokument anzulegen.')
        form = self.open(offered[0]).form('/leases/save')
        tenants = [self.ids['contact'][t] for t in lease['tenants']]
        expected = {'PropertyID': self.ids['property'][lease['unit']], 'Tenant1': tenants[0],
                    'Tenant2': tenants[1] if len(tenants) > 1 else '', 'StartDate': lease['start'], 'EndDate': '',
                    'ColdRentCents': self.eur(lease['rent']), 'OperatingAdvanceCents': self.eur(lease['advance']),
                    'HeatingAdvanceCents': self.eur(lease['heating']) if lease.get('heating') else '',
                    'DepositCents': self.eur(extra['deposit']), 'Persons': lease['persons']}
        for field, wanted in expected.items():
            got = form.value(field) or ''
            if str(got) == str(wanted):
                self.stats['contract_right'] += 1
            else:
                self.stats['contract_empty' if got == '' else 'contract_wrong'] += 1
                self.findings.append(f'{name}: {field} ' + ('nicht vorbelegt' if got == '' else f'vorbelegt mit {got}')
                                     + f' (richtig: {wanted})')
        self.stats['contracts'] += 1
        return form

    def leases(self) -> None:
        for key, lease in world.LEASES.items():
            unit = self.ids['property'][lease['unit']]
            page = self.open(f'/properties?id={unit}')
            if key in world.CONTRACTS:
                form = self.contract(key, page)
            else:
                form = self.open(page.link('Neuer Mietvertrag')).form('/leases/save')
            if str(form.value('PropertyID')) != str(unit):
                raise WalkError('„Neuer Mietvertrag“ belegt die Einheit nicht vor.')
            tenants = [self.ids['contact'][t] for t in lease['tenants']]
            changes = {'Tenant1': tenants[0], 'StartDate': lease['start'], 'EndDate': lease['end'],
                       'ColdRentCents': self.eur(lease['rent']), 'OperatingAdvanceCents': self.eur(lease['advance']),
                       'HeatingAdvanceCents': self.eur(lease.get('heating', 0)), 'Persons': lease['persons'],
                       'IsOwnUse': bool(lease.get('own_use'))}
            if len(tenants) > 1:
                changes['Tenant2'] = tenants[1]
            if key in world.CONTRACTS:
                changes['DepositCents'] = self.eur(world.CONTRACTS[key]['deposit'])
            saved = self.send(form, changes)
            self.ids['lease'][key] = self.id_in(saved)
            if key in world.CONTRACTS and ('mit dem Vertrag verknüpft' not in saved.flash[0]
                                           or 'Mietvertrag' not in saved.plain().split('Dokumente')[-1]):
                raise WalkError(f'{key}: Der hochgeladene Vertrag hängt nicht am neuen Mietvertrag.')
        self.log(f"{len(world.LEASES)} Mietverträge, davon eine Eigennutzung und {self.stats['contracts']} aus "
                 'hochgeladenen Verträgen vorbelegt')

    def keys(self) -> None:
        house = self.ids['property']['Ahorn7']
        for code, (key, without) in world.HOUSE_KEYS.items():
            page = self.open(f'/masterdata/keys?property={house}')
            form = page.form('/masterdata/keys/save', having={'cost_type': self.cost_type(code)})
            self.send(form, {'AllocationKey': key, 'MeterType': 'water' if key == 'consumption' else '',
                             'without': [self.ids['property'][unit] for unit in without]})
        self.log('Umlageschlüssel und Ausnahmen des Hauses')

    def meters(self) -> None:
        for abbreviation, data in world.HOUSE_UNITS.items():
            form = self.open('/masterdata/meters?new=1').form('/masterdata/meters/save')
            page = self.send(form, {'PropertyID': self.ids['property'][abbreviation],
                                    'MeterType': form.option('MeterType', 'Kaltwasser'),
                                    'Number': f"KW-{abbreviation[-3:]}"}, button='Speichern')
            meter = self.ids['meter'][abbreviation] = self.id_in(page)
            days = [PERIOD[0], PERIOD[1]] if len(data['water']) == 1 else [PERIOD[0], f'{YEAR}-06-30', f'{YEAR}-08-01', PERIOD[1]]
            value = 1000
            for day, used in zip(days, [0] + data['water']):
                value += used
                page = self.open(f'/masterdata/meters?id={meter}')
                self.send(page.form('/masterdata/meters/reading/add'), {'ReadingDate': day, 'Value': str(value)}, expect=None)
        self.log('Wasserzähler mit Ständen')

    def bank_statement(self) -> None:
        rows = world.movements()
        page = self.open('/transactions')
        zone = next((index for index, (url, _) in enumerate(page.zones) if url == '/transactions/import/upload'), None)
        if zone is None:
            raise WalkError('Die Seite der Kontobewegungen hat keine Ablagefläche für Kontoauszüge.')
        preview = self.b.drop(page, [('Umsaetze Sommer.xml', world.bank_statement(rows), 'application/xml')], zone)
        self.stats['forms'] += 1
        page = self.send(preview.form('/transactions/import/confirm'))
        if not page.flash[0].startswith(f'{len(rows)} '):
            raise WalkError(f'Der Import meldet nicht {len(rows)} Umsätze: {page.flash[0]}')
        self.stats['movements'] = len(rows)
        self.log(f'{len(rows)} Kontobewegungen importiert')

    # ── papers ──────────────────────────────────────────────────────────────

    def paper(self, key: str, name: str, pdf: bytes, expected: dict, fixed: dict = None) -> int:
        """Upload one paper, compare what was read with ``expected`` (form field -> value), then
        save it with the right values. ``fixed``: further values the user sets."""
        page = self.b.drop(self.open('/documents'), [(name, pdf, 'application/pdf')])
        self.stats['forms'] += 1
        document = self.id_in(page)
        form = page.form('/documents/save')
        for field, wanted in expected.items():
            if field == 'DocumentTypes':
                got = [f.value for f in form.named(field) if f.checked]
                got = got[0] if len(got) == 1 else ','.join(got)
            else:
                got = form.value(field) or ''
            if str(got) == str(wanted) or (field == 'LaborCents' and (got, wanted) == ('0,00', '')):
                self.stats['fields_right'] += 1
            elif got in ('', None):
                self.stats['fields_empty'] += 1
                self.findings.append(f'{name}: {field} nicht gelesen (richtig: {wanted})')
            else:
                self.stats['fields_wrong'] += 1
                self.findings.append(f'{name}: {field} gelesen als {got}, richtig ist {wanted}')
        changes = {**expected, **(fixed or {})}
        changes['DocumentTypes'] = [changes['DocumentTypes']]
        self.send(form, changes, button='Speichern und bestätigen')
        self.ids['document'][key] = document
        self.stats['papers'] += 1
        return document

    def papers(self) -> None:
        house = self.ids['property']['Ahorn7']
        for key, name, pdf in world.invoices():
            invoice = world.INVOICES[key]
            total = sum(cents for _, cents in invoice['lines'])
            self.paper(key, name, pdf, {
                'DocumentTypes': PAPER_TYPES[key], 'DocumentDate': invoice['day'], 'AmountCents': self.eur(total),
                'ContactID': self.ids['contact'][invoice['sender']], 'PropertyID': house,
                'CostTypeID': self.cost_type(invoice['lines'][0][0]),
                'LaborCents': self.eur(invoice['labor']) if invoice.get('labor') else ''},
                {'PeriodFrom': PERIOD[0], 'PeriodTo': PERIOD[1]})
        for unit, weg_key in world.UNIT_WEG.items():
            weg = world.WEGS[weg_key]
            flat = weg['units'][unit]
            unit_id = self.ids['property'][unit]
            manager = self.ids['contact'][weg['manager']]
            name, pdf = world.tax_notice(unit)
            self.paper(f'tax:{unit}', name, pdf, {
                'DocumentTypes': 'notice', 'DocumentDate': f'{YEAR}-01-16', 'AmountCents': self.eur(flat['tax']),
                'ContactID': self.ids['contact'][weg['town']], 'PropertyID': unit_id,
                'CostTypeID': self.cost_type('GRUNDSTEUER')}, {'PeriodFrom': PERIOD[0], 'PeriodTo': PERIOD[1]})
            name, pdf = world.statement(unit)
            self.paper(f'statement:{unit}', name, pdf, {
                'DocumentTypes': 'weg_statement', 'ContactID': manager, 'PropertyID': unit_id,
                'AmountCents': self.eur(abs(world.statement_totals(unit)['result'])), 'CostTypeID': ''},
                {'PeriodFrom': PERIOD[0], 'PeriodTo': PERIOD[1]})
            name, pdf = world.budget(unit)
            document = self.paper(f'budget:{unit}', name, pdf, {
                'DocumentTypes': 'budget', 'ContactID': manager, 'PropertyID': unit_id, 'AmountCents': '',
                'CostTypeID': ''},
                {'PeriodFrom': f'{YEAR + 1}-01-01', 'PeriodTo': f'{YEAR + 1}-12-31'})
            text = self.open(f'/documents?id={document}').plain()
            if f"Neues Hausgeld je Monat: {money.fmt(flat['new'])}" not in text:
                raise WalkError(f'{name}: Das neue Hausgeld von {money.fmt(flat["new"])} steht nicht am Beleg.')
        self.log(f"{self.stats['papers']} Papiere hochgeladen, geprüft und bestätigt")

    # ── booking ─────────────────────────────────────────────────────────────

    def right_lines(self, what: tuple) -> list:
        """The booking a movement needs: dicts with cost type, property, lease, amount, period, labour."""
        kind = what[0]
        prop = self.ids['property']
        if kind == 'rent':
            lease = world.LEASES[what[1]]
            first = what[2]
            # a tenant transfers his rent, not its parts: one line
            parts = [('MIETE', lease['rent'] + lease['advance'] + lease.get('heating', 0))]
            return [{'cost_type': self.cost_type(code), 'property': prop[lease['unit']], 'lease': self.ids['lease'][what[1]],
                     'amount': cents, 'from': first, 'to': '', 'labor': 0} for code, cents in parts if cents]
        if kind == 'hausgeld':
            unit = what[1]
            weg = world.WEGS[world.UNIT_WEG[unit]]
            flat = weg['units'][unit]
            amount = flat['new'] if what[2] >= weg['new_from'] else flat['hausgeld']
            return [{'cost_type': self.cost_type('HAUSGELD'), 'property': prop[unit], 'lease': '', 'amount': -amount,
                     'from': what[2], 'to': '', 'labor': 0}]
        if kind == 'invoice':
            invoice = world.INVOICES[what[1]]
            return [{'cost_type': self.cost_type(code), 'property': prop['Ahorn7'], 'lease': '', 'amount': -cents,
                     'from': PERIOD[0], 'to': PERIOD[1], 'labor': invoice.get('labor', 0) if index == 0 else 0}
                    for index, (code, cents) in enumerate(invoice['lines'])]
        unit = what[1]
        if kind == 'tax':
            flat = world.WEGS[world.UNIT_WEG[unit]]['units'][unit]
            return [{'cost_type': self.cost_type('GRUNDSTEUER'), 'property': prop[unit], 'lease': '', 'amount': -flat['tax'],
                     'from': PERIOD[0], 'to': PERIOD[1], 'labor': 0}]
        result = world.statement_totals(unit)['result']
        return [{'cost_type': self.cost_type('HAUSGELD'), 'property': prop[unit], 'lease': '', 'amount': -result,
                 'from': PERIOD[0], 'to': PERIOD[1], 'labor': 0}]

    def book(self, form, changes=None) -> None:
        """Send a booking form. The app would show the next open movement; the run picks its own."""
        answer = self.b.submit(form, changes, follow=False)
        self.stats['forms'] += 1
        if answer.status != 303:
            raise WalkError(f'Buchen: {answer.status} {answer.flash}')

    @staticmethod
    def _offered(form) -> list:
        """The lines a suggestion card would book, as comparable tuples."""
        data = form.data()
        columns = {name: [value for field, value in data if field == name]
                   for name in ('amount', 'cost_type', 'property', 'lease')}
        return sorted((columns['cost_type'][i], columns['property'][i], columns['lease'][i],
                       money.parse(columns['amount'][i])) for i in range(len(columns['amount'])))

    def book_all(self) -> None:
        expected = {row['Purpose']: row['Is'] for row in world.movements()}
        listing = self.open('/transactions?status=open&year=all&account=')
        ids = sorted({int(n) for n in re.findall(r'data-href="/transactions\?[^"]*?\bid=(\d+)', listing.text)})
        if len(ids) != len(expected):
            raise WalkError(f'Die Liste zeigt {len(ids)} offene Bewegungen, importiert wurden {len(expected)}.')
        for tx in ids:                                      # the import numbers them oldest first
            page = self.open(f'/transactions?id={tx}&status=open&year=all')
            found = re.search(r'Verwendungszweck</td><td[^>]*>(.*?)</td>', page.text, re.S)
            purpose = re.sub(r'<[^>]+>', '', found.group(1)).strip() if found else ''
            if purpose not in expected:
                raise WalkError(f'Bewegung {tx}: Der Verwendungszweck „{purpose}“ ist unbekannt.')
            lines = self.right_lines(expected[purpose])
            right = sorted((str(line['cost_type']), str(line['property']), str(line['lease']), line['amount'])
                           for line in lines)
            cards = [form for form in page.forms if form.action == '/transactions/book' and form.card]
            chosen = None
            if cards and cards[0].card == 'safe':
                offered = self._offered(cards[0])
                if offered == right:
                    chosen, counter = cards[0], 'booked_safe'
                elif len(offered) == 1 and len(right) > 1 and offered[0][1:3] == right[0][1:3] \
                        and offered[0][0] in [line[0] for line in right]:
                    # right object, right amount, one of the right cost types: the offer is not
                    # wrong, the user only knows more (water and sewage on one bill) and splits it
                    self.stats['split_by_hand'] += 1
                else:
                    self.stats['safe_wrong'] += 1
                    self.findings.append(f'Sicherer Vorschlag falsch: {purpose}')
            if chosen is None:
                chosen = next((card for card in cards if card.card != 'safe' and self._offered(card) == right), None)
                counter = 'booked_offer'
            if chosen is not None:
                self.book(chosen)
            else:
                counter = 'booked_by_hand'
                form = next(f for f in page.forms if f.action == '/transactions/book' and not f.card)
                for _ in lines[1:]:
                    form.repeat_last(['amount', 'cost_type', 'property', 'lease', 'period_from', 'period_to', 'text',
                                      'labor', 'contact'])
                self.book(form, {
                    'amount': [self.eur(line['amount']) for line in lines],
                    'cost_type': [line['cost_type'] for line in lines],
                    'property': [line['property'] for line in lines], 'lease': [line['lease'] for line in lines],
                    'period_from': [line['from'] for line in lines], 'period_to': [line['to'] for line in lines],
                    'labor': [self.eur(line['labor']) if line['labor'] else '' for line in lines], 'learn': True})
            self.stats[counter] += 1
        left = self.open('/transactions?status=open&year=all&account=')
        if re.search(r'data-href="/transactions\?[^"]*?\bid=\d+', left.text):
            raise WalkError('Nach dem Buchen sind noch Bewegungen offen.')
        self.log(f"gebucht: {self.stats['booked_safe']} sicher, {self.stats['booked_offer']} nach Vorschlag, "
                 f"{self.stats['booked_by_hand']} von Hand")

    # ── statements ──────────────────────────────────────────────────────────

    def _new_settlement(self, key: str) -> int:
        form = self.open(f"/settlements?new=1&property={self.ids['property'][key]}").form('/settlements/create')
        page = self.send(form, {'PeriodFrom': PERIOD[0], 'PeriodTo': PERIOD[1]})
        self.ids['settlement'][key] = self.id_in(page)
        return self.ids['settlement'][key]

    def _finish(self, settlement: int) -> None:
        page = self.open(f'/settlements?id={settlement}')
        url, fields = page.poster('Abschließen und PDFs ablegen')
        done = self.b._post(url, list(fields.items()))
        self.stats['forms'] += 1
        if not done.flash or done.flash[1] != 'success':
            raise WalkError(f'Abschließen der Abrechnung {settlement}: {done.flash}')
        self.stats['letters'] += int(re.search(r'(\d+)', done.flash[0]).group(1))

    def settle_house(self) -> None:
        self._finish(self._new_settlement('Ahorn7'))
        self.log('Abrechnung des Hauses abgeschlossen')

    def settle_condominiums(self) -> None:
        for weg_key, weg in world.WEGS.items():
            settlement = self._new_settlement(weg_key)
            for unit in weg['units']:
                page = self.open(f'/settlements?id={settlement}')
                document = self.ids['document'][f'statement:{unit}']
                address = f'/settlements/statement?id={settlement}&document={document}'
                if address not in [href for _, href in page.links]:
                    raise WalkError(f'Die Abrechnung bietet die Hausgeldabrechnung von {unit} nicht an.')
                form = self.open(address).form('/settlements/statement/apply')
                if str(form.value('unit')) != str(self.ids['property'][unit]):
                    raise WalkError(f'Beim Übernehmen ist {unit} nicht vorgewählt.')
                taken = self.send(form)                     # exactly what the page offers
                self.stats['statement_lines'] += int(re.search(r'(\d+)', taken.flash[0]).group(1))
            self._finish(settlement)
        self.log(f"WEG-Abrechnungen: {self.stats['statement_lines']} Posten aus Hausgeldabrechnungen übernommen")


def report(walk: Walk) -> str:
    """What the run did and what it found, as text for the console."""
    s = walk.stats
    fields = s['fields_right'] + s['fields_empty'] + s['fields_wrong']
    filled = s['contract_right'] + s['contract_empty'] + s['contract_wrong']
    lines = [
        f"Formulardurchlauf: {s['forms']} Formulare abgeschickt, {walk.b.requests} Anfragen.",
        f"Mietverträge: {s['contracts']} aus hochgeladenen Verträgen vorbelegt, {s['contract_right']} von {filled} "
        f"geprüften Feldern richtig, {s['contract_empty']} leer, {s['contract_wrong']} falsch.",
        f"Belege: {s['papers']} Papiere, {s['fields_right']} von {fields} geprüften Feldern richtig gelesen, "
        f"{s['fields_empty']} leer, {s['fields_wrong']} falsch.",
        f"Buchungen: {s['movements']} Bewegungen, {s['booked_safe']} mit sicherem Vorschlag, {s['booked_offer']} nach "
        f"Vorschlag bestätigt, {s['booked_by_hand']} von Hand (davon {s['split_by_hand']} ein sicherer Vorschlag, "
        f"nur feiner aufgeteilt); {s['safe_wrong']} sichere Vorschläge waren falsch.",
        f"Abrechnungen: {s['statement_lines']} Posten aus Hausgeldabrechnungen übernommen, {s['letters']} Anschreiben.",
    ]
    return '\n'.join(lines + [f'  - {finding}' for finding in walk.findings])


def run(user: str, password: str, client_name: str, log=None) -> Walk:
    """Sign in and enter the whole world through the forms. Returns the walk with its numbers."""
    browser = Browser()
    page = browser.sign_in(user, password)
    if page.status != 200 or not browser.cookie:
        raise WalkError('Die Anmeldung für den Durchlauf hat nicht geklappt.')
    walk = Walk(browser, log)
    walk.run(client_name)
    browser.submit(browser.get('/settings/about').form('/logout'))
    return walk
