Deutsch: [README.de.md](README.de.md)

# KoalaSift

[![License: AGPL-3.0-or-later](https://img.shields.io/badge/license-AGPL--3.0--or--later-blue.svg)](LICENSE)

*Self-hosted cleanup tool for large photo collections: find broken images, duplicates and clutter, and clean them up safely. Runs locally in Docker, no cloud services.*

**Version 0.14.0 – beta.** Changes are listed in [CHANGELOG.md](CHANGELOG.md).

![A broken image next to its intact copy](docs/screenshots/compare.png)

KoalaSift works with **any picture folder**: on a Linux server, a NAS (Synology, Unraid, …), Windows or macOS, also on NTFS/exFAT drives. An optional mode cleans a Nextcloud data directory directly.

**Nothing is deleted directly.** Images you remove are moved into a cleanup folder inside their source, `_KoalaSift-Cleanup/<date>/<original path>`, and can be restored at any time. Only *Delete permanently* empties it.

## Contents

- [Features](#features)
- [Quick start](#quick-start)
- [Docker Compose](#docker-compose)
- [First steps](#first-steps)
- [Configuration](#configuration)
- [Picture folders and drives](#picture-folders-and-drives)
- [Nextcloud](#nextcloud)
- [Videos](#videos)
- [Organize](#organize)
- [Inbox and automatic scan](#inbox-and-automatic-scan)
- [Swipe view on the phone](#swipe-view-on-the-phone)
- [WebDAV sources and export](#webdav-sources-and-export)
- [Content search](#content-search)
- [What is analysed](#what-is-analysed)
- [Learning detection, tags and similar pictures](#learning-detection-tags-and-similar-pictures)
- [Phone and tablet](#phone-and-tablet)
- [Sensitive pictures](#sensitive-pictures)
- [Map](#map)
- [Home Assistant (MQTT)](#home-assistant-mqtt)
- [Help, diagnostics and privacy](#help-diagnostics-and-privacy)
- [Optional AI features](#optional-ai-features)
- [Security](#security)
- [Update, backup, uninstall](#update-backup-uninstall)
- [FAQ](#faq)
- [License](#license)

Detailed guide (NAS, Docker Desktop, drives, reverse proxy, all settings): [docs/install.md](docs/install.md). Terms used in the interface: [docs/glossary.md](docs/glossary.md).

## Features

- **Folders:** choose the folders to scan with checkboxes, give them the role **Original** or **Backup**, or mark them **Excluded**. Several **sources** at once (picture folders, external drives, a Nextcloud).
- **Scan only when you start it**, incremental: pause, cancel and resume (also after a restart). Per image: SHA-256, perceptual hashes, EXIF, integrity, sharpness, JPEG quality.
- **Broken images** in two levels: *broken* (truncated, zero bytes, decoding errors, typical abort patterns such as a grey block) and **Suspect** (only visually conspicuous). **Replace** a broken image with an intact copy only on evidence: the intact part is compared tile by tile; name or date alone are never enough.
- **Duplicates:** exact and similar copies, also across sources. KoalaSift suggests the **Best image** (intact › resolution › camera EXIF › folder with role Original › oldest date). Bulk rules with preview.
- **Suggestions:** memes, screenshots, greetings/stickers, photos of documents, poor quality and a separate WhatsApp area – based on a local AI classification plus file name, EXIF, sharpness and brightness. Every suggestion shows its reasons.
- **People** (optional): local face recognition on the CPU, also on videos; name and merge people, mark them as important so their images are protected everywhere. Two face models to choose from (Settings → People): OpenCV YuNet + SFace (free licence, default) or InsightFace (more accurate, non-commercial only).
- **Review mode:** go through images one by one with the keyboard (`K` = **Keep**, `Delete` = **To remove**). A filmstrip groups **Series** (shots taken in a row): "keep the best, remove the rest".
- **Videos:** a page of their own with filters (very short, screen recordings, WhatsApp clips, duplicates); playback in the browser, keep or remove like photos. See [Videos](#videos).
- **Organize:** events built from date and GPS, suggestions for pictures without date, virtual albums and a folder structure from a template, with preview and Undo. See [Organize](#organize).
- **Search, map, Home Assistant:** content search (*beach*, *Hund im Schnee*), sensitive pictures (ID cards, bank cards, documents) as suggestions, an optional map, MQTT sensors for Home Assistant, a diagnostics page and a nightly backup of KoalaSift's own data. See [Content search](#content-search) and the sections after it.
- **Review basket:** all decisions are collected first and only applied when you say so.
- **Cleanup** page: everything in the cleanup folder with origin, reason, time and size; **Restore** or **Delete permanently** (double confirmation).
- **Safety:** **Dry run** on by default, **Undo** per action and batch, action **Log** (JSON/CSV), backup reminder before the first real change, moving keeps owner, permissions and modification time. Live Photos: the matching `.MOV`/`.MP4` always moves along.
- English and German interface, switchable on the login page and in the settings. Dark, photo-app style interface with a timeline, also usable on a phone.

| Overview | Folders | Duplicates | Cleanup |
|---|---|---|---|
| ![Overview](docs/screenshots/overview.png) | ![Folders](docs/screenshots/folder.png) | ![Duplicates](docs/screenshots/duplicates.png) | ![Cleanup](docs/screenshots/cleanup.png) |

*The screenshots show synthetic test images, no real photos.*

## Quick start

You need Docker (Linux: Docker Engine; Windows/macOS: [Docker Desktop](https://www.docker.com/products/docker-desktop/)). One container is enough:

```bash
docker run -d --name koalasift -p 8765:8765 \
  -e PUID=1000 -e PGID=1000 \
  -v /path/to/your/photos:/photos \
  -v ./koalasift-data:/data \
  ghcr.io/szillm/koalasift:latest
```

- `/path/to/your/photos` is your picture folder, `./koalasift-data` is where KoalaSift keeps its index, thumbnails and settings. On older Docker versions that do not accept relative paths, use `$PWD/koalasift-data` instead.
- `PUID`/`PGID`: the user and group that KoalaSift runs as and that owns new and moved files (on Linux, `id` shows yours).
- `-p 8765:8765` makes KoalaSift reachable from your network. For this computer only, use `-p 127.0.0.1:8765:8765`. Never expose it to the internet (see [Security](#security)).

Then open `http://<IP>:8765` and continue with [First steps](#first-steps).

The image is available for `linux/amd64` and `linux/arm64`. Use a fixed version such as `ghcr.io/szillm/koalasift:0.14.0` instead of `latest` if you want to update deliberately.

## Docker Compose

```bash
mkdir koalasift && cd koalasift
curl -fsSLO https://raw.githubusercontent.com/szillm/koalasift/main/compose.yaml
curl -fsSL  https://raw.githubusercontent.com/szillm/koalasift/main/.env.example -o .env
nano .env            # at least KS_LIBRARY_HOST_PATH, PUID/PGID, maybe KS_BIND_IP
docker compose up -d
```

The most important values in `.env`:

```ini
KS_LIBRARY_HOST_PATH=/path/to/your/photos   # mounted as /photos
PUID=1000
PGID=1000
KS_BIND_IP=127.0.0.1    # this computer only; LAN: the computer's address, e.g. 192.168.1.10
KS_PORT=8765
```

`compose.yaml` runs one container with the web app and the scan worker. A complete example that you can also use on its own:

```yaml
services:
  koalasift:
    image: ghcr.io/szillm/koalasift:latest
    env_file: .env
    restart: unless-stopped
    init: true
    volumes:
      # add :ro for a read-only picture folder
      - ${KS_LIBRARY_HOST_PATH:?set KS_LIBRARY_HOST_PATH in .env}:/photos
      - ${KS_DATA_HOST_PATH:-./data}:/data
    ports:
      - "${KS_BIND_IP:-127.0.0.1}:${KS_PORT:-8765}:8765"
    mem_limit: ${KS_MEM:-4g}
    stop_grace_period: 30s
```

More compose files in the repository:

| File | Purpose |
|---|---|
| `compose.yaml` | Default: one container (`koalasift`) |
| `compose.split.yaml` | Advanced: two containers, web app (`app`) and a separate scan worker (`worker`) that only reads the pictures, each with its own memory and CPU limits |
| `compose.drives.yaml` / `compose.split.drives.yaml` | Linux: external drives below `/mnt` and `/media`, also when plugged in later |
| `compose.build.yaml` / `compose.split.build.yaml` | Build the image from the source instead of pulling it |

Combine them with `COMPOSE_FILE` in `.env`, e.g. `COMPOSE_FILE=compose.yaml:compose.drives.yaml` (Windows: `;` instead of `:`).

**Windows and macOS with Docker Desktop:** download the source code from the [releases page](https://github.com/szillm/koalasift/releases), unpack it to a permanent place and double-click `start-koalasift.bat` (Windows) or `start-koalasift.command` (macOS). On first start the script creates `.env` and opens it so you can enter your picture folder. Stop KoalaSift with `stop-koalasift.bat` / `stop-koalasift.command`. Details, NAS systems (Synology, Unraid) and more: [docs/install.md](docs/install.md).

## First steps

<img src="docs/screenshots/wizard.png" alt="The setup assistant suggests the mounted picture folder as the first source" width="640">

1. **First-run setup:** open `http://<IP>:8765` and create the user and password (at least 10 characters). Only an argon2 hash is stored. Until a user exists, anyone who can reach KoalaSift can open this page – so do it right after the first start.
2. **Setup assistant:** it explains the workflow and suggests `/photos` (your mounted picture folder) as the first **Source**. Choose the role (**Original** for your main collection, **Backup** for copies) and whether KoalaSift may write there. It also explains the **Dry run**.
3. **Folders → Scan folders:** lists your folder tree quickly (no image analysis yet).
4. **Choose folders** with the checkboxes and start the **Scan**. The overview shows progress and an estimated time.
5. Check **Broken images**, **Duplicates** and **Suggestions**, or use **Review mode**. Your decisions go into the **Review basket**; apply it to move the images into the cleanup folder.
6. **Dry run** is on: every action only shows what would happen. Switch it off in the **Settings** when you are ready; KoalaSift asks about a backup before the first real change.
7. On the **Cleanup** page you can **Restore** images or **Delete permanently** when you are sure.

Nothing runs automatically: KoalaSift only scans and changes files when you start it.

## Configuration

Settings are environment variables (`-e` with `docker run`, or `.env` with Compose). Tuning options such as dry run, parallel workers and thresholds are in the web interface under **Settings**.

| Variable | Meaning |
|---|---|
| `PUID`, `PGID` | User and group id KoalaSift runs as; owner of new and moved files in folder sources (like linuxserver.io images). Empty: the owner of the picture folder |
| `TZ` | Time zone, e.g. `Europe/Berlin` |
| `KS_DEFAULT_LANGUAGE` | `en` or `de`. Without it: browser language, otherwise English. Every user can switch EN/DE on the login page and in the settings |
| `KS_ALLOWED_ROOTS` | Container paths where sources may be added, comma separated. The picture folder (`/photos`) is always allowed; system folders never |
| `KS_MODE` | `all` (default: web app and worker in one container), `app` or `worker` (used by `compose.split.yaml`) |
| `KS_TRUSTED_PROXIES` | IPs of reverse proxies whose `X-Forwarded-*` headers are trusted (off when empty) |
| `KS_SESSION_HOURS` | Login session length in hours (default 168 = 7 days) |
| `KS_LIBRARY_HOST_PATH`, `KS_DATA_HOST_PATH` | Compose: picture folder and data folder on the host (default data folder `./data`) |
| `KS_BIND_IP`, `KS_PORT` | Compose: address and port of the web interface (default `127.0.0.1:8765`) |
| `KS_MEM` | Compose: memory limit (default `4g`); `compose.split.yaml`: `KS_APP_MEM`, `KS_APP_CPUS`, `KS_WORKER_MEM`, `KS_WORKER_CPUS` |
| `KS_OCC_TEMPLATE`, `KS_OCC_SSH_*` | Only for [Nextcloud](#nextcloud) sources |

All variables, including rarely needed ones: [docs/install.md#all-settings](docs/install.md#all-settings).

## Picture folders and drives

- **The first folder** is the one you mount as `/photos`. More folders and drives are added in the web interface: **Folders → Sources → Add source** (name, folder browser, type *Folder* or *Nextcloud*, default role, write permission). They must lie below an area in `KS_ALLOWED_ROOTS`, so mount them into the container first, e.g. `-v /path/to/archive:/archive -e KS_ALLOWED_ROOTS=/photos,/archive`.
- **External USB drives (Linux):** add `compose.drives.yaml`. It mounts `/mnt` and `/media` of the host with `rslave` propagation, so drives plugged in after the start become visible too.
- **NAS:** Synology `/volume1/photo`, Unraid `/mnt/user/Photos` – see [docs/install.md](docs/install.md#nas-systems).
- **Read-only:** mount with `:ro` and switch off write permission for the source. KoalaSift then only analyses it.
- **Offline:** if a drive is unplugged, its source is shown as **Offline**. Index and decisions are kept, actions are locked, scans skip it. When it comes back – even under another mount path – KoalaSift recognises it by a small `.koalasift-id` file (writable folder sources) or by the file system id.
- **Mode "Preserve archive":** per source you choose **Clean up** (removed pictures move into the cleanup folder) or **Preserve archive**. In an archive nothing is ever moved, removed or deleted – suitable for a raw archive or an external drive. Duplicates, broken and weak pictures are only marked as **Skip**; the only change allowed is replacing a broken picture with a verified intact copy (the original goes into the hidden folder `.koalasift/replaced` of the same source, undoable). No cleanup folder and no `.koalasift-id` file is created there; `.koalasift/` only when you replace. New installations preselect this mode in the setup assistant; existing sources stay on **Clean up**. It is the basis of the *curated library*.
- **Curated library:** a folder of its own (also on another drive) that gets **real, verified copies** of the pictures worth keeping from the archive sources, in a new folder structure (e.g. `{year}/{date} {event}`, `{person}/…`; names safe for NTFS/exFAT and TVs, ` - ` instead of ` · `). Duplicates, broken pictures, pictures marked *Skip* and sure suggestions (memes, screenshots) are left out; unsure suggestions are listed to confirm. A **preview** shows number, size, free space and the structure before anything is written. Syncing again only adds what is new (by checksum, also from further sources), never overwrites copies changed in the library and does not bring back copies deleted there (**Restore missing** with a list first). If an original is replaced later, the unchanged copy is updated and the old one moves into the library's cleanup folder. Videos, Live Photo videos and `.xmp`/`.aae` files are copied along; sources are never written.
- **Video duplicates:** besides identical files (same checksum) KoalaSift finds *same content* videos – re-encoded, scaled, rotated or letterboxed copies with other dates and names (typical WhatsApp forwards) – by frame fingerprints at 10/30/50/70/90 % of the runtime. A side-by-side comparison shows folder, name, date, duration, resolution, codec and bitrate with playable previews; the suggestion keeps the highest resolution/bitrate, on a tie the oldest.
- **Cleanup folder:** by default each source has its own `_KoalaSift-Cleanup` folder on the same drive, so removing is a fast rename. Under *Settings → Storage* (and per source) a fixed folder inside `KS_ALLOWED_ROOTS` can be used instead, e.g. a central trash with a subfolder per source. On another drive files are copied, verified by checksum and only then removed. It must not lie inside a source, a library, an album export target or the data folder. When the location changes, existing contents can move along (preview first). Optionally KoalaSift empties the cleanup folders after N days (off by default; never in the dry run, only pictures it moved itself). Note for foreign drives: with a central folder, sorted-out pictures stay on the server.
- **Replaced originals:** when a picture is replaced (both modes), the broken original goes to the hidden folder `.koalasift/replaced/<date>/<number>/<path>` at the root of the same source – by hardlink on the same drive, otherwise copy + checksum – and the checked intact copy takes its place in one step. An external drive takes its originals along when unplugged; no original ever lands in the data folder. Per source an own folder can be chosen. *Cleanup → Replaced originals* lists them per source (unplugged drives marked) with restore, delete for good and retention. `.koalasift/` is never scanned. Read-only sources cannot replace. In Nextcloud, `.koalasift` is visible when hidden files are shown.
- **Remove source:** *Only hide* (marks and decisions stay stored) or *Delete all data of this source from KoalaSift*: index, thumbnails, faces and persons that occur only there, tags, decisions, action log and journal lines, album and library links (exported copies stay). A summary comes first; it works for unplugged drives; the files on the source are never touched. Older nightly backups and external server backups contain the data until they expire.

## Nextcloud

Only needed if you want to clean a **Nextcloud data directory directly** (the folder with `<user>/files/…`). For ordinary folders that Nextcloud does not manage, use the normal folder type.

1. Mount the Nextcloud data directory, e.g. `-v /mnt/ncdata:/photos` (or `KS_LIBRARY_HOST_PATH=/mnt/ncdata`).
2. Add a source of type **Nextcloud** and choose the Nextcloud user (one source per user). The cleanup folder is then `<user>/files/_KoalaSift-Cleanup`.
3. New folders and replacement copies get the owner of the Nextcloud files (normally `www-data`, 33:0). For this the container must start as root (the default – do not set `user:`); KoalaSift then drops root and keeps only the right to change owners.
4. Nextcloud notices changes in its data directory only after a file scan. The **Cleanup** page shows the matching `occ files:scan` command to copy (template: `KS_OCC_TEMPLATE`, default for Nextcloud AIO with the container `nextcloud-aio-nextcloud`). Optionally KoalaSift runs it via SSH (`KS_OCC_SSH_ENABLED`, `KS_OCC_SSH_TARGET`).

Moving files at file level gives them new Nextcloud file ids: shares, tags and comments of moved files are lost. Without a Nextcloud source none of this appears. Details: [docs/install.md#nextcloud](docs/install.md#nextcloud).

## Videos

KoalaSift reads videos together with the photos: `.mp4 .mov .m4v .3gp .avi .mkv .webm .mts`. A `.MOV`/`.MP4` next to a picture with the same name is the video part of a Live Photo and stays with its picture; it is not a video of its own.

Per video the scan stores length, resolution (rotation applied), frame rate, codec, recording date (from the video tags, else from names like `VID-20240101-WA0001`), SHA-256, a poster frame and the picture hashes of five frames (at 10, 30, 50, 70 and 90 %). Only the SHA-256 reads the whole file; the rest decodes a few frames. A video that cannot be read, or has decoding errors at its start or end, counts as broken.

- **Duplicates:** exact copies (same SHA-256) and similar ones (the five frames look alike and the length matches within 3 %, at least 1 s), e.g. a re-compressed copy sent via a messenger. The best copy is the one with the higher resolution and bit rate, then the original folder, then the oldest date.
- **Suggestions:** very short videos (under 3 s), screen recordings (by name or phone-screen format without camera data) and forwarded WhatsApp clips get their own reasons; the AI classification and face recognition use the poster frame.
- **Videos page:** grid with the length, filters, playback in the big view. Removing, the review basket, Undo, Restore and Delete permanently work as for photos.

The image contains FFmpeg for this; nothing has to be installed on the host. The browser plays the original file; most browsers play H.264/H.265 MP4 and MOV, other formats may only show the poster frame.

## Organize

The second part of the flow, after cleaning up: **Events**, **Albums** and **Folder structure** in the navigation.

- **Events:** KoalaSift groups the dated pictures of the selected folders into events. A new event starts after a gap of 4 hours or a jump of more than 50 km between GPS positions; groups of fewer than 3 pictures are not events (all three adjustable under **Settings**). Each event shows a cover, the period, the place (with the optional city list below), the people recognised in it and a scene such as *Beach* or *Wedding* (with the optional CLIP model). Rename an event; the name is kept when events are built again.
- **Suggested additions:** pictures **without date** (e.g. sent via WhatsApp) are suggested for an event with a confidence and the reasons: date in the file name, near-identical copy of a member, very similar picture, same people. Confirm or reject; KoalaSift remembers both.
- **Albums:** virtual collections; nothing is moved or copied. Create one from an event or from a selection (button **Add to album** in folder views), add and take out pictures. Export to Nextcloud/Immich is planned.
- **Folder structure:** sort the pictures of events into folders following a **template**, e.g. `{year}/{date} {event}` below a **base folder**. The preview lists every move and every skipped file (copies in backup folders, files already in place, name conflicts); nothing is overwritten. Applying moves the files as one batch that can be undone in the log. A dry run only shows the plan.

**City names** (optional): for places, download the GeoNames city list *cities15000* (~3 MB, CC BY 4.0) with the button on the Events page. It is stored in `/data/models/geonames` and can be deleted under **Settings → Models & storage**. Without it events have no place names; everything else works.

## Inbox and automatic scan

**Inbox** (navigation, with "X new"): every picture and video found since you last marked the inbox as seen, not reviewed yet. Review them from there, see which ones are already in your library (same content or very similar) and drag them into albums. On the first start of 0.14 everything already indexed counts as known.

**Automatic scan:** a scheduled incremental scan (default 03:30, Settings → Automatic scan). It only reads new and changed files and never changes anything. New installations have it switched on; installations updated from an older version keep it off until you switch it on. When you switch it on after today's time, the first run is the next night (never right away). It runs inside the worker container – no cron job or systemd unit on the host.

## Swipe view on the phone

On a phone KoalaSift opens the **swipe view**: one picture full screen. Swipe **right** = keep (take over), **left** = sort out (skip), **up** = choose an album from a bottom sheet, **tap** = information; an undo button takes the last step back. Filters: Inbox, All, Photos, Videos, Without album; videos play in place. The decisions are the same as on the PC: they go into the review basket, nothing is moved right away. Previews are loaded in phone size (1280 px) and only the next three ahead, so it also works over mobile data and a VPN. Desktop browsers start with the normal view; on the phone **Normal view** switches back (remembered per browser), and review mode has a **Swipe view** button.

## WebDAV sources and export

**Source:** Settings → Sources → **WebDAV source** (Nextcloud, other clouds, NAS). Enter the WebDAV address (Nextcloud: `https://<cloud>/remote.php/dav/files/<user>/<folder>`), the user and an **app password**; **Test connection** first. The password is stored encrypted in the data folder and is never shown or written to a log. No FUSE and no privileged container: KoalaSift lists the folders with PROPFIND and loads the pictures of the selected folders once into a mirror in the data folder (limit: setting `webdav_cache_gb`, default 50 GB); thumbnails and previews are made locally. The source shows the amount of data before the first scan. Interrupted downloads continue with the next scan.
New WebDAV sources start in **Keep & Curate** (nothing on the server is changed). In **Clean up** mode, sorted-out pictures are moved into the cleanup folder on the server with a WebDAV MOVE – journal and undo as for local files. Deleting for good, replacing broken pictures and writing dates into originals are not offered for WebDAV sources.

**Export target:** the album export can write into a WebDAV folder instead of a local one (Albums → Export → WebDAV). Every copy is uploaded, then checked by size and SHA-256; existing files are never overwritten.

Use `https://` – with `http://` the login is sent unencrypted (only in your own network or VPN).

## Content search

The search field at the top searches the **content** of pictures and videos: *beach*, *dog in the snow*, *birthday cake*, also in German (*Strand*, *Hund im Schnee*, *Geburtstagskuchen* – a built-in word list translates for the model). Results are sorted by similarity and can be filtered (photos/videos, year, source, only taken over) and dragged into albums. It uses the optional CLIP model (see [Optional AI features](#optional-ai-features)); the picture values are computed by the worker after each scan, the search itself runs on your server. **File names** are searched from the same page with the link **Search by file name instead**.

## What is analysed

KoalaSift is made of single analyses; **Settings → Analysis** switches each one on or off – for all sources or, marked *differs*, for one source only:

| Analysis | What it finds | Model | About per 1,000 pictures |
|---|---|---|---|
| Basics (always on) | file list, checksum, EXIF/date, thumbnails | – | 4 min |
| Exact duplicates | bit-identical copies | – | within the first pass |
| Similar pictures and series | resized/re-saved copies, series | – | seconds |
| Broken pictures | truncated/damaged files, replacement search | – | seconds |
| Failed shots | blurred, too dark, too bright | – | seconds |
| Junk pictures | memes, screenshots, documents | needs content search | seconds |
| Sensitive content | ID cards, statements … | needs OCR + content search | seconds |
| Text recognition (OCR) | text in suspicious pictures only | – (Tesseract in the image) | 1 min |
| Faces and persons | faces grouped into persons | OpenCV ~40 MB (InsightFace ~180 MB) | 6–7 min |
| Content search and tags | search by words, find similar, tags, best picture | CLIP ~150 MB | 2–3 min |
| Places | place names of events, offline | GeoNames ~3 MB | seconds |
| Date check | missing or implausible dates | – | within the first pass |
| Video analysis | duplicate videos, search in videos | needs content search | ~40 min per 1,000 videos |

Times are reference values for a small home server without GPU; after a run KoalaSift shows the measured rate. Dependencies are handled automatically (switching *Sensitive content* on also switches on OCR and the content search; switching the content search off also switches off what needs it). A switched-off analysis runs neither in a scan nor at night, its areas are greyed out with a button **Switch on in the settings**. Switching off asks whether to **keep** the results (default, only hidden) or **delete** them (with a confirmation; persons, names, marks and albums always stay). Switching on offers to **catch up** for the pictures already in the index – only this analysis, only what is missing. Before every manual scan a dialog shows the analyses of this run with their progress, the estimated time and memory; the choice there applies to this scan (or is saved as the default), the nightly scan uses the settings. New installations start with the preset **Recommended** (everything except the video analysis); an update keeps every analysis that ran so far and computes nothing again. Overview and statistics show each analysis with on/off, progress and last run.

## Learning detection, tags and similar pictures

**How the detection learns:** every answer to a suggestion is stored as an example – "is a meme" (Sort out) as well as "is not" (Keep, **Not a …** or key `N`). Keeping a picture in the suggestion list counts as a weak no. Examples belong to the checksum of the picture, so they survive renaming, moving and an index reset. For every category (memes, screenshots, documents, failed shots, sensitive pictures) the worker trains a small add-on model (logistic regression) on the CLIP picture vector and the existing features (camera EXIF, format, aspect ratio, sharpness, brightness, faces, the base model's rating): automatically after every 20 new answers and with **Learn now** (Settings → Learning detection). A model becomes active only with 30 examples and at least 5 on each side; until then the previous detection decides alone, afterwards both are mixed (75 % learned model). The accuracy shown is measured on examples the model did not see while training. **Reset** deletes the examples and the model of a category. The tab **Uncertain cases** in Suggestions shows the pictures the detection is least sure about first – an answer there (`Y`/`N`) teaches the most. Nothing is moved because of it; only the suggestions change.

**Find similar** (key `M` in the large view, button in review, albums, search and folders): the most similar pictures by CLIP vector, with a similarity control. Several selected pictures search for their common mean ("more of this kind"). Results can be dragged into albums (on the phone: **Add to album…**) or put into the review basket together.

**Tags:** every picture is compared with a word list of about 330 terms (English/German: beach, mountains, snow, dog, tractor, wedding …); the best 3–5 are stored. They appear in the detail view (removable one by one), work in search and filters and feed the album name suggestions ("Lisbon – Beach, May 2023"). Own terms in Settings → Automatic tags (`Mähdrescher = combine harvester`).

**Best picture:** in series and in groups of similar duplicates ★ marks the best picture with a short reason ("sharper, better exposed"). It weighs sharpness, exposure, resolution and an appeal value from the CLIP vector (compared with descriptions like "a sharp, well exposed photo") – no extra model.

**Search in videos** (Search → **Make videos searchable**): with low priority the worker computes a picture vector every 3 s (2–5 s, adjustable); the search then also finds places inside videos, and a click jumps there. The job can be paused and cancelled.

**Languages:** German search words are translated for the English CLIP model by a built-in word list (including all tags). A multilingual CLIP model would be several hundred MB and adds little for single words, so it is not offered.

## Phone and tablet

The interface adapts: on the phone (from 360 px) a **bottom bar** with Review, Clean up, Albums, Inbox and Menu, a compact header (mode and dry run stay visible), lists as cards, side panels as a **bottom sheet**, touch targets of at least 44 px, smaller previews and limited preloading. The swipe view is the default for reviewing. **Settings → View on this device** offers *Automatic / Mobile / Desktop* and, for tablets, *Swipe* or *Grid* (remembered per device).

## Sensitive pictures

A category under **Suggestions**: photos of **ID cards and passports**, **bank and credit cards**, **letters, invoices and documents**, **prescriptions** and **screenshots with passwords or codes**. CLIP finds candidates; the image contains **Tesseract OCR**, which checks them for keywords and for checked numbers (IBAN check digits, card numbers with a valid check digit, the machine readable zone of passports). Levels **certain** and **suspect**, thresholds adjustable. The recognised **text is never stored, logged or shown** – only the category and the number of hits.

Actions: **move to a protected folder** (you choose the folder; only in *Clean up* sources, with journal and undo; the dry run only shows the plan), **mark as sensitive** (in *Keep & Curate* sources this is the only action), **not sensitive**. Marked pictures are left out of the album export and the selection library unless you allow it; the export preview says how many.

## Map

**Off by default.** Switching it on first shows this notice: *"The map images are loaded from the internet (provider: …). Your IP address and the map area shown are transmitted. Your photos and their positions do not leave the server."* The map is active only after you confirm, and can be switched off at any time.

- Map images come from **OpenStreetMap** (following its tile usage policy: own User-Agent, cached for at least 7 days in `data/cache/tiles`, limit 200 MB) or from a **tile address of your own** (`https://…/{z}/{x}/{y}.png`). The KoalaSift server loads them – the provider sees the server, not your browser – and a dot in the map corner lights up while map data is loaded from the internet.
- Leaflet is part of KoalaSift (no script from outside). Positions are clustered; a click shows the picture and the place (offline with the GeoNames city list). **Select area** or **Select visible area** opens the pictures inside in review mode or drags them into an album. Filters as everywhere: photos/videos, year, source, only taken over.

## Home Assistant (MQTT)

Optional, **off by default** (Settings → MQTT): broker, port, user, password (stored encrypted), topic prefix (default `koalasift`), TLS, **Test connection**. With Home Assistant discovery KoalaSift appears as a device with the sensors *New in inbox*, *To review*, *Last scan*, *Last scan result*, *Scan running*, *Installed version*, *Available version*, *Last backup* and *Last KoalaSift data backup*. The state is sent when it changes and at least every 10 minutes (`<prefix>/state`, retained); after every scan an event follows on `<prefix>/event`. No picture content, file names or paths are ever sent.

Example automation (notification after the nightly scan when there is something new):

```yaml
automation:
  - alias: "KoalaSift: new pictures after the nightly scan"
    triggers:
      - trigger: mqtt
        topic: koalasift/event
    conditions:
      - condition: template
        value_template: "{{ trigger.payload_json.kind == 'scan_done' and trigger.payload_json.new > 0 }}"
    actions:
      - action: notify.mobile_app_my_phone
        data:
          title: "KoalaSift"
          message: "{{ trigger.payload_json.new }} new pictures in the inbox"
```

## Help, diagnostics and privacy

- **First-start tour** (skippable; again under **How it works**), **`?`** shows the keyboard shortcuts of the current page.
- **How it works:** what KoalaSift does, the flow *Scan → Review → Basket → Carry out*, what the database stores and what never happens, modes and dry run, undo and journal, the local models, and a **privacy list of every connection to other computers** with its switch and state (version check, map, WebDAV, MQTT, backup service, model downloads by button – nothing else, no telemetry).
- **Diagnostics:** read/write rights and free space per source and target (with a PUID/PGID hint), app and worker status, models, database check (`integrity_check`), age of the last scan and backup, external connections, **Copy report** (anonymous: no passwords, paths or names).
- **Index upkeep:** files moved outside KoalaSift (same checksum, new path) are recognised by the next scan – the entry moves along with its decisions instead of appearing twice; entries of a folder that disappeared no longer count as present. **Statistics → Index upkeep** finds entries whose file is gone ("Clean up" marks them missing, nothing is deleted). **Settings → Reset index** empties the index after a backup; choose what to keep (decisions, albums, persons); the journal, sources and settings always stay. No scan starts by itself.

## Optional AI features

The models are **not** part of the image. They are downloaded on first use (button on the page) into `/data/models` and can be deleted again under **Settings → Models & storage**. Everything else works without them.

| Feature | Model | Size | License |
|---|---|---|---|
| Suggestions, content search, sensitive pictures | CLIP ViT-B/32 (OpenAI), quantized ONNX export by Xenova | ~150 MB | MIT ([model card](https://huggingface.co/Xenova/clip-vit-base-patch32)) |
| People (default) | OpenCV Zoo YuNet + SFace (`face_detection_yunet_2023mar.onnx`, `face_recognition_sface_2021dec.onnx`) | ~39 MB | MIT / Apache-2.0 ([OpenCV Zoo](https://github.com/opencv/opencv_zoo)) |
| People (alternative) | InsightFace *buffalo_l* (`det_10g.onnx`, `w600k_r50.onnx`) | ~280 MB download, ~180 MB on disk | **Non-commercial research use only** ([InsightFace](https://github.com/deepinsight/insightface#license)) |
| Place names of events | GeoNames *cities15000* (city list, not a model) | ~3 MB download | CC BY 4.0 ([GeoNames](https://www.geonames.org/)) |

The text check of sensitive pictures uses **Tesseract OCR** (Apache-2.0, with German and English language data), which is part of the image.

All analysis runs locally on the CPU; no images leave your computer.

## Security

**KoalaSift is meant for your own computer or local network. Never expose it to the internet.** Whoever is logged in can move, replace and permanently delete photos.

- Use it in the LAN only, or from outside through a VPN (e.g. WireGuard) or a reverse proxy with access control (e.g. Traefik with an IP allow list, or Authentik). Set the proxy's IP in `KS_TRUSTED_PROXIES`.
- Login with an argon2 password hash and a signed session cookie (HttpOnly, SameSite=Strict, Secure over HTTPS); after 10 failed attempts per IP (30 in total) within 5 minutes, login is blocked for the rest of the 5 minutes.
- The container starts as root only to prepare the data folder, then drops to `PUID`/`PGID`. The web app keeps only the file capabilities `CHOWN`, `FOWNER` and `DAC_OVERRIDE` (needed for sources with different owners, e.g. Nextcloud or a USB drive), the scan worker only `DAC_OVERRIDE`. A write guard in the code allows changes only in writable sources, in selected and scanned folders and in the cleanup folder; never through symlinks.
- No fonts or scripts are loaded from external servers.

## Update, backup, uninstall

**Update:**

```bash
# docker run: pull, then remove and re-create the container with the same command as before
docker pull ghcr.io/szillm/koalasift:latest
docker rm -f koalasift
# Compose:
docker compose pull && docker compose up -d
```

**Backup:** `data/state` holds your decisions, sources, login and the action log – back it up. `index`, `thumbs`, `previews`, `models` and `cache` can be rebuilt.

**Own nightly backup:** KoalaSift backs up its own data every night at **03:15** (before the automatic scan; on by default, Diagnostics → Backup of the KoalaSift data): both databases through SQLite's online backup, the settings and the journal, as `koalasift-backup-<date>-<time>.tar.gz`. Stored passwords stay encrypted inside; the key (`data/state/secret.key`) is not part of it, so keep a copy of it with your normal backup if you want to restore on another machine. No thumbnails or caches. It keeps 7 daily and 4 weekly backups and only ever deletes its own files. The default folder is `data/backups` – better point it at a folder that is itself backed up, e.g. with `compose.backup.yaml`:

```bash
# .env
COMPOSE_FILE=compose.yaml:compose.backup.yaml      # split setup: compose.split.yaml:compose.split.backup.yaml
KS_BACKUP_HOST_PATH=/path/to/backups/koalasift      # must exist and be writable for PUID/PGID
```

**Restore:** Diagnostics → choose a backup → preview (date, entries, albums, persons) → type the confirm word → KoalaSift saves the current state first (`…-pre-restore`), restores and restarts. On the command line (the containers restart afterwards):

```bash
docker compose exec koalasift python -m koalasift.selfbackup list
docker compose exec koalasift python -m koalasift.selfbackup restore koalasift-backup-20270101-031500.tar.gz --yes
docker compose restart
```

**Forgotten password:**

```bash
docker exec -it koalasift python -m koalasift.auth reset-password     # docker run
docker compose exec koalasift python -m koalasift.auth reset-password # Compose (split: app)
```

`remove-user` instead of `reset-password` deletes the user; the setup page appears again.

**Uninstall:** first empty the cleanup folders (**Cleanup → Delete permanently**) or restore what you want to keep – they stay inside your picture folders. Then remove the container (`docker rm -f koalasift` or `docker compose down`), the image (`docker rmi ghcr.io/szillm/koalasift:latest`) and the data folder. KoalaSift creates nothing outside its data folder and your sources.

**Upgrading from a version with `_Aufräumen`:** older versions named the cleanup folder `_Aufräumen`. It is still recognised and used. To rename it everywhere (including all stored paths), run `docker exec -it koalasift python -m koalasift.cleanup_migrate` to see the plan and add `--apply` to do it (while no scan is running).

## FAQ

**A folder is missing in the folder tree.** Usually missing permissions, e.g. folders restored from a backup as root. KoalaSift shows a warning on the overview and the folders page with path, owner, permissions and reason, plus a `chown` command to copy. Run it on the host and repeat **Scan folders**. KoalaSift never changes permissions itself.

**The scan is slow.** The first scan reads every image completely (hashes, integrity). It runs in the background, can be paused and resumed, and later scans only look at new or changed files. The estimate on the overview is based on the speed of the last scan. Parallel workers and a read limit are in the **Settings**.

**Why does nothing happen when I remove images?** **Dry run** is on by default. Switch it off in the **Settings**.

**Where do removed images go?** Into `_KoalaSift-Cleanup/<date>/<original path>` at the top of their source. Nothing is deleted until you choose **Delete permanently**.

**How do I restore an image?** On the **Cleanup** page (**Restore**), or with **Undo** in the **Log**. You can also move the file back by hand.

**Are duplicates found across sources?** Yes. Duplicates and replacements for broken images are found across all sources; the filter at the top limits every view to one source.

**What about Live Photos?** A `.MOV`/`.MP4` file with the same name as the image always moves along.

**Which formats are supported?** Pictures: JPEG, PNG, HEIC/HEIF, WebP and GIF. Videos: MP4, MOV, M4V, 3GP, AVI, MKV, WebM and MTS (see [Videos](#videos)).

**Can I run several instances?** Yes: one folder (or env file) each, with its own `COMPOSE_PROJECT_NAME`, `KS_PORT` and `KS_DATA_HOST_PATH`.

## License

KoalaSift is free software under the **GNU Affero General Public License v3.0 or later**
(AGPL-3.0-or-later), see [LICENSE](LICENSE) and [NOTICE](NOTICE). In plain words:

- You may use KoalaSift for free, privately and commercially, study it, change it and pass it on.
- If you pass on KoalaSift or a modified version, or let others use a modified version over a
  network (e.g. as a hosted service), you must make its complete source code available to them
  under the same license. Every page links to the source code ("Source code" in the sidebar and
  under **Settings → About KoalaSift**); a modified version should point `KS_SOURCE_URL` to its own
  source.
- There is no warranty.

**Commercial license:** if the AGPL does not fit your use (e.g. you want to ship KoalaSift inside a
closed product), a commercial license is available on request – open an issue or contact
[@szillm](https://github.com/szillm) on GitHub.

**Model licenses:** the AI models are not part of this repository or the image and are only
downloaded when you start them. CLIP ViT-B/32 is MIT licensed, the default face model (OpenCV
YuNet + SFace) is MIT / Apache-2.0. The alternative InsightFace *buffalo_l* models are licensed for
**non-commercial research purposes only** (the InsightFace code itself is MIT). That fits a private
photo collection; for commercial use keep the default face model, or obtain a license from
InsightFace. All third-party components and their licenses are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Trademarks

"Koala", "KoalaSift" and the Koala logo are trademarks of szillm and are **not** covered by the
AGPL. You may redistribute the unmodified official KoalaSift; forks must use their own name and
logo. Details: [TRADEMARKS.md](TRADEMARKS.md).

## Contributing

Bug reports, ideas and pull requests are welcome – see [CONTRIBUTING.md](CONTRIBUTING.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md). Pull requests need a one-time agreement to the
[Contributor License Agreement](CLA.md): you keep the copyright of your work and allow the
maintainer to distribute it under the AGPL and other licenses. Security issues: see
[SECURITY.md](SECURITY.md).
