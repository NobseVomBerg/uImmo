# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The rents of a lease over time: their table with its form, and the question whether the rent has changed.

What papers and payments say about it is worked out in :mod:`uimmo.rent_changes`. Here it is shown to be ticked and
entered in one go (``changes_box``, on the page of a lease and on that of the payments of its tenants), to be put right
first in the form of a rent (``terms_box``, ✏️), and beside the paper itself (``document_box``).

``/leases/terms/take``      enter the ticked ones as they were shown
``/leases/terms/refuse``    the rent has not changed by this: do not ask again
``/leases/terms/ask``       ask again after all
"""
from .. import leases, money, receipts, rent_changes, suggest
from ..i18n import t
from ..util import fmt_date
from . import forms, layout
from .html import Safe, tag
from .http import Request, redirect, route

TERM_FIELDS = [
    forms.Field('ValidFrom', 'Gültig ab', 'date', True),
    forms.Field('ColdRentCents', 'Kaltmiete', 'money'),
    forms.Field('OperatingAdvanceCents', 'Betriebskosten-Vorauszahlung', 'money'),
    forms.Field('HeatingAdvanceCents', 'Heizkosten-Vorauszahlung', 'money'),
    forms.Field('OtherCents', 'Sonstiges (Stellplatz, Zuschläge)', 'money'),
    forms.Field('Persons', 'Personen', 'int'),
]
SHORT = {'ColdRentCents': 'Kaltmiete', 'OperatingAdvanceCents': 'BK-VZ', 'HeatingAdvanceCents': 'HK-VZ', 'OtherCents': 'Sonstiges'}
FORM = '/leases/term/save'


def _name_of(doc) -> str:
    return doc['Description'] or doc['OriginalName']


def _paper(document_id, name: str) -> Safe:
    return tag('a', name, href=f'/documents?id={document_id}&year=all')


def _quoted(*quotes) -> Safe:
    """The words of the paper, each sentence once."""
    return tag('span', f"„{' … '.join(dict.fromkeys(quotes))}“", cls='quote')


def _said(change) -> list:
    """Why a rent is proposed, and what is worth a look first."""
    return [tag('span', reason, cls='quote') for reason in change.reasons] \
        + [tag('span', tag('span', doubt, cls='warnColor'), cls='quote') for doubt in dict.fromkeys(change.doubts)]


# ── has the rent changed? ────────────────────────────────────────────────────

def _change_row(change, back: str, unit: str, write: bool) -> Safe:
    name = f"{t('Miethöhe ab')} {fmt_date(change.day)}" if change.day else t('Miethöhe ohne Datum')
    if unit:
        name = f'{unit}: {name}'
    parts = [tag('div', f'{t(rent_changes.NAMES[column])}: {money.fmt(change.before[column])} → ', tag('b', money.fmt(change.values[column])))
             for column in rent_changes.WHOLE if change.values[column] != change.before[column]]
    told = [quote for name, quote in change.quotes.items() if name not in rent_changes.WHOLE or change.values[name] != change.before[name]]
    source = [_paper(change.document['ID'], _name_of(change.document)), _quoted(*told) if told else None] if change.document else None
    edit = f"/leases?id={change.lease_id}&change={change.keys[0]}#terms"
    return layout.row([
        layout.tick('mark', change.mark, f"{name} {t('auswählen')}", change.sure) if write and change.complete else '',
        ([fmt_date(change.day) or '–', tag('span', unit, cls='quote') if unit else None], 'nowrap'),
        (tag('b', money.fmt(change.total)), 'num'), [parts, source, _said(change)],
        ([layout.icon_link('✏️', edit, f"{name} {t('ändern und eintragen')}"),
          layout.post_button('✖', '/leases/terms/refuse', {'lease': change.lease_id, 'mark': change.mark, 'back': back}, icon=True,
                             title=f"{name}: {t('keine Anpassung, nicht mehr fragen')}")], 'nowrap') if write else ''],
        cls='row-ok' if change.sure else 'row-open', pick=change.total if write and change.complete else None)


def changes_box(req: Request, lease_id: int, shown: list, ledger, back: str):
    """The rents that papers or payments tell of and nobody has entered, to be ticked. ``shown``: the leases the page is
    about, ``ledger``: their accounts as if all payments were booked, ``lease_id``: the lease that was worked out for."""
    write = layout.need_write(req)
    found = [(lease, change) for lease in shown for change in rent_changes.proposals(req.db, lease['ID'], ledger)]
    loose = _loose_papers(req, lease_id, back) if write else None
    if not found:
        return layout.box(loose, title='Wurde die Miete angepasst?', attention=True, id='changes') if loose else None
    rows = [_change_row(change, back, lease['Abbreviation'] if len(shown) > 1 else '', write) for lease, change in found]
    table = layout.table([layout.tick_all() if write else '', 'Gültig ab', ('Miete', 'num'), 'Änderung', ''], rows, cls='plainTable')
    if write and any(change.complete for _, change in found):
        table = tag('form', forms.hidden(lease=lease_id, back=back), table,
                    tag('div', layout.button('Auswahl übernehmen', small=True), cls='rowWithObjects'), method='post', action='/leases/terms/take')
    return layout.box(layout.hint(t('Angekreuzt ist, was ein Dokument eindeutig sagt. Eingetragen wird erst mit „Auswahl übernehmen“, '
                                    'mit ✏️ lässt es sich vorher ändern.')) if write else None, table, loose,
                      title='Wurde die Miete angepasst?', attention=True, id='changes')


def _loose_papers(req: Request, lease_id: int, back: str):
    """Statements that are here already and name these tenants, but are not put to their lease: nobody reads them for it."""
    found = rent_changes.loose_papers(req.db, lease_id)
    if not found:
        return None
    links = [[', '] * bool(place) + [_paper(doc['ID'], _name_of(doc))] for place, doc in enumerate(found)]
    return tag('form', forms.hidden(kind='Documents', link_type='Lease', link_id=lease_id, back=back),
               [forms.hidden(id=doc['ID']) for doc in found],
               tag('p', t('Diese Abrechnung nennt die Mieter und eine neue Miete, liegt aber bei keinem Mietvertrag') if len(found) == 1 else
                   t('Diese Abrechnungen nennen die Mieter und eine neue Miete, liegen aber bei keinem Mietvertrag'), ': ', links, '.'),
               tag('div', layout.button('Zum Mietvertrag legen', 'blue', small=True), cls='rowWithObjects'), method='post', action='/files/link')


@route('POST', '/leases/terms/take')
def take(req: Request):
    taken = rent_changes.take(req.db, req.f_id('lease'), req.f_all('mark'))
    req.flash(t('Miethöhe eingetragen.') if len(taken) == 1 else t('{count} Miethöhen eingetragen.').format(count=len(taken)))
    return redirect(req.back('/leases'))


@route('POST', '/leases/terms/refuse')
def refuse(req: Request):
    rent_changes.refuse(req.db, req.f_id('lease'), req.f('mark'))
    req.flash(t('Gemerkt. Danach wird nicht mehr gefragt.'))
    return redirect(req.back('/leases'))


@route('POST', '/leases/terms/ask')
def ask(req: Request):
    rent_changes.ask_again(req.db, req.f_id('lease'))
    return redirect(req.back('/leases'))


# ── the rents of a lease ─────────────────────────────────────────────────────

def _last(terms: list) -> dict:
    """What the form of a new rent begins with: the rent there is, for seldom all of it changes."""
    return {name: value for name, value in terms[-1].items() if name in rent_changes.WHOLE or name == 'Persons'} if terms else {'Persons': 1}


def _form(lease_id: int, title: str, values: dict, back: str, is_open: bool, term_id=None, change=None, document=None, errors: dict = None,
          leave: str = None) -> Safe:
    """The form of one rent. ``change``: the proposal it is filled with; ``leave``: where the way out leads, if it needs one."""
    quotes, head = change.quotes if change else {}, None
    if change:                                                  # beside the paper itself nobody has to be led to it
        source = None if back.startswith('/documents') else t('Aus den Zahlungen') if not change.document else \
            [t('Aus dem Dokument'), ' ', _paper(change.document['ID'], _name_of(change.document))]
        head = tag('p', source, _said(change), _quoted(quotes['Total']) if 'Total' in quotes else None)
    return tag('details', tag('summary', title), tag(
        'form', forms.hidden(id=term_id, lease=lease_id, document=document, back=back), head,
        forms.render(TERM_FIELDS, values, errors, prefix='term_', below={name: _quoted(quote) for name, quote in quotes.items()}),
        layout.button('Miethöhe speichern', 'blue', small=True), layout.link_button('Abbrechen', leave, 'gray', small=True) if leave else None,
        method='post', action=FORM), open=is_open)


def terms_box(req: Request, lease, ledger, refused: tuple = None) -> Safe:
    """The rents of a lease with the form for a new one or, opened by its ✏️, for one that is there or proposed.
    ``refused``: ``(values, errors)`` of a form that could not be saved."""
    db, back, write = req.db, f"/leases?id={lease['ID']}", layout.need_write(req)
    lines, terms, opened = [], leases.terms(db, lease['ID']), None
    chosen = req.f_id() if refused else req.q_id('term')
    # a part no rent of the lease has would only take the room
    columns = [(name, label) for name, label in SHORT.items() if name == 'ColdRentCents' or any(term[name] for term in terms)]
    for term in terms:
        day = fmt_date(term['ValidFrom'])
        cells = [(day, 'nowrap'), *((money.fmt(term[name]), 'num') for name, _ in columns), (money.fmt(leases.total_of(term)), 'num'),
                 (term['Persons'], 'num')]
        actions = [layout.icon_link('📎', f"/documents?id={term['DocumentID']}&year=all", f"{t('Dokument zur Miethöhe ab')} {day} {t('ansehen')}")] \
            if term['DocumentID'] else []
        if write:
            opened = term if term['ID'] == chosen else opened
            actions += [layout.icon_link('✏️', f"{back}&term={term['ID']}#terms", f"{t('Miethöhe ab')} {day} {t('ändern')}"),
                        layout.post_button('✖', '/leases/term/delete', {'id': term['ID'], 'back': back}, icon=True,
                                           title=f"{t('Miethöhe ab')} {day} {t('löschen')}", confirm=t('Diese Miethöhe löschen?'))]
        lines.append(layout.row([*cells, (actions, 'nowrap')]))
    parts = [layout.table(['Gültig ab', *((label, 'num') for _, label in columns), ('Gesamt', 'num'), ('Pers.', 'num'), ''], lines,
                          cls='plainTable', empty='Noch keine Miethöhe eingetragen.')]
    if write:
        key = req.q('change')
        change = next((each for each in rent_changes.proposals(db, lease['ID'], ledger, with_refused=True) if key in each.keys), None) if key else None
        document = req.f_id('document') if refused else change.document['ID'] if change and change.document else None
        values, errors, title = _last(terms), None, t('Neue Miethöhe eintragen (Mietanpassung)')
        if refused:
            values, errors = refused
        elif opened or change:
            values = opened or {'ValidFrom': change.day, **change.values}
        term_id = opened['ID'] if opened else change.term_id if change else None
        if term_id:
            title = f"{t('Miethöhe ab')} {fmt_date(next(term['ValidFrom'] for term in terms if term['ID'] == term_id))} {t('ändern')}"
        parts.append(_form(lease['ID'], title, values, back, bool(opened or change or refused), term_id, change, document, errors,
                           back if opened or change or refused else None))
        if rent_changes.has_refused(db, lease['ID']):
            parts.append(layout.post_button('Abgelehnte Vorschläge wieder zeigen', '/leases/terms/ask', {'lease': lease['ID'], 'back': back}))
    return layout.box(parts, title='Miethöhe im Zeitverlauf', id='terms')


def upload_text(db, lease_id: int, document_ids: list) -> list:
    """What papers just put to a lease say about its rent, as sentences for the message of the upload."""
    out, keys = [], {f'd{each}' for each in document_ids}
    found = sum(1 for change in rent_changes.proposals(db, lease_id, suggest.plan(db, lease_id)[1]) if keys & set(change.keys))
    if found:
        out.append(t('Darin steht eine neue Miethöhe: Bitte ansehen und übernehmen.') if found == 1 else
                   t('Darin stehen {count} neue Miethöhen: Bitte ansehen und übernehmen.').format(count=found))
    silent = 0
    for document_id in dict.fromkeys(document_ids):
        doc = db.get('Documents', document_id)
        got = receipts.adjustment_of(db, doc) if rent_changes.is_statement(doc) and rent_changes.is_read(db, doc) else None
        silent += got is not None and not got.says_how_much
    if silent:
        out.append(t('Eine Abrechnung nennt keine neue Vorauszahlung.') if silent == 1 else
                   t('{count} Abrechnungen nennen keine neue Vorauszahlung.').format(count=silent))
    return out


# ── beside the paper ─────────────────────────────────────────────────────────

def document_box(req: Request, doc):
    """On the page of a paper that belongs to a lease: the rent it names, to be entered with the paper beside it. Of a letter
    the app wrote itself just the rent that came of it. None for a paper that has nothing to do with a rent."""
    db, back, write, parts = req.db, req.url() + '#rent', layout.need_write(req), []
    reads = rent_changes.is_read(db, doc)
    got, is_statement = receipts.adjustment_of(db, doc) if reads else None, reads and rent_changes.is_statement(doc)
    linked = receipts.leases_of(db, doc['ID'])
    for lease_id in linked:
        lease, terms = leases.get(db, lease_id), leases.terms(db, lease_id)
        entered = next((term for term in terms if term['DocumentID'] == doc['ID']), None)
        link = tag('a', leases.label(db, lease), href=f'/leases?id={lease_id}')
        if entered:
            parts.append(tag('p', t('Eingetragen im Mietvertrag'), ' ', link, f": {t('ab')} {fmt_date(entered['ValidFrom'])} ",
                             tag('b', money.fmt(leases.total_of(entered)))))
        if entered or not reads:
            continue
        ledger = suggest.plan(db, lease_id)[1]
        change = next((each for each in rent_changes.proposals(db, lease_id, ledger, with_refused=True) if f"d{doc['ID']}" in each.keys), None)
        if not change and not is_statement:
            continue
        if change:
            parts.append(tag('p', t('Das Dokument nennt eine neue Miete für'), ' ', link, '.', '' if write else [' ', tag('b', money.fmt(change.total))]))
        else:
            said = t('Das Dokument ist noch nicht gelesen.') if got is None else \
                t('Laut Dokument ändert sich die Vorauszahlung nicht.') if got.stays else \
                t('Daraus ergibt sich keine andere Miete, als im Mietvertrag steht.') if got.says_how_much else \
                t('Zu einer neuen Miete steht nichts im Dokument.')
            parts.append(tag('p', said, ' ', link))
        if write and terms:
            values = {'ValidFrom': change.day, **change.values} if change else _last(terms)
            title = t('Miethöhe eintragen') if len(linked) == 1 else f"{t('Miethöhe eintragen')}: {leases.label(db, lease)}"
            parts.append(_form(lease_id, title, values, back, bool(change), change.term_id if change else None, change, doc['ID']))
    if not linked and is_statement and write:
        parts = _which_lease(db, doc, back)
    return layout.box(parts, title='Neue Miethöhe', id='rent') if parts else None


def _which_lease(db, doc, back: str) -> list:
    """A statement nobody has put to a lease: whose name is in it?"""
    found = rent_changes.likely_leases(db, doc)
    if not found:
        return []
    return [tag('p', t('Zu welchem Mietvertrag gehört die Abrechnung? Dann übernimmt uImmo daraus die neue Vorauszahlung.')),
            tag('div', [layout.post_button(leases.label(db, lease), '/files/link', {
                'kind': 'Documents', 'id': doc['ID'], 'link_type': 'Lease', 'link_id': lease['ID'], 'back': back},
                'blue', title=f"{t('Zum Mietvertrag legen')}: {leases.label(db, lease)}") for lease in found], cls='rowWithObjects')]
