# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Read what a tenancy agreement says about the lease: who rents what, from when, for how much.

``read`` turns the text of a contract into values for the form of a new lease. They are an
offer: the form shows each one with the line it was taken from, and nothing is stored before
the user has saved the form.

Every landlord writes his contract in his own way, and many are scans. So the reader is
cautious in the way of ``rules``: an amount counts only directly behind the word that names it,
tenants are offered only if they are known contacts and stand where the contract names its
tenants, and whatever is doubtful is said in a note. Where the contract states the whole rent,
the amounts that were read must add up to it - the check ``statement`` makes with the sums of a
property manager's paper. If they fall short, an amount beside them that no known word names, but
that is exactly what is missing, belongs to the rent too.
"""
import re
from dataclasses import asdict, dataclass, field

from .. import contacts, money, properties
from ..util import fold, parse_date, tokens
from .rules import _DATE, _RANGE, _lines

HEAD_LINES = 60                 # the parties of a contract stand at its top
MAX_GAP = 90                    # characters between the word for an amount and the amount
MAX_BLOCK = 400                 # characters the naming of the tenants may take
MAX_CENTS = 100_000_000
NEAR = 4                        # lines around the parts of the rent in which another part may stand
NEAR_TOTAL = 12                 # lines between the parts of the rent and the whole rent, if it stands with them

_NUMBER = re.compile(r'(?<![\d.,])(\d{1,3}(?:\.\d{3})+|\d{1,7})(,\d{2}(?!\d)|[.,][-–—]{1,2})?(?![\d.]\d|\d)')
_CURRENCY_BEFORE = re.compile(r'(?:€|eur|euro)\s*$')
_CURRENCY_AFTER = re.compile(r'\s*(?:€|eur\b|euro\b)')
_NO_MONEY_AFTER = re.compile(r'\s*(?:m²|m2\b|qm\b|m³|%|v\.\s?h|prozent|kwh)')
# "9,00 €/m² x 60 m² = 540 €": a price for a square metre is no amount of the lease, what comes of it is
_PER_AREA = re.compile(r'(?:(?:€|euro?)\s*)?(?<![\d.,])\d[\d.,]*\s*(?:€|euro?)?\s*(?:/|(?<!\w)(?:je|pro)(?!\w))\s*(?:m[²2]?(?!\w)|qm|quadratmeter)')
_IN_BRACKETS = re.compile(r'\([^()]{0,200}\)')
_WORD = r'(?<![a-zäöüß])'
_END = r'(?![a-zäöüß])'
_FOR = r'(?:auf|f(?:ü|ue)r)\s+(?:die\s+)?'
# (kind, rank, pattern) on the lower-cased line; rank 0 names the amount, rank 1 only its subject.
# 'both': operating and heating costs in one amount.
_LABELS = [(kind, rank, re.compile(pattern)) for kind, rank, pattern in (
    ('both', 0, r'(?:betriebs|neben)\s*-?\s*und\s+heizkosten\w*|heiz\s*-?\s*und\s+(?:betriebs|neben)kosten\w*'),
    ('heating', 0, r'heizkosten\s*-?\s*(?:voraus|abschlags)zahlung\w*|vorauszahlung\w*\s+' + _FOR + r'heiz\w*'),
    ('heating', 1, r'heizkosten\w*|' + _WORD + r'heizung' + _END + r'|heiz\s*-?\s*und\s+warmwasser\w*'),
    ('operating', 0, r'(?:betriebs|neben)kosten\s*-?\s*(?:voraus|abschlags)zahlung\w*|(?:betriebs|neben)kostenpauschale|'
                     r'vorauszahlung\w*\s+' + _FOR + r'(?:betriebs|neben)kosten\w*'),
    ('operating', 1, r'(?:betriebs|neben)kosten\w*'),
    # only the word itself: "drei Nettokaltmieten" measures a deposit and names no rent
    ('cold', 0, r'(?:netto\s*-?\s*kaltmiete|kaltmiete|grundmiete|nettomiete)' + _END),
    ('cold', 1, _WORD + r'(?:monats|wohnungs)?miete' + _END),
    ('other', 0, r'(?:tief)?garagen?\w*|stellpl(?:a|ä|ae)tz\w*|carport\w*|zuschl(?:a|ä|ae)g\w*|einbauk(?:ü|ue)che\w*'),
    ('total', 0, r'(?:gesamtmiete|gesamtbetrag|gesamtsumme|bruttomiete|warmmiete)' + _END),
    ('total', 1, r'insgesamt|' + _WORD + r'(?:gesamt|summe)' + _END),            # of what, says the word before it
    ('deposit', 0, r'(?:miet)?kaution\w*|mietsicherheit\w*|sicherheitsleistung\w*'),
)]
# words between the name of an amount and the amount that make it something else
_NOT_THIS = re.compile(r'j(?:ä|ae)hrlich|pro jahr|im jahr|vorjahr|erh(?:ö|oe)h|(?:je|pro) (?:m[²2]?(?!\w)|qm|quadratmeter)|;')
_INCLUSIVE = re.compile(r'einschlie(?:ß|ss)lich|inklusive|inkl\.|pauschalmiete|warm')
_INCLUDING = re.compile(r'(?<!\w)(?:einschlie(?:ß|ss)lich|inklusive|inkl\.?|incl\.?)')
_JOINED = re.compile(r'[,/+&]|(?<!\w)(?:und|sowie|plus|zuz(?:ü|ue)glich|zzgl)(?!\w)')
_FULL_STOP = re.compile(r'(?<!zzgl)[.;]\s')
_STEPPED = re.compile(r'staffelmiete|staffelmietvereinbarung|indexmiete')
# an amount beside the rent that may be paid every month as well, and one that is paid now and then, by the year or never
_RUNNING = re.compile(r'sonstig|weiter|zus(?:ä|ae)tzlich|anschluss|internet|kabel|antenne|strom|gas|wasser|m(?:ö|oe)bl|nutzung|pauschal|'
                      r'umlage|reinigung|garten|keller|kosten|geb(?:ü|ue)hr')
_ONCE = re.compile(r'schl(?:ü|ue)ssel|mahn|verzug|repara|sch(?:a|ä|ae)den|einmal|h(?:ö|oe)chst|bis zu|zinsen|einzelfall|jahr|j(?:ä|ae)hrlich|'
                   r'(?:bei|beim|vor|nach) (?:dem )?(?:ein|aus)zug')
_MONTHLY = re.compile(r'monatlich|mtl|(?:je|pro|im|jeden) monat')
_NUMBERED = re.compile(r'(?:nr|nummer)\.?\s*$')

_TENANT = re.compile(_WORD + r'(?:haupt)?mieter(?:\(?/?-?in(?:nen)?\)?|n)?' + _END)
_LANDLORD = re.compile(r'vermieter(?:\(?/?-?in(?:nen)?\)?|n)?' + _END)
_NO_NAME = frozenset({'den', 'dem', 'eheleuten', 'genannt', 'nachfolgend', 'sowie', 'geb', 'geboren', 'wohnhaft'})
_AND = r'(?:und|sowie|&)'
_STARTS_WITH_AND = re.compile(r'[\W_]*(?:genannt[\W_]*)?' + _AND + r'(?!\w)', re.IGNORECASE)
_ENDS_WITH_AND = re.compile(r'(?<!\w)' + _AND + r'(?:\s+(?:der|die|dem|den|als))*[\W_]*$', re.IGNORECASE)
_AROUND_NAMES = re.compile(r'^[\s,;:.\-–—()„“"]*(?:genannt\W*)?(?:und\s+)?|[\s,;:\-–—(„“"]*(?:nachfolgend|im folgenden)?[\s„“"(\-–—]*$',
                           re.IGNORECASE)
_HEADING = re.compile(r'miet|vertrag|zwischen')
_SALUTATIONS = {'herr': 'Herr', 'herrn': 'Herr', 'frau': 'Frau', 'familie': 'Familie', 'firma': 'Firma'}
_BEFORE_A_NAME = frozenset({'den', 'dem', 'der', 'die', 'an', 'eheleute', 'eheleuten', 'mieter', 'mieterin', 'mietern', 'name'})
_TITLE = re.compile(r'(?:dr|prof|dipl|ing|med|jur|rer|nat|phil)\.(?:-?\w+\.)*', re.IGNORECASE)
_PARTICLES = frozenset({'von', 'vom', 'van', 'der', 'den', 'dem', 'de', 'zu', 'zum', 'zur', 'ten', 'ter', 'da', 'di', 'del',
                        'della', 'dos', 'du', 'la', 'le'})
_COMPANY = re.compile(r'(?<!\w)(?:GmbH|GMBH|mbH|AG|UG|KG|OHG|oHG|GbR|SE|eG|e\.\s?K\.?|e\.\s?V\.?|e\.\s?Kfm\.|e\.\s?Kfr\.)(?!\w)')
_AFTER_A_NAME = re.compile(r',|\(|\b(?:geb|geboren|wohnhaft|bisher|derzeit|vertreten|beide)\b', re.IGNORECASE)
_NEXT_NAME = re.compile(r'\s+(?:und|sowie)\s+|\s*[&;]\s*|(?<![\w.])\d\.\s+(?=[^\W\d_])')
_NO_PERSON = re.compile(r'^(?:am|an|auf|bei|im|in|unter)$|(?:stra(?:ß|ss)e|str\.?|weg|platz|gasse|allee|name|mieter|parteien)$', re.IGNORECASE)
# "Beispielstadt, den 12.12.2023"; without "den" only one word may stand before the day, or it is a name with a birthday
_SIGNED = re.compile(r'^(?:ort,?\s*datum\s*:?\s*)?(?:[^\W\d_][^\d,:]{1,40}?(?:,\s*(?:den|am)\s+|\s+den\s+)|'
                     r'[^\W\d_][^\W\d_.-]{2,40},\s*)(?=\d)', re.IGNORECASE)
_BLOCK_END = re.compile(r'§|\n\s*\d+\.\s|wird folgende|schlie(?:ß|ss)en|vermieter|mietsache|mietobjekt')
_RENTED = re.compile(r'mietsache|mietobjekt|mietgegenstand|mietr(?:ä|ae)ume|vermietet w[ie]rd|wird vermietet|'
                     r'zu wohnzwecken|vermietet (?:die|das|den|folgende)')
_START = re.compile(r'beginn')
_NOT_START = re.compile(r'k(?:ü|ue)ndig|heizperiode|renovier|bauarbeit|verj(?:ä|ae)hr|geburt|abrechnung')
_STOP = re.compile(_WORD + r'(?:endet|befristet|mietende|zeitmietvertrag)' + _END)
_TERM = re.compile(r'mietzeit|mietdauer|mietverh(?:ä|ae)ltnis|befristet|vertragslaufzeit|laufzeit')
_PERSONS = re.compile(r'(?:von|mit|durch)\s+(\d{1,2})\s+person|(?:personen(?:zahl)?|anzahl der (?:personen|bewohner))\s*:?\s*'
                      r'(\d{1,2})(?!\d)')
_REFERENCE = re.compile(r'(?:miet)?vertrags?\s*[-.]?\s*(?:nummer|nr)\.?\s*:?\s*([A-Za-z0-9][A-Za-z0-9/_.-]{2,29})', re.IGNORECASE)

#: notes that no longer hold once the form names the tenants and the unit
NAMED = 'Als Mieter genannt: '
CHOOSE_UNIT = 'Welche Einheit vermietet ist, bitte selbst wählen.'
#: a note that holds until the later rents are entered at the lease
STEPPED = 'Der Vertrag enthält eine Staffel- oder Indexmiete. Spätere Miethöhen bitte selbst eintragen.'

FIELD_LABELS = {'tenants': 'Mieter', 'property_id': 'Einheit', 'reference': 'Vertragsnummer', 'start': 'Mietbeginn',
                'end': 'Mietende', 'cold_rent': 'Kaltmiete', 'operating_advance': 'Betriebskosten-Vorauszahlung',
                'heating_advance': 'Heizkosten-Vorauszahlung', 'other': 'Sonstiges', 'deposit': 'Kaution',
                'persons': 'Personen'}


@dataclass
class LeaseReading:
    """What was read. ``fields[name]`` is ``{'value', 'quote'}``; the names are those of
    ``FIELD_LABELS``. ``tenants`` is a list of contact IDs, amounts are cents, dates ISO text."""
    fields: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    sums_ok: bool = None            # True: the parts give the whole rent of the contract; None: it states none
    total_cents: int = None         # the whole rent as the contract states it
    tenant_text: str = ''           # the tenants as the contract names them
    people: list = field(default_factory=list)      # the same taken apart, see people_in; known contacts included

    def set(self, name: str, value, quote: str = '') -> None:
        if value not in (None, '', []):
            self.fields[name] = {'value': value, 'quote': quote[:200]}

    def get(self, name: str, default=None):
        return self.fields[name]['value'] if name in self.fields else default

    def as_dict(self) -> dict:
        return asdict(self)


def _money_in(low: str) -> list:
    """``(start, end, cents)`` of every amount of money in a lower-cased line.

    ``790,00`` is one, with or without a currency. A number without cents is one only with a
    currency or the dash of "640,-": "3 Zimmer" and "§ 5" are none, and neither is "88,00 m²"."""
    out = []
    for found in _NUMBER.finditer(low[:2000]):
        cents, tail = found.group(2), low[found.end():found.end() + 8]
        if _NO_MONEY_AFTER.match(tail):
            continue
        has_currency = bool(_CURRENCY_AFTER.match(tail) or _CURRENCY_BEFORE.search(low[max(0, found.start() - 6):found.start()]))
        if not cents and not has_currency:
            continue
        try:
            value = money.parse(found.group(1) + (cents if cents and cents[1:].isdigit() else ',00'))
        except ValueError:
            continue
        if 0 < value <= MAX_CENTS:
            out.append((found.start(), found.end(), value))
    return out


def _without(pattern, low: str) -> str:
    """The line with what the pattern finds blanked out; everything else stays in its place."""
    return pattern.sub(lambda found: ' ' * len(found.group(0)), low)


def _labels_in(low: str) -> list:
    """``(start, end, kind, rank)`` of the words for amounts in a line, the longer word where two overlap. What stands in
    round brackets, "(inkl. Heizkosten)", explains the word before it and names no amount of its own."""
    open_part = _without(_IN_BRACKETS, low[:2000])
    found = [(m.start(), m.end(), kind, rank) for kind, rank, pattern in _LABELS for m in pattern.finditer(open_part)]
    out = []
    for hit in sorted(found, key=lambda hit: (hit[0] - hit[1], hit[0])):          # the longest first
        if not any(hit[0] < other[1] and other[0] < hit[1] for other in out):
            out.append(hit)
    return sorted(out)


@dataclass
class _Word:
    """A word that names an amount (``_LABELS``) and what it is said to include. ``reach``: how far that goes."""
    kind: str
    rank: int
    start: int
    end: int
    line: str
    includes: set = field(default_factory=set)
    reach: int = 0

    def __post_init__(self):
        self.reach = self.reach or self.end


@dataclass
class _Amount:
    """An amount of money in a contract: where it stands and what the word before it calls it, '' if none does."""
    line: int
    at: int
    cents: int
    quote: str
    kind: str = ''
    rank: int = 1


def _near(between: str) -> bool:
    return len(between) <= 40 and not _FULL_STOP.search(between)


def _with_word(words: list, new: _Word, low: str) -> list:
    """The words for the next amount when another one follows them; the last one names it.

    What stands behind "einschließlich" is part of the amount and does not name it. And "insgesamt" sums up what stands
    before it: only if that is the rent, or nothing, the amount is the whole rent."""
    if not words or (new.kind, new.rank) == ('total', 0):
        return [new]
    last = words[-1]
    said = _INCLUDING.search(low, last.end, new.start)
    if said and _near(low[max(said.end(), last.reach):new.start]):
        last.includes.add(new.kind)
        last.reach = new.end
        return words
    if new.kind != 'total':
        return words + [new]
    together = [last]
    for word in reversed(words[:-1]):
        between = low[word.reach:together[-1].start]
        if not (_near(between) and _JOINED.search(between)):
            break
        together.append(word)
    kinds = {word.kind for word in together}
    if len(kinds) == 1 and (last.kind, last.rank) != ('cold', 1):
        new.kind, new.rank = last.kind, last.rank
    elif kinds <= {'operating', 'heating', 'both'}:
        new.kind, new.rank = 'both', 0
    elif 'deposit' in kinds or 'cold' not in kinds:
        new.kind = ''
    return [new]


def _amounts_in(lines: list) -> tuple:
    """``(amounts, inclusive)``: the amounts of money in a contract, each with what the word directly before it calls
    it. ``inclusive``: a rent was left out because the running costs are in it."""
    out, inclusive = [], False
    waiting, stacked = None, False            # a word at the end of the line before, still without its amount
    for number, line in enumerate(lines):
        low = _without(_PER_AREA, line.lower())
        events = sorted([(start, end, _Word(kind, rank, start, end, line)) for start, end, kind, rank in _labels_in(low)]
                        + [(start, end, cents) for start, end, cents in _money_in(low)], key=lambda event: event[:2])
        words, since = [waiting] if waiting and not stacked else [], 0
        carried, has_money = bool(words), False
        for start, end, found in events:
            if isinstance(found, _Word):
                words, carried = _with_word([] if carried else words, found, low), False
                continue
            word, has_money = words[-1] if words else None, True
            gap, said = low[word.reach if word else since:start], f'{word.line} {line}' if carried else line
            if '(' in gap and ')' not in gap:           # it explains the word; its amount comes behind the bracket
                continue
            words, since, carried = [], end, False
            if _NOT_THIS.search(gap):
                continue
            amount = _Amount(number, start, found, line)
            if word and word.kind and len(gap) <= MAX_GAP:
                costs = word.includes & {'operating', 'heating', 'both'}
                # "Miete einschließlich Stellplatz" is the rent, "Miete einschließlich Nebenkosten" more than that
                if word.kind == 'cold' and (costs or word.rank == 1 and len(_INCLUSIVE.findall(low)) > bool(word.includes)):
                    inclusive = True
                    continue
                amount.kind = 'both' if costs - {word.kind} and word.kind in ('operating', 'heating') else word.kind
                amount.rank, amount.quote = word.rank, said
            elif number and not re.search(r'[^\W\d_]{2}', low[:start]) and not _money_in(lines[number - 1].lower()):
                amount.quote = f'{lines[number - 1]} {line}'           # the paper broke the line right before the amount
            out.append(amount)
        ends_with_word = bool(words) and not carried
        stacked = ends_with_word and waiting is not None      # word below word: a table read column by column
        # the line had amounts of its own: nothing is carried on
        waiting = _Word(words[-1].kind, words[-1].rank, 0, 0, line, words[-1].includes) if ends_with_word and not has_money else None
    return out, inclusive


def _is_once(said: str) -> bool:
    """Whether the words around an amount speak of what is not paid month by month: a lost key, a repair, a yearly fee."""
    return bool(_ONCE.search(said.lower())) and not _MONTHLY.search(said.lower())


def _place(used: list, total) -> tuple:
    """The first and the last line of the parts of the rent, with the whole rent if it stands with them."""
    first, last = min(a.line for a in used), max(a.line for a in used)
    if total and first - NEAR_TOTAL <= total.line <= last + NEAR_TOTAL:
        return min(first, total.line), max(last, total.line)
    return first, last


def _beside(found: list, used: list, first: int, last: int) -> list:
    """The amounts that may belong to the rent as well: near its parts, called nothing or like one of them, and not
    only what is counted already said once more. Those between the parts come first."""
    known = {a.cents for a in used}
    rows = [a for a in found if first - NEAR <= a.line <= last + NEAR and a.kind not in ('deposit', 'total') and a.cents not in known
            and not _is_once(a.quote)]
    return sorted(rows, key=lambda a: not first <= a.line <= last)


def _making_up(missing: int, beside: list, inside: int) -> list:
    """Which amounts are exactly what is missing to the whole rent: one of them, or all together, first of those
    between its parts (``inside``: how many). Nothing else is tried - of many numbers some always fit."""
    for amount in beside:
        if amount.cents == missing:
            return [amount]
    return next((group for group in (beside[:inside], beside) if group and sum(a.cents for a in group) == missing), [])


def _without_sign(missing: int, lines: list, first: int, last: int) -> list:
    """The missing part of the rent where a scan has lost the euro sign ("Garten: 35 C"): the very number that is missing,
    behind a colon or "beträgt", in a line near the rent that speaks of something to be paid."""
    euros, cents = divmod(missing, 100)
    number = re.compile(r'(?:[:=]|betr(?:a|ä|ae)g\w*)\s*(' + re.escape(f'{euros:,}'.replace(',', '.')) + (f',{cents:02d}' if cents else '(?:,00)?')
                        + r')(?![\d.,]*\d)(?!\s*(?:%|m[²³23]?(?!\w)|qm|cbm|kwh|tag|woche|monat|jahr|person|zimmer|uhr))')
    for place in range(max(0, first - NEAR), min(len(lines), last + NEAR + 1)):
        low = lines[place].lower()
        found = number.search(low)
        if not found or _is_once(low) or _NUMBERED.search(low[:found.start()]):
            continue
        kind = next((kind for *_, kind, _ in reversed(_labels_in(low[:found.start(1)]))), '')
        if kind in ('operating', 'heating', 'both', 'other') or kind in ('', 'cold') and _RUNNING.search(low):
            return [_Amount(place, found.start(1), missing, lines[place], kind)]
    return []


def _amounts(lines: list, out: LeaseReading) -> None:
    """The amounts of the lease: each the first amount directly behind the word that names it."""
    found, inclusive = _amounts_in(lines)

    def best(kind) -> list:
        hits = [a for a in found if a.kind == kind]
        rank = min((a.rank for a in hits), default=0)
        return [a for a in hits if a.rank == rank]

    parts = {'cold_rent': best('cold')[:1], 'operating_advance': best('operating')[:1], 'heating_advance': best('heating')[:1],
             'other': list({(a.quote, a.at): a for a in found if a.kind == 'other'}.values())}
    if best('both'):
        parts['operating_advance'], parts['heating_advance'] = best('both')[:1], []
        out.notes.append('Betriebs- und Heizkosten stehen im Vertrag in einem Betrag. Er steht hier bei den Betriebskosten.')
    used = [a for chosen in parts.values() for a in chosen]
    rent = sum(a.cents for a in used)
    total = next((a for a in best('total') if a.cents == rent), None) or next(iter(best('total')), None)
    first, last = _place(used, total) if parts['cold_rent'] else (0, 0)
    beside = _beside(found, used, first, last) if parts['cold_rent'] else []
    if total and parts['cold_rent'] and rent < total.cents:
        made_up = _making_up(total.cents - rent, beside, sum(first <= a.line <= last for a in beside)) \
            or _without_sign(total.cents - rent, lines, first, last)
        for amount in made_up:
            parts[{'operating': 'operating_advance', 'both': 'operating_advance', 'heating': 'heating_advance'}.get(
                amount.kind, 'other')].append(amount)
        rent += sum(a.cents for a in made_up)
        nameless = sum(a.cents for a in made_up if a.kind in ('', 'cold'))
        if nameless:
            out.notes.append(f'Unter „Sonstiges“ steht der Betrag, der zur Gesamtmiete noch fehlte: {money.fmt(nameless)}. Ist er '
                             'eine Vorauszahlung, gehört er zu den Betriebs- oder Heizkosten.')
    elif total and rent > total.cents:
        twice = [a for a in parts['other'] if a.cents == rent - total.cents and sum(b.cents == a.cents for b in parts['other']) > 1]
        if twice:                                               # the same parking space, named in two places
            parts['other'].remove(twice[-1])
            rent = total.cents
    for name, chosen in {**parts, 'deposit': best('deposit')[:1]}.items():
        out.set(name, sum(a.cents for a in chosen) or None, ' | '.join(dict.fromkeys(a.quote for a in chosen)))
    if not parts['cold_rent'] and inclusive:
        out.notes.append('Die Miete steht im Vertrag einschließlich Nebenkosten. Die Kaltmiete bitte selbst eintragen.')
    if total:
        out.total_cents = total.cents
        if parts['cold_rent']:
            out.sums_ok = rent == total.cents
            if not out.sums_ok:
                away = money.fmt(abs(total.cents - rent))
                out.notes.append(f'Die Gesamtmiete des Vertrags ({money.fmt(total.cents)}) ist nicht die Summe der gelesenen Beträge '
                                 f'({money.fmt(rent)}). ' + (f'Es fehlen {away}.' if rent < total.cents else f'{away} sind zu viel.')
                                 + ' Bitte prüfen.')
        elif not inclusive:
            out.notes.append(f'Gelesen wurde nur die Gesamtmiete ({money.fmt(total.cents)}). Wie sie sich aufteilt, '
                             'bitte selbst eintragen.')
    if beside and (not total or rent < total.cents):
        further = [a.quote for a in beside if a.cents <= parts['cold_rent'][0].cents and (
            a.kind in ('operating', 'heating', 'both') or not a.kind and _RUNNING.search(a.quote.lower()))]
        if further:
            out.notes.append(f"Bei der Miete steht im Vertrag noch: „{'“, „'.join(dict.fromkeys(further))}“. Ist das jeden Monat zu "
                             'zahlen, bitte selbst eintragen.')
    if any(_STEPPED.search(line.lower()) for line in lines):
        out.notes.append(STEPPED)


def _behind(head: str, low: str, begin: int) -> str:
    """The text behind a word, up to where the contract goes on to something else."""
    stop = _BLOCK_END.search(low, begin)
    return head[begin:min(stop.start() if stop else len(head), begin + MAX_BLOCK)]


def _names_above(text: str) -> bool:
    """Whether the lines that end here name somebody, before a heading ends them."""
    for line in reversed(text.split('\n')[-4:]):
        if people_in(_bare(re.split('zwischen', line, flags=re.IGNORECASE)[-1])):
            return True
        if _HEADING.search(line.lower()):
            return False
    return False


def _tenant_blocks(head: str):
    """The parts of the top of a contract that may name the tenants, mention by mention: ``(text, whether each line
    stands for itself, whether its place alone says that these are the tenants)``.

    The word stands before the names ("Mieter: Ida Brandt, …", or as a heading above them) or behind them
    ("… - Vermieter - und Ida Brandt, … - Mieter -"). What it is here shows the "und" between the parties, or whether
    somebody is named before the landlord's word. The first mention need not be the one: "Vermieter bzw. Mieter füllen
    die grauen Felder aus" names nobody."""
    low = head.lower()
    for word in _TENANT.finditer(low):
        before = low[:word.start()].rsplit('\n', 1)[-1]
        colon = re.match(r'\s*:\s*', low[word.end():])
        if colon and not before.strip(' \t-–—(„"0123456789.)'):
            yield _behind(head, low, word.end() + colon.end()), True, True
            continue
        landlord = next(reversed(list(_LANDLORD.finditer(low, 0, word.start()))), None)
        between = head[landlord.end():word.start()] if landlord and word.start() - landlord.end() <= MAX_BLOCK else ''
        starts, ends = _STARTS_WITH_AND.match(between), _ENDS_WITH_AND.search(between)
        is_heading = not before.strip(' \t0123456789.)') and re.match(r'[ \t]*\n', low[word.end():])
        if starts and not ends:
            yield between, False, True
        if is_heading or ends:
            yield _behind(head, low, word.end()), bool(is_heading), bool(is_heading)
        if between and not starts and not ends and _names_above(head[:landlord.start()]):
            yield between, False, True


