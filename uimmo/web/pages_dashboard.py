# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Page *Übersicht*: what needs attention, and the figures of the chosen period."""
import datetime

from .. import banking, files, lease_dates, leases, money, properties, receipts
from ..billing import settlement
from ..choices import COST_GROUPS
from ..i18n import t
from . import layout
from .html import tag
from .http import Request, route


def _todo_box(req: Request) -> object:
    db = req.db
    open_tx = db.val("SELECT COUNT(*) FROM BankTransactions WHERE Status = 'open'")
    contracts = receipts.lease_documents(db)
    # a contract without its lease is named by that, not a second time as a paper to confirm
    unread = db.val("SELECT COUNT(*) FROM Documents WHERE Status IN ('new', 'read')") \
        - sum(doc['Status'] != 'confirmed' for doc in contracts)
    loose = db.val(f'SELECT COUNT(*) FROM Documents d WHERE {files.UNPAID}')
    rows = [
        (open_tx, 'offene Kontobewegungen', '/transactions?status=open&year=all'),
        (unread, 'Dokumente warten auf Bestätigung', '/documents?status=read&year=all'),
        (loose, 'Rechnungen ohne Kontobewegung', '/documents?status=unbooked&year=all'),
        (len(contracts), 'Mietverträge hochgeladen, aber noch nicht angelegt', '/leases'),
    ]
    odd = len(lease_dates.questions(db))
    if odd:
        rows.append((odd, 'Mietverträge mit einem fraglichen Datum', '/leases?year=all'))
    lines = [layout.row([(tag('span', str(count), cls='kpi'), 'num'), tag('a', t(label), href=href)],
                        cls='row-open' if count else 'row-ok') for count, label, href in rows]
    return layout.box(layout.table(['', ''], lines, cls='plainTable'), title='Zu erledigen')


def _arrears_box(req: Request) -> object:
    today = datetime.date.today().isoformat()
    lines = [layout.row([tag('a', lease['Abbreviation'], href=f"/leases?id={lease['ID']}"), lease['Tenants'],
                         (tag('span', money.fmt(lease['MissingCents']), cls='errorColor'), 'num')])
             for lease in leases.arrears(req.db, today)[:10]]
    return layout.box(layout.table(['Einheit', 'Mieter', ('fehlt', 'num')], lines, cls='plainTable',
                                   empty='Keine Rückstände im laufenden Jahr.'),
                      layout.hint(t('Soll laut Mietvertrag gegen gebuchte Zahlungen, laufendes Jahr bis zu diesem Monat.')),
                      title='Mietrückstände')


def _figures_box(req: Request, period, scope) -> object:
    totals = banking.totals_by_cost_type(req.db, period or ('0000-01-01', '9999-12-31'), scope)
    groups, income, expense = {}, 0, 0
    for row in totals:
        if row['Kind'] == 'neutral':
            continue
        groups[row['CostGroup']] = groups.get(row['CostGroup'], 0) + row['TotalCents']
        if row['Kind'] == 'income':
            income += row['TotalCents']
        else:
            expense += row['TotalCents']
    lines = [layout.row([COST_GROUPS.get(group, group), (money.fmt(cents), 'num')]) for group, cents in groups.items()]
    if lines:
        lines += [layout.row([t('Einnahmen'), (money.fmt(income), 'num')], cls='sum'),
                  layout.row([t('Ausgaben'), (money.fmt(expense), 'num')], cls='sum'),
                  layout.row([t('Überschuss'), (money.fmt(income + expense), 'num')], cls='sum')]
    return layout.box(layout.table(['Gruppe', ('Summe', 'num')], lines, cls='plainTable',
                                   empty='Im gewählten Zeitraum ist nichts gebucht.'),
                      layout.hint(f"{t('Gebuchte Beträge nach Leistungszeitraum')}: {layout.period_text(period)}. "
                                  + t('Kaution, Tilgung und Umbuchungen zählen nicht mit.')),
                      layout.link_button('Journal', '/transactions/journal', 'gray', small=True),
                      title='Einnahmen und Ausgaben')


def _settlements_box(req: Request) -> object:
    db = req.db
    year = datetime.date.today().year - 1
    existing = {(s['PropertyID'], s['PeriodFrom'][:4]): s for s in settlement.list_all(db)}
    lines = []
    for prop in properties.tree(db, active_only=True):
        if prop['Depth']:
            continue
        found = existing.get((prop['ID'], str(year)))
        if found:
            state = tag('a', t('abgeschlossen') if found['Status'] == 'final' else t('Entwurf'),
                        href=f"/settlements?id={found['ID']}")
        else:
            state = tag('a', t('anlegen'), href=f"/settlements?new=1&property={prop['ID']}&year={year}")
        lines.append(layout.row([prop['Abbreviation'], state], cls='row-ok' if found and found['Status'] == 'final'
                                else 'row-open'))
    return layout.box(layout.table(['Objekt', f"{t('Nebenkostenabrechnung')} {year}"], lines, cls='plainTable',
                                   empty='Noch keine Objekte.'), title='Abrechnungen')


def _first_steps() -> object:
    steps = [('/properties?new=1', 'Objekt anlegen, bei Mehrfamilienhäusern danach die Einheiten'),
             ('/contacts?new=1', 'Mieter, Eigentümer und Dienstleister als Kontakte anlegen'),
             ('/leases?new=1', 'Mietverträge hochladen oder mit Miete und Vorauszahlungen eintragen'),
             ('/accounts?new=1', 'Bankkonto mit IBAN anlegen'),
             ('/transactions/import', 'Kontoauszug importieren und die Vorschläge durchgehen'),
             ('/documents', 'Dokumente hochladen und zuordnen'),
             ('/settlements?new=1', 'Nebenkostenabrechnung erstellen')]
    return layout.box(tag('ol', [tag('li', tag('a', t(text), href=href)) for href, text in steps]), title='Erste Schritte')


@route('GET', '/')
def dashboard(req: Request):
    db = req.db
    period = req.period()
    selected = req.property_filter()
    scope = properties.scope_ids(db, selected) if selected else None
    counts = [
        (db.val('SELECT COUNT(*) FROM Properties WHERE ParentID IS NULL'), 'Objekte', '/properties'),
        (db.val('SELECT COUNT(*) FROM Properties WHERE ParentID IS NOT NULL'), 'Einheiten', '/properties?kind=units'),
        (len([lease for lease in leases.list_all(db, active_on=datetime.date.today().isoformat())
              if not lease['IsOwnUse']]), 'laufende Mietverträge', '/leases'),
        (db.val('SELECT COUNT(*) FROM Contacts'), 'Kontakte', '/contacts'),
        (db.val('SELECT COUNT(*) FROM Documents'), 'Dokumente', '/documents?year=all'),
    ]
    strip = layout.box(tag('div', [tag('div', tag('div', str(count), cls='kpi'), tag('a', t(label), href=href))
                                   for count, label, href in counts], cls='kpiStrip'), title=req.client['Name'])
    left = [strip, _figures_box(req, period, scope), _settlements_box(req)]
    right = [_todo_box(req), _arrears_box(req)]
    if not counts[0][0]:
        right.insert(0, _first_steps())
    return layout.page(req, 'dashboard', layout.two_columns(left, right, even=True), 'Übersicht',
                       layout.property_select(req), period=True)
