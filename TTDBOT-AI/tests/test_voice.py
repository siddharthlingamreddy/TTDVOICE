from __future__ import annotations

import unittest

from backend.voice_engine import CommandDeduplicator, parse_command


class TestVoiceEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.pilgrims = [
            {"id": 1, "full_name": "Rama Rao", "age": 54, "family_group_name": "A"},
            {"id": 2, "full_name": "Sita Devi", "age": 48, "family_group_name": "A"},
            {"id": 3, "full_name": "Krishna Murthy", "age": 30, "family_group_name": "B"},
            {"id": 4, "full_name": "Krishna Reddy", "age": 28, "family_group_name": "B"},
            {"id": 5, "full_name": "Ananya Sharma", "age": 22, "family_group_name": "C"},
        ]

    def test_all_required_natural_commands(self) -> None:
        cases = [
            ("Show the first pilgrim.", "goto_index", {"index": 1}),
            ("Show Rama Rao.", "select_pilgrim", {"pilgrim_id": 1, "full_name": "Rama Rao"}),
            ("Next pilgrim.", "next_pilgrim", {}),
            ("Previous pilgrim.", "prev_pilgrim", {}),
            ("Go to pilgrim five.", "goto_index", {"index": 5}),
            ("Copy name.", "copy_field", {"field": "full_name", "sensitive": False}),
            ("Copy age.", "copy_field", {"field": "age", "sensitive": False}),
            ("Copy gender.", "copy_field", {"field": "gender", "sensitive": False}),
            ("Copy ID type.", "copy_field", {"field": "id_type", "sensitive": False}),
            ("Copy all details.", "copy_all", {}),
            ("Show my preferred date.", "show_dates", {}),
            ("Show my preferred time slot.", "show_slots", {}),
            ("Stop.", "stop", {}),
        ]
        for text, expected_intent, expected_params in cases:
            cmd = parse_command(text, self.pilgrims)
            self.assertEqual(cmd.intent, expected_intent, f"Failed for: {text} -> {cmd}")
            self.assertTrue(cmd.deterministic)
            for k, v in expected_params.items():
                self.assertEqual(cmd.params.get(k), v, f"Param mismatch for: {text}")

    def test_ambiguous_commands_request_clarification(self) -> None:
        c1 = parse_command("Show Krishna", self.pilgrims)
        self.assertEqual(c1.intent, "clarify")
        self.assertTrue(c1.ambiguous)
        self.assertEqual(len(c1.candidates), 2)

        c2 = parse_command("Copy ID", self.pilgrims)
        self.assertEqual(c2.intent, "clarify")
        self.assertTrue(c2.ambiguous)
        self.assertEqual(len(c2.candidates), 2)

    def test_sensitive_copy_requires_confirmation(self) -> None:
        cmd = parse_command("Copy Aadhaar number", self.pilgrims)
        self.assertEqual(cmd.intent, "copy_field")
        self.assertEqual(cmd.params["field"], "id_number")
        self.assertTrue(cmd.requires_confirmation)

    def test_duplicate_suppression_and_pii_scrub(self) -> None:
        dedup = CommandDeduplicator(window_ms=1500)
        cmd = parse_command("Next pilgrim.", self.pilgrims)
        self.assertTrue(dedup.should_execute(cmd, now=10.0))
        self.assertFalse(dedup.should_execute(cmd, now=10.5))
        self.assertTrue(dedup.should_execute(cmd, now=12.0))

        # Stop command is NEVER suppressed
        stop_cmd = parse_command("Stop", self.pilgrims)
        self.assertTrue(dedup.should_execute(stop_cmd, now=12.1))
        self.assertTrue(dedup.should_execute(stop_cmd, now=12.11))

        # Accidental ID spoken in transcript is scrubbed
        c_leak = parse_command("copy 1234 5678 9012", self.pilgrims)
        self.assertNotIn("1234 5678 9012", c_leak.raw_text)


if __name__ == "__main__":
    unittest.main()
