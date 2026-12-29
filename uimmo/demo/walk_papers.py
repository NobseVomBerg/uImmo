# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The made-up world of the second demo stock, and its papers.

Jana and Felix Sommer own a house with a shop and four flats, and four flats in three
condominiums. Each condominium has its own property manager, and each manager writes his
yearly statement and his budget in his own way:

* **Kranich** lists the cost of the whole house, the key and the share, in two blocks:
  what a landlord may pass on to a tenant and what he may not.
* **Lerche** lists everything in one block and says in a last column how much of each share
  can be passed on - for the caretaker only a part.
* **Sperber** lists only the owner's shares and marks each line with "ja" or "nein".

None of them knows the land tax of a flat: the town sends its notice to the owner.

Everything here is data and paper. :mod:`uimmo.demo.walk` types it into the forms; the tests
compare what the app made of it with the numbers in this module.
"""
import datetime

from .. import money, pdfgen
from ..util import make_iban
from . import papers

YEAR = 2025


def iban(number: int) -> str:
    return make_iban('DE', f'88888888{number:010d}')


OWN_IBAN = iban(100)
OWNERS = 'Jana und Felix Sommer'
OWNER_ADDRESS = ['Am Hang 4', '54321 Beispielstadt']
OPENING_BALANCE_CENTS = 1260000

# ── contacts ─────────────────────────────────────────────────────────────────
# key -> what the contact form gets. ``Iban`` is the account the contact pays from or is paid to.
CONTACTS = {
    'jana': dict(ContactType='Person', Salutation='Frau', FirstName='Jana', LastName='Sommer', Street='Am Hang 4',
                 PostalCode='54321', City='Beispielstadt', IsOwner='1'),
    'felix': dict(ContactType='Person', Salutation='Herr', FirstName='Felix', LastName='Sommer', Street='Am Hang 4',
                  PostalCode='54321', City='Beispielstadt', IsOwner='1'),
    'winter': dict(ContactType='Company', Salutation='Firma', Company='Blumen Winter e.K.', IsTenant='1', Iban=iban(201)),
    'demir': dict(ContactType='Person', Salutation='Herr', FirstName='Okan', LastName='Demir', IsTenant='1', Iban=iban(202)),
    'albrecht1': dict(ContactType='Person', Salutation='Frau', FirstName='Svenja', LastName='Albrecht', IsTenant='1',
                      Iban=iban(203)),
    'albrecht2': dict(ContactType='Person', Salutation='Herr', FirstName='Jörg', LastName='Albrecht', IsTenant='1'),
    'lang': dict(ContactType='Person', Salutation='Frau', FirstName='Petra', LastName='Lang', IsTenant='1', Iban=iban(204),
                 Street='Neuer Weg 2', PostalCode='54321', City='Beispielstadt'),
    'kovac': dict(ContactType='Person', Salutation='Herr', FirstName='Milan', LastName='Kovac', IsTenant='1', Iban=iban(205)),
    'feld': dict(ContactType='Person', Salutation='Frau', FirstName='Nora', LastName='Feld', IsTenant='1', Iban=iban(206)),
    'thoma': dict(ContactType='Person', Salutation='Herr', FirstName='Ben', LastName='Thoma', IsTenant='1', Iban=iban(207)),
    'riedel': dict(ContactType='Person', Salutation='Eheleute', FirstName='Anke und Paul', LastName='Riedel', IsTenant='1',
                   Iban=iban(208)),
    'brandt': dict(ContactType='Person', Salutation='Frau', FirstName='Ida', LastName='Brandt', IsTenant='1', Iban=iban(209)),
    'kranich': dict(ContactType='Company', Company='Hausverwaltung Kranich GmbH', Street='Marktplatz 9', PostalCode='54321',
                    City='Beispielstadt', IsSupplier='1', Iban=iban(301), MatchText='kranich'),
    'lerche': dict(ContactType='Company', Company='Immobilienverwaltung Lerche & Partner', Street='Bahnhofstraße 30',
                   PostalCode='54322', City='Neudorf', IsSupplier='1', Iban=iban(302), MatchText='lerche'),
    'sperber': dict(ContactType='Company', Company='WEG-Verwaltung Sperber e.K.', Street='Mühlgasse 5', PostalCode='54323',
                    City='Altbach', IsSupplier='1', Iban=iban(303), MatchText='sperber'),
    'stadtwerke': dict(ContactType='Company', Company='Stadtwerke Beispielstadt GmbH', Street='Am Wasserwerk 1',
                       PostalCode='54321', City='Beispielstadt', IsSupplier='1', Iban=iban(401)),
    'stadt': dict(ContactType='Company', Company='Stadt Beispielstadt', Street='Rathausplatz 1', PostalCode='54321',
                  City='Beispielstadt', IsSupplier='1', Iban=iban(402)),
    'neudorf': dict(ContactType='Company', Company='Gemeinde Neudorf', Street='Dorfplatz 2', PostalCode='54322',
                    City='Neudorf', IsSupplier='1', Iban=iban(403)),
    'altbach': dict(ContactType='Company', Company='Stadt Altbach', Street='Am Rathaus 3', PostalCode='54323',
                    City='Altbach', IsSupplier='1', Iban=iban(404)),
    'feger': dict(ContactType='Company', Company='Schornsteinfegermeister Ruß', Street='Ofengasse 6', PostalCode='54321',
                  City='Beispielstadt', IsSupplier='1', Iban=iban(405)),
    'putz': dict(ContactType='Company', Company='Reinigungsdienst Blitzblank', Street='Seifenweg 8', PostalCode='54321',
                 City='Beispielstadt', IsSupplier='1', Iban=iban(406)),
    'garten': dict(ContactType='Company', Company='Gartenbau Immergrün', Street='Heckenweg 12', PostalCode='54321',
                   City='Beispielstadt', IsSupplier='1', Iban=iban(407)),
    'abfall': dict(ContactType='Company', Company='Abfallbetrieb Beispielkreis', Street='Wertstoffhof 1', PostalCode='54321',
                   City='Beispielstadt', IsSupplier='1', Iban=iban(408)),
}

# ── the house the Sommers own alone ──────────────────────────────────────────
HOUSE = dict(Abbreviation='Ahorn7', Name='Haus Ahornstraße', Street='Ahornstraße 7', PostalCode='54321',
             City='Beispielstadt', LandArea='620', LivingArea='320', UsableArea='85', ConstructionYear='1962')
# abbreviation -> form values; ``water``: cubic metres of 2025 (a list: one number per occupancy)
HOUSE_UNITS = {
    'Ahorn7-Laden': dict(ObjectType='Commercial', Name='Laden', Location='EG links', UsableArea='85', water=[38]),
    'Ahorn7-EG': dict(ObjectType='Apartment', Name='Wohnung EG', Location='EG rechts', LivingArea='60', Rooms='2',
                      water=[41]),
    'Ahorn7-OG1': dict(ObjectType='Apartment', Name='Wohnung 1. OG', Location='1. OG', LivingArea='95', Rooms='4',
                       water=[162]),
    'Ahorn7-OG2': dict(ObjectType='Apartment', Name='Wohnung 2. OG', Location='2. OG', LivingArea='95', Rooms='4',
                       water=[48, 0, 29]),
    'Ahorn7-DG': dict(ObjectType='Apartment', Name='Wohnung DG', Location='Dachgeschoss', LivingArea='70', Rooms='3',
                      water=[74]),
}
AREA = {'Ahorn7-Laden': 85, 'Ahorn7-EG': 60, 'Ahorn7-OG1': 95, 'Ahorn7-OG2': 95, 'Ahorn7-DG': 70}

# what stands in the way of the usual keys in this house: cost type code -> (key, units that take no part)
HOUSE_KEYS = {
    'GRUNDSTEUER': ('total_area', []),
    'WASSER': ('consumption', []),
    'ABWASSER': ('consumption', []),
    'MUELL': ('units', []),
    'SCHORNSTEINFEGER': ('total_area', []),
    # the tenant on the ground floor has his own entrance and looks after the garden himself
    'ALLGEMEINSTROM': ('total_area', ['Ahorn7-EG']),
    'GEBAEUDEREINIGUNG': ('total_area', ['Ahorn7-EG', 'Ahorn7-Laden']),
    'GARTENPFLEGE': ('total_area', ['Ahorn7-EG']),
}

# key -> unit, tenants, own use, start, end, cold rent, operating advance, heating advance, persons, purpose
LEASES = {
    'laden': dict(unit='Ahorn7-Laden', tenants=['winter'], start='2021-03-01', end='', rent=95000, advance=8500,
                  persons=2, purpose='Miete Laden Ahornstr. 7'),
    'eg': dict(unit='Ahorn7-EG', tenants=['demir'], start='2022-05-01', end='', rent=54000, advance=5500, persons=1,
               purpose='Miete Ahornstr. 7 EG rechts'),
    'og1': dict(unit='Ahorn7-OG1', tenants=['albrecht1', 'albrecht2'], start='2018-09-01', end='', rent=88000,
                advance=21000, persons=4, purpose='Miete Ahornstr. 7 1. OG Albrecht'),
    'og2a': dict(unit='Ahorn7-OG2', tenants=['lang'], start='2016-04-01', end='2025-06-30', rent=86000, advance=20000,
                 persons=2, purpose='Miete Ahornstr. 7 2. OG Lang'),
    'og2b': dict(unit='Ahorn7-OG2', tenants=['kovac'], start='2025-08-01', end='', rent=89000, advance=20000, persons=1,
                 purpose='Miete Ahornstr. 7 2. OG Kovac'),
    'dg': dict(unit='Ahorn7-DG', tenants=['jana', 'felix'], start='2019-01-01', end='', rent=0, advance=0, persons=2,
               own_use=True),
    'we2': dict(unit='Birke12-WE2', tenants=['feld'], start='2023-02-01', end='', rent=61000, advance=28000, persons=1,
                purpose='Miete Birkenweg 12 Whg 2'),
    'we4': dict(unit='Birke12-WE4', tenants=['thoma'], start='2020-10-01', end='', rent=56000, advance=28000, persons=2,
                purpose='Miete Birkenweg 12 Whg 4'),
    'we11': dict(unit='Kastanie3-WE11', tenants=['riedel'], start='2019-06-01', end='', rent=72000, advance=26000,
                 heating=19000, persons=2, purpose='Miete Kastanienallee 3 Whg 11'),
    'we5': dict(unit='Esche8-WE5', tenants=['brandt'], start='2024-01-01', end='', rent=79000, advance=24000, persons=3,
                purpose='Miete Eschenring 8 Whg 5'),
}

# ── the house's own invoices of 2025 ─────────────────────────────────────────
# key -> sender, cost type code(s) with amounts, labour, day of the paper, day of payment
INVOICES = {
    'grundsteuer': dict(sender='stadt', lines=[('GRUNDSTEUER', 128400)], paid='2025-07-01', day='2025-01-14',
                        purpose='Grundsteuer 2025 Kassenzeichen 5-0077-21 Ahornstr. 7'),
    'wasser': dict(sender='stadtwerke', lines=[('WASSER', 98640), ('ABWASSER', 121260)], paid='2026-02-03', day='2026-01-20',
                   purpose='Jahresabrechnung Wasser 2025 Vertragskonto 400123 Ahornstr. 7'),
    'strom': dict(sender='stadtwerke', lines=[('ALLGEMEINSTROM', 41280)], paid='2026-01-27', day='2026-01-13',
                  purpose='Stromabrechnung 2025 Vertragskonto 400555 Allgemeinstrom Ahornstr. 7'),
    'feger': dict(sender='feger', lines=[('SCHORNSTEINFEGER', 14875)], labor=12500, paid='2025-03-24', day='2025-03-10',
                  purpose='Rechnung 2025-0312 Ahornstr. 7'),
    'putz': dict(sender='putz', lines=[('GEBAEUDEREINIGUNG', 156000)], labor=156000, paid='2025-12-19', day='2025-12-08',
                 purpose='RE 25-1208 Treppenhausreinigung Ahornstr. 7'),
    'garten': dict(sender='garten', lines=[('GARTENPFLEGE', 78000)], labor=60000, paid='2025-10-28', day='2025-10-14',
                   purpose='Rechnung 2025-233 Gartenpflege Ahornstr. 7'),
    'muell': dict(sender='abfall', lines=[('MUELL', 62400)], paid='2025-03-14', day='2025-02-04',
                  purpose='Abfallgebuehren 2025 Buchungszeichen 9912044 Ahornstr. 7'),
}

# ── the condominiums ─────────────────────────────────────────────────────────
# Costs: (label, cost of the house in cents, key, part of the share a landlord may pass on in percent, cost type code).
# Keys: 'mea' by co-ownership share, 'units' one part per flat, a dict {unit: (own basis, total basis)} for what was
# metered. ``tax``: land tax of the flat, sent by the town, missing in every statement of a manager.
WEGS = {
    'Birke12': dict(
        manager='kranich', street='Birkenweg 12', place='54321 Beispielstadt', share_total=1000, flats=5, town='stadt',
        units={'Birke12-WE2': dict(no=2, share=210, LivingArea='72', Rooms='3', Location='1. OG links', hausgeld=42500,
                                   new=44500, tax=21840),
               'Birke12-WE4': dict(no=4, share=190, LivingArea='64', Rooms='2', Location='2. OG rechts', hausgeld=41000,
                                   new=41500, tax=19760)},
        new_from='2026-02-01',
        costs=[('Müllabfuhr', 240000, 'units', 100, 'MUELL'),
               ('Wasser und Abwasser', 315000, {'Birke12-WE2': (88, 420), 'Birke12-WE4': (76, 420)}, 100, 'WASSER'),
               ('Gebäudeversicherung', 286000, 'mea', 100, 'VERSICHERUNG'),
               ('Hausmeister', 360000, 'mea', 100, 'HAUSWART'),
               ('Treppenhausreinigung', 192000, 'units', 100, 'GEBAEUDEREINIGUNG'),
               ('Gartenpflege', 115000, 'mea', 100, 'GARTENPFLEGE'),
               ('Allgemeinstrom', 64000, 'mea', 100, 'ALLGEMEINSTROM'),
               ('Niederschlagswasser', 38000, 'mea', 100, 'ABWASSER'),
               ('Verwaltervergütung', 180000, 'units', 0, 'VERWALTUNG'),
               ('Instandhaltung', 224000, 'mea', 0, 'INSTANDHALTUNG'),
               ('Kontoführung', 9600, 'mea', 0, 'BANKGEBUEHREN')],
        reserve=500000),
    'Kastanie3': dict(
        manager='lerche', street='Kastanienallee 3', place='54322 Neudorf', share_total=10000, flats=15, town='neudorf',
        units={'Kastanie3-WE11': dict(no=11, share=640, LivingArea='78', Rooms='3', Location='3. OG Mitte', hausgeld=59500,
                                      new=61500, tax=24310)},
        new_from='2026-07-01',
        costs=[('Wasser und Abwasser', 1142000, {'Kastanie3-WE11': (96, 1560)}, 100, 'WASSER'),
               ('Heizung und Warmwasser', 3120000, {'Kastanie3-WE11': (7430, 120000)}, 100, 'HEIZUNG'),
               ('Müllgebühren', 684000, 'units', 100, 'MUELL'),
               ('Aufzug Wartung und Strom', 412000, 'mea', 100, 'AUFZUG'),
               ('Gebäudeversicherung', 798000, 'mea', 100, 'VERSICHERUNG'),
               ('Hausreinigung', 540000, 'mea', 100, 'GEBAEUDEREINIGUNG'),
               ('Winterdienst', 126000, 'mea', 100, 'STRASSENREINIGUNG'),
               ('Allgemeinstrom', 187000, 'mea', 100, 'ALLGEMEINSTROM'),
               ('Hausmeister', 960000, 'mea', 80, 'HAUSWART'),
               ('Kabelanschluss', 270000, 'units', 100, 'ANTENNE'),         # as if it were still 2023, see ``passed_on``
               ('Verwaltervergütung', 540000, 'units', 0, 'VERWALTUNG'),
               ('Reparaturen', 835000, 'mea', 0, 'INSTANDHALTUNG'),
               ('Bankgebühren', 18400, 'mea', 0, 'BANKGEBUEHREN')],
        reserve=1800000),
    'Esche8': dict(
        manager='sperber', street='Eschenring 8', place='54323 Altbach', share_total=1000, flats=5, town='altbach',
        units={'Esche8-WE5': dict(no=5, share=240, LivingArea='88', Rooms='4', Location='Dachgeschoss', hausgeld=38500,
                                  new=39000, tax=26900)},
        new_from='2026-01-01',
        costs=[('Müllgebühren', 198000, 'units', 100, 'MUELL'),
               ('Frischwasser', 142000, {'Esche8-WE5': (118, 480)}, 100, 'WASSER'),
               ('Schmutzwasser', 171000, {'Esche8-WE5': (118, 480)}, 100, 'ABWASSER'),
               ('Wohngebäudeversicherung', 233000, 'mea', 100, 'VERSICHERUNG'),
               ('Hauswart', 216000, 'mea', 100, 'HAUSWART'),
               ('Gartenpflege', 96000, 'mea', 100, 'GARTENPFLEGE'),
               ('Hausstrom', 51000, 'mea', 100, 'ALLGEMEINSTROM'),
               ('Schornsteinfeger', 42000, 'units', 100, 'SCHORNSTEINFEGER'),
               ('Verwalterhonorar', 174000, 'units', 0, 'VERWALTUNG'),
               ('Instandsetzung Dach', 310000, 'mea', 0, 'INSTANDHALTUNG')],
        reserve=300000),
}
UNIT_WEG = {unit: weg for weg, data in WEGS.items() for unit in data['units']}


def _part(total: int, own: int, base: int) -> int:
    """``total * own / base`` in cents, rounded half up."""
    return (total * own * 2 + base) // (base * 2)


def statement_lines(unit: str) -> list:
    """The positions of the statement of 2025 for one flat: dicts with ``label``, ``total`` (cost of the
    house), ``key`` (as the paper names it), ``own`` and ``base`` (the two sides of the key), ``share`` (what
    falls to the flat), ``allocatable`` (the part of the share a landlord may pass on) and ``code``."""
    weg = WEGS[UNIT_WEG[unit]]
    flat = weg['units'][unit]
    out = []
    for label, total, key, percent, code in weg['costs']:
        if key == 'mea':
            name, own, base = 'MEA', flat['share'], weg['share_total']
        elif key == 'units':
            name, own, base = 'Einheiten', 1, weg['flats']
        else:
            name, (own, base) = 'Verbrauch', key[unit]
        share = _part(total, own, base)
        out.append({'label': label, 'total': total, 'key': name, 'own': own, 'base': base, 'share': share,
                    'allocatable': _part(share, percent, 100), 'code': code})
    return out


def passed_on(unit: str) -> dict:
    """What the tenant of a flat carries of its statement: ``{label: cents}``. That is what the manager says can be passed on, but for
    the cable: its fees are no operating costs any more since July 2024. The app points to it, and the user leaves it out."""
    return {line['label']: line['allocatable'] for line in statement_lines(unit) if line['allocatable'] and line['code'] != 'ANTENNE'}


def statement_totals(unit: str) -> dict:
    """Sums of a flat's statement: its costs, what can be passed on, the reserve, what was due
    as house money, and the result (positive: the owner pays)."""
    weg = WEGS[UNIT_WEG[unit]]
    flat = weg['units'][unit]
    lines = statement_lines(unit)
    cost = sum(line['share'] for line in lines)
    reserve = _part(weg['reserve'], flat['share'], weg['share_total'])
    due = flat['hausgeld'] * 12
    return {'cost': cost, 'allocatable': sum(line['allocatable'] for line in lines), 'reserve': reserve, 'due': due,
            'result': cost + reserve - due}


# ── paper ────────────────────────────────────────────────────────────────────

def _eur(cents: int) -> str:
    return money.fmt(cents, symbol=False)


def _number(value: int) -> str:
    return f'{value:,}'.replace(',', '.')


def _sheet(sender: str, day: str, title: str, subtitle: list):
    """A letter head with sender, the owners as recipients, date and title. Returns the document."""
    contact = CONTACTS[sender]
    place = f"{contact['Street']} · {contact['PostalCode']} {contact['City']}"
    created = datetime.datetime.combine(datetime.date.fromisoformat(day), datetime.time(9, 0))
    doc = pdfgen.Document(title=title, author=contact['Company'], created=created)
    doc.text(contact['Company'], size=14, bold=True)
    doc.text(place, size=9, gray=True)
    doc.y = 130
    doc.text(f"{contact['Company']} · {place}", size=7, gray=True)
    for line in [OWNERS] + OWNER_ADDRESS:
        doc.text(line, size=11)
    doc.text_at(doc.right, 150, f"{contact['City']}, {datetime.date.fromisoformat(day).strftime('%d.%m.%Y')}", 10,
                align='right')
    doc.y = 236
    doc.text(title, size=13, bold=True)
    for line in subtitle:
        doc.text(line, size=10)
    doc.space(8)
    return doc


def _close(doc, sender: str, extra: str = '') -> bytes:
    contact = CONTACTS[sender]
    doc.y = max(doc.y + 16, 720)
    doc.rule()
    doc.y += 4
    doc.text(f"{contact['Company']} · Bankverbindung: IBAN {contact['Iban']}" + (f' · {extra}' if extra else ''),
             size=7.5, gray=True)
    return doc.render()


def _bold(*cells) -> dict:
    return {'cells': list(cells), 'bold': True, 'rule': True}


def _flat_text(unit: str) -> tuple:
    weg = WEGS[UNIT_WEG[unit]]
    flat = weg['units'][unit]
    return weg, flat, f"{weg['street']}, {weg['place']}"


def _result_label(result: int) -> str:
    return 'Nachzahlung' if result > 0 else 'Guthaben'


def _kranich(unit: str, plan: bool) -> bytes:
    """Two blocks: what can be passed on and what cannot; the cost of the house, the key and the share."""
    weg, flat, where = _flat_text(unit)
    year = YEAR + 1 if plan else YEAR
    title = f'Wirtschaftsplan {year} – Einzelwirtschaftsplan' if plan else f'Hausgeldabrechnung {year} – Einzelabrechnung'
    doc = _sheet('kranich', f'{YEAR + 1}-03-18' if not plan else f'{YEAR + 1}-01-12', title, [
        f'Wohnungseigentümergemeinschaft {where}',
        f"Einheit: Wohnung Nr. {flat['no']} (WE {flat['no']}), {flat['share']}/{_number(weg['share_total'])} "
        'Miteigentumsanteile',
        f'Abrechnungszeitraum: 01.01.{year} – 31.12.{year}' if not plan else f'Wirtschaftsjahr: 01.01.{year} – 31.12.{year}'])
    lines = statement_lines(unit)
    totals = statement_totals(unit)

    def row(line):
        return [line['label'], _eur(line['total']), line['key'],
                _eur(line['base'] * 100) if line['key'] == 'Verbrauch' else _number(line['base']),
                _eur(line['own'] * 100) if line['key'] == 'Verbrauch' else _number(line['own']), _eur(line['share'])]

    yes = [line for line in lines if line['allocatable']]
    no = [line for line in lines if not line['allocatable']]
    reserve = _part(weg['reserve'], flat['share'], weg['share_total'])
    table = [{'cells': ['Umlagefähige Kosten', '', '', '', '', ''], 'bold': True}]
    table += [row(line) for line in yes]
    table.append(_bold('Summe umlagefähige Kosten', _eur(sum(l['total'] for l in yes)), '', '', '',
                       _eur(sum(l['share'] for l in yes))))
    table.append({'cells': ['Nicht umlagefähige Kosten', '', '', '', '', ''], 'bold': True})
    table += [row(line) for line in no]
    table.append(_bold('Summe nicht umlagefähige Kosten', _eur(sum(l['total'] for l in no)), '', '', '',
                       _eur(sum(l['share'] for l in no))))
    table.append(_bold('Gesamtkosten', _eur(sum(l['total'] for l in lines)), '', '', '', _eur(totals['cost'])))
    table.append(['Zuführung zur Erhaltungsrücklage', _eur(weg['reserve']), 'MEA', _number(weg['share_total']),
                  _number(flat['share']), _eur(reserve)])
    if not plan:
        table.append([f"abzüglich Hausgeld-Soll (12 x {_eur(flat['hausgeld'])})", '', '', '', '', _eur(-totals['due'])])
        table.append(_bold(f"Abrechnungsspitze: {_result_label(totals['result'])}", '', '', '', '',
                           _eur(abs(totals['result']))))
    doc.table([('Kostenart', 150, 'left'), ('Gesamtkosten', 70, 'right'), ('Schlüssel', 62, 'left'),
               ('Gesamt', 58, 'right'), ('Ihr Anteil', 58, 'right'), ('Ihr Betrag', 70, 'right')], table, size=8.5)
    doc.space(10)
    if plan:
        valid = datetime.date.fromisoformat(weg['new_from']).strftime('%d.%m.%Y')
        doc.text(f"Ihr alter monatlicher Hausgeldvorschuss: {_eur(flat['hausgeld'])} €", size=10)
        doc.text(f"Ihr neuer monatlicher Hausgeldvorschuss: {_eur(flat['new'])} €", size=10)
        doc.text(f'Die neuen Vorauszahlungen laut Wirtschaftsplan sind zum {valid} fällig.', size=10)
    elif totals['result'] > 0:
        doc.text(f"Die Nachzahlung von {_eur(totals['result'])} € ziehen wir am 15.04.{YEAR + 1} von Ihrem Konto ein.",
                 size=10)
    else:
        doc.text(f"Das Guthaben von {_eur(-totals['result'])} € überweisen wir bis zum 15.04.{YEAR + 1}.", size=10)
    return _close(doc, 'kranich', 'Geschäftsführerin: K. Muster')


def _lerche(unit: str, plan: bool) -> bytes:
    """One block; a last column says how much of each share can be passed on to a tenant."""
    weg, flat, where = _flat_text(unit)
    year = YEAR + 1 if plan else YEAR
    title = f'Wirtschaftsplan {year}' if plan else f'Jahresabrechnung {year}'
    doc = _sheet('lerche', f'{YEAR + 1}-04-02' if not plan else f'{YEAR + 1}-05-20', title, [
        f'Wohnungseigentümergemeinschaft {where}',
        f"{'Einzelwirtschaftsplan' if plan else 'Einzelabrechnung'} für Wohnung Nr. {flat['no']} – Eigentümer: {OWNERS}",
        f"Miteigentumsanteil {flat['share']} / {_number(weg['share_total'])}",
        f'Zeitraum: 01.01.{year} bis 31.12.{year}'])
    lines = statement_lines(unit)
    totals = statement_totals(unit)
    reserve = _part(weg['reserve'], flat['share'], weg['share_total'])
    names = {'MEA': 'MEA', 'Einheiten': 'Einheiten', 'Verbrauch': 'Verbrauch'}
    table = [[str(number), line['label'], 'Messdienst' if line['code'] == 'HEIZUNG' else names[line['key']],
              _eur(line['total']), _eur(line['share']), _eur(line['allocatable'])]
             for number, line in enumerate(lines, 1)]
    table.append([str(len(lines) + 1), 'Erhaltungsrücklage', 'MEA', _eur(weg['reserve']), _eur(reserve), _eur(0)])
    table.append(_bold('', 'Summe', '', _eur(sum(l['total'] for l in lines) + weg['reserve']),
                       _eur(totals['cost'] + reserve), _eur(totals['allocatable'])))
    doc.table([('Nr.', 26, 'left'), ('Kostenart', 150, 'left'), ('Verteilung', 66, 'left'),
               ('Gesamtkosten EUR', 82, 'right'), ('Ihr Anteil EUR', 70, 'right'), ('davon umlagefähig EUR', 80, 'right')],
              table, size=8.5)
    doc.space(10)
    if plan:
        valid = datetime.date.fromisoformat(weg['new_from']).strftime('%d.%m.%Y')
        new_reserve = _part(weg['reserve'], flat['share'], weg['share_total']) // 12
        old_reserve = new_reserve - 500
        doc.table([('Ihre Vorauszahlung', 150, 'left'), ('bisher', 80, 'right'), (f'ab {valid}', 80, 'right'),
                   ('Differenz', 80, 'right'), ('', 70, 'left')], [
            ['Hausgeld', _eur(flat['hausgeld'] - old_reserve), _eur(flat['new'] - new_reserve),
             _eur(flat['new'] - new_reserve - flat['hausgeld'] + old_reserve), 'monatlich'],
            ['Rücklage', _eur(old_reserve), _eur(new_reserve), _eur(new_reserve - old_reserve), 'monatlich'],
            _bold('Gesamt', _eur(flat['hausgeld']), _eur(flat['new']), _eur(flat['new'] - flat['hausgeld']), 'monatlich')],
            size=8.5)
    else:
        doc.text(f"Ihre Hausgeldzahlungen {year} (Soll): {_eur(totals['due'])} EUR", size=10)
        doc.text(f"Abrechnungsergebnis: {_result_label(totals['result'])} {_eur(abs(totals['result']))} EUR", size=10,
                 bold=True)
        doc.text('Guthaben werden überwiesen, Nachzahlungen eingezogen, jeweils vier Wochen nach der '
                 'Eigentümerversammlung.', size=10)
    return _close(doc, 'lerche')


def _sperber(unit: str, plan: bool) -> bytes:
    """Only the owner's shares; each line says "ja" or "nein"."""
    weg, flat, where = _flat_text(unit)
    year = YEAR + 1 if plan else YEAR
    title = f'Wirtschaftsplan {year}' if plan else f'Wohngeldabrechnung {year}'
    doc = _sheet('sperber', f'{YEAR + 1}-02-25' if not plan else f'{YEAR}-11-28', title, [
        f"Objekt: {where} – Wohnung {flat['no']} ({flat['share']}/{_number(weg['share_total'])})",
        f'Abrechnungsjahr {year}' if not plan else f'Wirtschaftsjahr {year}'])
    lines = statement_lines(unit)
    totals = statement_totals(unit)
    reserve = _part(weg['reserve'], flat['share'], weg['share_total'])
    names = {'MEA': 'Miteigentumsanteil', 'Einheiten': 'Einheit', 'Verbrauch': 'Verbrauch m³'}
    table = [[line['label'], names[line['key']], _eur(line['share']), 'ja' if line['allocatable'] else 'nein']
             for line in lines]
    table.append(['Erhaltungsrücklage (Zuführung)', 'Miteigentumsanteil', _eur(reserve), 'nein'])
    table.append(_bold('Summe Ihrer Kosten', '', _eur(totals['cost'] + reserve), ''))
    table.append(['davon auf Mieter umlagefähig', '', _eur(totals['allocatable']), ''])
    if not plan:
        table.append(['geleistete Vorauszahlungen', '', _eur(totals['due']), ''])
        table.append(_bold(_result_label(totals['result']), '', _eur(abs(totals['result'])), ''))
    doc.table([('Kostenart', 190, 'left'), ('Verteilerschlüssel', 110, 'left'), ('Ihr Anteil EUR', 90, 'right'),
               ('umlagefähig', 70, 'left')], table, size=9)
    doc.space(10)
    if plan:
        valid = datetime.date.fromisoformat(weg['new_from']).strftime('%d.%m.%Y')
        doc.text(f"Neues Hausgeld ab {valid}: {_eur(flat['new'])} EUR monatlich (bisher {_eur(flat['hausgeld'])} EUR).",
                 size=10)
    else:
        doc.text('Die Grundsteuer ist nicht Gegenstand dieser Abrechnung; sie wird von der Stadt direkt erhoben.', size=10)
    return _close(doc, 'sperber', 'Inhaber: S. Muster')


