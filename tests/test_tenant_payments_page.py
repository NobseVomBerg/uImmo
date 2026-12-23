# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The page that books what the tenants of a lease have paid, and what the pages around it say of their story."""
import contextlib
import html
import re
from types import SimpleNamespace

import pytest

from tests.moving_house import LOOK_AT, OTHER, PAYMENTS, build, pay, pay_all
from tests.web_client import clean_state, flash, reader, rows, site, value, writer  # noqa: F401
from uimmo import banking, files, money
from uimmo.db import open_client


ALL = f'12 offene Zahlungen, zusammen {money.fmt(sum(payment[1] for payment in PAYMENTS))}'


@contextlib.contextmanager
def opened(client_id):
    with contextlib.closing(open_client(client_id, 'test')) as db_:
        yield db_


@pytest.fixture
def house(site):
    """The couple that moves, with their twelve payments still open, and one of the neighbours'."""
    with opened(site.a) as db_:
        ids = build(db_)
        paid = [tx['ID'] for tx in pay_all((db_, ids))]
        other = pay((db_, ids), '2025-05-02', 58000, 'Ruth Albers', OTHER, 'Miete')['ID']
    return SimpleNamespace(client=site.a, ids=ids, paid=paid, other=other)


def text_of(page: str) -> str:
    return ' '.join(html.unescape(re.sub(r'<[^>]*>', ' ', page)).split()).replace(' ,', ',')


def boxes(page: str) -> dict:
    """``{transaction ID: is it ticked}`` in the order of the list."""
    tags = re.findall(r'<input[^>]*type="checkbox"[^>]*name="tx"[^>]*>', page)
    return {int(re.search(r'value="(\d+)"', box).group(1)): ' checked' in box for box in tags}


def form_of(page: str, ticked=None) -> dict:
    """The form of the list as a browser sends it, with other ticks if they are given."""
    form = re.search(r'<form[^>]*action="/leases/payments/book".*?</form>', page, re.S).group(0)
    fields = {}
    for name, sent in re.findall(r'<input type="hidden" name="([^"]*)" value="([^"]*)"', form):
        fields.setdefault(name, []).append(html.unescape(sent))
    return {**fields, 'tx': [tx for tx, on in boxes(page).items() if on] if ticked is None else ticked}


def lines_of(client: int) -> list:
    """What is booked: ``(day, code, lease, month, cents)``."""
    return rows(client, "SELECT b.BookingDate, c.Code, b.LeaseID, substr(b.PeriodFrom, 1, 7), b.AmountCents FROM Bookings b "
                        'JOIN CostTypes c ON c.ID = b.CostTypeID ORDER BY b.BookingDate, b.ID')


def wanted(house, places) -> list:
    return [(PAYMENTS[place][0], code, house.ids[flat], month, cents) for place in places for code, flat, month, cents in PAYMENTS[place][5]]


# ── the list ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('flat', ['old', 'new'])
def test_the_list_shows_all_payments_with_their_split(writer, house, flat):
    """From either flat: it is one story."""
    page = writer.get(f"/leases/payments?id={house.ids[flat]}").text
    assert list(boxes(page)) == house.paid, 'oldest first, and nothing of the neighbours'
    said = text_of(page)
    assert ALL in said and ALL.endswith('8.050,00 €')
    assert '640,00 € Miete 03/2025 · Ufer9-WE2 150,00 € Kaution (Rate) · Ufer9-WE2' in said
    assert '268,39 € Miete 07/2025 · Ufer9-WE2 371,61 € Miete 07/2025 · Ufer9-WE3 150,00 € Kaution (Rate) · Ufer9-WE3' in said
    assert '610,00 € Miete 01/2026 · Ufer9-WE3 40,00 € Miete 06/2025 (Rückstand) · Ufer9-WE2' in said


