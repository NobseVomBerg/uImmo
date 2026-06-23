# Webservice zur Immobilienverwaltung

## Randbedingungen
- Installation lokal (localhost) oder im LAN, nicht als öffentlicher Webservice gedacht (trotzdem Sicherheitsaspekte (XSS usw) beachten)
- komplett in Python entwickelt (erstellt html-Seiten inkl Javascript)
- einige Tabellen, eventuell auch Pages, von uBuchhaltung übernehmen, weitere Infos folgen unten
- minimalistischer Stylesheet mit wenigen Regeln, die für möglichst alle Unterseiten identisch verwendet werden
  + Stylesheet-Vorlage an uBuchhaltung orientieren, aber eventuell den Header etwas großzügiger gestalten
  + automatische Modes nach Systemeinstellung für dark/light
  + Oben Menu, Höhe über alle Unterseiten absolut fix, Menü mehrzeilig (1. Zeile Hauptbereiche, 2. Zeile verschiedene Filter)
  + darunter wichtigstes Layout: grid2Cols mit links einer großen Übersichtstabelle und rechts einem Formularbereich zur Dateneingabe
  + der Formularbereich erhält eine Unterteilung
    * in ersten Block für Überschrift + Buttons
    * einen zweiten Block für die eigentlichen Eingabefelder
    * je nach Seite einen dritten Block z.B. für verknüpfte Bilder (Drag&Drop-Feld, Bilder-Vorschau) oder Dokumente
- Datenbank sqlight
- Sprachen:
  + alle Variablen, Funktionen, Kommentare im Code, DB-Tabellen und -Spalten auf Englisch
  + alle Commits vorerst auf Deutsch
  + Webinterface auf Deutsch, aber Erweiterung auf andere Sprachen als Option betrachten
  + Ich werde überwiegend Deutsch mit Dir sprechen. Du darfst nach Belieben auf Deutsch oder Englisch antworten.
- Eine separat zu entwickelnde Android-App im Hinterkopf behalten wegen eventueller Schnittstellen. Diese soll folgendes können:
  + Daten kompakt aber trotzdem ansprechend anzeigen (andere Menüführung usw)
  + Dateneingabe muss nur partiell möglich sein (zu fummelig ohne Tastatur)
  + Belege anzeigen/scannen/ablegen/zuordnen

## Inhalt
- Page Immo
  + Tabelle
    * ID
    * OwningType (Object_1Owner|Object_WEG|Object_Part) - gemeint ist, bei nur 1 Besitzer keine Teilung, Object_WEG steht für ein Objekt mit Teileigentum, Object_Part ist das Teileigentum selbst
    * wenn gesamtes Objekt
      - Grundstücksfläche Pflichtfeld
      - Wohnfläche Pflichtfeld, bei Änderung evtl. zugordnete Teileigentumseinträge anpassen
      - Nutzfläche (bei WEG teilweise Gemeinschaftsflächen)
    * wenn Teileigentum gewählt wurde:
      - ParentID (Teileigentum zeigt so auf das Gebäude) Pflichtfeld
      - Anteil in 1/10000 Pflichtfeld
      - Grundstückfläche automatisch berechnet, nicht editierbar
      - Wohnfläche automatisch berechnet, editierbar (falls Garage als eigenständiges Teileigentum -> keine Wohnfläche)
      - Nutzfläche automatisch berechnet, editierbar (kann gemeinschaftlich sein, aber auch zugordnet wie Kellerräume, Dachflächen, Garage)
    * ObjektType (Gebäude|Grundstück|Wohnung|Garage|...)
    * Anschrift
    * Kürzel (abbreviation; z.B. zum Markieren oder Benennen von Dokumenten, Vorschlag: Ort+HausNr)
    * Textfeld für Zusatzinfos (z.B. mit Garage oder Carport, ...)
  + Header/Filter
    * Zeitraum-Filter (Von ... bis ..., aktuelles Jahr + letzte 3 Jahre), Vorlage siehe uBuchhaltung
    * Umschaltung Ansicht kompakt / umfangreich
    * Filteroption Objekt und/oder Teileigentum
  + Übersichtsliste links
    * die Tabellenfelder
	  * wenn nicht kompakt, dann Vorschaubilder klein
	  * Aktions-Spalte (edit-Badge -> Eintrag rechts ins Formular laden)
  + Formularbereich rechts
    * Buttons
      - 1. Zeile: Speichern, Als neu Speichern, Löschen (optional: inklusive verknüpfter Bilder+Dokumente, die nur an diese Immo geknüpft sind)
      - 2. Zeile: Abrechnungen erstellen (Hausgeldabrechnung, Wirtschaftsplan, Nebenkostenabrechnung)
    * die Tabellenfelder
    * Liste mit verknüpften Bankkonten (bankaccounts.name + Verlinkung in die entsprechenden Settings)
    * Liste / Übersicht mit Vorschau(-Bildern) und jeweils Badges dazu
      - Drag&Drop-Bereich für neue Bilder (diese dann gleich der aktuellen Immobilie zugeordnet in der Tabelle Pictures anlegen, Bildtyp default)
      - Badge für Vollbild anzeigen (Overlay mit Pfeilen für vorheriges/nächstes Bild, auch Tasten links/rechts wenn möglich)
      - Badge für Download
      - Badge zum Editieren der Bild-Eigenschaften (Sprung in Page Pictures mit entsprechendem Bild im Formular geladen)
    * Liste mit Dokumenten
      - Drag&Drop-Bereich für neue Dokumente (diese dann gleich der aktuellen Immobilie zugeordnet in der Tabelle Documents anlegen)
      - Badge für Download
      - Badge zum Editieren der Dokument-Eigenschaften (Sprung in Page Documents mit entsprechendem Dokument im Formular geladen)

