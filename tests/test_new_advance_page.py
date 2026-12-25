# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The box *Neue Vorauszahlungen* on the page of a statement, from the proposal to the rent in the lease."""
import contextlib
import html
import re

import pytest

from tests.test_new_advance import DAY, HEATING, OPERATING, House, flat, read
from tests.test_web_pages import markup_problems
from tests.web_client import clean_state, reader, rows, site, value, writer  # noqa: F401
from uimmo.db import open_client
from uimmo.demo.browser import Browser, Page
from uimmo.web import pages_settlements

TITLE, TAKE, FINISH = 'Neue Vorauszahlungen', 'In die Anschreiben übernehmen', 'Abschließen und PDFs ablegen'
RENTS = 'SELECT ValidFrom, OperatingAdvanceCents, HeatingAdvanceCents, DocumentID IS NOT NULL FROM LeaseTerms WHERE LeaseID = ? ORDER BY ValidFrom'


#: a request that nobody sends from the page: the button of the box, with what the form of a draft cannot do without
FORGED = {'Title': 'Umbenannt', 'AdvanceMode': 'paid', 'do': 'advances'}


@pytest.fixture(autouse=True)
def today(monkeypatch):
    """The day the pages take for today; a test may change it."""
    clock = ['2026-03-10']
    monkeypatch.setattr(pages_settlements, '_today', lambda: clock[0])
    return clock


@pytest.fixture
def house(site):
    """Two tenants in the first stock, one with an advance for the heating as well. A month costs 122 euros, and 72 for the heating."""
    with contextlib.closing(open_client(site.a, 'test')) as db:
        house = House(db, lambda code: db.val('SELECT ID FROM CostTypes WHERE Code = ?', (code,)))
        house.quast, house.rehbein = house.let(), house.let(1, 'Rehbein', operating=11000, heating=6500)
        house.costs(146400)
        house.costs(86400, 'HEIZUNG')
        house.settle()
    house.client, house.address = site.a, f'/settlements?id={house.number}'

    def inside(work):
        with contextlib.closing(open_client(site.a, 'test')) as opened:
            house.db = opened
            return work()
    house.inside = inside
    return house


@pytest.fixture
def browser(writer):  # noqa: F811
    """The user of ``writer`` in a browser that fills in forms."""
    out = Browser('immo.test')
    out.cookie, out.csrf = writer.cookie, writer.csrf
    return out


def box(page: Page) -> str:
    found = re.search(rf'<div class="rectRounded[^"]*" id="advances">.*?(?=<div class="rectRounded|<div class="gridRightCol|</main>)', page.text, re.S)
    return found.group(0) if found else ''


def words(text: str) -> str:
    return flat(re.sub(r'<[^>]+>', ' ', text))


def form_of(page: Page):
    """The one form of a draft: the box is a part of it."""
    return page.form('/settlements/update')


def take(browser: Browser, page: Page, changes: dict = None) -> Page:
    return browser.submit(form_of(page), changes, button=TAKE)


def finish(browser: Browser, page: Page, changes: dict = None) -> Page:
    return browser.submit(form_of(page), changes, button=FINISH)


def ticked(page: Page) -> list:
    return [int(field.value) for field in form_of(page).named('lease') if field.checked]


def notes(page: Page) -> list:
    """The warnings of a statement as they are read."""
    return [html.unescape(re.sub(r'<[^>]+>', '', note)) for note in re.findall(r'<p class="warnColor">(.*?)</p>', page.text, re.S)]


def question(page: Page) -> str:
    """What is asked before the statement is finished."""
    return re.search(rf'data-confirm="([^"]*)"[^>]*>{FINISH}<', page.text).group(1)


