# Nebenkostenabrechnung: Rechenregeln

Code: `uimmo/billing/engine.py` (Rechnen, ohne Datenbank), `settlement.py` (Daten sammeln, Entwurf, Abschluss),
`letter.py` (PDF), `advances.py` (die neue Vorauszahlung). Die Abrechnung ist ein Rechenwerk und keine Rechtsberatung.

## Begriffe

- **Abrechnung** (`Settlements`): ein ganzes Objekt, ein Zeitraum von höchstens einem Jahr.
- **Posten** (`SettlementItems`): eine Kostenart mit Betrag und Umlageschlüssel.
- **Einheit**: jede Einheit des Objekts; ein Objekt ohne Einheiten ist seine eigene Einheit.
  Hat es Einheiten, zählen nur deren Mietverträge; einen, der noch am Objekt selbst hängt, nennt die Abrechnung
  (`leases.without_unit`).
- **Nutzungszeitraum** (Slot): ein Mietvertrag oder ein Leerstand. Die Slots einer Einheit decken den
  Abrechnungszeitraum lückenlos ab; Lücken zwischen Verträgen sind Leerstand, dessen Anteil der Eigentümer trägt.

## Welche Kosten eingehen

Alle Buchungen mit umlagefähiger Kostenart (`IsAllocatable`), die auf das Objekt oder eine seiner Einheiten
gebucht sind und deren Leistungszeitraum im Abrechnungszeitraum **beginnt** (`COALESCE(PeriodFrom, BookingDate)`).
Die Rechnung für 2025, die 2026 bezahlt wird, trägt den Zeitraum 2025 und zählt zu 2025. Was über den Jahreswechsel
reicht, steht unter „Kosten über den Jahreswechsel“.

- Kosten auf dem **Objekt** werden nach dem Schlüssel der Kostenart auf alle Einheiten verteilt. Der Schlüssel
  kommt aus `PropertyCostKeys` (je Objekt), sonst aus der Kostenart. Ändert ihn das Objekt, folgt ein Entwurf
  (`settlement.set_keys`), außer wo in ihm ein anderer Schlüssel gewählt ist (`settlement.other_keys`).
- Kosten auf einer **Einheit** gehen direkt an diese Einheit.
- Der Betrag eines Postens ist die Summe der Buchungen (Erstattungen mindern). Er lässt sich überschreiben; ein
  überschriebener Betrag bleibt beim „Neu holen“ stehen. Posten lassen sich hinzufügen und ausschalten.

## Kosten über den Jahreswechsel

Eine Buchung zählt ganz dort, wo ihr Zeitraum beginnt, ohne Zeitraum am Tag der Zahlung. Eine Gasrechnung von Juli bis
Juni verteilt sich damit nicht von selbst auf zwei Abrechnungen. Dafür gibt es zwei Hilfen, und keine ändert etwas ohne
den Nutzer:

- **Teilen an der Kontobewegung.** „Zum Jahreswechsel teilen“ macht aus einer Zeile je Jahr eine, nach Tagen, samt
  Lohnanteil (`banking.split_by_year`). Nennt die Rechnung eigene Teilbeträge, etwa abgelesen zum 31. Dezember, werden
  diese eingetragen.
- **Vergleich in der Abrechnung.** Der Block „Zeitraum über die Abrechnung hinaus“ (`settlement.crossing`) stellt je
  Rechnung ihren Anteil nach Tagen neben das, was hier gebucht ist, und je einzelner Buchung ebenso. Er ist
  hervorgehoben, solange noch eine Buchung selbst über den Abrechnungszeitraum hinausreicht.

Beispiel: Gas vom 01.07.2025 bis 30.06.2026, elf Abschläge zu 180,00 € ab August und eine Nachzahlung von 84,60 €,
zusammen 2.064,60 €. Nach Tagen gehören davon 1.040,78 € ins Jahr 2025. Gebucht sind dort fünf Abschläge und der Teil der
Nachzahlung, zusammen 942,65 €. Ob das genügt oder der andere Betrag von Hand in „angesetzt“ kommt, entscheidet der
Nutzer. Verglichen wird eine Rechnung erst, wenn ihre Zahlungen vollständig zugeordnet sind.

