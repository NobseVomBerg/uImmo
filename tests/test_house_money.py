# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Money for an association of flat owners: what it is taken for, and what a correction teaches.

The "Hausgeld" of a flat is paid to a manager every month, and the bank statement often says neither "Hausgeld" nor "Wohngeld".
The name says "Hausverwaltung". Taken for administration once and confirmed with one click, the rest of the year followed.
How to put many of them right in one go: ``test_several_at_once.py``.
"""
import pytest

from uimmo import banking, properties, suggest
from uimmo.util import make_iban

MANAGER, ACCOUNT = 'Hausverwaltung Lindental GmbH', make_iban('DE', '500105170004711001')
ADMIN, HOUSE_MONEY, RESERVE = 'Verwaltungskosten', 'Hausgeld (WEG)', 'Erhaltungsrücklage (WEG)'
# somebody whose name and purpose say nothing, and what that is taken for wrongly, rightly and now and then
SERVICE, WRONG, RIGHT, SELDOM = 'Holm Dienste GmbH', 'Gartenpflege', 'Gebäudereinigung', 'Hauswart'


class Stock:
    """A flat in a house of several owners, and the account it is paid from. ``payee``: who is paid, if nothing else is said."""

    def __init__(self, db, kind: str = 'Condominium', payee: str = MANAGER):
        self.db, self.days, self.payee = db, 0, payee
        self.house = properties.save(db, None, {
            'OwnershipType': kind, 'ObjectType': 'Building', 'Abbreviation': 'Birke12', 'Street': 'Birkenweg 12', 'PostalCode': '54321',
            'City': 'Beispielstadt', 'Country': 'Deutschland', 'LandArea': 900.0, 'LivingArea': 600.0, 'ShareTotal': 1000, 'IsActive': 1})
        self.flat = properties.save(db, None, {
            'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': self.house, 'Abbreviation': 'Birke12-WE2', 'Name': 'Wohnung 2',
            'LivingArea': 60.0, 'Share': 100, 'IsActive': 1})
        self.account = db.insert('BankAccounts', {'Name': 'Mietenkonto'})

    def paid(self, purpose: str = 'Beitrag Whg 2', name: str = None, cents: int = -28000, iban: str = ACCOUNT, day: str = None) -> int:
        year, month = divmod(self.days, 12)                     # one each month from January 2025 on
        self.days += 1
        return self.db.insert('BankTransactions', {
            'BankAccountID': self.account, 'BookingDate': day or f'{2025 + year}-{month + 1:02d}-03', 'AmountCents': cents,
            'CounterpartyName': self.payee if name is None else name, 'CounterpartyIBAN': iban, 'Purpose': purpose,
            'DedupKey': f'k{self.days}', 'Status': 'open'})

    def cost(self, name: str) -> int:
        return self.db.val('SELECT ID FROM CostTypes WHERE Name = ?', (name,))

    def offers(self, tx: int) -> list:
        """``[(cost type, sure)]``, the best first."""
        names = {row['ID']: row['Name'] for row in self.db.q('SELECT ID, Name FROM CostTypes')}
        return [(names[way.lines[0]['CostTypeID']], way.safe) for way in suggest.suggest(self.db, self.db.get('BankTransactions', tx))]

    def book(self, tx: int, name: str, learn: bool = True, property_id: int = None) -> None:
        amount = self.db.get('BankTransactions', tx)['AmountCents']
        banking.book(self.db, tx, [{'AmountCents': amount, 'CostTypeID': self.cost(name), 'PropertyID': property_id or self.flat}], learn=learn)

    def booked(self) -> list:
        """The cost types of all bookings in the order of their days."""
        return [row['Name'] for row in self.db.q('SELECT c.Name FROM Bookings b JOIN CostTypes c ON c.ID = b.CostTypeID ORDER BY b.BookingDate, b.ID')]

    def rules(self) -> list:
        return [tuple(row) for row in self.db.q('SELECT c.Name, r.HitCount FROM BookingRules r JOIN CostTypes c ON c.ID = r.CostTypeID ORDER BY r.ID')]

    def wrong_year(self, count: int = 8) -> list:
        """One payment confirmed as the wrong kind, all others booked "safely" after it."""
        paid = [self.paid() for _ in range(count)]
        self.book(paid[0], WRONG)
        assert suggest.book_safe(self.db, paid)['Booked'] == count - 1
        assert self.booked() == [WRONG] * count
        return paid


@pytest.fixture
def stock(db):
    return Stock(db)


@pytest.fixture
def service(db):
    return Stock(db, payee=SERVICE)


# ── what it is taken for ─────────────────────────────────────────────────────

@pytest.mark.parametrize('purpose, name', [
    ('WEG Birkenweg 12 Whg 2', MANAGER), ('WEG-Geld Januar', MANAGER), ('monatlicher Beitrag Whg 2', MANAGER), ('Vorauszahlung Whg 2', MANAGER),
    ('Sonderumlage Dach', MANAGER), ('', MANAGER), ('Whg 2 Januar', 'Lindental Immobilienverwaltung'),
    ('Whg 2 Januar', 'WEG Birkenweg 12'), ('Whg 2 Januar', 'WEG Birkenweg 12 c/o Hausverwaltung Lindental'), ('Januar', 'Birkenweg 12 WEG'),
    ('Whg 2', 'Eigentümergemeinschaft Birkenweg 12'), ('Whg 2', 'Whg.-Eigentümergem. Birkenweg 12'), ('Whg 2', 'Wohnungseigentümer Birkenweg'),
    ('Beitrag WEG Birkenweg Januar', 'Lindental GmbH'), ('BEITRAG WEG BIRKENWEG JANUAR', 'LINDENTAL GMBH'), ('01/2025', 'BIRKENWEG 12A WEG'),
    ('Beitrag W.E.G. Lindenhof', 'Lindental GmbH'), ('Nachzahlung Abrechnung 2024', 'WEG Birkenweg 12'), ('Hausgeld Januar', MANAGER),
    ('Wohngeld 01/2025', 'Lindental GmbH'), ('Hausgeld Hausverwaltung Lindental Whg 2', MANAGER),
    ('Hausgeld mit Heizkosten und Rücklage Whg 2', MANAGER)])
def test_money_for_the_association_is_house_money(stock, purpose, name):
    found = stock.offers(stock.paid(purpose, name))
    assert found and found[0] == (HOUSE_MONEY, False), 'the first thing proposed, and nothing to book without a look'


@pytest.mark.parametrize('purpose, name, first', [
    ('Verwaltergebühr Sondereigentum 2025', MANAGER, ADMIN), ('Mietverwaltung 1. Quartal', MANAGER, ADMIN),
    ('Steuerberater 2024', 'Kanzlei Holm', ADMIN), ('Honorar 2024', 'Steuerberater Holm', ADMIN), ('Erhaltungsrücklage Whg 2', MANAGER, RESERVE),
    ('Grundsteuer 2025', 'Stadt Beispielstadt', 'Grundsteuer'), ('Reparatur Heizkörper', MANAGER, 'Instandhaltung / Reparatur')])
def test_what_the_purpose_says_comes_first(stock, purpose, name, first):
    assert stock.offers(stock.paid(purpose, name))[0] == (first, False)


@pytest.mark.parametrize('purpose, name', [
    ('Rechnung 471 Neuer Weg 7', 'Lindental GmbH'), ('Grüner Weg 12 Lieferung', 'Schreinerei Holm'), ('Am Weg', 'Holm'), ('Wegner Auftrag 12', 'Holm'),
    ('GRUENER WEG 12 LIEFERUNG', 'HOLM'), ('KONRAD-ADENAUER-WEG WHG 3', 'HOLM'), ('SEPA Auftrag AM WEG 3', 'Holm'), ('Unterwegs GmbH', 'Holm'),
    ('Rechnung 12', 'Holm & Sohn'), ('Rechnung 4711 WEG Birkenweg 12', 'Schreinerei Holm'), ('Az. 12/345', 'Stadtverwaltung Beispielstadt')])
def test_a_street_is_no_association(stock, purpose, name):
    assert HOUSE_MONEY not in [kind for kind, _ in stock.offers(stock.paid(purpose, name))]


def test_it_is_paid_for_the_flat_and_not_for_the_house(stock):
    def place(tx: int):
        return suggest.suggest(stock.db, stock.db.get('BankTransactions', tx))[0].lines[0]['PropertyID']
    assert place(stock.paid('Birkenweg 12 Januar')) == place(stock.paid('Januar')) == stock.flat
    properties.save(stock.db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': stock.house, 'Abbreviation': 'Birke12-WE5',
                                     'Name': 'Wohnung 5', 'LivingArea': 60.0, 'Share': 100, 'IsActive': 1})
    assert place(stock.paid('Birkenweg 12 Whg 2')) == place(stock.paid('Beitrag Whg 2')) == stock.flat
    assert place(stock.paid('Januar')) == stock.house, 'one of two: nobody knows which'
    properties.save(stock.db, None, {
        'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Eiche3', 'Street': 'Eichenallee 3', 'PostalCode': '54321',
        'City': 'Beispielstadt', 'Country': 'Deutschland', 'LandArea': 900.0, 'LivingArea': 600.0, 'IsActive': 1})
    assert place(stock.paid('Beitrag Whg 2')) == stock.flat, "no money for an association goes to a house of one's own"


def test_two_flats_with_one_manager_stay_apart(stock):
    """The purpose names the flat and not the house, as standing orders do. There is only one house it can be in."""
    other = properties.save(stock.db, None, {'OwnershipType': 'Unit', 'ObjectType': 'Apartment', 'ParentID': stock.house, 'Abbreviation': 'Birke12-WE5',
                                             'Name': 'Wohnung 5', 'LivingArea': 60.0, 'Share': 100, 'IsActive': 1})
    for flat, purpose in ((stock.flat, 'Beitrag Whg 2'), (other, 'Beitrag Whg 5')):
        stock.book(stock.paid(purpose), HOUSE_MONEY, property_id=flat)
    for flat, purpose in ((stock.flat, 'Beitrag Whg 2'), (other, 'Beitrag Whg 5')):
        best = suggest.suggest(stock.db, stock.db.get('BankTransactions', stock.paid(purpose)))[0]
        assert best.safe and best.lines[0]['PropertyID'] == flat
    assert not stock.offers(stock.paid('Beitrag'))[0][1], 'neither of them is named'
    properties.save(stock.db, None, {
        'OwnershipType': 'Condominium', 'ObjectType': 'Building', 'Abbreviation': 'Ulme4', 'Street': 'Ulmenring 4', 'PostalCode': '54321',
        'City': 'Beispielstadt', 'Country': 'Deutschland', 'LandArea': 900.0, 'LivingArea': 600.0, 'ShareTotal': 1000, 'IsActive': 1})
    assert not stock.offers(stock.paid('Beitrag Whg 2', iban=make_iban('DE', '500105170004711009')))[0][1], 'the other house may have a flat 2 as well'
    assert stock.offers(stock.paid('Beitrag Whg 2'))[0][1], 'but this manager was paid for the one that is known'


def test_who_writes_house_money_is_believed_though_the_manager_was_paid_for_administration(stock):
    stock.book(stock.paid('Honorar'), ADMIN)
    assert stock.offers(stock.paid('Hausgeld Hausverwaltung Lindental'))[0] == (ADMIN, False)
    assert stock.offers(stock.paid('Honorar der Hausverwaltung'))[0] == (ADMIN, True)


def test_the_other_reading_is_the_second_choice(stock):
    assert stock.offers(stock.paid('Januar')) == [(HOUSE_MONEY, False), (ADMIN, False)]


def test_without_such_a_house_a_manager_is_administration(db):
    """Who lets houses of their own pays a manager for the work."""
    stock = Stock(db, 'Sole')
    assert stock.offers(stock.paid('Januar')) == [(ADMIN, False)]


def test_the_house_a_payment_names_decides(stock):
    """One manager for a flat in a house of several owners and for a house of one's own."""
    properties.save(stock.db, None, {
        'OwnershipType': 'Sole', 'ObjectType': 'Building', 'Abbreviation': 'Eiche3', 'Street': 'Eichenallee 3', 'PostalCode': '54321',
        'City': 'Beispielstadt', 'Country': 'Deutschland', 'LandArea': 900.0, 'LivingArea': 600.0, 'IsActive': 1})
    assert stock.offers(stock.paid('Eichenallee 3 Januar')) == [(ADMIN, False)]
    assert stock.offers(stock.paid('Birkenweg 12 Januar'))[0] == (HOUSE_MONEY, False) == stock.offers(stock.paid('Januar'))[0]


