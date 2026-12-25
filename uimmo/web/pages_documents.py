# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Page *Dokumente*: documents with their recognition, the payments on them, and the files themselves.

Also home of the routes both documents and pictures share: serving a stored file and linking
or unlinking it. Choosing payments for a document, or documents for a payment, has pages of its
own: ``pages_payments``.

The type of a document says what its form asks for and what is expected of it (``choices.DOCUMENT_GROUPS``):
a bill waits for its payment, anything else may have some.

A tenancy agreement is more than a paper: uploading or saving one leads on to the form of its lease, and until
that is there the document counts as unfinished here, however carefully its own form was filled in.
"""
import datetime
import os
from urllib.parse import parse_qs, urlsplit

from .. import banking, contacts, files, leases, money, properties, receipts
from ..billing import settlement
from ..choices import (BILL_TYPES, COST_BEARERS, DOCUMENT_GROUPS, DOCUMENT_STATUS, DOCUMENT_TYPES, PRICED_TYPES,
                       TRANSACTION_STATUS, document_group)
from ..errors import NotFound, ValidationError
from ..i18n import t
from ..receipts.contract import WAITING
from ..util import clean_iban, fmt_date, fmt_iban, matching, valid_iban
from . import blocks, forms, layout, pages_leases, pages_rents, pages_tenancies
from .html import Safe, join, tag
from .http import MAX_UPLOAD_BYTES, Request, download, json, redirect, route

TYPE_FILTER = {'', *DOCUMENT_GROUPS, *DOCUMENT_TYPES}         # a whole group or one type
STATUS_FILTER = {'': 'alle', 'new': 'neu', 'read': 'gelesen', 'waiting': 'Vertrag fehlt', 'confirmed': 'bestätigt',
                 'unbooked': 'ohne Kontobewegung'}
ICONS = {'.pdf': '📄', '.png': '🖼', '.jpg': '🖼', '.jpeg': '🖼', '.gif': '🖼', '.webp': '🖼', '.xls': '📊',
         '.xlsx': '📊', '.ods': '📊', '.csv': '📊', '.doc': '📝', '.docx': '📝', '.odt': '📝', '.txt': '📝', '.zip': '📦'}
READING_LABELS = {'document_type': 'Art', 'date': 'Datum', 'amount': 'Betrag', 'invoice_number': 'Nummer',
                  'counterparty_name': 'Aussteller', 'counterparty_iban': 'IBAN', 'contact_id': 'Kontakt',
                  'property_id': 'Objekt', 'cost_type_id': 'Kostenart', 'period_from': 'Zeitraum von',
                  'period_to': 'Zeitraum bis', 'labor': 'Lohnanteil', 'vat': 'MwSt'}
SOURCES = {'rule': 'Regel', 'model': 'Modell', 'context': 'Bestand', 'user': 'Angabe'}

FILED_LEASE = 'Nur abgelegt, ohne Mietvertrag. Unter „Dokumente“ lässt er sich später noch anlegen.'
FILED_BILL = 'Nur abgelegt. Eine Kontobewegung lässt sich später noch zuordnen.'
SHOWN_PAYMENTS = 13             # of a document on its own page: a year of monthly payments and the rest at its end

#: what only a paper with a price has. On a tenancy agreement, a plan or a letter these rows are hidden and their
#: columns stay as they are; so do the labour share and the tax on everything but a bill.
PRICE_FIELDS = ('AmountCents', 'InvoiceNumber', 'CounterpartyName', 'CounterpartyIBAN', 'CostTypeID', 'CostBearer')
BILL_FIELDS = ('LaborCents', 'VatCents')


def _fields(db) -> list:
    cost_types = [(r['ID'], r['Name']) for r in db.q('SELECT ID, Name FROM CostTypes WHERE IsActive = 1 ORDER BY SortOrder')]
    fields = [
        forms.Field('DocumentTypes', 'Dokumenttyp', 'checks', choices=list(DOCUMENT_TYPES.items()),
                    groups=[(heading, meaning, list(types.items())) for heading, meaning, types in DOCUMENT_GROUPS.values()]),
        forms.Field('DocumentDate', 'Datum', 'date', True),
        forms.Field('Description', 'Beschreibung', max_length=200),
        forms.Field('AmountCents', 'Betrag', 'money', help='Was zu zahlen ist (brutto), bei einer Jahresrechnung der Rest nach den Abschlägen.'),
        forms.Field('InvoiceNumber', 'Rechnungs- / Vertragsnummer', max_length=60),
        forms.Field('ContactID', 'Kontakt', 'select', choices=contacts.options(db)),
        forms.Field('CounterpartyName', 'Aussteller', max_length=140),
        forms.Field('CounterpartyIBAN', 'IBAN des Ausstellers', max_length=42),
        forms.Field('CostTypeID', 'Kostenart', 'select', choices=cost_types),
        forms.Field('PropertyID', 'Objekt', 'select', choices=properties.options(db)),
        forms.Field('CostBearer', 'Kosten trägt', 'select', choices=[(k, v) for k, v in COST_BEARERS.items() if k]),
        forms.Field('PeriodFrom', 'Zeitraum von', 'date'),
        forms.Field('PeriodTo', 'Zeitraum bis', 'date'),
        forms.Field('LaborCents', 'Lohnanteil', 'money', help='Darin enthaltene Arbeitskosten (§ 35a EStG).'),
        forms.vat_field(),
    ]
    for field in fields:
        types = PRICED_TYPES if field.name in PRICE_FIELDS else BILL_TYPES if field.name in BILL_FIELDS else None
        if types:
            field.only_for = ('DocumentTypes', [code for code in DOCUMENT_TYPES if code in types])
    return fields


def listed_documents(req: Request, any_property: bool = False) -> list:
    """The documents the filters of the page leave. ``any_property``: without the filter by property."""
    db = req.db
    doc_type = req.choice('type', TYPE_FILTER)
    status = req.choice('status', STATUS_FILTER)
    where, params = [], []
    period = req.period()
    if period:
        where.append('d.DocumentDate BETWEEN ? AND ?')
        params.extend(period)
    if status in ('new', 'read', 'confirmed'):
        where.append(f'd.Status = ? AND NOT {WAITING}')         # a filter shows what its badge says, see ``_status_badges``
        params.append(status)
    elif status == 'waiting':
        where.append(WAITING)
    elif status == 'unbooked':
        where.append(files.UNPAID)
    selected = None if any_property else req.property_filter()
    if selected:
        scope = properties.scope_ids(db, selected)
        parent = db.val('SELECT ParentID FROM Properties WHERE ID = ?', (selected,))
        if parent:
            scope.append(parent)            # a paper of the house is a paper of every flat in it, as on the page of the flat
        marks = ', '.join('?' for _ in scope)
        where.append(f"(d.PropertyID IN ({marks}) OR EXISTS (SELECT 1 FROM DocumentLinks l WHERE l.DocumentID = d.ID "
                     f"AND l.EntityType = 'Property' AND l.EntityID IN ({marks})))")
        params.extend(scope * 2)
    rows = [files.as_typed(r) for r in db.q(
        f'SELECT d.*, {files.PAYMENTS} AS PaymentCount FROM Documents d ' + ('WHERE ' + ' AND '.join(where) if where else '')
        + ' ORDER BY d.DocumentDate DESC, d.ID DESC', params)]
    if doc_type:
        rows = [r for r in rows if doc_type == document_group(r['DocumentTypes']) or doc_type in r['DocumentTypes'].split(',')]
    search = req.q('search')
    if search:
        # the text of a paper is searched by the database, for the words as they stand; it ignores case for
        # plain letters only, so the umlauts are tried both ways
        plain = search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        in_text = {r['DocumentID'] for r in db.q(
            "SELECT DocumentID FROM DocumentTexts WHERE Text LIKE ? ESCAPE '\\' OR Text LIKE ? ESCAPE '\\' "
            "OR Text LIKE ? ESCAPE '\\'", (f'%{plain}%', f'%{plain.lower()}%', f'%{plain.upper()}%'))}
        named = {r['ID'] for r in matching(rows, search, lambda r: ' '.join((
            r['Description'], r['OriginalName'], r['FileName'], r['CounterpartyName'], r['InvoiceNumber'],
            money.fmt(r['AmountCents'], False), money.form_value(r['AmountCents']))))}
        rows = [r for r in rows if r['ID'] in in_text or r['ID'] in named]
    return rows


def type_filter(req: Request) -> Safe:
    """One type, or all of a group."""
    chosen = req.choice('type', TYPE_FILTER)
    options = [tag('option', t('alle Typen'), value='')]
    for group, (heading, _, types) in DOCUMENT_GROUPS.items():
        entries = [(group, f"{t('Alle:')} {t(heading)}"), *types.items()]
        options.append(tag('optgroup', [tag('option', t(label), value=key, selected=key == chosen) for key, label in entries],
                           label=t(heading)))
    keep = [tag('input', type='hidden', name=n, value=v[-1]) for n, v in req.query.items() if n not in ('type', 'id')]
    return tag('form', keep, tag('select', options, name='type', data_autosubmit=True, aria_label=t('Dokumenttyp')),
               method='get', action=req.view)


def status_pills(req: Request, shown) -> list:
    status = req.choice('status', STATUS_FILTER)
    return [tag('a', t(STATUS_FILTER[key]), href=req.url(status=key, id=None), cls='pill active' if key == status else 'pill')
            for key in shown]


def _menu2(req: Request) -> Safe:
    shown = [key for key in STATUS_FILTER
             if key != 'waiting' or key == req.choice('status', STATUS_FILTER) or receipts.lease_documents(req.db)]
    return join([layout.view_toggle(req), type_filter(req), status_pills(req, shown), layout.property_select(req),
                 layout.search_box(req)])


STATUS_COLOURS = {'new': 'gray', 'read': 'orange', 'confirmed': 'green'}


def _status_badges(db, doc) -> Safe:
    parts = [blocks.state_badge(db, doc) or layout.badge(t(DOCUMENT_STATUS[doc['Status']]), STATUS_COLOURS[doc['Status']])]
    count = doc.get('PaymentCount')
    if count:
        said = t('1 Zahlung zugeordnet') if count == 1 else t('{count} Zahlungen zugeordnet').format(count=count)
        parts.append(tag('span', '🏦' if count == 1 else f'🏦 {count}', title=said, cls='nowrap'))
    return join(parts)


def _list(req: Request, rows: list, selected) -> Safe:
    compact = layout.is_compact(req)
    columns = {'Datum': (lambda d: d['DocumentDate'], True), 'Typ': lambda d: blocks.document_types_text(d['DocumentTypes']),
               'Beschreibung': lambda d: d['Description'] or d['OriginalName'], 'Betrag': (lambda d: d['AmountCents'], True),
               'Status': lambda d: 1.5 if receipts.needs_lease(req.db, d) else list(DOCUMENT_STATUS).index(d['Status'])}
    if not compact:
        columns.update({'Aussteller': lambda d: d['CounterpartyName'], 'Dateiname': lambda d: d['FileName']})
    order = layout.Sorting(req, columns, '-Datum')
    lines = []
    for doc in order.apply(rows):
        extension = os.path.splitext(doc['FileName'])[1].lower()
        cells = [ICONS.get(extension, '📎'), (fmt_date(doc['DocumentDate']), 'nowrap'),
                 blocks.document_types_text(doc['DocumentTypes']),
                 layout.row_link(doc['Description'] or doc['OriginalName'], req.url(id=doc['ID']))]
        if not compact:
            cells += [doc['CounterpartyName'], doc['FileName']]
        cells += [(money.fmt(doc['AmountCents']), 'num'), _status_badges(req.db, doc), layout.edit_icon(req.url(id=doc['ID']))]
        lines.append(layout.row(cells, req.url(id=doc['ID']), doc['ID'] == selected))
    headings = ['', 'Datum', 'Typ', 'Beschreibung'] + ([] if compact else ['Aussteller', 'Dateiname']) \
        + [('Betrag', 'num'), 'Status', '']
    return layout.table(headings, lines, cls='listTable compact documentList' if compact else 'listTable',
                        empty='Keine Dokumente im gewählten Zeitraum.', sorting=order)


def _hidden_note(req: Request, shown: int):
    """Says how many documents the filter by property keeps out of the list, with the way to see them.
    A filter chosen on another page stays on: without this line a freshly uploaded paper that
    belongs to no property seems to be gone."""
    selected = req.property_filter()
    if not selected:
        return None
    hidden = len(listed_documents(req, any_property=True)) - shown
    if hidden <= 0:
        return None
    name = req.db.get('Properties', selected)['Abbreviation']
    text = t('1 weiteres Dokument gehört nicht zu {name}.') if hidden == 1 \
        else t('{count} weitere Dokumente gehören nicht zu {name}.')
    return tag('p', text.format(count=hidden, name=name), ' ',
               tag('a', t('Alle Objekte zeigen'), href=req.url(property='', id=None)), cls='warnColor')


def _reading_box(req: Request, doc) -> Safe:
    reading = receipts.shown_reading(doc)
    if not reading:
        return layout.box(layout.hint(t('Dieses Dokument wurde noch nicht gelesen.')), title='Erkennung')
    db = req.db
    lines = []
    for name, label in READING_LABELS.items():
        found = reading.get('fields', {}).get(name)
        if not found:
            continue
        value = found['value']
        if name in ('amount', 'labor', 'vat'):
            value = money.fmt(value)
        elif name in ('date', 'period_from', 'period_to'):
            value = fmt_date(value)
        elif name == 'document_type':
            value = DOCUMENT_TYPES.get(value, value)
        elif name == 'counterparty_iban':
            value = fmt_iban(value)
        elif name in ('contact_id', 'property_id', 'cost_type_id'):
            entity = {'contact_id': 'Contact', 'property_id': 'Property'}.get(name)
            if entity:
                value = banking.entity_label(db, entity, value)
            else:
                cost_type = db.get('CostTypes', value)
                value = cost_type['Name'] if cost_type else '?'
        lines.append(layout.row([t(label), [value, tag('span', found.get('quote', ''), cls='quote')],
                                 t(SOURCES.get(found.get('source'), ''))]))
    notes = [tag('p', note, cls='warnColor') for note in reading.get('notes', [])]
    keys = reading.get('keys') or []
    return layout.box(layout.table(['Feld', 'Gelesen (mit Fundstelle)', 'Quelle'], lines, cls='plainTable',
                                   empty='Die Erkennung hat nichts gefunden.'),
                      notes, layout.hint(t('Weitere Nummern im Dokument: ') + ', '.join(keys)) if keys else None,
                      layout.hint(f"{t('Gelesen')} {doc['ReadAt'] or ''} · {doc['ReadBy']}"),
                      title='Erkennung')


def _statement_box(req: Request, doc):
    """What was read from the cost table of a property manager's statement or budget."""
    found = receipts.statement_of(req.db, doc)
    if found is None:
        return None
    db = req.db
    names = {r['ID']: r['Name'] for r in db.q('SELECT ID, Name FROM CostTypes')}
    lines = []
    for position in found.positions:
        part = position.allocatable_cents
        can = '–' if part is None else t('ja') if part == position.share_cents and part else t('nein') if not part \
            else money.fmt(part)
        lines.append(layout.row([
            [position.label, tag('span', position.quote, cls='quote')],
            (money.fmt(position.total_cents) if position.total_cents is not None else '', 'num'), position.key,
            (money.fmt(position.share_cents), 'num'), can, names.get(position.cost_type_id, '')]))
    if found.positions:
        lines.append(layout.row([t('Summe'), '', '', (money.fmt(found.share_cents), 'num'),
                                 money.fmt(found.allocatable_cents), ''], cls='sum'))
    facts = []
    if found.sums_ok:
        facts.append(tag('p', t('Die Summen des Papiers stimmen mit den gelesenen Zeilen überein.'), cls='successColor'))
    if found.advance_cents is not None:
        facts.append(layout.hint(f"{t('Hausgeld laut Papier')}: {money.fmt(found.advance_cents)}"))
    if found.result_cents is not None:
        facts.append(layout.hint(f"{t('Ergebnis')}: {money.fmt(abs(found.result_cents))} "
                                 + (t('Nachzahlung') if found.result_cents > 0 else t('Guthaben'))))
    if found.monthly_cents is not None:
        facts.append(layout.hint(f"{t('Neues Hausgeld je Monat')}: {money.fmt(found.monthly_cents)}"
                                 + (f" {t('ab')} {fmt_date(found.monthly_from)}" if found.monthly_from else '')))
    is_budget = 'budget' in doc['DocumentTypes'].split(',')
    unit = db.get('Properties', doc['PropertyID']) if doc['PropertyID'] else None
    if is_budget and found.positions:
        facts.append(layout.hint(f"{t('Umlagefähig laut Plan')}: {money.fmt(found.allocatable_cents)} {t('im Jahr')}, "
                                 f"{money.fmt(round(found.allocatable_cents / 12))} {t('je Monat')}. "
                                 + t('Eigene Kosten wie die Grundsteuer kommen dazu.')))
        today = datetime.date.today().isoformat()
        for lease in (leases.list_all(db, property_ids=[unit['ID']], active_on=today) if unit else []):
            term = leases.term_at(db, lease['ID'], today)
            if term and not lease['IsOwnUse']:
                advance = term['OperatingAdvanceCents'] + term['HeatingAdvanceCents']
                facts.append(layout.hint([f"{t('Vorauszahlung laut Mietvertrag')} ",
                                          tag('a', leases.who(lease), href=f"/leases?id={lease['ID']}"),
                                          f": {money.fmt(advance)} {t('je Monat')}"]))
    actions = []
    if not is_budget and unit is not None:
        top = properties.top_of(db, unit['ID'])
        drafts = [s for s in settlement.list_all(db, [top['ID']]) if s['Status'] == 'draft']
        for draft in drafts:
            actions.append(layout.link_button(f"{t('Posten übernehmen in')} „{draft['Title']}“",
                                              f"/settlements/statement?id={draft['ID']}&document={doc['ID']}", small=True))
        if not drafts:
            actions.append(layout.hint([t('Um die Posten an einen Mieter weiterzugeben: '),
                                        tag('a', t('Nebenkostenabrechnung anlegen'),
                                            href=f"/settlements?new=1&property={top['ID']}")]))
    elif not is_budget:
        actions.append(layout.hint(t('Zum Übernehmen in eine Nebenkostenabrechnung oben das Objekt wählen und speichern.')))
    return layout.box(layout.table(['Posten (mit Fundstelle)', ('Kosten des Hauses', 'num'), 'Schlüssel', ('Anteil', 'num'),
                                    'umlagefähig', 'Kostenart'], lines, cls='plainTable',
                                   empty='Keine Kostentabelle gefunden.'),
                      [tag('p', note, cls='warnColor') for note in found.notes], facts,
                      tag('div', actions, cls='rowWithObjects') if actions else None,
                      title='Wirtschaftsplan: Kostentabelle' if is_budget else 'Abrechnung der Hausverwaltung: Kostentabelle')


