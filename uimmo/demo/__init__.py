# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Demo mode: a user, a client and a complete set of made-up data.

``python main.py --demo`` calls :func:`ensure_demo` before the server starts. It creates the
user and the client once and never touches them again; to start over, delete the client's
folder under ``data/clients/`` and the demo client in the client administration - or use a
fresh data directory (``--data``).

The sign-in for the demo is ``DEMO_USER`` with ``DEMO_PASSWORD`` below. It is a demo password:
change it or delete the user before the installation holds real data.
"""
from .. import system
from ..db import open_client

DEMO_USER = 'demo'
DEMO_PASSWORD = 'demo-2025'
DEMO_CLIENT = 'Demo Immobilien'


def ensure_demo() -> str:
    """Create demo user, demo client and demo data if they are missing. Returns a note for the console."""
    from . import flows
    system.init()
    client = next((c for c in system.list_clients() if c['Name'] == DEMO_CLIENT), None)
    user = next((u for u in system.list_users() if u['UserName'] == DEMO_USER), None)
    if client is not None and user is not None:
        return ''
    if user is None:
        # the very first user of an installation has to be an administrator
        user_id = system.create_user(DEMO_USER, DEMO_PASSWORD, 'Demo', is_admin=system.user_count() == 0)
    else:
        user_id = user['ID']
    if client is None:
        client_id = system.create_client(DEMO_CLIENT, 'Erfundene Daten zum Ausprobieren.')
        with open_client(client_id, DEMO_USER) as db:
            stats = flows.build(db)
        note = flows.report(stats)
    else:
        client_id, note = client['ID'], ''
    system.set_grant(user_id, client_id, 'write')
    return (f'Demodaten angelegt: Bestand „{DEMO_CLIENT}“, Benutzer „{DEMO_USER}“ '
            f'(Passwort siehe uimmo/demo/__init__.py).\n{note}')
