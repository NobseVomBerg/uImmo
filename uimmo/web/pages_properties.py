# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Page *Objekte*: whole objects and their units, with owners, leases, accounts, pictures and documents."""
from .. import contacts, files, leases, money, properties, receipts
from ..choices import OBJECT_TYPES, OWNERSHIP_TYPES
from ..errors import ValidationError
from ..i18n import t
from ..util import fmt_date
from . import blocks, forms, layout
from .html import join, tag
from .http import Request, redirect, route


def _fields(db, property_id=None) -> list:
    parents = [(p['ID'], properties.label(p)) for p in properties.tree(db) if not p['Depth'] and p['ID'] != property_id]
    return [
        forms.Field('OwnershipType', 'Eigentumsform', 'select', True, list(OWNERSHIP_TYPES.items()), empty_label=None),
        forms.Field('ParentID', 'Gehört zu', 'select', choices=parents,
                    help='Nur für Einheiten: das Objekt, in dem sie liegen. Leer bei einer neuen Einheit: '
                         'Das Gebäude wird als WEG mit angelegt.'),
        forms.Field('ObjectType', 'Objektart', 'select', True, list(OBJECT_TYPES.items()), empty_label=None),
        forms.Field('Abbreviation', 'Kürzel', required=True, max_length=40,
                    help='Kurz und eindeutig, zum Beispiel Ort und Hausnummer. Steht in Dateinamen.'),
        forms.Field('Name', 'Bezeichnung', max_length=120),
        forms.Field('Street', 'Straße und Hausnummer', max_length=120),
        forms.Field('PostalCode', 'PLZ', max_length=10, short=True),
        forms.Field('City', 'Ort', max_length=80),
        forms.Field('Country', 'Land', max_length=60),
        forms.Field('Location', 'Lage im Haus', max_length=80, help='Für Einheiten, zum Beispiel „1. OG links“.'),
        forms.Field('LandArea', 'Grundstücksfläche (m²)', 'decimal', help='Pflicht für ganze Objekte. Bei Einheiten aus dem Anteil berechnet.'),
        forms.Field('LivingArea', 'Wohnfläche (m²)', 'decimal'),
        forms.Field('UsableArea', 'Nutzfläche (m²)', 'decimal'),
        forms.Field('Share', 'Miteigentumsanteil', 'int', help='Für Teileigentum: Anteil an der Summe der Anteile des Objekts.'),
        forms.Field('ShareTotal', 'Summe der Anteile', 'int', help='Für ganze Objekte, auch für ein mit angelegtes Gebäude. Üblich sind 1.000 oder 10.000.'),
        forms.Field('Rooms', 'Zimmer', 'decimal'),
        forms.Field('ConstructionYear', 'Baujahr', 'int'),
        forms.Field('Notes', 'Zusatzinfos', 'textarea', max_length=2000),
        forms.Field('IsActive', 'Aktiv', 'bool'),
    ]


def _fields_for(db, prop, shown_from) -> list:
    """The fields of the form. At the street of a unit stands whose address it is; ``shown_from``: the
    object whose address fills an empty form."""
    fields = _fields(db, prop['ID'] if prop else None)
    street = next(f for f in fields if f.name == 'Street')
    if prop and prop['ParentID']:
        building = properties.get(db, prop['ParentID'])
        if prop['Street']:
            place = f"{building['Street']}, {building['PostalCode']} {building['City']}".strip(', ')
            street.help = t('Eigene Anschrift. Das Gebäude {name}: {place}.').format(
                name=building['Abbreviation'], place=place or t('ohne Anschrift'))
        else:
            street.help = t('Wie das Gebäude {name}. Ändern, wenn die Einheit eine andere Hausnummer oder Straße hat.').format(
                name=building['Abbreviation'])
    elif shown_from:
        street.help = t('Vom Gebäude {name}. Ändern, wenn die Einheit eine andere Hausnummer oder Straße hat.').format(
            name=shown_from['Abbreviation'])
    return fields


HELP_ID = 'propertyHelp'


