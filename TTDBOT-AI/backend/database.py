"""Local-first SQLite database with versioned migrations, AES-256-GCM encrypted
sensitive fields, HMAC blind-index duplicate detection, secure deletion, and
online backup/restore.

No personal identifiers are ever logged or stored in plaintext in protected columns.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .config import (
    DEFAULT_COPY_ORDER,
    DEFAULT_FREEFALL_URL,
    NON_SENSITIVE_FIELDS,
    SENSITIVE_FIELDS,
)
from .security import (
    FieldCipher,
    SecurityError,
    decrypt_with_passphrase,
    encrypt_with_passphrase,
    mask_sensitive,
)
from .validation import (
    ValidationError,
    normalize_id_number,
    normalize_name,
    validate_group_name,
    validate_pilgrim_payload,
    validate_preferences,
)

CURRENT_SCHEMA_VERSION = 1

DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "dark",
    "voice_language": "en-IN",
    "voice_provider": "browser_web_speech",
    "voice_confirmations": True,
    "voice_activation": "toggle",  # "toggle" or "push_to_talk"
    "voice_dedup_window_ms": 1800,
    "ai_interpretation_enabled": False,
    "ai_consent_given": False,
    "clipboard_field_order": list(DEFAULT_COPY_ORDER),
    "clipboard_format": "labeled",  # labeled, compact, tsv, single_line, custom
    "clipboard_custom_template": "{full_name} | {age} | {gender} | {id_type}",
    "require_confirm_sensitive_copy": True,
    "auto_clear_sensitive_clipboard_sec": 30,
    "compact_mode": False,
    "always_on_top": False,
    "freefall_enabled": False,
    "freefall_url": DEFAULT_FREEFALL_URL,
    "freefall_dry_run_only": True,
    "shortcuts": {
        "prev_pilgrim": "Alt+ArrowLeft",
        "next_pilgrim": "Alt+ArrowRight",
        "copy_name": "Alt+1",
        "copy_age": "Alt+2",
        "copy_gender": "Alt+3",
        "copy_id_type": "Alt+4",
        "copy_all": "Alt+C",
        "toggle_voice": "Alt+V",
        "stop_voice": "Escape",
    },
}


class DatabaseError(RuntimeError):
    """Raised when a database operation fails."""


class DuplicatePilgrimError(ValidationError):
    """Raised when adding a likely duplicate pilgrim without force=True."""

    def __init__(self, message: str, existing_id: int) -> None:
        super().__init__(message, field="full_name")
        self.existing_id = existing_id


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    """Thread-safe SQLite manager with encrypted sensitive columns."""

    def __init__(self, db_path: Path, cipher: FieldCipher) -> None:
        self.db_path = db_path
        self.cipher = cipher
        self._lock = threading.RLock()
        self._blind_key = hashlib.sha256(b"TTDBOT-AI-BLIND-INDEX-v1:" + cipher._key).digest()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = self._open()
        self._run_migrations()

    def _open(self) -> sqlite3.Connection:
        try:
            conn = sqlite3.connect(
                str(self.db_path),
                timeout=10.0,
                check_same_thread=False,
                isolation_level=None,  # explicit transactions
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA busy_timeout = 5000;")
            conn.execute("PRAGMA secure_delete = ON;")
            return conn
        except sqlite3.Error as exc:
            raise DatabaseError(f"Failed to open database: {exc}") from exc

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass

    def _blind_hash(self, value: str) -> str:
        norm = normalize_id_number(value)
        if not norm:
            return ""
        return hmac.new(self._blind_key, norm.encode("utf-8"), hashlib.sha256).hexdigest()

    def check_integrity(self) -> dict[str, Any]:
        with self._lock:
            try:
                row = self._conn.execute("PRAGMA integrity_check;").fetchone()
                status = row[0] if row else "unknown"
                ok = status == "ok"
                return {"ok": ok, "detail": status, "schema_version": self.get_schema_version()}
            except sqlite3.Error as exc:
                return {"ok": False, "detail": str(exc), "schema_version": 0}

    def get_schema_version(self) -> int:
        with self._lock:
            try:
                row = self._conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
                return int(row[0]) if row and row[0] is not None else 0
            except sqlite3.Error:
                return 0

    def _run_migrations(self) -> None:
        with self._lock:
            try:
                self._conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        version INTEGER PRIMARY KEY,
                        applied_at TEXT NOT NULL
                    )
                    """
                )
                current = self.get_schema_version()
                if current < 1:
                    self._conn.execute("BEGIN IMMEDIATE")
                    try:
                        self._conn.execute(
                            """
                            CREATE TABLE IF NOT EXISTS family_groups (
                                id INTEGER PRIMARY KEY AUTOINCREMENT,
                                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                                description TEXT NOT NULL DEFAULT '',
                                created_at TEXT NOT NULL,
                                updated_at TEXT NOT NULL
                            )
                            """
                        )
                        self._conn.execute(
                            """
                            CREATE TABLE IF NOT EXISTS pilgrims (
                                id INTEGER PRIMARY KEY AUTOINCREMENT,
                                full_name TEXT NOT NULL,
                                age INTEGER NOT NULL CHECK (age >= 0 AND age <= 120),
                                gender TEXT NOT NULL,
                                id_type TEXT NOT NULL,
                                id_number_enc TEXT NOT NULL DEFAULT '',
                                id_number_hash TEXT NOT NULL DEFAULT '',
                                gothram TEXT NOT NULL DEFAULT '',
                                phone_enc TEXT NOT NULL DEFAULT '',
                                email_enc TEXT NOT NULL DEFAULT '',
                                notes TEXT NOT NULL DEFAULT '',
                                family_group_id INTEGER NULL REFERENCES family_groups(id) ON DELETE SET NULL,
                                sort_order INTEGER NOT NULL DEFAULT 0,
                                created_at TEXT NOT NULL,
                                updated_at TEXT NOT NULL
                            )
                            """
                        )
                        self._conn.execute(
                            "CREATE INDEX IF NOT EXISTS idx_pilgrims_group ON pilgrims(family_group_id)"
                        )
                        self._conn.execute(
                            "CREATE INDEX IF NOT EXISTS idx_pilgrims_name ON pilgrims(full_name COLLATE NOCASE)"
                        )
                        self._conn.execute(
                            "CREATE INDEX IF NOT EXISTS idx_pilgrims_id_hash ON pilgrims(id_number_hash)"
                        )
                        self._conn.execute(
                            """
                            CREATE TABLE IF NOT EXISTS booking_preferences (
                                id INTEGER PRIMARY KEY CHECK (id = 1),
                                primary_date TEXT NOT NULL DEFAULT '',
                                secondary_date TEXT NOT NULL DEFAULT '',
                                third_date TEXT NOT NULL DEFAULT '',
                                preferred_slot TEXT NOT NULL DEFAULT '',
                                backup_slot TEXT NOT NULL DEFAULT '',
                                notes TEXT NOT NULL DEFAULT '',
                                updated_at TEXT NOT NULL
                            )
                            """
                        )
                        self._conn.execute(
                            """
                            INSERT OR IGNORE INTO booking_preferences
                                (id, primary_date, secondary_date, third_date, preferred_slot, backup_slot, notes, updated_at)
                            VALUES (1, '', '', '', '', '', '', ?)
                            """,
                            (_utc_now(),),
                        )
                        self._conn.execute(
                            """
                            CREATE TABLE IF NOT EXISTS settings (
                                key TEXT PRIMARY KEY,
                                value_json TEXT NOT NULL,
                                updated_at TEXT NOT NULL
                            )
                            """
                        )
                        self._conn.execute(
                            """
                            CREATE TABLE IF NOT EXISTS audit_log (
                                id INTEGER PRIMARY KEY AUTOINCREMENT,
                                action TEXT NOT NULL,
                                status TEXT NOT NULL,
                                detail TEXT NOT NULL DEFAULT '',
                                created_at TEXT NOT NULL
                            )
                            """
                        )
                        self._conn.execute(
                            "INSERT INTO schema_migrations (version, applied_at) VALUES (1, ?)",
                            (_utc_now(),),
                        )
                        self._conn.execute("COMMIT")
                    except Exception:
                        self._conn.execute("ROLLBACK")
                        raise
            except sqlite3.Error as exc:
                raise DatabaseError(f"Database migration failed: {exc}") from exc

    def _log_audit(self, action: str, status: str = "ok", detail: str = "") -> None:
        # Strictly non-PII action names only.
        try:
            self._conn.execute(
                "INSERT INTO audit_log (action, status, detail, created_at) VALUES (?, ?, ?, ?)",
                (action[:64], status[:16], detail[:120], _utc_now()),
            )
            self._conn.execute(
                "DELETE FROM audit_log WHERE id NOT IN (SELECT id FROM audit_log ORDER BY id DESC LIMIT 200)"
            )
        except sqlite3.Error:
            pass

    def get_recent_audit(self, limit: int = 25) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, action, status, detail, created_at FROM audit_log ORDER BY id DESC LIMIT ?",
                (max(1, min(limit, 100)),),
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Family Groups
    # ------------------------------------------------------------------

    def list_groups(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT g.id, g.name, g.description, g.created_at, g.updated_at,
                       COUNT(p.id) AS member_count
                FROM family_groups g
                LEFT JOIN pilgrims p ON p.family_group_id = g.id
                GROUP BY g.id
                ORDER BY g.name COLLATE NOCASE ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def create_group(self, name: str, description: str = "") -> dict[str, Any]:
        clean_name = validate_group_name(name)
        desc = (description or "").strip()[:200]
        now = _utc_now()
        with self._lock:
            try:
                cur = self._conn.execute(
                    "INSERT INTO family_groups (name, description, created_at, updated_at) VALUES (?, ?, ?, ?)",
                    (clean_name, desc, now, now),
                )
                gid = cur.lastrowid
                self._log_audit("group.create", "ok")
                return {
                    "id": gid,
                    "name": clean_name,
                    "description": desc,
                    "member_count": 0,
                    "created_at": now,
                    "updated_at": now,
                }
            except sqlite3.IntegrityError as exc:
                raise ValidationError("A family group with that name already exists.", field="name") from exc

    def update_group(self, group_id: int, name: str, description: str = "") -> dict[str, Any]:
        clean_name = validate_group_name(name)
        desc = (description or "").strip()[:200]
        now = _utc_now()
        with self._lock:
            existing = self._conn.execute("SELECT id FROM family_groups WHERE id = ?", (group_id,)).fetchone()
            if not existing:
                raise KeyError("Family group not found")
            try:
                self._conn.execute(
                    "UPDATE family_groups SET name = ?, description = ?, updated_at = ? WHERE id = ?",
                    (clean_name, desc, now, group_id),
                )
                self._log_audit("group.update", "ok")
                count = self._conn.execute(
                    "SELECT COUNT(*) FROM pilgrims WHERE family_group_id = ?", (group_id,)
                ).fetchone()[0]
                return {
                    "id": group_id,
                    "name": clean_name,
                    "description": desc,
                    "member_count": count,
                    "updated_at": now,
                }
            except sqlite3.IntegrityError as exc:
                raise ValidationError("A family group with that name already exists.", field="name") from exc

    def delete_group(self, group_id: int) -> None:
        with self._lock:
            cur = self._conn.execute("DELETE FROM family_groups WHERE id = ?", (group_id,))
            if cur.rowcount == 0:
                raise KeyError("Family group not found")
            self._log_audit("group.delete", "ok")

    # ------------------------------------------------------------------
    # Pilgrims
    # ------------------------------------------------------------------

    def _row_to_public(self, row: sqlite3.Row) -> dict[str, Any]:
        """Serialize a pilgrim row WITHOUT exposing raw sensitive fields."""
        id_plain = self.cipher.decrypt_str(row["id_number_enc"], aad="pilgrim:id_number") if row["id_number_enc"] else ""
        phone_plain = self.cipher.decrypt_str(row["phone_enc"], aad="pilgrim:phone") if row["phone_enc"] else ""
        email_plain = self.cipher.decrypt_str(row["email_enc"], aad="pilgrim:email") if row["email_enc"] else ""
        return {
            "id": row["id"],
            "full_name": row["full_name"],
            "age": row["age"],
            "gender": row["gender"],
            "id_type": row["id_type"],
            "has_id_number": bool(id_plain),
            "id_number_masked": mask_sensitive(id_plain, 4),
            "gothram": row["gothram"],
            "has_phone": bool(phone_plain),
            "phone_masked": mask_sensitive(phone_plain, 3),
            "has_email": bool(email_plain),
            "email_masked": mask_sensitive(email_plain, 0),
            "notes": row["notes"],
            "family_group_id": row["family_group_id"],
            "family_group_name": row["family_group_name"] or "",
            "sort_order": row["sort_order"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_pilgrims(
        self,
        search: str = "",
        group_id: Optional[int] = None,
        sort_by: str = "order",
        sort_dir: str = "asc",
    ) -> list[dict[str, Any]]:
        sort_map = {
            "order": "p.sort_order ASC, p.id ASC",
            "name": "p.full_name COLLATE NOCASE",
            "age": "p.age",
            "gender": "p.gender",
            "id_type": "p.id_type",
            "group": "COALESCE(g.name, 'zzzz') COLLATE NOCASE, p.full_name COLLATE NOCASE",
            "updated": "p.updated_at",
        }
        direction = "DESC" if sort_dir.lower() == "desc" else "ASC"
        if sort_by == "order":
            order_sql = "p.sort_order ASC, p.id ASC" if direction == "ASC" else "p.sort_order DESC, p.id DESC"
        else:
            col = sort_map.get(sort_by, sort_map["name"])
            order_sql = f"{col} {direction}, p.id ASC"

        clauses: list[str] = []
        params: list[Any] = []
        if search.strip():
            like = f"%{search.strip()}%"
            clauses.append("(p.full_name LIKE ? OR p.id_type LIKE ? OR COALESCE(g.name, '') LIKE ? OR p.notes LIKE ?)")
            params.extend([like, like, like, like])
        if group_id is not None:
            if group_id == 0:
                clauses.append("p.family_group_id IS NULL")
            else:
                clauses.append("p.family_group_id = ?")
                params.append(group_id)

        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"""
            SELECT p.*, g.name AS family_group_name
            FROM pilgrims p
            LEFT JOIN family_groups g ON g.id = p.family_group_id
            {where}
            ORDER BY {order_sql}
        """
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [self._row_to_public(r) for r in rows]

    def get_pilgrim(self, pilgrim_id: int) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT p.*, g.name AS family_group_name
                FROM pilgrims p
                LEFT JOIN family_groups g ON g.id = p.family_group_id
                WHERE p.id = ?
                """,
                (pilgrim_id,),
            ).fetchone()
            if not row:
                raise KeyError("Pilgrim not found")
            return self._row_to_public(row)

    def get_sensitive_field(self, pilgrim_id: int, field: str) -> str:
        """Explicitly decrypt a single sensitive field on demand."""
        if field not in SENSITIVE_FIELDS:
            raise ValidationError(f"Not a sensitive field: {field}")
        col_map = {
            "id_number": ("id_number_enc", "pilgrim:id_number"),
            "phone": ("phone_enc", "pilgrim:phone"),
            "email": ("email_enc", "pilgrim:email"),
        }
        col, aad = col_map[field]
        with self._lock:
            row = self._conn.execute(f"SELECT {col} FROM pilgrims WHERE id = ?", (pilgrim_id,)).fetchone()
            if not row:
                raise KeyError("Pilgrim not found")
            val = self.cipher.decrypt_str(row[col], aad=aad) if row[col] else ""
            self._log_audit(f"pilgrim.reveal.{field}", "ok")
            return val

    def get_pilgrim_for_copy(self, pilgrim_id: int, include_sensitive: bool = False) -> dict[str, Any]:
        """Return fields needed by the clipboard engine."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT p.*, g.name AS family_group_name
                FROM pilgrims p
                LEFT JOIN family_groups g ON g.id = p.family_group_id
                WHERE p.id = ?
                """,
                (pilgrim_id,),
            ).fetchone()
            if not row:
                raise KeyError("Pilgrim not found")
            data: dict[str, Any] = {
                "id": row["id"],
                "full_name": row["full_name"],
                "age": row["age"],
                "gender": row["gender"],
                "id_type": row["id_type"],
                "gothram": row["gothram"],
                "notes": row["notes"],
                "family_group_name": row["family_group_name"] or "",
            }
            if include_sensitive:
                data["id_number"] = self.cipher.decrypt_str(row["id_number_enc"], aad="pilgrim:id_number") if row["id_number_enc"] else ""
                data["phone"] = self.cipher.decrypt_str(row["phone_enc"], aad="pilgrim:phone") if row["phone_enc"] else ""
                data["email"] = self.cipher.decrypt_str(row["email_enc"], aad="pilgrim:email") if row["email_enc"] else ""
            return data

    def _find_duplicate(self, full_name: str, age: int, id_hash: str, exclude_id: Optional[int] = None) -> Optional[int]:
        if id_hash:
            if exclude_id is not None:
                row = self._conn.execute(
                    "SELECT id FROM pilgrims WHERE id_number_hash = ? AND id != ? LIMIT 1",
                    (id_hash, exclude_id),
                ).fetchone()
            else:
                row = self._conn.execute(
                    "SELECT id FROM pilgrims WHERE id_number_hash = ? LIMIT 1",
                    (id_hash,),
                ).fetchone()
            if row:
                return int(row["id"])
        if exclude_id is not None:
            row = self._conn.execute(
                "SELECT id FROM pilgrims WHERE LOWER(full_name) = LOWER(?) AND age = ? AND id != ? LIMIT 1",
                (normalize_name(full_name), age, exclude_id),
            ).fetchone()
        else:
            row = self._conn.execute(
                "SELECT id FROM pilgrims WHERE LOWER(full_name) = LOWER(?) AND age = ? LIMIT 1",
                (normalize_name(full_name), age),
            ).fetchone()
        return int(row["id"]) if row else None

    def _verify_group_exists(self, group_id: Optional[int]) -> None:
        if group_id is None:
            return
        row = self._conn.execute("SELECT id FROM family_groups WHERE id = ?", (group_id,)).fetchone()
        if not row:
            raise ValidationError("Selected family group does not exist.", field="family_group_id")

    def add_pilgrim(self, payload: dict[str, Any], force: bool = False) -> tuple[dict[str, Any], list[str]]:
        cleaned, warnings = validate_pilgrim_payload(payload, partial=False)
        id_hash = self._blind_hash(cleaned.get("id_number", ""))
        now = _utc_now()
        with self._lock:
            self._verify_group_exists(cleaned.get("family_group_id"))
            if not force:
                dup_id = self._find_duplicate(cleaned["full_name"], cleaned["age"], id_hash)
                if dup_id is not None:
                    raise DuplicatePilgrimError(
                        "A pilgrim with the same name & age or the same ID number already exists.",
                        existing_id=dup_id,
                    )
            max_order = self._conn.execute("SELECT COALESCE(MAX(sort_order), 0) FROM pilgrims").fetchone()[0]
            id_enc = self.cipher.encrypt_str(cleaned.get("id_number", ""), aad="pilgrim:id_number")
            phone_enc = self.cipher.encrypt_str(cleaned.get("phone", ""), aad="pilgrim:phone")
            email_enc = self.cipher.encrypt_str(cleaned.get("email", ""), aad="pilgrim:email")

            cur = self._conn.execute(
                """
                INSERT INTO pilgrims (
                    full_name, age, gender, id_type, id_number_enc, id_number_hash,
                    gothram, phone_enc, email_enc, notes, family_group_id,
                    sort_order, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cleaned["full_name"],
                    cleaned["age"],
                    cleaned["gender"],
                    cleaned["id_type"],
                    id_enc,
                    id_hash,
                    cleaned.get("gothram", ""),
                    phone_enc,
                    email_enc,
                    cleaned.get("notes", ""),
                    cleaned.get("family_group_id"),
                    int(max_order) + 1,
                    now,
                    now,
                ),
            )
            pid = cur.lastrowid
            self._log_audit("pilgrim.create", "ok")
            return self.get_pilgrim(int(pid)), warnings

    def update_pilgrim(
        self,
        pilgrim_id: int,
        payload: dict[str, Any],
        force: bool = False,
    ) -> tuple[dict[str, Any], list[str]]:
        cleaned, warnings = validate_pilgrim_payload(payload, partial=True)
        now = _utc_now()
        with self._lock:
            existing = self._conn.execute("SELECT * FROM pilgrims WHERE id = ?", (pilgrim_id,)).fetchone()
            if not existing:
                raise KeyError("Pilgrim not found")

            if "family_group_id" in cleaned:
                self._verify_group_exists(cleaned["family_group_id"])

            new_name = cleaned.get("full_name", existing["full_name"])
            new_age = cleaned.get("age", existing["age"])
            new_id_hash = existing["id_number_hash"]
            updates: dict[str, Any] = {"updated_at": now}

            for f in ("full_name", "age", "gender", "id_type", "gothram", "notes", "family_group_id"):
                if f in cleaned:
                    updates[f] = cleaned[f]

            # Sensitive fields: only update if caller explicitly supplied the key.
            if "id_number" in cleaned:
                new_id_hash = self._blind_hash(cleaned["id_number"])
                updates["id_number_enc"] = self.cipher.encrypt_str(cleaned["id_number"], aad="pilgrim:id_number")
                updates["id_number_hash"] = new_id_hash
            if "phone" in cleaned:
                updates["phone_enc"] = self.cipher.encrypt_str(cleaned["phone"], aad="pilgrim:phone")
            if "email" in cleaned:
                updates["email_enc"] = self.cipher.encrypt_str(cleaned["email"], aad="pilgrim:email")

            if not force:
                dup_id = self._find_duplicate(new_name, new_age, new_id_hash, exclude_id=pilgrim_id)
                if dup_id is not None:
                    raise DuplicatePilgrimError(
                        "Another pilgrim already matches this name & age or ID number.",
                        existing_id=dup_id,
                    )

            set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
            values = list(updates.values()) + [pilgrim_id]
            self._conn.execute(f"UPDATE pilgrims SET {set_clause} WHERE id = ?", values)
            self._log_audit("pilgrim.update", "ok")
            return self.get_pilgrim(pilgrim_id), warnings

    def delete_pilgrim(self, pilgrim_id: int) -> None:
        """Securely overwrite sensitive fields and delete pilgrim row."""
        with self._lock:
            existing = self._conn.execute("SELECT id FROM pilgrims WHERE id = ?", (pilgrim_id,)).fetchone()
            if not existing:
                raise KeyError("Pilgrim not found")
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                # Zero out sensitive columns before deleting row (paired with PRAGMA secure_delete=ON).
                self._conn.execute(
                    """
                    UPDATE pilgrims
                    SET full_name = '', id_number_enc = '', id_number_hash = '',
                        phone_enc = '', email_enc = '', gothram = '', notes = ''
                    WHERE id = ?
                    """,
                    (pilgrim_id,),
                )
                self._conn.execute("DELETE FROM pilgrims WHERE id = ?", (pilgrim_id,))
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            self._log_audit("pilgrim.delete", "ok")

    def reorder_pilgrims(self, ordered_ids: list[int]) -> None:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                for idx, pid in enumerate(ordered_ids, start=1):
                    self._conn.execute(
                        "UPDATE pilgrims SET sort_order = ?, updated_at = ? WHERE id = ?",
                        (idx, _utc_now(), int(pid)),
                    )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            self._log_audit("pilgrim.reorder", "ok")

    def count_pilgrims(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM pilgrims").fetchone()[0])

    # ------------------------------------------------------------------
    # Booking Preferences (Dates & Darshan Slots)
    # ------------------------------------------------------------------

    def get_preferences(self) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM booking_preferences WHERE id = 1").fetchone()
            if not row:
                return {
                    "primary_date": "",
                    "secondary_date": "",
                    "third_date": "",
                    "preferred_slot": "",
                    "backup_slot": "",
                    "notes": "",
                    "updated_at": "",
                    "is_live_availability": False,
                }
            data = dict(row)
            data.pop("id", None)
            data["is_live_availability"] = False
            return data

    def save_preferences(self, payload: dict[str, Any]) -> dict[str, Any]:
        cleaned = validate_preferences(payload)
        now = _utc_now()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO booking_preferences
                    (id, primary_date, secondary_date, third_date, preferred_slot, backup_slot, notes, updated_at)
                VALUES (1, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    primary_date = excluded.primary_date,
                    secondary_date = excluded.secondary_date,
                    third_date = excluded.third_date,
                    preferred_slot = excluded.preferred_slot,
                    backup_slot = excluded.backup_slot,
                    notes = excluded.notes,
                    updated_at = excluded.updated_at
                """,
                (
                    cleaned["primary_date"],
                    cleaned["secondary_date"],
                    cleaned["third_date"],
                    cleaned["preferred_slot"],
                    cleaned["backup_slot"],
                    cleaned["notes"],
                    now,
                ),
            )
            self._log_audit("preferences.update", "ok")
            return self.get_preferences()

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def get_settings(self) -> dict[str, Any]:
        result = json.loads(json.dumps(DEFAULT_SETTINGS))
        with self._lock:
            rows = self._conn.execute("SELECT key, value_json FROM settings").fetchall()
            for row in rows:
                try:
                    val = json.loads(row["value_json"])
                    if row["key"] == "shortcuts" and isinstance(val, dict):
                        result["shortcuts"].update(val)
                    else:
                        result[row["key"]] = val
                except json.JSONDecodeError:
                    continue
        return result

    def save_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        allowed_keys = set(DEFAULT_SETTINGS.keys())
        now = _utc_now()
        with self._lock:
            current = self.get_settings()
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                for key, value in updates.items():
                    if key not in allowed_keys:
                        continue
                    if key == "theme" and value not in ("dark", "light"):
                        raise ValidationError("Theme must be 'dark' or 'light'.", field="theme")
                    if key == "clipboard_field_order":
                        if not isinstance(value, list):
                            raise ValidationError("Clipboard field order must be a list.")
                        value = [f for f in value if f in NON_SENSITIVE_FIELDS]
                        if not value:
                            raise ValidationError("Clipboard field order cannot be empty.")
                    if key == "shortcuts" and isinstance(value, dict):
                        merged = dict(current.get("shortcuts", {}))
                        merged.update({str(k): str(v)[:40] for k, v in value.items()})
                        value = merged
                    if key == "voice_dedup_window_ms":
                        value = max(300, min(int(value), 8000))
                    if key == "auto_clear_sensitive_clipboard_sec":
                        value = max(0, min(int(value), 300))
                    self._conn.execute(
                        """
                        INSERT INTO settings (key, value_json, updated_at)
                        VALUES (?, ?, ?)
                        ON CONFLICT(key) DO UPDATE SET
                            value_json = excluded.value_json,
                            updated_at = excluded.updated_at
                        """,
                        (key, json.dumps(value), now),
                    )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            self._log_audit("settings.update", "ok")
            return self.get_settings()

    # ------------------------------------------------------------------
    # Backup / Restore / Export / Import
    # ------------------------------------------------------------------

    def create_sqlite_backup(self, backup_dir: Path) -> dict[str, Any]:
        """Create a consistent WAL-safe SQLite snapshot."""
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dest = backup_dir / f"ttdbot-ai-backup-{stamp}.db"
        counter = 1
        while dest.exists():
            dest = backup_dir / f"ttdbot-ai-backup-{stamp}-{counter}.db"
            counter += 1
        with self._lock:
            try:
                target = sqlite3.connect(str(dest))
                try:
                    self._conn.backup(target)
                finally:
                    target.close()
                self._log_audit("backup.create", "ok")
                return {
                    "filename": dest.name,
                    "path": str(dest),
                    "size_bytes": dest.stat().st_size,
                    "created_at": _utc_now(),
                }
            except sqlite3.Error as exc:
                self._log_audit("backup.create", "error")
                raise DatabaseError(f"Backup failed: {exc}") from exc

    def list_backups(self, backup_dir: Path) -> list[dict[str, Any]]:
        if not backup_dir.exists():
            return []
        files = sorted(backup_dir.glob("ttdbot-ai-backup-*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
        out = []
        for f in files:
            st = f.stat()
            out.append(
                {
                    "filename": f.name,
                    "size_bytes": st.st_size,
                    "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(timespec="seconds"),
                }
            )
        return out

    def restore_sqlite_backup(self, backup_file: Path) -> dict[str, Any]:
        """Validate backup integrity and atomically restore into the active DB."""
        if not backup_file.exists():
            raise DatabaseError("Backup file does not exist.")
        try:
            probe = sqlite3.connect(str(backup_file))
            try:
                chk = probe.execute("PRAGMA integrity_check;").fetchone()
                if not chk or chk[0] != "ok":
                    raise DatabaseError("Backup file failed SQLite integrity check.")
                tables = {r[0] for r in probe.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "pilgrims" not in tables or "schema_migrations" not in tables:
                    raise DatabaseError("Backup file is not a valid TTDBOT-AI database.")
            finally:
                probe.close()
        except sqlite3.Error as exc:
            raise DatabaseError(f"Cannot read backup file: {exc}") from exc

        with self._lock:
            try:
                src = sqlite3.connect(str(backup_file))
                try:
                    src.backup(self._conn)
                finally:
                    src.close()
                self._run_migrations()
                self._log_audit("backup.restore", "ok")
                return {
                    "ok": True,
                    "pilgrim_count": self.count_pilgrims(),
                    "restored_from": backup_file.name,
                }
            except sqlite3.Error as exc:
                self._log_audit("backup.restore", "error")
                raise DatabaseError(f"Restore failed: {exc}") from exc

    def export_data(self, include_sensitive: bool = False, passphrase: str = "") -> dict[str, Any]:
        """Export records to JSON dict. Sensitive fields require passphrase encryption."""
        if include_sensitive and not passphrase:
            raise SecurityError("A passphrase (min 6 chars) is required when exporting sensitive fields.")
        with self._lock:
            groups = self.list_groups()
            group_name_by_id = {g["id"]: g["name"] for g in groups}
            rows = self._conn.execute("SELECT * FROM pilgrims ORDER BY sort_order ASC, id ASC").fetchall()
            pilgrims = []
            for r in rows:
                item: dict[str, Any] = {
                    "full_name": r["full_name"],
                    "age": r["age"],
                    "gender": r["gender"],
                    "id_type": r["id_type"],
                    "gothram": r["gothram"],
                    "notes": r["notes"],
                    "family_group": group_name_by_id.get(r["family_group_id"], ""),
                }
                if include_sensitive:
                    item["id_number"] = self.cipher.decrypt_str(r["id_number_enc"], aad="pilgrim:id_number") if r["id_number_enc"] else ""
                    item["phone"] = self.cipher.decrypt_str(r["phone_enc"], aad="pilgrim:phone") if r["phone_enc"] else ""
                    item["email"] = self.cipher.decrypt_str(r["email_enc"], aad="pilgrim:email") if r["email_enc"] else ""
                pilgrims.append(item)
            payload = {
                "format": "ttdbot-ai-export",
                "version": 1,
                "exported_at": _utc_now(),
                "includes_sensitive": include_sensitive,
                "groups": [{"name": g["name"], "description": g["description"]} for g in groups],
                "pilgrims": pilgrims,
                "preferences": self.get_preferences(),
            }
            if include_sensitive:
                raw_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                blob = encrypt_with_passphrase(raw_bytes, passphrase)
                self._log_audit("data.export.encrypted", "ok")
                return {
                    "encrypted": True,
                    "format": "ttdbot-ai-export-enc-v1",
                    "payload_hex": blob.hex(),
                }
            self._log_audit("data.export.safe", "ok")
            return {"encrypted": False, "data": payload}

    def import_data(self, envelope: dict[str, Any], passphrase: str = "", skip_duplicates: bool = True) -> dict[str, Any]:
        """Import either plain non-sensitive JSON export or passphrase-encrypted export."""
        if envelope.get("encrypted"):
            if not passphrase:
                raise SecurityError("Passphrase is required to decrypt this import file.")
            try:
                blob = bytes.fromhex(str(envelope.get("payload_hex", "")))
            except ValueError as exc:
                raise ValidationError("Corrupt encrypted import payload.") from exc
            raw = decrypt_with_passphrase(blob, passphrase)
            data = json.loads(raw.decode("utf-8"))
        else:
            data = envelope.get("data", envelope)

        if not isinstance(data, dict) or data.get("format") != "ttdbot-ai-export":
            raise ValidationError("Unsupported import file format.")

        imported = 0
        skipped = 0
        errors: list[str] = []

        with self._lock:
            existing_groups = {g["name"].lower(): g["id"] for g in self.list_groups()}
            for grp in data.get("groups", []):
                gname = str(grp.get("name", "")).strip()
                if gname and gname.lower() not in existing_groups:
                    try:
                        created = self.create_group(gname, str(grp.get("description", "")))
                        existing_groups[gname.lower()] = created["id"]
                    except ValidationError:
                        pass

            for idx, item in enumerate(data.get("pilgrims", []), start=1):
                gname = str(item.get("family_group", "")).strip()
                gid = None
                if gname:
                    gid = existing_groups.get(gname.lower())
                    if gid is None:
                        created = self.create_group(gname)
                        gid = created["id"]
                        existing_groups[gname.lower()] = gid
                payload = {
                    "full_name": item.get("full_name", ""),
                    "age": item.get("age"),
                    "gender": item.get("gender", ""),
                    "id_type": item.get("id_type", ""),
                    "id_number": item.get("id_number", ""),
                    "gothram": item.get("gothram", ""),
                    "phone": item.get("phone", ""),
                    "email": item.get("email", ""),
                    "notes": item.get("notes", ""),
                    "family_group_id": gid,
                }
                try:
                    self.add_pilgrim(payload, force=not skip_duplicates)
                    imported += 1
                except DuplicatePilgrimError:
                    skipped += 1
                except ValidationError as exc:
                    errors.append(f"Row {idx}: {exc}")

            if isinstance(data.get("preferences"), dict):
                try:
                    self.save_preferences(data["preferences"])
                except ValidationError:
                    pass

            self._log_audit("data.import", "ok", f"imported={imported} skipped={skipped}")
            return {"imported": imported, "skipped": skipped, "errors": errors}

    def wipe_all_data(self) -> None:
        """Securely erase all pilgrims, groups, and preferences."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    "UPDATE pilgrims SET full_name='', id_number_enc='', id_number_hash='', phone_enc='', email_enc='', gothram='', notes=''"
                )
                self._conn.execute("DELETE FROM pilgrims")
                self._conn.execute("DELETE FROM family_groups")
                self._conn.execute(
                    "UPDATE booking_preferences SET primary_date='', secondary_date='', third_date='', preferred_slot='', backup_slot='', notes='', updated_at=? WHERE id=1",
                    (_utc_now(),),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("VACUUM")
            self._log_audit("data.wipe", "ok")
