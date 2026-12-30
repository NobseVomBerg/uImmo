# Architektur und Feinplanung

Diese Datei beschreibt, wie uImmo gebaut ist und welche Regeln für jede Änderung gelten. Zusammen mit
`datenmodell.md`, `funktionen.md`, `vorschlaege.md` und `nebenkosten.md` soll sie reichen, das Projekt mit
ähnlichem Ergebnis noch einmal aufzubauen.

## Grundsätze

1. **Wenige Abhängigkeiten.** Server, Datenbank, Importer, PDF-Erzeugung und Abrechnung laufen mit der
   Python-Standardbibliothek. `pdfplumber` (Text aus PDF) und `Pillow` (Vorschaubilder) werden nur für
   hochgeladene Dateien gebraucht; fehlen sie, startet die App trotzdem.
2. **Nichts still falsch.** Was sich nicht sicher lesen oder zuordnen lässt, bleibt leer und wird gemeldet.
   Ein Vorschlag bucht nie von selbst; gebucht wird, was ein Mensch bestätigt hat oder was er ausdrücklich
   gesammelt freigibt („Sichere Vorschläge buchen“, „Auswahl buchen“).
3. **Geld in ganzen Cent.** Beträge sind Integer, Spalten enden auf `Cents`. Nur `uimmo/money.py` macht aus Text
   Cent und aus Cent Text. Verteilt wird mit dem Verfahren der größten Reste, die Teile ergeben immer die Summe.
4. **Jeder Bestand für sich.** Ein Bestand (im Code `client`; bei einer Hausverwaltung einer je Kunde) hat seine
   eigene SQLite-Datei und seinen eigenen Dateiordner. Keine Abfrage kann Daten eines anderen Bestands sehen, weil sie nicht in derselben Datenbank liegen.
5. **Sprachen.** Code, Kommentare, Tabellen und Spalten englisch (Tabellen und Spalten in PascalCase), die
   Oberfläche deutsch. Texte der Oberfläche laufen durch `i18n.t`.

## Verzeichnisse

```
main.py                  Einstieg: python main.py
uimmo/
  config.py              Datenverzeichnis und Pfade
  money.py  util.py      Geld; Datum, IBAN, Textvergleich
  errors.py              ValidationError (Satz für den Nutzer), NotFound
  choices.py             feste Wertelisten: Code -> deutsche Bezeichnung
  i18n.py                Übersetzungsfunktion t()
  system.py              Systemdatenbank: Benutzer, Bestände, Freigaben, Sitzungen
  db/                    Datenbank eines Bestands: Verbindung, Schema, vorbelegte Kostenarten
  properties.py contacts.py leases.py banking.py meters.py files.py    Fachlogik
  suggest.py             Buchungsvorschläge; suggestion.py: was ein Vorschlag ist
  payees.py              ein Empfänger, mehrere Wohnungen: woran sich die Zahlungen unterscheiden
  lease_of.py            welcher Mietvertrag gemeint ist, wenn eine Buchung nur die Wohnung nennt
  bulk.py                mehrere Kontobewegungen auf einmal buchen, ändern, wieder öffnen
  addresses.py           Anschrift eines Kontakts: die eigene, sonst die der gemieteten Wohnung
  tenancies.py           Mieter über die Zeit: Verträge, die aufeinander folgen, Rückstände, Kaution
  tenant_payments.py     wessen Zahlung es ist und wofür (Miete, Rate, Rückstand)
  lease_dates.py         Daten eines Mietvertrags, die kaum stimmen können
  rent_changes.py        neue Miethöhen, die Dokumente oder Zahlungen verraten
  importers/             Kontoauszüge: camt.py, csvbank.py -> base.Statement
  receipts/              Belegerkennung: text.py, rules.py, model.py; statement.py (Kostentabelle einer Hausverwaltung),
                         lease.py (Mietvertrag lesen), contract.py (vom Dokument zum Mietvertrag), adjustment.py (die neue
                         Miete in einer Abrechnung oder einem Schreiben), payments.py (Dokumente und ihre Zahlungen);
                         isolated.py und worker.py lesen im Kindprozess
  childproc.py           Kindprozesse mit Zeit-, Speicher- und Ausgabegrenze
  billing/               Nebenkostenabrechnung: engine.py, settlement.py, letter.py, advances.py (neue Vorauszahlung)
  usage.py               Jahresübersicht: Einnahmen und Kosten nach Nutzung (vermietet, privat, Firma)
  pdfgen.py              PDF-Schreiber
  web/                   http.py (Türsteher), layout.py, forms.py, html.py, blocks.py, pages_*.py, api.py, static/
  demo/                  Demodaten: seed.py, papers.py, flows.py füllen den ersten Bestand per Code;
                         browser.py (Browser ohne Fenster) und steps.py (was ein Nutzer tut, ein Schritt je
                         Handgriff) geben die beiden anderen über die Formulare ein: walk.py mit
                         walk_papers.py einen gewöhnlichen, oddities.py die Sonderfälle
tools/                   cla_check.py (CLA-Prüfung in GitHub Actions), probe_reader.py (Tesseract-Probe im Image),
                         make_icon.py, make_social_preview.py, make_screenshots.py (Bilder der README)
tests/                   pytest
docs/                    diese Dokumentation
```

