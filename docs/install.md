Deutsch: [install.de.md](install.de.md)

# KoalaSift – installation and operation guide

This guide covers the details. The short version is in the [README](../README.md). Terms used in the interface: [glossary](glossary.md).

- [Requirements and resources](#requirements-and-resources)
- [Option 1: docker run](#option-1-docker-run)
- [Option 2: Docker Compose](#option-2-docker-compose)
- [Option 3: Docker Desktop (Windows, macOS)](#option-3-docker-desktop-windows-macos)
- [NAS systems](#nas-systems)
- [Advanced: two containers](#advanced-two-containers)
- [Building the image yourself](#building-the-image-yourself)
- [First-run setup](#first-run-setup)
- [Sources: folders and drives](#sources-folders-and-drives)
- [Organize](#organize)
- [The cleanup folder](#the-cleanup-folder)
- [Nextcloud](#nextcloud)
- [AI models](#ai-models)
- [Network, reverse proxy and security](#network-reverse-proxy-and-security)
- [All settings](#all-settings)
- [Update](#update)
- [Backup](#backup)
- [Password reset](#password-reset)
- [Upgrading from `_Aufräumen`](#upgrading-from-_aufräumen)
- [Uninstall](#uninstall)
- [Troubleshooting](#troubleshooting)
- [Third-party components](#third-party-components)

## Requirements and resources

- Docker: on Linux Docker Engine with Compose v2, on Windows/macOS [Docker Desktop](https://www.docker.com/products/docker-desktop/). Images exist for `linux/amd64` and `linux/arm64` (e.g. a Raspberry Pi 4/5 with a 64-bit system).
- **Memory:** 4 GB for the container are recommended (the default limit in `compose.yaml`, `KS_MEM=4g`). The web interface alone needs about 1 GB; scans and especially face recognition need more (about 0.5 GB per parallel face process, 3 by default, adjustable in the settings). With 2 GB it works for scans without the AI features.
- **CPU:** any modern CPU. The scan uses 4 parallel workers by default; the number and the CPU priority are in **Settings → Scan**. `compose.split.yaml` can also set hard CPU limits.
- **Disk space** for the data folder: about 30–60 KB per image or video for thumbnails and previews (the preview cache is limited to 10 GB by default, adjustable in the settings), plus about 350 MB if you download both AI models.
- **Internet** only for pulling the image and, once, for downloading the AI models (only when you start that).

## Option 1: docker run

```bash
docker run -d --name koalasift -p 8765:8765 \
  -e PUID=1000 -e PGID=1000 \
  -v /path/to/your/photos:/photos \
  -v ./koalasift-data:/data \
  ghcr.io/szillm/koalasift:latest
```

- On older Docker versions that do not accept relative paths in `-v`, use `$PWD/koalasift-data` instead of `./koalasift-data`.
- `PUID`/`PGID`: run `id` on Linux to see your ids. Without them KoalaSift uses the owner of the picture folder.
- Useful additions: `--restart unless-stopped`, `--memory 4g`, `-e TZ=Europe/Berlin`, `-e KS_DEFAULT_LANGUAGE=en`.
- `-p 8765:8765` listens on all network interfaces of the host. For this computer only: `-p 127.0.0.1:8765:8765`; for one LAN address: `-p 192.168.1.10:8765:8765`.
- Read-only picture folder: `-v /path/to/your/photos:/photos:ro`.
- More folders: mount each at its own container path and allow it, e.g. `-v /path/to/archive:/archive -e KS_ALLOWED_ROOTS=/photos,/archive`. Then add it as a source in the web interface.

## Option 2: Docker Compose

```bash
mkdir koalasift && cd koalasift
curl -fsSLO https://raw.githubusercontent.com/szillm/koalasift/main/compose.yaml
curl -fsSL  https://raw.githubusercontent.com/szillm/koalasift/main/.env.example -o .env
nano .env
chmod 600 .env
docker compose up -d
```

In `.env` set at least:

| Variable | Example | Meaning |
|---|---|---|
| `KS_LIBRARY_HOST_PATH` | `/path/to/your/photos` | Your picture folder, mounted as `/photos` |
| `PUID`, `PGID` | `1000` | User and group KoalaSift runs as |
| `KS_BIND_IP` | `127.0.0.1` or `192.168.1.10` | Address of the web interface: this computer only, or the computer's LAN address |
| `KS_PORT` | `8765` | Port of the web interface |

Everything KoalaSift stores goes into `./data` next to `compose.yaml` (`KS_DATA_HOST_PATH`); there are no named volumes. The service is called `koalasift`, so commands look like `docker compose exec koalasift …`.

> Never load `.env` with `source` into a shell: values with spaces would be executed as commands.

**Several instances** side by side (e.g. two separate collections): one folder (or env file via `KS_ENV_FILE`) each, with its own `COMPOSE_PROJECT_NAME`, `KS_PORT` and `KS_DATA_HOST_PATH`.

## Option 3: Docker Desktop (Windows, macOS)

1. Install Docker Desktop and start it once.
2. Download "Source code (zip)" from the [releases page](https://github.com/szillm/koalasift/releases) and unpack it to a permanent place, e.g. `Documents\KoalaSift`. KoalaSift keeps its data there (`data/`).
3. Start it:
   - **Windows:** double-click `start-koalasift.bat`.
   - **macOS:** double-click `start-koalasift.command`.
4. On first start the script creates `.env` and opens it. Enter your picture folder at `KS_LIBRARY_HOST_PATH` and save. Always use forward slashes: `C:/Users/Name/Pictures`, `/Users/name/Pictures`, external drives `D:/Photos` or `/Volumes/Photos`.
5. On macOS run the script again afterwards; on Windows it continues after you close Notepad.
6. The script pulls the image the first time, starts KoalaSift and opens `http://localhost:8765`.

Stop it with `stop-koalasift.bat` / `stop-koalasift.command`. Your data stays.

Notes:

- **Windows SmartScreen** may warn on the first double-click: "More info" → "Run anyway".
- **macOS:** if the script "cannot be opened": right-click → *Open* → *Open*. If it is not executable, run `chmod +x *.command` once in the KoalaSift folder.
- **File sharing:** on macOS, `/Users` and `/Volumes` are shared with Docker by default. For pictures elsewhere, add the folder in Docker Desktop under *Settings → Resources → File sharing*. On Windows with the WSL 2 backend, all drives are available.
- **Memory:** give Docker Desktop at least 4 GB (*Settings → Resources*).
- **Other devices:** by default KoalaSift is only reachable on this computer. For other devices in your home network set `KS_BIND_IP` to the computer's LAN address and read [Security](#network-reverse-proxy-and-security).

## NAS systems

### Synology (Container Manager)

1. Create a folder for KoalaSift, e.g. `/volume1/docker/koalasift`.
2. Find the ids of your DSM user (via SSH: `id`; the first user created usually has `1026`, the group `users` has `100`).
3. In **Container Manager → Project → Create**, choose the folder and paste this compose file:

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

4. Open `http://<NAS IP>:8765`.

If Synology Photos indexes the same folder, let it re-index after cleaning up.

### Unraid

Use the Docker Compose Manager plugin with a compose file like the one above, or add the container in the Docker tab (*Add Container*) with:

| Field | Value |
|---|---|
| Repository | `ghcr.io/szillm/koalasift:latest` |
| Port | container `8765` → host `8765` |
| Path | `/mnt/user/Photos` → `/photos` |
| Path | `/mnt/user/appdata/koalasift` → `/data` |
| Variables | `PUID=99`, `PGID=100` (Unraid's default `nobody:users`) |

### Other systems

Any Docker host works the same way: mount the picture folder as `/photos` and a data folder as `/data`, set `PUID`/`PGID` to the owner of your pictures.

## Advanced: two containers

`compose.split.yaml` runs the web app (`app`) and the scan worker (`worker`) as separate containers. The worker mounts the pictures read-only and gets its own limits (`KS_APP_MEM=1g`, `KS_APP_CPUS=1`, `KS_WORKER_MEM=3g`, `KS_WORKER_CPUS=4` by default). The picture folder is mounted as `/library` there, so use `KS_ALLOWED_ROOTS=/library,…`.

```ini
COMPOSE_FILE=compose.split.yaml
# with external drives:
# COMPOSE_FILE=compose.split.yaml:compose.split.drives.yaml
```

Commands then use the service `app`, e.g. `docker compose exec app python -m koalasift.auth reset-password`.

## Building the image yourself

Clone the repository, then:

```bash
docker compose -f compose.yaml -f compose.build.yaml up -d --build
```

or put `COMPOSE_FILE=compose.yaml:compose.build.yaml`, `KS_IMAGE=koalasift` and `KS_IMAGE_TAG=local` into `.env` (split setup: `compose.split.build.yaml`). Remove the build cache later with `docker builder prune`.

## First-run setup

1. Open `http://<IP>:8765`. The **first-run setup** asks for a user name and password (at least 10 characters). Only an argon2 hash is stored in `data/state/auth.json`. The page is shown only as long as no user exists – and until then anyone who reaches KoalaSift can open it, so create the user right away. The language (EN/DE) can be switched on this page.
2. The **setup assistant** explains the workflow and suggests `/photos` as the first source: choose a name, the role (**Original** for your main collection, **Backup** for folders with copies) and whether KoalaSift may write there. It also explains the **Dry run**. You can skip it and add sources later under **Folders → Sources**.
3. **Scan folders** lists the folder tree (fast, no image analysis). Choose folders with the checkboxes (subfolders included), set roles or exclude folders, then start the **Scan**.
4. Work through **Broken images**, **Duplicates**, **Suggestions**, **People** or **Review mode**. Decisions are collected in the **Review basket** and applied when you say so.
5. While **Dry run** is on (default), actions are only simulated. Switch it off under **Settings**; before the first real change KoalaSift reminds you to make a backup.

## Sources: folders and drives

A **Source** is a folder or drive KoalaSift works on. One instance can handle several sources at once; duplicates and replacements for broken images are found across all of them. The filter at the top limits every view to one source, and every path is shown with its source name.

**Managing sources:** **Folders → Sources**. Per source: name, folder (via folder browser), type (**Folder**, or **Nextcloud** with a user), default role (Original/Backup) and write permission. Sources must not overlap. Removing a source only makes KoalaSift forget its index and open decisions; files, log and cleanup folder stay untouched.

**Allowed areas:** the folder browser only offers folders below `KS_ALLOWED_ROOTS` (container paths, comma separated). The picture folder (`/photos`) is always allowed. System folders such as `/`, `/etc`, `/usr`, `/data`, `/proc` or `/home` themselves are always refused. To add another folder:

1. mount it into the container at its own path, e.g. `/archive`;
2. append that path to `KS_ALLOWED_ROOTS`;
3. add it in the web interface.

With Compose, use a `compose.override.yaml` next to `compose.yaml` (Compose loads it automatically unless `COMPOSE_FILE` is set; then append `:compose.override.yaml`):

```yaml
services:
  koalasift:
    volumes:
      - /path/to/archive:/archive
```

and in `.env`: `KS_ALLOWED_ROOTS=/photos,/archive`. Then `docker compose up -d`.

**External USB drives (Linux):** `compose.drives.yaml` mounts `/mnt` and `/media` of the host with `rslave` propagation, so drives that are plugged in or mounted after the start also appear in the container. In `.env`:

```ini
COMPOSE_FILE=compose.yaml:compose.drives.yaml
KS_ALLOWED_ROOTS=/photos,/mnt,/media
```

If you build yourself: `COMPOSE_FILE=compose.yaml:compose.build.yaml:compose.drives.yaml`. Other host paths: `KS_MNT_HOST_PATH`, `KS_MEDIA_HOST_PATH`. On Windows/macOS, mount an external drive like any folder (`D:/Photos`, `/Volumes/Photos`).

**Read-only sources:** mount the folder with `:ro` and switch off the write permission of the source. KoalaSift analyses it and uses it, for example, as the source of intact copies, but never changes it. Copies in a read-only source cannot be removed.

**Mode "Preserve archive":** next to **Clean up** (the default for existing sources) a source can be set to **Preserve archive** (preselected in the setup assistant of new installations). KoalaSift then refuses every move, removal and permanent deletion in that source, also through bulk rules, the review basket and the folder structure; such pictures are only marked as **Skip** (they stay in the "To remove" column of the review basket, which is labelled accordingly). Replacing a broken picture with a verified intact copy stays possible if the source is writable: the replacement is written next to the original and renamed over it in one step, the original bytes are kept in `/data/replaced/`; the **Cleanup** page lists them in their own section (**Originals kept from archive sources**) with **Restore original**, which works like **Undo** in the log. Undo and restoring from an existing cleanup folder are allowed too – they never remove anything. Mount an archive drive read-only (`:ro`) if not even replacements should be possible.

**Curated library:** the page **Curated library** (under *Organize*) writes copies of the pictures worth keeping from the archive sources into a target folder of its own. The target must lie below an allowed area (`KS_ALLOWED_ROOTS`, e.g. a second drive mounted like an extra source, see above) and must be writable for the app container; it must not lie inside an archive source and must not contain a source. If it lies inside a Nextcloud source, it is excluded from scanning and only that folder is queued for `occ files:scan`. Copies are written to a temporary name, synced to disk, checked by SHA-256 and then renamed; modification times are kept, owner = owner of the target folder. The global **dry run** also applies: with it on, **Sync library** only shows the preview. Per-file records (source path, checksum, copy) live in the state database, so a copy can be traced back to its original(s) and vice versa.

**Offline sources:** if a source is not mounted (drive unplugged), it is shown as **Offline**. Index, thumbnails and decisions are kept, actions on its images are locked, and scans skip it – nothing counts as "gone". When it comes back, KoalaSift recognises it, even under another mount path: by the small file `.koalasift-id` that it puts into writable folder sources, otherwise by the file system id of the drive.

**Owners and permissions:** new folders and replacement copies get the owner from `PUID`/`PGID` (without them: the owner of the neighbouring files); in Nextcloud sources the owner of the Nextcloud files. On NTFS/exFAT/SMB without Unix permissions KoalaSift simply skips setting owners; everything else works the same.

**Missing permissions:** if **Scan folders** or the scan finds folders or images it cannot read, a warning appears on the overview and the folders page instead of silently leaving them out. Each entry shows path, owner, permissions and reason – "skipped" (KoalaSift itself cannot read it; it is missing from the folder tree and the index) or "wrong owner" (KoalaSift can read it, but the owner of the source or Nextcloud cannot) – plus a `chown` command to copy. Run it on the host (not in the container), then repeat **Scan folders**. KoalaSift never changes permissions by itself.

## Videos

Videos (`.mp4 .mov .m4v .3gp .avi .mkv .webm .mts`) are scanned together with the photos; there is no setting to switch this on. The image contains FFmpeg (`ffmpeg`, `ffprobe`) for reading them, nothing is installed on the host. Per video the scan reads the metadata, decodes a poster frame, five frames for the duplicate search and the first and last seconds for the integrity check, and computes the SHA-256 (the only step that reads the whole file). A video takes about as long as a few photos; very large files mostly cost the time to read them once.

The `.MOV`/`.MP4` part of a Live Photo (same name as a picture in the same folder) stays a companion of the picture and is not listed as a video. Videos are played by the browser from the original file (`/api/original/…`, with HTTP range requests, so seeking works); a reverse proxy must pass the `Range` header (all common ones do). Formats the browser cannot play show the poster frame.

## Organize

**Events**, **Albums** and **Folder structure** work on the scanned pictures of the selected folders; building events reads only the index (plus the GPS position of pictures scanned by an older version, read once with ExifTool).

- **Events** are built with the button on the Events page (job "Build events"); build them again after a scan. Splitting: a gap of `events_gap_hours` (default 4 h) or a GPS jump of `events_gps_km` (default 50 km); fewer than `events_min_items` pictures (default 3) are no event. All three are under **Settings → Events**. Copies of the same picture appear once. Titles you give and confirmed or rejected suggestions are kept when events are rebuilt.
- **Albums** are stored in the state database only (`data/state`); files are not touched.
- **Folder structure** moves files only inside one writable source, below a base folder that is selected for the scan and not the cleanup folder. Placeholders of the template: `{year}`, `{month}`, `{date}`, `{event}`, `{place}`. Skipped: copies in folders with the role Backup, read-only sources, files already in place, and name conflicts (an existing file is never overwritten). Live Photo companions move along. The batch is logged and can be undone in the **Log**; folders that become empty are left in place. New folders appear in the folder tree after the next **Scan folders**. With Nextcloud sources, run the `occ files:scan` command shown on the **Cleanup** page afterwards.

**Place names:** the button **Download place names** on the Events page downloads GeoNames *cities15000* (~3 MB zip, CC BY 4.0, © GeoNames) and stores a compact copy in `data/models/geonames` (~1 MB); delete it under **Settings → Models & storage**. An event gets the nearest city within 50 km of the centre of its GPS positions. `KS_GEONAMES_URL` sets a different download address (e.g. a local mirror).

## The cleanup folder

- Removing an image never deletes it. It is moved to `_KoalaSift-Cleanup/<date>/<original path>` at the top of its source (Nextcloud: `<user>/files/_KoalaSift-Cleanup`). The name is the same in every language.
- The cleanup folder lies on the same drive as its source, so removing is a fast rename that keeps owner, permissions and modification time.
- Replacing a broken image with a copy from another drive copies the file; the broken original goes into the cleanup folder of its own source.
- Live Photos: a `.MOV`/`.MP4` file with the same name moves along.
- On the **Cleanup** page you see everything in the cleanup folder with origin, reason, time and size. **Restore** moves images back; **Delete permanently** empties the folder (with a double confirmation). In dry run mode the page shows the planned moves instead.
- Every action is written to the action log (`data/state/journal`, JSON lines; exportable as CSV) before and after it runs, and can be undone from the **Log**.
- Every file action is checked: only inside writable sources, only in selected and scanned folders or in the cleanup folder, never through symlinks.

`KS_CLEANUP_DIRNAME` sets a different fixed folder name; normally you do not need it.

## Nextcloud

**When is it useful?** When your photos live in Nextcloud and you want to clean the Nextcloud **data directory** directly on the server (the folder that contains `<user>/files/…`). For ordinary picture folders that Nextcloud does not manage, use the normal folder type and ignore this section.

1. **Mount the data directory**, e.g. for Nextcloud AIO with the data directory `/mnt/ncdata`:
   `-v /mnt/ncdata:/photos` (or `KS_LIBRARY_HOST_PATH=/mnt/ncdata` with Compose). You can also mount it at another path and add that path to `KS_ALLOWED_ROOTS`.
2. **Add a source of type Nextcloud** (setup assistant or **Folders → Sources**), choose the data directory and the Nextcloud user. KoalaSift recognises a data directory and lists its users. Add one source per user. KoalaSift then works inside `<user>/files/` and uses `<user>/files/_KoalaSift-Cleanup`.
3. **Owner:** new folders and replacement copies get the owner of the Nextcloud files (normally `www-data`, 33:0). The container must start as root for this – the default; do not set `user:` in compose or `--user` with `docker run`. After the start KoalaSift drops root and keeps only the capabilities to change owners and to read and write folders of other users.
4. **Let Nextcloud know:** Nextcloud notices changes in its data directory only after a file scan. After changes, the overview points to the **Cleanup** page, which shows the matching `occ files:scan` command for the affected folders. Copy it, run it on the Nextcloud host and mark it as done.
   - The command comes from `KS_OCC_TEMPLATE`; `{path}` is filled in. The default fits Nextcloud AIO:
     `docker exec --user www-data nextcloud-aio-nextcloud php occ files:scan --path="{path}"`
     For other installations adjust it, e.g. `docker exec --user www-data <your nextcloud container> php occ files:scan --path="{path}"` or `sudo -u www-data php /var/www/nextcloud/occ files:scan --path="{path}"`.
   - **Optional SSH:** with `KS_OCC_SSH_ENABLED=true` and `KS_OCC_SSH_TARGET=user@192.168.1.10`, a button **Run via SSH** runs the commands on that host. Put the private key at `data/state/ssh/id_ed25519` (or set `KS_OCC_SSH_KEY`) and its public key into the target user's `authorized_keys`.
5. **Caveat:** moving files at file level gives them new Nextcloud file ids. Shares, tags and comments of moved files are lost.

Without a Nextcloud source, none of this (occ command, owner 33:0) appears.

*Older configuration:* `KS_LAYOUT=nextcloud` with `KS_NC_USERS=alice,bob` still creates the Nextcloud sources automatically on the first start; new installations add them in the web interface.

## AI models

Both AI features are optional and run locally on the CPU. The models are **not** part of the repository or the image. They are downloaded on first use (button on the **Suggestions** or **People** page) into `data/models` and can be deleted again under **Settings → Models & storage**.

| Feature | Model | Size | License |
|---|---|---|---|
| Suggestions | CLIP ViT-B/32 (OpenAI), quantized ONNX export by Xenova (`data/models/clip`) | ~150 MB | MIT |
| People (default) | OpenCV Zoo YuNet + SFace: `face_detection_yunet_2023mar.onnx`, `face_recognition_sface_2021dec.onnx` (`data/models/opencv_face`) | ~39 MB | MIT / Apache-2.0 |
| People (alternative) | InsightFace *buffalo_l*: `det_10g.onnx`, `w600k_r50.onnx` (`data/models/buffalo_l`) | ~280 MB download, ~180 MB on disk | **Non-commercial research use only** |

The face model is chosen under **Settings → People**. New installations use OpenCV YuNet + SFace (free licence); installations that already use InsightFace keep it. Faces of the two models cannot be compared: switching removes the detected faces, and the next **Detect faces** run finds them again with the new model. Names and marks stay; faces found again at the same place keep their person, the rest is grouped again. Videos are searched on the poster frame (and two more frames if it shows no face).

The InsightFace code is MIT licensed, but its pre-trained models are not. For a private photo collection that fits; for commercial use keep the OpenCV model, or obtain a license from InsightFace. All other features work without a face model.

Download sources can be changed with `KS_CLIP_MODEL_URL`, `KS_FACE_MODEL_URL`, `KS_FACE_CV_DET_URL` and `KS_FACE_CV_REC_URL` (e.g. for a local mirror).

## Network, reverse proxy and security

**KoalaSift belongs in your own network, never unprotected on the internet.** Whoever is logged in can move, replace and permanently delete photos.

- Compose default: `KS_BIND_IP=127.0.0.1` – reachable only from the same computer. For the home network, set the computer's LAN address; do not forward the port in your router.
- From outside: only through a VPN (e.g. WireGuard) or a reverse proxy with access control (e.g. an IP allow list, or an authentication service such as Authentik).
- Behind a reverse proxy, put the proxy's IP into `KS_TRUSTED_PROXIES`, otherwise `X-Forwarded-*` headers are ignored. KoalaSift uses only relative URLs and polling; no special proxy settings are needed.

Example for Traefik (file provider), allowing only LAN and VPN:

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

**Login:** argon2id password hash, signed session cookie (HttpOnly, SameSite=Strict, Secure over HTTPS), valid for `KS_SESSION_HOURS` (default 7 days). Changing the password logs out all sessions. After 10 failed attempts per IP or 30 in total within 5 minutes, login is blocked for the rest of the 5 minutes. Change the password under **Settings → Account**.

**Container:** the container starts as root only to make the data folder writable, then drops to `PUID`/`PGID`. The web app keeps exactly three file capabilities – `CAP_CHOWN`, `CAP_FOWNER`, `CAP_DAC_OVERRIDE` – so it can write correctly into sources with different owners (Nextcloud, a USB drive of another user); the scan worker only reads and keeps `CAP_DAC_OVERRIDE`. What may be changed is decided by the write guard in the code. No fonts or scripts are loaded from external servers.

## All settings

Set them with `-e` (`docker run`) or in `.env` (Compose). Settings such as dry run, parallel workers, thresholds and language are in the web interface under **Settings**.

**General**

| Variable | Default | Meaning |
|---|---|---|
| `PUID`, `PGID` | owner of the picture folder | User and group id KoalaSift runs as; owner of new and moved files in folder sources (like linuxserver.io images). `KS_FILE_UID`/`KS_FILE_GID` are older names for the same thing |
| `TZ` | `Etc/UTC` | Time zone |
| `KS_DEFAULT_LANGUAGE` | – | `en` or `de`. Without it: the browser language, otherwise English. Users switch EN/DE on the login page and in the settings; the choice is saved per user |
| `KS_ALLOWED_ROOTS` | the picture folder | Container paths below which sources may be added, comma separated. System folders are never allowed |
| `KS_MODE` | `all` | `all`: web app and worker in one container; `app` / `worker`: one process per container (`compose.split.yaml`) |
| `KS_TRUSTED_PROXIES` | – | IPs of reverse proxies whose `X-Forwarded-*` headers are trusted, comma separated |
| `KS_SESSION_HOURS` | `168` | Length of a login session in hours |
| `KS_SECRET_KEY` | generated | Key for session cookies; by default created once in `data/state/secret.key` |
| `KS_CLEANUP_DIRNAME` | `_KoalaSift-Cleanup` | Fixed name of the cleanup folder (optional; disables the recognition of `_Aufräumen`) |
| `KS_LIBRARY_NAME` | last part of the path | Display name of the first source when it is taken over automatically from an older installation |

**Compose** (used in `compose*.yaml`, not inside the container)

| Variable | Default | Meaning |
|---|---|---|
| `KS_LIBRARY_HOST_PATH` | – (required) | Picture folder on the host, mounted as `/photos` (split: `/library`) |
| `KS_DATA_HOST_PATH` | `./data` | Data folder on the host |
| `KS_BIND_IP`, `KS_PORT` | `127.0.0.1`, `8765` | Address and port of the web interface |
| `KS_IMAGE`, `KS_IMAGE_TAG` | `ghcr.io/szillm/koalasift`, `latest` | Image and version |
| `KS_MEM` | `4g` | Memory limit (`compose.yaml`) |
| `KS_APP_MEM`, `KS_APP_CPUS`, `KS_WORKER_MEM`, `KS_WORKER_CPUS` | `1g`, `1`, `3g`, `4` | Limits in `compose.split.yaml` |
| `KS_MNT_HOST_PATH`, `KS_MEDIA_HOST_PATH` | `/mnt`, `/media` | Host folders for `compose.drives.yaml` |
| `KS_BACKUP_HOST_PATH` | – | Host folder for KoalaSift's own backup (`compose.backup.yaml`, mounted as `/backups`) |
| `KS_BACKUP_DIR` | – (`data/backups`) | Backup folder inside the container; set by `compose.backup.yaml` |
| `COMPOSE_PROJECT_NAME` | folder name | Name of the instance |
| `COMPOSE_FILE` | `compose.yaml` | Which compose files to combine |
| `KS_ENV_FILE` | `.env` | Other env file (several instances in one folder) |

**Nextcloud** (only for Nextcloud sources)

| Variable | Default | Meaning |
|---|---|---|
| `KS_OCC_TEMPLATE` | Nextcloud AIO command | Command shown on the Cleanup page; `{path}` is filled in |
| `KS_OCC_SSH_ENABLED` | `false` | Allow running the command via SSH |
| `KS_OCC_SSH_TARGET` | – | SSH target, e.g. `user@192.168.1.10` |
| `KS_OCC_SSH_KEY` | `/data/state/ssh/id_ed25519` | Private key for SSH |
| `KS_LAYOUT`, `KS_NC_USERS` | `folder`, – | Older configuration: `nextcloud` plus a user list creates Nextcloud sources on first start |

**AI models**

| Variable | Meaning |
|---|---|
| `KS_CLIP_MODEL_URL` | Other download address for the CLIP model |
| `KS_FACE_MODEL_URL` | Other download address for the InsightFace face model (`buffalo_l.zip`) |
| `KS_FACE_CV_DET_URL`, `KS_FACE_CV_REC_URL` | Other download addresses for the OpenCV face models (YuNet, SFace; the sha256 must match) |
| `KS_GEONAMES_URL` | Other download address for the GeoNames city list (`cities15000.zip`) |

## Update

```bash
# docker run
docker pull ghcr.io/szillm/koalasift:latest
docker rm -f koalasift
docker run -d --name koalasift ...    # same command as before

# Docker Compose (also Docker Desktop: in a terminal in the KoalaSift folder)
docker compose pull && docker compose up -d
```

Your data folder stays; index and decisions are kept. New versions are listed in the [CHANGELOG](../CHANGELOG.md). With a fixed version (`KS_IMAGE_TAG=0.10.0`) change the tag to update.

## Backup

| Folder | Contents | Back up? |
|---|---|---|
| `data/state` | decisions, sources, folder selection, login, settings, action log (`journal/`) | **yes** |
| `data/index` | scan results | no, can be rebuilt by a scan |
| `data/thumbs`, `data/previews` | thumbnails and previews | no |
| `data/models` | downloaded AI models | no, can be downloaded again |
| `data/cache`, `data/logs` | caches, logs | no |

Keep the backup private: `data/state` contains the password hash and the session key.

### KoalaSift's own nightly backup

Every night at 03:15 (Diagnostics → *Backup of the KoalaSift data*; on by default, time adjustable) KoalaSift writes `koalasift-backup-YYYYMMDD-HHMMSS.tar.gz` with both databases (SQLite online backup, consistent while the app runs), the settings and the journal. Not included: thumbnails, previews, caches, models and the key `data/state/secret.key` – stored passwords stay encrypted in the archive and can only be read again with that key. Retention: 7 daily + 4 weekly; manual and `pre-restore`/`pre-reset` backups: the last 5. Only files named like this are ever deleted.

Target folder, in this order: the setting in Diagnostics, `KS_BACKUP_DIR`, `data/backups`. The default lies inside the data folder; point it at a folder that is itself backed up (NAS share, second disk) with the optional compose file:

```bash
# .env
COMPOSE_FILE=compose.yaml:compose.backup.yaml      # split: compose.split.yaml:compose.split.backup.yaml
KS_BACKUP_HOST_PATH=/srv/backups/koalasift          # create it first, writable for PUID/PGID
```

**Restore** in Diagnostics: choose a backup, check the preview (date, entries, albums, persons), type the confirm word. The current state is saved first as `…-pre-restore.tar.gz`, then the databases are replaced and app and worker restart. Journal files are only added, never shortened. From the command line:

```bash
docker compose exec koalasift python -m koalasift.selfbackup list
docker compose exec koalasift python -m koalasift.selfbackup create
docker compose exec koalasift python -m koalasift.selfbackup restore <file> --yes
docker compose restart
```

## MQTT, map and outbound connections

KoalaSift makes no connection to other computers unless you switch it on. The page *How it works → Privacy* lists all of them with their state: the version check (GitHub, daily, asked on first start), the map (tiles from OpenStreetMap or your own tile server, loaded by the KoalaSift server; off until you confirm the notice), WebDAV sources and export targets, MQTT (off by default), the API of a backup service (optional) and model downloads (only by button). MQTT needs a broker reachable from the container (host, port, optional TLS); see the README for the Home Assistant sensors and an example automation.

## Password reset

```bash
# docker run
docker exec -it koalasift python -m koalasift.auth reset-password
# Docker Compose (split setup: app instead of koalasift)
docker compose exec koalasift python -m koalasift.auth reset-password
```

Other commands: `remove-user` deletes the user (the setup page appears again), `status` shows whether a user exists. Resetting the password logs out all sessions.

## Upgrading from `_Aufräumen`

Older versions named the cleanup folder `_Aufräumen`. KoalaSift still recognises an existing folder with that name and keeps using it. To rename it to `_KoalaSift-Cleanup` in every source and update every stored path (index, decisions, action log for undo):

```bash
docker exec -it koalasift python -m koalasift.cleanup_migrate           # show what would change
docker exec -it koalasift python -m koalasift.cleanup_migrate --apply   # rename
```

(Compose: `docker compose exec koalasift …`.) Run it only while no scan or other job is running. It is not available while `KS_CLEANUP_DIRNAME` is set. If a source already has a `_KoalaSift-Cleanup` folder, move its contents by hand first.

## Uninstall

1. **Cleanup folders first:** removed images stay in `_KoalaSift-Cleanup` inside your sources. Restore what you want to keep and use **Cleanup → Delete permanently**, or delete the folders yourself later.
2. **Container and image:**

   ```bash
   # docker run
   docker rm -f koalasift
   docker rmi ghcr.io/szillm/koalasift:latest
   # Docker Compose
   docker compose down --rmi all --remove-orphans
   ```

3. **Data folder:** delete `koalasift-data` (or the KoalaSift folder with `data/`). Everything in it stays deletable by your user without `sudo`, including the downloaded models and caches.

KoalaSift creates no named volumes, services or cron jobs. Besides the data folder, only the cleanup folders and the small `.koalasift-id` files remain in your sources; you can delete them.

## Troubleshooting

- **The page does not open:** check `docker logs koalasift` (Compose: `docker compose logs`). With Compose the default `KS_BIND_IP=127.0.0.1` only allows this computer.
- **A folder is missing in the tree:** missing permissions, see [Sources](#sources-folders-and-drives). Also check that it is not marked **Excluded** and that it is not the cleanup folder.
- **A source is offline:** the drive is not mounted, or (Linux) it was plugged in after the start without `compose.drives.yaml`.
- **"Choose another folder" shows nothing useful:** the folder is outside `KS_ALLOWED_ROOTS` or not mounted into the container.
- **The scan is slow:** the first scan reads every image completely; later scans only process new or changed files. Pause and resume at any time. Lower the read load with **Settings → Scan** (workers, CPU priority, read limit).
- **Nothing is moved:** **Dry run** is on, or the source is read-only or offline.

## Third-party components

All third-party components shipped in the image and in the web interface, the optional AI models and their licenses are listed in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).