## Kabel, Fernsehen und Internet

Monatliche Gebühren dafür waren bis zum 30. Juni 2024 Betriebskosten (§ 2 Nr. 15 BetrKV), seitdem nicht mehr. Umlagefähig sind
noch Betriebsstrom, Prüfung der Antennenanlage und das Glasfaserbereitstellungsentgelt. Die Kostenart „Antenne / Breitband“
gibt es deshalb weiter, und die Abrechnung sagt, wenn sie Kosten für die Zeit danach enthält (`settlement.cable_fees`). Von
selbst lässt sie nichts weg.

- Gemeint ist ein Posten, dessen Kostenart die Nummer 15 trägt oder der nach Kabel, Breitband, Internet, Fernsehen oder
  Glasfaser heißt. Internet, das als „Sonstige Betriebskosten“ gebucht ist und auch so heißt, erkennt die App nicht.
- Heißt der Posten nach etwas, das umlagefähig geblieben ist (Strom, Wartung, Prüfung, Bereitstellung), entfällt der Hinweis.
- Reicht die Abrechnung über den Stichtag, zählt je Buchung ihr Zeitraum nach Tagen, ohne Zeitraum der Tag der Zahlung. Bei
  einem Posten von Hand oder aus einem Papier steht kein Teilbetrag dabei.
- Es geht nur um Wohnungen und nur um das, was Mieter tragen. Im Mietvertrag über Gewerbe ist frei, was umgelegt wird.
- Für Anlagen, die ab Dezember 2021 errichtet wurden, galt das schon früher. Das weiß die App nicht.

Zahlen die Mieter dafür einen eigenen Betrag, steht er in der Miethöhe unter „Sonstiges“. Die Zahlungen an den Anbieter
bekommen dann eine Kostenart, die nicht umlagefähig ist.

## Umlageschlüssel

| Schlüssel | Gewicht eines Nutzungszeitraums |
|---|---|
| Wohnfläche, Nutzfläche | Fläche der Einheit × Tage |
| Wohn- und Nutzfläche | beide Flächen zusammen × Tage: für Häuser mit Wohnungen und Gewerbe |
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

**Ohne Fläche:** Hat eine Wohnung oder ein Laden keine Fläche, während die Nachbarn nach Fläche teilen, trägt
die Einheit nichts von diesen Kosten. Die Abrechnung nennt Einheit und Kostenarten, weil das öfter eine
vergessene Zahl ist als Absicht (ein Laden mit Nutzfläche in einem Haus, das nach Wohnfläche umlegt). Garagen
und Stellplätze werden nicht genannt.

## Einheiten, die nicht teilnehmen

Je Objekt und Kostenart lässt sich festlegen, welche Einheiten nichts tragen (`PropertyCostExclusions`,
*Stammdaten → Umlageschlüssel je Objekt*). Die übrigen teilen sich den ganzen Posten; die Gesamtbasis im
Anschreiben ist dann die der Teilnehmer (260 m² statt 345 m²). Die Ausnahme gilt für jeden Schlüssel und für
jede Abrechnung, die noch nicht abgeschlossen ist. Kosten, die direkt auf die Einheit gebucht sind, erreichen
sie trotzdem.

## Eigennutzung

Ein Nutzungszeitraum kann auch der Eigentümer selbst sein, privat oder mit seiner Firma (Mietvertrag mit `IsOwnUse`). Er wird behandelt wie
ein Mieter – seine Personen und sein Verbrauch zählen –, aber sein Anteil bleibt bei ihm: keine
Vorauszahlungen, kein Anschreiben. Ohne diesen Eintrag gilt die Wohnung als Leerstand und wiegt bei Umlage
nach Personen nichts, womit die Mieter zu viel trügen.

## Vermietete Eigentumswohnung

Die Kosten einer Wohnung in einer WEG stehen in der Abrechnung der Hausverwaltung, nicht in eigenen Rechnungen.
Angelegt ist das Haus der WEG mit den eigenen Wohnungen; die Abrechnung läuft über das Haus, jede Wohnung für
sich.

