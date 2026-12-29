# Funktionen je Seite

Alle Seiten haben denselben Kopf: Hauptmenü, darunter Untermenü und Filter der Seite, darunter der Zeitraum
(alle Jahre mit Kontobewegungen, mindestens das aktuelle und die drei davor, „Alle“, Von–Bis) und ganz rechts der Name der
App mit ihrer Version.
Zeitraum, Objektfilter und Listenansicht gelten für die ganze Sitzung. Ein gewähltes Objekt ist an der blau
umrandeten Auswahl zu erkennen; gesetzt wird der Filter nur durch diese Auswahl oder einen Filter-Link, nicht
durch den Weg zu einem leeren Formular („Neuer Mietvertrag“ an einer Wohnung). Die Liste der Dokumente sagt, wie
viele der Objektfilter ausblendet, und zeigt bei einer Wohnung auch die Papiere ihres Hauses. Rechts oben stehen der Bestand (bei mehreren als Auswahl), der Benutzer und „Abmelden“; dieser Teil bleibt auch im schmalen
Fenster ganz sichtbar, die Links des Hauptmenüs lassen sich dann seitlich schieben. Wer nur Leserecht hat, sieht
die Seiten ohne Knöpfe zum Ändern.

Das Grundmuster: links die Liste, ein Klick auf eine Zeile lädt den Eintrag rechts ins Formular. Rechts oben
Überschrift und Knöpfe, darunter die Felder, darunter verknüpfte Daten.

**Sortieren:** Ein Klick auf einen Spaltenkopf sortiert die Liste, ein zweiter dreht die Richtung um; der Pfeil
zeigt, wonach sortiert ist. Datum und Beträge beginnen mit dem größten Wert, Texte mit A, Zahlen in Texten nach
ihrer Größe („WE2“ vor „WE10“); Zeilen ohne Wert stehen am Ende. Bei den Objekten bleiben die Einheiten unter
ihrem Haus. Die Wahl gilt je Seite für die ganze Sitzung, auch mit Suche und Filtern.

**Suchen:** ohne Rücksicht auf Groß- und Kleinschreibung, Umlaute und Akzente. Gesucht wird, was eingetippt ist;
findet das nichts, zählen Zeilen, in denen alle Wörter vorkommen („Jan Müller“ findet „Müller, Jan“). Ein Klick ins
Feld zeigt die letzten Suchen, neun auf einmal; Tippen engt sie ein. Ein Klick auf eine Zeile (oder Pfeiltasten und
Enter) sucht gleich danach, 🗑️ (oder Umschalt+Entf) löscht sie aus der Liste. Die Liste gehört einem Benutzer und einem
Bestand und steht nur in dem Browser, in dem gesucht wurde.

## Übersicht `/`

Kennzahlen des Bestands; „Zu erledigen“ (offene Kontobewegungen, unbestätigte Dokumente, Rechnungen ohne
Kontobewegung, hochgeladene Mietverträge ohne angelegten Vertrag, Mietverträge mit einem fraglichen Datum);
Mietrückstände des laufenden Jahres (Soll gegen Ist);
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
- **Mietvertrag ohne Einheit:** Bekommt ein vermietetes Haus später Einheiten, hängt sein Mietvertrag weiter am ganzen
  Objekt und fehlt in der Nebenkostenabrechnung. Das steht dann oben am Objekt, beim Anlegen der Einheit und in der
  Abrechnung. „Einheit zuordnen“ bietet je Vertrag die Einheiten an, die in seiner Zeit frei sind; gebuchte Miete und
  Kaution gehen mit, umlagefähige Kosten bleiben am Objekt.
- Knöpfe: Speichern, Als neu speichern, Löschen (auf Wunsch mit den Dateien, die nur hier verknüpft sind);
  darunter „Nebenkostenabrechnung erstellen“, „Umlageschlüssel“ (bei einem Haus mit Einheiten), „Jahresübersicht“,
  „Buchungen“, „Neue Einheit“.
- **Eigentümer:** Kontakt, Bruchteil, Kauf, Verkauf. Zur Auswahl stehen nur Kontakte mit dem Häkchen
  „Eigentümer“. An einem WEG-Gebäude wird keiner eingetragen: Dort stehen zum Lesen die Eigentümer der angelegten
  Wohnungen; gepflegt werden sie an der Wohnung.
- Weitere Blöcke: Mietverträge, Bankkonten, Bilder (Ablagefläche,
  Vorschau, Vollansicht mit Pfeiltasten, Download, Eigenschaften), Dokumente.

Ein Objekt mit Mietverträgen, Buchungen oder Abrechnungen lässt sich nicht löschen, nur auf inaktiv setzen.

## Kontakte `/contacts`

