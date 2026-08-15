import unittest
import subprocess
import sys

from scripts.load_test_30_users import require_loopback_database, summarize


class LoadTestHarnessTests(unittest.TestCase):
    def test_script_runs_from_its_file_path(self):
        result = subprocess.run(
            [sys.executable, "scripts/load_test_30_users.py", "--help"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_file_execution_can_import_project_before_target_guard(self):
        result = subprocess.run(
            [
                sys.executable,
                "scripts/load_test_30_users.py",
                "--base-url",
                "https://example.com",
            ],
            capture_output=True,
            text=True,
        )
        self.assertNotIn("No module named 'backend'", result.stderr)
        self.assertIn("load target must be a local HideVideo server", result.stderr)

    def test_refuses_to_create_synthetic_users_in_remote_database(self):
        with self.assertRaisesRegex(RuntimeError, "local PostgreSQL"):
            require_loopback_database("postgresql://user:secret@example.com/app")

    def test_summary_reports_hand_checked_percentiles_and_errors(self):
        summary = summarize([
            {"ok": True, "seconds": 0.1},
            {"ok": True, "seconds": 0.2},
            {"ok": False, "seconds": 0.3},
            {"ok": True, "seconds": 0.4},
        ])
        self.assertEqual(summary["requests"], 4)
        self.assertEqual(summary["successes"], 3)
        self.assertEqual(summary["errors"], 1)
        self.assertEqual(summary["p95_ms"], 400.0)


if __name__ == "__main__":
    unittest.main()