def _help(req: Request, is_open: bool):
    """The short help of the form: what to create for a house and what for a flat."""
    def lead(text, href):
        return tag('a', tag('b', t(text)), href=href) if layout.need_write(req) else tag('b', t(text))

    return layout.help_box(HELP_ID, 'Was lege ich an?', [
        [lead('Eigenes Haus:', '/properties?new=1'), ' ',
         t('ein Objekt mit „Alleineigentum“. Wohnungen darin kommen über „Neue Einheit“ dazu; ohne Einheiten gilt '
           'das Haus selbst als vermietbar.')],
        [lead('Wohnung in einer WEG:', '/properties?new=1&as=unit'), ' ',
         t('Eigentumsform „Einheit“, „Gehört zu“ leer lassen, Miteigentumsanteil angeben. Das Gebäude wird mit '
           'angelegt; was dort fehlt, lässt sich später ergänzen. Die anderen Wohnungen braucht es nicht.')],
    ], is_open)


def _menu2(req: Request):
    kind = req.choice('kind', ('', 'tops', 'units'))
    return join([
        layout.view_toggle(req), ' ',
        tag('a', t('alle'), href=req.url(kind='', id=None), cls='pill active' if not kind else 'pill'),
        tag('a', t('nur Objekte'), href=req.url(kind='tops', id=None), cls='pill active' if kind == 'tops' else 'pill'),
        tag('a', t('nur Einheiten'), href=req.url(kind='units', id=None), cls='pill active' if kind == 'units' else 'pill'),
        tag('span', cls='spacer'), layout.link_button('Neues Objekt', '/properties?new=1', small=True)])


def _list(req: Request, selected):
    compact = layout.is_compact(req)
    kind = req.choice('kind', ('', 'tops', 'units'))
    rows, props = [], properties.tree(req.db)
    for prop in props:
        place = properties.address(req.db, prop)
        prop['Address'] = f"{place['Street']}, {place['PostalCode']} {place['City']}".strip(', ')
    total = {p['ID']: p['ShareTotal'] for p in props}
    columns = {'Kürzel': lambda p: p['Abbreviation'], 'Art': lambda p: OBJECT_TYPES.get(p['ObjectType'], ''),
               'Bezeichnung': lambda p: p['Name'] or p['Location'], 'Anschrift': lambda p: p['Address'],
               'Wohnfl.': (lambda p: p['LivingArea'], True)}
    if not compact:
        columns.update({'Nutzfl.': (lambda p: p['UsableArea'], True),
                        'Anteil': (lambda p: p['Share'] / total[p['ParentID']] if p['Share'] and p['ParentID'] else None, True)})
    order = layout.Sorting(req, columns, 'Kürzel')
    if kind:
        shown = order.apply([p for p in props if bool(p['Depth']) == (kind == 'units')])
    else:           # the units stay below their object, each group in the chosen order
        shown = [p for top in order.apply([p for p in props if not p['Depth']])
                 for p in [top] + order.apply([u for u in props if u['ParentID'] == top['ID']])]
    for prop in shown:
        cells = []
        if not compact:
            cells.append(blocks.thumb(files.main_picture(req.db, 'Property', prop['ID'])))
        cells += [prop['Abbreviation'],
                  f"{OBJECT_TYPES.get(prop['ObjectType'], '')}"
                  + ('' if prop['Depth'] else f" · {OWNERSHIP_TYPES[prop['OwnershipType']]}"),
                  prop['Name'] or prop['Location'],
                  prop['Address'],
                  (forms.decimal_text(prop['LivingArea']), 'num')]
        if not compact:
            cells += [(forms.decimal_text(prop['UsableArea']), 'num'),
                      (f"{prop['Share']} / " + str(properties.get(req.db, prop['ParentID'])['ShareTotal'])
                       if prop['Share'] and prop['ParentID'] else '', 'num'),
                      prop['Notes'][:60]]
        cells.append(layout.edit_icon(f"/properties?id={prop['ID']}"))
        rows.append(layout.row(cells, f"/properties?id={prop['ID']}", prop['ID'] == selected,
                               ' '.join(c for c in ('child' if prop['Depth'] else '', '' if prop['IsActive'] else 'inactive') if c)))
    headings = ([''] if not compact else []) + ['Kürzel', 'Art', 'Bezeichnung', 'Anschrift', ('Wohnfl.', 'num')]
    if not compact:
        headings += [('Nutzfl.', 'num'), ('Anteil', 'num'), 'Zusatzinfos']
    return layout.table(headings + [''], rows, cls='listTable compact' if compact else 'listTable', sorting=order)


