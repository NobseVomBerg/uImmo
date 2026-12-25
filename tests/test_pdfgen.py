# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Tests for uimmo.pdfgen: valid output, text read back with pdfplumber, widths, wrapping, tables."""
import datetime
import io

import pdfplumber
import pytest

from uimmo import pdfgen
from uimmo.pdfgen import Document, text_width, wrap

CREATED = datetime.datetime(2025, 1, 15, 10, 30, 0)


def _doc(**kwargs):
    kwargs.setdefault('created', CREATED)
    return Document(title='Test', author='Tester', **kwargs)


def _pages(data: bytes):
    """Open rendered bytes with pdfplumber and return the list of pages (caller must not close early)."""
    return pdfplumber.open(io.BytesIO(data))


def _body(page):
    """The page without the footer line."""
    return page.crop((0, 0, page.width, page.height - 40))


def _text(data: bytes) -> str:
    with _pages(data) as pdf:
        return '\n'.join(page.extract_text() or '' for page in pdf.pages)


# -- structure --------------------------------------------------------------

def test_render_gives_a_well_formed_pdf():
    """The output starts with %PDF- and ends with %%EOF and opens in pdfplumber."""
    doc = _doc()
    doc.text('Hello')
    data = doc.render()
    assert data.startswith(b'%PDF-')
    assert data.rstrip().endswith(b'%%EOF')
    with _pages(data) as pdf:
        assert len(pdf.pages) == 1
        assert round(pdf.pages[0].width, 2) == pdfgen.PAGE_WIDTH
        assert round(pdf.pages[0].height, 2) == pdfgen.PAGE_HEIGHT


def test_empty_document_still_renders_one_page():
    """A document without content has one page with the page number."""
    data = _doc().render()
    assert data.startswith(b'%PDF-')
    assert 'Seite 1 von 1' in _text(data)


def test_render_is_deterministic_with_fixed_created():
    """Rendering twice, and rendering an equal document, gives identical bytes."""
    def build():
        doc = _doc(footer='Footer line')
        doc.text('Some text with an amount 1.234,56 €')
        doc.table([('A', 100, 'left'), ('B', 100, 'right')], [['x', '1,00'], ['y', '2,00']])
        return doc
    doc = build()
    first = doc.render()
    assert doc.render() == first
    assert build().render() == first


def test_xref_offsets_point_at_objects():
    """Every xref entry points at the start of its numbered object."""
    doc = _doc()
    doc.text('x')
    data = doc.render()
    start = int(data[data.rindex(b'startxref') + 10:].split()[0])
    lines = data[start:].split(b'\n')
    count = int(lines[1].split()[1])
    for number in range(1, count):
        offset = int(lines[2 + number][:10])
        assert data[offset:].startswith(b'%d 0 obj' % number)


def test_metadata_is_written():
    """Title, author and creation date end up in the document information."""
    doc = Document(title='Abrechnung Ä', author='Max Muster', created=CREATED)
    with _pages(doc.render()) as pdf:
        info = pdf.metadata
    assert info['Title'] == 'Abrechnung Ä'
    assert info['Author'] == 'Max Muster'
    assert info['CreationDate'] == 'D:20250115103000'


# -- text -------------------------------------------------------------------

def test_umlauts_and_euro_sign_survive():
    """German text and the euro sign are read back unchanged."""
    doc = _doc()
    doc.text('Größe über Äpfel, Öl und Maß: 1.234,56 € § 556')
    text = _text(doc.render())
    assert 'Größe über Äpfel, Öl und Maß: 1.234,56 € § 556' in text


def test_parentheses_and_backslash_are_escaped():
    """Characters special to PDF strings come back as written."""
    doc = _doc()
    doc.text('Klammer (auf) und zu \\ Schrägstrich')
    assert 'Klammer (auf) und zu \\ Schrägstrich' in _text(doc.render())


