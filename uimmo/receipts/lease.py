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
property manager's paper.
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

_NUMBER = re.compile(r'(?<![\d.,])(\d{1,3}(?:\.\d{3})+|\d{1,7})(,\d{2}(?!\d)|[.,][-–—]{1,2})?(?![\d.]\d)')
_CURRENCY_BEFORE = re.compile(r'(?:€|eur|euro)\s*$')
_CURRENCY_AFTER = re.compile(r'\s*(?:€|eur\b|euro\b)')
_NO_MONEY_AFTER = re.compile(r'\s*(?:m²|m2\b|qm\b|m³|%|v\.\s?h|prozent|kwh)')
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
    ('total', 0, r'gesamtmiete|gesamtbetrag|gesamtsumme|bruttomiete|warmmiete|insgesamt|' + _WORD + r'gesamt' + _END
                 + r'|' + _WORD + r'summe' + _END),
    ('deposit', 0, r'(?:miet)?kaution\w*|mietsicherheit\w*|sicherheitsleistung\w*'),
)]
# words between the name of an amount and the amount that make it something else
_NOT_THIS = re.compile(r'j(?:ä|ae)hrlich|pro jahr|im jahr|vorjahr|erh(?:ö|oe)h|je m|pro m|;')
_INCLUSIVE = re.compile(r'einschlie(?:ß|ss)lich|inklusive|inkl\.|pauschalmiete|warm')
_STEPPED = re.compile(r'staffelmiete|staffelmietvereinbarung|indexmiete')

_TENANT = re.compile(_WORD + r'(?:haupt)?mieter(?:\(?/?-?in(?:nen)?\)?|n)?' + _END)
_LANDLORD = re.compile(r'vermieter(?:\(?/?-?in(?:nen)?\)?|n)?' + _END)
_NO_NAME = frozenset({'den', 'dem', 'eheleuten', 'genannt', 'nachfolgend', 'sowie', 'geb', 'geboren', 'wohnhaft'})
_SALUTATIONS = {'herr': 'Herr', 'herrn': 'Herr', 'frau': 'Frau', 'familie': 'Familie', 'firma': 'Firma'}
_BEFORE_A_NAME = frozenset({'den', 'dem', 'der', 'die', 'an', 'eheleute', 'eheleuten', 'mieter', 'mieterin', 'mietern'})
_TITLE = re.compile(r'(?:dr|prof|dipl|ing|med|jur|rer|nat|phil)\.(?:-?\w+\.)*', re.IGNORECASE)
_PARTICLES = frozenset({'von', 'vom', 'van', 'der', 'den', 'dem', 'de', 'zu', 'zum', 'zur', 'ten', 'ter', 'da', 'di', 'del',
                        'della', 'dos', 'du', 'la', 'le'})