def _weg_owners_box(req: Request, prop):
    """The owners of a condominium are those of its flats: shown here by flat, entered there. An owner that
    was once entered at the building itself is named and can be removed."""
    db, lines = req.db, []

    def cells(owner) -> list:
        return [tag('a', owner['Company'] or ', '.join(p for p in (owner['LastName'], owner['FirstName']) if p),
                    href=f"/contacts?id={owner['ContactID']}"), f"{owner['ShareNumerator']}/{owner['ShareDenominator']}",
                fmt_date(owner['FromDate']), fmt_date(owner['ToDate']) or t('laufend')]

    units = [u for u in properties.tree(db) if u['ParentID'] == prop['ID']]
    for unit in units:
        link = tag('a', unit['Abbreviation'], href=f"/properties?id={unit['ID']}")
        owners = properties.ownerships(db, property_id=unit['ID'])
        lines += [layout.row([link, *cells(owner), '']) for owner in owners] \
            or [layout.row([link, tag('span', t('noch keiner eingetragen'), cls='muted'), '', '', '', ''])]
    own = properties.ownerships(db, property_id=prop['ID'])
    for owner in own:
        remove = layout.post_button('✖', '/properties/ownership/remove', {'id': owner['ID'], 'back': f"/properties?id={prop['ID']}"},
                                    icon=True, confirm=t('Diesen Eigentümer vom Objekt lösen?')) if layout.need_write(req) else ''
        lines.append(layout.row([t('am Gebäude'), *cells(owner), remove]))
    return layout.box(layout.table(['Wohnung', 'Eigentümer', 'Anteil', 'seit (Kauf)', 'bis (Verkauf)', ''], lines, cls='plainTable',
                                   empty='Noch keine Wohnungen angelegt.'),
                      tag('p', t('Am Gebäude selbst ist ein Eigentümer eingetragen. Bei einer WEG gehört er an seine Wohnung.'),
                          cls='warnColor') if own else None,
                      layout.hint(t('Eigentümer einer WEG werden an ihrer Wohnung eingetragen.')), title='Eigentümer der Wohnungen')


def _owners_box(req: Request, prop):
    if prop['OwnershipType'] == 'Condominium':
        return _weg_owners_box(req, prop)
    back = f"/properties?id={prop['ID']}"
    lines = []
    for owner in properties.ownerships(req.db, property_id=prop['ID']):
        name = owner['Company'] or ', '.join(p for p in (owner['LastName'], owner['FirstName']) if p)
        cells = [tag('a', name, href=f"/contacts?id={owner['ContactID']}"),
                 f"{owner['ShareNumerator']}/{owner['ShareDenominator']}",
                 fmt_date(owner['FromDate']), fmt_date(owner['ToDate']) or t('laufend')]
        if layout.need_write(req):
            cells.append(layout.post_button('✖', '/properties/ownership/remove', {'id': owner['ID'], 'back': back},
                                            icon=True, confirm=t('Diesen Eigentümer vom Objekt lösen?')))
        lines.append(layout.row(cells))
    parts = [layout.table(['Eigentümer', 'Anteil', 'seit (Kauf)', 'bis (Verkauf)', ''], lines, cls='plainTable',
                          empty='Kein Eigentümer eingetragen.')]
    options = [tag('option', label, value=value) for value, label in contacts.options(req.db, 'IsOwner')]
    if layout.need_write(req) and not options:
        parts.append(layout.hint([t('Noch kein Kontakt ist als Eigentümer markiert. Das Häkchen „Eigentümer“ steht am'), ' ',
                                  tag('a', t('Kontakt'), href='/contacts'), '.']))
    elif layout.need_write(req):
        parts.append(tag('form', forms.hidden(property=prop['ID'], back=back),
                         tag('select', options, name='contact'),
                         tag('input', name='share', value='1/1', size=5, title=t('Anteil als Bruch, zum Beispiel 1/2')),
                         tag('input', type='date', name='from', title=t('Kaufdatum')),
                         tag('input', type='date', name='to', title=t('Verkaufsdatum')),
                         layout.button('Eigentümer zuordnen', 'blue', small=True),
                         method='post', action='/properties/ownership/add', cls='rowWithObjects'))
        parts.append(layout.hint(t('Zur Auswahl stehen die Kontakte mit dem Häkchen „Eigentümer“.')))
    return layout.box(parts, title='Eigentümer')


