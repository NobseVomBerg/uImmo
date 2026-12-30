# uImmo – Hinweise für Claude Code

Selbst gehostete Immobilienverwaltung: Python-Standardbibliothek (`http.server`, kein Framework), SQLite je
Bestand, serverseitig erzeugtes HTML, ein Stylesheet (`uimmo/web/static/immo.css`), ein Skript (`app.js`).
Aufbau und Regeln: `docs/architektur.md`. Datenmodell: `docs/datenmodell.md`. Offene Aufgaben:
`docs/aufgaben.md` (Erledigtes löschen, Historie = `git log`). Die ursprüngliche `todo.md` ist das Lastenheft
und bleibt unverändert; was daraus wurde, steht in `docs/konzept.md`.

Entwicklungsserver: `python main.py --demo` (Port 8090, darf jederzeit beendet und neu gestartet werden).
Tests: `python -m pytest`.

Lizenz: AGPL-3.0-or-later (`LICENSE`). Jede neue Quelldatei beginnt mit dem Kopf der bestehenden (SPDX-Zeilen
und Hinweis auf die kommerzielle Lizenz). Das Repo ist öffentlich gedacht: nichts Privates in Code, Tests,
Dokumentation oder Commit-Texten; Commits mit der noreply-Adresse von GitHub.

## Arbeitsregeln

- Wortwahl in Oberfläche und Doku: Die Daten, in denen man arbeitet, heißen **Bestand** (im Code `client`,
  Tabelle `Clients`). „Kunde“ steht nur dort, wo eine Hausverwaltung und ihre Kunden gemeint sind
  (`tests/test_own_stock.py`). Ein abgelegtes Papier heißt **Dokument**; „Rechnung“ oder „Beleg“ steht nur, wo die
  Gruppe „Rechnungen und Zahlungsbelege“ gemeint ist (`choices.DOCUMENT_GROUPS`).

- Der Owner wird geduzt.
- Sprachen: Code, Kommentare, Docstrings, Tabellen und Spalten englisch (Tabellen und Spalten PascalCase).
  Oberfläche, Meldungen, Dokumentation und Commits deutsch.
- Commits nur im Hauptthread, Format `typ(bereich): deutsche Kurzbeschreibung`.
- Aufgaben für Sonnet und Haiku gehen an nanobot (siehe globale CLAUDE.md). Der Auftrag steht für sich allein
  (Ziel, absolute Pfade, was zurückkommen soll); lange Aufträge in eine Datei schreiben und nanobot die Datei
  lesen lassen. Rollen und Aufbau eines Auftrags: `docs/agenten.md`. Berichte nachprüfen, vor allem „alle Tests grün“.
- Testdaten sind erfunden. IBANs mit `util.make_iban`.
- `tools/cla_check.py`, die beiden CLA-Workflows und ihre Tests stammen aus uBuchhaltung und sind deutsch
  kommentiert. Änderungen dort zuerst mit dem Original abgleichen; Actions bleiben auf einen Commit festgelegt.

## Grundregeln für jede Änderung

**Geld und Daten**
- Beträge sind ganze Cent (`…Cents`). Text ↔ Cent nur über `uimmo/money.py`, nie `float`.
- Verteilen nur über `money.allocate`: Die Teile ergeben immer die Summe.
- Nichts still falsch: Was sich nicht sicher lesen oder zuordnen lässt, bleibt leer und wird gemeldet. Ein
  Vorschlag bucht nie von selbst.
- Mehrere Schreibschritte in `with db.tx():`. SQL immer parametrisiert; Tabellen- und Spaltennamen nie aus
  einer Anfrage.
- Schemaänderung: `SCHEMA_STEP` + 1 und `PATCH` = 0 in `uimmo/version.py`, Eintrag in `db/schema.MIGRATIONS`
  unter der neuen `SCHEMA_VERSION`.

**HTTP und Ausgabe**
- Alles läuft durch `web/http.process`. Aktionen mit Seiteneffekt sind POST; keine GET-Route ändert Daten.
- HTML nur über `web/html.tag`; kein von Hand verkettetes HTML. Kein Inline-JavaScript, keine Event-Attribute,
  keine `style`-Attribute (die Content-Security-Policy verbietet sie). Verhalten über `data-`Attribute in
  `static/app.js`, dort Werte nur mit `textContent`.
- IDs aus Anfragen über `req.q_id` und `req.f_id`. Dateipfade bestimmt der Server (`files.path_of`).
- Fehler, die der Nutzer beheben kann: `ValidationError` mit deutschem Satz. Nie Ausnahmetext oder Serverpfad
  in einer Antwort.
- Jeder neue Upload-Weg braucht Positivliste, Kennbyte-Prüfung und Größengrenze (`max_body`).
- Eine hochgeladene PDF oder ein Bild liest nie der Serverprozess: nur über `receipts.isolated.extract`
  (Kindprozess mit Zeit- und Speichergrenze, `docs/architektur.md`). `text.extract` direkt und
  `read_document(..., trusted=True)` sind nur für Dateien, die die App selbst erzeugt hat.

**Oberfläche**
- Jedes Feld, Kästchen und jeder Knopf hat einen Namen, der allein verständlich ist (`aria-label`): Die Seiten sollen
  sich auch von einem Programm bedienen lassen.
- Styles nur in `immo.css`, vorhandene Klassen wiederverwenden. CSS oder JS geändert: Version in
  `uimmo/version.py` erhöhen (lange gecacht).