- Aus der Hausgeldabrechnung kommen die umlagefähigen Posten als **direkte Kosten der Wohnung**
  (`settlement.add_statement_items`, in der Oberfläche „Posten übernehmen“). Zu jedem Posten bleiben die Kosten
  des Hauses und der Schlüssel des Papiers stehen (`SourceTotalCents`, `SourceKey`) und erscheinen im
  Anschreiben an den Mieter. „Kosten neu aus den Buchungen holen“ lässt diese Posten unberührt.
- Was die Hausverwaltung nicht abrechnet – in der Regel die **Grundsteuer** –, kommt wie sonst aus den eigenen
  Buchungen auf die Wohnung dazu.
- Das monatliche **Hausgeld** ist keine umlagefähige Kostenart und geht nicht in die Abrechnung ein. Sonst
  stünden die Kosten doppelt da.
- Ist ein Posten nur zum Teil umlagefähig (der Hausmeister zu 80 %), wird dieser Teil angesetzt.

## Verbrauch aus Zählerständen (`uimmo/meters.py`)

Der Verbrauch eines Zeitraums ist der Zählerwert an seinem Ende minus dem an seinem Anfang. Zwischen zwei
Ablesungen wird ein gleichmäßiger Verlauf angenommen; eine Ablesung bis 31 Tage vor oder nach dem Zeitraum gilt
noch für dessen Rand. Eine Ablesung beim Auszug teilt das Jahr deshalb dort, wo es sich wirklich geteilt hat.
Fehlen Stände, zählt der Zähler nicht und die Abrechnung sagt es.

**Zählertausch:** Endet ein Zähler einer Einheit, wo ein anderer derselben Art beginnt (letzter und erster Stand
höchstens 31 Tage auseinander, der alte mit mindestens zwei Ständen), gelten sie als getauscht: Der alte zählt bis
zu seinem letzten Stand, der neue ab seinem ersten. Die Abrechnung nennt den Wechsel mit Datum und beiden Nummern,
damit er sich prüfen lässt. Zwei Zähler nebeneinander (Küche und Bad) werden wie bisher addiert.

## Vorauszahlungen

- **gezahlt** (Standard): Eine Mietzahlung ist als Ganzes gebucht (Kostenart Miete). Von den Mieten eines Monats
  gilt zuerst die vereinbarte Vorauszahlung als gezahlt (`leases.paid_advances`):
  - Zahlt der Mieter zu wenig, fehlt ihm Miete – das zeigt sein Mieterkonto – und nicht die Vorauszahlung. So
    wird nichts zweimal von ihm verlangt. Erst wenn die Zahlung eines Monats kleiner ist als die
    Vorauszahlung, zählt nur die Zahlung.
  - Zahlt er mehr als vereinbart, ist der Mehrbetrag ein Guthaben auf seinem Mieterkonto und keine höhere
    Vorauszahlung. Soll er eine sein, bekommt der Vertrag eine neue Miethöhe mit der höheren Vorauszahlung; der
    Mietvertrag schlägt sie vor, wenn ein Dokument oder die Zahlungen dafür sprechen („Wurde die Miete angepasst?“).
  - Ein Monat ohne Zahlung zählt nicht.
  - Was einzeln als Betriebskosten- oder Heizkosten-Vorauszahlung gebucht ist (ältere Buchungen, ein Mieter,
    der sie getrennt überweist), zählt wie gebucht und nicht doppelt.

  Eine Buchung gehört zu dem Monat, in dem ihr Zeitraum beginnt. Umfasst er mehrere Monate, wird sie nach dem, was
  in ihnen fällig war, auf sie verteilt (`leases.paid_by_month`), auch über den Jahreswechsel.
- **vereinbart**: was laut Miethöhe für die Monate des Nutzungszeitraums fällig war; ein angebrochener Monat
  zählt nach Tagen. Geteilt wird die ganze Miete, so wie der Mieter sie ausrechnet und überweist, und erst das
  Ergebnis auf ihre Bestandteile verteilt. Ziehen Mieter im Haus um und endet der alte Vertrag an dem Tag, an dem der
  neue beginnt, ist die Miete dieses Tages einmal fällig, bei der neuen Wohnung. Bei den Kosten zählt er in beiden: So
  lange laufen die Verträge.

