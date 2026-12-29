# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""A browser without a window, for typing the demo into the app's own forms.

It asks the application the way a browser does - through ``http.process``, with session
cookie and CSRF token - and it reads the pages it gets: their forms with every field, their
buttons, their upload areas. A form is sent as a browser would send it: every field with the
value the page gave it, changed only where the caller typed something. A field the caller
names but the form does not have is an error, and so is an option that is not in a select
box. That makes a run through the forms a test of the forms.

What the page's script does in a real browser is done here by hand, in the same way: the
token is added to a form, a button with ``data-post`` sends its fields, an upload area sends
its files, "Zeile hinzufügen" repeats the last line of the booking editor.
"""
import html
import json
import re
import uuid
from html.parser import HTMLParser
from urllib.parse import urlencode

from ..web import app, http  # noqa: F401  (importing app registers every route)

HOST = 'demo.localhost'
_VOID = frozenset({'input', 'meta', 'br', 'hr', 'img', 'link'})


class FormError(Exception):
    """The page does not offer what the run wants to do with it."""


class Field:
    def __init__(self, name, kind, value='', checked=False):
        self.name, self.kind, self.value, self.checked = name, kind, value, checked
        self.options = []                       # select: (value, label, selected)

    def sent(self):
        """The value a browser sends for this field as it stands, or None when it sends nothing."""
        if self.kind in ('checkbox', 'radio'):
            return (self.value or 'on') if self.checked else None
        if self.kind == 'select':
            chosen = [value for value, _, selected in self.options if selected]
            return chosen[0] if chosen else (self.options[0][0] if self.options else None)
        if self.kind in ('file', 'submit', 'button'):
            return None
        return self.value


class Form:
    def __init__(self, action='', method='get', form_id=None, card=None):
        self.action, self.method, self.id = action, method.lower(), form_id
        self.card = card                        # inside a suggestion card: 'safe' or 'open', else None
        self.splits = self.adds_lines = False   # a booking editor; with a button for another line inside it
        self.fields, self.buttons = [], []      # buttons: (label, name, value, formaction)

    def named(self, name: str) -> list:
        return [f for f in self.fields if f.name == name]

    def has(self, name: str) -> bool:
        return bool(self.named(name))

    def value(self, name: str):
        fields = self.named(name)
        if not fields:
            raise FormError(f'Das Formular {self.action} hat kein Feld „{name}“.')
        return fields[0].sent()

    def option(self, name: str, label: str) -> str:
        """The value of the option of a select box that a user would pick by its text."""
        fields = [f for f in self.named(name) if f.kind == 'select']
        if not fields:
            raise FormError(f'Das Formular {self.action} hat keine Auswahl „{name}“.')
        options = fields[0].options
        exact = [value for value, text, _ in options if text.strip('\u00a0 ') == label]
        if len(exact) == 1:
            return exact[0]
        near = [value for value, text, _ in options if label in text]
        if len(exact) > 1 or len(near) != 1:
            raise FormError(f'Die Auswahl „{name}“ in {self.action} hat nicht genau einen Eintrag „{label}“: '
                            f'{[text for _, text, _ in options][:40]}')
        return near[0]

    def data(self, changes: dict = None) -> list:
        """``(name, value)`` pairs as a browser sends them. ``changes``: field name -> new
        value; True / False ticks a checkbox, a list sets the fields of that name one by one
        (lines of an editor) or ticks the checkboxes with those values."""
        changes = dict(changes or {})
        unknown = [name for name in changes if not self.has(name)]
        if unknown:
            raise FormError(f'Das Formular {self.action} hat kein Feld „{unknown[0]}“.')
        seen, out = {}, []
        for item in self.fields:
            position = seen.get(item.name, 0)
            seen[item.name] = position + 1
            value = item.sent()
            if item.name in changes:
                wanted = changes[item.name]
                if item.kind in ('checkbox', 'radio'):
                    ticked = wanted if isinstance(wanted, bool) else str(item.value) in [str(w) for w in (
                        wanted if isinstance(wanted, (list, tuple, set)) else [wanted])]
                    value = (item.value or 'on') if ticked else None
                elif isinstance(wanted, (list, tuple)):
                    if position >= len(wanted):
                        raise FormError(f'Für „{item.name}“ in {self.action} fehlt der {position + 1}. Wert.')
                    value = wanted[position]
                else:
                    value = wanted
                if item.kind == 'select' and value is not None and str(value) not in [str(o[0]) for o in item.options]:
                    raise FormError(f'Die Auswahl „{item.name}“ in {self.action} hat keinen Wert „{value}“.')
            if value is not None:
                out.append((item.name, '' if value is None else str(value)))
        return out

    def repeat_last(self, names: list) -> None:
        """Add a copy of the last field of each of these names, as "Zeile hinzufügen" does - if that
        button is where the script of the page looks for it, inside the editor."""
        if not self.adds_lines:
            raise FormError(f'Im Formular {self.action} wirkt kein Knopf „Zeile hinzufügen“.')
        for name in names:
            last = self.named(name)[-1]
            copy = Field(last.name, last.kind, last.value, last.checked)
            copy.options = list(last.options)
            self.fields.append(copy)


class Page(HTMLParser):
    """A page as the browser sees it: status, forms, buttons that post, upload areas, message."""

    def __init__(self, response):
        super().__init__(convert_charrefs=True)
        self.status = response.status
        self.location = response.header('Location', '')
        self.kind = response.header('Content-Type', '')
        self.body = response.body or b''
        self.text = response.text if self.kind.startswith(('text/', 'application/json')) else ''
        self.forms, self.posters, self.zones, self.links = [], [], [], []
        self.flash, self.csrf = None, ''
        self._form = self._select = self._option = self._button = self._area = self._link = self._card = None
        self.url = ''
        self._loose, self._submitters = [], []
        if self.kind.startswith('text/html'):
            self.feed(self.text)
            named = {form.id: form for form in reversed(self.forms) if form.id}
            for form_id, item in self._loose:
                if form_id in named:
                    named[form_id].fields.append(item)
            for owner, button in self._submitters:      # in the order of the page: the first one of a form is what Enter presses
                form = named.get(owner) if isinstance(owner, str) else owner
                if form is not None:
                    form.buttons.append(button)

    # ── parsing ─────────────────────────────────────────────────────────────

    def _add(self, attrs, item) -> None:
        if attrs.get('form'):
            self._loose.append((attrs['form'], item))
        elif self._form is not None:
            self._form.fields.append(item)

    def handle_starttag(self, tag, attributes):
        attrs = {name: (value if value is not None else '') for name, value in attributes}
        if tag == 'meta' and attrs.get('name') == 'csrf-token':
            self.csrf = attrs.get('content', '')
        elif tag == 'div' and attrs.get('id') == 'flash' and attrs.get('data-text'):
            self.flash = (attrs['data-text'], attrs.get('data-type', 'info'))
        if 'data-dropzone' in attrs:
            self.zones.append((attrs['data-dropzone'], json.loads(attrs.get('data-fields') or '{}')))
        if tag == 'div' and 'suggestion' in attrs.get('class', '').split():
            self._card = 'safe' if 'safe' in attrs['class'].split() else 'open'
        if tag == 'form':
            # a card that asks for something has no form of its own: the next one is the editor below the cards
            self._form = Form(attrs.get('action', ''), attrs.get('method', 'get'), attrs.get('id'), None if 'data-split-editor' in attrs else self._card)
            self._card = None
            self._form.splits = 'data-split-editor' in attrs
            self.forms.append(self._form)
        elif tag == 'input' and attrs.get('name'):
            self._add(attrs, Field(attrs['name'], attrs.get('type', 'text'), attrs.get('value', ''), 'checked' in attrs))
        elif tag == 'select' and attrs.get('name'):
            self._select = Field(attrs['name'], 'select')
            self._add(attrs, self._select)
        elif tag == 'option' and self._select is not None:
            self._option = [attrs.get('value'), '', 'selected' in attrs]
        elif tag == 'textarea' and attrs.get('name'):
            self._area = Field(attrs['name'], 'textarea')
            self._add(attrs, self._area)
        elif tag == 'button':
            self._button = [attrs, '']
            if 'data-add-line' in attrs and self._form is not None and self._form.splits:
                self._form.adds_lines = True
        elif tag == 'a' and attrs.get('href'):
            self._link = [attrs['href'], '']

    def handle_data(self, data):
        if self._option is not None:
            self._option[1] += data
        if self._area is not None:
            self._area.value += data
        if self._button is not None:
            self._button[1] += data
        if self._link is not None:
            self._link[1] += data

    def handle_endtag(self, tag):
        if tag == 'form':
            self._form = None
        elif tag == 'select':
            self._select = None
        elif tag == 'option' and self._option is not None:
            value, label, selected = self._option
            self._select.options.append((label if value is None else value, label, selected))
            self._option = None
        elif tag == 'textarea':
            self._area = None
        elif tag == 'a' and self._link is not None:
            self.links.append((self._link[1].strip(), self._link[0]))
            self._link = None
        elif tag == 'button' and self._button is not None:
            attrs, label = self._button
            self._button = None
            if 'data-post' in attrs:
                self.posters.append((label.strip(), attrs['data-post'], json.loads(attrs.get('data-fields') or '{}')))
            elif attrs.get('type', 'submit') == 'submit':
                self._submitters.append((attrs.get('form') or self._form, (label.strip(), attrs.get('name'), attrs.get('value', ''),
                                                                           attrs.get('formaction'))))

    # ── looking things up ───────────────────────────────────────────────────

    def form(self, action: str, index: int = 0, having: dict = None) -> Form:
        """The form that posts to ``action``; with ``having`` the one whose fields have these values."""
        found = [f for f in self.forms if f.action == action
                 and all(f.has(n) and str(f.value(n)) == str(v) for n, v in (having or {}).items())]
        if len(found) <= index:
            raise FormError(f'Die Seite hat kein Formular {action}' + (f' mit {having}' if having else '') + '.')
        return found[index]

    def poster(self, label: str, having: dict = None) -> tuple:
        """``(address, fields)`` of the button with this text that posts on its own."""
        found = [(url, fields) for text, url, fields in self.posters if text == label
                 and all(str(fields.get(n)) == str(v) for n, v in (having or {}).items())]
        if not found:
            raise FormError(f'Die Seite hat keinen Knopf „{label}“.')
        return found[0]

    def link(self, label: str) -> str:
        found = [href for text, href in self.links if text == label]
        if not found:
            raise FormError(f'Die Seite hat keinen Link „{label}“.')
        return found[0]

    def plain(self) -> str:
        """The visible text, for looking whether something is said on the page."""
        return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', self.text)).split())


class Browser:
    """One signed-in user. Every method returns the :class:`Page` the user ends up on."""

    def __init__(self, host: str = HOST):
        self.host, self.cookie, self.csrf = host, '', ''
        self.requests = 0

    def _ask(self, method: str, path: str, body: bytes = b'', headers: dict = None) -> Page:
        send = {'Host': self.host, 'Origin': f'http://{self.host}'}
        if self.cookie:
            send['Cookie'] = f'uimmo_session={self.cookie}'
        send.update(headers or {})
        response = http.process(method, path.partition('#')[0], send, body)      # the anchor never reaches the server
        self.requests += 1
        for name, value in response.headers:
            found = re.match(r'uimmo_session=([^;]*)', value) if name.lower() == 'set-cookie' else None
            if found:
                self.cookie = found.group(1)
        page = Page(response)
        page.url = path
        if page.csrf:
            self.csrf = page.csrf
        return page

    def get(self, path: str) -> Page:
        page = self._ask('GET', path)
        hops = 0
        while page.status in (302, 303) and page.location and hops < 5:
            page, hops = self._ask('GET', page.location), hops + 1
        return page

    def _post(self, path: str, pairs: list, files: list = None, wants_json: bool = False, follow: bool = True) -> Page:
        pairs = list(pairs) + [('csrf', self.csrf)]
        if files:
            boundary = 'b' + uuid.uuid4().hex
            parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
                     + str(value).encode('utf-8') + b'\r\n' for name, value in pairs]
            for name, filename, data, content_type in files:
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                             f'Content-Type: {content_type}\r\n\r\n'.encode('utf-8') + data + b'\r\n')
            body = b''.join(parts) + f'--{boundary}--\r\n'.encode()
            headers = {'Content-Type': f'multipart/form-data; boundary={boundary}'}
        else:
            body = urlencode(pairs).encode('utf-8')
            headers = {'Content-Type': 'application/x-www-form-urlencoded'}
        if wants_json:
            headers.update({'Accept': 'application/json', 'X-CSRF-Token': self.csrf})
        page = self._ask('POST', path, body, headers)
        if wants_json and page.kind.startswith('application/json'):
            answer = json.loads(page.text or '{}')
            if answer.get('error'):
                raise FormError(f"{path}: {answer['error']}")
            return self.get(answer.get('redirect') or path)
        if follow and page.status in (302, 303) and page.location:
            return self.get(page.location)
        return page

    def submit(self, form: Form, changes: dict = None, button: str = None, files: list = None,
               follow: bool = True) -> Page:
        """Fill a form and press its button (``button``: the text of one of several). ``follow``
        False: do not load the page the answer leads to (the caller goes elsewhere anyway)."""
        pairs, action = form.data(changes), form.action
        if button is not None or form.buttons:
            chosen = next((b for b in form.buttons if b[0] == button), None) if button is not None else form.buttons[0]
            if chosen is None:
                raise FormError(f'Das Formular {form.action} hat keinen Knopf „{button}“.')
            if chosen[1]:
                pairs.append((chosen[1], chosen[2]))
            action = chosen[3] or action
        if form.method != 'post':
            return self.get(f'{action}?{urlencode(pairs)}')
        return self._post(action, pairs, files, follow=follow)

    def press(self, page: Page, label: str, having: dict = None) -> Page:
        """Press a button that posts on its own (delete, finish, read again ...)."""
        url, fields = page.poster(label, having)
        return self._post(url, list(fields.items()))

    def drop(self, page: Page, files: list, zone: int = 0) -> Page:
        """Drop files on an upload area. ``files``: ``(file name, bytes, content type)``."""
        if len(page.zones) <= zone:
            raise FormError('Die Seite hat keine Ablagefläche.')
        url, fields = page.zones[zone]
        return self._post(url, list(fields.items()), [('file', name, data, kind) for name, data, kind in files],
                          wants_json=True)

    def sign_in(self, user: str, password: str) -> Page:
        page = self.get('/login')
        return self.submit(page.form('/login'), {'username': user, 'password': password})
