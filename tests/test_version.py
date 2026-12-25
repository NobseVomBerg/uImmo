# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Version numbers: the scheme, what a database is stamped with, and what the release workflow reads."""
import re
import runpy
import sqlite3
from pathlib import Path

import pytest

import uimmo.db as db_module
from uimmo import version
from uimmo.db import Database, SchemaTooNew, schema

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / '.github' / 'workflows' / 'release.yml'


def test_the_version_is_major_schema_step_patch():
    """APP_VERSION is built from the three numbers and has the form the release workflow accepts."""
    assert version.APP_VERSION == f'{version.MAJOR}.{version.SCHEMA_STEP}.{version.PATCH}'
    assert re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version.APP_VERSION)
    assert 0 <= version.SCHEMA_STEP <= 999


def test_the_schema_version_follows_major_and_schema_step():
    """The number stamped into a database is MAJOR * 1000 + SCHEMA_STEP."""
    assert version.SCHEMA_VERSION == version.MAJOR * 1000 + version.SCHEMA_STEP


def test_every_schema_step_has_its_migration():
    """Two branches can take the same number, and a stock that has one of them would never get the other."""
    of_this_major = [number for number in schema.MIGRATIONS if number // 1000 == version.MAJOR]
    assert sorted(of_this_major) == list(range(min(of_this_major), version.SCHEMA_VERSION + 1))


def test_a_fresh_database_carries_the_schema_version(db):
    """A new client database is stamped with the current schema version."""
    assert db.val('PRAGMA user_version') == version.SCHEMA_VERSION


def test_migrations_run_in_order_across_a_major_jump(tmp_path, monkeypatch):
    """Schema numbers are not consecutive across a MAJOR: every migration between the stored and the
    current number runs once, lowest first, and the database is stamped with the new number."""
    path = tmp_path / 'immo.db'
    Database(path).close()
    monkeypatch.setattr(schema, 'MIGRATIONS', {
        version.SCHEMA_VERSION + 1: 'ALTER TABLE Settings ADD COLUMN ProbeA TEXT',
        1002: "ALTER TABLE Settings ADD COLUMN ProbeB TEXT; UPDATE Settings SET ProbeB = ProbeA",
        2001: 'ALTER TABLE Settings ADD COLUMN NotYet TEXT',
    })
    monkeypatch.setattr(db_module, 'SCHEMA_VERSION', 1002)
    database = Database(path)
    columns = [row[0] for row in database.q("SELECT name FROM pragma_table_info('Settings')")]
    assert columns[-2:] == ['ProbeA', 'ProbeB'] and 'NotYet' not in columns
    assert database.val('PRAGMA user_version') == 1002
    database.close()


@pytest.mark.parametrize('is_new', [True, False])
def test_two_requests_at_once_change_a_database_only_once(tmp_path, monkeypatch, is_new):
    """After an update a page and its pictures open the same database at the same moment: one of them changes it, the
    other one waits for the lock and finds the work done."""
    path = tmp_path / 'immo.db'
    if not is_new:
        Database(path).close()
        monkeypatch.setattr(schema, 'MIGRATIONS', {1002: 'ALTER TABLE Settings ADD COLUMN Probe TEXT'})
        monkeypatch.setattr(db_module, 'SCHEMA_VERSION', 1002)
    begin = Database.tx

    def overtaken(self):
        monkeypatch.setattr(Database, 'tx', begin)
        Database(path).close()
        return begin(self)
    monkeypatch.setattr(Database, 'tx', overtaken)
    database = Database(path)
    columns = [row[0] for row in database.q("SELECT name FROM pragma_table_info('Settings')")]
    assert columns.count('Probe') == (0 if is_new else 1)
    assert database.val('PRAGMA user_version') == db_module.SCHEMA_VERSION and database.val('SELECT COUNT(*) FROM CostTypes') > 0
    database.close()


def test_a_database_from_a_newer_version_is_not_opened(tmp_path):
    """A database stamped with a higher number than the app knows is refused and left as it is."""
    path = tmp_path / 'immo.db'
    Database(path).close()
    con = sqlite3.connect(path)
    con.execute(f'PRAGMA user_version = {version.SCHEMA_VERSION + 1}')
    con.close()
    with pytest.raises(SchemaTooNew):
        Database(path)
    con = sqlite3.connect(path)
    assert con.execute('PRAGMA user_version').fetchone()[0] == version.SCHEMA_VERSION + 1
    con.close()


def test_the_release_workflow_reads_the_version_the_way_it_is_written():
    """The workflow gets APP_VERSION by running the version file on its own - that has to work without
    the package - and releases only a new version, after the tests and after the image."""
    workflow = WORKFLOW.read_text(encoding='utf-8')
    assert "runpy.run_path('uimmo/version.py')['APP_VERSION']" in workflow
    assert runpy.run_path(str(ROOT / 'uimmo' / 'version.py'))['APP_VERSION'] == version.APP_VERSION
    assert 'needs: tests' in workflow and 'needs: image' in workflow       # tests, then the image, then the release
    assert "if: needs.image.outputs.new == 'true'" in workflow
    assert re.findall(r'(?m)^permissions:.*$', workflow) == ['permissions: {}']
    assert 'pull_request_target' not in workflow


def test_the_test_jobs_carry_the_names_the_ruleset_of_main_requires():
    """The ruleset "main" on GitHub requires the checks "pytest (Python 3.11)", "... 3.12" and "... 3.13"
    for a pull request. They are the names of the test jobs: who changes the job name or the list of
    Python versions has to change the ruleset too (Settings -> Rules -> Rulesets), or pull requests
    wait for a check that never comes."""
    workflow = WORKFLOW.read_text(encoding='utf-8')
    assert "    name: pytest (Python ${{ matrix.python }})\n" in workflow
    assert "        python: ['3.11', '3.12', '3.13']\n" in workflow
    tests_job = workflow[workflow.index('  tests:'):workflow.index('  image:')]
    assert 'if:' not in tests_job.split('steps:')[0]          # the jobs run for every pull request
    assert re.search(r'(?m)^  pull_request:$', workflow)
