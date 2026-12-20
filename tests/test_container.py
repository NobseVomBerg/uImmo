# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The container: the health check of the app, and that Dockerfile, start script, compose file,
Unraid template, operating guide and workflow agree with each other and with the app. The image
itself is built and started by the workflow (step "Probestart"), not here."""
import importlib.util
import re
import threading
import xml.etree.ElementTree as ElementTree
from http.client import HTTPConnection
from pathlib import Path

import pytest
from PIL import Image, ImageChops

from uimmo import childproc, system
from uimmo.receipts import isolated, model, text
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
    """The image names are lower case and the same in workflow, Dockerfile, compose file and documentation:
    ghcr.io by its fixed name, Docker Hub by the user name the Unraid template pulls from."""
    name = 'ghcr.io/nobsevomberg/uimmo'
    assert f'            name={name}\n' in read('.github/workflows/release.yml')
    for file in ('Dockerfile', 'compose.yaml', 'DEPLOYMENT.md'):
        assert name in read(file), file
    assert 'echo "image=docker.io/$HUB_USER/uimmo" >> "$GITHUB_OUTPUT"' in read('.github/workflows/release.yml')
    for file in ('Dockerfile', 'compose.yaml', 'README.md', 'DEPLOYMENT.md', 'unraid-template.xml'):
        assert re.search(r'(?<![\w./-])nobsevomberg/uimmo(?![\w-])', read(file)), file


def test_a_start_by_hand_rebuilds_the_release_images_on_main_only():
    """workflow_dispatch gives the release tags again for the current version, never from another branch,
    and makes no second release for a tag that exists."""
    workflow = read('.github/workflows/release.yml')
    assert re.search(r'(?m)^  workflow_dispatch:$', workflow)
    step = workflow[workflow.index('- name: Version und Release-Bedarf ermitteln'):workflow.index('- name: Docker Hub eingerichtet?')]
    guard = step.index('[ "$EVENT" = "workflow_dispatch" ] && [ "$GITHUB_REF" != "refs/heads/main" ]')
    assert guard < step.index('gh api "repos/$GITHUB_REPOSITORY/git/ref/tags/$TAG"')
    assert 'NEW=false\n            if [ "$EVENT" = "workflow_dispatch" ]; then RELEASE=true; else RELEASE=false; fi' in step


def test_the_image_is_published_only_if_tesseract_reads_in_it():
    """The probe start runs the reader probe inside the image, as the app user and before the login to a registry."""
    workflow = read('.github/workflows/release.yml')
    probe = 'docker exec -i -u uimmo probe python - < tools/probe_reader.py'
    assert workflow.index(probe) < workflow.index('- name: Bei GHCR anmelden')
    assert (ROOT / 'tools' / 'probe_reader.py').exists()
    for part in ('isolated.extract', "'image/png'", "'application/pdf'", 'text.NOTE_OCR'):
        assert part in read('tools/probe_reader.py'), part


def test_docker_hub_is_published_to_only_when_it_is_set_up():
    """Without user name and token the workflow publishes to ghcr.io alone; the login and the second
    image name depend on the step that checked both."""
    workflow = read('.github/workflows/release.yml')
    assert 'echo "enabled=false" >> "$GITHUB_OUTPUT"' in workflow
    login = workflow[workflow.index('- name: Bei Docker Hub anmelden'):workflow.index('- name: Tags und Labels ableiten')]
    assert "if: steps.hub.outputs.enabled == 'true'" in login
    assert '            name=${{ steps.hub.outputs.image }},enable=${{ steps.hub.outputs.enabled }}\n' in workflow
    # the placeholder of the switched-off case is a name the metadata step accepts and nobody publishes to
    assert 'echo "image=docker.io/nicht-eingerichtet/uimmo" >> "$GITHUB_OUTPUT"' in workflow


def test_the_docker_hub_token_reaches_nothing_but_the_login():
    """The secret is named twice: as a yes/no for the check and as the password of the login action.
    Neither it nor the user name is written into a shell line."""
    workflow = read('.github/workflows/release.yml')
    lines = [line.strip() for line in workflow.splitlines() if 'secrets.' in line and not line.lstrip().startswith('#')]
    assert lines == ["HUB_TOKEN_SET: ${{ secrets.DOCKERHUB_TOKEN != '' }}", 'password: ${{ secrets.DOCKERHUB_TOKEN }}']
    names = [line.strip() for line in workflow.splitlines() if 'vars.' in line and not line.lstrip().startswith('#')]
    assert names == ['HUB_USER: ${{ vars.DOCKERHUB_USERNAME }}', 'username: ${{ vars.DOCKERHUB_USERNAME }}']
    for block in re.findall(r'(?ms)^        run: \|\n(.*?)(?=^      - |^  \w|\Z)', workflow):
        assert '${{' not in block, block[:80]


@pytest.mark.parametrize('name, accepted', [
    ('nobsevomberg', True), ('user1234', True), ('abcd', True),
    ('abc', False), ('Nobse', False), ('user/other', False), ('user name', False), ('user;id', False),
    ('user-name', False), ('a' * 31, False), ('', False), ('$(id)', False), ('user\nx', False)])
def test_only_a_docker_hub_user_name_becomes_part_of_an_image_name(name, accepted):
    """The pattern the workflow checks the variable with lets nothing through but lower-case letters and digits."""
    pattern = re.search(r"""printf '%s' "\$HUB_USER" \| grep -Eq '([^']+)'""", read('.github/workflows/release.yml')).group(1)
    assert pattern.startswith('^') and pattern.endswith('$')
    assert bool(re.fullmatch(pattern[1:-1], name)) is accepted