def test_what_the_association_pays_back_is_house_money_too(stock):
    assert stock.offers(stock.paid('Guthaben 2024 Whg 2', 'WEG Birkenweg 12', 12300))[0] == (HOUSE_MONEY, False)
    assert HOUSE_MONEY not in dict(stock.offers(stock.paid('Whg 2', 'WEG Birkenweg 12', 12300))), 'money coming in is not a cost by itself'


@pytest.mark.parametrize('purpose, name', [('WEG Birkenweg 12 Whg 2', MANAGER), ('Beitrag Whg 2', MANAGER), ('Januar', 'WEG Birkenweg 12')])
def test_what_was_learned_before_the_app_knew_better_is_not_sure(stock, purpose, name):
    """It was the only proposal then, one click confirmed it and the next one booked a year that way."""
    for _ in range(8):
        stock.book(stock.paid(purpose, name), ADMIN)
    following = stock.paid(purpose, name)
    assert stock.offers(following)[:2] == [(ADMIN, False), (HOUSE_MONEY, False)] and suggest.book_safe(stock.db, [following])['Booked'] == 0
    assert stock.offers(stock.paid('Verwaltergebühr Birkenweg 12', name))[0] == (ADMIN, True)
    stock.db.execute('UPDATE BookingRules SET IsLearned = 0')
    assert stock.offers(following)[0] == (ADMIN, True), 'a rule written by hand says so on purpose'


