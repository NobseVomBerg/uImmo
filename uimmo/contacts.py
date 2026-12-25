# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Contacts: owners, tenants and suppliers in one table.

What a contact is follows from its role flags, and a contact can have several roles. The bank
accounts of a contact are what ties a line of a bank statement to a tenant or a supplier.
"""
import sqlite3

from .errors import NotFound, ValidationError
from .util import clean_iban, fold, matching, tokens, valid_iban


def display_name(contact) -> str:
    """Name for lists: the company, or ``Last name, first name``."""
    if contact['Company']:
        return contact['Company']
    return ', '.join(p for p in (contact['LastName'], contact['FirstName']) if p)


def letter_name(contact) -> str:
    """Name as it stands in an address field."""
    if contact['Company'] and not contact['LastName']:
        return contact['Company']
    person = ' '.join(p for p in (contact['Salutation'] if contact['Salutation'] not in ('Firma',) else '',
                                  contact['FirstName'], contact['LastName']) if p)
    return f"{contact['Company']}\n{person}" if contact['Company'] else person


def address_lines(contact) -> list:
    """What stands below the name in an address field."""
    abroad = contact['Country'] if contact['Country'] not in ('Deutschland', 'BRD', 'DE') else ''
    lines = (contact['AddressExtra'], contact['Street'], f"{contact['PostalCode']} {contact['City']}".strip(), abroad)
    return [line for line in lines if line]


def roles_text(contact) -> str:
    return ', '.join(text for flag, text in (('IsOwner', 'Eigentümer'), ('IsTenant', 'Mieter'),
                                             ('IsSupplier', 'Dienstleister')) if contact[flag])


def list_all(db, role: str = '') -> list:
    """The contacts by name, as they are stored. A list for the user is ``addresses.listed``: a tenant has the address of the flat."""
    where = f' WHERE {role} = 1' if role in ('IsOwner', 'IsTenant', 'IsSupplier') else ''
    return sorted((dict(r) for r in db.q('SELECT * FROM Contacts' + where)), key=lambda r: fold(display_name(r)))


def search(rows: list, text: str) -> list:
    """The contacts among ``rows`` a search box finds."""
    return matching(rows, text, lambda r: ' '.join(str(r[k]) for k in (
        'Company', 'LastName', 'FirstName', 'Street', 'PostalCode', 'City', 'Email', 'Phone', 'Notes', 'MatchText')))


def options(db, role: str = '') -> list:
    return [(c['ID'], display_name(c)) for c in list_all(db, role)]


def get(db, contact_id) -> dict:
    row = db.get('Contacts', contact_id)
    if row is None:
        raise NotFound('contact')
    return dict(row)


def ibans(db, contact_id) -> list:
    return [r['IBAN'] for r in db.q('SELECT IBAN FROM ContactBankAccounts WHERE ContactID = ? ORDER BY ID', (contact_id,))]


def by_iban(db, iban):
    """The contact a bank account belongs to, or None."""
    iban = clean_iban(iban)
    if not iban:
        return None
    row = db.one('SELECT c.* FROM Contacts c JOIN ContactBankAccounts b ON b.ContactID = c.ID WHERE b.IBAN = ? '
                 'ORDER BY c.ID LIMIT 1', (iban,))
    return dict(row) if row else None


def add_iban(db, contact_id, iban, holder: str = '') -> bool:
    """Remember a bank account for a contact. Returns True when it was new."""
    iban = clean_iban(iban)
    if not valid_iban(iban):
        return False
    if db.one('SELECT 1 FROM ContactBankAccounts WHERE ContactID = ? AND IBAN = ?', (contact_id, iban)):
        return False
    db.insert('ContactBankAccounts', {'ContactID': contact_id, 'IBAN': iban, 'Holder': holder[:120]})
    return True


def full_names(contact) -> list:
    """The names a contact goes by in full, each a set of words: the last name with any of the first names, the company and
    the "Suchbegriffe"."""
    last, first = tokens(contact['LastName'], 2), tokens(contact['FirstName'], 2)
    people = ([last | {word} for word in first] or [last]) if last else []
    return people + [words for words in (tokens(text, 2) for text in (contact['Company'], *contact['MatchText'].split(','))) if words]


class Owners:
    """Those whose stock it is: the owners among the contacts, whoever holds one of the accounts or signs the letters, and an
    account from which something was booked as private money or a transfer before.

    They pay in what a tenant gave them in cash, and a lot besides. So neither their name nor their account says which tenant a
    payment is for, as those of a mother or an authority do."""

    def __init__(self, db):
        owners = 'SELECT ID FROM Contacts WHERE IsOwner = 1 UNION SELECT ContactID FROM Ownerships'
        transfers = "FROM BookingRules r JOIN CostTypes c ON c.ID = r.CostTypeID WHERE r.IsActive = 1 AND c.CostGroup = 'transfer'"
        self.names = [name for row in db.q(f'SELECT * FROM Contacts WHERE ID IN ({owners})') for name in full_names(row)]
        for text in (db.setting('sender_name'), *(row[0] for row in db.q(f'SELECT Holder FROM BankAccounts UNION SELECT r.MatchName {transfers}'))):
            if len(tokens(text, 2)) > 1:
                self.names.append(tokens(text, 2))
        # an owner who is a tenant as well pays the rent from the same account: only the name tells
        self.ibans = {row[0] for row in db.q(
            f'SELECT IBAN FROM BankAccounts UNION SELECT r.MatchIBAN {transfers} UNION SELECT b.IBAN FROM ContactBankAccounts b '
            f'JOIN Contacts c ON c.ID = b.ContactID WHERE c.IsTenant = 0 AND c.ID IN ({owners})')} - {''}

    def paid(self, tx) -> bool:
        """Is one of them on the other side of this movement?"""
        payer = tokens(tx['CounterpartyName'], 2)
        return clean_iban(tx['CounterpartyIBAN']) in self.ibans \
            or any(name <= payer or len(payer) > 1 and payer <= name for name in self.names)


def save(db, contact_id, values: dict, iban_list=None) -> int:
    """Insert or update a contact. ``iban_list`` (texts) replaces its bank accounts when given."""
    if not (values.get('Company') or values.get('LastName')):
        raise ValidationError('Bitte einen Namen oder eine Firma angeben.', 'LastName')
    cleaned = None
    if iban_list is not None:
        cleaned = []
        for text in iban_list:
            iban = clean_iban(text)
            if not iban:
                continue
            if not valid_iban(iban):
                raise ValidationError(f'„{text.strip()}“ ist keine gültige IBAN.', 'IBANs')
            if iban not in cleaned:
                cleaned.append(iban)
    with db.tx():
        if contact_id is None:
            contact_id = db.insert('Contacts', values)
            db.log('insert', 'Contacts', contact_id, display_name({**_EMPTY, **values}))
        else:
            if db.get('Contacts', contact_id) is None:
                raise NotFound('contact')
            db.update('Contacts', contact_id, values)
            db.log('update', 'Contacts', contact_id)
        if cleaned is not None:
            db.execute('DELETE FROM ContactBankAccounts WHERE ContactID = ?', (contact_id,))
            for iban in cleaned:
                db.insert('ContactBankAccounts', {'ContactID': contact_id, 'IBAN': iban})
    return contact_id


def add_named(db, salutation: str, first_name: str, last_name: str, role: str) -> int:
    """A new contact from the name alone, as the form of a lease has it for a new tenant. ``role``: one of the
    flags. The salutation "Firma" makes it a company. Somebody of this name who is there already is to be
    chosen, not entered a second time."""
    whole = ' '.join(part for part in (first_name, last_name) if part)
    if salutation == 'Firma':
        values = {'ContactType': 'Company', 'Salutation': salutation, 'Company': whole}
    else:
        values = {'ContactType': 'Person', 'Salutation': salutation, 'FirstName': first_name, 'LastName': last_name}
    if not values.get('Company') and not values.get('LastName'):
        raise ValidationError('Der Name des neuen Kontakts fehlt.', 'LastName')
    name = fold(display_name({**_EMPTY, **values}))
    same = next((contact for contact in list_all(db) if fold(display_name(contact)) == name), None)
    if same:
        raise ValidationError(f'Den Kontakt „{display_name(same)}“ gibt es schon. Bitte in der Liste wählen; wer nur gleich heißt, '
                              'wird unter „Kontakte“ angelegt.', 'LastName')
    return save(db, None, {**values, role: 1})


_EMPTY = {'Company': '', 'LastName': '', 'FirstName': ''}


def delete(db, contact_id) -> None:
    contact = get(db, contact_id)
    try:
        with db.tx():
            for table in ('DocumentLinks', 'PictureLinks', 'BankAccountLinks'):
                db.execute(f"DELETE FROM {table} WHERE EntityType = 'Contact' AND EntityID = ?", (contact_id,))
            db.delete('Contacts', contact_id)
            db.log('delete', 'Contacts', contact_id, display_name(contact))
    except sqlite3.IntegrityError:
        raise ValidationError('Der Kontakt ist noch Eigentümer oder Mieter und kann nicht gelöscht werden.') from None
