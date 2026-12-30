# Changelog

All notable changes to KoalaSift are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). While the version is below 1.0, details of the
interface and the configuration may still change.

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

[0.8.2]: https://github.com/szillm/koalasift/releases/tag/v0.8.2
