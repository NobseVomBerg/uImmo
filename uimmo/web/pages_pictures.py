# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Page *Bilder*: all pictures of the client, their properties and links."""
from .. import files
from ..choices import PICTURE_TYPES
from ..errors import NotFound, ValidationError
from ..i18n import t
from ..util import fmt_date, matching
from . import blocks, forms, layout
from .html import join, tag
from .http import MAX_UPLOAD_BYTES, Request, json, redirect, route

FIELDS = [
    forms.Field('PictureType', 'Bildtyp', 'select', True, list(PICTURE_TYPES.items()), empty_label=None),
    forms.Field('PictureDate', 'Datum', 'date', True),
    forms.Field('Description', 'Beschreibung', 'textarea', max_length=500),
]


def _rows(req: Request) -> list:
    kind = req.choice('type', {''} | set(PICTURE_TYPES))
    rows = [dict(r) for r in req.db.q('SELECT * FROM Pictures ORDER BY PictureDate DESC, ID DESC')]
    if kind:
        rows = [r for r in rows if r['PictureType'] == kind]
    if req.q('search'):
        rows = matching(rows, req.q('search'), lambda r: f"{r['FileName']} {r['OriginalName']} {r['Description']}")
    return rows


def _menu2(req: Request):
    kind = req.choice('type', {''} | set(PICTURE_TYPES))
    pills = [tag('a', t('alle'), href=req.url(type='', id=None), cls='pill' if kind else 'pill active')]
    pills += [tag('a', t(label), href=req.url(type=key, id=None), cls='pill active' if key == kind else 'pill')
              for key, label in PICTURE_TYPES.items()]
    return join([pills, layout.search_box(req)])


def _page(req: Request, selected=None, values=None, errors=None, status: int = 200):
    db = req.db
    order = layout.Sorting(req, {
        'Typ': lambda p: PICTURE_TYPES.get(p['PictureType'], ''), 'Datum': (lambda p: p['PictureDate'], True),
        'Dateiname': lambda p: p['FileName'], 'Beschreibung': lambda p: p['Description']}, '-Datum')
    lines = []
    for picture in order.apply(_rows(req)):
        actions = [layout.edit_icon(req.url(id=picture['ID']))]
        lines.append(layout.row([blocks.thumb(picture, 'all'), PICTURE_TYPES.get(picture['PictureType'], ''),
                                 (fmt_date(picture['PictureDate']), 'nowrap'), picture['FileName'],
                                 picture['Description'][:80], join(actions)],
                                req.url(id=picture['ID']), picture['ID'] == selected))
    left = layout.table(['', 'Typ', 'Datum', 'Dateiname', 'Beschreibung', ''], lines, cls='listTable compact',
                        empty='Noch keine Bilder.', sorting=order)
    right = []
    if layout.need_write(req):
        right.append(layout.box(blocks.dropzone('/pictures/upload', {'back': '/pictures'},
                                                'Bilder hierher ziehen oder klicken', 'image/*'),
                                title='Neue Bilder'))
    picture = db.get('Pictures', selected) if selected else None
    if picture:
        back = req.url()
        if values is None:
            values = dict(picture)
        buttons = [layout.link_button('Herunterladen', blocks.picture_url(picture['ID']) + '&dl=1', 'gray', small=True)]
        if layout.need_write(req):
            links = files.describe_links(db, 'Pictures', picture['ID'])
            question = t('Dieses Bild löschen?') + ('\n' + t('Es ist verknüpft mit: ') + links if links else '')
            buttons = [layout.button('Speichern'),
                       layout.button('Löschen', 'red', formaction='/pictures/delete', formnovalidate=True,
                                     data_confirm=question)] + buttons
        size = f"{picture['Width']} × {picture['Height']} px" if picture['Width'] else ''
        form = tag('form', forms.hidden(id=picture['ID'], back=back), tag('h2', picture['FileName']),
                   tag('div', buttons, cls='rowWithObjects'),
                   tag('img', src=blocks.picture_url(picture['ID'], 'm'), alt=picture['Description'], cls='preview',
                       data_lightbox='one', data_full=blocks.picture_url(picture['ID'])),
                   layout.hint(f"{t('Original')}: {picture['OriginalName']} {size}"),
                   forms.render(FIELDS, values, errors), method='post', action='/pictures/save')
        right += [layout.box(form), blocks.links(req, 'Pictures', picture['ID'], back)]
    return layout.page(req, 'pictures', layout.two_columns(left, right), 'Bilder', _menu2(req), status=status)


@route('GET', '/pictures')
def page(req: Request):
    selected = req.q_id()
    if selected and req.db.get('Pictures', selected) is None:
        selected = None
    return _page(req, selected)


@route('POST', '/pictures/upload', max_body=MAX_UPLOAD_BYTES)
def upload(req: Request):
    link_type, link_id = req.f('link_type'), req.f_id('link_id')
    links = [(link_type, link_id)] if link_type and link_id else []
    stored, known, problems, last = 0, 0, [], None
    for part in req.files:
        try:
            last, is_new = files.store(req.db, 'Pictures', part.filename, part.content, links)
        except ValidationError as error:
            problems.append(f'{part.filename}: {error.message}')
            continue
        stored += is_new
        known += not is_new
    if not req.files:
        problems.append(t('Es kam keine Datei an.'))
    req.flash(f"{stored} {t('Bilder abgelegt')}." + (f" {known} {t('waren schon vorhanden')}." if known else '')
              + (' ' + ' '.join(problems) if problems else ''), 'warn' if problems else 'success')
    target = req.back('/pictures')
    if target == '/pictures' and last:
        target = f'/pictures?id={last}'
    return json({'redirect': target}) if req.wants_json() else redirect(target)


@route('POST', '/pictures/save')
def save(req: Request):
    picture_id = req.f_id()
    if req.db.get('Pictures', picture_id) is None:
        raise NotFound('picture')
    values, errors = forms.parse(FIELDS, req)
    if errors:
        req.flash(forms.first_error(errors, FIELDS), 'error')
        return _page(req, picture_id, values, errors, 400)
    with req.db.tx():
        req.db.update('Pictures', picture_id, values)
        files.refresh_name(req.db, 'Pictures', picture_id)
    req.flash(t('Gespeichert.'))
    return redirect(req.back(f'/pictures?id={picture_id}'))


@route('POST', '/pictures/delete')
def delete(req: Request):
    files.delete(req.db, 'Pictures', req.f_id())
    req.flash(t('Gelöscht.'))
    return redirect('/pictures')
