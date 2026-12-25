# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Which month a rent is for, and which month an old debt: what looked safe and was a month, or a year, off.

Found by ``tests/random_tenants.py``, which makes up the lives of tenants and knows what each payment is for."""
import pytest

from tests.moving_house import OTHER, build, let, pay, said
from uimmo import banking, contacts, leases, properties, suggest
from uimmo.tenant_payments import named_months
from uimmo.util import add_months, make_iban

IDA, RENT, GARAGE = make_iban('DE', '555555550000000031'), 45000, 6000


@pytest.fixture
def flat(db):
    """Ida Kern moves in on 1 January 2025. The bank movements here begin a month earlier, so what she has not paid shows."""
    ids = build(db)
    pay((db, ids), '2024-12-02', 58000, 'Ruth Albers', OTHER, 'Miete')
    unit = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': ids['house'],
                                      'Abbreviation': 'Ufer9-WE4', 'LivingArea': 40.0, 'Share': 100, 'IsActive': 1})
    ida = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': 'Ida', 'LastName': 'Kern'}, [IDA])
    ids['ida'], ids['kern'] = let(db, unit, [ida], '2025-01-01', None, RENT, 90000), ida
    return db, ids


@pytest.fixture
def garage(flat):
    """Ida Kern has a garage as well, with a lease of its own."""
    db, ids = flat
    unit = properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Garage', 'ParentID': ids['house'],
                                      'Abbreviation': 'Ufer9-X1', 'Share': 10, 'IsActive': 1})
    ids['garage'] = let(db, unit, [ids['kern']], '2025-01-01', None, GARAGE)


def other_flat(house, name: str = 'Ufer9-WE5') -> int:
    db, ids = house
    return properties.save(db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': ids['house'],
                                      'Abbreviation': name, 'LivingArea': 45.0, 'Share': 100, 'IsActive': 1})


def person(house, first: str, last: str, *accounts) -> int:
    return contacts.save(house[0], None, {'ContactType': 'Person', 'FirstName': first, 'LastName': last}, list(accounts))


def raise_rent(house, month: str, cents: int) -> None:
    leases.save_term(house[0], house[1]['ida'], None, {
        'ValidFrom': f'{month}-01', 'ColdRentCents': cents - 15000, 'OperatingAdvanceCents': 15000, 'Persons': 1})


def paid(house, *days, purpose='Miete', cents=RENT) -> list:
    return [pay(house, day, cents, 'Ida Kern', IDA, purpose) for day in days]


def book(house, tx, *lines) -> None:
    """Book a payment by hand: ``(code, month, cents)``."""
    db, ids = house
    banking.book(db, tx['ID'], [{
        'AmountCents': cents, 'CostTypeID': db.val('SELECT ID FROM CostTypes WHERE Code = ?', (code,)), 'LeaseID': ids['ida'],
        'PeriodFrom': f'{month}-01' if month else None, 'PeriodTo': f'{month}-28' if month else None} for code, month, cents in lines])


def planned(house, lease='ida') -> list:
    """The month and whether it is safe, for each payment that is open, by day."""
    return [((best.lines[0]['PeriodFrom'] or '')[:7], best.safe) for _, best in suggest.plan(house[0], house[1][lease])[0]]


# ── a month that is named ────────────────────────────────────────────────────

@pytest.mark.parametrize('day, purpose, month', [
    ('2025-03-29', 'Miete Oktober', '2024-10'), ('2025-01-13', 'Mietrückstand August', '2024-08'),
    ('2025-02-07', 'Miete Dezember', '2024-12'), ('2025-01-03', 'Miete Dezember', '2024-12'),
    ('2024-12-28', 'Miete Januar', '2025-01'), ('2024-12-28', 'Miete Februar', '2025-02'), ('2025-03-30', 'Miete Mai', '2025-05'),
    ('2025-03-30', 'Miete Maerz', '2025-03'), ('2025-03-29', 'Miete Oktober 2025', '2025-10'), ('2025-03-29', 'Miete 10/2025', '2025-10'),
    ('2025-04-20', 'Miete Mär. 2025', '2025-03'), ('2025-04-20', 'Miete Maer', '2025-03'),
    ('2025-01-20', 'Miete Okt 24', '2024-10'), ('2025-01-20', 'Miete Okt.', '2024-10'), ('2025-01-20', 'MIETE NOV24', '2024-11'),
    ('2025-05-20', 'Miete 04/25', '2025-04'), ('2025-05-20', 'Rate 04/11', None), ('2025-05-20', 'Miete Haus 3/12', None),
    ('2025-05-20', 'Miete Jan Kern', None), ('2025-05-20', 'Miete zum 01.04.2025', None)])
def test_a_month_without_a_year_is_the_last_one_of_that_name(day, purpose, month):
    """"Miete Oktober", paid in March, was taken for the coming October. Two months ahead is as far as anybody pays."""
    assert named_months(purpose, day, {'jan', 'kern'}) == ([f'{month}-01'] if month else [])


def test_a_month_that_was_left_out_is_made_up_for(flat):
    paid(flat, '2025-01-02', '2025-02-03', '2025-04-02', '2025-05-02', '2025-06-02', '2025-07-02', '2025-08-04')
    late = paid(flat, '2025-08-20', purpose='Miete Maerz')[0]
    best = suggest.suggest(flat[0], late)[0]
    assert best.lines[0]['PeriodFrom'] == '2025-03-01' and best.safe, best.reasons


def test_the_same_month_named_again_a_year_later(flat):
    """April was left out and came at the end of May. "Miete April" was written again the April after: that is no standing order."""
    paid(flat, '2025-01-02', '2025-02-03', '2025-03-03', '2025-05-02', '2025-06-02')
    late = paid(flat, '2025-05-29', purpose='Miete April')[0]
    paid(flat, '2026-04-02', purpose='Miete April')
    best = suggest.suggest(flat[0], late)[0]
    assert best.lines[0]['PeriodFrom'] == '2025-04-01' and best.safe, best.reasons


def test_a_standing_order_whose_text_nobody_changed(flat):
    """It has said "Miete Januar" since January, and in spring nobody pays the rent of January."""
    paid(flat, '2025-01-02', '2025-02-03', '2025-03-03', '2025-04-02', purpose='Miete Januar')
    assert planned(flat) == [('2025-01', True), ('2025-02', True), ('2025-03', True), ('2025-04', True)]


def test_a_standing_order_that_is_paid_in_the_month_it_names(flat):
    """At the end of February for March, and with the same words at the end of March for April. While the payment before
    them wants a look nothing is certain, but March is not proposed twice."""
    paid(flat, '2025-01-02')
    paid(flat, '2025-01-30', cents=RENT + 30000)
    paid(flat, '2025-02-27', '2025-03-30', '2025-04-29', purpose='Miete Maerz')
    found = planned(flat)
    assert [month for month, safe in found if safe] == ['2025-01', '2025-03', '2025-04', '2025-05'], found


def test_a_month_that_is_paid_wants_a_look(flat):
    """Two payments, each in words of its own, and both for January."""
    paid(flat, '2025-01-02', purpose='Miete Januar')
    paid(flat, '2025-02-03', purpose='Januar, Miete')
    assert planned(flat) == [('2025-01', True), ('2025-02', False)]
    best = suggest.plan(flat[0], flat[1]['ida'])[0][1][1]
    assert any('01/2025' in reason and 'schon' in reason for reason in best.reasons), best.reasons


@pytest.mark.parametrize('purpose', ['Miete April', 'Miete April 2025'])
def test_a_month_named_by_an_older_payment_that_waits_for_a_look(flat, purpose):
    """Somebody nobody knows has paid April for her, by name. That has to be seen. In June she writes "April" as well, and that
    was safe, with the other one moved on to May."""
    paid(flat, '2025-01-02', '2025-02-03', '2025-03-03')
    other = pay(flat, '2025-04-03', RENT, 'Petra Brandt', make_iban('DE', '555555550000000034'), 'Miete April 2025 Ida Kern')
    paid(flat, '2025-05-02')
    paid(flat, '2025-06-03', purpose=purpose)
    assert planned(flat)[3:] == [('2025-04', False), ('2025-05', True), ('2025-06', False)]
    book(flat, other, ('MIETE', '2025-04', RENT))
    assert planned(flat)[3:] == [('2025-05', True), ('2025-06', False)]


def test_a_small_payment_that_names_the_month_does_not_put_the_rent_in_doubt(flat):
    paid(flat, '2025-01-02', '2025-02-03', '2025-03-03')
    paid(flat, '2025-04-01', purpose='Miete April, 1. Teil', cents=10000)
    paid(flat, '2025-04-03', purpose='Miete April')
    assert planned(flat)[-1] == ('2025-04', True)


def test_a_month_named_for_another_household_does_not_put_the_rent_in_doubt(flat):
    """Ole Kern pays as much, and for whom "Miete Kern" is nobody knows. So the payments of both are worked out together."""
    db, ids = flat
    ids['ole'] = let(db, other_flat(flat), [person(flat, 'Ole', 'Kern')], '2025-01-01', None, RENT)
    for day in ('2025-01-02', '2025-02-03', '2025-03-03'):
        paid(flat, day)
        pay(flat, day, RENT, 'Ole Kern', make_iban('DE', '555555550000000037'), 'Miete')
    pay(flat, '2025-03-28', RENT, 'Emil Vogt', make_iban('DE', '555555550000000035'), 'Miete Kern')
    pay(flat, '2025-04-01', RENT, 'Petra Brandt', make_iban('DE', '555555550000000036'), 'Miete April Ole Kern')
    paid(flat, '2025-04-03', purpose='Miete April')
    assert planned(flat)[-1] == ('2025-04', True)


def test_a_month_before_the_lease_is_not_meant(flat):
    paid(flat, '2025-01-02', purpose='Miete November')
    assert planned(flat) == [('2025-01', False)]


def test_a_month_ahead_while_the_present_one_is_not_paid_wants_a_look(flat):
    """A slip of the pen, or February was forgotten."""
    paid(flat, '2025-01-02')
    paid(flat, '2025-02-03', purpose='Miete Maerz')
    assert planned(flat) == [('2025-01', True), ('2025-03', False)]


# ── a month that is not named ────────────────────────────────────────────────

LATE = ('2025-01-29', '2025-02-26', '2025-03-28', '2025-04-29', '2025-05-28')


def test_who_pays_at_the_end_of_the_month_may_pay_for_that_month(flat):
    """Nothing came in January before the 29th. That is the rent of January; February was proposed, and marked safe."""
    rows = paid(flat, *LATE)
    assert planned(flat) == [(day[:7], False) for day in LATE]
    alone = suggest.suggest(flat[0], rows[3])[0]
    assert alone.lines[0]['PeriodFrom'] == '2025-04-01' and not alone.safe
    book(flat, rows[0], ('MIETE', '2025-01', RENT))
    assert planned(flat) == [(day[:7], True) for day in LATE[1:]]                   # one look, and the habit is known


def test_the_same_days_are_for_the_next_month_when_the_user_says_so(flat):
    rows = paid(flat, *LATE)
    book(flat, rows[0], ('MIETE', '2025-02', RENT))
    assert planned(flat) == [('2025-03', True), ('2025-04', True), ('2025-05', True), ('2025-06', True)]


def test_a_late_payer_who_is_a_little_later_still_pays_for_the_same_month(flat):
    rows = paid(flat, *LATE[:3], '2025-05-02', '2025-05-30')
    for row, day in zip(rows, LATE[:3]):
        book(flat, row, ('MIETE', day[:7], RENT))
    assert planned(flat) == [('2025-04', True), ('2025-05', True)]


def test_the_months_that_are_named_tell_the_habit(flat):
    """At the end of the month for that month, and most of the time she says so. Before a holiday she pays July as well, on
    27 June. That one payment ahead counted as her habit and the others did not, for an older one with more than a rent in
    it waits for a look: February and March, without a word, were safe for the month after."""
    paid(flat, '2025-01-28', cents=RENT + 12345)
    paid(flat, '2025-02-26', '2025-03-26')
    for day, month in (('2025-04-25', '04'), ('2025-05-26', '05'), ('2025-06-27', '06'), ('2025-06-27', '07'), ('2025-08-27', '08')):
        paid(flat, day, purpose=f'Miete {month}/2025')
    assert planned(flat)[1:] == [(f'2025-0{month}', True) for month in range(2, 9)]


def test_who_pays_before_the_month_begins_and_leaves_one_out(flat):
    """From December on at the end of the month for the next one. Nothing came for April; the others keep their month."""
    paid(flat, '2024-12-30', '2025-01-30', '2025-02-27', '2025-04-29', '2025-05-28')
    assert planned(flat) == [('2025-01', True), ('2025-02', True), ('2025-03', True), ('2025-05', True), ('2025-06', True)]


def test_who_pays_long_before_the_month_begins(flat):
    """On the 18th for the next month: safe as soon as that is known, and not a second rent for the same month every time."""
    paid(flat, '2024-12-18', '2025-01-17', '2025-02-18', '2025-03-18')
    assert planned(flat) == [('2025-01', True), ('2025-02', True), ('2025-03', True), ('2025-04', True)]


def test_who_pays_the_new_rent_before_it_is_due_pays_for_the_next_month(flat):
    """The rent goes up in January, and in the middle of December comes exactly the new one. That counted as too much for
    December, and as their habit: all that followed was safe for the month in which it came."""
    db, ids = flat
    account = make_iban('DE', '555555550000000033')
    ids['emil'] = let(db, other_flat(flat), [person(flat, 'Emil', 'Vogt', account)], '2024-03-01', None, 60000)
    leases.save_term(db, ids['emil'], None, {'ValidFrom': '2025-01-01', 'ColdRentCents': 49000, 'OperatingAdvanceCents': 15000, 'Persons': 1})
    rows = [pay(flat, day, 64000, 'Emil Vogt', account, 'Miete') for day in ('2024-12-18', '2025-01-14', '2025-02-17')]
    assert planned(flat, 'emil') == [('2025-01', False), ('2025-02', False), ('2025-03', False)]
    best = suggest.suggest(db, rows[0])[0]
    assert 'Betrag entspricht der Sollmiete' in best.reasons and 'für 12/2024 fehlt auch noch Miete' in best.reasons
    banking.book(db, rows[0]['ID'], best.lines)
    assert planned(flat, 'emil') == [('2025-02', True), ('2025-03', True)]


def test_the_new_rent_in_the_first_days_of_its_month_is_for_that_month(flat):
    """Nothing has come for December either, but that would be less."""
    db, ids = flat
    account = make_iban('DE', '555555550000000033')
    ids['emil'] = let(db, other_flat(flat), [person(flat, 'Emil', 'Vogt', account)], '2024-03-01', None, 60000)
    leases.save_term(db, ids['emil'], None, {'ValidFrom': '2025-01-01', 'ColdRentCents': 49000, 'OperatingAdvanceCents': 15000, 'Persons': 1})
    pay(flat, '2025-01-03', 64000, 'Emil Vogt', account, 'Miete')
    assert planned(flat, 'emil') == [('2025-01', True)]


@pytest.mark.parametrize('usual', [18, 21])
def test_a_day_between_two_months(flat, usual):
    """They pay late, for the month that runs. Nothing came in March; what comes on 4 April may be for either month."""
    for month in ('2025-01', '2025-02'):
        book(flat, paid(flat, f'{month}-{usual}')[0], ('MIETE', month, RENT))
    best = suggest.suggest(flat[0], paid(flat, '2025-04-04')[0])[0]
    assert not best.safe and any('für 03/2025 ist noch keine Miete gebucht' in reason for reason in best.reasons), best.reasons


def test_a_month_made_up_for_says_nothing_about_the_usual_day(flat):
    """February was forgotten and comes at its end, by name. What is paid on 29 April is for May all the same, or wants a look."""
    paid(flat, '2024-12-30')
    paid(flat, '2025-01-30', cents=30000, purpose='Kaution')
    paid(flat, '2025-02-26')
    paid(flat, '2025-02-28', purpose='Miete Februar 2025')
    paid(flat, '2025-03-28', '2025-04-29')
    found = planned(flat)
    assert [month for month, _ in found if month] == ['2025-01', '2025-03', '2025-02', '2025-04', '2025-05'], found


def test_one_month_made_up_for_in_the_middle_of_it(flat):
    """They pay about the 16th for the next month. April was forgotten and comes on the 17th, by name. While those before it
    are not decided that says nothing about the usual day: "Miete" on 18 May was safe for May, and is for June."""
    paid(flat, '2025-01-01', '2025-01-17')
    for day, month in (('2025-02-16', 'Maerz'), ('2025-04-16', 'Mai'), ('2025-04-17', 'April')):
        paid(flat, day, purpose=f'Miete {month}')
    paid(flat, '2025-05-18')
    found = planned(flat)
    assert [month for month, _ in found] == ['2025-01', '2025-02', '2025-03', '2025-05', '2025-04', '2025-06'], found


def test_months_named_ahead_tell_the_habit_as_well(flat):
    """About the 16th for the next month, and most of the time she says so. While an older payment waits for a look, the ones
    before May wait as well; only "Miete Mai", made up for on 20 May, did not, and passed for her habit."""
    paid(flat, '2025-01-16', cents=RENT + 12345)
    for day, words in (('2025-02-13', 'Miete Maerz'), ('2025-03-19', 'Miete 04/2025'), ('2025-05-19', 'Miete'), ('2025-05-20', 'Miete Mai 2025'),
                       ('2025-06-16', 'Miete Juli'), ('2025-07-18', 'Miete'), ('2025-08-17', 'Miete')):
        paid(flat, day, purpose=words)
    found = planned(flat)[1:]
    assert [month for month, _ in found] == [f'2025-0{month}' for month in (3, 4, 6, 5, 7, 8, 9)], found


def test_a_month_made_up_for_beside_the_usual_rent_is_no_habit(flat):
    """About the 16th for the next month, without a word. February was forgotten and comes two days after the rent for March.
    That it is booked does not make the 18th of the month itself her usual day."""
    paid(flat, '2025-01-01', '2025-02-16')
    book(flat, paid(flat, '2025-02-18', purpose='Miete Februar')[0], ('MIETE', '2025-02', RENT))
    paid(flat, '2025-03-16', '2025-04-18')
    found = planned(flat)
    assert found[0] == ('2025-01', True) and not any(safe for _, safe in found[1:]), found


def test_the_first_of_two_that_come_within_a_day_is_for_the_first_month(flat):
    """She pays about the 18th for that month. April comes on the 9th already, and two days later the rent for May. An older
    payment, that of a statement, is still open."""
    for month in ('2025-01', '2025-02', '2025-03'):
        book(flat, paid(flat, f'{month}-18')[0], ('MIETE', month, RENT))
    paid(flat, '2025-03-25', cents=12345, purpose='Abrechnung Nebenkosten 2024')
    paid(flat, '2025-04-09', '2025-04-11')
    assert planned(flat)[1:] == [('2025-04', True), ('2025-05', False)]


def test_the_first_of_two_is_for_the_first_month_even_if_it_says_nothing(flat):
    """At the end of the month for the next one, from an account nobody knows yet. One payment does not even say "Miete", so
    it wants a look; that does not make the one of the next day the rent for May."""
    account = make_iban('DE', '555555550000000039')
    pay(flat, '2025-01-02', RENT, 'Ida Kern', account, 'Miete 01/2025')
    for day, month in (('2025-01-29', '02'), ('2025-02-26', '03'), ('2025-03-28', '04')):
        pay(flat, day, RENT, 'Ida Kern', account, f'Miete {month}/2025')
    pay(flat, '2025-04-27', RENT, 'Ida Kern', account, '')
    pay(flat, '2025-04-28', RENT, 'Ida Kern', account, 'Miete')
    assert planned(flat)[-2:] == [('2025-05', False), ('2025-06', False)]


def test_a_part_of_an_old_debt_is_not_the_usual_part_of_a_rent(flat):
    """January was 80 euros short. 40 came in October, "Miete Januar" with another 40 in December. That is no part of the rent
    for the January to come."""
    for month, cents in (('2025-01', RENT - 8000), ('2025-02', RENT), ('2025-12', RENT)):
        book(flat, paid(flat, f'{month}-03', cents=cents)[0], ('MIETE', month, cents))
    book(flat, paid(flat, '2025-10-08', purpose='Rest Miete', cents=4000)[0], ('MIETE', '2025-01', 4000))
    best = suggest.suggest(flat[0], paid(flat, '2025-12-08', purpose='Miete Januar', cents=4000)[0])[0]
    assert not best.safe, (best.title, best.reasons)


def test_the_same_part_twice_is_not_for_the_same_month(flat):
    """Somebody else pays the rest. Ida paid her part for April on 14 March, and two days later the one for March."""
    part = RENT - 25000
    book(flat, paid(flat, '2025-02-13', cents=part)[0], ('MIETE', '2025-03', part))
    book(flat, paid(flat, '2025-03-14', cents=part)[0], ('MIETE', '2025-04', part))
    best = suggest.suggest(flat[0], paid(flat, '2025-03-16', cents=part)[0])[0]
    assert not best.safe, best.reasons


def test_the_first_rent_says_nothing_about_the_usual_day(flat):
    """It is due when they move in. After that they pay on the 17th for the next month, and in February they forget it. What
    comes on 18 March is for April, like the one before, or for March. It was safe for March."""
    book(flat, paid(flat, '2025-01-01')[0], ('MIETE', '2025-01', RENT))
    paid(flat, '2025-01-17', '2025-03-18')
    assert planned(flat) == [('2025-02', False), ('2025-04', False)]


@pytest.mark.parametrize('booked', [False, True])
def test_two_rents_at_once_say_nothing_about_the_day(flat, booked):
    """At the end of January for January, and for February as well, for they are away. Does that at the end of March come for
    March, or in good time for April?"""
    both = paid(flat, '2025-01-29', purpose='Miete Januar', cents=2 * RENT)[0]
    if booked:
        book(flat, both, ('MIETE', '2025-01', RENT), ('MIETE', '2025-02', RENT))
    paid(flat, '2025-03-28')
    assert planned(flat)[-1] == ('2025-03', False)


def test_a_rent_that_came_in_the_next_month_is_no_habit(flat):
    """The rent of February came in the middle of March. It is the only one that says anything about the day, and in the
    middle of April nobody knows whether they are late again."""
    for day, month in (('2025-01-02', '2025-01'), ('2025-03-18', '2025-02')):
        book(flat, paid(flat, day, purpose='Miete Februar' if month == '2025-02' else 'Miete')[0], ('MIETE', month, RENT))
    paid(flat, '2025-04-16')
    assert not planned(flat)[0][1]


def test_two_rents_on_one_day_do_not_agree_about_the_habit(flat):
    """In February that of February, and a second transfer for March: they will be away. In April it is April again."""
    for day, month in (('2025-01-02', '2025-01'), ('2025-02-03', '2025-02'), ('2025-02-03', '2025-03')):
        book(flat, paid(flat, day, purpose=f'Miete {month[5:]}/{month[:4]}')[0], ('MIETE', month, RENT))
    paid(flat, '2025-04-02', '2025-05-02')
    assert planned(flat) == [('2025-04', True), ('2025-05', True)]


def test_the_rest_of_the_first_month_that_shows_here(flat):
    """Two pay a part of the rent each, one early in the month, the other at the end of the one before. Of December only the
    first part shows, for the bank movements begin with it. So the other part, on 28 December, is not what December lacks."""
    db, ids = flat
    unit = other_flat(flat)
    people = [person(flat, first, 'Vogt') for first in ('Nora', 'Emil')]
    ids['vogt'] = let(db, unit, people, '2024-03-01', None, 60000)
    first = pay(flat, '2024-12-04', 29000, 'Nora Vogt', make_iban('DE', '555555550000000037'), 'Miete')
    book((db, {'ida': ids['vogt']}), first, ('MIETE', '2024-12', 29000))
    best = suggest.suggest(db, pay(flat, '2024-12-28', 31000, 'Emil Vogt', make_iban('DE', '555555550000000038'), 'Miete'))[0]
    assert not best.safe, best.reasons


def test_the_first_rent_of_somebody_who_pays_long_before_the_month(flat):
    """She moves in on 1 January and pays the day before. That is no payment for February, though from then on she pays about
    the 14th for the next month."""
    paid(flat, '2024-12-31', '2025-01-14')
    for day, month in (('2025-02-12', '03'), ('2025-03-14', '04'), ('2025-04-13', '05')):
        paid(flat, day, purpose=f'Miete {month}/2025')
    assert planned(flat) == [(f'2025-0{month}', True) for month in range(1, 6)]


def test_what_comes_with_the_keys_is_the_first_rent(flat):
    """From 13 March on, 520 a month: a little less than the share of March on the 17th. Nobody asks whether that is for April."""
    db, ids = flat
    unit = other_flat(flat)
    ids['nora'] = let(db, unit, [person(flat, 'Nora', 'Vogt')], '2025-03-13', None, 52000)
    best = suggest.suggest(db, pay(flat, '2025-03-17', 31000, 'Nora Vogt', make_iban('DE', '555555550000000037'), 'Miete'))[0]
    assert said(flat, best) == [('MIETE', ids['nora'], '2025-03', 31000)] and not best.safe
    assert not any('04/2025' in reason for reason in best.reasons), best.reasons


def test_a_lease_older_than_the_bank_movements(flat):
    """Nobody knows here what was paid before December 2024. At the end of a month people pay for the next one; in the middle
    of it may be either."""
    db, ids = flat
    account = make_iban('DE', '555555550000000032')
    for name, unit, rent in (('Nora', 'Ufer9-WE5', 47000), ('Emil', 'Ufer9-WE6', 49000)):
        ids[name] = let(db, other_flat(flat, unit), [person(flat, name, 'Vogt')], '2023-05-01', None, rent)
    for day in ('2025-01-30', '2025-02-27'):
        pay(flat, day, 47000, 'Nora Vogt', account, 'Miete')
    rows = [pay(flat, day, 49000, 'Emil Vogt', make_iban('DE', '555555550000000033'), 'Miete') for day in ('2025-01-16', '2025-02-17')]
    assert planned(flat, 'Nora') == [('2025-02', True), ('2025-03', True)]
    assert planned(flat, 'Emil') == [('2025-01', False), ('2025-02', False)]
    ids['ida'] = ids['Emil']
    book(flat, rows[0], ('MIETE', '2025-02', 49000))
    assert planned(flat, 'Emil') == [('2025-03', True)]


def test_the_next_month_as_long_as_this_one_is_paid_only_by_a_guess(flat):
    """What came on 20 March is not her rent and may have been for anything. Only if it was the rent of March, the one of
    28 March is for April."""
    paid(flat, '2025-01-02', '2025-02-03')
    odd = paid(flat, '2025-03-20', purpose='Kern', cents=RENT - 1000)[0]
    paid(flat, '2025-03-28')
    assert planned(flat) == [('2025-01', True), ('2025-02', True), ('2025-03', False), ('2025-04', False)]
    book(flat, odd, ('MIETE', '2025-03', RENT - 1000))
    assert planned(flat) == [('2025-01', True), ('2025-02', True), ('2025-04', True)]


def test_the_month_before_the_bank_movements_begin(flat):
    """They pay about the 20th, so on 3 December they are two weeks early, or two weeks late. The lease is older than the bank
    movements, and nobody knows whether November was paid."""
    db, ids = flat
    unit = other_flat(flat)
    account = make_iban('DE', '555555550000000038')
    emil = person(flat, 'Emil', 'Vogt', account)
    ids['emil'] = let(db, unit, [emil], '2024-03-01', None, 60000)
    for day, purpose in (('2024-12-03', 'Miete'), ('2025-01-22', 'Miete Januar 2025'), ('2025-02-21', 'Miete 02/2025')):
        pay(flat, day, 60000, 'Emil Vogt', account, purpose)
    assert [safe for _, safe in planned(flat, 'emil')] == [False, True, True]


def test_a_debt_and_a_rent_on_one_day(flat):
    """April was left out. In May the debt was taken for the rent of May, and so the rent was safe for April."""
    paid(flat, '2025-01-03', '2025-02-10', '2025-03-14')
    paid(flat, '2025-05-05', purpose='Mietrueckstand')
    paid(flat, '2025-05-05', purpose='Miete Kern')
    assert planned(flat) == [('2025-01', True), ('2025-02', True), ('2025-03', True), ('2025-04', True), ('2025-05', True)]


# ── "Kaution", and it is the rent ────────────────────────────────────────────

def test_a_deposit_that_is_just_the_rent_nobody_has_paid(flat):
    """Two instalments were booked, so many write the same words again: it may as well be the rent."""
    db, _ = flat
    rows = paid(flat, '2025-01-02', '2025-02-03') + paid(flat, '2025-02-03', purpose='Kaution') + paid(flat, '2025-03-03', purpose='Kaution')
    found = {tx['ID']: best for tx, best in suggest.plan(db, flat[1]['ida'])[0]}
    assert said(flat, found[rows[2]['ID']]) == [('KAUTION', flat[1]['ida'], None, RENT)] and found[rows[2]['ID']].safe
    last = suggest.suggest(db, rows[3])
    assert not last[0].safe and any('03/2025' in reason for reason in last[0].reasons), last[0].reasons
    assert [said(flat, way) for way in last[:2]] == [[('KAUTION', flat[1]['ida'], None, RENT)], [('MIETE', flat[1]['ida'], '2025-03', RENT)]]


def test_twice_the_rent_may_be_two_rents(flat):
    """The deposit is two rents, and she pays it in instalments of one. Twice the rent was a rent and an instalment in January.
    In spring it may be the rents of two months, unless she says what it is."""
    db, ids = flat
    book(flat, paid(flat, '2025-01-02', cents=2 * RENT)[0], ('MIETE', '2025-01', RENT), ('KAUTION', None, RENT))
    book(flat, paid(flat, '2025-02-03')[0], ('MIETE', '2025-02', RENT))
    tx = paid(flat, '2025-03-03', cents=2 * RENT)[0]
    best = suggest.suggest(db, tx)[0]
    assert not best.safe and 'so viel wie zwei Mieten' in best.reasons, best.reasons
    db.execute('DELETE FROM BankTransactions WHERE ID = ?', (tx['ID'],))
    best = suggest.suggest(db, paid(flat, '2025-03-03', purpose='Miete und Kaution', cents=2 * RENT)[0])[0]
    assert said(flat, best) == [('MIETE', ids['ida'], '2025-03', RENT), ('KAUTION', ids['ida'], None, RENT)] and best.safe, best.reasons


def test_the_new_rent_is_the_days_of_both_flats_and_an_instalment(flat):
    """She moves in the middle of June. The days of both flats are 530, and with the instalment of 80 that makes 610: so much is
    the rent of the new flat, too."""
    db, ids = flat
    unit = other_flat(flat)
    db.execute("UPDATE Leases SET EndDate = '2025-06-15' WHERE ID = ?", (ids['ida'],))
    let(db, unit, [ids['kern']], '2025-06-16', None, RENT + 2 * PART, 100000)
    for month in ('2025-04', '2025-05'):
        book(flat, paid(flat, f'{month}-02', cents=RENT + PART)[0], ('MIETE', month, RENT), ('KAUTION', None, PART))
    best = suggest.suggest(db, paid(flat, '2025-06-03', cents=RENT + 2 * PART)[0])[0]
    assert sum(entry['AmountCents'] for entry in best.lines) == 61000 and not best.safe, best.reasons


def test_the_same_words_and_the_same_sum_were_a_debt(flat):
    """She writes "Miete und Kaution" from habit and pays off the rent of February. That just as much of the deposit is open does
    not make it the deposit."""
    book(flat, paid(flat, '2025-01-02', purpose='Kaution', cents=90000 - PART)[0], ('KAUTION', None, 90000 - PART))
    book(flat, paid(flat, '2025-01-03')[0], ('MIETE', '2025-01', RENT))
    book(flat, paid(flat, '2025-03-03', purpose='Miete und Kaution', cents=RENT + PART)[0], ('MIETE', '2025-03', RENT), ('MIETE', '2025-02', PART))
    best = suggest.suggest(flat[0], paid(flat, '2025-04-02', purpose='Miete und Kaution', cents=RENT + PART)[0])[0]
    assert not best.safe and any('03.03.2025' in reason for reason in best.reasons), best.reasons


# ── which of the months that were not paid ───────────────────────────────────

PART = 8000


def owing(flat) -> list:
    """Nothing came for February and for April; from June on they pay eighty more."""
    for day in ('2025-01-02', '2025-03-03', '2025-05-02'):
        book(flat, paid(flat, day)[0], ('MIETE', day[:7], RENT))
    return [paid(flat, day, purpose='Miete, dazu 80 Euro vom Rueckstand', cents=RENT + PART)[0] for day in ('2025-06-02', '2025-07-02', '2025-08-04')]


def test_with_two_months_open_the_first_instalment_wants_a_look(flat):
    rows = owing(flat)
    best = suggest.suggest(flat[0], rows[0])[0]
    assert said(flat, best)[1] == ('MIETE', flat[1]['ida'], '2025-02', PART) and not best.safe
    assert any('04/2025' in reason for reason in best.reasons), best.reasons


def test_the_next_instalment_follows_the_month_the_user_chose(flat):
    rows = owing(flat)
    book(flat, rows[0], ('MIETE', '2025-06', RENT), ('MIETE', '2025-04', PART))
    for _, best in suggest.plan(flat[0], flat[1]['ida'])[0]:
        assert said(flat, best)[1] == ('MIETE', flat[1]['ida'], '2025-04', PART) and best.safe, best.reasons


def test_once_that_month_is_paid_the_other_one_follows(flat):
    rows = owing(flat)
    book(flat, rows[0], ('MIETE', '2025-06', RENT), ('MIETE', '2025-04', PART))
    book(flat, paid(flat, '2025-06-20', cents=RENT - PART)[0], ('MIETE', '2025-04', RENT - PART))
    best = suggest.suggest(flat[0], rows[1])[0]
    assert said(flat, best)[1] == ('MIETE', flat[1]['ida'], '2025-02', PART)


@pytest.mark.parametrize('rest, safe', [(RENT, True), (RENT - 12000, False)])
def test_the_rest_of_a_month_that_is_not_all_that_is_missing(flat, rest, safe):
    """February was not paid at all. If "Rest Februar" is less than the 450 that are missing, was it the rent that was short?"""
    book(flat, paid(flat, '2025-01-02')[0], ('MIETE', '2025-01', RENT))
    best = suggest.suggest(flat[0], paid(flat, '2025-03-03', purpose='Miete und Rest Februar', cents=RENT + rest)[0])[0]
    assert said(flat, best)[1] == ('MIETE', flat[1]['ida'], '2025-02', rest) and best.safe == safe, best.reasons


@pytest.mark.parametrize('day, safe', [('2025-04-02', False), ('2025-04-28', True)])
def test_a_debt_is_something_that_should_have_been_paid(flat, day, safe):
    """All is paid but April. On the 2nd nobody calls that a debt; on the 28th they may."""
    for before in ('2025-01-02', '2025-02-03', '2025-03-03'):
        book(flat, paid(flat, before)[0], ('MIETE', before[:7], RENT))
    best = suggest.suggest(flat[0], paid(flat, day, purpose='Mietrueckstand')[0])[0]
    assert said(flat, best) == [('MIETE', flat[1]['ida'], '2025-04', RENT)] and best.safe == safe, best.reasons


def test_a_debt_is_never_ahead(flat):
    """In February "Mietrueckstand Maerz" is last March. "Miete Maerz" is the coming one."""
    for month in (add_months('2025-01-01', number)[:7] for number in range(14)):
        if month != '2025-03':
            book(flat, paid(flat, f'{month}-02')[0], ('MIETE', month, RENT))
    paid(flat, '2026-02-12', purpose='Mietrueckstand Maerz')
    paid(flat, '2026-02-26', purpose='Miete Maerz')
    assert planned(flat) == [('2025-03', True), ('2026-03', True)]


def test_an_instalment_that_was_for_another_debt(flat):
    """The rent of February came in May. In June twice the rent comes: for April as well, or for July? What was booked for
    another month does not tell."""
    for day in ('2025-01-02', '2025-03-03', '2025-05-02'):
        book(flat, paid(flat, day)[0], ('MIETE', day[:7], RENT))
    book(flat, paid(flat, '2025-05-20', purpose='Mietrueckstand')[0], ('MIETE', '2025-02', RENT))
    best = suggest.suggest(flat[0], paid(flat, '2025-06-03', cents=2 * RENT)[0])[0]
    assert not best.safe, best.reasons


def test_a_debt_from_before_the_bank_movements_may_be_paid_off(flat):
    """What December lacks nobody can say: most of it may have come before the bank movements begin. As long as nothing else is
    owed, the instalments go there. After March was left out, the next one may be for March."""
    db, ids = flat
    unit = other_flat(flat)
    emil = person(flat, 'Emil', 'Vogt')
    ids['ida'] = let(db, unit, [emil], '2024-03-01', None, 60000)                                   # so that book() books to this one
    account = make_iban('DE', '555555550000000038')
    for day, month in (('2024-12-28', '2025-01'), ('2025-01-29', '2025-02')):
        tx = pay(flat, day, 64000, 'Emil Vogt', account, 'Miete und Mietschuld')
        book(flat, tx, ('MIETE', month, 60000), ('MIETE', '2024-12', 4000))
    best = suggest.suggest(db, pay(flat, '2025-02-26', 64000, 'Emil Vogt', account, 'Miete Maerz und Mietschuld'))[0]
    assert best.safe and [line['PeriodFrom'][:7] for line in best.lines] == ['2025-03', '2024-12'], best.reasons
    db.execute('DELETE FROM BankTransactions WHERE BookingDate = ?', ('2025-02-26',))
    best = suggest.suggest(db, pay(flat, '2025-03-28', 64000, 'Emil Vogt', account, 'Miete April und Mietschuld'))[0]
    assert not best.safe, best.reasons


@pytest.mark.parametrize('march_as_well', [False, True])
def test_the_rest_of_a_rent_says_nothing_about_the_usual_day(flat, march_as_well):
    """She pays in the middle of a month for the next one. For February it was too little, and the rest came by itself, with
    the month in its purpose: sixteen days late, and no habit. June was left out."""
    paid(flat, '2024-12-30')
    paid(flat, '2025-01-16', *['2025-02-15'] * march_as_well, cents=RENT - 7000)
    paid(flat, '2025-02-17', purpose='Miete Februar 2025', cents=7000)
    paid(flat, *(['2025-03-18'] * march_as_well), purpose='Miete 03/2025', cents=7000)
    paid(flat, *['2025-02-15'] * (not march_as_well), '2025-03-17', '2025-04-15', '2025-06-14', '2025-07-15', '2025-08-16')
    assert not [entry for entry in planned(flat)[1:] if entry[1]], planned(flat)


@pytest.mark.parametrize('start, all_of_it_shows', [('2024-03-01', False), ('2025-01-01', True)])
def test_a_debt_of_which_nobody_says_how_old_it_is(flat, start, all_of_it_shows):
    """February was left out, and nothing else is owed here. But the lease may be older than the bank movements, and the debt
    as well. Once somebody has looked, the next instalment is one of the same debt."""
    db, ids = flat
    unit = other_flat(flat)
    account = make_iban('DE', '555555550000000038')
    emil = person(flat, 'Emil', 'Vogt', account)
    ids['ida'] = let(db, unit, [emil], start, None, 60000)                                          # so that book() books to this one

    def comes(day, cents, purpose):
        tx = pay(flat, day, cents, 'Emil Vogt', account, purpose)
        return tx, suggest.suggest(db, tx)[0]

    for day, month in (('2025-01-02', '2025-01'), ('2025-03-03', '2025-03')):
        book(flat, comes(day, 60000, 'Miete')[0], ('MIETE', month, 60000))
    tx, best = comes('2025-03-20', 60000, 'Mietrueckstand')
    assert said(flat, best) == [('MIETE', ids['ida'], '2025-02', 60000)] and best.safe == all_of_it_shows, best.reasons
    db.execute('DELETE FROM BankTransactions WHERE ID = ?', (tx['ID'],))
    tx, best = comes('2025-04-02', 64000, 'Miete und 40 Euro Mietschulden')
    assert said(flat, best) == [('MIETE', ids['ida'], '2025-04', 60000), ('MIETE', ids['ida'], '2025-02', 4000)]
    assert best.safe == all_of_it_shows, best.reasons
    book(flat, tx, ('MIETE', '2025-04', 60000), ('MIETE', '2025-02', 4000))
    assert comes('2025-05-02', 64000, 'Miete und 40 Euro Mietschulden')[1].safe


# ── what was booked before ───────────────────────────────────────────────────

OFFICE = make_iban('DE', '555555550000000034')


def office(flat, month) -> dict:
    return pay(flat, f'{month}-01', 20000, 'Jobcenter Musterland', OFFICE, f'KdU {month[5:]}/{month[:4]} Kern, Ida')


def test_what_an_office_pays_every_month_wants_one_look(flat):
    """200 of the rent come from an authority, the rest from the tenant. Neither is the rent agreed."""
    rows = [office(flat, '2025-01'), *paid(flat, '2025-01-03', cents=RENT - 20000)]
    assert planned(flat) == [('2025-01', False), ('2025-01', False)]
    for row in rows:
        book(flat, row, ('MIETE', '2025-01', row['AmountCents']))
    office(flat, '2025-02')
    paid(flat, '2025-02-04', cents=RENT - 20000)
    assert planned(flat) == [('2025-02', True), ('2025-02', True)]
    raise_rent(flat, '2025-03', RENT + 2000)
    office(flat, '2025-03')
    assert planned(flat)[-1] == ('2025-03', False)                                  # the rent is higher: who pays the more?


def moves(flat, last_day, first_day, rent=RENT) -> None:
    """Ida Kern leaves her flat and has another one in the house from the next day on."""
    db, ids = flat
    lease = leases.get(db, ids['ida'])
    leases.save(db, lease['ID'], {**{key: lease[key] for key in ('PropertyID', 'StartDate', 'DepositCents')}, 'EndDate': last_day}, [ids['kern']])
    unit = other_flat(flat)
    ids['new'] = let(db, unit, [ids['kern']], first_day, None, rent)


def test_a_part_of_the_rent_in_the_month_of_a_move(flat):
    """The same sum as every month, but in March two flats share it."""
    moves(flat, '2025-03-20', '2025-03-21')
    book(flat, office(flat, '2025-01'), ('MIETE', '2025-01', 20000))
    office(flat, '2025-02')
    office(flat, '2025-03')
    assert planned(flat) == [('2025-02', True), ('2025-03', False)]


def test_the_usual_sum_that_is_the_share_of_the_new_flat_by_accident(flat):
    """Twelve of the thirty days of June in the new flat for 500 are 200, and 200 is what the office pays every month."""
    moves(flat, '2025-06-18', '2025-06-19', 50000)
    for month in ('2025-04', '2025-05'):
        book(flat, office(flat, month), ('MIETE', month, 20000))
    best = suggest.suggest(flat[0], office(flat, '2025-06'))[0]
    assert said(flat, best) == [('MIETE', flat[1]['ida'], '2025-06', 20000)] and not best.safe, best.reasons


def test_the_share_of_the_new_flat_to_the_cent(flat):
    """The same twelve days, paid by the tenant, who never paid such a sum before: that is what it is."""
    moves(flat, '2025-06-18', '2025-06-19', 50000)
    for month in ('2025-04', '2025-05'):
        book(flat, paid(flat, f'{month}-02')[0], ('MIETE', month, RENT))
    best = suggest.suggest(flat[0], paid(flat, '2025-06-19', cents=20000)[0])[0]
    assert said(flat, best) == [('MIETE', 'new', '2025-06', 20000)] and best.safe, best.reasons


def test_who_goes_on_writing_kaution_wants_one_look(flat):
    """The deposit is complete; "Miete und Kaution" stays in the purpose."""
    book(flat, paid(flat, '2025-01-02', cents=RENT + 90000)[0], ('MIETE', '2025-01', RENT), ('KAUTION', None, 90000))
    rows = paid(flat, '2025-02-03', '2025-03-03', '2025-04-02', purpose='Miete und Kaution')
    assert planned(flat) == [('2025-02', False), ('2025-03', False), ('2025-04', False)]
    book(flat, rows[0], ('MIETE', '2025-02', RENT))
    assert planned(flat) == [('2025-03', True), ('2025-04', True)]


def test_a_purpose_that_names_the_deposit_alone_speaks_of_no_rent(flat):
    """10 euros of the deposit are open, and 460 come as "Kaution": the rent and the last 10 euros, or all of it deposit
    because she has agreed on more. Only "Miete und Kaution" would tell."""
    book(flat, paid(flat, '2025-01-02')[0], ('MIETE', '2025-01', RENT))
    book(flat, paid(flat, '2025-01-03', purpose='Kaution', cents=89000)[0], ('KAUTION', None, 89000))
    alone = paid(flat, '2025-02-03', purpose='Kaution', cents=RENT + 1000)[0]
    assert not suggest.suggest(flat[0], alone)[0].safe
    flat[0].execute('DELETE FROM BankTransactions WHERE ID = ?', (alone['ID'],))
    best = suggest.suggest(flat[0], paid(flat, '2025-02-03', purpose='Miete und Kaution', cents=RENT + 1000)[0])[0]
    assert best.safe and [line['AmountCents'] for line in best.lines] == [RENT, 1000], best.reasons


def test_the_deposit_is_named_for_the_first_time(flat):
    """900 of it are open, and until now the same sum was the rent, without a word of a deposit."""
    paid(flat, '2025-01-02', '2025-02-03')
    rows = paid(flat, '2025-03-03', '2025-04-02', purpose='Miete und Kautionsrate')
    assert planned(flat) == [('2025-01', True), ('2025-02', True), ('2025-03', False), ('2025-04', False)]
    book(flat, rows[0], ('MIETE', '2025-03', RENT))                                 # somebody has looked
    assert planned(flat)[-1] == ('2025-04', True)


@pytest.mark.parametrize('purpose', ['Miete / Rest Miete', 'Miete und Mietschulden', 'Mietrueckstand', 'Miete Februar und April'])
def test_the_usual_sum_with_a_debt_in_the_purpose_always_wants_a_look(flat, purpose):
    """It may be a rent that is short, and a part of an old one."""
    for day in ('2025-01-02', '2025-02-03', '2025-03-03'):
        book(flat, paid(flat, day)[0], ('MIETE', day[:7], RENT))
    best = suggest.suggest(flat[0], paid(flat, '2025-04-02', purpose=purpose)[0])[0]
    assert not best.safe, best.reasons


def test_a_sum_in_the_purpose_that_is_not_the_one_proposed(flat):
    """80 was paid off last month, and now the purpose says 60: the rest is something else."""
    rows = owing(flat)
    book(flat, rows[0], ('MIETE', '2025-06', RENT), ('MIETE', '2025-04', PART))
    best = suggest.suggest(flat[0], paid(flat, '2025-07-01', purpose='Miete plus 60 Euro Mietschulden', cents=RENT + PART)[0])[0]
    assert not best.safe and any('60,00' in reason for reason in best.reasons), best.reasons


# ── a debit that came back ──────────────────────────────────────────────────

@pytest.mark.parametrize('purpose', ['Miete Januar', 'Miete'])
def test_what_came_back_is_the_last_one_that_was_collected(flat, purpose):
    """The rent is collected at the end of its month, always with the same words. What comes back on 30 April is that of April:
    not of January, and not of May, which will be paid as well. Then it is collected again."""
    for month in ('2025-01', '2025-02', '2025-03'):
        book(flat, paid(flat, f'{month}-28', purpose=purpose)[0], ('MIETE', month, RENT))
    paid(flat, '2025-04-28', purpose=purpose)
    paid(flat, '2025-04-30', purpose=f'Ruecklastschrift {purpose}', cents=-RENT)
    paid(flat, '2025-05-06', '2025-05-28', purpose=purpose)
    assert planned(flat) == [('2025-04', True), ('2025-04', True), ('2025-04', True), ('2025-05', True)]


def test_a_rent_that_comes_again_after_it_came_back(flat):
    """It comes on the 25th, when others pay for the next month. Nothing is booked."""
    paid(flat, '2025-01-02', '2025-02-03')
    paid(flat, '2025-03-18', purpose='Miete Maerz')
    back = paid(flat, '2025-03-20', purpose='Ruecklastschrift Miete Maerz', cents=-RENT)[0]
    again = paid(flat, '2025-03-25')[0]
    found = planned(flat)
    assert found == [('2025-01', True), ('2025-02', True), ('2025-03', True), ('2025-03', True), ('2025-03', False)]
    ctx = suggest.Context(flat[0])                                  # the list, the newest first, says the same
    assert [suggest.suggest(flat[0], row, ctx)[0].safe for row in (again, back)] == [False, True]


@pytest.mark.parametrize('purpose', ['Ruecklastschrift Miete und Kaution', 'Miete und Kaution', 'Kern'])
def test_the_month_is_open_again_whatever_the_words_of_what_goes_back(flat, purpose):
    """It was read as a deposit that is paid back, or as the result of a statement. So March looked paid, and what came on 27 March
    was safe for April."""
    for month in ('2025-01', '2025-02', '2025-03'):
        book(flat, paid(flat, f'{month}-03', purpose='Miete und Kaution')[0], ('MIETE', month, RENT))
    paid(flat, '2025-03-07', purpose=purpose, cents=-RENT)
    paid(flat, '2025-03-27')
    (back, _), (_, again) = planned(flat)
    assert back == '2025-03' and not again


def test_one_of_two_that_came_on_one_day_came_back(flat):
    """February and March, each with a transfer of its own. Nobody knows which of them it was, unless its text says so."""
    book(flat, paid(flat, '2025-01-02')[0], ('MIETE', '2025-01', RENT))
    for month in ('2025-02', '2025-03'):
        book(flat, paid(flat, '2025-02-03', purpose=f'Miete {month[5:]}/2025')[0], ('MIETE', month, RENT))
    silent, telling = (paid(flat, '2025-02-05', purpose=f'Ruecklastschrift{words}', cents=-RENT)[0] for words in ('', ' Miete 02/2025'))
    assert not suggest.suggest(flat[0], silent)[0].safe
    flat[0].execute('DELETE FROM BankTransactions WHERE ID = ?', (silent['ID'],))
    best = suggest.suggest(flat[0], telling)[0]
    assert said(flat, best) == [('MIETE', flat[1]['ida'], '2025-02', -RENT)] and best.safe, best.reasons


def test_what_came_back_was_collected_before_the_bank_movements_begin(flat):
    """In February 450 are taken back, and nobody sees here when they came in. February lacks one rent all the same, not two."""
    book(flat, paid(flat, '2025-01-02')[0], ('MIETE', '2025-01', RENT))
    book(flat, paid(flat, '2025-02-05', purpose='Ruecklastschrift', cents=-RENT)[0], ('MIETE', '2025-02', -RENT))
    best = suggest.suggest(flat[0], paid(flat, '2025-02-08')[0])[0]
    assert said(flat, best) == [('MIETE', flat[1]['ida'], '2025-02', RENT)] and best.safe, best.reasons


def test_a_rent_that_came_back_is_open_even_in_an_older_lease(flat):
    """Of the time before the bank movements nobody knows what was paid. But the rent of January came and went back, so what
    comes on 28 January may be for it, although they pay in the first days of a month later on."""
    db, ids = flat
    unit = other_flat(flat)
    account = make_iban('DE', '555555550000000038')
    emil = person(flat, 'Emil', 'Vogt', account)
    ids['ida'] = let(db, unit, [emil], '2024-03-01', None, 60000)                                   # so that book() books to this one
    for day, month, cents in (('2025-01-21', '2025-01', 60000), ('2025-01-23', '2025-01', -60000), ('2025-03-05', '2025-03', 60000),
                              ('2025-04-04', '2025-04', 60000), ('2025-05-05', '2025-05', 60000)):
        book(flat, pay(flat, day, cents, 'Emil Vogt', account, 'Miete'), ('MIETE', month, cents))
    best = suggest.suggest(db, pay(flat, '2025-01-28', 60000, 'Emil Vogt', account, 'Miete'))[0]
    assert not best.safe and any('01/2025' in text and '02/2025' in text for text in best.reasons), best.reasons


# ── two households of one name ───────────────────────────────────────────────

def test_two_households_of_one_name_are_worked_out_together(flat):
    """Ida Kern and Ole Kern pay the same rent, both from an account in another name, and write "Miete Kern". Which of the two
    it is has to be seen by the user. But the list and the pages of both say the same, and each payment is on one page."""
    db, ids = flat
    unit = other_flat(flat)
    ole = person(flat, 'Ole', 'Kern')
    ids['ole'] = let(db, unit, [ole], '2025-01-01', None, RENT)
    accounts = {'Vogt': make_iban('DE', '555555550000000035'), 'Brandt': make_iban('DE', '555555550000000036')}
    rows = [pay(flat, f'2025-{month:02d}-0{day}', RENT, name, accounts[name], 'Miete Kern')
            for month in (1, 2, 3) for day, name in ((2, 'Vogt'), (4, 'Brandt'))]
    ctx = suggest.Context(db)
    pages = {who: {tx['ID']: said(flat, best) for tx, best in suggest.plan(db, ids[who], ctx)[0]} for who in ('ole', 'ida')}
    assert sorted([*pages['ole'], *pages['ida']]) == [row['ID'] for row in rows]
    assert [len(pages[who]) for who in ('ole', 'ida')] == [3, 3]
    for order in (rows, rows[::-1]):
        ctx = suggest.Context(db)
        for row in order:
            best = suggest.suggest(db, row, ctx)[0]
            assert said(flat, best) == {**pages['ole'], **pages['ida']}[row['ID']] and not best.safe


@pytest.mark.parametrize('payer, safe', [('Petra Brandt', True), ('Ida Brandt', False), ('Emil Brandt', True)])
def test_a_payer_who_has_the_first_name_of_another_tenant(flat, payer, safe):
    """Emil Vogt was called Brandt, and that is noted. So was Ida Kern, and nobody has noted it. Petra may be his mother."""
    db, ids = flat
    unit = other_flat(flat)
    emil = contacts.save(db, None, {'ContactType': 'Person', 'FirstName': 'Emil', 'LastName': 'Vogt', 'MatchText': 'Brandt'}, [])
    ids['emil'] = let(db, unit, [emil], '2025-01-01', None, RENT)
    best = suggest.suggest(db, pay(flat, '2025-01-02', RENT, payer, make_iban('DE', '555555550000000039'), 'Miete'))[0]
    assert said(flat, best) == [('MIETE', ids['emil'], '2025-01', RENT)] and best.safe == safe, best.reasons


@pytest.mark.parametrize('off', [('MIETE',), ('MIETE', 'KALTMIETE'), ('KAUTION',), ('BK_ABRECHNUNG',)])
def test_a_stock_that_has_switched_cost_types_off(flat, garage, off):
    """There is no line to propose then. The page has to come all the same."""
    db, ids = flat
    book(flat, paid(flat, '2025-01-02')[0], ('MIETE', '2025-01', RENT))
    db.execute(f"UPDATE CostTypes SET IsActive = 0 WHERE Code IN ({', '.join('?' for _ in off)})", off)
    gone = {row['ID'] for row in db.q('SELECT ID FROM CostTypes WHERE IsActive = 0')}
    rows = [paid(flat, f'2025-02-{day:02d}', purpose=purpose, cents=cents)[0]
            for day, purpose in enumerate(('Miete', 'Miete und Kaution', 'Kaution', 'Miete und Mietschuld', 'Miete und Nachzahlung Nebenkosten',
                                           'Ruecklastschrift Miete', ''), 1)
            for cents in (RENT, RENT + GARAGE, RENT + PART, 2 * RENT, 90000, -RENT)]
    found = [best for lease in ('ida', 'garage') for _, best in suggest.plan(db, ids[lease])[0]]
    found += [way for row in rows for way in suggest.suggest(db, row)]
    assert found and not any(entry['CostTypeID'] in gone for way in found for entry in way.lines)


def test_a_sum_that_was_more_than_the_rent_until_it_was_raised(flat, garage):
    """The flat and the garage are 510 together, as every month. From April on the rent of the flat alone is 510: have they
    given up the garage, or not noticed?"""
    db, ids = flat
    raise_rent(flat, '2025-04', RENT + GARAGE)
    rows = paid(flat, '2025-01-02', '2025-02-03', '2025-03-03', '2025-04-02', '2025-05-02', purpose='Miete Kern', cents=RENT + GARAGE)
    assert [len(best.lines) for _, best in suggest.plan(db, ids['ida'])[0]] == [2, 2, 2, 1, 1]
    assert planned(flat)[-2:] == [('2025-04', False), ('2025-05', False)]
    cost = db.val("SELECT ID FROM CostTypes WHERE Code = 'MIETE'")
    for row in rows[:3]:
        month = row['BookingDate'][:7]
        banking.book(db, row['ID'], [{'AmountCents': cents, 'CostTypeID': cost, 'LeaseID': ids[lease], 'PeriodFrom': f'{month}-01',
                                      'PeriodTo': f'{month}-28'} for lease, cents in (('ida', RENT), ('garage', GARAGE))])
    best = suggest.suggest(db, rows[3])[0]
    assert not best.safe and any('03.03.2025' in reason for reason in best.reasons), best.reasons
    book(flat, rows[3], ('MIETE', '2025-04', RENT + GARAGE))                        # somebody has looked
    assert planned(flat) == [('2025-05', True)]


def test_a_sum_that_was_the_rent_and_a_debt_until_the_rent_was_raised(flat):
    """450 and 80 of the debt of February. From May on 530 is the rent."""
    raise_rent(flat, '2025-05', RENT + PART)
    book(flat, paid(flat, '2025-01-02')[0], ('MIETE', '2025-01', RENT))
    paid(flat, '2025-03-03', '2025-04-02', purpose='Miete und 80 Euro Mietschulden', cents=RENT + PART)
    row = paid(flat, '2025-05-02', purpose='Miete Mai', cents=RENT + PART)[0]
    assert planned(flat)[-1] == ('2025-05', False)
    assert not suggest.suggest(flat[0], row)[0].safe                                # the list says the same


@pytest.mark.parametrize('until', [None, '2024-02-29'])
def test_an_office_that_pays_for_two_tenants_of_one_name(flat, until):
    """It has paid for Ida Kern before, and what is open of her rent is just the sum that comes for Ole Kern. The purpose
    names him, and that decides, even if he has moved out long ago."""
    db, ids = flat
    unit = other_flat(flat)
    ole = person(flat, 'Ole', 'Kern')
    ids['ole'] = let(db, unit, [ole], '2024-01-01', until, 52000)
    for month in ('2025-01', '2025-02'):
        book(flat, office(flat, month), ('MIETE', month, 20000))
    best = suggest.suggest(db, pay(flat, '2025-02-01', RENT - 20000, 'Jobcenter Musterland', OFFICE, 'KdU 02/2025 Kern, Ole'))[0]
    assert not best.safe, best.reasons
    if not until:
        assert said(flat, best) == [('MIETE', ids['ole'], '2025-02', RENT - 20000)], best.reasons


@pytest.mark.parametrize('purpose', ['Miete und Kaution', 'Miete, Rate Kaution'])
def test_the_last_part_of_the_deposit_or_the_garage(flat, garage, purpose):
    """140 of the deposit are open. They came with the rent - or an instalment of 80 did, and the 60 of the garage."""
    db, ids = flat
    book(flat, paid(flat, '2025-01-02', purpose='Kaution', cents=90000 - PART - GARAGE)[0], ('KAUTION', None, 90000 - PART - GARAGE))
    tx = paid(flat, '2025-01-03', purpose=purpose, cents=RENT + PART + GARAGE)[0]
    assert not suggest.suggest(db, tx)[0].safe
    book((db, {**ids, 'ida': ids['garage']}), paid(flat, '2025-01-02', purpose='Garage', cents=GARAGE)[0], ('MIETE', '2025-01', GARAGE))
    best = suggest.suggest(db, tx)[0]
    assert said(flat, best) == [('MIETE', ids['ida'], '2025-01', RENT), ('KAUTION', ids['ida'], None, PART + GARAGE)] and best.safe, best.reasons


@pytest.mark.parametrize('purpose, safe', [('Nachzahlung Miete Februar', False), ('Mietschuld 02/2025', False), ('Miete Februar', True),
                                           ('Nachzahlung Garagenmiete Februar', True)])
def test_a_part_of_the_rent_that_is_as_high_as_the_garage(flat, garage, purpose, safe):
    """Nothing came in February, neither for the flat nor for the garage."""
    db, ids = flat
    both = [paid(flat, f'2025-{month}-03', purpose=f'Miete {month}/2025', cents=RENT + GARAGE)[0]['ID'] for month in ('01', '03')]
    assert suggest.book_safe(db, both)['Booked'] == 2
    best = suggest.suggest(db, paid(flat, '2025-03-20', purpose=purpose, cents=GARAGE)[0])[0]
    assert said(flat, best) == [('MIETE', ids['garage'], '2025-02', GARAGE)] and best.safe == safe, best.reasons


def test_the_garage_or_a_month_that_is_paid_only_by_a_guess(flat, garage):
    """The rent of February came with the word for the result of a statement. So it may be open, and what follows a part of it."""
    db, ids = flat
    both = [paid(flat, f'2025-{month}-03', purpose=f'Miete {month}/2025', cents=RENT + GARAGE)[0]['ID'] for month in ('01', '03')]
    assert suggest.book_safe(db, both)['Booked'] == 2
    paid(flat, '2025-03-14', purpose='Miete Nachzahlung')
    last = paid(flat, '2025-03-20', purpose='Nachzahlung Miete Februar', cents=GARAGE)[0]
    before, best = [found for _, found in suggest.plan(db, ids['ida'])[0]]
    assert said(flat, before) == [('MIETE', ids['ida'], '2025-02', RENT)] and not before.safe
    assert said(flat, best) == [('MIETE', ids['garage'], '2025-02', GARAGE)] and not best.safe, best.reasons
    assert said(flat, suggest.suggest(db, last)[0]) == said(flat, best)


def test_a_standing_order_for_the_rest_of_the_rent_that_is_as_high_as_the_garage(flat, garage):
    """An office pays 390, she the other 60 at the end of the month, always with the words "Miete Januar", and 60 for the garage."""
    db, ids = flat
    first = paid(flat, '2025-01-27', purpose='Garage', cents=GARAGE)[0]
    book((db, {**ids, 'ida': ids['garage']}), first, ('MIETE', '2025-01', GARAGE))
    rows = paid(flat, '2025-01-27', '2025-02-26', '2025-03-28', purpose='Miete Januar', cents=GARAGE)
    best = suggest.suggest(db, rows[0])[0]
    assert not best.safe, (said(flat, best), best.reasons)


@pytest.mark.parametrize('purpose', ['Miete Garage', 'Stellplatz Januar', 'Tiefgaragenplatz Kern'])
def test_a_garage_that_is_named(flat, garage, purpose):
    """What is missing of the rent of the flat is as much as the garage costs."""
    db, ids = flat
    book(flat, paid(flat, '2025-01-02', cents=RENT - GARAGE)[0], ('MIETE', '2025-01', RENT - GARAGE))
    best = suggest.suggest(db, paid(flat, '2025-01-03', purpose=purpose, cents=GARAGE)[0])[0]
    assert said(flat, best) == [('MIETE', ids['garage'], '2025-01', GARAGE)], best.reasons
