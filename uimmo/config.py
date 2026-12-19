# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Where the data lives.

Everything a running installation writes sits below one directory, the data root:

    data/
      system.db                users, clients, grants, sessions
      clients/<ClientID>/
        immo.db                the client's own database
        documents/             uploaded and generated documents
        pictures/              uploaded pictures
        thumbs/                generated previews
        imports/               statement uploads waiting for confirmation
        backups/               backups made from the settings page

The root is ``<project>/data`` unless the environment variable ``UIMMO_DATA`` or the
command line names another one. Tests redirect it with :func:`set_data_root`.
"""
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
_data_root = Path(os.environ.get('UIMMO_DATA') or PROJECT_ROOT / 'data')

CLIENT_SUBDIRS = ('documents', 'pictures', 'thumbs', 'imports', 'backups')


def set_data_root(path) -> None:
    global _data_root
    _data_root = Path(path)


def data_root() -> Path:
    return _data_root


def system_db_path() -> Path:
    return _data_root / 'system.db'


def client_dir(client_id: int, create: bool = True) -> Path:
    """Directory of one client. ``client_id`` comes from the system database, never from a request."""
    path = _data_root / 'clients' / str(int(client_id))
    if create:
        for sub in CLIENT_SUBDIRS:
            (path / sub).mkdir(parents=True, exist_ok=True)
    return path


def client_db_path(client_id: int) -> Path:
    return client_dir(client_id) / 'immo.db'
