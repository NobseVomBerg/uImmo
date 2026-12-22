# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Page *Mietverträge*: leases with their tenants, the history of the rent and the tenant account."""
import datetime

from .. import contacts, files, leases, money, properties, receipts
from ..errors import NotFound, ValidationError
from ..i18n import t
from ..util import MONTH_NAMES, fmt_date, to_date
from . import blocks, forms, layout
from .html import join, tag
from .http import Request, redirect, route

TERM_FIELDS = [
    forms.Field('ValidFrom', 'Gültig ab', 'date', True),
    forms.Field('ColdRentCents', 'Kaltmiete', 'money'),
    forms.Field('OperatingAdvanceCents', 'Betriebskosten-Vorauszahlung', 'money'),
    forms.Field('HeatingAdvanceCents', 'Heizkosten-Vorauszahlung', 'money'),
    forms.Field('OtherCents', 'Sonstiges (Stellplatz, Zuschläge)', 'money'),
    forms.Field('Persons', 'Personen', 'int'),
]


def _fields(db, new: bool) -> list:
    people = contacts.options(db)
    fields = [
        forms.Field('PropertyID', 'Einheit', 'select', True, properties.options(db, units_only=True)),
        forms.Field('Tenant1', 'Hauptmieter', 'select', True, people),
        forms.Field('Tenant2', 'Weiterer Mieter', 'select', choices=people),
        forms.Field('Tenant3', 'Weiterer Mieter', 'select', choices=people),
        forms.Field('IsOwnUse', 'Eigennutzung', 'bool',
                    help='Der Eigentümer nutzt die Einheit selbst. Als Hauptmieter den Eigentümer wählen. Seine '
                         'Personen zählen bei der Umlage mit; sein Anteil bleibt bei ihm, ein Anschreiben gibt es nicht.'),
        forms.Field('Reference', 'Vertragsnummer / Kennung', max_length=60,
                    help='Steht sie im Verwendungszweck, wird die Zahlung diesem Vertrag vorgeschlagen.'),
        forms.Field('StartDate', 'Mietbeginn', 'date', True),
        forms.Field('EndDate', 'Mietende', 'date', help='Leer bei laufendem Vertrag.'),
        forms.Field('DepositCents', 'Kaution', 'money'),
        forms.Field('PaymentDay', 'Zahltag im Monat', 'int'),
        forms.Field('Notes', 'Zusatzinfos', 'textarea', max_length=2000),
    ]
    if new:
        fields[7:7] = [f for f in TERM_FIELDS if f.name != 'ValidFrom']
    return fields


def _status(lease, today: str):
    if lease['StartDate'] > today:
        return layout.badge(t('künftig'), 'blue')
    if lease['EndDate'] and lease['EndDate'] < today:
        return layout.badge(t('beendet'), 'gray')
    return layout.badge(t('aktiv'), 'green')


def _list(req: Request, selected):
    today = datetime.date.today().isoformat()
    selected_property = req.property_filter()
    scope = properties.scope_ids(req.db, selected_property) if selected_property else None
    found = leases.list_all(req.db, property_ids=scope, period=req.period())
    for lease in found:
        lease['Term'] = leases.term_at(req.db, lease['ID'], today)
    order = layout.Sorting(req, {
        'Einheit': lambda l: l['Abbreviation'], 'Mieter': leases.who, 'Beginn': (lambda l: l['StartDate'], True),
        'Ende': lambda l: l['EndDate'], 'Miete gesamt': (lambda l: leases.total_of(l['Term']) if l['Term'] else None, True),
        'Status': lambda l: 'b' if l['StartDate'] > today else 'c' if l['EndDate'] and l['EndDate'] < today else 'a'}, 'Einheit')
    rows = []
    for lease in order.apply(found):
        term = lease['Term']
        rows.append(layout.row([
            lease['Abbreviation'], leases.who(lease), (fmt_date(lease['StartDate']), 'nowrap'),
            (fmt_date(lease['EndDate']) or t('laufend'), 'nowrap'),
            (money.fmt(leases.total_of(term)) if term else '', 'num'), _status(lease, today),
            layout.edit_icon(f"/leases?id={lease['ID']}")], f"/leases?id={lease['ID']}", lease['ID'] == selected))
    return layout.table(['Einheit', 'Mieter', 'Beginn', 'Ende', ('Miete gesamt', 'num'), 'Status', ''], rows,
                        empty='Keine Mietverträge im gewählten Zeitraum.', sorting=order)


