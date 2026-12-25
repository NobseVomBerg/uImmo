# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""A small PDF writer for letters and tables. No dependency.

Text is set in the standard fonts Helvetica and Helvetica-Bold, which every PDF viewer has;
they are referenced, not embedded, so the result is an ordinary PDF and not PDF/A. Strings are
encoded as WinAnsi (cp1252), which covers German text and the euro sign. Widths come from the
font metrics below - they are what makes right-aligned amounts line up.

``Document`` keeps a cursor that moves down the page and starts a new page when the next
piece does not fit. Coordinates are points measured from the top left corner.
"""
import copy
import datetime
import math
import unicodedata
import zlib

PAGE_WIDTH, PAGE_HEIGHT = 595.28, 841.89            # A4

_REGULAR = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
            556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015,
            667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611,
            722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333,
            556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278,
            556, 500, 722, 500, 500, 500, 334, 260, 334, 584]
_BOLD = [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278,
         556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611, 975,
         722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611,
         722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556, 333,
         556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333,
         611, 556, 778, 556, 556, 500, 389, 280, 389, 584]
_EXTRA = {'ß': (611, 611), '€': (556, 556), '§': (556, 556), '°': (400, 400), '–': (556, 556), '—': (1000, 1000),
          '„': (333, 500), '“': (333, 500), '”': (333, 500), '‚': (222, 278), '‘': (222, 278), '’': (222, 278),
          '•': (350, 350), '…': (1000, 1000), '²': (333, 333), '³': (333, 333), '×': (584, 584), '·': (278, 278),
          '\u00a0': (278, 278), '½': (834, 834), 'Ø': (778, 778), 'ø': (611, 611)}
_REPLACE = {0x2212: '-', 0x2011: '-', 0x202f: ' ', 0x2009: ' ', 0x200b: '', 0x2192: '->', 0x2713: '+', 0x2260: '<>'}


def printable(text) -> str:
    """Text as it will stand in the PDF: one line, only characters cp1252 can show."""
    cleaned = str(text if text is not None else '').translate(_REPLACE)
    cleaned = ''.join(' ' if ord(c) < 32 or ord(c) == 127 else c for c in cleaned)
    return cleaned.encode('cp1252', errors='replace').decode('cp1252')


def _char_width(char: str, bold: bool) -> int:
    code = ord(char)
    if 32 <= code <= 126:
        return (_BOLD if bold else _REGULAR)[code - 32]
    if char in _EXTRA:
        return _EXTRA[char][1 if bold else 0]
    base = unicodedata.normalize('NFD', char)[0]
    if base != char and 32 <= ord(base) <= 126:
        return (_BOLD if bold else _REGULAR)[ord(base) - 32]          # an accented letter is as wide as its base
    return 556


def text_width(text: str, size: float, bold: bool = False) -> float:
    return sum(_char_width(c, bold) for c in text) * size / 1000


def wrap(text, max_width: float, size: float, bold: bool = False) -> list:
    """Break a text into lines of at most ``max_width`` points. Newlines in the text are kept
    as line breaks; a word that is too long for a line is cut."""
    lines = []
    for paragraph in str(text if text is not None else '').split('\n'):
        words = printable(paragraph).split()
        current = ''
        for word in words:
            while text_width(word, size, bold) > max_width and len(word) > 1:
                cut = len(word) - 1
                while cut > 1 and text_width(word[:cut], size, bold) > max_width:
                    cut -= 1
                if current:
                    lines.append(current)
                    current = ''
                lines.append(word[:cut])
                word = word[cut:]
            candidate = f'{current} {word}' if current else word
            if text_width(candidate, size, bold) <= max_width:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def _escape(text: str) -> bytes:
    return (text.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')).encode('cp1252', errors='replace')


class Document:
    """A document that grows downwards and breaks pages on its own."""

    def __init__(self, title: str = '', author: str = '', footer: str = '', created=None,
                 margins=(62, 56, 50, 56)):
        self.title, self.author, self.footer = title, author, footer
        self.created = created or datetime.datetime.now()
        self.left, self.top, right, self.bottom = margins
        self.right = PAGE_WIDTH - right
        self.pages = []
        self.y = 0.0
        self.on_new_page = None            # callback(document) that repeats a table heading
        self.new_page()

    # ── pages ───────────────────────────────────────────────────────────────

    @property
    def width(self) -> float:
        return self.right - self.left

    def new_page(self) -> None:
        self.pages.append([])
        self.y = self.top

    def ensure(self, height: float) -> None:
        """Start a new page when ``height`` points do not fit above the bottom margin."""
        if self.y + height > PAGE_HEIGHT - self.bottom:
            self.new_page()
            if self.on_new_page:
                self.on_new_page(self)

    def together(self, draw) -> None:
        """Keep on one page what ``draw(document)`` draws: on this one if it fits, else on the next. It is drawn twice, the first
        time on a sheet without an end, to see how high it is."""
        sheet = copy.copy(self)
        sheet.pages, sheet.bottom, sheet.on_new_page = [[]], -math.inf, None
        draw(sheet)
        self.ensure(sheet.y - self.y)
        draw(self)

    def space(self, height: float) -> None:
        self.y += height

    # ── drawing ─────────────────────────────────────────────────────────────

    def text_at(self, x: float, y: float, text, size: float = 10, bold: bool = False, align: str = 'left',
                gray: bool = False) -> None:
        """One line at an absolute position; ``y`` is the baseline, ``x`` the left edge, the
        right edge (``align='right'``) or the centre."""
        line = printable(text)
        if align == 'right':
            x -= text_width(line, size, bold)
        elif align == 'center':
            x -= text_width(line, size, bold) / 2
        ops = self.pages[-1]
        ops.append(b'BT ' + (b'0.45 g ' if gray else b'') + f"/F{2 if bold else 1} {size:g} Tf "
                   f"1 0 0 1 {x:.2f} {PAGE_HEIGHT - y:.2f} Tm (".encode('ascii') + _escape(line) + b') Tj ET'
                   + (b' 0 g' if gray else b''))

    def text(self, text, size: float = 10, bold: bool = False, x: float = None, width: float = None,
             align: str = 'left', gray: bool = False, leading: float = None) -> None:
        """A paragraph at the cursor, wrapped to ``width``; the cursor moves below it."""
        x = self.left if x is None else x
        width = (self.right - x) if width is None else width
        leading = leading or size * 1.32
        for line in wrap(text, width, size, bold):
            self.ensure(leading)
            anchor = x + width if align == 'right' else x + width / 2 if align == 'center' else x
            self.text_at(anchor, self.y + size, line, size, bold, align, gray)
            self.y += leading

    def rule(self, x1: float = None, x2: float = None, weight: float = 0.5, y: float = None) -> None:
        x1 = self.left if x1 is None else x1
        x2 = self.right if x2 is None else x2
        y = PAGE_HEIGHT - (self.y if y is None else y)
        self.pages[-1].append(f'q {weight:g} w {x1:.2f} {y:.2f} m {x2:.2f} {y:.2f} l S Q'.encode('ascii'))

    def table(self, columns: list, rows: list, size: float = 9, pad: float = 3) -> None:
        """A table at the cursor.

        ``columns``: ``(heading, width in points, 'left' | 'right')``. ``rows``: lists of cell
        texts, or dicts ``{'cells': [...], 'bold': bool, 'rule': bool}`` - ``rule`` draws a
        line above the row. Cells wrap; a row is never split across pages, and the heading is
        repeated on every new page.
        """
        leading = size * 1.28
        edges = [self.left]
        for _, width, _ in columns:
            edges.append(edges[-1] + width)

        def draw(cells, bold, gray=False):
            wrapped = [wrap(cell, width - 2 * pad, size, bold) for cell, (_, width, _) in zip(cells, columns)]
            height = max(len(w) for w in wrapped) * leading + pad
            self.ensure(height)
            for index, lines in enumerate(wrapped):
                align = columns[index][2]
                for number, line in enumerate(lines):
                    x = edges[index + 1] - pad if align == 'right' else edges[index] + pad
                    self.text_at(x, self.y + size + number * leading, line, size, bold, align, gray)
            self.y += height

        def heading(_doc=None):
            draw([c[0] for c in columns], True)
            self.rule(edges[0], edges[-1], 0.8)
            self.y += pad

        previous = self.on_new_page
        self.ensure(leading * 3)
        heading()
        self.on_new_page = heading
        for row in rows:
            cells, bold, rule = (row['cells'], row.get('bold', False), row.get('rule', False)) \
                if isinstance(row, dict) else (row, False, False)
            if rule:
                self.ensure(leading * 2)
                self.rule(edges[0], edges[-1], 0.5)
                self.y += pad
            draw(cells, bold)
        self.on_new_page = previous
        self.rule(edges[0], edges[-1], 0.8)
        self.y += pad

    # ── output ──────────────────────────────────────────────────────────────

    def render(self) -> bytes:
        # the footer goes onto copies of the pages, so rendering twice gives the same file
        body, finished = self.pages, []
        for number, ops in enumerate(body, 1):
            self.pages = [list(ops)]
            y = PAGE_HEIGHT - 30
            if self.footer:
                self.text_at(self.left, y, self.footer, 7.5, gray=True)
            self.text_at(self.right, y, f'Seite {number} von {len(body)}', 7.5, align='right', gray=True)
            finished.append(self.pages[0])
        self.pages = body

        objects = [b'<< /Type /Catalog /Pages 2 0 R >>', b'',
                   b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>',
                   b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>']
        kids = []
        for ops in finished:
            stream = zlib.compress(b'\n'.join(ops))
            objects.append(b'<< /Length %d /Filter /FlateDecode >>\nstream\n' % len(stream) + stream + b'\nendstream')
            objects.append(b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] '
                           b'/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents %d 0 R >>'
                           % (PAGE_WIDTH, PAGE_HEIGHT, len(objects)))
            kids.append(len(objects))
        objects[1] = ('<< /Type /Pages /Count %d /Kids [%s] >>' % (len(kids), ' '.join(f'{k} 0 R' for k in kids))
                      ).encode('ascii')
        stamp = self.created.strftime('D:%Y%m%d%H%M%S')
        objects.append(b'<< /Title ' + _pdf_string(self.title) + b' /Author ' + _pdf_string(self.author)
                       + b' /Producer (uImmo) /CreationDate (' + stamp.encode('ascii') + b') >>')

        out = bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
        offsets = []
        for number, body in enumerate(objects, 1):
            offsets.append(len(out))
            out += b'%d 0 obj\n' % number + body + b'\nendobj\n'
        xref = len(out)
        out += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objects) + 1)
        for offset in offsets:
            out += b'%010d 00000 n \n' % offset
        out += b'trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (
            len(objects) + 1, len(objects), xref)
        return bytes(out)


def _pdf_string(text: str) -> bytes:
    """A text string for the document information: UTF-16 with byte order mark, as hex."""
    return b'<' + ('\ufeff' + str(text or '')).encode('utf-16-be').hex().encode('ascii') + b'>'
