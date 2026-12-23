# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The names stored files get: they must say what the file is, also to somebody who looks into
the folder without the app.

A name is made of the date, what the file belongs to, a subject and the number of the row. The
subject is what the uploaded file's own name said, if that said anything, or the description -
whichever knows more - and the file is renamed whenever one of them gets better.
"""
import os

import pytest

from uimmo import files, properties

PDF = b'%PDF-1.4 made up'


@pytest.fixture
def flat(db):
    return properties.save(db, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Lind3',
                                      'Name': 'Lindenau', 'Street': 'Lindenweg 3', 'City': 'Lindenau', 'LandArea': 300.0,
                                      'LivingArea': 100.0, 'Country': 'Deutschland', 'IsActive': 1})


def store(db, name, links=(), number=[0], **values):
    number[0] += 1
    row_id, _ = files.store(db, 'Documents', name, PDF + str(number[0]).encode(), links, values or None, today='2026-05-04')
    return row_id


def name_of(db, row_id, kind='Documents') -> str:
    return db.get(kind, row_id)['FileName']


def test_a_name_that_says_something_is_kept(db, flat):
    """Date and object are written the app's way; what else the name said stays."""
    document = store(db, '20220318 Lindenau - Mietvertrag Maier, Schulz.pdf', [('Property', flat)])
    assert name_of(db, document) == f'20220318 - Lind3 - Mietvertrag Maier, Schulz - {document}.pdf'


@pytest.mark.parametrize('name, words', [
    ('20220318 Lindenau - Mietvertrag Maier, Schulz.pdf', 'Mietvertrag Maier, Schulz'),
    ('Rechnung_Stadtwerke_2025-03-14.pdf', 'Rechnung Stadtwerke'),
    ('Lind3 Grundsteuerbescheid 2025.pdf', 'Grundsteuerbescheid 2025'),
    ('14.03.2025 Rechnung Nr. 4711 (1).pdf', 'Rechnung Nr. 4711'),
    ('Übergabeprotokoll Wohnung 3 & Keller.pdf', 'Übergabeprotokoll Wohnung 3 & Keller'),
    ('scan0001.pdf', ''), ('Scan.pdf', ''), ('IMG_20220318_123456.jpg', ''), ('PXL_20250314_101112345.jpg', ''),
    ('WhatsApp Image 2022-03-18 at 12.30.45.jpeg', ''), ('Dokument (3).pdf', ''), ('doc.pdf', ''), ('1.pdf', ''),
    ('a3f9c2e1b4d5a3f9c2e1b4d5.pdf', ''), ('2025-03-14.pdf', ''), ('.pdf', ''), ('', ''), ('ab.pdf', ''),
    ('Lindenau.pdf', ''), ('Unbenannt 2.pdf', ''), ('Screenshot 2025-03-14 101112.png', ''),
])
def test_what_the_name_of_an_upload_says(name, words):
    assert files.name_words(name, {'lind3', 'lindenau'}) == words


def test_a_name_from_a_scanner_gives_way_to_what_the_document_is(db, flat):
    document = store(db, 'scan0001.pdf', [('Property', flat)])
    assert name_of(db, document) == f'20260504 - Lind3 - {document}.pdf'
    db.update('Documents', document, {'DocumentTypes': 'lease'})
    assert files.refresh_name(db, 'Documents', document) == f'20260504 - Lind3 - Mietvertrag - {document}.pdf'
    db.update('Documents', document, {'Description': 'Mietvertrag Maier', 'DocumentDate': '2022-03-18'})
    assert files.refresh_name(db, 'Documents', document) == f'20220318 - Lind3 - Mietvertrag Maier - {document}.pdf'


def test_the_description_wins_where_it_knows_more_and_the_name_where_it_does(db):
    document = store(db, 'Rechnung.pdf')
    db.update('Documents', document, {'Description': 'Rechnung Stadtwerke Beispielstadt GmbH 2025-0312', 'Status': 'read'})
    assert files.refresh_name(db, 'Documents', document).endswith(
        f'- ohne Zuordnung - Rechnung Stadtwerke Beispielstadt GmbH 2025-0312 - {document}.pdf')
    other = store(db, 'Mietvertrag Maier, Schulz.pdf')
    db.update('Documents', other, {'Description': 'Mietvertrag', 'Status': 'read'})
    assert files.refresh_name(db, 'Documents', other).endswith(f'- Mietvertrag Maier, Schulz - {other}.pdf')


