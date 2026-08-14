import base64
import hashlib
import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class _Repository:
    def __init__(self):
        self.authorizations = {}
        self.sessions = {}
        self.reused_family = None
        self.pending_limit = None
        self.session_limit = None

    def create_authorization(self, **values):
        self.pending_limit = values.pop("max_pending", None)
        self.authorizations[values["code_hash"]] = dict(values)
        return dict(values)

    def get_authorization(self, code_hash, now):
        row = self.authorizations.get(code_hash)
        if not row or row.get("consumed_at") or row["expires_at"] <= now:
            return None
        return dict(row)

    def consume_authorization(self, code_hash, now):
        row = self.get_authorization(code_hash, now)
        if not row:
            return None
        self.authorizations[code_hash].update(state="consumed", consumed_at=now)
        return dict(self.authorizations[code_hash])

    def create_session(self, **values):
        self.session_limit = values.pop("max_active", None)
        self.sessions[str(values["id"])] = dict(values)
        return dict(values)

    def find_refresh(self, token_hash):
        for row in self.sessions.values():
            if token_hash == row["refresh_token_hash"] or token_hash in row.get("refresh_history", []):
                return dict(row)
        return None

    def rotate_refresh(self, session_id, current_hash, replacement_hash, expires_at, now):
        row = self.sessions.get(session_id)
        if not row or row["refresh_token_hash"] != current_hash or row.get("revoked_at"):
            return None
        row.setdefault("refresh_history", []).append(current_hash)
        row.update(refresh_token_hash=replacement_hash, expires_at=expires_at, last_used_at=now)
        return dict(row)

    def revoke_refresh_family(self, family_id, reason):
        self.reused_family = family_id
        for row in self.sessions.values():
            if str(row["family_id"]) == family_id:
                row.update(state="revoked", revoked_at=datetime.now(timezone.utc), revoked_reason=reason)
                return dict(row)
        return None

    def revoke_session(self, session_id, user_id, reason="logout"):
        row = self.sessions.get(session_id)
        if not row or str(row["user_id"]) != user_id:
            return None
        row.update(state="revoked", revoked_at=datetime.now(timezone.utc), revoked_reason=reason)
        return dict(row)


class DesktopPairingProtocolTests(unittest.TestCase):
    def setUp(self):
        from backend.auth.desktop_pairing import DesktopPairingService

        self.repository = _Repository()
        self.user = SimpleNamespace(
            id=str(uuid.uuid4()), username="owner@example.com", role="user"
        )
        self.private_key = Ed25519PrivateKey.generate()
        public = self.private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.public_key = _b64(public)
        self.verifier = _b64(b"v" * 32)
        self.challenge = _b64(hashlib.sha256(self.verifier.encode("ascii")).digest())
        self.state = _b64(b"s" * 32)
        self.callback = "http://127.0.0.1:43123/callback"
        self.service = DesktopPairingService(
            self.repository, user_loader=lambda _user_id: self.user, secret_key=b"test-secret"
        )

    def _authorize(self):
        result = self.service.authorize(
            user=self.user,
            pkce_challenge=self.challenge,
            public_key=self.public_key,
            state_hash=hashlib.sha256(self.state.encode("ascii")).hexdigest(),
            callback_uri=self.callback,
            client_name="HideVideo Desktop macOS",
        )
        result["nonce"] = self.service.challenge(result["code"])
        return result

    def _exchange(self, authorization, verifier=None, state=None, key=None, callback=None):
        proof = self.service.exchange_message(
            authorization["code"], authorization["nonce"], callback or self.callback
        )
        signature = (key or self.private_key).sign(proof)
        return self.service.exchange(
            code=authorization["code"],
            verifier=verifier or self.verifier,
            state=state or self.state,
            callback_uri=callback or self.callback,
            signature=_b64(signature),
        )

    def test_valid_exchange_is_single_use_and_returns_device_bound_credentials(self):
        authorization = self._authorize()
        result = self._exchange(authorization)

        self.assertEqual(result["token_type"], "Bearer")
        self.assertEqual(result["expires_in"], 900)
        self.assertGreaterEqual(len(result["refresh_token"]), 40)
        self.assertIn(result["session_id"], self.repository.sessions)
        with self.assertRaisesRegex(ValueError, "invalid_or_expired_code"):
            self._exchange(authorization)

    def test_wrong_verifier_state_key_or_callback_cannot_consume_code(self):
        invalid_cases = [
            {"verifier": _b64(b"x" * 32)},
            {"state": _b64(b"x" * 32)},
            {"key": Ed25519PrivateKey.generate()},
            {"callback": "http://127.0.0.1:43124/callback"},
        ]
        for overrides in invalid_cases:
            authorization = self._authorize()
            with self.assertRaises(ValueError):
                self._exchange(authorization, **overrides)
            self.assertIsNotNone(
                self.repository.get_authorization(
                    hashlib.sha256(authorization["code"].encode()).hexdigest(),
                    datetime.now(timezone.utc),
                )
            )

    def test_authorize_rejects_non_loopback_callback_plain_pkce_and_short_values(self):
        with self.assertRaisesRegex(ValueError, "loopback"):
            self.service.authorize(
                self.user, self.challenge, self.public_key,
                hashlib.sha256(self.state.encode()).hexdigest(),
                "https://hidevideo.pro/callback", "Desktop",
            )
        with self.assertRaises(ValueError):
            self.service.authorize(
                self.user, "plain-value", self.public_key,
                hashlib.sha256(self.state.encode()).hexdigest(),
                self.callback, "Desktop",
            )

    def test_refresh_rotates_and_reuse_revokes_the_family(self):
        credentials = self._exchange(self._authorize())
        refresh = credentials["refresh_token"]
        message = self.service.refresh_message(refresh, credentials["session_id"])
        signature = _b64(self.private_key.sign(message))

        rotated = self.service.refresh(refresh, credentials["session_id"], signature)
        self.assertNotEqual(rotated["refresh_token"], refresh)

        with self.assertRaisesRegex(ValueError, "refresh_reuse"):
            self.service.refresh(refresh, credentials["session_id"], signature)
        self.assertIsNotNone(self.repository.reused_family)

    def test_logout_revokes_only_the_owned_desktop_session(self):
        credentials = self._exchange(self._authorize())
        revoked = self.service.revoke(credentials["session_id"], self.user.id)
        self.assertEqual(revoked["state"], "revoked")

    def test_pairing_applies_persistent_state_limits(self):
        credentials = self._exchange(self._authorize())

        self.assertEqual(self.repository.pending_limit, 5)
        self.assertEqual(self.repository.session_limit, 5)
        self.repository.sessions[credentials["session_id"]]["refresh_count"] = 256
        refresh = credentials["refresh_token"]
        signature = _b64(self.private_key.sign(
            self.service.refresh_message(refresh, credentials["session_id"])
        ))
        with self.assertRaisesRegex(ValueError, "refresh_limit"):
            self.service.refresh(refresh, credentials["session_id"], signature)


if __name__ == "__main__":
    unittest.main()
