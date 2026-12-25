# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Pages under *Stammdaten*: cost types, allocation keys per object, meters and their readings.

The bank accounts stand in the same submenu and have a module of their own, ``pages_accounts``.
"""
from .. import meters, properties
from ..billing import letter, settlement
from ..choices import ALLOCATION_KEYS, COST_GROUPS, COST_KINDS, METER_TYPES
from ..errors import NotFound, ValidationError
from ..i18n import t
from ..util import fmt_date
from . import forms, layout
from .html import join, tag
from .http import Request, redirect, route

SUBMENU = [('costs', '/masterdata', 'Kostenarten'), ('accounts', '/accounts', 'Konten'),
           ('keys', '/masterdata/keys', 'Umlageschlüssel je Objekt'), ('meters', '/masterdata/meters', 'Zähler')]
METER_CHOICES = [(key, f'{name} ({unit})') for key, (name, unit) in METER_TYPES.items()]

COST_FIELDS = [
    forms.Field('Name', 'Bezeichnung', required=True, max_length=80),
    forms.Field('Code', 'Kürzel', required=True, max_length=30, help='Eindeutig, Großbuchstaben. Vorbelegte Kürzel nicht ändern.'),
    forms.Field('Kind', 'Art', 'select', True, list(COST_KINDS.items()), empty_label=None),
    forms.Field('CostGroup', 'Gruppe', 'select', True, list(COST_GROUPS.items()), empty_label=None),
    forms.Field('IsAllocatable', 'Umlagefähig', 'bool', help='Geht in die Nebenkostenabrechnung ein.'),
    forms.Field('AllocationKey', 'Standard-Umlageschlüssel', 'select', True, list(ALLOCATION_KEYS.items()), empty_label=None),
    forms.Field('MeterType', 'Zählerart', 'select', choices=METER_CHOICES, help='Nur für den Schlüssel „Verbrauch“.'),
    forms.Field('BetrKVNo', 'Nr. in § 2 BetrKV', 'int'),
    forms.Field('Keywords', 'Stichwörter', 'textarea', max_length=600,
                help='Mit Komma getrennt. Wörter aus Verwendungszweck oder Dokument, die auf diese Kostenart zeigen.'),
    forms.Field('SortOrder', 'Reihenfolge', 'int'),
    forms.Field('IsActive', 'Aktiv', 'bool'),
]


def menu2(active: str, extra=None):
    return join([layout.submenu(SUBMENU, active), ' ', extra])


# ── cost types ───────────────────────────────────────────────────────────────

def _costs_page(req: Request, selected=None, values=None, errors=None, status: int = 200):
    db = req.db
    order = layout.Sorting(req, {
        'Kostenart': lambda c: c['Name'], 'Art': lambda c: COST_KINDS[c['Kind']],
        'Gruppe': lambda c: COST_GROUPS.get(c['CostGroup'], ''), 'umlagef.': (lambda c: c['IsAllocatable'], True),
        'Schlüssel': lambda c: letter.key_label(c['AllocationKey'], c['MeterType']) if c['IsAllocatable'] else '',
        'BetrKV': lambda c: c['BetrKVNo']})
    lines = []
    for row in order.apply(db.q('SELECT * FROM CostTypes ORDER BY SortOrder, ID')):
        lines.append(layout.row([row['Name'], COST_KINDS[row['Kind']], COST_GROUPS.get(row['CostGroup'], ''),
                                 '✔' if row['IsAllocatable'] else '',
                                 letter.key_label(row['AllocationKey'], row['MeterType']) if row['IsAllocatable'] else '',
                                 (row['BetrKVNo'] or '', 'num'), row['Keywords'][:50],
                                 layout.edit_icon(f"/masterdata?id={row['ID']}")], f"/masterdata?id={row['ID']}",
                                row['ID'] == selected, '' if row['IsActive'] else 'inactive'))
    left = layout.table(['Kostenart', 'Art', 'Gruppe', 'umlagef.', 'Schlüssel', ('BetrKV', 'num'), 'Stichwörter', ''],
                        lines, cls='listTable compact', sorting=order)
    current = db.get('CostTypes', selected) if selected else None
    if values is None:
        values = dict(current) if current else {'Kind': 'expense', 'CostGroup': 'other', 'AllocationKey': 'living_area',
                                               'IsActive': 1, 'SortOrder': 900}
    buttons = []
    if layout.need_write(req):
        buttons = [layout.button('Speichern')]
        if current:
            buttons.append(layout.button('Löschen', 'red', formaction='/masterdata/delete', formnovalidate=True,
                                         data_confirm=t('Diese Kostenart löschen? Das geht nur, solange nichts auf sie gebucht ist.')))
    form = tag('form', forms.hidden(id=current['ID'] if current else None),
               tag('h2', current['Name'] if current else t('Neue Kostenart')),
               tag('div', buttons, cls='rowWithObjects'), forms.render(COST_FIELDS, values, errors),
               layout.hint(t('Die umlagefähigen Kostenarten folgen § 2 der Betriebskostenverordnung. Ob eine Kostenart im '
                             'Einzelfall umgelegt werden darf, regelt der Mietvertrag.')),
               method='post', action='/masterdata/save')
    extra = join([tag('span', cls='spacer'), layout.link_button('Neue Kostenart', '/masterdata?new=1', small=True)])
    return layout.page(req, 'masterdata', layout.two_columns(left, [layout.box(form)]), 'Kostenarten',
                       menu2('costs', extra), status=status)


@route('GET', '/masterdata')
def costs(req: Request):
    return _costs_page(req, req.q_id())


@route('POST', '/masterdata/save')
def costs_save(req: Request):
    db = req.db
    cost_id = req.f_id()
    values, errors = forms.parse(COST_FIELDS, req)
    if not errors:
        values['Code'] = values['Code'].upper().replace(' ', '_')
        values['MeterType'] = values['MeterType'] or ''
        values['SortOrder'] = values['SortOrder'] or 900
        if db.one('SELECT 1 FROM CostTypes WHERE Code = ? AND ID IS NOT ?', (values['Code'], cost_id)):
            errors['Code'] = t('Dieses Kürzel gibt es schon.')
        elif values['AllocationKey'] == 'consumption' and not values['MeterType']:
            errors['MeterType'] = t('Der Schlüssel „Verbrauch“ braucht eine Zählerart.')
    if not errors:
        with db.tx():
            if cost_id:
                db.update('CostTypes', cost_id, values)
            else:
                cost_id = db.insert('CostTypes', values)
            db.log('update', 'CostTypes', cost_id, values['Code'])
        req.flash(t('Gespeichert.'))
        return redirect(f'/masterdata?id={cost_id}')
    req.flash(forms.first_error(errors, COST_FIELDS), 'error')
    return _costs_page(req, cost_id, values, errors, 400)


@route('POST', '/masterdata/delete')
def costs_delete(req: Request):
    import sqlite3
    try:
        with req.db.tx():
            req.db.delete('CostTypes', req.f_id())
    except sqlite3.IntegrityError:
        raise ValidationError('Auf diese Kostenart ist schon gebucht. Sie lässt sich nur auf „inaktiv“ setzen.') from None
    req.flash(t('Gelöscht.'))
    return redirect('/masterdata')


# ── allocation keys per object ───────────────────────────────────────────────

def _short(abbreviation: str, prefix: str) -> str:
    """A unit's abbreviation without the part it shares with its object ("Ahorn7-EG" -> "EG")."""
    rest = abbreviation[len(prefix):].lstrip('- ') if abbreviation.lower().startswith(prefix.lower()) else ''
    return rest or abbreviation