def _terms_box(req: Request, lease):
    back = f"/leases?id={lease['ID']}"
    lines = []
    for term in leases.terms(req.db, lease['ID']):
        cells = [(fmt_date(term['ValidFrom']), 'nowrap'), (money.fmt(term['ColdRentCents']), 'num'),
                 (money.fmt(term['OperatingAdvanceCents']), 'num'), (money.fmt(term['HeatingAdvanceCents']), 'num'),
                 (money.fmt(term['OtherCents']), 'num'), (money.fmt(leases.total_of(term)), 'num'),
                 (term['Persons'], 'num')]
        if layout.need_write(req):
            cells.append(layout.post_button('✖', '/leases/term/delete', {'id': term['ID'], 'back': back}, icon=True,
                                            confirm=t('Diese Miethöhe löschen?')))
        lines.append(layout.row(cells))
    parts = [layout.table(['Gültig ab', ('Kaltmiete', 'num'), ('BK-VZ', 'num'), ('HK-VZ', 'num'), ('Sonstiges', 'num'),
                           ('Gesamt', 'num'), ('Pers.', 'num'), ''], lines, cls='plainTable',
                          empty='Noch keine Miethöhe eingetragen.')]
    if layout.need_write(req):
        parts.append(tag('details', tag('summary', t('Neue Miethöhe eintragen (Mietanpassung)')),
                         tag('form', forms.hidden(lease=lease['ID'], back=back),
                             forms.render(TERM_FIELDS, {'Persons': 1}, prefix='term_'),
                             layout.button('Miethöhe speichern', 'blue', small=True),
                             method='post', action='/leases/term/save')))
    return layout.box(parts, title='Miethöhe im Zeitverlauf')


def _account_box(req: Request, lease):
    period = req.period()
    year = int(period[0][:4]) if period else datetime.date.today().year
    lines, due, paid = [], 0, 0
    for row in leases.account(req.db, lease, year):
        month = to_date(row['Month'])
        due += row['DueCents']
        paid += row['PaidCents']
        lines.append(layout.row([f'{MONTH_NAMES[month.month - 1]} {month.year}', (money.fmt(row['DueCents']), 'num'),
                                 (money.fmt(row['PaidCents']), 'num'),
                                 (tag('span', money.fmt(row['DiffCents']),
                                      cls='errorColor' if row['DiffCents'] < 0 else None), 'num')],
                                cls='row-ok' if row['DiffCents'] >= 0 else 'row-open'))
    if lines:
        lines.append(layout.row([t('Summe'), (money.fmt(due), 'num'), (money.fmt(paid), 'num'),
                                 (money.fmt(paid - due), 'num')], cls='sum'))
    return layout.box(layout.table(['Monat', ('Soll', 'num'), ('Ist', 'num'), ('Differenz', 'num')], lines,
                                   cls='plainTable', empty='In diesem Jahr ist nichts fällig und nichts gebucht.'),
                      layout.link_button('Buchungen zum Vertrag', f"/transactions/journal?lease={lease['ID']}", 'gray', small=True),
                      title=f"{t('Mieterkonto')} {year}")


# what the reader of a tenancy agreement calls a value -> the field of the form
READ_FIELDS = {'reference': 'Reference', 'start': 'StartDate', 'end': 'EndDate', 'cold_rent': 'ColdRentCents',
               'operating_advance': 'OperatingAdvanceCents', 'heating_advance': 'HeatingAdvanceCents',
               'other': 'OtherCents', 'deposit': 'DepositCents', 'persons': 'Persons'}


def _unit_of(db, doc):
    """The unit a document belongs to: the one it is linked to, else its own property - if that is
    a unit and not a house with units. None when the document names no single unit."""
    linked = [r['EntityID'] for r in db.q("SELECT EntityID FROM DocumentLinks WHERE DocumentID = ? AND "
                                          "EntityType = 'Property' ORDER BY EntityID", (doc['ID'],))]
    units = [p for p in dict.fromkeys(linked + [doc['PropertyID']]) if p and not properties.has_units(db, p)]
    return units[0] if len(units) == 1 else None