def test_the_box_says_what_a_month_costs_and_proposes_it(browser, house):
    page = browser.get(house.address)
    said, form = words(box(page)), form_of(page)
    assert page.status == 200 and markup_problems(page.text) == [] and 'attention' in box(page)
    assert re.search(r'Tanne-1 · Quast Das ist viel mehr als bisher\.[^€]* Betriebskosten 194,00 € 100,00 € Tanne-2', said), 'one advance for all costs'
    assert 'Tanne-2 · Rehbein Betriebskosten 122,00 € 110,00 € Heizkosten 72,00 € 65,00 €' in said and ticked(page) == [house.rehbein]
    assert [form.value(f'operating{house.quast}'), form.value(f'operating{house.rehbein}'), form.value(f'heating{house.rehbein}')] == \
        ['194,00', '122,00', '72,00']
    assert form.value('from') == DAY and [value for value, _, _ in form.named('from')[0].options][::11] == ['2026-04-01', '2027-03-01']
    proposed = 'Für einen Mieter ist eine neue Vorauszahlung vorgeschlagen. Im Anschreiben steht sie noch nicht.'
    assert proposed in said and proposed in question(page) and page.plain().count(proposed) == 2, 'in the box and beside the button'
    assert page.link('Ansehen') == '#advances'
    for name in ('Neue Vorauszahlung Betriebskosten: Tanne-2 · Rehbein', 'Neue Vorauszahlung im Anschreiben: Tanne-1 · Quast',
                 'Neue Vorauszahlungen gelten ab'):
        assert f'aria-label="{name}"' in box(page), name
    assert browser.get(page.link('Tanne-1 · Quast')).status == 200


def test_from_the_proposal_to_the_lease(browser, house):
    page = take(browser, browser.get(house.address), {'lease': [house.quast, house.rehbein], f'operating{house.quast}': '150'})
    assert page.flash == ('Gespeichert. 2 Anschreiben nennen eine neue Vorauszahlung ab 01.05.2026.', 'success') and 'attention' not in box(page)
    assert ticked(page) == [house.quast, house.rehbein] and form_of(page).value(f'operating{house.quast}') == '150,00'
    assert '2 Anschreiben nennen eine neue Vorauszahlung ab 01.05.2026. Mit dem Abschließen steht sie auch im Mietvertrag.' in question(page)
    preview = browser.get(page.links[[text for text, _ in page.links].index('Vorschau')][1])
    assert 'Betriebskosten-Vorauszahlung 100,00 € 150,00 €' in flat(read(preview.body))
    assert len(rows(house.client, RENTS, (house.quast,))) == 1, 'a draft changes no lease'
    page = finish(browser, page)
    assert page.flash[0] == 'Abgeschlossen: 2 Abrechnungen als PDF abgelegt. 2 neue Vorauszahlungen sind in den Mietverträgen eingetragen.'
    assert rows(house.client, RENTS, (house.quast,))[1:] == [(DAY, 15000, 0, 1)]
    assert rows(house.client, RENTS, (house.rehbein,))[1:] == [(DAY, 12200, 7200, 1)]
    said = words(box(page))
    assert 'ab 01.05.2026.' in said and 'Tanne-1 · Quast 100,00 € 150,00 € 650,00 €' in said and 'Tanne-2 · Rehbein 175,00 € 194,00 € 694,00 €' in said
    assert '<input' not in box(page) and markup_problems(page.text) == []
    lease = browser.get(page.link('Tanne-1 · Quast'))
    paper = browser.get(next(href for text, href in lease.links if text == '📎'))
    assert 'Eingetragen im Mietvertrag Tanne-1 – Quast : ab 01.05.2026 650,00 €' in paper.plain()


def test_opening_it_again_takes_the_rents_back(browser, house, today):
    def finished() -> Page:
        return finish(browser, take(browser, browser.get(house.address), {'lease': [house.quast, house.rehbein]}))
    page = finished()
    assert 'Die neuen Vorauszahlungen werden aus den Mietverträgen wieder entfernt.' in page.text
    page = browser.press(page, 'Wieder öffnen')
    assert page.flash[0] == 'Die Abrechnung ist wieder ein Entwurf. Die 2 neuen Vorauszahlungen sind aus den Mietverträgen wieder entfernt.'
    assert len(rows(house.client, RENTS, (house.quast,))) == 1 and ticked(page) == [house.quast, house.rehbein], 'the choice is still there'
    page = finished()
    term = value(house.client, 'SELECT MAX(ID) FROM LeaseTerms WHERE LeaseID = ?', (house.quast,))
    lease = browser.get(f'/leases?id={house.quast}&term={term}')
    browser.submit(lease.form('/leases/term/save'), {'term_OperatingAdvanceCents': '140'})
    assert 'Im Mietvertrag steht inzwischen eine andere Vorauszahlung.' in words(box(browser.get(house.address)))
    page = browser.press(browser.get(house.address), 'Wieder öffnen')
    assert page.flash[0].endswith('Die neue Vorauszahlung ist aus dem Mietvertrag wieder entfernt. '
                                  'Eine Miethöhe wurde inzwischen von Hand geändert und bleibt stehen.')
    finish(browser, page)
    today[0] = '2026-06-01'
    page = browser.press(browser.get(house.address), 'Wieder öffnen')
    assert page.flash[0].endswith('Die neuen Vorauszahlungen gelten schon und bleiben im Mietvertrag.')


