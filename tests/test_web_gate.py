# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The gate of the web layer: setup, login, session, CSRF, roles, client separation, no side effects of GET.

Everything runs through ``http.process`` without a socket; users and clients are made directly in the
system database. Names, passwords and data are made up.
"""
from urllib.parse import quote

import pytest

from tests.web_client import (PASSWORD, Client, admin, clean_state, counts, flash, get_paths, rows,  # noqa: F401
                              reader, site, stranger, writer, demo)
from uimmo import system
from uimmo.web import http

PROPERTY_FORM = {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Gate-1', 'LandArea': '500',
                 'LivingArea': '120', 'Country': 'Deutschland', 'ShareTotal': '10000', 'IsActive': '1'}


def _property_count(client_id) -> int:
    return counts(client_id)['Properties']


# ── first-time setup ─────────────────────────────────────────────────────────

@pytest.mark.parametrize('path', ['/', '/properties', '/login', '/contacts?id=1', '/settings/backup'])
def test_without_users_every_address_leads_to_setup(path):
    """With no user in the system every address except /setup redirects to /setup."""
    response = Client().get(path)
    assert (response.status, response.header('Location')) == (303, '/setup')


def test_without_users_a_post_leads_to_setup_too():
    """A POST before the setup is redirected as well, not processed."""
    response = Client().post('/properties/save', PROPERTY_FORM, csrf=False)
    assert (response.status, response.header('Location')) == (303, '/setup')


def test_setup_creates_administrator_and_first_client_and_signs_in():
    """POST /setup makes the administrator and the first client, opens a session and shows the start page."""
    browser = Client()
    assert browser.get('/setup').status == 200
    response = browser.post('/setup', {'username': 'first', 'display_name': 'First One', 'password': PASSWORD,
                                       'client': 'Own Houses'}, csrf=False)
    assert (response.status, response.header('Location')) == (303, '/')
    assert browser.cookie
    assert [(u['UserName'], u['IsAdmin']) for u in system.list_users()] == [('first', 1)]
    assert [c['Name'] for c in system.list_clients()] == ['Own Houses']
    assert browser.get('/').status == 200


def test_a_second_setup_leads_to_login():
    """Once a user exists, GET and POST /setup go to /login and create nothing."""
    system.create_user('someone', PASSWORD, is_admin=True)
    browser = Client()
    response = browser.get('/setup')
    assert (response.status, response.header('Location')) == (303, '/login')
    response = browser.post('/setup', {'username': 'intruder', 'password': PASSWORD, 'client': 'X'}, csrf=False)
    assert (response.status, response.header('Location')) == (303, '/login')
    assert [u['UserName'] for u in system.list_users()] == ['someone']


def test_setup_with_a_short_password_is_refused_and_creates_nothing():
    """A password under eight characters gives status 400 and no user."""
    response = Client().post('/setup', {'username': 'first', 'password': 'short', 'client': 'X'}, csrf=False)
    assert response.status == 400
    assert system.user_count() == 0


# ── login ────────────────────────────────────────────────────────────────────

def test_a_wrong_password_gives_401_and_no_cookie(site):
    """A wrong password is answered with 401 and sets no cookie."""
    system.create_user('anna', PASSWORD)
    browser = Client()
    response = browser.login('anna', 'wrong-password')
    assert response.status == 401
    assert response.header('Set-Cookie') is None
    assert not browser.cookie


def test_an_unknown_user_gives_the_same_401(site):
    """An unknown name looks like a wrong password."""
    system.create_user('anna', PASSWORD)
    response = Client().login('nobody', PASSWORD)
    assert response.status == 401
    assert response.header('Set-Cookie') is None


def test_the_right_password_redirects_with_a_hardened_cookie(site):
    """Login answers 303 to / with a session cookie that is HttpOnly and SameSite=Lax."""
    system.create_user('anna', PASSWORD)
    response = Client().login('anna')
    assert (response.status, response.header('Location')) == (303, '/')
    cookie = response.header('Set-Cookie')
    assert cookie.startswith('uimmo_session=') and 'HttpOnly' in cookie and 'SameSite=Lax' in cookie
    assert 'Secure' not in cookie


def test_the_cookie_is_secure_behind_an_https_proxy(site):
    """With X-Forwarded-Proto: https the cookie carries Secure."""
    system.create_user('anna', PASSWORD)
    response = Client().post('/login', {'username': 'anna', 'password': PASSWORD}, headers={'X-Forwarded-Proto': 'https'},
                             csrf=False)
    assert 'Secure' in response.header('Set-Cookie')


def test_after_five_failed_attempts_login_is_throttled(site):
    """The sixth attempt gets 429, and then even the right password is refused."""
    system.create_user('anna', PASSWORD)
    browser = Client()
    assert [browser.login('anna', 'wrong-password').status for _ in range(5)] == [401] * 5
    assert browser.login('anna', 'wrong-password').status == 429
    response = browser.login('anna')
    assert response.status == 429 and response.header('Set-Cookie') is None


def test_the_throttle_counts_per_user_name(site):
    """Failures for one name do not lock another one."""
    system.create_user('anna', PASSWORD)
    system.create_user('berta', PASSWORD)
    for _ in range(5):
        Client().login('anna', 'wrong-password')
    assert Client().login('berta').status == 303


def test_the_login_page_carries_the_next_address(site):
    """GET /login?next=/contacts puts the address in a hidden field of the form."""
    system.create_user('anna', PASSWORD)
    page = Client().get('/login?next=/contacts')
    assert page.status == 200
    assert '<input type="hidden" name="next" value="/contacts">' in page.text


def test_login_goes_on_to_the_next_address(site):
    """next=/contacts leads to /contacts after the login."""
    system.create_user('anna', PASSWORD)
    response = Client().login('anna', next_url='/contacts')
    assert response.header('Location') == '/contacts'


@pytest.mark.parametrize('target', ['//evil.example', 'https://evil.example', '/\\evil.example', 'evil.example/x',
                                    '/ok\r\nSet-Cookie: x=1', 'javascript:alert(1)'])
def test_login_never_leaves_the_application(site, target):
    """An external or malformed next value is replaced by /."""
    system.create_user('anna', PASSWORD)
    response = Client().login('anna', next_url=target)
    assert response.status == 303 and response.header('Location') == '/'


def test_the_login_page_of_a_signed_in_user_leads_to_the_start_page(admin):
    """GET /login with a session redirects to /."""
    response = admin.get('/login')
    assert (response.status, response.header('Location')) == (303, '/')


# ── without a session ────────────────────────────────────────────────────────

def test_a_page_without_session_leads_to_login_with_the_address(site):
    """GET /properties without a cookie redirects to /login?next=<the address>."""
    system.create_user('anna', PASSWORD)
    response = Client().get('/properties')
    assert (response.status, response.header('Location')) == (303, '/login?next=%2Fproperties')


def test_the_next_address_keeps_the_query(site):
    """The whole address, query included, is quoted into next."""
    system.create_user('anna', PASSWORD)
    response = Client().get('/properties?id=3&kind=tops')
    assert response.header('Location') == '/login?next=' + quote('/properties?id=3&kind=tops', safe='')


def test_the_start_page_without_session_leads_to_a_plain_login(site):
    """The start page needs no next value."""
    system.create_user('anna', PASSWORD)
    assert Client().get('/').header('Location') == '/login'


def test_a_post_without_session_gives_401(site):
    """POST /properties/save without a cookie is answered 401 and changes nothing."""
    system.create_user('anna', PASSWORD)
    response = Client().post('/properties/save', PROPERTY_FORM, csrf=False)
    assert response.status == 401
    assert _property_count(site.a) == 0


def test_a_forged_cookie_is_no_session(site):
    """A cookie value that was never issued opens nothing."""
    system.create_user('anna', PASSWORD)
    browser = Client()
    browser.cookie = 'forged-token-value'
    assert browser.get('/properties').status == 303
    assert browser.post('/properties/save', PROPERTY_FORM, csrf=False).status == 401


def test_the_json_interface_answers_401_not_a_redirect(site):
    """GET /api/v1/properties without a session gives JSON 401."""
    system.create_user('anna', PASSWORD)
    response = Client().get('/api/v1/properties')
    assert response.status == 401 and response.header('Content-Type').startswith('application/json')


# ── CSRF and origin ──────────────────────────────────────────────────────────

def test_a_post_without_token_gives_403(writer, site):
    """A POST of a session without the CSRF token is refused and changes nothing."""
    assert writer.post('/properties/save', PROPERTY_FORM, csrf=False).status == 403
    assert _property_count(site.a) == 0


def test_a_post_with_a_wrong_token_gives_403(writer, site):
    """A wrong token is refused."""
    assert writer.post('/properties/save', PROPERTY_FORM, csrf='not-the-token').status == 403
    assert _property_count(site.a) == 0


def test_a_post_with_the_right_token_goes_through(writer, site):
    """The session's own token is accepted: the property is saved and the answer redirects."""
    response = writer.post('/properties/save', PROPERTY_FORM)
    assert response.status == 303 and response.header('Location').startswith('/properties?id=')
    assert _property_count(site.a) == 1