def test_footer_and_page_numbers():
    """The footer and 'Seite n von m' are on each page."""
    doc = _doc(footer='Muster Verwaltung')
    doc.text('one')
    doc.new_page()
    doc.text('two')
    with _pages(doc.render()) as pdf:
        texts = [page.extract_text() for page in pdf.pages]
    assert 'Muster Verwaltung' in texts[0] and 'Seite 1 von 2' in texts[0]
    assert 'Muster Verwaltung' in texts[1] and 'Seite 2 von 2' in texts[1]


def test_unsupported_characters_are_replaced_not_fatal():
    """Characters outside cp1252 do not break rendering."""
    doc = _doc()
    doc.text('Pfeil → und Haken ✓ und Kanji 漢 minus \u22125')
    text = _text(doc.render())
    assert 'Pfeil -> und Haken +' in text and '-5' in text


def test_printable_makes_one_clean_line():
    """Control characters become spaces and the rest is cp1252-safe."""
    assert pdfgen.printable('a\tb\nc') == 'a b c'
    assert pdfgen.printable(None) == ''
    assert pdfgen.printable('€ä') == '€ä'
    assert pdfgen.printable('\u2212') == '-'


# -- widths -----------------------------------------------------------------

def test_digits_have_equal_width():
    """All ten digits are equally wide, regular and bold."""
    for bold in (False, True):
        widths = {text_width(d, 10, bold) for d in '0123456789'}
        assert len(widths) == 1


def test_bold_is_not_narrower_than_regular():
    """For every ASCII letter, digit and space bold is at least as wide as regular."""
    for char in 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 ':
        assert text_width(char, 10, True) >= text_width(char, 10, False), char
    assert text_width('Gesamtbetrag', 10, True) > text_width('Gesamtbetrag', 10, False)


def test_text_width_scales_with_size_and_adds_up():
    """Width is proportional to the font size and additive over characters."""
    assert text_width('Hello', 20) == pytest.approx(2 * text_width('Hello', 10))
    assert text_width('Hello', 10) == pytest.approx(text_width('Hel', 10) + text_width('lo', 10))
    assert text_width('', 10) == 0


def test_known_helvetica_widths():
    """A few widths match the Helvetica metrics."""
    assert text_width('0', 1000) == 556
    assert text_width(' ', 1000) == 278
    assert text_width('W', 1000) == 944
    assert text_width('€', 1000) == 556


def test_accented_letter_is_as_wide_as_its_base():
    """An umlaut has the width of its base letter."""
    assert text_width('ä', 10) == text_width('a', 10)
    assert text_width('Ü', 10, True) == text_width('U', 10, True)


# -- wrap -------------------------------------------------------------------

LOREM = ('Die Betriebskosten werden nach Wohnfläche und Tagen umgelegt; Heizkosten dagegen nach Verbrauch. '
         'Außerdem gelten die vereinbarten Vorauszahlungen für den gesamten Abrechnungszeitraum.')


@pytest.mark.parametrize('width', [60, 100, 180, 300])
@pytest.mark.parametrize('bold', [False, True])
def test_wrap_lines_fit_and_no_word_is_lost(width, bold):
    """No line is wider than max_width and all the words come back in order."""
    lines = wrap(LOREM, width, 10, bold)
    assert all(text_width(line, 10, bold) <= width + 1e-9 for line in lines)
    assert ''.join(lines).replace(' ', '') == LOREM.replace(' ', '')
    assert all(line for line in lines)


def test_wrap_breaks_on_spaces_when_possible():
    """Short words are never cut."""
    lines = wrap('aaa bbb ccc ddd', text_width('aaa bbb', 10) + 1, 10)
    assert lines == ['aaa bbb', 'ccc ddd']


def test_wrap_splits_an_overlong_word():
    """A word wider than the line is cut into pieces that fit and nothing is lost."""
    word = 'Donaudampfschifffahrtsgesellschaftskapitän' * 2
    lines = wrap(f'vor {word} nach', 80, 10)
    assert all(text_width(line, 10) <= 80 for line in lines)
    assert len(lines) >= 4
    assert ''.join(lines).replace(' ', '') == f'vor{word}nach'
    assert lines[0] == 'vor'