def test_only_the_image_and_release_jobs_may_write_and_never_for_a_pull_request():
    """Write rights exist once for packages and once for contents; both jobs are closed to pull requests."""
    workflow = read('.github/workflows/release.yml')
    assert re.findall(r'(?m)^permissions:.*$', workflow) == ['permissions: {}']
    assert re.findall(r'(?m)^\s+(\w[\w-]*): write$', workflow) == ['packages', 'contents']
    assert "if: github.event_name != 'pull_request'" in workflow
    assert "if: needs.image.outputs.new == 'true'" in workflow
    assert 'pull_request_target' not in workflow


# ── Unraid template ──────────────────────────────────────────────────────────

RAW = 'https://raw.githubusercontent.com/NobseVomBerg/uImmo/main/'


def template():
    return ElementTree.parse(ROOT / 'unraid-template.xml').getroot()


def settings(kind: str) -> list:
    return [config for config in template().findall('Config') if config.get('Type') == kind]


def test_the_unraid_template_starts_the_published_image_on_the_right_port():
    """Repository, port and address of the web page in the template are those of the image. The template
    pulls from Docker Hub, because Unraid shows the pulls from there as the number of downloads."""
    root = template()
    assert root.tag == 'Container'
    assert root.findtext('Repository') == 'nobsevomberg/uimmo:latest'
    assert root.findtext('Registry') == 'https://hub.docker.com/r/nobsevomberg/uimmo'
    assert root.findtext('WebUI') == f'http://[IP]:[PORT:{PORT}]'
    assert [(port.get('Target'), port.get('Default'), port.text) for port in settings('Port')] == [(PORT, PORT, PORT)]


def test_the_unraid_template_keeps_the_data_where_the_image_writes_it():
    """The one path of the template is the data directory of the image, writable and required."""
    paths = settings('Path')
    assert [(path.get('Target'), path.get('Mode'), path.get('Required')) for path in paths] == [('/data', 'rw', 'true')]
    assert paths[0].text == paths[0].get('Default') == '/mnt/user/appdata/uimmo'


def test_the_unraid_template_offers_only_variables_the_start_script_reads():
    """A variable in the template that the container ignores would be a switch without effect."""
    script = read('docker-entrypoint.sh')
    names = [variable.get('Target') for variable in settings('Variable')]
    assert names == ['UIMMO_DEMO']
    for variable in settings('Variable'):
        assert '${' + variable.get('Target') + ':-}' in script
        assert variable.get('Required') == 'false' and not (variable.text or '') and variable.get('Default') == ''


def test_the_icon_the_unraid_template_points_to_is_in_the_repository():
    """The icon address leads to a file of this repository, and that file is a square PNG."""
    address = template().findtext('Icon')
    assert address.startswith(RAW)
    icon = ROOT / address[len(RAW):]
    assert icon.read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
    with Image.open(icon) as image:
        assert image.size == (256, 256) and image.mode == 'RGBA'


def path_points(path: str) -> tuple:
    """The corners of a closed SVG path made of M, h, v, H, V and implicit line-to pairs."""
    points, command, x, y = [], '', 0, 0
    pending = []
    for letter, number in re.findall(r'([MmLlHhVvZz])|(-?\d+(?:\.\d+)?)', path):
        if letter:
            command, pending = letter, []
            continue
        value = float(number)
        if command in 'ML':
            pending.append(value)
            if len(pending) < 2:
                continue
            (x, y), pending = pending, []
        elif command == 'h':
            x += value
        elif command == 'H':
            x = value
        elif command == 'v':
            y += value
        elif command == 'V':
            y = value
        else:
            raise AssertionError(f'path command {command!r} is not handled')
        points.append((x, y))
    return tuple(points)


def test_the_unraid_template_has_what_community_applications_checks():
    """What the scan of Community Applications asks of a template: name, image, overview, support and
    project address, and the raw address it is published under.

    Unraid wants one template repository per account. That one is the repository of uBuchhaltung:
    the published template is templates/uimmo.xml there, and this file is its copy for installing by
    hand. Both carry the same TemplateURL, so they can be kept identical. No ca_profile.xml here: a
    second profile would only suggest a second template repository."""
    root = template()
    for tag in ('Name', 'Repository', 'Overview', 'Category', 'Icon'):
        assert (root.findtext(tag) or '').strip(), tag
    assert root.findtext('TemplateURL') == 'https://raw.githubusercontent.com/NobseVomBerg/uBuchhaltung/main/templates/uimmo.xml'
    assert not (ROOT / 'ca_profile.xml').exists()
    assert root.findtext('Project') == 'https://github.com/NobseVomBerg/uImmo'
    assert root.findtext('Support') == 'https://github.com/NobseVomBerg/uImmo/issues'
    assert 'GNU AFFERO GENERAL PUBLIC LICENSE' in read('LICENSE')


