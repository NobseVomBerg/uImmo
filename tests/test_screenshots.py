# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The pictures of the README (docs/bilder/*.png) and the tool that takes them, tools/make_screenshots.py.

The tool needs a browser and is run by hand. Here is made sure that the README, the files and the tool speak of the same pictures, and
that the pages it photographs still show what the README says about them."""
import importlib.util
import re
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

import pytest
from PIL import Image

from uimmo import demo
from uimmo.demo.browser import Browser
from uimmo.web import app  # noqa: F401  (registers the routes)

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / 'README.md').read_text(encoding='utf-8')


@pytest.fixture(scope='module')
def tool():
    spec = importlib.util.spec_from_file_location('make_screenshots', ROOT / 'tools' / 'make_screenshots.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ── the files ────────────────────────────────────────────────────────────────

def test_readme_folder_and_tool_have_the_same_pictures(tool):
    named = set(re.findall(r'docs/bilder/([^"]+)"', README))
    assert named == set(tool.names()) == {file.name for file in tool.FOLDER.iterdir()}


def test_every_picture_is_sharp_and_small(tool):
    """As wide as the tool takes them, and all of them together no burden for whoever clones the repository."""
    sizes = {}
    for name in tool.names():
        with Image.open(tool.FOLDER / name) as image:
            assert image.format == 'PNG' and image.mode == 'P' and image.width == tool.WIDTH + 4, name
            sizes[name] = image.size
    assert all(sizes[f'{page}-hell.png'] == sizes[f'{page}-dunkel.png'] for page in tool.PAGES)
    assert sum((tool.FOLDER / name).stat().st_size for name in tool.names()) < 1_500_000


def test_each_reader_gets_the_picture_of_their_scheme_and_everyone_a_description(tool):
    pictures = re.findall(r'<picture>\s*<source media="\(prefers-color-scheme: dark\)" srcset="docs/bilder/([a-z]+)-dunkel\.png">\s*'
                          r'<img src="docs/bilder/([a-z]+)-hell\.png" alt="([^"]{40,})">\s*</picture>', README)
    assert [dark for dark, _, _ in pictures] == [light for _, light, _ in pictures] == ['buchungen', 'mietvertrag', 'zahlungen', 'abrechnung']
    assert re.search(r'<img src="docs/bilder/anschreiben\.png" alt="[^"]{40,}">', README)
    assert README.count('<img ') == len(pictures) + 1


# ── the pages ────────────────────────────────────────────────────────────────

@pytest.fixture
def visitor(data_root):
    demo.ensure_demo(forms=False)
    browser = Browser()
    browser.sign_in(demo.DEMO_USER, demo.DEMO_PASSWORD)
    return browser


def test_the_pages_show_what_the_readme_says(tool, visitor):
    pages = {name: visitor.get(address).plain() for name, address in tool.demo_pages().items()}
    assert 'Beleg: Wasserabrechnung Stadtwerke Musterstadt' in pages['buchungen'] and 'Sichere Vorschläge buchen' in pages['buchungen']
    assert '11 offene Zahlungen' in pages['zahlungen'] and 'Mieterkonto mit dieser Liste' in pages['zahlungen']
    assert 'Ergebnis je Nutzer' in pages['abrechnung'] and 'Leerstand (Eigentümer)' in pages['abrechnung']
    letter = tool.letter(visitor)
    assert letter.size == (tool.WIDTH, tool.WIDTH * 2 // 3) and letter.convert('L').getextrema()[0] < 60, 'paper with something on it'
    contract = visitor.get(tool.contract_page(visitor)).plain()
    assert 'Vorbelegt aus „Mietvertrag Albrecht“' in contract and '„2. Das Mietverhältnis beginnt am 1. September 2018' in contract


@pytest.mark.parametrize('dark, on, off', [(True, '@media all', '@media not all'), (False, '@media not all', '@media all')])
def test_the_door_shows_a_page_in_either_scheme_and_the_paper_in_its_frame(tool, visitor, monkeypatch, dark, on, off):
    """A browser without a window can neither sign in nor show a PDF."""
    monkeypatch.setattr(tool.Door, 'visitor', visitor)
    monkeypatch.setattr(tool.Door, 'dark', dark)
    server = ThreadingHTTPServer(('127.0.0.1', 0), tool.Door)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def get(path: str) -> bytes:
        with urlopen(f'http://127.0.0.1:{server.server_port}{path}', timeout=20) as answer:
            return answer.read()
    try:
        style = get('/static/immo.css').decode('utf-8')
        assert f'{on} {{' in style and f'{off} {{' not in style and 'prefers-color-scheme' not in style
        page = get('/documents?id=1&year=all').decode('utf-8')
        assert '<iframe' not in page and '<img src="/first-page/1" class="preview paper"' in page
        assert get('/first-page/1').startswith(b'\x89PNG')
    finally:
        server.shutdown()
        server.server_close()


def test_loading_the_tool_starts_nothing(tool, data_root):
    """No demo data and no browser: that happens only when it is run."""
    assert not (data_root / 'clients').exists()