## Schichten

```
Browser ── web/app.py (Sockets) ── web/http.py process() ── web/pages_*.py ── Fachmodule ── db.Database
                                        │                                         │
                                   system.py (Sitzung, Rollen)            Dateien des Bestands
```

- **Fachmodule** (`properties`, `leases`, `banking` …) kennen kein HTTP. Sie bekommen eine `Database` und
  typisierte Werte, prüfen die fachlichen Regeln und werfen `ValidationError` mit einem deutschen Satz.
- **Seiten** (`web/pages_*.py`) lesen Formulare, rufen Fachmodule auf und bauen HTML. Sie enthalten keine
  Geschäftsregeln und kein SQL außer einfachen Listenabfragen.
- **`billing/engine.py`** und **`receipts/rules.py`** sind reine Funktionen ohne Datenbankzugriff im Kern und
  entsprechend dicht getestet.

## Datenbankzugriff

`db.Database` kapselt eine SQLite-Verbindung je Anfrage (`open_client`). Mehrere Schreibschritte laufen in
`with db.tx():` (`BEGIN IMMEDIATE`); verschachtelte Aufrufe schließen sich der äußeren Transaktion an. `insert`
und `update` prüfen Tabellen- und Spaltennamen gegen das echte Schema. SQL ist immer parametrisiert; Namen von
Tabellen und Spalten kommen nie aus einer Anfrage.

Schema: `db/schema.py`. Eine Änderung braucht `SCHEMA_STEP` + 1 in `uimmo/version.py` und einen Eintrag in
`MIGRATIONS` unter der neuen `SCHEMA_VERSION` (siehe „Versionen und Releases“). Eine
frische Datenbank führt `SCHEMA` aus, eine ältere die fehlenden Migrationen; eine neuere wird nicht geöffnet.

## Der Türsteher (`web/http.py`)

Jede Anfrage läuft durch `process`. Dort stehen die Regeln, nicht in den Seiten:

| Regel | Umsetzung |
|---|---|
| Ohne Benutzer nur die Ersteinrichtung | Umleitung nach `/setup` |
| Ohne Sitzung nur die Anmeldung | `auth=False` nur bei `/login` und `/setup` |
| Aktionen nie per GET | Es gibt keine GET-Route, die Daten ändert (`tests/test_web_gate.py`) |
| CSRF | Jeder POST einer Sitzung trägt deren Token (Feld `csrf` oder Header `X-CSRF-Token`); `Origin` muss zum Host passen |
| Größengrenzen | Je Route (`max_body`), geprüft vor dem Lesen des Bodys; Standard 1 MB, Uploads 60 MB |
| Bestand und Rolle | Routen mit `client=True` öffnen die Datenbank des gewählten Bestands nur bei Freigabe; POST braucht `write` |
| Administrator | `admin=True` für Benutzer, Bestände und SQL-Konsole. Die Daten eines Bestands öffnet auch er nur mit Freigabe (`system.clients_of_user`, `tests/test_admin_grants.py`) |
| Fehler | `ValidationError` wird zur Meldung auf der Herkunftsseite; alles andere wird protokolliert und mit einem festen Satz beantwortet |

