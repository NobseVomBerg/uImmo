# Offene Aufgaben und bekannte Grenzen

Erledigtes wird hier gelöscht; die Geschichte steht im `git log`.

## Nächste Ausbaustufe: WEG

- Hausgeldabrechnung je Eigentümer: Verteilung nach Miteigentumsanteil oder gleichmäßig, Rücklage, Status
  Erstellt und Versendet, PDF mit Beilage der relevanten Rechnungen. Der Rechenkern (`billing/engine.py`)
  verteilt schon nach Miteigentumsanteil; es fehlen Eigentümer als Empfänger, Rücklagenentwicklung und die
  Darstellung nach WEG-Recht.
- Wirtschaftsplan aus den Kosten des Vorjahres.
- Zusammenhang Hausgeldabrechnung der WEG ↔ Nebenkostenabrechnung des vermietenden Eigentümers: umlagefähige
  Anteile aus der Hausgeldabrechnung als Posten übernehmen.

## Mietverwaltung

- Heizkostenabrechnung nach Heizkostenverordnung (Grund- und Verbrauchsanteil, Warmwasser).
- Kosten mit Zeitraum über die Jahresgrenze anteilig auf zwei Abrechnungen verteilen.
- Mahnwesen: Mahnstufen und Schreiben aus dem Mieterkonto.
- Mieterhöhung: Staffel und Index, Schreiben, Fristen.
- Kautionsabrechnung beim Auszug; Kautionskonto je Mieter mit Zinsen.
- Übergabeprotokoll, Serienbriefe, Wiedervorlagen und Fristen (Abrechnungsfrist, Vertragsende).
- Jahresübersicht je Objekt für die Anlage V (Einnahmen, Werbungskosten nach Gruppen). Die Summen je Kostenart
  im Journal sind der Anfang.

## Buchungen und Import

- Online-Banking über FinTS. Voraussetzung ist eine Registrierung des Produkts bei der Deutschen
  Kreditwirtschaft; die Zugangsdaten dürfen nicht im Klartext gespeichert werden.
- Weitere Formate: MT940, PDF-Kontoauszüge einzelner Banken (Vorbild: uBuchhaltung, `importers/vbr.py`).
- Zwei Importe desselben Umsatzes aus verschiedenen Formaten (CAMT und CSV) werden nur als „prüfen“ markiert,
  nicht als doppelt erkannt, weil sich die Texte unterscheiden.
- Buchungen nach dem Abschluss einer Abrechnung sperren oder kennzeichnen.

## Belege

- Scans ohne Textebene: Tesseract ist eingebunden, aber auf diesem Entwicklungsrechner nicht installiert und
  deshalb nur mit einer Attrappe geprüft. Im Container ist es enthalten.
- Das Lesen eines PDFs läuft im Serverprozess. Ein bösartiges oder defektes PDF kann die Anfrage lange
  beschäftigen; uBuchhaltung liest dafür in einem eigenen Prozess mit Zeitgrenze (`receipt_reading/isolated.py`).
- Der Modell-Leser ist gegen eine Attrappe getestet, nicht gegen ein echtes Modell.
- E-Rechnungen (XRechnung, ZUGFeRD) strukturiert lesen statt über den Text.
- Mehrseitige Sammelscans in einzelne Belege teilen.

## Oberfläche und App

- Zweite Sprache: Texte laufen durch `i18n.t`, Meldungen mit eingesetzten Werten und die Sätze der Fachmodule
  noch nicht.
- Mobile Seiten oder App: Gerätetoken für die JSON-Schnittstelle, Beleg fotografieren und zuordnen.
- Felder im Objektformular je nach Eigentumsform ein- und ausblenden (heute stehen alle Felder mit Hinweis da).
- Mehrere Dateien eines Kunden gesammelt umbenennen, wenn sich ein Kürzel ändert, läuft synchron in der Anfrage.

## Betrieb und Sicherheit

- Rückspielen einer Sicherung über die Oberfläche.
- HTTPS im Server selbst (heute: Reverse Proxy davor).
- „Angemeldet bleiben“ und Abmelden aller Sitzungen eines Benutzers durch den Administrator.
- Die SQL-Konsole trennt Lesen und Schreiben, hat aber keine Zeitgrenze und keinen Schutz gegen sehr große
  Abfragen.
- Löschkonzept für personenbezogene Daten ausgezogener Mieter (DSGVO): Fristen, Sperren, Löschen.
- Den Status „CLA-Zustimmung“ in einem Ruleset für `main` als Pflicht-Check eintragen (Einstellung des Repos,
  nicht im Code). Die Prüfung selbst ist an einem echten Pull Request von außen noch nicht gelaufen.
- Docker Hub einrichten, damit Unraid eine Download-Zahl zeigt (der Workflow ist vorbereitet):
  1. Konto auf Docker Hub anlegen und dort das öffentliche Repository `uimmo`.
  2. Zugriffstoken mit „Read & Write“ erzeugen (Account settings → Personal access tokens).
  3. Im GitHub-Repo unter *Settings → Secrets and variables → Actions* die Variable `DOCKERHUB_USERNAME`
     (Benutzername in Kleinbuchstaben) und das Secret `DOCKERHUB_TOKEN` anlegen.
  4. Den letzten Lauf „Tests und Release“ erneut ausführen: Er legt auf Docker Hub nur `:edge` an. `:latest`
     und die Versions-Tags entstehen dort mit dem nächsten Release (Versionssprung).
  5. Erst wenn `:latest` auf Docker Hub liegt: in `unraid-template.xml` `Repository` auf
     `<Benutzer>/uimmo:latest` und `Registry` auf `https://hub.docker.com/r/<Benutzer>/uimmo` stellen (Tests in
     `tests/test_container.py` mitziehen) und Docker Hub in `DEPLOYMENT.md` und im README nennen. Vorher
     zeigte die Vorlage auf ein Image, das es nicht gibt.
- uImmo in die Community Applications von Unraid eintragen lassen (Vorlage `unraid-template.xml` und Profil
  `ca_profile.xml` liegen im Projektstamm) – nach dem Schritt davor, damit die Vorlage dort gleich auf
  Docker Hub zeigt. Danach die Zeile dazu in `DEPLOYMENT.md` und ein Badge im README anpassen.
- Herkunft übernommener Bausteine (alle vom selben Rechteinhaber): aus uBuchhaltung `importers/safe_xml.py`,
  `web/multipart.py` und die Logik von `importers/camt.py`; aus uEinkommensteuer `receipts/model.py`.

## Bekannte Grenzen der Vorschläge

- Die Punktwerte in `suggest.py` sind gesetzt, nicht gemessen. Die Demo zeigt, dass die Mechanik trägt; echte
  Auszüge werden zeigen, wo nachzujustieren ist. Messlatte bleibt: kein sicherer Vorschlag darf falsch sein.
- Ein Vermieter mit mehreren Objekten und einem Lieferanten, der im Verwendungszweck kein Objekt nennt,
  bekommt nach der ersten Buchung eine sichere Regel für das zuerst gebuchte Objekt. Erst die zweite, abweichende
  Buchung macht die Regeln mehrdeutig und damit unsicher.
- Sammelüberweisungen (eine Zahlung für mehrere Rechnungen oder mehrere Mieter) werden nicht erkannt.
