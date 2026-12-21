# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Small helpers without state: dates, IBANs, text comparison, file checksums."""
import datetime
import functools
import hashlib
import re
import unicodedata

_ISO = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
_GERMAN_DATE = re.compile(r'([0-9]{1,2})\.\s?([0-9]{1,2})\.\s?([0-9]{4}|[0-9]{2})')
MONTHS = {'januar': 1, 'februar': 2, 'märz': 3, 'maerz': 3, 'april': 4, 'mai': 5, 'juni': 6, 'juli': 7,
          'august': 8, 'september': 9, 'oktober': 10, 'november': 11, 'dezember': 12}
MONTH_NAMES = ('Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September',
               'Oktober', 'November', 'Dezember')
_NAMED_DATE = re.compile(r'([0-9]{1,2})\.?\s+([A-Za-zäÄ]+)\s+([0-9]{4})')
YEARS = (1950, 2100)


# ── dates ────────────────────────────────────────────────────────────────────

def now() -> str:
    """Current time as text for ``CreatedAt`` columns (UTC, seconds)."""
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


def to_date(value):
    """``YYYY-MM-DD`` text (or a date) to a date. None for anything else."""
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if not isinstance(value, str) or not _ISO.fullmatch(value):
        return None
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        return None


def _checked(year: int, month: int, day: int):
    if not YEARS[0] <= year <= YEARS[1]:
        return None
    try:
        return datetime.date(year, month, day).isoformat()
    except ValueError:
        return None


def parse_date(text):
    """A date as people write it, to ISO text: ``2025-03-31``, ``31.03.2025``, ``31.3.25``,
    ``31. März 2025``. None when the text is not exactly one such date."""
    if isinstance(text, (datetime.date, datetime.datetime)):
        return to_date(text).isoformat()
    s = str(text or '').strip()
    if _ISO.fullmatch(s):
        d = to_date(s)
        return d.isoformat() if d and YEARS[0] <= d.year <= YEARS[1] else None
    numeric = _GERMAN_DATE.fullmatch(s)
    if numeric:
        day, month, year = (int(g) for g in numeric.groups())
        return _checked(year + 2000 if year < 100 else year, month, day)
    named = _NAMED_DATE.fullmatch(s)
    if named and named.group(2).lower() in MONTHS:
        return _checked(int(named.group(3)), MONTHS[named.group(2).lower()], int(named.group(1)))
    return None


def fmt_date(iso) -> str:
    """ISO date as German display text ``31.03.2025``; empty for None or unreadable values."""
    d = to_date(iso)
    return d.strftime('%d.%m.%Y') if d else ''


def days_inclusive(first, last) -> int:
    """Number of days from ``first`` to ``last``, both included. Zero when ``last`` is earlier."""
    return max(0, (to_date(last) - to_date(first)).days + 1)


def overlap(first_a, last_a, first_b, last_b):
    """The days two ranges share as ``(first, last)`` dates, or None. An open end is None."""
    far = datetime.date(9999, 12, 31)
    first = max(to_date(first_a), to_date(first_b))
    last = min(to_date(last_a) or far, to_date(last_b) or far)
    return (first, last) if first <= last else None


def month_start(iso) -> str:
    d = to_date(iso)
    return d.replace(day=1).isoformat()


def month_end(iso) -> str:
    d = to_date(iso)
    following = (d.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    return (following - datetime.timedelta(days=1)).isoformat()


def add_months(iso, months: int) -> str:
    """First day of the month ``months`` after the month of ``iso``."""
    d = to_date(iso)
    index = d.year * 12 + d.month - 1 + months
    return datetime.date(index // 12, index % 12 + 1, 1).isoformat()


# ── IBAN ─────────────────────────────────────────────────────────────────────

_IBAN_SHAPE = re.compile(r'[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}')


def clean_iban(text) -> str:
    """IBAN without spaces, upper case. No validation."""
    return re.sub(r'\s+', '', str(text or '')).upper()


def _mod97(iban: str) -> int:
    moved = iban[4:] + iban[:4]
    return int(''.join(str(int(c, 36)) for c in moved)) % 97


def valid_iban(text) -> bool:
    iban = clean_iban(text)
    if not _IBAN_SHAPE.fullmatch(iban):
        return False
    if iban.startswith('DE') and len(iban) != 22:
        return False
    return _mod97(iban) == 1


def make_iban(country: str, bban: str) -> str:
    """IBAN with correct check digits for a made-up account (demo and test data)."""
    check = 98 - _mod97(f'{country}00{bban}')
    return f'{country}{check:02d}{bban}'


def fmt_iban(iban) -> str:
    iban = clean_iban(iban)
    return ' '.join(iban[i:i + 4] for i in range(0, len(iban), 4))


_IBAN_IN_TEXT = re.compile(r'(?<![A-Z0-9])[A-Z]{2}[0-9]{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?(?![A-Z0-9])')


def find_ibans(text) -> list:
    """All valid IBANs written in a text, in order, without repeats."""
    found = []
    for match in _IBAN_IN_TEXT.finditer(str(text or '').upper()):
        iban = clean_iban(match.group(0))
        # a greedy match may swallow a following word; shorten until the checksum holds
        while len(iban) >= 15 and not valid_iban(iban):
            iban = iban[:-1]
        if valid_iban(iban) and iban not in found:
            found.append(iban)
    return found


# ── text comparison ──────────────────────────────────────────────────────────

_FOLD = str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'ß': 'ss'})
# words that say nothing about who somebody is
STOP_WORDS = frozenset('''gmbh ag kg ohg ug mbh co und der die das von fuer herr frau herrn eheleute
    familie dr prof dipl ing e k ev gbr se stadt gemeinde the and'''.split())


def fold(text) -> str:
    """Lower case, umlauts written out, accents dropped, everything but letters and digits a space."""
    return _fold(str(text or ''))


@functools.lru_cache(maxsize=16384)
def _fold(text: str) -> str:
    # the same names, purposes and keywords are folded again for every suggestion of a list
    s = text.lower().translate(_FOLD)
    s = unicodedata.normalize('NFKD', s)
    s = ''.join(c for c in s if not unicodedata.combining(c))
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', s).split())


def tokens(text, min_length: int = 3) -> set:
    """Words of a text that can identify something: folded, long enough, no stop words."""
    return {t for t in fold(text).split() if len(t) >= min_length and t not in STOP_WORDS}


def squeeze(text) -> str:
    """Letters and digits only, folded: for finding a reference number inside running text."""
    return fold(text).replace(' ', '')


def street_key(text) -> str:
    """Like :func:`squeeze`, with "straße" and "str." written the same way, so that
    "Lindenstr. 12" in a bank transfer finds "Lindenstraße 12"."""
    return squeeze(text).replace('strasse', 'str')


# ── files ────────────────────────────────────────────────────────────────────

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_name_part(text, max_length: int = 60) -> str:
    """Text as part of a file name: no path separators, no characters Windows forbids, no dots at the ends."""
    kept = ''.join(c for c in str(text or '') if c not in '<>:"/\\|?*' and ord(c) >= 32)
    return ' '.join(kept.split()).strip('. ')[:max_length].strip('. ')
