# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""What a statement or a letter says about the rent to come (``uimmo.receipts.adjustment``)."""
import time

import pytest

from tests.random_papers import Paper
from uimmo.receipts import adjustment
from uimmo.receipts.adjustment import UNREAD, _amounts

JULY = '2024-07-01'
WHOLE_RENT = {'cold': 48000, 'operating': 9500, 'heating': 7000}


def read(text, period_to='2023-12-31', today='2024-06-12'):
    return adjustment.read(text, period_to, today)


@pytest.mark.parametrize('text, new', [
    ('Ihre neue monatliche Vorauszahlung beträgt ab dem 01.07.2024 165,00 €.', {'advance': 16500}),
    ('Die monatliche Nebenkostenvorauszahlung wird ab 01.07.2024 auf 165,00 € angepasst.', {'operating': 16500}),
    ('Aufgrund des Ergebnisses passen wir Ihre monatliche Vorauszahlung ab dem\n01.07.2024 von 140,00 € auf 165,00 € an.', {'advance': 16500}),
    ('Gemäß § 560 Abs. 4 BGB erhöht sich Ihre monatliche Nebenkostenvorauszahlung ab Juli 2024 um 25,00\nEuro auf 165,00 Euro.', {'operating': 16500}),
    ('Neue Vorauszahlung: 165,00 € (bisher 140,00 €), gültig ab 01.07.2024', {'advance': 16500}),
    ('Ihr neuer monatlicher Abschlag beträgt 165,00 € und ist erstmals zum 01.07.2024 zu zahlen.', {'advance': 16500}),
    ('Ab dem 01.07.2024 zahlen Sie bitte 165,00 € statt 140,00 € Nebenkosten im Monat.', {'operating': 16500}),
    ('Hiermit erhöht sich die Nettokaltmiete ab dem 01.07.2024 von 480,00 € um 20,00 € auf 500,00 €.', {'cold': 50000}),
    ('Vorauszahlung neu ab 01.07.24: 165,00 €', {'advance': 16500}),
    ('Neue Nebenkostenvorauszahlung ab Juli 2024 € 165,00', {'operating': 16500}),
    ('Neue Vorauszahlung ab 1. Juli 2024 EUR\n165,00', {'advance': 16500}),
    ('Die Vorauszahlungen für Betriebskosten erhöhen sich ab dem 01.07.2024 um 15,00 € auf 95,00 €, die für Heizkosten um 10,00 € auf 70,00 €.',
     {'operating': 9500, 'heating': 7000}),
    ('Ab 1. Juli 2024 beträgt die Vorauszahlung für Betriebskosten 95,00 € und für Heizkosten 70,00 €.', {'operating': 9500, 'heating': 7000}),
    ('Wir passen Ihre Vorauszahlungen an.\nBetriebskosten neu 95,00 €\nHeizkosten neu 70,00 €\nDie neuen Beträge gelten ab dem 01.07.2024.',
     {'operating': 9500, 'heating': 7000}),
    ('BK-VZ neu: 95,00 €\nHK-VZ neu: 70,00 €\nab 07/2024', {'operating': 9500, 'heating': 7000}),
    ('Die Vorauszahlungen betragen ab 01.07.2024\nfür Betriebskosten: 95,00 €\nfür Heizkosten: 70,00 €\nzusammen: 165,00 €',
     {'operating': 9500, 'heating': 7000}),
    ('Die monatliche Vorauszahlung beträgt ab 01.07.2024 165,00 €, davon entfallen auf Heizkosten 70,00 €.', {'operating': 9500, 'heating': 7000}),
    ('Neue Neben-\nkostenvorauszahlung ab 1.\nJuli 2024: 165,00 €', {'operating': 16500}),
    ('erhöhen wir Ihre Betriebs-\nund Heizkostenvorauszahlung ab 01.07.2024 um 25,00 € auf nunmehr 165,00 € monatlich', {'advance': 16500}),
    ('Neue Nebenkostenvorauszahlung (inkl. Heizkosten): 165,00 € ab 01.07.2024', {'advance': 16500}),
    ('Der monatliche Abschlag in Höhe von bisher 140,00 € wird zum 01.07.2024 auf 165,- € erhöht.', {'advance': 16500}),
    ('Vorauszahlung alt: 140 €\nVorauszahlung neu: 165 €\ngültig ab: 01.07.2024', {'advance': 16500}),
    ('Zum 01.07.2024 ändern sich Ihre Vorauszahlungen. Die monatliche Vorauszahlung beträgt 165,00 €.', {'advance': 16500}),
    ('Ihre neue monatliche Vorauszahlung: 165,00 €\nBitte ändern Sie Ihren Dauerauftrag zum 01.07.2024 entsprechend.', {'advance': 16500}),
    ('Ihre Vorauszahlung haben wir angepasst. Bisher: 140,00 €. Neu: 165,00 €. Start: 01.07.2024.', {'advance': 16500}),
    # the reader does not know the rent before: whether these are the whole or a part of it is decided there
    ('Bitte überweisen Sie ab dem 1. Juli 2024 monatlich 645,00 €.', {'pay': 64500}),
    ('Bitte passen Sie Ihren Dauerauftrag ab 07/2024 auf 645,00 € an.', {'pay': 64500}),
    ('Neue Miete ab Juli 2024: 645,00 €', {'rent': 64500}),
])
def test_a_new_amount_and_the_day_it_holds_from(text, new):
    got = read(text)
    assert (got.start, got.start_sure, got.new, got.total, got.notes) == (JULY, True, new, None, [])


