# uImmo

[![Tests](https://github.com/NobseVomBerg/uImmo/actions/workflows/release.yml/badge.svg)](https://github.com/NobseVomBerg/uImmo/actions/workflows/release.yml)
[![Release](https://img.shields.io/github/v/release/NobseVomBerg/uImmo)](https://github.com/NobseVomBerg/uImmo/releases)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](https://www.gnu.org/licenses/agpl-3.0)
[![Docker Ready](https://img.shields.io/badge/Docker-Container-2496ed)](https://hub.docker.com/r/nobsevomberg/uimmo)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776ab)](requirements.txt)
[![SQLite](https://img.shields.io/badge/Datenbank-SQLite-003b57)](docs/datenmodell.md)
[![Selbst gehostet](https://img.shields.io/badge/Betrieb-selbst_gehostet-2e7d32)](DEPLOYMENT.md)
[![Oberfläche: Deutsch](https://img.shields.io/badge/Oberfl%C3%A4che-Deutsch-555555)](docs/funktionen.md)

Selbst gehostete Immobilienverwaltung für das eigene Netz: Objekte und Einheiten, Kontakte, Mietverträge,
Bankkonten mit Kontoauszug-Import, Buchungen mit Vorschlägen, Dokumente mit Erkennung, Bilder und die
Nebenkostenabrechnung als PDF. Mehrere Benutzer; auf Wunsch mehrere getrennte Bestände, etwa je Kunde einer
Hausverwaltung.

Python-Standardbibliothek (`http.server`, `sqlite3`), serverseitig erzeugtes HTML, ein Stylesheet, ein Skript.
Kein Framework, keine Cloud.

<p>
  <a href="docs/bilder/buchungen-hell.png"><picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/bilder/buchungen-dunkel.png">
    <img src="docs/bilder/buchungen-hell.png" alt="Seite Buchungen: links offene Kontobewegungen, jede mit der Sicherheit ihres Vorschlags in Prozent, rechts eine Zahlung an die Stadtwerke mit drei Vorschlägen und ihren Gründen">
  </picture></a>
</p>

Offene Kontobewegungen mit ihren Vorschlägen. Zu dieser Zahlung hat uImmo die abgelegte Wasserabrechnung gefunden und nennt die
Gründe; Grün heißt: sicher genug zum Buchen ohne Nachsehen.

## Einblicke

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/bilder/mietvertrag-hell.png"><picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/bilder/mietvertrag-dunkel.png">
        <img src="docs/bilder/mietvertrag-hell.png" alt="Ein hochgeladener Mietvertrag, daneben das Formular des neuen Mietvertrags mit den gelesenen Angaben und ihren Fundstellen">
      </picture></a>
      <br><b>Verträge lesen:</b> links das Papier, rechts das vorbelegte Formular. Unter jedem Feld steht die Fundstelle.
    </td>
    <td width="50%" valign="top">
      <a href="docs/bilder/zahlungen-hell.png"><picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/bilder/zahlungen-dunkel.png">
        <img src="docs/bilder/zahlungen-hell.png" alt="Elf offene Mietzahlungen eines Mieters, daneben sein Mieterkonto mit Soll, Liste und Differenz je Monat">
      </picture></a>
      <br><b>Zahlungen eines Mieters:</b> alle offenen auf einer Seite, daneben das Mieterkonto, wie es nach dem Buchen aussieht.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/bilder/abrechnung-hell.png"><picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/bilder/abrechnung-dunkel.png">
        <img src="docs/bilder/abrechnung-hell.png" alt="Entwurf einer Betriebskostenabrechnung: links das Ergebnis je Mieter, rechts die Kostenposten mit Umlageschlüssel">
      </picture></a>
      <br><b>Nebenkostenabrechnung:</b> Kosten aus den Buchungen, ein Schlüssel je Posten, Ergebnis je Mieter, auch mit Mieterwechsel und Leerstand.
    </td>
    <td width="50%" valign="top">
      <a href="docs/bilder/anschreiben.png"><img src="docs/bilder/anschreiben.png" alt="Anschreiben an eine Mieterin: Gesamtkosten, Umlageschlüssel, Anteil und Betrag je Kostenart, darunter die Nachzahlung"></a>
      <br><b>Anschreiben:</b> ein PDF je Mietvertrag, mit dem Rechenweg jedes Postens.
    </td>
  </tr>
</table>

Ein Klick zeigt ein Bild in voller Größe. Alle zeigen die erfundenen Demodaten. Ob die App hell oder dunkel ist, richtet sich nach
dem Gerät.

## Schnellstart

```
pip install -r requirements.txt
python main.py --demo
```

Danach <http://localhost:8090/> öffnen. `--demo` legt beim ersten Start den Bestand „Demo Immobilien“ und den
Benutzer `demo` an; das Passwort steht in [uimmo/demo/__init__.py](uimmo/demo/__init__.py). Ohne `--demo`
richtet die erste Seite den Administrator ein und legt seinen eigenen Bestand an. Mehrere Bestände braucht nur,
wer Immobilien für andere verwaltet.

| Option | Bedeutung |
|---|---|
| `--port 8090` | Port des Servers |
| `--host 0.0.0.0` | im ganzen LAN erreichbar (Standard: nur dieser Rechner) |
| `--data DIR` | Datenverzeichnis (Standard `./data`, auch über die Umgebungsvariable `UIMMO_DATA`) |
| `--demo` | Demodaten anlegen, falls sie fehlen |

Oder als Container, ohne Python auf dem Rechner – hier mit den erfundenen Demodaten zum Ausprobieren:

```
docker run --rm -p 8090:8090 -e UIMMO_DEMO=1 nobsevomberg/uimmo:latest
```

Dauerhafter Betrieb im Container (Unraid, Proxmox, Compose), Sicherung, Reverse-Proxy und HTTPS:
[DEPLOYMENT.md](DEPLOYMENT.md). Für Unraid liegt die Vorlage [`unraid-template.xml`](unraid-template.xml) im
Projektstamm.

## Was die Demo zeigt

Die Demodaten sind erfunden und auf jedem Rechner gleich: ein Mehrfamilienhaus mit vier Wohnungen und Garage,
eine vermietete Eigentumswohnung in einer WEG, sieben Mietverträge, zehn Dienstleister, 308 Kontobewegungen von
Januar 2025 bis November 2026, ein Mietvertrag und zehn Rechnungen und Bescheide als PDF.

- **2025 ist durchgebucht.** Der Testablauf hat die Kontoauszüge importiert, die Rechnungen gelesen und jede
  Bewegung gebucht: 140 über einen als sicher eingestuften Vorschlag, 21 über einen bestätigten Vorschlag,
  eine von Hand. An der Grundsteuer hängen ihre vier Raten, an den Abfallgebühren die zwei Hälften. Unter *Abrechnungen* liegt die Nebenkostenabrechnung 2025 als Entwurf, mit Mieterwechsel,
  Leerstand und Umlage nach Wasserverbrauch.
- **2026 ist offen.** Unter *Buchungen* stehen 146 offene Bewegungen mit ihren Vorschlägen, unter *Dokumente* drei
  gelesene, noch nicht bestätigte Rechnungen; zur Jahresabrechnung für Wasser passen zwölf Abschläge und der Rest.
  Hier lässt sich alles ausprobieren.

Die beiden anderen Bestände werden nicht per Code befüllt, sondern beim ersten Start über die Formulare der App
eingegeben, so wie ein Mensch es täte (zusammen etwa eine Minute). **„Demo Familie Sommer“** (`uimmo/demo/walk.py`)
ist ein gewöhnlicher Bestand:

- ein Haus im Alleineigentum mit einem Laden, drei vermieteten Wohnungen und einer, in der die Eigentümer selbst
  wohnen; eine Wohnung mit eigenem Eingang trägt nichts von Treppenhausreinigung, Gartenpflege und
  Allgemeinstrom; dazu Rechnungen für Wasser, Strom, Grundsteuer, Schornsteinfeger, Reinigung, Garten und Müll,
- vier vermietete Wohnungen in drei WEG (zwei von fünf, eine von fünfzehn, eine von fünf) mit drei
  Hausverwaltungen, die ihre Jahresabrechnung und ihren Wirtschaftsplan jede anders schreiben; die Grundsteuer
  fehlt in allen dreien und kommt als eigener Bescheid.

Dort ist alles gebucht und 2025 abgerechnet: 290 Bewegungen von Januar 2025 bis November 2026, 19 Papiere,
neun Anschreiben an Mieter, acht davon mit einer neuen Vorauszahlung. Drei der Mietverträge sind aus ihrem
hochgeladenen Vertrag entstanden: Das Formular war mit dem vorbelegt, was sich aus dem Dokument lesen ließ. Unter
*Abrechnungen* steht bei den WEG-Häusern, welche Posten aus welcher Hausgeldabrechnung stammen; „Wieder öffnen“ macht
eine Abrechnung zum Ausprobieren wieder zum Entwurf.

**„Demo Erbengemeinschaft Vogelsang“** (`uimmo/demo/oddities.py`) sammelt die Sonderfälle: eine alte Mühle,
zimmerweise vermietet, zwei Mieter gleichen Namens, eine Mutter, die für ihren Sohn zahlt, eine bare Miete, die die
Eigentümerin einzahlt, Wohnung und Garage in einer Überweisung, eine geplatzte Lastschrift, Kaution in Raten, ein Umzug
im Haus mit Mietschulden, ein vermietetes Haus, das erst später Wohnungen bekommt, ein Haus mit eigener Wohnung, eigener
Firma und Mietern, ein verpachteter Acker, ein Zählertausch, eine Rechnung für zwei Häuser, eine Gasrechnung
von Juli bis Juni mit ihren Abschlägen, drei Papiere zu einer Zahlung, Mieter, die nur im hochgeladenen Vertrag stehen, ein
alter Mietvertrag, dessen Vorauszahlung längst zweimal angepasst wurde, eine Abrechnung mit neuen Vorauszahlungen, auch in
einer Staffelmiete.
Jeder Fall lässt sich einzeln durchspielen:
`python -m uimmo.demo.oddities --list`.

`python -m uimmo.demo --data <Ordner>` baut die Demo in einen frischen Ordner und druckt die Auswertung.

## Überblick

| Seite | Inhalt |
|---|---|
| Übersicht | Offene Bewegungen und Dokumente, Mietrückstände, Einnahmen und Ausgaben, Stand der Abrechnungen |
| Objekte | Ganze Objekte (Alleineigentum, WEG) und ihre Einheiten, Eigentümer, Konten, Bilder, Dokumente |
| Kontakte | Eigentümer, Mieter, Dienstleister mit Bankverbindungen |
| Mietverträge | Mieter, Miethöhe im Zeitverlauf mit Vorschlägen aus alten Abrechnungen und Zahlungen, Mieterkonto (Soll gegen Ist), Kaution; alle offenen Zahlungen eines Mieters auf einer Seite, auch nach einem Umzug im Haus; ein hochgeladener Mietvertrag führt zum vorbelegten Formular |
| Buchungen | Kontobewegungen mit Vorschlägen, einzeln oder viele auf einmal gebucht, geändert, aufgehoben; Aufteilung, Journal, Jahresübersicht nach Nutzung (vermietet, privat, Firma), Import (CAMT, CSV), Regeln |
| Dokumente | Rechnungen, Verträge und Unterlagen mit Erkennung und Fundstellen; beliebig viele Zahlungen je Dokument und Dokumente je Zahlung |
| Bilder | Bilder mit Vorschau und Vollansicht |
| Abrechnungen | Nebenkostenabrechnung: Posten, Schlüssel, Ergebnis je Nutzer, passende neue Vorauszahlung, PDF je Mietvertrag |
| Stammdaten | Kostenarten, Bankkonten mit Saldo und Verknüpfungen, Umlageschlüssel je Objekt, Zähler und Zählerstände |
| Einstellungen | Absender und Texte, Export, Sicherung, SQL-Konsole, Benutzer, Bestände |

## Dokumentation

| Datei | Inhalt |
|---|---|
| [docs/konzept.md](docs/konzept.md) | Prüfung der ursprünglichen `todo.md`, Entscheidungen, was fehlte |
| [docs/architektur.md](docs/architektur.md) | Aufbau, Schichten, Regeln für jede Änderung, wie man etwas hinzufügt |
| [docs/datenmodell.md](docs/datenmodell.md) | Tabellen und ihre Beziehungen |
| [docs/funktionen.md](docs/funktionen.md) | Jede Seite: was sie zeigt, was sie tut |
| [docs/vorschlaege.md](docs/vorschlaege.md) | Buchungsvorschläge und Belegerkennung: Quellen, Bewertung, Lernen |
| [docs/nebenkosten.md](docs/nebenkosten.md) | Rechenregeln der Nebenkostenabrechnung |
| [docs/api.md](docs/api.md) | JSON-Schnittstelle für eine spätere App |
| [DEPLOYMENT.md](DEPLOYMENT.md) | Betrieb: Installation, Docker (Unraid, Proxmox), Sicherung, Reverse-Proxy, Demodaten |
| [docs/agenten.md](docs/agenten.md) | Rollen und Aufträge für die Arbeit mit Agenten |
| [docs/aufgaben.md](docs/aufgaben.md) | Offene Aufgaben und bekannte Grenzen |

## Tests

```
pip install -r requirements-dev.txt
python -m pytest
```

Die Tests schreiben nie ins echte Datenverzeichnis. `tests/test_demo_flow.py` fährt den ganzen Weg vom Import
bis zum Abrechnungs-PDF und hält fest, dass kein als sicher eingestufter Vorschlag falsch ist.
`tests/test_walk.py` gibt einen zweiten Bestand ganz über die Formulare ein und vergleicht das Ergebnis mit den
Zahlen, aus denen seine Papiere erzeugt wurden. `tests/test_oddities.py` spielt die Sonderfälle durch und sortiert
jede Liste nach jeder Spalte.

## Lizenz

Dieses Projekt steht unter der **GNU Affero General Public License v3.0 oder später (AGPL-3.0-or-later)**. Den
vollständigen Lizenztext findest du in der Datei [`LICENSE`](LICENSE).

Kurz gesagt: Du darfst die Software frei nutzen, weitergeben und verändern. Wenn du sie veränderst und anderen
über ein Netzwerk als Dienst bereitstellst (z. B. als gehostete Anwendung), musst du den vollständigen Quellcode
deiner Version ebenfalls unter der AGPL verfügbar machen. Die Seite *Einstellungen → Info* nennt dafür Lizenz
und Quelle.

Eine kommerzielle Lizenz ohne AGPL-Pflichten ist auf Anfrage erhältlich (Kontakt im Kopf jeder Quelldatei).

Beiträge (Pull Requests) brauchen die Zustimmung zum Contributor License Agreement, je Pull Request per
Kommentar – siehe [`CONTRIBUTING.md`](CONTRIBUTING.md) und [`CLA.md`](CLA.md).

## Grenzen

- uImmo rechnet und ordnet, es berät nicht. Fristen, Formvorschriften und die Umlagefähigkeit von Kosten im
  Einzelfall prüft der Vermieter. Keine Steuerberatung, keine Rechtsberatung, keine GoBD-Zusicherung.
- Die Anwendung ist für das eigene Netz gebaut. Sie gehört nicht ohne vorgeschalteten Schutz (VPN, Reverse
  Proxy mit HTTPS) ins Internet.
- Erste Ausbaustufe: Mietverwaltung. WEG ist im Datenmodell angelegt, Hausgeldabrechnung und Wirtschaftsplan
  fehlen noch. Kein Online-Banking, kein Mahnwesen, keine Heizkostenabrechnung nach Heizkostenverordnung.
- Die Belegerkennung liest PDF mit Textebene. Scans und Fotos brauchen das Programm Tesseract; ohne es werden
  sie abgelegt, aber nicht gelesen.
- Die Erkennungsquoten der Demo stammen aus erfundenen, sauberen Daten. Echte Kontoauszüge und Belege sind
  unordentlicher; die Vorschläge sind dafür gebaut, im Zweifel nachzufragen statt falsch zu buchen.
