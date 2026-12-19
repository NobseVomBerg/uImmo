# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Reading bank statements: one model, one module per file format.

Every format ends up as a list of :class:`~uimmo.importers.base.Statement` objects whose rows
carry the columns of ``BankTransactions``. The rest of the app never sees a file format.

* ``camt``    - ISO 20022 XML: camt.053 (statement) and camt.052 (report), also zipped
* ``csvbank`` - CSV exports of German banks, recognised by their column headings

A new format is a new module with a ``parse(data) -> list[Statement]`` function and a line in
``parse_upload``. Files are user input: sizes are limited, XML with a DTD is refused, archives
are read in memory only and nothing is ever written to disk by an importer.
"""
from . import camt, csvbank
from .base import ImportError_, Statement

MAX_UPLOAD_BYTES = 25 * 1024 * 1024

__all__ = ['ImportError_', 'Statement', 'parse_upload', 'MAX_UPLOAD_BYTES']


def parse_upload(filename: str, data: bytes) -> list:
    """Statements in an uploaded file. Raises :class:`ImportError_` with a German sentence
    when the file is not a statement this app can read."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise ImportError_('Die Datei ist zu groß.')
    name = (filename or '').lower()
    head = data[:200].lstrip(b'\xef\xbb\xbf \t\r\n')
    if name.endswith('.zip') or data[:4] == b'PK\x03\x04':
        return camt.parse_zip(data)
    if head.startswith(b'<'):
        return camt.parse_xml(data)
    if name.endswith(('.csv', '.txt')) or b';' in data[:2000] or b',' in data[:2000]:
        return [csvbank.parse(data)]
    raise ImportError_('Dieses Dateiformat wird nicht gelesen. Unterstützt werden CAMT (XML, auch als ZIP) und CSV.')