def test_the_token_may_come_as_a_header(writer, site):
    """X-CSRF-Token works instead of the form field."""
    response = writer.post('/properties/save', PROPERTY_FORM, csrf=False, headers={'X-CSRF-Token': writer.csrf})
    assert response.status == 303
    assert _property_count(site.a) == 1


def test_the_token_of_another_session_does_not_fit(writer, reader, site):
    """Each session has its own token: the token of the reader is no good for the writer."""
    assert writer.csrf != reader.csrf
    assert writer.post('/properties/save', PROPERTY_FORM, csrf=reader.csrf).status == 403


def test_a_foreign_origin_gives_403(writer, site):
    """An Origin header with another host than the Host header is refused, token or not."""
    response = writer.post('/properties/save', PROPERTY_FORM, headers={'Origin': 'http://evil.example'})
    assert response.status == 403
    assert _property_count(site.a) == 0


def test_the_same_origin_is_fine(writer, site):
    """Origin equal to the Host header passes."""
    response = writer.post('/properties/save', PROPERTY_FORM, headers={'Origin': f'http://{writer.host}'})
    assert response.status == 303
    assert _property_count(site.a) == 1


def test_a_null_origin_gives_403(writer, site):
    """Origin: null (a sandboxed page) is refused."""
    assert writer.post('/properties/save', PROPERTY_FORM, headers={'Origin': 'null'}).status == 403


