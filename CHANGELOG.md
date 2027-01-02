# Changelog

All notable changes to KoalaSift are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). While the version is below 1.0, details of the
interface and the configuration may still change.

## [0.17.0] – unreleased

### Added
- **Choose what is analysed:** 13 named analyses (basics – always on –, exact duplicates, similar
  pictures and series, broken pictures, failed shots, junk, sensitive content, text recognition,
  faces and persons, content search and tags, places, date check, video analysis), each with a
  short explanation, the model it downloads and its size, reference time per 1,000 pictures and
  memory. Dependencies are shown and switched along automatically (sensitive content needs text
  recognition and the content search; junk and the video analysis need the content search).
- Settings section **Analysis**: one switch per analysis, globally and optionally per source
  (marked *differs*, kept when the global switch goes back and forth), progress (x of y) and
  last run.
- **Scan dialog** before every manual scan: the analyses of this run (switchable right there),
  how far each one is, estimated time and memory; the choice applies to this scan or can be saved
  as the default. A scan from the dialog and the nightly scan run the follow-up steps of the
  switched-on analyses one after another (content search → faces → video frames), only for what is
  missing.
- Setup wizard: step **What should be analysed?** with the preset *Recommended* (everything except
  the video analysis) and a privacy note at text recognition and sensitive content.
- Areas of a switched-off analysis are greyed out (sidebar entries, tabs of suggestions and
  duplicates, direct addresses) with the hint *Analysis "…" is switched off* and a button **Switch
  on in the settings**. Switching on offers to **catch up** for the existing pictures (job
  "analysis": only this analysis, only what is missing); switching off asks whether to keep the
  results (default) or delete them (with a confirmation; persons, names and decisions stay).
- Overview and statistics: one card per analysis with on/off, progress and last run.
- Help page: section *What is analysed?*; README section of the same name.
- **Replaced originals stay on their source:** when a broken picture is replaced (both modes), the
  broken original goes to the hidden folder `.koalasift/replaced/<date>/<id>/<path>` at the root of
  the same source – by hardlink on the same drive, otherwise copy + checksum – and the checked
  intact copy takes its place in one atomic rename. An external drive takes its originals along
  when unplugged; nothing of it stays on the server, nothing goes into the data folder. Per source
  an own folder inside `KS_ALLOWED_ROOTS` can be chosen instead (hint when it is on another drive).
  The action log stores source + relative path, so undo works after a remount under another path.
- Cleanup: section **Replaced originals** grouped by source (unplugged drives marked *not
  connected*), with **Restore**, **Delete for good** (confirmation, dry run applies, journaled),
  total size and retention (forever by default, or 30/90/365 days). In the statistics.
- **Remove source** now offers *Only hide* or **Delete all data of this source from KoalaSift**:
  index, thumbnails and previews, faces and persons that occur only there, picture content values,
  tags, video frames, decisions, action log and journal lines, album and library links (exported
  copies stay and are counted), WebDAV mirror. Summary first, then confirmation; works for
  unplugged drives; the files on the source are never touched. Optionally also the files
  KoalaSift put on the server for the source (central cleanup folder, own replaced folder).
  Hint that older nightly backups and external server backups keep the data until they expire.
- **Cleanup folder location:** default on each source as before, or one central folder inside
  `KS_ALLOWED_ROOTS` with a subfolder per source (settings *Storage*, per source marked
  *differs*). Same drive: rename; another drive: copy, checksum, then remove. Stored paths stay the
  same, so undo, restore and delete work for both. When the location changes, existing contents
  move along or stay (preview first; the dry run applies). Optional automatic emptying after N days
  (off by default, never in the dry run, only files KoalaSift moved there). Cleanup view: total per
  source with **Delete for good**.
- Replace dialog in "Preserve & sort" sources: note that replacing is rarely needed there (the
  library takes over the intact copy) and creates an additional identical file in the archive.
- Help page: section *What happens on replace?* per mode.

### Changed
- Job starts of a switched-off analysis (content search, faces, video frames, place names) are
  refused with a clear message.
