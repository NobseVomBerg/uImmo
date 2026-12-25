# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Page *Abrechnungen*: operating cost statements from draft to the PDF per tenant."""
import datetime

from .. import contacts, leases, money, properties, receipts
from ..billing import letter, settlement
from ..choices import ADVANCE_MODES, ALLOCATION_KEYS, METER_TYPES, SETTLEMENT_STATUS
from ..errors import NotFound, ValidationError
from ..i18n import t
from ..util import add_months, fmt_date, to_date
from . import forms, layout
from .html import Safe, join, tag
from .http import Request, download, redirect, route


def _new_fields(db) -> list:
    return [
        forms.Field('PropertyID', 'Objekt', 'select', True, properties.options(db, tops_only=True)),
        forms.Field('PeriodFrom', 'Abrechnungszeitraum von', 'date', True),
        forms.Field('PeriodTo', 'bis', 'date', True),
        forms.Field('AdvanceMode', 'Vorauszahlungen', 'select', True, list(ADVANCE_MODES.items()), empty_label=None,
                    help='Gezahlt: was als Vorauszahlung gebucht ist. Vereinbart: was laut Mietvertrag fällig war.'),
    ]


HEAD_FIELDS = [
    forms.Field('Title', 'Titel', required=True, max_length=150),
    forms.Field('AdvanceMode', 'Vorauszahlungen', 'select', True, list(ADVANCE_MODES.items()), empty_label=None),
    forms.Field('Notes', 'Interne Notiz', 'textarea', max_length=2000),
]


def _select(name: str, options, value, empty=None, form=None) -> Safe:
    """A select box; ``form`` ties it to a form elsewhere on the page (the row's own form)."""
    items = [tag('option', empty, value='')] if empty is not None else []
    items += [tag('option', label, value=key, selected=str(key) == str(value if value is not None else ''))
              for key, label in options]
    return tag('select', items, name=name, form=form)


def _list(req: Request, selected) -> Safe:
    chosen = req.property_filter()
    scope = properties.scope_ids(req.db, chosen) if chosen else None
    order = layout.Sorting(req, {
        'Abrechnung': lambda s: s['Title'], 'Objekt': lambda s: s['Abbreviation'],
        'Zeitraum': (lambda s: s['PeriodFrom'], True), 'Status': lambda s: s['Status']}, '-Zeitraum')
    lines = []
    for row in order.apply(settlement.list_all(req.db, scope)):
        lines.append(layout.row([
            row['Title'], row['Abbreviation'],
            (f"{fmt_date(row['PeriodFrom'])} – {fmt_date(row['PeriodTo'])}", 'nowrap'),
            layout.badge(t(SETTLEMENT_STATUS[row['Status']]), 'green' if row['Status'] == 'final' else 'orange')],
            f"/settlements?id={row['ID']}", row['ID'] == selected))
    return layout.table(['Abrechnung', 'Objekt', 'Zeitraum', 'Status'], lines, empty='Noch keine Abrechnung.', sorting=order)


