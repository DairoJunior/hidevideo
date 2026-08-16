import json
import os
import unittest
from unittest.mock import patch


class HublaWebhookContractTests(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "type": "subscription.activated",
            "version": "2.0.0",
            "event": {
                "product": {"id": "hubla-essential"},
                "subscription": {
                    "id": "subscription-1",
                    "payerId": "payer-1",
                    "status": "active",
                    "credits": 31,
                    "autoRenew": True,
                    "modifiedAt": "2026-08-16T12:00:00Z",
                    "activatedAt": "2026-08-16T12:00:00Z",
                    "version": 7,
                },
                "user": {"id": "payer-1", "email": "buyer@example.com"},
            },
        }

    def test_configuration_is_fail_closed_and_maps_only_known_products(self):
        from backend.billing.hubla import HublaSettings

        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "HUBLA_WEBHOOK_TOKEN"):
                HublaSettings.from_env()

        environment = {
            "HUBLA_WEBHOOK_TOKEN": "x" * 32,
            "HUBLA_PRODUCT_ESSENTIAL": "hubla-essential",
            "HUBLA_PRODUCT_PROFESSIONAL": "hubla-professional",
            "HUBLA_PRODUCT_SCALE": "hubla-scale",
        }
        with patch.dict(os.environ, environment, clear=True):
            settings = HublaSettings.from_env()
        self.assertEqual(settings.plan_for_product("hubla-essential"), "essential")
        with self.assertRaisesRegex(ValueError, "unknown_product"):
            settings.plan_for_product("attacker-product")

    def test_token_is_checked_in_constant_time_and_idempotency_is_required(self):
        from backend.billing.hubla import authenticate_webhook

        authenticate_webhook("s" * 32, "s" * 32, "event-1")
        with self.assertRaisesRegex(ValueError, "invalid_authentication"):
            authenticate_webhook("s" * 32, "wrong", "event-1")
        with self.assertRaisesRegex(ValueError, "invalid_idempotency"):
            authenticate_webhook("s" * 32, "s" * 32, "")

    def test_parser_accepts_sanitized_official_v2_shape(self):
        from backend.billing.hubla import parse_webhook

        event = parse_webhook(json.dumps(self.payload).encode(), {"hubla-essential": "essential"})
        self.assertEqual(event.event_id, "subscription-1:7:subscription.activated")
        self.assertEqual(event.plan_slug, "essential")
        self.assertEqual(event.provider_version, 7)
        self.assertEqual(event.status, "active")
        self.assertEqual(event.customer_email, "buyer@example.com")

    def test_checkout_reference_is_opaque_hashed_and_read_from_utm_content(self):
        from backend.billing.hubla import checkout_reference_hash, parse_webhook

        self.payload["event"]["subscription"]["firstPaymentSession"] = {
            "utm": {"content": "hv_" + "A" * 43}
        }
        event = parse_webhook(json.dumps(self.payload).encode(), {"hubla-essential": "essential"})
        self.assertEqual(
            event.checkout_reference_hash,
            checkout_reference_hash("A" * 43),
        )
        self.assertNotIn("A" * 43, repr(event))

    def test_parser_rejects_oversize_wrong_version_and_unknown_event(self):
        from backend.billing.hubla import parse_webhook

        with self.assertRaisesRegex(ValueError, "payload_too_large"):
            parse_webhook(b"x" * 131073, {"hubla-essential": "essential"})
        bad = dict(self.payload, version="1.0.0")
        with self.assertRaisesRegex(ValueError, "unsupported_version"):
            parse_webhook(json.dumps(bad).encode(), {"hubla-essential": "essential"})
        bad = dict(self.payload, type="lead.abandoned_checkout")
        with self.assertRaisesRegex(ValueError, "unsupported_event"):
            parse_webhook(json.dumps(bad).encode(), {"hubla-essential": "essential"})

    def test_stale_provider_version_cannot_replace_newer_projection(self):
        from backend.billing.hubla import should_apply_event

        self.assertTrue(should_apply_event(current_version=None, incoming_version=1))
        self.assertTrue(should_apply_event(current_version=6, incoming_version=7))
        self.assertFalse(should_apply_event(current_version=7, incoming_version=7))
        self.assertFalse(should_apply_event(current_version=8, incoming_version=7))


if __name__ == "__main__":
    unittest.main()
