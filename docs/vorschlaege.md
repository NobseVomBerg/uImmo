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
| **Mietvertrag** | Geld von oder an einen Mieter | *Wessen Zahlung:* mit einem Dokument des Vertrags verknüpft 60, Bankverbindung eines Mieters 55, Konto, von dem schon für ihn gezahlt wurde 50, nur das Konto anderer offener Zahlungen, die ihn nennen, 45 (nie sicher), Name eines der Mieter als Gegenseite 40 (im Verwendungszweck 20, mit Vorname 30; dazu 10, wenn der Zahler so mit Vornamen heißt), Vertragskennung im Zweck 20, Kürzel der Einheit 10. *Wofür:* Betrag gleich Sollmiete 40, Sollmiete und eine bekannte Rate 40 bis 44, Wort „Miete“ 5 |
| **Beleg** | Eine Rechnung (Gruppe „Rechnungen und Zahlungsbelege“) mit gleichem Betrag, die noch keine Zahlung hat und nicht „nur abgelegt“ ist | Betrag 40, Belegnummer im Verwendungszweck 35, IBAN des Belegs 25, Name des Ausstellers 15, Zahlung bis 60 Tage nach dem Beleg 10. Der Betrag allein reicht nie |
| **Umbuchung** | Gegenkonto ist ein eigenes Konto | 92 |
| **Regel** | Von Hand angelegte oder gelernte Regel | IBAN 85, Name 70, Verwendungszweck 70; dazu bis 10 für die Zahl der Zahlungen, die gerade so gebucht sind, 10 für eine Regel von Hand |
| **Stichwort** | Wort einer Kostenart im Verwendungszweck | 40, je weiteres Stichwort 10 (höchstens 60), bekannter Dienstleister 10 |
| **WEG** | Geld an eine Eigentümergemeinschaft oder ihre Hausverwaltung, ohne Stichwort im Verwendungszweck | Hausgeld 40, Verwaltungskosten 35, bekannter Dienstleister 10 |

### Schutz vor falscher Sicherheit

- **Jeder Cent muss erklärt sein:** Ein Mietvorschlag ist nur sicher, wenn der Betrag die Sollmiete ist oder sie
  und ein Rest, der so schon einmal gebucht wurde (die Rate der Kaution, die Rate eines Rückstands), den der Zweck
  mit seinem Betrag nennt oder der die Kaution oder den genannten Monat genau vollständig macht. Alles andere – eine
  Teilzahlung, eine geänderte Miete, die erste Rate, eine ganze Miete im Monat eines Umzugs – wird vorgeschlagen und
  wartet auf einen Blick.
- **Ein Blick genügt:** Zahlt ein Amt jeden Monat denselben Teil der Miete oder steht im Zweck weiter „Miete und
  Kaution“, obwohl die Kaution vollständig ist, ist derselbe Betrag vom selben Konto sicher, sobald er einmal als
  Miete gebucht ist – mit „Kaution“ im Zweck erst, wenn das Wort auch dort stand. Das gilt, bis sich die vereinbarte
  Miete ändert, nicht zweimal für denselben Monat und nie, wenn der Zweck einen Rückstand oder mehrere Monate nennt. Eine
  Rate auf einen Rückstand zählt nur für denselben Rückstand.
- **Derselbe Betrag, etwas anderes:** War er zuletzt mehr als eine Miete (Wohnung und Garage, Miete und Rückstand) und
  ist nach einer Erhöhung zufällig genau die neue Miete, wartet er auf einen Blick.
- **Mehrere Verträge:** Passen zwei Mietverträge ähnlich gut, ist keiner sicher. Verglichen wird vor der
  Kappung bei 99, damit der passende Betrag Wohnung und Garage derselben Mieterin trennt.
- **Mieter gleichen Namens:** Nennt die Gegenseite einen von ihnen mit Vor- und Nachnamen, ist nur er gemeint, auch
  wenn der Betrag zur Miete des anderen passt. „J. Müller“ kann Jan oder Jana sein: Ohne bekannte Bankverbindung
  ist dann nichts sicher, ebenso wenig, wenn zum Nachnamen des einen der Vorname eines anderen Mieters steht. Zahlt
  ein Amt für beide, entscheidet der volle Name im Verwendungszweck.
- **Einzahlungen des Eigentümers:** Er zahlt ein, was ein Mieter ihm bar gegeben hat, und daneben eigenes Geld. Anders als
  bei einer Mutter oder einem Amt sagen sein Konto und sein Name deshalb nicht, für wen eine Zahlung ist; das tut nur der
  Verwendungszweck. Nennt er den Mieter, gehört sie zu ihm, auch wenn sonst alles von diesem Konto „Privat“ war. Spricht er
  nur von Miete, Kaution oder Abrechnung und kam von dort schon Geld für genau diese Mieter, steht sie mit einem Zweifel da.
  Alles andere erscheint bei keinem Mieter. Eine Auszahlung an ihn tut das nur, wenn der Zweck einen Mieter mit seiner Kaution
  oder Abrechnung nennt. Als Eigentümer gelten (`contacts.Owners`) die Kontakte „Eigentümer“, die Inhaber der eigenen Bankkonten,
  der Absender der Anschreiben und jeder, dessen Zahlung schon einmal als „Privat“ gelernt wurde. „Einlage“ und „Entnahme“ im
  Zweck genügen auch ohne das.
- **Ein Lieferant, mehrere Kostenarten:** Regeln werden je Konto, Kostenart und Objekt gelernt. Nennt der
  Verwendungszweck ein Stichwort der Kostenart der Regel, gibt es 5 Punkte; nennt er nur Stichwörter anderer
  Kostenarten, 15 Punkte Abzug. So trennen sich Wasser und Strom vom selben Versorger. Passen zwei Regeln mit
  verschiedenem Ziel gleich gut, ist keine sicher.