def _bare(block: str) -> str:
    """A part of the contract as one line, without what only links it to the words around it."""
    return ' '.join(_AROUND_NAMES.sub('', block).split())[:200]


def _name_of(part: str):
    """``(salutation, first names, last name)`` of a piece of text that names one person, or None. A single word
    without a salutation comes back as a first name: its last name may follow ("Anke und Paul Riedel")."""
    name = _AFTER_A_NAME.split(part)[0]
    birthday = _DATE.search(name)
    words = [word.strip('„“”"’‘:;-–—') for word in name[:birthday.start() if birthday else None].split()]
    while words and fold(words[0]) in _BEFORE_A_NAME:
        words.pop(0)
    salutation = _SALUTATIONS.get(fold(words[0]), '') if words else ''
    if salutation:
        words.pop(0)
    titles = []
    while words and _TITLE.fullmatch(words[0]):
        titles.append(words.pop(0))
    # a contract typed in capitals: LENA VON DER HEIDE
    words = [word.lower() if word.lower() in _PARTICLES and (word.islower() or word.isupper()) else
             '-'.join(piece.capitalize() for piece in word.split('-')) if word.isupper() and len(word) > 2 else word for word in words]
    names = [word for word in words if word not in _PARTICLES]
    if not 1 <= len(names) <= 4 or len(words) > 6 or any(
            not re.fullmatch(r"[^\W\d_][^\W\d_'’.\-]*(?:['’.\-]+[^\W\d_]+)*\.?", word) or not word[0].isupper()
            or _NO_PERSON.search(word) for word in names):
        return None
    if len(words) == 1:
        return (salutation, ' '.join(titles), words[0]) if salutation else ('', ' '.join(titles + words), '')
    at = next((index for index, word in enumerate(words) if word in _PARTICLES), len(words) - 1)
    return salutation, ' '.join(titles + words[:at]), ' '.join(words[at:])


