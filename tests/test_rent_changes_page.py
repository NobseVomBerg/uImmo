# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The question whether a rent has changed, on the pages of the lease, of its payments and of the paper."""
import html
import re

import pytest

from tests.test_rent_changes import FIRST, SECOND, Flat
from tests.web_client import clean_state, flash, reader, rows, site, stranger, writer  # noqa: F401
from uimmo import leases
from uimmo.db import open_client

SILENT = FIRST.replace('Ihre monatliche Vorauszahlung erhöht sich ab dem 01.07.2024 auf 145,00 €.\n', '')
RENTS = 'SELECT ValidFrom, ColdRentCents, OperatingAdvanceCents, HeatingAdvanceCents, DocumentID FROM LeaseTerms WHERE LeaseID = ? ORDER BY ValidFrom'


@pytest.fixture
def flat(site):
    """The lease of Ida Kern in the first stock; the database is closed while the pages are used."""
    with open_client(site.a, 'test') as db:
        flat = Flat(db)
    flat.client = site.a

    def inside(work):
        with open_client(site.a, 'test') as opened:
            flat.db = opened
            return work()
    flat.inside = inside
    return flat


def box(page: str, title: str) -> str:
    """The box of a page with this heading, '' if there is none."""
    found = re.search(rf'<div class="rectRounded[^"]*"[^>]*><h2>{re.escape(title)}</h2>.*?(?=<div class="rectRounded|</main>|$)', page, re.S)
    return found.group(0) if found else ''


def plain(text: str) -> str:
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', text)).split())


def ticks(text: str) -> list:
    """``[(mark, ticked)]`` of the rows of the box."""
    return [(html.unescape(re.search(r'value="([^"]*)"', each).group(1)), ' checked' in each) for each in re.findall(r'<input[^>]*name="mark"[^>]*>', text)]


def fields(form: str) -> dict:
    return {html.unescape(re.search(r'name="([^"]*)"', each).group(1)): html.unescape((re.search(r'value="([^"]*)"', each) or [None, ''])[1])
            for each in re.findall(r'<input[^>]*>', form) if 'name="' in each}


def rent_form(page: str) -> dict:
    return fields(re.search(r'<form[^>]*action="/leases/term/save".*?</form>', page, re.S).group(0))


QUESTION = 'Wurde die Miete angepasst?'


def test_statements_become_rents_with_one_click(writer, flat):
    first, second = flat.inside(lambda: (flat.paper(FIRST), flat.paper(SECOND, 'abrechnung-2024.txt')))
    flat.inside(flat.pays)
    address = f'/leases?id={flat.id}'
    asked = box(writer.get(address).text, QUESTION)
    said = plain(asked)
    assert '01.07.2024' in said and '625,00 €' in said and 'Betriebskosten-Vorauszahlung: 120,00 € → 145,00 €' in said
    assert '„Ihre monatliche Vorauszahlung erhöht sich ab dem 01.07.2024 auf 145,00 €.“' in said
    assert 'Von 07/2024 bis 06/2025 wurden jeden Monat 625,00 € gezahlt.' in said
    assert f'/documents?id={first}&amp;year=all' in asked and [ticked for _, ticked in ticks(asked)] == [True, True]
    assert 'aria-label="Miethöhe ab 01.07.2024 auswählen"' in asked and 'aria-label="Miethöhe ab 01.07.2024 ändern und eintragen"' in asked
    answer = writer.post('/leases/terms/take', {'lease': flat.id, 'back': address, 'mark': [mark for mark, _ in ticks(asked)]})
    assert answer.status == 303 and answer.header('Location') == address
    page = writer.get(address)
    assert flash(page)[0] == '2 Miethöhen eingetragen.' and not box(page.text, QUESTION)
    assert rows(flat.client, RENTS, (flat.id,)) == [
        ('2019-05-01', 48000, 12000, 0, None), ('2024-07-01', 48000, 14500, 0, first), ('2025-07-01', 48000, 16500, 0, second)]
    table = box(page.text, 'Miethöhe im Zeitverlauf')
    assert table.count('📎') == 2 and 'aria-label="Dokument zur Miethöhe ab 01.07.2025 ansehen"' in table