- **Hausgeld ohne das Wort Hausgeld:** Auf dem Kontoauszug steht oft nur „WEG Birkenweg 12“ oder der Name der Hausverwaltung.
  Geht das Geld an eine WEG, ist es Hausgeld; an eine Hausverwaltung auch, wenn das genannte Haus eine WEG ist oder, ohne
  genanntes Haus, eine im Bestand steht. „WEG“ zählt am Anfang, nach einer Hausnummer, vor einer Straße und in
  Großbuchstaben; „Neuer Weg 7“ ist eine Straße (`names_association`). Ihre eigene Arbeit („Verwaltergebühr“) bleibt
  Verwaltungskosten, und was der Verwendungszweck nennt, geht immer vor. Steht „Hausgeld“ darin, ist es das, auch wenn daneben
  „Hausverwaltung“ oder „Heizkosten“ steht. Gezahlt wird für eine Wohnung, nicht für das Haus: Vorgeschlagen wird die genannte
  („Whg 2“ genügt, wenn nur eine WEG im Bestand ist) oder die einzige. Eine gelernte Regel, die daraus Verwaltungskosten macht,
  ist nie sicher, wenn der Verwendungszweck das nicht selbst sagt; eine von Hand geschriebene schon.
- **Objekt im Verwendungszweck:** Nennt er das Objekt der Regel, 5 Punkte; nennt er ein anderes, 15 Abzug. Haus
  und Wohnung widersprechen sich nicht, bestätigen sich aber nur, wenn das Haus keine zweite Wohnung hat.
- **Ein Empfänger, mehrere Objekte:** Eine Verwaltung bucht das Hausgeld zweier Wohnungen von einem Konto ab, eine Stadt
  die Grundsteuer für jede einzeln. Welche Wohnung gemeint ist, sagt der Reihe nach eine eigene Regel mit Worten aus dem
  Verwendungszweck, das dort genannte Objekt oder der Vergleich mit den bisherigen Buchungen (nächster Abschnitt). Sagt
  keins davon etwas, ist nichts sicher.
- **Objekt fehlt:** Betriebskosten, Instandhaltung und Hausgeld gehören zu einem Objekt. Eine Regel ohne Objekt schlägt sie
  vor, ist aber nie sicher; dasselbe gilt für Hausgeld, das nur beim Haus steht, wenn es dort mehrere Wohnungen gibt. Ist
  eine Zahlung mit Objekt gebucht, zählt die Regel ohne nicht mehr.
- **Nummer in einer eigenen Regel:** „Obj. 1“ steckt auch in „Obj. 10“. Geht die Nummer im Verwendungszweck weiter, ist die
  Regel nicht sicher. Ein Leerzeichen mitten in einer langen Nummer stört nicht, Banken brechen den Text beliebig um.
- **Ergebnis einer Hausgeldabrechnung:** Passt eine Zahlung zum Ergebnis einer abgelegten Hausgeldabrechnung, ist
  sie Hausgeld, in beiden Richtungen. Das Wort „Guthaben“ im Verwendungszweck macht sie nicht zur Rückzahlung
  an einen Mieter.
- **Stichwörter:** Die im Verwendungszweck entscheiden, die im Namen der Gegenseite nur bei Gleichstand
  („Hausgeld“ an eine „Hausverwaltung“ ist Hausgeld). Ein Nachname ist kein Stichwort: „Müll“ steckt nicht in
  „Müller“ (`util.keyword_count`, auch bei der Belegerkennung).
- **Geld zurück:** Zahlt ein Versorger oder ein Amt etwas zurück („Gutschrift“, „Erstattung“, „Guthaben“ …), wird
  die Kostenart vorgeschlagen, zu der die Zahlung gehörte; sie mindert dort die Kosten.

### Eine Mietzahlung ist eine Zeile

Ein Mieter überweist seine Miete, nicht ihre Bestandteile. Vorgeschlagen und gebucht wird deshalb die ganze
Zahlung in einer Zeile mit der Kostenart **Miete** – ob sie der Sollmiete entspricht, darüber oder darunter
liegt. Was davon Kaltmiete und was Vorauszahlung war, steht nicht an der Buchung, sondern wird dort aus der
Miethöhe errechnet, wo es darauf ankommt (Mieterkonto, Nebenkostenabrechnung; `nebenkosten.md`, „Vorauszahlungen“).

Die Kostenarten Kaltmiete, Betriebskosten- und Heizkosten-Vorauszahlung und Sonstige Miete gibt es weiter: für
ältere Buchungen und für den Mieter, der einen Teil wirklich einzeln überweist. Ein Vorschlag teilt nicht mehr
in sie auf. Das Wort „Miete“ im Verwendungszweck führt auch ohne passenden Vertrag zur Kostenart Miete.

**Für welchen Monat?** Es zählt, in dieser Reihenfolge:

1. Der Monat im Verwendungszweck („03/2025“, „März 2025“, „Okt. 24“). Ohne Jahr ist es der letzte dieses Namens oder einer
   der nächsten zwei Monate: „Miete Oktober“ im März ist der vergangene. Ein Rückstand meint nie einen kommenden. Steht
   derselbe Text auch bei Zahlungen für andere Monate, ist es ein Dauerauftrag, den niemand anpasst; dann sagt der Monat
   nichts. Nur ein Jahr später kann er wieder stimmen.
2. Die Gewohnheit: Wie viele Tage nach dem Ersten ihres Monats zahlen diese Mieter von diesem Konto sonst? Das sagen die
   gebuchten und die sicheren Zahlungen davor und danach und die offenen, die ihren Monat nennen. Wer am 28. für den
   laufenden Monat zahlt, tut das jedes Mal; nach einer Buchung ist das bekannt. Es zählen die fünf Zahlungen, die
   zeitlich am nächsten liegen; sind sie uneins, sagen sie nichts. Ebenso wenig sagen die erste Miete (sie ist zum
   Einzug fällig), der Rest einer Miete, der nachkommt, zwei Mieten innerhalb weniger Tage (eine ist vorgezogen oder
   nachgeholt) und eine einzelne, die erst nach ihrem Monat kam.
3. Der Tag: bis zum 24. der laufende Monat, ab dem 25. der nächste.

Sind zwei Monate offen und kommen beide in Frage, ist der Vorschlag nicht sicher und nennt den anderen; ebenso, wenn
einer der beiden erst durch einen Vorschlag bezahlt wäre. Kommt mitten im Monat genau die neue Miete, die erst ab dem
nächsten gilt, wird der nächste vorgeschlagen, auch das nicht als sicher. Ein Monat, der schon bezahlt ist, wird nicht noch
einmal vorgeschlagen. Nennen zwei Zahlungen denselben, geht die ältere vor, auch wenn sie selbst noch einen Blick braucht; die
spätere ist dann nicht sicher.

