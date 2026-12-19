# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Shared fixtures. No test writes into the real ``data/`` directory.

``data_root``  redirects the data root to the test's own temporary directory (autouse)
``db``         an empty client database (schema and cost types only)
``cost``       function: cost type code -> ID in ``db``
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from uimmo import config  # noqa: E402
from uimmo.db import Database  # noqa: E402


@pytest.fixture(autouse=True)
def data_root(tmp_path):
    before = config.data_root()
    config.set_data_root(tmp_path / 'data')
    yield tmp_path / 'data'
    config.set_data_root(before)


@pytest.fixture
def db(tmp_path):
    folder = tmp_path / 'client'
    folder.mkdir()
    database = Database(folder / 'immo.db')
    database.user_name = 'test'
    yield database
    database.close()


@pytest.fixture
def cost(db):
    def lookup(code: str) -> int:
        return db.val('SELECT ID FROM CostTypes WHERE Code = ?', (code,))
    return lookup
