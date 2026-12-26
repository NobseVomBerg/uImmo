# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Properties: whole objects and the units below them.

A row of ``Properties`` is either a whole object (``ParentID`` NULL) or a unit of one. A whole
object is owned by one party (``Sole``) or is a condominium (``Condominium``); a ``Unit`` is a
flat, shop or garage inside it - a rental unit in a solely owned house, a separately owned unit
with a co-ownership share in a condominium. There are exactly two levels.

A whole object without units is its own rentable unit (a single-family house).
"""
import functools
import sqlite3
from decimal import Decimal

import re

from .choices import OBJECT_TYPES, OWNERSHIP_TYPES
from .errors import NotFound, ValidationError
from .util import fold, squeeze, street_key

# object types that have no living area
NO_LIVING_AREA = frozenset({'Land', 'Garage', 'ParkingSpace'})
# what a unit says about its house and not about itself
BUILDING_ADDRESS = ('Street', 'PostalCode', 'City')


def tree(db, active_only: bool = False) -> list:
    """All properties as dicts, each whole object followed by its units, with ``Depth`` 0 or 1."""
    rows = [dict(r) for r in db.q('SELECT * FROM Properties ORDER BY Abbreviation COLLATE NOCASE, ID')]
    if active_only:
        rows = [r for r in rows if r['IsActive']]
    by_parent = {}
    for row in rows:
        by_parent.setdefault(row['ParentID'], []).append(row)
    out = []
    for top in by_parent.get(None, []):
        top['Depth'] = 0
        out.append(top)
        for unit in by_parent.get(top['ID'], []):
            unit['Depth'] = 1
            unit['ParentAbbreviation'] = top['Abbreviation']
            out.append(unit)
    return out


def get(db, property_id) -> dict:
    row = db.get('Properties', property_id)
    if row is None:
        raise NotFound('property')
    return dict(row)


def label(prop) -> str:
    """Short text naming a property in lists and select boxes."""
    name = prop['Name'] or prop['Location'] or prop['Street']
    return f"{prop['Abbreviation']} – {name}" if name else prop['Abbreviation']


def options(db, units_only: bool = False, tops_only: bool = False) -> list:
    """``(ID, label)`` pairs for select boxes, units indented below their object."""
    out = []
    for prop in tree(db):
        if tops_only and prop['Depth']:
            continue
        if units_only and not prop['Depth'] and has_units(db, prop['ID']):
            continue
        out.append((prop['ID'], ('\u00a0\u00a0\u00a0' if prop['Depth'] and not units_only else '') + label(prop)))
    return out


def has_units(db, property_id) -> bool:
    return db.val('SELECT 1 FROM Properties WHERE ParentID = ? LIMIT 1', (property_id,)) is not None


def top_of(db, property_id) -> dict:
    """The whole object a property belongs to (itself for a whole object)."""
    prop = get(db, property_id)
    return get(db, prop['ParentID']) if prop['ParentID'] else prop


def units_of(db, top_id) -> list:
    """The rentable units of a whole object: its units, or the object itself when it has none."""
    units = [dict(r) for r in db.q('SELECT * FROM Properties WHERE ParentID = ? ORDER BY Abbreviation COLLATE NOCASE, ID',
                                   (top_id,))]
    return units or [get(db, top_id)]


def scope_ids(db, property_id) -> list:
    """The property itself and, for a whole object, all its units - what a property filter covers."""
    ids = [int(property_id)]
    ids += [r['ID'] for r in db.q('SELECT ID FROM Properties WHERE ParentID = ?', (property_id,))]
    return ids


def address(db, prop) -> dict:
    """Street, postal code, city of a property; a unit without its own takes its object's."""
    if prop['Street'] or not prop['ParentID']:
        return {k: prop[k] for k in ('Street', 'PostalCode', 'City', 'Country')}
    parent = get(db, prop['ParentID'])
    return {k: parent[k] for k in ('Street', 'PostalCode', 'City', 'Country')}


def same_address(one, other) -> bool:
    """Whether ``one`` says nothing else than the address of ``other``. What ``one`` leaves empty does
    not differ, and "Hauptstr. 1" is "Hauptstraße 1"."""
    return street_key(one['Street']) in ('', street_key(other['Street'])) and all(
        not one[name] or fold(one[name]) == fold(other[name]) for name in ('PostalCode', 'City'))


