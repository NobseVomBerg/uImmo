# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Pages under *Einstellungen*: the client's settings, data export and backup, users, clients, about.

The SQL console and the user and client administration are for administrators only. The
console reads only, unless writing is switched on for a single request.
"""
import csv
import io
import sqlite3
import zipfile

from .. import config, properties, system
from ..billing import letter
from ..choices import ROLES
from ..errors import NotFound, ValidationError
from ..i18n import t
from ..util import clean_iban, fmt_date, fmt_iban, now, valid_iban
from ..version import APP_VERSION, SCHEMA_VERSION
from . import forms, layout
from .html import join, tag
from .http import Request, download, redirect, route

SOURCE_URL = 'https://github.com/NobseVomBerg/uImmo'
LICENSE_URL = 'https://www.gnu.org/licenses/agpl-3.0'
COMMERCIAL_CONTACT = 'office@unsix.com'

SUBMENU = [('client', '/settings', 'Allgemein'), ('data', '/settings/data', 'Daten'), ('users', '/admin/users', 'Benutzer'),
           ('clients', '/admin/clients', 'Bestände'), ('about', '/settings/about', 'Info')]
MAX_SQL_ROWS = 500

CLIENT_FIELDS = [
    forms.Field('sender_name', 'Absender (Vermieter / Verwalter)', max_length=120),
    forms.Field('sender_address', 'Anschrift des Absenders', 'textarea', max_length=300,
                help='Straße und Ort in je einer Zeile. Steht im Anschreiben der Abrechnung.'),
    forms.Field('sender_iban', 'IBAN für Nachzahlungen', max_length=42),
    forms.Field('settlement_intro', 'Abrechnung: Einleitung', 'textarea', max_length=1000,
                help='Leer lassen für den Standardtext: ' + letter.DEFAULTS['settlement_intro']),
    forms.Field('settlement_closing', 'Abrechnung: Schlusstext', 'textarea', max_length=1000,
                help='Leer lassen für den Standardtext: ' + letter.DEFAULTS['settlement_closing']),
    forms.Field('settlement_advance', 'Abrechnung: neue Vorauszahlung', 'textarea', max_length=1000,
                help='Steht im Anschreiben über der neuen Miete. Leer lassen für den Standardtext: ' + letter.DEFAULTS['settlement_advance']),
    forms.Field('settlement_due_days', 'Abrechnung: Zahlungsziel in Tagen', 'int'),
    forms.Field('model_endpoint', 'Belegerkennung: Modell-Endpunkt', max_length=200,
                help='Ollama-Adresse, zum Beispiel http://localhost:11434/api/chat. Leer: nur feste Regeln.'),
    forms.Field('model_name', 'Belegerkennung: Modellname', max_length=80),
]
PASSWORD_FIELDS = [forms.Field('current', 'Aktuelles Passwort', 'password', True),
                   forms.Field('new', 'Neues Passwort', 'password', True,
                               help=f'Mindestens {system.MIN_PASSWORD_LENGTH} Zeichen.')]


def _menu2(req: Request, active: str):
    entries = [e for e in SUBMENU if req.user['IsAdmin'] or e[0] not in ('users', 'clients')]
    return layout.submenu(entries, active)


# ── client settings ──────────────────────────────────────────────────────────

def _settings_page(req: Request, values=None, errors=None, status: int = 200):
    db = req.db
    if values is None:
        values = {f.name: db.setting(f.name) for f in CLIENT_FIELDS}
        values['sender_iban'] = fmt_iban(values['sender_iban'])
    form = tag('form', tag('h2', f"{t('Einstellungen für')} {req.client['Name']}"),
               layout.hint(t('Diese Angaben gelten für den Bestand, in dem Du gerade arbeitest: Absender und Texte '
                             'seiner Abrechnungen und seine Belegerkennung.')),
               layout.button('Speichern') if layout.need_write(req) else None,
               forms.render(CLIENT_FIELDS, values, errors), method='post', action='/settings/save')
    password = tag('form', forms.render(PASSWORD_FIELDS, {}), layout.button('Passwort ändern', 'blue'),
                   method='post', action='/settings/password')
    body = layout.two_columns([layout.box(form)], [layout.box(password, title='Eigenes Passwort')], even=True)
    return layout.page(req, 'settings', body, 'Einstellungen', _menu2(req, 'client'), status=status)


@route('GET', '/settings')
def settings(req: Request):
    return _settings_page(req)


@route('POST', '/settings/save')
def settings_save(req: Request):
    values, errors = forms.parse(CLIENT_FIELDS, req)
    if not errors:
        values['sender_iban'] = clean_iban(values['sender_iban'])
        if values['sender_iban'] and not valid_iban(values['sender_iban']):
            errors['sender_iban'] = t('Das ist keine gültige IBAN.')
        endpoint = values['model_endpoint']
        if endpoint and not endpoint.startswith(('http://', 'https://')):
            errors['model_endpoint'] = t('Der Endpunkt beginnt mit http:// oder https://.')
    if errors:
        req.flash(forms.first_error(errors, CLIENT_FIELDS), 'error')
        return _settings_page(req, values, errors, 400)
    with req.db.tx():
        for field in CLIENT_FIELDS:
            value = values[field.name]
            req.db.set_setting(field.name, '' if value is None else str(value))
        req.db.log('update', 'Settings')
    req.flash(t('Gespeichert.'))
    return redirect('/settings')


@route('POST', '/settings/password', write=False)
def password(req: Request):
    current = req.form.get('current', [''])[-1]
    new = req.form.get('new', [''])[-1]
    if system.verify_login(req.user['UserName'], current, 'password-change') is None:
        raise ValidationError('Das aktuelle Passwort stimmt nicht.')
    try:
        system.set_password(req.user['ID'], new)
    except ValueError as error:
        raise ValidationError(str(error)) from None
    return redirect('/login')                      # all sessions of the user ended with the old password


# ── data: export, backup, SQL console ────────────────────────────────────────

def _tables(db) -> list:
    return [r[0] for r in db.q("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def _data_page(req: Request, sql: str = '', output=None, status: int = 200):
    db = req.db
    tables = _tables(db)
    counts = [layout.row([name, (db.val(f'SELECT COUNT(*) FROM {name}'), 'num')]) for name in tables]
    table_form = tag('form', tag('select', [tag('option', name, value=name) for name in tables], name='table'),
                     tag('select', [tag('option', t('alle Objekte'), value='')] + [
                         tag('option', label, value=value) for value, label in properties.options(db)], name='property'),
                     layout.button('Tabelle als CSV', 'blue', small=True),
                     tag('button', t('Tabelle als SQL'), type='submit', name='format', value='sql',
                         cls='coloredButton bg-blue btn-sm'),
                     method='get', action='/settings/export', cls='rowWithObjects')
    export = layout.box(
        tag('div', layout.link_button('Ganze Datenbank als SQL', '/settings/export?format=sql', small=True),
            layout.link_button('Sicherung als ZIP (Datenbank und Dateien)', '/settings/backup', 'green', small=True),
            cls='rowWithObjects'),
        table_form,
        layout.hint(t('Der Objektfilter gilt für Tabellen mit einer Spalte PropertyID (und für die Objekte selbst); '
                      'ein Objekt schließt seine Einheiten ein. Die Sicherung enthält die Datenbank dieses Bestands und '
                      'alle seine Dokumente und Bilder.')),
        title='Export und Sicherung')
    right = [export, layout.box(layout.table(['Tabelle', ('Zeilen', 'num')], counts, cls='plainTable'),
                                title='Datenbank-Übersicht')]
    left = []
    if req.user['IsAdmin']:
        result = None
        if output is not None:
            result = tag('pre', output, cls='output')
        left.append(layout.box(
            tag('form', tag('textarea', sql, name='sql', rows=10, cls='textareaSql',
                            placeholder='SELECT * FROM Properties;'),
                tag('div', tag('label', tag('input', type='checkbox', name='write', value='1'), ' ', t('Schreiben erlauben')),
                    layout.button('SQL ausführen', 'orange',
                                  data_confirm=t('Die Befehle laufen direkt auf der Datenbank dieses Bestands. Ausführen?')),
                    cls='rowWithObjects'),
                layout.hint(t('Mehrere Befehle mit Semikolon trennen. Ohne Haken läuft die Konsole nur lesend. Mit Haken '
                              'laufen alle Befehle in einer Transaktion: Scheitert einer, wird nichts geändert. Vorher '
                              'eine Sicherung ziehen.')),
                method='post', action='/settings/sql'),
            result, title='SQL-Konsole'))
    else:
        left.append(layout.box(layout.hint(t('Die SQL-Konsole steht nur Administratoren zur Verfügung.')), title='SQL-Konsole'))
    return layout.page(req, 'settings', layout.two_columns(left, right, even=True), 'Daten', _menu2(req, 'data'),
                       status=status)


@route('GET', '/settings/data')
def data(req: Request):
    return _data_page(req)


def _statements(sql: str) -> list:
    """Split a script into statements with SQLite's own notion of a complete statement."""
    out, current = [], ''
    for piece in sql.split(';'):
        current += piece + ';'
        if sqlite3.complete_statement(current):
            if current.strip(' ;\n\r\t'):
                out.append(current.strip())
            current = ''
    if current.strip(' ;\n\r\t'):
        out.append(current.strip())
    return out


