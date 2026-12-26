/* SPDX-License-Identifier: AGPL-3.0-or-later
   SPDX-FileCopyrightText: 2026 unsix IT Engineering
   Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com */
/* uImmo - the one script of all pages.

   Pages contain no inline script and no event attributes (the Content-Security-Policy forbids
   both). Behaviour is attached here through data attributes:

     data-confirm="Text"            on a form or a button: ask before submitting
     data-post="/url"               on a button: send a POST with the fields in data-fields (JSON)
     data-href="/url"               on a table row: open the URL on click
     data-autosubmit                on a select or checkbox: submit its form on change
     data-dropzone="/url"           upload area; data-fields (JSON) are sent along
     data-lightbox="group"          on an image: full-screen view with previous / next
     data-split-editor              on the form with the booking lines of a bank transaction, its button
                                    for another line (data-add-line) and the rest (data-rest) inside it
     data-toggle="#id"              show or hide another element
     data-only-for="Name=a,b"       on a row of a form: shown only while the select "Name" has one of these
                                    values, or one of the boxes with this name and value is ticked
     data-pick="cents"              on a table row with a box to tick: a click on the row ticks it, one with the shift key
                                    all rows from the last one on; the element with data-picked in the same form
                                    says how many are ticked and their sum
     data-keep-ticks="list"         on such a form whose rows also open something: the ticks of the list with this name
                                    are still there afterwards
     data-ticks="id"                on a field: typing into it ticks the box with this ID
     data-recent="name"             on a search field: offer the last searches, kept in the browser under this name
     #flash                         message of the last action, shown once

   Values from the server are only ever written with textContent, never as HTML. */
