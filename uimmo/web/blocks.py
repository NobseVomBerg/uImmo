# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Blocks that several pages share: pictures, documents and bank accounts of a record.

Each block is the third part of a form column: an upload area, the files that are linked,
and small buttons to open, download, edit and unlink them. They work the same for properties,
contacts, leases and payments - the record is named by its entity type and ID.
"""
from .. import banking, contacts, files, money, properties, receipts
from ..billing import letter
from ..choices import ALLOCATION_KEYS, DOCUMENT_TYPES, METER_TYPES, PICTURE_TYPES, document_group
from ..i18n import t
from ..receipts.lease import FIELD_LABELS
from ..util import fmt_date, fmt_iban
from . import forms, layout
from .html import Safe, join, json_attr, tag


def key_value(key: str, meter_type: str = '', unit_id: int = None) -> str:
    """An allocation key with what it needs, as one choice: "living_area", "consumption:water", "direct:7"."""
    return f'{key}:{meter_type}' if key == 'consumption' else f'{key}:{unit_id}' if key == 'direct' else key


def read_key(text: str) -> tuple:
    """``(key, meter type, unit ID)`` of a choice. What is none comes back as a key that does not exist."""
    key, _, rest = text.partition(':')
    if key == 'consumption':
        return key, rest, None
    if key == 'direct':
        return key, '', int(rest) if rest.isascii() and rest.isdigit() else None
    return text, '', None


def key_name(key: str, meter_type: str = '') -> str:
    """What a key is called where one is chosen; what it is measured in stands on the statement."""
    return letter.key_label(key, meter_type) if key == 'consumption' else ALLOCATION_KEYS.get(key, key)


def key_select(name: str, value: str, called: str, units: list = (), form: str = None) -> Safe:
    """How a cost is shared. ``units``: ``(ID, label)`` of those that could carry it alone."""
    options = [(key, key_name(key)) for key in ALLOCATION_KEYS if key not in ('consumption', 'direct')]
    options += [(key_value('consumption', meter), key_name('consumption', meter)) for meter in METER_TYPES]
    options += [(key_value('direct', unit_id=unit), f"{t('nur')} {label}") for unit, label in units]
    if value not in dict(options):                          # an old choice there is no more: shown, so that it is not changed unseen
        options.insert(0, (value, key_name(*read_key(value)[:2])))
    return tag('select', [tag('option', t(label), value=choice, selected=choice == value) for choice, label in options],
               name=name, form=form, aria_label=f"{t('Umlageschlüssel')} {called}")


def dropzone(url: str, fields: dict, label: str, accept: str = None) -> Safe:
    return tag('div', t(label), tag('input', type='file', multiple=True, accept=accept, aria_label=t(label)),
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


def preview(doc) -> Safe:
    """A document to look at, if the browser can show it."""
    url = f"/file/document?id={doc['ID']}"
    if doc['MimeType'] == 'application/pdf':
        # the page as wide as the frame and no thumbnails beside it: it is there to be read
        return layout.box(tag('iframe', src=url + '#navpanes=0&view=FitH', cls='preview', title=doc['FileName']),
                          title='Vorschau')
    if doc['MimeType'].startswith('image/'):
        return layout.box(tag('img', src=url, cls='preview', alt=doc['Description']), title='Vorschau')
    return Safe('')


def document_types_text(codes: str) -> str:
    return ', '.join(DOCUMENT_TYPES.get(code, code) for code in (codes or '').split(',') if code)


def pictures(req, entity_type: str, entity_id: int, back: str) -> Safe:
    rows = files.linked_to(req.db, 'Pictures', entity_type, entity_id)
    tiles = []
    for picture in rows:
        caption = picture['Description'] or PICTURE_TYPES.get(picture['PictureType'], '')
        actions = [layout.icon_link('⬇', picture_url(picture['ID']) + '&dl=1', 'Herunterladen'),
                   layout.icon_link('✏️', f"/pictures?id={picture['ID']}", 'Eigenschaften')]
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
        actions = [layout.icon_link('⬇', f"/file/document?id={doc['ID']}&dl=1", 'Herunterladen'),
                   layout.icon_link('✏️', f"/documents?id={doc['ID']}", 'Eigenschaften')]
        if layout.need_write(req) and not doc['Inherited']:
            actions.append(layout.post_button('✖', '/files/unlink', {
                'kind': 'Documents', 'id': doc['ID'], 'link_type': entity_type, 'link_id': entity_id, 'back': back},
                icon=True, title=t('Verknüpfung lösen'), confirm=t('Die Verknüpfung zu diesem Dokument lösen?')))
        lines.append(layout.row([
            (fmt_date(doc['DocumentDate']), 'nowrap'),
            [document_types_text(doc['DocumentTypes']) + (' ↑ ' if doc['Inherited'] else ' '), state_badge(req.db, doc)],
            tag('a', doc['Description'] or doc['OriginalName'], href=f"/file/document?id={doc['ID']}", target='_blank'),
            (join(actions), 'nowrap')]))
    parts = []
    if layout.need_write(req):
        parts.append(dropzone('/documents/upload', {'link_type': entity_type, 'link_id': entity_id, 'back': back},
                              'Dokumente hierher ziehen oder klicken'))
    parts.append(layout.table(['Datum', 'Typ', 'Beschreibung', ''], lines, cls='plainTable',
                              empty='Noch keine Dokumente.'))
    through = receipts.contracts_of(req.db, entity_type, entity_id) if entity_type in ('Transaction', 'Booking') else []
    if through:
        links = [[', '] * bool(place) + [tag('a', doc['Description'] or doc['OriginalName'], href=f"/documents?id={doc['ID']}&year=all")]
                 for place, doc in enumerate(through)]
        parts.append(tag('p', t('Über den Mietvertrag gehört dazu'), ': ', links, cls='hint'))
    return layout.box(parts, title='Dokumente', id='documents')


MAX_PICKED = 8              # fitting documents a payment offers; all others are on the page to choose from


def document_choice(match: dict, can_pick: bool = True) -> Safe:
    """A row of a list of documents to tick as many as belong to a payment. ``match``: ``receipts.documents_for``."""
    doc = match['doc']
    name = doc['Description'] or doc['OriginalName']
    return layout.row([
        layout.tick('id', doc['ID'], f"{name} {t('auswählen')}") if can_pick else '', (fmt_date(doc['DocumentDate']), 'nowrap'),
        document_types_text(doc['DocumentTypes']),
        [tag('a', name, href=f"/file/document?id={doc['ID']}", target='_blank'), tag('span', doc['CounterpartyName'], cls='quote')],
        (money.fmt(doc['AmountCents']), 'num'),
        [layout.badge(f"{match['score']} %", 'green' if match['score'] >= 85 else 'orange') if match['score'] else None,
         tag('span', ' · '.join(match['reasons']), cls='quote')]], pick=(doc['AmountCents'] or 0) if can_pick else None)


def document_picker(req, entity_type: str, entity_id: int, back: str):
    """The documents that fit a payment, to put as many to it as belong there, and the way to all the others."""
    if not layout.need_write(req):
        return None
    found = receipts.documents_for(req.db, entity_type, entity_id)
    address = f"/documents/choose?{'transaction' if entity_type == 'Transaction' else 'booking'}={entity_id}&year=all"
    form = tag('form', forms.hidden(kind='Documents', link_type=entity_type, link_id=entity_id, back=back),
               layout.table(['', 'Datum', 'Typ', 'Dokument', ('Betrag', 'num'), 'Passt'],
                            [document_choice(match) for match in found[:MAX_PICKED]], cls='plainTable'),
               tag('div', layout.button('Auswahl verknüpfen', small=True), tag('span', data_picked=True, cls='hint'),
                   cls='rowWithObjects'), method='post', action='/files/link') if found else layout.hint(
        t('Kein Dokument passt in Betrag, Bankverbindung, Nummer oder Name.'))
    return layout.box(form, layout.link_button('Andere Dokumente wählen', address, 'gray', small=True), title='Passende Dokumente')


# ── tenancy agreements ───────────────────────────────────────────────────────

def contract_state(db, doc) -> str:
    """How far a tenancy agreement is on its way to the lease: 'missing' while its lease is still to be
    made, 'filed' when it is only kept, '' once it has one - and for every other document."""
    if receipts.needs_lease(db, doc):
        return 'missing'
    return 'filed' if doc['IsFiledOnly'] and receipts.is_contract(doc) and not receipts.leases_of(db, doc['ID']) else ''


CONTRACT_BADGES = {'missing': ('Vertrag fehlt', 'orange'), 'filed': ('nur abgelegt', 'gray')}


def state_badge(db, doc):
    """What a document still lacks, or that it is kept without it. None for one with nothing to say."""
    state = contract_state(db, doc) or ('filed' if doc['IsFiledOnly'] and document_group(doc['DocumentTypes']) == 'bill' else '')
    return layout.badge(t(CONTRACT_BADGES[state][0]), CONTRACT_BADGES[state][1]) if state else None


def file_only_button(document_id: int, back: str) -> Safe:
    return layout.post_button('Nur ablegen', '/documents/file-only', {'document': document_id, 'back': back},
                              title=t('Das Dokument behalten, ohne einen Mietvertrag anzulegen'))


def waiting_contracts(req, property_id: int = None, without: int = None):
    """The uploaded tenancy agreements whose lease is still missing, with the way there: all of them, or those of
    a property. It stands on top of the page: whoever looks for the lease must not have to know that it is
    made on another one. ``without``: the document whose form is open."""
    scope = properties.scope_ids(req.db, property_id) if property_id else None
    rows = [doc for doc in receipts.lease_documents(req.db, scope) if doc['ID'] != without]
    if not rows:
        return None
    back = f'/properties?id={property_id}' if property_id else '/leases'
    lines = []
    for doc in rows[:8]:
        cells = [(fmt_date(doc['DocumentDate']), 'nowrap'),
                 tag('a', doc['Description'] or doc['OriginalName'], href=f"/documents?id={doc['ID']}&year=all")]
        if layout.need_write(req):
            place = f'&property={property_id}' if property_id else ''
            cells.append(([layout.link_button('Mietvertrag anlegen', f"/leases?new=1&document={doc['ID']}{place}",
                                              'green', small=True), file_only_button(doc['ID'], back)], 'nowrap'))
        lines.append(layout.row(cells))
    more = layout.hint(t('… und {count} weitere unter „Dokumente“.').format(count=len(rows) - 8)) if len(rows) > 8 else None
    return layout.box(layout.hint(t('Zu diesen Dokumenten gibt es noch keinen Mietvertrag. Erst mit ihm stehen Mieter und '
                                    'Miete an der Einheit.')),
                      layout.table(['Datum', 'Dokument', ''], lines, cls='plainTable'), more,
                      title='Mietvertrag hochgeladen, aber noch nicht angelegt', attention=True)


def read_value(db, name: str, value) -> str:
    """A value of a ``receipts.lease.LeaseReading`` as text."""
    if name == 'tenants':
        people = [db.get('Contacts', contact_id) for contact_id in value]
        return ' / '.join(contacts.display_name(person) for person in people if person)
    if name == 'property_id':
        unit = db.get('Properties', value)
        return properties.label(unit) if unit else '?'
    if name in ('start', 'end'):
        return fmt_date(value)
    return str(value) if name in ('reference', 'persons') else money.fmt(value)


def reading_notes(notes: list, reading) -> list:
    """What the reader could not decide, and whether the amounts add up."""
    out = [tag('p', note, cls='warnColor') for note in notes]
    if reading.sums_ok:
        out.append(tag('p', f"{t('Die gelesenen Beträge ergeben die Gesamtmiete des Vertrags')}: "
                            f"{money.fmt(reading.total_cents)}", cls='successColor'))
    return out


def lease_reading(req, reading) -> list:
    """What was read from a tenancy agreement (``receipts.lease.LeaseReading``): each value with
    the line it was taken from, then what the reader could not decide."""
    lines = [layout.row([t(label), [read_value(req.db, name, reading.fields[name]['value']),
                                    tag('span', reading.fields[name]['quote'], cls='quote')]])
             for name, label in FIELD_LABELS.items() if name in reading.fields]
    return [layout.table(['Feld', 'Gelesen (mit Fundstelle)'], lines, cls='plainTable',
                         empty='Aus dem Vertrag wurde nichts gelesen.'), reading_notes(reading.notes, reading)]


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
    """What a document or picture is linked to, with forms to link it to something else. The payments of a document
    are not repeated here, they have a box of their own."""
    from .. import contacts, leases, properties
    from ..choices import LINK_TARGETS
    pages = {'Property': 'properties', 'Contact': 'contacts', 'Lease': 'leases', 'Transaction': 'transactions',
             'Booking': 'transactions/journal', 'Settlement': 'settlements'}
    lines = []
    for link in files.links_of(req.db, kind, row_id):
        if kind == 'Documents' and link['EntityType'] in files.PAYMENT_LINKS:
            continue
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
                             tag('select', [tag('option', text, value=value) for value, text in options], name='link_id',
                                 aria_label=t(label)),
                             layout.button(f'Mit {label} verknüpfen', 'blue', small=True),
                             method='post', action='/files/link', cls='rowWithObjects'))
    return layout.box(parts, title='Verknüpfungen')