_READ_ACTIONS = frozenset({sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
                           sqlite3.SQLITE_RECURSIVE})
_READ_PRAGMAS = frozenset({'table_info', 'table_xinfo', 'table_list', 'index_list', 'index_info', 'foreign_key_list'})
_VALUE_PRAGMAS = frozenset({'user_version', 'schema_version', 'foreign_keys', 'journal_mode'})


def _read_only(action, first, second, _database, _trigger):
    """Authorizer of the console without "Schreiben erlauben": reading, and nothing that could
    change that. A pragma inside the script cannot switch it off, because SQLite asks here
    before it runs any statement."""
    if action in _READ_ACTIONS:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA and (first in _READ_PRAGMAS or (first in _VALUE_PRAGMAS and second is None)):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _no_other_files(action, *_rest):
    """Authorizer of the console with writing allowed: everything but reaching for another database file."""
    return sqlite3.SQLITE_DENY if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH) else sqlite3.SQLITE_OK


@route('POST', '/settings/sql', admin=True)
def sql_console(req: Request):
    sql = req.form.get('sql', [''])[-1]
    write = req.f('write') == '1'
    lines = []
    connection = sqlite3.connect(req.db.path, timeout=10, isolation_level=None)
    try:
        connection.execute('PRAGMA foreign_keys = ON')
        if not write:
            connection.execute('PRAGMA query_only = ON')
        connection.execute('BEGIN')
        connection.set_authorizer(_no_other_files if write else _read_only)
        try:
            for statement in _statements(sql):
                cursor = connection.execute(statement)
                if cursor.description:
                    names = [d[0] for d in cursor.description]
                    rows = cursor.fetchmany(MAX_SQL_ROWS + 1)
                    lines.append(' | '.join(names))
                    lines.extend(' | '.join('' if v is None else str(v) for v in row) for row in rows[:MAX_SQL_ROWS])
                    lines.append(f'({len(rows[:MAX_SQL_ROWS])} Zeilen' + (', gekürzt)' if len(rows) > MAX_SQL_ROWS else ')'))
                else:
                    lines.append(f'OK, {cursor.rowcount} Zeilen geändert.' if cursor.rowcount >= 0 else 'OK.')
                lines.append('')
            connection.set_authorizer(None)
            connection.execute('COMMIT')
        except sqlite3.Error as error:
            connection.set_authorizer(None)
            connection.execute('ROLLBACK')
            lines.append(f'Fehler: {error}')
            lines.append('Nichts wurde geändert.')
    finally:
        connection.close()
    if write:
        req.db.log('sql', 'Console', None, sql[:300])
    return _data_page(req, sql, '\n'.join(lines) or '(keine Ausgabe)')


