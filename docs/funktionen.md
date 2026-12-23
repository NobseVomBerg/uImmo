# Funktionen je Seite

Alle Seiten haben denselben Kopf: Hauptmenü, darunter Untermenü und Filter der Seite, darunter der Zeitraum
(aktuelles Jahr und die drei davor, „Alle“, Von–Bis) und ganz rechts der Name der App mit ihrer Version.
Zeitraum, Objektfilter und Listenansicht gelten für die ganze Sitzung. Ein gewähltes Objekt ist an der blau
umrandeten Auswahl zu erkennen; gesetzt wird der Filter nur durch diese Auswahl oder einen Filter-Link, nicht
durch den Weg zu einem leeren Formular („Neuer Mietvertrag“ an einer Wohnung). Die Belege-Liste sagt, wie viele
Dokumente der Objektfilter ausblendet, und zeigt bei einer Wohnung auch die Papiere ihres Hauses. Rechts oben
stehen der Bestand (bei mehreren als Auswahl), der Benutzer und „Abmelden“; dieser Teil bleibt auch im schmalen
Fenster ganz sichtbar, die Links des Hauptmenüs lassen sich dann seitlich schieben. Wer nur Leserecht hat, sieht
die Seiten ohne Knöpfe zum Ändern.

Das Grundmuster: links die Liste, ein Klick auf eine Zeile lädt den Eintrag rechts ins Formular. Rechts oben
Überschrift und Knöpfe, darunter die Felder, darunter verknüpfte Daten.

**Sortieren:** Ein Klick auf einen Spaltenkopf sortiert die Liste, ein zweiter dreht die Richtung um; der Pfeil
zeigt, wonach sortiert ist. Datum und Beträge beginnen mit dem größten Wert, Texte mit A, Zahlen in Texten nach
ihrer Größe („WE2“ vor „WE10“); Zeilen ohne Wert stehen am Ende. Bei den Objekten bleiben die Einheiten unter
ihrem Haus. Die Wahl gilt je Seite für die ganze Sitzung, auch mit Suche und Filtern.

**Suchen:** ohne Rücksicht auf Groß- und Kleinschreibung, Umlaute und Akzente. Gesucht wird, was eingetippt ist;
findet das nichts, zählen Zeilen, in denen alle Wörter vorkommen („Jan Müller“ findet „Müller, Jan“).

## Übersicht `/`

Kennzahlen des Bestands; „Zu erledigen“ (offene Kontobewegungen, unbestätigte Belege, Belege ohne Kontobewegung,
hochgeladene Mietverträge ohne angelegten Vertrag); Mietrückstände des laufenden Jahres (Soll gegen Ist);
Einnahmen und Ausgaben des gewählten Zeitraums nach Gruppen; Stand der Nebenkostenabrechnung des Vorjahres je
Objekt. Bei leerem Bestand eine Liste der ersten Schritte.

## Objekte `/properties`

Liste: Kürzel, Art, Bezeichnung, Anschrift, Wohnfläche; in der umfangreichen Ansicht mit Vorschaubild,
Nutzfläche, Anteil und Zusatzinfos. Einheiten stehen eingerückt unter ihrem Objekt. Filter: alle, nur Objekte,
nur Einheiten.

Formular: Eigentumsform (Alleineigentum, WEG, Einheit), „Gehört zu“, Objektart, Kürzel, Anschrift, Lage,
Flächen, Miteigentumsanteil, Summe der Anteile, Zimmer, Baujahr, Zusatzinfos, aktiv.

- Ganze Objekte brauchen Grundstücks- und Wohnfläche. Eine Einheit braucht ihr Objekt; Teileigentum in einer
  WEG braucht einen Anteil. Die Wohnfläche einer Einheit wird aus dem Anteil vorgeschlagen und ist änderbar,
  die Grundstücksfläche wird nur angezeigt.
