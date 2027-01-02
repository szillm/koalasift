# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Runtime configuration, read once from environment variables (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _bool(name: str, default: bool = False) -> bool:
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on", "ja")


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _owner(name: str, root: Path, idx: int) -> int:
    v = os.environ.get(name, "").strip().lower()
    if v.lstrip("-").isdigit():
        return int(v)
    try:
        st = os.stat(root)
        return (st.st_uid, st.st_gid)[idx]
    except OSError:
        return 0


def _layout(v: str) -> str:
    v = (v or "").strip().lower()
    return "nextcloud" if v == "nextcloud" else "folder"   # "plain" is the old name of folder


@dataclass(frozen=True)
class Library:
    """One source (library): a scannable image tree (see sources.py).

    ``prefix`` starts every stored path of the source ("" or "<user>/files" for the source
    taken over from the fixed configuration, ":<slug>" for added ones); ``root`` is the real
    directory in the container; ``base`` the chosen folder (Nextcloud: the data folder).
    """

    name: str
    prefix: str
    nc_user: str | None = None
    root: str = ""
    kind: str = "folder"
    role: str = "original"
    writable: bool = True
    sid: int = 0
    uid: str = ""
    fsid: str = ""
    base: str = ""
    # "cleanup": decisions move files into the source's cleanup folder; "preserve" (archive):
    # nothing in the source is moved, removed or deleted - only a broken picture may be
    # replaced by a verified intact copy (see paths.guard_write, actions.replace_file)
    mode: str = "cleanup"


LEGACY_CLEANUP_DIRNAMES = ("_Aufräumen",)


@dataclass(frozen=True)
class Settings:
    library_root: Path = Path(os.environ.get("KS_LIBRARY_ROOT", "/library"))
    data_dir: Path = Path(os.environ.get("KS_DATA_DIR", "/data"))
    # folder = any image folder (default); nextcloud = <root>/<user>/files/... plus occ files:scan
    layout: str = _layout(os.environ.get("KS_LAYOUT", "folder"))
    nc_users: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            u.strip() for u in os.environ.get("KS_NC_USERS", "").split(",") if u.strip()
        )
    )
    # name of the cleanup folder in every source; same in every language. Older installations
    # used "_Aufräumen": an existing folder of that name keeps being used (see paths.cleanup_name)
    cleanup_dirname: str = os.environ.get("KS_CLEANUP_DIRNAME", "").strip() or "_KoalaSift-Cleanup"
    cleanup_dirname_fixed: bool = bool(os.environ.get("KS_CLEANUP_DIRNAME", "").strip())
    secret_key: str = os.environ.get("KS_SECRET_KEY", "")  # optional; default: data/state/secret.key
    trusted_proxies: str = os.environ.get("KS_TRUSTED_PROXIES", "").strip()
    session_hours: int = _int("KS_SESSION_HOURS", 24 * 7)
    occ_template: str = os.environ.get(
        "KS_OCC_TEMPLATE",
        'docker exec --user www-data nextcloud-aio-nextcloud php occ files:scan --path="{path}"',
    )
    occ_ssh_enabled: bool = _bool("KS_OCC_SSH_ENABLED", False)
    occ_ssh_target: str = os.environ.get("KS_OCC_SSH_TARGET", "")
    occ_ssh_key: str = os.environ.get("KS_OCC_SSH_KEY", "/data/state/ssh/id_ed25519")
    host_library_path: str = os.environ.get("KS_LIBRARY_HOST_PATH", "")
    read_only: bool = _bool("KS_READ_ONLY", False)  # set in the worker container

    # owner of new files; "auto" (default) = owner of the library root (same rule as the entrypoint)
    @property
    def file_uid(self) -> int:
        return _owner("KS_FILE_UID", self.library_root, 0)

    @property
    def file_gid(self) -> int:
        return _owner("KS_FILE_GID", self.library_root, 1)

    @property
    def libraries(self) -> list[Library]:
        """All sources (stored in state.db; the first one is taken over from KS_LAYOUT etc.)."""
        from .sources import libraries          # late import: sources needs the database
        return libraries()

    @property
    def nextcloud(self) -> bool:
        """At least one Nextcloud source (occ command, owner 33:0)."""
        try:
            return any(lib.kind == "nextcloud" for lib in self.libraries)
        except Exception:
            return self.layout == "nextcloud"

    @property
    def source_url(self) -> str:
        """Where users get the source code (AGPL section 13): KS_SOURCE_URL, else the release tag
        of this version in the official repository. Forks set KS_SOURCE_URL to their own repo."""
        from .version import VERSION
        return os.environ.get("KS_SOURCE_URL", "").strip() or f"https://github.com/szillm/koalasift/tree/v{VERSION}"

    @property
    def library_name(self) -> str:
        """Display name in folder mode: KS_LIBRARY_NAME or the last part of the host path."""
        name = os.environ.get("KS_LIBRARY_NAME", "").strip()
        if not name and self.host_library_path:
            name = self.host_library_path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
            if name.endswith(":"):      # a bare drive like D:/
                name = ""
        return name or "Photos"

    # data sub directories
    @property
    def state_dir(self) -> Path:
        return self.data_dir / "state"

    @property
    def journal_dir(self) -> Path:
        return self.state_dir / "journal"

    @property
    def index_dir(self) -> Path:
        return self.data_dir / "index"

    @property
    def thumbs_dir(self) -> Path:
        return self.data_dir / "thumbs"

    @property
    def previews_dir(self) -> Path:
        return self.data_dir / "previews"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"