def _table_rows(db, table: str, property_id):
    """Rows of a table, optionally limited to a property and its units."""
    if table not in _tables(db):
        raise NotFound('table')
    columns = [r[0] for r in db.q('SELECT name FROM pragma_table_info(?)', (table,))]
    where, params = '', []
    if property_id and db.get('Properties', property_id) is not None:
        scope = properties.scope_ids(db, property_id)
        marks = ', '.join('?' for _ in scope)
        if table == 'Properties':
            where, params = f' WHERE ID IN ({marks})', scope
        elif 'PropertyID' in columns:
            where, params = f' WHERE PropertyID IN ({marks})', scope
    return columns, db.q(f'SELECT * FROM {table}{where}', params)


@route('GET', '/settings/export')
def export(req: Request):
    db = req.db
    table = req.q('table')
    stamp = now()[:10]
    if not table:
        dump = '\n'.join(db.conn.iterdump())
        return download(dump.encode('utf-8'), 'application/sql', f'uimmo-{stamp}.sql')
    columns, rows = _table_rows(db, table, req.q_id('property'))
    if req.q('format') == 'sql':
        lines = []
        for row in rows:
            values = ', '.join('NULL' if v is None else str(v) if isinstance(v, (int, float))
                               else "'" + str(v).replace("'", "''") + "'" for v in row)
            lines.append(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({values});")
        return download('\n'.join(lines).encode('utf-8'), 'application/sql', f'{table}-{stamp}.sql')
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=';', lineterminator='\r\n')
    writer.writerow(columns)
    for row in rows:
        # a leading =, +, - or @ would be run as a formula by spreadsheet programs
        writer.writerow(["'" + v if isinstance(v, str) and v[:1] in ('=', '+', '-', '@') else v for v in row])
    return download(('\ufeff' + buffer.getvalue()).encode('utf-8'), 'text/csv; charset=utf-8', f'{table}-{stamp}.csv')


