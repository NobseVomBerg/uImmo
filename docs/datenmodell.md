# Datenmodell

Zwei Arten von Datenbanken:

- **`data/system.db`** – wer sich anmelden darf und was er sehen darf (`uimmo/system.py`).
- **`data/clients/<ID>/immo.db`** – ein Bestand (`uimmo/db/schema.py`).

Namen in PascalCase, Schlüssel `ID` und `<Tabelle>ID`. Geld als INTEGER in Cent (`…Cents`), Datum als Text
`JJJJ-MM-TT`, ein offenes Ende ist `NULL`. Feste Wertelisten stehen in `uimmo/choices.py`.

## Systemdatenbank

| Tabelle | Zweck |
|---|---|
| `Users` | Benutzer: `UserName`, `DisplayName`, `PasswordHash` (scrypt), `IsAdmin`, `IsActive` |
| `Clients` | Bestände (bei einer Hausverwaltung einer je Kunde): `Name`, `Notes`, `IsActive`. Die ID ist der Name des Ordners unter `data/clients/` |
| `UserClients` | Freigabe eines Bestands für einen Benutzer mit `Role` (`read` oder `write`). Nur sie entscheidet, wer die Daten eines Bestands sieht – auch bei Administratoren |
| `Sessions` | Sitzungen: `TokenHash` (SHA-256 des Cookie-Werts), gewählter Bestand, CSRF-Token, gemerkte Filter (`Prefs`), Meldung der letzten Aktion (`Flash`), Ablauf |

## Ein Bestand

```
Properties ─┬─< Properties (Einheiten, ParentID)
            ├─< Ownerships >── Contacts
            ├─< Leases ─┬─< LeaseTenants >── Contacts
            │           └─< LeaseTerms
            ├─< Meters ──< MeterReadings
            └─< PropertyCostKeys >── CostTypes

BankAccounts ──< BankTransactions ──< Bookings >── CostTypes
                       ▲                  └──> Properties, Leases, Contacts
                       │
Documents ──< DocumentLinks (Property | Contact | Lease | Transaction | Settlement)
Pictures  ──< PictureLinks  (Property | Contact | Lease)
BankAccounts ──< BankAccountLinks (Property | Contact)

Settlements ─┬─< SettlementItems >── CostTypes
             ├─< SettlementAdvances >── Leases
             └─< SettlementResults >── Leases, Documents
```

### Objekte, Kontakte, Verträge

| Tabelle | Zweck und wichtige Spalten |
|---|---|
| `Properties` | Ganze Objekte und Einheiten. `OwnershipType`: `Sole` (Alleineigentum), `Condominium` (WEG), `Unit` (Einheit, braucht `ParentID`). `ObjectType` (Gebäude, Wohnung, Garage …), `Abbreviation` (eindeutig, steht in Dateinamen), Anschrift (bei einer Einheit nur, wenn sie von der des Objekts abweicht; leer = wie das Objekt, `properties.address`), `Location` (Lage im Haus), `LandArea`, `LivingArea`, `UsableArea`, `Share` (Miteigentumsanteil der Einheit) und `ShareTotal` (Summe am Objekt). Genau zwei Ebenen. Die Grundstücksfläche einer Einheit wird berechnet, nicht gespeichert |
| `Contacts` | Personen und Firmen mit Rollen `IsOwner`, `IsTenant`, `IsSupplier`; `MatchText` sind Suchbegriffe für Kontoauszug und Beleg, etwa ein früherer Name. Anschrift bei einem Mieter nur, wenn sie von der seiner Einheit abweicht (leer = wie die Einheit, `addresses.shown`) |
| `ContactBankAccounts` | IBANs eines Kontakts. Darüber findet eine Kontobewegung ihren Mieter oder Dienstleister |
| `Ownerships` | Eigentümer eines Objekts oder einer Einheit mit Bruchteil (`ShareNumerator`/`ShareDenominator`), `FromDate` (Kauf) und `ToDate` (Verkauf) |
| `Leases` | Mietvertrag über eine Einheit: `StartDate`, `EndDate`, `DepositCents`, `Reference` (Kennung für die Zuordnung), `PaymentDay`, `IsOwnUse` (der Eigentümer nutzt die Einheit selbst) und dazu `OwnUseKind` (`private` oder `business`, seine eigene Firma). Je Einheit überschneiden sich Verträge nicht. Zieht jemand im Haus um, ist das ein zweiter Vertrag; dass er auf den ersten folgt, wird aus Mietern und Daten erkannt und nicht gespeichert (`tenancies.moves`) |
| `LeaseTenants` | Mieter eines Vertrags, einer ist `IsPrimary` |
| `LeaseTerms` | Miethöhe ab `ValidFrom`: `ColdRentCents`, `OperatingAdvanceCents`, `HeatingAdvanceCents`, `OtherCents`, `Persons`. Eine Mietanpassung ist eine neue Zeile, `DocumentID` das Dokument, aus dem sie stammt, auch das Anschreiben einer eigenen Abrechnung (leer = von Hand oder aus den Zahlungen) |

