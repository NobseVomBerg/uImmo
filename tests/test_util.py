# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Tests for uimmo.util: dates, IBANs, text comparison and file name parts."""
import datetime

import pytest

from uimmo import util

D = datetime.date

IBAN = util.make_iban('DE', '100000000123456789')
IBAN_B = util.make_iban('DE', '200000000987654321')


# -- parse_date -------------------------------------------------------------

@pytest.mark.parametrize('text, iso', [
    ('2025-03-31', '2025-03-31'),
    ('31.03.2025', '2025-03-31'),
    ('31.3.25', '2025-03-31'),
    ('1.1.2000', '2000-01-01'),
    ('31. März 2025', '2025-03-31'),
    ('31 Maerz 2025', '2025-03-31'),
    ('5. mai 2024', '2024-05-05'),
    ('1 Dezember 2024', '2024-12-01'),
    ('  31.03.2025  ', '2025-03-31'),
    ('29.02.2024', '2024-02-29'),
    ('31.12.49', '2049-12-31'),
    ('01.01.00', '2000-01-01'),
])
def test_parse_date_formats(text, iso):
    """Every supported way of writing a date gives ISO text."""
    assert util.parse_date(text) == iso


@pytest.mark.parametrize('text', [
    '', None, 'gestern', '31.04.2025', '30.02.2025', '29.02.2025', '2025-02-30', '2025-13-01', '32.01.2025', '0.1.2025',
    '2025-3-31', '31.03.2025 und mehr', '31. Smarch 2025', '31. März 25', '1949-12-31', '2101-01-01', '31.12.1949',
    '01.01.2101',
])
def test_parse_date_rejects_invalid_text(text):
    """Impossible days, unknown months, extra text and years out of range give None."""
    assert util.parse_date(text) is None


def test_parse_date_year_limits_are_inclusive():
    """1950 and 2100 are still allowed."""
    assert util.parse_date('1950-01-01') == '1950-01-01'
    assert util.parse_date('2100-12-31') == '2100-12-31'
    assert util.parse_date('01.01.1950') == '1950-01-01'
    assert util.parse_date('31.12.2100') == '2100-12-31'


def test_parse_date_takes_date_objects():
    """Dates and datetimes are returned as ISO text."""
    assert util.parse_date(D(2025, 3, 31)) == '2025-03-31'
    assert util.parse_date(datetime.datetime(2025, 3, 31, 23, 59)) == '2025-03-31'


def test_to_date():
    """to_date reads ISO text only and passes dates through."""
    assert util.to_date('2025-03-31') == D(2025, 3, 31)
    assert util.to_date('31.03.2025') is None
    assert util.to_date('2025-02-30') is None
    assert util.to_date(None) is None
    assert util.to_date(D(2025, 1, 2)) == D(2025, 1, 2)
    assert util.to_date(datetime.datetime(2025, 1, 2, 5)) == D(2025, 1, 2)


def test_fmt_date():
    """fmt_date writes day.month.year and gives empty text for junk."""
    assert util.fmt_date('2025-03-31') == '31.03.2025'
    assert util.fmt_date(D(2025, 1, 5)) == '05.01.2025'
    assert util.fmt_date(None) == ''
    assert util.fmt_date('junk') == ''


def test_days_inclusive():
    """Both end days count; a reversed range is 0."""
    assert util.days_inclusive('2025-01-01', '2025-01-01') == 1
    assert util.days_inclusive('2025-01-01', '2025-01-31') == 31
    assert util.days_inclusive('2024-01-01', '2024-12-31') == 366
    assert util.days_inclusive('2025-01-01', '2025-12-31') == 365
    assert util.days_inclusive('2025-02-01', '2025-01-01') == 0
    assert util.days_inclusive(D(2025, 1, 1), D(2025, 1, 2)) == 2


def test_overlap_of_closed_ranges():
    """Overlapping ranges give the shared days, touching on one day counts."""
    assert util.overlap('2025-01-01', '2025-06-30', '2025-04-01', '2025-12-31') == (D(2025, 4, 1), D(2025, 6, 30))
    assert util.overlap('2025-01-01', '2025-01-31', '2025-01-31', '2025-02-28') == (D(2025, 1, 31), D(2025, 1, 31))
    assert util.overlap('2025-01-01', '2025-12-31', '2025-03-01', '2025-03-31') == (D(2025, 3, 1), D(2025, 3, 31))


def test_overlap_without_shared_days_is_none():
    """Ranges that only follow each other have no overlap."""
    assert util.overlap('2025-01-01', '2025-01-31', '2025-02-01', '2025-02-28') is None


