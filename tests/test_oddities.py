# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The unusual cases, played through the forms the way the demo user's third stock is made.

``uimmo.demo.oddities`` holds the cases and says for each what a user would see at the end; here
they are played once, each is a test of its own, and what they found is pinned down closer to
where it was wrong. The second half looks at the lists: every heading of every list, both ways.
"""
import contextlib
import html
import re
from types import SimpleNamespace

import pytest

from uimmo import config, leases, system
from uimmo.db import open_client
from uimmo.demo import oddities
from uimmo.demo.browser import Browser, Page
from uimmo.receipts import isolated
from uimmo.util import natural

PASSWORD = 'odd-cases-2025'
LISTS = ['/properties', '/contacts', '/leases', '/accounts', '/transactions', '/transactions/journal', '/transactions/import',
         '/transactions/rules', '/documents', '/pictures', '/settlements', '/masterdata', '/masterdata/meters',
         '/admin/users', '/admin/clients']
# lists to tick rows in, for one document or one payment
PICKERS = ['/documents/movements?show=all&document={bill}', '/documents/movements?show=linked&document={bill}',
           '/documents/choose?transaction={payment}']
# columns that show a sign, are sorted by meaning and not by the text they show, or show more than they are sorted by
BY_MEANING = {'Status', 'Zuordnung', 'Admin', 'Aktiv', 'umlagef.', 'Herkunft', 'Passt', 'Kontobewegung', 'Dokument', 'Wird gebucht als',
              'Sicherheit'}


def new_stock(root, name: str) -> int:
    config.set_data_root(root)
    system._failures.clear()
    system.init()
    user = system.create_user('walker', PASSWORD, 'Walker', is_admin=True)
    client = system.create_client(name)
    system.set_grant(user, client, 'write')
    return client


@pytest.fixture(scope='module')
def done(tmp_path_factory):
    """All cases, played once for this module."""
    root, before = tmp_path_factory.mktemp('odd') / 'data', config.data_root()
    client = new_stock(root, 'Sonderfälle')
    run = oddities.run('walker', PASSWORD, 'Sonderfälle', stop=False)
    yield SimpleNamespace(run=run, client=client, root=root, ids=run.ids)
    config.set_data_root(before)


@pytest.fixture(autouse=True)
def data_root(done):
    before = config.data_root()
    config.set_data_root(done.root)
    yield done.root
    config.set_data_root(before)


@pytest.fixture
def db(done):
    with contextlib.closing(open_client(done.client, 'test')) as database:
        yield database


@pytest.fixture(scope='module')
def user(done):
    browser = Browser()
    browser.sign_in('walker', PASSWORD)
    return oddities.Oddities(browser)


# ── the cases ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('name', [name for name, _ in oddities.CASES])
def test_the_case_works_out(done, name):
    assert name in done.run.played, dict(done.run.failed).get(name)


@pytest.mark.parametrize('name', ['meter_exchange', 'divided_later', 'lived_in_worked_in_and_let', 'book_down_the_list', 'contract_completed_among_the_papers', 'amount_lost_in_the_scan'])
def test_a_case_stands_on_its_own(done, tmp_path, name):
    """The cases are meant to be used again: each plays alone in an empty stock."""
    new_stock(tmp_path / 'alone', 'Allein')
    run = oddities.run('walker', PASSWORD, 'Allein', only=[name])
    assert run.played == [name]


def test_the_heap_of_files_works_out_where_photos_are_read(done, tmp_path, monkeypatch):
    """The image has Tesseract, most computers that run these tests do not."""
    real = isolated.extract
    monkeypatch.setattr(isolated, 'extract', lambda data, mime, *more, **named: isolated.Extract(
        'Quittung Baumarkt 23,80 EUR', 1, isolated.text.NOTE_OCR, True) if mime.startswith('image/') else real(data, mime, *more, **named))
    new_stock(tmp_path / 'read', 'Gelesen')
    assert oddities.run('walker', PASSWORD, 'Gelesen', only=['a_heap_of_files']).played == ['a_heap_of_files']


def test_the_cases_can_be_listed_and_unknown_ones_are_refused(capsys):
    assert oddities.main(['--list']) == 0
    assert 'meter_exchange' in capsys.readouterr().out
    with pytest.raises(SystemExit):
        oddities.main(['no_such_case'])


def test_a_failing_case_stops_the_run_or_is_collected(done, tmp_path, monkeypatch):
    def broken(self):
        self.expect(False, 'So geht es nicht auf.')
    monkeypatch.setattr(oddities.Oddities, 'paid_in_cash', broken)
    new_stock(tmp_path / 'broken', 'Kaputt')
    with pytest.raises(oddities.WalkError, match='So geht es nicht auf'):
        oddities.run('walker', PASSWORD, 'Kaputt', only=['paid_in_cash'])


def test_the_whole_year_of_the_field_is_paid(done, db):
    """The rent of a field is due by the month and paid once a year: nobody is in arrears in December."""
    lease = leases.get(db, done.ids['lease']['acker'])
    assert sum(row['DiffCents'] for row in leases.account(db, lease, 2025)) == 0
    assert 'Acker' not in [row['Abbreviation'] for row in leases.arrears(db, '2025-12-31')]


# ── every heading of every list ──────────────────────────────────────────────

def cells_of(page: Page) -> tuple:
    """Headings and rows of the list on the left, sums left out."""
    table = re.search(r'<table class="listTable[^"]*">.*?</table>', page.text, re.S).group(0)

    def text(part):
        return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', part)).split())
    heads = [text(h).rstrip('▲▼ ') for h in re.findall(r'<th[^>]*>(.*?)</th>', table, re.S)]
    rows = [[text(c) for c in re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)]
            for attributes, row in re.findall(r'<tr([^>]*)>(.*?)</tr>', table.split('<tbody>')[1], re.S) if 'class="sum"' not in attributes]
    return heads, [row for row in rows if len(row) == len(heads)]


def worth(text: str):
    """What a shown text is worth when a list is put in order: an amount, a day or the words."""
    amount = re.fullmatch(r'(-?)([\d.]+),(\d\d) €', text)
    if amount:
        return int(amount.group(1) + amount.group(2).replace('.', '') + amount.group(3))
    day = re.search(r'(\d\d)\.(\d\d)\.(\d{4})(?: (\d\d:\d\d))?', text)
    if day:
        return f'{day.group(3)}-{day.group(2)}-{day.group(1)} {day.group(4) or ""}'
    return natural(text)


def in_order(values: list, down: bool) -> bool:
    filled = [worth(v) for v in values if v and v != 'laufend']
    gap = next((i for i, v in enumerate(values) if not v or v == 'laufend'), len(values))
    return filled == sorted(filled, reverse=down) and all(not v or v == 'laufend' for v in values[gap:])


@pytest.mark.parametrize('view', ['compact', 'full'])
@pytest.mark.parametrize('address', LISTS)
def test_every_heading_sorts_its_list_both_ways(user, address, view):
    page = user.open(f'{address}?year=all&status=&view={view}&property=&account=&role=&type=&kind=')
    assert len(cells_of(page)[1]) > 1 or address in ('/pictures', '/admin/users', '/admin/clients', '/settlements'), 'nothing to sort'
    turn_every_heading(user, page, address)


@pytest.mark.parametrize('address', PICKERS)
def test_every_heading_sorts_a_list_to_choose_from(done, user, address):
    """What fits stands first until a heading is clicked; the page keeps its document or payment then."""
    payment = user.targets(user.search(user.open('/transactions?status=&year=all&account=&property='), 'Neues Tor Muehle'))[0]
    page = user.open(address.format(bill=done.ids['document']['gas:rechnung'], payment=re.search(r'[?&]id=(\d+)', payment).group(1))
                     + '&year=all&status=&type=')
    count, boxes = len(cells_of(page)[1]), len(re.findall('<input type="checkbox" name="(?:id|tx)"', page.text))
    already = count if 'linked' in address else 12 if 'movements' in address else 0             # what is put there has no box
    assert count > 5 and boxes == count - already
    turn_every_heading(user, page, address)


def test_every_heading_sorts_the_open_payments_of_tenants(done, user):
    address = f"/leases/payments?id={done.ids['lease']['nord']}"
    turn_every_heading(user, user.open(address), address)


def turn_every_heading(user, page: Page, address: str) -> None:
    heads, rows = cells_of(page)
    sortable = [text.rstrip('▲▼') for text, href in page.links if 'sort=' in href]
    assert sortable, address
    for heading in sortable:
        seen = set()
        for _ in range(2):
            page = user.sort(page, heading)
            name, direction = user.sorted_by(page)
            assert name == heading, f'{address}: {heading}'
            seen.add(direction)
            _, now = cells_of(page)
            assert sorted(now) == sorted(rows), f'{address}: {heading} lost or doubled a row'
            if heading not in BY_MEANING and address != '/properties':         # there the units stay with their house
                shown = [row[heads.index(heading)] for row in now]
                assert in_order(shown, direction == 'descending'), f'{address}: {heading} {direction}: {shown}'
        assert seen == {'ascending', 'descending'}, f'{address}: {heading} does not turn round'


def test_a_third_click_returns_to_the_usual_order_where_that_is_no_column(user):
    """Documents to choose for a payment: what fits stands first, and that is no column."""
    payment = user.targets(user.search(user.open('/transactions?status=&year=all&account=&property='), 'Neues Tor Muehle'))[0]
    page = user.open(f"/documents/choose?transaction={re.search(r'[?&]id=([0-9]+)', payment).group(1)}&year=all&status=&type=")
    while user.sorted_by(page)[0]:
        page = user.sort(page, user.sorted_by(page)[0])
    usual = cells_of(page)[1]
    page = user.sort(user.sort(page, 'Dokument'), 'Dokument')
    assert user.sorted_by(page) == ('Dokument', 'descending')
    page = user.sort(page, 'Dokument')
    assert user.sorted_by(page) == ('', '') and cells_of(page)[1] == usual


def test_the_kinds_of_cost_are_listed_by_name():
    browser = Browser()
    browser.sign_in('walker', PASSWORD)                     # a new session: no order has been chosen in it yet
    somebody = oddities.Oddities(browser)
    assert somebody.sorted_by(somebody.open('/masterdata')) == ('Kostenart', 'ascending')


@pytest.mark.parametrize('kind, only_units', [('tops', False), ('units', True)])
def test_a_filtered_list_of_properties_is_sorted_as_one_list(user, kind, only_units):
    page = user.open(f'/properties?kind={kind}&view=compact')
    for heading in ('Bezeichnung', 'Kürzel', 'Anschrift'):
        page = user.sort(page, heading)
        heads, rows = cells_of(page)
        shown = [row[heads.index(heading)] for row in rows]
        assert in_order(shown, user.sorted_by(page)[1] == 'descending'), shown
    user.open('/properties?kind=')


def test_a_column_that_is_not_shown_does_not_sort(user):
    """The issuer is a column of the full view only: back in the compact one the list is in its usual order."""
    page = user.sort(user.open('/documents?view=full&year=all'), 'Aussteller')
    assert user.sorted_by(page)[0] == 'Aussteller'
    assert user.sorted_by(user.open('/documents?view=compact')) == ('Datum', 'descending')
    assert user.sorted_by(user.open('/documents?view=full'))[0] == 'Aussteller'
    user.sort(user.open('/documents?view=compact'), 'Datum')


@pytest.mark.parametrize('nonsense', ['-', '--datum', 'betrag;drop', '%00', 'x' * 300, '-gegenseite-', 'kuerzel'])
def test_a_strange_order_in_the_address_is_ignored(user, nonsense):
    user.open('/transactions?sort=-datum')
    assert user.sorted_by(user.open(f'/transactions?sort={nonsense}')) == ('Datum', 'descending')


def test_the_order_survives_searching_filtering_and_a_click_on_a_row(user):
    page = user.sort(user.open('/transactions?year=all&status=&sort=-datum'), 'Gegenseite')
    for step in (lambda p: user.search(p, 'miete'), lambda p: user.click(p, 'gebucht'), lambda p: user.open(user.targets(p)[0]),
                 lambda p: user.click(p, '2025'), lambda p: user.choose(p, 'property', 'Mühle – Alte Mühle')):
        page = step(page)
        assert user.sorted_by(page) == ('Gegenseite', 'ascending'), page.url
    user.open('/transactions?status=&property=&sort=-datum&year=all')
