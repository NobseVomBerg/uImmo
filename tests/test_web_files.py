# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""File handling of the web layer: uploads, downloads, thumbnails, linking.

Everything runs through ``http.process`` without a socket. File contents are made up.
"""
import contextlib
import io

import pytest

from tests.web_client import (Client, admin, clean_state, counts, flash, reader, rows, site, stranger,  # noqa: F401
                              value, writer)
from uimmo import pdfgen
from uimmo.db import open_client

JSON = {'Accept': 'application/json'}
PROPERTY_FORM = {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'File-1', 'LandArea': '500',
                 'LivingArea': '120', 'Country': 'Deutschland', 'ShareTotal': '10000', 'IsActive': '1'}


def invoice_pdf(text: str = 'Rechnung Nr. 4711 Rechnungsbetrag 119,00 EUR') -> bytes:
    """A small PDF with an invoice text."""
    document = pdfgen.Document(title='Test')
    document.text(text)
    return document.render()


def png_bytes(color=(200, 30, 30), size=(300, 200)) -> bytes:
    """A PNG image made by Pillow."""
    image_module = pytest.importorskip('PIL.Image')
    buffer = io.BytesIO()
    image_module.new('RGB', size, color).save(buffer, 'PNG')
    return buffer.getvalue()


def upload(client, path, name, data, ctype, form=None):
    """Upload one file as the upload area does."""
    return client.post(path, form or {}, files=[('file', name, data, ctype)], headers=JSON)


def make_property(client, site) -> int:
    """Create a property through the web form, return its id."""
    client.post('/properties/save', PROPERTY_FORM)
    return value(site.a, "SELECT ID FROM Properties WHERE Abbreviation = 'File-1'")


def stored_file(site, kind, row_id):
    """The path of a stored file of client A."""
    with contextlib.closing(open_client(site.a, 'test')) as db:
        from uimmo import files
        return files.path_of(db, kind, db.get(kind, row_id))


# ── document upload ─────────────────────────────────────────────────────────────

def test_a_pdf_upload_is_stored_and_read(writer, site):
    """An uploaded invoice PDF answers JSON with a redirect, and the row is read with its amount."""
    response = upload(writer, '/documents/upload', 'bill.pdf', invoice_pdf(), 'application/pdf')
    assert response.status == 200 and 'redirect' in response.text
    assert rows(site.a, 'SELECT Status, AmountCents, MimeType FROM Documents') == [('read', 11900, 'application/pdf')]


def test_the_upload_redirect_points_to_the_new_document(writer, site):
    """A single new file leads to the page of that document."""
    import json
    response = upload(writer, '/documents/upload', 'bill.pdf', invoice_pdf(), 'application/pdf')
    new_id = value(site.a, 'SELECT ID FROM Documents')
    assert json.loads(response.text)['redirect'] == f'/documents?id={new_id}&year=all'


def test_the_same_file_twice_makes_one_row(writer, site):
    """The second upload of identical bytes adds no row and reports that it was known."""
    data = invoice_pdf()
    upload(writer, '/documents/upload', 'bill.pdf', data, 'application/pdf')
    upload(writer, '/documents/upload', 'again.pdf', data, 'application/pdf')
    assert value(site.a, 'SELECT COUNT(*) FROM Documents') == 1
    assert len(list(stored_file(site, 'Documents', 1).parent.iterdir())) == 1


def test_the_stored_file_is_written_under_the_client_folder(writer, site):
    """The file lies in the documents folder of client A and holds the uploaded bytes."""
    data = invoice_pdf()
    upload(writer, '/documents/upload', 'bill.pdf', data, 'application/pdf')
    path = stored_file(site, 'Documents', 1)
    assert path.is_file() and path.read_bytes() == data
    assert path.parent.name == 'documents'


@pytest.mark.parametrize('name, data', [
    ('x.html', b'<html><body>hi</body></html>'),
    ('x.pdf', b'<html>'),
    ('x.pdf', b''),
    ('x.exe', b'MZ\x90\x00'),
    ('noextension', b'%PDF-1.4 hello'),
])
def test_bad_uploads_are_refused_without_a_row(writer, site, name, data):
    """A wrong type, a wrong content or an empty file is turned down with a warning and no row."""
    response = upload(writer, '/documents/upload', name, data, 'application/octet-stream')
    assert response.status == 200
    assert value(site.a, 'SELECT COUNT(*) FROM Documents') == 0
    assert flash(writer.get('/documents'))[1] == 'warn'


def test_an_upload_without_a_file_gives_a_warning(writer, site):
    """A POST with no file part makes no row and flashes a warning."""
    response = writer.post('/documents/upload', {}, headers=JSON)
    assert response.status == 200
    assert value(site.a, 'SELECT COUNT(*) FROM Documents') == 0
    assert flash(writer.get('/documents'))[1] == 'warn'


def test_the_refusal_is_flashed_as_a_warning(writer, site):
    """The message after a refused file has the type warn."""
    upload(writer, '/documents/upload', 'x.html', b'<html>', 'text/html')
    assert flash(writer.get('/documents'))[1] == 'warn'


def test_a_reader_cannot_upload(reader, site):
    """The role read gets 403 and no row."""
    response = upload(reader, '/documents/upload', 'bill.pdf', invoice_pdf(), 'application/pdf')
    assert response.status == 403
    assert value(site.a, 'SELECT COUNT(*) FROM Documents') == 0


def test_a_path_in_the_file_name_does_not_escape_the_folder(writer, site):
    """A file name with ../ is cut to its last part, the file lies in the documents folder."""
    upload(writer, '/documents/upload', '../../evil.pdf', invoice_pdf(), 'application/pdf')
    path = stored_file(site, 'Documents', 1)
    assert path.parent.name == 'documents' and path.resolve().is_relative_to(site_folder(site).resolve())
    assert rows(site.a, 'SELECT OriginalName FROM Documents') == [('evil.pdf',)]


def site_folder(site):
    """The folder of client A."""
    with contextlib.closing(open_client(site.a, 'test')) as db:
        from uimmo import files
        return files.directory(db, 'Documents').parent


def test_a_document_can_be_linked_at_upload(writer, site):
    """With link_type and link_id the new document belongs to the property and its name holds the abbreviation."""
    prop = make_property(writer, site)
    upload(writer, '/documents/upload', 'bill.pdf', invoice_pdf(), 'application/pdf',
           {'link_type': 'Property', 'link_id': prop})
    assert rows(site.a, 'SELECT EntityType, EntityID FROM DocumentLinks') == [('Property', prop)]
    assert 'File-1' in value(site.a, 'SELECT FileName FROM Documents')


# ── download ────────────────────────────────────────────────────────────────────

@pytest.fixture
def document(writer, site):
    """A stored PDF; returns its id."""
    upload(writer, '/documents/upload', 'bill.pdf', invoice_pdf(), 'application/pdf')
    return value(site.a, 'SELECT ID FROM Documents')


def test_a_pdf_is_shown_inline(writer, document):
    """The PDF comes as application/pdf with the disposition inline."""
    response = writer.get(f'/file/document?id={document}')
    assert response.status == 200 and response.header('Content-Type') == 'application/pdf'
    assert response.header('Content-Disposition').startswith('inline')
    assert response.body.startswith(b'%PDF-')


def test_dl_makes_it_an_attachment(writer, document):
    """With dl=1 the disposition is attachment and the type is not shown inline."""
    response = writer.get(f'/file/document?id={document}&dl=1')
    assert response.header('Content-Disposition').startswith('attachment')
    assert response.header('Content-Type') != 'application/pdf'


def test_an_unknown_document_is_404(writer, site):
    """An id without a row gives 404."""
    assert writer.get('/file/document?id=999').status == 404


def test_a_missing_id_is_not_a_server_error(writer, site):
    """No id, a word as id and a huge id give a client error, never 500."""
    for target in ('/file/document', '/file/document?id=abc', '/file/document?id=99999999999999999999',
                   '/file/document?id=-1'):
        assert writer.get(target).status in (400, 404), target


def test_a_file_name_that_points_out_of_the_folder_gives_404(writer, site, document):
    """If the stored name is ../immo.db the database is never delivered."""
    with contextlib.closing(open_client(site.a, 'test')) as db:
        db.update('Documents', document, {'FileName': '../immo.db'})
    response = writer.get(f'/file/document?id={document}')
    assert response.status == 404
    assert not response.body.startswith(b'SQLite format')


def test_an_absolute_file_name_gives_404(writer, site, document):
    """An absolute path in the stored name is not followed."""
    with contextlib.closing(open_client(site.a, 'test')) as db:
        db.update('Documents', document, {'FileName': str(site_folder(site) / 'immo.db')})
    response = writer.get(f'/file/document?id={document}')
    assert response.status == 404 and not response.body.startswith(b'SQLite format')


def test_a_stranger_gets_no_file(stranger, writer, document):
    """A user without a grant cannot read the document."""
    response = stranger.get(f'/file/document?id={document}')
    assert response.status != 200 and b'%PDF-' not in response.body


def test_a_document_of_another_client_is_not_reachable(admin, site, writer, document):
    """The id of a document of client A gives 404 when the session works on client B."""
    from uimmo import system
    other = Client()
    bob = system.create_user('bob', 'correct-horse-9', 'Bob')
    system.set_grant(bob, site.b, 'write')
    assert other.login('bob').status == 303
    assert other.get(f'/file/document?id={document}').status == 404


# ── pictures ────────────────────────────────────────────────────────────────────

def test_an_image_upload_makes_a_picture_with_size(writer, site):
    """A PNG upload gives a Pictures row with width and height."""
    response = upload(writer, '/pictures/upload', 'photo.png', png_bytes(), 'image/png')
    assert response.status == 200 and 'redirect' in response.text
    assert rows(site.a, 'SELECT MimeType, Width, Height FROM Pictures') == [('image/png', 300, 200)]


def test_a_thumbnail_is_a_jpeg(writer, site):
    """With size=s the picture comes as image/jpeg, smaller than the original."""
    upload(writer, '/pictures/upload', 'photo.png', png_bytes(), 'image/png')
    pid = value(site.a, 'SELECT ID FROM Pictures')
    thumb = writer.get(f'/file/picture?id={pid}&size=s')
    assert thumb.status == 200 and thumb.header('Content-Type') == 'image/jpeg'
    assert thumb.body.startswith(b'\xff\xd8\xff')


def test_without_size_the_original_type_comes(writer, site):
    """No size parameter returns the PNG as it was stored."""
    data = png_bytes()
    upload(writer, '/pictures/upload', 'photo.png', data, 'image/png')
    pid = value(site.a, 'SELECT ID FROM Pictures')
    response = writer.get(f'/file/picture?id={pid}')
    assert response.header('Content-Type') == 'image/png' and response.body == data


def test_an_unknown_size_falls_back_to_the_original(writer, site):
    """A size that is not s or m gives the original and no error."""
    upload(writer, '/pictures/upload', 'photo.png', png_bytes(), 'image/png')
    pid = value(site.a, 'SELECT ID FROM Pictures')
    response = writer.get(f'/file/picture?id={pid}&size=../../x')
    assert response.status == 200 and response.header('Content-Type') == 'image/png'


def test_a_text_file_as_picture_is_refused(writer, site):
    """A .png with text content makes no picture."""
    upload(writer, '/pictures/upload', 'fake.png', b'not an image at all', 'image/png')
    assert value(site.a, 'SELECT COUNT(*) FROM Pictures') == 0


def test_an_unknown_picture_is_404(writer, site):
    """An id without a row gives 404."""
    assert writer.get('/file/picture?id=999').status == 404


def test_the_same_picture_twice_makes_one_row(writer, site):
    """Identical image bytes are stored once."""
    data = png_bytes()
    upload(writer, '/pictures/upload', 'a.png', data, 'image/png')
    upload(writer, '/pictures/upload', 'b.png', data, 'image/png')
    assert value(site.a, 'SELECT COUNT(*) FROM Pictures') == 1


# ── linking ─────────────────────────────────────────────────────────────────────

def test_link_puts_the_abbreviation_into_the_name(writer, site, document):
    """After /files/link the file name holds the property abbreviation and a link row exists."""
    prop = make_property(writer, site)
    assert 'ohne Zuordnung' in value(site.a, 'SELECT FileName FROM Documents')
    response = writer.post('/files/link', {'kind': 'Documents', 'id': document, 'link_type': 'Property', 'link_id': prop})
    assert response.status == 303
    assert 'File-1' in value(site.a, 'SELECT FileName FROM Documents')
    assert rows(site.a, 'SELECT EntityType, EntityID FROM DocumentLinks') == [('Property', prop)]
    assert stored_file(site, 'Documents', document).is_file()


def test_unlink_returns_to_without_assignment(writer, site, document):
    """After /files/unlink the name says 'ohne Zuordnung' again and the file still exists."""
    prop = make_property(writer, site)
    form = {'kind': 'Documents', 'id': document, 'link_type': 'Property', 'link_id': prop}
    writer.post('/files/link', form)
    writer.post('/files/unlink', form)
    assert 'ohne Zuordnung' in value(site.a, 'SELECT FileName FROM Documents')
    assert value(site.a, 'SELECT COUNT(*) FROM DocumentLinks') == 0
    assert stored_file(site, 'Documents', document).is_file()


def test_a_link_to_a_missing_target_is_an_error_message(writer, site, document):
    """A property id that does not exist gives an error message and no link."""
    response = writer.post('/files/link', {'kind': 'Documents', 'id': document, 'link_type': 'Property', 'link_id': 999})
    assert response.status == 303
    assert flash(writer.get('/documents'))[1] == 'error'
    assert value(site.a, 'SELECT COUNT(*) FROM DocumentLinks') == 0


def test_a_link_with_an_unknown_type_is_an_error_message(writer, site, document):
    """An invented link type gives an error message and no link."""
    writer.post('/files/link', {'kind': 'Documents', 'id': document, 'link_type': 'Nonsense', 'link_id': 1})
    assert flash(writer.get('/documents'))[1] == 'error'
    assert value(site.a, 'SELECT COUNT(*) FROM DocumentLinks') == 0


def test_the_kind_cannot_name_another_table(writer, site, document):
    """kind=Users is refused with an error message and nothing changes."""
    before = counts(site.a)
    response = writer.post('/files/link', {'kind': 'Users', 'id': document, 'link_type': 'Property', 'link_id': 1})
    assert response.status == 303
    assert flash(writer.get('/documents'))[1] == 'error'
    assert counts(site.a) == before


def test_the_kind_cannot_inject_sql(writer, site, document):
    """A kind with SQL text is refused like any unknown kind."""
    before = counts(site.a)
    writer.post('/files/unlink', {'kind': "Documents; DROP TABLE Documents", 'id': document,
                                  'link_type': 'Property', 'link_id': 1})
    assert flash(writer.get('/documents'))[1] == 'error'
    assert counts(site.a) == before


def test_a_reader_cannot_link(reader, site):
    """The role read gets 403 on /files/link and /files/unlink."""
    form = {'kind': 'Documents', 'id': 1, 'link_type': 'Property', 'link_id': 1}
    assert reader.post('/files/link', form).status == 403
    assert reader.post('/files/unlink', form).status == 403


def test_deleting_a_document_removes_the_file(writer, site, document):
    """After /documents/delete the row and the file on disk are gone."""
    path = stored_file(site, 'Documents', document)
    writer.post('/documents/delete', {'id': document})
    assert value(site.a, 'SELECT COUNT(*) FROM Documents') == 0 and not path.exists()