def test_what_was_typed_is_still_there_when_it_is_refused(browser, house):
    page = take(browser, browser.get(house.address), {
        'from': '2026-07-01', 'lease': [house.quast], f'operating{house.quast}': '1x0', f'heating{house.rehbein}': '80'})
    assert page.status == 400 and page.flash == ('Quast: „1x0“ ist kein Betrag. Bitte zum Beispiel 125,00 eintragen.', 'error')
    form = form_of(page)
    assert (form.value('from'), ticked(page)) == ('2026-07-01', [house.quast]) and markup_problems(page.text) == []
    assert [form.value(f'operating{house.quast}'), form.value(f'heating{house.rehbein}')] == ['1x0', '80']
    assert value(house.client, 'SELECT NewAdvanceFrom FROM Settlements') is None
    page = take(browser, page, {f'operating{house.quast}': ''})
    assert page.status == 400 and page.flash[0] == 'Quast: Für die neue Vorauszahlung fehlt der Betrag.'
    cost = value(house.client, 'SELECT MIN(ID) FROM SettlementItems')
    page = take(browser, page, {f'operating{house.quast}': '130', f'AmountCents{cost}': '?'})
    assert page.status == 400 and page.flash[1] == 'error' and form_of(page).value(f'operating{house.quast}') == '130', 'nor by another field'
    page = take(browser, page, {f'AmountCents{cost}': '2.928,00'})
    assert page.status == 200 and page.flash[0] == 'Gespeichert. 1 Anschreiben nennt eine neue Vorauszahlung ab 01.07.2026.'


def test_another_month_brings_its_own_proposal(browser, house):
    """For July the user has entered an advance by hand. Picking July alone must not put the amounts shown for May in its place."""
    house.inside(lambda: house.rent(house.rehbein, '2026-07-01', operating=12500, heating=7500))
    page = browser.get(house.address)
    assert 'Ab 01.07.2026 steht im Mietvertrag schon eine andere Vorauszahlung: 200,00 €.' in words(box(page)) and ticked(page) == []
    page = take(browser, page, {'from': '2026-07-01', 'lease': [house.rehbein]})
    form = form_of(page)
    assert [form.value(f'operating{house.rehbein}'), form.value(f'heating{house.rehbein}')] == ['125,00', '75,00']
    assert 'So steht es ab diesem Tag schon im Mietvertrag.' in words(box(page))
    finish(browser, page)
    assert rows(house.client, RENTS, (house.rehbein,))[1:] == [('2026-07-01', 12500, 7500, 1)]


def test_to_say_nothing_is_an_answer(browser, house):
    page = take(browser, browser.get(house.address), {'lease': []})
    assert page.flash[0] == 'Gespeichert. Kein Anschreiben nennt eine neue Vorauszahlung.' and 'attention' not in box(page) and ticked(page) == []
    assert 'Vorauszahlung' not in question(page)
    assert finish(browser, page).flash[0] == 'Abgeschlossen: 2 Abrechnungen als PDF abgelegt.'
    assert box(browser.get(house.address)) == ''


