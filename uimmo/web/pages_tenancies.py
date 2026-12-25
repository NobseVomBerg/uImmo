# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Page *Zahlungen der Mieter*, and what other pages say about tenants beyond a single lease: where they moved, how
their deposit stands, which of the dates cannot be right.

``/leases/payments?id=LEASE``    everything these tenants have paid and nobody has booked yet, to be ticked and booked in one go
``/leases/dates``                the answer to the question whether a date of a lease is right

What a payment is for shows in the payments before it: the deposit that comes in instalments, the debt that is paid
off bit by bit, the flat they have moved to (:func:`uimmo.suggest.plan`). So the list says for each of them what it
would be booked as, and beside it stands the account of the tenants as it would look then. Booked is what the list
shows and nothing else; what is not certain is not ticked.
"""
import datetime
from urllib.parse import parse_qs, urlsplit

from .. import lease_dates, leases, money, receipts, suggest
from ..errors import NotFound, ValidationError
from ..i18n import t
from ..util import MONTH_NAMES, add_months, fmt_date, to_date
from . import forms, layout, pages_rents
from .html import Safe, join, tag
from .http import Request, redirect, route


class Story:
    """The tenants of a lease: what they had before and after it, and what they have paid that nobody has booked yet."""

    def __init__(self, db, lease_id, ctx: suggest.Context = None):
        self.ctx = ctx = ctx or suggest.Context(db)
        if lease_id not in ctx.lease_by_id:
            raise NotFound('lease')
        self.lease, self.ledger = ctx.lease_by_id[lease_id], ctx.ledger
        self.rows, self.planned = suggest.plan(db, lease_id, ctx)
        self.chain = [ctx.lease_by_id[each] for each in self.ledger.chain(lease_id)]
        related = self.ledger.related(lease_id)
        #: moves first, then whatever else one of them rents
        self.leases = self.chain + [lease for lease in ctx.leases if lease['ID'] in related and lease not in self.chain]
        self.waiting = len(ctx.open_concerning(suggest.entangled(ctx, related)))
        self.total = sum(tx['AmountCents'] for tx, _ in self.rows)

    @property
    def address(self) -> str:
        return f"/leases/payments?id={self.lease['ID']}"

    @property
    def said(self) -> str:
        """How much is open: "14 offene Zahlungen, zusammen 9.876,00 €"."""
        count = t('1 offene Zahlung') if len(self.rows) == 1 else t('{count} offene Zahlungen').format(count=len(self.rows))
        return f"{count}, {t('zusammen')} {money.fmt(self.total)}" if len(self.rows) > 1 else f'{count}: {money.fmt(self.total)}'


def stories_of(db, doc) -> list:
    """The tenants of the leases a tenancy agreement belongs to, each once; none for any other document."""
    out, lease_ids = [], receipts.leases_of(db, doc['ID']) if receipts.is_contract(doc) else []
    ctx = suggest.Context(db) if lease_ids else None
    for lease_id in lease_ids:
        if all(lease_id != lease['ID'] for story in out for lease in story.leases):
            out.append(Story(db, lease_id, ctx))
    return out


def _unit_link(lease) -> Safe:
    return tag('a', lease['Abbreviation'], href=f"/leases?id={lease['ID']}")


def _days(lease) -> str:
    return f"{fmt_date(lease['StartDate'])} – {fmt_date(lease['EndDate']) or t('laufend')}"


# ── what other pages say ─────────────────────────────────────────────────────

def open_link(req: Request, story: Story) -> Safe:
    return layout.link_button('Ansehen und buchen' if layout.need_write(req) else 'Ansehen', story.address, small=True)


def open_box(req: Request, story: Story):
    """On the page of a lease or of its contract: that there is something to book, and the way to it."""
    if not story.rows:
        return None
    count, safe = len(story.rows), sum(1 for _, best in story.rows if best.safe)
    if count == 1:
        said = t('Der Vorschlag ist sicher.') if safe else t('Der Vorschlag braucht einen Blick.')
    elif safe in (0, count):
        said = t('Alle Vorschläge sind sicher.') if safe else t('Die Vorschläge brauchen einen Blick.')
    else:
        said = t('Ein Vorschlag ist sicher, die übrigen brauchen einen Blick.') if safe == 1 else \
            t('{safe} Vorschläge sind sicher, die übrigen brauchen einen Blick.').format(safe=safe)
    return layout.box(tag('p', tag('strong', story.said), '. ', said), tag('div', open_link(req, story), cls='rowWithObjects'),
                      title='Zahlungen dieser Mieter', attention=True)


def moves_line(story: Story):
    """Where the tenants came from and where they went."""
    place, parts = story.chain.index(story.lease), []
    for lease, said in ((story.chain[place - 1] if place else None, 'Umgezogen aus'),
                        (story.chain[place + 1] if place + 1 < len(story.chain) else None, 'Umgezogen nach')):
        if lease:
            same = lease['PropertyID'] == story.lease['PropertyID']
            text = t(said) if not same else t('Voriger Vertrag') if said.endswith('aus') else t('Folgevertrag')
            parts += [' · ' if parts else '', text, ' ', _unit_link(lease), f' ({_days(lease)})']
    return tag('p', parts, cls='hint') if parts else None


def deposit_box(story: Story, lease, with_list: bool = False):
    """How the deposit of a lease stands. What was paid for the flat before counts here: nobody has to book it over.
    ``with_list``: as it will be when the payments of the list are booked."""
    now, place = (story.planned if with_list else story.ledger).deposit(lease['ID']), story.chain.index(lease)
    if not any(now.values()) or lease['IsOwnUse']:
        return None
    following = story.chain[place + 1] if place + 1 < len(story.chain) else None
    left = not following and (lease['EndDate'] or '9999') < datetime.date.today().isoformat()
    # of the time before the first bank movement nobody knows here what was paid
    first = story.ctx.db.val('SELECT MIN(BookingDate) FROM BankTransactions')
    known = bool(now['Paid'] or now['Before'] or first and first <= story.chain[0]['StartDate'])
    rows = [('Vereinbart', now['Agreed'], None), ('Aus dem vorigen Vertrag', now['Before'], None),
            ('Hier gezahlt' if now['Before'] else 'Gezahlt', now['Paid'], None), ('Zurückgezahlt', -now['Back'], None)]
    # after the end nobody pays the rest any more; what counts then is what the landlord still has
    rows += [('Nicht zurückgezahlt', max(now['Before'] + now['Paid'] - now['Back'], 0), None)] if left else \
        [('Noch offen', now['Open'], 'errorColor'), ('Zu viel gezahlt', now['Over'], 'warnColor')] if known else []
    lines = [layout.row([t(label), (tag('span', money.fmt(cents), cls=css), 'num')]) for label, cents, css in rows if cents]
    if now['Agreed'] and known and not (following or left or now['Open'] or now['Over']):
        lines.append(layout.row([t('Noch offen'), ('–', 'num')]))
    note = None
    if following:
        note = tag('p', t('Die Mieter sind umgezogen: Was hier gezahlt ist, zählt im Vertrag'), ' ', _unit_link(following), ' ',
                   t('weiter.'), cls='hint')
    elif not (known or left or now['Back']):
        note = layout.hint(t('Dazu ist nichts gebucht: Der Vertrag ist älter als die Kontobewegungen hier.'))
    return layout.box(tag('table', tag('tbody', lines), cls='plainTable'), note,
                      title='Kaution mit dieser Liste' if with_list else 'Kaution', id='deposit')


# ── dates that can hardly be right ───────────────────────────────────────────

def date_box(req: Request, question: lease_dates.Question, back: str) -> Safe:
    """The question, and the two answers there are: that date, or it is right as it stands."""
    lease, start = question.lease, question.column == 'StartDate'
    what = t('Mietbeginn') if start else t('Mietende')
    said = [t('Für'), ' ', _unit_link(lease), ' ', t('ist der Mietbeginn') if start else t('ist das Mietende'), ' ',
            tag('strong', fmt_date(question.date)), ' ', t('eingetragen.'), ' ']
    if question.signed:
        said.append(f"{t('Der Mietvertrag ist vom')} {fmt_date(question.signed)}. ")
    if question.other:
        said += [t('Der Vertrag derselben Mieter für'), ' ', _unit_link(question.other), ' ', t('endet am') if start else t('beginnt am'), ' ',
                 fmt_date(question.other['EndDate' if start else 'StartDate']), '. ']
    said.append(tag('strong', f"{t('Ist der')} {fmt_date(question.meant)} {t('gemeint?')}" if question.meant else t('Stimmt das?')))
    answers = [layout.post_button(f"{what} {t('auf')} {fmt_date(question.meant)} {t('ändern')}", '/leases/dates',
                                  {'lease': lease['ID'], 'date': question.meant, 'back': back}, 'green') if question.meant else None,
               layout.post_button(f"{what} {t('stimmt so')}", '/leases/dates', {'lease': lease['ID'], 'back': back})]
    return layout.box(tag('p', said), tag('div', answers, cls='rowWithObjects') if layout.need_write(req) else None,
                      title='Stimmt der Mietbeginn?' if start else 'Stimmt das Mietende?', attention=True)


def start_hint(doc, start):
    """The same question below the start of a lease that is still to be made from its contract."""
    signed, sure = receipts.day_of(doc)
    odd, meant = lease_dates.start_in_doubt(start, signed, sure) if signed and isinstance(start, str) and to_date(start) else (False, None)
    if not odd:
        return None
    return tag('span', f"{t('Der Mietvertrag ist vom')} {fmt_date(signed)}. "
               + (f"{t('Ist der')} {fmt_date(meant)} {t('gemeint?')}" if meant else t('Stimmt der Mietbeginn?')), cls='warnColor')


@route('POST', '/leases/dates')
def dates(req: Request):
    lease_id, day = req.f_id('lease'), req.f('date')
    if day:
        lease_dates.put_right(req.db, lease_id, day)
        req.flash(f"{t('Gespeichert.')} {t('Eingetragen ist jetzt der')} {fmt_date(day)}.")
    else:
        lease_dates.confirm(req.db, lease_id)
        req.flash(t('Gemerkt. Danach wird nur wieder gefragt, wenn sich ein Datum ändert.'))
    return redirect(req.back(f'/leases?id={lease_id}'))


# ── the page ─────────────────────────────────────────────────────────────────

def _booked_as(story: Story, best) -> list:
    """The lines of a booking, each as "640,00 € Miete 05/2025 · Haus-WE2"."""
    units = len(story.leases) > 1
    return [tag('div', tag('b', money.fmt(line['AmountCents'])), f" {line['Text']}",
                [' · ', tag('span', story.ctx.lease_by_id[line['LeaseID']]['Abbreviation'], cls='nowrap')] if units else None) for line in best.lines]


def _row(story: Story, tx: dict, best, write: bool, ticked: bool) -> Safe:
    day, amount = fmt_date(tx['BookingDate']), money.fmt(tx['AmountCents'])
    name = f"{t('Zahlung vom')} {day} {t('über')} {amount}"
    return layout.row([
        [layout.tick('tx', tx['ID'], f"{name} {t('auswählen')}", ticked), forms.hidden(seen=f"{tx['ID']}:{best.mark}")] if write else '',
        (day, 'nowrap'),
        [tag('a', tx['CounterpartyName'] or t('Kontobewegung'), href=f"/transactions?id={tx['ID']}&year=all"),
         tag('span', tx['Purpose'], cls='quote')],
        (amount, 'num'), _booked_as(story, best),
        [layout.badge(f'{best.score} %', 'green' if best.safe else 'orange'), tag('span', ' · '.join(best.reasons), cls='quote')],
        layout.icon_link('✏️', f"/transactions?id={tx['ID']}&year=all&use={best.key}", f"{name} {t('anders buchen')}")],
        cls='row-ok' if best.safe else 'row-open', pick=tx['AmountCents'] if write else None)


def _leases_box(story: Story) -> Safe:
    rows = [layout.row([_unit_link(lease), (_days(lease), 'nowrap'),
                        (money.fmt(story.ledger.rent(lease['ID'], lease['EndDate'] or '9999-12-31')), 'num')]) for lease in story.leases]
    return layout.box(tag('p', story.lease['Tenants']),
                      layout.table(['Mietvertrag', 'Zeitraum', ('Miete', 'num')], rows, cls='plainTable'),
                      layout.link_button('Zum Mietvertrag', f"/leases?id={story.lease['ID']}", 'gray', small=True), title='Mieter')


def _account_box(story: Story):
    """The months the list has something for, as they will be then. A month that stays open shows."""
    before, after, ids = story.ledger, story.planned, [lease['ID'] for lease in story.leases]
    changed = {month for each in ids for month, cents in after.paid(each).items() if cents != before.paid(each).get(month, 0)}
    if not changed:
        return None
    month, rows = min(changed), []
    while month <= max(changed):
        due, booked, then = (sum(values) for values in zip(*(
            (before.due(each, month), before.paid(each).get(month, 0), after.paid(each).get(month, 0)) for each in ids)))
        day, missing = to_date(month), then - due
        rows.append(layout.row([f'{MONTH_NAMES[day.month - 1]} {day.year}', (money.fmt(due), 'num'), (money.fmt(booked) if booked else '', 'num'),
                                (money.fmt(then - booked) if then != booked else '', 'num'),
                                (tag('span', money.fmt(missing), cls='errorColor' if missing < 0 else None), 'num')],
                               cls='row-ok' if missing >= 0 else 'row-open'))
        month = add_months(month, 1)
    return layout.box(layout.table(['Monat', ('Soll', 'num'), ('Gebucht', 'num'), ('Liste', 'num'), ('Differenz', 'num')], rows, cls='plainTable'),
                      layout.hint(t('So steht das Mieterkonto, wenn alle Zahlungen der Liste gebucht sind.')), title='Mieterkonto mit dieser Liste')


def _page(req: Request, lease_id, ticked=None, status: int = 200):
    """``ticked``: the rows a refused form had ticked."""
    story, write = Story(req.db, lease_id), layout.need_write(req)
    order = layout.Sorting(req, {
        'Datum': lambda row: row[0]['BookingDate'], 'Zahlung': lambda row: row[0]['CounterpartyName'],
        'Betrag': (lambda row: row[0]['AmountCents'], True), 'Wird gebucht als': lambda row: row[1].title,
        'Sicherheit': (lambda row: row[1].score, True)}, 'Datum')
    rows = [_row(story, tx, best, write, best.safe if ticked is None else tx['ID'] in ticked) for tx, best in order.apply(story.rows)]
    table = layout.table([layout.tick_all() if write and rows else '', 'Datum', 'Zahlung', ('Betrag', 'num'), 'Wird gebucht als', 'Sicherheit', ''],
                         rows, cls='listTable pickList splitList', empty='Es ist keine Zahlung dieser Mieter offen.', sorting=order)
    if write and rows:
        table = tag('form', forms.hidden(lease=lease_id, back=req.url()),
                    tag('div', layout.button('Auswahl buchen', small=True), tag('span', data_picked=True), cls='rowWithObjects pickBar'),
                    table, method='post', action='/leases/payments/book')
    left = [tag('p', f'{story.said}. ', t('Angekreuzt ist, was sicher ist. Bei den übrigen bitte prüfen, ob die Aufteilung stimmt; mit ✏️ '
                                         'lässt sie sich ändern. Gebucht wird erst mit „Auswahl buchen“.') if write else None, cls='hint')
            if rows else None,
            tag('p', t('Gezeigt sind die ältesten {count}. Die übrigen folgen, wenn diese gebucht sind.').format(count=len(rows)), cls='warnColor')
            if story.waiting > suggest.MAX_IN_SEQUENCE else None, table]
    odd = lease_dates.questions(req.db)
    right = [date_box(req, odd[lease['ID']], req.url()) for lease in story.leases if lease['ID'] in odd]
    right.append(pages_rents.changes_box(req, lease_id, story.leases, story.planned, req.url()))
    right += [_leases_box(story), _account_box(story), deposit_box(story, story.chain[-1], with_list=True)]
    return layout.page(req, 'leases', layout.two_columns(left, right), 'Zahlungen der Mieter',
                       join([tag('span', t('Zahlungen der Mieter'), cls='activePage'), Safe(' | '),
                             tag('a', t('Zum Mietvertrag'), href=f'/leases?id={lease_id}')]), status=status)


@route('GET', '/leases/payments')
def payments(req: Request):
    if not req.q('id'):
        return redirect('/leases')
    return _page(req, req.q_id())


@route('POST', '/leases/payments/book')
def book(req: Request):
    """Book the ticked payments as they were shown."""
    db, lease_id, ticked = req.db, req.f_id('lease'), req.f_ids('tx')
    leases.get(db, lease_id)
    seen = dict(entry.split(':', 1) for entry in req.f_all('seen') if ':' in entry)
    try:
        booked = suggest.book_planned(db, lease_id, {tx_id: seen.get(str(tx_id), '') for tx_id in ticked})
    except ValidationError as error:
        req.flash(error.message, 'error')
        req.query = parse_qs(urlsplit(req.back('/leases/payments')).query, keep_blank_values=True)
        return _page(req, lease_id, ticked, 400)
    said = t('1 Zahlung gebucht') if len(booked) == 1 else t('{count} Zahlungen gebucht').format(count=len(booked))
    req.flash(f"{said}, {t('zusammen')} {money.fmt(sum(tx['AmountCents'] for tx in booked))}.")
    left = suggest.plan(db, lease_id)[0]
    return redirect(req.back(f'/leases/payments?id={lease_id}') if left else f'/leases?id={lease_id}')
