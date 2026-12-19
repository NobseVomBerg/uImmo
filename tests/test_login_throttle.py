# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The login throttle: failures are counted per user name and by nothing the sender can choose.

The first tests go through ``http.process`` like a browser would; the later ones call ``system``
directly with a clock and a password check of their own, so that no test waits or hashes for long.
Names and passwords are made up.
"""
import threading
import time

import pytest

from tests.web_client import PASSWORD, Client, clean_state, site, writer  # noqa: F401
from uimmo import system


def attempt(name: str, password: str = 'wrong-password', address: str = None):
    """One login like a script would send it: a fresh client each time, with any address it likes to claim."""
    headers = {'X-Forwarded-For': address} if address else None
    return Client().post('/login', {'username': name, 'password': password}, headers=headers, csrf=False)


@pytest.fixture
def clock(monkeypatch):
    """A clock the test moves by hand."""
    moment = [1000.0]
    monkeypatch.setattr(system.time, 'monotonic', lambda: moment[0])
    return moment


@pytest.fixture
def no_hashing(monkeypatch):
    """Every password is wrong, at once. Returns the list of checks that were made."""
    checked = []

    def check(password, stored):
        checked.append(password)
        return False
    monkeypatch.setattr(system, 'check_password', check)
    return checked


# ── what a request can claim ─────────────────────────────────────────────────

def test_a_claimed_address_does_not_give_fresh_attempts(site):
    """Five failures lock the name even when every request names another X-Forwarded-For."""
    system.create_user('anna', PASSWORD)
    statuses = [attempt('anna', address=f'203.0.113.{number}').status for number in range(1, 6)]
    assert statuses == [401] * 5
    assert attempt('anna', address='203.0.113.99').status == 429
    assert attempt('anna').status == 429


def test_the_right_password_does_not_pass_a_lock_under_another_address(site):
    """While the name is locked, the right password is refused whatever address the request claims."""
    system.create_user('anna', PASSWORD)
    for _ in range(5):
        attempt('anna')
    response = attempt('anna', PASSWORD, address='198.51.100.7')
    assert response.status == 429 and response.header('Set-Cookie') is None


@pytest.mark.parametrize('spelling', ['Anna', 'ANNA', ' anna ', 'aNNa'])
def test_another_spelling_of_the_name_is_the_same_count(site, spelling):
    """Upper case and blanks around the name do not open a second count."""
    system.create_user('anna', PASSWORD)
    for _ in range(3):
        attempt('anna')
    for _ in range(2):
        attempt(spelling)
    assert attempt('anna', PASSWORD).status == 429


def test_a_wrong_current_password_in_the_settings_does_not_lock_the_login(writer):
    """Changing the password has a count of its own: it is throttled, the login stays open."""
    for _ in range(system.THROTTLE_AFTER):
        writer.post('/settings/password', {'current': 'wrong-password', 'new': 'Another-Passw0rd'})
    refused = writer.post('/settings/password', {'current': PASSWORD, 'new': 'Another-Passw0rd'})
    assert refused.status != 303 or refused.header('Location') != '/login'      # locked: nothing was changed
    assert Client().login('writer').status == 303                              # the old password still signs in


# ── counting ─────────────────────────────────────────────────────────────────

def test_a_success_forgets_the_failures(site):
    """Four failures, one success, four failures: the name was never locked."""
    system.create_user('anna', PASSWORD)
    for _ in range(4):
        assert system.verify_login('anna', 'wrong-password') is None
    assert system.verify_login('anna', PASSWORD) is not None
    for _ in range(4):
        assert system.verify_login('anna', 'wrong-password') is None
    assert not system.login_locked('anna')
    assert system.verify_login('anna', PASSWORD) is not None


def test_the_lock_ends_after_its_time_and_one_more_failure_brings_it_back(site, clock):
    """Locked for THROTTLE_SECONDS; after that the right password works, a wrong one locks again at once."""
    system.create_user('anna', PASSWORD)
    for _ in range(system.THROTTLE_AFTER):
        system.verify_login('anna', 'wrong-password')
    assert system.login_locked('anna')
    clock[0] += system.THROTTLE_SECONDS - 1
    assert system.login_locked('anna') and system.verify_login('anna', PASSWORD) is None
    clock[0] += 2
    assert not system.login_locked('anna')
    assert system.verify_login('anna', 'wrong-password') is None
    assert system.login_locked('anna')
    clock[0] += system.THROTTLE_SECONDS + 1
    assert system.verify_login('anna', PASSWORD) is not None


def test_attempts_during_a_lock_are_not_checked_and_do_not_extend_it(clock, no_hashing):
    """While locked no password is compared, and the lock ends when it was set to end."""
    for _ in range(system.THROTTLE_AFTER):
        system.verify_login('anna', 'guess')
    for _ in range(50):
        clock[0] += 0.5
        system.verify_login('anna', 'guess')
    assert len(no_hashing) == system.THROTTLE_AFTER
    clock[0] += 6                                     # 25 s of attempts plus 6 s: past the 30 s of the lock
    assert not system.login_locked('anna')


def test_old_failures_are_forgotten(clock, no_hashing):
    """Four failures today and four much later are not eight in a row."""
    for _ in range(4):
        system.verify_login('anna', 'guess')
    clock[0] += system.THROTTLE_FORGET + 1
    for _ in range(4):
        system.verify_login('anna', 'guess')
    assert not system.login_locked('anna')


def test_attempts_at_the_same_moment_get_no_more_than_the_free_guesses(monkeypatch):
    """Twenty guesses sent at once: only THROTTLE_AFTER of them reach the password check."""
    checked, gate = [], threading.Event()

    def slow_check(password, stored):
        checked.append(password)
        gate.wait(5)                                  # hold every check open until all requests are in
        return False
    monkeypatch.setattr(system, 'check_password', slow_check)
    threads = [threading.Thread(target=system.verify_login, args=('anna', f'guess-{number}')) for number in range(20)]
    for thread in threads:
        thread.start()
    time.sleep(0.2)
    gate.set()
    for thread in threads:
        thread.join(10)
    assert len(checked) == system.THROTTLE_AFTER
    assert system.login_locked('anna')


# ── the table of failures stays small ────────────────────────────────────────

@pytest.mark.parametrize('name', ['', 'a', 'x' * 41, 'x' * 100_000, 'anna müller', 'anna|', 'änna', 'a b'])
def test_a_name_no_user_can_have_is_refused_without_being_remembered(name, no_hashing):
    """Such a name is neither compared nor counted: it cannot fill the table."""
    for _ in range(system.THROTTLE_AFTER + 2):
        assert system.verify_login(name, 'guess') is None
    assert not system._failures and not no_hashing
    assert not system.login_locked(name)


def test_the_table_of_failures_is_bounded(monkeypatch, no_hashing):
    """Guessing with ever new names does not grow the table past its limit."""
    monkeypatch.setattr(system, 'THROTTLE_ENTRIES', 50)
    for number in range(400):
        system.verify_login(f'name-{number}', 'guess')
    assert 0 < len(system._failures) <= 50


def test_a_lock_survives_a_flood_of_other_names(monkeypatch, clock, no_hashing):
    """Making room drops forgotten and unlocked entries first: a locked name stays locked."""
    monkeypatch.setattr(system, 'THROTTLE_ENTRIES', 50)
    for _ in range(system.THROTTLE_AFTER):
        system.verify_login('anna', 'guess')
    for number in range(400):
        clock[0] += 0.01
        system.verify_login(f'name-{number}', 'guess')
    assert system.login_locked('anna')


def test_forgotten_entries_leave_the_table_when_room_is_needed(monkeypatch, clock, no_hashing):
    """Entries older than THROTTLE_FORGET go first; the fresh ones stay."""
    monkeypatch.setattr(system, 'THROTTLE_ENTRIES', 50)
    for number in range(50):
        system.verify_login(f'old-{number}', 'guess')
    clock[0] += system.THROTTLE_FORGET + 1
    system.verify_login('fresh', 'guess')
    assert list(system._failures) == ['fresh|']
