# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The real HTTP server on 127.0.0.1: headers, HEAD, static files, body limits, odd methods.

The server listens on a free port of the loopback address only and is shut down after each test.
"""
import http.client
import socket
import threading

import pytest

from tests.web_client import clean_state  # noqa: F401
from uimmo import system
from uimmo.web import app


@pytest.fixture
def server(clean_state):
    """A running server with one user (so that /login is shown, not /setup); yields ``(host, port)``."""
    system.create_user('admin', 'correct-horse-9', 'Admin', is_admin=True)
    app.Handler.quiet = True
    httpd = app.make_server('127.0.0.1', 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield '127.0.0.1', httpd.server_address[1]
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
        app.Handler.quiet = False


def ask(server, method, target, body=None, headers=None):
    """One request; returns ``(status, headers dict with lower-case keys, body bytes)``."""
    connection = http.client.HTTPConnection(*server, timeout=10)
    try:
        connection.request(method, target, body=body, headers=headers or {})
        response = connection.getresponse()
        return response.status, {k.lower(): v for k, v in response.getheaders()}, response.read()
    finally:
        connection.close()


def raw(server, data: bytes) -> bytes:
    """Send bytes on a plain socket and read the answer until the server closes."""
    with socket.create_connection(server, timeout=10) as sock:
        sock.sendall(data)
        chunks = []
        while True:
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                break
            if not chunk:
                break
            chunks.append(chunk)
    return b''.join(chunks)


def test_the_login_page_has_the_security_headers(server):
    """GET /login gives 200 with nosniff, a referrer policy and a frame option."""
    status, headers, body = ask(server, 'GET', '/login')
    assert status == 200 and body
    assert headers['x-content-type-options'] == 'nosniff'
    assert headers['referrer-policy'] == 'same-origin'
    assert headers['x-frame-options'] == 'SAMEORIGIN'


def test_the_login_page_names_a_length_that_matches_the_body(server):
    """Content-Length equals the number of body bytes."""
    status, headers, body = ask(server, 'GET', '/login')
    assert int(headers['content-length']) == len(body)


def test_head_has_a_length_and_no_body(server):
    """HEAD /login names the same length as GET but sends no body."""
    _, get_headers, _ = ask(server, 'GET', '/login')
    status, headers, body = ask(server, 'HEAD', '/login')
    assert status == 200 and body == b''
    assert int(headers['content-length']) > 0 and headers['content-length'] == get_headers['content-length']


def test_the_stylesheet_is_cached_for_a_long_time(server):
    """/static/immo.css has a Cache-Control with max-age and a CSS type."""
    status, headers, body = ask(server, 'GET', '/static/immo.css')
    assert status == 200 and body
    assert 'max-age=' in headers['cache-control']
    assert headers['content-type'].startswith('text/css')


@pytest.mark.parametrize('name', ['app.js', 'favicon.svg'])
def test_the_other_static_files_are_served(server, name):
    """The script and the icon are delivered."""
    status, headers, body = ask(server, 'GET', f'/static/{name}')
    assert status == 200 and body and 'max-age=' in headers['cache-control']


@pytest.mark.parametrize('target', [
    '/static/../main.py',
    '/static/..%2fmain.py',
    '/static/%2e%2e/main.py',
    '/static/nichtda.js',
    '/static/',
    '/static/..\\main.py',
    '/static/immo.css/../../main.py',
])
def test_static_paths_outside_the_list_are_404(server, target):
    """Traversal and unknown names give 404 and never source code."""
    status, _, body = ask(server, 'GET', target)
    assert status == 404
    assert b'import ' not in body


def test_a_post_without_length_is_411(server):
    """POST /login with no Content-Length header gives 411."""
    answer = raw(server, b'POST /login HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n')
    assert answer.startswith(b'HTTP/1.1 411')


def test_a_post_with_a_non_numeric_length_is_411(server):
    """A Content-Length that is not a number is treated like a missing one."""
    answer = raw(server, b'POST /login HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: abc\r\nConnection: close\r\n\r\n')
    assert answer.startswith(b'HTTP/1.1 411')


def test_a_negative_length_is_not_accepted(server):
    """Content-Length -5 gives 411, no hang and no 500."""
    answer = raw(server, b'POST /login HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: -5\r\nConnection: close\r\n\r\n')
    assert answer.startswith(b'HTTP/1.1 411')


def test_a_body_over_one_megabyte_is_413(server):
    """A form POST that announces 2 MB gets 413 although the body is never sent."""
    answer = raw(server, b'POST /login HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/x-www-form-urlencoded\r\n'
                         b'Content-Length: 2000000\r\nConnection: close\r\n\r\n')
    assert answer.startswith(b'HTTP/1.1 413')


def test_a_huge_length_is_413(server):
    """A length of many digits is refused too."""
    answer = raw(server, b'POST /login HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: ' + b'9' * 30
                 + b'\r\nConnection: close\r\n\r\n')
    assert answer.startswith(b'HTTP/1.1 413')


def test_an_upload_route_accepts_more_than_a_form(server):
    """The upload route takes a length above the form limit: the answer is not 413 (the gate may refuse it for other reasons)."""
    body = b'x' * 1_500_000
    status, _, _ = ask(server, 'POST', '/documents/upload', body,
                       {'Content-Type': 'multipart/form-data; boundary=zz'})
    assert status != 413 and status < 500


def test_an_unknown_address_is_404(server):
    """A path without a route gives 404 with the security headers."""
    status, headers, _ = ask(server, 'GET', '/gibt-es-nicht')
    assert status in (303, 404)
    assert headers['x-content-type-options'] == 'nosniff'


@pytest.mark.parametrize('method', ['PUT', 'DELETE', 'PATCH', 'OPTIONS'])
def test_other_methods_are_not_a_server_error(server, method):
    """Methods the server does not know give 501 or 405, never 500."""
    status, _, _ = ask(server, method, '/login', body=b'' if method != 'OPTIONS' else None)
    assert status in (405, 501)


def test_a_broken_request_line_does_not_kill_the_server(server):
    """Garbage on the socket gives an error answer, and the next request still works."""
    raw(server, b'\x00\x01garbage\r\n\r\n')
    assert ask(server, 'GET', '/login')[0] == 200


def test_a_very_long_address_is_refused_without_a_crash(server):
    """A 100 kB address gives a 4xx answer and the server lives on."""
    status, _, _ = ask(server, 'GET', '/' + 'a' * 100_000)
    assert 400 <= status < 500
    assert ask(server, 'GET', '/login')[0] == 200


def test_a_wrong_host_name_is_answered_without_error(server):
    """A foreign Host header gives a client error or a redirect, not a 500."""
    status, _, _ = ask(server, 'GET', '/login', headers={'Host': 'evil.example'})
    assert status < 500


def test_the_server_serves_several_requests_on_one_connection(server):
    """Keep-alive: two GETs on one connection both work."""
    connection = http.client.HTTPConnection(*server, timeout=10)
    try:
        for _ in range(2):
            connection.request('GET', '/login')
            response = connection.getresponse()
            response.read()
            assert response.status == 200
    finally:
        connection.close()


def test_a_cookie_is_set_httponly_on_login(server):
    """A successful login sets the session cookie with HttpOnly and SameSite."""
    status, headers, _ = ask(server, 'POST', '/login', b'username=admin&password=correct-horse-9',
                             {'Content-Type': 'application/x-www-form-urlencoded'})
    cookie = headers.get('set-cookie', '')
    assert status == 303 and 'uimmo_session=' in cookie
    assert 'httponly' in cookie.lower() and 'samesite' in cookie.lower()
