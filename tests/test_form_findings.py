# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""What the run through the forms found (``uimmo.demo.walk``), each as a test of its own.

A form that is filled in the way a person fills it in leaves fields empty that a set-up by
code always sets. These are the cases where that broke something.
"""
from tests.web_client import clean_state, flash, reader, site, value, writer  # noqa: F401

COMPANY = {'ContactType': 'Company', 'Company': 'Stadtwerke Beispielstadt GmbH', 'Country': 'Deutschland',
           'IsSupplier': '1', 'action': 'save'}


def test_a_company_without_a_salutation_is_saved(writer, site):
    """The select box "Anrede" starts empty, and a company has none."""
    response = writer.post('/contacts/save', COMPANY)
    assert response.status == 303
    assert value(site.a, 'SELECT Salutation FROM Contacts') == ''


def test_a_refused_form_keeps_the_links_of_its_page(writer):
    """The page that shows the error is drawn by the action. Its period buttons, filters and
    list links must still lead to the page and not to the address of the action."""
    response = writer.post('/properties/save', {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': ''})
    assert response.status == 400
    assert 'href="/properties/save' not in response.text
    assert 'method="get" action="/properties/save"' not in response.text
    assert 'method="get" action="/properties"' in response.text and 'href="/properties?' in response.text


def test_a_refused_form_keeps_the_filter_of_its_list(writer):
    writer.post('/properties/save', {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Haus',
                                     'LandArea': '500', 'LivingArea': '100', 'IsActive': '1'})
    assert 'class="pill active">nur Einheiten' in writer.get('/properties?kind=units').text
    response = writer.post('/properties/save', {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': ''})
    assert 'class="pill active">nur Einheiten' in response.text


# ── which flat a text means ──────────────────────────────────────────────────

FLAT_TEXTS = ['Grundsteuer 2025 Birkenweg 12 Whg 2', 'Objekt: Birkenweg 12, 54321 Beispielstadt, Wohnung Nr. 2',
              'Hausgeld WEG Birkenweg 12 WE 2 03/2025', 'Birkenweg 12 Wohnung 2', 'Birkenweg 12, Whg. Nr 2',
              'Birkenweg 12 Einheit 2']


def _flats(db_):
    from uimmo import properties
    top = properties.save(db_, None, {'OwnershipType': 'Condominium', 'ObjectType': 'Building', 'Abbreviation': 'Birke12',
                                      'Street': 'Birkenweg 12', 'LandArea': 900.0, 'LivingArea': 340.0, 'ShareTotal': 1000,
                                      'Country': 'Deutschland', 'IsActive': 1})
    ids = {'top': top}
    for number, share in ((2, 210), (4, 190)):
        ids[number] = properties.save(db_, None, {
            'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': top, 'Abbreviation': f'Birke12-WE{number}',
            'Name': f'Wohnung {number}', 'Share': share, 'IsActive': 1})
    return ids, properties.tree(db_)


def test_a_flat_is_found_however_the_paper_calls_it(db):
    from uimmo import properties
    ids, tree = _flats(db)
    for words in FLAT_TEXTS:
        found, _ = properties.find_mentioned(tree, words)
        assert found is not None and found['ID'] == ids[2], words
    assert properties.find_mentioned(tree, 'Birkenweg 12 Whg 4')[0]['ID'] == ids[4]


def test_the_house_alone_is_the_house_and_another_number_is_no_flat(db):
    from uimmo import properties
    ids, tree = _flats(db)
    for words in ('Grundsteuer Birkenweg 12', 'Birkenweg 12 Whg 21', 'Birkenweg 12 Rechnung Nr. 2'):
        assert properties.find_mentioned(tree, words)[0]['ID'] == ids['top'], words


# ── one payee, several objects ───────────────────────────────────────────────

def _town_pays(db_, cost, booked: list, purpose: str):
    """Book land tax payments to one town for ``booked`` objects, then suggest for a new one."""
    from uimmo import banking, suggest
    from uimmo.util import make_iban
    account = banking.save_account(db_, None, {'Name': 'Konto', 'IBAN': make_iban('DE', '500000000000000001'),
                                               'AccountType': 'Giro', 'IsActive': 1})
    town = make_iban('DE', '500000000000000002')

    def movement(number, text):
        return db_.insert('BankTransactions', {
            'BankAccountID': account, 'BookingDate': f'2025-08-{number:02d}', 'AmountCents': -20000 - number,
            'CounterpartyName': 'Stadt Beispielstadt', 'CounterpartyIBAN': town, 'Purpose': text,
            'DedupKey': f'k{number}'})

    for number, (property_id, text) in enumerate(booked, 1):
        tx = movement(number, text)
        banking.book(db_, tx, [{'AmountCents': -20000 - number, 'CostTypeID': cost('GRUNDSTEUER'),
                                'PropertyID': property_id}], learn=True)
    new = movement(20, purpose)
    return suggest.suggest(db_, dict(db_.get('BankTransactions', new)))


def test_a_rule_for_another_flat_of_the_house_is_not_safe(db, cost):
    """The town was paid for flat 4. A payment that names the house, or flat 2, is not flat 4's."""
    ids, _ = _flats(db)
    for purpose in ('Grundsteuer 2025 Birkenweg 12 Whg 2', 'Grundsteuer 2025 Birkenweg 12'):
        db.execute('DELETE FROM Bookings')
        db.execute('DELETE FROM BankTransactions')
        db.execute('DELETE FROM BookingRules')
        db.execute('DELETE FROM BankAccounts')
        found = _town_pays(db, cost, [(ids['top'], 'Grundsteuer 2024 Birkenweg 12'),
                                      (ids[4], 'Grundsteuer 2025 Birkenweg 12 Whg 4')], purpose)
        wrong = [s for s in found if s.safe and s.lines[0]['PropertyID'] == ids[4]]
        assert wrong == [], (purpose, [(s.score, s.reasons) for s in wrong])


