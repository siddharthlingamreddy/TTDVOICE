"""Security utilities: real AES-256-GCM field encryption, Windows DPAPI key wrapping,
pairing tokens, passphrase-based backup encryption, and PII-safe logging.

Never falls back to plaintext storage. If encryption cannot initialize, an explicit
SecurityError is raised.
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wintypes
import hashlib
import hmac
import logging
import os
import platform
import re
import secrets
from pathlib import Path
from typing import Optional

ENCRYPTED_PREFIX = "enc:v1:aes256gcm:"
KEY_BYTES = 32
NONCE_BYTES = 12
TAG_BYTES = 16
PBKDF2_ITERATIONS = 310_000


class SecurityError(RuntimeError):
    """Raised when encryption, decryption, or key management fails."""


# ---------------------------------------------------------------------------
# AES-256-GCM implementation (Windows CNG bcrypt.dll or `cryptography` pkg)
# ---------------------------------------------------------------------------

def _has_cryptography() -> bool:
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401
        return True
    except ImportError:
        return False


if platform.system() == "Windows":
    _BCRYPT_CHAIN_MODE_GCM = "ChainingModeGCM"
    _BCRYPT_CHAINING_MODE = "ChainingMode"
    _BCRYPT_AES_ALGORITHM = "AES"
    _BCRYPT_AUTH_MODE_INFO_VERSION = 1

    class _BCRYPT_AUTHENTICATED_CIPHER_MODE_INFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.ULONG),
            ("dwInfoVersion", wintypes.ULONG),
            ("pbNonce", ctypes.c_void_p),
            ("cbNonce", wintypes.ULONG),
            ("pbAuthData", ctypes.c_void_p),
            ("cbAuthData", wintypes.ULONG),
            ("pbTag", ctypes.c_void_p),
            ("cbTag", wintypes.ULONG),
            ("pbMacContext", ctypes.c_void_p),
            ("cbMacContext", wintypes.ULONG),
            ("cbAAD", wintypes.ULONG),
            ("cbData", ctypes.c_ulonglong),
            ("dwFlags", wintypes.ULONG),
        ]

    _bcrypt = ctypes.WinDLL("bcrypt")
    _crypt32 = ctypes.WinDLL("crypt32")
    _kernel32 = ctypes.WinDLL("kernel32")

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptProtectData.restype = wintypes.BOOL

    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL

    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p

    # Explicit argtypes/restypes to avoid 64-bit handle truncation.
    _bcrypt.BCryptOpenAlgorithmProvider.argtypes = [
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.ULONG,
    ]
    _bcrypt.BCryptOpenAlgorithmProvider.restype = ctypes.c_long

    _bcrypt.BCryptSetProperty.argtypes = [
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.c_void_p,
        wintypes.ULONG,
        wintypes.ULONG,
    ]
    _bcrypt.BCryptSetProperty.restype = ctypes.c_long

    _bcrypt.BCryptGenerateSymmetricKey.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.c_void_p,
        wintypes.ULONG,
        wintypes.ULONG,
    ]
    _bcrypt.BCryptGenerateSymmetricKey.restype = ctypes.c_long

    _bcrypt.BCryptEncrypt.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.POINTER(wintypes.ULONG),
        wintypes.ULONG,
    ]
    _bcrypt.BCryptEncrypt.restype = ctypes.c_long

    _bcrypt.BCryptDecrypt.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.POINTER(wintypes.ULONG),
        wintypes.ULONG,
    ]
    _bcrypt.BCryptDecrypt.restype = ctypes.c_long

    _bcrypt.BCryptDestroyKey.argtypes = [ctypes.c_void_p]
    _bcrypt.BCryptDestroyKey.restype = ctypes.c_long

    _bcrypt.BCryptCloseAlgorithmProvider.argtypes = [ctypes.c_void_p, wintypes.ULONG]
    _bcrypt.BCryptCloseAlgorithmProvider.restype = ctypes.c_long

    def _cng_aes_gcm_encrypt(key: bytes, nonce: bytes, plaintext: bytes, aad: bytes) -> tuple[bytes, bytes]:
        if len(key) != KEY_BYTES:
            raise SecurityError("AES-256 key must be 32 bytes")
        if len(nonce) != NONCE_BYTES:
            raise SecurityError("GCM nonce must be 12 bytes")

        alg = ctypes.c_void_p()
        hkey = ctypes.c_void_p()
        status = _bcrypt.BCryptOpenAlgorithmProvider(ctypes.byref(alg), _BCRYPT_AES_ALGORITHM, None, 0)
        if status != 0:
            raise SecurityError(f"BCryptOpenAlgorithmProvider failed: 0x{status & 0xFFFFFFFF:08X}")
        try:
            mode_buf = ctypes.create_unicode_buffer(_BCRYPT_CHAIN_MODE_GCM)
            status = _bcrypt.BCryptSetProperty(
                alg, _BCRYPT_CHAINING_MODE, mode_buf, ctypes.sizeof(mode_buf), 0
            )
            if status != 0:
                raise SecurityError(f"BCryptSetProperty(GCM) failed: 0x{status & 0xFFFFFFFF:08X}")

            key_buf = ctypes.create_string_buffer(key, len(key))
            status = _bcrypt.BCryptGenerateSymmetricKey(
                alg, ctypes.byref(hkey), None, 0, key_buf, len(key), 0
            )
            if status != 0:
                raise SecurityError(f"BCryptGenerateSymmetricKey failed: 0x{status & 0xFFFFFFFF:08X}")

            nonce_buf = ctypes.create_string_buffer(nonce, len(nonce))
            aad_buf = ctypes.create_string_buffer(aad, len(aad)) if aad else None
            tag_buf = ctypes.create_string_buffer(TAG_BYTES)

            info = _BCRYPT_AUTHENTICATED_CIPHER_MODE_INFO()
            info.cbSize = ctypes.sizeof(info)
            info.dwInfoVersion = _BCRYPT_AUTH_MODE_INFO_VERSION
            info.pbNonce = ctypes.cast(nonce_buf, ctypes.c_void_p)
            info.cbNonce = len(nonce)
            info.pbAuthData = ctypes.cast(aad_buf, ctypes.c_void_p) if aad_buf is not None else None
            info.cbAuthData = len(aad) if aad else 0
            info.pbTag = ctypes.cast(tag_buf, ctypes.c_void_p)
            info.cbTag = TAG_BYTES

            pt_buf = ctypes.create_string_buffer(plaintext, len(plaintext)) if plaintext else None
            ct_buf = ctypes.create_string_buffer(max(len(plaintext), 1))
            out_len = wintypes.ULONG(0)

            status = _bcrypt.BCryptEncrypt(
                hkey,
                pt_buf,
                len(plaintext),
                ctypes.byref(info),
                None,
                0,
                ct_buf,
                len(plaintext),
                ctypes.byref(out_len),
                0,
            )
            if status != 0:
                raise SecurityError(f"BCryptEncrypt failed: 0x{status & 0xFFFFFFFF:08X}")
            return ct_buf.raw[: out_len.value], tag_buf.raw[:TAG_BYTES]
        finally:
            if hkey.value:
                _bcrypt.BCryptDestroyKey(hkey)
            if alg.value:
                _bcrypt.BCryptCloseAlgorithmProvider(alg, 0)

    def _cng_aes_gcm_decrypt(key: bytes, nonce: bytes, ciphertext: bytes, tag: bytes, aad: bytes) -> bytes:
        if len(key) != KEY_BYTES:
            raise SecurityError("AES-256 key must be 32 bytes")
        if len(nonce) != NONCE_BYTES:
            raise SecurityError("GCM nonce must be 12 bytes")
        if len(tag) != TAG_BYTES:
            raise SecurityError("GCM tag must be 16 bytes")

        alg = ctypes.c_void_p()
        hkey = ctypes.c_void_p()
        status = _bcrypt.BCryptOpenAlgorithmProvider(ctypes.byref(alg), _BCRYPT_AES_ALGORITHM, None, 0)
        if status != 0:
            raise SecurityError(f"BCryptOpenAlgorithmProvider failed: 0x{status & 0xFFFFFFFF:08X}")
        try:
            mode_buf = ctypes.create_unicode_buffer(_BCRYPT_CHAIN_MODE_GCM)
            status = _bcrypt.BCryptSetProperty(
                alg, _BCRYPT_CHAINING_MODE, mode_buf, ctypes.sizeof(mode_buf), 0
            )
            if status != 0:
                raise SecurityError(f"BCryptSetProperty(GCM) failed: 0x{status & 0xFFFFFFFF:08X}")

            key_buf = ctypes.create_string_buffer(key, len(key))
            status = _bcrypt.BCryptGenerateSymmetricKey(
                alg, ctypes.byref(hkey), None, 0, key_buf, len(key), 0
            )
            if status != 0:
                raise SecurityError(f"BCryptGenerateSymmetricKey failed: 0x{status & 0xFFFFFFFF:08X}")

            nonce_buf = ctypes.create_string_buffer(nonce, len(nonce))
            aad_buf = ctypes.create_string_buffer(aad, len(aad)) if aad else None
            tag_buf = ctypes.create_string_buffer(tag, len(tag))

            info = _BCRYPT_AUTHENTICATED_CIPHER_MODE_INFO()
            info.cbSize = ctypes.sizeof(info)
            info.dwInfoVersion = _BCRYPT_AUTH_MODE_INFO_VERSION
            info.pbNonce = ctypes.cast(nonce_buf, ctypes.c_void_p)
            info.cbNonce = len(nonce)
            info.pbAuthData = ctypes.cast(aad_buf, ctypes.c_void_p) if aad_buf is not None else None
            info.cbAuthData = len(aad) if aad else 0
            info.pbTag = ctypes.cast(tag_buf, ctypes.c_void_p)
            info.cbTag = len(tag)

            ct_buf = ctypes.create_string_buffer(ciphertext, len(ciphertext)) if ciphertext else None
            pt_buf = ctypes.create_string_buffer(max(len(ciphertext), 1))
            out_len = wintypes.ULONG(0)

            status = _bcrypt.BCryptDecrypt(
                hkey,
                ct_buf,
                len(ciphertext),
                ctypes.byref(info),
                None,
                0,
                pt_buf,
                len(ciphertext),
                ctypes.byref(out_len),
                0,
            )
            if status != 0:
                raise SecurityError("Decryption failed: ciphertext tampered or invalid key")
            return pt_buf.raw[: out_len.value]
        finally:
            if hkey.value:
                _bcrypt.BCryptDestroyKey(hkey)
            if alg.value:
                _bcrypt.BCryptCloseAlgorithmProvider(alg, 0)

    def _dpapi_protect(data: bytes, description: str = "TTDBOT-AI") -> bytes:
        in_buf = ctypes.create_string_buffer(data, len(data))
        in_blob = _DATA_BLOB(len(data), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
        out_blob = _DATA_BLOB()
        # CRYPTPROTECT_UI_FORBIDDEN = 0x1
        ok = _crypt32.CryptProtectData(
            ctypes.byref(in_blob), description, None, None, None, 0x1, ctypes.byref(out_blob)
        )
        if not ok:
            raise SecurityError("Windows DPAPI CryptProtectData failed")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            _kernel32.LocalFree(out_blob.pbData)

    def _dpapi_unprotect(blob: bytes) -> bytes:
        in_buf = ctypes.create_string_buffer(blob, len(blob))
        in_blob = _DATA_BLOB(len(blob), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
        out_blob = _DATA_BLOB()
        ok = _crypt32.CryptUnprotectData(
            ctypes.byref(in_blob), None, None, None, None, 0x1, ctypes.byref(out_blob)
        )
        if not ok:
            raise SecurityError("Windows DPAPI CryptUnprotectData failed (wrong user or corrupt key)")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            _kernel32.LocalFree(out_blob.pbData)


def aes_gcm_encrypt(key: bytes, plaintext: bytes, aad: bytes = b"") -> tuple[bytes, bytes, bytes]:
    """Encrypt bytes with AES-256-GCM. Returns (nonce, ciphertext, tag)."""
    nonce = os.urandom(NONCE_BYTES)
    if _has_cryptography():
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        ct_and_tag = AESGCM(key).encrypt(nonce, plaintext, aad or None)
        return nonce, ct_and_tag[:-TAG_BYTES], ct_and_tag[-TAG_BYTES:]
    if platform.system() == "Windows":
        ct, tag = _cng_aes_gcm_encrypt(key, nonce, plaintext, aad)
        return nonce, ct, tag
    raise SecurityError("No AES-256-GCM backend available. Install the 'cryptography' package.")


def aes_gcm_decrypt(key: bytes, nonce: bytes, ciphertext: bytes, tag: bytes, aad: bytes = b"") -> bytes:
    """Decrypt and authenticate AES-256-GCM bytes."""
    if _has_cryptography():
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        try:
            return AESGCM(key).decrypt(nonce, ciphertext + tag, aad or None)
        except Exception as exc:
            raise SecurityError("Decryption failed: ciphertext tampered or invalid key") from exc
    if platform.system() == "Windows":
        return _cng_aes_gcm_decrypt(key, nonce, ciphertext, tag, aad)
    raise SecurityError("No AES-256-GCM backend available. Install the 'cryptography' package.")


def encryption_backend_name() -> str:
    if _has_cryptography():
        return "AES-256-GCM (cryptography/OpenSSL)"
    if platform.system() == "Windows":
        return "AES-256-GCM (Windows CNG bcrypt.dll)"
    return "unavailable"


def key_protection_name() -> str:
    if platform.system() == "Windows":
        return "Windows DPAPI (CurrentUser)"
    return "local file (0600 permissions)"


def _restrict_file_permissions(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


class FieldCipher:
    """Encrypts sensitive pilgrim fields at rest with AES-256-GCM + DPAPI-wrapped key."""

    def __init__(self, key_path: Path, raw_key: Optional[bytes] = None) -> None:
        self.key_path = key_path
        if raw_key is not None:
            if len(raw_key) != KEY_BYTES:
                raise SecurityError("raw_key must be exactly 32 bytes")
            self._key = raw_key
        else:
            self._key = self._load_or_create_key()

    def _load_or_create_key(self) -> bytes:
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        if self.key_path.exists():
            blob = self.key_path.read_bytes()
            if platform.system() == "Windows":
                key = _dpapi_unprotect(blob)
            else:
                key = blob
            if len(key) != KEY_BYTES:
                raise SecurityError("Stored master key has invalid length")
            return key

        key = secrets.token_bytes(KEY_BYTES)
        if platform.system() == "Windows":
            protected = _dpapi_protect(key, "TTDBOT-AI Master Key")
            self.key_path.write_bytes(protected)
        else:
            self.key_path.write_bytes(key)
        _restrict_file_permissions(self.key_path)
        return key

    def encrypt_str(self, value: Optional[str], aad: str = "") -> str:
        """Encrypt a string field. Returns empty string for empty/None values."""
        if not value:
            return ""
        nonce, ct, tag = aes_gcm_encrypt(
            self._key, value.encode("utf-8"), aad.encode("utf-8")
        )
        payload = nonce + ct + tag
        return ENCRYPTED_PREFIX + base64.urlsafe_b64encode(payload).decode("ascii")

    def decrypt_str(self, token: Optional[str], aad: str = "") -> str:
        """Decrypt an encrypted string field."""
        if not token:
            return ""
        if not token.startswith(ENCRYPTED_PREFIX):
            raise SecurityError("Refusing to read unencrypted value in protected field")
        raw_b64 = token[len(ENCRYPTED_PREFIX) :]
        try:
            payload = base64.urlsafe_b64decode(raw_b64.encode("ascii"))
        except Exception as exc:
            raise SecurityError("Corrupt encrypted field encoding") from exc
        if len(payload) < NONCE_BYTES + TAG_BYTES:
            raise SecurityError("Truncated encrypted field")
        nonce = payload[:NONCE_BYTES]
        tag = payload[-TAG_BYTES:]
        ct = payload[NONCE_BYTES:-TAG_BYTES]
        pt = aes_gcm_decrypt(self._key, nonce, ct, tag, aad.encode("utf-8"))
        return pt.decode("utf-8")

    def verify_roundtrip(self) -> bool:
        probe = "ttdbot-ai-crypto-selftest"
        enc = self.encrypt_str(probe, aad="selftest")
        dec = self.decrypt_str(enc, aad="selftest")
        return hmac.compare_digest(probe, dec)


def encrypt_with_passphrase(data: bytes, passphrase: str) -> bytes:
    """Encrypt backup/export bytes with PBKDF2-HMAC-SHA256 + AES-256-GCM."""
    if not passphrase or len(passphrase) < 6:
        raise SecurityError("Backup passphrase must be at least 6 characters")
    salt = os.urandom(16)
    key = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, PBKDF2_ITERATIONS, dklen=KEY_BYTES)
    header = b"TTDBOTBAK1" + salt
    nonce, ct, tag = aes_gcm_encrypt(key, data, aad=header)
    return header + nonce + tag + ct


def decrypt_with_passphrase(blob: bytes, passphrase: str) -> bytes:
    """Decrypt backup/export bytes encrypted by encrypt_with_passphrase."""
    if len(blob) < 10 + 16 + NONCE_BYTES + TAG_BYTES or not blob.startswith(b"TTDBOTBAK1"):
        raise SecurityError("Invalid encrypted backup format")
    header = blob[:26]
    salt = blob[10:26]
    nonce = blob[26 : 26 + NONCE_BYTES]
    tag = blob[26 + NONCE_BYTES : 26 + NONCE_BYTES + TAG_BYTES]
    ct = blob[26 + NONCE_BYTES + TAG_BYTES :]
    key = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, PBKDF2_ITERATIONS, dklen=KEY_BYTES)
    return aes_gcm_decrypt(key, nonce, ct, tag, aad=header)


# ---------------------------------------------------------------------------
# Pairing token management (local API auth)
# ---------------------------------------------------------------------------

def load_or_create_pairing_token(token_path: Path, force_rotate: bool = False) -> str:
    """Load or generate a 32-byte URL-safe pairing token protected by DPAPI on Windows."""
    token_path.parent.mkdir(parents=True, exist_ok=True)
    if token_path.exists() and not force_rotate:
        blob = token_path.read_bytes()
        try:
            raw = _dpapi_unprotect(blob) if platform.system() == "Windows" else blob
            token = raw.decode("ascii").strip()
            if len(token) >= 24:
                return token
        except Exception:
            pass
    token = secrets.token_urlsafe(24)
    raw = token.encode("ascii")
    data = _dpapi_protect(raw, "TTDBOT-AI Pairing Token") if platform.system() == "Windows" else raw
    token_path.write_bytes(data)
    _restrict_file_permissions(token_path)
    return token


def verify_token(provided: Optional[str], expected: str) -> bool:
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def mask_sensitive(value: Optional[str], visible_tail: int = 4) -> str:
    """Mask an ID number, phone, or email for safe display."""
    if not value:
        return ""
    stripped = value.strip()
    if "@" in stripped:
        local, _, domain = stripped.partition("@")
        lead = local[:1] if local else ""
        return f"{lead}•••@{domain}"
    clean = re.sub(r"\s+", "", stripped)
    if len(clean) <= visible_tail:
        return "•" * len(clean)
    return "•" * (len(clean) - visible_tail) + clean[-visible_tail:]


def scrub_sensitive_text(text: str) -> str:
    """Strip likely ID numbers (Aadhaar 12-digit, PAN, Passport, phone, email) from text/logs."""
    if not text:
        return ""
    # Aadhaar-like 12-digit numbers (with optional spaces/dashes)
    out = re.sub(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b", "[REDACTED-ID]", text)
    # Indian PAN format ABCDE1234F
    out = re.sub(r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b", "[REDACTED-ID]", out)
    # Phone numbers (10+ digits)
    out = re.sub(r"\+?\d[\d\s-]{8,14}\d", "[REDACTED-NUMBER]", out)
    # Emails
    out = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[REDACTED-EMAIL]", out)
    # Passport-like (1 letter + 7 digits)
    out = re.sub(r"\b[A-Za-z]\d{7}\b", "[REDACTED-ID]", out)
    return out


class PIIScrubbingFilter(logging.Filter):
    """Logging filter that ensures personal identifiers never hit log files."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            scrubbed = scrub_sensitive_text(msg)
            if scrubbed != msg:
                record.msg = scrubbed
                record.args = ()
        except Exception:
            record.msg = "[LOG-SCRUB-ERROR]"
            record.args = ()
        return True
