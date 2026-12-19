# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Let a local language model read a receipt. Optional, and never in charge.

The reader comes from uEinkommensteuer (``estlib/reading.py``), where every rule in it was paid
for with measurements on real receipts. It talks to an Ollama-compatible endpoint that the
client configures in the settings; without one, this module does nothing.

Three properties are not negotiable:

**Never blocking.** No model, no answer, a broken answer: ``read`` returns None and the result
of the fixed rules stands.

**Never unbounded.** A forced JSON schema can send a model into a loop. The token limit, the
bounded patterns and ``maxItems`` keep one unlucky document from costing minutes.

**Never trusted blindly.** The model transcribes; the code checks. An amount becomes the
document's total only when it stands in its own quote and the quote stands in the document
(``trusted_total``). Everything else the model says is shown as a remark.
"""
import base64
import http.client
import json
import re
import urllib.error
import urllib.request

from ..util import parse_date

TIMEOUT = 300
MAX_TOKENS = 6000
MAX_TEXT = 90000
MODEL_LABEL = 'laut Modell'

KINDS = ['rechnung', 'kassenbon', 'bescheinigung', 'nebenkostenabrechnung', 'wirtschaftsplan', 'mietvertrag',
         'nachtrag', 'bescheid', 'kontoauszug', 'sonstiges']
ROLES = ['ergebnis', 'vorauszahlung', 'monatssatz', 'posten', 'zwischensumme', 'historie', 'gegeben', 'rueckgeld']
# what the model calls a document, in the codes of this app (only where the two mean the same)
KIND_CODES = {'rechnung': 'invoice', 'kassenbon': 'invoice', 'nebenkostenabrechnung': 'operating_statement',
              'wirtschaftsplan': 'budget', 'mietvertrag': 'lease', 'nachtrag': 'lease', 'bescheid': 'notice',
              'kontoauszug': 'bank_statement'}

# Dates are transcribed, not converted: a grammar can constrain but it cannot compute.
DATE = {'type': 'string', 'maxLength': 40}
# A string, not a number: with "number" the grammar reads the German comma as the end of the
# value. Every repetition is bounded - an unlimited quantifier is a loop with an invitation.
AMOUNT = {'type': 'string', 'pattern': r'^-?([0-9]{1,3}(\.[0-9]{3}){0,4}|[0-9]{1,9}),[0-9]{2}$'}

SCHEMA = {
    'type': 'object',
    'properties': {
        'art': {'type': 'string', 'enum': KINDS},
        'belegdatum': DATE, 'zeitraum_von': DATE, 'zeitraum_bis': DATE, 'gueltig_ab': DATE,
        'gegenpartei': {'type': 'string', 'maxLength': 200},
        'objekt': {'type': 'string', 'maxLength': 200},
        'schluessel': {'type': 'array', 'maxItems': 10, 'items': {'type': 'string', 'maxLength': 80}},
        'betraege': {
            'type': 'array', 'maxItems': 40,
            'items': {'type': 'object', 'properties': {
                'bezeichnung': {'type': 'string', 'maxLength': 120},
                'wert': AMOUNT,
                'rolle': {'type': 'string', 'enum': ROLES},
                'zitat': {'type': 'string', 'maxLength': 200}},
                'required': ['bezeichnung', 'wert', 'rolle', 'zitat']}}},
    'required': ['art', 'belegdatum', 'zeitraum_von', 'zeitraum_bis', 'gueltig_ab', 'gegenpartei', 'objekt',
                 'betraege']}

INSTRUCTION = """\
Du liest einen Beleg und gibst wieder, was darauf steht. Mehr nicht.

Du ordnest nichts zu. Du sagst nie, zu welcher Buchung oder welchem Vorgang ein Beleg
gehoert. Du rechnest nichts aus und ergaenzt nichts, was nicht dasteht.

