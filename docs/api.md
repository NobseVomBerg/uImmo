# JSON-Schnittstelle (`/api/v1`)

Gedacht für eine spätere App: Daten kompakt anzeigen, Dokumente aufnehmen und ablegen. Die Schnittstelle ist klein
und wächst mit dem Bedarf; verknüpfen und buchen kann sie noch nicht. Code: `uimmo/web/api.py`.

## Anmeldung

Derzeit dieselbe Sitzung wie im Browser: `POST /login` mit `username` und `password` (Formular) setzt den Cookie
`uimmo_session`. `GET /api/v1/session` liefert danach das CSRF-Token; jeder POST muss es im Header
`X-CSRF-Token` tragen. Gerätetoken statt Cookie stehen in `aufgaben.md`.

Der Bestand ist der der Sitzung; wechseln mit `POST /switch-client` (`client=<ID>`).

Fehler kommen als `{"error": "Satz für den Nutzer"}` mit passendem Status (400, 401, 403, 404, 413, 500).

## Endpunkte

| Methode und Adresse | Antwort |
|---|---|
| `GET /api/v1/session` | `version`, `user`, `isAdmin`, `csrfToken`, `clientId`, `clients` (ID, Name, Role) |
| `GET /api/v1/properties` | Objekte und Einheiten in Baumreihenfolge, `Depth` 0 oder 1 |
| `GET /api/v1/contacts?search=` | Kontakte mit `DisplayName` und Rollen; ein Mieter ohne eigene Anschrift mit der seiner Einheit |
| `GET /api/v1/leases` | Mietverträge mit Einheit, Mietern, Beginn, Ende |
| `GET /api/v1/transactions?status=open&account=1` | Kontobewegungen des Zeitraums der Sitzung (höchstens 500) |
| `GET /api/v1/documents?status=read` | Dokumente mit `FileUrl` und `Group`: `bill` (Rechnung oder Zahlungsbeleg), `standing` (Vertrag, eigene Abrechnung) oder `file` (Unterlage). `Group` ersetzt seit 0.5 `BaseType` |
| `POST /api/v1/documents` | Dokument hochladen (multipart, Feld `file`; optional `link_type` und `link_id`). Antwort: `ID`, `isNew`, `document`, `reading` (gelesene Felder mit Fundstellen). Status 201, bei schon vorhandener Datei 200 |
| `GET /file/document?id=1` | Die Datei; `&dl=1` als Download |
| `GET /file/picture?id=1&size=s` | Bild oder Vorschau (`s`, `m`) |

Beträge sind Cent als Ganzzahl (`AmountCents`), Daten `JJJJ-MM-TT`. Bei einem Mietvertrag und bei Unterlagen sind
`AmountCents` und `CostTypeID` leer (`null`): Diese Typen haben keinen Betrag.