def _lease_line(req: Request, doc, state: str):
    """On top of the form: the lease a document belongs to, or that a tenancy agreement still has none."""
    db = req.db
    linked = [tag('a', leases.label(db, leases.get(db, lease_id)), href=f'/leases?id={lease_id}')
              for lease_id in receipts.leases_of(db, doc['ID'])]
    if linked:
        return tag('p', t('Gehört zum Mietvertrag'), ' ', join(linked, ', '))
    if state == 'missing':
        return tag('p', tag('b', t('Zu diesem Dokument gibt es noch keinen Mietvertrag.')), ' ',
                   t('Hier stehen nur die Angaben zum Dokument. Mieter und Miete trägst du im nächsten Schritt ein, das '
                     'Formular ist dann schon ausgefüllt.') if layout.need_write(req) else '', cls='warnColor')
    if state == 'filed' and layout.need_write(req):
        return layout.hint([t('Nur abgelegt, ohne Mietvertrag.'), ' ',
                            tag('a', t('Doch einen Mietvertrag anlegen'), href=f"/leases?new=1&document={doc['ID']}")])
    return None


def _lease_box(req: Request, doc, refused: tuple = None):
    """What a tenancy agreement says. Once its lease is there, its values are shown and changed here, each above the words
    of the contract; before that they are what the form of a new lease is filled with. ``refused``: see
    ``pages_leases.agreed_forms``."""
    reading = receipts.lease_of(req.db, doc)
    if reading is None:
        return None
    linked = receipts.leases_of(req.db, doc['ID'])
    if linked:
        inside = pages_leases.agreed_forms(req, doc, reading, linked, req.url() + '#lease', refused)
    else:
        inside = [layout.hint(t('Das sind Vorschläge. Ändern lassen sie sich im Formular des Mietvertrags.')) if layout.need_write(req) else None,
                  blocks.lease_reading(req, reading)]
    return layout.box(inside, title='Mietvertrag: gelesene Angaben', id='lease')


