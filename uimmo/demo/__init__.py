# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Demo mode: a user and two stocks with complete sets of made-up data.

``python main.py --demo`` calls :func:`ensure_demo` before the server starts. It creates the
user and the stocks once and never touches them again; to start over, delete the stock's
folder under ``data/clients/`` and the stock in the administration - or use a fresh data
directory (``--data``).

* ``DEMO_CLIENT`` is filled by code (:mod:`.flows`): one landlord, two years of bookings.
* ``FORMS_CLIENT`` is typed into the app's own forms (:mod:`.walk`): a house with a shop, a
  flat the owners live in, and flats in three condominiums with three property managers.

The sign-in for the demo is ``DEMO_USER`` with ``DEMO_PASSWORD`` below. It is a demo password:
change it or delete the user before the installation holds real data.
"""
from .. import system
from ..db import open_client

DEMO_USER = 'demo'
DEMO_PASSWORD = 'demo-2025'
DEMO_CLIENT = 'Demo Immobilien'
FORMS_CLIENT = 'Demo Familie Sommer'


def ensure_demo(forms: bool = True) -> str:
    """Create demo user, demo stocks and demo data if they are missing. Returns a note for the
    console. ``forms`` False leaves out the stock that is typed into the forms (it takes the
    better part of a minute)."""
    from . import flows
    system.init()
    client = next((c for c in system.list_clients() if c['Name'] == DEMO_CLIENT), None)
    user = next((u for u in system.list_users() if u['UserName'] == DEMO_USER), None)
    if client is not None and user is not None:
        return _ensure_forms(user['ID']) if forms else ''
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
    text = (f'Demodaten angelegt: Bestand „{DEMO_CLIENT}“, Benutzer „{DEMO_USER}“ '
            f'(Passwort siehe uimmo/demo/__init__.py).\n{note}')
    return text + ('\n' + _ensure_forms(user_id) if forms else '')


def _ensure_forms(user_id: int) -> str:
    """Create the second demo stock and enter it through the forms, unless it is there. Returns a note."""
    from . import walk
    if any(c['Name'] == FORMS_CLIENT for c in system.list_clients()):
        return ''
    client_id = system.create_client(FORMS_CLIENT, 'Erfundene Daten, über die Formulare eingegeben.')
    system.set_grant(user_id, client_id, 'write')
    try:
        done = walk.run(DEMO_USER, DEMO_PASSWORD, FORMS_CLIENT)
    except (walk.WalkError, walk.FormError) as error:
        return f'Bestand „{FORMS_CLIENT}“: Der Durchlauf über die Formulare brach ab: {error}'
    return f'Bestand „{FORMS_CLIENT}“ über die Formulare eingegeben.\n{walk.report(done)}'
