# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Read what a paper to a tenant says about the rent to come.

The yearly statement ends with it ("Ihre neue Vorauszahlung beträgt ab dem 01.07.2024 165,00 €"), a letter about
nothing else says it as well. ``read`` looks for three things: from which day on, how much, and what for - the whole
rent, or one of its parts. What it was before and by how much it changes are read along, for they tell whether the
rest was read right.

Such a paper is full of other numbers: the costs of a year, the advances paid in it, what is left to pay by a certain
day. So an amount counts only where the paper says that it is a new one: with a word ("neue", "künftig", "auf") or with
the day from which on it holds, and that day lies after the time the paper settles. What stands within that time is
history, and an amount for a year is none for a month.

What cannot be told for certain is left out or said in a note. Which rent follows from it is decided where the rent
before is known (:mod:`uimmo.rent_changes`).

An old statement is often a scan, and its numbers have the usual slips: a blank behind the comma, a letter for a digit, a
euro sign that became a C. Those are put right (``_mended``), but no digit ever becomes another one. An amount that still
cannot be read is no reason to take the others for the whole: a note says that one is missing (:data:`UNREAD`).
"""
import re
from dataclasses import dataclass, field, replace

from ..util import MONTHS, add_months, parse_date, to_date
from .lease import _IN_BRACKETS, _PER_AREA, _money_in, _without
from .rules import _DATE, _RANGE, _lines

MAX_UNIT = 1500                 # characters of one sentence
MAX_QUOTE = 240                 # characters of the words shown for an amount
MAX_ROWS = 14                   # lines below a heading that may belong to it
MAX_FOUND = 3000                # amounts of a paper that are looked at; a statement has some dozens
NEAR = 5                        # sentences between an amount and the day it holds from
LATE = 45                       # days a day without its year may lie before the paper
MAX_LATER = 36                  # months after the period of a statement in which its new advance begins

#: the parts of a rent. 'advance': both advances in one sum, or one of them and the paper does not say which;
#: 'rent': "Miete", which may be the cold rent or the whole; 'pay': "zahlen Sie monatlich …", which may be the whole or
#: the advances. The last two need the rent before to be told apart.
PARTS = {'cold': 'Kaltmiete', 'rent': 'Miete', 'operating': 'Betriebskosten-Vorauszahlung',
         'heating': 'Heizkosten-Vorauszahlung', 'advance': 'Vorauszahlung', 'other': 'Sonstiges', 'pay': 'Monatliche Zahlung'}

# ── words. All patterns are for the plain text: lower case, umlauts written out ──────────────────────────────

_PLAIN = str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'ß': 'ss'})
_NO, _END = r'(?<![a-z])', r'(?![a-z])'
#: words a scan has without the dots of their umlauts, "kunftig 165,00 €"
_DOTTED = {'uberweis': 'ueberweis', 'erhoh': 'erhoeh', 'kunftig': 'kuenftig', 'zukunftig': 'zukuenftig', 'gultig': 'gueltig', 'betragt': 'betraegt',
           'anderung': 'aenderung', 'andert': 'aendert', 'andern': 'aendern', 'geandert': 'geaendert', 'verandert': 'veraendert', 'abschlage': 'abschlaege',
           'zuschlage': 'zuschlaege', 'ermassig': 'ermaessig', 'nachste': 'naechste', 'fallig': 'faellig', 'ruckstand': 'rueckstand', 'fur': 'fuer',
           'jahrlich': 'jaehrlich', 'gegenwartig': 'gegenwaertig', 'hohe': 'hoehe'}
_BARE = re.compile(r'(?:uberweis|(?:zu)?kunftig|erhoh|gultig|betragt' + _END + r'|(?:ver|ge)andert|abschlage|zuschlage|ermassig|nachste|fallig|'
                   r'ruckstand|jahrlich|gegenwartig|' + _NO + r'(?:anderung|andert' + _END + '|andern' + _END + '|fur' + _END + '|hohe' + _END + '))')
_EURO = r'\s*(?:€|euro?' + _END + r')?'
# "Betriebs- und Heizkosten"; behind the hyphen any short word is that "und", however a scan has it
_COSTS, _HEAT, _AND = r'(?:betriebs|neben)', r'heiz(?:ungs)?', r'(?:\s*-?\s*(?:und|u\.|/|&|\+)\s*|\s?-\s+[a-z]{2,4}\s+)'
_PAID, _NO_BILL = r'\s*-?\s*(?:voraus|abschlags?)-?zahlung\w*', r'(?!\s?-?\w*abrechnung)\w*'
#: (kind, whether the word alone says that it is paid month by month, pattern); the longest one counts
_LABELS = [(kind, monthly, re.compile(pattern)) for kind, monthly, pattern in (
    ('advance', True, _COSTS + r'(?:kosten)?' + _AND + _HEAT + 'kosten' + _PAID),
    ('advance', False, _COSTS + r'(?:kosten)?' + _AND + _HEAT + 'kosten' + _NO_BILL
     + '|' + _HEAT + r'(?:kosten)?' + _AND + _COSTS + 'kosten' + _NO_BILL
     # the first word of the two as a scan may have it, "Betrieos- und Heizkosten"; only that of the water goes with the heating
     + '|' + _NO + r'[a-z]{5,40}+(?<!wasser)\s?-\s?(?:und|u\.|&)\s?' + _HEAT + 'kosten' + _NO_BILL),
    ('advance', True, _NO + r'(?:(?:voraus|abschlags?|akonto)\s?-?zahlung\w*|abschl(?:ag|aeg)\w*|vz' + _END + ')'),
    ('heating', True, _HEAT + 'kosten' + _PAID + '|' + _NO + r'hk\s?-?\s?(?:vz' + _END + r'|vorauszahlung\w*)|'
     r'vorauszahlung\w*\s+(?:(?:auf|fuer)\s+(?:die\s+)?)?(?:heiz|waerme|hk' + _END + r')\w*'),
    ('heating', False, _HEAT + 'kosten' + _NO_BILL + '|' + _NO + r'(?:heizung|heiz\s*-?\s*und\s+warmwasser' + _NO_BILL
     + r'|(?:fern)?waerme(?:kosten)?)' + _END),
    ('operating', True, _COSTS + 'kosten(?:' + _PAID + r'|pauschale\w*)|' + _NO + r'[bn]k\s?-?\s?(?:vz' + _END + r'|vorauszahlung\w*)|'
     r'vorauszahlung\w*\s+(?:(?:auf|fuer)\s+(?:die\s+)?)?(?:(?:kalten?\s+)?' + _COSTS + 'kosten' + _NO_BILL + '|[bn]k' + _END + ')'),
    ('operating', False, _COSTS + 'kosten' + _NO_BILL + '|' + _NO + '[bn]k' + _END),
    ('cold', True, r'(?:netto\s?-?\s?)?kaltmiete' + _END + '|' + _NO + r'(?:grund|netto)\s?-?miete' + _END
     + '|' + _NO + r'miete\s*[(,]?\s*(?:netto|kalt)' + _END),
    ('rent', True, _NO + r'(?:monats|wohnungs|wohnraum)?miet(?:e|zins)' + _END),
    ('other', True, _NO + r'(?:miete\s+)?(?:(?:tief)?garage|(?:pkw\s?-?\s?)?stellpl(?:atz|aetz)|carport)\w*|'
     r'zuschl(?:ag|aeg)\w*|(?:einbau)?kueche\w*|' + _NO + 'sonstiges' + _END),
    ('total', True, r'(?:gesamt|brutto|warm)\s?-?miet(?:e|zins)\w*|miete\s*\(?(?:gesamt|brutto|warm|insgesamt)' + _END
     + r'|miete\s+(?:inkl|einschl|incl)\w*\.?(?:\s+(?:der|aller|die))?\s+[a-z]*(?:kosten|vorauszahlung)\w*|'
     r'gesamt\s?-?(?:zahlung|rate|betrag)\w*|zahlbetrag|'
     + _NO + r'(?:monatlich\w*|mtl\.?)\s+(?:zahlung|zahlbetrag|zahlungsbetrag|gesamtbetrag|belastung)\w*'),
    ('pay', True, r'dauerauftra\w*|ueberweis\w*|' + _NO + r'(?:zu\s+(?:zahlen|entrichten)|zahlen\s+sie|zahlst\s+du|zahle)' + _END),
    ('sum', False, _NO + r'(?:(?:zwischen)?summe|(?:ins)?gesamt|zusammen|macht)' + _END + '|='),
    # what is no rent to come, though it stands beside such words
    ('none', False, r'(?:nach|rest|zu)zahlung\w*|nachforderung\w*|guthaben\w*|(?:rueck)?erstatt\w*|rueckzahl\w*|saldo|'
     r'rueckst(?:and|aend)\w*|verzug\w*|mahn\w*|raten(?:zahlung|plan)\w*|in\s+raten|'
     + _NO + r'(?:rest(?:betrag|schuld)?|(?:ihr\s+)?anteil|differenzbetrag)' + _END
     + r'|(?:miet)?kaution\w*|mietsicherheit\w*|sicherheitsleistung\w*|gesamtkosten|kostenanteil\w*|abrechnungsbetrag|'
     r'mit\s+(?:der|ihrer|deiner|den)\s+(?:\w+\s+)?(?:miete|mietzahlung|monatsmiete)' + _END
     + r'|(?:gezahlte|geleistete|bezahlte)[nrs]?\s+[a-z]*(?:vorauszahlung|abschl(?:ag|aeg)|miete)\w*'),
)]
_ADVANCES = ('operating', 'heating', 'advance', 'sum', '')
_WHICH_RENT = re.compile(r'warm|kalt|netto|brutto|gesamt')
_WITH_HEATING = re.compile(r'\s*\(?\s*(?:inkl|einschl|incl)\w*\.?\s+(?:der\s+)?heiz')
_JOINED = re.compile(r'\s*\(?(?:[+&,/]|und|sowie|nebst|plus|inkl\w*\.?|einschl\w*\.?|zzgl\.?|zuzuegl\w*\.?)\s*'
                     r'(?:die\s+|der\s+|mtl\.?\s+|monatlich\w*\s+)?')
_INCLUDED = re.compile(_NO + r'(?:davon|hiervon|darin|darunter|inkl\w*|einschl\w*)')
_BESIDE = re.compile(r'\s*(?:€|euro?)?\s*\(?\s*(?:(?:fuer|an|als|je|im|pro|die|der|den|das|monat|monatlich\w*|mtl\.?|neue[nrsm]?|'
                     r'kuenftig\w*|ihre[nr]?)\s+)*')

#: what an amount is, by the last such word before it
_ROLE = re.compile(
    _NO + r'(?:(?P<old>bisher\w*|bislang|derzeit\w*|gegenwaertig\w*|alt(?:e[nrsm]?)?|statt|anstatt|anstelle|vorher\w*|zuletzt|'
    r'urspruenglich\w*|bis\s+(?:zum\s+)?' + _DATE.pattern + r')|(?P<new>neu(?:e[nrsm]?)?|kuenftig\w*|zukuenftig\w*|nunmehr\w*|dann|somit)|'
    r'(?P<more>differenz|unterschied|(?:ver)?aenderung|erhoehung|mehrbetrag|anpassung|mehr))' + _END)
_FILL = (r'(?:\s|euro?' + _END + r'|€|ca\.?|rund|monatlich\w*|mtl\.?|insgesamt|dann|nunmehr|jetzt|nun|neu|kuenftig|jeweils|je|einen|den|'
         r'betrag|von|:)*$')
_TO = re.compile(_NO + 'auf' + _FILL)
_BY = re.compile(_NO + r'(?:um|differenz|unterschied|(?:ver)?aenderung|erhoehung|mehrbetrag|ermaessigung|senkung|minderung)'
                 r'(?:\s+betraegt)?' + _FILL)
_OF = re.compile(_NO + r'von(?:\s|euro?' + _END + r'|€|bisher\w*|derzeit\w*|zurzeit|zuletzt|monatlich\w*|mtl\.?|insgesamt)*$')
_THEN_TO = re.compile(r'[^.;]{0,120}?' + _NO + 'auf' + _END)
_AFTER = re.compile(_EURO + r'\s*\(?\s*(?:(?P<old>bisher\w*|alt|vorher)|(?P<new>neu|kuenftig))' + _END + r'(?!\s*:?\s*(?:€|euro?)?\s*\d)')
_MORE_AFTER = re.compile(_EURO + r'\s*(?:monatlich\s+|im\s+monat\s+)?(?:mehr|hoeher|weniger|niedriger)' + _END)
_LESS = re.compile(r'verringer|senk|gesunken|reduzier|ermaessig|herabgesetz|herabsetz|weniger|niedriger|minder')
_YEARLY = re.compile(r'(?:jaehrlich\w*|(?:im|pro|je|/)\s*jahr' + _END + r'|jahres(?:betrag|summe|vorauszahlung|kosten)\w*|p\.\s?a\.)'
                     r'(?!\s*\d)[^\d]*$')
_YEARLY_AFTER = re.compile(_EURO + r'\s*(?:(?:im|pro|je|/)\s*jahr' + _END + r'|jaehrlich|p\.\s?a\.|'
                           r'(?:[:/÷]|geteilt\s+durch|verteilt\s+auf)\s*(?:12|zwoelf))')
_TIMES = re.compile(r'(?<![\d.,])\d{1,2}\s*(?:x|×|\*|mal|mon(?:ate?|\.)?\s*(?:x|×|a|à|zu(?:\s+je)?|je))\s*(?:€|euro?)?\s*$')     # "12 x 140,00 €"
_YEAR = re.compile(r'(?<![\d.,])20\d\d(?![\d.,]\d|\d|\s*(?:€|eur))')
_YEAR_FIRST = re.compile(r'20\d\d\s*(?:€|euro?' + _END + r')\s*\d')
_CURRENCY_LAST = re.compile(r'(?:[a-z]\s|[:|]\s?|(?<![\d.,])20\d\d\s?)(?:€|euro?)$')
_MONTHLY = re.compile(r'monatlich|mtl|(?:im|pro|je|/)\s*monat' + _END)

#: that a sentence is about the rent to come, and not about the year behind
_NEW = re.compile(_NO + r'(?:neu(?:e[nrsm]?)?' + _END + r'|kuenftig|zukuenftig|nunmehr|(?:miet|voraus\w*)?(?:erhoeh|anpass)|angepass|anzupass|'
                  r'passen|angeh|anheb|heben|steig|senk|gesenk|verringer|reduzier|ermaessig|her(?:ab|auf)gesetz|festgesetz|festgelegt|'
                  r'setzen|aender|geaender)')
_ABOUT = re.compile(r'miet|zahl(?:en|ung|bar)|abschl(?:ag|aeg)|nebenkosten|betriebskosten|heizkosten|monatlich|dauerauftr|ueberweis|betrag|betraeg')
_SAME = re.compile(r'(?:voraus|abschlags?)zahlung\w*[^.]{0,80}(?:unveraendert|bleib(?:t|en)|weiterhin|beibehalten)|'
                   r'(?:unveraendert|weiterhin)[^.]{0,60}(?:voraus|abschlags?)zahlung|(?:keine|nicht)[^.]{0,40}(?:anpass|angepass)|'
                   r'anpass[^.]{0,60}' + _NO + 'nicht' + _END)
#: that a sentence tells of the time behind, and says so by itself
_PAST = re.compile(r'abrechnungs-?(?:zeitraum|jahr|periode)|vorjahr|(?:letzten|vergangenen|abgelaufenen|vorigen)\s+jahr|'
                   r'(?:erhoeh|anpass|aender|senk|verringer)ten' + _END
                   + '|' + _NO + r'(?:stieg(?:en)?|sank(?:en)?|betrug(?:en)?|gestiegen|gesunken|geleistet\w*|gezahlt\w*)' + _END)
_FRESH = re.compile(_NO + r'(?:neu(?:e[nrsm]?)?|kuenftig\w*|zukuenftig\w*|nunmehr\w*)' + _END)
#: what may stand in a row that takes its meaning from the heading above it
_PLAIN_ROW = re.compile(r'(?:[\s|:;,.=()/€-]|\d|(?:euro?|betrag|betraegt|monatlich\w*|mtl|monat\w*|im|pro|je|ab|dem|zum|seit|neu\w*|kuenftig\w*|'
                        r'bisher\w*|alt\w*|von|auf|um|dann|geteilt|durch|nur|noch|jeweils|statt|'
                        + '|'.join(sorted(name.translate(_PLAIN) for name in MONTHS)) + ')' + _END + ')*')
_PLAIN_WORD = re.compile(r'(?:euro?|betrag|betraegt|monatlich\w*|monat\w*|neu\w*|kuenftig\w*|bisher\w*|alt\w*)' + _END)
_OTHER_MATTER = re.compile(r'bankverbindung|kontoverbindung|(?:neues|anderes)\s+konto|hausverwaltung|anschrift|adresse|sprechzeit|telefon|'
                           r'zaehler|vertrag\s+mit|hausmeister|versicherung')

# ── numbers of a scan ────────────────────────────────────────────────────────

UNREAD = 'Neben der neuen Miete steht ein Betrag, der sich nicht lesen oder zuordnen lässt. Bitte mit dem Dokument vergleichen.'
_DIGITS = str.maketrans('OolI|', '00111')
_IS_MONEY = r'(?=\s?(?:€|EUR|Euro|eur))'
_NUMBER = r'(?<![\d.,])(\d{1,3}(?:\.\d{3})*+)'


_STREET = r'(?:gasse|stra(?:ß|ss)e|str\.|weg|platz|allee|ring|damm|ufer|haus|hof|markt|nr\.?|nummer|wohnung|whg\.?|we)'
_ADDRESS = re.compile(_STREET + ' ?$', re.IGNORECASE)


def _as_digits(found) -> str:
    return found.group(0).translate(_DIGITS)


def _with_its_sign(found) -> str:
    """The euro sign for a C or an E behind a number, but not in "Ufergasse 12 C"."""
    return found.group(0) if _ADDRESS.search(found.string[max(0, found.start() - 12):found.start()]) else f'{found.group(1)} €'


#: pattern and what takes its place, one after the other, for a line (``_lines``: no longer than 300 characters). A run of digits is
#: taken as a whole, from its beginning and without a second try: a line made to keep the search busy does not
_SLIPS = [(re.compile(pattern), put) for pattern, put in (
    (r"^(?:[.'|_»«•·*]{1,2} (?=\w)|- (?=[^\W\d_]))", ''),                                     # a speck before the line
    (r'(?<![\w|.,])(?=[OolI|.,]*\d)[\dOolI|]++(?:[.,] ?[\dOolI|]++)++(?!\w)', _as_digits),    # "O1.07.2024", "1l5,00"
    (r'(?<![\w|.,])[OolI|]*\d[\dOolI|]*+(?=,[-–]|\s?(?:€|EUR|Euro|eur))', _as_digits),        # "16O,- €"
    (r'(?<!\w)2[0Oo][\dOolI|]{2}(?!\w)', _as_digits),                                         # "07/2O24"
    (r'(?<!\d)([0-3]?\d) ?\. ?([01]?\d) ?\. ?((?:20|19)\d\d)(?!\d)', r'\1.\2.\3'),            # "01. 07 .2024"
    (_NUMBER + r', (\d\d)(?!\d)' + _IS_MONEY, r'\1,\2'),                                      # "145, 00 €"
    (_NUMBER + r', (00)(?!\d|[.,]\d)', r'\1,\2'),
    (r'(?:(?<=[^\W\d_])|(?<=\.20\d\d)) (\d{1,3})\. (\d{3}(?:[.,]\d\d|' + _IS_MONEY + '))', r' \1.\2'),       # "Kosten 1. 866,26"
    (_NUMBER + r'\.(\d\d)(?!\d)' + _IS_MONEY, r'\1,\2'),                                      # "145.00 €"
    (r'(?<=€) ?(\d{1,3}(?:\.\d{3})*)\.(\d\d)(?!\d|\.\d)', r' \1,\2'),                         # "€ 145.00"
    (r'(?<=EUR|uro) (\d{1,3}(?:\.\d{3})*)\.(\d\d)(?!\d|\.\d)', r' \1,\2'),
    (r'(?<![\d.,])(\d{2,3})\.(00)(?!\d|[.,]\d)', r'\1,\2'),
    (r'(?<![\d.,])(\d{1,3}(?:\.\d{3})*,\d\d|\d{2,4}) ?[CE](?=[\s.,;)]|$)', _with_its_sign),   # "145,00 C"
)]
#: numbers that are no amounts, wherever they stand
_NO_AMOUNT = re.compile('|'.join((
    r'(?<![\d.,])0,00(?!\d)', _RANGE.pattern, _DATE.pattern, r'(?<![\d.,])(?:19|20)\d\d(?!\d)',
    r'(?<!§)§{1,2} ?\d{1,4}[a-z]?(?: (?:abs|satz|nr|s)\.? ?\d{1,3}){0,3}', r'(?<![\d.,])\d[\d.,]*+\s?(?:%|v\.\s?h|m²|m2|m³|qm|kwh)',
    r'(?<!\d)(?:0?[1-9]|1[0-2])\s?/\s?(?:20)?\d\d(?!\d)', r'(?<!\d)\d{1,2}\.(?=\s?[a-z]|\s?$)',
    r'(?<!\d)\d{1,2}\s?(?:x|×|\*|mal|monat\w{0,3}|tage?n?|wochen?|personen)' + _END,
    r'(?:' + _STREET + r'|seite|blatt|anlage)\s?\d{1,5}(?:\s?[a-z](?![a-z]))?')), re.IGNORECASE)
#: a row of a list with a number that has no currency, or none that can be read
_NAKED_ROW = re.compile(r'[a-z][a-z .()/-]{3,60}\s\d{1,4}(?:[.,]\d\d)?(?:\s?[a-z])?')
_ZERO = re.compile(r'(?<![\d.,])0,00(?!\d)')
_A_NUMBER = re.compile(r'\d\d|\d\s?[.,]')

# ── days ─────────────────────────────────────────────────────────────────────

_NAMES = {**{name.translate(_PLAIN): number for name, number in MONTHS.items()}, 'jan': 1, 'feb': 2, 'mrz': 3, 'apr': 4, 'jun': 6, 'jul': 7, 'aug': 8,
          'sep': 9, 'sept': 9, 'okt': 10, 'nov': 11, 'dez': 12}
_NAME = '|'.join(sorted(_NAMES, key=len, reverse=True))
_START = re.compile(
    _NO + r'(?P<word>ab|seit|beginn|start|mit\s+wirkung\s+(?:zum|vom|ab)|'
    r'(?:gueltig|wirksam|gilt|gelten|beginnend|erst(?:mals|malig))(?:\s+(?:zahlbar|faellig))?\s+(?:ab|zum|am|mit|fuer|seit)|'
    r'zum|am|per|vom)\s*[:|]?\s*(?:(?:dem|den|der|die|zum|monat|miete|zahlung|rate)\s+){0,3}(?:(?P<full>' + _DATE.pattern + r')'
    r'|(?P<name>' + _NAME + r')\.?\s+(?P<name_year>20\d\d)(?!\d)'
    r'|(?P<month>0?[1-9]|1[0-2])\s?(?:[/.]\s?(?P<month_year>20\d\d)|/\s?(?P<month_two>\d\d))(?!\w|[.,/]\d)'
    r'|(?P<short_day>[12]\d|3[01]|0?[1-9])\.\s?(?P<short_month>1[0-2]|0?[1-9])\.(?!\s?(?:20)?\d\d(?!\d|,|\s*(?:€|eur)))'
    r'|(?:(?P<named_day>[12]\d|3[01]|0?[1-9])\.\s?)?(?P<named>' + _NAME + ')' + _END
    + r'|(?:kalenderjahr\s+|jahr\s+)?(?P<year>20\d\d)(?!\d|[.,/-]\d|\s*(?:€|euro?))'
    r'|(?P<next>sofort|(?:ueber)?naechste[nrs]?\s+(?:monat|ersten|miet|zahlung)\w*|(?:kommende|(?:darauf)?folgende)[nrs]?\s+monat\w*|'
    r'folgemonat\w*))')
_OFTEN = ('zum', 'am', 'per', 'vom')                                # these stand before many a day, see ``_starts_in``
_UNTIL = re.compile(r'\s*(?:-|–|—|bis(?!\s+auf))\s*(?:zum\s+)?\d')

# ── how the lines of a paper go together ─────────────────────────────────────

_OPEN_END = re.compile(
    _NO + r'(?:ab|auf|um|von|vom|zum|zur|zu|am|im|in|an|bei|mit|fuer|bis|und|oder|sowie|der|die|das|dem|den|des|eine?[nrsm]?|ihre?[nrsm]?|'
    r'unsere?[nrsm]?|neue[nrsm]?|monatlich\w*|kuenftig\w*|betraegt|betragen|wird|werden|ist|sind|hoehe|sie|wir|bitte|jeweils|dann|somit|'
    r'daher|deshalb|insgesamt|als|statt|bisher|je|pro)$')
_GREETING = re.compile(r'(?:sehr\s+geehrte|guten\s+tag|liebe|hallo)[^.]*,$')
_BROKEN = re.compile(r'[a-zäöüß]-$')
# a full stop that ends a sentence, and not "inkl. Nebenkosten", "Abs. 4", "zum 1. Juli"
_STOP = re.compile(r'(?:(?<=[a-zäöüß]{4})(?<!inkl)(?<!zzgl)(?<!exkl)(?<!abzgl)(?<!einschl)(?<!monatl)(?<!jährl)(?<!zuzügl)|'
                   r'(?<=,\d\d)|(?<=€)|(?<=eur)|(?<=20\d\d)|(?<=\)))\s?[.!?;]\s+(?=[^\s\d])')


@dataclass
class Adjustment:
    """What a paper says about the rent to come. ``new``, ``old`` and ``more`` hold cents a month by part (:data:`PARTS`):
    what it will be, what it was, and by how much it changes; ``old`` and ``more`` know the 'total' as well."""
    start: str = None               # ISO day from which on it holds
    start_sure: bool = False        # the paper names that day with its year
    new: dict = field(default_factory=dict)
    old: dict = field(default_factory=dict)
    more: dict = field(default_factory=dict)
    total: int = None               # the whole new rent of a month
    quotes: dict = field(default_factory=dict)      # 'start', 'total' or a part -> the words of the paper
    notes: list = field(default_factory=list)
    stays: bool = False             # the paper says that nothing changes

    @property
    def says_how_much(self) -> bool:
        return bool(self.new or self.more or self.total is not None)


@dataclass
class _Unit:
    """One sentence, or one row of a table: its words as they are, and ``low`` to look for words in."""
    text: str
    number: int
    low: str = ''

    def __post_init__(self):
        self.low = _without(_PER_AREA, _plain(self.text)[:MAX_UNIT * 2])


@dataclass
class _Found:
    """An amount and what the words around it make of it."""
    unit: int
    cents: int
    role: str                       # 'new', 'old', 'more', 'year', 'part' of a sum above; '' if nothing is said about it
    kind: str = ''                  # of _LABELS, '' without a word
    monthly: bool = False           # it is paid month by month, by the word for it or by the sentence
    said_monthly: bool = False      # and the sentence says so
    start: tuple = None             # the day it holds from: (ISO day, sure, quote)
    quote: str = ''
    strong: bool = False            # new by a word or a day of its own, not only because it stands below such a heading
    included: bool = False          # it is a part of the amount before: "165,00 €, davon Heizkosten 70,00 €"


@dataclass
class _Heading:
    """What stands above rows and holds for each of them."""
    unit: int
    start: tuple = None
    columns: list = field(default_factory=list)     # what the columns of a table hold: 'old', 'new', 'more'
    kind: str = ''
    monthly: bool = False
    whole: int = None               # the rows are the parts of this sum
    rows: int = 0
    said_monthly: bool = False
    closed: bool = False            # it has an amount itself: only the rows right below it go on
    waits: tuple = None             # (unit, kind) of a row whose amount is still to come: it may stand in the next line


def _plain(text: str) -> str:
    return _BARE.sub(lambda found: _DOTTED[found.group(0)], text.lower().translate(_PLAIN))


def _amounts(low: str) -> list:
    """``(start, end, cents)`` of the amounts of money. The year in "ab Juli 2024 € 165,00" is none, and neither is the end of
    "1s5,00": a letter among the digits hides one."""
    return [amount for amount in _money_in(low) if not _YEAR_FIRST.match(low, amount[0]) and not _in_pieces(low, *amount[:2])]


def _in_pieces(low: str, first: int, last: int) -> bool:
    """Is a number only what is left of one with a letter in it, or the end of "1. 050,00"?"""
    before, after = low[max(0, first - 4):first], low[last:last + 3]
    return bool(re.match(r'0\d', low[first:first + 2])) or before[-1:].isalpha() and not before.endswith(('eur', 'euro')) \
        or after[:1].isalpha() and not after.startswith(('eur', 'x', 'm'))


# ── the lines of a paper as sentences and rows ───────────────────────────────

def _goes_on(before: str, line: str, stacked: bool) -> bool:
    """Does what one line says go on in the next? A letter breaks its lines anywhere, a table does not. ``stacked``: the
    line before stands below another one without an amount, as in a table that was read column by column."""
    plain, following = _plain(before), _plain(line)
    if re.search(r'(?<!\d)\d{1,2}\.$', plain) and re.match(r'(?:\d|' + _NAME + ')', following):
        return True                                             # "ab dem 1." / "Juli 2024"
    if plain.endswith(('.', '!', '?', ':', ';', '|')) or _GREETING.match(plain):
        return False
    if plain.endswith((',', '-', '–', '(', '+', '/')) or _OPEN_END.search(plain) or re.match(r'(?:und|sowie|zuzueglich|zzgl\.?)\s', following):
        return True
    has_money, words = bool(_amounts(plain)), before.split()
    if '|' in plain or any(len(each.split()) <= 10 and not _amounts(each) and _columns(each, []) for each in (plain, following)):
        return False                                            # the heading of a table
    prose = len(words) >= 6 and sum(word[:1].islower() for word in words) >= 3
    if line[:1].islower():
        # "Heizkosten 70,00 €" / "zu zahlen 645,00 €" are two rows, "von 140,00 €" / "auf 165,00 € an" is one sentence
        both = has_money and len(_amounts(following))
        return prose or not both or not _labels_in(following) and max(both, len(_amounts(plain))) < 2
    if re.search(r'\d$', plain) and re.match(r'(?:€|euro?' + _END + r')(?!\s*\d)', following):
        return True                                             # "um 25,00" / "Euro auf 165,00 Euro"
    if _CURRENCY_LAST.search(plain) and following[:1].isdigit():
        return True                                             # "ab Juli 2024 EUR" / "165,00"
    if re.match(r'(?:\(|€|eur|\d)', following):
        return prose or not (has_money or stacked) and len(words) <= 8 and bool(_amounts(following) or _DATE.match(following))
    return prose


def _sentences(text: str) -> list:
    low, out, begin = text.lower(), [], 0
    for stop in _STOP.finditer(low) if len(low) == len(text) else ():
        out.append(text[begin:stop.end()].strip())
        begin = stop.end()
    return [part for part in [*out, text[begin:].strip()] if part]


def _units(text: str) -> list:
    """The text in pieces that say one thing each: whole sentences, however the paper breaks its lines, and rows of tables."""
    joined, before, stacked = [], '', False
    for line in map(_mended, _lines(text)):
        if joined and len(joined[-1]) < MAX_UNIT and _goes_on(before, line, stacked):
            # a word the paper broke in two, but not "Betriebs-" / "und Heizkosten"
            broken = _BROKEN.search(joined[-1]) and line[:1].islower() and not re.match(r'(?:und|oder|u\.|bzw)', line)
            joined[-1] = joined[-1][:-1] + line if broken else f'{joined[-1]} {line}'
            stacked = False
        else:
            stacked = bool(before) and len(before.split()) <= 4 and not _amounts(_plain(before))
            joined.append(line)
        before = line
    return [_Unit(sentence, number) for number, sentence in enumerate(each for whole in joined for each in _sentences(whole))]


# ── words and days in a sentence ─────────────────────────────────────────────

def _labels_in(low: str) -> list:
    """``(start, end, kind, monthly)`` of the words for amounts, the longer one where two overlap. What stands in brackets
    without an amount, "(inkl. Heizkosten)", explains the word before it."""
    open_part = _IN_BRACKETS.sub(lambda found: found.group(0) if _amounts(found.group(0)) or _WHICH_RENT.search(found.group(0))
                                 else ' ' * len(found.group(0)), low)
    hits = [(m.start(), m.end(), kind, monthly) for kind, monthly, pattern in _LABELS for m in pattern.finditer(open_part)]
    out = []
    for first, last, kind, monthly in sorted(hits, key=lambda hit: (hit[0] - hit[1], hit[0])):
        if not any(first < other[1] and other[0] < last for other in out):
            out.append((first, last, 'advance' if kind == 'operating' and _WITH_HEATING.match(low, last) else kind, monthly))
    return sorted(out)


def _day_of(found, today: str) -> tuple:
    """``(ISO day, whether the paper names it with its year)`` of a hit of ``_START``, or ``(None, False)``."""
    parts = found.groupdict()
    if parts['full']:
        return parse_date(parts['full']), True
    if parts['name']:
        return f"{parts['name_year']}-{_NAMES[parts['name']]:02d}-01", True
    if parts['month']:
        return f"{parts['month_year'] or '20' + parts['month_two']}-{int(parts['month']):02d}-01", True
    if parts['year']:
        return f"{parts['year']}-01-01", True
    if not today:
        return None, False
    if parts['next']:
        return add_months(today, 2 if parts['next'].startswith('ueber') else 1), False
    # a day without its year: the first one after the paper, or a little before it
    month = _NAMES[parts['named']] if parts['named'] else int(parts['short_month'])
    for year in range(int(today[:4]) - 1, int(today[:4]) + 2):
        day = to_date(f"{year}-{month:02d}-{int(parts['short_day'] or parts['named_day'] or 1):02d}")
        if day and (day - to_date(today)).days >= -LATE:
            return day.isoformat(), False
    return None, False


def _is_row(low: str) -> bool:
    """Is this a row of a table, and not a sentence of a letter?"""
    words = len(re.findall(r'[a-z]{2,}', low))
    return words <= 2 or words <= 9 and not low.endswith(('.', '!', '?'))


def _tells_of_before(low: str, after: str, today: str) -> bool:
    """Does a sentence speak of the time behind: by its words, or by a year up to the end of what the paper settles?"""
    last = int(after[:4]) if after else int(today[:4]) - 1 if today else 0
    return bool(_PAST.search(low)) or any(int(year) <= last for year in _YEAR.findall(low))


def _starts_in(low: str, about_new: bool, after: str, today: str) -> tuple:
    """``([(place, ISO day, sure)], history)``: the days from which on something holds. ``history``: the sentence names a day
    as well that lies in the time before, up to ``after``, the end of what the paper settles; or a time with an end."""
    ranges, out, history = [found.span() for found in _RANGE.finditer(low)], [], False
    for found in _START.finditer(low):
        if any(first < found.end() and found.start() < last for first, last in ranges) or _UNTIL.match(low, found.end()):
            history = True
            continue
        (day, sure), word = _day_of(found, today), found.group('word')
        if not day or word == 'vom' and not re.match(r'\s+an' + _END, low[found.end():]):
            continue
        if word in _OFTEN[:3] and (not about_new or day[8:] != '01' or re.search(r'bis\s*$', low[:found.start()])):
            continue                                            # "zahlbar bis zum 15.08.2024"
        if day <= after or day > add_months(after, MAX_LATER) if after else today and day < add_months(today, -3):
            history = True
            continue
        out.append((found.start(), day, sure))
    return out, history


def _columns(low: str, starts: list) -> list:
    """What the columns of a table hold by its heading, in their order; empty if it is none."""
    marks, out = [(found.start(), found.lastgroup) for found in _ROLE.finditer(low)], []
    if 'new' not in (role for _, role in marks):                # "bisher | ab 01.07.2024", but not "Miete ab 01.07.2024 | bisher | neu"
        marks += [(place, 'new') for place, *_ in starts]
    for _, role in sorted(marks):
        if role not in out[-1:]:
            out.append(role)
    return out if len(set(out)) == len(out) and {'old', 'new'} <= set(out) else []


def _role(gap: str, tail: str, dated: bool) -> str:
    """What an amount is by the words before it (``gap``) and behind it, '' if they do not say. ``dated``: among the
    words before it is the day from which on it holds."""
    if _YEARLY.search(gap) or _YEARLY_AFTER.match(tail) or _TIMES.search(gap):
        return 'year'
    behind = _AFTER.match(tail)
    if behind:
        return behind.lastgroup
    if _MORE_AFTER.match(tail) or _BY.search(gap):
        return 'more'
    if _TO.search(gap):
        return 'new'
    if _OF.search(gap) and _THEN_TO.match(tail):
        return 'old'
    last = [found.lastgroup for found in _ROLE.finditer(gap)][-1:]
    return 'new' if last == ['new'] else 'old' if last == ['old'] and not dated else ''


def _kind_of(low: str, labels: list, used: set, begin: int, place: int, end: int, following: int, inherited: tuple) -> tuple:
    """``(kind, monthly)`` of the amount from ``place`` to ``end``: by the word before it, else what the amount before it
    was for (``inherited``: "von 140,00 € auf 165,00 €"), else by the word right behind it ("165,00 € Nebenkosten");
    ``('', False)`` without any. ``begin`` and ``following``: where the amounts beside it stand."""
    before = [label for label in labels if begin <= label[0] and label[1] <= place and label[0] not in used]
    if before:
        together = [before[-1]]
        for label in reversed(before[:-1]):
            if not _JOINED.fullmatch(low[label[1]:together[-1][0]]):
                break
            together.append(label)
        used.update(label[0] for label in before)
        kinds, monthly = {label[2] for label in together}, any(label[3] for label in together)
        if kinds & {'cold', 'rent'} and kinds & {'operating', 'heating', 'advance'}:
            return 'total', True                                # "Miete und Nebenkosten: 645,00 €"
        if before[-1][2] != 'pay':
            return ('advance', monthly) if kinds == {'operating', 'heating'} else before[-1][2:]
    if inherited and not before:
        return inherited
    behind = next((label for label in labels if end <= label[0] < following and label[0] not in used), None)
    if behind and _BESIDE.fullmatch(low[end:behind[0]]):
        used.add(behind[0])
        return behind[2:]
    return before[-1][2:] if before else ('', False)


def _mended(line: str) -> str:
    """A line with the usual slips of a scan in its numbers put right."""
    for pattern, put in _SLIPS:
        line = pattern.sub(put, line)
    return line


def _lacks_one(low: str, money: list, labels: list) -> bool:
    """Does a word for a part of the rent stand before a number that is none that can be read?"""
    first = min((end for _, end, kind, _ in labels if kind in PARTS or kind == 'total'), default=None)
    if first is None:
        return False
    rest = _without(_NO_AMOUNT, low)
    for begin, end, _ in money:
        rest = rest[:begin] + ' ' * (end - begin) + rest[end:]
    return bool(_A_NUMBER.search(rest, first))


# ── what the amounts of a paper are ──────────────────────────────────────────

def _found_in(units: list, after: str, today: str) -> tuple:
    """``(amounts, days, unread)``: every amount with what the words around it make of it, and the days from which on the rent
    to come may hold, as sentences without an amount name them: ``[(unit, ISO day, sure, quote)]``. ``unread``: the units where
    something about the rent to come cannot be read or has no name."""
    out, days, unread, heading = [], [], set(), None
    for unit in units:
        if len(out) > MAX_FOUND:
            break
        low, money, labels = unit.low, _amounts(unit.low), _labels_in(unit.low)
        about_new, about = bool(_NEW.search(low)), bool(_ABOUT.search(low))
        starts, history = _starts_in(low, about_new or bool(heading) and _is_row(low), after, today)
        start = (*starts[0][1:], unit.text) if starts else None
        if _SAME.search(low) and not start:
            heading = None
            continue
        if (starts or about_new or heading) and _lacks_one(low, money, labels):
            unread.add(unit.number)
        waited = heading.waits if heading else None
        if waited:
            heading.waits = None
            if not money or labels or not _PLAIN_ROW.fullmatch(low):
                unread.add(waited[0])                           # "Heizkosten", and its amount is gone
                waited = None
        if not money:
            columns = _columns(low, starts)
            if columns or (starts or about_new) and about or starts and len(low.split()) <= 4:
                named = next((label[2:] for label in reversed(labels) if label[2] not in ('none', 'sum')), ('', False))
                heading = _Heading(unit.number, start or (heading.start if heading else None), columns, *named,
                                   said_monthly=bool(_MONTHLY.search(low)))
            elif heading and (heading.closed or len(low.split()) > 8 or labels and labels[0][2] == 'none'):
                heading = None
            elif heading:
                heading.start = heading.start or start          # "bisher | neu ab" and the day in the line below
                heading.rows += 1
                if len(labels) == 1 and labels[0][2] in PARTS and len(low.split()) <= 3 and not starts:
                    heading.waits = (unit.number, labels[0][2])
                elif _NAKED_ROW.fullmatch(_without(_NO_AMOUNT, low).strip()):
                    unread.add(unit.number)                     # "Betrlebskoslen 95"
            if start and (about or about_new or len(low.split()) <= 5) and not _OTHER_MATTER.search(low):
                days.append((unit.number, *start))
            continue
        if heading and heading.rows >= MAX_ROWS:
            heading = None
        past = _tells_of_before(low, after, today)
        close = heading and not history and not past and (_is_row(low) or not heading.closed and heading.unit == unit.number - 1
                                                          and any(label[3] and label[2] != 'pay' for label in labels))
        if close and heading.columns and len(money) == len(heading.columns):
            row = _row(unit, money, labels, heading, waited and waited[1])
            if row is None:
                unread.add(unit.number)
            out += row or []
            heading.rows += 1
            continue
        here = _in_sentence(unit, money, labels, starts, history or past and not _FRESH.search(low), heading if close else None)
        for one in here if waited and close else ():
            one.kind = waited[1]
        out += here
        nameless = any(one.role in ('', 'new', 'part') and not one.kind for one in here)
        if close and heading.columns and len(money) + len(_ZERO.findall(low)) < len(heading.columns) or nameless and (
                close or any(one.role == 'new' and one.kind in PARTS and one.start for one in here)):
            unread.add(unit.number)
        whole = next((one for one in here if one.role == 'new' and one.kind in ('total', 'rent', 'sum') and one.start and one.strong), None)
        if whole:
            heading = _Heading(unit.number, whole.start, whole=whole.cents)
        elif start and any(one.role == 'new' and one.kind in PARTS for one in here) and not low.endswith('.'):
            heading = _Heading(unit.number, start, closed=True)
        elif starts or history or past or not _is_row(low):
            heading = None
        elif heading:
            heading.rows += 1
    if heading and heading.waits:
        unread.add(heading.waits[0])
    return out, days, unread


def _row(unit: _Unit, money: list, labels: list, heading: _Heading, waited: str):
    """The amounts of a row by the columns of its table. None for one that nobody can place: it has a name that is none of a
    rent, or old and difference do not give new. ``waited``: what the row is for by the line above it."""
    cents = {role: amount[2] for role, amount in zip(heading.columns, money, strict=True)}
    own = (waited, True) if waited else next((label[2:] for label in reversed(labels) if label[1] <= money[0][0]), None)
    kind, monthly = own or (heading.kind, heading.monthly)
    if kind == 'none' or _YEARLY.search(unit.low[:money[0][0]]):
        return []
    if not own and re.search(r'[a-z]{3}', _without(_PLAIN_WORD, unit.low[:money[0][0]])):
        return None
    if 'more' in cents:
        if abs(cents['new'] - cents['old']) != cents['more']:
            return None
        cents['more'] = cents['new'] - cents['old']
    return [_Found(unit.number, amount, role, kind, monthly, start=heading.start, quote=_around(unit.text, money[0][0]), strong=True)
            for role, amount in cents.items()]


def _in_sentence(unit: _Unit, money: list, labels: list, starts: list, history: bool, heading) -> list:
    """The amounts of a sentence, or of a row whose table has no columns. ``history``: it tells of the time behind."""
    low, out, used, begin, before = unit.low, [], set(), 0, None
    for place, (first, last, cents) in enumerate(money):
        following = money[place + 1][0] if place + 1 < len(money) else len(low)
        role = _role(low[begin:first], low[last:], any(begin <= start[0] < first for start in starts))
        inherited = (before.kind, before.monthly) if before and before.role not in ('', role) and before.kind not in ('', 'sum') else None
        kind, monthly = _kind_of(low, labels, used, begin, first, last, following, role and inherited)
        if not kind and inherited:
            kind, monthly = inherited                           # "1.980,00 € im Jahr, ab 01.07.2024 monatlich 165,00 €"
        if before and before.kind == 'rent' and _INCLUDED.search(low[begin:first]):
            before.kind = 'total'                               # "Miete 645,00 €, davon Nebenkosten 165,00 €"
        own = next((start for start in reversed(starts) if start[0] < first), starts[0] if starts else None)
        strong = role == 'new' or bool(own)
        if role == '' and own:
            role = 'new'
        elif role == '' and heading:
            role = 'new' if heading.whole is None else 'part'
        elif role in ('new', 'more') and history and not own:
            role = 'old' if role == 'new' else ''               # "ab 01.03.2023 neu 140,00 €", and the paper settles 2023
        if role == 'more' and _LESS.search(low):
            cents = -cents
        if heading and not kind and not own and _PLAIN_ROW.fullmatch(low):
            kind = heading.kind
        start = (*own[1:], unit.text) if own else heading.start if heading and role in ('new', 'more') else None
        said = bool(_MONTHLY.search(low)) or bool(heading and heading.said_monthly)
        before = _Found(unit.number, cents, role, kind, said or monthly or bool(heading and heading.monthly), said, start,
                        _around(unit.text, first), strong, bool(_INCLUDED.search(low[begin:first])))
        out.append(before)
        begin = last
    if history and not starts:                                  # "bis zum 30.06.2023 120,00 €, ab dem 01.07.2023 130,00 €"
        for one in out[:-1]:
            one.role = '' if one.role == 'old' else one.role
    named = {label[2] for label in labels} & set(PARTS) - {'pay'}
    for one in out:
        if one.kind == 'pay' and len(named) == 1:               # "zahlen Sie 165,00 € statt 140,00 € Nebenkosten"
            one.kind, = named
    return out


def _around(text: str, place: int) -> str:
    """The words around a place, at most ``MAX_QUOTE`` characters, to show where an amount stands."""
    if len(text) <= MAX_QUOTE:
        return text
    begin = max(0, min(place - MAX_QUOTE * 2 // 3, len(text) - MAX_QUOTE))
    return f'… {text[begin:begin + MAX_QUOTE]} …'


# ── what follows from them ───────────────────────────────────────────────────

def _beside(units) -> set:
    """The sentences that stand near one of these."""
    return {unit + away for unit in units for away in range(-NEAR, NEAR + 1)}


def read(text: str, period_to: str = None, today: str = None) -> Adjustment:
    """What the text of a paper says about the rent to come. ``period_to``: the last day of the time the paper settles, if it
    settles one; ``today``: the day of the paper."""
    out, units = Adjustment(), _units(text or '')
    found, days, unread = _found_in(units, period_to, today)
    new = _without_yearly([one for one in found if one.role == 'new' and one.kind != 'none'])
    new += _parts_of(found, new)
    dated = _beside({day[0] for day in days} | {one.unit for one in new if one.start})
    new = [one for one in new if one.kind and (one.start or one.strong and one.monthly or one.unit in dated)]
    starts = sorted({one.start[0] for one in new if one.start})
    if len(starts) > 1:
        out.notes.append('Das Dokument nennt mehrere Zeitpunkte für eine neue Miete. Gelesen ist der erste, bitte prüfen.')
        new = [one for one in new if not one.start or one.start[0] == starts[0]]
    more = [one for one in found if one.role == 'more' and one.kind not in ('', 'none') and one.start
            and one.start[0] in (starts[:1] or [one.start[0]])]
    _set_start(out, new + more, days)
    _set_amounts(out, new, more, [one for one in found if one.role == 'old'])
    if out.says_how_much and unread & _beside({one.unit for one in new + more}):
        out.notes.append(UNREAD)
    if not out.says_how_much and any(_SAME.search(unit.low) for unit in units):
        out.stays, out.start, out.start_sure, out.quotes = True, None, False, {}
    return out


def _without_yearly(new: list) -> list:
    """Without the amounts for a year: what is twelve times another new advance, as in "1.980,00 €, im Monat also 165,00 €"."""
    said = {(one.unit, one.cents) for one in new if one.kind in _ADVANCES}
    yearly = {cents for unit, cents in said if any(month > 0 and abs(cents - 12 * month) <= 12 and (unit + away, month) in said
                                                   for month in range(cents // 12 - 1, cents // 12 + 3) for away in range(-NEAR, NEAR + 1))}
    return [one for one in new if one.said_monthly or one.cents not in yearly]


def _parts_of(found: list, new: list) -> list:
    """The rows below a new whole rent that add up to it: its parts, "Kaltmiete 480,00 €" below "ab … 645,00 €"."""
    out, parts = [], [one for one in found if one.role == 'part' and one.kind in PARTS]
    for whole in new if parts else ():
        rows, total = [], 0
        for one in parts:
            if one.unit > whole.unit:
                rows.append(one)
                total += one.cents
            if total >= whole.cents:
                break
        if len(rows) > 1 and total == whole.cents:
            whole.kind = 'total'
            out += [replace(one, role='new', monthly=True, start=whole.start, strong=True) for one in rows]
    return out


def _set_start(out: Adjustment, amounts: list, days: list) -> None:
    dated = [one.start for one in amounts if one.start]
    if dated:
        out.start, out.start_sure, quote = dated[0]
    else:
        close = _beside({one.unit for one in amounts})
        near = [day for day in days if not amounts or day[0] in close]
        if len({day[1] for day in near}) > 1 and amounts:
            out.notes.append('Ab wann die neue Miete gilt, sagt das Dokument nicht eindeutig.')
        if len({day[1] for day in near}) != 1:
            return
        _, out.start, out.start_sure, quote = near[0]
    out.quotes['start'] = _around(quote, 0)
    if not out.start_sure:
        out.notes.append('Der Tag steht nicht mit seinem Jahr im Dokument. Er ist aus dessen Datum abgeleitet.')


def _only(amounts: list, what: str, notes: list):
    """The one amount all of them say; what is new by its own words comes before what only stands below a heading. None and
    a note where they say different things."""
    chosen = [one for one in amounts if one.strong] or amounts
    if len({one.cents for one in chosen}) == 1:
        return chosen[0]
    if chosen:
        notes.append(f'{what}: Das Dokument nennt mehrere Beträge. Bitte selbst eintragen.')
    return None


def _set_amounts(out: Adjustment, new: list, more: list, old: list) -> None:
    for kind, name in PARTS.items():
        one = _only([each for each in new if each.kind == kind], name, out.notes)
        if one:
            out.new[kind], out.quotes[kind] = one.cents, one.quote
    single = {kind: out.new[kind] for kind in ('operating', 'heating') if kind in out.new}
    if out.new.get('advance') in (*single.values(), sum(single.values())):
        _drop(out, 'advance')                                   # the same sum, once with its name and once without
    elif 'advance' in out.new and len(single) == 1 and out.new['advance'] > sum(single.values()) \
            and any(one.included and one.kind in single for one in new):
        (known, cents), = single.items()                        # "165,00 €, davon für Heizkosten 70,00 €"
        other = 'heating' if known == 'operating' else 'operating'
        out.new[other], out.quotes[other] = out.new.pop('advance') - cents, out.quotes.pop('advance')
    elif 'advance' in out.new and single:
        out.notes.append('Die neuen Vorauszahlungen passen nicht zu ihrer Summe. Bitte prüfen.')
    whole = _only([one for one in new if one.kind == 'total'], 'Gesamtmiete', out.notes)
    for kind in ('pay', 'rent'):                                # both may stand for the whole
        rest = sum(cents for other, cents in out.new.items() if other != kind)
        cents = out.new.get(kind)
        if cents and (cents in (rest, whole and whole.cents) or kind == 'pay' and not whole and cents > rest > 0):
            whole = whole or next(one for one in new if one.kind == kind and one.cents == cents)
            _drop(out, kind)
    parts, has_rent = sum(out.new.values()), bool({'cold', 'rent'} & set(out.new))
    sums = [one for one in new if one.kind == 'sum']
    if not whole and has_rent and len(out.new) > 1:
        whole = next((one for one in sums if one.cents == parts), None)
    elif not whole and not out.new and sums:
        whole = _only(sums, 'Gesamtmiete', out.notes)
    if whole:
        out.total, out.quotes['total'] = whole.cents, whole.quote
        if has_rent and len(out.new) > 1 and parts != whole.cents:
            out.notes.append('Die neuen Beträge ergeben zusammen nicht die Gesamtmiete des Dokuments. Bitte prüfen.')
        elif 'rent' in out.new and len(out.new) > 1 and 'cold' not in out.new:
            out.new['cold'], out.quotes['cold'] = out.new.pop('rent'), out.quotes.pop('rent')
    for amounts, target in ((old, out.old), (more, out.more)):
        for kind in (*PARTS, 'total'):
            said = {one.cents: one.quote for one in amounts if one.kind == kind}
            if len(said) == 1:
                (target[kind], quote), = said.items()
                if target is out.more:
                    out.quotes.setdefault(kind, quote)
    for kind, cents in out.more.items():
        now, then = out.total if kind == 'total' else out.new.get(kind), out.old.get(kind)
        if None not in (now, then) and then + cents != now:
            out.notes.append(f"{PARTS.get(kind, 'Gesamtmiete')}: Der bisherige Betrag und die Änderung ergeben nicht den neuen. "
                             'Bitte prüfen.')


def _drop(out: Adjustment, kind: str) -> None:
    out.new.pop(kind)
    out.quotes.pop(kind)