def _payment_line(req: Request, doc, paid: dict, back: str) -> Safe:
    is_movement = paid['EntityType'] == 'Transaction'
    href = f"/transactions?id={paid['EntityID']}&year=all" if is_movement else f"/transactions/journal?id={paid['EntityID']}&year=all"
    cells = [(fmt_date(paid['BookingDate']), 'nowrap'),
             [tag('a', paid['Name'] or t('Kontobewegung'), href=href), tag('span', paid['Purpose'], cls='quote')],
             (money.fmt(paid['AmountCents']), 'num'),
             t(TRANSACTION_STATUS[paid['Status']]) if is_movement else t('ohne Konto')]
    if layout.need_write(req):
        cells.append(layout.post_button('✖', '/files/unlink', {
            'kind': 'Documents', 'id': doc['ID'], 'link_type': paid['EntityType'], 'link_id': paid['EntityID'], 'back': back},
            icon=True, title=t('Verknüpfung lösen')))
    return layout.row(cells)


def _match_line(req: Request, doc, match: dict, back: str) -> Safe:
    tx = match['tx']
    action = layout.post_button('Verknüpfen und buchen' if tx['Status'] == 'open' else 'Verknüpfen', '/documents/book',
                                {'id': doc['ID'], 'tx': tx['ID'], 'back': back}, 'green') if layout.need_write(req) else ''
    return layout.row([
        (fmt_date(tx['BookingDate']), 'nowrap'),
        [tag('a', tx['CounterpartyName'] or t('Kontobewegung'), href=f"/transactions?id={tx['ID']}&year=all"),
         tag('span', tx['Purpose'], cls='quote')],
        (money.fmt(tx['AmountCents']), 'num'),
        [layout.badge(f"{match['score']} %", 'green' if match['score'] >= 85 else 'orange'),
         tag('span', ' · '.join(match['reasons']), cls='quote')], action])