def _results(req: Request, computed: dict, stored: dict) -> Safe:
    current = computed['settlement']
    lines, details = [], []
    for row in computed['rows']:
        slot = row['slot']
        if row['own_use']:
            pdf, balance = '', tag('span', t('trägt der Eigentümer'), cls='muted')
        elif row['lease'] and not (row['cost_cents'] or row['advance_cents']):
            pdf, balance = '', tag('span', t('keine Kosten'), cls='muted')
        elif row['lease']:
            document_id = stored.get(slot.key)
            if document_id:
                pdf = tag('a', '📄 PDF', href=f'/file/document?id={document_id}', target='_blank')
            else:
                pdf = tag('a', t('Vorschau'), href=f"/settlements/pdf?id={current['ID']}&slot={slot.key}", target='_blank')
            balance = tag('span', money.fmt(abs(row['balance_cents'])) + ' '
                          + (t('Nachzahlung') if row['balance_cents'] > 0 else t('Guthaben') if row['balance_cents'] < 0 else ''),
                          cls='errorColor' if row['balance_cents'] > 0 else 'successColor')
        else:
            pdf, balance = '', tag('span', t('trägt der Eigentümer'), cls='muted')
        lines.append(layout.row([row['unit']['Abbreviation'], row['tenants'],
                                 f"{fmt_date(slot.first.isoformat())} – {fmt_date(slot.last.isoformat())}",
                                 (slot.days, 'num'), (money.fmt(row['cost_cents']), 'num'),
                                 (money.fmt(row['advance_cents']) if row['lease'] and not row['own_use'] else '', 'num'),
                                 (balance, 'num'), (pdf, 'nowrap')],
                                cls='' if row['lease'] and not row['own_use'] else 'inactive'))
        share_rows = [layout.row([
            line['item']['Label'], (money.fmt(line['item']['AmountCents']), 'num'),
            line['item']['SourceKey'] or t('laut Hausgeldabrechnung') if line['item']['DocumentID']
            else letter.key_label(line['share'].key, line['item']['MeterType']),
            (letter.basis_text(line['share'].key, line['share'].total_basis), 'num'),
            (letter.basis_text(line['share'].key, line['share'].own_basis), 'num'),
            (money.fmt(line['share'].cents), 'num')]) for line in row['lines']]
        months = max(1, round(slot.days / 30.4))
        note = layout.hint(f"{t('Rechnerisch je Monat')}: {money.fmt(round(row['cost_cents'] / months))}") \
            if row['lease'] and not row['own_use'] else None
        details.append(tag('details', tag('summary', f"{row['unit']['Abbreviation']} · {row['tenants']} · "
                                                       f"{money.fmt(row['cost_cents'])}"),
                           layout.table(['Kostenart', ('Gesamt', 'num'), 'Schlüssel', ('Basis gesamt', 'num'),
                                         ('Basis Anteil', 'num'), ('Betrag', 'num')], share_rows, cls='plainTable'),
                           note))
    lines.append(layout.row([t('Summe'), '', '', '', (money.fmt(computed['total_cents']), 'num'), '', '', ''], cls='sum'))
    summary = layout.hint(f"{t('Auf Mieter umgelegt')}: {money.fmt(computed['tenant_cents'])} · "
                          + (f"{t('Eigennutzung')}: {money.fmt(computed['own_use_cents'])} · "
                             if computed['own_use_cents'] else '')
                          + f"{t('Leerstand (Eigentümer)')}: {money.fmt(computed['vacancy_cents'])}")
    return layout.box(layout.table(['Einheit', 'Nutzer', 'Zeitraum', ('Tage', 'num'), ('Kostenanteil', 'num'),
                                    ('Vorauszahlung', 'num'), ('Ergebnis', 'num'), ''], lines), summary, details,
                      title='Ergebnis je Nutzer')


