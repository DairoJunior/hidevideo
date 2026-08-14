import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


class _Vault:
    def __init__(self):
        self.value = None
        self.saved = []

    def save(self, value):
        self.value = value
        self.saved.append(json.loads(value))

    def load(self):
        return self.value

    def delete(self):
        self.value = None


class _Listener:
    def __init__(self):
        self.callback_uri = "http://127.0.0.1:43123/callback"
        self.closed = False

    def start(self):
        return self.callback_uri

    def wait(self, expected_state, timeout=60):
        return {"code": "c" * 43, "state": expected_state}

    def close(self):
        self.closed = True


class _Http:
    def __init__(self):
        self.calls = []
        self.refresh_count = 0

    def post_json(self, url, payload, headers=None):
        self.calls.append((url, dict(payload), dict(headers or {})))
        if url.endswith("/token/challenge"):
            return {"nonce": "n" * 43}
        if url.endswith("/token"):
            return {
                "access_token": "memory-access",
                "refresh_token": "r" * 43,
                "token_type": "Bearer",
                "expires_in": 900,
                "session_id": "11111111-1111-1111-1111-111111111111",
            }
        if url.endswith("/refresh"):
            self.refresh_count += 1
            return {
                "access_token": "refreshed-access",
                "refresh_token": "q" * 43,
                "token_type": "Bearer",
                "expires_in": 900,
                "session_id": "11111111-1111-1111-1111-111111111111",
            }
        if url.endswith("/logout"):
            return {"ok": True}
        raise AssertionError(url)

    def get_json(self, url, headers=None):
        self.calls.append((url, None, dict(headers or {})))
        return {"user": {
            "id": "22222222-2222-2222-2222-222222222222",
            "username": "owner@example.com",
            "role": "user",
            "active": True,
            "allowed_modules": ["hide_video_1", "hide_image_1"],
        }}


class DesktopAuthClientTests(unittest.TestCase):
    def setUp(self):
        from desktop.auth_client import DesktopAuthClient

        self.vault = _Vault()
        self.http = _Http()
        self.opened = []
        self.listeners = []

        def listener_factory():
            listener = _Listener()
            self.listeners.append(listener)
            return listener

        self.client = DesktopAuthClient(
            "https://hidevideo.pro",
            http=self.http,
            browser_open=self.opened.append,
            credential_store=self.vault,
            listener_factory=listener_factory,
            client_name="HideVideo Desktop Test",
        )

    def test_login_uses_system_browser_pkce_state_and_fresh_public_key(self):
        first = self.client.login()
        first_query = parse_qs(urlsplit(self.opened[-1]).query)
        second = self.client.login()
        second_query = parse_qs(urlsplit(self.opened[-1]).query)

        self.assertEqual(first, "memory-access")
        self.assertEqual(second, "memory-access")
        self.assertEqual(urlsplit(self.opened[-1]).path, "/desktop/authorize")
        self.assertNotEqual(first_query["pkce_challenge"], second_query["pkce_challenge"])
        self.assertNotEqual(first_query["public_key"], second_query["public_key"])
        self.assertNotEqual(first_query["state_hash"], second_query["state_hash"])
        self.assertEqual(first_query["callback_uri"], [_Listener().callback_uri])
        self.assertTrue(all(listener.closed for listener in self.listeners))

    def test_only_refresh_session_and_private_key_are_persisted(self):
        self.client.login()
        persisted = self.vault.saved[-1]

        self.assertEqual(persisted["refresh_token"], "r" * 43)
        self.assertIn("private_key", persisted)
        self.assertIn("session_id", persisted)
        self.assertNotIn("access_token", persisted)
        self.assertEqual(self.client.access_token, "memory-access")

    def test_refresh_rotates_vault_value_and_logout_deletes_it(self):
        self.client.login()
        refreshed = self.client.refresh()

        self.assertEqual(refreshed, "refreshed-access")
        self.assertEqual(self.vault.saved[-1]["refresh_token"], "q" * 43)
        self.assertNotIn("access_token", self.vault.saved[-1])

        self.client.logout()
        self.assertIsNone(self.vault.value)
        self.assertIsNone(self.client.access_token)

    def test_current_user_uses_memory_access_token_without_persisting_it(self):
        self.client.login()
        user = self.client.current_user()

        self.assertEqual(user["username"], "owner@example.com")
        self.assertEqual(
            self.http.calls[-1][2]["Authorization"], "Bearer memory-access"
        )
        self.assertNotIn("access_token", self.vault.saved[-1])

    def test_failed_or_timed_out_login_always_closes_listener_and_saves_nothing(self):
        class Timeout(_Listener):
            def wait(self, expected_state, timeout=60):
                raise TimeoutError("cancelled")

        listener = Timeout()
        self.client.listener_factory = lambda: listener
        with self.assertRaises(TimeoutError):
            self.client.login()
        self.assertTrue(listener.closed)
        self.assertIsNone(self.vault.value)


class CredentialStoreTests(unittest.TestCase):
    def test_macos_keychain_receives_secret_on_stdin_not_process_arguments(self):
        from desktop.credential_store import MacOSKeychainStore

        calls = []

        class Result:
            returncode = 0
            stdout = ""

        def runner(args, **kwargs):
            calls.append((list(args), dict(kwargs)))
            return Result()

        store = MacOSKeychainStore(runner=runner)
        store.save("top-secret-value")

        args, kwargs = calls[-1]
        self.assertNotIn("top-secret-value", args)
        self.assertEqual(args[-1], "-w")
        self.assertEqual(kwargs["input"], "top-secret-value\n")
        self.assertFalse(kwargs["check"])

    def test_file_fallback_is_never_used_for_plaintext_credentials(self):
        from desktop.credential_store import CredentialStoreUnavailable, create_credential_store

        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(CredentialStoreUnavailable):
                create_credential_store(platform_name="linux", data_dir=Path(temp_dir))
            self.assertEqual(list(Path(temp_dir).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