Sitzungen: Zufallstoken im Cookie (`HttpOnly`, `SameSite=Lax`, `Secure` hinter HTTPS), in der Datenbank nur
dessen SHA-256. Passwörter als scrypt-Hash. Fünf Fehlversuche in Folge sperren einen Benutzernamen für
30 Sekunden (`system.verify_login`). Gezählt wird je Name, nie je Absenderadresse: Die einzige Adresse, die
eine Anfrage mitbringt, ist ein Kopf, den der Absender selbst schreibt. Der Versuch wird gezählt, bevor das
Passwort verglichen wird; Namen, die es nicht geben kann, bekommen keinen Eintrag, und die Tabelle der
Fehlversuche ist begrenzt (`tests/test_login_throttle.py`).

## Ausgabe und XSS

- HTML entsteht nur über `web/html.py`: `tag('td', wert)` maskiert `wert`. Nur der Typ `Safe`, den dieses Modul
  erzeugt, geht unverändert in die Seite. Seiten verketten kein HTML von Hand.
- **Kein Inline-JavaScript, keine Inline-Styles.** Alle Seiten tragen eine Content-Security-Policy ohne
  `unsafe-inline`. Verhalten wird in `static/app.js` über `data-`Attribute angebunden (`data-post`,
  `data-confirm`, `data-dropzone`, `data-lightbox`, `data-split-editor`, `data-autosubmit`, `data-href`, `data-pick`,
  `data-recent`). Werte vom Server schreibt das Skript nur mit `textContent`.
- Die letzten Suchen (`data-recent`) hält nur der Browser (`localStorage`), je Benutzer und Bestand unter einem eigenen
  Namen; der Server erfährt sie nicht. Sie überdauern das Abmelden, wie es auch die Liste des Browsers täte. Deren
  Aussehen kann eine Seite nicht ändern, deshalb gibt es die eigene.
- Hochgeladene Dateien: Endung auf der Positivliste, Kennbytes müssen passen, der Dateiname wird von der App
  vergeben. Im Browser angezeigt werden nur PDF und Bilder, alles andere wird als Download ausgeliefert. Pfade
  entstehen aus Verzeichnis und gespeichertem Namen und werden geprüft (`files.path_of`).
- XML aus Uploads läuft durch `importers/safe_xml.py` (keine DTD, keine Entities), ZIP wird nur im Speicher
  gelesen und ist in Anzahl, Größe und Kompressionsverhältnis begrenzt.
- CSV-Export stellt Werten, die mit `=`, `+`, `-` oder `@` beginnen, ein Hochkomma voran.

## Oberfläche

Ein Stylesheet (`static/immo.css`) für alle Seiten, Farben über CSS-Variablen nach Systemeinstellung (hell und
dunkel). Der Kopf hat drei Zeilen fester Höhe: Hauptmenü, Untermenü und Filter der Seite, Zeitraum. Darunter das
Raster `grid2Cols`: links die Liste, rechts die Formularspalte mit Blöcken (Überschrift und Knöpfe, Felder,
verknüpfte Bilder und Dokumente).

Der Zeitraum, der Objektfilter, die Listenansicht (kompakt oder umfangreich) und die Sortierung jeder Liste werden
in der Sitzung gemerkt. Eine neue Liste bekommt ihre Sortierung mit `layout.Sorting`: Spaltenkopf → Wert einer
Zeile, `apply` ordnet die Zeilen, `layout.table(..., sorting=…)` macht die Köpfe zu Links. Gesucht wird überall mit
`util.matching`.
Stylesheet und Skript werden lange gecacht; die Adresse trägt die Version (`?v=`). **Eine Änderung an CSS oder
JS braucht einen Versionssprung** in `uimmo/version.py`.

