from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_turnstile_configuration_is_documented_without_secrets():
    example = (ROOT / ".env.local.example").read_text(encoding="utf-8")
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for name in ("TURNSTILE_SITE_KEY", "TURNSTILE_SECRET_KEY", "TURNSTILE_REQUIRED"):
        assert name in example
        assert name in compose
    assert "eyJ" not in example


def test_admin_boundary_is_server_side():
    main = (ROOT / "backend/main.py").read_text(encoding="utf-8")
    dependencies = (ROOT / "backend/auth/dependencies.py").read_text(encoding="utf-8")
    assert "if not user.is_admin" in main
    assert "def require_admin" in dependencies
    assert "Admin privileges required" in dependencies