def _settle_address(values: dict, parent) -> None:
    """Decide whether a unit has an address of its own - another number, or another street round the
    corner. An address that only repeats its object's is not stored: the unit then follows the
    object, and a text that names the house does not seem to mean this unit."""
    for name in BUILDING_ADDRESS:
        values[name] = ' '.join((values.get(name) or '').split())
    if same_address(values, parent):
        for name in BUILDING_ADDRESS:
            values[name] = ''
    elif not values['Street']:
        raise ValidationError('Für eine eigene Anschrift der Einheit fehlen Straße und Hausnummer.', 'Street')


def followers(db, top_id) -> list:
    """Abbreviations of the units that take their address from this object."""
    return [r['Abbreviation'] for r in db.q("SELECT Abbreviation FROM Properties WHERE ParentID = ? AND Street = '' "
                                            'ORDER BY Abbreviation COLLATE NOCASE', (top_id,))]


# the words papers and bank transfers use for one and the same flat
_UNIT_WORDS = ('we', 'whg', 'wohnung', 'wohneinheit', 'einheit', 'top', 'app', 'apartment', 'apt')


@functools.lru_cache(maxsize=4096)
def _word_pattern(mark: str):
    """Pattern for a short mark such as "WE3" or "Wohnung 3" as a word of its own in folded text.

    A space between letters and digits is optional ("WE 3"), "Nr." may stand between them
    ("Wohnung Nr. 3"), and a word for a flat stands for the others: a unit called "WE3" is
    also meant by "Whg 3" and "Wohnung 3"."""
    parts = re.findall(r'[a-z]+|[0-9]+', fold(mark))
    if not parts:
        return None
    pieces = []
    for index, part in enumerate(parts):
        piece = '(?:' + '|'.join(_UNIT_WORDS) + ')' if part in _UNIT_WORDS else part
        if index and part.isdigit() and not parts[index - 1].isdigit():
            piece = r'(?:(?:nr|nummer|no) ?)?' + piece
        pieces.append(piece)
    return re.compile(r'(?<![a-z0-9])' + r' ?'.join(pieces) + r'(?![a-z0-9])')


@functools.lru_cache(maxsize=4096)
def _street_pattern(street: str):
    """Pattern for a street in folded text. Banks break a purpose anywhere, so a space may stand between
    any two letters; "Str." stands for "Straße". A house number is a whole number: "Hauptstr. 1" is
    not named by "Hauptstr. 11", and "1-5" is not 15."""
    pieces, before = [], ''
    for part in re.findall(r'[a-z]+|[0-9]+', fold(street).replace('strasse', 'str')):
        if pieces:
            pieces.append(' ' if part.isdigit() and before.isdigit() else ' ?')
        if part.isdigit():
            pieces.append(f'(?<![0-9]){part}(?![0-9])')
        else:
            pieces.append(' ?'.join('s ?t ?r(?: ?a ?s ?s ?e)?' if piece == 'str' else piece
                                    for piece in re.findall('str|.', part)))
        before = part
    return re.compile(''.join(pieces))


def _marked_unit(units: list, top: dict, folded: str):
    """The unit a text names by what sets it apart inside its object: ``(unit, mark)`` or ``(None, '')``."""
    for unit in units:
        suffix = unit['Abbreviation'][len(top['Abbreviation']):] if unit['Abbreviation'].startswith(top['Abbreviation']) else ''
        # "Wohnung 1. OG" is also meant by "die Wohnung im 1. OG": what follows the word for a flat
        # counts alone, if it is more than a number
        words = fold(unit['Name']).split()
        rest = ' '.join(words[1:]) if words and words[0] in _UNIT_WORDS else ''
        for mark in (suffix, unit['Name'], rest if re.search('[a-z]', rest) else ''):
            pattern = _word_pattern(mark) if len(squeeze(mark)) >= 2 else None
            if pattern is not None and pattern.search(folded):
                return unit, mark.strip(' -')
    return None, ''


def unit_mentioned(props: list, house: dict, text: str):
    """The unit of a house a text talks about without naming the house ("Whg 2"): ``(unit, mark)`` or ``(None, '')``."""
    return _marked_unit([prop for prop in props if prop['ParentID'] == house['ID']], house, fold(text))


