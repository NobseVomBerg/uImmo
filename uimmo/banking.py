# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Bank accounts, imported bank transactions and the bookings made from them.

Two things are kept apart on purpose:

* a **bank transaction** is a line of a statement, stored as the bank sent it and never edited;
* a **booking** says what (part of) a transaction was for: a cost type, a property, a lease,
  the period it belongs to. One transaction has as many bookings as it takes - a rent payment
  is cold rent plus advance payments.

A transaction is ``booked`` when its bookings add up to its amount, ``ignored`` when the user
decided it is none of the client's business, and ``open`` otherwise. Bookings without a
transaction (``TransactionID`` NULL) are manual entries, for example cash payments.
"""
import datetime
import hashlib
import sqlite3

from . import contacts, files, lease_of, money
from .choices import ACCOUNT_TYPES, LINK_TARGETS
from .errors import NotFound, ValidationError
from .util import clean_iban, days_inclusive, fold, keyword_count, matching, natural, squeeze, to_date, tokens, valid_iban

TX_FIELDS = ('BookingDate', 'ValueDate', 'AmountCents', 'CounterpartyName', 'CounterpartyIBAN', 'Purpose',
             'EndToEndID', 'MandateRef', 'CreditorID', 'BankRef')
LINE_FIELDS = ('AmountCents', 'CostTypeID', 'PropertyID', 'LeaseID', 'NoLease', 'ContactID', 'Text', 'PeriodFrom', 'PeriodTo',
               'LaborCents', 'VatCents')
MAX_LINES = 40


# ── accounts ─────────────────────────────────────────────────────────────────

def accounts(db, active_only: bool = False) -> list:
    rows = [dict(r) for r in db.q(
        'SELECT a.*, a.OpeningBalanceCents + COALESCE((SELECT SUM(AmountCents) FROM BankTransactions t '
        'WHERE t.BankAccountID = a.ID), 0) AS BalanceCents, '
        "(SELECT COUNT(*) FROM BankTransactions t WHERE t.BankAccountID = a.ID AND t.Status = 'open') AS OpenCount "
        'FROM BankAccounts a ORDER BY a.Name COLLATE NOCASE')]
    return [r for r in rows if r['IsActive']] if active_only else rows


def account_options(db) -> list:
    return [(a['ID'], a['Name']) for a in accounts(db)]


def get_account(db, account_id) -> dict:
    row = db.get('BankAccounts', account_id)
    if row is None:
        raise NotFound('account')
    return dict(row)


def account_by_iban(db, iban):
    iban = clean_iban(iban)
    row = db.one('SELECT * FROM BankAccounts WHERE IBAN = ? AND IBAN <> ?', (iban, '')) if iban else None
    return dict(row) if row else None


def own_ibans(db) -> set:
    return {r['IBAN'] for r in db.q("SELECT IBAN FROM BankAccounts WHERE IBAN <> ''")}


def save_account(db, account_id, values: dict) -> int:
    values['Name'] = ' '.join((values.get('Name') or '').split())
    if not values['Name']:
        raise ValidationError('Das Konto braucht einen Namen.', 'Name')
    if values.get('AccountType') not in ACCOUNT_TYPES:
        raise ValidationError('Bitte eine Kontoart wählen.', 'AccountType')
    values['IBAN'] = clean_iban(values.get('IBAN'))
    if values['IBAN']:
        if not valid_iban(values['IBAN']):
            raise ValidationError('Das ist keine gültige IBAN.', 'IBAN')
        if db.one('SELECT 1 FROM BankAccounts WHERE IBAN = ? AND ID IS NOT ?', (values['IBAN'], account_id)):
            raise ValidationError('Ein Konto mit dieser IBAN gibt es schon.', 'IBAN')
    with db.tx():
        if account_id is None:
            account_id = db.insert('BankAccounts', values)
            db.log('insert', 'BankAccounts', account_id, values['Name'])
        else:
            get_account(db, account_id)
            db.update('BankAccounts', account_id, values)
            db.log('update', 'BankAccounts', account_id, values['Name'])
    return account_id


def delete_account(db, account_id) -> None:
    account = get_account(db, account_id)
    try:
        with db.tx():
            db.delete('BankAccounts', account_id)
            db.log('delete', 'BankAccounts', account_id, account['Name'])
    except sqlite3.IntegrityError:
        raise ValidationError('Das Konto hat Kontobewegungen und kann nicht gelöscht werden. '
                              'Es lässt sich auf „inaktiv“ setzen.') from None


def account_links(db, account_id) -> list:
    """What an account is linked to: ``[{EntityType, EntityID, Label}]``."""
    out = []
    for row in db.q('SELECT EntityType, EntityID FROM BankAccountLinks WHERE BankAccountID = ? ORDER BY EntityType, EntityID',
                    (account_id,)):
        out.append({'EntityType': row['EntityType'], 'EntityID': row['EntityID'],
                    'Label': entity_label(db, row['EntityType'], row['EntityID'])})
    return out


def accounts_of(db, entity_type: str, entity_id: int) -> list:
    return [dict(r) for r in db.q(
        'SELECT a.* FROM BankAccounts a JOIN BankAccountLinks l ON l.BankAccountID = a.ID '
        'WHERE l.EntityType = ? AND l.EntityID = ? ORDER BY a.Name', (entity_type, entity_id))]


def link_account(db, account_id, entity_type, entity_id, on: bool = True) -> None:
    if entity_type not in ('Property', 'Contact'):
        raise ValidationError('Ein Konto lässt sich nur mit Objekten und Kontakten verknüpfen.')
    get_account(db, account_id)
    if on:
        if db.get(LINK_TARGETS[entity_type][0], entity_id) is None:
            raise ValidationError('Das Ziel der Verknüpfung gibt es nicht.')
        db.execute('INSERT OR IGNORE INTO BankAccountLinks (BankAccountID, EntityType, EntityID) VALUES (?, ?, ?)',
                   (account_id, entity_type, entity_id))
    else:
        db.execute('DELETE FROM BankAccountLinks WHERE BankAccountID = ? AND EntityType = ? AND EntityID = ?',
                   (account_id, entity_type, entity_id))


def entity_label(db, entity_type: str, entity_id) -> str:
    """Short text for the target of a link; '?' when it is gone."""
    from . import leases, properties            # local: these modules do not import banking
    table = LINK_TARGETS.get(entity_type, ('',))[0]
    row = db.get(table, entity_id) if table else None
    if row is None:
        return '?'
    if entity_type == 'Property':
        return properties.label(row)
    if entity_type == 'Contact':
        return contacts.display_name(row)
    if entity_type == 'Lease':
        return leases.label(db, row)
    if entity_type == 'Transaction':
        return f"{to_date(row['BookingDate']).strftime('%d.%m.%Y')} {money.fmt(row['AmountCents'])} {row['CounterpartyName']}".strip()
    if entity_type == 'Booking':
        return f"{to_date(row['BookingDate']).strftime('%d.%m.%Y')} {money.fmt(row['AmountCents'])} {row['Text']}".strip()
    if entity_type == 'Settlement':
        return row['Title']
    return '?'


# ── import ───────────────────────────────────────────────────────────────────

def dedup_keys(account_id: int, rows: list) -> list:
    """One key per row. Rows that are identical within a file are numbered, so two equal
    payments on one day stay two - and importing the same file again finds both."""
    seen = {}
    keys = []
    for row in rows:
        base = '|'.join((str(account_id), row['BookingDate'], str(row['AmountCents']),
                         clean_iban(row.get('CounterpartyIBAN')), squeeze(row.get('Purpose'))))
        seen[base] = seen.get(base, 0) + 1
        keys.append(hashlib.sha256(f'{base}|{seen[base]}'.encode('utf-8')).hexdigest())
    return keys


def preview_import(db, account_id: int, rows: list) -> list:
    """Rows of a parsed statement with ``DedupKey``, ``IsDuplicate`` (already imported) and
    ``IsSuspect`` (same day and amount exist on the account, but the text differs)."""
    out = []
    for row, key in zip(rows, dedup_keys(account_id, rows)):
        duplicate = db.one('SELECT 1 FROM BankTransactions WHERE DedupKey = ?', (key,)) is not None
        suspect = not duplicate and db.one(
            'SELECT 1 FROM BankTransactions WHERE BankAccountID = ? AND BookingDate = ? AND AmountCents = ?',
            (account_id, row['BookingDate'], row['AmountCents'])) is not None
        out.append({**row, 'DedupKey': key, 'IsDuplicate': duplicate, 'IsSuspect': suspect})
    return out


def import_rows(db, account_id: int, rows: list, file_name: str = '', fmt: str = '') -> dict:
    """Store the rows of a statement that are not on the account yet. One transaction."""
    get_account(db, account_id)
    for row in rows:
        if to_date(row.get('BookingDate')) is None or not isinstance(row.get('AmountCents'), int):
            raise ValidationError('Der Auszug enthält eine Zeile ohne lesbares Datum oder ohne Betrag.')
    checked = preview_import(db, account_id, rows)
    new = [r for r in checked if not r['IsDuplicate']]
    with db.tx():
        import_id = db.insert('Imports', {
            'BankAccountID': account_id, 'FileName': file_name[:200], 'Format': fmt, 'ImportedAt': _now(),
            'ImportedBy': db.user_name, 'RowCount': len(new), 'DuplicateCount': len(checked) - len(new)})
        for row in new:
            values = {name: row.get(name) or ('' if name not in ('ValueDate', 'AmountCents') else row.get(name))
                      for name in TX_FIELDS}
            values['AmountCents'] = row['AmountCents']
            values['ValueDate'] = row.get('ValueDate') or None
            values['CounterpartyIBAN'] = clean_iban(values['CounterpartyIBAN'])
            db.insert('BankTransactions', {**values, 'BankAccountID': account_id, 'ImportID': import_id,
                                           'DedupKey': row['DedupKey']})
        db.log('import', 'BankTransactions', import_id, f'{len(new)} neu, {len(checked) - len(new)} doppelt')
    return {'ImportID': import_id, 'New': len(new), 'Duplicates': len(checked) - len(new)}


def _now() -> str:
    from .util import now
    return now()


# ── transactions ─────────────────────────────────────────────────────────────

def get_transaction(db, tx_id) -> dict:
    row = db.one('SELECT t.*, a.Name AS AccountName FROM BankTransactions t JOIN BankAccounts a ON a.ID = t.BankAccountID '
                 'WHERE t.ID = ?', (tx_id,))
    if row is None:
        raise NotFound('transaction')
    return dict(row)


def ticked(db, tx_ids) -> list:
    """The bank transactions a user has ticked in a list, each once, the oldest first."""
    rows = [db.get('BankTransactions', tx_id) for tx_id in dict.fromkeys(tx_ids)]
    if not rows:
        raise ValidationError('Bitte mindestens eine Kontobewegung ankreuzen.')
    if None in rows:
        raise ValidationError('Eine der Kontobewegungen gibt es nicht mehr. Bitte die Liste neu laden.')
    return sorted(map(dict, rows), key=lambda tx: (tx['BookingDate'], tx['ID']))


def transactions(db, account_id=None, status: str = '', period=None, property_ids=None, search: str = '',
                 limit: int = None) -> list:
    """Bank transactions, newest first. A property filter keeps the transactions booked to one
    of the properties and every open one (an open transaction belongs to no property yet)."""
    where, params = [], []
    if account_id:
        where.append('t.BankAccountID = ?')
        params.append(account_id)
    if status:
        where.append('t.Status = ?')
        params.append(status)
    if period:
        where.append('t.BookingDate BETWEEN ? AND ?')
        params.extend(period)
    if property_ids is not None:
        marks = ', '.join('?' for _ in property_ids)
        where.append(f"(t.Status = 'open' OR EXISTS (SELECT 1 FROM Bookings b WHERE b.TransactionID = t.ID "
                     f"AND b.PropertyID IN ({marks})))")
        params.extend(property_ids)
    sql = ('SELECT t.*, a.Name AS AccountName, '
           "(SELECT group_concat(DISTINCT c.Name) FROM Bookings b JOIN CostTypes c ON c.ID = b.CostTypeID "
           ' WHERE b.TransactionID = t.ID) AS CostTypes, '
           '(SELECT group_concat(DISTINCT p.Abbreviation) FROM Bookings b JOIN Properties p ON p.ID = b.PropertyID '
           ' WHERE b.TransactionID = t.ID) AS Places, '
           "(SELECT COUNT(*) FROM DocumentLinks l WHERE l.EntityType = 'Transaction' AND l.EntityID = t.ID) AS DocumentCount "
           'FROM BankTransactions t JOIN BankAccounts a ON a.ID = t.BankAccountID '
           + ('WHERE ' + ' AND '.join(where) if where else '') + ' ORDER BY t.BookingDate DESC, t.ID DESC')
    rows = [dict(r) for r in db.q(sql, params)]
    if search:
        rows = matching(rows, search, lambda r: f"{r['CounterpartyName']} {r['Purpose']} {r['CounterpartyIBAN']} "
                                                f"{money.fmt(r['AmountCents'], False)} {money.form_value(r['AmountCents'])} "
                                                f"{r['CostTypes'] or ''} {r['Places'] or ''}")
    return rows[:limit]


def cost_types(db, allocatable: bool = False) -> list:
    """The kinds of cost there are to choose from, by their names. (Statements and overviews have an order of their own.)"""
    rows = db.q('SELECT * FROM CostTypes WHERE IsActive = 1' + (' AND IsAllocatable = 1' if allocatable else ''))
    return sorted(map(dict, rows), key=lambda row: natural(row['Name']))


def same_payee(db, tx) -> dict:
    """How the other payments from and to the other side of a bank transaction stand: ``{names of the kinds of cost, or the
    status: count}``. The other side is its account or, without one, its name."""
    column = 'CounterpartyIBAN' if tx['CounterpartyIBAN'] else 'CounterpartyName'
    if not tx[column]:
        return {}
    out = {}
    for row in db.q("SELECT Status, (SELECT group_concat(Name, ' + ') FROM (SELECT DISTINCT c.Name FROM Bookings b JOIN CostTypes c "
                    f'ON c.ID = b.CostTypeID WHERE b.TransactionID = t.ID ORDER BY b.ID)) AS Kinds FROM BankTransactions t WHERE {column} = ? '
                    "AND ID <> ?" + ("" if column == 'CounterpartyIBAN' else " AND CounterpartyIBAN = ''"), (tx[column], tx['ID'])):
        said = row['Kinds'] or row['Status']
        out[said] = out.get(said, 0) + 1
    return out


_BOOKING = ('SELECT b.*, c.Name AS CostTypeName, c.Code AS CostTypeCode, p.Abbreviation FROM Bookings b '
            'JOIN CostTypes c ON c.ID = b.CostTypeID LEFT JOIN Properties p ON p.ID = b.PropertyID ')


def bookings_of(db, tx_id) -> list:
    return [dict(r) for r in db.q(f'{_BOOKING}WHERE b.TransactionID = ? ORDER BY b.ID', (tx_id,))]


def _checked_lines(db, lines: list, default_date: str, tx=None, ask: bool = True) -> list:
    """The rows to store. What only a tenant pays gets its lease, if the line names none (:mod:`uimmo.lease_of`), and a rent its month;
    which lease, if there are several, the user is asked, unless ``ask`` is False: then it stays without. ``NoLease``: the user says
    there is none."""
    if not lines:
        raise ValidationError('Eine Buchung braucht mindestens eine Zeile.')
    if len(lines) > MAX_LINES:
        raise ValidationError(f'Mehr als {MAX_LINES} Zeilen je Buchung sind nicht vorgesehen.')
    out, tenancies = [], None
    for number, line in enumerate(lines, 1):
        row = {name: line.get(name) for name in LINE_FIELDS}
        if not isinstance(row['AmountCents'], int) or row['AmountCents'] == 0:
            raise ValidationError(f'Zeile {number}: Der Betrag fehlt.')
        cost_type = db.get('CostTypes', row['CostTypeID'])
        if cost_type is None:
            raise ValidationError(f'Zeile {number}: Bitte eine Kostenart wählen.')
        if row['LeaseID']:
            lease = db.get('Leases', row['LeaseID'])
            if lease is None:
                raise ValidationError(f'Zeile {number}: Der Mietvertrag existiert nicht.')
            row['PropertyID'] = row['PropertyID'] or lease['PropertyID']
        else:
            row['LeaseID'] = None
        if row['PropertyID'] and db.get('Properties', row['PropertyID']) is None:
            raise ValidationError(f'Zeile {number}: Das Objekt existiert nicht.')
        row['PropertyID'] = row['PropertyID'] or None
        if row['ContactID'] and db.get('Contacts', row['ContactID']) is None:
            row['ContactID'] = None
        row['ContactID'] = row['ContactID'] or None
        row['PeriodFrom'] = row['PeriodFrom'] or None
        row['PeriodTo'] = row['PeriodTo'] or None
        if row['PeriodFrom'] and row['PeriodTo'] and row['PeriodTo'] < row['PeriodFrom']:
            raise ValidationError(f'Zeile {number}: Der Zeitraum endet vor seinem Beginn.')
        if row['PeriodTo'] and not row['PeriodFrom']:
            raise ValidationError(f'Zeile {number}: Dem Zeitraum fehlt der Beginn.')
        of_tenants = cost_type['Code'] in lease_of.TENANCY
        row['NoLease'] = int(bool(row['NoLease']) and of_tenants and not row['LeaseID'])
        if of_tenants and not row['NoLease'] and (not row['LeaseID'] or len(lines) == 1 and not row['PeriodFrom']):
            tenancies = tenancies or lease_of.Tenancies(db)
            try:
                row.update(tenancies.settle(cost_type['Code'], row, default_date, tx))
            except lease_of.Unclear as error:
                if ask:
                    raise lease_of.Unclear(f'Zeile {number}: {error.message}' if len(lines) > 1 else error.message, error.choice, number) from None
        row['LaborCents'] = row['LaborCents'] or 0
        if row['LaborCents'] < 0 or row['LaborCents'] > abs(row['AmountCents']):
            raise ValidationError(f'Zeile {number}: Der Lohnanteil ist größer als der Betrag.')
        row['VatCents'] = row['VatCents'] or 0
        if row['VatCents'] < 0 or row['VatCents'] > abs(row['AmountCents']):
            raise ValidationError(f'Zeile {number}: Die enthaltene MwSt ist größer als der Betrag.')
        row['Text'] = (row['Text'] or '')[:300]
        row['BookingDate'] = default_date
        out.append(row)
    return out


def book(db, tx_id, lines: list, source: str = 'manual', learn: bool = True, document_id=None, ask: bool = True) -> None:
    """Replace the bookings of a transaction by ``lines``. Their amounts must add up to the
    transaction. ``learn`` remembers the counterparty for the next suggestion, and that what stood
    there before was wrong; ``document_id`` attaches a document to the transaction, beside those it has. A rent that names no
    lease gets the one that is meant; if there are several, :class:`uimmo.lease_of.Unclear` asks, unless ``ask`` is False."""
    tx = get_transaction(db, tx_id)
    rows = _checked_lines(db, lines, tx['BookingDate'], tx, ask)
    total = sum(r['AmountCents'] for r in rows)
    if total != tx['AmountCents']:
        raise ValidationError(f"Die Zeilen ergeben {money.fmt(total)}, die Kontobewegung beträgt "
                              f"{money.fmt(tx['AmountCents'])}.")
    payer, before = contacts.by_iban(db, tx['CounterpartyIBAN']), bookings_of(db, tx_id)
    with db.tx():
        db.execute('DELETE FROM Bookings WHERE TransactionID = ?', (tx_id,))
        for row in rows:
            if payer is not None and not row['ContactID']:
                row['ContactID'] = payer['ID']             # the account says who it was
            db.insert('Bookings', {**row, 'TransactionID': tx_id, 'Source': source, 'CreatedBy': db.user_name})
        db.update('BankTransactions', tx_id, {'Status': 'booked'})
        if document_id:
            files.add_link(db, 'Documents', document_id, 'Transaction', tx_id, rename=False)
        if learn:
            _learn(db, tx, rows, by_hand=source != 'suggestion')
            _unlearn(db, tx, before, rows)
        db.log('book', 'BankTransactions', tx_id, source)


def split_by_year(line: dict) -> list:
    """A booking line whose period crosses the turn of a year as one line for each year; any other line as it is.

    The amount goes by days, which is a proposal: a bill may name the parts itself, and then those are the
    right ones. The labour share and the tax follow the amounts, so no part has more of them than it costs."""
    first, last, amount = to_date(line.get('PeriodFrom')), to_date(line.get('PeriodTo')), line.get('AmountCents')
    if not first or not last or last < first or first.year == last.year or not amount:
        return [line]
    if last.year - first.year >= MAX_LINES:
        raise ValidationError(f'Der Zeitraum ist zu lang: Mehr als {MAX_LINES} Zeilen je Buchung sind nicht vorgesehen.')
    spans = [(max(first, datetime.date(year, 1, 1)), min(last, datetime.date(year, 12, 31)))
             for year in range(first.year, last.year + 1)]
    parts = money.allocate(abs(amount), [days_inclusive(*span) for span in spans])
    labor, vat = (money.allocate(line.get(name) or 0, parts) for name in ('LaborCents', 'VatCents'))
    return [{**line, 'AmountCents': part if amount > 0 else -part, 'LaborCents': share, 'VatCents': tax,
             'PeriodFrom': start.isoformat(), 'PeriodTo': end.isoformat()}
            for (start, end), part, share, tax in zip(spans, parts, labor, vat) if part]


def unbook(db, tx_id) -> None:
    """Remove the bookings of a transaction; it is open again."""
    tx, before = get_transaction(db, tx_id), bookings_of(db, tx_id)
    with db.tx():
        db.execute('DELETE FROM Bookings WHERE TransactionID = ?', (tx_id,))
        db.update('BankTransactions', tx_id, {'Status': 'open'})
        _unlearn(db, tx, before)
        db.log('unbook', 'BankTransactions', tx_id)


def ignore(db, tx_id, note: str = '') -> None:
    tx, before = get_transaction(db, tx_id), bookings_of(db, tx_id)
    with db.tx():
        db.execute('DELETE FROM Bookings WHERE TransactionID = ?', (tx_id,))
        db.update('BankTransactions', tx_id, {'Status': 'ignored', 'Notes': note[:300]})
        _unlearn(db, tx, before)
        db.log('ignore', 'BankTransactions', tx_id)


def delete_import(db, import_id) -> int:
    """Take back an import: its transactions and their bookings. Returns how many went."""
    count = db.val('SELECT COUNT(*) FROM BankTransactions WHERE ImportID = ?', (import_id,))
    with db.tx():
        db.execute("DELETE FROM DocumentLinks WHERE EntityType = 'Transaction' AND EntityID IN "
                   '(SELECT ID FROM BankTransactions WHERE ImportID = ?)', (import_id,))
        db.execute('DELETE FROM BankTransactions WHERE ImportID = ?', (import_id,))
        db.delete('Imports', import_id)
        db.log('delete', 'Imports', import_id, f'{count} Bewegungen')
    return count


def _learn(db, tx: dict, rows: list, by_hand: bool = True) -> None:
    """Remember who a payment came from or went to, so the next one is suggested.

    * A bank account that paid rent for a lease is stored with the tenant whose name - or whose
      former name, a "Suchbegriff" - agrees best with the payer's. If none does, it becomes a rule for
      that lease (an authority or a mother paying for a tenant). So does that of an owner who hands in
      what a tenant gave them, even if they share a first name.
    * A bank account of a supplier is stored with the supplier.
    * A transaction booked in one line becomes a learned rule: this account (or, without an
      IBAN, this name) means this cost type and property.
    """
    iban = clean_iban(tx['CounterpartyIBAN'])
    if not valid_iban(iban):
        iban = ''
    lease_ids = {r['LeaseID'] for r in rows if r['LeaseID'] and not _is_cost(db, r)}         # who is paid for a cost is no tenant
    tenants = _tenants_of_all(db, lease_ids)
    if tenants and iban:
        known = contacts.by_iban(db, iban)
        payer = tokens(tx['CounterpartyName'])
        shared = [len(payer & (tokens(contacts.display_name(tenant)) | tokens(tenant['MatchText']))) for tenant in tenants]
        in_full = any(name <= tokens(tx['CounterpartyName'], 2) for tenant in tenants for name in contacts.full_names(tenant))
        if known is None and max(shared) and (in_full or not contacts.Owners(db).paid(tx)):
            contacts.add_iban(db, tenants[shared.index(max(shared))]['ID'], iban, tx['CounterpartyName'])
        elif known is None or known['ID'] not in {tenant['ID'] for tenant in tenants}:
            for lease_id in sorted(lease_ids):
                row = next(row for row in rows if row['LeaseID'] == lease_id)
                _upsert_rule(db, {'MatchIBAN': iban, 'Direction': 'in' if tx['AmountCents'] > 0 else 'out', 'LeaseID': lease_id}, {
                    'Name': tx['CounterpartyName'][:80], 'CostTypeID': row['CostTypeID'],
                    'PropertyID': row['PropertyID'], 'ContactID': None})
        return
    contact_ids = {r['ContactID'] for r in rows if r['ContactID']}
    if len(contact_ids) == 1 and iban and contacts.by_iban(db, iban) is None:
        contacts.add_iban(db, contact_ids.pop(), iban, tx['CounterpartyName'])
    match = _rule_of(db, tx, rows)
    if match:
        _upsert_rule(db, match, {'Name': (tx['CounterpartyName'] or tx['Purpose'])[:80], 'ContactID': rows[0]['ContactID']}, by_hand)


def _is_cost(db, row) -> bool:
    return db.val('SELECT Kind FROM CostTypes WHERE ID = ?', (row['CostTypeID'],)) == 'expense'


_RULE = ('MatchIBAN', 'MatchName', 'MatchPurpose', 'Direction', 'CostTypeID', 'PropertyID', 'LeaseID')


def _rule_of(db, tx, rows: list) -> dict:
    """The columns that make the learned rule of a payment booked this way, or {}: one that is split or for a lease has none. A
    cost has one, whether it was put to a lease or not: the next one is known by its payee.

    One supplier may bill several kinds of cost from one account (water and electricity), and one authority several
    properties. A learned rule is therefore kept per account, cost type AND property; which of several rules fits a payment
    is decided when suggesting, by the keywords and the property its purpose names (suggest._rule_suggestions)."""
    if len(rows) != 1 or rows[0]['LeaseID'] and not _is_cost(db, rows[0]):
        return {}
    iban, name = clean_iban(tx['CounterpartyIBAN']), fold(tx['CounterpartyName'])
    marks = (iban, '', '') if valid_iban(iban) else ('', name, '') if len(name) >= 4 else \
        ('', '', _keyword_in(db, rows[0]['CostTypeID'], tx['Purpose']))      # the bank's own fees: the keyword is all there is
    said = (*marks, 'in' if tx['AmountCents'] > 0 else 'out', rows[0]['CostTypeID'], rows[0]['PropertyID'], None)
    return dict(zip(_RULE, said)) if any(marks) else {}


def _unlearn(db, tx: dict, before: list, now: list = ()) -> None:
    """What stood on a payment ``before`` was wrong: it is booked otherwise ``now`` or not at all any more.

    The rule learned from it is not to be trusted until somebody confirms it once more: ``HitCount`` 0. It still proposes, but
    is not sure (:func:`uimmo.suggest.suggest`) - however often one click has booked it before, the correction was made by
    hand. When no payment is booked that way any more, it was the mistake and is forgotten.

    Where only the property was wrong, the kind of cost was right for the others as well. The rule stays as it is: that
    there are two properties now, and which of them a payment is for, :mod:`uimmo.payees` sees in the bookings."""
    wrong = _rule_of(db, tx, before)
    if not wrong or now and all(_rule_of(db, tx, [row]) == wrong for row in now):
        return                          # the same as before, if in two lines now: for two years, say
    still, moved = times_booked(db, wrong), wrong['PropertyID'] and len(now) == 1 and not now[0]['LeaseID'] \
        and now[0]['CostTypeID'] == wrong['CostTypeID'] and now[0]['PropertyID']
    for rule in _learned(db, wrong):
        if not rule['IsActive']:
            continue                    # switched off by hand: gone, the next booking would learn it anew
        if not still:
            db.delete('BookingRules', rule['ID'])
        elif not moved:
            db.update('BookingRules', rule['ID'], {'HitCount': 0})


def times_booked(db, rule) -> int:
    """How many payments of its payee are booked the way a learned rule says, as things stand now."""
    wanted = {name: rule[name] for name in _RULE}
    rows = db.q('SELECT t.*, b.CostTypeID, b.PropertyID, b.LeaseID FROM Bookings b JOIN BankTransactions t ON t.ID = b.TransactionID '
                'WHERE b.CostTypeID = ? AND b.PropertyID IS ?' + (' AND t.CounterpartyIBAN = ?' if rule['MatchIBAN'] else '')
                + ' AND NOT EXISTS (SELECT 1 FROM Bookings o WHERE o.TransactionID = t.ID AND o.ID <> b.ID)',
                (rule['CostTypeID'], rule['PropertyID'], *filter(None, [rule['MatchIBAN']])))
    return sum(1 for row in rows if _rule_of(db, row, [row]) == wanted)


def _tenants_of_all(db, lease_ids: set) -> list:
    """The contacts who are tenants in all of these leases (a move, a flat and its garage), the first tenant first."""
    out = None
    for lease_id in sorted(lease_ids):
        people = db.q('SELECT c.* FROM LeaseTenants t JOIN Contacts c ON c.ID = t.ContactID WHERE t.LeaseID = ? '
                      'ORDER BY t.IsPrimary DESC, c.ID', (lease_id,))
        out = [person for person in (people if out is None else out) if person['ID'] in {row['ID'] for row in people}]
    return out or []


def _keyword_in(db, cost_type_id, purpose: str) -> str:
    """The longest keyword of a cost type that occurs in a purpose text, or ''."""
    cost_type = db.get('CostTypes', cost_type_id)
    hits = [k.strip() for k in (cost_type['Keywords'] if cost_type else '').split(',')
            if len(squeeze(k)) >= 4 and keyword_count(squeeze(k), purpose)]
    return max(hits, key=len) if hits else ''


def _learned(db, match: dict) -> list:
    """The learned rules with these values."""
    return db.q('SELECT * FROM BookingRules WHERE IsLearned = 1 AND ' + ' AND '.join(f'{name} IS ?' for name in match), tuple(match.values()))


def _upsert_rule(db, match: dict, target: dict, by_hand: bool = True) -> None:
    found = _learned(db, match)
    if found:
        # a rule that was corrected (0) is confirmed by a person, not by what the app books itself
        hits = found[0]['HitCount']
        db.update('BookingRules', found[0]['ID'], {**target, 'HitCount': hits + 1 if hits or by_hand else 0})
    else:
        db.insert('BookingRules', {**match, **target, 'IsLearned': 1, 'HitCount': 1})


# ── journal and manual bookings ──────────────────────────────────────────────

def journal(db, period=None, property_ids=None, cost_type_id=None, lease_id=None, by_period: bool = False) -> list:
    """Bookings with their texts. ``by_period`` filters on the period a booking belongs to
    instead of the day the money moved."""
    day = 'COALESCE(b.PeriodFrom, b.BookingDate)' if by_period else 'b.BookingDate'
    where, params = [], []
    if period:
        where.append(f'{day} BETWEEN ? AND ?')
        params.extend(period)
    if property_ids is not None:
        where.append(f"b.PropertyID IN ({', '.join('?' for _ in property_ids)})")
        params.extend(property_ids)
    if cost_type_id:
        where.append('b.CostTypeID = ?')
        params.append(cost_type_id)
    if lease_id:
        where.append('b.LeaseID = ?')
        params.append(lease_id)
    sql = ('SELECT b.*, c.Name AS CostTypeName, c.Code AS CostTypeCode, c.Kind, c.CostGroup, p.Abbreviation, '
           't.CounterpartyName, t.Purpose, (SELECT COUNT(*) FROM DocumentLinks l WHERE '
           "(l.EntityType = 'Transaction' AND l.EntityID = b.TransactionID) OR (l.EntityType = 'Booking' AND l.EntityID = b.ID)) "
           'AS DocumentCount FROM Bookings b JOIN CostTypes c ON c.ID = b.CostTypeID '
           'LEFT JOIN Properties p ON p.ID = b.PropertyID LEFT JOIN BankTransactions t ON t.ID = b.TransactionID '
           + ('WHERE ' + ' AND '.join(where) if where else '') + ' ORDER BY b.BookingDate DESC, b.ID DESC')
    return [dict(r) for r in db.q(sql, params)]


def save_manual_booking(db, booking_id, values: dict) -> int:
    """Insert or update a booking without a bank transaction (cash, correction)."""
    if to_date(values.get('BookingDate')) is None:
        raise ValidationError('Das Buchungsdatum fehlt.', 'BookingDate')
    row = _checked_lines(db, [values], values['BookingDate'])[0]                # cash: only the contact says who paid
    with db.tx():
        if booking_id is None:
            booking_id = db.insert('Bookings', {**row, 'Source': 'manual', 'CreatedBy': db.user_name})
            db.log('insert', 'Bookings', booking_id)
        else:
            current = db.get('Bookings', booking_id)
            if current is None:
                raise NotFound('booking')
            if current['TransactionID'] is not None:
                raise ValidationError('Diese Buchung gehört zu einer Kontobewegung und wird dort bearbeitet.')
            db.update('Bookings', booking_id, row)
            db.log('update', 'Bookings', booking_id)
    return booking_id


def manual_booking(db, booking_id) -> dict:
    """A booking of the journal, with the columns of :func:`bookings_of`."""
    return dict(db.one(f'{_BOOKING}WHERE b.ID = ?', (booking_id,)))


def delete_manual_booking(db, booking_id) -> None:
    current = db.get('Bookings', booking_id)
    if current is None:
        raise NotFound('booking')
    if current['TransactionID'] is not None:
        raise ValidationError('Diese Buchung gehört zu einer Kontobewegung und wird dort aufgehoben.')
    with db.tx():
        db.execute("DELETE FROM DocumentLinks WHERE EntityType = 'Booking' AND EntityID = ?", (booking_id,))
        db.delete('Bookings', booking_id)
        db.log('delete', 'Bookings', booking_id)


def totals_by_cost_type(db, period, property_ids=None) -> list:
    """Sum of the bookings per cost type whose period starts within ``period``."""
    where = ['COALESCE(b.PeriodFrom, b.BookingDate) BETWEEN ? AND ?']
    params = list(period)
    if property_ids is not None:
        where.append(f"b.PropertyID IN ({', '.join('?' for _ in property_ids)})")
        params.extend(property_ids)
    return [dict(r) for r in db.q(
        'SELECT c.ID, c.Code, c.Name, c.Kind, c.CostGroup, c.IsAllocatable, SUM(b.AmountCents) AS TotalCents, '
        'COUNT(*) AS Count FROM Bookings b JOIN CostTypes c ON c.ID = b.CostTypeID WHERE ' + ' AND '.join(where)
        + ' GROUP BY c.ID ORDER BY c.SortOrder', params)]
