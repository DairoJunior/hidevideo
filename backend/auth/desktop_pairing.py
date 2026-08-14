"""Single-use PKCE and Ed25519-bound authorization for HideVideo Desktop."""

import base64
import hashlib
import hmac
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from backend.auth.security import create_token


AUTHORIZATION_TTL_SECONDS = 60
ACCESS_TOKEN_TTL_SECONDS = 15 * 60
REFRESH_TOKEN_TTL_DAYS = 30
MAX_PENDING_AUTHORIZATIONS_PER_USER = 5
MAX_ACTIVE_SESSIONS_PER_USER = 5
MAX_REFRESH_GENERATIONS = 256
_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_HEX_64_RE = re.compile(r"^[a-f0-9]{64}$")


def _hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _b64url_decode(value, expected_length=None):
    if not isinstance(value, str) or not _B64URL_RE.fullmatch(value):
        raise ValueError("invalid_base64url")
    try:
        decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except Exception as error:
        raise ValueError("invalid_base64url") from error
    if expected_length is not None and len(decoded) != expected_length:
        raise ValueError("invalid_length")
    return decoded


def _is_exact_loopback_callback(callback_uri):
    try:
        parsed = urlsplit(callback_uri)
        return (
            parsed.scheme == "http"
            and parsed.hostname in {"127.0.0.1", "::1"}
            and parsed.port is not None
            and 1 <= parsed.port <= 65535
            and parsed.path == "/callback"
            and not parsed.username
            and not parsed.password
            and not parsed.query
            and not parsed.fragment
        )
    except (TypeError, ValueError):
        return False