def _items_box(req: Request, computed: dict) -> Safe:
    current = computed['settlement']
    editable = current['Status'] == 'draft' and layout.need_write(req)
    units = [(u.id, u.label) for u in computed['units']]
    keys = list(ALLOCATION_KEYS.items())
    meter_types = [(k, v[0]) for k, v in METER_TYPES.items()]
    back = f"/settlements?id={current['ID']}"
    lines = []
    for item in computed['items']:
        form_id = f"item{item['ID']}"
        differs = item['AmountCents'] != item['BookedCents']
        without = tag('small', f" {t('ohne')} {', '.join(item['Excluded'])}") if item['Excluded'] else None
        source = tag('small', ' ', tag('a', t('aus Hausgeldabrechnung'), href=f"/documents?id={item['DocumentID']}")) \
            if item['DocumentID'] else None
        if not editable:
            lines.append(layout.row([
                '✔' if item['IsIncluded'] else '–',
                join([item['Label'] + (f" ({item['UnitAbbreviation']})" if item['UnitAbbreviation'] else ''), without, source]),
                (money.fmt(item['BookedCents']), 'num'), (money.fmt(item['AmountCents']), 'num'),
                letter.key_label(item['AllocationKey'], item['MeterType']), (money.fmt(item['LaborCents']), 'num'), '']))
            continue
        lines.append(tag('tr',
                         tag('td', tag('input', type='checkbox', name='IsIncluded', value='1', form=form_id,
                                       checked=bool(item['IsIncluded']), title=t('in die Abrechnung aufnehmen'))),
                         tag('td', tag('input', name='Label', value=item['Label'], form=form_id, maxlength=120),
                             without, source),
                         tag('td', money.fmt(item['BookedCents']), cls='num'),
                         tag('td', tag('input', name='AmountCents', value=money.form_value(item['AmountCents']),
                                       form=form_id, cls='warnColor' if differs else None, size=9), cls='colAmount'),
                         tag('td', tag('div', _select('AllocationKey', keys, item['AllocationKey'], form=form_id),
                                       _select('MeterType', meter_types, item['MeterType'], t('Zählerart'), form_id),
                                       _select('UnitID', units, item['UnitID'], t('Einheit (direkt)'), form_id),
                                       cls='keyRow')),
                         tag('td', tag('input', name='LaborCents', value=money.form_value(item['LaborCents'])
                                       if item['LaborCents'] else '', form=form_id, size=7), cls='colAmount'),
                         tag('td', tag('form', forms.hidden(settlement=current['ID'], id=item['ID'], back=back),
                                       tag('button', '💾', type='submit', cls='action-icon', title=t('Zeile speichern')),
                                       method='post', action='/settlements/item/save', id=form_id),
                             layout.post_button('✖', '/settlements/item/delete',
                                                {'settlement': current['ID'], 'id': item['ID'], 'back': back}, icon=True,
                                                confirm=t('Diesen Posten aus der Abrechnung entfernen?')), cls='nowrap')))
    parts = [layout.table(['', 'Kostenart', ('gebucht', 'num'), ('angesetzt', 'num'), 'Umlageschlüssel',
                           ('Lohnanteil', 'num'), ''], lines, cls='splitTable', empty='Keine umlagefähigen Kosten gebucht.')]
    if editable:
        cost_types = [(r['ID'], r['Name']) for r in req.db.q(
            'SELECT ID, Name FROM CostTypes WHERE IsAllocatable = 1 AND IsActive = 1 ORDER BY SortOrder')]
        parts.append(tag('details', tag('summary', t('Posten von Hand hinzufügen')),
                         tag('form', forms.hidden(settlement=current['ID'], back=back),
                             tag('div', _select('CostTypeID', cost_types, None),
                                 tag('input', name='AmountCents', placeholder=t('Betrag'), size=9),
                                 _select('AllocationKey', keys, 'living_area'),
                                 _select('MeterType', meter_types, '', t('Zählerart')),
                                 _select('UnitID', units, '', t('Einheit (direkt)')),
                                 tag('input', name='LaborCents', placeholder=t('Lohnanteil'), size=7),
                                 tag('input', type='hidden', name='IsIncluded', value='1'),
                                 layout.button('Hinzufügen', 'blue', small=True), cls='rowWithObjects'),
                             method='post', action='/settlements/item/save')))
        parts.append(tag('div', layout.post_button('Kosten neu aus den Buchungen holen', '/settlements/rebuild',
                                                   {'id': current['ID'], 'back': back}, 'gray'),
                         cls='rowWithObjects'))
        parts.append(layout.hint(t('„gebucht“ ist die Summe der Buchungen mit Leistungszeitraum in der Abrechnung. '
                                   '„angesetzt“ geht in die Abrechnung; ein abweichender Betrag bleibt beim Neuholen stehen. '
                                   'Kosten, die auf eine Einheit gebucht sind, gehen direkt an diese Einheit.')))
    return layout.box(parts, title='Kostenposten')


