# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Optional language-model reader: the guards in ``receipts.model`` and ``model.read`` against a local dummy server."""
import base64
import copy
import json
import socket
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from uimmo.receipts import model, rules

TEXT = """Beispiel Sanitär GmbH
Rechnung Nr. RE-2025-0042
Gesamtbetrag brutto 1.190,00 EUR
"""
QUOTE = 'Gesamtbetrag brutto 1.190,00 EUR'


def item(value='1.190,00', role='ergebnis', quote=QUOTE, label='Gesamt'):
    return {'bezeichnung': label, 'wert': value, 'rolle': role, 'zitat': quote}


def make_record(**changes):
    record = {'art': 'rechnung', 'belegdatum': '14.03.2025', 'zeitraum_von': '', 'zeitraum_bis': '',
              'gueltig_ab': '', 'gegenpartei': 'Beispiel Sanitär GmbH', 'objekt': '',
              'schluessel': ['RE-2025-0042'], 'betraege': [item()]}
    record.update(changes)
    return record


# ── the dummy server ─────────────────────────────────────────────────────────

class Dummy:
    """What the dummy endpoint answers (``content`` or ``raw``) and what it received."""

    def __init__(self):
        self.content = '{}'
        self.raw = None           # bytes: sent as the whole body instead of the envelope
        self.status = 200
        self.requests = []
        self.paths = []


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(model, 'TIMEOUT', 10)
    state = Dummy()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, body: bytes):
            self.send_response(state.status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            state.paths.append(self.path)
            length = int(self.headers.get('Content-Length') or 0)
            state.requests.append(json.loads(self.rfile.read(length)))
            if self.path != '/api/chat':
                state.status = 404
            body = state.raw if state.raw is not None else json.dumps({'message': {'content': state.content}}).encode()
            self._send(body)

        def do_GET(self):
            state.paths.append(self.path)
            self._send(b'{}')

    httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
    thread.start()
    state.endpoint = f'http://127.0.0.1:{httpd.server_address[1]}/api/chat'
    yield state
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=5)


def closed_port_endpoint() -> str:
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    return f'http://127.0.0.1:{port}/api/chat'


# ── model.read ───────────────────────────────────────────────────────────────

def test_read_returns_the_record_of_a_valid_answer(server):
    """A valid JSON record in message.content comes back unchanged."""
    record = make_record()
    server.content = json.dumps(record)
    assert model.read(server.endpoint, 'testmodel', text=TEXT) == record


def test_read_sends_model_text_and_schema(server):
    """The request names the model, switches streaming off, carries the text and the schema."""
    server.content = json.dumps(make_record())
    model.read(server.endpoint, 'testmodel', text=TEXT)
    sent = server.requests[0]
    assert server.paths == ['/api/chat']
    assert sent['model'] == 'testmodel'
    assert sent['stream'] is False
    assert sent['format'] == model.SCHEMA
    assert sent['options']['temperature'] == 0
    assert [m['role'] for m in sent['messages']] == ['system', 'user']
    assert sent['messages'][1]['content'] == TEXT
    assert 'images' not in sent['messages'][1]


def test_read_cuts_the_text(server):
    """A text longer than MAX_TEXT is sent cut."""
    server.content = json.dumps(make_record())
    model.read(server.endpoint, 'testmodel', text='x' * (model.MAX_TEXT + 500))
    assert len(server.requests[0]['messages'][1]['content']) == model.MAX_TEXT


def test_read_sends_an_image_when_there_is_no_text(server):
    """A page image goes along as base64, with a fixed request text."""
    server.content = json.dumps(make_record())
    assert model.read(server.endpoint, 'testmodel', image=b'\x89PNG-bytes') is not None
    message = server.requests[0]['messages'][1]
    assert message['images'] == [base64.b64encode(b'\x89PNG-bytes').decode()]
    assert 'Seite' in message['content']


def test_read_sends_no_image_when_text_is_given(server):
    """Text and image are never both sent: the text wins."""
    server.content = json.dumps(make_record())
    model.read(server.endpoint, 'testmodel', text=TEXT, image=b'png')
    assert 'images' not in server.requests[0]['messages'][1]


