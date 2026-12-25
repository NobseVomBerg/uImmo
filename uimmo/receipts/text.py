# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Get the text out of an uploaded document.

A PDF with a text layer is read with pdfplumber. A scan or a photo has no text; it is read by
Tesseract when that program is installed, and stays unread otherwise - the document is stored
either way and can be filled in by hand.

Nothing here raises: a file that cannot be read gives an empty text and a note saying why. But
nothing here is safe against a file made to keep the parser busy or to use up the memory. The
server therefore calls :func:`extract` only through ``uimmo.receipts.isolated``, in a process of
its own; a direct call is for files the app made itself (the demo data).
"""
import io
import shutil
import subprocess
import time

MAX_PAGES = 30
MAX_CHARS = 200_000
MIN_TEXT = 40                 # below this a document has no text worth reading
OCR_TIMEOUT = 120             # seconds for one page at most
OCR_LANGUAGE = 'deu'

NOTE_OCR = 'Text per Texterkennung (OCR) gelesen.'
NOTE_NO_PDF_READER = 'pdfplumber ist nicht installiert: PDF-Dateien werden nicht gelesen.'
NOTE_UNREADABLE = 'Die PDF-Datei ließ sich nicht lesen.'
NOTE_SCAN_UNREAD = 'Die PDF-Datei enthält keinen Text (Scan). Für die Erkennung fehlt das Programm Tesseract.'
NOTE_IMAGE_UNREAD = 'Bilder werden nur mit dem Programm Tesseract gelesen (nicht installiert).'
NOTE_TYPE_UNREAD = 'Dieser Dateityp wird nicht gelesen.'
#: every fixed sentence :func:`extract` can return as its note
NOTES = (NOTE_OCR, NOTE_NO_PDF_READER, NOTE_UNREADABLE, NOTE_SCAN_UNREAD, NOTE_IMAGE_UNREAD, NOTE_TYPE_UNREAD)


def partial_note(read: int, pages: int) -> str:
    """The note of a reading that ran out of time after ``read`` of ``pages`` pages."""
    return f'Nur die ersten {read} von {pages} Seiten wurden gelesen: Die Zeit für das Lesen war um.'


def is_recognised(notes) -> bool:
    """By the notes of a reading: was the text recognised in a picture, all of it or as far as the time reached?"""
    return any(note == NOTE_OCR or note.startswith('Nur die ersten ') for note in notes)


def ocr_available() -> bool:
    return shutil.which('tesseract') is not None


def _left(deadline):
    """Seconds until the deadline, None without one."""
    return None if deadline is None else deadline - time.monotonic()


def _ocr(image_bytes: bytes, timeout: float = None) -> str:
    """Text of one image through the Tesseract command line; '' when that fails."""
    try:
        done = subprocess.run(['tesseract', 'stdin', 'stdout', '-l', OCR_LANGUAGE, '--psm', '6'],
                              input=image_bytes, capture_output=True, check=False,
                              timeout=OCR_TIMEOUT if timeout is None else timeout)
    except (OSError, subprocess.SubprocessError):
        return ''
    return done.stdout.decode('utf-8', 'replace') if done.returncode == 0 else ''


def _page_limit(deadline):
    """The time one page may take: ``OCR_TIMEOUT``, less when the deadline is nearer. None when the time is up."""
    left = _left(deadline)
    if left is None:
        return OCR_TIMEOUT
    return min(OCR_TIMEOUT, left) if left > 0 else None


def _pdf_text(data: bytes, deadline=None):
    try:
        import pdfplumber
    except ImportError:
        return '', 0, NOTE_NO_PDF_READER
    parts, count = [], 0
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            count = len(pdf.pages)
            pages = pdf.pages[:MAX_PAGES]
            for page in pages:
                if _page_limit(deadline) is None:
                    break
                parts.append(page.extract_text() or '')
            text = '\n'.join(parts).strip()
            if len(text) >= MIN_TEXT:
                return text, count, '' if len(parts) == len(pages) else partial_note(len(parts), count)
            if not ocr_available():
                return text, count, NOTE_SCAN_UNREAD
            parts = []
            for page in pages:
                limit = _page_limit(deadline)
                if limit is None:
                    break
                buffer = io.BytesIO()
                page.to_image(resolution=200).original.save(buffer, 'PNG')
                parts.append(_ocr(buffer.getvalue(), timeout=limit))
            note = NOTE_OCR if len(parts) == len(pages) else partial_note(len(parts), count)
            return '\n'.join(parts).strip(), count, note
    except Exception:                                   # a damaged or hostile PDF must not take the reader down
        return '', count, NOTE_UNREADABLE


def extract(data: bytes, mime_type: str, deadline: float = None):
    """``(text, page count, note)`` for a stored file.

    ``deadline``: a ``time.monotonic()`` value after which no further page is begun; what was
    read until then is returned with a note saying how far the reading came."""
    if mime_type == 'application/pdf':
        text, pages, note = _pdf_text(data, deadline)
    elif mime_type.startswith('image/'):
        if ocr_available():
            text, pages, note = _ocr(data, timeout=_page_limit(deadline) or 1).strip(), 1, NOTE_OCR
        else:
            text, pages, note = '', 1, NOTE_IMAGE_UNREAD
    elif mime_type.startswith('text/'):
        text, pages, note = data.decode('utf-8', 'replace'), 1, ''
    else:
        text, pages, note = '', 0, NOTE_TYPE_UNREAD
    return text[:MAX_CHARS], pages, note