**Listen zum Ankreuzen** (`web/pages_payments.py`, `blocks.document_picker`): `layout.tick` je Zeile, `layout.tick_all`
im Kopf, `layout.row(…, pick=Cent)`. Das Skript zählt mit und kreuzt auch bei einem Klick auf die Zeile an; ohne Skript
bleibt es ein gewöhnliches Formular.

**Jedes Bedienelement hat einen Namen**, der ohne das Drumherum verständlich ist: `forms` und die Filter setzen
`aria-label`, ein Knopf mit erklärendem `title` heißt weiter wie seine Aufschrift, und eine anklickbare Zeile enthält
einen echten Link (`layout.row_link`). So lassen sich die Seiten auch mit der Tastatur, einem Vorleseprogramm oder von
einer KI bedienen. Geprüft ist das bisher für die Seiten, auf denen Dokumente und Zahlungen zusammenkommen
(`tests/test_document_payments.py`).

### Eine Seite hinzufügen

1. Fachlogik in ein Fachmodul, mit `ValidationError` für alles, was der Nutzer beheben kann.
2. `web/pages_xyz.py`: Felder als `forms.Field`-Liste, eine Funktion `_page(req, selected, values, errors)`, die
   GET und den Fehlerfall von POST bedient, und Routen mit `@route`. Formulare schicken POST; nach Erfolg folgt
   eine Umleitung mit `req.flash(...)`.
3. Modul in `web/app.py` importieren, Eintrag in `layout.MENU` oder im Untermenü.
4. Tests: Fachlogik direkt, die Seite über `http.process` (siehe `tests/web_client.py`).

### Einen Importer hinzufügen

Ein Modul in `importers/` mit `parse(data: bytes) -> Statement` (oder einer Liste), eingetragen in
`importers.parse_upload`. Zeilen tragen die Schlüssel aus `banking.TX_FIELDS`; Beträge in Cent, Datum als ISO-Text.
Der Rest der App sieht nur `Statement`.

## Dateien eines Bestands

`data/clients/<ID>/` enthält `immo.db`, `documents/`, `pictures/`, `thumbs/`, `imports/` (Vorschauen
hochgeladener Auszüge, nach 24 Stunden gelöscht) und `backups/`. Dateinamen folgen
`JJJJMMTT - <Kürzel oder Name> - <Betreff> - <ID>.<Endung>` (`files.py`): Objekt vor Kontakt, bei mehreren die
niedrigste ID. Der Betreff sagt, was die Datei ist, auch dem, der ohne die App in den Ordner sieht: die
Beschreibung oder das, was der Name der hochgeladenen Datei sagte (ohne Datum, ohne Gerätenamen wie „scan0001“
oder „IMG_…“, ohne die Wörter für das Objekt). Enthält eines das andere, gilt das mit mehr Inhalt; sagen sie
Verschiedenes, gilt die Beschreibung erst, wenn das Dokument bestätigt ist – vorher ist sie eine Vermutung der
Erkennung. Ohne beides steht der Dokumenttyp da. Ändern sich Datum, Verknüpfungen, Beschreibung oder Typ, werden
Datei und Zeile gemeinsam umbenannt; der ursprüngliche Name bleibt am Dokument gespeichert.

## Hochgeladene Dateien lesen

Eine hochgeladene PDF oder ein Bild liest nie der Serverprozess: Eine Datei, die den Leser lange beschäftigt
oder den Speicher füllt, nähme sonst die ganze App mit. `receipts/isolated.extract` startet je Datei
`python -m uimmo.receipts.worker` über `childproc.run` (Vorbild: uBuchhaltung):