@route('GET', '/masterdata/keys')
def keys(req: Request):
    db = req.db
    tops = properties.options(db, tops_only=True)
    selected = req.q_id('property') or req.property_filter() or (tops[0][0] if tops else None)
    if selected and db.get('Properties', selected) is not None:
        selected = properties.top_of(db, selected)['ID']
    picker = tag('form', tag('select', [tag('option', label, value=value, selected=value == selected)
                                        for value, label in tops], name='property', data_autosubmit=True),
                 method='get', action='/masterdata/keys')
    lines, others, units = [], [], []
    if selected:
        own = {r['CostTypeID'] for r in db.q('SELECT CostTypeID FROM PropertyCostKeys WHERE PropertyID = ?', (selected,))}
        units = [dict(r) for r in db.q('SELECT ID, Abbreviation FROM Properties WHERE ParentID = ? '
                                       'ORDER BY Abbreviation COLLATE NOCASE, ID', (selected,))]
        prefix = properties.get(db, selected)['Abbreviation']
        left_out = settlement.exclusions(db, selected)
        for cost_type in db.q("SELECT * FROM CostTypes WHERE (IsAllocatable = 1 OR Kind = 'expense') AND IsActive = 1 ORDER BY SortOrder"):
            key, meter_type = settlement.key_for(db, selected, cost_type)
            form_id = f"key{cost_type['ID']}"
            cells = [cost_type['Name'], letter.key_label(*settlement.usual_key(cost_type))]
            out = left_out.get(cost_type['ID'], set())
            if layout.need_write(req):
                own_checks = tag('div', [
                    tag('label', tag('input', type='checkbox', name='without', value=unit['ID'], form=form_id,
                                     checked=unit['ID'] in out), ' ', _short(unit['Abbreviation'], prefix))
                    for unit in units], cls='checkRow') if len(units) > 1 else ''
            else:
                own_checks = ', '.join(_short(u['Abbreviation'], prefix) for u in units if u['ID'] in out)
            if layout.need_write(req):
                cells += [join([tag('select', [tag('option', label, value=value, selected=value == key)
                                               for value, label in ALLOCATION_KEYS.items() if value != 'direct'],
                                    name='AllocationKey', form=form_id),
                                tag('select', [tag('option', '–', value='')] + [
                                    tag('option', label, value=value, selected=value == meter_type)
                                    for value, label in METER_CHOICES], name='MeterType', form=form_id)]),
                          own_checks,
                          tag('form', forms.hidden(property=selected, cost_type=cost_type['ID']),
                              tag('button', '💾', type='submit', cls='action-icon', title=t('Speichern')),
                              method='post', action='/masterdata/keys/save', id=form_id)]
            else:
                cells += [letter.key_label(key, meter_type), own_checks, '']
            (lines if cost_type['IsAllocatable'] else others).append(
                layout.row(cells, cls='row-open' if cost_type['ID'] in own or out else ''))
    heads = ['Kostenart', 'Standard', 'Für dieses Objekt', 'Nimmt nicht teil', '']
    body = tag('div', layout.box(
        layout.table(heads, lines, cls='plainTable',
                     empty='Bitte zuerst ein Objekt anlegen.'),
        layout.hint(t('Hervorgehobene Zeilen weichen vom Standard ab. Der Schlüssel gilt für neue Abrechnungen dieses '
                      'Objekts; in einer Abrechnung lässt er sich je Posten noch ändern.')),
        layout.hint(t('„Nimmt nicht teil“: Die angekreuzte Einheit trägt von dieser Kostenart nichts, zum Beispiel '
                      'eine Wohnung mit eigenem Eingang nichts von der Treppenhausreinigung. Die übrigen Einheiten '
                      'teilen sich die Kosten. Das gilt für jede Abrechnung, die noch nicht abgeschlossen ist.'))
        if len(units) > 1 else None,
        title='Umlageschlüssel je Objekt'), layout.box(
        layout.table(heads, others, cls='plainTable'),
        layout.hint([t('Diese Kosten trägt kein Mieter. Ihr Schlüssel sagt, wie sich Kosten am ganzen Haus in der'), ' ',
                     tag('a', t('Jahresübersicht'), href=f'/transactions/year?property={selected}'), ' ',
                     t('auf vermietet, privat und Firma verteilen.')]),
        title='Nur für die Jahresübersicht') if others else None, cls='grid1Col gridMain')
    return layout.page(req, 'masterdata', body, 'Umlageschlüssel', menu2('keys', picker))


