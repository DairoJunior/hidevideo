import unittest

from sqlalchemy.dialects import postgresql


class BillingUsageTests(unittest.TestCase):
    def test_limited_plan_denies_only_after_limit(self):
        from backend.billing.service import quota_decision

        self.assertTrue(quota_decision("essential", "video", 9).allowed)
        self.assertFalse(quota_decision("essential", "video", 10).allowed)
        self.assertTrue(quota_decision("professional", "image", 99).allowed)
        self.assertFalse(quota_decision("professional", "image", 100).allowed)

    def test_scale_plan_is_not_monthly_quota_limited(self):
        from backend.billing.service import quota_decision

        self.assertTrue(quota_decision("scale", "video", 1_000_000).allowed)
        self.assertTrue(quota_decision("scale", "image", 1_000_000).allowed)

    def test_invalid_media_kind_is_rejected(self):
        from backend.billing.service import quota_decision

        with self.assertRaises(ValueError):
            quota_decision("essential", "face_reference", 0)

    def test_atomic_counter_update_checks_limit_in_the_database(self):
        from backend.billing.repository import increment_period_statement

        statement = increment_period_statement("00000000-0000-0000-0000-000000000001", "video", 10)
        sql = str(statement.compile(dialect=postgresql.dialect()))
        self.assertIn("usage_periods.video_used <", sql)
        self.assertIn("usage_periods.video_used +", sql)
        self.assertIn("RETURNING", sql)

    def test_ledger_insert_is_idempotent_per_user_key(self):
        from backend.billing.repository import ledger_insert_statement

        statement = ledger_insert_statement(
            user_id="00000000-0000-0000-0000-000000000001",
            period_id="00000000-0000-0000-0000-000000000002",
            media_kind="image",
            idempotency_key="upload-unique-key",
        )
        sql = str(statement.compile(dialect=postgresql.dialect()))
        self.assertIn("ON CONFLICT (user_id, idempotency_key) DO NOTHING", sql)
        self.assertIn("RETURNING", sql)


if __name__ == "__main__":
    unittest.main()