def _read_values(db, doc, reading) -> dict:
    """The values a tenancy agreement puts into the form of a new lease."""
    values = {'PropertyID': _unit_of(db, doc)}
    if reading is None:
        return values
    values.update({field: reading.get(name) for name, field in READ_FIELDS.items() if name in reading.fields})
    for position, contact_id in enumerate(reading.get('tenants', [])[:3], 1):
        values[f'Tenant{position}'] = contact_id
    if not values['PropertyID']:
        values['PropertyID'] = reading.get('property_id')
    return values


def _document_box(req: Request, doc, reading):
    """Above the form of a new lease: which document fills it, and with what."""
    name = doc['Description'] or doc['OriginalName']
    parts = [layout.hint(t('Das Formular ist aus diesem Dokument vorbelegt. Bitte jede Angabe prüfen: Gespeichert wird '
                           'nur, was im Formular steht. Beim Speichern wird das Dokument mit dem Vertrag verknüpft.'))]
    if reading is not None:
        parts += blocks.lease_reading(req, reading)
    links = [layout.link_button('Dokument öffnen', f"/file/document?id={doc['ID']}", 'gray', small=True),
             layout.link_button('Zum Beleg', f"/documents?id={doc['ID']}&year=all", 'gray', small=True),
             layout.link_button('Ohne Dokument anlegen', '/leases?new=1', 'gray', small=True)]
    if reading is not None and reading.tenant_text and 'tenants' not in reading.fields and layout.need_write(req):
        links.insert(2, layout.link_button('Kontakt anlegen', '/contacts?new=1', small=True))
    return layout.box(parts, tag('div', links, cls='rowWithObjects'), title=f"{t('Vorbelegt aus')} „{name}“")


def _open_documents_box(req: Request):
    """On the empty form: the uploaded tenancy agreements that belong to no lease yet."""
    unit = req.q_id('property')
    scope = properties.scope_ids(req.db, unit) if unit and req.db.get('Properties', unit) else None
    rows = receipts.lease_documents(req.db, scope)[:8]
    if not rows:
        return None
    links = [layout.link_button(doc['Description'] or doc['OriginalName'],
                                f"/leases?new=1&document={doc['ID']}" + (f'&property={unit}' if scope else ''), small=True)
             for doc in rows]
    return layout.box(layout.hint(t('Hochgeladene Mietverträge, zu denen es noch keinen Vertrag gibt. Ein Klick belegt das '
                                    'Formular mit dem vor, was sich aus dem Dokument lesen ließ.')),
                      tag('div', links, cls='rowWithObjects'), title='Aus einem Dokument vorbelegen')


def _page(req: Request, selected=None, values=None, errors=None, status: int = 200, document=None):
    """``document``: the tenancy agreement a new lease is filled from."""
    db = req.db
    lease = leases.get(db, selected) if selected else None
    doc = None
    if document and not lease:
        doc = db.get('Documents', document)
        if doc is None:
            raise NotFound('document')
        doc = dict(doc)
    reading = receipts.lease_of(db, doc) if doc else None
    if values is None:
        if lease:
            values = dict(lease)
            for position, tenant in enumerate(leases.tenants(db, lease['ID'])[:3], 1):
                values[f'Tenant{position}'] = tenant['ID']
        else:
            values = {'PropertyID': None, 'PaymentDay': 3, 'Persons': 1}
            if doc:
                values.update({name: value for name, value in _read_values(db, doc, reading).items() if value is not None})
            wanted = req.q_id('property')
            if wanted and not (values['PropertyID'] and properties.has_units(db, wanted)):
                values['PropertyID'] = wanted           # the page of a unit asked for it; a house leaves it to the document
    buttons = []
    if layout.need_write(req):
        buttons = [layout.button('Speichern')]
        if lease:
            buttons += [layout.button('Löschen', 'red', formaction='/leases/delete', formnovalidate=True,
                                      data_confirm=t('Diesen Mietvertrag wirklich löschen?')),
                        blocks.with_files_checkbox()]
    form = tag('form', forms.hidden(id=lease['ID'] if lease else None, document=doc['ID'] if doc else None),
               tag('h2', leases.label(db, lease) if lease else t('Neuer Mietvertrag')),
               tag('div', buttons, cls='rowWithObjects'),
               forms.render(_fields(db, lease is None), values, errors),
               method='post', action='/leases/save')
    right = [layout.box(form)]
    if doc:
        right.insert(0, _document_box(req, doc, reading))
    elif not lease and layout.need_write(req):
        right.append(_open_documents_box(req))
    if lease:
        back = f"/leases?id={lease['ID']}"
        right += [_terms_box(req, lease), _account_box(req, lease),
                  blocks.documents(req, 'Lease', lease['ID'], back), blocks.pictures(req, 'Lease', lease['ID'], back)]
    menu2 = join([layout.property_select(req), tag('span', cls='spacer'),
                  layout.link_button('Neuer Mietvertrag', '/leases?new=1', small=True)])
    return layout.page(req, 'leases', layout.two_columns(_list(req, selected), right), 'Mietverträge', menu2,
                       period=True, status=status)