- Page Contacts
  + gemeinsame Tabelle für Mieter und Eigentümer
  + Tabelle
    * ID
    * Anrede, Name, Vorname
    * Anschrift: Zusatzzeile, Straße mit HausNr, PLZ, Ort, Land (vorausgefüllt BRD)
    * Type (Owner|Tenant)
    * wenn Owner:
      - Datum1 = Kaufdatum
      - Datum2 = Verkaufsdatum (Jahr 2500 als default für nicht verkauft)
    * wenn Mieter:
      - Datum1 = Einzug
      - Datum2 = Auszug
    * Textfeld für Zusatzinfos
  + Header/Filter
    * Zeitraum-Filter (Von ... bis ..., aktuelles Jahr + letzte 3 Jahre), Vorlage siehe uBuchhaltung
    * Umschaltung Ansicht kompakt / umfangreich
    * Type-Filter (all|Owner|Tenant)
  + Übersichtsliste links
    * die wichtigsten Tabellenfelder (ohne Datums-Spalten)
  	* wenn Ansicht nicht kompakt, dann eine Spalte mit Vorschaubildern (Typ Hauptansicht) für die ersten 3 zugeordneten Objekte (bei kompakt die Spalte einfach leer lassen?)
	  * Aktions-Spalte (edit-Badge)
  + Formularbereich rechts
    * Buttons: Speichern, Als neu Speichern, Löschen (optional: inklusive verknüpfter Bilder, die nur an diesen Kontakt geknüpft sind)
    * die Tabellenfelder
  	* Liste mit Verlinkungen zu Immobilien (hier die Verwaltung für die eher unübersichtliche Tabelle MappingImmo2Owner)
    * Liste / Übersicht mit Vorschau(-Bildern) und jeweils Badges dazu
      - Drag&Drop-Bereich für neue Bilder (diese dann gleich der aktuellen Immobilie zugeordnet in der Tabelle Pictures anlegen, Bildtyp default)
      - Badge für Vollbild anzeigen (Overlay mit Pfeilen für vorheriges/nächstes Bild, auch Tasten links/rechts wenn möglich)
      - Badge zum Editieren der Bild-Eigenschaften (Sprung in Page Pictures mit entsprechendem Bild im Formular geladen)
    * Liste mit Dokumenten
      - Drag&Drop-Bereich für neue Dokumente (diese dann gleich der aktuellen Immobilie zugeordnet in der Tabelle Documents anlegen)
      - Badge für Download
      - Badge zum Editieren der Dokument-Eigenschaften (Sprung in Page Documents mit entsprechendem Dokument im Formular geladen)

- Namenstruktur von Pictures / Documents:
  + Bei Zuordnung zu einer Immobilie:
    + "[JJJJMMDD] - [Immo.Abbreviation] - [ID]"
  + Sonst bei Zuordnung zu einem Kontakt:
    + "[JJJJMMDD] - [Contacts.Name] - [ID]"
  + wenn mehrere Immobilien/Kontakte verknüpft: den erstbesten Eintrag nehmen, Immo hat Vorrang vor Kontakt
  + wenn Immo/Kontakt gelöscht oder Verknüpfung gelöscht wird, den nächstbesten Eintrag verwenden und den Dateinamen anpassen, entsprechende DB-Einträge ebenfalls
  + Datum: Falls beim Upload im Dateinamen ein Datum enthalten war, dieses verwenden, sonst das Uploaddatum
  + Wenn beim Picture/Document das Datum geändert wird, auch den Dateinamen anpassen!
  + ID ist die Document.ID oder Picture.ID
  + für Pictures immer auch Vorschaubilder erstellen (klein für Tabelle links, mittel für Formularbereich rechts)

