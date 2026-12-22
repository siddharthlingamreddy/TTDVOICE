# Troubleshooting Guide

## Local desktop service disconnected
- Ensure `Start-TTDBOT-AI.bat` (or `python -m backend.run_server`) is running.
- Check the top console output for the exact URL and port (if `47821` was busy, TTDBOT-AI automatically selects the next free localhost port).
- Click **Reconnect** in the top banner.

## Pairing token rejected (401 Unauthorized)
- Copy the current pairing token printed by `Start-TTDBOT-AI.bat` (or from **Settings → Desktop / Web Pairing → Copy Pairing Token** in an already-paired window).
- If you rotated the token, older browser tabs must enter the new token.

## Clipboard copy failed or busy
- Windows error `5` (`ERROR_ACCESS_DENIED`): another application (e.g., clipboard manager, Remote Desktop, password manager) is temporarily locking the clipboard. Retry after a second.
- If a non-sensitive copy fails in the backend, TTDBOT-AI attempts the browser Clipboard API as a fallback. Sensitive copies never bypass confirmation.

## Microphone permission denied or speech recognition unavailable
- Browser Web Speech API requires **Microsoft Edge** or **Google Chrome**.
- Allow microphone access under **Windows Settings → Privacy & security → Microphone**, and allow the `127.0.0.1` site permission in your browser.
- **Note:** In offline environments, some browser speech services return a `network` error. You can always use the **typed command box** on both the **Pilgrims** and **Voice Assistant** tabs — deterministic parsing works 100% offline.

## Freefall shows "Offline" or "Disconnected"
- Freefall is completely **optional**. All pilgrim management, navigation, clipboard, and deterministic voice features continue working normally without Freefall.
- To connect an optional local Freefall brain, ensure it is listening on `ws://127.0.0.1:8765/v1/session` and click **Settings → Freefall Integration → Test Connection**.
- Non-loopback URLs (e.g. `ws://192.168.x.x:...`) are intentionally rejected for security.

## Always-on-top ("Pin") says unsupported
- Always-on-top uses Win32 `SetWindowPos` and works when launched through `Start-TTDBOT-AI.bat` / `Start-TTDBOT-AI.ps1` (dedicated `--app` window). Regular browser tabs cannot be pinned by localhost servers.

## Database integrity or backup restore errors
- Every backup created in **Settings → Database Backup** is checked with `PRAGMA integrity_check` before restoring.
- Corrupt or non-TTDBOT-AI `.db` files are safely rejected without overwriting your live database.
- Backups are stored under `%LOCALAPPDATA%\TTDBOT-AI\backups\`.

## Key decryption failed after switching Windows user account
- The master key is wrapped using **Windows DPAPI (CurrentUser)**. Moving `%LOCALAPPDATA%\TTDBOT-AI\ttdbot_ai.db` to a different Windows user or PC without exporting a passphrase-encrypted JSON backup first will prevent decrypting sensitive fields.
- Always use **Settings → Export Encrypted (Full)** when migrating between machines.
