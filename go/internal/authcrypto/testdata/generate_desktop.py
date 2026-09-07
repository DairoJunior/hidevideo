#!/usr/bin/env python3
"""Emit golden vectors for the desktop pairing proofs.

The Python implementation is authoritative: there are installed clients in the
field holding Ed25519 keys and refresh tokens it minted, and they cannot be
upgraded before the server is. Every value below is something a client either
signs over or compares against, so a single differing byte locks those clients
out at once.

Run inside the web container, which has the project's dependencies:

    docker cp go/internal/authcrypto/testdata/generate_desktop.py \
        hidevideo-local-local-web-1:/tmp/generate_desktop.py
    docker exec hidevideo-local-local-web-1 python /tmp/generate_desktop.py \
        > go/internal/authcrypto/testdata/desktop_vectors.json

The committed fixture uses a fixed throwaway secret so the vectors are stable
and reviewable; it is test data, never a real key. Unlike the session vectors
next to it, everything here is deterministic — same inputs, same output — so
regenerating should produce an identical file, and a diff means something
changed on the Python side.
"""
from __future__ import annotations

import base64
import hashlib
import json
import sys

sys.path.insert(0, "/app")

from backend.auth.desktop_pairing import DesktopPairingService, _hash, _b64url_decode

SECRET = b"golden-vector-secret-do-not-use-in-production"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


# Inputs chosen to cover what actually breaks across languages: non-ASCII in a
# client name, a code with base64url's two special characters, an IPv6 loopback
# callback, and a verifier at the exact length the client emits.
codes = [
    "gK7_2xQpZ-vRt4mNbHcXsW9yLdEfAuJi3oPq5rSt6Uw",
    "",
    "a",
]
callbacks = [
    "http://127.0.0.1:53117/callback",
    "http://[::1]:9/callback",
]
nonce_inputs = [
    ("11111111-2222-4333-8444-555555555555", _hash(codes[0])),
    ("00000000-0000-0000-0000-000000000000", _hash("")),
]

service = DesktopPairingService.__new__(DesktopPairingService)
service.secret_key = SECRET

vectors = {
    "secret": SECRET.decode("ascii"),
    "hash": [{"input": c, "sha256_hex": _hash(c)} for c in codes + ["  espaço  ", "ünïcødé"]],
    "exchange_messages": [
        {
            "code": codes[0],
            "nonce": "Zm9vYmFyLW5vbmNlLXZhbHVlLTAxMjM0NTY3ODlhYmNkZQ",
            "callback_uri": cb,
            "message_utf8": DesktopPairingService.exchange_message(
                codes[0], "Zm9vYmFyLW5vbmNlLXZhbHVlLTAxMjM0NTY3ODlhYmNkZQ", cb
            ).decode("utf-8"),
        }
        for cb in callbacks
    ],
    "refresh_messages": [
        {
            "refresh_token": codes[0],
            "session_id": "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d",
            "message_utf8": DesktopPairingService.refresh_message(
                codes[0], "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d"
            ).decode("utf-8"),
        }
    ],
    "nonces": [
        {"authorization_id": aid, "code_hash": ch,
         "nonce": b64(__import__("hmac").new(
             SECRET, ("desktop-nonce-v1:" + aid + ":" + ch).encode("ascii"), hashlib.sha256
         ).digest())}
        for aid, ch in nonce_inputs
    ],
    "pkce": [
        {"verifier": v, "challenge": b64(hashlib.sha256(v.encode("ascii")).digest())}
        for v in ["7pQx2Lm9RtVzYcNbHgKjWsEdFaUiOp3Zx5Cv8Bn1Mq4", "short", ""]
    ],
    "b64url_decode": [],
}

for value, expected in [
    ("gK7_2xQpZ-vRt4mNbHcXsW9yLdEfAuJi3oPq5rSt6Uw", 32),
    ("gK7_2xQpZ-vRt4mNbHcXsW9yLdEfAuJi3oPq5rSt6Uw=", 32),   # padded: must reject
    ("gK7+2xQpZ/vRt4mNbHcXsW9yLdEfAuJi3oPq5rSt6Uw", 32),   # standard alphabet: must reject
    ("c2hvcnQ", 32),                                        # wrong length
    ("", 32),
]:
    try:
        decoded = _b64url_decode(value, expected)
        vectors["b64url_decode"].append({"input": value, "expected_length": expected, "ok": True,
                                         "decoded_b64": b64(decoded)})
    except ValueError as error:
        vectors["b64url_decode"].append({"input": value, "expected_length": expected, "ok": False,
                                         "error": str(error)})

print(json.dumps(vectors, indent=2, ensure_ascii=False))
