English: [README.md](README.md)

# KoalaSift

[![Lizenz: AGPL-3.0-or-later](https://img.shields.io/badge/license-AGPL--3.0--or--later-blue.svg)](LICENSE)

*Selbst gehostetes Aufräum-Werkzeug für große Fotosammlungen: kaputte Bilder, Dubletten und Überflüssiges finden und sicher aufräumen. Läuft lokal in Docker, ohne Cloud-Dienste.*

**Version 0.11.0 – Beta.** Änderungen stehen in [CHANGELOG.md](CHANGELOG.md) (englisch).

![Kaputtes Bild neben der heilen Kopie](docs/screenshots/compare.png)

KoalaSift arbeitet mit **jedem Bilderordner**: auf einem Linux-Server, einem NAS (Synology, Unraid, …), unter Windows oder macOS, auch auf NTFS-/exFAT-Laufwerken. Ein optionaler Modus räumt das Datenverzeichnis einer Nextcloud direkt auf.

**Es wird nie direkt gelöscht.** Aussortierte Bilder wandern in einen Aufräum-Ordner in ihrer Quelle, `_KoalaSift-Cleanup/<Datum>/<ursprünglicher Pfad>`, und lassen sich jederzeit wiederherstellen. Erst *Endgültig löschen* leert ihn.

## Inhalt

- [Funktionen](#funktionen)
- [Schnellstart](#schnellstart)
- [Docker Compose](#docker-compose)
- [Erste Schritte](#erste-schritte)
- [Konfiguration](#konfiguration)
- [Bilderordner und Laufwerke](#bilderordner-und-laufwerke)
- [Nextcloud](#nextcloud)
- [Videos](#videos)
- [Einsortieren](#einsortieren)
- [Inhaltssuche](#inhaltssuche)
- [Was wird analysiert?](#was-wird-analysiert)
- [Lernende Erkennung, Schlagworte und Ähnliche](#lernende-erkennung-schlagworte-und-ähnliche)
- [Handy und Tablet](#handy-und-tablet)
- [Sensible Bilder](#sensible-bilder)
- [Karte](#karte)
- [Home Assistant (MQTT)](#home-assistant-mqtt)
- [Hilfe, Diagnose und Datenschutz](#hilfe-diagnose-und-datenschutz)
- [Optionale KI-Funktionen](#optionale-ki-funktionen)
- [Sicherheit](#sicherheit)
- [Update, Sicherung, Deinstallation](#update-sicherung-deinstallation)
- [Häufige Fragen](#häufige-fragen)
- [Lizenz](#lizenz)

Ausführliche Anleitung (NAS, Docker Desktop, Laufwerke, Reverse Proxy, alle Einstellungen): [docs/install.de.md](docs/install.de.md). Begriffe der Oberfläche: [docs/glossary.md](docs/glossary.md).

## Funktionen

- **Ordner:** Ordner per Häkchen für den Scan auswählen, mit der Rolle **Original** oder **Sicherung** versehen oder als **Ausgeschlossen** markieren. Mehrere **Quellen** gleichzeitig (Bilderordner, externe Laufwerke, eine Nextcloud).
- **Scan nur auf Knopfdruck**, inkrementell: pausieren, abbrechen und fortsetzen (auch nach einem Neustart). Pro Bild: SHA-256, Wahrnehmungs-Hashes, EXIF, Integrität, Schärfe, JPEG-Qualität.
- **Kaputte Bilder** in zwei Stufen: *kaputt* (abgeschnitten, Null-Bytes, Dekodierfehler, typische Abbruchmuster wie ein grauer Block) und **Verdächtig** (nur optisch auffällig). **Ersetzen** durch eine heile Kopie nur mit Beleg: Der intakte Bildteil wird Kachel für Kachel verglichen; Name oder Datum allein reichen nie.
- **Dubletten:** exakte und ähnliche Kopien, auch quellenübergreifend. KoalaSift schlägt das **Beste Bild** vor (intakt › Auflösung › Kamera-EXIF › Ordner mit Rolle Original › ältestes Datum). Massenregeln mit Vorschau.
- **Vorschläge:** Memes, Screenshots, Grüße/Sticker, Fotos von Dokumenten, schlechte Qualität und ein eigener WhatsApp-Bereich – auf Grundlage einer lokalen KI-Einstufung plus Dateiname, EXIF, Schärfe und Helligkeit. Jeder Vorschlag nennt seine Gründe.
- **Personen** (optional): lokale Gesichtserkennung auf der CPU, auch in Videos; Personen benennen, zusammenführen und als wichtig markieren, damit ihre Bilder überall geschützt sind. Zwei Gesichtsmodelle zur Wahl (Einstellungen → Personen): OpenCV YuNet + SFace (freie Lizenz, Standard) oder InsightFace (genauer, nur nicht-kommerziell).
- **Durchklicken:** Bild für Bild mit der Tastatur (`K` = **Bleibt**, `Entf` = **Wird entfernt**). Ein Filmstreifen fasst **Serien** zusammen (kurz nacheinander aufgenommen): „Bestes behalten, Rest entfernen“.
- **Videos:** eigene Seite mit Filtern (sehr kurz, Bildschirmaufnahmen, WhatsApp-Clips, Dubletten); Abspielen im Browser, behalten oder aussortieren wie Fotos. Siehe [Videos](#videos).
- **Einsortieren:** Ereignisse aus Datum und GPS, Vorschläge für Bilder ohne Datum, virtuelle Alben und eine Ordnerstruktur nach Vorlage, mit Vorschau und Rückgängig. Siehe [Einsortieren](#einsortieren).
- **Suche, Karte, Home Assistant:** Inhaltssuche (*Strand*, *Hund im Schnee*), sensible Bilder (Ausweise, Bankkarten, Dokumente) als Vorschläge, eine optionale Karte, MQTT-Sensoren für Home Assistant, eine Diagnose-Seite und eine nächtliche Sicherung der eigenen Daten. Siehe [Inhaltssuche](#inhaltssuche) und die folgenden Abschnitte.
- **Sammelkorb:** Alle Entscheidungen werden erst gesammelt und nur auf Knopfdruck ausgeführt.
- Seite **Aufräumen:** alles im Aufräum-Ordner mit Herkunft, Grund, Zeit und Größe; **Wiederherstellen** oder **Endgültig löschen** (doppelte Bestätigung).
- **Sicherheit:** **Probelauf** als Standard, **Rückgängig** pro Aktion und Stapel, **Protokoll** (JSON/CSV), Hinweis auf ein Backup vor der ersten echten Änderung, Verschieben erhält Eigentümer, Rechte und Änderungszeit. Live Photos: Die passende `.MOV`/`.MP4` wandert immer mit.
- Oberfläche auf Englisch und Deutsch, umschaltbar auf der Anmeldeseite und in den Einstellungen. Dunkle Oberfläche im Stil von Foto-Apps, mit Zeitleiste, auch für das Handy.

| Übersicht | Ordner | Dubletten | Aufräumen |
|---|---|---|---|
| ![Übersicht](docs/screenshots/overview.png) | ![Ordner](docs/screenshots/folder.png) | ![Dubletten](docs/screenshots/duplicates.png) | ![Aufräumen](docs/screenshots/cleanup.png) |

*Die Screenshots zeigen synthetische Testbilder, keine echten Fotos.*

## Schnellstart

Du brauchst Docker (Linux: Docker Engine; Windows/macOS: [Docker Desktop](https://www.docker.com/products/docker-desktop/)). Ein Container genügt:

```bash
docker run -d --name koalasift -p 8765:8765 \
  -e PUID=1000 -e PGID=1000 \
  -v /path/to/your/photos:/photos \
  -v ./koalasift-data:/data \
  ghcr.io/szillm/koalasift:latest
```

- `/path/to/your/photos` ist dein Bilderordner, in `./koalasift-data` legt KoalaSift Index, Vorschaubilder und Einstellungen ab. Ältere Docker-Versionen kennen keine relativen Pfade: dann `$PWD/koalasift-data` verwenden.
- `PUID`/`PGID`: Benutzer und Gruppe, unter denen KoalaSift läuft und denen neue und verschobene Dateien gehören (unter Linux zeigt `id` deine Werte).
- `-p 8765:8765` macht KoalaSift im Netz erreichbar. Nur für diesen Rechner: `-p 127.0.0.1:8765:8765`. Niemals ins Internet freigeben (siehe [Sicherheit](#sicherheit)).

Danach `http://<IP>:8765` öffnen und mit den [ersten Schritten](#erste-schritte) weitermachen.

Das Image gibt es für `linux/amd64` und `linux/arm64`. Wer bewusst aktualisieren will, nimmt statt `latest` eine feste Version wie `ghcr.io/szillm/koalasift:0.11.0`.

## Docker Compose

```bash
mkdir koalasift && cd koalasift
curl -fsSLO https://raw.githubusercontent.com/szillm/koalasift/main/compose.yaml
curl -fsSL  https://raw.githubusercontent.com/szillm/koalasift/main/.env.example -o .env
nano .env            # mindestens KS_LIBRARY_HOST_PATH, PUID/PGID, ggf. KS_BIND_IP
docker compose up -d
```

Die wichtigsten Werte in der `.env`:

```ini
KS_LIBRARY_HOST_PATH=/path/to/your/photos   # wird als /photos eingebunden
PUID=1000
PGID=1000
KS_BIND_IP=127.0.0.1    # nur dieser Rechner; Heimnetz: Adresse des Rechners, z. B. 192.168.1.10
KS_PORT=8765
```

`compose.yaml` startet einen Container mit Web-App und Scan-Worker. Ein vollständiges Beispiel, das auch für sich allein funktioniert:

```yaml
services:
  koalasift:
    image: ghcr.io/szillm/koalasift:latest
    env_file: .env
    restart: unless-stopped
    init: true
    volumes:
      # :ro anhängen für einen schreibgeschützten Bilderordner
      - ${KS_LIBRARY_HOST_PATH:?set KS_LIBRARY_HOST_PATH in .env}:/photos
      - ${KS_DATA_HOST_PATH:-./data}:/data
    ports:
      - "${KS_BIND_IP:-127.0.0.1}:${KS_PORT:-8765}:8765"
    mem_limit: ${KS_MEM:-4g}
    stop_grace_period: 30s
```

Weitere Compose-Dateien im Repository:

| Datei | Zweck |
|---|---|
| `compose.yaml` | Standard: ein Container (`koalasift`) |
| `compose.split.yaml` | Fortgeschritten: zwei Container, Web-App (`app`) und ein eigener Scan-Worker (`worker`), der die Bilder nur liest, jeweils mit eigenen Grenzen für Speicher und CPU |
| `compose.drives.yaml` / `compose.split.drives.yaml` | Linux: externe Laufwerke unter `/mnt` und `/media`, auch später eingesteckte |
| `compose.build.yaml` / `compose.split.build.yaml` | Image aus dem Quellcode bauen statt es zu laden |

Kombiniert werden sie mit `COMPOSE_FILE` in der `.env`, z. B. `COMPOSE_FILE=compose.yaml:compose.drives.yaml` (Windows: `;` statt `:`).

**Windows und macOS mit Docker Desktop:** Quellcode von der [Release-Seite](https://github.com/szillm/koalasift/releases) laden, an einen festen Ort entpacken und `start-koalasift.bat` (Windows) bzw. `start-koalasift.command` (macOS) doppelklicken. Beim ersten Start legt das Skript die `.env` an und öffnet sie, damit du deinen Bilderordner einträgst. Beenden mit `stop-koalasift.bat` / `stop-koalasift.command`. Details, NAS-Systeme (Synology, Unraid) und mehr: [docs/install.de.md](docs/install.de.md).

## Erste Schritte

<img src="docs/screenshots/wizard.png" alt="Der Einrichtungsassistent schlägt den eingebundenen Bilderordner als erste Quelle vor" width="640">

1. **Ersteinrichtung:** `http://<IP>:8765` öffnen und Benutzer und Passwort anlegen (mindestens 10 Zeichen). Gespeichert wird nur ein argon2-Hash. Solange es keinen Benutzer gibt, kann jeder, der KoalaSift erreicht, diese Seite öffnen – richte ihn deshalb gleich nach dem ersten Start ein.
2. **Einrichtungsassistent:** Er erklärt den Ablauf und schlägt `/photos` (deinen eingebundenen Bilderordner) als erste **Quelle** vor. Wähle die Rolle (**Original** für die Hauptsammlung, **Sicherung** für Kopien) und ob KoalaSift dort schreiben darf. Außerdem erklärt er den **Probelauf**.
3. **Ordner → Ordner einlesen:** listet den Ordnerbaum schnell auf (noch ohne Bildanalyse).
4. **Ordner auswählen** per Häkchen und den **Scan** starten. Die Übersicht zeigt Fortschritt und geschätzte Dauer.
5. **Kaputte Bilder**, **Dubletten** und **Vorschläge** prüfen oder **Durchklicken**. Die Entscheidungen landen im **Sammelkorb**; beim Ausführen wandern die Bilder in den Aufräum-Ordner.
6. Der **Probelauf** ist eingeschaltet: Jede Aktion zeigt nur, was passieren würde. Schalte ihn in den **Einstellungen** aus, wenn du so weit bist; vor der ersten echten Änderung fragt KoalaSift nach einem Backup.
7. Auf der Seite **Aufräumen** kannst du Bilder **Wiederherstellen** oder **Endgültig löschen**, wenn du sicher bist.

Nichts läuft automatisch: KoalaSift scannt und ändert Dateien nur, wenn du es startest.

## Konfiguration

Einstellungen sind Umgebungsvariablen (`-e` bei `docker run`, `.env` bei Compose). Feineinstellungen wie Probelauf, parallele Worker und Schwellen liegen in der Oberfläche unter **Einstellungen**.

| Variable | Bedeutung |
|---|---|
| `PUID`, `PGID` | Benutzer- und Gruppen-ID, unter der KoalaSift läuft; Eigentümer neuer und verschobener Dateien in Ordner-Quellen (wie bei linuxserver.io-Images). Leer: Eigentümer des Bilderordners |
| `TZ` | Zeitzone, z. B. `Europe/Berlin` |
| `KS_DEFAULT_LANGUAGE` | `en` oder `de`. Ohne: Browsersprache, sonst Englisch. Jeder Benutzer kann auf der Anmeldeseite und in den Einstellungen zwischen EN und DE wechseln |
| `KS_ALLOWED_ROOTS` | Pfade im Container, unter denen Quellen angelegt werden dürfen, durch Komma getrennt. Der Bilderordner (`/photos`) ist immer erlaubt, Systemordner nie |
| `KS_MODE` | `all` (Standard: Web-App und Worker in einem Container), `app` oder `worker` (für `compose.split.yaml`) |
| `KS_TRUSTED_PROXIES` | IPs von Reverse-Proxys, deren `X-Forwarded-*`-Headern vertraut wird (leer: aus) |
| `KS_SESSION_HOURS` | Dauer einer Anmeldung in Stunden (Standard 168 = 7 Tage) |
| `KS_LIBRARY_HOST_PATH`, `KS_DATA_HOST_PATH` | Compose: Bilderordner und Datenordner auf dem Rechner (Datenordner standardmäßig `./data`) |
| `KS_BIND_IP`, `KS_PORT` | Compose: Adresse und Port der Oberfläche (Standard `127.0.0.1:8765`) |
| `KS_MEM` | Compose: Speichergrenze (Standard `4g`); `compose.split.yaml`: `KS_APP_MEM`, `KS_APP_CPUS`, `KS_WORKER_MEM`, `KS_WORKER_CPUS` |
| `KS_OCC_TEMPLATE`, `KS_OCC_SSH_*` | Nur für [Nextcloud](#nextcloud)-Quellen |

Alle Variablen, auch selten gebrauchte: [docs/install.de.md#alle-einstellungen](docs/install.de.md#alle-einstellungen).

## Bilderordner und Laufwerke

- **Der erste Ordner** ist der, den du als `/photos` einbindest. Weitere Ordner und Laufwerke kommen in der Oberfläche dazu: **Ordner → Quellen → Quelle hinzufügen** (Name, Ordner-Browser, Typ *Ordner* oder *Nextcloud*, Standardrolle, Schreibrecht). Sie müssen unter einem Bereich aus `KS_ALLOWED_ROOTS` liegen, also vorher in den Container eingebunden werden, z. B. `-v /path/to/archive:/archive -e KS_ALLOWED_ROOTS=/photos,/archive`.
- **Externe USB-Laufwerke (Linux):** `compose.drives.yaml` dazunehmen. Es bindet `/mnt` und `/media` des Rechners mit `rslave` ein, sodass auch nach dem Start eingesteckte Laufwerke sichtbar werden.
- **NAS:** Synology `/volume1/photo`, Unraid `/mnt/user/Photos` – siehe [docs/install.de.md](docs/install.de.md#nas-systeme).
- **Schreibgeschützt:** mit `:ro` einbinden und das Schreibrecht der Quelle ausschalten. KoalaSift analysiert sie dann nur.
- **Offline:** Ist ein Laufwerk abgesteckt, erscheint seine Quelle als **Offline**. Index und Entscheidungen bleiben, Aktionen sind gesperrt, Scans überspringen sie. Kommt es zurück – auch unter einem anderen Pfad –, erkennt KoalaSift es an der kleinen Datei `.koalasift-id` (beschreibbare Ordner-Quellen) oder an der Kennung des Dateisystems.
- **Modus „Archiv bewahren“:** Pro Quelle wählst du **Aufräumen** (aussortierte Bilder wandern in den Aufräum-Ordner) oder **Archiv bewahren**. In einem Archiv wird nie etwas verschoben, entfernt oder gelöscht – passend für ein Rohbild-Archiv oder eine externe Festplatte. Dubletten, kaputte und schwache Bilder werden nur als **Nicht übernehmen** vermerkt; erlaubt ist allein das Ersetzen eines kaputten Bildes durch eine geprüfte heile Kopie (das Original kommt in den versteckten Ordner `.koalasift/replaced` derselben Quelle, rückgängig machbar). Dort entsteht kein Aufräum-Ordner und keine `.koalasift-id`; `.koalasift/` nur, wenn du ersetzt. Neue Installationen haben diesen Modus im Einrichtungsassistenten vorausgewählt; bestehende Quellen bleiben bei **Aufräumen**. Er ist die Grundlage der *Auswahl-Bibliothek*.
- **Auswahl-Bibliothek:** ein eigener Ordner (auch auf einem anderen Laufwerk) bekommt **echte, geprüfte Kopien** der lohnenden Bilder aus den Archiv-Quellen, in neuer Ordnerstruktur (z. B. `{year}/{date} {event}`, `{person}/…`; Namen tauglich für NTFS/exFAT und Fernseher, ` - ` statt ` · `). Dubletten, kaputte Bilder, als *Nicht übernehmen* markierte und sichere Vorschläge (Memes, Screenshots) bleiben draußen; unsichere Vorschläge stehen zur Bestätigung in einer Liste. Eine **Vorschau** zeigt Anzahl, Größe, freien Platz und die Struktur, bevor etwas geschrieben wird. Ein erneuter Abgleich ergänzt nur Neues (per Prüfsumme, auch aus weiteren Quellen), überschreibt nie in der Bibliothek geänderte Kopien und holt dort gelöschte nicht zurück (**Fehlende wiederherstellen** mit Liste vorher). Wird ein Original später ersetzt, wird die unveränderte Kopie aktualisiert, die alte wandert in den Aufräum-Ordner der Bibliothek. Videos, Live-Photo-Videos und `.xmp`/`.aae` werden mitkopiert; in die Quellen wird nie geschrieben.
- **Video-Dubletten:** Neben identischen Dateien (gleiche Prüfsumme) findet KoalaSift *inhaltsgleiche* Videos – neu kodierte, verkleinerte, gedrehte oder mit Balken versehene Kopien mit anderem Datum und Namen (typisch WhatsApp-Weiterleitungen) – über Fingerabdrücke aus Einzelbildern bei 10/30/50/70/90 % der Laufzeit. Ein Vergleich nebeneinander zeigt Ordner, Name, Datum, Dauer, Auflösung, Codec und Bitrate mit abspielbaren Vorschauen; vorgeschlagen wird die höchste Auflösung/Bitrate, bei Gleichstand das älteste.
- **Aufräum-Ordner:** Standard: jede Quelle hat ihren eigenen `_KoalaSift-Cleanup` auf demselben Laufwerk, Aussortieren ist also ein schnelles Umbenennen. Unter *Einstellungen → Speicherorte* (und pro Quelle abweichend) geht stattdessen ein fester Ordner innerhalb `KS_ALLOWED_ROOTS`, z. B. ein zentraler Sammelordner mit einem Unterordner pro Quelle. Liegt er auf einem anderen Laufwerk, wird kopiert, per Prüfsumme geprüft und erst dann das Original entfernt. Er darf nicht in einer Quelle, einer Bibliothek, einem Album-Exportziel oder dem Datenordner liegen. Beim Wechsel ziehen vorhandene Inhalte wahlweise mit um (Vorschau vorher). Optional leert KoalaSift die Aufräum-Ordner nach N Tagen (Standard: aus; nie im Probelauf, nur selbst verschobene Bilder). Achtung bei fremden Laufwerken: mit zentralem Ordner bleiben aussortierte Bilder auf dem Server.
- **Ersetzte Originale:** Beim Ersetzen (beide Modi) kommt das kaputte Original in den versteckten Ordner `.koalasift/replaced/<Datum>/<Nummer>/<Pfad>` an der Wurzel derselben Quelle – auf demselben Laufwerk per Hardlink, sonst Kopie mit Prüfsumme –, dann ersetzt die geprüfte heile Kopie die Datei in einem Schritt. Eine externe Festplatte nimmt ihre Originale beim Abziehen mit; im Datenordner landet nie ein Original. Pro Quelle lässt sich ein eigener Ordner wählen. *Aufräumen → Ersetzte Originale* zeigt sie pro Quelle (nicht verbundene Laufwerke markiert) mit Zurückholen, Endgültig löschen und Aufbewahrungsdauer. `.koalasift/` wird nie gescannt. Schreibgeschützte Quellen können nicht ersetzen. In Nextcloud ist `.koalasift` sichtbar, wenn versteckte Dateien eingeblendet sind.
- **Quelle entfernen:** *Nur ausblenden* (Markierungen und Entscheidungen bleiben gespeichert) oder *Alle Daten dieser Quelle aus KoalaSift löschen*: Index, Vorschaubilder, Gesichter und nur dort vorkommende Personen, Schlagworte, Entscheidungen, Aktionsverlauf und Journal-Zeilen, Album- und Bibliotheksverknüpfungen (exportierte Kopien bleiben). Vorher eine Zusammenfassung; geht auch für abgezogene Laufwerke; die Dateien auf der Quelle werden nie angefasst. Ältere nächtliche Sicherungen und externe Sicherungen des Servers enthalten die Daten, bis sie ablaufen.

## Nextcloud

Nur nötig, wenn du das **Datenverzeichnis einer Nextcloud direkt** aufräumen willst (den Ordner mit `<benutzer>/files/…`). Für normale Ordner, die Nextcloud nicht verwaltet, nimmst du den normalen Typ Ordner.

1. Das Nextcloud-Datenverzeichnis einbinden, z. B. `-v /mnt/ncdata:/photos` (oder `KS_LIBRARY_HOST_PATH=/mnt/ncdata`).
2. Eine Quelle vom Typ **Nextcloud** anlegen und den Nextcloud-Benutzer wählen (eine Quelle pro Benutzer). Der Aufräum-Ordner ist dann `<benutzer>/files/_KoalaSift-Cleanup`.
3. Neue Ordner und Ersatzkopien bekommen den Eigentümer der Nextcloud-Dateien (normalerweise `www-data`, 33:0). Dafür muss der Container als root starten (Standard – kein `user:` setzen); danach gibt KoalaSift root ab und behält nur das Recht, Eigentümer zu setzen.
4. Nextcloud bemerkt Änderungen in seinem Datenverzeichnis erst nach einem Datei-Scan. Die Seite **Aufräumen** zeigt den passenden `occ files:scan`-Befehl zum Kopieren (Vorlage: `KS_OCC_TEMPLATE`, Standard für Nextcloud AIO mit dem Container `nextcloud-aio-nextcloud`). Optional führt KoalaSift ihn per SSH aus (`KS_OCC_SSH_ENABLED`, `KS_OCC_SSH_TARGET`).

Beim Verschieben auf Dateiebene vergibt Nextcloud neue Datei-IDs: Freigaben, Tags und Kommentare verschobener Dateien gehen verloren. Ohne Nextcloud-Quelle erscheint nichts davon. Details: [docs/install.de.md#nextcloud](docs/install.de.md#nextcloud).

## Videos

KoalaSift liest Videos zusammen mit den Fotos ein: `.mp4 .mov .m4v .3gp .avi .mkv .webm .mts`. Eine `.MOV`/`.MP4` neben einem Bild mit demselben Namen ist der Videoteil eines Live Photos und bleibt bei ihrem Bild; sie ist kein eigenes Video.

Pro Video speichert der Scan Länge, Auflösung (Drehung berücksichtigt), Bildrate, Codec, Aufnahmedatum (aus den Video-Tags, sonst aus Namen wie `VID-20240101-WA0001`), SHA-256, ein Vorschaubild und die Bild-Hashes von fünf Einzelbildern (bei 10, 30, 50, 70 und 90 %). Nur die SHA-256 liest die ganze Datei; sonst werden nur wenige Bilder dekodiert. Ein Video, das sich nicht lesen lässt oder am Anfang oder Ende Dekodierfehler hat, gilt als kaputt.

- **Dubletten:** exakte Kopien (gleiche SHA-256) und ähnliche (die fünf Einzelbilder sehen gleich aus und die Länge stimmt auf 3 %, mindestens 1 s, überein), z. B. eine über einen Messenger neu komprimierte Kopie. Beste Kopie ist die mit höherer Auflösung und Bitrate, dann der Original-Ordner, dann das älteste Datum.
- **Vorschläge:** sehr kurze Videos (unter 3 s), Bildschirmaufnahmen (am Namen oder am Handy-Bildschirmformat ohne Kameradaten) und weitergeleitete WhatsApp-Clips bekommen eigene Gründe; KI-Klassifizierung und Gesichtserkennung nutzen das Vorschaubild.
- **Seite Videos:** Raster mit Länge, Filter, Abspielen in der großen Ansicht. Aussortieren, Sammelkorb, Rückgängig, Zurückholen und Endgültig löschen funktionieren wie bei Fotos.

Dafür enthält das Image FFmpeg; auf dem Host muss nichts installiert werden. Der Browser spielt die Originaldatei ab; die meisten Browser können H.264/H.265 in MP4 und MOV, bei anderen Formaten ist eventuell nur das Vorschaubild zu sehen.

## Einsortieren

Der zweite Teil des Ablaufs, nach dem Aufräumen: **Ereignisse**, **Alben** und **Ordnerstruktur** in der Navigation.

- **Ereignisse:** KoalaSift fasst die datierten Bilder der ausgewählten Ordner zu Ereignissen zusammen. Ein neues Ereignis beginnt nach einer Lücke von 4 Stunden oder einem Sprung von mehr als 50 km zwischen GPS-Positionen; Gruppen mit weniger als 3 Bildern sind keine Ereignisse (alle drei Werte unter **Einstellungen** änderbar). Jedes Ereignis zeigt ein Titelbild, den Zeitraum, den Ort (mit der optionalen Städteliste unten), die erkannten Personen und eine Szene wie *Strand* oder *Hochzeit* (mit dem optionalen CLIP-Modell). Ereignisse lassen sich umbenennen; der Name bleibt beim erneuten Bilden erhalten.
- **Vorgeschlagene Bilder:** Bilder **ohne Datum** (z. B. per WhatsApp verschickt) werden einem Ereignis mit Sicherheit und Gründen vorgeschlagen: Datum im Dateinamen, nahezu gleiche Kopie eines Bildes des Ereignisses, sehr ähnliches Bild, gleiche Personen. Bestätigen oder ablehnen; KoalaSift merkt sich beides.
- **Alben:** virtuelle Sammlungen; nichts wird verschoben oder kopiert. Aus einem Ereignis oder aus einer Auswahl anlegen (Knopf **Zum Album** in Ordneransichten), Bilder hinzufügen und herausnehmen. Ein Export nach Nextcloud/Immich ist geplant.
- **Ordnerstruktur:** Bilder von Ereignissen nach einer **Vorlage** wie `{year}/{date} {event}` unterhalb eines **Basisordners** einsortieren. Die Vorschau zeigt jede Verschiebung und jede übersprungene Datei (Kopien in Sicherungsordnern, bereits einsortierte Dateien, Namenskonflikte); nichts wird überschrieben. Ausführen verschiebt die Dateien als ein Stapel, der sich im Protokoll rückgängig machen lässt. Ein Probelauf zeigt nur den Plan.

**Ortsnamen** (optional): Für Orte die GeoNames-Städteliste *cities15000* (ca. 3 MB, CC BY 4.0) mit dem Knopf auf der Seite Ereignisse laden. Sie liegt in `/data/models/geonames` und lässt sich unter **Einstellungen → Modelle & Speicher** wieder löschen. Ohne sie haben Ereignisse keine Ortsnamen; alles andere funktioniert.

## Inhaltssuche

Das Suchfeld oben sucht nach dem **Inhalt** von Bildern und Videos: *Strand*, *Hund im Schnee*, *Geburtstagskuchen* – auf Deutsch oder Englisch (eine eingebaute Wortliste übersetzt für das Modell). Die Treffer sind nach Ähnlichkeit sortiert, lassen sich filtern (Fotos/Videos, Jahr, Quelle, nur übernommene) und in Alben ziehen. Dafür wird das optionale CLIP-Modell genutzt (siehe [Optionale KI-Funktionen](#optionale-ki-funktionen)); die Bildwerte berechnet der Worker nach jedem Scan, die Suche selbst läuft auf deinem Server. Nach **Dateinamen** sucht man von derselben Seite aus mit **Stattdessen nach Dateinamen suchen**.

## Was wird analysiert?

KoalaSift besteht aus einzelnen Analysen; **Einstellungen → Analyse** schaltet jede ein oder aus – für alle Quellen oder, markiert mit *weicht ab*, nur für eine Quelle:

| Analyse | Findet | Modell | ca. pro 1.000 Bilder |
|---|---|---|---|
| Grundlage (immer an) | Dateiliste, Prüfsumme, EXIF/Datum, Vorschaubilder | – | 4 min |
| Exakte Dubletten | bitgleiche Kopien | – | im Grund-Durchgang |
| Ähnliche Bilder und Serien | verkleinerte/neu gespeicherte Kopien, Serien | – | Sekunden |
| Kaputte Bilder | abgeschnittene/beschädigte Dateien, Ersatzsuche | – | Sekunden |
| Fehlaufnahmen | unscharf, zu dunkel, zu hell | – | Sekunden |
| Schrottbilder | Memes, Screenshots, Dokumente | braucht Inhaltssuche | Sekunden |
| Sensible Inhalte | Ausweise, Bankunterlagen … | braucht OCR + Inhaltssuche | Sekunden |
| Texterkennung (OCR) | Text nur in verdächtigen Bildern | – (Tesseract im Image) | 1 min |
| Gesichter und Personen | Gesichter, zu Personen gruppiert | OpenCV ca. 40 MB (InsightFace ca. 180 MB) | 6–7 min |
| Inhaltssuche und Schlagworte | Suche nach Begriffen, Ähnliche finden, Schlagworte, bestes Bild | CLIP ca. 150 MB | 2–3 min |
| Orte | Ortsnamen für Ereignisse, offline | GeoNames ca. 3 MB | Sekunden |
| Datumsprüfung | fehlende oder unplausible Daten | – | im Grund-Durchgang |
| Video-Analyse | doppelte Videos, Suche in Videos | braucht Inhaltssuche | ca. 40 min pro 1.000 Videos |

Die Zeiten sind Richtwerte für einen kleinen Heimserver ohne GPU; nach einem Lauf zeigt KoalaSift die gemessene Rate. Abhängigkeiten werden automatisch berücksichtigt (*Sensible Inhalte* einschalten schaltet OCR und Inhaltssuche mit ein; die Inhaltssuche ausschalten schaltet aus, was sie braucht). Eine ausgeschaltete Analyse läuft weder beim Scan noch nachts, ihre Bereiche sind ausgegraut, mit dem Knopf **In den Einstellungen aktivieren**. Beim Ausschalten fragt KoalaSift, ob die Ergebnisse **behalten** (Standard, nur ausgeblendet) oder **gelöscht** werden (mit Bestätigung; Personen, Namen, Markierungen und Alben bleiben immer). Beim Einschalten bietet KoalaSift an, die Analyse für die Bilder im Index **nachzuholen** – nur diese Analyse, nur was fehlt. Vor jedem manuellen Scan zeigt ein Dialog die Analysen dieses Laufs mit Stand, geschätzter Dauer und Speicherbedarf; die Auswahl dort gilt für diesen Scan (oder wird als Standard gespeichert), der nächtliche Scan nutzt die Einstellungen. Neue Installationen starten mit der Voreinstellung **Empfohlen** (alles außer der Video-Analyse); ein Update lässt jede bisher gelaufene Analyse an und berechnet nichts neu. Übersicht und Statistik zeigen jede Analyse mit an/aus, Stand und letzter Ausführung.

## Lernende Erkennung, Schlagworte und Ähnliche

**So lernt die Erkennung:** Jede Antwort zu einem Vorschlag wird als Beispiel gespeichert – „ist ein Meme“ (Wird entfernt) ebenso wie „ist es nicht“ (Bleibt, **Kein(e) …** oder Taste `N`). Ein Bleibt in der Vorschlagsliste zählt als schwaches Nein. Die Beispiele hängen an der Prüfsumme des Bildes und überstehen Umbenennen, Verschieben und ein Zurücksetzen des Index. Für jede Kategorie (Memes, Screenshots, Dokumente, Fehlaufnahmen, sensible Bilder) trainiert der Worker ein kleines Zusatzmodell (logistische Regression) auf dem CLIP-Bildvektor und den bisherigen Merkmalen (Kamera-EXIF, Format, Seitenverhältnis, Schärfe, Helligkeit, Gesichter, Einstufung des Grundmodells): automatisch nach je 20 neuen Antworten und mit **Jetzt lernen** (Einstellungen → Lernende Erkennung). Aktiv wird ein Modell erst ab 30 Beispielen mit mindestens 5 je Seite; bis dahin entscheidet die bisherige Erkennung allein, danach werden beide gemischt (75 % gelerntes Modell). Die angezeigte Trefferquote wird auf Beispielen gemessen, die das Modell beim Training nicht gesehen hat. **Zurücksetzen** löscht Beispiele und Modell einer Kategorie. Der Reiter **Unsichere Fälle** unter Vorschläge zeigt die Bilder zuerst, bei denen die Erkennung am unsichersten ist – dort bringt jede Antwort (`J`/`N`) am meisten. Verschoben wird dadurch nichts; es ändern sich nur die Vorschläge.

**Ähnliche finden** (Taste `M` in der Großansicht, Knopf in Sichten, Alben, Suche und Ordnern): die ähnlichsten Bilder nach dem CLIP-Vektor, mit einem Regler für die Ähnlichkeit. Mehrere ausgewählte Bilder suchen nach ihrem gemeinsamen Mittelwert („mehr von dieser Art“). Die Treffer lassen sich in Alben ziehen (auf dem Handy: **Zu Album hinzufügen…**) oder gesammelt in den Sammelkorb legen.

**Schlagworte:** Jedes Bild wird mit einer Begriffsliste von rund 330 Wörtern (Deutsch/Englisch: Strand, Berge, Schnee, Hund, Traktor, Hochzeit …) verglichen; die besten 3–5 werden gespeichert. Sie stehen in der Detailansicht (einzeln entfernbar), gelten in Suche und Filtern und ergänzen die Namensvorschläge für Alben („Lissabon – Strand, Mai 2023“). Eigene Begriffe unter Einstellungen → Automatische Schlagworte (`Mähdrescher = combine harvester`).

**Bestes Bild:** In Serien und bei ähnlichen Dubletten markiert ★ das beste Bild mit kurzer Begründung („schärfer, besser belichtet“). Bewertet werden Schärfe, Belichtung, Auflösung und ein Ästhetikwert aus dem CLIP-Vektor (Vergleich mit Beschreibungen wie „ein scharfes, gut belichtetes Foto“) – ohne zusätzliches Modell.

**Videos durchsuchen** (Suche → **Videos durchsuchbar machen**): Der Worker berechnet mit niedriger Priorität alle 3 s (einstellbar 2–5 s) einen Bildvektor; die Suche findet dann auch Stellen in Videos, ein Klick springt dorthin. Der Auftrag lässt sich pausieren und abbrechen.

**Mehrsprachigkeit:** Deutsche Suchbegriffe übersetzt eine eingebaute Wortliste (inklusive aller Schlagworte) für das englische CLIP-Modell. Ein mehrsprachiges CLIP-Modell wäre mehrere Hundert MB groß und bringt für einzelne Begriffe kaum mehr; es wird deshalb nicht angeboten.

## Handy und Tablet

Die Oberfläche passt sich an: auf dem Handy (ab 360 px) eine **untere Leiste** mit Sichten, Aufräumen, Alben, Eingang und Menü, ein kompakter Kopf (Modus und Probelauf bleiben sichtbar), Tabellen als Karten, Seitenleisten als **Bottom-Sheet**, Tippflächen von mindestens 44 px, kleinere Vorschaubilder und begrenztes Vorladen. Die Wisch-Ansicht ist beim Sichten der Standard. Unter **Einstellungen → Ansicht auf diesem Gerät** lässt sich *Automatisch / Mobil / Desktop* wählen und für Tablets *Wischen* oder *Raster* (pro Gerät gemerkt).

## Sensible Bilder

Eine Kategorie unter **Vorschläge**: Fotos von **Ausweisen und Pässen**, **Bank- und Kreditkarten**, **Briefen, Rechnungen und Dokumenten**, **Rezepten** sowie **Bildschirmfotos mit Passwörtern oder Codes**. CLIP findet Kandidaten; das Image enthält **Tesseract-OCR**, das sie auf Stichwörter und geprüfte Nummern untersucht (IBAN-Prüfziffer, Kartennummern mit gültiger Prüfziffer, maschinenlesbare Zone von Pässen). Stufen **sicher** und **verdächtig**, Schwellwerte einstellbar. Der erkannte **Text wird nie gespeichert, protokolliert oder angezeigt** – nur die Kategorie und die Zahl der Treffer.

Aktionen: **In geschützten Ordner verschieben** (Ordner frei wählbar; nur in Quellen im Modus *Aufräumen*, mit Journal und Rückgängig; der Probelauf zeigt nur den Plan), **Als sensibel markieren** (in *Bewahren & Sortieren*-Quellen die einzige Aktion), **Ist nicht sensibel**. Markierte Bilder bleiben beim Album-Export und in der Auswahl-Bibliothek außen vor, solange du es nicht erlaubst; die Export-Vorschau nennt die Anzahl.

## Karte

**Standardmäßig aus.** Beim ersten Einschalten erscheint dieser Hinweis: *„Die Kartenbilder werden aus dem Internet geladen (Anbieter: …). Dabei werden deine IP-Adresse und der angezeigte Kartenausschnitt übertragen. Deine Fotos und ihre Standorte verlassen den Server nicht.“* Die Karte ist erst nach deiner Bestätigung aktiv und jederzeit abschaltbar.

- Kartenbilder kommen von **OpenStreetMap** (nach dessen Nutzungsregeln: eigener User-Agent, mindestens 7 Tage zwischengespeichert in `data/cache/tiles`, Grenze 200 MB) oder von einer **eigenen Kachel-Adresse** (`https://…/{z}/{x}/{y}.png`). Der KoalaSift-Server lädt sie – der Anbieter sieht den Server, nicht deinen Browser –, und ein Punkt in der Kartenecke leuchtet, solange Kartendaten aus dem Internet geladen werden.
- Leaflet ist Teil von KoalaSift (kein Skript von außen). Positionen werden gebündelt; ein Klick zeigt Bild und Ort (offline mit der GeoNames-Städteliste). **Bereich auswählen** oder **Sichtbaren Ausschnitt wählen** öffnet die Bilder darin im Durchklick-Modus oder zieht sie in ein Album. Filter wie überall: Fotos/Videos, Jahr, Quelle, nur übernommene.

## Home Assistant (MQTT)

Optional, **standardmäßig aus** (Einstellungen → MQTT / Home Assistant): Broker, Port, Benutzer, Passwort (verschlüsselt gespeichert), Topic-Präfix (Standard `koalasift`), TLS, **Verbindung testen**. Mit Home-Assistant-Discovery erscheint KoalaSift als Gerät mit den Sensoren (englische Namen) *New in inbox*, *To review*, *Last scan*, *Last scan result*, *Scan running*, *Installed version*, *Available version*, *Last backup* und *Last KoalaSift data backup*. Der Zustand wird bei Änderungen und mindestens alle 10 Minuten gesendet (`<präfix>/state`, retained); nach jedem Scan folgt ein Ereignis auf `<präfix>/event`. Bildinhalte, Dateinamen oder Pfade werden nie gesendet.

Beispiel-Automation (Benachrichtigung nach dem nächtlichen Scan, wenn es Neues gibt):

```yaml
automation:
  - alias: "KoalaSift: neue Bilder nach dem nächtlichen Scan"
    triggers:
      - trigger: mqtt
        topic: koalasift/event
    conditions:
      - condition: template
        value_template: "{{ trigger.payload_json.kind == 'scan_done' and trigger.payload_json.new > 0 }}"
    actions:
      - action: notify.mobile_app_mein_handy
        data:
          title: "KoalaSift"
          message: "{{ trigger.payload_json.new }} neue Bilder im Eingang"
```

## Hilfe, Diagnose und Datenschutz

- **Tour beim ersten Start** (überspringbar; erneut unter **So funktioniert's**), **`?`** zeigt die Tastenkürzel der aktuellen Seite.
- **So funktioniert's:** was KoalaSift macht, der Ablauf *Einlesen → Sichten → Sammelkorb → Ausführen*, was die Datenbank speichert und was nie passiert, Modi und Probelauf, Rückgängig und Journal, die lokalen Modelle sowie eine **Datenschutz-Liste aller Verbindungen zu anderen Rechnern** mit Schalter und Zustand (Versionshinweis, Karte, WebDAV, MQTT, Sicherungsdienst, Modell-Downloads per Knopf – sonst nichts, keine Telemetrie).
- **Diagnose:** Lese-/Schreibrechte und freier Platz je Quelle und Ziel (mit PUID/PGID-Hinweis), Zustand von App und Worker, Modelle, Datenbankprüfung (`integrity_check`), Alter des letzten Scans und der letzten Sicherung, externe Verbindungen, **Diagnosetext kopieren** (anonym: keine Passwörter, Pfade oder Namen).
- **Index-Pflege:** Außerhalb von KoalaSift verschobene Dateien (gleiche Prüfsumme, neuer Pfad) erkennt der nächste Scan – der Eintrag zieht samt Entscheidungen um, statt doppelt zu erscheinen; Einträge eines verschwundenen Ordners gelten nicht mehr als vorhanden. **Statistik → Index-Pflege** findet Einträge, deren Datei fehlt („Bereinigen“ markiert sie als fehlend, gelöscht wird nichts). **Einstellungen → Index zurücksetzen** leert den Index nach einer Sicherung; wählbar ist, was erhalten bleibt (Entscheidungen, Alben, Personen); Journal, Quellen und Einstellungen bleiben immer. Ein Scan startet nicht von selbst.

## Optionale KI-Funktionen

Die Modelle sind **nicht** im Image enthalten. Sie werden bei der ersten Nutzung (Knopf auf der jeweiligen Seite) nach `/data/models` geladen und lassen sich unter **Einstellungen → Modelle & Speicher** wieder löschen. Alles andere funktioniert ohne sie.

| Funktion | Modell | Größe | Lizenz |
|---|---|---|---|
| Vorschläge, Inhaltssuche, sensible Bilder | CLIP ViT-B/32 (OpenAI), quantisierter ONNX-Export von Xenova | ca. 150 MB | MIT ([Model Card](https://huggingface.co/Xenova/clip-vit-base-patch32)) |
| Personen (Standard) | OpenCV Zoo YuNet + SFace (`face_detection_yunet_2023mar.onnx`, `face_recognition_sface_2021dec.onnx`) | ca. 39 MB | MIT / Apache-2.0 ([OpenCV Zoo](https://github.com/opencv/opencv_zoo)) |
| Personen (Alternative) | InsightFace *buffalo_l* (`det_10g.onnx`, `w600k_r50.onnx`) | ca. 280 MB Download, ca. 180 MB auf der Platte | **Nur nicht-kommerzielle Forschungszwecke** |
| Ortsnamen von Ereignissen | GeoNames *cities15000* (Städteliste, kein Modell) | ca. 3 MB Download | CC BY 4.0 ([GeoNames](https://www.geonames.org/)) |

Die Textprüfung sensibler Bilder nutzt **Tesseract-OCR** (Apache-2.0, mit deutschen und englischen Sprachdaten), das im Image enthalten ist.

Die gesamte Analyse läuft lokal auf der CPU; keine Bilder verlassen deinen Rechner.

## Sicherheit

**KoalaSift ist für den eigenen Rechner bzw. das lokale Netz gedacht. Niemals ins Internet freigeben.** Wer angemeldet ist, kann Fotos verschieben, ersetzen und endgültig löschen.

- Nur im LAN nutzen, oder von außen über ein VPN (z. B. WireGuard) bzw. einen Reverse Proxy mit Zugriffsbeschränkung (z. B. Traefik mit IP-Freigabeliste, oder Authentik). Die IP des Proxys in `KS_TRUSTED_PROXIES` eintragen.
- Anmeldung mit argon2-Passwort-Hash und signiertem Sitzungs-Cookie (HttpOnly, SameSite=Strict, über HTTPS zusätzlich Secure); nach 10 Fehlversuchen pro IP (30 insgesamt) innerhalb von 5 Minuten ist die Anmeldung für den Rest der 5 Minuten gesperrt.
- Der Container startet nur als root, um den Datenordner vorzubereiten, und wechselt dann zu `PUID`/`PGID`. Die Web-App behält nur die Datei-Rechte `CHOWN`, `FOWNER` und `DAC_OVERRIDE` (nötig für Quellen mit verschiedenen Eigentümern, z. B. Nextcloud oder eine USB-Platte), der Scan-Worker nur `DAC_OVERRIDE`. Eine Schreibsperre im Code erlaubt Änderungen nur in beschreibbaren Quellen, in ausgewählten und gescannten Ordnern und im Aufräum-Ordner; nie über Symlinks.
- Es werden keine Schriften oder Skripte von externen Servern geladen.

## Update, Sicherung, Deinstallation

**Update:**

```bash
# docker run: Image laden, dann Container entfernen und mit demselben Befehl wie vorher neu anlegen
docker pull ghcr.io/szillm/koalasift:latest
docker rm -f koalasift
# Compose:
docker compose pull && docker compose up -d
```

**Sicherung:** `data/state` enthält Entscheidungen, Quellen, Anmeldung und das Aktionsprotokoll – bitte sichern. `index`, `thumbs`, `previews`, `models` und `cache` lassen sich neu erzeugen.

**Eigene nächtliche Sicherung:** KoalaSift sichert seine eigenen Daten jede Nacht um **03:15** (vor dem automatischen Scan; standardmäßig an, Diagnose → Sicherung der KoalaSift-Daten): beide Datenbanken über die Online-Sicherung von SQLite, die Einstellungen und das Journal, als `koalasift-backup-<datum>-<zeit>.tar.gz`. Gespeicherte Passwörter bleiben darin verschlüsselt; der Schlüssel (`data/state/secret.key`) gehört nicht dazu – wer auf einem anderen Rechner wiederherstellen will, sichert ihn mit der normalen Datensicherung. Keine Vorschaubilder oder Caches. Aufbewahrt werden 7 tägliche und 4 wöchentliche Sicherungen; gelöscht werden nur eigene Dateien. Standardordner ist `data/backups` – besser auf einen Ordner zeigen lassen, der selbst gesichert wird, z. B. mit `compose.backup.yaml`:

```bash
# .env
COMPOSE_FILE=compose.yaml:compose.backup.yaml      # Split-Aufbau: compose.split.yaml:compose.split.backup.yaml
KS_BACKUP_HOST_PATH=/pfad/zu/backups/koalasift      # muss existieren und für PUID/PGID beschreibbar sein
```

**Wiederherstellen:** Diagnose → Sicherung wählen → Vorschau (Datum, Einträge, Alben, Personen) → Bestätigungswort eingeben → KoalaSift sichert zuerst den aktuellen Stand (`…-pre-restore`), stellt wieder her und startet neu. Auf der Kommandozeile (danach die Container neu starten):

```bash
docker compose exec koalasift python -m koalasift.selfbackup list
docker compose exec koalasift python -m koalasift.selfbackup restore koalasift-backup-20270101-031500.tar.gz --yes
docker compose restart
```

**Passwort vergessen:**

```bash
docker exec -it koalasift python -m koalasift.auth reset-password     # docker run
docker compose exec koalasift python -m koalasift.auth reset-password # Compose (Split: app)
```

`remove-user` statt `reset-password` löscht den Benutzer; dann erscheint wieder die Einrichtungsseite.

**Deinstallation:** Zuerst die Aufräum-Ordner leeren (**Aufräumen → Endgültig löschen**) oder zurückholen, was du behalten willst – sie bleiben sonst in deinen Bilderordnern. Dann Container (`docker rm -f koalasift` bzw. `docker compose down`), Image (`docker rmi ghcr.io/szillm/koalasift:latest`) und Datenordner entfernen. KoalaSift legt nichts außerhalb seines Datenordners und deiner Quellen an.

**Umstieg von einer Version mit `_Aufräumen`:** Ältere Versionen nannten den Aufräum-Ordner `_Aufräumen`. Er wird weiter erkannt und benutzt. Zum Umbenennen überall (samt aller gespeicherten Pfade) zeigt `docker exec -it koalasift python -m koalasift.cleanup_migrate` den Plan; mit `--apply` wird umbenannt (während kein Scan läuft).

## Häufige Fragen

**Ein Ordner fehlt im Ordnerbaum.** Meist fehlen Rechte, z. B. bei Ordnern, die aus einem Backup als root wiederhergestellt wurden. KoalaSift zeigt auf der Übersicht und der Ordner-Seite eine Warnung mit Pfad, Besitzer, Rechten und Grund, dazu einen `chown`-Befehl zum Kopieren. Führe ihn auf dem Rechner aus und wiederhole **Ordner einlesen**. KoalaSift ändert Rechte nie selbst.

**Der Scan ist langsam.** Der erste Scan liest jedes Bild vollständig (Hashes, Integrität). Er läuft im Hintergrund, lässt sich pausieren und fortsetzen, und spätere Scans sehen sich nur neue oder geänderte Dateien an. Die Schätzung auf der Übersicht beruht auf dem Tempo des letzten Scans. Parallele Worker und eine Lesegrenze stehen in den **Einstellungen**.

**Warum passiert nichts, wenn ich Bilder aussortiere?** Der **Probelauf** ist standardmäßig an. Schalte ihn in den **Einstellungen** aus.

**Wohin kommen aussortierte Bilder?** Nach `_KoalaSift-Cleanup/<Datum>/<ursprünglicher Pfad>` oben in ihrer Quelle. Gelöscht wird erst mit **Endgültig löschen**.

**Wie hole ich ein Bild zurück?** Auf der Seite **Aufräumen** (**Wiederherstellen**) oder mit **Rückgängig** im **Protokoll**. Du kannst die Datei auch von Hand zurückschieben.

**Werden Dubletten quellenübergreifend gefunden?** Ja. Dubletten und Ersatz für kaputte Bilder werden über alle Quellen gefunden; der Filter oben schränkt jede Ansicht auf eine Quelle ein.

**Was ist mit Live Photos?** Eine `.MOV`/`.MP4` mit demselben Namen wie das Bild wandert immer mit.

**Welche Formate werden unterstützt?** Bilder: JPEG, PNG, HEIC/HEIF, WebP und GIF. Videos: MP4, MOV, M4V, 3GP, AVI, MKV, WebM und MTS (siehe [Videos](#videos)).

**Kann ich mehrere Instanzen betreiben?** Ja: je ein Ordner (oder eine env-Datei) mit eigenem `COMPOSE_PROJECT_NAME`, `KS_PORT` und `KS_DATA_HOST_PATH`.

## Lizenz

KoalaSift ist freie Software unter der **GNU Affero General Public License v3.0 oder später**
(AGPL-3.0-or-later), siehe [LICENSE](LICENSE) und [NOTICE](NOTICE). Einfach gesagt:

- Du darfst KoalaSift kostenlos nutzen, privat und kommerziell, den Code ansehen, ändern und
  weitergeben.
- Wer KoalaSift oder eine veränderte Fassung weitergibt oder eine veränderte Fassung anderen über
  ein Netzwerk zur Verfügung stellt (z. B. als gehosteten Dienst), muss ihnen den vollständigen
  Quellcode unter derselben Lizenz zugänglich machen. Jede Seite verlinkt den Quellcode
  („Quellcode“ in der Seitenleiste und unter **Einstellungen → Über KoalaSift**); eine veränderte
  Fassung setzt `KS_SOURCE_URL` auf ihren eigenen Quellcode.
- Es gibt keine Gewährleistung.

**Kommerzielle Lizenz:** Wenn die AGPL nicht zu deinem Einsatz passt (z. B. KoalaSift als Teil
eines geschlossenen Produkts), gibt es auf Anfrage eine kommerzielle Lizenz – per Issue oder über
das GitHub-Profil von [@szillm](https://github.com/szillm).

**Modell-Lizenzen:** Die KI-Modelle sind weder im Repository noch im Image enthalten und werden
erst geladen, wenn du sie startest. CLIP ViT-B/32 steht unter MIT, das Standard-Gesichtsmodell
(OpenCV YuNet + SFace) unter MIT / Apache-2.0. Die alternativen InsightFace-Modelle *buffalo_l* sind
**nur für nicht-kommerzielle Forschungszwecke** lizenziert (der InsightFace-Code selbst ist MIT). Für
eine private Fotosammlung passt das; wer KoalaSift kommerziell einsetzt, bleibt beim
Standard-Gesichtsmodell oder braucht eine Lizenz von InsightFace. Alle Komponenten von
Drittanbietern und ihre Lizenzen stehen in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Marken

„Koala“, „KoalaSift“ und das Koala-Logo sind Marken von szillm und fallen **nicht** unter die AGPL.
Das unveränderte offizielle KoalaSift darf weitergegeben werden; Forks verwenden einen eigenen
Namen und ein eigenes Logo. Details: [TRADEMARKS.md](TRADEMARKS.md).

## Mitmachen

Fehlermeldungen, Ideen und Pull Requests sind willkommen – siehe [CONTRIBUTING.md](CONTRIBUTING.md)
und den [Verhaltenskodex](CODE_OF_CONDUCT.md) (beide englisch). Für Pull Requests ist einmalig die
Zustimmung zur [Beitragsvereinbarung (CLA)](CLA.md) nötig: Du behältst das Urheberrecht an deinem
Beitrag und erlaubst dem Maintainer, ihn unter der AGPL und unter anderen Lizenzen zu verbreiten.
Sicherheitslücken: siehe [SECURITY.md](SECURITY.md).
