# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Page *Mietverträge*: leases with their tenants, the history of the rent and the tenant account.

A new lease is typed in or filled from an uploaded tenancy agreement (``receipts.contract``): the paper stands
beside the form then, and under each field what it says.
"""
import datetime

from .. import contacts, files, lease_dates, leases, money, properties, receipts
from ..choices import SALUTATIONS
from ..errors import NotFound, ValidationError
from ..i18n import t
from ..receipts.contract import COLUMNS
from ..util import MONTH_NAMES, fmt_date, to_date
from . import blocks, forms, layout, pages_tenancies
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


NEW = 'new'                     # the choice of a tenant who is no contact yet; his name stands in the rows below it


def _tenant_fields(db) -> list:
    people = [(NEW, t('neuer Kontakt …'))] + contacts.options(db)
    fields = []
    for name, label in (('Tenant1', 'Hauptmieter'), ('Tenant2', 'Weiterer Mieter'), ('Tenant3', 'Weiterer Mieter')):
        fields += [forms.Field(name, label, 'select', name == 'Tenant1', people),
                   forms.Field(f'{name}Salutation', 'Anrede', 'select', choices=[(s, s) for s in SALUTATIONS if s]),
                   forms.Field(f'{name}FirstName', 'Vorname', max_length=80),
                   forms.Field(f'{name}LastName', 'Name / Firma', max_length=120)]
        for field in fields[-3:]:
            field.only_for, field.sub = (name, NEW), True
    return fields


def _fields(db, new: bool) -> list:
    fields = [
        forms.Field('PropertyID', 'Einheit', 'select', True, properties.options(db, units_only=True)),
        *_tenant_fields(db),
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
        behind = next(index for index, field in enumerate(fields) if field.name == 'EndDate')
        fields[behind:behind] = [f for f in TERM_FIELDS if f.name != 'ValidFrom']
    return fields


def _status(lease, today: str):
    if lease['StartDate'] > today:
        return layout.badge(t('künftig'), 'blue')
    if lease['EndDate'] and lease['EndDate'] < today:
        return layout.badge(t('beendet'), 'gray')
    return layout.badge(t('aktiv'), 'green')


def _list(req: Request, selected, odd: dict):
    """``odd``: the leases with a date that can hardly be right (``lease_dates.questions``)."""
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
            (money.fmt(leases.total_of(term)) if term else '', 'num'),
            [_status(lease, today), [' ', layout.badge(t('Datum prüfen'), 'orange')] if lease['ID'] in odd else None],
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
    today, last = datetime.date.today().isoformat(), lease['EndDate'] or '9999'
    year = int((period[0] if period else min(max(today, lease['StartDate']), last))[:4])     # of all years the latest of the lease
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
    moves = (lease['EndDate'] or '')[:4] == str(year) and leases.moves_on_last_day(req.db, lease)
    return layout.box(layout.table(['Monat', ('Soll', 'num'), ('Ist', 'num'), ('Differenz', 'num')], lines,
                                   cls='plainTable', empty='In diesem Jahr ist nichts fällig und nichts gebucht.'),
                      layout.hint(f"{t('Der Umzugstag')} {fmt_date(lease['EndDate'])} {t('zählt schon für die neue Wohnung.')}") if moves else None,
                      layout.link_button('Buchungen zum Vertrag', f"/transactions/journal?lease={lease['ID']}", 'gray', small=True),
                      title=f"{t('Mieterkonto')} {year}")


# ── a lease from an uploaded contract ────────────────────────────────────────

def _drafted(draft) -> dict:
    """The values of a ``receipts.contract.Draft`` as the form has them."""
    values = dict(draft.values)
    for place, tenant in enumerate(draft.tenants, 1):
        if isinstance(tenant, dict):
            values.update({f'Tenant{place}': NEW, **{f'Tenant{place}{name}': value for name, value in tenant.items()}})
        else:
            values[f'Tenant{place}'] = tenant
    return values


def _read_below(db, reading, values: dict) -> dict:
    """What stands under the fields of the form: the words of the contract, and what was read in them where
    the form says something else - because the user knew better, or because one of the two is wrong."""
    below = {}
    if reading.tenant_text:
        below['Tenant1'] = tag('span', f"{t('Im Vertrag als Mieter genannt')}: „{reading.tenant_text}“", cls='quote')
    for name, column in COLUMNS.items():
        found = reading.fields.get(name)
        if not found:
            continue
        quote = found['quote'] if name == 'property_id' else f"„{found['quote']}“"
        if values.get(column) != found['value']:
            said = f"{t('Im Vertrag gelesen')}: {blocks.read_value(db, name, found['value'])}"
            below[column] = tag('span', tag('span', said, cls='warnColor'), ' – ', quote, cls='quote')
        else:
            below[column] = tag('span', quote, cls='quote')
    return below


def _head_from_document(doc, draft, linked: list, db) -> list:
    """Above the form that a document fills: what it is filled from, and what the reader left to the user."""
    name = doc['Description'] or doc['OriginalName']
    if draft.tenants or set(draft.values) - {'PropertyID'}:
        parts = [layout.hint(f"{t('Vorbelegt aus')} „{name}“. "
                             + t('Bitte jede Angabe prüfen: Der Mietvertrag entsteht erst mit dem Speichern.'))]
    else:
        parts = [layout.hint(f"{t('Zum Dokument')} „{name}“. {t('Der Mietvertrag entsteht erst mit dem Speichern.')}")]
    for lease in linked:
        parts.insert(0, tag('p', t('Dieses Dokument gehört schon zum Mietvertrag'), ' ',
                            tag('a', leases.label(db, lease), href=f"/leases?id={lease['ID']}"), '. ',
                            t('Beim Speichern entsteht ein weiterer.'), cls='warnColor'))
    new = [contacts.display_name({'Company': '', **tenant}) for tenant in draft.tenants if isinstance(tenant, dict)]
    if new:
        parts.append(layout.hint(f"{t('Noch kein Kontakt')}: {' / '.join(new)}. "
                                 + t('Wird mit dem Mietvertrag angelegt, so wie es im Formular steht.')))
    return parts + (blocks.reading_notes(draft.notes, draft.reading) if draft.reading else [])


def _existing_box(req: Request, doc, draft):
    """The lease may be there already - typed in before its paper was found. Then the paper is only put to it."""
    if not draft.leases or not layout.need_write(req):
        return None
    lines = []
    for lease in draft.leases:
        lines.append(layout.row([
            tag('a', f"{lease['Abbreviation']} – {leases.who(lease)}", href=f"/leases?id={lease['ID']}"),
            (f"{fmt_date(lease['StartDate'])} – {fmt_date(lease['EndDate']) or t('laufend')}", 'nowrap'),
            layout.post_button('Zu diesem Vertrag legen', '/leases/attach', {'document': doc['ID'], 'lease': lease['ID']},
                               'green')]))
    hint = layout.hint(t('Ist hier jemand neu eingezogen, zuerst dort das Mietende eintragen und dann den neuen Vertrag '
                         'speichern.')) if draft.values.get('PropertyID') else None
    return layout.box(layout.table(['Mietvertrag', 'Zeitraum', ''], lines, cls='plainTable'), hint,
                      title='Gehört das Dokument zu einem vorhandenen Vertrag?', attention=True)


def _upload_box(req: Request):
    """Above the empty form: the contract itself, if there is one, saves the typing."""
    fields = {'as': 'lease', 'back': '/leases'}
    unit = req.q_id('property')
    if unit and req.db.get('Properties', unit) is not None:
        fields.update(link_type='Property', link_id=unit)
    return layout.box(blocks.dropzone('/documents/upload', fields, 'Mietvertrag hierher ziehen oder klicken'),
                      layout.hint(t('uImmo liest ihn und füllt das Formular aus. Ohne Datei einfach unten eintragen.')),
                      title='Aus einem Mietvertrag')


def _page(req: Request, selected=None, values=None, errors=None, status: int = 200, document=None):
    """``document``: the tenancy agreement a new lease is filled from."""
    db = req.db
    lease = leases.get(db, selected) if selected else None
    place = req.q_id('property')                # the page of a unit or a house that led here
    doc, draft = None, None
    if document and not lease:
        doc = db.get('Documents', document)
        if doc is None:
            raise NotFound('document')
        doc = dict(doc)
        draft = receipts.lease_draft(db, doc, values['PropertyID'] if values else place)
    if values is None:
        if lease:
            values = dict(lease)
            for position, tenant in enumerate(leases.tenants(db, lease['ID'])[:3], 1):
                values[f'Tenant{position}'] = tenant['ID']
        else:
            values = {'PaymentDay': 3, 'Persons': 1, **(_drafted(draft) if draft else {'PropertyID': place})}
    head, below, buttons = [], {}, []
    story = pages_tenancies.Story(db, lease['ID']) if lease else None
    if story:
        head = pages_tenancies.moves_line(story)
    if draft:
        linked = [leases.get(db, lease_id) for lease_id in receipts.leases_of(db, doc['ID'])]
        head = _head_from_document(doc, draft, linked, db)
        below = _read_below(db, draft.reading, values) if draft.reading else {}
        doubt = pages_tenancies.start_hint(doc, values.get('StartDate')) if receipts.is_contract(doc) else None
        if doubt:
            below['StartDate'] = join([doubt, ' ', below.get('StartDate')])
        if linked:
            draft.leases = []
    if layout.need_write(req):
        buttons = [layout.button('Speichern' if lease else 'Mietvertrag speichern')]
        if lease:
            buttons += [layout.button('Löschen', 'red', formaction='/leases/delete', formnovalidate=True,
                                      data_confirm=t('Diesen Mietvertrag wirklich löschen?')),
                        blocks.with_files_checkbox()]
    if doc:
        if layout.need_write(req) and receipts.needs_lease(db, doc):
            buttons.append(blocks.file_only_button(doc['ID'], f'/properties?id={place}' if place else '/leases'))
        buttons.append(layout.link_button('Zum Dokument', f"/documents?id={doc['ID']}&year=all", 'gray', small=True))
    form = tag('form', forms.hidden(id=lease['ID'] if lease else None, document=doc['ID'] if doc else None),
               tag('h2', leases.label(db, lease) if lease else t('Neuer Mietvertrag')), head,
               tag('div', buttons, cls='rowWithObjects'),
               forms.render(_fields(db, lease is None), values, errors, below=below),
               method='post', action='/leases/save')
    odd = lease_dates.questions(db)
    left = [blocks.waiting_contracts(req, without=doc['ID'] if doc else None), _list(req, selected, odd)]
    right = [layout.box(form)]
    if doc:
        left.insert(0, blocks.preview(doc))
        right.insert(0, _existing_box(req, doc, draft))
    elif not lease and layout.need_write(req):
        right.insert(0, _upload_box(req))
    if lease:
        back = f"/leases?id={lease['ID']}"
        right[:0] = [pages_tenancies.date_box(req, odd[lease['ID']], back) if lease['ID'] in odd else None,
                     pages_tenancies.open_box(req, story)]
        right += [_terms_box(req, lease), _account_box(req, lease), pages_tenancies.deposit_box(story, story.lease),
                  blocks.documents(req, 'Lease', lease['ID'], back), blocks.pictures(req, 'Lease', lease['ID'], back)]
    menu2 = join([layout.property_select(req), tag('span', cls='spacer'),
                  layout.link_button('Neuer Mietvertrag', '/leases?new=1', small=True)])
    return layout.page(req, 'leases', layout.two_columns(left, right, even=bool(doc)), 'Mietverträge', menu2,
                       period=True, status=status)


@route('GET', '/leases')
def page(req: Request):
    selected = req.q_id()
    if selected and req.db.get('Leases', selected) is None:
        selected = None
    return _page(req, selected, document=req.q_id('document'))


def _chosen_tenants(db, values: dict) -> tuple:
    """``(contact IDs, names of the new ones)`` of the tenants in the form. Who is new becomes a contact here,
    inside the transaction that stores the lease: a refused lease leaves nobody behind."""
    ids, added = [], []
    for name in ('Tenant1', 'Tenant2', 'Tenant3'):
        chosen = values[name]
        if chosen == NEW:
            try:
                chosen = contacts.add_named(db, values[f'{name}Salutation'], values[f'{name}FirstName'], values[f'{name}LastName'],
                                            'IsOwner' if values['IsOwnUse'] else 'IsTenant')
            except ValidationError as error:
                raise ValidationError(error.message, f'{name}LastName') from None
            added.append(contacts.display_name(contacts.get(db, chosen)))
        ids.append(chosen)
    return ids, added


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
        try:
            with req.db.tx():
                tenants, added = _chosen_tenants(req.db, values)
                saved = leases.save(req.db, lease_id, row, tenants)
                if lease_id is None:
                    leases.save_term(req.db, saved, None, {
                        'ValidFrom': row['StartDate'], 'Persons': values['Persons'] if values['Persons'] is not None else 1,
                        **{f.name: values[f.name] or 0 for f in TERM_FIELDS if f.kind == 'money'}})
                if document:
                    receipts.finish_lease(req.db, document, saved)
        except ValidationError as error:
            errors[{'Tenants': 'Tenant1'}.get(error.field, error.field) or '_'] = error.message
        else:
            files.refresh_names_of(req.db, 'Lease', saved)
            said = [t('Mietvertrag angelegt.') if lease_id is None else t('Gespeichert.')]
            if document:
                said.append(t('Das Dokument ist mit dem Vertrag verknüpft.'))
            if added:
                said.append(f"{t('Neu unter „Kontakte“')}: {' / '.join(added)}.")
            if saved in lease_dates.questions(req.db):
                said.append(t('Bitte noch ein Datum prüfen.'))
            req.flash(' '.join(said))
            return redirect(f'/leases?id={saved}')
    req.flash(forms.first_error(errors, fields), 'error')
    return _page(req, lease_id, values, errors, 400, document=document)


@route('POST', '/leases/attach')
def attach(req: Request):
    """Put an uploaded contract to the lease that is there already."""
    lease_id = req.f_id('lease')
    receipts.finish_lease(req.db, req.f_id('document'), lease_id)
    req.flash(t('Das Dokument ist mit dem Vertrag verknüpft.'))
    return redirect(f'/leases?id={lease_id}')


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
