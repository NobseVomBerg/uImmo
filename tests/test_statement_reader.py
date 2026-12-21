# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Reading the cost table of a property manager's statement or budget (``receipts.statement``).

Three managers, three ways of writing the same thing. The papers are made up
(``uimmo.demo.walk_papers``); the reader must find in each what the paper was made from, and
must say so when a paper does not add up.
"""
import pytest

from uimmo.db import seed
from uimmo.demo import walk_papers as world
from uimmo.receipts import rules, statement, text

COST_TYPES = [{'ID': number, 'Code': row[0], 'Keywords': row[8]} for number, row in enumerate(seed.COST_TYPES, 1)]
CODE = {row['ID']: row['Code'] for row in COST_TYPES}


def text_of(pdf: bytes) -> str:
    content, _, _ = text.extract(pdf, 'application/pdf')
    return content


def read(unit: str, budget: bool = False) -> statement.Statement:
    _, pdf = (world.budget if budget else world.statement)(unit)
    return statement.read(text_of(pdf), COST_TYPES)


def kind_of(content: str) -> str:
    reading = rules.Reading()
    rules._kind(reading, rules._lines(content))
    return reading.get('document_type')


# ── the three layouts ────────────────────────────────────────────────────────

@pytest.mark.parametrize('unit', list(world.UNIT_WEG))
def test_every_position_is_read_with_share_and_what_can_be_passed_on(unit):
    found = read(unit)
    costs = [p for p in found.positions if CODE.get(p.cost_type_id) != 'RUECKLAGE']
    wanted = world.statement_lines(unit)
    assert [(p.label, p.share_cents, p.allocatable_cents, CODE.get(p.cost_type_id)) for p in costs] == \
        [(w['label'], w['share'], w['allocatable'], w['code']) for w in wanted]
    reserve = [p for p in found.positions if CODE.get(p.cost_type_id) == 'RUECKLAGE']
    assert len(reserve) == 1 and reserve[0].allocatable_cents == 0
    assert reserve[0].share_cents == world.statement_totals(unit)['reserve']


@pytest.mark.parametrize('unit', list(world.UNIT_WEG))
def test_the_sums_of_the_paper_confirm_the_reading(unit):
    found = read(unit)
    totals = world.statement_totals(unit)
    assert found.sums_ok is True and found.notes == []
    assert found.allocatable_cents == totals['allocatable']
    assert (found.result_cents, found.advance_cents) == (totals['result'], totals['due'])


def test_the_cost_of_the_house_and_the_key_are_read_where_the_paper_gives_them():
    by_label = {p.label: p for p in read('Birke12-WE2').positions}
    assert (by_label['Gebäudeversicherung'].total_cents, by_label['Gebäudeversicherung'].key) == (286000, 'MEA 210 von 1.000')
    assert by_label['Wasser und Abwasser'].key == 'Verbrauch 88,00 von 420,00'
    assert by_label['Müllabfuhr'].key == 'Einheiten 1 von 5'
    assert {p.label: (p.total_cents, p.key) for p in read('Kastanie3-WE11').positions}['Aufzug Wartung und Strom'] == (412000, 'MEA')
    assert all(p.total_cents is None for p in read('Esche8-WE5').positions), 'this manager lists only the shares'
    assert {p.label: p.key for p in read('Esche8-WE5').positions}['Frischwasser'] == 'Verbrauch m³'


def test_a_part_that_can_be_passed_on_is_read_as_a_part():
    caretaker = next(p for p in read('Kastanie3-WE11').positions if p.label == 'Hausmeister')
    assert (caretaker.share_cents, caretaker.allocatable_cents) == (61440, 49152)


def test_every_position_carries_the_line_it_was_read_from():
    for position in read('Kastanie3-WE11').positions:
        assert position.label in position.quote and position.quote[0].isdigit()


@pytest.mark.parametrize('unit', list(world.UNIT_WEG))
def test_a_budget_gives_its_positions_and_the_new_house_money(unit):
    found = read(unit, budget=True)
    weg = world.WEGS[world.UNIT_WEG[unit]]
    assert (found.monthly_cents, found.monthly_from) == (weg['units'][unit]['new'], weg['new_from'])
    assert found.sums_ok is True and found.result_cents is None and found.advance_cents is None
    assert found.allocatable_cents == world.statement_totals(unit)['allocatable']


# ── papers that do not add up ────────────────────────────────────────────────

def test_a_sum_that_does_not_fit_is_said():
    _, pdf = world.statement('Birke12-WE2')
    content = text_of(pdf).replace('Hausmeister 3.600,00 MEA 1.000 210 756,00', 'Hausmeister 3.600,00 MEA 1.000 210 765,00')
    found = statement.read(content, COST_TYPES)
    assert found.sums_ok is False
    assert any('Summe umlagefähige Kosten' in note for note in found.notes)


def test_a_missed_line_is_noticed_by_the_sum():
    _, pdf = world.statement('Esche8-WE5')
    content = '\n'.join(line for line in text_of(pdf).split('\n') if not line.startswith('Gartenpflege'))
    assert statement.read(content, COST_TYPES).sums_ok is False


def test_a_paper_without_a_table_says_so():
    found = statement.read('Sehr geehrte Eigentümer,\ndie Versammlung findet am 12.05.2026 statt.\nBetrag 12,00', COST_TYPES)
    assert found.positions == [] and found.notes == ['Keine Kostentabelle gefunden.']


def test_a_paper_that_does_not_say_what_can_be_passed_on_leaves_it_open():
    content = ('Hausgeldabrechnung 2025\nKostenart Gesamtkosten Ihr Anteil\nMüllabfuhr 2.400,00 480,00\n'
               'Verwaltervergütung 1.800,00 360,00\nSumme 4.200,00 840,00\n')
    found = statement.read(content, COST_TYPES)
    assert [(p.label, p.total_cents, p.share_cents, p.allocatable_cents) for p in found.positions] == [
        ('Müllabfuhr', 240000, 48000, None), ('Verwaltervergütung', 180000, 36000, None)]
    assert found.sums_ok is True
    assert any('umlagefähig' in note for note in found.notes)


def test_a_reserve_is_never_passed_on_whatever_block_it_stands_in():
    content = ('Kostenart Gesamtkosten Ihr Anteil\nUmlagefähige Kosten\nMüllabfuhr 2.400,00 480,00\n'
               'Erhaltungsrücklage 5.000,00 1.050,00\n')
    assert [p.allocatable_cents for p in statement.read(content, COST_TYPES).positions] == [48000, 0]


def test_a_result_without_a_direction_is_not_guessed():
    content = 'Kostenart Ihr Anteil\nMüllabfuhr 480,00\nSumme 480,00\nAbrechnungsspitze 37,10\n'
    found = statement.read(content, COST_TYPES)
    assert found.result_cents is None and any('Nachzahlung oder ein Guthaben' in note for note in found.notes)


def test_a_credit_is_a_negative_result():
    content = 'Kostenart Ihr Anteil\nMüllabfuhr 480,00\nSumme 480,00\nIhr Guthaben 37,10\n'
    assert statement.read(content, COST_TYPES).result_cents == -3710


# ── the new monthly rate ─────────────────────────────────────────────────────

def rate(*lines) -> statement.Statement:
    out = statement.Statement()
    statement.monthly_rate(list(lines), out)
    return out


def test_the_rate_from_a_sentence_with_the_day_it_is_due():
    found = rate('Ihr alter monatlicher Hausgeldvorschuss: 425,00 €', 'Ihr neuer monatlicher Hausgeldvorschuss: 445,00 €',
                 'Die neuen Vorauszahlungen laut Wirtschaftsplan sind zum 01.02.2026 fällig.')
    assert (found.monthly_cents, found.monthly_from) == (44500, '2026-02-01')


def test_the_rate_from_a_table_must_add_up():
    head = 'Ihre Vorauszahlung bisher ab 01.07.2026 Differenz'
    good = rate(head, 'Hausgeld 379,00 399,00 20,00 monatlich', 'Rücklage 91,00 96,00 5,00 monatlich',
                'Gesamt 470,00 495,00 25,00 monatlich')
    assert (good.monthly_cents, good.monthly_from) == (49500, '2026-07-01')
    bad = rate(head, 'Gesamt 470,00 495,00 20,00 monatlich')
    assert bad.monthly_cents is None and bad.notes


def test_a_yearly_amount_is_no_monthly_rate():
    assert rate('Ihr neues Hausgeld jährlich: 5.340,00 €').monthly_cents is None


# ── which cost type a label means ────────────────────────────────────────────

@pytest.mark.parametrize('label, code', [
    ('Wasser und Abwasser', 'WASSER'), ('Niederschlagswasser', 'ABWASSER'), ('Schmutzwasser', 'ABWASSER'),
    ('Frischwasser', 'WASSER'), ('Heizung und Warmwasser', 'HEIZUNG'), ('Aufzug Wartung und Strom', 'AUFZUG'),
    ('Hausstrom', 'ALLGEMEINSTROM'), ('Treppenhausreinigung', 'GEBAEUDEREINIGUNG'), ('Straßenreinigung', 'STRASSENREINIGUNG'),
    ('Verwalterhonorar', 'VERWALTUNG'), ('Instandsetzung Dach', 'INSTANDHALTUNG'), ('Zuführung zur Erhaltungsrücklage', 'RUECKLAGE'),
    ('Kontoführung', 'BANKGEBUEHREN'), ('Kabelanschluss', 'ANTENNE'), ('Rechtsberatung', None),
])
def test_a_label_points_to_its_cost_type(label, code):
    assert CODE.get(statement.cost_type_for(label, COST_TYPES)) == code


def test_a_keyword_of_the_stock_counts_like_a_built_in_one():
    own = COST_TYPES + [{'ID': 99, 'Code': 'EIGENE', 'Keywords': 'rechtsberatung, anwalt'}]
    assert statement.cost_type_for('Rechtsberatung WEG', own) == 99


# ── which kind of paper it is ────────────────────────────────────────────────

@pytest.mark.parametrize('unit', list(world.UNIT_WEG))
def test_statement_and_budget_are_told_apart(unit):
    assert kind_of(text_of(world.statement(unit)[1])) == 'weg_statement'
    assert kind_of(text_of(world.budget(unit)[1])) == 'budget'


def test_the_yearly_bill_of_a_utility_is_no_statement_of_a_condominium():
    papers = {key: pdf for key, _, pdf in world.invoices()}
    assert kind_of(text_of(papers['wasser'])) == 'water'


def test_an_electricity_bill_from_a_street_called_wasserwerk_is_electricity():
    """The sender's address says "Am Wasserwerk"; the title says what the bill is about."""
    papers = {key: pdf for key, _, pdf in world.invoices()}
    assert 'Am Wasserwerk' in text_of(papers['strom'])
    assert kind_of(text_of(papers['strom'])) == 'energy'


def test_a_statement_that_mentions_the_budget_stays_a_statement():
    content = ('Hausgeldabrechnung 2025 – Einzelabrechnung\nDie Vorauszahlungen folgen dem Wirtschaftsplan 2025.\n'
               'Kostenart Ihr Anteil\nMüllabfuhr 480,00\n')
    assert kind_of(content) == 'weg_statement'
    assert kind_of('Wirtschaftsplan 2026\nGrundlage ist die Jahresabrechnung 2025 der Wohnungseigentümergemeinschaft.\n') == 'budget'