def test_what_only_the_payments_tell_is_not_ticked(writer, reader, flat):
    flat.inside(flat.pays)
    asked = box(writer.get(f'/leases?id={flat.id}').text, QUESTION)
    assert [ticked for _, ticked in ticks(asked)] == [False, False] and 'Ein Dokument dazu fehlt.' in plain(asked) and 'warnColor' in asked
    nothing = writer.post('/leases/terms/take', {'lease': flat.id, 'back': f'/leases?id={flat.id}'})
    assert flash(writer.get(nothing.header('Location'))) == ('Bitte mindestens eine Miethöhe ankreuzen.', 'error')
    # who may only read sees the question, but nothing to answer it with
    shown = box(reader.get(f'/leases?id={flat.id}').text, QUESTION)
    assert '625,00 €' in plain(shown) and not re.search(r'<input|<button|✏️', shown)
    assert reader.post('/leases/terms/take', {'lease': flat.id, 'mark': [mark for mark, _ in ticks(asked)]}).status == 403
    assert len(rows(flat.client, RENTS, (flat.id,))) == 1


def test_a_proposal_is_put_right_before_it_is_entered(writer, flat):
    flat.inside(flat.pays)
    document = flat.inside(lambda: flat.paper(FIRST.replace('145,00', '150,00')))
    asked = box(writer.get(f'/leases?id={flat.id}').text, QUESTION)
    assert 'Gezahlt werden seitdem aber 625,00 € im Monat.' in plain(asked) and [ticked for _, ticked in ticks(asked)] == [False, False]
    link = html.unescape(re.search(r'href="([^"]*&amp;change=[^"]*)"', asked).group(1))
    page = writer.get(link).text
    form = rent_form(page)
    assert [form[name] for name in ('term_ValidFrom', 'term_ColdRentCents', 'term_OperatingAdvanceCents', 'document')] == \
        ['2024-07-01', '480,00', '150,00', str(document)]
    terms = box(page, 'Miethöhe im Zeitverlauf')
    assert '<details open' in terms and 'Aus dem Dokument' in plain(terms) and terms.count('auf 150,00 €.“') == 2         # below the day and the amount
    writer.post('/leases/term/save', {**form, 'term_OperatingAdvanceCents': '145'})
    assert rows(flat.client, RENTS, (flat.id,))[1] == ('2024-07-01', 48000, 14500, 0, document)
    asked = box(writer.get(f'/leases?id={flat.id}').text, QUESTION)
    assert '01.07.2024' not in plain(asked) and '01.07.2025' in plain(asked)


def test_no_and_ask_again(writer, flat):
    flat.inside(lambda: flat.pays(steps=[('2024-07-01', 62500)]))
    address = f'/leases?id={flat.id}'
    (mark, _), = ticks(box(writer.get(address).text, QUESTION))
    writer.post('/leases/terms/refuse', {'lease': flat.id, 'mark': mark, 'back': address})
    page = writer.get(address).text
    assert not box(page, QUESTION) and 'Abgelehnte Vorschläge wieder zeigen' in page
    writer.post('/leases/terms/ask', {'lease': flat.id, 'back': address})
    page = writer.get(address).text
    assert box(page, QUESTION) and 'Abgelehnte Vorschläge wieder zeigen' not in page


def test_what_was_shown_has_changed(writer, flat):
    flat.inside(flat.pays)
    address = f'/leases?id={flat.id}'
    marks = [mark for mark, _ in ticks(box(writer.get(address).text, QUESTION))]
    flat.inside(lambda: flat.enter('2024-07-01', 48000, 14500))
    answer = writer.post('/leases/terms/take', {'lease': flat.id, 'mark': marks, 'back': address})
    assert 'hat sich etwas geändert' in flash(writer.get(answer.header('Location')))[0] and len(rows(flat.client, RENTS, (flat.id,))) == 2
    assert writer.post('/leases/terms/take', {'lease': 999, 'mark': marks}).status == 404