def test_only_what_is_safe_is_ticked(writer, house):
    page = writer.get(f"/leases/payments?id={house.ids['new']}").text
    ticked = [place for place, on in enumerate(boxes(page).values()) if on]
    assert ticked and not LOOK_AT & set(ticked)
    assert page.count('bg-green">') >= len(ticked)


def test_every_control_has_a_name_of_its_own(writer, house):
    page = writer.get(f"/leases/payments?id={house.ids['new']}").text
    names = re.findall(r'<input type="checkbox" name="tx"[^>]*aria-label="([^"]*)"', page) + re.findall(
        r'class="action-icon"[^>]*aria-label="([^"]*)"', page)
    assert len(names) == 24 and len(set(names)) == 24, 'two boxes or links with the same name'
    assert 'Zahlung vom 27.02.2025 über 790,00 € auswählen' in names and 'Zahlung vom 27.02.2025 über 790,00 € anders buchen' in names


def test_the_account_beside_it_shows_what_stays_open(writer, house):
    """June was never paid, and four instalments of forty euros do not settle it."""
    said = text_of(writer.get(f"/leases/payments?id={house.ids['new']}").text)
    assert 'Juni 2025 640,00 € 160,00 € -480,00 €' in said and 'März 2025 640,00 € 640,00 € 0,00 €' in said
    assert 'Kaution mit dieser Liste Vereinbart 1.250,00 € Aus dem vorigen Vertrag 850,00 € Hier gezahlt 400,00 € Noch offen –' in said


def test_the_way_to_book_one_differently(writer, house):
    page = writer.get(f"/leases/payments?id={house.ids['new']}").text
    address = html.unescape(re.search(r'<a href="(/transactions\?[^"]*use=[^"]*)"', page).group(1))
    assert f'id={house.paid[0]}' in address and writer.get(address).status == 200


@pytest.mark.parametrize('heading, worth', [
    ('datum', lambda payment: payment[0]), ('zahlung', lambda payment: payment[2]), ('betrag', lambda payment: payment[1])])
def test_the_list_can_be_sorted(writer, house, heading, worth):
    """The split stays the same: it follows the days, not the order on the screen."""
    address = f"/leases/payments?id={house.ids['new']}&sort="
    marks = sorted(form_of(writer.get(address + 'datum').text)['seen'])
    for sign in ('', '-'):
        page = writer.get(address + sign + heading).text
        shown = [worth(PAYMENTS[house.paid.index(tx)]) for tx in boxes(page)]
        assert shown == sorted(shown, reverse=bool(sign)) and len(shown) == 12
        assert sorted(form_of(page)['seen']) == marks


# ── booking ──────────────────────────────────────────────────────────────────

def test_all_of_them_are_booked_in_one_go(writer, house):
    page = writer.get(f"/leases/payments?id={house.ids['new']}").text
    answer = writer.post('/leases/payments/book', form_of(page, house.paid))
    assert answer.header('Location') == f"/leases?id={house.ids['new']}", 'nothing is left: on to the lease'
    assert flash(writer.get(answer.header('Location')))[0] == '12 Zahlungen gebucht, zusammen 8.050,00 €.'
    assert lines_of(house.client) == wanted(house, range(12))
    assert value(house.client, "SELECT Status FROM BankTransactions WHERE ID = ?", (house.other,)) == 'open'


def test_the_ticked_ones_are_booked_and_the_others_stay(writer, house):
    address = f"/leases/payments?id={house.ids['new']}"
    first = [place for place, on in enumerate(boxes(writer.get(address).text).values()) if on]
    answer = writer.post('/leases/payments/book', form_of(writer.get(address).text))
    assert answer.header('Location') == address
    assert lines_of(house.client) == wanted(house, first)
    assert list(boxes(writer.get(address).text)) == [tx for place, tx in enumerate(house.paid) if place not in first]