def test_a_rule_stays_safe_where_the_purpose_names_its_flat(db, cost):
    ids, _ = _flats(db)
    found = _town_pays(db, cost, [(ids['top'], 'Grundsteuer 2024 Birkenweg 12'),
                                  (ids[4], 'Grundsteuer 2025 Birkenweg 12 Whg 4')], 'Grundsteuer 2026 Birkenweg 12 Whg 4')
    assert found[0].safe and found[0].lines[0]['PropertyID'] == ids[4]


def test_a_single_rule_for_a_payee_stays_safe(db, cost):
    ids, _ = _flats(db)
    found = _town_pays(db, cost, [(ids[4], 'Grundsteuer 2025 Birkenweg 12 Whg 4')], 'Grundsteuer 2026 Birkenweg 12 Whg 4')
    assert found[0].safe and found[0].lines[0]['PropertyID'] == ids[4]


# ── the forms of the new cases ───────────────────────────────────────────────

def _house(client_id):
    import contextlib
    from uimmo import properties
    from uimmo.db import open_client
    with contextlib.closing(open_client(client_id, 'test')) as db_:
        top = properties.save(db_, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Haus',
                                          'LandArea': 400.0, 'LivingArea': 200.0, 'Country': 'Deutschland', 'IsActive': 1})
        units = [properties.save(db_, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': top,
                                             'Abbreviation': f'Haus-{name}', 'LivingArea': 100.0, 'IsActive': 1})
                 for name in ('A', 'B')]
        cleaning = db_.val("SELECT ID FROM CostTypes WHERE Code = 'GEBAEUDEREINIGUNG'")
    return top, units, cleaning


def test_the_key_page_stores_who_takes_no_part(writer, site):
    top, units, cleaning = _house(site.a)
    form = {'property': top, 'cost_type': cleaning, 'AllocationKey': 'living_area', 'MeterType': '', 'without': [units[0]]}
    assert writer.post('/masterdata/keys/save', form).status == 303
    assert value(site.a, 'SELECT PropertyID FROM PropertyCostExclusions') == units[0]
    page = writer.get(f'/masterdata/keys?property={top}').text
    assert f'name="without" value="{units[0]}" form="key{cleaning}" checked' in page
    assert writer.post('/masterdata/keys/save', {**form, 'without': []}).status == 303
    assert value(site.a, 'SELECT COUNT(*) FROM PropertyCostExclusions') == 0