def test_overlap_with_open_end():
    """An open end (None) reaches without limit."""
    assert util.overlap('2025-01-01', None, '2025-03-01', '2025-03-31') == (D(2025, 3, 1), D(2025, 3, 31))
    assert util.overlap('2025-03-01', '2025-03-31', '2025-01-01', None) == (D(2025, 3, 1), D(2025, 3, 31))
    assert util.overlap('2025-01-01', None, '2030-01-01', None) == (D(2030, 1, 1), D(9999, 12, 31))
    assert util.overlap('2025-01-01', None, '2020-01-01', '2024-12-31') is None


def test_month_start_and_end():
    """Month borders including leap years and December."""
    assert util.month_start('2025-03-17') == '2025-03-01'
    assert util.month_end('2025-03-17') == '2025-03-31'
    assert util.month_end('2024-02-10') == '2024-02-29'
    assert util.month_end('2025-02-10') == '2025-02-28'
    assert util.month_end('2024-02-29') == '2024-02-29'
    assert util.month_end('2100-02-01') == '2100-02-28'
    assert util.month_end('2025-12-01') == '2025-12-31'
    assert util.month_end('2025-04-30') == '2025-04-30'
    assert util.month_end('2025-01-31') == '2025-01-31'


def test_add_months_crosses_year_ends():
    """add_months returns the first day of the target month, across years."""
    assert util.add_months('2025-03-17', 0) == '2025-03-01'
    assert util.add_months('2025-03-17', 1) == '2025-04-01'
    assert util.add_months('2024-11-15', 2) == '2025-01-01'
    assert util.add_months('2024-12-31', 1) == '2025-01-01'
    assert util.add_months('2024-11-15', 14) == '2026-01-01'
    assert util.add_months('2025-01-31', -1) == '2024-12-01'
    assert util.add_months('2025-01-01', -12) == '2024-01-01'
    assert util.add_months('2025-01-01', -13) == '2023-12-01'


# -- IBAN -------------------------------------------------------------------

def test_make_iban_is_valid_with_correct_shape():
    """Made-up IBANs have a valid check sum."""
    assert IBAN.startswith('DE') and len(IBAN) == 22
    assert util.valid_iban(IBAN)
    assert util.valid_iban(IBAN_B)
    assert IBAN != IBAN_B


def test_make_iban_other_country():
    """Other countries work the same way."""
    iban = util.make_iban('NL', 'ABCD0123456789')
    assert iban.startswith('NL') and util.valid_iban(iban)


def test_valid_iban_known_example():
    """A well-known example IBAN from the standard passes."""
    assert util.valid_iban('GB82 WEST 1234 5698 7654 32')
    assert util.valid_iban('gb82west12345698765432')


def test_valid_iban_rejects_wrong_check_digits():
    """Changed check digits or a changed digit fail."""
    wrong_check = IBAN[:2] + ('00' if IBAN[2:4] != '00' else '01') + IBAN[4:]
    changed_digit = IBAN[:-1] + str((int(IBAN[-1]) + 1) % 10)
    assert not util.valid_iban(wrong_check)
    assert not util.valid_iban(changed_digit)


@pytest.mark.parametrize('text', ['', None, 'DE', '1234', 'DE89 3704', 'XX00', 'DE12345'])
def test_valid_iban_rejects_junk(text):
    """Too short or malformed text is not an IBAN."""
    assert not util.valid_iban(text)


def test_valid_iban_german_length():
    """A German IBAN must have 22 characters."""
    short = util.make_iban('DE', '10000000012345678')
    longer = util.make_iban('DE', '1000000001234567890')
    assert len(short) == 21 and not util.valid_iban(short)
    assert len(longer) == 23 and not util.valid_iban(longer)


def test_clean_iban():
    """Spaces and case are removed."""
    assert util.clean_iban(' de12 3456\n7890 ') == 'DE1234567890'
    assert util.clean_iban(None) == ''


def test_fmt_iban_groups_of_four():
    """fmt_iban writes blocks of four and round-trips with clean_iban."""
    shown = util.fmt_iban(IBAN)
    assert shown == f'{IBAN[:4]} {IBAN[4:8]} {IBAN[8:12]} {IBAN[12:16]} {IBAN[16:20]} {IBAN[20:]}'
    assert util.clean_iban(shown) == IBAN
    assert util.fmt_iban(shown.lower()) == shown
    assert util.fmt_iban(None) == ''