def find_mentioned(props: list, text: str):
    """The property a text (purpose of a transfer, text of a receipt) talks about.

    ``props`` is the result of :func:`tree`. An object is recognised by its abbreviation or its
    street ("Lindenstr. 12" finds "Lindenstraße 12"); a unit also by what sets it apart inside
    its object - the end of its abbreviation ("WE3"), its name ("Wohnung 3") - when the object
    itself is named. A unit with an address of its own is recognised by that, if it is the only
    one there; of several with the same number the text must name one. Returns ``(property, what
    was found)`` or ``(None, '')``; the most specific match wins.
    """
    flat, streets, folded = squeeze(text), street_key(text), fold(text)
    street_of = {prop['ID']: street_key(prop['Street']) for prop in props}
    best = None
    for prop in props:
        score, why = 0, ''
        street = street_of[prop['ID']]
        if len(street) >= 6 and street in streets and street != street_of.get(prop['ParentID']) \
                and _street_pattern(prop['Street']).search(folded):
            score, why = 3, prop['Street']
        abbreviation = squeeze(prop['Abbreviation'])
        if len(abbreviation) >= 5 and abbreviation in flat:
            score, why = 4, prop['Abbreviation']
        if score and prop['Depth']:
            score += 2
        if score and (best is None or score > best[0]):
            best = (score, prop, why)
    if best is None:
        return None, ''
    _, named, why = best
    top = named
    if named['Depth']:
        # found by its own street: do others of the house have the same number?
        units = [u for u in props if u['ParentID'] == named['ParentID'] and street_of[u['ID']] == street_of[named['ID']]]
        if why != named['Street'] or len(units) == 1:
            return named, why
        top = next(p for p in props if p['ID'] == named['ParentID'])
    else:
        units = [u for u in props if u['ParentID'] == top['ID']]
    unit, mark = _marked_unit(units, top, folded)
    return (unit, f'{why}, {mark}') if unit else (top, why)


def land_area_of_unit(unit, parent):
    """Land area that falls to a unit by its co-ownership share. Computed, never stored."""
    if not unit.get('Share') or not parent.get('LandArea') or not parent.get('ShareTotal'):
        return None
    value = Decimal(str(parent['LandArea'])) * unit['Share'] / parent['ShareTotal']
    return float(value.quantize(Decimal('0.01')))


def area_hint(db, top) -> str:
    """German note when the units of an object do not add up to it, else ''."""
    units = [dict(r) for r in db.q('SELECT * FROM Properties WHERE ParentID = ?', (top['ID'],))]
    if not units:
        return ''
    notes = []
    living = sum(Decimal(str(u['LivingArea'] or 0)) for u in units)
    if top['LivingArea'] and living and abs(living - Decimal(str(top['LivingArea']))) > Decimal('0.05'):
        notes.append(f"Die Wohnflächen der Einheiten ergeben {_area(living)} m², das Objekt nennt "
                     f"{_area(top['LivingArea'])} m².")
    if top['OwnershipType'] == 'Condominium':
        shares = sum(u['Share'] or 0 for u in units)
        if shares != top['ShareTotal']:
            notes.append(f"Die Anteile der Einheiten ergeben {shares} von {top['ShareTotal']}.")
    return ' '.join(notes)


def _area(value) -> str:
    return f'{Decimal(str(value)):.2f}'.replace('.', ',')


def missing(prop) -> str:
    """German note naming what a whole object still lacks, else ''. A building that came along
    with its first unit starts without its areas."""
    if prop['ParentID']:
        return ''
    lacking = []
    if prop['LandArea'] is None:
        lacking.append('Grundstücksfläche')
    if prop['LivingArea'] is None and prop['ObjectType'] not in NO_LIVING_AREA:
        lacking.append('Wohnfläche')
    return f"Es fehlen noch: {', '.join(lacking)}." if lacking else ''


def _building_for(db, unit: dict) -> dict:
    """The condominium building that is created along with a new unit entered without an object.

    It takes what the form of the unit says about the house: address, year of construction and
    the sum of all shares. Its areas stay empty and are named by :func:`missing`.
    """
    building = {'OwnershipType': 'Condominium', 'ObjectType': 'Building', 'ParentID': None,
                'Abbreviation': _building_abbreviation(db, unit['Abbreviation'], unit.get('Street') or ''),
                'ConstructionYear': unit.get('ConstructionYear'), 'IsActive': 1,
                'ShareTotal': unit['ShareTotal'] if (unit.get('ShareTotal') or 0) > 0 else 10000,
                'LandArea': None, 'LivingArea': None}
    for name in BUILDING_ADDRESS:
        building[name] = unit.get(name) or ''
    building['Country'] = unit.get('Country') or 'Deutschland'
    return building


