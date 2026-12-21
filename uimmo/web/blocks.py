# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Blocks that several pages share: pictures, documents and bank accounts of a record.

Each block is the third part of a form column: an upload area, the files that are linked,
and small buttons to open, download, edit and unlink them. They work the same for properties,
contacts and leases - the record is named by its entity type and ID.
"""
from .. import banking, contacts, files, money, properties
from ..choices import BASE_TYPES, DOCUMENT_TYPES, PICTURE_TYPES
from ..i18n import t
from ..receipts.lease import FIELD_LABELS
from ..util import fmt_date, fmt_iban
from . import layout
from .html import Safe, join, json_attr, tag


def dropzone(url: str, fields: dict, label: str, accept: str = None) -> Safe:
    return tag('div', t(label), tag('input', type='file', multiple=True, accept=accept),
               cls='dropZone', data_dropzone=url, data_fields=json_attr(fields))


def picture_url(picture_id: int, size: str = '') -> str:
    return f'/file/picture?id={picture_id}' + (f'&size={size}' if size else '')


def thumb(picture, group: str = None) -> Safe:
    """Small preview for a list cell; with ``group`` a click opens the full-screen view."""
    if not picture:
        return Safe('')
    return tag('img', src=picture_url(picture['ID'], 's'), cls='thumb', loading='lazy',
               alt=picture['Description'] or PICTURE_TYPES.get(picture['PictureType'], ''),
               data_lightbox=group, data_full=picture_url(picture['ID']) if group else None)


def document_types_text(codes: str) -> str:
    return ', '.join(DOCUMENT_TYPES.get(code, code) for code in (codes or '').split(',') if code)


def pictures(req, entity_type: str, entity_id: int, back: str) -> Safe:
    rows = files.linked_to(req.db, 'Pictures', entity_type, entity_id)
    tiles = []
    for picture in rows:
        caption = picture['Description'] or PICTURE_TYPES.get(picture['PictureType'], '')
        actions = [tag('a', '⬇', href=picture_url(picture['ID']) + '&dl=1', cls='action-icon', title=t('Herunterladen')),
                   tag('a', '✏️', href=f"/pictures?id={picture['ID']}", cls='action-icon', title=t('Eigenschaften'))]
        if layout.need_write(req) and not picture['Inherited']:
            actions.append(layout.post_button('✖', '/files/unlink', {
                'kind': 'Pictures', 'id': picture['ID'], 'link_type': entity_type, 'link_id': entity_id, 'back': back},
                icon=True, title=t('Verknüpfung lösen'), confirm=t('Die Verknüpfung zu diesem Bild lösen?')))
        tiles.append(tag('div', tag('img', src=picture_url(picture['ID'], 'm'), alt=caption, loading='lazy',
                                    data_lightbox=f'{entity_type}{entity_id}', data_full=picture_url(picture['ID'])),
                         tag('div', caption[:40] + (' ↑' if picture['Inherited'] else '')), tag('div', actions),
                         cls='pictureTile'))
    parts = []
    if layout.need_write(req):
        parts.append(dropzone('/pictures/upload', {'link_type': entity_type, 'link_id': entity_id, 'back': back},
                              'Bilder hierher ziehen oder klicken', 'image/*'))
    parts.append(tag('div', tiles, cls='pictureStrip') if tiles else layout.hint(t('Noch keine Bilder.')))
    return layout.box(parts, title='Bilder')


def documents(req, entity_type: str, entity_id: int, back: str) -> Safe:
    rows = files.linked_to(req.db, 'Documents', entity_type, entity_id)
    lines = []
    for doc in rows:
        actions = [tag('a', '⬇', href=f"/file/document?id={doc['ID']}&dl=1", cls='action-icon', title=t('Herunterladen')),
                   tag('a', '✏️', href=f"/documents?id={doc['ID']}", cls='action-icon', title=t('Eigenschaften'))]
        if layout.need_write(req) and not doc['Inherited']:
            actions.append(layout.post_button('✖', '/files/unlink', {
                'kind': 'Documents', 'id': doc['ID'], 'link_type': entity_type, 'link_id': entity_id, 'back': back},
                icon=True, title=t('Verknüpfung lösen'), confirm=t('Die Verknüpfung zu diesem Dokument lösen?')))
        lines.append(layout.row([
            (fmt_date(doc['DocumentDate']), 'nowrap'),
            document_types_text(doc['DocumentTypes']) + (' ↑' if doc['Inherited'] else ''),
            tag('a', doc['Description'] or doc['OriginalName'], href=f"/file/document?id={doc['ID']}", target='_blank'),
            (join(actions), 'nowrap')]))
    parts = []
    if layout.need_write(req):
        parts.append(dropzone('/documents/upload', {'link_type': entity_type, 'link_id': entity_id, 'back': back},
                              'Dokumente hierher ziehen oder klicken'))
    parts.append(layout.table(['Datum', 'Typ', 'Beschreibung', ''], lines, cls='plainTable',
                              empty='Noch keine Dokumente.'))
    return layout.box(parts, title='Dokumente')


def lease_reading(req, reading) -> list:
    """What was read from a tenancy agreement (``receipts.lease.LeaseReading``): each value with
    the line it was taken from, then what the reader could not decide."""
    db = req.db
    lines = []
    for name, label in FIELD_LABELS.items():
        found = reading.fields.get(name)
        if not found:
            continue
        value = found['value']
        if name == 'tenants':
            people = [db.get('Contacts', contact_id) for contact_id in value]
            value = ' / '.join(contacts.display_name(person) for person in people if person)
        elif name == 'property_id':
            unit = db.get('Properties', value)
            value = properties.label(unit) if unit else '?'
        elif name in ('start', 'end'):
            value = fmt_date(value)
        elif name != 'reference' and name != 'persons':
            value = money.fmt(value)
        lines.append(layout.row([t(label), [str(value), tag('span', found['quote'], cls='quote')]]))
    facts = []
    if reading.sums_ok:
        facts.append(tag('p', f"{t('Die gelesenen Beträge ergeben die Gesamtmiete des Vertrags')}: "
                              f"{money.fmt(reading.total_cents)}", cls='successColor'))
    return [layout.table(['Feld', 'Gelesen (mit Fundstelle)'], lines, cls='plainTable',
                         empty='Aus dem Vertrag wurde nichts gelesen.'),
            [tag('p', note, cls='warnColor') for note in reading.notes], facts]


def bank_accounts(req, entity_type: str, entity_id: int, back: str) -> Safe:
    """Accounts linked to a property or a contact, with the form to link another one."""
    linked = banking.accounts_of(req.db, entity_type, entity_id)
    lines = []
    for account in linked:
        cells = [tag('a', account['Name'], href=f"/accounts?id={account['ID']}"), fmt_iban(account['IBAN'])]
        if layout.need_write(req):
            cells.append(layout.post_button('✖', '/accounts/link', {
                'account': account['ID'], 'link_type': entity_type, 'link_id': entity_id, 'on': '0', 'back': back},
                icon=True, title=t('Verknüpfung lösen')))
        lines.append(layout.row(cells))
    parts = [layout.table(['Konto', 'IBAN', ''], lines, cls='plainTable', empty='Keine Konten verknüpft.')]
    others = [(a['ID'], a['Name']) for a in banking.accounts(req.db) if a['ID'] not in {x['ID'] for x in linked}]
    if layout.need_write(req) and others:
        parts.append(tag('form',
                         tag('input', type='hidden', name='link_type', value=entity_type),
                         tag('input', type='hidden', name='link_id', value=entity_id),
                         tag('input', type='hidden', name='on', value='1'),
                         tag('input', type='hidden', name='back', value=back),
                         tag('select', [tag('option', label, value=value) for value, label in others], name='account'),
                         ' ', layout.button('Konto verknüpfen', 'blue', small=True),
                         method='post', action='/accounts/link', cls='rowWithObjects'))
    return layout.box(parts, title='Bankkonten')


def base_type_text(code: str) -> str:
    return BASE_TYPES.get(code, code)


def delete_entity(req, entity_type: str, entity_id: int, delete_fn) -> int:
    """Delete a record that files can be linked to. With the form field ``with_files`` the
    files that belong to it alone go too; the others get a name without it. Returns how many
    files were deleted."""
    db = req.db
    linked = {kind: [r[0] for r in db.q(f"SELECT {spec['key']} FROM {spec['links']} WHERE EntityType = ? AND EntityID = ?",
                                        (entity_type, entity_id))] for kind, spec in files.KINDS.items()}
    exclusive = ({kind: files.exclusive_ids(db, kind, entity_type, entity_id) for kind in files.KINDS}
                 if req.f('with_files') == '1' else {})
    delete_fn(db, entity_id)
    removed = 0
    for kind, row_ids in exclusive.items():
        for row_id in row_ids:
            files.delete(db, kind, row_id)
            removed += 1
    for kind, row_ids in linked.items():
        for row_id in row_ids:
            if db.get(kind, row_id) is not None:
                files.refresh_name(db, kind, row_id)
    return removed


def with_files_checkbox() -> Safe:
    return tag('label', tag('input', type='checkbox', name='with_files', value='1'), ' ',
               t('Dateien mitlöschen, die nur hier verknüpft sind'))


def links(req, kind: str, row_id: int, back: str) -> Safe:
    """What a document or picture is linked to, with forms to link it to something else."""
    from .. import contacts, leases, properties
    from ..choices import LINK_TARGETS
    pages = {'Property': 'properties', 'Contact': 'contacts', 'Lease': 'leases', 'Transaction': 'transactions',
             'Settlement': 'settlements'}
    lines = []
    for link in files.links_of(req.db, kind, row_id):
        cells = [t(LINK_TARGETS[link['EntityType']][1]),
                 tag('a', link['Label'], href=f"/{pages[link['EntityType']]}?id={link['EntityID']}")]
        if layout.need_write(req):
            cells.append(layout.post_button('✖', '/files/unlink', {
                'kind': kind, 'id': row_id, 'link_type': link['EntityType'], 'link_id': link['EntityID'], 'back': back},
                icon=True, title=t('Verknüpfung lösen')))
        lines.append(layout.row(cells))
    parts = [layout.table(['Art', 'Verknüpft mit', ''], lines, cls='plainTable', empty='Noch nicht verknüpft.')]
    if layout.need_write(req):
        choices = [('Property', properties.options(req.db), 'Objekt'), ('Contact', contacts.options(req.db), 'Kontakt')]
        if kind == 'Documents':
            choices.append(('Lease', leases.options(req.db), 'Mietvertrag'))
        for entity_type, options, label in choices:
            if not options:
                continue
            parts.append(tag('form',
                             tag('input', type='hidden', name='kind', value=kind),
                             tag('input', type='hidden', name='id', value=row_id),
                             tag('input', type='hidden', name='link_type', value=entity_type),
                             tag('input', type='hidden', name='back', value=back),
                             tag('select', [tag('option', text, value=value) for value, text in options], name='link_id'),
                             layout.button(f'Mit {label} verknüpfen', 'blue', small=True),
                             method='post', action='/files/link', cls='rowWithObjects'))
    return layout.box(parts, title='Verknüpfungen')