def test_wrap_keeps_newlines_and_empty_lines():
    """Newlines are line breaks and an empty paragraph is an empty line."""
    assert wrap('eins\nzwei\n\ndrei', 200, 10) == ['eins', 'zwei', '', 'drei']


def test_wrap_empty_input():
    """Empty text and None give one empty line."""
    assert wrap('', 100, 10) == ['']
    assert wrap(None, 100, 10) == ['']


def test_wrap_narrow_width_still_terminates():
    """A width smaller than any character cuts to single characters."""
    lines = wrap('abc', 1, 10)
    assert ''.join(lines) == 'abc'


# -- tables -----------------------------------------------------------------

COLUMNS = [('Position', 200, 'left'), ('Betrag', 100, 'right')]


def test_table_breaks_pages_and_repeats_the_heading():
    """A long table runs over several pages, each starting with the heading, and no row is lost."""
    doc = _doc()
    doc.text('Kostenaufstellung', size=14, bold=True)
    rows = [[f'Posten {n:03d}', f'{n * 12 + 0.5:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')] for n in range(1, 151)]
    doc.table(COLUMNS, rows)
    with _pages(doc.render()) as pdf:
        assert len(pdf.pages) > 2
        texts = [page.extract_text() for page in pdf.pages]
    for text in texts:
        assert 'Position' in text and 'Betrag' in text
    assert texts[0].count('Position') == 1
    joined = '\n'.join(texts)
    for n in range(1, 151):
        assert f'Posten {n:03d}' in joined
    assert [f'Seite {i} von {len(texts)}' in t for i, t in enumerate(texts, 1)] == [True] * len(texts)


def test_table_rows_are_not_split_across_pages():
    """A tall wrapped row stays together on one page."""
    doc = _doc()
    rows = [[f'Zeile {n} ' + 'lang ' * 30, '1,00'] for n in range(40)]
    doc.table(COLUMNS, rows)
    with _pages(doc.render()) as pdf:
        for page in pdf.pages:
            words = [w['text'] for w in page.extract_words()]
            starts = words.count('Zeile')
            # every row on the page that begins also carries all thirty 'lang' words
            assert words.count('lang') == 30 * starts


def test_table_cells_stay_inside_the_margins():
    """All text lies between the left and right margin."""
    doc = _doc()
    doc.table([('Text', 150, 'left'), ('Betrag', 80, 'right')],
              [['Ein sehr langer Text, der umbrochen werden muss ' * 3, '1.234,56 €']] * 5)
    with _pages(doc.render()) as pdf:
        for page in pdf.pages:
            for char in _body(page).chars:
                assert char['x0'] >= doc.left - 0.6
                assert char['x1'] <= doc.left + 230 + 0.6


def test_table_bold_and_rule_rows():
    """Dict rows with bold and rule are drawn and their text is present."""
    doc = _doc()
    doc.table(COLUMNS, [['Xa', '1,00'], {'cells': ['Summe', '1,00'], 'bold': True, 'rule': True}])
    with _pages(doc.render()) as pdf:
        page = _body(pdf.pages[0])
        assert 'Summe' in page.extract_text()
        fonts = {c['text']: c['fontname'] for c in page.chars if c['text'] in ('S', 'X')}
        assert 'Bold' in fonts['S'] and 'Bold' not in fonts['X']
        assert len(page.lines) + len(page.rects) + len(page.curves) >= 3


def _right_edges(page, left_of_column):
    """Right edge per text line for characters right of ``left_of_column`` (heading line excluded).

    pdfminer reports the euro sign with zero width, so its real width (556/1000 of the size) is added back.
    """
    lines = {}
    for char in _body(page).chars:
        if char['x0'] > left_of_column and char['text'].strip():
            lines.setdefault(round(char['top']), []).append(char)
    edges = []
    for top in sorted(lines)[1:]:
        last = max(lines[top], key=lambda c: c['x0'])
        edges.append(last['x1'] + (last['size'] * 0.556 if last['text'] == '€' else 0))
    return edges