(function () {
  'use strict';

  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || '';

  /* In a narrow window the menu and the submenu scroll: keep the page one is on in sight. */
  document.querySelectorAll('.menuLinks .activePage, .menu2 .activePage').forEach(function (link) {
    link.scrollIntoView({block: 'nearest', inline: 'nearest'});
  });

  /* ── messages and questions ─────────────────────────────────────────── */

  function appMsg(text, type, stay) {
    var bar = document.getElementById('appMsg');
    if (!bar) { bar = document.createElement('div'); bar.id = 'appMsg'; document.body.appendChild(bar); }
    bar.className = 'appMsg ' + (type || 'info');
    bar.setAttribute('role', type === 'error' || type === 'warn' ? 'alert' : 'status');
    bar.textContent = text;
    bar.onclick = function () { bar.remove(); };
    if (type !== 'error' && !stay) setTimeout(function () { if (bar.parentNode) bar.remove(); }, 6000);
  }

  function appConfirm(text, onOk) {
    var back = document.createElement('div');
    back.className = 'modalBack';
    var box = document.createElement('div');
    box.className = 'modalBox';
    var p = document.createElement('p');
    p.textContent = text;
    var ok = document.createElement('button');
    ok.className = 'coloredButton bg-green';
    ok.textContent = 'OK';
    var cancel = document.createElement('button');
    cancel.className = 'coloredButton bg-gray';
    cancel.textContent = 'Abbrechen';
    box.appendChild(p); box.appendChild(ok); box.appendChild(cancel);
    back.appendChild(box);
    document.body.appendChild(back);
    ok.focus();
    function close() { back.remove(); document.removeEventListener('keydown', onKey); }
    function onKey(e) { if (e.key === 'Escape') close(); }
    document.addEventListener('keydown', onKey);
    cancel.onclick = close;
    ok.onclick = function () { close(); onOk(); };
  }

  function appPost(url, fields) {
    var form = document.createElement('form');
    form.method = 'post';
    form.action = url;
    form.hidden = true;
    fields = fields || {};
    fields.csrf = csrf;
    Object.keys(fields).forEach(function (name) {
      var input = document.createElement('input');
      input.type = 'hidden'; input.name = name; input.value = fields[name];
      form.appendChild(input);
    });
    document.body.appendChild(form);
    form.submit();
  }

  function jsonAttr(el, name) {
    try { return JSON.parse(el.getAttribute(name) || '{}'); } catch (e) { return {}; }
  }

  /* ── forms: CSRF token and confirmation ─────────────────────────────── */

  /* The one place a POST form gets its token. */
  function addToken(form) {
    if ((form.method || '').toLowerCase() !== 'post') return;
    var token = form.querySelector('input[name="csrf"]');
    if (!token) {
      token = document.createElement('input');
      token.type = 'hidden'; token.name = 'csrf';
      form.appendChild(token);
    }
    token.value = csrf;
  }

  /* Send a form from the script. form.submit() fires no "submit" event, so the token is put
     on here; the listener below would not see it. */
  function sendForm(form) {
    addToken(form);
    form.submit();
  }

  document.addEventListener('submit', function (e) {
    var form = e.target;
    if ((form.method || '').toLowerCase() !== 'post') return;
    addToken(form);
    var submitter = e.submitter;
    var question = (submitter && submitter.getAttribute('data-confirm')) || form.getAttribute('data-confirm');
    if (question && !form.dataset.confirmed) {
      e.preventDefault();
      appConfirm(question, function () {
        form.dataset.confirmed = '1';
        if (submitter && submitter.name) {
          var keep = document.createElement('input');
          keep.type = 'hidden'; keep.name = submitter.name; keep.value = submitter.value;
          form.appendChild(keep);
        }
        var target = submitter && submitter.getAttribute('formaction');
        if (target) form.action = target;
        keepTicks(form, true);
        form.submit();
      });
    } else keepTicks(form, true);
  }, true);

  document.addEventListener('click', function (e) {
    var poster = e.target.closest('[data-post]');
    if (poster) {
      e.preventDefault();
      var send = function () { appPost(poster.getAttribute('data-post'), jsonAttr(poster, 'data-fields')); };
      var question = poster.getAttribute('data-confirm');
      if (question) appConfirm(question, send); else send();
      return;
    }
    var toggler = e.target.closest('[data-toggle]');
    if (toggler) {
      e.preventDefault();
      var target = document.querySelector(toggler.getAttribute('data-toggle'));
      if (target) target.classList.toggle('hidden');
      return;
    }
    var pick = e.target.closest('tr[data-pick]');
    var box = pick && pick.querySelector('input[type="checkbox"]');
    if (box && e.target === box) { tickRows(box, e.shiftKey); return; }
    var row = e.target.closest('tr[data-href]');
    var cell = box && e.target.closest('.tickCell');        // the room around a box belongs to it, also where the row opens something
    if (row && !cell && !e.target.closest('a, button, input, select, label, img[data-lightbox]')) {
      window.location.href = row.getAttribute('data-href');
      return;
    }
    if (box && (cell || !row) && !e.target.closest('a, button, input, select, label')) {
      box.checked = !box.checked;
      tickRows(box, e.shiftKey);
    }
  });

  /* A box of a list was ticked or unticked; with the shift key all rows between it and the last one before it follow. */
  var lastTicked = null;
  function tickRows(box, all) {
    var boxes = Array.prototype.slice.call(box.closest('table').querySelectorAll('tr[data-pick] input[type="checkbox"]'));
    var from = all ? boxes.indexOf(lastTicked) : -1, to = boxes.indexOf(box);
    if (from >= 0) boxes.slice(Math.min(from, to), Math.max(from, to)).forEach(function (other) { other.checked = box.checked; });
    lastTicked = box;
    showPicked(box.form);
  }
  /* such a click must not mark the text between the two rows as well */
  document.addEventListener('mousedown', function (e) {
    if (e.shiftKey && e.target.closest('tr[data-pick]') && !e.target.closest('input:not([type="checkbox"]), select')) e.preventDefault();
  });

  /* Rows of a form that belong to a choice of the same form ("Betrag" only while one of the types
     of a bill is ticked). The server draws them hidden or shown; this follows the select or the boxes. */
  function showRowsFor(form) {
    form.querySelectorAll('tr[data-only-for]').forEach(function (row) {
      var parts = row.getAttribute('data-only-for').split('=');
      var wanted = parts[1].split(',');
      var control = form.elements[parts[0]];
      if (!control) return;
      var controls = control.tagName ? [control] : Array.prototype.slice.call(control);
      row.hidden = !controls.some(function (c) {
        return (c.type !== 'checkbox' || c.checked) && wanted.indexOf(c.value) >= 0;
      });
    });
  }

  /* A list to choose from: how many rows are ticked and what they add up to. */
  function showPicked(form) {
    var out = form && form.querySelector('[data-picked]');
    if (!out) return;
    keepTicks(form);
    var count = 0, cents = 0;
    form.querySelectorAll('tr[data-pick]').forEach(function (row) {
      var box = row.querySelector('input[type="checkbox"]');
      if (box && box.checked) { count += 1; cents += parseInt(row.getAttribute('data-pick'), 10) || 0; }
    });
    out.textContent = count ? count + ' gewählt, zusammen ' + showAmount(cents) : 'Noch nichts gewählt.';
    var all = form.querySelector('[data-tick-all]');
    if (all) {
      all.checked = count > 0 && count === form.querySelectorAll('tr[data-pick]').length;
      all.indeterminate = count > 0 && !all.checked;
    }
  }

  /* Who looks at one of the rows of a list finds the others still ticked when it is back. The browser keeps the ticks for
     this tab and the last list only - with another filter it is another list - and until the form is sent. */
  var TICKS = 'uimmo.ticks';
  function keepTicks(form, sent) {
    var list = form.getAttribute('data-keep-ticks'), ids = [];
    if (!list) return;
    form.querySelectorAll('tr[data-pick] input[type="checkbox"]').forEach(function (box) { if (box.checked) ids.push(box.value); });
    try {
      if (ids.length && !sent) sessionStorage.setItem(TICKS, JSON.stringify({list: list, ids: ids})); else sessionStorage.removeItem(TICKS);
    } catch (e) { /* a browser that keeps nothing: then the ticks are gone */ }
  }
  document.querySelectorAll('form[data-keep-ticks]').forEach(function (form) {
    var kept = {};
    try { kept = JSON.parse(sessionStorage.getItem(TICKS)) || {}; } catch (e) { /* nothing kept */ }
    if (kept.list === form.getAttribute('data-keep-ticks') && Array.isArray(kept.ids)) {
      form.querySelectorAll('tr[data-pick] input[type="checkbox"]').forEach(function (box) { if (kept.ids.indexOf(box.value) >= 0) box.checked = true; });
    }
  });

  document.querySelectorAll('[data-picked]').forEach(function (out) { showPicked(out.closest('form')); });

  document.addEventListener('change', function (e) {
    var form = e.target.form;
    if (!form) return;
    if (e.target.hasAttribute('data-autosubmit')) { sendForm(form); return; }
    if (e.target.hasAttribute('data-tick-all')) {
      e.target.closest('table').querySelectorAll('tr[data-pick] input[type="checkbox"]').forEach(function (box) { box.checked = e.target.checked; });
      showPicked(form);
      return;
    }
    if (e.target.tagName === 'SELECT' || e.target.type === 'checkbox') showRowsFor(form);
    if (e.target.closest('tr[data-pick]')) showPicked(form);
  });

  /* Who types an amount for a row that is not ticked wants it: its box is ticked, and can be unticked again. */
  document.addEventListener('input', function (e) {
    var box = e.target.hasAttribute('data-ticks') && document.getElementById(e.target.getAttribute('data-ticks'));
    if (box && !box.checked) { box.checked = true; showPicked(box.form); }
  });

  /* ── the last searches ──────────────────────────────────────────────── */

  /* A browser offers what was typed into a field before in a list of its own: in Firefox six tall lines, the same ones
     for every user and every stock, and no page can change it. This one takes its place under the search fields. It is
     kept in the browser alone; where a page may not keep anything, the list of the browser stays. */
  var SEARCHES_KEPT = 40;

  /* as the search of the app sees it: without regard to case and accents */
  function plain(text) {
    return text.trim().toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  }

  document.querySelectorAll('input[data-recent]').forEach(function (input) {
    var key = 'uimmo.searches.' + input.getAttribute('data-recent');
    var list = document.createElement('div');
    var active = -1;                                    // the line chosen with the arrow keys

    function load() {
      try {
        return JSON.parse(localStorage.getItem(key) || '[]').filter(function (term) { return typeof term === 'string'; });
      } catch (e) { return []; }
    }
    function save(terms) {
      try { localStorage.setItem(key, JSON.stringify(terms.slice(0, SEARCHES_KEPT))); return true; } catch (e) { return false; }
    }
    function without(term) {
      return load().filter(function (other) { return plain(other) !== plain(term); });
    }
    function remember() {
      var term = input.value.trim().slice(0, 100);
      if (term) save([term].concat(without(term)));
    }
    if (!save(load())) return;

    function close() {
      list.remove();
      active = -1;
      input.setAttribute('aria-expanded', 'false');
      input.removeAttribute('aria-activedescendant');
    }
    function place() {
      if (!list.parentNode) return;
      var field = input.getBoundingClientRect();
      list.style.minWidth = field.width + 'px';
      list.style.top = field.bottom + 3 + 'px';
      list.style.left = Math.max(6, Math.min(field.left, window.innerWidth - list.offsetWidth - 6)) + 'px';
    }
    function cell(row) {
      var el = document.createElement('span');
      el.setAttribute('role', 'gridcell');
      return row.appendChild(el);
    }
    function line(term, index) {
      var row = document.createElement('div');
      row.setAttribute('role', 'row');
      var text = cell(row);
      text.id = 'search' + index;
      text.textContent = text.title = term;
      var bin = document.createElement('button');
      bin.type = 'button'; bin.tabIndex = -1; bin.className = 'action-icon';
      bin.textContent = '🗑️';
      bin.title = 'Aus der Liste löschen';
      bin.setAttribute('aria-label', 'Suche „' + term + '“ aus der Liste löschen');
      cell(row).appendChild(bin);
      return row;
    }
    /* Show the searches that contain a text; the one in the field needs no line. */
    function show(part) {
      var terms = without(input.value).filter(function (term) { return plain(term).indexOf(plain(part)) >= 0; });
      close();
      if (!terms.length) return;
      list.textContent = '';
      terms.forEach(function (term, index) { list.appendChild(line(term, index)); });
      document.body.appendChild(list);
      list.scrollTop = 0;
      input.setAttribute('aria-expanded', 'true');
      place();
    }
    function mark(index) {
      if (list.children[active]) list.children[active].classList.remove('active');
      active = index;
      var row = list.children[active];
      if (!row) { input.removeAttribute('aria-activedescendant'); return; }
      row.classList.add('active');
      row.scrollIntoView({block: 'nearest'});
      input.setAttribute('aria-activedescendant', row.firstChild.id);
    }
    function choose(row) {
      input.value = row.firstChild.textContent;
      remember();
      close();
      sendForm(input.form);
    }
    function forget(row) {
      var next = active;
      save(without(row.firstChild.textContent));
      mark(-1);
      row.remove();
      if (!list.children.length) close();
      else if (next >= 0) mark(Math.min(next, list.children.length - 1));
    }

    list.className = 'searchList';
    list.id = 'searchList';
    list.setAttribute('role', 'grid');
    list.setAttribute('aria-label', 'Letzte Suchen');
    input.autocomplete = 'off';
    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-autocomplete', 'list');
    input.setAttribute('aria-haspopup', 'grid');
    input.setAttribute('aria-controls', list.id);
    close();

    list.addEventListener('mousedown', function (e) { e.preventDefault(); });         // the field keeps the focus
    list.addEventListener('click', function (e) {
      var row = e.target.closest('[role="row"]');
      if (row) (e.target.closest('button') ? forget : choose)(row);
    });
    input.addEventListener('click', function () { if (!list.parentNode) show(''); });
    input.addEventListener('input', function () { show(input.value); });
    input.addEventListener('blur', close);
    input.addEventListener('keydown', function (e) {
      var isOpen = Boolean(list.parentNode), count = list.children.length;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!isOpen) { show(''); if (list.parentNode) mark(0); return; }
        /* one more than there are lines: from the last line on to the field, and from there to the first */
        mark((active + (e.key === 'ArrowDown' ? 2 : count + 1)) % (count + 1) - 1);
      } else if (isOpen && e.key === 'Escape') {
        e.preventDefault();
        close();
      } else if (isOpen && active >= 0 && (e.key === 'Enter' || (e.key === 'Delete' && e.shiftKey))) {
        e.preventDefault();
        (e.key === 'Enter' ? choose : forget)(list.children[active]);
      }
    });
    input.form.addEventListener('submit', function () { remember(); close(); });
    window.addEventListener('resize', place);
    document.addEventListener('scroll', function (e) { if (e.target !== list) place(); }, true);
  });

  /* ── upload areas ───────────────────────────────────────────────────── */

  /* Open an address of this app. One that differs from the page by its anchor alone would only be scrolled to:
     what was just stored would not be seen. */
  function go(address) {
    var target = new URL(address, window.location.href);
    var same = target.pathname === window.location.pathname && target.search === window.location.search;
    window.location.href = address;
    if (same && target.hash) window.location.reload();
  }

  function upload(zone, files) {
    if (!files || !files.length) return;
    var data = new FormData();
    var fields = jsonAttr(zone, 'data-fields');
    Object.keys(fields).forEach(function (name) { data.append(name, fields[name]); });
    for (var i = 0; i < files.length; i++) data.append('file', files[i], files[i].name);
    appMsg('Wird hochgeladen …', 'info', true);
    fetch(zone.getAttribute('data-dropzone'), {
      method: 'POST', body: data, headers: {'X-CSRF-Token': csrf, 'Accept': 'application/json'}
    }).then(function (r) {
      return r.json().catch(function () { return {error: 'Der Server hat nicht verständlich geantwortet.'}; });
    }).then(function (answer) {
      if (answer.error) { appMsg(answer.error, 'error'); return; }
      go(answer.redirect || window.location.href);
    }).catch(function () {
      appMsg('Das Hochladen ist fehlgeschlagen.', 'error');
    });
  }

  document.querySelectorAll('[data-dropzone]').forEach(function (zone) {
    var input = zone.querySelector('input[type=file]');
    zone.addEventListener('click', function (e) { if (e.target !== input && input) input.click(); });
    if (input) input.addEventListener('change', function () { upload(zone, input.files); });
    ['dragenter', 'dragover'].forEach(function (name) {
      zone.addEventListener(name, function (e) { e.preventDefault(); zone.classList.add('over'); });
    });
    ['dragleave', 'drop'].forEach(function (name) {
      zone.addEventListener(name, function (e) { e.preventDefault(); zone.classList.remove('over'); });
    });
    zone.addEventListener('drop', function (e) { upload(zone, e.dataTransfer.files); });
  });

  /* ── full-screen pictures ───────────────────────────────────────────── */

  function openLightbox(group, start) {
    var items = Array.prototype.slice.call(document.querySelectorAll('img[data-lightbox="' + group + '"]'));
    var index = Math.max(0, items.indexOf(start));
    var back = document.createElement('div');
    back.className = 'lightbox';
    var img = document.createElement('img');
    var caption = document.createElement('div');
    caption.className = 'lbCaption';
    function button(cls, text, action) {
      var b = document.createElement('button');
      b.className = cls; b.textContent = text;
      b.onclick = function (e) { e.stopPropagation(); action(); };
      back.appendChild(b);
    }
    function show(i) {
      index = (i + items.length) % items.length;
      img.src = items[index].getAttribute('data-full');
      caption.textContent = (items[index].getAttribute('alt') || '') + '  (' + (index + 1) + ' / ' + items.length + ')';
    }
    function close() { back.remove(); document.removeEventListener('keydown', onKey); }
    function onKey(e) {
      if (e.key === 'Escape') close();
      if (e.key === 'ArrowLeft') show(index - 1);
      if (e.key === 'ArrowRight') show(index + 1);
    }
    back.appendChild(img); back.appendChild(caption);
    if (items.length > 1) {
      button('lbPrev', '‹', function () { show(index - 1); });
      button('lbNext', '›', function () { show(index + 1); });
    }
    button('lbClose', '×', close);
    back.onclick = close;
    img.onclick = function (e) { e.stopPropagation(); };
    document.addEventListener('keydown', onKey);
    document.body.appendChild(back);
    show(index);
  }

  document.addEventListener('click', function (e) {
    var img = e.target.closest('img[data-lightbox]');
    if (img) { e.preventDefault(); openLightbox(img.getAttribute('data-lightbox'), img); }
  });

  /* ── booking lines of a bank transaction ────────────────────────────── */

  function parseAmount(text) {
    var s = (text || '').trim().replace(/\s/g, '').replace('€', '');
    if (!s) return null;
    if (/,/.test(s)) s = s.replace(/\./g, '').replace(',', '.');
    else if (/^[+-]?\d{1,3}(\.\d{3})+$/.test(s)) s = s.replace(/\./g, '');
    var value = Number(s);
    return isFinite(value) ? Math.round(value * 100) : null;
  }

  function formatAmount(cents) {
    var sign = cents < 0 ? '-' : '';
    var abs = Math.abs(cents);
    return sign + Math.floor(abs / 100) + ',' + ('0' + (abs % 100)).slice(-2);
  }

  /* the same to be read instead of typed: 1.234,56 € */
  function showAmount(cents) {
    var parts = formatAmount(cents).split(',');
    return parts[0].replace(/\B(?=(\d{3})+$)/g, '.') + ',' + parts[1] + ' €';
  }

  document.querySelectorAll('[data-split-editor]').forEach(function (editor) {
    var total = parseInt(editor.getAttribute('data-total'), 10);
    var body = editor.querySelector('tbody');
    var rest = editor.querySelector('[data-rest]');
    function update() {
      var sum = 0;
      body.querySelectorAll('input[name="amount"]').forEach(function (input) {
        var cents = parseAmount(input.value);
        if (cents !== null) sum += cents;
      });
      var left = total - sum;
      if (rest) {
        rest.textContent = left === 0 ? 'Die Zeilen ergeben den Betrag.' : 'Rest: ' + showAmount(left);
        rest.className = left === 0 ? 'successColor' : 'warnColor';
      }
      return left;
    }
    editor.addEventListener('input', update);
    editor.addEventListener('click', function (e) {
      var add = e.target.closest('[data-add-line]');
      var remove = e.target.closest('[data-remove-line]');
      if (add) {
        e.preventDefault();
        var rows = body.querySelectorAll('tr');
        var copy = rows[rows.length - 1].cloneNode(true);
        copy.querySelectorAll('input').forEach(function (input) {
          if (input.name === 'amount') { var left = update(); input.value = left ? formatAmount(left) : ''; }
          else if (input.name === 'text' || input.name === 'labor' || input.name === 'vat') input.value = '';
        });
        var selects = rows[rows.length - 1].querySelectorAll('select');
        copy.querySelectorAll('select').forEach(function (select, i) { select.value = selects[i].value; });
        body.appendChild(copy);
        update();
      }
      if (remove) {
        e.preventDefault();
        if (body.querySelectorAll('tr').length > 1) remove.closest('tr').remove();
        update();
      }
    });
    update();
  });

  /* ── message of the last action ─────────────────────────────────────── */

  var flash = document.getElementById('flash');
  if (flash && flash.getAttribute('data-text')) {
    appMsg(flash.getAttribute('data-text'), flash.getAttribute('data-type') || 'info',
           flash.getAttribute('data-type') === 'warn');
  }

  /* keep the selected row of a list in view */
  var selected = document.querySelector('.gridLeftCol tr.selected');
  if (selected && selected.scrollIntoView) selected.scrollIntoView({block: 'nearest'});

  /* and the box the address names: a page that is loaded again would leave its column at the top */
  var named = window.location.hash && document.getElementById(window.location.hash.slice(1));
  if (named && named.scrollIntoView) named.scrollIntoView();

  window.appMsg = appMsg;
}());
