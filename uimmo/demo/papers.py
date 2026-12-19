# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Made-up papers for the demo: a bank statement file, receipts as PDF, pictures.

The receipts are written with the app's own PDF writer and then go through the same upload
and recognition as a real file would. Their wording follows what such papers usually say, so
the recognition has something honest to chew on: a net amount next to the gross amount, a
due date next to the invoice date, a customer number next to the invoice number.
"""
import datetime
import io
from xml.sax.saxutils import escape

from .. import money, pdfgen
from .seed import IBANS, SUPPLIERS

RECIPIENT = ['Frau', 'Erika Beispiel', 'Musterallee 1', '12345 Musterstadt']
SUPPLIER_INFO = {key: (name, street) for key, name, street, _ in SUPPLIERS}


def camt_statement(rows: list, account_iban: str, opening_cents: int, statement_id: str) -> bytes:
    """A camt.053 document with the given rows - the file a bank would offer for download."""
    total = sum(r['AmountCents'] for r in rows)

    def balance(code, cents, day):
        return (f'<Bal><Tp><CdOrPrtry><Cd>{code}</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">{money.plain(abs(cents))}</Amt>'
                f'<CdtDbtInd>{"CRDT" if cents >= 0 else "DBIT"}</CdtDbtInd><Dt><Dt>{day}</Dt></Dt></Bal>')

    entries = []
    for number, row in enumerate(rows, 1):
        credit = row['AmountCents'] > 0
        party = 'Dbtr' if credit else 'Cdtr'
        related = ''
        if row['CounterpartyName']:
            creditor_id = ''
            if row['CreditorID'] and not credit:
                creditor_id = (f'<Id><PrvtId><Othr><Id>{escape(row["CreditorID"])}</Id><SchmeNm><Prtry>SEPA</Prtry>'
                               '</SchmeNm></Othr></PrvtId></Id>')
            related = (f'<RltdPties><{party}><Nm>{escape(row["CounterpartyName"])}</Nm>{creditor_id}</{party}>'
                       f'<{party}Acct><Id><IBAN>{row["CounterpartyIBAN"]}</IBAN></Id></{party}Acct></RltdPties>')
        mandate = f'<MndtId>{escape(row["MandateRef"])}</MndtId>' if row['MandateRef'] else ''
        entries.append(
            f'<Ntry><Amt Ccy="EUR">{money.plain(abs(row["AmountCents"]))}</Amt>'
            f'<CdtDbtInd>{"CRDT" if credit else "DBIT"}</CdtDbtInd><Sts>BOOK</Sts>'
            f'<BookgDt><Dt>{row["BookingDate"]}</Dt></BookgDt><ValDt><Dt>{row["ValueDate"]}</Dt></ValDt>'
            f'<AcctSvcrRef>{statement_id}-{number:05d}</AcctSvcrRef><NtryDtls><TxDtls>'
            f'<Refs><EndToEndId>NOTPROVIDED</EndToEndId>{mandate}</Refs>{related}'
            f'<RmtInf><Ustrd>{escape(row["Purpose"])}</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>')
    first, last = rows[0]['BookingDate'], rows[-1]['BookingDate']
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.08"><BkToCstmrStmt>'
            f'<GrpHdr><MsgId>{statement_id}</MsgId><CreDtTm>{last}T18:00:00</CreDtTm></GrpHdr>'
            f'<Stmt><Id>{statement_id}</Id><CreDtTm>{last}T18:00:00</CreDtTm>'
            f'<Acct><Id><IBAN>{account_iban}</IBAN></Id><Ccy>EUR</Ccy></Acct>'
            + balance('OPBD', opening_cents, first) + balance('CLBD', opening_cents + total, last)
            + ''.join(entries) + '</Stmt></BkToCstmrStmt></Document>').encode('utf-8')


def _letter(sender_key: str, day: str, title: str, body: list, footer_extra: str = '') -> bytes:
    """A one-page business letter. ``body`` holds ``(left text, right text)`` pairs or plain texts."""
    name, street = SUPPLIER_INFO[sender_key]
    created = datetime.datetime.combine(datetime.date.fromisoformat(day), datetime.time(9, 0))
    doc = pdfgen.Document(title=title, author=name, created=created)
    doc.text(name, size=14, bold=True)
    doc.text(f'{street} · 12345 Musterstadt', size=9, gray=True)
    doc.y = 130
    doc.text(f'{name} · {street} · 12345 Musterstadt', size=7, gray=True)
    for line in RECIPIENT:
        doc.text(line, size=11)
    doc.y = 250
    doc.text(title, size=13, bold=True)
    doc.space(10)
    for item in body:
        if isinstance(item, tuple):
            doc.ensure(16)
            doc.text_at(doc.left, doc.y + 10, item[0], 10, bold=item[0].startswith('*'))
            doc.text_at(doc.right, doc.y + 10, item[1], 10, align='right')
            doc.y += 15
        elif item == '-':
            doc.rule()
            doc.y += 4
        else:
            doc.text(item, size=10)
            doc.space(3)
    doc.y = max(doc.y + 20, 700)
    doc.rule()
    doc.y += 4
    doc.text(f'{name} · Bankverbindung: IBAN {IBANS[sender_key]} · {footer_extra}', size=7.5, gray=True)
    return doc.render()


def receipts_2025() -> list:
    """``(file name, PDF bytes)`` of the receipts that belong to payments of 2025."""
    return [
        ('Grundsteuerbescheid 2025.pdf', _letter('stadt', '2025-01-10', 'Grundsteuerbescheid für das Kalenderjahr 2025', [
            'Kassenzeichen: 50123456789', 'Datum des Bescheids: 10.01.2025',
            'Objekt: Lindenstraße 12, 12345 Musterstadt', '-',
            ('Grundsteuermessbetrag', '149,20 EUR'), ('Hebesatz', '500 %'), '-',
            ('Jahresbetrag Grundsteuer B', '746,00 EUR'), '-',
            'Fällig in vier Raten zu je 186,50 EUR am 15.02., 15.05., 15.08. und 15.11.2025.'], 'Steueramt')),
        ('Beitragsrechnung Gebaeude 2025.pdf', _letter('versicherung', '2024-12-12', 'Beitragsrechnung Wohngebäudeversicherung', [
            'Versicherungsschein-Nr.: 77-123456', 'Rechnungsdatum: 12.12.2024',
            'Versichertes Objekt: Lindenstraße 12, 12345 Musterstadt',
            'Versicherungszeitraum: 01.01.2025 - 31.12.2025', '-',
            ('Beitrag netto', '707,82 EUR'), ('Versicherungsteuer 19 %', '134,48 EUR'), '-',
            ('Zu zahlender Beitrag', '842,30 EUR'), '-',
            'Bitte überweisen Sie den Betrag bis zum 10.01.2025.'], 'Vorstand: Dr. Muster')),
        ('RE 2025-041 Gruenwerk.pdf', _letter('garten', '2025-04-14', 'Rechnung', [
            'Rechnungsnummer: 2025-041', 'Rechnungsdatum: 14.04.2025', 'Leistungsdatum: 10.04.2025',
            'Objekt: Lindenstraße 12, 12345 Musterstadt', '-',
            ('Gartenpflege Frühjahr: Rasen, Hecke, Beete (8 Std.)', '160,00 EUR'), ('Entsorgung Grünschnitt', '80,00 EUR'), '-',
            ('Nettobetrag', '240,00 EUR'), ('zzgl. 19 % MwSt', '45,60 EUR'), ('Rechnungsbetrag', '285,60 EUR'), '-',
            ('darin enthaltener Lohnanteil (brutto)', '190,40 EUR'), 'Zahlbar bis 28.04.2025 ohne Abzug.'], 'Inhaber: G. Muster')),
        ('RE 2025-102 Gruenwerk.pdf', _letter('garten', '2025-09-10', 'Rechnung', [
            'Rechnungsnummer: 2025-102', 'Rechnungsdatum: 10.09.2025', 'Leistungsdatum: 05.09.2025',
            'Objekt: Lindenstraße 12, 12345 Musterstadt', '-',
            ('Gartenpflege Herbst: Heckenschnitt, Laub (9 Std.)', '180,00 EUR'), ('Entsorgung Grünschnitt', '90,00 EUR'), '-',
            ('Nettobetrag', '270,00 EUR'), ('zzgl. 19 % MwSt', '51,30 EUR'), ('Rechnungsbetrag', '321,30 EUR'), '-',
            ('darin enthaltener Lohnanteil (brutto)', '214,20 EUR'), 'Zahlbar bis 24.09.2025 ohne Abzug.'], 'Inhaber: G. Muster')),
        ('Rechnung Schornsteinfeger 2025.pdf', _letter('schornsteinfeger', '2025-10-06', 'Rechnung über Schornsteinfegerarbeiten', [
            'Rechnungs-Nr.: 2025-1187', 'Rechnungsdatum: 06.10.2025', 'Liegenschaft: Lindenstraße 12, 12345 Musterstadt', '-',
            ('Kehrarbeiten Abgasanlage', '38,00 EUR'), ('Abgaswegeüberprüfung Gasfeuerstätte', '28,00 EUR'), '-',
            ('Summe netto', '66,00 EUR'), ('19 % Umsatzsteuer', '12,54 EUR'), ('Gesamtbetrag', '78,54 EUR'), '-',
            'Der Betrag ist innerhalb von 14 Tagen fällig.'], 'Bevollmächtigter Bezirksschornsteinfeger')),
        ('Rechnung Tropfnass 20250611.pdf', _letter('sanitaer', '2025-06-11', 'Rechnung', [
            'Rechnungsnummer: 20250611', 'Rechnungsdatum: 11.06.2025',
            'Bauvorhaben: Lindenstraße 12, Wohnung 3, Austausch Küchenarmatur', '-',
            ('Einhebelmischer Küche', '140,34 EUR'), ('Arbeitszeit 2,5 Std. inkl. Anfahrt', '205,88 EUR'), '-',
            ('Nettobetrag', '346,22 EUR'), ('zzgl. 19 % MwSt', '65,78 EUR'), ('Rechnungsbetrag brutto', '412,00 EUR'), '-',
            ('Lohnkosten inkl. MwSt', '245,00 EUR'), 'Zahlbar sofort ohne Abzug.'], 'Geschäftsführer: T. Muster')),
        ('Abfallgebuehrenbescheid 2025.pdf', _letter('abfall', '2025-02-03', 'Abfallgebührenbescheid 2025', [
            'Buchungszeichen: 7700815', 'Datum: 03.02.2025', 'Grundstück: Lindenstraße 12, 12345 Musterstadt',
            'Veranlagungsjahr 2025', '-',
            ('Restmüll 240 l, 14-täglich', '412,80 EUR'), ('Biotonne 120 l', '212,00 EUR'), '-',
            ('Jahresbetrag', '624,80 EUR'), '-', 'Fällig in zwei Raten zu je 312,40 EUR am 15.03. und 15.09.2025.'],
            'Eigenbetrieb des Musterkreises')),
    ]


def receipts_2026() -> list:
    """Receipts for payments of 2026. They stay unconfirmed in the demo, for trying things out."""
    return [
        ('Jahresabrechnung Wasser 2025.pdf', _letter('stadtwerke', '2026-02-05', 'Jahresabrechnung Wasser und Abwasser', [
            'Rechnungsnummer: 26-0004471', 'Vertragskonto: 400123456', 'Rechnungsdatum: 05.02.2026',
            'Verbrauchsstelle: Lindenstraße 12, 12345 Musterstadt',
            'Abrechnungszeitraum: 01.01.2025 - 31.12.2025', '-',
            ('Trinkwasser 272,8 m³', '654,72 EUR'), ('Schmutzwasser 272,8 m³', '927,52 EUR'), ('Grundpreise', '290,11 EUR'), '-',
            ('Gesamtkosten brutto', '1.872,35 EUR'), ('abzüglich geleistete Abschläge', '-1.776,00 EUR'), '-',
            ('Nachzahlung', '96,35 EUR'), '-', 'Der Betrag wird am 12.02.2026 von Ihrem Konto abgebucht.'],
            'Geschäftsführung: M. Muster')),
        ('Rechnung Hausmeister 2026-03.pdf', _letter('hausmeister', '2026-03-16', 'Rechnung', [
            'Rechnungsnummer: HM-2026-03', 'Rechnungsdatum: 16.03.2026', 'Objekt: Lindenstraße 12, 12345 Musterstadt',
            'Leistungszeitraum: 01.03.2026 - 31.03.2026', '-',
            ('Hausmeisterdienst pauschal', '100,84 EUR'), ('19 % MwSt', '19,16 EUR'), ('Rechnungsbetrag', '120,00 EUR'), '-',
            ('davon Lohnanteil', '120,00 EUR'), 'Zahlbar bis 20.03.2026.'], 'Inhaber: K. Krause')),
        ('RE 2026-038 Gruenwerk.pdf', _letter('garten', '2026-04-13', 'Rechnung', [
            'Rechnungsnummer: 2026-038', 'Rechnungsdatum: 13.04.2026', 'Leistungsdatum: 09.04.2026',
            'Objekt: Lindenstraße 12, 12345 Musterstadt', '-',
            ('Gartenpflege Frühjahr (8,5 Std.)', '170,00 EUR'), ('Entsorgung Grünschnitt', '80,00 EUR'), '-',
            ('Nettobetrag', '250,00 EUR'), ('zzgl. 19 % MwSt', '47,50 EUR'), ('Rechnungsbetrag', '297,50 EUR'), '-',
            ('darin enthaltener Lohnanteil (brutto)', '202,30 EUR'), 'Zahlbar bis 27.04.2026 ohne Abzug.'], 'Inhaber: G. Muster')),
    ]


def lease_paper() -> tuple:
    """A basic document that is no receipt: the first page of a lease."""
    created = datetime.datetime(2021, 4, 12, 10, 0)
    doc = pdfgen.Document(title='Mietvertrag', author='Erika Beispiel', created=created)
    doc.text('Mietvertrag über Wohnraum', size=15, bold=True)
    doc.space(12)
    for line in ('zwischen Erika Beispiel, Musterallee 1, 12345 Musterstadt (Vermieterin)',
                 'und Anna Berger (Mieterin)', '',
                 '§ 1 Mietsache: Wohnung 1, Erdgeschoss links, Lindenstraße 12, 12345 Musterstadt, 62 m², 2 Zimmer.',
                 '§ 2 Mietbeginn: 01.05.2021. Das Mietverhältnis läuft auf unbestimmte Zeit.',
                 '§ 3 Miete: Die Grundmiete beträgt monatlich 520,00 EUR. Daneben trägt die Mieterin die Betriebskosten '
                 'nach § 2 der Betriebskostenverordnung und leistet darauf Vorauszahlungen.',
                 '§ 4 Kaution: 1.560,00 EUR.', '', 'Musterstadt, den 12.04.2021'):
        doc.text(line, size=10.5)
        doc.space(5)
    return '20210412 Mietvertrag Berger.pdf', doc.render()


def pictures() -> list:
    """``(file name, PNG bytes, property key, picture type, description)``; empty without Pillow."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return []

    def png(image) -> bytes:
        buffer = io.BytesIO()
        image.save(buffer, 'PNG')
        return buffer.getvalue()

    def house(wall, roof, floors, columns):
        image = Image.new('RGB', (960, 640), (196, 222, 244))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 520, 960, 640), fill=(126, 168, 96))
        draw.rectangle((180, 220, 780, 540), fill=wall)
        draw.polygon(((150, 220), (480, 70), (810, 220)), fill=roof)
        width = 480 // columns
        for floor in range(floors):
            for column in range(columns):
                left = 220 + column * width + 20
                top = 250 + floor * (260 // floors)
                draw.rectangle((left, top, left + width - 60, top + 70), fill=(238, 244, 250), outline=(70, 70, 70), width=3)
        draw.rectangle((450, 440, 510, 540), fill=(110, 72, 44))
        return image

    def plan():
        image = Image.new('RGB', (900, 600), (255, 255, 255))
        draw = ImageDraw.Draw(image)
        draw.rectangle((60, 60, 840, 540), outline=(20, 20, 20), width=8)
        for line in (((450, 60), (450, 380)), ((60, 300), (450, 300)), ((450, 380), (840, 380)), ((620, 380), (620, 540))):
            draw.line(line, fill=(20, 20, 20), width=6)
        for position, label in (((200, 170), 'Wohnen'), ((210, 410), 'Schlafen'), ((610, 210), 'Kueche'),
                                ((500, 450), 'Bad'), ((700, 450), 'Flur')):
            draw.text(position, label, fill=(60, 60, 60))
        return image

    return [
        ('20240518 Strassenansicht.png', png(house((232, 214, 180), (150, 62, 48), 2, 4)), 'Linden12', 'main',
         'Ansicht von der Straße'),
        ('20240518 Grundriss Wohnung 1.png', png(plan()), 'WE1', 'floorplan', 'Grundriss Wohnung 1'),
        ('20230902 Gartenweg.png', png(house((214, 214, 220), (84, 84, 96), 3, 4)), 'Garten5', 'main', 'Gartenweg 5'),
    ]
