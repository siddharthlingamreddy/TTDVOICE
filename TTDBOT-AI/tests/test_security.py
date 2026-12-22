from __future__ import annotations

import logging
import tempfile
import unittest
from pathlib import Path

from backend.security import (
    ENCRYPTED_PREFIX,
    FieldCipher,
    PIIScrubbingFilter,
    SecurityError,
    decrypt_with_passphrase,
    encrypt_with_passphrase,
    load_or_create_pairing_token,
    mask_sensitive,
    scrub_sensitive_text,
    verify_token,
)


class TestSecurity(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_field_cipher_roundtrip_and_dpapi_persistence(self) -> None:
        key_path = self.dir / "master.key.dpapi"
        c1 = FieldCipher(key_path)
        self.assertTrue(key_path.exists())
        self.assertTrue(c1.verify_roundtrip())

        secret = "1234 5678 9012"
        enc1 = c1.encrypt_str(secret, aad="pilgrim:id_number")
        enc2 = c1.encrypt_str(secret, aad="pilgrim:id_number")
        self.assertTrue(enc1.startswith(ENCRYPTED_PREFIX))
        self.assertNotIn("1234", enc1)
        self.assertNotEqual(enc1, enc2, "Fresh CSPRNG nonce must produce distinct ciphertexts")

        # Re-open from DPAPI-protected key file on disk
        c2 = FieldCipher(key_path)
        self.assertEqual(c2.decrypt_str(enc1, aad="pilgrim:id_number"), secret)

    def test_aad_mismatch_and_tamper_rejected(self) -> None:
        cipher = FieldCipher(self.dir / "k.dpapi")
        enc = cipher.encrypt_str("ABCDE1234F", aad="pilgrim:id_number")

        with self.assertRaises(SecurityError):
            cipher.decrypt_str(enc, aad="pilgrim:phone")

        # Flip last character of base64 payload to tamper tag/ciphertext
        flipped = enc[:-2] + ("A" if enc[-2] != "A" else "B") + enc[-1]
        with self.assertRaises(SecurityError):
            cipher.decrypt_str(flipped, aad="pilgrim:id_number")

        # Plaintext inside protected column must be refused
        with self.assertRaises(SecurityError):
            cipher.decrypt_str("123456789012", aad="pilgrim:id_number")

    def test_passphrase_backup_encryption(self) -> None:
        data = b'{"secret":"pilgrim-test-payload"}'
        blob = encrypt_with_passphrase(data, "strong-pass-123")
        self.assertNotIn(b"pilgrim-test-payload", blob)
        self.assertEqual(decrypt_with_passphrase(blob, "strong-pass-123"), data)

        with self.assertRaises(SecurityError):
            decrypt_with_passphrase(blob, "wrong-pass-123")
        with self.assertRaises(SecurityError):
            encrypt_with_passphrase(data, "short")

    def test_pairing_token_lifecycle(self) -> None:
        tok_path = self.dir / "pairing.token.dpapi"
        t1 = load_or_create_pairing_token(tok_path)
        self.assertGreaterEqual(len(t1), 24)
        self.assertEqual(load_or_create_pairing_token(tok_path), t1)
        self.assertTrue(verify_token(t1, t1))
        self.assertFalse(verify_token(t1 + "x", t1))
        t2 = load_or_create_pairing_token(tok_path, force_rotate=True)
        self.assertNotEqual(t1, t2)

    def test_masking_and_pii_log_scrubbing(self) -> None:
        self.assertEqual(mask_sensitive("1234 5678 9012", 4), "••••••••9012")
        self.assertEqual(mask_sensitive("rama@example.com"), "r•••@example.com")

        raw = "Copy Aadhaar 1234 5678 9012 or PAN ABCDE1234F or email dev@test.com or +91 9876543210"
        scrubbed = scrub_sensitive_text(raw)
        for leak in ("1234 5678 9012", "ABCDE1234F", "dev@test.com", "9876543210"):
            self.assertNotIn(leak, scrubbed)

        filt = PIIScrubbingFilter()
        rec = logging.LogRecord("t", logging.INFO, "", 1, "User %s", ("123456789012",), None)
        filt.filter(rec)
        self.assertNotIn("123456789012", rec.getMessage())


if __name__ == "__main__":
    unittest.main()
