# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Page *Kontakte*: owners, tenants and suppliers."""
from .. import addresses, contacts, files, leases, properties
from ..choices import CONTACT_TYPES, SALUTATIONS
from ..errors import ValidationError
from ..i18n import t
from ..util import fmt_date, fmt_iban
from . import blocks, forms, layout
from .html import join, tag
from .http import Request, redirect, route

ROLE_FILTER = {'': 'alle', 'IsOwner': 'Eigentümer', 'IsTenant': 'Mieter', 'IsSupplier': 'Dienstleister'}

FIELDS = [
    forms.Field('ContactType', 'Art', 'select', True, list(CONTACT_TYPES.items()), empty_label=None),
    forms.Field('Salutation', 'Anrede', 'select', choices=[(s, s) for s in SALUTATIONS if s]),
    forms.Field('FirstName', 'Vorname', max_length=80),
    forms.Field('LastName', 'Name', max_length=80),
    forms.Field('Company', 'Firma / Behörde', max_length=120),
    forms.Field('AddressExtra', 'Adresszusatz', max_length=120),
    forms.Field('Street', 'Straße und Hausnummer', max_length=120),
    forms.Field('PostalCode', 'PLZ', max_length=10, short=True),
    forms.Field('City', 'Ort', max_length=80),
    forms.Field('Country', 'Land', max_length=60),
    forms.Field('Email', 'E-Mail', max_length=120),
    forms.Field('Phone', 'Telefon', max_length=60),
    forms.Field('IsOwner', 'Eigentümer', 'bool'),
    forms.Field('IsTenant', 'Mieter', 'bool'),
    forms.Field('IsSupplier', 'Dienstleister', 'bool', help='Versorger, Handwerker, Behörden, Verwalter.'),
    forms.Field('IBANs', 'Bankverbindungen', 'textarea', max_length=600,
                help='Eine IBAN je Zeile. Darüber werden Kontobewegungen und Dokumente zugeordnet.'),
    forms.Field('MatchText', 'Suchbegriffe', max_length=300,
                help='Mit Komma getrennt: Wörter, an denen der Kontakt im Kontoauszug oder im Dokument zu erkennen ist, '
                     'zum Beispiel ein früherer Name.'),
    forms.Field('Notes', 'Zusatzinfos', 'textarea', max_length=2000),
]


def _menu2(req: Request):
    role = req.choice('role', ROLE_FILTER)
    pills = [tag('a', t(label), href=req.url(role=key, id=None), cls='pill active' if key == role else 'pill')
             for key, label in ROLE_FILTER.items()]
    return join([layout.view_toggle(req), ' ', pills, layout.search_box(req), tag('span', cls='spacer'),
                 layout.link_button('Neuer Kontakt', '/contacts?new=1', small=True)])


def _list(req: Request, selected):
    compact = layout.is_compact(req)
    columns = {'Name': contacts.display_name, 'Rolle': contacts.roles_text, 'Anschrift': addresses.one_line}
    if not compact:
        columns.update({'E-Mail': lambda c: c['Email'], 'Telefon': lambda c: c['Phone']})
    order = layout.Sorting(req, columns, 'Name')
    rows = []
    for contact in order.apply(addresses.listed(req.db, req.choice('role', ROLE_FILTER), req.q('search'))):
        cells = [contacts.display_name(contact), contacts.roles_text(contact), addresses.one_line(contact)]
        if not compact:
            pictures = []
            for owned in properties.ownerships(req.db, contact_id=contact['ID'])[:3]:
                pictures.append(blocks.thumb(files.main_picture(req.db, 'Property', owned['PropertyID'])))
            cells += [contact['Email'], contact['Phone'], join(pictures)]
        cells.append(layout.edit_icon(f"/contacts?id={contact['ID']}"))
        rows.append(layout.row(cells, f"/contacts?id={contact['ID']}", contact['ID'] == selected))
    headings = ['Name', 'Rolle', 'Anschrift'] + ([] if compact else ['E-Mail', 'Telefon', 'Objekte']) + ['']
    return layout.table(headings, rows, cls='listTable compact' if compact else 'listTable', sorting=order)


def _relations_box(req: Request, contact):
    lines = []
    for owned in properties.ownerships(req.db, contact_id=contact['ID']):
        lines.append(layout.row([t('Eigentümer'), tag('a', owned['Abbreviation'], href=f"/properties?id={owned['PropertyID']}"),
                                 f"{owned['ShareNumerator']}/{owned['ShareDenominator']}",
                                 fmt_date(owned['FromDate']), fmt_date(owned['ToDate']) or t('laufend')]))
    for row in req.db.q('SELECT l.* FROM Leases l JOIN LeaseTenants t ON t.LeaseID = l.ID WHERE t.ContactID = ? '
                        'ORDER BY l.StartDate', (contact['ID'],)):
        unit = req.db.get('Properties', row['PropertyID'])
        lines.append(layout.row([t('Mieter'), tag('a', unit['Abbreviation'], href=f"/leases?id={row['ID']}"), '',
                                 fmt_date(row['StartDate']), fmt_date(row['EndDate']) or t('laufend')]))
    return layout.box(layout.table(['Als', 'Objekt', 'Anteil', 'von', 'bis'], lines, cls='plainTable',
                                   empty='Keine Objekte zugeordnet.'),
                      layout.hint(t('Eigentümer werden am Objekt zugeordnet, Mieter über den Mietvertrag.')),
                      title='Objekte und Verträge')