@route('GET', '/leases')
def page(req: Request):
    selected = req.q_id()
    if selected and req.db.get('Leases', selected) is None:
        selected = None
    return _page(req, selected, document=req.q_id('document'))


@route('POST', '/leases/save')
def save(req: Request):
    lease_id = req.f_id()
    document = req.f_id('document') if lease_id is None else None
    if document and req.db.get('Documents', document) is None:
        raise NotFound('document')
    fields = _fields(req.db, lease_id is None)
    values, errors = forms.parse(fields, req)
    if not errors:
        row = {name: values[name] for name in ('PropertyID', 'Reference', 'StartDate', 'EndDate', 'Notes', 'IsOwnUse')}
        row['DepositCents'] = values['DepositCents'] or 0
        row['PaymentDay'] = values['PaymentDay'] or 3
        tenants = [values['Tenant1'], values['Tenant2'], values['Tenant3']]
        try:
            with req.db.tx():
                saved = leases.save(req.db, lease_id, row, tenants)
                if lease_id is None:
                    leases.save_term(req.db, saved, None, {
                        'ValidFrom': row['StartDate'], 'Persons': values['Persons'] if values['Persons'] is not None else 1,
                        **{f.name: values[f.name] or 0 for f in TERM_FIELDS if f.kind == 'money'}})
                if document:
                    files.add_link(req.db, 'Documents', document, 'Lease', saved, rename=False)
        except ValidationError as error:
            errors[{'Tenants': 'Tenant1'}.get(error.field, error.field) or '_'] = error.message
        else:
            files.refresh_names_of(req.db, 'Lease', saved)
            req.flash(t('Gespeichert.') + (' ' + t('Das Dokument ist mit dem Vertrag verknüpft.') if document else ''))
            return redirect(f'/leases?id={saved}')
    req.flash(forms.first_error(errors, fields), 'error')
    return _page(req, lease_id, values, errors, 400, document=document)


@route('POST', '/leases/delete')
def delete(req: Request):
    removed = blocks.delete_entity(req, 'Lease', req.f_id(), leases.delete)
    req.flash(t('Gelöscht.') + (f' {removed} ' + t('Dateien mitgelöscht.') if removed else ''))
    return redirect('/leases')


@route('POST', '/leases/term/save')
def term_save(req: Request):
    values, errors = forms.parse(TERM_FIELDS, req, prefix='term_')
    if errors:
        raise ValidationError(forms.first_error(errors, TERM_FIELDS))
    for field in TERM_FIELDS:
        if field.kind == 'money':
            values[field.name] = values[field.name] or 0
    values['Persons'] = values['Persons'] if values['Persons'] is not None else 1
    leases.save_term(req.db, req.f_id('lease'), None, values)
    req.flash(t('Miethöhe gespeichert.'))
    return redirect(req.back('/leases'))


@route('POST', '/leases/term/delete')
def term_delete(req: Request):
    leases.delete_term(req.db, req.f_id())
    return redirect(req.back('/leases'))