Zu jedem Wert gehoert das woertliche Zitat der GANZEN Zeile, aus der du ihn hast -
mitsamt dem Betrag. "Nachzahlung" ist kein Zitat, "Nachzahlung  377,53 EUR" ist eines.
Daran wird geprueft, ob der Wert wirklich dort stand.

Jedes Feld wird ausgefuellt. Steht etwas nicht im Beleg, gibst du "" zurueck - leer
heisst "nicht gefunden", und das ist eine Auskunft. Geraten wird nie.

DIE EINZELNEN FELDER
belegdatum      Das Datum, das der Beleg sich selbst gibt - nicht der Abrechnungszeitraum
                und nicht das Zahlungsziel.
zeitraum_von    Der abgerechnete oder bescheinigte Zeitraum. Meist hinter
zeitraum_bis    "Abrechnungszeitraum", "fuer den Zeitraum", "Leistungszeitraum".
gueltig_ab      Ab wann ein neu genannter Betrag gilt, etwa "ab 01.01.2024 betraegt".
gegenpartei     Wer den Beleg AUSGESTELLT hat: Firma, Amt, Vermieter, Versicherung,
                Haendler, Handwerker. Also immer die andere Seite - nie der Empfaenger,
                nie der Adressat, nie der Kontoinhaber.
objekt          Gebaeude, Wohnung oder Einheit, auf die sich der Beleg bezieht.
schluessel      Vertrags-, Kunden-, Rechnungs-, Buchungs- und Aktenzeichen,
                Bestellnummern. Alle, die du findest.

WENN NICHTS DA IST
Nicht jedes Papier ist ein Beleg. Ein Ablehnungsschreiben, ein Hinweisblatt, ein
Begleitschreiben, eine Unterschriftsseite: darauf steht kein Betrag, und es gehoert
auch keiner darauf. Dann ist die richtige Antwort: art = "sonstiges", betraege = leere
Liste. Das ist eine vollstaendige und richtige Auskunft, kein Versagen.

Erfinde unter keinen Umstaenden einen Betrag, um die Liste zu fuellen. Eine leere Liste
ist immer besser als eine erfundene Zahl.

ART DES BELEGS
Nimm die genaueste zutreffende Art. "rechnung" ist der Rueckfallwert, nicht die
Standardwahl: eine Nebenkostenabrechnung ist "nebenkostenabrechnung", auch wenn sie einen
Betrag fordert.

DIE ROLLE EINES BETRAGS
Jeder Betrag bekommt genau eine Rolle:

ergebnis      Was dieser Beleg unterm Strich fordert oder erstattet - das, was bezahlt
              wird. HOECHSTENS EIN BETRAG JE BELEG traegt diese Rolle.
vorauszahlung Bereits geleistete Voraus- oder Abschlagszahlungen, die vom Gesamtbetrag
              abgezogen werden.
monatssatz    Ein Betrag je Monat, der fortlaufend gilt - Miete, Beitrag, Abschlag.
posten        Ein einzelner Betrag, der zu einer Summe BEITRAEGT: eine Position einer
              Rechnung, eine Kostenart einer Abrechnung, ein Artikel auf einem Bon.
zwischensumme Ein Betrag, der andere Betraege ZUSAMMENFASST und sie damit schon
              enthaelt: Gesamtkosten, Zwischensumme, Netto, Brutto, Mehrwertsteuer.
gegeben       Was an der Kasse hingelegt wurde, bevor herausgegeben wird.
rueckgeld     Was zurueckgegeben wurde.
historie      Betraege aus frueheren Zeitraeumen, die der Beleg nur erwaehnt.

ZAHLEN
Deutsche Schreibweise: Komma ist das Dezimaltrennzeichen, Punkt trennt Tausender.
Gib den Betrag als Text zurueck, wie er auf dem Papier steht - aber NUR die Zahl:
"977,53"   "1.234,56"   "-0,05". Kein EUR, kein Waehrungszeichen, kein Steuerkennzeichen.
In die Liste der Betraege gehoeren NUR Geldbetraege, keine Nummern und keine Zaehlerstaende.