@route('GET', '/settings/backup')
def backup(req: Request):
    """One ZIP with a consistent copy of the database and all files of the client."""
    db = req.db
    folder = db.files_dir / 'backups'
    folder.mkdir(parents=True, exist_ok=True)
    copy_path = folder / 'snapshot.db'
    target = sqlite3.connect(copy_path)
    try:
        db.conn.backup(target)                     # SQLite's backup API: never a plain file copy of a live database
    finally:
        target.close()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.write(copy_path, 'immo.db')
        for sub in ('documents', 'pictures'):
            for path in sorted((db.files_dir / sub).glob('*')):
                if path.is_file():
                    archive.write(path, f'{sub}/{path.name}')
    copy_path.unlink(missing_ok=True)
    db.log('backup', 'Client')
    return download(buffer.getvalue(), 'application/zip', f"uimmo-{req.client['Name']}-{now()[:10]}.zip")


# ── users (administrators) ───────────────────────────────────────────────────

def _user_fields(new: bool) -> list:
    return [
        forms.Field('UserName', 'Benutzername', required=new, readonly=not new, max_length=40),
        forms.Field('DisplayName', 'Anzeigename', max_length=80),
        forms.Field('Password', 'Neues Passwort' if not new else 'Passwort', 'password', required=new,
                    help='Leer lassen, um das Passwort zu behalten.' if not new else
                    f'Mindestens {system.MIN_PASSWORD_LENGTH} Zeichen.'),
        forms.Field('IsAdmin', 'Administrator', 'bool',
                    help='Darf Benutzer, Bestände und Freigaben verwalten. Die Daten eines Bestands sieht auch ein '
                         'Administrator nur mit Freigabe.'),
        forms.Field('IsActive', 'Aktiv', 'bool'),
    ]


