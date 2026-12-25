# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Page *Buchungen → Jahresübersicht*: what an object brought in and cost, split by its uses (:mod:`uimmo.usage`)."""
from .. import leases, money, properties, usage
from ..billing import letter
from ..choices import USES
from ..i18n import t
from ..util import fmt_date
from . import layout, pages_transactions
from .html import Safe, join, tag
from .http import Request, route

EVER = ('0000-01-01', '9999-12-31')
BECAUSE = {'danach': 'danach {use}', 'davor': 'davor {use}', 'nie': 'bisher nie belegt'}


def _amount(cents) -> tuple:
    return (tag('span', money.fmt(cents), cls='errorColor' if cents < 0 else None) if cents else '', 'num')


def _split_by(row: dict, property_id: int) -> object:
    """What a cost type was split by; the key leads to where it is chosen."""
    if not row['key']:
        return t('direkt')
    key = tag('a', letter.key_label(*row['key']).replace(' (m²)', ''), href=f'/masterdata/keys?property={property_id}')
    return join([key, f", {t('teils direkt')}"]) if row['direct'] else key


def _uses_box(req: Request, found: dict, period, basis: str) -> Safe:
    top, uses = found['top'], usage.uses_of(found)
    with_tax = 'business' in uses

    def line(name, how, total, by_use: dict, tax, cls: str = '') -> Safe:
        return layout.row([name, how, _amount(total), *(_amount(by_use.get(use, 0)) for use in uses),
                           *([_amount(tax)] if with_tax else [])], cls=cls)

    lines = []
    for kind, label in (('income', 'Einnahmen'), ('expense', 'Ausgaben')):
        for row in found['rows']:
            if row['Kind'] == kind:
                journal = f"/transactions/journal?property={top['ID']}&cost_type={row['ID']}&basis={basis}"
                lines.append(line(tag('a', row['Name'], href=journal), _split_by(row, top['ID']), row['total'], row['by_use'],
                                  row['vat'].get('business', 0)))
        if found[kind]:
            lines.append(line(t(label), '', found[f'{kind}_total'], found[kind], found['vat'].get('business', 0) if kind == 'expense' else 0, 'sum'))
    if found['income'] and found['expense']:
        left = {use: found['income'].get(use, 0) + found['expense'].get(use, 0) for use in uses}
        lines.append(line(t('Überschuss'), '', sum(left.values()), left, 0, 'sum'))
    notes = [tag('p', note, cls='warnColor') for note in found['notes']]
    if found['house_income']:
        notes.append(tag('p', t('Einnahmen am ganzen Objekt ohne Mietvertrag zählen als vermietet:'), ' ', money.fmt(found['house_income']),
                         cls='warnColor'))
    notes += [tag('p', tag('a', leases.who(lease), href=f"/leases?id={lease['ID']}"), ': ',
                  t('Der Mietvertrag hängt am ganzen Objekt und nicht an einer Einheit. Kosten des Hauses werden ohne ihn aufgeteilt.'), ' ',
                  tag('a', t('Einheit zuordnen'), href=f"/properties?id={top['ID']}#without-unit"), cls='warnColor') for lease in found['without_unit']]
    hints = [t('Kosten einer Einheit zählen ganz zu ihrer Nutzung. Kosten am ganzen Haus gehen nach dem Schlüssel ihrer Kostenart auf alle '
               'Einheiten. Maßgeblich ist die Nutzung in der Zeit, für die gezahlt wurde, ohne Zeitraum am Tag der Zahlung.'),
             t('Kaution, Tilgung und Umbuchungen zählen nicht mit.')]
    if with_tax:
        hints.append(t('MwSt steht hier nur, soweit sie an den Buchungen eingetragen ist.'))
    return layout.box(tag('h2', properties.label(top)), layout.hint(layout.period_text(period)),
                      layout.table(['Kostenart', 'Aufgeteilt nach', ('Gesamt', 'num'), *((USES[use], 'num') for use in uses),
                                    *([('darin MwSt (Firma)', 'num')] if with_tax else [])], lines, cls='plainTable',
                                   empty='Im gewählten Zeitraum ist nichts gebucht.'),
                      notes, [layout.hint(hint) for hint in hints], id='uses')