def test_read_accepts_an_empty_amount_list(server):
    """A record with an empty list of amounts is a complete answer ('sonstiges')."""
    record = make_record(art='sonstiges', betraege=[])
    server.content = json.dumps(record)
    assert model.read(server.endpoint, 'testmodel', text='Ein Brief') == record


def test_read_broken_json_gives_none(server):
    """Content that is no JSON gives None."""
    server.content = '{"art": "rechnung", '
    assert model.read(server.endpoint, 'testmodel', text=TEXT) is None


def test_read_broken_envelope_gives_none(server):
    """A body that is no JSON, or has no message, gives None."""
    server.raw = b'<html>not json</html>'
    assert model.read(server.endpoint, 'testmodel', text=TEXT) is None
    server.raw = b'{"error": "model not found"}'
    assert model.read(server.endpoint, 'testmodel', text=TEXT) is None
    server.raw = b'[1, 2]'
    assert model.read(server.endpoint, 'testmodel', text=TEXT) is None


@pytest.mark.parametrize('content', [
    '[]', '"text"', '42', 'null',
    json.dumps({'art': 'unbekannt', 'betraege': []}),
    json.dumps({'art': 'rechnung'}),
    json.dumps({'art': 'rechnung', 'betraege': 'viel'}),
    json.dumps({'art': 'rechnung', 'betraege': [item(role='erfunden')]}),
    json.dumps({'art': 'rechnung', 'betraege': [item(value='12,5')]}),
    json.dumps({'art': 'rechnung', 'betraege': [item(value=1190)]}),
    json.dumps({'art': 'rechnung', 'betraege': [{'bezeichnung': 'x', 'wert': '1,00', 'rolle': 'ergebnis'}]}),
    json.dumps({'art': 'rechnung', 'betraege': ['1,00']}),
])
def test_read_wrong_shape_gives_none(server, content):
    """A parsable answer of the wrong shape gives None."""
    server.content = content
    assert model.read(server.endpoint, 'testmodel', text=TEXT) is None


def test_read_http_error_gives_none(server):
    """An error status of the server gives None."""
    server.status = 500
    server.content = json.dumps(make_record())
    assert model.read(server.endpoint, 'testmodel', text=TEXT) is None


def test_read_unknown_path_gives_none(server):
    """An endpoint path the server does not know (404) gives None."""
    assert model.read(server.endpoint.replace('/api/chat', '/api/other'), 'testmodel', text=TEXT) is None


def test_read_unreachable_endpoint_gives_none():
    """Nothing listens at the endpoint: None, no exception."""
    assert model.read(closed_port_endpoint(), 'testmodel', text=TEXT) is None


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError('network access')
    monkeypatch.setattr(urllib.request, 'urlopen', refuse)


def test_read_empty_endpoint_gives_none_without_network(no_network):
    """An empty endpoint, an empty model or a non-http endpoint never touches the network."""
    assert model.read('', 'testmodel', text=TEXT) is None
    assert model.read(None, 'testmodel', text=TEXT) is None
    assert model.read('http://127.0.0.1:1/api/chat', '', text=TEXT) is None
    assert model.read('file:///etc/passwd', 'testmodel', text=TEXT) is None
    assert model.read('127.0.0.1:11434/api/chat', 'testmodel', text=TEXT) is None


def test_available_asks_the_tags_endpoint(server):
    """available() asks /api/tags of the same server and is False where nothing listens."""
    assert model.available(server.endpoint) is True
    assert server.paths == ['/api/tags']
    assert model.available(closed_port_endpoint()) is False
    assert model.available('not a url') is False


# ── as_amount, as_date ───────────────────────────────────────────────────────

@pytest.mark.parametrize('text,cents', [('1.234,56', 123456), ('1234,56', 123456), ('0,05', 5), ('-0,05', -5),
                                        ('-1.000.000,00', -100000000), ('12,00', 1200)])
def test_as_amount(text, cents):
    """German amounts as the model writes them become cents."""
    assert model.as_amount(text) == cents


