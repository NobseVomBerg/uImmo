# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The advance that follows from a statement: what is proposed, what stands in the letter, what the lease holds afterwards.

The house has flats of the same size and costs that go by it, so every flat carries the same part and the figures can be
checked in the head. All names and amounts are made up.
"""
import contextlib
import io
import random
import sqlite3
from fractions import Fraction

import pdfplumber
import pytest

from tests.test_document_groups import schema_without_new_advances
from uimmo import contacts, files, leases, money, properties, rent_changes, suggest
from uimmo.billing import advances, letter, settlement
from uimmo.db import Database
from uimmo.errors import ValidationError
from uimmo.receipts import adjustment, text

TODAY = '2026-03-10'
DAY = '2026-05-01'                  # 30 days to pay, then the first of the next month
OPERATING, HEATING, COLD, OTHER = 'OperatingAdvanceCents', 'HeatingAdvanceCents', 'ColdRentCents', 'OtherCents'


class House:
    """Two flats of 50 square metres; what is booked to the house goes to them in halves."""

    def __init__(self, db, cost):
        self.db, self.cost, self.flats = db, cost, []
        self.top = properties.save(db, None, {
            'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Tanne', 'Street': 'Am Tannenhain 4', 'PostalCode': '54321',
            'City': 'Beispielstadt', 'LandArea': 300.0, 'LivingArea': 100.0, 'Country': 'Deutschland', 'IsActive': 1})
        for number in (1, 2):
            self.flats.append(properties.save(db, None, {
                'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': self.top, 'Abbreviation': f'Tanne-{number}', 'LivingArea': 50.0,
                'IsActive': 1}))
        self.number = None

    def let(self, flat: int = 0, name: str = 'Quast', start: str = '2020-01-01', end: str = None, cold: int = 50000, operating: int = 10000,
            heating: int = 0, other: int = 0, **more) -> int:
        person = contacts.save(self.db, None, {'ContactType': 'Person', 'Salutation': 'Frau', 'LastName': name, 'Country': 'Deutschland'})
        lease = leases.save(self.db, None, {'PropertyID': self.flats[flat], 'StartDate': start, 'EndDate': end, **more}, [person])
        self.rent(lease, start, cold, operating, heating, other)
        return lease

    def rent(self, lease: int, day: str, cold: int = 50000, operating: int = 10000, heating: int = 0, other: int = 0, persons: int = 1,
             document: int = None) -> int:
        return leases.save_term(self.db, lease, None, {'ValidFrom': day, COLD: cold, OPERATING: operating, HEATING: heating, OTHER: other,
                                                       'Persons': persons, 'DocumentID': document})

    def costs(self, of_a_flat: int, code: str = 'GRUNDSTEUER', year: int = 2025) -> None:
        """A cost of the house, by what a flat carries of it."""
        self.db.insert('Bookings', {'BookingDate': f'{year}-06-30', 'AmountCents': -2 * of_a_flat, 'CostTypeID': self.cost(code),
                                    'PropertyID': self.top, 'PeriodFrom': f'{year}-01-01', 'PeriodTo': f'{year}-12-31'})
        if self.number:
            settlement.rebuild_items(self.db, self.number)

    def settle(self, first: str = '2025-01-01', last: str = '2025-12-31') -> int:
        self.number = settlement.create(self.db, self.top, first, last)
        return self.number

    def computed(self) -> dict:
        return settlement.compute(self.db, self.number or self.settle())

    def advise(self, today: str = TODAY) -> tuple:
        return advances.advise(self.db, self.computed(), today)

    def of(self, lease: int, today: str = TODAY):
        """What the statement says about the advance of a lease, None if it says nothing."""
        return next((each for each in self.advise(today)[0] if each.lease_id == lease), None)

    def take(self, *chosen, day: str = DAY, today: str = TODAY) -> int:
        """Put advances into the letters: leases as proposed, or ``(lease, {part: cents})``."""
        wanted = {}
        for each in chosen:
            lease, amounts = each if isinstance(each, tuple) else (each, dict(self.of(each, today).proposed))
            wanted[lease] = amounts
        return advances.choose(self.db, self.computed(), day, wanted, today)

    def finish(self, today: str = TODAY) -> dict:
        return settlement.finalize(self.db, self.number, today)

    def rents(self, lease: int) -> list:
        """``[(first day, cold rent, operating, heating, other)]`` of a lease in euros."""
        return [(term['ValidFrom'], *(term[name] // 100 for name in (COLD, OPERATING, HEATING, OTHER))) for term in leases.terms(self.db, lease)]

    def letter_of(self, lease: int) -> int:
        return self.db.val('SELECT DocumentID FROM SettlementResults WHERE SettlementID = ? AND LeaseID = ?', (self.number, lease))

    def said(self, lease: int) -> str:
        """The text of the letter on file."""
        return read(files.path_of(self.db, 'Documents', self.db.get('Documents', self.letter_of(lease))).read_bytes())


def read(pdf: bytes) -> str:
    return text.extract(pdf, 'application/pdf')[0]


def flat(words: str) -> str:
    return ' '.join(words.split())


@pytest.fixture
def house(db, cost):
    return House(db, cost)


# ── what is proposed ─────────────────────────────────────────────────────────

@pytest.mark.parametrize('of_the_year, proposed', [
    (146400, 12200), (146999, 12200), (147000, 12300), (147600, 12300),         # 122.00, 122.4992, 122.50 and 123.00 a month
])
def test_a_twelfth_of_the_costs_in_whole_euros(house, of_the_year, proposed):
    lease = house.let()
    house.costs(of_the_year)
    found = house.of(lease)
    assert found.proposed == {OPERATING: proposed} and found.day == DAY and found.ticked
    assert found.per_month == round(Fraction(of_the_year, 12) + Fraction(1, 1000)), 'what it is worked out from, to the cent'
    assert (found.before[OPERATING], found.before[COLD]) == (10000, 50000)


def test_the_two_parts_follow_their_own_costs(house):
    lease, _ = house.let(operating=10000, heating=8000), house.let(1, 'Rehbein')
    house.costs(150000)
    house.costs(60000, 'HEIZUNG')
    house.costs(24000, 'WARMWASSER')                    # by persons: one in each flat
    assert house.of(lease).costs == {OPERATING: 12500, HEATING: 7000}
    assert house.of(lease).proposed == {OPERATING: 12500, HEATING: 7000}


def test_the_parts_add_up_to_the_rounded_whole(house):
    """126.58 and 76.08 are 202.67 together: 203 and not 127 + 76 by chance, nor 126 + 76."""
    lease = house.let(operating=10000, heating=6000)
    house.costs(151900)
    house.costs(91300, 'HEIZUNG')
    assert house.of(lease).proposed == {OPERATING: 12700, HEATING: 7600}


def test_one_agreed_part_covers_all_costs(house):
    lease, other = house.let(), house.let(1, 'Rehbein', operating=0, heating=9000)
    house.costs(90000)
    house.costs(60000, 'HEIZUNG')
    assert house.of(lease).proposed == {OPERATING: 12500} and house.of(other).proposed == {HEATING: 12500}


def test_who_was_there_for_a_part_of_the_year_gets_the_amount_of_a_whole_one(house):
    """The flats cost the same, and so do their months - whatever the letter of the one who came in August adds up to."""
    lease, late = house.let(), house.let(1, 'Rehbein', '2025-08-01')
    house.costs(146400)
    assert house.of(lease).proposed == house.of(late).proposed == {OPERATING: 12200}
    assert house.of(late).per_month == 12200
    assert house.of(late).doubts == ['Hochgerechnet aus 153 Tagen.'] and not house.of(late).ticked
    assert house.of(lease).doubts == house.of(lease).notes == []


def test_half_a_year_is_enough_to_go_by_but_it_is_said(house):
    lease = house.let(start='2025-05-01')
    house.costs(146400)
    assert house.of(lease).ticked and house.of(lease).notes == ['Hochgerechnet aus 245 Tagen.']


def test_who_leaves_needs_no_new_advance(house):
    gone, going = house.let(end='2025-09-30'), house.let(1, 'Rehbein', end='2026-04-30')
    house.costs(146400)
    assert house.of(gone) is None and house.of(going) is None
    leases.put_right(house.db, going, 'EndDate', '2026-06-30')
    assert house.of(going).doubts == ['Das Mietverhältnis endet am 30.06.2026.'] and not house.of(going).ticked
    leases.put_right(house.db, going, 'EndDate', '2027-12-31')
    assert house.of(going).ticked, 'a lease for some years more is like any other'


def test_where_no_advance_is_agreed_none_is_proposed(house):
    lease = house.let(operating=0)
    house.costs(146400)
    found = house.of(lease)
    assert found.proposed is None and found.parts == [] and not found.ticked
    assert found.doubts == ['Im Mietvertrag steht keine Vorauszahlung.']


@pytest.mark.parametrize('mode', ['paid', 'agreed'])
def test_whose_letter_asks_for_all_costs_because_the_lease_names_no_advance(house, mode):
    """A rent that was entered as one sum: the advance in it is known to nobody. Who has one and did not pay it, who has left and who
    pays one without having to are looked at as well."""
    def bare() -> list:
        settlement.update(house.db, house.number, 'Probe', mode, '')
        return [row['lease']['ID'] for row in settlement.without_advance(house.db, house.computed())]
    one, left, last = house.let(operating=0), house.let(1, 'Rehbein', end='2025-09-30', operating=0), house.let(1, 'Zander', start='2025-10-01')
    house.settle()
    assert bare() == [], 'nothing is asked for as long as there are no costs'
    house.costs(146400)
    assert bare() == [one, left] and last not in bare()
    house.rent(one, '2026-02-01', 40000, 10000)
    assert bare() == [one, left], 'an advance that was agreed on later is none for this year'
    house.rent(one, '2025-12-01', 40000, 10000)
    assert bare() == [left]
    house.db.insert('Bookings', {'BookingDate': '2025-03-01', 'AmountCents': 9000, 'CostTypeID': house.cost('BK_VORAUSZAHLUNG'), 'LeaseID': left,
                                 'PropertyID': house.flats[1], 'PeriodFrom': '2025-03-01'})
    assert bare() == ([] if mode == 'paid' else [left])


def test_the_owner_in_their_own_flat_owes_no_advance(house):
    house.let(operating=0, IsOwnUse=1)
    house.costs(146400)
    assert settlement.without_advance(house.db, house.computed()) == []


@pytest.mark.parametrize('code, said', [
    ('GRUNDSTEUER', 'In der Abrechnung stehen keine Heizkosten, im Mietvertrag aber eine Vorauszahlung dafür.'),
    ('HEIZUNG', 'In der Abrechnung stehen nur Heizkosten, im Mietvertrag aber auch eine Vorauszahlung für Betriebskosten.'),
])
def test_a_part_without_costs_is_no_reason_to_drop_its_advance(house, code, said):
    """The heating may be settled on a paper of its own."""
    lease = house.let(operating=10000, heating=8000)
    house.costs(146400, code)
    found = house.of(lease)
    assert found.proposed is None and not found.ticked and found.doubts == [said]
    assert found.parts == [OPERATING, HEATING], 'the user can still type an amount'


def test_the_owner_an_empty_flat_and_a_tenant_without_costs_are_no_matter(house):
    owner = house.let(operating=0, IsOwnUse=1)
    house.costs(146400)
    assert house.of(owner) is None and house.advise()[0] == []
    house.db.update('Properties', house.flats[1], {'LivingArea': 0.0})
    lease = house.let(1, 'Rehbein')
    assert house.of(lease) is None


@pytest.mark.parametrize('agreed, of_a_month, ticked, said', [
    (10000, 10100, False, 'Die bisherige Vorauszahlung passt.'),               # 1 euro is no letter worth
    (10000, 10300, True, None), (10000, 9700, True, None),              # 3 percent are
    (30000, 30800, False, 'Die bisherige Vorauszahlung passt.'), (30000, 30900, True, None),
    (2000, 2100, False, 'Die bisherige Vorauszahlung passt.'), (2000, 2200, True, None),
    (10000, 17000, True, None),
    (10000, 17100, False, 'Das ist viel mehr als bisher. Stehen in der Abrechnung Kosten, die nicht jedes Jahr kommen?'),
    (10000, 6700, True, None),
    (10000, 6600, False, 'Das ist viel weniger als bisher. Fehlen in der Abrechnung noch Kosten?'),
])
def test_ticked_is_what_makes_a_difference_and_raises_no_question(house, agreed, of_a_month, ticked, said):
    lease = house.let(operating=agreed)
    house.costs(12 * of_a_month)
    found = house.of(lease)
    assert found.proposed == {OPERATING: of_a_month} and found.ticked is ticked
    assert found.notes + found.doubts == ([said] if said else [])


def test_the_advance_is_compared_with_the_one_that_holds_by_then(house):
    """It was raised after the year that is settled, and once more before the day of the new one."""
    lease = house.let()
    house.rent(lease, '2026-01-01', 50000, 11500)
    house.rent(lease, '2026-04-01', 52000, 12000)
    house.costs(146400)
    found = house.of(lease)
    assert (found.before[OPERATING], found.before[COLD]) == (12000, 52000)
    assert found.proposed == {OPERATING: 12200} and found.notes == ['Die bisherige Vorauszahlung passt.'] and not found.ticked


def test_what_the_user_has_entered_for_that_day_is_what_the_letter_should_say(house):
    lease = house.let()
    house.rent(lease, DAY, 50000, 13000)
    house.costs(146400)
    found = house.of(lease)
    assert found.proposed == {OPERATING: 13000} and found.ticked and found.before[OPERATING] == 10000
    assert found.notes == ['So steht es ab diesem Tag schon im Mietvertrag.']


def test_another_amount_than_the_one_entered_by_hand_is_said_to_be_one(house):
    lease = house.let()
    house.rent(lease, DAY, 50000, 13000)
    house.costs(146400)
    house.take((lease, {OPERATING: 12200}))
    assert house.of(lease).doubts == ['Im Mietvertrag stehen ab diesem Tag bisher 130,00 €.'] and house.of(lease).notes == []
    house.finish()
    assert house.rents(lease)[1:] == [(DAY, 500, 122, 0, 0)]


def test_another_advance_later_on_is_worth_a_look(house):
    lease = house.let()
    house.rent(lease, '2026-07-01', 50000, 13000)
    house.costs(146400)
    assert house.of(lease).doubts == ['Ab 01.07.2026 steht im Mietvertrag schon eine andere Vorauszahlung: 130,00 €.']
    assert not house.of(lease).ticked


def test_a_rent_that_only_changes_its_other_part_later_is_none(house):
    lease = house.let()
    house.rent(lease, '2026-07-01', 52000, 10000)
    house.costs(146400)
    assert house.of(lease).ticked and house.of(lease).notes == ['Gilt auch für die Miethöhe ab 01.07.2026.']


def test_what_is_open_about_the_rent_comes_first(house):
    """More has been paid for months than the lease says: the advance to compare with may be another one."""
    lease = house.let()
    account = house.db.insert('BankAccounts', {'Name': 'Mieten'})
    for month in range(1, 13):
        day = f'2025-{month:02d}-03'
        tx = house.db.insert('BankTransactions', {
            'BankAccountID': account, 'BookingDate': day, 'AmountCents': 62500, 'DedupKey': day, 'Status': 'booked'})
        house.db.insert('Bookings', {'TransactionID': tx, 'BookingDate': day, 'AmountCents': 62500, 'CostTypeID': house.cost('MIETE'),
                                     'LeaseID': lease, 'PropertyID': house.flats[0], 'PeriodFrom': day[:8] + '01'})
    house.costs(146400)
    assert rent_changes.proposals(house.db, lease, suggest.plan(house.db, lease)[1])
    assert house.of(lease).doubts == [advances.OPEN_RENT] and not house.of(lease).ticked


@pytest.mark.parametrize('today, reason', [
    ('2026-12-31', None), ('2027-01-01', 'Der Abrechnungszeitraum ist seit mehr als einem Jahr vorbei.')])
def test_an_old_statement_says_little_about_the_rent_to_come(house, today, reason):
    lease = house.let()
    house.costs(146400)
    found, reasons = house.advise(today)
    assert reasons == ([reason] if reason else []) and [each.ticked for each in found] == [not reason] and found[0].lease_id == lease


def test_a_later_statement_knows_better(house):
    house.let()
    house.costs(146400)
    old = house.settle('2024-07-01', '2025-06-30')
    house.settle()
    assert house.advise()[1] == []
    house.number = old
    assert house.advise()[1] == ['Für dieses Objekt gibt es schon eine Abrechnung über einen späteren Zeitraum.']


def test_a_draft_for_the_year_that_still_runs_knows_nothing_yet(house):
    house.let()
    house.costs(146400)
    house.settle('2026-01-01', '2026-12-31')
    house.settle()
    assert house.advise()[1] == [] and house.advise('2027-01-01')[1] != []


def test_a_statement_for_less_than_a_year_is_worked_out_and_not_ticked(house):
    lease = house.let()
    house.costs(73200)
    house.settle('2025-01-01', '2025-06-30')
    assert house.of(lease).proposed == {OPERATING: 12200} and not house.of(lease).ticked
    assert house.advise()[1] == ['Die Abrechnung umfasst kein ganzes Jahr.']


@pytest.mark.parametrize('today, days, day', [
    ('2026-03-10', '', '2026-05-01'), ('2026-03-02', '', '2026-04-01'), ('2026-03-03', '', '2026-05-01'), ('2026-03-10', '14', '2026-04-01'),
    ('2026-03-01', '0', '2026-04-01'), ('2026-12-25', '30', '2027-02-01'), ('2026-03-10', '-5', '2026-04-01'), ('2026-03-10', '9000', '2027-03-01')])
def test_it_begins_when_the_rest_is_to_be_paid(house, today, days, day):
    house.db.set_setting('settlement_due_days', days)
    assert advances.first_day(house.db, today) == day


def test_the_months_to_choose_from(house):
    offered = advances.days(TODAY)
    assert (offered[0], offered[-1], len(offered)) == ('2026-04-01', '2027-03-01', 12)


# ── what the user takes into the letters ─────────────────────────────────────

def test_nothing_is_said_and_nothing_entered_before_the_user_takes_it(house):
    lease = house.let()
    house.costs(146400)
    assert house.of(lease).ticked and not house.of(lease).chosen
    computed = house.finish()
    assert [row['new_advance'] for row in computed['rows']] == [None, None]
    assert 'Vorauszahlung ab' not in house.said(lease) and house.rents(lease) == [('2020-01-01', 500, 100, 0, 0)]


def test_a_proposal_that_was_taken_follows_the_costs(house):
    lease = house.let()
    house.costs(146400)
    assert house.take(lease) == 1 and house.of(lease).chosen == {OPERATING: 12200}
    house.costs(12000, 'VERSICHERUNG')
    assert house.of(lease).chosen == house.of(lease).proposed == {OPERATING: 13200}


def test_an_amount_the_user_typed_stays(house):
    lease = house.let()
    house.costs(146400)
    house.take((lease, {OPERATING: 12500}))
    house.costs(12000, 'VERSICHERUNG')
    assert (house.of(lease).chosen, house.of(lease).proposed) == ({OPERATING: 12500}, {OPERATING: 13200})


def test_as_proposed_means_what_is_proposed_for_that_day(house):
    """The user has entered an advance for July by hand and picks July for the letters: that one, not the one shown for May."""
    lease = house.let()
    house.rent(lease, '2026-07-01', 50000, 13000)
    house.costs(146400)
    assert house.of(lease).proposed == {OPERATING: 12200}
    assert advances.choose(house.db, house.computed(), '2026-07-01', {lease: None}, TODAY) == 1
    assert house.of(lease).chosen == {OPERATING: 13000} and house.of(lease).notes == ['So steht es ab diesem Tag schon im Mietvertrag.']


def test_the_choice_is_the_tick_from_then_on(house):
    lease, other = house.let(), house.let(1, 'Rehbein', operating=12100)
    house.costs(146400)
    assert (house.of(lease).ticked, house.of(other).ticked) == (True, False)
    house.take(other)
    assert (house.of(lease).ticked, house.of(other).ticked) == (False, True)
    assert house.take() == 0 and not house.of(lease).ticked and not house.of(other).ticked, 'to say nothing is a choice as well'


def test_the_same_amount_as_before_is_no_news(house):
    lease = house.let()
    house.costs(146400)
    assert house.take((lease, {OPERATING: 10000})) == 0
    house.finish()
    assert 'Vorauszahlung ab' not in house.said(lease) and len(house.rents(lease)) == 1


@pytest.mark.parametrize('day, amounts, said', [
    (DAY, {OPERATING: -100}, 'nicht negativ'), (DAY, {OPERATING: 0}, 'fehlt der Betrag'), (DAY, {}, 'fehlt der Betrag'),
    (DAY, {OPERATING: 12200, HEATING: 5000}, 'keine Heizkosten-Vorauszahlung'),
    ('2026-05-02', {OPERATING: 12200}, 'Ersten eines Monats'), ('2026-03-01', {OPERATING: 12200}, 'nach dem heutigen Tag'),
    (None, {OPERATING: 12200}, 'Ersten eines Monats'), ('9999-99-01', {OPERATING: 12200}, 'Ersten eines Monats')])
def test_what_cannot_stand_in_a_letter_is_refused(house, day, amounts, said):
    lease = house.let()
    house.costs(146400)
    with pytest.raises(ValidationError) as refused:
        house.take((lease, amounts), day=day)
    assert said in refused.value.message
    assert house.db.val('SELECT COUNT(*) FROM SettlementAdvances') == 0 and house.db.get('Settlements', house.number)['NewAdvanceFrom'] is None


def test_only_the_tenants_of_the_statement_can_be_chosen(house):
    lease, gone = house.let(), house.let(1, 'Rehbein', end='2025-09-30')
    house.costs(146400)
    for stranger in (gone, 4711):
        with pytest.raises(ValidationError):
            house.take(lease, (stranger, {OPERATING: 12200}))
    assert house.db.val('SELECT COUNT(*) FROM SettlementAdvances') == 0


def test_a_finished_statement_is_not_changed(house):
    lease = house.let()
    house.costs(146400)
    house.settle()
    house.finish()
    with pytest.raises(ValidationError):
        house.take((lease, {OPERATING: 12200}))


# ── the letter and the lease ─────────────────────────────────────────────────

def test_the_letter_names_the_new_rent_and_the_lease_has_it(house):
    lease, other = house.let(cold=54000, operating=12000, heating=6500, other=3000), house.let(1, 'Rehbein')
    house.costs(157200)
    house.costs(86400, 'HEIZUNG')
    house.take(lease)
    house.finish()
    said = flat(house.said(lease))
    assert 'Neue Vorauszahlung ab 01.05.2026' in said and letter.DEFAULTS['settlement_advance'] in said
    assert 'Ihr Anteil an den Betriebskosten entspricht 203,00 € im Monat.' in said
    for line in ('Miete im Monat bisher neu ab 01.05.2026', 'Kaltmiete 540,00 € 540,00 €', 'Betriebskosten-Vorauszahlung 120,00 € 131,00 €',
                 'Heizkosten-Vorauszahlung 65,00 € 72,00 €', 'Sonstiges 30,00 € 30,00 €', 'Gesamtmiete 755,00 € 773,00 €'):
        assert line in said, line
    assert 'monatlich 773,00 €' in said
    assert house.rents(lease) == [('2020-01-01', 540, 120, 65, 30), (DAY, 540, 131, 72, 30)]
    term = leases.terms(house.db, lease)[1]
    assert term['DocumentID'] == house.letter_of(lease) and term['Persons'] == 1
    assert 'Neue Vorauszahlung' not in house.said(other) and len(house.rents(other)) == 1


def test_the_words_of_the_letter_can_be_changed(house):
    lease = house.let()
    house.costs(146400)
    house.db.set_setting('settlement_advance', 'Wir passen Ihren Abschlag an.')
    house.take(lease)
    house.finish()
    assert 'Wir passen Ihren Abschlag an.' in flat(house.said(lease)) and letter.DEFAULTS['settlement_advance'] not in flat(house.said(lease))


@pytest.mark.parametrize('sentence', ['', 'Wir passen Ihre Vorauszahlung an das Ergebnis dieser Abrechnung an. ' * 6])
def test_the_end_of_a_page_does_not_tear_it_apart(house, sentence):
    """What the tenant has to pay stands beside what it is made of, wherever the letter has got to by then."""
    lease = house.let(operating=10000, heating=8000)
    house.costs(146400)
    house.costs(86400, 'HEIZUNG')
    house.take(lease)
    house.db.set_setting('settlement_advance', sentence)
    computed, pages = house.computed(), set()
    row = next(row for row in computed['rows'] if row['new_advance'])
    for lines in range(1, 21):                      # an introduction of so many lines moves it down the page line by line
        house.db.set_setting('settlement_intro', '\n'.join(['Zeile'] * lines))
        with pdfplumber.open(io.BytesIO(letter.build(house.db, computed, row, TODAY))) as opened:
            found = [flat(page.extract_text()) for page in opened.pages]
        there = [number for number, said in enumerate(found) if 'Neue Vorauszahlung ab 01.05.2026' in said]
        assert len(there) == 1 and all(words in found[there[0]] for words in ('Miete im Monat', 'Gesamtmiete', 'entsprechend an.')), lines
        pages.add(there[0])
    assert pages == {0, 1}, 'both sides of the end of the page were looked at'


def test_the_tenant_pays_it_from_that_day_on(house):
    lease = house.let()
    house.costs(146400)
    house.take(lease)
    house.finish()
    due = {row['Month']: row['DueCents'] for row in leases.account(house.db, leases.get(house.db, lease), 2026)}
    assert (due['2026-04-01'], due['2026-05-01'], due['2026-12-01']) == (60000, 62200, 62200)


def test_a_graduated_rent_keeps_its_steps_and_gets_the_new_advance(house):
    """The steps were entered with the lease, with the advance of that time. One that has another advance is meant so, and so is
    what follows it."""
    lease = house.let()
    for day, cold, operating in (('2026-07-01', 52000, 10000), ('2027-07-01', 54000, 10000), ('2028-07-01', 56000, 14000), ('2029-07-01', 58000, 10000)):
        house.rent(lease, day, cold, operating)
    house.costs(146400)
    house.take(lease)
    house.finish()
    assert house.rents(lease) == [('2020-01-01', 500, 100, 0, 0), (DAY, 500, 122, 0, 0), ('2026-07-01', 520, 122, 0, 0),
                                  ('2027-07-01', 540, 122, 0, 0), ('2028-07-01', 560, 140, 0, 0), ('2029-07-01', 580, 100, 0, 0)]


def test_a_rent_that_begins_on_the_same_day_stays_one(house):
    """The letter shows the whole rent from that day on, with what else changes."""
    lease = house.let()
    paper, _ = files.store(house.db, 'Documents', 'Mieterhöhung.pdf', b'%PDF-1.4 made up', values={'DocumentTypes': 'letter', 'DocumentDate': '2026-02-01'})
    raised = house.rent(lease, DAY, 53000, 10000, persons=2, document=paper)
    house.costs(146400)
    assert house.of(lease).ticked
    house.take(lease)
    house.finish()
    assert house.rents(lease) == [('2020-01-01', 500, 100, 0, 0), (DAY, 530, 122, 0, 0)]
    term = leases.terms(house.db, lease)[1]
    assert (term['ID'], term['Persons'], term['DocumentID']) == (raised, 2, paper), 'the rent keeps its paper'
    said = flat(house.said(lease))
    assert 'Kaltmiete 500,00 € 530,00 €' in said and 'Gesamtmiete 600,00 € 652,00 €' in said


def test_what_was_entered_by_hand_gets_its_paper(house):
    lease = house.let()
    entered = house.rent(lease, DAY, 50000, 13000)
    house.costs(146400)
    house.take(lease)
    house.finish()
    assert 'Betriebskosten-Vorauszahlung 100,00 € 130,00 €' in flat(house.said(lease))
    assert [(term['ID'], term['DocumentID']) for term in leases.terms(house.db, lease)][1:] == [(entered, house.letter_of(lease))]


def test_a_day_that_has_come_is_refused_and_nothing_is_done(house):
    lease = house.let()
    house.costs(146400)
    house.take(lease)
    with pytest.raises(ValidationError) as refused:
        house.finish(DAY)
    assert '01.05.2026' in refused.value.message
    assert house.db.get('Settlements', house.number)['Status'] == 'draft' and len(house.rents(lease)) == 1
    assert house.db.val('SELECT COUNT(*) FROM Documents') == 0
    house.finish('2026-04-30')
    assert len(house.rents(lease)) == 2


def test_a_day_nobody_uses_any_more_does_not_stop_the_statement(house):
    lease = house.let()
    house.costs(146400)
    house.take(lease)
    house.take()
    house.finish('2026-08-01')
    assert len(house.rents(lease)) == 1


# ── opening it again ─────────────────────────────────────────────────────────

def test_opening_the_statement_takes_it_back_and_finishing_brings_it_again(house):
    lease = house.let()
    house.rent(lease, '2026-07-01', 52000, 10000)
    before = leases.terms(house.db, lease)
    house.costs(146400)
    house.take(lease)
    house.finish()
    assert len(house.rents(lease)) == 3 and leases.terms(house.db, lease) != before
    assert settlement.reopen(house.db, house.number, TODAY) == {'taken': 1, 'kept': 0, 'holds': False}
    assert leases.terms(house.db, lease) == before
    assert house.of(lease).chosen == {OPERATING: 12200}, 'the letters are to say the same again'
    house.finish()
    assert house.rents(lease)[1:] == [(DAY, 500, 122, 0, 0), ('2026-07-01', 520, 122, 0, 0)]


def test_a_rent_changed_by_hand_in_the_meantime_stays(house):
    lease, other = house.let(), house.let(1, 'Rehbein')
    house.costs(146400)
    house.take(lease, other)
    house.finish()
    term = leases.terms(house.db, lease)[1]
    leases.save_term(house.db, lease, term['ID'], {'ValidFrom': DAY, COLD: 51000})
    assert settlement.reopen(house.db, house.number, TODAY) == {'taken': 1, 'kept': 1, 'holds': False}
    assert house.rents(lease)[1:] == [(DAY, 510, 122, 0, 0)] and len(house.rents(other)) == 1
    assert leases.terms(house.db, lease)[1]['DocumentID'] is None, 'its letter is gone'


def test_a_paper_put_to_a_later_rent_in_the_meantime_stays_there(house):
    lease = house.let()
    step = house.rent(lease, '2026-07-01', 52000, 10000)
    house.costs(146400)
    house.take(lease)
    house.finish()
    paper, _ = files.store(house.db, 'Documents', 'Staffel.pdf', b'%PDF-1.4 made up', values={'DocumentTypes': 'letter', 'DocumentDate': '2026-02-01'})
    leases.save_term(house.db, lease, step, {'ValidFrom': '2026-07-01', 'DocumentID': paper})
    settlement.reopen(house.db, house.number, TODAY)
    assert [(term['ID'], term[OPERATING], term['DocumentID']) for term in leases.terms(house.db, lease)][1:] == [(step, 10000, paper)]


def test_a_rent_removed_by_hand_in_the_meantime_is_no_matter(house):
    lease = house.let()
    house.costs(146400)
    house.take(lease)
    house.finish()
    leases.delete_term(house.db, leases.terms(house.db, lease)[1]['ID'])
    settlement.reopen(house.db, house.number, TODAY)
    assert len(house.rents(lease)) == 1


def test_an_advance_that_holds_already_stays_and_the_letters_start_anew(house):
    lease = house.let()
    house.costs(146400)
    house.take(lease)
    house.finish()
    assert settlement.reopen(house.db, house.number, DAY) == {'taken': 0, 'kept': 0, 'holds': True}
    assert house.rents(lease)[1:] == [(DAY, 500, 122, 0, 0)]
    found = house.of(lease, DAY)
    assert found.chosen is None and found.before[OPERATING] == 12200 and not found.ticked and found.notes == ['Die bisherige Vorauszahlung passt.']
    house.finish('2026-06-15')
    assert 'Vorauszahlung ab' not in house.said(lease) and len(house.rents(lease)) == 2


def test_a_statement_that_is_deleted_takes_its_rents_along(house):
    lease = house.let()
    house.costs(146400)
    house.take(lease)
    house.finish()
    settlement.delete(house.db, house.number, TODAY)
    assert len(house.rents(lease)) == 1 and house.db.val('SELECT COUNT(*) FROM SettlementAdvances') == 0


def test_a_statement_finished_by_an_earlier_version_opens_as_before(house):
    lease = house.let()
    house.costs(146400)
    house.settle()
    house.finish()
    house.db.execute("UPDATE Settlements SET Snapshot = '{\"items\": [], \"rows\": [], \"warnings\": []}'")
    assert settlement.reopen(house.db, house.number, TODAY) == {'taken': 0, 'kept': 0, 'holds': False} and len(house.rents(lease)) == 1


def test_a_stock_of_the_version_before_keeps_its_statements_and_rents(tmp_path):
    con = sqlite3.connect(tmp_path / 'old.db')
    con.executescript(schema_without_new_advances())
    con.execute("INSERT INTO Properties (ID, OwnershipType, Abbreviation, CreatedAt) VALUES (1, 'Sole', 'Alt', '2025-01-01')")
    con.execute("INSERT INTO Leases (ID, PropertyID, StartDate, CreatedAt) VALUES (1, 1, '2020-01-01', '2025-01-01')")
    con.execute("INSERT INTO LeaseTerms (LeaseID, ValidFrom, OperatingAdvanceCents) VALUES (1, '2020-01-01', 10000)")
    con.execute("INSERT INTO Settlements (ID, PropertyID, PeriodFrom, PeriodTo, Status, Snapshot, CreatedAt) VALUES (1, 1, '2025-01-01', '2025-12-31', "
                "'final', '{\"items\": [], \"rows\": [], \"warnings\": []}', '2026-03-01')")
    con.execute('PRAGMA user_version = 7')
    con.commit()
    con.close()
    with contextlib.closing(Database(tmp_path / 'old.db')) as old, contextlib.closing(Database(tmp_path / 'new.db')) as new:
        statement = settlement.get(old, 1)
        assert (statement['Status'], statement['NewAdvanceFrom'], advances.entered(statement)) == ('final', None, [])
        assert [(term['ValidFrom'], term[OPERATING]) for term in leases.terms(old, 1)] == [('2020-01-01', 10000)]
        for table in ('Settlements', 'SettlementAdvances'):
            assert [tuple(row) for row in old.q(f'PRAGMA table_info({table})')] == [tuple(row) for row in new.q(f'PRAGMA table_info({table})')]
        assert settlement.reopen(old, 1, TODAY) == {'taken': 0, 'kept': 0, 'holds': False} and old.q('PRAGMA foreign_key_check') == []


def test_the_statement_of_the_year_before_does_not_decide_for_this_one(house):
    """Two years are settled on one day. What the older letter put into the lease is no decision of the user about the newer."""
    lease = house.let()
    house.costs(180000, year=2024)
    house.settle('2024-01-01', '2024-12-31')
    house.take(lease)
    house.finish()
    assert house.rents(lease)[1:] == [(DAY, 500, 150, 0, 0)]
    house.number = None
    house.costs(146400)
    house.settle()
    found = house.of(lease)
    assert found.proposed == {OPERATING: 12200} and found.before[OPERATING] == 10000 and found.ticked
    house.take(lease)
    house.finish()
    assert house.rents(lease)[1:] == [(DAY, 500, 122, 0, 0)]
    settlement.reopen(house.db, house.number, TODAY)
    assert house.rents(lease)[1:] == [(DAY, 500, 150, 0, 0)]


# ── beside the rest of the app ───────────────────────────────────────────────

@pytest.mark.parametrize('rent', [{'operating': 10000}, {'operating': 10000, 'heating': 6000}, {'operating': 0, 'heating': 9000, 'other': 4000}])
def test_our_own_letter_is_understood_by_our_own_reader(house, rent):
    """It may come back as a scan with a signature, or be read by somebody else who uses the app."""
    lease = house.let(**rent)
    house.costs(90000)
    house.costs(54000, 'HEIZUNG')
    house.take(lease)
    house.finish()
    got = adjustment.read(house.said(lease), '2025-12-31', TODAY)
    now = leases.terms(house.db, lease)[1]
    assert (got.start, got.start_sure) == (DAY, True)
    assert got.total == leases.total_of(now) and got.notes == []
    assert {kind: cents for kind, cents in got.new.items() if kind != 'pay'} == {
        kind: now[column] for kind, column in (('cold', COLD), ('operating', OPERATING), ('heating', HEATING), ('other', OTHER)) if now[column]}


def test_the_lease_asks_no_question_about_it(house):
    lease = house.let()
    house.rent(lease, '2024-01-01', 50000, 13000)
    house.rent(lease, DAY, 53000, 13000)
    house.costs(120000)
    house.take(lease)
    house.finish()
    assert house.rents(lease)[-1] == (DAY, 530, 100, 0, 0), 'back to the advance of the beginning, with a new cold rent'
    assert rent_changes.proposals(house.db, lease, suggest.plan(house.db, lease)[1]) == []


@pytest.mark.parametrize('seed', range(12))
def test_what_the_letters_say_is_what_the_leases_hold(db, cost, seed):
    """Rents, costs and choices at random: the letter and the lease agree to the cent, the parts are what the costs come to,
    and opening the statement again leaves every lease as it was."""
    dice, house = random.Random(seed), House(db, cost)
    found = []
    for flat_no, name in enumerate(('Quast', 'Rehbein')):
        parts = dice.choice(({'operating': 11000}, {'operating': 9000, 'heating': 7000}, {'operating': 0, 'heating': 12500}, {'operating': 0}))
        lease = house.let(flat_no, name, dice.choice(('2020-01-01', '2025-04-16')), cold=dice.randrange(30000, 90000, 100), other=dice.choice((0, 4000)),
                          **parts)
        now = leases.terms(db, lease)[0]
        for day in dice.sample(['2025-10-01', DAY, '2026-09-01', '2027-09-01'], dice.randrange(4)):
            now = {**now, COLD: now[COLD] + dice.choice((0, 1500)), OPERATING: now[OPERATING] + dice.choice((0, 0, 700)) * bool(now[OPERATING])}
            house.rent(lease, day, now[COLD], now[OPERATING], now[HEATING], now[OTHER])
        found.append(lease)
    house.costs(dice.randrange(40000, 260000))
    house.costs(dice.randrange(40000, 160000), 'HEIZUNG')
    before = {lease: leases.terms(db, lease) for lease in found}
    chosen = []
    for lease in found:
        each = house.of(lease)
        if each.proposed and each.planned[OPERATING] == each.before[OPERATING]:
            assert sum(each.proposed.values()) % 100 == 0 and abs(sum(each.proposed.values()) - sum(each.costs.values())) <= 50
        if each.parts and dice.random() < .8:
            chosen.append(lease if each.proposed and dice.random() < .7 else (lease, {part: dice.randrange(100, 30000) for part in each.parts}))
    count = house.take(*chosen)
    letters = [row['lease']['ID'] for row in house.computed()['rows'] if row['new_advance']]
    assert len(letters) == count
    house.finish()
    for lease in found:
        until, now = leases.term_at(db, lease, '2026-04-30'), leases.term_at(db, lease, DAY)
        said = flat(house.said(lease))
        if lease in letters:
            assert f'Gesamtmiete {money.fmt(leases.total_of(until))} {money.fmt(leases.total_of(now))}' in said
            assert f'monatlich {money.fmt(leases.total_of(now))}' in said
        else:
            assert 'Neue Vorauszahlung' not in said
            assert leases.terms(db, lease) == before[lease] or all(until[part] == now[part] for part in (OPERATING, HEATING))
    settlement.reopen(db, house.number, TODAY)
    assert {lease: leases.terms(db, lease) for lease in found} == before