**Keine vereinbart:** Steht für den Zeitraum keine Vorauszahlung im Mietvertrag, etwa weil die Miete dort als eine Summe
eingetragen ist, verlangt das Anschreiben alle Kosten. Der Entwurf nennt diese Mieter (`settlement.without_advance`) und
führt zum Mietvertrag. Ist die Miethöhe dort aufgeteilt, zieht er die Vorauszahlung ab, ohne dass neu gebucht werden muss.

**Ohne Mietvertrag gebucht:** Als gezahlt zählt nur, was auf den Mietvertrag gebucht ist. Gibt es für den Zeitraum Mieten oder
Vorauszahlungen ohne ihn, nennt der Entwurf die Mieter, zu denen sie gehören oder gehören können (`settlement.loose_payments`), und
führt zum Mietvertrag. Dort lassen sie sich zuordnen (`vorschlaege.md`, „Welcher Mietvertrag ist gemeint?“).

Saldo = Kostenanteil − Vorauszahlungen. Positiv ist eine Nachzahlung, negativ ein Guthaben.

## Neue Vorauszahlung

Eine Abrechnung sagt, was eine Wohnung im Monat kostet, und die Vorauszahlung soll dem folgen. Der Kasten „Neue
Vorauszahlungen“ im Entwurf rechnet sie für jeden Mieter aus, der bleibt (`advances.advise`):

- **Betrag:** der Kostenanteil im Monat, auf volle Euro gerundet, ohne Aufschlag. Wer nur einen Teil des Zeitraums da war,
  wird hochgerechnet: Kostenanteil × Tage des Zeitraums ÷ eigene Tage ÷ Monate des Zeitraums.
- **Zwei Vorauszahlungen:** Stehen Betriebs- und Heizkosten getrennt im Mietvertrag, folgt jede ihren eigenen Kosten.
  Heizkosten sind die Kostenarten mit den Nummern 4, 5 und 6 nach § 2 BetrKV. Zusammen ergeben beide den gerundeten
  Betrag für alles. Steht nur eine im Vertrag, deckt sie alle Kosten; steht keine darin, wird keine vorgeschlagen.
- **Beginn:** der erste Monatserste, an dem auch das Zahlungsziel der Abrechnung vorbei ist. Wählbar sind die nächsten
  zwölf Monate, nie ein vergangener.

**Angekreuzt** ist, was mindestens 3 % und 2 € vom Bisherigen abweicht und wogegen nichts spricht. Sonst steht der Grund
dabei, und der Nutzer entscheidet:

| Bei einem Mieter | Bei der ganzen Abrechnung |
|---|---|
| mehr als das Anderthalbfache plus 20 € oder weniger als zwei Drittel der bisherigen Vorauszahlung | Es gibt schon eine Abrechnung über einen späteren Zeitraum |
| hochgerechnet aus weniger als 183 Tagen | Der Zeitraum ist seit mehr als einem Jahr vorbei |
| Das Mietverhältnis endet in den ersten drei Monaten danach | Der Zeitraum ist kürzer als ein Jahr |
| Im Vertrag steht für später schon eine andere Vorauszahlung | |
| Zu einer vereinbarten Vorauszahlung gibt es keine Kosten | |
| „Wurde die Miete angepasst?“ ist im Mietvertrag noch offen | |

Von selbst kommt nichts in ein Anschreiben:

1. **„In die Anschreiben übernehmen“** merkt sich Tag und Auswahl. Ein vorgeschlagener Betrag folgt den Kosten, solange sie
   sich noch ändern; ein selbst eingetragener bleibt. Wer hier etwas ändert und einen anderen Knopf der Seite drückt, hat
   damit auch gewählt; ein unberührter Vorschlag bleibt einer.
2. **Der Abschluss** schreibt die neue Vorauszahlung in das Anschreiben und trägt sie als Miethöhe in den Mietvertrag ein,
   mit dem Anschreiben als Dokument. Beginnt am selben Tag schon eine Miethöhe, etwa eine Staffel, bekommt diese die neue
   Vorauszahlung und behält ihr Papier. Spätere Miethöhen, in denen noch die bisherige steht, bekommen sie auch.