def test_a_day_that_has_come_asks_for_another_one(browser, house, today):
    page = take(browser, browser.get(house.address), {'lease': [house.rehbein]})
    today[0] = '2026-05-04'
    page = browser.get(house.address)
    assert 'sollte ab 01.05.2026 gelten. Der Tag ist vorbei: Bitte einen späteren Monat übernehmen.' in words(box(page))
    page = finish(browser, page)
    assert page.status == 400 and page.flash[1] == 'error' and 'ab 01.05.2026 gelten' in page.flash[0]
    assert form_of(page).value('from') == '2026-07-01' and ticked(page) == [house.rehbein]
    page = take(browser, page)
    assert finish(browser, page).flash[0].endswith('Eine neue Vorauszahlung ist im Mietvertrag eingetragen.')
    assert rows(house.client, RENTS, (house.rehbein,))[1:] == [('2026-07-01', 12200, 7200, 1)]


def test_an_old_statement_says_why_nothing_is_ticked(browser, house, today):
    today[0] = '2027-02-01'
    page = browser.get(house.address)
    assert 'Der Abrechnungszeitraum ist seit mehr als einem Jahr vorbei. Angekreuzt ist deshalb nichts.' in words(box(page))
    assert ticked(page) == [] and 'attention' not in box(page) and 'vorgeschlagen' not in page.plain()


def test_who_may_only_read_sees_it_and_changes_nothing(reader, browser, house):  # noqa: F811
    page = Page(reader.get(house.address))
    said = words(box(page))
    assert 'Betriebskosten 194,00 € 100,00 € –' in said, 'nothing is proposed for the first of them'
    assert 'Tanne-2 · Rehbein Betriebskosten 122,00 € 110,00 € 122,00 € Heizkosten 72,00 € 65,00 € 72,00 €' in said
    assert not re.search('<input|<button|<select', box(page))
    refused = reader.post('/settlements/update', {**FORGED, 'id': house.number, 'from': DAY, 'lease': house.rehbein, f'operating{house.rehbein}': '122'})
    assert refused.status == 403 and value(house.client, 'SELECT COUNT(*) FROM SettlementAdvances') == 0


def test_a_house_without_any_advance_says_so_and_leads_to_the_leases(browser, house):
    """The rents were entered as one sum. Without a word the letters would ask for all of the costs."""
    tell = 'Im Mietvertrag steht für diesen Zeitraum keine Vorauszahlung'
    assert tell not in browser.get(house.address).plain()
    house.inside(lambda: house.db.execute(f'UPDATE LeaseTerms SET {OPERATING} = 0, {HEATING} = 0 WHERE LeaseID = ?', (house.quast,)))
    page = browser.get(house.address)
    assert f'Tanne-1 · Quast: {tell}, das Anschreiben verlangt alle Kosten. Steckt sie in der Miete, bitte dort die Miethöhe aufteilen.' in notes(page)
    house.inside(lambda: house.db.execute(f'UPDATE LeaseTerms SET {OPERATING} = 0, {HEATING} = 0'))
    page = browser.get(house.address)
    assert box(page) == ''
    assert ('Tanne-1 · Quast, Tanne-2 · Rehbein: In den Mietverträgen steht für diesen Zeitraum keine Vorauszahlung, die Anschreiben verlangen alle '
            'Kosten. Steckt sie in der Miete, bitte dort die Miethöhe aufteilen.') in notes(page)
    # the way out: the rent of the lease is split, and the statement knows what to take off and what to propose
    lease = browser.get(page.link('Tanne-1 · Quast'))
    form = browser.get(next(href for text, href in lease.links if text == '✏️' and 'term=' in href)).form('/leases/term/save')
    browser.submit(form, {'term_ColdRentCents': '400', 'term_OperatingAdvanceCents': '100'})
    page = browser.get(house.address)
    assert notes(page)[0].startswith(f'Tanne-2 · Rehbein: {tell}') and 'Betriebskosten 194,00 € 100,00 €' in words(box(page))


def test_what_is_open_about_a_rent_leads_to_the_lease(browser, house):
    def pay() -> None:
        for month in range(1, 13):
            day = f'2025-{month:02d}-03'
            house.db.insert('Bookings', {'BookingDate': day, 'AmountCents': 72000, 'CostTypeID': house.db.val("SELECT ID FROM CostTypes WHERE Code = 'MIETE'"),
                                         'LeaseID': house.rehbein, 'PropertyID': house.flats[1], 'PeriodFrom': day[:8] + '01'})
    house.inside(pay)
    page = browser.get(house.address)
    assert 'Im Mietvertrag ist noch offen, ob die Miete angepasst wurde. Ansehen' in words(box(page)) and ticked(page) == []
    assert 'Wurde die Miete angepasst?' in browser.get(page.link('Ansehen')).plain()


