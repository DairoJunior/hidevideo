import importlib
import unittest


class BillingMigrationContractTests(unittest.TestCase):
    def test_revision_adds_private_billing_tables_and_constraints(self):
        models = importlib.import_module("backend.persistence.models")
        migration = importlib.import_module(
            "backend.persistence.migrations.versions.0006_billing_subscriptions_and_usage"
        )

        self.assertEqual(migration.revision, "0006")
        self.assertEqual(migration.down_revision, "0005")
        for name in (
            "billing_plans",
            "subscriptions",
            "billing_events",
            "usage_periods",
            "usage_ledger",
            "billing_overrides",
        ):
            self.assertEqual(getattr(models, name).schema, "hidevideo")

        unique_names = {
            constraint.name
            for table_name in ("billing_events", "usage_ledger")
            for constraint in getattr(models, table_name).constraints
            if constraint.name
        }
        self.assertIn("uq_billing_events_provider_event", unique_names)
        self.assertIn("uq_usage_ledger_user_idempotency", unique_names)

    def test_billing_tables_have_authorization_indexes(self):
        models = importlib.import_module("backend.persistence.models")
        index_names = {
            index.name
            for table_name in ("subscriptions", "usage_periods", "billing_overrides")
            for index in getattr(models, table_name).indexes
        }
        self.assertIn("ix_subscriptions_user_status_period", index_names)
        self.assertIn("ix_usage_periods_user_period", index_names)
        self.assertIn("ix_billing_overrides_user_expiry", index_names)


if __name__ == "__main__":
    unittest.main()