_WRITERS = {'kranich': _kranich, 'lerche': _lerche, 'sperber': _sperber}


def statement(unit: str) -> tuple:
    """``(file name, PDF)`` of the manager's statement of 2025 for one flat."""
    weg = WEGS[UNIT_WEG[unit]]
    return f'Abrechnung {YEAR} {unit}.pdf', _WRITERS[weg['manager']](unit, False)


def budget(unit: str) -> tuple:
    """``(file name, PDF)`` of the manager's budget of 2026 for one flat."""
    weg = WEGS[UNIT_WEG[unit]]
    return f'Wirtschaftsplan {YEAR + 1} {unit}.pdf', _WRITERS[weg['manager']](unit, True)


def _letter(sender: str, day: str, title: str, body: list, extra: str = '') -> bytes:
    doc = _sheet(sender, day, title, [])
    for item in body:
        if isinstance(item, tuple):
            doc.ensure(16)
            doc.text_at(doc.left, doc.y + 10, item[0], 10)
            doc.text_at(doc.right, doc.y + 10, item[1], 10, align='right')
            doc.y += 15
        elif item == '-':
            doc.rule()
            doc.y += 4
        else:
            doc.text(item, size=10)
            doc.space(3)
    return _close(doc, sender, extra)


# ── tenancy agreements ───────────────────────────────────────────────────────
# Three leases come with their written contract, each written the way another landlord writes
# his: lease key -> what the contract adds to the lease (the deposit, the day it was signed).
CONTRACTS = {
    'og1': dict(deposit=264000, signed='2018-08-10'),
    'we11': dict(deposit=216000, signed='2019-05-14'),
    'we5': dict(deposit=237000, signed='2023-12-12'),
}


