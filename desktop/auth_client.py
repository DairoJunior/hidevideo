"""Desktop side of the PKCE + Ed25519 system-browser login flow."""

import base64
import hashlib
import json
import secrets
import urllib.request
import webbrowser
from urllib.parse import urlencode

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

from desktop.loopback_callback import LoopbackCallbackListener


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _decode(value):
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class JsonHttpClient:
    def get_json(self, url, headers=None):
        request_headers = {"Accept": "application/json"}
        request_headers.update(headers or {})
        request = urllib.request.Request(url, headers=request_headers, method="GET")
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read())

    def post_json(self, url, payload, headers=None):
        request_headers = {"Content-Type": "application/json", "Accept": "application/json"}
        request_headers.update(headers or {})
        request = urllib.request.Request(
            url,
            data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
            headers=request_headers,
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read())


class DesktopAuthClient:
    def __init__(
        self,
        base_url,
        *,
        http=None,
        browser_open=None,
        credential_store,
        listener_factory=None,
        client_name="HideVideo Desktop",
    ):
        self.base_url = base_url.rstrip("/")
        if not self.base_url.startswith("https://"):
            raise ValueError("Desktop web authentication requires HTTPS")
        self.http = http or JsonHttpClient()
        self.browser_open = browser_open or webbrowser.open
        self.credential_store = credential_store
        self.listener_factory = listener_factory or LoopbackCallbackListener
        self.client_name = client_name
        self.access_token = None

    @staticmethod
    def _exchange_message(code, nonce, callback_uri):
        return (
            "hidevideo-desktop-exchange-v1\n" + _hash(code) + "\n" + nonce + "\n" + callback_uri
        ).encode("utf-8")

    @staticmethod
    def _refresh_message(refresh_token, session_id):
        return (
            "hidevideo-desktop-refresh-v1\n" + _hash(refresh_token) + "\n" + session_id
        ).encode("ascii")

    def login(self, timeout=60):
        listener = self.listener_factory()
        verifier = secrets.token_urlsafe(32)
        state = secrets.token_urlsafe(32)
        state_hash = _hash(state)
        private_key = Ed25519PrivateKey.generate()
        public_key = private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        callback_uri = listener.start()
        try:
            query = urlencode({
                "pkce_challenge": _b64(hashlib.sha256(verifier.encode("ascii")).digest()),
                "public_key": _b64(public_key),
                "state_hash": state_hash,
                "callback_uri": callback_uri,
                "client_name": self.client_name,
            })
            self.browser_open(self.base_url + "/desktop/authorize?" + query)
            callback = listener.wait(state_hash, timeout=timeout)
            challenge = self.http.post_json(
                self.base_url + "/api/desktop/token/challenge", {"code": callback["code"]}
            )
            signature = private_key.sign(
                self._exchange_message(callback["code"], challenge["nonce"], callback_uri)
            )
            credentials = self.http.post_json(self.base_url + "/api/desktop/token", {
                "code": callback["code"],
                "verifier": verifier,
                "state": state,
                "callback_uri": callback_uri,
                "signature": _b64(signature),
            })
            private_raw = private_key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
            self.credential_store.save(json.dumps({
                "refresh_token": credentials["refresh_token"],
                "session_id": credentials["session_id"],
                "private_key": _b64(private_raw),
            }, separators=(",", ":")))
            self.access_token = credentials["access_token"]
            return self.access_token
        finally:
            listener.close()

    def _stored(self):
        value = self.credential_store.load()
        if not value:
            raise ValueError("Desktop session is not available")
        return json.loads(value)

    def refresh(self):
        stored = self._stored()
        private_key = Ed25519PrivateKey.from_private_bytes(_decode(stored["private_key"]))
        signature = private_key.sign(
            self._refresh_message(stored["refresh_token"], stored["session_id"])
        )
        credentials = self.http.post_json(self.base_url + "/api/desktop/refresh", {
            "refresh_token": stored["refresh_token"],
            "session_id": stored["session_id"],
            "signature": _b64(signature),
        })
        stored["refresh_token"] = credentials["refresh_token"]
        self.credential_store.save(json.dumps(stored, separators=(",", ":")))
        self.access_token = credentials["access_token"]
        return self.access_token

    def current_user(self):
        if not self.access_token:
            raise ValueError("Desktop access token is not available")
        response = self.http.get_json(
            self.base_url + "/api/auth/me",
            headers={"Authorization": "Bearer " + self.access_token},
        )
        return response["user"]

    def logout(self):
        try:
            stored = self._stored()
            if self.access_token:
                self.http.post_json(
                    self.base_url + "/api/desktop/logout",
                    {"session_id": stored["session_id"]},
                    headers={"Authorization": "Bearer " + self.access_token},
                )
        finally:
            self.credential_store.delete()
            self.access_token = None