3. **Wiederöffnen** nimmt sie aus dem Mietvertrag zurück, solange der Tag noch bevorsteht. Gilt sie schon, bleibt sie
   stehen: Die Mieter zahlen sie ja. Was inzwischen von Hand geändert wurde, bleibt ebenfalls.

Gerechnet wird mit den Kosten der Abrechnung. Was sich seitdem geändert hat (ein neuer Tarif, ein neuer Wirtschaftsplan),
trägt der Nutzer ein. Ob und ab wann die Vorauszahlung angepasst werden darf, prüft die App nicht.

## Entwurf, Abschluss, Wiederöffnen

- Im **Entwurf** wird bei jedem Aufruf neu gerechnet; nichts ist gespeichert außer den Posten und der Auswahl der neuen
  Vorauszahlungen.
- Der **Abschluss** speichert das Ergebnis je Nutzungszeitraum, erzeugt für jeden Mietvertrag mit Kosten oder
  Vorauszahlungen ein PDF, legt es als Dokument ab (verknüpft mit Einheit, Mietvertrag und Abrechnung), trägt die neuen
  Vorauszahlungen in die Mietverträge ein und sperrt die Posten.
- **Wiederöffnen** entfernt die PDFs und die neuen Vorauszahlungen und macht die Abrechnung wieder zum Entwurf.

## Das Anschreiben

Absender, Empfänger, Objekt, Abrechnungs- und Nutzungszeitraum, Tabelle mit Kostenart, Gesamtkosten, Schlüssel,
Gesamtbasis, eigenem Anteil und Betrag, dann Vorauszahlungen und Ergebnis, Zahlungsziel und Konto, die neue
Vorauszahlung mit der ganzen Miete bisher und neu, die enthaltenen Arbeitskosten nach § 35a EStG. Einleitung, Schlusstext,
Satz zur neuen Vorauszahlung, Zahlungsziel und Konto stehen in den Einstellungen des Bestands.

Der Brief geht an die eigene Anschrift des Mieters, sonst an die abgerechnete Einheit, solange er sie mietet, danach an die
Wohnung, in die er im Bestand gezogen ist (`addresses.for_letter`). Ist nach dem Mietende keine neue Anschrift bekannt,
bleibt es bei der letzten Wohnung. Bei mehreren Mietern zählt der erste, von dem eine bekannt ist.

**Fehlende Anschrift:** Käme ein Anschreiben nicht an, nennt die Abrechnung den Mieter und führt zu seinem Kontakt
(`settlement.undeliverable`): Er ist ausgezogen und die neue Anschrift fehlt, er mietet nur eine Garage, oder es steht gar
keine da. Eine abgeschlossene Abrechnung merkt sich, welche ihrer Anschreiben das waren. Wird die Anschrift danach
eingetragen, bleibt ein Hinweis, bis die Abrechnung wieder geöffnet und neu abgeschlossen ist: Im abgelegten PDF steht
noch die alte.

Bei einem Nutzungszeitraum, der kürzer ist als der Abrechnungszeitraum, ist der „eigene Anteil“ der Basis schon
nach Tagen gewichtet (78 m² für 153 von 365 Tagen erscheinen als 32,70); das Anschreiben weist darauf hin.

## Was fehlt

- Heizkosten nach Heizkostenverordnung (Grund- und Verbrauchsanteil). Das Ergebnis eines Abrechnungsdienstes je
  Einheit lässt sich als Direktkosten ansetzen.
- Kosten über den Jahreswechsel teilt die App nicht von selbst, und nur nach Tagen: nicht nach Gradtagen oder einem
  Zählerstand zum Jahresende.
- Hausgeldabrechnung und Wirtschaftsplan für eine WEG **als Verwalter erstellen**. Als Eigentümer einer Wohnung
  lassen sich die Papiere der Hausverwaltung lesen und ihre Posten übernehmen (siehe oben).
- Rechnungen mit zwei Kostenarten (Wasser und Abwasser) werden als eine vorgeschlagen und von Hand geteilt.
- Eine Umlage nach mehreren Schlüsseln innerhalb eines Postens (dafür zwei Posten anlegen).
