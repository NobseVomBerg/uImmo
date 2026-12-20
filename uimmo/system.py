# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Users, clients, grants and sessions: the system database.

A *client* (in the interface: "Bestand"; for a property manager one per customer) owns a complete stock of data in its own SQLite file and its own
file directory. A *user* logs in and works for one client at a time. Which clients a user may
open, and whether reading only or writing too, is a row in ``UserClients``. An administrator
may open every client and manages users and clients.

Passwords are stored as scrypt hashes. A session is a random token in a cookie; the database
keeps only its SHA-256, so a copy of the database opens no session.
"""
import datetime
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager

from . import config
from .util import now
from .version import SYSTEM_SCHEMA_VERSION

SESSION_HOURS = 12                     # a session ends this long after its last request
MIN_PASSWORD_LENGTH = 8
ROLES = ('read', 'write')

_SCRYPT = {'n': 2 ** 14, 'r': 8, 'p': 1}
_SCHEMA = """
CREATE TABLE IF NOT EXISTS Users (
    ID INTEGER PRIMARY KEY,
    UserName TEXT NOT NULL UNIQUE COLLATE NOCASE,
    DisplayName TEXT NOT NULL DEFAULT '',
    PasswordHash TEXT NOT NULL,
    IsAdmin INTEGER NOT NULL DEFAULT 0,
    IsActive INTEGER NOT NULL DEFAULT 1,
    CreatedAt TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS Clients (
    ID INTEGER PRIMARY KEY,
    Name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    Notes TEXT NOT NULL DEFAULT '',
    IsActive INTEGER NOT NULL DEFAULT 1,
    CreatedAt TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS UserClients (
    UserID INTEGER NOT NULL REFERENCES Users(ID) ON DELETE CASCADE,
    ClientID INTEGER NOT NULL REFERENCES Clients(ID) ON DELETE CASCADE,
    Role TEXT NOT NULL CHECK (Role IN ('read', 'write')),
    PRIMARY KEY (UserID, ClientID)
);
CREATE TABLE IF NOT EXISTS Sessions (
    TokenHash TEXT PRIMARY KEY,
    UserID INTEGER NOT NULL REFERENCES Users(ID) ON DELETE CASCADE,
    ClientID INTEGER,
    CsrfToken TEXT NOT NULL,
    Prefs TEXT NOT NULL DEFAULT '{}',
    Flash TEXT NOT NULL DEFAULT '',
    CreatedAt TEXT NOT NULL,
    ExpiresAt TEXT NOT NULL
);
"""


@contextmanager
def _connect():
    path = config.system_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys = ON')
    try:
        with con:
            yield con
    finally:
        con.close()


def init() -> None:
    """Create the system database if it is missing. Safe to call on every start."""
    with _connect() as con:
        con.executescript(_SCHEMA)
        con.execute(f'PRAGMA user_version = {SYSTEM_SCHEMA_VERSION}')
        con.execute('DELETE FROM Sessions WHERE ExpiresAt < ?', (now(),))


# ── passwords ────────────────────────────────────────────────────────────────

def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode('utf-8'), salt=salt, dklen=32, **_SCRYPT)
    return f"scrypt${_SCRYPT['n']}${_SCRYPT['r']}${_SCRYPT['p']}${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split('$')
        if scheme != 'scrypt':
            return False
        found = hashlib.scrypt(password.encode('utf-8'), salt=bytes.fromhex(salt), dklen=32,
                               n=int(n), r=int(r), p=int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(found, bytes.fromhex(digest))


# A hash to compare against when the user name is unknown, so that a wrong name takes as
# long as a wrong password.
_DUMMY_HASH = hash_password(secrets.token_hex(8))


def password_problem(password: str) -> str:
    """German sentence saying why a password is refused, or '' when it is fine."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f'Das Passwort braucht mindestens {MIN_PASSWORD_LENGTH} Zeichen.'
    if len(password) > 200:
        return 'Das Passwort ist zu lang.'
    return ''


# ── login throttle ───────────────────────────────────────────────────────────

# Attempts are counted per user name and scope, never per address: the only address a request
# carries is a header its sender writes himself, and a count he can reset is no count. The price
# is that somebody who knows a name can keep it locked; the app is built for the own network.
#
# An attempt is counted before its password is compared, under the lock: guesses sent at the same
# moment get no more than THROTTLE_AFTER comparisons. A success forgets the count.

_throttle_lock = threading.Lock()
_failures = {}                         # key -> [attempts in a row, locked until, last attempt]; monotonic seconds
THROTTLE_AFTER = 5                     # with the fifth failure in a row the lock begins
THROTTLE_SECONDS = 30                  # length of the lock; every further failure sets it again
THROTTLE_FORGET = 900                  # an entry lapses this long after its last attempt or the end of its lock
THROTTLE_ENTRIES = 10_000              # size limit of the table


def _throttle_key(username: str, scope: str):
    """The key failures of this name are counted under, or None for a name no user can have.

    Only valid names get an entry, so a key is short and the table cannot be filled with long texts.
    ``scope`` is a fixed word of the calling code, never a value from a request."""
    name = username.strip().lower()
    return f'{name}|{scope}' if _valid_username(name) else None


def _lapsed(entry, moment: float) -> bool:
    return moment >= max(entry[1], entry[2]) + THROTTLE_FORGET


def _make_room(moment: float) -> None:
    """Drop lapsed entries; if the table is still full, a tenth of it: unlocked entries first, the
    longest untouched first. Called with the lock held."""
    for key in [key for key, entry in _failures.items() if _lapsed(entry, moment)]:
        del _failures[key]
    surplus = len(_failures) - THROTTLE_ENTRIES + max(1, THROTTLE_ENTRIES // 10)
    if len(_failures) >= THROTTLE_ENTRIES and surplus > 0:
        order = sorted(_failures, key=lambda key: (moment < _failures[key][1], _failures[key][2]))
        for key in order[:surplus]:
            del _failures[key]


def _take_attempt(key: str) -> bool:
    """Count one attempt for the key. False while the key is locked: then nothing is counted."""
    moment = time.monotonic()
    with _throttle_lock:
        entry = _failures.get(key)
        if entry is not None and _lapsed(entry, moment):
            del _failures[key]
            entry = None
        if entry is not None and moment < entry[1]:
            return False
        if entry is None:
            if len(_failures) >= THROTTLE_ENTRIES:
                _make_room(moment)
            entry = _failures[key] = [0, 0.0, moment]
        entry[0] += 1
        entry[2] = moment
        if entry[0] >= THROTTLE_AFTER:
            entry[1] = moment + THROTTLE_SECONDS
        return True


def _forget_attempts(key: str) -> None:
    with _throttle_lock:
        _failures.pop(key, None)


def login_locked(username: str, scope: str = '') -> bool:
    """Whether attempts for this name are refused at the moment."""
    key = _throttle_key(username, scope)
    if key is None:
        return False
    with _throttle_lock:
        entry = _failures.get(key)
        return entry is not None and time.monotonic() < entry[1]


# ── users ────────────────────────────────────────────────────────────────────

def _valid_username(name: str) -> bool:
    return 2 <= len(name) <= 40 and all(c.isalnum() or c in '._-' for c in name) and name.isascii()


def user_count() -> int:
    with _connect() as con:
        return con.execute('SELECT COUNT(*) FROM Users').fetchone()[0]


def list_users() -> list:
    with _connect() as con:
        return [dict(r) for r in con.execute(
            'SELECT ID, UserName, DisplayName, IsAdmin, IsActive, CreatedAt FROM Users ORDER BY UserName')]


def get_user(user_id):
    with _connect() as con:
        row = con.execute('SELECT ID, UserName, DisplayName, IsAdmin, IsActive, CreatedAt FROM Users WHERE ID = ?',
                          (user_id,)).fetchone()
        return dict(row) if row else None


def create_user(username: str, password: str, display_name: str = '', is_admin: bool = False) -> int:
    """Create a user. Raises ValueError with a German sentence when the input is refused."""
    username = username.strip()
    if not _valid_username(username):
        raise ValueError('Der Benutzername darf nur Buchstaben, Ziffern, Punkt, Minus und Unterstrich enthalten '
                         '(2 bis 40 Zeichen).')
    problem = password_problem(password)
    if problem:
        raise ValueError(problem)
    with _connect() as con:
        if con.execute('SELECT 1 FROM Users WHERE UserName = ?', (username,)).fetchone():
            raise ValueError('Diesen Benutzernamen gibt es schon.')
        cur = con.execute(
            'INSERT INTO Users (UserName, DisplayName, PasswordHash, IsAdmin, CreatedAt) VALUES (?, ?, ?, ?, ?)',
            (username, display_name.strip()[:80], hash_password(password), int(bool(is_admin)), now()))
        return cur.lastrowid


def update_user(user_id: int, display_name: str, is_admin: bool, is_active: bool) -> None:
    """Change a user. The last active administrator cannot be demoted or deactivated."""
    with _connect() as con:
        if not (is_admin and is_active):
            others = con.execute('SELECT COUNT(*) FROM Users WHERE IsAdmin = 1 AND IsActive = 1 AND ID <> ?',
                                 (user_id,)).fetchone()[0]
            if not others:
                raise ValueError('Es muss mindestens ein aktiver Administrator bleiben.')
        con.execute('UPDATE Users SET DisplayName = ?, IsAdmin = ?, IsActive = ? WHERE ID = ?',
                    (display_name.strip()[:80], int(bool(is_admin)), int(bool(is_active)), user_id))
        if not is_active:
            con.execute('DELETE FROM Sessions WHERE UserID = ?', (user_id,))


def set_password(user_id: int, password: str) -> None:
    problem = password_problem(password)
    if problem:
        raise ValueError(problem)
    with _connect() as con:
        con.execute('UPDATE Users SET PasswordHash = ? WHERE ID = ?', (hash_password(password), user_id))
        con.execute('DELETE FROM Sessions WHERE UserID = ?', (user_id,))


def delete_user(user_id: int) -> None:
    with _connect() as con:
        row = con.execute('SELECT IsAdmin, IsActive FROM Users WHERE ID = ?', (user_id,)).fetchone()
        if row and row['IsAdmin'] and row['IsActive']:
            others = con.execute('SELECT COUNT(*) FROM Users WHERE IsAdmin = 1 AND IsActive = 1 AND ID <> ?',
                                 (user_id,)).fetchone()[0]
            if not others:
                raise ValueError('Es muss mindestens ein aktiver Administrator bleiben.')
        con.execute('DELETE FROM Users WHERE ID = ?', (user_id,))


def verify_login(username: str, password: str, scope: str = ''):
    """The user row for a correct name and password, else None - also while the name is locked.

    Failures are counted per name and ``scope``. The scope keeps purposes apart (the login, the
    change of the own password) and is a fixed word of the caller, never a value from a request."""
    key = _throttle_key(username, scope)
    if key is None or not _take_attempt(key):
        return None
    with _connect() as con:
        row = con.execute('SELECT * FROM Users WHERE UserName = ? AND IsActive = 1', (username.strip(),)).fetchone()
    ok = check_password(password, row['PasswordHash'] if row else _DUMMY_HASH) and row is not None
    if ok:
        _forget_attempts(key)
    return dict(row) if ok else None


# ── clients and grants ───────────────────────────────────────────────────────

def list_clients(active_only: bool = False) -> list:
    with _connect() as con:
        sql = 'SELECT * FROM Clients' + (' WHERE IsActive = 1' if active_only else '') + ' ORDER BY Name'
        return [dict(r) for r in con.execute(sql)]


def get_client(client_id):
    with _connect() as con:
        row = con.execute('SELECT * FROM Clients WHERE ID = ?', (client_id,)).fetchone()
        return dict(row) if row else None


def create_client(name: str, notes: str = '') -> int:
    name = ' '.join(name.split())
    if not 1 <= len(name) <= 80:
        raise ValueError('Der Bestand braucht einen Namen (höchstens 80 Zeichen).')
    with _connect() as con:
        if con.execute('SELECT 1 FROM Clients WHERE Name = ?', (name,)).fetchone():
            raise ValueError('Einen Bestand mit diesem Namen gibt es schon.')
        cur = con.execute('INSERT INTO Clients (Name, Notes, CreatedAt) VALUES (?, ?, ?)', (name, notes[:2000], now()))
        return cur.lastrowid


def update_client(client_id: int, name: str, notes: str, is_active: bool) -> None:
    name = ' '.join(name.split())
    if not 1 <= len(name) <= 80:
        raise ValueError('Der Bestand braucht einen Namen (höchstens 80 Zeichen).')
    with _connect() as con:
        if con.execute('SELECT 1 FROM Clients WHERE Name = ? AND ID <> ?', (name, client_id)).fetchone():
            raise ValueError('Einen Bestand mit diesem Namen gibt es schon.')
        con.execute('UPDATE Clients SET Name = ?, Notes = ?, IsActive = ? WHERE ID = ?',
                    (name, notes[:2000], int(bool(is_active)), client_id))


def grants_of_client(client_id: int) -> dict:
    """``{UserID: Role}`` of one client."""
    with _connect() as con:
        return {r['UserID']: r['Role'] for r in
                con.execute('SELECT UserID, Role FROM UserClients WHERE ClientID = ?', (client_id,))}


def set_grant(user_id: int, client_id: int, role) -> None:
    """Grant ``role`` ('read' or 'write') on a client, or take the grant away with ``None``."""
    with _connect() as con:
        if role is None:
            con.execute('DELETE FROM UserClients WHERE UserID = ? AND ClientID = ?', (user_id, client_id))
        elif role in ROLES:
            con.execute('INSERT INTO UserClients (UserID, ClientID, Role) VALUES (?, ?, ?) '
                        'ON CONFLICT (UserID, ClientID) DO UPDATE SET Role = excluded.Role',
                        (user_id, client_id, role))
        else:
            raise ValueError('unknown role')


def clients_of_user(user: dict) -> list:
    """Active clients a user may open, each with the key ``Role``.

    Only grants count, for administrators too: being an administrator means managing users,
    clients and grants, not seeing every client's data. He can grant himself a client."""
    with _connect() as con:
        rows = con.execute('SELECT c.*, uc.Role FROM Clients c JOIN UserClients uc ON uc.ClientID = c.ID '
                           'WHERE uc.UserID = ? AND c.IsActive = 1 ORDER BY c.Name', (user['ID'],))
        return [dict(r) for r in rows]


def role_for(user: dict, client_id) -> str:
    """'write', 'read' or '' (no access) for a user and a client."""
    for client in clients_of_user(user):
        if client['ID'] == client_id:
            return client['Role']
    return ''


# ── sessions ─────────────────────────────────────────────────────────────────

def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode('ascii', 'replace')).hexdigest()


def _expiry() -> str:
    return (datetime.datetime.now(datetime.timezone.utc)
            + datetime.timedelta(hours=SESSION_HOURS)).strftime('%Y-%m-%d %H:%M:%S')


def create_session(user: dict) -> str:
    """Open a session for a user and return its token. The first client of the user is preselected."""
    token = secrets.token_urlsafe(32)
    clients = clients_of_user(user)
    with _connect() as con:
        con.execute('INSERT INTO Sessions (TokenHash, UserID, ClientID, CsrfToken, CreatedAt, ExpiresAt) '
                    'VALUES (?, ?, ?, ?, ?, ?)',
                    (_hash_token(token), user['ID'], clients[0]['ID'] if clients else None,
                     secrets.token_urlsafe(24), now(), _expiry()))
    return token


def get_session(token: str):
    """The session for a cookie token with its user, or None. Extends the session's life."""
    if not token or len(token) > 200:
        return None
    key = _hash_token(token)
    with _connect() as con:
        row = con.execute(
            'SELECT s.*, u.UserName, u.DisplayName, u.IsAdmin FROM Sessions s JOIN Users u ON u.ID = s.UserID '
            'WHERE s.TokenHash = ? AND s.ExpiresAt >= ? AND u.IsActive = 1', (key, now())).fetchone()
        if row is None:
            return None
        con.execute('UPDATE Sessions SET ExpiresAt = ? WHERE TokenHash = ?', (_expiry(), key))
    session = dict(row)
    try:
        session['Prefs'] = json.loads(session['Prefs']) or {}
    except ValueError:
        session['Prefs'] = {}
    session['User'] = {'ID': row['UserID'], 'UserName': row['UserName'], 'DisplayName': row['DisplayName'],
                       'IsAdmin': row['IsAdmin']}
    return session


def end_session(token: str) -> None:
    with _connect() as con:
        con.execute('DELETE FROM Sessions WHERE TokenHash = ?', (_hash_token(token),))


def update_session(token_hash: str, **fields) -> None:
    """Set ``ClientID``, ``Prefs`` (a dict) or ``Flash`` (text) of a session."""
    allowed = {'ClientID', 'Prefs', 'Flash'}
    if not fields or set(fields) - allowed:
        raise ValueError('unknown session field')
    if 'Prefs' in fields:
        fields['Prefs'] = json.dumps(fields['Prefs'])
    sets = ', '.join(f'{name} = ?' for name in fields)
    with _connect() as con:
        con.execute(f'UPDATE Sessions SET {sets} WHERE TokenHash = ?', (*fields.values(), token_hash))