Filter nach Rolle (Eigentümer, Mieter, Dienstleister) und Suche. Formular: Art, Anrede, Name, Firma, Anschrift,
E-Mail, Telefon, Rollen, Bankverbindungen (eine IBAN je Zeile, geprüft), Suchbegriffe (Wörter, an denen der Kontakt
im Kontoauszug zu erkennen ist, zum Beispiel ein früherer Name), Zusatzinfos. Blöcke: Objekte und Verträge des
Kontakts, Bankkonten, Bilder, Dokumente.

**Anschrift eines Mieters:** Ohne eigene zeigt der Kontakt die seiner Einheit, in Formular, Liste und Suche.
Gespeichert wird sie nicht: Nach einem Umzug im Bestand oder einer Korrektur am Gebäude stimmt sie weiter. Eine
eingetragene andere geht vor, geleerte Felder folgen wieder der Einheit; unter der Straße steht, welcher Fall gilt.

- Garage, Stellplatz, Grundstück und „Sonstiges“ ohne Wohnfläche zählen nicht. Wer Wohnung und Laden mietet, wohnt in der
  Wohnung; von zwei Wohnungen zählt die später gemietete.
- Ein künftiger Vertrag zählt schon; der Hinweis nennt dann den Mietbeginn.
- Nach dem Mietende bleibt die Anschrift leer, und am Kontakt steht, dass die neue noch fehlt. Wer die Wohnung oder das Haus
  gekauft hat, wohnt weiter dort.

## Mietverträge `/leases`

Liste der Verträge, die den gewählten Zeitraum berühren, mit Status (aktiv, beendet, künftig). Formular:
Einheit, bis zu drei Mieter, Kennung, Beginn, Ende, Kaution, Zahltag; bei einem neuen Vertrag gleich die erste
Miethöhe. Wer noch kein Kontakt ist, wird als „neuer Kontakt …“ mit Anrede, Vorname und Name mit angelegt.

- **Miethöhe im Zeitverlauf:** Kaltmiete, Betriebskosten- und Heizkosten-Vorauszahlung, Sonstiges, Personen,
  jeweils „gültig ab“. Eine Mietanpassung ist ein neuer Eintrag; das Formular beginnt mit den bisherigen Beträgen.
  ✏️ berichtigt einen vorhandenen, 📎 zeigt das Dokument, aus dem er stammt. Die neue Vorauszahlung aus einer eigenen
  Abrechnung kommt mit deren Abschluss von selbst dazu.
- **Wurde die Miete angepasst?** Alte Nebenkostenabrechnungen und Schreiben einfach auf den Mietvertrag ziehen, auch
  mehrere auf einmal und in beliebiger Reihenfolge. Nennt eines davon eine neue Vorauszahlung oder Miete, steht sie hier
  mit Datum, Betrag, Fundstelle und dem, was die Zahlungen dazu sagen. Angekreuzt ist, was ein Dokument eindeutig sagt und
  keine Zahlung widerlegt, bei einem Scan nur, was die Zahlungen bestätigen. „Auswahl übernehmen“ trägt alles Angekreuzte ein, ✏️ öffnet es vorher im Formular, ✖ fragt nicht
  mehr danach. Fehlt das Dokument, zeigt die Seite, seit wann jeden Monat mehr kommt als vereinbart; das ist nie
  angekreuzt. Abrechnungen, die die Mieter nennen und bei keinem Mietvertrag liegen, bietet sie zum Verknüpfen an.
- **Mieterkonto:** je Monat Soll (aus der Miethöhe, angebrochene Monate nach Tagen), Ist (die für diesen Monat
  gebuchten Mieten) und Differenz. Eine Mietzahlung ist eine Buchung „Miete“, gleich wie hoch sie ist. Geht ihr
  Zeitraum über mehrere Monate (zwei Mieten auf einmal, eine Jahrespacht), zählt sie für jeden davon.
- **Umzug im Haus:** Bekommen dieselben Mieter eine andere Wohnung, ist das ein neuer Vertrag, der ungefähr dann
  beginnt, wenn der alte endet. Mehr ist nicht einzutragen: Die Verträge nennen einander („Umgezogen aus …“), Rückstand
  und Kaution laufen weiter. Die Miete des Umzugstags zählt einmal, bei der neuen Wohnung.
- **Kaution:** vereinbart, aus dem vorigen Vertrag mitgebracht, gezahlt (auch in Raten), zurückgezahlt und was offen
  ist. Ist der Vertrag älter als die Kontobewegungen und nichts gebucht, steht das da und kein offener Betrag.
- **Fragliches Datum:** Passt der Mietbeginn nicht zum Datum des Mietvertrags oder nur mit einem anderen Jahr zum
  vorigen Vertrag derselben Mieter, fragt die Seite nach, schon beim Anlegen aus einem Dokument. Ein Knopf ändert das
  Datum, der andere sagt „stimmt so“. In der Liste steht so lange „Datum prüfen“.