def test_what_is_booked_is_what_was_shown(writer, house):
    """Somebody corrects the lease while the list is open in another tab."""
    address = f"/leases/payments?id={house.ids['new']}"
    form = form_of(writer.get(address).text, house.paid)
    with opened(house.client) as db_:
        db_.execute('UPDATE LeaseTerms SET ColdRentCents = ColdRentCents - 1000 WHERE LeaseID = ?', (house.ids['new'],))
    answer = writer.post('/leases/payments/book', form)
    assert answer.status == 400 and 'hat sich etwas geändert' in flash(answer)[0]
    assert lines_of(house.client) == [] and all(boxes(answer.text).values()), 'nothing is booked, the ticks are kept'
    writer.post('/leases/payments/book', form_of(answer.text))
    assert len({day for day, *_ in lines_of(house.client)}) == 11, 'what is shown now can be booked'


@pytest.mark.parametrize('change', [{'tx': []}, {'tx': ['x']}])
def test_nothing_ticked_books_nothing(writer, house, change):
    form = {**form_of(writer.get(f"/leases/payments?id={house.ids['new']}").text), **change}
    answer = writer.post('/leases/payments/book', form)
    assert (answer.status, flash(answer)[0]) == (400, 'Bitte mindestens eine Zahlung ankreuzen.')
    assert lines_of(house.client) == []


def test_a_payment_of_somebody_else_is_not_booked_with_them(writer, house):
    form = form_of(writer.get(f"/leases/payments?id={house.ids['new']}").text, [house.paid[0], house.other])
    form['seen'].append(f'{house.other}:0123456789abcdef')
    assert writer.post('/leases/payments/book', form).status == 400 and lines_of(house.client) == []


def test_unknown_leases_and_other_roles(writer, reader, house):
    assert writer.get('/leases/payments?id=4711').status == 404 and writer.get('/leases/payments').status == 303
    assert writer.post('/leases/payments/book', {'lease': 4711, 'tx': house.paid}).status == 404
    page = reader.get(f"/leases/payments?id={house.ids['new']}").text
    assert '790,00 €' in page and not boxes(page) and '/leases/payments/book' not in page
    assert reader.post('/leases/payments/book', {'lease': house.ids['new'], 'tx': house.paid}).status == 403


def test_a_lease_without_open_payments_says_so(writer, house):
    with opened(house.client) as db_:
        db_.execute("UPDATE BankTransactions SET Status = 'ignored'")
    page = writer.get(f"/leases/payments?id={house.ids['new']}")
    assert page.status == 200 and 'Es ist keine Zahlung dieser Mieter offen.' in page.text


# ── the pages around it ──────────────────────────────────────────────────────

def test_the_lease_says_what_is_open_and_where_the_tenants_went(writer, house):
    old, new = (writer.get(f'/leases?id={house.ids[flat]}&year=2025').text for flat in ('old', 'new'))
    for page, lease in ((old, 'old'), (new, 'new')):
        assert ALL in text_of(page) and f'/leases/payments?id={house.ids[lease]}' in page
    assert 'Umgezogen nach Ufer9-WE3 (14.07.2025 – laufend)' in text_of(old) and 'Umgezogen aus Ufer9-WE2 (10.02.2025 – 14.07.2025)' in text_of(new)
    neighbours = text_of(writer.get(f"/leases?id={house.ids['couple']}&year=2025").text)
    assert '1 offene Zahlung: 580,00 €' in neighbours and 'Umgezogen' not in neighbours


def test_the_deposit_stands_on_both_leases(writer, house):
    page = writer.get(f"/leases/payments?id={house.ids['new']}").text
    writer.post('/leases/payments/book', form_of(page, house.paid[:7]))
    old, new = (text_of(writer.get(f'/leases?id={house.ids[flat]}&year=2025').text) for flat in ('old', 'new'))
    assert 'Kaution Vereinbart 1.600,00 € Gezahlt 850,00 € Die Mieter sind umgezogen: Was hier gezahlt ist, zählt im Vertrag Ufer9-WE3 weiter.' in old
    assert 'Kaution Vereinbart 1.250,00 € Aus dem vorigen Vertrag 850,00 € Hier gezahlt 300,00 € Noch offen 100,00 €' in new