**Wohnung und Garage in einer Überweisung:** Ist der Zahler Mieter mehrerer Verträge und ergibt der Betrag genau die
Summe ihrer Mieten, wird je Vertrag eine Zeile vorgeschlagen. Kommen mehrere Zusammenstellungen in Frage (zwei
Garagen zum selben Preis), entscheidet der Nutzer. Nennt der Zweck Garage, Stellplatz oder Carport, spricht das für
deren Vertrag. Eine Nachzahlung, die so hoch ist wie die Garagenmiete, ist nicht sicher, solange auch für die Wohnung
etwas fehlt: Sie kann ein Teil von deren Miete sein.

**Rücklastschrift:** Kommt eine Lastschrift zurück („Rücklastschrift“, „Lastschriftrückgabe“, „mangels Deckung“ …),
wird die Miete ihres Monats mit umgekehrtem Vorzeichen vorgeschlagen. Der Monat ist danach wieder offen. Welcher es ist,
sagt die letzte Zahlung genau dieses Betrags in den acht Wochen davor; kommen zwei in Frage, entscheidet der Nutzer. Geht
so viel zurück, ohne dass der Zweck einen Grund nennt, ist der Vorschlag derselbe, aber nie sicher.

Bei „Nachzahlung“, „Abrechnung“ oder „Guthaben“ im Zweck wird das Ergebnis der Nebenkostenabrechnung
vorgeschlagen; „Mietnachzahlung“, „Rückstand“ und „Mietschuld“ meinen eine alte Miete. „Nebenkosten“ allein meint die
Abrechnung nur, wenn an der Miete nichts fehlt, und ist nie sicher.

### Die Zahlungen eines Mieters hängen zusammen (`tenancies.py`, `tenant_payments.py`)

Wofür eine Zahlung ist, sagt oft erst, was davor kam. Zuerst wird gefragt, wessen Zahlung es ist – einer von mehreren
Mietern genügt, und ein früherer Name unter „Suchbegriffe“ zählt wie der heutige –, dann, wofür:

- **Verträge, die aufeinander folgen** (`tenancies.moves`): Endet ein Vertrag ungefähr dann, wenn der nächste derselben
  Mieter beginnt (höchstens 92 Tage Lücke, 62 Tage Überschneidung), ist das ein Umzug oder ein neuer Vertrag für
  dieselbe Wohnung. Rückstand und Kaution laufen dann weiter. Was auf die Kaution der alten Wohnung gezahlt ist, zählt
  für die neue, ohne dass jemand umbucht; auch richtig ist, sie zurückzuzahlen und neu zu verlangen. Eine Garage folgt
  keiner Wohnung, und trennen sich Mitbewohner, folgt auf ihren Vertrag keiner.
- **Der Monat eines Umzugs** gehört nach Tagen beiden Wohnungen, der Umzugstag nur der neuen. Kaum jemand rechnet das
  aus: Auch die ganze alte oder die ganze neue Miete wird erkannt und verteilt, aber nie als sicher.
- **Was über die Miete hinausgeht**, ist eine Rate der Kaution, ein Stück eines Rückstands, das Ergebnis einer
  Abrechnung oder die nächste Miete. Es zählt, was der Zweck nennt, soweit das Konto der Mieter es hergibt: Eine Rate
  ist nie höher als der Teil der Kaution, der noch offen ist. Ein Rückstand gehört zu dem Monat, den der Zweck nennt,
  sonst zu dem der letzten Rate, sonst zum ältesten, in dem so viel fehlt; fehlt in mehreren so viel, werden die anderen
  genannt, und die erste Rate wartet auf einen Blick. Das tut sie auch, wenn der Mietvertrag älter ist als die ersten
  Kontobewegungen: Dann kann die Schuld aus der Zeit davor sein. Schreibt jemand aus Gewohnheit „Kaution“, obwohl sie
  vollständig ist, bleibt ein Rückstand, wenn der Betrag zu ihm passt. Nennt der Zweck nichts, zählt, als was derselbe
  Betrag schon einmal gebucht wurde.
- **„Kaution“ allein im Zweck** meint den ganzen Betrag, aber nicht als sicher, wenn so viel nicht mehr offen ist oder
  wenn er auch eine Miete mit einer Rate sein kann. Als Miete mit einer Rate ist er erst sicher, wenn die Rate schon
  einmal so gebucht ist. Ist die Rate so hoch wie die Miete und nennt der Zweck keine Kaution, können es zwei Mieten
  sein; auch das will einen Blick. „Letzte Rate“, obwohl danach noch etwas fehlt, wird gemeldet: Dann ist eine Zahlung
  ausgeblieben oder nicht importiert.

**Mehrere offene Zahlungen** (`suggest.plan`) werden durchgerechnet, als wären die übrigen so gebucht wie vorgeschlagen:
zuerst alle, die genau die Miete ihres Monats sind und an denen keine ältere etwas ändern kann, dann der Rest nach dem
Tag. Zahlungen, die für zwei Haushalte gleichen Namens in Frage kommen, werden mit denen beider zusammen gerechnet. Darum
sagen die Liste, die einzelne Kontobewegung, der Mietvertrag und sein Dokument dasselbe. Was auf einem unsicheren
Vorschlag beruht, ist selbst nicht sicher; ist der eine gebucht, werden es auch die anderen. Gerechnet wird mit den
ältesten 200 Zahlungen derselben Mieter und rund 1.200 je Seite; darüber hinaus gilt nur noch die einfache Miete eines
Monats als sicher.

`suggest.book_planned` bucht genau, was gezeigt wurde: Das Formular trägt je Zahlung ein Zeichen der gezeigten
Aufteilung (`Suggestion.mark`). Passt eines nicht mehr, wird nichts gebucht.

### Daten, die kaum stimmen können (`lease_dates.py`)

Ein falsches Jahr im Mietbeginn ist schnell getippt und verschiebt alles: Sollmieten, Umzug und Kaution passen zu keiner
Zahlung mehr. Die App fragt nach, wenn

- der Mietbeginn mehr als einen Monat vor dem Datum des Mietvertrags liegt oder nur mit einem anderen Jahr dazu passt,
- zwei Verträge derselben Mieter nur mit einem anderen Jahr aneinander anschließen und nicht für beide Miete kommt.

