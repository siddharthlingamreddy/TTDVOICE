"""Modular, optional Freefall adapter (https://github.com/walidboulanouar/freefall).

Based on inspected Freefall source (MIT License, protocol v1 `urn:freefall:protocol:v1`):
  - Wire endpoint: ws://127.0.0.1:8765/v1/session (loopback only by default)
  - Envelope: {"type": str, "id": str, "session": str|None, "ts": float, "data": dict}
  - Client handshake: `session.create` with mode, modes, platform="windows", capture, confirmations
  - Binary media: 13-byte header (>BdI) for JPEG screen / PCM16 24kHz audio

Verified Windows preview limitations in Freefall v0.3.0:
  - `draw` overlay capability is NOT implemented on Windows (`x-draw.x-todo.windows`).
  - Headless `freefall-windows` refuses `--mode drive` (no consent UI).
  - Background mode requires `--private APP` and rejects `WindowsTerminal` / `ApplicationFrameHost`.
  - Unsigned MSI preview; explicit consent is required before sending frames.

SAFETY BOUNDARY FOR TTDBOT-AI:
  - Freefall is 100% OPTIONAL. Pilgrim management, navigation, clipboard, and voice work without it.
  - This adapter NEVER transmits sensitive ID numbers, phones, emails, or screenshots of IDs.
  - This adapter NEVER enables `drive` mode or automates TTD booking form submission.
  - Only loopback URLs (127.0.0.1 / ::1 / localhost) are accepted by default.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import urlparse

from .config import DEFAULT_FREEFALL_URL
from .security import scrub_sensitive_text

FREEFALL_LICENSE = "MIT License (Copyright (c) 2026 Freefall contributors)"
FREEFALL_PROTOCOL_VERSION = "urn:freefall:protocol:v1"

WINDOWS_LIMITATIONS = [
    "Windows preview does not implement on-screen drawing overlays (draw capability unavailable).",
    "Drive mode is refused by headless freefall-windows; TTDBOT-AI enforces dry-run/read-only safety anyway.",
    "Freefall cannot be used to automate TTD booking forms, CAPTCHAs, OTPs, or payments.",
    "TTDBOT-AI never transmits sensitive identity numbers, phone numbers, or emails to Freefall.",
]


def is_loopback_ws_url(url: str) -> bool:
    """Allow only literal loopback WebSocket URLs (ws://127.0.0.1, ::1, localhost)."""
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    if parsed.scheme not in ("ws", "wss"):
        return False
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "ws":
        return host in ("127.0.0.1", "localhost", "::1")
    return host in ("127.0.0.1", "localhost", "::1")


def build_envelope(
    event_type: str,
    data: dict[str, Any],
    session_id: Optional[str] = None,
    msg_id: Optional[str] = None,
) -> dict[str, Any]:
    """Construct a strict Freefall protocol v1 JSON envelope."""
    return {
        "type": event_type,
        "id": msg_id or uuid.uuid4().hex[:16],
        "session": session_id,
        "ts": round(time.time(), 3),
        "data": data,
    }


def build_session_create(
    client_name: str = "TTDBOT-AI/1.0",
    mode: str = "dry-run",
) -> dict[str, Any]:
    """Create a safe Windows dry-run `session.create` envelope matching v1 schema."""
    # Never request drive or background automation from TTDBOT-AI.
    safe_mode = "dry-run" if mode not in ("dry-run", "guide") else mode
    return build_envelope(
        "session.create",
        {
            "client": client_name,
            "displays": [{"id": 1, "width_pt": 1920, "height_pt": 1080, "scale": 1.0, "origin": [0, 0]}],
            "modes": ["dry-run"],
            "mode": safe_mode,
            "input_backend": "dry-run",
            "capabilities": [],
            "drive_consent": False,
            "capture": "app",
            "confirmations": True,
            "platform": "windows",
            "app_notes": False,
        },
        session_id=None,
    )


def build_text_input(text: str, session_id: Optional[str]) -> dict[str, Any]:
    """Build a scrubbed, non-sensitive `input.text.append` message."""
    return build_envelope(
        "input.text.append",
        {"text": scrub_sensitive_text(text)},
        session_id=session_id,
    )


@dataclass
class FreefallStatus:
    enabled: bool = False
    url: str = DEFAULT_FREEFALL_URL
    connected: bool = False
    session_id: Optional[str] = None
    last_checked: Optional[float] = None
    last_error: str = ""
    mode: str = "dry-run"
    hosted_services: list[str] = field(default_factory=list)
    protocol: str = FREEFALL_PROTOCOL_VERSION
    license: str = FREEFALL_LICENSE
    windows_limitations: list[str] = field(default_factory=lambda: list(WINDOWS_LIMITATIONS))

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "url": self.url,
            "connected": self.connected,
            "session_id": self.session_id,
            "last_checked": self.last_checked,
            "last_error": self.last_error,
            "mode": self.mode,
            "hosted_services": self.hosted_services,
            "protocol": self.protocol,
            "license": self.license,
            "windows_limitations": self.windows_limitations,
            "optional": True,
        }


