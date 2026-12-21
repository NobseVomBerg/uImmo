# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Page *Mietverträge*: leases with their tenants, the history of the rent and the tenant account."""
import datetime

from .. import contacts, files, leases, money, properties
from ..errors import ValidationError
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
    rows = []
    for lease in leases.list_all(req.db, property_ids=scope, period=req.period()):
        term = leases.term_at(req.db, lease['ID'], today)
        rows.append(layout.row([
            lease['Abbreviation'], leases.who(lease), (fmt_date(lease['StartDate']), 'nowrap'),
            (fmt_date(lease['EndDate']) or t('laufend'), 'nowrap'),
            (money.fmt(leases.total_of(term)) if term else '', 'num'), _status(lease, today),
            layout.edit_icon(f"/leases?id={lease['ID']}")], f"/leases?id={lease['ID']}", lease['ID'] == selected))
    return layout.table(['Einheit', 'Mieter', 'Beginn', 'Ende', ('Miete gesamt', 'num'), 'Status', ''], rows,
                        empty='Keine Mietverträge im gewählten Zeitraum.')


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


def _page(req: Request, selected=None, values=None, errors=None, status: int = 200):
    db = req.db
    lease = leases.get(db, selected) if selected else None
    if values is None:
        if lease:
            values = dict(lease)
            for position, tenant in enumerate(leases.tenants(db, lease['ID'])[:3], 1):
                values[f'Tenant{position}'] = tenant['ID']
        else:
            values = {'PropertyID': req.q_id('property'), 'PaymentDay': 3, 'Persons': 1}
    buttons = []
    if layout.need_write(req):
        buttons = [layout.button('Speichern')]
        if lease:
            buttons += [layout.button('Löschen', 'red', formaction='/leases/delete', formnovalidate=True,
                                      data_confirm=t('Diesen Mietvertrag wirklich löschen?')),
                        blocks.with_files_checkbox()]
    form = tag('form', forms.hidden(id=lease['ID'] if lease else None),
               tag('h2', leases.label(db, lease) if lease else t('Neuer Mietvertrag')),
               tag('div', buttons, cls='rowWithObjects'),
               forms.render(_fields(db, lease is None), values, errors),
               method='post', action='/leases/save')
    right = [layout.box(form)]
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
    return _page(req, selected)


@route('POST', '/leases/save')
def save(req: Request):
    lease_id = req.f_id()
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
        except ValidationError as error:
            errors[{'Tenants': 'Tenant1'}.get(error.field, error.field) or '_'] = error.message
        else:
            files.refresh_names_of(req.db, 'Lease', saved)
            req.flash(t('Gespeichert.'))
            return redirect(f'/leases?id={saved}')
    req.flash(forms.first_error(errors, fields), 'error')
    return _page(req, lease_id, values, errors, 400)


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
