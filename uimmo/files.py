# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Documents and pictures: storing the files, naming them, linking them.

Both kinds work the same way: a row in ``Documents`` or ``Pictures``, a file in the client's
``documents/`` or ``pictures/`` directory, and any number of links to properties, contacts,
leases, bank transactions and bookings without one. This module is the only place that touches
these files.

**File names** are made by the app: date, what the file belongs to, a subject, the ID::

    20250314 - Linden12 - Rechnung Stadtwerke 4711 - 57.pdf   linked to a property: its abbreviation
    20250314 - Schmidt - Mietvertrag - 58.pdf                 otherwise linked to a contact: its name
    20250314 - ohne Zuordnung - 59.pdf                        not linked, and nothing known about it

A property wins over a contact; among several the one with the lowest ID is taken. The date
is the document's date. The subject is the description or what the name of the upload said
(``name_words``), whichever knows more (``_subject``); it never comes from the upload unchecked
(``safe_name_part``), and the path is never built from it alone. Whenever the date, the links,
the description or the type change, ``refresh_name`` renames the file and the row together.
The ID keeps every name unique.

**Safety**: the extension must be on the allow list and the first bytes must agree with it;
a path is always built from the directory and the stored name and checked to stay inside.
"""
import datetime
import io
import os
import re
from pathlib import Path

from . import contacts
from .choices import DOCUMENT_TYPES as DOCUMENT_LABELS
from .choices import BILL_TYPES, LINK_TARGETS, PICTURE_TYPES, PRICED_TYPES
from .errors import NotFound, ValidationError
from .util import fold, now, parse_date, safe_name_part, sha256_bytes, squeeze, tokens

MAX_FILE_BYTES = 25 * 1024 * 1024
THUMB_SIZES = {'s': 120, 'm': 480}

IMAGE_TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif',
               '.webp': 'image/webp'}
DOCUMENT_TYPES = {
    **IMAGE_TYPES,
    '.pdf': 'application/pdf',
    '.txt': 'text/plain; charset=utf-8',
    '.csv': 'text/csv; charset=utf-8',
    '.xml': 'application/xml',
    '.doc': 'application/msword',
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    '.xls': 'application/vnd.ms-excel',
    '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    '.odt': 'application/vnd.oasis.opendocument.text',
    '.ods': 'application/vnd.oasis.opendocument.spreadsheet',
    '.zip': 'application/zip',
}
# only these are shown inside the browser; everything else is offered as a download
INLINE_TYPES = frozenset({'application/pdf', *IMAGE_TYPES.values()})
_SIGNATURES = {'.pdf': (b'%PDF-',), '.png': (b'\x89PNG\r\n\x1a\n',), '.jpg': (b'\xff\xd8\xff',),
               '.jpeg': (b'\xff\xd8\xff',), '.gif': (b'GIF87a', b'GIF89a'),
               '.docx': (b'PK',), '.xlsx': (b'PK',), '.odt': (b'PK',), '.ods': (b'PK',), '.zip': (b'PK',)}

KINDS = {
    'Documents': {'dir': 'documents', 'links': 'DocumentLinks', 'key': 'DocumentID', 'date': 'DocumentDate',
                  'types': DOCUMENT_TYPES},
    'Pictures': {'dir': 'pictures', 'links': 'PictureLinks', 'key': 'PictureID', 'date': 'PictureDate',
                 'types': IMAGE_TYPES},
}

_DATE_IN_NAME = (re.compile(r'(?<![0-9])(20[0-9]{2})[-_.]?([01][0-9])[-_.]?([0-3][0-9])(?![0-9])'),
                 re.compile(r'(?<![0-9])([0-3][0-9])\.([01][0-9])\.(20[0-9]{2})(?![0-9])'))
SUBJECT_LENGTH = 80
# a word of a file name (folded, without spaces) that a device wrote and no person: what scanners,
# cameras and messengers call their files, long numbers, hashes
_MACHINE_WORD = re.compile(
    r'(?:scan|scans|scanned|img|image|images|dsc|dscn|dscf|pxl|photo|foto|bild|picture|doc|document|dokument|pdf|file|datei|'
    r'unbenannt|untitled|kopie|copy|whatsapp|signal|telegram|screenshot|bildschirmfoto)[0-9]*|[0-9]{5,}|'
    r'(?=[0-9a-f]*[0-9])(?=[0-9a-f]*[a-f])[0-9a-f]{12,}')


def date_from_name(filename: str):
    """A date written in a file name (``20250314``, ``2025-03-14``, ``14.03.2025``), or None."""
    for index, pattern in enumerate(_DATE_IN_NAME):
        found = pattern.search(filename or '')
        if found:
            parts = found.groups() if index == 0 else found.groups()[::-1]
            iso = parse_date('-'.join(parts))
            if iso:
                return iso
    return None


def _extension(filename: str) -> str:
    return os.path.splitext(filename or '')[1].lower()


def _check_upload(kind: str, filename: str, data: bytes) -> str:
    extension = _extension(filename)
    if extension not in KINDS[kind]['types']:
        allowed = ', '.join(sorted(e.lstrip('.') for e in KINDS[kind]['types']))
        raise ValidationError(f'Dieser Dateityp wird nicht angenommen. Erlaubt: {allowed}.')
    if not data:
        raise ValidationError('Die Datei ist leer.')
    if len(data) > MAX_FILE_BYTES:
        raise ValidationError(f'Die Datei ist größer als {MAX_FILE_BYTES // (1024 * 1024)} MB.')
    if extension == '.webp':
        ok = data[:4] == b'RIFF' and data[8:12] == b'WEBP'
    else:
        ok = extension not in _SIGNATURES or data.startswith(_SIGNATURES[extension])
    if not ok:
        raise ValidationError('Der Inhalt der Datei passt nicht zu ihrer Endung.')
    return extension


def directory(db, kind: str) -> Path:
    path = db.files_dir / KINDS[kind]['dir']
    path.mkdir(parents=True, exist_ok=True)
    return path


def path_of(db, kind: str, row) -> Path:
    """Path of a stored file, guaranteed to lie inside the kind's directory."""
    base = directory(db, kind).resolve()
    name = os.path.basename(row['FileName'] or '')
    if not name:
        raise NotFound('file')
    path = (base / name).resolve()
    if path.parent != base:
        raise NotFound('file')
    return path