def _payments_box(req: Request, doc, paid: list) -> Safe:
    """What was paid on a document, what may belong to it, and the way to choose from everything."""
    db, back, write = req.db, req.url() + '#payments', layout.need_write(req)
    group, address = document_group(doc['DocumentTypes']), f"/documents/movements?document={doc['ID']}&year=all"
    total, amount = sum(p['AmountCents'] for p in paid), abs(doc['AmountCents'] or 0)
    # a yearly bill names the rest: its payment is there, and the instalments of the year beside it
    is_rest = any(abs(p['AmountCents']) == amount for p in paid)
    settled = bool(paid) and (is_rest or abs(total) == amount)
    parts, buttons = [], []
    stories = pages_tenancies.stories_of(db, doc)
    for lease_id, count, rents in [entry for entry in receipts.rents_of(db, doc) if entry[1]]:
        said = t('1 Buchung') if count == 1 else t('{count} Buchungen').format(count=count)
        parts.append(tag('p', t('Über den Mietvertrag gehören schon dazu: '),
                         tag('a', f'{said}, {t("zusammen")} {money.fmt(rents)}',
                             href=f'/transactions/journal?lease={lease_id}&year=all&property=')))
    if paid:
        lines = [_payment_line(req, doc, p, back) for p in paid[:SHOWN_PAYMENTS]]
        if len(paid) > SHOWN_PAYMENTS:
            lines.append(layout.row(['', tag('a', t('… und {count} weitere').format(count=len(paid) - SHOWN_PAYMENTS),
                                              href=f'{address}&show=linked')]))
        if len(paid) > 1:
            lines.append(layout.row([t('Summe'), f"{len(paid)} {t('Zahlungen')}", (money.fmt(total), 'num'), '', ''], cls='sum'))
        parts.append(layout.table(['Datum', 'Zahlung', ('Betrag', 'num'), '', ''], lines, cls='plainTable'))
        if group == 'bill' and doc['AmountCents'] is not None and abs(total) != amount:
            parts.append(layout.hint(f"{t('Laut Dokument zu zahlen')}: {money.fmt(doc['AmountCents'])}"
                                     + (f". {t('Diese Zahlung ist dabei.')}" if len(paid) > 1 and is_rest else '')))
    waiting = [story for story in stories if story.rows]
    parts += [tag('p', t('Von diesen Mietern'), ': ', tag('strong', story.said)) for story in waiting]
    if not parts:
        parts.append(layout.hint(t('Noch keine Kontobewegung zugeordnet.')))
    if doc['IsFiledOnly'] and group == 'bill':
        parts.append(tag('p', t('Nur abgelegt: Diese Rechnung wartet auf keine Kontobewegung.')))
        if write:
            buttons.append(layout.post_button('Wieder erwarten', '/documents/file-only',
                                              {'document': doc['ID'], 'on': '0', 'back': back}))
    elif group != 'file' and not stories:
        matches = receipts.matching_transactions(db, doc) if group == 'bill' and not settled else []
        others = len(set(receipts.movements_for(db, doc)) - {m['tx']['ID'] for m in matches})
        if matches:
            parts += [tag('h3', t('Gleicher Betrag')),
                      layout.table(['Datum', 'Kontobewegung', ('Betrag', 'num'), 'Übereinstimmung', ''],
                                   [_match_line(req, doc, m, back) for m in matches], cls='plainTable')]
        # a bill for a year may have its rest and still miss the instalments; one without a period is done with its payment
        if others and (not settled or doc['PeriodTo']):
            said = (t('Eine Kontobewegung passt') if others == 1 else t('{count} Kontobewegungen passen')) if not paid and not matches \
                else t('Eine weitere Kontobewegung passt') if others == 1 else t('{count} weitere Kontobewegungen passen')
            parts.append(layout.hint(f"{said.format(count=others)} {t('nach Bankverbindung, Nummer oder Name.')}"))
    if write:
        buttons.insert(0, layout.link_button('Kontobewegungen zuordnen', address, 'gray' if waiting else 'blue', small=True))
        if group == 'bill' and not paid and doc['AmountCents']:
            buttons.append(layout.post_button('Bar bezahlt: buchen', '/documents/cash', {'id': doc['ID'], 'back': back},
                                              title=t('Eine Buchung ohne Konto anlegen, mit den Angaben dieses Dokuments')))
    buttons = [pages_tenancies.open_link(req, story) for story in waiting] + buttons
    return layout.box(parts, tag('div', buttons, cls='rowWithObjects') if buttons else None, title='Kontobewegungen', id='payments')