def test_the_forwarded_host_counts_for_the_origin(writer, site):
    """Behind a proxy the origin is compared with X-Forwarded-Host."""
    response = writer.post('/properties/save', PROPERTY_FORM,
                           headers={'Origin': 'https://immo.example', 'X-Forwarded-Host': 'immo.example'})
    assert response.status == 303


def test_a_foreign_origin_is_refused_even_at_the_login(site):
    """POST /login from another origin gives 403 and no session."""
    system.create_user('anna', PASSWORD)
    browser = Client()
    response = browser.post('/login', {'username': 'anna', 'password': PASSWORD}, headers={'Origin': 'http://evil.example'},
                            csrf=False)
    assert response.status == 403 and not browser.cookie


# ── logout ───────────────────────────────────────────────────────────────────

def test_logout_ends_the_session(admin):
    """After POST /logout the old cookie leads to /login again."""
    old_cookie = admin.cookie
    response = admin.post('/logout')
    assert (response.status, response.header('Location')) == (303, '/login')
    assert 'Max-Age=0' in response.header('Set-Cookie')
    again = Client()
    again.cookie = old_cookie
    result = again.get('/properties')
    assert result.status == 303 and result.header('Location').startswith('/login')


def test_logout_needs_the_token(admin):
    """POST /logout without a token is refused and the session stays."""
    assert admin.post('/logout', csrf=False).status == 403
    assert admin.get('/properties').status == 200