def test_the_key_page_refuses_to_leave_out_everyone(writer, site):
    top, units, cleaning = _house(site.a)
    response = writer.post('/masterdata/keys/save', {'property': top, 'cost_type': cleaning, 'AllocationKey': 'living_area',
                                                    'without': units})
    assert 'Mindestens eine Einheit' in flash(writer.get(f'/masterdata/keys?property={top}'))[0]
    assert value(site.a, 'SELECT COUNT(*) FROM PropertyCostExclusions') == 0


def test_the_lease_form_has_the_mark_for_own_use(writer, site):
    import contextlib
    from uimmo import contacts
    from uimmo.db import open_client
    top, units, _ = _house(site.a)
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        owner = contacts.save(db_, None, {'ContactType': 'Person', 'LastName': 'Eigner', 'Country': 'Deutschland'})
    assert 'name="IsOwnUse"' in writer.get(f'/leases?new=1&property={units[0]}').text
    response = writer.post('/leases/save', {'PropertyID': units[0], 'Tenant1': owner, 'IsOwnUse': '1',
                                           'StartDate': '2019-01-01', 'Persons': '2'})
    assert response.status == 303
    assert value(site.a, 'SELECT IsOwnUse FROM Leases') == 1
    assert 'Eigennutzung (Eigner)' in writer.get('/leases?year=all').text


def _statement_paper(client_id, unit):
    import contextlib
    from uimmo import files
    from uimmo.billing import settlement
    from uimmo.db import open_client
    content = ('Hausgeldabrechnung 2025\nKostenart Gesamtkosten Ihr Anteil\nUmlagefähige Kosten\nMüllabfuhr 2.400,00 480,00\n'
               'Nicht umlagefähige Kosten\nVerwaltervergütung 1.800,00 360,00\nGesamtkosten 4.200,00 840,00\n')
    with contextlib.closing(open_client(client_id, 'test')) as db_:
        top = db_.get('Properties', unit)['ParentID']
        document, _ = files.store(db_, 'Documents', 'Abrechnung.pdf', f'%PDF-1.4 made up for {unit}'.encode(), values={
            'DocumentTypes': 'weg_statement', 'DocumentDate': '2026-03-01', 'PropertyID': unit})
        db_.execute('INSERT INTO DocumentTexts (DocumentID, Text) VALUES (?, ?)', (document, content))
        number = settlement.create(db_, top, '2025-01-01', '2025-12-31')
    return number, document


def test_the_page_offers_what_can_be_passed_on_and_takes_what_is_ticked(writer, site):
    _, units, _ = _house(site.a)
    number, document = _statement_paper(site.a, units[0])
    assert f'/settlements/statement?id={number}&amp;document={document}' in writer.get(f'/settlements?id={number}').text
    page = writer.get(f'/settlements/statement?id={number}&document={document}').text
    assert 'name="take" value="0" checked' in page and 'name="take" value="1" checked' not in page
    assert 'Die Summen des Papiers stimmen' in page
    refuse = value(site.a, "SELECT ID FROM CostTypes WHERE Code = 'MUELL'")
    response = writer.post('/settlements/statement/apply', {
        'settlement': number, 'document': document, 'unit': units[0], 'count': '2', 'take': ['0'],
        'label0': 'Müllabfuhr', 'amount0': '480,00', 'type0': refuse})
    assert response.status == 303
    assert flash(writer.get(response.header('Location')))[0] == '1 Posten übernommen.'
    assert value(site.a, 'SELECT AmountCents FROM SettlementItems WHERE DocumentID = ?', (document,)) == 48000
    assert value(site.a, 'SELECT SourceTotalCents FROM SettlementItems WHERE DocumentID = ?', (document,)) == 240000