class FreefallAdapter:
    """Independent, fault-tolerant client adapter for an optional local Freefall brain."""

    def __init__(self, url: str = DEFAULT_FREEFALL_URL, enabled: bool = False) -> None:
        self.status = FreefallStatus(enabled=enabled, url=url)

    def configure(self, url: str, enabled: bool) -> FreefallStatus:
        clean_url = (url or DEFAULT_FREEFALL_URL).strip()
        if not is_loopback_ws_url(clean_url):
            self.status.enabled = False
            self.status.connected = False
            self.status.last_error = (
                "Only loopback WebSocket URLs (ws://127.0.0.1:PORT/v1/session) are permitted "
                "for Freefall integration."
            )
            return self.status
        self.status.url = clean_url
        self.status.enabled = bool(enabled)
        if not self.status.enabled:
            self.status.connected = False
            self.status.session_id = None
            self.status.last_error = ""
        return self.status

    async def probe(self, timeout_sec: float = 2.0) -> FreefallStatus:
        """Perform a safe dry-run handshake with a running Freefall brain."""
        self.status.last_checked = time.time()
        if not is_loopback_ws_url(self.status.url):
            self.status.connected = False
            self.status.last_error = "Rejected non-loopback Freefall URL."
            return self.status

        try:
            import websockets
        except ImportError:
            self.status.connected = False
            self.status.last_error = "Python 'websockets' package is not installed."
            return self.status

        try:
            async with websockets.connect(
                self.status.url,
                open_timeout=timeout_sec,
                close_timeout=1.0,
                max_size=1_000_000,
            ) as ws:
                await ws.send(json.dumps(build_session_create()))
                raw = await asyncio.wait_for(ws.recv(), timeout=timeout_sec)
                msg = json.loads(raw)
                if msg.get("type") == "session.created":
                    data = msg.get("data", {})
                    self.status.connected = True
                    self.status.session_id = msg.get("session") or data.get("session_id")
                    self.status.last_error = ""
                    services = data.get("hosted_services") or data.get("services") or []
                    self.status.hosted_services = [str(s) for s in services] if isinstance(services, list) else []
                    return self.status
                self.status.connected = False
                self.status.last_error = f"Unexpected response type from Freefall brain: {msg.get('type')}"
                return self.status
        except Exception as exc:
            self.status.connected = False
            self.status.session_id = None
            self.status.last_error = (
                f"Freefall brain not reachable at {self.status.url} ({type(exc).__name__}). "
                "TTDBOT-AI continues to work normally without Freefall."
            )
            return self.status

    async def send_dry_run_command(self, command_text: str, timeout_sec: float = 3.0) -> dict[str, Any]:
        """Optionally forward a scrubbed, non-sensitive command to Freefall in dry-run mode."""
        if not self.status.enabled:
            return {"ok": False, "reason": "Freefall integration is disabled in Settings."}
        if not is_loopback_ws_url(self.status.url):
            return {"ok": False, "reason": "Only loopback Freefall URLs are allowed."}

        safe_text = scrub_sensitive_text(command_text or "").strip()
        if not safe_text:
            return {"ok": False, "reason": "Command text is empty."}

        try:
            import websockets
        except ImportError:
            return {"ok": False, "reason": "Python 'websockets' package is unavailable."}

        try:
            async with websockets.connect(
                self.status.url,
                open_timeout=timeout_sec,
                close_timeout=1.0,
                max_size=1_000_000,
            ) as ws:
                await ws.send(json.dumps(build_session_create(mode="dry-run")))
                created_raw = await asyncio.wait_for(ws.recv(), timeout=timeout_sec)
                created = json.loads(created_raw)
                if created.get("type") != "session.created":
                    self.status.connected = False
                    return {"ok": False, "reason": "Freefall brain did not complete session handshake."}
                sid = created.get("session")
                self.status.connected = True
                self.status.session_id = sid
                self.status.last_error = ""
                await ws.send(json.dumps(build_text_input(safe_text, sid)))
                # Read up to a couple of reply frames (say/task.updated/error) without blocking
                replies = []
                deadline = time.monotonic() + min(timeout_sec, 1.5)
                while time.monotonic() < deadline and len(replies) < 4:
                    remaining = max(0.05, deadline - time.monotonic())
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
                        frame = json.loads(raw)
                        replies.append({"type": frame.get("type"), "data": frame.get("data", {})})
                        if frame.get("type") in ("error", "say"):
                            break
                    except asyncio.TimeoutError:
                        break
                return {
                    "ok": True,
                    "mode": "dry-run",
                    "sent_text": safe_text,
                    "replies": replies,
                }
        except Exception as exc:
            self.status.connected = False
            self.status.session_id = None
            self.status.last_error = f"Freefall unreachable ({type(exc).__name__})."
            return {"ok": False, "reason": self.status.last_error}