_MONTHS = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober', 'November',
           'Dezember']


def _named(contact_key: str) -> str:
    contact = CONTACTS[contact_key]
    return f"{contact['FirstName']} {contact['LastName']}"


def _contract_sheet(key: str, title: str):
    signed = datetime.date.fromisoformat(CONTRACTS[key]['signed'])
    doc = pdfgen.Document(title=title, author=OWNERS, created=datetime.datetime.combine(signed, datetime.time(9, 0)))
    doc.text(title, size=14, bold=True)
    doc.space(10)
    return doc, signed.strftime('%d.%m.%Y')


def _sign(doc, signed: str) -> bytes:
    doc.space(30)
    doc.text(f'Beispielstadt, den {signed}', size=10)
    doc.space(28)
    doc.text('(Vermieter)                                                  (Mieter)', size=9, gray=True)
    return doc.render()


def _contract_table(key: str) -> bytes:
    """Parties in lines of their own with the role below, the rent as a table with its total."""
    lease, extra = LEASES[key], CONTRACTS[key]
    weg, flat, where = _flat_text(lease['unit'])
    doc, signed = _contract_sheet(key, 'Wohnraummietvertrag')
    start = datetime.date.fromisoformat(lease['start']).strftime('%d.%m.%Y')
    for line in ('zwischen', f"{OWNERS}, {', '.join(OWNER_ADDRESS)}", '- Vermieter -', 'und',
                 ' und '.join(f"{CONTACTS[t]['Salutation']} {_named(t)}" for t in lease['tenants']), '- Mieterin -',
                 'wird folgender Mietvertrag geschlossen:'):
        doc.text(line, size=10)
    doc.space(8)
    doc.text('§ 1 Mieträume', size=10, bold=True)
    doc.text(f"Vermietet wird die Wohnung Nr. {flat['no']} im Haus {where} ({flat['Location']}, {flat['LivingArea']},00 m², "
             f"{flat['Rooms']} Zimmer). Die Wohnung wird von {lease['persons']} Personen bezogen.", size=10)
    doc.space(6)
    doc.text('§ 2 Mietzeit', size=10, bold=True)
    doc.text(f'Das Mietverhältnis beginnt am {start} und läuft auf unbestimmte Zeit. Die Kündigung ist spätestens am '
             'dritten Werktag eines Kalendermonats zum Ablauf des übernächsten Monats zulässig.', size=10)
    doc.space(6)
    doc.text('§ 3 Miete', size=10, bold=True)
    doc.table([('Die Miete beträgt monatlich', 330, 'left'), ('EUR', 100, 'right')], [
        ['Grundmiete', f"{_eur(lease['rent'])} EUR"], ['Betriebskostenvorauszahlung', f"{_eur(lease['advance'])} EUR"],
        _bold('Gesamtmiete', f"{_eur(lease['rent'] + lease['advance'])} EUR")], size=10)
    doc.space(6)
    doc.text('§ 4 Kaution', size=10, bold=True)
    doc.text(f"Der Mieter leistet eine Mietsicherheit in Höhe von {_eur(extra['deposit'])} EUR.", size=10)
    return _sign(doc, signed)


