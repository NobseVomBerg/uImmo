# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Draws docs/social-preview.png, the picture GitHub shows when the repository is linked somewhere.

The picture is made from the app itself: the demo data are built in a temporary folder, the page
"Buchungen" is rendered in the dark colour scheme and photographed by a browser without a window,
and the first page of a settlement letter is laid on top. Nothing is read from or written to the
real data directory.

Run it by hand after the look of the app has changed, then upload the file on GitHub under
Settings -> General -> Social preview (GitHub offers no interface for that):

    python tools/make_social_preview.py

Needs, besides the packages of the app: a Chromium browser (Edge, Chrome or Chromium; another one
through the environment variable UIMMO_BROWSER) and a sans-serif font (Segoe UI or DejaVu Sans).
"""
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / 'docs' / 'social-preview.png'
sys.path.insert(0, str(ROOT))

WIDTH, HEIGHT = 1280, 640                # the size GitHub recommends
S = 2                                    # drawn twice as large and scaled down for smooth edges
MAX_BYTES = 1_000_000                    # GitHub takes files below 1 MB

NAVY_TOP, NAVY_BOTTOM = (11, 22, 43), (30, 49, 96)
WHITE, ACCENT, SOFT, MUTED = (255, 255, 255), (125, 192, 255), (223, 231, 245), (159, 176, 204)
PILL_FILL, PILL_EDGE = (36, 56, 100), (70, 98, 150)

TAGLINE = ('Selbst gehostete', 'Immobilienverwaltung', 'für Vermieter in Deutschland')
PILLS = ('Objekte · Mietverträge', 'Mieterkonto', 'Kontoauszüge (CAMT, CSV)', 'Buchungsvorschläge',
         'Belegerkennung', 'Nebenkostenabrechnung', 'Docker · Unraid')
FOOTER = 'Open Source · AGPL-3.0 · github.com/NobseVomBerg/uImmo'
BADGE = ('Nebenkostenabrechnung', 'PDF je Mietvertrag')

FONTS = {'bold': ('segoeuib.ttf', 'DejaVuSans-Bold.ttf', 'arialbd.ttf'),
         'semi': ('seguisb.ttf', 'DejaVuSans-Bold.ttf', 'arialbd.ttf'),
         'regular': ('segoeui.ttf', 'DejaVuSans.ttf', 'arial.ttf')}
BROWSERS = (r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
            r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
            r'C:\Program Files\Google\Chrome\Application\chrome.exe',
            'chromium', 'chromium-browser', 'google-chrome', 'microsoft-edge')


def font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    for name in FONTS[weight]:
        try:
            return ImageFont.truetype(name, size * S)
        except OSError:
            continue
    raise SystemExit(f'Keine Schrift gefunden ({", ".join(FONTS[weight])}).')


def browser() -> str:
    for candidate in filter(None, (os.environ.get('UIMMO_BROWSER'),) + BROWSERS):
        found = candidate if Path(candidate).is_file() else shutil.which(candidate)
        if found:
            return found
    raise SystemExit('Kein Chromium-Browser gefunden (Edge, Chrome, Chromium oder UIMMO_BROWSER).')


def photograph(address: str, work: Path, size: tuple, scale: float, *more: str) -> Image.Image:
    """A page as a browser without a window shows it. ``work``: a folder for the file and for what the browser keeps; ``size``: of
    the window; ``scale``: how many pixels of the picture one of the window becomes; ``more``: switches of the browser."""
    shot = work / 'page.png'
    shot.unlink(missing_ok=True)
    subprocess.run([browser(), '--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run',
                    f'--user-data-dir={work / "browser"}', f'--window-size={size[0]},{size[1]}',
                    f'--force-device-scale-factor={scale}', *more, f'--screenshot={shot}', address],
                   check=True, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # the browser's first process may return before the one that writes the file has finished
    deadline = time.monotonic() + 60
    while not (shot.is_file() and shot.stat().st_size) and time.monotonic() < deadline:
        time.sleep(0.5)
    if not shot.is_file():
        raise SystemExit('Der Browser hat kein Bildschirmfoto geschrieben.')
    time.sleep(1)                                                   # let the file be written to its end
    picture = Image.open(shot).convert('RGB')
    picture.load()
    return picture


# ── the two pictures from the app ────────────────────────────────────────────

def capture(work: Path) -> tuple:
    """The page "Buchungen" of the demo as a photo and the first page of a settlement letter."""
    import pdfplumber

    from uimmo import config
    config.set_data_root(str(work / 'data'))
    from uimmo.demo import DEMO_PASSWORD, DEMO_USER, ensure_demo
    from uimmo.web import app, http                                 # noqa: F401  (app registers the routes)
    ensure_demo(forms=False)

    login = http.process('POST', '/login', {'Host': 'localhost', 'Content-Type': 'application/x-www-form-urlencoded'},
                         urlencode({'username': DEMO_USER, 'password': DEMO_PASSWORD}).encode('utf-8'))
    cookie = next(value.split(';')[0] for name, value in login.headers if name.lower() == 'set-cookie')
    headers = {'Host': 'localhost', 'Cookie': cookie}

    def get(path: str):
        response = http.process('GET', path, headers)
        if response.status != 200:
            raise SystemExit(f'{path} antwortet mit {response.status}.')
        return response

    # the page as a file: the stylesheet beside it, with the dark scheme always on, and no script
    style = (ROOT / 'uimmo' / 'web' / 'static' / 'immo.css').read_text(encoding='utf-8')
    (work / 'dark.css').write_text(style.replace('@media (prefers-color-scheme: dark)', '@media all'), encoding='utf-8')
    page = get('/transactions').body.decode('utf-8')
    page = re.sub(r'href="/static/immo\.css[^"]*"', 'href="dark.css"', page)
    page = re.sub(r'<script[^>]*></script>', '', page)
    (work / 'page.html').write_text(page, encoding='utf-8')
    screenshot = photograph((work / 'page.html').as_uri(), work, (1500, 1000), S)

    overview = get('/settlements?id=1').body.decode('utf-8')
    link = re.search(r'href="(/settlements/pdf[^"]*)"', overview).group(1).replace('&amp;', '&')
    with pdfplumber.open(io.BytesIO(get(link).body)) as pdf:
        letter = pdf.pages[0].to_image(resolution=220).original.convert('RGB')
    return screenshot, letter


# ── drawing ──────────────────────────────────────────────────────────────────

def background() -> Image.Image:
    """Navy, lighter towards the lower right."""
    ramp = Image.linear_gradient('L').resize((WIDTH * S, HEIGHT * S)).rotate(-35, resample=Image.BICUBIC, expand=False)
    ramp = ramp.filter(ImageFilter.GaussianBlur(60 * S))
    return Image.composite(Image.new('RGB', ramp.size, NAVY_BOTTOM), Image.new('RGB', ramp.size, NAVY_TOP), ramp)


def rounded(image: Image.Image, radius: int) -> Image.Image:
    mask = Image.new('L', image.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, image.width - 1, image.height - 1), radius=radius, fill=255)
    cut = image.convert('RGBA')
    cut.putalpha(mask)
    return cut


def paste_with_shadow(canvas: Image.Image, piece: Image.Image, position: tuple, blur: int, strength: int) -> None:
    """Paste an RGBA piece and a soft shadow of its shape below it."""
    x, y = position
    pad = blur * 3
    shadow = Image.new('RGBA', (piece.width + 2 * pad, piece.height + 2 * pad), (0, 0, 0, 0))
    shadow.paste((0, 0, 0, strength), (pad, pad), piece.getchannel('A'))
    shadow = shadow.filter(ImageFilter.GaussianBlur(blur))
    canvas.alpha_composite(shadow, (x - pad, y - pad + blur // 2))
    canvas.alpha_composite(piece, (x, y))


def draw_text_column(canvas: Image.Image) -> None:
    pen = ImageDraw.Draw(canvas)
    left = 64 * S
    title = font('bold', 92)
    pen.text((left, 62 * S), 'u', font=title, fill=WHITE)
    pen.text((left + pen.textlength('u', font=title), 62 * S), 'Immo', font=title, fill=ACCENT)

    line = font('regular', 31)
    for number, text in enumerate(TAGLINE):
        pen.text((left, (190 + number * 43) * S), text, font=line, fill=SOFT)

    label = font('semi', 20)
    x, y, limit = left, 338 * S, 560 * S
    height, gap, inner = 40 * S, 10 * S, 18 * S
    for text in PILLS:
        width = int(pen.textlength(text, font=label)) + 2 * inner
        if x + width > left + limit - 64 * S and x > left:
            x, y = left, y + height + gap
        pen.rounded_rectangle((x, y, x + width, y + height), radius=height // 2, fill=PILL_FILL, outline=PILL_EDGE, width=S)
        pen.text((x + inner, y + height // 2), text, font=label, fill=SOFT, anchor='lm')
        x += width + gap

    pen.text((left, 578 * S), FOOTER, font=font('regular', 19), fill=MUTED, anchor='lm')


def compose(screenshot: Image.Image, letter: Image.Image) -> Image.Image:
    canvas = background().convert('RGBA')
    draw_text_column(canvas)

    # the app: upper left part of the page, running out of the picture on the right
    card_x, card_y, card_w, card_h = 618 * S, 68 * S, 700 * S, 470 * S
    scale = 0.92
    part = screenshot.crop((0, 0, int(card_w / scale), int(card_h / scale))).resize((card_w, card_h), Image.LANCZOS)
    card = rounded(part, 14 * S)
    ImageDraw.Draw(card).rounded_rectangle((0, 0, card_w - 1, card_h - 1), radius=14 * S, outline=(60, 80, 125), width=S)
    paste_with_shadow(canvas, card, (card_x, card_y), 18 * S, 150)

    # the letter: from the address to the result, slightly turned
    width, height = letter.size
    sheet = letter.crop((int(width * 0.07), int(height * 0.13), int(width * 0.95), int(height * 0.715)))
    sheet_w = 344 * S
    sheet = sheet.resize((sheet_w, int(sheet.height * sheet_w / sheet.width)), Image.LANCZOS)
    sheet = rounded(sheet, 5 * S).rotate(3, resample=Image.BICUBIC, expand=True)
    sheet_x, sheet_y = 690 * S, 262 * S      # left of the column with the suggestions, which stays in view
    paste_with_shadow(canvas, sheet, (sheet_x, sheet_y), 16 * S, 170)

    # the badge on the upper edge of the letter, still left of the suggestions
    big, small = font('bold', 21), font('regular', 16)
    pen = ImageDraw.Draw(canvas)
    badge_w = int(max(pen.textlength(BADGE[0], font=big), pen.textlength(BADGE[1], font=small))) + 36 * S
    badge_h = 64 * S
    badge = Image.new('RGBA', (badge_w, badge_h), (0, 0, 0, 0))
    inner = ImageDraw.Draw(badge)
    inner.rounded_rectangle((0, 0, badge_w - 1, badge_h - 1), radius=10 * S, fill=ACCENT)
    inner.text((badge_w // 2, 22 * S), BADGE[0], font=big, fill=(10, 24, 48), anchor='mm')
    inner.text((badge_w // 2, 46 * S), BADGE[1], font=small, fill=(10, 24, 48), anchor='mm')
    paste_with_shadow(canvas, badge, (1116 * S - badge_w, sheet_y - 30 * S), 10 * S, 140)

    return canvas.convert('RGB').resize((WIDTH, HEIGHT), Image.LANCZOS)


def save(picture: Image.Image) -> int:
    """Write the file below GitHub's size limit: full colour if that fits, else with a palette."""
    picture.save(TARGET, optimize=True)
    if TARGET.stat().st_size > MAX_BYTES:
        picture.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG).save(TARGET, optimize=True)
    return TARGET.stat().st_size


if __name__ == '__main__':
    # the browser may still hold files of its profile when the folder is removed
    with tempfile.TemporaryDirectory(prefix='uimmo-preview-', ignore_cleanup_errors=True) as folder:
        size = save(compose(*capture(Path(folder))))
    print(f'{TARGET.relative_to(ROOT)} geschrieben ({WIDTH} x {HEIGHT}, {size // 1024} kB)')