Als Datum des Vertrags zählt, was über den Unterschriften gelesen oder von Hand eingetragen wurde. Ein Datum aus dem
Dateinamen kann das des Scans sein: Dann fällt nur ein Unterschied von genau einem Jahr auf (sieben Tage Spielraum). Der
Tag des Uploads sagt nichts. Geändert wird nichts von selbst: Ein Knopf übernimmt das vorgeschlagene Datum, der andere
sagt „stimmt so“; danach wird erst wieder gefragt, wenn sich eines der Daten ändert.

### Neue Miethöhen (`rent_changes.py`)

Eingetragen ist oft nur die Miete aus dem Vertrag, gezahlt wird längst eine andere. Zwei Dinge verraten eine Miethöhe, die
fehlt: ein Dokument beim Mietvertrag, das sie nennt (`receipts/adjustment.py`), und die Zahlungen. Jeder Vorschlag ist eine
ganze Miethöhe; was das Papier nicht nennt, kommt aus der davor.

- **Was gemeint ist**, sagt, was passt: „Miete“ kann die Kaltmiete sein oder alles, „Vorauszahlung“ eine der beiden oder
  ihre Summe. Verglichen werden die Miete davor, der bisherige Betrag laut Papier, seine Gesamtmiete und was seitdem kommt.
  Passt mehreres gleich gut, ist nichts sicher. Steht die Miete im Vertrag in einer Summe, wird die alte Vorauszahlung aus
  ihr herausgerechnet, wenn Papier oder Zahlungen sie verraten.
- **Sicher** (angekreuzt) ist nur, was ein Papier mit Tag und Betrag nennt. Sicher ist es nicht, wenn seitdem etwas anderes
  gezahlt wird, das Papier keinen der Mieter nennt oder zu mehreren Verträgen gehört, zwei Papiere sich widersprechen, für
  den Tag schon etwas anderes eingetragen ist oder die Miete davor selbst fraglich ist.
- **Zahlungen allein** sind nie sicher. Gefragt wird, wenn in mindestens drei Monaten derselbe höhere Betrag kam; ein oder
  zwei Monate mit etwas anderem dazwischen stören nicht. Nicht gefragt wird, wenn danach wieder die alte Miete kommt, bei
  Raten der Kaution im ersten Jahr und wenn mehr als das Anderthalbfache und noch 100 € kommt. Weniger als vereinbart ist
  nie ein Grund.
- **Beliebige Reihenfolge:** Wird erst das jüngere Papier übernommen und dann das ältere, steht in der jüngeren Miethöhe noch
  ein alter Betrag, den ihr Papier nicht nennt. Auch das wird vorgeschlagen.
- Übernommen wird, was gezeigt wurde: Hat sich etwas geändert, wird nichts eingetragen. Ein „nein“ merkt sich die App je
  Vertrag (`Settings`, `rent_change_no:ID`).

### Lernen (`banking._learn`)

Beim Buchen mit „Zuordnung merken“:

- Zahlt ein Konto Miete, wird die IBAN bei dem Mieter gespeichert, dessen Name am besten passt; ein Vorname oder ein
  Suchbegriff genügt. Passt keiner (ein Amt zahlt) oder zahlt der Eigentümer ein, entsteht eine Regel für diesen Vertrag, die
  auch nach einem Umzug gilt.
- Trägt die Buchung einen Kontakt, wird die IBAN beim Kontakt gespeichert.
- Kosten machen den Empfänger nie zum Mieter, auch wenn an der Buchung ein Mietvertrag steht.
- Eine Buchung in einer Zeile wird zur gelernten Regel: dieses Konto (ohne IBAN: dieser Name, ohne beides: das
  Stichwort im Verwendungszweck) bedeutet diese Kostenart und dieses Objekt. Jede weitere Bestätigung erhöht
  `HitCount`.

Eine einmal bestätigte Zuordnung über die IBAN ist beim nächsten Mal mit 86 Punkten sicher.

Eine **Berichtigung** nimmt das zurück (`banking._unlearn`). Wird eine Buchung mit „Zuordnung merken“ geändert, aufgehoben oder
ignoriert, ist ihrer Regel nicht mehr zu trauen, bis sie jemand bestätigt (`HitCount` 0) – egal, wie oft „Sichere Vorschläge
buchen“ sie vorher angewendet hat. Sie schlägt noch vor, aber nichts ist sicher, solange die meisten Zahlungen dieses Empfängers
so gebucht sind: Es kann der Irrtum sein oder die Ausnahme. Sind die anderen berichtigt, gilt das Neue; ist die Regel einmal
bestätigt, gilt sie wieder. Ist nichts mehr so gebucht, wird sie vergessen. Wer eine gelernte Regel von Hand ändert, macht sie
zu seiner eigenen; die bleibt.

War nur das Objekt falsch, bleibt die Regel, wie sie ist: Die Kostenart stimmte ja. Dass es nun zwei Objekte gibt, zeigt der
Vergleich mit den Buchungen (nächster Abschnitt); unterscheidet die Zahlungen nichts, ist keine mehr sicher.

### Welche Wohnung ist gemeint, wenn der Empfänger derselbe ist? (`payees.py`)

Alle Zahlungen an einen Empfänger, gebucht oder offen, werden zu **Reihen** sortiert: gleiche Worte und gleiche Nummern, ohne
Tage, Monate und das, was jedes Mal anders ist (Rechnungsnummern). Eine Wohnung wird erkannt

1. an einer **Kennung**: einer Nummer im Verwendungszweck oder dem Mandat, die ihre Zahlungen haben und die für keine andere,
2. an ihrer **Reihe**, wenn die regelmäßig kommt und bisher nur für sie gebucht wurde („Hausgeld Garage“),
3. am **Betrag**, wenn sich sonst nichts unterscheidet. Das gilt nur in einem Monat, in dem genau die bekannten Beträge
   abgebucht wurden, für jede Wohnung einer: Nach einer Erhöhung kann der Betrag der einen der alte der anderen sein.
   Kamen in irgendeinem Monat mehr verschiedene Beträge als bekannte Wohnungen, fehlt noch eine, und nichts davon ist sicher.

Es genügt, je Wohnung eine Zahlung zu buchen (beim Betrag je Wohnung und Erhöhung eine). Gelernt wird dabei nichts Eigenes,
verglichen wird mit den Buchungen, wie sie jetzt stehen: Eine Berichtigung wirkt sofort.

