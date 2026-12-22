"""Secure localhost FastAPI server for TTDBOT-AI.

Security design:
  - Binds exclusively to 127.0.0.1 (never publicly exposed).
  - Requires explicit pairing token (`X-TTDBOT-Token` header or Authorization Bearer)
    on all API routes except `/api/health` and `/api/pair`.
  - Validates Host header to prevent DNS rebinding and restricts CORS strictly to localhost.
  - Sensitive fields are never returned unmasked in list endpoints, never included in
    Copy All, and require explicit `confirm_sensitive=true` to reveal or copy.
  - Personal data is scrubbed from all logs.
"""

from __future__ import annotations

import logging
import os
import platform
import secrets
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .clipboard_engine import (
    ClipboardError,
    ClipboardManager,
    FIELD_LABELS,
    format_copy_all,
    format_single_field,
)
from .config import (
    APP_NAME,
    APP_VERSION,
    AppPaths,
    COMMON_DARSHAN_SLOTS,
    NON_SENSITIVE_FIELDS,
    OFFICIAL_TTD_URL,
    SENSITIVE_FIELDS,
    VALID_GENDERS,
    VALID_ID_TYPES,
    get_paths,
)
from .database import Database, DatabaseError, DuplicatePilgrimError
from .freefall_adapter import FreefallAdapter
from .security import (
    FieldCipher,
    PIIScrubbingFilter,
    SecurityError,
    encryption_backend_name,
    key_protection_name,
    load_or_create_pairing_token,
    verify_token,
)
from .validation import ValidationError
from .voice_engine import CommandDeduplicator, parse_command


def configure_safe_logging(log_path: Path) -> logging.Logger:
    logger = logging.getLogger("ttdbot_ai")
    logger.setLevel(logging.INFO)
    target = str(log_path.resolve())
    for h in list(logger.handlers):
        if isinstance(h, logging.FileHandler) and h.baseFilename == target:
            return logger
        logger.removeHandler(h)
        try:
            h.close()
        except Exception:
            pass
    log_path.parent.mkdir(parents=True, exist_ok=True)
    fh = logging.FileHandler(target, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    fh.addFilter(PIIScrubbingFilter())
    logger.addHandler(fh)
    return logger


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------

class PairRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=256)


class GroupPayload(BaseModel):
    name: str
    description: str = ""


class PilgrimCreatePayload(BaseModel):
    full_name: str
    age: int
    gender: str
    id_type: str
    id_number: str = ""
    gothram: str = ""
    phone: str = ""
    email: str = ""
    notes: str = ""
    family_group_id: Optional[int] = None
    force: bool = False


class PilgrimUpdatePayload(BaseModel):
    full_name: Optional[str] = None
    age: Optional[int] = None
    gender: Optional[str] = None
    id_type: Optional[str] = None
    id_number: Optional[str] = None
    gothram: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    notes: Optional[str] = None
    family_group_id: Optional[int] = None
    force: bool = False


class ReorderPayload(BaseModel):
    ordered_ids: list[int]


class CopyFieldPayload(BaseModel):
    pilgrim_id: int
    field: str
    confirm_sensitive: bool = False


class CopyAllPayload(BaseModel):
    pilgrim_id: int


class RevealSensitivePayload(BaseModel):
    field: str
    confirm_sensitive: bool = False


class VoiceCommandPayload(BaseModel):
    text: str
    selected_pilgrim_id: Optional[int] = None
    group_id: Optional[int] = None
    is_repeat_bypass: bool = False


class PreferencesPayload(BaseModel):
    primary_date: str = ""
    secondary_date: str = ""
    third_date: str = ""
    preferred_slot: str = ""
    backup_slot: str = ""
    notes: str = ""


class BackupRestorePayload(BaseModel):
    filename: str


class ExportPayload(BaseModel):
    include_sensitive: bool = False
    passphrase: str = ""


class ImportPayload(BaseModel):
    envelope: dict[str, Any]
    passphrase: str = ""
    skip_duplicates: bool = True


class WipePayload(BaseModel):
    confirm_phrase: str


class FreefallConfigPayload(BaseModel):
    enabled: bool = False
    url: str = "ws://127.0.0.1:8765/v1/session"


