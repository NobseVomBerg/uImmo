"""The one place the version is written down.

APP_VERSION is shown in the footer and appended to static file URLs as a cache buster:
a change to the stylesheet or the script needs a new version to reach the browser.
SCHEMA_VERSION is the number stored in ``PRAGMA user_version`` of a client database.
"""
APP_VERSION = '0.1.0'
SCHEMA_VERSION = 1
SYSTEM_SCHEMA_VERSION = 1