def _statements_box(req: Request, computed: dict):
    """The statements of the property manager that belong to this object, with the way to take their positions."""
    current = computed['settlement']
    documents = settlement.statement_documents(req.db, current['ID'])
    if not documents and computed['property']['OwnershipType'] != 'Condominium':
        return None
    editable = current['Status'] == 'draft' and layout.need_write(req)
    lines = []
    for doc in documents:
        taken = f"{doc['Taken']} {t('Posten übernommen')}" if doc['Taken'] else t('noch nichts übernommen')
        action = layout.link_button('Erneut übernehmen' if doc['Taken'] else 'Posten übernehmen',
                                    f"/settlements/statement?id={current['ID']}&document={doc['ID']}", small=True) \
            if editable else ''
        lines.append(layout.row([tag('a', doc['Description'] or doc['FileName'], href=f"/documents?id={doc['ID']}"),
                                 (fmt_date(doc['DocumentDate']), 'nowrap'), taken, action]))
    return layout.box(
        layout.table(['Abrechnung der Hausverwaltung', 'Datum', 'Stand', ''], lines, cls='plainTable',
                     empty='Zu diesem Objekt ist keine Hausgeldabrechnung abgelegt.'),
        [layout.hint(hint) for hint in computed['hints']],
        layout.hint(t('Eine Hausgeldabrechnung unter „Dokumente“ hochladen und dort der Einheit zuordnen. Ihre umlagefähigen '
                      'Posten kommen von hier als direkte Kosten der Einheit in diese Abrechnung. Was die Hausverwaltung '
                      'nicht abrechnet, etwa die Grundsteuer, kommt aus den eigenen Buchungen dazu.')),
        title='Aus der Hausgeldabrechnung')


def _crossing_box(req: Request, computed: dict):
    """Costs whose period reaches beyond the statement: what is counted here, and what it would be by days."""
    pages = {'Document': '/documents', 'Transaction': '/transactions', 'Booking': '/transactions/journal'}
    found = settlement.crossing(req.db, computed['settlement']['ID'])
    lines = [layout.row([
        tag('a', cost['Label'], href=f"{pages[cost['Kind']]}?id={cost['ID']}&year=all"),
        (f"{fmt_date(cost['PeriodFrom'])} – {fmt_date(cost['PeriodTo'])}", 'nowrap'), (money.fmt(cost['AmountCents']), 'num'),
        (money.fmt(cost['ShareCents']), 'num'), (money.fmt(cost['BookedCents']), 'num')])
        for cost in found]
    if not lines:
        return None
    return layout.box(
        layout.table(['Kosten', 'Zeitraum', ('Betrag', 'num'), ('nach Tagen hier', 'num'), ('hier gebucht', 'num')], lines,
                     cls='plainTable'),
        layout.hint(t('Eine Buchung zählt ganz dort, wo ihr Zeitraum beginnt, ohne Zeitraum am Tag der Zahlung. Aufteilen lässt '
                      'sie sich an der Kontobewegung, oder der richtige Betrag kommt von Hand in „angesetzt“. Nennt die '
                      'Rechnung eigene Teilbeträge, gelten diese.')),
        title='Zeitraum über die Abrechnung hinaus',
        attention=computed['settlement']['Status'] == 'draft' and any(cost['IsOpen'] for cost in found))


