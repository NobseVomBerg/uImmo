# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""What a user does, one method per errand: enter a contact, let a flat, import a statement, accept a
suggestion, split a booking, press a filter, sort a list.

Every step goes the way a user goes: it opens the page, follows the link or button that is there,
fills in the form that comes and insists on the message that follows. Nothing here calls the
domain functions. A step that finds no such button, field or option stops with a
:class:`WalkError` that says so.

Two runs are made of these steps: :mod:`uimmo.demo.walk` (a whole ordinary stock) and
:mod:`uimmo.demo.oddities` (the unusual cases). Tests use them as well.
"""
import html
import re

from .. import money
from .browser import Browser, FormError, Page

LINE_NAMES = ['amount', 'cost_type', 'property', 'lease', 'period_from', 'period_to', 'text', 'labor', 'vat', 'contact']


class WalkError(Exception):
    """A form did not do what the run needed."""


class Steps:
    def __init__(self, browser: Browser, log=None):
        self.b = browser
        self.log = log or (lambda text: None)
        self.ids = {'contact': {}, 'property': {}, 'lease': {}, 'document': {}, 'settlement': {}, 'meter': {},
                    'account': {}}
        self.cost_types = {}                # name -> ID
        self.stats = {'forms': 0}
        self.findings = []                  # what the run had to correct, as sentences

    # ── forms and pages ─────────────────────────────────────────────────────

    def send(self, form, changes=None, button=None, expect='success', files=None) -> Page:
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

    def open(self, path: str) -> Page:
        page = self.b.get(path)
        if page.status != 200:
            raise WalkError(f'{path}: Status {page.status}')
        return page

    def press(self, page: Page, label: str, having: dict = None, expect='success') -> Page:
        """Press a button that posts on its own; the question it asks first counts as answered with yes."""
        try:
            done = self.b.press(page, label, having)
        except FormError as error:
            raise WalkError(str(error)) from None
        self.stats['forms'] += 1
        kind = done.flash[1] if done.flash else None
        if expect and kind != expect:
            raise WalkError(f'„{label}“: erwartet „{expect}“, bekommen {done.status} {done.flash}')
        return done

    def click(self, page: Page, label: str) -> Page:
        """Follow the link with this text: a filter, a view, a column to sort by, an entry of a menu."""
        try:
            return self.open(page.link(label))
        except FormError as error:
            raise WalkError(str(error)) from None

    def sort(self, page: Page, heading: str) -> Page:
        """Click the heading of a column."""
        target = next((href for text, href in page.links if text.rstrip('▲▼') == heading and 'sort=' in href), None)
        if target is None:
            raise WalkError(f'{page.url}: Die Spalte „{heading}“ lässt sich nicht sortieren.')
        return self.open(target)

    @staticmethod
    def sorted_by(page: Page) -> tuple:
        """The heading with the arrow and its direction, or ``('', '')``."""
        found = re.search(r'<th[^>]*aria-sort="(\w+)"[^>]*><a[^>]*>([^<]*)', page.text)
        return (html.unescape(found.group(2)), found.group(1)) if found else ('', '')

    def search(self, page: Page, words: str) -> Page:
        """Type into the search box of a list and press Enter."""
        form = next((f for f in page.forms if f.has('search')), None)
        if form is None:
            raise WalkError(f'{page.url}: keine Suche auf der Seite.')
        return self.b.submit(form, {'search': words})

    def choose(self, page: Page, name: str, label: str) -> Page:
        """Choose an entry of a select box that acts at once (property, account, type, kind of cost)."""
        form = next((f for f in page.forms if f.method == 'get' and f.has(name)), None)
        if form is None:
            raise WalkError(f'{page.url}: keine Auswahl „{name}“ auf der Seite.')
        try:
            return self.b.submit(form, {name: form.option(name, label)})
        except FormError as error:
            raise WalkError(str(error)) from None

    @staticmethod
    def rows(page: Page) -> list:
        """The rows of the list on the left as lists of texts, without the lines of sums and the boxes to tick."""
        table = re.search(r'<table class="listTable[^"]*">.*?<tbody>(.*?)</tbody>', page.text, re.S)
        out = []
        for attributes, cells in re.findall(r'<tr([^>]*)>(.*?)</tr>', table.group(1) if table else '', re.S):
            if 'data-href' in attributes:
                out.append([' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', cell)).split())
                            for cell in re.findall(r'<td(?! class="tickCell")[^>]*>(.*?)</td>', cells, re.S)])
        return out

    @staticmethod
    def targets(page: Page) -> list:
        """The addresses the rows of the list lead to, top to bottom."""
        return [html.unescape(address) for address in re.findall(r'<tr[^>]* data-href="([^"]*)"', page.text)]

    @staticmethod
    def id_in(page: Page) -> int:
        found = re.search(r'[?&]id=(\d+)', page.url)
        if not found:
            raise WalkError(f'Nach dem Speichern steht keine Nummer in der Adresse: {page.url}')
        return int(found.group(1))

    @staticmethod
    def eur(cents: int) -> str:
        return money.form_value(cents)

    def expect(self, condition, sentence: str) -> None:
        """What a user would see or notice at this point; if not, the run stops with the sentence."""
        if not condition:
            raise WalkError(sentence)

    # ── stock, accounts, contacts ───────────────────────────────────────────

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

    def sender(self, name: str, address: list, iban: str) -> None:
        self.send(self.open('/settings').form('/settings/save'), {
            'sender_name': name, 'sender_address': '\n'.join(address), 'sender_iban': iban})

    def account(self, key: str, name: str, kind: str, iban: str, holder: str, opening: int = 0, day: str = '') -> int:
        form = self.open('/accounts?new=1').form('/accounts/save')
        page = self.send(form, {'Name': name, 'AccountType': form.option('AccountType', kind), 'IBAN': iban, 'Holder': holder,
                                'OpeningBalanceCents': self.eur(opening), 'OpeningDate': day})
        self.ids['account'][key] = self.id_in(page)
        return self.ids['account'][key]

    def contact(self, key: str, **data) -> int:
        """A contact by the names of the form's fields; ``Iban``: one account or several, a line each."""
        page = self.open('/contacts')
        form = self.open(page.link('Neuer Kontakt')).form('/contacts/save')
        flags = ('IsOwner', 'IsTenant', 'IsSupplier')
        changes = {name: value for name, value in data.items() if name not in ('Iban', *flags)}
        changes.update({flag: bool(data.get(flag)) for flag in flags})
        if data.get('Iban'):
            changes['IBANs'] = data['Iban'] if isinstance(data['Iban'], str) else '\n'.join(data['Iban'])
        self.ids['contact'][key] = self.id_in(self.send(form, changes, button='Speichern'))
        return self.ids['contact'][key]

    def change_contact(self, key: str, **changes) -> Page:
        page = self.open(f"/contacts?id={self.ids['contact'][key]}")
        return self.send(page.form('/contacts/save'), changes, button='Speichern')

    def person(self, key: str, first: str, last: str, salutation: str = 'Frau', **more) -> int:
        return self.contact(key, ContactType='Person', Salutation=salutation, FirstName=first, LastName=last, **more)

    def company(self, key: str, name: str, **more) -> int:
        return self.contact(key, ContactType='Company', Company=name, **{'IsSupplier': '1', **more})

    # ── properties, leases, meters ──────────────────────────────────────────

    def whole(self, key: str, form_of_ownership: str = 'Alleineigentum', kind: str = 'Gebäude', **data) -> int:
        """A whole object. ``data``: the fields of the form; the key is its abbreviation."""
        form = self.open(self.open('/properties').link('Neues Objekt')).form('/properties/save')
        page = self.send(form, {**data, 'Abbreviation': key, 'OwnershipType': form.option('OwnershipType', form_of_ownership),
                                'ObjectType': form.option('ObjectType', kind)}, button='Speichern')
        self.ids['property'][key] = self.id_in(page)
        return self.ids['property'][key]

    def unit(self, key: str, house: str, kind: str = 'Wohnung', **data) -> int:
        """A unit, by the button "Neue Einheit" on the page of its object."""
        parent = self.ids['property'][house]
        form = self.open(self.open(f'/properties?id={parent}').link('Neue Einheit')).form('/properties/save')
        if form.value('OwnershipType') != 'Unit' or str(form.value('ParentID')) != str(parent):
            raise WalkError('„Neue Einheit“ belegt Eigentumsform und Objekt nicht vor.')
        page = self.send(form, {**data, 'Abbreviation': key, 'ObjectType': form.option('ObjectType', kind)}, button='Speichern')
        self.ids['property'][key] = self.id_in(page)
        return self.ids['property'][key]

    def owner(self, house: str, who: str, share: str, since: str, until: str = '') -> Page:
        page = self.open(f"/properties?id={self.ids['property'][house]}")
        return self.send(page.form('/properties/ownership/add'), {
            'contact': self.ids['contact'][who], 'share': share, 'from': since, 'to': until})

    def lease(self, key: str, unit: str, tenants: list, start: str, end: str = '', rent: int = 0, advance: int = 0,
              heating: int = 0, other: int = 0, deposit: int = 0, persons: int = 1, **more) -> int:
        """A lease, by the button "Neuer Mietvertrag" on the page of its unit. Amounts in cents."""
        page = self.open(f"/properties?id={self.ids['property'][unit]}")
        form = self.open(page.link('Neuer Mietvertrag')).form('/leases/save')
        if str(form.value('PropertyID')) != str(self.ids['property'][unit]):
            raise WalkError('„Neuer Mietvertrag“ belegt die Einheit nicht vor.')
        changes = {f'Tenant{place}': self.ids['contact'][who] for place, who in enumerate(tenants, 1)}
        changes.update({'StartDate': start, 'EndDate': end, 'ColdRentCents': self.eur(rent), 'Persons': persons,
                        'OperatingAdvanceCents': self.eur(advance), 'HeatingAdvanceCents': self.eur(heating),
                        'OtherCents': self.eur(other), 'DepositCents': self.eur(deposit), **more})
        self.ids['lease'][key] = self.id_in(self.send(form, changes))
        return self.ids['lease'][key]

    def change_lease(self, key: str, **changes) -> Page:
        page = self.open(f"/leases?id={self.ids['lease'][key]}")
        return self.send(page.form('/leases/save'), changes, button='Speichern')

    def rent_from(self, key: str, day: str, rent: int, advance: int = 0, heating: int = 0, other: int = 0,
                  persons: int = 1) -> Page:
        """Another rent from a day on ("Neue Miethöhe eintragen")."""
        page = self.open(f"/leases?id={self.ids['lease'][key]}")
        return self.send(page.form('/leases/term/save'), {
            'term_ValidFrom': day, 'term_ColdRentCents': self.eur(rent), 'term_OperatingAdvanceCents': self.eur(advance),
            'term_HeatingAdvanceCents': self.eur(heating), 'term_OtherCents': self.eur(other), 'term_Persons': persons})

    def change_rent(self, key: str, day: str, **changes) -> Page:
        """Correct the rent that starts on a day, by the ✏️ in its line."""
        page = self.open(f"/leases?id={self.ids['lease'][key]}")
        for href in [href for text, href in page.links if text == '✏️' and 'term=' in href]:
            form = self.open(href).form('/leases/term/save')
            if form.value('term_ValidFrom') == day:
                return self.send(form, {f'term_{name}': value for name, value in changes.items()}, button='Miethöhe speichern')
        raise WalkError(f'Die Miethöhe ab {day} lässt sich beim Mietvertrag „{key}“ nicht öffnen.')

    def rents(self, key: str) -> list:
        """The rents of a lease over time as its page shows them: ``[[first day, amounts ..., the whole, persons], ...]``."""
        page = self.open(f"/leases?id={self.ids['lease'][key]}")
        table = re.search(r'Miethöhe im Zeitverlauf</h2><table.*?<tbody>(.*?)</tbody>', page.text, re.S)
        return [[html.unescape(re.sub(r'<[^>]+>', '', cell)).strip() for cell in re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)][:-1]
                for row in re.findall(r'<tr[^>]*>(.*?)</tr>', table.group(1) if table else '', re.S)]

    def tenant_account(self, key: str, year: int) -> dict:
        """``{'03/2025': (due, paid, difference)}`` in cents, as the page of the lease shows it."""
        page = self.open(f"/leases?id={self.ids['lease'][key]}&year={year}")
        box = page.text.split(f'Mieterkonto</a> {year}')[-1] if f'Mieterkonto</a> {year}' in page.text else \
            page.text.split(f'Mieterkonto {year}')[-1]
        months = {}
        for cells in re.findall(r'<tr class="row-(?:ok|open)">(.*?)</tr>', box, re.S):
            name, *amounts = [html.unescape(re.sub(r'<[^>]+>', '', c)).strip() for c in re.findall(r'<td[^>]*>(.*?)</td>', cells, re.S)]
            if len(amounts) == 3:
                months[name] = tuple(money.parse(a.replace('€', '').strip()) for a in amounts)
        return months

    def meter(self, key: str, unit: str, kind: str, number: str, readings: list) -> int:
        """A meter with its readings ``[(day, value)]``."""
        form = self.open('/masterdata/meters?new=1').form('/masterdata/meters/save')
        page = self.send(form, {'PropertyID': self.ids['property'][unit], 'MeterType': form.option('MeterType', kind),
                                'Number': number}, button='Speichern')
        meter = self.ids['meter'][key] = self.id_in(page)
        for day, value in readings:
            self.send(self.open(f'/masterdata/meters?id={meter}').form('/masterdata/meters/reading/add'),
                      {'ReadingDate': day, 'Value': str(value)}, expect=None)
        return meter

    # ── bank ────────────────────────────────────────────────────────────────

    def drop(self, page: Page, url: str, files: list) -> Page:
        """Drop files on the upload area of a page that sends to ``url``."""
        zone = next((index for index, (target, _) in enumerate(page.zones) if target == url), None)
        if zone is None:
            raise WalkError(f'{page.url}: keine Ablagefläche für {url}.')
        try:
            done = self.b.drop(page, files, zone)
        except FormError as error:
            raise WalkError(str(error)) from None
        self.stats['forms'] += 1
        return done

    def import_statements(self, files: list) -> Page:
        """Drop bank statements ``[(name, bytes)]`` on the page of the movements and confirm the preview."""
        preview = self.drop(self.open('/transactions'), '/transactions/import/upload',
                            [(name, data, 'application/xml') for name, data in files])
        return self.send(preview.form('/transactions/import/confirm'))

    def movement(self, words: str) -> Page:
        """The page of the one movement the search box finds for these words."""
        listing = self.search(self.open('/transactions?status=&year=all&account=&property='), words)
        found = self.targets(listing)
        if len(found) != 1:
            raise WalkError(f'Die Suche nach „{words}“ findet {len(found)} Kontobewegungen statt einer.')
        return self.open(found[0])

    @staticmethod
    def cards(page: Page) -> list:
        """The suggestions of a movement as ``[(title, safe, lines, form)]``; a line is
        ``(cost type ID, property ID, lease ID, cents)``."""
        titles = [' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', t)).split()) for t in
                  re.findall(r'<div class="suggestion[^"]*"><h3>(.*?)</h3>', page.text, re.S)]
        forms = [form for form in page.forms if form.action == '/transactions/book' and form.card]
        return [(title, form.card == 'safe', Steps.offered(form), form) for title, form in zip(titles, forms)]

    @staticmethod
    def offered(form) -> list:
        """The lines a suggestion card would book, as sorted tuples of texts and cents."""
        data = form.data()
        columns = {name: [value for field, value in data if field == name]
                   for name in ('amount', 'cost_type', 'property', 'lease')}
        return sorted((columns['cost_type'][i], columns['property'][i], columns['lease'][i],
                       money.parse(columns['amount'][i])) for i in range(len(columns['amount'])))

    def book(self, form, changes=None) -> None:
        """Send a booking form. The app would show the next open movement; the run picks its own."""
        answer = self.b.submit(form, changes, follow=False)
        self.stats['forms'] += 1
        if answer.status != 303:
            raise WalkError(f'Buchen: {answer.status} {answer.flash}')

    def accept(self, page: Page, words: str) -> None:
        """Press "Übernehmen" on the first suggestion whose title holds these words."""
        for title, _, _, form in self.cards(page):
            if words in title:
                self.book(form)
                return
        raise WalkError(f'Kein Vorschlag „{words}“, angeboten sind: {[card[0] for card in self.cards(page)]}')

    def editor(self, page: Page):
        """The booking editor of a movement."""
        form = next((f for f in page.forms if f.action == '/transactions/book' and not f.card), None)
        if form is None:
            raise WalkError('Die Kontobewegung hat keinen Buchungseditor.')
        return form

    def book_lines(self, page: Page, lines: list, learn: bool = True, refused: bool = False):
        """Fill the booking editor: ``lines`` are dicts with ``amount`` (cents), ``cost_type`` (code) and,
        where needed, ``property``, ``lease`` (keys), ``from``, ``to``, ``text``, ``labor``, ``vat``. ``refused``: the
        app must not take them; then the page that says so is returned."""
        form = self.editor(page)
        for _ in lines[len(form.named('amount')):]:
            form.repeat_last(LINE_NAMES)
        changes = {
            'amount': [self.eur(line['amount']) for line in lines],
            'cost_type': [self.cost_type(line['cost_type']) for line in lines],
            'property': [self.ids['property'][line['property']] if line.get('property') else '' for line in lines],
            'lease': [self.ids['lease'][line['lease']] if line.get('lease') else '' for line in lines],
            'period_from': [line.get('from', '') for line in lines], 'period_to': [line.get('to', '') for line in lines],
            'text': [line.get('text', '') for line in lines],
            'labor': [self.eur(line['labor']) if line.get('labor') else '' for line in lines],
            'vat': [line.get('vat', '') for line in lines], 'learn': learn}
        if refused:
            return self.send(form, changes, expect='error')
        self.book(form, changes)
        return None

    def together(self, page: Page, button: str, code: str = '', place: str = '', *words, expect: str = 'success') -> Page:
        """Tick rows of the list of movements - those that say one of ``words``, or all -, choose what they are and press a
        button above the list. ``code``: a kind of cost, ``place``: the key of a property."""
        changes = {'tx': self.boxes(page, 'tx', *words), **({'cost_type': self.cost_type(code)} if code else {}),
                   **({'property': self.ids['property'][place]} if place else {})}
        return self.send(page.form('/transactions/selection'), changes, button=button, expect=expect)

    # ── documents, statements ───────────────────────────────────────────────

    def upload(self, key: str, name: str, data: bytes, kind: str = 'application/pdf', page: str = '/documents') -> Page:
        """Drop one document and remember its number. Returns the page the user ends up on."""
        done = self.drop(self.open(page), '/documents/upload', [(name, data, kind)])
        if page == '/documents':
            self.ids['document'][key] = self.id_in(done)
        return done

    def upload_contract(self, key: str, name: str, data: bytes, page: str = '/leases') -> Page:
        """Drop a tenancy agreement: the user must end up on the form of its lease, filled from it."""
        done = self.drop(self.open(page), '/documents/upload', [(name, data, 'application/pdf')])
        found = re.match(r'/leases\?new=1&document=(\d+)', done.url)
        if not found:
            raise WalkError(f'{name}: Der hochgeladene Vertrag führt nicht zum Formular des Mietvertrags, sondern zu {done.url}.')
        self.ids['document'][key] = int(found.group(1))
        return done

    def paper_row(self, key: str) -> list:
        """The line of a document in the list of all papers, as texts."""
        page = self.open('/documents?year=all&status=&type=&property=&search=')
        wanted = f"id={self.ids['document'][key]}"
        found = [row for row, target in zip(self.rows(page), self.targets(page)) if wanted in re.split('[?&]', target)]
        if len(found) != 1:
            raise WalkError(f'Das Dokument „{key}“ steht {len(found)}-mal in der Liste der Dokumente.')
        return found[0]

    def paper(self, key: str) -> Page:
        """The page of a document."""
        return self.open(f"/documents?id={self.ids['document'][key]}&year=all")

    def save_paper(self, key: str, button: str = 'Speichern und bestätigen', **changes) -> Page:
        """Save a document with what the user adds to it or corrects."""
        return self.send(self.paper(key).form('/documents/save'), changes, button=button)

    def save_beside(self, key: str, lease: str = '', **changes) -> Page:
        """Put right beside a tenancy agreement what its lease holds. ``lease``: which one, if it is called otherwise."""
        form = self.paper(key).form('/documents/lease/save', having={'lease': self.ids['lease'][lease or key]})
        return self.send(form, {f'lease_{name}': value for name, value in changes.items()}, button='Im Mietvertrag speichern')

    @staticmethod
    def boxes(page: Page, name: str, *words) -> list:
        """The boxes of a list to tick: those of the rows that say one of these words, or of all rows."""
        rows = []
        for cells in re.findall(r'<tr[^>]* data-pick="[^"]*"[^>]*>(.*?)</tr>', page.text, re.S):
            box = re.search(rf'<input type="checkbox" name="{name}" value="(\d+)"', cells)
            if box:
                rows.append((int(box.group(1)), ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', cells)).split())))
        missing = [word for word in words if not any(word in text for _, text in rows)] or ([] if rows else ['irgendetwas'])
        if missing:
            raise WalkError(f'{page.url}: Keine Zeile zum Ankreuzen sagt „{missing[0]}“, sondern {[text for _, text in rows][:20]}.')
        return [value for value, text in rows if not words or any(word in text for word in words)]

    @staticmethod
    def ticked(page: Page, name: str) -> list:
        """The boxes of a list that are ticked already."""
        found = re.findall(rf'<input type="checkbox" name="{name}" value="(\d+)"([^>]*)>', page.text)
        return [int(value) for value, more in found if ' checked' in more]

    @staticmethod
    def marks(page: Page) -> list:
        """Whether they are ticked, for each rent the page proposes ("Wurde die Miete angepasst?")."""
        return [' checked' in more for more in re.findall(r'<input type="checkbox" name="mark" value="[^"]*"([^>]*)>', page.text)]

    def put_payments(self, key: str, *words, book: bool = False) -> Page:
        """Put payments to a document in one go: from its page to the list, tick, press one button. ``words``: which rows,
        otherwise all that fit. ``book``: book the open ones as well."""
        page = self.click(self.paper(key), 'Kontobewegungen zuordnen')
        return self.send(page.form('/documents/movements/link'), {'tx': self.boxes(page, 'tx', *words)},
                         button='Verknüpfen und offene buchen' if book else 'Auswahl verknüpfen')

    def put_papers(self, movement: str, *words) -> Page:
        """Put several documents to one payment in one go, chosen among all documents."""
        page = self.click(self.movement(movement), 'Andere Dokumente wählen')
        return self.send(page.form('/files/link'), {'id': self.boxes(page, 'id', *words)}, button='Auswahl verknüpfen')

    def settle(self, key: str, first: str, last: str) -> int:
        """A new statement for an object by the button on its page."""
        house = self.open(f"/properties?id={self.ids['property'][key]}")
        form = self.open(house.link('Nebenkostenabrechnung erstellen')).form('/settlements/create')
        self.ids['settlement'][key] = self.id_in(self.send(form, {'PeriodFrom': first, 'PeriodTo': last}))
        return self.ids['settlement'][key]

    def leave_out(self, key: str, label: str, words: str) -> Page:
        """Untick a position of a draft because of what the page says about it: these ``words``, and not any more afterwards."""
        page = self.open(f"/settlements?id={self.ids['settlement'][key]}")
        self.expect(words in page.plain(), f'Zum Posten „{label}“ steht kein Hinweis „{words}“ da.')
        form = page.form('/settlements/update')
        number = next((field.name[len('Label'):] for field in form.fields if field.name.startswith('Label') and field.value == label), None)
        if number is None:
            raise WalkError(f'Die Abrechnung hat keinen Posten „{label}“.')
        page = self.send(form, {f'IsIncluded{number}': False}, button='Speichern')
        self.expect(words not in page.plain(), f'Der Hinweis „{words}“ steht noch da, obwohl der Posten „{label}“ nicht mehr aufgenommen ist.')
        return page

    def new_advances(self, key: str, **changes) -> Page:
        """Take the new advances of a statement into its letters, for every tenant it offers, whether they are ticked or not: that
        depends on how long ago the year was. ``changes``: what the user types instead of an amount."""
        form = self.open(f"/settlements?id={self.ids['settlement'][key]}").form('/settlements/update')
        return self.send(form, {'lease': [box.value for box in form.named('lease')], **changes}, button='In die Anschreiben übernehmen')

    def finish(self, key: str) -> int:
        """Finish a statement. Returns how many letters were filed."""
        page = self.open(f"/settlements?id={self.ids['settlement'][key]}")
        done = self.send(page.form('/settlements/update'), button='Abschließen und PDFs ablegen')
        return int(re.search(r'(\d+)', done.flash[0]).group(1))