- Je Einheit dürfen sich zwei Verträge nicht überschneiden.
- **Aus einem hochgeladenen Mietvertrag:** Ein einzelner Mietvertrag, auf ein Objekt, einen Kontakt, unter „Dokumente“
  oder auf die Fläche über dem leeren Formular gezogen, führt gleich zum Formular des Vertrags. Links steht das
  Papier, rechts das Formular, vorbelegt mit dem, was bekannt ist: zuerst die Einheit, auf die es gezogen wurde, und
  was am Dokument eingetragen ist (Kontakt, Objekt, Zeitraum), dann, was sich lesen ließ (Mieter, Einheit, Beginn,
  Ende, Kaltmiete, Vorauszahlungen, Sonstiges, Kaution, Personen, Vertragsnummer). Unter jedem Feld steht die
  Fundstelle, und wo das Formular etwas anderes sagt als der Vertrag, auch das. Mieter ohne Kontakt stehen als
  „neuer Kontakt …“ da. Gespeichert wird nur, was im Formular steht; damit ist das Dokument verknüpft und bestätigt.
- **Vertrag fehlt:** Solange es zu einem hochgeladenen Mietvertrag keinen Vertrag gibt, gilt das Dokument nicht als
  erledigt, auch wenn es gespeichert ist. Es trägt „Vertrag fehlt“ statt „bestätigt“ und steht mit „Mietvertrag
  anlegen“ oben auf dieser Seite und an seinem Objekt. „Nur ablegen“ behält das Papier ohne Vertrag, etwa das eines
  früheren Mieters. Gibt es den Vertrag schon, bietet das Formular an, das Dokument zu ihm zu legen.
- **Zahlungen ohne Mietvertrag:** Mieterkonto und Abrechnung gehen nach dem Mietvertrag einer Buchung, nicht nach dem Objekt.
  Sind Mieten, Vorauszahlungen oder Kautionen ohne ihn gebucht, etwa weil die Kontoauszüge vor dem Vertrag da waren, stehen sie
  oben auf der Seite. „Diesem Mietvertrag zuordnen“ holt sie alle in das Mieterkonto. Was auch zu einem anderen Vertrag gehören
  kann, steht getrennt davon; dort ist der Mietvertrag an der Zahlung zu wählen.
- **Eigennutzung:** Nutzt der Eigentümer eine Einheit selbst, wird das wie ein Vertrag eingetragen, mit dem
  Eigentümer als Nutzer und dem Haken „Eigennutzung“. Seine Personen zählen bei der Umlage mit; sein Anteil
  bleibt bei ihm, es gibt kein Anschreiben und keinen Rückstand. „Genutzt“ sagt, ob er dort privat wohnt oder seine
  eigene Firma arbeitet; danach teilt die Jahresübersicht die Kosten auf. Eine GmbH oder eine Firma, die ihm nicht
  allein gehört, ist ein Mieter wie jeder andere.

### Zahlungen der Mieter `/leases/payments?id=ID`

Alles, was die Mieter eines Vertrags gezahlt haben und noch nicht gebucht ist, auf einer Seite, über einen Umzug hinweg.
„Ansehen und buchen“ führt vom Mietvertrag, von einer Kontobewegung dieser Mieter und vom Vertragsdokument dorthin.

- Jede Zeile sagt, als was sie gebucht würde (Miete mit Monat und Wohnung, Rate der Kaution, Rückstand), wie sicher das
  ist und warum. ✏️ öffnet die Zahlung mit dieser Aufteilung im Editor.
- Angekreuzt ist, was sicher ist. „Auswahl buchen“ bucht alles Angekreuzte auf einmal, genau wie gezeigt. Hat sich
  inzwischen etwas geändert, wird nichts gebucht, und die Liste steht neu da.
- Zahlt der Eigentümer etwas ein, steht es nur hier, wenn der Verwendungszweck zum Mieter passt („Miete Mai Kern, bar“).
  Sein übriges Geld bleibt unter „Kontobewegungen“ offen. Einmal als „Privat“ gebucht, wird das beim nächsten Mal vorgeschlagen.
- Rechts stehen die Verträge der Mieter, ihr Mieterkonto und die Kaution, so wie sie nach dem Buchen der Liste
  aussähen. Ein Monat, für den dann noch Miete fehlt, fällt dort auf.
- Kommt jeden Monat mehr, als vereinbart ist, oder nennt ein Dokument eine neue Miete, steht darüber „Wurde die Miete
  angepasst?“. Ist die neue Miethöhe eingetragen, werden auch die Zahlungen sicher, die auf sie warten.

## Buchungen

### Kontobewegungen `/transactions`

Filter: Konto, Status (offen, gebucht, ignoriert), Objekt, Suche, Zeitraum. Die Suche findet auch die Kostenart, auf die
etwas gebucht ist. Offene Zeilen zeigen ihren besten Vorschlag mit Bewertung; grün heißt sicher. „Sichere Vorschläge buchen“
bucht alle offenen Bewegungen der Liste, deren bester Vorschlag sicher ist, die ältesten zuerst. Die Rückfrage davor sagt,
was das zurzeit ist („24 × Miete, 12 × Hausgeld (WEG)“), die Meldung danach, was es war.