def test_a_new_rent_begins_with_the_one_there_is(writer, flat):
    flat.inside(lambda: flat.enter('2022-01-01', 49000, 13000, 4000))
    page = writer.get(f'/leases?id={flat.id}').text
    form = rent_form(page)
    assert [form[f'term_{name}'] for name in ('ValidFrom', 'ColdRentCents', 'OperatingAdvanceCents', 'HeatingAdvanceCents', 'Persons')] == \
        ['', '490,00', '130,00', '40,00', '2']
    # what was typed is still there when the day was forgotten
    refused = writer.post('/leases/term/save', {**form, 'term_OperatingAdvanceCents': '145'})
    assert refused.status == 400 and 'Gültig ab' in flash(refused)[0]
    assert rent_form(refused.text)['term_OperatingAdvanceCents'] == '145,00' and '<details open' in box(refused.text, 'Miethöhe im Zeitverlauf')
    saved = writer.post('/leases/term/save', {**rent_form(refused.text), 'term_ValidFrom': '2024-07-01'})
    assert saved.status == 303 and rows(flat.client, RENTS, (flat.id,))[2] == ('2024-07-01', 49000, 14500, 4000, None)


def test_on_the_page_of_the_payments(writer, flat):
    flat.inside(flat.pays)
    flat.inside(lambda: (flat.paper(FIRST), flat.paper(SECOND, 'abrechnung-2024.txt')))
    address = f'/leases/payments?id={flat.id}'
    before = writer.get(address).text
    answer = writer.post('/leases/terms/take', {'lease': flat.id, 'back': address, 'mark': [mark for mark, _ in ticks(box(before, QUESTION))]})
    after = writer.get(answer.header('Location')).text
    ticked = [len(re.findall(r'<input(?=[^>]*name="tx")(?=[^>]* checked)[^>]*>', page)) for page in (before, after)]
    assert ticked[0] < 6 and ticked[1] == 20 and not box(after, QUESTION)


# ── beside the paper ─────────────────────────────────────────────────────────

def test_the_paper_itself_leads_to_the_rent(writer, reader, flat):
    document = flat.inside(lambda: flat.paper(FIRST))
    page = writer.get(f'/documents?id={document}&year=all').text
    beside = box(page, 'Neue Miethöhe')
    form = rent_form(beside)
    assert 'Das Dokument nennt eine neue Miete für' in plain(beside) and '<details open' in beside
    assert [form[name] for name in ('term_ValidFrom', 'term_OperatingAdvanceCents', 'document', 'lease')] == \
        ['2024-07-01', '145,00', str(document), str(flat.id)]
    assert not re.search(r'<input|<button', box(reader.get(f'/documents?id={document}&year=all').text, 'Neue Miethöhe'))
    # an error leads back beside the paper
    refused = writer.post('/leases/term/save', {**form, 'term_ValidFrom': ''})
    assert refused.header('Location').startswith(f'/documents?id={document}')
    writer.post('/leases/term/save', form)
    beside = plain(box(writer.get(f'/documents?id={document}&year=all').text, 'Neue Miethöhe'))
    assert 'Eingetragen im Mietvertrag' in beside and 'ab 01.07.2024 625,00 €' in beside


@pytest.mark.parametrize('text, said', [
    (SILENT, 'Zu einer neuen Miete steht nichts im Dokument.'),
    (SILENT + 'Eine Anpassung der Vorauszahlungen ist nicht erforderlich.\n', 'Laut Dokument ändert sich die Vorauszahlung nicht.'),
    (FIRST.replace('145,00', '120,00'), 'Daraus ergibt sich keine andere Miete, als im Mietvertrag steht.')])
def test_a_statement_that_changes_nothing(writer, flat, text, said):
    document = flat.inside(lambda: flat.paper(text))
    beside = box(writer.get(f'/documents?id={document}&year=all').text, 'Neue Miethöhe')
    assert said in plain(beside) and '<details open' not in beside
    form = rent_form(beside)                                # the form is there all the same, with the rent as it is
    assert (form['term_ValidFrom'], form['term_OperatingAdvanceCents'], form['document']) == ('', '120,00', str(document))


