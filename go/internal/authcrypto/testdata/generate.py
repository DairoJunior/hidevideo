#!/usr/bin/env python3
"""Emit golden vectors from the Python auth implementation.

These vectors are the cross-language contract for the Go control plane. The
Python side (backend/auth/{security,totp}.py) is authoritative: it already
holds live password hashes and hands out live session cookies, so Go has to
match it byte-for-byte or the cutover logs everyone out and locks 2FA.

Regenerate with:

    AUTH_SECRET_KEY=... python3 go/internal/authcrypto/testdata/generate.py \
        > go/internal/authcrypto/testdata/vectors.json

The committed fixture uses a fixed throwaway secret so the vectors are stable
and reviewable; it is test data, never a real key. Password hashes and tokens
embed random salts / jti / timestamps, so re-running produces different
(equally valid) values — review by running the Go tests, not by diffing.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[4]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Fixed so the fixture is reproducible in shape; overridable for spot checks.
SECRET = os.environ.setdefault("AUTH_SECRET_KEY", "golden-vector-secret-do-not-use-in-production")

from backend.auth import security, totp  # noqa: E402

# Passwords chosen to cover the encodings that actually break across
# languages: non-ASCII, a trailing space, a byte that needs base64 padding,
# and a long input that exceeds one SHA-256 block.
PASSWORDS = [
    "correct horse battery staple",
    "s3nh4-com-acento-çãõ",
    "trailing space ",
    "x",
    "P" * 200,
    "🔐 emoji-and-ünïcode",
]

TOTP_SECRETS = [
    "JBSWY3DPEHPK3PXP",
    "KZ4XI2DBOJUWG33OM4ZA",
]

# Timestamps chosen to sit at a period boundary and just either side of it,
# so an off-by-one in the counter arithmetic shows up.
TOTP_TIMES = [0, 29, 30, 59, 60, 1_700_000_000, 1_700_000_029]


def main() -> int:
    vectors = {
        "_comment": (
            "Golden vectors emitted by go/internal/authcrypto/testdata/generate.py "
            "from backend/auth/{security,totp}.py. Test data only."
        ),
        "secret_key": SECRET,
        "pbkdf2": {
            "iterations": security._PBKDF2_ITERATIONS,
            "dklen": security._PBKDF2_DKLEN,
            "cases": [
                {"password": pw, "encoded": security.hash_password(pw)}
                for pw in PASSWORDS
            ],
            # Must all fail verification against the first case's hash.
            "wrong_passwords": [
                "correct horse battery stapl",
                "Correct horse battery staple",
                "",
                "correct horse battery staple ",
            ],
            # Malformed encodings the Go verifier must reject without panicking.
            "malformed": [
                "",
                "pbkdf2",
                "pbkdf2$200000$onlythree",
                "bcrypt$200000$c2FsdA==$aGFzaA==",
                "pbkdf2$notanumber$c2FsdA==$aGFzaA==",
                "pbkdf2$200000$!!!notbase64!!!$aGFzaA==",
            ],
        },
        "tokens": {
            "ttl_seconds": 3600,
            "cases": [],
            # Signature/format failures Go must reject.
            "invalid": [],
        },
        "totp": {
            "digits": totp._DIGITS,
            "period": totp._PERIOD,
            "valid_window": totp._VALID_WINDOW,
            "cases": [],
        },
    }

    # --- tokens: emit the real thing, plus its decoded payload ---
    for client_type, role, session_id in (
        ("web", "admin", None),
        ("web", "user", None),
        ("desktop", "user", "11111111-2222-3333-4444-555555555555"),
    ):
        token = security.create_token(
            "83da1ef5-5ff0-4a57-a155-9185633ec722",
            "admin-local@hidevideo.pro",
            role,
            ttl_seconds=3600,
            client_type=client_type,
            session_id=session_id,
        )
        header_b64, payload_b64, _sig = token.split(".")
        payload = json.loads(security._b64url_decode(payload_b64))
        vectors["tokens"]["cases"].append(
            {
                "token": token,
                "payload": payload,
                # Recorded so Go can assert it produces the identical compact
                # JSON (key order included) for the same inputs.
                "header_b64": header_b64,
                "payload_b64": payload_b64,
            }
        )

    good = vectors["tokens"]["cases"][0]["token"]
    head, body, sig = good.split(".")
    vectors["tokens"]["invalid"] = [
        {"token": "", "why": "empty"},
        {"token": "a.b", "why": "two segments"},
        {"token": f"{head}.{body}.{sig[:-2]}xx", "why": "signature tampered"},
        {"token": f"{head}.{body}x.{sig}", "why": "payload tampered"},
        {"token": f"{head}.{body}.", "why": "empty signature"},
    ]
    # An expired token must be rejected on expiry, not signature.
    expired = security.create_token("u", "n", "user", ttl_seconds=-60)
    vectors["tokens"]["expired"] = expired

    # --- totp ---
    for secret in TOTP_SECRETS:
        for when in TOTP_TIMES:
            counter = when // totp._PERIOD
            vectors["totp"]["cases"].append(
                {
                    "secret": secret,
                    "unix": when,
                    "counter": counter,
                    "code": totp._hotp(secret, counter),
                }
            )

    json.dump(vectors, sys.stdout, indent=2, ensure_ascii=False, sort_keys=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
