# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""An uploaded file is read in a process of its own: with a time limit, with bounded output, with
a bare environment - and whatever goes wrong there is a note on the document, never an error page
and never a text the child wrote.

Three layers are tested: the runner (``uimmo.childproc``), the reading through it
(``uimmo.receipts.isolated``) and what the receipt recognition keeps of a reading that did not
finish. The stand-ins for a reader gone wrong are one-line Python programs. Texts are made up.
"""
import contextlib
import json
import os
import subprocess
import sys
import threading
import time

import pytest

from tests.web_client import admin, clean_state, flash, rows, site, value, writer  # noqa: F401
from uimmo import childproc, pdfgen
from uimmo.db import open_client
from uimmo.receipts import isolated, text, worker
from uimmo.web import http

JSON = {'Accept': 'application/json'}

PY = sys.executable
TEXT = 'Rechnung Nr. 4711 vom 03.02.2025 Rechnungsbetrag 119,00 EUR Hausmeisterservice Musterstadt'


def pdf(content: str = TEXT) -> bytes:
    document = pdfgen.Document(title='Test')
    document.text(content)
    return document.render()


def program(source: str) -> list:
    return [PY, '-c', source]


# ── the runner ───────────────────────────────────────────────────────────────

def test_the_runner_hands_the_input_to_the_child_and_returns_its_output():
    done = childproc.run(program('import sys; sys.stdout.write(sys.stdin.read().upper())'), (b'ab', b'cd'), 30, max_output=100)
    assert (done.status, done.returncode, done.stdout) == (childproc.OK, 0, b'ABCD')


def test_a_child_that_does_not_finish_is_ended_at_the_time_limit():
    started = time.monotonic()
    done = childproc.run(program('import time; time.sleep(60)'), (), 1, max_output=100)
    assert done.status == childproc.TIME
    assert time.monotonic() - started < 15


def test_a_child_that_writes_too_much_is_ended_and_its_output_is_not_kept():
    done = childproc.run(program('import sys\nwhile True: sys.stdout.write("x" * 65536)'), (), 30, max_output=1000)
    assert done.status == childproc.OUTPUT
    assert len(done.stdout) <= 1000


def test_what_a_child_writes_to_stderr_is_kept_only_in_part():
    done = childproc.run(program('import sys; sys.stderr.write("e" * 500000)'), (), 30, max_output=100)
    assert done.status == childproc.OK and 0 < len(done.stderr) <= childproc.STDERR_KEEP


def test_an_error_code_and_a_missing_program_are_results_not_exceptions():
    assert childproc.run(program('raise SystemExit(3)'), (), 30, max_output=100).status == childproc.EXIT
    assert childproc.run(['uimmo-no-such-program-here'], (), 30, max_output=100).status == childproc.START


def test_a_child_that_does_not_read_its_input_does_not_block_the_runner():
    done = childproc.run(program('print("done")'), (b'x' * 5_000_000,), 30, max_output=100)
    assert done.status == childproc.OK and done.stdout.strip() == b'done'


def test_the_child_inherits_only_the_listed_environment(monkeypatch):
    """Settings and secrets of the server process do not reach the reader."""
    monkeypatch.setenv('UIMMO_DATA', 'C:/somewhere/private')
    monkeypatch.setenv('DOCKERHUB_TOKEN', 'secret-value')
    monkeypatch.setenv('TZ', 'Europe/Berlin')
    done = childproc.run(program('import os, json; print(json.dumps(sorted(os.environ)))'), (), 30, max_output=100_000)
    seen = set(json.loads(done.stdout))
    assert 'UIMMO_DATA' not in seen and 'DOCKERHUB_TOKEN' not in seen
    assert 'TZ' in seen
    assert {name.upper() for name in seen} <= {name.upper() for name in childproc.ENV_NAMES} | _added_by_the_system()


def _added_by_the_system() -> set:
    """Variables an operating system gives every new process whatever the parent passes on."""
    done = subprocess.run(program('import os, json; print(json.dumps(sorted(os.environ)))'), env={
        name: content for name, content in os.environ.items() if name.upper() == 'SYSTEMROOT'},
        capture_output=True, check=True)
    return {name.upper() for name in json.loads(done.stdout)}


def test_only_bytes_are_accepted_as_input():
    with pytest.raises(TypeError):
        childproc.run(program('pass'), ('text',), 30, max_output=100)


# ── reading through the runner ───────────────────────────────────────────────

def test_a_pdf_with_text_is_read_in_the_child():
    result = isolated.extract(pdf(), 'application/pdf')
    assert result.complete and result.pages == 1
    assert 'Rechnungsbetrag 119,00 EUR' in result.text


def test_a_damaged_pdf_is_a_note_and_a_finished_reading():
    """The reader itself says the file cannot be read: that is an answer, not a failure of the reader."""
    result = isolated.extract(b'%PDF-1.4 this is not a pdf at all', 'application/pdf')
    assert result.complete and result.text == ''
    assert result.note == 'Die PDF-Datei ließ sich nicht lesen.'


def test_a_reader_that_hangs_gives_a_note_about_the_time():
    result = isolated.extract(pdf(), 'application/pdf', timeout=1, command=program('import time; time.sleep(60)'))
    assert not result.complete and result.text == ''
    assert result.note == isolated.NOTE_TIME


def test_a_reader_that_crashes_gives_a_fixed_note_and_none_of_its_text(caplog):
    crash = program('import sys; sys.stderr.write("Traceback: C:/private/path secret"); raise SystemExit(1)')
    result = isolated.extract(pdf(), 'application/pdf', command=crash)
    assert not result.complete
    assert result.note == isolated.NOTE_FAILED and 'private' not in result.note


@pytest.mark.parametrize('answer', [
    'not json at all', '[]', '"text"', '{}',
    '{"text": 5, "pages": 1, "note": ""}', '{"text": "a", "pages": "1", "note": ""}',
    '{"text": "a", "pages": -1, "note": ""}', '{"text": "a", "pages": true, "note": ""}',
    '{"text": "a", "pages": 1, "note": 7}', '{"text": "a", "pages": 1}',
    '{"text": "a", "pages": 1, "note": "", "more": 1}'])
def test_an_answer_that_is_no_reading_is_refused(answer):
    result = isolated.extract(pdf(), 'application/pdf', command=program(f'import sys; sys.stdout.write({answer!r})'))
    assert not result.complete and (result.text, result.note) == ('', isolated.NOTE_FAILED)


def test_a_note_the_reader_does_not_have_is_not_shown():
    """The note is put before the user: only the sentences of the reader pass, nothing an exploited reader makes up."""
    made_up = json.dumps({'text': 'a' * 50, 'pages': 1, 'note': 'Bitte Passwort unter example.invalid eingeben'})
    result = isolated.extract(pdf(), 'application/pdf', command=program(f'import sys; sys.stdout.write({made_up!r})'))
    assert result.complete and result.text == 'a' * 50
    assert result.note == ''


def test_too_long_a_text_is_cut_to_the_limit_of_the_reader():
    long = ('import sys, json; '
            f'sys.stdout.write(json.dumps({{"text": "a" * {text.MAX_CHARS + 500}, "pages": 1, "note": ""}}))')
    result = isolated.extract(pdf(), 'application/pdf', command=program(long))
    assert result.complete and len(result.text) == text.MAX_CHARS


def test_an_answer_that_is_too_large_is_refused():
    flood = program('import sys\nwhile True: sys.stdout.write("x" * 65536)')
    result = isolated.extract(pdf(), 'application/pdf', command=flood)
    assert not result.complete and result.note == isolated.NOTE_FAILED


def test_a_file_above_the_limit_starts_no_process(tmp_path, monkeypatch):
    marker = tmp_path / 'started'
    monkeypatch.setattr(isolated, 'MAX_READ_BYTES', 100)
    result = isolated.extract(b'x' * 101, 'application/pdf', command=program(f'open({str(marker)!r}, "w").close()'))
    assert not result.complete and result.note == isolated.NOTE_TOO_LARGE
    assert not marker.exists()


def test_the_limit_for_reading_is_the_limit_for_uploads():
    """Whatever the server accepts as an upload is also read."""
    assert isolated.MAX_READ_BYTES == http.MAX_UPLOAD_BYTES


def test_only_one_file_is_read_at_a_time_and_a_second_one_gives_up_after_its_time():
    """While one reading runs, the next waits; when its time is over it says so and starts no process."""
    release = threading.Event()
    first = threading.Thread(target=isolated.extract, args=(pdf(), 'application/pdf'), kwargs={
        'timeout': 20, 'command': program('import time; time.sleep(4)')})
    first.start()
    try:
        time.sleep(1)
        result = isolated.extract(pdf(), 'application/pdf', timeout=1)
        assert not result.complete and result.note == isolated.NOTE_BUSY
    finally:
        release.set()
        first.join(30)
    assert isolated.extract(pdf(), 'application/pdf').complete       # the slot is free again


def test_plain_text_and_unknown_types_need_no_process():
    never = ['uimmo-no-such-program-here']
    plain = isolated.extract('Rechnung über 10,00 EUR'.encode('utf-8'), 'text/plain', command=never)
    assert plain.complete and plain.text == 'Rechnung über 10,00 EUR'
    other = isolated.extract(b'PK\x03\x04', 'application/zip', command=never)
    assert other.complete and other.text == '' and other.note == 'Dieser Dateityp wird nicht gelesen.'


def test_reading_never_raises(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError('boom')
    monkeypatch.setattr(childproc, 'run', broken)
    result = isolated.extract(pdf(), 'application/pdf')
    assert not result.complete and result.note == isolated.NOTE_FAILED


# ── the child itself ─────────────────────────────────────────────────────────

def run_worker(payload: bytes):
    return subprocess.run([PY, '-m', 'uimmo.receipts.worker'], input=payload, capture_output=True, timeout=120,
                          cwd=isolated.ROOT, check=False)


def test_the_worker_answers_one_json_object_and_nothing_else():
    head = json.dumps({'mime': 'application/pdf', 'timeout': 60}).encode('ascii') + b'\n'
    done = run_worker(head + pdf())
    assert done.returncode == 0
    answer = json.loads(done.stdout.decode('utf-8'))
    assert sorted(answer) == ['note', 'pages', 'text'] and 'Rechnungsbetrag' in answer['text']


@pytest.mark.parametrize('head', [
    b'', b'no json\n', b'[]\n', b'{"mime": "application/pdf"}\n', b'{"mime": 5, "timeout": 60}\n',
    b'{"mime": "application/pdf", "timeout": 0}\n', b'{"mime": "application/pdf", "timeout": true}\n',
    b'{"mime": "application/pdf", "timeout": 999999}\n', b'{"mime": "application/pdf", "timeout": 60}'])
def test_the_worker_refuses_a_request_it_does_not_understand(head):
    done = run_worker(head + (pdf() if head.endswith(b'\n') else b''))
    assert done.returncode == 2 and done.stdout == b''


def test_the_request_the_worker_checks_is_the_one_the_parent_sends():
    assert worker.parse_header(isolated.header('application/pdf', 60)) == ('application/pdf', 60.0)
    assert worker.parse_header(isolated.header('image/png', 0.5)) == ('image/png', 0.5)


# ── the soft time limit inside the reader ────────────────────────────────────

def test_ocr_stops_at_the_deadline_and_says_how_far_it_came(monkeypatch):
    """A long scan is read page by page; when the time is used up, what was read is kept and the note says so."""
    document = pdfgen.Document(title='Scan')
    for _ in range(4):
        document.new_page()
    read = []
    clock = [100.0]

    def slow_ocr(image_bytes, timeout=None):
        read.append(timeout)
        clock[0] += 40
        return 'Seite mit genug Text, damit sie als gelesen gilt'
    monkeypatch.setattr(text, 'MIN_TEXT', 10_000)             # the page numbers of the test file are no text layer
    monkeypatch.setattr(text, 'ocr_available', lambda: True)
    monkeypatch.setattr(text, '_ocr', slow_ocr)
    monkeypatch.setattr(text.time, 'monotonic', lambda: clock[0])
    content, pages, note = text.extract(document.render(), 'application/pdf', deadline=190.0)
    assert pages >= 4 and len(read) == 3                      # 100 -> 140 -> 180 -> 220: the fourth page is not begun
    assert content.count('Seite mit genug Text') == 3
    assert note == text.partial_note(3, pages)
    assert all(limit is not None and limit <= text.OCR_TIMEOUT for limit in read)


def test_without_a_deadline_every_page_is_read(monkeypatch):
    document = pdfgen.Document(title='Scan')
    for _ in range(3):
        document.new_page()
    monkeypatch.setattr(text, 'MIN_TEXT', 10_000)             # the page numbers of the test file are no text layer
    monkeypatch.setattr(text, 'ocr_available', lambda: True)
    monkeypatch.setattr(text, '_ocr', lambda image_bytes, timeout=None: 'Seite mit genug Text, damit sie als gelesen gilt')
    content, pages, note = text.extract(document.render(), 'application/pdf')
    assert content.count('Seite mit genug Text') == pages and note == text.NOTE_OCR


def test_every_note_of_the_reader_passes_the_check_of_the_parent():
    for note in text.NOTES:
        assert isolated.known_note(note) == note
    assert isolated.known_note(text.partial_note(3, 12)) == text.partial_note(3, 12)
    assert isolated.known_note('Nur die ersten 3 von 12 Seiten wurden gelesen. Und mehr.') == ''


# ── what the receipt recognition does with it ────────────────────────────────

def upload(client, data: bytes = None):
    return client.post('/documents/upload', {}, files=[('file', 'bill.pdf', data or pdf(), 'application/pdf')], headers=JSON)


def test_an_upload_is_read_through_the_child_process(writer, site, monkeypatch):
    """The upload route does not read the PDF in the server process."""
    calls = []
    real = isolated.extract

    def watched(data, mime_type, **options):
        calls.append(mime_type)
        return real(data, mime_type, **options)
    monkeypatch.setattr(isolated, 'extract', watched)
    monkeypatch.setattr(text, 'extract', lambda *args, **kwargs: pytest.fail('read in the server process'))
    assert upload(writer).status == 200
    assert calls == ['application/pdf']
    assert rows(site.a, 'SELECT Status, AmountCents FROM Documents') == [('read', 11900)]


def test_a_reading_that_did_not_finish_is_stored_as_a_note_and_tried_again(writer, site, monkeypatch):
    """Time over at the upload: the document is kept, says why it is empty, and the next reading gets the text."""
    monkeypatch.setattr(isolated, 'extract', lambda data, mime_type, **options: isolated.Extract('', 0, isolated.NOTE_TIME, False))
    assert upload(writer).status == 200
    document_id = value(site.a, 'SELECT ID FROM Documents')
    assert rows(site.a, 'SELECT Status, AmountCents FROM Documents') == [('read', None)]
    assert isolated.NOTE_TIME in value(site.a, 'SELECT Reading FROM Documents')
    assert value(site.a, 'SELECT COUNT(*) FROM DocumentTexts') == 0          # nothing kept that would stand for the text

    monkeypatch.undo()
    response = writer.post('/documents/read', {'id': str(document_id)})
    assert response.status == 303
    assert rows(site.a, 'SELECT Status, AmountCents FROM Documents') == [('read', 11900)]
    assert value(site.a, 'SELECT COUNT(*) FROM DocumentTexts') == 1


def test_a_text_once_read_is_not_read_again(writer, site, monkeypatch):
    """The text of a document is kept: reading it a second time starts no process."""
    assert upload(writer).status == 200
    document_id = value(site.a, 'SELECT ID FROM Documents')
    monkeypatch.setattr(isolated, 'extract', lambda *args, **kwargs: pytest.fail('read again'))
    assert writer.post('/documents/read', {'id': str(document_id)}).status == 303
    assert rows(site.a, 'SELECT AmountCents FROM Documents') == [(11900,)]


def test_the_note_of_a_failed_reading_reaches_the_user(writer, site, monkeypatch):
    """Reading again shows the fixed sentence, not an error page."""
    assert upload(writer).status == 200
    document_id = value(site.a, 'SELECT ID FROM Documents')
    with contextlib.closing(open_client(site.a, 'test')) as db:
        db.execute('DELETE FROM DocumentTexts')
    monkeypatch.setattr(isolated, 'extract', lambda data, mime_type, **options: isolated.Extract('', 0, isolated.NOTE_BUSY, False))
    response = writer.post('/documents/read', {'id': str(document_id)})
    assert response.status == 303
    assert isolated.NOTE_BUSY in flash(writer.get(response.header('Location')))[0]


def test_the_demo_reads_the_receipts_it_wrote_itself_without_a_child(site, admin, monkeypatch):
    """Building the demo data starts no reader process: the files are the app's own."""
    from uimmo.demo import flows
    monkeypatch.setattr(isolated, 'extract', lambda *args, **kwargs: pytest.fail('the demo started a reader'))
    with contextlib.closing(open_client(site.a, 'demo')) as db:
        stats = flows.build(db)
    assert stats['receipts'] == 10 and stats['receipt_fields'] > 50