| Grenze | Wo |
|---|---|
| Zeit, hart, für den ganzen Lauf | `isolated.READ_SECONDS`; danach endet das Kind samt allem, was es gestartet hat (POSIX) |
| Speicher und Rechenzeit | `RLIMIT_AS`, `RLIMIT_CPU` im Kind (`childproc.limit_memory`, `limit_cpu`; nur POSIX) |
| Ausgabe | höchstens `isolated.MAX_OUTPUT_BYTES` von stdout werden gehalten |
| Umgebung | nur die Namen aus `childproc.ENV_NAMES`; Einstellungen und Geheimnisse des Servers erbt das Kind nicht |
| Eine Datei zurzeit | `isolated._slot`; Warten zählt in die eigene Zeit |

Das Kind kennt nur die Bytes, die es bekommt, und antwortet mit genau einem JSON-Objekt. Die Elternseite prüft
es streng; als Hinweis gelten nur die festen Sätze des Lesers (`text.NOTES`), nie ein Text, den ein gekapertes
Kind sich ausdenkt. Was schiefgeht, ist ein Ergebnis mit festem Satz und `complete = False`, nie eine Ausnahme.
Gemerkt wird nur ein gelesener Text; ein Lesen ohne Ergebnis wird beim nächsten Mal wiederholt. Direkt, im
eigenen Prozess, liest nur die Demo ihre selbst erzeugten Belege (`read_document(..., trusted=True)`).
Tests: `tests/test_receipt_isolated.py`; echtes Tesseract im Probestart des Images (`tools/probe_reader.py`).

## Tests

`python -m pytest`. Jeder Test hat sein eigenes Datenverzeichnis (`tests/conftest.py`). Feste Daten statt
„heute“. `tests/test_demo_flow.py` prüft den ganzen Ablauf an den Demodaten; die Zahlen dort sind die Messlatte
für Änderungen an Vorschlägen und Erkennung.

### Der Durchlauf über die Formulare

`uimmo/demo/browser.py` ist ein Browser ohne Fenster: Er fragt die App über `http.process`, mit Sitzung und
CSRF-Token, liest aus jeder Seite Formulare, Knöpfe und Ablageflächen und schickt ein Formular so ab, wie es ein
Browser täte – jedes Feld mit dem Wert, den die Seite ihm gab, geändert nur, wo etwas eingetippt wird. Ein Feld,
das das Formular nicht hat, oder ein Eintrag, den eine Auswahl nicht kennt, ist ein Fehler. `walk.py` gibt damit
einen ganzen Bestand ein und bricht ab, sobald ein Formular etwas ablehnt, das es nehmen soll. Was der Durchlauf
gefunden hat, steht einzeln in `tests/test_form_findings.py`; `tests/test_walk.py` prüft sein Ergebnis.

**Die Sonderfälle** (`oddities.py`) sind einzelne Abläufe, jeder eine Methode mit `@case`: zimmerweise
Vermietung, Mieter gleichen Namens, Rücklastschrift, Kaution in Raten, ein Umzug im Haus, Zählertausch, eine Rechnung
für zwei Häuser, eine Gasrechnung über zwei Jahre mit ihren Abschlägen, neue Vorauszahlungen in einer Staffelmiete,
Mieter, die nur im hochgeladenen Vertrag stehen, Listen umschalten und sortieren … Jeder gibt ein, was er braucht, und
sagt mit `expect`, was ein Nutzer am Ende sieht. Er lässt sich deshalb allein und beliebig oft durchspielen:

```
python -m uimmo.demo.oddities --list              die Fälle mit ihren Namen
python -m uimmo.demo.oddities meter_exchange      nur dieser, in einem neuen Ordner
python -m uimmo.demo.oddities --data <Ordner>     alle, um das Ergebnis danach in der App anzusehen
```

Ein neuer ungewöhnlicher Fall kommt dort hinein, aus den Schritten von `steps.py`; der Demo-Bestand und
`tests/test_oddities.py` haben ihn dann von selbst. Was ein Fall findet, bekommt einen gezielten Test in
`tests/test_odd_findings.py`.