def _building_abbreviation(db, unit_abbreviation: str, street: str) -> str:
    """A free abbreviation for the building of a unit: what stands before the last hyphen or
    space of the unit's ("Garten5-WE3" gives "Garten5"), else the street, else the unit's with
    "-Haus". An object that already has the first of these is most likely the building meant."""
    def taken(name):
        return db.one('SELECT ID, ParentID, Abbreviation FROM Properties WHERE Abbreviation = ? COLLATE NOCASE', (name,))

    own = unit_abbreviation.lower()
    head = re.split(r'[- ](?=[^- ]*$)', unit_abbreviation)[0].strip('- ') if re.search(r'[- ]', unit_abbreviation) else ''
    if head:
        found = taken(head)
        if found is not None and found['ParentID'] is None:
            raise ValidationError(f"Das Objekt „{found['Abbreviation']}“ gibt es schon. Gehört die Einheit dazu, "
                                  'bitte bei „Gehört zu“ wählen.', 'ParentID')
    names = [head, ''.join(street.split())[:40], f'{unit_abbreviation[:35]}-Haus']
    names += [f'{unit_abbreviation[:35]}-Haus{number}' for number in range(2, 100)]
    for name in names:
        if name and name.lower() != own and taken(name) is None:
            return name
    raise ValidationError('Für das Gebäude ist kein Kürzel frei. Bitte zuerst das Gebäude anlegen.', 'ParentID')


def save(db, property_id, values: dict) -> int:
    """Insert (``property_id`` None) or update a property after checking its consistency.

    A new unit without an object brings its building: see :func:`_building_for`.
    """
    kind = values.get('OwnershipType')
    if kind not in OWNERSHIP_TYPES:
        raise ValidationError('Bitte eine Eigentumsform wählen.', 'OwnershipType')
    if values.get('ObjectType') not in OBJECT_TYPES:
        raise ValidationError('Bitte eine Objektart wählen.', 'ObjectType')
    values['Abbreviation'] = ' '.join((values.get('Abbreviation') or '').split())
    if not values['Abbreviation']:
        raise ValidationError('Das Kürzel fehlt.', 'Abbreviation')
    clash = db.one('SELECT ID FROM Properties WHERE Abbreviation = ? COLLATE NOCASE AND ID IS NOT ?',
                   (values['Abbreviation'], property_id))
    if clash:
        raise ValidationError('Dieses Kürzel ist schon vergeben.', 'Abbreviation')

    building = None
    if kind == 'Unit':
        if property_id is None and not values.get('ParentID'):
            building = parent = _building_for(db, values)
        else:
            parent = db.get('Properties', values.get('ParentID'))
        if parent is None or parent['ParentID'] is not None:
            raise ValidationError('Eine Einheit braucht ein Objekt, zu dem sie gehört.', 'ParentID')
        if property_id and parent['ID'] == property_id:
            raise ValidationError('Eine Einheit kann nicht zu sich selbst gehören.', 'ParentID')
        if property_id and has_units(db, property_id):
            raise ValidationError('Dieses Objekt hat selbst Einheiten und kann keine Einheit werden.', 'OwnershipType')
        if parent['OwnershipType'] == 'Condominium':
            if not values.get('Share') or values['Share'] <= 0:
                raise ValidationError('Teileigentum braucht einen Miteigentumsanteil.', 'Share')
            if values['Share'] > parent['ShareTotal']:
                raise ValidationError(f"Der Anteil ist größer als die Summe aller Anteile ({parent['ShareTotal']}).", 'Share')
        if values.get('LivingArea') is None and values.get('Share') and parent['LivingArea'] \
                and values['ObjectType'] not in NO_LIVING_AREA:
            # the share is the first guess for the living area; the user corrects it
            guess = Decimal(str(parent['LivingArea'])) * values['Share'] / parent['ShareTotal']
            values['LivingArea'] = float(guess.quantize(Decimal('0.01')))
        values['LandArea'] = None
        if building is None:
            _settle_address(values, parent)
        if not values.get('ShareTotal') or values['ShareTotal'] <= 0:
            values['ShareTotal'] = parent['ShareTotal']        # the column of a unit only repeats its object's
    else:
        values['ParentID'] = None
        values['Share'] = None
        if values.get('LandArea') is None:
            raise ValidationError('Die Grundstücksfläche fehlt.', 'LandArea')
        if values.get('LivingArea') is None and values['ObjectType'] not in NO_LIVING_AREA:
            raise ValidationError('Die Wohnfläche fehlt.', 'LivingArea')
        if not values.get('ShareTotal') or values['ShareTotal'] <= 0:
            values['ShareTotal'] = 10000
    for name in ('LandArea', 'LivingArea', 'UsableArea'):
        if values.get(name) is not None and values[name] < 0:
            raise ValidationError('Eine Fläche kann nicht negativ sein.', name)

    with db.tx():
        if building is not None:
            values['ParentID'] = db.insert('Properties', building)
            db.log('insert', 'Properties', values['ParentID'], building['Abbreviation'])
            for name in BUILDING_ADDRESS:
                values[name] = ''
        if property_id is None:
            property_id = db.insert('Properties', values)
            db.log('insert', 'Properties', property_id, values['Abbreviation'])
        else:
            if db.get('Properties', property_id) is None:
                raise NotFound('property')
            db.update('Properties', property_id, values)
            db.log('update', 'Properties', property_id, values['Abbreviation'])
    return property_id