_COMPANY = re.compile(r'(?<!\w)(?:GmbH|GMBH|mbH|AG|UG|KG|OHG|oHG|GbR|SE|eG|e\.\s?K\.?|e\.\s?V\.?|e\.\s?Kfm\.|e\.\s?Kfr\.)(?!\w)')
_AFTER_A_NAME = re.compile(r',|\(|\b(?:geb|geboren|wohnhaft|bisher|derzeit|vertreten|beide)\b', re.IGNORECASE)
_NEXT_NAME = re.compile(r'\s+(?:und|sowie)\s+|\s*[&;]\s*|(?<![\w.])\d\.\s+(?=[^\W\d_])')
_NO_PERSON = re.compile(r'^(?:am|an|auf|bei|im|in|unter)$|(?:stra(?:ß|ss)e|str\.?|weg|platz|gasse|allee)$', re.IGNORECASE)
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
    currency or the dash of "880,-": "3 Zimmer" and "§ 5" are none, and neither is "88,00 m²"."""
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


def _without_brackets(low: str) -> str:
    """The line with what stands in round brackets blanked out, same length: "(inkl. Heizkosten)"
    explains the word before it and names no amount of its own."""
    return re.sub(r'\([^()]{0,200}\)', lambda found: ' ' * len(found.group(0)), low)


def _labels_in(low: str) -> list:
    """``(start, end, kind, rank)`` of the words for amounts in a line, the longer word where two overlap."""
    found = [(m.start(), m.end(), kind, rank) for kind, rank, pattern in _LABELS for m in pattern.finditer(low[:2000])]
    out = []
    for hit in sorted(found, key=lambda hit: (hit[0] - hit[1], hit[0])):          # the longest first
        if not any(hit[0] < other[1] and other[0] < hit[1] for other in out):
            out.append(hit)
    return sorted(out)


def _amounts(lines: list, out: LeaseReading) -> None:
    """The amounts of the lease: each the first amount directly behind the word that names it."""
    candidates, inclusive = [], False
    waiting, stacked = None, False            # a word at the end of the line before, still without its amount
    for line in lines:
        low = line.lower()
        labels = _labels_in(_without_brackets(low))
        events = sorted([(start, 'label', (end, kind, rank)) for start, end, kind, rank in labels]
                        + [(start, 'money', (end, cents)) for start, end, cents in _money_in(low)])
        current, since = (waiting, 0) if waiting and not stacked else (None, 0)
        carried = current is not None
        for start, what, data in events:
            if what == 'label':
                current, since, carried = (data[1], data[2], line), data[0], False
                continue
            if current is None:
                continue
            kind, rank, label_line = current
            gap = low[since:start]
            current = None
            if len(gap) > MAX_GAP or _NOT_THIS.search(gap) or '(' in gap and ')' not in gap:
                continue
            if kind == 'cold' and rank == 1 and _INCLUSIVE.search(low):
                inclusive = True
                continue
            candidates.append((kind, rank, data[1], line if not carried else f'{label_line} {line}'))
        ends_with_word = current is not None and not carried
        stacked = ends_with_word and waiting is not None      # word below word: a table read column by column
        waiting = current if ends_with_word else None
        if ends_with_word and any(what == 'money' for _, what, _ in events):
            waiting = None                                    # the line had amounts of its own: nothing is carried on

    def best(kind):
        found = [c for c in candidates if c[0] == kind]
        return min(found, key=lambda c: c[1]) if found else None

    for kind, name in (('cold', 'cold_rent'), ('operating', 'operating_advance'), ('heating', 'heating_advance'),
                       ('deposit', 'deposit')):
        hit = best(kind)
        if hit:
            out.set(name, hit[2], hit[3])
    both = best('both')
    if both:
        out.fields.pop('heating_advance', None)
        out.set('operating_advance', both[2], both[3])
        out.notes.append('Betriebs- und Heizkosten stehen im Vertrag in einem Betrag. Er steht hier bei den Betriebskosten.')
    extras = {}
    for kind, _, cents, quote in candidates:
        if kind == 'other':
            extras.setdefault(quote, cents)
    if extras:
        out.set('other', sum(extras.values()), ' | '.join(extras))
    total = best('total')
    cold = out.get('cold_rent')
    if cold is None and inclusive:
        out.notes.append('Die Miete steht im Vertrag einschließlich Nebenkosten. Die Kaltmiete bitte selbst eintragen.')
    if total:
        out.total_cents = total[2]
        parts = sum(out.get(name, 0) for name in ('cold_rent', 'operating_advance', 'heating_advance', 'other'))
        if cold is None:
            if not inclusive:
                out.notes.append(f'Gelesen wurde nur die Gesamtmiete ({money.fmt(total[2])}). Wie sie sich aufteilt, '
                                 'bitte selbst eintragen.')
        elif parts == total[2]:
            out.sums_ok = True
        else:
            out.sums_ok = False
            out.notes.append(f'Die Gesamtmiete des Vertrags ({money.fmt(total[2])}) ist nicht die Summe der gelesenen '
                             f'Beträge ({money.fmt(parts)}). Bitte prüfen.')
    if any(_STEPPED.search(line.lower()) for line in lines):
        out.notes.append('Der Vertrag enthält eine Staffel- oder Indexmiete. Spätere Miethöhen bitte selbst eintragen.')


def _tenant_block(head: str) -> str:
    """The part of the top of a contract that names the tenants, or ''.

    Either behind the word ("Mieter: Ida Brandt, …") or before it, between the landlords and the
    word ("… - Vermieter - und Ida Brandt, … - Mieter -")."""
    low = head.lower()
    tenant = _TENANT.search(low)
    if not tenant:
        return ''
    landlord = _LANDLORD.search(low)
    after = re.match(r'\s*[:]\s*', low[tenant.end():])
    starts_line = not low[:tenant.start()].rsplit('\n', 1)[-1].strip(' \t-–—(„"0123456789.)')
    if starts_line and after:
        begin = tenant.end() + after.end()
        stop = _BLOCK_END.search(low, begin)
        return head[begin:min(stop.start() if stop else len(head), begin + MAX_BLOCK)]
    if landlord and landlord.end() <= tenant.start() and tenant.start() - landlord.end() <= MAX_BLOCK:
        return head[landlord.end():tenant.start()]
    return ''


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


def _tenants(lines: list, ctx, out: LeaseReading) -> None:
    block = _tenant_block('\n'.join(lines[:HEAD_LINES]))
    shown = ' '.join(re.sub(r'^[\s,;:.\-–—()„“"]*(?:genannt\W*)?(?:und\s+)?|[\s,;:\-–—(„“"]*(?:nachfolgend|im folgenden)?'
                            r'[\s„“"(\-–—]*$', '', block, flags=re.IGNORECASE).split())[:200]
    if len(tokens(shown)) < 1:
        out.notes.append('Wer mietet, steht nicht an erkennbarer Stelle im Vertrag. Die Mieter bitte selbst wählen.')
        return
    out.tenant_text, out.people = shown, people_in(shown)
    words, plain = tokens(block), f' {fold(block)} '
    found = []
    for contact in ctx.contacts:
        name = fold(contacts.display_name(contact))
        if not contact['Tokens'] or name in ctx.own_names:
            continue                                        # an owner is the landlord, whatever the block says
        if (len(contact['Tokens']) >= 2 and contact['Tokens'] <= words) or f' {name} ' in plain:
            last = fold(contact['Company'] or contact['LastName']).split()
            first = fold(contact['FirstName']).split()
            at = min((plain.find(f' {word} ') for word in first + last if f' {word} ' in plain), default=0)
            found.append((at, contact['ID']))
    if found:
        out.set('tenants', [contact_id for _, contact_id in sorted(found)][:3], shown)
        known = set().union(*(c['Tokens'] for c in ctx.contacts if c['ID'] in {contact_id for _, contact_id in found}))
        if tokens(shown.split(',')[0]) - known - _NO_NAME:
            out.notes.append(f'{NAMED}„{shown}“. Nicht zu jedem Namen gibt es einen Kontakt.')
    else:
        out.notes.append(f'{NAMED}„{shown}“. Dazu gibt es noch keinen Kontakt.')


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
