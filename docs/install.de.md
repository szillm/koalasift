English: [install.md](install.md)

# KoalaSift – Anleitung für Installation und Betrieb

Diese Anleitung behandelt die Details. Die Kurzfassung steht in der [README](../README.de.md). Begriffe der Oberfläche: [Glossar](glossary.md).

- [Voraussetzungen und Ressourcen](#voraussetzungen-und-ressourcen)
- [Variante 1: docker run](#variante-1-docker-run)
- [Variante 2: Docker Compose](#variante-2-docker-compose)
- [Variante 3: Docker Desktop (Windows, macOS)](#variante-3-docker-desktop-windows-macos)
- [NAS-Systeme](#nas-systeme)
- [Fortgeschritten: zwei Container](#fortgeschritten-zwei-container)
- [Image selbst bauen](#image-selbst-bauen)
- [Ersteinrichtung](#ersteinrichtung)
- [Quellen: Ordner und Laufwerke](#quellen-ordner-und-laufwerke)
- [Einsortieren](#einsortieren)
- [Der Aufräum-Ordner](#der-aufräum-ordner)
- [Nextcloud](#nextcloud)
- [KI-Modelle](#ki-modelle)
- [Netz, Reverse Proxy und Sicherheit](#netz-reverse-proxy-und-sicherheit)
- [Alle Einstellungen](#alle-einstellungen)
- [Update](#update)
- [Sicherung](#sicherung)
- [Passwort zurücksetzen](#passwort-zurücksetzen)
- [Umstieg von `_Aufräumen`](#umstieg-von-_aufräumen)
- [Deinstallation](#deinstallation)
- [Fehlersuche](#fehlersuche)
- [Komponenten von Drittanbietern](#komponenten-von-drittanbietern)

## Voraussetzungen und Ressourcen

- Docker: unter Linux Docker Engine mit Compose v2, unter Windows/macOS [Docker Desktop](https://www.docker.com/products/docker-desktop/). Images gibt es für `linux/amd64` und `linux/arm64` (z. B. Raspberry Pi 4/5 mit 64-Bit-System).
- **Arbeitsspeicher:** 4 GB für den Container sind empfehlenswert (die Standardgrenze in `compose.yaml`, `KS_MEM=4g`). Die Oberfläche allein braucht etwa 1 GB; Scans und vor allem die Gesichtserkennung mehr (etwa 0,5 GB pro parallelem Gesichtsprozess, standardmäßig 3, einstellbar). Mit 2 GB reicht es für Scans ohne KI-Funktionen.
- **CPU:** jede aktuelle CPU. Der Scan nutzt standardmäßig 4 parallele Worker; Anzahl und CPU-Priorität stehen unter **Einstellungen → Scan**. `compose.split.yaml` kann zusätzlich harte CPU-Grenzen setzen.
- **Speicherplatz** für den Datenordner: etwa 30–60 KB pro Bild oder Video für Vorschaubilder (der Vorschau-Cache ist standardmäßig auf 10 GB begrenzt, einstellbar), dazu etwa 350 MB, wenn du beide KI-Modelle lädst.
- **Internet** nur zum Laden des Images und einmalig für die KI-Modelle (nur wenn du das startest).

## Variante 1: docker run

```bash
docker run -d --name koalasift -p 8765:8765 \
  -e PUID=1000 -e PGID=1000 \
  -v /path/to/your/photos:/photos \
  -v ./koalasift-data:/data \
  ghcr.io/szillm/koalasift:latest
```

- Ältere Docker-Versionen akzeptieren keine relativen Pfade bei `-v`: dann `$PWD/koalasift-data` statt `./koalasift-data` verwenden.
- `PUID`/`PGID`: Unter Linux zeigt `id` deine Werte. Ohne sie nimmt KoalaSift den Eigentümer des Bilderordners.
- Nützliche Ergänzungen: `--restart unless-stopped`, `--memory 4g`, `-e TZ=Europe/Berlin`, `-e KS_DEFAULT_LANGUAGE=de`.
- `-p 8765:8765` lauscht auf allen Netzwerkschnittstellen des Rechners. Nur dieser Rechner: `-p 127.0.0.1:8765:8765`; eine bestimmte LAN-Adresse: `-p 192.168.1.10:8765:8765`.
- Schreibgeschützter Bilderordner: `-v /path/to/your/photos:/photos:ro`.
- Weitere Ordner: jeweils unter einem eigenen Pfad im Container einbinden und freigeben, z. B. `-v /path/to/archive:/archive -e KS_ALLOWED_ROOTS=/photos,/archive`. Danach in der Oberfläche als Quelle anlegen.

## Variante 2: Docker Compose

```bash
mkdir koalasift && cd koalasift
curl -fsSLO https://raw.githubusercontent.com/szillm/koalasift/main/compose.yaml
curl -fsSL  https://raw.githubusercontent.com/szillm/koalasift/main/.env.example -o .env
nano .env
chmod 600 .env
docker compose up -d
```

In der `.env` mindestens setzen:

| Variable | Beispiel | Bedeutung |
|---|---|---|
| `KS_LIBRARY_HOST_PATH` | `/path/to/your/photos` | Dein Bilderordner, eingebunden als `/photos` |
| `PUID`, `PGID` | `1000` | Benutzer und Gruppe, unter denen KoalaSift läuft |
| `KS_BIND_IP` | `127.0.0.1` oder `192.168.1.10` | Adresse der Oberfläche: nur dieser Rechner oder seine LAN-Adresse |
| `KS_PORT` | `8765` | Port der Oberfläche |

Alles, was KoalaSift speichert, landet in `./data` neben `compose.yaml` (`KS_DATA_HOST_PATH`); benannte Volumes gibt es nicht. Der Dienst heißt `koalasift`, Befehle lauten also `docker compose exec koalasift …`.

> Die `.env` nie per `source` in eine Shell laden: Werte mit Leerzeichen würden als Befehl ausgeführt.

**Mehrere Instanzen** nebeneinander (z. B. zwei getrennte Sammlungen): je ein Ordner (oder eine env-Datei über `KS_ENV_FILE`) mit eigenem `COMPOSE_PROJECT_NAME`, `KS_PORT` und `KS_DATA_HOST_PATH`.

## Variante 3: Docker Desktop (Windows, macOS)

1. Docker Desktop installieren und einmal starten.
2. Auf der [Release-Seite](https://github.com/szillm/koalasift/releases) „Source code (zip)“ laden und an einen festen Ort entpacken, z. B. `Dokumente\KoalaSift`. Dort legt KoalaSift seine Daten ab (`data/`).
3. Starten:
   - **Windows:** Doppelklick auf `start-koalasift.bat`.
   - **macOS:** Doppelklick auf `start-koalasift.command`.
4. Beim ersten Start legt das Skript die `.env` an und öffnet sie. Trage bei `KS_LIBRARY_HOST_PATH` deinen Bilderordner ein und speichere. Immer mit Schrägstrich `/`: `C:/Users/Name/Pictures`, `/Users/name/Pictures`, externe Laufwerke `D:/Photos` bzw. `/Volumes/Photos`.
5. Unter macOS das Skript danach noch einmal starten; unter Windows geht es nach dem Schließen des Editors von selbst weiter.
6. Das Skript lädt beim ersten Mal das Image, startet KoalaSift und öffnet `http://localhost:8765`.

Beenden mit `stop-koalasift.bat` / `stop-koalasift.command`. Deine Daten bleiben erhalten.

Hinweise:

- **Windows SmartScreen** meldet sich womöglich beim ersten Doppelklick: „Weitere Informationen“ → „Trotzdem ausführen“.
- **macOS:** Falls das Skript „nicht geöffnet werden kann“: Rechtsklick → *Öffnen* → *Öffnen*. Fehlt das Ausführungsrecht, im KoalaSift-Ordner einmal `chmod +x *.command` ausführen.
- **Dateifreigabe:** Unter macOS sind `/Users` und `/Volumes` standardmäßig für Docker freigegeben. Liegen die Bilder woanders, den Ordner in Docker Desktop unter *Settings → Resources → File sharing* hinzufügen. Unter Windows mit WSL-2-Backend sind alle Laufwerke verfügbar.
- **Arbeitsspeicher:** Docker Desktop mindestens 4 GB geben (*Settings → Resources*).
- **Andere Geräte:** Standardmäßig ist KoalaSift nur auf diesem Rechner erreichbar. Für andere Geräte im Heimnetz `KS_BIND_IP` auf die LAN-Adresse des Rechners setzen und den Abschnitt [Sicherheit](#netz-reverse-proxy-und-sicherheit) lesen.

## NAS-Systeme

### Synology (Container Manager)

1. Einen Ordner für KoalaSift anlegen, z. B. `/volume1/docker/koalasift`.
2. Die IDs deines DSM-Benutzers ermitteln (per SSH: `id`; der zuerst angelegte Benutzer hat meist `1026`, die Gruppe `users` hat `100`).
3. In **Container Manager → Projekt → Erstellen** den Ordner wählen und diese Compose-Datei einfügen:

   ```yaml
   services:
     koalasift:
       image: ghcr.io/szillm/koalasift:latest
       restart: unless-stopped
       init: true
       environment:
         PUID: "1026"
         PGID: "100"
         TZ: Europe/Berlin
       volumes:
         - /volume1/photo:/photos
         - /volume1/docker/koalasift/data:/data
       ports:
         - "8765:8765"
       mem_limit: 4g
   ```

4. `http://<NAS-IP>:8765` öffnen.

Indiziert Synology Photos denselben Ordner, lass es nach dem Aufräumen neu indizieren.

### Unraid

Entweder das Plugin Docker Compose Manager mit einer Compose-Datei wie oben, oder den Container im Docker-Reiter anlegen (*Add Container*) mit:

| Feld | Wert |
|---|---|
| Repository | `ghcr.io/szillm/koalasift:latest` |
| Port | Container `8765` → Host `8765` |
| Path | `/mnt/user/Photos` → `/photos` |
| Path | `/mnt/user/appdata/koalasift` → `/data` |
| Variablen | `PUID=99`, `PGID=100` (Unraid-Standard `nobody:users`) |

### Andere Systeme

Jeder Docker-Rechner funktioniert gleich: Bilderordner als `/photos` und einen Datenordner als `/data` einbinden, `PUID`/`PGID` auf den Eigentümer deiner Bilder setzen.

## Fortgeschritten: zwei Container

`compose.split.yaml` startet Web-App (`app`) und Scan-Worker (`worker`) als getrennte Container. Der Worker bindet die Bilder nur lesend ein und bekommt eigene Grenzen (Standard `KS_APP_MEM=1g`, `KS_APP_CPUS=1`, `KS_WORKER_MEM=3g`, `KS_WORKER_CPUS=4`). Der Bilderordner heißt dort im Container `/library`, also `KS_ALLOWED_ROOTS=/library,…` verwenden.

```ini
COMPOSE_FILE=compose.split.yaml
# mit externen Laufwerken:
# COMPOSE_FILE=compose.split.yaml:compose.split.drives.yaml
```

Befehle nutzen dann den Dienst `app`, z. B. `docker compose exec app python -m koalasift.auth reset-password`.

## Image selbst bauen

Repository klonen, dann:

```bash
docker compose -f compose.yaml -f compose.build.yaml up -d --build
```

oder in der `.env` `COMPOSE_FILE=compose.yaml:compose.build.yaml`, `KS_IMAGE=koalasift` und `KS_IMAGE_TAG=local` setzen (Split: `compose.split.build.yaml`). Den Build-Cache später mit `docker builder prune` leeren.

## Ersteinrichtung

1. `http://<IP>:8765` öffnen. Die **Ersteinrichtung** fragt nach Benutzername und Passwort (mindestens 10 Zeichen). Gespeichert wird nur ein argon2-Hash in `data/state/auth.json`. Die Seite erscheint nur, solange es keinen Benutzer gibt – und bis dahin kann sie jeder öffnen, der KoalaSift erreicht. Lege den Benutzer daher sofort an. Die Sprache (EN/DE) lässt sich auf dieser Seite umschalten.
2. Der **Einrichtungsassistent** erklärt den Ablauf und schlägt `/photos` als erste Quelle vor: Name, Rolle (**Original** für die Hauptsammlung, **Sicherung** für Ordner mit Kopien) und ob KoalaSift dort schreiben darf. Außerdem erklärt er den **Probelauf**. Du kannst ihn überspringen und Quellen später unter **Ordner → Quellen** anlegen.
3. **Ordner einlesen** listet den Ordnerbaum (schnell, ohne Bildanalyse). Ordner per Häkchen auswählen (samt Unterordnern), Rollen setzen oder Ordner ausschließen, dann den **Scan** starten.
4. **Kaputte Bilder**, **Dubletten**, **Vorschläge**, **Personen** oder **Durchklicken** bearbeiten. Entscheidungen sammeln sich im **Sammelkorb** und werden auf Knopfdruck ausgeführt.
5. Solange der **Probelauf** an ist (Standard), werden Aktionen nur simuliert. Ausschalten unter **Einstellungen**; vor der ersten echten Änderung erinnert KoalaSift an ein Backup.

## Quellen: Ordner und Laufwerke

Eine **Quelle** ist ein Ordner oder Laufwerk, auf dem KoalaSift arbeitet. Eine Instanz kann mehrere Quellen gleichzeitig bearbeiten; Dubletten und Ersatz für kaputte Bilder werden über alle gefunden. Der Filter oben schränkt jede Ansicht auf eine Quelle ein, und vor jedem Pfad steht der Name seiner Quelle.

**Quellen verwalten:** **Ordner → Quellen**. Je Quelle: Name, Ordner (per Ordner-Browser), Typ (**Ordner** oder **Nextcloud** mit Benutzer), Standardrolle (Original/Sicherung) und Schreibrecht. Quellen dürfen sich nicht überschneiden. Entfernt man eine Quelle, vergisst KoalaSift nur deren Index und offene Entscheidungen; Dateien, Protokoll und Aufräum-Ordner bleiben unverändert.

**Freigegebene Bereiche:** Der Ordner-Browser bietet nur Ordner unter `KS_ALLOWED_ROOTS` an (Pfade im Container, durch Komma getrennt). Der Bilderordner (`/photos`) ist immer erlaubt. Systemordner wie `/`, `/etc`, `/usr`, `/data`, `/proc` oder `/home` selbst werden immer abgelehnt. So kommt ein weiterer Ordner dazu:

1. unter einem eigenen Pfad in den Container einbinden, z. B. `/archive`;
2. diesen Pfad an `KS_ALLOWED_ROOTS` anhängen;
3. in der Oberfläche als Quelle anlegen.

Bei Compose dafür eine `compose.override.yaml` neben `compose.yaml` anlegen (Compose lädt sie automatisch, außer `COMPOSE_FILE` ist gesetzt; dann `:compose.override.yaml` anhängen):

```yaml
services:
  koalasift:
    volumes:
      - /path/to/archive:/archive
```

und in der `.env`: `KS_ALLOWED_ROOTS=/photos,/archive`. Danach `docker compose up -d`.

**Externe USB-Laufwerke (Linux):** `compose.drives.yaml` bindet `/mnt` und `/media` des Rechners mit `rslave` ein, sodass auch Laufwerke, die nach dem Start eingesteckt oder eingehängt werden, im Container erscheinen. In der `.env`:

```ini
COMPOSE_FILE=compose.yaml:compose.drives.yaml
KS_ALLOWED_ROOTS=/photos,/mnt,/media
```

Wer selbst baut: `COMPOSE_FILE=compose.yaml:compose.build.yaml:compose.drives.yaml`. Andere Pfade auf dem Rechner: `KS_MNT_HOST_PATH`, `KS_MEDIA_HOST_PATH`. Unter Windows/macOS ein externes Laufwerk wie jeden Ordner einbinden (`D:/Photos`, `/Volumes/Photos`).

**Schreibgeschützte Quellen:** den Ordner mit `:ro` einbinden und das Schreibrecht der Quelle ausschalten. KoalaSift analysiert sie und nutzt sie z. B. als Quelle heiler Kopien, ändert sie aber nie. Kopien in einer schreibgeschützten Quelle lassen sich nicht aussortieren.

**Modus „Archiv bewahren“:** Neben **Aufräumen** (Standard für bestehende Quellen) kann eine Quelle auf **Archiv bewahren** stehen (im Einrichtungsassistenten neuer Installationen vorausgewählt). KoalaSift verweigert dann jedes Verschieben, Entfernen und endgültige Löschen in dieser Quelle, auch über Massenregeln, den Sammelkorb und die Ordnerstruktur; solche Bilder werden nur als **Nicht übernehmen** vermerkt (sie bleiben in der Sammelkorb-Spalte „Wird entfernt“, die entsprechend beschriftet ist). Das Ersetzen eines kaputten Bildes durch eine geprüfte heile Kopie bleibt möglich, wenn die Quelle beschreibbar ist: Die Kopie wird neben das Original geschrieben und in einem Schritt darübergelegt, die Originaldaten bleiben in `/data/replaced/`; die Seite **Aufräumen** zeigt sie in einem eigenen Abschnitt (**Gesicherte Originale aus Archiv-Quellen**) mit **Original zurückholen**, das wie **Rückgängig** im Protokoll wirkt. Rückgängig und Wiederherstellen aus einem schon vorhandenen Aufräum-Ordner sind ebenfalls erlaubt – sie entfernen nie etwas. Wer nicht einmal Ersetzen zulassen will, bindet das Archiv-Laufwerk schreibgeschützt ein (`:ro`).

**Auswahl-Bibliothek:** Die Seite **Auswahl-Bibliothek** (unter *Einsortieren*) schreibt Kopien der lohnenden Bilder aus den Archiv-Quellen in einen eigenen Zielordner. Er muss unterhalb eines freigegebenen Bereichs liegen (`KS_ALLOWED_ROOTS`, z. B. ein zweites Laufwerk, eingebunden wie eine weitere Quelle, siehe oben) und für den App-Container beschreibbar sein; er darf nicht in einer Archiv-Quelle liegen und keine Quelle enthalten. Liegt er in einer Nextcloud-Quelle, wird er vom Scan ausgenommen und nur dieser Ordner für `occ files:scan` vorgemerkt. Kopien entstehen unter einem temporären Namen, werden auf die Platte geschrieben, per SHA-256 geprüft und dann umbenannt; Änderungszeiten bleiben erhalten, Besitzer = Besitzer des Zielordners. Der globale **Probelauf** gilt auch hier: Ist er an, zeigt **Bibliothek abgleichen** nur die Vorschau. Die Einträge pro Datei (Quellpfad, Prüfsumme, Kopie) liegen in der Zustandsdatenbank; so lässt sich eine Kopie zum Original zurückverfolgen und umgekehrt.

**Offline-Quellen:** Ist eine Quelle nicht eingehängt (Laufwerk abgesteckt), erscheint sie als **Offline**. Index, Vorschaubilder und Entscheidungen bleiben, Aktionen auf ihren Bildern sind gesperrt, Scans überspringen sie – nichts gilt als „verschwunden“. Kommt sie zurück, erkennt KoalaSift sie wieder, auch unter einem anderen Pfad: über die kleine Datei `.koalasift-id`, die es in beschreibbaren Ordner-Quellen anlegt, sonst über die Kennung des Dateisystems.

**Eigentümer und Rechte:** Neue Ordner und Ersatzkopien bekommen den Eigentümer aus `PUID`/`PGID` (ohne sie: den der Nachbardateien); in Nextcloud-Quellen den Eigentümer der Nextcloud-Dateien. Auf NTFS/exFAT/SMB ohne Unix-Rechte überspringt KoalaSift das Setzen des Eigentümers; alles andere funktioniert gleich.

**Fehlende Rechte:** Findet **Ordner einlesen** oder der Scan Ordner oder Bilder, die nicht lesbar sind, erscheint auf der Übersicht und der Ordner-Seite eine Warnung, statt sie stillschweigend wegzulassen. Jeder Eintrag nennt Pfad, Besitzer, Rechte und Grund – „übersprungen“ (KoalaSift selbst kann ihn nicht lesen; er fehlt im Ordnerbaum und im Index) oder „falscher Besitzer“ (KoalaSift kann ihn lesen, der Eigentümer der Quelle bzw. Nextcloud aber nicht) – dazu einen `chown`-Befehl zum Kopieren. Führe ihn auf dem Rechner aus (nicht im Container) und wiederhole **Ordner einlesen**. KoalaSift ändert Rechte nie von selbst.

## Videos

Videos (`.mp4 .mov .m4v .3gp .avi .mkv .webm .mts`) werden zusammen mit den Fotos gescannt; einschalten muss man nichts. Das Image enthält dafür FFmpeg (`ffmpeg`, `ffprobe`), auf dem Host wird nichts installiert. Pro Video liest der Scan die Metadaten, dekodiert ein Vorschaubild, fünf Einzelbilder für die Dublettensuche und die ersten und letzten Sekunden, um Schäden zu erkennen, und berechnet die SHA-256 (der einzige Schritt, der die ganze Datei liest). Ein Video dauert etwa so lange wie einige Fotos; bei sehr großen Dateien kostet vor allem das einmalige Lesen Zeit.

Der `.MOV`/`.MP4`-Teil eines Live Photos (gleicher Name wie ein Bild im selben Ordner) bleibt Begleitdatei des Bildes und erscheint nicht als Video. Abgespielt wird im Browser direkt aus der Originaldatei (`/api/original/…`, mit HTTP-Range-Anfragen, Spulen funktioniert also); ein Reverse Proxy muss den `Range`-Header durchreichen (das tun alle üblichen). Formate, die der Browser nicht kann, zeigen das Vorschaubild.

## Einsortieren

**Ereignisse**, **Alben** und **Ordnerstruktur** arbeiten mit den eingelesenen Bildern der ausgewählten Ordner; das Bilden von Ereignissen liest nur den Index (dazu einmalig per ExifTool die GPS-Position von Bildern, die eine ältere Version eingelesen hat).

- **Ereignisse** entstehen mit dem Knopf auf der Seite Ereignisse (Auftrag „Ereignisse bilden“); nach einem Scan erneut bilden. Trennung: eine Lücke von `events_gap_hours` (Standard 4 h) oder ein GPS-Sprung von `events_gps_km` (Standard 50 km); weniger als `events_min_items` Bilder (Standard 3) sind kein Ereignis. Alle drei Werte stehen unter **Einstellungen → Ereignisse**. Kopien desselben Bildes erscheinen einmal. Vergebene Titel sowie bestätigte oder abgelehnte Vorschläge bleiben beim erneuten Bilden erhalten.
- **Alben** liegen nur in der Zustandsdatenbank (`data/state`); Dateien werden nicht angefasst.
- **Ordnerstruktur** verschiebt Dateien nur innerhalb einer beschreibbaren Quelle, unterhalb eines Basisordners, der für den Scan ausgewählt und nicht der Aufräum-Ordner ist. Platzhalter der Vorlage: `{year}`, `{month}`, `{date}`, `{event}`, `{place}`. Übersprungen werden Kopien in Ordnern mit der Rolle Sicherung, nur lesbare Quellen, bereits einsortierte Dateien und Namenskonflikte (eine vorhandene Datei wird nie überschrieben). Begleitdateien von Live Photos wandern mit. Der Stapel steht im Protokoll und lässt sich im **Protokoll** rückgängig machen; leer gewordene Ordner bleiben stehen. Neue Ordner erscheinen nach dem nächsten **Ordner einlesen** im Ordnerbaum. Bei Nextcloud-Quellen danach den `occ files:scan`-Befehl von der Seite **Aufräumen** ausführen.

**Ortsnamen:** Der Knopf **Ortsnamen laden** auf der Seite Ereignisse lädt GeoNames *cities15000* (ca. 3 MB Zip, CC BY 4.0, © GeoNames) und speichert eine kompakte Kopie in `data/models/geonames` (ca. 1 MB); löschen unter **Einstellungen → Modelle & Speicher**. Ein Ereignis bekommt die nächste Stadt im Umkreis von 50 km um die Mitte seiner GPS-Positionen. `KS_GEONAMES_URL` setzt eine andere Download-Adresse (z. B. einen lokalen Spiegel).

## Eingang und automatischer Scan

Der **Eingang** zeigt alle Bilder und Videos, die seit dem letzten „Gesehen“ neu gefunden und noch nicht gesichtet wurden – mit Dubletten-Abgleich gegen den Bestand und Alben-Leiste. Der **automatische Scan** (Einstellungen, Standard 03:30) liest nur neue und geänderte Dateien und verändert nichts. Neue Installationen haben ihn eingeschaltet, aktualisierte Installationen nicht. Er läuft im Worker-Container, auf dem Host wird nichts eingerichtet.

## Wisch-Ansicht auf dem Handy

Auf dem Handy öffnet sich automatisch die Wisch-Ansicht: rechts = behalten/übernehmen, links = aussortieren/überspringen, oben = Album wählen, Tippen = Info, Rückgängig-Knopf. Die Entscheidungen landen wie am PC im Sammelkorb. Vorschaubilder in Handygröße, die nächsten drei werden vorgeladen – das reicht auch im Mobilfunk über VPN. „Normale Ansicht“ schaltet zurück (pro Browser gemerkt).

## WebDAV als Quelle und Exportziel

Einstellungen → Quellen → **WebDAV-Quelle**: Adresse (Nextcloud: `https://<cloud>/remote.php/dav/files/<benutzer>/<ordner>`), Benutzer und **App-Passwort**, vorher „Verbindung testen“. Das Passwort wird verschlüsselt gespeichert und nie angezeigt oder protokolliert. Ohne FUSE und ohne privilegierten Container: Die Bilder der ausgewählten Ordner werden einmal in einen Zwischenspeicher im Datenordner geladen (Grenze `webdav_cache_gb`, Standard 50 GB); vor dem ersten Scan wird die Datenmenge angezeigt, abgebrochene Downloads werden fortgesetzt. Neue WebDAV-Quellen starten im Modus „Bewahren & Sortieren“; im Modus „Aufräumen“ wird per WebDAV-MOVE in den Aufräum-Ordner auf dem Server verschoben (mit Protokoll und Rückgängig). Der Album-Export kann auch in einen WebDAV-Ordner schreiben; jede Kopie wird nach dem Hochladen geprüft. Bitte `https://` verwenden.

## Der Aufräum-Ordner

- Aussortieren löscht nie. Das Bild wird nach `_KoalaSift-Cleanup/<Datum>/<ursprünglicher Pfad>` oben in seiner Quelle verschoben (Nextcloud: `<benutzer>/files/_KoalaSift-Cleanup`). Der Name ist in jeder Sprache gleich.
- Der Aufräum-Ordner liegt auf demselben Laufwerk wie seine Quelle; Aussortieren ist also ein schnelles Umbenennen, das Eigentümer, Rechte und Änderungszeit erhält.
- Ersetzen mit einer Kopie von einem anderen Laufwerk kopiert die Datei; das kaputte Original wandert in den Aufräum-Ordner seiner eigenen Quelle.
- Live Photos: Eine gleichnamige `.MOV`/`.MP4` wandert mit.
- Die Seite **Aufräumen** zeigt alles im Aufräum-Ordner mit Herkunft, Grund, Zeit und Größe. **Wiederherstellen** schiebt Bilder zurück; **Endgültig löschen** leert den Ordner (mit doppelter Bestätigung). Im Probelauf zeigt die Seite stattdessen die geplanten Verschiebungen.
- Jede Aktion wird vor und nach der Ausführung im Aktionsprotokoll vermerkt (`data/state/journal`, JSON-Zeilen; Export als CSV) und lässt sich im **Protokoll** rückgängig machen.
- Jede Datei-Aktion wird geprüft: nur in beschreibbaren Quellen, nur in ausgewählten und gescannten Ordnern oder im Aufräum-Ordner, nie über Symlinks.

`KS_CLEANUP_DIRNAME` legt einen anderen festen Ordnernamen fest; normalerweise brauchst du das nicht.

## Nextcloud

**Wann ist das sinnvoll?** Wenn deine Fotos in einer Nextcloud liegen und du das **Datenverzeichnis** der Nextcloud direkt auf dem Server aufräumen willst (den Ordner mit `<benutzer>/files/…`). Für normale Bilderordner, die Nextcloud nicht verwaltet, nimmst du den normalen Typ Ordner und kannst diesen Abschnitt überspringen.

1. **Datenverzeichnis einbinden**, z. B. bei Nextcloud AIO mit dem Datenverzeichnis `/mnt/ncdata`:
   `-v /mnt/ncdata:/photos` (oder `KS_LIBRARY_HOST_PATH=/mnt/ncdata` bei Compose). Es geht auch unter einem anderen Pfad, der dann in `KS_ALLOWED_ROOTS` stehen muss.
2. **Quelle vom Typ Nextcloud anlegen** (Einrichtungsassistent oder **Ordner → Quellen**), Datenverzeichnis und Nextcloud-Benutzer wählen. KoalaSift erkennt ein Datenverzeichnis und listet dessen Benutzer auf. Pro Benutzer eine Quelle. KoalaSift arbeitet dann in `<benutzer>/files/` und nutzt `<benutzer>/files/_KoalaSift-Cleanup`.
3. **Eigentümer:** Neue Ordner und Ersatzkopien bekommen den Eigentümer der Nextcloud-Dateien (normalerweise `www-data`, 33:0). Dafür muss der Container als root starten – das ist Standard; kein `user:` in Compose und kein `--user` bei `docker run` setzen. Nach dem Start gibt KoalaSift root ab und behält nur die Rechte, Eigentümer zu setzen und Ordner anderer Benutzer zu lesen und zu schreiben.
4. **Nextcloud Bescheid geben:** Nextcloud bemerkt Änderungen in seinem Datenverzeichnis erst nach einem Datei-Scan. Nach Änderungen verweist die Übersicht auf die Seite **Aufräumen**; dort steht der passende `occ files:scan`-Befehl für die betroffenen Ordner. Kopieren, auf dem Nextcloud-Rechner ausführen und als erledigt markieren.
   - Der Befehl kommt aus `KS_OCC_TEMPLATE`; `{path}` wird eingesetzt. Der Standard passt zu Nextcloud AIO:
     `docker exec --user www-data nextcloud-aio-nextcloud php occ files:scan --path="{path}"`
     Für andere Installationen anpassen, z. B. `docker exec --user www-data <dein Nextcloud-Container> php occ files:scan --path="{path}"` oder `sudo -u www-data php /var/www/nextcloud/occ files:scan --path="{path}"`.
   - **Optional per SSH:** Mit `KS_OCC_SSH_ENABLED=true` und `KS_OCC_SSH_TARGET=user@192.168.1.10` führt der Knopf **Per SSH ausführen** die Befehle auf diesem Rechner aus. Den privaten Schlüssel unter `data/state/ssh/id_ed25519` ablegen (oder `KS_OCC_SSH_KEY` setzen) und den öffentlichen Schlüssel in die `authorized_keys` des Zielbenutzers eintragen.
5. **Achtung:** Beim Verschieben auf Dateiebene vergibt Nextcloud neue Datei-IDs. Freigaben, Tags und Kommentare verschobener Dateien gehen verloren.

Ohne Nextcloud-Quelle erscheint nichts davon (kein occ-Befehl, kein Eigentümer 33:0).

*Ältere Konfiguration:* `KS_LAYOUT=nextcloud` mit `KS_NC_USERS=alice,bob` legt die Nextcloud-Quellen beim ersten Start weiterhin automatisch an; neue Installationen legen sie in der Oberfläche an.

## KI-Modelle

Beide KI-Funktionen sind optional und laufen lokal auf der CPU. Die Modelle sind **weder** im Repository noch im Image enthalten. Sie werden bei der ersten Nutzung (Knopf auf der Seite **Vorschläge** bzw. **Personen**) nach `data/models` geladen und lassen sich unter **Einstellungen → Modelle & Speicher** wieder löschen.

| Funktion | Modell | Größe | Lizenz |
|---|---|---|---|
| Vorschläge | CLIP ViT-B/32 (OpenAI), quantisierter ONNX-Export von Xenova (`data/models/clip`) | ca. 150 MB | MIT |
| Personen (Standard) | OpenCV Zoo YuNet + SFace: `face_detection_yunet_2023mar.onnx`, `face_recognition_sface_2021dec.onnx` (`data/models/opencv_face`) | ca. 39 MB | MIT / Apache-2.0 |
| Personen (Alternative) | InsightFace *buffalo_l*: `det_10g.onnx`, `w600k_r50.onnx` (`data/models/buffalo_l`) | ca. 280 MB Download, ca. 180 MB auf der Platte | **Nur nicht-kommerzielle Forschungszwecke** |

Das Gesichtsmodell wählst du unter **Einstellungen → Personen**. Neue Installationen nutzen OpenCV YuNet + SFace (freie Lizenz); Installationen, die schon InsightFace nutzen, behalten es. Gesichter der beiden Modelle lassen sich nicht vergleichen: Beim Wechsel werden die erkannten Gesichter entfernt, und der nächste Lauf **Gesichter erkennen** findet sie mit dem neuen Modell wieder. Namen und Markierungen bleiben; Gesichter an derselben Stelle behalten ihre Person, der Rest wird neu gruppiert. Videos werden auf dem Vorschaubild durchsucht (und auf zwei weiteren Bildern, wenn es kein Gesicht zeigt).

Der InsightFace-Code steht unter MIT, die vortrainierten Modelle nicht. Für eine private Fotosammlung passt das; wer KoalaSift kommerziell einsetzt, bleibt beim OpenCV-Modell oder braucht eine Lizenz von InsightFace. Alle anderen Funktionen arbeiten ohne Gesichtsmodell.

Die Download-Adressen lassen sich mit `KS_CLIP_MODEL_URL`, `KS_FACE_MODEL_URL`, `KS_FACE_CV_DET_URL` und `KS_FACE_CV_REC_URL` ändern (z. B. für einen lokalen Spiegel).

## Netz, Reverse Proxy und Sicherheit

**KoalaSift gehört ins eigene Netz, nie ungeschützt ins Internet.** Wer angemeldet ist, kann Fotos verschieben, ersetzen und endgültig löschen.

- Compose-Standard: `KS_BIND_IP=127.0.0.1` – nur vom selben Rechner erreichbar. Für das Heimnetz die LAN-Adresse des Rechners eintragen; keine Portfreigabe im Router.
- Von außen nur über ein VPN (z. B. WireGuard) oder einen Reverse Proxy mit Zugriffsbeschränkung (z. B. eine IP-Freigabeliste oder ein Anmeldedienst wie Authentik).
- Hinter einem Reverse Proxy dessen IP in `KS_TRUSTED_PROXIES` eintragen, sonst werden `X-Forwarded-*`-Header ignoriert. KoalaSift nutzt nur relative URLs und Polling; besondere Proxy-Einstellungen sind nicht nötig.

Beispiel für Traefik (File-Provider), nur LAN und VPN erlaubt:

```yaml
http:
  routers:
    koalasift:
      rule: "Host(`koalasift.example.org`)"
      entryPoints: [websecure]
      middlewares: [lan-only]
      service: koalasift
      tls: { certResolver: letsencrypt }
  middlewares:
    lan-only:
      ipAllowList:
        sourceRange: ["192.168.1.0/24", "10.0.0.0/24"]   # LAN, VPN
  services:
    koalasift:
      loadBalancer:
        servers: [{ url: "http://192.168.1.10:8765" }]
```

**Anmeldung:** argon2id-Passwort-Hash, signiertes Sitzungs-Cookie (HttpOnly, SameSite=Strict, über HTTPS zusätzlich Secure), gültig für `KS_SESSION_HOURS` (Standard 7 Tage). Ein Passwortwechsel meldet alle Sitzungen ab. Nach 10 Fehlversuchen pro IP oder 30 insgesamt innerhalb von 5 Minuten ist die Anmeldung für den Rest der 5 Minuten gesperrt. Passwort ändern unter **Einstellungen → Konto**.

**Container:** Der Container startet nur als root, um den Datenordner beschreibbar zu machen, und wechselt dann zu `PUID`/`PGID`. Die Web-App behält genau drei Datei-Rechte – `CAP_CHOWN`, `CAP_FOWNER`, `CAP_DAC_OVERRIDE` –, damit sie in Quellen mit verschiedenen Eigentümern (Nextcloud, USB-Platte eines anderen Benutzers) richtig schreiben kann; der Scan-Worker liest nur und behält `CAP_DAC_OVERRIDE`. Was verändert werden darf, entscheidet die Schreibsperre im Code. Es werden keine Schriften oder Skripte von externen Servern geladen.

## Alle Einstellungen

Gesetzt per `-e` (`docker run`) oder in der `.env` (Compose). Einstellungen wie Probelauf, parallele Worker, Schwellen und Sprache liegen in der Oberfläche unter **Einstellungen**.

**Allgemein**

| Variable | Standard | Bedeutung |
|---|---|---|
| `PUID`, `PGID` | Eigentümer des Bilderordners | Benutzer- und Gruppen-ID, unter der KoalaSift läuft; Eigentümer neuer und verschobener Dateien in Ordner-Quellen (wie bei linuxserver.io-Images). `KS_FILE_UID`/`KS_FILE_GID` sind ältere Namen dafür |
| `TZ` | `Etc/UTC` | Zeitzone |
| `KS_DEFAULT_LANGUAGE` | – | `en` oder `de`. Ohne: Browsersprache, sonst Englisch. Benutzer wechseln EN/DE auf der Anmeldeseite und in den Einstellungen; die Wahl wird pro Benutzer gespeichert |
| `KS_ALLOWED_ROOTS` | der Bilderordner | Pfade im Container, unter denen Quellen angelegt werden dürfen, durch Komma getrennt. Systemordner sind nie erlaubt |
| `KS_MODE` | `all` | `all`: Web-App und Worker in einem Container; `app` / `worker`: ein Prozess pro Container (`compose.split.yaml`) |
| `KS_TRUSTED_PROXIES` | – | IPs von Reverse-Proxys, deren `X-Forwarded-*`-Headern vertraut wird, durch Komma getrennt |
| `KS_SESSION_HOURS` | `168` | Dauer einer Anmeldung in Stunden |
| `KS_SECRET_KEY` | erzeugt | Schlüssel für Sitzungs-Cookies; standardmäßig einmalig in `data/state/secret.key` erzeugt |
| `KS_CLEANUP_DIRNAME` | `_KoalaSift-Cleanup` | Fester Name des Aufräum-Ordners (optional; schaltet die Erkennung von `_Aufräumen` ab) |
| `KS_LIBRARY_NAME` | letzter Teil des Pfads | Anzeigename der ersten Quelle, wenn sie automatisch aus einer älteren Installation übernommen wird |

**Compose** (in `compose*.yaml` verwendet, nicht im Container)

| Variable | Standard | Bedeutung |
|---|---|---|
| `KS_LIBRARY_HOST_PATH` | – (Pflicht) | Bilderordner auf dem Rechner, eingebunden als `/photos` (Split: `/library`) |
| `KS_DATA_HOST_PATH` | `./data` | Datenordner auf dem Rechner |
| `KS_BIND_IP`, `KS_PORT` | `127.0.0.1`, `8765` | Adresse und Port der Oberfläche |
| `KS_IMAGE`, `KS_IMAGE_TAG` | `ghcr.io/szillm/koalasift`, `latest` | Image und Version |
| `KS_MEM` | `4g` | Speichergrenze (`compose.yaml`) |
| `KS_APP_MEM`, `KS_APP_CPUS`, `KS_WORKER_MEM`, `KS_WORKER_CPUS` | `1g`, `1`, `3g`, `4` | Grenzen in `compose.split.yaml` |
| `KS_MNT_HOST_PATH`, `KS_MEDIA_HOST_PATH` | `/mnt`, `/media` | Ordner auf dem Rechner für `compose.drives.yaml` |
| `KS_BACKUP_HOST_PATH` | – | Host-Ordner für die eigene Sicherung von KoalaSift (`compose.backup.yaml`, eingebunden als `/backups`) |
| `KS_BACKUP_DIR` | – (`data/backups`) | Sicherungsordner im Container; setzt `compose.backup.yaml` |
| `COMPOSE_PROJECT_NAME` | Ordnername | Name der Instanz |
| `COMPOSE_FILE` | `compose.yaml` | Welche Compose-Dateien kombiniert werden |
| `KS_ENV_FILE` | `.env` | Andere env-Datei (mehrere Instanzen in einem Ordner) |

**Nextcloud** (nur für Nextcloud-Quellen)

| Variable | Standard | Bedeutung |
|---|---|---|
| `KS_OCC_TEMPLATE` | Befehl für Nextcloud AIO | Befehl auf der Seite Aufräumen; `{path}` wird eingesetzt |
| `KS_OCC_SSH_ENABLED` | `false` | Ausführen per SSH erlauben |
| `KS_OCC_SSH_TARGET` | – | SSH-Ziel, z. B. `user@192.168.1.10` |
| `KS_OCC_SSH_KEY` | `/data/state/ssh/id_ed25519` | Privater Schlüssel für SSH |
| `KS_LAYOUT`, `KS_NC_USERS` | `folder`, – | Ältere Konfiguration: `nextcloud` plus Benutzerliste legt Nextcloud-Quellen beim ersten Start an |

**KI-Modelle**

| Variable | Bedeutung |
|---|---|
| `KS_CLIP_MODEL_URL` | Andere Download-Adresse für das CLIP-Modell |
| `KS_FACE_MODEL_URL` | Andere Download-Adresse für das InsightFace-Gesichtsmodell (`buffalo_l.zip`) |
| `KS_FACE_CV_DET_URL`, `KS_FACE_CV_REC_URL` | Andere Download-Adressen für die OpenCV-Gesichtsmodelle (YuNet, SFace; die sha256 muss passen) |
| `KS_GEONAMES_URL` | Andere Download-Adresse für die GeoNames-Städteliste (`cities15000.zip`) |

## Update

```bash
# docker run
docker pull ghcr.io/szillm/koalasift:latest
docker rm -f koalasift
docker run -d --name koalasift ...    # derselbe Befehl wie vorher

# Docker Compose (auch Docker Desktop: im Terminal im KoalaSift-Ordner)
docker compose pull && docker compose up -d
```

Dein Datenordner bleibt; Index und Entscheidungen bleiben erhalten. Neue Versionen stehen im [CHANGELOG](../CHANGELOG.md). Bei einer festen Version (`KS_IMAGE_TAG=0.10.0`) zum Aktualisieren den Tag ändern.

## Sicherung

| Ordner | Inhalt | Sichern? |
|---|---|---|
| `data/state` | Entscheidungen, Quellen, Ordnerauswahl, Anmeldung, Einstellungen, Aktionsprotokoll (`journal/`) | **ja** |
| `data/index` | Scan-Ergebnisse | nein, ein Scan erzeugt ihn neu |
| `data/thumbs`, `data/previews` | Vorschaubilder | nein |
| `data/models` | geladene KI-Modelle | nein, lassen sich neu laden |
| `data/cache`, `data/logs` | Zwischenspeicher, Logs | nein |

Die Sicherung vertraulich behandeln: `data/state` enthält den Passwort-Hash und den Sitzungsschlüssel.

### Eigene nächtliche Sicherung von KoalaSift

Jede Nacht um 03:15 (Diagnose → *Sicherung der KoalaSift-Daten*; standardmäßig an, Uhrzeit einstellbar) schreibt KoalaSift `koalasift-backup-JJJJMMTT-HHMMSS.tar.gz` mit beiden Datenbanken (Online-Sicherung von SQLite, konsistent bei laufender App), den Einstellungen und dem Journal. Nicht enthalten: Vorschaubilder, Caches, Modelle und der Schlüssel `data/state/secret.key` – gespeicherte Passwörter bleiben im Archiv verschlüsselt und sind nur mit diesem Schlüssel wieder lesbar. Aufbewahrung: 7 tägliche + 4 wöchentliche; manuelle sowie `pre-restore`/`pre-reset`-Sicherungen: die letzten 5. Gelöscht werden nur Dateien mit genau diesem Namensmuster.

Zielordner, in dieser Reihenfolge: die Einstellung in der Diagnose, `KS_BACKUP_DIR`, `data/backups`. Der Standard liegt im Datenordner; besser auf einen Ordner zeigen, der selbst gesichert wird (NAS-Freigabe, zweite Platte), mit der optionalen Compose-Datei:

```bash
# .env
COMPOSE_FILE=compose.yaml:compose.backup.yaml      # Split: compose.split.yaml:compose.split.backup.yaml
KS_BACKUP_HOST_PATH=/srv/backups/koalasift          # vorher anlegen, beschreibbar für PUID/PGID
```

**Wiederherstellen** in der Diagnose: Sicherung wählen, Vorschau prüfen (Datum, Einträge, Alben, Personen), Bestätigungswort eingeben. Der aktuelle Stand wird zuerst als `…-pre-restore.tar.gz` gesichert, dann werden die Datenbanken ersetzt und App und Worker starten neu. Journal-Dateien werden nur ergänzt, nie gekürzt. Auf der Kommandozeile:

```bash
docker compose exec koalasift python -m koalasift.selfbackup list
docker compose exec koalasift python -m koalasift.selfbackup create
docker compose exec koalasift python -m koalasift.selfbackup restore <datei> --yes
docker compose restart
```

## MQTT, Karte und Verbindungen nach außen

KoalaSift verbindet sich mit keinem anderen Rechner, solange du es nicht einschaltest. Die Seite *So funktioniert's → Datenschutz* listet alle Verbindungen mit Zustand: Versionshinweis (GitHub, täglich, beim ersten Start abgefragt), Karte (Kacheln von OpenStreetMap oder eigenem Kachelserver, vom KoalaSift-Server geladen; aus, bis du den Hinweis bestätigst), WebDAV-Quellen und -Exportziele, MQTT (standardmäßig aus), die API eines Sicherungsdienstes (optional) und Modell-Downloads (nur per Knopf). MQTT braucht einen vom Container erreichbaren Broker (Host, Port, optional TLS); Sensoren für Home Assistant und eine Beispiel-Automation stehen in der README.

## Passwort zurücksetzen

```bash
# docker run
docker exec -it koalasift python -m koalasift.auth reset-password
# Docker Compose (Split: app statt koalasift)
docker compose exec koalasift python -m koalasift.auth reset-password
```

Weitere Befehle: `remove-user` löscht den Benutzer (die Einrichtungsseite erscheint wieder), `status` zeigt, ob ein Benutzer existiert. Ein zurückgesetztes Passwort meldet alle Sitzungen ab.

## Umstieg von `_Aufräumen`

Ältere Versionen nannten den Aufräum-Ordner `_Aufräumen`. KoalaSift erkennt einen vorhandenen Ordner dieses Namens weiterhin und benutzt ihn. Zum Umbenennen in `_KoalaSift-Cleanup` in jeder Quelle, samt aller gespeicherten Pfade (Index, Entscheidungen, Aktionsprotokoll für Rückgängig):

```bash
docker exec -it koalasift python -m koalasift.cleanup_migrate           # zeigt, was sich ändern würde
docker exec -it koalasift python -m koalasift.cleanup_migrate --apply   # umbenennen
```

(Compose: `docker compose exec koalasift …`.) Nur ausführen, während kein Scan oder anderer Auftrag läuft. Nicht möglich, solange `KS_CLEANUP_DIRNAME` gesetzt ist. Hat eine Quelle schon einen Ordner `_KoalaSift-Cleanup`, dessen Inhalt vorher von Hand verschieben.

## Deinstallation

1. **Zuerst die Aufräum-Ordner:** Aussortierte Bilder liegen in `_KoalaSift-Cleanup` in deinen Quellen. Zurückholen, was du behalten willst, und **Aufräumen → Endgültig löschen** nutzen – oder die Ordner später selbst löschen.
2. **Container und Image:**

   ```bash
   # docker run
   docker rm -f koalasift
   docker rmi ghcr.io/szillm/koalasift:latest
   # Docker Compose
   docker compose down --rmi all --remove-orphans
   ```

3. **Datenordner:** `koalasift-data` löschen (bzw. den KoalaSift-Ordner mit `data/`). Alles darin bleibt für deinen Benutzer ohne `sudo` löschbar, auch die geladenen Modelle und Zwischenspeicher.

KoalaSift legt keine benannten Volumes, Dienste oder Cronjobs an. Außer dem Datenordner bleiben nur die Aufräum-Ordner und die kleinen `.koalasift-id`-Dateien in deinen Quellen; beides kannst du löschen.

## Fehlersuche

- **Die Seite öffnet sich nicht:** `docker logs koalasift` prüfen (Compose: `docker compose logs`). Bei Compose erlaubt der Standard `KS_BIND_IP=127.0.0.1` nur diesen Rechner.
- **Ein Ordner fehlt im Baum:** fehlende Rechte, siehe [Quellen](#quellen-ordner-und-laufwerke). Außerdem prüfen, ob er als **Ausgeschlossen** markiert ist oder der Aufräum-Ordner ist.
- **Eine Quelle ist offline:** Das Laufwerk ist nicht eingehängt, oder es wurde (Linux) nach dem Start ohne `compose.drives.yaml` eingesteckt.
- **„Anderen Ordner wählen“ zeigt den Ordner nicht:** Er liegt außerhalb von `KS_ALLOWED_ROOTS` oder ist nicht in den Container eingebunden.
- **Der Scan ist langsam:** Der erste Scan liest jedes Bild vollständig; spätere Scans bearbeiten nur neue oder geänderte Dateien. Jederzeit pausieren und fortsetzen. Die Last senken unter **Einstellungen → Scan** (Worker, CPU-Priorität, Lesegrenze).
- **Nichts wird verschoben:** Der **Probelauf** ist an, oder die Quelle ist schreibgeschützt oder offline.

## Komponenten von Drittanbietern

Alle Komponenten von Drittanbietern im Image und in der Weboberfläche, die optionalen KI-Modelle und ihre Lizenzen stehen in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) (englisch).