- Page Pictures
  + Bilder unter /data/pictures ablegen, Dateiname siehe Namensstruktur
  + Tabelle
    * ID
    * Bildtyp (Hauptansicht|Grundriß|Lageplan|sonstige), sonstige ist default
    * Datum
    * Dateiname (autogenerated, nicht änderbar, Verzeichnis ist fix)
    * Beschreibung
  + Header/Filter
    * Type-Filter (all|Hauptansicht|...)
    * Suchfeld (sucht in Name + Beschreibung)
  + Übersichtsliste links
    * Vorschaubild klein
    * die Tabellenfelder, Beschreibung aber gekürzt (kein Umbruch)
	  * Aktions-Spalte (edit-Badge, löschen)
  + Formularbereich rechts
    * Drag&Drop-Bereich für neue Bilder (Dateiname siehe Namenstruktur)
    * Buttons: Speichern, Löschen (prüfen ob verknüpft, wenn ja: Sicherheitsabfrage mit Auflistung aller Verknüpfungen (Kürzel zu Immo/Kontakt))
    * die Tabellenfelder

- Page Documents
  + Dokumente unter /data/documents ablegen; Hinweis: diverse Dateitypen, auch Bilder möglich
  + Tabelle
    * ID
    * Dokumenttyp (teilweise Mehrfachauswahl nötig: Baupläne, Teilungsbescheid, Grundbuchauszug, Energieausweis, Steuerbescheid, Hausgeldabrechnung, Nebenkostenabrechnung, Wasserabrechnung, Rechnung allgemein, Gemeinstrom, ..., sonstige), sonstige ist default
    * Grundtyp
      - Basis-Dokument nicht buchungs-relevant z.B. für Baupläne, Energieausweis
      - Rechnungen/Zahlungsbelege (buchungsrelevant z.B. Steuerbescheid, Handwerkerrechnung, Wasserabrechung)
    * wenn buchungsrelevant Kostenzuordnung auf: Mieter | Eigentümer | WEG
    * Datum
    * Dateiname (autogenerated, nicht änderbar, Verzeichnis ist fix)
    * Beschreibung
  + Header/Filter
    * Filter für Dokumenttyp und Grundtyp, jeweils mit "all"
    * Suchfeld (sucht in Name + Beschreibung)
  + Übersichtsliste links
    * Dateityp-Icon (evtl wie im Datei-Manager?)
    * die Tabellenfelder, Beschreibung aber gekürzt (kein Umbruch)
	  * Aktions-Spalte (edit-Badge, löschen)
  + Formularbereich rechts
    * Drag&Drop-Bereich für neue Dokumente (Dateiname siehe Namenstruktur)
    * Option für später: Belegerkennung/Auswertung via lokaler KI (Dokumenttyp erkennen, eventuell ein Datum dazu und bei Rechnungen diese in die Buchungsliste einfügen)
    * die Tabellenfelder
    * es wird eine Möglichkeit benötigt, hier auch gleich neue Hausgeldabrechnungen/Nebenkostenabrechnungen zu erstellen
    * Hausgeldabrechnung (Formularbereich oder Subpage oder anders?)
      + für die Positionen müssen Verteilungsschlüssel einstellbar sein (meist Objekt-Anteil in 1/10000 oder gleichmäßige Verteilung auf Eigentümer)
      + Status Erstellt|Versendet; wenn versendet, nicht mehr editierbar!
      + beim Speichern muss ein PDF erstellt + gespeichert werden, Beschreibung autogenerated; Aktualisierung bei erneutem Speichern
      + falls man gleich noch Versand an den/die Eigentümer anbieten möchte, müssen auch gleich noch die relevanten Rechnungen beigelegt werden (Wasserabrechnung, Handwerkerleistungen)
    * Nebenkostenabrechnung (Formularbereich oder Subpage oder anders?)

- Page bankaccounts
  + siehe entsprechende Page in uBuchhalter
  + zusätzliche Kontotypen notwendig: Kautionskonto, Mietenkonto, (WEG-)Rücklagenkonto, (WEG-)Girokonto

