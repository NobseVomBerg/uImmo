# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Page *Abrechnungen*: operating cost statements from draft to the PDF per tenant."""
import datetime

from .. import money, properties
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
    lines = []
    for row in settlement.list_all(req.db, scope):
        lines.append(layout.row([
            row['Title'], row['Abbreviation'],
            (f"{fmt_date(row['PeriodFrom'])} – {fmt_date(row['PeriodTo'])}", 'nowrap'),
            layout.badge(t(SETTLEMENT_STATUS[row['Status']]), 'green' if row['Status'] == 'final' else 'orange')],
            f"/settlements?id={row['ID']}", row['ID'] == selected))
    return layout.table(['Abrechnung', 'Objekt', 'Zeitraum', 'Status'], lines, empty='Noch keine Abrechnung.')


def _results(req: Request, computed: dict, stored: dict) -> Safe:
    current = computed['settlement']
    lines, details = [], []
    for row in computed['rows']:
        slot = row['slot']
        if row['lease'] and not (row['cost_cents'] or row['advance_cents']):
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
                                 (money.fmt(row['advance_cents']) if row['lease'] else '', 'num'), (balance, 'num'), pdf],
                                cls='' if row['lease'] else 'inactive'))
        share_rows = [layout.row([
            line['item']['Label'], (money.fmt(line['item']['AmountCents']), 'num'),
            letter.key_label(line['share'].key, line['item']['MeterType']),
            (letter.basis_text(line['share'].key, line['share'].total_basis), 'num'),
            (letter.basis_text(line['share'].key, line['share'].own_basis), 'num'),
            (money.fmt(line['share'].cents), 'num')]) for line in row['lines']]
        months = max(1, round(slot.days / 30.4))
        note = layout.hint(f"{t('Rechnerisch je Monat')}: {money.fmt(round(row['cost_cents'] / months))}") if row['lease'] else None
        details.append(tag('details', tag('summary', f"{row['unit']['Abbreviation']} · {row['tenants']} · "
                                                       f"{money.fmt(row['cost_cents'])}"),
                           layout.table(['Kostenart', ('Gesamt', 'num'), 'Schlüssel', ('Basis gesamt', 'num'),
                                         ('Basis Anteil', 'num'), ('Betrag', 'num')], share_rows, cls='plainTable'),
                           note))
    lines.append(layout.row([t('Summe'), '', '', '', (money.fmt(computed['total_cents']), 'num'), '', '', ''], cls='sum'))
    summary = layout.hint(f"{t('Auf Mieter umgelegt')}: {money.fmt(computed['tenant_cents'])} · "
                          f"{t('Leerstand (Eigentümer)')}: {money.fmt(computed['vacancy_cents'])}")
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
        if not editable:
            lines.append(layout.row([
                '✔' if item['IsIncluded'] else '–', item['Label'] + (f" ({item['UnitAbbreviation']})" if item['UnitAbbreviation'] else ''),
                (money.fmt(item['BookedCents']), 'num'), (money.fmt(item['AmountCents']), 'num'),
                letter.key_label(item['AllocationKey'], item['MeterType']), (money.fmt(item['LaborCents']), 'num'), '']))
            continue
        lines.append(tag('tr',
                         tag('td', tag('input', type='checkbox', name='IsIncluded', value='1', form=form_id,
                                       checked=bool(item['IsIncluded']), title=t('in die Abrechnung aufnehmen'))),
                         tag('td', tag('input', name='Label', value=item['Label'], form=form_id, maxlength=120)),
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
    notes += [tag('p', warning, cls='warnColor') for warning in computed['warnings']]
    if current['Status'] == 'draft':
        form = tag('form', forms.hidden(id=current['ID']), tag('div', buttons, cls='rowWithObjects'),
                   forms.render(HEAD_FIELDS, current), method='post', action='/settlements/update')
    else:
        form = tag('div', tag('div', buttons, cls='rowWithObjects'),
                   layout.hint(f"{t('Abgeschlossen am')} {current['FinalizedAt'] or ''} · "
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
                                        'Umlageschlüsseln auf die Mietverträge. Leerstand trägt der Eigentümer.')),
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
        right = [_head_box(req, computed), _items_box(req, computed)]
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
    count = sum(1 for row in computed['rows'] if row['lease'])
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