@route('POST', '/masterdata/keys/save')
def keys_save(req: Request):
    db = req.db
    property_id, cost_type_id = req.f_id('property'), req.f_id('cost_type')
    key, meter_type = req.f('AllocationKey'), req.f('MeterType')
    cost_type = db.get('CostTypes', cost_type_id)
    if db.get('Properties', property_id) is None or cost_type is None:
        raise NotFound('key')
    if key not in ALLOCATION_KEYS or key == 'direct':
        raise ValidationError('Bitte einen Umlageschlüssel wählen.')
    if key == 'consumption' and meter_type not in METER_TYPES:
        raise ValidationError('Der Schlüssel „Verbrauch“ braucht eine Zählerart.')
    if key != 'consumption':
        meter_type = ''
    without = [value for value in req.f_all('without') if value.isdigit()]
    with db.tx():
        db.execute('DELETE FROM PropertyCostKeys WHERE PropertyID = ? AND CostTypeID = ?', (property_id, cost_type_id))
        usual, usual_meter = settlement.usual_key(cost_type)
        if (key, meter_type) != (usual, usual_meter if key == 'consumption' else ''):
            db.execute('INSERT INTO PropertyCostKeys (PropertyID, CostTypeID, AllocationKey, MeterType) VALUES (?, ?, ?, ?)',
                       (property_id, cost_type_id, key, meter_type))
        settlement.set_exclusions(db, property_id, cost_type_id, without)
    req.flash(t('Gespeichert.'))
    return redirect(f'/masterdata/keys?property={property_id}')


