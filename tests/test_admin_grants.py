# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Grants decide who sees the data of a client - for administrators too.

An administrator may manage users, clients and grants. The data of a client he opens only with a
grant, like everybody else: "kein Zugriff" in the user form means no access. He can give himself
a grant, so this is no wall against him - it keeps a client out of his way and off his screen.
Names and passwords are made up.
"""
import re

import pytest

from tests.web_client import PASSWORD, Client, clean_state, rows, site, value  # noqa: F401
from uimmo import system
from uimmo.demo import DEMO_CLIENT, DEMO_USER, ensure_demo

JSON = {'Accept': 'application/json'}
PROPERTY_FORM = {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Grant-1', 'LandArea': '500',
                 'LivingArea': '120', 'Country': 'Deutschland', 'ShareTotal': '10000', 'IsActive': '1'}


def administrator(name: str = 'chief', grants: dict = None) -> Client:
    """A signed-in administrator with exactly the given grants ``{client id: role}``."""
    user_id = system.create_user(name, PASSWORD, name.title(), is_admin=True)
    for client_id, role in (grants or {}).items():
        system.set_grant(user_id, client_id, role)
    browser = Client()
    assert browser.login(name).status == 303
    browser.user_id = user_id
    return browser


def selected_role(page: str, field: str) -> str:
    """The role chosen in the select ``field`` of a form page ('' for "kein Zugriff")."""
    select = re.search(rf'<select[^>]*name="{field}"[^>]*>(.*?)</select>', page, re.S).group(1)
    chosen = re.search(r'<option[^>]*value="([^"]*)"[^>]*selected', select)
    return chosen.group(1) if chosen else ''


# ── no grant, no data ────────────────────────────────────────────────────────

def test_an_administrator_without_a_grant_has_no_client(site):
    chief = administrator()
    assert system.clients_of_user(system.get_user(chief.user_id)) == []


@pytest.mark.parametrize('path', ['/', '/properties', '/transactions', '/documents', '/settings', '/settings/data'])
def test_an_administrator_without_a_grant_opens_no_page_of_a_client(site, path):
    chief = administrator()
    response = chief.get(path)
    assert response.status == 303 and response.header('Location') == '/no-client'
    assert chief.get(path, headers=JSON).status == 403


def test_an_administrator_without_a_grant_writes_nothing(site):
    chief = administrator()
    assert chief.post('/properties/save', PROPERTY_FORM).status == 403
    assert chief.post('/settings/sql', {'sql': 'SELECT 1'}).status == 403
    assert value(site.a, 'SELECT COUNT(*) FROM Properties') == 0


def test_an_administrator_sees_only_the_clients_granted_to_him(site):
    """Granted B, not A: B is the client he works in, and A is not offered."""
    chief = administrator(grants={site.b: 'write'})
    names = [client['Name'] for client in system.clients_of_user(system.get_user(chief.user_id))]
    assert names == ['B']
    assert chief.post('/properties/save', PROPERTY_FORM).status == 303
    assert value(site.b, 'SELECT COUNT(*) FROM Properties') == 1
    assert value(site.a, 'SELECT COUNT(*) FROM Properties') == 0


def test_an_administrator_with_a_read_grant_cannot_write(site):
    chief = administrator(grants={site.a: 'read'})
    assert chief.get('/properties').status == 200
    assert chief.post('/properties/save', PROPERTY_FORM).status == 403


# ── what an administrator keeps without a grant ──────────────────────────────

@pytest.mark.parametrize('path', ['/admin/users', '/admin/clients', '/settings/about'])
def test_an_administrator_without_a_grant_still_manages_users_and_clients(site, path):
    assert administrator().get(path).status == 200


def test_without_a_client_an_administrator_is_shown_what_to_do(site):
    """Not a dead end: the page offers his own stock and the way to the clients (tests/test_own_stock.py)."""
    response = administrator().get('/no-client')
    assert response.status == 200 and '/own-client' in response.text and '/admin/clients' in response.text


# ── the forms ────────────────────────────────────────────────────────────────

def test_no_access_chosen_in_the_user_form_takes_the_client_away(site):
    """The case that started this: an administrator set to "kein Zugriff" does not see the client."""
    chief = administrator(grants={site.a: 'write'})
    second = administrator('second', grants={site.a: 'write'})
    assert second.get('/properties').status == 200
    saved = chief.post('/admin/users/save', {'id': str(second.user_id), 'DisplayName': 'Second', 'IsAdmin': '1',
                                             'IsActive': '1', f'client_{site.a}': '', f'client_{site.b}': ''})
    assert saved.status == 303
    assert second.get('/properties').header('Location') == '/no-client'


def test_the_user_form_shows_the_grants_an_administrator_has(site):
    chief = administrator(grants={site.a: 'read'})
    page = chief.get(f'/admin/users?id={chief.user_id}').text
    assert selected_role(page, f'client_{site.a}') == 'read'
    assert selected_role(page, f'client_{site.b}') == ''


def test_the_forms_no_longer_promise_administrators_every_client(site):
    chief = administrator()
    for path in (f'/admin/users?id={chief.user_id}', '/admin/users?new=1'):
        page = chief.get(path).text
        assert 'immer Zugriff auf alle Kunden' not in page and 'sieht alle Kunden' not in page
        assert 'nur mit Freigabe' in page


def test_a_new_client_is_offered_to_its_creator_for_writing(site):
    """Who creates a client usually wants to work in it: his own row is preselected, the others are not."""
    chief = administrator()
    other = system.create_user('other', PASSWORD)
    page = chief.get('/admin/clients?new=1').text
    assert selected_role(page, f'user_{chief.user_id}') == 'write'
    assert selected_role(page, f'user_{other}') == ''


def test_a_client_created_with_the_preselection_is_open_to_its_creator(site):
    chief = administrator()
    saved = chief.post('/admin/clients/save', {'Name': 'Eigene Immobilien', 'IsActive': '1',
                                               f'user_{chief.user_id}': 'write'})
    assert saved.status == 303
    assert [client['Name'] for client in system.clients_of_user(system.get_user(chief.user_id))] == ['Eigene Immobilien']
    assert chief.get('/properties').status == 200


# ── first-time setup and demo ────────────────────────────────────────────────

def test_setup_grants_the_first_administrator_the_first_client(clean_state):
    browser = Client()
    done = browser.post('/setup', {'username': 'erste', 'display_name': 'Erste', 'password': PASSWORD,
                                   'client': 'Mein Bestand'}, csrf=False)
    assert done.status == 303
    user = next(user for user in system.list_users() if user['UserName'] == 'erste')
    assert [(client['Name'], client['Role']) for client in system.clients_of_user(user)] == [('Mein Bestand', 'write')]
    assert browser.get('/').status == 200


def test_the_demo_data_belong_to_the_demo_user_not_to_every_administrator(clean_state):
    """A second administrator beside the demo user does not get the demo client by being an administrator."""
    ensure_demo(forms=False)
    chief = administrator()
    demo_user = next(user for user in system.list_users() if user['UserName'] == DEMO_USER)
    assert [client['Name'] for client in system.clients_of_user(demo_user)] == [DEMO_CLIENT]
    assert system.clients_of_user(system.get_user(chief.user_id)) == []


# ── the settings of the client one works in ──────────────────────────────────

def test_the_settings_say_which_client_they_are_for(site):
    """The first tab is not called like the list of clients beside it, and the page names the client."""
    chief = administrator(grants={site.a: 'write'})
    page = chief.get('/settings').text
    labels = re.findall(r'<a[^>]*href="(/settings[^"]*|/admin/[^"]*)"[^>]*>([^<]+)</a>', page)
    assert re.search(r'<span[^>]*class="activePage"[^>]*>Allgemein</span>', page)       # the tab one is on
    assert ('/admin/clients', 'Bestände') in labels
    assert not [label for _, label in labels if 'Kunde' in label]
    assert 'Einstellungen für A' in page and 'für den Bestand, in dem Du gerade arbeitest' in page