def test_confirmed_once_the_rest_of_the_year_follows(stock):
    first, *others = [stock.paid() for _ in range(6)]
    stock.book(first, stock.offers(first)[0][0])
    assert stock.offers(others[0])[0] == (HOUSE_MONEY, True)
    assert suggest.book_safe(stock.db, others) == {'Booked': 5, 'Skipped': 0, 'Kinds': {HOUSE_MONEY: 5}} and set(stock.booked()) == {HOUSE_MONEY}


# ── a booking that is put right ──────────────────────────────────────────────

def test_what_was_corrected_is_not_sure_any_more(service):
    """Eight confirmations by the machine do not outweigh one correction by hand."""
    paid, later = service.wrong_year(), service.paid()
    assert service.offers(later)[0] == (WRONG, True)
    service.book(paid[3], RIGHT)
    assert service.offers(later)[:2] == [(RIGHT, False), (WRONG, False)], 'the corrected one first, and a look at the rest'
    assert suggest.book_safe(service.db, [later])['Booked'] == 0


def test_with_the_last_one_corrected_the_mistake_is_forgotten(service):
    paid = service.wrong_year(3)
    for tx in paid:
        service.book(tx, RIGHT)
    assert service.rules() == [(RIGHT, 3)] and service.offers(service.paid())[0] == (RIGHT, True)