- Eine neue Einheit ohne „Gehört zu“ bringt ihr Gebäude mit: Es entsteht als WEG mit Anschrift, Baujahr und
  Summe der Anteile aus dem Formular und heißt wie das Kürzel der Einheit vor dem letzten Bindestrich
  („Garten5-WE3“ ergibt „Garten5“), sonst wie die Straße. Gibt es ein Objekt dieses Namens schon, wird nichts
  angelegt und auf „Gehört zu“ verwiesen. Die Flächen des Gebäudes bleiben leer; am Gebäude und an der Einheit
  steht, was noch fehlt, und beim nächsten Speichern des Gebäudes wird es verlangt.
- **Anschrift einer Einheit:** Das Formular zeigt die des Gebäudes. Bleibt sie unverändert, gilt sie als die des
  Gebäudes und folgt ihm, wenn sie dort geändert wird (die Meldung nennt dann die betroffenen Einheiten). Hat die
  Einheit eine andere Hausnummer oder liegt ihr Eingang in einer anderen Straße, wird sie einfach überschrieben;
  unter dem Feld steht, welcher Fall gilt. Wieder wie das Gebäude: dessen Anschrift eintragen oder die Felder
  leeren.
- Ergeben die Einheiten nicht die Wohnfläche oder die Anteile des Objekts, steht ein Hinweis da.
- „?“ oben rechts im Formular zeigt eine kurze Hilfe, was für ein eigenes Haus und was für eine Wohnung in
  einer WEG anzulegen ist; bei leerem Bestand ist sie von Anfang an offen. Der Baustein (`layout.help_button`,
  `layout.help_box`) ist für weitere Formulare gedacht.
- Knöpfe: Speichern, Als neu speichern, Löschen (auf Wunsch mit den Dateien, die nur hier verknüpft sind);
  darunter „Nebenkostenabrechnung erstellen“, „Buchungen“, „Neue Einheit“.
- **Eigentümer:** Kontakt, Bruchteil, Kauf, Verkauf. Zur Auswahl stehen nur Kontakte mit dem Häkchen
  „Eigentümer“. An einem WEG-Gebäude wird keiner eingetragen: Dort stehen zum Lesen die Eigentümer der angelegten
  Wohnungen; gepflegt werden sie an der Wohnung.
- Weitere Blöcke: Mietverträge, Bankkonten, Bilder (Ablagefläche,
  Vorschau, Vollansicht mit Pfeiltasten, Download, Eigenschaften), Dokumente.

Ein Objekt mit Mietverträgen, Buchungen oder Abrechnungen lässt sich nicht löschen, nur auf inaktiv setzen.

## Kontakte `/contacts`

Filter nach Rolle (Eigentümer, Mieter, Dienstleister) und Suche. Formular: Art, Anrede, Name, Firma, Anschrift,
E-Mail, Telefon, Rollen, Bankverbindungen (eine IBAN je Zeile, geprüft), Suchbegriffe, Zusatzinfos. Blöcke:
Objekte und Verträge des Kontakts, Bankkonten, Bilder, Dokumente.

## Mietverträge `/leases`

Liste der Verträge, die den gewählten Zeitraum berühren, mit Status (aktiv, beendet, künftig). Formular:
Einheit, bis zu drei Mieter, Kennung, Beginn, Ende, Kaution, Zahltag; bei einem neuen Vertrag gleich die erste
Miethöhe. Wer noch kein Kontakt ist, wird als „neuer Kontakt …“ mit Anrede, Vorname und Name mit angelegt.

- **Miethöhe im Zeitverlauf:** Kaltmiete, Betriebskosten- und Heizkosten-Vorauszahlung, Sonstiges, Personen,
  jeweils „gültig ab“. Eine Mietanpassung ist ein neuer Eintrag.
- **Mieterkonto:** je Monat Soll (aus der Miethöhe, angebrochene Monate nach Tagen), Ist (die für diesen Monat
  gebuchten Mieten) und Differenz. Eine Mietzahlung ist eine Buchung „Miete“, gleich wie hoch sie ist. Geht ihr
  Zeitraum über mehrere Monate (zwei Mieten auf einmal, eine Jahrespacht), zählt sie für jeden davon.
