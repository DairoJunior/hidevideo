import importlib
import unittest


class BillingCheckoutLinkMigrationTests(unittest.TestCase):
    def test_revision_adds_one_time_checkout_links_and_provider_version(self):
        migration = importlib.import_module(
            "backend.persistence.migrations.versions.0007_secure_billing_checkout_links"
        )
        self.assertEqual(migration.down_revision, "0006")
        source = open(migration.__file__, encoding="utf-8").read()
        self.assertIn('"billing_checkout_links"', source)
        self.assertIn('"token_hash"', source)
        self.assertIn('"consumed_at"', source)
        self.assertIn('"provider_version"', source)
        self.assertIn("uq_billing_checkout_links_token_hash", source)


if __name__ == "__main__":
    unittest.main()