def deposit_booked(house, day, amounts, **lease) -> None:
    """The neighbours' lease with a deposit of 1.000, and what was booked for it."""
    with opened(house.client) as db_:
        db_.update('Leases', house.ids['couple'], {'DepositCents': 100000, **lease})
        kind = db_.val("SELECT ID FROM CostTypes WHERE Code = 'KAUTION'")
        for cents in amounts:
            db_.insert('Bookings', {'BookingDate': day, 'AmountCents': cents, 'CostTypeID': kind, 'LeaseID': house.ids['couple'],
                                    'Text': 'Kaution', 'CreatedAt': f'{day} 10:00:00'})


def deposit_of(writer, lease_id) -> str:
    said = text_of(writer.get(f'/leases?id={lease_id}&year=2025').text)
    return said[said.rindex(' Kaution Vereinbart') + 9:].split(' Dokumente ')[0] if ' Kaution Vereinbart' in said else ''


@pytest.mark.parametrize('start, booked, expected', [
    # older than anything the stock knows: whether it was paid cannot be said
    ('2024-01-01', [], 'Vereinbart 1.000,00 € Dazu ist nichts gebucht: Der Vertrag ist älter als die Kontobewegungen hier.'),
    ('2024-01-01', [-30000], 'Vereinbart 1.000,00 € Zurückgezahlt -300,00 €'),
    ('2024-01-01', [40000], 'Vereinbart 1.000,00 € Gezahlt 400,00 € Noch offen 600,00 €'),
    # since then the app has seen every payment
    ('2025-03-01', [], 'Vereinbart 1.000,00 € Noch offen 1.000,00 €'),
    ('2025-03-01', [100000], 'Vereinbart 1.000,00 € Gezahlt 1.000,00 € Noch offen –')])
def test_a_deposit_is_open_only_if_that_is_known(writer, house, start, booked, expected):
    deposit_booked(house, '2025-03-05', booked, StartDate=start)
    assert deposit_of(writer, house.ids['couple']) == expected


@pytest.mark.parametrize('booked, expected', [
    ([100000], 'Vereinbart 1.000,00 € Gezahlt 1.000,00 € Nicht zurückgezahlt 1.000,00 €'),
    ([100000, -85000], 'Vereinbart 1.000,00 € Gezahlt 1.000,00 € Zurückgezahlt -850,00 € Nicht zurückgezahlt 150,00 €'),
    ([100000, -100000], 'Vereinbart 1.000,00 € Gezahlt 1.000,00 € Zurückgezahlt -1.000,00 €'),
    ([-100000], 'Vereinbart 1.000,00 € Zurückgezahlt -1.000,00 €')])                           # paid before the stock began
def test_after_the_end_it_counts_what_is_left_of_the_deposit(writer, house, booked, expected):
    deposit_booked(house, '2025-07-05', booked, EndDate='2025-06-30')
    assert deposit_of(writer, house.ids['couple']) == expected


@pytest.mark.parametrize('open_ones, expected', [
    ([0], '1 offene Zahlung: 400,00 €. Der Vorschlag ist sicher.'),
    ([2], '1 offene Zahlung: 790,00 €. Der Vorschlag braucht einen Blick.'),
    ([0, 2], '2 offene Zahlungen, zusammen 1.190,00 €. Ein Vorschlag ist sicher, die übrigen brauchen einen Blick.'),
    ([2, 3], '2 offene Zahlungen, zusammen 1.580,00 €. Die Vorschläge brauchen einen Blick.')])
def test_the_lease_says_how_sure_the_proposals_are(writer, house, open_ones, expected):
    with opened(house.client) as db_:
        for place, tx in enumerate(house.paid):
            db_.update('BankTransactions', tx, {'Status': 'open' if place in open_ones else 'ignored'})
    said = text_of(writer.get(f"/leases?id={house.ids['new']}&year=2025").text).replace(' . ', '. ')
    assert f'Zahlungen dieser Mieter {expected} Ansehen und buchen' in said


