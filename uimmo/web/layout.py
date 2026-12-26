# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The frame every page shares: header with three rows, main area, message of the last action.

Row 1 is the main menu, row 2 the submenu and the filters of the page, row 3 the time filter
and, at its right end, the name and the version of the app.
The header has a fixed height on every page, whatever the rows contain.
"""
import datetime

from .. import properties, system
from ..i18n import t
from ..util import fmt_date, natural, squeeze
from ..version import APP_VERSION
from .html import NBSP, Safe, join, json_attr, tag
from .http import Request, html

MENU = [
    ('dashboard', '/', 'Übersicht'),
    ('properties', '/properties', 'Objekte'),
    ('contacts', '/contacts', 'Kontakte'),
    ('leases', '/leases', 'Mietverträge'),
    ('transactions', '/transactions', 'Buchungen'),
    ('documents', '/documents', 'Dokumente'),
    ('pictures', '/pictures', 'Bilder'),
    ('settlements', '/settlements', 'Abrechnungen'),
    ('masterdata', '/masterdata', 'Stammdaten'),
    ('settings', '/settings', 'Einstellungen'),
]
YEARS_SHOWN, YEARS_AT_MOST = 4, 12


def _head(title: str, csrf: str) -> Safe:
    return tag('head',
               tag('meta', charset='utf-8'),
               tag('meta', name='viewport', content='width=device-width, initial-scale=1'),
               tag('meta', name='csrf-token', content=csrf),
               tag('title', f'{title} – uImmo' if title else 'uImmo'),
               tag('link', rel='stylesheet', href=f'/static/immo.css?v={APP_VERSION}'),
               tag('link', rel='icon', href=f'/static/favicon.svg?v={APP_VERSION}'))


def _menu(req: Request, active: str) -> Safe:
    links = []
    for key, href, label in MENU:
        links.append(tag('span', t(label), cls='activePage') if key == active else tag('a', t(label), href=href))
    # the row does not wrap: the links give way in a narrow window, the right part never does
    items = []
    clients = system.clients_of_user(req.user)
    if len(clients) > 1:
        options = [tag('option', c['Name'], value=c['ID'], selected=bool(req.client and c['ID'] == req.client['ID']))
                   for c in clients]
        items.append(tag('form', tag('select', options, name='client', data_autosubmit=True, title=t('Bestand wechseln'),
                                          aria_label=t('Bestand')),
                         method='post', action='/switch-client'))
    elif req.client:
        items.append(tag('span', req.client['Name'], cls='muted'))
    if req.role == 'read':
        items.append(tag('span', t('nur lesen'), cls='badge bg-gray'))
    items.append(tag('span', '👤 ' + (req.user['DisplayName'] or req.user['UserName'])))
    items.append(tag('form', tag('button', t('Abmelden'), type='submit'), method='post', action='/logout'))
    return tag('div', tag('nav', links, cls='menuLinks'), tag('span', cls='spacer'), tag('div', items, cls='menuRight'),
               cls='menu1')


def submenu(entries: list, active: str) -> Safe:
    """Links of a submenu: ``[(key, href, label)]``."""
    return join([tag('span', t(label), cls='activePage') if key == active else tag('a', t(label), href=href)
                 for key, href, label in entries], Safe(' | '))


def _years(req: Request) -> range:
    """The years to choose from, this one first: as far back as the bank movements go, and at least ``YEARS_SHOWN``."""
    this_year, first = datetime.date.today().year, req.db.val('SELECT MIN(BookingDate) FROM BankTransactions') if req.db else None
    count = max(YEARS_SHOWN, this_year - int(first[:4]) + 1 if first else 0)
    return range(this_year, this_year - min(count, YEARS_AT_MOST), -1)


def period_row(req: Request) -> Safe:
    """Row 3: year buttons, "all" and a from-to form. The choice holds for all pages of the session."""
    current = req.period()
    parts = [tag('span', t('Zeitraum:'))]
    for year in _years(req):
        on = current == (f'{year}-01-01', f'{year}-12-31')
        parts.append(tag('a', str(year), href=req.url(year=year, **{'from': None, 'to': None}),
                         cls='pill active' if on else 'pill'))
    parts.append(tag('a', t('Alle'), href=req.url(year='all', **{'from': None, 'to': None}),
                     cls='pill active' if current is None else 'pill'))
    keep = [tag('input', type='hidden', name=name, value=values[-1])
            for name, values in req.query.items() if name not in ('from', 'to', 'year')]
    parts.append(tag('form', keep,
                     tag('label', t('Von'), NBSP, tag('input', type='date', name='from', value=current[0] if current else '')),
                     tag('label', t('bis'), NBSP, tag('input', type='date', name='to', value=current[1] if current else '')),
                     tag('button', t('Anwenden'), type='submit'), method='get', action=req.view))
    return join(parts)


def period_text(period) -> str:
    return f'{fmt_date(period[0])} – {fmt_date(period[1])}' if period else t('gesamter Zeitraum')


def property_select(req: Request) -> Safe:
    """Filter by property for row 2. Selecting an object covers its units."""
    selected = req.property_filter()
    options = [tag('option', t('alle Objekte'), value='')]
    for value, label in properties.options(req.db):
        options.append(tag('option', label, value=value, selected=value == selected))
    keep = [tag('input', type='hidden', name=name, value=values[-1])
            for name, values in req.query.items() if name not in ('property', 'id', 'filter')]
    keep.append(tag('input', type='hidden', name='filter', value='1'))      # this is the choice of a filter, see property_filter
    # a chosen property stays chosen from page to page: it must be seen that the lists are filtered
    return tag('form', keep, tag('select', options, name='property', data_autosubmit=True, aria_label=t('Objekt'),
                                 cls='filterActive' if selected else None,
                                 title=t('Die Listen zeigen nur dieses Objekt.') if selected else None),
               method='get', action=req.view)


def view_toggle(req: Request) -> Safe:
    """Switch between the compact and the full list; remembered per page."""
    compact = is_compact(req)
    return join([tag('a', t('kompakt'), href=req.url(view='compact'), cls='pill active' if compact else 'pill'),
                 tag('a', t('umfangreich'), href=req.url(view='full'), cls='pill' if compact else 'pill active')])


def is_compact(req: Request) -> bool:
    return req.choice('view', ('compact', 'full'), 'compact') == 'compact'


def search_box(req: Request, placeholder: str = 'Suche') -> Safe:
    """The search field of a list. ``data-recent`` is the name under which the browser keeps the last searches the script
    offers there: one for each user and stock, for the tenants of one stock have no business in another."""
    keep = [tag('input', type='hidden', name=name, value=values[-1])
            for name, values in req.query.items() if name not in ('search', 'id')]
    return tag('form', keep, tag('input', type='search', name='search', value=req.q('search'), placeholder=t(placeholder),
                                 aria_label=t(placeholder), data_recent=f"{req.user['ID']}-{req.client['ID']}"),
               method='get', action=req.view)


def page(req: Request, active: str, body, title: str = '', menu2=None, period: bool = False, status: int = 200):
    """A complete page as a response."""
    flash = req.take_flash()
    header = tag('header',
                 _menu(req, active) if req.user else tag('div', NBSP, cls='menu1'),
                 tag('div', menu2 if menu2 is not None else NBSP, cls='menu2'),
                 tag('div', tag('div', period_row(req), cls='periodRow') if period else None,
                     tag('div', tag('strong', 'uImmo'), f' {APP_VERSION}', cls='appName'), cls='menu3'),
                 cls='appHeader')
    document = tag('html',
                   _head(title, req.session['CsrfToken'] if req.session else ''),
                   tag('body', header, tag('main', body),
                       tag('div', id='flash', data_text=flash['text'], data_type=flash['type']) if flash else None,
                       tag('script', src=f'/static/app.js?v={APP_VERSION}')),
                   lang='de')
    return html(Safe('<!DOCTYPE html>\n') + document, status)


def message_page(req: Request, title: str, text: str, status: int = 200):
    body = tag('div', tag('h1', t(title)), tag('p', t(text)), tag('p', tag('a', t('Zur Übersicht'), href='/')),
               cls='narrow')
    return page(req, '', body, title, status=status)


# ── small building blocks ────────────────────────────────────────────────────

def two_columns(left, right, even: bool = False) -> Safe:
    """The main layout: list on the left, form on the right."""
    return tag('div', tag('div', left, cls='gridLeftCol'), tag('div', right, cls='gridRightCol'),
               cls=('grid2Even' if even else 'grid2Cols') + ' gridMain')


def box(*children, title: str = '', id: str = None, attention: bool = False) -> Safe:
    """A box of the page. ``attention``: something is left to do here; its edge says so."""
    return tag('div', tag('h2', t(title)) if title else None, children,
               cls='rectRounded attention' if attention else 'rectRounded', id=id)


def badge(text: str, colour: str = 'gray') -> Safe:
    return tag('span', text, cls=f'badge bg-{colour}')


def button(label: str, colour: str = 'green', small: bool = False, **attributes) -> Safe:
    """A coloured submit button. Further attributes (name, value, formaction, data_confirm) pass through."""
    attributes.setdefault('type', 'submit')
    if attributes.get('title'):                     # it explains the button, whose name stays what is written on it
        attributes.setdefault('aria_label', t(label))
    return tag('button', t(label), cls=f"coloredButton bg-{colour}{' btn-sm' if small else ''}", **attributes)


def post_button(label: str, url: str, fields: dict = None, colour: str = 'gray', confirm: str = None,
                small: bool = True, icon: bool = False, title: str = None) -> Safe:
    """A button that sends a POST of its own (delete, unlink ...), outside any form."""
    cls = 'action-icon' if icon else f"coloredButton bg-{colour}{' btn-sm' if small else ''}"
    return tag('button', label if icon else t(label), type='button', cls=cls, data_post=url,
               data_fields=json_attr(fields or {}), data_confirm=confirm, title=title,
               aria_label=title if icon else t(label) if title else None)


def link_button(label: str, href: str, colour: str = 'blue', small: bool = False) -> Safe:
    return tag('a', t(label), href=href, cls=f"coloredButton bg-{colour}{' btn-sm' if small else ''}")


class Sorting:
    """Sorting a list by its headings, the way a user clicks them.

    ``columns``: heading -> function that gives the value of a row to sort by; ``(function, True)``
    where the first click puts the largest first (dates, amounts). A second click turns the order
    round. ``default``: the heading the list is sorted by without a click, with ``-`` in front for
    the largest first; where the usual order is no column (cost types), '' - then a third click
    returns to it. The choice is remembered for the page like its filters. Rows without a value
    come last, whichever way the list is sorted."""

    def __init__(self, req: Request, columns: dict, default: str = ''):
        self.req, self.default = req, squeeze(default) and ('-' if default.startswith('-') else '') + squeeze(default)
        self.columns = {squeeze(name): spec if isinstance(spec, tuple) else (spec, False) for name, spec in columns.items()}
        allowed = {''} | {sign + key for key in self.columns for sign in ('', '-')}
        chosen = req.choice('sort', allowed, self.default)
        self.key, self.down = chosen.lstrip('-'), chosen.startswith('-')

    def apply(self, rows: list) -> list:
        if not self.key:
            return list(rows)
        value = self.columns[self.key][0]
        pairs = [(value(row), row) for row in rows]
        filled = [pair for pair in pairs if pair[0] not in (None, '')]
        filled.sort(key=lambda pair: natural(pair[0]), reverse=self.down)
        return [row for _, row in filled] + [row for found, row in pairs if found in (None, '')]

    def heading(self, text: str, css) -> Safe:
        key = squeeze(text)
        if key not in self.columns:
            return tag('th', t(text) if text else '', cls=css)
        down_first = self.columns[key][1]
        down = not self.down if key == self.key else down_first
        chosen = ('-' if down else '') + key
        if key == self.key and self.down != down_first and not self.default:
            chosen = ''
        arrow = ('▼' if self.down else '▲') if key == self.key else ''
        return tag('th', tag('a', t(text), tag('span', arrow, cls='sortArrow') if arrow else None,
                             href=self.req.url(sort=chosen)), cls=css, title=t('Nach dieser Spalte sortieren'),
                   aria_sort=('descending' if self.down else 'ascending') if arrow else None)


def table(headings: list, rows: list, cls: str = 'listTable', empty: str = 'Keine Einträge.',
          sorting: Sorting = None) -> Safe:
    """A list table. ``headings``: texts or ``(text, css class)``. ``rows``: ``Safe`` rows built with
    ``row``. ``sorting``: makes its headings links; the caller puts the rows in order with it."""
    head = []
    for heading in headings:
        text, css = heading if isinstance(heading, tuple) else (heading, None)
        head.append(sorting.heading(text, css) if sorting else tag('th', t(text) if text else '', cls=css))
    if not rows:
        rows = [tag('tr', tag('td', t(empty), colspan=len(headings), cls='muted'))]
    return tag('table', tag('thead', tag('tr', head)), tag('tbody', rows), cls=cls)


def row(cells: list, href: str = None, selected: bool = False, cls: str = '', pick: int = None) -> Safe:
    """A table row. ``cells``: values, or ``(value, css class)``. ``href`` makes the row clickable. ``pick``: the amount
    of a row that is ticked by a click (see ``tick``)."""
    out = []
    for cell in cells:
        value, css = cell if isinstance(cell, tuple) else (cell, None)
        out.append(tag('td', value, cls=css, title=value if isinstance(value, str) and not isinstance(value, Safe)
                       and len(value) > 30 else None))
    classes = ' '.join(c for c in (cls, 'selected' if selected else '', 'clickable' if href else '') if c)
    return tag('tr', out, cls=classes or None, data_href=href, data_pick=pick)


def tick(name: str, value, label: str, checked: bool = False, **more) -> Safe:
    """The box of a row that can be chosen. ``label``: what is chosen, for whoever does not see the row around it. ``more``:
    further attributes, ``form`` where the list stands outside its form."""
    return tag('input', type='checkbox', name=name, value=value, checked=checked, aria_label=label, **more)


def tick_all(form: str = None) -> Safe:
    """The heading of a column of such boxes: ticks all rows of the list or none. It has no name, so it is not sent."""
    return tag('input', type='checkbox', data_tick_all=True, title=t('Alle auswählen'), aria_label=t('Alle auswählen'), form=form)


def cut_note(shown: list, count: int):
    """Says that a list is not complete. A page with thousands of boxes helps nobody."""
    if count <= len(shown):
        return None
    return tag('p', t('Gezeigt sind {shown} von {count}. Bitte mit Suche oder Zeitraum eingrenzen.').format(
        shown=len(shown), count=count), cls='warnColor')


def icon_link(sign: str, href: str, title: str) -> Safe:
    return tag('a', sign, href=href, cls='action-icon', title=t(title), aria_label=t(title))


def edit_icon(href: str) -> Safe:
    return icon_link('✏️', href, 'Bearbeiten')


def row_link(text: str, href: str) -> Safe:
    """The text of a cell as a link that looks like the text: a clickable row opens by the script alone, and who works
    without a mouse - a keyboard, a screen reader, a program that operates the page - needs something to follow."""
    return tag('a', text, href=href, cls='rowLink', title=text if len(text) > 30 else None)


def hint(text: str) -> Safe:
    return tag('p', text, cls='hint')


def help_button(target_id: str) -> Safe:
    """The round "?" in the head of a form; it shows or hides the help box with this id."""
    return tag('button', '?', type='button', cls='helpButton', data_toggle=f'#{target_id}', title=t('Hilfe'),
               aria_label=t('Hilfe'))


def help_box(box_id: str, title: str, items: list, is_open: bool = False) -> Safe:
    """A short help inside a form: a title and a few points. Closed until its button is used."""
    return tag('div', tag('b', t(title)), tag('ul', [tag('li', item) for item in items]),
               id=box_id, cls='helpBox' if is_open else 'helpBox hidden')


def need_write(req: Request) -> bool:
    return req.role == 'write'