def _grant_rows(rows: list, grants: dict, prefix: str) -> list:
    """Table rows with a role select per user or client."""
    out = []
    for row_id, label in rows:
        current = grants.get(row_id, '')
        options = [tag('option', t('kein Zugriff'), value='')] + [
            tag('option', t(text), value=role, selected=role == current) for role, text in ROLES.items()]
        out.append(tag('tr', tag('td', label), tag('td', tag('select', options, name=f'{prefix}{row_id}'))))
    return out


def _users_page(req: Request, selected=None, values=None, errors=None, status: int = 200):
    order = layout.Sorting(req, {'Benutzer': lambda u: u['UserName'], 'Anzeigename': lambda u: u['DisplayName'],
                                 'Admin': (lambda u: u['IsAdmin'], True), 'Aktiv': (lambda u: u['IsActive'], True)}, 'Benutzer')
    lines = [layout.row([u['UserName'], u['DisplayName'], '✔' if u['IsAdmin'] else '', '✔' if u['IsActive'] else '–',
                         layout.edit_icon(f"/admin/users?id={u['ID']}")], f"/admin/users?id={u['ID']}",
                        u['ID'] == selected, '' if u['IsActive'] else 'inactive') for u in order.apply(system.list_users())]
    left = layout.table(['Benutzer', 'Anzeigename', 'Admin', 'Aktiv', ''], lines, sorting=order)
    user = system.get_user(selected) if selected else None
    if values is None:
        values = dict(user) if user else {'IsActive': 1}
    grants = {}
    if user:
        for client in system.list_clients():
            role = system.grants_of_client(client['ID']).get(user['ID'])
            if role:
                grants[client['ID']] = role
    clients = [(c['ID'], c['Name']) for c in system.list_clients()]
    buttons = [layout.button('Speichern')]
    if user and user['ID'] != req.user['ID']:
        buttons.append(layout.button('Löschen', 'red', formaction='/admin/users/delete', formnovalidate=True,
                                     data_confirm=t('Diesen Benutzer löschen?')))
    form = tag('form', forms.hidden(id=user['ID'] if user else None),
               tag('h2', user['UserName'] if user else t('Neuer Benutzer')), tag('div', buttons, cls='rowWithObjects'),
               forms.render(_user_fields(user is None), values, errors),
               tag('h3', t('Freigegebene Bestände')),
               tag('table', _grant_rows(clients, grants, 'client_'), cls='form-table') if clients
               else layout.hint(t('Noch keine Bestände angelegt.')),
               layout.hint(t('Die Freigabe gilt für jeden Benutzer, auch für Administratoren: Ohne Freigabe ist ein '
                             'Bestand für ihn nicht sichtbar.')),
               method='post', action='/admin/users/save')
    extra = join([tag('span', cls='spacer'), layout.link_button('Neuer Benutzer', '/admin/users?new=1', small=True)])
    return layout.page(req, 'settings', layout.two_columns(left, [layout.box(form)]), 'Benutzer',
                       join([_menu2(req, 'users'), extra]), status=status)


@route('GET', '/admin/users', admin=True, client=False)
def users(req: Request):
    return _users_page(req, req.q_id())


