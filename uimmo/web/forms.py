# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Form fields: one description for rendering, reading and checking.

A page lists its fields once (``Field(...)``). ``render`` draws them as rows of a form table,
``parse`` reads a submitted form into typed values and collects what is wrong, field by
field. Types:

``text``, ``textarea``   text, cut to ``max_length``
``password``             text that is never shown again and keeps its spaces
``int``                  whole number
``decimal``              number with a German comma (areas, meter readings) as float
``money``                amount in euros as integer cents (``money.parse``)
``tax``                  tax contained in the amount of the field ``of``, typed as an amount or a rate ("19 %")
``date``                 ISO date from a date input
``select``               one of ``choices`` (value, label)
``bool``                 checkbox, 1 or 0
``checks``               several of ``choices``; the value is a list. ``groups`` draws them in parts

Cross-field rules are not checked here; they belong to the domain modules.
"""
from dataclasses import dataclass

from .. import money
from ..i18n import t
from ..util import to_date
from .html import Safe, join, tag


@dataclass
class Field:
    name: str
    label: str
    kind: str = 'text'
    required: bool = False
    choices: list = None
    max_length: int = 200
    help: str = ''
    readonly: bool = False
    short: bool = False
    empty_label: str = '–'          # label of the empty option of a select; None for no empty option
    only_for: tuple = None          # (name of a select or of checks of the form, value or values): the row shows only
                                    # while one of them is chosen, see ``applies``
    groups: list = None             # of checks: [(heading, what it means, [(value, label), ...]), ...]
    sub: bool = False               # belongs to the field above it: its label is indented
    of: str = ''                    # of a tax: the name of the money field before it that contains it


def vat_field() -> Field:
    """The tax in a bill or a booking, behind their amount."""
    return Field('VatCents', 'MwSt', 'tax', of='AmountCents',
                 help='Darin enthaltene MwSt, als Betrag oder als Steuersatz (19 %). Die Jahresübersicht zeigt, was davon auf die eigene '
                      'Firma entfällt.')


def _wanted(field: Field) -> tuple:
    """The values of the other field that make this one show."""
    values = field.only_for[1]
    return (values,) if isinstance(values, str) else tuple(values)


def applies(field: Field, values: dict) -> bool:
    """Whether a field belongs to what is chosen in the one it depends on. A page that saves a form asks this too: what
    a hidden row holds is sent by the browser, but nobody has seen it."""
    if not field.only_for:
        return True
    chosen = (values or {}).get(field.only_for[0])
    return any(str(value or '') in _wanted(field) for value in (chosen if isinstance(chosen, (list, tuple)) else [chosen]))


def parse(fields: list, req, prefix: str = '') -> tuple:
    """``(values, errors)`` of a submitted form. ``errors`` maps field names to German sentences."""
    values, errors = {}, {}
    for field in fields:
        if field.readonly:
            continue
        raw = req.f(prefix + field.name)
        if field.kind == 'bool':
            values[field.name] = 1 if raw in ('1', 'on', 'true') else 0
            continue
        if field.kind == 'checks':
            allowed = {str(value) for value, _ in field.choices or []}
            values[field.name] = [v for v in req.f_all(prefix + field.name) if v in allowed]
            if field.required and not values[field.name]:
                errors[field.name] = t('Bitte mindestens einen Eintrag wählen.')
            continue
        if not raw:
            if field.required:
                errors[field.name] = t('Diese Angabe fehlt.')
            values[field.name] = '' if field.kind in ('text', 'textarea', 'password') or _is_code_select(field) else None
            continue
        try:
            if field.kind == 'password':
                values[field.name] = req.form.get(prefix + field.name, [''])[-1]      # keeps its spaces
            elif field.kind in ('text', 'textarea'):
                if len(raw) > field.max_length:
                    raise ValueError(f'Höchstens {field.max_length} Zeichen.')
                values[field.name] = raw.replace('\r\n', '\n') if field.kind == 'textarea' else ' '.join(raw.split())
            elif field.kind == 'int':
                if not raw.lstrip('-').isascii() or not raw.lstrip('-').isdigit() or len(raw) > 12:
                    raise ValueError('Bitte eine ganze Zahl angeben.')
                values[field.name] = int(raw)
            elif field.kind == 'decimal':
                values[field.name] = _decimal(raw)
            elif field.kind == 'money':
                try:
                    values[field.name] = money.parse(raw)
                except ValueError:
                    raise ValueError('Bitte einen Betrag angeben, zum Beispiel 1.234,56.') from None
            elif field.kind == 'tax':
                try:
                    values[field.name] = money.parse_tax(raw, values.get(field.of))
                except ValueError:
                    raise ValueError('Bitte einen Betrag oder den Steuersatz angeben, zum Beispiel 19 %.') from None
            elif field.kind == 'date':
                if to_date(raw) is None:
                    raise ValueError('Bitte ein gültiges Datum angeben.')
                values[field.name] = raw
            elif field.kind == 'select':
                match = next((value for value, _ in field.choices or [] if str(value) == raw), None)
                if match is None:
                    raise ValueError('Bitte einen Eintrag der Liste wählen.')
                values[field.name] = match
            else:
                raise ValueError('Unbekannte Feldart.')
        except ValueError as error:
            errors[field.name] = t(str(error))
            values[field.name] = None
    return values, errors


def _is_code_select(field: Field) -> bool:
    """A select box over codes ("Herr", "tenant") and not over records: left empty it is the
    empty text, as the columns behind it are declared, and not NULL."""
    return field.kind == 'select' and bool(field.choices) and all(isinstance(value, str) for value, _ in field.choices)


def _decimal(raw: str) -> float:
    text = raw.replace(' ', '')
    if ',' in text:
        text = text.replace('.', '').replace(',', '.')
    try:
        number = float(text)
    except ValueError:
        raise ValueError('Bitte eine Zahl angeben, zum Beispiel 62,5.') from None
    if number != number or abs(number) > 1e12:
        raise ValueError('Bitte eine Zahl angeben, zum Beispiel 62,5.')
    return number


def decimal_text(value) -> str:
    """A float as it stands in a decimal field: German comma, no trailing zeros."""
    if value is None or value == '':
        return ''
    text = f'{float(value):.4f}'.rstrip('0').rstrip('.')
    return text.replace('.', ',')


def display(field: Field, value) -> str:
    """The text a field shows for a stored value."""
    if value is None:
        return ''
    if field.kind in ('money', 'tax'):
        return money.form_value(value) if isinstance(value, int) else str(value)
    if field.kind == 'decimal':
        return decimal_text(value)
    return str(value)


def control(field: Field, value, prefix: str = '', error: bool = False) -> Safe:
    """The input element of a field. Its label stands in the cell beside it; the element carries it as its name, for whoever
    does not see the table: a screen reader, or a program that fills in the form."""
    name, called = prefix + field.name, t(field.label)
    if field.kind == 'textarea':
        return tag('textarea', value or '', name=name, rows=3, maxlength=field.max_length, readonly=field.readonly, aria_label=called)
    if field.kind == 'bool':
        return tag('input', type='checkbox', name=name, value='1', checked=bool(value), disabled=field.readonly, aria_label=called)
    if field.kind == 'select':
        options = [] if field.empty_label is None else [tag('option', t(field.empty_label), value='')]
        for option_value, label in field.choices or []:
            options.append(tag('option', label, value=option_value,
                               selected=value is not None and str(option_value) == str(value)))
        return tag('select', options, name=name, disabled=field.readonly, required=field.required, aria_label=called)
    if field.kind == 'checks':
        chosen = {str(v) for v in (value or [])}

        def boxes(choices):
            return tag('div', [tag('label', tag('input', type='checkbox', name=name, value=option_value,
                                                checked=str(option_value) in chosen), ' ', label)
                               for option_value, label in choices or []], cls='checkList')
        if not field.groups:
            return boxes(field.choices)
        return tag('div', [tag('fieldset', tag('legend', t(heading)), tag('small', t(meaning)), boxes(choices))
                           for heading, meaning, choices in field.groups], cls='checkGroups')
    kind = {'date': 'date', 'int': 'number', 'password': 'password'}.get(field.kind, 'text')
    return tag('input', type=kind, name=name, value='' if kind == 'password' else display(field, value),
               readonly=field.readonly,
               required=field.required and field.kind != 'money', maxlength=field.max_length if kind == 'text' else None,
               cls='short' if field.short or field.kind in ('date', 'int', 'money', 'tax', 'decimal') else None,
               inputmode='decimal' if field.kind in ('money', 'decimal') else None,
               autocomplete='off', aria_label=called)


def render(fields: list, values: dict, errors: dict = None, prefix: str = '', below: dict = None) -> Safe:
    """The fields as rows of a form table (label left, input right, error and help below). ``below``:
    what else to say under a field, by its name."""
    errors, below = errors or {}, below or {}
    rows = []
    for field in fields:
        value = values.get(field.name) if values else None
        cell = [control(field, value, prefix, field.name in errors)]
        if field.name in errors:
            cell.append(tag('span', errors[field.name], cls='fieldError'))
        cell.append(below.get(field.name))
        if field.help:
            cell.append(tag('small', t(field.help)))
        label = t(field.label) + (' *' if field.required else '')
        # the script shows and hides the row when the choice changes; the server never trusts that
        only = f"{prefix}{field.only_for[0]}={','.join(_wanted(field))}" if field.only_for else None
        rows.append(tag('tr', tag('td', label), tag('td', cell), data_only_for=only, hidden=not applies(field, values),
                        cls='sub' if field.sub else None))
    return tag('table', rows, cls='form-table')


def first_error(errors: dict, fields: list) -> str:
    """One sentence naming the first field that is wrong, for the message bar."""
    for field in fields:
        if field.name in errors:
            return f'{t(field.label)}: {errors[field.name]}'
    return next(iter(errors.values()), '')


def hidden(**values) -> Safe:
    return join([tag('input', type='hidden', name=name, value=value) for name, value in values.items()
                 if value is not None])