def thumb_path(db, picture_id: int, size: str) -> Path:
    folder = db.files_dir / 'thumbs'
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f'{int(picture_id)}_{size if size in THUMB_SIZES else "s"}.jpg'


# ── names ────────────────────────────────────────────────────────────────────

def _property_words(db, prop) -> set:
    """Words that only repeat which property a file belongs to: abbreviation, town, a one-word name."""
    words = set()
    for row in (prop, db.get('Properties', prop['ParentID']) if prop['ParentID'] else None):
        if row is not None:
            words.add(squeeze(row['Abbreviation']))
            words |= tokens(row['City'], 4)
            if len(fold(row['Name']).split()) == 1:
                words |= tokens(row['Name'], 4)
    return words


def _name_owner(db, kind: str, row_id: int) -> tuple:
    """What a file belongs to, as it stands in its name, and the words that say the same."""
    spec = KINDS[kind]
    links = db.q(f"SELECT EntityType, EntityID FROM {spec['links']} WHERE {spec['key']} = ? ORDER BY EntityID", (row_id,))
    for wanted in ('Property', 'Contact', 'Lease'):
        for link in links:
            if link['EntityType'] != wanted:
                continue
            target = db.get(LINK_TARGETS[wanted][0], link['EntityID'])
            if target is None:
                continue
            if wanted == 'Property':
                return target['Abbreviation'], _property_words(db, target)
            if wanted == 'Contact':
                return target['Company'] or target['LastName'], set()
            unit = db.get('Properties', target['PropertyID'])
            return (unit['Abbreviation'], _property_words(db, unit)) if unit else ('', set())
    return '', set()


def name_words(original: str, drop=()) -> str:
    """What the name of an uploaded file says about its content, or '' when it says nothing.

    The date goes (it stands at the front of every name anyway), and so does whatever a scanner,
    a camera or a messenger put there ("scan0001", "IMG_…", "WhatsApp Image … at 12.30.45") and
    every word in ``drop`` (folded, the words for what the file belongs to). What is left counts
    only with a real word in it."""
    stem = os.path.splitext(os.path.basename(original or ''))[0]
    for pattern in _DATE_IN_NAME:
        stem = pattern.sub(' ', stem)
    kept = []
    for word in re.split(r'[\s_]+', stem):
        core = squeeze(word)
        if core and (core in drop or _MACHINE_WORD.fullmatch(core) or re.fullmatch(r'\(\d+\)', word)):
            continue
        kept.append(word)
    text = re.sub(r'(?<=\s)([-–—&+,;])(?:\s+[-–—&+,;])+(?=\s)', r'\1', ' '.join(kept)).strip(' -–—&+,;.')
    return safe_name_part(text, SUBJECT_LENGTH) if re.search(r'[^\W\d_]{3}', text) else ''