def _page(req: Request, selected=None, values=None, errors=None, status: int = 200, refused: tuple = None):
    """``values`` and ``errors``: of the form of the document when it could not be saved, ``refused``: of that of its lease."""
    db = req.db
    rows = listed_documents(req)
    stored = db.get('Documents', selected) if selected else None
    paid = receipts.payments_of(db, selected) if stored else []
    doc = {**files.as_typed(stored), 'PaymentCount': len(paid)} if stored else None
    right = []
    if layout.need_write(req):
        right.append(layout.box(blocks.dropzone('/documents/upload', {'back': '/documents'},
                                                'Dokumente hierher ziehen oder klicken'),
                                layout.hint(t('Neue Dokumente werden sofort gelesen. Was die Erkennung findet, steht '
                                              'danach im Formular und wartet auf Bestätigung. Ein einzelner Mietvertrag '
                                              'führt gleich zum Formular des Vertrags.')),
                                title='Neue Dokumente'))
    if doc:
        if values is None:
            # also what its types hide: another type may be chosen, and the script shows the rows then
            values = {**dict(stored), 'DocumentTypes': stored['DocumentTypes'].split(','), 'CounterpartyIBAN': fmt_iban(stored['CounterpartyIBAN'])}
        back = req.url()
        state = blocks.contract_state(db, doc)
        buttons = [layout.link_button('Öffnen', f"/file/document?id={doc['ID']}", 'gray', small=True),
                   layout.link_button('Herunterladen', f"/file/document?id={doc['ID']}&dl=1", 'gray', small=True)]
        if layout.need_write(req):
            links = files.describe_links(db, 'Documents', doc['ID'])
            question = t('Dieses Dokument mit seiner Datei löschen?') + (
                '\n' + t('Es ist verknüpft mit: ') + links if links else '')
            first = [layout.button('Speichern und bestätigen')]
            if state == 'missing':
                first = [layout.button('Speichern und weiter zum Mietvertrag'),
                         layout.button('Nur ablegen', 'gray', name='next', value='file',
                                       title=t('Das Dokument behalten, ohne einen Mietvertrag anzulegen'))]
            elif document_group(doc['DocumentTypes']) == 'bill' and not paid and not doc['IsFiledOnly']:
                first.append(layout.button('Nur ablegen', 'gray', name='next', value='file', title=t(
                    'Speichern, ohne auf eine Kontobewegung zu warten: weil sie alt ist oder privat bezahlt wurde')))
            buttons = first + [layout.button('Löschen', 'red', formaction='/documents/delete', formnovalidate=True,
                                             data_confirm=question)] + buttons
        second = []
        if layout.need_write(req):
            second.append(layout.post_button('Neu lesen', '/documents/read', {'id': doc['ID'], 'back': back}, 'blue',
                                             t('Die Erkennung noch einmal laufen lassen?') if doc['Status'] != 'confirmed' else None))
            if receipts.model_settings(db)['endpoint']:
                second.append(layout.post_button('Mit Modell lesen', '/documents/read',
                                                 {'id': doc['ID'], 'model': '1', 'back': back}, 'blue'))
        form = tag('form', forms.hidden(id=doc['ID'], back=back),
                   tag('h2', doc['FileName']), _lease_line(req, doc, state), tag('div', buttons, cls='rowWithObjects'),
                   tag('div', second, cls='rowWithObjects'),
                   layout.hint([f"{t('Status')}: ", _status_badges(db, doc), f" · {t('Original')}: {doc['OriginalName']}"]),
                   forms.render(_fields(db), values, errors), method='post', action='/documents/save')
        right += [layout.box(form, attention=state == 'missing'), _payments_box(req, doc, paid), _statement_box(req, doc),
                  _lease_box(req, doc, refused), pages_rents.document_box(req, doc), _reading_box(req, doc),
                  blocks.links(req, 'Documents', doc['ID'], back), blocks.preview(doc)]
    new_count = db.val("SELECT COUNT(*) FROM Documents WHERE Status = 'new'")
    extra = layout.post_button(f"{new_count} {t('neue Dokumente lesen')}", '/documents/read-new', {}, 'blue') \
        if new_count and layout.need_write(req) else None
    left = [tag('div', tag('p', f"{len(rows)} {t('Dokumente')}", cls='hint'), extra, cls='rowWithObjects'),
            _hidden_note(req, len(rows)), _list(req, rows, selected)]
    return layout.page(req, 'documents', layout.two_columns(left, right, even=bool(doc)), 'Dokumente', _menu2(req),
                       period=True, status=status)


