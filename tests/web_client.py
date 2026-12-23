# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""A small browser stand-in for the web tests: it calls the gate (``http.process``) without a socket.

``Client`` keeps the session cookie and the CSRF token of one user, ``flash`` reads the message
of the last action from a page. The fixtures build users and clients directly in the system
database, so a test starts from a known state.
"""
import contextlib
import html as html_lib
import re
import uuid
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

from uimmo import system
from uimmo.db import open_client
from uimmo.web import app, http  # noqa: F401  (importing app registers every route)

HOST = 'immo.test'
PASSWORD = 'correct-horse-9'
_CSRF = re.compile(r'<meta name="csrf-token" content="([^"]*)">')
_FLASH = re.compile(r'<div id="flash" data-text="([^"]*)" data-type="([^"]*)">')
_COOKIE = re.compile(r'uimmo_session=([^;]*)')


class Client:
    """One browser: cookie jar for the session cookie, the CSRF token of the last page seen."""

    def __init__(self, host: str = HOST):
        self.host = host
        self.cookie = ''
        self.csrf = ''
        self.user_id = None
        self.client_id = None

    # ── requests ────────────────────────────────────────────────────────────

    def _headers(self, extra=None) -> dict:
        headers = {'Host': self.host}
        if self.cookie:
            headers['Cookie'] = f'uimmo_session={self.cookie}'
        headers.update(extra or {})
        return headers

    def _remember(self, response) -> None:
        for name, value in response.headers:
            if name.lower() == 'set-cookie':
                found = _COOKIE.match(value)
                if found:
                    self.cookie = found.group(1)
        found = _CSRF.search(response.text) if response.header('Content-Type', '').startswith('text/html') else None
        if found and found.group(1):
            self.csrf = found.group(1)

    def request(self, method: str, path: str, body: bytes = b'', headers=None):
        response = http.process(method, path, self._headers(headers), body)
        self._remember(response)
        return response

    def get(self, path: str, headers=None):
        return self.request('GET', path.partition('#')[0], headers=headers)     # a browser keeps the anchor to itself

    def post(self, path: str, form=None, files=None, headers=None, csrf=True):
        """POST a form. ``csrf``: True sends the token of the session, False none, a string that string.
        ``files``: list of ``(field, file name, bytes, content type)``; then the body is multipart."""
        fields = dict(form or {})
        if csrf is True:
            if self.csrf:
                fields['csrf'] = self.csrf
        elif csrf:
            fields['csrf'] = csrf
        headers = dict(headers or {})
        if files:
            boundary = 'b' + uuid.uuid4().hex
            parts = []
            for name, values in fields.items():
                for value in values if isinstance(values, (list, tuple)) else [values]:
                    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
                                 + str(value).encode('utf-8') + b'\r\n')
            for name, filename, data, content_type in files:
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                             f'Content-Type: {content_type}\r\n\r\n'.encode() + data + b'\r\n')
            body = b''.join(parts) + f'--{boundary}--\r\n'.encode()
            headers['Content-Type'] = f'multipart/form-data; boundary={boundary}'
        else:
            body = urlencode(fields, doseq=True).encode('utf-8')
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
        return self.request('POST', path, body, headers)

    # ── session ─────────────────────────────────────────────────────────────

    def login(self, user: str, password: str = PASSWORD, next_url: str = ''):
        """Sign in and read the CSRF token from the first page of the session. Returns the login response."""
        response = self.post('/login', {'username': user, 'password': password, 'next': next_url}, csrf=False)
        if response.status == 303 and self.cookie:
            self.refresh_csrf()
        return response

    def refresh_csrf(self) -> None:
        """Open a page that every signed-in user may see, for the token in its head."""
        self.csrf = ''
        for path in ('/settings/about', '/no-client', '/admin/clients'):
            self.get(path)
            if self.csrf:
                return


def flash(response):
    """``(text, type)`` of the message on a page, or None."""
    found = _FLASH.search(response.text)
    return (html_lib.unescape(found.group(1)), found.group(2)) if found else None


def counts(client_id: int) -> dict:
    """Row count of every table of a client's database except the change log."""
    with contextlib.closing(open_client(client_id)) as db:
        tables = [r[0] for r in db.q("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                                     "AND name <> 'ChangeLog' ORDER BY name")]
        return {name: db.val(f'SELECT COUNT(*) FROM {name}') for name in tables}


def rows(client_id: int, sql: str, params=()) -> list:
    """Rows of a query on a client's database, as tuples."""
    with contextlib.closing(open_client(client_id)) as db:
        return [tuple(r) for r in db.q(sql, params)]


def value(client_id: int, sql: str, params=()):
    """The first value of a query on a client's database."""
    with contextlib.closing(open_client(client_id)) as db:
        return db.val(sql, params)


def get_paths() -> list:
    """Every address with a GET route."""
    return sorted(path for (method, path) in http.ROUTES if method == 'GET')


# ── fixtures (imported by the test files) ────────────────────────────────────

@pytest.fixture(autouse=True)
def clean_state(data_root):
    """A fresh system database and an empty login throttle for each test."""
    system._failures.clear()
    system.init()
    yield
    system._failures.clear()


@pytest.fixture
def site(clean_state):
    """Two clients, 'A' and 'B'."""
    return SimpleNamespace(a=system.create_client('A'), b=system.create_client('B'))


def _signed_in(site, name: str, role, is_admin: bool = False, client_id=None) -> Client:
    user_id = system.create_user(name, PASSWORD, name.title(), is_admin=is_admin)
    if role:
        system.set_grant(user_id, client_id or site.a, role)
    client = Client()
    assert client.login(name).status == 303
    client.user_id, client.client_id = user_id, site.a
    return client


@pytest.fixture
def admin(site) -> Client:
    """An administrator with a grant for both clients (being an administrator opens none); works for client A first."""
    client = _signed_in(site, 'admin', 'write', is_admin=True)
    system.set_grant(client.user_id, site.b, 'write')
    return client


@pytest.fixture
def writer(site) -> Client:
    """A user with the role 'write' for client A."""
    return _signed_in(site, 'writer', 'write')


@pytest.fixture
def reader(site) -> Client:
    """A user with the role 'read' for client A."""
    return _signed_in(site, 'reader', 'read')


@pytest.fixture
def stranger(site) -> Client:
    """A user without any grant."""
    return _signed_in(site, 'stranger', None)


@pytest.fixture
def demo(site, admin) -> Client:
    """The administrator, with the demo data built into client A."""
    from uimmo.demo import flows
    with contextlib.closing(open_client(site.a, 'demo')) as db:
        flows.build(db)
    return admin