@route('POST', '/admin/users/save', admin=True, client=False)
def users_save(req: Request):
    user_id = req.f_id()
    fields = _user_fields(user_id is None)
    values, errors = forms.parse(fields, req)
    if not errors:
        try:
            if user_id is None:
                user_id = system.create_user(values['UserName'], values['Password'] or '', values['DisplayName'],
                                             bool(values['IsAdmin']))
                if not values['IsActive']:
                    system.update_user(user_id, values['DisplayName'], bool(values['IsAdmin']), False)
            else:
                if user_id == req.user['ID'] and not (values['IsAdmin'] and values['IsActive']):
                    raise ValueError('Du kannst Dir die Administratorrechte nicht selbst nehmen.')
                system.update_user(user_id, values['DisplayName'], bool(values['IsAdmin']), bool(values['IsActive']))
                if values['Password']:
                    system.set_password(user_id, values['Password'])
            for client in system.list_clients():
                role = req.f(f"client_{client['ID']}")
                system.set_grant(user_id, client['ID'], role if role in ROLES else None)
        except ValueError as error:
            errors['UserName' if user_id is None else 'DisplayName'] = str(error)
        else:
            req.flash(t('Gespeichert.'))
            return redirect(f'/admin/users?id={user_id}')
    req.flash(forms.first_error(errors, fields), 'error')
    return _users_page(req, req.f_id(), values, errors, 400)


@route('POST', '/admin/users/delete', admin=True, client=False)
def users_delete(req: Request):
    user_id = req.f_id()
    if user_id == req.user['ID']:
        raise ValidationError('Den eigenen Benutzer kann man nicht löschen.')
    try:
        system.delete_user(user_id)
    except ValueError as error:
        raise ValidationError(str(error)) from None
    req.flash(t('Gelöscht.'))
    return redirect('/admin/users')


# ── clients (administrators) ─────────────────────────────────────────────────

CLIENT_ADMIN_FIELDS = [forms.Field('Name', 'Name des Bestands', required=True, max_length=80,
                                   help='Bei einer Hausverwaltung der Name des Kunden.'),
                       forms.Field('Notes', 'Notizen', 'textarea', max_length=2000),
                       forms.Field('IsActive', 'Aktiv', 'bool',
                                   help='Ein inaktiver Bestand ist für niemanden mehr sichtbar. Seine Daten bleiben erhalten.')]


def _clients_page(req: Request, selected=None, values=None, errors=None, status: int = 200):
    order = layout.Sorting(req, {'Bestand': lambda c: c['Name'], 'Aktiv': (lambda c: c['IsActive'], True),
                                 'Angelegt': (lambda c: c['CreatedAt'], True)}, 'Bestand')
    lines = [layout.row([c['Name'], c['Notes'][:60], '✔' if c['IsActive'] else '–', fmt_date(c['CreatedAt'][:10]),
                         layout.edit_icon(f"/admin/clients?id={c['ID']}")], f"/admin/clients?id={c['ID']}",
                        c['ID'] == selected, '' if c['IsActive'] else 'inactive') for c in order.apply(system.list_clients())]
    left = layout.table(['Bestand', 'Notizen', 'Aktiv', 'Angelegt', ''], lines, empty='Noch kein Bestand.', sorting=order)
    client = system.get_client(selected) if selected else None
    if values is None:
        values = dict(client) if client else {'IsActive': 1}
    # a new client is offered to the one who creates it: without a grant he could not open it
    grants = system.grants_of_client(client['ID']) if client else {req.user['ID']: 'write'}
    people = [(u['ID'], u['UserName'] + (' (Administrator)' if u['IsAdmin'] else '')) for u in system.list_users()]
    form = tag('form', forms.hidden(id=client['ID'] if client else None),
               tag('h2', client['Name'] if client else t('Neuer Bestand')), layout.button('Speichern'),
               forms.render(CLIENT_ADMIN_FIELDS, values, errors), tag('h3', t('Freigaben für Benutzer')),
               tag('table', _grant_rows(people, grants, 'user_'), cls='form-table'),
               layout.hint(t('Mehrere Bestände braucht nur, wer Immobilien für andere verwaltet: Eine Hausverwaltung '
                             'führt je Kunde einen Bestand. Für eigene Immobilien genügt der eigene. Jeder Bestand '
                             'hat seine eigene Datenbank und seinen eigenen Dateiordner. Ein Bestand wird nicht '
                             'gelöscht, nur deaktiviert.')),
               method='post', action='/admin/clients/save')
    extra = join([tag('span', cls='spacer'), layout.link_button('Neuer Bestand', '/admin/clients?new=1', small=True)])
    return layout.page(req, 'settings', layout.two_columns(left, [layout.box(form)]), 'Bestände',
                       join([_menu2(req, 'clients'), extra]), status=status)