def test_find_ibans_in_running_text_with_spaces():
    """A spaced IBAN inside a sentence is found, in clean form."""
    text = f'Bitte ueberweisen Sie auf {util.fmt_iban(IBAN)} bis zum Monatsende.'
    assert util.find_ibans(text) == [IBAN]


def test_find_ibans_without_spaces_and_lower_case():
    """Compact and lower-case writing is found too."""
    assert util.find_ibans(f'IBAN: {IBAN.lower()}, Danke') == [IBAN]
    assert util.find_ibans(f'({IBAN})') == [IBAN]


def test_find_ibans_followed_by_a_word():
    """A word right after the IBAN is not swallowed."""
    assert util.find_ibans(f'{util.fmt_iban(IBAN)} Verwendungszweck Miete') == [IBAN]
    assert util.find_ibans(f'{util.fmt_iban(IBAN)} BIC XXXXDEFFXXX') == [IBAN]


def test_find_ibans_several_in_order_without_repeats():
    """Several IBANs come back in text order, each once."""
    text = f'von {util.fmt_iban(IBAN_B)} an {IBAN}, nochmals {IBAN_B} und {util.fmt_iban(IBAN)}'
    assert util.find_ibans(text) == [IBAN_B, IBAN]


def test_find_ibans_ignores_wrong_check_digits():
    """An IBAN with a wrong check sum is not found."""
    wrong = IBAN[:2] + ('00' if IBAN[2:4] != '00' else '01') + IBAN[4:]
    assert util.find_ibans(f'Konto {util.fmt_iban(wrong)} ist falsch') == []
    assert util.find_ibans(f'Konto {util.fmt_iban(IBAN)} und {util.fmt_iban(wrong)}') == [IBAN]


def test_find_ibans_without_any():
    """Plain text and empty input give an empty list."""
    assert util.find_ibans('Keine Bankverbindung hier 12345') == []
    assert util.find_ibans('') == []
    assert util.find_ibans(None) == []


# -- text comparison --------------------------------------------------------

@pytest.mark.parametrize('text, folded', [
    ('Müller-Straße 5', 'mueller strasse 5'),
    ('ÄÖÜ äöü ß', 'aeoeue aeoeue ss'),
    ('Café Crème', 'cafe creme'),
    ('  viele   Leerzeichen\t\n', 'viele leerzeichen'),
    ('A.B/C_D', 'a b c d'),
    (None, ''),
    ('', ''),
    (123, '123'),
])
def test_fold(text, folded):
    """fold lower-cases, writes umlauts out, drops accents and punctuation."""
    assert util.fold(text) == folded


def test_tokens_drop_stop_words_and_short_words():
    """tokens keeps identifying words only."""
    assert util.tokens('Herr Müller GmbH und Co KG') == {'mueller'}
    assert util.tokens('Familie Schmidt-Beispiel') == {'schmidt', 'beispiel'}
    assert util.tokens('Ab Cd Efg') == {'efg'}
    assert util.tokens('Ab Cd Efg', min_length=2) == {'ab', 'cd', 'efg'}
    assert util.tokens(None) == set()
    assert util.tokens('Eheleute Dr. Prof. von der') == set()


def test_squeeze_keeps_letters_and_digits_only():
    """squeeze removes everything but folded letters and digits."""
    assert util.squeeze('Re-Nr. 2025/001') == 'renr2025001'
    assert util.squeeze('Müller Straße') == 'muellerstrasse'
    assert util.squeeze(None) == ''


def test_safe_name_part():
    """File name parts lose forbidden characters, control characters and edge dots."""
    assert util.safe_name_part('a/b\\c:d*e?f"g<h>i|j') == 'abcdefghij'
    assert util.safe_name_part('  ..Rechnung 2025..  ') == 'Rechnung 2025'
    assert util.safe_name_part('Zeile\neins\x00zwei') == 'Zeileeinszwei'
    assert util.safe_name_part('viele    Leerzeichen') == 'viele Leerzeichen'
    assert util.safe_name_part(None) == ''
    assert util.safe_name_part('Müller Straße') == 'Müller Straße'


def test_safe_name_part_length_limit():
    """The result is cut to max_length and does not end with a dot or space."""
    assert len(util.safe_name_part('x' * 100)) == 60
    assert util.safe_name_part('abc def', max_length=4) == 'abc'
    assert util.safe_name_part('ab.. cd', max_length=3) == 'ab'


def test_sha256_bytes():
    """The checksum of known data matches the published value."""
    assert util.sha256_bytes(b'') == 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