- Je Einheit dürfen sich zwei Verträge nicht überschneiden.
- **Aus einem hochgeladenen Mietvertrag:** Ein einzelner Mietvertrag, auf ein Objekt, einen Kontakt, unter „Belege“
  oder auf die Fläche über dem leeren Formular gezogen, führt gleich zum Formular des Vertrags. Links steht das
  Papier, rechts das Formular, vorbelegt mit dem, was bekannt ist: zuerst die Einheit, auf die es gezogen wurde, und
  was am Beleg eingetragen ist (Kontakt, Objekt, Zeitraum), dann, was sich lesen ließ (Mieter, Einheit, Beginn,
  Ende, Kaltmiete, Vorauszahlungen, Sonstiges, Kaution, Personen, Vertragsnummer). Unter jedem Feld steht die
  Fundstelle, und wo das Formular etwas anderes sagt als der Vertrag, auch das. Mieter ohne Kontakt stehen als
  „neuer Kontakt …“ da. Gespeichert wird nur, was im Formular steht; damit ist das Dokument verknüpft und bestätigt.
- **Vertrag fehlt:** Solange es zu einem hochgeladenen Mietvertrag keinen Vertrag gibt, gilt das Dokument nicht als
  erledigt, auch wenn es gespeichert ist. Es trägt „Vertrag fehlt“ statt „bestätigt“ und steht mit „Mietvertrag
  anlegen“ oben auf dieser Seite und an seinem Objekt. „Nur ablegen“ behält das Papier ohne Vertrag, etwa das eines
  früheren Mieters. Gibt es den Vertrag schon, bietet das Formular an, das Dokument zu ihm zu legen.
- **Eigennutzung:** Wohnt der Eigentümer selbst in einer Einheit, wird das wie ein Vertrag eingetragen, mit dem
  Eigentümer als Nutzer und dem Haken „Eigennutzung“. Seine Personen zählen bei der Umlage mit; sein Anteil
  bleibt bei ihm, es gibt kein Anschreiben und keinen Rückstand.

## Konten `/accounts`

Liste mit Saldo (Anfangsbestand plus Bewegungen) und Zahl offener Bewegungen. Formular: Name, Kontoart, IBAN,
BIC, Bank, Inhaber, Anfangsbestand. Block Verknüpfungen: mit Objekten und Kontakten. Ein Konto, das zu genau
einem Objekt gehört, schlägt dieses Objekt bei jeder Buchung vor.

## Buchungen

### Kontobewegungen `/transactions`

Filter: Konto, Status (offen, gebucht, ignoriert), Objekt, Suche, Zeitraum. Offene Zeilen zeigen ihren besten
Vorschlag mit Bewertung; grün heißt sicher. „Sichere Vorschläge buchen“ bucht alle offenen Bewegungen der
Liste, deren bester Vorschlag sicher ist, die ältesten zuerst.

Rechts zur gewählten Bewegung:

- Angaben der Bank; „Ignorieren“ (nicht relevant) oder „Buchung aufheben“.
- **Vorschläge** mit Gründen und Zeilen; „Übernehmen“ bucht, „Im Editor ändern“ lädt die Zeilen in den Editor.
- **Editor:** eine oder mehrere Zeilen mit Betrag, Kostenart, Objekt, Mietvertrag, Zeitraum, Text, Lohnanteil.
  Der Rest zum Betrag der Bewegung wird mitgerechnet; gebucht wird nur, wenn die Zeilen den Betrag ergeben.
  „Zuordnung merken“ lernt für das nächste Mal. „Zeile hinzufügen“ teilt die Bewegung auf. Wird die Buchung
  abgelehnt (falsche Summe, fehlende Kostenart), bleiben die eingegebenen Zeilen stehen.
- **Belege:** verknüpfte Dokumente, Auswahl passender Belege (★), Ablagefläche für einen neuen Beleg.
- **Kontoauszüge hochladen:** die Ablagefläche des Imports, immer da, auch ohne gewählte Bewegung.

Nach dem Buchen springt die Seite zur nächsten offenen Bewegung der Liste, in ihrer Sortierung und mit ihrer
Suche. Auch „Sichere Vorschläge buchen“ bucht genau das, was die Liste zeigt.

### Journal `/transactions/journal`

Alle Buchungen mit Datum, Objekt, Kostenart, Text, Zeitraum und Betrag, wahlweise nach Leistungszeitraum oder
nach Buchungsdatum, mit Summen für Einnahmen, Ausgaben und Überschuss. Rechts: Buchungen ohne Kontobewegung
anlegen (Barzahlung, Korrektur) und die Summen je Kostenart.

