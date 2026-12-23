# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The demo walk-through as a test: import, recognise, book a year, settle it.

These tests run the whole chain on made-up data and pin down what it must deliver: every
movement of 2025 booked, no suggestion that is "safe" and wrong, the right lease for every
rent, and an operating cost statement whose figures can be checked by hand.
"""
import io

import pytest

from uimmo import banking, files, leases, money, suggest
from uimmo.billing import settlement
from uimmo.demo import flows, seed


@pytest.fixture(scope='module')
def demo(tmp_path_factory):
    """One demo database for all tests of this module (building it takes about a second)."""
    from uimmo.db import Database
    folder = tmp_path_factory.mktemp('demo')
    database = Database(folder / 'immo.db')
    database.user_name = 'test'
    stats = flows.build(database)
    yield database, stats
    database.close()


def test_every_movement_is_imported_once(demo):
    """All movements arrive, and importing the same rows again adds nothing."""
    db, stats = demo
    rows = seed.movements()
    assert stats['imported'] == len(rows) == db.val('SELECT COUNT(*) FROM BankTransactions')
    again = banking.preview_import(db, stats['ids']['account'], rows)
    assert all(row['IsDuplicate'] for row in again)


def test_the_account_balance_matches_the_statement(demo):
    """Opening balance plus all movements is the balance the account page shows."""
    db, stats = demo
    account = next(a for a in banking.accounts(db) if a['ID'] == stats['ids']['account'])
    assert account['BalanceCents'] == seed.OPENING_BALANCE_CENTS + sum(r['AmountCents'] for r in seed.movements())


def test_2025_is_booked_completely_and_2026_is_left_open(demo):
    """Nothing of 2025 stays open; nothing of 2026 is touched."""
    db, stats = demo
    assert db.val("SELECT COUNT(*) FROM BankTransactions WHERE Status <> 'booked' AND BookingDate <= '2025-12-31'") == 0
    assert db.val("SELECT COUNT(*) FROM BankTransactions WHERE Status <> 'open' AND BookingDate >= '2026-01-01'") == 0
    assert stats['left_open'] == 0


def test_bookings_always_add_up_to_their_movement(demo):
    """The bookings of every booked movement sum to its amount."""
    db, _ = demo
    wrong = db.q("SELECT t.ID FROM BankTransactions t WHERE t.Status = 'booked' AND t.AmountCents <> "
                 '(SELECT COALESCE(SUM(b.AmountCents), 0) FROM Bookings b WHERE b.TransactionID = t.ID)')
    assert wrong == []


def test_no_safe_suggestion_is_wrong(demo):
    """The one outcome that must not happen: a suggestion marked safe that a person would not have booked."""
    _, stats = demo
    assert stats['safe_but_wrong'] == 0
    assert stats['open_safe_wrong'] == 0


def test_suggestions_carry_most_of_the_work(demo):
    """Most of 2025 books itself, very little needs typing, and after a year everything of 2026 is suggested."""
    _, stats = demo
    booked = stats['booked_safe'] + stats['booked_confirmed'] + stats['booked_by_hand']
    assert stats['booked_safe'] >= 0.8 * booked
    assert stats['booked_by_hand'] <= 3
    assert stats['open_without_suggestion'] == 0
    assert stats['open_safe_right'] + stats['open_right_unsafe'] == stats['open_2026']


@pytest.mark.parametrize('lease_key, months, advance_cents', [
    ('L-berger', 12, 12 * 17000),          # 110 + 60 a month
    ('L-yilmaz', 6, 6 * 23000),            # moved out at the end of June
    ('L-hoffmann', 5, 5 * 22000),          # moved in in August
    ('L-nowak', 12, 12 * 23000),           # one short payment, made up for the month after
    ('L-schulze', 12, 12 * 15500),         # paid by an authority
])
def test_every_rent_reaches_its_own_lease(demo, lease_key, months, advance_cents):
    """The rents of 2025 are booked to the right lease, month by month and each in one line - also for
    the tenant who has a second lease (the garage) and for the one whose rent is paid by somebody else.
    What of them was advance payment is worked out from the lease."""
    db, stats = demo
    lease_id = stats['ids'][lease_key]
    rows = db.q("SELECT substr(b.PeriodFrom, 1, 7) AS Month, COUNT(*) AS N, GROUP_CONCAT(DISTINCT c.Code) AS Codes "
                "FROM Bookings b JOIN CostTypes c ON c.ID = b.CostTypeID WHERE b.LeaseID = ? AND c.CostGroup IN "
                "('rent', 'advance') AND b.PeriodFrom BETWEEN '2025-01-01' AND '2025-12-31' GROUP BY Month", (lease_id,))
    assert len(rows) == months
    assert {r['Codes'] for r in rows} == {'MIETE'}
    assert leases.paid_advances(db, leases.get(db, lease_id), '2025-01-01', '2025-12-31') == advance_cents


def test_the_garage_lease_gets_only_the_garage_rent(demo):
    """Two leases of one tenant: the garage lease holds twelve payments of 45 euros and nothing else."""
    db, stats = demo
    rows = db.q('SELECT c.Code, COUNT(*) AS N, SUM(b.AmountCents) AS Total FROM Bookings b JOIN CostTypes c '
                "ON c.ID = b.CostTypeID WHERE b.LeaseID = ? AND b.BookingDate <= '2025-12-31' GROUP BY c.Code",
                (stats['ids']['L-garage'],))
    assert [(r['Code'], r['N'], r['Total']) for r in rows] == [('MIETE', 12, 12 * 4500)]


def test_the_short_payment_shows_in_the_tenant_account(demo):
    """April is 60 euros short, and the 60 that come on top of the rent in May are for April: the year is even."""
    db, stats = demo
    lease = stats['ids']['L-nowak']
    account = {row['Month']: row['DiffCents'] for row in leases.account(db, leases.get(db, lease), 2025)}
    assert set(account.values()) == {0} and len(account) == 12
    april = db.q("SELECT BookingDate, AmountCents FROM Bookings WHERE LeaseID = ? AND PeriodFrom = '2025-04-01' ORDER BY ID", (lease,))
    assert [(row['BookingDate'][:7], row['AmountCents']) for row in april] == [('2025-04', 80000), ('2025-05', 6000)]


def test_a_payer_with_another_name_is_learned_as_a_rule(demo):
    """The authority that pays a tenant's rent becomes a rule for that lease, not a bank account of the tenant."""
    db, stats = demo
    rule = db.one('SELECT * FROM BookingRules WHERE MatchIBAN = ?', (seed.IBANS['jobcenter'],))
    assert rule is not None and rule['LeaseID'] == stats['ids']['L-schulze']
    assert db.one('SELECT 1 FROM ContactBankAccounts WHERE IBAN = ?', (seed.IBANS['jobcenter'],)) is None