def test_other_papers_of_a_lease_say_nothing_about_it(writer, flat):
    document = flat.inside(lambda: flat.paper('Hausordnung\n' + SILENT.split('\n')[2] + '\nRuhezeiten ab 22 Uhr.\n', types='letter'))
    assert not box(writer.get(f'/documents?id={document}&year=all').text, 'Neue Miethöhe')


def _loose(flat, text=FIRST, name='alt.txt') -> int:
    def store():
        document = flat.paper(text, name)
        flat.db.execute("DELETE FROM DocumentLinks WHERE DocumentID = ? AND EntityType = 'Lease'", (document,))
        return document
    return flat.inside(store)


def test_a_statement_nobody_has_put_to_a_lease(writer, flat):
    document = _loose(flat)
    beside = box(writer.get(f'/documents?id={document}&year=all').text, 'Neue Miethöhe')
    assert 'Zu welchem Mietvertrag gehört die Abrechnung?' in plain(beside) and 'Ufer9-WE4 – Kern, Ida' in plain(beside)
    asked = box(writer.get(f'/leases?id={flat.id}').text, QUESTION)
    assert 'Diese Abrechnung nennt die Mieter und eine neue Miete, liegt aber bei keinem Mietvertrag: alt .' in plain(asked)
    writer.post('/files/link', fields(re.search(r'<form[^>]*action="/files/link".*?</form>', asked, re.S).group(0)))
    assert ticks(box(writer.get(f'/leases?id={flat.id}').text, QUESTION))[0][1]
    # not for the others in the house
    _loose(flat, SECOND, 'neu.txt')
    assert not box(writer.get(f"/leases?id={flat.ids['couple']}").text, QUESTION)


def test_a_statement_without_a_new_rent_is_not_asked_for(writer, flat):
    """The bill of a metering service names every tenant of the house. That is no reason to ask."""
    _loose(flat, SILENT)
    assert not box(writer.get(f'/leases?id={flat.id}').text, QUESTION)


def test_dropped_on_the_lease(writer, flat):
    address = f'/leases?id={flat.id}'
    answer = writer.post('/documents/upload', {'link_type': 'Lease', 'link_id': flat.id, 'back': address}, files=[
        ('file', f'{name}.txt', text.encode(), 'text/plain') for name, text in (('a', FIRST), ('b', SECOND), ('c', SILENT.replace('2023', '2022')))])
    page = writer.get(answer.header('Location'))
    assert flash(page)[0] == ('3 Dokumente abgelegt und gelesen. Darin stehen 2 neue Miethöhen: Bitte ansehen und übernehmen. '
                              'Eine Abrechnung nennt keine neue Vorauszahlung.')
    assert len(ticks(box(page.text, QUESTION))) == 2


def test_a_paper_of_another_lease_is_not_taken(writer, flat):
    document = _loose(flat)
    form = {'lease': flat.id, 'document': document, 'term_ValidFrom': '2024-07-01', 'term_ColdRentCents': '1'}
    assert writer.post('/leases/term/save', form).status == 404 and len(rows(flat.client, RENTS, (flat.id,))) == 1


def test_the_words_of_a_paper_are_shown_as_text(writer, flat):
    flat.inside(lambda: flat.paper(FIRST.replace('Ihre monatliche Vorauszahlung', '<script>alert(1)</script> Ihre monatliche Vorauszahlung')))
    page = writer.get(f'/leases?id={flat.id}').text
    assert '<script>alert' not in page and '&lt;script&gt;alert' in page


def test_the_rents_belong_to_the_stock_they_are_in(stranger, flat):
    flat.inside(flat.pays)
    assert stranger.post('/leases/terms/take', {'lease': flat.id, 'mark': ['x']}).status in (403, 404)
    assert flat.inside(lambda: [row['ValidFrom'] for row in leases.terms(flat.db, flat.id)]) == ['2019-05-01']