def _contract_sentences(key: str) -> bytes:
    """Parties behind their role, everything else in numbered sentences, amounts without cents."""
    lease, extra = LEASES[key], CONTRACTS[key]
    unit = HOUSE_UNITS[lease['unit']]
    doc, signed = _contract_sheet(key, f"Mietvertrag Nr. MV-{lease['start'][:7]}")
    start = datetime.date.fromisoformat(lease['start'])
    month = _MONTHS[start.month - 1]
    whole = lambda cents: _number(cents // 100)      # noqa: E731
    for line in (f"Vermieter: {OWNERS}, {', '.join(OWNER_ADDRESS)}",
                 f"Mieter: {' und '.join(_named(t) for t in lease['tenants'])}, bisher wohnhaft Neuer Weg 2, 54321 Beispielstadt",
                 f"1. Mietsache ist die Wohnung im {unit['Location']} des Hauses {HOUSE['Street']} in {HOUSE['City']} "
                 f"({unit['LivingArea']} m², {unit['Rooms']} Zimmer). Sie wird von {lease['persons']} Personen bewohnt.",
                 f'2. Das Mietverhältnis beginnt am {start.day}. {month} {start.year} und läuft auf unbestimmte Zeit.',
                 f"3. Die monatliche Nettokaltmiete beträgt {whole(lease['rent'])},- €. Daneben zahlt der Mieter eine "
                 f"Vorauszahlung auf die Betriebskosten in Höhe von {whole(lease['advance'])} € monatlich. Über die "
                 'Betriebskosten wird jährlich abgerechnet.',
                 f"4. Die Mieter zahlen eine Kaution von {whole(extra['deposit'])} Euro.",
                 '5. Schönheitsreparaturen und kleine Instandhaltungen bis 100,00 EUR im Einzelfall trägt der Mieter.'):
        doc.text(line, size=10)
        doc.space(5)
    return _sign(doc, signed)


def _contract_list(key: str) -> bytes:
    """Parties in one sentence, the rent as a list with a heating advance and "insgesamt"."""
    lease, extra = LEASES[key], CONTRACTS[key]
    weg, flat, where = _flat_text(lease['unit'])
    tenant = CONTACTS[lease['tenants'][0]]
    doc, signed = _contract_sheet(key, 'Mietvertrag über Wohnraum')
    start = datetime.date.fromisoformat(lease['start'])
    total = lease['rent'] + lease['advance'] + lease['heating']
    doc.text(f"Zwischen Jana Sommer und Felix Sommer, {', '.join(OWNER_ADDRESS)} (nachfolgend Vermieter genannt) und den "
             f"Eheleuten {tenant['FirstName']} {tenant['LastName']} (nachfolgend Mieter genannt) wird folgender Vertrag "
             'geschlossen.', size=10)
    doc.space(8)
    doc.text(f"Vermietet wird die Wohnung Nr. {flat['no']} im {flat['Location'].replace('OG', 'Obergeschoss')} des Hauses "
             f"{weg['street']} in {weg['place']}. Das Mietverhältnis beginnt am {start.day}. {_MONTHS[start.month - 1]} "
             f"{start.year}.", size=10)
    doc.space(8)
    doc.text('Die Miete setzt sich monatlich wie folgt zusammen:', size=10)
    for label, cents in (('Nettokaltmiete', lease['rent']), ('Vorauszahlung auf die Betriebskosten', lease['advance']),
                         ('Vorauszahlung auf Heizung und Warmwasser', lease['heating']), ('insgesamt monatlich', total)):
        doc.text(f'{label}: {_eur(cents)} €', size=10)
    doc.space(8)
    doc.text(f"Die Mieter zahlen eine Kaution in Höhe von drei Nettokaltmieten, das sind {_eur(extra['deposit'])} €. "
             f"Die Wohnung wird von {lease['persons']} Personen bewohnt.", size=10)
    return _sign(doc, signed)


def contract(key: str) -> tuple:
    """``(file name, PDF)`` of the written tenancy agreement of a lease."""
    writer = {'og1': _contract_sentences, 'we11': _contract_list, 'we5': _contract_table}[key]
    names = ' '.join(CONTACTS[t]['LastName'] for t in LEASES[key]['tenants'][:1])
    return f"{CONTRACTS[key]['signed'].replace('-', '')} Mietvertrag {names}.pdf", writer(key)


def tax_notice(unit: str) -> tuple:
    """``(file name, PDF)`` of the land tax notice of 2025 for one flat in a condominium."""
    weg, flat, where = _flat_text(unit)
    amount = flat['tax']
    return f'Grundsteuer {YEAR} {unit}.pdf', _letter(weg['town'], f'{YEAR}-01-16', f'Grundsteuerbescheid für das Kalenderjahr {YEAR}', [
        f"Kassenzeichen: 7-{flat['no']:04d}-{flat['share']}", f'Datum des Bescheids: 16.01.{YEAR}',
        f"Objekt: {where}, Wohnung Nr. {flat['no']}", '-',
        ('Grundsteuermessbetrag', f'{_eur(amount // 5)} EUR'), ('Hebesatz', '500 %'), '-',
        ('Jahresbetrag Grundsteuer B', f'{_eur(amount)} EUR'), '-',
        f'Der Jahresbetrag ist am 15.08.{YEAR} fällig.'], 'Steueramt')


def invoices() -> list:
    """``(key, file name, PDF)`` of the papers for the house the Sommers own alone."""
    where = 'Ahornstraße 7, 54321 Beispielstadt'
    amount = {key: sum(cents for _, cents in data['lines']) for key, data in INVOICES.items()}
    water, sewage = (cents for _, cents in INVOICES['wasser']['lines'])
    return [
        ('grundsteuer', f'Grundsteuerbescheid {YEAR} Ahorn7.pdf', _letter('stadt', INVOICES['grundsteuer']['day'],
         f'Grundsteuerbescheid für das Kalenderjahr {YEAR}', [
             'Kassenzeichen: 5-0077-21', f'Datum des Bescheids: 14.01.{YEAR}', f'Objekt: {where}', '-',
             ('Grundsteuermessbetrag', f"{_eur(amount['grundsteuer'] // 5)} EUR"), ('Hebesatz', '500 %'), '-',
             ('Jahresbetrag Grundsteuer B', f"{_eur(amount['grundsteuer'])} EUR"), '-',
             f'Der Jahresbetrag ist am 01.07.{YEAR} fällig.'], 'Steueramt')),
        ('wasser', f'Jahresabrechnung Wasser {YEAR} Ahorn7.pdf', _letter('stadtwerke', INVOICES['wasser']['day'],
         f'Jahresabrechnung Wasser und Abwasser {YEAR}', [
             'Vertragskonto: 400123', f'Rechnungsnummer: W-{YEAR}-88213', f'Rechnungsdatum: 20.01.{YEAR + 1}',
             f'Verbrauchsstelle: {where}', f'Abrechnungszeitraum: 01.01.{YEAR} - 31.12.{YEAR}', '-',
             ('Trinkwasser 392 m³', f'{_eur(water)} EUR'), ('Schmutzwasser 392 m³', f'{_eur(sewage)} EUR'), '-',
             ('Rechnungsbetrag', f"{_eur(amount['wasser'])} EUR"), '-',
             f'Bitte überweisen Sie den Betrag bis zum 03.02.{YEAR + 1}.'])),
        ('strom', f'Stromabrechnung {YEAR} Allgemeinstrom Ahorn7.pdf', _letter('stadtwerke', INVOICES['strom']['day'],
         f'Stromabrechnung {YEAR}', [
             'Vertragskonto: 400555', f'Rechnungsnummer: S-{YEAR}-40917', f'Rechnungsdatum: 13.01.{YEAR + 1}',
             f'Verbrauchsstelle: {where}, Allgemeinstrom Treppenhaus und Außenbeleuchtung',
             f'Abrechnungszeitraum: 01.01.{YEAR} - 31.12.{YEAR}', '-',
             ('Verbrauch 960 kWh', '297,60 EUR'), ('Grundpreis', '115,20 EUR'), '-',
             ('Rechnungsbetrag', f"{_eur(amount['strom'])} EUR"), '-',
             f'Bitte überweisen Sie den Betrag bis zum 27.01.{YEAR + 1}.'])),
        ('feger', f'Rechnung Schornsteinfeger {YEAR} Ahorn7.pdf', _letter('feger', INVOICES['feger']['day'],
         'Rechnung über Schornsteinfegerarbeiten', [
             'Rechnungs-Nr.: 2025-0312', f'Rechnungsdatum: 10.03.{YEAR}', f'Liegenschaft: {where}', '-',
             ('Kehrarbeiten und Abgaswegeüberprüfung', '125,00 EUR'), '-',
             ('Summe netto', '125,00 EUR'), ('19 % Umsatzsteuer', '23,75 EUR'),
             ('Gesamtbetrag', f"{_eur(amount['feger'])} EUR"), '-',
             ('darin enthaltene Arbeitskosten', f"{_eur(INVOICES['feger']['labor'])} EUR"),
             'Der Betrag ist innerhalb von 14 Tagen fällig.'], 'Bevollmächtigter Bezirksschornsteinfeger')),
        ('putz', f'Rechnung Treppenhausreinigung {YEAR} Ahorn7.pdf', _letter('putz', INVOICES['putz']['day'], 'Rechnung', [
            'Rechnungsnummer: 25-1208', f'Rechnungsdatum: 08.12.{YEAR}', f'Objekt: {where}',
            f'Leistungszeitraum: 01.01.{YEAR} - 31.12.{YEAR}', '-',
            ('Treppenhausreinigung wöchentlich, 52 Einsätze', '1.310,92 EUR'), '-',
            ('Nettobetrag', '1.310,92 EUR'), ('zzgl. 19 % MwSt', '249,08 EUR'),
            ('Rechnungsbetrag', f"{_eur(amount['putz'])} EUR"), '-',
            ('darin enthaltener Lohnanteil (brutto)', f"{_eur(INVOICES['putz']['labor'])} EUR"),
            f'Zahlbar bis 22.12.{YEAR} ohne Abzug.'])),
        ('garten', f'Rechnung Gartenpflege {YEAR} Ahorn7.pdf', _letter('garten', INVOICES['garten']['day'], 'Rechnung', [
            'Rechnungsnummer: 2025-233', f'Rechnungsdatum: 14.10.{YEAR}', f'Objekt: {where}',
            f'Leistungszeitraum: 01.04.{YEAR} - 30.09.{YEAR}', '-',
            ('Gartenpflege Vorgarten und Hof, 6 Einsätze', '504,20 EUR'), ('Entsorgung Grünschnitt', '151,26 EUR'), '-',
            ('Nettobetrag', '655,46 EUR'), ('zzgl. 19 % MwSt', '124,54 EUR'),
            ('Rechnungsbetrag', f"{_eur(amount['garten'])} EUR"), '-',
            ('darin enthaltener Lohnanteil (brutto)', f"{_eur(INVOICES['garten']['labor'])} EUR"),
            f'Zahlbar bis 28.10.{YEAR} ohne Abzug.'])),
        ('muell', f'Abfallgebuehrenbescheid {YEAR} Ahorn7.pdf', _letter('abfall', INVOICES['muell']['day'],
         f'Abfallgebührenbescheid {YEAR}', [
             'Buchungszeichen: 9912044', f'Datum: 04.02.{YEAR}', f'Grundstück: {where}', f'Veranlagungsjahr {YEAR}', '-',
             ('Restmüll 240 l, 14-täglich', '412,00 EUR'), ('Biotonne 120 l', '212,00 EUR'), '-',
             ('Jahresbetrag', f"{_eur(amount['muell'])} EUR"), '-', f'Fällig am 15.03.{YEAR}.'],
            'Eigenbetrieb des Beispielkreises')),
    ]


# ── the bank account ─────────────────────────────────────────────────────────

def movements() -> list:
    """Every movement of the Sommers' account from January 2025 to November 2026, oldest first.
    Each row carries, besides what a bank statement says, what it is (``Is``: a tuple the walk
    and the tests use to know the right booking)."""
    rows = []

    def add(day, cents, who, purpose, what):
        contact = CONTACTS[who]
        name = contact.get('Company') or f"{contact['FirstName']} {contact['LastName']}"
        rows.append({'BookingDate': day, 'ValueDate': day, 'AmountCents': cents, 'CounterpartyName': name,
                     'CounterpartyIBAN': contact['Iban'], 'Purpose': purpose, 'CreditorID': '', 'MandateRef': '',
                     'Is': what})

    months = [(YEAR, month) for month in range(1, 13)] + [(YEAR + 1, month) for month in range(1, 12)]
    for year, month in months:
        first = f'{year}-{month:02d}-01'
        for key, lease in LEASES.items():
            if lease.get('own_use') or lease['start'] > f'{year}-{month:02d}-28' or (lease['end'] and lease['end'] < first):
                continue
            total = lease['rent'] + lease['advance'] + lease.get('heating', 0)
            add(f'{year}-{month:02d}-03', total, lease['tenants'][0], f"{lease['purpose']} {month:02d}/{year}",
                ('rent', key, first))
        for weg_key, weg in WEGS.items():
            for unit, flat in weg['units'].items():
                amount = flat['new'] if first >= weg['new_from'] else flat['hausgeld']
                add(f'{year}-{month:02d}-02', -amount, weg['manager'],
                    f"Hausgeld WEG {weg['street']} WE {flat['no']} {month:02d}/{year}", ('hausgeld', unit, first))
    for key, invoice in INVOICES.items():
        add(invoice['paid'], -sum(cents for _, cents in invoice['lines']), invoice['sender'], invoice['purpose'],
            ('invoice', key))
    for unit, weg_key in UNIT_WEG.items():
        weg = WEGS[weg_key]
        flat = weg['units'][unit]
        add(f'{YEAR}-08-15', -flat['tax'], weg['town'],
            f"Grundsteuer {YEAR} Kassenzeichen 7-{flat['no']:04d}-{flat['share']} {weg['street']} Whg {flat['no']}",
            ('tax', unit))
        result = statement_totals(unit)['result']
        add(f'{YEAR + 1}-04-15', -result, weg['manager'],
            f"{'Nachzahlung' if result > 0 else 'Guthaben'} Hausgeldabrechnung {YEAR} WEG {weg['street']} WE {flat['no']}",
            ('weg_result', unit))
    rows.sort(key=lambda row: (row['BookingDate'], -row['AmountCents']))
    return rows


def bank_statement(rows: list) -> bytes:
    """The movements as a camt.053 file, as a bank offers it for download."""
    plain = [{k: v for k, v in row.items() if k != 'Is'} for row in rows]
    return papers.camt_statement(plain, OWN_IBAN, OPENING_BALANCE_CENTS, 'SOMMER-2025-2026')