@route('GET', '/documents')
def page(req: Request):
    selected = req.q_id()
    if selected and req.db.get('Documents', selected) is None:
        selected = None
    return _page(req, selected)


def _links_from_form(req: Request) -> list:
    link_type, link_id = req.f('link_type'), req.f_id('link_id')
    return [(link_type, link_id)] if link_type and link_id else []


def _on_to_the_lease(req: Request, document_id: int, is_new: bool, as_lease: bool):
    """Where a single uploaded paper leads if it is a tenancy agreement: to the form of its lease, filled from it, or to
    the lease it has already. None for every other paper, and for one that was put to something else on purpose
    (a booking, a statement, an existing lease)."""
    if req.f('link_type') not in ('', 'Property', 'Contact'):
        return None
    doc = req.db.get('Documents', document_id)
    name = f"„{doc['Description'] or doc['OriginalName']}“"
    if as_lease and (found := receipts.leases_of(req.db, document_id)):
        req.flash(f"{name} {t('war schon abgelegt und gehört zu diesem Mietvertrag.')}", 'info')
        return f'/leases?id={found[0]}'
    if not as_lease and not receipts.needs_lease(req.db, doc):
        return None
    said = t('war schon abgelegt, ein Mietvertrag ist daraus noch nicht angelegt.') if not is_new \
        else t('ist abgelegt.') if as_lease else t('ist abgelegt und als Mietvertrag erkannt.')
    req.flash(f"{name} {said} {t('Bitte die Angaben prüfen: Der Vertrag entsteht erst mit dem Speichern.')}", 'info')
    place = req.f_id('link_id') if req.f('link_type') == 'Property' else None
    return f'/leases?new=1&document={document_id}' + (f'&property={place}' if place else '')


