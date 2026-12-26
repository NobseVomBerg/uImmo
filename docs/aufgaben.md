# Offene Aufgaben und bekannte Grenzen

Erledigtes wird hier gelöscht; die Geschichte steht im `git log`.

## Nächste Ausbaustufe: WEG

- Hausgeldabrechnung je Eigentümer: Verteilung nach Miteigentumsanteil oder gleichmäßig, Rücklage, Status
  Erstellt und Versendet, PDF mit Beilage der relevanten Rechnungen. Der Rechenkern (`billing/engine.py`)
  verteilt schon nach Miteigentumsanteil; es fehlen Eigentümer als Empfänger, Rücklagenentwicklung und die
  Darstellung nach WEG-Recht.
- Wirtschaftsplan aus den Kosten des Vorjahres.

## Vermietete Eigentumswohnung

- Die Kostentabelle einer Hausgeldabrechnung wird nur gelesen, wenn sie eine Kopfzeile hat und der PDF-Text die
  Zeilen zusammenhält. Geprüft ist das an drei erfundenen Aufmachungen, an keinem echten Papier.
- Das Sprachmodell liest die Kostentabelle nicht mit; es könnte die Fälle übernehmen, an denen die Regeln
  scheitern.
- Der Wirtschaftsplan zeigt das neue Hausgeld und die umlagefähigen Kosten je Monat neben der Vorauszahlung des
  Mieters. Daraus eine neue Miethöhe vorzuschlagen oder ein Anpassungsschreiben zu erzeugen, fehlt.
- Das neue Hausgeld aus dem Wirtschaftsplan wird nicht mit den Kontobewegungen abgeglichen (falscher Betrag,
  vergessene Umstellung des Dauerauftrags).
- Hausgeld wird als eine Kostenart gebucht; der Anteil für die Rücklage wird nicht abgetrennt.
- Direkte Posten tragen im Anschreiben das Kürzel der Einheit im Namen („Grundsteuer (Birke12-WE2)“).

## Mietverwaltung

- Heizkostenabrechnung nach Heizkostenverordnung (Grund- und Verbrauchsanteil, Warmwasser).
- Kosten über den Jahreswechsel teilt der Nutzer, mit einem Vorschlag nach Tagen. Die Teilbeträge, die eine Rechnung
  nennt (Verbrauch bis 31. Dezember, Verbrauch ab 1. Januar), liest niemand, und nach Gradtagen wird nicht gerechnet.
- Mahnwesen: Mahnstufen und Schreiben aus dem Mieterkonto.
- Mieterhöhung: Staffel und Index, Schreiben, Fristen.
- Wer eine Pauschale oder eine Inklusivmiete zahlt, bekommt trotzdem ein Anschreiben über seinen Anteil. Ausnehmen lässt er sich
  nicht; der Entwurf weist nur darauf hin, dass keine Vorauszahlung vereinbart ist.
- Die neue Vorauszahlung aus der eigenen Abrechnung steht nur in deren Anschreiben. Ein eigenes Schreiben zwischendurch, etwa
  nach einem neuen Tarif, gibt es nicht.
- Kautionsabrechnung beim Auszug; Kautionskonto je Mieter mit Zinsen.
- Dass ein Vertrag auf einen anderen folgt (Umzug im Haus), erkennt die App an Mietern und Daten. Von Hand verbinden
  oder trennen lassen sich zwei Verträge nicht.
- Eine Ratenzahlung (Kaution, Mietschuld) wird nicht vereinbart, nur erkannt: Bleibt eine Rate aus, sagt es niemand.
- Übergabeprotokoll, Serienbriefe, Wiedervorlagen und Fristen (Abrechnungsfrist, Vertragsende).
- Die Jahresübersicht teilt Kosten nach Nutzung auf, füllt aber keine Anlage V: Es fehlen Abschreibungen, größere
  Erhaltungsaufwendungen, die sich auf mehrere Jahre verteilen, und die Zeilen des Vordrucks.