@route('GET', '/admin/clients', admin=True, client=False)
def clients(req: Request):
    return _clients_page(req, req.q_id())


@route('POST', '/admin/clients/save', admin=True, client=False)
def clients_save(req: Request):
    client_id = req.f_id()
    values, errors = forms.parse(CLIENT_ADMIN_FIELDS, req)
    if not errors:
        try:
            if client_id is None:
                client_id = system.create_client(values['Name'], values['Notes'])
                if not values['IsActive']:
                    system.update_client(client_id, values['Name'], values['Notes'], False)
            else:
                system.update_client(client_id, values['Name'], values['Notes'], bool(values['IsActive']))
            for user in system.list_users():
                role = req.f(f"user_{user['ID']}")
                system.set_grant(user['ID'], client_id, role if role in ROLES else None)
        except ValueError as error:
            errors['Name'] = str(error)
        else:
            req.flash(t('Gespeichert.'))
            return redirect(f'/admin/clients?id={client_id}')
    req.flash(forms.first_error(errors, CLIENT_ADMIN_FIELDS), 'error')
    return _clients_page(req, req.f_id(), values, errors, 400)


# ── about ────────────────────────────────────────────────────────────────────

@route('GET', '/settings/about', client=False)          # license and source: for every user, with or without a client
def about(req: Request):
    from ..receipts import text
    facts = [('Version', APP_VERSION), ('Schema der Datenbank', SCHEMA_VERSION),
             ('Datenverzeichnis', str(config.data_root()) if req.user['IsAdmin'] else '–'),
             ('Texterkennung für Scans (Tesseract)', t('vorhanden') if text.ocr_available() else t('nicht installiert'))]
    body = tag('div', layout.box(
        tag('h1', 'uImmo'), tag('p', t('Selbst gehostete Immobilienverwaltung: Objekte, Mietverträge, Kontobewegungen, '
                                       'Dokumente und Nebenkostenabrechnung.')),
        tag('table', [tag('tr', tag('td', t(label)), tag('td', str(value))) for label, value in facts], cls='plainTable'),
        tag('h3', t('Lizenz und Quelltext')),
        # AGPL section 13: whoever uses the app over a network is told where its source is
        tag('p', t('uImmo ist freie Software unter der'), ' ',
            tag('a', 'GNU Affero General Public License 3.0 (AGPL-3.0-or-later)', href=LICENSE_URL, target='_blank',
                rel='noopener noreferrer'), '. ', t('Quelltext:'), ' ',
            tag('a', SOURCE_URL, href=SOURCE_URL, target='_blank', rel='noopener noreferrer'), '. ',
            t('Wer eine veränderte Fassung anderen über ein Netz bereitstellt, muss deren Quelltext ebenfalls unter der '
              'AGPL verfügbar machen. Eine kommerzielle Lizenz ohne diese Pflichten gibt es auf Anfrage:'),
            ' ', COMMERCIAL_CONTACT, '.'),
        tag('h3', t('Grenzen')),
        tag('p', t('uImmo rechnet und ordnet, es berät nicht. Fristen, Formvorschriften und die Umlagefähigkeit von Kosten '
                   'im Einzelfall prüft der Vermieter. Die Anwendung ist für das eigene Netz gedacht und gehört nicht '
                   'offen ins Internet.'))), cls='narrow gridMain')
    return layout.page(req, 'settings', body, 'Info', _menu2(req, 'about'))
