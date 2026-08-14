"""Per-launch authorization boundary for the embedded desktop HTTP server."""

import hashlib
import hmac
import json
from http.cookies import SimpleCookie
from urllib.parse import urlsplit

from starlette.responses import HTMLResponse, JSONResponse, Response


COOKIE_NAME = "hidevideo_local_session"
_BOOTSTRAP_HTML = """<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Iniciando HideVideo</title></head>
<body style="background:#0d1018;color:#eef0ff;font:16px system-ui;display:grid;place-items:center;min-height:100vh">
<p>Estabelecendo sessão local segura…</p></body></html>"""


def cookie_value(launch_secret):
    return hashlib.sha256(("hidevideo-local-v1:" + launch_secret).encode("utf-8")).hexdigest()


def _header(scope, name):
    expected = name.lower().encode("ascii")
    for key, value in scope.get("headers", []):
        if key.lower() == expected:
            return value.decode("latin1")
    return ""


def _hostname(value):
    try:
        return urlsplit("//" + value).hostname
    except ValueError:
        return None


class LoopbackGuardMiddleware:
    def __init__(self, app, launch_secret, allowed_host="127.0.0.1"):
        if not isinstance(launch_secret, str) or len(launch_secret) < 40:
            raise ValueError("A high-entropy launch secret is required")
        self.app = app
        self._launch_secret = launch_secret
        self._cookie = cookie_value(launch_secret)
        self.allowed_host = allowed_host
        self._bootstrap_consumed = False

    async def _send(self, response, scope, receive, send):
        await response(scope, receive, send)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        client_host = (scope.get("client") or ("", 0))[0]
        host = _header(scope, "host")
        if client_host not in {"127.0.0.1", "::1"} or _hostname(host) != self.allowed_host:
            return await self._send(JSONResponse({"detail": "Invalid local host"}, 400), scope, receive, send)
        if any(_header(scope, name) for name in ("forwarded", "x-forwarded-host", "x-forwarded-for")):
            return await self._send(JSONResponse({"detail": "Forwarded requests are forbidden"}, 400), scope, receive, send)

        path = scope.get("path", "")
        method = scope.get("method", "GET")
        if path == "/desktop-bootstrap" and method == "GET":
            response = HTMLResponse(_BOOTSTRAP_HTML)
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "no-referrer"
            return await self._send(response, scope, receive, send)

        if path == "/api/local/bootstrap" and method == "POST":
            origin = _header(scope, "origin")
            expected_origin = "http://" + host
            if not hmac.compare_digest(origin, expected_origin):
                return await self._send(JSONResponse({"detail": "Invalid origin"}, 403), scope, receive, send)
            body = b""
            while True:
                message = await receive()
                body += message.get("body", b"")
                if len(body) > 4096:
                    return await self._send(JSONResponse({"detail": "Invalid bootstrap"}, 400), scope, receive, send)
                if not message.get("more_body"):
                    break
            try:
                supplied = json.loads(body).get("launch_token", "")
            except (AttributeError, json.JSONDecodeError):
                supplied = ""
            if self._bootstrap_consumed or not hmac.compare_digest(supplied, self._launch_secret):
                return await self._send(JSONResponse({"detail": "Invalid bootstrap"}, 401), scope, receive, send)
            self._bootstrap_consumed = True
            self._launch_secret = ""
            response = Response(status_code=204)
            response.set_cookie(
                COOKIE_NAME, self._cookie, httponly=True, secure=False,
                samesite="strict", path="/",
            )
            response.headers["Cache-Control"] = "no-store"
            return await self._send(response, scope, receive, send)

        cookies = SimpleCookie(_header(scope, "cookie"))
        provided = cookies.get(COOKIE_NAME)
        if provided is None or not hmac.compare_digest(provided.value, self._cookie):
            return await self._send(JSONResponse({"detail": "Local session required"}, 401), scope, receive, send)
        scope.setdefault("state", {})["desktop_launch_authenticated"] = True
        return await self.app(scope, receive, send)
