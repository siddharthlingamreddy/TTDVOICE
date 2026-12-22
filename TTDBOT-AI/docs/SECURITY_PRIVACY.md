# Security, Privacy & Booking Safety

## 1. Local-First Data Storage
- Database file: `%LOCALAPPDATA%\TTDBOT-AI\ttdbot_ai.db` (SQLite 3 with WAL mode, `PRAGMA foreign_keys = ON`, `PRAGMA secure_delete = ON`).
- Schema migrations are tracked in `schema_migrations`.
- Override storage location with `TTDBOT_DATA_DIR` for isolated testing or portable folders.

## 2. Encryption & Key Management
- **Sensitive fields encrypted at rest:** `id_number`, `phone`, `email`.
- **Algorithm:** Real **AES-256-GCM** authenticated encryption (`enc:v1:aes256gcm:...`) using:
  - Windows native CNG (`bcrypt.dll`) on Windows, with fresh 12-byte CSPRNG nonces (`os.urandom(12)`) and 16-byte authentication tags.
  - Associated Authenticated Data (AAD) binds each ciphertext to its specific column (`pilgrim:id_number`, `pilgrim:phone`, `pilgrim:email`), blocking cross-column substitution.
  - Optional portable fallback via `cryptography.hazmat.primitives.ciphers.aead.AESGCM` on non-Windows systems.
- **No plaintext fallback:** If encryption fails or a protected column contains unencrypted data, `SecurityError` is raised.
- **Key storage:** Random 256-bit master key wrapped using **Windows DPAPI** (`crypt32.dll`, `CryptProtectData`, CurrentUser scope) stored at `%LOCALAPPDATA%\TTDBOT-AI\master.key.dpapi`. Zero hardcoded secrets exist in source code.
- **Duplicate detection without plaintext:** Stored `id_number_hash` is an **HMAC-SHA256** blind index keyed with a domain-separated key derived from the master key.
- **Encrypted exports:** Including sensitive fields in JSON export requires a user passphrase (min 6 chars), derived with `PBKDF2-HMAC-SHA256` (`310,000` iterations) and encrypted with AES-256-GCM.

## 3. Clipboard Protection
- **Copy All** strictly excludes `id_number`, `phone`, and `email` — even if custom templates explicitly reference `{id_number}`, `{phone}`, or `{email}`.
- Copying any sensitive field requires explicit user confirmation AND `confirm_sensitive: true` enforced server-side.
- Successful sensitive clipboard copies schedule automatic clearing (default 30 seconds) — clearing occurs **only if** the clipboard still matches the sensitive value copied.
- The Windows clipboard writer reads back the written Unicode text before reporting success.

## 4. Network & API Boundaries
- Backend binds exclusively to `127.0.0.1` (loopback only).
- All `/api/*` endpoints (except `/api/health` and `/api/pair`) require a constant-time-verified pairing token (`X-TTDBOT-Token` or Bearer token).
- Desktop launcher passes the pairing token in the URL fragment (`#pair=...`) so it never hits HTTP access logs.
- Middleware enforces strict `Host` allow-list (`127.0.0.1`, `localhost`, `::1`) to prevent DNS-rebinding attacks, restricts CORS to localhost origins, and sets `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: no-referrer`.
- A hosted web page cannot access the local SQLite database directly.

## 5. Logging & Voice Privacy
- `PIIScrubbingFilter` scrubs Aadhaar-like 12-digit numbers, PAN numbers, passport numbers, phone numbers, and email addresses from logs and voice transcripts.
- Audit logs record only non-PII action names, status, and timestamps.
- Deterministic voice command parsing runs 100% locally. No audio, screenshots, or pilgrim records are sent to external AI providers.

## 6. Freefall Integration Data Flow
- Inspected repository: `https://github.com/walidboulanouar/freefall` (MIT License, Copyright 2026 Freefall contributors).
- Adapter implements protocol `urn:freefall:protocol:v1` over loopback WebSocket only (`ws://127.0.0.1:8765/v1/session`).
- Strictly forces `mode: "dry-run"`, `drive_consent: false`, `capture: "app"`, and scrubs sensitive IDs from outbound text.
- Verified Windows preview limitations: no on-screen drawing overlays (`draw`), no headless `drive` mode, unsigned MSI preview.

## 7. Official Booking Safety Boundaries
TTDBOT-AI **never**:
- Bypasses CAPTCHAs or OTPs.
- Manipulates queues or evades anti-bot controls.
- Automates protected TTD form submission or payments.
- Injects scripts into `https://ttdevasthanams.ap.gov.in/`.
- Circumvents copy/paste/autofill restrictions.

## 8. Secure Deletion
Deleting a pilgrim overwrites sensitive columns (`full_name`, `id_number_enc`, `id_number_hash`, `phone_enc`, `email_enc`, `gothram`, `notes`) inside a transaction with `PRAGMA secure_delete = ON` before deleting the row. Full wipe additionally executes `VACUUM`.
