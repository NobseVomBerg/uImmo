# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Building HTML so that forgetting to escape is not possible.

``tag('td', value)`` escapes ``value``; only strings of the type :class:`Safe` - which this
module creates - go into the page unchanged. Page code never concatenates HTML by hand, so a
value from the database or from a request cannot become markup.

    tag('a', 'Text', href='/x?id=1', cls='pill')      ->  <a href="/x?id=1" class="pill">Text</a>
    tag('input', type='checkbox', checked=True)       ->  <input type="checkbox" checked>

Keyword names: ``cls`` is ``class``, a trailing underscore is dropped (``for_``), and an
underscore inside becomes a hyphen (``data_post`` is ``data-post``). ``None`` and ``False``
leave an attribute out.
"""
import html as _html
import json

VOID = frozenset({'input', 'br', 'img', 'meta', 'link', 'hr', 'col'})


class Safe(str):
    """Text that is already HTML."""
    __slots__ = ()

    def __add__(self, other):
        return Safe(str.__add__(self, esc(other)))

    def __radd__(self, other):
        return Safe(str.__add__(esc(other), self))


def esc(value) -> Safe:
    if isinstance(value, Safe):
        return value
    if value is None:
        return Safe('')
    return Safe(_html.escape(str(value), quote=True))


def join(parts, separator='') -> Safe:
    return Safe(esc(separator).join(esc(part) for part in _flatten(parts)))


def _flatten(parts):
    for part in parts:
        if part is None or part is False:
            continue
        if isinstance(part, (list, tuple)) or hasattr(part, '__next__'):
            yield from _flatten(part)
        else:
            yield part


def _attribute_name(name: str) -> str:
    if name == 'cls':
        return 'class'
    return name.rstrip('_').replace('_', '-')


def tag(element: str, /, *children, **attributes) -> Safe:
    parts = ['<', element]
    for key, value in attributes.items():
        if value is None or value is False:
            continue
        parts.append(' ' + _attribute_name(key))
        if value is not True:
            # an f-string, not "+": adding to a Safe escapes the other side, quotes included
            parts.append(f'="{esc(value)}"')
    parts.append('>')
    if element in VOID:
        return Safe(''.join(parts))
    parts.extend(esc(child) for child in _flatten(children))
    parts.append(f'</{element}>')
    return Safe(''.join(parts))


def json_attr(value) -> str:
    """JSON for a ``data-`` attribute. ``tag`` escapes it like any other attribute value."""
    return json.dumps(value, ensure_ascii=False)


NBSP = Safe('&nbsp;')
