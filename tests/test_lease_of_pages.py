# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The pages where a booking gets its lease: the editor of a movement, the journal, several at once, the page of a lease and the draft of
a statement. What is worked out there: ``test_lease_of.py``."""
import contextlib
import html
import re

import pytest

from tests.test_lease_of import KNOWN, NOBODY, OTHER, OWN, RENT, STRANGE, Stock
from tests.test_new_advance_page import browser, notes  # noqa: F401
from tests.test_web_pages import markup_problems
from tests.web_client import clean_state, reader, rows, site, value, writer  # noqa: F401
from uimmo.db import open_client
from uimmo.demo.browser import Page

ASKED = 'Zu Tanne-1 passen mehrere Mietverträge: Quast, Ida (01.01.2020 – 15.06.2025) und Rehbein, Mia (ab 16.06.2025). ' \
        'Bitte den Mietvertrag wählen oder „ohne Mietvertrag“.'


@pytest.fixture
def stock(site):
    """Quast left the first flat in the middle of June 2025, Rehbein came the day after. The second flat is empty until August."""
    with contextlib.closing(open_client(site.a, 'test')) as db:
        out = Stock(db, lambda code: db.val('SELECT ID FROM CostTypes WHERE Code = ?', (code,)))
        out.old, out.new = out.named(out.let(0, 'Quast', '2020-01-01', '2025-06-15'), iban=KNOWN), out.named(out.let(0, 'Rehbein', '2025-06-16'), 'Mia')
        out.later = out.let(1, 'Kern', '2025-08-01')
        out.client = site.a

        def inside(work):
            with contextlib.closing(open_client(site.a, 'test')) as opened:
                out.db = opened
                return work()
        out.inside = inside
        yield out


def movement(browser, tx: int) -> Page:  # noqa: F811
    return browser.get(f'/transactions?id={tx}&year=all&status=')


def editor(page: Page):
    return next(form for form in page.forms if form.action == '/transactions/book' and not form.card)


def book(browser, stock, tx: int, kind: str = 'Miete (E)', place: str = 'Tanne-1', lease: str = None, **more) -> Page:  # noqa: F811
    form = editor(movement(browser, tx))
    changes = {'cost_type': form.option('cost_type', kind), 'property': next(
        (value for value, label, _ in form.named('property')[0].options if place and place in label), '')}
    if lease is not None:
        changes['lease'] = form.option('lease', lease)
    return browser.submit(form, {**changes, **more}, 'Buchen')


def stored(stock, tx: int) -> tuple:
    return rows(stock.client, 'SELECT LeaseID, NoLease, PeriodFrom FROM Bookings WHERE TransactionID = ?', (tx,))


# ── the editor ───────────────────────────────────────────────────────────────

def test_the_message_says_which_lease_and_which_month(browser, stock):  # noqa: F811
    tx = stock.paid('2025-03-03')
    page = book(browser, stock, tx)
    assert page.flash == ('Gebucht. Mietvertrag: Tanne-1 – Quast, Ida (03/2025).', 'success')
    assert stored(stock, tx) == [(stock.old, 0, '2025-03-01')]


def test_where_several_can_be_meant_the_form_comes_back_with_the_question(browser, stock):  # noqa: F811
    tx = stock.paid('2025-06-03')
    page = book(browser, stock, tx, text='Juni bar?')
    assert page.status == 400 and page.flash == (ASKED, 'error') and stored(stock, tx) == []
    form = editor(page)
    assert (form.value('text'), form.value('lease'), form.option('cost_type', 'Miete (E)')) == ('Juni bar?', '', form.value('cost_type'))
    assert re.search(r'<select[^>]*name="lease"[^>]*autofocus', page.text) or re.search(r'<select[^>]*autofocus[^>]*name="lease"', page.text)
    assert markup_problems(page.text) == []
    page = browser.submit(form, {'lease': form.option('lease', 'Tanne-1 – Rehbein, Mia')}, 'Buchen')
    assert page.flash == ('Gebucht.', 'success') and stored(stock, tx)[0][:2] == (stock.new, 0)
    tx = stock.paid('2025-07-03')
    page = book(browser, stock, tx, lease='Tanne-1 – Rehbein, Mia')
    assert page.flash == ('Gebucht. Mietvertrag: Tanne-1 – Rehbein, Mia (07/2025).', 'success'), 'the app has added the month'


def test_who_says_there_is_none_finds_that_again(browser, stock):  # noqa: F811
    tx = stock.paid('2025-06-03')
    assert book(browser, stock, tx, lease='ohne Mietvertrag').flash == ('Gebucht.', 'success')
    assert stored(stock, tx) == [(None, 1, None)]
    form = editor(movement(browser, tx))
    assert form.value('lease') == 'none'
    assert browser.submit(form, {'text': 'Untermieter'}, 'Buchen').flash == ('Geändert.', 'success') and stored(stock, tx) == [(None, 1, None)]


def test_a_mistake_elsewhere_does_not_lose_that_there_is_none(browser, stock):  # noqa: F811
    page = book(browser, stock, stock.paid('2025-06-03'), lease='ohne Mietvertrag', amount='1,00')
    assert page.status == 400 and editor(page).value('lease') == 'none'


def test_a_flat_without_a_lease_at_that_time_is_named(browser, stock):  # noqa: F811
    """Either the lease is missing in the app, or its start is wrong."""
    tx = stock.paid('2025-03-03')
    assert book(browser, stock, tx, place='Tanne-2').flash == ('Gebucht. Ohne Mietvertrag, denn Tanne-2 hat zu dieser Zeit keinen.', 'warn')
    assert stored(stock, tx) == [(None, 0, None)]


def test_a_cost_says_nothing_about_leases(browser, stock):  # noqa: F811
    tx = stock.paid('2025-03-03', 'Holm Dienste GmbH', -4000)
    assert book(browser, stock, tx, 'Hauswart (A)').flash == ('Gebucht.', 'success')


def test_of_several_lines_the_one_that_needs_it_is_named(browser, stock):  # noqa: F811
    tx = stock.paid('2025-06-03', cents=RENT + 5000)
    form = editor(movement(browser, tx))
    form.repeat_last(['amount', 'cost_type', 'property', 'lease', 'period_from', 'period_to', 'text', 'labor', 'vat', 'contact'])
    flat = str(stock.flats[0])
    kinds = [form.option('cost_type', 'Sonstige Einnahme (E)'), form.option('cost_type', 'Miete (E)')]
    page = browser.submit(form, {'amount': ['50,00', '600,00'], 'cost_type': kinds, 'property': [flat, flat]}, 'Buchen')
    assert page.flash == (f'Zeile 2: {ASKED}', 'error')
    selects = re.findall(r'<select[^>]*name="lease"[^>]*>', page.text)
    assert ['autofocus' in select for select in selects] == [False, True]


def test_the_proposal_shows_the_lease_or_asks_for_it(browser, stock):  # noqa: F811
    page = movement(browser, stock.paid('2025-03-03', purpose='Miete Tanne-1'))
    card = next(form for form in page.forms if form.card)
    assert (card.value('lease'), card.value('period_from')) == (str(stock.old), '2025-03-01') and 'Miete: Tanne-1 – Quast, Ida' in page.plain()
    page = movement(browser, stock.paid('2025-06-03', purpose='Miete Tanne-1'))
    assert not [form for form in page.forms if form.card] and 'mehrere Mietverträge sind möglich' in page.plain()
    page = browser.get(page.link('Mietvertrag wählen'))
    assert editor(page).value('cost_type') and re.search(r'<select[^>]*name="lease"[^>]*autofocus|<select[^>]*autofocus[^>]*name="lease"', page.text)


@pytest.mark.parametrize('sent', ['4711', '-1', "1' OR 1=1", 'keiner'])
def test_a_forged_lease_books_nothing_wrong(writer, stock, sent):  # noqa: F811
    tx = stock.paid('2025-06-03')
    writer.post('/transactions/book', {'id': tx, 'amount': '600,00', 'cost_type': stock.cost('MIETE'), 'property': stock.flats[0], 'lease': sent,
                                       'contact': '', 'period_from': '', 'period_to': '', 'text': '', 'labor': '', 'vat': ''})
    assert stored(stock, tx) == []


# ── the journal ──────────────────────────────────────────────────────────────

def test_cash_is_asked_about_at_the_field(browser, stock):  # noqa: F811
    form = browser.get('/transactions/journal?year=all').form('/transactions/journal/save')
    cash = {'BookingDate': '2025-06-03', 'AmountCents': '600', 'CostTypeID': form.option('CostTypeID', 'Miete (E)'), 'PropertyID': str(stock.flats[0])}
    page = browser.submit(form, cash, 'Speichern')
    assert page.status == 400 and page.flash == (f'Mietvertrag: {ASKED}', 'error') and value(stock.client, 'SELECT COUNT(*) FROM Bookings') == 0
    form = page.form('/transactions/journal/save')
    page = browser.submit(form, {'LeaseID': form.option('LeaseID', 'ohne Mietvertrag')}, 'Speichern')
    assert page.flash[1] == 'success' and rows(stock.client, 'SELECT LeaseID, NoLease FROM Bookings') == [(None, 1)]
    assert page.form('/transactions/journal/save').value('LeaseID') == 'none'
    page = browser.submit(page.form('/transactions/journal/save'), {'BookingDate': '2025-03-03', 'LeaseID': ''}, 'Speichern')
    assert page.flash == ('Gespeichert. Mietvertrag: Tanne-1 – Quast, Ida (03/2025).', 'success')


# ── several at once ──────────────────────────────────────────────────────────

def test_several_at_once_say_which_leases_they_found(browser, stock):  # noqa: F811
    paid = [stock.paid(f'2025-{month:02d}-03', f'Jonte Brehm {month}', iban=iban) for month, iban in ((3, STRANGE), (6, OTHER))]
    form = browser.get('/transactions?year=all&status=').form('/transactions/selection')
    page = browser.submit(form, {'tx': [str(tx) for tx in paid], 'cost_type': form.option('cost_type', 'Miete (E)'), 'property': str(stock.flats[0])},
                          'Auswahl buchen')
    assert page.flash == ('1 Kontobewegung gebucht auf „Miete“, Objekt Tanne-1. Mietvertrag: 1 × Tanne-1 – Quast, Ida.\nNicht dabei: 1 × Mietvertrag '
                          'unklar. Wo mehrere Mietverträge passen, bitte einzeln buchen und dort den Mietvertrag wählen.', 'warn')
    form = page.form('/transactions/selection')
    assert [box.value for box in form.named('tx') if box.checked] == [str(paid[1])], 'what is left stays ticked'


# ── what was booked before ───────────────────────────────────────────────────

def box(page: Page) -> str:
    found = re.search(r'<div class="rectRounded attention" id="loose">.*?(?=<div class="rectRounded|<div class="gridRightCol|</main>)', page.text, re.S)
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', found.group(0))).split()) if found else ''


def test_the_page_of_a_lease_shows_what_its_account_lacks(browser, stock):  # noqa: F811
    for month in (1, 2, 3, 4):
        stock.before(f'2025-{month:02d}-03')
    page = browser.get(f'/leases?id={stock.old}&year=2025')
    assert '4 Zahlungen, zusammen 2.400,00 €, gehören wohl zu diesem Mietvertrag, sind aber ohne ihn gebucht. Im Mieterkonto fehlen sie.' in box(page)
    assert '03.01.2025 Jonte Brehm Miete 600,00 €' in box(page) and markup_problems(page.text) == []
    assert box(browser.get(f'/leases?id={stock.new}')) == box(browser.get(f'/leases?id={stock.later}')) == ''
    page = browser.press(browser.get(f'/leases?id={stock.old}&year=2025'), 'Diesem Mietvertrag zuordnen')
    assert page.flash == ('4 Zahlungen zugeordnet.', 'success') and box(page) == ''
    assert rows(stock.client, 'SELECT LeaseID, PeriodFrom FROM Bookings ORDER BY BookingDate') == [
        (stock.old, f'2025-{month:02d}-01') for month in (1, 2, 3, 4)]


def test_one_payment_is_spoken_of_as_one(browser, stock):  # noqa: F811
    stock.before('2025-01-03')
    assert box(browser.get(f'/leases?id={stock.old}')).startswith(
        'Zahlungen ohne Mietvertrag Eine Zahlung über 600,00 € gehört wohl zu diesem Mietvertrag, ist aber ohne ihn gebucht. Im Mieterkonto fehlt sie.')


def test_a_payment_that_may_be_for_two_is_named_at_both(browser, stock):  # noqa: F811
    """There the user can choose, and that is all: no button would know which."""
    tx = stock.before('2025-06-03')
    for lease in (stock.old, stock.new):
        page = browser.get(f'/leases?id={lease}')
        assert 'Eine Zahlung über 600,00 € ohne Mietvertrag kann zu diesem oder zu einem anderen gehören. Bitte öffnen und ihn wählen.' in box(page)
        assert 'zuordnen' not in box(page) and markup_problems(page.text) == []
    page = browser.get(page.link('03.06.2025'))
    page = browser.submit(editor(page), {'lease': editor(page).option('lease', 'Tanne-1 – Rehbein, Mia')}, 'Buchen')
    assert page.flash == ('Geändert.', 'success') and stored(stock, tx)[0][0] == stock.new
    assert box(browser.get(f'/leases?id={stock.old}')) == box(browser.get(f'/leases?id={stock.new}')) == ''


def test_who_may_only_read_cannot_put_them_right(reader, browser, stock):  # noqa: F811
    stock.before('2025-01-03')
    page = Page(reader.get(f'/leases?id={stock.old}'))
    assert box(page) and 'zuordnen' not in box(page) and 'wählen' not in box(page)
    assert reader.post('/leases/loose', {'lease': stock.old}).status == 403
    assert value(stock.client, 'SELECT LeaseID FROM Bookings') is None


@pytest.mark.parametrize('sent, status', [('4711', 404), ('', 404), ("1' OR 1=1", 404)])
def test_a_forged_lease_gets_nothing(writer, stock, sent, status):  # noqa: F811
    stock.before('2025-01-03')
    assert writer.post('/leases/loose', {'lease': sent}).status == status
    assert value(stock.client, 'SELECT LeaseID FROM Bookings') is None


def test_the_draft_of_a_statement_misses_them_as_well(browser, stock):  # noqa: F811
    for month in (1, 2, 3):
        stock.before(f'2025-{month:02d}-03')
    stock.costs(5000)
    address = f'/settlements?id={stock.settle()}'
    page = browser.get(address)
    told = 'Tanne-1 · Quast, Ida: Mieten oder Vorauszahlungen sind ohne Mietvertrag gebucht. Was davon Vorauszahlung ist, fehlt hier noch.'
    assert told in notes(page)
    page = browser.press(browser.get(page.link('Tanne-1 · Quast, Ida')), 'Diesem Mietvertrag zuordnen')
    assert told not in notes(browser.get(address)) and '300,00 €' in browser.get(address).plain()


def test_a_name_is_shown_as_text(browser, stock):  # noqa: F811
    stock.before('2025-01-03', '<b onclick=x>Brehm</b>', RENT, OWN[:-2] + '99')
    page = browser.get(f'/leases?id={stock.old}')
    assert '<b onclick=x>Brehm</b>' in box(page) and markup_problems(page.text) == []
    assert NOBODY[0] not in box(page)
