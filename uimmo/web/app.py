# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The web server: sockets in, ``http.process`` in the middle, bytes out.

Importing this module registers all routes (each ``pages_*`` module does so when imported).
``main`` is what ``python main.py`` runs.
"""
import argparse
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .. import config, system
from ..version import APP_VERSION
from . import http
from . import (api, pages_accounts, pages_auth, pages_contacts, pages_dashboard, pages_documents,  # noqa: F401
               pages_leases, pages_masterdata, pages_payments, pages_pictures, pages_properties, pages_settings,
               pages_settlements, pages_tenancies, pages_transactions, pages_year)

DEFAULT_PORT = 8090


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'uImmo'
    sys_version = ''
    timeout = 120
    quiet = False

    def log_message(self, fmt, *args):
        if not self.quiet:
            sys.stderr.write('%s %s\n' % (self.log_date_time_string(), fmt % args))

    def log_request(self, code='-', size='-'):
        # a request that could not even be parsed (address too long) has no path yet
        if getattr(self, 'path', None) == http.HEALTH_PATH:
            return                       # asked every 30 seconds by the container; not worth a line each time
        super().log_request(code, size)

    def do_GET(self):
        self._serve('GET')

    def do_HEAD(self):
        self._serve('HEAD')

    def do_POST(self):
        self._serve('POST')

    def _serve(self, method: str) -> None:
        body = b''
        if method == 'POST':
            found = http.find_route(method, self.path)
            limit = found.max_body if found else http.MAX_FORM_BYTES
            length = self.headers.get('Content-Length') or ''
            if not length.isascii() or not length.isdigit():
                self.close_connection = True
                return self._send(http.plain('Die Anfrage nennt keine Länge.', 411))
            if int(length) > limit:
                # the body is not read: answer and close, the rest of the upload is dropped
                self.close_connection = True
                megabytes = limit // (1024 * 1024)
                wants_json = 'application/json' in (self.headers.get('Accept') or '')
                text = f'Die Datei ist zu groß (höchstens {megabytes} MB je Anfrage).'
                return self._send(http.json({'error': text}, 413) if wants_json else http.plain(text, 413))
            body = self.rfile.read(int(length))
        self._send(http.process(method, self.path, self.headers, body), head_only=method == 'HEAD')

    def _send(self, response, head_only: bool = False) -> None:
        self.send_response(response.status)
        for name, value in response.headers:
            self.send_header(name, value)
        self.send_header('Content-Length', str(len(response.body)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('X-Frame-Options', 'SAMEORIGIN')
        self.end_headers()
        if not head_only:
            self.wfile.write(response.body)


def make_server(host: str = '127.0.0.1', port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    system.init()
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='uImmo', description='Selbst gehostete Immobilienverwaltung')
    parser.add_argument('--host', default='127.0.0.1',
                        help='Adresse, auf der der Server lauscht (0.0.0.0 für das ganze LAN)')
    parser.add_argument('--port', type=int, default=DEFAULT_PORT)
    parser.add_argument('--data', help='Datenverzeichnis (Standard: ./data oder die Umgebungsvariable UIMMO_DATA)')
    parser.add_argument('--demo', action='store_true',
                        help='Demodaten anlegen (Benutzer "demo"), falls es sie noch nicht gibt')
    args = parser.parse_args(argv)
    if args.data:
        config.set_data_root(args.data)
    server = make_server(args.host, args.port)
    if args.demo:
        from ..demo import ensure_demo
        note = ensure_demo()
        if note:
            print(note)
    shown = 'localhost' if args.host in ('127.0.0.1', '0.0.0.0', '::') else args.host
    print(f'uImmo {APP_VERSION} läuft: http://{shown}:{args.port}/   (Daten: {config.data_root()})')
    if system.user_count() == 0:
        print('Noch kein Benutzer vorhanden: Die erste Seite richtet den Administrator ein.')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nBeendet.')
    finally:
        server.server_close()
    return 0
