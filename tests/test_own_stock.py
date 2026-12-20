# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Using the app for one's own properties needs no "Kunde".

Clients are for a property manager who works for others. Whoever manages his own houses gets a
stock of his own ("Eigener Bestand"): the first-time setup makes it without asking, and an
administrator who has no stock yet makes it with one click instead of running into menus that
lead nowhere. Technically it is a client like any other. Names and passwords are made up.
"""
import re
from pathlib import Path

from tests.web_client import PASSWORD, Client, clean_state, site, stranger, value  # noqa: F401
from uimmo import system
from uimmo.web import pages_auth

OWN = pages_auth.OWN_STOCK


def administrator(name: str = 'chief', grants: dict = None) -> Client:
    user_id = system.create_user(name, PASSWORD, name.title(), is_admin=True)
    for client_id, role in (grants or {}).items():
        system.set_grant(user_id, client_id, role)
    browser = Client()
    assert browser.login(name).status == 303
    browser.user_id = user_id
    return browser


def clients_of(browser) -> list:
    return [(client['Name'], client['Role']) for client in system.clients_of_user(system.get_user(browser.user_id))]


# ── first-time setup ─────────────────────────────────────────────────────────

def test_setup_without_a_name_makes_the_own_stock(clean_state):
    browser = Client()
    done = browser.post('/setup', {'username': 'erste', 'display_name': 'Erste', 'password': PASSWORD}, csrf=False)
    assert (done.status, done.header('Location')) == (303, '/')
    assert [client['Name'] for client in system.list_clients()] == [OWN]
    user = next(user for user in system.list_users() if user['UserName'] == 'erste')
    assert [(client['Name'], client['Role']) for client in system.clients_of_user(user)] == [(OWN, 'write')]
    assert browser.get('/').status == 200 and browser.get('/properties').status == 200


def test_setup_with_a_name_uses_it(clean_state):
    Client().post('/setup', {'username': 'erste', 'password': PASSWORD, 'client': '  Hausverwaltung Muster  '}, csrf=False)
    assert [client['Name'] for client in system.list_clients()] == ['Hausverwaltung Muster']


def test_the_setup_page_does_not_ask_for_a_client(clean_state):
    """The name is optional and explained; nobody has to invent a "Kunde" for his own houses."""
    page = Client().get('/setup').text
    assert 'ersten Kunden an' not in page and 'Name des ersten Kunden' not in page
    field = re.search(r'<input[^>]*name="client"[^>]*>', page).group(0)
    assert 'required' not in field
    assert 'Eigener Bestand' in page and 'Hausverwaltung' in page


# ── an administrator without a stock ─────────────────────────────────────────

def test_without_a_stock_an_administrator_is_offered_to_make_his_own(site):
    """The menus lead here: a page that says what is missing and offers the one click, not a list of clients."""
    chief = administrator()
    assert chief.get('/properties').header('Location') == '/no-client'
    response = chief.get('/no-client')
    assert response.status == 200
    assert re.search(r'<form[^>]*action="/own-client"[^>]*method="post"|<form[^>]*method="post"[^>]*action="/own-client"',
                     response.text)
    assert 'Eigenen Bestand anlegen' in response.text and 'href="/admin/clients"' in response.text


def test_one_click_makes_the_own_stock_and_opens_it(site):
    chief = administrator()
    chief.get('/no-client')
    done = chief.post('/own-client', {})
    assert (done.status, done.header('Location')) == (303, '/')
    assert clients_of(chief) == [(OWN, 'write')]
    assert chief.get('/').status == 200 and chief.get('/properties').status == 200
    assert chief.get('/no-client').status in (200, 303)


def test_the_own_stock_is_nobody_elses(site):
    """Another administrator does not get it by being an administrator, and the clients of others stay closed."""
    chief = administrator()
    other = administrator('other')
    chief.post('/own-client', {})
    assert clients_of(other) == []
    assert clients_of(chief) == [(OWN, 'write')]


def test_a_second_own_stock_gets_a_name_of_its_own(site):
    first, second, third = administrator('first'), administrator('second'), administrator('third')
    for browser in (first, second, third):
        assert browser.post('/own-client', {}).status == 303
    assert clients_of(first) == [(OWN, 'write')]
    assert clients_of(second) == [(f'{OWN} (second)', 'write')]
    assert clients_of(third) == [(f'{OWN} (third)', 'write')]


def test_a_taken_name_with_the_user_name_is_counted_on(site):
    system.create_client(OWN)
    system.create_client(f'{OWN} (chief)')
    chief = administrator()
    chief.post('/own-client', {})
    assert clients_of(chief) == [(f'{OWN} (chief) 2', 'write')]


def test_who_has_a_stock_gets_no_second_one_by_accident(site):
    chief = administrator(grants={site.a: 'read'})
    before = len(system.list_clients())
    assert chief.post('/own-client', {}).status == 303
    assert len(system.list_clients()) == before and clients_of(chief) == [('A', 'read')]


def test_only_a_post_of_an_administrator_makes_a_stock(site, stranger):
    before = len(system.list_clients())
    assert stranger.post('/own-client', {}).status == 403
    assert administrator().get('/own-client').status in (404, 405)
    assert Client().post('/own-client', {}, csrf=False).status == 401               # not signed in
    assert len(system.list_clients()) == before


def test_a_user_without_rights_is_told_to_ask_and_gets_no_button(stranger):
    page = stranger.get('/no-client')
    assert page.status == 200 and '/own-client' not in page.text
    assert 'Administrator' in page.text


# ── the wording ──────────────────────────────────────────────────────────────

def test_the_clients_page_says_who_needs_clients(site):
    page = administrator().get('/admin/clients').text
    assert 'Hausverwaltung' in page and 'eigene Immobilien' in page


#: Where the app may say "Kunde": numbers on receipts, and the sentences that explain what a
#: property manager does with several stocks.
CUSTOMER_WORDS = ('Kundennummer', 'Kunden-, Rechnungs-', 'ihres ersten Kunden', 'je Kunde ein', 'der Name des Kunden')


def test_the_app_says_bestand_and_names_customers_only_for_a_property_manager():
    """Every German text of the app calls the thing one works in a "Bestand". "Kunde" is left for the
    few places that speak of a property manager and his customers."""
    package = Path(__file__).resolve().parent.parent / 'uimmo'
    files = sorted(package.rglob('*.py')) + sorted((package / 'web' / 'static').glob('*.js'))
    assert len(files) > 40
    stray = [f'{path.relative_to(package)}:{number}: {line.strip()}'
             for path in files for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1)
             if re.search(r'Kunde|Mandant(?!s?referenz)', line) and not any(word in line for word in CUSTOMER_WORDS)]
    assert stray == []


def test_the_messages_of_the_gate_speak_of_the_stock(site, stranger):
    reader_id = system.create_user('leser', PASSWORD)
    system.set_grant(reader_id, site.a, 'read')
    reader = Client()
    reader.login('leser')
    refused = reader.post('/properties/save', {'Abbreviation': 'X'})
    assert refused.status == 403 and 'Für diesen Bestand hast Du nur Lesezugriff.' in refused.text
    missing = stranger.get('/properties', headers={'Accept': 'application/json'})
    assert missing.status == 403 and 'Kein Bestand freigegeben.' in missing.text
    assert 'Kein Bestand freigegeben' in stranger.get('/no-client').text