def _address_note(contact, rented: list):
    """Whose address stands in the form, or that the new one is missing: read at the street. ``rented``: the homes of the contact."""
    if not rented:
        return None
    home = rented[0]

    def note(text: str, left=None):
        """``left``: the flat they moved out of, when there is something to do about it."""
        return tag('small', t(text).format(
            unit=home.unit, place=addresses.one_line(home.place) or t('ohne Anschrift'), since=fmt_date(home.since),
            left=left and left.unit, day=left and fmt_date(left.until)), cls='warnColor' if left else None)

    # their own address may still be that of a flat they left
    left = next((old for old in rented if old.state == addresses.GONE and properties.same_address(contact, old.place)), None)
    if home.state == addresses.GONE:
        if not contact['Street']:
            return note('Mietende in {left} am {day}. Die neue Anschrift fehlt noch.', home)
        return note('Mietende in {left} am {day}. Das ist noch die alte Anschrift.', left) if left else None
    if not addresses.follows(contact, rented):
        if left:
            return note('Noch die Anschrift von {left}, Mietende {day}. Leer gelassen, gilt die der Einheit {unit}: {place}.', left)
        return note('Eigene Anschrift. Leer gelassen, gilt die der Einheit {unit}: {place}.')
    if not addresses.one_line(home.place):
        return note('Die Einheit {unit} hat noch keine Anschrift.')
    if home.state == addresses.SOON:
        return note('Wie die Einheit {unit}, gemietet ab {since}. Nur ändern, wenn die Postanschrift eine andere ist.')
    return note('Wie die Einheit {unit}. Nur ändern, wenn die Postanschrift eine andere ist.')


def _page(req: Request, selected=None, values=None, errors=None, status: int = 200):
    db = req.db
    req.period()
    contact = contacts.get(db, selected) if selected else None
    rented = addresses.of(db, selected)
    if values is None:
        values = {**contact, **addresses.shown(contact, rented)} if contact else {'ContactType': 'Person', 'Country': 'Deutschland'}
        values['IBANs'] = '\n'.join(fmt_iban(i) for i in contacts.ibans(db, selected)) if contact else ''
    buttons = []
    if layout.need_write(req):
        buttons = [layout.button('Speichern', name='action', value='save')]
        if contact:
            buttons += [layout.button('Als neu speichern', 'blue', name='action', value='copy'),
                        layout.button('Löschen', 'red', formaction='/contacts/delete', formnovalidate=True,
                                      data_confirm=t('Diesen Kontakt wirklich löschen?')),
                        blocks.with_files_checkbox()]
    # the address the form shows for the flat; saving must know it (see ``addresses.settle``)
    shown = addresses.one_line(rented[0].place) if rented and addresses.follows(contact, rented) else None
    form = tag('form', forms.hidden(id=contact['ID'] if contact else None, address_of_flat=shown),
               tag('h2', contacts.display_name(contact) if contact else t('Neuer Kontakt')),
               tag('div', buttons, cls='rowWithObjects'),
               forms.render(FIELDS, values, errors, below={'Street': _address_note(contact, rented)}),
               method='post', action='/contacts/save')
    right = [layout.box(form)]
    if contact:
        back = f"/contacts?id={contact['ID']}"
        right += [_relations_box(req, contact), blocks.bank_accounts(req, 'Contact', contact['ID'], back),
                  blocks.pictures(req, 'Contact', contact['ID'], back), blocks.documents(req, 'Contact', contact['ID'], back)]
    return layout.page(req, 'contacts', layout.two_columns(_list(req, selected), right), 'Kontakte',
                       _menu2(req), period=True, status=status)


@route('GET', '/contacts')
def page(req: Request):
    selected = req.q_id()
    if selected and req.db.get('Contacts', selected) is None:
        selected = None
    return _page(req, selected)


@route('POST', '/contacts/save')
def save(req: Request):
    contact_id = None if req.f('action') == 'copy' else req.f_id()
    values, errors = forms.parse(FIELDS, req)
    if not errors:
        ibans = (values.pop('IBANs') or '').replace(',', '\n').split('\n')
        typed = dict(values)                        # a refused form shows what was typed
        try:
            if contact_id:
                addresses.settle(req.db, contact_id, values, req.f('address_of_flat'))
            saved = contacts.save(req.db, contact_id, dict(values), ibans)
        except ValidationError as error:
            errors[error.field or '_'] = error.message
            values = {**typed, 'IBANs': '\n'.join(ibans)}
        else:
            files.refresh_names_of(req.db, 'Contact', saved)
            req.flash(t('Gespeichert.'))
            return redirect(f'/contacts?id={saved}')
    req.flash(forms.first_error(errors, FIELDS), 'error')
    return _page(req, req.f_id(), values, errors, 400)


@route('POST', '/contacts/delete')
def delete(req: Request):
    removed = blocks.delete_entity(req, 'Contact', req.f_id(), contacts.delete)
    req.flash(t('Gelöscht.') + (f' {removed} ' + t('Dateien mitgelöscht.') if removed else ''))
    return redirect('/contacts')


def tenant_summary(db, contact) -> str:
    """Leases of a contact as one line (used by the API)."""
    rows = db.q('SELECT l.ID FROM Leases l JOIN LeaseTenants t ON t.LeaseID = l.ID WHERE t.ContactID = ?', (contact['ID'],))
    return ', '.join(leases.label(db, leases.get(db, r['ID'])) for r in rows)
