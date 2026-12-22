"""Reliable platform-aware clipboard engine for TTDBOT-AI.

On Windows, writes UTF-16LE Unicode text directly through Win32 user32/kernel32
clipboard APIs (CF_UNICODETEXT), retries briefly when another app holds the clipboard,
and reads back the written content to verify success before claiming it succeeded.

Sensitive fields (id_number, phone, email) are NEVER included in Copy All and require
explicit user confirmation.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import platform
import subprocess
import threading
import time
from typing import Any, Callable, Optional

from .config import DEFAULT_COPY_ORDER, NON_SENSITIVE_FIELDS, SENSITIVE_FIELDS

FIELD_LABELS = {
    "full_name": "Full Name",
    "age": "Age",
    "gender": "Gender",
    "id_type": "ID Type",
    "gothram": "Gothram",
    "notes": "Notes",
    "id_number": "ID Number",
    "phone": "Phone",
    "email": "Email",
    "family_group_name": "Family Group",
}


class ClipboardError(RuntimeError):
    """Raised when the OS clipboard cannot be written or verified."""

    def __init__(self, message: str, recovery: str = "") -> None:
        super().__init__(message)
        self.recovery = recovery or (
            "Another app may be holding the clipboard. Wait a moment and try again, "
            "or use the browser copy button inside the UI."
        )


# ---------------------------------------------------------------------------
# Win32 Clipboard Implementation
# ---------------------------------------------------------------------------

if platform.system() == "Windows":
    _CF_UNICODETEXT = 13
    _GMEM_MOVEABLE = 0x0002

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _user32.OpenClipboard.argtypes = [wintypes.HWND]
    _user32.OpenClipboard.restype = wintypes.BOOL
    _user32.CloseClipboard.argtypes = []
    _user32.CloseClipboard.restype = wintypes.BOOL
    _user32.EmptyClipboard.argtypes = []
    _user32.EmptyClipboard.restype = wintypes.BOOL
    _user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    _user32.SetClipboardData.restype = wintypes.HANDLE
    _user32.GetClipboardData.argtypes = [wintypes.UINT]
    _user32.GetClipboardData.restype = wintypes.HANDLE

    _kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    _kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    _kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalLock.restype = ctypes.c_void_p
    _kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalUnlock.restype = wintypes.BOOL
    _kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalFree.restype = wintypes.HGLOBAL

    def _win32_open_clipboard(retries: int = 8, delay: float = 0.04) -> None:
        last_err = 0
        for _ in range(retries):
            if _user32.OpenClipboard(None):
                return
            last_err = ctypes.get_last_error()
            time.sleep(delay)
        raise ClipboardError(
            f"Windows clipboard is busy or unavailable (Win32 error {last_err}).",
            recovery=(
                "Close any clipboard manager or remote desktop session locking the clipboard, "
                "then retry. In Edge/Chrome you can also press Ctrl+C directly on the highlighted field."
            ),
        )

    def _win32_set_text(text: str) -> None:
        encoded = text.encode("utf-16-le") + b"\x00\x00"
        _win32_open_clipboard()
        hmem = None
        ownership_transferred = False
        try:
            if not _user32.EmptyClipboard():
                err = ctypes.get_last_error()
                raise ClipboardError(f"EmptyClipboard failed (Win32 error {err}).")
            hmem = _kernel32.GlobalAlloc(_GMEM_MOVEABLE, len(encoded))
            if not hmem:
                raise ClipboardError("GlobalAlloc failed while preparing clipboard text.")
            ptr = _kernel32.GlobalLock(hmem)
            if not ptr:
                raise ClipboardError("GlobalLock failed while preparing clipboard text.")
            try:
                ctypes.memmove(ptr, encoded, len(encoded))
            finally:
                _kernel32.GlobalUnlock(hmem)
            if not _user32.SetClipboardData(_CF_UNICODETEXT, hmem):
                err = ctypes.get_last_error()
                raise ClipboardError(f"SetClipboardData failed (Win32 error {err}).")
            ownership_transferred = True
        finally:
            if hmem and not ownership_transferred:
                _kernel32.GlobalFree(hmem)
            _user32.CloseClipboard()

    def _win32_get_text() -> str:
        _win32_open_clipboard()
        try:
            handle = _user32.GetClipboardData(_CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = _kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr)
            finally:
                _kernel32.GlobalUnlock(handle)
        finally:
            _user32.CloseClipboard()


def write_system_clipboard(text: str, verify: bool = True) -> dict[str, Any]:
    """Write text to the OS clipboard and verify by reading it back."""
    if text is None:
        raise ClipboardError("Nothing to copy (empty value).")
    system = platform.system()
    if system == "Windows":
        _win32_set_text(text)
        if verify:
            readback = _win32_get_text()
            # Normalize CRLF only if Windows transformed line endings
            if readback.replace("\r\n", "\n") != text.replace("\r\n", "\n"):
                raise ClipboardError(
                    "Clipboard verification failed: read-back text did not match what was written.",
                    recovery="Another app may have overwritten the clipboard immediately. Try copying again.",
                )
        return {"ok": True, "backend": "win32_unicode", "verified": verify, "length": len(text)}

    if system == "Darwin":
        try:
            subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True, timeout=3)
            if verify:
                rb = subprocess.run(["pbpaste"], capture_output=True, check=True, timeout=3).stdout.decode("utf-8")
                if rb != text:
                    raise ClipboardError("Clipboard verification failed on macOS.")
            return {"ok": True, "backend": "pbcopy", "verified": verify, "length": len(text)}
        except ClipboardError:
            raise
        except Exception as exc:
            raise ClipboardError(f"macOS clipboard error: {exc}") from exc

    # Linux fallback (xclip / wl-copy)
    for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]):
        try:
            subprocess.run(cmd, input=text.encode("utf-8"), check=True, timeout=3)
            return {"ok": True, "backend": cmd[0], "verified": False, "length": len(text)}
        except FileNotFoundError:
            continue
        except Exception as exc:
            raise ClipboardError(f"Clipboard command {cmd[0]} failed: {exc}") from exc

    raise ClipboardError(
        "No supported system clipboard tool found on this OS.",
        recovery="Install wl-clipboard or xclip, or copy directly using the browser interface.",
    )


def read_system_clipboard() -> str:
    """Read current text from the OS clipboard."""
    system = platform.system()
    if system == "Windows":
        return _win32_get_text()
    if system == "Darwin":
        try:
            return subprocess.run(["pbpaste"], capture_output=True, check=True, timeout=3).stdout.decode("utf-8")
        except Exception as exc:
            raise ClipboardError(f"macOS clipboard read failed: {exc}") from exc
    for cmd in (["wl-paste", "--no-newline"], ["xclip", "-selection", "clipboard", "-o"]):
        try:
            return subprocess.run(cmd, capture_output=True, check=True, timeout=3).stdout.decode("utf-8")
        except FileNotFoundError:
            continue
        except Exception:
            continue
    raise ClipboardError("Unable to read system clipboard.")


def clear_system_clipboard_if_matches(expected: str) -> bool:
    """Clear the clipboard only if it still contains `expected` (protects user's later copies)."""
    try:
        current = read_system_clipboard()
        if current == expected:
            if platform.system() == "Windows":
                _win32_open_clipboard()
                try:
                    _user32.EmptyClipboard()
                finally:
                    _user32.CloseClipboard()
            else:
                write_system_clipboard("", verify=False)
            return True
    except ClipboardError:
        return False
    return False


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def _safe_str(val: Any) -> str:
    return "" if val is None else str(val).strip()


def format_copy_all(
    pilgrim: dict[str, Any],
    field_order: Optional[list[str]] = None,
    fmt: str = "labeled",
    custom_template: str = "",
) -> str:
    """Format ONLY non-sensitive pilgrim details according to user preferences.

    Sensitive fields (id_number, phone, email) are strictly stripped and NEVER
    injected even if requested via field_order or custom_template.
    """
    order = [f for f in (field_order or list(DEFAULT_COPY_ORDER)) if f in NON_SENSITIVE_FIELDS]
    if not order:
        order = list(DEFAULT_COPY_ORDER)

    pairs: list[tuple[str, str]] = []
    for f in order:
        val = _safe_str(pilgrim.get(f, ""))
        if val != "":
            pairs.append((f, val))

    if fmt == "compact":
        return "\n".join(v for _, v in pairs)
    if fmt == "tsv":
        return "\t".join(v for _, v in pairs)
    if fmt == "single_line":
        return " | ".join(f"{FIELD_LABELS.get(k, k)}: {v}" for k, v in pairs)
    if fmt == "custom" and custom_template.strip():
        # Strictly allow only non-sensitive placeholders!
        safe_ctx = {f: _safe_str(pilgrim.get(f, "")) for f in NON_SENSITIVE_FIELDS}
        safe_ctx["family_group"] = _safe_str(pilgrim.get("family_group_name", ""))
        safe_ctx["id_number"] = "[EXCLUDED]"
        safe_ctx["phone"] = "[EXCLUDED]"
        safe_ctx["email"] = "[EXCLUDED]"

        class _SafeDict(dict):
            def __missing__(self, key: str) -> str:
                return ""

        return custom_template.format_map(_SafeDict(safe_ctx)).strip()

    # Default: "labeled"
    return "\n".join(f"{FIELD_LABELS.get(k, k)}: {v}" for k, v in pairs)


def format_single_field(pilgrim: dict[str, Any], field: str, allow_sensitive: bool = False) -> tuple[str, bool]:
    """Return (text_to_copy, is_sensitive)."""
    if field in SENSITIVE_FIELDS:
        if not allow_sensitive:
            raise ClipboardError(
                f"'{FIELD_LABELS.get(field, field)}' is a sensitive field and requires explicit confirmation.",
                recovery="Confirm the sensitive-field copy prompt before retrying.",
            )
        val = _safe_str(pilgrim.get(field, ""))
        if not val:
            raise ClipboardError(
                f"No {FIELD_LABELS.get(field, field)} is stored for this pilgrim.",
                recovery="Edit the pilgrim record to add this field first.",
            )
        return val, True

    if field not in NON_SENSITIVE_FIELDS and field != "family_group_name":
        raise ClipboardError(f"Unknown copy field: {field}")

    val = _safe_str(pilgrim.get(field, ""))
    if not val:
        raise ClipboardError(
            f"No {FIELD_LABELS.get(field, field)} is stored for this pilgrim.",
            recovery="Edit the pilgrim record to add this value before copying.",
        )
    return val, False


class ClipboardManager:
    """High-level clipboard manager with auto-clear timers for sensitive copies."""

    def __init__(self, writer: Optional[Callable[[str, bool], dict[str, Any]]] = None) -> None:
        self._writer = writer or write_system_clipboard
        self._timer: Optional[threading.Timer] = None
        self._lock = threading.Lock()

    def _cancel_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _schedule_clear(self, secret_text: str, delay_sec: int) -> None:
        self._cancel_timer()
        if delay_sec <= 0:
            return
        timer = threading.Timer(delay_sec, clear_system_clipboard_if_matches, args=(secret_text,))
        timer.daemon = True
        self._timer = timer
        timer.start()

    def copy_text(self, text: str, is_sensitive: bool = False, auto_clear_sec: int = 30) -> dict[str, Any]:
        with self._lock:
            result = self._writer(text, True)
            if is_sensitive and auto_clear_sec > 0 and self._writer is write_system_clipboard:
                self._schedule_clear(text, auto_clear_sec)
            elif not is_sensitive:
                self._cancel_timer()
            result["is_sensitive"] = is_sensitive
            result["auto_clear_sec"] = auto_clear_sec if is_sensitive else 0
            return result