@pytest.mark.parametrize('text', ['', None, '12', '12,5', '12,345', '1.23,45', '12.50', '12,00 EUR', '1,234.56',
                                  'abc', '--1,00', '+1,00'])
def test_as_amount_refuses_other_notations(text):
    """Anything but a number with exactly two decimals after a comma is no amount."""
    assert model.as_amount(text) is None


@pytest.mark.parametrize('text,iso', [('14.03.2025', '2025-03-14'), ('05.11.22', '2022-11-05'),
                                      ('Mo, 05.11.22', '2022-11-05'), ('Montag, 31. März 2025', '2025-03-31'),
                                      ('31.03.2025.', '2025-03-31'), ('2025-03-31', '2025-03-31')])
def test_as_date(text, iso):
    """Dates as transcribed by the model become ISO text; a weekday in front is dropped."""
    assert model.as_date(text) == iso


@pytest.mark.parametrize('text', ['', None, 'irgendwann', '31.02.2025', '14.03.'])
def test_as_date_refuses_non_dates(text):
    """Text that is no date gives None."""
    assert model.as_date(text) is None


# ── shaped ───────────────────────────────────────────────────────────────────

def test_shaped_accepts_a_good_record():
    """A record of the right shape passes, with and without amounts."""
    assert model.shaped(make_record())
    assert model.shaped(make_record(betraege=[]))


def test_shaped_refuses_wrong_records():
    """Wrong types, unknown kinds and malformed items fail."""
    assert not model.shaped(None)
    assert not model.shaped([])
    assert not model.shaped(make_record(art='x'))
    assert not model.shaped(make_record(betraege=None))
    assert not model.shaped(make_record(betraege=[item(role='x')]))
    assert not model.shaped(make_record(betraege=[item(value='1')]))
    assert not model.shaped(make_record(betraege=[item(quote=None)]))
    assert not model.shaped(make_record(betraege=[dict(item(), bezeichnung=3)]))


# ── trusted_total ────────────────────────────────────────────────────────────

def test_trusted_total_of_a_clean_record():
    """One result, its value in its quote, the quote in the text: the amount is trusted."""
    assert model.trusted_total(make_record(), TEXT) == 119000


def test_trusted_total_needs_exactly_one_result():
    """No result or two results mean no trusted total."""
    assert model.trusted_total(make_record(betraege=[item(role='posten')]), TEXT) is None
    assert model.trusted_total(make_record(betraege=[]), TEXT) is None
    assert model.trusted_total(make_record(betraege=[item(), item()]), TEXT) is None


def test_trusted_total_needs_the_value_in_its_own_quote():
    """A value that is not in its quote is not trusted, even if the quote is in the text."""
    record = make_record(betraege=[item(value='1.190,00', quote='Rechnung Nr. RE-2025-0042')])
    assert model.trusted_total(record, TEXT) is None


def test_trusted_total_needs_the_quote_in_the_text():
    """An invented quote is not trusted."""
    record = make_record(betraege=[item(quote='Endsumme 1.190,00 EUR')])
    assert model.trusted_total(record, TEXT) is None


def test_trusted_total_compares_quotes_without_blanks_and_case():
    """Blanks, punctuation and case do not matter when a quote is looked up in the text."""
    record = make_record(betraege=[item(quote='gesamtbetrag  BRUTTO 1.190,00 eur')])
    assert model.trusted_total(record, TEXT) == 119000


def test_trusted_total_keeps_the_sign():
    """A negative result stays negative; the caller takes the absolute value."""
    text = 'Gutschrift\nGesamtbetrag -45,00 EUR\n'
    record = make_record(betraege=[item('-45,00', quote='Gesamtbetrag -45,00 EUR')])
    assert model.trusted_total(record, text) == -4500


def test_trusted_total_of_an_image_needs_the_figures_to_add_up():
    """Without text the quote cannot be checked: the amounts must reconcile instead."""
    posts = [item('60,00', 'posten', 'Armatur 60,00'), item('40,00', 'posten', 'Dichtung 40,00')]
    good = make_record(betraege=posts + [item('100,00', 'ergebnis', 'Summe 100,00')])
    assert model.trusted_total(good, None) == 10000
    assert model.trusted_total(good, '') == 10000
    bad = make_record(betraege=posts + [item('101,00', 'ergebnis', 'Summe 101,00')])
    assert model.trusted_total(bad, None) is None
    alone = make_record(betraege=[item('100,00', 'ergebnis', 'Summe 100,00')])
    assert model.trusted_total(alone, None) is None


