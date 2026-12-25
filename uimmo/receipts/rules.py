# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Read a receipt with fixed rules. Fast, local, always the same answer.

``read_text`` takes the text of a document and what the client already knows (its properties,
contacts, cost types, own accounts) and returns a *reading*: for each field a value, the line
it was taken from and where the value comes from. A reading is an offer, not the content of
the receipt: the page shows it with its quotes, and the user confirms or corrects it.

The rules are deliberately cautious. A field that cannot be read with some confidence stays
empty, and everything doubtful is said in ``notes``. An empty field costs the user a few
keystrokes; a wrong amount that looks right costs trust.
"""
import os
import re
from dataclasses import dataclass, field

from .. import contacts, money, properties
from ..util import MONTHS, find_ibans, fold, keyword_count, parse_date, squeeze, tokens

HEAD_LINES = 30
MAX_LINES = 4000
MAX_LINE = 300

_AMOUNT = re.compile(r"(?<![0-9.,])-?(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+),[0-9]{2}(?![0-9])")
_MONTH_NAMES = '|'.join(sorted({name for name in MONTHS if name.isalpha()}, key=len, reverse=True))
_DATE = re.compile(r'(?<![0-9.])(?:[0-3]?[0-9]\. ?[01]?[0-9]\. ?(?:20|19)?[0-9]{2}|[0-3]?[0-9]\.? (?:'
                   + _MONTH_NAMES + r') (?:20|19)[0-9]{2}|(?:20|19)[0-9]{2}-[01][0-9]-[0-3][0-9])(?![0-9])',
                   re.IGNORECASE)
_RANGE = re.compile(r'(' + _DATE.pattern + r')\s*(?:-|–|—|bis(?: zum)?| bis einschl(?:ießlich|\.)?)\s*('
                    + _DATE.pattern + r')', re.IGNORECASE)
_YEAR_LABEL = re.compile(r'(?:kalenderjahr|abrechnungsjahr|veranlagungsjahr|beitragsjahr|wirtschaftsjahr|'
                         r'f(?:ü|ue)r das jahr|jahresabrechnung|jahr)\s*:?\s*((?:20|19)[0-9]{2})(?![0-9])', re.IGNORECASE)

# words that make a "Jahresabrechnung" the statement of a condominium and not the yearly bill of a utility
_WEG_WORDS = ('wohnungseigentuemer', 'miteigentumsanteil', 'hausgeld', 'wohngeld', 'eigentuemergemeinschaft')
_STATEMENT_TITLES = ('hausgeldabrechnung', 'wohngeldabrechnung', 'jahresabrechnung', 'einzelabrechnung')

# What kind of document it is: (type code, words of which one must appear near the top, further
# words of which one must appear anywhere). Order matters: the first match wins.
_KINDS = [
    ('heating', ('heizkostenabrechnung',), ()),
    ('operating_statement', ('nebenkostenabrechnung', 'betriebskostenabrechnung'), ()),
    ('weg_statement', ('hausgeldabrechnung', 'jahresabrechnung der wohnungseigentuemer', 'wohngeldabrechnung'), ()),
    ('weg_statement', ('jahresabrechnung', 'einzelabrechnung'), _WEG_WORDS),
    ('budget', ('wirtschaftsplan',), ()),
    ('lease', ('mietvertrag',), ()),              # or a paper about one, see _about_a_lease
    ('handover', ('uebergabeprotokoll', 'wohnungsuebergabe'), ()),
    ('energy_certificate', ('energieausweis',), ()),
    ('land_register', ('grundbuchauszug', 'grundbuch von'), ()),
    ('partition', ('teilungserklaerung',), ()),
    ('bank_statement', ('kontoauszug',), ()),
    ('receipt', ('kassenbon', 'kassenbeleg', 'kassenzettel', 'kundenbeleg', 'quittung', 'rueckgeld'), ()),   # see _receipt_word
    ('notice', ('bescheid', 'grundbesitzabgaben', 'festsetzung'), ()),
    ('insurance', ('versicherungsschein', 'beitragsrechnung', 'versicherung'), ('beitrag', 'praemie')),
    ('water', ('wasser',), ('abrechnung', 'rechnung', 'verbrauch')),
    ('energy', ('strom', 'erdgas', 'gasabrechnung', 'energie'), ('abrechnung', 'verbrauch', 'kwh')),
    ('invoice', ('rechnung', 'invoice'), ()),
]
_RECEIPT = re.compile(r'kassenbon|kassenbeleg|kassenzettel|kundenbeleg|(?<![a-z])quittung|rueckgeld')
_ASKS = re.compile(r'(?<!be)rechnung|bescheid|mahnung')             # the title of a paper that asks for a payment

# A contract says what is paid, a bill asks for it. What makes a paper a contract is a title with "vertrag" or a policy,
# above any other title and without the marks of a bill or a letter. In doubt a paper is the bill: one taken for a contract
# would wait for no payment, and nobody would miss it.
_CONTRACT = re.compile(r'(?<![a-z])(?:[a-z]{3,}vertrag(?![a-z])|vertrag (?:ueber|zwischen|fuer|zur|zum)(?![a-z])'
                       r'|versicherungsschein(?! (?:nr|nummer))(?![a-z]))')
_OTHER_TITLES = re.compile(r'(?<!be)rechnung|bescheid|mahnung|quittung|kassenbon|wirtschaftsplan|teilungserklaerung|protokoll|'
                           r'kontoauszug|grundbuch|energieausweis|kuendigung|angebot')
_NO_CONTRACT = re.compile(r'rechnungs? ?(?:nummer|nr|datum|betrag)(?![a-z])|beitragsrechnung|sehr geehrte')
_MENTIONED = re.compile(r'(?<![a-z])(?:laut|lt|gemaess|zum|aus|vom|im|am|mit|nach|des|dem|den|der|eine?[mns]?|keine?n?|'
                        r'ihre?[mnrs]?|unsere?[mnrs]?|unser) $')
_DEVICE_RENTED = re.compile(r'[a-z]*(?:geraete|zaehler|melder|fahrzeug)mietvertrag')

# Many papers name a tenancy agreement without being one: a notice, a protocol, a bill. The word that stands first
# says what the paper is; '' leaves it to the kinds further down in _KINDS.
_ABOUT_A_LEASE = (
    ('handover', re.compile(r'uebergabeprotokoll|wohnungsuebergabe|abnahmeprotokoll')),
    ('letter', re.compile(r'kuendigung|mieterhoehung|mietanpassung|mietaufhebung')),
    ('', re.compile(r'(?<![a-z])(?:rechnung(?:s(?:nummer|nr|datum))?|quittung)(?![a-z])')),
)

# Lines that name the amount to pay. Rank 1 beats rank 2; within a rank the last line wins,
# because totals stand below their parts.
_TOTAL_LABELS = [
    (1, ('zu zahlender betrag', 'zu zahlen', 'zahlbetrag', 'rechnungsbetrag', 'gesamtbetrag', 'endbetrag', 'endsumme',
         'gesamtsumme', 'bruttobetrag', 'summe brutto', 'gesamt brutto', 'betrag brutto', 'rechnungssumme',
         'nachzahlung', 'jahresbetrag', 'jahresbeitrag', 'gesamtbeitrag', 'zu zahlender beitrag', 'forderung',
         'faelliger betrag', 'gesamtforderung', 'zahlungsbetrag', 'ueberweisungsbetrag', 'noch zu zahlen')),
    (2, ('brutto', 'summe', 'gesamt', 'total', 'betrag')),
]
_NOT_TOTAL = ('netto', 'zzgl', 'zwischensumme', 'uebertrag', 'vorauszahlung', 'abschlag', 'bereits gezahlt',
              'rabatt', 'skonto')
_LABOR = ('lohnanteil', 'lohnkosten', 'arbeitskosten', 'arbeitslohn', 'anteil arbeit', 'davon lohn',
          'arbeitsleistung', 'haushaltsnahe')
_VAT = re.compile(r'mwst|mehrwertsteuer|umsatzsteuer|(?<![a-z])ust(?![a-z])')
_VAT_RATES = (19, 7, 16, 5)         # the last two: the second half of 2020
_DATE_LABELS = ('rechnungsdatum', 'belegdatum', 'bescheiddatum', 'ausstellungsdatum', 'datum der rechnung',
                'datum des bescheids', 'datum')
_NOT_DOCUMENT_DATE = ('liefer', 'leistung', 'faellig', 'zahlbar', 'valuta', 'geburt', 'zeitraum', 'bis zum',
                      'beginn', 'ablauf', 'gueltig')
_BORN = re.compile(r'(?<![a-z])geb(?:oren)?(?![a-z])')          # "geb. 03.04.1988", but no "Gebäude"
NOTE_DATE = 'Das Datum ist das erste Datum im Kopf des Dokuments, es stand ohne Bezeichnung da.'
NOTE_SEVERAL = 'Mehrere Zeilen kommen als Gesamtbetrag in Frage. Genommen wurde die letzte.'
NOTE_WEAK = 'Der Betrag stand ohne eindeutige Bezeichnung da (nur „Summe“ oder „Betrag“).'
NOTE_LARGEST = 'Kein beschrifteter Gesamtbetrag gefunden. Genommen wurde der größte Betrag des Dokuments.'
NOTE_NEGATIVE = 'Der Betrag ist negativ: Gutschrift oder Guthaben.'
#: what is said about the amount of a bill; at a paper that is none it would only confuse
AMOUNT_NOTES = frozenset({NOTE_SEVERAL, NOTE_WEAK, NOTE_LARGEST, NOTE_NEGATIVE})
_NUMBER_LABELS = [
    r'rechnungs?[\s.-]*(?:nummer|nr)\.?', r'rechnung\s+nr\.?', r'beleg[\s.-]*(?:nummer|nr)\.?',
    r'bescheid[\s.-]*(?:nummer|nr)\.?', r'kassenzeichen', r'buchungszeichen', r'aktenzeichen',
    r'vertragskonto(?:nummer)?', r'vertrags[\s.-]*(?:nummer|nr)\.?', r'versicherungs(?:schein)?[\s.-]*(?:nummer|nr)\.?',
    r'kunden[\s.-]*(?:nummer|nr)\.?', r'invoice\s+no\.?',
]
_NUMBER = re.compile(r'(?:' + '|'.join(f'(?P<l{i}>{label})' for i, label in enumerate(_NUMBER_LABELS))
                     + r')\s*[:#]?\s*(?P<value>[A-Za-z0-9][A-Za-z0-9/_.-]{2,29})', re.IGNORECASE)
_FORMS = re.compile(r'\b(gmbh|ag|ug|kg|ohg|gbr|mbh|e\.k\.|e\.v\.|eg|se|stadtwerke|stadt|gemeinde|amt|zweckverband|'
                    r'versicherung|genossenschaft)\b', re.IGNORECASE)


@dataclass
class Reading:
    """What was read. ``fields[name]`` is ``{'value', 'quote', 'source'}``; names:
    document_type, date, amount (cents), invoice_number, counterparty_name, counterparty_iban,
    contact_id, property_id, cost_type_id, period_from, period_to, labor (cents), vat (cents)."""
    fields: dict = field(default_factory=dict)
    keys: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def set(self, name: str, value, quote: str = '', source: str = 'rule') -> None:
        if value not in (None, ''):
            self.fields[name] = {'value': value, 'quote': quote[:200], 'source': source}

    def get(self, name: str, default=None):
        return self.fields[name]['value'] if name in self.fields else default

    def as_dict(self) -> dict:
        return {'fields': self.fields, 'keys': self.keys, 'notes': self.notes}


class ReadContext:
    """What the client knows already, loaded once per reading run."""

    def __init__(self, db):
        self.db = db
        self.own_ibans = {r['IBAN'] for r in db.q("SELECT IBAN FROM BankAccounts WHERE IBAN <> ''")}
        self.own_names = [fold(n) for n in (db.setting('sender_name'),) if n]
        self.props = properties.tree(db)
        self.cost_types = [dict(r) for r in db.q("SELECT * FROM CostTypes WHERE IsActive = 1 AND Kind = 'expense' "
                                                 'ORDER BY SortOrder')]
        self.contacts = []
        for row in db.q('SELECT * FROM Contacts'):
            contact = dict(row)
            contact['Tokens'] = tokens(contacts.display_name(contact))
            contact['Marks'] = [squeeze(m) for m in contact['MatchText'].split(',') if len(squeeze(m)) >= 4]
            contact['Ibans'] = set(contacts.ibans(db, contact['ID']))
            self.contacts.append(contact)
        for owner in db.q('SELECT DISTINCT c.* FROM Contacts c JOIN Ownerships o ON o.ContactID = c.ID'):
            self.own_names.append(fold(contacts.display_name(owner)))

    def cost_types_of(self, contact_id) -> list:
        """The expense cost types a contact was booked as so far: ``[{CostTypeID, PropertyID}]``,
        the most frequent first; ``PropertyID`` is that of the latest such booking."""
        return [dict(r) for r in self.db.q(
            'SELECT b.CostTypeID, COUNT(*) AS N, (SELECT b2.PropertyID FROM Bookings b2 WHERE b2.ContactID = b.ContactID '
            'AND b2.CostTypeID = b.CostTypeID ORDER BY b2.BookingDate DESC, b2.ID DESC LIMIT 1) AS PropertyID '
            "FROM Bookings b JOIN CostTypes c ON c.ID = b.CostTypeID WHERE b.ContactID = ? AND c.Kind = 'expense' "
            'GROUP BY b.CostTypeID ORDER BY N DESC', (contact_id,))]


def _lines(text: str) -> list:
    out = []
    for raw in text.replace('\u00a0', ' ').replace('\u202f', ' ').splitlines()[:MAX_LINES]:
        line = ' '.join(raw[:MAX_LINE * 2].split())[:MAX_LINE]
        if line:
            out.append(line)
    return out


def _amounts(line: str) -> list:
    found = []
    for match in _AMOUNT.finditer(line):
        try:
            found.append(money.parse(match.group(0)))
        except ValueError:
            continue
    return found


def _about_a_lease(folded: str) -> tuple:
    """``(type code, the word that says it)`` of a folded text that holds the word "Mietvertrag": the agreement
    itself, or a paper about one (see ``_ABOUT_A_LEASE``). Nobody is greeted in an agreement, so "Sehr geehrte"
    makes it a letter wherever it stands."""
    at = folded.find('mietvertrag')
    hits = [(found.start(), code, found.group(0)) for code, pattern in _ABOUT_A_LEASE if (found := pattern.search(folded))]
    first = min((hit for hit in hits if hit[0] < at), default=None)
    if first:
        return first[1], first[2]
    return ('letter', 'sehr geehrte') if 'sehr geehrte' in folded else ('lease', 'mietvertrag')


def _contract_word(folded: str) -> str:
    """The word that makes a folded text a contract other than a tenancy agreement ("wartungsvertrag"), or ''."""
    if _NO_CONTRACT.search(folded):
        return ''
    other = _OTHER_TITLES.search(folded)
    for hit in _CONTRACT.finditer(folded):
        word = hit.group(0)
        if (other and other.start() < hit.start()) or (word.endswith('mietvertrag') and not _DEVICE_RENTED.fullmatch(word)):
            return ''
        if not _MENTIONED.search(folded[:hit.start()]):
            return word
    return ''


def _receipt_word(folded: str) -> str:
    """The word that makes a folded text a receipt, or ''. "Diese Rechnung gilt als Quittung" does not."""
    hit, asks = _RECEIPT.search(folded), _ASKS.search(folded)
    return hit.group(0) if hit and not (asks and asks.start() < hit.start()) else ''


def kind_in_name(filename: str) -> str:
    """What the name of a file calls the paper: a tenancy agreement, another contract, a receipt or a bill; '' for
    everything else. For a scan that nobody could read: its owner has said what it is."""
    folded = fold(os.path.splitext(filename or '')[0])
    if _contract_word(folded):
        return 'contract'
    if 'mietvertrag' in folded:
        return 'lease' if _about_a_lease(folded)[0] == 'lease' else ''
    if _receipt_word(folded):
        return 'receipt'
    return 'invoice' if re.search(r'(?<!ab)(?<!be)rechnung(?![a-z])', folded) else ''


def title_word(quote: str, code: str) -> str:
    """What a contract or a receipt calls itself, for its description: "Wartungsvertrag", "Kassenbon"."""
    wanted, usual = (r'vertrag|versicherungsschein', 'Vertrag') if code == 'contract' else (r'kassen(?:bon|beleg|zettel)|quittung', 'Quittung')
    word = next((word for word in re.findall(r'\w+', quote) if re.search(f'(?:{wanted})$', fold(word))), usual)
    return word.capitalize()


def _kind(reading: Reading, lines: list) -> None:
    head = fold(' '.join(lines[:HEAD_LINES]))
    everything = fold(' '.join(lines))
    contract = _contract_word(head)
    if contract:
        reading.set('document_type', 'contract', next((line for line in lines[:HEAD_LINES] if contract in fold(line)), ''))
        return
    for code, near_top, anywhere in _KINDS:
        hit = next((word for word in near_top if word in head), None)
        if hit and (not anywhere or any(word in everything for word in anywhere)):
            if code == 'lease':
                code, hit = _about_a_lease(head)
                if not code:
                    continue
            if code == 'receipt':
                hit = _receipt_word(head)
                if not hit:
                    continue
            if code == 'invoice' and hit == 'rechnung' and not _ASKS.search(head):
                continue                            # "Wohnflächenberechnung" is no bill
            if code in ('weg_statement', 'budget'):
                # a statement may mention the budget and a budget the last statement: the title comes first
                plan = head.find('wirtschaftsplan')
                titles = [head.find(word) for word in _STATEMENT_TITLES if word in head]
                code, hit = ('budget', 'wirtschaftsplan') if plan >= 0 and (not titles or plan < min(titles)) \
                    else ('weg_statement', hit if hit != 'wirtschaftsplan' else min(
                        (word for word in _STATEMENT_TITLES if word in head), key=head.find))
            if code in ('water', 'energy'):
                # a utility bills both, and its address may say "Wasserwerk": the title decides
                title = next((fold(line) for line in lines[:HEAD_LINES]
                              if 'rechnung' in fold(line) and len(line) < 80), '')
                water = any(word in title for word in ('wasser',))
                power = any(word in title for word in ('strom', 'erdgas', 'gas', 'energie'))
                if water != power:
                    code, hit = ('water', 'wasser') if water else ('energy', next(
                        word for word in ('strom', 'erdgas', 'gas', 'energie') if word in title))
            quote = next((line for line in lines[:HEAD_LINES] if hit in fold(line)), '')
            reading.set('document_type', code, quote)
            return


def _date(reading: Reading, lines: list) -> None:
    for label in _DATE_LABELS:
        for line in lines:
            folded = fold(line)
            # the labels contain no umlauts, so the position in the lower-cased line is the real one
            position = line.lower().find(label)
            if position < 0 or any(word in folded for word in _NOT_DOCUMENT_DATE):
                continue
            for match in _DATE.finditer(line):
                iso = parse_date(match.group(0))
                if iso and match.start() > position:
                    reading.set('date', iso, line)
                    return
    for line in lines[:HEAD_LINES + 10]:
        folded = fold(line)
        if any(word in folded for word in _NOT_DOCUMENT_DATE) or _BORN.search(folded) or _RANGE.search(line):
            continue
        for match in _DATE.finditer(line):
            iso = parse_date(match.group(0))
            if iso:
                reading.set('date', iso, line)
                reading.notes.append(NOTE_DATE)
                return


def _total(reading: Reading, lines: list) -> None:
    candidates = []
    for line in lines:
        folded = fold(line)
        values = _amounts(line)
        if not values:
            continue
        for rank, labels in _TOTAL_LABELS:
            if any(label in folded for label in labels):
                if rank == 2 and any(word in folded for word in _NOT_TOTAL):
                    break
                if rank == 1 and 'netto' in folded and 'brutto' not in folded and 'inkl' not in folded:
                    break
                candidates.append((rank, values[-1], line))
                break
    if candidates:
        best = min(c[0] for c in candidates)
        ranked = [c for c in candidates if c[0] == best]
        _, value, line = ranked[-1]
        if len({c[1] for c in ranked}) > 1:
            reading.notes.append(NOTE_SEVERAL)
        if best == 2 and reading.get('document_type') != 'receipt':        # there the total is called just that
            reading.notes.append(NOTE_WEAK)
    else:
        everything = [(value, line) for line in lines for value in _amounts(line)]
        if not everything:
            return
        value, line = max(everything, key=lambda pair: abs(pair[0]))
        reading.notes.append(NOTE_LARGEST)
    if value < 0:
        reading.notes.append(NOTE_NEGATIVE)
    reading.set('amount', abs(value), line)


def _labor(reading: Reading, lines: list) -> None:
    for line in lines:
        folded = fold(line)
        if any(word in folded for word in _LABOR):
            values = _amounts(line)
            if values:
                reading.set('labor', abs(values[-1]), line)
                return


def _vat(reading: Reading, lines: list) -> None:
    """The tax the total contains. It is taken only where a line names it and its amount is, to the cent, what the total
    contains at one of the rates there are. A bill with two rates does not fit and stays without."""
    if not reading.get('amount'):
        return
    fitting = [money.tax_within(reading.get('amount'), rate) for rate in _VAT_RATES]
    for line in lines:
        for value in map(abs, _amounts(line) if _VAT.search(fold(line)) else ()):
            if value and any(abs(value - cents) <= 1 for cents in fitting):
                reading.set('vat', value, line)
                return


def _numbers(reading: Reading, lines: list) -> None:
    best = None
    for line in lines:
        for match in _NUMBER.finditer(line):
            value = match.group('value').rstrip('.,-')
            if not any(c.isdigit() for c in value) or parse_date(value):
                continue
            if value not in reading.keys:
                reading.keys.append(value)
            rank = next(i for i in range(len(_NUMBER_LABELS)) if match.group(f'l{i}'))
            if best is None or rank < best[0]:
                best = (rank, value, line)
    if best:
        reading.set('invoice_number', best[1], best[2])


def _period(reading: Reading, lines: list) -> None:
    labelled = None
    for line in lines:
        match = _RANGE.search(line)
        if not match:
            continue
        dates = [parse_date(m.group(0)) for m in _DATE.finditer(match.group(0))]
        if len(dates) != 2 or None in dates or dates[0] > dates[1]:
            continue
        folded = fold(line)
        if any(word in folded for word in ('zeitraum', 'abrechnung', 'leistung', 'lieferung', 'verbrauch')):
            labelled = (dates, line)
            break
        labelled = labelled or (dates, line)
    if labelled:
        reading.set('period_from', labelled[0][0], labelled[1])
        reading.set('period_to', labelled[0][1], labelled[1])
        return
    for line in lines:
        match = _YEAR_LABEL.search(line)
        if match:
            reading.set('period_from', f'{match.group(1)}-01-01', line)
            reading.set('period_to', f'{match.group(1)}-12-31', line)
            return


def _counterparty(reading: Reading, lines: list, text: str, ctx: ReadContext) -> None:
    ibans = [iban for iban in find_ibans(text) if iban not in ctx.own_ibans]
    if ibans:
        quote = next((line for line in lines if ibans[0][:8] in line.replace(' ', '')), '')
        reading.set('counterparty_iban', ibans[0], quote)
    ends = lines[:15] + lines[-15:]
    edge_tokens = tokens(' '.join(ends))
    edge_flat = squeeze(' '.join(ends))
    edge_folded = fold(' '.join(ends))
    found = None
    for contact in ctx.contacts:
        if contact['Ibans'] & set(ibans):
            found = (contact, 'Bankverbindung des Kontakts')
            break
    if not found:
        for contact in ctx.contacts:
            if not contact['IsSupplier']:
                continue
            # a single common word is no name; one word counts only as the whole, exact name
            named = (len(contact['Tokens']) >= 2 and contact['Tokens'] <= edge_tokens) or (
                contact['Tokens'] and fold(contacts.display_name(contact)) in edge_folded)
            if named or any(m in edge_flat for m in contact['Marks']):
                found = (contact, 'Name des Kontakts im Dokument')
                break
    if found:
        contact, why = found
        reading.set('contact_id', contact['ID'], why, 'context')
        reading.set('counterparty_name', contacts.display_name(contact), why, 'context')
        return
    for line in lines[:12]:
        folded = fold(line)
        # "EG" in capitals is the ground floor, not a cooperative ("eG")
        if any(form.group(0) != 'EG' for form in _FORMS.finditer(line)) \
                and not any(name and name in folded for name in ctx.own_names):
            name = re.split(r' · | \| | – |, ', line)[0].strip()
            if 3 <= len(name) <= 80:
                reading.set('counterparty_name', name, line)
                return


def _property(reading: Reading, text: str, ctx: ReadContext) -> None:
    named, why = properties.find_mentioned(ctx.props, text)
    if named:
        reading.set('property_id', named['ID'], f'im Dokument genannt: {why}')
        return
    tops = [p for p in ctx.props if not p['Depth'] and p['IsActive']]
    if len(tops) == 1:
        reading.set('property_id', tops[0]['ID'], 'einziges Objekt im Bestand', 'context')


def _keyword_scores(lines: list, ctx: ReadContext) -> dict:
    """``{cost type ID: (score, [keywords])}`` for the cost types whose keywords occur in the text.
    A keyword near the top of the paper counts more."""
    head, body = ' '.join(lines[:HEAD_LINES]), ' '.join(lines)
    flat = squeeze(body)
    found = {}
    for cost_type in ctx.cost_types:
        score, hits = 0, []
        for keyword in (k.strip() for k in cost_type['Keywords'].split(',')):
            mark = squeeze(keyword)
            if len(mark) < 4:
                continue
            count = keyword_count(mark, body) if mark in flat else 0
            if count:
                score += min(count, 5) * len(mark) + (3 * len(mark) if keyword_count(mark, head) else 0)
                hits.append(keyword)
        if score:
            found[cost_type['ID']] = (score, hits)
    return found


def _cost_type(reading: Reading, lines: list, ctx: ReadContext) -> None:
    """The cost type: what this sender was booked as before, and what the words of the paper say.

    A sender with one kind of cost so far keeps it - unless the paper speaks of other things
    only. A sender with several (water and electricity from one utility) gets the one the
    keywords point to. Without history, or against it, the keywords decide alone."""
    scores = _keyword_scores(lines, ctx)
    contact_id = reading.get('contact_id')
    history = ctx.cost_types_of(contact_id) if contact_id else []
    chosen = None
    if len(history) == 1 and (not scores or history[0]['CostTypeID'] in scores):
        chosen = (history[0], 'wie die bisherigen Buchungen dieses Kontakts', 'context')
    elif len(history) > 1:
        known = [h for h in history if h['CostTypeID'] in scores]
        if known:
            best = max(known, key=lambda h: scores[h['CostTypeID']][0])
            chosen = (best, 'Stichwort ' + ', '.join(f'„{k}“' for k in scores[best['CostTypeID']][1][:3])
                      + ' unter den Kostenarten dieses Kontakts', 'context')
    if chosen:
        row, why, source = chosen
        reading.set('cost_type_id', row['CostTypeID'], why, source)
        if row['PropertyID'] and 'property_id' not in reading.fields:
            reading.set('property_id', row['PropertyID'], 'wie die bisherigen Buchungen dieses Kontakts', 'context')
        return
    if scores:
        cost_type_id = max(scores, key=lambda key: scores[key][0])
        reading.set('cost_type_id', cost_type_id, 'Stichwort ' + ', '.join(f'„{k}“' for k in scores[cost_type_id][1][:3]))


def read_text(text: str, ctx: ReadContext) -> Reading:
    """Read the text of one document."""
    reading = Reading()
    lines = _lines(text or '')
    if not lines:
        reading.notes.append('Das Dokument enthält keinen lesbaren Text.')
        return reading
    _kind(reading, lines)
    _date(reading, lines)
    _total(reading, lines)
    _labor(reading, lines)
    _vat(reading, lines)
    _numbers(reading, lines)
    _period(reading, lines)
    _counterparty(reading, lines, text, ctx)
    _property(reading, text, ctx)
    _cost_type(reading, lines, ctx)
    labor, amount = reading.get('labor'), reading.get('amount')
    if labor and amount and labor > amount:
        del reading.fields['labor']
    return reading