**Version und Release**
- Jede Änderung an der App bekommt ihren PATCH-Sprung in `uimmo/version.py`; reine Doku- und CI-Änderungen
  keinen. **Ein Versionssprung auf `main` ist der Release** (Docker-Image, Tag und GitHub-Release durch
  `.github/workflows/release.yml`, nach den Tests und dem Probestart des Images). Nach einem Push mit
  Versionssprung den Lauf nachsehen: Scheitert dort eine Stufe, gibt es weder Image noch Release.
- Port, Datenordner und Benutzer des Containers stehen in Dockerfile, `docker-entrypoint.sh`, `compose.yaml`,
  `unraid-template.xml`, `DEPLOYMENT.md` und im Workflow; `tests/test_container.py` hält sie zusammen.
  Betriebsanleitung ist `DEPLOYMENT.md` im Projektstamm; das Icon `docs/icon.png` entsteht mit
  `tools/make_icon.py` aus dem Favicon.
- Die Unraid-Vorlage gibt es zweimal mit gleichem Inhalt: `unraid-template.xml` hier (zum Einrichten von Hand)
  und `templates/uimmo.xml` im Repo von uBuchhaltung, aus dem die Community Applications von Unraid lesen
  (ein Vorlagen-Repository je Konto). Eine Änderung an der Vorlage gehört in beide.
- Das Vorschaubild für Links auf das Repo (`docs/social-preview.png`) entsteht mit
  `tools/make_social_preview.py` aus den Demodaten (braucht einen Chromium-Browser). Nach größeren Änderungen
  am Aussehen neu erzeugen; hochgeladen wird es von Hand unter *Settings → General → Social preview*.
- Die Bilder der README (`docs/bilder/`, hell und dunkel) entstehen mit `tools/make_screenshots.py`, ebenfalls aus den
  Demodaten. Nach größeren Änderungen am Aussehen neu erzeugen und jedes ansehen. Nie ein Bildschirmfoto aus einem echten Bestand.
- Texte kurz. Keine Rechts- oder Steuerberatung, keine Zusicherungen.

**Vorschläge und Erkennung**
- Messlatte ist `tests/test_demo_flow.py`: Kein als sicher eingestufter Vorschlag darf falsch sein. Nach jeder
  Änderung an `suggest.py`, `banking._learn` oder `receipts/` `python -m uimmo.demo --data <neuer Ordner>`
  laufen lassen und die Auswertung ansehen.
- Offene Zahlungen derselben Mieter werden zusammen beurteilt (`suggest.plan`). Liste, Kontobewegung, Mietvertrag und
  Vertragsdokument müssen dabei dasselbe sagen (`tests/test_moving_house.py`).
- Änderungen an `tenant_payments.py`, `tenancies.py` oder `suggest.plan`: `python -m tests.random_tenants <Startzahl> 20`
  mit einer neuen Startzahl laufen lassen (rund eine halbe Minute). Es darf kein Fehlgriff übrig bleiben, der sich nicht
  erklären lässt; jeder gefundene wird ein eigener Test in `tests/test_rent_month.py`.
- Änderungen an `receipts/adjustment.py`: `python -m tests.random_papers <Startzahl> 3000`, an `rent_changes.py`:
  `python -m tests.random_rents <Startzahl> 2000`, nach beiden auch mit `scan` dahinter (je unter einer Minute). Kein sicherer
  Vorschlag darf falsch sein.
- Änderungen an `payees.py` oder `suggest._settle_property`: `python -m tests.random_payees <Startzahl> 200` mit einer neuen
  Startzahl (rund eine Minute). Keine Zahlung darf ungesehen an die falsche Wohnung gehen.
- Änderungen an `lease_of.py`: `python -m tests.random_leases <Startzahl> 400` mit einer neuen Startzahl (rund eine Minute). Keine
  Zahlung darf ungesehen an den falschen Mietvertrag gehen.
- Zweite Messlatte ist `tests/test_walk.py`: ein Bestand, der ganz über die Formulare eingegeben wird
  (`uimmo/demo/walk.py`, Welt und Papiere in `walk_papers.py`). Ein neues Formularfeld, das zu einem der Fälle
  dort gehört, kommt in den Durchlauf; was er findet, bekommt einen Test in `tests/test_form_findings.py`.
- Sonderfälle stehen als einzeln startbare Abläufe in `uimmo/demo/oddities.py` (`python -m uimmo.demo.oddities
  --list`), gebaut aus den Schritten in `demo/steps.py`. Ein neuer ungewöhnlicher Fall kommt dort hinein; der
  Demo-Bestand und `tests/test_oddities.py` übernehmen ihn.
- Eine neue Liste bekommt ihre Sortierung mit `layout.Sorting` und steht in `LISTS` von `tests/test_oddities.py`.
- Links und Filter einer Seite bauen auf `req.view`, nie auf `req.path` (eine Aktion zeichnet die Seite bei
  einem Fehler selbst).
- `app.js` schickt ein Formular nur über `sendForm` ab, nie über `form.submit()` (sonst fehlt das Token). Der
  Durchlauf führt `app.js` nicht aus: Neues Verhalten im Skript einmal im echten Browser ansehen.

## Tests

- Kein Test schreibt ins echte `data/` (`tests/conftest.py` lenkt um). Feste Daten statt „heute“.
- Ein neuer Fehlfall bekommt zuerst einen Test, dann die Behebung.
- Web-Tests rufen `http.process` direkt auf (`tests/web_client.py`), nur `test_web_server.py` startet einen Server.
