# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The last searches under a search field.

Asked for by the owner of a stock: the list a browser shows there is its own, with six tall lines, and no page can change
it. The one of the app is drawn by ``static/app.js`` and kept in the browser. No test runs the script; what it does with
the mouse and the keys was tried in Firefox and Chromium. Here stands what it relies on.
"""
import re
from pathlib import Path

import pytest

from tests.web_client import (  # noqa: F401  (fixtures)
    admin, clean_state, site, writer)

STATIC = Path(__file__).resolve().parent.parent / 'uimmo' / 'web' / 'static'
SEARCH = re.compile(r'<input type="search"[^>]*>')


def kept_under(browser, path: str) -> str:
    """The name under which the search field of a page finds its last searches."""
    field, = SEARCH.findall(browser.get(path).text)
    return re.search(r'data-recent="([^"]+)"', field).group(1)


def script() -> str:
    """The part of the script that draws the list."""
    whole = (STATIC / 'app.js').read_text(encoding='utf-8')
    return re.search(r'/\* ── the last searches ─.*?(?=\n  /\* ── )', whole, re.S).group(0)


@pytest.mark.parametrize('path', ['/transactions', '/documents', '/pictures'])
def test_all_pages_of_a_stock_share_the_last_searches(writer, path):
    assert kept_under(writer, path) == kept_under(writer, '/contacts')


def test_another_user_or_another_stock_sees_none_of_them(site, admin, writer):
    """The names of tenants are searched for: those of one stock have no business in the other."""
    in_a, of_other = kept_under(admin, '/contacts'), kept_under(writer, '/contacts')
    assert admin.post('/switch-client', {'client': site.b}).status == 303
    assert len({in_a, of_other, kept_under(admin, '/contacts')}) == 3


def test_what_was_searched_for_is_kept_and_not_what_is_being_typed():
    part = script()
    assert re.search(r"addEventListener\('submit', function \(\) \{ remember\(\)", part)
    typing = re.search(r"addEventListener\('input', (.*?)\);\n", part).group(1)
    assert 'remember' not in typing and 'save' not in typing


def test_the_list_writes_text_and_sends_the_form_like_the_rest_of_the_script():
    whole = (STATIC / 'app.js').read_text(encoding='utf-8')
    assert not re.search(r'innerHTML|outerHTML|insertAdjacentHTML|document\.write', whole)
    assert 'sendForm(input.form)' in script() and '.submit()' not in script()


def test_nine_lines_are_seen_at_once():
    css = (STATIC / 'immo.css').read_text(encoding='utf-8')
    look = re.search(r'\.searchList\s*\{([^}]*)\}', css).group(1)
    room = int(re.search(r'max-height: min\((\d+)px', look).group(1)) - 2 * int(re.search(r'padding: (\d+)px 0', look).group(1)) - 2
    line = int(re.search(r'\.searchList div\s*\{[^}]*height: (\d+)px', css).group(1))
    assert room == 9 * line and 26 <= line <= 34
