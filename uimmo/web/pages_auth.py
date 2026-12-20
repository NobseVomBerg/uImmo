# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Signing in and out, first-time setup, switching the client."""
from .. import system
from ..errors import ValidationError
from ..i18n import t
from . import forms, layout
from .html import tag
from .http import Request, redirect, route, safe_local_url, session_cookie

LOGIN_FIELDS = [forms.Field('username', 'Benutzername', required=True, max_length=40),
                forms.Field('password', 'Passwort', 'password', required=True, max_length=200)]
SETUP_FIELDS = [forms.Field('username', 'Benutzername', required=True, max_length=40),
                forms.Field('display_name', 'Anzeigename', max_length=80),
                forms.Field('password', 'Passwort', 'password', required=True, max_length=200,
                            help=f'Mindestens {system.MIN_PASSWORD_LENGTH} Zeichen.'),
                forms.Field('client', 'Name des Bestands', max_length=80,
                            help='Leer lassen für eigene Immobilien: Der Bestand heißt dann „Eigener Bestand“. '
                                 'Eine Hausverwaltung trägt hier den Namen ihres ersten Kunden ein; weitere '
                                 'Bestände folgen unter Einstellungen → Bestände.')]
OWN_STOCK = 'Eigener Bestand'            # the stock of somebody who manages his own properties


def _login_page(req: Request, values=None, error: str = '', status: int = 200):
    body = tag('div', tag('h1', t('Anmelden')),
               tag('p', error, cls='errorColor') if error else None,
               tag('form', forms.render(LOGIN_FIELDS, values or {}, {}),
                   tag('input', type='hidden', name='next', value=req.q('next') or req.f('next')),
                   layout.button('Anmelden'), method='post', action='/login'),
               cls='narrow')
    return layout.page(req, '', body, 'Anmelden', status=status)


@route('GET', '/login', auth=False, client=False)
def login_form(req: Request):
    if req.session:
        return redirect('/')
    return _login_page(req)


@route('POST', '/login', auth=False, client=False)
def login(req: Request):
    username, password = req.f('username'), req.form.get('password', [''])[-1]
    if system.login_locked(username):
        return _login_page(req, {'username': username},
                           t('Zu viele Fehlversuche. Bitte eine halbe Minute warten.'), 429)
    user = system.verify_login(username, password)
    if user is None:
        return _login_page(req, {'username': username}, t('Benutzername oder Passwort stimmen nicht.'), 401)
    token = system.create_session(user)
    response = redirect(safe_local_url(req.f('next'), '/'))
    response.headers.append(session_cookie(token, req.headers))
    return response


@route('POST', '/logout', client=False)
def logout(req: Request):
    system.end_session(req.cookie('uimmo_session'))
    response = redirect('/login')
    response.headers.append(session_cookie('', req.headers, clear=True))
    return response


def _setup_page(req: Request, values=None, errors=None, status: int = 200):
    body = tag('div', tag('h1', t('uImmo einrichten')),
               tag('p', t('Es gibt noch keinen Benutzer. Lege jetzt den Administrator an.')),
               tag('form', forms.render(SETUP_FIELDS, values or {}, errors or {}),
                   layout.button('Einrichten'), method='post', action='/setup'),
               cls='narrow')
    return layout.page(req, '', body, 'Einrichten', status=status)


@route('GET', '/setup', auth=False, client=False)
def setup_form(req: Request):
    if system.user_count():
        return redirect('/login')
    return _setup_page(req)


@route('POST', '/setup', auth=False, client=False)
def setup(req: Request):
    if system.user_count():
        return redirect('/login')
    values, errors = forms.parse(SETUP_FIELDS, req)
    if not errors:
        try:
            user_id = system.create_user(values['username'], values['password'], values['display_name'], is_admin=True)
            client_id = system.create_client(values['client'] or OWN_STOCK)
            system.set_grant(user_id, client_id, 'write')            # grants decide, for administrators too
        except ValueError as error:
            errors['username'] = str(error)
        else:
            token = system.create_session(system.get_user(user_id))
            response = redirect('/')
            response.headers.append(session_cookie(token, req.headers))
            return response
    return _setup_page(req, values, errors, 400)


@route('POST', '/switch-client', client=False)
def switch_client(req: Request):
    client_id = req.f_id('client')
    if client_id and system.role_for(req.user, client_id):
        prefs = dict(req.prefs)
        prefs.pop('property', None)                 # the property filter belongs to the old client
        system.update_session(req.session['TokenHash'], ClientID=client_id, Prefs=prefs)
    return redirect('/')


def _own_stock_name(user: dict) -> str:
    """A free name for the own stock of ``user``: the plain one, else with his user name, else counted on."""
    taken = {client['Name'] for client in system.list_clients()}
    if OWN_STOCK not in taken:
        return OWN_STOCK
    base = f"{OWN_STOCK} ({user['UserName']})"
    name, number = base, 1
    while name in taken:
        number += 1
        name = f'{base} {number}'
    return name


@route('POST', '/own-client', admin=True, client=False)
def own_client(req: Request):
    """An administrator without a stock makes his own with one click. Who has one gets no second by accident."""
    if system.clients_of_user(req.user):
        return redirect('/')
    try:
        client_id = system.create_client(_own_stock_name(req.user), 'Eigene Immobilien.')
    except ValueError as error:                         # the name was taken in this very moment
        raise ValidationError(str(error)) from None
    system.set_grant(req.user['ID'], client_id, 'write')
    system.update_session(req.session['TokenHash'], ClientID=client_id)
    req.flash(t('Dein eigener Bestand ist angelegt. Den Namen änderst Du unter Einstellungen → Bestände.'))
    return redirect('/')


@route('GET', '/no-client', client=False)
def no_client(req: Request):
    if req.user['IsAdmin']:
        body = tag('div', tag('h1', t('Noch kein Bestand')),
                   tag('p', t('Für Deinen Benutzer gibt es noch keinen Bestand, in dem Du arbeiten kannst. '
                              'Für eigene Immobilien legst Du Deinen eigenen an.')),
                   tag('form', layout.button('Eigenen Bestand anlegen'), method='post', action='/own-client'),
                   tag('p', t('Mehrere Bestände braucht nur, wer Immobilien für andere verwaltet (Hausverwaltung, '
                              'je Kunde ein Bestand): '),
                       tag('a', t('Bestände verwalten'), href='/admin/clients'), '. ',
                       t('Einen bestehenden Bestand gibst Du Dir unter '),
                       tag('a', t('Benutzer'), href='/admin/users'), t(' frei.')),
                   cls='narrow')
        return layout.page(req, '', body, 'Noch kein Bestand')
    return layout.message_page(req, 'Kein Bestand freigegeben',
                               'Für Deinen Benutzer ist noch kein Bestand freigegeben. '
                               'Bitte wende Dich an einen Administrator.')
