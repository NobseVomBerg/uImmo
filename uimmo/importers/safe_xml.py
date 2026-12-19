# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Read XML from an uploaded file without trusting it.

One pass with expat refuses every DTD and every entity declaration, whatever the encoding of
the document; only then ElementTree builds the tree. That rules out entity bombs and any
access to files or the network. The size is checked before anything is parsed.
(Same guard as in uBuchhaltung, ``importers/safe_xml.py``.)
"""
import xml.etree.ElementTree as ET
from xml.parsers import expat


class UnsafeXml(ValueError):
    """Not read. ``reason`` is ``too_large``, ``dtd`` or ``invalid``."""

    def __init__(self, reason: str, detail: str = ''):
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


def _forbid(*_args):
    raise UnsafeXml('dtd')


def parse_untrusted_xml(data: bytes, max_bytes: int) -> ET.Element:
    if len(data) > max_bytes:
        raise UnsafeXml('too_large')
    guard = expat.ParserCreate()
    guard.StartDoctypeDeclHandler = _forbid
    guard.EntityDeclHandler = _forbid
    try:
        guard.Parse(data, True)
        return ET.fromstring(data)
    except UnsafeXml:
        raise
    except (ET.ParseError, expat.ExpatError) as error:
        raise UnsafeXml('invalid', str(error)) from error