def test_taking_positions_is_refused_where_it_must_be(writer, reader, site):
    _, units, _ = _house(site.a)
    number, document = _statement_paper(site.a, units[0])
    refuse = value(site.a, "SELECT ID FROM CostTypes WHERE Code = 'MUELL'")
    form = {'settlement': number, 'document': document, 'unit': units[0], 'count': '2', 'take': ['0'],
            'label0': 'Müllabfuhr', 'amount0': '480,00', 'type0': refuse}
    assert reader.post('/settlements/statement/apply', form).status == 403
    for change, message in (({'count': '3'}, 'neu gelesen'), ({'take': ['7']}, 'Unbekannter Posten'),
                            ({'amount0': 'viel'}, 'nicht lesbar'), ({'type0': ''}, 'Kostenart'),
                            ({'unit': ''}, 'Einheit'), ({'take': []}, 'kein Posten')):
        writer.post('/settlements/statement/apply', {**form, **change})
        told = flash(writer.get(f'/settlements?id={number}'))
        assert told and told[1] == 'error' and message in told[0], change
    assert writer.post('/settlements/statement/apply', {**form, 'document': '999'}).status == 404
    assert writer.get(f'/settlements/statement?id={number}&document=999').status == 404
    assert value(site.a, 'SELECT COUNT(*) FROM SettlementItems') == 0


def test_a_paper_of_another_house_cannot_be_taken(writer, site):
    import contextlib
    from uimmo import properties
    from uimmo.db import open_client
    _, units, _ = _house(site.a)
    with contextlib.closing(open_client(site.a, 'test')) as db_:
        other = properties.save(db_, None, {'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Fremd',
                                            'LandArea': 1.0, 'LivingArea': 1.0, 'Country': 'Deutschland', 'IsActive': 1})
        flat = properties.save(db_, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': other,
                                           'Abbreviation': 'Fremd-1', 'IsActive': 1})
    number, _ = _statement_paper(site.a, units[0])
    _, foreign = _statement_paper(site.a, flat)
    assert writer.get(f'/settlements/statement?id={number}&document={foreign}').status == 404


# ── the filter by property that hides what was just uploaded ─────────────────

def _three_papers(client_id):
    """One paper of flat A, one of the house, one that belongs to nothing."""
    import contextlib
    from uimmo import files
    from uimmo.db import open_client
    top, units, _ = _house(client_id)
    with contextlib.closing(open_client(client_id, 'test')) as db_:
        for name, values, links in (('Vertrag A.pdf', {}, [('Property', units[0])]),
                                    ('Grundsteuer Haus.pdf', {'PropertyID': top}, []),
                                    ('Abrechnung alt.pdf', {}, [])):
            files.store(db_, 'Documents', name, f'%PDF-1.4 {name}'.encode(), links,
                        values={'DocumentDate': '2022-05-01', 'Description': name[:-4], **values})
    return top, units


def test_the_list_of_documents_says_what_the_filter_by_property_hides(writer, site):
    """Found by a user: nine documents counted on the first page, one in the list. A property was still chosen
    from another page, and old statements uploaded without one were nowhere to be seen."""
    top, units = _three_papers(site.a)
    page = writer.get(f'/documents?year=all&property={units[0]}').text
    assert 'Vertrag A' in page and 'Abrechnung alt' not in page
    assert 'Grundsteuer Haus' in page                                 # a paper of the house belongs to its flats
    assert '1 weiteres Dokument gehört nicht zu Haus-A.' in page
    assert 'href="/documents?year=all&amp;property="' in page and 'Alle Objekte zeigen' in page
    assert 'class="filterActive"' in page
    page = writer.get(f'/documents?year=all&property={units[1]}').text
    assert '2 weitere Dokumente gehören nicht zu Haus-B.' in page and 'Vertrag A' not in page
    everything = writer.get('/documents?year=all&property=').text
    assert all(name in everything for name in ('Vertrag A', 'Grundsteuer Haus', 'Abrechnung alt'))
    assert 'gehört nicht zu' not in everything and 'gehören nicht zu' not in everything
    assert 'filterActive' not in everything
    assert 'Abrechnung alt' in writer.get('/documents?year=all').text          # the filter is off for good