@pytest.mark.parametrize('sent', [
    {'from': '2026-05-02'}, {'from': '2026-03-01'}, {'from': ''}, {'lease': '4711'}, {'operating': '-5'}, {'from': "2026-05-01' OR 1=1"}])
def test_a_forged_form_changes_nothing(writer, house, sent):  # noqa: F811
    fields = {**FORGED, 'id': house.number, 'from': DAY, 'lease': house.quast, f'operating{house.quast}': '122', **sent}
    if 'operating' in sent:
        fields[f'operating{house.quast}'] = fields.pop('operating')
    assert writer.post('/settlements/update', fields).status == 400
    assert value(house.client, 'SELECT COUNT(*) FROM SettlementAdvances') == 0 and value(house.client, 'SELECT NewAdvanceFrom FROM Settlements') is None
    assert value(house.client, 'SELECT Title FROM Settlements') != FORGED['Title'], 'all of it or nothing'
    assert writer.post('/settlements/update', {**fields, 'id': 4711}).status == 404


@pytest.mark.parametrize('seen', ['', ':', '::::::::', 'x:x:x:x:x', '4711:x::122,00:', '{"a": 1}', '1' * 4000, 'é:\u00b2:\x00'])
def test_what_the_page_is_said_to_have_shown_may_be_anything(writer, house, seen):  # noqa: F811
    """It only tells a choice from a proposal. Nonsense in it breaks nothing, and what was typed counts."""
    fields = {**FORGED, 'id': house.number, 'from': DAY, 'seen_from': DAY, 'seen': seen, 'lease': house.quast, f'operating{house.quast}': '130'}
    assert writer.post('/settlements/update', {**fields, 'do': ''}).status == 303
    assert rows(house.client, 'SELECT LeaseID, OperatingAdvanceCents FROM SettlementAdvances') == [(house.quast, 13000)]


# ── one form with the rest of the draft ──────────────────────────────────────

SAVE, REBUILD = 'Speichern', 'Kosten neu aus den Buchungen holen'
CHOICE = 'SELECT LeaseID, OperatingAdvanceCents, HeatingAdvanceCents FROM SettlementAdvances ORDER BY LeaseID'


@pytest.mark.parametrize('button', [SAVE, REBUILD, None])
def test_a_proposal_nobody_has_touched_stays_a_proposal(browser, house, button):
    """Whatever is saved on the page, no letter gets anything the user has not put there. ``None``: the Enter key."""
    page = browser.submit(form_of(browser.get(house.address)), {'Notes': 'Anruf am Montag'}, button=button)
    assert page.flash[0].startswith('Gespeichert.') and 'Anschreiben' not in page.flash[0]
    assert value(house.client, 'SELECT Notes FROM Settlements') == 'Anruf am Montag' and value(house.client, 'SELECT NewAdvanceFrom FROM Settlements') is None
    assert ticked(page) == [house.rehbein] and 'steht sie noch nicht' in question(page)
    done = finish(browser, page)
    assert done.flash == ('Abgeschlossen: 2 Abrechnungen als PDF abgelegt.', 'success') and len(rows(house.client, RENTS, (house.rehbein,))) == 1


def test_the_enter_key_saves_and_does_nothing_else(browser, house):
    """It presses the first button of the form in the order of the page, and the box stands before the title and the positions."""
    page = browser.get(house.address)
    assert form_of(page).buttons[0] == (SAVE, None, '', None) and form_of(page).buttons[1][0] == TAKE
    assert re.search(r'<button[^>]*type="submit"[^>]* hidden[^>]*>Speichern</button>', box(page))


@pytest.mark.parametrize('button', [SAVE, REBUILD, None])
@pytest.mark.parametrize('changes, chosen', [
    ({'Quast': '150'}, [('Quast', 15000, None), ('Rehbein', None, None)]), ({'Quast': None}, [('Quast', None, None), ('Rehbein', None, None)]),
    ({'from': '2026-07-01'}, [('Rehbein', None, None)])])