def test_an_exception_that_is_not_to_be_remembered_changes_no_rule(service):
    paid = service.wrong_year(3)
    before = service.rules()
    service.book(paid[1], SELDOM, learn=False)
    assert service.rules() == before


def test_the_same_kind_again_is_no_correction(service):
    paid = service.wrong_year(3)
    service.book(paid[1], WRONG)
    assert service.rules() == [(WRONG, 4)]


def test_what_is_taken_back_is_not_booked_the_same_way_again(service):
    """Undone by hand, and "book all safe ones" must not bring it back."""
    paid = service.wrong_year(4)
    banking.unbook(service.db, paid[1])
    assert service.offers(paid[1])[0] == (WRONG, False) and suggest.book_safe(service.db, [paid[1]])['Booked'] == 0
    service.book(paid[1], WRONG)
    assert service.offers(service.paid())[0] == (WRONG, True), 'confirmed again, it counts again'


def test_only_a_person_restores_the_trust_in_a_rule(service):
    """A payment that names the kind is booked by the machine; for those that say nothing this confirms nothing."""
    paid = service.wrong_year(8)
    service.book(paid[0], RIGHT)
    named, silent = service.paid('Gartenpflege Mai'), service.paid()
    assert suggest.book_safe(service.db, [named, silent]) == {'Booked': 1, 'Skipped': 1, 'Kinds': {WRONG: 1}}
    assert dict(service.rules())[WRONG] == 0