@pytest.mark.parametrize('text, new', [
    ('Die Gesamtmiete beträgt somit ab 01.07.2024 monatlich 645,00 €.', {}),
    ('Miete inkl. Nebenkosten ab 01.07.2024: 645,00 €', {}),
    ('Miete und Nebenkosten ab 01.07.2024 zusammen 645,00 €', {}),
    ('Die Warmmiete steigt damit zum 01.07.2024 von 620,00 € auf 645,00 €.', {}),
    ('Neue Miete ab 01.07.2024:\nKaltmiete 480,00 €\nBetriebskosten 95,00 €\nHeizkosten 70,00 €\nGesamtmiete 645,00 €', WHOLE_RENT),
    ('Neue Miete ab 01.07.2024:\nMiete 480,00 €\nNebenkosten 165,00 €\nGesamt 645,00 €', {'cold': 48000, 'operating': 16500}),
    ('Neue Miete ab 01.07.2024\nNettokaltmiete\n480,00 €\nBetriebskosten\n95,00 €\nHeizkosten\n70,00 €\nGesamtmiete\n645,00 €', WHOLE_RENT),
    ('ab 01.07.2024\nMiete 480,00\nNK 165,00\ngesamt 645,00', {'cold': 48000, 'operating': 16500}),
    ('Ab 01.07.2024 beträgt Ihre monatliche Miete 645,00 €. Sie setzt sich wie folgt zusammen:\nKaltmiete 480,00 €\n'
     'Nebenkostenvorauszahlung 165,00 €', {'cold': 48000, 'operating': 16500}),
    ('Die neue Gesamtmiete beträgt ab 01.07.2024 645,00 € (480,00 € Kaltmiete + 165,00 € Nebenkosten).', {'cold': 48000, 'operating': 16500}),
    ('Neue monatliche Zahlung ab 01.07.2024\nGrundmiete 480,00\nVorauszahlung Betriebskosten 95,00\nVorauszahlung Heizkosten 70,00\n'
     'zu zahlen 645,00', WHOLE_RENT),
    ('Künftige Miete:\nMiete kalt 480 €\nNebenkosten 165 €\nMiete warm 645 €\nerstmals zum 01.07.2024', {'cold': 48000, 'operating': 16500}),
    ('Monatsmiete ab 01.07.2024\nKaltmiete 480,00 €\nBetriebs- und Heizkosten 165,00 €\nMonatsmiete 645,00 €', {'cold': 48000, 'advance': 16500}),
    ('Neue Miete ab 01.07.2024: 645,00 €\n- Kaltmiete: 480,00 €\n- NK: 165,00 €', {'cold': 48000, 'operating': 16500}),
    ('Miete 480,00 + NK 165,00 = 645,00 € (ab 01.07.2024)', {'cold': 48000, 'operating': 16500}),
    ('Miete neu ab 01.07.2024 645,00 €, davon Nebenkosten 165,00 €', {'operating': 16500}),
])
def test_the_whole_rent_with_or_without_its_parts(text, new):
    got = read(text)
    assert (got.start, got.new, got.total, got.notes) == (JULY, new, 64500, [])


