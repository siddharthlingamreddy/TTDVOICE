# TTDBOT-AI

**TTDBOT-AI** is an independent, local-first, voice-assisted pilgrim management and clipboard desktop/web companion built for Tirumala Tirupati Devasthanams (TTD) ticket-booking preparation.

> **Project Isolation:** TTDBOT-AI is a completely standalone product in `TTDBOT-AI/`. It does not touch, modify, or deploy to the existing `TTDBOT` repository.

> **Booking Safety:** TTDBOT-AI is strictly a personal information and clipboard assistant. It never automates TTD form submission, payments, OTPs, CAPTCHAs, or queues, and never injects scripts into `https://ttdevasthanams.ap.gov.in/`.

---

## Key Features

- **Pilgrim Management Engine** — Add, edit, securely delete, search, sort, group into families, jump directly, and navigate Previous/Next with live position (`3 of 10`). Supports TTD official fields (`full_name`, `age`, `gender`, `id_type`, encrypted `id_number`, optional `gothram`, encrypted `phone`/`email`, and `notes`).
- **Advanced Clipboard Engine** — Direct Win32 Unicode (`CF_UNICODETEXT`) clipboard writes with **read-back verification** so success is never claimed falsely. Supports Copy Name, Age, Gender, ID Type, Gothram, Notes, and **Copy All (non-sensitive only)** with configurable field order and templates (`labeled`, `compact`, `tsv`, `single_line`, `custom`). Sensitive fields are masked, excluded from Copy All, require explicit confirmation, and auto-clear after a configurable delay.
- **Voice Assistant** — Deterministic local command parser (zero AI cost, zero PII sent to any model) supporting navigation, copy requests, ambiguity clarification, repeated-command deduplication, browser Web Speech API mic input (with fallback command box), optional spoken confirmations, and sensitive-digit transcript scrubbing.
- **Dates & Darshan Slots** — Primary, secondary, and third preferred dates plus preferred and backup slots. Clearly marked as personal preferences (never live availability or confirmed reservations).
- **Optional Freefall Integration** — Independent adapter implementing the verified Freefall v1 WebSocket protocol (`ws://127.0.0.1:8765/v1/session`, MIT License) strictly in read-only/dry-run mode. Works 100% without Freefall.
- **Local-First Security** — SQLite (WAL mode + versioned migrations + integrity check + online backup/restore), real **AES-256-GCM** field encryption (Windows CNG `bcrypt.dll`), **Windows DPAPI** key wrapping, HMAC-SHA256 blind-index duplicate detection, strict `127.0.0.1` binding, explicit pairing-token auth, Host-header DNS-rebinding guard, CSP headers, and PII-scrubbing log filter.
- **Desktop & Web Companion** — Dark theme (default) and optional light theme, exactly 4 tabs (**Pilgrims**, **Voice Assistant**, **Dates & Slots**, **Settings**), compact side-by-side companion mode, optional Win32 always-on-top pin, and responsive web layout.

---

## Quick Start on Windows

### Option 1: Double-click launcher (Recommended)
Run:
```bat
Start-TTDBOT-AI.bat
```
Or in PowerShell (supports compact side-by-side mode):
```powershell
.\Start-TTDBOT-AI.ps1 -Compact
```

### Option 2: Web Companion / Manual Backend
```powershell
python -m backend.run_server --port 47821
```
Open `http://127.0.0.1:47821/` in Edge or Chrome and enter the **Pairing Token** printed in the console.

---

## Voice Commands (Deterministic Local Parser)

| Command | Action |
|---|---|
| `"Show the first pilgrim."` | Jumps to pilgrim #1 |
| `"Show Rama Rao."` | Selects matching pilgrim (asks for clarification if ambiguous) |
| `"Next pilgrim."` / `"Previous pilgrim."` | Moves forward/back |
| `"Go to pilgrim five."` | Jumps to pilgrim #5 |
| `"Copy name."` / `"Copy age."` / `"Copy gender."` / `"Copy ID type."` | Copies permitted field after showing selected pilgrim name |
| `"Copy all details."` | Copies formatted non-sensitive details only |
| `"Copy ID number."` | Always requires explicit confirmation first |
| `"Show my preferred date."` / `"Show my preferred time slot."` | Opens Dates & Slots summary |
| `"Stop."` | Immediately stops listening and spoken feedback |

---

## Project Structure

```
TTDBOT-AI/
├── backend/              # FastAPI localhost API, SQLite, CNG/DPAPI crypto, clipboard, voice, Freefall adapter
├── web/                  # Zero-build ES-module UI (desktop & web companion)
├── desktop/              # Windows app-window launcher & Win32 always-on-top helper
├── src-tauri/            # Optional Tauri 2 MSI/NSIS packaging wrapper
├── tests/                # Automated unit, security, clipboard, voice, Freefall & API tests
├── docs/                 # Windows build, security/privacy, and troubleshooting guides
├── Start-TTDBOT-AI.bat   # One-click Windows launcher
└── Start-TTDBOT-AI.ps1   # PowerShell launcher (-Compact, -WebOnly, -Port)
```

---

## Running Automated Tests

```powershell
python -m unittest discover -s tests -t . -v
```

---

## Documentation

- [Windows Build & Tauri 2 Packaging](docs/WINDOWS_BUILD.md)
- [Security, Privacy & Booking Safety](docs/SECURITY_PRIVACY.md)
- [Troubleshooting Guide](docs/TROUBLESHOOTING.md)
