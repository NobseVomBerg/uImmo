# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Access to one client's database.

``Database`` wraps a single SQLite connection. A request opens one, uses it and closes it;
nothing is shared between threads. Writing that spans several statements runs inside
``with db.tx():`` (``BEGIN IMMEDIATE``), so a failure leaves nothing half done.

Table and column names in ``insert`` and ``update`` are checked against the real schema:
they come from code, never from a request, and a typo fails loudly instead of building SQL.
"""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .. import config
from ..util import now
from ..version import SCHEMA_VERSION
from . import schema, seed


class SchemaTooNew(RuntimeError):
    """The database was written by a newer version of the app and is left untouched."""


class Database:
    def __init__(self, path):
        self.path = str(path)
        self.conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute('PRAGMA foreign_keys = ON')
        self.conn.execute('PRAGMA journal_mode = WAL')
        self._depth = 0
        self._columns = {}
        self.user_name = ''
        # uploaded files of the client live next to its database (documents/, pictures/, thumbs/ ...)
        self.files_dir = Path(self.path).parent
        self._migrate()

    # ── life cycle ──────────────────────────────────────────────────────────

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _migrate(self):
        version = self.conn.execute('PRAGMA user_version').fetchone()[0]
        if version > SCHEMA_VERSION:
            raise SchemaTooNew(f'database version {version}, app knows {SCHEMA_VERSION}')
        if version == SCHEMA_VERSION:
            return
        with self.tx():
            version = self.conn.execute('PRAGMA user_version').fetchone()[0]        # another request may have been faster
            if version == 0:
                # executescript would commit on its own; run the statements one by one inside the transaction
                for statement in _statements(schema.SCHEMA):
                    self.conn.execute(statement)
                seed.cost_types(self)
            else:
                # the numbers are not consecutive across a MAJOR (see version.py): run what lies between
                for step in sorted(s for s in schema.MIGRATIONS if version < s <= SCHEMA_VERSION):
                    for statement in _statements(schema.MIGRATIONS[step]):
                        self.conn.execute(statement)
            self.conn.execute(f'PRAGMA user_version = {SCHEMA_VERSION}')

    @contextmanager
    def tx(self):
        """One transaction. Nested use joins the outer one."""
        if self._depth:
            self._depth += 1
            try:
                yield self
            finally:
                self._depth -= 1
            return
        self.conn.execute('BEGIN IMMEDIATE')
        self._depth = 1
        try:
            yield self
        except BaseException:
            self.conn.execute('ROLLBACK')
            raise
        else:
            self.conn.execute('COMMIT')
        finally:
            self._depth = 0

    # ── reading ─────────────────────────────────────────────────────────────

    def q(self, sql, params=()) -> list:
        return self.conn.execute(sql, params).fetchall()

    def one(self, sql, params=()):
        return self.conn.execute(sql, params).fetchone()

    def val(self, sql, params=()):
        row = self.conn.execute(sql, params).fetchone()
        return row[0] if row else None

    def get(self, table, row_id):
        self._check(table, ())
        if row_id is None:
            return None
        return self.conn.execute(f'SELECT * FROM {table} WHERE ID = ?', (row_id,)).fetchone()

    # ── writing ─────────────────────────────────────────────────────────────

    def _check(self, table, columns):
        if table not in self._columns:
            rows = self.conn.execute('SELECT name FROM pragma_table_info(?)', (table,)).fetchall()
            if not rows:
                raise ValueError(f'unknown table {table!r}')
            self._columns[table] = {r[0] for r in rows}
        unknown = set(columns) - self._columns[table]
        if unknown:
            raise ValueError(f'unknown columns in {table}: {sorted(unknown)}')

    def execute(self, sql, params=()):
        return self.conn.execute(sql, params)

    def insert(self, table, values: dict) -> int:
        self._check(table, values)
        if 'CreatedAt' in self._columns[table] and 'CreatedAt' not in values:
            values = {**values, 'CreatedAt': now()}
        names = ', '.join(values)
        marks = ', '.join('?' for _ in values)
        return self.conn.execute(f'INSERT INTO {table} ({names}) VALUES ({marks})', tuple(values.values())).lastrowid

    def update(self, table, row_id, values: dict) -> None:
        self._check(table, values)
        if not values:
            return
        sets = ', '.join(f'{name} = ?' for name in values)
        self.conn.execute(f'UPDATE {table} SET {sets} WHERE ID = ?', (*values.values(), row_id))

    def delete(self, table, row_id) -> None:
        self._check(table, ())
        self.conn.execute(f'DELETE FROM {table} WHERE ID = ?', (row_id,))

    def log(self, action: str, entity: str, entity_id=None, details: str = '') -> None:
        """Note who changed what. Kept short on purpose: it is a trail, not a copy of the data."""
        self.conn.execute('INSERT INTO ChangeLog (ChangedAt, UserName, Action, Entity, EntityID, Details) '
                          'VALUES (?, ?, ?, ?, ?, ?)', (now(), self.user_name, action, entity, entity_id, details[:500]))

    # ── settings ────────────────────────────────────────────────────────────

    def setting(self, key: str, default: str = '') -> str:
        value = self.val('SELECT Value FROM Settings WHERE Key = ?', (key,))
        return default if value is None else value

    def set_setting(self, key: str, value: str) -> None:
        self.conn.execute('INSERT INTO Settings (Key, Value) VALUES (?, ?) '
                          'ON CONFLICT (Key) DO UPDATE SET Value = excluded.Value', (key, str(value)))


def _statements(script: str) -> list:
    """Split a schema script into statements. The scripts here contain no semicolons inside statements."""
    return [s.strip() for s in script.split(';') if s.strip()]


def open_client(client_id: int, user_name: str = '') -> Database:
    """Open the database of a client, creating directory, schema and seed rows on first use."""
    db = Database(config.client_db_path(client_id))
    db.user_name = user_name
    return db
