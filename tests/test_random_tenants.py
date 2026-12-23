# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""A few of the made-up lives of ``tests/random_tenants.py``, the same ones every time: what calls itself safe is right.

After a change to the suggestions run more of them, with numbers nobody has tried yet."""
import pytest

from tests.random_tenants import Result, run


@pytest.mark.parametrize('seed', range(3, 11))
def test_nothing_that_calls_itself_safe_is_wrong(seed):
    result = run(seed, Result())
    assert not result.wrong, '\n'.join(result.wrong)
    assert not result.count['list', 'differs from', 'plan']                     # both places say the same
    # and it does say so for most of them, once the payments before are booked
    safe, look = result.count['one by one', 'safe', 'right'], sum(result.count['one by one', 'look', how] for how in ('right', 'wrong'))
    assert safe * 2 > look * 3, (safe, look)