DATUMSANGABEN
Schreib das Datum ab, wie es dasteht - "05.11.22" bleibt "05.11.22". Rechne nichts um.
Steht kein Datum da, gib "" zurueck.

JEDER BETRAG NUR EINMAL
Steht dieselbe Zahl mehrfach auf dem Papier, meldest du sie EINMAL.
"""


def available(endpoint: str) -> bool:
    """Is a model listening? Asked once before a run, not once per receipt."""
    try:
        base = endpoint.rsplit('/api/', 1)[0]
        with urllib.request.urlopen(base + '/api/tags', timeout=5) as handle:
            return handle.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def read(endpoint: str, model: str, text: str = None, image: bytes = None):
    """One receipt in, one record out - or None, and then nothing changes.
    Text or page image, never both."""
    if not endpoint or not model or not endpoint.startswith(('http://', 'https://')):
        return None
    message = {'role': 'user',
               'content': text[:MAX_TEXT] if text else 'Dies ist die eingescannte Seite eines Belegs. Lies sie.'}
    if image and not text:
        message['images'] = [base64.b64encode(image).decode()]
    body = json.dumps({
        'model': model, 'stream': False, 'think': False,
        'options': {'temperature': 0, 'num_predict': MAX_TOKENS},
        'messages': [{'role': 'system', 'content': INSTRUCTION}, message],
        'format': SCHEMA}).encode('utf-8')
    request = urllib.request.Request(endpoint, data=body, headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as handle:
            answer = json.loads(handle.read().decode('utf-8'))
        record = json.loads(answer['message']['content'])
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError, KeyError, TypeError):
        return None
    return record if shaped(record) else None


def as_amount(text):
    """``"1.234,56"`` to cents. None when it is not an amount."""
    raw = str(text or '').strip()
    if not re.fullmatch(r'-?([0-9]{1,3}(\.[0-9]{3})*|[0-9]+),[0-9]{2}', raw):
        return None
    sign = -1 if raw.startswith('-') else 1
    euros, cents = raw.lstrip('-').replace('.', '').split(',')
    return sign * (int(euros) * 100 + int(cents))


def as_date(text):
    """A date as the model wrote it down, to ISO. A weekday in front is dropped."""
    raw = re.sub(r'^[A-Za-zÄÖÜäöü]+,\s*', '', str(text or '').strip()).rstrip('.')
    return parse_date(raw)


def shaped(record) -> bool:
    """The grammar should make a wrong shape impossible. It is checked anyway: the one thing
    worse than a missing fact is a wrong one that looks like a fact."""
    if not isinstance(record, dict) or record.get('art') not in KINDS:
        return False
    items = record.get('betraege')
    if not isinstance(items, list):
        return False
    return all(isinstance(b, dict) and b.get('rolle') in ROLES and as_amount(b.get('wert')) is not None
               and isinstance(b.get('zitat'), str) and isinstance(b.get('bezeichnung'), str) for b in items)


def _bare(text) -> str:
    """Letters and digits only, lower case: the quote guard catches invented lines, it does
    not mark transcription."""
    return ''.join(c.lower() for c in str(text) if c.isalnum())


def quotes_missing(record, source_text: str) -> list:
    """The amounts whose quote is not in the document."""
    bare = _bare(source_text)
    return [b for b in record['betraege'] if _bare(b['zitat']) not in bare]


def value_not_in_quote(record) -> list:
    """The amounts that do not occur in their own quote. Holds for images too."""
    return [b for b in record['betraege'] if _bare(b['wert']).lstrip('-') not in _bare(b['zitat'])]


def reconciles(record):
    """Which identity the receipt satisfies, as a German sentence, or None. Never a verdict."""
    def total(role):
        return sum(v for v in (as_amount(b['wert']) for b in record['betraege'] if b['rolle'] == role) if v is not None)

    results = [as_amount(b['wert']) for b in record['betraege'] if b['rolle'] == 'ergebnis']
    if len(results) != 1 or results[0] is None:
        return None
    result, items, advance, given = results[0], total('posten'), total('vorauszahlung'), total('gegeben')
    sums = [s for s in (as_amount(b['wert']) for b in record['betraege'] if b['rolle'] == 'zwischensumme')
            if s is not None]
    if given and given - abs(total('rueckgeld')) == result:
        return 'Gegeben minus Rückgeld ergibt das Ergebnis'
    if items and items == result:
        return 'Die Posten ergeben zusammen das Ergebnis'
    if items and items - advance == result:
        return 'Posten minus Vorauszahlungen ergibt das Ergebnis'
    if advance and any(s - advance == result for s in sums):
        return 'Zwischensumme minus Vorauszahlungen ergibt das Ergebnis'
    return None


def trusted_total(record, source_text):
    """The one figure that may become the document's total, in cents, or None.

    Exactly one ``ergebnis``, its amount standing in its own quote, and - for a text - the
    quote standing in the document. A page image has no text to check against, so there the
    figures have to add up instead.
    """
    results = [b for b in record.get('betraege') or () if b.get('rolle') == 'ergebnis']
    if len(results) != 1:
        return None
    found = results[0]
    value = as_amount(found.get('wert'))
    if value is None or value_not_in_quote({'betraege': [found]}):
        return None
    if source_text:
        if quotes_missing({'betraege': [found]}, source_text):
            return None
    elif reconciles(record) is None:
        return None
    return value


def concerns(record, source_text=None) -> list:
    """Everything about a record that deserves a second look, in German."""
    out = []
    results = [b for b in record['betraege'] if b['rolle'] == 'ergebnis']
    if len(results) > 1:
        out.append(f'{len(results)} Beträge tragen die Rolle „Ergebnis“, es darf höchstens einer sein.')
    astray = value_not_in_quote(record)
    if astray:
        out.append(f'{len(astray)} Beträge stehen nicht in ihrem eigenen Zitat.')
    if source_text:
        unfound = quotes_missing(record, source_text)
        if unfound:
            out.append(f'{len(unfound)} Zitate sind im Belegtext nicht wiederzufinden (bei Tabellen ist das normal).')
    for name in ('belegdatum', 'zeitraum_von', 'zeitraum_bis'):
        raw = record.get(name) or ''
        if raw and as_date(raw) is None:
            out.append(f'„{raw}“ ist kein lesbares Datum.')
    return out


def merge_into(reading, record, source_text) -> None:
    """Carry what the model read into a rule reading - only into fields the rules left empty,
    and the total only when the guards hold."""
    def offer(name, value, quote):
        if value not in (None, '') and name not in reading.fields:
            reading.set(name, value, quote, 'model')

    offer('document_type', KIND_CODES.get(record.get('art')), MODEL_LABEL)
    offer('date', as_date(record.get('belegdatum')), f"{MODEL_LABEL}: {record.get('belegdatum')}")
    start, end = as_date(record.get('zeitraum_von')), as_date(record.get('zeitraum_bis'))
    if start and end and start <= end and 'period_from' not in reading.fields:
        reading.set('period_from', start, MODEL_LABEL, 'model')
        reading.set('period_to', end, MODEL_LABEL, 'model')
    offer('counterparty_name', (record.get('gegenpartei') or '').strip()[:140], MODEL_LABEL)
    total = trusted_total(record, source_text)
    if total is not None:
        quote = next(b['zitat'] for b in record['betraege'] if b['rolle'] == 'ergebnis')
        offer('amount', abs(total), quote)
    for key in record.get('schluessel') or ():
        if isinstance(key, str) and key.strip() and key.strip() not in reading.keys:
            reading.keys.append(key.strip()[:80])
    reading.notes.extend(f'Modell: {text}' for text in concerns(record, source_text))