def test_the_icon_is_drawn_from_the_shapes_of_the_favicon():
    """tools/make_icon.py repeats the favicon by hand; grid, colour, corner and house must still be
    the same, and docs/icon.png is what the tool draws."""
    spec = importlib.util.spec_from_file_location('make_icon', ROOT / 'tools' / 'make_icon.py')
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    favicon = ElementTree.parse(ROOT / 'uimmo' / 'web' / 'static' / 'favicon.svg').getroot()
    square, house = list(favicon)
    assert favicon.get('viewBox') == f'0 0 {tool.GRID} {tool.GRID}'
    assert (square.get('rx'), square.get('fill')) == (str(tool.CORNER_RADIUS), tool.BACKGROUND)
    assert path_points(house.get('d')) == tuple((float(x), float(y)) for x, y in tool.HOUSE)
    with Image.open(ROOT / 'docs' / 'icon.png') as stored:
        difference = ImageChops.difference(stored.convert('RGBA'), tool.draw())
    # scaling down may differ by a shade between Pillow versions, a changed shape differs by far more
    assert max(high for _, high in difference.getextrema()) <= 16


# ── operating guide ──────────────────────────────────────────────────────────

def anchors(markdown: str) -> set:
    """The anchors GitHub gives the headings of a Markdown text."""
    found = set()
    for heading in re.findall(r'(?m)^#{1,6}\s+(.+)$', markdown):
        kept = re.sub(r'[^\w\- ]', '', heading.strip().lower())
        found.add(kept.replace(' ', '-'))
    return found


def test_links_into_the_operating_guide_lead_somewhere():
    """Every link to DEPLOYMENT.md, from the README and inside the guide, names a file or heading that exists."""
    guide = read('DEPLOYMENT.md')
    known = anchors(guide)
    inside = re.findall(r'\]\(#([^)]+)\)', guide)
    outside = re.findall(r'\]\(DEPLOYMENT\.md#([^)]+)\)', read('README.md'))
    assert inside and 'DEPLOYMENT.md' in read('README.md')
    for anchor in inside + outside:
        assert anchor in known, anchor
    for target in re.findall(r'\]\((?!#|https?:)([^)#]+)', guide):
        assert (ROOT / target).exists(), target
    assert not (ROOT / 'docs' / 'betrieb.md').exists()          # one guide, not two


def test_the_operating_guide_names_the_limits_the_code_has():
    """Numbers an operator sets a reverse proxy by are taken from the code, not from memory."""
    guide = read('DEPLOYMENT.md')
    megabytes = http.MAX_UPLOAD_BYTES // (1024 * 1024)
    assert f'bis {megabytes} MB je Anfrage' in guide and f'client_max_body_size {megabytes}m;' in guide
    assert f'{app.Handler.timeout} Sekunden lang nichts gelesen' in guide
    assert f'Datei dauert höchstens {isolated.READ_SECONDS} Sekunden' in guide
    assert f'höchstens {isolated.READ_SECONDS} Sekunden; unter Linux' in guide
    assert childproc.MEMORY_LIMIT == 1024 ** 3 and 'Speichergrenze von 1 GiB' in guide
    assert f'bis zu\n  {model.TIMEOUT} Sekunden' in guide and f'proxy_read_timeout {model.TIMEOUT}s;' in guide
    assert f'für {system.THROTTLE_SECONDS} Sekunden gesperrt' in guide
    assert f'mindestens {system.MIN_PASSWORD_LENGTH} Zeichen' in guide
    assert f'ersten {text.MAX_PAGES} Seiten' in guide
    assert (system.THROTTLE_AFTER, system.SESSION_HOURS) == (5, 12)      # "fünf Fehlversuche", "zwölf Stunden"
    assert 'fünf Fehlversuchen' in guide and 'zwölf Stunden' in guide
    assert system.THROTTLE_FORGET == 15 * 60 and 'Eine Viertelstunde ohne\n  Versuch' in guide


def test_the_operating_guide_describes_the_container_as_it_is_built():
    """Port, data directory, health address and demo switch of the guide are those of the image."""
    guide = read('DEPLOYMENT.md')
    for needed in (f'-p {PORT}:{PORT}', '/data', http.HEALTH_PATH, 'UIMMO_DEMO=1', 'UIMMO_DATA',
                   'unraid-template.xml', '/mnt/user/appdata/uimmo', f'proxy_pass http://127.0.0.1:{PORT};'):
        assert needed in guide, needed