### Konten und Buchungen

| Tabelle | Zweck und wichtige Spalten |
|---|---|
| `BankAccounts` | Konten des Bestands: `AccountType` (Mietenkonto, Kautionskonto, WEG-Konto, Kasse …), `IBAN`, `OpeningBalanceCents` |
| `Imports` | Ein importierter Auszug: Datei, Format, Zahl neuer und doppelter Zeilen. Ein Import lässt sich zurücknehmen |
| `BankTransactions` | Zeile eines Auszugs, unverändert wie von der Bank: Datum, `AmountCents` (negativ = Ausgang), Gegenseite, IBAN, Verwendungszweck, Referenzen, `DedupKey` (eindeutig), `Status` (`open`, `booked`, `ignored`) |
| `Bookings` | Wofür ein (Teil-)Betrag war: `CostTypeID`, `PropertyID`, `LeaseID`, `NoLease` (1 = eine Zahlung, die sonst zu einem Mietvertrag gehört, und jemand hat gesagt, dass es keinen gibt), `ContactID`, `PeriodFrom`/`PeriodTo` (Leistungszeitraum; leer = Buchungsdatum), `LaborCents` (Arbeitskosten nach § 35a EStG), `VatCents` (enthaltene MwSt, immer positiv), `Source`. Ohne `TransactionID` ist es eine Handbuchung (Kasse) |
| `CostTypes` | Kostenarten: `Kind` (Einnahme, Ausgabe, neutral), `CostGroup`, `IsAllocatable` (umlagefähig), `AllocationKey` und `MeterType` (Standard-Umlageschlüssel), `BetrKVNo`, `Keywords` (Stichwörter für Vorschläge). Eine Mietzahlung wird als Ganzes auf `MIETE` gebucht (seit Schema 3); `KALTMIETE`, `BK_VORAUSZAHLUNG`, `HK_VORAUSZAHLUNG` und `MIETE_SONSTIGE` bleiben für ältere Buchungen und einzeln überwiesene Teile |
| `PropertyCostKeys` | Abweichender Umlageschlüssel einer Kostenart für ein Objekt; bei Kosten, die kein Mieter trägt, der Schlüssel der Jahresübersicht |
| `BookingRules` | Regeln für Vorschläge: Merkmale (`MatchIBAN`, `MatchName`, `MatchPurpose`, `Direction`) und Ziel (Kostenart, Objekt, Mietvertrag, Kontakt), `HitCount` (Bestätigungen seit der letzten Berichtigung; 0: gelernt und widerlegt), `IsLearned` |

Eine Kontobewegung ist `booked`, wenn ihre Buchungen ihren Betrag ergeben. Das prüft `banking.book`.

### Dokumente und Bilder