# ── roles ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('path', ['/', '/properties', '/contacts', '/transactions', '/documents', '/settings'])
def test_a_reader_sees_the_pages(reader, path):
    """A user with the role 'read' gets status 200 on the pages."""
    assert reader.get(path).status == 200


def test_a_reader_cannot_save(reader, site):
    """POST /properties/save as a reader gives 403 and saves nothing."""
    assert reader.post('/properties/save', PROPERTY_FORM).status == 403
    assert _property_count(site.a) == 0


def test_a_reader_gets_no_form_buttons(reader):
    """The page of a reader shows 'nur lesen' and no save button."""
    page = reader.get('/properties')
    assert 'nur lesen' in page.text and 'Speichern' not in page.text


def test_a_non_administrator_cannot_open_the_user_list(writer):
    """GET /admin/users as a writer gives 403."""
    assert writer.get('/admin/users').status == 403
    assert writer.get('/admin/clients').status == 403


def test_a_non_administrator_cannot_save_users_or_clients(writer):
    """The admin routes refuse POSTs of a non-administrator."""
    assert writer.post('/admin/users/save', {'UserName': 'sneaky', 'Password': PASSWORD, 'IsAdmin': '1'}).status == 403
    assert writer.post('/admin/clients/save', {'Name': 'Sneaky'}).status == 403
    assert [u['UserName'] for u in system.list_users()] == ['writer']


def test_a_non_administrator_cannot_use_the_sql_console(writer, site):
    """POST /settings/sql as a writer gives 403 and runs nothing."""
    response = writer.post('/settings/sql', {'sql': 'DELETE FROM Settings', 'write': '1'})
    assert response.status == 403


def test_an_administrator_opens_the_admin_pages(admin):
    """The same addresses work for an administrator."""
    assert admin.get('/admin/users').status == 200
    assert admin.get('/admin/clients').status == 200


def test_a_user_without_a_grant_is_sent_to_no_client(stranger):
    """GET / without any client leads to /no-client, which explains it."""
    response = stranger.get('/')
    assert (response.status, response.header('Location')) == (303, '/no-client')
    assert stranger.get('/no-client').status == 200


def test_a_user_without_a_grant_cannot_post(stranger, site):
    """A POST to a client route without a client is refused with 403."""
    assert stranger.post('/properties/save', PROPERTY_FORM).status == 403
    assert _property_count(site.a) == 0


def test_a_grant_taken_away_ends_the_access(writer, site):
    """When the grant is removed the next request already finds no client."""
    assert writer.get('/properties').status == 200
    system.set_grant(writer.user_id, site.a, None)
    assert writer.get('/properties').header('Location') == '/no-client'


def test_an_inactive_client_is_not_reachable(writer, site):
    """A deactivated client counts as no client."""
    system.update_client(site.a, 'A', '', False)
    assert writer.get('/properties').header('Location') == '/no-client'


def test_a_deactivated_user_loses_the_session(writer):
    """Deactivating a user ends their sessions."""
    system.create_user('boss', PASSWORD, is_admin=True)
    system.update_user(writer.user_id, 'Writer', False, False)
    assert writer.get('/properties').header('Location').startswith('/login')


# ── client separation ────────────────────────────────────────────────────────

def test_data_of_one_client_is_not_shown_for_another(admin, site):
    """A property made in client A is not on the list after switching to client B, and is back on switching to A."""
    assert admin.post('/properties/save', PROPERTY_FORM).status == 303
    assert 'Gate-1' in admin.get('/properties').text
    assert admin.post('/switch-client', {'client': site.b}).status == 303
    assert 'Gate-1' not in admin.get('/properties').text
    assert _property_count(site.b) == 0
    admin.post('/switch-client', {'client': site.a})
    assert 'Gate-1' in admin.get('/properties').text


