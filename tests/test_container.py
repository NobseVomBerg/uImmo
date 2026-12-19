# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The container: the health check of the app, and that Dockerfile, start script, compose file and
workflow agree with each other and with the app. The image itself is built and started by the
workflow (step "Probestart"), not here."""
import re
import threading
from http.client import HTTPConnection
from pathlib import Path

import pytest

from uimmo import system
from uimmo.web import app, http

ROOT = Path(__file__).resolve().parent.parent
PORT = str(app.DEFAULT_PORT)


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding='utf-8')


# ── health check ─────────────────────────────────────────────────────────────

def test_the_health_check_answers_before_any_user_exists():
    """/healthz says ok on a fresh installation instead of redirecting to the setup page."""
    system.init()
    assert system.user_count() == 0
    response = http.process('GET', http.HEALTH_PATH, {})
    assert (response.status, response.body) == (200, b'ok')
    assert http.process('HEAD', http.HEALTH_PATH, {}).status == 200


@pytest.mark.parametrize('method', ['POST', 'PUT', 'DELETE'])
def test_the_health_check_is_read_only(method):
    """Only GET and HEAD are answered; the path takes no action."""
    system.init()
    assert http.process(method, http.HEALTH_PATH, {}).status in (404, 405)


def test_the_health_check_creates_no_session_and_no_database(data_root):
    """Asking for the health of the app opens no client database and sets no cookie."""
    system.init()
    response = http.process('GET', http.HEALTH_PATH, {})
    assert response.header('Set-Cookie') is None
    assert not (data_root / 'clients').exists()


def test_the_health_check_is_kept_out_of_the_log(capsys):
    """A request for /healthz writes no log line (it comes every 30 seconds); other requests still do."""
    server = app.make_server('127.0.0.1', 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for path in (http.HEALTH_PATH, '/setup'):
            connection = HTTPConnection('127.0.0.1', server.server_address[1], timeout=10)
            connection.request('GET', path)
            assert connection.getresponse().status == 200
            connection.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)
    logged = capsys.readouterr().err
    assert '/setup' in logged
    assert http.HEALTH_PATH not in logged


# ── the files agree ──────────────────────────────────────────────────────────

def test_the_port_is_the_same_everywhere():
    """Dockerfile, start script, compose file and workflow use the app's default port."""
    dockerfile = read('Dockerfile')
    assert re.findall(r'(?m)^EXPOSE\s+(\d+)', dockerfile) == [PORT]
    assert f'http://127.0.0.1:{PORT}{http.HEALTH_PATH}' in dockerfile
    assert f'--port {PORT}' in read('docker-entrypoint.sh')
    assert f'"{PORT}:{PORT}"' in read('compose.yaml')
    assert f'http://127.0.0.1:{PORT}{http.HEALTH_PATH}' in read('.github/workflows/release.yml')


def test_the_data_directory_is_the_same_everywhere():
    """The image keeps its data in /data: environment, volume, start script and compose file say so."""
    dockerfile = read('Dockerfile')
    assert 'UIMMO_DATA=/data' in dockerfile
    assert re.findall(r'(?m)^VOLUME\s+(\S+)', dockerfile) == ['/data']
    assert 'chown -R uimmo:uimmo /data' in read('docker-entrypoint.sh')
    assert './data:/data' in read('compose.yaml')


def test_the_image_does_not_run_the_app_as_root():
    """The start script drops to the app user, whose ID the Dockerfile and the workflow name alike."""
    assert 'useradd --create-home --uid 1000 uimmo' in read('Dockerfile')
    script = read('docker-entrypoint.sh')
    assert 'exec su -s /bin/sh uimmo -c' in script
    assert '!= "1000"' in script
    assert 'stat -c %u /data/system.db)" = "1000"' in read('.github/workflows/release.yml')


def test_the_start_script_keeps_unix_line_ends():
    """A shell script with Windows line ends does not start in the container."""
    assert b'\r' not in (ROOT / 'docker-entrypoint.sh').read_bytes()
    assert '*.sh text eol=lf' in read('.gitattributes')
    assert read('docker-entrypoint.sh').startswith('#!/bin/sh\n')


def test_the_start_script_takes_nothing_from_the_environment_into_the_command():
    """Only the fixed words --host, --port and --demo reach the command line; UIMMO_DEMO is compared, never inserted."""
    script = read('docker-entrypoint.sh')
    assignments = re.findall(r'(?m)^\s*ARGS="([^"]*)"', script)
    assert assignments == [f'--host 0.0.0.0 --port {PORT}', '$ARGS --demo']
    assert script.count('UIMMO_DEMO') == 2          # once in the comment, once in the comparison


def test_what_the_image_copies_exists_and_the_license_goes_along():
    """Every file the Dockerfile copies is in the repository, the license among them."""
    copied = [name for line in re.findall(r'(?m)^COPY\s+(.+)$', read('Dockerfile')) for name in line.split()[:-1]]
    assert 'LICENSE' in copied and 'docker-entrypoint.sh' in copied
    for name in copied:
        assert (ROOT / name).exists(), name


def test_the_workflow_publishes_under_the_documented_name():
    """The image name is lower case and the same in workflow, Dockerfile, compose file and documentation."""
    name = 'ghcr.io/nobsevomberg/uimmo'
    assert f'images: {name}\n' in read('.github/workflows/release.yml')
    for file in ('Dockerfile', 'compose.yaml', 'README.md', 'docs/betrieb.md'):
        assert name in read(file), file


def test_only_the_image_and_release_jobs_may_write_and_never_for_a_pull_request():
    """Write rights exist once for packages and once for contents; both jobs are closed to pull requests."""
    workflow = read('.github/workflows/release.yml')
    assert re.findall(r'(?m)^permissions:.*$', workflow) == ['permissions: {}']
    assert re.findall(r'(?m)^\s+(\w[\w-]*): write$', workflow) == ['packages', 'contents']
    assert "if: github.event_name != 'pull_request'" in workflow
    assert "if: needs.image.outputs.new == 'true'" in workflow
    assert 'pull_request_target' not in workflow