def upload_words(db, kind: str, row) -> str:
    """:func:`name_words` of a stored file, without the words for what it belongs to."""
    return name_words(row['OriginalName'], _name_owner(db, kind, row['ID'])[1])


def _subject(kind: str, row, drop: set) -> str:
    """What a file is about, for its name: the description or what the name of the upload said.

    The one that contains the other knows more and wins. Where they say different things, the
    description counts once the user has confirmed it (a picture's is always his own); before
    that it is a guess of the reader, and the name the user gave his file is better."""
    words = name_words(row['OriginalName'], drop)
    description = safe_name_part(row['Description'], SUBJECT_LENGTH)
    if description:
        said, named = tokens(description), tokens(words)
        confirmed = kind != 'Documents' or row['Status'] == 'confirmed'
        if not words or named <= said or (confirmed and not said <= named):
            return description
    if words:
        return words
    if kind == 'Documents':
        code = next((c for c in (row['DocumentTypes'] or '').split(',') if c and c != 'other'), '')
        return safe_name_part(DOCUMENT_LABELS.get(code, ''), SUBJECT_LENGTH)
    return PICTURE_TYPES.get(row['PictureType'], '') if row['PictureType'] != 'other' else ''


def build_name(db, kind: str, row) -> str:
    owner, drop = _name_owner(db, kind, row['ID'])
    owner = safe_name_part(owner) or 'ohne Zuordnung'
    day = (row[KINDS[kind]['date']] or '').replace('-', '') or '00000000'
    extension = _extension(row['FileName']) or _extension(row['OriginalName'])
    subject = _subject(kind, row, drop)
    return ' - '.join(part for part in (day, owner, subject, str(row['ID'])) if part) + extension


def refresh_name(db, kind: str, row_id: int) -> str:
    """Bring the file name in line with the date, the links and the subject of a row. Returns the name."""
    row = db.get(kind, row_id)
    if row is None:
        raise NotFound(kind)
    wanted = build_name(db, kind, row)
    if wanted == row['FileName']:
        return wanted
    folder = directory(db, kind)
    old, new = folder / os.path.basename(row['FileName']), folder / wanted
    # where capitals do not count, the new name "exists" when only its case changes: that is the file itself
    if row['FileName'] and old.is_file() and (not new.exists() or old.samefile(new)):
        old.rename(new)
    db.update(kind, row_id, {'FileName': wanted})
    return wanted


def refresh_names_of(db, entity_type: str, entity_id: int) -> None:
    """Rename every file linked to an entity - after its abbreviation or name changed."""
    for kind, spec in KINDS.items():
        for link in db.q(f"SELECT {spec['key']} AS RowID FROM {spec['links']} WHERE EntityType = ? AND EntityID = ?",
                         (entity_type, entity_id)):
            refresh_name(db, kind, link['RowID'])


# ── storing ──────────────────────────────────────────────────────────────────

def store(db, kind: str, filename: str, data: bytes, links=(), values=None, today=None):
    """Store an uploaded file. Returns ``(row id, True)``, or ``(id of the same file already
    stored, False)`` - then only the links are added.

    ``links`` are ``(entity type, entity id)`` pairs; ``values`` further columns of the row.
    """
    extension = _check_upload(kind, filename, data)
    spec = KINDS[kind]
    digest = sha256_bytes(data)
    existing = db.one(f'SELECT ID FROM {kind} WHERE Sha256 = ?', (digest,))
    if existing:
        with db.tx():
            for entity_type, entity_id in links:
                add_link(db, kind, existing['ID'], entity_type, entity_id)
        return existing['ID'], False

    original = safe_name_part(os.path.basename(filename or ''), 120) or f'datei{extension}'
    day = date_from_name(original) or (today or datetime.date.today().isoformat())
    row = {spec['date']: day, 'OriginalName': original, 'MimeType': spec['types'][extension],
           'SizeBytes': len(data), 'Sha256': digest, 'UploadedAt': now(), 'UploadedBy': db.user_name,
           'FileName': f'x{extension}', **(values or {})}
    if kind == 'Pictures':
        row.update(_image_size(data))
    with db.tx():
        row_id = db.insert(kind, row)
        for entity_type, entity_id in links:
            add_link(db, kind, row_id, entity_type, entity_id, rename=False)
        stored = db.get(kind, row_id)
        name = build_name(db, kind, stored)
        (directory(db, kind) / name).write_bytes(data)
        db.update(kind, row_id, {'FileName': name})
        db.log('upload', kind, row_id, original)
    if kind == 'Pictures':
        make_thumbs(db, row_id, data)
    return row_id, True


