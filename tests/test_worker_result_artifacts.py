from pathlib import Path
from unittest.mock import Mock

from backend.core.job_manager import Job
from backend.workers.runner import WorkerRunner


def test_worker_uploads_base_variations_and_zip_before_atomic_completion(tmp_path):
    job = Job(job_id="00000000-0000-0000-0000-000000000010",
              video_id="00000000-0000-0000-0000-000000000020",
              owner_id="00000000-0000-0000-0000-000000000030",
              config={"hide_mode": "hide_video_2", "schema_version": 1})
    jobs = Mock()
    jobs.claim_next.return_value = job
    jobs.renew_lease.return_value = True
    jobs.complete_owned.return_value = True
    uploads = Mock()
    uploads.get.return_value = {"object_key": "uploads/source.mp4"}
    store = Mock()
    store.download_file.side_effect = lambda _key, path: Path(path).write_bytes(b"source")

    def pipeline(claimed, _source, _workspace):
        claimed.output_video_path.write_bytes(b"base")
        variation = claimed.job_dir / "variations" / "var01.mp4"
        variation.parent.mkdir(parents=True, exist_ok=True)
        variation.write_bytes(b"variation")
        bundle = claimed.job_dir / "variations.zip"
        bundle.write_bytes(b"zip")
        return {
            "output_path": str(claimed.output_video_path),
            "variations": [{"artifact_id": "var01", "state": "completed"}],
            "artifacts": [
                {"artifact_id": "var01", "kind": "variation", "path": str(variation),
                 "filename": "approved_clip-hv2-var01.mp4"},
                {"artifact_id": "bundle", "kind": "zip", "path": str(bundle),
                 "filename": "approved_clip-hv2-variations.zip"},
            ],
        }

    runner = WorkerRunner(worker_id="cpu-1", job_repository=jobs,
        upload_repository=uploads, object_store=store, pipeline=pipeline,
        workspace_root=tmp_path, lease_seconds=60, heartbeat_seconds=60)
    assert runner.run_once() is True
    assert store.put_file.call_count == 3
    completion = jobs.complete_owned.call_args.kwargs
    assert [item["artifact_id"] for item in completion["artifacts"]] == ["var01", "bundle"]
    assert "artifacts" not in completion["payload"]
    assert "output_path" not in completion["payload"]


def test_worker_rejects_artifact_outside_active_workspace(tmp_path):
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"private")
    job = Job(
        job_id="00000000-0000-0000-0000-000000000011",
        video_id="00000000-0000-0000-0000-000000000021",
        owner_id="00000000-0000-0000-0000-000000000031",
        config={"hide_mode": "hide_video_2", "schema_version": 1},
    )
    jobs = Mock()
    jobs.claim_next.return_value = job
    jobs.renew_lease.return_value = True
    uploads = Mock()
    uploads.get.return_value = {"object_key": "uploads/source.mp4"}
    store = Mock()
    store.download_file.side_effect = lambda _key, path: Path(path).write_bytes(b"source")

    def pipeline(claimed, _source, _workspace):
        claimed.output_video_path.write_bytes(b"base")
        return {
            "output_path": str(claimed.output_video_path),
            "artifacts": [{
                "artifact_id": "var01", "kind": "variation",
                "path": str(outside), "filename": "outside.mp4",
            }],
        }

    runner = WorkerRunner(
        worker_id="cpu-1", job_repository=jobs, upload_repository=uploads,
        object_store=store, pipeline=pipeline, workspace_root=tmp_path / "work",
        lease_seconds=60, heartbeat_seconds=60,
    )
    try:
        runner.run_once()
    except ValueError as exc:
        assert str(exc) == "artifact_path_outside_workspace"
    else:
        raise AssertionError("outside artifact path was accepted")
