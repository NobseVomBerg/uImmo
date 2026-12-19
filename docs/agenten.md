# Arbeiten mit Agenten

Die `todo.md` wünscht ein Orchestrator-Layout mit eigenen Agenten. Diese Datei beschreibt die Rollen und wie
Aufträge an sie aussehen. Sie ist Dokumentation: Agentendateien unter `.claude/agents/` und Freigaben in
`.claude/settings.json` legt der Owner selbst an, wenn er sie haben will (Claude ändert die eigene
Konfiguration nicht ungefragt).

## Aufteilung

- **Hauptthread** (das stärkste Modell): Anfrage verstehen, Architektur, Entscheidungen, Planung, Review,
  Commits. Alles, was eng zusammenhängt (Datenmodell, Türsteher, Vorschlagslogik), entsteht hier in einem Guss.
- **nanobot mit Sonnet:** sauber abgegrenzte Aufgaben mit festem Plan – Tests schreiben, einen festgelegten
  Umbau ausführen.
- **nanobot mit Haiku:** Nachschlagen und reine Prüfläufe, die berichten statt reparieren.

So entstanden die Tests dieses Projekts: der Hauptthread schrieb Module und Auftrag, nanobot (Sonnet) schrieb
die Tests und meldete, was ihm auffiel; der Hauptthread prüfte die Berichte nach und behob die Befunde.

## Ein Auftrag

Ein Auftrag steht für sich allein, denn der Agent kennt das Gespräch nicht:

1. Ziel in einem Satz, Arbeitsverzeichnis, Python-Version.
2. Welche Dateien zuerst zu lesen sind (absolute Pfade).
3. Welche Dateien entstehen oder sich ändern dürfen – und dass sonst nichts geändert wird.
4. Was genau geprüft oder gebaut werden soll, Fall für Fall.
5. Regeln: Sprache des Codes, erfundene Testdaten, kein Schreiben außerhalb von `tmp_path`, keine Commits.
6. Was bei einem gefundenen Fehler geschieht (Test stehen lassen, als erwarteten Fehler markieren, melden).
7. Der Befehl zum Abschluss und was im Bericht stehen soll.

Lange Aufträge stehen in einer Datei, und nanobot bekommt den Satz „Lies den Auftrag in <Datei> und führe ihn
aus“. Anführungszeichen im Auftragstext brechen sonst den Aufruf in der Konsole.

## Rollen

### scout (Haiku, nur lesen)

Beantwortet eng umrissene Fragen zum Repository und ändert nichts. Wo was liegt: `docs/architektur.md`,
`docs/datenmodell.md`, `uimmo/web/http.py` (Routen und Türsteher), `uimmo/web/pages_*.py`, `uimmo/db/schema.py`.
Prüfläufe: `python -m pytest -q` und `python -m uimmo.demo --data <neuer leerer Ordner>`. Antwortet mit
Fundstelle (`Datei:Zeile`), der letzten Zeile eines Prüflaufs im Wortlaut und dem, was offen blieb.

### implementer (Sonnet)

Setzt einen vollständig festgelegten Plan um. Steht der Plan nicht im Auftrag, gibt er die Aufgabe zurück. Hält
sich an die Dateiliste; passt der Plan nicht zum Code, hält er an und meldet die Abweichung. Regeln aus
`CLAUDE.md`: Geld über `money.py`, HTML über `html.tag`, SQL parametrisiert, Aktionen als POST. Keine Commits.
Prüft seine Arbeit mit den betroffenen Tests und, bei Vorschlägen oder Erkennung, mit der Demo-Auswertung.

### tester (Sonnet)

Schreibt Tests unter `tests/` und ändert nichts unter `uimmo/`. Fixtures in `tests/conftest.py` und
`tests/web_client.py`. Jede Testfunktion hat einen einzeiligen englischen Docstring. Zeigt ein Test einen Fehler
der App, bleibt er stehen (`pytest.mark.xfail(strict=True, reason=…)`) und wird mit Eingabe, Erwartung und
Ergebnis gemeldet; der Test wird nie an den Fehler angepasst.

### license-reviewer (urteilsstarkes Modell, nur lesen)

Die `todo.md` wünscht einen Agenten, der „irgendwie magisch“ rechtliche Probleme findet. Ehrlich prüfbar ist:

1. Lizenzen der Abhängigkeiten in `requirements*.txt` und der Pakete, die sie mitziehen.
2. Übernommene Dateien: Hinweise auf fremde Herkunft, Quelle, Lizenz der Quelle. Bausteine aus uBuchhaltung
   (veröffentlicht unter AGPL) und uEinkommensteuer gehören demselben Owner und sind trotzdem zu nennen.
3. Marken- und Produktnamen Dritter, echte Namen und echte Bankverbindungen in Oberfläche, PDF und Demodaten.
4. Mitgelieferte Schriften, Bilder und Symbole.

Nicht aus dem Code prüfbar: ob eine Lösung ein Patent oder ein eingetragenes Design verletzt, und ob ein
Abschnitt einer fremden, nicht genannten Quelle gleicht. Dazu nennt der Bericht nur, wo eine Recherche oder ein
Anwalt ansetzen müsste. Der Bericht ist Grundlage einer Entscheidung des Owners, keine Rechtsauskunft.