def test_reconciles_identities():
    """The three identities that make an image total trustworthy, and none for loose figures."""
    advance = make_record(betraege=[item('100,00', 'posten', 'P 100,00'), item('30,00', 'vorauszahlung', 'V 30,00'),
                                    item('70,00', 'ergebnis', 'E 70,00')])
    assert model.reconciles(advance) == 'Posten minus Vorauszahlungen ergibt das Ergebnis'
    summary = make_record(betraege=[item('100,00', 'zwischensumme', 'Z 100,00'),
                                    item('30,00', 'vorauszahlung', 'V 30,00'), item('70,00', 'ergebnis', 'E 70,00')])
    assert model.reconciles(summary) == 'Zwischensumme minus Vorauszahlungen ergibt das Ergebnis'
    till = make_record(betraege=[item('50,00', 'gegeben', 'G 50,00'), item('8,50', 'rueckgeld', 'R 8,50'),
                                 item('41,50', 'ergebnis', 'E 41,50')])
    assert model.reconciles(till) == 'Gegeben minus Rückgeld ergibt das Ergebnis'
    assert model.reconciles(make_record(betraege=[item('70,00', 'ergebnis', 'E 70,00')])) is None


# ── concerns ─────────────────────────────────────────────────────────────────

def test_concerns_of_a_clean_record_is_empty():
    """A clean record raises no concern."""
    assert model.concerns(make_record(), TEXT) == []
    assert model.concerns(make_record()) == []


def test_concerns_several_results():
    """More than one amount with the role result is a concern."""
    concerns = model.concerns(make_record(betraege=[item(), item()]), TEXT)
    assert any('2 Beträge tragen die Rolle' in c for c in concerns)


def test_concerns_value_not_in_quote():
    """An amount missing from its own quote is a concern, with or without a source text."""
    record = make_record(betraege=[item(value='9,99')])
    assert any('stehen nicht in ihrem eigenen Zitat' in c for c in model.concerns(record))
    assert any('stehen nicht in ihrem eigenen Zitat' in c for c in model.concerns(record, TEXT))


def test_concerns_quote_not_in_text():
    """A quote not found in the text is a concern, but only when a text is given."""
    record = make_record(betraege=[item(quote='Endsumme 1.190,00 EUR')])
    assert any('nicht wiederzufinden' in c for c in model.concerns(record, TEXT))
    assert not any('nicht wiederzufinden' in c for c in model.concerns(record))


def test_concerns_unreadable_date():
    """A date that cannot be read is named in a concern."""
    concerns = model.concerns(make_record(belegdatum='irgendwann', zeitraum_von='31.02.2025'), TEXT)
    assert '„irgendwann“ ist kein lesbares Datum.' in concerns
    assert '„31.02.2025“ ist kein lesbares Datum.' in concerns


# ── merge_into ───────────────────────────────────────────────────────────────

def test_merge_fills_an_empty_reading():
    """Into an empty reading go type, date, name, amount, period and keys, marked as from the model."""
    reading = rules.Reading()
    record = make_record(zeitraum_von='01.01.2025', zeitraum_bis='31.12.2025')
    model.merge_into(reading, record, TEXT)
    assert reading.get('document_type') == 'invoice'
    assert reading.get('date') == '2025-03-14'
    assert reading.get('counterparty_name') == 'Beispiel Sanitär GmbH'
    assert reading.get('amount') == 119000
    assert reading.get('period_from') == '2025-01-01'
    assert reading.get('period_to') == '2025-12-31'
    assert reading.keys == ['RE-2025-0042']
    assert all(entry['source'] == 'model' for entry in reading.fields.values())
    assert reading.fields['amount']['quote'] == QUOTE
    assert reading.fields['date']['quote'] == 'laut Modell: 14.03.2025'
    assert reading.notes == []


