# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The demo walk-through: what a user would do with the demo data, done by the code.

``build`` fills an empty client database the way the app itself would be used:

1. master data (``seed.master_data``),
2. two bank statement files (camt.053) for 2025 and 2026, read by the importer,
3. receipts as PDF, stored and read by the recognition,
4. the year **2025 booked through**: every bank movement, oldest first. What a suggestion
   marks as safe is booked as it is; where the best suggestion is right but not yet safe it is
   confirmed, as a user would with one click; where no suggestion fits, the movement is booked
   by hand. Each booking teaches the next suggestion. The two notices that are paid in parts are
   put to their payments afterwards, all that fit in one go,
5. the year **2026 left open**, so that the suggestions can be tried in the app,
6. an operating cost statement 2025 for the apartment house, as a draft.

The result carries counts for every step. The tests check them, and ``python -m uimmo.demo``
prints them: they are the honest measure of how far the suggestions carry.
"""
from .. import banking, files, importers, receipts, suggest
from ..billing import settlement
from ..util import fold
from . import papers, seed

BOOKED_UNTIL = '2025-12-31'
TODAY = '2026-12-01'                    # the day the demo was "written"; used for upload dates only


def expected_for(tx) -> tuple:
    """``(cost type code, property key)`` a careful person would choose for an expense, or None for
    everything that belongs to a lease."""
    text = fold(f"{tx['CounterpartyName']} {tx['Purpose']}")
    for words, code, prop in seed.EXPECTED:
        if words in text:
            return code, prop
    return None


def expected_lease(tx, ids):
    """ID of the lease a payment of rent belongs to, or None."""
    text = fold(f"{tx['CounterpartyName']} {tx['Purpose']}")
    for words, key in seed.EXPECTED_LEASES:
        if words in text:
            return ids[key]
    return None


def is_right(suggestion, tx, ids, code_of) -> bool:
    """Does a suggestion say what a careful person would book?"""
    expected = expected_for(tx)
    if expected is None:
        lease_id = expected_lease(tx, ids)
        return suggestion.kind == 'lease' and all(line['LeaseID'] == lease_id for line in suggestion.lines)
    line = suggestion.lines[0]
    return (suggestion.kind != 'lease' and len(suggestion.lines) == 1 and code_of.get(line['CostTypeID']) == expected[0]
            and line['PropertyID'] == (ids[expected[1]] if expected[1] else None))


def _import_statements(db, ids, stats) -> None:
    rows = seed.movements()
    opening = seed.OPENING_BALANCE_CENTS
    for year in (2025, 2026):
        part = [r for r in rows if r['BookingDate'].startswith(str(year))]
        data = papers.camt_statement(part, seed.OWN_IBAN, opening, f'DEMO{year}')
        opening += sum(r['AmountCents'] for r in part)
        for statement in importers.parse_upload(f'Kontoauszug {year}.xml', data):
            account = banking.account_by_iban(db, statement.iban)
            result = banking.import_rows(db, account['ID'], statement.rows, f'Kontoauszug {year}.xml', statement.format)
            stats['imported'] += result['New']
            stats['import_warnings'] += len(statement.warnings)


def _store_receipts(db, items, stats) -> list:
    stored = []
    for name, data in items:
        document_id, _ = files.store(db, 'Documents', name, data, today=TODAY)
        reading = receipts.read_document(db, document_id, trusted=True)      # receipts the demo wrote itself
        stats['receipts'] += 1
        stats['receipt_fields'] += len(reading['fields'])
        stored.append(document_id)
    return stored


def _confirm_receipts(db, document_ids) -> None:
    """What the user does after a look at a read receipt: confirm it, which links it to its property."""
    for document_id in document_ids:
        doc = db.get('Documents', document_id)
        with db.tx():
            db.update('Documents', document_id, {'Status': 'confirmed'})
            if doc['PropertyID']:
                files.add_link(db, 'Documents', document_id, 'Property', doc['PropertyID'])


def _book_year(db, ids, stats) -> None:
    cost_id = {r['Code']: r['ID'] for r in db.q('SELECT ID, Code FROM CostTypes')}
    code_of = {v: k for k, v in cost_id.items()}
    rows = banking.transactions(db, status='open', period=('2025-01-01', BOOKED_UNTIL))
    for tx in reversed(rows):                                   # oldest first
        found = suggest.suggest(db, tx)
        best = found[0] if found else None
        expected = expected_for(tx)
        if best is not None and best.safe and not is_right(best, tx, ids, code_of):
            stats['safe_but_wrong'] += 1
        if best is not None and best.safe and is_right(best, tx, ids, code_of):
            banking.book(db, tx['ID'], best.lines, source='suggestion', document_id=best.document_id)
            stats['booked_safe'] += 1
            continue
        chosen = next((s for s in found if is_right(s, tx, ids, code_of)), None)
        if chosen is not None:                                  # the user clicks the suggestion that is right
            banking.book(db, tx['ID'], chosen.lines, source='manual', document_id=chosen.document_id)
            stats['booked_confirmed'] += 1
        elif expected is not None:
            banking.book(db, tx['ID'], [{
                'AmountCents': tx['AmountCents'], 'CostTypeID': cost_id[expected[0]],
                'PropertyID': ids[expected[1]] if expected[1] else None, 'Text': tx['Purpose'][:120]}], source='manual')
            stats['booked_by_hand'] += 1
        else:
            stats['left_open'] += 1


def _link_parts(db, document_ids, stats) -> None:
    """Put what was not paid in one sum to its payments: the tax in quarters, the refuse collection in halves."""
    for document_id in document_ids:
        doc = db.get('Documents', document_id)
        fitting = [] if receipts.payments_of(db, document_id) else list(receipts.movements_for(db, doc))
        if fitting:
            stats['linked_parts'] += receipts.attach(db, document_id, fitting)['Linked']


def _measure_open(db, ids, stats) -> None:
    """How good are the suggestions for 2026, now that 2025 is booked? Nothing is booked here."""
    code_of = {r['ID']: r['Code'] for r in db.q('SELECT ID, Code FROM CostTypes')}
    ctx = suggest.Context(db)
    for tx in banking.transactions(db, status='open', period=('2026-01-01', '2026-12-31')):
        stats['open_2026'] += 1
        found = suggest.suggest(db, tx, ctx)
        if not found:
            stats['open_without_suggestion'] += 1
            continue
        best = found[0]
        right = is_right(best, tx, ids, code_of)
        if best.safe and right:
            stats['open_safe_right'] += 1
        elif best.safe:
            stats['open_safe_wrong'] += 1
        elif right:
            stats['open_right_unsafe'] += 1
        else:
            stats['open_wrong'] += 1


def build(db) -> dict:
    """Fill an empty client database with the demo and return the counts of every step."""
    stats = dict.fromkeys(('imported', 'import_warnings', 'receipts', 'receipt_fields', 'booked_safe',
                           'booked_confirmed', 'booked_by_hand', 'safe_but_wrong', 'left_open', 'open_2026',
                           'open_without_suggestion', 'open_safe_right', 'open_safe_wrong', 'open_right_unsafe',
                           'open_wrong', 'pictures', 'linked_parts'), 0)
    ids = seed.master_data(db)
    _import_statements(db, ids, stats)

    name, data = papers.lease_paper()
    files.store(db, 'Documents', name, data, links=[('Lease', ids['L-berger'])],
                values={'DocumentTypes': 'lease', 'Description': 'Mietvertrag Berger, Wohnung 1', 'Status': 'confirmed'},
                today=TODAY)
    for name, data, prop, kind, description in papers.pictures():
        files.store(db, 'Pictures', name, data, links=[('Property', ids[prop])],
                    values={'PictureType': kind, 'Description': description}, today=TODAY)
        stats['pictures'] += 1

    of_2025 = _store_receipts(db, papers.receipts_2025(), stats)
    _confirm_receipts(db, of_2025)
    _book_year(db, ids, stats)
    _link_parts(db, of_2025, stats)
    _store_receipts(db, papers.receipts_2026(), stats)          # read, but not confirmed
    _measure_open(db, ids, stats)

    stats['settlement_id'] = settlement.create(db, ids['Linden12'], '2025-01-01', '2025-12-31')
    stats['ids'] = ids
    return stats


def report(stats: dict) -> str:
    """The counts of ``build`` as German text."""
    booked = stats['booked_safe'] + stats['booked_confirmed'] + stats['booked_by_hand']
    return '\n'.join((
        f"Kontobewegungen importiert: {stats['imported']} (Hinweise der Importer: {stats['import_warnings']})",
        f"Dokumente abgelegt und gelesen: {stats['receipts']} (zusammen {stats['receipt_fields']} erkannte Felder)",
        f"Bilder abgelegt: {stats['pictures']}",
        f"2025 gebucht: {booked} Bewegungen",
        f"  davon sicherer Vorschlag, ohne Nachsehen gebucht: {stats['booked_safe']}",
        f"  davon richtiger Vorschlag, per Klick bestätigt:   {stats['booked_confirmed']}",
        f"  davon von Hand gebucht:                            {stats['booked_by_hand']}",
        f"  sicherer Vorschlag, der falsch gewesen wäre:       {stats['safe_but_wrong']}",
        f"  nicht gebucht:                                     {stats['left_open']}",
        f"  Teilzahlungen ihren Bescheiden zugeordnet:         {stats['linked_parts']}",
        f"2026 offen gelassen: {stats['open_2026']} Bewegungen",
        f"  mit sicherem und richtigem Vorschlag: {stats['open_safe_right']}",
        f"  mit richtigem, noch nicht sicherem Vorschlag: {stats['open_right_unsafe']}",
        f"  mit sicherem, aber falschem Vorschlag: {stats['open_safe_wrong']}",
        f"  mit falschem Vorschlag: {stats['open_wrong']}, ohne Vorschlag: {stats['open_without_suggestion']}",
        'Nebenkostenabrechnung 2025 für Linden12 als Entwurf angelegt.',
    ))