def _leases_box(req: Request, prop):
    scope = properties.scope_ids(req.db, prop['ID'])
    lines = [layout.row([tag('a', lease['Abbreviation'], href=f"/leases?id={lease['ID']}"), leases.who(lease),
                         fmt_date(lease['StartDate']), fmt_date(lease['EndDate']) or t('laufend'),
                         (money.fmt(leases.total_of(term)) if (term := leases.term_at(req.db, lease['ID'], '9999-12-31'))
                          else '', 'num')])
             for lease in leases.list_all(req.db, property_ids=scope)]
    buttons = []
    if layout.need_write(req):
        buttons = [layout.link_button('Neuer Mietvertrag', f"/leases?new=1&property={prop['ID']}", small=True)]
        # an uploaded tenancy agreement of this object that belongs to no lease yet fills the form
        for doc in receipts.lease_documents(req.db, scope)[:5]:
            buttons.append(layout.link_button(
                f"{t('Mietvertrag anlegen aus')} „{doc['Description'] or doc['OriginalName']}“",
                f"/leases?new=1&document={doc['ID']}&property={prop['ID']}", small=True))
    return layout.box(layout.table(['Einheit', 'Mieter', 'Beginn', 'Ende', ('Miete gesamt', 'num')], lines,
                                   cls='plainTable', empty='Keine Mietverträge.'),
                      tag('div', buttons, cls='rowWithObjects') if buttons else None, title='Mietverträge')


def _without_unit_box(req: Request, prop):
    """Leases from the time before the object had units: each with the units it can belong to."""
    found = leases.without_unit(req.db, prop['ID'])
    if not found:
        return None
    lines = []
    for lease in found:
        name, units = leases.who(lease), leases.free_units(req.db, lease)
        action = ''
        if not units:
            action = tag('span', t('In dieser Zeit hat jede Einheit schon einen Mietvertrag.'), cls='muted')
        elif layout.need_write(req):
            action = tag('form', forms.hidden(lease=lease['ID'], back=f"/properties?id={prop['ID']}"),
                         tag('select', tag('option', t('Einheit wählen'), value=''),
                             [tag('option', properties.label(unit), value=unit['ID']) for unit in units],
                             name='unit', required=True, aria_label=f"{t('Einheit für den Mietvertrag')} {name}"),
                         layout.button('Einheit zuordnen', 'green', small=True, aria_label=f"{t('Einheit zuordnen')}: {name}"),
                         method='post', action='/leases/unit', cls='rowWithObjects')
        time = f"{fmt_date(lease['StartDate'])} – {fmt_date(lease['EndDate'])}" if lease['EndDate'] \
            else f"{t('seit')} {fmt_date(lease['StartDate'])}"
        lines += [tag('p', tag('a', name, href=f"/leases?id={lease['ID']}"), f' · {time}'), action]
    return layout.box(
        tag('p', t('Das Objekt hat Einheiten. Ein Mietvertrag, der noch am ganzen Objekt hängt, zählt in der '
                   'Nebenkostenabrechnung nicht mit, und seine Einheit gilt als Leerstand.'), cls='warnColor'),
        lines,
        layout.hint(t('Miete und Kaution, die schon gebucht sind, gehen mit. War das ganze Objekt vermietet, bevor es Einheiten '
                      'hatte, bleibt der Vertrag hier.')),
        title='Mietvertrag ohne Einheit', id='without-unit', attention=any(not lease['EndDate'] for lease in found))