@pytest.mark.parametrize('text', [
    'bisher ab 01.07.2024 Differenz\nGrundmiete 480,00 € 480,00 € 0,00 €\nBetriebskosten 80,00 € 95,00 € 15,00 €\n'
    'Heizkosten 60,00 € 70,00 € 10,00 €\nGesamt 620,00 € 645,00 € 25,00 €',
    'Kostenart | alt | neu ab 01.07.2024\nNettokaltmiete | 480,00 € | 480,00 €\nBetriebskostenvorauszahlung | 80,00 € | 95,00 €\n'
    'Heizkostenvorauszahlung | 60,00 € | 70,00 €\nBruttomiete | 620,00 € | 645,00 €',
    'Ihre Miete ab 01.07.2024\nbisher neu\nKaltmiete 480,00 480,00\nBetriebskosten 80,00 95,00\nHeizkosten 60,00 70,00\nGesamtmiete 620,00 645,00',
])
def test_a_table_with_the_rent_before_and_the_new_one(text):
    got = read(text)
    assert (got.start, got.new, got.total, got.notes) == (JULY, WHOLE_RENT, 64500, [])
    assert got.old['operating'] == 8000 and got.old['heating'] == 6000


def test_a_row_whose_numbers_do_not_go_together_is_left_out():
    got = read('bisher ab 01.07.2024 Differenz\nBetriebskosten 80,00 € 95,00 € 25,00 €\nHeizkosten 60,00 € 70,00 € 10,00 €')
    assert got.new == {'heating': 7000}


def test_what_it_was_and_by_how_much_it_changes_are_read_along():
    got = read('Die Nebenkostenvorauszahlung erhöhen wir ab 01.07.2024 von 140,00 € um 25,00 € auf 165,00 €.')
    assert (got.old, got.more, got.new, got.notes) == ({'operating': 14000}, {'operating': 2500}, {'operating': 16500}, [])
    got = read('Die Nebenkostenvorauszahlung erhöhen wir ab 01.07.2024 von 140,00 € um 35,00 € auf 165,00 €.')
    assert got.notes == ['Betriebskosten-Vorauszahlung: Der bisherige Betrag und die Änderung ergeben nicht den neuen. Bitte prüfen.']
    # only the change: the new amount follows from the rent before
    got = read('Die Vorauszahlungen werden mit Wirkung zum 01.07.2024 um monatlich 25,00 € erhöht.')
    assert (got.start, got.more, got.new) == (JULY, {'advance': 2500}, {})
    got = read('Die Vorauszahlungen senken wir ab 01.07.2024 um 15,00 € monatlich.')
    assert (got.start, got.more, got.new) == (JULY, {'advance': -1500}, {})


@pytest.mark.parametrize('text', [
    'Vorauszahlungen 12 x 140,00 € = 1.680,00 €\nNachzahlung 245,30 €\nBitte überweisen Sie den Betrag bis zum 31.07.2024 auf das unten genannte Konto.',
    'Geleistete Vorauszahlungen vom 01.01.2023 bis 31.12.2023: 1.680,00 €',
    'Vorauszahlungen Januar bis Juni 2023 je 130,00 €, ab 01.07.2023 je 140,00 €',
    'Ihr Guthaben beträgt 82,15 € und wird mit der Miete für Juli 2024 verrechnet.',
    'Die Kosten der Heizung haben sich um 120,00 € erhöht.',
    'Die Heizkosten erhöhten sich im Jahr 2023 um 120,00 € auf 545,10 €.',
    'Zahlbar bis zum 15.08.2024: 245,30 €',
    'Bitte zahlen Sie die Nachzahlung von 245,30 € zusammen mit der Miete ab 01.07.2024.',
    'Den Betrag von 245,30 € überweisen Sie bitte mit der nächsten Miete.',
    'Die Nachzahlung können Sie ab dem 01.07.2024 in Raten von monatlich 40,00 € leisten.',
    'Die Nebenkostenabrechnung für den Zeitraum ab 01.01.2023 ergibt 1.925,30 €.',
    'Betriebskosten 01.01.2023 - 31.12.2023\nGrundsteuer 210,40 €\nWasser 312,00 €\nGesamt 522,40 €',
    'Neue Wasserzähler wurden am 01.07.2024 für 85,00 € eingebaut.',
    'Aufgrund gestiegener Kosten erhöht sich Ihr Anteil um 45,20 € auf 312,40 €.',
    'Der Verbraucherpreisindex ist seit 01.07.2024 von 110,12 auf 117,83 Punkte gestiegen.',
    'Das neue Hausgeld beträgt ab 01.07.2024 monatlich 312,00 €.',
    'Die Miete beträgt ab 01.07.2024 6,50 €/m².',
])
def test_the_other_numbers_of_such_a_paper_are_no_new_rent(text):
    got = read(text)
    assert not got.says_how_much, got


