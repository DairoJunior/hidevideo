from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy.dialects import postgresql

from backend.core.job_manager import Job, JobStatus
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
    assert "hide_video_7" not in audio.allowed_modules
    assert "hide_video_7" in video.allowed_modules
    assert "hide_video_6" in video.allowed_modules
    assert "media_tools" in video.allowed_modules
    assert models.requires_gpu is True


def test_runner_passes_capability_allowlist_and_persists_worker_class(tmp_path):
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
                config={
                    "schema_version": 1,
                    "hide_mode": "hide_video_7",
                    "hv7_audio_upload_id": "00000000-0000-0000-0000-000000000011",
                },
            )

        def renew_lease(self, *_): return True
        def complete_owned(self, *_, **artifact):
            self.artifact = artifact
            return True

    class Uploads:
        def get(self, upload_id):
            if upload_id == "00000000-0000-0000-0000-000000000011":
                return {
                    "object_key": "audio.mp3",
                    "owner_id": "00000000-0000-0000-0000-000000000001",
                    "state": "available",
                    "kind": "audio",
                    "filename": "audio.mp3",
                }
            return {"object_key": "input.wav"}

    class Store:
        def download_file(self, _, destination): Path(destination).write_bytes(b"input")
        def put_file(self, _, __): return None

    jobs = Jobs()
    capabilities = resolve_worker_capabilities("cpu-video")

    def pipeline(_job, _source, workspace):
        output = Path(workspace) / "output.mp4"
        output.write_bytes(b"result")
        return {"output_path": str(output)}

    runner = WorkerRunner(
        worker_id="cpu-video-1",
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
    assert jobs.claim[1] == "cpu-video"
    assert jobs.artifact["payload"]["worker_class"] == "cpu-video"


@pytest.mark.parametrize("requirements", [["ocr_processor"], ["unknown_processor"]])
def test_worker_rechecks_claimed_requirements_before_media_download(tmp_path, requirements):
    job = Job(job_id="00000000-0000-0000-0000-000000000020", video_id="video-1",
              status=JobStatus.PROCESSING,
              config={"hide_mode": "hide_video_7", "_required_model_capabilities": requirements})

    class Jobs:
        def claim_next(self, *_, **_kwargs): return job
        def fail_owned(self, job_id, worker_id, reason_code):
            assert job_id == job.job_id
            assert worker_id == "cpu-video-1"
            job.status = JobStatus.FAILED
            job.error = reason_code
            return True

    runner = WorkerRunner(
        worker_id="cpu-video-1", worker_class="cpu-video", job_repository=Jobs(),
        upload_repository=object(), object_store=object(), pipeline=lambda *_: pytest.fail("pipeline ran"),
        workspace_root=tmp_path / "work", model_root=tmp_path / "models",
    )
    assert runner.run_once() is True
    assert job.status == JobStatus.FAILED
    assert job.error == "model_capability_unavailable"
    assert not (tmp_path / "work").exists()


def test_worker_fails_closed_if_persisted_requirements_omit_selected_processor(tmp_path):
    job = Job(job_id="00000000-0000-0000-0000-000000000020", video_id="video-1",
              config={"hide_mode": "hide_video_2", "ocr_attack": True,
                      "_required_model_capabilities": []})
    failures = []
    class Jobs:
        def claim_next(self, *_): return job
        def fail_owned(self, *values):
            failures.append(values)
            return True
    runner = WorkerRunner(
        worker_id="cpu-video-1", job_repository=Jobs(), upload_repository=object(),
        object_store=object(), pipeline=lambda *_: pytest.fail("pipeline ran"),
        workspace_root=tmp_path / "work", model_root=tmp_path / "models",
    )
    assert runner.run_once() is True
    assert failures == [(job.job_id, "cpu-video-1", "model_capability_unavailable")]


def test_worker_capability_failure_respects_lost_lease(tmp_path):
    from backend.workers.runner import LeaseLost
    job = Job(job_id="00000000-0000-0000-0000-000000000020", video_id="video-1",
              config={"hide_mode": "hide_video_2", "_required_model_capabilities": ["ocr_processor"]})
    class Jobs:
        def claim_next(self, *_): return job
        def fail_owned(self, *_): return False
    runner = WorkerRunner(
        worker_id="cpu-video-1", job_repository=Jobs(), upload_repository=object(),
        object_store=object(), pipeline=lambda *_: pytest.fail("pipeline ran"),
        workspace_root=tmp_path, model_root=tmp_path / "models",
    )
    with pytest.raises(LeaseLost):
        runner.run_once()


def test_worker_records_typed_model_failure_from_pipeline(tmp_path):
    from backend.models.errors import ModelCapabilityUnavailable
    job = Job(job_id="00000000-0000-0000-0000-000000000020", video_id="video-1",
              status=JobStatus.PROCESSING, config={"hide_mode": "hide_video_2"})
    class Jobs:
        def claim_next(self, *_): return job
        def renew_lease(self, *_): return True
        def fail_owned(self, job_id, worker_id, reason_code):
            job.status = JobStatus.FAILED
            job.error = reason_code
            return True
    class Uploads:
        def get(self, _): return {"object_key": "primary.mp4"}
    class Store:
        def download_file(self, _key, destination): destination.write_bytes(b"input")
    def pipeline(*_):
        raise ModelCapabilityUnavailable(("ocr_processor",))
    runner = WorkerRunner(
        worker_id="cpu-video-1", job_repository=Jobs(), upload_repository=Uploads(),
        object_store=Store(), pipeline=pipeline, workspace_root=tmp_path,
    )
    assert runner.run_once() is True
    assert job.status == JobStatus.FAILED
    assert job.error == "model_capability_unavailable"
    assert not (tmp_path / job.job_id).exists()