def _occupied_box(found: dict):
    lines = []
    for row in found['occupied']:
        use = t(USES[row['use']])
        why = '' if row['lease'] else ' (' + t(BECAUSE[row['because']]).format(use=use) + ')'
        lines.append(layout.row([
            tag('a', row['unit'], href=f"/properties?id={row['unit_id']}"),
            tag('a', row['who'], href=f"/leases?id={row['lease']}") if row['lease'] else t('Leerstand'),
            (f"{fmt_date(row['first'])} – {fmt_date(row['last'])}", 'nowrap'),
            t('zählt als') + f' {use}{why}' if not row['lease'] else use], cls='' if row['lease'] else 'inactive'))
    if not lines:
        return None
    return layout.box(layout.table(['Einheit', 'Nutzer', 'Zeitraum', 'Nutzung'], lines, cls='plainTable'),
                      layout.hint(t('Ob du eine Einheit privat oder mit der eigenen Firma nutzt, steht am Eintrag unter „Mietverträge“ '
                                    '(Eigennutzung). Leerstand zählt zu dem, was danach kommt, sonst zu dem, was davor war.')),
                      title='Nutzung der Einheiten')


def _all_box(req: Request, period, by_date: bool) -> Safe:
    """Every object in one line, and what is booked to none."""
    db, known = req.db, leases.list_all(req.db)
    found = [usage.overview(db, value, period, by_date, known) for value, _ in properties.options(db, tops_only=True)]
    uses = [use for use in USES if any(use in usage.uses_of(one) for one in found)] or ['let']
    lines = [layout.row([tag('a', properties.label(one['top']), href=f"/transactions/year?property={one['top']['ID']}"),
                         _amount(one['income_total']), _amount(one['expense_total']),
                         *(_amount(one['expense'].get(use, 0)) for use in uses)]) for one in found]
    day = 'BookingDate' if by_date else 'COALESCE(PeriodFrom, BookingDate)'
    nowhere = {row['Kind']: row['Cents'] for row in db.q(
        'SELECT c.Kind, SUM(b.AmountCents) AS Cents FROM Bookings b JOIN CostTypes c ON c.ID = b.CostTypeID '
        f"WHERE b.PropertyID IS NULL AND c.Kind <> 'neutral' AND {day} BETWEEN ? AND ? GROUP BY c.Kind", period or EVER)}
    if nowhere:
        lines.append(layout.row([t('ohne Objekt'), _amount(nowhere.get('income', 0)), _amount(nowhere.get('expense', 0)), *('' for _ in uses)],
                                cls='row-open'))
    return layout.box(layout.hint(layout.period_text(period)),
                      layout.table(['Objekt', ('Einnahmen', 'num'), ('Ausgaben', 'num'), *((f"{t('davon')} {t(USES[use])}", 'num') for use in uses)],
                                   lines, cls='plainTable', empty='Noch keine Objekte.'),
                      layout.hint(t('Was an keinem Objekt gebucht ist, lässt sich keiner Nutzung zuordnen.')) if nowhere else None,
                      title='Einnahmen und Ausgaben je Objekt')


@route('GET', '/transactions/year')
def page(req: Request):
    period, selected = req.period(), req.property_filter()
    basis = req.choice('basis', ('date', 'period'), 'date')
    if selected:
        found = usage.overview(req.db, selected, period, basis == 'date')
        boxes = [_uses_box(req, found, period, basis), _occupied_box(found)]
    else:
        boxes = [_all_box(req, period, basis == 'date')]
    filters = join([
        layout.property_select(req),
        tag('a', t('nach Buchungsdatum'), href=req.url(basis='date'), cls='pill active' if basis == 'date' else 'pill'),
        tag('a', t('nach Leistungszeitraum'), href=req.url(basis='period'), cls='pill active' if basis == 'period' else 'pill')])
    return layout.page(req, 'transactions', tag('div', boxes, cls='grid1Col gridMain'), 'Jahresübersicht',
                       pages_transactions.menu2(req, 'year', filters), period=True)
