from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy.dialects import postgresql

from backend.core.job_manager import Job
from backend.workers.lease import claim_candidate_query
from backend.workers.runner import WorkerCapabilities, WorkerRunner, resolve_worker_capabilities


def _sql(statement):
    return str(statement.compile(
        dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
    )).lower()


def test_claim_query_filters_modules_without_losing_skip_locked_fifo():
    sql = _sql(claim_candidate_query(("hide_video_7",)))
    assert "module_id in ('hide_video_7')" in sql
    assert "for update skip locked" in sql
    assert "priority desc" in sql


def test_worker_classes_are_closed_and_cpu_workers_need_no_gpu():
    audio = resolve_worker_capabilities("cpu-audio")
    video = resolve_worker_capabilities("cpu-video")
    models = resolve_worker_capabilities("model-lab")
    assert audio.requires_gpu is False
    assert video.requires_gpu is False
    assert "hide_video_7" not in audio.allowed_modules
    assert "hide_video_7" in video.allowed_modules
    assert "hide_video_6" in video.allowed_modules
    assert "media_tools" in video.allowed_modules
    assert models.requires_gpu is True
    assert video.allowed_modules == (
        "hide_video_2", "hide_video_6", "hide_video_7", "media_tools"
    )
    assert models.allowed_modules == (
        "hide_video_1", "hide_video_3", "hide_video_4", "hide_video_5",
        "hide_image_1", "hide_image_2",
    )


def test_gpu_video_requires_gpu_and_has_a_closed_media_only_allowlist():
    capabilities = resolve_worker_capabilities("gpu-video")
    assert capabilities == WorkerCapabilities(
        worker_class="gpu-video",
        allowed_modules=("hide_video_2", "hide_video_7"),
        requires_gpu=True,
    )
    sql = _sql(claim_candidate_query(capabilities.allowed_modules))
    assert "module_id in ('hide_video_2', 'hide_video_7')" in sql
    for module in (
        "hide_video_1", "hide_video_3", "hide_video_4", "hide_video_5",
        "hide_video_6", "hide_image_1", "hide_image_2", "media_tools",
    ):
        assert module not in sql


def test_unknown_worker_class_remains_rejected():
    with pytest.raises(ValueError, match="unsupported_worker_class"):
        resolve_worker_capabilities("gpu-anything")


@pytest.mark.parametrize("worker_class", ["cpu-video", "gpu-video"])
def test_runner_passes_capability_allowlist_and_persists_worker_class(tmp_path, worker_class):
    class Jobs:
        def __init__(self):
            self.claim = None
            self.artifact = None

        def claim_next(self, worker_id, lease_seconds, allowed_modules=None, worker_class=None):
            self.claim = (allowed_modules, worker_class)
            return Job(
                job_id="00000000-0000-0000-0000-000000000020",
                video_id="00000000-0000-0000-0000-000000000010",
                owner_id="00000000-0000-0000-0000-000000000001",
                config={"schema_version": 1, "hide_mode": "hide_video_7", "hv7_audio_upload_id": "secondary"},
            )

        def renew_lease(self, *_): return True
        def complete_owned(self, *_, **artifact):
            self.artifact = artifact
            return True

    class Uploads:
        def get(self, upload_id):
            return {
                "object_key": "secondary.mp3" if upload_id == "secondary" else "primary.mp4",
                "owner_id": "00000000-0000-0000-0000-000000000001",
                "state": "available", "kind": "audio", "filename": "overlay.mp3",
            }

    class Store:
        def download_file(self, _, destination): Path(destination).write_bytes(b"input")
        def put_file(self, _, __): return None

    jobs = Jobs()
    capabilities = resolve_worker_capabilities(worker_class)

    def pipeline(_job, _source, workspace):
        output = Path(workspace) / "output.mp4"
        output.write_bytes(b"result")
        return {"output_path": str(output)}

    runner = WorkerRunner(
        worker_id=f"{worker_class}-1",
        worker_class=capabilities.worker_class,
        allowed_modules=capabilities.allowed_modules,
        job_repository=jobs,
        upload_repository=Uploads(),
        object_store=Store(),
        pipeline=pipeline,
        workspace_root=tmp_path,
    )
    assert runner.run_once() is True
    assert "hide_video_7" in jobs.claim[0]
    assert jobs.claim[0] == capabilities.allowed_modules
    assert jobs.claim[1] == worker_class
    assert jobs.artifact["payload"]["worker_class"] == worker_class
