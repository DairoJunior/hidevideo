import asyncio
import json
import os
import unittest
from unittest.mock import patch

from fastapi import Depends, FastAPI


class _AsgiResponse:
    def __init__(self, messages):
        start = next(message for message in messages if message["type"] == "http.response.start")
        self.status_code = start["status"]
        self.headers = {
            key.decode("latin1").lower(): value.decode("latin1")
            for key, value in start["headers"]
        }
        self.body = b"".join(
            message.get("body", b"") for message in messages
            if message["type"] == "http.response.body"
        )
        self.text = self.body.decode("utf-8")


class DesktopLoopbackSecurityTests(unittest.TestCase):
    def setUp(self):
        from backend.auth.loopback_guard import LoopbackGuardMiddleware

        self.secret = "launch-" + "x" * 43
        self.app = FastAPI()
        self.app.add_middleware(
            LoopbackGuardMiddleware,
            launch_secret=self.secret,
            allowed_host="127.0.0.1",
        )

        @self.app.get("/")
        async def home():
            return {"ok": True}

    async def _request(self, method, path, **kwargs):
        headers = {"host": "127.0.0.1"}
        headers.update({key.lower(): value for key, value in kwargs.get("headers", {}).items()})
        cookies = kwargs.get("cookies", {})
        if cookies:
            headers["cookie"] = "; ".join(f"{key}={value}" for key, value in cookies.items())
        body = json.dumps(kwargs["json"]).encode() if "json" in kwargs else b""
        if body:
            headers["content-type"] = "application/json"
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
            "query_string": b"", "headers": [
                (key.lower().encode(), value.encode()) for key, value in headers.items()
            ],
            "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 80),
        }
        received = False

        async def receive():
            nonlocal received
            if not received:
                received = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        messages = []

        async def send(message):
            messages.append(message)

        await self.app(scope, receive, send)
        return _AsgiResponse(messages)

    def test_bootstrap_exchanges_launch_secret_for_hardened_cookie_once(self):
        bootstrap = asyncio.run(self._request("GET", "/desktop-bootstrap"))
        self.assertEqual(bootstrap.status_code, 200)
        self.assertNotIn(self.secret, bootstrap.text)
        self.assertEqual(bootstrap.headers["cache-control"], "no-store")

        response = asyncio.run(self._request(
            "POST",
            "/api/local/bootstrap",
            headers={"Origin": "http://127.0.0.1"},
            json={"launch_token": self.secret},
        ))
        self.assertEqual(response.status_code, 204)
        cookie = response.headers["set-cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=strict", cookie)
        self.assertNotIn(self.secret, response.text)

        reused = asyncio.run(self._request(
            "POST",
            "/api/local/bootstrap",
            headers={"Origin": "http://127.0.0.1"},
            json={"launch_token": self.secret},
        ))
        self.assertEqual(reused.status_code, 401)

    def test_missing_cookie_foreign_host_and_foreign_origin_fail_closed(self):
        missing = asyncio.run(self._request("GET", "/"))
        self.assertEqual(missing.status_code, 401)

        foreign_host = asyncio.run(self._request(
            "GET", "/desktop-bootstrap", headers={"Host": "evil.example"}
        ))
        self.assertEqual(foreign_host.status_code, 400)

        foreign_origin = asyncio.run(self._request(
            "POST",
            "/api/local/bootstrap",
            headers={"Origin": "https://evil.example"},
            json={"launch_token": self.secret},
        ))
        self.assertEqual(foreign_origin.status_code, 403)

    def test_valid_cookie_is_scoped_to_current_launch_secret(self):
        from backend.auth.loopback_guard import cookie_value

        valid = asyncio.run(self._request(
            "GET", "/", cookies={"hidevideo_local_session": cookie_value(self.secret)}
        ))
        stale = asyncio.run(self._request(
            "GET", "/", cookies={"hidevideo_local_session": cookie_value("old-secret")}
        ))
        self.assertEqual(valid.status_code, 200)
        self.assertEqual(stale.status_code, 401)

    def test_native_bootstrap_script_does_not_use_url_or_web_storage(self):
        from desktop.launch_security import bootstrap_script

        script = bootstrap_script(self.secret)
        self.assertIn("fetch('/api/local/bootstrap'", script)
        self.assertNotIn("localStorage", script)
        self.assertNotIn("sessionStorage", script)
        self.assertNotIn("location.search", script)
        self.assertNotIn("location.hash", script)
        self.assertIn("location.replace('/')", script)

    def test_authenticated_loopback_request_uses_remote_public_user_without_local_password(self):
        from backend.auth.dependencies import get_current_user
        from backend.auth.loopback_guard import cookie_value

        @self.app.get("/whoami")
        async def whoami(user=Depends(get_current_user)):
            return user.public_dict()

        public_user = {
            "id": "22222222-2222-2222-2222-222222222222",
            "username": "owner@example.com",
            "role": "user",
            "active": True,
            "allowed_modules": ["hide_video_1", "hide_image_1"],
        }
        with patch.dict(os.environ, {"HIDEVIDEO_DESKTOP_USER_JSON": json.dumps(public_user)}):
            response = asyncio.run(self._request(
                "GET", "/whoami",
                cookies={"hidevideo_local_session": cookie_value(self.secret)},
            ))

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.body)
        self.assertEqual(payload["username"], "owner@example.com")
        self.assertNotIn("password_hash", payload)


if __name__ == "__main__":
    unittest.main()