- Page Transactions
  + siehe entsprechende Page in uBuchhalter
  + Schnittstelle zu Online-Bankkonten
  + Import von Kontoauszügen
  + Tabelle
    * ID
    * ...
  + Header/Filter
    * Filteroption Objekt und/oder Teileigentum
    * Zeitraum-Filter (Von ... bis ..., aktuelles Jahr + letzte 3 Jahre), Vorlage siehe uBuchhaltung
  + Übersichtsliste links
    * die Tabellenfelder

- Mappings
  + diverse Mappings zumeist auf Immo und/oder Contacs notwendig, überlegen, was sich evtl ableiten lässt. Bsp.:
    * Hauptansicht eines WEG-Gebäudes (Picture) muss verlinkt werden mit dem Gebäude, ist damit indirekt verlinkt mit den Einheiten und den Eigentümern, keine Mehrfachverlinkung nötig
    * Contact kann zu mehreren Gebäuden und Teileinheiten gehören, verlinken auf Teileinheiten bzw. bei Alleineigentum zum Gebäude
    * zu jedem WEG-Gebäude gehören üblicher Weise 2-3 Bankkonten (Girokonto, Rücklagenkonto)
    * Eigentümer haben oft ein Mietenkonto, ist aber kein Muss und es können auch mehrere Konten sein
    * Mieter haben ihr Bankkonto von dem Zahlungen erfolgen und auf welches zurückgezahlt wird (bei Buchungen prüfen, ob Änderungen vorliegen)
    * Mietkautionskonto wird vom Vermieter verwaltet, gehört aber zum Mieter, also auch dem zuordnen
  + jeweils entsprechende DB-Tabelle?
  + eventuell eine Abstraktionsebene, die dann diverse Mappings anbieten kann? Sonst viele einzelne Seiten
  + Mapping Immo.ID <--> Contacts.ID
  + Mapping Immo.ID <--> Pictures.ID
  + Mapping Contacts.ID <--> Pictures.ID
  + Mapping Immo.ID <--> Document.ID
  + Mapping Contacts.ID <--> Document.ID
  + Mapping BancAccounts.ID <--> Immo.ID
  + Mapping BancAccounts.ID <--> Contacts.ID
  + weitere Mappings?

- Page Settings
  + DB-Export als SQL | CSV
  + Tabellen-Export als SQL | CSV
  + Exports nach Personen/Objekten filterbar machen
  + SQL-Konsole (Sicherheitproblematik ignorieren)

## Aufgaben
- Hauptschritte:
  1. Todo perfektionieren (Grobplanung, ähnlich einem Lastenheft)
    - Analisiere die gegebenen Punkte und prüfe, ob Dinge unklar oder widersprüchlich sind.
    - Falls hier in der todo Bezeichner verwendet werden, für die Du bessere (Standard-)Bezeichungen hast, schlage diese vor und ändere das auf Nachfrage auch hier im todo.
    - Gleiches gilt für Groß-/Kleinschreibung. Nutze Standards einheitlich und passe das bei Bedarf hier auch an. Für Datenbank-Tabellen und Spalten verwende PascalCase.
    - Überlege, ob wichtige Punkte fehlen, die für eine Immobilienverwaltung erforderlich sein könnten.
  2. Planungsphase (Feinplanung, ähnlich einem Pflichtenheft)
    - Settings (settings.json, CLAUDE.md) usw. erstellen, Orchestrator-Layout mit Subagents, echte Agents statt Hints (Zuweisung von Aufgaben zu Model+Effort)
    - umfangreiche Unit-Tests (eigener Agent)
    - einen Agenten erstellen, der irgendwie magisch den Code auf mögliche rechtliche Problematiken prüft (Copyright irgendwie prüfbar ohne direkt nach dem Code im Netz zu suchen? Unklar ..., mach Vorschläge! Eventuelle Patent- oder Geschmacksmuster-Probleme prüfen)
    - Erstelle einen Umsetzungs-Plan
    - Alle relevanten Dinge (auch Features usw) in MD-Files dokumentieren. Die MD-Files müssen so gut sein, dass man daraus das Projekt mit ähnlichem Ergebnis theoretisch nochmals neu aufbauen könnte.
    - Gemeinsam nutzbare Teile abstrahieren (Menu, Overlay-Funktionen z.B. für Dialogfenster, Funktionen zur Bilderübersicht/Vorschau/Vollbild, ...)
  3. Umsetzung
    - Agents parallel die in der Planungsphase erstellten Dinge abarbeiten lassen