from __future__ import annotations

import platform
import unittest

from backend.clipboard_engine import (
    ClipboardError,
    clear_system_clipboard_if_matches,
    format_copy_all,
    format_single_field,
    read_system_clipboard,
    write_system_clipboard,
)


class TestClipboard(unittest.TestCase):
    def setUp(self) -> None:
        self.pilgrim = {
            "full_name": "Rama Rao",
            "age": 54,
            "gender": "Male",
            "id_type": "Aadhaar Card",
            "gothram": "Bharadwaja",
            "notes": "Morning slot",
            "id_number": "1234 5678 9012",
            "phone": "9876543210",
            "email": "rama@example.com",
        }

    def test_copy_all_formats_exclude_sensitive_fields(self) -> None:
        labeled = format_copy_all(self.pilgrim, fmt="labeled")
        self.assertIn("Full Name: Rama Rao", labeled)
        self.assertIn("ID Type: Aadhaar Card", labeled)
        self.assertNotIn("1234", labeled)
        self.assertNotIn("9876543210", labeled)
        self.assertNotIn("rama@example.com", labeled)

        compact = format_copy_all(self.pilgrim, ["full_name", "age"], fmt="compact")
        self.assertEqual(compact, "Rama Rao\n54")

        tsv = format_copy_all(self.pilgrim, ["full_name", "age", "gender"], fmt="tsv")
        self.assertEqual(tsv, "Rama Rao\t54\tMale")

        # Even if user forces {id_number} in custom template, it MUST be blocked
        custom = format_copy_all(
            self.pilgrim,
            fmt="custom",
            custom_template="{full_name} / {id_number} / {phone} / {email}",
        )
        self.assertNotIn("1234", custom)
        self.assertNotIn("9876543210", custom)
        self.assertNotIn("rama@example.com", custom)
        self.assertIn("[EXCLUDED]", custom)

    def test_sensitive_single_field_requires_explicit_opt_in(self) -> None:
        with self.assertRaises(ClipboardError):
            format_single_field(self.pilgrim, "id_number", allow_sensitive=False)
        with self.assertRaises(ClipboardError):
            format_single_field(self.pilgrim, "phone", allow_sensitive=False)

        val, is_sens = format_single_field(self.pilgrim, "id_number", allow_sensitive=True)
        self.assertTrue(is_sens)
        self.assertEqual(val, "1234 5678 9012")

        val2, is_sens2 = format_single_field(self.pilgrim, "full_name", allow_sensitive=False)
        self.assertFalse(is_sens2)
        self.assertEqual(val2, "Rama Rao")

    @unittest.skipUnless(platform.system() == "Windows", "Win32 clipboard test runs on Windows")
    def test_live_win32_unicode_clipboard_roundtrip(self) -> None:
        sentinel = "TTDBOT-AI Test — రామా రావు 123"
        try:
            res = write_system_clipboard(sentinel, verify=True)
        except ClipboardError as exc:
            self.skipTest(f"OS clipboard unavailable in current session: {exc}")
        self.assertTrue(res["ok"])
        self.assertTrue(res["verified"])
        self.assertEqual(read_system_clipboard(), sentinel)

        # Should NOT clear if text changed
        self.assertFalse(clear_system_clipboard_if_matches("something-else"))
        self.assertEqual(read_system_clipboard(), sentinel)
        # SHOULD clear when matching sentinel
        self.assertTrue(clear_system_clipboard_if_matches(sentinel))
        self.assertEqual(read_system_clipboard(), "")


if __name__ == "__main__":
    unittest.main()
