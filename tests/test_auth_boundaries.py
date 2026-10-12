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


def test_production_compose_forwards_complete_runpod_bridge_configuration():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    required = (
        "HIDEVIDEO_DISTRIBUTED_WORKERS",
        "RUNPOD_ENDPOINT_ID",
        "RUNPOD_LARGE_ENDPOINT_ID",
        "RUNPOD_LARGE_FILE_THRESHOLD_BYTES",
        "RUNPOD_API_KEY",
        "RUNPOD_BRIDGE_URL",
        "RUNPOD_BRIDGE_SIGNING_SECRET",
        "RUNPOD_DISPATCH_TIMEOUT_SECONDS",
        "RUNPOD_DISPATCH_RETRIES",
    )

    for name in required:
        assert f"{name}: ${{{name}" in compose
