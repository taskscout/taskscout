"""Tests for the opt-in privacy-respecting diagnostics bundle builder."""

import os
import sys
import tempfile
import unittest

SCRIPTS = os.path.join(os.path.dirname(__file__), "..", "taskscout", "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import diagnostics  # noqa: E402


SAMPLE_ROWS = [
    {
        "uuid": "11111111-1111-1111-1111-111111111111",
        "description": "Call Alice at alice@example.com about secret=hunter2",
        "status": "pending",
        "project": "personal",
        "priority": "H",
        "due": "20200101T170000Z",
        "tags": ["phone"],
        "annotations": [{"description": "Private note"}],
    },
    {
        "uuid": "22222222-2222-2222-2222-222222222222",
        "description": "Water plants",
        "status": "waiting",
        "project": "home",
        "wait": "20990101T150000Z",
        "iter": "P1W",
        "iter_type": "fixed",
        "depends": ["11111111-1111-1111-1111-111111111111"],
    },
]


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = {k: os.environ.get(k) for k in ("XDG_CONFIG_HOME", "HOME", "TASKSCOUT_TIMEZONE")}
        os.environ["XDG_CONFIG_HOME"] = self._tmp.name
        os.environ["HOME"] = self._tmp.name
        os.environ["TASKSCOUT_TIMEZONE"] = "America/Boise"

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def test_tier0_metadata_only(self):
        res = diagnostics.build_diagnostics(rows=SAMPLE_ROWS)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["tier"], 0)
        self.assertTrue(res["preview_only"])
        self.assertNotIn("tasks", res["bundle"])
        self.assertEqual(res["bundle"]["counts"]["open"], 2)
        self.assertEqual(res["bundle"]["counts"]["waiting"], 1)
        self.assertEqual(res["bundle"]["counts"]["overdue"], 1)
        self.assertEqual(res["bundle"]["counts"]["recurring"], 1)
        self.assertNotIn("Alice", res["reply_to_user"])
        self.assertNotIn("11111111-1111-1111-1111-111111111111", res["reply_to_user"])

    def test_tier1_redacted_and_unredacted_and_scoped(self):
        red = diagnostics.build_diagnostics(include_tasks=True, redact_titles=True, rows=SAMPLE_ROWS)
        self.assertEqual(red["tier"], 1)
        self.assertEqual(len(red["bundle"]["tasks"]), 2)
        first = red["bundle"]["tasks"][0]
        self.assertEqual(first["id"], "task-1")
        self.assertEqual(first["title"], "Task 1")
        self.assertEqual(first["project"], "project-1")
        self.assertEqual(first["annotation_count"], 1)
        self.assertNotIn("Alice", red["reply_to_user"])
        self.assertNotIn("Private note", red["reply_to_user"])

        unred = diagnostics.build_diagnostics(
            include_tasks=True,
            redact_titles=False,
            task_uuids=["11111111-1111-1111-1111-111111111111"],
            rows=SAMPLE_ROWS,
        )
        self.assertEqual(len(unred["bundle"]["tasks"]), 1)
        title = unred["bundle"]["tasks"][0]["title"]
        self.assertIn("Call Alice", title)
        self.assertIn("[REDACTED_EMAIL]", title)
        self.assertIn("secret=[REDACTED]", title)

    def test_tier2_scrubs_secrets_and_maps_uuids(self):
        excerpt = (
            "Authorization: Bearer abcdef1234567890\n"
            "sync.encryption_secret=supersecret\n"
            "Email: jeremy@example.com\n"
            "Task 11111111-1111-1111-1111-111111111111 vs 99999999-9999-9999-9999-999999999999"
        )
        res = diagnostics.build_diagnostics(
            include_tasks=True,
            conversation_excerpt=excerpt,
            rows=SAMPLE_ROWS,
        )
        self.assertEqual(res["tier"], 2)
        out = res["bundle"]["conversation_excerpt"]
        self.assertNotIn("abcdef1234567890", out)
        self.assertNotIn("supersecret", out)
        self.assertNotIn("jeremy@example.com", out)
        self.assertIn("task-1", out)
        self.assertIn("[REDACTED_UUID]", out)
        self.assertNotIn("11111111-1111-1111-1111-111111111111", out)


if __name__ == "__main__":
    unittest.main()