| Tabelle | Zweck und wichtige Spalten |
|---|---|
| `Documents` | Abgelegte Datei mit `DocumentTypes` (Liste von Codes; ihre Gruppe – Rechnung, Vertrag oder Unterlage – folgt daraus, `choices.document_group`), `CostBearer`, `DocumentDate`, `FileName` (von der App vergeben), `Sha256` (gegen doppeltes Ablegen). Für Rechnungen: `AmountCents`, `InvoiceNumber`, Aussteller, `ContactID`, `CostTypeID`, `PropertyID`, Zeitraum, `LaborCents`, `VatCents`; bei anderen Typen kann dort noch ein alter Wert stehen, gezeigt und verglichen wird deshalb, was `files.as_typed` davon lässt. `Status`: `new`, `read` (gelesen, unbestätigt), `confirmed`. `Reading` ist das Ergebnis der Erkennung als JSON mit Fundstellen. `IsFiledOnly`: soll auf nichts warten – ein Mietvertrag ohne `Leases`, eine Rechnung ohne Zahlung |
| `DocumentTexts` | Der ausgelesene Text, für Suche und erneutes Lesen |
| `DocumentLinks` | Woran ein Dokument hängt: `EntityType` + `EntityID`. `Transaction` (Kontobewegung) und `Booking` (Handbuchung, etwa bar bezahlt) sind seine Zahlungen: beliebig viele je Dokument, beliebig viele Dokumente je Zahlung |
| `Pictures`, `PictureLinks` | Bilder mit `PictureType` (Hauptansicht, Grundriss, Lageplan, sonstige); Vorschauen liegen in `thumbs/` |
| `BankAccountLinks` | Konto ↔ Objekt oder Kontakt |

Ein Bild oder Dokument am Objekt gilt ohne weitere Verknüpfung auch für dessen Einheiten.

### Zähler und Abrechnung

| Tabelle | Zweck und wichtige Spalten |
|---|---|
| `Meters`, `MeterReadings` | Zähler je Einheit mit `MeterType` (Kaltwasser, Warmwasser, Wärme, Strom, Gas) und ihre Stände |
| `Settlements` | Abrechnung für ein ganzes Objekt und einen Zeitraum: `Status` (`draft`, `final`), `AdvanceMode` (`paid` = gebuchte, `agreed` = vereinbarte Vorauszahlungen), `NewAdvanceFrom` (ab wann die neuen Vorauszahlungen gelten; leer = noch nicht entschieden), `Snapshot` (Stand beim Abschluss, auch welche Miethöhen dabei entstanden sind) |
| `SettlementAdvances` | Mietverträge, deren Anschreiben eine neue Vorauszahlung nennt: `OperatingAdvanceCents`, `HeatingAdvanceCents`; leer = wie vorgeschlagen, der Betrag folgt den Kosten |
| `SettlementItems` | Posten: Kostenart, `BookedCents` (aus den Buchungen), `AmountCents` (angesetzt), `IsManual` (von Hand geändert), Schlüssel, `UnitID` bei Direktzuordnung, `LaborCents`, `IsIncluded`. Aus einer Hausgeldabrechnung übernommen: `DocumentID` (das Papier), `SourceTotalCents` (Kosten des Hauses), `SourceKey` (Schlüssel, wie ihn das Papier nennt) |
| `PropertyCostExclusions` | Einheit und Kostenart: Die Einheit nimmt an dieser Kostenart nicht teil |
| `SettlementResults` | Ergebnis je Nutzungszeitraum nach dem Abschluss: Einheit, Mietvertrag (leer = Leerstand), Tage, Kosten, Vorauszahlungen, Saldo, das abgelegte PDF |

### Sonstiges

| Tabelle | Zweck |
|---|---|
| `Settings` | Einstellungen des Bestands als Schlüssel und Wert: Absender, Texte der Abrechnung, Modell-Endpunkt; `lease_dates_ok:<LeaseID>` sind Beginn und Ende eines Mietvertrags, die der Nutzer auf Nachfrage bestätigt hat |
| `ChangeLog` | Wer wann was angelegt, geändert, gebucht oder gelöscht hat. Eine Spur, keine Kopie der Daten |