def _statement_page(req: Request, settlement_id, document_id, status: int = 200):
    """The positions of one statement of the property manager, to choose what goes into the draft."""
    db = req.db
    current = settlement.get(db, settlement_id)
    doc = db.get('Documents', document_id)
    found = receipts.statement_of(db, doc) if doc is not None else None
    if found is None or doc['ID'] not in {d['ID'] for d in settlement.statement_documents(db, settlement_id)}:
        raise NotFound('document')
    units = properties.units_of(db, current['PropertyID'])
    linked = {doc['PropertyID']} | {r['EntityID'] for r in db.q(
        "SELECT EntityID FROM DocumentLinks WHERE DocumentID = ? AND EntityType = 'Property'", (doc['ID'],))}
    chosen = req.q_id('unit') or next((u['ID'] for u in units if u['ID'] in linked), units[0]['ID'] if len(units) == 1 else None)
    cost_types = [dict(r) for r in db.q('SELECT ID, Name, IsAllocatable FROM CostTypes WHERE IsActive = 1 ORDER BY SortOrder')]
    passes = {r['ID'] for r in cost_types if r['IsAllocatable']}
    options = [(r['ID'], r['Name']) for r in cost_types if r['IsAllocatable']]
    lines = []
    for index, position in enumerate(found.positions):
        can = position.cost_type_id in passes
        part = position.allocatable_cents
        amount = part if part is not None else position.share_cents if can else 0
        said = '–' if part is None else t('ja') if part == position.share_cents and part else t('nein') if not part \
            else t('teilweise')
        lines.append(tag('tr',
                         tag('td', tag('input', type='checkbox', name='take', value=index, checked=bool(amount and can),
                                       title=t('in die Abrechnung übernehmen'))),
                         tag('td', tag('input', name=f'label{index}', value=position.label, maxlength=120),
                             tag('span', position.quote, cls='quote')),
                         tag('td', money.fmt(position.total_cents) if position.total_cents is not None else '', cls='num'),
                         tag('td', position.key),
                         tag('td', money.fmt(position.share_cents), cls='num'),
                         tag('td', said),
                         tag('td', tag('input', name=f'amount{index}', value=money.form_value(amount), size=9),
                             cls='colAmount'),
                         tag('td', _select(f'type{index}', options, position.cost_type_id if can else '', '–'))))
    notes = [tag('p', note, cls='warnColor') for note in found.notes]
    if found.sums_ok:
        notes.append(tag('p', t('Die Summen des Papiers stimmen mit den gelesenen Zeilen überein.'), cls='successColor'))
    back = f"/settlements?id={current['ID']}"
    form = tag('form', forms.hidden(settlement=current['ID'], document=doc['ID'], count=len(found.positions)),
               tag('div', tag('label', t('Einheit'), ' ', _select('unit', [(u['ID'], u['Abbreviation']) for u in units],
                                                                  chosen, '–' if len(units) > 1 else None)),
                   layout.button('Gewählte Posten übernehmen') if found.positions else None,
                   layout.link_button('Zurück zur Abrechnung', back, 'gray'), cls='rowWithObjects'),
               layout.table(['', 'Posten (mit Fundstelle)', ('Kosten des Hauses', 'num'), 'Schlüssel', ('Anteil', 'num'),
                             'umlagefähig laut Papier', ('angesetzt', 'num'), 'Kostenart'], lines, cls='splitTable',
                            empty='In diesem Dokument wurde keine Kostentabelle gefunden.'),
               method='post', action='/settlements/statement/apply')
    body = tag('div', layout.box(
        tag('h2', f"{t('Posten übernehmen')}: {doc['Description'] or doc['FileName']}"),
        layout.hint([f"{current['Title']} · ", tag('a', t('Dokument öffnen'), href=f"/file/document?id={doc['ID']}",
                                                   target='_blank')]),
        notes, form,
        layout.hint(t('Angekreuzt ist, was das Papier als umlagefähig ausweist und einer umlagefähigen Kostenart '
                      'zugeordnet werden konnte. „angesetzt“ geht als direkte Kosten der Einheit in die Abrechnung; '
                      'die Kosten des Hauses und der Schlüssel erscheinen im Anschreiben an den Mieter. Was aus '
                      'demselben Dokument schon übernommen war, wird ersetzt.'))), cls='gridMain')
    return layout.page(req, 'settlements', body, 'Posten übernehmen', status=status)


@route('GET', '/settlements/statement')
def statement_page(req: Request):
    return _statement_page(req, req.q_id(), req.q_id('document'))


