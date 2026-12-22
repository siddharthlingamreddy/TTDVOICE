# Windows Build & Packaging Guide

## 1. Running Right Now (Zero Extra Build Tools)

TTDBOT-AI runs immediately on Windows using:
- **Python 3.11+** (tested on **Python 3.14.7**)
- Installed Python packages listed in `requirements.txt` (`fastapi`, `uvicorn`, `pydantic`, `websockets`, `httpx`)
- Built-in Windows APIs (`bcrypt.dll` AES-256-GCM, `crypt32.dll` DPAPI, `user32.dll` clipboard & `SetWindowPos`)
- **Microsoft Edge** (or Google Chrome) for dedicated `--app` desktop companion window mode

Launch:
```bat
Start-TTDBOT-AI.bat
```
Compact side-by-side mode (ideal beside `https://ttdevasthanams.ap.gov.in/`):
```powershell
.\Start-TTDBOT-AI.ps1 -Compact
```

---

## 2. Optional Tauri 2 MSI / NSIS Packaging

A Tauri 2 configuration is included in `src-tauri/` pointing directly to `../web` so there is no duplicate frontend code.

### Why packaging was not built in this environment
During inspection, the following build tools were **not installed** on this machine:
- `rustc` / `cargo` (Rust toolchain)
- `node` / `npm` (optional, for `@tauri-apps/cli`)

(WebView2 Runtime `159.0.4402.72` **is** already installed.)

### Exact steps to build the Windows `.msi` / `.exe` installer

1. Install Rust via `winget` or https://rustup.rs/:
   ```powershell
   winget install Rustlang.Rustup
   ```
2. Install Visual Studio Build Tools (C++ Desktop workload) if not already present.
3. Install the Tauri CLI:
   ```powershell
   cargo install tauri-cli --version "^2"
   ```
4. Build the installer from `TTDBOT-AI/`:
   ```powershell
   cargo tauri build
   ```
   Output installers are written to `src-tauri/target/release/bundle/msi/` and `.../nsis/`.

> **Important:** The Tauri shell expects the local Python backend (`python -m backend.run_server`) to be running on `127.0.0.1:47821`. Do not publish or distribute installers with embedded user databases or pairing tokens.
