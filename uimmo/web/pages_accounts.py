# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Page *Stammdaten → Konten*: the client's bank accounts and what they are linked to."""
from .. import banking, contacts, money, properties
from ..choices import ACCOUNT_TYPES, LINK_TARGETS
from ..errors import ValidationError
from ..i18n import t
from ..util import fmt_iban
from . import forms, layout, pages_masterdata
from .html import join, tag
from .http import Request, redirect, route

FIELDS = [
    forms.Field('Name', 'Name', required=True, max_length=80),
    forms.Field('AccountType', 'Kontoart', 'select', True, list(ACCOUNT_TYPES.items()), empty_label=None),
    forms.Field('IBAN', 'IBAN', max_length=42, help='Über die IBAN findet der Import das Konto zum Auszug.'),
    forms.Field('BIC', 'BIC', max_length=11, short=True),
    forms.Field('BankName', 'Bank', max_length=80),
    forms.Field('Holder', 'Kontoinhaber', max_length=120),
    forms.Field('OpeningBalanceCents', 'Anfangsbestand', 'money', help='Stand vor der ersten importierten Bewegung.'),
    forms.Field('OpeningDate', 'Anfangsbestand vom', 'date'),
    forms.Field('Notes', 'Zusatzinfos', 'textarea', max_length=2000),
    forms.Field('IsActive', 'Aktiv', 'bool'),
]


def _list(req: Request, selected):
    order = layout.Sorting(req, {
        'Konto': lambda a: a['Name'], 'Art': lambda a: ACCOUNT_TYPES.get(a['AccountType'], ''), 'IBAN': lambda a: a['IBAN'],
        'Saldo': (lambda a: a['BalanceCents'], True), 'offen': (lambda a: a['OpenCount'] or None, True)}, 'Konto')
    rows = []
    for account in order.apply(banking.accounts(req.db)):
        rows.append(layout.row([
            account['Name'], ACCOUNT_TYPES.get(account['AccountType'], ''), (fmt_iban(account['IBAN']), 'nowrap'),
            (money.fmt(account['BalanceCents']), 'num'),
            (tag('a', account['OpenCount'], href=f"/transactions?account={account['ID']}&status=open")
             if account['OpenCount'] else '', 'num'),
            layout.edit_icon(f"/accounts?id={account['ID']}")], f"/accounts?id={account['ID']}",
            account['ID'] == selected, '' if account['IsActive'] else 'inactive'))
    return layout.table(['Konto', 'Art', 'IBAN', ('Saldo', 'num'), ('offen', 'num'), ''], rows, sorting=order)


def _links_box(req: Request, account):
    back = f"/accounts?id={account['ID']}"
    lines = []
    for link in banking.account_links(req.db, account['ID']):
        page = 'properties' if link['EntityType'] == 'Property' else 'contacts'
        cells = [t(LINK_TARGETS[link['EntityType']][1]), tag('a', link['Label'], href=f"/{page}?id={link['EntityID']}")]
        if layout.need_write(req):
            cells.append(layout.post_button('✖', '/accounts/link', {
                'account': account['ID'], 'link_type': link['EntityType'], 'link_id': link['EntityID'], 'on': '0',
                'back': back}, icon=True, title=t('Verknüpfung lösen')))
        lines.append(layout.row(cells))
    parts = [layout.table(['Art', 'Verknüpft mit', ''], lines, cls='plainTable', empty='Noch nichts verknüpft.')]
    if layout.need_write(req):
        for entity_type, options, label in (('Property', properties.options(req.db), 'Mit Objekt verknüpfen'),
                                            ('Contact', contacts.options(req.db), 'Mit Kontakt verknüpfen')):
            if options:
                parts.append(tag('form', forms.hidden(account=account['ID'], link_type=entity_type, on='1', back=back),
                                 tag('select', [tag('option', text, value=value) for value, text in options], name='link_id'),
                                 layout.button(label, 'blue', small=True), method='post', action='/accounts/link',
                                 cls='rowWithObjects'))
    parts.append(layout.hint(t('Ein Konto, das zu genau einem Objekt gehört, schlägt dieses Objekt bei jeder Buchung vor. '
                               'Das Kautionskonto wird mit dem Mieter verknüpft.')))
    return layout.box(parts, title='Verknüpfungen')


def _page(req: Request, selected=None, values=None, errors=None, status: int = 200):
    account = banking.get_account(req.db, selected) if selected else None
    if values is None:
        values = dict(account) if account else {'AccountType': 'Rent', 'IsActive': 1}
        if account:
            values['IBAN'] = fmt_iban(account['IBAN'])
    buttons = []
    if layout.need_write(req):
        buttons = [layout.button('Speichern')]
        if account:
            buttons.append(layout.button('Löschen', 'red', formaction='/accounts/delete', formnovalidate=True,
                                         data_confirm=t('Dieses Konto wirklich löschen?')))
    second = [layout.link_button('Kontobewegungen', f"/transactions?account={account['ID']}", 'gray', small=True),
              layout.link_button('Kontoauszug importieren', f"/transactions/import?account={account['ID']}", small=True)
              ] if account else []
    form = tag('form', forms.hidden(id=account['ID'] if account else None),
               tag('h2', account['Name'] if account else t('Neues Konto')),
               tag('div', buttons, cls='rowWithObjects'), tag('div', second, cls='rowWithObjects'),
               forms.render(FIELDS, values, errors), method='post', action='/accounts/save')
    right = [layout.box(form)] + ([_links_box(req, account)] if account else [])
    extra = join([tag('span', cls='spacer'), layout.link_button('Neues Konto', '/accounts?new=1', small=True)])
    return layout.page(req, 'masterdata', layout.two_columns(_list(req, selected), right), 'Konten',
                       pages_masterdata.menu2('accounts', extra), status=status)


@route('GET', '/accounts')
def page(req: Request):
    selected = req.q_id()
    if selected and req.db.get('BankAccounts', selected) is None:
        selected = None
    return _page(req, selected)


@route('POST', '/accounts/save')
def save(req: Request):
    account_id = req.f_id()
    values, errors = forms.parse(FIELDS, req)
    if not errors:
        values['OpeningBalanceCents'] = values['OpeningBalanceCents'] or 0
        try:
            saved = banking.save_account(req.db, account_id, values)
        except ValidationError as error:
            errors[error.field or '_'] = error.message
        else:
            req.flash(t('Gespeichert.'))
            return redirect(f'/accounts?id={saved}')
    req.flash(forms.first_error(errors, FIELDS), 'error')
    return _page(req, account_id, values, errors, 400)


@route('POST', '/accounts/delete')
def delete(req: Request):
    banking.delete_account(req.db, req.f_id())
    req.flash(t('Gelöscht.'))
    return redirect('/accounts')


@route('POST', '/accounts/link')
def link(req: Request):
    with req.db.tx():
        banking.link_account(req.db, req.f_id('account'), req.f('link_type'), req.f_id('link_id'), req.f('on') == '1')
    return redirect(req.back('/accounts'))