@route('POST', '/settlements/statement/apply')
def statement_apply(req: Request):
    db = req.db
    settlement_id, document_id = req.f_id('settlement'), req.f_id('document')
    doc = db.get('Documents', document_id)
    found = receipts.statement_of(db, doc) if doc is not None else None
    if found is None or doc['ID'] not in {d['ID'] for d in settlement.statement_documents(db, settlement_id)}:
        raise NotFound('document')
    if req.f('count') != str(len(found.positions)):
        raise ValidationError('Das Dokument wurde inzwischen neu gelesen. Bitte die Seite neu laden.')
    lines = []
    for raw in req.f_all('take'):
        if not raw.isdigit() or int(raw) >= len(found.positions):
            raise ValidationError('Unbekannter Posten.')
        position = found.positions[int(raw)]
        try:
            amount = money.parse(req.f(f'amount{raw}'))
        except ValueError:
            raise ValidationError(f'„{position.label}“: Der Betrag ist nicht lesbar.') from None
        lines.append({'CostTypeID': req.f_id(f'type{raw}'), 'Label': req.f(f'label{raw}')[:120] or position.label,
                      'AmountCents': amount, 'SourceTotalCents': position.total_cents, 'SourceKey': position.key})
    count = settlement.add_statement_items(db, settlement_id, document_id, req.f_id('unit'), lines)
    req.flash(f"{count} {t('Posten übernommen.')}")
    return redirect(f'/settlements?id={settlement_id}')


def _address_note(row: dict, recipient) -> Safe:
    """A letter that will not arrive: whose address is missing and what stands in it instead. The name leads to the contact."""
    if recipient.is_known:                                  # by now; the letter was filed before
        text = 'Die neue Anschrift steht noch nicht im Anschreiben. Dafür die Abrechnung wieder öffnen und neu abschließen.'
    elif not recipient.contact['Street']:
        text = 'Die Anschrift fehlt noch. Im Anschreiben steht keine.'
    elif recipient.left:
        text = 'Die neue Anschrift fehlt noch. Im Anschreiben steht die von {unit}, Mietende {day}.'
    else:
        text = 'Die Anschrift fehlt noch. Im Anschreiben steht die von {unit}.'
    left = recipient.left
    return tag('p', tag('a', contacts.display_name(recipient.contact), href=f"/contacts?id={recipient.contact['ID']}"), ': ',
               t(text).format(unit=left.unit if left else row['unit']['Abbreviation'], day=fmt_date(left.until) if left else ''),
               cls='warnColor')


def _unit_note(lease: dict) -> Safe:
    """A lease of that time at the whole object: the statement goes by units and does not count it."""
    return tag('p', tag('a', leases.who(lease), href=f"/leases?id={lease['ID']}"), ': ',
               t('Der Mietvertrag hängt am ganzen Objekt und nicht an einer Einheit. Hier zählt er deshalb nicht mit.'), ' ',
               tag('a', t('Einheit zuordnen'), href=f"/properties?id={lease['PropertyID']}#without-unit"), cls='warnColor')


