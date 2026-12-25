# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The statement a tenant receives, as a PDF.

One letter per lease: address, the object and the period, a table with every cost, the key it
was allocated by, the total basis, the tenant's basis and the tenant's amount; then the
advance payments and the balance. If the user wants it, the letter goes on to the new advance, with
the whole rent before and after it (``advances``). Labour costs that count for section 35a of the
German income tax act are listed separately when there are any.

The wording around the table comes from the client's settings and can be changed there. The
defaults are neutral; they are no legal advice.
"""
import datetime
from decimal import Decimal

from .. import addresses, contacts, money, pdfgen, properties
from ..choices import ALLOCATION_KEYS, METER_TYPES
from ..util import fmt_date, fmt_iban

DEFAULTS = {
    'settlement_intro': 'nachfolgend erhalten Sie die Abrechnung der Betriebskosten für den oben genannten Zeitraum.',
    'settlement_closing': 'Die Belege zu dieser Abrechnung können Sie nach Terminabsprache einsehen.',
    'settlement_due_days': '30',
    'settlement_advance': 'Ihre monatliche Vorauszahlung wird an das Ergebnis dieser Abrechnung angepasst.',
}


def _setting(db, key: str) -> str:
    return db.setting(key) or DEFAULTS.get(key, '')


def due_days(db) -> int:
    """How many days a tenant has to pay what is left."""
    return int(_setting(db, 'settlement_due_days'))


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


def recipient(db, row, today: str) -> addresses.Recipient:
    """The tenant the letter for this ``row`` of ``settlement.compute`` goes to, with the address that stands in it."""
    return addresses.for_letter(db, _tenants(db, row), row['unit'], today)


def _address_field(db, row, today: str) -> list:
    names = [line for tenant in _tenants(db, row) for line in contacts.letter_name(tenant).split('\n')]
    return names + contacts.address_lines(recipient(db, row, today).contact)


def _tenants(db, row) -> list:
    from .. import leases
    return leases.tenants(db, row['lease']['ID']) if row['lease'] else []


def _salutation(db, row) -> str:
    tenants = _tenants(db, row)
    if len(tenants) == 1 and tenants[0]['LastName'] and tenants[0]['Salutation'] in ('Herr', 'Frau'):
        return ('Sehr geehrter Herr ' if tenants[0]['Salutation'] == 'Herr' else 'Sehr geehrte Frau ') \
            + tenants[0]['LastName'] + ','
    return 'Sehr geehrte Damen und Herren,'


def _new_advance(doc, db, change) -> None:
    """The advance from now on (``advances.Outlook``), with the whole rent around it: what the tenant has to change is the sum."""
    day, rows = fmt_date(change.day), [[name, money.fmt(before), money.fmt(after)] for name, before, after in change.lines]
    total = [sum(cents) for cents in zip(*(amounts for _, *amounts in change.lines))]
    doc.ensure(110 + 14 * len(rows))                 # it stays on one page
    doc.text(f'Neue Vorauszahlung ab {day}', size=10, bold=True)
    doc.space(3)
    doc.text(f"{_setting(db, 'settlement_advance')} Ihr Anteil an den Betriebskosten entspricht {money.fmt(change.per_month)} im Monat.", size=10)
    doc.space(5)
    rows.append({'cells': ['Gesamtmiete', *map(money.fmt, total)], 'bold': True, 'rule': True})
    doc.table([('Miete im Monat', 230, 'left'), ('bisher', 90, 'right'), (f'neu ab {day}', 90, 'right')], rows, size=8.5)
    doc.space(5)
    doc.text(f'Ab dem {day} sind damit monatlich {money.fmt(total[1])} zu zahlen. Bitte passen Sie einen Dauerauftrag entsprechend an.', size=10)
    doc.space(8)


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
    for line in _address_field(db, row, today):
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
        due = datetime.date.fromisoformat(today) + datetime.timedelta(days=due_days(db))
        text = f'Bitte überweisen Sie die Nachzahlung von {money.fmt(balance)} bis zum {due.strftime("%d.%m.%Y")}'
        text += f' auf das Konto {fmt_iban(iban)}.' if iban else '.'
        doc.text(text, size=10)
    elif balance < 0:
        doc.text(f'Das Guthaben von {money.fmt(-balance)} wird Ihnen erstattet.', size=10)
    doc.space(6)

    if row['new_advance']:
        _new_advance(doc, db, row['new_advance'])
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
