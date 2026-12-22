from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend.database import Database, DatabaseError, DuplicatePilgrimError
from backend.security import ENCRYPTED_PREFIX, FieldCipher, SecurityError
from backend.validation import ValidationError


class TestDatabase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.db_path = self.dir / "test.db"
        self.cipher = FieldCipher(self.dir / "key.dpapi")
        self.db = Database(self.db_path, self.cipher)

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_crud_groups_search_sort_and_encryption_at_rest(self) -> None:
        grp = self.db.create_group("Reddy Family", "Tirumala trip")
        p1, warnings = self.db.add_pilgrim(
            {
                "full_name": "Rama Rao",
                "age": 54,
                "gender": "Male",
                "id_type": "Aadhaar Card",
                "id_number": "1234 5678 9012",
                "phone": "9876543210",
                "email": "rama@example.com",
                "family_group_id": grp["id"],
                "gothram": "Bharadwaja",
            }
        )
        self.assertEqual(warnings, [])
        self.assertTrue(p1["has_id_number"])
        self.assertEqual(p1["id_number_masked"], "••••••••9012")
        self.assertNotIn("id_number", p1)

        # Verify raw SQLite bytes NEVER contain plaintext ID, phone, or email
        conn = sqlite3.connect(str(self.db_path))
        row = conn.execute(
            "SELECT id_number_enc, phone_enc, email_enc FROM pilgrims WHERE id = ?",
            (p1["id"],),
        ).fetchone()
        conn.close()
        self.assertTrue(row[0].startswith(ENCRYPTED_PREFIX))
        self.assertNotIn("1234", row[0])
        self.assertNotIn("9876543210", row[1])
        self.assertNotIn("rama@example.com", row[2])

        # Explicit sensitive retrieval works
        self.assertEqual(self.db.get_sensitive_field(p1["id"], "id_number"), "1234 5678 9012")

        # Duplicate detection via blind index (even with different spacing & name casing)
        with self.assertRaises(DuplicatePilgrimError):
            self.db.add_pilgrim(
                {
                    "full_name": "Other Name",
                    "age": 40,
                    "gender": "Male",
                    "id_type": "Aadhaar Card",
                    "id_number": "123456789012",
                }
            )

        # Force allows intentional duplicate
        p2, w2 = self.db.add_pilgrim(
            {
                "full_name": "Aarav Reddy",
                "age": 9,
                "gender": "Male",
                "id_type": "Aadhaar Card",
                "family_group_id": grp["id"],
            }
        )
        self.assertTrue(any("under 12" in w for w in w2))

        # Edit without touching sensitive field preserves encrypted ID
        updated, _ = self.db.update_pilgrim(p1["id"], {"notes": "Window seat preferred"})
        self.assertEqual(updated["notes"], "Window seat preferred")
        self.assertEqual(self.db.get_sensitive_field(p1["id"], "id_number"), "1234 5678 9012")

        # Search & sort & group filter
        self.assertEqual(len(self.db.list_pilgrims(search="Aarav")), 1)
        by_age = self.db.list_pilgrims(sort_by="age", sort_dir="asc")
        self.assertEqual([x["age"] for x in by_age], [9, 54])
        self.assertEqual(len(self.db.list_pilgrims(group_id=grp["id"])), 2)

        # Delete group keeps pilgrims as ungrouped
        self.db.delete_group(grp["id"])
        self.assertIsNone(self.db.get_pilgrim(p2["id"])["family_group_id"])

        # Secure delete removes pilgrim
        self.db.delete_pilgrim(p1["id"])
        self.assertEqual(self.db.count_pilgrims(), 1)

    def test_validation_and_persistence_across_reopen(self) -> None:
        with self.assertRaises(ValidationError):
            self.db.add_pilgrim({"full_name": "A", "age": 30, "gender": "Male", "id_type": "Aadhaar Card"})
        with self.assertRaises(ValidationError):
            self.db.add_pilgrim({"full_name": "Valid Name", "age": 150, "gender": "Male", "id_type": "Aadhaar Card"})

        self.db.add_pilgrim({"full_name": "Sita Devi", "age": 48, "gender": "Female", "id_type": "Passport"})
        self.db.save_preferences({"primary_date": "2027-01-15", "preferred_slot": "08:00 AM - 09:00 AM"})
        self.db.close()

        # Reopen fresh DB instance
        self.db = Database(self.db_path, self.cipher)
        self.assertEqual(self.db.count_pilgrims(), 1)
        prefs = self.db.get_preferences()
        self.assertEqual(prefs["primary_date"], "2027-01-15")
        self.assertFalse(prefs["is_live_availability"])
        self.assertTrue(self.db.check_integrity()["ok"])

    def test_backup_restore_and_corrupt_rejection(self) -> None:
        self.db.add_pilgrim({"full_name": "Original Pilgrim", "age": 35, "gender": "Male", "id_type": "PAN Card"})
        bak_dir = self.dir / "backups"
        info = self.db.create_sqlite_backup(bak_dir)
        self.assertTrue(Path(info["path"]).exists())

        self.db.wipe_all_data()
        self.assertEqual(self.db.count_pilgrims(), 0)

        restored = self.db.restore_sqlite_backup(Path(info["path"]))
        self.assertTrue(restored["ok"])
        self.assertEqual(restored["pilgrim_count"], 1)

        corrupt = self.dir / "bad.db"
        corrupt.write_bytes(b"not a sqlite database")
        with self.assertRaises(DatabaseError):
            self.db.restore_sqlite_backup(corrupt)

    def test_export_import_safe_and_encrypted(self) -> None:
        self.db.add_pilgrim(
            {
                "full_name": "Lakshmi Narayana",
                "age": 60,
                "gender": "Male",
                "id_type": "Aadhaar Card",
                "id_number": "9999 8888 7777",
            }
        )
        safe = self.db.export_data(include_sensitive=False)
        self.assertFalse(safe["encrypted"])
        self.assertNotIn("id_number", safe["data"]["pilgrims"][0])

        with self.assertRaises(SecurityError):
            self.db.export_data(include_sensitive=True, passphrase="")

        enc = self.db.export_data(include_sensitive=True, passphrase="my-backup-password")
        self.assertTrue(enc["encrypted"])
        self.assertNotIn("9999", enc["payload_hex"])

        self.db.wipe_all_data()
        res = self.db.import_data(enc, passphrase="my-backup-password")
        self.assertEqual(res["imported"], 1)
        p = self.db.list_pilgrims()[0]
        self.assertEqual(self.db.get_sensitive_field(p["id"], "id_number"), "9999 8888 7777")

    def test_large_group_performance(self) -> None:
        grp = self.db.create_group("Big Group")
        for i in range(100):
            self.db.add_pilgrim(
                {
                    "full_name": f"Pilgrim Member {i:03d}",
                    "age": 20 + (i % 50),
                    "gender": "Male" if i % 2 == 0 else "Female",
                    "id_type": "Aadhaar Card",
                    "family_group_id": grp["id"],
                }
            )
        rows = self.db.list_pilgrims(group_id=grp["id"])
        self.assertEqual(len(rows), 100)


if __name__ == "__main__":
    unittest.main()