**Mehrere auf einmal** (`bulk.py`): Zeilen links ankreuzen, alle über das Kästchen im Kopf. Mit gedrückter Umschalttaste
kreuzt ein Klick alle Zeilen dazwischen an. Wer dazwischen eine Zeile öffnet, findet die Kreuze danach wieder vor. Über der
Liste die Kostenart wählen und, wenn es für alle dasselbe ist, das Objekt; dann

- **„Auswahl buchen“** bucht die offenen, jede in einer Zeile. Ohne gewähltes Objekt gilt je Zahlung, was die App erkennt.
  Zahlungen von Mietern bucht es nicht als Miete, Vorauszahlung oder Kaution: Dazu gehören Mietvertrag und Monat, und die
  bekommen sie beim Mietvertrag unter „Zahlungen der Mieter“. Kennt die App den Zahler nicht, bekommt eine Miete den Mietvertrag,
  der zu Wohnung und Zeit passt. Passen mehrere, bleibt sie offen; passt keiner, wird sie ohne gebucht.
- **„Auswahl ändern“** gibt dem, was gebucht ist, eine andere Kostenart, ein anderes Objekt oder beides. Text, Zeitraum,
  Lohnanteil und MwSt bleiben. Hausgeld ohne Objekt oder nur am Haus bekommt die Wohnung, die zu erkennen ist, und eine Miete
  ohne Mietvertrag ihren Vertrag, auch wenn sich sonst nichts ändert. Aufgeteilte Zahlungen und Buchungen zu einem Mietvertrag
  bleiben, wie sie sind.
- **„Buchungen aufheben“** macht alles Angekreuzte wieder offen, nach einer Rückfrage.

Jeder Knopf tut nur das: Was schon gebucht ist, wird nicht überbucht, nur weil es mit angekreuzt war. Die Meldung sagt, was
nicht dabei war und warum, und diese Zeilen bleiben angekreuzt. Ist eine Kontobewegung inzwischen weg, geschieht nichts.

Rechts zur gewählten Bewegung:

- Angaben der Bank; „Ignorieren“ (nicht relevant) oder „Buchung aufheben“. „Dieselbe Gegenseite“ sagt, wie die anderen
  Zahlungen von und an sie gebucht sind; „alle zeigen“ führt zu ihnen, etwa um sie gemeinsam zu buchen.
- **Vorschläge** mit Gründen und Zeilen; „Übernehmen“ bucht, „Im Editor ändern“ lädt die Zeilen in den Editor. Haben
  dieselben Mieter noch mehr offene Zahlungen, führt „Ansehen und buchen“ zu allen auf einmal.
- **Editor:** eine oder mehrere Zeilen mit Betrag, Kostenart, Objekt, Mietvertrag, Zeitraum, Text, Lohnanteil, MwSt.
  Die MwSt lässt sich als Betrag oder als Steuersatz eintragen: „19 %“ rechnet sie aus dem Betrag heraus.
  Der Rest zum Betrag der Bewegung wird mitgerechnet; gebucht wird nur, wenn die Zeilen den Betrag ergeben.
  „Zuordnung merken“ lernt für das nächste Mal. „Zeile hinzufügen“ teilt die Bewegung auf. „Zum Jahreswechsel
  teilen“ verteilt eine Zeile, deren Zeitraum über den Jahreswechsel reicht, nach Tagen auf die Jahre; gebucht wird
  erst mit „Buchen“, und nennt die Rechnung eigene Teilbeträge, gelten diese. Wird die Buchung abgelehnt (falsche
  Summe, fehlende Kostenart), bleiben die eingegebenen Zeilen stehen.
- **Mietvertrag im Editor:** Er gehört zu Miete, Vorauszahlungen, Kaution und dem Ergebnis einer Nebenkostenabrechnung. Es genügt,
  die Wohnung zu wählen: Kommt nach Zeit und Zahler nur ein Vertrag in Frage, trägt die App ihn ein und bei einer Miete auch den
  Monat, wenn der sicher ist; die Meldung nennt beides. Bei einem Mieterwechsel oder wenn der Zahler woanders wohnt, fragt sie
  nach. „ohne Mietvertrag“ sagt, dass es keinen gibt. Bei Kosten bleibt das Feld leer. Im Journal ist es genauso.
- **Dokumente:** was zu dieser Zahlung gehört, auch mehrere (Angebot, Rechnung, Quittung), und eine Ablagefläche.
  In der Liste steht dafür 📎, ab zwei Dokumenten mit der Zahl.
- **Passende Dokumente:** was nach Betrag, Bankverbindung, Nummer oder Name dazugehören kann. Beliebig viele
  ankreuzen, einmal „Auswahl verknüpfen“. „Andere Dokumente wählen“ öffnet dafür die ganze Liste (siehe
  „Dokumente und Zahlungen zuordnen“).
