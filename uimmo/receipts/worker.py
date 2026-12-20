# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The child process that reads a file: ``python -m uimmo.receipts.worker``.

It reads from stdin (binary) ONE request line ``{"mime": ..., "timeout": seconds}`` with its line
end and after it the bytes of the file to the end, calls :func:`uimmo.receipts.text.extract` with
a soft deadline (0.8 x the time limit) and writes exactly one JSON object
``{"text": ..., "pages": ..., "note": ...}`` in UTF-8 to stdout. The exit code is 0 also when
the file could not be read (that is a note); 2 stands for a request line that is none.

The process is the boundary for whatever a reading can cost: on POSIX it first sets ``RLIMIT_AS``
and, once the time limit is known, ``RLIMIT_CPU``. It opens no database and no file of the app -
it knows nothing but the bytes it was sent. Nothing but the result goes to stdout; what
libraries print goes to stderr or is dropped.
"""
import json
import logging
import sys
import time
import warnings

from .. import childproc
from . import text

DEADLINE_SHARE = 0.8                     # that much of the time limit the reading may use for itself
MAX_MIME_CHARS = 100


def parse_header(line: bytes):
    """``(mime type, timeout)`` from the request line, None when it is no request."""
    request = childproc.read_header(line)
    if request is None:
        return None
    mime, timeout = request.get('mime'), request.get('timeout')
    if not isinstance(mime, str) or not 0 < len(mime) <= MAX_MIME_CHARS or not childproc.is_timeout(timeout):
        return None
    return mime, float(timeout)


def main() -> int:
    childproc.limit_memory()
    stdin, out = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr              # a print of a library must not disturb the result
    logging.disable(logging.CRITICAL)
    warnings.simplefilter('ignore')
    request = parse_header(stdin.readline(childproc.MAX_HEADER_BYTES + 1))
    if request is None:
        return 2
    mime, timeout = request
    childproc.limit_cpu(timeout)
    data = stdin.read()
    content, pages, note = text.extract(data, mime, deadline=time.monotonic() + DEADLINE_SHARE * timeout)
    out.write(json.dumps({'text': content, 'pages': pages, 'note': note}, ensure_ascii=False).encode('utf-8'))
    out.flush()
    return 0


if __name__ == '__main__':
    sys.exit(main())
