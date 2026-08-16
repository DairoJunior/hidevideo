import unittest
from datetime import datetime, timedelta, timezone


NOW = datetime(2026, 8, 16, tzinfo=timezone.utc)


class BillingEntitlementTests(unittest.TestCase):
    def _subscription(self, status="active", plan_slug="essential", end=None):
        from backend.billing.entitlements import SubscriptionSnapshot

        return SubscriptionSnapshot(
            plan_slug=plan_slug,
            status=status,
            period_start=NOW - timedelta(days=1),
            period_end=end or NOW + timedelta(days=29),
        )

    def test_active_and_cancelled_with_paid_time_are_allowed(self):
        from backend.billing.entitlements import evaluate_entitlement

        for status in ("active", "cancelled"):
            decision = evaluate_entitlement(self._subscription(status=status), None, NOW)
            self.assertTrue(decision.allowed)
            self.assertEqual(decision.plan_slug, "essential")

    def test_unpaid_or_expired_subscription_is_denied(self):
        from backend.billing.entitlements import evaluate_entitlement

        cases = (
            self._subscription(status="incomplete"),
            self._subscription(status="inactive"),
            self._subscription(end=NOW - timedelta(seconds=1)),
            None,
        )
        for subscription in cases:
            with self.subTest(subscription=subscription):
                self.assertFalse(evaluate_entitlement(subscription, None, NOW).allowed)

    def test_current_override_allows_access_and_expired_override_does_not(self):
        from backend.billing.entitlements import OverrideSnapshot, evaluate_entitlement

        current = OverrideSnapshot("professional", NOW - timedelta(minutes=1), NOW + timedelta(hours=1))
        expired = OverrideSnapshot("professional", NOW - timedelta(hours=2), NOW - timedelta(hours=1))
        self.assertTrue(evaluate_entitlement(None, current, NOW).allowed)
        self.assertFalse(evaluate_entitlement(None, expired, NOW).allowed)


if __name__ == "__main__":
    unittest.main()