def test_the_way_to_a_new_record_does_not_set_the_filter(writer, site):
    """How the filter got there: "Neuer Mietvertrag" on the page of a flat names the flat in its address, and
    that was taken for the choice of a filter - for every list, from then on."""
    top, units = _three_papers(site.a)
    for address in (f'/leases?new=1&property={units[0]}', f'/settlements?new=1&property={top}',
                    f'/leases?new=1&document=1&property={units[0]}'):
        page = writer.get(address)
        assert page.status == 200 and 'filterActive' not in page.text, address
        assert '3 Dokumente' in writer.get('/documents?year=all').text, address
    assert f'<option value="{units[0]}" selected>' in writer.get(f'/leases?new=1&property={units[0]}').text   # still prefilled
    assert 'filterActive' in writer.get(f'/leases?property={units[0]}').text                                  # a real choice
    assert '2 Dokumente' in writer.get('/documents?year=all').text
    # the select box of the menu is a choice on the page of an empty form too
    page = writer.get('/leases?new=1&property=').text
    assert 'filterActive' in page and '<input type="hidden" name="filter" value="1">' in page
    assert 'filterActive' not in writer.get('/leases?new=1&filter=1&property=').text
    assert 'filterActive' in writer.get(f'/leases?new=1&filter=1&property={units[1]}').text


def test_all_years_counts_from_the_first_page_of_a_session(writer, site):
    """Found while testing the note: "Alle" as the very first choice of a period was taken for "nothing
    chosen yet" and answered with the current year."""
    _three_papers(site.a)                                             # dated 2022
    assert '3 Dokumente' in writer.get('/documents?year=all').text


def test_the_note_counts_only_what_the_other_filters_would_show(writer, site):
    top, units = _three_papers(site.a)
    page = writer.get(f'/documents?year=2025&property={units[0]}').text       # nothing is dated 2025
    assert 'gehört nicht zu' not in page and 'gehören nicht zu' not in page
    page = writer.get(f'/documents?year=all&search=Abrechnung&property={units[0]}').text
    assert '1 weiteres Dokument gehört nicht zu Haus-A.' in page


# ── what the statement of a property manager ends in ─────────────────────────

def test_a_credit_from_the_property_manager_is_house_money_and_not_a_tenants_payment(db, cost):
    """The purpose says "Guthaben", which is also a word for what a tenant gets back. The paper decides."""
    from uimmo import banking, files, suggest
    from uimmo.util import make_iban
    ids, _ = _flats(db)
    manager = make_iban('DE', '500000000000000009')
    account = banking.save_account(db, None, {'Name': 'Konto', 'IBAN': make_iban('DE', '500000000000000001'),
                                               'AccountType': 'Giro', 'IsActive': 1})
    files.store(db, 'Documents', 'Abrechnung.pdf', b'%PDF-1.4 statement', values={
        'DocumentTypes': 'weg_statement', 'BaseType': 'voucher', 'DocumentDate': '2026-03-18', 'AmountCents': 9246,
        'PropertyID': ids[4], 'CounterpartyIBAN': manager, 'CounterpartyName': 'Hausverwaltung Kranich GmbH',
        'PeriodFrom': '2025-01-01', 'PeriodTo': '2025-12-31', 'Status': 'confirmed'})
    tx = db.insert('BankTransactions', {
        'BankAccountID': account, 'BookingDate': '2026-04-15', 'AmountCents': 9246, 'DedupKey': 'credit',
        'CounterpartyName': 'Hausverwaltung Kranich GmbH', 'CounterpartyIBAN': manager,
        'Purpose': 'Guthaben Hausgeldabrechnung 2025 WEG Birkenweg 12 WE 4'})
    found = suggest.suggest(db, dict(db.get('BankTransactions', tx)))
    safe = [s for s in found if s.safe]
    assert safe and all(s.lines[0]['CostTypeID'] == cost('HAUSGELD') for s in safe)
    assert safe[0].lines[0]['PropertyID'] == ids[4] and safe[0].lines[0]['AmountCents'] == 9246


# ── the menu row in a narrow window ──────────────────────────────────────────

def test_the_switch_of_stocks_and_the_sign_out_stand_apart_from_the_links(site):
    """The row does not wrap. What must stay in sight - which stock one works in, the switch,
    signing out - is its own part that never shrinks; the links give way."""
    import re
    from pathlib import Path
    from tests.web_client import Client, PASSWORD
    from uimmo import system
    user = system.create_user('zwei', PASSWORD, 'Zwei Bestände')
    system.set_grant(user, site.a, 'write')
    system.set_grant(user, site.b, 'read')
    browser = Client()
    assert browser.login('zwei').status == 303
    page = browser.get('/properties').text
    links = re.search(r'<nav class="menuLinks">(.*?)</nav>', page, re.S).group(1)
    right = re.search(r'<div class="menuRight">(.*?)</div>', page, re.S).group(1)
    assert 'href="/settlements"' in links and 'switch-client' not in links and '/logout' not in links
    assert 'action="/switch-client"' in right and 'action="/logout"' in right and 'Zwei Bestände' in right
    css = Path('uimmo/web/static/immo.css').read_text(encoding='utf-8')
    assert re.search(r'\.menuRight\s*\{[^}]*flex:\s*none', css)
    assert re.search(r'\.menuLinks[^{]*\{[^}]*min-width:\s*0[^}]*overflow-x:\s*auto', css)