- **Kontoauszüge hochladen:** die Ablagefläche des Imports, immer da, auch ohne gewählte Bewegung.

Nach dem Buchen springt die Seite zur nächsten offenen Bewegung der Liste, in ihrer Sortierung und mit ihrer
Suche; nach dem Ändern einer Buchung bleibt sie bei ihr. Auch „Sichere Vorschläge buchen“ bucht genau das, was die Liste
umfasst. Eine Seite zeigt höchstens 2000 Zeilen und sagt, wenn es mehr sind.

### Journal `/transactions/journal`

Alle Buchungen mit Datum, Objekt, Kostenart, Text, Zeitraum und Betrag, wahlweise nach Leistungszeitraum oder
nach Buchungsdatum, mit Summen für Einnahmen, Ausgaben und Überschuss. Rechts: Buchungen ohne Kontobewegung
anlegen (Barzahlung, Korrektur) und die Summen je Kostenart. An einer solchen Buchung hängen ihre Dokumente wie an
einer Kontobewegung.

### Jahresübersicht `/transactions/year`

Was ein Objekt im gewählten Zeitraum eingebracht und gekostet hat, je Kostenart und aufgeteilt nach Nutzung:
**vermietet, privat, Firma**. Ohne gewähltes Objekt steht je Objekt eine Zeile da, dazu, was an keinem Objekt gebucht ist.
Am Objekt führt „Jahresübersicht“ dorthin. Gespeichert wird nichts, gerechnet wird aus den Buchungen (`uimmo/usage.py`).

- Was an einem Mietvertrag oder einer Einheit gebucht ist, zählt ganz zu deren Nutzung. Kosten am ganzen Haus gehen
  nach dem Schlüssel ihrer Kostenart auf alle Einheiten, auch die eigenen. Für umlagefähige Kosten ist das der Schlüssel
  der Nebenkostenabrechnung, für die übrigen (Dach, Zinsen, Verwaltung) „Wohn- und Nutzfläche“, solange unter
  *Stammdaten → Umlageschlüssel je Objekt* nichts anderes steht. Ein Klick auf den Schlüssel führt hin.
- Maßgeblich ist die Nutzung in der Zeit, für die gezahlt wurde, ohne Zeitraum am Tag der Zahlung. Eine Reparatur im
  Februar bleibt privat, auch wenn die Wohnung ab Juli vermietet ist.
- **Leerstand** zählt zu dem, was danach kommt, sonst zu dem, was davor war; eine Einheit, die nie belegt war, zählt als
  vermietet. Unter „Nutzung der Einheiten“ steht jeder Zeitraum mit seinem Grund.
- **MwSt:** Ist sie an der Buchung eingetragen, zeigt die letzte Spalte, was davon auf die Firma entfällt. Aus einer Rechnung
  wird sie gelesen, wenn sie genau zu Betrag und Steuersatz passt, und geht mit in die Buchung. MwSt auf Mieten gibt es nicht.
- Einnahmen am ganzen Haus ohne Mietvertrag zählen als vermietet; ihre Summe steht dabei.
- Voreingestellt ist das Buchungsdatum, also was in dem Jahr bezahlt wurde. „nach Leistungszeitraum“ rechnet wie das Journal.
- Kaution, Tilgung und Umbuchungen zählen nicht mit. Abschreibungen kennt die App nicht.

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
Ziel (Kostenart, Objekt, Kontakt). Alle angegebenen Merkmale müssen zutreffen. Eine gelernte Regel verschwindet von selbst,
wenn nichts mehr so gebucht ist. Wer sie hier ändert, macht sie zu einer von Hand; die bleibt.

„fehlt“ in der Spalte Objekt heißt: Diese Kosten gehören zu einem Objekt, gebucht wurde bisher ohne. Danach wird nichts ohne
Nachsehen gebucht, bis eine Zahlung ihr Objekt hat. Der Link an der Regel zeigt alle Zahlungen dieser Gegenseite; ankreuzen
und Objekt wählen ergänzt es bei den alten.

**Mehrere Wohnungen, eine Hausverwaltung:** je Wohnung (und Garage, wenn sie eigens abgebucht wird) eine Zahlung buchen, den
Rest erledigt „Sichere Vorschläge buchen“. Die Liste zeigt zu jeder Zahlung die Wohnung. Unterscheidet sich nur der Betrag,
braucht jede Erhöhung wieder eine Buchung von Hand. Eine eigene Regel mit der Nummer aus dem Verwendungszweck geht allem vor.

## Dokumente `/documents`

Filter: Typ oder ganze Gruppe, Status (neu, gelesen, Vertrag fehlt, bestätigt, ohne Kontobewegung), Objekt, Suche
(auch im Text der Dokumente), Zeitraum. Neue Dokumente werden beim Hochladen sofort gelesen. Was auf ein Objekt
gezogen wurde, gehört zu ihm, solange der Text kein anderes nennt.