def _upload_text(db, stored: list, known: list, problems: list) -> tuple:
    """``(text, type)`` of the message after an upload that stays where it was."""
    parts = [t('1 Dokument abgelegt und gelesen.') if len(stored) == 1
             else t('{count} Dokumente abgelegt und gelesen.').format(count=len(stored))]
    if known:
        parts.append(t('1 war schon vorhanden.') if len(known) == 1
                     else t('{count} waren schon vorhanden.').format(count=len(known)))
    waiting = sum(receipts.needs_lease(db, db.get('Documents', document_id)) for document_id in dict.fromkeys(stored + known))
    if waiting:
        parts.append(t('1 davon ist ein Mietvertrag, der noch nicht angelegt ist.') if waiting == 1
                     else t('{count} davon sind Mietverträge, die noch nicht angelegt sind.').format(count=waiting))
    return ' '.join(parts + problems), 'warn' if problems or waiting else 'success'


@route('POST', '/documents/upload', max_body=MAX_UPLOAD_BYTES)
def upload(req: Request):
    """Store uploaded documents, link them and read them. Answers JSON for the upload area. ``as``: the area takes
    every paper for a tenancy agreement."""
    as_lease = req.f('as') == 'lease'
    stored, known, problems = [], [], []
    for part in req.files:
        try:
            document_id, is_new = files.store(req.db, 'Documents', part.filename, part.content, _links_from_form(req))
        except ValidationError as error:
            problems.append(f'{part.filename}: {error.message}')
            continue
        (stored if is_new else known).append(document_id)
        doc = req.db.get('Documents', document_id)
        if is_new or (as_lease and doc['Status'] != 'confirmed' and not receipts.is_contract(doc)):
            receipts.read_document(req.db, document_id, kind='lease' if as_lease else '')
    if not req.files:
        problems.append(t('Es kam keine Datei an.'))
    single = (stored + known)[0] if len(stored + known) == 1 and not problems else None
    target = _on_to_the_lease(req, single, bool(stored), as_lease) if single else None
    if target is None:
        text, kind = _upload_text(req.db, stored, known, problems)
        if req.f('link_type') == 'Lease' and req.f_id('link_id') and stored + known:
            text = ' '.join([text, *pages_rents.upload_text(req.db, req.f_id('link_id'), stored + known)])
        req.flash(text, kind)
        target = req.back('/documents')
        if target == '/documents' and len(stored + known) == 1:
            target = f'/documents?id={(stored + known)[0]}&year=all'
    return json({'redirect': target}) if req.wants_json() else redirect(target)


@route('POST', '/documents/save')
def save(req: Request):
    db = req.db
    document_id = req.f_id()
    doc = db.get('Documents', document_id)
    if doc is None:
        raise NotFound('document')
    fields = _fields(db)
    values, errors = forms.parse(fields, req)
    is_priced = bool(PRICED_TYPES & set(values['DocumentTypes']))
    for field in fields:
        if not forms.applies(field, values):
            # the row is hidden: whatever it holds is neither checked nor stored
            errors.pop(field.name, None)
            values[field.name] = doc[field.name]
    if not errors:
        values['CounterpartyIBAN'] = clean_iban(values['CounterpartyIBAN'])
        if is_priced and values['CounterpartyIBAN'] and not valid_iban(values['CounterpartyIBAN']):
            errors['CounterpartyIBAN'] = t('Das ist keine gültige IBAN.')
        if values['PeriodFrom'] and values['PeriodTo'] and values['PeriodTo'] < values['PeriodFrom']:
            errors['PeriodTo'] = t('Der Zeitraum endet vor seinem Beginn.')
    if errors:
        req.flash(forms.first_error(errors, fields), 'error')
        return _page(req, document_id, values, errors, 400)
    is_lease = 'lease' in values['DocumentTypes']
    values['DocumentTypes'] = ','.join(values['DocumentTypes']) or 'other'
    values['CostBearer'] = values['CostBearer'] or ''
    values.update({name: values[name] or 0 for name in BILL_FIELDS})
    values['Status'] = 'confirmed'
    if req.f('next') == 'file' and (is_lease or document_group(values['DocumentTypes']) == 'bill'):
        values['IsFiledOnly'] = 1
    elif is_lease != receipts.is_contract(doc):
        values['IsFiledOnly'] = 0           # kept without a lease says nothing about a payment, nor the other way round
    with db.tx():
        db.update('Documents', document_id, values)
        if values['PropertyID'] and not db.one("SELECT 1 FROM DocumentLinks WHERE DocumentID = ? AND EntityType = 'Property'",
                                               (document_id,)):
            files.add_link(db, 'Documents', document_id, 'Property', values['PropertyID'], rename=False)
        if is_priced and values['ContactID'] and values['CounterpartyIBAN']:
            contacts.add_iban(db, values['ContactID'], values['CounterpartyIBAN'])
        files.refresh_name(db, 'Documents', document_id)
        db.log('update', 'Documents', document_id)
    if receipts.needs_lease(db, db.get('Documents', document_id)):
        # the paper is filled in, but nobody pays rent for a paper: on to the lease
        req.flash(t('Dokument gespeichert. Jetzt fehlt noch der Mietvertrag: bitte die Angaben prüfen und speichern.'), 'info')
        return redirect(f'/leases?new=1&document={document_id}')
    req.flash(t((FILED_LEASE if is_lease else FILED_BILL) if values.get('IsFiledOnly') else 'Gespeichert und bestätigt.'))
    return redirect(req.back(f'/documents?id={document_id}'))


