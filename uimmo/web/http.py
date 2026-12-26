# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Requests, responses, routes and the gate every request passes.

There is no framework: ``http.server`` from the standard library carries the sockets, this
module does the rest. A page is a function that takes a :class:`Request` and returns a
:class:`Response`; it is registered with ``@route``.

**The gate** (``process``) is the only way to a page function, and it is where the rules live:

* without a user nothing but the first-time setup is reachable; without a session nothing but
  the login page;
* an action with a side effect is a POST - there is no GET route that changes data - and every
  POST of a session must carry the session's CSRF token and come from the same origin;
* a request body has a size limit per route and is read only after the route is known;
* a route marked ``client`` runs against the database of the client the session has chosen,
  and only if the user has been granted that client; writing needs the role ``write``;
* a route marked ``admin`` needs an administrator;
* an error the user can fix (``ValidationError``) becomes a message on the page they came from;
  any other exception is logged and answered with a fixed sentence.
"""
import datetime
import hmac
import json as _json
import mimetypes
import sys
import traceback
from dataclasses import dataclass
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from .. import system
from ..db import open_client
from ..errors import NotFound, ValidationError
from ..util import to_date
from .multipart import parse_multipart

COOKIE = 'uimmo_session'
HEALTH_PATH = '/healthz'
MAX_FORM_BYTES = 1024 * 1024
MAX_UPLOAD_BYTES = 60 * 1024 * 1024
STATIC_DIR = Path(__file__).resolve().parent / 'static'
STATIC_FILES = {'immo.css': 'text/css; charset=utf-8', 'app.js': 'text/javascript; charset=utf-8',
                'favicon.svg': 'image/svg+xml'}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; object-src 'self'; "
       "frame-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'self'")


@dataclass
class Route:
    handler: object
    method: str
    path: str
    auth: bool = True
    client: bool = True
    admin: bool = False
    write: bool = True              # a POST on a client route needs the role 'write'
    max_body: int = MAX_FORM_BYTES


ROUTES = {}


def view_path(method: str, path: str) -> str:
    """The address of the page a request belongs to: its own for a GET, for an action the
    longest page address it lies under (``/leases`` for ``/leases/term/save``). An action that
    refuses its form draws the page again; the links and filters on it lead to the page."""
    if method in ('GET', 'HEAD'):
        return path
    best = ''
    for kind, page in ROUTES:
        if kind == 'GET' and len(page) > len(best) and (path == page or path.startswith(page.rstrip('/') + '/')):
            best = page
    return best or path


def route(method: str, path: str, **options):
    """Register a page function for ``method`` and ``path``."""
    def register(handler):
        ROUTES[(method, path)] = Route(handler, method, path, **options)
        return handler
    return register


class Response:
    def __init__(self, body: bytes = b'', status: int = 200, content_type: str = 'text/html; charset=utf-8',
                 headers=None):
        self.body = body
        self.status = status
        self.headers = [('Content-Type', content_type)] + list(headers or [])

    @property
    def text(self) -> str:
        return self.body.decode('utf-8', 'replace')

    def header(self, name: str, default=None):
        for key, value in self.headers:
            if key.lower() == name.lower():
                return value
        return default


def html(markup, status: int = 200) -> Response:
    return Response(str(markup).encode('utf-8'), status,
                    headers=[('Content-Security-Policy', CSP), ('Cache-Control', 'no-store')])


def redirect(location: str) -> Response:
    return Response(b'', 303, headers=[('Location', location), ('Cache-Control', 'no-store')])


def json(value, status: int = 200) -> Response:
    return Response(_json.dumps(value, ensure_ascii=False).encode('utf-8'), status,
                    'application/json; charset=utf-8', [('Cache-Control', 'no-store')])


def plain(text: str, status: int = 200) -> Response:
    return Response(text.encode('utf-8'), status, 'text/plain; charset=utf-8', [('Cache-Control', 'no-store')])


def download(data: bytes, content_type: str, filename: str, inline: bool = False) -> Response:
    """A file for the browser. Only types known to be harmless are shown inline."""
    disposition = 'inline' if inline else 'attachment'
    ascii_name = filename.encode('ascii', 'replace').decode('ascii').replace('"', '').replace('\\', '')
    headers = [('Content-Disposition', f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"),
               ('Cache-Control', 'private, max-age=0, must-revalidate')]
    return Response(data, 200, content_type, headers)


def safe_local_url(value: str, default: str = '/') -> str:
    """A redirect target inside this app: a path that starts with one slash, or the default."""
    if isinstance(value, str) and value.startswith('/') and not value.startswith('//') and '\\' not in value \
            and '\n' not in value and '\r' not in value:
        return value
    return default


class Request:
    def __init__(self, method: str, target: str, headers, body: bytes = b''):
        parts = urlsplit(target)
        self.method = method
        self.path = parts.path
        self.view = view_path(method, parts.path)
        self.query = parse_qs(parts.query, keep_blank_values=True, max_num_fields=200)
        self.headers = headers
        self.body = body
        self.form = {}
        self.files = []
        self.session = None
        self.user = None
        self.client = None
        self.role = ''
        self.db = None
        self.route = None
        self._prefs_dirty = False

    # ── values ──────────────────────────────────────────────────────────────

    def q(self, name: str, default: str = '') -> str:
        values = self.query.get(name)
        return values[-1].strip() if values else default

    def f(self, name: str, default: str = '') -> str:
        values = self.form.get(name)
        return values[-1].strip() if values else default

    def f_all(self, name: str) -> list:
        return [v.strip() for v in self.form.get(name, [])]

    @staticmethod
    def _as_id(text):
        return int(text) if text.isascii() and text.isdigit() and len(text) <= 12 else None

    def q_id(self, name: str = 'id'):
        """A record ID from the address: digits only, else None."""
        return self._as_id(self.q(name))

    def f_id(self, name: str = 'id'):
        return self._as_id(self.f(name))

    def f_ids(self, name: str = 'id') -> list:
        """The record IDs of all fields of this name (ticked rows of a list), each once, in their order."""
        return [found for found in dict.fromkeys(map(self._as_id, self.f_all(name))) if found is not None]

    def wants_json(self) -> bool:
        return 'application/json' in (self.headers.get('Accept') or '')

    def cookie(self, name: str) -> str:
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get('Cookie') or '')
        except Exception:
            return ''
        return jar[name].value if name in jar else ''

    # ── session state ───────────────────────────────────────────────────────

    def flash(self, text: str, kind: str = 'success') -> None:
        """A message for the next page this session opens."""
        if self.session:
            payload = _json.dumps({'text': text[:1500], 'type': kind}, ensure_ascii=False)
            system.update_session(self.session['TokenHash'], Flash=payload)
            self.session['Flash'] = payload

    def take_flash(self):
        if not self.session or not self.session.get('Flash'):
            return None
        try:
            message = _json.loads(self.session['Flash'])
        except ValueError:
            message = None
        system.update_session(self.session['TokenHash'], Flash='')
        self.session['Flash'] = ''
        return message

    @property
    def prefs(self) -> dict:
        return self.session['Prefs'] if self.session else {}

    def set_pref(self, name: str, value) -> None:
        # "not stored" is not the same as "stored as None": the period None means all years
        if self.session and (name not in self.prefs or self.prefs[name] != value):
            self.prefs[name] = value
            self._prefs_dirty = True

    def save_prefs(self) -> None:
        if self.session and self._prefs_dirty:
            system.update_session(self.session['TokenHash'], Prefs=self.prefs)
            self._prefs_dirty = False

    def choice(self, name: str, allowed, default: str = '', page: str = None) -> str:
        """A filter value: taken from the address when given there (and remembered), else the
        remembered one. Only values from ``allowed`` count. The value is remembered per page;
        an action of a page names it with ``page`` to see the filter of its list."""
        key = f'{page or self.view}:{name}'
        if name in self.query and page in (None, self.view):
            value = self.q(name)
            self.set_pref(key, value if value in allowed else default)
        value = self.prefs.get(key, default)
        return value if value in allowed else default

    def period(self):
        """The time filter of the session as ``(from, to)`` ISO dates, or None for "all".
        ``?year=2025``, ``?year=all`` and ``?from=…&to=…`` change it for all pages."""
        if 'year' in self.query:
            year = self.q('year')
            if year == 'all':
                self.set_pref('period', None)
            elif year.isascii() and year.isdigit() and 1990 <= int(year) <= 2100:
                self.set_pref('period', [f'{year}-01-01', f'{year}-12-31'])
        elif 'from' in self.query or 'to' in self.query:
            first, last = to_date(self.q('from')), to_date(self.q('to'))
            if first and last and first <= last:
                self.set_pref('period', [first.isoformat(), last.isoformat()])
        if 'period' not in self.prefs:
            year = datetime.date.today().year
            self.set_pref('period', [f'{year}-01-01', f'{year}-12-31'])
        stored = self.prefs.get('period')
        return (stored[0], stored[1]) if stored else None

    def property_filter(self):
        """The property filter of the session: the selected ID or None. ``?property=`` changes it -
        but not on the way to an empty form (``?new=1&property=…``), where it only says which
        property the new record is for: a filter set there would stay on, unseen, for every list.
        The select box of the menu says ``filter=1`` and is a choice on every page."""
        if 'property' in self.query and ('new' not in self.query or 'filter' in self.query):
            self.set_pref('property', self.q_id('property'))
        selected = self.prefs.get('property')
        if selected and (self.db is None or self.db.get('Properties', selected) is None):
            self.set_pref('property', None)
            return None
        return selected

    def url(self, path: str = None, **changes) -> str:
        """The current address with some query values replaced (None removes one)."""
        query = {name: values[-1] for name, values in self.query.items()}
        for name, value in changes.items():
            if value is None:
                query.pop(name, None)
            else:
                query[name] = str(value)
        text = urlencode(query)
        return (path or self.view) + ('?' + text if text else '')

    def back(self, default: str = '/') -> str:
        """Where to go after an action: the form field ``back``, else ``default``."""
        return safe_local_url(self.f('back'), default)


# ── the gate ─────────────────────────────────────────────────────────────────

def _static(path: str) -> Response:
    name = path[len('/static/'):]
    if name not in STATIC_FILES:
        return plain('Nicht gefunden.', 404)
    data = (STATIC_DIR / name).read_bytes()
    return Response(data, 200, STATIC_FILES[name], [('Cache-Control', 'public, max-age=31536000, immutable')])


def _same_origin(headers) -> bool:
    """A POST must come from a page of this app. Browsers send Origin with every POST; a
    request without it is not from a browser form and is judged by its CSRF token alone."""
    origin = headers.get('Origin')
    if not origin or origin == 'null':
        return origin != 'null'
    host = headers.get('X-Forwarded-Host') or headers.get('Host') or ''
    return urlsplit(origin).netloc.lower() == host.lower()


def _parse_body(req: Request) -> None:
    content_type = (req.headers.get('Content-Type') or '').lower()
    if content_type.startswith('multipart/form-data'):
        for part in parse_multipart(req.headers.get('Content-Type'), req.body):
            if part.is_file:
                if part.filename:
                    req.files.append(part)
            elif part.name:
                req.form.setdefault(part.name, []).append(part.content.decode('utf-8', 'replace'))
    elif content_type.startswith('application/json'):
        try:
            data = _json.loads(req.body.decode('utf-8'))
        except ValueError:
            data = {}
        if isinstance(data, dict):
            req.form = {str(k): [str(v)] for k, v in data.items() if isinstance(v, (str, int, float))}
    else:
        try:
            req.form = parse_qs(req.body.decode('utf-8'), keep_blank_values=True, max_num_fields=5000)      # a list with all its rows ticked
        except (UnicodeDecodeError, ValueError):
            req.form = {}


def find_route(method: str, target: str):
    return ROUTES.get(('GET' if method == 'HEAD' else method, urlsplit(target).path))


def process(method: str, target: str, headers, body: bytes = b'') -> Response:
    """Answer one request. ``headers`` is anything with ``.get(name)``."""
    from . import layout                      # imported here: the layout module imports this one
    path = urlsplit(target).path
    if path.startswith('/static/'):
        return _static(path)
    if path == HEALTH_PATH and method in ('GET', 'HEAD'):
        # the container's health check: answers before any user exists, touches no database
        return plain('ok')
    found = find_route(method, target)
    if found is None:
        if any((m, path) in ROUTES for m in ('GET', 'POST')):
            return plain('Diese Adresse nimmt die Anfrage so nicht an.', 405)
        return plain('Nicht gefunden.', 404)

    req = Request(method, target, headers, body)
    req.route = found
    wants_data = req.wants_json() or path.startswith('/api/')

    def refuse(status: int, text: str) -> Response:
        return json({'error': text}, status) if wants_data else plain(text, status)

    if system.user_count() == 0 and path != '/setup':
        return redirect('/setup')
    req.session = system.get_session(req.cookie(COOKIE))
    if req.session:
        req.user = req.session['User']
    if found.auth and req.session is None:
        if method == 'POST' or wants_data:
            return refuse(401, 'Bitte neu anmelden.')
        return redirect('/login' + ('?next=' + quote(target, safe='') if target not in ('/', '') else ''))

    if method == 'POST':
        if not _same_origin(headers):
            return refuse(403, 'Die Anfrage kam nicht von dieser Anwendung.')
        _parse_body(req)
        if req.session is not None:
            token = req.f('csrf') or (headers.get('X-CSRF-Token') or '')
            if not hmac.compare_digest(token.encode('utf-8'), req.session['CsrfToken'].encode('utf-8')):
                return refuse(403, 'Die Sitzung passt nicht zur Anfrage. Bitte die Seite neu laden.')
    if found.admin and not (req.user and req.user['IsAdmin']):
        return refuse(403, 'Das dürfen nur Administratoren.')

    try:
        if found.client and req.session is not None:
            available = system.clients_of_user(req.user)
            chosen = next((c for c in available if c['ID'] == req.session['ClientID']), None)
            if chosen is None and available:
                chosen = available[0]
                system.update_session(req.session['TokenHash'], ClientID=chosen['ID'])
            if chosen is None:
                return refuse(403, 'Kein Bestand freigegeben.') if wants_data or method == 'POST' \
                    else redirect('/no-client')
            req.client, req.role = chosen, chosen['Role']
            if method == 'POST' and found.write and req.role != 'write':
                return refuse(403, 'Für diesen Bestand hast Du nur Lesezugriff.')
            req.db = open_client(chosen['ID'], req.user['UserName'])
        try:
            response = found.handler(req)
        except ValidationError as error:
            if wants_data:
                return json({'error': error.message}, 400)
            req.flash(error.message, 'error')
            response = redirect(req.back(safe_local_url(_referer_path(headers), '/')))
        except NotFound:
            if wants_data:
                return json({'error': 'Nicht gefunden.'}, 404)
            response = layout.message_page(req, 'Nicht gefunden',
                                           'Den Eintrag gibt es nicht (mehr).', status=404)
        req.save_prefs()
        return response
    except Exception:                                  # logged in full, answered with a fixed sentence
        traceback.print_exc(file=sys.stderr)
        return refuse(500, 'Interner Fehler. Einzelheiten stehen im Protokoll des Servers.')
    finally:
        if req.db is not None:
            req.db.close()


def _referer_path(headers) -> str:
    referer = headers.get('Referer') or ''
    parts = urlsplit(referer)
    return parts.path + ('?' + parts.query if parts.query else '') if parts.path else '/'


def session_cookie(token: str, headers, clear: bool = False) -> tuple:
    secure = '; Secure' if (headers.get('X-Forwarded-Proto') or '').lower() == 'https' else ''
    if clear:
        return 'Set-Cookie', f'{COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0{secure}'
    return 'Set-Cookie', f'{COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax{secure}'


def guess_type(filename: str) -> str:
    return mimetypes.guess_type(filename)[0] or 'application/octet-stream'