settings = Settings()

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif"}
COMPANION_EXTS = (".mov", ".MOV", ".mp4", ".MP4")  # live photo partner files
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".3gp", ".avi", ".mkv", ".webm", ".mts"}

# Defaults for user-tunable settings (stored in state.db, editable in the UI)
DEFAULT_PREFS: dict = {
    "dry_run": True,
    "first_write_ack": False,
    "workers": 4,
    "nice": 10,
    "read_limit_mb_s": 0,  # 0 = unlimited
    "similar_threshold": 6,
    "gray_min_fraction": 0.04,
    "replace_min_similarity": 0.9,   # visual match of the intact part needed for a replacement
    "broken_count_suspect": False,   # count "suspect" images in the overview numbers
    "show_soon": True,               # show planned areas ("Coming soon") in the navigation and the overview
    "preview_cache_mb": 10240,
    "measured_rate": 0.0,  # images per second of the last scan (for estimates)
    "face_workers": 3,     # parallel processes for face recognition (about 0.5 GB RAM each)
    "face_rate": 0.0,      # images per second of the last face run (for estimates)
    "face_backend": "",    # face model: "opencv" | "insightface"; "" = automatic (see faces.current_backend)
    "ai_workers": 2,       # parallel processes for the image classification
    "ai_rate": 0.0,        # images per second of the last classification (for estimates)
    "suggest_min_score": 0.6,   # suggestions below this score are not shown
    # failed shots (suggestion category, see failed.py): thresholds
    "fail_blur_certain": 6.0, "fail_blur_suspect": 12.0,
    "fail_dark_certain": 0.92, "fail_dark_suspect": 0.75,
    "fail_bright_certain": 0.8, "fail_bright_suspect": 0.5,
    "fail_flat": 7.0, "fail_edge": 0.3,
    "wizard_done": False,       # setup assistant finished or skipped
    "language": "",             # UI language: "" = automatic (KS_DEFAULT_LANGUAGE, browser), "en", "de"
    "events_gap_hours": 4.0,    # a new event starts after this many hours without a picture
    "events_content_split": True,   # ... and where the picture content changes for good (CLIP, events.py)
    "events_gps_km": 50.0,      # ... or when the position jumps further than this
    "events_min_items": 3,      # smaller runs are not events (the pictures stay loose)
    "organize_template": "{year}/{date} {event}",   # folder structure: last used template
    "organize_source": "",      # ... target source (prefix) and base folder
    "organize_base": "",
    "work_mode": "cleanup",     # header switch: default mode of the sources ("cleanup" | "preserve"); existing setups keep "cleanup"
    "album_export_path": "",    # album export: target folder (below KS_ALLOWED_ROOTS, never inside a source), see album_export.py
    "album_export_sub": "",     # ... subfolders per album: "" | "year" | "event"
    "album_export_prefix": False,   # ... file names with the album order as prefix (001_, 002_, ...)
    "auto_scan": False,         # scheduled incremental scan (inbox.py): new installations switch it on in the setup
    "auto_scan_time": "03:30",  # ... time of day (container time zone TZ)
    "auto_scan_last": "",       # ... day of the last scheduled run (YYYY-MM-DD)
    "inbox_since": 0.0,         # inbox baseline: files found after this time are "new" (set on the first start)
    "update_check": "",         # notice about new versions: "" = not asked yet, "on", "off" (updates.py)
    "update_last": 0.0,         # ... time of the last check (at most once a day)
    "update_latest": "",        # ... latest release found
    "update_notes": "",         # ... its release page
    "update_error": "",
    "backup_kind": "",          # warning without a recent backup (backup.py): "" = off, "api" (status endpoint of a backup service), "path"
    "backup_url": "",
    "backup_path": "",
    "backup_days": 2.0,
    "webdav_cache_gb": 50.0,
    "album_export_webdav": "",  # album export into a WebDAV folder (URL; login in st.credentials)    # mirror of WebDAV sources (webdav.py): at most this much
    "search_auto_embed": True,  # content search (search.py): the worker computes missing image embeddings after a scan (CLIP model present)
    "sensitive_ocr_min": 0.25,  # sensitive pictures (sensitive.py): CLIP share from which the text check runs
    "sensitive_clip_suspect": 0.45,
    "sensitive_clip_certain": 0.7,
    "sensitive_folder": "",     # ... protected folder (below the root of each source), "" = not set
    "sensitive_export": False,  # ... marked sensitive pictures still go into album export and library
    "mqtt_on": False,           # MQTT status for Home Assistant (mqtt.py); off by default
    "mqtt_host": "",
    "mqtt_port": 1883,
    "mqtt_tls": False,
    "mqtt_prefix": "koalasift",
    "mqtt_discovery": True,
    "mqtt_last_ok": 0.0,
    "mqtt_last_error": "",
    "map_on": False,            # map view (mapview.py): off until switched on and the notice confirmed
    "map_ack": False,
    "map_provider": "osm",      # ... "osm" | "custom"
    "map_tile_url": "",
    "map_attribution": "",
    "map_cache_mb": 200,
    "map_cache_days": 30,
    "selfbackup_on": True,      # nightly backup of KoalaSift's own data (selfbackup.py)
    "selfbackup_time": "03:15",
    "selfbackup_dir": "",       # ... "" = KS_BACKUP_DIR or data/backups
    "selfbackup_day": "",
    "selfbackup_last": 0.0,
    "selfbackup_last_error": "",
    "tour_done": False,         # first-start tour seen or skipped
    "preselect_imported": 0.0,  # time the optional preselect.json was imported (at most once, scope.py)
    "replaced_keep_days": 0,    # replaced originals (.koalasift/replaced on the source): keep forever (0) or N days
    "cleanup_dir": "",          # cleanup folder: "" = on each source, else a central folder (cleanup_loc.py; set via /api/cleanup/location)
    "cleanup_keep_days": 0,     # empty the cleanup folders automatically after N days (0 = off)
    "analysis_on": {},          # switches per analysis (analysis.py), set once by analysis.migrate
    "analysis_by_source": {},   # per source: values that differ from the global switches
    "analysis_migrated": False,
    "analysis_last": {},        # last run per analysis (worker)
    "tag_terms_extra": [],      # own terms for the automatic tags (tags.py), "Deutsch = english"
    "tags_sig": "",             # ... word list the stored tags were computed with
    "video_frame_step": 3.0,    # ... seconds between two frames (2-5)
}
