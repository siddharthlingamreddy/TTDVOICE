from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api import create_app
from backend.clipboard_engine import ClipboardManager
from backend.config import AppPaths


class TestAPI(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.paths = AppPaths.from_data_dir(Path(self.tmp.name))
        self.copied_history: list[str] = []

        def fake_writer(text: str, verify: bool = True):
            self.copied_history.append(text)
            return {"ok": True, "backend": "fake_test", "verified": verify, "length": len(text)}

        self.token = "test-pairing-token-1234567890abcdef"
        self.app = create_app(
            paths=self.paths,
            clipboard=ClipboardManager(writer=fake_writer),
            pairing_token=self.token,
        )
        self.client = TestClient(self.app)
        self.headers = {"X-TTDBOT-Token": self.token}

    def tearDown(self) -> None:
        self.app.state.ctx.db.close()
        for h in list(self.app.state.ctx.logger.handlers):
            self.app.state.ctx.logger.removeHandler(h)
            h.close()
        self.tmp.cleanup()

    def test_auth_and_host_security_boundaries(self) -> None:
        # Health works unauthenticated and exposes no PII
        h = self.client.get("/api/health")
        self.assertEqual(h.status_code, 200)
        self.assertTrue(h.json()["auth_required"])

        # Protected endpoints reject missing/bad token
        self.assertEqual(self.client.get("/api/pilgrims").status_code, 401)
        self.assertEqual(
            self.client.get("/api/pilgrims", headers={"X-TTDBOT-Token": "wrong"}).status_code, 401
        )

        # Pair endpoint validates token
        self.assertEqual(self.client.post("/api/pair", json={"token": "bad"}).status_code, 401)
        self.assertEqual(self.client.post("/api/pair", json={"token": self.token}).status_code, 200)

        # DNS-rebinding Host header blocked
        bad_host = self.client.get("/api/health", headers={"Host": "evil.attacker.com"})
        self.assertEqual(bad_host.status_code, 403)

    def test_end_to_end_pilgrim_clipboard_voice_backup_flow(self) -> None:
        # Create group
        g = self.client.post("/api/groups", json={"name": "Family A"}, headers=self.headers)
        self.assertEqual(g.status_code, 201)
        gid = g.json()["group"]["id"]

        # Add pilgrim with sensitive ID
        p = self.client.post(
            "/api/pilgrims",
            json={
                "full_name": "Rama Rao",
                "age": 54,
                "gender": "Male",
                "id_type": "Aadhaar Card",
                "id_number": "1234 5678 9012",
                "family_group_id": gid,
            },
            headers=self.headers,
        )
        self.assertEqual(p.status_code, 201)
        pid = p.json()["pilgrim"]["id"]
        self.assertNotIn("id_number", p.json()["pilgrim"])
        self.assertEqual(p.json()["pilgrim"]["id_number_masked"], "••••••••9012")

        # Duplicate returns 409
        dup = self.client.post(
            "/api/pilgrims",
            json={"full_name": "Rama Rao", "age": 54, "gender": "Male", "id_type": "Aadhaar Card"},
            headers=self.headers,
        )
        self.assertEqual(dup.status_code, 409)

        # Copy non-sensitive field succeeds
        c1 = self.client.post(
            "/api/clipboard/copy-field",
            json={"pilgrim_id": pid, "field": "full_name"},
            headers=self.headers,
        )
        self.assertEqual(c1.status_code, 200)
        self.assertEqual(self.copied_history[-1], "Rama Rao")

        # Copy sensitive field WITHOUT confirmation is blocked (403)
        c_blocked = self.client.post(
            "/api/clipboard/copy-field",
            json={"pilgrim_id": pid, "field": "id_number", "confirm_sensitive": False},
            headers=self.headers,
        )
        self.assertEqual(c_blocked.status_code, 403)

        # Copy sensitive field WITH confirmation succeeds & redacts preview
        c_ok = self.client.post(
            "/api/clipboard/copy-field",
            json={"pilgrim_id": pid, "field": "id_number", "confirm_sensitive": True},
            headers=self.headers,
        )
        self.assertEqual(c_ok.status_code, 200)
        self.assertEqual(c_ok.json()["copied_preview"], "[REDACTED]")
        self.assertEqual(self.copied_history[-1], "1234 5678 9012")

        # Copy All excludes sensitive ID
        ca = self.client.post("/api/clipboard/copy-all", json={"pilgrim_id": pid}, headers=self.headers)
        self.assertEqual(ca.status_code, 200)
        self.assertNotIn("1234", ca.json()["text"])

        # Reveal sensitive field enforces confirmation
        self.assertEqual(
            self.client.post(f"/api/pilgrims/{pid}/reveal", json={"field": "id_number"}, headers=self.headers).status_code,
            403,
        )
        rev = self.client.post(
            f"/api/pilgrims/{pid}/reveal",
            json={"field": "id_number", "confirm_sensitive": True},
            headers=self.headers,
        )
        self.assertEqual(rev.json()["value"], "1234 5678 9012")

        # Voice command parse & dedup
        v1 = self.client.post("/api/voice/parse", json={"text": "Show Rama Rao"}, headers=self.headers)
        self.assertEqual(v1.json()["command"]["intent"], "select_pilgrim")
        v2 = self.client.post("/api/voice/parse", json={"text": "Show Rama Rao"}, headers=self.headers)
        self.assertTrue(v2.json()["command"]["duplicate_suppressed"])

        # Path traversal on backup restore blocked
        tr = self.client.post("/api/backups/restore", json={"filename": "../../secret.db"}, headers=self.headers)
        self.assertEqual(tr.status_code, 400)

        # Backup + wipe + restore works
        bak = self.client.post("/api/backups", headers=self.headers)
        self.assertEqual(bak.status_code, 200)
        fname = bak.json()["backup"]["filename"]

        self.assertEqual(
            self.client.post("/api/data/wipe", json={"confirm_phrase": "nope"}, headers=self.headers).status_code,
            400,
        )
        self.assertEqual(
            self.client.post("/api/data/wipe", json={"confirm_phrase": "DELETE ALL"}, headers=self.headers).status_code,
            200,
        )
        self.assertEqual(self.client.get("/api/pilgrims", headers=self.headers).json()["total"], 0)

        rst = self.client.post("/api/backups/restore", json={"filename": fname}, headers=self.headers)
        self.assertEqual(rst.status_code, 200)
        self.assertEqual(rst.json()["pilgrim_count"], 1)

        # Static index serves with CSP header
        idx = self.client.get("/")
        self.assertEqual(idx.status_code, 200)
        self.assertIn("TTDBOT-AI", idx.text)
        self.assertIn("Content-Security-Policy", idx.headers)


if __name__ == "__main__":
    unittest.main()
