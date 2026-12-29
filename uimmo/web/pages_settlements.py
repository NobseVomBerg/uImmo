# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Page *Abrechnungen*: operating cost statements from draft to the PDF per tenant. What they make of the advances has a box of
its own (``pages_advances``)."""
import datetime
from urllib.parse import urlencode

from .. import banking, contacts, leases, money, properties, receipts
from ..billing import advances, letter, settlement
from ..choices import ADVANCE_MODES, SETTLEMENT_STATUS
from ..errors import NotFound, ValidationError
from ..i18n import t
from ..util import add_months, fmt_date, to_date
from . import blocks, forms, layout, pages_advances
from .html import Safe, join, tag
from .http import Request, download, redirect, route


def _today() -> str:
    return datetime.date.today().isoformat()


def _new_fields(db) -> list:
    return [
        forms.Field('PropertyID', 'Objekt', 'select', True, properties.options(db, tops_only=True)),
        forms.Field('PeriodFrom', 'Abrechnungszeitraum von', 'date', True),
        forms.Field('PeriodTo', 'bis', 'date', True),
        forms.Field('AdvanceMode', 'Vorauszahlungen', 'select', True, list(ADVANCE_MODES.items()), empty_label=None,
                    help='Gezahlt: was als Vorauszahlung gebucht ist. Vereinbart: was laut Mietvertrag fällig war.'),
    ]


STATEMENT = 'statement'         # the id of the one form of a draft; the fields of the positions name it
HEAD_FIELDS = [
    forms.Field('Title', 'Titel', required=True, max_length=150),
    forms.Field('AdvanceMode', 'Vorauszahlungen', 'select', True, list(ADVANCE_MODES.items()), empty_label=None),
    forms.Field('Notes', 'Interne Notiz', 'textarea', max_length=2000),
]


def _select(name: str, options, value, empty=None) -> Safe:
    items = [tag('option', empty, value='')] if empty is not None else []
    items += [tag('option', label, value=key, selected=str(key) == str(value if value is not None else ''))
              for key, label in options]
    return tag('select', items, name=name)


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
            meant = t('Nachzahlung') if row['balance_cents'] > 0 else t('Guthaben') if row['balance_cents'] < 0 else None
            balance = [tag('span', money.fmt(abs(row['balance_cents'])), cls='errorColor' if row['balance_cents'] > 0 else 'successColor'), ' ',
                       tag('span', meant, cls='quote') if meant else None]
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
        note = layout.hint(f"{t('Rechnerisch je Monat')}: {money.fmt(advances.per_month(computed, row))}") \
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
                                    ('Vorauszahlung', 'num'), ('Ergebnis', 'num'), ''], lines, cls='listTable splitTable'), summary, details,
                      title='Ergebnis je Nutzer')


def _shown(req: Request, typed: bool, name: str, stored) -> str:
    """What a field shows: what was typed in a form that is shown again, else what is stored."""
    return req.f(name) if typed else stored


def _items_box(req: Request, computed: dict, typed: bool = False) -> Safe:
    """The positions. Their fields belong to the one form of the draft (``STATEMENT``), so whichever button of the page is
    pressed, nothing that was typed gets lost."""
    current = computed['settlement']
    editable = current['Status'] == 'draft' and layout.need_write(req)
    units = [(u.id, u.label) for u in computed['units']]
    lines = []
    for item in computed['items']:
        number, name = item['ID'], item['Label']
        differs = item['AmountCents'] != item['BookedCents']
        without = tag('small', f" {t('ohne')} {', '.join(item['Excluded'])}") if item['Excluded'] else None
        source = tag('small', ' ', tag('a', t('aus Hausgeldabrechnung'), href=f"/documents?id={item['DocumentID']}")) \
            if item['DocumentID'] else None
        if not editable:
            lines.append(layout.row([
                '✔' if item['IsIncluded'] else '–',
                join([name + (f" ({item['UnitAbbreviation']})" if item['UnitAbbreviation'] else ''), without, source]),
                (money.fmt(item['BookedCents']), 'num'), (money.fmt(item['AmountCents']), 'num'),
                letter.key_label(item['AllocationKey'], item['MeterType']), (money.fmt(item['LaborCents']), 'num'), '']))
            continue
        lines.append(tag('tr',
                         tag('td', tag('input', type='hidden', name='item', value=number, form=STATEMENT),
                             tag('input', type='checkbox', name=f'IsIncluded{number}', value='1', form=STATEMENT,
                                 checked=_shown(req, typed, f'IsIncluded{number}', '1' if item['IsIncluded'] else '') == '1',
                                 title=t('in die Abrechnung aufnehmen'), aria_label=f"{name} {t('in die Abrechnung aufnehmen')}")),
                         tag('td', tag('input', name=f'Label{number}', value=_shown(req, typed, f'Label{number}', name), form=STATEMENT,
                                       maxlength=120, aria_label=f"{t('Bezeichnung')} {name}"), without, source),
                         tag('td', money.fmt(item['BookedCents']), cls='num'),
                         tag('td', tag('input', name=f'AmountCents{number}', form=STATEMENT, cls='warnColor' if differs else None, size=9,
                                       value=_shown(req, typed, f'AmountCents{number}', money.form_value(item['AmountCents'])),
                                       aria_label=f"{t('Angesetzter Betrag')} {name}"), cls='colAmount'),
                         tag('td', blocks.key_select(f'Key{number}', _shown(req, typed, f'Key{number}', blocks.key_value(
                             item['AllocationKey'], item['MeterType'], item['UnitID'])), name, units, STATEMENT)),
                         tag('td', tag('input', name=f'LaborCents{number}', form=STATEMENT, size=7, aria_label=f"{t('Lohnanteil')} {name}",
                                       value=_shown(req, typed, f'LaborCents{number}', money.form_value(item['LaborCents'])
                                                    if item['LaborCents'] else '')), cls='colAmount'),
                         tag('td', tag('button', '✖', type='submit', name='remove', value=number, form=STATEMENT, cls='action-icon',
                                       data_confirm=t('Diesen Posten aus der Abrechnung entfernen?'), title=t('Posten entfernen'),
                                       aria_label=f"{name} {t('entfernen')}"), cls='nowrap')))
    parts = [layout.table(['', 'Kostenart', ('gebucht', 'num'), ('angesetzt', 'num'), 'Umlageschlüssel',
                           ('Lohnanteil', 'num'), ''], lines, cls='splitTable', empty='Keine umlagefähigen Kosten gebucht.')]
    if editable:
        cost_types = [(row['ID'], row['Name']) for row in banking.cost_types(req.db, allocatable=True)]
        others = settlement.other_keys(req.db, current['ID'])
        if others:
            parts.append(tag('p', t('Hier anders verteilt als am Objekt eingestellt:'), ' ', ', '.join(
                f"{item['Label']} ({t('am Objekt gilt')} {blocks.key_name(key, meter)})" for item, key, meter in others), '. ',
                layout.button('Schlüssel des Objekts übernehmen', 'gray', small=True, name='do', value='keys', form=STATEMENT), cls='warnColor'))
        new = {name: _shown(req, typed, f'new{name}', '') for name in ('CostTypeID', 'AmountCents', 'Key', 'LaborCents')}
        parts.append(tag('details', tag('summary', t('Posten von Hand hinzufügen')),
                         tag('div', tag('select', [tag('option', label, value=value, selected=str(value) == new['CostTypeID'])
                                                   for value, label in cost_types], name='newCostTypeID', form=STATEMENT,
                                        aria_label=t('Kostenart des neuen Postens')),
                             tag('input', name='newAmountCents', value=new['AmountCents'], placeholder=t('Betrag'), size=9, form=STATEMENT,
                                 aria_label=t('Betrag des neuen Postens')),
                             blocks.key_select('newKey', new['Key'] or 'living_area', t('des neuen Postens'), units, STATEMENT),
                             tag('input', name='newLaborCents', value=new['LaborCents'], placeholder=t('Lohnanteil'), size=7, form=STATEMENT,
                                 aria_label=t('Lohnanteil des neuen Postens')),
                             layout.button('Hinzufügen', 'blue', small=True, form=STATEMENT), cls='rowWithObjects'),
                         open=bool(new['AmountCents'])))
        parts.append(tag('div', layout.button('Speichern', form=STATEMENT),
                         layout.button('Kosten neu aus den Buchungen holen', 'gray', small=True, name='do', value='rebuild', form=STATEMENT),
                         layout.link_button('Umlageschlüssel des Objekts', f"/masterdata/keys?property={current['PropertyID']}", 'gray', small=True),
                         cls='rowWithObjects'))
        parts.append(layout.hint(t('„gebucht“ ist die Summe der Buchungen mit Leistungszeitraum in der Abrechnung. '
                                   '„angesetzt“ geht in die Abrechnung; ein abweichender Betrag bleibt beim Neuholen stehen. '
                                   'Kosten, die auf eine Einheit gebucht sind, gehen direkt an diese Einheit. Ein Schlüssel, der hier '
                                   'gewählt ist, gilt nur für diese Abrechnung.')))
    return layout.box(parts, title='Kostenposten', id='items')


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
    options = [(row['ID'], row['Name']) for row in banking.cost_types(db, allocatable=True)]
    passes = dict(options)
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


def _advance_note(rows: list):
    """Letters that ask for all of the costs, and how to put that right (``settlement.without_advance``). The names lead to the
    leases."""
    if not rows:
        return None
    names = [tag('a', f"{row['unit']['Abbreviation']} · {row['tenants']}", href=f"/leases?id={row['lease']['ID']}#terms") for row in rows]
    said = t('Im Mietvertrag steht für diesen Zeitraum keine Vorauszahlung, das Anschreiben verlangt alle Kosten.') if len(rows) == 1 else \
        t('In den Mietverträgen steht für diesen Zeitraum keine Vorauszahlung, die Anschreiben verlangen alle Kosten.')
    return tag('p', join(names, ', '), f": {said} {t('Steckt sie in der Miete, bitte dort die Miethöhe aufteilen.')}", cls='warnColor')


def _loose_note(rows: list):
    """Rents that name no lease (``settlement.loose_payments``). The names lead to the leases, where they can be put right."""
    if not rows:
        return None
    names = [tag('a', f"{row['unit']['Abbreviation']} · {row['tenants']}", href=f"/leases?id={row['lease']['ID']}#loose") for row in rows]
    said = t('Mieten oder Vorauszahlungen sind ohne Mietvertrag gebucht. Was davon Vorauszahlung ist, fehlt hier noch.')
    return tag('p', join(names, ', '), f': {said}', cls='warnColor')


def _cable_note(req: Request, computed: dict):
    """Fees for cable or internet after June 2024 (``settlement.cable_fees``), and what can be done about them. A name leads to the
    payments of that time in the list of movements, where they can be booked otherwise in one go."""
    found = settlement.cable_fees(req.db, computed)
    if not found:
        return None
    names = []
    for item, late in found:
        name = item['Label'] + (f" ({item['UnitAbbreviation']})" if item['UnitAbbreviation'] else '')
        if item['BookedCents']:
            name = tag('a', name, href='/transactions?' + urlencode({
                'search': item['CostTypeName'], 'status': 'booked', 'account': '', 'property': computed['property']['ID'],
                'from': max(computed['first'].isoformat(), settlement.CABLE_AFTER), 'to': computed['last'].isoformat()}))
        names.append(join([name, '' if late in (None, item['AmountCents']) else f", {t('davon')} {money.fmt(late)} {t('ab Juli 2024')}"]))
    ways = []
    if layout.need_write(req) and computed['settlement']['Status'] == 'draft':
        ways = [t('Bitte auf eine nicht umlagefähige Kostenart buchen und die Kosten neu holen, oder hier nicht aufnehmen.')
                if any(item['BookedCents'] for item, _ in found) else t('Bitte hier nicht aufnehmen.'),
                t('Betriebsstrom, Prüfung der Antenne und Glasfaserbereitstellungsentgelt bleiben umlagefähig; heißt der Posten so, '
                  'entfällt dieser Hinweis.')]
    elif layout.need_write(req):
        ways = [t('Zum Ändern die Abrechnung wieder öffnen.')]
    said = t('Monatliche Gebühren für Kabel, Fernsehen und Internet sind seit Juli 2024 keine Betriebskosten mehr (§ 2 Nr. 15 BetrKV).')
    return tag('p', join(names, '; '), ': ', ' '.join([said, *ways]), cls='warnColor')


def _head_box(req: Request, computed: dict, advice, typed: bool = False) -> Safe:
    """``advice``: of ``advances.advise`` for a draft."""
    current = computed['settlement']
    back = f"/settlements?id={current['ID']}"
    writable = layout.need_write(req)
    buttons, stands = [], pages_advances.state(computed, advice, _today()) if advice else ('', '')
    if writable and current['Status'] == 'draft':
        question = t('Die Abrechnung abschließen? Für jeden Mietvertrag wird ein PDF erzeugt und als Dokument abgelegt. Die Posten sind '
                     'danach gesperrt.')
        buttons = [layout.button('Speichern'),
                   layout.button('Abschließen und PDFs ablegen', formaction='/settlements/finalize',
                                 data_confirm='\n\n'.join(filter(None, (question, stands[0])))),
                   layout.post_button('Löschen', '/settlements/delete', {'id': current['ID']}, 'red',
                                      t('Diese Abrechnung löschen?'), small=False)]
    elif writable:
        question = t('Die Abrechnung wieder öffnen? Die abgelegten PDFs werden entfernt und beim nächsten Abschließen neu erzeugt.')
        buttons = [layout.post_button('Wieder öffnen', '/settlements/reopen', {'id': current['ID'], 'back': back}, 'orange',
                                      '\n\n'.join(filter(None, (question, pages_advances.before_opening(current, _today())))), small=False)]
    deadline = to_date(add_months(current['PeriodTo'], 13)) - datetime.timedelta(days=1)
    late = to_date(_today()) > deadline and current['Status'] == 'draft'
    rule = t('Hinweis: Eine Betriebskostenabrechnung muss dem Mieter in der Regel innerhalb von zwölf Monaten '
             'nach Ende des Abrechnungszeitraums zugehen, hier bis zum')
    notes = [tag('p', f"{rule} {deadline.strftime('%d.%m.%Y')}.", cls='warnColor' if late else 'hint')]
    notes += map(_unit_note, computed['without_unit'])
    notes += [tag('p', warning, cls='warnColor') for warning in computed['warnings']]
    notes += [_address_note(row, recipient) for row, recipient in settlement.undeliverable(req.db, computed)]
    notes += [_advance_note(settlement.without_advance(req.db, computed))] if current['Status'] == 'draft' else []
    notes += [_loose_note(settlement.loose_payments(req.db, computed))] if current['Status'] == 'draft' else []
    notes.append(_cable_note(req, computed))
    notes += [pages_advances.pointer(*stands)] if buttons else []
    if current['Status'] == 'draft':
        head = {field.name: _shown(req, typed, field.name, current[field.name]) for field in HEAD_FIELDS}
        form = tag('form', forms.hidden(id=current['ID']), tag('div', buttons, cls='rowWithObjects'),
                   forms.render(HEAD_FIELDS, head), method='post', action='/settlements/update', id=STATEMENT)
    else:
        form = tag('div', tag('div', buttons, cls='rowWithObjects'),
                   layout.hint(f"{t('Abgeschlossen am')} {fmt_date((current['FinalizedAt'] or '')[:10])} · "
                               f"{t(ADVANCE_MODES[current['AdvanceMode']])}"))
    period = f"{fmt_date(current['PeriodFrom'])} – {fmt_date(current['PeriodTo'])} ({computed['period_days']} {t('Tage')})"
    return layout.box(tag('h2', current['Title']), layout.hint(f"{computed['property']['Abbreviation']} · {period}"),
                      form, notes)


def _new_box(req: Request, values=None, errors=None) -> Safe:
    year = to_date(_today()).year - 1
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


def _page(req: Request, selected=None, values=None, errors=None, status: int = 200, typed: bool = False):
    """``typed``: the form of a draft was refused; its fields show what was typed."""
    db, today = req.db, _today()
    menu2 = join([layout.property_select(req), tag('span', cls='spacer'),
                  layout.link_button('Neue Abrechnung', '/settlements?new=1', small=True)])
    left = [_list(req, selected)]
    if selected:
        computed = settlement.compute(db, selected)
        stored = {}
        for result in settlement.results(db, selected):
            if result['LeaseID'] and result['DocumentID']:
                stored[f"L{result['LeaseID']}"] = result['DocumentID']
        advice = advances.advise(db, computed, today) if computed['settlement']['Status'] == 'draft' else None
        left += [_results(req, computed, stored), pages_advances.draft_box(req, computed, advice, today, STATEMENT, typed) if advice else
                 pages_advances.final_box(req, computed['settlement'])]
        right = [_head_box(req, computed, advice, typed), _statements_box(req, computed), _crossing_box(req, computed),
                 _items_box(req, computed, typed)]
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


def _amount(req: Request, name: str, missing=None):
    if not req.f(name):
        return missing
    try:
        return money.parse(req.f(name))
    except ValueError:
        raise ValidationError('Der Betrag ist nicht lesbar.') from None


def _store(req: Request, settlement_id: int) -> None:
    """Store what the form of a draft holds: its head, all positions and one that is new."""
    db = req.db
    values, errors = forms.parse(HEAD_FIELDS, req)
    if errors:
        raise ValidationError(forms.first_error(errors, HEAD_FIELDS))
    settlement.update(db, settlement_id, values['Title'], values['AdvanceMode'], values['Notes'])
    named = {item['ID']: item['Label'] for item in settlement.items(db, settlement_id)}

    def put(item_id, called: str, more: dict) -> None:
        def field(name: str) -> str:
            return f'new{name}' if item_id is None else f'{name}{item_id}'

        key, meter_type, unit_id = blocks.read_key(req.f(field('Key')))
        values = {'AllocationKey': key, 'MeterType': meter_type, 'UnitID': unit_id, 'AmountCents': _amount(req, field('AmountCents')),
                  'LaborCents': _amount(req, field('LaborCents'), 0), **more}
        settlement.save_item(db, settlement_id, item_id, values)

    lines = [(int(text), named.get(int(text), ''), {'IsIncluded': int(req.f(f'IsIncluded{text}') == '1'),
                                                    'Label': req.f(f'Label{text}')[:120] or named.get(int(text), '')})
             for text in req.f_all('item') if text.isascii() and text.isdigit()]
    if req.f('newAmountCents'):
        lines.append((None, t('Neuer Posten'), {'CostTypeID': req.f_id('newCostTypeID'), 'IsIncluded': 1}))
    for item_id, called, more in lines:
        try:
            put(item_id, called, more)
        except ValidationError as error:
            raise ValidationError(f'{called}: {error.message}') from None


def _store_advances(req: Request, settlement_id: int) -> str:
    """Store what the letters are to say about the advance, once everything the costs depend on is. Returns it as a sentence."""
    db = req.db
    day, wanted = pages_advances.read_form(req)
    return pages_advances.stored(advances.choose(db, settlement.compute(db, settlement_id), day, wanted, _today()), day)


@route('POST', '/settlements/update')
def update(req: Request):
    """Everything on the page of a draft is saved at once, whichever of its buttons was pressed. ``do`` and ``remove`` say
    what the button is for besides."""
    db, settlement_id, wish, remove = req.db, req.f_id(), req.f('do'), req.f_id('remove')
    said, letters = 'Gespeichert.', ''
    try:
        with db.tx():
            _store(req, settlement_id)
            if remove:
                settlement.delete_item(db, settlement_id, remove)
                said = 'Gespeichert. Der Posten ist entfernt.'
            elif wish == 'rebuild':
                settlement.rebuild_items(db, settlement_id)
                said = 'Gespeichert. Die Kosten wurden neu aus den Buchungen geholt.'
            elif wish == 'keys':
                settlement.take_keys(db, settlement_id)
                said = 'Gespeichert. Verteilt wird jetzt, wie es am Objekt eingestellt ist.'
            if wish == 'advances' or pages_advances.is_changed(req):
                letters = _store_advances(req, settlement_id)
    except ValidationError as error:
        req.flash(error.message, 'error')
        return _page(req, settlement_id, status=400, typed=True)
    req.flash(f'{t(said)} {letters}'.strip())
    return redirect(f'/settlements?id={settlement_id}' + (
        '#advances' if wish == 'advances' else '#items' if remove or wish or req.f('newAmountCents') else ''))


@route('POST', '/settlements/finalize')
def finalize(req: Request):
    """Finish the statement as it stands on the page, with what was typed and not saved. The question before it says what the letters
    name as a new advance: if that is not true any more with what was typed, it has to be asked once more."""
    db, settlement_id = req.db, req.f_id()
    try:
        with db.tx():
            asked = advances.letters(settlement.compute(db, settlement_id)) if pages_advances.is_changed(req) else None
            _store(req, settlement_id)
            letters = _store_advances(req, settlement_id) if asked else ''
            if asked and advances.letters(settlement.compute(db, settlement_id)) != asked:
                req.flash(f"{t('Gespeichert, aber noch nicht abgeschlossen.')} {letters} {t('Bitte ansehen und noch einmal abschließen.')}", 'warn')
                return redirect(f'/settlements?id={settlement_id}#advances')
            computed = settlement.finalize(db, settlement_id, _today())
    except ValidationError as error:
        req.flash(error.message, 'error')
        return _page(req, settlement_id, status=400, typed=True)
    count, new = sum(map(settlement.has_letter, computed['rows'])), advances.letters(computed)[0]
    req.flash(f"{t('Abgeschlossen')}: {count} {t('Abrechnungen als PDF abgelegt')}."
              + ('' if not new else ' ' + t('Eine neue Vorauszahlung ist im Mietvertrag eingetragen.') if new == 1 else
                 ' ' + t('{count} neue Vorauszahlungen sind in den Mietverträgen eingetragen.').format(count=new)))
    return redirect(f'/settlements?id={settlement_id}')


@route('POST', '/settlements/reopen')
def reopen(req: Request):
    done = settlement.reopen(req.db, req.f_id(), _today())
    req.flash(' '.join(filter(None, (t('Die Abrechnung ist wieder ein Entwurf.'), pages_advances.taken_back(done)))))
    return redirect(req.back('/settlements'))


@route('POST', '/settlements/delete')
def delete(req: Request):
    settlement.delete(req.db, req.f_id(), _today())
    req.flash(t('Gelöscht.'))
    return redirect('/settlements')


@route('GET', '/settlements/pdf')
def pdf(req: Request):
    """Preview of one tenant's statement, generated from the current draft and not stored."""
    computed = settlement.compute(req.db, req.q_id())
    row = next((r for r in computed['rows'] if r['slot'].key == req.q('slot') and r['lease']), None)
    if row is None:
        raise NotFound('slot')
    data = letter.build(req.db, computed, row, _today())
    return download(data, 'application/pdf', f"Vorschau {row['unit']['Abbreviation']}.pdf", inline=True)