### Import `/transactions/import`

Kontoauszüge auf die Ablagefläche „Kontoauszüge hochladen“ ziehen oder dort anklicken (CAMT als XML oder ZIP,
CSV; bis zu 24 Dateien auf einmal, sie teilen sich eine Vorschau). Dieselbe Fläche steht rechts auf der Seite der
Kontobewegungen. Das Konto wird über die IBAN des Auszugs gefunden; nennt der Auszug keine, gibt es daneben das
Formular mit Kontowahl. Lässt sich eine der Dateien nicht lesen, wird nichts angenommen und die Datei genannt. Die
Vorschau zeigt jede Zeile als neu, doppelt oder „prüfen“ (gleicher Tag und Betrag, anderer Text) und die
Hinweise des Importers (Saldo stimmt nicht, vorgemerkte Umsätze übergangen). Erst „Neue Umsätze importieren“
schreibt. Ein Import lässt sich als Ganzes zurücknehmen.

### Regeln `/transactions/rules`

Gelernte und von Hand angelegte Regeln: Merkmale (IBAN, Name enthält, Verwendungszweck enthält, Richtung) und
Ziel (Kostenart, Objekt, Kontakt). Alle angegebenen Merkmale müssen zutreffen.

## Belege `/documents`

Filter: Typ, Status (neu, gelesen, Vertrag fehlt, bestätigt, ohne Kontobewegung), Objekt, Suche (auch im Text der
Dokumente), Zeitraum. Neue Dokumente werden beim Hochladen sofort gelesen. Was auf ein Objekt gezogen wurde, gehört
zu ihm, solange der Text kein anderes nennt.

Rechts zum gewählten Dokument: Öffnen, Herunterladen, „Neu lesen“, „Mit Modell lesen“ (wenn eingerichtet);
Felder (Typen, Grundtyp, Datum, Beschreibung, Kontakt, Objekt, Zeitraum); „Speichern und bestätigen“, bei einem
Mietvertrag ohne Vertrag „Speichern und weiter zum Mietvertrag“ oder „Nur ablegen“. Nur beim Grundtyp „Beleg“
kommen Betrag, Nummer, Aussteller, IBAN, Kostenart, Kostenträger und Lohnanteil dazu: Ein Mietvertrag, ein Plan
oder ein Schreiben hat sie nicht, und die Erkennung liest sie dort auch nicht. Die Zeilen folgen der Auswahl
sofort; beim Speichern als Basisdokument bleiben ihre Werte unangetastet. Darunter:

- **Mietvertrag: gelesene Angaben** bei einem Mietvertrag, mit Fundstellen. Über den Feldern steht, zu welchem
  Vertrag er gehört oder dass der noch fehlt (siehe Mietverträge).
- **Passende Kontobewegungen** mit Bewertung und „Verknüpfen und buchen“.
- **Erkennung:** jedes gelesene Feld mit Fundstelle und Quelle (Regel, Modell, Bestand, Angabe), dazu Hinweise.
- **Kostentabelle** bei einer Hausgeldabrechnung oder einem Wirtschaftsplan: jede gelesene Zeile mit Fundstelle,
  Kosten des Hauses, Schlüssel, Anteil, was davon umlagefähig ist, und der Kostenart; ob die Summen des Papiers
  zu den gelesenen Zeilen passen; Hausgeld und Ergebnis. Beim Wirtschaftsplan das neue Hausgeld je Monat mit
  Beginn, die umlagefähigen Kosten je Monat und zum Vergleich die Vorauszahlung des laufenden Mietvertrags. Von
  der Hausgeldabrechnung führt ein Knopf in die offene Nebenkostenabrechnung des Objekts.
- **Verknüpfungen** mit Objekt, Kontakt, Mietvertrag; **Vorschau** für PDF und Bilder.

Dieselbe Datei wird nur einmal abgelegt; ein zweiter Upload ergänzt nur die Verknüpfung. Der Name der Datei im
Ordner des Bestands sagt, was sie ist (Datum, Objekt, Betreff, Nummer) und folgt späteren Änderungen;
`architektur.md`, „Dateien eines Bestands“.

