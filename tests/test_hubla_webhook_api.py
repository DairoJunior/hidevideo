import json
import os
import asyncio
import unittest
from unittest.mock import patch


class _Service:
    def __init__(self):
        self.calls = []

    def handle(self, *, body, token, idempotency_key):
        self.calls.append((body, token, idempotency_key))
        return {"state": "processed"}


class _Request:
    def __init__(self, body, headers):
        self._body = body
        self.headers = headers

    async def body(self):
        return self._body


class HublaWebhookApiTests(unittest.TestCase):
    def setUp(self):
        from backend.api import routes_billing

        self.routes = routes_billing
        self.service = _Service()

    def test_webhook_forwards_raw_body_and_official_headers(self):
        payload = {"type": "subscription.activated", "version": "2.0.0"}
        response = asyncio.run(self.routes.receive_hubla_webhook(
            _Request(json.dumps(payload).encode(), {
                "content-type": "application/json",
                "x-hubla-token": "t" * 32,
                "x-hubla-idempotency": "event-1",
            }),
            self.service,
        ))
        self.assertEqual(response, {"state": "processed"})
        self.assertEqual(self.service.calls[0][1:], ("t" * 32, "event-1"))

    def test_webhook_rejects_oversize_before_service(self):
        with self.assertRaisesRegex(Exception, "Payload too large") as raised:
            asyncio.run(self.routes.receive_hubla_webhook(
                _Request(b"x" * 131073, {
                "content-type": "application/json",
                "x-hubla-token": "t" * 32,
                "x-hubla-idempotency": "event-1",
                }),
                self.service,
            ))
        self.assertEqual(raised.exception.status_code, 413)
        self.assertEqual(self.service.calls, [])

    def test_configuration_never_embeds_checkout_or_token_defaults(self):
        from backend.billing.hubla import HublaSettings

        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                HublaSettings.from_env()


if __name__ == "__main__":
    unittest.main()
