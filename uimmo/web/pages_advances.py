# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""The box *Neue Vorauszahlungen* on the page of a statement.

As long as the statement is a draft it says what the letters are to say: for each tenant who stays a box to tick, and a field for
each advance they pay. What is worked out for it, and why a box is ticked, is in :mod:`uimmo.billing.advances`. Afterwards it shows
what stands in the letters and in the leases.

The fields belong to the one form of the draft (``pages_settlements.STATEMENT``): whichever button of the page is pressed, nothing
that was typed gets lost. A proposal must not get into a letter that way. So the page sends along what it showed (``seen``), and what
nobody has touched stays a proposal until the button of the box is pressed. The Enter key presses the first button of a form in the
order of the page, wherever one types: here that is a hidden one that saves and nothing else.
"""
from .. import leases, money
from ..billing import advances
from ..errors import ValidationError
from ..i18n import t
from ..rent_changes import ADVANCES, HEATING, OPERATING, WHOLE
from ..util import fmt_date
from . import layout
from .html import Safe, tag
from .http import Request

TITLE = 'Neue Vorauszahlungen'
TAKE = 'In die Anschreiben übernehmen'
#: part -> (what its fields begin with, its name in the table)
PARTS = {OPERATING: ('operating', 'Betriebskosten'), HEATING: ('heating', 'Heizkosten')}


def _of_tenant(lease_id, unit: str, tenants: str) -> Safe:
    return tag('a', f'{unit} · {tenants}', href=f'/leases?id={lease_id}')


def _letters(count: int) -> str:
    return t('1 Anschreiben nennt eine neue Vorauszahlung') if count == 1 else \
        t('{count} Anschreiben nennen eine neue Vorauszahlung').format(count=count)


# ── a draft: what the letters are to say ─────────────────────────────────────

def state(computed: dict, advice: tuple, today: str) -> tuple:
    """``(sentence, css class)``: how far it is with the letters of a draft, for the box and for whoever is about to finish the
    statement. ``('', '')`` where there is nothing to say."""
    count, day = advances.letters(computed)
    proposed = 0 if computed['settlement']['NewAdvanceFrom'] else sum(1 for each in advice[0] if each.ticked)
    if proposed:
        return t('Für einen Mieter ist eine neue Vorauszahlung vorgeschlagen. Im Anschreiben steht sie noch nicht.') if proposed == 1 else \
            t('Für {count} Mieter ist eine neue Vorauszahlung vorgeschlagen. In den Anschreiben steht sie noch nicht.').format(count=proposed), 'warnColor'
    if count and day <= today:
        return f"{t('Die neue Vorauszahlung sollte ab')} {fmt_date(day)} {t('gelten. Der Tag ist vorbei: Bitte einen späteren Monat übernehmen.')}", 'warnColor'
    if count:
        return f"{_letters(count)} {t('ab')} {fmt_date(day)}. {t('Mit dem Abschließen steht sie auch im Mietvertrag.')}", 'successColor'
    return '', ''


def pointer(said: str, colour: str):
    """The :func:`state` beside the button that finishes the statement, with the way to the box."""
    return tag('p', said, ' ', tag('a', t('Ansehen'), href='#advances'), cls=colour) if said else None


def _said(found: advances.Outlook) -> list:
    """What is worth knowing, and what is worth a look first."""
    out = [tag('span', note, cls='quote') for note in found.notes]
    for doubt in found.doubts:
        link = [' ', tag('a', t('Ansehen'), href=f'/leases?id={found.lease_id}#changes')] if doubt == advances.OPEN_RENT else None
        out.append(tag('span', tag('span', doubt, cls='warnColor'), link, cls='quote'))
    return out


def _amounts(found: advances.Outlook) -> dict:
    """part -> cents as the page shows them: what is chosen or proposed, else what is agreed."""
    return {part: (found.chosen or found.proposed or {}).get(part, found.planned[part]) for part in found.parts}


def _seen(found: advances.Outlook) -> str:
    """What the page shows of a tenant: lease ID, whether they are ticked, whether the amounts are the proposed ones, the amounts."""
    shown = _amounts(found)
    return ':'.join([str(found.lease_id), 'x' if found.ticked else '', 'x' if shown == found.proposed else '',
                     *(money.form_value(shown[part]) if part in shown else '' for part in PARTS)])


def _rows(req: Request, found: advances.Outlook, form: str, typed: bool) -> list:
    """The rows of one tenant: their name with the box to tick and what is worth knowing, below it one for each advance that is
    agreed. ``form`` '': for who may only read."""
    lease_id, unit, tenants = found.lease_id, found.row['unit']['Abbreviation'], found.row['tenants']
    ticked = str(lease_id) in req.f_all('lease') if typed else found.ticked
    box = [layout.tick('lease', lease_id, f"{t('Neue Vorauszahlung im Anschreiben')}: {unit} · {tenants}", ticked, id=f'lease{lease_id}', form=form),
           tag('input', type='hidden', name='seen', value=_seen(found), form=form)] if form and found.parts else None
    out = [tag('tr', tag('td', box), tag('td', _of_tenant(lease_id, unit, tenants), _said(found), colspan=4), data_pick=0 if box else None)]
    for part, cents in _amounts(found).items():
        name, label = PARTS[part]
        field = f'{name}{lease_id}'
        new = (tag('input', name=field, value=req.f(field) if typed else money.form_value(cents), size=7, inputmode='decimal', autocomplete='off',
                   form=form, data_ticks=f'lease{lease_id}', aria_label=f"{t('Neue Vorauszahlung')} {t(label)}: {unit} · {tenants}"), 'colAmount') \
            if form else (money.fmt(cents) if found.ticked else '–', 'num')
        out.append(layout.row(['', t(label), (money.fmt(found.costs[part]), 'num'), (money.fmt(found.before[part]), 'num'), new]))
    return out


def draft_box(req: Request, computed: dict, advice: tuple, today: str, form: str, typed: bool = False):
    """``advice``: of ``advances.advise``. ``form``: the ID of the form of the draft. ``typed``: that was refused and is shown as it was
    typed. None where no tenant has an advance."""
    (found, reasons), current = advice, computed['settlement']
    if not any(each.parts for each in found):
        return None
    form = form if layout.need_write(req) else ''
    said, colour = state(computed, advice, today)
    if current['NewAdvanceFrom'] and not said:
        said, colour = t('Kein Anschreiben nennt eine neue Vorauszahlung.'), 'hint'
    stands = tag('p', said, cls=colour) if said and not typed else None
    against = [tag('p', f"{reason} {t('Angekreuzt ist deshalb nichts.')}", cls='warnColor') for reason in reasons] if not current['NewAdvanceFrom'] else None
    table = layout.table([layout.tick_all(form) if form else '', 'Vorauszahlung', ('Kosten', 'num'), ('bisher', 'num'), ('neu', 'num')],
                         [row for each in found for row in _rows(req, each, form, typed)], cls='plainTable splitTable')
    if not form:
        return layout.box(against, table, stands, title=TITLE, id='advances')
    first = found[0].day
    offered = sorted({*advances.days(today), first})
    chosen = req.f('from') if typed and req.f('from') in offered else first
    day = tag('label', t('Gilt ab'), ' ', tag('select', [tag('option', fmt_date(each), value=each, selected=each == chosen) for each in offered],
                                              name='from', form=form, aria_label=t('Neue Vorauszahlungen gelten ab')))
    return layout.box(
        tag('button', t('Speichern'), type='submit', form=form, hidden=True), tag('input', type='hidden', name='seen_from', value=first, form=form),
        layout.hint(t('„Kosten“ ist, was diese Abrechnung im Monat ausmacht, „neu“ dasselbe in vollen Euro. Ändern sich die Kosten noch, '
                      'ändert es sich mit; ein selbst eingetragener Betrag bleibt.')),
        against, table, tag('div', day, layout.button(TAKE, small=True, name='do', value='advances', form=form), cls='rowWithObjects'), stands,
        title=TITLE, id='advances', attention=not current['NewAdvanceFrom'] and any(each.ticked for each in found))


def _as_seen(req: Request) -> dict:
    """``{lease ID: (ticked, as proposed, {field: text})}``: what the page showed, as it sent it along."""
    out = {}
    for text in req.f_all('seen'):
        lease_id, ticked, proposed, *amounts = (text.split(':') + [''] * 5)[:3 + len(PARTS)]
        out[lease_id] = bool(ticked), bool(proposed), {f'{name}{lease_id}': amount for (name, _), amount in zip(PARTS.values(), amounts) if amount}
    return out


def is_changed(req: Request) -> bool:
    """Whether the user did more in the box than look at it. An amount counts where the box is ticked."""
    seen, ticked = _as_seen(req), set(req.f_all('lease'))
    return (req.f('from') != req.f('seen_from') or ticked != {lease_id for lease_id, (was_ticked, _, _) in seen.items() if was_ticked}
            or any(req.f(field) != text for lease_id in ticked for field, text in seen[lease_id][2].items()))


def read_form(req: Request) -> tuple:
    """``(day, {lease ID: {part: cents} or None})``: what the user wants. None for whom the amounts were left as proposed: what is
    proposed for another day, and with other costs, may be something else."""
    seen, wanted = _as_seen(req), {}
    for lease_id in req.f_ids('lease'):
        _, proposed, shown = seen.get(str(lease_id), (False, False, {}))
        if proposed and all(req.f(field) == text for field, text in shown.items()):
            wanted[lease_id] = None
            continue
        wanted[lease_id] = {}
        for part, (name, _) in PARTS.items():
            field, raw = f'{name}{lease_id}', req.f(f'{name}{lease_id}')
            if not raw and field not in shown:
                continue
            try:
                wanted[lease_id][part] = money.parse(raw) if raw else 0
            except ValueError:
                raise ValidationError(f"{leases.tenant_names(req.db, lease_id)}: „{raw}“ {t('ist kein Betrag. Bitte zum Beispiel 125,00 eintragen.')}") from None
    return req.f('from'), wanted


def stored(count: int, day: str) -> str:
    """The message after it was stored."""
    return f"{_letters(count)} {t('ab')} {fmt_date(day)}." if count else t('Kein Anschreiben nennt eine neue Vorauszahlung.')


# ── afterwards ───────────────────────────────────────────────────────────────

def final_box(req: Request, settlement: dict):
    """What the letters of a finished statement said about the advance. None if they said nothing."""
    changes, day = advances.entered(settlement), settlement['NewAdvanceFrom']
    if not changes:
        return None
    rows = []
    for change in changes:
        before, after = change['before'], change['after']
        now = leases.term_at(req.db, change['lease'], day)
        changed = now is not None and any(now[part] != after[part] for part in ADVANCES)
        rows.append(layout.row([
            [_of_tenant(change['lease'], change['unit'], change['tenants']),
             tag('span', tag('span', t('Im Mietvertrag steht inzwischen eine andere Vorauszahlung.'), cls='warnColor'), cls='quote') if changed else None],
            (money.fmt(sum(before[part] for part in ADVANCES)), 'num'), (tag('b', money.fmt(sum(after[part] for part in ADVANCES))), 'num'),
            (money.fmt(sum(after[name] for name in WHOLE)), 'num')]))
    return layout.box(
        layout.hint(f"{t('So steht es in den Anschreiben und als Miethöhe in den Mietverträgen, ab')} {fmt_date(day)}."),
        layout.table(['Mieter', ('bisher', 'num'), ('neu', 'num'), ('Miete gesamt', 'num')], rows, cls='plainTable'), title=TITLE, id='advances')


def before_opening(settlement: dict, today: str) -> str:
    """What the question before opening a finished statement again says about the rents that came with it."""
    if not advances.entered(settlement):
        return ''
    return t('Die neuen Vorauszahlungen werden aus den Mietverträgen wieder entfernt.') if settlement['NewAdvanceFrom'] > today else \
        t('Die neuen Vorauszahlungen gelten schon und bleiben im Mietvertrag.')


def taken_back(done: dict) -> str:
    """What the message of opening a statement again says about its rents (``advances.take_back``)."""
    if done['holds']:
        return t('Die neuen Vorauszahlungen gelten schon und bleiben im Mietvertrag.')
    said = []
    if done['taken']:
        said.append(t('Die neue Vorauszahlung ist aus dem Mietvertrag wieder entfernt.') if done['taken'] == 1 else
                    t('Die {count} neuen Vorauszahlungen sind aus den Mietverträgen wieder entfernt.').format(count=done['taken']))
    if done['kept']:
        said.append(t('Eine Miethöhe wurde inzwischen von Hand geändert und bleibt stehen.') if done['kept'] == 1 else
                    t('{count} Miethöhen wurden inzwischen von Hand geändert und bleiben stehen.').format(count=done['kept']))
    return ' '.join(said)
