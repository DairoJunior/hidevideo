from pathlib import Path
from types import SimpleNamespace


def test_ready_runtime_requires_executable_ffmpeg(tmp_path):
    from backend.core.self_hosted_runtime import check_self_hosted_runtime

    readiness = check_self_hosted_runtime(
        upload_dir=tmp_path / "uploads",
        jobs_dir=tmp_path / "jobs",
        ffmpeg_path="",
        ffprobe_path="/bin/true",
        executor_ready=True,
    )

    assert readiness.ready is False
    assert readiness.reason == "ffmpeg_unavailable"


def test_ready_runtime_requires_real_writable_directories(tmp_path):
    from backend.core.self_hosted_runtime import check_self_hosted_runtime

    upload_file = tmp_path / "uploads"
    upload_file.write_text("not-a-directory", encoding="utf-8")
    readiness = check_self_hosted_runtime(
        upload_dir=upload_file,
        jobs_dir=tmp_path / "jobs",
        ffmpeg_path="/bin/true",
        ffprobe_path="/bin/true",
        executor_ready=True,
    )

    assert readiness.ready is False
    assert readiness.reason == "upload_directory_unavailable"


def test_ready_runtime_confirms_embedded_disk_dependencies(tmp_path):
    from backend.core.self_hosted_runtime import check_self_hosted_runtime

    readiness = check_self_hosted_runtime(
        upload_dir=tmp_path / "uploads",
        jobs_dir=tmp_path / "jobs",
        ffmpeg_path="/bin/true",
        ffprobe_path="/bin/true",
        executor_ready=True,
    )

    assert readiness.ready is True
    assert readiness.reason == "ready"
    assert readiness.backend == "embedded"
    assert readiness.storage == "disk"


def test_health_readiness_combines_database_and_self_hosted_runtime(monkeypatch):
    from backend.api import routes_health

    monkeypatch.setattr(routes_health, "SELF_HOSTED_PROCESSING_ENABLED", True)
    monkeypatch.setattr(
        routes_health,
        "self_hosted_readiness",
        lambda: SimpleNamespace(
            ready=False,
            reason="ffmpeg_unavailable",
            backend="embedded",
            storage="disk",
        ),
    )
    monkeypatch.setattr(
        routes_health,
        "get_database",
        lambda: SimpleNamespace(
            check_ready=lambda: SimpleNamespace(ready=True, reason="ready", revision="0012")
        ),
    )
    response = SimpleNamespace(status_code=200)

    payload = routes_health.ready(response)

    assert response.status_code == 503
    assert payload["ready"] is False
    assert payload["reason"] == "ffmpeg_unavailable"
    assert payload["processing_backend"] == "embedded"
    assert payload["storage_backend"] == "disk"
