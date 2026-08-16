import unittest


class VerifyBaselineTests(unittest.TestCase):
    def test_report_contains_runtime_and_redacts_sensitive_environment(self):
        from scripts.verify_baseline import collect_report

        report = collect_report(
            environ={
                "DATABASE_URL": "postgresql://secret",
                "R2_SECRET_ACCESS_KEY": "top-secret",
                "HIDEVIDEO_ENV": "test",
            }
        )

        self.assertIn("python", report)
        self.assertIn("platform", report)
        self.assertIn("git_revision", report)
        self.assertEqual(report["environment"]["DATABASE_URL"], "[REDACTED]")
        self.assertEqual(report["environment"]["R2_SECRET_ACCESS_KEY"], "[REDACTED]")
        self.assertEqual(report["environment"]["HIDEVIDEO_ENV"], "test")


if __name__ == "__main__":
    unittest.main()