def test_a_rule_that_is_switched_off_stays_off(service):
    """Also when nothing is booked its way any more and the same is booked once again."""
    tx = service.paid()
    service.book(tx, WRONG)
    service.db.execute('UPDATE BookingRules SET IsActive = 0')
    banking.unbook(service.db, tx)
    service.book(tx, WRONG)
    assert service.db.val('SELECT COUNT(*) FROM BookingRules') == 1 and service.offers(service.paid()) == []


def test_two_kinds_from_one_account_stay_apart_by_their_purpose(service):
    """The works bill water and electricity. Correcting one of them is no reason to doubt what the purpose says clearly."""
    works, iban = 'Stadtwerke Beispielstadt', make_iban('DE', '500105170004711002')
    water, power = (service.paid(f'{what} Januar', works, -5000, iban) for what in ('Wasser', 'Strom'))
    service.book(water, 'Wasserversorgung')
    service.book(power, 'Wasserversorgung')
    service.book(power, 'Beleuchtung / Allgemeinstrom')
    assert service.offers(service.paid('Wasser Februar', works, -5000, iban))[0] == ('Wasserversorgung', True)
    assert service.offers(service.paid('Strom Februar', works, -5000, iban))[0] == ('Beleuchtung / Allgemeinstrom', True)
    assert not service.offers(service.paid('Februar', works, -5000, iban))[0][1]


def test_a_correction_of_the_object_settles_when_it_is_confirmed(stock):
    """Booked to the house, meant was the flat."""
    paid = [stock.paid('Januar') for _ in range(7)]
    for tx in paid[:4]:
        stock.book(tx, HOUSE_MONEY, property_id=stock.house)
    stock.book(paid[0], HOUSE_MONEY, property_id=stock.flat)
    assert not stock.offers(paid[6])[0][1]
    for tx in paid[1:3]:
        stock.book(tx, HOUSE_MONEY, property_id=stock.flat)
    assert not stock.offers(paid[6])[0][1], 'one of them still says the house'
    stock.book(paid[3], HOUSE_MONEY, property_id=stock.flat)
    assert stock.offers(paid[6])[0] == (HOUSE_MONEY, True) and stock.rules() == [(HOUSE_MONEY, 4)]


def test_what_is_split_now_was_not_one_kind(service):
    paid = service.wrong_year(3)
    banking.book(service.db, paid[0], [{'AmountCents': -20000, 'CostTypeID': service.cost(RIGHT), 'PropertyID': service.flat},
                                     {'AmountCents': -8000, 'CostTypeID': service.cost(SELDOM), 'PropertyID': service.flat}])
    assert service.rules() == [(WRONG, 0)] and not service.offers(service.paid())[0][1]