Ein neues Formular oder ein neues Feld gehört in den Durchlauf, wenn es zu einem der Fälle dort gehört. Was das
Skript der Seite im echten Browser tut (Token ergänzen, `data-post`, Hochladen, „Zeile hinzufügen“), macht
`browser.py` von Hand nach; ändert sich `app.js` dort, ändert sich `browser.py` mit. Er muss dabei prüfen, ob der
Knopf überhaupt wirken kann: „Zeile hinzufügen“ stand lange außerhalb des Editors und tat in keinem Browser etwas,
während der Durchlauf seine Zeilen selbst ergänzte. Einen Fehler im Skript
selbst findet der Durchlauf deshalb nicht: Was `app.js` neu tut, wird einmal im echten Browser angesehen.

Im Image liest Tesseract auch Fotos, auf den meisten Rechnern mit den Tests nicht. Ein Fall mit einem Foto muss
beides vertragen; der Probestart des Images spielt deshalb alle Fälle und bricht den Release ab, wenn einer dort
anders ausgeht.

Ein POST-Formular bekommt sein Token im Skript an genau einer Stelle (`addToken`). Schickt das Skript ein
Formular selbst ab, dann über `sendForm` und nie über `form.submit()`: Das löst kein „submit“-Ereignis aus, und
das Formular ginge ohne Token hinaus.

### Seiten, die eine Aktion zeichnet

Der Entwurf einer Abrechnung ist ein einziges Formular, damit kein Knopf etwas Eingetipptes verliert. Felder in anderen
Kästen nennen es mit `form="statement"`. Die Eingabetaste drückt dabei den ersten Knopf des Formulars in der Reihenfolge der
Seite. Stünde das nicht „Speichern“, bekommt der Kasten davor ein verstecktes „Speichern“ (`pages_advances.draft_box`).

Lehnt eine Aktion ihr Formular ab, zeichnet sie die Seite selbst neu (Status 400). Die Adresse der Anfrage ist
dann die der Aktion. Links, Filter und Zeitraumknöpfe der Seite bauen deshalb auf `req.view` und nie auf
`req.path`: Das ist für eine Aktion die längste Seitenadresse, unter der sie liegt (`/leases` für
`/leases/term/save`).

## Versionen und Releases

Eine Quelle: `uimmo/version.py` mit `MAJOR.MINOR.PATCH`, dasselbe Schema wie bei uBuchhaltung.

- **PATCH** +1 bei jeder Änderung an der App. Reine Doku- und CI-Änderungen bekommen keinen Sprung.
- **MINOR** zählt die Schemaänderungen: Ändert sich `db/schema.py`, steigt `SCHEMA_STEP` um eins und `PATCH`
  geht auf 0. Die Datenbank trägt `MAJOR × 1000 + SCHEMA_STEP` als `PRAGMA user_version`.
- **MAJOR** von Hand bei großen Umbrüchen; `SCHEMA_STEP` und `PATCH` gehen dabei auf 0.

**Ein Versionssprung auf `main` ist der Release.** Der Workflow `.github/workflows/release.yml` („Tests und
Release“) arbeitet in drei Stufen:

1. **Tests** auf Python 3.11, 3.12 und 3.13, bei jedem Push auf `main` und jedem Pull Request.
2. **Image** (nicht bei Pull Requests): baut das Docker-Image, startet es einmal zur Probe – der Container muss
   auf `/healthz` und `/login` antworten, die Demodaten anlegen können, die App darf nicht als root laufen – und
   veröffentlicht es als `ghcr.io/nobsevomberg/uimmo`. Ohne neue Version nur mit dem Tag `:edge`; mit einer
   Version ohne Tag zusätzlich `:X.Y.Z`, `:X.Y`, `:latest` (ab Version 1 auch `:X`).
   Mit der Variable `DOCKERHUB_USERNAME` und dem Secret `DOCKERHUB_TOKEN` im Repo geht dasselbe Image mit
   denselben Tags zusätzlich nach Docker Hub (`nobsevomberg/uimmo`, darauf zeigt die Vorlage für Unraid); ohne
   beides, etwa in einem Fork, bleibt es bei ghcr.io.
   Der Grund: Die Community Applications von Unraid zeigen als Download-Zahl die Pulls des
   Docker-Hub-Repositorys, ein Image nur auf ghcr.io hat dort keine.
   Von Hand auf `main` gestartet (*Actions → Run workflow*), baut der Workflow die Release-Tags der aktuellen
   Version neu, zum Beispiel nach Sicherheitsupdates des Basis-Images.