# ── meters ───────────────────────────────────────────────────────────────────

def _meter_fields(db) -> list:
    return [
        forms.Field('PropertyID', 'Objekt / Einheit', 'select', True, properties.options(db)),
        forms.Field('MeterType', 'Zählerart', 'select', True, METER_CHOICES, empty_label=None),
        forms.Field('Number', 'Zählernummer', max_length=60),
        forms.Field('Notes', 'Zusatzinfos', max_length=200),
        forms.Field('IsActive', 'Aktiv', 'bool'),
    ]


READING_FIELDS = [forms.Field('ReadingDate', 'Ablesedatum', 'date', True),
                  forms.Field('Value', 'Zählerstand', 'decimal', True),
                  forms.Field('Notes', 'Bemerkung', max_length=200)]


def _meters_page(req: Request, selected=None, values=None, errors=None, status: int = 200):
    db = req.db
    chosen = req.property_filter()
    scope = properties.scope_ids(db, chosen) if chosen else None
    order = layout.Sorting(req, {
        'Objekt': lambda m: m['Abbreviation'], 'Art': lambda m: METER_TYPES[m['MeterType']][0], 'Nummer': lambda m: m['Number'],
        'Stände': (lambda m: m['ReadingCount'], True), 'Letzter Stand': (lambda m: m['LastDate'], True)}, 'Objekt')
    lines = []
    for meter in order.apply(meters.list_all(db, scope)):
        lines.append(layout.row([meter['Abbreviation'], METER_TYPES[meter['MeterType']][0], meter['Number'],
                                 (meter['ReadingCount'], 'num'),
                                 f"{forms.decimal_text(meter['LastValue'])} {METER_TYPES[meter['MeterType']][1]} "
                                 f"({fmt_date(meter['LastDate'])})" if meter['LastDate'] else '',
                                 layout.edit_icon(f"/masterdata/meters?id={meter['ID']}")],
                                f"/masterdata/meters?id={meter['ID']}", meter['ID'] == selected,
                                '' if meter['IsActive'] else 'inactive'))
    left = layout.table(['Objekt', 'Art', 'Nummer', ('Stände', 'num'), 'Letzter Stand', ''], lines,
                        empty='Noch keine Zähler.', sorting=order)
    meter = meters.get(db, selected) if selected else None
    if values is None:
        values = dict(meter) if meter else {'IsActive': 1, 'MeterType': 'water', 'PropertyID': chosen}
    buttons = []
    if layout.need_write(req):
        buttons = [layout.button('Speichern')]
        if meter:
            buttons.append(layout.button('Löschen', 'red', formaction='/masterdata/meters/delete', formnovalidate=True,
                                         data_confirm=t('Diesen Zähler mit allen Ständen löschen?')))
    form = tag('form', forms.hidden(id=meter['ID'] if meter else None),
               tag('h2', t('Zähler') if meter else t('Neuer Zähler')), tag('div', buttons, cls='rowWithObjects'),
               forms.render(_meter_fields(db), values, errors), method='post', action='/masterdata/meters/save')
    right = [layout.box(form)]
    if meter:
        back = f"/masterdata/meters?id={meter['ID']}"
        unit = METER_TYPES[meter['MeterType']][1]
        reading_lines = []
        for reading in meters.readings(db, meter['ID']):
            cells = [(fmt_date(reading['ReadingDate']), 'nowrap'), (forms.decimal_text(reading['Value']) + ' ' + unit, 'num'),
                     reading['Notes']]
            if layout.need_write(req):
                cells.append(layout.post_button('✖', '/masterdata/meters/reading/delete',
                                                {'id': reading['ID'], 'back': back}, icon=True))
            reading_lines.append(layout.row(cells))
        parts = [layout.table(['Datum', ('Stand', 'num'), 'Bemerkung', ''], reading_lines, cls='plainTable',
                              empty='Noch keine Zählerstände.')]
        if layout.need_write(req):
            parts.append(tag('form', forms.hidden(meter=meter['ID'], back=back), forms.render(READING_FIELDS, {}),
                             layout.button('Zählerstand eintragen', 'blue', small=True),
                             method='post', action='/masterdata/meters/reading/add'))
        parts.append(layout.hint(t('Für die Abrechnung nach Verbrauch zählt der Stand, der dem Beginn und dem Ende des '
                                   'Abrechnungszeitraums am nächsten liegt (bis 31 Tage Abstand).')))
        right.append(layout.box(parts, title='Zählerstände'))
    extra = join([layout.property_select(req), tag('span', cls='spacer'),
                  layout.link_button('Neuer Zähler', '/masterdata/meters?new=1', small=True)])
    return layout.page(req, 'masterdata', layout.two_columns(left, right), 'Zähler', menu2('meters', extra), status=status)