def test_right_aligned_amounts_share_the_same_right_edge():
    """Right-aligned amounts of different length end on the same x1 within 0.6 pt."""
    amounts = ['1,00', '12,50', '1.234,56', '-0,05', '123.456,78 €', '9,99', '1.000,00', '77,00 €']
    doc = _doc()
    doc.table([('Name', 150, 'left'), ('Betrag', 100, 'right')], [[f'Zeile {i}', a] for i, a in enumerate(amounts)])
    expected = doc.left + 250 - 3
    with _pages(doc.render()) as pdf:
        edges = _right_edges(pdf.pages[0], doc.left + 150 - 1)
    assert len(edges) == len(amounts)
    assert max(edges) - min(edges) <= 0.6
    assert all(abs(edge - expected) <= 0.6 for edge in edges)


def test_right_aligned_bold_amounts_share_the_same_right_edge():
    """Bold amounts line up with regular ones on the right edge."""
    doc = _doc()
    doc.table([('Name', 150, 'left'), ('Betrag', 100, 'right')],
              [['a', '1,00'], {'cells': ['b', '1.234,56'], 'bold': True}, ['c', '23,40']])
    with _pages(doc.render()) as pdf:
        edges = _right_edges(pdf.pages[0], doc.left + 150 - 1)
    assert len(edges) == 3
    assert max(edges) - min(edges) <= 0.6

def test_right_aligned_text_in_paragraph_and_text_at():
    """text_at and text with align='right' end at the given edge."""
    doc = _doc()
    doc.text_at(400, 100, 'Summe 1.234,56', 10, align='right')
    doc.text_at(400, 120, '7,00', 10, align='right')
    doc.text('Rechts', align='right')
    with _pages(doc.render()) as pdf:
        page = pdf.pages[0]
        words = page.extract_words()
        by_text = {w['text']: w['x1'] for w in words}
    assert abs(by_text['1.234,56'] - 400) <= 0.6
    assert abs(by_text['7,00'] - 400) <= 0.6
    assert abs(by_text['Rechts'] - doc.right) <= 0.6


def test_paragraph_breaks_pages():
    """A long paragraph continues on a new page when the first is full."""
    doc = _doc()
    doc.text('Wort ' * 1500)
    with _pages(doc.render()) as pdf:
        assert len(pdf.pages) >= 2
        total = sum((page.extract_text() or '').count('Wort') for page in pdf.pages)
    assert total == 1500


def test_ensure_starts_a_new_page_only_when_needed():
    """ensure keeps the page when the height fits and breaks otherwise."""
    doc = _doc()
    doc.ensure(10)
    assert len(doc.pages) == 1
    doc.ensure(pdfgen.PAGE_HEIGHT)
    assert len(doc.pages) == 2 and doc.y == doc.top


@pytest.mark.parametrize('before', range(0, 60, 3))
def test_what_belongs_together_stands_on_one_page(before):
    """A block with a paragraph, a table and another paragraph is moved as a whole, and only if it does not fit."""
    def block(doc):
        doc.text('Anfang ' + 'Wort ' * 40)
        doc.table([('Posten', 200, 'left'), ('Betrag', 90, 'right')], [['Eins', '1,00'], ['Zwei', '2,00']])
        doc.text('Wort ' * 40 + 'Ende')
    doc = _doc()
    doc.text('\n'.join(['Zeile'] * before) if before else '')
    start, pages = doc.y, len(doc.pages)
    doc.together(block)
    with _pages(doc.render()) as pdf:
        said = [page.extract_text() or '' for page in pdf.pages]
    assert [('Anfang' in page, 'Ende' in page) for page in said if 'Anfang' in page or 'Ende' in page] == [(True, True)]
    assert sum(page.count('Eins') for page in said) == 1, 'measuring it leaves nothing on the page'
    height = doc.y - (start if len(doc.pages) == pages else doc.top)
    assert (len(doc.pages) > pages) == (start + height > pdfgen.PAGE_HEIGHT - doc.bottom)


def test_what_is_longer_than_a_page_goes_on_over_the_end():
    doc = _doc()
    doc.together(lambda page: page.text('Wort ' * 1500))
    with _pages(doc.render()) as pdf:
        assert sum((page.extract_text() or '').count('Wort') for page in pdf.pages) == 1500
