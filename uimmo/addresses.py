# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The address of a contact: one of its own, else that of the flat it rents.

An address stands once. As a flat has the one of its building (``properties.address``), a tenant has the one of the
flat. Nothing is copied into the contact, so it stays right when they move to another flat of the stock and when the
building is corrected; a copy would grow old there without anybody seeing it. What is typed in for a contact goes
first. After they moved out nobody here knows the new address: it is missing then, and the page of the contact says so.
A letter still goes to the last flat they had; ``for_letter`` tells when it will not arrive there.
"""
import datetime
from typing import NamedTuple

from . import contacts, leases, properties
from .errors import ValidationError
from .util import to_date

NOW, SOON, GONE = 'now', 'soon', 'gone'
#: what a contact has of its own or not at all; the country is shown with it
FIELDS = properties.BUILDING_ADDRESS


class Home(NamedTuple):
    """A unit a contact rents and can get letters at. ``since``, ``until``: first and last day of the lease; ``state``:
    ``NOW``, ``SOON`` (it starts later) or ``GONE`` (it is over); ``place``: the address."""
    unit_id: int
    unit: str
    is_shop: bool
    since: str
    until: str
    state: str
    place: dict


# What everybody rents or rented. ``IsBought``: the lease ended because they bought the flat or the house, within three months; they
# live on there unless somebody else has rented it since.
_RENTED = '''
    SELECT t.ContactID, l.StartDate, l.EndDate, p.*, l.IsOwnUse = 0
        AND EXISTS (SELECT 1 FROM Ownerships o WHERE o.ContactID = t.ContactID AND o.PropertyID IN (p.ID, p.ParentID)
                    AND ABS(JULIANDAY(o.FromDate) - JULIANDAY(l.EndDate)) <= 92 AND COALESCE(o.ToDate, '9999-12-31') >= :today)
        AND NOT EXISTS (SELECT 1 FROM Leases n WHERE n.PropertyID = p.ID AND n.StartDate > l.EndDate) AS IsBought
    FROM LeaseTenants t JOIN Leases l ON l.ID = t.LeaseID JOIN Properties p ON p.ID = l.PropertyID
    WHERE t.ContactID = COALESCE(:contact, t.ContactID)'''


def _has_a_letter_box(unit) -> bool:
    """Nobody lives in a garage, on a field or in a store room. "Sonstiges" with a living area is a place to live in."""
    return unit['ObjectType'] not in properties.NO_LIVING_AREA and (unit['ObjectType'] != 'Other' or bool(unit['LivingArea']))


def _rank(home: Home) -> tuple:
    """Where they are comes first, then where they move to, then where they were last. A flat goes before a shop, and of two at
    a time the one rented later: after a move that is the new one."""
    first, last = to_date(home.since).toordinal(), to_date(home.until or home.since).toordinal()
    return (NOW, SOON, GONE).index(home.state), home.is_shop, {NOW: -first, SOON: first, GONE: -last}[home.state]


def homes(db, today: str = None, contact_id=None) -> dict:
    """``{contact ID: [Home, ...]}`` of all tenants, or of one; the home that counts stands first."""
    today = today or datetime.date.today().isoformat()
    places, found = {}, {}
    for row in db.q(_RENTED, {'today': today, 'contact': contact_id}):
        if not _has_a_letter_box(row):
            continue
        if row['ID'] not in places:
            places[row['ID']] = properties.address(db, row)
        is_over = row['EndDate'] and row['EndDate'] < today and not row['IsBought']
        state = SOON if row['StartDate'] > today else GONE if is_over else NOW
        found.setdefault(row['ContactID'], []).append(Home(
            row['ID'], row['Abbreviation'], leases.is_business(row['ObjectType']), row['StartDate'], row['EndDate'], state,
            places[row['ID']]))
    return {who: sorted(rented, key=_rank) for who, rented in found.items()}


def of(db, contact_id, today: str = None) -> list:
    """The homes of one contact, the one that counts first."""
    return homes(db, today, contact_id).get(contact_id, []) if contact_id else []


def follows(contact, rented: list) -> bool:
    """Whether the address of a contact is that of its home: it has none of its own, or one that says the same.
    ``rented``: its homes."""
    return bool(rented) and rented[0].state != GONE and properties.same_address(contact, rented[0].place)


def shown(contact, rented: list) -> dict:
    """The address that holds for a contact with these homes; empty when nobody knows it."""
    return dict(rented[0].place) if follows(contact, rented) else {name: contact[name] for name in (*FIELDS, 'Country')}


def left_behind(address, rented: list):
    """The home they have left and whose address this still is. None when it is another address, or when they rent something
    there today or soon: a move within the house."""
    same = next((home for home in rented if properties.same_address(address, home.place)), None)
    return same if same and same.state == GONE else None


def one_line(place) -> str:
    return ', '.join(part for part in (place['Street'], f"{place['PostalCode']} {place['City']}".strip()) if part)


def listed(db, role: str = '', search: str = '', today: str = None) -> list:
    """The contacts by name, each with the address that holds for it. The search looks there too."""
    rented = homes(db, today)
    rows = [{**contact, **shown(contact, rented.get(contact['ID'], []))} for contact in contacts.list_all(db, role)]
    return contacts.search(rows, search) if search else rows


def settle(db, contact_id, values: dict, was_shown: str = '', today: str = None) -> None:
    """Decide whether what was typed in is an address of the contact's own. One that only repeats the address of its home
    is not stored: the contact follows then. Neither is the one the form showed for the home (``was_shown``, a
    :func:`one_line`) and nobody touched: they may have moved since it was opened, or the building was corrected."""
    rented = of(db, contact_id, today)
    if follows(values, rented) or was_shown and was_shown == one_line(values):
        values.update(dict.fromkeys(FIELDS, ''))
        values.pop('Country', None)
    elif rented and rented[0].state != GONE and not values['Street']:
        raise ValidationError('Für eine eigene Anschrift fehlen Straße und Hausnummer.', 'Street')


class Recipient(NamedTuple):
    """The tenant a letter goes to. ``contact``: with the address that stands in the letter; ``is_known``: as far as anybody knows
    it arrives there; ``left``: the home they have left and whose address it still is, else None."""
    contact: dict
    is_known: bool
    left: Home


def _reached(db, contact, unit, today: str) -> Recipient:
    """Where a letter about ``unit`` goes on this day: to the contact's own address, else to the unit as long as they rent it, else to
    the flat they live in now or lived in last. Who rents a garage and nothing else gets it there, and will hardly find it."""
    rented = of(db, contact['ID'], today)
    here = [home for home in rented if home.unit_id == unit['ID'] and home.state == NOW] or rented
    place = here[0].place if here else properties.address(db, unit)
    is_own = bool(contact['Street']) and not (here and properties.same_address(contact, place))
    contact = dict(contact) if is_own else {**contact, **place}
    left = left_behind(contact, rented)
    return Recipient(contact, bool(contact['Street'] and (here or is_own) and not left), left)


def for_letter(db, tenants: list, unit, today: str) -> Recipient:
    """The one of the tenants a letter about ``unit`` goes to on this day: the first, unless only another one has said where they
    are now."""
    found = [_reached(db, tenant, unit, today) for tenant in tenants]
    return next((recipient for recipient in found if recipient.is_known), found[0])