class FreefallCommandPayload(BaseModel):
    text: str


class WindowTopmostPayload(BaseModel):
    always_on_top: bool


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------

class AppState:
    def __init__(
        self,
        paths: AppPaths,
        clipboard: Optional[ClipboardManager] = None,
        pairing_token: Optional[str] = None,
    ) -> None:
        self.paths = paths
        self.paths.ensure_dirs()
        self.logger = configure_safe_logging(paths.log_path)
        self.cipher = FieldCipher(paths.key_path)
        self.db = Database(paths.db_path, self.cipher)
        self.clipboard = clipboard or ClipboardManager()
        self.pairing_token = pairing_token or load_or_create_pairing_token(paths.token_path)
        settings = self.db.get_settings()
        self.dedup = CommandDeduplicator(window_ms=int(settings.get("voice_dedup_window_ms", 1800)))
        self.freefall = FreefallAdapter(
            url=str(settings.get("freefall_url", "ws://127.0.0.1:8765/v1/session")),
            enabled=bool(settings.get("freefall_enabled", False)),
        )
        self.topmost_callback = None  # optionally wired by desktop launcher
        self.web_dir = Path(__file__).resolve().parent.parent / "web"


def create_app(
    paths: Optional[AppPaths] = None,
    clipboard: Optional[ClipboardManager] = None,
    pairing_token: Optional[str] = None,
) -> FastAPI:
    resolved_paths = paths or get_paths()
    state = AppState(resolved_paths, clipboard=clipboard, pairing_token=pairing_token)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        state.logger.info("%s v%s started (localhost only)", APP_NAME, APP_VERSION)
        yield
        state.db.close()
        state.logger.info("%s stopped", APP_NAME)

    app = FastAPI(
        title=APP_NAME,
        version=APP_VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.ctx = state

    # Allow only localhost origins (desktop WebView / local web companion).
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-TTDBOT-Token", "Authorization"],
    )

    @app.middleware("http")
    async def security_headers_and_host_check(request: Request, call_next):
        host = (request.headers.get("host") or "").split(":")[0].lower()
        # Block DNS rebinding attacks while allowing FastAPI TestClient ("testserver").
        if host and host not in ("127.0.0.1", "localhost", "::1", "testserver"):
            return JSONResponse(status_code=403, content={"detail": "Forbidden host header."})
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api/") else "no-cache"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self' http://127.0.0.1:* http://localhost:* "
            "ws://127.0.0.1:* ws://localhost:*; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
        )
        return response

    def require_auth(
        x_ttdbot_token: Optional[str] = Header(default=None, alias="X-TTDBOT-Token"),
        authorization: Optional[str] = Header(default=None),
    ) -> None:
        token = x_ttdbot_token
        if not token and authorization and authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        if not verify_token(token, state.pairing_token):
            raise HTTPException(
                status_code=401,
                detail="Pairing token required or invalid. Enter the pairing token from the desktop launcher.",
            )

    def _error_response(status_code: int, message: str, extra: Optional[dict[str, Any]] = None) -> JSONResponse:
        body: dict[str, Any] = {"detail": message}
        if extra:
            body.update(extra)
        return JSONResponse(status_code=status_code, content=body)

    # ------------------------------------------------------------------
    # Public health & pairing endpoints (no PII returned)
    # ------------------------------------------------------------------

    @app.get("/api/health")
    def health():
        return {
            "app": APP_NAME,
            "version": APP_VERSION,
            "status": "ok",
            "platform": platform.system(),
            "auth_required": True,
            "freefall_connected": state.freefall.status.connected,
            "official_ttd_url": OFFICIAL_TTD_URL,
        }

    @app.post("/api/pair")
    def pair(payload: PairRequest):
        if not verify_token(payload.token.strip(), state.pairing_token):
            raise HTTPException(status_code=401, detail="Invalid pairing token.")
        return {
            "ok": True,
            "app": APP_NAME,
            "version": APP_VERSION,
            "message": "Paired with local TTDBOT-AI desktop service.",
        }

    # ------------------------------------------------------------------
    # Reference metadata & system status
    # ------------------------------------------------------------------

    @app.get("/api/meta", dependencies=[Depends(require_auth)])
    def get_meta():
        integrity = state.db.check_integrity()
        return {
            "app": APP_NAME,
            "version": APP_VERSION,
            "platform": platform.system(),
            "official_ttd_url": OFFICIAL_TTD_URL,
            "genders": list(VALID_GENDERS),
            "id_types": list(VALID_ID_TYPES),
            "common_slots": list(COMMON_DARSHAN_SLOTS),
            "non_sensitive_fields": list(NON_SENSITIVE_FIELDS),
            "sensitive_fields": list(SENSITIVE_FIELDS),
            "field_labels": FIELD_LABELS,
            "security": {
                "encryption": encryption_backend_name(),
                "key_protection": key_protection_name(),
                "crypto_selftest_ok": state.cipher.verify_roundtrip(),
                "db_integrity": integrity,
                "db_path": str(state.paths.db_path),
            },
            "freefall": state.freefall.status.to_dict(),
        }

    @app.post("/api/auth/rotate-token", dependencies=[Depends(require_auth)])
    def rotate_token():
        new_token = load_or_create_pairing_token(state.paths.token_path, force_rotate=True)
        state.pairing_token = new_token
        return {"ok": True, "pairing_token": new_token}

    @app.get("/api/audit", dependencies=[Depends(require_auth)])
    def get_audit(limit: int = Query(default=25, ge=1, le=100)):
        return {"entries": state.db.get_recent_audit(limit)}

    # ------------------------------------------------------------------
    # Family groups
    # ------------------------------------------------------------------

    @app.get("/api/groups", dependencies=[Depends(require_auth)])
    def list_groups():
        return {"groups": state.db.list_groups()}

    @app.post("/api/groups", dependencies=[Depends(require_auth)], status_code=201)
    def create_group(payload: GroupPayload):
        try:
            grp = state.db.create_group(payload.name, payload.description)
            return {"group": grp}
        except ValidationError as exc:
            return _error_response(400, str(exc), {"field": exc.field})

    @app.put("/api/groups/{group_id}", dependencies=[Depends(require_auth)])
    def update_group(group_id: int, payload: GroupPayload):
        try:
            grp = state.db.update_group(group_id, payload.name, payload.description)
            return {"group": grp}
        except KeyError:
            return _error_response(404, "Family group not found.")
        except ValidationError as exc:
            return _error_response(400, str(exc), {"field": exc.field})

    @app.delete("/api/groups/{group_id}", dependencies=[Depends(require_auth)])
    def delete_group(group_id: int):
        try:
            state.db.delete_group(group_id)
            return {"ok": True}
        except KeyError:
            return _error_response(404, "Family group not found.")

    # ------------------------------------------------------------------
    # Pilgrims
    # ------------------------------------------------------------------

    @app.get("/api/pilgrims", dependencies=[Depends(require_auth)])
    def list_pilgrims(
        search: str = Query(default=""),
        group_id: Optional[int] = Query(default=None),
        sort_by: str = Query(default="order"),
        sort_dir: str = Query(default="asc"),
    ):
        pilgrims = state.db.list_pilgrims(search=search, group_id=group_id, sort_by=sort_by, sort_dir=sort_dir)
        return {"pilgrims": pilgrims, "total": len(pilgrims), "grand_total": state.db.count_pilgrims()}

    @app.get("/api/pilgrims/{pilgrim_id}", dependencies=[Depends(require_auth)])
    def get_pilgrim(pilgrim_id: int):
        try:
            return {"pilgrim": state.db.get_pilgrim(pilgrim_id)}
        except KeyError:
            return _error_response(404, "Pilgrim not found.")

    @app.post("/api/pilgrims", dependencies=[Depends(require_auth)], status_code=201)
    def add_pilgrim(payload: PilgrimCreatePayload):
        try:
            data = payload.model_dump(exclude={"force"})
            pilgrim, warnings = state.db.add_pilgrim(data, force=payload.force)
            return {"pilgrim": pilgrim, "warnings": warnings}
        except DuplicatePilgrimError as exc:
            return _error_response(409, str(exc), {"duplicate": True, "existing_id": exc.existing_id})
        except ValidationError as exc:
            return _error_response(400, str(exc), {"field": exc.field})
        except SecurityError as exc:
            return _error_response(500, str(exc))
        except DatabaseError as exc:
            return _error_response(500, str(exc))

    @app.put("/api/pilgrims/{pilgrim_id}", dependencies=[Depends(require_auth)])
    def update_pilgrim(pilgrim_id: int, payload: PilgrimUpdatePayload):
        try:
            raw = payload.model_dump(exclude_unset=True, exclude={"force"})
            pilgrim, warnings = state.db.update_pilgrim(pilgrim_id, raw, force=payload.force)
            return {"pilgrim": pilgrim, "warnings": warnings}
        except KeyError:
            return _error_response(404, "Pilgrim not found.")
        except DuplicatePilgrimError as exc:
            return _error_response(409, str(exc), {"duplicate": True, "existing_id": exc.existing_id})
        except ValidationError as exc:
            return _error_response(400, str(exc), {"field": exc.field})
        except SecurityError as exc:
            return _error_response(500, str(exc))

    @app.delete("/api/pilgrims/{pilgrim_id}", dependencies=[Depends(require_auth)])
    def delete_pilgrim(pilgrim_id: int):
        try:
            state.db.delete_pilgrim(pilgrim_id)
            return {"ok": True}
        except KeyError:
            return _error_response(404, "Pilgrim not found.")

    @app.post("/api/pilgrims/reorder", dependencies=[Depends(require_auth)])
    def reorder_pilgrims(payload: ReorderPayload):
        state.db.reorder_pilgrims(payload.ordered_ids)
        return {"ok": True}

    @app.post("/api/pilgrims/{pilgrim_id}/reveal", dependencies=[Depends(require_auth)])
    def reveal_sensitive(pilgrim_id: int, payload: RevealSensitivePayload):
        if payload.field not in SENSITIVE_FIELDS:
            return _error_response(400, "Field is not a sensitive field.")
        if not payload.confirm_sensitive:
            return _error_response(
                403,
                "Explicit confirmation is required to reveal a sensitive field.",
                {"requires_confirmation": True},
            )
        try:
            value = state.db.get_sensitive_field(pilgrim_id, payload.field)
            return {"field": payload.field, "value": value}
        except KeyError:
            return _error_response(404, "Pilgrim not found.")
        except SecurityError as exc:
            return _error_response(500, str(exc))

    # ------------------------------------------------------------------
    # Clipboard Engine
    # ------------------------------------------------------------------

    @app.post("/api/clipboard/copy-field", dependencies=[Depends(require_auth)])
    def copy_field(payload: CopyFieldPayload):
        is_sensitive = payload.field in SENSITIVE_FIELDS
        if is_sensitive and not payload.confirm_sensitive:
            return _error_response(
                403,
                f"Copying '{FIELD_LABELS.get(payload.field, payload.field)}' requires explicit confirmation.",
                {"requires_confirmation": True, "field": payload.field},
            )
        try:
            pilgrim = state.db.get_pilgrim_for_copy(payload.pilgrim_id, include_sensitive=is_sensitive)
            text, sensitive_flag = format_single_field(pilgrim, payload.field, allow_sensitive=payload.confirm_sensitive)
            settings = state.db.get_settings()
            clear_sec = int(settings.get("auto_clear_sensitive_clipboard_sec", 30))
            res = state.clipboard.copy_text(text, is_sensitive=sensitive_flag, auto_clear_sec=clear_sec)
            return {
                "ok": True,
                "pilgrim_name": pilgrim["full_name"],
                "field": payload.field,
                "label": FIELD_LABELS.get(payload.field, payload.field),
                "is_sensitive": sensitive_flag,
                "copied_preview": "[REDACTED]" if sensitive_flag else text,
                "clipboard": res,
            }
        except KeyError:
            return _error_response(404, "Pilgrim not found.")
        except ClipboardError as exc:
            return _error_response(500, str(exc), {"recovery": exc.recovery})

    @app.post("/api/clipboard/copy-all", dependencies=[Depends(require_auth)])
    def copy_all(payload: CopyAllPayload):
        try:
            # STRICTLY exclude sensitive fields from Copy All!
            pilgrim = state.db.get_pilgrim_for_copy(payload.pilgrim_id, include_sensitive=False)
            settings = state.db.get_settings()
            text = format_copy_all(
                pilgrim,
                field_order=settings.get("clipboard_field_order"),
                fmt=settings.get("clipboard_format", "labeled"),
                custom_template=settings.get("clipboard_custom_template", ""),
            )
            res = state.clipboard.copy_text(text, is_sensitive=False)
            return {
                "ok": True,
                "pilgrim_name": pilgrim["full_name"],
                "text": text,
                "excluded_sensitive": True,
                "clipboard": res,
            }
        except KeyError:
            return _error_response(404, "Pilgrim not found.")
        except ClipboardError as exc:
            return _error_response(500, str(exc), {"recovery": exc.recovery})

    @app.get("/api/clipboard/preview/{pilgrim_id}", dependencies=[Depends(require_auth)])
    def preview_copy_all(pilgrim_id: int):
        try:
            pilgrim = state.db.get_pilgrim_for_copy(pilgrim_id, include_sensitive=False)
            settings = state.db.get_settings()
            text = format_copy_all(
                pilgrim,
                field_order=settings.get("clipboard_field_order"),
                fmt=settings.get("clipboard_format", "labeled"),
                custom_template=settings.get("clipboard_custom_template", ""),
            )
            return {"pilgrim_name": pilgrim["full_name"], "text": text, "excluded_sensitive": True}
        except KeyError:
            return _error_response(404, "Pilgrim not found.")

    # ------------------------------------------------------------------
    # Voice Command Engine
    # ------------------------------------------------------------------

    @app.post("/api/voice/parse", dependencies=[Depends(require_auth)])
    def voice_parse(payload: VoiceCommandPayload):
        pilgrims = state.db.list_pilgrims(group_id=payload.group_id, sort_by="order", sort_dir="asc")
        cmd = parse_command(payload.text, pilgrims=pilgrims)
        settings = state.db.get_settings()
        state.dedup.set_window_ms(int(settings.get("voice_dedup_window_ms", 1800)))
        if not payload.is_repeat_bypass and not state.dedup.should_execute(cmd):
            cmd.duplicate_suppressed = True
            cmd.message = "Duplicate voice command suppressed to prevent double execution."
        return {"command": cmd.to_dict()}

    # ------------------------------------------------------------------
    # Dates & Darshan Slots Preferences
    # ------------------------------------------------------------------

    @app.get("/api/preferences", dependencies=[Depends(require_auth)])
    def get_preferences():
        return {"preferences": state.db.get_preferences()}

    @app.put("/api/preferences", dependencies=[Depends(require_auth)])
    def save_preferences(payload: PreferencesPayload):
        try:
            prefs = state.db.save_preferences(payload.model_dump())
            return {"preferences": prefs}
        except ValidationError as exc:
            return _error_response(400, str(exc), {"field": exc.field})

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    @app.get("/api/settings", dependencies=[Depends(require_auth)])
    def get_settings():
        return {"settings": state.db.get_settings()}

    @app.put("/api/settings", dependencies=[Depends(require_auth)])
    def save_settings(updates: dict[str, Any]):
        try:
            saved = state.db.save_settings(updates)
            state.dedup.set_window_ms(int(saved.get("voice_dedup_window_ms", 1800)))
            state.freefall.configure(
                url=str(saved.get("freefall_url", "ws://127.0.0.1:8765/v1/session")),
                enabled=bool(saved.get("freefall_enabled", False)),
            )
            return {"settings": saved}
        except ValidationError as exc:
            return _error_response(400, str(exc), {"field": exc.field})

    # ------------------------------------------------------------------
    # Backup / Restore / Export / Import / Secure Wipe
    # ------------------------------------------------------------------

    @app.get("/api/backups", dependencies=[Depends(require_auth)])
    def list_backups():
        return {"backups": state.db.list_backups(state.paths.backup_dir)}

    @app.post("/api/backups", dependencies=[Depends(require_auth)])
    def create_backup():
        try:
            info = state.db.create_sqlite_backup(state.paths.backup_dir)
            return {"backup": info}
        except DatabaseError as exc:
            return _error_response(500, str(exc))

    @app.post("/api/backups/restore", dependencies=[Depends(require_auth)])
    def restore_backup(payload: BackupRestorePayload):
        # Strictly prevent path traversal
        safe_name = Path(payload.filename).name
        if safe_name != payload.filename or not safe_name.endswith(".db"):
            return _error_response(400, "Invalid backup filename.")
        target = (state.paths.backup_dir / safe_name).resolve()
        if target.parent != state.paths.backup_dir.resolve():
            return _error_response(400, "Invalid backup path.")
        try:
            res = state.db.restore_sqlite_backup(target)
            return res
        except DatabaseError as exc:
            return _error_response(400, str(exc))

    @app.post("/api/data/export", dependencies=[Depends(require_auth)])
    def export_data(payload: ExportPayload):
        try:
            return state.db.export_data(
                include_sensitive=payload.include_sensitive,
                passphrase=payload.passphrase,
            )
        except SecurityError as exc:
            return _error_response(400, str(exc))

    @app.post("/api/data/import", dependencies=[Depends(require_auth)])
    def import_data(payload: ImportPayload):
        try:
            res = state.db.import_data(
                payload.envelope,
                passphrase=payload.passphrase,
                skip_duplicates=payload.skip_duplicates,
            )
            return res
        except (SecurityError, ValidationError) as exc:
            return _error_response(400, str(exc))

    @app.post("/api/data/wipe", dependencies=[Depends(require_auth)])
    def wipe_data(payload: WipePayload):
        if payload.confirm_phrase.strip() != "DELETE ALL":
            return _error_response(400, "Type 'DELETE ALL' to confirm secure wipe.")
        state.db.wipe_all_data()
        return {"ok": True}

    # ------------------------------------------------------------------
    # Freefall optional adapter
    # ------------------------------------------------------------------

    @app.get("/api/freefall/status", dependencies=[Depends(require_auth)])
    def freefall_status():
        return {"freefall": state.freefall.status.to_dict()}

    @app.post("/api/freefall/configure", dependencies=[Depends(require_auth)])
    def freefall_configure(payload: FreefallConfigPayload):
        status = state.freefall.configure(payload.url, payload.enabled)
        state.db.save_settings({"freefall_enabled": status.enabled, "freefall_url": status.url})
        return {"freefall": status.to_dict()}

    @app.post("/api/freefall/probe", dependencies=[Depends(require_auth)])
    async def freefall_probe():
        status = await state.freefall.probe()
        return {"freefall": status.to_dict()}

    @app.post("/api/freefall/dry-run", dependencies=[Depends(require_auth)])
    async def freefall_dry_run(payload: FreefallCommandPayload):
        return await state.freefall.send_dry_run_command(payload.text)

    # ------------------------------------------------------------------
    # Desktop helper endpoints
    # ------------------------------------------------------------------

    @app.post("/api/desktop/open-ttd", dependencies=[Depends(require_auth)])
    def open_official_ttd():
        try:
            webbrowser.open(OFFICIAL_TTD_URL, new=2)
            return {"ok": True, "url": OFFICIAL_TTD_URL}
        except Exception as exc:
            return _error_response(500, f"Could not open browser: {exc}", {"url": OFFICIAL_TTD_URL})

    @app.post("/api/desktop/topmost", dependencies=[Depends(require_auth)])
    def set_topmost(payload: WindowTopmostPayload):
        if callable(state.topmost_callback):
            ok = bool(state.topmost_callback(payload.always_on_top))
            return {"ok": ok, "supported": True, "always_on_top": payload.always_on_top if ok else False}
        return {
            "ok": False,
            "supported": False,
            "reason": "Always-on-top requires launching via the desktop companion launcher (Start-TTDBOT-AI.bat).",
        }

    # ------------------------------------------------------------------
    # Static frontend (web companion & desktop UI)
    # ------------------------------------------------------------------

    if state.web_dir.exists():
        app.mount("/js", StaticFiles(directory=str(state.web_dir / "js")), name="js")

        @app.get("/styles.css")
        def serve_css():
            return FileResponse(str(state.web_dir / "styles.css"), media_type="text/css")

        @app.get("/")
        def serve_index():
            return FileResponse(str(state.web_dir / "index.html"), media_type="text/html")

    return app
