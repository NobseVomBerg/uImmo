# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Pages under *Buchungen*: bank transactions with suggestions, the journal, the statement import, the rules.

``/transactions``          bank transactions; the selected one shows its suggestions and the booking editor, and those that
                           are ticked are booked, changed or opened again in one go (:mod:`uimmo.bulk`)
``/transactions/journal``  bookings (what the money was for), with manual entries and sums per cost type
``/transactions/import``   upload a statement, look at the preview, confirm
``/transactions/rules``    rules that drive the suggestions, written by hand or learned
"""
import json
import secrets
import time
from collections import Counter
from urllib.parse import parse_qs, urlencode, urlsplit

from .. import banking, bulk, contacts, files, importers, lease_of, leases, money, payees, properties, suggest, tenant_payments
from ..choices import COST_KINDS, TRANSACTION_STATUS
from ..errors import NotFound, ValidationError
from ..i18n import t
from ..util import clean_iban, fmt_date, fmt_iban, natural, to_date, valid_iban
from . import blocks, forms, layout, pages_tenancies
from .html import Safe, join, tag
from .http import MAX_UPLOAD_BYTES, Request, redirect, route
from .http import json as json_response

STATEMENT_FILES = '.xml,.zip,.csv,.txt'
MAX_STATEMENT_FILES = 24            # statements one upload may hold; a year of monthly statements for two accounts
SUBMENU = [('list', '/transactions', 'Kontobewegungen'), ('journal', '/transactions/journal', 'Journal'),
           ('year', '/transactions/year', 'Jahresübersicht'),
           ('import', '/transactions/import', 'Import'), ('rules', '/transactions/rules', 'Regeln')]
STATUS_FILTER = {'': 'alle', 'open': 'offen', 'booked': 'gebucht', 'ignored': 'ignoriert'}
MAX_ROWS = 2000                     # of the list on one page; each open one gets its suggestion worked out
NO_LEASE = 'none'                   # the choice "ohne Mietvertrag": nothing chosen means that the app finds the lease
STAGE_HOURS = 24


def _cost_options(db) -> list:
    return [(row['ID'], f"{row['Name']} ({COST_KINDS[row['Kind']][0]})") for row in banking.cost_types(db)]


def _select(name: str, options: list, value, label: str, empty: str = '–', **more) -> Safe:
    items = [tag('option', empty, value='')] if empty is not None else []
    items += [tag('option', text, value=key, selected=value is not None and str(key) == str(value))
              for key, text in options]
    return tag('select', items, name=name, aria_label=t(label), **more)


def _lease_options(db) -> list:
    return [(NO_LEASE, t('ohne Mietvertrag'))] + leases.options(db)


def _about_leases(db, typed: list, stored: list) -> tuple:
    """What there is to say about the leases and months the app has entered, and where it found none: ``(sentence, 'success' or 'warn')``."""
    found, lacking = [], []
    for line, row in zip(typed, stored):
        added = row['PeriodFrom'] if not line.get('PeriodFrom') else None
        if row['NoLease'] or row['CostTypeCode'] not in lease_of.TENANCY or line.get('LeaseID') and not added:
            continue
        if row['LeaseID']:
            found.append(leases.label(db, leases.get(db, row['LeaseID'])) + (f' ({tenant_payments.short(added)})' if added else ''))
        elif row['PropertyID'] and leases.list_all(db, property_ids=properties.scope_ids(db, row['PropertyID'])):
            lacking.append(row['Abbreviation'])
    said = [f"{t('Mietvertrag')}: {', '.join(dict.fromkeys(found))}."] if found else []
    said += [t('Ohne Mietvertrag, denn {place} hat zu dieser Zeit keinen.').format(place=place) for place in dict.fromkeys(lacking)]
    return ' '.join(said), 'warn' if lacking else 'success'


def _scope(req: Request):
    selected = req.property_filter()
    return properties.scope_ids(req.db, selected) if selected else None


# ── bank transactions ────────────────────────────────────────────────────────

def _filters(req: Request):
    accounts = banking.account_options(req.db)
    account = req.choice('account', {''} | {str(a[0]) for a in accounts}, page='/transactions')
    status = req.choice('status', STATUS_FILTER, page='/transactions')
    return int(account) if account else None, status


def menu2(req: Request, active: str, extra=None) -> Safe:
    return join([layout.submenu(SUBMENU, active), ' ', extra])


def _list_filters(req: Request, account, status) -> Safe:
    accounts = banking.account_options(req.db)
    keep = [tag('input', type='hidden', name=n, value=v[-1]) for n, v in req.query.items() if n not in ('account', 'id')]
    account_form = tag('form', keep, tag('select', [tag('option', t('alle Konten'), value='')] + [
        tag('option', label, value=key, selected=key == account) for key, label in accounts],
        name='account', data_autosubmit=True, aria_label=t('Konto')), method='get', action=req.view)
    pills = [tag('a', t(label), href=req.url(status=key, id=None), cls='pill active' if key == status else 'pill')
             for key, label in STATUS_FILTER.items()]
    return join([account_form, pills, layout.property_select(req), layout.search_box(req)])


def _order(req: Request) -> layout.Sorting:
    return layout.Sorting(req, {
        'Datum': (lambda r: r['BookingDate'], True), 'Gegenseite': lambda r: r['CounterpartyName'],
        'Verwendungszweck': lambda r: r['Purpose'], 'Betrag': (lambda r: r['AmountCents'], True),
        # what is still to do first, then by what it was booked as
        'Zuordnung': lambda r: f"{'open booked ignored'.split().index(r['Status'])} {r['CostTypes'] or ''}"}, '-Datum')


def _listed(req: Request, search: str) -> list:
    """The movements of the list on the page: its filters, its search, its order. The page may show the first of them only."""
    account, status = _filters(req)
    return _order(req).apply(banking.transactions(req.db, account, status, req.period(), _scope(req), search))


def _clip(count: int):
    """The documents of a payment in a list: a paper clip and, when there are several, how many. Which ones, says its page."""
    if not count:
        return ''
    said = t('1 Dokument') if count == 1 else t('{count} Dokumente').format(count=count)
    return tag('span', '📎' if count == 1 else f'📎 {count}', title=said, cls='nowrap')


def _best_ways(req: Request, rows: list) -> dict:
    """The best suggestion for the open movements of a list: ``{transaction ID: Suggestion or None}``."""
    waiting = [tx for tx in rows if tx['Status'] == 'open']
    ctx = suggest.Context(req.db) if waiting else None
    return {tx['ID']: next(iter(suggest.suggest(req.db, tx, ctx)), None) for tx in waiting}


def _transaction_rows(req: Request, rows: list, ways: dict, selected, ticked) -> list:
    out, write = [], layout.need_write(req)
    names_of = {prop['ID']: prop['Abbreviation'] for prop in properties.tree(req.db)}
    for tx in rows:
        way, amount = ways.get(tx['ID']), money.fmt(tx['AmountCents'])
        if tx['Status'] == 'booked':
            state = tx['CostTypes'] or ''
        elif way:
            state = layout.badge(f'{way.score} %', 'green' if way.safe else 'orange') + way.title
        else:
            state = tag('span', t('offen') if tx['Status'] == 'open' else t('ignoriert'), cls='muted')
        places = (tx['Places'] or '').split(',') if way is None else dict.fromkeys(names_of.get(line['PropertyID'], '') for line in way.lines)
        can_tick = write and tx['Status'] != 'ignored'
        said = f"{fmt_date(tx['BookingDate'])} {tx['CounterpartyName']} {amount} {t('auswählen')}"
        out.append(layout.row([
            *([(layout.tick('tx', tx['ID'], said, tx['ID'] in ticked) if can_tick else '', 'tickCell')] if write else []),
            (layout.row_link(fmt_date(tx['BookingDate']), req.url(id=tx['ID'])), 'nowrap'), tx['CounterpartyName'], tx['Purpose'],
            (tag('span', amount, cls='errorColor' if tx['AmountCents'] < 0 else None), 'num'), state,
            ', '.join(filter(None, places)), _clip(tx['DocumentCount'])],
            req.url(id=tx['ID']), tx['ID'] == selected, {'open': 'row-open', 'booked': 'row-ok'}.get(tx['Status'], 'inactive'),
            tx['AmountCents'] if can_tick else None))
    return out


# ── several at once ──────────────────────────────────────────────────────────

def _counted(counts: dict) -> str:
    """What there is how often, the most first: "24 × Miete, 12 × Hausgeld (WEG)"."""
    return ', '.join(f'{count} × {t(name)}' for name, count in sorted(counts.items(), key=lambda entry: (-entry[1], natural(entry[0]))))


def _safe_button(req: Request, rows: list, ways: dict):
    """Books all safe suggestions of the list, also of the rows the page leaves out. The question before it says what that
    would be now: nobody finds out afterwards that a year of house money went to administration."""
    waiting = sum(1 for tx in rows if tx['Status'] == 'open')
    if not waiting or not layout.need_write(req):
        return None
    kinds = Counter(way.kinds for way in ways.values() if way and way.safe)
    question = [t('Alle offenen Bewegungen dieser Liste buchen, deren bester Vorschlag mindestens {score} % erreicht?').format(score=suggest.SAFE_SCORE)]
    if kinds:
        question.append((t('Zurzeit ist das') if waiting <= len(ways) else t('Unter den ersten {count} offenen ist das zurzeit').format(
            count=len(ways))) + f': {_counted(kinds)}.')
    elif waiting <= len(ways):
        question.append(t('Zurzeit ist kein Vorschlag sicher genug.'))
    return layout.post_button('Sichere Vorschläge buchen', '/transactions/book-safe', {'back': req.url(id=None)}, 'green', ' '.join(question))


def _selection_bar(req: Request, rows: list, chosen: dict) -> Safe:
    """What the ticked rows are to become. Each button works on its own kind of rows and is there while the list has some."""
    there, controls = {tx['Status'] for tx in rows}, []
    if 'open' in there:
        controls.append(layout.button('Auswahl buchen', small=True, name='do', value='book', title=t(
            'Angekreuzte offene Kontobewegungen auf diese Kostenart buchen')))
    if 'booked' in there:
        controls += [layout.button('Auswahl ändern', 'blue', small=True, name='do', value='change', title=t(
                         'Angekreuzte Buchungen auf diese Kostenart, dieses Objekt oder beides ändern')),
                     layout.button('Buchungen aufheben', 'orange', small=True, name='do', value='reopen', title=t(
                         'Angekreuzte Buchungen aufheben, die Kontobewegungen sind danach wieder offen'),
                         data_confirm=t('Die Buchungen aller angekreuzten Kontobewegungen aufheben? Ihre Zeiträume, Texte und '
                                        'Aufteilungen gehen dabei verloren.'))]
    # what is ticked is said last: the text grows, and the buttons must not move under the mouse
    return tag('div', _select('cost_type', _cost_options(req.db), chosen.get('cost_type'), 'Kostenart für die Auswahl', t('Kostenart wählen')),
               _select('property', properties.options(req.db), chosen.get('property'), 'Objekt für die Auswahl', t('Objekt je nach Zahlung')),
               controls, tag('span', data_picked=True), cls='rowWithObjects pickBar')


#: why a ticked row was left alone, and what can be done about it
_LEFT = {bulk.OPEN: 'noch offen', bulk.BOOKED: 'schon gebucht', bulk.IGNORED: 'ignoriert', bulk.SAME: 'schon so gebucht',
         bulk.UNCLEAR: 'Mietvertrag unklar',
         bulk.SPLIT: 'in mehreren Zeilen gebucht', bulk.LEASE: 'zu einem Mietvertrag gebucht', bulk.TENANT: 'Zahlung von Mietern',
         bulk.NOTHING: 'ohne Betrag'}
_WAY_ON = {bulk.OPEN: 'Offene bucht „Auswahl buchen“.', bulk.BOOKED: 'Gebuchtes ändert „Auswahl ändern“.',
           bulk.SPLIT: 'Aufgeteiltes bitte einzeln ändern.', bulk.LEASE: 'Was zu einem Mietvertrag gehört, bitte einzeln ändern.',
           bulk.TENANT: 'Zahlungen von Mietern bitte beim Mietvertrag buchen, dort bekommen sie ihren Monat.',
           bulk.UNCLEAR: 'Wo mehrere Mietverträge passen, bitte einzeln buchen und dort den Mietvertrag wählen.'}


def _left_alone(done: bulk.Done, action: str) -> str:
    said = [_counted({_LEFT[reason]: count for reason, count in done.left.items()})]
    said += [t(_WAY_ON[reason]) for reason in _WAY_ON if reason in done.left and action != 'reopen']
    return f"{said[0]}. {' '.join(said[1:])}".strip()


def _what_was_done(db, done: bulk.Done, action: str, chosen: dict) -> str:
    one, more = {'book': ('1 Kontobewegung gebucht auf', '{count} Kontobewegungen gebucht auf'), 'reopen': ('1 Buchung aufgehoben.', '{count} Buchungen aufgehoben.'),
                 'change': ('1 Buchung geändert auf', '{count} Buchungen geändert auf')}[action]
    text = t(one) if done.count == 1 else t(more).format(count=done.count)
    if action == 'reopen':
        return text
    kind, place = db.get('CostTypes', chosen['cost_type']), db.get('Properties', chosen['property'])
    text += ' ' + ', '.join(([f"„{kind['Name']}“"] if kind else []) + ([f"{t('Objekt')} {place['Abbreviation']}"] if place else []))
    places = _counted({db.get('Properties', found)['Abbreviation'] if found else 'ohne Objekt': count for found, count in done.places.items()})
    found = f" {t('Mietvertrag')}: {_counted(done.leases)}." if done.leases else ''
    if action == 'book':
        return (f'{text}.' if place else f'{text} ({places}).') + found
    text += f" ({t('vorher')} {_counted(done.before)})." if kind else '.'
    return (f"{text} {t('Objekt ergänzt')}: {places}." if places else text) + found


@route('POST', '/transactions/selection')
def selection(req: Request):
    """Book the ticked movements of the list, change their bookings or take those back. What the button does not work on stays
    ticked, and the choice stays with it: the next button does the rest."""
    ticked, action = req.f_ids('tx'), req.f('do') if req.f('do') in ('change', 'reopen') else 'book'
    chosen = {'cost_type': req.f_id('cost_type'), 'property': req.f_id('property')}
    try:
        if action == 'reopen':
            done = bulk.reopen(req.db, ticked)
        else:
            done = (bulk.change if action == 'change' else bulk.book)(req.db, ticked, chosen['cost_type'], chosen['property'])
        if not done.count:
            raise ValidationError(f"{t('Nichts gebucht') if action == 'book' else t('Nichts geändert')}: {_left_alone(done, action)}")
    except ValidationError as error:
        # the list again with its ticks: nobody looks for sixty payments twice
        req.flash(error.message, 'error')
        status = 400
    else:
        said, ticked, status = _what_was_done(req.db, done, action, chosen), done.rest, 200
        req.flash(f"{said}\n{t('Nicht dabei')}: {_left_alone(done, action)}" if done.left else said, 'warn' if done.left else 'success')
        if not done.rest:
            return redirect(req.back('/transactions'))
    req.query = parse_qs(urlsplit(req.back('/transactions')).query, keep_blank_values=True)
    return _transactions_page(req, req.q_id(), None, status, ticked, chosen)


def _same_payee(db, tx):
    """How the other payments of this payee are booked, and the way to all of them - to do the same with them in one go."""
    others = banking.same_payee(db, tx)
    if not others:
        return None
    search = urlencode({'search': tx['CounterpartyIBAN'] or tx['CounterpartyName'], 'year': 'all', 'status': '', 'account': '', 'property': ''})
    said = _counted({{'open': 'offen', 'ignored': 'ignoriert'}.get(name, name): count for name, count in others.items()})
    return [said, ' – ', tag('a', t('alle zeigen'), href=f'/transactions?{search}', aria_label=t('Alle Kontobewegungen dieser Gegenseite zeigen'))]


def _details_box(req: Request, tx) -> Safe:
    facts = [('Datum', fmt_date(tx['BookingDate'])), ('Konto', tx['AccountName']),
             ('Betrag', money.fmt(tx['AmountCents'])), ('Gegenseite', tx['CounterpartyName']),
             ('IBAN', fmt_iban(tx['CounterpartyIBAN'])), ('Verwendungszweck', tx['Purpose']),
             ('Wertstellung', fmt_date(tx['ValueDate'])), ('Mandat', tx['MandateRef']),
             ('Gläubiger-ID', tx['CreditorID']), ('Status', TRANSACTION_STATUS[tx['Status']]),
             ('Notiz', tx['Notes']), ('Dieselbe Gegenseite', _same_payee(req.db, tx))]
    table = tag('table', [tag('tr', tag('td', t(label)), tag('td', value)) for label, value in facts if value],
                cls='plainTable')
    back = req.url()
    buttons = []
    if layout.need_write(req):
        if tx['Status'] != 'open':
            buttons.append(layout.post_button('Buchung aufheben', '/transactions/unbook', {'id': tx['ID'], 'back': back},
                                              'orange', t('Die Buchung dieser Kontobewegung aufheben?')))
        if tx['Status'] != 'ignored':
            buttons.append(layout.post_button('Ignorieren', '/transactions/ignore', {'id': tx['ID'], 'back': back},
                                              'gray', t('Diese Kontobewegung als nicht relevant markieren?')))
    return layout.box(table, tag('div', buttons, cls='rowWithObjects'), title='Kontobewegung')


def _line_text(req: Request, line) -> list:
    prop = req.db.get('Properties', line['PropertyID']) if line.get('PropertyID') else None
    period = ''
    if line.get('PeriodFrom'):
        period = fmt_date(line['PeriodFrom']) + (' – ' + fmt_date(line['PeriodTo']) if line.get('PeriodTo') else '')
    return [line.get('CostTypeName') or req.db.get('CostTypes', line['CostTypeID'])['Name'],
            prop['Abbreviation'] if prop else '', period, (money.fmt(line['AmountCents']), 'num')]


def _line_fields(line) -> Safe:
    return forms.hidden(amount=money.form_value(line['AmountCents']), cost_type=line['CostTypeID'],
                        property=line.get('PropertyID') or '', lease=line.get('LeaseID') or '',
                        contact=line.get('ContactID') or '', period_from=line.get('PeriodFrom') or '',
                        period_to=line.get('PeriodTo') or '', text=line.get('Text') or '',
                        labor=money.form_value(line['LaborCents']) if line.get('LaborCents') else '',
                        vat=money.form_value(line['VatCents']) if line.get('VatCents') else '')


def _others_of_these_tenants(req: Request, ctx: suggest.Context, found: list):
    """What tenants pay is best looked at together with everything else they have paid: the way there."""
    best = next((item for item in found if item.kind == 'lease'), None)
    story = pages_tenancies.Story(req.db, best.lines[0]['LeaseID'], ctx) if best else None
    if story is None or len(story.rows) < 2:
        return None
    return tag('div', tag('span', t('Von diesen Mietern'), ': ', story.said), pages_tenancies.open_link(req, story), cls='rowWithObjects')


def _suggestions_box(req: Request, tx, found: list, ctx: suggest.Context) -> Safe:
    if not found:
        return layout.box(layout.hint(t('Zu dieser Kontobewegung gibt es keinen Vorschlag. Bitte unten von Hand buchen; '
                                        'die Zuordnung wird für das nächste Mal gemerkt.')), title='Vorschläge')
    cards = []
    for item in found:
        lines = [layout.row(_line_text(req, line)) for line in item.lines]
        wanted = suggest.wants(ctx, item) if layout.need_write(req) else ''
        actions = [layout.link_button(f'{wanted} wählen', req.url(use=item.key), small=True) if wanted else
                   tag('a', t('Im Editor ändern'), href=req.url(use=item.key), cls='pill')]
        if layout.need_write(req) and not wanted:
            actions.insert(0, tag('form', forms.hidden(id=tx['ID'], back=req.url(use=None), learn='1',
                                                       document=item.document_id or ''),
                                  [_line_fields(line) for line in item.lines],
                                  layout.button('Übernehmen', 'green' if item.safe else 'blue', small=True),
                                  method='post', action='/transactions/book'))
        cards.append(tag('div', tag('h3', layout.badge(f'{item.score} %', 'green' if item.safe else 'orange'), item.title),
                         tag('div', ' · '.join(item.reasons), cls='hint'),
                         layout.table(['Kostenart', 'Objekt', 'Zeitraum', ('Betrag', 'num')], lines, cls='plainTable'),
                         tag('div', actions, cls='rowWithObjects'),
                         cls='suggestion safe' if item.safe else 'suggestion'))
    return layout.box(cards, _others_of_these_tenants(req, ctx, found), title='Vorschläge')


def _editor_box(req: Request, tx, lines: list, ask: str = '', ask_line: int = 1) -> Safe:
    """``ask``: what is still to be chosen in line ``ask_line``, ``'property'`` or ``'lease'``."""
    db = req.db
    cost_options = _cost_options(db)
    property_options = properties.options(db)
    lease_options = _lease_options(db)
    rows = []
    for line in lines:
        rows.append(tag('tr',
                        tag('td', tag('input', name='amount',
                                      value=line['Typed'] if 'Typed' in line else money.form_value(line['AmountCents']),
                                      inputmode='decimal', autocomplete='off', aria_label=t('Betrag')), cls='colAmount'),
                        tag('td', _select('cost_type', cost_options, line.get('CostTypeID'), 'Kostenart')),
                        tag('td', _select('property', property_options, line.get('PropertyID'), 'Objekt',
                                          autofocus=ask == 'property' and len(rows) + 1 == ask_line)),
                        tag('td', _select('lease', lease_options, NO_LEASE if line.get('NoLease') else line.get('LeaseID'), 'Mietvertrag',
                                          autofocus=ask == 'lease' and len(rows) + 1 == ask_line)),
                        tag('td', tag('input', type='date', name='period_from', value=line.get('PeriodFrom') or '',
                                      title=t('Zeitraum von'), aria_label=t('Zeitraum von')),
                            tag('input', type='date', name='period_to', value=line.get('PeriodTo') or '',
                                title=t('Zeitraum bis'), aria_label=t('Zeitraum bis')), cls='colDate'),
                        tag('td', tag('input', name='text', value=line.get('Text') or '', maxlength=300, aria_label=t('Text')),
                            tag('input', name='labor', value=line['TypedLabor'] if 'TypedLabor' in line
                                else money.form_value(line['LaborCents']) if line.get('LaborCents') else '', placeholder=t('Lohnanteil'), inputmode='decimal',
                                title=t('Darin enthaltene Arbeitskosten (§ 35a EStG)'), aria_label=t('Lohnanteil')),
                            tag('input', name='vat', value=line['TypedVat'] if 'TypedVat' in line
                                else money.form_value(line['VatCents']) if line.get('VatCents') else '', placeholder=t('MwSt'),
                                title=t('Darin enthaltene MwSt, als Betrag oder Steuersatz (19 %)'), aria_label=t('MwSt')),
                            tag('input', type='hidden', name='contact', value=line.get('ContactID') or '')),
                        tag('td', tag('button', '✖', type='button', cls='action-icon', data_remove_line=True,
                                      title=t('Zeile entfernen'), aria_label=t('Zeile entfernen')))))
    table = tag('table', tag('thead', tag('tr', [tag('th', t(h)) for h in (
        'Betrag', 'Kostenart', 'Objekt', 'Mietvertrag', 'Zeitraum', 'Text / Lohnanteil / MwSt', '')])), tag('tbody', rows),
        cls='splitTable')
    controls = [tag('button', t('Zeile hinzufügen'), type='button', data_add_line=True), tag('span', data_rest=True)]
    if layout.need_write(req):
        controls += [tag('label', tag('input', type='checkbox', name='learn', value='1', checked=True), ' ',
                         t('Zuordnung merken')), layout.button('Buchen'),
                     layout.button('Zum Jahreswechsel teilen', 'gray', small=True, formaction='/transactions/split-year')]
    # the script looks for the lines, the button and the rest inside the element it is told: the whole form
    return layout.box(tag('form', forms.hidden(id=tx['ID'], back=req.url(use=None)), table,
                          tag('div', controls, cls='rowWithObjects'),
                          layout.hint(t('Der Zeitraum sagt, wofür die Zahlung ist (etwa das Abrechnungsjahr). Ohne '
                                        'Zeitraum zählt das Buchungsdatum. Reicht er über den Jahreswechsel, verteilt '
                                        '„Zum Jahreswechsel teilen“ die Zeile nach Tagen auf die Jahre.')),
                          layout.hint(t('Den Mietvertrag trägt uImmo bei Zahlungen von Mietern selbst ein und fragt, wenn mehrere passen. '
                                        'Bei Kosten bleibt er leer.')),
                          method='post', action='/transactions/book', data_split_editor=True,
                          data_total=tx['AmountCents']),
                      title='Buchen' if tx['Status'] == 'open' else 'Buchung ändern')


def _documents_boxes(req: Request, entity_type: str, entity_id: int) -> list:
    """The documents of a payment, and those that could belong to it."""
    back = req.url() + '#documents'
    return [blocks.documents(req, entity_type, entity_id, back), blocks.document_picker(req, entity_type, entity_id, back)]


@route('GET', '/transactions')
def page(req: Request):
    return _transactions_page(req, req.q_id())


def _transactions_page(req: Request, selected=None, typed: list = None, http_status: int = 200, ticked=(), chosen: dict = None,
                       unclear: int = 0):
    """``typed``: the lines of a booking that was refused, to go on with; ``unclear``: the one of them that needs a lease. ``ticked`` and
    ``chosen``: the same for a selection."""
    db, write = req.db, layout.need_write(req)
    account, status = _filters(req)
    rows = _listed(req, req.q('search'))
    tx = None
    if selected:
        try:
            tx = banking.get_transaction(db, selected)
        except NotFound:
            selected = None
    open_count = sum(1 for r in rows if r['Status'] == 'open')
    total = sum(r['AmountCents'] for r in rows)
    summary = tag('p', f"{len(rows)} {t('Bewegungen')}, {open_count} {t('offen')}, {t('Summe')} {money.fmt(total)}",
                  cls='hint')
    shown = rows[:MAX_ROWS]
    ways, can_tick = _best_ways(req, shown), write and any(row['Status'] != 'ignored' for row in shown)
    table = layout.table([*([(layout.tick_all() if can_tick else '', 'tickCell')] if write else []), 'Datum', 'Gegenseite', 'Verwendungszweck',
                          ('Betrag', 'num'), 'Zuordnung', 'Objekt', ''], _transaction_rows(req, shown, ways, selected, ticked),
                         cls='listTable compact movementList' + (' withTicks' if write else ''),
                         empty='Keine Kontobewegungen im gewählten Zeitraum.', sorting=_order(req))
    if can_tick:
        table = tag('form', forms.hidden(back=req.url(use=None)), _selection_bar(req, shown, chosen or {}), table, method='post',
                    action='/transactions/selection', data_keep_ticks=f"{req.client['ID']}{req.url(id=None, use=None)}")
    left = [tag('div', summary, _safe_button(req, rows, ways), cls='rowWithObjects'), layout.cut_note(shown, len(rows)), table]
    if tx is None:
        right = [layout.box(layout.hint(t('Wähle links eine Kontobewegung. Offene Bewegungen zeigen ihren besten '
                                          'Vorschlag; grün heißt: sicher genug zum Buchen ohne Nachsehen.')),
                            layout.hint(t('Mehrere auf einmal: links ankreuzen und darüber sagen, was es ist. Mit gedrückter '
                                          'Umschalttaste kreuzt ein Klick alle Zeilen dazwischen an.')) if can_tick else None,
                            layout.link_button('Bisherige Importe', '/transactions/import', 'gray', small=True),
                            title='Kontobewegung')]
    else:
        ctx = suggest.Context(db) if tx['Status'] == 'open' else None
        found = suggest.suggest(db, tx, ctx) if ctx else []
        lines = banking.bookings_of(db, tx['ID'])
        chosen = next((s for s in found if s.key == req.q('use')), None)
        if chosen:
            lines = chosen.lines
        if not lines:
            lines = found[0].lines if found and found[0].safe else [
                {'AmountCents': tx['AmountCents'], 'CostTypeID': None, 'Text': tx['Purpose'][:120]}]
        lines = typed or lines
        right = [_details_box(req, tx)]
        if tx['Status'] == 'open':
            right.append(_suggestions_box(req, tx, found, ctx))
        if tx['Status'] != 'ignored':
            wanted = suggest.wants(ctx, chosen) if chosen else ''
            right.append(_editor_box(req, tx, lines, 'lease' if unclear or wanted == 'Mietvertrag' else 'property' if wanted else '', unclear or 1))
        right += _documents_boxes(req, 'Transaction', tx['ID'])
    right.append(statement_zone(req))                   # always there, below whatever the movement shows
    return layout.page(req, 'transactions', layout.two_columns(left, right, even=True), 'Buchungen',
                       menu2(req, 'list', _list_filters(req, account, status)), period=True, status=http_status)


def _typed_lines(req: Request) -> list:
    """The lines of a refused form as they were typed, readable or not, for the editor."""
    names = ('amount', 'cost_type', 'property', 'lease', 'contact', 'period_from', 'period_to', 'text', 'labor', 'vat')
    columns = [req.f_all(name) for name in names]
    columns[-1] = columns[-1] or [''] * len(columns[0])         # a page that was open before there was a field for it
    if len({len(values) for values in columns}) != 1:
        return []
    return [{'Typed': cell['amount'], 'CostTypeID': cell['cost_type'], 'PropertyID': cell['property'], 'LeaseID': cell['lease'],
             'ContactID': cell['contact'], 'PeriodFrom': cell['period_from'], 'PeriodTo': cell['period_to'],
             'Text': cell['text'], 'TypedLabor': cell['labor'], 'TypedVat': cell['vat']} for cell in (dict(zip(names, row)) for row in zip(*columns))]


def _form_lines(req: Request) -> list:
    """Booking lines of a submitted form. Rows without amount and cost type are skipped."""
    columns = {name: req.f_all(name) for name in ('amount', 'cost_type', 'property', 'lease', 'contact',
                                                  'period_from', 'period_to', 'text', 'labor', 'vat')}
    count = len(columns['amount'])
    columns['vat'] = columns['vat'] or [''] * count
    if any(len(values) != count for values in columns.values()):
        raise ValidationError('Die Buchungszeilen sind unvollständig angekommen. Bitte die Seite neu laden.')

    def number(text):
        return int(text) if text.isascii() and text.isdigit() else None

    lines = []
    for index in range(count):
        cell = {name: values[index] for name, values in columns.items()}
        if not cell['amount'] and not cell['cost_type']:
            continue
        try:
            amount = money.parse(cell['amount'])
            labor = money.parse(cell['labor']) if cell['labor'] else 0
        except ValueError:
            raise ValidationError(f'Zeile {index + 1}: Der Betrag ist nicht lesbar.') from None
        try:
            vat = money.parse_tax(cell['vat'], amount) if cell['vat'] else 0
        except ValueError:
            raise ValidationError(f'Zeile {index + 1}: Die MwSt bitte als Betrag oder Steuersatz angeben, zum Beispiel 19 %.') from None
        for name in ('period_from', 'period_to'):
            if cell[name] and to_date(cell[name]) is None:
                raise ValidationError(f'Zeile {index + 1}: Das Datum des Zeitraums ist ungültig.')
        lines.append({'AmountCents': amount, 'CostTypeID': number(cell['cost_type']), 'PropertyID': number(cell['property']),
                      'LeaseID': number(cell['lease']), 'NoLease': int(cell['lease'] == NO_LEASE), 'ContactID': number(cell['contact']),
                      'PeriodFrom': cell['period_from'] or None, 'PeriodTo': cell['period_to'] or None,
                      'Text': cell['text'], 'LaborCents': abs(labor), 'VatCents': vat})
    return lines


@route('POST', '/transactions/book')
def book(req: Request):
    tx_id = req.f_id()
    listed = _listed(req, _search_of(req))                      # before booking: the list the user looks at
    was_booked = banking.get_transaction(req.db, tx_id)['Status'] == 'booked'
    try:
        lines = _form_lines(req)
        banking.book(req.db, tx_id, lines, source='manual', learn=req.f('learn') == '1',
                     document_id=req.f_id('document'))
    except ValidationError as error:
        typed = _typed_lines(req)
        if not typed:
            raise
        # the page again with what was typed: nobody enters five lines twice because of a cent
        req.flash(error.message, 'error')
        req.query = parse_qs(urlsplit(req.back('/transactions')).query, keep_blank_values=True)
        return _transactions_page(req, tx_id, typed, 400, unclear=error.number if isinstance(error, lease_of.Unclear) else 0)
    said, kind = _about_leases(req.db, lines, banking.bookings_of(req.db, tx_id))
    req.flash(f"{t('Geändert.') if was_booked else t('Gebucht.')} {said}".strip(), kind)
    return redirect(req.back('/transactions') if was_booked else _next_open(req, tx_id, listed))


@route('POST', '/transactions/split-year')
def split_year(req: Request):
    """The lines of the editor again, those that cross the turn of a year split by days. Nothing is stored."""
    tx_id = req.f_id()
    try:
        before = _form_lines(req)
        lines = [part for line in before for part in banking.split_by_year(line)]
    except ValidationError as error:
        lines = _typed_lines(req)
        if not lines:
            raise
        req.flash(error.message, 'error')
    else:
        if len(lines) > len(before):
            req.flash(t('Nach Tagen geteilt. Nennt die Rechnung andere Beträge, bitte ändern. Gebucht wird erst mit „Buchen“.'), 'info')
        else:
            req.flash(t('Keine Zeile hat einen Zeitraum, der über den Jahreswechsel reicht. Bitte „Zeitraum von“ und '
                        '„Zeitraum bis“ eintragen.'), 'warn')
    req.query = parse_qs(urlsplit(req.back('/transactions')).query, keep_blank_values=True)
    return _transactions_page(req, tx_id, lines)


def _search_of(req: Request) -> str:
    """The search of the list a form was sent from; it stands in the address the form goes back to."""
    return (parse_qs(urlsplit(req.back('/transactions')).query).get('search') or [''])[-1].strip()


def _next_open(req: Request, tx_id, listed: list) -> str:
    """After booking, go on to the next open transaction below the booked one in the list the user came
    from - in its order and with its search - or, at the end, to the first one still open."""
    back = req.back('/transactions')
    if not back.startswith('/transactions'):
        return back
    place = next((index for index, row in enumerate(listed) if row['ID'] == tx_id), -1)
    row = next((r for r in listed[place + 1:] + listed[:max(place, 0)] if r['Status'] == 'open' and r['ID'] != tx_id), None)
    if row is None:
        return back
    address = urlsplit(back)
    query = {name: values[-1] for name, values in parse_qs(address.query).items() if name not in ('use', 'id')}
    return f"{address.path}?{urlencode({**query, 'id': row['ID']})}"


@route('POST', '/transactions/unbook')
def unbook(req: Request):
    banking.unbook(req.db, req.f_id())
    req.flash(t('Die Buchung ist aufgehoben.'))
    return redirect(req.back('/transactions'))


@route('POST', '/transactions/ignore')
def ignore(req: Request):
    banking.ignore(req.db, req.f_id())
    req.flash(t('Als nicht relevant markiert.'))
    return redirect(req.back('/transactions'))


@route('POST', '/transactions/book-safe')
def book_safe(req: Request):
    account, _status = _filters(req)
    # exactly the list the button stands above, its search included; oldest first: later ones learn from them
    rows = banking.transactions(req.db, account, 'open', req.period(), _scope(req), _search_of(req))
    result = suggest.book_safe(req.db, [r['ID'] for r in reversed(rows)])
    kinds = f" ({_counted(result['Kinds'])})" if result['Kinds'] else ''
    req.flash(f"{result['Booked']} {t('Bewegungen gebucht')}{kinds}, {result['Skipped']} {t('brauchen einen Blick')}.",
              'success' if result['Booked'] else 'info')
    return redirect(req.back('/transactions'))


# ── journal ──────────────────────────────────────────────────────────────────

def _booking_fields(db) -> list:
    return [
        forms.Field('BookingDate', 'Datum', 'date', True),
        forms.Field('AmountCents', 'Betrag', 'money', True, help='Einnahmen positiv, Ausgaben mit Minus.'),
        forms.Field('CostTypeID', 'Kostenart', 'select', True, _cost_options(db)),
        forms.Field('PropertyID', 'Objekt', 'select', choices=properties.options(db)),
        forms.Field('LeaseID', 'Mietvertrag', 'select', choices=_lease_options(db),
                    help='Bei Zahlungen von Mietern trägt uImmo ihn selbst ein und fragt, wenn mehrere passen.'),
        forms.Field('ContactID', 'Kontakt', 'select', choices=contacts.options(db)),
        forms.Field('Text', 'Text', max_length=300),
        forms.Field('PeriodFrom', 'Zeitraum von', 'date'),
        forms.Field('PeriodTo', 'Zeitraum bis', 'date'),
        forms.Field('LaborCents', 'Lohnanteil', 'money', help='Darin enthaltene Arbeitskosten (§ 35a EStG).'),
        forms.vat_field(),
    ]


def _lease_filter(req: Request, lease_id):
    """Says that the journal shows one lease only (the way there is a button on the lease), and leads back to all."""
    if not lease_id or req.db.get('Leases', lease_id) is None:
        return None
    return tag('p', t('Nur Buchungen zum Mietvertrag'), ' ',
               tag('a', leases.label(req.db, leases.get(req.db, lease_id)), href=f'/leases?id={lease_id}'), '. ',
               tag('a', t('Alle Buchungen zeigen'), href=req.url(lease=None, id=None)), cls='warnColor')


def _journal_page(req: Request, selected=None, values=None, errors=None, status: int = 200):
    db = req.db
    period = req.period()
    cost_options = _cost_options(db)
    cost_type = req.choice('cost_type', {''} | {str(c[0]) for c in cost_options})
    basis = req.choice('basis', ('period', 'date'), 'period')
    lease_id = req.q_id('lease')
    rows = banking.journal(db, period, _scope(req), int(cost_type) if cost_type else None, lease_id, basis == 'period')
    order = layout.Sorting(req, {
        'Datum': (lambda b: b['BookingDate'], True), 'Objekt': lambda b: b['Abbreviation'],
        'Kostenart': lambda b: b['CostTypeName'], 'Text': lambda b: b['Text'] or b['CounterpartyName'],
        'Zeitraum': (lambda b: b['PeriodFrom'], True), 'Betrag': (lambda b: b['AmountCents'], True)}, '-Datum')
    lines, income, expense = [], 0, 0
    for b in order.apply(rows):
        if b['Kind'] == 'income':
            income += b['AmountCents']
        elif b['Kind'] == 'expense':
            expense += b['AmountCents']
        span = fmt_date(b['PeriodFrom']) + (' – ' + fmt_date(b['PeriodTo']) if b['PeriodTo'] else '') if b['PeriodFrom'] else ''
        target = f"/transactions?id={b['TransactionID']}" if b['TransactionID'] else req.url(id=b['ID'])
        lines.append(layout.row([(layout.row_link(fmt_date(b['BookingDate']), target), 'nowrap'), b['Abbreviation'] or '',
                                 b['CostTypeName'], b['Text'] or b['CounterpartyName'] or '', (span, 'nowrap'),
                                 (tag('span', money.fmt(b['AmountCents']), cls='errorColor' if b['AmountCents'] < 0 else None), 'num'),
                                 ['🏦' if b['TransactionID'] else '✍', ' ', _clip(b['DocumentCount'])]], target, b['ID'] == selected))
    lines.append(layout.row([t('Einnahmen'), '', '', '', '', (money.fmt(income), 'num'), ''], cls='sum'))
    lines.append(layout.row([t('Ausgaben'), '', '', '', '', (money.fmt(expense), 'num'), ''], cls='sum'))
    lines.append(layout.row([t('Überschuss'), '', '', '', '', (money.fmt(income + expense), 'num'), ''], cls='sum'))
    left = [_lease_filter(req, lease_id),
            layout.table(['Datum', 'Objekt', 'Kostenart', 'Text', 'Zeitraum', ('Betrag', 'num'), ''], lines,
                         cls='listTable compact journalList', sorting=order)]

    booking = db.get('Bookings', selected) if selected else None
    if booking is not None and booking['TransactionID'] is not None:
        booking = None
    if values is None:
        values = dict(booking) if booking else {}
    if values.get('NoLease'):
        values = {**values, 'LeaseID': NO_LEASE}
    buttons = []
    if layout.need_write(req):
        buttons = [layout.button('Speichern')]
        if booking:
            buttons.append(layout.button('Löschen', 'red', formaction='/transactions/journal/delete', formnovalidate=True,
                                         data_confirm=t('Diese Buchung löschen?')))
    form = tag('form', forms.hidden(id=booking['ID'] if booking else None),
               tag('h2', t('Buchung ohne Kontobewegung') if booking else t('Neue Buchung ohne Kontobewegung')),
               layout.hint(t('Für Barzahlungen und Korrekturen. Buchungen zu einer Kontobewegung (🏦) werden dort bearbeitet, '
                             'auch mehrere auf einmal.')),
               tag('div', buttons, cls='rowWithObjects'), forms.render(_booking_fields(db), values, errors),
               method='post', action='/transactions/journal/save')
    sums = [layout.row([c['Name'], COST_KINDS[c['Kind']], (c['Count'], 'num'), (money.fmt(c['TotalCents']), 'num')])
            for c in banking.totals_by_cost_type(db, period or ('0000-01-01', '9999-12-31'), _scope(req))]
    right = [layout.box(form), *(_documents_boxes(req, 'Booking', booking['ID']) if booking else []),
             layout.box(layout.table(['Kostenart', 'Art', ('Anzahl', 'num'), ('Summe', 'num')], sums, cls='plainTable'),
                        layout.hint(t('Nach Leistungszeitraum, für den oben gewählten Zeitraum und das gewählte Objekt.')),
                        title='Summen je Kostenart')]
    keep = [tag('input', type='hidden', name=n, value=v[-1]) for n, v in req.query.items() if n not in ('cost_type', 'id')]
    filters = join([
        tag('form', keep, tag('select', [tag('option', t('alle Kostenarten'), value='')] + [
            tag('option', label, value=key, selected=str(key) == cost_type) for key, label in cost_options],
            name='cost_type', data_autosubmit=True, aria_label=t('Kostenart')), method='get', action=req.view),
        layout.property_select(req),
        tag('a', t('nach Leistungszeitraum'), href=req.url(basis='period'), cls='pill active' if basis == 'period' else 'pill'),
        tag('a', t('nach Buchungsdatum'), href=req.url(basis='date'), cls='pill active' if basis == 'date' else 'pill')])
    return layout.page(req, 'transactions', layout.two_columns(left, right), 'Journal', menu2(req, 'journal', filters),
                       period=True, status=status)


@route('GET', '/transactions/journal')
def journal(req: Request):
    return _journal_page(req, req.q_id())


@route('POST', '/transactions/journal/save')
def journal_save(req: Request):
    fields = _booking_fields(req.db)
    values, errors = forms.parse(fields, req)
    booking_id = req.f_id()
    if values.get('LeaseID') == NO_LEASE:
        values.update(LeaseID=None, NoLease=1)
    if not errors:
        try:
            saved = banking.save_manual_booking(req.db, booking_id, values)
        except ValidationError as error:
            errors[error.field or '_'] = error.message
        else:
            said, kind = _about_leases(req.db, [values], [banking.manual_booking(req.db, saved)])
            req.flash(f"{t('Gespeichert.')} {said}".strip(), kind)
            return redirect(f'/transactions/journal?id={saved}')
    req.flash(forms.first_error(errors, fields), 'error')
    return _journal_page(req, booking_id, values, errors, 400)


@route('POST', '/transactions/journal/delete')
def journal_delete(req: Request):
    banking.delete_manual_booking(req.db, req.f_id())
    req.flash(t('Gelöscht.'))
    return redirect('/transactions/journal')


# ── import ───────────────────────────────────────────────────────────────────

def _stage_dir(req: Request):
    folder = req.db.files_dir / 'imports'
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob('*.json'):
        if time.time() - old.stat().st_mtime > STAGE_HOURS * 3600:
            old.unlink(missing_ok=True)
    return folder


def _stage_path(req: Request, token: str):
    if not (len(token) == 32 and all(c in '0123456789abcdef' for c in token)):
        raise NotFound('import')
    path = _stage_dir(req) / f'{token}.json'
    if not path.is_file():
        raise NotFound('import')
    return path


def _preview(req: Request, staged: dict) -> Safe:
    parts = []
    can_import = False
    for index, statement in enumerate(staged['statements']):
        account = req.db.get('BankAccounts', statement['account_id']) if statement['account_id'] else None
        title = f"{statement['label'] or statement.get('file_name') or staged['file_name']} → " \
            + (account['Name'] if account else t('kein Konto gefunden'))
        notes = [tag('p', warning, cls='warnColor') for warning in statement['warnings']]
        if account is None:
            notes.append(tag('p', t('Die IBAN des Auszugs gehört zu keinem angelegten Konto: ')
                             + (fmt_iban(statement['iban']) or '–') + '. ' + t('Lege das Konto unter '),
                             tag('a', t('Stammdaten → Konten'), href='/accounts?new=1'),
                             t(' an oder wähle es beim Hochladen aus.'), cls='errorColor'))
            parts.append(layout.box(notes, title=title))
            continue
        checked = banking.preview_import(req.db, account['ID'], statement['rows'])
        new = sum(1 for r in checked if not r['IsDuplicate'])
        can_import = can_import or new > 0
        lines = []
        for r in checked[:500]:
            state = layout.badge(t('doppelt'), 'gray') if r['IsDuplicate'] else (
                layout.badge(t('prüfen'), 'orange') if r['IsSuspect'] else layout.badge(t('neu'), 'green'))
            lines.append(layout.row([(fmt_date(r['BookingDate']), 'nowrap'), r['CounterpartyName'], r['Purpose'],
                                     (money.fmt(r['AmountCents']), 'num'), state],
                                    cls='inactive' if r['IsDuplicate'] else ''))
        notes.insert(0, tag('p', f"{len(checked)} {t('Umsätze')}, {t('davon')} {new} {t('neu')}, "
                                 f"{len(checked) - new} {t('schon vorhanden')}."))
        if any(r['IsSuspect'] for r in checked):
            notes.append(layout.hint(t('„prüfen“: Am selben Tag gibt es auf dem Konto schon eine Bewegung mit gleichem '
                                       'Betrag, aber anderem Text. Sie wird trotzdem importiert.')))
        parts.append(layout.box(notes, layout.table(['Datum', 'Gegenseite', 'Verwendungszweck', ('Betrag', 'num'), ''],
                                                    lines, cls='listTable compact'), title=title))
    buttons = [layout.link_button('Abbrechen', '/transactions/import', 'gray')]
    if can_import and layout.need_write(req):
        buttons.insert(0, tag('form', forms.hidden(token=staged['token']), layout.button('Neue Umsätze importieren'),
                              method='post', action='/transactions/import/confirm'))
    return tag('div', tag('div', buttons, cls='rowWithObjects'), parts, cls='grid1Col gridMain')


@route('GET', '/transactions/import')
def import_page(req: Request):
    db = req.db
    token = req.q('token')
    if token:
        staged = json.loads(_stage_path(req, token).read_text(encoding='utf-8'))
        return layout.page(req, 'transactions', _preview(req, staged), 'Import', menu2(req, 'import'))
    accounts = banking.account_options(db)
    upload = tag('form',
                 tag('table',
                     tag('tr', tag('td', t('Konto')), tag('td', _select('account', accounts, req.q_id('account'), 'Konto',
                                                                        t('automatisch über die IBAN des Auszugs')))),
                     tag('tr', tag('td', t('Datei')), tag('td', tag('input', type='file', name='file', required=True,
                                                                    multiple=True, accept=STATEMENT_FILES))),
                     cls='form-table'),
                 layout.button('Hochladen und prüfen'), method='post', action='/transactions/import/upload',
                 enctype='multipart/form-data')
    order = layout.Sorting(req, {
        'Importiert': (lambda i: i['ID'], True), 'Konto': lambda i: i['AccountName'], 'Datei': lambda i: i['FileName'],
        'Format': lambda i: i['Format'], 'neu': (lambda i: i['RowCount'], True),
        'doppelt': (lambda i: i['DuplicateCount'], True), 'von': lambda i: i['ImportedBy']}, '-Importiert')
    history = []
    for row in order.apply(db.q('SELECT i.*, a.Name AS AccountName FROM Imports i JOIN BankAccounts a '
                                'ON a.ID = i.BankAccountID ORDER BY i.ID DESC LIMIT 50')):
        undo = layout.post_button('✖', '/transactions/import/delete', {'id': row['ID']}, icon=True,
                                  title=t('Import zurücknehmen'),
                                  confirm=t('Diesen Import mit allen seinen Kontobewegungen und deren Buchungen löschen?')
                                  ) if layout.need_write(req) else ''
        history.append(layout.row([f"{fmt_date(row['ImportedAt'][:10])} {row['ImportedAt'][11:16]}", row['AccountName'], row['FileName'], row['Format'],
                                   (row['RowCount'], 'num'), (row['DuplicateCount'], 'num'), row['ImportedBy'], undo]))
    left = layout.box(layout.table(['Importiert', 'Konto', 'Datei', 'Format', ('neu', 'num'), ('doppelt', 'num'),
                                    'von', ''], history, empty='Noch kein Import.', sorting=order), title='Bisherige Importe')
    right = layout.box(upload if layout.need_write(req) else layout.hint(t('Nur Lesezugriff.')),
                       layout.hint(t('Mit gewähltem Konto, wenn der Auszug seine IBAN nicht nennt. Schon importierte '
                                     'Umsätze werden erkannt und nicht doppelt angelegt.')),
                       title='Kontoauszug mit Kontowahl importieren')
    return layout.page(req, 'transactions', layout.two_columns(left, [statement_zone(req), right]), 'Import',
                       menu2(req, 'import'))


def statement_zone(req: Request):
    """The box with the drop area for bank statements, or None for a user who may not import.
    Several files can be dropped at once; they share one preview."""
    if not layout.need_write(req):
        return None
    return layout.box(blocks.dropzone('/transactions/import/upload', {}, 'Kontoauszüge hierher ziehen oder klicken',
                                      accept=STATEMENT_FILES),
                      layout.hint(t('CAMT (camt.053 und camt.052 als XML oder ZIP) oder CSV, auch mehrere Dateien auf '
                                    'einmal. Das Konto wird über die IBAN des Auszugs gefunden. Vor dem Import zeigt eine '
                                    'Vorschau, was neu ist.')),
                      title='Kontoauszüge hochladen')


@route('POST', '/transactions/import/upload', max_body=MAX_UPLOAD_BYTES)
def import_upload(req: Request):
    """Read the uploaded statements and stage them for the preview. Nothing is imported here.
    One file that cannot be read refuses the whole upload. Answers JSON for the drop area."""
    if not req.files:
        raise ValidationError('Bitte eine Datei wählen.')
    if len(req.files) > MAX_STATEMENT_FILES:
        raise ValidationError(f'Höchstens {MAX_STATEMENT_FILES} Dateien auf einmal.')
    chosen = req.f_id('account')
    if chosen and req.db.get('BankAccounts', chosen) is None:
        chosen = None
    staged = {'token': secrets.token_hex(16), 'file_name': files.safe_name_part(req.files[0].filename, 120),
              'statements': []}
    for part in req.files:
        name = files.safe_name_part(part.filename, 120)
        try:
            statements = importers.parse_upload(part.filename, part.content)
        except importers.ImportError_ as error:
            raise ValidationError(str(error) if len(req.files) == 1 else f'{name}: {error}') from None
        for statement in statements:
            found = banking.account_by_iban(req.db, statement.iban)
            account_id = chosen or (found['ID'] if found else None)
            warnings = list(statement.warnings)
            if chosen and found and found['ID'] != chosen:
                warnings.append(t('Achtung: Die IBAN des Auszugs gehört zu einem anderen Konto als dem gewählten.'))
            staged['statements'].append({'format': statement.format, 'iban': statement.iban, 'label': statement.label,
                                         'rows': statement.rows, 'warnings': warnings, 'account_id': account_id,
                                         'file_name': name})
    (_stage_dir(req) / f"{staged['token']}.json").write_text(json.dumps(staged, ensure_ascii=False), encoding='utf-8')
    target = f"/transactions/import?token={staged['token']}"
    return json_response({'redirect': target}) if req.wants_json() else redirect(target)


@route('POST', '/transactions/import/confirm')
def import_confirm(req: Request):
    path = _stage_path(req, req.f('token'))
    staged = json.loads(path.read_text(encoding='utf-8'))
    new = duplicates = 0
    for statement in staged['statements']:
        if not statement['account_id'] or not statement['rows']:
            continue
        result = banking.import_rows(req.db, statement['account_id'], statement['rows'],
                                     statement.get('file_name') or staged['file_name'], statement['format'])
        new += result['New']
        duplicates += result['Duplicates']
    path.unlink(missing_ok=True)
    req.flash(f"{new} {t('Umsätze importiert')}, {duplicates} {t('waren schon vorhanden')}.")
    return redirect('/transactions?status=open&year=all')


@route('POST', '/transactions/import/delete')
def import_delete(req: Request):
    count = banking.delete_import(req.db, req.f_id())
    req.flash(f"{t('Import zurückgenommen')}: {count} {t('Kontobewegungen gelöscht')}.")
    return redirect('/transactions/import')


# ── rules ────────────────────────────────────────────────────────────────────

def _rule_fields(db) -> list:
    return [
        forms.Field('Name', 'Bezeichnung', max_length=80),
        forms.Field('MatchIBAN', 'IBAN der Gegenseite', max_length=42),
        forms.Field('MatchName', 'Name enthält', max_length=80),
        forms.Field('MatchPurpose', 'Verwendungszweck enthält', max_length=80),
        forms.Field('Direction', 'Richtung', 'select', True,
                    [('any', 'beide'), ('in', 'Eingang'), ('out', 'Ausgang')], empty_label=None),
        forms.Field('CostTypeID', 'Kostenart', 'select', True, _cost_options(db)),
        forms.Field('PropertyID', 'Objekt', 'select', choices=properties.options(db)),
        forms.Field('ContactID', 'Kontakt', 'select', choices=contacts.options(db)),
        forms.Field('IsActive', 'Aktiv', 'bool'),
    ]


def _payments_of(rule):
    """The way from a rule to the payments of its payee."""
    payee = rule and (rule['MatchIBAN'] or rule['MatchName'])
    if not payee:
        return None
    search = urlencode({'search': payee, 'year': 'all', 'status': '', 'account': '', 'property': ''})
    return tag('p', tag('a', t('Kontobewegungen dieser Gegenseite zeigen'), href=f'/transactions?{search}'))


def _told_apart(db, rule):
    """What the payments a learned rule stands for are recognised by, if their payee is paid for several properties: the rules
    themselves look all the same."""
    if not rule or not rule['IsLearned'] or not rule['PropertyID'] or not rule['MatchIBAN']:
        return None
    payee = payees.Payee(db, {'CounterpartyIBAN': rule['MatchIBAN'], 'CounterpartyName': ''})
    if len(payee.groups(rule['CostTypeID'])) < 2:
        return None
    marks = payee.marks_of(rule['PropertyID'], rule['CostTypeID'])
    said = ', '.join(f"{t('Mandat') if kind == 'mandate' else t('Kennung')} {value.upper()}" for kind, value in marks)
    return layout.hint(t('An diese Gegenseite wird für mehrere Objekte gezahlt. Welches gemeint ist, zeigt der Vergleich mit den bisherigen '
                         'Buchungen, bei diesem Objekt') + ': ' + (said or t('Wortlaut oder Betrag')) + '.')


def _rules_page(req: Request, selected=None, values=None, errors=None, status: int = 200):
    db = req.db
    order = layout.Sorting(req, {
        'Bezeichnung': lambda r: r['Name'], 'Kostenart': lambda r: r['CostTypeName'], 'Objekt': lambda r: r['Abbreviation'],
        'Treffer': (lambda r: r['HitCount'], True), 'Herkunft': lambda r: r['IsLearned']}, '-Treffer')
    rows = []
    for rule in order.apply(db.q(
            'SELECT r.*, c.Name AS CostTypeName, c.CostGroup, p.Abbreviation FROM BookingRules r JOIN CostTypes c ON c.ID = r.CostTypeID '
            'LEFT JOIN Properties p ON p.ID = r.PropertyID ORDER BY r.HitCount DESC, r.ID')):
        match = ' · '.join(x for x in (fmt_iban(rule['MatchIBAN']), rule['MatchName'], rule['MatchPurpose']) if x)
        place = rule['Abbreviation'] or (layout.badge(t('fehlt'), 'orange') if suggest.lacks_property(rule) else '')
        rows.append(layout.row([rule['Name'], match, rule['CostTypeName'], place,
                                (rule['HitCount'], 'num'), t('gelernt') if rule['IsLearned'] else t('von Hand'),
                                layout.edit_icon(f"/transactions/rules?id={rule['ID']}")],
                               f"/transactions/rules?id={rule['ID']}", rule['ID'] == selected,
                               '' if rule['IsActive'] else 'inactive'))
    rule = db.one('SELECT r.*, c.CostGroup FROM BookingRules r JOIN CostTypes c ON c.ID = r.CostTypeID WHERE r.ID = ?', (selected,)) if selected else None
    if values is None:
        values = dict(rule) if rule else {'Direction': 'any', 'IsActive': 1}
    buttons = []
    if layout.need_write(req):
        buttons = [layout.button('Speichern')]
        if rule:
            buttons.append(layout.button('Löschen', 'red', formaction='/transactions/rules/delete', formnovalidate=True,
                                         data_confirm=t('Diese Regel löschen?')))
    form = tag('form', forms.hidden(id=rule['ID'] if rule else None),
               tag('h2', t('Regel') if rule else t('Neue Regel')), tag('div', buttons, cls='rowWithObjects'),
               layout.hint(t('Diese Kosten gehören zu einem Objekt, hier fehlt es noch. Solange wird danach nichts ohne Nachsehen gebucht. '
                             'Gilt die Regel nur für ein Objekt, wähle es hier; sonst genügt es, je Objekt eine Zahlung richtig zu buchen.'))
               if rule and suggest.lacks_property(rule) else None,
               forms.render(_rule_fields(db), values, errors), _told_apart(db, rule), _payments_of(rule),
               layout.hint(t('Alle angegebenen Merkmale müssen zutreffen. Regeln schlagen nur vor; gebucht wird, was '
                             'bestätigt ist. Gelernte Regeln entstehen beim Buchen mit „Zuordnung merken“ und verschwinden, wenn '
                             'nichts mehr so gebucht ist. Wer eine ändert, macht sie zu einer von Hand.')),
               method='post', action='/transactions/rules/save')
    entries = menu2(req, 'rules', join([tag('span', cls='spacer'),
                                       layout.link_button('Neue Regel', '/transactions/rules?new=1', small=True)]))
    left = layout.table(['Bezeichnung', 'Merkmale', 'Kostenart', 'Objekt', ('Treffer', 'num'), 'Herkunft', ''], rows,
                        empty='Noch keine Regeln. Sie entstehen beim Buchen.', sorting=order)
    return layout.page(req, 'transactions', layout.two_columns(left, [layout.box(form)]), 'Regeln', entries, status=status)


@route('GET', '/transactions/rules')
def rules(req: Request):
    return _rules_page(req, req.q_id())


@route('POST', '/transactions/rules/save')
def rules_save(req: Request):
    fields = _rule_fields(req.db)
    values, errors = forms.parse(fields, req)
    rule_id = req.f_id()
    if not errors:
        values['MatchIBAN'] = clean_iban(values['MatchIBAN'])
        if values['MatchIBAN'] and not valid_iban(values['MatchIBAN']):
            errors['MatchIBAN'] = t('Das ist keine gültige IBAN.')
        elif not (values['MatchIBAN'] or values['MatchName'] or values['MatchPurpose']):
            errors['MatchName'] = t('Eine Regel braucht mindestens ein Merkmal.')
    if not errors:
        with req.db.tx():
            if rule_id:
                req.db.update('BookingRules', rule_id, values)
                # changed by hand, it is no longer a mere sum of what was booked; one for a lease keeps what this form does not
                # show, and one switched off stays learned, or the next booking would learn it anew
                req.db.execute('UPDATE BookingRules SET IsLearned = 0 WHERE ID = ? AND LeaseID IS NULL AND IsActive = 1', (rule_id,))
            else:
                rule_id = req.db.insert('BookingRules', values)
        req.flash(t('Gespeichert.'))
        return redirect(f'/transactions/rules?id={rule_id}')
    req.flash(forms.first_error(errors, fields), 'error')
    return _rules_page(req, rule_id, values, errors, 400)


@route('POST', '/transactions/rules/delete')
def rules_delete(req: Request):
    with req.db.tx():
        req.db.delete('BookingRules', req.f_id())
    req.flash(t('Gelöscht.'))
    return redirect('/transactions/rules')