def test_the_paper_may_say_that_nothing_changes():
    for text in ('Die Vorauszahlung bleibt unverändert bei 140,00 €.', 'Eine Anpassung der Vorauszahlungen erfolgt nicht.',
                 'Eine Anpassung ist nicht erforderlich, Ihre Vorauszahlung von 140,00 € behalten wir bei.'):
        got = read(text)
        assert got.stays and not got.says_how_much and got.start is None, text
    # one part stays, the other does not
    got = read('Die Vorauszahlung für Heizkosten bleibt unverändert, die für Betriebskosten steigt ab 01.07.2024 auf 95,00 €.')
    assert (got.stays, got.start, got.new) == (False, JULY, {'operating': 9500})


def test_what_lies_in_the_settled_time_is_history():
    """The advance changed within the year the paper settles as well; only the one after it is new."""
    text = 'Vorauszahlung ab 01.07.2023: 140,00 €\nVorauszahlung ab 01.07.2024: 165,00 €'
    assert (read(text).start, read(text).new) == (JULY, {'advance': 16500})
    # a statement for a year that ends within 2024
    assert read(text, period_to='2024-08-31').new == {}
    # without a period the day of the paper decides
    got = read(text, period_to=None, today='2024-06-12')
    assert (got.start, got.new) == (JULY, {'advance': 16500})


def test_two_days_for_two_amounts_are_told():
    got = read('Vorauszahlung ab 01.01.2024: 150,00 €\nVorauszahlung ab 01.07.2024: 165,00 €')
    assert got.start == '2024-01-01' and got.new == {'advance': 15000}
    assert got.notes == ['Das Dokument nennt mehrere Zeitpunkte für eine neue Miete. Gelesen ist der erste, bitte prüfen.']


def test_two_amounts_for_the_same_are_left_open():
    got = read('Die neue Vorauszahlung beträgt ab 01.07.2024 165,00 €.\nIhre neue Vorauszahlung ab 01.07.2024: 175,00 €')
    assert got.new == {} and got.notes == ['Vorauszahlung: Das Dokument nennt mehrere Beträge. Bitte selbst eintragen.']


def test_a_day_without_its_year_is_told_from_the_day_of_the_paper():
    for text, day in (('Bitte überweise ab Juli 645 Euro.', JULY), ('Bitte ab 1.7. 645 € überweisen', JULY),
                      ('Ab dem nächsten Monat zahlen Sie bitte 165,00 € Nebenkosten.', JULY),
                      ('Ab März zahlen Sie bitte 165,00 € Nebenkosten.', '2025-03-01'),
                      ('Ab dem übernächsten Monat zahlen Sie bitte 165,00 € Nebenkosten.', '2024-08-01')):
        got = read(text)
        assert (got.start, got.start_sure) == (day, False), text
        assert got.notes == ['Der Tag steht nicht mit seinem Jahr im Dokument. Er ist aus dessen Datum abgeleitet.']
        assert read(text, today=None).start is None, text
    # a year alone means its first day
    assert read('Ab 2025 beträgt die monatliche Vorauszahlung 165,00 €.').start == '2025-01-01'


def test_an_amount_without_a_day_is_read_and_the_day_left_open():
    got = read('Die Vorauszahlung beträgt künftig 165,00 € (statt 140,00 €).')
    assert (got.start, got.new, got.old) == (None, {'advance': 16500}, {'advance': 14000})


