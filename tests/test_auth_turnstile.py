from types import SimpleNamespace

import pytest


def test_verifier_rejects_unsuccessful_cloudflare_response(monkeypatch):
    from backend.auth.turnstile import verify_turnstile_token

    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "test-secret")

    def fake_post(*args, **kwargs):
        return SimpleNamespace(ok=True, json=lambda: {"success": False})

    monkeypatch.setattr("backend.auth.turnstile.requests.post", fake_post)
    assert verify_turnstile_token("token", "127.0.0.1") is False


def test_verifier_accepts_successful_cloudflare_response(monkeypatch):
    from backend.auth.turnstile import verify_turnstile_token

    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "test-secret")

    def fake_post(*args, **kwargs):
        assert kwargs["json"] == {
            "secret": "test-secret",
            "response": "token",
            "remoteip": "127.0.0.1",
        }
        return SimpleNamespace(ok=True, json=lambda: {"success": True})

    monkeypatch.setattr("backend.auth.turnstile.requests.post", fake_post)
    assert verify_turnstile_token("token", "127.0.0.1") is True


def test_login_request_carries_turnstile_token():
    from backend.api.routes_auth import LoginRequest

    request = LoginRequest(username="user@example.com", password="secret", turnstile_token="token")
    assert request.turnstile_token == "token"


def test_required_turnstile_rejects_missing_token(monkeypatch):
    from backend.api.routes_auth import _validate_turnstile

    monkeypatch.setenv("TURNSTILE_REQUIRED", "1")
    with pytest.raises(Exception) as exc_info:
        _validate_turnstile(None, "127.0.0.1")
    assert getattr(exc_info.value, "status_code", None) == 403


def test_required_turnstile_uses_module_verifier(monkeypatch):
    from backend.api.routes_auth import _validate_turnstile

    monkeypatch.setenv("TURNSTILE_REQUIRED", "1")
    monkeypatch.setattr("backend.auth.turnstile.verify_turnstile_token", lambda *args: True)
    _validate_turnstile("token", "127.0.0.1")


def test_turnstile_csp_allows_widget_origins():
    source = open("backend/main.py", encoding="utf-8").read()
    assert "https://challenges.cloudflare.com" in source
    assert "frame-src" in source