class DesktopPairingService:
    def __init__(self, repository, user_loader, secret_key):
        self.repository = repository
        self.user_loader = user_loader
        self.secret_key = bytes(secret_key)

    def authorize(
        self, user, pkce_challenge, public_key, state_hash, callback_uri, client_name
    ):
        if not _is_exact_loopback_callback(callback_uri):
            raise ValueError("loopback_callback_required")
        if len(pkce_challenge) != 43:
            raise ValueError("pkce_s256_required")
        _b64url_decode(pkce_challenge, 32)
        _b64url_decode(public_key, 32)
        if not _HEX_64_RE.fullmatch(state_hash or ""):
            raise ValueError("invalid_state_hash")
        clean_name = " ".join((client_name or "").split())
        if not 1 <= len(clean_name) <= 128:
            raise ValueError("invalid_client_name")

        now = datetime.now(timezone.utc)
        code = secrets.token_urlsafe(32)
        row = self.repository.create_authorization(
            max_pending=MAX_PENDING_AUTHORIZATIONS_PER_USER,
            id=uuid.uuid4(),
            user_id=uuid.UUID(user.id),
            code_hash=_hash(code),
            pkce_challenge=pkce_challenge,
            public_key=public_key,
            state_hash=state_hash,
            callback_uri=callback_uri,
            client_name=clean_name,
            state="pending",
            created_at=now,
            expires_at=now + timedelta(seconds=AUTHORIZATION_TTL_SECONDS),
        )
        if row is None:
            raise RuntimeError("authorization_unavailable")
        return {"code": code, "expires_in": AUTHORIZATION_TTL_SECONDS}

    def _authorization(self, code):
        if not isinstance(code, str) or len(code) < 40:
            raise ValueError("invalid_or_expired_code")
        row = self.repository.get_authorization(_hash(code), datetime.now(timezone.utc))
        if row is None:
            raise ValueError("invalid_or_expired_code")
        return row

    def challenge(self, code):
        row = self._authorization(code)
        digest = hmac.new(
            self.secret_key,
            ("desktop-nonce-v1:" + str(row["id"]) + ":" + row["code_hash"]).encode("ascii"),
            hashlib.sha256,
        ).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")

    @staticmethod
    def exchange_message(code, nonce, callback_uri):
        return (
            "hidevideo-desktop-exchange-v1\n"
            + _hash(code)
            + "\n"
            + nonce
            + "\n"
            + callback_uri
        ).encode("utf-8")

    @staticmethod
    def refresh_message(refresh_token, session_id):
        return (
            "hidevideo-desktop-refresh-v1\n"
            + _hash(refresh_token)
            + "\n"
            + session_id
        ).encode("ascii")

    @staticmethod
    def _verify(public_key, signature, message):
        try:
            Ed25519PublicKey.from_public_bytes(
                _b64url_decode(public_key, 32)
            ).verify(_b64url_decode(signature, 64), message)
        except (InvalidSignature, ValueError) as error:
            raise ValueError("invalid_proof") from error

    def _credentials(self, row):
        user = self.user_loader(str(row["user_id"]))
        if user is None:
            raise ValueError("inactive_user")
        now = datetime.now(timezone.utc)
        refresh_token = secrets.token_urlsafe(32)
        session_id = uuid.uuid4()
        family_id = uuid.uuid4()
        session = self.repository.create_session(
            max_active=MAX_ACTIVE_SESSIONS_PER_USER,
            id=session_id,
            family_id=family_id,
            user_id=row["user_id"],
            public_key=row["public_key"],
            client_name=row["client_name"],
            refresh_token_hash=_hash(refresh_token),
            refresh_history=[],
            refresh_count=0,
            state="active",
            created_at=now,
            last_used_at=now,
            expires_at=now + timedelta(days=REFRESH_TOKEN_TTL_DAYS),
        )
        if session is None:
            raise RuntimeError("session_unavailable")
        access_token = create_token(
            user.id, user.username, user.role,
            ttl_seconds=ACCESS_TOKEN_TTL_SECONDS,
            client_type="desktop",
            session_id=str(session_id),
        )
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "Bearer",
            "expires_in": ACCESS_TOKEN_TTL_SECONDS,
            "session_id": str(session_id),
        }

    def exchange(self, code, verifier, state, callback_uri, signature):
        row = self._authorization(code)
        if not hmac.compare_digest(row["callback_uri"], callback_uri):
            raise ValueError("callback_mismatch")
        if not hmac.compare_digest(row["state_hash"], _hash(state)):
            raise ValueError("state_mismatch")
        calculated_challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        ).rstrip(b"=").decode("ascii")
        if not hmac.compare_digest(row["pkce_challenge"], calculated_challenge):
            raise ValueError("pkce_verification_failed")
        nonce = self.challenge(code)
        self._verify(
            row["public_key"], signature,
            self.exchange_message(code, nonce, callback_uri),
        )
        consumed = self.repository.consume_authorization(
            row["code_hash"], datetime.now(timezone.utc)
        )
        if consumed is None:
            raise ValueError("invalid_or_expired_code")
        return self._credentials(consumed)

    def refresh(self, refresh_token, session_id, signature):
        token_hash = _hash(refresh_token)
        row = self.repository.find_refresh(token_hash)
        if row is None or str(row["id"]) != session_id:
            raise ValueError("invalid_refresh")
        if token_hash != row["refresh_token_hash"]:
            self.repository.revoke_refresh_family(str(row["family_id"]), "refresh_reuse")
            raise ValueError("refresh_reuse")
        if row.get("revoked_at") or row["expires_at"] <= datetime.now(timezone.utc):
            raise ValueError("invalid_refresh")
        if int(row.get("refresh_count", 0)) >= MAX_REFRESH_GENERATIONS:
            self.repository.revoke_refresh_family(str(row["family_id"]), "refresh_limit")
            raise ValueError("refresh_limit")
        self._verify(
            row["public_key"], signature,
            self.refresh_message(refresh_token, session_id),
        )
        user = self.user_loader(str(row["user_id"]))
        if user is None:
            raise ValueError("inactive_user")
        replacement = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        rotated = self.repository.rotate_refresh(
            session_id, token_hash, _hash(replacement),
            now + timedelta(days=REFRESH_TOKEN_TTL_DAYS), now,
        )
        if rotated is None:
            raise ValueError("invalid_refresh")
        return {
            "access_token": create_token(
                user.id, user.username, user.role,
                ttl_seconds=ACCESS_TOKEN_TTL_SECONDS,
                client_type="desktop",
                session_id=session_id,
            ),
            "refresh_token": replacement,
            "token_type": "Bearer",
            "expires_in": ACCESS_TOKEN_TTL_SECONDS,
            "session_id": session_id,
        }

    def revoke(self, session_id, user_id):
        row = self.repository.revoke_session(session_id, user_id, "logout")
        if row is None:
            raise ValueError("session_not_found")
        return row

    def list_sessions(self, user_id):
        rows = self.repository.list_user_sessions(user_id)
        return [{
            "session_id": str(row["id"]),
            "client_name": row["client_name"],
            "state": row["state"],
            "created_at": row["created_at"].isoformat(),
            "last_used_at": row["last_used_at"].isoformat(),
            "expires_at": row["expires_at"].isoformat(),
            "revoked_at": row["revoked_at"].isoformat() if row.get("revoked_at") else None,
        } for row in rows]
