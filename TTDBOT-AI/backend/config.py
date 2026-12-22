"""Application configuration, paths, and official TTD reference constants.

All user data stays local under %LOCALAPPDATA%\\TTDBOT-AI on Windows (or
~/.local/share/TTDBOT-AI on other platforms). Override with TTDBOT_DATA_DIR
for tests or portable runs.
"""

from __future__ import annotations

import os
import platform
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "TTDBOT-AI"
APP_VERSION = "1.0.0"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 47821
DEFAULT_FREEFALL_URL = "ws://127.0.0.1:8765/v1/session"
OFFICIAL_TTD_URL = "https://ttdevasthanams.ap.gov.in/"

# Verified against official TTD Special Entry Darshan / Seva booking fields.
VALID_GENDERS = ("Male", "Female", "Other")
VALID_ID_TYPES = (
    "Aadhaar Card",
    "Passport",
    "Voter ID",
    "PAN Card",
    "Driving Licence",
)

# Typical darshan slot labels (user preferences only — NOT live availability).
COMMON_DARSHAN_SLOTS = (
    "03:00 AM - 04:00 AM",
    "06:00 AM - 07:00 AM",
    "08:00 AM - 09:00 AM",
    "10:00 AM - 11:00 AM",
    "12:00 PM - 01:00 PM",
    "02:00 PM - 03:00 PM",
    "04:00 PM - 05:00 PM",
    "06:00 PM - 07:00 PM",
    "08:00 PM - 09:00 PM",
    "09:00 PM - 10:00 PM",
)

# Fields allowed in "Copy All" by default (explicitly excludes sensitive IDs, phone, email).
NON_SENSITIVE_FIELDS = ("full_name", "age", "gender", "id_type", "gothram", "notes")
DEFAULT_COPY_ORDER = ("full_name", "age", "gender", "id_type")
SENSITIVE_FIELDS = ("id_number", "phone", "email")

DEFAULT_COPY_TEMPLATES = {
    "labeled": "{fields}",
    "compact": "{values}",
    "tsv": "{tsv}",
    "single_line": "{single_line}",
}


def get_default_data_dir() -> Path:
    """Resolve the local-first data directory."""
    override = os.environ.get("TTDBOT_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if platform.system() == "Windows":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / APP_NAME
    return Path.home() / ".local" / "share" / APP_NAME


@dataclass(frozen=True)
class AppPaths:
    data_dir: Path
    db_path: Path
    key_path: Path
    token_path: Path
    backup_dir: Path
    log_path: Path

    @classmethod
    def from_data_dir(cls, data_dir: Path) -> "AppPaths":
        data_dir = data_dir.resolve()
        return cls(
            data_dir=data_dir,
            db_path=data_dir / "ttdbot_ai.db",
            key_path=data_dir / "master.key.dpapi",
            token_path=data_dir / "pairing.token.dpapi",
            backup_dir=data_dir / "backups",
            log_path=data_dir / "ttdbot_ai.log",
        )

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.backup_dir.mkdir(parents=True, exist_ok=True)


def get_paths() -> AppPaths:
    paths = AppPaths.from_data_dir(get_default_data_dir())
    paths.ensure_dirs()
    return paths
