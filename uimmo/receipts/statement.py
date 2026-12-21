# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Read the cost table of a property manager's yearly statement or budget.

The owner of a flat in a condominium gets a statement from the manager each year: per kind of
cost what the house spent, by which key it was divided and what falls to his flat - and, if
the manager is kind, which of it a landlord may pass on to his tenant. ``read`` turns the text
of such a paper into *positions*. They are an offer: the page shows them with the line they
were taken from, and nothing reaches a statement to a tenant before the user has confirmed it.

Managers write these papers each in his own way. Three ways of saying what can be passed on
are understood:

* blocks with a heading ("Umlagefähige Kosten", "Nicht umlagefähige Kosten"),
* a last column with the amount that can be passed on ("davon umlagefähig"),
* a mark on each line ("ja" / "nein").

Where the paper says nothing, ``allocatable_cents`` stays None and the page falls back to what
the cost type usually is.

The reading checks itself against the paper: every sum the paper states ("Summe umlagefähige
Kosten", "Gesamtkosten", "davon umlagefähig") must be the sum of lines that were read. One sum
that fits nothing makes ``sums_ok`` False, and the page says so - a line was missed or
misread. The idea comes from uEinkommensteuer, which accepts a new monthly rate from a table
only when old rate plus difference give the new one; :func:`monthly_rate` does the same here.
"""
import re
from dataclasses import asdict, dataclass, field

from ..util import fold, parse_date
from .rules import _AMOUNT, _DATE, _amounts, _lines

MAX_POSITIONS = 80

# words a wrapped table heading consists of; a line of nothing else continues the heading
_HEAD_WORDS = frozenset({'eur', 'euro', 'umlagefaehig', 'davon', 'anteil', 'ihr', 'betrag', 'in', 'gesamt', 'nr',
                         'schluessel', 'verteilung', 'umlage', 'anteile'})
_KEY_WORD = re.compile(r'\s+(MEA|Miteigentumsanteile?|Einheit(?:en)?|Verbrauch(?:\s*m³)?|Wohnfläche|Nutzfläche|Fläche|'
                       r'Personen(?:zahl)?|Messdienst|Anteile|Zähler|direkt|m²|qm)$', re.IGNORECASE)
_NUMBER = re.compile(r'^\d{1,3}(?:\.\d{3})*(?:,\d+)?$|^\d+(?:,\d+)?$')
_SUM = re.compile(r'^(?:zwischen)?summe\b|^gesamt(?:kosten|summe|betrag)?\b|^davon\b|^insgesamt\b')
_RESULT = ('abrechnungsspitze', 'abrechnungsergebnis', 'nachzahlung', 'guthaben', 'nachschuss', 'erstattung', 'saldo')
_ADVANCE = ('hausgeld soll', 'hausgeldsoll', 'hausgeldzahlung', 'wohngeldzahlung', 'vorauszahlung', 'vorschuss',
            'hausgeld ist', 'abzueglich', 'abzgl')
_RATE_WORDS = ('monatlich', 'jaehrlich', 'vierteljaehrlich', 'quartal')

# where a label points to, by the first of these stems it contains: stem -> cost type code
_STEMS = {
    'warmwasser': 'WARMWASSER', 'niederschlag': 'ABWASSER', 'schmutzwasser': 'ABWASSER', 'abwasser': 'ABWASSER',
    'entwaesserung': 'ABWASSER', 'kanal': 'ABWASSER', 'wasser': 'WASSER', 'heiz': 'HEIZUNG', 'waerme': 'HEIZUNG',
    'brennstoff': 'HEIZUNG', 'muell': 'MUELL', 'abfall': 'MUELL', 'aufzug': 'AUFZUG', 'fahrstuhl': 'AUFZUG',
    'versicherung': 'VERSICHERUNG', 'hausmeister': 'HAUSWART', 'hauswart': 'HAUSWART', 'winterdienst': 'STRASSENREINIGUNG',
    'strassenreinigung': 'STRASSENREINIGUNG', 'reinigung': 'GEBAEUDEREINIGUNG', 'garten': 'GARTENPFLEGE',
    'gruen': 'GARTENPFLEGE', 'strom': 'ALLGEMEINSTROM', 'beleuchtung': 'ALLGEMEINSTROM', 'schornstein': 'SCHORNSTEINFEGER',
    'kamin': 'SCHORNSTEINFEGER', 'kabel': 'ANTENNE', 'antenne': 'ANTENNE', 'breitband': 'ANTENNE',
    'grundsteuer': 'GRUNDSTEUER', 'verwalt': 'VERWALTUNG', 'ruecklage': 'RUECKLAGE', 'instand': 'INSTANDHALTUNG',
    'reparatur': 'INSTANDHALTUNG', 'kontofuehr': 'BANKGEBUEHREN', 'bankgeb': 'BANKGEBUEHREN', 'wartung': 'SONSTIGE_BK',
    'rauchwarn': 'SONSTIGE_BK',
}


@dataclass
class Position:
    label: str
    share_cents: int                    # what falls to the flat
    total_cents: int = None             # cost of the whole house, where the paper names it
    allocatable_cents: int = None       # part of the share a landlord may pass on; None: the paper does not say
    key: str = ''                       # the key as the paper names it
    cost_type_id: int = None
    quote: str = ''


@dataclass
class Statement:
    positions: list = field(default_factory=list)
    sums_ok: bool = None                # True: every stated sum fits; False: one does not; None: the paper states none
    notes: list = field(default_factory=list)
    result_cents: int = None            # statement: > 0 the owner pays, < 0 he gets money back
    advance_cents: int = None           # statement: house money that was due in the year
    monthly_cents: int = None           # budget: the new house money per month
    monthly_from: str = None            # budget: ISO date the new rate starts

    @property
    def share_cents(self) -> int:
        return sum(p.share_cents for p in self.positions)

    @property
    def allocatable_cents(self) -> int:
        """What the paper says can be passed on; positions it says nothing about do not count."""
        return sum(p.allocatable_cents or 0 for p in self.positions)

    def as_dict(self) -> dict:
        return asdict(self)


def cost_type_for(label: str, cost_types: list):
    """The cost type a label of a cost table points to, or None. ``cost_types``: rows with
    ``ID``, ``Code``, ``Keywords``. What stands first in the label decides ("Wasser und
    Abwasser" is water); among words at the same place the longer one."""
    text = fold(label).replace(' ', '')
    best = None
    by_code = {row['Code']: row['ID'] for row in cost_types}
    words = [(stem, by_code.get(code)) for stem, code in _STEMS.items()]
    for row in cost_types:
        words += [(fold(word).replace(' ', ''), row['ID']) for word in (row['Keywords'] or '').split(',')]
    for word, cost_type_id in words:
        if len(word) < 4 or cost_type_id is None:
            continue
        at = text.find(word)
        if at >= 0 and (best is None or (at, -len(word)) < best[0]):
            best = ((at, -len(word)), cost_type_id)
    return best[1] if best else None


def _header(folded: list):
    """Index of the heading of the cost table and its text (a heading may wrap), or ``(None, '')``."""
    for index, line in enumerate(folded):
        words = line.split()
        if not ({'kostenart', 'kostenarten', 'kostenposition', 'bezeichnung', 'position'} & set(words)):
            continue
        if not any(mark in line for mark in ('anteil', 'betrag', 'gesamt', 'eur', 'umlagef')):
            continue
        text, last = line, index
        for extra in folded[index + 1:index + 3]:
            if extra and all(word in _HEAD_WORDS for word in extra.split()):
                text, last = f'{text} {extra}', last + 1
            else:
                break
        return last, text
    return None, ''


def _split(line: str) -> tuple:
    """``(label, key, amounts)`` of a table row: the text before the first amount without a
    leading number and without the key at its end; the key with its two bases where the row
    gives them; all amounts."""
    first = _AMOUNT.search(line)
    amounts = _amounts(line)
    label = re.sub(r'^\s*\d{1,3}[.)]?\s+', '', line[:first.start()] if first else line).strip(' :')
    key_words = []
    while True:
        found = _KEY_WORD.search(' ' + label)
        if not found:
            break
        key_words.insert(0, found.group(1))
        label = (' ' + label)[:found.start()].strip(' :')
    bases = []
    if first and len(amounts) >= 2:
        last = list(_AMOUNT.finditer(line))[-1]
        for token in line[first.end():last.start()].split():
            if _NUMBER.match(token):
                bases.append(token)
            elif re.fullmatch(r'[^\W\d_][\w³²]*', token) and fold(token) not in ('ja', 'nein', 'eur', 'euro'):
                key_words.append(token)
    key = ' '.join(key_words)
    if len(bases) == 2:
        small, large = sorted(bases, key=lambda t: float(t.replace('.', '').replace(',', '.')))
        key = f'{key} {small} von {large}'.strip()
    return label, key, amounts


def read(text: str, cost_types: list = ()) -> Statement:
    """The positions of a statement or budget, with what the paper says about itself."""
    lines = _lines(text)
    folded = [fold(line) for line in lines]
    out = Statement()
    start, head = _header(folded)
    monthly_rate(lines, out)
    if start is None:
        out.notes.append('Keine Kostentabelle gefunden.')
        return out
    has_total = bool(re.search(r'\bgesamt(?:kosten|betrag|summe)\b', head))
    by_column = 'umlagef' in head and 'davon' in head
    section, group, done = None, [], False
    known = lambda: [p for p in out.positions if p.allocatable_cents is not None]      # noqa: E731

    for line, plain in zip(lines[start + 1:], folded[start + 1:]):
        amounts = _amounts(line)
        if 'bisher' in plain and 'differenz' in plain:
            break                                               # the table of the new monthly rate follows
        if not amounts:
            if re.search(r'nicht ?umlagef|nicht umlegbar|nicht umlagepflichtig', plain):
                section, group = False, []
            elif re.search(r'umlagef|umlegbar', plain) and len(plain.split()) <= 6:
                section, group = True, []
            continue
        label, key, amounts = _split(line)
        name = fold(label)
        if len(re.sub(r'[^a-z]', '', name)) < 3 or any(word.startswith(_RATE_WORDS) for word in plain.split()):
            continue
        if any(word in name for word in _RESULT):
            if out.result_cents is None:
                sign = -1 if 'guthaben' in name or 'erstattung' in name else \
                    1 if 'nachzahlung' in name or 'nachschuss' in name else 0
                if sign:
                    out.result_cents = sign * abs(amounts[-1])
                else:
                    out.notes.append(f'Ob „{label}“ eine Nachzahlung oder ein Guthaben ist, sagt das Papier nicht.')
            done = True
            continue
        if any(word in name for word in _ADVANCE):
            if out.advance_cents is None:
                out.advance_cents = abs(amounts[-1])
            continue
        if done:
            continue
        if _SUM.search(name):
            stated = [amounts[-2], amounts[-1]] if by_column and len(amounts) >= 3 else [amounts[-1]]
            fits = {sum(p.share_cents for p in group), out.share_cents,
                    sum(p.allocatable_cents for p in known()),
                    sum(p.share_cents - p.allocatable_cents for p in known())}
            if all(value in fits for value in stated):
                out.sums_ok = out.sums_ok is not False
            else:
                out.sums_ok = False
                out.notes.append(f'Die Summe „{label}“ passt nicht zu den gelesenen Zeilen. Bitte die Posten prüfen.')
            group = []
            continue
        if len(out.positions) >= MAX_POSITIONS:
            out.notes.append('Die Tabelle ist länger als erwartet; weitere Zeilen wurden nicht gelesen.')
            break
        mark = plain.split()[-1]
        if by_column and len(amounts) >= 3:
            total, share, part = amounts[0], amounts[-2], amounts[-1]
        else:
            total = amounts[0] if has_total and len(amounts) >= 2 else None
            share = amounts[-1]
            part = share if mark == 'ja' else 0 if mark == 'nein' else None if section is None else share * section
        if 'ruecklage' in name:
            part = 0
        if part is not None and abs(part) > abs(share):
            out.notes.append(f'„{label}“: Der umlagefähige Betrag ist größer als der Anteil. Bitte prüfen.')
            part = None
        position = Position(label, share, total, part, key, cost_type_for(label, cost_types), line[:200])
        out.positions.append(position)
        group.append(position)

    if not out.positions:
        out.notes.append('Keine Kostentabelle gefunden.')
    elif out.sums_ok is None:
        out.notes.append('Das Papier nennt keine Summe, an der sich die gelesenen Zeilen prüfen lassen.')
    if out.positions and any(p.allocatable_cents is None for p in out.positions):
        out.notes.append('Das Papier sagt nicht bei jedem Posten, ob er umlagefähig ist. Dort gilt die Kostenart.')
    return out


_NEW_RATE = re.compile(r'neue[rsn]?\s+(?:monatliche[rsn]?\s+)?(?:haus|wohn)geld\w*', re.IGNORECASE)


def monthly_rate(lines: list, out: Statement) -> None:
    """The new monthly house money of a budget and the day it starts.

    Two ways are understood. A sentence: "Ihr neuer monatlicher Hausgeldvorschuss: 280,00 €",
    with the day in the same line ("ab 01.01.2026") or in one that says when the new payments
    are due. A table "bisher | ab 01.07.2026 | Differenz": its last row with three amounts
    counts, and only if old plus difference give new."""
    for index, line in enumerate(lines):
        plain = fold(line)
        if 'bisher' in plain and 'differenz' in plain and _DATE.search(line):
            rows = []
            for row in lines[index + 1:index + 8]:
                amounts = _amounts(row)
                if len(amounts) != 3:
                    break
                rows.append((fold(row), amounts))
            total = next((a for text, a in reversed(rows) if text.startswith(('gesamt', 'summe'))), rows[-1][1] if rows else None)
            if total is None:
                continue
            if any(word in ' '.join(text for text, _ in rows) for word in ('jaehrlich', 'quartal')):
                continue
            if total[0] + total[2] != total[1]:
                out.notes.append('Die Tabelle der neuen Vorauszahlung geht nicht auf (bisher + Differenz ≠ neu).')
                continue
            out.monthly_cents, out.monthly_from = total[1], parse_date(_DATE.search(line).group(0))
            return
        found = _NEW_RATE.search(line)
        if found:
            amounts = _amounts(line[found.end():])
            if not amounts or 'jaehrlich' in plain:
                continue
            out.monthly_cents = amounts[0]
            day = re.search(r'\bab\s+(' + _DATE.pattern + r')', line, re.IGNORECASE)
            if not day:
                for other in lines:
                    if re.search(r'f(?:ä|ae)llig', other, re.IGNORECASE) and re.search(r'vorauszahlung|hausgeld|vorsch',
                                                                                         other, re.IGNORECASE):
                        day = re.search(r'\b(?:zum|ab)\s+(' + _DATE.pattern + r')', other, re.IGNORECASE)
                        if day:
                            break
            out.monthly_from = parse_date(day.group(1)) if day else None
            return
