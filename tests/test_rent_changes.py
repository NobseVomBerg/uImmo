# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""An old lease whose rent has changed since: by the papers put to it, by what is paid, by both.

Ida Kern rents flat 4 since May 2019 for 480 and an advance of 120. The statement of 2023 raises the advance to 145 from
July 2024, that of 2024 to 165 a year later. Entered is only what the contract says.
"""
import json
import re

import pytest

from tests import random_rents
from tests.moving_house import build, pay
from uimmo import contacts, files, leases, properties, receipts, rent_changes, suggest
from uimmo.errors import NotFound, ValidationError
from uimmo.receipts import text
from uimmo.util import add_months, make_iban

IDA = make_iban('DE', '555555550000000031')
HEAD = 'Hausverwaltung Lindental GmbH\nIda Kern, Ufergasse 9, Wohnung 4\n'
FIRST = ('Nebenkostenabrechnung 2023\n' + HEAD + '14.05.2024\nAbrechnungszeitraum: 01.01.2023 bis 31.12.2023\nGrundsteuer 212,40 €\n'
         'Wasser 318,75 €\nMüllabfuhr 148,20 €\nSumme Ihrer Kosten 1.755,00 €\nIhre Vorauszahlungen 1.440,00 €\nNachzahlung 315,00 €\n'
         'Ihre monatliche Vorauszahlung erhöht sich ab dem 01.07.2024 auf 145,00 €.\n')
SECOND = ('Betriebskostenabrechnung für das Jahr 2024\n' + HEAD + '12.05.2025\nAbrechnungszeitraum 01.01.2024 - 31.12.2024\n'
          'Gesamtkosten 1.860,00 €\ngeleistete Vorauszahlungen 1.590,00 €\nNachzahlung 270,00 €\nNeue Miete ab 01.07.2025\n'
          'Grundmiete 480,00 €\nBetriebskostenvorauszahlung 165,00 €\nGesamtmiete 645,00 €\n')
LETTER = ('Mieterhöhung\n' + HEAD + '02.09.2024\nSehr geehrte Frau Kern,\nwir erhöhen die Nettokaltmiete ab dem 01.12.2024 von 480,00 € '
          'auf 500,00 €.\nMit freundlichen Grüßen\n')
STEPS = [('2024-07-01', 62500), ('2025-07-01', 64500)]


class Flat:
    """The lease with what the tests do to it. ``rent``: cold rent, advance for the costs, advance for the heating."""

    def __init__(self, db, rent=(48000, 12000, 0), start='2019-05-01', **lease):
        self.db, self.ids = db, build(db)
        unit = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': self.ids['house'], 'Abbreviation': 'Ufer9-WE4',
                                          'LivingArea': 40.0, 'Share': 100, 'IsActive': 1})
        self.ida = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': 'Ida', 'LastName': 'Kern'}, [IDA])
        self.id = leases.save(db, None, {'PropertyID': unit, 'StartDate': start, 'EndDate': None, 'DepositCents': 0, **lease}, [self.ida])
        self.enter(start, *rent)

    def enter(self, day, cold, operating, heating=0, document=None):
        return leases.save_term(self.db, self.id, None, {'ValidFrom': day, 'ColdRentCents': cold, 'OperatingAdvanceCents': operating,
                                                         'HeatingAdvanceCents': heating, 'Persons': 2, 'DocumentID': document})

    def paper(self, text, name='abrechnung.txt', types=None, links=()):
        document, _ = files.store(self.db, 'Documents', name, text.encode(), [('Lease', self.id), *links], {})
        receipts.read_document(self.db, document, trusted=True)
        if types is not None:
            self.db.update('Documents', document, {'DocumentTypes': types})
        return document

    def pays(self, first='2024-03-01', last='2025-10-01', steps=STEPS, before=60000):
        """On the third of each month, always the sum in force."""
        month = first
        while month <= last:
            cents = next((cents for day, cents in reversed(steps) if day <= month), before)
            pay((self.db, self.ids), month[:8] + '03', cents, 'Ida Kern', IDA, 'Miete Wohnung 4')
            month = add_months(month, 1)

    def found(self) -> list:
        return rent_changes.proposals(self.db, self.id, suggest.plan(self.db, self.id)[1])

    def said(self) -> list:
        """What is proposed, as ``(day, cold, operating, heating, sure)``."""
        return [(each.day, *(each.values[column] for column in rent_changes.WHOLE[:3]), each.sure) for each in self.found()]

    def take(self, *which):
        found = self.found()
        return rent_changes.take(self.db, self.id, [found[each].mark for each in which] if which else [each.mark for each in found if each.sure])

    def rents(self) -> list:
        return [(row['ValidFrom'], *(row[column] for column in rent_changes.WHOLE[:3])) for row in leases.terms(self.db, self.id)]


@pytest.fixture
def flat(db) -> Flat:
    return Flat(db)


START = ('2019-05-01', 48000, 12000, 0)


# ── from the papers ──────────────────────────────────────────────────────────

def test_statements_say_the_new_advance(flat):
    documents = [flat.paper(FIRST), flat.paper(SECOND, 'abrechnung-2024.txt')]
    assert flat.said() == [('2024-07-01', 48000, 14500, 0, True), ('2025-07-01', 48000, 16500, 0, True)]
    first, second = flat.found()
    assert first.document['ID'] == documents[0] and first.total == 62500 and not first.doubts
    assert first.quotes['ValidFrom'] == first.quotes['OperatingAdvanceCents'] == 'Ihre monatliche Vorauszahlung erhöht sich ab dem 01.07.2024 auf 145,00 €.'
    assert second.quotes['ColdRentCents'] == 'Grundmiete 480,00 €' and second.quotes['Total'] == 'Gesamtmiete 645,00 €'
    # the second one builds on the first, though that is not entered yet
    assert second.before == first.values
    assert [each.total for each in flat.take()] == [62500, 64500]
    assert flat.rents() == [START, ('2024-07-01', 48000, 14500, 0), ('2025-07-01', 48000, 16500, 0)]
    assert [row['DocumentID'] for row in leases.terms(flat.db, flat.id)] == [None, *documents]
    assert flat.found() == []


def test_payments_and_papers_agree(flat):
    flat.pays()
    flat.paper(FIRST), flat.paper(SECOND, 'abrechnung-2024.txt')
    safe = [best.safe for _, best in suggest.plan(flat.db, flat.id)[0]]
    assert flat.said() == [('2024-07-01', 48000, 14500, 0, True), ('2025-07-01', 48000, 16500, 0, True)]
    assert [each.reasons for each in flat.found()] == [['Von 07/2024 bis 06/2025 wurden jeden Monat 625,00 € gezahlt.'],
                                                       ['Seit 07/2025 werden jeden Monat 645,00 € gezahlt.']]
    flat.take()
    after = suggest.plan(flat.db, flat.id)[0]
    assert safe.count(True) < 6 and len(after) == 20 and all(best.safe for _, best in after)


def test_one_statement_is_missing(flat):
    flat.pays()
    flat.paper(SECOND)
    assert flat.said() == [('2024-07-01', 48000, 14500, 0, False), ('2025-07-01', 48000, 16500, 0, True)]
    from_payments = flat.found()[0]
    assert from_payments.document is None and from_payments.reasons == [
        'Von 07/2024 bis 06/2025 wurden jeden Monat 625,00 € gezahlt, 25,00 € mehr als eingetragen.']
    assert 'Ein Dokument dazu fehlt.' in from_payments.doubts[0]


def test_something_else_is_paid(flat):
    flat.pays(steps=[('2024-07-01', 62800)])
    flat.paper(FIRST)
    (only,) = flat.found()                      # and not another one from the payments beside it
    assert only.total == 62500 and not only.sure and only.doubts == ['Gezahlt werden seitdem aber 628,00 € im Monat.']


def test_the_old_sum_is_still_paid(flat):
    flat.pays(steps=[])
    flat.paper(FIRST)
    (only,) = flat.found()
    assert only.total == 62500 and only.doubts == ['Gezahlt werden seitdem weiterhin 600,00 € im Monat.']


def test_a_standing_order_changed_late(flat):
    flat.pays(steps=[('2024-09-01', 62500)])
    flat.paper(FIRST)
    assert flat.said() == [('2024-07-01', 48000, 14500, 0, True)]
    assert flat.found()[0].reasons == ['Seit 09/2024 werden jeden Monat 625,00 € gezahlt.']


def test_the_new_rent_is_paid_early(flat):
    flat.pays(steps=[('2024-04-01', 62500)])
    flat.paper(FIRST)
    (only,) = flat.found()
    assert (only.day, only.total, only.sure) == ('2024-07-01', 62500, False)
    assert only.doubts == ['Gezahlt wird der Betrag schon seit 04/2024.']


def test_the_bank_movements_begin_later(flat):
    flat.pays('2025-01-01', steps=[('2025-01-01', 62500), ('2025-07-01', 64500)])
    flat.paper(FIRST), flat.paper(SECOND, 'abrechnung-2024.txt')
    assert flat.said() == [('2024-07-01', 48000, 14500, 0, True), ('2025-07-01', 48000, 16500, 0, True)]


def test_payments_years_later_say_nothing_about_a_paper(flat):
    """There was another change in between, and by chance its sum is what a wrong reading comes to."""
    leases.save_term(flat.db, flat.id, leases.terms(flat.db, flat.id)[0]['ID'], {
        'ValidFrom': '2019-05-01', 'ColdRentCents': 48000, 'OperatingAdvanceCents': 8000, 'HeatingAdvanceCents': 6000, 'Persons': 2})
    flat.paper(FIRST.replace('145,00', '155,00'))
    flat.pays('2027-02-01', '2027-12-01', steps=[('2027-02-01', 48000 + 15500 + 6000)])
    paper = next(each for each in flat.found() if each.document)
    assert paper.total == 48000 + 15500 and not paper.sure


def test_a_letter_about_the_cold_rent(flat):
    flat.paper(FIRST), flat.paper(LETTER, 'brief.txt')
    assert flat.said() == [('2024-07-01', 48000, 14500, 0, True), ('2024-12-01', 50000, 14500, 0, True)]


def test_a_paper_of_somebody_else(flat):
    flat.paper(FIRST.replace('Ida Kern', 'Bruno Falk'))
    (only,) = flat.found()
    assert not only.sure and only.doubts == ['Im Dokument steht kein Name dieser Mieter.']


def test_a_paper_of_several_leases(flat):
    flat.paper(FIRST, links=[('Lease', flat.ids['couple'])])
    assert flat.found()[0].doubts == ['Das Dokument gehört zu mehreren Mietverträgen.']


def test_a_scan_is_sure_only_where_the_payments_say_the_same(flat):
    """In a picture a 5 may be read as a 6, and nothing in the text shows it."""
    document = flat.paper(FIRST)
    flat.db.update('Documents', document, {'Reading': json.dumps({'fields': {}, 'notes': [text.NOTE_OCR]})})
    (only,) = flat.found()
    assert (only.total, only.sure) == (62500, False) and only.doubts == ['Das Dokument ist ein Scan. Bitte Datum und Betrag vergleichen.']
    flat.pays()
    assert flat.said()[0] == ('2024-07-01', 48000, 14500, 0, True)


def test_two_papers_for_the_same_day(flat):
    flat.paper(FIRST), flat.paper(FIRST.replace('145,00', '150,00').replace('2023\n', '2023 (korrigiert)\n'), 'korrektur.txt')
    assert flat.said() == [('2024-07-01', 48000, 14500, 0, False), ('2024-07-01', 48000, 15000, 0, False)]
    assert all(each.doubts == ['Zwei Dokumente nennen für diesen Tag verschiedene Beträge.'] for each in flat.found())
    with pytest.raises(ValidationError, match='nur eine Miethöhe'):
        flat.take(0, 1)
    assert flat.rents() == [START]


def test_the_same_said_twice(flat):
    flat.paper(FIRST)
    flat.paper('Anpassung Ihrer Vorauszahlung\n' + HEAD + '15.05.2024\nIhre neue Vorauszahlung beträgt ab 01.07.2024 145,00 €.\n', 'brief.txt')
    assert flat.said() == [('2024-07-01', 48000, 14500, 0, True)]
    flat.take()
    assert flat.found() == []


def test_a_paper_without_a_day(flat):
    text = re.sub(r'ab dem 01\.07\.2024 ', '', FIRST)
    flat.paper(text)
    (only,) = flat.found()
    assert (only.day, only.total, only.complete, only.sure) == (None, 62500, False, False)
    with pytest.raises(ValidationError, match='fehlt der Tag'):
        flat.take(0)
    flat.pays()                                 # they tell it
    only = flat.found()[0]
    assert (only.day, only.total, only.complete, only.sure) == ('2024-07-01', 62500, True, False)
    assert 'Seit diesem Monat kommt der Betrag.' in only.doubts[0]


def test_two_advances_and_a_paper_that_names_their_sum(db):
    flat = Flat(db, (48000, 12000, 6000))
    flat.paper(FIRST.replace('145,00', '205,00'))
    (only,) = flat.found()
    assert (only.total, only.sure) == (68500, False) and 'welcher Teil' in only.doubts[0]


def test_two_advances_by_name(db):
    flat = Flat(db, (48000, 12000, 6000))
    flat.paper(FIRST.replace('Ihre monatliche Vorauszahlung erhöht sich ab dem 01.07.2024 auf 145,00 €.',
                             'Neue Vorauszahlungen ab 01.07.2024:\nBetriebskosten 145,00 €\nHeizkosten 70,00 €'))
    assert flat.said() == [('2024-07-01', 48000, 14500, 7000, True)]


def test_a_rent_in_one_sum(db):
    """The advance is in the cold rent then. What was paid of it follows from the paper, or from the payments."""
    flat = Flat(db, (60000, 0, 0))
    flat.paper(FIRST)
    (only,) = flat.found()
    assert not only.sure and 'steht bisher keine Vorauszahlung' in only.doubts[0]
    flat.pays()
    only = flat.found()[0]
    assert (only.total, only.values['ColdRentCents'], only.values['OperatingAdvanceCents'], only.sure) == (62500, 48000, 14500, False)


def test_a_rent_in_one_sum_and_the_old_advance_in_the_paper(db):
    flat = Flat(db, (60000, 0, 0))
    flat.pays()
    flat.paper(FIRST.replace('ab dem 01.07.2024 auf', 'ab dem 01.07.2024 von 120,00 € auf'))
    assert flat.said()[0] == ('2024-07-01', 48000, 14500, 0, True)


def test_only_the_whole_rent_is_named(flat):
    text = FIRST.replace('Ihre monatliche Vorauszahlung erhöht sich ab dem 01.07.2024 auf 145,00 €.',
                         'Bitte überweisen Sie ab dem 01.07.2024 monatlich 625,00 €.')
    flat.paper(text)
    (only,) = flat.found()
    assert only.total == 62500 and not only.sure and 'nennt nur eine Summe' in only.doubts[0]
    flat.pays()                                 # 600 until then: so it is the advance that has changed
    assert flat.said()[0] == ('2024-07-01', 48000, 14500, 0, True)


def test_a_sum_that_fits_nowhere(flat):
    """It is said, and the form has the rent before."""
    flat.paper(FIRST + 'Bitte überweisen Sie ab dem 01.07.2024 monatlich 70,00 €.\n')
    (only,) = flat.found()
    assert not only.sure and any('passt nicht' in doubt or 'viel weniger' in doubt or 'errechnet' in doubt for doubt in only.doubts)


@pytest.mark.parametrize('types, count', [('operating_statement', 1), ('heating', 1), ('letter', 1), ('other', 1), ('', 1), ('invoice', 0), ('energy', 0),
                                          ('lease', 0), ('handover', 0), ('budget', 0)])
def test_which_papers_are_read(flat, types, count):
    flat.paper(FIRST, types=types)
    assert len(flat.found()) == count


def test_an_agreement_that_changes_the_contract_is_read(flat):
    flat.paper('Nachtrag zum Mietvertrag\n' + LETTER, types='lease')
    assert flat.said() == [('2024-12-01', 50000, 12000, 0, True)]


def test_the_statements_of_the_app_are_left_out(flat):
    document = flat.paper(FIRST)
    assert len(flat.found()) == 1
    flat.db.execute("INSERT INTO DocumentLinks (DocumentID, EntityType, EntityID) VALUES (?, 'Settlement', 1)", (document,))
    assert flat.found() == []


def test_a_paper_from_before_the_lease(db):
    flat = Flat(db, start='2024-08-01')
    flat.paper(FIRST)
    assert flat.found() == []


def test_the_lease_was_entered_with_a_later_rent(db):
    flat = Flat(db)
    leases.save_term(db, flat.id, leases.terms(db, flat.id)[0]['ID'], {
        'ValidFrom': '2025-07-01', 'ColdRentCents': 48000, 'OperatingAdvanceCents': 16500, 'Persons': 2})
    flat.paper(FIRST)
    (only,) = flat.found()
    assert (only.day, only.total, only.sure) == ('2024-07-01', 62500, False) and 'gilt erst ab 01.07.2025' in only.doubts[0]


# ── from the payments ────────────────────────────────────────────────────────

def test_payments_alone_are_never_sure(flat):
    flat.pays()
    assert flat.said() == [('2024-07-01', 48000, 14500, 0, False), ('2025-07-01', 48000, 16500, 0, False)]
    flat.take(0, 1)                             # the user ticked them
    assert flat.found() == [] and all(best.safe for _, best in suggest.plan(flat.db, flat.id)[0])


def test_more_from_the_first_bank_movement_on(flat):
    flat.pays('2025-01-01', steps=[('2025-01-01', 64500)])
    (only,) = flat.found()
    assert (only.day, only.total) == ('2025-01-01', 64500) and 'kann schon länger gelten' in only.doubts[-1]


def test_more_from_the_first_day_of_the_lease_on(db):
    """Then the rent of the contract is entered wrongly."""
    flat = Flat(db, start='2024-02-01')
    flat.pays('2024-02-01', steps=[('2024-02-01', 64500)])
    (only,) = flat.found()
    row = leases.terms(db, flat.id)[0]
    assert (only.day, only.term_id, only.total) == ('2024-02-01', row['ID'], 64500) and 'Stimmt der Betrag dort?' in only.doubts[0]
    flat.take(0)
    assert flat.rents() == [('2024-02-01', 48000, 16500, 0)]


@pytest.mark.parametrize('cents, asked', [(70000, 0), (62500, 1)], ids=['an instalment', 'too little for one'])
def test_a_new_tenant_who_still_owes_the_deposit(db, cents, asked):
    flat = Flat(db, start='2024-02-01', DepositCents=90000)
    flat.pays('2024-02-01', steps=[('2024-05-01', cents)])
    found = flat.found()
    assert len(found) == asked and all('Raten' in each.doubts[-1] for each in found)


def test_an_old_tenant_whose_deposit_nobody_has_entered(db):
    """It was paid long before the first bank movement. So this is no instalment."""
    flat = Flat(db, DepositCents=90000)
    flat.pays(steps=[('2024-07-01', 70000)])
    assert [(each.day, each.total) for each in flat.found()] == [('2024-07-01', 70000)]


def test_a_month_that_is_still_open(flat):
    flat.pays('2024-01-01', '2024-04-01', steps=[])
    flat.pays('2024-06-01', '2025-01-01', steps=[('2024-06-01', 64800)])
    assert all('Die Miete 05/2024 ist offen: Es können auch Raten dafür sein.' in each.doubts for each in flat.found())


def test_far_more_than_a_rent_becomes(flat):
    flat.pays(steps=[('2024-07-01', 120000)])
    assert flat.found() == []


def test_more_for_some_months_and_then_as_before(flat):
    flat.pays(steps=[('2024-07-01', 64500), ('2025-01-01', 60000)])
    assert flat.found() == []


@pytest.mark.parametrize('steps', [[], [('2024-07-01', 60100)], [('2025-09-01', 62500)]], ids=['as agreed', 'rounded up', 'only twice'])
def test_nothing_to_ask(flat, steps):
    flat.pays(steps=steps)
    assert flat.found() == []


def test_a_month_that_is_missing_does_not_end_it(flat):
    flat.pays('2024-05-01', '2024-09-01')
    flat.pays('2024-11-01', '2025-04-01')
    assert flat.said() == [('2024-07-01', 48000, 14500, 0, False)]


def test_an_entered_rent_and_more_is_paid(flat):
    flat.enter('2024-07-01', 48000, 13500)
    flat.pays(steps=STEPS[:1])
    (only,) = flat.found()
    assert (only.day, only.total) == ('2024-07-01', 62500) and only.term_id and 'Eingetragen sind für diesen Tag 615,00 €' in only.doubts[0]


# ── what is entered already ──────────────────────────────────────────────────

@pytest.mark.parametrize('day', ['2024-07-01', '2024-06-15'])
def test_what_is_entered_by_hand_is_not_asked_again(flat, day):
    flat.enter(day, 48000, 14500)
    flat.enter('2025-07-01', 48000, 16500)
    flat.paper(FIRST), flat.paper(SECOND, 'abrechnung-2024.txt')
    flat.pays()
    assert flat.found() == []


def test_another_sum_is_entered_for_that_day(flat):
    flat.enter('2024-07-01', 48000, 14000)
    flat.paper(FIRST)
    (only,) = flat.found()
    assert only.term_id and not only.sure and only.doubts == ['Eingetragen sind für diesen Tag bisher 620,00 €.']
    flat.take(0)
    assert flat.rents() == [START, ('2024-07-01', 48000, 14500, 0)]


def test_papers_come_in_any_order(flat):
    """The later one was entered first, with what it does not name from the rent before. That has changed by now."""
    flat.paper(LETTER, 'brief.txt')
    flat.take()
    assert flat.rents() == [START, ('2024-12-01', 50000, 12000, 0)]
    flat.paper(FIRST)
    assert flat.said() == [('2024-07-01', 48000, 14500, 0, True), ('2024-12-01', 50000, 14500, 0, False)]
    later = flat.found()[1]
    assert later.reasons == ['Betriebskosten-Vorauszahlung: Ab 01.07.2024 sind es 145,00 €, hier steht noch der Betrag davor (120,00 €).']
    document = leases.terms(flat.db, flat.id)[1]['DocumentID']
    flat.take(0, 1)
    assert flat.rents() == [START, ('2024-07-01', 48000, 14500, 0), ('2024-12-01', 50000, 14500, 0)]
    assert leases.terms(flat.db, flat.id)[2]['DocumentID'] == document and flat.found() == []


def test_what_a_later_paper_names_itself_stays(flat):
    """The statement of 2024 names the cold rent as well. The letter that comes in afterwards does not change that."""
    flat.paper(SECOND)
    flat.take()
    assert flat.rents() == [START, ('2025-07-01', 48000, 16500, 0)]
    flat.paper(LETTER, 'brief.txt')
    assert flat.said() == [('2024-12-01', 50000, 12000, 0, True)]


def test_an_adjustment_in_between_is_missing(flat):
    """By the paper the advance was 135 before. What is paid since shows that the new rent is right; the hint stays."""
    flat.pays(steps=[('2024-07-01', 62500)])
    flat.paper(FIRST.replace('ab dem 01.07.2024 auf', 'ab dem 01.07.2024 von 135,00 € auf'))
    (only,) = flat.found()
    assert only.sure and only.reasons[1:] == ['Vorauszahlung laut Dokument bisher 135,00 €, hier 120,00 €. Fehlt davor eine Anpassung?']


def test_a_rent_that_goes_back_on_purpose(flat):
    flat.enter('2022-01-01', 48000, 15000)
    flat.enter('2023-01-01', 48000, 12000)
    assert flat.found() == []


# ── the answers ──────────────────────────────────────────────────────────────

def test_no_is_remembered(flat):
    flat.pays()
    flat.paper(FIRST)
    first, second = flat.found()
    assert first.document and not second.document
    rent_changes.refuse(flat.db, flat.id, first.mark)           # the payments that say the same are answered with it
    assert [each.day for each in flat.found()] == ['2025-07-01'] and rent_changes.has_refused(flat.db, flat.id)
    rent_changes.refuse(flat.db, flat.id, flat.found()[0].mark)
    assert flat.found() == [] and flat.rents() == [START]
    everything = rent_changes.proposals(flat.db, flat.id, suggest.plan(flat.db, flat.id)[1], with_refused=True)
    assert [each.day for each in everything] == ['2024-07-01', '2025-07-01']
    rent_changes.ask_again(flat.db, flat.id)
    assert len(flat.found()) == 2 and not rent_changes.has_refused(flat.db, flat.id)


def test_no_goes_with_the_lease(flat):
    flat.pays()
    rent_changes.refuse(flat.db, flat.id, flat.found()[0].mark)
    leases.delete(flat.db, flat.id)
    assert not flat.db.q("SELECT 1 FROM Settings WHERE Key LIKE 'rent_change%'")


def test_what_has_changed_in_the_meantime_is_not_entered(flat):
    flat.paper(FIRST), flat.paper(SECOND, 'abrechnung-2024.txt')
    marks = [each.mark for each in flat.found()]
    leases.save_term(flat.db, flat.id, leases.terms(flat.db, flat.id)[0]['ID'], {'ValidFrom': '2019-05-01', 'ColdRentCents': 49000,
                                                                               'OperatingAdvanceCents': 12000, 'Persons': 2})
    with pytest.raises(ValidationError, match='etwas geändert'):
        rent_changes.take(flat.db, flat.id, marks)
    with pytest.raises(ValidationError, match='etwas geändert'):
        rent_changes.refuse(flat.db, flat.id, 'd1')
    with pytest.raises(ValidationError, match='mindestens eine'):
        rent_changes.take(flat.db, flat.id, [])
    with pytest.raises(NotFound):
        rent_changes.take(flat.db, 999, marks)
    assert len(flat.rents()) == 1


def test_a_deleted_paper_leaves_the_rent(flat):
    document = flat.paper(FIRST)
    flat.take()
    files.delete(flat.db, 'Documents', document)
    assert flat.rents()[1] == ('2024-07-01', 48000, 14500, 0) and leases.terms(flat.db, flat.id)[1]['DocumentID'] is None


def test_not_for_own_use_and_not_without_a_rent(flat):
    flat.paper(FIRST)
    flat.pays()
    flat.db.update('Leases', flat.id, {'IsOwnUse': 1})
    assert flat.found() == []
    flat.db.update('Leases', flat.id, {'IsOwnUse': 0})
    leases.delete_term(flat.db, leases.terms(flat.db, flat.id)[0]['ID'])
    assert flat.found() == []


def test_the_leases_of_the_same_tenants_together(flat):
    flat.paper(FIRST)
    garage = properties.save(flat.db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Garage', 'ParentID': flat.ids['house'], 'Abbreviation': 'Ufer9-G1',
                                           'Share': 10, 'IsActive': 1})
    other = leases.save(flat.db, None, {'PropertyID': garage, 'StartDate': '2020-01-01', 'EndDate': None, 'DepositCents': 0}, [flat.ida])
    leases.save_term(flat.db, other, None, {'ValidFrom': '2020-01-01', 'ColdRentCents': 4500, 'Persons': 0})
    ledger = suggest.plan(flat.db, other)[1]
    assert [each.lease_id for each in rent_changes.of_tenants(flat.db, other, ledger)] == [flat.id]
    rent_changes.take(flat.db, other, [each.mark for each in rent_changes.of_tenants(flat.db, other, ledger)])
    assert len(flat.rents()) == 2


# ── many made-up ones ────────────────────────────────────────────────────────

@pytest.mark.parametrize('first', range(1, 200, 25))
def test_made_up_leases_with_some_of_their_papers(first):
    wrong = {seed: said for seed in range(first, first + 25) if (said := [each for each in random_rents.Years(seed).judge() if 'WRONG' in each])}
    assert not wrong


@pytest.mark.parametrize('first', range(1, 200, 25))
def test_made_up_leases_with_papers_from_a_scanner(first):
    """What cannot be read is missing or said. It never makes a rent wrong that calls itself sure."""
    wrong = {seed: said for seed in range(first, first + 25)
             if (said := [each for each in random_rents.Years(seed, scanned=True).judge() if 'WRONG' in each])}
    assert not wrong


@pytest.mark.parametrize('first', range(1, 120, 20))
def test_made_up_papers_in_any_order(first):
    wrong = {seed: days for seed in range(first, first + 20) if (days := random_rents.Years(seed, all_papers=True).one_by_one(seed))}
    assert not wrong