def test_a_single_payment_leads_to_the_others(writer, house):
    page = writer.get(f'/transactions?id={house.paid[4]}&year=all').text
    assert f'Von diesen Mietern: {ALL}' in text_of(page) and re.search(r'href="/leases/payments\?id=\d+"', page)
    alone = writer.get(f'/transactions?id={house.other}&year=all').text
    assert '/leases/payments' not in alone, 'one alone needs no list'


def test_a_booked_payment_and_a_supplier_lead_nowhere(writer, house):
    with opened(house.client) as db_:
        banking.book(db_, house.other, [{'AmountCents': 58000, 'CostTypeID': db_.val("SELECT ID FROM CostTypes WHERE Code = 'MIETE'"),
                                         'LeaseID': house.ids['couple']}])
    assert '/leases/payments' not in writer.get(f'/transactions?id={house.other}&year=all').text


# ── the contract as a document ───────────────────────────────────────────────

@pytest.fixture
def papers(house):
    """The two contracts of the couple, each put to its lease, and that of the neighbours."""
    out = {}
    with opened(house.client) as db_:
        for flat, day in (('old', '2025-01-20'), ('new', '2025-07-01'), ('couple', '2023-12-01')):
            out[flat], _ = files.store(db_, 'Documents', f'{flat}.pdf', b'%PDF-1.4 ' + flat.encode(), links=[('Lease', house.ids[flat])], values={
                'DocumentTypes': 'lease', 'DocumentDate': day, 'Description': f'Mietvertrag {flat}', 'Status': 'confirmed'})
    return out


def test_the_contract_leads_to_the_payments_of_its_tenants(writer, house, papers):
    page = writer.get(f"/documents?id={papers['new']}&year=all").text
    assert f'Von diesen Mietern: {ALL}' in text_of(page) and f"/leases/payments?id={house.ids['new']}" in page
    page = writer.get(f"/documents/movements?document={papers['new']}&year=all").text
    assert ALL in text_of(page) and f"/leases/payments?id={house.ids['new']}" in page


def test_a_contract_fits_the_payments_for_its_own_flat(writer, house, papers):
    """The payer had another name, and the account is unknown: what fits is what would be booked on the lease."""
    def fitting(flat):
        return set(boxes(writer.get(f'/documents/movements?document={papers[flat]}&year=all').text))
    assert fitting('old') == {house.paid[place] for place, payment in enumerate(PAYMENTS) if any(line[1] == 'old' for line in payment[5])}
    assert fitting('new') == {house.paid[place] for place, payment in enumerate(PAYMENTS) if any(line[1] == 'new' for line in payment[5])}
    assert fitting('couple') == {house.other}
    # an open payment names the contract it would belong to
    assert 'Mietvertrag new' in writer.get(f'/transactions?id={house.paid[7]}&year=all').text


def test_booked_payments_belong_to_the_contract_without_a_link(writer, house, papers):
    page = writer.get(f"/leases/payments?id={house.ids['new']}").text
    writer.post('/leases/payments/book', form_of(page, house.paid))
    said = text_of(writer.get(f"/documents?id={papers['new']}&year=all").text)
    of_new = [line for payment in PAYMENTS for line in payment[5] if line[1] == 'new']
    assert f'Über den Mietvertrag gehören schon dazu: {len(of_new)} Buchungen, zusammen {money.fmt(sum(line[3] for line in of_new))}' in said
    assert 'Von diesen Mietern' not in said
    # July was paid for both flats, and so the payment has both contracts
    page = writer.get(f'/transactions?id={house.paid[5]}&year=all').text
    assert 'Über den Mietvertrag gehört dazu: Mietvertrag old, Mietvertrag new' in text_of(page)
    assert not re.search(r'<input type="checkbox" name="id"', page), 'nothing has to be linked by hand'