def _head_box(req: Request, computed: dict) -> Safe:
    current = computed['settlement']
    back = f"/settlements?id={current['ID']}"
    writable = layout.need_write(req)
    buttons = []
    if writable and current['Status'] == 'draft':
        buttons = [layout.button('Speichern'),
                   layout.post_button('Abschließen und PDFs ablegen', '/settlements/finalize', {'id': current['ID']},
                                      'green', t('Die Abrechnung abschließen? Für jeden Mietvertrag wird ein PDF erzeugt '
                                                 'und als Dokument abgelegt. Die Posten sind danach gesperrt.'), small=False),
                   layout.post_button('Löschen', '/settlements/delete', {'id': current['ID']}, 'red',
                                      t('Diese Abrechnung löschen?'), small=False)]
    elif writable:
        buttons = [layout.post_button('Wieder öffnen', '/settlements/reopen', {'id': current['ID'], 'back': back}, 'orange',
                                      t('Die Abrechnung wieder öffnen? Die abgelegten PDFs werden entfernt und beim '
                                        'nächsten Abschließen neu erzeugt.'), small=False)]
    deadline = to_date(add_months(current['PeriodTo'], 13)) - datetime.timedelta(days=1)
    late = datetime.date.today() > deadline and current['Status'] == 'draft'
    rule = t('Hinweis: Eine Betriebskostenabrechnung muss dem Mieter in der Regel innerhalb von zwölf Monaten '
             'nach Ende des Abrechnungszeitraums zugehen, hier bis zum')
    notes = [tag('p', f"{rule} {deadline.strftime('%d.%m.%Y')}.", cls='warnColor' if late else 'hint')]
    notes += map(_unit_note, computed['without_unit'])
    notes += [tag('p', warning, cls='warnColor') for warning in computed['warnings']]
    notes += [_address_note(row, recipient) for row, recipient in settlement.undeliverable(req.db, computed)]
    if current['Status'] == 'draft':
        form = tag('form', forms.hidden(id=current['ID']), tag('div', buttons, cls='rowWithObjects'),
                   forms.render(HEAD_FIELDS, current), method='post', action='/settlements/update')
    else:
        form = tag('div', tag('div', buttons, cls='rowWithObjects'),
                   layout.hint(f"{t('Abgeschlossen am')} {fmt_date((current['FinalizedAt'] or '')[:10])} · "
                               f"{t(ADVANCE_MODES[current['AdvanceMode']])}"))
    period = f"{fmt_date(current['PeriodFrom'])} – {fmt_date(current['PeriodTo'])} ({computed['period_days']} {t('Tage')})"
    return layout.box(tag('h2', current['Title']), layout.hint(f"{computed['property']['Abbreviation']} · {period}"),
                      form, notes)


def _new_box(req: Request, values=None, errors=None) -> Safe:
    year = datetime.date.today().year - 1
    period = req.period()
    if period:
        year = int(period[0][:4])
    values = values or {'PropertyID': req.q_id('property') or req.property_filter(), 'PeriodFrom': f'{year}-01-01',
                        'PeriodTo': f'{year}-12-31', 'AdvanceMode': 'paid'}
    return layout.box(tag('form', forms.render(_new_fields(req.db), values, errors),
                          layout.button('Abrechnung anlegen') if layout.need_write(req) else None,
                          layout.hint(t('Die Abrechnung sammelt alle umlagefähigen Kosten, die für diesen Zeitraum auf das '
                                        'Objekt oder seine Einheiten gebucht sind, und verteilt sie nach den '
                                        'Umlageschlüsseln auf die Mietverträge. Leerstand und Eigennutzung trägt '
                                        'der Eigentümer.')),
                          method='post', action='/settlements/create'), title='Neue Nebenkostenabrechnung')


def _page(req: Request, selected=None, values=None, errors=None, status: int = 200):
    db = req.db
    menu2 = join([layout.property_select(req), tag('span', cls='spacer'),
                  layout.link_button('Neue Abrechnung', '/settlements?new=1', small=True)])
    left = [_list(req, selected)]
    if selected:
        computed = settlement.compute(db, selected)
        stored = {}
        for result in settlement.results(db, selected):
            if result['LeaseID'] and result['DocumentID']:
                stored[f"L{result['LeaseID']}"] = result['DocumentID']
        left.append(_results(req, computed, stored))
        right = [_head_box(req, computed), _statements_box(req, computed), _crossing_box(req, computed), _items_box(req, computed)]
    else:
        right = [_new_box(req, values, errors)]
    return layout.page(req, 'settlements', layout.two_columns(left, right, even=True), 'Abrechnungen', menu2,
                       period=True, status=status)


@route('GET', '/settlements')
def page(req: Request):
    selected = req.q_id()
    if selected and req.db.get('Settlements', selected) is None:
        selected = None
    return _page(req, None if req.q('new') else selected)