@route('GET', '/masterdata/meters')
def meters_page(req: Request):
    selected = req.q_id()
    if selected and req.db.get('Meters', selected) is None:
        selected = None
    return _meters_page(req, selected)


@route('POST', '/masterdata/meters/save')
def meters_save(req: Request):
    fields = _meter_fields(req.db)
    values, errors = forms.parse(fields, req)
    meter_id = req.f_id()
    if not errors:
        try:
            saved = meters.save(req.db, meter_id, values)
        except ValidationError as error:
            errors[error.field or '_'] = error.message
        else:
            req.flash(t('Gespeichert.'))
            return redirect(f'/masterdata/meters?id={saved}')
    req.flash(forms.first_error(errors, fields), 'error')
    return _meters_page(req, meter_id, values, errors, 400)


@route('POST', '/masterdata/meters/delete')
def meters_delete(req: Request):
    meters.delete(req.db, req.f_id())
    req.flash(t('Gelöscht.'))
    return redirect('/masterdata/meters')


@route('POST', '/masterdata/meters/reading/add')
def reading_add(req: Request):
    values, errors = forms.parse(READING_FIELDS, req)
    if errors:
        raise ValidationError(forms.first_error(errors, READING_FIELDS))
    meters.add_reading(req.db, req.f_id('meter'), values['ReadingDate'], values['Value'], values['Notes'])
    req.flash(t('Zählerstand eingetragen.'))
    return redirect(req.back('/masterdata/meters'))


@route('POST', '/masterdata/meters/reading/delete')
def reading_delete(req: Request):
    meters.delete_reading(req.db, req.f_id())
    return redirect(req.back('/masterdata/meters'))
