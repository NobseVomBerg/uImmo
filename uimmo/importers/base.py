# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The common result of every statement importer."""
from dataclasses import dataclass, field


class ImportError_(ValueError):
    """The file cannot be read as a statement. The message is a German sentence for the user."""


@dataclass
class Statement:
    """One statement of one account.

    ``rows`` are dicts with the keys of ``banking.TX_FIELDS``: ``BookingDate`` (ISO text),
    ``AmountCents`` (int, negative = money going out) and the texts. ``warnings`` are German
    sentences about the statement as a whole; the user sees them before confirming the import.
    """
    format: str
    iban: str = ''
    label: str = ''
    rows: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


MAX_TEXT = 35                     # ISO 20022 Max35Text: longer values are no reference field
_PLACEHOLDERS = frozenset({'notprovided', 'nonref', 'notavailable'})


def reference(value) -> str:
    """A reference field of the bank, or '' when it is empty, a placeholder or not a clean value."""
    if not isinstance(value, str):
        return ''
    value = value.strip()
    if not value or len(value) > MAX_TEXT or not value.isprintable() or value.casefold() in _PLACEHOLDERS:
        return ''
    return value


def text(value, limit: int = 500) -> str:
    """Free text from a file: one line, no control characters, limited length."""
    if not isinstance(value, str):
        return ''
    cleaned = ''.join(c if c.isprintable() else ' ' for c in value)
    return ' '.join(cleaned.split())[:limit]
