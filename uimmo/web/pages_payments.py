# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Pages that put documents and payments together, chosen from either side.

``/documents/movements?document=ID``                    tick the bank transactions that belong to a document
``/documents/choose?transaction=ID`` (or ``booking=ID``)  tick the documents that belong to a payment

Both are plain lists: every row has a box with a name of its own, what fits comes first and says why, and the
filters stand in the address. So a page can be operated without a mouse, and by a program that reads it as well
as by a person. Nothing is linked before the button is pressed, and the page after it says what was done.
"""
from urllib.parse import parse_qs, urlsplit

from .. import banking, files, money, properties, receipts
from ..choices import TRANSACTION_STATUS, document_group
from ..errors import NotFound, ValidationError
from ..i18n import t
from ..util import fmt_date
from . import blocks, forms, layout, pages_tenancies
from .html import Safe, join, tag
from .http import Request, redirect, route
from .pages_documents import listed_documents, status_pills, type_filter

MAX_ROWS = 300
ACROSS = ('Der Zeitraum reicht über den Jahreswechsel: An der Kontobewegung lässt sich der Betrag mit '
          '„Zum Jahreswechsel teilen“ aufteilen.')


def _document(db, document_id) -> dict:
    doc = db.get('Documents', document_id) if document_id else None
    if doc is None:
        raise NotFound('document')
    return files.as_typed(doc)


def _name(doc) -> str:
    return doc['Description'] or doc['OriginalName']


def _facts(rows: list) -> Safe:
    return tag('table', [tag('tr', tag('td', t(label)), tag('td', value)) for label, value in rows if value], cls='plainTable')


def _cut(shown: list, count: int):
    """Says that a list is not complete. A page with thousands of boxes helps nobody."""
    if count <= len(shown):
        return None
    return tag('p', t('Gezeigt sind {shown} von {count}. Bitte mit Suche oder Zeitraum eingrenzen.').format(
        shown=len(shown), count=count), cls='warnColor')


def _pills(req: Request, name: str, chosen: str, entries: list) -> list:
    return [tag('a', label, href=req.url(**{name: key}), cls='pill active' if key == chosen else 'pill') for key, label in entries]


# ── the payments of a document ───────────────────────────────────────────────

def _movement_row(tx: dict, reasons: list, is_linked: bool, can_pick: bool, ticked: bool, with_account: bool) -> Safe:
    amount = money.fmt(tx['AmountCents'])
    label = f"{fmt_date(tx['BookingDate'])} {tx['CounterpartyName']} {amount} {t('auswählen')}"
    state = tx['CostTypes'] or t(TRANSACTION_STATUS[tx['Status']])
    can_pick = can_pick and not is_linked
    cells = [layout.tick('tx', tx['ID'], label, ticked) if can_pick else tag('span', '✓', title=t('schon zugeordnet')) if is_linked else '',
             (fmt_date(tx['BookingDate']), 'nowrap'),
             [tag('a', tx['CounterpartyName'] or t('Kontobewegung'), href=f"/transactions?id={tx['ID']}&year=all"),
              tag('span', tx['Purpose'], cls='quote')]]
    if with_account:
        cells.append(tx['AccountName'])
    cells += [(amount, 'num'), state, tag('span', t('schon zugeordnet') if is_linked else ' · '.join(reasons), cls='quote')]
    return layout.row(cells, cls={'open': 'row-open', 'booked': 'row-ok'}.get(tx['Status'], 'inactive'),
                      pick=tx['AmountCents'] if can_pick else None)


def _booking_controls(db, doc: dict, book: dict) -> list:
    """The kind of cost and the property the open ones are booked as, with the button for it."""
    cost_types = [(r['ID'], r['Name']) for r in db.q('SELECT ID, Name FROM CostTypes WHERE IsActive = 1 ORDER BY SortOrder')]

    def select(name, label, options):
        return tag('label', t(label), ' ', tag('select', [tag('option', '–', value='')] + [
            tag('option', text, value=key, selected=key == book[name]) for key, text in options], name=name))
    return [select('CostTypeID', 'Kostenart', cost_types), select('PropertyID', 'Objekt', properties.options(db)),
            layout.button('Verknüpfen und offene buchen', 'blue', small=True, name='book', value='1')]


def _movements_page(req: Request, doc: dict, ticked=(), book: dict = None, status: int = 200):
    db = req.db
    accounts = banking.account_options(db)
    account = next((key for key, _ in accounts if str(key) == req.q('account')), None)
    state = 'open' if req.q('state') == 'open' else ''
    rows = banking.transactions(db, account, state, req.period(), None, req.q('search'), limit=100000)
    linked = {p['EntityID'] for p in receipts.payments_of(db, doc['ID']) if p['EntityType'] == 'Transaction'}
    fitting, payee = receipts.movements_for(db, doc), receipts.Payee(db, doc)
    counts = {'fit': sum(1 for tx in rows if tx['ID'] in fitting), 'linked': sum(1 for tx in rows if tx['ID'] in linked)}
    show = req.q('show') if req.q('show') in ('fit', 'linked', 'all') else 'fit' if counts['fit'] else 'all'
    wanted = {'fit': fitting, 'linked': linked}.get(show)
    listed = [tx for tx in rows if wanted is None or tx['ID'] in wanted or tx['ID'] in ticked]
    reasons = {tx['ID']: fitting.get(tx['ID']) or payee.reasons(tx) for tx in listed}
    columns = {'Datum': (lambda x: x['BookingDate'], True), 'Kontobewegung': lambda x: x['CounterpartyName'],
               'Konto': lambda x: x['AccountName'], 'Betrag': (lambda x: x['AmountCents'], True),
               'Zuordnung': lambda x: x['CostTypes'] or TRANSACTION_STATUS[x['Status']],
               'Passt': (lambda x: len(reasons[x['ID']]) + 10 * (x['ID'] in fitting) or None, True)}
    order = layout.Sorting(req, columns, '-Passt')
    shown = order.apply(listed)[:MAX_ROWS]
    several, write = len(accounts) > 1, layout.need_write(req)
    table = layout.table([layout.tick_all() if write and any(tx['ID'] not in linked for tx in shown) else '', 'Datum', 'Kontobewegung',
                          *(['Konto'] if several else []), ('Betrag', 'num'), 'Zuordnung', 'Passt'],
                         [_movement_row(tx, reasons[tx['ID']], tx['ID'] in linked, write, tx['ID'] in ticked, several) for tx in shown],
                         cls='listTable pickList', empty='Keine Kontobewegungen mit dieser Auswahl.', sorting=order)
    group, form = document_group(doc['DocumentTypes']), table
    if write:
        controls = [layout.button('Auswahl verknüpfen', small=True), tag('span', data_picked=True)]
        # a rent is booked with its month and its lease, and a plan or a letter names no cost: those are only linked
        if group != 'file' and not receipts.is_contract(doc) and any(tx['Status'] == 'open' for tx in shown):
            controls += _booking_controls(db, doc, book or receipts.booked_as(db, doc))
        form = tag('form', forms.hidden(document=doc['ID'], back=req.url()), tag('div', controls, cls='rowWithObjects pickBar'),
                   table, method='post', action='/documents/movements/link')
    left, stories = [_cut(shown, len(listed)), form], pages_tenancies.stories_of(db, doc)
    right = [layout.box(_facts([
        ('Dokument', _name(doc)), ('Typ', blocks.document_types_text(doc['DocumentTypes'])), ('Datum', fmt_date(doc['DocumentDate'])),
        ('Betrag', money.fmt(doc['AmountCents'])), ('Nummer', doc['InvoiceNumber']), ('Aussteller', doc['CounterpartyName']),
        ('Zeitraum', ' – '.join(fmt_date(day) for day in (doc['PeriodFrom'], doc['PeriodTo']) if day)),
        ('Schon zugeordnet', str(len(linked)) if linked else '')]),
        layout.hint(t('Was auf den Mietvertrag gebucht ist, gehört von selbst dazu. Verknüpfen ist nur für Zahlungen nötig, die anders '
                      'gebucht sind.') if stories else
                    t('Eine Rechnung kann mehrere Zahlungen haben: die Abschläge und den Rest am Ende. Zu einem Vertrag '
                      'gehören alle Zahlungen, die auf ihn geleistet werden.')),
        layout.link_button('Zum Dokument', f"/documents?id={doc['ID']}&year=all#payments", 'gray', small=True),
        title='Kontobewegungen zuordnen'), blocks.preview(doc)]
    right[:0] = [pages_tenancies.open_box(req, story) for story in stories]
    account_form = tag('form', [tag('input', type='hidden', name=n, value=v[-1]) for n, v in req.query.items() if n != 'account'],
                       tag('select', [tag('option', t('alle Konten'), value='')] + [
                           tag('option', label, value=key, selected=key == account) for key, label in accounts],
                           name='account', data_autosubmit=True, aria_label=t('Konto')), method='get', action=req.view) if several else None
    menu2 = join([_pills(req, 'show', show, [('fit', f"{t('passende')} ({counts['fit']})"), ('all', t('alle Kontobewegungen')),
                                             ('linked', f"{t('zugeordnete')} ({counts['linked']})")]), Safe(' | '),
                  tag('a', t('nur offene'), href=req.url(state='' if state else 'open'), cls='pill active' if state else 'pill'),
                  account_form, layout.search_box(req)])
    return layout.page(req, 'documents', layout.two_columns(left, right), 'Kontobewegungen zuordnen', menu2, period=True, status=status)


@route('GET', '/documents/movements')
def movements(req: Request):
    if not req.q('document'):
        return redirect('/documents')
    return _movements_page(req, _document(req.db, req.q_id('document')))


def _said(done: dict) -> str:
    """What was linked and booked, as a message."""
    linked, booked = done['Linked'], done['Booked']
    if linked + booked == 0:
        return t('Diese Kontobewegungen waren schon zugeordnet.')
    if linked == booked == 1:
        text = t('Verknüpft und gebucht.')
    elif booked == 0:
        text = t('Verknüpft.') if linked == 1 else t('{count} Kontobewegungen verknüpft.').format(count=linked)
    else:
        text = t('{linked} Kontobewegungen verknüpft, {booked} gebucht.').format(linked=linked, booked=booked)
    return f'{text} {t(ACROSS)}' if done['Crossing'] else text


@route('POST', '/documents/movements/link')
def link_movements(req: Request):
    """Put the ticked bank transactions to a document and, with the second button, book the open ones among them."""
    doc, ticked = _document(req.db, req.f_id('document')), req.f_ids('tx')
    book = {'CostTypeID': req.f_id('CostTypeID'), 'PropertyID': req.f_id('PropertyID')} if req.f('book') == '1' else None
    try:
        done = receipts.attach(req.db, doc['ID'], ticked, book)
    except ValidationError as error:
        # the list again with its ticks: nobody looks for twelve payments twice
        req.flash(error.message, 'error')
        req.query = parse_qs(urlsplit(req.back('/documents/movements')).query, keep_blank_values=True)
        return _movements_page(req, doc, ticked, book, 400)
    req.flash(_said(done))
    return redirect(f"/documents?id={doc['ID']}&year=all#payments")


@route('POST', '/documents/book')
def book(req: Request):
    """Put a document to one bank transaction and, if that is still open, book it by the document."""
    doc = _document(req.db, req.f_id())
    tx = banking.get_transaction(req.db, req.f_id('tx'))
    chosen = receipts.booked_as(req.db, doc)
    if tx['Status'] == 'open' and not chosen['CostTypeID']:
        raise ValidationError('Am Dokument fehlt die Kostenart. Bitte oben wählen und speichern.')
    req.flash(_said(receipts.attach(req.db, doc['ID'], [tx['ID']], chosen)))
    return redirect(req.back('/documents'))


@route('POST', '/documents/cash')
def pay_in_cash(req: Request):
    """Book a bill that was paid without an account. The booking stands in the journal and can be changed there."""
    doc = _document(req.db, req.f_id())
    if not receipts.booked_as(req.db, doc)['CostTypeID']:
        raise ValidationError('Am Dokument fehlt die Kostenart. Bitte oben wählen und speichern.')
    booking = req.db.get('Bookings', receipts.pay_in_cash(req.db, doc['ID']))
    req.flash(t('Als Barzahlung gebucht: {amount} am {day}. Ändern lässt sich das im Journal.').format(
        amount=money.fmt(booking['AmountCents']), day=fmt_date(booking['BookingDate'])))
    return redirect(req.back('/documents'))


# ── the documents of a payment ───────────────────────────────────────────────

@route('GET', '/documents/choose')
def choose(req: Request):
    if not req.q('booking') and not req.q('transaction'):
        return redirect('/documents')
    db = req.db
    entity_type, entity_id = ('Booking', req.q_id('booking')) if req.q('booking') else ('Transaction', req.q_id('transaction'))
    paid = receipts.payment(db, entity_type, entity_id)
    back = f"/transactions{'' if entity_type == 'Transaction' else '/journal'}?id={entity_id}&year=all#documents"
    linked = {doc['ID'] for doc in files.linked_to(db, 'Documents', entity_type, entity_id)}
    rows = [doc for doc in listed_documents(req, any_property=True) if doc['ID'] not in linked]
    fitting = {match['doc']['ID']: match for match in receipts.documents_for(db, entity_type, entity_id, rows)}
    listed = list(fitting.values()) + [{'doc': doc, 'score': 0, 'reasons': []} for doc in rows if doc['ID'] not in fitting]
    order = layout.Sorting(req, {
        'Datum': (lambda m: m['doc']['DocumentDate'], True), 'Typ': lambda m: blocks.document_types_text(m['doc']['DocumentTypes']),
        'Dokument': lambda m: _name(m['doc']), 'Betrag': (lambda m: m['doc']['AmountCents'], True)})
    shown = order.apply(listed)[:MAX_ROWS]
    table = layout.table(['', 'Datum', 'Typ', 'Dokument', ('Betrag', 'num'), 'Passt'],
                         [blocks.document_choice(match, layout.need_write(req)) for match in shown],
                         cls='listTable pickList', empty='Keine Dokumente mit dieser Auswahl.', sorting=order)
    form = tag('form', forms.hidden(kind='Documents', link_type=entity_type, link_id=entity_id, back=back),
               tag('div', layout.button('Auswahl verknüpfen', small=True), tag('span', data_picked=True), cls='rowWithObjects pickBar'),
               table, method='post', action='/files/link') if layout.need_write(req) else table
    right = [layout.box(_facts([
        ('Datum', fmt_date(paid['BookingDate'])), ('Betrag', money.fmt(paid['AmountCents'])), ('Gegenseite', paid['CounterpartyName']),
        ('Verwendungszweck' if entity_type == 'Transaction' else 'Text', paid['Purpose'])]),
        layout.hint(t('Zu einer Zahlung können mehrere Dokumente gehören, etwa Rechnung, Lieferschein und Quittung.')),
        layout.link_button('Zur Kontobewegung' if entity_type == 'Transaction' else 'Zur Buchung', back, 'gray', small=True),
        title='Dokumente zuordnen'), blocks.documents(req, entity_type, entity_id, back)]
    menu2 = join([type_filter(req), status_pills(req, ('', 'unbooked')), layout.search_box(req)])
    return layout.page(req, 'transactions', layout.two_columns([_cut(shown, len(listed)), form], right), 'Dokumente zuordnen', menu2,
                       period=True)