def test_every_button_takes_along_what_was_changed_in_the_box(browser, house, button, changes, chosen):
    page, form = browser.get(house.address), {}
    if 'Quast' in changes:
        form['lease'] = [house.quast, house.rehbein]
        form.update({f'operating{house.quast}': changes['Quast']} if changes['Quast'] else {})
    form.update({'from': changes['from']} if 'from' in changes else {})
    page = browser.submit(form_of(page), form, button=button)
    day = '01.07.2026' if 'from' in changes else '01.05.2026'
    told = f'2 Anschreiben nennen eine neue Vorauszahlung ab {day}.' if len(chosen) == 2 else f'1 Anschreiben nennt eine neue Vorauszahlung ab {day}.'
    assert page.flash[0].startswith('Gespeichert.') and page.flash[0].endswith(told) and told in question(page)
    assert rows(house.client, CHOICE) == [({'Quast': house.quast, 'Rehbein': house.rehbein}[who], *cents) for who, *cents in chosen]


def test_an_amount_beside_an_empty_box_is_no_choice(browser, house):
    page = browser.submit(form_of(browser.get(house.address)), {f'operating{house.quast}': '150'}, button=SAVE)
    assert page.flash[0] == 'Gespeichert.' and rows(house.client, CHOICE) == []


def test_the_button_of_the_box_takes_the_positions_along(browser, house):
    """The costs come first: what is taken as proposed follows what was typed in the same go."""
    page = browser.get(house.address)
    heating = value(house.client, "SELECT i.ID FROM SettlementItems i JOIN CostTypes c ON c.ID = i.CostTypeID WHERE c.Code = 'HEIZUNG'")
    page = take(browser, page, {f'AmountCents{heating}': '1.920,00', 'Title': 'Abrechnung mit Tee'})
    assert form_of(page).value(f'heating{house.rehbein}') == '80,00' and value(house.client, 'SELECT Title FROM Settlements') == 'Abrechnung mit Tee'
    assert rows(house.client, CHOICE) == [(house.rehbein, None, None)], 'as proposed, not the number the page had shown'
    assert page.status == 200 and '#advances' in page.url


def test_finishing_asks_again_when_the_letters_say_more_than_the_question_did(browser, house):
    page = browser.get(house.address)
    assert 'steht sie noch nicht' in question(page)
    page = finish(browser, page, {'lease': [house.quast, house.rehbein], f'operating{house.quast}': '150', 'Notes': 'fast fertig'})
    assert page.flash == ('Gespeichert, aber noch nicht abgeschlossen. 2 Anschreiben nennen eine neue Vorauszahlung ab 01.05.2026. '
                          'Bitte ansehen und noch einmal abschließen.', 'warn')
    assert rows(house.client, 'SELECT Status, Notes FROM Settlements') == [('draft', 'fast fertig')] and value(house.client, 'SELECT COUNT(*) FROM Documents') == 0
    assert '2 Anschreiben nennen eine neue Vorauszahlung ab 01.05.2026.' in question(page)
    page = finish(browser, page, {'lease': [house.quast]})
    assert page.flash[1] == 'warn' and '1 Anschreiben nennt eine neue Vorauszahlung ab 01.05.2026.' in question(page), 'one less is not what was asked either'
    page = finish(browser, page, {'from': '2026-06-01'})
    assert page.flash[1] == 'warn' and 'ab 01.06.2026.' in question(page)
    page = finish(browser, page, {f'operating{house.quast}': '160'})
    assert page.flash == ('Abgeschlossen: 2 Abrechnungen als PDF abgelegt. Eine neue Vorauszahlung ist im Mietvertrag eingetragen.', 'success')
    assert rows(house.client, RENTS, (house.quast,))[1:] == [('2026-06-01', 16000, 0, 1)], 'another amount is finished as it stands on the page'
    assert len(rows(house.client, RENTS, (house.rehbein,))) == 1


def test_to_take_all_ticks_away_and_finish_is_what_the_question_says(browser, house):
    page = finish(browser, browser.get(house.address), {'lease': []})
    assert page.flash == ('Abgeschlossen: 2 Abrechnungen als PDF abgelegt.', 'success') and box(page) == ''
