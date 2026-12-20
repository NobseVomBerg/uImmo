# Nebenkostenabrechnung: Rechenregeln

Code: `uimmo/billing/engine.py` (Rechnen, ohne Datenbank), `settlement.py` (Daten sammeln, Entwurf, Abschluss),
`letter.py` (PDF). Die Abrechnung ist ein Rechenwerk und keine Rechtsberatung.

## Begriffe

- **Abrechnung** (`Settlements`): ein ganzes Objekt, ein Zeitraum von höchstens einem Jahr.
- **Posten** (`SettlementItems`): eine Kostenart mit Betrag und Umlageschlüssel.
- **Einheit**: jede Einheit des Objekts; ein Objekt ohne Einheiten ist seine eigene Einheit.
- **Nutzungszeitraum** (Slot): ein Mietvertrag oder ein Leerstand. Die Slots einer Einheit decken den
  Abrechnungszeitraum lückenlos ab; Lücken zwischen Verträgen sind Leerstand, dessen Anteil der Eigentümer trägt.

## Welche Kosten eingehen

Alle Buchungen mit umlagefähiger Kostenart (`IsAllocatable`), die auf das Objekt oder eine seiner Einheiten
gebucht sind und deren Leistungszeitraum im Abrechnungszeitraum **beginnt** (`COALESCE(PeriodFrom, BookingDate)`).
Die Rechnung für 2025, die 2026 bezahlt wird, trägt den Zeitraum 2025 und zählt zu 2025.

- Kosten auf dem **Objekt** werden nach dem Schlüssel der Kostenart auf alle Einheiten verteilt. Der Schlüssel
  kommt aus `PropertyCostKeys` (je Objekt), sonst aus der Kostenart.
- Kosten auf einer **Einheit** gehen direkt an diese Einheit.
- Der Betrag eines Postens ist die Summe der Buchungen (Erstattungen mindern). Er lässt sich überschreiben; ein
  überschriebener Betrag bleibt beim „Neu holen“ stehen. Posten lassen sich hinzufügen und ausschalten.

## Umlageschlüssel

| Schlüssel | Gewicht eines Nutzungszeitraums |
|---|---|
| Wohnfläche, Nutzfläche | Fläche der Einheit × Tage |
| Einheiten | 1 × Tage |
| Miteigentumsanteil | Anteil der Einheit × Tage |
| Personen | Personen laut Miethöhe × Tage (Personentage). Leerstand wiegt 0 |
| Verbrauch | der im Nutzungszeitraum gemessene Verbrauch der Zähler dieser Art |
| Direktzuordnung | der ganze Posten an eine Einheit, unter ihren Nutzungszeiträumen nach Tagen |

Ein Mieterwechsel teilt die Anteile einer Wohnung damit taggenau. Die Personenzahl folgt den Miethöhen
(`LeaseTerms`): ändert sie sich im Jahr, zählt jeder Abschnitt mit seinen Tagen.

Jeder Posten wird mit dem Verfahren der größten Reste verteilt: Die Anteile ergeben auf den Cent den Posten.
Der Lohnanteil eines Postens (§ 35a EStG) wird im selben Verhältnis verteilt.

**Rückfall:** Ergibt ein Schlüssel kein Gewicht (keine Personen, keine Zählerstände, keine Flächen), wird nach
dem nächsten verteilt – Personen und Verbrauch nach Wohnfläche, Wohnfläche nach Einheiten – und die Abrechnung
zeigt einen Hinweis. Es wird nichts durch null geteilt und nichts still weggelassen.

## Verbrauch aus Zählerständen (`uimmo/meters.py`)

Der Verbrauch eines Zeitraums ist der Zählerwert an seinem Ende minus dem an seinem Anfang. Zwischen zwei
Ablesungen wird ein gleichmäßiger Verlauf angenommen; eine Ablesung bis 31 Tage vor oder nach dem Zeitraum gilt
noch für dessen Rand. Eine Ablesung beim Auszug teilt das Jahr deshalb dort, wo es sich wirklich geteilt hat.
Fehlen Stände, zählt der Zähler nicht und die Abrechnung sagt es.

## Vorauszahlungen

- **gezahlt** (Standard): Summe der Buchungen auf den Mietvertrag mit den Kostenarten Betriebskosten- und
  Heizkosten-Vorauszahlung, deren Zeitraum im Abrechnungszeitraum beginnt.
- **vereinbart**: was laut Miethöhe für die Monate des Nutzungszeitraums fällig war; ein angebrochener Monat
  zählt nach Tagen.

Saldo = Kostenanteil − Vorauszahlungen. Positiv ist eine Nachzahlung, negativ ein Guthaben.

## Entwurf, Abschluss, Wiederöffnen

- Im **Entwurf** wird bei jedem Aufruf neu gerechnet; nichts ist gespeichert außer den Posten.
- Der **Abschluss** speichert das Ergebnis je Nutzungszeitraum, erzeugt für jeden Mietvertrag mit Kosten oder
  Vorauszahlungen ein PDF, legt es als Dokument ab (verknüpft mit Einheit, Mietvertrag und Abrechnung) und
  sperrt die Posten.
- **Wiederöffnen** entfernt die PDFs und macht die Abrechnung wieder zum Entwurf.

## Das Anschreiben

Absender, Empfänger (Anschrift des Mieters, sonst die der Einheit), Objekt, Abrechnungs- und Nutzungszeitraum,
Tabelle mit Kostenart, Gesamtkosten, Schlüssel, Gesamtbasis, eigenem Anteil und Betrag, dann Vorauszahlungen und
Ergebnis, Zahlungsziel und Konto, die enthaltenen Arbeitskosten nach § 35a EStG. Einleitung, Schlusstext,
Zahlungsziel und Konto stehen in den Einstellungen des Bestands.

Bei einem Nutzungszeitraum, der kürzer ist als der Abrechnungszeitraum, ist der „eigene Anteil“ der Basis schon
nach Tagen gewichtet (78 m² für 153 von 365 Tagen erscheinen als 32,70); das Anschreiben weist darauf hin.

## Was fehlt

- Heizkosten nach Heizkostenverordnung (Grund- und Verbrauchsanteil). Das Ergebnis eines Abrechnungsdienstes je
  Einheit lässt sich als Direktkosten ansetzen.
- Kosten, deren Zeitraum über die Jahresgrenze reicht, werden nicht anteilig geteilt: Sie zählen zu dem
  Zeitraum, in dem ihr Leistungszeitraum beginnt.
- Hausgeldabrechnung und Wirtschaftsplan für WEG.
- Eine Umlage nach mehreren Schlüsseln innerhalb eines Postens (dafür zwei Posten anlegen).
