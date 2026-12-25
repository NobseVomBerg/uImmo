# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Made-up statements and letters to a tenant, with what they say about the rent to come known beforehand.

``python -m tests.random_papers <first seed> <count>`` reads ``count`` of them and prints those the reader
(:mod:`uimmo.receipts.adjustment`) got wrong. A paper is put together from the usual sentences in the usual spellings:
costs of a year, advances paid, a sum to pay by a certain day, and somewhere among them the new rent - or none.
Everything in it is invented.
"""
import collections
import random
import re
import sys
import textwrap

from uimmo.receipts import adjustment
from uimmo.util import MONTH_NAMES, add_months

# {s} the day it begins, {adv} the new advance, {oldadv}, {diff}, {op} and {heat} its parts, {cold}, {total} …; behind it what
# the sentence says: a = both advances in one, o = operating, h = heating, c = cold rent, t = the whole
ADVANCE = [
    ('Ihre neue monatliche Vorauszahlung beträgt ab dem {s} {adv}.', 'a'),
    ('Die monatliche Vorauszahlung wird ab {s} auf {adv} angepasst.', 'a'),
    ('Aufgrund des Abrechnungsergebnisses passen wir Ihre monatliche Vorauszahlung ab dem {s} von {oldadv} auf {adv} an.', 'a'),
    ('Gemäß § 560 Abs. 4 BGB erhöht sich Ihre monatliche Nebenkostenvorauszahlung ab {s} um {diff} auf {adv}.', 'o'),
    ('Neue Vorauszahlung: {adv} (bisher {oldadv}), gültig ab {s}', 'a'),
    ('Die Vorauszahlungen für Betriebs- und Heizkosten betragen ab {s} monatlich {adv}.', 'a'),
    ('Wir bitten Sie, ab {s} eine monatliche Vorauszahlung in Höhe von {adv} zu leisten.', 'a'),
    ('Um eine erneute Nachzahlung zu vermeiden, setzen wir Ihre Vorauszahlung ab dem {s} auf {adv} monatlich fest.', 'a'),
    ('Ihr monatlicher Abschlag ändert sich zum {s} von {oldadv} auf {adv}.', 'a'),
    ('Neuer Abschlag ab {s}: {adv}', 'a'),
    ('Vorauszahlung alt: {oldadv}\nVorauszahlung neu: {adv}\ngültig ab: {s}', 'a'),
    ('Die Nebenkostenvorauszahlung erhöht sich von bisher {oldadv} auf künftig {adv} im Monat. Die Änderung gilt ab dem {s}.', 'o'),
    ('Ihre Vorauszahlungen werden daher mit Wirkung ab {s} auf monatlich {adv} festgesetzt.', 'a'),
    ('Ab {s} zahlen Sie bitte monatlich {adv} Nebenkosten statt bisher {oldadv}.', 'o'),
    ('Neue Nebenkostenvorauszahlung ab {s} {adv}', 'o'),
]
PARTS = [
    ('Neue Vorauszahlungen ab {s}:\nBetriebskosten {op}\nHeizkosten {heat}', 'oh'),
    ('Die Vorauszahlungen betragen ab {s} für Betriebskosten {op} und für Heizkosten {heat}.', 'oh'),
    ('Ab dem {s} gelten folgende monatliche Vorauszahlungen:\nBetriebskostenvorauszahlung {op}\nHeizkostenvorauszahlung {heat}\nSumme {adv}', 'oh'),
    ('Anpassung der Vorauszahlungen ab {s}\nVorauszahlung bisher neu\nBetriebskosten {oldop} {op}\nHeizkosten {oldheat} {heat}\n'
     'Summe {oldadv} {adv}', 'oh'),
    ('Vorauszahlung bisher ab {s} Differenz\nBetriebskosten {oldop} {op} {dop}\nHeizkosten {oldheat} {heat} {dheat}\n'
     'Gesamt {oldadv} {adv} {diff}', 'oh'),
    ('Wir passen die monatliche Vorauszahlung für Betriebskosten ab {s} auf {op} und für Heizkosten auf {heat} an.', 'oh'),
]
WHOLE = [
    ('Bitte überweisen Sie ab dem {s} monatlich {total}.', 't'),
    ('Bitte ändern Sie Ihren Dauerauftrag ab {s} auf {total}.', 't'),
    ('Ihre neue Gesamtmiete beträgt ab {s} {total}.', 't'),
    ('Die Miete einschließlich Nebenkosten beträgt somit ab dem {s} {total} monatlich.', 't'),
    ('Neue Miete ab {s}:\nKaltmiete {cold}\nNebenkosten {adv}\nGesamtmiete {total}', 'tco'),
    ('Ihre monatliche Zahlung ab {s} setzt sich wie folgt zusammen:\nGrundmiete {cold}\nVorauszahlung Betriebskosten {op}\n'
     'Vorauszahlung Heizkosten {heat}\nzu zahlen {total}', 'tcoh'),
    ('Ab {s} beträgt Ihre monatliche Miete {total}. Sie setzt sich zusammen aus:\nKaltmiete {cold}\nBetriebskosten {op}\n'
     'Heizkosten {heat}', 'tcoh'),
    ('Monatliche Miete bisher neu ab {s}\nNettokaltmiete {cold} {cold}\nNebenkosten {oldadv} {adv}\nGesamt {oldtotal} {total}', 'tco'),
    ('Der neue Zahlbetrag von {total} ist erstmals zum {s} fällig.', 't'),
]
COLD = [
    ('Hiermit erhöhen wir die Nettokaltmiete ab dem {s} von {oldcold} um {dcold} auf {cold}.', 'c'),
    ('Die neue Kaltmiete beträgt ab {s} {cold}.', 'c'),
    ('Wir bitten Sie um Zustimmung zur Erhöhung der Grundmiete ab {s} von {oldcold} auf {cold} monatlich.', 'c'),
]
STAYS = [('', ''), ('', ''), ('Die Vorauszahlung bleibt unverändert bei {oldadv}.', ''),
         ('Eine Anpassung der Vorauszahlungen ist nicht erforderlich.', ''),
         ('Ihre monatliche Vorauszahlung von {oldadv} behalten wir bei.', '')]
#: sentences with amounts and days that are no rent to come
BESIDE = [
    'Bitte überweisen Sie den Betrag bis zum {due} auf das unten genannte Konto.', 'Die Belege können Sie nach Terminabsprache einsehen.',
    'Wir überweisen das Guthaben in den nächsten Tagen auf Ihr Konto.', 'Einwendungen können Sie innerhalb von zwölf Monaten geltend machen.',
    'Die Betriebskosten sind gegenüber dem Vorjahr um {diff} gestiegen.',
    'Im Abrechnungszeitraum betrug die Vorauszahlung bis zum 30.06.{y} {oldop}, ab dem 01.07.{y} {oldadv}.',
    'Die nächste Abrechnung erhalten Sie ab März {y2}.', 'Zum {s} hat die Hausverwaltung gewechselt.', 'Miete {y}: 12 x {oldtotal}',
    'Für das kommende Jahr rechnen wir mit Kosten von {costs}.', 'Bitte überweisen Sie die Nachzahlung zusammen mit der Miete zum {s}.',
    'Die Nachzahlung in Höhe von {rest} ist zum {s} fällig.', 'Bitte überweisen Sie {rest} zum {s}.',
    'Darin enthalten sind haushaltsnahe Dienstleistungen von {diff}.', 'Neue Bankverbindung ab {s}: siehe unten.',
    'Der neue Hausmeistervertrag kostet ab {s} {costs} im Jahr.', 'Die Heizkosten erhöhten sich im Jahr {y} um {diff} auf {rest}.',
    'Mietbeginn: 01.05.{y0}', 'Ihre Miete im Abrechnungszeitraum: {oldtotal}', 'Kaution: {rest}',
    'Bitte zahlen Sie den Betrag von {rest} bis zum 15. des nächsten Monats.', 'Den Betrag von {rest} überweisen Sie bitte mit der nächsten Miete.',
    'Die Versicherung wurde ab 01.03.{y} erhöht und kostet jetzt {costs}.', 'Umlagefähige Kosten neu: {costs}',
    'Die Nachzahlung können Sie ab dem {s} in Raten von monatlich {diff} leisten.',
]
COSTS = ['Grundsteuer', 'Wasser', 'Abwasser', 'Müllabfuhr', 'Gebäudereinigung', 'Gartenpflege', 'Allgemeinstrom', 'Hausmeister', 'Versicherung',
         'Schornsteinfeger', 'Heizkosten', 'Warmwasser', 'Aufzug']


_FLAT = {'ä': 'a', 'ö': 'o', 'ü': 'u', 'ß': 'B', 'Ä': 'A', 'Ö': 'O', 'Ü': 'U'}
#: the usual slips of a scan: pattern, how often in a hundred, what comes instead. No digit becomes another one, for that nobody
#: could see in the text
SLIPS = [
    ('[äöüßÄÖÜ]', 50, lambda rnd, found: _FLAT[found]), ('€', 40, lambda rnd, found: rnd.choice(['C', 'E', ''])),
    (r'(?<=\d)[.,](?=\d)', 12, lambda rnd, found: found + ' '), (r'(?<=[\d.,])[01](?=[\d.,])', 5, lambda rnd, found: 'O' if found == '0' else 'l'),
    (r'(?<=\d),(?=\d\d(?!\d))', 10, lambda rnd, found: '.'), ('[a-z]', 1, lambda rnd, found: rnd.choice('aceimnorstu')),
    ('(?m)^(?=.)', 10, lambda rnd, found: rnd.choice(['. ', "' ", '| ', '- ', '_ '])), (' ', 2, lambda rnd, found: '\n')]


def misread(text: str, rnd, kinds=range(len(SLIPS))) -> str:
    for kind in kinds:
        pattern, often, put = SLIPS[kind]
        text = re.sub(pattern, lambda found: put(rnd, found.group(0)) if rnd.random() * 100 < often else found.group(0), text)     # noqa: B023
    return text


def _euro(cents: int, spelling: str) -> str:
    whole, rest = divmod(cents, 100)
    text = f'{whole:,}'.replace(',', '.')
    if spelling in ('short', 'dash') and not rest:
        return f'{text} €' if spelling == 'short' else f'{text},- €'
    text += f',{rest:02d}'
    return {'EUR': f'{text} EUR', 'Euro': f'{text} Euro', 'before': f'€ {text}', 'EUR before': f'EUR {text}', 'none': text}.get(spelling, f'{text} €')


def _day(iso: str, spelling: str) -> str:
    year, month = int(iso[:4]), int(iso[5:7])
    return {'full': f'01.{month:02d}.{year}', 'word': f'1. {MONTH_NAMES[month - 1]} {year}', 'month': f'{MONTH_NAMES[month - 1]} {year}',
            'number': f'{month:02d}/{year}', 'short': f'1.{month}.{year}', 'two': f'01.{month:02d}.{year % 100:02d}'}[spelling]


class Paper:
    """One paper: ``text``, the day it was ``written``, the end of the ``period`` it settles (None for a letter), and what it
    says: ``start``, ``new`` by part and the ``total``. ``before`` and ``after``: the whole rent then, 'cold', 'op' and 'heat',
    whether the paper names it or not. ``year``: the one it settles, and ``before`` to go on from another paper."""

    def __init__(self, seed: int, year: int = None, before: dict = None):
        rnd = random.Random(seed)
        spelling = rnd.choice(['', '', '', 'EUR', 'Euro', 'before', 'EUR before', 'none', 'short', 'dash'])
        euro = lambda cents: _euro(cents, spelling)                                     # noqa: E731
        year = year or rnd.randint(2019, 2024)
        self.written = f'{year + 1}-{rnd.randint(2, 11):02d}-{rnd.randint(1, 28):02d}'
        self.start = add_months(self.written, rnd.randint(1, 3))
        kinds = rnd.choice([ADVANCE, ADVANCE, ADVANCE, PARTS, PARTS, WHOLE, WHOLE, COLD, STAYS])
        old = before or {'op': rnd.randrange(4000, 15000, 500), 'heat': rnd.randrange(3000, 12000, 500), 'cold': rnd.randrange(30000, 90000, 500)}
        by = {'op': 0, 'heat': 0, 'cold': rnd.randrange(1000, 6000, 500)} if kinds is COLD else {
            'op': rnd.randrange(500, 4000, 500), 'heat': rnd.randrange(500, 4000, 500), 'cold': 0}
        new = {name: cents + by[name] for name, cents in old.items()}
        self.before, self.after = old, old if kinds is STAYS else new
        advance, before = new['op'] + new['heat'], old['op'] + old['heat']
        costs = 12 * advance if rnd.random() < .5 else rnd.randrange(80000, 400000)
        words = {'s': _day(self.start, rnd.choice(['full', 'full', 'full', 'word', 'month', 'number', 'short', 'two'])),
                 'adv': euro(advance), 'oldadv': euro(before), 'diff': euro(advance - before), 'op': euro(new['op']), 'heat': euro(new['heat']),
                 'oldop': euro(old['op']), 'oldheat': euro(old['heat']), 'dop': euro(by['op']), 'dheat': euro(by['heat']), 'cold': euro(new['cold']),
                 'oldcold': euro(old['cold']), 'dcold': euro(by['cold']), 'total': euro(new['cold'] + advance), 'oldtotal': euro(old['cold'] + before),
                 'y': year, 'y2': year + 2, 'y0': year - 3, 'costs': euro(costs), 'rest': euro(rnd.randrange(2000, 90000)),
                 'due': f'15.{self.start[5:7]}.{self.start[:4]}'}
        self.said = [rnd.choice(kinds)]
        if kinds in (ADVANCE, PARTS) and rnd.random() < .4:
            self.said.append(rnd.choice(WHOLE[:4]))
        self.new, self.total = {}, None
        for _, what in self.said:
            if 'h' in what:
                self.new.update(operating=new['op'], heating=new['heat'])
            elif 'o' in what or 'a' in what:
                self.new['operating' if 'o' in what else 'advance'] = advance
            if 'c' in what:
                self.new['cold'] = new['cold']
            if 't' in what:
                self.total = new['cold'] + advance
        letter = kinds is COLD or kinds is not STAYS and rnd.random() < .15
        self.period = None if letter else f'{year}-12-31'
        parts = [text.format(**words) for text, _ in self.said if text]
        for _ in range(0 if letter else rnd.choice([0, 1, 1, 2, 3])):
            parts.insert(rnd.randint(0, len(parts)), rnd.choice(BESIDE).format(**words))
        lines = ['Hausverwaltung Lindental GmbH', 'Am Musterplatz 4, 12345 Musterstadt', 'Frau', 'Ida Kern', 'Ufergasse 9', '12345 Musterstadt',
                 rnd.choice(['Musterstadt, den ', 'Datum: ', '']) + f'{self.written[8:]}.{self.written[5:7]}.{self.written[:4]}']
        if letter:
            lines += [rnd.choice(['Mieterhöhung', 'Anpassung der Miete', 'Ihre Wohnung Ufergasse 9, 2. OG']), 'Sehr geehrte Frau Kern,']
        else:
            lines += self._statement(rnd, euro, year, before)
        width = rnd.randint(55, 100)
        for line in (line for part in parts for line in part.split('\n')):
            lines += textwrap.wrap(line, width) if len(line) > width else [line]
        lines += ['Mit freundlichen Grüßen', 'Hausverwaltung Lindental GmbH', 'Bankverbindung: DE00 0000 0000 0000 0000 00']
        self.text = '\n'.join(lines)

    @staticmethod
    def _statement(rnd, euro, year: int, advance: int) -> list:
        shares = {name: rnd.randrange(1500, 60000) for name in rnd.sample(COSTS, rnd.randint(4, 9))}
        paid, costs = 12 * advance, sum(shares.values())
        lines = [f'Nebenkostenabrechnung für {year}', f'Abrechnungszeitraum: 01.01.{year} - 31.12.{year}', 'Sehr geehrte Frau Kern,',
                 f'anbei erhalten Sie die Abrechnung der Betriebskosten für das Jahr {year}.',
                 rnd.choice(['Kostenart Gesamtkosten Schlüssel Ihr Anteil', 'Kostenart Betrag', 'Kosten im Abrechnungszeitraum'])]
        lines += [rnd.choice([f'{name} {euro(share * 6)} Wohnfläche {euro(share)}', f'{name} {euro(share)}']) for name, share in shares.items()]
        lines.append(rnd.choice(['Summe der Betriebskosten', 'Gesamtkosten', 'Ihr Kostenanteil', 'Summe']) + ' ' + euro(costs))
        lines.append(rnd.choice([
            f'Ihre Vorauszahlungen 12 x {euro(advance)} = {euro(paid)}', f'abzüglich geleisteter Vorauszahlungen {euro(paid)}',
            f'Vorauszahlungen 01.01.{year} - 31.12.{year}: {euro(paid)}', f'./. Vorauszahlungen {euro(paid)}', f'Gezahlte Abschläge {year} {euro(paid)}',
            f'Vorauszahlungen Januar bis Juni je {euro(advance - 1000)}, ab 01.07.{year} je {euro(advance)}',
            f'Monatliche Vorauszahlung im Abrechnungszeitraum: {euro(advance)}']))
        rest = euro(abs(costs - paid))
        return lines + [rnd.choice(
            [f'Nachzahlung {rest}', f'Zu Ihren Lasten ergibt sich eine Nachzahlung von {rest}.', f'Nachzahlungsbetrag {rest}'] if costs > paid else
            [f'Guthaben {rest}', f'Ihr Guthaben beträgt {rest}.', f'Es ergibt sich ein Guthaben in Höhe von {rest}.'])]

    def judge(self) -> str:
        """'right', 'less' (nothing wrong, but not everything was found) or 'WRONG'."""
        got = self.read()
        if not self.new and self.total is None:
            return 'WRONG' if got.says_how_much else 'right'
        # "Miete" and "zahlen Sie" may be the whole, "Nebenkosten" both advances: the reader leaves that open
        said, whole = dict(got.new), got.total
        for name in ('rent', 'pay'):
            if name in said and said[name] == self.total:
                whole = said.pop(name)
        spelled = {**self.new, **({'advance': self.new['operating']} if 'heating' not in self.new and 'operating' in self.new else {})}
        if got.says_how_much and got.start not in (None, self.start) or whole not in (None, self.total) or any(
                spelled.get(name) != cents for name, cents in said.items()) or not self._was(got):
            return 'WRONG'
        return 'right' if got.start == self.start and whole == self.total and len(said) == len(self.new) else 'less'

    def _was(self, got) -> bool:
        """Whether what the reader takes for the rent before, and for the change of it, is that."""
        (then, now), out = ({'operating': {rent['op'], rent['op'] + rent['heat']}, 'advance': {rent['op'] + rent['heat']}, 'heating': {rent['heat']},
                             'cold': {rent['cold']}, 'total': {sum(rent.values())}} for rent in (self.before, self.after)), True
        for each in (then, now):
            each.update(rent=each['cold'] | each['total'], pay=each['total'] | each['advance'])
        for kind, cents in got.old.items():
            out = out and cents in then[kind]
        for kind, cents in got.more.items():
            out = out and any(was + cents in now[kind] for was in then[kind])
        return out

    def read(self):
        return adjustment.read(self.text, self.period, self.written)


def main(first: int, count: int) -> int:
    verdicts = collections.Counter()
    for seed in range(first, first + count):
        paper = Paper(seed)
        verdict = paper.judge()
        verdicts[verdict] += 1
        if verdict != 'right':
            got = paper.read()
            print(f'--- {seed} {verdict}: {paper.start} {paper.new} {paper.total}, read {got.start} {got.new} {got.total} {got.notes}')
            print(textwrap.indent(paper.text, '    '))
    print(dict(verdicts))
    return verdicts['WRONG']


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(1 if main(int(sys.argv[1]), int(sys.argv[2])) else 0)