def _page(req: Request, selected=None, values=None, errors=None, status: int = 200):
    db = req.db
    req.period()
    prop = properties.get(db, selected) if selected else None
    # the object whose address stands in the form of a unit; saving must know it (see ``_save_address``)
    building = db.get('Properties', prop['ParentID'] if prop else req.q_id('parent') or req.f_id('address_of'))
    if values is None:
        values = dict(prop) if prop else {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Country': 'Deutschland',
                                         'ShareTotal': 10000, 'IsActive': 1, 'ParentID': req.q_id('parent')}
        if not prop and (values.get('ParentID') or req.q('as') == 'unit'):
            values.update(OwnershipType='Unit', ObjectType='Apartment')
        if prop:
            values.update(properties.address(db, prop))
        elif building is not None:
            values.update(properties.address(db, building))
    title = properties.label(prop) if prop else t('Neues Objekt')
    buttons = []
    if layout.need_write(req):
        buttons = [layout.button('Speichern', name='action', value='save')]
        if prop:
            buttons += [layout.button('Als neu speichern', 'blue', name='action', value='copy'),
                        layout.button('Löschen', 'red', formaction='/properties/delete', formnovalidate=True,
                                      data_confirm=t('Dieses Objekt wirklich löschen?')),
                        blocks.with_files_checkbox()]
    second = []
    if prop:
        top = properties.top_of(db, prop['ID'])
        second = [layout.link_button('Nebenkostenabrechnung erstellen', f"/settlements?new=1&property={top['ID']}", small=True),
                  layout.link_button('Umlageschlüssel', f"/masterdata/keys?property={top['ID']}", 'gray', small=True)
                  if properties.has_units(db, top['ID']) else None,
                  layout.link_button('Jahresübersicht', f"/transactions/year?property={top['ID']}", 'gray', small=True),
                  layout.link_button('Buchungen', f"/transactions/journal?property={prop['ID']}", 'gray', small=True)]
        if not prop['ParentID'] and layout.need_write(req):
            second.append(layout.link_button('Neue Einheit', f"/properties?new=1&parent={prop['ID']}", 'gray', small=True))
    notes = []
    if prop and prop['ParentID']:
        parent = properties.get(db, prop['ParentID'])
        land = properties.land_area_of_unit(prop, parent)
        if land is not None:
            notes.append(layout.hint(t('Grundstücksanteil nach Miteigentumsanteil: ') + forms.decimal_text(land) + ' m²'))
        if properties.missing(parent):
            notes.append(tag('p', tag('a', parent['Abbreviation'], href=f"/properties?id={parent['ID']}"), ': ',
                             t(properties.missing(parent)), cls='warnColor'))
    if prop and not prop['ParentID']:
        for hint in (properties.missing(prop), properties.area_hint(db, prop)):
            if hint:
                notes.append(tag('p', hint, cls='warnColor'))
    form = tag('form', forms.hidden(id=prop['ID'] if prop else None, address_of=building['ID'] if building else None),
               tag('div', tag('h2', title), layout.help_button(HELP_ID), cls='boxHead'),
               _help(req, is_open=not prop and db.val('SELECT 1 FROM Properties LIMIT 1') is None),
               tag('div', buttons, cls='rowWithObjects'), tag('div', second, cls='rowWithObjects'),
               forms.render(_fields_for(db, prop, building), values, errors), notes,
               method='post', action='/properties/save')
    right = [layout.box(form)]
    if prop:
        back = f"/properties?id={prop['ID']}"
        right[:0] = [_without_unit_box(req, prop), blocks.waiting_contracts(req, prop['ID'])]
        right += [_owners_box(req, prop), _leases_box(req, prop), blocks.bank_accounts(req, 'Property', prop['ID'], back),
                  blocks.pictures(req, 'Property', prop['ID'], back), blocks.documents(req, 'Property', prop['ID'], back)]
    return layout.page(req, 'properties', layout.two_columns(_list(req, selected), right), 'Objekte',
                       _menu2(req), period=True, status=status)


@route('GET', '/properties')
def page(req: Request):
    selected = req.q_id()
    if selected and req.db.get('Properties', selected) is None:
        selected = None
    return _page(req, selected)