def people_in(text: str) -> list:
    """The persons a text names, at most three: ``[{'Salutation', 'FirstName', 'LastName'}]``. A company stands in
    ``LastName`` under the salutation "Firma".

    Only a clear name counts. An address, a birthday or a scrap of a scan is none, and who cannot be made out is
    left out: a missing contact is seen at once, a wrong one is not."""
    whole = ' '.join((text or '').split())
    firm = whole.split(',')[0].strip()
    if _COMPANY.search(firm):
        return [{'Salutation': 'Firma', 'FirstName': '', 'LastName': firm}] if len(firm) <= 80 else []
    out, waiting = [], []
    for part in _NEXT_NAME.split(whole):
        found = _name_of(part) if part.strip() else None
        if found is None:
            waiting = waiting if not part.strip() else []
            continue
        salutation, first, last = found
        if not last:
            waiting.append(first)
            continue
        out += [{'Salutation': '', 'FirstName': name, 'LastName': last} for name in waiting]
        out.append({'Salutation': salutation, 'FirstName': first, 'LastName': last})
        waiting = []
    return out[:3]


def signing_day(text: str) -> tuple:
    """``(ISO date, line)`` of the place and day above the signatures ("Beispielstadt, den 12.12.2023"), the last
    ones of the contract, or ``(None, '')``. Every other date in it means something else: a birthday, the start,
    the handing over of the keys."""
    for line in reversed(_lines(text or '')):
        place = _SIGNED.match(line)
        found = _DATE.match(line, place.end()) if place else None
        day = parse_date(found.group(0)) if found else None
        if day:
            return day, line
    return None, ''


