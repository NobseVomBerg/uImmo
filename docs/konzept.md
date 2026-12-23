# Konzeptprüfung der `todo.md` (Stand 19.12.2026)

Die `todo.md` bleibt als ursprüngliches Lastenheft unverändert liegen. Diese Datei hält fest, was die Prüfung
ergeben hat und welche Entscheidungen daraus folgen. Die Feinplanung steht in `architektur.md` und
`datenmodell.md`, offene Punkte in `aufgaben.md`.

## Ergebnis in Kürze

Das Konzept trägt: lokale Web-Anwendung in Python, SQLite, Seiten mit Liste links und Formular rechts, Bilder
und Dokumente an Objekten und Kontakten, Konten und Buchungen nach dem Vorbild von uBuchhaltung. Für eine
Immobilienverwaltung, die Nebenkosten abrechnen soll, fehlen aber tragende Teile. Sie sind unten aufgeführt und
in der ersten Ausbaustufe umgesetzt, soweit die Nebenkostenabrechnung sie braucht.

## Entscheidungen des Owners (19.12.2026)

| Frage | Entscheidung |
|---|---|
| Kunden | Je Kunde einer Hausverwaltung ein **Bestand**: eigene SQLite-Datei, eigener Dateiordner. Wer eigene Immobilien verwaltet, hat nur den eigenen Bestand. Benutzer werden je Bestand freigegeben, auch Administratoren. |
| Umfang | Erste Stufe: Mietverwaltung komplett, WEG im Datenmodell vorbereitet. Hausgeldabrechnung und Wirtschaftsplan folgen. |
| Belegerkennung | Feste Regeln, dazu ein lokales Modell (Ollama-Endpunkt) als Option. |
| Git | Commits je Meilenstein, mit Push. |

## Was fehlte

1. **Mietvertrag als eigener Datensatz.** In der `todo.md` stehen Einzug und Auszug am Kontakt. Ein Mieter kann
   aber mehrere Einheiten mieten, ein Vertrag kann mehrere Mieter haben, und die Miete ändert sich über die Zeit.
   Umgesetzt: `Leases` (Einheit, Beginn, Ende, Kaution), `LeaseTenants`, `LeaseTerms` (Kaltmiete und
   Vorauszahlungen mit „gültig ab“, dazu die Personenzahl).
2. **Eigentum als Beziehung.** Kauf- und Verkaufsdatum gehören zur Beziehung Objekt–Eigentümer, nicht zum
   Kontakt (ein Eigentümer kann mehrere Objekte zu verschiedenen Zeiten haben). Umgesetzt: `Ownerships` mit
   Anteil, Von und Bis. Ein offenes Ende ist `NULL`, kein Jahr 2500.
3. **Mieteinheiten im Alleineigentum.** Ein Mehrfamilienhaus mit einem Eigentümer hat Wohnungen, die kein
   Teileigentum sind, aber Mietverträge und Kostenanteile brauchen. Die Objekt-Tabelle kennt deshalb drei
   Eigentumsformen: `Sole` (Alleineigentum), `Condominium` (WEG-Gemeinschaft) und `Unit` (Einheit unter einem
   Objekt: Mieteinheit oder Teileigentum mit Miteigentumsanteil).
4. **Kostenarten.** Buchungen brauchen eine Kostenart mit den Merkmalen „umlagefähig“ und
   „Standard-Umlageschlüssel“. Vorbelegt sind die 17 Betriebskostenarten nach § 2 BetrKV, die Einnahmearten
   (Kaltmiete, Vorauszahlungen, Kaution) und die nicht umlagefähigen Ausgaben.
5. **Umlageschlüssel.** Wohnfläche, Nutzfläche, Einheiten, Personen, Miteigentumsanteil, Verbrauch und
   Direktzuordnung, je Objekt und Kostenart überschreibbar.
6. **Zähler und Zählerstände** für die Umlage nach Verbrauch.
7. **Leistungszeitraum an der Buchung.** Die Rechnung für 2025 wird oft 2026 bezahlt. Eine Buchung trägt deshalb
   neben dem Zahlungsdatum den Zeitraum, für den sie gilt. Die Abrechnung liest den Zeitraum, nicht das Datum.
8. **Aufteilung einer Kontobewegung.** Eine Sammelrechnung besteht aus mehreren Kostenarten, mit einer Miete
   kommt manchmal eine Rate der Kaution. Bankbewegung (`BankTransactions`) und Buchung (`Bookings`) sind
   getrennt, eine Bewegung hat beliebig viele Buchungen. Die Miete selbst ist seit 0.3 eine Zeile (Kostenart
   Miete): Ihre Bestandteile stehen im Vertrag und werden für Mieterkonto und Nebenkostenabrechnung errechnet,
   nicht an der Kontobewegung aufgeteilt.
9. **Beleg an Buchung.** Die `todo.md` verknüpft Dokumente mit Objekten und Kontakten, aber nicht mit
   Kontobewegungen. Diese Verknüpfung ist der Kern der Belegerkennung. Seit 0.5 geht sie in beide Richtungen mehrfach:
   Eine Jahresrechnung hat ihre Abschläge und den Rest, auf einen Vertrag wird laufend gezahlt, und zu einer Zahlung
   können Angebot, Rechnung und Quittung gehören.
10. **Dienstleister als Kontakte.** Versorger, Handwerker, Behörden und Verwalter sind Kontakte mit Bankverbindung;
    darüber werden Belege und Kontobewegungen zugeordnet. Der Kontakt hat darum Rollen (Eigentümer, Mieter,
    Dienstleister) statt eines einzigen Typs.