def test_a_payment_divided_between_two_years_is_still_that_kind(service):
    paid = service.wrong_year(3)
    line = {'CostTypeID': service.cost(WRONG), 'PropertyID': service.flat, 'AmountCents': -14000}
    banking.book(service.db, paid[0], [{**line, 'PeriodFrom': day} for day in ('2024-12-01', '2025-01-01')])
    assert service.rules() == [(WRONG, 3)] and service.offers(service.paid())[0] == (WRONG, True)


def test_what_is_none_of_our_business_takes_its_rule_along(service):
    paid = service.wrong_year(2)
    banking.ignore(service.db, paid[0])
    assert service.rules() == [(WRONG, 0)]
    banking.ignore(service.db, paid[1])
    assert service.rules() == []


def test_a_rule_nothing_is_booked_by_any_more_does_not_stand_in_the_way(service):
    """Corrected before the app learned from corrections: what counts is how the payments are booked now."""
    service.wrong_year(5)
    service.db.execute('UPDATE Bookings SET CostTypeID = ?', (service.cost(RIGHT),))
    service.book(service.paid(), RIGHT)
    assert dict(service.rules()) == {WRONG: 5, RIGHT: 1} and service.offers(service.paid())[0] == (RIGHT, True)


def test_what_was_learned_outlives_an_import_that_is_read_in_again(service):
    """Water and electricity from one account, told apart by nothing: one of them booked again does not make it the only one."""
    paid = [service.paid('Abschlag') for _ in range(4)]
    service.book(paid[0], 'Wasserversorgung')
    service.book(paid[1], 'Beleuchtung / Allgemeinstrom')
    service.db.execute('DELETE FROM BankTransactions')
    again = [service.paid('Abschlag') for _ in range(4)]
    assert not service.offers(again[0])[0][1]
    service.book(again[0], 'Wasserversorgung')
    assert not service.offers(again[1])[0][1] and len(service.rules()) == 2


@pytest.mark.parametrize('count', [1, 3, 6])
def test_a_few_exceptions_do_not_become_the_rule(stock, count):
    """Twenty payments are booked right, some of them were a special charge and are put right: the next one is no such charge."""
    paid = [stock.paid() for _ in range(20)]
    for tx in paid:
        stock.book(tx, HOUSE_MONEY)
    assert stock.offers(stock.paid())[0] == (HOUSE_MONEY, True)
    for tx in paid[5:5 + count]:
        stock.book(tx, RESERVE)
    following = stock.paid()
    offers = stock.offers(following)[:2]
    assert sorted(offers) == sorted([(HOUSE_MONEY, False), (RESERVE, False)]), 'neither can be sure right after that'
    stock.book(following, HOUSE_MONEY)
    assert stock.offers(stock.paid())[0] == (HOUSE_MONEY, count < 6), 'confirmed once it is the rule again; with six others among 21 one has to look'


def test_a_rule_of_somebody_else_stays(service):
    service.book(service.paid('Strom', 'Stadtwerke', -5000, make_iban('DE', '500105170004711002')), 'Beleuchtung / Allgemeinstrom')
    service.db.execute("INSERT INTO BookingRules (Name, MatchIBAN, Direction, CostTypeID, CreatedAt) VALUES ('von Hand', ?, 'out', ?, '')",
                     (ACCOUNT, service.cost(SELDOM)))
    for tx in (service.paid(), service.paid()):
        service.book(tx, WRONG)
        service.book(tx, RIGHT)
    assert sorted(service.rules()) == sorted([('Beleuchtung / Allgemeinstrom', 1), (SELDOM, 0), (RIGHT, 2)])


def test_a_payer_without_an_account_is_known_by_name(service):
    paid = [service.paid(iban='') for _ in range(3)]
    service.book(paid[0], WRONG)
    service.book(paid[1], WRONG)
    service.book(paid[0], RIGHT)
    assert dict(service.rules()) == {WRONG: 0, RIGHT: 1}
    service.book(paid[1], RIGHT)
    assert service.rules() == [(RIGHT, 2)]
