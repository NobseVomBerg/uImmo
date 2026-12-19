# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Parse multipart/form-data with the e-mail parser of the standard library.

The MIME parser handles what manual splitting gets wrong: boundary bytes inside a file, a
quoted boundary, encoded file names. (``cgi.FieldStorage`` is gone since Python 3.13.)
Taken from uBuchhaltung, ``server/multipart.py``.
"""
from email.parser import BytesParser
from email.policy import default


class Part:
    __slots__ = ('name', 'filename', 'content')

    def __init__(self, name, filename, content):
        self.name = name                # form field name
        self.filename = filename        # original file name as sent, or None for a plain field
        self.content = content          # raw bytes

    @property
    def is_file(self) -> bool:
        return self.filename is not None


def parse_multipart(content_type: str, body: bytes) -> list:
    """Parts of a multipart/form-data body; an empty list when it is none."""
    if not content_type or 'multipart/form-data' not in content_type.lower():
        return []
    prefix = b'Content-Type: ' + content_type.encode('latin-1', 'replace') + b'\r\n\r\n'
    message = BytesParser(policy=default).parsebytes(prefix + body)
    if not message.is_multipart():
        return []
    parts = []
    for sub in message.iter_parts():
        if sub.get_content_disposition() != 'form-data':
            continue
        payload = sub.get_payload(decode=True)
        parts.append(Part(sub.get_param('name', header='content-disposition'), sub.get_filename(),
                          payload if payload is not None else b''))
    return parts