def test_one_supplier_two_cost_types_are_told_apart(demo):
    """Water and electricity come from the same account and still end up in their own cost types."""
    db, _ = demo
    rows = db.q("SELECT c.Code, COUNT(*) AS N FROM Bookings b JOIN CostTypes c ON c.ID = b.CostTypeID "
                'JOIN BankTransactions t ON t.ID = b.TransactionID WHERE t.CounterpartyIBAN = ? GROUP BY c.Code',
                (seed.IBANS['stadtwerke'],))
    assert {r['Code']: r['N'] for r in rows} == {'WASSER': 12, 'ALLGEMEINSTROM': 12}


def test_receipts_are_read_and_attached(demo):
    """Every receipt of 2025 is attached to its bank movements: those paid in one sum by their suggestion, the two notices
    paid in parts by what fits them - and that adds up to their amount."""
    db, stats = demo
    attached = {r['InvoiceNumber']: (r['N'], -r['Paid'] == r['AmountCents']) for r in db.q(
        'SELECT d.InvoiceNumber, d.AmountCents, COUNT(*) AS N, SUM(t.AmountCents) AS Paid FROM Documents d JOIN DocumentLinks l '
        "ON l.DocumentID = d.ID AND l.EntityType = 'Transaction' JOIN BankTransactions t ON t.ID = l.EntityID GROUP BY d.ID")}
    once = dict.fromkeys(('2025-041', '2025-102', '2025-1187', '20250611', '77-123456'), (1, True))
    assert attached == {**once, '50123456789': (4, True), '7700815': (2, True)} and stats['linked_parts'] == 6
    waiting = db.q(f'SELECT d.DocumentDate FROM Documents d WHERE {files.UNPAID}')
    assert len(waiting) == 3 and all(r['DocumentDate'] > '2026' for r in waiting), 'the open year only'
    repair = db.one("SELECT d.*, p.Abbreviation FROM Documents d JOIN Properties p ON p.ID = d.PropertyID "
                    "WHERE d.InvoiceNumber = '20250611'")
    assert (repair['AmountCents'], repair['LaborCents'], repair['Abbreviation']) == (41200, 24500, 'Linden12-WE3')


def test_the_water_bill_of_2026_is_recognised_for_2025(demo):
    """A bill that arrives the year after carries the period it is for and the right cost type."""
    db, _ = demo
    bill = db.one("SELECT d.*, c.Code FROM Documents d JOIN CostTypes c ON c.ID = d.CostTypeID WHERE d.InvoiceNumber = '26-0004471'")
    assert (bill['AmountCents'], bill['PeriodFrom'], bill['PeriodTo'], bill['Code']) == (9635, '2025-01-01', '2025-12-31', 'WASSER')
    tx = db.one("SELECT * FROM BankTransactions WHERE Purpose LIKE 'Jahresabrechnung Wasser%'")
    best = suggest.suggest(db, dict(tx))[0]
    assert best.document_id == bill['ID'] and best.safe
    assert best.lines[0]['PeriodFrom'] == '2025-01-01'


