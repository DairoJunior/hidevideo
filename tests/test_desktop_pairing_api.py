import asyncio
import unittest
import uuid
from urllib.parse import parse_qs, urlsplit

from backend.auth.models import User


class _Service:
    def __init__(self):
        self.calls = []

    def authorize(self, **values):
        self.calls.append(("authorize", values))
        return {"code": "opaque-single-use-code", "expires_in": 60}

    def challenge(self, code):
        self.calls.append(("challenge", code))
        return "server-nonce"

    def exchange(self, **values):
        self.calls.append(("exchange", values))
        return {
            "access_token": "short-access",
            "refresh_token": "rotating-refresh",
            "token_type": "Bearer",
            "expires_in": 900,
            "session_id": str(uuid.uuid4()),
        }

    def refresh(self, refresh_token, session_id, signature):
        self.calls.append(("refresh", refresh_token, session_id, signature))
        return self.exchange()

    def revoke(self, session_id, user_id):
        self.calls.append(("revoke", session_id, user_id))
        return {"state": "revoked"}

    def list_sessions(self, user_id):
        return [{"session_id": "device-1", "client_name": "HideVideo Desktop", "state": "active"}]


class DesktopPairingApiTests(unittest.TestCase):
    def setUp(self):
        from backend.api import routes_desktop_auth as routes

        self.routes = routes
        self.user = User(id=str(uuid.uuid4()), username="owner", password_hash="x")
        self.service = _Service()

    def test_router_exposes_authorization_exchange_refresh_and_device_controls(self):
        paths = {(route.path, method) for route in self.routes.router.routes for method in route.methods}
        expected = {
            ("/desktop/authorize", "GET"),
            ("/desktop/authorize", "POST"),
            ("/api/desktop/token/challenge", "POST"),
            ("/api/desktop/token", "POST"),
            ("/api/desktop/refresh", "POST"),
            ("/api/desktop/logout", "POST"),
            ("/api/desktop/sessions", "GET"),
            ("/api/desktop/sessions/{session_id}", "DELETE"),
        }
        self.assertTrue(expected <= paths)

    def test_authorization_confirmation_redirects_only_code_and_state_hash(self):
        state_hash = "a" * 64
        response = asyncio.run(self.routes.confirm_authorization(
            pkce_challenge="b" * 43,
            public_key="c" * 43,
            state_hash=state_hash,
            callback_uri="http://127.0.0.1:43123/callback",
            client_name="HideVideo Desktop",
            user=self.user,
            service=self.service,
        ))

        query = parse_qs(urlsplit(response.headers["location"]).query)
        self.assertEqual(query, {"code": ["opaque-single-use-code"], "state": [state_hash]})
        self.assertNotIn("token", response.headers["location"])
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["referrer-policy"], "no-referrer")

    def test_exchange_response_is_no_store_and_does_not_set_browser_cookie(self):
        payload = self.routes.ExchangeRequest(
            code="x" * 43,
            verifier="v" * 43,
            state="s" * 43,
            callback_uri="http://127.0.0.1:43123/callback",
            signature="z" * 86,
        )
        response = asyncio.run(self.routes.exchange_token(payload, self.service))

        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn("set-cookie", response.headers)
        self.assertIn(b"rotating-refresh", response.body)

    def test_errors_are_sanitized(self):
        class Invalid(_Service):
            def challenge(self, code):
                raise ValueError("invalid_or_expired_code: raw-secret-must-not-leak")

        payload = self.routes.ChallengeRequest(code="x" * 43)
        with self.assertRaisesRegex(Exception, "Desktop authorization failed") as raised:
            asyncio.run(self.routes.token_challenge(payload, Invalid()))
        self.assertNotIn("raw-secret", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
