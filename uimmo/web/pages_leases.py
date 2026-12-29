# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Page *Mietverträge*: leases with their tenants, the history of the rent and the tenant account.

A new lease is typed in or filled from an uploaded tenancy agreement (``receipts.contract``): the paper stands
beside the form then, and under each field what it says. The other way round the page of that document shows what its
lease holds, to be put right there (``agreed_forms``).
"""
import datetime

from .. import bulk, contacts, files, lease_dates, lease_of, leases, money, properties, receipts
from ..choices import OWN_USES, SALUTATIONS
from ..errors import NotFound, ValidationError
from ..i18n import t
from ..receipts.contract import COLUMNS
from ..receipts.lease import STEPPED
from ..util import MONTH_NAMES, fmt_date, to_date
from . import blocks, forms, layout, pages_rents, pages_tenancies
from .html import Safe, join, tag
from .http import Request, redirect, route
from .pages_rents import TERM_FIELDS

NEW = 'new'                     # the choice of a tenant who is no contact yet; his name stands in the rows below it


def _tenant_fields(db) -> list:
    people = [(NEW, t('neuer Kontakt …'))] + contacts.options(db)
    fields = []
    for name, label in (('Tenant1', 'Hauptmieter'), ('Tenant2', 'Weiterer Mieter'), ('Tenant3', 'Weiterer Mieter')):
        fields += [forms.Field(name, label, 'select', name == 'Tenant1', people),
                   forms.Field(f'{name}Salutation', 'Anrede', 'select', choices=[(s, s) for s in SALUTATIONS if s]),
                   forms.Field(f'{name}FirstName', 'Vorname', max_length=80),
                   forms.Field(f'{name}LastName', 'Name / Firma', max_length=120)]
        for field in fields[-3:]:
            field.only_for, field.sub = (name, NEW), True
    return fields


def _fields(db, new: bool) -> list:
    fields = [
        forms.Field('PropertyID', 'Einheit', 'select', True, properties.options(db, units_only=True)),
        *_tenant_fields(db),
        forms.Field('IsOwnUse', 'Eigennutzung', 'bool',
                    help='Der Eigentümer nutzt die Einheit selbst, privat oder mit seiner Firma. Als Hauptmieter den Eigentümer '
                         'wählen. Seine Personen zählen bei der Umlage mit; sein Anteil bleibt bei ihm, ein Anschreiben gibt es nicht.'),
        forms.Field('OwnUseKind', 'Genutzt', 'select', choices=list(OWN_USES.items()), empty_label=None, only_for=('IsOwnUse', '1'), sub=True,
                    help='Danach teilt die Jahresübersicht die Kosten auf. Gehört die Firma jemand anderem oder ist sie eine '
                         'GmbH, hat sie einen Mietvertrag wie jeder Mieter.'),
        forms.Field('Reference', 'Vertragsnummer / Kennung', max_length=60,
                    help='Steht sie im Verwendungszweck, wird die Zahlung diesem Vertrag vorgeschlagen.'),
        forms.Field('StartDate', 'Mietbeginn', 'date', True),
        forms.Field('EndDate', 'Mietende', 'date', help='Leer bei laufendem Vertrag.'),
        forms.Field('DepositCents', 'Kaution', 'money'),
        forms.Field('PaymentDay', 'Zahltag im Monat', 'int'),
        forms.Field('Notes', 'Zusatzinfos', 'textarea', max_length=2000),
    ]
    if new:
        behind = next(index for index, field in enumerate(fields) if field.name == 'EndDate')
        fields[behind:behind] = [f for f in TERM_FIELDS if f.name != 'ValidFrom']
    return fields


def _status(lease, today: str):
    if lease['StartDate'] > today:
        return layout.badge(t('künftig'), 'blue')
    if lease['EndDate'] and lease['EndDate'] < today:
        return layout.badge(t('beendet'), 'gray')
    return layout.badge(t('aktiv'), 'green')


def _list(req: Request, selected, odd: dict):
    """``odd``: the leases with a date that can hardly be right (``lease_dates.questions``)."""
    today = datetime.date.today().isoformat()
    selected_property = req.property_filter()
    scope = properties.scope_ids(req.db, selected_property) if selected_property else None
    found = leases.list_all(req.db, property_ids=scope, period=req.period())
    for lease in found:
        lease['Term'] = leases.term_at(req.db, lease['ID'], today)
    order = layout.Sorting(req, {
        'Einheit': lambda l: l['Abbreviation'], 'Mieter': leases.who, 'Beginn': (lambda l: l['StartDate'], True),
        'Ende': lambda l: l['EndDate'], 'Miete gesamt': (lambda l: leases.total_of(l['Term']) if l['Term'] else None, True),
        'Status': lambda l: 'b' if l['StartDate'] > today else 'c' if l['EndDate'] and l['EndDate'] < today else 'a'}, 'Einheit')
    rows = []
    for lease in order.apply(found):
        term = lease['Term']
        rows.append(layout.row([
            lease['Abbreviation'], leases.who(lease), (fmt_date(lease['StartDate']), 'nowrap'),
            (fmt_date(lease['EndDate']) or t('laufend'), 'nowrap'),
            (money.fmt(leases.total_of(term)) if term else '', 'num'),
            [_status(lease, today), [' ', layout.badge(t('Datum prüfen'), 'orange')] if lease['ID'] in odd else None],
            layout.edit_icon(f"/leases?id={lease['ID']}")], f"/leases?id={lease['ID']}", lease['ID'] == selected))
    return layout.table(['Einheit', 'Mieter', 'Beginn', 'Ende', ('Miete gesamt', 'num'), 'Status', ''], rows,
                        empty='Keine Mietverträge im gewählten Zeitraum.', sorting=order)


def _account_box(req: Request, lease):
    period = req.period()
    today, last = datetime.date.today().isoformat(), lease['EndDate'] or '9999'
    year = int((period[0] if period else min(max(today, lease['StartDate']), last))[:4])     # of all years the latest of the lease
    lines, due, paid = [], 0, 0
    for row in leases.account(req.db, lease, year):
        month = to_date(row['Month'])
        due += row['DueCents']
        paid += row['PaidCents']
        lines.append(layout.row([f'{MONTH_NAMES[month.month - 1]} {month.year}', (money.fmt(row['DueCents']), 'num'),
                                 (money.fmt(row['PaidCents']), 'num'),
                                 (tag('span', money.fmt(row['DiffCents']),
                                      cls='errorColor' if row['DiffCents'] < 0 else None), 'num')],
                                cls='row-ok' if row['DiffCents'] >= 0 else 'row-open'))
    if lines:
        lines.append(layout.row([t('Summe'), (money.fmt(due), 'num'), (money.fmt(paid), 'num'),
                                 (money.fmt(paid - due), 'num')], cls='sum'))
    moves = (lease['EndDate'] or '')[:4] == str(year) and leases.moves_on_last_day(req.db, lease)
    return layout.box(layout.table(['Monat', ('Soll', 'num'), ('Ist', 'num'), ('Differenz', 'num')], lines,
                                   cls='plainTable', empty='In diesem Jahr ist nichts fällig und nichts gebucht.'),
                      layout.hint(f"{t('Der Umzugstag')} {fmt_date(lease['EndDate'])} {t('zählt schon für die neue Wohnung.')}") if moves else None,
                      layout.link_button('Buchungen zum Vertrag', f"/transactions/journal?lease={lease['ID']}", 'gray', small=True),
                      title=f"{t('Mieterkonto')} {year}")


def _loose_box(req: Request, lease):
    """What was booked as rent, advance or deposit and names no lease, though it is meant for this one or may be: the account below
    lacks it."""
    found, write = lease_of.loose(req.db, [lease['PropertyID']]).get(lease['ID']), layout.need_write(req)
    if not found:
        return None

    def said(rows: list, one: str, several: str) -> Safe:
        return tag('p', t(one if len(rows) == 1 else several).format(count=len(rows), total=money.fmt(sum(row['AmountCents'] for row in rows))))

    def listed(rows: list) -> Safe:
        ways = [f"/transactions?id={row['TransactionID']}&year=all" if row['TransactionID'] else f"/transactions/journal?id={row['ID']}&year=all"
                for row in rows]
        cells = [layout.row([(tag('a', fmt_date(row['BookingDate']), href=way), 'nowrap'), row['CounterpartyName'] or row['Text'], row['CostTypeName'],
                             (money.fmt(row['AmountCents']), 'num')]) for row, way in zip(rows, ways)]
        return tag('details', tag('summary', t('Ansehen')),
                   layout.table(['Datum', 'Zahlung', 'Gebucht als', ('Betrag', 'num')], cells, cls='plainTable'))
    parts = []
    if found.meant:
        parts += [said(found.meant, 'Eine Zahlung über {total} gehört wohl zu diesem Mietvertrag, ist aber ohne ihn gebucht. Im Mieterkonto fehlt sie.',
                       '{count} Zahlungen, zusammen {total}, gehören wohl zu diesem Mietvertrag, sind aber ohne ihn gebucht. Im Mieterkonto fehlen sie.'),
                  tag('div', layout.post_button('Diesem Mietvertrag zuordnen', '/leases/loose', {'lease': lease['ID'], 'back': f"/leases?id={lease['ID']}"},
                                                'green'), cls='rowWithObjects') if write else None,
                  listed(found.meant),
                  layout.hint(t('Gehört eine davon nicht zu diesen Mietern, dort als Mietvertrag „ohne Mietvertrag“ wählen.')) if write else None]
    if found.unclear:
        parts += [said(found.unclear, 'Eine Zahlung über {total} ohne Mietvertrag kann zu diesem oder zu einem anderen gehören. Bitte öffnen und ihn wählen.',
                       '{count} Zahlungen ohne Mietvertrag, zusammen {total}, können zu diesem oder zu einem anderen gehören. Bitte öffnen und ihn wählen.'),
                  listed(found.unclear)]
    return layout.box(parts, title='Zahlungen ohne Mietvertrag', attention=True, id='loose')


# ── a lease from an uploaded contract ────────────────────────────────────────

def _drafted(draft) -> dict:
    """The values of a ``receipts.contract.Draft`` as the form has them."""
    values = dict(draft.values)
    for place, tenant in enumerate(draft.tenants, 1):
        if isinstance(tenant, dict):
            values.update({f'Tenant{place}': NEW, **{f'Tenant{place}{name}': value for name, value in tenant.items()}})
        else:
            values[f'Tenant{place}'] = tenant
    return values


def _read_below(db, reading, values: dict, only_same: bool = False) -> dict:
    """What stands under the fields of the form: the words of the contract, and what was read in them where
    the form says something else - because the user knew better, or because one of the two is wrong. ``only_same``: the
    contract is that of several leases, and what does not agree may be said about another one."""
    below = {}
    if reading.tenant_text:
        below['Tenant1'] = tag('span', f"{t('Im Vertrag als Mieter genannt')}: „{reading.tenant_text}“", cls='quote')
    for name, column in COLUMNS.items():
        found = reading.fields.get(name)
        if not found:
            continue
        quote = found['quote'] if name == 'property_id' else f"„{found['quote']}“"
        if values.get(column) == found['value']:
            below[column] = tag('span', quote, cls='quote')
        elif not only_same:
            said = f"{t('Im Vertrag gelesen')}: {blocks.read_value(db, name, found['value'])}"
            below[column] = tag('span', tag('span', said, cls='warnColor'), ' – ', quote, cls='quote')
    return below


def _head_from_document(doc, draft, linked: list, db) -> list:
    """Above the form that a document fills: what it is filled from, and what the reader left to the user."""
    name = doc['Description'] or doc['OriginalName']
    if draft.tenants or set(draft.values) - {'PropertyID'}:
        parts = [layout.hint(f"{t('Vorbelegt aus')} „{name}“. "
                             + t('Bitte jede Angabe prüfen: Der Mietvertrag entsteht erst mit dem Speichern.'))]
    else:
        parts = [layout.hint(f"{t('Zum Dokument')} „{name}“. {t('Der Mietvertrag entsteht erst mit dem Speichern.')}")]
    for lease in linked:
        parts.insert(0, tag('p', t('Dieses Dokument gehört schon zum Mietvertrag'), ' ',
                            tag('a', leases.label(db, lease), href=f"/leases?id={lease['ID']}"), '. ',
                            t('Beim Speichern entsteht ein weiterer.'), cls='warnColor'))
    new = [contacts.display_name({'Company': '', **tenant}) for tenant in draft.tenants if isinstance(tenant, dict)]
    if new:
        parts.append(layout.hint(f"{t('Noch kein Kontakt')}: {' / '.join(new)}. "
                                 + t('Wird mit dem Mietvertrag angelegt, so wie es im Formular steht.')))
    return parts + (blocks.reading_notes(draft.notes, draft.reading) if draft.reading else [])


# ── the lease beside its contract, on the page of the document ───────────────

BESIDE = 'lease_'               # prefix of its fields there: the form of the document has some of the same names


def _agreed_fields(db) -> list:
    """What a contract says and its lease holds, in the order of the form of a new one. The unit and the tenants are chosen
    at the lease itself."""
    return [field for field in _fields(db, True) if field.name in COLUMNS.values() and field.name != 'PropertyID']


def _rent_line(rents: list, stated, write: bool) -> Safe:
    """Whether the leases of a contract come to the whole rent that was read in it: one of them alone or all together."""
    whole = sum(rents)
    if stated is None:
        return layout.hint(f"{t('Miete zusammen')}: {money.fmt(whole)}")
    if stated in (whole, *rents):
        return tag('p', f"{t('Die Beträge ergeben die Gesamtmiete des Vertrags')}: {money.fmt(stated)}", cls='successColor')
    away = money.fmt(abs(stated - whole))
    return tag('p', f"{t('Zusammen')} {money.fmt(whole)}. {t('Als Gesamtmiete wurde im Vertrag gelesen')}: {money.fmt(stated)}. "
               + (f"{t('Es fehlen')} {away}." if whole < stated else f"{away} {t('sind zu viel.')}")
               + (f" {t('Bitte unten ergänzen, zum Beispiel unter „Sonstiges“.')}" if write and whole < stated else ''), cls='warnColor')


def agreed_forms(req: Request, doc, reading, lease_ids: list, back: str, refused: tuple = None) -> list:
    """What the leases of a contract hold of that which it says, to be put right beside the paper. The values live at the
    lease and nowhere else, so nothing here can contradict it; under each field stand the words of the contract.

    What the reader could not decide is not asked again: who rents which unit was chosen with the lease, and whether the
    amounts add up is asked of the lease. ``refused``: ``(lease ID, values, errors)`` of a form that could not be saved."""
    db, write, several = req.db, layout.need_write(req), len(lease_ids) > 1
    fields, rents, drawn, no_steps = _agreed_fields(db), [], [], False
    for lease_id in lease_ids:
        lease, terms = leases.get(db, lease_id), leases.terms(db, lease_id)
        values, errors = {**lease, **(terms[0] if terms else {})}, None
        if refused and refused[0] == lease_id:
            _, values, errors = refused
        rents.append(sum(values.get(column) or 0 for column, _ in leases.COMPONENTS))
        no_steps = no_steps or len(terms) < 2
        below = _read_below(db, reading, values, only_same=several)
        doubt = pages_tenancies.start_hint(doc, values.get('StartDate'))
        if doubt:
            below['StartDate'] = join([doubt, ' ', below.get('StartDate')])
        name = leases.label(db, lease)
        link = tag('a', name, href=f'/leases?id={lease_id}')
        later = f" {t('Die Beträge gelten ab')} {fmt_date(terms[0]['ValidFrom'])}, {t('spätere Miethöhen stehen beim Mietvertrag.')}" \
            if len(terms) > 1 else None
        save_button = layout.button('Im Mietvertrag speichern', aria_label=f"{t('Im Mietvertrag speichern')}: {name}" if several else None)
        drawn.append(tag('form', forms.hidden(document=doc['ID'], lease=lease_id, back=back),
                         tag('p', link if several else None, later) if several or later else None,
                         tag('div', save_button, cls='rowWithObjects') if write else None,
                         forms.render(fields, values, errors, BESIDE, below),
                         method='post', action='/documents/lease/save', aria_label=f"{t('Mietvertrag')} {name}"))
    said = [tag('p', STEPPED, cls='warnColor')] if STEPPED in reading.notes and no_steps else []
    if not reading.fields:
        said.append(layout.hint(t('Im Dokument ließ sich dazu nichts lesen, deshalb stehen hier keine Fundstellen.')))
    return [layout.hint([t('Das steht in den Mietverträgen') if several else [t('Das steht im Mietvertrag'), ' ', link],
                         f", {t('darunter jeweils die Stelle im Dokument.')}",
                         f" {t('Eine Änderung hier ändert den Mietvertrag.')}" if write else None]),
            _rent_line(rents, reading.total_cents, write), said, drawn]


def save_agreed(req: Request, lease_id: int) -> tuple:
    """Store such a form. Returns ``(values, errors)``, the errors empty when it is stored; either way the message is set."""
    fields = _agreed_fields(req.db)
    values, errors = forms.parse(fields, req, BESIDE)
    if not errors:
        try:
            leases.put_agreed(req.db, lease_id, values)
        except ValidationError as error:
            errors[error.field or '_'] = error.message
    if errors:
        req.flash(forms.first_error(errors, fields), 'error')
    else:
        files.refresh_names_of(req.db, 'Lease', lease_id)
        req.flash(t('Im Mietvertrag gespeichert.')
                  + (f" {t('Bitte noch ein Datum prüfen.')}" if lease_id in lease_dates.questions(req.db) else ''))
    return values, errors


# ── a contract whose lease is there already ──────────────────────────────────

def _existing_box(req: Request, doc, draft):
    """The lease may be there already - typed in before its paper was found. Then the paper is only put to it."""
    if not draft.leases or not layout.need_write(req):
        return None
    lines = []
    for lease in draft.leases:
        lines.append(layout.row([
            tag('a', f"{lease['Abbreviation']} – {leases.who(lease)}", href=f"/leases?id={lease['ID']}"),
            (f"{fmt_date(lease['StartDate'])} – {fmt_date(lease['EndDate']) or t('laufend')}", 'nowrap'),
            layout.post_button('Zu diesem Vertrag legen', '/leases/attach', {'document': doc['ID'], 'lease': lease['ID']},
                               'green')]))
    hint = layout.hint(t('Ist hier jemand neu eingezogen, zuerst dort das Mietende eintragen und dann den neuen Vertrag '
                         'speichern.')) if draft.values.get('PropertyID') else None
    return layout.box(layout.table(['Mietvertrag', 'Zeitraum', ''], lines, cls='plainTable'), hint,
                      title='Gehört das Dokument zu einem vorhandenen Vertrag?', attention=True)


def _upload_box(req: Request):
    """Above the empty form: the contract itself, if there is one, saves the typing."""
    fields = {'as': 'lease', 'back': '/leases'}
    unit = req.q_id('property')
    if unit and req.db.get('Properties', unit) is not None:
        fields.update(link_type='Property', link_id=unit)
    return layout.box(blocks.dropzone('/documents/upload', fields, 'Mietvertrag hierher ziehen oder klicken'),
                      layout.hint(t('uImmo liest ihn und füllt das Formular aus. Ohne Datei einfach unten eintragen.')),
                      title='Aus einem Mietvertrag')


def _page(req: Request, selected=None, values=None, errors=None, status: int = 200, document=None, refused: tuple = None):
    """``document``: the tenancy agreement a new lease is filled from. ``refused``: see ``pages_rents.terms_box``."""
    db = req.db
    lease = leases.get(db, selected) if selected else None
    place = req.q_id('property')                # the page of a unit or a house that led here
    doc, draft = None, None
    if document and not lease:
        doc = db.get('Documents', document)
        if doc is None:
            raise NotFound('document')
        doc = dict(doc)
        draft = receipts.lease_draft(db, doc, values['PropertyID'] if values else place)
    if values is None:
        if lease:
            values = dict(lease)
            for position, tenant in enumerate(leases.tenants(db, lease['ID'])[:3], 1):
                values[f'Tenant{position}'] = tenant['ID']
        else:
            values = {'PaymentDay': 3, 'Persons': 1, **(_drafted(draft) if draft else {'PropertyID': place})}
    head, below, buttons = [], {}, []
    story = pages_tenancies.Story(db, lease['ID']) if lease else None
    if story:
        head = pages_tenancies.moves_line(story)
    if draft:
        linked = [leases.get(db, lease_id) for lease_id in receipts.leases_of(db, doc['ID'])]
        head = _head_from_document(doc, draft, linked, db)
        below = _read_below(db, draft.reading, values) if draft.reading else {}
        doubt = pages_tenancies.start_hint(doc, values.get('StartDate')) if receipts.is_contract(doc) else None
        if doubt:
            below['StartDate'] = join([doubt, ' ', below.get('StartDate')])
        if linked:
            draft.leases = []
    if layout.need_write(req):
        buttons = [layout.button('Speichern' if lease else 'Mietvertrag speichern')]
        if lease:
            buttons += [layout.button('Löschen', 'red', formaction='/leases/delete', formnovalidate=True,
                                      data_confirm=t('Diesen Mietvertrag wirklich löschen?')),
                        blocks.with_files_checkbox()]
    if doc:
        if layout.need_write(req) and receipts.needs_lease(db, doc):
            buttons.append(blocks.file_only_button(doc['ID'], f'/properties?id={place}' if place else '/leases'))
        buttons.append(layout.link_button('Zum Dokument', f"/documents?id={doc['ID']}&year=all", 'gray', small=True))
    form = tag('form', forms.hidden(id=lease['ID'] if lease else None, document=doc['ID'] if doc else None),
               tag('h2', leases.label(db, lease) if lease else t('Neuer Mietvertrag')), head,
               tag('div', buttons, cls='rowWithObjects'),
               forms.render(_fields(db, lease is None), values, errors, below=below),
               method='post', action='/leases/save')
    odd = lease_dates.questions(db)
    left = [blocks.waiting_contracts(req, without=doc['ID'] if doc else None), _list(req, selected, odd)]
    right = [layout.box(form)]
    if doc:
        left.insert(0, blocks.preview(doc))
        right.insert(0, _existing_box(req, doc, draft))
    elif not lease and layout.need_write(req):
        right.insert(0, _upload_box(req))
    if lease:
        back = f"/leases?id={lease['ID']}"
        right[:0] = [pages_tenancies.date_box(req, odd[lease['ID']], back) if lease['ID'] in odd else None, _loose_box(req, lease),
                     pages_rents.changes_box(req, lease['ID'], [story.lease], story.planned, back), pages_tenancies.open_box(req, story)]
        right += [pages_rents.terms_box(req, lease, story.planned, refused), _account_box(req, lease), pages_tenancies.deposit_box(story, story.lease),
                  blocks.documents(req, 'Lease', lease['ID'], back), blocks.pictures(req, 'Lease', lease['ID'], back)]
    menu2 = join([layout.property_select(req), tag('span', cls='spacer'),
                  layout.link_button('Neuer Mietvertrag', '/leases?new=1', small=True)])
    return layout.page(req, 'leases', layout.two_columns(left, right, even=bool(doc)), 'Mietverträge', menu2,
                       period=True, status=status)


@route('POST', '/leases/loose')
def loose(req: Request):
    """Put what was booked without a lease to the one it is meant for."""
    lease_id = req.f_id('lease')
    leases.get(req.db, lease_id)
    count = bulk.to_lease(req.db, lease_id)
    if not count:
        raise ValidationError('Dazu gibt es nichts mehr zuzuordnen.')
    req.flash(t('1 Zahlung zugeordnet.') if count == 1 else t('{count} Zahlungen zugeordnet.').format(count=count))
    return redirect(req.back(f'/leases?id={lease_id}'))


@route('GET', '/leases')
def page(req: Request):
    selected = req.q_id()
    if selected and req.db.get('Leases', selected) is None:
        selected = None
    return _page(req, selected, document=req.q_id('document'))


def _chosen_tenants(db, values: dict) -> tuple:
    """``(contact IDs, names of the new ones)`` of the tenants in the form. Who is new becomes a contact here,
    inside the transaction that stores the lease: a refused lease leaves nobody behind."""
    ids, added = [], []
    for name in ('Tenant1', 'Tenant2', 'Tenant3'):
        chosen = values[name]
        if chosen == NEW:
            try:
                chosen = contacts.add_named(db, values[f'{name}Salutation'], values[f'{name}FirstName'], values[f'{name}LastName'],
                                            'IsOwner' if values['IsOwnUse'] else 'IsTenant')
            except ValidationError as error:
                raise ValidationError(error.message, f'{name}LastName') from None
            added.append(contacts.display_name(contacts.get(db, chosen)))
        ids.append(chosen)
    return ids, added


@route('POST', '/leases/save')
def save(req: Request):
    lease_id = req.f_id()
    document = req.f_id('document') if lease_id is None else None
    if document and req.db.get('Documents', document) is None:
        raise NotFound('document')
    fields = _fields(req.db, lease_id is None)
    values, errors = forms.parse(fields, req)
    if not errors:
        row = {name: values[name] for name in ('PropertyID', 'Reference', 'StartDate', 'EndDate', 'Notes', 'IsOwnUse')}
        row['DepositCents'] = values['DepositCents'] or 0
        row['PaymentDay'] = values['PaymentDay'] or 3
        row['OwnUseKind'] = values['OwnUseKind'] if values['IsOwnUse'] and values['OwnUseKind'] else 'private'
        try:
            with req.db.tx():
                tenants, added = _chosen_tenants(req.db, values)
                saved = leases.save(req.db, lease_id, row, tenants)
                if lease_id is None:
                    leases.save_term(req.db, saved, None, {
                        'ValidFrom': row['StartDate'], 'Persons': values['Persons'] if values['Persons'] is not None else 1,
                        **{f.name: values[f.name] or 0 for f in TERM_FIELDS if f.kind == 'money'}})
                if document:
                    receipts.finish_lease(req.db, document, saved)
        except ValidationError as error:
            errors[{'Tenants': 'Tenant1'}.get(error.field, error.field) or '_'] = error.message
        else:
            files.refresh_names_of(req.db, 'Lease', saved)
            said = [t('Mietvertrag angelegt.') if lease_id is None else t('Gespeichert.')]
            if document:
                said.append(t('Das Dokument ist mit dem Vertrag verknüpft.'))
            if added:
                said.append(f"{t('Neu unter „Kontakte“')}: {' / '.join(added)}.")
            if saved in lease_dates.questions(req.db):
                said.append(t('Bitte noch ein Datum prüfen.'))
            req.flash(' '.join(said))
            return redirect(f'/leases?id={saved}')
    req.flash(forms.first_error(errors, fields), 'error')
    return _page(req, lease_id, values, errors, 400, document=document)


@route('POST', '/leases/attach')
def attach(req: Request):
    """Put an uploaded contract to the lease that is there already."""
    lease_id = req.f_id('lease')
    receipts.finish_lease(req.db, req.f_id('document'), lease_id)
    req.flash(t('Das Dokument ist mit dem Vertrag verknüpft.'))
    return redirect(f'/leases?id={lease_id}')


@route('POST', '/leases/unit')
def unit(req: Request):
    """The unit of a lease that stayed at the whole object when it got units."""
    lease_id, unit_id = req.f_id('lease'), req.f_id('unit')
    leases.to_unit(req.db, lease_id, unit_id)
    files.refresh_names_of(req.db, 'Lease', lease_id)
    name = leases.who({**leases.get(req.db, lease_id), 'Tenants': leases.tenant_names(req.db, lease_id)})
    req.flash(t('Der Mietvertrag {name} gehört jetzt zu {unit}.').format(
        name=name, unit=properties.get(req.db, unit_id)['Abbreviation']))
    return redirect(req.back(f'/leases?id={lease_id}'))


@route('POST', '/leases/delete')
def delete(req: Request):
    removed = blocks.delete_entity(req, 'Lease', req.f_id(), leases.delete)
    req.flash(t('Gelöscht.') + (f' {removed} ' + t('Dateien mitgelöscht.') if removed else ''))
    return redirect('/leases')


@route('POST', '/leases/term/save')
def term_save(req: Request):
    """Store a rent. ``document``: the paper of the lease it is from."""
    db, lease_id, document = req.db, req.f_id('lease'), req.f_id('document')
    leases.get(db, lease_id)
    if document and lease_id not in receipts.leases_of(db, document):
        raise NotFound('document')
    values, errors = forms.parse(TERM_FIELDS, req, prefix='term_')
    if not errors:
        row = {**values, **{field.name: values[field.name] or 0 for field in TERM_FIELDS if field.kind == 'money'},
               'Persons': values['Persons'] if values['Persons'] is not None else 1, **({'DocumentID': document} if document else {})}
        try:
            leases.save_term(db, lease_id, req.f_id(), row)
        except ValidationError as error:
            errors[error.field or '_'] = error.message
    if errors:
        if req.back('').startswith('/documents'):               # beside the paper the form is filled from it again
            raise ValidationError(forms.first_error(errors, TERM_FIELDS))
        req.flash(forms.first_error(errors, TERM_FIELDS), 'error')
        req.query = {'id': [str(lease_id)]}
        return _page(req, lease_id, status=400, refused=(values, errors))
    req.flash(t('Miethöhe gespeichert.'))
    return redirect(req.back('/leases'))


@route('POST', '/leases/term/delete')
def term_delete(req: Request):
    leases.delete_term(req.db, req.f_id())
    return redirect(req.back('/leases'))
