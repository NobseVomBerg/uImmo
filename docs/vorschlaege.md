# Buchungsvorschläge und Belegerkennung

Beides folgt derselben Regel: **Das Programm schlägt vor, der Mensch entscheidet.** Jeder Vorschlag nennt
seine Gründe, jedes gelesene Feld seine Fundstelle. Eine automatische Zuordnung gilt nur als „sicher“, wenn
mehrere unabhängige Merkmale zusammenkommen; im Zweifel bleibt sie ein Vorschlag.

## Buchungsvorschläge (`uimmo/suggest.py`)

`suggest(db, tx)` liefert für eine Kontobewegung bis zu sechs Vorschläge, den besten zuerst. Jeder hat eine
Bewertung von 0 bis 99, eine Liste von Gründen und die Buchungszeilen, die er ergäbe. Ab 85 Punkten
(`SAFE_SCORE`) gilt ein Vorschlag als sicher: Er ist grün markiert und darf über „Sichere Vorschläge buchen“
gesammelt gebucht werden.

### Quellen

| Quelle | Wann | Punkte |
|---|---|---|
| **Mietvertrag** | Geld von oder an einen Mieter | Bankverbindung des Mieters 55, Konto, von dem schon für den Vertrag gezahlt wurde 50, Name des Mieters als Gegenseite 40 (im Verwendungszweck 20), Vertragskennung im Zweck 20, Kürzel der Einheit 10, Betrag gleich Sollmiete 40, Wort „Miete“ 5 |
| **Beleg** | Ein noch nicht zugeordneter Beleg mit gleichem Betrag | Betrag 40, Belegnummer im Verwendungszweck 35, IBAN des Belegs 25, Name des Ausstellers 15, Zahlung bis 60 Tage nach dem Beleg 10. Der Betrag allein reicht nie |
| **Umbuchung** | Gegenkonto ist ein eigenes Konto | 92 |
| **Regel** | Von Hand angelegte oder gelernte Regel | IBAN 85, Name 70, Verwendungszweck 70; dazu bis 10 für die Zahl der Bestätigungen, 10 für eine Regel von Hand |
| **Stichwort** | Wort einer Kostenart im Verwendungszweck | 40, je weiteres Stichwort 10 (höchstens 60), bekannter Dienstleister 10 |

### Schutz vor falscher Sicherheit

- **Abweichender Betrag:** Ein Mietvorschlag, dessen Betrag nicht der Sollmiete entspricht, ist nie sicher
  (Teilzahlung, geänderte Miete, anderer Vertrag desselben Mieters).
- **Mehrere Verträge:** Passen zwei Mietverträge ähnlich gut, ist keiner sicher. Verglichen wird vor der
  Kappung bei 99, damit der passende Betrag Wohnung und Garage derselben Mieterin trennt.
- **Ein Lieferant, mehrere Kostenarten:** Regeln werden je Konto, Kostenart und Objekt gelernt. Nennt der
  Verwendungszweck ein Stichwort der Kostenart der Regel, gibt es 5 Punkte; nennt er nur Stichwörter anderer
  Kostenarten, 15 Punkte Abzug. So trennen sich Wasser und Strom vom selben Versorger. Passen zwei Regeln mit
  verschiedenem Ziel gleich gut, ist keine sicher.
- **Objekt im Verwendungszweck:** Nennt er das Objekt der Regel, 5 Punkte; nennt er ein anderes, 15 Abzug.
- **Stichwörter:** Die im Verwendungszweck entscheiden, die im Namen der Gegenseite nur bei Gleichstand
  („Hausgeld“ an eine „Hausverwaltung“ ist Hausgeld).

### Aufteilung einer Mietzahlung

Der Monat kommt aus dem Verwendungszweck („03/2025“, „März 2025“), sonst aus dem Buchungsdatum; ab dem 25.
zählt die Zahlung für den Folgemonat. Aufgeteilt wird nach der Miethöhe dieses Monats: zuerst die
Vorauszahlungen, dann Sonstiges, dann die Kaltmiete. Ein Fehlbetrag erscheint so als fehlende Kaltmiete, ein
Überschuss geht auf die Kaltmiete. Steht „Kaution“ im Zweck, wird als Kaution vorgeschlagen, bei „Nachzahlung“,
„Abrechnung“ oder „Guthaben“ als Ergebnis der Nebenkostenabrechnung.

### Lernen (`banking._learn`)

Beim Buchen mit „Zuordnung merken“:

- Zahlt ein Konto Miete für einen Vertrag und passt der Name zum Mieter, wird die IBAN beim Mieter gespeichert.
  Passt er nicht (ein Amt zahlt für den Mieter), entsteht eine Regel für diesen Vertrag.
- Trägt die Buchung einen Kontakt, wird die IBAN beim Kontakt gespeichert.
- Eine Buchung in einer Zeile wird zur gelernten Regel: dieses Konto (ohne IBAN: dieser Name, ohne beides: das
  Stichwort im Verwendungszweck) bedeutet diese Kostenart und dieses Objekt. Jede weitere Bestätigung erhöht
  `HitCount`.