- Updates from 0.16: every analysis that left results stays on, the cheap scan parts are on,
  never-used model analyses stay off; nothing already computed is computed again.
- Video duplicates belong to the video analysis: with it switched off, videos are not compared
  (they are compared as soon as it is switched on).
- `.koalasift/` is never scanned (and so never in duplicates, library or export). The drive id is
  read from `.koalasift-id` or `.koalasift/id`; new sources still get `.koalasift-id`.
- Replacing in a read-only source (or a read-only mount) is not offered: the button is greyed out
  with the reason, because the original is stored on the source.
- Originals kept in `data/replaced` by 0.17 previews are moved into their source (checksum, action
  log and journal updated); `data/replaced` is emptied only when all of them arrived.

### Fixed
- Library selection and the naming preview no longer fail (HTTP 500) when photos and videos of the
  same resolution are sorted together (`dupes.rank_key` tuples had different shapes).

## [0.16.0] – unreleased

### Added
- **Learning detection:** every answer to a suggestion ("sort out" = yes, "keep" / **Not a …** /
  key `N` = no, keeping in the suggestion list = weak no) is stored as an example, keyed by the
  picture's checksum. Per category (memes, screenshots, documents, failed shots, sensitive) the
  worker trains a small logistic regression on the CLIP vector plus the existing features,
  automatically after every 20 new answers and with **Learn now**. Active from 30 examples (at
  least 5 per side), then mixed with the previous detection; accuracy measured on held-out
  examples; **Reset** per category. New tab **Uncertain cases** (least sure first, keys `Y`/`N`).
- **Find similar** (key `M`, buttons in review, albums, search, folders): most similar pictures by
  CLIP vector with a similarity control; several selected pictures search by their mean vector;
  results can be dragged into albums or put into the basket together.
- **Automatic tags:** about 330 German/English terms; the best 3–5 per picture are stored after the
  embeddings. Shown in the detail view (removable), usable in search and the review filter; own
  terms in the settings (tags are computed again by the worker).
- **Best picture** of a series and of a group of similar duplicates, marked ★ with a short reason
  (sharpness, exposure, resolution, an appeal value from the CLIP vector; no extra model).
- **Events** are also split where the content changes (CLIP + time + place, can be switched off);
  album name suggestions from place, the most frequent tags and the month ("Lisbon – Beach, May 2023").
- **Search in videos:** frame vectors every 3 s (2–5 s) in a low-priority, pausable worker job
  started from the search page; hits jump to the position in the video.
- **Phone and tablet layout** for the whole interface: bottom navigation on the phone, compact
  header (mode and dry run stay visible), lists as cards, side panels as bottom sheets, touch
  targets ≥ 44 px, smaller previews and limited preloading on the phone, swipe view as the
  default review. Setting **View on this device**: automatic / mobile / desktop, and swipe or grid
  on tablets.
- Help page: section *How the detection learns*; new shortcuts listed under `?`.

### Fixed
- The optional folder preselection (`data/state/preselect.json`) was imported again at every
  start while the folder selection was empty, so a cleared selection came back after a restart
  (since 0.8.2). It is now imported at most once on a fresh installation, remembered in the
  settings and the file is renamed to `preselect.json.imported`; installations already in use never
  import it.

### Changed
- Test chain: a quick check (about 8 minutes) after every step, the full chain runs two test
  instances side by side when there is enough free memory (about 16 instead of 59 minutes);
  fixed pauses in the browser tests replaced by waiting for network quiet.

### Notes
- German search words keep being translated by the built-in word list (now including all tag
  terms); a multilingual CLIP model was checked and is not offered (size versus benefit).
- Database: new database parts are created on start (`learn_examples`, `learn_models`, `tag_removed` in
  the state database; `file_tags`, `video_frames`, `video_scan` in the index). Existing data is
  not changed. After the update the worker computes the tags once for all pictures that already
  have their CLIP values (no scan; a few minutes of CPU for the word list on the first run).

## [0.15.0] – unreleased