def _drop_shown_address(req: Request, values: dict) -> None:
    """The form of a unit shows the address of its object. When the unit is moved to another object in
    the same form, that address is still in it - it is no address of the unit's own and must not
    become one."""
    shown = req.f_id('address_of')
    if values.get('OwnershipType') != 'Unit' or not values.get('ParentID') or shown in (None, values['ParentID']):
        return
    building = req.db.get('Properties', shown)
    if building is not None and values['Street'] and properties.same_address(values, building):
        for name in properties.BUILDING_ADDRESS:
            values[name] = ''


@route('POST', '/properties/save')
def save(req: Request):
    property_id = None if req.f('action') == 'copy' else req.f_id()
    fields = _fields(req.db, property_id)
    values, errors = forms.parse(fields, req)
    if not errors:
        brings_building = property_id is None and values.get('OwnershipType') == 'Unit' and not values.get('ParentID')
        before = req.db.get('Properties', property_id) if property_id else None
        typed = dict(values)                        # a refused form shows what was typed
        _drop_shown_address(req, values)
        try:
            saved = properties.save(req.db, property_id, values)
        except ValidationError as error:
            errors[error.field or '_'] = error.message
            values.update({name: typed[name] for name in properties.BUILDING_ADDRESS})
        else:
            files.refresh_names_of(req.db, 'Property', saved)
            message = t('Gespeichert.')
            if before is not None and not before['ParentID'] and any(
                    before[name] != values[name] for name in properties.BUILDING_ADDRESS):
                units = properties.followers(req.db, saved)
                if units:
                    message += ' ' + t('Die neue Anschrift gilt auch für: {names}.').format(
                        names=', '.join(units[:8]) + (' …' if len(units) > 8 else ''))
            if brings_building:
                building = properties.top_of(req.db, saved)
                message += ' ' + t('Das Gebäude „{name}“ wurde mit angelegt.').format(name=building['Abbreviation'])
                message += ' ' + t(properties.missing(building))
            elif property_id is None and values['ParentID'] and leases.without_unit(req.db, values['ParentID']):
                message += ' ' + t('Am Objekt {name} hängt noch ein Mietvertrag. Dort lässt er sich einer Einheit zuordnen.').format(
                    name=properties.get(req.db, values['ParentID'])['Abbreviation'])
            req.flash(message.strip())
            return redirect(f'/properties?id={saved}')
    req.flash(forms.first_error(errors, fields), 'error')
    return _page(req, req.f_id(), values, errors, 400)


@route('POST', '/properties/delete')
def delete(req: Request):
    removed = blocks.delete_entity(req, 'Property', req.f_id(), properties.delete)
    req.flash(t('Gelöscht.') + (f' {removed} ' + t('Dateien mitgelöscht.') if removed else ''))
    return redirect('/properties')


def _fraction(text: str):
    parts = text.replace(' ', '').split('/')
    if len(parts) == 1 and parts[0].isdigit():
        return int(parts[0]), 1
    if len(parts) == 2 and all(p.isdigit() for p in parts):
        return int(parts[0]), int(parts[1])
    raise ValidationError('Der Anteil ist kein Bruch wie 1/2.')


@route('POST', '/properties/ownership/add')
def ownership_add(req: Request):
    numerator, denominator = _fraction(req.f('share') or '1/1')
    contact = req.db.get('Contacts', req.f_id('contact'))
    if contact is not None and not contact['IsOwner']:          # a page opened before the mark was taken away
        raise ValidationError('Dieser Kontakt ist nicht als Eigentümer markiert.')
    prop = req.db.get('Properties', req.f_id('property'))
    if prop is not None and prop['OwnershipType'] == 'Condominium':
        raise ValidationError('Bei einer WEG werden die Eigentümer an ihrer Wohnung eingetragen.')
    properties.add_ownership(req.db, req.f_id('property'), req.f_id('contact'), numerator, denominator,
                             req.f('from') or None, req.f('to') or None)
    req.flash(t('Eigentümer zugeordnet.'))
    return redirect(req.back('/properties'))


@route('POST', '/properties/ownership/remove')
def ownership_remove(req: Request):
    properties.remove_ownership(req.db, req.f_id())
    return redirect(req.back('/properties'))