def _people_of(block: str, by_line: bool, ctx) -> list:
    """:func:`people_in` for a part of the contract, without the owners: whatever the words say, they are the landlord."""
    found = people_in(_bare(block))
    if by_line:             # a form: the address stands below the name, and no comma between them
        lines = re.sub(r'\n\s*(und|sowie)\s*\n', r' \1 ', block.strip()).split('\n')
        apart = people_in(_bare(', '.join(lines)))
        found = apart if len(apart) >= len(found) else found
    own = [set(name.split()) for name in ctx.own_names]
    return [person for person in found if not any(set(fold(f"{person['FirstName']} {person['LastName']}").split()) <= name for name in own)]


def _contacts_in(block: str, ctx) -> list:
    """The contacts a part of the contract names, in its order. An owner is the landlord, whatever the words say."""
    words, plain = tokens(block), f' {fold(block)} '
    found = []
    for contact in ctx.contacts:
        name = fold(contacts.display_name(contact))
        if not contact['Tokens'] or name in ctx.own_names:
            continue
        if (len(contact['Tokens']) >= 2 and contact['Tokens'] <= words) or f' {name} ' in plain:
            last = fold(contact['Company'] or contact['LastName']).split()
            first = fold(contact['FirstName']).split()
            at = min((plain.find(f' {word} ') for word in first + last if f' {word} ' in plain), default=0)
            found.append((at, contact['ID'], contact))
    return [contact for *_, contact in sorted(found, key=lambda entry: entry[:2])]


