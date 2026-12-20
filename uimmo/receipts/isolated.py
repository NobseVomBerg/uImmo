# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Get the text out of an uploaded file in a child process: hard time limit, limited memory,
never an exception.

:func:`extract` starts ``python -m uimmo.receipts.worker`` through ``uimmo.childproc.run``, sends
it the type and the bytes of the file and checks strictly what comes back. Whatever goes wrong is
a result with a fixed note and ``complete = False`` - never an exception and never a text of the
child. What the child writes to stderr goes to the log of the server at most, shortened.

One file is read at a time per server process: a second reading waits for the first, and the
waiting counts towards its own time. Plain text and types that are not read need no process.
"""
import collections
import json
import logging
import re
import sys
import threading
import time
from pathlib import Path

from .. import childproc
from . import text

READ_SECONDS = 120                       # hard limit for reading one file, waiting for the reader included
MAX_READ_BYTES = 60 * 1024 * 1024        # the upload limit of the server (web/http.MAX_UPLOAD_BYTES)
MAX_OUTPUT_BYTES = 2 * 1024 * 1024       # MAX_CHARS characters as JSON in UTF-8 stay below this
MAX_PAGES_ANSWER = 1_000_000
STDERR_LOG_CHARS = 500
ROOT = str(Path(__file__).resolve().parent.parent.parent)        # the folder the package ``uimmo`` lies in

NOTE_TIME = 'Das Lesen der Datei hat zu lange gedauert und wurde abgebrochen.'
NOTE_BUSY = 'Gerade wird eine andere Datei gelesen. Bitte später noch einmal lesen lassen.'
NOTE_FAILED = 'Die Datei ließ sich nicht lesen.'
NOTE_TOO_LARGE = 'Die Datei ist zu groß, um gelesen zu werden.'

#: ``complete``: the reader finished and this is its answer. False: the reading did not come to
#: an end (time, busy, crash, no answer) - another attempt may give a text.
Extract = collections.namedtuple('Extract', 'text pages note complete')

_PARTIAL = re.compile(re.escape(text.partial_note(0, 0)).replace('0', r'\d{1,7}'))
_slot = threading.BoundedSemaphore(1)
_log = logging.getLogger(__name__)


def known_note(note: str) -> str:
    """``note`` if it is one of the reader's own sentences, else ''. The note is shown to the user:
    a reader taken over by a hostile file must not be able to put words of its own there."""
    return note if note in text.NOTES or _PARTIAL.fullmatch(note) else ''


def header(mime_type: str, timeout: float) -> bytes:
    """The request line for the worker."""
    return json.dumps({'mime': mime_type, 'timeout': timeout}).encode('ascii') + b'\n'


def _failed(note: str = NOTE_FAILED) -> Extract:
    return Extract('', 0, note, False)


def _log_stderr(done) -> None:
    detail = (done.stderr or b'')[:STDERR_LOG_CHARS * 4].decode('utf-8', 'replace').strip()[:STDERR_LOG_CHARS]
    _log.warning('document reader: status %s, code %s, stderr: %s', done.status, done.returncode, detail)


def _answer(raw: bytes):
    """The answer of the worker as an Extract, None when it is none."""
    try:
        answer = json.loads(raw.decode('utf-8'))
    except (ValueError, RecursionError):
        return None
    if not isinstance(answer, dict) or sorted(answer) != ['note', 'pages', 'text']:
        return None
    content, pages, note = answer['text'], answer['pages'], answer['note']
    if not isinstance(content, str) or not isinstance(note, str):
        return None
    if isinstance(pages, bool) or not isinstance(pages, int) or not 0 <= pages <= MAX_PAGES_ANSWER:
        return None
    return Extract(content[:text.MAX_CHARS], pages, known_note(note), True)


def _run(data: bytes, mime_type: str, timeout: float, command) -> Extract:
    if not (mime_type == 'application/pdf' or mime_type.startswith('image/')):
        return Extract(*text.extract(data, mime_type), True)         # decoding text costs nothing worth a process
    if len(data) > MAX_READ_BYTES:
        return _failed(NOTE_TOO_LARGE)
    deadline = time.monotonic() + timeout
    if not _slot.acquire(timeout=max(0.0, timeout)):
        return _failed(NOTE_BUSY)
    try:
        left = deadline - time.monotonic()
        if left <= 0:
            return _failed(NOTE_BUSY)
        done = childproc.run(command or [sys.executable, '-m', 'uimmo.receipts.worker'],
                             (header(mime_type, left), data), left, max_output=MAX_OUTPUT_BYTES, cwd=ROOT)
    finally:
        _slot.release()
    if done.status == childproc.TIME:
        return _failed(NOTE_TIME)
    if done.status != childproc.OK:
        _log_stderr(done)
        return _failed()
    answer = _answer(done.stdout)
    if answer is None:
        _log_stderr(done)
        return _failed()
    return answer


def extract(data: bytes, mime_type: str, timeout: float = None, command: list = None) -> Extract:
    """What :func:`uimmo.receipts.text.extract` returns, read in a child process, plus ``complete``.

    ``timeout``: seconds, hard (default ``READ_SECONDS``, looked up at each call); ``command``:
    another command instead of the worker (tests). Never raises."""
    try:
        return _run(data, mime_type, READ_SECONDS if timeout is None else timeout, command)
    except Exception as error:
        _log.warning('document reader: %s', type(error).__name__)
        return _failed()
