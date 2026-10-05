import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.api import routes_export
from backend.auth.models import User
from backend.core.job_manager import Job, JobArtifact, JobStatus


def test_foreign_user_cannot_download_variation_or_zip(monkeypatch):
    job = SimpleNamespace(job_id="job-1", owner_id="owner", status=SimpleNamespace(value="completed"))
    monkeypatch.setattr(routes_export.job_manager, "get_job", lambda _job_id: job)
    foreign = User(id="other", username="other@example.com", password_hash="x")
    for call in (
        lambda: routes_export.export_variation("job-1", "var01", user=foreign),
        lambda: routes_export.export_variations_zip("job-1", user=foreign),
    ):
        with pytest.raises(HTTPException) as raised:
            asyncio.run(call())
        assert raised.value.status_code == 404


def test_completed_variation_and_bundle_use_persisted_artifacts(monkeypatch, tmp_path):
    job = Job(
        job_id="job-1", video_id="upload-1", owner_id="owner",
        status=JobStatus.COMPLETED, workspace_root=tmp_path,
        config={"hide_mode": "hide_video_2"},
        results={
            "variations": [{
                "artifact_id": "var01", "state": "completed",
                "filename": "approved_78-hv2-var01.mp4",
            }],
            "variation_summary": {"bundle_state": "completed"},
        },
    )
    job.output_video_path.write_bytes(b"base")
    variation = job.job_dir / "variations" / "var01.mp4"
    variation.parent.mkdir(parents=True, exist_ok=True)
    variation.write_bytes(b"variation")
    bundle = job.job_dir / "variations.zip"
    bundle.write_bytes(b"zip")
    artifacts = {
        "var01": JobArtifact(job.job_id, "var01", "variation", "approved_78-hv2-var01.mp4", "variations/var01.mp4"),
        "bundle": JobArtifact(job.job_id, "bundle", "zip", "approved_78-hv2-variations.zip", "variations.zip"),
    }
    monkeypatch.setattr(routes_export.job_manager, "get_job", lambda _job_id: job)
    monkeypatch.setattr(routes_export.job_manager, "get_artifact", lambda _job_id, artifact_id: artifacts.get(artifact_id))
    owner = User(id="owner", username="owner@example.com", password_hash="x")

    video_response = asyncio.run(routes_export.export_variation("job-1", "var01", user=owner))
    zip_response = asyncio.run(routes_export.export_variations_zip("job-1", user=owner))

    assert video_response.path == str(variation)
    assert zip_response.path == str(bundle)
    assert "approved_78-hv2-var01.mp4" in video_response.headers["content-disposition"]


def test_failed_variation_has_no_download(monkeypatch, tmp_path):
    job = Job(
        job_id="job-1", video_id="upload-1", owner_id="owner",
        status=JobStatus.COMPLETED, workspace_root=tmp_path,
        config={"hide_mode": "hide_video_2"},
        results={"variations": [{"artifact_id": "var02", "state": "failed"}]},
    )
    job.output_video_path.write_bytes(b"base")
    monkeypatch.setattr(routes_export.job_manager, "get_job", lambda _job_id: job)
    owner = User(id="owner", username="owner@example.com", password_hash="x")

    with pytest.raises(HTTPException) as raised:
        asyncio.run(routes_export.export_variation("job-1", "var02", user=owner))
    assert raised.value.status_code == 404
