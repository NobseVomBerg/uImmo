# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Contacts: owners, tenants and suppliers in one table.

What a contact is follows from its role flags, and a contact can have several roles. The bank
accounts of a contact are what ties a line of a bank statement to a tenant or a supplier.
"""
import sqlite3

from .errors import NotFound, ValidationError
from .util import clean_iban, fold, matching, valid_iban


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
    lines = [line for line in letter_name(contact).split('\n') if line]
    if contact['AddressExtra']:
        lines.append(contact['AddressExtra'])
    if contact['Street']:
        lines.append(contact['Street'])
    place = ' '.join(p for p in (contact['PostalCode'], contact['City']) if p)
    if place:
        lines.append(place)
    if contact['Country'] and contact['Country'] not in ('Deutschland', 'BRD', 'DE'):
        lines.append(contact['Country'])
    return lines


def roles_text(contact) -> str:
    return ', '.join(text for flag, text in (('IsOwner', 'Eigentümer'), ('IsTenant', 'Mieter'),
                                             ('IsSupplier', 'Dienstleister')) if contact[flag])


def list_all(db, role: str = '', search: str = '') -> list:
    where, params = [], []
    if role in ('IsOwner', 'IsTenant', 'IsSupplier'):
        where.append(f'{role} = 1')
    rows = [dict(r) for r in db.q('SELECT * FROM Contacts' + (' WHERE ' + ' AND '.join(where) if where else ''), params)]
    if search:
        rows = matching(rows, search, lambda r: ' '.join(str(r[k]) for k in (
            'Company', 'LastName', 'FirstName', 'Street', 'PostalCode', 'City', 'Email', 'Phone', 'Notes', 'MatchText')))
    rows.sort(key=lambda r: fold(display_name(r)))
    return rows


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
