# Changelog

All notable changes to KoalaSift are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). While the version is below 1.0, details of the
interface and the configuration may still change.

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

[0.10.1]: https://github.com/szillm/koalasift/releases/tag/v0.10.1
[0.10.0]: https://github.com/szillm/koalasift/releases/tag/v0.10.0
[0.9.0]: https://github.com/szillm/koalasift/releases/tag/v0.9.0
[0.8.2]: https://github.com/szillm/koalasift/releases/tag/v0.8.2
