# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Texts of the user interface.

The interface is German, and the German text is the key: ``t('Speichern')`` returns
``'Speichern'`` unless a translation table for the active language says otherwise. A second
language is a dict in ``TABLES`` and a call to ``set_language`` - no page has to change.
Sentences with values in them (messages, validation errors) are not covered yet.
"""

TABLES = {
    'de': {},
    # 'en': {'Speichern': 'Save', 'Löschen': 'Delete', ...}
}
_active = TABLES['de']


def set_language(code: str) -> None:
    global _active
    _active = TABLES.get(code, TABLES['de'])


def t(text: str) -> str:
    return _active.get(text, text)
