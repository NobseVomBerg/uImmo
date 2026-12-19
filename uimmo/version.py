# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The one place the version is written down.

APP_VERSION is shown on the info page and appended to static file URLs as a cache buster:
a change to the stylesheet or the script needs a new version to reach the browser.
SCHEMA_VERSION is the number stored in ``PRAGMA user_version`` of a client database.
"""
APP_VERSION = '0.1.2'
SCHEMA_VERSION = 1
SYSTEM_SCHEMA_VERSION = 1
