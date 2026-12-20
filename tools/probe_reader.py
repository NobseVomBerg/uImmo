# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Probe of the document reader inside the container: does Tesseract really read, in the child
process and under its memory limit?

The tests know Tesseract only as a stand-in, because the development machines do not have it. The
workflow therefore runs this file in the freshly built image, before the image is published:

    docker exec -i -u uimmo probe python - < tools/probe_reader.py

It draws a picture with a line of text and a PDF without a text layer and has both read through
``uimmo.receipts.isolated`` - the way an upload goes. Exit code 0 when both readings are right.
"""
import io
import sys

from PIL import Image, ImageDraw, ImageFont

from uimmo import childproc, pdfgen
from uimmo.receipts import isolated, text

WORDS = 'Rechnung 4711 Betrag 119,00 EUR'


def picture() -> bytes:
    image = Image.new('RGB', (1500, 300), 'white')
    ImageDraw.Draw(image).text((60, 100), WORDS, fill='black', font=ImageFont.load_default(size=72))
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return buffer.getvalue()


def main() -> int:
    problems = []
    if not text.ocr_available():
        problems.append('Tesseract is not installed')
    if childproc.resource is None:
        problems.append('no memory limit on this system')

    read = isolated.extract(picture(), 'image/png')
    print(f'picture: complete={read.complete} note={read.note!r} text={read.text!r}')
    if not read.complete or '4711' not in read.text or '119,00' not in read.text:
        problems.append('the picture was not read')

    blank = pdfgen.Document(title='Scan')                 # a page without text: rendered and handed to Tesseract
    scan = isolated.extract(blank.render(), 'application/pdf')
    print(f'pdf without text: complete={scan.complete} note={scan.note!r} pages={scan.pages}')
    if not scan.complete or scan.note != text.NOTE_OCR:
        problems.append('the PDF without text did not go through the text recognition')

    for problem in problems:
        print(f'::error::{problem}')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