def test_merge_only_fills_empty_fields():
    """What the rules read stays, whatever the model says."""
    reading = rules.Reading()
    reading.set('document_type', 'notice', 'q')
    reading.set('date', '2024-01-01', 'q')
    reading.set('amount', 5, 'q')
    reading.set('counterparty_name', 'Regel GmbH', 'q')
    reading.set('period_from', '2020-01-01', 'q')
    reading.set('period_to', '2020-12-31', 'q')
    model.merge_into(reading, make_record(zeitraum_von='01.01.2025', zeitraum_bis='31.12.2025'), TEXT)
    assert reading.get('document_type') == 'notice'
    assert reading.get('date') == '2024-01-01'
    assert reading.get('amount') == 5
    assert reading.get('counterparty_name') == 'Regel GmbH'
    assert (reading.get('period_from'), reading.get('period_to')) == ('2020-01-01', '2020-12-31')
    assert all(reading.fields[name]['source'] == 'rule' for name in reading.fields)


def test_merge_takes_no_untrusted_amount():
    """An amount whose quote is not in the text is not taken; the concern is noted instead."""
    reading = rules.Reading()
    model.merge_into(reading, make_record(betraege=[item(quote='Endsumme 1.190,00 EUR')]), TEXT)
    assert 'amount' not in reading.fields
    assert any(note.startswith('Modell: ') and 'nicht wiederzufinden' in note for note in reading.notes)


def test_merge_takes_the_absolute_amount_of_a_credit():
    """A negative trusted total becomes a positive amount."""
    text = 'Gutschrift\nGesamtbetrag -45,00 EUR\n'
    reading = rules.Reading()
    model.merge_into(reading, make_record(betraege=[item('-45,00', quote='Gesamtbetrag -45,00 EUR')]), text)
    assert reading.get('amount') == 4500


def test_merge_ignores_a_reversed_period():
    """A period whose end is before its start is not taken."""
    reading = rules.Reading()
    model.merge_into(reading, make_record(zeitraum_von='31.12.2025', zeitraum_bis='01.01.2025'), TEXT)
    assert 'period_from' not in reading.fields
    assert 'period_to' not in reading.fields


def test_merge_ignores_a_one_sided_period():
    """A period with only one readable end is not taken."""
    reading = rules.Reading()
    model.merge_into(reading, make_record(zeitraum_von='01.01.2025', zeitraum_bis=''), TEXT)
    assert 'period_from' not in reading.fields


def test_merge_maps_kinds_and_skips_unmapped_ones():
    """Kinds with the same meaning map to this app's codes; others give no document type."""
    for art, code in (('bescheid', 'notice'), ('kassenbon', 'receipt'), ('mietvertrag', 'lease'),
                      ('kontoauszug', 'bank_statement')):
        reading = rules.Reading()
        model.merge_into(reading, make_record(art=art, betraege=[]), TEXT)
        assert reading.get('document_type') == code
    for art in ('sonstiges', 'bescheinigung'):
        reading = rules.Reading()
        model.merge_into(reading, make_record(art=art, betraege=[]), TEXT)
        assert 'document_type' not in reading.fields


def test_merge_keys_are_not_repeated():
    """Keys already found are not added again; blanks are trimmed."""
    reading = rules.Reading()
    reading.keys.append('RE-2025-0042')
    model.merge_into(reading, make_record(schluessel=['RE-2025-0042', '  K-7  ', '', 5]), TEXT)
    assert reading.keys == ['RE-2025-0042', 'K-7']


def test_merge_cuts_a_long_counterparty():
    """The name of the issuer is trimmed and limited to 140 characters."""
    reading = rules.Reading()
    model.merge_into(reading, make_record(gegenpartei='  ' + 'N' * 300 + '  '), TEXT)
    assert reading.get('counterparty_name') == 'N' * 140


def test_merge_does_not_change_the_record():
    """merge_into only reads the record."""
    record = make_record()
    before = copy.deepcopy(record)
    model.merge_into(rules.Reading(), record, TEXT)
    assert record == before