Was mit einem Dokument geschieht, folgt aus seinem Typ. Die Typen stehen in drei Gruppen:

| Gruppe | Typen | Zahlungen |
|---|---|---|
| **Rechnungen und Zahlungsbelege** | Rechnung, Quittung / Kassenbon, Bescheid, Versicherungsbeitrag, Wasser-, Strom- / Gas-, Heizkosten- und Hausgeldabrechnung | Daraus wird gebucht. Ohne Zahlung steht das Dokument unter „ohne Kontobewegung“ |
| **Verträge und eigene Abrechnungen** | Mietvertrag, sonstiger Vertrag, Wirtschaftsplan, Nebenkostenabrechnung | Sie sagen, was gezahlt wird. Die Zahlungen lassen sich zuordnen, gewartet wird auf keine |
| **Unterlagen** | Übergabeprotokoll, Baupläne, Teilungserklärung, Grundbuchauszug, Energieausweis, Kontoauszug, Schriftverkehr, Sonstiges | Nur zum Nachschlagen |

Mehrere Typen je Dokument sind möglich; es zählt die erste Gruppe, aus der einer angekreuzt ist.

Rechts zum gewählten Dokument: Öffnen, Herunterladen, „Neu lesen“, „Mit Modell lesen“ (wenn eingerichtet); die
Felder; „Speichern und bestätigen“. Die Felder folgen dem Typ sofort: Betrag, Nummer, Aussteller, IBAN, Kostenart
und Kostenträger haben alle Rechnungen und aus der zweiten Gruppe alles außer dem Mietvertrag, Lohnanteil und MwSt nur
Rechnungen. Was ausgeblendet ist, bleibt beim Speichern unangetastet und steht auch in keiner Liste. Bei einem
Mietvertrag ohne Vertrag heißt der Knopf „Speichern und weiter zum Mietvertrag“. **„Nur ablegen“** behält ein Papier,
das auf nichts warten soll: einen Mietvertrag ohne Vertrag, eine alte oder privat bezahlte Rechnung. Darunter:

- **Mietvertrag: gelesene Angaben** bei einem Mietvertrag. Gehört das Dokument zu einem Vertrag, stehen hier dessen
  Werte zum Ändern (Kennung, Beginn, Ende, Kaution, erste Miethöhe, Personen), unter jedem die Stelle im Dokument und,
  wo es etwas anderes sagt, was dort gelesen wurde. Darüber steht, ob die Beträge die Gesamtmiete des Vertrags ergeben
  und sonst, wie viel fehlt. „Im Mietvertrag speichern“ ändert den Vertrag; Einheit, Mieter und spätere Miethöhen
  stehen dort. Fehlt der Vertrag noch, sind es die Vorschläge für sein Formular. Über den Feldern des Dokuments steht,
  zu welchem Vertrag es gehört oder dass der noch fehlt (siehe Mietverträge).
- **Neue Miethöhe** bei einer Nebenkostenabrechnung und jedem Schreiben zu einem Mietvertrag, das eine Miete nennt: das
  Formular der Miethöhe, vorbelegt aus dem Dokument, mit der Fundstelle unter jedem Feld. Steht nichts darin, sagt der
  Kasten das. Ist die Miethöhe eingetragen, steht dort, bei welchem Vertrag. Liegt eine Abrechnung noch bei keinem Vertrag,
  werden die genannt, deren Mieter darin vorkommen.
- **Kontobewegungen:** was auf das Dokument gezahlt wurde, mit Summe. Weicht sie vom Betrag des Dokuments ab, steht
  der daneben: Eine Jahresrechnung nennt meist nur den Rest, die Abschläge kommen dazu. Bei einem Mietvertrag
  stehen die gebuchten Mieten seines Mietverhältnisses schon da, und „Ansehen und buchen“ führt zu den offenen
  Zahlungen seiner Mieter. Eine Bewegung mit gleichem Betrag wird mit
  Bewertung und „Verknüpfen und buchen“ angeboten, alles Übrige über „Kontobewegungen zuordnen“. „Bar bezahlt:
  buchen“ legt eine Buchung ohne Konto an. In der Liste steht 🏦, ab zwei Zahlungen mit der Zahl.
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

### Dokumente und Zahlungen zuordnen

Ein Dokument kann viele Zahlungen haben (die Abschläge eines Jahres und der Rest, alles, was auf einen Vertrag
gezahlt wird), eine Zahlung mehrere Dokumente. Gewählt wird von beiden Seiten, immer nach demselben Muster:
ankreuzen, einen Knopf drücken. Zuerst steht da, was passt, mit dem Grund; daneben steht, wie viel gewählt ist.

