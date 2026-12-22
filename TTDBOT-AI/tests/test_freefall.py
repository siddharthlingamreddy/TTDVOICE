from __future__ import annotations

import asyncio
import json
import unittest

import websockets

from backend.freefall_adapter import (
    FreefallAdapter,
    build_session_create,
    build_text_input,
    is_loopback_ws_url,
)


class TestFreefallAdapter(unittest.TestCase):
    def test_loopback_validation_and_safe_envelope(self) -> None:
        self.assertTrue(is_loopback_ws_url("ws://127.0.0.1:8765/v1/session"))
        self.assertTrue(is_loopback_ws_url("ws://localhost:8765/v1/session"))
        self.assertFalse(is_loopback_ws_url("ws://evil.example.com:8765/v1/session"))
        self.assertFalse(is_loopback_ws_url("http://127.0.0.1:8765/v1/session"))

        env = build_session_create(mode="drive")  # Must force dry-run!
        self.assertEqual(env["type"], "session.create")
        self.assertEqual(env["data"]["mode"], "dry-run")
        self.assertEqual(env["data"]["platform"], "windows")
        self.assertFalse(env["data"]["drive_consent"])
        self.assertTrue(env["data"]["confirmations"])

        msg = build_text_input("Show Rama Rao Aadhaar 1234 5678 9012", "sess-1")
        self.assertEqual(msg["type"], "input.text.append")
        self.assertNotIn("1234 5678 9012", msg["data"]["text"])

    def test_rejects_non_loopback_configuration(self) -> None:
        adapter = FreefallAdapter()
        st = adapter.configure("ws://192.168.1.55:8765/v1/session", enabled=True)
        self.assertFalse(st.enabled)
        self.assertFalse(st.connected)
        self.assertIn("loopback", st.last_error.lower())

    def test_disconnected_probe_fails_gracefully(self) -> None:
        adapter = FreefallAdapter(url="ws://127.0.0.1:59997/v1/session", enabled=True)
        st = asyncio.run(adapter.probe(timeout_sec=0.5))
        self.assertFalse(st.connected)
        self.assertIn("without Freefall", st.last_error)

    def test_mock_freefall_brain_handshake(self) -> None:
        async def run_mock():
            received = []

            async def handler(ws):
                raw = await ws.recv()
                msg = json.loads(raw)
                received.append(msg)
                if msg["type"] == "session.create":
                    await ws.send(
                        json.dumps(
                            {
                                "type": "session.created",
                                "id": "srv-1",
                                "session": "mock-sess-1",
                                "ts": 1.0,
                                "data": {"mode": "dry-run", "hosted_services": []},
                            }
                        )
                    )
                    try:
                        raw2 = await ws.recv()
                    except websockets.exceptions.ConnectionClosedOK:
                        return
                    msg2 = json.loads(raw2)
                    received.append(msg2)
                    await ws.send(
                        json.dumps(
                            {
                                "type": "say",
                                "id": "srv-2",
                                "session": "mock-sess-1",
                                "ts": 2.0,
                                "data": {"text": "Dry-run received"},
                            }
                        )
                    )

            async with websockets.serve(handler, "127.0.0.1", 0) as server:
                port = server.sockets[0].getsockname()[1]
                adapter = FreefallAdapter(url=f"ws://127.0.0.1:{port}/v1/session", enabled=True)
                st = await adapter.probe(timeout_sec=2.0)
                self.assertTrue(st.connected)
                self.assertEqual(st.session_id, "mock-sess-1")

                res = await adapter.send_dry_run_command("Help with 1234 5678 9012", timeout_sec=2.0)
                self.assertTrue(res["ok"])
                self.assertEqual(res["mode"], "dry-run")
                self.assertNotIn("1234 5678 9012", res["sent_text"])
                self.assertEqual(received[0]["type"], "session.create")

        asyncio.run(run_mock())


if __name__ == "__main__":
    unittest.main()