@route('POST', '/settlements/create')
def create(req: Request):
    fields = _new_fields(req.db)
    values, errors = forms.parse(fields, req)
    if not errors:
        try:
            new_id = settlement.create(req.db, values['PropertyID'], values['PeriodFrom'], values['PeriodTo'],
                                       values['AdvanceMode'])
        except ValidationError as error:
            errors[error.field or '_'] = error.message
        else:
            req.flash(t('Abrechnung angelegt. Bitte Posten und Schlüssel prüfen.'))
            return redirect(f'/settlements?id={new_id}')
    req.flash(forms.first_error(errors, fields), 'error')
    return _page(req, None, values, errors, 400)


@route('POST', '/settlements/update')
def update(req: Request):
    values, errors = forms.parse(HEAD_FIELDS, req)
    if errors:
        raise ValidationError(forms.first_error(errors, HEAD_FIELDS))
    settlement.update(req.db, req.f_id(), values['Title'], values['AdvanceMode'], values['Notes'])
    req.flash(t('Gespeichert.'))
    return redirect(f'/settlements?id={req.f_id()}')


@route('POST', '/settlements/rebuild')
def rebuild(req: Request):
    settlement.rebuild_items(req.db, req.f_id())
    req.flash(t('Die Kosten wurden neu aus den Buchungen geholt.'))
    return redirect(req.back('/settlements'))


@route('POST', '/settlements/item/save')
def item_save(req: Request):
    settlement_id = req.f_id('settlement')
    values = {'AllocationKey': req.f('AllocationKey'), 'MeterType': req.f('MeterType'), 'UnitID': req.f_id('UnitID'),
              'IsIncluded': 1 if req.f('IsIncluded') == '1' else 0, 'CostTypeID': req.f_id('CostTypeID')}
    if req.f('Label'):
        values['Label'] = req.f('Label')[:120]
    try:
        values['AmountCents'] = money.parse(req.f('AmountCents'))
        values['LaborCents'] = money.parse(req.f('LaborCents')) if req.f('LaborCents') else 0
    except ValueError:
        raise ValidationError('Der Betrag ist nicht lesbar.') from None
    settlement.save_item(req.db, settlement_id, req.f_id(), values)
    return redirect(req.back(f'/settlements?id={settlement_id}'))


@route('POST', '/settlements/item/delete')
def item_delete(req: Request):
    settlement.delete_item(req.db, req.f_id('settlement'), req.f_id())
    return redirect(req.back('/settlements'))


@route('POST', '/settlements/finalize')
def finalize(req: Request):
    settlement_id = req.f_id()
    computed = settlement.finalize(req.db, settlement_id)
    count = sum(map(settlement.has_letter, computed['rows']))
    req.flash(f"{t('Abgeschlossen')}: {count} {t('Abrechnungen als PDF abgelegt')}.")
    return redirect(f'/settlements?id={settlement_id}')


@route('POST', '/settlements/reopen')
def reopen(req: Request):
    settlement.reopen(req.db, req.f_id())
    req.flash(t('Die Abrechnung ist wieder ein Entwurf.'))
    return redirect(req.back('/settlements'))


@route('POST', '/settlements/delete')
def delete(req: Request):
    settlement.delete(req.db, req.f_id())
    req.flash(t('Gelöscht.'))
    return redirect('/settlements')


@route('GET', '/settlements/pdf')
def pdf(req: Request):
    """Preview of one tenant's statement, generated from the current draft and not stored."""
    computed = settlement.compute(req.db, req.q_id())
    row = next((r for r in computed['rows'] if r['slot'].key == req.q('slot') and r['lease']), None)
    if row is None:
        raise NotFound('slot')
    data = letter.build(req.db, computed, row, datetime.date.today().isoformat())
    return download(data, 'application/pdf', f"Vorschau {row['unit']['Abbreviation']}.pdf", inline=True)
