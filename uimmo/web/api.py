# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""JSON interface under ``/api/v1`` - the first version of what a mobile app would talk to.

The same gate as for the pages applies: a session cookie, the chosen client, the CSRF token
on every POST (header ``X-CSRF-Token``; ``GET /api/v1/session`` returns it). Errors come back
as ``{"error": "German sentence"}`` with a matching status code. ``docs/api.md`` lists the
endpoints. Tokens for devices instead of cookies are planned, not built.
"""
from .. import addresses, banking, contacts, files, leases, properties, receipts
from ..choices import document_group
from ..errors import ValidationError
from ..version import APP_VERSION
from .http import MAX_UPLOAD_BYTES, Request, json, route

PROPERTY_KEYS = ('ID', 'ParentID', 'OwnershipType', 'ObjectType', 'Abbreviation', 'Name', 'Street', 'PostalCode',
                 'City', 'Location', 'LivingArea', 'UsableArea', 'Share', 'IsActive')
CONTACT_KEYS = ('ID', 'Company', 'LastName', 'FirstName', 'Street', 'PostalCode', 'City', 'Email', 'Phone',
                'IsOwner', 'IsTenant', 'IsSupplier')
TX_KEYS = ('ID', 'BankAccountID', 'BookingDate', 'AmountCents', 'CounterpartyName', 'Purpose', 'Status')
DOC_KEYS = ('ID', 'DocumentTypes', 'DocumentDate', 'FileName', 'Description', 'AmountCents',
            'CounterpartyName', 'InvoiceNumber', 'Status', 'PropertyID', 'CostTypeID')


def _pick(row, keys) -> dict:
    return {key: row[key] for key in keys}


def _document(row) -> dict:
    """``Group``: 'bill', 'standing' or 'file', what its types make of a document (``choices.DOCUMENT_GROUPS``)."""
    return {**_pick(files.as_typed(row), DOC_KEYS), 'Group': document_group(row['DocumentTypes'])}


@route('GET', '/api/v1/session', client=False)
def session(req: Request):
    from .. import system
    return json({'version': APP_VERSION, 'user': req.user['UserName'], 'isAdmin': bool(req.user['IsAdmin']),
                 'csrfToken': req.session['CsrfToken'], 'clientId': req.session['ClientID'],
                 'clients': [{'ID': c['ID'], 'Name': c['Name'], 'Role': c['Role']}
                             for c in system.clients_of_user(req.user)]})


@route('GET', '/api/v1/properties')
def api_properties(req: Request):
    return json([{**_pick(p, PROPERTY_KEYS), 'Depth': p['Depth']} for p in properties.tree(req.db)])


@route('GET', '/api/v1/contacts')
def api_contacts(req: Request):
    return json([{**_pick(c, CONTACT_KEYS), 'DisplayName': contacts.display_name(c)}
                 for c in addresses.listed(req.db, search=req.q('search'))])


@route('GET', '/api/v1/leases')
def api_leases(req: Request):
    return json([{'ID': lease['ID'], 'PropertyID': lease['PropertyID'], 'Unit': lease['Abbreviation'],
                  'Tenants': lease['Tenants'], 'StartDate': lease['StartDate'], 'EndDate': lease['EndDate']}
                 for lease in leases.list_all(req.db)])


@route('GET', '/api/v1/transactions')
def api_transactions(req: Request):
    status = req.q('status') if req.q('status') in ('open', 'booked', 'ignored') else ''
    rows = banking.transactions(req.db, req.q_id('account'), status, req.period(), limit=500)
    return json([_pick(row, TX_KEYS) for row in rows])


@route('GET', '/api/v1/documents')
def api_documents(req: Request):
    where = 'WHERE Status = ?' if req.q('status') in ('new', 'read', 'confirmed') else ''
    rows = req.db.q(f'SELECT * FROM Documents {where} ORDER BY DocumentDate DESC, ID DESC LIMIT 500',
                    (req.q('status'),) if where else ())
    return json([{**_document(row), 'FileUrl': f"/file/document?id={row['ID']}"} for row in rows])


@route('POST', '/api/v1/documents', max_body=MAX_UPLOAD_BYTES)
def api_document_upload(req: Request):
    """Upload one document (multipart field ``file``), optionally linked (``link_type``, ``link_id``).
    The document is read at once; the answer carries what was recognised."""
    if not req.files:
        return json({'error': 'Es kam keine Datei an.'}, 400)
    link_type, link_id = req.f('link_type'), req.f_id('link_id')
    try:
        document_id, is_new = files.store(req.db, 'Documents', req.files[0].filename, req.files[0].content,
                                          [(link_type, link_id)] if link_type and link_id else [])
    except ValidationError as error:
        return json({'error': error.message}, 400)
    reading = receipts.read_document(req.db, document_id) if is_new else receipts.reading_of(
        req.db.get('Documents', document_id))
    return json({'ID': document_id, 'isNew': is_new, 'document': _document(req.db.get('Documents', document_id)),
                 'reading': reading}, 201 if is_new else 200)