def test_with_one_stock_its_name_stands_in_the_fixed_part(writer):
    import re
    right = re.search(r'<div class="menuRight">(.*?)</div>', writer.get('/properties').text, re.S).group(1)
    assert '<span class="muted">A</span>' in right and 'switch-client' not in right


# ── name and version of the app in the third row ─────────────────────────────

def test_the_third_row_ends_with_the_name_and_the_version_on_every_page(writer):
    """With the time filter and without, before signing in, and on the page of an error - once, and not
    in the menu row any more."""
    import re
    from tests.web_client import Client
    from uimmo.version import APP_VERSION
    name = f'<div class="appName"><strong>uImmo</strong> {APP_VERSION}</div></div></header>'
    for browser, address, has_period in ((writer, '/properties', True), (writer, '/masterdata', False),
                                         (writer, f"/transactions/import?token={'a' * 32}", False),
                                         (Client(), '/login', False)):
        page = browser.get(address).text
        assert page.count(name) == 1 and page.count('class="appName"') == 1, address
        row = re.search(r'<div class="menu3">(.*?)</header>', page, re.S).group(1)
        assert ('Zeitraum:' in row) is has_period, address
        assert 'uImmo' not in re.search(r'<div class="menu1">(.*?)<div class="menu2">', page, re.S).group(1), address


def test_the_name_stays_in_sight_when_the_window_is_narrow():
    """Like the right part of the menu row: the time filter gives way, the name does not."""
    import re
    from pathlib import Path
    css = Path('uimmo/web/static/immo.css').read_text(encoding='utf-8')
    assert re.search(r'\.appName\s*\{[^}]*margin-left:\s*auto[^}]*flex:\s*none', css)
    assert re.search(r'\.menuLinks, \.periodRow\s*\{[^}]*min-width:\s*0[^}]*overflow-x:\s*auto', css)


# ── forms that send themselves ───────────────────────────────────────────────

def test_a_form_that_sends_itself_gets_the_token_like_any_other():
    """Choosing another stock sends its form from the script. ``form.submit()`` skips the
    "submit" event, and with it the place where a POST form gets its token: the switch was
    refused in every real browser. The script has one place that puts the token on a form,
    and sending a form by script goes through it."""
    import re
    from pathlib import Path
    script = Path('uimmo/web/static/app.js').read_text(encoding='utf-8')
    change = re.search(r"addEventListener\('change',(.*?)\n  \}\);", script, re.S).group(1)
    assert 'data-autosubmit' in change
    assert not re.search(r'\.form\.submit\(\)', change), 'this skips the token'
    assert 'sendForm(' in change
    send = re.search(r'function sendForm\(form\) \{(.*?)\n  \}', script, re.S).group(1)
    assert 'addToken(form)' in send
    assert re.search(r"addEventListener\('submit',.*?addToken\(form\)", script, re.S)


def test_the_switch_is_the_only_form_that_posts_by_itself_and_the_server_takes_it(site):
    """What the script sends after the fix: the chosen stock and the token."""
    from tests.web_client import Client, PASSWORD
    from uimmo import system
    user = system.create_user('zwei', PASSWORD, 'Zwei')
    system.set_grant(user, site.a, 'write')
    system.set_grant(user, site.b, 'write')
    browser = Client()
    assert browser.login('zwei').status == 303
    assert browser.post('/switch-client', {'client': site.b}, csrf=False).status == 403
    assert browser.post('/switch-client', {'client': site.b}).status == 303
    page = browser.get('/properties').text
    assert f'<option value="{site.b}" selected>B</option>' in page
