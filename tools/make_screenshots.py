# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Takes the pictures of the README: docs/bilder/*.png, pages of the app in the light and in the dark colour scheme.

They show nothing but made-up data. The demo is built in a temporary folder; nothing is read from or written to the real data
directory. A browser without a window cannot sign in, so a small server stands in front of the app and does it for it.

Run it by hand after the look of the app has changed, and look at every picture before it goes into the repository:

    python tools/make_screenshots.py                    # all of them, less than a minute
    python tools/make_screenshots.py buchungen          # only this one

Needs, besides the packages of the app, a Chromium browser (Edge, Chrome or Chromium; another one through the environment
variable UIMMO_BROWSER).
"""
import io
import re
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / 'docs' / 'bilder'
sys.path[:0] = [str(ROOT), str(ROOT / 'tools')]

from make_social_preview import photograph  # noqa: E402

WIDTH = 1800                             # pixels: sharp on a fine display as well, where GitHub shows them smaller than they are
#: the pages by the name of their picture, with the size of the window: as small as it can be without cutting off what matters
PAGES = {'buchungen': (1290, 860), 'mietvertrag': (1200, 800), 'zahlungen': (1200, 800), 'abrechnung': (1500, 1000)}
LETTER = 'anschreiben'                   # paper looks the same in both schemes
SCHEMES = {'hell': False, 'dunkel': True}
EDGE = {'hell': (200, 200, 200), 'dunkel': (64, 64, 64)}
#: a page of a PDF as the frame in the app shows it: as wide as the frame, and what is below has to be scrolled to
PAPER = 'img.preview.paper { height: 60vh; object-fit: cover; object-position: top; }'


def names() -> list:
    """The files this tool writes."""
    return [f'{page}-{scheme}.png' for page in PAGES for scheme in SCHEMES] + [f'{LETTER}.png']


def ask(visitor, path: str) -> tuple:
    """``(content type, bytes)`` of what the app answers to somebody who has signed in."""
    from uimmo.web import http
    answer = http.process('GET', path, {'Host': 'localhost', 'Cookie': f'uimmo_session={visitor.cookie}'})
    if answer.status != 200:
        raise SystemExit(f'{path} antwortet mit {answer.status}.')
    return answer.header('Content-Type'), answer.body


class Door(BaseHTTPRequestHandler):
    """The app as the visitor sees who has signed in: ``visitor``, a browser of the demo. ``dark``: the colour scheme."""
    visitor, dark = None, False

    def do_GET(self) -> None:
        paper = re.match(r'/first-page/(\d+)', self.path)
        kind, body = ask(self.visitor, f'/file/document?id={paper[1]}' if paper else self.path)
        if paper:
            out = io.BytesIO()
            first_page(body, 130).save(out, 'PNG')
            kind, body = 'image/png', out.getvalue()
        elif self.path.startswith('/static/immo.css'):
            style = body.decode('utf-8').replace('@media (prefers-color-scheme: dark)', '@media all' if self.dark else '@media not all')
            body = f"{style.replace('color-scheme: light dark', 'color-scheme: ' + ('dark' if self.dark else 'light'))}\n{PAPER}".encode('utf-8')
        elif kind.startswith('text/html'):
            # without a window the browser leaves the frame with a PDF empty: its first page takes the place
            body = re.sub(r'<iframe src="/file/document\?id=(\d+)[^>]*></iframe>', r'<img src="/first-page/\1" class="preview paper" alt="">',
                          body.decode('utf-8')).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        """Says nothing: what matters stands in the pictures."""


def first_page(pdf: bytes, resolution: int) -> Image.Image:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(pdf)) as opened:
        return opened.pages[0].to_image(resolution=resolution, antialias=True).original.convert('RGB')


# ── the pages ────────────────────────────────────────────────────────────────

def demo_pages() -> dict:
    """The addresses in the stock of the demo: a bill for water the app has found the paper for, the open rents of one tenant, and
    a statement that is not finished yet."""
    from uimmo import demo, system
    from uimmo.db import open_client
    client = next(one['ID'] for one in system.list_clients() if one['Name'] == demo.DEMO_CLIENT)
    with open_client(client, demo.DEMO_USER) as db:
        water = db.val("SELECT ID FROM BankTransactions WHERE Purpose LIKE 'Jahresabrechnung Wasser%'")
        lease = db.val("SELECT l.LeaseID FROM LeaseTenants l JOIN Contacts c ON c.ID = l.ContactID WHERE c.LastName = 'Hoffmann'")
    # the first two months: a list that need not be scrolled to the row that is chosen
    return {'buchungen': f'/transactions?from=2026-01-01&to=2026-02-28&status=open&id={water}',
            'zahlungen': f'/leases/payments?id={lease}', 'abrechnung': '/settlements?id=1&year=all'}


def contract_page(visitor) -> str:
    """Enter a house by its forms as far as a lease needs it, and drop the signed contract. The app goes on to the form of the lease,
    filled with what it has read: that is the page."""
    from uimmo import demo, system
    from uimmo.demo import walk, walk_papers
    user = next(one['ID'] for one in system.list_users() if one['UserName'] == demo.DEMO_USER)
    system.set_grant(user, system.create_client(demo.FORMS_CLIENT, 'Erfundene Daten.'), 'write')
    owners = walk.Walk(visitor)
    owners.choose_stock(demo.FORMS_CLIENT)
    owners.settings_and_account()
    owners.contacts()
    owners.house()
    return owners.upload_contract('og1', *walk_papers.contract('og1')).url


def letter(visitor) -> Image.Image:
    """From the title to the result of the letter to one tenant."""
    link = re.search(r'href="(/settlements/pdf[^"]*)"', visitor.get('/settlements?id=1').text)[1].replace('&amp;', '&')
    paper = first_page(ask(visitor, link)[1], 230)
    left, top, width = int(paper.width * 0.07), int(paper.height * 0.29), int(paper.width * 0.88)
    return paper.crop((left, top, left + width, top + width * 2 // 3)).resize((WIDTH, WIDTH * 2 // 3), Image.LANCZOS)


# ── taking them ──────────────────────────────────────────────────────────────

def save(picture: Image.Image, name: str, edge: tuple, colours: int = 256) -> None:
    """Write a picture with a thin edge, or it would run into a page of the same colour. 256 colours are enough for a page of an
    app, and a third of the size."""
    target = FOLDER / name
    ImageOps.expand(picture, 2, edge).quantize(colors=colours, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(target, optimize=True)
    print(f'{target.relative_to(ROOT).as_posix()}: {picture.width} x {picture.height}, {target.stat().st_size // 1024} kB')


def take(work: Path, wanted: list) -> None:
    from uimmo import config
    config.set_data_root(str(work / 'data'))
    from uimmo import demo
    from uimmo.demo.browser import Browser
    from uimmo.web import app                                       # noqa: F401  (registers the routes)
    demo.ensure_demo(forms=False)
    visitor = Door.visitor = Browser()
    visitor.sign_in(demo.DEMO_USER, demo.DEMO_PASSWORD)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Door)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def both(name: str, path: str) -> None:
        for scheme, Door.dark in SCHEMES.items():
            # the time is that of the page, not of the clock: enough for its script and its pictures
            picture = photograph(f'http://127.0.0.1:{server.server_port}{path}', work, PAGES[name], WIDTH / PAGES[name][0],
                                 '--virtual-time-budget=5000')
            save(picture, f'{name}-{scheme}.png', EDGE[scheme])

    for name, path in demo_pages().items():
        if name in wanted:
            both(name, path)
    if LETTER in wanted:
        save(letter(visitor), f'{LETTER}.png', EDGE['hell'], 32)
    if 'mietvertrag' in wanted:                                     # the last one: from here on the visitor is in another stock
        both('mietvertrag', contract_page(visitor))
    server.shutdown()


if __name__ == '__main__':
    chosen = sys.argv[1:] or [*PAGES, LETTER]
    unknown = set(chosen) - {*PAGES, LETTER}
    if unknown:
        raise SystemExit(f"Unbekannt: {', '.join(sorted(unknown))}. Es gibt {', '.join([*PAGES, LETTER])}.")
    FOLDER.mkdir(exist_ok=True)
    # the browser may still hold files of its profile when the folder is removed
    with tempfile.TemporaryDirectory(prefix='uimmo-screenshots-', ignore_cleanup_errors=True) as folder:
        take(Path(folder), chosen)