def test_a_save_after_switching_lands_in_the_other_client(admin, site):
    """What is saved after a switch is stored in client B only."""
    admin.post('/switch-client', {'client': site.b})
    admin.post('/properties/save', PROPERTY_FORM)
    assert (_property_count(site.a), _property_count(site.b)) == (0, 1)


def test_a_user_cannot_switch_to_a_client_without_a_grant(writer, site):
    """The session of a user without a grant for B stays with A."""
    other = Client()
    owner = system.create_user('owner', PASSWORD, is_admin=True)
    for client_id in (site.a, site.b):
        system.set_grant(owner, client_id, 'write')
    other.login('owner')
    other.post('/properties/save', {**PROPERTY_FORM, 'Abbreviation': 'Owner-A'})
    other.post('/switch-client', {'client': site.b})
    other.post('/properties/save', {**PROPERTY_FORM, 'Abbreviation': 'Owner-B'})
    assert writer.post('/switch-client', {'client': site.b}).status == 303
    page = writer.get('/properties').text
    assert 'Owner-A' in page and 'Owner-B' not in page
    assert writer.post('/properties/save', {**PROPERTY_FORM, 'Abbreviation': 'Writer-1'}).status == 303
    assert rows(site.a, 'SELECT Abbreviation FROM Properties ORDER BY ID') == [('Owner-A',), ('Writer-1',)]
    assert rows(site.b, 'SELECT Abbreviation FROM Properties') == [('Owner-B',)]


def test_switching_to_an_unknown_client_changes_nothing(admin, site):
    """A client number that does not exist or is no number leaves the session where it is."""
    admin.post('/properties/save', PROPERTY_FORM)
    for value in ('9999', 'abc', '', '-1', '1 OR 1=1'):
        assert admin.post('/switch-client', {'client': value}).status == 303
        assert 'Gate-1' in admin.get('/properties').text


# ── no GET changes data ──────────────────────────────────────────────────────

def _fetch_all(browser, suffix: str = '') -> dict:
    return {path: browser.get(path + suffix).status for path in get_paths()}


def test_no_get_route_changes_data(demo, site):
    """Every GET address, opened as administrator on the demo data, answers 200, 303 or 404 and leaves every table as it was."""
    before = counts(site.a)
    answers = _fetch_all(demo)
    assert {path: status for path, status in answers.items() if status not in (200, 303, 404)} == {}
    assert counts(site.a) == before


def test_no_get_route_with_an_id_changes_data(demo, site):
    """The same with ?id=1, which opens the first record on every list page."""
    before = counts(site.a)
    answers = _fetch_all(demo, '?id=1')
    assert {path: status for path, status in answers.items() if status not in (200, 303, 404)} == {}
    assert counts(site.a) == before


def test_no_get_route_changes_data_without_a_period(demo, site):
    """The same with the period 'all years' set through the address."""
    before = counts(site.a)
    answers = _fetch_all(demo, '?year=all')
    assert {path: status for path, status in answers.items() if status not in (200, 303, 404)} == {}
    assert counts(site.a) == before


def test_every_route_is_a_get_or_a_post(demo):
    """The route table knows only GET and POST: nothing else can change data behind the gate's back."""
    assert {method for method, _ in http.ROUTES} == {'GET', 'POST'}


def test_every_post_route_refuses_a_get(demo):
    """A GET on a POST-only address answers 405 (or 404 for the file-less ones), never runs the handler."""
    gets = set(get_paths())
    posts = sorted(path for method, path in http.ROUTES if method == 'POST' and path not in gets)
    assert posts
    before = counts(demo.client_id)
    answers = {path: demo.get(path).status for path in posts}
    assert {path: status for path, status in answers.items() if status != 405} == {}
    assert counts(demo.client_id) == before
