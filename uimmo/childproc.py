# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Child processes with limits: the runner of the server and the limits a child sets itself.

The server never reads an uploaded PDF or picture in its own process: a file made to keep a
parser busy, or one that makes it use up the memory, would take the whole app with it. Such work
runs in a child (``uimmo.receipts.isolated``); this module is the one place that starts it.
Modelled on ``childproc.py`` of uBuchhaltung.

Parent side - :func:`run` starts a command, feeds it and returns a :class:`Result`, never a text
of the child:

* a hard time limit for the whole run; after it the child is killed, on POSIX with its whole
  process group, so that what it started (Tesseract) ends with it;
* stdout is read with a bound: at most ``max_output`` bytes are held, more ends the child; of
  stderr only the first ``STDERR_KEEP`` bytes are kept;
* a bare environment (:func:`child_env`): only the names in ``ENV_NAMES`` - settings and secrets
  of the server do not reach the child;
* in every outcome the child is dead and collected, and the helper threads have ended.

Child side - :func:`limit_memory` and :func:`limit_cpu` set ``RLIMIT_AS`` and ``RLIMIT_CPU`` on
POSIX. Windows has no ``resource`` module: there only the time limit of the parent protects, and
a program the child started itself is not ended with it.
"""
import collections
import json
import logging
import math
import os
import signal
import subprocess
import threading
import time

try:
    import resource
except ImportError:                      # Windows
    resource = None

MEMORY_LIMIT = 1024 * 1024 * 1024        # address space of a child (POSIX)
CPU_MARGIN = 5                           # seconds of CPU time above the time limit
MAX_HEADER_BYTES = 64 * 1024             # the request line of a worker is never longer
MAX_TIMEOUT = 3600
STDERR_KEEP = 16 * 1024
READ_CHUNK = 64 * 1024
JOIN_TIMEOUT = 5                         # how long the runner waits for each of its threads at the end
POLL_INTERVAL = 0.05

#: The environment of a child: exactly these variables, as far as the server has them - what
#: Python and its user packages need to start, where temporary files go, character set and time
#: zone. SYSTEMROOT: without it Python does not start on Windows.
ENV_NAMES = ('PATH', 'HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'SYSTEMROOT', 'TEMP', 'TMP', 'TMPDIR',
             'LANG', 'LC_ALL', 'LC_CTYPE', 'TZ', 'PYTHONPATH', 'PYTHONHOME', 'PYTHONUSERBASE', 'TESSDATA_PREFIX')

OK, TIME, OUTPUT, EXIT, START = 'ok', 'time', 'output', 'exit', 'start'

#: ``status``: ``OK`` (exit code 0), ``TIME`` (time limit), ``OUTPUT`` (more than ``max_output``
#: bytes on stdout), ``EXIT`` (error code or ended by a signal), ``START`` (could not be started).
Result = collections.namedtuple('Result', 'status returncode stdout stderr')

_NEW_GROUP = {'start_new_session': True} if os.name == 'posix' else {}
_log = logging.getLogger(__name__)


# ── parent side ──────────────────────────────────────────────────────────────

def child_env(source=None) -> dict:
    """The environment for a child: the variables of ``ENV_NAMES`` that ``source`` has, nothing else."""
    source = os.environ if source is None else source
    return {name: source[name] for name in ENV_NAMES if name in source}


def _kill(process) -> None:
    """End the child - on POSIX its whole process group, always, even when the child itself has
    ended: a grandchild would otherwise keep the pipes open and go on running."""
    try:
        if _NEW_GROUP:
            os.killpg(process.pid, signal.SIGKILL)
        elif process.poll() is None:
            process.kill()
    except ProcessLookupError:
        pass
    except OSError:
        try:
            if process.poll() is None:
                process.kill()
        except OSError:
            pass


def _feed(stream, parts) -> None:
    """Write the input and close stdin. A child that does not read (any more) ends the writing quietly."""
    try:
        for part in parts:
            stream.write(part)
    except (OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except (OSError, ValueError):
            pass


def _drain(stream, keep: int, held: bytearray, on_overflow=None) -> None:
    """Read ``stream`` to its end and hold at most ``keep`` bytes. Without ``on_overflow`` more is
    read and dropped; with it the first byte too many calls it and the reading ends."""
    try:
        while True:
            chunk = stream.read1(READ_CHUNK)
            if not chunk:
                return
            room = keep - len(held)
            if len(chunk) <= room:
                held += chunk
                continue
            held += chunk[:room]
            if on_overflow is not None:
                on_overflow()
                return
    except (OSError, ValueError):
        return


def run(command, parts, timeout, *, max_output, cwd=None, env=None, max_stderr=STDERR_KEEP) -> Result:
    """Start ``command``, write ``parts`` (a sequence of bytes) to it and read its result.

    ``timeout``: seconds, hard, for the whole run. ``max_output``: how many bytes of stdout are
    held at most. The runner raises only for wrong arguments (before the start), never because
    of the child."""
    parts = tuple(parts)
    if not all(isinstance(part, (bytes, bytearray, memoryview)) for part in parts):
        raise TypeError('the input is made of bytes')
    deadline = time.monotonic() + timeout
    try:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   cwd=cwd, env=child_env() if env is None else env, **_NEW_GROUP)
    except (OSError, ValueError) as error:
        _log.warning('child process not started: %s', type(error).__name__)
        return Result(START, None, b'', b'')
    out, err = bytearray(), bytearray()
    overflow = threading.Event()

    def too_much():
        overflow.set()
        _kill(process)

    threads = [threading.Thread(target=_feed, args=(process.stdin, parts), name='childproc-in', daemon=True),
               threading.Thread(target=_drain, args=(process.stdout, max_output, out, too_much),
                                name='childproc-out', daemon=True),
               threading.Thread(target=_drain, args=(process.stderr, max_stderr, err), name='childproc-err', daemon=True)]
    timed_out = False
    try:
        for thread in threads:
            thread.start()
        while threads[1].is_alive():                     # stdout at its end: the child is done (or wrote too much)
            left = deadline - time.monotonic()
            if left <= 0:
                timed_out = True
                break
            threads[1].join(min(left, POLL_INTERVAL))
            if threads[1].is_alive() and process.poll() is not None:
                break                                    # the child has ended, a grandchild holds the pipe: killed below
        if not timed_out:
            try:
                process.wait(timeout=max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                timed_out = True
    finally:
        _kill(process)
        process.wait()
        for thread in threads:
            if thread.is_alive():
                thread.join(JOIN_TIMEOUT)
        for thread, stream in zip(threads, (process.stdin, process.stdout, process.stderr)):
            if not thread.is_alive():                    # a thread that does not end holds its stream: closing would wait
                try:
                    stream.close()
                except (OSError, ValueError):
                    pass
    if overflow.is_set():
        status = OUTPUT
    elif timed_out:
        status = TIME
    elif process.returncode != 0:
        status = EXIT
    else:
        status = OK
    return Result(status, process.returncode, bytes(out), bytes(err))


# ── child side ───────────────────────────────────────────────────────────────

def _limit(which: int, value: int):
    """Set a limit, never above the existing hard limit. Returns what is set, None where the system refuses."""
    try:
        hard = resource.getrlimit(which)[1]
        if hard != resource.RLIM_INFINITY:
            value = min(value, hard)
        resource.setrlimit(which, (value, value))
    except (ValueError, OSError):
        return None
    return value


def limit_memory(limit: int = None):
    """Limit the address space of this process (default ``MEMORY_LIMIT``). None on Windows."""
    if resource is None:
        return None
    return _limit(resource.RLIMIT_AS, MEMORY_LIMIT if limit is None else limit)


def limit_cpu(timeout: float):
    """Limit the CPU time of this process to ``timeout`` plus ``CPU_MARGIN`` seconds. None on Windows."""
    if resource is None:
        return None
    return _limit(resource.RLIMIT_CPU, math.ceil(timeout) + CPU_MARGIN)


def read_header(line: bytes):
    """The request line of a worker as a dict - None when it is none (no line end, too long, no JSON object)."""
    if not line.endswith(b'\n') or len(line) > MAX_HEADER_BYTES:
        return None
    try:
        request = json.loads(line)
    except (ValueError, RecursionError):
        return None
    return request if isinstance(request, dict) else None


def is_timeout(value) -> bool:
    """Whether ``value`` is a time limit a worker accepts: a number (no bool) above 0 and at most ``MAX_TIMEOUT``."""
    return not isinstance(value, bool) and isinstance(value, (int, float)) and 0 < value <= MAX_TIMEOUT
