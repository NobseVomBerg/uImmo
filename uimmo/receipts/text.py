# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Get the text out of an uploaded document.

A PDF with a text layer is read with pdfplumber. A scan or a photo has no text; it is read by
Tesseract when that program is installed, and stays unread otherwise - the document is stored
either way and can be filled in by hand.

Nothing here raises: a file that cannot be read gives an empty text and a note saying why.
"""
import io
import shutil
import subprocess

MAX_PAGES = 30
MAX_CHARS = 200_000
MIN_TEXT = 40                 # below this a document has no text worth reading
OCR_TIMEOUT = 120
OCR_LANGUAGE = 'deu'


def ocr_available() -> bool:
    return shutil.which('tesseract') is not None


def _ocr(image_bytes: bytes) -> str:
    """Text of one image through the Tesseract command line; '' when that fails."""
    try:
        done = subprocess.run(['tesseract', 'stdin', 'stdout', '-l', OCR_LANGUAGE, '--psm', '6'],
                              input=image_bytes, capture_output=True, timeout=OCR_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError):
        return ''
    return done.stdout.decode('utf-8', 'replace') if done.returncode == 0 else ''


def _pdf_text(data: bytes):
    try:
        import pdfplumber
    except ImportError:
        return '', 0, 'pdfplumber ist nicht installiert: PDF-Belege werden nicht gelesen.'
    parts, count = [], 0
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            count = len(pdf.pages)
            for page in pdf.pages[:MAX_PAGES]:
                parts.append(page.extract_text() or '')
            text = '\n'.join(parts).strip()
            if len(text) < MIN_TEXT and ocr_available():
                parts = []
                for page in pdf.pages[:MAX_PAGES]:
                    buffer = io.BytesIO()
                    page.to_image(resolution=200).original.save(buffer, 'PNG')
                    parts.append(_ocr(buffer.getvalue()))
                return '\n'.join(parts).strip(), count, 'Text per Texterkennung (OCR) gelesen.'
    except Exception:                                   # a damaged or hostile PDF must not take the page down
        return '', count, 'Die PDF-Datei ließ sich nicht lesen.'
    if len(text) < MIN_TEXT:
        return text, count, ('Die PDF-Datei enthält keinen Text (Scan). Für die Erkennung fehlt das Programm '
                             'Tesseract.')
    return text, count, ''


def extract(data: bytes, mime_type: str):
    """``(text, page count, note)`` for a stored file."""
    if mime_type == 'application/pdf':
        text, pages, note = _pdf_text(data)
    elif mime_type.startswith('image/'):
        if ocr_available():
            text, pages, note = _ocr(data).strip(), 1, 'Text per Texterkennung (OCR) gelesen.'
        else:
            text, pages, note = '', 1, 'Bilder werden nur mit dem Programm Tesseract gelesen (nicht installiert).'
    elif mime_type.startswith('text/'):
        text, pages, note = data.decode('utf-8', 'replace'), 1, ''
    else:
        text, pages, note = '', 0, 'Dieser Dateityp wird nicht gelesen.'
    return text[:MAX_CHARS], pages, note