def test_an_amount_for_a_year_is_none_for_a_month():
    for text in ('Die neue jährliche Vorauszahlung beträgt 1.980,00 €, das sind ab 01.07.2024 monatlich 165,00 €.',
                 'Berechnung der neuen Vorauszahlung:\n1.980,00 € : 12 Monate = 165,00 €\nNeue Vorauszahlung ab 01.07.2024 165,00 €'):
        assert read(text).new == {'advance': 16500}, text
    # a rent that happens to be twelve times the heating advance is one all the same
    got = read('Neue Vorauszahlungen ab 01.07.2024:\nBetriebskosten 95,00 €\nHeizkosten 70,00 €\n'
               'Bitte ändern Sie Ihren Dauerauftrag ab 01.07.2024 auf 840,00 €.')
    assert (got.new, got.total) == ({'operating': 9500, 'heating': 7000}, 84000)


def test_the_cost_table_below_a_new_advance_does_not_belong_to_it():
    got = read('Neue Vorauszahlung ab 01.07.2024: 165,00 €\nKostenart Ihr Anteil\nBetriebskosten 1.380,20\nHeizkosten 545,10\nSumme 1.925,30')
    assert (got.new, got.total, got.notes) == ({'advance': 16500}, None, [])


def test_columns_read_one_after_the_other_are_not_guessed_at():
    got = read('Neue Miete ab 01.07.2024\nNettokaltmiete\nBetriebskosten\nHeizkosten\nGesamtmiete\n480,00 €\n95,00 €\n70,00 €\n645,00 €')
    assert not got.says_how_much and got.notes == ['Miete: Das Dokument nennt mehrere Beträge. Bitte selbst eintragen.']


def test_the_words_of_the_paper_are_kept_for_what_was_read():
    got = read('Sehr geehrte Frau Kern,\nIhre neue monatliche Vorauszahlung beträgt ab dem\n01.07.2024 165,00 €.\nMit freundlichen Grüßen')
    assert got.quotes == {name: 'Ihre neue monatliche Vorauszahlung beträgt ab dem 01.07.2024 165,00 €.' for name in ('start', 'advance')}
    # only the words around the amount where a sentence has no end
    long = read('und ' * 60 + 'ab\n01.07.2024 neue Vorauszahlung 165,00 € ' + 'und ' * 60)
    assert '165,00 €' in long.quotes['advance'] and len(long.quotes['advance']) < 260


def test_made_up_papers_are_read_right():
    """See ``tests.random_papers`` for more of them."""
    verdicts = {seed: Paper(seed).judge() for seed in range(9000, 9300)}
    assert {seed: verdict for seed, verdict in verdicts.items() if verdict != 'right'} == {}


def test_no_text_keeps_the_reader_busy():
    begin = time.perf_counter()
    for text in ('neben' * 40000, 'Vorauszahlung ab 1.\n' * 10000, 'jährlich ' * 22000, ('Miete inkl. ' + 'x' * 280 + '\n') * 700, '(' * 200000,
                 'auf € € € ' * 20000, 'Betriebskosten 1,00 2,00\n' * 8000, 'neue Miete ab 01.07.2024\n' * 4000, '',
                 '1' * 200000, '1O' * 100000, 'Neue Miete ab 01.07.2024:\n' + ('auf 1,00 € ' * 26 + '\n') * 700, ('1 € ' * 72 + '\n') * 690):
        adjustment.read(text, '2023-12-31', '2024-06-01')
    assert time.perf_counter() - begin < 20


# ── from a scanner ───────────────────────────────────────────────────────────