def delete(db, property_id) -> None:
    """Delete a property that nothing depends on. Links to files and accounts go with it."""
    prop = get(db, property_id)
    if has_units(db, property_id):
        raise ValidationError('Das Objekt hat noch Einheiten. Bitte zuerst die Einheiten löschen.')
    try:
        with db.tx():
            for table in ('DocumentLinks', 'PictureLinks', 'BankAccountLinks'):
                db.execute(f"DELETE FROM {table} WHERE EntityType = 'Property' AND EntityID = ?", (property_id,))
            db.delete('Properties', property_id)
            db.log('delete', 'Properties', property_id, prop['Abbreviation'])
    except sqlite3.IntegrityError:
        raise ValidationError('Das Objekt wird noch verwendet (Mietverträge, Buchungen oder Abrechnungen) und '
                              'kann nicht gelöscht werden. Es lässt sich stattdessen auf „inaktiv“ setzen.') from None


# ── ownership ────────────────────────────────────────────────────────────────

def ownerships(db, property_id=None, contact_id=None) -> list:
    where, params = [], []
    if property_id is not None:
        where.append('o.PropertyID = ?')
        params.append(property_id)
    if contact_id is not None:
        where.append('o.ContactID = ?')
        params.append(contact_id)
    sql = ('SELECT o.*, p.Abbreviation, p.Name AS PropertyName, c.Company, c.LastName, c.FirstName '
           'FROM Ownerships o JOIN Properties p ON p.ID = o.PropertyID JOIN Contacts c ON c.ID = o.ContactID '
           + ('WHERE ' + ' AND '.join(where) if where else '') + ' ORDER BY o.FromDate, o.ID')
    return [dict(r) for r in db.q(sql, params)]


def add_ownership(db, property_id, contact_id, numerator, denominator, from_date, to_date) -> int:
    if db.get('Properties', property_id) is None or db.get('Contacts', contact_id) is None:
        raise ValidationError('Objekt oder Kontakt fehlt.')
    if not numerator or not denominator or numerator <= 0 or denominator <= 0 or numerator > denominator:
        raise ValidationError('Der Eigentumsanteil ist kein gültiger Bruch.')
    if from_date and to_date and to_date < from_date:
        raise ValidationError('Das Verkaufsdatum liegt vor dem Kaufdatum.')
    with db.tx():
        new_id = db.insert('Ownerships', {'PropertyID': property_id, 'ContactID': contact_id,
                                          'ShareNumerator': numerator, 'ShareDenominator': denominator,
                                          'FromDate': from_date, 'ToDate': to_date})
        db.update('Contacts', contact_id, {'IsOwner': 1})
        db.log('insert', 'Ownerships', new_id)
    return new_id


def remove_ownership(db, ownership_id) -> None:
    with db.tx():
        db.delete('Ownerships', ownership_id)
        db.log('delete', 'Ownerships', ownership_id)