3. **Release**: Kam eine Version ohne Tag an, entstehen danach der Tag `vX.Y.Z` und das GitHub-Release mit
   automatischen Notizen.

**Schutz von `main`** (Ruleset `main`, eine Einstellung des Repos auf GitHub, nicht im Code): Änderungen kommen
über einen Pull Request, der die Status „CLA-Zustimmung“ und `pytest (Python 3.11)`, `pytest (Python 3.12)`,
`pytest (Python 3.13)` braucht; `main` lässt sich nicht löschen oder überschreiben. Die Administratorrolle ist
ausgenommen, der Owner pusht weiter direkt. Die Namen der Testprüfungen kommen aus dem Workflow: Ändert sich
dort die Liste der Python-Versionen, zieht das Ruleset mit (`tests/test_version.py`).

Scheitert eine Stufe, gibt es die folgenden nicht. Schreiben dürfen nur die Jobs „image“ und „release“, und
beide laufen nie für einen Pull Request. Alle Actions sind auf einen Commit festgelegt
(`tests/test_workflow_pins.py`); was Dockerfile, Startskript, Compose-Datei und Workflow gemeinsam voraussetzen
(Port, Datenordner, Benutzer, Name des Images), hält `tests/test_container.py` fest.

## Beiträge von außen: CLA-Prüfung

Übernommen aus uBuchhaltung, samt Tests: `tools/cla_check.py` (nur Standardbibliothek), `.github/workflows/cla.yml`
und `cla-trigger.yml`. Diese Dateien sind deutsch kommentiert wie ihr Original und bleiben mit ihm abgleichbar.

- `cla-trigger.yml` („CLA-Anstoß“) läuft bei jedem neuen oder geänderten Pull Request, hat keine Rechte und tut
  nichts. Sein Start und sein Ende stoßen `cla.yml` an; dessen zweites Ereignis sind Kommentare an Pull Requests.
- `cla.yml` läuft immer mit dem Stand des Standard-Branches, nie mit Code aus dem Pull Request, und checkt nur
  das Prüfskript und `CLA.md` aus. Die Checkout-Action ist auf einen Commit festgelegt
  (`tests/test_workflow_pins.py`).
- Das Skript verlangt vom Eröffner und von jedem weiteren Commit-Autor einen eigenen Kommentar mit dem Satz aus
  `CLA.md` samt Fassung in einer eigenen Zeile. Es setzt am Kopf-Commit den Status „CLA-Zustimmung“ und hält jede
  Zustimmung in einem eigenen Kommentar fest. Der Inhaber des Repos und Bot-Konten sind ausgenommen.
- Ändert sich `CLA.md`, bekommt es eine neue Fassungsnummer; der Satz in `CONTRIBUTING.md` und in der
  PR-Vorlage zieht mit (`tests/test_cla_check.py`, Teil 7).

## Arbeiten mit Agenten

`CLAUDE.md` nennt die Regeln für jede Sitzung, `docs/agenten.md` die Rollen (scout, implementer, tester,
license-reviewer) und den Aufbau eines Auftrags. Aufgaben für Sonnet und Haiku laufen über nanobot; ein Auftrag
steht für sich allein, mit absoluten Pfaden, und sein Bericht wird nachgeprüft.