def _tenants(lines: list, ctx, out: LeaseReading) -> None:
    unclear = None
    for block, by_line, is_sure in _tenant_blocks('\n'.join(lines[:HEAD_LINES])):
        found, people = _contacts_in(block, ctx), _people_of(block, by_line, ctx)
        if found or people:
            break
        if is_sure and unclear is None and any(word[0].isupper() for word in _bare(block).split()):
            unclear = block
    else:
        if unclear is None:
            out.notes.append('Wer mietet, steht nicht an erkennbarer Stelle im Vertrag. Die Mieter bitte selbst wählen.')
            return
        block, by_line, found, people = unclear, False, [], []
    shown = out.tenant_text = _bare(block)
    out.people = people
    if not found:
        out.notes.append(f'{NAMED}„{shown}“. Dazu gibt es noch keinen Kontakt.')
        return
    out.set('tenants', [contact['ID'] for contact in found][:3], shown)
    known = set().union(*(contact['Tokens'] for contact in found)) | _NO_NAME
    names = (block.strip().split('\n')[0] if by_line else shown).split(',')[0]
    if tokens(names) - known or any(tokens(f"{person['FirstName']} {person['LastName']}") - known for person in people):
        out.notes.append(f'{NAMED}„{shown}“. Nicht zu jedem Namen gibt es einen Kontakt.')