- **Zahlungen eines Dokuments** `/documents/movements?document=ID`, vom Dokument aus „Kontobewegungen zuordnen“.
  Filter: passende, alle, zugeordnete, nur offene, Konto, Suche, Zeitraum. „Auswahl verknüpfen“ verknüpft nur.
  „Verknüpfen und offene buchen“ bucht die offenen dazu, mit der Kostenart und dem Objekt neben dem Knopf; was schon
  gebucht ist, bleibt, wie es ist. Mieten werden unter „Zahlungen der Mieter“ oder an der Kontobewegung gebucht, nicht
  am Mietvertrag; was auf ihn gebucht ist, gehört ohne Verknüpfung dazu.
- **Dokumente einer Zahlung** `/documents/choose?transaction=ID`, bei einer Buchung ohne Konto `?booking=ID`, von
  dort aus „Andere Dokumente wählen“. Filter: Typ, alle oder nur ohne Kontobewegung, Suche, Zeitraum.

Ein Beispiel ist die Gasrechnung von Juli bis Juni: Rechnung öffnen, „Kontobewegungen zuordnen“, die zwölf passenden
Zahlungen ankreuzen, „Verknüpfen und offene buchen“. Die Abschläge zählen in dem Jahr, in dem sie bezahlt wurden; der
Rest trägt den Zeitraum der Rechnung und lässt sich an seiner Kontobewegung zum Jahreswechsel teilen. Was dann noch
abweicht, zeigt die Nebenkostenabrechnung (`nebenkosten.md`, „Kosten über den Jahreswechsel“).

### Bedienung durch eine KI

Wer die Zuordnung einem Programm überlassen will, das den Browser bedient, braucht dafür keine eigene Schnittstelle:

- Anfangen bei `/documents?status=unbooked&year=all` (Rechnungen ohne Kontobewegung) und
  `/transactions?status=open&year=all` (offene Bewegungen). Alles Offene der Mieter eines Vertrags steht unter
  `/leases/payments?id=ID`.
- Jedes Kästchen, jedes Feld und jeder Knopf dieser Seiten trägt einen Namen, das Kästchen den seiner Zeile
  („01.03.2026 Nordgas GmbH -180,00 € auswählen“). Ziehen mit der Maus ist nirgends nötig.
- Filter und Suche stehen in der Adresse: `show=fit`, `all` oder `linked`, `state=open`, `search=`, `account=ID`,
  `year=2026` oder `all`.
- Verknüpft und gebucht wird nur auf Knopfdruck; danach sagt eine Meldung, was geschehen ist. Rückgängig: ✖ an der
  Verknüpfung, „Buchung aufheben“ an der Kontobewegung.
- Am besten bekommt die KI einen eigenen Benutzer mit „lesen und schreiben“ für den einen Bestand und ohne
  Administratorrechte. Er lässt sich jederzeit sperren.

## Bilder `/pictures`

Liste mit Vorschau, Filter nach Bildtyp, Suche. Formular: Bildtyp, Datum, Beschreibung, Verknüpfungen. Vor dem
Löschen nennt die Rückfrage, womit das Bild verknüpft ist.

## Abrechnungen `/settlements`

Neue Abrechnung: Objekt, Zeitraum, Art der Vorauszahlungen. Zur gewählten Abrechnung links das Ergebnis je
Nutzer (Einheit, Zeitraum, Tage, Kostenanteil, Vorauszahlung, Nachzahlung oder Guthaben, PDF-Vorschau) mit
aufklappbarer Herleitung, rechts Titel, Hinweise und die Kostenposten (aufnehmen, Bezeichnung, angesetzter
Betrag, Schlüssel samt Zählerart oder Einheit, Lohnanteil). Die Seite eines Entwurfs ist ein Formular: „Speichern“
übernimmt alle Zeilen, und auch jeder andere Knopf („Kosten neu aus den Buchungen holen“, ✖, „Hinzufügen“, „Abschließen“)
nimmt mit, was gerade eingetippt ist. Ist ein Betrag nicht lesbar, bleibt alles Eingegebene stehen. Weicht ein Schlüssel von
dem des Objekts ab, steht das dabei, und „Schlüssel des Objekts übernehmen“ gleicht ihn an. „Abschließen und PDFs ablegen“ sperrt die Posten und legt je
Mietvertrag ein PDF ab; „Wieder öffnen“ nimmt das zurück. Fehlt die neue Anschrift eines ausgezogenen Mieters, steht das
bei den Hinweisen; sein Name führt zum Kontakt. Dort steht auch ein Mietvertrag, der noch am ganzen Objekt statt an einer
Einheit hängt, einer ohne Vorauszahlung, bei dem das Anschreiben deshalb alle Kosten verlangt, und einer, zu dem Mieten ohne
Mietvertrag gebucht sind. Enthält die Abrechnung Gebühren für Kabel oder Internet ab Juli 2024, steht auch das da; der Name des
Postens führt zu den Zahlungen. Rechenregeln: `nebenkosten.md`.