Solange erst **eine Wohnung bekannt** ist, darf die zweite nicht mitlaufen. Nicht sicher ist deshalb eine Zahlung, wenn in
den Monaten ringsum mehr davon kommen als Monate, wenn sie eine andere Nummer an derselben Stelle trägt, ein Wort
ausgetauscht ist oder der Empfänger regelmäßig noch etwas anderes bekommt. Eine Zahlung, die ein paar Tage zu früh oder zu
spät kam, zählt für ihren Monat.

Geprüft wird das mit gewürfelten Hausverwaltungen (`python -m tests.random_payees <Startzahl> <Anzahl>`).

### Welcher Mietvertrag ist gemeint? (`lease_of.py`)

Wer von Hand bucht, wählt die Wohnung. Mieterkonto und Abrechnung gehen aber nach dem Mietvertrag, und im Monat eines
Mieterwechsels zahlen zwei für dieselbe Wohnung. Für Miete, Vorauszahlungen, Kaution und das Ergebnis einer Abrechnung sucht die
App den Vertrag deshalb selbst, bei jeder Buchung und in jedem Vorschlag aus Regel, Stichwort oder Dokument:

1. **Zeit:** Nennt die Zeile einen Zeitraum, gilt der. Sonst entscheidet der Tag der Zahlung: Eine Miete kommt bis zu 45 Tage zu
   spät oder ein paar Tage zu früh, eine Kaution geht bis zu 400 Tage nach dem Auszug zurück, eine Abrechnung wird bis zu zwei
   Jahre danach bezahlt. Spricht der Verwendungszweck von einem Rückstand, kommen auch frühere Mieter in Frage.
2. **Zahler:** Kontakt, eigenes Konto oder voller Name eines Mieters sagen, wessen Zahlung es ist, sonst der Nachname. Wohnt er
   nicht in der gewählten Wohnung, fragt die App. Ein Eigentümer reicht weiter, was Mieter ihm gaben; sein Name zählt nicht.
3. **Abwägen:** Kommen mehrere Verträge in Frage, muss einer um 2 Punkte vorn liegen: übliche Zeit 2, Betrag auf den Cent 2,
   dasselbe Konto hat schon für ihn gezahlt 1.

Bleibt es offen, wird gefragt (`Unclear`). Dasselbe gilt, wenn der Zahler unbekannt und nur das Haus gewählt ist: Die Verträge der
anderen Wohnungen sind vielleicht noch nicht eingetragen. Passt gar keiner, wird ohne Mietvertrag gebucht. Hat jemand „ohne
Mietvertrag“ gewählt (`Bookings.NoLease`), fragt niemand mehr danach.

Den **Monat** einer Miete trägt die App nur ein, wenn er sicher ist: der im Verwendungszweck, sonst der einzige, für den so viel
fehlt. Kommen zwei in Frage, bleibt der Zeitraum leer, und das Mieterkonto zählt nach dem Tag. Hat jemand den Mietvertrag selbst
gewählt, kommt der Monat nur bei genau einer Monatsmiete dazu.

Ein Vorschlag aus Regel oder Stichwort ist mit einem so gefundenen Vertrag nie sicher: Von diesem Zahler kam für ihn noch nichts,
sonst käme der Vorschlag vom Mietvertrag. Der steht immer vor einer Regel für Miete.

Geprüft wird das mit gewürfelten Häusern (`python -m tests.random_leases <Startzahl> <Anzahl>`): Partner mit anderem Namen, Ämter,
geteilte Mieten, Nachzügler, nicht eingetragene Verträge. Keine Zahlung darf ungesehen an den falschen Vertrag gehen.

### Welches Objekt ist gemeint? (`properties.find_mentioned`)

Ein Objekt wird an seinem Kürzel oder seiner Straße erkannt („Lindenstr. 12“ findet „Lindenstraße 12“). Eine
Einheit zusätzlich an dem, was sie im Objekt unterscheidet: dem Ende ihres Kürzels („WE3“, auch „WE 3“) oder
ihrem Namen („Wohnung 3“). Die Wörter für eine Wohnung stehen füreinander, und „Nr.“ darf dazwischen stehen:
„WE3“ ist auch „Whg 3“, „Wohnung Nr. 3“ und „Einheit 3“. Eine Hausnummer zählt nur als ganze Zahl: „Hauptstr. 1“
ist weder „Hauptstr. 11“ noch „Hauptstr. 1-5“. Hat eine Einheit eine eigene Anschrift, wird sie auch daran
erkannt, aber nur, wenn sie dort die einzige ist; haben mehrere dieselbe Hausnummer, muss der Text eine von
ihnen nennen, sonst bleibt es beim Haus. Ohne Nennung gilt das Objekt, zu dem das Konto als
einziges gehört, sonst das einzige Objekt des Bestands.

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
| Art | Wörter im Kopf: Bescheid, Beitragsrechnung, Nebenkostenabrechnung, Wasser plus Abrechnung, Rechnung, Kassenbon, Quittung … Kündigung, Übergabeprotokoll oder Mieterhöhung nennen einen Mietvertrag, sind aber keiner; „Diese Rechnung gilt als Quittung“ macht keine Quittung. Ein sonstiger Vertrag ist, was sich im Titel so nennt („Wartungsvertrag“, „Vertrag über …“, „Versicherungsschein“) und nichts von einer Rechnung hat; im Zweifel ist es die Rechnung, denn nur die wartet auf eine Zahlung. Sagt der Text nichts, zählt der Dateiname (Mietvertrag, Vertrag, Quittung, Rechnung). Was auf der Fläche für Mietverträge landet, ist einer |
| Datum | Hinter „Rechnungsdatum“, „Belegdatum“, „Datum“; nicht aus Zeilen mit Liefer-, Leistungs- oder Fälligkeitsdatum. Sonst das erste Datum im Kopf, mit Hinweis. Nie ein Geburtsdatum |
| Betrag | Zeilen mit „Rechnungsbetrag“, „Gesamtbetrag“, „Zu zahlen“, „Nachzahlung“, „Jahresbetrag“ … (Rang 1) vor „Summe“, „Betrag“ (Rang 2); nie Netto, Zwischensumme, Abschlag. Innerhalb eines Rangs die letzte Zeile. Ohne Beschriftung der größte Betrag, mit Hinweis |
| Nummer | Hinter Rechnungsnummer, Belegnummer, Kassenzeichen, Buchungszeichen, Vertragskonto, Kundennummer … Die erste dieser Reihenfolge wird die Belegnummer, alle zusammen stehen als „weitere Nummern“ |
| Zeitraum | „Abrechnungszeitraum 01.01.2025 – 31.12.2025“ oder „Kalenderjahr 2025“ |
| Aussteller | Kontakt über eine IBAN im Beleg, sonst über seinen Namen im Kopf oder Fuß, sonst eine Kopfzeile mit Rechtsform („EG“ in Großbuchstaben ist das Erdgeschoss, keine Genossenschaft). Eigene IBANs und Namen zählen nicht |
| Beschreibung | Typ, Aussteller und Nummer – oder das, was der Name der hochgeladenen Datei sagte, wenn das mehr ist („Mietvertrag Maier, Schulz“ statt „Mietvertrag“); ein erkannter Typ oder ein Aussteller allein ersetzt ihn nie |
| Objekt | wie bei den Buchungsvorschlägen (`find_mentioned`). Nennt der Text keines oder nur das Haus, gilt das Objekt, auf das die Datei gezogen wurde |
| Kostenart | Bisherige Buchungen des Kontakts: eine Kostenart → diese; mehrere → die, auf die die Stichwörter zeigen. Sonst die Stichwörter allein |
| Lohnanteil | Zeilen mit „Lohnanteil“, „Lohnkosten“, „Arbeitskosten“ |
| MwSt | Zeilen mit „MwSt“, „USt“, „Umsatzsteuer“, wenn ihr Betrag auf den Cent zu Gesamtbetrag und Steuersatz passt (19, 7, 16, 5 %); bei zwei Sätzen auf einer Rechnung bleibt sie leer |