@pytest.mark.parametrize('text, new, total', [
    ('Ihre neue Vorauszahlung beträgt ab dem O1.07.2024 165, 00 €.', {'advance': 16500}, None),
    ('Ihre neue Vorauszahlung beträgt ab dem 01. 07 .2024 165.00 C.', {'advance': 16500}, None),
    ('Ihre neue Vorauszahlung beträgt ab dem 0l.07.2024 € 165.00.', {'advance': 16500}, None),
    ('Ihre neue Vorauszahlung betragt ab 07/2O24 165,00 €.', {'advance': 16500}, None),
    ('Bitte uberweisen Sie ab dem 01.07.2024 kunftig 645,00 €.', {'pay': 64500}, None),
    ('Die Vorauszahlungen für Betrieos- und Heizkosten betragen ab 01.07.2024 monatlich 165,00 €.', {'advance': 16500}, None),
    ('Die Vorauszahlungen für Betriebs- rnd Heizkosten betragen ab 01.07.2024 monatlich 165,00 €.', {'advance': 16500}, None),
    ('Die Vorauszahlungen für Warmwasser- und Heizkosten betragen ab 01.07.2024 monatlich 70,00 €.', {'heating': 7000}, None),
    ('| Ihr monatlicher Abschlag ändert sich zum 1.7.2024 von 140,00\nEuro auf 165,00 Euro.', {'advance': 16500}, None),
    ('Neue Vorauszahlungen ab 01.07.2024:\nBetriebskosten 95,O0 €\nHeizkosten 7O,- €', {'operating': 9500, 'heating': 7000}, None),
    ('Die Vorauszahlungen betragen ab\n01.07.2024 für Betriebskosten EUR 95,00\nund für Heizkosten EUR 70,00.', {'operating': 9500, 'heating': 7000}, None),
    ('Ihre neue Gesamtmiete beträgt ab 01.07.2024 1. 045,00 €.', {}, 104500),
    ('Neue Miete ab 01.07.2024:\nKaltmiete\n480,00 €\nBetriebskosten 95,00 €\nHeizkosten\n70,00 €\nGesamtmiete 645,00 €',
     {'cold': 48000, 'operating': 9500, 'heating': 7000}, 64500)])
def test_the_usual_slips_of_a_scan(text, new, total):
    got = read(text)
    assert (got.start, got.new, got.total, got.notes) == (JULY, new, total, [])


@pytest.mark.parametrize('text, new', [
    ('Neue Vorauszahlungen ab 01.07.2024:\nBetriebskosten 9S,00 €\nHeizkosten 70,00 €', {'heating': 7000}),         # not 0,00 € and not 9 €
    ('Neue Vorauszahlungen ab 01.07.2024:\nBetriebskosten\nHeizkosten 70,00 €', {'heating': 7000}),
    ('Neue Vorauszahlungen ab 01.07.2024:\nBetrlebskoslen 95,00 €\nHeizkosten 70,00 €', {'heating': 7000}),
    ('Neue Vorauszahlungen ab 01.07.2024:\nBetrlebskoslen 95\nHeizkosten 70 €', {'heating': 7000}),
    ('Wir passen die Vorauszahlung für Betriebskosten ab 01.07.2024 auf 95,00 € und für Heizkoslen auf 7?,00 € an.', {'operating': 9500}),
    ('Vorauszahlungen bisher neu ab 01.07.2024\nBetriebskosten 80,00 € 9S,00 €\nHeizkosten 60,00 € 70,00 €', {'heating': 7000, 'operating': 8000})])
def test_an_amount_that_cannot_be_read_is_said(text, new):
    got = read(text)
    assert got.new == new and UNREAD in got.notes


@pytest.mark.parametrize('text', [
    'Bitte überweisen Sie gemäß § 560 Abs. 4 BGB ab dem 01.07.2024 für die Wohnung 12 monatlich 645,00 €.',
    'Ihre neue Vorauszahlung beträgt ab 01.07.2024 165,00 € (1.980,00 € : 12 Monate).',
    'Neue Miete ab 01.07.2024 für 65 m²: 645,00 €, zahlbar bis zum 3. Werktag.',
    'Ihre neue Miete für die Wohnung Ufergasse 12 C, Haus 14 E beträgt ab 01.07.2024 645,00 €.'])
def test_other_numbers_beside_the_rent_are_no_amounts(text):
    got = read(text)
    assert got.notes == [] and 64500 in (got.total, *got.new.values()) or got.new == {'advance': 16500}


def test_no_part_of_a_longer_number_is_an_amount():
    assert _amounts('€ 910.00') == _amounts('1s5,00 €') == _amounts('050,00 €') == []
    assert _amounts('eur165,00 und 70,00€') == [(3, 9, 16500), (14, 19, 7000)]