def delete(db, kind: str, row_id: int) -> None:
    row = db.get(kind, row_id)
    if row is None:
        raise NotFound(kind)
    try:
        path = path_of(db, kind, row)
    except NotFound:
        path = None
    with db.tx():
        db.delete(kind, row_id)
        db.log('delete', kind, row_id, row['OriginalName'])
    if path and path.is_file():
        path.unlink()
    if kind == 'Pictures':
        for size in THUMB_SIZES:
            thumb = thumb_path(db, row_id, size)
            if thumb.is_file():
                thumb.unlink()


# ── links ────────────────────────────────────────────────────────────────────

def add_link(db, kind: str, row_id: int, entity_type: str, entity_id, rename: bool = True) -> None:
    spec = KINDS[kind]
    if entity_type not in LINK_TARGETS:
        raise ValidationError('Diese Art der Verknüpfung gibt es nicht.')
    row, target = db.get(kind, row_id), db.get(LINK_TARGETS[entity_type][0], entity_id)
    if row is None:
        raise NotFound(kind)
    if target is None:
        raise ValidationError('Das Ziel der Verknüpfung gibt es nicht.')
    if entity_type == 'Booking' and target['TransactionID'] is not None:
        raise ValidationError('Diese Buchung gehört zu einer Kontobewegung. Bitte dort verknüpfen.')
    db.execute(f"INSERT OR IGNORE INTO {spec['links']} ({spec['key']}, EntityType, EntityID) VALUES (?, ?, ?)",
               (row_id, entity_type, int(entity_id)))
    if kind == 'Documents' and entity_type in PAYMENT_LINKS and row['IsFiledOnly'] and 'lease' not in row['DocumentTypes'].split(','):
        db.update(kind, row_id, {'IsFiledOnly': 0})         # kept without a payment, and here it is after all
    if rename:
        refresh_name(db, kind, row_id)


def remove_link(db, kind: str, row_id: int, entity_type: str, entity_id) -> None:
    spec = KINDS[kind]
    db.execute(f"DELETE FROM {spec['links']} WHERE {spec['key']} = ? AND EntityType = ? AND EntityID = ?",
               (row_id, entity_type, entity_id))
    refresh_name(db, kind, row_id)


def links_of(db, kind: str, row_id: int) -> list:
    """Links of a file as ``[{EntityType, EntityID, Label}]``."""
    from . import banking
    spec = KINDS[kind]
    return [{'EntityType': r['EntityType'], 'EntityID': r['EntityID'],
             'Label': banking.entity_label(db, r['EntityType'], r['EntityID'])}
            for r in db.q(f"SELECT EntityType, EntityID FROM {spec['links']} WHERE {spec['key']} = ? "
                          'ORDER BY EntityType, EntityID', (row_id,))]


def linked_to(db, kind: str, entity_type: str, entity_id: int, inherit: bool = True) -> list:
    """Files linked to an entity, newest first. A unit also shows the files of its object
    (``Inherited`` is 1 for those): a picture of the building is a picture of every flat in it."""
    spec = KINDS[kind]
    targets = [(entity_type, int(entity_id), 0)]
    if inherit and entity_type == 'Property':
        parent = db.val('SELECT ParentID FROM Properties WHERE ID = ?', (entity_id,))
        if parent:
            targets.append(('Property', parent, 1))
    out, seen = [], set()
    for target_type, target_id, inherited in targets:
        for row in db.q(f"SELECT f.* FROM {kind} f JOIN {spec['links']} l ON l.{spec['key']} = f.ID "
                        f"WHERE l.EntityType = ? AND l.EntityID = ? ORDER BY f.{spec['date']} DESC, f.ID DESC",
                        (target_type, target_id)):
            if row['ID'] not in seen:
                seen.add(row['ID'])
                out.append({**dict(row), 'Inherited': inherited})
    return out