**Neue Vorauszahlungen:** Im Entwurf steht unter dem Ergebnis, was die Kosten je Mieter im Monat ausmachen, daneben die
bisherige und die neue Vorauszahlung. Angekreuzt ist, was sich deutlich unterscheidet und wogegen nichts spricht; Betrag und
Beginn lassen sich ändern. „In die Anschreiben übernehmen“ setzt sie in die Anschreiben („Vorschau“ zeigt es), mit dem
Abschließen stehen sie auch als Miethöhe in den Mietverträgen. „Wieder öffnen“ nimmt sie dort zurück, solange sie noch nicht
gelten. Wie alles auf der Seite nimmt auch jeder andere Knopf mit, was hier geändert wurde. Ein unberührter Vorschlag bleibt
ein Vorschlag, und nennen die Anschreiben dadurch etwas anderes, fragt das Abschließen noch einmal.

**Aus der Hausgeldabrechnung** (bei einer WEG, oder sobald eine Hausgeldabrechnung zum Objekt abgelegt ist): die
Abrechnungen der Hausverwaltung, die zu diesem Objekt und Jahr gehören. „Posten übernehmen“ zeigt die
Kostentabelle des Papiers mit Fundstellen. Angekreuzt ist, was das Papier als umlagefähig ausweist und einer
umlagefähigen Kostenart zugeordnet werden konnte; Bezeichnung, Betrag und Kostenart lassen sich ändern. Die
gewählten Posten gehen als direkte Kosten der Einheit in die Abrechnung; die Kosten des Hauses und der Schlüssel
des Papiers erscheinen im Anschreiben. Ein zweites Übernehmen ersetzt das erste. Ist für eine Einheit mit
übernommenen Posten keine Grundsteuer angesetzt, steht ein Hinweis da.

## Stammdaten `/masterdata`

- **Kostenarten:** Bezeichnung, Art, Gruppe, umlagefähig, Standard-Schlüssel, Zählerart, Nummer nach § 2
  BetrKV, Stichwörter, Reihenfolge. Die Liste und alle Auswahlfelder sind alphabetisch; die Reihenfolge gilt in Abrechnungen
  und Übersichten.
- **Konten** `/accounts`: Liste mit Saldo (Anfangsbestand plus Bewegungen) und Zahl offener Bewegungen. Formular: Name,
  Kontoart, IBAN, BIC, Bank, Inhaber, Anfangsbestand. Block Verknüpfungen: mit Objekten und Kontakten. Ein Konto, das
  zu genau einem Objekt gehört, schlägt dieses Objekt bei jeder Buchung vor.
- **Umlageschlüssel je Objekt:** alle Kostenarten auf einer Seite, auch über „Umlageschlüssel“ am Objekt zu erreichen.
  „Speichern“ übernimmt die ganze Seite. Was vom Standard abweicht, ist so gekennzeichnet; bei „Verbrauch“ steht die
  Zählerart gleich mit in der Auswahl. Ein neuer Schlüssel gilt auch in einer angefangenen Abrechnung des Objekts, solange dort
  kein anderer gewählt ist, und die Meldung nennt sie. Abgeschlossene Abrechnungen bleiben unberührt. Unter „Nimmt nicht
  teil“ die Einheiten, die von dieser Kostenart nichts tragen (eine Wohnung mit eigenem Eingang nichts von der
  Treppenhausreinigung). Mindestens eine Einheit muss übrig bleiben. Darunter stehen die Kosten, die kein Mieter trägt:
  Ihr Schlüssel gilt nur für die Jahresübersicht.
- **Zähler:** je Einheit, mit Ständen. Bei einem Zählertausch bekommt der alte einen letzten Stand und der neue
  einen eigenen Eintrag mit seinem ersten Stand; die Abrechnung zählt beide zusammen (`nebenkosten.md`).

## Einstellungen `/settings`

- **Allgemein** (für den Bestand, in dem man gerade arbeitet): Absender, Anschrift, IBAN für Nachzahlungen, Texte (auch der zur neuen Vorauszahlung) und Zahlungsziel der Abrechnung, Endpunkt und
  Name des Modells; eigenes Passwort ändern.
- **Daten:** ganze Datenbank als SQL, einzelne Tabelle als CSV oder SQL (auf Wunsch nur für ein Objekt),
  Sicherung als ZIP (Datenbank und Dateien), Übersicht der Tabellen. Für Administratoren die SQL-Konsole: ohne
  Haken nur lesend, mit „Schreiben erlauben“ alle Befehle in einer Transaktion.
- **Benutzer** (Administratoren): anlegen, Passwort setzen, sperren, Bestände freigeben (lesen oder schreiben).
  Die Freigabe gilt für jeden, auch für Administratoren.
- **Bestände** (Administratoren): anlegen, umbenennen, deaktivieren, Benutzer freigeben. Mehrere braucht nur,
  wer Immobilien für andere verwaltet (je Kunde einer); für eigene Immobilien genügt der eigene Bestand.
- **Info:** Version, Datenverzeichnis, ob Tesseract vorhanden ist, Grenzen.
