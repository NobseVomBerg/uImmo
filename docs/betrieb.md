# Betrieb

## Lokal

```
pip install -r requirements.txt
python main.py                 # nur dieser Rechner, Port 8090
python main.py --host 0.0.0.0  # im ganzen LAN
```

Python 3.11 oder neuer. Alle Daten liegen im Datenverzeichnis (`./data`, `--data DIR` oder `UIMMO_DATA`).

## Container

Das fertige Image liegt in der GitHub Container Registry: `ghcr.io/nobsevomberg/uimmo`.

```
docker run -d --name uimmo --restart unless-stopped -p 8090:8090 -v uimmo-data:/data ghcr.io/nobsevomberg/uimmo:latest
```

| Tag | Inhalt |
|---|---|
| `:latest` | der jüngste Release |
| `:0.1.4`, `:0.1` | ein bestimmter Release bzw. der jüngste dieser Reihe (ab Version 1 auch `:1`) |
| `:edge` | der jüngste Stand von `main`, auch ohne Release |

- **Daten:** alles liegt im Container unter `/data`. Ein benanntes Volume (`uimmo-data`) oder ein Ordner des
  Hosts (`-v /pfad/auf/dem/host:/data`) hält sie über Neustarts und Aktualisierungen hinweg.
- **Rechte:** Der Container startet als root, übergibt `/data` einmalig dem Benutzer `uimmo` (ID 1000) und
  lässt die App unter diesem Benutzer laufen. Ein Ordner, den Docker als root angelegt hat (Unraid, Proxmox),
  funktioniert deshalb ohne Handarbeit.
- **Demo:** `-e UIMMO_DEMO=1` legt beim ersten Start den Demo-Benutzer und die erfundenen Demodaten an.
- **Zustand:** Der Container meldet sich als „healthy“, sobald die App auf `/healthz` antwortet.
- **Scans:** Das Image enthält Tesseract mit deutschem Sprachpaket, damit auch Scans und Fotos gelesen werden.
- **Aktualisieren:** `docker pull ghcr.io/nobsevomberg/uimmo:latest`, Container neu anlegen. Vorher sichern.

Selbst bauen statt ziehen: `docker compose up -d --build` (`compose.yaml`, Datenverzeichnis `./data`). Container
und einen nativ gestarteten Server nie gleichzeitig auf denselben Daten laufen lassen.

## Erste Anmeldung

Ohne Benutzer führt jede Adresse zur Ersteinrichtung: Administrator und erster Kunde. Mit `--demo` entsteht
stattdessen der Benutzer `demo` mit dem Kunden „Demo Immobilien“ (Passwort in `uimmo/demo/__init__.py`). Vor
echten Daten: das Demo-Passwort ändern oder den Benutzer löschen.

## Benutzer und Kunden

Ein **Kunde** ist ein Mandant mit eigenem Bestand: `data/clients/<ID>/immo.db` und daneben seine Dokumente und
Bilder. Ein **Benutzer** bekommt je Kunde das Recht „lesen“ oder „lesen und schreiben“. Administratoren sehen
alle Kunden und verwalten Benutzer und Kunden unter *Einstellungen*. Ein Kunde wird nicht gelöscht, nur
deaktiviert; sein Ordner bleibt liegen.

## Sicherung

- **Je Kunde:** *Einstellungen → Daten → Sicherung als ZIP* liefert eine konsistente Kopie der Datenbank (über
  die Backup-Schnittstelle von SQLite) und alle Dokumente und Bilder.
- **Alles:** das Datenverzeichnis sichern, während der Server steht. Bei laufendem Server die Datenbanken nicht
  einfach kopieren, sondern über die ZIP-Sicherung oder `sqlite3 immo.db ".backup kopie.db"` ziehen.
- **Zurückspielen:** Server anhalten, `immo.db`, `documents/` und `pictures/` des Kunden durch den Inhalt der
  Sicherung ersetzen, Server starten. Eine Rückspiel-Funktion in der Oberfläche gibt es noch nicht.

## Netz und Sicherheit

uImmo ist für das eigene Netz gebaut. Der Server spricht HTTP. Für Zugriff von außen gehört ein Reverse Proxy
mit HTTPS davor oder ein VPN; hinter einem Proxy, der `X-Forwarded-Proto: https` setzt, bekommt der
Sitzungscookie das Merkmal `Secure`. Sitzungen enden zwölf Stunden nach der letzten Anfrage.

## Belegerkennung mit Modell

Unter *Einstellungen → Kunde* Endpunkt und Namen eines Modells eintragen, das über die Ollama-Schnittstelle
erreichbar ist, zum Beispiel `http://localhost:11434/api/chat`. Ohne Eintrag arbeiten nur die festen Regeln.
Das Modell wird je Beleg über „Mit Modell lesen“ gefragt; antwortet es nicht, bleibt alles, wie es ist.

## Aktualisieren

Veröffentlichte Stände tragen eine Versionsnummer und stehen als Release auf GitHub (Tag `vX.Y.Z`). Neuen
Stand holen, Server neu starten. Ändert sich das Schema, bringt die App die Datenbank eines Kunden beim
ersten Öffnen auf den neuen Stand. Eine Datenbank, die von einer neueren Version stammt, wird nicht geöffnet.
Vor einer Aktualisierung eine Sicherung ziehen.
