import asyncio
from types import SimpleNamespace

from backend.api import routes_results
from backend.auth.models import ROLE_ADMIN, User


def _job():
    return SimpleNamespace(
        job_id="job-1",
        owner_id="owner",
        status=SimpleNamespace(value="completed"),
        results={
            "hide_mode": "hide_video_2",
            "model_validation": {
                "face_validator": {
                    "status": "completed",
                    "model_id": "insightface/antelopev2",
                    "mean_cosine_similarity": 0.42,
                },
            },
            "variations": [
                {
                    "index": 1, "artifact_id": "var01", "template_id": "gelo",
                    "label": "Gelo", "state": "completed",
                    "filename": "approved_78-hv2-var01.mp4", "seed": 101,
                    "command_summary": "ffmpeg secret", "path": "/private/var01.mp4",
                    "object_key": "results/private", "checksum": "abc",
                    "validation": {"status": "verified", "ratio": 0.9},
                    "admin_diagnostics": {"filter": "hue=-15"},
                },
                {
                    "index": 2, "artifact_id": "var02", "template_id": "neon_pop",
                    "label": "Neon Pop", "state": "failed", "seed": 102,
                    "error": "variation_render_failed",
                    "validation": {"status": "failed"},
                    "download_url": "/api/export/job-1/variations/var02",
                },
                {
                    "index": 3, "artifact_id": "var03", "template_id": "limpo_pro",
                    "label": "Limpo Pro", "state": "completed",
                    "filename": "approved_78-hv2-var03.mp4", "seed": 103,
                    "validation": {"status": "degraded"},
                },
            ],
        },
    )


def test_regular_user_receives_explicit_safe_variation_shape(monkeypatch):
    job = _job()
    monkeypatch.setattr(routes_results.job_manager, "get_job", lambda _job_id: job)
    user = User(id="owner", username="owner@example.com", password_hash="x")

    response = asyncio.run(routes_results.get_job_results("job-1", user=user))
    variations = response["results"]["variations"]

    assert [item["artifact_id"] for item in variations] == ["var01", "var02", "var03"]
    assert set(variations[0]) == {"index", "artifact_id", "label", "state", "filename", "validation"}
    assert variations[0]["validation"] == {"status": "verified"}
    assert variations[1]["error"] == "Não foi possível gerar esta variação."
    assert "download_url" not in variations[1]
    rendered = repr(variations)
    for secret in ("seed", "command_summary", "admin_diagnostics", "/private", "object_key", "checksum", "face_validator", "insightface"):
        assert secret not in rendered


def test_admin_retains_variation_diagnostics(monkeypatch):
    job = _job()
    monkeypatch.setattr(routes_results.job_manager, "get_job", lambda _job_id: job)
    admin = User(id="admin", username="admin@example.com", password_hash="x", role=ROLE_ADMIN)

    response = asyncio.run(routes_results.get_job_results("job-1", user=admin))
    first = response["results"]["variations"][0]
    assert response["results"]["model_validation"]["face_validator"]["status"] == "completed"
    assert first["seed"] == 101
    assert first["command_summary"] == "ffmpeg secret"
    assert first["admin_diagnostics"]["filter"] == "hue=-15"