def test_what_the_user_confirmed_beats_the_name_of_the_upload(db):
    document = store(db, 'Mietvertrag Maier, Schulz.pdf')
    db.update('Documents', document, {'Description': 'Vertrag über die Garage', 'Status': 'read'})
    assert files.refresh_name(db, 'Documents', document).endswith(f'- Mietvertrag Maier, Schulz - {document}.pdf')
    db.update('Documents', document, {'Status': 'confirmed'})
    assert files.refresh_name(db, 'Documents', document).endswith(f'- Vertrag über die Garage - {document}.pdf')
    db.update('Documents', document, {'Description': 'Mietvertrag'})           # says less than the name: the name stays
    assert files.refresh_name(db, 'Documents', document).endswith(f'- Mietvertrag Maier, Schulz - {document}.pdf')


def test_the_file_on_disk_follows_its_name(db, flat):
    document = store(db, 'scan0001.pdf', [('Property', flat)])
    folder = files.directory(db, 'Documents')
    assert os.listdir(folder) == [f'20260504 - Lind3 - {document}.pdf']
    db.update('Documents', document, {'Description': 'Nebenkosten 2025', 'Status': 'confirmed'})
    files.refresh_name(db, 'Documents', document)
    assert os.listdir(folder) == [f'20260504 - Lind3 - Nebenkosten 2025 - {document}.pdf']
    db.update('Documents', document, {'Description': 'NEBENKOSTEN 2025'})       # only the case changes
    files.refresh_name(db, 'Documents', document)
    assert os.listdir(folder) == [f'20260504 - Lind3 - NEBENKOSTEN 2025 - {document}.pdf']
    assert files.path_of(db, 'Documents', db.get('Documents', document)).read_bytes().startswith(PDF)


def test_two_files_with_the_same_subject_keep_apart(db):
    first, second = store(db, 'Mietvertrag Maier.pdf'), store(db, 'Mietvertrag Maier.pdf')
    assert name_of(db, first) != name_of(db, second)
    assert sorted(os.listdir(files.directory(db, 'Documents'))) == sorted([name_of(db, first), name_of(db, second)])


@pytest.mark.parametrize('description', [
    '../../immo.db', 'C:\\Windows\\system32', 'Rechnung: A/B "x" <y>|?*', '...', '  ', 'x' * 500, 'Zeile\r\nzwei\x00',
    'CON', '~$Rechnung', '-rf', 'Ünïcødé ✓ 収',
])
def test_no_description_leads_out_of_the_folder_or_breaks_the_name(db, description):
    document = store(db, 'scan.pdf')
    db.update('Documents', document, {'Description': description, 'Status': 'confirmed'})
    name = files.refresh_name(db, 'Documents', document)
    folder = files.directory(db, 'Documents')
    assert os.listdir(folder) == [name]
    assert name.startswith('20260504 - ohne Zuordnung - ') and name.endswith(f' - {document}.pdf') or \
        name == f'20260504 - ohne Zuordnung - {document}.pdf'
    assert not set(name) & set('<>:"/\\|?*\r\n\x00') and len(name) < 200
    assert files.path_of(db, 'Documents', db.get('Documents', document)).parent == folder.resolve()


def test_a_picture_is_named_by_what_it_shows(db, flat):
    png = b'\x89PNG\r\n\x1a\n' + b'made up'
    picture, _ = files.store(db, 'Pictures', 'IMG_20250314_101112.png', png, [('Property', flat)])
    assert name_of(db, picture, 'Pictures') == f'20250314 - Lind3 - {picture}.png'
    db.update('Pictures', picture, {'PictureType': 'floorplan'})
    assert files.refresh_name(db, 'Pictures', picture) == f'20250314 - Lind3 - Grundriss - {picture}.png'
    db.update('Pictures', picture, {'Description': 'Grundriss Dachgeschoss'})
    assert files.refresh_name(db, 'Pictures', picture) == f'20250314 - Lind3 - Grundriss Dachgeschoss - {picture}.png'
    named, _ = files.store(db, 'Pictures', 'Fassade Nordseite.png', png + b'2', [('Property', flat)], today='2026-05-04')
    assert name_of(db, named, 'Pictures') == f'20260504 - Lind3 - Fassade Nordseite - {named}.png'