- Jahresexport für alle Objekte und Einheiten als ODF-Tabelle ([Issue 2](https://github.com/NobseVomBerg/uImmo/issues/2)).
- Eine Einheit ist immer ganz privat, Firma oder vermietet. Ein Arbeitszimmer in der eigenen Wohnung braucht eine eigene Einheit.

## Buchungen und Import

- Eine Rechnung mit zwei Kostenarten (Wasser und Abwasser) wird als eine Kostenart vorgeschlagen; geteilt wird
  von Hand. Die Posten der Rechnung zu lesen, würde den Vorschlag fertig machen.
- Die Liste der Kontobewegungen rechnet für jede offene Zeile einen Vorschlag. Mit 60 Wohnungen dauert das auf dem
  Entwicklungsrechner eine gute halbe Sekunde je Seite, wenn zwei Jahre nicht gebucht sind, und eine gute Sekunde bei
  fünf Jahren; ein Blättern fehlt.
- Die Sonderumlage einer WEG hat keine eigene Kostenart; vorgeschlagen wird sie als Hausgeld.
- Mehrere auf einmal lassen sich nicht ignorieren, und Buchungen ohne Kontobewegung (Journal) nur einzeln ändern.

- Online-Banking über FinTS. Voraussetzung ist eine Registrierung des Produkts bei der Deutschen
  Kreditwirtschaft; die Zugangsdaten dürfen nicht im Klartext gespeichert werden.
- Weitere Formate: MT940, PDF-Kontoauszüge einzelner Banken (Vorbild: uBuchhaltung, `importers/vbr.py`).
- Zwei Importe desselben Umsatzes aus verschiedenen Formaten (CAMT und CSV) werden nur als „prüfen“ markiert,
  nicht als doppelt erkannt, weil sich die Texte unterscheiden.
- Buchungen nach dem Abschluss einer Abrechnung sperren oder kennzeichnen.

## Dokumente

- Abschläge und laufende Zahlungen werden mit einem Griff zugeordnet, aber nicht von selbst: Die nächste Zahlung an
  denselben Versorger hängt sich nicht an seinen Vertrag.
- Als Betrag einer Jahresrechnung wird der Rest gelesen. Gesamtkosten und geleistete Abschläge stehen meist daneben;
  gelesen ließen sie sich mit den zugeordneten Zahlungen vergleichen.
- Eine KI kann die Zuordnung über die Oberfläche erledigen (`funktionen.md`, „Bedienung durch eine KI“). Ausprobiert ist
  das nur an den Demodaten. Die JSON-Schnittstelle kann weder verknüpfen noch buchen.
- Ein Dokument wird beim Hochladen in derselben Anfrage gelesen. Bei einem mehrseitigen Scan dauert die
  Texterkennung bis zu zwei Minuten, und so lange zeigt die Seite „Wird hochgeladen …“. Ablegen und Lesen
  trennen (Status „wird gelesen“).
- Der Mietvertrag-Leser (`receipts/lease.py`) ist nur an erfundenen Verträgen geprüft, mit nachgestellten Lesefehlern
  statt an echten Scans. Handschriftlich gefüllte Felder, Mieter, die in einem Satz vor dem Vermieter genannt werden,
  Beträge in Worten und Tabellen, die der Scan spaltenweise liefert, liest er nicht; das Modell liest Mietverträge
  nicht mit.
- Scans: Tesseract ist auf dem Entwicklungsrechner nicht installiert; die Tests kennen es nur als Attrappe.
  Echt geprüft wird es im Probestart des Images (`tools/probe_reader.py`): ein Bild mit einer Textzeile und
  eine PDF ohne Text. Ein echter, mehrseitiger Scan mit Stempeln und Handschrift ist noch nicht gelesen worden.
- Vorschaubilder entstehen weiter im Serverprozess (Pillow, `files.make_thumbs`); nur das Lesen von Belegen
  läuft im eigenen Prozess.
- Unter Windows endet ein nach Zeitablauf noch laufendes Tesseract nicht mit dem Leser-Prozess.
- Der Modell-Leser ist gegen eine Attrappe getestet, nicht gegen ein echtes Modell.
- E-Rechnungen (XRechnung, ZUGFeRD) strukturiert lesen statt über den Text.
- Eine Rechnung mit zwei Steuersätzen bleibt ohne MwSt; sie wird von Hand eingetragen.
- Mehrseitige Sammelscans in einzelne Belege teilen.

## Oberfläche und App

- Zweite Sprache: Texte laufen durch `i18n.t`, Meldungen mit eingesetzten Werten und die Sätze der Fachmodule
  noch nicht.
- Mobile Seiten oder App: Gerätetoken für die JSON-Schnittstelle, Beleg fotografieren und zuordnen.
- Felder im Objektformular je nach Eigentumsform ein- und ausblenden (heute stehen alle Felder mit Hinweis da).
- Die Durchläufe über die Formulare (`demo/walk.py`, `demo/oddities.py`) gehen Bilder, die SQL-Konsole, Benutzer,
  Bestände und das Löschen von Objekten, Kontakten und Verträgen nicht durch.
- Am Eigentümer eines Objekts lässt sich das Verkaufsdatum nicht nachtragen: Er wird gelöst und neu zugeordnet.
- Im echten Browser angesehen sind die neuen Seiten nur an den Demodaten; das Skript der Seite (`app.js`) läuft
  im Durchlauf nicht, `demo/browser.py` macht es nach.
- Mehrere Dateien eines Bestands gesammelt umbenennen, wenn sich ein Kürzel ändert, läuft synchron in der Anfrage.

## Betrieb und Sicherheit

- Rückspielen einer Sicherung über die Oberfläche.
- HTTPS im Server selbst (heute: Reverse Proxy davor).
- „Angemeldet bleiben“ und Abmelden aller Sitzungen eines Benutzers durch den Administrator.
- Die SQL-Konsole trennt Lesen und Schreiben, hat aber keine Zeitgrenze und keinen Schutz gegen sehr große
  Abfragen.
- Löschkonzept für personenbezogene Daten ausgezogener Mieter (DSGVO): Fristen, Sperren, Löschen.
- Die CLA-Prüfung und das Ruleset `main` sind an einem echten Pull Request von außen noch nicht gelaufen.
- Community Applications von Unraid: Die veröffentlichte Vorlage liegt im Repo von uBuchhaltung
  (`templates/uimmo.xml`), weil Unraid ein Vorlagen-Repository je Konto will. Im Portal `ca.unraid.net` unter
  *Meine Einsendungen* nachsehen, ob uImmo dort als zweite App erscheint; danach die Zeile dazu in
  `DEPLOYMENT.md` und ein Badge im README anpassen.
- Das Zugriffstoken für Docker Hub (Secret `DOCKERHUB_TOKEN`) erneuern, bevor es abläuft: Mit einem ungültigen
  Token scheitert der Lauf, und es entsteht weder Image noch Release.
- Herkunft übernommener Bausteine (alle vom selben Rechteinhaber): aus uBuchhaltung `importers/safe_xml.py`,
  `web/multipart.py` und die Logik von `importers/camt.py`; aus uEinkommensteuer `receipts/model.py`.

## Bekannte Grenzen der Vorschläge

- Die Punktwerte in `suggest.py` und `tenant_payments.py` sind gesetzt, nicht gemessen. Die Demo zeigt, dass die
  Mechanik trägt; echte Auszüge werden zeigen, wo nachzujustieren ist. Messlatte bleibt: kein sicherer Vorschlag darf
  falsch sein.
- Ein Vermieter mit mehreren Objekten und einem Handwerker, der im Verwendungszweck kein Objekt nennt,
  bekommt nach der ersten Buchung eine sichere Regel für das zuerst gebuchte Objekt. Erst die zweite, abweichende
  Buchung macht die Regeln mehrdeutig und damit unsicher. Bei regelmäßigen Zahlungen (Hausgeld, Abschläge) fällt das vorher auf.
- Zwei Wohnungen mit gleichem Betrag und ohne jeden Unterschied im Text bleiben Handarbeit. Eine Zahlung für zwei Wohnungen
  wird nicht aufgeteilt.
- Sammelüberweisungen (eine Zahlung für mehrere Rechnungen oder mehrere Mieter) werden nicht erkannt; nur mehrere
  Verträge desselben Mieters.
- Zahlt ein Mieter unter einem früheren Namen, der nicht unter „Suchbegriffe“ steht, sind die Vorschläge nicht sicher,
  bis eine seiner Zahlungen gebucht ist; danach kennt die App das Konto.
- Bei den Daten eines Mietvertrags fällt nur ein falsches Jahr auf, kein falscher Monat.
- Nennt ein Schreiben nur die neue Gesamtmiete, ist angenommen, dass die Kaltmiete steigt; angekreuzt ist das nicht. Nennt ein
  späteres Schreiben zufällig genau diese Kaltmiete, gilt sie als bekannt, bis die frühere Miethöhe berichtigt ist.
- Ist ein Mietvertrag älter als die ersten Kontobewegungen, weiß niemand, was davor bezahlt war. Eine Miete in den
  letzten Tagen eines Monats gilt dann als die des nächsten und ist sicher; wer immer am Monatsende für den laufenden
  zahlt, muss die erste Buchung selbst berichtigen. Danach stimmt es.
- Drei oder mehr Monatsmieten in einer Zahlung und eine Jahrespacht werden als abweichender Betrag vorgeschlagen;
  den Zeitraum über mehrere Monate trägt der Nutzer ein. Eine Miethöhe, die jährlich fällig ist, gibt es nicht: Bis
  zur Zahlung zeigt die Übersicht einen Rückstand.