## Bilder `/pictures`

Liste mit Vorschau, Filter nach Bildtyp, Suche. Formular: Bildtyp, Datum, Beschreibung, Verknüpfungen. Vor dem
Löschen nennt die Rückfrage, womit das Bild verknüpft ist.

## Abrechnungen `/settlements`

Neue Abrechnung: Objekt, Zeitraum, Art der Vorauszahlungen. Zur gewählten Abrechnung links das Ergebnis je
Nutzer (Einheit, Zeitraum, Tage, Kostenanteil, Vorauszahlung, Nachzahlung oder Guthaben, PDF-Vorschau) mit
aufklappbarer Herleitung, rechts Titel, Hinweise und die Kostenposten (aufnehmen, Bezeichnung, angesetzter
Betrag, Schlüssel, Zählerart, Einheit, Lohnanteil). „Abschließen und PDFs ablegen“ sperrt die Posten und legt je
Mietvertrag ein PDF ab; „Wieder öffnen“ nimmt das zurück. Rechenregeln: `nebenkosten.md`.

**Aus der Hausgeldabrechnung** (bei einer WEG, oder sobald eine Hausgeldabrechnung zum Objekt abgelegt ist): die
Abrechnungen der Hausverwaltung, die zu diesem Objekt und Jahr gehören. „Posten übernehmen“ zeigt die
Kostentabelle des Papiers mit Fundstellen. Angekreuzt ist, was das Papier als umlagefähig ausweist und einer
umlagefähigen Kostenart zugeordnet werden konnte; Bezeichnung, Betrag und Kostenart lassen sich ändern. Die
gewählten Posten gehen als direkte Kosten der Einheit in die Abrechnung; die Kosten des Hauses und der Schlüssel
des Papiers erscheinen im Anschreiben. Ein zweites Übernehmen ersetzt das erste. Ist für eine Einheit mit
übernommenen Posten keine Grundsteuer angesetzt, steht ein Hinweis da.

## Stammdaten `/masterdata`

- **Kostenarten:** Bezeichnung, Art, Gruppe, umlagefähig, Standard-Schlüssel, Zählerart, Nummer nach § 2
  BetrKV, Stichwörter, Reihenfolge.
- **Umlageschlüssel je Objekt:** je umlagefähiger Kostenart ein abweichender Schlüssel, und unter „Nimmt nicht
  teil“ die Einheiten, die von dieser Kostenart nichts tragen (eine Wohnung mit eigenem Eingang nichts von der
  Treppenhausreinigung). Mindestens eine Einheit muss übrig bleiben.
- **Zähler:** je Einheit, mit Ständen. Bei einem Zählertausch bekommt der alte einen letzten Stand und der neue
  einen eigenen Eintrag mit seinem ersten Stand; die Abrechnung zählt beide zusammen (`nebenkosten.md`).

## Einstellungen `/settings`

- **Allgemein** (für den Bestand, in dem man gerade arbeitet): Absender, Anschrift, IBAN für Nachzahlungen, Texte und Zahlungsziel der Abrechnung, Endpunkt und
  Name des Modells; eigenes Passwort ändern.
- **Daten:** ganze Datenbank als SQL, einzelne Tabelle als CSV oder SQL (auf Wunsch nur für ein Objekt),
  Sicherung als ZIP (Datenbank und Dateien), Übersicht der Tabellen. Für Administratoren die SQL-Konsole: ohne
  Haken nur lesend, mit „Schreiben erlauben“ alle Befehle in einer Transaktion.
- **Benutzer** (Administratoren): anlegen, Passwort setzen, sperren, Bestände freigeben (lesen oder schreiben).
  Die Freigabe gilt für jeden, auch für Administratoren.
- **Bestände** (Administratoren): anlegen, umbenennen, deaktivieren, Benutzer freigeben. Mehrere braucht nur,
  wer Immobilien für andere verwaltet (je Kunde einer); für eigene Immobilien genügt der eigene Bestand.
- **Info:** Version, Datenverzeichnis, ob Tesseract vorhanden ist, Grenzen.