Ein Versorger rechnet Wasser und Strom ab, und seine Anschrift kann „Am Wasserwerk“ heißen: Zwischen
Wasser- und Stromabrechnung entscheidet die Titelzeile. Eine „Jahresabrechnung“ ist nur dann die einer WEG,
wenn das Papier von Wohnungseigentümern, Miteigentumsanteilen oder Hausgeld spricht; zwischen Abrechnung und
Wirtschaftsplan entscheidet, was zuerst im Kopf steht.

### Die Kostentabelle einer Hausverwaltung (`receipts/statement.py`)

Bei einer Hausgeldabrechnung und einem Wirtschaftsplan wird zusätzlich die Tabelle gelesen: je Zeile
Bezeichnung, Kosten des Hauses, Schlüssel, Anteil der Wohnung und was davon umlagefähig ist. Drei Arten, das
Letzte zu sagen, werden verstanden:

| Aufmachung | Beispiel |
|---|---|
| Blöcke mit Überschrift | „Umlagefähige Kosten“ … „Nicht umlagefähige Kosten“ … |
| eine Spalte mit dem umlagefähigen Betrag | „Hausmeister MEA 9.600,00 614,40 491,52“ unter „davon umlagefähig“ |
| ein Kennzeichen je Zeile | „Müllgebühren Einheit 396,00 ja“ |

Sagt das Papier nichts, bleibt die Frage offen, und die Seite schlägt vor, was die Kostenart üblicherweise ist.
Eine Rücklage ist nie umlagefähig, gleich in welchem Block sie steht.

**Selbstprüfung:** Jede Summe, die das Papier nennt („Summe umlagefähige Kosten“, „Gesamtkosten“, „davon
umlagefähig“), muss die Summe gelesener Zeilen sein. Passt eine nicht, wurde eine Zeile übersehen oder falsch
gelesen, und die Seite sagt das. Der Gedanke stammt aus uEinkommensteuer: Dort gilt der neue Monatssatz einer
Tabelle „bisher | ab … | Differenz“ nur, wenn alt plus Differenz neu ergibt. So wird hier auch das neue
Hausgeld eines Wirtschaftsplans gelesen, daneben aus einem Satz („Ihr neuer monatlicher Hausgeldvorschuss“).

Welche Kostenart eine Zeile meint, entscheidet das erste passende Wort der Bezeichnung („Wasser und Abwasser“
ist Wasser, „Niederschlagswasser“ Entwässerung); die Stichwörter der Kostenarten zählen mit. Ergebnis
(Nachzahlung oder Guthaben) und Hausgeld-Soll werden gelesen; fehlt die Richtung, bleibt das Ergebnis leer.

Nicht gelesen wird, zu welcher Wohnung ein Papier gehört, wenn es das nur in einem Kopf mit Wohnungsnummern
anderer Art sagt, und kein Papier, das die Kosten nicht als Tabelle mit einer Kopfzeile bringt.

### Der Mietvertrag (`receipts/lease.py`)

Ein Mietvertrag ist keine Rechnung: Betrag, Kostenart, Lohnanteil und ein aus dem Text geratener Aussteller werden
bei ihm nicht gelesen, ebenso wenig bei Unterlagen. (Ein sonstiger Vertrag behält Aussteller, Kostenart und einen
klar bezeichneten Betrag, eine Nebenkostenabrechnung ihre Nachzahlung.) Stattdessen liest `lease.read`, was das Formular eines neuen Mietvertrags braucht – als Angebot mit Fundstelle, gespeichert wird nichts:

| Angabe | Wie |
|---|---|
| Mieter | Die Stelle, an der der Vertrag seine Mieter nennt: hinter „Mieter:“, unter „Mieter“ als Überschrift oder zwischen den Vermietern und dem Wort „Mieter“; nennt die erste Erwähnung niemanden, die nächste. Angeboten werden Kontakte, deren Name dort steht; Eigentümer nie. Wer dort steht und kein Kontakt ist, wird mit Anrede, Vorname und Name gelesen und steht im Formular als neuer Kontakt |
| Einheit | Wo der Vertrag sagt, was vermietet wird („Mietsache“, „Vermietet wird“), sonst irgendwo (`find_mentioned`). Ein Haus mit mehreren Einheiten bleibt offen. Vorrang hat die Einheit, an der das Dokument hängt |
| Beginn, Ende | Datum hinter „beginn…“; „Mietzeit: … bis …“, „endet am“, „befristet bis“. Kündigungsfrist, Kündigungsverzicht und Renovierungsbeginn zählen nicht |
| Kaltmiete, Vorauszahlungen, Sonstiges, Kaution | Der erste Betrag direkt hinter dem Wort, das ihn benennt (höchstens 90 Zeichen, nichts mit „jährlich“ oder „erhöht sich“ dazwischen). „640,- €“ und „210 €“ sind Beträge, „88,00 m²“, „3 Zimmer“ und „9,00 €/m²“ nicht. Was hinter „einschließlich“ steht, benennt den Betrag nicht |
| Personen, Vertragsnummer | „von 2 Personen“, „Mietvertrag Nr. …“ |

