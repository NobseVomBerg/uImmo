# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""``python -m uimmo.demo [--data DIR]``: build the demo in a data directory and print what happened."""
import argparse
import sys

from .. import config
from . import ensure_demo


def main() -> int:
    parser = argparse.ArgumentParser(prog='python -m uimmo.demo')
    parser.add_argument('--data', help='Datenverzeichnis (Standard: ./data)')
    args = parser.parse_args()
    if args.data:
        config.set_data_root(args.data)
    note = ensure_demo()
    out = note or 'Die Demodaten sind schon vorhanden.'
    sys.stdout.buffer.write((out + '\n').encode('utf-8', 'replace'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