def _unit(lines: list, ctx, out: LeaseReading) -> None:
    """The unit the contract is about: named where the contract says what is rented, else anywhere."""
    joined = '\n'.join(lines)
    where = _RENTED.search(joined.lower())
    for part in ([joined[where.start():where.start() + 600]] if where else []) + [joined]:
        named, why = properties.find_mentioned(ctx.props, part)
        if named is None:
            continue
        if any(p.get('ParentID') == named['ID'] for p in ctx.props):
            out.notes.append(f"Im Vertrag ist das Objekt {named['Abbreviation']} genannt. {CHOOSE_UNIT}")
        else:
            out.set('property_id', named['ID'], f'im Vertrag genannt: {why}')
        return


def _with_next(lines: list):
    """Each line with the one below it: ``(line, both lines as one, the quote if the second is needed)``.
    A sentence of a contract does not end where the paper ends its line."""
    for index, line in enumerate(lines):
        below = lines[index + 1] if index + 1 < len(lines) else ''
        yield line, f'{line} {below}', f'{line} {below}'.strip()


def _day_behind(word, both: str, line: str):
    """The first date behind a word that starts in ``line``, at most ``MAX_GAP`` characters on:
    ``(ISO date, where it starts, whether it stands in the line below)`` or None."""
    for found in _DATE.finditer(both):
        if found.start() >= word.end():
            day = parse_date(found.group(0))
            if day and found.start() - word.end() <= MAX_GAP:
                return day, found.start(), found.start() >= len(line)
            return None
    return None


