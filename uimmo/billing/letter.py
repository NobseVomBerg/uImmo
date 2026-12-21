# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The statement a tenant receives, as a PDF.

One letter per lease: address, the object and the period, a table with every cost, the key it
was allocated by, the total basis, the tenant's basis and the tenant's amount; then the
advance payments and the balance. Labour costs that count for section 35a of the German
income tax act are listed separately when there are any.

The wording around the table comes from the client's settings and can be changed there. The
defaults are neutral; they are no legal advice.
"""
import datetime
from decimal import Decimal

from .. import contacts, money, pdfgen, properties
from ..choices import ALLOCATION_KEYS, METER_TYPES
from ..util import fmt_date, fmt_iban

DEFAULTS = {
    'settlement_intro': 'nachfolgend erhalten Sie die Abrechnung der Betriebskosten für den oben genannten Zeitraum.',
    'settlement_closing': 'Die Belege zu dieser Abrechnung können Sie nach Terminabsprache einsehen.',
    'settlement_due_days': '30',
}


def _setting(db, key: str) -> str:
    return db.setting(key) or DEFAULTS.get(key, '')


def _number(value: Decimal, digits: int = 2) -> str:
    quantized = f'{Decimal(value):,.{digits}f}'
    return quantized.replace(',', ' ').replace('.', ',').replace(' ', '.')


def key_label(key: str, meter_type: str = '') -> str:
    if key == 'consumption' and meter_type in METER_TYPES:
        return f'Verbrauch {METER_TYPES[meter_type][0]} ({METER_TYPES[meter_type][1]})'
    units = {'living_area': 'Wohnfläche (m²)', 'usable_area': 'Nutzfläche (m²)',
             'total_area': 'Wohn- und Nutzfläche (m²)', 'units': 'Einheiten',
             'persons': 'Personentage', 'share': 'Miteigentumsanteile', 'direct': 'direkt'}
    return units.get(key, ALLOCATION_KEYS.get(key, key))


def basis_text(key: str, value: Decimal) -> str:
    if key == 'direct':
        return ''
    if key in ('persons',):
        return _number(value, 0)
    return _number(value, 3 if key == 'consumption' else 2)


def _recipient(db, row) -> list:
    tenants = [t for t in _tenants(db, row)]
    if not tenants:
        return ['']
    lines = []
    for tenant in tenants:
        lines.extend(contacts.letter_name(tenant).split('\n'))
    first = tenants[0]
    if first['Street']:
        rest = contacts.address_lines(first)[len(contacts.letter_name(first).split('\n')):]
        return lines + rest
    place = properties.address(db, row['unit'])
    return lines + [place['Street'], f"{place['PostalCode']} {place['City']}".strip()]


def _tenants(db, row) -> list:
    from .. import leases
    return leases.tenants(db, row['lease']['ID']) if row['lease'] else []


def _salutation(db, row) -> str:
    tenants = _tenants(db, row)
    if len(tenants) == 1 and tenants[0]['LastName'] and tenants[0]['Salutation'] in ('Herr', 'Frau'):
        return ('Sehr geehrter Herr ' if tenants[0]['Salutation'] == 'Herr' else 'Sehr geehrte Frau ') \
            + tenants[0]['LastName'] + ','
    return 'Sehr geehrte Damen und Herren,'


def build(db, computed: dict, row: dict, today: str) -> bytes:
    """PDF of the statement for one occupancy (``row`` of ``settlement.compute``)."""
    settlement, top, slot = computed['settlement'], computed['property'], row['slot']
    sender = _setting(db, 'sender_name')
    sender_address = [line for line in _setting(db, 'sender_address').split('\n') if line.strip()]
    created = datetime.datetime.combine(datetime.date.fromisoformat(today), datetime.time(12, 0))
    doc = pdfgen.Document(title=settlement['Title'], author=sender, footer=settlement['Title'], created=created)

    # address window
    doc.y = 120
    if sender:
        doc.text(' · '.join([sender] + sender_address), size=7, gray=True, width=240)
    doc.y = 136
    for line in _recipient(db, row):
        doc.text(line, size=11, width=240)
    place = (sender_address[-1].split(' ', 1)[-1] + ', ') if sender_address else ''
    doc.text_at(doc.right, 150, f'{place}{fmt_date(today)}', 10, align='right')

    doc.y = 262
    doc.text(settlement['Title'], size=13, bold=True)
    doc.space(6)
    where = properties.address(db, top)
    unit = row['unit']
    unit_text = '' if unit['ID'] == top['ID'] else ' – ' + ' '.join(
        p for p in (unit['Name'] or unit['Abbreviation'], unit['Location']) if p)
    doc.text(f"Objekt: {where['Street']}, {where['PostalCode']} {where['City']}{unit_text}", size=10)
    doc.text(f"Abrechnungszeitraum: {fmt_date(computed['first'].isoformat())} bis "
             f"{fmt_date(computed['last'].isoformat())} ({computed['period_days']} Tage)", size=10)
    doc.text(f"Ihr Nutzungszeitraum: {fmt_date(slot.first.isoformat())} bis {fmt_date(slot.last.isoformat())} "
             f"({slot.days} Tage)", size=10)
    doc.space(10)
    doc.text(_salutation(db, row), size=10)
    doc.space(4)
    doc.text(_setting(db, 'settlement_intro'), size=10)
    doc.space(10)

    columns = [('Kostenart', 130, 'left'), ('Gesamtkosten', 66, 'right'), ('Umlageschlüssel', 110, 'left'),
               ('Gesamt', 55, 'right'), ('Ihr Anteil', 55, 'right'), ('Ihr Betrag', 67, 'right')]
    table = []
    for line in row['lines']:
        item, share = line['item'], line['share']
        label = item['Label'] + (f" ({item['UnitAbbreviation']})" if item['UnitAbbreviation'] else '')
        if item['SourceTotalCents'] is not None:
            # taken from the statement of the property manager: the cost of the whole house and its key
            table.append([item['Label'], money.fmt(item['SourceTotalCents']),
                          item['SourceKey'] or 'laut Hausgeldabrechnung', '', '', money.fmt(share.cents)])
            continue
        table.append([label, money.fmt(item['AmountCents']), key_label(share.key, item['MeterType']),
                      basis_text(share.key, share.total_basis), basis_text(share.key, share.own_basis),
                      money.fmt(share.cents)])
    table.append({'cells': ['Ihr Anteil an den Betriebskosten', '', '', '', '', money.fmt(row['cost_cents'])],
                  'bold': True, 'rule': True})
    mode = 'vereinbart' if settlement['AdvanceMode'] == 'agreed' else 'geleistet'
    table.append([f'Vorauszahlungen ({mode})', '', '', '', '', money.fmt(-row['advance_cents'])])
    balance = row['balance_cents']
    result_label = 'Nachzahlung' if balance > 0 else 'Guthaben' if balance < 0 else 'Ausgeglichen'
    table.append({'cells': [result_label, '', '', '', '', money.fmt(abs(balance))], 'bold': True, 'rule': True})
    doc.table(columns, table, size=8.5)
    doc.space(8)

    if slot.days != computed['period_days']:
        doc.text('Ihr Nutzungszeitraum ist kürzer als der Abrechnungszeitraum. Ihre Anteile sind deshalb nach '
                 'Tagen gewichtet.', size=9)
        doc.space(4)
    iban = _setting(db, 'sender_iban')
    if balance > 0:
        days = int(_setting(db, 'settlement_due_days') or 30)
        due = datetime.date.fromisoformat(today) + datetime.timedelta(days=days)
        text = f'Bitte überweisen Sie die Nachzahlung von {money.fmt(balance)} bis zum {due.strftime("%d.%m.%Y")}'
        text += f' auf das Konto {fmt_iban(iban)}.' if iban else '.'
        doc.text(text, size=10)
    elif balance < 0:
        doc.text(f'Das Guthaben von {money.fmt(-balance)} wird Ihnen erstattet.', size=10)
    doc.space(6)

    if row['labor_cents'] > 0:
        doc.ensure(80)
        doc.text('In Ihrem Anteil enthaltene Arbeitskosten (haushaltsnahe Dienstleistungen und '
                 'Handwerkerleistungen, § 35a EStG)', size=9.5, bold=True)
        doc.space(3)
        labor_rows = [[line['item']['Label'], money.fmt(line['share'].labor_cents)]
                      for line in row['lines'] if line['share'].labor_cents]
        labor_rows.append({'cells': ['Summe', money.fmt(row['labor_cents'])], 'bold': True, 'rule': True})
        doc.table([('Kostenart', 300, 'left'), ('Ihr Anteil Arbeitskosten', 110, 'right')], labor_rows, size=8.5)
        doc.space(8)

    doc.ensure(95)                         # closing and signature stay on one page
    closing = _setting(db, 'settlement_closing')
    if closing:
        doc.text(closing, size=10)
        doc.space(10)
    doc.text('Mit freundlichen Grüßen', size=10)
    doc.space(18)
    doc.text(sender, size=10)
    return doc.render()