@route('POST', '/documents/lease/save')
def save_lease(req: Request):
    """Put right at a tenancy agreement what its lease holds."""
    document_id, lease_id = req.f_id('document'), req.f_id('lease')
    if lease_id is None or req.db.get('Documents', document_id) is None or lease_id not in receipts.leases_of(req.db, document_id):
        raise NotFound('lease')
    values, errors = pages_leases.save_agreed(req, lease_id)
    if errors:
        # the page as it was, with its filters, and what was typed in the form
        req.query = parse_qs(urlsplit(req.back('/documents')).query, keep_blank_values=True)
        return _page(req, document_id, status=400, refused=(lease_id, values, errors))
    return redirect(req.back(f'/documents?id={document_id}&year=all#lease'))


@route('POST', '/documents/file-only')
def file_only(req: Request):
    """Keep a tenancy agreement as a paper without a lease or a bill without a payment. ``on=0``: expect it again."""
    document_id, on = req.f_id('document'), req.f('on') != '0'
    receipts.file_only(req.db, document_id, on)
    is_lease = receipts.is_contract(req.db.get('Documents', document_id))
    req.flash(t((FILED_LEASE if is_lease else FILED_BILL) if on else 'Das Dokument wartet wieder.'))
    return redirect(req.back('/documents'))


@route('POST', '/documents/delete')
def delete(req: Request):
    files.delete(req.db, 'Documents', req.f_id())
    req.flash(t('Gelöscht.'))
    return redirect('/documents')


@route('POST', '/documents/read')
def read(req: Request):
    reading = receipts.read_document(req.db, req.f_id(), use_model=req.f('model') == '1')
    req.flash(f"{len(reading['fields'])} {t('Felder gelesen')}."
              + (' ' + reading['notes'][0] if reading['notes'] else ''), 'info')
    return redirect(req.back('/documents'))


@route('POST', '/documents/read-new')
def read_new(req: Request):
    count = receipts.read_new(req.db)
    req.flash(f"{count} {t('Dokumente gelesen')}.")
    return redirect('/documents')


# ── routes shared with pictures ──────────────────────────────────────────────

def _kind(req: Request) -> str:
    kind = req.f('kind')
    if kind not in files.KINDS:
        raise ValidationError('Unbekannte Dateiart.')
    return kind


@route('POST', '/files/link')
def link(req: Request):
    """Link a file, or all the ticked ones of a list, to a record."""
    kind, chosen = _kind(req), req.f_ids()
    if not chosen:
        raise ValidationError('Bitte mindestens ein Dokument ankreuzen.' if kind == 'Documents' else 'Bitte ein Bild wählen.')
    with req.db.tx():
        for row_id in chosen:
            files.add_link(req.db, kind, row_id, req.f('link_type'), req.f_id('link_id'))
    req.flash(t('Verknüpft.') if len(chosen) == 1 else t('{count} Dokumente verknüpft.').format(count=len(chosen)))
    return redirect(req.back('/documents'))


@route('POST', '/files/unlink')
def unlink(req: Request):
    with req.db.tx():
        files.remove_link(req.db, _kind(req), req.f_id(), req.f('link_type'), req.f_id('link_id'))
    return redirect(req.back('/documents'))


@route('GET', '/file/document')
def file_document(req: Request):
    doc = req.db.get('Documents', req.q_id())
    if doc is None:
        raise NotFound('document')
    path = files.path_of(req.db, 'Documents', doc)
    if not path.is_file():
        raise NotFound('file')
    mime = doc['MimeType'] or 'application/octet-stream'
    inline = mime in files.INLINE_TYPES and req.q('dl') != '1'
    return download(path.read_bytes(), mime if inline else 'application/octet-stream', doc['FileName'], inline)


@route('GET', '/file/picture')
def file_picture(req: Request):
    picture = req.db.get('Pictures', req.q_id())
    if picture is None:
        raise NotFound('picture')
    size = req.q('size')
    if size in files.THUMB_SIZES:
        thumb = files.thumb_path(req.db, picture['ID'], size)
        if thumb.is_file():
            return download(thumb.read_bytes(), 'image/jpeg', f"{picture['ID']}_{size}.jpg", inline=True)
    path = files.path_of(req.db, 'Pictures', picture)
    if not path.is_file():
        raise NotFound('file')
    return download(path.read_bytes(), picture['MimeType'] or 'application/octet-stream', picture['FileName'],
                    inline=req.q('dl') != '1')