11. **Mieterkonto.** Soll (aus dem Vertrag) gegen Ist (aus den Buchungen) je Monat, als Grundlage für
    Rückstände und für die Zuordnungsvorschläge. Seit 0.5.1 geht es über einen Umzug im Haus hinweg: Ein neuer Vertrag
    derselben Mieter übernimmt Rückstand und Kaution.
12. **Benutzer und Kunden** (vom Owner nachgereicht): Anmeldung, Benutzerverwaltung, getrennte Bestände (bei
    einer Hausverwaltung einer je Kunde) mit Freigaben je Benutzer und Rolle (lesen oder schreiben).
13. **Sicherung.** Neben dem Export als SQL und CSV gibt es die Sicherung eines Bestands als ZIP.

## Was unklar oder widersprüchlich war

- **Mappings:** Die Frage „je eine Tabelle oder eine Abstraktion?“ ist so entschieden: Beziehungen mit eigenen
  Merkmalen bekommen eine eigene Tabelle (`Ownerships`, `Leases`, `LeaseTenants`). Dateien und Konten hängen über
  drei gleich gebaute Tabellen an beliebigen Datensätzen (`DocumentLinks`, `PictureLinks`, `BankAccountLinks` mit
  `EntityType` und `EntityID`). Ein Bild am Gebäude gilt ohne weitere Verknüpfung auch für dessen Einheiten.
- **Flächen bei Teileigentum:** Die Grundstücksfläche einer Einheit wird aus dem Anteil berechnet und nicht
  gespeichert. Wohn- und Nutzfläche sind eigene Werte der Einheit, der Anteil dient nur als Vorschlag.
- **Dokumenttyp mit Mehrfachauswahl:** Ein Dokument trägt eine Liste von Typen (`DocumentTypes`).
- **Grundtyp:** Die `todo.md` trennt „Basis-Dokument“ und „Rechnungen/Zahlungsbelege“ in einem eigenen Feld. Das folgte
  schon aus dem Dokumenttyp, und beim Mietvertrag passte beides nicht: Er ist keine Rechnung, sagt aber, was gezahlt
  wird. Seit 0.5 gibt es das Feld nicht mehr. Die Typen stehen in drei Gruppen (Rechnungen und Zahlungsbelege, Verträge
  und eigene Abrechnungen, Unterlagen), und nach Gruppen lässt sich filtern.
- **Abrechnung „im Formular oder als Unterseite?“:** eigene Seite *Abrechnungen*. Das fertige PDF wird als
  Dokument abgelegt und ist damit auf der Dokumentseite zu finden.
- **Online-Banking:** Für die erste Stufe gibt es den Dateiimport (CAMT, CSV). Eine FinTS-Anbindung braucht
  eine Registrierung des Produkts bei der Deutschen Kreditwirtschaft und steht in `aufgaben.md`.

## Bezeichner

| `todo.md` | Umsetzung |
|---|---|
| sqlight | SQLite |
| Immo | `Properties` |
| OwningType `Object_1Owner`, `Object_WEG`, `Object_Part` | `OwnershipType` `Sole`, `Condominium`, `Unit` |
| ObjektType | `ObjectType` |
| MappingImmo2Owner | `Ownerships` |
| BancAccounts, bankaccounts | `BankAccounts` |
| Contacs | `Contacts` |
| Transactions | `BankTransactions` (Kontobewegung) und `Bookings` (Buchung) |
| Grundriß | Grundriss |
| uBuchhalter | uBuchhaltung |

Tabellen und Spalten stehen in PascalCase, Code und Kommentare sind englisch, die Oberfläche ist deutsch.
Texte der Oberfläche laufen durch eine Übersetzungsfunktion, eine zweite Sprache ist damit eine Tabelle.

## Abweichungen von der `todo.md`

- **Kein Inline-JavaScript.** Alle Skripte liegen in `static/app.js`, die Seiten tragen eine
  Content-Security-Policy ohne `unsafe-inline`. Das ist der wirksamste Schutz gegen XSS und kostet nur die
  Disziplin, Verhalten über `data-`Attribute anzubinden.
- **PDF ohne Fremdbibliothek.** Die Abrechnung wird mit einem kleinen eigenen PDF-Schreiber erzeugt
  (Standardschrift Helvetica, kein PDF/A).
- **Agenten-Aufbau:** Die `todo.md` wünscht ein Orchestrator-Layout mit eigenen Agenten und einen Agenten für
  rechtliche Prüfung. Umgesetzt ist das als `CLAUDE.md` plus Rollenbeschreibungen in `docs/agenten.md`; die
  Agentendateien und Freigaben unter `.claude/` legt der Owner selbst an. Ein Agent kann Urheber- oder
  Patentfragen nicht verlässlich prüfen; die Rolle `license-reviewer` prüft, was sich prüfen lässt: Lizenzen der
  Abhängigkeiten, übernommene Dateien und deren Herkunft.

## Grenzen der ersten Stufe

Keine Hausgeldabrechnung, kein Wirtschaftsplan, kein Mahnwesen, keine Mieterhöhung nach Index oder Staffel,
keine Kautionsabrechnung, kein Serienbrief, kein Online-Banking, keine Heizkostenabrechnung nach
Heizkostenverordnung (deren Ergebnis je Einheit lässt sich als Direktkosten übernehmen). Die Abrechnung ist
ein Rechenwerk und keine Rechtsberatung: Fristen, Formvorschriften und Umlagefähigkeit im Einzelfall prüft der
Vermieter.
