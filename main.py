# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Start uImmo:  python main.py [--host 0.0.0.0] [--port 8090] [--data DIR] [--demo]"""
import sys

from uimmo.web.app import main

if __name__ == '__main__':
    sys.exit(main())