### Added
- **Content search:** search field at the top for the content of pictures and videos (*beach*,
  *dog in the snow*), German words too (built-in word list incl. compound words). Uses the local
  CLIP model; missing picture values are computed by the worker after each scan. Results sorted
  by similarity, filters photos/videos, year, source, only taken over; drag into albums.
- **Sensitive pictures** as a suggestion category: ID cards/passports, bank cards, letters/
  invoices/documents, prescriptions, screenshots with passwords or codes. CLIP candidates checked
  with **Tesseract OCR** (now in the image) for keywords and checked numbers (IBAN, card numbers,
  passport zone); levels *certain*/*suspect*. Recognised text is never stored, logged or shown.
  Move to a protected folder (Clean up sources; journal, undo, dry run), mark, "not sensitive".
  Marked pictures are left out of album export and library unless allowed (export preview says so).
- **MQTT / Home Assistant** (optional, off by default): discovery sensors for inbox, to review,
  last scan and its result, scan running, installed/available version, last backup, last own
  backup; an event after every scan; connection test; password stored encrypted; no paths or
  picture content. Example automation in the README.
- **Tour and help:** first-start tour (skippable, again from the help page), `?` shows the
  shortcuts of the current page, new page *How it works* with the flow, what is stored and what
  never happens, modes, undo, local models and a list of every outbound connection with its state.
- **Map** (off by default): a notice before switching on; tiles from OpenStreetMap (own
  User-Agent, cache ≥ 7 days) or an own tile address, loaded by the server; indicator while
  internet data loads; Leaflet served locally, clusters, preview on click, rectangle or visible
  area → review mode or album. "Coming soon" now lists Immich and iCloud (with its limits).
- **Diagnostics** page: rights and free space per source and target (PUID/PGID hint), app and
  worker, models, SQLite integrity check, age of last scan and backup, connections, anonymous
  report to copy.
- **Nightly backup of KoalaSift's own data** (default on, 03:15): databases via the SQLite online
  backup, settings, journal; credentials stay encrypted; 7 daily + 4 weekly, only own files are
  pruned. Target configurable (`compose.backup.yaml`, `KS_BACKUP_HOST_PATH`). Restore from the
  diagnostics page with preview and confirm word (current state saved first, automatic restart)
  or with `python -m koalasift.selfbackup`.
- **Index upkeep:** files moved outside KoalaSift (same checksum, new path) are recognised by the
  scan and the entry moves with its decisions; orphan entries in the statistics with "Clean up"
  (marked missing, nothing deleted); *Settings → Reset index* with a choice of what to keep
  (decisions, albums, persons), backup first and a confirm word.

### Fixed
- A folder that disappeared between two scans left its entries "present" (now missing).
- Confirm words for restore and reset are accepted in every interface language.

## [0.14.0] – unreleased

### Added
- **Inbox "new since last time"** with a counter "X new" in the navigation and on the overview:
  new pictures and videos not reviewed yet, review directly, duplicate check against the library
  (same content or similar), album sidebar. **Scheduled incremental scan** (default 03:30,
  adjustable or off; read only): on for new installations, off for updated ones; switching it on
  after today's time starts the first run the next night.
- **Repair capture dates** (new page *Capture dates*): missing dates, dates in the future or
  before 1990, EXIF far from the date in the file name. Date from file names (WhatsApp, Signal,
  Telegram, screenshots, Android/Pixel/Samsung, iPhone/Photos exports, Dropbox
  `2023-05-12 14.32.10`), time shift for a selection or a camera series, setting by hand; always
  with a before/after preview and confirmation, undo. The correction is kept in the database and
  used everywhere (review, events, albums, export names); exported copies get it. In "Clean up"
  sources the modification time of the original can be set as well (journal, undo, dry run).
- **Export options** for the album export and the curated library: HEIC/HEIF → JPEG (quality),
  long edge 3840/2560/1920 px, remove GPS or all metadata except date and orientation; ready-made
  choices *Original*, *Picture frame/TV*, *Share*. Saved per album, shown in the export preview. Only the
  copies change; copies that need no change stay bit-identical.
- **Failed shots** as a suggestion category: blurred/shaken (Laplacian variance), almost black,
  overexposed, accidental shots (pocket, floor, finger in front of the lens); levels *certain* /
  *suspect*, thresholds adjustable on the page. Only suggestions.
- **Swipe view on the phone:** full screen, right = keep, left = sort out, up = album (bottom
  sheet), tap = info, undo; filters Inbox/All/Photos/Videos/Without album; videos play;
  phone-sized previews with the next three loaded ahead. Phones open it automatically, the
  normal view is one tap away (remembered per browser).
- **Backup warning** (optional, Settings): address of a backup service's status API or a path whose modification time
  counts as the last backup. Before carrying out the basket, replacing and writing dates into
  originals a note appears if the last backup is older than X days (default 2). Never blocks.
- **WebDAV** as a source (Nextcloud, other clouds, NAS; no FUSE): URL, user and app password
  (encrypted, never shown or logged), connection test, amount of data before the first scan,
  mirror in the data folder with a size limit, resumed downloads; MOVE into the cleanup folder
  only in "Clean up" mode with journal and undo; new WebDAV sources default to "Keep & Curate".
  The album export can write into a WebDAV folder (upload verified by size and SHA-256).
- **Statistics** page: library (per source, size, share reviewed, duplicates, suggestions, broken),
  progress (sorted out, GB, history) and installation (databases, thumbnails, previews, models,
  cache, container memory/CPU); **Clear cache** with confirmation.
- **New version notice** (switchable, asked once): checks the GitHub releases at most once a day
  with a plain request; subtle note with version, changelog link and the update command.
- **Coming soon** in the navigation and the source form: map view, Immich, iCloud (via icloudpd).

### Changed
- "Clear cache" never touches thumbnails, databases or the WebDAV mirror.

## [0.13.0] – 2026-12-31

One continuous flow: **Clean up → Review → Organize → Albums → Export**.

### Added
- **Album sidebar in review mode and in Organize:** the right sidebar of the big view has two
  tabs, **Info** and **Albums**; it can be shown or hidden and its width dragged, both remembered
  per browser. The album tab lists all albums with cover, number of pictures and shortcut, with
  search, **+ New album** and renaming in place. Shortcuts **1–9** can be assigned freely
  ("1 Favourites", each digit once); without assigned shortcuts the keys use the most recently
  used albums as before. Pictures are added by clicking an album, by the shortcut or by drag and
  drop (several at once with Ctrl/Shift); a short note offers undo.
- **Suggested albums** in a section of their own (from events, places and named persons): an
  album is only created when you confirm a suggestion or drop pictures onto it.
- **Organize:** events on the left, album sidebar on the right. Single pictures, a selection or a
  whole event can be dragged onto an album; **Create as album** on every event with the event
  name prefilled and editable before creating. The event view shows only kept pictures by
  default and can be switched to all.
- **Album review:** every album can be viewed picture by picture with the same big view, film
  strip and album sidebar; manual order by drag and drop as before.
- **File names on export:** ready-made patterns *original name* (default), `001_IMG_4711.jpg`,
  `2023-05-12_14-32-10_IMG_4711.jpg`, `2023-05-12_14-32-10.jpg`, `Lisbon-holiday_001.jpg` and
  `001_2023-05-12.jpg`, or a template of your own with the placeholders `{Nr} {Original} {Datum}
  {Uhrzeit} {Jahr} {Monat} {Tag} {Album} {Ereignis} {Ort} {Person} {Kamera}` (English names such
  as `{nr}`, `{date}` work as well). Numbering by album order or capture date, start value and
  digits, date format (YYYY-MM-DD, DD-MM-YYYY, YYYYMMDD), separator, lower-case extension.
  Pictures without capture date use the modification date marked `mod-`, or keep their original
  name. Names are cleaned for NTFS, exFAT and FAT32 and limited in length; live photo videos and
  side files (`.MOV`, `.xmp`, `.aae`) get the same new name as their picture. Live preview of the
  first five real names with conflicts (" (2)") marked. The naming is stored per album and used
  again on the next export; when it changes, a note says that copies already exported keep their
  names (nothing is deleted) and offers **Export into a new folder**. Only the copies are named
  this way, never the originals.
- **Export preview:** folder tree, new file names, number of pictures, videos and side files,
  size and free space.
- The **curated library** uses the same naming system.

### Changed
- **No separate video section any more:** video duplicates, comparing and playing are part of
  **Clean up** with the media type filter on **Videos** (the video notes appear in the
  suggestions). Old links such as `#/videos` lead to the new place. Videos are treated like
  photos everywhere, also in events and albums.
- **Sorted-out pictures** (basket column "sort out") are not added to albums; the note says how
  many were left out.

## [0.12.0] – 2026-12-31

### Added
- **Work mode in the header:** a switch **Clean up** / **Keep & Curate** next to the dry run
  indicator, also as cards on the overview with what happens and what never happens. It is the
  default mode of all sources; a source with a mode of its own is marked **differs**. Switching
  asks for confirmation (for **Clean up** the dialog says that pictures are moved into the
  cleanup folder) and changes the sources that followed the default. The dry run stays a separate
  safety switch for both modes. Existing installations stay on **Clean up**; the setup assistant
  takes over the mode chosen for the first source.
- **Sorting into albums while reviewing:** keys **1–9** add the picture to the most recently used
  albums, **A** opens an album picker with search and **New album**; a short note confirms it and
  offers undo. New review filters: only kept / included pictures, without album, year, event,
  scene and place.
- **Album view:** sort by date or keep your own order (drag and drop, or the arrows on each
  picture), group by day, year, event, place or person; suggestions such as "Event X: 5 more
  pictures" are only added on request.
- **Album export as folders:** one folder per album in a target of your choice (below
  `KS_ALLOWED_ROOTS`, not inside a source; a folder of its own inside a Nextcloud source is allowed
  and excluded from the scan), optionally with subfolders per year or event and with the album
  order as file name prefix (`001_`, `002_`, …). Same copy logic as the curated library: real
  copies under a temporary name, checked by SHA-256, time stamps and EXIF kept, owner of the target
  folder; exporting again only adds what is new, never deletes, never overwrites copies you changed
  and does not write copies you deleted again; name conflicts get " (2)". Preview with number,
  size and free space; the dry run applies; for a Nextcloud target only the export folder is queued
  for `occ files:scan`.
- **Media type filter "All / Photos / Videos":** the same switch in the page head of duplicates,
  similar pictures, broken files, suggestions, review, basket, album view, curated library and
  cleanup view, with the number per type. Actions follow the filter ("replace all", the
  duplicate rule, applying and finishing the basket); the confirmation says that only the chosen
  type is affected. The choice is remembered per browser and can be reset to **All** at any time;
  keys **F** (photos), **V** (videos) and **Shift+A** (all) work outside the big views and text
  fields. Live photo pairs count as photos, their video travels with them.

### Changed
- The overview's step counters are cached until something changes (large libraries: from about
  0.9 s to a few milliseconds).

## [0.11.0] – 2026-12-31

### Added
- **Source mode "Preserve archive":** per source you choose **Clean up** (as before) or
  **Preserve archive**. In an archive nothing is moved, removed, renamed or permanently deleted –
  also not through bulk rules, the review basket or the folder structure; duplicates, broken and
  weak pictures are only marked as **Skip**. Replacing a broken picture with a verified intact copy
  stays possible (journal, undo; the original bytes are kept in the data folder and listed on the
  **Cleanup** page with **Restore original**). No cleanup folder and no `.koalasift-id` file is
  created in an archive. The setup assistant of new installations preselects this mode; existing
  sources stay on **Clean up**.
- **Curated library:** a target folder of its own (also on another drive) gets real copies of
  the pictures worth keeping from the archive sources, in a new folder structure (templates such as
  `{year}/{date} {event}` or `{person}/{year}/…`, or your own template; names safe for NTFS, exFAT
  and TVs, ` - ` instead of ` · `). The selection leaves out pictures marked *Skip*, broken
  pictures, weaker copies of duplicates and suggestions with a high score; unsure suggestions are
  listed to confirm; unreviewed pictures are included. A preview shows number, size, free space
  and the structure before anything is written. Copies are written to a temporary name, checked by
  SHA-256 and keep their time stamps; source path and checksum are stored, so you can jump from a
  copy to its originals and back. Syncing again only adds what is new (by checksum, also from
  further sources), never overwrites copies changed in the library and does not bring back copies
  deleted there (**Restore missing**, with a list first). When an original is replaced later, the
  unchanged copy is updated and the old copy moves to the library's cleanup folder. Videos, Live
  Photo videos and `.xmp`/`.aae` sidecars are copied along. A library inside a Nextcloud source is
  excluded from scanning and only its folder is queued for `occ files:scan`.
- **Main person:** a person can be marked as main person; pictures with several people go to
  that person's folder in the library, otherwise to "Mehrere Personen" (never into several
  folders).
- **Same-content videos:** besides identical files, videos with the same content but another
  file (re-encoded, scaled, rotated, letterboxed, other date and name – e.g. WhatsApp forwards)
  are found by frame fingerprints at 10/30/50/70/90 % of the runtime (black borders cropped,
  duration within ±1 s / 3 %). Groups are labelled *identical* or *same content*; the suggestion
  keeps the highest resolution and bitrate, on a tie the oldest. Existing video fingerprints are
  recomputed once after the update (in the next similarity step).
- **Side-by-side comparison** for duplicate groups (videos and pictures): folder, name, date,
  duration, resolution, size, codec and bitrate, playable previews, the same keys, basket and undo
  as in review mode.

### Changed
- Large libraries (100,000+ pictures): review mode loads the pictures page by page instead of
  all at once; the in-memory catalog needs about 40 % less memory; the replacement search result
  per broken picture is cached; the overview shows its frame at once and still shows the other
  numbers when a part fails.

### Fixed
- Renaming an old cleanup folder (`cleanup_migrate`) failed when folders for `occ files:scan`
  were already queued under the new name.
- The duplicates page could show an older, unfiltered list when the folder filter was changed
  while a previous list was still loading.
- A source added a moment before a listing could be missing from that listing (the worker now
  reloads the sources when a job starts).

## [0.10.1] – 2026-12-31

### Fixed
- Overview and "Broken images" could fail with an out-of-memory error once videos were scanned:
  the replacement search compared a large broken video byte by byte and tried to allocate
  gigabytes. Byte comparison now works in small chunks and skips files above 256 MB; broken
  videos get no replacement search.
- Event status and event list no longer fail when the index is reloaded at the same moment.

## [0.10.0] – 2026-12-31

### Added
- **Face model with a free license:** OpenCV YuNet (detection, MIT) and SFace (recognition,
  Apache-2.0), about 39 MB, downloaded on first use and checked by checksum. It is the default for
  new installations and can also be used commercially. InsightFace *buffalo_l* (non-commercial
  only) stays available; installations that already use it keep it.
- Choice of the face model under **Settings → People**. Switching re-runs face detection; named
  people, marks and assignments are carried over by face position.
- Faces on videos: the poster frame and, if it shows no face, two later frames are checked, so
  people pages, events and the protection of important people also cover videos.

## [0.9.0] – 2026-12-31

### Added
- **Videos** (MP4, MOV, M4V, 3GP, AVI, MKV, WebM, MTS): scanned with the photos (duration,
  resolution, codec, capture date, poster frame, frame fingerprints, quick integrity check via
  FFmpeg in the image). Exact and visually similar duplicates (e.g. re-compressed WhatsApp
  copies), hints for very short clips, screen recordings and forwarded WhatsApp clips, a Videos
  page with filters and playback in the browser; removing, restoring and undo work like for
  photos. Live Photo videos stay companions of their picture.
- **Organize:**
  - *Events* built from capture time and GPS (new event after a 4 h gap or a jump of more than
    50 km), with place names from the optional GeoNames download (CC BY 4.0), scene, people and
    an automatic title that can be renamed; suggestions for undated pictures with a confidence.
  - *Albums*: virtual collections from an event or a selection; nothing is moved.
  - *Folder structure*: template such as `{year}/{date} {event}`, preview of all moves with
    conflicts, applied as one undoable batch (dry run shows the plan only).
- Review mode: the review basket area below the big view uses its height (as many rows as fit),
  can be resized with a splitter, collapsed to a slim bar with both counts, and offers small /
  medium / large previews; remembered per browser.

### Changed
- Releases: only tags with a suffix (`-beta.N`, `-rc.N`, `-alpha`) are published as pre-releases;
  plain version tags are regular releases and move the `latest` image tag.

### Fixed
- Pages no longer fail when the browser refuses to store settings (e.g. private windows).

## [0.8.2] – 2026-12-30

First public release (beta).

### Added
- Self-hosted web app in a single Docker image (`ghcr.io/szillm/koalasift`, linux/amd64 and
  linux/arm64): one container for `docker run` or Docker Compose; optional split setup with a
  separate scan worker (`compose.split.yaml`).
- First-run setup (single user, argon2 password hash) and a setup assistant that adds the first
  source and explains the workflow.
- Sources: several picture folders and drives at once (folder or Nextcloud type), roles
  Original/Backup, read-only sources, offline drives recognised again under another path,
  allowed areas via `KS_ALLOWED_ROOTS`, external drives via `compose.drives.yaml`.
- Incremental scan that can be paused and resumed: hashes, EXIF, integrity, sharpness.
- Broken images (broken and suspect) with replacement by a verified intact copy.
- Exact and similar duplicates across sources, with a suggested best image and bulk rules.
- Suggestions for clutter (memes, screenshots, greetings, documents, poor quality, WhatsApp),
  based on an optional local CLIP model, each with its reasons.
- Optional people view with local face recognition (InsightFace, non-commercial license,
  downloaded on first use).
- Review mode with keyboard shortcuts and series detection; a review basket that collects all
  decisions before they are applied.
- Safe cleanup: removed images move to `_KoalaSift-Cleanup/<date>/<original path>` in their
  source; restore, undo, action log, dry run on by default, delete permanently only on request.
- Migration of the cleanup folder of earlier private builds (`_Aufräumen` → `_KoalaSift-Cleanup`,
  `python -m koalasift.cleanup_migrate`), merge-safe and with `occ files:scan` queued for Nextcloud.
- Nextcloud mode: correct file owner and the `occ files:scan` command (optionally via SSH).
- Warning for folders with missing permissions, with a `chown` command to copy.
- English and German interface, switchable per user; `KS_DEFAULT_LANGUAGE`.
- `PUID`/`PGID` for the owner of new and moved files.
- "Source code" link (AGPL §13) in the sidebar, on the login and setup pages and under
  **Settings → About KoalaSift**, pointing to the source of the running release; overridable
  with `KS_SOURCE_URL` for modified versions.
- Clear license notice before the first download of the InsightFace face models.

### License
- KoalaSift is licensed under the GNU Affero General Public License v3.0 or later
  (AGPL-3.0-or-later). Added a Contributor License Agreement (CLA.md) with an automatic CLA check
  for pull requests, a trademark policy (TRADEMARKS.md), contributing guidelines, a code of
  conduct, a security policy and third-party notices (THIRD_PARTY_NOTICES.md).

[0.12.0]: https://github.com/szillm/koalasift/releases/tag/v0.12.0
[0.11.0]: https://github.com/szillm/koalasift/releases/tag/v0.11.0
[0.10.1]: https://github.com/szillm/koalasift/releases/tag/v0.10.1
[0.10.0]: https://github.com/szillm/koalasift/releases/tag/v0.10.0
[0.9.0]: https://github.com/szillm/koalasift/releases/tag/v0.9.0
[0.8.2]: https://github.com/szillm/koalasift/releases/tag/v0.8.2