Eine einmal bestätigte Zuordnung über die IBAN ist beim nächsten Mal mit 86 Punkten sicher.

### Welches Objekt ist gemeint? (`properties.find_mentioned`)

Ein Objekt wird an seinem Kürzel oder seiner Straße erkannt („Lindenstr. 12“ findet „Lindenstraße 12“). Eine
Einheit zusätzlich an dem, was sie im Objekt unterscheidet: dem Ende ihres Kürzels („WE3“, auch „WE 3“) oder
ihrem Namen („Wohnung 3“). Ohne Nennung gilt das Objekt, zu dem das Konto als einziges gehört, sonst das
einzige Objekt des Bestands.

## Belegerkennung (`uimmo/receipts/`)

1. **Text** (`text.py`): PDF mit Textebene über pdfplumber, bis 30 Seiten. Scans und Bilder über das Programm
   Tesseract, wenn es installiert ist. Sonst bleibt das Dokument ungelesen und wird von Hand ausgefüllt.
2. **Regeln** (`rules.py`): feste Regeln lesen je Feld einen Wert samt Fundstelle.
3. **Modell** (`model.py`, optional): ein lokales Sprachmodell über einen Ollama-Endpunkt füllt, was die Regeln
   leer ließen.
4. **Zuordnung** (`receipts/__init__.py`): Das Ergebnis geht in die Felder des Dokuments (Status `read`).
   Bestätigte Dokumente werden nie überschrieben.

### Was die Regeln lesen

| Feld | Wie |
|---|---|
| Art | Wörter im Kopf: Bescheid, Beitragsrechnung, Nebenkostenabrechnung, Wasser plus Abrechnung, Rechnung … |
| Datum | Hinter „Rechnungsdatum“, „Belegdatum“, „Datum“; nicht aus Zeilen mit Liefer-, Leistungs- oder Fälligkeitsdatum. Sonst das erste Datum im Kopf, mit Hinweis |
| Betrag | Zeilen mit „Rechnungsbetrag“, „Gesamtbetrag“, „Zu zahlen“, „Nachzahlung“, „Jahresbetrag“ … (Rang 1) vor „Summe“, „Betrag“ (Rang 2); nie Netto, Zwischensumme, Abschlag. Innerhalb eines Rangs die letzte Zeile. Ohne Beschriftung der größte Betrag, mit Hinweis |
| Nummer | Hinter Rechnungsnummer, Belegnummer, Kassenzeichen, Buchungszeichen, Vertragskonto, Kundennummer … Die erste dieser Reihenfolge wird die Belegnummer, alle zusammen stehen als „weitere Nummern“ |
| Zeitraum | „Abrechnungszeitraum 01.01.2025 – 31.12.2025“ oder „Kalenderjahr 2025“ |
| Aussteller | Kontakt über eine IBAN im Beleg, sonst über seinen Namen im Kopf oder Fuß, sonst eine Kopfzeile mit Rechtsform. Eigene IBANs und Namen zählen nicht |
| Objekt | wie bei den Buchungsvorschlägen (`find_mentioned`) |
| Kostenart | Bisherige Buchungen des Kontakts: eine Kostenart → diese; mehrere → die, auf die die Stichwörter zeigen. Sonst die Stichwörter allein |
| Lohnanteil | Zeilen mit „Lohnanteil“, „Lohnkosten“, „Arbeitskosten“ |

### Das Modell

Übernommen aus uEinkommensteuer (`estlib/reading.py`), mit denselben drei Eigenschaften: nie blockierend (keine
Antwort ändert nichts), nie unbegrenzt (Token-Grenze, begrenzte Muster), nie blind vertraut. Ein Betrag des
Modells wird nur übernommen, wenn genau ein „Ergebnis“ gemeldet ist, der Wert in seinem eigenen Zitat steht und
das Zitat im Belegtext vorkommt; bei einem Bild ohne Text muss die Rechnung des Belegs aufgehen. Eingeschaltet
wird das Modell unter *Einstellungen* (Endpunkt und Modellname); gelesen wird es je Beleg über „Mit Modell lesen“.

### Beleg und Kontobewegung

Die Belegseite zeigt zu jedem Beleg mit Betrag die passenden Kontobewegungen (gleicher Betrag plus mindestens
ein weiteres Merkmal). „Verknüpfen und buchen“ bucht eine offene Bewegung mit Kostenart, Objekt, Zeitraum und
Lohnanteil des Belegs und hängt den Beleg an. Umgekehrt erscheint ein passender Beleg auf der Buchungsseite als
Vorschlag.

## Messlatte

`tests/test_demo_flow.py` fährt den ganzen Ablauf an den Demodaten und hält fest:

- kein als sicher eingestufter Vorschlag ist falsch,
- mindestens 80 % der Bewegungen eines Jahres buchen sich über sichere Vorschläge,
- nach einem gebuchten Jahr hat jede Bewegung des Folgejahres einen richtigen Vorschlag.

Die Demodaten sind sauberer als echte Auszüge. Die Zahlen zeigen, dass die Mechanik trägt, nicht, wie hoch die
Quote im eigenen Bestand sein wird.
