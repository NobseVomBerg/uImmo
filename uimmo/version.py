# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The one place the version is written down.

The scheme is MAJOR.MINOR.PATCH, the same as in uBuchhaltung:

* MAJOR - large releases and incompatible breaks. Raised by hand; ``SCHEMA_STEP`` and
  ``PATCH`` go back to 0 with it.
* MINOR - counts the changes to the database schema within the MAJOR. With EVERY schema
  change ``SCHEMA_STEP`` goes up by one, and the middle number of the version follows.
* PATCH - every other change to the app. Raised by hand; back to 0 with a schema change.

**A new version on ``main`` is the release**: the workflow ``.github/workflows/release.yml``
runs the tests and then creates the tag ``vMAJOR.MINOR.PATCH`` and the GitHub release. A push
without a new version (documentation, CI) releases nothing.

``APP_VERSION`` is shown on the info page and appended to static file URLs as a cache
buster: a change to the stylesheet or the script needs a new version to reach the browser.

``SCHEMA_VERSION`` is the number stored in ``PRAGMA user_version`` of a client database:
``MAJOR * 1000 + SCHEMA_STEP``. It rises with every schema change and with every MAJOR; a
database with a higher number than the app comes from a newer version and is not opened.
"""
MAJOR = 0
SCHEMA_STEP = 3      # +1 with every change to db/schema.py (the middle number); at most 999
PATCH = 2            # +1 with every other change to the app

SCHEMA_VERSION = MAJOR * 1000 + SCHEMA_STEP
APP_VERSION = f'{MAJOR}.{SCHEMA_STEP}.{PATCH}'
SYSTEM_SCHEMA_VERSION = 1