def exclusive_ids(db, kind: str, entity_type: str, entity_id: int) -> list:
    """IDs of the files that are linked to this entity and to nothing else."""
    spec = KINDS[kind]
    return [r[0] for r in db.q(
        f"SELECT l.{spec['key']} FROM {spec['links']} l WHERE l.EntityType = ? AND l.EntityID = ? AND NOT EXISTS "
        f"(SELECT 1 FROM {spec['links']} o WHERE o.{spec['key']} = l.{spec['key']} "
        f"AND NOT (o.EntityType = l.EntityType AND o.EntityID = l.EntityID))", (entity_type, entity_id))]


def delete_exclusive(db, entity_type: str, entity_id: int) -> int:
    """Delete the documents and pictures that belong to this entity alone. Returns how many."""
    count = 0
    for kind in KINDS:
        for row_id in exclusive_ids(db, kind, entity_type, entity_id):
            delete(db, kind, row_id)
            count += 1
    return count


def main_picture(db, entity_type: str, entity_id: int):
    """The picture that stands for an entity in lists: a 'main' one if there is any."""
    pictures = linked_to(db, 'Pictures', entity_type, entity_id)
    for picture in pictures:
        if picture['PictureType'] == 'main':
            return picture
    return pictures[0] if pictures else None


# ── pictures ─────────────────────────────────────────────────────────────────

def _image_size(data: bytes) -> dict:
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as image:
            return {'Width': image.width, 'Height': image.height}
    except Exception:                                   # Pillow missing or the file is no image it can read
        return {}


def make_thumbs(db, picture_id: int, data: bytes) -> bool:
    """Write the small and the medium preview of a picture. False when that is not possible."""
    try:
        from PIL import Image, ImageOps
        with Image.open(io.BytesIO(data)) as image:
            image = ImageOps.exif_transpose(image)
            if image.mode not in ('RGB', 'L'):
                background = Image.new('RGB', image.size, (255, 255, 255))
                rgba = image.convert('RGBA')
                background.paste(rgba, mask=rgba.split()[-1])
                image = background
            for size, edge in THUMB_SIZES.items():
                preview = image.copy()
                preview.thumbnail((edge, edge))
                preview.convert('RGB').save(thumb_path(db, picture_id, size), 'JPEG', quality=82)
        return True
    except Exception:
        return False


# ── documents ────────────────────────────────────────────────────────────────

PAYMENT_LINKS = ('Transaction', 'Booking')          # what a payment is: a movement of an account or a booking in cash
#: SQL for a document ``d``; fixed codes, nothing from a request. A bill is unpaid until a payment is put to it or it is
#: kept without one.
BILL = '(' + ' OR '.join(f"instr(',' || d.DocumentTypes || ',', ',{code},') > 0" for code in sorted(BILL_TYPES)) + ')'
PAYMENTS = "(SELECT COUNT(*) FROM DocumentLinks p WHERE p.DocumentID = d.ID AND p.EntityType IN ('Transaction', 'Booking'))"
UNPAID = f'({BILL} AND d.IsFiledOnly = 0 AND {PAYMENTS} = 0)'


def as_typed(doc) -> dict:
    """A document without what its types do not have.

    The columns may hold more: an early version took the largest number of a tenancy agreement, its deposit, for an amount
    to pay, and a paper that was a bill before keeps its values in case it becomes one again. Its form hides them, so
    whatever lists, compares or hands on documents must not go by them either."""
    out, types = dict(doc), set((doc['DocumentTypes'] or '').split(','))
    if not PRICED_TYPES & types:
        out.update(AmountCents=None, CostTypeID=None)
        if 'lease' in types:                    # its parties stand at the lease; a letter has a sender
            out.update(CounterpartyName='', CounterpartyIBAN='')
    return out


def describe_links(db, kind: str, row_id: int) -> str:
    """Links of a file as one line, for the question before deleting it."""
    return ', '.join(f"{LINK_TARGETS[l['EntityType']][1]} {l['Label']}" for l in links_of(db, kind, row_id))


def contact_name(db, contact_id) -> str:
    row = db.get('Contacts', contact_id) if contact_id else None
    return contacts.display_name(row) if row else ''