def _dates(lines: list, out: LeaseReading) -> None:
    starts = []
    for line, both, quote in _with_next(lines):
        low = line.lower()
        span = _RANGE.search(line)
        if span and _TERM.search(low[:span.start()]) and not _NOT_START.search(low[:span.start()]):
            first, last = (parse_date(m.group(0)) for m in list(_DATE.finditer(span.group(0)))[:2])
            if first and last and first < last:
                out.set('start', first, line)
                out.set('end', last, line)
                return
        word = _START.search(low)
        found = _day_behind(word, both, line) if word else None
        # what stands before the date says what begins; a notice period mentioned behind it does not
        if found and not _NOT_START.search(both.lower()[:found[1]]):
            starts.append((0 if 'miet' in low else 1, found[0], quote if found[2] else line))
    if starts:
        _, day, line = min(starts, key=lambda s: s[0])
        out.set('start', day, line)
    for line, both, quote in _with_next(lines):
        low = line.lower()
        word = _STOP.search(low)
        if not word or re.search(r'k(?:ü|ue)ndig', low[:word.start()]):
            continue
        found = _day_behind(word, both, line)
        if found and found[0] > out.get('start', ''):
            out.set('end', found[0], quote if found[2] else line)
            return


def _rest(lines: list, out: LeaseReading) -> None:
    for line, both, quote in _with_next(lines):
        found = _PERSONS.search(both.lower())
        if found and found.start() < len(line) and 'persons' not in out.fields \
                and 1 <= int(found.group(1) or found.group(2)) <= 20:
            out.set('persons', int(found.group(1) or found.group(2)), line if found.end() <= len(line) else quote)
        number = _REFERENCE.search(line)
        if number and 'reference' not in out.fields:
            value = number.group(1).rstrip('.,-')
            if any(c.isdigit() for c in value) and not parse_date(value):
                out.set('reference', value, line)


def read(text: str, ctx) -> LeaseReading:
    """What the text of a tenancy agreement says about the lease. ``ctx``: a ``rules.ReadContext``."""
    out = LeaseReading()
    lines = _lines(text or '')
    if not any('miet' in line.lower() for line in lines):
        out.notes.append('Im Text steht nichts von einem Mietverhältnis. Die Angaben bitte selbst eintragen.' if lines
                         else 'Der Vertrag enthält keinen lesbaren Text. Die Angaben bitte selbst eintragen.')
        return out
    _tenants(lines, ctx, out)
    _unit(lines, ctx, out)
    _dates(lines, out)
    _amounts(lines, out)
    _rest(lines, out)
    if not out.fields and not out.notes:
        out.notes.append('Aus dem Vertrag ließ sich nichts sicher lesen. Die Angaben bitte selbst eintragen.')
    return out