def test_settlement_distributes_every_cent(demo):
    """The statement of 2025 distributes exactly what was booked, to tenants and to the vacancy."""
    db, stats = demo
    computed = settlement.compute(db, stats['settlement_id'])
    assert computed['warnings'] == []
    assert computed['total_cents'] == sum(r['cost_cents'] for r in computed['rows'])
    by_label = {item['CostTypeName']: item['AmountCents'] for item in computed['items']}
    assert by_label['Grundsteuer'] == 4 * 18650
    assert by_label['Wasserversorgung'] == 12 * 14800
    assert by_label['Sach- und Haftpflichtversicherung'] == 84230 + 9680
    assert 'Instandhaltung / Reparatur' not in by_label          # a repair is not an operating cost


def test_settlement_handles_change_of_tenants_and_vacancy(demo):
    """Flat 2: 181 days the old tenants, 31 days vacant (the owner's share), 153 days the new tenant."""
    db, stats = demo
    computed = settlement.compute(db, stats['settlement_id'])
    flat = [(r['slot'].days, bool(r['lease'])) for r in computed['rows'] if r['unit']['Abbreviation'] == 'Linden12-WE2']
    assert flat == [(181, True), (31, False), (153, True)]
    assert computed['vacancy_cents'] > 0
    # property tax by living area: the three occupancies of flat 2 together carry 78 of 273 square metres
    tax = sum(line['share'].cents for r in computed['rows'] if r['unit']['Abbreviation'] == 'Linden12-WE2'
              for line in r['lines'] if line['item']['CostTypeName'] == 'Grundsteuer')
    assert abs(tax - round(74600 * 78 / 273)) <= 1


def test_water_follows_the_meters_through_the_change_of_tenants(demo):
    """Water by consumption: the reading at the move-out gives the old tenants what they used, and the
    rest of the year is shared by the vacancy and the new tenant."""
    db, stats = demo
    computed = settlement.compute(db, stats['settlement_id'])
    used = {}
    for row in computed['rows']:
        for line in row['lines']:
            if line['item']['CostTypeName'] == 'Wasserversorgung':
                used[(row['unit']['Abbreviation'], row['slot'].days)] = float(line['share'].own_basis)
    assert used[('Linden12-WE2', 181)] == pytest.approx(41.4, abs=0.3)       # 688.0 -> 729.4 at the move-out
    assert used[('Linden12-WE2', 31)] + used[('Linden12-WE2', 153)] == pytest.approx(31.8, abs=0.3)
    assert used[('Linden12-WE1', 365)] == pytest.approx(43.6, abs=0.01)
    assert sum(used.values()) == pytest.approx(272.8, abs=0.01)


def test_finalizing_files_one_letter_per_tenant(demo, tmp_path):
    """Finalising writes a PDF per lease with costs, files it at the lease, and locks the statement."""
    import pdfplumber
    db, stats = demo
    sid = settlement.create(db, stats['ids']['Linden12'], '2025-01-01', '2025-12-31', title='Probe 2025')
    computed = settlement.finalize(db, sid, today='2026-11-30')
    results = settlement.results(db, sid)
    letters = [r for r in results if r['DocumentID']]
    assert len(letters) == 5                                     # five leases with costs; the garage gets none
    berger = next(r for r in results if r['LeaseID'] == stats['ids']['L-berger'])
    row = next(r for r in computed['rows'] if r['lease'] and r['lease']['ID'] == stats['ids']['L-berger'])
    assert berger['BalanceCents'] == row['cost_cents'] - 12 * 17000
    doc = db.get('Documents', berger['DocumentID'])
    assert doc['FileName'].startswith('20261130 - Linden12-WE1 - ')
    with pdfplumber.open(io.BytesIO(files.path_of(db, 'Documents', doc).read_bytes())) as pdf:
        text = '\n'.join(page.extract_text() for page in pdf.pages)
    assert 'Sehr geehrte Frau Berger,' in text
    assert money.fmt(row['cost_cents']) in text and money.fmt(abs(berger['BalanceCents'])) in text
    with pytest.raises(Exception):
        settlement.rebuild_items(db, sid)                        # a final statement is locked
    settlement.reopen(db, sid)
    assert db.get('Documents', berger['DocumentID']) is None     # the letters go when it is reopened
    settlement.delete(db, sid)


def test_file_names_follow_date_owner_and_id(demo):
    """Documents and pictures are named by their date, the property they belong to and their ID."""
    db, _ = demo
    for row in db.q('SELECT ID, FileName, DocumentDate FROM Documents'):
        assert row['FileName'].startswith(row['DocumentDate'].replace('-', '') + ' - ')
        assert row['FileName'].rsplit('.', 1)[0].endswith(f" - {row['ID']}")
    picture = db.one("SELECT * FROM Pictures WHERE PictureType = 'main' ORDER BY ID LIMIT 1")
    if picture is not None:                                      # only with Pillow installed
        assert ' - Linden12 - ' in picture['FileName']
