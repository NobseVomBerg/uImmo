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
     data-only-for="Name=value"     on a row of a form: shown only while the select "Name" has this value
     #flash                         message of the last action, shown once

   Values from the server are only ever written with textContent, never as HTML. */
(function () {
  'use strict';

  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || '';

  /* In a narrow window the links of the menu row scroll: keep the page one is on in sight. */
  var activeLink = document.querySelector('.menuLinks .activePage');
  if (activeLink && activeLink.scrollIntoView) activeLink.scrollIntoView({block: 'nearest', inline: 'nearest'});

  /* ── messages and questions ─────────────────────────────────────────── */

  function appMsg(text, type, stay) {
    var bar = document.getElementById('appMsg');
    if (!bar) { bar = document.createElement('div'); bar.id = 'appMsg'; document.body.appendChild(bar); }
    bar.className = 'appMsg ' + (type || 'info');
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
        form.submit();
      });
    }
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
    var row = e.target.closest('tr[data-href]');
    if (row && !e.target.closest('a, button, input, select, label, img[data-lightbox]')) {
      window.location.href = row.getAttribute('data-href');
    }
  });

  /* Rows of a form that belong to one choice of a select of the same form ("Betrag" only while
     the document is a "Beleg"). The server draws them hidden or shown; this follows the select. */
  function showRowsFor(form) {
    form.querySelectorAll('tr[data-only-for]').forEach(function (row) {
      var parts = row.getAttribute('data-only-for').split('=');
      var control = form.elements[parts[0]];
      if (control) row.hidden = control.value !== parts[1];
    });
  }

  document.addEventListener('change', function (e) {
    if (e.target.hasAttribute('data-autosubmit') && e.target.form) sendForm(e.target.form);
    else if (e.target.form && e.target.tagName === 'SELECT') showRowsFor(e.target.form);
  });

  /* ── upload areas ───────────────────────────────────────────────────── */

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
      window.location.href = answer.redirect || window.location.href;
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
        rest.textContent = left === 0 ? 'Die Zeilen ergeben den Betrag.' : 'Rest: ' + formatAmount(left) + ' €';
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
          else if (input.name === 'text' || input.name === 'labor') input.value = '';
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

  window.appMsg = appMsg;
}());