Ein Satz endet nicht, wo das Papier umbricht: Wort und Betrag oder Datum dürfen in zwei Zeilen stehen. Stehen
aber mehrere Bezeichnungen untereinander und die Beträge danach (eine spaltenweise gelesene Tabelle), wird nichts
zugeordnet. Eine Miete „einschließlich Nebenkosten“ ist keine Kaltmiete; Betriebs- und Heizkosten in einem Betrag
stehen bei den Betriebskosten, mit Hinweis; bei Staffel- und Indexmiete gilt die erste Miete, mit Hinweis.

**Selbstprüfung:** Nennt der Vertrag die Gesamtmiete, müssen die gelesenen Teile sie ergeben. Fehlt etwas, sucht der
Leser rund um die Miete nach genau diesem Betrag: einem, den kein bekanntes Wort benennt, mehreren zusammen oder einer
Zahl, deren Eurozeichen der Scan verloren hat („Garten: 35 C“). Er steht dann unter „Sonstiges“, mit Fundstelle und
Hinweis; ein weiterer Betrag für Betriebs- oder Heizkosten zählt zu diesen. Was nur ab und zu oder im Jahr anfällt
(Schlüssel, Mahnung, Kleinreparatur), ist nie ein Teil der Miete, auch wenn es zufällig passt. Geht es dann nicht auf,
steht da, wie viel fehlt oder zu viel ist. Ohne Gesamtmiete im Vertrag wird ein solcher Betrag nur genannt.

Am Dokument selbst ist das Datum der Tag der Unterschrift, der Zeitraum die Mietzeit, der Kontakt der erste Mieter.
Das Modell liest Mietverträge noch nicht mit.

**Vom Dokument zum Mietvertrag** (`receipts/contract.py`): `lease_draft` füllt das Formular des Vertrags. Vorrang hat,
was der Nutzer selbst gesagt hat: die Einheit, auf die er die Datei gezogen hat, dann Objekt, Kontakt und Zeitraum
eines gespeicherten Dokuments, dann die Verknüpfungen; erst danach zählt das Gelesene. Wer im Vertrag steht und keinem der
gewählten Kontakte entspricht, kommt als neuer Mieter dazu; heißt jemand ähnlich wie ein vorhandener Kontakt, sagt die
Seite das. Gibt es für die Einheit in dieser Zeit schon einen Vertrag, wird er zuerst angeboten. `needs_lease` sagt, ob
ein Mietvertrag noch auf seinen Vertrag wartet; `finish_lease` und `file_only` beenden das.

**Danach** zeigt die Seite des Dokuments, was am Mietvertrag steht, und nicht, was gelesen wurde
(`web/pages_leases.agreed_forms`). Geändert wird nur dort (`leases.put_agreed`), eine zweite Fassung der Werte gibt es
nicht. Der gespeicherte Text wird bei jedem Aufruf neu ausgewertet: Ein besserer Leser wirkt auch bei alten Dokumenten.

### Die neue Miete in Abrechnung und Schreiben (`receipts/adjustment.py`)

Gesucht werden der Tag, ab dem etwas gilt, der Betrag und wofür er ist: in Sätzen („erhöht sich ab dem 01.07.2024 auf …“),
in Zeilen unter einer Überschrift („Neue Miete ab …“) und in Tabellen (bisher, neu, Differenz). Ein Betrag zählt nur, wenn das
Papier ihn neu nennt oder sein Tag nach dem abgerechneten Zeitraum liegt. Was innerhalb des Zeitraums galt, ist Geschichte;
Jahresbeträge, Nachzahlung, Guthaben, Raten, Kaution und Anteile sind keine Miete. Ein Tag ohne Jahr wird aus dem Datum des
Papiers abgeleitet und gemeldet, ebenso mehrere Tage oder Beträge. Eine Tabellenzeile, in der bisher und Differenz nicht den
neuen Betrag ergeben, bleibt weg.

**Scans:** Übliche Lesefehler in Zahlen werden berichtigt (Leerzeichen hinter dem Komma, Punkt statt Komma, O statt 0, C statt €,
fehlende Umlaute), aber nie eine Ziffer durch eine andere ersetzt. Steht neben der neuen Miete ein Betrag, der sich trotzdem
nicht lesen oder keinem Wort zuordnen lässt, wird das gemeldet, und nichts davon ist sicher: Sonst würde der Rest für das Ganze
gehalten. Eine falsch erkannte Ziffer sieht dem Text niemand an. Ein Scan ist deshalb nur sicher, wenn die Zahlungen denselben
Tag und denselben Betrag sagen.

Gelesen werden Nebenkosten- und Heizkostenabrechnung, Schriftverkehr und „Sonstiges“, von den Mietverträgen nur ein
Nachtrag. Abrechnungen, die die App selbst geschrieben hat, bleiben außen vor: Ihre neue Vorauszahlung steht schon im
Mietvertrag (`nebenkosten.md`, „Neue Vorauszahlung“).

### Das Modell

Übernommen aus uEinkommensteuer (`estlib/reading.py`), mit denselben drei Eigenschaften: nie blockierend (keine
Antwort ändert nichts), nie unbegrenzt (Token-Grenze, begrenzte Muster), nie blind vertraut. Ein Betrag des
Modells wird nur übernommen, wenn genau ein „Ergebnis“ gemeldet ist, der Wert in seinem eigenen Zitat steht und
das Zitat im Belegtext vorkommt; bei einem Bild ohne Text muss die Rechnung des Belegs aufgehen. Eingeschaltet
wird das Modell unter *Einstellungen* (Endpunkt und Modellname); gelesen wird es je Beleg über „Mit Modell lesen“.

### Dokument und Zahlung (`receipts/payments.py`)

**Was passt.** Zwei Stufen, und keine verknüpft oder bucht von selbst:

- *Gleicher Betrag* plus mindestens ein weiteres Merkmal, mit Bewertung wie bei den Buchungsvorschlägen. „Verknüpfen
  und buchen“ bucht eine offene Bewegung mit Kostenart, Objekt, Zeitraum, Lohnanteil und MwSt der Rechnung. Umgekehrt
  erscheint die Rechnung an der Kontobewegung als Vorschlag.
- *Gleicher Empfänger* bei anderem Betrag (`movements_for`, `documents_for`): Bankverbindung, Nummer im
  Verwendungszweck oder Name. Das sind Abschläge und laufende Zahlungen; sie stehen mit dem Grund da, ohne Bewertung.
  Zu einem Mietvertrag passt, was auf ihn gebucht ist oder dafür vorgeschlagen wird; solange er noch nicht angelegt
  ist, was seine Mieter zahlen.
  - Der **Name** passt, wenn einer den anderen ganz enthält („Grünwerk GmbH“ und „Gartenbau Grünwerk“). Ein einzelnes
    gemeinsames Wort ist oft nur der Ort: Stadt, Stadtwerke und Jobcenter einer Stadt sind drei Empfänger. Haben zwei
    Kontakte denselben Nachnamen, muss auch der Vorname dastehen.
  - Der **Tag** passt bei einer Rechnung in ihrem Zeitraum (die nächste Zahlung gehört schon zur nächsten Rechnung;
    ohne Zeitraum ein Jahr davor und danach) und bis 180 Tage danach, wenn die Zahlung ihren Betrag oder ihre Nummer
    nennt; bei einem Vertrag während seiner Laufzeit; bei einer Nebenkostenabrechnung im Jahr nach ihr.
  - Was schon als **andere Kostenart** gebucht ist, passt nicht: Viele Versorger liefern Strom und Wasser.

**Wie mehrere auf einmal gebucht werden** (`attach`): alle oder keine, mit der gewählten Kostenart und dem Objekt.
Zeitraum, Lohnanteil und MwSt der Rechnung bekommt die eine Zahlung mit ihrem Betrag. Ergeben mehrere zusammen den Betrag,
teilen sie sich Lohnanteil und MwSt, und den Zeitraum, wenn er in einem Jahr liegt. Abschläge bekommen nichts davon:
Nichts sagt, für welchen Teil des Zeitraums sie sind, und ohne Zeitraum zählt eine Buchung am Tag der Zahlung.

Ein Mietvertrag bucht nie: Mieten brauchen ihren Monat und werden unter „Zahlungen der Mieter“ oder an der Kontobewegung
gebucht. Was auf ein Mietverhältnis gebucht ist, gehört auch ohne Verknüpfung zu seinem Papier (`rents_of`,
`contracts_of`).

## Messlatte

`tests/test_demo_flow.py` fährt den ganzen Ablauf an den Demodaten und hält fest:

- kein als sicher eingestufter Vorschlag ist falsch,
- mindestens 80 % der Bewegungen eines Jahres buchen sich über sichere Vorschläge,
- nach einem gebuchten Jahr hat jede Bewegung des Folgejahres einen richtigen Vorschlag.

`tests/test_walk.py` legt dieselbe Latte an einen zweiten, anders gebauten Bestand, der ganz über die Formulare
eingegeben wird (`uimmo/demo/walk.py`): ein Haus mit Laden, Eigennutzung und einer Wohnung mit eigenem Eingang,
dazu vier Wohnungen in drei WEG mit drei Hausverwaltungen. Dort gilt außerdem: Jedes geprüfte Feld der 19
Papiere ist richtig gelesen, und was aus den Hausgeldabrechnungen in die Abrechnungen der Mieter kommt, stimmt
auf den Cent mit den Zahlen überein, aus denen die Papiere erzeugt wurden. Drei der Mietverträge entstehen aus
ihrem hochgeladenen Vertrag, jeder anders geschrieben (Tabelle, Sätze ohne Cent, Liste mit „insgesamt“): Was das
vorbelegte Formular zeigt, muss stimmen.

`tests/test_oddities.py` spielt die Sonderfälle durch (`uimmo/demo/oddities.py`): gleiche Namen, fremde Zahler,
Raten, Rückgaben, Abschläge mit einer Rechnung über zwei Jahre, einen Umzug im Haus. Jeder Fall sagt, welcher Vorschlag
richtig ist und ob er sicher sein darf.

`tests/test_moving_house.py` rechnet die Geschichte eines Mietverhältnisses durch: Umzug in eine billigere Wohnung,
Kaution in Raten, eine ausgefallene Miete, die in kleinen Beträgen nachkommt, ein Konto auf einen früheren Namen. Jede
Zahlung muss so aufgeteilt sein, wie sie gemeint ist, einzeln gebucht wie alle auf einmal.

`tests/random_tenants.py` würfelt solche Geschichten: wann jemand zahlt, was er schreibt, ob er umzieht, die Kaution
abstottert, einen Monat auslässt, eine Mieterhöhung vergisst. In jedem zweiten Bestand zahlt auch der Eigentümer ein, bare
Mieten und eigenes Geld. Weil das Programm weiß, wofür jede Zahlung gemeint ist,
findet es Vorschläge, die sicher aussehen und falsch sind – vor der ersten Buchung, beim Buchen aller sicheren und beim
Buchen eines nach dem anderen. `python -m tests.random_tenants 5000 20` prüft zwanzig Bestände und druckt jeden Fehlgriff;
`tests/test_random_tenants.py` prüft immer dieselben. Was dabei auffiel, steht als eigener Test in
`tests/test_rent_month.py`.

`tests/random_papers.py` und `tests/random_rents.py` tun dasselbe für neue Miethöhen: Das erste würfelt Abrechnungen und
Schreiben aus üblichen Sätzen und prüft, was gelesen wird, das zweite Mietverträge über mehrere Jahre mit einem Teil ihrer
Papiere und Zahlungen, mit `scan` auch mit den Lesefehlern eines Scans. Kein angekreuzter Vorschlag darf falsch sein, und kommen alle Papiere einzeln und in beliebiger
Reihenfolge, müssen am Ende alle Miethöhen stimmen.

Die Demodaten sind sauberer als echte Auszüge. Die Zahlen zeigen, dass die Mechanik trägt, nicht, wie hoch die
Quote im eigenen Bestand sein wird.
