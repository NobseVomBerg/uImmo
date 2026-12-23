# uImmo betreiben (Netzwerk, Docker, Mehrbenutzer, HTTPS)

uImmo ist für den Betrieb im eigenen Netz gebaut, nicht fürs offene Internet. Alle Daten liegen in einem
Datenverzeichnis: die Benutzerverwaltung in `system.db`, je Bestand ein Ordner `clients/<ID>/` mit eigener
Datenbank. Beim ersten Aufruf im Browser legt die **Ersteinrichtung** den Administrator und seinen Bestand an;
eine Einstellungsdatei gibt es nicht.

Aufbau und Schutzmaßnahmen des Servers stehen in [docs/architektur.md](docs/architektur.md). Hier steht, was
beim Betrieb zu beachten ist.

## Start ohne Docker

Voraussetzung: Python 3.11 oder neuer.

```
pip install -r requirements.txt
python main.py                 # nur dieser Rechner, Port 8090
python main.py --host 0.0.0.0  # im ganzen LAN
```

Scans und Fotos liest die App nur, wenn das Programm Tesseract mit deutschem Sprachpaket installiert ist
(siehe [Belegerkennung](#belegerkennung)).

## Startparameter und Umgebungsvariablen

| Parameter | Umgebungsvariable | Standard | Bedeutung |
|---|---|---|---|
| `--host` | – | `127.0.0.1` (Image: `0.0.0.0`) | Adresse, auf der der Server lauscht. Für Zugriff aus dem Netz `0.0.0.0`. |
| `--port` | – | `8090` | TCP-Port. |
| `--data DIR` | `UIMMO_DATA` | `./data` (Image: `/data`) | Datenverzeichnis. Der Parameter geht vor. |
| `--demo` | `UIMMO_DEMO=1` (nur Image) | aus | [Demodaten](#demodaten-ausprobieren) anlegen, falls es sie noch nicht gibt. |

Im Image stehen Adresse und Port fest; den Port nach außen legt die Portfreigabe des Containers fest
(`-p 9000:8090`). Das Image setzt zusätzlich `PYTHONUNBUFFERED=1`, damit das Protokoll sofort erscheint.

## Docker (Unraid, Proxmox, NAS)

Das fertige Image baut `.github/workflows/release.yml`, startet es zur Probe und veröffentlicht es an zwei
Orten, mit denselben Tags und demselben Inhalt:

```
nobsevomberg/uimmo:latest            # Docker Hub
ghcr.io/nobsevomberg/uimmo:latest    # GitHub Container Registry
```

Die Beispiele hier und die Vorlage für Unraid nehmen Docker Hub: Die Community Applications von Unraid zeigen
als Download-Zahl die Pulls von dort.

| Tag | Inhalt |
|---|---|
| `:latest` | der jüngste Release (empfohlen) |
| `:0.1.5`, `:0.1` (Beispiel) | ein bestimmter Release bzw. der jüngste dieser Reihe, zum Festhalten einer Version (ab Version 1 auch `:1`) |
| `:edge` | der jüngste Stand von `main`, auch ohne Release |

Ein Versionssprung in `uimmo/version.py` auf `main` ist der Release: Tests, Image, Tag und GitHub-Release
entstehen automatisch. Änderungen ohne neue Version (zum Beispiel an der Dokumentation) bauen nur `:edge`.

```
docker run -d --name uimmo --restart unless-stopped -p 8090:8090 -v uimmo-data:/data nobsevomberg/uimmo:latest
```

- **Daten:** Alles liegt im Container unter `/data`. Ein benanntes Volume (`uimmo-data`) oder ein Ordner des
  Hosts (`-v /pfad/auf/dem/host:/data`) hält die Daten über Neustarts und Aktualisierungen hinweg. Für eine
  Sicherung von außen genügt dieses eine Verzeichnis.
- **Rechte:** Der Container startet als root, übergibt `/data` einmalig dem Benutzer `uimmo` (ID 1000) und
  lässt die App unter diesem Benutzer laufen. Ein Ordner, den Docker als root angelegt hat (Unraid, Proxmox),
  funktioniert deshalb ohne Handarbeit. Mit `--user` gestartet, läuft der Container direkt unter dem genannten
  Benutzer; der Datenordner muss ihm dann schon gehören.
- **Erster Aufruf:** Die Ersteinrichtung erscheint, solange es keinen Benutzer gibt.
- **Zustand:** Der Container meldet sich als „healthy“, sobald die App auf `/healthz` antwortet. Die Adresse
  braucht keine Anmeldung, gibt nur `ok` zurück und erscheint nicht im Protokoll.
- **Scans:** Das Image enthält Tesseract mit deutschem Sprachpaket.
- **HTTPS:** Der Server spricht nur HTTP. Für HTTPS einen Reverse-Proxy davorschalten (siehe
  [Netz, HTTPS und Reverse-Proxy](#netz-https-und-reverse-proxy)).
- **Aktualisieren:** siehe [Aktualisieren](#aktualisieren).

### Unraid

- **Vorlage:** [`unraid-template.xml`](unraid-template.xml) aus dem Projektstamm nach
  `/boot/config/plugins/dockerMan/templates-user/` kopieren (zum Beispiel als `my-uImmo.xml`), dann unter
  **Docker → Add Container** die Vorlage „uImmo“ auswählen. Port (`8090`) und Datenpfad
  (`/mnt/user/appdata/uimmo`) sind vorbelegt; „Demodaten“ steht unter den erweiterten Einstellungen und bleibt
  im normalen Betrieb leer.
- **Von Hand:** **Docker → Add Container**, Repository `nobsevomberg/uimmo:latest`, Port `8090 → 8090`,
  Pfad `/mnt/user/appdata/uimmo → /data`.
- In den Community Applications ist uImmo nicht gelistet; die Suche im Tab **Apps** findet es deshalb nicht.
- Sicherung: `/mnt/user/appdata/uimmo` gehört in die Sicherung der appdata (Container dafür anhalten).

### Proxmox

Docker läuft unter Proxmox üblicherweise in einer VM oder in einem LXC mit Docker. Dort `compose.yaml`
verwenden oder direkt:

```bash
docker run -d --name uimmo --restart unless-stopped \
  -p 8090:8090 -v /opt/uimmo/data:/data \
  nobsevomberg/uimmo:latest
```

Ohne Docker geht es in einem LXC genauso: Python und die Pakete aus `requirements.txt` installieren und uImmo
als Dienst einrichten (siehe [Dauerbetrieb ohne Docker](#dauerbetrieb-ohne-docker)).

### Compose

`compose.yaml` aus dem Projektstamm baut das Image aus dem Quelltext. Mit dem fertigen Image stattdessen:

```yaml
services:
  uimmo:
    image: nobsevomberg/uimmo:latest
    restart: unless-stopped
    ports:
      - "8090:8090"
    volumes:
      - ./data:/data
```

### Selbst bauen (ohne Registry)

Im Projektverzeichnis (`Dockerfile` und `compose.yaml` liegen im Stamm):

```bash
docker compose up -d --build
```

`compose.yaml` bindet `./data` ein. **Container und einen nativ gestarteten Server nie gleichzeitig auf
denselben Daten laufen lassen.**

## Erste Anmeldung

Ohne Benutzer führt jede Adresse zur Ersteinrichtung. Sie legt den Administrator an und dazu seinen Bestand:
ohne weitere Angabe „Eigener Bestand“ für eigene Immobilien, bei einer Hausverwaltung den Bestand ihres ersten Kunden unter
dem eingetragenen Namen. Ein Passwort braucht mindestens 8 Zeichen. Solange die Ersteinrichtung offen ist, kann jeder im Netz sie ausfüllen; sie gehört
deshalb gleich nach dem ersten Start erledigt.

## Benutzer und Bestände

Ein **Bestand** sind die Daten, in denen man arbeitet: `clients/<ID>/immo.db` und daneben die Dokumente und
Bilder. Wer eigene Immobilien verwaltet, hat einen, den eigenen – angelegt von der Ersteinrichtung oder von
einem Administrator ohne Bestand mit einem Klick. Mehrere Bestände braucht nur, wer Immobilien für andere
verwaltet: Eine Hausverwaltung führt je Kunde einen (*Einstellungen → Bestände*). Ein **Benutzer** bekommt je
Bestand das Recht „lesen“ oder „lesen und schreiben“; ohne Freigabe sieht er ihn nicht. Das gilt auch für
**Administratoren**: Sie verwalten Benutzer, Bestände und Freigaben unter *Einstellungen*, die Daten eines
Bestands öffnen sie nur mit Freigabe (die sie sich selbst geben können). Die Ersteinrichtung gibt dem ersten
Administrator den ersten Bestand frei; wer einen Bestand anlegt, bekommt ihn im Formular vorgeschlagen. Ein
Bestand wird nicht gelöscht, nur deaktiviert; sein Ordner bleibt liegen.

## Daten und Sicherung

Im Datenverzeichnis liegen:

- `system.db` – Benutzer, Bestände, Rechte und Sitzungen.
- `clients/<ID>/` – je Bestand: `immo.db`, `documents/`, `pictures/`, `thumbs/` (Vorschaubilder), `imports/`
  (eingelesene Kontoauszüge) und `backups/`.

Sichern und zurückspielen:

- **Je Bestand:** *Einstellungen → Daten → Sicherung als ZIP* liefert eine konsistente Kopie der Datenbank (über
  die Backup-Schnittstelle von SQLite) und alle Dokumente und Bilder.
- **Alles:** das Datenverzeichnis sichern, während der Server steht. Bei laufendem Server die Datenbanken nicht
  einfach kopieren, sondern über die ZIP-Sicherung oder `sqlite3 immo.db ".backup kopie.db"` ziehen.
- **Zurückspielen:** Server anhalten, `immo.db`, `documents/` und `pictures/` des Bestands durch den Inhalt der
  Sicherung ersetzen, Server starten. Eine Rückspiel-Funktion in der Oberfläche gibt es noch nicht.
- Auf ein Datenverzeichnis gehört nur ein Serverprozess.

## Netz, HTTPS und Reverse-Proxy

Der Server spricht HTTP. Ohne HTTPS gehen Passwort, Sitzung und Dokumente unverschlüsselt durchs Netz. Für
Zugriff von außerhalb des eigenen Netzes gehört ein Reverse-Proxy mit HTTPS davor oder ein VPN.

- **HTTPS am Proxy:** Meldet der Proxy `X-Forwarded-Proto: https`, bekommt der Sitzungscookie das Merkmal
  `Secure` (nginx Proxy Manager, Caddy und Traefik tun das von sich aus; bei einem selbst geschriebenen nginx:
  `proxy_set_header X-Forwarded-Proto $scheme;`).
- **Hostname:** Jede Aktion muss von einer Seite der App selbst kommen. Die App vergleicht dafür die Herkunft
  der Anfrage mit dem Namen, unter dem sie angesprochen wurde. Der Proxy muss deshalb `Host` durchreichen oder
  `X-Forwarded-Host` setzen (nginx: `proxy_set_header Host $host;`). Fehlt das, scheitert jedes Formular.
- **Größe von Uploads:** Dokumente, Bilder und Kontoauszüge nimmt die App bis 60 MB je Anfrage an. Ein
  Reverse-Proxy hat oft eine kleinere eigene Grenze (nginx: `client_max_body_size`, Standard 1 MB); sie muss
  mindestens so groß sein wie die größte Datei, die hochgeladen werden soll.
- **Zeitgrenzen:** Der Server schließt eine Verbindung, auf der 120 Sekunden lang nichts gelesen oder gesendet
  wird. Das Lesen einer hochgeladenen Datei dauert höchstens 120 Sekunden, eine Anfrage an ein Modell bis zu
  300 Sekunden; so lange darf der Proxy die Antwort nicht abbrechen (nginx: `proxy_read_timeout`).
- **Anmeldung:** Nach fünf Fehlversuchen in Folge ist ein Benutzername für 30 Sekunden gesperrt; jeder weitere
  Fehlversuch sperrt ihn erneut. Gezählt wird je Benutzername, nicht je Absenderadresse (hinter einem Proxy
  teilen sich ohnehin alle dieselbe, und `X-Forwarded-For` kann jeder Absender frei setzen). Wer einen
  Benutzernamen kennt, kann dessen Anmeldung so blockieren, solange er weiter rät. Eine Viertelstunde ohne
  Versuch oder ein Neustart vergisst die Fehlversuche.
- **Sitzungen** enden zwölf Stunden nach der letzten Anfrage.

Beispiel für nginx:

```nginx
location / {
    proxy_pass http://127.0.0.1:8090;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    client_max_body_size 60m;
    proxy_read_timeout 300s;
}
```

## Dauerbetrieb ohne Docker

**Linux** als `systemd`-Dienst, hier mit dem Programm unter `/opt/uimmo` und den Daten unter `/var/lib/uimmo`
(beides gehört einem eigenen Benutzer `uimmo`):

```ini
[Unit]
Description=uImmo
After=network.target

[Service]
User=uimmo
WorkingDirectory=/opt/uimmo
Environment=UIMMO_DATA=/var/lib/uimmo
ExecStart=/usr/bin/python3 main.py --host 0.0.0.0
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Als `/etc/systemd/system/uimmo.service` ablegen, dann `systemctl enable --now uimmo`.

**Windows:** zum Beispiel über [NSSM](https://nssm.cc/) als Dienst registrieren (`python main.py --host 0.0.0.0`
im Projektordner) und `UIMMO_DATA` im Dienst hinterlegen.

## Belegerkennung

- **PDFs mit Textebene** liest die App immer, höchstens die ersten 30 Seiten.
- **Scans und Fotos** nur mit Tesseract (im Image enthalten). Ohne das Programm bleibt das Dokument
  ungelesen und wird trotzdem abgelegt.
- **Eigener Prozess:** Eine hochgeladene PDF oder ein Bild liest nie der Server selbst, sondern je Datei ein
  kurzlebiger Python-Prozess (derselbe Interpreter, dieselben Pakete, keine zusätzliche Installation). Er hat
  höchstens 120 Sekunden; unter Linux, also auch im Container, gilt zusätzlich eine Speichergrenze von 1 GiB.
  Je Serverprozess wird eine Datei zurzeit gelesen, weitere warten. Ein langer Scan wird so weit gelesen, wie
  die Zeit reicht; am Dokument steht dann, bis zu welcher Seite. Läuft die Zeit ab oder scheitert das Lesen,
  bleibt das Dokument abgelegt und ungelesen, mit einem Hinweis; „Neu lesen“ versucht es noch einmal.
- **Unter Windows** gibt es die Speichergrenze nicht, und ein nach Zeitablauf noch laufendes Tesseract wird
  nicht mit beendet. Dort schützt allein die Zeitgrenze.
- **Modell (optional):** Unter *Einstellungen → Allgemein* Endpunkt und Namen eines Modells eintragen, das über die
  Ollama-Schnittstelle erreichbar ist, zum Beispiel `http://localhost:11434/api/chat`. Ohne Eintrag arbeiten
  nur die festen Regeln. Das Modell wird je Dokument über „Mit Modell lesen“ gefragt; antwortet es nicht, bleibt
  alles, wie es ist.
- **Modell und Container:** Im Container ist `localhost` der Container selbst, nicht der Rechner, auf dem
  Ollama läuft. Als Endpunkt die Adresse des Rechners im Netz eintragen (zum Beispiel
  `http://192.168.1.20:11434/api/chat`); Ollama muss dafür auf dieser Adresse lauschen.

## Demodaten (ausprobieren)

`--demo` bzw. `UIMMO_DEMO=1` im Container legt den Benutzer `demo` und drei Bestände mit erfundenen Daten an,
„Demo Immobilien“, „Demo Familie Sommer“ und „Demo Erbengemeinschaft Vogelsang“:

```
docker run --rm -p 8090:8090 -e UIMMO_DEMO=1 nobsevomberg/uimmo:latest
python main.py --demo
```

- Angelegt wird nur, was fehlt: Gibt es Benutzer und Bestände schon, ändert ein weiterer Start nichts. Andere
  Bestände werden nie angefasst.
- Das Passwort von `demo` steht in `uimmo/demo/__init__.py` und ist damit **öffentlich bekannt**. Auf einer
  frischen Installation ist `demo` zugleich Administrator. Vor echten Daten: das Passwort ändern oder den
  Benutzer löschen – und die Demodaten nie auf einer Instanz anlegen, die von außen erreichbar ist.
- Inhalt: ein Mehrfamilienhaus mit vier Wohnungen und Garage, eine vermietete Eigentumswohnung in einer WEG,
  sieben Mietverträge, zehn Dienstleister, 308 Kontobewegungen aus zwei Jahren, zehn Rechnungen und Bescheide und eine
  Nebenkostenabrechnung als Entwurf.
- „Demo Familie Sommer“ gibt die App sich selbst über ihre Formulare ein: ein Haus mit Laden und Eigennutzung,
  vier Wohnungen in drei WEG mit den Abrechnungen und Wirtschaftsplänen ihrer Hausverwaltungen, 290
  Kontobewegungen, 19 Papiere, vier abgeschlossene Nebenkostenabrechnungen. Ebenso entsteht „Demo
  Erbengemeinschaft Vogelsang“ aus Sonderfällen (Mieter gleichen Namens, Rücklastschrift, Kaution in Raten,
  Zählertausch …). Deshalb dauert der **erste Start mit Demodaten etwa eine Minute**, auf kleinen Rechnern
  länger; so lange antwortet der Server noch nicht. Im Protokoll steht danach, was die Durchläufe getan haben.

## Aktualisieren

Veröffentlichte Stände tragen eine Versionsnummer und stehen als Release auf GitHub (Tag `vX.Y.Z`) und als
Image in der Registry.

1. Sicherung ziehen.
2. Neuen Stand holen: `docker pull nobsevomberg/uimmo:latest` und den Container neu anlegen (Unraid:
   **Docker → Check for Updates**), ohne Docker den Quelltext des Releases.
3. Starten. Ändert sich das Schema, bringt die App die Datenbank eines Bestands beim ersten Öffnen auf den neuen
   Stand.

Eine Datenbank, die von einer neueren Version stammt, wird nicht geöffnet. Ein Zurück auf eine ältere Version
gibt es nach einer Schemaänderung nur über die Sicherung von davor.
