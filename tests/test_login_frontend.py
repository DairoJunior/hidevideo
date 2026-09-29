from pathlib import Path


LOGIN = Path("frontend/login.html").read_text(encoding="utf-8")


def test_login_contains_glass_layout_and_turnstile_hook():
    assert "backdrop-filter" in LOGIN
    assert "turnstile_token" in LOGIN
    assert "data-cf-turnstile" in LOGIN
    assert 'autocomplete="username"' in LOGIN


def test_login_does_not_contain_admin_navigation():
    assert "/admin" not in LOGIN


def test_login_refreshes_single_use_turnstile_for_totp_step():
    assert "turnstile.reset" in LOGIN
    assert "turnstileWidgetId" in LOGIN


def test_login_error_wraps_long_messages():
    assert "overflow-wrap: anywhere" in LOGIN
